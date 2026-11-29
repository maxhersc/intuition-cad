"""The recipe's runs: replay, rewind, undo, edit decisions.

Moved out of `pipeline.py` (PIPELINE_REMOVAL.md, commit 1) under the same
names. A design's recipe is replayed into the CAD with no model
(`_replay_entries`, `replay_recipe`), changed as numbers (`build_rewind`,
`_run_rewind`), stepped back (`_run_undo`), and an edit is accepted, rejected
or reverted (`decide_edit`, `_restore_design`, `_record_edit`). `pipeline.py`
re-exports every name.
"""

import contextlib
import json
from dataclasses import dataclass
from pathlib import Path


import design_checks
import edit_record
import edit_stream
import fusion_actions
import llm
import plan_repair
import rewind_edit
import shadow
import session as design_session
# `_run_rewind` hands this module to `shadow.preview`, which reads
# `_replay_entries`, `_rewind_failure`, `REWIND_ROLLED_BACK`, `emit` and
# `get_fusion_state` off it by name.
from llm import (
    get_fusion_state,
    raise_if_cancelled,
    revert_design_to,
    run_script_guarded,
    run_script_in_fusion,
)
import agents
import guarded_script
import program_recipe

from runtime import (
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


def _canonical_material(name: str) -> str:
    """The plan's material spelt as the kernel's list spells it, when it is one
    of the names the planner was offered. Anything else is passed through
    untouched: `ops.set_material` matches loosely and names the closest."""
    wanted = " ".join(str(name).split()).casefold()
    for known in agents.AGENTS["materialsPlanningAgent"].KERNEL_MATERIALS:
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


def replay_recipe(sess: "design_session.DesignSession", label: str = "Athena"):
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


def _finding_key(text: str) -> str:
    """A finding as compared before and after an amendment: step numbers set
    aside, since an insert renumbers every step after it."""
    return " ".join(plan_repair._STEP_REFS.sub(
        lambda m: m.group(1) + m.group(2) + "#", str(text)).split())


def _new_findings(ctx: PipelineContext, base: dict, plan: dict) -> tuple[list, list[str]]:
    """`check_plan` on *plan*, and the blocking texts *base* did not already have.

    THE PART THE USER ACCEPTED IS NOT RE-LITIGATED. A finding *base* carried
    was standing when the part was built and accepted, and an amendment that
    does not touch it is not the place to raise it again; the full gate in
    20261012_231545 spent four replans on objections to steps the change never
    touched.
    """
    def check(p):
        return design_checks.check_plan(p, ctx.requirements, brief=ctx.brief,
                                        evidenced=ctx.has_reference_evidence())

    standing = {_finding_key(t) for t in design_checks.blocking_texts(check(base))}
    findings = check(plan)
    return findings, [t for t in design_checks.blocking_texts(findings)
                      if _finding_key(t) not in standing]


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
        standing = set(design_checks.blocking_texts(design_checks.check_geometry(
            None, ctx.state, ctx.requirements)))
        plan_notes = _new_findings(ctx, base_plan, rewound.plan)[1]
        # BUILT AND CHECKED ON A COPY FIRST (shadow.py, MAX-52): a change that
        # would not build, or would fail a blocking check, never reaches the part.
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
        # WHAT THE CHANGE BROUGHT, NOT WHAT WAS ALREADY THERE. The part was
        # accepted with its standing findings; a measured objection that is new
        # is the change's own. Reported, and the part left as asked, as the
        # fast path does — they asked for it and can see it.
        brought = [t for t in design_checks.blocking_texts(
            design_checks.check_geometry(None, ctx.state, ctx.requirements))
            if t not in standing]
        points = [_clip(t, 140) for t in brought + plan_notes][:3]
        run.summary = ("Changed the part: " + "; ".join(rewound.lines[:4])
                       + (f" (+{len(rewound.lines) - 4} more)"
                          if len(rewound.lines) > 4 else "")
                       + ". Rebuilt from the changed step with no further model "
                         "call; say \"undo\" to put it back."
                       + ("" if not points else
                          f" {len(brought) + len(plan_notes)} check(s) now "
                          f"raise a point: " + "; ".join(points)))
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
