# Intuition CAD design notes — action-catalog

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

> **Removed 2026-10-23 (OBJECT_TOOLS.md, step 1).** The sections below that describe `plan_repair._board_case_layout` (a known board's posts, pilots, port openings and header slot laid out by the harness), `plan_repair._spec_opening_layout` and `design_checks.opening_pocket_args` (the spec's openings cut by the harness), the pipeline's `harness_actions` path (`_run_harness_actions`, `_harness_owns`, `_harness_twin`), `design_checks.board_case_note`, `_board_case_box_findings` and `spec_openings_from_layout` describe code that no longer exists. They are left as written, as the history of why those were built; the planner and builder now write and cut those steps themselves.

> **Removed 2026-10-27 (OBJECT_TOOLS.md, step 3).** `[enclosure]` (the box-and-lid action, `fusion_actions.enclosure_layout`, `_expand_enclosure`, `ENCLOSURE_SCREWS`, `ENCLOSURE_HEADS`), its `plan_repair` repairs (`_box_size_from_parameters`, `_cavity_from_pockets`, `_lid_is_on_top`, `_enclosure_closes_the_rest`, `_rounded_by_enclosure`, `_box_at_its_corner`, `_corner_over_wall`, `_bodies_named_as_slots`, `_closure_from_screw`, `_box_round_device`, `_box_rounding_said`) and every gate check that read an `[enclosure]` step (`_enclosure_findings`, `_enclosure_lip_promise_findings`, `_enclosure_hand_screws_findings`, `_enclosure_redrill_findings`, `_enclosure_head_findings`, `_asked_closure_findings`, `_unsized_box_findings`, `_boss_clearance_findings`, `_face_position_findings`, `_standoff_boss_findings`, `_device_fit_findings`, `_port_height_findings`, `_enclosure_box`, `box_size`, `spec_from_box`, `device_boss_clash`, `closure_said`, `_rounded_by_construction`, and the `[enclosure]` branches of `refuted_issues`) describe code that no longer exists. They are left as written below, as the history of why they were built. A box with a lid is two bodies from `extrude_rectangle`, `shell_body`, `combine`, `rod`, `hole` and `counterbore`, joined by `hinge`; `_board_hole_findings` and `_port_edge_findings` stay, and now read a board's posts alone (with no box size, a board turned end for end is not told apart from the right way round).

> **Removed 2026-10-28 (OBJECT_TOOLS.md, step 4).** revolve_profile (a frustum from rim and foot diameters), revolve_curved_profile (one bow from foot to rim) and clear_void (a round cavity re-cut to stay empty) no longer exist, in the catalog, the kernel (`ops.py`) or the Fusion templates. The sections below that describe them, and the sign, genus and floor guards they carried, are left as written as the history of why those guards exist. A vessel body is `revolve_outline` (radius and height stations, three at least; a third number on a station bows the run), its cavity is `shell_body` with an open face or a second `revolve_outline` taken off with `combine`.

Sections in this file:
- Scripts are fenced, not jailed (2026-11-25)
- The core operations (MAX-26, second slice, written 2026-10-27)
- Selectors and the general sweep (MAX-26, written 2026-10-27)
- The action catalog — the builder stops writing code
- The builder spent one model call per Fusion operation, and that is what ends these runs
- Four actions reported success without reading anything back
- The cheatsheet is most of the builder's prompt, and only a third of it could be cut
- Contact is not connection, and the surface has an angle
- Everything this system could build was ONE BODY
- A cut has to leave something behind — 20260826_161310
- Every solid started as a sketch, and the sketch vocabulary was the narrowest thing in the system
- A specific object could not be built here, and six mechanisms each held one end of that
- Three capabilities the catalog did not have, and one plane they all needed
- Nothing anywhere told the planner how to TAKE A SHAPE APART
- The handle went INTO the mug, because the action knew the bar and not the wall
- The shell action removed the SIDE of every vessel, and said "success"
- revolve_profile hung every body it built below the origin, and stacking a second one on top turned a water bottle inside out
- The pull path could not answer the question that killed a run
- The largest error class still reaching Fusion was a helper in the wrong slot
- The geometry builder kept failing the harness's own checks, and two of the three causes were the harness — 20260905_205055
- A closed loop is not a SIMPLE loop, and profile_of() used to guess
- The two cheatsheets had drifted, and every "both cheatsheets now..." was unchecked
- A joint could describe motion and never bound it
- A step is judged by the action it RUNS, and ten checks read every action it MENTIONS
- Nothing in the catalog removed anything, and a hand-written teardown HUNG a run
- A counterbore over a hole is not cutting air; a polygon can be placed — 20261008_144235
- A box with a lid was a fifteen-step composition, and came out wrong a different way each time
- A box with one slot took 52 timeline features — 20261008_181909
- A repeated shell blamed the profile, and a borrowed slot was named but not placed — 20261012_204700
- A face named by its axis was refused for its spelling
- The box action tells the planner a board's case is always it — 2026-10-12
- A notch through an open rim is a window — 2026-10-13
- A counterbore on a hole the box already drilled — 2026-10-13


## The action catalog — the builder stops writing code

`fusion_actions.py` is the list of operations this system can perform. Each
carries typed slots and a template; the builder names an action and fills the
slots, and the harness renders it. **The whole point is that the error classes
below stop being expressible rather than merely detectable** — units,
`ObjectCollection` construction, face picking by min/max and profile closure
live in the template, once, where the test suite drives them through
`check_script` and `fusion_selftest.py` can execute them for real.

The evidence for doing this is the strongest in the file: 17 of the 17 logged
geometry builds died inside `geometryAgent`, and the failures are API mechanics
rather than design reasoning — `poly(s, [(mm(87/2), 0), ...])` (a 8.7 mm mug
reported as success), `createInput([body], False)` (sent first-try in **both**
logged mug builds), `e.pointOnEdge(0.5)`, and a face comparison that can never
be true and so "succeeded" having done nothing.

- **Two views, and the split is deliberate.** `planner_view()` is what exists
  and what each action does; `builder_view()` adds every slot. Slot detail in
  the planner's prompt would be the prompt bloat this file already records as
  one of the two measured causes of runs failing to finish, and the planner is
  deciding form, not API.
- **A plan step names its action as `[action_id]`, and that is what makes the
  gate able to check it.** `_action_findings` blocks a plan naming an action
  that does not exist — arithmetic, at the gate, costing no agent call and no
  build step. Catching it in the builder instead costs a bounce at 60–1000 s a
  call. **Scoped to steps that carry a marker**, because every plan in the
  logged history predates the catalog and blocking those would stop the system
  dead on its own record; it tightens by itself as the planner adopts markers.
- **Steps stay STRINGS.** Making them objects would break `_steps_text`,
  `_plan_substance`, `_self_consistency_findings` and every keyword check that
  reads a step's prose (D1 looks for "fillet", D4 for "shell"), for no gain.
- **`unknown_action` bounces to the PLANNER, and there is no free-form escape
  hatch.** The builder cannot invent an action and must not improvise around a
  missing one — improvising is exactly the free-form generation the catalog
  removes. Only the planner can choose a different operation, so the build ends
  and `_build_geometry_with_replan` replans, re-gates and rebuilds, bounded by
  `MAX_ACTION_BOUNCES`. The gate re-runs each round because a replan is a new
  plan. `build_and_review` hands the bounce straight back rather than reviewing:
  critiquing an unbuildable part is worse than useless, since the critique's
  audience is the builder and no instruction to the builder can conjure an
  action.
- **Slot rendering is a security property, not a nicety.** Names are `repr`'d,
- A coordinate parameter of zero was not a number
- A window beside a window was refused for opening nothing
  never spliced. A body name carrying a quote and a statement would otherwise
  terminate the literal and become executable — handing free-form Python back
  through the side door and defeating the entire mechanism. Tested in both
  directions, because refusing `Mug Body` or `Body-2` would push the builder
  back to writing code.
- **A mistyped action id is answered locally; only a genuinely absent operation
  bounces.** The planner is not involved in a typo. Slot errors are answered
  the same way and cost no Fusion round-trip, which is the point of the engine.
- **The catalog defines what the system can build.** Seeding it thinly makes
  the machine reliable and narrow, and that trade is the reason the bounce path
  exists at all: it is how you find out which action to write next. It now
  holds fifty-four: `user_parameters`, `extrude_rectangle`, `extrude_polygon`,
  `shell_body`, `sweep`, `extrude_profile`, `revolve_section`,
  `loft_sections`, `drill`, `mirror`, `transform`, `primitive`, `scale_body`,
  `helix`, `split`, `pattern_along`, `offset_body`, `thicken`, `draft`,
  `text_on_face`, `place_part`, `fillet_edges`, `chamfer_edges`, `hole`,
  `cut_pocket`, `slot_cut`, `groove`, `flute_band`, `counterbore`, `combine`,
  `delete_bodies`, `pattern_rectangular`, `loft`, `make_component`,
  `unfile_component`, `joint`, `joint_limit`, `pin_socket`, `rod`, `hinge`,
  `extrude_outline`, `revolve_outline`, `extrude_ellipse`, `face_pocket`,
  `emboss_text`, `pattern_circular`, `perforate_surface`, `radial_ribs`,
  `angled_cut`, `spur_gear`, `stack_gear`, `motion_link`, `gear_train`,
  `assemble_gears`.
  **This list is checked against `fusion_actions.ids()` by
  `test_contracts`**, because it went stale twice — once at six actions and
  once at thirteen — and both times the prose was the only record of what the
  system could build, so nothing noticed.
  **Fusion was removed on 2026-11-11 (CAD_BACKEND.md section 11):** every
  action is one call into the kernel's `ops.py`, and none has a Fusion
  template any more (`test_backend` pins that). Fusion had been frozen at
  thirty-seven actions since MAX-57.
- **revolve_curved_profile is the only action that can build a CURVE.**
  Until it landed the whole buildable vocabulary was straight-sided —
  revolve_profile renders a four-point frustum and `loft` blends two circles
  into a straight cone — while `SIGNATURE_MOVES` asked every plan for a waist,
  a shoulder or a swell. It revolves an arc silhouette, or a fitted spline
  through nine stations. `bulge_mm` is `coord` rather than `mm` because a waist
  IS a negative bulge and `mm` refuses anything `<= 0`. A bulge under 0.1 mm is
  REFUSED rather than built: three collinear points are a degenerate arc, and
  the straight body it would produce is the one shape this action must never
  make. Its outcome is checked against the ANALYTIC FRUSTUM the same three
  numbers would have produced, and the SIGN of the difference must match the
  sign of the bulge — because a curve that came out straight builds cleanly,
  has the right bounding box and lands `bbox_fill` on the frustum value, so
  every measured check downstream passes it.
- **`groove` turns a RING, and the body count is what proves it worked.** A
  revolved ring at a stated height, cut in or raised out; two calls at one
  centre are a lip-and-groove joint, which is the move `SIGNATURE_MOVES` names
  for the Enclosure family and nothing could build. `center_z_mm` is `coord`
  rather than `mm` because a collar ring sits at the foot and `mm` refuses
  anything `<= 0`. Its outcome check is `root.bRepBodies.count`, checked
  BEFORE the post-cut volume: a groove deeper than the wall severs a shelled
  vessel into two loose rings, the volume drop that comes with it looks
  entirely healthy, and by then `body` no longer names the thing that was
  measured. That is `shell_body`'s own signature arriving through a different
  action.
- **`flute_band` is the move the knowledge asks four families for and nothing
  could build.** `SIGNATURE_MOVES` wants a fluted or knurled grip band on a
  Tumbler (8–12 flutes, ~1.5 deep), vertical flutes on a Vase, a faceted band
  on a Bottle, a knurl on a cap — every one of them N copies around an axis,
  against a catalog whose only pattern was RECTANGULAR. So the section above on
  the signature could ask every plan to commit to a considered detail while the
  detail it uses as its own worked example was unbuildable through an action.
  It cuts flutes in or raises ribs out between two heights, and it takes
  `surface_dia_mm` for the reason `groove`, the old sweep_handle and clear_void all
  do: a tapered body has a different diameter at every height, and reading the
  bounding box gives the widest.
  **It places its own flutes rather than asking Fusion to pattern them**, and
  that is deliberate rather than incidental: `pattern_rectangular` records this
  installation returning **6 elements for a 2×1 request**, reproduced with no
  project code in the way, so the one repetition primitive the catalog has is
  known-unreliable here. A loop that positions each circle itself cannot be off
  by a factor nobody controls.
  Four outcome guards, and the interesting ones are the two the VOLUME cannot
  see — the shape this file keeps meeting. A cut is *supposed* to remove
  material, so "it removed some" says nothing about whether it removed the
  right thing: a band cut past the wall severs the body (**count**) or opens
  the cavity to the outside (**genus**, the rule `cut_pocket` and clear_void
  already carry — a blind cut must not change the topology), and both read
  perfectly healthy as a volume drop. The third is upstream of the solve and is
  the one with no downstream detector at all: **overlapping flutes MERGE into
  fewer profiles**, so a part asked for twelve comes out with six, the volume
  still moves, the body count still holds, and every measured check passes it.
  Fusion answers that exactly (`sk.profiles.count`), so it is asked before
  anything is built. A raise deeper than the flute's own diameter is REFUSED
  rather than built, because its inner edge would leave the surface behind —
  `groove`'s logged floating-band failure, caught before the solve instead of
  after it.
- **The builder is shown an INDEX plus slots only for what its plan names.**
  `builder_view(focus)` renders every action's one-line purpose and the full
  slot list only for the ids the plan's own `[marker]`s name; `focus_from_plan`
  reads them and `_builder_instructions` splices the result in at
  `CATALOG_MARK`. An empty focus renders everything, which is what a plan
  written in plain prose gets — and that is the ordinary case, not a fallback.
  The index is never dropped: an action the builder cannot see would be
  bounced as `unknown_action` when the catalog can in fact build it.

### `run_script` is the ordinary path, and the prompt used to say otherwise

`geometryAgent` said **"PREFER run_action OVER run_script, ALWAYS"**, and
`unknown_action` was described as the answer to *any* operation the catalog
lacks. Neither could be obeyed. **The catalog held six actions and a CHAMFER
was not one of them** — while a chamfer is the single most-requested operation
in the whole logged record, **32 steps against 29 for a fillet** — and neither
was a hole or a cut. `EXAMPLE_PLAN`'s own step 4 chamfers the base, and
`PROCESS_RULES` *requires* a chamfer rather than a fillet on the underside of a
printed part, since a bottom fillet needs support and a 45° chamfer does not.

So the two ways out of that were not equal. **Making markers mandatory at the
gate would have rejected the system's own worked example**, and every mug plan,
on the most-requested operation there is; and taking `unknown_action` at its
word would have bounced every chamfer back to the planner and ended every
build. The prompt is what changed instead: `run_action` is the better path for
the operations it covers, `run_script` is the ordinary one, and a plan whose
steps are plain prose is not defective. `unknown_action` is now for an
operation this system cannot perform **at all**, where a different operation is
needed rather than different code.

**The three named there are now in the catalog** — `chamfer_edges`, `hole` and
`cut_pocket`, taking it from six actions to nine. `chamfer_edges` is the one
that had to exist, and it defaults to `where="bottom"` rather than mirroring
`fillet_edges`' `all`: the reason to reach for a chamfer over a fillet is the
underside, so an `all` default would chamfer a mug's rim, which is the edge
`PROCESS_RULES` asks to be filleted. The two cutting actions needed a new slot
kind — **`coord`, a signed length** — because `mm` refuses anything `<= 0`,
which is right for a wall thickness and wrong for a position: a hole at `x=0`
is on the axis and one at `x=-15` is on the other side, and no action could
express a position at all before it.

**Both cutting templates set their depth with the sketch PLANE rather than a
negative extrude**, and that is the whole reliability argument for having them
in a template. A pocket is measured down from the top face while an extrude on
a standard plane runs up, so the direction is the ambiguity — the same class
that put the old sweep_handle's path below the origin and its section on the wrong
plane. Offsetting the sketch to `top − depth` and cutting upward through the
top means the extrude only ever runs one way. `hole` reads its own through
distance off the body's bounding box instead of the cheatsheet's fixed 200 mm,
which is not through for a body that does not start at `z=0`; and both raise
when the volume did not move, because a cut that removes nothing is this
project's most expensive shape — a script that "succeeded" having done nothing.

**Marking a plan now PAYS, which it never did before.** A marker used to be
pure cost to the planner — it bought a gate check and nothing else. It now also
decides how much of this agent's prompt is about operations the build will never
perform: a fully-marked plan sends 27,879 characters where a prose one sends
42,405, a **34%** cut, and the saving grows with the catalog. That is a reason
for the planner to adopt them without anything being made mandatory.

**Mandatory markers are still NOT switched on, and the catalog widening is not
by itself the reason to.** The stated condition was that the catalog be able to
express a whole plan; that is now met — chamfer, hole and cut were the named
minimum, and `counterbore`, `combine`, `pattern_rectangular` and `loft` close
the rest, so a mug, a bracket and an enclosure are all expressible.

**The adoption figures this section used to rest on are now OUT OF DATE, and
the mechanism worked the first time it was exercised.** For a long time this
file said *"no plan has emitted a marker (0 of 32) and no builder has ever
called `run_action` (0 of 261 logged tool calls)"*, correctly noting that the
catalog landed 2026-08-06 and the last logged geometry build was 2026-08-04, so
no build on record had ever run with it present. `20260813_233134` is the first
that did, and it is 3 for 3:

| | this run |
|---|---|
| plans carrying markers | **3 of 3**, on **every step** (8/8, 9/9, 9/9) |
| distinct action ids named | 8 of 13 |
| builder `run_action` calls | **17 of 40** steps |
| `_trim_recipes` fired | yes — 31,963 chars against 42,866 for a prose plan |

