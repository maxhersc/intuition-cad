# Managing a project: removing bodies, versions, and every part together

Written 2026-11-13. The owner: "It can be hard to manage projects, it needs to
be more complete. Things like removing parts, generating multiple versions or
parts in a single session, seeing multiple parts from multiple sessions
together."

## What a project was

A project is a folder. A design is one conversation (one session id, one
`.athena` file, one kernel document) inside it, and its part may hold several
bodies. Before this change the app could make, rename and delete a design and
nothing else: a body could only be removed by asking the lead, a design could
not be copied, and the only part on screen was the selected design's.

## The three pieces

Each piece is built on a mechanism that already exists, so none of them is a
second way of doing something.

### 1. Removing a body is a hand edit

Right-click a body on the part, **Remove "Name"**. It is the fifth hand edit
(`hand_edit.remove`): a `delete_bodies` entry ADDED after the last recipe entry,
exactly as `move` and `rotate` add a `transform`. So it is replayed with no
model, recorded by `edit_record` (Accept, Reject, Undo in the chat), saved to
the `.athena` file and committed like every other change. Refused, with nothing
touched: a body that does not exist, and the ONLY body (a design with no body
cannot be rebuilt from its file; delete the design instead).

Why not drop the actions that made the body: they may also have cut or joined
other bodies, and working that out is a guess. Deleting at the end is exact and
undoable. The lead can still rewrite the recipe with a `rewind` when the user
wants the body never made.

### 2. A version is a sibling design

**New Version** (the design's menu in the sidebar, and File > New Version, ⌘D)
copies the design as it stands into a new design in the same project, named
`<name> v2` (then v3...). It carries the brief, spec, plan, material plan and
recipe (a new `.athena` file with its own id, `design_store.duplicate`), and
in the app the lead's history, the parameters and the latest part, so the
conversation continues in the copy and its part shows at once. Nothing is
replayed until the copy is opened, as for any design whose file exists; the
original is not touched.

From the chat, the lead has a cheap tool `version {"name"}`: it keeps the part
AS IT STANDS NOW as a new sibling design and the turn goes on, so "keep this
one and try a 3 mm wall" is a `version` then a `rewind` in one turn. The bridge
announces it (`design_versioned`) and the app adds the row.

Why siblings and not versions inside one design: a version that is its own
design is opened, exported, committed, compared in git, deleted and drawn in
the overview by everything that already exists. Versions inside one design
would need each of those taught a second axis.

### 3. Every part in the project together

**Show All Parts** (a project's menu in the sidebar, View > All Parts, ⇧⌘A)
fills the window, like Git, with one 3-D view of the latest part of every
design in the project. Two arrangements:

- **Side by side**: each design's part is moved so it stands on z = 0, centred
  on its own box, in a row with a gap, so versions are compared at one scale.
- **Assembled**: every part where its own coordinates put it, for designs
  that are pieces of one thing (a case and its lid).

Each design has its own colour, with a legend that also hides or shows it;
double-clicking a part opens its design. It reads the meshes the app already
keeps for each design (no kernel, no bridge), so a design whose part was never
built is listed as having none.

## Not built

- Moving a design to another project.
- Several versions in ONE lead turn from a single request ("make three"): each
  `rewind` still ends the turn, so the lead keeps one version per turn.
- Placing parts relative to each other in the overview (it shows; it does not
  edit).
