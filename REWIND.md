# Rewind — change a built part by editing its recipe

**Status: implemented 2026-10-13**, in the commit order of section 5.
Section 7 says what is and is not verified. Driven end to end on the real
kernel, with the lead's replies scripted. **Not yet run against a live model
or in Fusion.**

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
   the lead names.** The whole catalog's slots are about 36,000 characters;
   the index plus the recipe's own actions is a few thousand. Adding an action
   the part has none of costs one more `recipe` call naming it, inside the
   same turn.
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

- `test_rewind_edit` (70): the three kinds of change, the plan following the
  recipe (numbering, citations, `plan_step` on every entry), entries no change
  names coming out exactly as they went in, where an add lands, every refusal,
  and the inputs left untouched.
- `test_rewind`, on the real kernel with every model entry point made to fail
  the test if reached (53):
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
- `test_rewind_lead` (48, no kernel): what `recipe` shows and withholds, the
  entry's refusals, the catalog refusal before a run opens, the lead's loop
  with the reason in its next prompt, the typed boundary, the design block, and
  the protocol: absent from the standing prompt, present in the call after the
  look and absent from the next turn's, a blind `rewind` refused with the look,
  and the last-call and no-recipe exceptions.
- `test_contracts`: the lead's claim that a change is built onto the part and
  put back on failure now holds for `_run_rewind` and `build_rewind` as well.

Not verified:

- **A live model.** Whether the real lead writes valid slots for an add
  without a builder's retry loop to correct it, whether it numbers entries
  correctly against a long recipe, whether it looks before it writes, and
  whether it picks `rewind` over `amend` and `replan`. This is the question
  the whole path rests on.
- **The lead's context.** `recipe` puts a few thousand characters into the
  turn's prompt (more with a long recipe). Measured only by character count,
  not on a live turn.
- **Fusion.** The rewind and replay are the ones the fast path and `amend`
  already use there; `rewind` itself has not been run in Fusion.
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