So `focus_from_plan` read the markers off `1. [shell_body] Shell 'MugBody'...`
without trouble, the self-activating trim did the **25%** cut it was written
for (~109,000 tokens saved across the run's 40 builder calls), and the builder
used the actions. None of that had ever been observed before. The planner was
never the obstacle it looked like — it simply had not been asked since the
catalog existed.

**What the run also shows is that adoption is not the same as reliability**,
and this is the more important half. `shell_body` was called **thirteen times**
and reported `shelled 'MugBody' wall 4.0 mm, volume now 25446.9 mm3` — the same
number — every time, because the template was removing the wrong face and
nothing compared the result with anything. See **The shell action removed the
side of every vessel** below. A marker adopted onto a broken template is worse
than no marker, because `run_action` is the path the builder is told to trust.

Mandatory markers still wait, but the argument has changed: it is no longer
"the planner has never produced one" (it has), it is that ONE run is one run —
`MIN_RUNS_PER_CONFIG` is 2 for the reason this file gives everywhere else — and
the catalog's own templates have just been shown to need execution against real
Fusion before they can be trusted. Get a second marked run, and get
`fusion_selftest.py` executing every action's *outcome* rather than only its
syntax, before blocking a plan for lacking one.


## The builder spent one model call per Fusion operation, and that is what ends these runs

Every other budget in this file bounds WORK — steps, replans, review rounds,
research turns. The thing that actually runs out is **agent calls**, and
`run_builder` was structurally committed to the worst possible exchange rate:

| | |
|---|---|
| builder calls in `20260813_233134` | **40 of the run's 48** |
| measured seconds per builder call | **50.8** |
| calls `DEFAULT_RUN_SECONDS` affords, whole run | **~106** |
| a Fusion bridge round trip (`POLL_SECONDS`) | **0.5 s — under 2% of a call** |

So the loop was paying a 50.8-second model call to be told the next step of a
sequence **the plan had already decided**, and then spending half a second
performing it. The catalog made each of those steps a named operation with
typed slots and a template that verifies its own outcome; nothing made them
cheaper to ask for.

`run_actions` takes a LIST. One model call, several catalog actions, run in the
order given. Seven things are load-bearing, and all 7 mutations of them fail
`tests/test_actions.py`:

- **The phase budget is spent per SCRIPT, never per turn.** `run_builder`'s
  loop counted iterations, and leaving it that way would silently multiply
  `MAX_PHASE_BUILDER_STEPS` by `MAX_ACTIONS_PER_TURN` — five times the Fusion
  work the phase was ever allowed, bought by a change that was supposed to buy
  model calls. `spent` counts scripts sent, so batching changes what a call
  gets you and never what the phase may do.
- **ACTIONS only, never `run_script`.** A raw script carries no outcome guard,
  so a batch mixing the two would have no honest place to stop — the harness
  cannot tell a script that built the wrong thing from one that worked. Every
  template checks its own result and raises, which is the entire reason a
  batch can be stopped at the right element.
- **It stops at the first action that did not do what it said, and rolls
  the batch back whole.** It used to keep everything before the failure, on
  the reasoning that re-doing good work wastes a call. The runs said
  otherwise: what the builder did with a half-built batch was clean it up.
  20261008_181909 built a block and a cutting tool, failed the cut, then spent
  its next turn on `delete_bodies` and resent the same batch — four times, each
  leaving a RemoveFeature and the dead features behind it, until the timeline
  held 52 features (38 of them dead) for a box with a slot. Now
  `run_builder._undo_batch` reverts to the timeline length and parameter names
  read before the batch, through the same `revert` request the GUI uses, and
  marks the earlier steps `undone`: they tick no plan step, and they do not
  separate two failures in `_retry_block` or `_stall_reason`. If the state
  could not say where the timeline was, or the revert fails, the work is kept
  and the failed step says so. Each action is still a separate bridge request,
  so the step that failed is the one named.
- **Every action is rendered before any is run.** Rendering is pure templating
  over the slots and cannot depend on an earlier action having run, so a bad
  slot in element 3 is caught with Fusion untouched — the preflight bargain
  `check_script` already makes. It also keeps the record in order: recording
  "action 3 was wrong" after 1 and 2 had executed reads backwards to every
  guard downstream.
- **A batch too long for the remaining budget is REFUSED, not truncated.**
  Running the first two of a three-action batch and saying nothing builds a
  part the agent never asked for — the silent-wrong-success shape this file
  keeps paying for, from `shell_body`'s thirteen cheerful failures to
  `pattern_rectangular`'s 6-for-2.
- **`MAX_ACTIONS_PER_TURN` was 5 and had no run behind it** (it is now 15 —
  see **The batch cap was cutting off plans the builder had already
  decided** at the end of this file). Stated plainly
  because this file's own rule is that an unmeasured threshold is a
  hypothesis: what bounds the risk here is not the number but the templates'
  outcome guards, and **setting it to 1 reproduces the previous behaviour
  exactly**. Read it as a ceiling on how far ahead of the state the builder
  may run, not as a claim about the right amount.
- **Every executed action appends its own ordinary `run_script` step.** That
  is what keeps `_retry_block`, `_stall_reason`, `_no_progress_scripts` and
  `_state_block` reading exactly what they read before — one entry per script
  sent, batched or not. A failing batch costs one step and one failure, the
  same as a failing single action, so no streak counter moves differently.
- **Each of those steps says WHERE IN THE BATCH it was**, and without it the
  prompt's promise that the builder is *"told exactly which one failed"* was
  not kept. Every element records an ordinary `run_script` step carrying the
  TURN's thought, so a batch that stopped at element 2 of 4 read in the history
  exactly like one that ran all four and had the last one fail — and the
  builder would then reason about three operations it had not performed. The
  position goes in the THOUGHT, because that is a field
  `_format_step_for_history` already renders for every step; it must not go in
  the error, which is also `_condense_error`'s repeat signature and would then
  pick up a counter that changes each time the same failure recurs, defeating
  the repeat detection. Asserted on the prompt the NEXT call receives — the
  step dicts alone would pass with the history renderer never showing a thought
  at all — including that the element which never ran is never mentioned.

The execute path was lifted into a closure (`_execute`) **unchanged** before
any of this was added, and the whole suite was run on that refactor alone
before the batch branch existed — the one way to know a behaviour-preserving
refactor preserved behaviour.

**One thing the refactor did NOT preserve, found by re-reading it rather than
by a test.** Lifting the render out of the loop into `_render_action` left it
logging `{"tool", "action"}` where the single-action path had logged its whole
decision — so a rejected slot wrote a run-log entry naming the action and
nothing about the arguments that were wrong. `self_correction_logs/` is this
project's primary debugging tool and a slot failure is diagnosed from exactly
two things: what the agent was trying to do, and what it actually sent. Both
are back, and pinned by driving the real builder and reading the log calls,
which is also the first time the log's own content has been asserted at all.

**What this does not do.** It does not make a call cheaper, and it does not
help a plan written in prose: a prose plan has no markers, so its steps are
`run_script` and go one at a time exactly as before. The saving arrives with
marker adoption, the same condition the recipe trim is on — which is now
worth having twice over, since a marked plan buys both a smaller prompt and
fewer calls. `materialsAgent` does not have the tool: it has no catalog.


## Four actions reported success without reading anything back

`run_actions` stops a batch at the first action that "did not do what it
said", and that guarantee is worth exactly as much as the templates' own
guards. So the first thing to do after shipping it was to check the claim, and
it was false for four of the twenty-nine. Each is the shape this file calls
the most expensive in the system — **a step that reports success having done
nothing** — and each had a fix already written for a sibling that never
reached it:

| | what it printed | what it never checked |
|---|---|---|
| `chamfer_edges` | `chamfered N edges at D mm` | that N was not **zero**, and that anything was cut |
| `combine` | `join done: bodies now N` | that N went **down** |
| `loft` | `Neck volume 65973.4 mm3` | anything at all — 0 raises in the whole template |
| `user_parameters` | `wall = 3.5 mm` | that the write **took** |

- **`chamfer_edges` is the one that matters most, because it is the more
  requested of a pair whose other half was fixed.** `fillet_edges` carries an
  empty-selection guard and a face-count guard, both added because *"a reported
  mug came back with square corners"* — and the logged record holds **32
  chamfer steps against 29 fillets**. Worse, `where` defaults to `"bottom"`
  here rather than `"all"`, so an empty selection is the LIKELY case rather
  than the unlucky one: a body whose lowest edges do not match picks nothing,
  chamfers nothing, and prints a cheerful count of zero. The volume cannot be
  the test — a chamfer removes material on a convex edge and adds it on a
  concave one — and the face count can, exactly as for the fillet.
- **`combine` printed the body count and compared it with nothing**, which is
  precisely the measurement that decides whether a boolean worked. A join
  between two solids that do not share a volume leaves BOTH bodies and the
  target's volume unmoved; this file already states that outright (*"`combine`
  on two disjoint solids leaves two bodies as well"*), and the template
  reported it as a successful join. `after == before - 1` is exact for a join,
  since the tool is consumed. A cut or an intersect consumes the tool either
  way, so the count says nothing there and the target's own VOLUME is the
  test — re-looked-up **by name**, because a cut can sever the target and the
  handle taken before it stops naming the thing that was measured, which is the
  ordering `groove` already learned the hard way. The message names the cause
  and says outright that re-running will not help: a boolean cannot fuse what
  does not overlap, which is the wrong advice `_body_count_findings` used to
  give for the same defect.
- **`loft` was the only template in the catalog with no `raise` anywhere.** Two
  circles on parallel planes are a CONICAL FRUSTUM, so what it must weigh is
  closed-form from the three numbers already in hand — the same assertion
  `extrude_outline` and `revolve_outline` already make. Its own first comment
  warns that *"both on one plane lofts to nothing"* and nothing checked.
  **The tolerance is 5%, not the 1% `extrude_outline` uses**, and the asymmetry
  is deliberate: that identity is exact by construction, while this one assumes
  Fusion's two-profile loft is RULED — almost certainly true and **not executed
  from here**. Every failure it catches is off by tens of percent or by orders
  of magnitude, so a wide band loses nothing and cannot stop a correct build.
  If a live run reports a near-miss, the loft is not ruled and that NUMBER is
  what to revisit, not the check.
- **`user_parameters` printed the plan's number whether or not it landed**, and
  `20260728_224517` is the run where exactly that happened: every add was
  skipped by an `if itemByName(...) is None` guard and the state went on
  reporting the previous design's values — the table every reviewer downstream
  reads. Assigning rather than adding fixed that half; nothing checked that the
  assignment took. A parameter that is driven by an expression, locked, or
  written in a unit Fusion rejects keeps its old value and raises nothing. It
  reads every value back and compares.

**The standing check is catalog-wide**, because the next action is the one
nobody will remember to look at. `test_actions` renders all 29 with the
self-test's own slot values and requires a `raise` below the last mutating
call. It is a LINE-ORDER heuristic and is written as one: it cannot tell a good
guard from a weak one — the four checks beside it do that for the four above —
but it catches the shape that has now cost this project four separate silent
successes, and it is proved against a synthetic guardless template, because a
sweep that cannot find the defect it exists for is the vacuity this file keeps
recording.

**Its mutator set is deliberately WIDE, and widening it is what found the one
exemption.** A narrow set is how this check would quietly tune itself to pass:
any real mutation it does not know about moves the "last work" line earlier,
and a guard sitting ABOVE the real work then counts as sitting below it. Taken
from four names to ten — the sketch constructors, `addNewComponent`,
`copyToComponent`, `deleteMe` — it reports `unfile_component`, whose last call
is a `deleteMe`. That one is correct and the exemption is stated with its
reason: it DOES raise when the bodies did not come back to the root, and then
removes the empty part as a tidy-up whose failure is a NOTE **on purpose**,
because by then the bodies are already where the caller needed them and
raising would turn a completed repair into a dead build. The exemption is
pinned so it cannot start covering a real gap — deleting that action's actual
outcome guard fails the suite. All six mutations of this work fail it —
`chamfer_edges`' two guards, `combine`'s count comparison, `loft`'s volume
assertion, `user_parameters`' read-back, and `unfile_component`'s own outcome
guard, which the exemption must not excuse.

**Neither self-test group needed changing, and one of them gets stronger.**
The `loft` group builds a Ø60→Ø30 neck from z=0 and a 70×70×8 base from z=0, so
they genuinely overlap; the stacked-vessel group starts its neck at 195 on a
body ending at 199.3 for the same reason, which this file already explains as
`ATTACHMENT`'s own rule. Both previously rested on the group's final body
count. The join now catches a disjoint pair **in the action**, naming the
cause, rather than leaving it to a count at the end of the group.


## The cheatsheet is most of the builder's prompt, and only a third of it could be cut

`geometryAgent`'s system prompt is the biggest recurring cost in the system —
the whole of it is resent on every one of up to `MAX_PHASE_BUILDER_STEPS`
calls — and it is the single biggest obstacle to running this on a small local
model, which is the stated goal. **The numbers this section used to open with
are stale and are recorded here rather than overwritten**, because the way they
went stale is the point:

| | when `_trim_recipes` landed | actions-only, 2026-10-07 |
|---|---|---|
| the cheatsheet | 42,405 | **11,329** |
| the whole builder prompt, prose plan | 42,405 | **61,443** (58,382 at 51 actions, before primitive, scale_body and helix on 2026-11-11; 41,709 on Fusion's 37 actions until that day, when the kernel's catalog became the only one; was 46,046 until the vessel makers left on 2026-10-28, 48,973 before the old sweep_handle left on 2026-10-27; 103,176 on 2026-10-02) |
| fully marked | 27,879 (**34%** off) | 61,443 (58,382 at 51 actions; 41,709 on Fusion's 37 actions until 2026-11-11; was 46,046 before the vessel makers were removed, 48,973 before the old sweep_handle was, 82,856 on 2026-10-02; every slot of every action is shown) |
| the share no rule could cut | about a third | no longer applies — nothing is trimmed |

The cheatsheet was 10,911 on Fusion's 37 actions until 2026-11-11, when the
kernel's catalog became the only one.

The actions-only column was 9,885 / 43,568 / 43,568 until 2026-10-09, when
the builder was taught `rewind` and the all-or-nothing batch, and 46,373 until
2026-10-14, when `fitted_case` joined the catalog.

**SUPERSEDED by the next section, The builder is actions-only.** The trim
machinery this section describes (`_trim_recipes`, the `<<recipe:>>` and
`<<topic:>>` regions, `_TOPICS`) has been deleted with the script cheatsheet it
trimmed. What follows is kept as the record of why it existed.

Nothing regressed and nothing was mismeasured. The sheet simply grew by half
again — ATTACHMENT, the filing one-way door, the sketch loop helpers, face
picking — and **every one of those sections was placed outside a `<<recipe:>>`
region on purpose**, by the rule three bullets down. So the trimmable share
fell from about two thirds to under a third while the total rose, and the
saving the mechanism was built for quietly shrank. That is the same silent
staleness the action-id list hit twice; the difference is that the id list is
pinned by `test_contracts` and this was pinned by nothing. **It is pinned
now**: that module re-measures the three figures in the table above and fails
when the file is more than 5% out, carrying the new number in the message so
refreshing it is a copy-paste. Bounded rather than exact on purpose — exact
would turn every paragraph added to a prompt into a red suite, taxing the
ordinary edit to catch the rare drift, while 5% still catches the 50% growth
that actually happened. The pattern match is asserted separately, because a
reworded table would otherwise make all three checks vacuous rather than red.

It was also, when it landed, doing **100%** of the work: no plan had ever
carried a marker and no builder had ever called `run_action`, so every real
build wrote raw scripts out of those recipes. Deleting them outright would
have removed the only guidance the path every logged build actually takes has,
on the strength of a mechanism no run had exercised — the "spend the budget on
a hypothesis" failure this file records against `STALL_NO_PROGRESS_SCRIPTS` and
against mandatory markers.

So `_trim_recipes` drops a worked recipe **only when every action it duplicates
is one this plan named**. Four things are load-bearing:

- **A prose plan is byte-for-byte as well served as before.** That is the
  ordinary case, not a fallback, and it is what makes the change safe to ship
  before any run has used a marker.
- **A region covering several actions needs all of them marked.** Marking
  `combine` alone must not delete the EXTRUDE recipe sharing its region — the
  builder is still about to hand-write that one. `any` instead of `all` was
  MISSED by every test until a plan marking exactly one of a pair was written.
- **The fundamentals are never inside a RECIPE region**: units and the injected
  helpers, SKETCHES, 2-D GEOMETRY, CLOSED PROFILES, PICKING A FACE BY WHICH WAY
  IT LOOKS, REFERENCE / INSPECT, the threads advice, DESIGN STATE, STRATEGY.
  `run_script` remains the ordinary path and those are what it needs whatever
  it builds. Read that as *whatever it builds* — a section needed only by
  builds of one KIND is a `<<topic:>>` region instead, and applying this rule
  to those is what took the un-cuttable share to 68%. See below.
- **The sentinels never reach the model.** `<<recipe:ids>>` / `<</recipe>>` and
  `<<topic:name>>` / `<</topic>>` are prompt-source bookkeeping, stripped
  whether or not the region is dropped, and `INSTRUCTIONS` still contains
  everything so `test_cheatsheet`'s assertions read the full sheet unchanged.

Measured end to end when it landed: 42,405 characters for a prose plan, 36,343
with one action marked, 30,679 with five, **27,879 fully marked — 34%**. Not
the 90% a naive reading of "the cheatsheet is 92%" suggests, because a third of
the sheet was fundamentals that are never cut. That third is now 68%, which is
what the next section is about.

### The fundamentals rule was right and became the whole cost

**"Fundamentals are never inside a region" is a rule about `run_script`, and it
was applied to sections that are not fundamentals for every build.** Three of
them, 8,152 characters, in every builder call ever made:

| | | about |
|---|---|---|
| JOINING ONE FORM TO ANOTHER | 3,451 | attachments |
| SEVERAL PARTS ARE SEVERAL PARTS | 3,168 | assemblies |
| A CUT HAS TO LEAVE SOMETHING BEHIND | 1,533 | cuts |

A mug that is revolved, shelled and filleted **never files a part**, and 3,168
characters on components, joints, participant bodies and clearance ladders
reached its builder on all forty calls. That is not a fundamental it might need
whatever it builds; it is a fundamental for a class of build this one is not.

`<<topic:name>>` is the second region kind, and **the quantifier is the
opposite of a recipe's**, which is why the two cannot share a sentinel: a
recipe goes when EVERY action it duplicates is marked (the catalog now does
that work), a topic goes when NONE of its actions is marked (the plan does no
work of that kind). Six things are load-bearing, and all 9 mutations of them
fail `tests/test_actions.py` and `tests/test_contracts.py` — each of the three
drop conditions removed in turn, an unknown topic deleted rather than kept, the
call site dropping the prose argument, the markers left in `_plan_prose`, the
topic regions never substituted at all, a sentinel removed from the sheet, and
a trigger action renamed out from under its topic:

- **A topic needs THREE conditions before it is dropped**, and each closes a
  different way of being wrong. The plan must carry markers at all — with an
  empty focus the whole sheet is rendered, exactly as before, which is the
  invariant the recipe half already rests on. No marked action may belong to
  the topic. And no step's PROSE may name the operation either.
- **The prose test is what makes this safe at PARTIAL adoption**, and it is
  the one with a run behind it. A plan that marks its revolve and then says
  "sweep the handle onto the body" in words is about to hand-write an
  attachment, and dropping JOINING there would remove the fix for **the
  most-reported defect in this project's history** — three separate user
  reports of the handle not meeting the body. The markers alone say that plan
  attaches nothing.
- **Both tests err toward KEEPING, so the vocabularies are deliberately
  loose.** A match on either one keeps the section, so `hole` matching inside
  `whole` costs nothing and the word nobody thought of costs the section.
  Widen them, never prune them.
- **`_plan_prose` STRIPS the `[action]` markers, or the two tests are one
  test.** `2. [sweep_handle] x` contains the string "handle", so leaving the
  markers in makes the prose test fire wherever the marker test already does —
  and the marker test can then be deleted outright with everything still
  green. That mutation was MISSED until the markers were stripped, and the two
  behaviour cases that were supposed to catch it had to stop describing what
  they build and use neutral step text. No behaviour check can see this on its
  own, since the bug only ever keeps MORE, so it is asserted on the helper.
- **An unknown topic name KEEPS its section.** A sentinel added to a prompt
  with no entry in `_TOPICS` must fail loud in `test_contracts`, never quietly
  delete a section nobody meant to make conditional. The reverse drift is the
  dangerous one and is pinned too: an action renamed out of a trigger set
  makes the section droppable for exactly the plans that need it, silently,
  because dropping is what this mechanism does.
  **`Action.tags` is the second statement of that, and until it was used for
  this it had NO READER anywhere** — 29 actions carrying a classification that
  looked meaningful and did nothing. It says what the trigger sets say,
  arrived at separately, so a new cutting action tagged `cut` and forgotten in
  `_TOPICS`, or an action renamed in one place and not the other, both fail
  the suite. CONTAINMENT rather than equality, and one-directional on purpose:
  the trigger sets are deliberately WIDER, because both topic tests err toward
  keeping — `cutting` holds `shell_body` and `emboss_text`, tagged `hollow`
  and `finish`, which remove material all the same. What must never happen is
  the reverse.
- **The un-cuttable share is now BOUNDED.** `test_actions` fails when more than
  52% of the sheet sits in no region at all — 49.3% today. That is the check
  that was missing while the number went from a third to 68%, and it is what
  forces the next fundamentals section to be a decision: wrap it in a topic, or
  raise the bound on purpose and say why.

Measured end to end, same three-action mug plan: **62,189 → 55,570 characters,
10.6%**, and the un-cuttable share **68.0% → 56.1%** (both figures as measured
that day; the sheet has grown since and the table above carries the current
ones). A prose plan is unchanged at 90,345 and a fully-marked one at 70,025,
because a plan that marks every action in the catalog genuinely does need all
three sections. The saving is
biggest exactly where it should be — a simple part, marked — and it compounds:
6,619 characters across a 90-step phase is about 160,000 tokens a run.

**What this does NOT do.** It cuts the prompt, not the number of calls, and the
number of calls is what ends these runs — `run_builder` still makes exactly one
model call per Fusion operation. `instructions.py`, the single-agent
cheatsheet, carries **no regions at all** and is not trimmed, correctly: that
loop has no plan and so no focus to trim against.

**The trap here is the call site, again.** Every check written against
`_builder_instructions`, `builder_view` and `focus_from_plan` passes with
`run_builder` reverted to plain `_instructions(agent_name)` — the same miss this
file records for the settled-row chip at `_settle` and `format_history` at
`run_builder`. `test_actions` drives the **real** `run_builder` with
`call_vision_model` mocked and asserts on the prompt that actually goes out.
Eight mutations of these mechanisms were run; three initially passed and each
was a real gap in the test, not in the code.

**Two defects in the old sweep_handle were fixed on the way past, because a reachable
broken template is a defect whichever way that decision goes.** It sketched its
path with POSITIVE sketch-Y on xZ, where the cheatsheet states in capitals —
and every logged vessel confirms — that sketch-Y runs downward, so the handle
was built below the origin, under the body it was meant to join. And it
sketched the section on `xYConstructionPlane`, which is neither on the path nor
across it: the "floating hook" the cheatsheet's own SWEEP recipe uses
`setByDistanceOnPath` to avoid. Neither could be executed from here — that
needs `fusion_selftest.py` and a live Fusion — so what `test_actions` pins is
that the template agrees with the convention the cheatsheet documents, since
the two disagreeing is how both got in.

**The old adoption figures — 0 markers of 32 plans, 0 `run_action` calls of 261
— are SUPERSEDED, and the way they were superseded is the point.** They were
never evidence that either agent rejected the catalog: it landed 2026-08-06
13:48 and the last logged *geometry* build was `20260804_120111`, two days
earlier, so no build on record had ever run with it present. An earlier commit
read those zeros as the planner ignoring an instruction, and that was an
overclaim. The first run that did have it — `20260813_233134` — marked **every
step of all three plans** and called `run_action` **17 times in 40 steps**. Do
not cite the zeros; they measured a gap in the record, not a behaviour.


## The builder is actions-only

`geometryAgent` no longer has `run_script` or `lookup_api`. Its tools are
`run_action`, `run_actions`, `get_state`, `pause`, `unknown_action` and `done`.
A plan step no catalog action covers is sent back to the planner as
`unknown_action`, the bounce `MAX_ACTION_BOUNCES` already bounds.
`materialsAgent` keeps both tools (it has no catalog), and `instructions.py`,
the single-agent loop's cheatsheet, is unchanged.

Why: most of the builder's prompt was teaching it to write Fusion API Python,
and nearly every build failure this file records is in hand-written script
(units, invented members, delete loops, wrong faces). The catalog's templates
carry the outcome guards; a script carries none.

| builder prompt | before | after |
|---|---|---|
| system instructions | 69,924 | 9,885 |
| prose plan | 103,176 | 43,568 |
| fully marked (every action) | 82,856 | 43,568 |
| a 6-action mug plan | — | ~18,200 (58% under prose) |

The prose and fully-marked figures are now equal because a prose plan names no
action and so shows every action's slots. A real marked plan names a handful,
and only those get full slot detail.

Removed with it: the script-writing sections of `agents/geometryAgent.py`,
`pipeline._trim_recipes`, `_TOPICS` and the region sentinels. The planner and
reviewer prompts used to say "a step in prose is built by hand"; they now say
the builder runs only actions. Test floors lowered where checks of the removed
material were deleted: `test_actions` 1560 → 1520, `test_cheatsheet`
279 → 235, `test_pipeline_flow` 334 → 331.

**Not yet measured in a live run.** Whether the planner's plans are covered
well enough by the catalog for builds to finish without bouncing is the open
question.

## Contact is not connection, and the surface has an angle

Reported as *"the handle either doesn't meet the body of the mug, or the handle
goes through"*, and correctly as *"it's not just an issue with mug handles,
it's more global"*. Those are not two bugs and they are not about mugs. They
are one mistake — **aiming an attachment at a SURFACE, which has no thickness,
instead of at an OVERLAP** — and the two halves are the same plan seen from its
two ends.

**Everything below this line was executed against Fusion 2704.1.53**, and the
run corrected three claims that had been reasoned out and were wrong. Read the
corrections as the point of the section, not as footnotes: two of them were the
load-bearing justification for mechanisms that had already shipped.

### What the geometry actually is

A swept handle does not end at its centreline. The solid ends on a **DISC
perpendicular to the path's tangent**, so its deepest edge sits
`section/2 · tilt` further into the wall than the centreline does, where
`tilt = sqrt(1 - (n·t)²)` for the wall's outward normal `n` and the path's unit
tangent `t`. On an ordinary mug handle that term is worth about **1.1 mm**,
which is enough to invert the verdict on any end within a millimetre of the
surface. `design_checks._cap_bite` computes it; `fusion_actions.sweep_handle`
computes the same quantity from the other side.

Measured, one scratch document per sample — a Ø11 bar swept onto a Ø85
cylinder, ends at z=20 and z=80, bulging to x=80:

| centreline at r | 43.0 | 43.4 | 43.5 | 43.6 | 43.8 | 44.0 |
|---|---|---|---|---|---|---|
| `_cap_bite` | +1.14 | +0.08 | +0.07 | −0.05 | −0.28 | −0.51 |
| Fusion bodies | 1 | 1 | 1 | **2** | **2** | **2** |

**The sign of the arithmetic and Fusion's own fuse/no-fuse boundary agree to
0.05 mm.** That is the only reason any of this is arithmetic rather than a
guess, and it is what the whole section rests on.

### The three corrections

**1. A join that fuses nothing leaves TWO BODIES, not one body in two lumps.**
This was the stated justification for exporting `disjoint_lumps`, and it is
false. A sweep-with-join whose ends stop short leaves a second body with the
target's volume unmoved; `combine` on two disjoint solids leaves two bodies as
well. So `_body_count_findings` is what catches that case — and its advice was
actively wrong for it, telling the builder to *"combine them afterwards"* when
a boolean cannot fuse what does not overlap and would leave two bodies again.
It now names the cause. `disjoint_lumps` is kept for the reason
`_literal_in_typed_slot` is kept: the claim is certain, the false-positive rate
is zero by construction, and a check that never fires costs nothing — but it is
no longer described as what guards this.

**2. A centreline parked exactly ON the surface FUSES.** The first version of
`_attachment_findings` blocked it on the grounds that "a surface has no
thickness to hit". At r=42.5 on a Ø85 cylinder Fusion fuses and the body gains
10,427.7 mm³, because the tube's end cap reaches 1.1 mm further in. That was a
**false positive on correct work**, which is the failure this file guards
hardest against, and it shipped in the first cut of this change. The check
compares the cap's bite now, not the centreline, and `ATTACH_MIN_BITE_MM` (0.5)
is the sliver band ABOVE the measured zero rather than a margin around it.

**3. The body count does not catch the reported defect either — one end can
fuse while the other hangs in mid-air.** This is the sharpest result of the
run. Building `EXAMPLE_PLAN`'s mug both ways and intersecting the handle with
the body to see *where* they actually share material:

| | shared lumps | where |
|---|---|---|
| ends at r=35.9 / r=40.0 (corrected) | **2** | z 13.8–24.4 (135.4 mm³) and z 76.2–87.0 (143.5 mm³) |
| ends both at r=40.0 (as it was) | **1** | z 76.5–87.1 (144.7 mm³) only |

Both report **one body** and **one lump**. The old form's lower end shares
*nothing* — it is the handle that does not meet the mug, and neither the body
count nor the lump count can see it, because the top end fuses and carries the
whole handle. **`_attachment_findings` is the only thing in the system that
catches it**, which is the argument for having it at the gate rather than
downstream.

### The scale of it in the record

Every logged mug tapers — `_form_findings` blocks a straight-sided revolve on a
plan that declared a taper — so the wall is at a different radius at every
height, and every logged plan states both handle ends at ONE radius anyway.
Across the 25 logged plans that state a handle path, 50 attachment ends:

| | ends |
|---|---|
| never reach the wall at all (D5, blocking) | **29** |
| reach PAST the inner surface (D4, blocking) | **10** |
| bite under half a millimetre (advisory) | 1 |
| sound | 10 |

Every one of the 25 plans has at least one bad end and seven have one of each —
literally "the handle misses, or the handle goes through", in the same plan.
That is the defect rate of the plans, not the error rate of the check.

**The worked example carried it, which is why every plan has it.**
`designPlannerAgent.EXAMPLE_PLAN` — the artifact six logged plans transcribed
verbatim — put its arc at `(40,0,20)` to `(40,0,81)` on a Ø85→Ø72 body and
asserted in its own step 3 that *"both ends sit inside the wall so the join
takes"*. The wall is at r=37.4 at z=20. It now reads `(35.9,0,20)` through
`(80,0,50.5)` to `(40,0,81)` — **two different radii, each 1.5 mm inside the
wall at its own height** — and the table above is the proof that the change is
real geometry rather than a tidier number.

### The concept, which is what actually shipped

`design_knowledge.ATTACHMENT` states it once for every agent that decides a
design, in the vocabulary of any attachment rather than of handles: a lug, a
boss, a rib, a spout, a foot, a bracket arm. Two solids that do not share a
volume are two solids. So the piece runs INTO the body by 0.4–0.6 of the wall,
never measured off the arriving piece (half a Ø12 bar is 6 mm; a mug wall is
3.5), and the radius it is measured from is `r(z) = r_foot + (r_rim - r_foot)
z / height`, evaluated **per attachment**. Then two strategies, and the plan
says which:

- **A. LAND ON THE SURFACE** — compute `r(z)` at each end, sink it in, and aim
  along the wall's normal rather than straight in (`dx = embed / cos α`).
- **B. OVERLAP AND TRIM** — run the piece deliberately too far in, join it, and
  **re-cut the space that had to stay clear**. This is the general answer and
  needs no taper arithmetic at all. clear_void is that operation, and what
  makes it something a plan can commit to **in advance** is that on geometry
  which landed correctly it removes **nothing**: measured, Fusion raises on a
  cut that meets no material, the template catches it and reports *"the void
  was already clear"*, and that is a PASS.

Both cheatsheets carry it as a fundamentals section (`JOINING ONE FORM TO
ANOTHER`), outside any `<<recipe:>>` region, because `run_script` is the
ordinary path. **That was written before it was true of both**: for a long
time the section existed only in `geometryAgent`, and the single-agent sheet
had the arithmetic folded inside its SWEEP recipe, where a build attaching a
lug or a boss never read it. It is in both now and `test_cheatsheet` pins it —
see **The two cheatsheets had drifted** below.

### Two more things the live run taught

**A shell offsets along the surface NORMAL, so a tapered vessel's interior is
`r(z) - wall / cos α`, not `r(z) - wall`.** On the example mug that is 3.5082
against 3.5, and the 0.008 mm is not academic: cutting the cavity at the naive
figure shaved **168.77 mm³** off the wall and clear_void reported it as an
intrusion, while the normal-offset figure found nothing to cut. Any code that
derives an interior radius from a tapered exterior needs the `sec α`.

**`groove` had the identical defect and the self-test found it.** It read
`r_surface` off the BOUNDING BOX — the widest section — and its own comment
claimed the error was in the safe direction. That is true of a cut and false of
a raise: on a Ø70-rim / Ø62-foot tumbler the box reads r=35 while the surface
at z=12 is at r=31.4, so the raised band landed 2.6 mm clear of the material
and left a floating ring (**bodies 1 → 2**, caught by its own guard). It now
takes `surface_dia_mm` — the diameter at the ring's own height — exactly as
the old sweep_handle and clear_void do. That is the same concept found in a third
place by running it, and it is the reason to believe the concept generalises
rather than the handle being a special case.

### It happened again, and the check was silent — 20260825_203551

Reported again as *"the handle doesn't fully meet the body"*, on a run whose
design gate returned **zero findings**. Two separate causes, and the first is
the one worth remembering.

**The plan stated its path in the parameter names it had just been asked to
declare, and `_POINT` needed numerals.**

    start point at (handle_sweep_radius,0,handle_attach_low_z), mid point at
    (handle_sweep_radius+10,0,(handle_attach_low_z+handle_attach_high_z)/2)

That is the FULLEST form this file asks a planner for — three points, every
number traceable to a declared parameter — and it matched nothing, so
`_handle_geometry` returned None and every handle check went quiet. The arc's
ends sit at **r=85.5 against a wall at r=45**: forty millimetres of thin air,
and the gate passed it. `handle_sweep_radius` was the planner's own name for
the BULGE (45 + 35 + 6 = 85.5, correctly derived) used for the ends as well.
The section was written `a circle of diameter handle_section` — no Ø anywhere
— so that failed too. This is the same trap `_section_from_parameter` already
records, one field over: **the plan is asked to name its parameters and then
penalised for using them.** A later commit had already noticed it in passing
(the note above `_MEMBER_NOUNS`) and worked around it by reading the parameter
table instead of fixing the parse.

`_points_in` resolves names and arithmetic against the plan's OWN table
through `ast`, never `eval`, and never invents: a name the plan did not
declare makes the coordinate unreadable and the point is dropped, exactly as
before. `_section_plain` reads the Ø-less form. **Both are scoped to the step
that sweeps**, and that scoping is load-bearing in both directions — resolving
names made every point in the plan readable, including the REVOLVE step's own
half-profile, which sorts ahead of the handle's arc and is what `points[:3]`
would otherwise read as the handle; and a bare "diameter X" matches the foot
recess and the body just as happily as the bar.

Replayed over all 60 logged plans: **8 handles that never parsed now do, 7
plans gain findings, 0 lose any.** Every new finding was checked by hand — two
handles 5–6 mm clear of the body, two envelopes that forgot the handle, one
per-end pair that still misses its own taper — and all seven are real.

### A join can be real and still read as a gap

The second cause is that the action BUILT it, and everything passed. The
builder ignored the plan's bad coordinates and called the old sweep_handle with
`attach_dia_mm: 90` — correct — and got one body, genus 1, a real shared
volume. The render still shows the handle meeting the mug along a crease
rather than growing out of it.

The arc is the reason. `handle_span 50` over `handle_depth 35` on a Ø12 bar is
a **236°** arc: its end caps lean 2.82 mm, the tilt eats the whole allowance,
and the solver lands on its floor at **0.60 mm** of overlap.
`design_knowledge.ATTACHMENT` asks for 0.4–0.6 of the wall — 1.6–2.4 mm here —
so the action was delivering a quarter of what the knowledge states, and
nothing said so. Measured on Fusion 2704.1.53, contact patch per end:

| | embed | cap tilt | arc | contact |
|---|---|---|---|---|
| span 50, depth 35 (the run) | 0.60 | 0.469 | 236° | **110 mm³** |
| span 76, depth 35 | 2.00 | 0.123 | 194° | **216 mm³** |

Half the contact, for a handle that met every other check. The action now
reports it and names the span that squares the cap up — `2 × (depth +
section/2 + 0.4 × wall)`, which is where sagitta equals half-chord — and the
clear_void alternative, which has no tilt term at all. Taking the advice was
verified end to end: span 76 doubles the shared volume, **235.6 → 432.7 mm³**
over both ends, and silences the report.

**Reported, never refused, and that is the whole judgement here.** A closed arc
is what HUMAN_FACTORS' own minimum produces — ≥45 mm of span over ≥25 mm of
depth is past a semicircle once half a section is added — so raising would be
the guard that no correct mug can satisfy, which is precisely the failure the
tilt rule replaced. A closed arc cannot be landed deeply by strategy A at all;
that is the case strategy B exists for, and it is now said where the builder
reads it.

### A warning is not a mechanism — 20260825_231559

Third report of *"the handle doesn't fully meet the body"*, and this time the
system had already worked it out. The action printed, twice, in these words:

    SHALLOW JOIN: 1.13 mm of overlap where 1.60 mm (0.4 x wall) is what a join
    wants ... The handle will meet the body along a crease rather than growing
    out of it. Either widen the span to about 85 mm ... or run the ends
    deliberately deep and call clear_void afterwards.

and the builder went straight on to the next step. **The diagnosis was right,
the remedy was right, and nothing was obliged to act on either.** That is the
lesson: an advisory that is ignored is indistinguishable from no check at all,
and this one had been made advisory deliberately.

**The cause is the arc's SHAPE, not where its ends are put.** A swept end stops
on a disc square to the PATH, so the further the arc is from a semicircle the
harder that disc leans, and the lean digs past the centreline out of the same
wall the overlap needs. This plan stated both ends 0.5 x wall inside the
surface — exactly what `ATTACHMENT` asks — and still got 1.13 mm, because its
62 mm span over a 35 mm reach on a Ø12 bar leans 1.87 of the 4 mm wall. No
attachment radius fixes that.

    span (between attachment centres)  ~=  2 x (clear depth + half the section)

is where sagitta equals half-chord, the lean vanishes, and the whole embed is
available. A handle 35 deep on a Ø12 bar wants ~82 mm between its ends, not
50 — **and that makes the OPENING bigger, never smaller**, so nothing
ergonomic is traded for it. `design_knowledge.ATTACHMENT` now states the
overlap as the DEEPEST POINT rather than the centreline, and states that a
loop's span and its depth are one decision.

Three things changed, and the order matters:

- **the old sweep_handle REFUSES** an arc that cannot bury 0.4 x wall of centreline,
  instead of reporting it. It names the span that squares the caps up, the
  shorter reach that shortens that span, and `attach_mode='overlap_trim'`.
- **`attach_mode='overlap_trim'` makes strategy B something the ACTION can
  do.** Before it, the only answers to a closed arc were "build a crease" or
  "refuse", and the first is what shipped three times. It drives both ends a
  whole wall THROUGH the surface — the join cannot miss, the lean stops
  mattering because the leaning cut face finishes inside the material and is
  removed — and says outright that clear_void must follow. Measured on the
  failing run's own geometry: **821 mm³ of shared material against `land`'s
  246**, with clear_void taking back the 63 mm³ that reached into the cavity.
- **The gate blocks it too**, on the same arithmetic (`_reachable_embed`), so
  it is caught before any build spends a step on it.

**`EXAMPLE_PLAN` carried this one as well** — the third defect found in the
artifact six logged plans transcribed. Its 61 mm span left 1.47 mm of embed
and, with the lean, **0.25–0.34 mm of wall** between the handle joint and the
cavity. At the corrected 77 mm span that is **1.25–1.29 mm**, roughly four
times as much, for the same 35 mm depth and the same Ø11 bar. The contact
patch grows 279 → 311 mm³, but the remaining wall is the number that matters.

**The breach guard is gone, and its absence is a result.** With the cap
budgeted at 0.75 x wall and anything under 0.4 x wall of centreline refused,
the cap edge is arithmetically incapable of reaching the wall — driven over
every (wall, section, lean) combination, the worst surviving cap edge is
exactly 0.75. The old guard could no longer fire, and a branch no test can
fail on is worse than no branch. `test_actions` pins the invariant instead, so
if either constant moves the check comes back with evidence rather than by
assumption.

Replayed over all 63 logged plans: **6 gain the new finding, 0 lose any**, and
each was checked by hand — four handles whose arcs cannot bury their ends, and
the two rounds of the run that prompted this.


## Everything this system could build was ONE BODY

Every action above this line evolves a single solid in the root component, and
`combine` — a boolean — was the only sense in which two things could be
related. So a whole class of object was not merely hard to build here, it was
**inexpressible**: a box with a lid that opens, a hinged case, a knob on a
shaft, two halves that screw together, anything with a moving part. A lid
modelled as part of its box cannot be opened, printed or assembled, however
correct its shape.

**The defect has no witness anywhere else in this system, which is the whole
argument for the work.** Two parts hinged together and one lump with a line
modelled on it are the same bodies in the same places: `bbox_fill`,
`base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`, `through_holes`,
`disjoint_lumps` and the envelope are all computed per body and read
identically for both. A lid that cannot open passes every check in
`design_checks.py`.

### The precondition, which is most of the risk

**`export_design_state` walked `root.bRepBodies` and nothing else.** The first
body moved into a component would have vanished from the state — and with it
every measured check named above. Not one would have FAILED; they would all
have gone quiet, which is the silently-inert failure this file already records
twice (a stale add-in making D4 and D6 inert; a string `design_intent`
returning a clean sheet from every check in `check_plan`). **Shipping the
assembly actions without the export would have been strictly worse than
shipping nothing.**

The export now walks `root.allOccurrences` after the root's own bodies, tags
each body with the part it belongs to, and adds `components` and `joints`.
Three things are load-bearing:

- **Proxies, not native bodies.** `occurrence.bRepBodies` reports geometry
  through the occurrence's transform; `occurrence.component.bRepBodies` would
  report every part sitting at the origin on top of each other. Every measured
  check reads a bounding box, so a part moved 50 mm up has to measure as 50 mm
  up.
- **`allOccurrences` is flat and recursive**, so a part nested in a
  sub-assembly is reported once rather than missed, and a component instanced
  twice yields its bodies twice — correct, because two instances are two
  physical parts.
- **A design with no components reads exactly as it always did.** `components`
  and `joints` come back `[]`, `component` is `None` on every body, and
  `format_state_for_prompt` prints nothing new. That is every logged run in
  the record.

Joint motion is read as an **integer** and mapped, never by member name: this
add-in's log carries 41 failures of a documented `VisualStyles` member that was
simply absent on that build, which is why `_enum` exists. An unknown integer
degrades to `"type_7"` rather than to a wrong word.

### The actions

Five new ones, and the shape of the addition matters as much as the count:
**not one existing template changed.** Every action still builds into `root`,
still finds bodies by `root.bRepBodies`, and still reports what it always did.
A part becomes a part *afterwards*, by being moved — which is why
`make_component` takes bodies rather than every body-maker taking a component.

| | |
|---|---|
| `make_component` | built bodies become a named PART, optionally positioned and grounded |
| `joint` | two parts, and what one may DO relative to the other |
| `pin_socket` | the printed-assembly join: a pin, a matching socket, a real clearance |
| `extrude_polygon` | a regular N-gon prism — the catalog had no faceted body at all |
| `slot_cut` | an obround slot, the join that can be ADJUSTED after it is made |

`extrude_rectangle` also gained `base_z_mm`, which revolve_profile and `loft`
already had. Without it two rectangular parts both extruded from the origin and
occupied each other, so an assembly of blocks — a box and its lid — could not
be expressed at all. At `base_z_mm == 0` the template sketches on
`xYConstructionPlane` exactly as before, byte for byte: the offset branch is
only reached when a caller asks for one, so the path that has executed against
real Fusion is not rerouted for the benefit of a slot it does not use.

**Two real defects were found writing this, and both are about multiple
bodies:**

- **A cut or join extrude consumes every body it passes through** unless its
  participants are named. Harmless for as long as a design was one evolving
  solid; destructive the moment it is two. In `pin_socket` it is the whole
  action's correctness — the pin stands in exactly the space the socket is
  bored out of, so an unscoped JOIN fuses the two halves of a two-piece
  assembly into one body and reports a healthy volume gain. `slot_cut` and
  both `pin_socket` extrudes set `participantBodies`.
- **`make_component` cannot trust `moveToComponent`.** It returns a Boolean
  nothing reads, and a call that quietly did nothing leaves the bodies in the
  root, the component empty, and every later `joint` referring to a part with
  no geometry — an assembly that looks built and is not. It checks the root
  count dropped by exactly the number asked for AND that the component holds
  something, and raises otherwise. This is `shell_body`'s thirteen cheerful
  successes arriving through a different action.

**`joint` states the assembly rather than rearranging it**, and that is the
subtlest thing here. A construction point added to a component is in the
COMPONENT's coordinates, and a joint ALIGNS the two geometries it is given — so
a joint stated in world coordinates and added naively silently drags one part
onto the other, leaving a complete, valid, jointed assembly with a part in the
wrong place. Every measurement of the bodies still reads healthy, because the
geometry is untouched and only its position is wrong. The template converts the
origin into each part's own space and then **checks that neither part moved**.

The offset in `make_component` is the one call Fusion's parametric mode can
refuse outright, so **the ordinary path never makes it** — `dx or dy or dz`
guards it, every body-maker already takes coordinates, and when an offset *is*
asked for the result is verified against the geometry rather than assumed from
the call not raising. That is the lesson `documents.add()` taught, where the
call returned happily and the document had not activated yet.

### The knowledge and the checks

`design_knowledge.ASSEMBLY_FIT` states the concept once: a part is one piece
that leaves the machine on its own, a joint is what it may do, exactly one part
is grounded, and a clearance is a real dimension with a ladder behind it
(0.1 press / 0.2 slip / 0.35 free, **per side**, never as a diameter). It is
composed into the reviewer rubric as well as the planner knowledge — the narrow
exception `MEMBER_STRENGTH` already makes, for its reason: the gate is the
stage that judges whether a design works, and an assembly is the case where
"one body" is the defect.

**Every new check is ADVISORY, and by this file's own tiering rule it has to
be.** No logged run has ever built an assembly, so there is no observed case
behind any of them, and a blocking finding with no run behind it spends a
replan on a hypothesis — the argument `_spec_conflict_findings` and
`_articulation_findings` already make.

- **`_assembly_findings`** is scoped to plans whose steps NAME
  `[make_component]` or `[joint]`, the discipline `_action_findings` already
  follows. A check triggered on prose — "hinge", "lid", "two parts" — would be
  reading intent out of vocabulary hundreds of single-part plans use, with no
  way to measure the false-positive rate because the record contains no
  assembly to measure against. A marker is a plan stating outright that it
  intends a part; if the state then holds none, the two disagree, and that is a
  fact rather than an inference. Silent when `components` is absent entirely —
  an older add-in cannot answer, and reading "could not tell" as "there are
  none" is what turns a check into a false alarm.
- **`_clearance_findings`** speaks only in the TOO-TIGHT direction, and that is
  what makes it safe rather than what makes it weak. A clearance of zero is
  unambiguous: the faces are nominally the same size and the pieces weld. The
  other end has no such reading — a 30 mm "clearance" is almost certainly a
  finger gap wearing a fit word, and `HUMAN_FACTORS` sizes those at ≥ 25 mm
  against ASSEMBLY_FIT's 0.2, two orders of magnitude apart under the same
  word. `_FIT_NOT` is what keeps `handle_clearance` out of it.
  It reads the parameter table **raw** rather than through `_parameters()`,
  which is the one place in that file this is right: that helper yields only
  POSITIVE numbers, correct for every other caller and fatal here, since zero
  is precisely the value being caught. Going through it made the check silent
  on the exact defect it was written for.

### A suppressed joint is a joint to every check, and the assembly is frozen

Sweeping the state export for fields nothing reads — the `top_opening_mm2`
shape — turned up three in the assembly half, and they are three different
answers.

**`is_suppressed` was the gap.** `_assembly_findings` reports a plan that
names `[joint]` and built none; a design holding ONE joint with Fusion's
suppression flag set passes that branch, and every other measurement here
passes it too, because the bodies are exactly the shapes they were asked to
be. The parts are filed, the joint exists, and nothing may move. It is the
one field that decides whether an assembly is an assembly, and it had been
exported and printed since assemblies landed with no check reading it.

Certain rather than heuristic — Fusion states suppression outright, so there
is no threshold and no inference — and **advisory anyway**, because the tier
is set by the record and no logged run has ever built an assembly. Named
only when EVERY joint is suppressed: a mechanism may legitimately carry a
switched-off joint beside working ones (an alternate constraint, a joint kept
for a variant), and reporting that is a fault found in an assembly that moves
perfectly well. All five mutations fail `tests/test_design_checks.py`,
including the one that matters most — firing when ANY joint is suppressed —
and the two that read an absent or `None` flag as suppressed, which would
report every assembly built through an older bridge as frozen.

**`origin_mm` is the opposite finding, and the comment was the defect.**
`_component_info` said in its own words that *"two components both reporting
the origin is the signature of an assembly that was created and never
positioned"*. That is backwards for the way this system builds: **eleven
catalog actions place their own geometry by a z coordinate**, and
`make_component`'s offset call is guarded by `dx or dy or dz` because
Fusion's parametric mode can refuse it outright — so the ORDINARY, CORRECT
path files parts that are already in the right place and leaves every
occurrence transform at the identity. A check written on that signature
reports a fault in every correct assembly this system can make, which is the
failure this file guards hardest against. The comment is corrected and a
false-positive case pins it, so the check it invited cannot be added by
someone reading the old sentence.

**`edge_count` is the third, and it is genuinely description.** Exported,
printed, read by nobody, because `_genus` counts the edges itself. That is
what forced the measurement/description split below.

### A rolled-back feature is in the timeline and on no body

The fourth collection, and the last one the sweep reached. `is_rolled_back`
has been exported since the timeline was and was printed nowhere. Fusion
applies a feature only while the timeline marker sits **past** it, so an entry
behind the marker is listed and touches nothing — and the state said
`Fillet1(FilletFeature)` about a part that is sharp on every edge.

**Two timeline readers took the entry as proof the feature was built.**
`_finishing_ran` gates the blocking D1 and `_hollowed` gates every cavity
check, and both asked only *"is there a fillet anywhere in this timeline"*. A
rolled-back fillet therefore made a BLOCKING check go quiet on a part that
genuinely lacks the feature — a false negative, which is the quiet direction
rather than the loud one, and still a check reading its evidence wrongly.
`_applied()` is the filter, used by both.

**Only an explicit `True` counts.** An add-in too old to export the flag sends
it absent, and reading absent as rolled back reports every part built through
an older bridge as unfinished — the direction that actually costs a correct
build. Both mutations fail.

Nothing in this system moves the marker — a grep across the catalog, both
cheatsheets and the add-in finds one occurrence, the export itself — so this
is silent on every run the system drives for itself. It speaks for a document
the user had rolled back, which `AI_CAD_FRESH_DOCUMENT=0` allows a run to
build into.

**And the two exports disagreed about the flag's type.** `_joint_info` wraps
`isSuppressed` in `bool()` and `_timeline_info` did not, while every reader
tests by identity against `True` — so a truthy non-bool out of SWIG would be
read as applied by one caller and rolled back by another. Wrapped now. Worth
knowing because until a case distinguished them, `is not True` and a plain
`not` were EQUIVALENT MUTANTS: the mutation ran, nothing failed, and the
reason was that no value in the fixtures could tell the two spellings apart.
The case that separates them pins which way an unrecognised value falls.

### The two lists named the same part differently

Found in the same sweep, in `format_state_for_prompt` rather than in a check.
The Parts list was labelled by `component_name` and the Joints list states
its ends as `occurrence_one`/`occurrence_two`, which are occurrence names —
so two adjacent lists named the same part `LidUnit` and `LidUnit:1`, and a
reader could not match a joint's end to the part it moves. Worse for the case
the export is explicit about: **a component instanced twice is two physical
parts** and printed the SAME label twice, while the joints told them apart.
Both the state text and `_assembly_findings`' empty-part sentence now name
the occurrence.

The fixture is why this survived. `GOOD_PARTS` carries no `name` key at all,
so the fallback fires and the check passes whichever field is read — the
vacuity this file keeps recording. The case that catches it is a component
instanced twice with one instance empty, where naming the component cannot
say which.

**And the Joints list was nested inside `if components:`**, so a state
carrying joints and no components dropped every one of them in silence. The
joints are the half of an assembly no measurement of the bodies can recover,
which is the entire argument for exporting them; five checks fail when it is
re-nested.

### What is NOT true of this yet

**SUPERSEDED — every assembly action has now been executed, and two of them
were broken.** See **The catalog was finally run against real Fusion** above:
`joint` died on its first call in a parametric design and again on the grounded
part, and `unfile_component` left two of every body. What this paragraph said
when it was written was that no assembly action had run against real Fusion,
and it was exactly right to insist on it. What was proven WITHOUT Fusion is
still worth stating, because it is what a session with no Fusion can reach:
all 23 templates render, parse, and pass `check_script`; the
arithmetic and every outcome guard are executed against stubs in
`test_actions`; and 35 mutations of the new mechanisms were confirmed to fail
the suite — including four that were MISSED on the first pass and are recorded
in that module (a grep for the joint's move-check that its own explanatory
COMMENT satisfied, a fake that read a block's landing off the arguments rather
than off the plane the template chose, a `make_component` fixture answering
`itemByName` from the request itself so a missing body could never be reported,
and a tier check whose single case never reached three of the four branches it
claimed to cover).

`fusion_selftest.py` carries the group that would prove the rest — two parts,
pinned together and hinged, declaring **0 loose bodies, 2 parts, 2 bodies
inside those parts, 1 joint**. Those four counts are asserted together on
purpose: 0 root bodies is what a finished assembly looks like AND what a group
that built nothing looks like, and each of the other three rules out a
different silent failure (0/2/0/1 is two empty parts hinged to each other,
2/0/0/0 is `make_component` reporting success while moving nothing). Every
group that declares no assembly now asserts it has **zero** components, so an
action that quietly created one is caught in a group that never mentions them.
**Run `python fusion_selftest.py` with Fusion open before citing any of this as
working.**

The usual measurement this file demands of a new check — replay it over the
logged record and report the false-positive count — **could not be made**:
`self_correction_logs/` is gitignored and absent from the checkout this was
written in. What stands in its place is weaker and should be read as such: the
new checks are silent across every corner of every family range in
`test_design_checks`' existing false-positive sweep, and silent on plans whose
prose is full of hinges and lids. Replay them over a real record before
promoting any of this to blocking.

### Filing a part is a ONE-WAY DOOR, and the error says the opposite

Found by auditing what had just been shipped rather than by a run, and it is
the defect the assembly work introduced. **15 of the 23 actions find their
body with `root.bRepBodies`**, and `make_component` moves it out — so once a
part is filed, every one of them answers `no body named 'Lid'`.

That message is **false**. The body is in the design; it is no longer in the
root. And the obvious reading of it is the destructive one: a builder told a
body does not exist builds it again, which leaves a duplicate beside the
original rather than fixing anything.

**It bites exactly where it costs most.** `build_and_review` runs analysis,
then critique, then **rebuilds on the same document** — so every rebuild of a
design that has filed its parts meets this, and the review loop is the
mechanism this file's whole budget architecture exists to protect. A critique
saying "make the lid thicker" was unactionable by construction.

Three answers, at three different costs, and the order is deliberate:

- **The error tells the truth, for no agent call.** `explain_fusion_error`
  reads the state — which now carries each body's `component` — and answers
  with where the body actually is, that a second body of the same name is a
  duplicate rather than a fix, the way back, and what *is* loose in the root
  so the next step has somewhere to go. Answered from the STATE rather than by
  parsing the message, which is what makes it general: `pin_socket` and
  `combine` word their failures completely differently and both get it, as
  will any action written later. This is the push-knowledge bargain
  `param name is not valid` already makes — the answer is on disk before the
  error arrives.
  **Scoped to a body LOOKUP failure**, and that scoping is load-bearing: a
  fillet that fails on a filed body for a radius reason names that body too,
  and without the scope the harness answers "THE BODY EXISTS" to a builder
  whose problem is the radius. Every check written against the diagnosis
  passes with the scope deleted, because the obvious negative case (`Bad index
  parameter`) names no body at all; the case that catches it is a real failure
  *on* a filed body.
- **`unfile_component` is the way back**, and the inverse of `make_component`.
  **The Fusion API for it is not known here**: `moveToComponent` is documented
  as taking an Occurrence and the root is a Component, so the obvious spelling
  may simply be refused. Both plausible routes are tried and the result is
  **counted** — a part reported as dissolved whose bodies are still inside it
  sends the next step straight back to the error that started this. When
  neither route works it says so and names what to do instead (build the
  replacement as new bodies and file a new part), rather than reporting a move
  that did not happen. A part that could not be *deleted* afterwards is a NOTE
  and not a failure: the bodies are back in the root, which is what the caller
  needed.
- **`_filing_order_findings` catches it at the GATE**, where it costs no agent
  call and no build step — a plan whose step 6 fillets a body its step 4 filed
  has written a step that cannot run, and that is arithmetic over the markers
  rather than an inference. The root-scoped action list is **derived from the
  catalog** rather than written out, so an action added later is covered the
  day it lands and a renamed one cannot leave a stale name behind. An
  `[unfile_component]` step clears the record **wholesale** rather than for
  the names it mentions: an unfile step names the PART, a plan's steps are
  prose, and there is no reliable way to tell which quoted word is a part and
  which is one of its bodies — clearing everything can only make the check
  quieter, which is the right direction to be wrong in.
  **TWO BRANCHES, TWO TIERS, and the split is the tiering.** The NAMED branch
  BLOCKS: the step quotes a body a specific earlier step filed, so there is no
  inference in it — the plan itself says which body and which step, and an
  `[unfile_component]` clears the record wholesale. Replayed over 125 logged
  plans it fires **16 times across 4 runs** and every one is a step that
  cannot run. The INFERRED branch — a geometry step after filing that names no
  body still in the root — stays ADVISORY, because it reasons from an ABSENCE
  and that has a measured false positive: `20260911_131053`'s step 8 cuts a
  pocket in `'LipBlank'`, which IS still in the root, and names it without
  quotes. 7 findings over 3 runs, 1 of them wrong.
  **Promoted 2026-09-12, on the condition this entry itself used to state.** It
  read *"the tier is set by the record and no logged run has ever built an
  assembly"* — and that stopped being true: PR #177 finished two hinged boxes,
  and `20260912_133121` then built a plan this check had **already diagnosed as
  unbuildable at step 10**, because the finding was advisory and
  `MAX_DESIGN_REVISIONS` was already spent. That is the whole argument, and it
  is the answer to "why does the build not get further" for an assembly.
  **Blocking cannot dead-end a build here**: at the revision cap
  `stage_design_gate` falls through with the findings handed to the builder,
  so the worst case is the rounds it already spends.

Both cheatsheets carry it as a fundamentals section, outside any `<<recipe:>>`
region, because `run_script` is the ordinary path and a rebuild is exactly
when a builder writing by hand meets this.

`fusion_selftest.py` gains the group that would prove the remedy: build a
body, file it, unfile it, **and then fillet it** — expecting **1 loose body
and no parts**. The fillet is the point. An unfile that "worked" while leaving
the bodies inside the component reports success and is only caught by the next
step failing, so the group ends with the operation that needs the body to be
genuinely reachable rather than merely reported as such. **That group has not
been run.**

### The per-part budget was measured and NOT built

The obvious next worry after the actions landed was that `MAX_PHASE_BUILDER_STEPS`
is a per-PHASE budget while an assembly is several parts, so the step cap
should scale with the part count. **The arithmetic says otherwise, and it says
so decisively:**

| | |
|---|---|
| `MAX_PHASE_BUILDER_STEPS` | 90 |
| one geometry phase at the record's 50.8 s/call | 4572 s — **85%** of the run budget |
| steps `DEFAULT_RUN_SECONDS` actually affords, whole run | **106** |
| assembly overhead, 2 parts (2 files + 1 joint) | 3 steps, **2.8%** |
| assembly overhead, 3 parts | 5 steps, **4.7%** |

Two things follow. **The step cap is not the binding constraint and has not
been for a long time** — the clock affords 106 steps for the entire run and
geometry alone is allowed 90, so the wall clock fires first whether the design
has one part or three. Scaling the cap per part would change nothing at all.
And **the per-part overhead is noise**: one `make_component` per part plus a
joint between them is 3–5 steps against a 90-step phase. An assembly is not
3x the work; it is the same bodies plus a handful of filing steps.

So the thing that actually needed fixing was never the SIZE of the budget, it
was what the run is left holding when the clock fires — and that is the
one-way-door problem above, not a number. A build stopped mid-assembly leaves
some bodies filed and some loose; before the state export those parts were
invisible, and before the truthful error the next step could not tell a filed
body from a missing one. Both are now reported.

Whether the clock itself needs raising for a multi-part design is a question
for real runs. Raising it here would be a threshold with no observed case
behind it, which is the objection this file already records against
`STALL_NO_PROGRESS_SCRIPTS` and against mandatory markers.

Two further limits worth knowing. `joint` covers rigid, revolute, slider,
cylindrical and ball — `planar` and `pin_slot` take two direction arguments
each and were left out to keep the new API surface small; add them when
something needs one. And `make_component` reaches bodies in the ROOT only, so
`pin_socket` and every other feature has to run BEFORE the parts are filed —
which is the order the cheatsheets now teach, and the reason they teach it.


## A cut has to leave something behind — 20260826_161310

Reported as the handle finally being right and *"the base of the mug removed as
a result"*. clear_void was called with `from_z_mm: 0` on a shelled Ø85 × 95
mug, cut from the very bottom, and took the 4 mm floor away with the handle's
overshoot. It printed **"19882.7 mm3 was sticking into it"** — the floor,
described as an intrusion — and reported success.

**The global fault is that every cut in the catalog asserted it removed
SOMETHING, and only `counterbore` ever asserted anything about what SURVIVED.**
That gap is silent by construction, because the two witnesses anyone would
reach for both read healthy on a cut that ate the part:

- the **body count** does not change — a mug whose floor is gone is still one
  body, it is a tube;
- the **volume** is *supposed* to drop, which is the entire point of a cut.

So the failure has no signature in either. Driven against Fusion 2704.1.53 it
turned out not to be one action's bug at all:

| | what it did | what it reported |
|---|---|---|
| clear_void `from_z_mm=0` on a shelled mug | genus **1 → 2**, floor gone, `base_footprint` 5674 → 1018 mm² | "19882.7 mm3 was sticking into it" |
| `cut_pocket` depth 13 into a 12 mm plate | genus **0 → 1**, cut clean through | "92% of the pocket removed" |

The second was found by looking for the same shape elsewhere, not by a report.

**What separates them is topology, and that is the fix.** A blind cut — a
pocket, a recess, re-cutting a void — must not change how many holes go
through the part; a through cut must add one. It is a COUNT, so there is no
threshold to argue over, and it says the one thing the volume cannot: whether
the part gained a hole nobody asked for. `fusion_actions.GENUS_FN` inlines the
add-in's own Euler–Poincaré arithmetic (the templates are standalone and have
nowhere to import from), and `test_actions` compares the two formulas as ASTs
so they cannot drift. clear_void and `cut_pocket` now refuse an increase;
`hole` refuses the absence of one, which catches a drill that stopped short or
clipped an edge and took a notch.

clear_void also gets the specific guard, because the general one fires after
the damage: **`from_z_mm` at or below the body's own lowest point is refused**
before anything is cut, read off the bounding box rather than taken from the
caller, and the floor left under the void is printed either way. All four
verified live: the reported call is refused with the exact reason, the same
void stated from the top of the floor builds and correctly reports nothing
intruded, the 13 mm pocket is refused, and the 5 mm pocket and the through
hole still build.

### The downstream check that was measured and NOT shipped

Nothing in `design_checks` noticed the genus going 1 → 2 either, and the
obvious fix is to compare the built genus against the loops the plan
describes. **Measured over the record, it does not work.** The permissive
form — genus above loops plus hole-ish steps — fires on **0 of 14** runs
*including the broken one*, so it would have caught nothing. The tight form —
a vessel gaining any hole beyond its handle — fires on **2 of 14**: the broken
run, and `20260819_185559`, a water bottle whose step 7 deliberately cuts a
through-hole in its lid. That is a fault reported in correct work at a 50%
rate, which is the failure this file guards hardest against.

The honest conclusion is that "is this hole meant to be here" is not decidable
from the state: a vessel may legitimately be drilled, and the genus does not
say WHERE the hole is. The action is the right place, it acts before the
geometry is damaged rather than after, and it is where the fix went. Do not
add the downstream version without a way to tell a lid's hole from a missing
floor.

### Status against real Fusion

`python fusion_selftest.py`, 2026-09-03, Fusion 2704.1.53 — **all 29 catalog
actions execute**, 192 checks pass, and the only failure that is about this
code is `pattern_rectangular`, the pre-existing quirk this file already
documents (6 elements for a 2×1 request) and deliberately refuses to fudge.
Six actions had to be fixed to get there and one self-test fixture was wrong;
see **The catalog was finally run against real Fusion** above. (The figures
this paragraph used to give — sixteen of seventeen actions — were a smaller
catalog's and are left here only as the shape of the earlier run.)

**Both of the groups that had never run have now run and both pass** — `a
fluted band` (the `flute_band` action) and `a stacked vessel`
(revolve_profile's `base_z_mm`), on Fusion 2704.1.53, 2026-09-03. See **The
catalog was finally run against real Fusion** above for the whole run.

**`flute_band` HAS now been executed**, on both its straight and its tapered
path, and both build and leave 1 body. The two things this paragraph said to
watch for both held: the extrude's **ObjectCollection of profiles** — the one
API shape no executed template already demonstrated — is accepted, and
`sk.profiles.count` does equal the number of circles drawn, so the merged-flute
guard does not fire on a band that is fine. Its arithmetic was already executed
against a stub in `test_actions` (where the cutter axis lands for a cut and for
a raise, the spacing, the merged-profile refusal, and all three outcome
guards); what the live run adds is the half that stub could never reach,
whether Fusion builds what the template describes.

**What was NOT exercised, and why.** The installed add-in points at the main
checkout, and re-running the installer from a worktree repoints Fusion at that
worktree — the hazard this file warns about, and it needs a Stop/Run in
Fusion's own Add-Ins panel afterwards. So the run above drove the LIVE bridge
with the client's paths aimed at the directory the installed add-in watches,
which executes every template and every probe unchanged but leaves the add-in's
own state export on the old code. `disjoint_lumps` therefore does not yet
appear in a real `get_state`. The shipped `_lump_count` was lifted out of the
add-in source by AST and executed against a live Fusion body on its own — 1 for
a solid, `None` for an object without the collection — so the function is
proved and only its wiring into the exported state is not. Reinstall and
re-run the add-in before citing that field from a real run.

All 13 mutations of this work fail the suite, including four that were MISSED on
the first pass: the perpendicular embed (invisible on a mug's 4° taper, so it is
driven on a steep cone where `sec α` is 1.118), the solved embed, the void's own
taper (asserted from the PROFILE it draws, since `r_bot` survives in the
rendering when the slot is ignored), and both `check_plan` / `check_geometry`
call sites, which every function-level assertion passed without.

### Two traps, and both were live

**A test that demanded the defect.** `test_cheatsheet` asserted the SWEEP
recipe's two arc ends sat at the SAME x — "the same depth in the wall" — which
is right only for a cylinder. Every vessel here tapers, so the assertion
required the recipe to teach one radius for two different walls. It now parses
the wall radius the recipe states per height (`r(12) = 36.82`) and checks the
DEPTH is equal while the x differs. The neighbouring profile check had the same
shape: `max(ys) == 0` on every `poly` is right for a body revolve and wrong for
a **cavity cut**, which legitimately starts at the top of the floor — it is
`<= 0` now.

**A parser that could not read the fix.** `_handle_geometry` found the ends as
"the unique pair of points differing on exactly one axis" — which is only true
when both ends are at the same radius, i.e. only for the defect. A correctly
stated handle differs on two axes and parsed as **nothing**, so the instruction
to state each end properly would have switched off the opening floor, the width
check and the vertical reach. `_ends_by_bulge` identifies the middle by what a
handle IS — strictly past both ends on the standoff axis, strictly between them
along the span — with the tiebreak that both ENDS land on the same wall, so the
pairing whose standoff values are closest is the arc. `_arc_reach` was
generalised to the circumcentre through three points for the same reason.
`HandlePath` carries `attach_lo` and `attach_hi`: **two** numbers, because the
wall has two radii.


## Every solid started as a sketch, and the sketch vocabulary was the narrowest thing in the system

Measured across the whole repo before this landed: **`poly()` — the one
profile-drawing helper — drew straight LINES only**, and no helper anywhere
could build a closed loop containing an arc. The builder's fundamentals taught
three 2-D primitives (a circle, a two-point rectangle, a line); arcs, sketch
fillets and splines were taught **only inside
`<<recipe:revolve_curved_profile,extrude_rectangle>>`**, which
`pipeline._trim_recipes` DELETES when a plan marks both — from the plan most
likely to need them, while that function's own docstring listed sketch
fundamentals among what is never cut. Of the catalog's actions, fourteen drew
a sketch, and between them they could express a rectangle, a regular N-gon, a
circle, an obround slot, one three-point arc and one fitted spline. **There
was no action for an arbitrary outline at all.** Every sketch was placed on an
origin plane or a Z-offset plane, so **a hole in the SIDE of a part was not
expressible**. `sketchEllipses`, `sketchTexts`, `sketch.project`,
`sketch.offset`, `geometricConstraints`, `sketchDimensions` and
`isFullyConstrained` had **zero occurrences** in the repo. And both cheatsheets
documented `profile_of(sketch, i=0)` — the parameter is `index` and the default
is `-1`, so a model writing `profile_of(sk, i=0)` got a `TypeError`.

### Three loop helpers, injected beside `poly()`

`arc_poly` takes the same point list where a point written `(x, y, bulge)`
CURVES the edge leaving it; `round_poly` rounds every corner into the profile;
`mirror_poly` states half a symmetric outline and draws the whole loop. Six
things are load-bearing:

- **The bulge is the SAGITTA in mm, positive to the LEFT of travel** — the same
  word and the same sign convention revolve_curved_profile already uses for a
  silhouette. A point with no bulge joins to the next with a line, so a list of
  plain pairs draws exactly what `poly()` draws and the helper is a superset
  rather than an alternative.
- **`poly()`'s refusals are FACTORED, not copied.** `_loop_points_problem` and
  `_crossing_problem` are shared, so the four helpers cannot drift on the two
  failures that build successfully and silently wrong.
- **`arc_poly` runs the crossing test over its arcs SAMPLED into 16 chords
  each**, and that is a detector rather than a proof — stated as such in its
  own docstring. What it catches is the case chords alone cannot: an arc swung
  across the shape whose points are in a perfectly good order. `profile_of`'s
  "closed into N profiles" refusal remains the backstop, and the mutation that
  drops the sampling fails the suite.
- **`round_poly` computes tangent arcs; it does not chase
  `sketchArcs.addFillet`.** `extrude_rectangle` does it the second way, has to
  re-read the line collection after every corner because `addFillet` TRIMS what
  it joins, and its loop can come up short and leave a part-rounded outline
  reporting success. An arc computed from the two edge directions cannot. It
  refuses a radius two neighbouring corners cannot share and NAMES the largest
  that fits, and it leaves a near-collinear vertex alone rather than drawing a
  degenerate arc there.
- **The corner's SIGN is the whole thing.** A corner rounded the wrong way is a
  BITE out of the part where a round was asked for, and it builds and reports
  success. The mutation that flips it fails the suite.
- **`mirror_poly` carries a bulge through the reflection UNCHANGED**, and that
  is not an omission: mirroring swaps left for right and the return leg is
  travelled backwards, so the two flips cancel. Negating it makes the two arcs
  bow the same way and the "symmetric" outline comes out a comma. Both ENDS of
  the half must sit ON the mirror line — that is where the reflected half joins
  back on, and a gap there is a loop that never closes.

**This is plane geometry, so it needed no live Fusion to prove**, unlike
`_is_planar` or `_base_span_mm`: every guard runs over the `(x, y)` mm pairs
the caller passed and raises before a single Fusion call. All 7 mutations fail
`tests/test_addin_helpers.py`.

### Six actions, and what each one made expressible

The catalog goes from 23 to 29.

| | |
|---|---|
| `extrude_outline` | any closed outline of straight edges and arcs, with an optional uniform corner radius |
| `revolve_outline` | a silhouette with STEPS in it — a bottle with a shoulder and a neck, a stepped shaft |
| `extrude_ellipse` | an oval; `sketchEllipses` had zero occurrences in this repo |
| `face_pocket` | a pocket or a round hole in a picked FACE — a side, an end, the underside |
| `emboss_text` | a label engraved into a face or raised proud of one |
| `pattern_circular` | N copies about an axis, asserting the EXACT count |

Five things are worth knowing before touching them:

- **`extrude_outline` and `revolve_outline` assert an EXACT volume, and that is
  what makes an arbitrary shape safe rather than merely possible.** An extrude
  is the outline's own area times the height and a revolved straight segment is
  a conical frustum, both closed-form — so the template computes what the shape
  must weigh and refuses anything else. A profile drawn at a tenth scale, a
  mirrored outline, a height in centimetres all build cleanly and report
  success, and every one fails that comparison. The area arithmetic is shoelace
  PLUS each arc's circular segment, signed by which side of its own edge the
  bulge falls on; ignoring the arc term under-states the tab in the fixture by
  186.5 mm² and fails nine checks.
- **`face_pocket` MEASURES which way is into the body.** Fusion chooses a
  sketch's own axes on a face, so the sign of the extrude is read back through
  `modelToSketchSpace` from a world point one depth below the surface. A
  guessed sign cuts outward into air, which removes nothing and reports
  success — and the mutation that hardcodes `+depth` was MISSED until the test
  compared the two sketch orientations rather than merely asserting the step
  built. The face itself is picked by which way it LOOKS, never by an extreme
  coordinate: that is the tie that shelled thirteen mugs down their own side.
  The rectangle's corners are placed on the FACE'S two world axes, so its
  orientation is a fact about the face rather than about whatever axes Fusion
  chose.
- **`emboss_text` is the first slot whose value may legally contain a quote,
  and that broke the template.** `repr("it's 350 ml")` is DOUBLE-quoted, which
  terminates any double-quoted f-string it is dropped into — so a label with an
  apostrophe was a `SyntaxError` before Fusion ever saw the script. The value
  is bound to `label` once and every message reads the variable. `test_actions`
  drives this GENERICALLY over the catalog rather than over the one action that
  has a text slot today, because the next action with a label will meet it.
- **`pattern_circular` asserts `after == before + count - 1`, never
  `after > before`.** This installation's RECTANGULAR pattern returns 6
  elements for a 2×1 request, reproduced with no project code in the way, and
  the weaker guard reads 6 as a success. The error says outright NOT to
  compensate by asking for a different number — that is the fudge this file
  already refuses once.
- **Two new slot kinds.** `points` is an outline (`x,y; x,y; ...`, a third
  number bulging the edge leaving that point) and `text` is a label a person
  reads. Both still render as Python LITERALS, never spliced, so the template
  engine is not a way to get free-form code back in through the side door.

### The sketch state was five fields, and none of them said whether it CLOSED

`name`, `plane`, `profile_count`, `curve_count`, `is_visible`. **A profile
count is downstream of closure and answers a different question**: a sketch
with a gap AND a stray circle in it still reports a profile, and a
deliberately open sweep path reports none while being perfectly correct. And
`8 curves` is the same number for a closed octagon and for eight loose lines.

Three fields now, and one walk that was missing:

- **`open_ends`** — how many points are the end of an ODD number of curves.
  Zero is a sketch whose open curves all meet end to end. It is the measured
  twin of the preflight's `_open_sketch_loop`, and it works where that one
  cannot: on coordinates that are not literals, and on geometry a previous
  step left behind. `None` rather than 0 whenever it cannot be told, the rule
  `_base_footprint_mm2` already follows — a read that silently failed must not
  report a broken sketch as a closed one. A curve with no ends (a circle)
  contributes nothing, and Fusion is not consistent about whether that access
  RETURNS None or RAISES, so both are handled; reading a raise as
  "unmeasurable" answers `None` for every sketch containing a circle, and that
  mutation was MISSED until a fixture raised rather than returned.
- **`curves`** — the breakdown by kind, because the total says nothing about
  which shapes the sketch can possibly make. Read with `getattr` per
  collection: this add-in's own log carries 99 failures of `adsk` members that
  were also documented, so a collection missing on some build costs that one
  line rather than the whole state.
- **`profile_areas_mm2`** — a profile COUNT says a region exists and nothing
  about WHICH one, and a loop that closed the wrong way reads identically.
  Bounded at 6 entries (the count stays exact) because a text sketch has one
  region per closed letter loop, and an uncapped list is dozens of numbers in
  a prompt whose growth this file measures as one of two causes of runs
  failing to finish.

**And the export now walks `allOccurrences`, as the bodies already did.** A
sketch inside a component was invisible to the state entirely, so a build that
filed its parts lost its sketches with them and the count silently DROPPED
rather than failing — the same shape as the body export before it was fixed.

All 9 mutations fail `tests/test_addin_helpers.py`, including the two missed
on the first pass (the raising circle above, and a degree test written as
"exactly two", which reports two closed loops meeting at a vertex as broken).
Both cheatsheets document the fields, and `test_contracts` pins that the
formatter RENDERS each of them — a field the state prints and no prompt
explains is a measurement that reaches nobody, which is this file's own
verdict on `top_opening_mm2`.

### "Bad index parameter" on a PROFILE said nothing about the sketch

It is the same word a body lookup gets: an index, no sketch, and nothing about
the gap. `explain_fusion_error` now answers it from the state — `open_ends` is
on disk before the error arrives, so this costs no agent call, the push bargain
`param name is not valid` already makes. It tells the two failures apart,
because they have different fixes: a sketch with loose ends needs an ENDPOINT
corrected, and one whose curves all meet and still close into nothing encloses
no area, where chasing an endpoint that is already right is wasted.

**Scoped to a profile lookup**, the lesson the filed-body diagnosis records:
a design that happens to hold an empty sketch fails at plenty of other things,
and answering all of them with "your sketch does not close" tells a builder
whose problem is something else to go and fix a sketch that is fine. A sketch
that HAS a profile is never named even when it carries loose ends — a closed
circle beside an open sweep path is exactly that, and the mutation reporting
every sketch was MISSED until that case was in the fixture.

### The preflight had no sketch-topology check at all

`check_script` could reject a nested unit conversion, a property called as a
method, a list where an `ObjectCollection` belongs and a member this Fusion
does not have — and said **nothing about whether the curves a script draws
actually close**. A hand-written `addByTwoPoints` chain with one endpoint a
millimetre out passed preflight and died in Fusion with
`RuntimeError: 3 : Bad index parameter`, which names neither the sketch nor
the gap. Three checks now, and the scoping is the whole of the argument:

- **`_open_sketch_loop` judges a sketch only when the script ASKS IT FOR A
  PROFILE.** An open chain is not by itself a mistake — a sweep PATH is
  deliberately open and the cheatsheet's own SWEEP recipe draws one — but an
  open loop yields zero profiles, so a `profile_of(s)` or `s.profiles` in the
  same script makes the failure certain. Four more ways it stays quiet, each a
  case genuinely undecidable from the source: a coordinate that is not a
  literal `p3d`, any other curve on that sketch, a loop helper on it, and
  **a point of ODD degree is what is reported, never a count of regions** —
  two separate closed loops are a washer, and two loops meeting at a vertex
  put four curve-ends on one point. The `!= 2` form of that test was MISSED
  until the touching-loops case was written.
- **`_raw_fillet_radius` rejects a bare number as a sketch fillet radius.**
  `addFillet` reads it in internal centimetres, like `createByReal` and unlike
  `val_mm`, so the millimetre figure builds a corner ten times too big and
  Fusion reports success — the claim `_raw_dimension_values` already makes for
  `createByReal`. Scoped to the LAST of the five positional arguments: the
  first four are two lines and two points, and flagging every argument reported
  four defects for one call and rejected `addFillet(l1, p1, l2, p2, mm(6))`,
  which is the RIGHT form.
- **`_list_for_collection_add` rejects a list into `sketchFittedSplines.add`,**
  which is the one curve constructor in the sketch API taking a collection
  rather than points, and answers a list with the same SWIG overload dump
  `createInput` gives. Scoped to that one member and to literals, exactly as
  `_list_for_object_collection` is scoped to `createInput`.

**Measured before shipping: 82 known-good scripts, 0 rejected** — every catalog
template (through the self-test groups, which render all 29 with real slot
values), every code block in both cheatsheets, and `FRESH_DOCUMENT_SCRIPT`.
That sweep is a standing check rather than a one-off, with a floor on the
corpus size, because an extractor that stops finding scripts asserts nothing.
All 10 mutations fail `tests/test_preflight.py`, including the two that were
missed on the first pass.

One branch was DELETED rather than tested: the topology scan used to skip a
method call named `poly`, and no such method exists — the loop helpers are bare
names and are handled where bare names are. A branch no test can fail on is
worse than no branch, which is the rule this file already applies to the
`0 <= span_top` floor and the sweep breach guard.

### The state carried `sketches` and nothing had ever read them

`_sketch_debris_findings` reports sketches sitting in the document with no
profile and loose ends — loops that never closed, so whatever they were drawn
for was not built from them.

**Filed under D0, and the choice is deliberate rather than a shrug.** Every
D1–D9 code is a verdict on the PART's form; an abandoned sketch is a fact
about the DOCUMENT, and the part beside it may be perfect. D0 is this file's
own code for a finding that is not a verdict on the shape, `design_coverage`
does not score it, and filing this under D1 or D9 would label it a defect of
the geometry it is not about.

Three things are load-bearing, and all 6 mutations fail
`tests/test_design_checks.py`:

- **The floor is two.** `check_geometry` runs MID-BUILD as well as after it,
  so ONE open sketch is the step the builder may be part way through, and
  reporting it is a fault found in work that is going fine. Two is the
  smallest number that means "again" — `lessons.MIN_RUNS`' number and its
  reasoning.
- **Advisory, and it has to be.** The record is gitignored and absent from
  this checkout, so no false-positive rate has been measured, and the
  blocking tier is for defects with a run behind them.
- **Silent without `open_ends`, STRUCTURALLY rather than by a guard.** An
  early return was written here first and removed: the filter wants the field
  ABOVE ZERO, so an older bridge yields nothing to report without anything
  testing for it, and a branch no test can fail on is worse than no branch.

**SKETCH CHURN WAS MEASURED AND NOT BUILT**, and the reasoning is in the
function's own docstring so nobody adds it on a hunch. Every ratio that
suggests itself has a correct build inside it: sketches per body flags a mug
at 5:1, repeated identical profile areas flags two Ø6 holes, and sketches per
timeline entry cannot separate a reworked profile from a part with several
features. A threshold nobody has measured stops good runs on a hypothesis,
which is this file's standing objection to `STALL_NO_PROGRESS_SCRIPTS`.

### `SKETCH_CRAFT` — the profile-first doctrine, as knowledge

`design_knowledge` sized voids, walls, members, clearances and envelopes, and
said nothing about the OUTLINE every one of those solids starts as. So a plan
could say "extrude the bracket body" and leave the form itself to whoever
wrote the code, with no measurement downstream able to tell the shape that was
meant from the one that got built.

`SKETCH_CRAFT` states it once: the outline carries the form and belongs in the
plan in numbers; a radius that belongs to the form is drawn INTO the profile
rather than added on afterwards (with the edge-breaking case pointed at
EDGE_TREATMENT, so the two rules cannot be read as contradicting each other); a
symmetric outline is stated once; a stepped silhouette is a list of stations; an
irregular outline is out of reach for being unstated rather than for being
irregular; and a cut does not have to come down from the top.

**Composed into the planner's knowledge and NOT into the reviewer's rubric.**
The profile is what the planner decides, and what a reviewer acts on is the
built form rather than how the outline was stated. `MEMBER_STRENGTH` is the
narrow exception to that bundle's rule because a logged reviewer demonstrably
got the lever backwards; nothing here has an observed case, so it stays out.
`designPlannerAgent` is separately TOLD to state the outline — every check
against the knowledge passes with that instruction deleted — and given the
four cases rather than an exhortation. `test_knowledge_consistency` pins that
every shape the doctrine asks for is one the catalog can actually build: asking
a planner for something nothing can make is worse than silence, which is the
problem `SIGNATURE_MOVES` had when its worked example was a fluted band and
the only pattern in the catalog was rectangular.

### The self-test's sketch group, and the failure a count cannot see

`fusion_selftest.py` gains a group that draws all three loop helpers plus a
deliberately multi-profile sketch in one scratch document. Each helper must
close into **exactly one profile with zero loose ends, from the number of
curves it should draw** — and `ArcLoop`'s **area** is asserted at 1995.0 mm²
against the 1500 its four corners enclose alone.

That last one is the point. **An arc that came out as its own CHORD closes
just as cleanly**: same curve count, same profile count, no loose ends, and
every count reads healthy. It is the shell bug's shape arriving through a
sketch, and only the area tells the two apart. `tests/test_selftest.py` proves
it with a `split` flavour where exactly that happens, and a `looseends`
flavour carrying two separate defects — a loop with a gap, and a rounding that
came up short and left four curves where eight were asked for, healthy on
closure so that the curve-count assertion is the one being tested rather than
the previous line's failure bleeding into it. All 5 mutations fail that
module, three of which were MISSED until those flavours existed.

**That group has NOT been run against real Fusion.**

### What is NOT proven

**SUPERSEDED — all of it has now been executed, and two of the six actions
were broken.** This paragraph said to run `emboss_text` FIRST because
`sketchTexts` is the most version-sensitive surface in the catalog, and that
was the right call: it turned out a `SketchText` makes no profiles at all, so
the action refused every label it was ever given. `face_pocket` was worse — a
sketch on a face arrives with the face's own outline projected into it, so the
pocket was never the only region and the action could not cut any face of any
body. Both are fixed and verified; see **The catalog was finally run against
real Fusion** above. The loop helpers themselves all pass live, including the
area assertion that separates an arc from its own chord. What was proven
WITHOUT Fusion is still worth recording, because it is what a session with no
Fusion can reach: every template renders, parses and passes `check_script`; the
arithmetic and every refusal branch are EXECUTED against stubs in
`tests/test_actions.py`; the three loop helpers are executed against a fake in
`tests/test_addin_helpers.py`; and 31 mutations of the new mechanisms were
confirmed to fail the suite, including two that were MISSED on the first pass
and are recorded above.

One mutation was found to be EQUIVALENT rather than missed, and is recorded so
nobody re-tests it: picking the face by `maxPoint · n` instead of by the
centre. A planar face has zero extent along its own normal and all six
directions are world axes, so its min, max and centre agree there. The centre
form is written because it stays correct if a face at an angle is ever allowed,
not because any case can tell the three apart.


## A specific object could not be built here, and six mechanisms each held one end of that

Asked how to make "a realistic glass Coke bottle with all the details and
curves", the honest answer was that the catalog splits in two and a contour
bottle falls in the gap. **Everything that made a SHAPE was limited to one
curve, and everything that made a DETAIL assumed a flat face or a constant
diameter.** Mapping the real object's features against the catalog: three were
inexpressible (the contour silhouette, the side logo, a tangent shoulder
blend), two were approximate (the flutes, the lip bead), three worked.

Two further things were not about the catalog at all. Every rule in
`design_knowledge` is written to design an ORIGINAL member of a family, so the
knowledge argued the planner out of the very features a replica is about. And
`web_facts.py` — the one stage that exists to describe a specific real object —
could report the object's height and never its shape.

The six sections below are those six ends. They are in the order the work went
in, which is also the order of leverage.

### `revolve_outline` refused a bulge in its own first line

revolve_profile is one straight frustum, revolve_curved_profile is one
single curve from foot to rim, and `loft` is two circles with a ruled side. So
the buildable silhouette vocabulary was: straight, ONE curve, or a faceted
polyline. **A silhouette that is both stepped AND curved — heel, swelling
belly, waist, shoulder, straight neck, lip — was not expressible at all**,
which is most real vessels and is exactly what a contour bottle is.

The galling part was that `arc_poly` and `round_poly` were already injected
helpers, already tested, and `extrude_outline` already used both. The EXTRUSION
side got arbitrary curved outlines; the REVOLVE side, which is what a vessel
is, never did.

**That refusal was never a fact about what Fusion can revolve.** It was that a
frustum sum says nothing about an arc, so a curved silhouette could not be
CHECKED — and this catalog does not ship a body-maker that cannot assert its
own outcome, because a revolve that came out mirrored, collapsed to its chord
or drawn at a tenth scale builds cleanly and reports success.

**Green's theorem closes it.** The first moment of the enclosed area about the
axis is the contour integral of x²/2 dy, so V = π·|∮ x² dy| — and that integral
is elementary for both edge kinds `arc_poly` draws:

    straight   (y₁-y₀)(x₀² + x₀x₁ + x₁²)/3        — the frustum formula, unchanged
    arc        R[cx² sin t + cx·R(t + sin2t/2) + R²(sin t − sin³t/3)]

`REVOLVE_VOLUME_FN` is that, verified against a cylinder, a cone, a frustum, a
sphere and a torus to 1e-6 relative — the torus being the one that checks the
arc term ON ITS OWN, since Pappus gives its volume independently of all of this
— and against a dense numerical integration of a real contour-bottle profile
that shares none of its arithmetic.

Five things are load-bearing, and all 18 mutations of them fail the suite:

- **The bulge is signed OUTWARD and passes to `arc_poly` UNTOUCHED**, which
  looks like a bug and is the fix. `arc_poly`'s bulge is signed to the LEFT of
  travel and this template mirrors the height axis; travelling toward a higher
  station means travelling in −y, whose left normal is +x — straight out from
  the axis. "Left of travel" and "outward" are the same direction for every run
  this action draws, so negating the bulge to correct for the mirror is what
  would put every curve on the wrong side. Same word and same sign as
  revolve_curved_profile, deliberately.
- **Three refusals for cases the plan's own numbers cannot show.** A bulge on a
  horizontal step, where the run is purely radial and there is no outward for
  the sign to mean. A bulge on the LAST station, where what leaves is the axis
  return rather than any silhouette. And a bulge swinging the curve PAST the
  axis between two perfectly good stations — measured on the LOOP by
  `_loop_min_x`, because no station is where that happens: x = cx + R·cos t is
  smallest at t = π, so the arc dips below its own endpoints only when the
  sweep actually crosses that angle.
- **`corner_r_mm` is the other half of a form that flows**, and it is a radius
  drawn INTO the profile where it survives every later operation, rather than
  chased with a finishing fillet on a body that by then has a shell and a
  cavity in it — `SKETCH_CRAFT`'s own rule, applied to a solid of revolution.
- **It CANNOT be a single shared radius, and that is why `round_poly` grew a
  per-corner form.** The loop closes by returning down the axis, so two of its
  corners are the return path rather than any part of the silhouette: rounding
  them draws a shape the plan never asked for, and an arc at r=0 crosses the
  axis and revolves into a solid that passes through itself. The per-corner
  form is worth having anyway — one number cannot state a heel R3 under a
  shoulder R8.
- **`round_loop` is the geometry and `round_poly` is now the drawing of it.**
  That split is what keeps the volume an IDENTITY rather than a band: the
  template measures the rounded loop that actually gets drawn. `extrude_outline`
  takes the other bargain (exact when sharp, bounded when rounded) because it
  cannot see the rounded loop, and there was no reason to inherit that here.

Corner radii and per-run bulges together are REFUSED, the rule
`extrude_outline` already sets: a corner radius is a tangent arc computed from
the two STRAIGHT edges meeting at the corner, so there is no defined answer for
a corner where one of those edges is itself an arc.

**One mutation was MISSED and is worth recording**: the negative-per-corner-
radius case asserted only that a ValueError naming "point 1" came out, and
without the guard a negative radius trims the corner backwards until the
outline crosses itself, so `arc_poly` refuses it two steps later with a message
that ALSO names point 1. It passed with the guard deleted outright until it
asserted on "is negative".

**Executed against real Fusion 2704.1.53, and both groups pass** — a contour
bottle whose silhouette is stepped and curved, and a revolve whose corners are
rounded, each leaving the one body it declares. The failure that was watched
for did not occur: a curve that came out as its own CHORD builds cleanly,
stands the right height and has a plausible bounding box, and only the volume
assertion tells the two apart, so that assertion is the reason this can be
cited at all.

### A band cutter at one radius is the right depth in exactly one place

`groove` and `flute_band` each took a single `surface_dia_mm` and built a
CYLINDRICAL cutter from it. On a straight side that is right. On anything that
tapers, waists or flares it is right at one height and wrong everywhere else,
and **both directions of wrong are silent**: a cut fades off the surface at one
end and reaches through the wall at the other, a raise lands clear of the
material and leaves a floating band. The volume moves either way and the body
count holds.

`groove` already had half of this in its own comment — reading the diameter off
the bounding box cost a self-test failure the first time it ran against real
Fusion, because the widest section is not the section the ring lands on. The
slot it grew then fixed the ring's CENTRE. **A ring is narrow but not flat**: on
a shoulder sloping at 45° a 6 mm ring crosses 6 mm of radius, so one diameter
is still one diameter. A BAND is worse again — over a contour bottle's fluted
height the radius moves by more than twice a 1.5 mm flute's depth.

Both actions take `surface_dia_bottom_mm` and `surface_dia_top_mm`, the
diameters at the band's two ends. Giving one without the other is refused, and
so is giving them alongside `surface_dia_mm` — a plan saying in one breath that
the surface does change across the band and that it does not.

- **`groove` draws a TRAPEZOID.** With one diameter its four corners collapse
  back onto the rectangle this action has always drawn, so the path that has
  executed against real Fusion is not rerouted for a slope it does not have —
  the bargain `extrude_rectangle`'s `base_z_mm` already makes.
- **`flute_band` needs a cutter that MOVES**, which a straight extrude cannot
  give it, so the tapered path lofts an OBLIQUE CYLINDER per flute. One loft
  per flute because a loft pairs sections, and each end is its own
  single-circle sketch because `sk.profiles` is not ordered by the order the
  circles were drawn — pairing profile i of one sketch with profile i of
  another would cross the lofts silently. The one-diameter path still goes
  through the single straight extrude, unchanged.
- **Overlap is answered by ARITHMETIC on the tapered path**, since with one
  circle per sketch every profile count is 1 and Fusion has nothing to say. It
  is exact rather than heuristic: n equal circles centred on a circle of radius
  r sit 2r·sin(π/n) apart along the chord, the nearest pair is always adjacent,
  and they overlap exactly when that falls under the flute diameter. The
  straight branch keeps Fusion's own `sk.profiles.count`, which is the stronger
  check where it is available.

All 14 mutations fail the suite. **Two were MISSED first time and both were the
CHECK being vacuous rather than the code being wrong**: "stating both edges puts
two different radii into the profile" read variable NAMES out of the rendering,
so a template that computed both edges and then collapsed them to their mean
passed it — identical names, rectangle drawn. Both groove checks execute the
template and read the profile's own corner coordinates now.

**Neither tapered path has been executed against real Fusion.** Two self-test
groups carry them: a fluted band following a taper, and a groove turned on a
sloping shoulder.

### A crease and a blend were the same edge to every number this system had

A shoulder that flows into a neck and one that meets it in a hard ring have the
**same face count, the same edge count, the same bounding box, the same
`bbox_fill` and the same genus**. So a plan that stated a blended silhouette and
got a sharp step passed every measured check there was, and the only reader who
could have caught it is a vision review this project has reached twice in its
whole logged history.

Fusion states tangency outright, per edge, so this needs no inference from
surface normals. `_tangent_edges` counts the edges whose two faces meet
tangentially, read with `getattr` over both spellings and answering **None**
when neither is there — the D0 rule, because a property that silently failed
must not report a part as having no blends anywhere. The state prints it, and
both builder cheatsheets and the inspector's field table name it: a field the
reviewers are told to read and the state never prints is the `top_opening_mm2`
gap, and a field the state prints and no prompt explains is the same gap from
the other side.

`_continuity_findings` reports a part whose plan promised a blend and which has
NO tangent edge anywhere on it — every junction a hard ring, which is what a
form assembled out of stacked pieces is.

**The trigger vocabulary is deliberately much narrower than
`_SHAPED_SILHOUETTE`'s, and getting that wrong would have reported a fault in
correct work.** A taper is not a promise of tangency: a straight frustum has no
tangent edge on it and is exactly right. Worse, the logged phrase is *"the taper
runs unbroken from rim to foot"*, which three vessel plans used and which means
the taper is not INTERRUPTED — nothing whatever about the rim being tangent to
the top face. Reading either "taper" or "unbroken" as a promise here fires on
every one of them, and both are pinned as cases that must stay silent.

**A face count gates it**, the line `_articulation_findings` already draws: a
bare primitive has nothing to blend, so a base solid at step 2 is skipped and
the check cannot report a blend a later step has not reached yet. That is the
mid-build false positive that would matter most, since a builder reads these
while the part is half made.

**Advisory**, per this file's tiering rule: no logged run has ever built a
blended silhouette, because until `revolve_outline` grew corner radii nothing
could.

13 mutations fail the suite. Two were MISSED. The could-not-measure case
rendered as `NO TANGENT EDGES` and the shared None-sweep's phrase was
lowercase, so a None printing as a claim about the part went unnoticed — this
field has TWO renderings and that sweep can only name one phrase per field, so
it has its own check. And "a base solid is silent" was written as "no D2 here",
which `_articulation_findings` also files: it passed or failed on a check that
was not the one under test.

### `fidelity` — every rule in the knowledge is written for an ORIGINAL object

`PROPORTION_LIBRARY`'s bands, the derivations, EARN EVERY FEATURE, and
SIGNATURE_MOVES' *"ONE SIGNATURE, NOT FIVE"* are all right for "design a good
mug" and all wrong for "make me a Coca-Cola bottle". **That is not a design
decision at any point**: it is a specific artifact whose proportions are facts
about it rather than choices the planner gets to make, and whose details are
numerous on purpose. A contour bottle has a heel, a belly, a waist, a shoulder,
a neck, a lip bead and ten flutes; a plan that drops nine of them to leave one
considered detail has not built the object that was asked for. **Asked for a
replica, the knowledge argued the planner out of the very features the request
was about.**

`design_intent.fidelity` is one of two words. `original` is everything this
system has ever done and is what a MISSING field means — reading an absent
value as `replica` would switch the family bands off for the whole logged
record at once. `replica` reproduces the reference's features, as many as it
takes, and takes its dimensions from the reference rather than from the table.

**THE SOFTENING IS EVIDENCED, NOT DECLARED, and that is the whole of the
design.** `replica` relaxes the family proportion bands, so a mode a plan could
simply assert would be a free escape from every proportion rule in
`design_checks` — declare it and a 400 mm mug stops being a finding. Nothing
about the WORD is evidence. What is evidence is that the harness fetched
something: a research fact it checked against the page text itself, a
photograph it downloaded and decoded in this run, or an image the user
attached. `ctx.has_reference_evidence()` reports what the RUN holds and
`check_plan` takes it as `evidenced`, so a plan declaring `replica` into an
empty run buys nothing — **which means there is no incentive to declare it
falsely and no need to block it.** That is `web_facts.py`'s discipline one tier
up, and it is why RECALLED is deliberately not among the statuses that count: a
remembered number wearing a URL is worse than an admitted guess, and counting
it would make the escape purchasable with a sentence.

An unrecognised value BLOCKS, on instruction-following grounds rather than
judgement — the footing `_signature_findings` already stands on. Downstream
cannot tell which set of rules to judge the plan by, and guessing is how a plan
ends up measured against rules nobody chose.

**`fidelity` joins `_plan_substance`'s key, and it is the sharpest case for
that key yet.** It does not merely add a finding, it decides WHICH RULES the
plan is judged by, so a replan whose only change is original → replica
genuinely can do what the last round could not. Excluding it would stop the
gate on exactly the round the planner got it right.

12 mutations fail the suite. Two were MISSED — nothing checked that `fidelity`
was in the substance key, and nothing checked that the knowledge states the
exception where the REVIEWER reads it rather than only in the planner's prompt.
A third turned out to be an EQUIVALENT mutation and is recorded so nobody
re-tests it: the knowledge names `original` twice, so removing one occurrence
changes nothing and the check is right to pass.

### Research could say how tall an object is, never what shape it is

Every fact this module could carry was a SCALAR — `value_mm`, one number. So
the one stage that exists to describe a specific real object could answer "how
tall is that bottle" and never "what SHAPE is it", which for a contour bottle,
a curved vase or a shaped handle is most of what the object actually is. The
stages downstream got a height and a diameter and no description of the form,
and then designed the form from the family table like any other run.

`Fact.profile_mm` is the silhouette as (radius, height) stations in mm, shaped
exactly like `revolve_outline`'s own `stations_mm` slot — a profile that
reaches the planner in a form it cannot pass on reaches nobody.

**WHAT IS CHECKED IS THE SCALE, AND SAYING SO IS HALF THE WORK.** Checking every
station against the quote was written first and is not a bar any real profile
can clear, for a reason that has nothing to do with honesty: a page states an
object's height and its widest diameter and never the height its belly happens
to sit at. Demanding all of them files every profile ever read as UNSUPPORTED —
a check that is broken rather than strict. So the two ends are checked, which
are also the half that MATTERS: a silhouette at the wrong scale is this
project's most expensive shape, and those two numbers are exactly what catch
it. The shape between them is the researcher's reading of a drawing, and
`_profile_line` says so **in the same string as the stations**, so a VERIFIED
profile cannot be read as a checked silhouette and the caveat cannot be
separated from the numbers it applies to.

**THE WIDTH IS READ AS A DIAMETER AND ONLY AS A DIAMETER.** Accepting a bare
radius match as well was written first and is wrong in the one direction that
costs: a profile that put the page's stated DIAMETER in as a radius — the
ordinary way to misread "63.5 mm across the belly" — then verifies against the
very number it misread and builds a bottle twice as wide, cleanly. That is the
silent factor of two this project has already paid for twice. A page that
genuinely states a radius is the cost, and it is the SAFE cost: UNSUPPORTED,
travelling on as a guess rather than as a false verification.

A profile sourced to a PHOTOGRAPH is rejected for the reason a `value_mm` off
one already is — a picture has no scale in it, and a table of numbers taken
from one is a table of guesses wearing the authority of a fetched image. A
shape described in WORDS off the same photo is still OBSERVED, which is the
distinction that had to survive: the photo is fetched precisely so the form can
be described.

A malformed profile is REPORTED rather than dropped — it is the researcher
having tried to answer the most valuable question there is and got the shape
wrong, and discarding it silently looks exactly like never having been asked.
An unverified one still travels, under the heading that says in capitals it is
a guess: it is the only description of the object's form anyone has. Bounded at
`PROFILE_MAX_STATIONS` (12), like everything else that reaches a prompt here.

13 mutations fail the suite.

### Shading is exactly what hides an outline

Every cell of the review sheet is a shaded viewport capture, and the judgement
this project keeps failing to make — is the silhouette the one the plan
committed to — is a judgement about that OUTLINE. A grey solid on a grey sky,
lit from one side, reads as a soft blob. A vision model handed a flat black
shape on white is being asked a far easier question than one handed the same
shape shaded, and this is the review path that has run twice in the whole
logged history.

So one cell has the silhouette in it and nothing else. `_silhouette` flattens
the FRONT view — the profile — to black on white, and `_sheet_cells` puts an
`OUTLINE` cell after the four shaded views and before `WANTED`.

**THE BACKGROUND IS MODELLED PER ROW**, which is what makes Fusion's default
gradient sky come out as background rather than as part of the object. A single
sampled colour works on a flat background and turns the bottom half of a
graduated one into solid black: **measured, it calls 83% of a gradient frame
"part"**, against 0.05% of the frame differing between a gradient and a flat sky
under the per-row model. The estimate squashes each border strip to one column
and stretches it back — Pillow's own resampling rather than a per-pixel loop
over a quarter of a million pixels. Its limit is stated rather than hidden: a
part running off the side of the frame contaminates its own background estimate
on those rows, which is what the coverage guard is for.

**That guard is the D0 rule applied to a picture.** Outside
`_SILHOUETTE_COVERAGE` the extraction did not work — nothing found means the
part is off frame or the same colour as the sky, almost everything found means
the background model failed — and a black rectangle presented to a reviewer as
the part's outline is worse than no cell, so the cell is DROPPED. Wide on
purpose: it only ever rejects the plainly broken.

The inspector is told what the cell is, and the half that matters is what it is
NOT: **it carries no surface detail at all by construction**, so a reviewer
reading a missing fillet or a missing label off it would report a defect in a
correct part.

`_sheet_cells` is split out so the tests read the cell LABELS. The existing
reference-photo check rested on "the sheet grew a row, so the cell must be in
it", which stopped being true the moment the row had space — exactly what
happened when OUTLINE landed — and never said WHICH cell had been added either
way.

10 mutations fail the suite. One was MISSED: both degenerate frames in the
guard's own test come out at ZERO coverage, so a band that had lost its upper
bound still caught them. There is a 94%-coverage case now.

### What this does NOT reach, and should not be claimed to

- **Real helical threads** are still out, for the reason `design_knowledge`
  already gives. A crown-cap bead is a `groove` raise; a screw finish is not.
- **Text on a curved surface.** `emboss_text` sketches on an XY-offset plane
  and cuts down, so it is a TOP-FACE label. A logo on the side of a bottle
  needs a wrap, and `sketchTexts` is already the most version-sensitive surface
  in the catalog — probe it against a live Fusion before writing that.
- **`face_pocket` still cannot touch a revolved side**, because its faces are
  the six axis-aligned planar ones and a solid of revolution has none there.
  A HOLE through one is now `perforate_surface` and a rib or groove on one is
  `radial_ribs` — see **Three capabilities the catalog did not have** below.
  **Both have now been executed against real Fusion 2704.1.53** and built
  clean on the first run; see **The three built clean, and refreshing the API
  probe found something else** under that section.
- **Glass** is an appearance. This system builds solids.
- **All six have now been executed against real Fusion 2704.1.53** and the
  self-test groups that prove the buildable half all pass. Two of them needed
  fixing first — the tapered `groove` gave Fusion's own opaque refusal rather
  than its diagnosis, and `emboss_text` refused every label — see **The catalog
  was finally run against real Fusion** above. What is still unmeasured is
  whether a plan reaching for any of this produces a part anyone wants; that
  needs a run, not a self-test.


## Three capabilities the catalog did not have, and one plane they all needed

Three of this file's own "what this does NOT reach" admissions were the same
shape: a feature that is perfectly ordinary on a real object and that no action
could express, because **every sketch in Fusion is planar and the only vertical
plane this catalog can name is `xZ`.**

| | what it could not do | the admission |
|---|---|---|
| `perforate_surface` | a hole in a ROUND side | *"`face_pocket` still cannot touch a revolved side"* |
| `radial_ribs` | a rib that NARROWS toward one end | `flute_band` runs flutes of constant section |
| `angled_cut` | a face on a SLANT | *"no action cuts on a slant, and the only construction plane either cheatsheet teaches is `setByOffset`"* |

The first and the third were named outright; the second is the gap left when
`SIGNATURE_MOVES`' vase entry — *"one asymmetric swell on one side only"* — was
replaced by a single flute because nothing could converge anything.

**SUPERSEDED — all three have now been executed against real Fusion 2704.1.53,
2026-09-08, and all three built clean on the first live run.** This paragraph
said none of them had ever touched real Fusion, that the session which wrote
them had none, and that the record's own base rate — 6 of 29 actions broken
the first time anything was actually run — meant expecting a fix. None was
needed here: `perforate_surface`, `radial_ribs` and `angled_cut` each passed
their self-test group — a perforated bowl, a ribbed boss, and a block trimmed
on a slant — with no change to any of the three templates. See **The three
built clean, and refreshing the API probe found something else** below for the
full run and for what DID turn up, one level over. What follows in this
section is still accurate as the arithmetic that was proven without Fusion
before this ran; read it as the state of the reasoning going in, not as a
standing claim that nothing has changed since.

### The construction, which is the same one three times

A sketch is planar, so a feature at azimuth 0 can be drawn in `xZ` and a
feature at any other azimuth cannot be drawn at all. Every one of these three
therefore builds **one** solid in the `xZ` meridian, patterns it about Z, and
subtracts or joins the lot with a single `combine`. That is not a convenience:
it is the only route from the plane the catalog can name to the position the
feature actually occupies, and it is why the exact-count check on the pattern
is load-bearing rather than decorative — `pattern_rectangular` records this
installation returning **6 elements for a 2x1 request**, so a ring of six
drilled where eight were planned is a live outcome here.

Seven things are load-bearing, and all **50 mutations** of them fail
`tests/test_actions.py`:

- **THE FEATURE IS AIMED ALONG THE SURFACE NORMAL, and the normal is derived
  rather than guessed.** Both surface actions take the body's outer diameter at
  the band's two ends, exactly as `flute_band` does and for the reason that
  action learned by failing against real Fusion: the bounding box gives the
  WIDEST section, which on any tapered body is not the section the feature
  lands on. From the two diameters the silhouette runs `(dr, dz)` in the
  meridian, so the outward normal is `(dz, -dr)` normalised — radial on a
  straight side, tilted on a dome. A hole drilled radially into a dome enters
  at a slant, breaks out as an oval and can miss the wall entirely.
- **THE GENUS IS THE PER-HOLE CHECK, and it is the only one there is.** A vent
  field where one hole stopped inside the wall still removes material, still
  leaves one body and still prints a healthy volume drop; what it does not do
  is add a passage. The exact rule is `delta == holes - opened`, where `opened`
  is the drop in SHELL count: a through hole adds one handle each, *unless* it
  is the one that first opens a sealed cavity to the outside, which merges two
  shells instead. Without that subtraction every vented sealed box would be
  reported one hole short — and with the naive `delta == holes`, every one of
  them would fail.
- **LOFTED BETWEEN TWO PARALLEL OUTLINES, never extruded symmetrically.** A
  symmetric extrude would need to know whether Fusion reads its distance as the
  half-thickness or the whole, and a rib half as thick as it was asked for
  builds cleanly and reports success. Two planes stated as `+/-` the same
  number are the same shape with nothing to get wrong — and because the two
  offsets are equal and opposite, **which way `setByOffset` measures does not
  matter either**, which removes the second unknown. `radial_ribs` then reads
  the built rib's own Y extent back and refuses a rib that did not come out the
  thickness asked for.
- **WORLD POINTS CONVERTED ONTO THE SKETCH, never written in the sketch's own
  axes.** `sk.modelToSketchSpace(...)` is `face_pocket`'s move and it is right
  whatever axes Fusion chose — which matters most on `xZ`, where sketch-Y runs
  DOWNWARD in the model and the obvious spelling builds the feature under the
  body. revolve_profile and the old sweep_handle each shipped with exactly that
  defect.
- **THE FEET OF A RAISED RIB ARE BURIED.** `ATTACHMENT`'s rule, applied one
  action further on: two solids that merely touch along a face are two solids,
  and the join leaves both and reports success. The stated band is a straight
  cone through two points and the real surface may bow between them, so a foot
  placed exactly ON it is the one place a rib can fail to fuse at all. The same
  reasoning puts a 1 mm standoff outside the surface on every hole cutter.
- **AN UNREADABLE SHELL COUNT DEGRADES, IT DOES NOT CRASH.** `GENUS_FN` guards
  that same access and falls back rather than raising, because a member
  documented on one Fusion build is missing on another — this add-in's own log
  carries 41 failures of exactly that shape. A bare read in the template would
  kill the action at the point where every other check in it goes quiet. What
  cannot be stated without the shell counts is the EXACT delta, so it is not
  stated: the field still has to open SOME passage, and `delta == holes` is
  not demanded, because demanding it there would fail every vented sealed box.
- **`angled_cut` READS THE BUILT FACE'S OWN NORMAL BACK.** The plane, the loft
  and the boolean each have a way of landing somewhere other than where the
  arithmetic says, and every one of them leaves a part that lost material and
  is still one body. What none of them leaves is a flat face within half a
  degree of the angle asked for. **A 0 degree cut is REFUSED for that reason
  alone**: at 0 the guard's target normal is `(0, 0, 1)`, which any flat top
  the body already had would satisfy, so the check would pass whether or not
  the cut did anything — the branch-no-test-can-fail-on rule applied to a
  guard rather than to a branch.

### What is proven, and what is not

**Proven without Fusion**: all 32 templates render, parse and pass
`check_script`; the arithmetic and every refusal branch of the three new ones
are EXECUTED against stubs in `tests/test_actions.py`, with the path lines, the
rib outlines and the wedge outline captured and asserted against the geometry
the caller asked for rather than against the comment claiming it; and 50
mutations were confirmed to turn that module red. Two of those were MISSED on
the first pass and are worth recording, since both were the CHECK being vacuous
rather than the code being wrong. The stub's `Sketches.add` ignored which plane
it was handed, so **`angled_cut` sketching everything on `xZ` — which builds
the wedge across the block instead of along it for a tilt about X — passed**;
the offsets are recorded as `(plane, distance)` pairs now and the base plane is
asserted. And the first spacing cases were written just inside the arithmetic
bound, so they passed on the guard's arithmetic rather than on the guard; each
now has a case either side of the exact threshold.

**SUPERSEDED — the composition has now run, and it held.** This paragraph
predicted that `perforate_surface` composing the old sweep_handle's path idiom
(`createPath` + `setByDistanceOnPath` + `modelToSketchSpace`) with
`pattern_circular`'s, on top of a multi-tool `combine`, was the untested part —
each piece had executed live on its own and no two of them had executed
together, against a record whose base rate for a first live run is 6 of 29
actions broken. The composition built clean: 16 holes across 2 rings on a
tapered bowl, every one reading through on the genus check, one body, no
loose cutters. See **The three built clean, and refreshing the API probe
found something else** below for the numbers. The base-rate caution stands as
a general rule for the next untested composition — it simply did not fire on
this one.

**No replay measurement was possible.** `self_correction_logs/` is gitignored
and absent from this checkout, which is the ordinary case for a fresh clone, so
none of the usual "driven over the logged record, N false positives" numbers
exists for any of this. Nothing here ships a `design_checks` finding, so
nothing here is at the blocking tier either — the guards are all inside the
templates, where a wrong one costs a step and cannot silently pass a wrong
part.

### The three built clean, and refreshing the API probe found something else

`python fusion_selftest.py`, 2026-09-08, **Fusion 2704.1.53** — the add-in
stopped and re-run from Utilities > Add-Ins right before, from the main
checkout rather than a worktree, per the installer's own warning. All three
self-test groups passed on the first run, no template changed:

- **`perforate_surface`** — *"a perforated bowl: holes drilled through a round
  side"*: revolve_profile -> `shell_body` -> `perforate_surface` (16 holes,
  2 rings, through the wall on a 16.7° taper). Left 1 body, and the genus
  check the action stands on — every hole actually broke into the cavity
  rather than stopping short or missing the wall — held.
- **`radial_ribs`** — *"a ribbed boss: fins that fade out, then a band of
  grooves"*: revolve_profile -> `radial_ribs` (raise, 6 ribs fading to
  nothing at the top) -> `radial_ribs` (cut, 8 grooves on the plain shoulder
  above them). Left 1 body: every raised rib's foot fused rather than merely
  touching, and the grooves opened no passage into the boss.
- **`angled_cut`** — *"a block trimmed on a slant: a leaning top, then a
  wedged foot"*: `extrude_rectangle` -> `angled_cut` (12°, tilt about y, keep
  below) -> `angled_cut` (15°, tilt about x, keep above). Left 1 body — the
  two cuts, on different tilt axes and non-overlapping bands of the block, did
  not sever it — and each built face read back within the guard's 0.5° of the
  angle asked for.

