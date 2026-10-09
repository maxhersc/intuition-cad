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
| `fusion_request.json` | Python → Fusion | `{request_id, type: execute_script\|get_state\|revert, script?, render?, timeline_marker?, param_names?, design_name?}` |
| `fusion_response.json` | Fusion → Python | `{request_id, status, stdout, error, state, render_updated}` |
| `latest_render.png` | Fusion → Python | ISO viewport screenshot after a script |
| `latest_render_{front,right,top}.png` | Fusion → Python | orthographic views from the same `save_render()` |

### Testing an add-in change WITHOUT installing it

The reload gotcha above means a change cannot be exercised by copying files —
Fusion keeps the old module loaded until it is stopped and re-run from the UI,
and there is no scripting path to that. But the helpers here are pure functions,
so lift their source out of this file and send it as a preamble to a script
through the *running* (old) add-in. That runs the NEW code against live Fusion
geometry with nothing installed. Build in
`app.documents.add(...)` and `close(False)` so the user's design is untouched.

Verified that way on 2026-07-26, with the shipped implementations lifted verbatim:

```
Cylinder  profiles=1 zmin=0.0 zmax=100.0 foot=2827.43   # right way up, real base
Cone      profiles=1 zmin=0.0 zmax=100.0 foot=0.0       # apex down, no base
OPEN: explains closure                                   # profile_of, not an index error
ENUM front=True bogus=True                               # _enum resolves and degrades
IS_PLANAR found 2 planar faces on the cylinder           # _is_planar
```

### Verified against live Fusion, 2026-07-26

A read-only probe through the bridge (attribute introspection only — `hasattr`
and `print`, creating no geometry), against Fusion build `42b8d7cb…`:

| member | present |
|---|---|
| `VisualStyles.ShadedWithVisibleEdgesOnlyVisualStyle` | yes |
| `VisualStyles.ShadedWithEdgesVisualStyle` | **no** — the 41 logged failures were real |
| `ViewOrientations.{Front,Right,Top,IsoTopRight,IsoTopLeft}ViewOrientation` | all yes |
| `SurfaceTypes.PlaneSurfaceType`, `Plane.cast`, `Plane.classType` | all yes |

So the contact sheet's ortho views and `base_footprint_mm2`'s planarity check
both rest on members that exist here. Re-probe rather than assume after a Fusion
update; the `_enum` fallbacks stay as insurance, not because a name is suspect.

**`_base_span_mm` has NOT been run against live Fusion.** It is the newer half
of the stance measurement — how far apart the feet are, which is what separates
a deliberate foot ring from a spike where the area alone cannot (see **Stance
was measured as an AREA** in the root `CLAUDE.md`). What it reads is
`face.boundingBox.minPoint.x/.y` on the faces `_is_planar` already selects, so
it touches only members proven in the table above and adds no new API surface —
but the function itself has never executed here. Run `fusion_selftest.py` with
Fusion open before quoting a span from a real build.

**adsk enum member names are not stable across Fusion builds.** This add-in's
own log carries 41 failures of `VisualStyles has no attribute
'ShadedWithEdgesVisualStyle'` and 58 of `has no attribute 'deleteMe'` — both
since fixed, but they establish the pattern. So `save_render` resolves every
enum member through `_enum(holder, *names)`, which returns the first that
exists or None, and each view is saved in **its own `try`**: they previously
shared one, so a single unknown `ViewOrientations` member took all three ortho
views down together and the contact sheet silently never assembled. Add a
hardcoded `adsk.*` enum member here only through `_enum`.

`save_render()` saves the three ortho views *before* the ISO one, so the
viewport is left on ISO the way the user expects. The ortho pass is best-effort
and wrapped in its own `try` — a failure there logs and moves on rather than
costing you the primary render. The Python side stitches whatever it finds into
a contact sheet (`llm.build_review_sheet`) and falls back to the lone ISO image,
so an **older installed add-in still works** — it just gets the single view.

