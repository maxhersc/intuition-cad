# Rewind — change a built part by editing its recipe

**Status: design, 2026-10-13.** Built in the commit order of section 5.
Section 7 says what is and is not verified, and is filled in as it is built.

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
3. `_run_rewind`: the rewind, the replay, the rollback and the checks, with the
   entry in `run_from` and `entry_refusal`. Driven with a fake document
   (`test_rewind`); on the real kernel too where one is installed.
4. `rewindAgent` and the lead's `rewind` tool: prompt, `AGENT_TOOL_SPECS`,
   registry, the design block, `test_contracts`, the UI stage name.
5. Docs: this note's status and section 7, the root `CLAUDE.md` and
   `agents/CLAUDE.md`.

## 6. Decisions

1. **`rewind` is the lead's default for a change to a built part**, and
   `amend` stays for what the catalog cannot express. `amend` is not removed:
   it is the tested path, and this one has not met a live model.
2. **No automatic fallback from `rewind` to `amend`.** A run is one metered
   unit with one ledger row; starting a second inside it would hide a second
   cost. `cannot` ends the run and says so.
3. **The name.** The builder already has a tool called `rewind` (`plan_step`),
   and the harness has `rewind_points`. They belong to `geometryAgent` and to
   the build loop; the lead's tool is a different entry in a different
   agent's table, so nothing collides, but a grep for `rewind` finds both.

## 7. What is verified, and what is not

*(Filled in as each commit lands.)*
