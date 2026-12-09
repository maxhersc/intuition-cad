# Changing a design — design note

> **2026-12-09:** `amend` went with the ten-agent pipeline on 2026-11-29 (`PIPELINE_REMOVAL.md`), and Fusion on 2026-11-11; over MCP a design is changed by editing its file and `build`, or by `rewind`.

**Status: implemented 2026-10-13**, in the commit order of section 5.
Section 7 records the decisions, and section 9 records where the build
differs from the proposal. Driven end to end on the real kernel with the
model scripted. **Not yet run against a live model or in Fusion**; see
section 8.

Goal: a change to a part that already exists costs about what the change is.
It should not cost a whole new design. Adding four counterbores to a finished
case should take minutes and touch only the lid. Removing an opening should
call no model at all.

## 1. What a change costs today

Today there are two ways to make a change:

| path | handles | cost |
|---|---|---|
| parametric fast path (`try_parametric_edit` → `_replay_edit`) | one named dimension: "20 mm taller", "wall 3 mm" | **no model call.** It rewinds to the first recipe step that reads the parameter and replays from there. |
| the lead's `revise_spec` / `replan` / `rebuild` (`run_from`) | everything else: add, remove or move a feature | **a full design.** The plan is rewritten, the gate reviews all of it, a fresh document is opened, and every step is built again by the model. |

Nothing sits between the two. "Add a counterbore to the lid holes" falls
through the fast path (`add` is a `TOPOLOGY_WORDS` word) and goes to
`replan`, which costs more than designing the part in the first place.

**The measured case is run `20261012_231545`.** The first design of the Pi 5
case (`20261012_212825`) took 27.6 min, 18 calls and 446k tokens, with no
build failures. The change, "counterbore the lid screw holes", cost the
following:

