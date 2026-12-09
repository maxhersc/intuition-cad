"""The recipe's runs: replay, rewind, undo, edit decisions.

Moved out of `pipeline.py` (PIPELINE_REMOVAL.md, commit 1) under the same
names. A design's recipe is replayed into the CAD with no model
(`_replay_entries`, `replay_recipe`), changed as numbers (`build_rewind`,
`_run_rewind`), stepped back (`_run_undo`), and an edit is accepted, rejected
or reverted (`decide_edit`, `_restore_design`, `_record_edit`). `pipeline.py`
re-exports every name.

2026-12-09: "the lead" in the comments below is the removed pipeline's lead
agent; over MCP these are reached by `rewind` and `undo`.
"""

import contextlib
import os
import re
import json
from dataclasses import dataclass
from pathlib import Path


import acceptance
import design_checks
import edit_record
import edit_stream
import fusion_actions
import llm
import revise
import rewind_edit
import shadow
import session as design_session
# `_run_rewind` hands this module to `shadow.preview`, which reads
# `_replay_entries`, `_rewind_failure`, `REWIND_ROLLED_BACK`, `emit` and
# `get_fusion_state` off it by name.
from llm import (
    PipelineError,
    ensure_fusion_ready,
    format_state_for_prompt,
    get_fusion_state,
    raise_if_cancelled,
    revert_design_to,
    run_script_guarded,
    run_script_in_fusion,
)
import guarded_script
import program_recipe

from runtime import (
    _quick_state,
    PipelineContext,
    STAGES,
    _clip,
    _context_from_session,
    _direct_kernel_at,
    _metered_run,
    _save_between_runs,
    emit,
    get_session,
    sync_session,
)


def _stage_banner(label: str, agent_name: str):
    emit("stage", label=label, agent=agent_name)


def _plan_substance(plan: dict | None) -> str:
    """The part of a plan that can change the built part, as a comparable key.

    Everything the builder executes — `parameters` and `steps` — plus the one
    intent field the harness measures the result against, `envelope_mm`. The
    four PROSE fields of `design_intent` are deliberately excluded, because
    rewriting them is exactly what a planner does INSTEAD of redesigning, and
    seeing through that is the whole point of this key.

    Observed 2026-07-29 (`20260729_154924`, "a standard coffee mug with a
    handle"). The gate correctly rejected the plan twice, naming the same two
    findings both times — a taper stated as 4 deg beside Ø85 → Ø60 over H100,
    which is 7.1 deg, and an intent transcribed from the prompt's example. Round
    two answered by adding the clause "with the handle positioned to balance the
    mug". Round three answered by changing "4 deg" to "3.5 deg" — away from
    7.1, toward the example's 3. Across all three rounds every parameter and
    every step was byte-identical. That is 54 minutes and six agent calls, at
    14-16 minutes each, to change one number in a sentence.

    A further round cannot do what the previous one failed to do: the same
    arithmetic runs on the same numbers and returns the same findings. So stop
    buying rounds and hand the findings to the builder, exactly as the revision
    cap already does. Nothing here can block a build.

    `intent` is normalised the same way `design_checks.check_geometry` already
    does — `or {}` only replaces a FALSY design_intent, so a non-empty STRING
    (the actual observed shape: a planner returning prose instead of an
    object) passed straight through and `intent.get("envelope_mm")` raised
    `AttributeError` two lines later. That crashed the whole design gate, on
    this function's very first call, on exactly the shape
    `design_checks.check_plan` was hardened to turn into a blocking finding
    rather than a dead run — the fix on that side never reached this one.

    `signature` is here for `envelope_mm`'s reason and not as an exception to
    the prose rule: it is a field the HARNESS MEASURES, against the plan's own
    steps. The argument above — "a further round cannot do what the previous
    one failed to do, because the same arithmetic runs on the same numbers" —
    held for every check that existed when it was written, since all of them
    read `parameters`, `steps` or `envelope_mm`. `_signature_findings` reads
    the signature itself, so a plan that answers a missing-signature block by
    naming a detail its steps ALREADY build changes no parameter and no step,
    and excluding it would stop the gate on the round the planner got it
    right — reporting a fault in a correct fix, which this codebase treats as
    the failure that matters most. The churn it re-opens is bounded by
    MAX_DESIGN_REVISIONS, which is where it was before this key existed.

    `function` is here for `signature`'s reason too: `_function_findings` reads
    the declaration itself, so a plan that answers a leaking-pocket block by
    declaring its closed directions properly changes no parameter and no step,
    and excluding it would stop the gate on the round the planner got it right.

    `fidelity` is here for the same reason and it is the sharper case: it does
    not merely add a finding, it decides WHICH RULES the plan is judged by. A
    plan whose only change is original -> replica is judged against a different
    set of proportion bands, so a further round genuinely can do what the last
    one could not — and excluding it would stop the gate on exactly that round.
    """
    plan = plan or {}
    intent = plan.get("design_intent")
    intent = intent if isinstance(intent, dict) else {}
    return json.dumps({"parameters": plan.get("parameters"),
                       "steps": plan.get("steps"),
                       "envelope_mm": intent.get("envelope_mm"),
                       "signature": intent.get("signature"),
                       "function": intent.get("function"),
                       "fidelity": intent.get("fidelity")},
                      sort_keys=True, default=str)


def _trail(ctx: "PipelineContext", text: str) -> None:
    """Record one loop decision for `summary.txt`. Never raises."""
    try:
        at = ctx.spend.elapsed() if ctx.spend is not None else 0.0
        ctx.trail.append(f"[{int(at // 60):>3}:{int(at % 60):02d}] {text}")
    except Exception:       # noqa: BLE001 — a diary is never worth a failed run
        pass


def _param_names(state: dict | None) -> list[str]:
    """The user-parameter names in *state*, which a revert keeps."""
    return [str(p.get("name")) for p in (state or {}).get("parameters") or []
            if isinstance(p, dict) and p.get("name")]


def _recipe_args(action_id: str, args) -> dict:
    """An action's slots as the recipe keeps them: spelling repaired, NAMES
    KEPT. The recipe is replayed with parameters re-read, so a slot that said
    `overall_height` must still say it — resolving it here to 24.6 would make
    the replay rebuild the old size."""
    action = fusion_actions.get(action_id)
    args = dict(args) if isinstance(args, dict) else {}
    return fusion_actions.normalise_args(action, args) if action else args


