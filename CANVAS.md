# Canvas — design note

> **2026-12-09:** The Mac app this canvas was for was removed on 2026-12-08 (`MCP_ONLY.md`); nothing here is in the product, which is now the local MCP server.

Status: **proposal, no code written.** Open questions at the end.

## What it is

A drawing surface in the Mac app where the user shows what they want instead
of (or as well as) describing it. Two uses, one tool:

- **Sketch** — a blank canvas: outlines, views (top / side / front), rough
  proportions, a few typed labels. It is the visual brief.
- **Annotate** — the same canvas with the part's latest render underneath.
  Marks (circle a face, arrow where a hole goes) locate a change.

The user can keep several canvases per design (e.g. a top and a side view).

## What already exists, and is reused

- `run_pipeline(..., reference_image=)` and `handle_input(..., reference_image=)`
  take **one** image. The Swift side holds it as `Design.attachment`
  (`Model.swift`) and sends it as `"image": path` on the `input` command
  (`gui_bridge.py`, `_run`).
- `filepicker.attach` already does the hard part for any file: sniff magic
  bytes, re-encode through Pillow, downscale to `IMAGE_MAX_EDGE`.
- Consumers of that one image: `requirementsAgent` ("treat it as the primary
  visual description"), `ctx.ref_photo()` for the planner and the design gate,
  the `WANTED` cell of the reviewers' contact sheet, and the lead agent via
  `_lead_design_block`. The photo stays attached across runs.
- `call_vision_model` takes one `image_path`, and degrades to text-only when
  the provider has no vision model.

So a canvas that exports **one PNG into the existing slot** needs no pipeline
change to work at all. Everything below is about making that honest.

## Design

### 1. The canvas is Swift only

A SwiftUI `Canvas` with our own stroke model (pen, line, rectangle, ellipse,
arrow, text label, eraser, undo/redo, clear). No new dependency; the data
model is plain `Codable`, so it unit-tests in `gui/Tests` without a window.
(PencilKit is the alternative; I have not verified it on macOS and would not
pick it without checking.)

Export is a PNG via `ImageRenderer`: white background, black strokes in sketch
mode; in annotate mode the render underneath plus marks in one high-contrast
colour. The document (strokes as JSON) is saved with the design, so a canvas
reopens editable. `Design.attachment` stays a flat PNG path; the strokes file
sits beside it.

### 2. Several canvases → one composite image (recommended), not N images

Your answer was "flattened image only" and "let the user add several". The two
fit together if the **app composes them into one labelled sheet** (a grid with
TOP / SIDE / FRONT captions, each cell at the same scale) before it reaches
Python. That is the same idea as the reviewers' contact sheet, and it means:

- no change to `PipelineContext.reference_image`, `Session.reference_image`
  (a `str` in the session schema), `call_vision_model`, `_photo_origin`, or the
  research stage that fills the same slot;
- one vision call per stage, as today.

The cost: each view is smaller on the sheet. If measurement shows the vision
model cannot read a four-view sheet, true multi-image (`reference_images`
list through session, context and the vision call) is the follow-up, and it is
a real change across five mechanisms, so it earns its own note.

### 3. The pipeline has to be told what kind of image it has

This is the one pipeline change worth making now. Today every image is
described as "a photo the user attached", and `requirementsAgent` is told to
infer shape and proportions from it. That is right for a sketch and **wrong
for an annotated render**: the annotated render is the part as it already
stands, and the marks say where to change it. Read as "the part to make", it
would send the planner to rebuild the existing part.

So the `input` command gains `"image_kind": "photo" | "sketch" | "annotation"`,
and `_photo_origin` (and the lead's design block) says which. A sketch is also
told that **its dimensions are not trustworthy**: hand-drawn proportions are
intent, numbers come from text. Annotation goes to the lead agent, which
already routes changes to `rewind` / `amend`; the kind tells it the marks are
locations, not a new target.

### 4. Numbers

A drawing carries shape, not size. Two mitigations, neither a new mechanism:
a text-label tool so the user can write "40" beside an edge (the vision model
may or may not read it — unmeasured), and a hint under the canvas telling the
user to put the dimensions that matter in the message too. The spec and the
design gate already work from the text brief.

### 5. Face selection (added after the first review)

The user also wants to **click faces on the model** to show what to change.
That is a different kind of input from a drawing: it is *exact*, where a mark
on a render is a guess the vision model has to read. So it is sent as data, not
pixels, and it complements annotate mode rather than replacing it (a selected
face is drawn highlighted on the annotate canvas, and the user can still draw
an arrow or write "make this 5 mm deeper").

What exists: the app's 3D view (`PartView`) is fed `latest_mesh.json`, and the
kernel tessellates **face by face** (`kernel/athena_kernel/mesh.py`,
`body_mesh`), so the triangles already group by face. What does not exist: any
face identity in the mesh, in the state, or in the pipeline. Edits are written
as plan/recipe steps, never as "face 7", so a selection has to reach the lead
agent as **a description it can act on**.

Proposed:

- **Kernel:** `body_mesh` also emits, per face, an id local to this mesh and a
  descriptor: body name, surface kind (plane / cylinder / other), outward
  normal, centroid, area, and bounding box, in mm. The mesh file gains a
  per-triangle face index.
  **Built (kernel half).** Each body in `latest_mesh.json` now has `faces`:
  one entry per face of the solid, in `Shape.Faces` order, with `kind`
  (plane / cylinder / cone / sphere / torus / other), `area_mm2`, `centroid_mm`,
  `bbox_mm`, and the run of triangles that is that face's (`first_triangle`,
  `triangle_count`, contiguous and in order, so triangle -> face is a range
  lookup). A plane has a `normal`; a cylinder, cone or sphere has `axis`,
  `axis_point_mm`, `radius_mm` where it has one, and `concave` (true for a
  hole). A curved face has no normal: it has a different one at every point.
  The id is the entry's place in its body's list and means something only for
  the mesh it came from. Tested on the two-hole plate, whose holes agree on
  everything but position (`tests/test_kernel_faces.py`).
- **App:** a click hit-tests the triangle, maps it to its face, highlights the
  whole face, and adds it to a selection (shift-click for more). The selection
  is cleared when the mesh changes, because ids are only valid for the mesh
  they came from.
  **Built (app half).** The part card has a *Select faces* toggle (shown only
  on the latest part, and only when the mesh lists faces). While it is on, a
  click that does not move hit-tests the mesh, and the face under it is drawn
  in an orange overlay lifted off the body; shift-click adds or removes; a click
  on nothing clears. Dragging still turns the part. A card lists each picked
  face in words ("Hole Ø8 mm at (25, 0, 1.5)"). The selection belongs to the
  mesh file it was made on and is dropped when a new mesh arrives, so a number
  never means a different face than the one clicked. Checked on the real kernel
  bracket: of two identical holes exactly one lights.
  **Built (pipeline half).** The app sends the picked faces with the message
  as `"selection"`: the descriptors themselves, in the kernel's field names,
  only for a pick made on the latest mesh. `handle_input` rebuilds them with
  `faces.normalize` (a whitelist, at most 12, never raises) onto the session,
  replacing whatever the previous turn picked. The lead's prompt gains a
  `FACES THE USER SELECTED` section on a turn that has one (and nothing, not
  even a heading, on one that has not), one clipped line per face, eight at
  most, with its own budget so the design block's is untouched. The lead is told
  the faces say WHICH feature, the words say what to do, and to ask one question
  when the faces fit no action. The user's own bubble shows what was sent.
  **What was measured, and it is not good news (2026-10-16).** The finished
  bracket's session, one of its two identical holes picked, the message "make
  this hole 10 mm", the real lead model, three prompt variants, 12 calls each
  (four scenarios x three samples), with the runs stubbed:
  no paragraph about selections / the first wording / a firmer one chose
  `rewind` 0 / 0 / 0 times, `start_design` (a NEW design, wrong) 2 / 5 / 6 times,
  and asked a question 0 / 1 / 2 times. The lead saw the faces block every time;
  it did not carry which hole was meant into its instruction ("the hole
  diameter", for both). So the prompt paragraph was removed: it did not help
  and may have hurt. Then the stage that makes the change was probed directly
  (requirements, 3 samples with the faces in the user's words and 3 without):
  identical both ways, one `hole` feature at 10 mm covering both positions.
  **So today a pick reaches the lead and the stages, and is shown to the user,
  but is not shown to make a change affect only the picked feature.** The cause
  is in the system, not the wording: the bracket's two holes are ONE action
  with ONE diameter (`hole` with a second centre), so "this one" has nothing to
  attach to. What would work is deterministic and not yet built: match a picked
  face to the recipe action that made it by geometry (the action's own
  position and size against the face's), show the lead that action as "made the
  face you picked", and let `rewind` split an action that made several. The
  faces already travel in the user's words (`pipeline._words_with_faces`) so
  every stage can read them.
  **Built: the deterministic route (2026-10-16).** `face_origin.py` predicts the
  faces each recipe action makes from its own position and size slots (`hole`
  including every `more_centers_mm` centre, `extrude_rectangle` as a block, as a
  `cut`'s walls and its rounded corners, `cut_pocket` floor and walls,
  `fillet_edges`, `chamfer_edges`) and claims a picked face only on an exact
  match of kind, direction, position and size; a face no action claims, or two
  could have made, is never called "made by" either. The lead's FACES block and
  the `recipe` tool now end each line with "action 2 [hole] made this face (the
  Ø8 hole at (25, 0)); that one action made 2 like it ... unless it is split",
  and `rewind` gained `{"change": "split", "entry", "centre", "set"}`, which
  makes one centre of a multi-centre hole a hole of its own (REWIND.md section
  9). Real-kernel test: all 21 faces of a four-action part are each claimed by
  exactly one action, and picking one bore, splitting it to Ø10 and replaying
  leaves the other at Ø8. **Re-measured on the same question** with the real lead
  (`tests/probe_pick_lead.py`: the finished L-bracket, one of two Ø8 holes
  picked, "make this hole 10 mm", 8 samples each, rewinds run for real and the
  part read back from the kernel). Before (commit 4665976): the part ended with
  only the picked hole at Ø10 in **1 of 8** (after six rewind attempts, 204 s);
  **both** holes Ø10 in **6 of 8**; a stubbed `replan` that changed nothing in
  1. After: only the picked hole Ø10 in **8 of 8**, every one by a `split`, 25-59 s,
  one of them via `amend` first. The after arm bundles three things (the origin
  lines, the split in the protocol, the split itself) and they were not ablated
  separately, so this does not say which one the lead needed; the before arm
  had no split to write at all. One bracket, one message, the picked hole
  alternating sides, 8 samples: enough to show the difference, not a rate.
  **Built: the edit itself, without the lead (MAX-50, 2026-10-27).** A picked
  face whose instruction is a number on the action that made it never needs the
  lead's 60-1000 s: `face_edit.py` places every picked face with `face_origin`
  (all of them, exactly, or the lead gets the turn as before), reads the words
  with a closed grammar (a size "by" or "to" a number, a hole "by" or "to" a
  position; a word it does not know, like "the port", is ambiguous), and applies
  the result as `rewind` changes, a split for one of several holes. Served
  faces: a hole's size and place, a block's top, bottom and sides (the face
  moves, the opposite stays), a pocket's floor depth, a fillet's radius, a
  chamfer's distance. Ambiguous words get one model call that only names
  numbers on the actions the faces name, validated by the harness, then a
  question through the pause. On the real kernel a no-model turn (pick, place,
  replay, record) took 1.0-1.2 s on a 3-entry part.
- **Bridge:** `input` gains `"selection": [descriptor, ...]`, the descriptors
  themselves, not ids, so nothing in Python has to look a face up.
- **Pipeline:** the lead's design block gets a `FACES THE USER SELECTED`
  section that says each face in words and numbers ("the flat top of 'Case':
  normal +Z, z = 40.0, 85 × 54 mm, centred at 0, 0"), and says that the
  user's message says what to do with them. The lead already chooses
  `rewind` / `amend`; the selection is evidence for choosing the step and its
  numbers, not a new entry point.
- **Scope:** kernel backend only at first. Fusion's mesh comes from the add-in,
  which is a separate install to change; the selection controls are hidden when
  the mesh carries no face data.

The risk is a face whose description is ambiguous (two identical flat faces
on a symmetric part). The descriptor carries position, so the lead can tell
them apart; the test is a symmetric part, not a one-off bracket.

## Risks, said plainly

**Measured 2026-10-15** (first answer to the vision risk below, and only that):
`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` was shown six pictures made by
the app's own canvas code, with the pipeline's own wording for each kind:
four sketches (a two-view bracket sheet, a mug, a box with a lid and a USB-C
opening, a disc with a hole and a slot) and two marked-up renders of a real
tray. One sample each, one scorer (me, against what I drew). It named the part
in all six; counted the holes and the slot; read every written word and number
verbatim, including "dia 80, 95 tall", "85 x 54 x 30", "USB-C" and the TOP /
SIDE captions; said nothing was written on the disc that had no text; and for
both marked renders read the red text and said where the marks pointed
("corner notch on the raised edge", "centre of the tray's flat bottom"). It
was coarse on place ("corner" for what I drew on the end wall) and called the
L-bracket's side view a plate's thickness. **Not covered:** hand-drawn strokes
(these are ruled and clean; a trackpad scribble is harder), more than one run,
and whether the planner builds the right part from what the model says. Two of
the six first got a 503 from the free gateway (16/16 workers busy) when sent in
parallel and answered when sent singly.


- **The vision model has never been benchmarked on a real render** (CLAUDE.md,
  "The vision model was never benchmarked"), and hand sketches are harder
  again. Before building the UI, run a handful of real sketches through
  `model_bench.py --vision`; if the model cannot tell a bracket from a box,
  the canvas ships a feature that looks like it works.
- **A provider with no vision model.** The canvas would silently do nothing.
  The app must say so on the canvas, not only in a transcript note.
- A cancelled canvas must change nothing (the file-dialog rule in the notes):
  closing without saving never drops an existing attachment.

## First live run (2026-10-15), and what it changed

Driven through the real `gui_bridge.py` on the kernel backend, with the
two-view bracket sketch sent as `image_kind: "sketch"` and the message "80 mm
long, 40 mm wide, 3 mm sheet" — holes and leg height left to the sketch.

- **It did not finish.** The second geometryAgent call timed out on the free
  gateway after 15 minutes (the first took about 4.5), so there is no part to
  judge. That is the gateway, not the canvas.
- **The plumbing held:** the kind reached the session, the lead rewrote the
  brief as "based on the user's sketch", and the spec took the L-profile.
- **The first wording lost the holes.** The spec's `features` was empty and the
  planner invented one M3 hole in the wrong leg. Cause: the sketch wording had
  replaced the photo's "primary visual description… infer its features" with
  something weaker. It now says to take the outline and every drawn feature
  (counting holes, slots and openings) and that none may be left out, while
  still reading the drawing as intent rather than measurement.
- **After that, 2 of 3 requirements samples carried both holes**, but with
  positions wrong (y = 0 instead of centred) and a guessed diameter, and one
  sample asked questions past the round limit. So a sketch gets the *features*
  across; it does not yet get their *places* across. Say positions in words, or
  expect a question.
- The run's first note called the sketch "the attached reference photo"; it now
  names what it is.

**Second run, same sketch, hole positions and leg height now in the message.**
It finished in 29 minutes (a build, one self-corrected rewind, accepted). The
part is one L-bracket: an 80 x 40 x 3 base, a 3 x 40 x 40 leg joined at one
end, two 8 mm holes on the centre line at +-25 mm (15 mm in from each end),
13.71 cm3, which matches the arithmetic for those solids to within the
0.5 mm fillets. Read against the sketch and the message, the form and the
holes are right. What it does NOT show: the sketch carrying content, because
this time the words carried the holes and the leg. Also seen: the material came
back as PETG for "3 mm sheet" (the word is ambiguous, and unrelated to the
canvas), and both reviews ran "from state only" because the free-tier vision
call failed, so the pipeline never compared the build to the sketch itself;
that comparison above is mine.

Still unverified: the sketch alone producing a correct part, and a run from a
marked-up render.

## Commits, in the order I would do them

1. Python: `image_kind` through `gui_bridge` → `handle_input` →
   `_photo_origin` / `_lead_design_block`, defaulting to `photo` so nothing
   existing changes. Tests: a sketch and an annotation each get the wording
   that is true of them; the default is unchanged.
2. Swift: canvas data model + PNG export + composite sheet, with unit tests.
3. Swift: the canvas view and its entry points (composer button next to
   attach; "Mark up" on a part card for annotate mode). Verified in the app.
4. ~~Persistence of the stroke document~~ — came with commit 3, since `Design`
   is `Codable` and holds the strokes (`canvases`, optional so older saves open).
5. Notice when the provider has no vision: on the canvas, and under the message
   whose picture was never looked at.
6. Face selection: kernel emits face ids and descriptors (with a test on a
   symmetric part), then the app picks and highlights, then `selection` through
   the bridge into the lead's design block. Its own commits after the canvas.

Verification I can do: Swift tests, the Python suite, `--demo` with an
attached canvas. Verification I cannot do from here without you: a **live run
from a real sketch** (kernel backend, per the test-live-before-commit rule) and
the vision bench on real drawings.

## Open questions

1. Is annotate mode worth including in the first cut, or sketch first and
   annotate as a second PR? It is where the `image_kind` risk lives, but it is
   also the part that makes edits much easier to describe.
2. Input is trackpad or mouse on the Mac. Is that acceptable, or is
   iPad/Pencil sketching (which would be a different app) the real goal?
3. Composite sheet (recommended) or true multi-image from the start?
