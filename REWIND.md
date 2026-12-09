# Rewind — change a built part by editing its recipe

> **2026-12-09:** The lead that wrote the changes went with the pipeline on 2026-11-29 (`PIPELINE_REMOVAL.md`); `rewind` is now an MCP tool over the same machinery (`recipe_runs.py`). Fusion was removed on 2026-11-11.

**Status: implemented 2026-10-13, run live on the kernel 2026-10-14**, in the
commit order of section 5. Section 7 says what is and is not verified, and
section 8 what the live runs found. Driven end to end on the real kernel with
the lead scripted, and on a real Pi 5 build with the real lead. **Not yet run
in Fusion.**

Goal: a change to a part that already exists costs what the lead's own turn
costs, and nothing more. "Make the lid holes 4 mm", "add a counterbore", "drop
the chamfer" should not need a planner, a reviewer and a builder (`amend`,
CHANGES.md: about 4–5 calls on top of the lead's), and certainly not a whole
new design.

## 1. The idea

A built part is a program. `PipelineContext.recipe` (kept on the session) is
that program: every catalog action that succeeded, its slots exactly as the
builder wrote them, the plan step it built, and where the timeline and the
parameter table stood before it. The harness can already rewind the document
to just before any entry and replay entries from there with no model, every
action's outcome guard running again (`revert_design_to`, `_replay_entries`).
So to change the part: change the recipe, rewind to the first entry that
changed, and replay the rest.

```
lead: recipe                                   a cheap look: HOW TO WRITE a
                                               rewind, the recipe numbered,
                                               the plan, the catalog
lead: rewind(instruction, changes)             the lead writes the changes
  → the entry applies them to the recipe and plan (rewind_edit) and renders
    every changed entry; a refusal goes back to the lead as a result, and it
    writes the change again
  → rewind the document to the first changed entry
  → replay every entry from there, edits in place               0 model calls
  → check_geometry; the change's own plan findings, as notes
  → any entry that fails: rewind again, replay the old tail, say why
```

## 2. What the lead writes

A `rewind` carries `instruction` (the change in words, for the ledger and the
log) and `changes`: at most `MAX_REWIND_CHANGES` (6), each ONE of three kinds,
carrying only that kind's fields:

```json
{"change": "number", "entry": 2, "slot": "dia_mm", "to": 4}
{"change": "number", "parameter": "lid_thickness", "to": 4}
{"change": "add", "after": 2, "action": "counterbore", "slots": {…}, "step": "…"}
{"change": "remove", "entry": 3}
```

Entries are named by the number they have in the list `recipe` showed (`1.` to
`N.`). The lead never writes a plan edit, a step number, a timeline position or
a rewind point.

## 3. What the harness does with it

- **One mechanism under three kinds.** Each change becomes a replacement of a
  range of entries (a number is one entry swapped for itself with one slot
  different, an add is an empty range filled, a remove is a range emptied).
  Entries no change names are untouched by construction.
- **The plan changes with the recipe**, through `plan_diff`, so the plan,
  the recipe's `plan_step` labels, `undo` and the lead's view stay in step.
  An add inserts a plan step (its `step` text) after the plan step that holds
  the entry it follows. A remove takes the plan step out when it was that
  step's only entry. A number change keeps its step; if the lead gives a new
  `step` text it replaces the old, otherwise a note says the number moved.
- **An add lands between plan steps.** Recipe order is plan order, so a new
  entry goes after the last entry of the plan step that holds the entry it
  names, and the result says where it went.
- **Validation before anything moves, at the entry.** `entry_refusal` applies
  the changes to the session's own recipe and plan (the action must exist in
  the catalog, every slot must be one it has, every entry must exist), and
  `run_from` renders every changed entry through the catalog's own check
  against the document as it stands. A change that does not validate raises
  `EntryRefused`, which `lead_turn` already hands back to the lead as a tool
  result: nothing ran, no run opened, no ledger row, and the lead writes it
  again within its three calls.
- **A change that did not build goes back to the lead.** The rolled-back
  failure names the entry in the lead's own numbering ("entry 17
  ([face_pocket], plan step 17) would not build", or "the `hole` you added"),
  not the replay's, which an add shifts. If the part is exactly as it was
  (`REWIND_ROLLED_BACK`) the lead gets it as a result and writes another change
  inside its calls; if putting it back failed too, the turn ends.
- **The calls a rewind turn has.** An ordinary turn has `MAX_LEAD_STEPS` (3).
  A turn that looks at a recipe or writes a rewind has `REWIND_RETRY_STEPS` (4)
  more, because a change is written against numbers and a catalog and the harness
  refuses what does not build; the look and the first write already use two.
