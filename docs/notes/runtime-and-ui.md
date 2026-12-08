# Intuition CAD design notes — runtime-and-ui

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

Sections in this file:
- The Mac app
- The lead agent — the user talks to one agent about the design
- The parametric fast path — the one edit shortcut a text editor cannot have
- The fast path replays the build, because no catalog feature followed a parameter
- A change is built onto the part, not redesigned — 2026-10-13
- A transient gateway failure does not kill a run
- The reference photo had no way in, and everything built on it ran empty
- A provider is not a model name
- The NVIDIA provider


## The Mac app

**Removed 2026-12-08 (`MCP_ONLY.md`): the Mac app, `gui_bridge.py` and the
terminal UI were deleted and Intuition CAD is its MCP server only. What follows is
the history, kept as it was written.**

`gui/` was the primary front end: a SwiftUI app styled after the Codex app
(monochrome, a plain-text sidebar of designs, runs drawn as cards in a
conversation). It never imports Python. It launched the bridge script
from the project folder and talks JSON Lines; `tui.py` keeps working beside it
over the same hooks.

Five things are load-bearing:

- **Stdout belongs to the protocol.** `llm.console` prints to whatever stdout
  is when it prints, so one stray line would break the app's reader. The
  bridge keeps a private duplicate of the real stdout and points file
  descriptor 1 at stderr *before importing anything that could print*, which
  also catches C extensions and subprocesses. `tests/test_gui_bridge.py` drives
  a print, rich output and a subprocess after the import and requires stdout
  to hold only the one event it sent.
- **One run at a time, refused and never queued.** Fusion has one active
  document. A second `input` while a run holds it gets a `notice`, and the app
  says which design is running.
- **Stop reaches a run waiting on a question.** The worker is blocked in the
  ask handler there, not at a pipeline checkpoint, so `stop` also wakes that
  wait; the pipeline then stops at its next checkpoint.
- **The app computes nothing the terminal computes differently.** Stage
  display names come from `tui._STAGE_NAMES`, and the `+N −M` feature delta is
  computed in the bridge from Fusion's timeline length, exactly as the TUI does.
- **The run's pipeline folder must be the one Fusion's add-in watches.** The
  `ready` event reports the add-in's `project_path.txt` targets and whether this
  folder is among them, because a mismatch otherwise surfaces only as a 90 s
  timeout that reads like a dead add-in.

**On Intuition CAD's own kernel the app draws the part itself.** There is no CAD
window to look at, so after every `state` event the bridge asks the kernel
for the design's triangles, moves the file into place whole
(`latest_mesh.json`) and sends a `mesh` event. The app keeps its own copy per
run and shows it as a part that can be turned (`gui/Sources/AthenaApp/
PartView.swift`, SceneKit), from the same direction and in the same colours
as the review pictures: `mesh.colours` in the kernel is the one colour rule
both read. The onboarding's second card asks for Fusion only when Fusion is
the CAD in use.

**The part is one view beside the chat, not a card in it (2026-11-04).** Each
build used to append a 420 x 300 part card to the conversation, so the design
was a small picture that scrolled away. The owner asked for something
traditional, with the chat as the main view and the design as the second one,
and explicitly not a full-screen part beside a chat. So there is one design
view per window (`DesignView.swift`), in one of four places (`DesignPlacement`):
hidden, beside the chat, filling the window, or in its own window; the chat
keeps one "Part updated" line per run that brings it into sight. Two things are
load-bearing:

- **The part floats, macOS 26 style.** Beside the chat and when it fills the
  window it is a panel inset from the window's edges, rounded, on Liquid
  Glass (`FloatingPanel`), with the part drawn straight on the glass (the
  SceneKit view's background is clear). The glass is a background LAYER, not
  wrapped round the pane: wrapped, the pane's text and icons turned vibrant
  and drew wrong. Its own window has a hidden title bar and a material
  background, and is a normal window: a floating one (above every app) was
  built and the owner chose a normal one instead.
  The owner first asked for it to work like Codex's and Claude Code's side
  panes (one bare toggle at the trailing end of the toolbar, a slim header of
  hover icons: tools, fill, pop out, close), then for the floating glass.
- **The side column is the app's own, not `.inspector`.** The inspector was
  tried first. Laid out in a 1200 pt window it gave the part 270 pt against an
  ideal of 440, and measuring the column to remember its width wrote that
  squeezed width back, so a window laid out narrow for a moment would have
  lost the width the person chose. `DesignSplit` draws the column itself and
  writes the width only from a drag on its edge; a narrow window only draws
  it narrower. Its chat is wrapped in its own `VStack`, because a `Divider`
  takes its direction from the nearest stack and the chat's line under the
  title bar stood upright through the middle of the conversation otherwise.
- **One instance.** The placement is one value, so the part cannot be in the
  main window and its own at once; the own window takes the part whenever it
  appears (`windowOpened`) and closing it puts the part beside the chat. The
  window scene is never restored by the system at launch: the remembered
  placement decides, and the main window opens it.

**The user chooses the CAD, and one function decides whether they may.**
The picker is in the window's top right corner (`CADSwitcher`, in the look of
Codex's "open in" control: the app in use by its icon, the others under a
chevron), in the Design menu and in Settings > CAD; in the terminal it is `/cad`, `/cad athena` and
`/cad fusion`. All of them end at `backend.choose`, which refuses a switch
under a run (a run cannot move between CADs, and the ledger stamps one
configuration), a word that names neither CAD, and Intuition CAD's own CAD on a
machine that has none. Three things are load-bearing:

- **The app's picker only ASKS.** The bridge answers a `backend` command
  with a `cad` event (accepted or not), a `notice` when refused, and `ready`
  again. The app moves its picker and remembers the choice only on an
  accepted `cad` event, so a CAD that was refused is not sent again at the
  next launch. `ready` cannot carry that: it says what is in force, not
  whether anything asked.
- **The picker's rows come from the bridge** (`backend.choices()` in the
  `ready` event's `cad.choices`), so the menu, Settings and the terminal
  call each CAD the same thing. Intuition CAD's own CAD is listed even when it is
  not on the machine, marked as missing.
- **Each CAD wears an icon** (`CADIcon`). Fusion's is its own app icon,
- One empty reply is a sample, not the model
  found by bundle identifier. Intuition CAD's own CAD wears the column mark
  (`AthenaCADGlyph`), which is DRAWN from numbers measured off the supplied
  artwork rather than loaded: the app's bundled pictures exist only inside
  the built `.app`, and the title bar needs the mark when run bare and in
  tests. `CADTests` draws it at the artwork's size and requires 95% shared
  ink with `athena-cad-glyph.png` (it measures 97.7%).
- **With no choice made, `AI_CAD_BACKEND` stands.** The app sends a CAD at
  start-up only when the user has picked one.

The app's own logic is tested without a screen: `gui/Tests` replays
`demo-run.jsonl` — a real bridge session recorded from the scripted demo —
through `AppModel.apply`, the reducer every view reads, and `PartTests` loads a real
kernel mesh, builds the scene and DRAWS it off-screen, asserting on the
pixels (the mug is there, its edges are inked, and it stands on its coaster
rather than under it) and leaving the picture in the temp folder to be looked
at. Run it with `gui/test.sh`. That is `swift test --build-system native`
from `gui/` (the default build system refuses to code-sign the test bundle
over the `com.apple.provenance` attribute macOS puts on the fixture), plus,
on a machine with only the Command Line Tools, the search path for Apple's
Testing framework: without it the tests fail to compile with "no such module
'Testing'". Regenerate `demo-run.jsonl` when the event stream changes shape,
and `part-mesh.json` when the mesh's does.


## The lead agent — the user talks to one agent about the design

`leadAgent` replaced the orchestrator, which could only triage a message to
chat or `start_design`, after which every run started from a blank
`PipelineContext`. The lead plans with the user, looks things up, and starts a
run **from any stage with an instruction**. `LEAD_AGENT.md` is the design note
(the stage map, what `run_pipeline` does between stages, the decisions).

A turn is `handle_input`: the **parametric fast path first** (no model call),
then `lead_turn`. The pieces, each behind its own tests:

- **`_metered_run`** is `run_pipeline`'s setup and teardown, extracted with no
  behaviour change: add-in check, run log, budget meter, clean document, first
  `state` event, outcome + ledger row on every exit. Every entry goes through
  it, because a stage called bare loses the budget **silently**.
- **`session.py` + `get_session`**, keyed by the front end's session id (the
  Mac app sends each design's saved UUID; a caller with none gets one session
  per process). Every run and fast edit writes its own `context.json` as a
  record and never touches it again; the session's latest state — including a
  note or a synced edit made between runs — lives in `sessions/<id>.json`
  (`save_current`). It replaced
  `_last_requirements`, one global the bridge shared across every design.
- **`run_from(session, start, instruction)`** starts at `requirements`,
  `plan`, `geometry`, `review`, `materials` or `research`. `entry_refusal` is
  the harness's prerequisite check, and a refused entry runs nothing. A plan
  written this run or changed since the gate ran on it is **gated before it is
  built** (`ctx.gated`); nothing skips the gate. Every entry that builds opens
  a **fresh document**, for the dirty-document reasons in the next section;
  only `review` and `materials` act on the open part. Instructions reach the
  stage under their own heading, with the user's verbatim words beside them,
  never under the gate's "REJECTED" heading.
- **The document is the source of truth.** `sync_session` runs before the
  lead, bounded by `SYNC_READ_SECONDS` (12) rather than the bridge's 90 s and
  skipped when the add-in's receipt names a dead Fusion process, so a stopped
  add-in costs a chat turn seconds and reads as `unknown`: a parameter changed in Fusion is folded into the stored plan (so a
  rebuild carries it, gated), a hand-made feature is `diverged` and **sticky**
  — a rebuild that would discard it is refused until the user agrees
  (`discard_changes`) — and another document is `foreign`.