None of that needed a fix. `tests/test_actions.py`'s existing 50 mutations for
these three, all against stubs, stand as written; nothing here changed their
arithmetic.

**Refreshing `fusion_api_surface.json` is what turned up the rest, and neither
finding is about these three actions.** The stored table had been read from
Fusion 2704.1.36 — a build behind the one now running — so
`python fusion_api_probe.py` was re-run first (1920 classes, 2680
property-only members, unchanged from the older build's own counts, which is
why the self-test's staleness check had nothing else to say once it was
refreshed). That table is gitignored and describes this machine, not this PR,
but `llm.check_script` reads it straight off disk, so a fuller table meant a
fuller preflight for `python tests/run_tests.py`, and two things it had never
been complete enough to catch on this machine came up red:

- **`emboss_text`'s `setAsMultiLine(...)` passed `characterSpacing` as a bare
  `0.0`, and `characterSpacing` is Fusion's internal centimetres like every
  other raw length slot in this API** — the same defect class
  `_raw_fillet_radius` and `_raw_dimension_values` already exist for,
  unrelated to PR #163 and present since `emboss_text` landed. Harmless at
  this specific value (0 cm is 0 mm regardless of which unit a literal zero is
  read as), which is exactly why nothing had ever reported it: Fusion builds
  a label with no extra letter-spacing either way, so no logged run's geometry
  was ever wrong from this. `_literal_in_typed_slot` refuses on the SHAPE of
  the code, not the value, and it could not refuse before because no
  sufficiently complete surface table had ever been on disk when
  `test_actions`' preflight sweep ran. Fixed to `mm(0.0)`, matching every
  other length slot in the catalog. Verified against real Fusion:
  `fusion_selftest.py`'s *"a label: engraved into a plate, then one raised on
  it"* group builds both directions clean with the fix in place, exactly as
  it did before — this was never a geometry bug, only a preflight one.