- **An unlabelled action is placed, conservatively.** A builder that sends a
  batch of one action labels some and forgets one, and a recipe with ONE action
  it cannot place is refused by `amend` and `rewind`. `infer_plan_steps` gives
  such an entry the plan step of an adjacent entry of the same action, marks it
  `plan_step_inferred`, and `lead_turn` applies it to the session at the start
  of each turn and says so. Anything it cannot place stays refused.
- **An add's plan line is optional.** The harness writes one from the action
  and its slots in the plan's own `[action] ...` form, and says it did.
- **`amend` needs the look first.** An `amend` chosen without having looked at
  `recipe` this turn is refused with the look: it costs several model calls and
  `rewind` none, so the lead is made to see what the catalog can do before it
  chooses the slow path. Not when there is no recipe to look at.
- **All or nothing.** If an entry fails to replay, the document is rewound
  again and the old tail replayed, the plan and recipe are put back, and the
  user is told which entry failed. Same as `build_amendment`'s `put_back`.
- **Checked afterwards.** `check_geometry` runs on the result; a blocking
  finding the change brought is reported, and the part is left as asked, as
  the parametric fast path does. The plan's own arithmetic (`check_plan`) runs
  on the changed plan and its new findings are reported the same way.
- **Undo is the one `amend` has.** The session keeps the recipe and plan
  from before the change (`DesignSession.previous`); `undo` is a rewind and a
  replay of the old recipe, no model.

## 4. What it does not do

- Anything the catalog cannot express. `recipe` shows the lead the catalog, so
  it chooses `amend` instead, before writing anything.
- A different form ("make it round"). That is `replan`.
- Judge the design. There is no reviewer. It checks what the outcome guards
  and `check_geometry` can measure, so a valid change that is a bad idea goes
  through. `amend`'s delta gate caught a real fault in 20261012_231545 (the
  counterbore as deep as the lid is thick); this path trades that for cost.
- More than `MAX_REWIND_CHANGES` changes. That is a replan.

## 5. Commit order

1. This note.
2. `rewind_edit.py`: parse, validate and apply changes to a recipe and a
   plan, with the numbered view of the recipe. Pure functions, wired to
   nothing, with `test_rewind_edit`.
3. `build_rewind`: the rewind, the replay, the rollback and the catalog's own
   check before anything moves, with `test_rewind` on the real kernel and the
   model made unreachable.
4. The lead's `rewind` and `recipe` tools (a first version asked a separate
   `rewindAgent` to write the changes; section 6 says why it was removed):
   `_lead_recipe`, the changes checked at `entry_refusal` and `run_from`,
   `_run_rewind`, `AGENT_TOOL_SPECS`, the lead's prompt and design block, the
   UI stage name. `test_rewind_lead` (no kernel) and the whole-run half of
   `test_rewind` (kernel).
5. Docs: this note, the root `CLAUDE.md` and `agents/CLAUDE.md`.

## 6. Decisions

1. **`rewind` is the lead's default for a change to a built part**, and
   `amend` stays for what the catalog cannot express. `amend` is not removed:
   it is the tested path, and this one has not met a live model.
2. **There is no agent for it.** The first version had a `rewindAgent`: the
   lead picked `rewind` with a sentence, and a second model call, shown the
   recipe and the whole catalog, wrote the changes. That is two slow calls
   where the lead needed one, a 43,000-character prompt per change, and — worse
   — the lead chose between `rewind` and `amend` without being able to see the
   catalog that decides it. Now the lead looks (`recipe`, a cheap tool) and
   writes the changes itself. The lead's rule that it never builds still holds:
   what it writes is numbers, additions and removals of the catalog's own
   actions, and the harness checks and applies them.
3. **How to write a rewind is not in the lead's prompt.** The lead's
   standing instructions say what `rewind` and `recipe` are for, and nothing
   about how to write a change. The protocol (`REWIND_PROTOCOL`, about 2,000
   characters) is the first thing the `recipe` look returns, so it is in front
   of the lead when it writes a change and in no later prompt: a tool result
   lives for its turn and is not in the history. That took the lead's
   instructions from 11,036 to 9,039 characters, and every chat and design turn
   stops paying for it. A `rewind` written without having looked this turn is
   refused with the look as the reason, so a lead that skips it is shown how
   rather than guessed at; not on the last call (no turn left to use it, and
   the entry checks the change anyway), and not when there is no recipe to look
   at (the entry says why). The look carries a worked example made from the
   part's own first sized action, since a model copies what it can see.
4. **A refusal is a result, not a retry loop.** The harness already hands an
   `EntryRefused` back to the lead and lets it choose again inside
   `MAX_LEAD_STEPS`; a change that does not apply uses exactly that. No cap or
   second prompt of its own.
