"""
Intuition CAD — the turn and the terminal's entry point.

The ten-agent pipeline this file was named for was removed (PIPELINE_REMOVAL.md,
2026-11-29): one agent (`one_agent.py`) takes every turn, as the root of a
tree of agents when `AI_CAD_AGENT=tree` (`agent_tree.py`). What is left here:

  * `handle_input`, one user turn: the parametric fast path and the face edit
    (no model), then the one agent;
  * `main`, `python pipeline.py`: a sentence saying the terminal UI was
    removed and the MCP server is the product (MCP_ONLY.md);
  * the re-export of the run machinery (`runtime.py`: events, the run,
    sessions), the recipe's runs (`recipe_runs.py`: replay, rewind, undo, edit
    decisions, the fast path) and the research pass `/part` uses
    (`research_pass.py`), so `pipeline.<name>` still reads them, and through
    `_Reexport` assigns them, where they live.

`AI_CAD_AGENT=pipeline` is answered with `providers.PIPELINE_REMOVED`.
"""

from pathlib import Path

import board as board_mod
import face_edit
import faces as face_picks
import llm  # noqa: F401 — re-exported: `pipeline.llm` is read by library_add and the tests
import one_agent
import providers
from llm import (  # noqa: F401 — re-exported: the CAD bridge's names are the tests' seam
    PipelineCancelled,
    PipelineError,
    ensure_fusion_ready,
    format_state_for_prompt,
    get_fusion_state,
    raise_if_cancelled,
    review_image,
    revert_design_to,
    run_script_guarded,  # noqa: F401 — the one agent reads `pl.run_script_guarded`
    run_script_in_fusion,
    strip_json_fence,
)

# The run machinery lives in `runtime.py`, the recipe's runs in
# `recipe_runs.py` and the research pass in `research_pass.py`
# (PIPELINE_REMOVAL.md). Every name is re-exported, and `_Reexport` below
# makes an assignment here (`pipeline.emit = fake`) reach the module that owns
# the name.
import runtime  # noqa: E402
import recipe_runs  # noqa: E402
import research_pass  # noqa: E402
from runtime import (  # noqa: F401 — re-exported
    RENDER_PATH,
    SYNC_READ_SECONDS,
    BuildOutcome,
    IMAGE_KINDS,
    PipelineContext,
    BUDGET,
    start_budget,
    clear_budget,
    _credit_pause,
    _gateway_retry_note,
    _gateway_retry_remaining,
    _check_budget,
    set_event_sink,
    set_ask_handler,
    _emit_lock,
    _ask_lock,
    _bg_local,
    _send,
    emit,
    _raise_if_abandoned,
    _Muted,
    quiet,
    use_project,
    use_chat_kind,
    _component_export,
    _rules_block,
    clean_options,
    ask_user,
    _hr,
    _board_block,
    _using_reference_note,
    FRESH_DOCUMENT,
    start_in_clean_document,
    STAGES,
    _write_outcome,
    _sessions,
    _PROCESS_SESSION,
    get_session,
    _direct_kernel_at,
    _context_from_session,
    _close_session,
    _quick_state,
    sync_session,
    adopt_session,
    MeteredRun,
    _metered_run,
    LeadResult,
    _save_between_runs,
    _clip,
    LEAD_FACES_SHOWN,
    LEAD_FACE_WORDS_CHARS,
    LEAD_FACE_ORIGIN_CHARS,
    LEAD_FACE_LINE_CHARS,
    LEAD_FACES_BLOCK_CHARS,
    LEAD_BOARD_BLOCK_CHARS,
    _lead_faces_block,
    _face_lines,
    _absorb,
)
from recipe_runs import (  # noqa: F401 — re-exported
    _stage_banner,
    _plan_substance,
    _trail,
    _param_names,
    _recipe_args,
    _resolve_slot_names,
    _canonical_material,
    _material_script,
    _with_value,
    _replay_from,
    _plan_with,
    _replay_entries,
    replay_recipe,
    _apply_material,
    _dry_render,
    REWIND_FAILED,
    REWIND_ROLLED_BACK,
    _rewind_failure,
    build_rewind,
    _run_rewind,
    _run_undo,
    _restore_design,
    _record_edit,
    EditOutcome,
    decide_edit,
    _heal_recipe_labels,
    FAST_EDIT,
    _part_names,
    try_parametric_edit,
    _MM_VALUE,
    _reads_parameter,
    _replay_edit,
    _write_edit_log,
    ENTRIES,
    EntryRefused,
    amend_refusal,
    undo_refusal,
    entry_refusal,
    run_from,
)
from research_pass import (  # noqa: F401 — re-exported
    BUILDER_AGENTS,
    REVIEW_AGENTS,
    model_for,
    MAX_RESEARCH_STEPS,
    MAX_RESEARCH_STEPS_DEVICE,
    MAX_DEVICE_GAP_ROUNDS,
    RESEARCH_PREFETCH,
    RESEARCH_CARRIED_DOCS,
    AGENT_TOOL_SPECS,
    AGENT_OPTIONAL_FIELDS,
    call_vision_model,
    parse_agent_output,
    get_agent_decision,
    _run_research,
)