| phase | what happened | wall clock |
|---|---|---|
| plan | the planner rewrote the whole plan. The gate reviewed all of it and raised 5 objections, 4 of them about steps the change never touched (the GPIO opening's face, the closure settings, edge fillets, `closed_by`). That led to 4 replans. Replans 3 and 4 rewrote the case completely (new standoffs, coordinates moved, height 25.5 → 27). Both were thrown away, and the run kept replan 2's plan. | 14.7 min |
| build | a fresh document, then all 12 steps built by the model again: 19 scripts, 5 failures. The counterbore was set aside (see section 6). | 12.5 min |
| geometry review | 2 findings that are not real (R3 corners the box already has, and a lip that a screw closure never builds). They started a full rebuild. | — |
| rebuild | 40 more builder calls. The run was cancelled at 56.8 min. | 29 min |

The total was 44 calls and 1.21M tokens, and the part never got its
counterbores.

Three things in that run are structural. They are not bad luck:

- **Untouched work gets reviewed again.** The plan the gate approved and the
  part the user accepted are both re-litigated. A model asked to review a
  plan reviews the whole plan. Each such pass is a fresh draw, so it finds
  "new" faults in steps that already passed.
- **The planner regenerates instead of editing.** `_change_block` says "keep
  everything it does not touch", and replans 3 and 4 still moved every
  coordinate. A whole plan as output gives the model the chance to drift on
  every line.
- **Every build starts from an empty document** (LEAD_AGENT.md section 5), so
  a one-step change pays for every step before it. That was the right call
  when the only alternative was the builder tearing down old geometry by
  hand. Section 3 explains why that is no longer the only alternative.

## 2. What already exists to build on

- **The recipe** (`PipelineContext.recipe`, kept on the session). It records
  every action that succeeded, with its slots exactly as the builder wrote
  them, plus the timeline length and parameter table before it ran. The
  Pi 5 case's recipe is 9 entries, one per plan step.
- **`revert_design_to` + `_replay_from`.** They rewind the document to just
  before a recipe entry and run entries again, with every outcome guard
  re-running and no model call. Verified on the kernel and live in Fusion
  (runtime-and-ui.md, "The fast path replays the build").
- **The sync check** (`session.compare`). It confirms the open document is
  still the recipe's design before anything replays onto it.
- **`plan_step` on every action** the builder sends. It is already recorded
  per run in `rewind_points`, but not on the recipe entries themselves.

## 3. Proposal: `amend` — edit the plan, rewind, build only what changed

A third path, chosen by the lead for "add, remove, move or resize a feature
of the part as built". One pass:

```
lead: amend(instruction)
  → planner, in amendment mode: returns a PLAN DIFF, not a plan       1 call
  → harness applies the diff; plan_repair; check_plan (no model)
  → delta gate: reviewer judges only the change                       1 call
  → rewind the document to the first affected step
  → for each step from there, in order:
        unchanged → replay its recipe entries                         0 calls
        new/changed → builder, scoped to that one step                1+ calls
  → check_geometry + a review scoped to the change                    1 call
  → material re-applied; recipe and session updated
```

For the Pi 5 counterbore, that is about 4–5 calls instead of 44. Removing a
feature needs only the planner, and possibly not even that (section 3d).

### (a) The planner returns a diff

A new `designPlannerAgent` tool, `amend`, with a list of edits against the
current plan's numbered steps:

```json
{"tool": "amend", "edits": [
  {"op": "insert", "after": 9,  "step": "[counterbore] ... on Lid at each enclosure screw hole ..."},
  {"op": "replace", "step": 2,  "with": "[enclosure] ... lid_mm=4 ..."},
  {"op": "remove", "step": 9},
  {"op": "parameter", "name": "lid_thickness", "value_mm": 4}
 ], "why": "..."}
```

The harness applies these edits mechanically (`plan_diff.py`, pure functions,
no model). Steps the diff does not name come out byte-identical by
construction, so the drift seen in replans 3–4 cannot happen. The planner
still sees the whole plan, the recipe as built and the user's words. It just
cannot rewrite what it was not asked to change. A diff that names a step that
does not exist, removes the step a later step builds on, or edits more than
`MAX_AMEND_EDITS` steps is refused, and the lead is told to `replan`.

This is Fast Apply's lesson applied one level up: the existing plan is the
draft, so do not regenerate it.

### (b) The delta gate judges the change, not the part

`check_plan` runs on the whole merged plan, as before; it is arithmetic and
costs nothing. **Only a finding that is new counts as blocking:** one the
pre-change plan did not already carry. The user accepted the part with those
findings standing.

The reviewer gets the full plan for context, with the changed steps marked,
and one instruction: judge whether the CHANGE is correct and whether it
breaks anything it touches. Steps it does not touch are already built and
accepted, so it does not object to them. **One round**, then at most one
amendment of the diff. After that, the change builds with the notes, or the
lead reports why it could not.

### (c) Build in place by rewinding, not in a fresh document

LEAD_AGENT.md section 5 rejected building onto existing geometry for three
reasons. The rewind removes all three, for the same reason it made the fast
path safe:

| reason in section 5 | why it does not apply to a rewind |
|---|---|
| name collisions: a second `Lid` becomes `Lid (1)` | the revert deletes everything from the rewind point on, so nothing collides with an older copy of itself |
| the builder tearing down what it replaces | no teardown is written by anyone. The harness reverts the timeline (Fusion) or the transaction log (kernel). |
| measured checks reading two designs at once | the document only ever holds one design |

The order is: rewind to just before the first affected step. Then walk the
merged plan from there:

- **Unchanged step:** replay its recipe entries (found by `plan_step`, which
  commit 3 adds to each entry), with slots re-resolved against the current
  parameters.
- **New or changed step:** `run_builder` restricted to that one step, with
  the usual preflight, outcome guards and stall rules, and a step budget of
  its own (`MAX_AMEND_BUILDER_STEPS`).
- **An unchanged step that now fails** (a fillet that no longer fits next to
  the new hole) is treated as affected and goes to the builder with the
  error.

**Failure is all or nothing.** If a step cannot be built, the harness rewinds
again and replays the original tail. The part ends up exactly as it was, and
the user is told which step failed and why. A half-applied change is never
left in the document. This is `_replay_edit`'s undo, unchanged.

### (d) What each kind of change costs

| change | rewind to | model calls in the build |
|---|---|---|
| add a feature at the end | the end (no rewind) | the new step only |
| add a feature before finishing or filing | that step | the new step; the tail replays |
| remove a feature | that step | **none**: the tail replays without it |
| change a step's slots (move a hole, resize a cutout) | that step | that step only |
| change a parameter the fast path could not resolve | the first step that reads it | none |

### (e) What the lead sees

A new run tool, `amend`, alongside `replan`:

> Add, remove, move or resize a feature of the part as it stands, keeping
> everything else. Builds onto the existing part.

`replan` stays for "make it a different shape". The harness refuses `amend`
when there is nothing to amend onto, and gives the reason:

- no recipe;
- sync is not `match` or `edited`;
- the last run did not finish building.

The refusal goes back to the lead, which then picks `replan`. The rule lives
in `entry_refusal`, not in the prompt.

### (f) Review after the build

`check_geometry` runs on the result as always, and `analysisAgent` gets one
pass. **Built differently from the proposal (section 9):** the pass reports
what it finds in the run's summary and starts no fix round. That keeps a
review of a lid change from rebuilding the case.

### (g) Undo

The session keeps the previous recipe and plan (`DesignSession.previous`, as
`{"plan", "recipe"}`). "Undo that" from the lead is then a rewind plus a replay of
the old recipe: no model call. One level only.

## 4. What this does not change

- `start_design`, `revise_spec`, `replan` and `rebuild` behave exactly as
  they do now, including the fresh document.
- The parametric fast path still runs first.
- Nothing builds without passing `check_plan`, preflight and the outcome
  guards. The delta gate narrows what the reviewer is asked; it never skips
  the arithmetic.

## 5. Commit order

1. **Prerequisite, independent of the rest:** the counterbore fixes from the
   run analysis (section 6). Without them, the motivating case fails on
   either path.
2. `plan_diff.py`: parse, validate and apply a diff, build the old → new step
   map, and find the first affected step. Pure functions plus tests, wired to
   nothing yet.
3. Recipe entries record `plan_step`. `_replay_from` is generalised to replay
   a given list of entries. The behaviour-preserving half is proven by
   `test_revise` and `test_kernel_pipeline` alone, before anything new uses it.
4. The planner's `amend` tool and amendment prompt, the delta gate, and the
   new-findings-only rule, with `AGENT_TOOL_SPECS` and `test_contracts`
   updated.
5. `build_amendment`: rewind, the builder scoped to one step, tail replay,
   all-or-nothing rollback, and the scoped review. Driven end to end on the
   real kernel with a scripted model (the `test_kernel_pipeline` pattern):
   append, insert-before-finishing, remove, and a change whose tail then
   fails and rolls back.
6. The lead's `amend` tool, `entry_refusal`, the prompt, undo, and the ledger
   (`entry: amend`).
7. Docs: this note marked implemented; LEAD_AGENT.md section 5 and
   runtime-and-ui.md updated.

## 6. Prerequisite: the counterbore could never succeed

This is from the run analysis, and is listed here because section 5's first
commit depends on it.

- `[enclosure]` with `closure=screws` already drills the lid's Ø3.4 holes.
  The kernel's `counterbore` (`ops.py`) requires the cut to add a new
  through-hole. A correctly centred counterbore adds none, so it is refused
  as "clipped an edge" wherever it goes. The builder was never told where the
  holes are, (±41.56, ±27.06). It tried four positions, then the step was
  set aside.
- The fix is two parts:
  - an `[enclosure]` slot that recesses its own lid holes at the boss
    positions it already computes. It refuses a lid too thin to sink the head
    flush (an M3 head is 3 mm, so the lid needs 4 mm).
  - a kernel counterbore that accepts an existing shank hole, and judges the
    cut by the material that was actually there.

  D9's gate note then points to the slot, not "centre it on those
  positions".
- The two false geometry findings come from the same run and get separate
  fixes. The box's own `corner_r_mm` counts as its corner finish. A
  `design_intent` signature promising a lip on a screw-closed enclosure is a
  plan finding.

## 7. Decisions (2026-10-13)

1. **The planner returns edits, not a plan.** This was the user's call. The
   rest were left to me, and are decided as recommended:
2. **The delta gate gets one reviewer round.** In 20261012_231545 the
   reviewer did catch a real problem in the change itself: the counterbore
   depth equalled the lid thickness. Arithmetic alone would have missed it.
3. **`amend` builds onto the open part.** It rolls back on failure and keeps
   one level of undo. A fresh document with the whole recipe replayed into it
   would cost no model calls, but it adds wall clock to every change and buys
   nothing the rollback does not already give.
4. **`amend` is the lead's default for any change to a built part.**
   `replan` is kept for a different form. When there is nothing to amend
   onto, the harness refuses `amend`, and the lead falls back to `replan`.
5. **Undo is one level.** A history waits until there is a reason for one.

## 8. What is verified, and what is not

Verified without a live model or Fusion. Each new guard was mutation-checked:
removing it turns its test red.

- `test_plan_diff`: applying edits, comparing two plans, the step map,
  citations following a renumbering, the steps a board layout builds itself
  following their steps, and every refusal.
- `test_amend`, with the model scripted:
  - the planner's prompt and its answer, as edits or as a whole plan;
  - only the change's own findings blocking;
  - one review, one revision;
  - where a build starts when a parameter changes;
  - every refusal of `amend` and `undo`;
  - the lead calling `amend` with the user's words.
- `test_actions`: the scoped builder. An action labelled with a step outside
  the change is refused before it runs; the build ends by itself once the
  change's steps are built; an ordinary build is unchanged.
- `test_kernel_pipeline`, on the real kernel with the model scripted:
  - a counterbore added at the end: one model call, no rewind;
  - a hole added before the chamfer: one call, the chamfer replayed;
  - a removal: no model call;
  - a kept chamfer that the change broke: rebuilt, with the error;
  - a change that cannot be built: the part, plan and recipe put back exactly;
  - the whole `run_from(sess, "amend")`: four model calls for a counterbore
    and a ledger row with `entry: amend`;
  - a change that is only a parameter: no builder call;
  - `undo` after each, restoring the part exactly.

Not verified:

- **A live model.** Whether the real planner writes valid edits, whether
  the lead picks `amend` over `replan`, and whether a reviewer told to judge
  only the change stays inside it.
- **Fusion.** The rewind and replay are the ones the parametric fast path
  already uses there (verified live on 2026-10-09). An amendment's build has
  not been run in Fusion.
- **A recipe from a build that used hand-written scripts.** It is refused
  only when an action has no plan step. A plan step built partly by a
  `run_script` that the recipe never saw would replay without it. The
  geometry builder has no `run_script`, so this cannot happen on the
  shipped agents, but it is not guarded.
- **The Mac app.** An amendment is one run card, like any `run_from` entry.
  The `Amend` and `Undo` stage names are in `tui._STAGE_NAMES`, and the app
  has not been looked at with them.

The live check is the case that started this: the Pi 5 case, then
"counterbore the lid screws", on the kernel. Then the same change in Fusion.

## 9. Where the build differs from the proposal

1. **The review after the build reports; it does not fix.** Section 3f
   proposed one fix round. A fix would have to rewind into the change and
   replay the tail a second time. Its only input would be the inspector's
   opinion of a part the user is about to look at anyway, and in
   20261012_231545 both of the inspector's objections were false. The
   findings go into the summary, and the user decides whether they are the
   next change.
2. **A planner that writes a whole plan is accepted and compared**
   (`plan_diff.compare`), rather than refused. The guarantee is the same:
   a reworded step is a changed step, and one that rewrote more than
   `MAX_AMEND_EDITS` steps is refused as the replan it is.
3. **`plan_repair` runs on the amended plan**, as on every plan. When it
   changes anything, the result is compared again, so the steps a build
   keeps are the ones that really are unchanged.
4. **A kept step that the last build set aside stays set aside**, and the
   build says so, rather than being handed to the builder to fail again.
5. **The steps the harness lays out do not count toward `MAX_AMEND_EDITS`**
   (`plan_diff.compare`), though they are changed steps and are built again.
   A live Pi 5 amendment to screws had one edit and was refused as "7 steps
   changed" (20261014_004308): the screw bosses grew the box 92 x 62 ->
   100 x 69, and the six port openings on its outer walls, which
   `plan_repair._board_case_layout` lays out from the drawing, moved with it.
   They are a function of the box, not the planner's edit, and the cap is there
   to stop a planner rewriting a plan. Driven on the real kernel with the
   recorded Pi 5 build (`tests/test_amend_board_case.py`): the enclosure is
   rebuilt, the kept posts replayed, the six openings built in the grown box, and
   the GPIO slot (kept, 2 mm deep) handed to the builder because the 4 mm lid it
   must now cut through breaks it.
6. **An edit to a step the harness lays out is refused with that reason.**
   `plan_repair` writes those steps back as they were, so an edit to one is no
   change, and the amendment used to go on to report "Changed the part: changed
   step 17" having built nothing. It now says "the harness lays out step 17 from
   the board's drawing and put it back as it was, so this change would do
   nothing".