- **`lead_turn`** makes at most `MAX_LEAD_STEPS` (3) calls; the cheap tools
  (`note`, `inspect`, `research`) chain, and one run ends the turn. A refused
  run goes back to the lead as a result. **A lead that errors or answers
  unparseably falls back to `run_pipeline` with the user's text as the brief —
  only when that text reads as a request for a part**
  (`reads_as_design_request`: a design verb, a measurement, or an object the
  knowledge describes). "hello" gets a reply saying the turn failed rather than
  an hour-long build. A cancel or a spent budget is raised as it always was.
- **The lead's design block is bounded**: `LEAD_DESIGN_BLOCK_CHARS` (3400),
  every line clipped, no per-step listing — it used to grow from 567 to 1,619
  characters between a 3-step and a 30-step plan. It carries research facts
  WITH their labels (VERIFIED, OBSERVED, and the guesses), checked facts
  first; before this the lead saw research only in the turn it asked.
  `test_lead` fills every field to its worst case (3,138 characters) and fails
  above the budget. Session files are written atomically (temp file +
  `os.replace`), and a corrupt one loads as no session.
- **Ledger rows carry `entry` and `instruction`**, and the grouped comparison
  counts only full runs: a run entered at geometry that "reached geometry" did
  not die there.

Not yet exercised against a live model or a live Fusion: see `LEAD_AGENT.md`.


## The parametric fast path — the one edit shortcut a text editor cannot have

**Every request this system received was built from nothing, including the
ones that were explicitly edits.** The orchestrator triages *"make it 20 mm
taller"* to `start_design` (its prompt lists exactly that phrasing),
`handle_input` passed the brief and nothing else, `PipelineContext` had no
field that could name a previous run, and `start_in_clean_document` then opened
an **empty** document. So a follow-up re-derived the requirements from one
sentence, re-planned the part, re-passed the design gate and rebuilt it from
scratch — at the 36–61 minutes an iteration this file measures — with no access
to the plan being amended or the operations that failed last time. The previous
part stayed open in its own tab beside a new one that is a *different part*
which happens to be taller. Design is iterative and iteration N+1 did not build
on iteration N, which is the loop-closing failure above seen from the other end.

**The fix was not a faster model, it was noticing what the artifact is.**
Cursor's Fast Apply result is that for an EDIT most of the output is identical
to the input, so you do not regenerate it — *the file you are editing is the
draft*. In a text editor that has to become speculative decoding, because the
artifact is text and the only way to change text is to emit text. A Fusion
design is not text: it is a program with named inputs that Fusion re-executes
on demand, and `format_state_for_prompt` already exports those inputs with
their expressions (`Parameters: body_dia=85 mm, height=95 mm, wall=3.5 mm`).
So the edit is **one parameter assignment and a recompute** — no planner, no
gate, no builder, no agent call anywhere, including the orchestrator's triage.
An hour becomes a second.

`revise.plan_edit` resolves the request against that table and `_stray_qualifier`
decides what it may not touch. Six things are load-bearing, and **every one of
them was found by mutating the module rather than by reasoning about it** —
seven guards passed their tests when deleted outright, which is the vacuity
this file keeps recording:

- **Refusing is the normal outcome and must stay cheap.** `plan_edit` returns a
  `Refusal`, never a guess, and the caller runs the full pipeline. The
  dangerous direction is the same one `research.targets` guards, only worse: a
  false positive silently rewrites a dimension of the user's part, and unlike a
  wasted replan there is **no review stage downstream** to catch it.
- **A new part is not an edit, and telling them apart is the whole risk.**
  "Make a mug 100 mm tall" carries a measurement and a dimension word and
  resolves perfectly against an open mug's `height` — so without a guard the
  fast path RESIZES the part the user had instead of designing the one they
  asked for, and reports success. Two signals: the verb (`design`, `create`,
  `redo`) and the article — *the* mug is the one on screen, *a* mug does not
  exist yet. Each catches cases the other misses, and the verb check was
  vacuous until "design **the** mug 20 mm taller" was added.
- **An unrecognised qualifier refuses.** "Make the base 3 mm thicker" resolved
  to `wall` — the keyword matched, `wall` was the plainest name, and the one
  word saying WHICH feature was meant was never read. The base and the wall are
  different things (`_cavity_findings` exists to tell them apart). A noun after
  a determiner must be a parameter name component, a dimension word, a unit, or
  a name for the whole part; `_part_names` supplies that last one from the spec
  and the body names, without which "make the mug taller" refuses.
- **Substring matching has a floor at both ends** (`_MIN_SUBSTRING_NAME`). A
  design carrying a fillet radius `r` resolves "make it 20 mm talle**r**" onto
  `r` and turns a 2 mm fillet into a 22 mm one. The same hole reappeared in
  `_stray_qualifier`, where the one-character unit `m` made every word
  containing an m "known" — "the mug", "the mount", "the rim" all passed, and
  the guard quietly stopped covering most of what it was for.