def _resolve_slot_names(action, args: dict, ctx: PipelineContext) -> dict:
    """A number slot given a PARAMETER'S NAME, given its value instead.

    The plan states its steps in its parameters' names ("length
    external_length, height bottom_height"), and the builder copies them:
    20261002_145745 sent `"length_mm": "external_length"` three times, each a
    refusal costing a model call. The value is read off the design's own
    parameter table (falling back to the plan's), and simple arithmetic over
    names is evaluated — through `design_checks._eval_coord`, which parses
    and never evals. A name nobody declared is left for the slot check to
    refuse, exactly as before.
    """
    table: dict[str, float] = {}
    for source in ((ctx.plan or {}).get("parameters") or [],
                   (ctx.state or {}).get("parameters") or []):
        for param in source if isinstance(source, list) else []:
            if isinstance(param, dict) and param.get("name") is not None:
                value = param.get("value_mm")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    table[design_checks._dim_name(str(param["name"]))] = float(value)
    if not table:
        return args
    out = dict(args)
    for slot in action.slots:
        value = out.get(slot.name)
        if slot.kind not in ("mm", "coord", "deg", "num") or not isinstance(value, str):
            continue
        try:
            float(value)
            continue
        except ValueError:
            pass
        number = design_checks._eval_coord(value, table)
        if number is not None:
            out[slot.name] = round(number, 6)
    return out


#: The material names `ops.set_material` knows (moved from the materials
#: planner's prompt when the agents were removed, PIPELINE_REMOVAL.md).
KERNEL_MATERIALS = (
    "PLA", "PETG", "ABS", "ASA", "nylon", "TPU", "resin", "polycarbonate",
    "polypropylene", "acrylic", "aluminium", "steel", "stainless steel",
    "brass", "copper", "bronze", "titanium", "oak", "walnut", "plywood",
    "glass", "ceramic", "stoneware", "porcelain", "silicone", "rubber")


def _canonical_material(name: str) -> str:
    """The plan's material spelt as the kernel's list spells it, when it is one
    of the names the planner was offered. Anything else is passed through
    untouched: `ops.set_material` matches loosely and names the closest."""
    wanted = " ".join(str(name).split()).casefold()
    for known in KERNEL_MATERIALS:
        if known.casefold() == wanted:
            return known
    return str(name).strip()


def _material_script(name: str) -> str:
    """The one script that gives every body the material, for this run's CAD.

    A fixed script rather than an agent's, because the job has no judgement
    left in it once the planner has chosen: look a name up, assign it, read it
    back. In 20261007_232546 the agent doing this spent eleven turns and over
    five minutes, first on a library name it had guessed wrong and then on a
    material that did not exist, and never called `done`.
    """
    return f"ops.set_material(material={name!r})"


def _with_value(args: dict, name: str, value_mm: float) -> dict:
    """A [user_parameters] step's slots with *name* set to *value_mm*.

    A parameters step INSIDE the replayed range would otherwise set the old
    number straight back, and the edit would replay the build it replaced.
    One copy, in `rewind_edit`, which sets the same number the same way.
    """
    return rewind_edit.with_value(args, name, value_mm)


def _replay_from(recipe: list, start: int, plan: dict | None, name: str,
                 value_mm: float, render_last: bool):
    """Set *name* and re-run `recipe[start:]`. Returns (error, entries, state).

    *error* is "" when every step succeeded; otherwise it names the step that
    failed and why, and *entries* holds the ones that ran before it. Each step
    is rendered afresh with its slots re-read against the parameter table as
    it now stands, so a slot that said `overall_height` builds the new height.
    Every step but the last runs without a render (`llm.no_render`).
    """
    with llm.no_render():
        response = run_script_in_fusion(fusion_actions.render(
            fusion_actions.get("user_parameters"),
            {"names": [name], "values_mm": [value_mm]}))
    state = response.get("state") or {}
    if response.get("status") != "success":
        return (f"setting {name} failed: "
                + llm._condense_error(str(response.get("error") or "")), [], state)
    return _replay_entries(recipe[start:], _plan_with(plan, {name: value_mm}),
                           state, values={name: value_mm},
                           render_last=render_last, first_number=start + 1)


def _plan_with(plan: dict | None, values: dict[str, float]) -> dict:
    """*plan* with each parameter named in *values* set to it."""
    wanted = {design_checks._dim_name(n): v for n, v in values.items()}
    plan = dict(plan or {})
    plan["parameters"] = [
        {**p, "value_mm": wanted[design_checks._dim_name(str(p.get("name")))]}
        if isinstance(p, dict)
        and design_checks._dim_name(str(p.get("name"))) in wanted
        else p for p in (plan.get("parameters") or [])]
    return plan


def _replay_entries(entries: list, plan: dict | None, state: dict, *,
                    values: dict[str, float] | None = None,
                    render_last: bool = True, first_number: int = 1,
                    plan_steps: dict[int, int] | None = None):
    """Re-run recipe *entries* in order. Returns (error, replayed, state).

    The one replay both the parametric fast path and an amendment use. Each
    entry is rendered afresh, its slots re-read against *plan*'s parameters
    and the table in *state*, so a slot naming a parameter builds its current
    value. A `[user_parameters]` entry has every name in *values* substituted,
    or it would set the old number straight back. *plan_steps* renumbers each
    entry's `plan_step` (an amendment's old -> new map). The replayed entries
    carry where the timeline and the parameters stood before each, as a build
    records them. *first_number* is only what errors call the first entry.
    """
    replayed: list[dict] = []
    for index, entry in enumerate(entries):
        number = first_number + index
        guarded = entry.get("action") == guarded_script.ACTION
        program = program_recipe.is_program(entry)
        action = fusion_actions.get(str(entry.get("action") or ""))
        if action is None and not guarded and not program:
            return (f"recipe step {number} names an action this catalog no "
                    f"longer has: {entry.get('action')!r}", replayed, state)
        args = dict(entry.get("args") or {})
        expect = None
        if program:
            # A whole-design program (program_recipe.py): run again, with every
            # number in *values* that its `P` states written into the code, so
            # the parametric fast path and a hand edit change the design.
            code = str(args.get("code") or "")
            try:
                mine = {n: v for n, v in (values or {}).items()
                        if n in program_recipe.params(code)}
                if mine:
                    code = program_recipe.with_params(code, mine)
                script = program_recipe.script_for(code)
            except program_recipe.ProgramError as exc:
                return (f"program (recipe step {number}): {exc}", replayed, state)
            args["code"] = code
            entry = {**entry, "args": args}
            label = program_recipe.ACTION
        elif guarded:
            # A script step (MAX-45): the code and what it declared, run again
            # with the same postconditions, so a change earlier in the recipe
            # that breaks them fails the replay instead of building another part.
            label, script, expect = guarded_script.ACTION, str(args.get("code") or ""), \
                args.get("expect")
        else:
            label = action.id
            if action.id == "user_parameters":
                for name, value in (values or {}).items():
                    args = _with_value(args, name, value)
            lookup = PipelineContext(brief="")
            lookup.plan, lookup.state = plan, state
            try:
                script = fusion_actions.render(
                    action, _resolve_slot_names(action, args, lookup), replay=True)
            except fusion_actions.ActionError as exc:
                return (f"{action.id} (recipe step {number}): {exc}", replayed, state)
        before = llm.timeline_len(state)
        params = _param_names(state)
        last = index == len(entries) - 1 and render_last
        with (contextlib.nullcontext() if last else llm.no_render()):
            if program:
                try:
                    response = program_recipe.run(code, run_script_in_fusion)
                except program_recipe.ProgramError as exc:
                    return (f"program (recipe step {number}): {exc}", replayed, state)
            else:
                response = (run_script_guarded(script, expect) if guarded
                            else run_script_in_fusion(script))
        state = response.get("state") or state
        if response.get("status") != "success":
            return (f"{label} (recipe step {number}): "
                    + llm._condense_error(str(response.get("error") or "")),
                    replayed, state)
        done = {**entry, "timeline_before": before, "params_before": params}
        if plan_steps is not None and isinstance(entry.get("plan_step"), int):
            done["plan_step"] = plan_steps.get(entry["plan_step"], entry["plan_step"])
        replayed.append(done)
    return "", replayed, state