def handle_input(user_input: str, history: list[dict],
                 reference_image: Path | None = None,
                 session: str | None = None,
                 image_kind: str = "photo",
                 selection: list | None = None,
                 board: dict | None = None) -> str | None:
    """One user turn: the fast path, then the one agent. Returns a reply, or None.

    Emits rather than prints: the front end owns every character that
    reaches the screen. The one exception is the lead's reply, which is
    returned so the caller can render it — it is the agent's answer to the
    user, not pipeline progress, and it has no event of its own. A turn that
    ran the pipeline returns None, as a design request always did.

    *reference_image* is the photo `/image` attached in the UI. This parameter
    is why that command can exist: `run_pipeline` has always taken one and
    nothing ever supplied it, so the whole reference-photo apparatus — the
    WANTED cell of the reviewers' contact sheet, `_photo_origin`, the planner's
    and the design gate's copy of the picture — was reachable only from Python.

    *image_kind* says what *reference_image* is: `photo` (the default, and what
    `/image` always was), a `sketch` the user drew, or an `annotation` — the
    part's render with marks on it. See `IMAGE_KINDS` and `_photo_origin`.

    *board* is the user's whiteboard (`board.normalize` rebuilds it; see
    CANVAS_BOARD.md). Like *selection* it is THIS turn's.

    *selection* is the faces the user picked on the part with this message
    (`faces.normalize` rebuilds it; see CANVAS.md). It is THIS turn's: a turn
    that sends none clears what the last one picked, because a click made for
    one message says nothing about the next.

    *session* is the front end's id for this conversation. The Mac app sends
    each design's UUID, which it saves, so a design survives a restart; a
    caller that sends none gets one session per process, which is a clean
    slate on every launch exactly as before. See `get_session`.

    THE FAST PATH IS TRIED FIRST, before the agent, because the agent's turn
    is a model call and "make it 20 mm taller" should not cost one. It returns
    None for everything it does not handle, which is most input. Everything
    else is the one agent's (`one_agent.turn`). `AI_CAD_AGENT=pipeline` is
    answered with `providers.PIPELINE_REMOVED`: the ten agents were removed.
    """
    sess = get_session(session)
    _direct_kernel_at(sess)
    sess.selected_faces = face_picks.normalize(selection)
    # Replaced every turn, like the faces: a board the user took away is gone.
    sess.board = board_mod.normalize(board) or None
    if reference_image is not None:
        # Only a NEW image sets the kind: the stored one stays attached across
        # runs, and a turn that sends none must not turn a sketch into a photo.
        sess.image_kind = image_kind if image_kind in IMAGE_KINDS else "photo"
        if sess.image_kind == "board" and not sess.board:
            sess.image_kind = "photo"       # a board picture with no words is a photo
    edited = try_parametric_edit(user_input, sess.requirements, session=sess)
    if edited is not None:
        history.append({"user": user_input, "assistant": f"[edit] {edited}"})
        return None
    # Picked faces and an instruction that is a number on the action that made
    # them: a rewind with no model, else one call to choose the numbers (face_edit.py).
    import sys as _sys
    served = face_edit.serve(_sys.modules[__name__], user_input, sess)
    if served.handled:
        history.append({"user": user_input, "assistant":
                        ("[face edit] " if served.ran else "") + served.text})
        return None if served.ran else served.text
    user_input = served.words or user_input

    if providers.agent_selected() == "pipeline":
        # AI_CAD_AGENT=pipeline asks for the ten agents, which were removed
        # (PIPELINE_REMOVAL.md): said, not silently replaced.
        history.append({"user": user_input, "assistant": providers.PIPELINE_REMOVED})
        return providers.PIPELINE_REMOVED
    try:
        # The one agent (one_agent.py, FRONTIER.md section 5) takes the turn,
        # as the root of a tree when AI_CAD_AGENT=tree (agent_tree.py). The fast
        # path and the face edit above are still tried first: a named parameter
        # needs no model.
        import sys as _sys
        result = one_agent.turn(_sys.modules[__name__], user_input, history,
                                sess, reference_image)
    except PipelineError as exc:
        history.append({"user": user_input, "assistant": f"[pipeline failed] {exc}"})
        raise
    if result.kind == "chat":
        history.append({"user": user_input, "assistant": result.text})
        return result.text
    history.append({"user": user_input, "assistant": f"[pipeline] {result.text}"})
    return None


#: What `python pipeline.py` says: the terminal UI it used to start was removed
#: (MCP_ONLY.md, 2026-12-08); Intuition CAD is its MCP server.
MCP_ONLY = ("Intuition CAD runs as an MCP server only: the terminal UI and the Mac app "
            "were removed (MCP_ONLY.md). Register the server with "
            "`python3 athena_mcp.py install`, then use it from Claude Code.")


def main():
    print(MCP_ONLY)


# ─── Re-export ────────────────────────────────────────────────────────────────
#: The run's state. It lives only in `runtime`; `pipeline.<name>` reads it there.
_RUNTIME_STATE = ("_spend", "_event_sink", "_ask_handler", "_project_folder", "_chat_kind")


import sys as _sys_mod  # noqa: E402
import types as _types  # noqa: E402


class _Reexport(_types.ModuleType):
    """`pipeline` as a module whose moved names stay in one place.

    A read of a name that is not here (the run's state) is answered from
    `runtime` or `recipe_runs`; an assignment to a moved name (a test's
    `pipeline.emit = fake`) is made in every module that holds it, so code
    that moved sees the same object as code that did not.
    """

    def __getattr__(self, name):
        for module in (runtime, recipe_runs, research_pass):
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __setattr__(self, name, value):
        for module in (runtime, recipe_runs, research_pass):
            if name in vars(module):
                setattr(module, name, value)
        if name not in _RUNTIME_STATE:
            super().__setattr__(name, value)


_sys_mod.modules[__name__].__class__ = _Reexport


if __name__ == "__main__":
    main()