**`render: false` skips the render after a successful script.** A batch of
catalog actions sends it on every action but the last (`llm.no_render`): the
four camera moves cost ~7 s per script, and every render but the last one in
a batch was overwritten before anything read it. Absent means render, so an
older client is unaffected; an older add-in ignores the field and renders.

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
   re-run** `Athena Action Runner` (the panel lists the manifest's display name;
   the directory is still `ai_CAD_action_runner` — see the rename note in the
   root `CLAUDE.md`).

If you skip this, your edit does nothing and the behaviour looks unchanged.

## Script execution model

`execute_user_script` pre-injects the namespace so LLM scripts need no imports:
`adsk`, `app`, `ui`, `design`, `root`, the unit helpers `mm(v)`, `p3d(x,y,z)`,
`val_mm(v)`, `val_deg(d)`, and the sketch helpers `poly()` / `profile_of()`.
**Fusion's internal units are centimetres** — the helpers convert from mm;
scripts that skip them get 10× errors.

`poly(sketch, points)` and `profile_of(sketch)` exist because of one specific,
repeated failure: a profile drawn as independent `addByTwoPoints` calls left a
gap, `profiles.count` stayed 0, and the revolve died with `RuntimeError: 3 :
Bad index parameter`. That message names neither the sketch nor the real cause,
so the agent "fixed" it by adding a line corner-to-corner — which *does* close a
loop, just the wrong one, and revolved a mug profile into a cone. `poly` chains
consecutive points and wraps to the first so an open loop is impossible;
`profile_of` replaces the index error with one that says the loop isn't closed
and explicitly warns against the corner-to-corner "fix".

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

## Nobody is looking at Fusion during a run

During a run the user is in the terminal and Fusion's window is usually on
another Space. Two things follow, and both used to end runs on the 90 s bridge
timeout (`llm.RESPONSE_TIMEOUT_SECONDS`). See **Nobody is looking at Fusion
during a run** in the root `CLAUDE.md` for the measurements.

- **macOS throttles it.** Off-Space, Fusion's process sits at scheduling
  priority 4 (the background band) and every operation costs about six times
  the CPU. `HandleRequestEventHandler.notify` holds an `NSProcessInfo`
  activity (`begin_full_speed` / `end_full_speed`, ctypes into the
  Objective-C runtime, since Fusion bundles no PyObjC) from pickup until the
  response is written. It is released in a `finally`, and it does nothing off
  macOS or wherever the runtime cannot be reached.
- **A modal dialog blocks it until somebody clicks.** A script calling
  `ui.messageBox` (Fusion's sample template does, in its `except`) would stop
  the main thread with nobody there to click OK. `execute_user_script`
  replaces `adsk.core.UserInterface.messageBox` for the length of each script,
  so the text goes to stdout with a `[messageBox not shown: ...]` prefix, and
  puts the original back in a `finally`. Replacing the class attribute is what
  covers `ui`, `app.userInterface` and `Application.get().userInterface` alike.

## `revert` — undoing a whole run, not one script

`handle_revert` takes `{timeline_marker, param_names, design_name}` (a baseline
the GUI recorded before a design run started) and reuses the *same*
`_rollback_script_changes()` as the per-script failure path — deleting timeline
features past the marker and any user parameter not in the baseline set. It's
what backs "edit an earlier message": the transcript drops that run, so the
geometry it built has to go too. No-ops cleanly when nothing was added since
the baseline, and reports partial failures via the same `rollback` dict.

**It refuses a document it was not recorded in.** `timeline_marker` is only an
index, so run against another design it deletes whatever sits past that index —
work this system never made. Open a design, build something, switch documents,
then edit that earlier message, and without the guard the revert fires on the
newly active one. `_revert_document_mismatch()` compares the baseline's
`design_name` to the active design and rejects a mismatch without touching
anything. Requests with no `design_name` (a client older than the check) pass
through and are logged rather than silently trusted.

## Debugging

- `ai_cad_action_runner.log` (project root, gitignored) — the add-in's own log:
  per-request body/sketch counts, script errors, render status.
- `self_correction_logs/{timestamp}/` — the Python side's per-step record
  (scripts sent + responses + renders).
- This module `import adsk` — it **cannot be imported or ruff-linted outside
  Fusion.** Syntax-check with `python -c "import ast; ast.parse(open(...).read())"`.