def replay_recipe(sess: "design_session.DesignSession", label: str = "Intuition CAD"):
    """Build *sess*'s recipe from nothing into a fresh document for its design.

    What opening a `.athena` file does (DESIGN_FILES.md): a new kernel
    document, every recipe entry run again through the replay the fast path
    and amend use, so each action's guard runs once more and the history
    rewind needs is recorded as it goes, then the material. Returns
    `(error, entries, state)`; *error* is "" when every entry replayed, and
    otherwise names the action that did not and why. No model is called.
    """
    llm.use_design(sess.id)
    state = llm.send_request_to_fusion("new_document", label=label).get("state") or {}
    material = _canonical_material((sess.materials_plan or {}).get("material") or "")
    error, entries, state = _replay_entries(
        list(sess.recipe or []), sess.plan, state, render_last=False)
    if not error and material:
        _apply_material(material)
    if not error:
        state = get_fusion_state().get("state") or state
    return error, entries, state


def _apply_material(material: str) -> bool:
    """Give the bodies *material* again, as a replay leaves new bodies bare."""
    response = run_script_in_fusion(_material_script(material))
    return response.get("status") == "success"


def _dry_render(entry: dict, plan: dict, state: dict) -> str:
    """Why *entry* would not render with the plan's parameters and the document's,
    or "". The catalog's own check, run before anything is rewound."""
    action = fusion_actions.get(str(entry.get("action") or ""))
    if action is None:
        return f"`{entry.get('action')}` is not in this catalog"
    lookup = PipelineContext(brief="")
    lookup.plan, lookup.state = plan, state
    try:
        fusion_actions.render(
            action, _resolve_slot_names(action, dict(entry.get("args") or {}), lookup),
            replay=True)
    except fusion_actions.ActionError as exc:
        return f"{action.id}: {exc}"
    return ""


#: What a rewind that could not be built says first and last. `lead_turn` reads
#: both to tell a change that did not build and left the part as it was (the
#: lead may write another) from one that left it part way (it may not).
REWIND_FAILED = "Could not make the change:"


REWIND_ROLLED_BACK = "The part is back as it was."


def _rewind_failure(rewound: "rewind_edit.Rewound", index: int, error: str) -> str:
    """*error* from replaying entry *index* (0-based, in the NEW recipe), said in
    the numbers the lead was shown.

    The replay numbers its entries in the new recipe, which an add shifts, so
    "recipe step 21" was an entry the lead had never been given a number for.
    """
    entry = rewound.recipe[index] if 0 <= index < len(rewound.recipe) else {}
    was = rewound.origin[index] if 0 <= index < len(rewound.origin) else None
    who = (f"the `{entry.get('action')}` you added" if was is None else
           f"entry {was} ([{entry.get('action')}], plan step {entry.get('plan_step')})")
    return f"{who} would not build: {error}"


def build_rewind(ctx: PipelineContext, base_plan: dict, base_recipe: list,
                 rewound: "rewind_edit.Rewound", *,
                 material: str = "") -> tuple[bool, str]:
    """Replay *rewound*'s recipe onto the part *base_recipe* built. Returns (ok, why).

    REWIND, THEN REPLAY, WITH NO MODEL (REWIND.md). The document goes back to
    just before the first entry the changes touch — the revert the fast path,
    `build_amendment` and the batch undo already use — and every entry from
    there is run again, the changed and added ones as the changes wrote them
    and the rest as they were recorded. Each is rendered by the catalog and
    guarded by its own outcome check, so a change is held to exactly what a
    build is. Nothing before the first change is touched.

    ALL OR NOTHING, as in `build_amendment`: an entry that does not replay
    puts the document back (rewound again, the old tail replayed), restores
    the plan and the recipe, and *why* names the entry and the error. Every
    changed entry is also rendered BEFORE anything is rewound, so a change
    the catalog refuses costs the part nothing.
    """
    start = rewound.first
    new_tail = [dict(e) for e in rewound.recipe[start:]]
    old_tail = [dict(e) for e in base_recipe[start:]]
    prefix = [dict(e) for e in rewound.recipe[:start]]
    ctx.refresh_state()
    design = str((ctx.state or {}).get("design_name") or "")
    for index in rewound.changed:
        problem = _dry_render(rewound.recipe[index], rewound.plan, ctx.state)
        if problem:
            return False, (f"entry {index + 1} would not build ({problem}). "
                           f"The part is as it was.")
    point = ((old_tail[0]["timeline_before"], list(old_tail[0].get("params_before") or []))
             if old_tail else (llm.timeline_len(ctx.state) or 0,
                               _param_names(ctx.state)))
    where = f"from entry {start + 1} of {len(rewound.recipe)}" if new_tail else "at the end"
    emit("note", text=f"rewinding the part {where}: "
                      + (f"replaying {len(new_tail)} entr{'y' if len(new_tail) == 1 else 'ies'} "
                         f"with the change, no model call"
                         if new_tail else "nothing after the change to replay"))
    _trail(ctx, f"rewind from entry {start + 1}: replay {len(new_tail)} of "
                f"{len(rewound.recipe)}, no model")

    def rewind() -> bool:
        if llm.timeline_len(ctx.state) == point[0]:
            return True
        response = revert_design_to(point[0], point[1], design)
        ctx.state = response.get("state") or ctx.state
        return response.get("status") == "success"

    def sequenced(entries: list[dict]) -> list[dict]:
        for entry in entries:
            entry["seq"] = ctx.build_seq
            ctx.build_seq += 1
        return entries

    def put_back(why: str) -> tuple[bool, str]:
        """Rewind again and replay the build that already worked."""
        emit("note", text=f"the change did not build ({_clip(why, 160)}); "
                          f"putting the part back as it was")
        restored = rewind()
        replayed: list[dict] = []
        if restored:
            error, replayed, ctx.state = _replay_entries(
                old_tail, base_plan, ctx.state, render_last=not material,
                first_number=start + 1)
            restored = not error
        ctx.plan = base_plan
        ctx.recipe = [dict(e) for e in base_recipe[:start]] + sequenced(replayed)
        ctx.gated = _plan_substance(base_plan)
        if material:
            _apply_material(material)
        ctx.refresh_state()
        return False, (f"{why}. The part is back as it was."
                       if restored else
                       f"{why}. Putting it back failed as well, so the part "
                       f"stops before entry {start + 1}: ask for a rebuild.")

    if not rewind():
        return False, "could not rewind the part to before the change"
    ctx.build_seq = max([e.get("seq", 0) for e in base_recipe] + [-1]) + 1
    ctx.rewind_points = {}
    ctx.build_outcome = None
    error, replayed, ctx.state = _replay_entries(
        new_tail, rewound.plan, ctx.state, render_last=not material,
        first_number=start + 1)
    if error:
        return put_back(_rewind_failure(rewound, start + len(replayed), error))
    ctx.plan = rewound.plan
    ctx.recipe = prefix + sequenced(replayed)
    ctx.gated = _plan_substance(ctx.plan)
    if material:
        _apply_material(material)
    ctx.refresh_state()
    emit("state", state=ctx.state, state_text=ctx.state_text)
    emit("render")
    return True, ""


