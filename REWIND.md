# Rewind — change a built part by editing its recipe

**Status: implemented 2026-10-13**, in the commit order of section 5.
Section 7 says what is and is not verified. Driven end to end on the real
kernel with the model scripted. **Not yet run against a live model or in
Fusion.**

Goal: a change to a part that already exists costs one model call, or none.
"Make the lid holes 4 mm", "add a counterbore", "drop the chamfer" should not
need a planner, a reviewer and a builder (`amend`, CHANGES.md: about 4–5
calls), and certainly not a whole new design.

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
lead: rewind(instruction)
  → rewindAgent, shown the recipe numbered, one line per entry   1 call
        returns changes: number / add / remove
  → harness applies them to the recipe and the plan (no model)
  → rewind the document to the first changed entry
  → replay every entry from there, edits in place               0 calls
  → check_geometry; the change's own plan findings, as notes
  → any entry that fails: rewind again, replay the old tail, say why
```

## 2. What the agent writes

One tool, `rewind`, with a list of at most `MAX_REWIND_CHANGES` (6) changes.
Each is one of three kinds, and carries only that kind's fields:

```json
{"change": "number", "entry": 2, "slot": "dia_mm", "to": 4}
{"change": "number", "parameter": "lid_thickness", "to": 4}
{"change": "add", "after": 2, "action": "counterbore", "slots": {…}, "step": "…"}
{"change": "remove", "entry": 3}
```

Entries are named by the number they have in the list the agent is shown
(`1.` to `N.`). It never writes a plan edit, a step number, a timeline
position or a rewind point. `{"tool": "cannot", "reason": "…"}` is the agent
saying the change is not a number, an addition or a removal of catalog
actions.

## 3. What the harness does with it

- **One mechanism under three kinds.** Each change becomes a replacement of a
  range of entries (a number is one entry swapped for itself with one slot
  different, an add is an empty range filled, a remove is a range emptied).
  Entries no change names are untouched by construction.
- **The plan changes with the recipe**, through `plan_diff`, so the plan,
  the recipe's `plan_step` labels, `undo` and the lead's view stay in step.
  An add inserts a plan step (its `step` text) after the plan step that holds
  the entry it follows. A remove takes the plan step out when it was that
  step's only entry. A number change keeps its step; if the agent gives a new
  `step` text it replaces the old, otherwise a note says the number moved.
- **An add lands between plan steps.** Recipe order is plan order, so a new
  entry goes after the last entry of the plan step that holds the entry it
  names, and the result says where it went.
- **Validation before anything moves.** The action must exist in the catalog,
  every slot must be one it has, and the entry must render
  (`fusion_actions.render` is the catalog's own check). A change that does not
  validate is refused with the reason, and the part is untouched.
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

- Anything the catalog cannot express. The agent answers `cannot`, nothing is
  changed, and the summary says so; the lead's next choice is `amend`.
- A different form ("make it round"). That is `replan`.
- Judge the design. There is no reviewer. It checks what the outcome guards
  and `check_geometry` can measure, so a valid change that is a bad idea goes
  through. `amend`'s delta gate caught a real fault in 20261012_231545 (the
  counterbore as deep as the lid is thick); this path trades that for cost.
- More than `MAX_REWIND_CHANGES` changes. That is a replan.

## 5. Commit order

1. This note.
2. `rewind_edit.py`: parse, validate and apply changes to a recipe and a
   plan, with the numbered view the agent is shown. Pure functions, wired to
   nothing, with `test_rewind_edit`.
3. `build_rewind`: the rewind, the replay, the rollback and the catalog's own
   check before anything moves, with `test_rewind` on the real kernel and the
   model made unreachable.
4. `rewindAgent` and the lead's `rewind` tool: the agent's prompt and its one
   retry (`stage_rewind_changes`), `_run_rewind`, the `rewind` entry in
   `run_from` and `entry_refusal`, `AGENT_TOOL_SPECS`, the registry, the lead's
   prompt and design block, the UI stage name. `test_rewind_stage` (no kernel)
   and the whole-run half of `test_rewind` (kernel).
5. Docs: this note, the root `CLAUDE.md` and `agents/CLAUDE.md`.

## 6. Decisions

1. **`rewind` is the lead's default for a change to a built part**, and
   `amend` stays for what the catalog cannot express. `amend` is not removed:
   it is the tested path, and this one has not met a live model.
2. **No automatic fallback from `rewind` to `amend`.** A run is one metered
   unit with one ledger row; starting a second inside it would hide a second
   cost. `cannot` ends the run and says so.
3. **The agent is shown the whole catalog, with every action's slots.** To add
   an action the part was not built with, it needs that action's slots, and
   there is no way to know in advance which. The prompt is about 43,000
   characters (about 11,000 tokens), 36,000 of them the catalog, once per
   change. A focused view (the recipe's actions in full, the rest as an index)
   would cut that to about a fifth and could not add a feature the part had
   none of. Revisit when a live run says what a call costs.
4. **One retry.** A change the harness refuses (an entry that does not exist,
   an action not in the catalog, an add whose sizes the catalog will not
   render) goes back to the agent once with its reason; a second refusal ends
   the run with the part untouched. The worst case is two calls.
5. **Findings are reported, not blocking.** `check_geometry` and the plan's
   arithmetic run on the result; only findings the change brought are named,
   and the part is left as asked, as the fast path does.
6. **The name.** The builder already has a tool called `rewind` (`plan_step`),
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
  the test if reached (50):
  - a number, a parameter, an add at the end, an add before the finishing pass,
    a remove (middle and last), and several at once, each with no model call;
  - the recipe a rewind leaves can be rewound again;
  - a hole off the plate, a chamfer the thinner plate cannot take, and an add
    the catalog refuses: each leaves the volume, holes, feature log, plan and
    recipe as they were;
  - `run_from(sess, "rewind")`: exactly one model call for a counterbore, a
    wider hole and a parameter, a ledger row with `entry: rewind`, `undo` after
    each with none, and `cannot`, a double refusal and a failed replay each
    leaving the session untouched.
- `test_rewind_stage` (33, no kernel): what the agent is shown, the one retry
  and its prompt, `cannot`, the typed boundary, the entry refusals, the lead's
  tool and design block.
- `test_contracts`: the lead's claim that a change is built onto the part and
  put back on failure now holds for `_run_rewind` and `build_rewind` as well.

Not verified:

- **A live model.** Whether the real agent writes valid slots for an add
  without a builder's retry loop to correct it, whether it numbers entries
  correctly against a long recipe, and whether the lead picks `rewind` over
  `amend` and `replan`. This is the question the whole path rests on.
- **Fusion.** The rewind and replay are the ones the fast path and `amend`
  already use there; `rewind` itself has not been run in Fusion.
- **A recipe from a build that used hand-written scripts.** Refused only when
  an entry has no plan step, as for `amend`.
- **The Mac app.** A rewind is one run card; `Rewind` is in `tui._STAGE_NAMES`
  and the app has not been looked at with it.
- **What the missing review costs.** `amend`'s delta gate caught a real fault
  in 20261012_231545 (a counterbore as deep as the lid is thick). Here that is
  caught only if an outcome guard or `check_geometry` measures it.
- **A part built onto after a rewind and an amend in turn.** Each path keeps
  one level of `undo`, shared; the order they interleave in is untested.

The live check is the case that started this: the Pi 5 case, then
"counterbore the lid screws", on the kernel. Then the same change in Fusion.
