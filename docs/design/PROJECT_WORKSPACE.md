# The project as the workspace

> **2026-12-09:** Step 6 (part windows) will not be built as drawn: the Mac app went on 2026-12-08 (`MCP_ONLY.md`). Components stay (`component` over MCP); the shelf, boards and `start_chat` went with the app.

Status: **steps 1 to 5 built 2026-11-20; step 6 (part windows) not built,
waiting on the owner's UX.** No live model run has exercised any of it: the
tests script the model. Written 2026-11-20 from a conversation with the owner; every "decided" below is the owner's own word in
that conversation, every "proposed" is mine and open. Read it, change it, then
the PRs at the end are cut in order. (Boards got a small first step on this
branch, see "What already exists" for what is superseded.)

## The idea in one paragraph

A design is a chat, and every chat lives in a project. Today most of what a
chat makes dies with the chat: its board, its part, its notes. The project
should hold what the chats share: **boards**, **parts** (including components
the user *uses* rather than makes: a screw, an Arduino, a computer),
**markdown notes** (style, vision, component specs) and the ability for one
agent to start another chat. The new-design screen, before any prompt is
sent, becomes the project's front door and shows them.

## What already exists (read before changing)

- `parts_library.py`, `parts/`, `library_add.py`: sourced part entries (a
  project's own `parts/` merged over the built-in set, private to the
  project), `place_part` (mates, `reference` or `component`), `fit`. **Numbers
  only: no solid is written by `library_add`.** No dimension comes from
  memory; `verified` needs two source kinds from two publishers.
- `mentions.py`: `@` already makes a pill for a part, a marked render, a
  project file (text read only from inside the project, size-bounded) and the
  reference photo.
- `project_rules.py`: `ATHENA.md` in the project folder is read on every
  request as a labelled block of preferences. It can never silence a blocking
  check (`design_checks` does not import it); `ATHENA-answers.md` remembers
  standing-preference answers.
- `board.py` and `gui/.../Board*.swift`: the board is per design. On this
  branch (uncommitted) a design also has `otherBoards` and a board has a
  `number` and `name`, with a name field and switcher in the board window's
  title bar. **That per-design storage is the wrong home and is replaced by
  step 1 below;** `Board.number`/`name`/`displayName` and the title-bar field
  carry over.
- Kernel: several named bodies per design, grouped into parts
  (`make_component`), joints, `fork`, `save_document` / `open_document`, up to
  four designs open; recipe replay (`rewind`, `.athena` open).
- `gui_bridge.py` runs ONE pipeline job at a time (`self.worker`); the app
  refuses a second message into a busy design.
- `git_bridge.auto_commit` already commits accepted design changes in a
  project folder that is a git repository.

## 1. Boards belong to the project

Decided: boards are tied to a project, not a chat; `@` references any board of
the current project; the board window gets browser-style tabs (Dia's: the
shoulder curve so the active tab and the canvas read as one colour, an x on
hover, drag to reorder, double-click to rename, a + for a new board); the tabs
are for boards only, not chats; x hides a tab and keeps the board, delete is
on the right-click menu; every design is in a project, so there is no draft
board without a project; the chip over the message box still shows a current
board.

Proposed:
- A project owns `boards: [Board]` (each with `number`, optional `name`; the
  default name is "Board N", N never reused for display after a delete). Stored
  with the app's store, not in `.athena`. Open tabs and their order are per
  project and remembered.
- "Current board" for the chip and for what a message sends = the one most
  recently active in the board window. A board reaches the agent when it is
  that one or when the user `@`s it; the lead is told which is which.
- Migration: each design's existing board (and `otherBoards`) is moved into
  its project's list once, named after the design so nothing is lost.
- `@board` is a mention kind: the lead gets `board.digest` plus the picture,
  as for a board today. `mentions.py` and `Mentions.swift` gain the kind.
- Tab strip is a custom `Shape` in the title bar; system tabs cannot draw the
  continuous curve. Replaces the name field and chevron menu added on this
  branch.

## 2. The new-design screen

Decided: before a prompt is sent the message box sits more in the middle, and
below it are things that belong to the project as a whole: its parts (from
chats) and its boards/canvases.