def _run_rewind(sess, instruction: str, rewound: "rewind_edit.Rewound",
                user_words: str = "", reference_image: Path | None = None) -> str:
    """Change the part by editing its recipe: the lead's changes, then a replay.

    The fifth way into the harness for a design that exists (REWIND.md),
    beside the fast path (one named parameter), `amend` (the plan edited, the
    change reviewed, only the change built by a model), `undo` and `replan`.
    NO MODEL IS CALLED HERE: the changes are the lead's, already applied to the
    session's recipe and plan (`rewind_edit.apply`) and checked by the entry.
    No clean document: the change is built onto the open part, and
    `build_rewind` puts that part back exactly if it cannot be built.
    """
    ctx = _context_from_session(sess, sess.brief or instruction, reference_image)
    ctx.entry, ctx.instruction = "rewind", instruction
    base_plan = json.loads(json.dumps(sess.plan))
    base_recipe = [dict(e) for e in sess.recipe]
    material = _canonical_material(
        (sess.materials_plan or {}).get("material") or "")
    with _metered_run(ctx.brief, ctx.reference_image, session=sess, ctx=ctx,
                      clean_document=False) as run:
        ctx.stage = STAGES[4]
        _stage_banner("Changing the part", "harness")
        for note in rewound.notes:
            emit("note", text=note)
        emit("plan", parameters=rewound.plan.get("parameters") or [],
             steps=rewound.plan["steps"],
             design_intent=rewound.plan.get("design_intent") or {})
        run.log("harness", {"tool": "rewind", "thought": instruction},
                {"changes": rewound.lines, "first": rewound.first,
                 "changed": rewound.changed, "notes": rewound.notes})
        ctx.refresh_state()
        before_state = ctx.state
        raise_if_cancelled()
        # BUILT AND CHECKED ON A COPY FIRST (shadow.py, MAX-52): a change that
        # would not build, or would fail an acceptance item that held, never
        # reaches the part.
        import sys as _sys
        blocked = shadow.preview(_sys.modules[__name__], sess, ctx, base_recipe, rewound)
        if blocked:
            ctx.stage = STAGES[7]
            run.summary = f"{REWIND_FAILED} {blocked}"
            return run.summary
        ok, why = build_rewind(ctx, base_plan, base_recipe, rewound,
                               material=material)
        ctx.stage = STAGES[7]
        if not ok:
            run.summary = f"{REWIND_FAILED} {why}"
            return run.summary
        sess.previous = {"plan": base_plan, "recipe": base_recipe}
        _record_edit(sess, "rewind", user_words or instruction, base_plan,
                     base_recipe, ctx.recipe, before_state, ctx.state)
        run.summary = ("Changed the part: " + "; ".join(rewound.lines[:4])
                       + (f" (+{len(rewound.lines) - 4} more)"
                          if len(rewound.lines) > 4 else "")
                       + ". Rebuilt from the changed step with no further model "
                         "call; say \"undo\" to put it back.")
    return run.summary


def _run_undo(sess) -> str:
    """Put the design back as it was before the last change. No model call.

    The rewind and replay an amendment's own failure uses: back to the first
    recipe entry the change made different, the parameters the old plan had,
    and the old recipe from there. One level — the change undone is forgotten.
    """
    previous = sess.previous or {}
    ok, summary = _restore_design(
        sess, previous["plan"], previous["recipe"], entry="undo",
        banner="Undoing the last change",
        done="Undid the last change: the part is back as it was.",
        failed="Could not undo the change")
    if ok:
        sess.previous = None
        # The edit stream says it too: the user took this one back.
        _was = edit_stream.statuses(sess.edits)
        edit_record.mark_undone(sess.edits)
        edit_stream.log_changes(sess, _was)
    return summary