- **A derived parameter is never overwritten.** Setting `rimThickness = wall*2`
  to a literal breaks the relationship the plan built, which is the opposite of
  what a parametric edit is for.
- **It is still checked, and it reports a parameter that drives nothing.**
  `design_checks.check_geometry` runs on the result exactly as after a build —
  a fast path that skipped the checks would be the "satisfies the spec and
  still looks machine-made" failure arriving sooner. And a design can carry a
  `height` no feature consumes (`20260728_213222` added five parameters and
  hardcoded every millimetre anyway), so `revise.moved` compares volume and
  says so; `None` rather than False when it cannot be told, the degradation
  rule `_no_progress_scripts` follows.

**The trigger is deterministic and touches nothing**, the discipline
`research.should_research` already follows — it runs on every message including
"hello", so anything it needs is something chat now needs too. Calling
`ensure_fusion_ready()` ahead of it made every chat message raise on a machine
with no add-in running, which is a working configuration for chat and for the
whole suite; `test_image_attach` caught it. The stage is an **enhancement,
never a dependency**: a `PipelineError` out of the bridge falls through to the
full pipeline, which reports the same problem where it is actually fatal.

Two traps worth knowing. **`test_revise`'s unit half passes with the call site
deleted** — the miss this file already records for the settled-row chip at
`_settle` and `format_history` at `run_builder` — so the second half drives the
real `handle_input` with only the Fusion boundary faked and asserts on what
happened: no agent call, one script, and the script being the edit. And
`create_run_log_dir` used a bare `mkdir()` on a timestamp-to-the-second id,
which was safe only while the sole thing making one took 36–61 minutes; two
fast edits in the same second raised `FileExistsError` and took the edit down
with it.

`AI_CAD_FAST_EDIT=0` sends everything through the full pipeline.


## The fast path replays the build, because no catalog feature followed a parameter

**The section above describes a fast path that could not fire on anything the
catalog built.** Every action takes its sizes as numbers: a builder that writes
`"height_mm": "overall_height"` has the name swapped for its value
(`_resolve_slot_names`) before the template is rendered, so no Fusion feature
ever referenced a user parameter. Setting one changed the table and nothing
else, and `revise.moved` duly reported "no feature uses that parameter" on
every actions-only build. On the kernel the path refused outright: it models
directly and keeps no feature history, so there is nothing to recompute.

**Two ways to make "make it 20 mm taller" move the part**, and this builds the
second:

1. *Fusion's own parametrics.* Templates pass the name through, so features
   are driven by expressions and Fusion recomputes them. Fusion only; every
   size in every template has to become a driving dimension (sketch geometry
   included); and a recompute runs **none** of the outcome guards — a fillet
   that no longer fits or a cut that now misses is a broken feature nobody
   checked. Outline-based actions stay literal, so `wall` would move some
   features and not others.
2. *Replay.* The harness keeps the build as a RECIPE: every action that
   stuck, with its slots as the builder wrote them (names, not numbers), and
   where the timeline and the parameter table stood before it. An edit
   rewinds to the first action that reads the parameter, sets it, and re-runs
   every action from there with the slots re-resolved. Both CADs, no template
   rewrites, every guard re-runs, and no model is called.

What replay does not give: a parameter changed by hand in Fusion's own
Parameters dialog after Intuition CAD hands the part over moves nothing. That needs
option 1, and is not built.

**How it fits together:**

- **The recipe** is `PipelineContext.recipe`, appended by `run_builder` when
  an action succeeds, trimmed by the same markers as `rewind_points` when a
  batch is undone or the builder rewinds, cleared when a phase's first build
  starts. `_absorb` keeps it on the `DesignSession`, so it outlives the run and
  a restart.
- **The edit** (`_replay_edit`, called from `try_parametric_edit` when the
  session has a recipe) checks the document still IS the recipe's design —
  the timeline is exactly as long as the recipe left it, allowing only
  material steps after it — then reverts to the first action whose number
  slots name the parameter, sets the parameter with `[user_parameters]`, and
  replays. Every action but the last runs under `no_render`. A
  `[user_parameters]` step inside the replayed range has the edited value
  substituted, or it would set the old number back.
- **A replay that fails is undone by replaying the old value**, which is the
  build that already worked. If even that fails the design is left at the
  rewind point and the user is told to rebuild.
- **The material is applied again**, because replayed bodies are new bodies.
- **A parameter no action reads** falls back to the old path (set it, report
  that nothing moved).

**Not handled:** a plan's parameters are numbers, so one the planner DERIVED
by hand (`internal_length` = `overall_length` − 2 × `wall`) does not follow
the one it was derived from. The builder's own arithmetic over names
(`"overall_length - 2*wall"` in a slot) does, since slots are re-resolved.
The summary names the plan parameters whose descriptions mention the edited
one, so the user can see what may also need changing.