5. **`recipe` shows slots for the actions the part was built with, and for any
   the lead names.** The whole catalog's slots are about 36,000 characters.
   The look is about 20,000 on the live Pi 5 recipe (22 entries, eight kinds of
   action, `[enclosure]` alone having 15 slots), which put the lead's prompt at
   about 31,000 characters on the calls after it; the first estimate of "a few
   thousand" was wrong. Adding an action the part has none of costs one more
   `recipe` call naming it, inside the same turn.
6. **No automatic fallback from `rewind` to `amend`.** A run is one metered
   unit with one ledger row; starting a second inside it would hide a second
   cost. The lead sees the catalog and chooses.
7. **Findings are reported, not blocking.** `check_geometry` and the plan's
   arithmetic run on the result; only findings the change brought are named,
   and the part is left as asked, as the fast path does.
8. **The name.** The builder already has a tool called `rewind` (`plan_step`),
   and the harness has `rewind_points`. They belong to `geometryAgent` and to
   the build loop; the lead's tool is a different entry in a different
   agent's table, so nothing collides, but a grep for `rewind` finds both.

## 7. What is verified, and what is not

Verified without a live model or Fusion. Each new guard was mutation-checked:
breaking it turns its test red.

- `test_rewind_edit` (87): the three kinds of change, the plan following the
  recipe (numbering, citations, `plan_step` on every entry), entries no change
  names coming out exactly as they went in, where an add lands, every refusal,
  and the inputs left untouched.
- `test_rewind`, on the real kernel with every model entry point made to fail
  the test if reached (55):
  - a number, a parameter, an add at the end, an add before the finishing pass,
    a remove (middle and last), and several at once, each with no model call;
  - the recipe a rewind leaves can be rewound again;
  - a hole off the plate, a chamfer the thinner plate cannot take, and an add
    the catalog refuses: each leaves the volume, holes, feature log, plan and
    recipe as they were;
  - `run_from(sess, "rewind")`: no model call for a counterbore, a wider hole
    and a parameter, a ledger row with `entry: rewind`, `undo` after each with
    none, and two refusals before any run opens, each leaving the session and
    the ledger untouched;
  - `lead_turn` over a real part, the lead's replies scripted: look, a change
    naming an entry that does not exist, the reason back, the right change,
    and the counterbore is cut. The lead is the only model asked.
- `test_rewind_lead` (68, no kernel): what `recipe` shows and withholds, the
  entry's refusals, the catalog refusal before a run opens, the lead's loop
  with the reason in its next prompt, the typed boundary, the design block, and
  the protocol: absent from the standing prompt, present in the call after the
  look and absent from the next turn's, a blind `rewind` refused with the look,
  and the no-recipe exception; the retry room, a rolled-back failure going back
  to the lead and a half-built part not, the lead's own change echoed beside a
  refusal, a blind `amend` refused with the look, and an unlabelled action
  healed at the start of a turn.
- `test_contracts`: the lead's claim that a change is built onto the part and
  put back on failure now holds for `_run_rewind` and `build_rewind` as well.

Not verified:

- **A live model, beyond one real case.** Section 8: it took three rounds of
  fixes from live runs to get the Pi 5 counterbore to build, and the final
  version has built it once. The lead's choices vary run to run (one run chose
  `amend` without looking, before the look was enforced), so one success is not
  a rate.
- **The lead's context.** The look is about 20,000 characters on a 22-entry
  recipe, and the prompt after it about 31,000 (section 6, item 5). It has been
  run, not weighed against the free tier's latency over many turns.
- **Fusion.** The rewind and replay are the ones the fast path and `amend`
  already use there; `rewind` itself has been run only on the kernel.
- **A recipe from a build that used hand-written scripts.** Refused only when
  an entry has no plan step, as for `amend`.
- **The Mac app.** A rewind is one run card; `Rewind` is in `tui._STAGE_NAMES`
  and the app has not been looked at with it.
- **What the missing review costs.** `amend`'s delta gate caught a real fault
  in 20261012_231545 (a counterbore as deep as the lid is thick). Here that is
  caught only if an outcome guard or `check_geometry` measures it.
- **A part changed by a rewind and an amend in turn.** Each path keeps one
  level of `undo`, shared; the order they interleave in is untested.

The live check is the case that started this: the Pi 5 case, then
"counterbore the lid screws", on the kernel. Then the same change in Fusion.

## 8. What the live runs found (2026-10-14, kernel)

A live Pi 5 case was built (20261014_000458), which took 30 minutes, one pause
and an accepted review the inspector got wrong, and its recipe and plan (22
actions, 20 plan steps) were replayed into a fresh kernel document with no
model. Then "counterbore the lid screws" went to the real lead, five times.