def _restore_design(sess, old_plan: dict, old_recipe: list, *, entry: str,
                    banner: str, done: str, failed: str) -> tuple[bool, str]:
    """Put the part back to a recipe and plan it had. No model call. (ok, summary).

    THE ONE WAY A PART IS PUT BACK: `undo`, rejecting an edit and reverting to
    an earlier one are this. Rewind the document to the first recipe entry
    that differs from the current one, with the parameters the old plan had,
    and replay the old recipe from there; every action's outcome guard runs
    again. Nothing is invented for the editor: a recipe is the history
    (FRONTIER.md §6.10).
    """
    old_recipe = [dict(e) for e in old_recipe]
    ctx = _context_from_session(sess, sess.brief, None)
    ctx.entry, ctx.instruction = entry, ""
    ok = False
    material = _canonical_material(
        (sess.materials_plan or {}).get("material") or "")

    def key(e):
        return (e.get("action"), json.dumps(e.get("args"), sort_keys=True),
                e.get("plan_step"))

    current = list(sess.recipe)
    same = 0
    while (same < min(len(current), len(old_recipe))
           and key(current[same]) == key(old_recipe[same])):
        same += 1
    with _metered_run(ctx.brief, None, session=sess, ctx=ctx,
                      clean_document=False) as run:
        _stage_banner(banner, "harness")
        ctx.stage = STAGES[4]
        ctx.refresh_state()
        design = str((ctx.state or {}).get("design_name") or "")
        # THE OLD VALUES COME BACK WITH THE OLD RECIPE. A changed parameter
        # changed the `[user_parameters]` entry that sets it (`build_amendment`
        # writes the new value in), so the two recipes part at or before that
        # entry and the replay below sets the old value itself. A parameter
        # the change ADDED is set by no entry, so the revert drops it here.
        added = ({str(p.get("name")) for p in (sess.plan or {}).get("parameters") or []
                  if isinstance(p, dict)}
                 - {str(p.get("name")) for p in old_plan.get("parameters") or []
                    if isinstance(p, dict)})
        if same < len(current) or added:
            at = (current[same] if same < len(current) else
                  {"timeline_before": llm.timeline_len(ctx.state) or 0,
                   "params_before": _param_names(ctx.state)})
            response = revert_design_to(
                at["timeline_before"],
                [n for n in at.get("params_before") or [] if n not in added],
                design)
            ctx.state = response.get("state") or ctx.state
            if response.get("status") != "success":
                ctx.stage = STAGES[7]
                run.summary = (f"{failed}: the part could not be rewound. "
                               "Nothing was changed.")
                return False, run.summary
        error, replayed, ctx.state = _replay_entries(
            old_recipe[same:], old_plan, ctx.state, render_last=not material,
            first_number=same + 1)
        ctx.plan = old_plan
        ctx.gated = _plan_substance(old_plan)
        ctx.recipe = old_recipe[:same] + replayed
        if material:
            _apply_material(material)
        ctx.refresh_state()
        ctx.stage = STAGES[7]
        ok = not error
        run.summary = (done if not error else
                       f"{failed}: it stopped at {error}; the part is "
                       f"left part way. Ask for a rebuild.")
        if ok:
            emit("state", state=ctx.state, state_text=ctx.state_text)
            emit("render")
    return ok, run.summary


def _record_edit(sess, kind: str, request: str, before_plan: dict | None,
                 before_recipe: list, after_recipe: list,
                 before_state: dict | None, after_state: dict | None,
                 *, demo: bool = False) -> dict:
    """Write down the edit that was just made, and show it as a diff.

    FRONTIER.md §6.10 step 1. The change is already in the part: the user is
    shown what it did and accepts it, rejects it (`decide_edit` puts the part
    back from *before_recipe*) or carries on, which accepts it. Nothing here
    touches the CAD, and a failure to describe an edit must not fail the edit,
    so a record that cannot be made is a note and nothing more.
    """
    try:
        record = edit_record.new_record(
            n=len(sess.edits) + 1, kind=kind, request=request,
            faces=sess.selected_faces, before_recipe=before_recipe,
            before_plan=before_plan, after_recipe=after_recipe,
            before_state=before_state, after_state=after_state)
    except Exception as exc:    # noqa: BLE001 — the edit has already happened
        emit("note", text=f"Could not describe this edit as a diff: {exc}")
        return {}
    if demo:
        record["demo"] = True
    _was = edit_stream.statuses(sess.edits)
    edit_record.begin(sess.edits, record)
    edit_stream.log_changes(sess, _was, before_recipe=before_recipe,
                            after_recipe=after_recipe)
    _save_between_runs(sess)
    emit("edit", edit=edit_record.public(record), edits=edit_record.history(sess.edits))
    return record


@dataclass
class EditOutcome:
    """What deciding on an edit did: whether, and a sentence to show."""

    ok: bool
    message: str
    edit: str = ""
    decision: str = ""


def decide_edit(session_id: str, edit_id: str, decision: str,
                to: str = edit_record.AFTER) -> EditOutcome:
    """Accept, reject or revert to an edit of a design. FRONTIER.md §6.10.

    Accepting records and nothing else. Rejecting and reverting put the part
    back with `_restore_design`, which is `undo`'s replay of a recipe and calls
    no model, and the decision is written into the edit only once the part is
    where it asked: a replay that fails leaves the edit pending and the part
    as the replay left it, with the reason.
    """
    sess = get_session(session_id)
    planned = edit_record.plan_decision(sess.edits, edit_id, decision, to)
    if not planned.ok:
        return EditOutcome(False, planned.message, edit_id, decision)
    found = next((e for e in sess.edits if e.get("id") == edit_id), {})
    if planned.restore is not None and not found.get("demo"):
        _direct_kernel_at(sess)
        verdict = sync_session(sess)
        if verdict.kind not in (design_session.MATCH, design_session.EDITED):
            return EditOutcome(
                False, f"the open document is not this design "
                       f"({verdict.detail or verdict.kind}), so the part cannot "
                       "be put back onto it", edit_id, decision)
        ok, summary = _restore_design(
            sess, planned.restore["plan"], planned.restore["recipe"],
            entry=decision, banner="Putting the part back",
            done=planned.message, failed="Could not put the part back")
        if not ok:
            return EditOutcome(False, summary, edit_id, decision)
        # The change `undo` would take back is gone with this one.
        sess.previous = None
    _was = edit_stream.statuses(sess.edits)
    edit_record.commit(sess.edits, planned)
    edit_stream.log_changes(sess, _was)
    _save_between_runs(sess)
    emit("edit_history", edits=edit_record.history(sess.edits))
    return EditOutcome(True, planned.message, edit_id, decision)


def _heal_recipe_labels(sess: "design_session.DesignSession") -> None:
    """Give an action the builder sent without a plan step its twin's, if it has one.

    A real Pi 5 build had three fillets in one batch, the first unlabelled,
    and `amend_refusal` refuses a recipe with ANY action it cannot place — so
    the one build these paths were written for could not be changed by either
    (`rewind_edit.infer_plan_steps` says when it is safe to infer). Done on the
    session at the start of every turn, which also repairs one saved before
    this existed, and said, because it is a guess the user can see.
    """
    recipe, n = rewind_edit.infer_plan_steps(sess.recipe)
    if n:
        sess.recipe = recipe
    previous = sess.previous if isinstance(sess.previous, dict) else None
    if previous and previous.get("recipe"):
        older, m = rewind_edit.infer_plan_steps(previous["recipe"])
        if m:
            sess.previous = {**previous, "recipe": older}
            n += m
    if n:
        emit("note", text=f"{n} action(s) the last build sent without a plan step "
                          f"were given the step of the action beside them "
                          f"(the same action, in the same batch)")
        _save_between_runs(sess)