**Verified** end to end on the kernel (`test_kernel_pipeline`: the real
`run_builder` builds a parameterised open box with a scripted model, then
`try_parametric_edit("make it 20 mm taller")` with the model replaced by a
raise) and **live in Fusion** on 2026-10-09 the same way, in a throwaway
document: both rebuilt the box 40 mm tall and still shelled (12.432 cm3 on
both), with a three-entry timeline and nothing dead on it; and both refused
`box_height = 1` at the shell step and put the box back exactly. The Fusion
edit took 31 s through the add-in installed then, which renders after every
script; the `render: false` add-in this branch ships skips all but the last.
`test_revise` drives `_replay_from` at its call site, which is where a
parameters step inside the replayed range has the new value substituted
(mutation-checked: removing that substitution fails it).

**Not verified:** a design built by a real model run and then edited. The
recipe is only as good as what the builder wrote: a builder that typed
numbers instead of parameter names leaves nothing to replay, and the edit
falls back to setting the parameter and reporting that nothing moved.

## A change is built onto the part, not redesigned — 2026-10-13

**A change to a finished part cost a whole new design.** In 20261012_231545
a Pi 5 case was built in 28 minutes. Then "add a counterbore to the lid
screw holes" went to the lead's `replan`:

- the planner rewrote the whole plan four times, two of them moving every
  coordinate;
- the gate spent four replans on objections to steps the change never
  touched;
- every step was built again in a new document;
- the review then started a rebuild over two findings that were not real.

44 calls, 57 minutes, and no counterbores. `CHANGES.md` is the design note.
The pieces:

- **The planner returns edits** (`designPlannerAgent`'s `amend` tool:
  insert, replace, remove, set a parameter) and **`plan_diff` applies them**,
  so a step no edit names cannot move. A whole plan written instead is
  compared step by step (`plan_diff.compare`), and one that rewrote more than
  `MAX_AMEND_EDITS` steps is refused as a replan.
- **The gate judges the change** (`_amend_gate`). Only a `check_plan`
  finding the change brought is blocking, compared with step numbers set
  aside. The reviewer is shown the change and asked once, and
  `MAX_AMEND_REVISIONS` (1) revision follows, checked by arithmetic only.
- **The build rewinds and replays** (`build_amendment`):
  - The document goes back to just before the first step the change
    reaches.
  - Each kept step replays its recipe entries; `plan_step` is now on every
    entry.
  - Each new or changed step goes to the builder, scoped to that step
    (`ctx.build_scope`): other steps show as `[=]`, an action labelled with
    one of them is refused before it runs, and the build ends once its steps
    are built.
  - A kept step that no longer replays goes to the builder with the error.
  - If anything cannot be built, the old tail is replayed and the part, plan
    and recipe are exactly as they were.
- **The lead's `amend` is the default** for a change to a built design.
  `amend_refusal` is the harness's rule, and the lead's design block shows
  its reason. `undo` puts the last change back with no model call, one
  level.
- **One review after the build, which reports and cannot rebuild.**

On the real kernel with the model scripted: four model calls for a
counterbore through `run_from`, no builder call for a removal or a
parameter, and undo exact each time. Not yet run with a live model or in
Fusion; `CHANGES.md` section 8 lists what is not verified.


## A transient gateway failure does not kill a run

Three logged runs died on the gateway, not on the design:
`20260821_121808` on `Connection error.`, `20260917_204626` on `Error code:
503 - Service temporarily overloaded` **26 minutes in**, `20260806_202853` on
`Request timed out.` Each had already been retried by the `openai` client —
`max_retries=4`, with a backoff of **seconds**, which is right for a blip and
wrong for the free tier's actual failure: a gateway overloaded for a minute or
two. Every minute of work before the failure went with it.

`llm.call_with_gateway_retry` is one bounded layer on top, used by
`call_text_model` (and so by every agent call and every repair pass). After the
client's own retries are spent it waits the provider's `gateway_retry_waits` —
**30 s, then 90 s** on the cloud, `AI_CAD_GATEWAY_RETRY_WAITS` to move them
(`"0"`/`"off"` to disable) — and tries again. Five things are load-bearing, and
all 10 mutations of them fail `tests/test_transient_retry.py`:

- **A WHITELIST of transient failures**: HTTP 429/502/503/504 and
  `APIConnectionError`. Everything else raises at once — 400/401/403/422 are
  the request or the key, and a **404 or 410 is a MODEL problem** (see LLM
  provider above) that waiting two minutes cannot change.
- **A TIMEOUT IS NOT RETRIED**, and it is tested first because
  `APITimeoutError` subclasses `APIConnectionError`. A timed-out call has
  already cost up to `timeout × (max_retries + 1)` — the 25-minute ceiling
  `20260813_233134` paid twice — and retrying it buys another 25 on the outcome
  least likely to change.
