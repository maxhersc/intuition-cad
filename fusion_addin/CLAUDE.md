# fusion_addin/ — the Fusion 360 bridge

Two add-ins live here:

- **`ai_CAD_action_runner/`** — the **current** one. Executes arbitrary Fusion
  API Python sent by the pipeline and reports state + a render.
- **`ai_CAD/`** — **legacy**, kept only for the old `latest_actions.json`
  protocol. Don't build on it. (`command_variables.py` and `test_fusion_watch.py`
  in the repo root belong to this legacy path.)

## How the bridge works (IPC over files)

The Python side (`llm.py`/`pipeline.py`) and Fusion never call each other
directly. They talk through files in the project root:

| File | Direction | Contents |
|---|---|---|
| `fusion_request.json` | Python → Fusion | `{request_id, type: execute_script\|get_state\|revert, script?, timeline_marker?, param_names?}` |
| `fusion_response.json` | Fusion → Python | `{request_id, status, stdout, error, state, render_updated}` |
| `latest_render.png` | Fusion → Python | viewport screenshot after a script |

The add-in watches for a new `request_id`, runs the work on Fusion's **main
thread** (via a custom event), and writes the response. `handle_execute_script`
re-fetches `design = adsk.fusion.Design.cast(app.activeProduct)` on every request,
so it always targets the active document (no active design → a clear failure).

## THE reload gotcha (read this first)

`install_action_runner_addin.py` **copies** this folder into Fusion's AddIns
directory (`~/Library/Application Support/Autodesk/.../API/AddIns/`). **Fusion
runs the installed copy, not this repo copy.** After editing anything here:

1. `python install_action_runner_addin.py`
2. In Fusion: **Utilities → Add-Ins → Scripts and Add-Ins → Add-Ins → stop &
   re-run** `ai_CAD_action_runner`.

If you skip this, your edit does nothing and the behaviour looks unchanged.

## Script execution model

`execute_user_script` pre-injects the namespace so LLM scripts need no imports:
`adsk`, `app`, `ui`, `design`, `root`, and the unit helpers `mm(v)`, `p3d(x,y,z)`,
`val_mm(v)`, `val_deg(d)`. **Fusion's internal units are centimetres** — the
helpers convert from mm; scripts that skip them get 10× errors.

- Success = the script ran with **no exception**. So a script that only creates
  parameters or a sketch legitimately reports "success" with **0 bodies** — that
  is not a bug. An empty *design* usually means the body-creating step (extrude/
  revolve) itself raised and was reported as a failure; check the step that was
  supposed to make the body, not the bridge.
- On exception, the add-in **rolls back** the timeline/params the script added,
  so the LLM can safely retry just the failed operation.
- The rollback deletes a timeline entry's **`.entity`**, not the
  `TimelineObject` itself — that handle has no `deleteMe()` in this API, and
  calling it made every rollback fail silently, so failed scripts left their
  partial work (usually an empty sketch) behind and each retry added another.

## `revert` — undoing a whole run, not one script

`handle_revert` takes `{timeline_marker, param_names}` (a baseline the GUI
recorded before a design run started) and reuses the *same*
`_rollback_script_changes()` as the per-script failure path — deleting timeline
features past the marker and any user parameter not in the baseline set. It's
what backs "edit an earlier message": the transcript drops that run, so the
geometry it built has to go too. No-ops cleanly when nothing was added since
the baseline, and reports partial failures via the same `rollback` dict.

## Debugging

- `ai_cad_action_runner.log` (project root, gitignored) — the add-in's own log:
  per-request body/sketch counts, script errors, render status.
- `self_correction_logs/{timestamp}/` — the Python side's per-step record
  (scripts sent + responses + renders).
- This module `import adsk` — it **cannot be imported or ruff-linted outside
  Fusion.** Syntax-check with `python -c "import ast; ast.parse(open(...).read())"`.