# ═══════════════════════════════════════════════════════════════════════════
# The parametric fast path, and the entry to a recipe change
# ═══════════════════════════════════════════════════════════════════════════

#: Off with AI_CAD_FAST_EDIT=0, the same escape hatch AI_CAD_FRESH_DOCUMENT
#: gives the clean-document rule. Someone who wants every request to go through
#: the full pipeline should be able to say so without editing code.
FAST_EDIT = os.environ.get("AI_CAD_FAST_EDIT", "1").strip().lower() not in {
    "0", "off", "false", "no"}


def _part_names(state: dict | None,
                requirements: dict | None = None) -> tuple[str, ...]:
    """What the user is likely to call the whole object.

    Only ever used to recognise a reference to the part as a whole, so that
    "make the mug 20 mm taller" is not read as naming a feature the parameter
    table failed to define. Both sources are things the harness already holds:
    the spec's `part`, and the names the builder gave the bodies.
    """
    names: list[str] = []
    part = (requirements or {}).get("part")
    if isinstance(part, str) and part.strip():
        names.append(part)
    for body in ((state or {}).get("bodies") or []):
        if isinstance(body, dict) and isinstance(body.get("name"), str):
            names.append(body["name"])
    return tuple(names)


def try_parametric_edit(request: str,
                        requirements: dict | None = None,
                        session: "design_session.DesignSession | None" = None,
                        ) -> str | None:
    """Apply *request* as one parameter change, or return None to fall back.

    THIS IS THE ONLY PATH IN THE SYSTEM THAT CHANGES A PART WITHOUT REBUILDING
    IT, and it exists because the artifact is parametric. See `revise.py` for
    the reasoning; the short version is that a Fusion design is a program with
    named inputs, so "make it 20 mm taller" is one assignment and a recompute
    rather than a re-plan, a re-gate and a 40-step rebuild. Measured against
    the logged record that is an hour reduced to a second.

    Three properties, each of which was a decision:

    IT RUNS BEFORE THE LEAD. The lead's turn is an agent call at 60–1000 s, and
    spending one to be told that "make it 20 mm taller" is a design request
    would cost more than the edit. Nothing here calls a model at all.

    IT IS STILL CHECKED, against the design's own acceptance list: an item
    that held before the edit and fails after it is reported, and the change
    is left in place for the user to see, not silently reverted: they asked
    for it, they can see it. (Until the ten-agent pipeline was removed this
    ran its rulebook, `design_checks.check_geometry`.)

    IT KEEPS THE SESSION IN STEP. When *session* is given, the value just set
    is written into its plan (the document wins over the stored plan) and the
    snapshot is retaken, so a later rebuild carries the edit — gated, because
    the plan has changed — rather than quietly reverting it. The session is
    saved into the edit's own run directory.

    IT REPORTS A PARAMETER THAT DRIVES NOTHING. A design can carry a `height`
    no feature consumes — CLAUDE.md records a build that added five parameters
    and then hardcoded every millimetre anyway — and the assignment then
    succeeds having changed no geometry. That is the silent-no-op shape
    `_no_progress_scripts` exists for, and saying so is the difference between
    a fast edit and a fast lie.
    """
    if not FAST_EDIT:
        return None

    # THE TRIGGER IS DETERMINISTIC AND TOUCHES NOTHING, the discipline
    # `research.should_research` already follows. It runs on EVERY message
    # including "hello", so it must not need Fusion, a model, or a file — and
    # for a while it did: calling `ensure_fusion_ready()` before this check
    # made every chat message raise PipelineError on a machine with no add-in
    # running, which is a working configuration for chat and for the whole
    # test suite. `test_image_attach` caught it.
    if not revise.looks_like_edit(request):
        return None

    _direct_kernel_at(session)
    try:
        ensure_fusion_ready()
        state = get_fusion_state().get("state", {})
    except PipelineError:
        # An enhancement, never a dependency — the bargain research.py and
        # filepicker.py already make here. The full pipeline calls
        # `ensure_fusion_ready` itself and reports the same problem with the
        # instructions attached, at the point where it is actually fatal.
        return None

    if not (state.get("bodies") or []):
        return None          # nothing built to edit; this is a fresh request

    edit = revise.plan_edit(request, state.get("parameters") or [],
                            part_names=_part_names(state, requirements))
    if isinstance(edit, revise.Refusal):
        # Worth one line: the request WAS shaped like an edit (that is what
        # got us past the trigger), and saying which part could not be
        # resolved is the only way the vocabulary gets widened against the
        # record rather than against a guess.
        emit("note", text=f"Not a one-parameter change: {edit.reason}.")
        return None

    if session is not None and session.recipe:
        replayed = _replay_edit(request, edit, session, requirements, state)
        if replayed is not None:
            return replayed

    # Said BEFORE a run is announced. Intuition CAD's own CAD models directly: a
    # parameter is a recorded number and no solid is recomputed from it, so
    # setting one changes nothing (CAD_BACKEND.md, decision 5). A recipe that
    # reads the parameter is replayed above; anything else is rebuilt.
    emit("note", text=f"{edit.why}. Intuition CAD's own CAD cannot change one "
                      f"parameter and recompute the part yet, so the part "
                      f"is being rebuilt with {edit.name} = {edit.new}.")
    return None


_MM_VALUE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*mm\s*$")


def _reads_parameter(entry: dict, name: str) -> bool:
    """Does this recipe step take a SIZE from parameter *name*?

    Only number slots count — a name in one is resolved to the parameter's
    value when the step renders — and never `[user_parameters]`, whose `names`
    slot lists every parameter and reads none of them.
    """
    if program_recipe.states(entry, name):
        return True          # a program reads every number its `P` states
    action = fusion_actions.get(str(entry.get("action") or ""))
    if action is None or action.id == "user_parameters":
        return False
    want = design_checks._dim_name(name)
    args = entry.get("args") or {}
    for slot in action.slots:
        value = args.get(slot.name)
        if slot.kind in ("mm", "coord", "deg", "num") and isinstance(value, str):
            if any(design_checks._dim_name(word) == want
                   for word in re.findall(r"[A-Za-z_]\w*", value)):
                return True
    return False