- **Budget-aware, before the wait.** `pipeline` registers the run's remaining
  wall clock (`budget.remaining`); a retry whose wait the run cannot cover is
  not started and the ORIGINAL error is raised — `budget.py`'s check-before,
  never-after rule applied to the wait. The wait counts as spent: the run is
  working on the gateway's schedule, not blocked on a person, which is the
  distinction `Spend.paused()` draws. It lands inside the caller's
  `usage_scope`, so a retried call is still ONE call's seconds and one call in
  the cost table (only a response that arrived is counted).
- **Cancellable throughout**: the wait sleeps in quarter-second slices through
  `raise_if_cancelled`, so `/stop` ends it at the next poll and `/pause` holds
  it the way it holds everything else.
- **The provider decides.** `Provider.gateway_retry_waits` carries the waits,
  and a provider with none retries nothing at this layer. Exhausted retries
  re-raise exactly what the
  caller saw before this existed, so `call_vision_model`'s degrade and
  `run_pipeline`'s outcome are unchanged.

Every retry puts a note in front of the user (printed when no front end is
listening — `pipeline` emits and never draws). The **vision** call deliberately
does not use this layer: it already degrades to the text path on any failure,
and that path does retry. Not executed against a real overloaded gateway —
the cases drive the real `openai` exception types against a scripted client.


## The reference photo had no way in, and everything built on it ran empty

**`run_pipeline` has taken a `reference_image` since the reference photo
landed. Nothing ever passed one.** `handle_input(user_input, history)` called
`run_pipeline(brief)`, full stop — so on the request the whole feature exists
for, "make me this," there was never a picture in the run. `llm.REFERENCE_PATH`
named the file it belonged in and was written by nothing;
`tests/test_review_sheet.py` was the only reader of the constant in the repo.

That is not one dormant parameter, it is five mechanisms this file already
describes as load-bearing, all reachable only by calling `run_pipeline` from
Python: `requirementsAgent`'s "treat it as the primary visual description",
`ctx.ref_photo()` feeding the planner and the design gate — *"the two stages
that decide and vet the form"* — `_photo_origin`'s claim that the user attached
it, and the `WANTED` cell of the reviewers' contact sheet, which this file
already records as *"the cell that was empty on every 'copy this one' request
until now"*. The research stage's fetched photo, which fills `reference_image`
when the user attached none, was in practice the **only** thing that ever
filled it — so `photo_is_researched` was true whenever a photo existed at all.

`/image` is the missing half. `pipeline.handle_input` takes a
`reference_image` and forwards it; both front ends hold a `tui.Attachment` and
hand it over on every run.

Five things are worth knowing before touching it.

- **The dialog is an enhancement, never a dependency** — the bargain
  `prompt_toolkit` and Pillow already make here. `filepicker.backends()` is
  empty when there is no desktop session to draw on, which over SSH is *normal*
  rather than broken, so `/image <path>` works with no dialog anywhere in the
  picture and every failure ends by saying so. Native backends first
  (`osascript`, `OpenFileDialog`, `zenity`, `kdialog`) and **`tkinter` last,
  which is about threading rather than looks**: the three native ones are
  separate processes, while tkinter builds a GUI toolkit inside this
  interpreter and on macOS may only be driven from the main thread — and the
  Shell opens the dialog on a worker.
- **On a worker thread, because this app owns the whole screen.** The dialog
  blocks for as long as the user browses; inline, that freezes the transcript,
  the clock and the live stage row behind a window they may take a minute over,
  which reads as the app having hung. The cost is a race the guard closes:
  `submit` refuses to start a run while `picking` is set, because a run that
  read `attachment.path` a second early would build without the photo the user
  was in the middle of attaching — and nothing downstream can tell that from no
  photo at all.
- **An extension is a claim; decoding is the proof.** `research.fetch_image`
  says this about bytes off the internet and a file off the disk is the same
  problem one step closer — a `.png` that is a screenshot of a spreadsheet, a
  HEIC with the wrong suffix, 40 MB from a phone. `attach()` sniffs the magic
  bytes, re-encodes through Pillow and downscales to the same `IMAGE_MAX_EDGE`
  the fetched photo uses. Without Pillow the file is passed through as it is,
  which is tested **with the import blocked** rather than left to a machine that
  happens not to have it.
- **The vision call hardcoded `data:image/png;base64,` for every image**, and
  was right only by accident: everything that had ever reached it was written
  by the add-in or re-encoded by Pillow, and both produce PNG. The first photo
  a user picks off their own disk is the first one that is not — a phone photo
  is a JPEG. `llm.image_data_url` reads the type off the bytes.
