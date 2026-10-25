# Design files — a design is a file in the project folder

**Status: proposal, 2026-10-23. Nothing is built.** Written to be reviewed
and answered (section 10) before any code.

Goal: every design is a real file in the user's project folder. Opening a
design rebuilds it into the kernel so it can be edited, exactly as it was
when it was saved. A part can be exported to STEP, STL or 3MF from the app.

Kernel only. Fusion is being removed as a backend (`CAD_BACKEND.md` §11,
PR #347); a design built in Fusion keeps living in its Fusion document.

## 1. What happens today

Read from the code on 2026-10-23.

| What | Where | Kept? |
|---|---|---|
| The design list: name, status, parameters, conversation | `~/Library/Application Support/Athena/designs.json` | Yes |
| A picture and a display mesh per design | `~/Library/Application Support/Athena/renders/` | Yes, for drawing only |
| The design's state: brief, spec, plan, **recipe** | `self_correction_logs/sessions/<id>.json` and each run's `context.json` (`session.py`) | Yes, in the checkout the app runs from |
| Each run's request, summary, plan and render | `<project>/.athena/<run id> <request>/` (`projects.py`) | Yes, when the design is in a project |
| **The part's geometry** | the kernel's autosave, `$TMPDIR/athena-kernel-<pid>/design.FCStd` (`kernel_client.shared`) | **No.** One file per process, overwritten by the next design |

So:

- **No design is a file.** Nothing writes a FreeCAD file for a design.
  The kernel can export STEP, STL and 3MF (`handle_export` in
  `kernel/athena_kernel/server.py`). *Since MAX-61 (after this was
  written), File > Export and `/export` call it through `exports.py`; see
  section 6.*
- **The kernel holds one design at a time.** Switch to another design in the
  sidebar and the part in the kernel is still the last one built.
  `pipeline.sync_session` reads it as `FOREIGN` and refuses to rebuild over
  it. That was right for Fusion, where each design had its own document, and
  is wrong on the kernel, where there is only one.
- **A design survives only as its recipe.** `session.recipe` is every
  catalog action that succeeded, with its slots, the plan step it built and
  where the timeline stood before it (`pipeline.py`, where entries are
  appended). On the pipeline path that is every change to the geometry,
  because the builder is actions-only. Replaying it rebuilds the part; the
  rewind live-test method already does this by hand.

## 2. The design

**A design is one file, `<Design name>.athena`, in the project folder.** It
is the source of truth for the part. The app's `designs.json` points at it;
the logs keep their records of each run as now.

**Saving writes two things into it**: the recipe, which is how the part is
made and what every edit changes; and the geometry as last built, which is
what the part is. **Opening replays the recipe** into a fresh kernel
document, which rebuilds the history rewind and the fast path need, then
**checks the result against the saved geometry**. If they match, the design
is live and editable. If not, the user sees the saved part and is told it no
longer rebuilds the same way (section 5).

Why both, and not one:

| Only the recipe | Only the geometry (`.FCStd`) | Both |
|---|---|---|
| Small, editable, diffable | Exact, opens instantly | Exact and editable |
| A change to an action between versions silently gives a different part, and nothing can tell | Cannot be edited: the kernel's undo history is in memory only (`model._HISTORY`), so an opened file has one snapshot and rewind has nowhere to go back to | The saved geometry is the check that the replay is the same part |
| Lost if one entry no longer replays | No fast path, no rewind, no amend | Falls back to the saved part, read-only, with the reason |

This is your "runs the recipe again so it rebuilds it in an active state",
with the saved geometry as the guard that keeps it honest.

## 3. The file

One zip archive, the way `.FCStd` is one, so it moves, syncs and emails as a
single file. Written atomically (a temporary file in the same folder, then a
rename, as `session._atomic_write` does), so a crash leaves the old file or
the new one, never half of either.

| Entry | What it holds |
|---|---|
| `manifest.json` | Format version; Athena and kernel versions (FreeCAD 1.1.4 today); the design's id (the app's design and session id); name; created and saved times; units (mm) |
| `design.json` | The session's design state from `session.DesignSession`: brief, spec, plan, recipe, parameters, research with its sources, notes. **Not the conversation**: it stays in the app, so a file someone shares does not carry the chat |
| `part.FCStd` | The kernel document as last built: bodies, parts, joints, parameters, the operation log (all in the kernel's one meta object, `model.py`) |
| `fingerprint.json` | Per body: volume, surface area, bounding box, face, edge and solid counts, read with `model.bbox`; the joints. What a replay is checked against |
| `thumbnail.png` | The last render, for the sidebar and, later, Finder's Quick Look |

Next to the hidden `.athena/` folder of run papers (`projects.py`), which
stays as it is: the design file is what the user keeps; the run papers are
the app's working notes. Same word, different things: a folder named
`.athena` and files ending `.athena`. If that reads badly, the extension can
be changed before anything ships (section 10).

**Names.** `Mug.athena`; a second design called Mug in the same folder is
`Mug 2.athena`. Renaming a design in the app renames its file. A design not
yet named is saved as `Untitled.athena` and renamed with it.

## 4. When it is saved

**At the end of every turn that changed the part**: a run, a fast-path edit,
a rewind, an amend, an undo. That is when the user sees a finished result,
and the kernel is between transactions, so the document is whole. Not after
every operation: a file in a synced folder (iCloud, Dropbox) rewritten
dozens of times a minute is a conflict waiting to happen. In the editor
(`FRONTIER.md` §6.10) this becomes "on every accepted change".

Crash recovery stays where it is: the kernel's own autosave after every
successful script, in the app's folder, not the user's. After a crash the
design reopens from that autosave if it is newer than the file, and says so.

A turn that changed nothing (a question, a chat) writes nothing.

## 5. When it is opened

Opening happens when the user selects a design in the sidebar and the
kernel does not already hold it, or opens a `.athena` file.

1. **Show it at once.** The thumbnail and, as soon as the kernel loads it,
   `part.FCStd`'s mesh. The user can look and turn the part straight away.
2. **Rebuild it for editing.** In a new kernel document, replay the recipe
   with `_replay_entries`, the replay the fast path and amend already use.
   Every action's guard runs again, and the history rewind needs is
   recorded as it goes.
3. **Check it.** Compare the replayed part with `fingerprint.json`: every
   body present, volumes and areas within 0.1 %, bounding boxes within
   0.01 mm, the same face, edge and solid counts, the same joints.
4. **Then:**
   - **Match**: the replayed document becomes the design. Editing is
     available. This is the ordinary case.
   - **Mismatch, or an entry no longer replays** (an action changed or was
     removed): keep `part.FCStd` open, read-only, and say exactly which body
     differs and by how much, or which entry failed and why. The user can
     **rebuild from the recipe** (accepting the new part, shown as a diff
     first) or **keep the saved part** and export it as it is. Never replace
     a saved part with a different one silently.

Until step 4, a request that edits the part waits, with a line saying the
design is being prepared. A question about the part does not wait: the
saved geometry answers it.

**Cost.** CAD_BACKEND.md §10 measured tens of milliseconds per step for a
mug and 5 to 17 seconds for a gear train with double gears. A typical design
should be editable within a few seconds of opening. Recipes are short: of
the 73 saved sessions on 2026-10-23, 39 have a recipe, and the longest
is 22 entries (the Pi 5 case), so the replay is short too except for
gear trains, which are slow per operation (section 9).

### Several designs open at once

*Built in MAX-62 (2026-10-24), ahead of the file: see `CAD_BACKEND.md` §10.
The kernel names documents by design id, keeps four open, saves and closes
the least recently used into the support folder, and reopens it with its
undo history. The `.athena` file and the replay on open are still to build.*

The kernel is one FreeCAD process, and FreeCAD holds several documents.
Keep the **most recently used designs open** (four, to start), one document
each, every one with its own undo history, and make the selected one active.
Switching between them is then instant, with no replay. The least recently
used is saved and closed when a fifth is opened.

That ends the `FOREIGN` problem on the kernel: the part in the kernel is
always the selected design's, because the selection activates its document.
The `FOREIGN` verdict stays for what it was made for, a document Athena did
not build.

## 6. Export

**File > Export** in the app and `/export` in the terminal write STEP, STL
or 3MF through the kernel's `handle_export`, into the project folder beside
the design file, named after it: `Mug.step`. The default format is a
setting; STL and 3MF for printing, STEP for other CAD.

*Built in MAX-61, ahead of the design file.* With no `.athena` file yet,
the export goes where that file will live: the project folder, or a save
panel in the app for a design in no project, or the working directory in
the terminal. Until a design reopens from its file, the kernel may hold
another design's part, so an export is refused unless the part in the
kernel is this design's (`session.compare` against its snapshot), and the
way to export an earlier design is to send it a message, which rebuilds it.
The default format is STEP and not yet a setting.

On demand only, to start. Whether exports should also be kept current on
every save is a question (section 10): it is convenient, and it puts files
in the user's folder they did not ask for.

## 7. Files the app did not write

- **Moved or deleted** outside the app: the design shows as missing, as a
  project folder does (`Project.exists`), and offers to locate it.
- **Changed outside the app** (another Mac through a synced folder): on
  opening, a file saved later than the app's last save wins. If both
  changed, the app's version is saved as `Mug (conflict).athena` beside it
  and the user chooses.
- **Opened by double-click** in Finder: registering the `.athena` type with
  macOS so this opens the app. Later, its own step (section 8).
- **From a newer Athena**: a format version the app does not know is
  refused with the version it needs, never guessed at.

## 8. Order of work

Each step its own commit or PR, suite green per commit, every new guard
broken on purpose, and a live check on the kernel before commit.

1. **The file format, with no kernel**: a `design_file.py` that packs and
   unpacks the archive, validates the manifest, writes atomically, and
   computes and compares fingerprints from a state dict. Pure functions,
   like `projects.py`. Tests for round-trips, a corrupt archive, an unknown
   version and an interrupted write.
2. **Several documents in the kernel**: open, activate, save and close by
   design id, each with its own history; `kernel_client` and the server
   learn which document a request is for. Tests on the real kernel
   (`test_kernel`'s harness).
3. **Save**: at the end of every turn that changed the part, into the
   project folder; the app's design records the path.
4. **Open**: show, replay, check, then live or read-only (section 5). Tests:
   save then open gives a matching fingerprint and a working rewind; an
   action changed on purpose gives a mismatch and a read-only part, not a
   silent rebuild.
5. **Export**, in the app and the terminal.
6. **The app's handling of files it did not write** (section 7), and
   renaming.
7. **Existing designs**: for each design in a project whose session has a
   recipe, replay it once and write its file, reporting the ones that did
   not rebuild.
8. **Finder**: the `.athena` type, double-click to open, Quick Look from the
   thumbnail.

Step 3 needs a decision on designs that are in no project (section 10).

## 9. How it is tested

- **The suite**: everything in section 8's steps, on the real kernel where a
  kernel is involved. Every mismatch check is broken on purpose (a tolerance
  widened, a count skipped) to see its test fail.
- **Live**, per design family the ledger has: build, save, quit the app,
  reopen, check the fingerprint matches and a rewind edit works. The Pi 5
  case first (the longest recipe, 22 entries), then a mug, a hinged box and a gear
  train (the slowest replay).
- **Measured**: time to show and time to editable, per design, on open.
  Recorded, then given a budget.

## 10. Open questions for you

1. **Designs in no project.** Save them to a default folder
   (`~/Documents/Athena/`, made on first use), or keep them in the app's own
   folder until they are moved into a project?
2. **The conversation.** Leave it out of the file, as proposed, so a shared
   file carries no chat; or include it, so a design opened on another Mac
   continues the same conversation?
3. **Exports.** On demand only, or kept current on every save?
4. **The extension.** `.athena`, beside the hidden `.athena/` run folder, or
   something else?
5. **Existing designs** (section 8, step 7): convert the ones in projects
   automatically on first launch, or only when each is opened?

## 11. Not verified

- How long a replay takes on open for the longest recipes. The figures in
  section 5 are per operation, from CAD_BACKEND.md §10, not per design.
- Whether every design's recipe replays to the same part today. The
  rewind live tests replayed real recipes on the kernel; nobody has replayed
  all 39 saved recipes and compared. Some of those sessions were built in
  Fusion and may not replay on the kernel at all.
- Whether FreeCAD holding four documents at once is fast and stable
  enough. The kernel has only ever held one.
- That `part.FCStd` reopens with its parameters and operation log intact.
  The meta object is saved in the document by design (`model.py`), and
  `handle_open_document` reads it, but no test saves and reopens a design
  and compares.
- The fingerprint tolerances (0.1 % and 0.01 mm) are proposals, not
  measurements of how much a faithful replay varies.