def _replay_edit(request: str, edit: "revise.Edit",
                 session: "design_session.DesignSession",
                 requirements: dict | None, state: dict) -> str | None:
    """Apply *edit* by replaying the build from the first step that reads it.

    THE FAST PATH THAT MOVES THE PART. Setting a parameter recomputes nothing
    a catalog action built, because every action renders its sizes as numbers
    — see "The fast path replays the build" in docs/notes/runtime-and-ui.md.
    So the build is replayed instead: back to just before the first recipe
    step whose sizes name the parameter, the parameter set, and every step
    from there run again with its slots re-read. No model is called, every
    action's own outcome guard runs again, and it works on both CADs.

    None means "not done here" — the document is not the recipe's design, the
    value is not in millimetres, or no step reads the parameter — and the
    caller carries on as before. A replay that FAILS is undone by replaying
    the old value, which is the build that already worked; only if that fails
    too is the design left at the rewind point, and the user told so.
    """
    found = _MM_VALUE.match(edit.new or "")
    if not found:
        return None
    new_mm = float(found.group(1))
    old_mm = next((float(p["value_mm"]) for p in state.get("parameters") or []
                   if isinstance(p, dict) and p.get("name") == edit.name
                   and isinstance(p.get("value_mm"), (int, float))), None)
    if old_mm is None:
        return None
    verdict = design_session.compare(session.snapshot, state)
    if verdict.kind not in (design_session.MATCH, design_session.EDITED):
        # The recipe describes a design this document no longer is — a feature
        # added by hand, or another tab. Replaying it would rebuild the
        # recipe's part over the user's changes.
        emit("note", detail=True,
             text=f"not replaying the build: the document is "
                  f"{verdict.kind} from it ({verdict.detail})")
        return None
    recipe = list(session.recipe)
    start = next((i for i, entry in enumerate(recipe)
                  if _reads_parameter(entry, edit.name)), None)
    if start is None:
        return None
    plan_before = json.loads(json.dumps(session.plan))

    emit("pipeline_start", brief=request)
    _stage_banner("Editing parameter", "harness")
    emit("note", text=f"{edit.why}. Setting {edit.name} = {edit.new} (was "
                      f"{edit.old}) and rebuilding from step {start + 1} of "
                      f"{len(recipe)} — no model call.")
    run_dir = llm.create_run_log_dir(request)
    entry = recipe[start]
    design_name = str(state.get("design_name") or "")
    response = revert_design_to(entry["timeline_before"],
                                list(entry.get("params_before") or []),
                                design_name)
    if response.get("status") != "success":
        emit("note", text="Could not rewind the design to replay it ("
             + _clip(str(response.get("error") or ""), 140)
             + ") — running the full pipeline instead.")
        _write_edit_log(run_dir, request, edit, "failed",
                        str(response.get("error", "")))
        emit("pipeline_done", summary="")
        return None

    material = _canonical_material(
        (session.materials_plan or {}).get("material") or "")
    error, entries, after_state = _replay_from(
        recipe, start, session.plan, edit.name, new_mm, render_last=not material)
    notes: list[str] = []
    restored = False
    if error:
        notes.append(f"The change did not build: {error}.")
        back = revert_design_to(entry["timeline_before"],
                                list(entry.get("params_before") or []),
                                design_name)
        undo_error, entries, after_state = (
            ("could not rewind again", [], after_state)
            if back.get("status") != "success" else
            _replay_from(recipe, start, session.plan, edit.name, old_mm,
                         render_last=not material))
        restored = not undo_error
        notes.append(
            f"{edit.name} is back at {edit.old} and the part is as it was."
            if restored else
            f"Putting it back failed as well ({undo_error}); the design is "
            f"left before step {start + 1}. Ask for a rebuild.")
    if material and (not error or restored):
        response = run_script_in_fusion(_material_script(material))
        after_state = response.get("state") or after_state
        if not (response.get("status") == "success"
                ):
            notes.append(f"{material} could not be applied to the rebuilt "
                         f"bodies; they have the default material.")

    after_state = get_fusion_state().get("state", {}) or after_state
    state_text = format_state_for_prompt(after_state)
    emit("state", state=after_state, state_text=state_text)
    emit("render")
    blocking = _acceptance_broken(session, state, after_state)
    notes.extend(blocking)
    # A plan's parameters are numbers, so one DERIVED from this by hand does
    # not follow it. Say which ones the plan describes in terms of it.
    want = design_checks._dim_name(edit.name)
    derived = [str(p.get("name")) for p in ((session.plan or {}).get("parameters") or [])
               if isinstance(p, dict) and p.get("name") != edit.name
               and any(design_checks._dim_name(w) == want for w in
                       re.findall(r"[A-Za-z_]\w*", str(p.get("description") or "")))]
    if derived and not error:
        notes.append(f"These parameters are described in terms of {edit.name} "
                     f"and were NOT changed with it: {', '.join(derived)}. Say "
                     f"if they should follow.")
    for note in notes:
        emit("note", text=note)

    if not error or restored:
        kept = recipe[:start]
        if not error:
            # The recipe has to describe the part as it now is, or a design
            # opened from its file (`design_store.open_file`) replays the OLD
            # number: the step that sets the parameter is before the ones that
            # were rebuilt, so it was kept as it was. Found by a live reopen
            # of a design whose thickness had been changed 4 -> 6 mm, which
            # came back 4 mm thick with a plan that said 6.
            kept = [dict(e, args=_with_value(dict(e.get("args") or {}),
                                             edit.name, new_mm))
                    if e.get("action") == "user_parameters" else e
                    for e in kept]
        session.recipe = kept + entries
        # The fast edit moved the part since the last change: undoing that
        # change now would drop this edit too, so there is nothing to undo.
        session.previous = None
    if error:
        summary = (f"Could not set {edit.name} to {edit.new}: {error}. "
                   + ("The part is unchanged." if restored else
                      "The part needs a rebuild."))
    else:
        summary = (f"Set {edit.name} to {edit.new} (was {edit.old}) and rebuilt "
                   f"the {len(entries)} step(s) that depend on it — no model "
                   f"call.")
        if derived:
            summary += (f" Not changed with it: {', '.join(derived)}, which "
                        f"the plan describes in terms of it.")
        if blocking:
            summary += (f" {len(blocking)} acceptance item(s) that held now fail; "
                        f"say what to change, or \"undo\".")
    _write_edit_log(run_dir, request, edit, "failed" if error else "replayed",
                    "\n".join(notes))
    if not error:
        _record_edit(session, "fast", request, plan_before, recipe,
                     session.recipe, state, after_state)
    moved = design_session.compare(design_session.snapshot(state),
                                   after_state).parameters
    session.plan, _lines = design_session.fold_parameters(session.plan, moved)
    session.add_note(f"fast edit (replayed from step {start + 1}): {edit.name} "
                     f"{edit.old} -> {edit.new} (\"{request.strip()[:80]}\")"
                     + (" — FAILED" if error else ""))
    session.snapshot = design_session.snapshot(after_state)
    design_session.save(session, run_dir)
    emit("pipeline_done", summary=summary)
    return summary