- **`tests/test_preflight.py`'s own "a list into some other add() says
  nothing" case used a fabricated receiver, `c.someCollection.add([1, 2])`,
  to prove `_list_for_collection_add` is scoped to `sketchFittedSplines.add`
  and nothing wider.** That fixture was silent for a reason that had nothing
  to do with the scoping it was testing: `_unknown_member_names` degrades to
  silence with **no** generated surface table on disk, which is the ordinary
  state for this suite on a fresh checkout — so the fake member name was
  simply never checked against anything. The moment a real table exists (an
  ordinary thing to have, on a machine that has just run
  `fusion_api_probe.py` against live Fusion to verify a PR), the same
  fabricated name is correctly refused as *"not a member of ANYTHING in this
  Fusion's API"* — a defect in the fixture, not in `_list_for_collection_add`,
  whose own scoping this file records as unchanged. Fixed to a real member —
  `adsk.core.ObjectCollection.create()` then `.add([1, 2])` — which still
  differs from `sketchFittedSplines.add` and so still proves the same scoping,
  without depending on whether a live surface table happens to be present.

**Two other results reproduced and were left alone, because neither is about
this PR.** `pattern_rectangular` still returns 6 elements for a 2x1 request on
this installation — the same number this file has recorded since the quirk was
first found, unrelated to any of the three new actions and, per this file's
standing rule, not to be compensated for. And `NVIDIA_VISION_MODEL` failed the
self-test's provider check because the model named in this machine's own
`.env` is not currently listed on this account's catalogue — a local,
gitignored configuration fact, not a Fusion result and not touched here.

**`tests/test_selftest.py`'s own derived-body-count cross-check needed no
change.** `perforate_surface`, `radial_ribs` and `angled_cut` all evolve an
existing body in place — no new solid, no consumed tool, no filed part — so
they fall through to that module's `_NEUTRAL` catch-all exactly as
`shell_body` and `fillet_edges` already do, and the model's own body-count
arithmetic agreed with all three groups' declared counts before anything here
was touched.

After both fixes: `python tests/run_tests.py` — **29/29 modules, 5669
assertions, all passed** — `ruff check . --select F,E9 --exclude fusion_addin`
clean, and the add-in's own file still parses as valid Python. The only
`fusion_selftest.py` failures left are the two named above, both pre-existing
and both outside Fusion's own build.

### Growing the catalog truncated the one message that says what went wrong

Adding three actions broke a check nobody would have predicted, and the defect
was real rather than a fixture: **`_condense_error` truncates from the FRONT**,
because a Fusion traceback carries its meaning at the end — and the message the
harness itself writes for a mistyped action id carries its meaning at the
front. That message appended every id in the catalog, so at 32 actions it
reached 642 characters against a 600-character preview and the builder was
handed:

    ...(truncated)  mean `shell_body`? The actions are: user_parameters, ...

The sentence saying what was wrong with its call, and the suggestion naming the
action it meant, both cut off; the list kept in full — and the list is the one
part the builder already has, since `builder_view` renders the whole index into
every builder prompt and this file is explicit that the index is never dropped.
The message states the diagnosis and points at that index now, at 248
characters.

Worth knowing for the next action added: the check that caught it reads the
REAL prompt, which is why it caught it at all, but it caught it only through
what happened to be cut. `test_pipeline_flow` now asserts the PROPERTY — the
message stays under `llm.ERROR_PREVIEW_CHARS` and names at most a couple of
ids — so this cannot come back one action at a time. Both halves fail when the
old listing message is put back.

### The limits, stated rather than discovered later

- **Azimuths are EVENLY SPACED, because the pattern is what places them.**
  A ring is `count` holes round the full turn and rings stack up the band; a
  staggered grille — alternate rings offset half a pitch — is not expressible,
  because the seed feature can only be drawn at azimuth 0.
- **`angled_cut` tilts about X or about Y**, not about an arbitrary azimuth,
  for the same reason: the wedge is sketched in a meridian plane and there are
  only two the catalog can name.
- **Both surface actions read the band as a straight CONE** through the two
  stated diameters. A surface that bows between them is approximated, which the
  1 mm standoff and the buried feet exist to absorb; a strongly curved band
  wants to be stated as several shorter ones.
- **`perforate_surface` bounds the field at 128 holes** and `radial_ribs` at
  64 ribs. Each is its own solid, its own pattern and its own solve, so a plan
  asking for hundreds spends the build's remaining clock inside one script.


## Nothing anywhere told the planner how to TAKE A SHAPE APART

Every action in the catalog makes one simple thing: a solid of revolution, a
prism from an outline, a hole, a pocket, a ring, a band of flutes. So a form
that is none of them is built by decomposing it — the void modelled as its own
solid and cut away, a wedge subtracted to leave an inclined face, two
primitives overlapped and joined, a hard feature made while the geometry is
still simple and put on afterwards. **Not one sentence of that existed
anywhere in the knowledge, in either cheatsheet, or in the planner's prompt.**

The knowledge was complete about everything except this. `SKETCH_CRAFT` says
the outline carries the form and how to state one. `FUNCTIONAL_FIT` sizes what
goes inside. `ATTACHMENT` says how two solids meet. `ASSEMBLY_FIT` says what a
part is. `SIGNATURE_MOVES` asks for one considered detail — and states
outright that it must NOT add a second part, correctly, because that is an
archetype decision. Between them they describe how to design **one evolving
solid very well**, and they say nothing at all about a form that is several
solids, or about what to do when the shape you want is not the shape any
action makes.

The consequence is the failure this file already records twice from the other
end. `20260821_121808` — *"I asked for a tape holder and it wasn't even
functional"* — invented a mechanism that could not physically work and built a
solid block with a hole in it, and **every measured check passed the result**.
`ONE BODY` records the same thing structurally: two parts hinged together and
one lump with a line modelled on it are the same bodies in the same places, so
`bbox_fill`, `base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`,
`through_holes`, `disjoint_lumps` and the envelope all read identically. **A
lid that cannot open passes every check in `design_checks.py`.** Nothing
downstream can catch an object that was never taken apart, which means the
plan is the only place the decomposition can happen — and the planner had
nothing to reason from.

`CONSTRUCTION_STRATEGY` is that knowledge. Six named moves, each mapped to
actions that exist:

| | |
|---|---|
| SUBTRACT THE NEGATIVE | model the void as a solid and cut it — `extrude_outline`/`revolve_outline` + `combine`, or clear_void |
| BUILD THE COMPLEMENT | nothing cuts on a slant, so an inclined face is a WEDGE you subtract |
| DECOMPOSE AND UNION | two overlapping primitives joined beat one clever profile |
| MAKE THE HARD FEATURE SEPARATELY | the old sweep_handle's move, and it is not special to handles |
| MAKE ONE AND REPEAT IT | `pattern_circular` / `pattern_rectangular` / `flute_band` |
| KEEP FACES FINDABLE | radii into the profile, features before the shell, edges last, parts filed last of all |

Five things are load-bearing:

- **Every action it names is checked against `fusion_actions.ids()`**, the bar
  `SIGNATURE_MOVES` and `SKETCH_CRAFT` are already held to, for its reason:
  knowledge that asks a planner for something nothing can make is worse than
  silence, because it produces a plan the builder bounces. `SIGNATURE_MOVES`
  had exactly that problem, twice.
- **It is in `DESIGN_KNOWLEDGE` and deliberately NOT in
  `DESIGN_REVIEW_RUBRIC`.** A reviewer acts on the built form; it does not
  choose how the form gets made. `MEMBER_STRENGTH` is the standing exception
  to that bundle's rule and it had a logged reviewer getting the lever
  backwards behind it — nothing here has an observed case, so it stays out.
  5,268 characters on a payload sent once or twice a run, not on the 66 KB
  builder sheet resent up to `MAX_PHASE_BUILDER_STEPS` times.
- **The planner is separately TOLD to name the pieces.** Every check against
  the knowledge passes with the instruction deleted, which is the trap the
  profile-first section already records — so `designPlannerAgent` carries the
  four questions and the "a piece that moves is its own part" rule in its own
  words, and `test_knowledge_consistency` drives both.
- **A piece that moves, comes off, or is a different material is its own
  part.** That is the one claim in the whole block that no measurement
  downstream can check for itself, per `ONE BODY` above, which is precisely
  why it has to be stated where the decision is made.
- **It does not loosen `SIGNATURE_MOVES`' rule against adding a second part.**
  A signature refines the object being built; a second part is an archetype
  decision that belongs to the brief. This block is about the brief ALREADY
  asking for a mechanism, and says so.

### And the builder's escalation ladder had no rung for it either

Both rungs of `_retry_block` were about the API — *"you are guessing at the
API"*, *"the problem is the API call itself, not the values"* — and neither
had a rung saying the OPERATION may be the wrong one for the shape. So a
builder three failures into a cut nothing in the catalog can make was told to
re-read the cheatsheet and copy its form exactly, **for an operation no form
of which exists**. That is the shape of every logged dead tail here: 19 steps
on one fillet, 15 on one cut, and 5+ consecutive failures ending seven of the
eighteen logged geometry builds.

`_STRATEGY_LADDER` is `CONSTRUCTION_STRATEGY`'s four questions compressed —
what is the VOID, what is the COMPLEMENT, which two SIMPLE solids is this the
union of, is it TOO LATE (build it before the shell) — appended to both rungs.
**PUSH knowledge, never standing advice**: it arrives with the error, costs no
agent call, and a build that never gets stuck never pays for it. That is the
bargain `explain_fusion_error` already makes.

The trap, and it is the one this file keeps recording: **every unit check
against `_retry_block` passes with the call deleted from `run_builder`.**
`test_retry_escalation` now drives the real builder through a run of failing
scripts and asserts on the prompt that actually goes out, including that the
build's FIRST prompt does not carry it. All four mutations fail the suite.

### `_body_order_findings` — the check that only bites on a complex plan

A nine-step mug plan evolves ONE solid and cannot get this wrong. A plan that
takes a hard form apart the way the block above asks carries five or six named
bodies, and the step that fillets `'BracketArm'` when every earlier step
called it `'Arm'` is a step that cannot run. Fusion answers `no body named X`,
whose obvious reading is that the body was never built — so the builder's
usual recovery is to build a second one beside the original. That is the same
false lesson `_filing_order_findings` heads off, arriving from the other
direction: there the body exists and is out of reach, here it never existed
under that name at all. Caught at the gate, where it costs no agent call and
no build step.

Six things keep it quiet, and two of them were found by mutation rather than
by reasoning:

- **It reads the WHOLE PLAN, not only the steps before this one.** What is
  reported is a name the plan uses EXACTLY ONCE, in a step that only ever
  operates on a body that already exists. Reading only the earlier steps was
  written first and reported a plan that joins two solids and names the result
  — a fault raised against correct work. The cost is that a step ordered
  before the one that makes its body is missed, and that is the right way
  round.
- **A step that makes a body is never judged as a consumer**, because the
  makers take a name slot too — the name of the solid they are about to
  create. **That clause is only load-bearing on a step naming BOTH**, which is
  exactly what batching a marked plan encourages, and the single-maker case
  written first was VACUOUS: a pure maker is not in the consumer set either,
  so the mutation that deletes the clause still passed it.
- **A word the catalog itself uses as a slot value is not a body** — `'Front'`,
  `'Top'`, `'Join'`, `'Z'`. `_slot_value_words` reads the enum choices out of
  the catalog, so a choice added later is covered the day it lands. Without it
  a perfectly ordinary `[face_pocket]` step, which quotes the face it lands
  on, reports the face as a missing body.
- **Only a capitalised token counts.** Body names in this system's own plans,
  catalog and self-test are CamelCase, so a plan naming a body `'base'` is
  missed rather than misreported. **The first fixture for this was vacuous
  too**: it quoted a word the previous step also used in prose, so it passed
  whatever the capitalisation rule did.
- **the old sweep_handle is the one hand-written entry in `_body_making_actions`.**
  It is tagged `handle` rather than `body` — for what it is FOR, not for what
  it makes — and without it every swept handle's own name is reported as a
  body the plan never made.
- **Scoped to marked steps**, the discipline `_action_findings` and
  `_filing_order_findings` already follow, and an unmarked step's text still
  introduces every name in it.

**ADVISORY.** The claim itself is certain — an action cannot find a body the
plan has never named — but this module's tier is set by the RECORD, and
`self_correction_logs/` is gitignored and absent from a fresh checkout, so no
false-positive rate has been measured over real plans. Replay it over a real
record and promote it if it comes back silent, the argument
`_dropped_requirement_findings` already makes. All 8 mutations fail
`tests/test_design_checks.py`.

### And the builder was never told what the finished build contains

`_plan_block` hands the builder the intent, the parameters and a flat list of
steps. For a mug that is plenty — one solid evolves from step 1 to the end,
and the state shows it. For a plan that takes a hard form apart it is not:
five or six named solids, thirty steps, and **no statement anywhere of the
inventory**. A piece silently never built is the one failure nothing
downstream can catch, for the reason `ONE BODY` gives — an object that was
never taken apart measures exactly like one that was, same bodies in the same
places, same `bbox_fill`, same `base_footprint_mm2`, same envelope.

`_pieces_block` is that inventory, derived by `design_checks.plan_bodies` from
the plan's own marked maker steps, so it costs no agent call and invents
nothing. It lists each solid the plan makes and whether the document holds it
right now. Four things are load-bearing:

- **Only for a plan that makes MORE THAN ONE solid.** Every logged plan in
  this project's history makes exactly one, so on all of them this would be
  noise — on a prompt resent up to `MAX_PHASE_BUILDER_STEPS` times, whose
  growth this file measures as one of the two causes of runs failing to
  finish. A single-body plan renders nothing at all.
- **It is an INVENTORY, not a finding, and it says so.** The builder reads
  this mid-build, where a piece whose step is still ahead is the correct state
  of a correct build — the trap `render(..., audience="builder")` was written
  for, and getting it wrong reports a fault in work that is going fine.
- **Absent has TWO innocent readings and both are named.** A piece can be
  absent because its step has not run, and equally because a join or a cut
  CONSUMED it — a wedge subtracted to leave an inclined face is *supposed* to
  disappear. Naming only the first teaches the builder to rebuild a piece it
  correctly used up. That mutation fails the suite.
- **What it asks for is a LANDING**, the device `_clock_block` already uses:
  before `done`, every name is either in the document or named in the summary
  as a piece that could not be built. The summary reaches the reviewer and the
  silence does not.

`plan_bodies` reads the same convention `_body_order_findings` does, out of
the same prose and through the same four rules, because the two disagreeing
about what a body name is would put a name in one and not the other. Its
order is the BUILD order rather than a set — that is what makes the list
readable beside the plan, and the `sorted()` mutation fails the suite. The
call site is proved by driving the real `run_builder` and reading the prompt
that goes out: all four mutations fail `tests/test_actions.py`, and deleting
the call site alone fails seven checks.

### `_mechanism_findings` — the user asked for something that moves, and the plan makes one lump

This file says twice, from two directions, that **a lid which cannot open
passes every check in `design_checks.py`** — the bodies are in the same places,
so `bbox_fill`, `base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`,
`through_holes`, `disjoint_lumps` and the envelope all read identically for a
hinged assembly and for one solid with a line modelled on it. It says the plan
is therefore the only place that decision can be caught. **Nothing looked.**

`20260821_121808` is the logged case — *"I asked for a tape holder and it
wasn't even functional"*. The plan cut a Ø25.6 spindle bore straight through a
solid block, and every measured check passed the result.

**The two vocabularies point in opposite directions, and that is the whole
safety argument.** `_MOVING_PARTS` is what makes the check FIRE and is
NARROW — every entry has to mean relative motion or separability and nothing
else. `handle`, `grip` and `lid` are absent: the first two do not move, `grip`
alone is the word that cost 22 of the record's 43 blocking D3 findings, and a
lid is an object somebody can ask for on its own that `FAMILIES` has an entry
for. `_DECOMPOSED` is what SILENCES it and is WIDE — a plan that has thought
about a second piece at all (a component, a joint, a separate body, a mating
clearance) is left alone, because a word too many there costs a catch and a
word too few costs a correct plan a round at 138–700 s a planner call.

**It reads the PLAN as well as the request, and the logged run is why.**
*"Design a tape dispenser with a modern, sleek, and sculptural aesthetic"*
contains no motion word at all; the plan that followed it said `spindle bore`.
A plan naming a spindle, an axle or a gear has asserted a rotating article
itself, and building it as one lump is the same contradiction
`_self_consistency_findings` reports one field over. That widens the loud
side, which is why the vocabulary stays tight — **`bearing` was taken back
out**, because "bearing surface" and "load-bearing" are ordinary prose for a
face that does not move.