1. **The part could not be changed at all.** The builder had sent one of three
   `fillet_edges` in a batch without a plan step, and both `amend` and
   `rewind` refuse a recipe with an action they cannot place. Fixed:
   `infer_plan_steps`, section 3.
2. **`amend` chose first, and failed.** With no look required, the lead went
   straight to `amend`. Its planner's edit (switch to screws) grew the box,
   because the screw bosses collide with the 85 x 56 board, and
   `plan_repair._board_case_layout` re-laid out the six port openings on the
   box's outer walls: 7 changed steps against the cap of 6, refused as a
   replan. The refusal was a miscount, not a defect in the idea: six of those
   steps are the harness's own derived ones. Fixed (CHANGES.md section 9, items
   5 and 6): derived steps no longer count toward the cap, and an edit to a step
   the harness lays out is refused with a reason instead of reported as a change.
   Driven on the kernel with the recorded build: the amendment builds
   (`tests/test_amend_board_case.py`). **Not fixed here, and a hazard for
   `rewind`:** a `rewind` that changes the closure or the box's size does not
   re-lay out the openings, because it skips the plan gate. The harness's
   derived steps go stale; only the geometry checks can notice.
3. **The right first change, refused, then abandoned.** The lead's first write
   was the one a person would make (the enclosure's `closure=screws` and
   `screw_head=counterbore`); the enclosure refused it ("the lid must be at
   least 4 mm thick; lid_mm is 2"), and the lead then dropped it for four hand
   counterbores with no plan line, which was refused for that. Fixed: the plan
   line is optional, the refusal echoes the lead's own change beside the
   reason, and the protocol says to keep what was right and fix only what the
   reason names.
4. **A change that built, then broke a kept action.** With the lid at 4 mm the
   GPIO opening's 2 mm depth no longer cut through, the replay failed at that
   entry, the part was put back (same volumes, same 28 features), and the
   turn ended. Fixed: the failure names the entry in the lead's numbering and
   goes back to the lead as a result, and the protocol says a kept action may
   need its own change.
5. **A value that was another action's slot.** The lead wrote
   `depth_mm: "lid_mm"` and was refused. Fixed: the look lists the plan's
   parameters, and the protocol says a value names a parameter and nothing else.
6. **Too few calls.** Each fix above needed a call, and three were not
   enough: now `REWIND_RETRY_STEPS`.

**The last run**, with all of the above in: the lead looked (`recipe`, naming
`counterbore`), wrote four `counterbore` adds on the lid at the four post
positions, and the harness replayed 24 entries in about 5 seconds with no model
call. The Lid went from 1 to 5 through-holes, 33 to 45 faces and 28 to 32
timeline features, and lost 0.105 cm³, which is four recesses of Ø4.5 x 1.5
plus a Ø2.5 hole through the 0.5 mm left. "Undo that" was the lead's `undo`
and returned the Lid to 11.6016 cm³, 1 hole, 28 features. Two lead calls made
the change; nothing else called a model.

**What it does not show.** The lid in this build is `closure=lip`, so there are
no lid screws to counterbore, and the lead put holes at the board posts; that
is the lead's reading of an ambiguous sentence and not checked against what the
user meant. The driver (a scratchpad script, not in the repo) restored the
saved session by replaying its recipe, then called `handle_input` with the
kernel backend and the real model.

## 9. Splitting an action that made several things (2026-10-16)

`{"change": "split", "entry": 2, "centre": 2, "set": {"dia_mm": 10}}` takes one
centre out of a `hole` that cuts several (`more_centers_mm`) and makes it a hole
of its own, with the slots in `set` changed. Why it exists: a bracket's two
holes are ONE action with ONE diameter, so a user who picks one and says "make
this hole 10 mm" gave the lead nothing to attach "this one" to (CANVAS.md, what
was measured). `number` on the hole changes both; `remove` and `add` to get one
needs the lead to copy every other slot by hand.

What the harness does, no model: the centre named is removed from the entry's
list (the next centre becomes the entry's own first one if the first left), a
new `hole` entry follows it with every other slot copied and `set` applied, both
keep the original plan step (the recipe already holds several entries per step),
and the new entry carries no recorded timeline. Several centres of one entry may
be split in one change list; splitting every centre leaves no hole behind and the
first split-out takes the entry's place. Refused with a reason: an action that is
not a `hole`, an entry with one centre, a centre it does not have, a `set` that
changes nothing or names a slot the hole lacks or `more_centers_mm` itself, a
second split of one centre, and a split of an entry that another change also
numbers or removes (its change goes in `set`). The plan line is not reworded
unless `step` is given; the result says so, as it does for a number.

`face_origin.py` is what tells the lead WHICH centre: see CANVAS.md.
