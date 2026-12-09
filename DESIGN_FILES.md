# Design files — a design is a file in the project folder

> **2026-12-09:** Only the Mac app and the terminal opened and saved `.athena` files, and both went on 2026-12-08 (`MCP_ONLY.md`, For the owner, item 1). Over MCP a design is `parts/<name>.py` (`ENGINEERING_MCP.md`).

**Status: built 2026-10-27 (MAX-63), in the simple form below.** The first
proposal (2026-10-23) was larger; what it had and why it was dropped is the
last section.

Goal: every design is a real file in the user's project folder. Opening it
rebuilds the design into the kernel so it can be edited, exactly as it was.

Kernel only. Fusion is being removed as a backend (`CAD_BACKEND.md` §11); a
design built in Fusion keeps living in its Fusion document.

## 1. The file

**`<Design name>.athena`: one plain JSON file.** `design_file.py`.

```json
{"format": 1, "id": "…", "name": "Lid plate",
 "brief": "…", "requirements": {…}, "plan": {…, "parameters": […]},
 "materials_plan": {…}, "recipe": [ {"action": …, "args": …, …}, … ]}
```

- **The recipe** is how the part is made: every catalog action that succeeded,
  with its slots, the plan step it built and where the timeline stood before it
  (`pipeline.py`, where entries are appended). Replaying it rebuilds the part.
- **The spec, plan and brief** are what a change reads. The plan holds the
  parameters, with the values the fast path last set (`session.fold_parameters`).
- **The material plan** is there because a replay gives the bodies their
  material again.
- **Not in it**: the conversation (the app keeps it, so a shared file carries
  no chat), the reference photo's path, run state, research. Nothing that names
  a place on this Mac.
- `format` is a number. A file with a higher one is refused with the version it
  needs (`TooNew`), never guessed at; one that is not JSON, has no id or no
  recipe, or holds a field of the wrong type is refused with a sentence.
- **No time in the file** (since 2026-11-10): a project is a git repository
  (`GITHUB.md`), the commit says when, and a time would make every design
  changed on two branches conflict on that line. An older file's `saved` is
  read and ignored.
- **Written atomically**: a temporary file in the same folder, flushed, then
  renamed over the target, so a crash leaves the old file or the new one.

**Names.** `Mug.athena`; a second design called Mug in the same folder is
`Mug 2.athena`. The hidden `.athena/` folder of run papers (`projects.py`)
is unrelated: a folder of that name and files ending `.athena`.

## 2. Save

`design_store.save`. At the end of every turn, in the place the design's state
is saved today: a run, a fast-path edit, a rewind, an amend and an undo all go
through `handle_input`, and `Bridge._run`'s `finally` (the Mac app) and the two
shells in `tui.py` save the file once it returns. `/save` and the bridge's
`save_design` do it on request.

- It goes to the design's file if it has one, else the project folder, else
  `~/Documents/Athena/` (made on first use) for a design in no project.
- It writes nothing when the file already holds exactly this design, so a turn that changed nothing leaves the file, and a synced folder,
  alone. A design with no recipe yet is not saved.
- Refused on Fusion and mid-run.

## 3. Open

`design_store.open_file`; `/open <file>` and the bridge's `open_design`.

1. Read the file.
2. Make a session from it (id, brief, spec, plan, material, recipe).
3. Replay the recipe into a fresh kernel document for the design:
   `pipeline.replay_recipe`, which is `_replay_entries` (the replay the fast
   path and amend use) and then the material. Every action's guard runs again,
   and the history rewind needs is recorded as it goes.
4. Make that session the design's (`pipeline.adopt_session`); the Mac app then
   draws the part.

**If an entry fails to replay**, the answer names the action and its step and
says why (`hole (recipe step 3): …`), and **the file is not touched**: nothing
in `open_file` writes to a file. A design the kernel already holds is not
replayed again when it is selected (`reuse`).

In the Mac app a design is opened from its file when it is selected, once per
launch, only on Intuition CAD's own CAD, and only between runs. The bridge does it on
its one worker, so the app shows the design as busy and is not frozen.

## 4. Several designs open at once

*Built in MAX-62 (2026-10-24).* A request names its design (the front end's
session id). The kernel keeps the four most recently used designs open, one
document each with its own undo history, and saves and closes the least
recently used when a fifth is named (`CAD_BACKEND.md` §10). Opening a file puts
its design in that set.

## 5. Export

*Built in MAX-61.* **File > Export** and `/export` (`exports.py`) write STEP,
STL or 3MF into the project folder beside the design, named after it:
`Mug.step`. On demand only.

## 6. The five questions, answered with the first proposal's own defaults

1. **Designs in no project**: `~/Documents/Athena/`.
2. **The conversation**: not in the file.
3. **Exports**: on demand only.
4. **The extension**: `.athena`.
5. **Existing designs**: no conversion step. A design with a recipe is written
   the first time a turn ends after this version; one without a recipe has none
   to save, as before.

## 7. Tests

`test_design_file` (the file, no kernel); `test_kernel_design_file` (the real
kernel: a plate built by the real builder, saved, the kernel stopped and
started, the file opened, and the part compared with the original by body,
volume, bounding box, faces, holes, parameters and operation log; a rewind on
the reopened design; the comparison shown to fail on a different hole, box,
name and face count; a step that fails to replay named and the file left byte
for byte; the Pi 5 case, 22 entries); `test_design_file_bridge` (the bridge
commands and the terminal's).

Measured: the Pi 5 case reopens in about 6 s on this Mac.

## 8. Not done / not verified

- A file moved, deleted or changed outside the app is reported when opened (a
  file that is not there says so) and nothing more: no "locate", no merge with
  another Mac's newer copy, and renaming a design does not rename its file.
- The `.athena` type is not registered with macOS: no double-click, no Quick Look.
- Crash recovery stays the kernel's autosave in the app's folder; it is not
  compared with the file.
- A hinged box and a gear train were not reopened live.
- A design built in Fusion is not converted: its recipe, if it has one, is
  replayed on the kernel when the file is opened, and says which step fails.

## 9. What the first proposal had, and why it is not here

The first proposal wrote a zip with the saved geometry (`part.FCStd`), a
fingerprint of it (volume, area, box and counts per body, within 0.1 % and
0.01 mm), a thumbnail, and checked every replay against the fingerprint,
falling back to the saved part read-only when they differed, with a conversion
step for every old design. That was built and tested, then removed on request:
it was a second source of truth for a part the recipe already says, it needed
tolerances nobody had measured, a read-only mode in the kernel and in the
pipeline, and a rebuild flow, and the failure it guarded (a recipe that no
longer rebuilds the same part) is rarer than the cost of carrying it. If a
changed action turns out to alter saved designs silently, the check can come
back as a field in this file (a fingerprint of the part) without changing the
format's shape.