**TOKENS, NEVER SUBSTRINGS, and it bit immediately.** `_DECOMPOSED` carries
`pin`, and *s-**pin**-dle* contains it — so the one logged run this check
exists for **silenced itself on the very word that should have fired it**.
`_says` anchors at a word boundary, and only at the START, so `assembl`
reaches assembly and assemblies. That is the rule `_member_findings` already
records for `post` inside `position` and `rod` inside `product`, met again.

**ADVISORY**, by this module's tiering rule: the record holds exactly one run
of this shape, `self_correction_logs/` is absent from a fresh checkout, and a
blocking finding whose detector has never been replayed over real plans spends
a replan on a hypothesis.

Two traps, and both were caught by mutation rather than by reasoning. The
spec-reading case was written against **one** of the spec's three fields, so
the mutation that stops reading `part` passed it — there is a case per field
now. And every unit check passes with `brief` dropped at the `check_plan` call
site, so that is asserted separately. All 10 mutations fail
`tests/test_design_checks.py`.

### The planner was told markers cost nothing, and for a long plan that is false

`designPlannerAgent` read, verbatim: *"Leaving EVERY bracket off costs
nothing — a step in plain prose is built by hand, which is how every step in
this system's history has been built."* True for the six-to-nine-step plans
the record is made of, and **false for the twenty- or thirty-step plan a
genuinely complex object needs**, which is exactly the case this whole section
is about.

`run_actions` batches up to `MAX_ACTIONS_PER_TURN` marked actions into ONE
model call and an unmarked step costs one call apiece; `_trim_recipes` and the
topic regions drop the parts of a 66 KB sheet the plan will never use. This
file's own table gives the arithmetic — 90 prose steps is 76 minutes and 85%
of the run budget, the same 90 batched at five to a call is 15 minutes and
17%. So the prompt was telling the planner that the one thing making a long
plan affordable was worth nothing, on the runs where it is worth the most.
That is the class `test_contracts`' `FALSE_CLAIMS` blocklist exists for — a
prompt asserting something about the harness that is not true — and it is in
that list now.

The replacement keeps markers optional, because mandatory markers are still
deliberately off and an INVENTED marker still costs a whole replan. What it
adds is the reason to reach for them: **free on a short plan, and on a long
one the difference between a run that reaches the end and one the clock stops
mid-build — and a build stopped mid-build is reviewed by nobody, since every
reviewer runs after the builder returns.**

The figure in it is PINNED against `MAX_ACTIONS_PER_TURN`, the idiom this
suite already applies to the constants CLAUDE.md quotes. A number written into
a prompt goes stale silently, and this file already records a builder told the
catalog *"covers six operations"* after it had thirteen. All three mutations
fail `tests/test_contracts.py`.


## The handle went INTO the mug, because the action knew the bar and not the wall

the old sweep_handle buried the two ends of the handle's arc by
`embed = section_dia_mm / 2`. That is a fact about the BAR and none whatever
about the wall it has to fit inside — and on a mug it is always the larger:
half a Ø12 bar is 6 mm and a mug wall is 3–4. **So every handle this action
ever built ended up inside the drinking cavity.**

Measured on run `20260821_010418` step 12 (Ø85 body, shelled to wall 4, Ø12
bar): the end plane landed at r=36.5 against an inner wall at 38.5, and the
tilted cap disc reached 5 mm past it. Two lumps inside the mug. The step
printed three cheerful lines and nothing downstream disagreed. The
`fusion_selftest.py` fixture had the same shape — embed 5.5 into a 3.5 mm wall
— so the one thing that executes these templates against real Fusion was
building the defect too and passing it on its body count.

**The action could not have got this right, because nothing told it the wall.**
It has a `wall_mm` slot now, `embed = min(section/2, wall/2)`, and the deepest
reach is checked before anything is built.

**No measurement downstream can see this, and that is why the arithmetic has to
be in the template.** The intrusion is a sliver of a Ø12 bar a few mm long — a
few hundred mm³ against a 120,000 mm³ mug. The action's own volume check read
86.5% of the free tube and passed it; that check is bounded only from below
(`gained >= 0.99 * _tube` is the graze) and deeper intrusion shares MORE
volume, so it moves the wrong way for this defect and no bound on it separates
the two. Above it, `bbox_fill`, `top_opening_mm2`, `base_footprint_mm2`, the
genus and the envelope are all unmoved by a lump below the rim. Nothing was
added to the volume check to pretend otherwise — the comment there says so.

### The guard that was there was pointed the wrong way

It refused `reach > span/2`, on the stated grounds that past 180° "the tangent
at each end points back OUTWARD, away from the body". **That is false.** For a
three-point arc of sagitta `s` and half-chord `h` the circle is
`R = (s² + h²)/(2s)`, and the identity `h² + (R−s)² = R²` makes the unit
tangent at the end `(h, −(R−s))/R`. Its outward component is `h/R`, positive
for **every** arc. What actually matters is the *tilt* of the end cap, `|R−s|/R`
— which is **zero at a semicircle** (`s == h`) and grows as the arc departs
from one in **either** direction. The rule therefore forbade the good side and
left the bad side wide open:

| handle | arc | cap tilt | verdict then |
|---|---|---|---|
| two-finger mug, 30 mm opening | 210° | 0.26 | **refused** |
| shallow stub, 6 mm opening | 67° | 0.84 | accepted |

And it could not be satisfied at all by a correct mug. `HUMAN_FACTORS` wants a
≥ 25 mm opening over a ≥ 45 mm span, which is always past a semicircle once
half a section is added — so the only way out it offered was a handle no finger
fits. The check now is `embed + (section/2)·|R−s|/R < wall`, and the error
names the span that makes the arc a semicircle, which fixes it while **keeping**
the opening the plan asked for.

### The slot meant one thing to the template and another to the builder

`reach_mm` was "how far the handle bulges outward" — outward from what, to
what. The path is a CENTRELINE, so the opening is the bulge minus half the
section, and the builder had to do that sum. `20260821_010418` did it as
*"(arc radius − mug radius) + handle radius = 12"* and built a 12 mm bulge on a
12 mm bar — a **6 mm** opening, for a plan asking 35. The test fixture's own
comment had the same sum wrong in the other direction (it called `36 − 11` a
25 mm opening; it is `36 − 5.5` = 30.5). When two readers and the author all
disagree, the slot is the bug: it is `clear_depth_mm` now — the gap
`HUMAN_FACTORS` actually pins — and the conversion lives in the template.

Three things worth knowing if you touch this. **The penetration is measured at
y=0**, which is both the strictest slice and the right one: the disc's deepest
point lies on the tilt axis, which is in the sketch plane, and off to either
side the cylinder curves away from the disc and from the cavity by nearly the
same amount. **The cheatsheets taught it too** — `run_script` is the ordinary
path, and the SWEEP recipe said only "bury the arc ends 1-2 mm inside the wall",
in a comment *below* the sweep call, beside an example (`p3d(28, -30),
p3d(52, -47), p3d(28, -64)`) that states no body radius and so demonstrates no
embedding at all. Run through the arithmetic above, that example reaches
**3.57 mm into a 3.5 mm wall** — the recipe taught the defect it warned about.
Both sheets now carry the rule, a worked line (`wall 3.5, Ø11 bar -> embed =
min(5.5, 1.75) = 1.75`) and an arc built from a stated body radius, and
`test_cheatsheet` *computes* the penetration of the recipe's own numbers rather
than grepping for the words — the old example fails it. **And the mutation that
matters most reads backwards**: putting `embed = section/2` back does not only
fail the embed assertion, it makes the correct two-finger handle **refused**,
which is the proof that the old action could never build one.


## The shell action removed the SIDE of every vessel, and said "success"

`20260813_233134` was reported as "the shell bug that made the mug a bare
cylinder", and the visible symptom was the builder inventing Fusion API: five
of its thirteen failures were hand-written shell scripts, each guessing a
different `ShellFeatures.createInput` signature, the last one a
`TypeError: takes from 2 to 3 positional arguments but 5 were given`. The
cheatsheet teaches the correct form, so the obvious reading is that the agent
ignored it.

**It did not. It was routing around a broken catalog action, and the action was
telling it everything was fine.** `shell_body` ran **thirteen times** in that
run and printed, every single time:

```
shelled 'MugBody' wall 4.0 mm, volume now 25446.9 mm3
```

The same number, thirteen times. The builder's own `thought` at step 37 says
what it was actually seeing — *"consistently getting two thin bodies instead of
one shelled body"* — and it spent the last eleven steps of its 40-step budget
trying to do the shell by hand instead.

**The cause is a tie, and it was verified by executing the shipped template
against Fusion 2704.1.36 rather than by reading it.** The template picked the
face to remove with `max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)`.
On a Ø90 × 100 revolve:

```
face 0  Plane      maxZ=  0.0000  normal.z=-1.00
face 1  Cylinder   maxZ= 10.0000  normal.z=n/a      <- max() returns THIS
face 2  Plane      maxZ= 10.0000  normal.z= 1.00
```

The lateral face runs the whole height, so its `maxPoint.z` **ties** with the
top cap's, and `max` keeps the first it meets. Shelling with the side removed
produced `Probe` and `Probe (1)`, **25446.9 mm³ each** — the run's own number,
reproduced exactly, and π/4 × 90² × 4 is precisely a Ø90 × 4 mm disc. Every
logged vessel is a revolve, so this fired on all of them.

Three things follow, and the third is the general lesson:

- **The face is chosen by which way it LOOKS.** Planar faces whose normal
  points the right way, then the extreme among those. `> 0.0` rather than a
  tighter cone so a slanted rim is not rejected; a *vertical* planar face
  (a prism's side) is excluded because its normal.z is 0. An empty filter
  **raises** — a filter can be empty where min/max cannot, and answering that
  by falling back to the unfiltered pick would restore the bug behind a guard.
  Verified against real Fusion after the fix: 636172.5 → **129194.9 mm³**, ONE
  body, top face with **2 loops** (an open rim, not a lid).
- **It raises when nothing was hollowed, and when the body came apart.** The
  volume guard `hole` and `cut_pocket` already carry, on the action that needed
  it most: thirteen identical successes is exactly what a missing one looks
  like. It now prints `volume 636172.5 -> 129194.9 mm3` rather than
  `volume now N`, because a single number cannot be read as progress by anyone.
- **Both cheatsheets taught the same broken pick**, and that is where it came
  from. The `PICKING A FACE BY WHICH WAY IT LOOKS` section says in its own
  first paragraph that a revolved body's side is a cylinder — and then gives
  `top = max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)` as the
  **RIGHT** line. That line is now the WRONG one in both sheets, with the
  filtered form beside it and the "print the count, never fall back" rule
  attached. (The sheets' own SHELL recipe used *average* Z, which happens to
  break the tie correctly — which is why the recipe worked and the general
  advice did not, and why nobody noticed.)

**The test for this reads the AST, not the source text.** The first version
grepped for `max(body.faces` — and the fixed template contains a comment
explaining that exact wrong pick, so the check was satisfied by the explanation
and passed with the bug put straight back. Same trap CLAUDE.md already records
for the PNG-prefix check. `test_actions` parses the rendered template and asks
whether any `max`/`min` call takes `.faces` as its argument.

### What a preflight could and could not have caught

The task was to find whether `check_script` could have rejected these before
the Fusion round-trip. Driven against all five failing scripts, today's
preflight caught **none**. Three of the five are now caught, two are not, and
the split is the interesting part:

| step | what it wrote | caught? |
|---|---|---|
| 39 | `shellInput.setWallThickness(...)` | **yes** — preflight |
| 40 | `shell_input.setRemoveFaces(...)` | **yes** — preflight |
| 41 | `adsk.fusion.ShellFeatureTypes.InsideShellType` | **yes** — preflight |
| 37 | `createInput()` — no arguments | no — see below |
| 47 | `createInput(faces, val_mm(4), val_mm(0), False)` | no — see below |

**`_unknown_member_names` is the new check, and it is a deliberately WEAKER
claim than `_unknown_adsk_members`.** That one resolves the receiver —
`adsk.core.VisualStyles.X` names its own class — and can say the member is
wrong *on that class*. This one never types the receiver at all. It says only
that the name appears nowhere in this Fusion's whole 5513-name vocabulary, is
not an attribute of any builtin type, and is not something the script itself
made. `face.normal` is untouched by it, correctly: `normal` is a real Fusion
name in the wrong place, and separating those needs the receiver's type, which
CLAUDE.md has always said is out of reach.

Five things are load-bearing, and all 15 mutations of this work fail the suite:

- **Measured before shipping, not reasoned about.** 174 known-good scripts —
  every script Fusion ran successfully in the whole logged record, every
  catalog template, every code block in both cheatsheets, and the shipped probe
  scripts — **0 rejected**. That is the standard this file sets for any new
  check and it is the only reason a vocabulary-wide claim is safe to make.
- **It refuses to speak on a partial table** (`MIN_CLASSES_FOR_VOCABULARY`,
  200). Every other reader of the surface asks a question scoped to one class,
  so a partial table just answers fewer questions; `every_name` asks the
  opposite question and a partial table answers it **wrongly for everything it
  is missing**. That is the confident-rejection-of-correct-scripts failure
  `parse_probe_output` already refuses a truncated read to avoid, and the
  existing `test_api_surface` fixtures — which carry a handful of classes —
  caught it immediately.
- **A module attribute is not a class member.** `adsk.doEvents()` is in
  `FRESH_DOCUMENT_SCRIPT`, and `adsk.fusion` legitimately holds SWIG's
  flattened `Class_member` functions. Both shapes are skipped; that whole area
  belongs to `_adsk_class_path`.
- **An attribute reached through an UNDEFINED name is not reported.** The
  undefined-name scan already names the receiver, which is the actionable half.
  Without this the objection list doubles on every broken script.
- **The near miss comes from member names only.** Drawn from every name, the
  closest match to `setRemoveFaces` is the class `RemoveFeatures` — somewhere
  the agent cannot go from the object in hand.

**Steps 37 and 47 are NOT preflight-catchable, and the reason is worth
recording so nobody tries.** The obvious check is arity, and the data kills it:
across this Fusion's API, `createInput` has 59 distinct signatures — seven take
**0** positional arguments, one takes 4, one takes 5, and **six take
`*args`**. So no argument count is impossible without knowing the receiver's
type, and the receiver here is a local (`shell_feats.createInput(...)`) that
the source never types. A union-over-all-classes check would have been silent
on both.

So the answer travels with the ERROR instead, which costs no agent call:
`explain_fusion_error` now answers `Class.member() takes ...` /
`missing N required ...` with the real signature out of the table. Python's
message names the receiver's class — the one place the type IS stated — and
never the signature, so the only way forward from the message alone is to guess
another arity, which is precisely what steps 37, 41 and 47 were.

**And the pull path could not have answered it either, which is the sharpest
finding in this run.** Steps 43–46 are four consecutive `lookup_api` calls with
the **identical** query, `ShellFeatureInput`, returning **byte-identical** text
each time — a bare member list, four agent calls, ~88,000 tokens, and no
mention of `createInput` anywhere, because `createInput` lives on
`ShellFeatures` and the agent asked about the input object. `lookup()` *would*
have printed the full signature for `ShellFeatures.createInput`; nothing made
that reachable from the question the agent actually asked. Two things followed from
this and BOTH have since shipped: a repeated identical `lookup_api` is answered
with a notice rather than the text again (`pipeline.py`'s `ALREADY ANSWERED —`,
keyed on the ANSWER rather than the query, so `ShellFeatureInput` and
`adsk.fusion.ShellFeatureInput` cannot defeat it), and a class lookup now shows
signatures plus the `made by` line that names what returns the type. See **The
pull path could not answer the question that killed a run** below for both.


## revolve_profile hung every body it built below the origin, and stacking a second one on top turned a water bottle inside out

`20260818_183101` ("Design a usable water bottle") is the furthest a NEW run
has reached since `20260813_233134` — through the whole geometry phase to
`analysisAgent`, which passed it with **zero issues** — and it built a bottle
with no functional neck: a uniform 60 mm cylinder with a 2463 mm² opening
(⌀56, close to the BODY) at one end and a closed, unstable ~26 mm nub
(530.9 mm², close to the NECK) at the other. The plan was correct — `body_dia
60, neck_dia 28, body_height 199.3, neck_height 20` — and 25 of the run's
40 build steps (63%) were spent hunting for a fillet edge that was never where
the agent expected it, before the run finally died on a Fusion IPC timeout
mid-materials-stage.

**The cause is `fusion_actions.revolve_profile` itself, not the agent.** The
geometryAgent cheatsheet's own REVOLVE recipe says, in capitals, verified
against Fusion: on xZ, sketch-Y runs downward, so the RIM must sit at
**negative** sketch-y (base at y=0, rim at y=-height) or the body hangs below
the world origin. The catalog action's template did the opposite — rim at
`+height_mm` — and had done since the catalog landed 2026-08-06. Invisible on
a plain, untapered cylinder (both caps read the same radius, so nothing looks
wrong), it is there in the data of **both** logged runs that used it:
`20260813_233134`'s mug reports `bounding_box_mm z: [-100, 0]`, this run's
body reports `z: [-199.3, 0]` — both hanging below z=0, exactly the shape the
cheatsheet's own warning describes: *"an upside-down mug whose open end faces
the table, and whose base_footprint_mm2 reads the RIM area."* Nobody noticed
because a single untapered revolve doesn't SHOW it; it becomes destructive the
moment a second body stacks on top, which this run was the first to do.

The stacking made it visible in a way a solid render still passed inspection
on. The neck's own hand-written revolve (step 09/10, `run_script`, because at
the time revolve_profile could only ever stand a piece on z=0 and the catalog
had no way to express a second one) continued the SAME wrong
sign the catalog action modeled — `(0, body_height)` to
`(neck_dia/2, body_height+neck_height)`, POSITIVE, "counting up" the way the
plan's numbers read — so the neck landed on the wrong side of the body's rim
edge instead of continuing past it. The wide body ended up occupying 91% of
the height with the shell opening its own cap (the widest face, by the SHELL
recipe's own "which way it looks" rule), and the neck became a sealed nub at
the opposite end. `base_footprint_mm2 = 530.93` (≈⌀26, the neck's own bore) and
`top_opening_mm2 = 2463.01` (≈⌀56, the body's own bore) are the two numbers
this reads directly off — reversed from what a correctly stacked bottle
reports.

**Every existing measured check passed it**, and each miss is informative:
`_envelope_check` compares the overall box, which is identical whichever end
is up; `_stance_findings` only blocks a footprint near zero, and 530.93 mm² is
a real, non-trivial face; `bbox_fill` is scoped to a single revolve's own
taper, not to which of two stacked pieces ended up where. Nothing before this
compared the TOP OPENING against the FOOT, only each against the box — which
is exactly the gap `_neck_orientation_findings` closes: it reads the plan's
own `body_dia`/`neck_dia` parameters, computes the expected area for each, and
blocks (D6) when the measured opening reads close to the wide one and the
measured footprint reads close to the narrow one. Deliberately name-scoped
rather than "any two declared diameters" — a mug's handle section diameter is
routinely far narrower than its body, and the mug is CORRECTLY built with its
opening (rim) wider than its footprint (foot), since it tapers rim-to-foot.
Widening the match to every `*dia` parameter trips on exactly that healthy
mug — confirmed by mutation, and why the check only fires on parameters
literally named `body`/`neck`, the vocabulary this run's own plan used and the
one the fixed cheatsheet recipe now teaches. Replayed against all 225 (run,
step) states across the full logged history that carry both a body and a
preceding plan: it fires on every step of this one run from the shell onward,
and nothing else — 0 false positives, the standard this file sets before any
new check ships.

Both cheatsheets (`agents/geometryAgent.py`, `instructions.py`) now carry a
worked STACKING example alongside the single-piece REVOLVE recipe: continue
the SAME negative-y direction from where the first body's rim ended
(`-body_height` to `-(body_height + neck_height)`), rather than restarting at
a small offset the way "counting up" the plan's own numbers suggests. The
catalog template's sign is fixed, and now prints the built z-range so a
builder can self-check without a second agent call — the same "verify it
landed the right way up" advice the cheatsheet already gave for the
single-piece case, made free.

**And the stacked piece is now an ACTION rather than advice.**
revolve_profile takes `base_z_mm` — `coord` rather than `mm`, like `loft`'s
own, because the first piece of every vessel sits at 0 and `mm` refuses it — so
the second revolve no longer has to be hand-written at all. That matters more
than the convenience: hand-writing it is precisely where the sign convention
gets lost, and a cheatsheet paragraph is not enforcement. This run is the proof
— both sheets already documented the downward convention, and the builder
followed the plan's numbers upward anyway.

**The template CHECKS where the piece landed instead of only printing it**,
which is the other half of the same lesson. Printing the bounding box was
already the advice, and the run that built the bottle inside out printed one at
every step while nothing compared it with anything. A revolve is exact, so a
piece that comes back mirrored about z=0, or standing on the origin when it was
asked to stand on the piece below, is the sketch-Y sign being wrong — and that
is the one mistake here that builds cleanly, reports success, and is invisible
on any single untapered piece. It now raises, naming the convention.

`fusion_selftest.py` carries the run rebuilt through the catalog — a Ø60 body,
a Ø28 neck standing on it, joined, expecting **1 body**. The neck starts at 195
on a body ending at 199.3 so the two OVERLAP rather than merely touch, which is
`ATTACHMENT`'s own rule (two solids that do not share a volume are two solids)
and the case that otherwise leaves 2 bodies and reports success. **That group
has now been run against Fusion 2704.1.53 and passes**, leaving the one body it
declares.


## The pull path could not answer the question that killed a run

CLAUDE.md already recorded this as found and not fixed, at the end of the
shell-bug section: `20260813_233134` made **four consecutive `lookup_api` calls
with the identical query** `ShellFeatureInput`, got **byte-identical text** back
each time — four agent calls at a measured 50.8 s and ~88,000 tokens — and the
answer never contained `createInput`, because that member lives on
`ShellFeatures`, the collection class. It then spent its last eleven steps
guessing at an arity. **Every part of the answer was already on disk.**

Reproduced exactly before anything was changed. The old answer was one
alphabetical `has:` list of twelve names, no signatures, no mention of the
maker. Four things now come out of the same table, and all 22 mutations of them
fail `tests/test_api_surface.py`, `tests/test_preflight.py` and
`tests/test_retry_escalation.py`:

- **A member is shown as something you CALL, READ or a CONSTANT.** The flat
  list could not make the distinction that `check_script._properties_called`
  REJECTS scripts over — the tool whose whole purpose is "how do I use this"
  printed `insideThickness` and `createInput` identically. `member_kind` reads
  it off two recorded facts plus one convention **measured rather than
  assumed**: a signature means a method (1,106 names carry one, and none of
  them is in `property_only_members` — the two are disjoint), and a leading
  capital means an enum constant (1,691 of the 1,747 names that are neither,
  and no method or property-only name anywhere starts with one, 0 of 1,106 and
  0 of 2,680). The fallback is `read`, and it is safe in the only direction
  that matters: the 56 lowercase names it catches are properties the probe had
  to exclude for colliding with a builtin (`count`, `index`, `size`) or one of
  Fusion's few lowercase enum values — both are used as a VALUE, and only the
  signature branch ever invites a call.
- **`made by:` names what returns this type.** The universal Fusion pattern is
  `XFeatures.createInput(...) -> XFeatureInput`, and the arrow is recorded, so
  the link is derivable: 5 ms to index all 23,268 entries. Asked
  `ShellFeatureInput`, the answer's last line is now
  `made by adsk.fusion.ShellFeatures.createInput(inputEntities:
  ObjectCollection, isTangentChain: bool = True)` — the class, the member, the
  arity, and the `ObjectCollection` rather than a list, in one line, which is
  everything those four lookups and eleven steps were trying to find.
- **A repeated question is answered with a NOTICE, not the text again.**
  A-RAG's context tracker, which `get_state` already applied to the state and
  this did not. Keyed on the ANSWER rather than the query, which is strictly
  stronger — `ShellFeatureInput` and `adsk.fusion.ShellFeatureInput` are one
  question to the resolver and would defeat any normalisation of what the agent
  typed. It names the step that answered it, says the table cannot change, and
  points at the `made by` line, because the real mistake was the QUESTION.
- **The width is bounded and the error path is bounded harder.** Signatures are
  what a `lookup` is for and it cost a step to ask; an ERROR note is unasked
  for and arrives on every failing step, where the full form measured
  1,620–1,819 characters against 757–801 before. `describe_class(...,
  signatures=False)` is what the error path uses — this file spends a whole
  section on prompt growth being one of two measured causes of runs not
  finishing, and shipping the long form there would have spent that win back.

### The near-miss was searching inside the wrong class

Fusion's `AttributeError` says `'Component' object has no attribute
'userParameters'. Did you mean: 'modelParameters'?` — and **the harness was
repeating that suggestion back**. It is wrong: `userParameters` is on `Design`,
while `modelParameters` is a different collection that cannot add a parameter
at all. Both Fusion's own near-miss and this file's difflib one search WITHIN
the class that failed, so neither can say the thing that is usually true — the
RECEIVER is the mistake, not the spelling.

`holders_note` answers it from the table, and the answer is two different
sentences chosen by how many classes carry the name. A handful means a
misplaced member and the classes get named: `userParameters` → `adsk.fusion.
Design`, `features` → `adsk.fusion.Component`, and even `face.normal`, which
this file elsewhere calls out of preflight's reach, now points at
`adsk.core.Plane`. Past `HOLDERS_NAMED` (8) the name is a PROTOCOL — 164
classes have `itemByName` and 39 have `remove`, every one a collection — and
the useful fact is that the receiver is not one of them, not a list of classes.
The threshold sits in a measured gap: the two logged receiver mistakes are at 4
holders and the two protocol members at 39 and 164.

Paired with a terse list of what the object DOES let you call, because the
holder line alone can be true and useless — `moveTo` exists only on
`Storyboard`, which is no help to a builder holding a `BRepBody`.

**Only one of the three has a live case behind it**, and the dating matters
because this file has been wrong this way before. `'Design' object has no
attribute 'features'` is from `20260813_233134`, the most recent run in the
record, and nothing in either cheatsheet addresses it. The `userParameters`
and `itemByName` cases are from 2026-07-24 and 2026-07-25 16:47, and the
cheatsheet paragraph telling the agent that user parameters live on `design`
landed at 17:56 that same day. Do not cite those two as evidence the prose
failed; they measure the record before it existed.


## The largest error class still reaching Fusion was a helper in the wrong slot

Every failed script in the logged record was replayed through `check_script` to
find out what it still lets past. **133 failed scripts, 36 caught, 97 through**
— and the single biggest group was one line, sent unchanged three times running:

```python
s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), val_mm(30))
```

`val_mm` returns a `ValueInput`, which is what a FEATURE input wants; a sketch
radius is a plain float in internal centimetres, which is `mm`. Fusion answers
`TypeError: in method 'SketchCircles_addByCenterRadius', argument 3 of type
'double'` — an argument index the script does not have, because SWIG counts
`self`, and no mention of either helper.

**`_helper_type_mismatch` is now the most productive check in the preflight**:
sole catcher on **32 of the 133**, more than every other check combined (25),
taking the catch rate from **27% to 51%**.

**It is sound without knowing the receiver's type, and that is the whole
design.** This file records the union-over-all-classes approach FAILING for
arity — `createInput` has 59 signatures here, seven taking 0 arguments and six
taking `*args`, so no argument count is impossible. The difference is the
quantifier. `Surface.param_type` claims a slot only when EVERY class defining
that member annotates it identically, and excludes any name that is `*args`
anywhere; "every class that defines this member annotates slot 1 `float`" holds
however the receiver resolves. 228 positions come back numeric and 160
`ValueInput` out of 1,651, and `add`, `create` and `createInput` are all
correctly undecidable.

Two more things are load-bearing. **`?` is not a type** — a slot every class
leaves unannotated is unanimously *unknown*, and reporting it would hand
callers a string that looks like an answer; the test caught that. And it
**refuses to speak below `MIN_CLASSES_FOR_VOCABULARY`**, for the reason
`every_name` already does: this question is scoped to a member name rather than
a class, so a partial table does not answer fewer questions, it answers them
wrongly — reporting a slot unanimous because the class that disagrees was never
probed. A missing-file test cannot see that; the check installs a real table
that is simply too small.

**Measured before shipping: 414 known-good scripts, 0 rejected** — every script
Fusion ran successfully in the whole record, all 13 catalog templates, every
code block in both cheatsheets, and `FRESH_DOCUMENT_SCRIPT`. That is the
standard this file sets for any new check and the only reason a claim scoped to
a member name rather than a class is safe to make.

**Do NOT cite the 18 logged occurrences as a live bleed.** All 31 of them
predate `1e1aa19` (2026-07-25 17:56), which added the cheatsheet paragraph
naming this exact line, this exact TypeError and this exact fix — and no run
since has hit it. The prose appears to have worked. The argument for the check
is different and needs stating honestly: it is **general where the prose is
specific**. It polices **219 members, of which 15 are named anywhere in either
cheatsheet** — every sketch method and every ValueInput slot in the API, most
of which no paragraph covers and none of which a model has to remember. That is
the same trade `_double_conversions` makes, which also landed after a prose fix
for the same reason: prose is not enforcement.

### And a bare number, by a third route into the same silent 10x error

`_double_conversions` covers a nested helper and `_raw_dimension_values` covers
`createByReal` and the named unit sinks. Neither sees this:

```python
s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), 30)
```

The sketch API is in internal centimetres, so that builds a **Ø600 mm** circle
and Fusion reports success — the family this file calls the most expensive bug
in the system, arriving by a route nothing covered. `_literal_in_typed_slot`
rejects it, and rejects a bare number in a `ValueInput` slot too, which is the
same mistake read backwards and merely a hard TypeError.

Scoped by the parameter's NAME, not its type, and that is the whole reason it
can exist: `float` covers a radius, a ratio and a tolerance alike, so a bare
number is a unit error in the first and perfectly ordinary in the others. 25 of
this Fusion's 133 decidable numeric slots are unanimously named `radius`,
`distance`, `thickness` and the like, and `Surface.param_name` applies the same
unanimity rule as `param_type`. **Literals only** — a variable or a computed
value might legitimately already be in centimetres, and rejecting those blocks
valid scripts.

**NO LOGGED RUN HAS HIT EITHER HALF, and it fires on nothing in the record —
neither the 133 failures nor the 414 known-good scripts.** That is not the
usual reason to keep a check here, so state the argument rather than assuming
it. A silent wrong size cannot appear in a failure log by construction: the
scripts this would catch are recorded as SUCCESSES with wrong geometry, and the
only two routes into this family that anyone has noticed were each found by a
person reading a render. The claim is certain rather than heuristic, and the
false-positive rate — which is what this file actually guards — is measured at
0. If it never fires, it costs nothing; the cheap failure direction is the
right one to be on for a defect nothing downstream can detect.

### The self-test measured that nothing raised, which is the bar the bug cleared

`fusion_selftest.py` executes all thirteen templates and reported each one
PASS if it did not throw. **That is precisely the standard `shell_body` met
while splitting the mug into two discs** — thirteen consecutive times, valid
Python, no exception, a cheerful printed result. CLAUDE.md already names the
fix as a precondition for mandatory markers: assert each action's OUTCOME, not
only its syntax.

Each group now declares **how many bodies it must leave**, and the script
prints the count before closing its scratch document. Chosen because a body
count is CERTAIN rather than estimated — a `JoinFeatureOperation` leaves one, a
2x1 pattern leaves two — so it needs no measurement anybody has to trust, which
is the trap this file records for every unverified claim about live Fusion. The
vessel group's count is **1**, and 2 is exactly the shell bug's signature.

Deliberately not exact volumes or bounding boxes: those would be numbers
guessed from here and then reported as defects on a real machine, which is the
false-alarm direction this file has already been burned by three times over
document identity. A count is structural.

**And the declared counts are now cross-checked without Fusion.** They are
hand-written, and until Fusion is open nothing checked them: a group that
declares the wrong number either fails on correct code or passes on broken
code, and both cost the person who finally runs it. A count is also
DERIVABLE, because what each action does to the number of loose bodies in the
root follows from the feature operation it performs — so `test_selftest` walks
every group and compares. That is `test_knowledge_consistency`'s idiom one
file over: a second, independent statement of the same fact, where a
disagreement says one of the two is wrong **without saying which**, and
running the self-test with Fusion open is what settles it. All sixteen groups
agree today. Every action is classified explicitly and the classification is
asserted COMPLETE, because the dangerous direction is an unclassified one: it
would count as neutral, and a new body-maker modelled that way could make a
wrong declaration agree. **The ASSEMBLY expectation is derived the same way**
— components, joints and filed bodies follow from the `make_component`,
`unfile_component` and `joint` steps — and that half checks the fifteen SILENT
groups as well as the one that speaks, since an absent key defaults to zero
and a stray `make_component` would otherwise hide there. All four mutations
fail the suite: a group's body count changed, an action moved out of the
body-makers as if its template had switched to a join, the assembly group's
component count changed, and a group quietly given a `make_component` while
still declaring no assembly.

`tests/test_selftest.py` proves it against the fake in both directions — a
`split` flavour where every action reports success and the count is wrong, and
a `nocount` flavour where the measurement never arrives and must be REPORTED
rather than read as agreement. Two traps on the way in, both found by mutation:
the fake was manufacturing the count itself, so deleting the print from the
real script changed nothing; and the marker for "did the script ask" was
`bRepBodies.count`, which several TEMPLATES print on their own, so it stayed
true for a self-test that had stopped measuring.

**Still not run against real Fusion** — it was not running while this was
written, and this file's rule is that a claim about live Fusion is worth
nothing until executed. Run `python fusion_selftest.py` with Fusion open before
citing it.


## The geometry builder kept failing the harness's own checks, and two of the three causes were the harness — 20260905_205055

Reported as the geometry agent repeatedly hitting errors caught by the design
check. Auditing every failed step in the whole record — 1,146 logged steps —
ranks them, and the ranking is what settled what to fix:

| | steps | live? |
|---|---|---|
| `param name is not valid` | 74 | no — `user_parameters` fixed it |
| preflight: a member no class in this API has | 53 | yes, and preflight working |
| `addByCenterRadius(..., val_mm(N))` | 31 | no — `_helper_type_mismatch` fixed it |
| preflight: an undefined name | 25 | yes, and preflight working |
| **a JSON array in a `namelist`/`numlist` slot** | **23** | **yes — the HARNESS** |
| preflight: a SyntaxError that is pure FORMATTING | 10 | **yes — the HARNESS** |

The third and fifth rows are the ones with something to fix here, and beside
them sits a class that appears in no failure table at all because Fusion
reports it as SUCCESS.

### `.value` is CENTIMETRES, and the only sentence saying so was being deleted

**45 scripts across 13 runs read a parameter back and handed it to a unit
helper. 11 of them are recorded by Fusion as SUCCESS**, which means eleven
builds whose geometry is a tenth of its designed size and which every measured
check downstream passed — a panel drawn at a tenth of its width, a lid revolved
at a tenth, a lip at a tenth.

`20260905_205055` ("Design a lemon squeezer") is the whole failure in one run.
Its handle step printed

    Handle created: length 8.0 mm, diameter 3.0 mm

for a plan asking 80 and 30, reported success, and the builder then spent steps
22-27 deleting and rebuilding the handle without ever finding the cause. The
line responsible is the one the cheatsheet teaches:

    handle_dia = design.userParameters.itemByName('handle_dia').value
    circles.addByCenterRadius(centre, mm(handle_dia / 2))

**THE FOURTH ROUTE INTO THE SILENT 10x ERROR, and the only one whose figure is
not a literal anywhere.** `_double_conversions` sees a helper nested in a
helper, `_raw_dimension_values` a literal in `createByReal`,
`_literal_in_typed_slot` a literal in a slot the API calls a radius. None of
them can see this: the value arrives through a VARIABLE and lands in exactly
the call the sheet demonstrates.

**And the builder could not have known, because the one statement of it was
being trimmed out of its prompt.** `.value` is described as centimetres in
exactly one place — a trailing comment on a line inside
`<<recipe:user_parameters>>` — and `_trim_recipes` deletes that region for
every plan that MARKS `user_parameters`, which is every plan from
`20260813_233134` onward. The run above marked every step of every plan. So
the rule was removed from the prompt precisely for the builds most likely to
need it, and `test_actions` now pins that the fundamentals version survives a
plan marking that action (and that the recipe really is dropped, so the check
is not silent for the wrong reason).

`_parameter_value_into_helper` is the check. Four things are load-bearing, and
all 21 mutations of this work fail the suite:

- **The claim is certain rather than heuristic, which is what lets it block.**
  The helpers take millimetres, `.value` is centimetres, and there is no
  reading under which passing one to the other is right.
- **The CORRECTED form is excluded at both ends.** `x = p.value * 10` binds
  millimetres and is not tainted; a `* 10` inside the argument clears it at the
  call. A script writes it either way, and reporting one would be a fault found
  in correct work — the failure this file guards hardest against.
- **`.value` is an ordinary word**, so the taint is scoped to a receiver naming
  a PARAMETER collection. An `Attribute` and a `ValueInput` have one too, and a
  bare `.value` says nothing about units.
- **Measured before shipping**, the standard this file sets: 91 known-good
  scripts (every catalog template through the self-test groups, every code
  block in both sheets, `FRESH_DOCUMENT_SCRIPT`) come back silent, and 334
  logged scripts Fusion ran successfully yield the 11 true positives above.

Both sheets now state it in the UNITS **fundamentals**, outside every region,
as a WRONG/RIGHT pair `check_script` actually rejects — `test_cheatsheet` drives
the marked line through the checker, so the sheet cannot warn about something
nothing enforces. `instructions.py` also carried the comment
`# Look up an existing parameter value (returns mm)` directly above a line
saying `value is in cm`; that is corrected.

### And the reverse: the builder converted correctly, then handed Fusion the millimetres — 20260911_101623

