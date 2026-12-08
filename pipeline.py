"""
Intuition CAD — the run machinery, re-exported under one name.

The ten-agent pipeline this file was named for was removed (PIPELINE_REMOVAL.md,
2026-11-29): one agent (`one_agent.py`) takes every turn. The Mac app and the terminal UI,
whose turn (`handle_input`) lived here, were removed on 2026-12-08
(MCP_ONLY.md): the MCP server (`athena_mcp.py`) is the product, and hands this
module to `one_agent._Run` as `pl`. What is left here:

  * `main`, `python pipeline.py`: a sentence saying the terminal UI was
    removed and the MCP server is the product (MCP_ONLY.md);
  * the re-export of the run machinery (`runtime.py`: events, the run,
    sessions), the recipe's runs (`recipe_runs.py`: replay, rewind, undo, edit
    decisions, the fast path) and the research pass `/part` uses
    (`research_pass.py`), so `pipeline.<name>` still reads them, and through
    `_Reexport` assigns them, where they live.

"""

import llm  # noqa: F401 — re-exported: `pipeline.llm` is read by the tests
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