Proposed: a greeting ("What should we build?" with the project's name), the
message box, then a shelf with **Parts** and **Boards** (and **Notes**, step
4). A card opens its item; dragging a card into the message box makes the `@`
pill. After the first message the screen is the ordinary chat, so this is the
empty state of a new design, not a project page (the Git page stays the
project page).

## 3. Parts: made, and used

Decided: the user can ask an agent to design a part not to make but as
something they are *using* (a screw, an Arduino, a computer), so every chat in
the project can design around it; it is referenced with `@`; these show in a
section on the new-design screen. A chat can design and handle several parts,
put them in different part windows (the UX is open), and take parts from the
project and put them in one window. Component chats appear in the sidebar with
the other chats. An agent can ask for a part itself.

Proposed:
- A **part** becomes a project-level record: id, name, how to rebuild it (a
  recipe), the chat that made it, its interfaces (mounting holes, connector
  faces, shaft axes), and its kind: **made** (the thing being designed,
  exported) or **reference** (a component used, kept out of exports, built
  with `place_part`'s `reference` role). A chat produces any number of them; a
  part outlives its chat.
- A **component chat** is an ordinary chat tagged "component" (small tag in the
  sidebar). Its goal is a reference part; when accepted it is published to the
  project: `<project>/parts/<id>.json` with its recipe, so it is in the
  project folder and in git, merged with the built-in set (the project `parts/`
  mechanism that exists).
- **Honest numbers.** The component agent researches dimensions (`web_facts.py`,
  verified by a quote found in a fetched page) or uses numbers the user gave.
  A part whose numbers nobody backs is published but marked **unverified**
  on its card and in what the lead is told, so no chat quietly designs around
  a guess. A new source kind, "the user's own words", is needed in
  `parts/sources.json`'s vocabulary; `verified` still needs two kinds from two
  publishers.
- Using a part in another chat: replay its recipe into that design as a
  reference body, then mate it (`place_part` syntax). No mesh is stored as the
  source of truth.
- `@part` for a project part gives the lead name, dimensions, sources,
  verified or not, and interfaces, and says to design around it with
  `place_part` rather than re-measure.

### Part windows (the UX is not decided)

A window is a **scene**: a saved list of part references with a placement
each, not a copy of geometry. Putting project parts into one window = adding
references; the kernel builds the scene by replaying each recipe into one
document (or forking and merging copies). Open questions for a mock-up before
code:
- A tab in the board-style window, a window per scene, or a pane by the chat?
- Can a chat have several windows open, and which one is "current" for the
  agent?
- Editing a part from inside a combined window: change the part everywhere
  (proposed, with a warning when other scenes use it) or only in the scene?
- Cost: replaying many parts is slow and the kernel keeps four documents open.
  Measure before choosing replay over fork-and-merge.

## 4. Markdown notes the agents can write

Decided: agents can make and work with `.md` files: notes for design style,
vision, explanations, component specs.

Proposed:
- Reading already works (`@` a project file; `ATHENA.md`). New: a lead tool
  (cheap tool, like `git`) that writes or edits an `.md` file **inside the
  project folder only** (symlinks resolved, `.md` only, size-bounded, a
  `notes/` folder by default). Each write is an edit record (diffable,
  undoable, Accept/Reject like a part edit) and, in a git project, an
  automatic commit.
- A note is **data, not instructions**. What an agent wrote, or a research
  page it copied from, must never become a rule: only the user's own
  `ATHENA.md` gets the "preferences" treatment, and `design_checks` still
  imports none of it. Notes carry a header (who wrote it, in which chat, when)
  and are labelled that way when given to another agent.
- Component specs are the natural pair of a reference part: the note holds the
  prose (why this connector, the datasheet's caveats), the part record holds
  the numbers. The part card links to its note.
- Notes show on the shelf and are `@`-able (already, as files; add a Notes
  section with titles).

## 5. An agent starting another chat

Decided: agents need to be able to launch separate chats, and to ask for a
part.

Proposed: a lead tool `start_chat(title, brief, kind)`; `kind` is "design" or
"component". It creates a design in the same project, seeded with a brief that
may carry `@` references to boards, parts and notes, shown in the sidebar.
- **One run at a time** (`gui_bridge.py`'s single worker): a started chat is
  **queued**, shown "queued", and starts when the current run ends. Parallel
  runs are a separate, much larger project (the bridge, budget meter and event
  stream assume one); not proposed here.
- Asking the user first is the default (a card: "Start 'Arduino Uno' as a
  component chat?"), the way `push` already asks. Open: let a lead start
  component chats without asking.
- Depth is capped (a started chat may not start more than N, and not
  recursively past one level) so a run cannot fan out.

## PRs, in order (each small, each with tests, each lists what it did not verify)

1. Project-owned boards: model, migration, `@board`, current-board rule.
   Then the tab strip in the board window.
2. The new-design screen with the shelf (Boards first; Parts and Notes sections
   appear as their steps land).
3. Parts as project records; component chats; `@part`; the Parts section;
   the "user's own words" source kind.
4. Markdown notes tool and the Notes section.
5. `start_chat` with queueing and the approval card.
6. Part windows / scenes, after the mock-up decides the UX.

## Not decided / not verified

- The part-window UX, and the replay-versus-fork cost.
- That the kernel's `reference` role and `place_part` carry a recipe-built
  (not library-built) body; `place_part` today builds from `solid_spec`.
- Whether "current board" by last activity is what the owner wants (they said
  they may reconsider the chip).
- No live model run has tested a component chat; the research-then-publish
  path would be the first thing to run live.