`_parameter_value_into_helper` catches a centimetre reading handed to a helper
that takes millimetres. The first live run after it shipped did the
conversion RIGHT and made the opposite mistake:

    def pmm(name):
        return design.userParameters.itemByName(name).value * 10.0   # cm -> mm, correct
    length = pmm('length'); width = pmm('width')
    p1 = adsk.core.Point3D.create(length, 0, 0)                     # takes CENTIMETRES

Fusion built an 80 × 60 lid **800 × 600 mm** (`LidBlank` bounding box max
[800, 600, 2]) and the script printed `LidBlank created: 80.0 x 60.0 x 2.0 mm`
— SUCCESS. Step 11 did the same with the wall and the cavity. **It is the
FIFTH route into the silent 10x error, and none of the four checks before it
could see it**: the value arrives through a variable, nothing is nested in a
helper, there is no literal, and the call it lands in is not a helper at all.

`_millimetres_into_raw_sink` is the check. Its sinks are `Point3D.create`,
`Point2D.create` and `ValueInput.createByReal` however the class is reached
(`adsk.core.X`, an alias, an import), plus — where the API table can decide
it — any numeric slot the API itself names a length, which is the slot set
`_literal_in_typed_slot` covers for literals. Five things are load-bearing,
and all 28 mutations of them fail `tests/test_preflight.py` or
`tests/test_cheatsheet.py`:

- **Only a value PROVABLY millimetres is reported, and there are two proofs.**
  A parameter's `.value * 10` — inline, through a name, through a local
  function whose EVERY `return` is one (the logged `pmm()`), or through
  arithmetic that cannot change a unit: a sum, a sign, a half, a cosine. And a
  name the script itself hands to `p3d()`, `mm()`, `val_mm()` or a loop
  helper's point list, which is millimetres by the script's own statement.
- **The second proof is weaker, and the message says so.** A name that goes
  into `p3d()` and also raw into `Point3D.create` means one of the two uses is
  wrong, and nothing here can tell which, so the objection says "one of the
  two uses builds at the wrong size" and never "ten times too big". It is
  deliberately not followed through further assignments, so it never claims a
  derived name was itself handed to a helper. **No logged run has hit this
  half**; it is kept for `_literal_in_typed_slot`'s reason — the claim is
  certain and the measured false-positive rate is zero.
- **Every factor of ten ends the trail, in silence.** `x / 10`, `x * 0.1`,
  `d / 20` (a diameter in mm to a radius in cm) and `mm(x)` are all correct
  forms, and `_unit_factor` treats any multiple of ten, or of a tenth, as the
  end of what can be said. Any call other than `cos`/`sin` ends it too.
- **Only a name bound EXACTLY ONCE is followed.** `_BoundNames` now counts as
  well as collects, so a reassignment, a loop target or a function parameter
  shadowing a module-level name — the ordinary shape of a script with a helper
  in it — has no single value, and the check goes quiet on it. Counting in the
  same visitor rather than a second walker keeps both readings on one set of
  binding forms.
- **`Vector3D` is not a sink**, because a vector is as often a direction as a
  translation and a direction has no scale to get wrong. A raw `.value` into
  `Point3D.create` is centimetres into centimetres and silent; a centimetre
  reading handed to `p3d()` is left to `_parameter_value_into_helper`, which
  already reports it — reading that name as "millimetres by the script's own
  statement" would blame the correct line for the helper's mistake.

**Measured before shipping**: the 97 known-good scripts in `test_preflight`'s
standing sweep (every catalog template through the self-test groups, every
code block in both cheatsheets, `FRESH_DOCUMENT_SCRIPT`) — **0 rejected**. Over
the 726 logged scripts on disk when this was written — **7 flagged, in 3 runs,
every one a real mistake read by hand**: the lid (step 12) and its cavity
(step 17) recorded as SUCCESS, two scripts of the same run that failed on
something else first, one already preflight-rejected for an undefined name, and
`20260825_231559`'s fillet step twice. That last one is the same error in a
different costume: it put a handle's attachment points at millimetre
coordinates in a centimetre space, searched the mug for edges near them, and
failed with `No edges found near attachment points` — a search that finds
nothing, rather than a part the wrong size.

One objection per sink and cause, naming every argument it reached, so
`Point3D.create(length, width, 0)` is one paragraph — the rule
`_double_conversions` already follows. Both cheatsheets state it in the UNITS
fundamentals, outside every region, as a WRONG/RIGHT pair; `test_cheatsheet`
drives the WRONG line through the check and the RIGHT line directly under it
through every unit check, so the sheet cannot warn about something nothing
enforces.

**What it does not reach.** A parameter object bound to a name first
(`p = design.userParameters.itemByName('w'); w = p.value * 10`) is not traced,
because `_reads_parameter_value` needs the collection in the same expression —
the same limit `_parameter_value_into_helper` has, and the two should be
widened together if a run shows it. Nor does it follow a value through a
container, an attribute or any call but `cos`/`sin`.

### And a parameter's `'mm'` argument only DISPLAYS it — the sixth route, 20260912_013504

Reported as the 10x bug recurring after PR #175 closed it, with that PR's own
stated gap as the lead: a parameter bound to an intermediate name before the
`.value * 10`. **It is not that, and the script that built the wrong geometry
contains no mistake at all.**

The run's final state is a `BoxBody` at a correct 60 x 40 x 30 and a `Lid` at
**596 x 398 x 20, standing at z=300** — exactly ten times the plan's
59.6 x 39.8 x 2 at z=30. (The 628 x 420 x 320 the report gives is those two
together: the box is centred on the origin and the lid runs x 2..598, so the
combined box is -30..598 by -20..400 by 0..320. Both figures are the same
defect; the per-body one is where it can be read.) Tracing the state back, the
parameter table itself went 10x at **step 54**, and step 53 is why: it wiped the
document, parameters included, and step 54 rewrote the table by hand.

    params.add('body_length', adsk.core.ValueInput.createByReal(60), 'mm', '')

`createByReal` takes Fusion's INTERNAL CENTIMETRES, and the `'mm'` argument
**only sets how the parameter is DISPLAYED** — it converts nothing. So the
table came out `body_length = 600`, `body_height = 300`, `hinge_pin_dia = 40`;
Fusion reported success; and `format_state_for_prompt` printed them back as
`600.00 mm`, which is a **faithful report of the wrong number**. That is why
nothing downstream said a word.

**The damage outlives its own step, and that is what makes this the most
expensive route of the six.** Every other one spoils a feature. This one
corrupts the shared table every later script reads, and the two halves of the
run then disagree for a reason no reader could see: `BoxBody` was built by a
catalog action from literal slot values and is correct, while the `Lid` was
hand-written, read `body_height`, multiplied by ten **entirely correctly**, and
landed at z=300. Read the lid script on its own and there is nothing wrong with
it.

**PROVED BY REPLAY, not by reading.** Step 57's arithmetic run against both
tables: on step 54's table it gives a plane at z=300 and a 596 x 398 rectangle
extruded 20 — the observed body, to the millimetre — and on step 09's it gives a
plane at z=30 and a 59.6 x 39.8 rectangle extruded 2, which is exactly the lid
the plan asked for. So that script is correct in every respect and the only
defect in the run is the table. It is also, incidentally, the clearest evidence
for the fourth capability gap below: what it hand-writes is a rectangle inset
0.2 on three sides and FLUSH at the back for the hinge, which is the one thing
`extrude_rectangle` cannot express.

**Every existing check was blind to it, each for its own reason**, and the
reasons are worth keeping because they are what scopes the new one:
`_raw_dimension_values` is scoped to the distance and angle SINKS and `add` is
not one of them; `_literal_in_typed_slot` wants a bare number in a slot the API
NAMES a length, and this slot is named `value` and holds a real `ValueInput`;
and `_millimetres_into_raw_sink` does treat `createByReal` as a sink but only
fires on a value PROVABLY millimetres — a parameter's own `.value * 10`, or a
name handed to a helper — and a bare literal is neither.

`_unit_declared_raw_value` is the check. Five things are load-bearing:

- **THE CLAIM IS CERTAIN RATHER THAN HEURISTIC.** The `units` argument states,
  in the author's own hand, which unit they believe they are writing, and
  Fusion honours it for display and not for the value. A literal paired with a
  declared unit that is not the internal one is therefore provably not the
  number that was meant, and the factor is exact.
- **Silent for `cm`, for `rad`, and for a unitless parameter**, because
  `createByReal` is already right there — which is the unitless-count case
  `_raw_dimension_values` is careful about, met one member over. An
  unrecognised unit string is silent too: it could be mass, time or
  temperature, and guessing at a factor is worse than saying nothing.
- **LITERALS ONLY**, the bargain `_literal_in_typed_slot` makes: a variable or
  a computed value may legitimately already be in centimetres.
- **EXACTLY TWO members in the whole Fusion API pair a `ValueInput` with a
  `units: str`** — `UserParameters.add` and
  `CustomFeatureInput.addCustomParameter` — read out of a real surface table
  (2704.1.53, 23,268 members) by scanning for a signature carrying both. That
  is what makes a member named `add` safe to key on at all, and the guard is
  the whole conjunction: the right arity, a `createByReal` LITERAL in the value
  slot, and a recognised unit STRING in the argument after it. Hand-written
  rather than read from the table at import, the choice `_DISTANCE_SINKS`
  already makes — the generated table is gitignored and so ABSENT on a fresh
  clone, and a check keyed on it would be silent in the ordinary case — with
  `test_preflight` asserting the list against the table WHEN one is present, so
  the two statements of the fact cannot drift.
- **ONE objection for one mistake made nine times**, naming every parameter it
  reached and bounded at `_UNIT_OBJECTION_NAMES` (4). A parameter table is
  written in a single call, so this fires nine times on the observed script —
  and nine near-identical bullets run past `ERROR_PREVIEW_CHARS`, which
  `_condense_error` truncates from the **FRONT** (a Fusion traceback carries
  its meaning at the end; a harness message carries it at the start). The
  builder would be handed the tail of the last bullet and none of the
  diagnosis, which is exactly what growing the catalog did to the
  unknown-action message. The whole rejection is 535 characters against a 600
  limit, and that PROPERTY is what the test asserts rather than the wording.

**MEASURED BEFORE SHIPPING**, the standard this file sets: **0 of the 97
known-good scripts** in the standing corpus (every catalog template through the
self-test groups, every code block in both cheatsheets, `FRESH_DOCUMENT_SCRIPT`)
and **1 of the 922 scripts that parse in the whole logged record** — step 54,
which Fusion recorded as `success`.

Both sheets state it in the UNITS **fundamentals** as an enforced WRONG/RIGHT
pair, and it has to be a fundamental rather than a `<<recipe:user_parameters>>`
line for the argument PR #175 already made about the sibling `.value` rule: a
plan that MARKS the action is the plan whose recipe gets trimmed, and it is
exactly the plan whose builder may still hand-write the table on a rebuild.
**Not hypothetical — in this run step 09 used the catalog action and step 54
hand-wrote all nine parameters anyway.** That took the builder sheet 245 over
its 55,000 bound after the paragraph was already cut from 13 lines to 9, so the
bound is raised to 55,500 with the reason recorded beside it.

**THE STATED LIMIT: `PREFLIGHT_OVERRIDE_AFTER` (2) CAN STILL LET IT THROUGH.**
Raise the same objection twice and the third identical script is sent to Fusion
regardless, because `check_script` is a heuristic and Fusion is the ground
truth — so a builder that insists on `createByReal` three times gets the 10x
table anyway. There is a real argument for exempting this one: the
byte-identical-resend refusal a few lines above it is already unconditional, on
the stated grounds that it "is not a judgement about the code at all... so there
is no false-positive direction to guard against", and that is exactly true here
too — literals only, recognised units only, internal units excluded, and the
objection names a correct form (`val_mm`) that always exists, so it cannot
dead-end a build the way a stale API table can.

It was NOT exempted, for two reasons. PR #175 did not touch the override and
"the same way PR #175 did" is the shape this fix was asked for; and **the
observed run wrote the table exactly once**, at step 54, so nothing has ever
approached the override on this path and changing a shared guard for it would be
the spend-on-a-hypothesis this file refuses everywhere else. Exempt it when a
run shows a builder pushing through, and not before.

17 mutations, all caught. Three were fixed on the way in and each is a trap
this file already records in another form: the vacuity case **RAISED** instead
of failing, which aborts the module and silently stops every check below it;
the grouping mutation crashed on tuple arity instead of exercising the width
assertions it was written for; and dropping the arity guard was **MISSED**
until a case with exactly two arguments existed, because every other snippet in
the section had either one argument or four.

### The state said how BIG every body was and never WHERE — 20260912_133121

Found live, in the run made to test the fix above. Its step 5 is
`[fillet_edges] Fillet the four exterior vertical edges of 'Base'`, and the
builder's own thought says why it hand-wrote it: *"The fillet_edges action does
not support selecting only exterior vertical edges, so we write a script to..."*
— the third capability gap below, stated in the first person. Both attempts then
failed, and the reason is a separate defect:

    if (abs(x-0) < tol or abs(x-80) < tol) and (abs(y-0) < tol or abs(y-60) < tol):
    ...
    Exception: Expected 4 edges, found 0

It hunted for corner edges at `(0,0)..(80,60)`, read off the plan's
`length base_length, width base_width`. `extrude_rectangle` **centres its block
on the origin**, so they are at `(±40, ±30)`. Two steps, both found zero, and
five consecutive failures then stalled the build before it ever reached
`[hinge]`.

**Nothing anywhere in the state could have told it.** The add-in exports
`bounding_box_mm` as `{min, max}` — the full extents — and
`format_state_for_prompt` rendered `BB 80.0×60.0×43.0 mm`, the SIZE, throwing the
position away. So the one number every hand-written script needs in order to
find an edge, a face or a position was exported, and half of it was dropped on
the way to the prompt.

That is the `top_opening_mm2` failure in its worst form. There, a field the
reviewers were told to read was never printed. Here the field IS printed and
**half of it is discarded**, which is why the derived key sweep in
`test_contracts` never noticed: `bounding_box_mm` is in the required set, it is
rendered, and the probe for it was the string `"42.0"` — which in that fixture is
`max[1]` AND `dims[0]`, so it matched whether or not the placement was rendered
at all. The probe is `"x -1.0..41.0"` now, which only the position can produce,
and both halves are asserted separately: a reader needs the SIZE to judge
proportion and the POSITION to find an edge, and rendering either alone was the
defect.

The line now reads `BB 80.0×60.0×43.0 mm at x -40.0..40.0  y -30.0..30.0
z 0.0..43.0`, and both cheatsheets say to read min/max for where the body is
rather than guessing a corner from the sizes that were asked for. It is the
`run_script` path that needs it, so it goes in the fundamentals — which put the
builder sheet 57 over its bound, and the paragraph was folded into the
`Read sizes` line it supersedes rather than raising the bound a second time in
one change.

One trap worth keeping: the first version named the local `span`, which is
already taken by `base_span_mm` twenty-six lines further down, and the state
rendered `BB 80.0×60.0×43.0 mm at 80.0`. It is `extents` now.

### The second "10x" was not a unit error: a finishing pass consumed the part — 20260912_142100

Run 2 of this round, made to test the preflight fix above, ended with a `Box`
**70 x 50 x 3.3 mm** against a planned 33 mm height. That reads as the same
ten-times error in the other direction, and it is not one.

The parameter table was correct from the first step to the last (`height`
33.0 throughout). What happened is in step 82, a batched
`[fillet_edges] body 'Box', radius 2, where all` on a box shelled to a 2 mm
wall: the two R2 rounds on either face of the wall meet across its 2 mm and
remove it, and Fusion keeps the floor. **Volume 21.4 -> 7.2 cm3, height 33 ->
3.303 mm, the top opening gone, faces 11 -> 34 — and the action printed
`filleted 24 edges at 2.0 mm` and reported success**, because its only
outcome guard was that the face count went up, which a collapsed part
satisfies easily. The hinge `[hinge]` had built correctly at step 39 (Box 3
holes, lid 2, pin 0) was already gone by then, in a delete-and-rebuild the
teardown gap below forces; step 58's fillet had collapsed the rebuilt box the
same way.

**`20260910_130331` met the identical collapse by hand, to the same 3.303 mm**,
and this file recorded it at the time as *"The fillet collapsed the part"*
without anything guarding the catalog action against it.

Both `fillet_edges` and `chamfer_edges` now compare the body's bounding box
before and after and refuse — which makes the add-in roll the whole script
back, walls included — when an axis shrinks by **more than 4x the radius AND
more than a quarter of that axis**. A sound pass leaves every extreme face in
place; only a knife-edge extreme may pull in, by a few radii at most, which is
why both bounds have to be exceeded before it speaks. The message names the
collapse, the cause (a size at or over half the thinnest wall) and that
resending cannot succeed.

**Measured over the record before trusting the bound:** every catalog-era run
(112) replayed, 20 successful `fillet_edges`/`chamfer_edges` actions with state on
both sides. The body's extents shrank at all in exactly **2** — run 2's step 56
and step 82, 29.7 mm each — and held in the other 18. So the guard fires on
precisely the defects and on nothing else in the record.

Executed against a stub rather than grepped, since an AST check that finds a
comparison is satisfied by a guard that never fires: the logged collapse is
refused on both actions; a pass that holds every extent, a 6 mm knife-edge
pull-in at R2, a shrink past 4x the size but under a quarter of the axis, and
one past a quarter of a small axis but under 4x the size are all silent. All
three mutations fail the suite — the raise deleted, AND weakened to OR, and
the size bound dropped.

### FOUND AND NOT FIXED: a SyntaxError is reported at line 1 of the escaped text

`20260912_133121`'s materials builder sent a script whose newlines were still
the two characters `\n`, and `check_script` answered:

    SyntaxError at line 1: unexpected character after line continuation character

`normalise_script` was right to decline: unescaped, the script has a GENUINE
indentation error at line 32 — `found = True` and then a deeper `break` — so the
repaired text does not parse either, and the guard keeps only a repair that does.
That is the contract working ("nothing here fixes a missing colon...").

**What is wrong is the message.** It reports the error from the RAW text, which
fails at line 1 because the whole script IS line 1, so the builder is told to
look at a line where nothing is wrong while the real fault is 31 lines down.
That is the *"Fusion's own wording is why several errors were retried instead of
fixed"* class, arriving from the harness's own mouth.

The fix is to report the error from the best-normalised form and say the
newlines arrived escaped, so the line number refers to the unescaped text. It
was NOT built here: it is a fourth mechanism in a round that already carries
three, and the phase it fired in stalls by construction anyway (applying a
material adds no timeline entry, so `_no_progress_scripts` reads a materials
build as a stall — a guard gap since fixed; see **The materials phase is not
a stall**). Careful if you do
build it: `_unescape_newlines` rewrites `\n` inside string literals too, so the
unescaped form is not always what the author meant, and the message must name
both readings rather than asserting one.

### Fusion updated itself, and its startup document refuses a second component — 20260915_164001

Between this round's runs Fusion auto-updated from **2704.1.53 to 2705.1.15**,
and 2705 gives every design an INTENT: Part, Assembly or Hybrid. Run 4 planned a
correct hinged box — fillets, then `[hinge]`, then filing, then joints — and its
step 14 `[make_component]` failed with:

    RuntimeError: 3 : Failed to create component: Part Design documents can only
    contain one component