- **The photo stays attached across runs**, because a follow-up ("make it
  taller") is about the same object and silently dropping the reference there
  changes what the run is working from. `run_pipeline` already says in the
  transcript that it is using it, which is what makes that safe to leave on;
  `/image clear` detaches, and a **cancelled dialog changes nothing**, so
  dismissing it is not a way to lose the photo you already had.

Two traps found while testing this, both the vacuity this file keeps recording.
The check that the vision call no longer hardcodes PNG was a substring test
over the function's source — which is satisfied by the **comment** explaining
why the old prefix was wrong, and passed with the bug put straight back; it now
reads the string literals out of the AST. And in `test_tui_shell`, two
`/image` cases opened with a `lambda s: True` predicate, which is not a wait:
the command was sent before the app was reading, never ran, and the check for
`/image clear` **passed on the state the shell starts in**. The stale script
thread then sat in its wait until the timeout and sent its text into the *next*
drive's pipe, which is what made a later case attach a photo it never asked
for. One drive now, every step waiting on something that is false at t=0.


## A provider is not a model name

The models always run in the cloud. A local mode (`/local`, `qwen2.5-coder:7b`
on Ollama, with `/cloud` to switch back) existed until 2026-10-21 and was
removed with its probe, its `OLLAMA_*` settings and `model_bench.py --local`.
What it taught is kept because the `Provider` object it forced into existence
is still how the models are configured, and the next provider will use it.

A provider is the base URL, the key rule, the retry budget, the `/no_think`
system turn and whether a vision model exists at all — not a model name. This
file's own worked example is `NVIDIA_MODEL` and `NVIDIA_NO_THINK`, which "are
one configuration and changing one without the other lands on a combination
nothing has run". It is a frozen dataclass and `use_provider` is the only way
to apply one, so half a switch is not expressible. `tests/test_providers.py`
drives the switch with a synthetic second provider.

Four things are load-bearing:

- **`pipeline` does not COPY the model names, and that copy was the bug.**
  `MODEL = llm.MODEL` and its three siblings were read once at import, so a
  rebinding of `llm.MODEL` left `model_for` routing every agent to a model
  there was no longer a client for. The routing reads through `llm` at call
  time and `test_contracts` pins that no module-level copy comes back, because
  every sentinel check in that file passes with the copy in place: the copy
  shadows the thing the sentinels patch.
- **A provider that HAS no vision model is not a vision model that failed, and
  the two must not cost the same.** `VISION_MODEL` of `None` makes
  `call_vision_model` take the text path immediately. Attempting it instead is
  the bill `20260813_233134` paid twice — 1646.8 s and 1553.3 s, 51% of that
  run's model time, for two reviews that came back text-only anyway, because a
  dead vision model exhausts the whole client retry budget before degrading.
  The note says which of the two happened, since "unavailable" reads as an
  outage a user might wait out.
- **The retry budget belongs to the provider.** The cloud's is
  `max_retries=2, timeout=300.0` — a 15-minute ceiling on one dead call, where
  the old 4 x 300 s cost 25 minutes — and `AI_CAD_MODEL_RETRIES` /
  `AI_CAD_MODEL_TIMEOUT` move it. Only the retry count moved: the per-attempt
  300 s is unchanged, so no healthy call that finished before times out now
  (the planner is measured at 138-700 s a call, and a 150 s attempt was tried
  and rejected for exactly that reason).
- **A switch while a run is working would corrupt the ledger.** The models are
  read per call, so switching under a live run moves it between hosts
  mid-stage — and `ledger.row` stamps ONE configuration at the end, so
  whichever was in force last would be recorded as the configuration that
  produced the whole run. Nothing switches providers mid-run today; a front
  end that adds a switch has to refuse it while a run is working.

**The ledger records the provider, and old rows are recovered rather than
inferred.** Two hosts can serve the same model NAME, so grouping on the names
alone is correct only for as long as nobody's catalogue collides — a property
of somebody else's naming rather than of this code. `config_now` therefore
stamps `provider`, and `normalised()` fills a MISSING one from the frozen
constant `PRE_PROVIDER`. That is the narrow exception to this file's "never
fill a blank at read time" rule and the distinction is the danger the rule
names: what must not happen is a reader filling a field from `llm.MODEL`,
because that tracks TODAY'S setting and would relabel history with it. A frozen
constant cannot, and before the field existed there was exactly one host a run
could have used. Without the recovery the two runs that settled the current
model default would sit in a different group from every future cloud run,
halving the evidence on both sides of a table whose floor for ranking anything
is 2.

### What the local model was measured to do

`model_bench.py --local` ran the same probes against Ollama. The mechanical
contract passed at **2.2–4.3 s** median; `--design`, the real planner prompt on
3 briefs, came back **1 of 3 clean**, and **both of the other two were D2** —
the prompt's own worked example, transcribed. That is the failure this file
already devotes a section to: 6 of 12 logged plans returned `EXAMPLE_PLAN`
verbatim, `_intent_findings` exists because of it, and the string-equality
check is load-bearing and must not be removed on the grounds that the example
got better. No local run ever reached the ledger, and nothing measured whether
that model designs well.


## One empty reply is a sample, not the model

`message_text` diagnoses a reasoning model that answers in
`reasoning_content` and leaves `content` empty. The diagnosis was written for
a model that ALWAYS does that, so it raised on the first empty reply. The
default model answers in `content` on nearly every call and, now and then,
does not: 20261011_055920's builder did it once, at its 31st call, mid-way through a
Pi 5 case that was building, and the PipelineError ended the run. It came out
of `call_vision_model` before `get_agent_decision`'s repair-and-ask-again
could see it, so nothing caught it.

`message_text` now raises `EmptyReply` (a `PipelineError`) for both empty
shapes, and `call_text_model`, like the vision path in `call_vision_model`,
asks once more on it. A model that always answers empty fails the second
sample with the same diagnosis as before. One that did it once gets its
answer, at the cost of one call. `test_model_contract` drives both through a
fake client, and a single attempt fails it.

## The NVIDIA provider

Moved here verbatim from `CLAUDE.md` on 2026-11-11, when Claude became the
default for every agent and NVIDIA an opt-in (`AI_CAD_PROVIDER=nvidia`).


Provider is NVIDIA's free, OpenAI-compatible endpoint (`build.nvidia.com`), via
the `openai` SDK. Configured in `.env` (see `.env.example`). Env vars:

- `NVIDIA_API_KEY` — required, `nvapi-...`
- `NVIDIA_MODEL` — reasoning agents (default `nvidia/nemotron-3.5-super-vl-120b-a12b`,
  a **reasoning** model; see **The loop has to close** below for what settled
  it). `NVIDIA_NO_THINK` defaults on and sends a `/no_think` turn, which **this
  model ignores**: it reasons on every call either way (measured 2026-10-08 on
  its predecessor, 10,487 of a planner call's 11,875 output tokens; measured
  2026-10-23 on this one, 15,287 of 17,015 with the turn and 14,355 of 16,754
  without it). Read whether a run reasoned
  from the reasoning column of `summary.txt`'s cost table and the ledger's
  `reasoning_tokens`, never from the flag; see **The no-think turn never
  switched reasoning off** in `docs/notes/budgets-and-measurement.md`. The
  default was `nvidia/nemotron-3-super-120b-a12b` until 2026-10-23, when it
  began answering 404 `Function ...: Not found for account` on the project's
  key (it had worked on 10-21). That is the not-enabled failure below, not a
  410, so the replacement is the same-size model the account can reach:
  `model_bench.py` passes it 3/3 on the plan checks and the other reachable
  candidates were `nemotron-3-ultra-550b-a55b` (2/3, bigger) and
  `nemotron-3.5-lightning-30b-a3b` (smaller). Its reasoning arrives in
  `reasoning_content`, separate from `content`, unlike its predecessor, which
  reasoned in prose inside `content`. `chat_template_kwargs={"enable_thinking":
  False}` does switch it off (611 tokens, 5 s, against 16,754 tokens, 124 s on
  the same planner call); nothing sends it yet
- `NVIDIA_CODE_MODEL` — the agents that **write Fusion code** (geometryAgent),
  default: same as `NVIDIA_MODEL` (see below for why)
- `NVIDIA_VISION_MODEL` — review agents that see the render
  (default `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`). Probed on 2026-10-14
  with a test image: `meta/llama-3.2-90b-vision-instruct` and
  `meta/llama-3.2-11b-vision-instruct` also answered correctly on the free key,
  but the omni model had the steadiest latency. Still not benchmarked on a real
  render — see **The vision model was never benchmarked** below, and
  `python model_bench.py --vision`.
- `NVIDIA_BASE_URL` — override the endpoint

The free tier is **flaky and slow**: requests can queue for minutes and the
gateway sometimes returns 504. The code already handles this — client retries
are bumped, and a failed vision call **falls back to a text-only review** rather
than aborting the run. Don't treat slowness as a bug by default.

NVIDIA also **retires models outright** — a retired model returns HTTP 410
Gone with an explicit end-of-life date, not a slow/flaky response. If you see
a 410, the model itself is gone, not just unreachable: pick a replacement from
https://build.nvidia.com and update the relevant env var default in `llm.py`
(and `.env.example` / README).

A **different** failure looks like `404 - {"detail": "Function '<uuid>': Not
found for account '<id>'"}`. This means the model exists and is documented,
but isn't enabled for the calling account — being listed on
build.nvidia.com/docs doesn't guarantee every free-tier account can actually
invoke it. Don't treat this the same as a 410; the fix isn't "find the
successor," it's "find a model this account can actually reach" (check the
account's own build.nvidia.com dashboard).

`NVIDIA_CODE_MODEL` **no longer has a hardcoded coder-model default**, because
chasing NVIDIA's newest flagship coder release for it kept failing: 
`qwen/qwen2.5-coder-32b-instruct` (EOL) → `qwen/qwen3-coder-480b-a35b-instruct`
(EOL'd 2026-06-11 after only ~a month as the default here) →
`moonshotai/kimi-k2.6` (documented, but 404'd — not enabled for the account
this was tested against). It now defaults to whatever `NVIDIA_MODEL` is set
to, since that one is known to work. If you want code-specialization back,
set `NVIDIA_CODE_MODEL` to a coder model *you've confirmed your own account
can reach* — don't just swap in another new-looking name from the catalog
without a way to verify it actually works, since docs existence isn't
sufficient (see above).