def _acceptance_broken(session, before: dict | None, after: dict | None) -> list[str]:
    """The design's acceptance items that held in *before* and fail in *after*,
    in words. The same rule `shadow.py` refuses a rewind by; here it is said."""
    items = [dict(i) for i in (getattr(session, "acceptance", None) or [])
             if isinstance(i, dict)]
    if not items:
        return []
    held = {r.id for r in acceptance.evaluate(items, before or {}, measure=llm.measure)
            if r.status == acceptance.PASS}
    return [f"acceptance item `{r.id}`: {r.says} - measured {r.measured}"
            for r in acceptance.evaluate(items, after or {}, measure=llm.measure)
            if r.status == acceptance.FAIL and r.id in held]


def _write_edit_log(run_dir: Path, request: str, edit: revise.Edit,
                    ended: str, detail: str) -> None:
    """A one-file record of a fast edit, for the same reason runs get one.

    Best-effort, and swallowing its own errors: `_write_outcome` re-raises
    because the run was already ending badly, but here the edit has SUCCEEDED
    and failing to write its epitaph must not turn that into an error the user
    sees.
    """
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "summary.txt").write_text(
            f"PARAMETRIC EDIT ({ended})\n\n"
            f"request : {request}\n"
            f"reading : {edit.why}\n"
            f"change  : {edit.name}  {edit.old} -> {edit.new}\n"
            f"\n{detail}\n",
            encoding="utf-8")
    except Exception:       # noqa: BLE001 — a log is never worth a failed edit
        pass


#: The recipe changes a session can start: a rewind (numbers, additions and
#: removals on the recipe, `rewind_edit`) and an undo. The ten-agent
#: pipeline's other entries (requirements, plan, geometry, review, materials,
#: amend, research) went with it (PIPELINE_REMOVAL.md).
ENTRIES = ("rewind", "undo")

class EntryRefused(PipelineError):
    """A stage entry the harness will not start. NOTHING RAN: no run
    directory, no ledger row, no Fusion request. The message says what is
    missing, so the caller can choose an earlier stage."""


def amend_refusal(sess: "design_session.DesignSession") -> str:
    """Why a change cannot be built onto this session's part, or "".

    An amendment builds IN the open document, onto the part the last build
    left, so every condition here is about whether that part is what the
    session's plan and recipe say it is. Refused, the lead picks `replan`,
    which builds the changed design from scratch in a new document.
    """
    if not sess.plan:
        return "there is no plan to change yet — start a design"
    if not sess.recipe:
        return ("nothing in the document was built by an action this harness "
                "recorded, so there is no build to change — replan instead")
    if any(not isinstance(e.get("plan_step"), int) for e in sess.recipe):
        return ("the last build has actions that are not tied to a plan step, "
                "so the harness cannot tell which to keep — replan instead")
    if sess.ended != "completed":
        return (f"the last run ended {sess.ended or 'without finishing'} part "
                f"way, so the part is not what its plan says — rebuild it, or "
                f"replan")
    if sess.sync not in (design_session.MATCH, design_session.EDITED):
        return (f"the open document is not this design's last build "
                f"({sess.sync_detail or sess.sync or 'not checked'}); a change "
                f"is built onto that document, so bring it forward, or replan")
    return ""


def undo_refusal(sess: "design_session.DesignSession") -> str:
    """Why the last change cannot be undone, or ""."""
    previous = sess.previous or {}
    if not previous.get("plan") or not previous.get("recipe"):
        return "there is no change to undo"
    if sess.sync not in (design_session.MATCH, design_session.EDITED):
        return (f"the open document is not this design's last build "
                f"({sess.sync_detail or sess.sync or 'not checked'})")
    return ""


def entry_refusal(sess: "design_session.DesignSession", start: str,
                  instruction: str = "", *, changes: list | None = None, **_ignored) -> str:
    """Why *start* cannot run for *sess* now, or "" when it can.

    Pure: reads the session and nothing else, so a refusal costs nothing.
    """
    if start not in ENTRIES:
        return (f"there is no entry called {start!r}; the entries are {', '.join(ENTRIES)} "
                f"(the ten-agent pipeline's stages were removed)")
    if start == "rewind":
        if not (instruction or "").strip():
            return "a change needs an instruction saying what to change"
        problem = amend_refusal(sess)
        if problem:
            return problem
        # THE CHANGES ARE CHECKED HERE, against the session's own recipe and
        # plan, so a change that cannot apply is refused before anything runs
        # and goes back as a result that can be corrected (REWIND.md).
        checked = rewind_edit.apply(sess.recipe, sess.plan, changes)
        return checked if isinstance(checked, str) else ""
    return undo_refusal(sess)


def run_from(sess: "design_session.DesignSession", start: str,
             instruction: str = "", *, user_words: str = "",
             reference_image: Path | None = None,
             changes: list | None = None, **_ignored) -> str:
    """Run a recipe change for *sess*: `rewind` (with *changes*) or `undo`.

    No model is called: a rewind is the changed recipe replayed onto the part
    (`build_rewind`, previewed on a copy first by `shadow`), an undo is the
    recipe one step back. Raises `EntryRefused`, having run nothing, when the
    change cannot start. Every entry of the removed pipeline is refused the
    same way, saying it was removed.
    """
    problem = entry_refusal(sess, start, instruction, changes=changes)
    if problem:
        raise EntryRefused(f"cannot start at {start}: {problem}.")
    if start == "undo":
        return _run_undo(sess)
    rewound = rewind_edit.apply(sess.recipe, sess.plan, changes)
    # What the catalog would refuse to render is found against the document
    # as it stands, before a run is opened: the reason goes back as a result
    # and the change can be written again.
    state = _quick_state() or {}
    for index in rewound.changed:
        unbuildable = _dry_render(rewound.recipe[index], rewound.plan, state)
        if unbuildable:
            raise EntryRefused(f"cannot start at rewind: entry {index + 1} "
                               f"would not build ({unbuildable}).")
    return _run_rewind(sess, instruction.strip(), rewound, user_words,
                       reference_image)