That is every filed part, every joint and every hinge assembly this system can
build, and on 2704 the same action filed parts without trouble
(`20260911_152344`'s `LidPart:1`). The builder diagnosed it correctly in its own
`unknown_action` — *"We are in a Part Design document and cannot create multiple
components"* — which is the bounce working as designed, with nothing any plan
could do about it.

**Measured live, and the obvious reading was wrong.** A document made through
the API with `documents.add` is **Hybrid** by default; bodies, two components and
filing all work in it. What is **Part** is the blank document Fusion opens at
STARTUP. `start_in_clean_document` creates a new document only when the open one
holds something, so a run that finds the startup document empty builds straight
into it. Runs `20260915_162934` and `20260915_164001` both did exactly that:
neither printed a fresh-document line, and the one document open afterwards was
`Untitled`, Part, holding run 4's `BaseSolid` and `LidSolid`.

`HYBRID_INTENT_SCRIPT` switches a Part design to Hybrid and reads it back, and it
runs in both places a build can land: appended to `FRESH_DOCUMENT_SCRIPT`, and on
its own when `start_in_clean_document` finds the document empty — an empty
document is still left in place, since a new tab per attempt is what that branch
exists to avoid. Four things are load-bearing:

- **HYBRID, never Assembly.** Measured on 2705: an Assembly design refuses
  `moveToComponent` outright — *"Cannot copy a body into this component. The
  target document is an Assembly design, which cannot contain bodies"* — and every
  body-maker here builds a body in the root and files it afterwards.
- **Part -> Hybrid is the documented, supported change**, and the switch is READ
  BACK: a set that did not take is reported, because a Part design then refuses the
  first `make_component` forty minutes into the run.
- **An enhancement, never a dependency.** A Fusion with no `designIntent` at all
  (2704 and older) is silent, and a set Fusion refuses is caught and reported
  rather than raising out of a script whose real job is the document move.
- **Existing stdout markers are untouched**, byte for byte — `MOVED TO A NEW
  DOCUMENT`, `COULD NOT ACTIVATE THE NEW DOCUMENT`, `ALREADY EMPTY` — since
  `start_in_clean_document` is keyed on them. The user is told when the design was
  switched, and warned when it could not be.

Executed against fakes rather than grepped (the lesson `HELPER_PROBE` records):
a Part design switches, Hybrid and Assembly are left alone and silent, a set that
does not take and a set that raises are both reported, and a Fusion with no intent
API is silent. The pipeline half drives the real `start_in_clean_document` on an
empty document and asserts the intent script is sent, no document is created, and
the note reaches the user. Seven mutations were run and all fail the suite; one of
them (catching only `ZeroDivisionError` instead of every exception) fails by the
test module crashing rather than by a named check.

**EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-15.** In a scratch document
set to Part, a component was refused with run 4's own error; the SHIPPED
`HYBRID_INTENT_SCRIPT` text, executed inside Fusion, printed `DESIGN INTENT: Part ->
Hybrid`; the design read back Hybrid; and two components were then created and a
body filed into one (root bodies 0). The scratch document was closed unsaved.

### FOUND AND NOT FIXED: a planner answer that fails to parse is thrown away — 20260915_162934

That run died at the plan stage on `designPlannerAgent failed to produce valid
output after repair`, both attempts `Expecting ',' delimiter` (line 44 col 22,
then line 32 col 22). The endpoint answered a probe in 0.6 s minutes later, so
this is the model's output, not an outage.

**The text that failed to parse is recorded nowhere.** The run directory holds
the two `requirementsAgent` steps and the summary, and nothing of either planner
answer — `log` is written once a turn has produced a decision, and a turn that
never parses produces none. So whether this is a one-off or a repeatable escaping
defect (an unescaped quote inside a step string is the usual shape of that error
at that column) cannot be answered from the record, which is this file's primary
debugging tool. The fix is to write the raw text beside the `PipelineError` before
re-raising, the device `_execute` already uses for a bridge failure. Not built
here: one run, and a round that already carries its fixes.

### Five live runs on the fixed code, and what stopped each build — 2026-09-12 to 09-15

Same brief — *"Design a small hinged box with a lid that opens."* — and the same
configuration (`nvidia/nemotron-3-super-120b-a12b` +no_think) throughout, with the
dimension pause answered *80 x 60 x 45 mm on the outside ... 3D printed* when asked.

| run | code | reached / ended | what stopped the build |
|---|---|---|---|
| `20260912_133121` | preflight + position rendering + filing tier | finished / completed | plan step 5: `fillet_edges` cannot select vertical edges; the hand-written fillet hunted corners at (0,0)..(80,60) on a centred block |
| `20260912_142100` | same | killed by an OS reboot, no summary | **`[hinge]` built at step 39** (Box 3 holes, lid 2, pin 0), lost to delete-and-rebuild; then the R2 fillet collapse |
| `20260915_162934` | + fillet guard | plan / failed (PipelineError) | the planner returned unparseable JSON twice |
| `20260915_164001` | + fillet guard | stopped by hand | `[make_component]` on Fusion 2705's Part-intent startup document |
| `20260915_172014` | + design intent | finished / completed (1 body) | plan step 4, the lid: an off-centre rectangle `extrude_rectangle` cannot place, hand-written on the invented `setStartExtent` three times |

Four things come out of the five, read together:

- **The 10x did not recur in any of them.** The one ten-times-looking result, the
  3.3 mm box, is the fillet collapse above rather than a unit error.
- **The new preflight check never fired live**, and the honest reason is that no
  builder hand-wrote a parameter table in these runs: every one used
  `[user_parameters]`. It is insurance against the route `20260912_013504` took,
  not the reason these runs were clean.
- **No build produced a working hinged box, and the capability gaps are why.**
  Both builds that ran to the end (runs 1 and 5) stopped on a step the catalog
  cannot express — vertical-edge fillets in run 1, an off-centre lid in run 5 —
  hand-written instead and failing on API guesses. That is the first of the
  four gaps below measured as the live bottleneck rather than as a share of the
  record, and it is the thing to build next: an x/y placement slot on
  `extrude_rectangle` and a `where` that selects vertical edges.
- **The harness changed twice under the runs.** An OS reboot killed run 2, and
  Fusion auto-updated from 2704.1.53 to 2705.1.15, which is what surfaced the
  design-intent defect. `fusion_api_surface.json` was probed on 2704 and this
  worktree has none at all, so `_unknown_member_names` was silent on
  `setStartExtent` — re-probe on 2705 before relying on that check.

`python fusion_selftest.py` on Fusion **2705.1.15**, on the final code (2026-09-15): **262 PASS,
3 FAIL**, and none of the three is this work — `pattern_rectangular`'s 6-for-a-2×1 (both lines) and
the vision model no longer listed on this account. Every `fillet_edges` and `chamfer_edges` group
passes, so the consumed-part guard refuses nothing a real group asks for, and the hinge and
hinged-box groups pass on the first Fusion 2705 run of either.

### Half the builder's scripts are hand-written on a FULLY MARKED plan, and four missing capabilities are why

Asked separately from the 10x bug: `geometryAgent` takes the large majority of
every run's calls, so why is it still writing raw script when the planner is
now marking every step? Both recent runs had **100% marker coverage** — 13 of
13 and 11 of 11 — and both still hand-wrote about half their scripts:

| | 20260912_002353 | 20260912_013504 |
|---|---|---|
| plan steps marked | 13/13 | 11/11 |
| `run_script` decisions | 14 | 35 |
| `run_action` / batched elements | 18 | 29 + 14 |

**The builder is not ignoring the markers.** Classifying all 629 hand-written
`geometryAgent` scripts in the record by what their only mutating effect is:

| | scripts | share |
|---|---|---|
| builds something | 418 | 66% |
| delete-then-rebuild in one script | 94 | 15% |
| PURE TEARDOWN — `deleteMe`, creates nothing | 43 | 7% |
| PURE INSPECTION — reads and prints, mutates nothing | 35 | 6% |
| PURE RENAME — `.name =` only | 11 | 2% |

Four concrete capability gaps fall out of that, and each was confirmed against
`fusion_actions.ids()` rather than assumed:

- **NOTHING IN THE CATALOG REMOVES ANYTHING.** All 35 actions add or modify
  material; `unfile_component` deletes an empty occurrence as a tidy-up and
  that is the whole of it. So a builder that has built the wrong body has no
  action to undo it, and **137 of 629 hand-written scripts (22%) delete
  something**. This is the largest single gap and it is upstream of the 10x
  bug: step 53's hand-written cleanup is the **only script in the entire
  record** that deletes a user parameter (AST-verified, 1 of 942), and
  destroying that table is what forced the hand-written re-creation the new
  check now catches.
- **NOTHING RENAMES A BODY.** Only `combine.result_name` exists, added in
  PR #172 for its own reason. 11 pure renames, and this file already records
  the friction twice — a builder hand-wrote `BaseExt` to `Base` because
  `shell_body` keeps the name the plan changed.
- **`fillet_edges.where` is `('all', 'top', 'bottom')`**, so "fillet all
  external VERTICAL edges" — which is what both these plans asked for — is not
  expressible. This file already records that exact gap stalling PR #177's
  first finished hinge; it recurred here and cost four more hand-written
  attempts.
- **`extrude_rectangle` is centred on the origin.** It has `base_z_mm` but no
  x/y placement, so a lid inset by a clearance on three sides and flush at the
  back — which is the ordinary hinged-box shape, because the hinge needs the
  back flush — cannot be asked for. That is what the 16 hand-written lid
  attempts in `20260912_013504` were doing.

**NOTHING WAS BUILT FOR ANY OF THE FOUR, deliberately.** Each is a new action
or a new slot, and this file's own base rate for a catalog action's first
contact with real Fusion is **6 of 29 broken outright** — so four unverified
capabilities bundled beside a measured preflight fix would make one PR's claims
uneven in exactly the way this record keeps warning about. The teardown gap is
the one with both the highest frequency and a traceable causal link to the
reported bug, and it is the one to do next.

**And do NOT answer it with a preflight check.** "Deleting a user parameter is
wrong" was considered and refused: it is a JUDGEMENT, not a certain claim — a
parameter nothing drives can reasonably be deleted — and the new check beside it
blocks only because its claim is exact. One observed case is not grounds for
blocking on a judgement, which is the tiering rule this file applies everywhere
else.

**What the classification does NOT say** is how much of the hand-written half
is recovery from a defect rather than a missing capability. In
`20260912_013504` most of it plainly is: 28 of its 35 hand-written scripts come
after step 54 and are attempts to fix the 10x lid, so the preflight fix should
remove most of that run's hand-written load on its own. Re-measure the split on
a run that does not start from a corrupted table before reading these shares as
a standing property of the builder.

### Two of the four gaps, built — and `bottom` was never the answer to either

The section above names four capability gaps and says plainly that NOTHING was
built for any of them, because this file's base rate for a catalog action's
first contact with real Fusion is **6 of 29 broken outright** and four
unverified capabilities beside a measured preflight fix would make one PR's
claims uneven. Two of the four are built here, on their own, and they are the
two the five-run table measures as the LIVE bottleneck rather than as a share
of the record: **both builds that ran to the end stopped on a step the catalog
could not express**, hand-wrote it, and died on an API guess.

**`where` gains `vertical` and `outer_vertical`.** It was `('all', 'top',
'bottom')`, so *"fillet the four exterior vertical edges of 'Base'"* —
`20260912_133121` step 5, and `20260911_143823`'s last step before it — could
not be asked for at all.

**`bottom` was never the answer, and the reason is worth knowing because it
reads like one.** A vertical edge's `minPoint.z` IS the body's own low water
mark, so `bottom` has always matched every vertical edge along with the base
loop. It is over-inclusive for the word, and **this round left it alone**: it
was the behaviour every live self-test run had passed, and changing it would
have been a behaviour change bundled into a capability addition, which is the
thing this record keeps warning about. It was pinned as it WAS rather than as
its name reads, so the next person to notice would find a test saying so
instead of a bug. Run 2 below then measured what that costs, and the round
after narrowed it — see **`bottom` now means the base plane**. Read this
paragraph as the decision that round took, not as the behaviour today.

**THE SPLIT BETWEEN THE TWO NEW VALUES IS NOT DECORATION.** On a SHELLED body
`vertical` takes the cavity's corners too, and a 2 mm wall carries an outer and
an inner corner 2 mm apart: round both at R2 and the two rounds MEET and
consume the corner — which is the collapse `20260912_142100` logged at step 82
and the reason the consumed-part guard exists. So on the shape this was built
for, `outer_vertical` is the safe value and `vertical` is the dangerous one.
That guard's own message has been telling builders to *"narrow `where` to the
outer edges"* since PR #179, **naming a value that did not exist** — the
note-promises-what-the-template-cannot-build defect this file records for
revolve_curved_profile and `loft`, arriving in an error string.

Four things are load-bearing:

- **OUTER IS DISTANCE FROM THE BODY'S OWN AXIS, never from the origin.** A
  cavity's corners are strictly nearer the axis than the outside's, which is
  exact for the rectangular and round bodies this catalog makes. It is NOT
  exact for a body whose outer corners sit at different radii (an L-bracket),
  where it takes only the farthest — and that under-selects, which is the safe
  direction: fewer edges are rounded, the empty-selection and face-count guards
  still hold, and the printed line names how many of how many were taken so a
  wrong pick is visible in the log rather than silent.
- **ONE PICKER, NOT TWO COPIES.** `EDGE_PICK_FN` is shared by `fillet_edges`
  and `chamfer_edges` because the pair has drifted before — `chamfer_edges`
  shipped without the empty-selection guard its sibling had, on the MORE
  requested of the two. The test asserts they share it rather than that each
  happens to say the same thing today.
- **Squared distances, compared without a square root**, so this needs no
  `import math` in a template that would otherwise not have one.
- **It reads `boundingBox` and nothing else** — the same surface this pick has
  always used, so it adds no API the record has not already executed.

**`extrude_rectangle` gains `center_x_mm` / `center_y_mm`**, the names `hole`,
`cut_pocket` and `counterbore` already use for a position in this plane. Every
block this catalog made was centred on the origin, so a lid inset by a
clearance on three sides and flush at the back — the ordinary hinged-box shape,
because the hinge needs the back flush — could not be asked for.
`20260915_172014` stalled hand-writing exactly that on the invented
`setStartExtent`, three times. At 0 the arithmetic is byte for byte what it has
always been, which is what keeps every existing call on the path that has
executed against real Fusion.

**Its placement guard now covers x and y, and that is not symmetry with z.** A
CENTRED rectangle is symmetric about both axes, so a sketch plane whose axes
were swapped or reversed drew the IDENTICAL loop and nothing could tell —
the old sweep_handle and revolve_profile each shipped exactly that defect on a
plane that had "worked" for a symmetric case. The moment a centre is off-origin
the mistake has somewhere to show. A rounded corner is tangent to both sides
and so moves no extent, which makes the check an identity rather than a
tolerance.

**Executed rather than grepped**, and 17 of 17 mutations fail the suite.
`_pick_run` drives the real templates over stub edges carrying real geometry
and reports WHICH edges were taken, because an AST check that finds a
comparison is satisfied by a selection that takes the wrong ones. **Two were
MISSED first and both were the check being vacuous rather than the code being
wrong** — every fixture box was centred on the origin, so "measure the radius
from the origin" agreed with "from the body's axis" on all of them; and the
refusal check matched `where=vertical`, which the message interpolates anyway,
so it passed with the description dropped outright. The first is fixed by a
box placed at (100, 50), which `center_x_mm` is what makes buildable.

**And the `extrude_rectangle` stub had never executed the rounded-corner branch
at all.** `_Stub` answers `arcs.count` with another stub, which is never 4, so
every call with `corner_r_mm` set raised *"produced N arcs, not 4"* and the
whole branch was unreachable. It matters now, because a tangent arc moving no
extent is the premise the placement check rests on: if that were wrong the new
guard would fire on every rounded block.

**The builder sheet's bound goes 55,500 -> 56,000**, deliberately and with the
reason recorded beside it: these are SLOTS on actions that already exist, so
nothing here is the index growing, and they are trimmed with their action for a
plan that does not mark one.

#### EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-16

`python fusion_selftest.py` with the add-in stopped and re-run from this
checkout: **279 PASS, 2 FAIL**, and neither failure is this work — both are
`pattern_rectangular`'s 6-elements-for-a-2x1, the quirk this file has recorded
since it was found and deliberately refuses to fudge. Both new groups pass on
their first live run, with no template change:

| group | declares | result |
|---|---|---|
| a shelled box: only the OUTER vertical corners rounded | 1 body | pass |
| a lid placed off-centre: inset three sides, flush at the back | 2 bodies | pass |

**A body count is not the whole of the proof here, so both were measured
directly** in a scratch document, closed again. On a shelled 80 x 60 x 43 box
with a 3 mm wall — 24 edges, 11 faces:

| `where` | edges taken | what it said |
|---|---|---|
| `all` | 24 | every edge |
| `top` | 8 | the top edges |
| **`bottom`** | **8** | **the base loop AND the four outer verticals** |
| `vertical` | 8 | 8 of 24 edges — the outer four and the cavity's four |
| `outer_vertical` | **4** | 4 of 8 vertical, at **r=50.0 mm** from the axis |

`r = sqrt(40^2 + 30^2)` is exactly 50.0, and the `bottom` row is the
over-inclusion this section describes, confirmed live rather than reasoned
about: it is why `bottom` was never the way to ask for the vertical edges.

The lid, on the same bridge:

    Lid volume 9401.0 mm3, 79.0 x 59.5 mm footprint, corner R0.0,
      x -39.5..39.5, y -29.5..30.0, z 43.0..45.0 mm
    filleted 4 edges at 1.0 mm — the outermost vertical edges
      (4 of 4 vertical, at r=49.5 mm from the axis); faces 6 -> 10

Inset 0.5 on three sides and **flush at the back at y=30.0**, standing on a box
that ends at 43 — the shape a hinge needs, landed to the millimetre. Two things
that could only be settled here: the placement guard did NOT fire, so the
offset construction plane's axes ARE the world's, which a centred rectangle can
never reveal; and r=49.5 is measured from the LID's own axis at y=0.25 rather
than from the origin, which is the distinction the origin-measuring mutation
tests.

#### And the builder REACHED FOR IT, live — 20260916_205543

The self-test proves the template executes. What it cannot show is whether a
builder asks for the thing, which is the whole question, since both gaps were
measured as the live bottleneck rather than as a share of the record. Run
`20260916_205543`, same brief and configuration as PR #179's five, step 32:

    thought: Step 5: Fillet the outer vertical edges of 'Base' with radius
             fillet_radius (1.5 mm). Use the fillet_edges action with
             where='outer_vertical'.
    stdout:  filleted 4 edges at 1.5 mm — the outermost vertical edges
             (4 of 8 vertical, at r=36.1 mm from the axis); faces 11 -> 15

**4 of 8 on a shelled box** — the outer four taken and the cavity's four left
alone, which is the whole reason the two values are separate. `r=36.1` is
`sqrt(30^2 + 20^2)` for a 60 x 40 box, so it is measured from that body's own
axis. This is the same plan step that `20260912_133121` hand-wrote, where the
script hunted corner edges at (0,0)..(80,60) on a centred block, found zero,
and stalled the build.

**Both `extrude_rectangle` calls passed `center_x_mm`/`center_y_mm`
explicitly**, at their defaults, from the builder's first body-maker call — so
the slots are visible and used even where this particular plan needs no
offset. The new placement line is in the live output too:

    BasePlate volume 7200.0 mm3, 60.0 x 40.0 mm footprint, corner R0.0,
      x -30.0..30.0, y -20.0..20.0, z 0.0..3.0 mm

**THE BUILD COMPLETED ITS WHOLE PLAN, which no run on this brief had done.**
Step 39 is `done` after all fourteen steps — base, side walls, lid, thumb
notch, both fillets, `[hinge]`, two `[make_component]`s, `[joint]` and
`[joint_limit]` — 31 scripts with 8 failures in 32 minutes. `summary.txt`
records `build attempts: 1. geometry done`. The run itself then ended
`failed (PipelineError)` in the REBUILD, for a reason that is none of this
work's: see the teardown below.

**The reviewers are fast now, and that is the vision default rather than
anything here.** `analysisAgent` cost **12.4 s** and `critiqueAgent` **13.8
s** in this run, against the **1646.8 s** and **1553.3 s** this file records
for `20260813_233134` — the run that motivated `model_bench.py --vision`.
Both stages ran; neither degraded to text-only.

**And what the inspector said was mostly wrong.** It failed the part on D6 for
"no flat base (base 0 mm2)" — the bodies are inside components by then — on D9
for an H/D ratio "outside the **Coffee mug** family band" on a hinged box, and
on the claim that "critical steps (11-14) were never reached", which the
logged responses show succeeded. That is the same shape this file already
records for `20260911_143823` ("the lid not standing") and `20260910_181603`
("the base lying on its side"), now on a working vision model, so it is the
stage's judgement rather than a degraded call.

**THE REBUILD DIED ON THE TEARDOWN GAP, which is the one this file already
names as next.** The critique's fixes sent the builder back, and its first
move was a hand-written script whose own thought reads *"Starting from
scratch: clear existing geometry to ensure a clean build per the approved
plan"* — deleting every occurrence, every body, all **16 sketches** and every
user parameter. On a parametric design each `deleteMe()` forces a recompute,
and Fusion sat at **171-173% CPU for over five minutes** without returning,
so the bridge timed out at 90 s and the run ended. Measured, not inferred: the
add-in logged the request and never logged a result, and Fusion was busy
rather than idle, which rules out the dialog and the App Nap causes this file
documents. It is the "NOTHING IN THE CATALOG REMOVES ANYTHING" gap — 22% of
all hand-written scripts — arriving as a wall-clock failure rather than as a
wrong part, and it is also the script class this file warns destroys the
parameter table.

**A THIRD GAP IS WHAT THIS RUN ACTUALLY FOUGHT, and it is not either of
these.** Plan step 4 asks to shell a block "removing the top and bottom faces"
— a tube — and `shell_body.open_face` is a single enum. The builder said so
itself, in the first person, the way `20260912_133121` did about vertical
edges:

    Step 4: Shell WallBlock, removing top and bottom faces ... note it only
    removes one face. We need to remove both top and bottom. We'll call the
    action twice

Calling it twice fails, because the second shell meets an already-hollow body.
That cost **seven turns** (steps 11, 12, 16, 17, 20, 21, 22) plus a delete and
a rebuild, before the builder escaped it at step 24 with `extrude_rectangle` +
`combine` — CONSTRUCTION_STRATEGY's own SUBTRACT THE NEGATIVE, reached without
being told. Read that as the fourth capability gap arriving on schedule rather
than as a defect in this work, and as the reason a gap costs a build even when
the builder eventually routes around it.

**One gate finding in that run was junk and was acted on.** Its last round
demanded `thumb_notch_depth` be raised to "at least 25mm" on a 3 mm lid — the
finger-clearance floor applied to a notch rather than to an opening fingers
pass through, which is the narrowing PR #178 already made for the bare word
`finger`. Step 28 spent a turn setting it and failed. Not this work's, and not
fixed here.

#### Run 2 reached it by a different route, and found what `bottom` costs — 20260916_220103

Same brief, same configuration, answered 80 x 60 x 45. Its plan shells only the
TOP face, so it never met run 1's tube problem, and its build also finished:
`done` at step 36 in 24:51, with base, lid, hinge pin and joint.

**The collapse guard fired live, on the exact geometry the split exists for.**
The gate talked the planner out of `outer_vertical` and into `where=all` after
the hinge (see below), the builder sent it at R2 on a 2 mm wall, and:

    ValueError: the fillet CONSUMED the part: Base went from 43.0 to 3.3 mm
    along z ... Use a radius under half the thinnest wall, or narrow `where`
    to the outer edges — resending this cannot succeed

**3.3 mm** is the same number `20260912_142100` step 82 and `20260910_130331`
each reached, here refused instead of reported as success. The discrimination
is right too: the identical `where=all` R2 call SUCCEEDED on `LidBlock`, a
solid 2 mm plate with no cavity, and was refused on the shelled `Base`.

**And the builder then took the remedy, which this PR is what makes
followable.** Its next thought: *"Perform fillet on Base and LidBlock with
radius 1.5mm, targeting bottom and outer_vertical edges"*. Before these values
existed, "narrow `where` to the outer edges" named nothing.

**THE FIRST EVIDENCE THAT `bottom`'S OVER-INCLUSION IS HARMFUL AND NOT MERELY
MISNAMED.** That pair of calls — `where=bottom` then `where=outer_vertical` on
the same body — is a sensible finishing sequence and it cannot work, because
`bottom` has ALREADY taken the four verticals. The first call rounded 8 edges
(faces 11 -> 23) and the second came back
`FILLET_NO_EDGE_FOUND - No fillet edge found`, having nothing left to round.
Recorded, and fixed in the round after. Narrowing `bottom` is a behaviour
change to code every live self-test had passed, so it did not belong in a round
whose whole argument was that it only ADDED values. What this run supplied is
the measured case a later round would need — a naming quibble does not earn a
behaviour change and a blocked finishing pass does. See **`bottom` now means
the base plane** below.

**It finished.** `ended: completed`, `reached: finished`, 5 bodies in ABS —
build attempt 1 `done` at 27 steps / 24 scripts / 5 failures, the rebuild
stalled, and the materials phase "stalled" on the no-progress guard, because
applying a material adds no timeline entry (since fixed: **The materials phase
is not a stall**). 51
calls, 1,304,656 tokens, 2615.7 s of model time. Both of this round's runs
therefore got a build through, and the ledger now reads 4 runs on this
configuration, 3 completed.

**The gate is what removed `outer_vertical` from this plan.** Its first round
objected that step 6 filleted *before* the hinge and demanded the fillet be
moved after it — the opposite of what run 1's gate said, and the opposite of
the order `_finish_after_hinge_findings` and `[hinge]`'s own note ask for. The
planner complied, putting `where=all` after both the hinge AND
`make_component`, at which point `_filing_order_findings` blocked it as
unreachable. The third round then corrected itself, naming the right fix —
*"fillet only outer_vertical edges before hinge"* — but the revision cap had
been reached and the plan built as it stood. So the arithmetic protected the
run from its own reviewer, twice, and the reviewer's advice cost the plan the
safe value.

**Two harness guards fired correctly on the way**, both refusing rather than
truncating: `run_actions` was sent **8 actions** and answered *"8 actions is
more than the 5 one call may run. Send the first 5 and the rest next."*, and
every gate round's blocking findings were the arithmetic's rather than the
reviewer's.

**One shape defect worth a future round:** this reviewer emitted its `issues`
as a list of DICTS (`{'issue': ..., 'fix': ...}`), which reaches the planner's
feedback as a Python repr. `AGENT_OPTIONAL_FIELDS` types `issues` as a list and
does not check the ELEMENT type, so a list of dicts passes the boundary exactly
as a list of strings does.

**The `outer_vertical` tolerance is LINEAR, and it was not at first.** Held as
a squared radius the `0.0005` slack read in cm-squared, which at a 50 mm corner
is five ten-thousandths of a millimetre — far tighter than the comment beside
it claimed, and a tolerance whose real size depends on how far out the corner
happens to be is not one anybody can reason about. Found by re-reading the
rendered template rather than by a test, because every fixture is symmetric
enough that both readings agree.

### `bottom` now means the base plane — 2026-09-17

The round above added `vertical` and `outer_vertical` and deliberately did not
touch `bottom`, on the stated grounds that it only ADDED values. It also left
the argument for narrowing on the record, and this is that change: **one
clause**, from the edge's low end to its high one.

```python
# was: every edge that REACHES the bottom
[e for e in _all if e.boundingBox.minPoint.z <= _lo + 1e-6]
# now: every edge that LIES in the base plane
[e for e in _all if e.boundingBox.maxPoint.z <= _lo + 1e-6]
```

**A vertical edge's `minPoint.z` IS the body's own low water mark**, so the old
test matched all four corners along with the base loop. Measured live on a
shelled 80 x 60 x 43 box, `bottom` returned **8** edges where the word names 4.

**What made it worth changing is a cost, not a naming quibble**, and that is
the whole bar this file sets for touching working code. `20260916_220103`'s
builder was refused by the collapse guard, took its advice, and sent
`where=bottom` and then `where=outer_vertical` on the same body — a sensible
finishing sequence. The first rounded 8 edges (faces 11 -> 23) and the second
came back `FILLET_NO_EDGE_FOUND`, with nothing left to round. A value whose
over-inclusion silently eats the next step's work is a defect rather than a
misnomer, and **`chamfer_edges` defaults to `bottom`**, so this is the most
exercised path in the pair rather than a corner of it.

Four things are load-bearing:

- **THE HIGH END IS THE WHOLE TEST.** `maxPoint.z <= _lo` implies the low end
  is there too, so it states "this edge lies at the bottom" in one comparison
  and needs no second clause to go stale against.
- **`top` NEVER HAD THE SAME BUG**, and is untouched byte for byte. It tests
  `minPoint.z >= max(minPoint.z)`, and a vertical edge's minPoint sits at the
  BOTTOM, so it has never matched one. The asymmetry in the old pair was real
  and only ever ran one way.
- **A BODY WITH NO FLAT BASE IS NOW REFUSED RATHER THAN GUESSED AT.** A cone on
  its apex has no edge in its base plane, and the old test picked its lateral
  seam — an edge that reaches the low water mark and is not a base edge by any
  reading. It reaches the empty-selection guard instead, which names `where`,
  the description and the body's total edge count. That is the direction this
  file always takes: a refusal that says what it looked for beats a finishing
  pass on whatever happened to hang down.
- **THE DESCRIPTION CARRIES A COUNT**, alone among the five values, and the
  reason is this round rather than symmetry: `bottom` is the one value whose
  selection has MOVED, so a log has to show what it really took. It reads
  `the edges in the base plane (4 of 12 edges)`, which states the rule in the
  line a builder gets back.

**EXECUTED rather than grepped**, on the stub that carries real edge geometry
and reports which edges came out — the same harness the two new values use,
because an AST check that finds a comparison is satisfied by a selection that
takes the wrong edges. Twelve new assertions across the pair: the base plane
and not the verticals, every picked edge really AT the base, the count in the
description, a shelled box still yielding only the outer base (its cavity floor
stands a wall above the base plane), the no-flat-base refusal, and the run-2
pairing as the property it actually is — **the two selections are disjoint and
neither is empty**.

**All 4 mutations fail the suite**: the old `minPoint` test put back, the count
dropped from the description, the comparison made against the high water mark,
and the tolerance widened to a millimetre.

`fusion_selftest.py` gains the group that proves the remedy live — *"a
finishing pair: the base plane, then the outer corners"*, a shelled box
filleted `bottom` and then `outer_vertical`, declaring **1 body**. The body
count is not what makes it worth running: against the old picker the SECOND
step raises, so the group is red for the exact reason run 2 was.

#### EXECUTED AGAINST REAL FUSION — 2705.1.15, 2026-09-17

`python fusion_selftest.py` with the add-in running and no reinstall — the
picker is client-side, so it travels over the bridge with each request and the
installed add-in never holds a copy of it. **288 PASS, 2 FAIL**, and neither
failure is this work: both are `pattern_rectangular`'s 6-elements-for-a-2x1,
the quirk this file has recorded since it was found and deliberately refuses to
fudge. The new group, *"a finishing pair: the base plane, then the outer
corners"*, passes on its first live run and leaves the 1 body it declares.

**A body count is not the proof here, so all five values were re-measured
directly** on a shelled 80 x 60 x 43 box, wall 3, in a scratch document closed
unsaved — 24 edges, 11 faces:

| `where` | 2026-09-16 | now | |
|---|---|---|---|
| `all` | 24 | 24 | |
| `top` | 8 | 8 | |
| **`bottom`** | **8** | **4** | and **none of them vertical** |
| `vertical` | 8 | 8 | |
| `outer_vertical` | 4 | 4 | at r=50.0 mm from the axis |

The `bottom` row is the change, measured rather than reasoned about: `4 of 24`
against the 8 the same box returned the day before. The other four rows are
byte-identical behaviour and read identically.

**And the pairing run 20260916_220103 could not make**, on that same geometry,
both calls at R1:

```
filleted 4 edges at 1.0 mm — the edges in the base plane (4 of 24 edges); faces 11 -> 15
filleted 4 edges at 1.0 mm — the outermost vertical edges (4 of 8 vertical, at r=50.0 mm from the axis); faces 15 -> 23
FINAL bodies=1  faces=23  z 0.0..43.0 mm
```

**It lands on the same 23 faces run 2's FIRST call reached alone**, from the
same 11 — a different box by a couple of millimetres, and the same topology, so
the counts are comparable. That is the whole point rather than a coincidence:
the same eight edges get rounded either way. The old picker did all eight in the first call
and left the second nothing to find; the new one does four and four, which is
what the builder asked for. The body is still 43 mm tall, so nothing collapsed.

### The dead vision model was a `.env` override, not the default — 2026-09-16

PR #179 recorded `NVIDIA_VISION_MODEL` failing the self-test because
`nvidia/nemotron-nano-12b-v2-vl` "is not currently listed on this account", and
called it a local configuration fact rather than a code defect. Measured, that
is exactly right and worth stating precisely, because the two halves sit in
different files:

| | |
|---|---|
| `llm.py`'s DEFAULT | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` |
| the MAIN checkout's `.env` | `NVIDIA_VISION_MODEL=nvidia/nemotron-nano-12b-v2-vl` |
| that model, on `client.models.list()` | **NOT LISTED** (82 models are) |

So the shipped default is already a model this account can reach, and the
degradation comes from a gitignored override that pins the model the default
moved away from. **Nothing in the repository needs changing**, which is the
answer this bench exists to be able to give with evidence rather than by
reading the catalogue.

`python model_bench.py --vision`, on a real 387 KB ISO render, one sample each:

| model | ok | seconds |
|---|---|---|
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (the default) | yes | **10.9** |
| `meta/llama-3.2-11b-vision-instruct` | yes | 11.8 |
| `google/gemma-3-12b-it` | NO | 0.1 (404) |
| `nvidia/llama-3.1-nemotron-nano-vl-8b-v1` | — | NOT LISTED |

Two things to carry forward. There is a **working alternate 0.9 s behind the
default**, which is the useful half of the table — somewhere to go without
re-running anything. And `google/gemma-3-12b-it` returned **404 while being
listed**, which is the third time this file has recorded that shape: being in
the catalogue is still not being enabled for the account, and the probe remains
what decides.

`--candidates` was deliberately NOT used: two of that shortlist,
`meta/llama-3.2-90b-vision-instruct` and `google/gemma-4-31b-it`, are already
measured here at **1513 s** apiece — the full `max_retries=4, timeout=300.0`
budget — so re-probing them would have cost most of an hour to reconfirm a
number this file already carries.

### A list slot refused the only shape an agent naturally sends

`namelist` and `numlist` did `str(value).split(",")`, so a JSON array
stringified to `"['base_dia', ...]"` and split into `"['base_dia'"` — not an
identifier. The step then failed on its FIRST element with a message about
quoting rather than about shape. **23 logged steps died that way**, 21 on
`names` and 2 on `values_mm`, every one of them a build's opening action at the
50-1000 s a call this endpoint measures.

Nothing said which shape was wanted either: `_slot_lines` rendered
`names: parameter names` and stopped, so there was no way to get it right
except by being corrected afterwards. `points` had taken both shapes since it
landed; this is that precedent applied to the two kinds that predate it. Both
shapes now render byte-for-byte the same script, every element is still
validated one at a time (a name carrying code inside an ARRAY is still
refused), and the builder's view states the shape.

### Ten rejections were about how the text was WRAPPED

`20260905_205055` step 27 sent a whole correct script whose newlines were still
the two characters `\n`, and preflight answered *"unexpected character after
line continuation character"* — a message about the artifact rather than about
the script, so the next turn had nothing to act on. Step 18 sent one whose
first line was flush and every line after it indented two spaces, which is what
a model writing into an indented JSON block emits. Across the record that is 7
and 3 rejections.

`llm.normalise_script` repairs both. **The guard is the whole design**: a
repair is attempted only when the script as sent does not parse, and kept only
when the repaired text does — so a script that runs today is never touched, and
the alternative in every case this fires is a certain rejection. Every
transformation is pure re-formatting, which the tests assert by comparing PARSE
TREES rather than text.

Deliberately NOT a general repair. Nothing here fixes a missing colon, an
unbalanced bracket or an unterminated string: those are the script being wrong,
`check_script` says so precisely, and guessing at them would be the silent
rewrite the guard exists to rule out — a genuinely broken script is still never
sent, driven through the real builder.

Three traps, all found by mutating rather than by reasoning. **Unescaping runs
first and on its own** rather than as one entry in a list of alternatives,
because a script can arrive both escaped and indented — and with the two
combined into single entries, deleting either individual repair left the suite
green. **A leading blank line is not "the first line"**: an escaped script
opens with one where its leading `\n` was, and counting it as the first puts
the flush opening statement into the set whose shared indent is measured, which
comes out zero and silently repairs nothing. And **two guards were deleted
rather than tested** — a first-line-is-flush test and a shared-indent-is-zero
test, both decided twice by the parse guard, which is the branch-no-test-can-
fail-on rule this file already applies to `_stall_reason`'s floor and the sweep
breach guard.

The case that catches the early return is the one worth keeping: **a bracket
continuation**, which is valid AND stays valid when flattened, so every other
guard lets it through. Without the early return that script is rewritten and
the run log carries a note claiming a repair on a script that was never broken.

**And both call sites are pinned.** Every unit check against `normalise_script`
passes with the call deleted from `run_builder` — the miss this file records
for the settled-row chip at `_settle` — so `test_actions` drives the real
builder and asserts on the text that reached Fusion, and `test_contracts` pins
both senders off the AST, since a source grep for this is satisfied by the
comment explaining the bug.

### What was NOT changed, and why

**The 53 preflight rejections for a member no class in this Fusion has are
preflight working**, not a defect to fix here: `_unknown_member_names` already
answers with the closest real member and, for an invented Java-style setter,
with the rule that Fusion exposes values as properties. The same goes for the
25 undefined names. Those are the model guessing at the API and being stopped
before it costs a Fusion round-trip, which is what that check is for.


## A closed loop is not a SIMPLE loop, and profile_of() used to guess

Every profile-based action in the catalog — every revolve_profile,
`extrude_rectangle`, `hole`, `cut_pocket`, `counterbore`, `loft` section,
`pin_socket` shank and socket — rests on the same two helpers: `poly()` draws
a closed loop from mm points, `profile_of(sketch)` hands back the region to
build from. Both only ever guarded against the loop failing to close at all
(`profiles.count == 0`). Neither guarded against the loop closing into MORE
than one region, which is a closed loop by every check that existed — Fusion
raises nothing, `profiles.count` is simply 2 (or more) instead of 1, and
`profile_of(sketch)` with no index handed back `item(0)`: whichever region
Fusion happened to order first, with no error and no way for anything
downstream to tell it apart from the one that was actually meant. This is the
exact shape this file keeps finding elsewhere under a different name — `max()`
picking the wrong face in `shell_body`, `pattern_rectangular` returning 6
elements for a request of 2 — a step that reports success and quietly built
something else. `slot_cut`'s own comment already named the risk directly:
*"Overlapping shapes leave Fusion computing several sub-profiles, and
`profile_of(sk)` takes the first — which on a stadium drawn that way is one
end cap."* That comment described the general defect and shipped a fix scoped
to one action; the defect itself sat underneath all seventeen others.

A loop closes into more than one region two ways, and both are real risks
for a generated script rather than hypothetical: a **self-intersecting**
polygon (points given out of order, so the outline crosses itself and splits
into a bowtie of two triangles instead of one quadrilateral) and a
**zero-length segment** — two consecutive points at the same spot, usually
two dimensions that were meant to differ (a wall thickness, an inner vs. outer
radius) coming out equal by mistake, which Fusion may fold into a degenerate
near-zero-area sliver rather than raising.

`poly()` now refuses both **before** anything reaches Fusion, with an error
that names the actual mistake — the duplicated coordinate, or the two edges
that cross — rather than letting Fusion accept the geometry and leaving the
wrong pick to `profile_of()` three lines later. `profile_of(sketch)` called
with **no index** now additionally refuses outright when `sketch.profiles.count
> 1`, naming the count and pointing at the two ways to actually proceed: fix
the sketch so it closes into one loop, or pass the index deliberately
(`profile_of(sketch, 1)`) once `profiles.count` has genuinely been checked.
Passing an index explicitly is unchanged and still trusted — `flute_band`'s
own multi-circle sketch is deliberately multi-profile and never calls
`profile_of()` at all, and `slot_cut`'s pre-existing `profiles.count != 1`
guard still fires first with a message specific to a slot, which `profile_of`'s
general one cannot be.

**This is pure plane geometry, not a Fusion API surface, so it needed no live
Fusion to prove.** Unlike `_is_planar` or `_base_span_mm`, which read live
`face.boundingBox`/`geometry` objects whose shape is a fact about one Fusion
build, both new guards run entirely over the `(x, y)` mm pairs the caller
passed in and raise before a single Fusion call is made — no enum member, no
SWIG object, nothing that could differ across a Fusion version. Driven every
existing catalog template's actual point lists by hand rather than assumed:
every `poly()` call in `fusion_actions.py` builds a straight-sided quad or a
regular N-gon from slots that are already individually validated (a `mm` slot
refuses `<= 0`, `to_z_mm > from_z_mm` is checked before clear_void ever
sketches), so none of them can trip either new guard — confirmed by running
the full suite, `test_actions.py` included, unchanged. `tests/test_addin_helpers.py`
execs the real helper source (as it already did for the 0-profile case) and
drives both a self-intersecting and a vertex-touching sketch to a raise, and a
genuinely concave-but-simple polygon (the shape a tapered vessel profile
routinely is) through to a clean build — the failure mode this file keeps
recording for a geometric guard is a false positive on ordinary correct work,
and a concave polygon is the ordinary case an orientation-based crossing test
could get wrong if it were not checked.


## The two cheatsheets had drifted, and every "both cheatsheets now..." was unchecked

`instructions.py` drives the single-agent loop and `agents/geometryAgent.py`
the pipeline. Perhaps fifteen fixes in this file begin "Both cheatsheets
now..." — each a claim about the pair, and **nothing checked one.** One had
drifted, and it is the worst one to lose.

**`JOINING ONE FORM TO ANOTHER` existed only in `geometryAgent`.** This file
states plainly that *"Both cheatsheets carry it as a fundamentals section"*;
that was not true when it was written. The single-agent sheet had the
arithmetic — the embed bounded by the wall, `r(z)` per height, the span that
follows the depth — folded **inside its SWEEP recipe**, so a build attaching a
lug, a boss, a rib or a spout with an extrude-join never read any of it. That
is the reported defect exactly: *"it's not just an issue with mug handles,
it's more global"*, three separate times.

The general section is now in both, and `test_cheatsheet` pins eighteen
concepts — each with a logged run behind it — as present in both sheets. Two
things about it. The probes are **strings only present where the concept is
taught**, never paraphrases, because a loose match goes green on prose that
merely mentions the subject. And both sheets are asserted non-trivial first,
so an extractor that stopped finding either cannot make all eighteen vacuous.

One trap fixed on the way past, and it is the same shape as the section this
file already records for `sweep_recipe`. That extractor scoped to the first
line CONTAINING the word `SWEEP`, and the new section legitimately refers to
"the SWEEP recipe below" — so every check in that section silently rescoped to
a paragraph of prose, and six of them failed. It is anchored at the START of a
heading line now. A scope that loose was already recorded as having misled
this test once, from a different cause.


## A joint could describe motion and never bound it

`joint` states that a revolute joint turns and a slider travels; nothing
before this said how FAR. A hinge with no limit spins a full circle rather
than stopping at the box it is meant to close onto, and a slider runs off the
end of its own rail — `ASSEMBLY_FIT`'s own worked line, *"a hinge whose lid
fouls the box at 30 degrees is a hinge that does not open,"* names exactly the
half this closes: a lid that does not open because it swings PAST where it
was meant to stop is the identical failure to one that never got a hinge at
all, and nothing in the catalog could express the fix.

**EXECUTED AGAINST REAL FUSION, 2026-09-08, Fusion 2704.1.53, and both
branches built clean on the first live run.** The add-in was stopped and
re-run from Utilities > Add-Ins right before, from the main checkout's
worktree under test rather than a stale copy, per the installer's own
warning. Both self-test groups below passed with no template change:
`joint_limit` bounded `CapHinge` to 0–100° on the existing hinge group, and
the new *"a slider joint, bounded to a travel range"* group bounded
`BlockSlide` to ±30 mm — the read-back guard confirmed both, and neither
group's four-count assertion (0 loose bodies, 2 parts, 1 joint, 2 component
bodies) moved. This project's own base rate for a new action's first live
contact is 6 of 29 broken outright (see **The catalog was finally run against
real Fusion** above); `joint_limit` is the exception rather than one more
data point for it. The only self-test failure that run was the pre-existing,
unrelated `pattern_rectangular` quirk (6 elements for a 2×1 request), which
this file already documents and refuses to fudge.

`joint_limit` takes an EXISTING joint by name and bounds either its rotation
(degrees) or its travel (millimetres), never both on one call, and either
bound alone is legitimate — a one-sided stop is a real thing to want. Four
things are load-bearing, and all 9 mutations of them fail `tests/test_actions.py`:

- **`JointLimits` is plain settable floats, not a `ValueInput`.** Every other
  dimension in this catalog goes through `val_mm()`/`val_deg()` because a
  feature dialog wants that object; a joint's `rotationLimits`/`slideLimits`
  do not, so the conversion is `math.radians()` for an angle and the existing
  `mm()` helper for a length — the same internal centimetre float every other
  plain numeric property in this add-in already reads and writes. Getting the
  two swapped between the branches is the shape this whole file calls the most
  expensive bug in the system, arriving by a fourth route: a slider bounded to
  `mm(35)` where `math.radians(35)` was meant asks for a stop at 2006 mm
  instead of 35, and nothing about the write raises — the property accepts any
  float. Caught only by asserting the ACTUAL number landed on the fake's
  `minimumValue`/`maximumValue`, in the unit `JointLimits` itself uses, rather
  than merely that the call did not raise — a swapped-conversion mutation
  passes every other check in the section, because the stub simply reports
  back whatever it was handed. This is the same trap the read-back guard below
  cannot see on its own.
- **The motion type is matched against the add-in's own `_JOINT_TYPE_NAMES`
  ordinals (1 revolute, 2 slider), never assumed.** Giving degrees to a joint
  Fusion reports as anything else, or millimetres to one that is not a slider,
  is refused by NAME — "not a revolute joint (motion type 2, not 1)" — rather
  than silently writing to whichever limits object happens to be non-`None`.
  Rigid, cylindrical and ball joints are deliberately NOT reached: `planar`
  and `pin_slot` were already left out of `joint` itself "to keep the new API
  surface small; add them when something needs one," and the same caution
  applies here — cylindrical's limits split across two axes and ball's across
  three in a shape this session had no live Fusion to verify, so the catalog
  states no opinion on either rather than guessing at one that a plan could
  ship believing works.
- **Read back, never trusted** — the outcome-guard discipline every action in
  this catalog carries, restated because a property WRITE is the one shape
  none of the earlier actions had to worry about: every other template calls
  a Fusion method and checks what the method did, and a method that silently
  no-ops is rare. A property assignment that silently does not take is not
  rare in this API's own history — `user_parameters`' fix for exactly this
  shape is what closed 74 of 217 logged Fusion failures — so the action reads
  `minimumValue`/`maximumValue` back after writing them and raises if either
  disagrees with what was asked, inside a tolerance of 0.01 degrees or
  0.1 micron.
- **The joint is found by NAME, iterating `root.joints`**, the same pattern
  `_find` already uses for occurrences in `joint` itself, and a name that
  matches nothing is reported alongside the names that DO exist — the
  `no body named X` shape this file already spent a whole section making
  truthful, met again one level up.

Both assembly self-test groups now bound a joint after making it: the
existing hinge group adds `[joint_limit]` in degrees (0 to 100) on
`CapHinge`, and a new group, "a slider joint, bounded to a travel range,"
exercises the millimetre branch end to end on a rail-and-block pair nothing
else in the self-test builds. Both have now been run.

`ASSEMBLY_FIT` now states the rule in the planner's own words — *"a joint
with nowhere it stops is not finished"* — right after the motion-type table
it follows from, and names which three motion types `joint_limit` does not
reach so a plan does not ask for what nothing here can set.


## A step is judged by the action it RUNS, and ten checks read every action it MENTIONS

PR #177 fixed `_filing_order_findings` for one step in one run —
`20260911_152344`'s `"[joint] Create a revolute joint ... along the hinge axis
(as generated by the [hinge] action)"`, which it had read as a `[hinge]` on
filed parts. **The same misread was live in ten other places**, because
`fusion_actions.actions_named` returns every bracketed word in a step and
nothing said which one the step actually performs.

`fusion_actions.step_action(step)` is that rule, once: the FIRST marker, or
`None`. **FIRST rather than leading-anchored is measured, not assumed.** Across
all 891 plan steps in the 110 logged plans on this machine, 669 carry a marker,
exactly **3 name more than one** — all three that same `[joint]` step — and the
first marker is the leading one on **every** step, 0 disagreements. A leading
anchor would buy nothing and would go silent on a plan that words its steps
differently.

**Two of the misreads BLOCK, and both refuse a plan for COMPLYING.** That is
the sharpest shape this defect has, and it is not hypothetical prose:

- `_ring_on_square_findings` prints *"a lid that locates on a rectangular box
  is an [extrude_rectangle] lip"* as its remedy — and then blocked a lip step
  saying *"([groove] cannot follow a rectangular edge)"*.
- `_pocket_reach_findings` prints *"a pocket in the underside ... is
  [face_pocket]"* — and then blocked a `[face_pocket]` step saying *"(not
  [cut_pocket], which only reaches the top face)"*.

Both were reproduced before the fix. **`_assembly_only` misread run B's own
step** (`False`, where the step moves no material) and was masked only by the
trailing-hinge skip on the line below it having the identical bug — two bugs
cancelling, which is why PR #177's own regression case could not see it.

**Replayed over all 110 logged plans: 347 findings before, 347 after.** Stated
plainly because it is the honest result. The record cannot show this, for a
reason worth keeping: PR #177 already took the one check that fired on the one
multi-marker step, so what is left is a class with a single historical member.
**What makes it worth having is prospective, and it is measurable.** 9 of the
35 catalog actions now route the planner to a DIFFERENT action in their own
`planner_note` — `[cut_pocket]` to `[face_pocket]`, `[groove]` to
`[extrude_rectangle]`, `[joint]` and `[rod]` to `[hinge]` — and *"use X, not
Y"* is exactly the sentence that produces a step naming two actions. The
routing was added in PR #176 and #177; the exposure grows with it.

`_action_findings` is scoped **on evidence rather than by symmetry**: all 4
invented actions in the record are their step's own first marker and none
appears only in a later position, so scoping gives up nothing the record can
show, and it stops a plan being BLOCKED for naming an action to say it is not
using one.

Three sites are deliberately left reading every mention, and each is the quiet
direction: `focus_from_plan` (a wider focus keeps more of the builder sheet),
`_marker_coverage_findings` (a step with any marker is marked), and
`_pivot_findings`' SILENCER — a plan mentioning a pivot-builder anywhere is
given the benefit of the doubt, while its TRIGGER reads what the step performs.

**11 mutations, all caught. 5 were MISSED first, and the reason is the lesson:**
a case only decides the scoping when the action it CITES would send the step
down a DIFFERENT branch from the one it runs. The first `_joint_order_findings`
case cited `[make_component]`, which that check reads as filing — so the
mutation set `filed = True`, returned nothing, and the test passed either way.
Cite an action the check treats differently, or the case proves nothing.


## Nothing in the catalog removed anything, and a hand-written teardown HUNG a run

Every other capability gap this file records costs a slower path: the builder
hand-writes what the catalog cannot express, and the run goes on. This one took
a run down. `20260916_205543` step 42 is the whole of it, and its own `thought`
says what it was doing — *"Starting from scratch: clear existing geometry to
ensure a clean build per the approved plan."*

```python
occs = root.occurrences
while occs.count > 0:
    occs.item(0).deleteMe()
bodies = root.bRepBodies
while bodies.count > 0:
    bodies.item(0).deleteMe()
# ...and the same again for sketches and for user parameters
```

**`deleteMe()` RETURNS A BOOLEAN, and the loop discards it.** When Fusion
declines, the count never moves, `item(0)` hands back the same object for ever,
and nothing raises. Fusion sat at **170% CPU** until the 90 s bridge timeout
ended the run, and the document still held **3 bodies and 51 features** — so
the loop made no progress whatever for the whole hang. The step is on record
only because PR #174 made `_execute` log the script that never came back; it
reads `status: bridge_error`.

Measured over the whole record: **224 of 923 hand-written scripts (24%) delete
something**, bodies in 199 of them, sketches in 145, parameters in 149. Six
unbounded delete loops across **two** runs — the four above, and
`20260912_013504`'s `while fillets.count > 0` twice — so the shape is not a
one-off.

### `delete_bodies`, and why the answer is not a bigger cap

The obvious fix is a bound on that loop. The right fix is that **there is no
loop over a mutating collection at all**: the action walks a FIXED list of
names the caller stated, looks each one up fresh by NAME, and reports a refusal
instead of retrying it. `MAX_DELETE_BODIES` (64) is the second line, not the
first — the list is finite by construction, and what the cap catches is a
caller that has lost track of what it is removing.

Seven guards, and each answers something the hand-written version got wrong:

- **Every name is resolved BEFORE anything is deleted**, so a step naming one
  body that is not there removes none of the others — the preflight bargain
  `run_actions` already makes for a batch. A missing name is refused with what
  the root DOES hold, and a body that has been filed is named with the
  component it went into and pointed at `[unfile_component]`, the one-way door
  this file already makes `explain_fusion_error` tell the truth about.
- **The Boolean is checked**, which is the defect itself. A `False` is reported
  on the spot, in its own words, saying that resending cannot succeed.
- **...and then the COLLECTION is checked, because the Boolean is only a
  claim.** A Fusion that answers True and leaves the body there would otherwise
  read as a clean teardown — the silent-wrong-success shape this catalog keeps
  paying for, from `shell_body`'s thirteen cheerful failures onward.
- **The root count must drop by exactly the number named**, so a delete that
  took another body with it is caught even when every named body did go.
- **A duplicated name is refused**, because it is a step that does not know
  what it is removing and it would make the count check wrong.
- **Bodies only, and that is a scope decision rather than an oversight.**
  Bodies are 199 of the 224 deleting scripts; a teardown that empties the root
  is expressible by naming them all, and the other two collections do not need
  it — `user_parameters` ASSIGNS rather than adds, so a stale table is
  overwritten, and a leftover sketch is debris `_sketch_debris_findings`
  already reports. Deleting parameters is what destroyed the table in
  `20260912_013504` and caused the 10x bug; making that easier is not a gap
  worth closing.
- **`teardown` is its own tag**, not `cut`. A cut removes material FROM a body
  and has to leave something behind, which is the whole subject of the
  `cutting` topic; this removes the body itself and a plan that deletes one
  needs none of that section.

### And the preflight refuses the loop itself, which is the only place it CAN be caught

Every other objection in `check_script` saves a Fusion round trip. This one is
different in kind: **once the loop is running there is no error to report and
nothing to retry, only the timeout** — so the loop has to be refused before it
is sent. `_unbounded_delete_loop` rejects the exact script that hung the run.

The claim is CERTAIN rather than heuristic, which is what lets it speak: the
loop's only exit is the collection emptying, the only thing that empties it is
a call Fusion may decline, and the refusal is a return value the loop throws
away. Whether Fusion happens to decline on this document is not the point.

**ONE OBJECTION FOR ONE MISTAKE MADE FOUR TIMES**, and that was not the first
version. Four copies of the paragraph come to **2,114 characters against an
`ERROR_PREVIEW_CHARS` of 600** — which `_condense_error` truncates from the
FRONT, because a Fusion traceback carries its meaning at the end. The builder
would have been handed the tail of the last bullet and none of the diagnosis,
which is exactly what growing the catalog once did to the unknown-action
message. It is 555 characters now, names every offending line, and the test
asserts the PROPERTY rather than the wording.

Three shapes it leaves alone, each a real one: a loop that walks an index DOWN
(that is the fifth loop in the same logged script, and it terminates whatever
Fusion answers), a loop that READS the Boolean, and the `for` over a snapshot
it advises. **The stated limit is `PREFLIGHT_OVERRIDE_AFTER` (2)**: raise the
same objection twice and the third identical script goes to Fusion regardless.
Nothing has approached that on this path, so it was not exempted — the same
call `_unit_declared_raw_value` made, and the same reason.


## A counterbore over a hole is not cutting air; a polygon can be placed — 20261008_144235

A Raspberry Pi 5 case, planned well and built correctly for ten steps, ended as
a shelled base and four loose bosses: no lid, no port slot, no fillets. Two
catalog defects, and a third thing that hid them.

**`face_pocket` refused a correct counterbore.** The builder drilled a 2.8 mm
hole in each 5 mm boss and then cut a 3.5 mm round pocket on top of it. The
guard `removed < 0.6 * expected` compares what the cut removed with the FULL
cylinder it describes, 38.5 mm3. The hole had already taken the middle: what was
left to remove is the ring, pi(1.75^2 - 1.4^2) x 4 = 13.9 mm3, and the pocket
removed exactly 13.9 (36%). It was refused as "cutting air", the rest of the
batch (lid, port slot, fillets) never ran, and the builder resent the same
batch four times against the repeat guard (37 + 22 + 58 + 27 s of model calls)
until the stall stop ended the build.

The guard exists for a pocket that hangs off the FACE, and "how much it removed"
cannot tell that from "a hole was already there": both leave air in the tool.
Where the pocket STANDS can. So the volume shortfall now counts only when the
pocket's outline is not inside the picked face's outer boundary:

- **Kernel** (`ops._footprint_on_face`): the face is taken with its inner loops
  filled (`Part.Face(face.OuterWire)`) and the outline must lie inside it
  (`common().Area >= 0.99 x outline`). Exact for any face. Cannot tell -> the
  strict test, so an unreadable geometry never switches a guard off.
- **Fusion** (the template): the outline must lie inside the face's bounding
  box, +/- 0.05 mm. A bounding box is a superset of the face, so on a face that
  is not a plain rectangle this can miss a pocket off a concave corner but can
  never refuse a good one. Any exception -> the strict test.

When the shortfall is explained this way the action says so in its output
("the pocket lies wholly on the top face; the rest ... was already empty"),
because a number that used to be an error and is now silent deserves a line.

**`extrude_polygon` could not be placed.** It built at the origin from z=0 and
had no position slots, while `extrude_ellipse` and `extrude_rectangle` did. A
plan that says "octagonal boss at (38, 23.5), z=2.5" got `has no slot
base_z_mm, center_x_mm, center_y_mm` twice (steps 11 and 24), and the builder
fell back to `extrude_rectangle`: square 5 mm blocks, under their own body
names, never joined to the base. That is why the final part had FIVE bodies.
It now has `center_x_mm`, `center_y_mm` and `base_z_mm`, all optional with the
old placement as the default, and both backends check the body stands where it
was asked to.

**Not verified:** neither Fusion change has run in Fusion. The bounding-box test
and the placement read only `boundingBox` and the offset-plane pattern
`extrude_ellipse` already uses, and the Fusion tests execute the templates
against stand-ins. The kernel changes ran against the real kernel
(`test_kernel`), and each was shown to fail when broken on purpose.


## A box with a lid was a fifteen-step composition, and came out wrong a different way each time

21 of the 49 ledgered runs were boxes with lids: hinged boxes, Raspberry Pi
cases, SD card holders. The design gate's reviewer found the same handful of
faults in them, never the same one twice — the lid extruded from z=0 inside
the box it closes, a lid with no lip or a lip with no clearance, screw holes
over open cavity with nothing to bite (20261008_181909 put its M3 holes at
x=41.75 over a cavity reaching 44.75), no bosses at all, lid and base holes
that did not line up. That is the finding `hinge` was written for: arithmetic
spread over ten to twenty steps, so it now lives once, in `[enclosure]`.

It is a MACRO, the shape `gear_train` has on Fusion: one step that expands
into catalog actions — the base box and its shell, the lid standing on the
rim, then by `closure` nothing (`plain`, for a `[hinge]` afterwards), a
locating ring cut from a block and joined under the lid (`lip`), or four
corner bosses, their pilots and the lid's clearance holes (`screws`). Every
piece keeps the outcome guard it was proved with. `enclosure_layout` derives
every number once and refuses a box that cannot hold its own cavity, lip or
bosses. The bosses sit on the corner's diagonal, half a boss into the walls,
so they bite both walls whatever the corner radius; placed by the flat walls
alone, a well-rounded corner buries them in its own wall.

THE KERNEL RUNS IT AS ITS PIECES. A macro the kernel has no operation for now
renders there as one `ops.<piece>(...)` call per piece of the same
expansion, in one transaction, and `Action.uses` names those pieces so the
kernel offers the macro exactly when it has every one. The alternative was a
second copy of the arithmetic in `kernel/`, which is how `gear_train` exists
there; for a composition of existing actions that copy buys nothing but
drift. A macro carrying the Fusion-only `__check__` or `__if__` still has to
be ported as an operation of its own.

`test_actions` holds the arithmetic (the Pi case's numbers, the refusals, the
pieces each closure expands into) and `test_kernel` builds all three closures
in the real kernel: base and lid share no volume, the lip clears the wall by
its 0.2, each pilot is open and ringed by solid boss directly under a lid
hole, and a plain enclosure takes a `[hinge]` as it stands. A lid built from
z=0, a lip with no clearance and bosses placed by the flat walls were each put
back on purpose and each failed.

THE PLANNER IS POINTED AT IT in three places: its modelling order says a box
with a lid is ONE `[enclosure]` step, first; the knowledge's lip-and-groove
and screw-boss entries name the closure that builds each; and the action's
own note says what to do after it (cutouts, edge breaks, any `[hinge]`, then
filing) and that the lid is not listed under `closed_by`. And D4's "no step
hollows the part" screen now counts a step whose ACTION is tagged `hollow`,
not only the words `_HOLLOW` reads: an `[enclosure]` step written as "closure
screws" shells its base without saying so, and was quiet only when a later
`[face_pocket]` happened to say "pocket".

**Not verified:** the Fusion rendering has not run in Fusion. Its pieces are
the existing templates with new arguments, and `test_actions` renders the
expansion and passes it through `check_script`. Nor has a live run planned
with it, so whether the planner reaches for it is untested.


## A box with one slot took 52 timeline features — 20261008_181909

The Pi 5 case ended with one body and a timeline of 52 features: 38 of them
dead, 14 orphan sketches. Five things made it, and each is now fixed where it
happened rather than in the prompt alone:

- **Every block that did not stand on z=0 was three features**: an offset
  construction plane, a sketch, an extrude. `EXTRUDE_FN`'s `_lift` starts the
  extrude at `base_z_mm` from a sketch on XY instead — probed live on
  2026-10-09 (a sketch on XY extruded from 20 mm lands z 20..25; a cut started
  that way removes exactly its volume; a negative offset works). Used by
  `extrude_rectangle` and `extrude_polygon`.
- **Every cut was a tool body and a [combine]** — plane, sketch, extrude and a
  combine, and when the combine failed ("the cut removed nothing") the tool
  stayed in the design. `extrude_rectangle` and `extrude_polygon` take
  `operation` (`new` / `join` / `cut`, default `new`) as `rod` already did:
  with join or cut, `body_name` is the existing body, and `_into` (Fusion) /
  `ops._block_into` (kernel) check what `rod` checks — body count unchanged, a
  cut removed something, a join added something and did not merely touch —
  and name where the body is when it did not. Executed live in Fusion and on
  the kernel to the same volumes (11,712 and 12,360 mm3). Their scope is now
  `root`, like `rod`'s. The guidance that taught the tool-and-combine pattern
  (cut_pocket's note and refusals, delete_bodies' note, CONSTRUCTION_STRATEGY,
  the through-pocket finding) now names the operation.
- **A half-built batch was cleaned up with delete_bodies and rebuilt on top**,
  and **an early mistake was fixed the same way**. See **It stops at the first
  action that did not do what it said, and rolls the batch back whole** above,
  and `rewind` in `geometryAgent`'s protocol.
- **Holes over the cavity were retried eight times.** `face_pocket`'s "removed
  nothing" now says what is under the point and either where the opening fits
  or that no position on that face can take it. Verified live: Fusion's
  `measureMinimumDistance` measures a flat face as its unbounded plane (0 mm
  from a point over the cavity), so the nearest point is found on the face's
  edges; and a point on the far wall reads as `On`, not `Inside`.
- **Every action rendered four views** (~7 s); only a batch's last does now.

**Not verified:** no live design run has used any of this yet, so whether the
planner writes `operation` cut where it used to write a tool and a combine is
untested.


## The batch cap was cutting off plans the builder had already decided

`MAX_ACTIONS_PER_TURN` was set to 5 with no run behind it. Across the logged
`run_actions` batches (93 distinct ones by 2026-10-10), **12 asked for more than
5** — 8, 11, 12, 22, 27 and 28 actions — and were cut off at the fifth, with
the rest named as NOT RUN for the next call; **14 more sat exactly at 5**,
which is where a builder that has been cut off once learns to stop. The builder
was already trying to send whole plans, and the cap charged it a model call
(11–60 s on the record) for every five actions it had already decided on,
against about a second of bridge time per action.

It is 15 now, which covers every plan step of most logged plans in one call,
and the builder is TOLD the number (`@MAX_ACTIONS_PER_TURN@` in its protocol,
filled in by `pipeline._builder_instructions`) and told to send every step it
can fill in on its first call. The risk argument above is unchanged and is what
makes the raise safe: every template verifies its own outcome, and a failed
batch is all or nothing (`_undo_batch`), so a long batch that fails at action
12 leaves the design exactly where it stood and is resent with that one fixed.
The phase budget is still spent per script, so a longer batch buys calls, not a
bigger cap. The planner's "batched up to N to a call" stays pinned to the
constant by `test_contracts`.
## Spelling slips are still the builder's commonest failure

Classifying every builder failure since the builder went actions-only
(2026-09-20 onwards): slot-name refusals ("`X` has no slot Y") are the largest
single class (14), ahead of identical resends (7). Each one is a model call
spent being told a spelling. `SLOT_ALIASES` already rewrote the record's
oldest slips; a 2026-10-10 run added three more, all with exactly one meaning:
`combine` given `body_name` / `tool_body_name` (it alone spells its bodies
target_body and tool_body, and a builder improvising it outside the plan's
marked actions sees only its index line), `extrude_rectangle` given `base_mm`,
and `slot_cut` given `corner_r_mm: 0`. The first two are aliases now — applied
only where the action lacks the old name and has the new one, so every action
that has `body_name` keeps it. The third is `NOOP_SLOTS`: a slot the action
does not have, given the value that slot means "nothing" on the actions that
do, is dropped; a non-zero radius is still refused, because it asked for
something. `test_actions` pins all of it, and that every alias lands on a slot
some action really has.

## A face named by its axis was refused for its spelling

The plan, the design intent and the spec name a face by the axis it looks
along. `closed_by` is keyed `-Y`, and the requirements stage writes an
opening's `"face": "-Y"`. `face_pocket`'s `face` slot is `top`/`bottom`/
`front`/`back`/`left`/`right`, and `render` refused `-Y` outright. In
20261011_041913, a rebuild batching every step of the plan lost its first
turn to it.

`normalise_args` now maps an axis to its face word for any enum slot whose
choices are the six faces (`FACE_BY_AXIS`): `-Y` is `front`, `+X` is `right`,
and `Y-` and `-Z face` are read too. The mapping is not a convention chosen
here. It is the one the action itself turns a word back into, and
`tests/test_actions.py` reads the face vectors out of both the Fusion template
and `kernel/athena_kernel/ops.py` and checks every pair against them.
Swapping front and back fails seven checks. A bare `y`, which has no sign,
is still refused.

## A coordinate parameter of zero was not a number

`_resolve_slot_names` reads a slot written as a parameter's name off the plan's
table, through `design_checks._eval_coord`, and the builder is told to write
names (so a parametric edit can replay the step). `_eval_coord` looked every
name up through `_number`, which passes only a POSITIVE size. A coordinate is
routinely zero or negative on a box built round the origin, so
20261011_080957's builder sent `center_y_mm: "usb_c_y"` with `usb_c_y = 0`,
was refused ("must be a number"), and spent a turn on it. Every point a check
read that named such a parameter was dropped without a word. A name now reads
as its value whatever its sign; anything that is not a finite number is
still unreadable. Replayed over the logged plans, the gate's findings do not
change.

## A window beside a window was refused for opening nothing

The kernel's `face_pocket` judges a through-cut by the part's hole count
(genus): a window must add exactly one passage. A window cut across or beside
an opening already there JOINS it, so the count does not move, and the cut was
refused: "opened no passage (3 -> 3): depth_mm 2.0 stops inside the material".
That is true of no depth, so the builder could not get past it.
20261011_024959, 20261011_070636 and 20261011_080957 each spent the rest of a
Pi 5 build re-sending a USB-A opening beside its Ethernet opening at depths of
2, 2.2, 3, 4 and 5 mm; the last ran out of its 60 steps there.

`_merged_window` accepts such a cut when part of its footprint was ALREADY
open through the wall, and afterwards every point of the footprint, sampled
on a 5 x 5 grid, is open at the cut's depth and just beyond it. A cut short
of the wall, or into a boss standing behind it, still leaves material there
and is still refused. `test_kernel` drives both against the real kernel, and
refusing every merge fails it. The gate's `_overlapping_opening_findings`
still asks the planner for one merged opening. This change only means a
plan that reaches the builder anyway can still be built.

The Fusion template does not count holes this way, so this is kernel-only.

## The seams of a round already there are not edges to fillet — 2026-10-12

Finishing passes on an `[enclosure]` box failed far more often than anywhere
else: about a third of logged attempts, and a whole Pi 5 build's tail went on
them. A matrix on the kernel showed why. The base and lid of a 101 x 69 x 26
screwed box, plain and with port openings, were filleted at every `where` and
at R 0.5, 0.8, 1 and 2, 80 passes in all, and **38 failed**. Every
`outer_vertical` pass failed at every radius, and so did every `vertical` pass
on the lid. Those "edges" are the seams where the box's rounded corners
(`corner_r_mm`) meet its flat sides. Two faces that already meet smoothly have
nothing to round, and FreeCAD refuses a fillet across a tangent seam.

`helpers._real_edges` now leaves out an edge whose two faces meet within
`SMOOTH_SEAM_DEG` of tangent. "Outermost" (`outer_vertical`) is measured over
every vertical edge, seams included, so already-round outer corners never
hand the fillet the next ring in (a boss against a wall), which the first
draft of this change did. When everything a selection names is such a seam,
`_finish` prints "already round … This step is done" and changes nothing.
That is the step's intent standing built, said plainly, not a silent pass.

The matrix now fails **14 of 80**. What remains is radius against thickness
on a 1.8 mm lid (R1 and over on `all`, R2 on its top or bottom loop), each a
refusal with its reason. That is not monotone, since the base takes R2 on its
top loop but not R1, so no blanket clamp is honest. `test_kernel` covers the
already-round base and lid, and a sharp box still being filleted; with the
filter removed, two of those checks fail.

**A refusal now names the size that fits.** The 14 refusals said "use a
smaller radius", so the builder guessed, often wrongly, and two refusals in a
row set the step aside (`_finishing_to_skip`) with every edge left sharp.
`_largest_that_takes` tries up to five smaller sizes (`_SMALLER`, fractions
of the refused one, floored to 0.1 mm), largest first, and the error says the
first one that breaks every picked edge: "0.9 mm DOES take all 12 of them:
resend this step with radius 0.9". Because fit is not monotone, nothing is
inferred: each suggestion has actually been built on the same solid before
it is named. Across the 12 refusals of the matrix that do not depend on
order, all 12 name a size, and each named size succeeds when resent on a
freshly built enclosure, at under a second per search. The order
refusal (vertical corners after a loop) is left as it was, because there a
smaller size is not the fix. `test_kernel` refuses R2 on a 1.8 mm lid's top
and resends the named size. Both checks fail without the search.

## A patterned tool takes its pattern with it — 2026-10-12

A live AA-cell holder (six cells, two rows of three) planned one hole-tool
cylinder, `[pattern_rectangular]` 3 x 2, then `[combine]` cut. The builder cut
the ORIGINAL tool from the block, then deleted the five copies the pattern had
made as leftovers. The part came out with one hole of six, and every step
reported success. The inspector caught it ("a single hole … not six"), and the
rebuild then stalled on naming. A tool is patterned to be used everywhere it
was copied to, so the kernel's `combine` now fuses into the tool any of its
pattern's copies that still exist (`_PATTERN_COPIES`, recorded by `_copies`)
and removes them with it, saying so. A builder that goes on to combine a
copy itself is told that copy went with its original and the step is done,
rather than being refused for a missing body. `test_kernel` cuts a 3 x 2
pattern of a tool with the original: six through holes. Without the change,
one.

The rerun then failed twice more on the same pattern. First, the plan named the
copies "PocketTool_1 .. PocketTool_6" and the builder joined the original with
`PocketTool_1`, a name a pattern never makes (the original keeps its name; the
copies are numbered from 2). That was refused as "combine needs two EXISTING
bodies", which says nothing about why. `combine` now answers a missing
`<name>_N` of a patterned body with the names the pattern really made, and
says to combine with the original directly. The `pattern_rectangular` planner
note now says never to name the copies and to write "the patterned body and
every copy" instead. It is worded for both backends, because on Fusion the
copies stay separate bodies and the combine template takes one tool.
Second, with the right names, the builder joined `PocketTool` with
`PocketTool_2` to "make one tool" before the cut. Copies spaced apart cannot
fuse, and the join was refused with "move the tool INTO the target", which is
the wrong advice for a pattern. The batch rolled back twice. A join of two
bodies of one pattern (`_one_pattern`) that comes out in pieces is now a
no-op. It says the copies already go with the original, and that the target
should be combined with it. Copies that do touch still fuse as before.
`test_kernel` drives both: `Tool_1`, then a join of `Tool` with `Tool_2` and
another of `Tool_3` with `Tool_4`, then the cut, which still makes six holes.
All three new checks fail on the code before this change.

The same run then chained a `result_name` through the copies (`BaseBlock` ->
`AfterCut1` -> `AfterCut2` -> ...). The first cut took every copy. The second
was answered "already done", but that answer returned before the rename, so
the third cut found no `AfterCut2`. Five scripts failed and the step was set
aside. The no-op now still renames the target. `test_kernel` chains three cuts
this way and ends with one body, `AfterCut3`, with six holes. Without the
rename it fails.

## The box action tells the planner a board's case is always it — 2026-10-12

In all three Pi 4 case runs (20261012_114328, _120658 and the run after it),
the planner's first plan built its own box: extrude, shell, a lid plate, and
its own posts and port openings. The board layout (`plan_repair.
_board_case_layout`) only runs on an `[enclosure]` step, and since #295 the
gate sends such a plan back. That costs a gate round and a replan, a few
minutes on this provider, every time. `enclosure`'s planner note now says it
is the action for a board's case (a Raspberry Pi, an Arduino) ALWAYS, and
that the plan adds no posts or ports of its own. It was paid for inside the
gate's 32,000-character budget by cutting the corner-offset sentence to its
first alternative, so the reviewer view is 31,985 characters. `test_actions`
pins the line.

## A notch through an open rim is a window — 2026-10-13

`face_pocket` with `through='yes'` must open a passage, and it judges that by
the part's hole count. A finger notch cut through the rim of an open-top
pocket is a U-cut: it is open at the top, so the hole count cannot move. Every
such notch was refused as "opened no passage ... stops inside the material".
That was four in a row on the SD-card holder rerun (20261012_155437_2),
whose planner had been told (#274, #275) to notch every pocket through its
own wall. The holder came out with no way to lift a card, 0 of 4 by the probe.

`_broke_through` now accepts a through-cut when some point of its footprint
that was solid wall before the cut is open afterwards, from the face through
the cut's whole depth and just beyond. A cut short of the wall, or into a
boss, still finds material at that depth and is still refused. That plan's
geometry, rebuilt in the real kernel with this change and #312's frame
repair, gives 4 of 4 pockets that hold a card with 0.4 mm clearance, keep a
2 mm floor and have a notch. `test_kernel` covers a rim notch accepted and a
shallow one still refused. Without the change, the first fails.

## A counterbore on a hole the box already drilled — 2026-10-13

**The kernel's `counterbore` could not succeed on an `[enclosure]` lid.**
Closure `screws` drills a Ø3.4 clearance hole through the lid above each
corner boss. A counterbore centred on one of those holes adds no NEW passage,
and the guard said the part must gain one, so it refused every correctly
placed counterbore as having "clipped an edge". In 20261012_231545 (a Pi 5
case, then "counterbore the lid screw holes") the builder was never told
where the holes were, (±41.56, ±27.06). It tried (43.5, 29), (42.5, 28),
(42, 27) and (42, 27.5), got the same refusal four times, and the step was
given up. The gate's own D9 note had told the planner to "centre it on
exactly those positions", which is the one placement the kernel refused.

Three changes, each behind its own tests:

- **`ops.counterbore` reads the holes already there before it cuts**
  (`_through_holes_near`: a closed circle on a vertical axis whose bore holds
  no material top to bottom; the closed test leaves out a rounded corner's
  quarter arc). Over one, it must leave the hole count as it was and remove
  the ring the hole left. Beside one, close enough to run into it, it is
  refused with that hole's centre in the message, because that is the number
  the caller is missing.
- **`[enclosure]` sinks its own heads**: `screw_head` `plain` (the default,
  unchanged) or `counterbore`, which cuts each lid hole as a counterbore at
  the bosses it already computes (`ENCLOSURE_HEADS`: M3 Ø6 × 3, M4 Ø8 × 4).
  A lid thinner than the head plus `ENCLOSURE_HEAD_FLOOR_MM` (1 mm) is
  refused with the thickness to use (`enclosure_head_problem`).
- **The plan hears about it first.** D9's redrill note now sends a lid
  counterbore to the slot instead of to the enclosure's centres, and
  `_enclosure_head_findings` blocks a lid too thin for the sunk head. The
  box is still read with plain heads for every other check, so a too-thin
  lid is one finding rather than every box check going quiet.

The gate's reviewer view grew 160 characters for the slot and the notes, to
32,145, and its budget was raised to 32,200 for it, by the same rule as the
earlier raises: the gate has to know the box sinks its own heads, or it keeps
prescribing a separate `[counterbore]`.

## A repeated shell blamed the profile, and a borrowed slot was named but not placed — 20261012_204700

A curved-vase run spent most of a half hour on three things that looked like
kernel limits on curved bodies and were not. The shell refusals ("could not
hollow at a 4.0 mm wall: BRepOffsetAPI_MakeOffsetShape not done") came on a
body that was **already hollow** (163.6 cm³ against 706 solid): the builder
had put plan step 3 back into a batch, and `shell_body` of a shell has
nothing to remove. The refusal told it to build the cavity as a separate
solid, which is right for a body that cannot be shelled and wrong for one
that has been, so it was followed three times. The fillet refusal at 2 mm on
a 4 mm wall was a real limit, and its message already named the fix (1.6).

`ops.shell_body` now asks, **only after all three methods have failed**,
whether the cap is a rim round an open cavity (`helpers.open_cavity_at_cap`:
a point just inside a hole of the cap lies in empty space, not wall). If it
is, the refusal says the body is already hollow, not to repeat the step, and
to rewind to before the shell to change the wall. Asking only on the failure
path is deliberate: a shell that works cannot be turned into a refusal, and
`test_kernel` pins both halves, with a solid body's cap as the control.

The other failure was a slot carried over from another action: `flute_band`
was sent `radial_ribs`' heights and thickness, was told which slots it has,
fixed two of the three and sent `thickness_mm` again.
`fusion_actions._slot_hints` adds, for each unknown slot, the action(s) it
belongs to, or the nearest real slot, or says to drop it. `test_actions` pins
the three cases. Neither change adds a capability: ribs on a curved body are
still not expressible (`radial_ribs` takes two diameters, a straight cone),
which is its own problem.


> **2026-10-23:** the default `NVIDIA_MODEL` changed from `nvidia/nemotron-3-super-120b-a12b` to `nvidia/nemotron-3.5-super-vl-120b-a12b`; the old id began returning 404 `Not found for account` on the project's key. Figures above describe runs on the old id.

## The core operations (MAX-26, second slice, written 2026-10-27)

Thirteen kernel-only actions in `kernel/athena_kernel/core.py` (and
`pattern_along` in `ops.py`, which needs the pattern bookkeeping there). None
knows what is being made. They take the same three words for WHERE: a `plane`
(`xy`, `xz`, `yz`), an `offset_mm` along its normal, or `on_face`, a selector
that picks ONE planar face (of `face_body`, default the body being changed).
Profile coordinates are `(u, v)` in that frame: `xy` is x,y (normal +z), `yz`
is y,z (normal +x), `xz` is x,z (normal -y, seen from the front); on a face `u`
is the world x axis projected onto it (world y when the face is square to x),
`v` is normal x u, and the origin is the point of the face's plane nearest the
world origin, so a position on a face reads as its world coordinate.

| action | what it is | its guards |
|---|---|---|
| `extrude_profile` | a circle, rect, slot, ellipse, outline (arcs by bulge, rounded corners) or closed spline on any plane or face, pushed along the normal: new, join or cut; `through` for a cut all the way; `direction` normal, reverse or symmetric (a cut on a face defaults INTO the body) | a new body weighs area x distance; a join is more volume and one piece; a cut removes something and leaves one piece; the profile encloses area |
| `revolve_section` | the same profile turned about a line in its plane (`axis_mm` = `u1,v1,u2,v2`), up to 360 degrees | the profile does not cross the axis; volume = area x the path of its centroid (Pappus) |
| `loft_sections` | circles or rectangles at distances along the normal, each with its own size and centre; smooth or `ruled` | the volume lies between the thinnest and widest section carried the whole way; the length along the normal is the sections' span |
| `drill` | simple, counterbore, countersink or tapped holes in a planar face, blind or through, several at once | every centre on the face and clear of its edge; no two holes touching; a blind hole has material in all its path; a through hole adds one hole through the body per centre (genus); a tapped hole is drilled at the tap size and logged with its thread, the helix is not modelled |
| `mirror` | a body reflected in a plane or face: copy, join to itself, or flip | same volume, centre where the reflection puts it; a copy does not overlap the original; a join touches (one piece) and adds something |
| `transform` | rotate about x, y or z through a point, then move; or do that to a copy | same volume; centre where the arithmetic puts it; a copy does not overlap |
| `split` | a body cut by a plane or a face's plane; keep above, below or both | both sides weigh something and add up to the body; each kept side is one piece |
| `pattern_along` | copies at equal spacing along a line, arc or spline, optionally turned to follow it | the body count moves by count - 1; neighbouring copies do not overlap |
| `offset_body` | the whole body grown or shrunk evenly | the volume moves the way the sign says; every side of the box moves by the distance; a shrink leaves something |
| `thicken` | a constant-thickness layer on picked faces: joined, or a new body | the layer weighs area x thickness (1% on flat faces, wider on curved) |
| `draft` | flat side faces tilted about their line on a neutral plane so the part releases along a pull direction | only removes material (neutral plane at or below the faces); the wedge removed is tan(angle) x area x distance to the neutral plane; the face count does not change; a face leaning the angle exists afterwards |
| `text_on_face` | engrave or raise a label on any planar face | the letters move their area x depth; one piece; the count of holes through the body is unchanged |

`sweep_path` (the path builder under `sweep`) moved from `ops.py` to `core.py`
so `pattern_along` could use it. `merge()` in `core.py` is the one place the
new / join / cut outcome is checked.

**What is NOT built, and why.** `boolean` is `combine`, which already takes
two bodies by name (no slot takes a `bodies(...)` selector yet). `draft` does
not draft a round wall (make it a cone with `revolve_section`), has no neutral
plane above the faces (it would add material), and does not move a face
pushed/pulled by an amount (`offset` of ONE face). `mirror` and `pattern` act
on whole bodies, not on the features inside one, because direct modelling
keeps no feature tree. `pattern_circular` is still about an axis through the
origin. `drill` has no threads (tap size only), no hole in a curved face, and
no centre given in the face's own corner coordinates.

**One kernel fact worth keeping.** `Face.makeOffsetShape(d, tol, False, False,
0, 0, True)` (the last argument is `fill`) returns the solid between a face
and its offset; without `fill` it returns a sheet that weighs 0, which
`thicken` caught as a 0 mm3 layer.

## Selectors and the general sweep (MAX-26, written 2026-10-27)

First slice of FRONTIER.md 6.7. Nothing here knows what a part is.

**Selectors** (`kernel/athena_kernel/pick.py`). A face or an edge is named by
what it is, in one line the kernel reads with `ast` and never evaluates:
`faces(normal="+z")`, `edges(of=faces(at="max z"), kind="line", count=4)`,
`faces(kind="cylinder", concave=True, dia=6)`,
`edges(between=(faces(...), faces(...)))`. Filters are ANDed in the order
written; `-`, `|`, `&` combine selections of one kind. The number left after
each filter is kept, so a refusal says which filter emptied the pick; an empty
pick, or one that is not the `count=` asked for, is always a refusal. A body
is picked by `bodies(name=, volume=, within=, ...)`, usable from a script as
`pick.bodies(...)`. Four operations take one, through kernel-only slots
(`Slot.kernel_only`; Fusion refuses and never lists them): `fillet_edges` and
`chamfer_edges` `edges=`, `shell_body` `open_faces=` (with `open_face`
`kernel_optional`: required on Fusion, omitted on the kernel when the selector
says it), `face_pocket` `on_face=` (one flat face square to an axis). A
selector replaces `where`; edges that already meet tangentially are left alone
("already round"); a selector pass cannot be replayed by `_corners_first`, so
that falls back to a refusal instead of re-picking it as a word.

**`made_by`.** Direct modelling keeps no feature tree, so `model.track_faces`
records, per face, the step that made or last reshaped it (the position in the
operation log of the entry the running operation writes). A face that an
operation does not touch keeps its step; the top of a plate with a pocket
belongs to the pocket. The record lives in the body's own frame (it survives a
part being moved, a revert and a rolled-back script) and is dropped above
`MAX_TRACKED_FACES` faces or when it no longer describes the shape, in which
case `made_by` refuses and says to select by geometry. Step numbers assume an
operation changes the shape and then logs once.

**`sweep`** (`ops.sweep`, kernel-only action). A circle, rectangle or outline
profile at the path's first point, square to it, carried along a spline,
polyline or three-point arc as a new body, a join or a cut. Width runs to the
right of travel, height along the path's up (world Z, or X for a path that
starts along Z). Measured on FreeCAD 1.1.4, `makePipeShell` returns a wrong
solid without raising on two settings: a polyline with the default corner mode
weighs half, a spline with Frenet framing 2.5% less. The operation uses the
settings that came out exact and checks the volume against profile area x path
length anyway (widened by the profile's offset from the path times the path's
turning). Also refused: a section that does not fit the bend, corners with no
room, a join that shares no volume with the body (it touches along a surface,
or misses), a cut that removes nothing.

## Scripts are fenced, not jailed — 2026-11-25

**What was seen.** All 11 `script` runs recorded for the first non-Claude model (run `20261122_222013`, Gemini) built no geometry. They called `os.getcwd`, `os.listdir`, `os.path.exists` / `getsize`, `open()` and `.read`, `dir` and `globals`, and read an STL with `struct.unpack`, looking for a file on the disk; every one ended `outcome: ok`, so the run read as productive.

**Why it worked.** `server.handle_execute_script` ran the script with `exec(code, script_globals())`. A globals dict with no `__builtins__` gets all of Python's, so `open`, `eval`, `__import__('subprocess')` and `().__class__.__bases__[0].__subclasses__()` all ran, in the normal namespace and in `bare` mode (condition K) alike (measured on the real kernel, 2026-11-25, before the change). A second route needed no builtins: the kernel's own modules are in the namespace and carry what they import, so `model.os.getcwd()` worked, and `Part.read`, `App.openDocument` and `shape.exportStep(path)` are file operations in FreeCAD's own API.

**What a script may reach now** (`kernel/athena_kernel/sandbox.py`): `math`, `cmath`, `itertools`, `functools`, `collections`, `json` (every test probe prints `json.dumps(model.fingerprint())`, and a model prints a dict the same way; it is wrapped, so `json.codecs` is refused), FreeCAD's `App` and `Part`, and the kernel's own names. Three layers:

1. *Before it runs*, the syntax tree is read. An `import` outside that list (and `import *`, and a relative import), `open`, `eval`, `exec`, `compile`, `input`, `globals`, `locals`, `vars`, any `__dunder__` name or attribute (`__class__`, `__subclasses__`, `__globals__`, `__builtins__`; `__init__` and `__name__` are allowed), a private `_name` attribute on anything but `self`/`cls`, frame attributes (`gi_frame`, `f_globals`, `tb_frame`), file and process methods on any object (`.read`, `.write`, `.saveAs`, `.exportStep`, `.getcwd`, `.listdir`, `.system`) and a `"{0.__class__}"` format template are each named in a sentence with a line number. Nothing has run, and the refusal is raised inside the script's transaction, so the design is exactly as it was.
2. *The builtins a script has* are a short list (no `open`, `eval`, `exec`, `compile`, `globals`, `vars`, `input`); `__import__` lets in only the listed modules; `getattr`, `hasattr`, `setattr`, `delattr` refuse a computed `"__cl" + "ass__"` or `"re" + "ad"` that the syntax tree cannot see; `type` takes one argument.
3. *`App`, `Part` and each kernel module are wrapped* (`Namespace`): a module hanging off one (`model.os`, `model.json`, `measure.inspect`) and a file-touching name on one (`Part.read`, `Part.insert`, `App.openDocument`, `App.getUserAppDataDir`, `model.open_design`) are refused where they are read, and assigning to a kernel module is refused. The kernel's own `lookup` and `describe` keep reading the raw modules (`script_globals()`); only `exec` gets the wrapped ones.

A run-time refusal is also written to `sandbox.REFUSED`, which the server checks after the script: a script that catches the refusal and carries on still fails. The catalog (`ops.<id>(...)`), recipe replay of `script` entries, guarded scripts and `bare` scripts are unchanged on every input they had before except the ones above. A saved script that reaches for the disk now FAILS its replay, naming the recipe step; saved designs on this machine were not searched for such scripts, so that is not known to affect any.

**What this is not.** An in-process Python sandbox is not a security boundary against a determined attacker. The script runs in the kernel's own process and Python cannot be locked from inside itself: a `str.format` template built at run time can walk attributes, a C extension can have a method nobody listed, a function's behaviour can be reached through an object the kernel hands out, and `while True: pass` takes the kernel down. What it stops is an agent WANDERING: a model that reaches for `os` and `open` because that is how it looks for a file, which is what was seen. Scripts from a model nobody has vetted are still code running as the user.

A real boundary would be a separate process with nothing to reach: the kernel run under macOS's `sandbox-exec` profile (deny file reads outside the kernel's own folders and the design store, deny writes outside its settings, autosave and runtime folders, deny network and `process-exec`), or in a container or VM with only those folders mounted, plus a wall-clock limit on a script. That is not built. The bundled app has to keep the kernel able to read its own FreeCAD resources, write its autosave, and receive renders, so the profile has to be written and measured against a real release build, not guessed.

**A C++ import must not be refused.** `Part.makeCompound` imports FreeCAD's `PartEnums` through the calling frame's `__import__`, and a refused import there is a null the C++ does not check: the first version of the import hook crashed the kernel with a segfault (found by `test_kernel_core`). Python's `import` statement hands the hook a tuple or `None` as the fromlist and `PyImport_Import` a list, so a list is let through; the script's own statements were checked before it ran.

**The opt-out.** A kernel started with `AI_CAD_KERNEL_UNFENCED=1` in its environment runs scripts as before (`server.UNFENCED`). Seven test modules set it (`test_kernel`, `_designs`, `_gears`, `_pool`, `_select`, `_sweep`, and `test_export`, which reads its exported files back) because they probe the kernel through a script: they stub a private function, import a kernel module, or kill the process with `os._exit` to test crash recovery. The app never sets it and a script cannot, because the kernel is already running. `test_kernel_script_sandbox` removes it from its own environment.

**Tests.** `tests/test_kernel_script_sandbox.py`, on the real kernel: each escape above, in both modes, is refused with a sentence and leaves the design as it was; ordinary scripts (imports of `math` / `FreeCAD` / `Part`, classes, `try`, `ops.<id>` calls, guarded scripts, a bare script) still run; an old recipe with a `script` entry replays and one that now reaches for `os` fails naming its step.

**Computation, 2026-12-08 (FULL_ANSWERS.md §2 and §3).** The product targets frontier models, which reach for numpy and scipy to compute a design. `ALLOWED_IMPORTS` now also holds `numpy`, `scipy`, `re`, `dataclasses`, `enum`, `typing`, `statistics`, `fractions`, `decimal`, `heapq`, `bisect`, `operator`, `copy`, `string` and `random` (the kernel's Python on this Linux setup: numpy 2.5.5, scipy 1.18.1; on the Mac bundle numpy 1.26.4, scipy 1.16.3). A design stays a self-contained, repeatable program, so their doors are refused by the same three layers: numpy's `load`, `save`, `savez`, `savez_compressed`, `loadtxt`, `savetxt`, `genfromtxt`, `fromfile`, `fromregex`, `memmap`, `open_memmap`, `DataSource`, `npyio`, `ctypeslib`, `f2py`, `distutils`, an array's `.tofile` and `.dump`; `scipy.io`, `scipy.datasets`, `misc`, `save_npz` / `load_npz`, `imread`, `loadmat`; a module's `test` suite; and the names that turn a string into an object past the syntax check (`string.Formatter`, `operator.attrgetter` / `methodcaller`, `typing.get_type_hints`, `ForwardRef`, `get_annotations`). A dotted import is read part by part (`import scipy.io` is refused). The list is the known doors, not a proof there are no others: the fence is still not a security boundary. A random number drawn from `random` or `numpy.random` with no seed is SAID after the script (`sandbox.NOTES` / `said()`, the reply's `notes`), never refused, since the design would differ each build. The refusal sentence now puts what was refused LAST, after the allowed list, because a replay's error is condensed from its end (`llm._condense_error`, `ERROR_PREVIEW_CHARS`). And the preflight no longer refuses a `try` round an operation (`llm._swallowed_failures` is removed): every `ops.*` call and the program names that change the design are watched (`sandbox.CAUGHT`), and an operation that raised inside a script that then succeeded is listed in `notes` as "Caught inside the program and not done: `ops.fillet_edges` at line 4 (...)". Not covered: a script run with `AI_CAD_KERNEL_UNFENCED=1` (nothing is wrapped there), a `Part` method that raised and was caught (it is FreeCAD's, not an operation), and a generator made from a bit generator class directly (`numpy.random.Generator(PCG64())`), whose seed is not watched. Tests: the computations, the doors and the unseeded draws in `tests/test_kernel_script_sandbox.py`; the caught fillet in `tests/test_kernel_program.py`.
