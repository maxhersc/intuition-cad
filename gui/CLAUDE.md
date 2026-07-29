# gui/ — the front end

`index.html` is a **single self-contained file** (inline CSS + vanilla JS, no
build step, no framework). It's served by `gui_server.py` and shown either in a
browser or in the native `desktop.py` window. Styled after Codex/ChatGPT:
collapsible sidebar of chats on the left, a single conversation column, and the
whole pipeline run folded into one "Working… / Worked for Ns" line.

## How it connects to the backend

- **Events flow one way** over Server-Sent Events (`GET /api/events`). The
  pipeline calls `pipeline.emit(kind, ...)`; `gui_server` broadcasts each event
  to connected pages; `handle(ev)` in the JS renders it. Event kinds:
  `pipeline_start`, `stage`, `thought`, `tool`, `script`, `script_result`,
  `state`, `render`, `requirements`, `plan`, `design_verdict`, `verdict`,
  `proposals`, `materials_plan`, `build_done`, `build_capped`, `build_stalled`,
  `note`, `escalation`, `pause`, `pause_answered`, `pipeline_done`,
  `cancelled`, `error`, plus `busy`/`idle`/`connected`. **If you add an event
  kind in `pipeline.py`, add a case in `handle()` here** or it's silently
  ignored — `tests/test_contracts.py` fails on an unhandled kind, and on a dead
  case for an event nothing sends.
  The three build endings are deliberately distinct: `build_done` (the builder
  called done), `build_capped` (it ran out of steps still working) and
  `build_stalled` (the harness stopped it for going in circles, and `reason`
  says on what evidence). A user watching builder after builder pile up hitting
  errors needs to see that something noticed, and which of the three it was.
- **User input goes back** via `POST /api/message` `{text, history, image?}`,
  pauses via `POST /api/answer` `{text}`, a running pipeline is stopped via
  `POST /api/cancel` `{}`, and geometry is rolled back via `POST /api/revert`
  `{marker, params, design}`. `GET /api/render` serves the latest render. `image`
  is an optional reference photo the user attaches with the `+` button in the
  composer, sent as a `data:` URL; the server decodes it to
  `llm.REFERENCE_PATH`, forces the design path (skipping triage), and shows it to
  the requirements agent's vision model.
- One run at a time server-side; a second message while busy gets a 409. The
  client never provokes that — it **queues** instead (see below).
- **Stopping a run** is cooperative, not instant: `llm.request_cancel()` sets a
  flag that `pipeline.py` checks at loop/stage boundaries (`raise_if_cancelled()`),
  and blocking LLM calls run through `llm.call_interruptibly()` so a stop
  doesn't have to wait out a long or hung request. It typically takes effect
  within a fraction of a second, not at the very end of the run. The composer's
  send button becomes a Stop button (square icon) whenever a run is active and
  not paused; the run then shows status `"cancelled"` ("Stopped"), distinct
  from `"error"`.

## Client data model & persistence

The thread is rendered from a **per-chat item model** (not by appending to the
DOM as events arrive), so a chat's transcript can be saved and re-rendered.
Items: `user`, `assistant`, `run` (with a `log[]`, a `status` of `running` /
`done` / `cancelled` / `error`, a `baseline`, and once finished, `summary` /
`meta` / `renderURL`), `error`.

- **Chats persist server-side** in `chats.json` (`chats.demo.json` under
  `--demo`, so scripted runs never mix into real ones; both gitignored) via
  `GET`/`PUT /api/chats`. That's what makes them survive a browser data clear
  and stay shared between the desktop app and a browser tab.
- **`localStorage` (key `aicad.v2`) remains as a local mirror**, not the source
  of truth. Boot paints from it immediately, then `loadFromServer()` adopts the
  server copy. Two deliberate exceptions to adopting it: if the fetch fails the
  local copy is kept (offline), and if the server has *no* chats while the
  client does, the client pushes its own up instead — that's the one-time
  migration for anyone whose chats predate this, and it stops a fresh install
  from wiping them.
- The server is authoritative, so concurrent editors are **last-write-wins**.
  Fine for a local single-user app; worth knowing before pointing two windows
  at it. Server writes are debounced at 1s (vs 250ms for localStorage), since
  `save()` fires on nearly every pipeline event, and are written
  write-then-rename so a crash can't truncate the store.
- Render images are **not** persisted (too big for localStorage) — a completed
  run keeps its render only for the current session, via a blob URL. A `user`
  item's attached reference photo (`imageURL`) is stripped on save for the same
  reason, so it too shows only for the current session.
- Rendering re-renders the active chat from items on each event; expand state and
  scroll position are preserved. Keep that in mind before switching to
  incremental DOM mutation.

## Losing the event stream

`EventSource` retries on its own, but two gaps needed handling. The user got no
signal that events had stopped arriving, and — the one that actually strands
the UI — if a run finished while disconnected, the client never saw its `idle`,
so `busy` stayed true and the composer sat on Stop until a reload.

So `connect()` now: shows a `#connLost` banner on `onerror`; restarts the stream
itself with exponential backoff *only* when `readyState` is `CLOSED` (on
`CONNECTING` the browser is already retrying, and racing it would open
duplicate streams); and on every `onopen` calls `resyncStatus()`, which
reconciles against `/api/status` and releases the UI if the server says it's
idle while we think it's busy. Any run left mid-flight is marked `cancelled`
rather than left `running` forever.

`dispatchMessage()` also catches a failed POST — otherwise nothing would ever
emit `idle` for a message the server never received, and the UI would hang.

## Queued messages

A run holds the server, so anything sent while one is in flight is parked on
`chat.queue` (`[{text, imageURL}]`) instead of being POSTed. `endRun()` — which
fires on `idle`, however the run ended — calls `drainQueue()` to dispatch the
next one. Because the server clears its own busy flag *before* broadcasting
`idle`, the follow-up POST never races into a 409.

- The queue lives on the **chat object, not in `items[]`**. Draining shifts one
  off and `dispatchMessage()` appends the user turn to `items[]`; if the queue
  shared that array, the remaining entries would end up rendered *after* the
  turn that was supposed to follow them.
- It's **session-only for free**: `save()` persists an explicit key list
  (`id/title/createdAt/updatedAt/items`), so `queue` is never written, and a
  reload can't resurrect a queue whose run no longer exists.
- The composer keeps **Stop** as the main button during a run and shows a
  *second* send button (`#queueBtn`) only when there's text to queue — so
  stopping never requires clearing the input first. Enter queues too.
- Queued entries render as dimmed dashed bubbles with a `QUEUED` tag and an ✕.
- Draining prefers the chat whose run just ended, then falls back to any chat
  with a queue, so queueing from a different chat still works.
- A **cancelled** run drains too. Stopping aborts the current run, not the
  independent instruction the user typed after it; the ✕ is there to drop it.

## Editing a user message (and undoing the design)

Each user message has hover-revealed **copy** and **edit** actions. Editing
resends the turn, which means everything after it in the transcript is
discarded — and if any of that was a design run, the geometry it built has to
come off the Fusion design too, or the next run would build on top of work the
user just retracted.

That's what a run's **`baseline`** is for: `{marker, params, design}`, captured
in `handle()` from the **first** `state` event of that run. `run_pipeline` emits
that one before any building starts, so it describes the design as it was
*before* the run — timeline length plus the user-parameter names that already
existed.

On save, `submitEdit()` takes the **earliest** baseline among the discarded
runs and `POST`s it to `/api/revert`, which reaches the add-in's `revert`
request type and reuses the same `_rollback_script_changes()` the add-in
already uses to undo a failed script. The revert happens **before** the
transcript is truncated — if it fails, nothing is resent, so the conversation
and the design stay in agreement. A partial rollback (`complete: false`) still
proceeds but reports what it couldn't remove.

**`design` is the safety interlock, not decoration.** `marker` is only a
timeline index, so applied to a document other than the one the baseline came
from it deletes whatever happens to sit past that index — potentially work this
system never created. Build something, switch documents, then edit that earlier
message, and the revert would fire against the newly active design. The add-in
compares the recorded document name and **refuses** on a mismatch, changing
nothing. A request without `design` (a client older than the check) is allowed
through and logged.

## The dot-wave background

`#waves` is a decorative canvas filling `.main`, painting a grid of dots that
bob on three summed sine waves. It's `aria-hidden` + `pointer-events:none` and
owns no state anything else reads, so it can be deleted without touching the
rest of the file. Because it's absolutely positioned, `.main`'s in-flow
children carry `position:relative; z-index:1` to stay above it.

Things that were deliberate:

- Dots are batched into **alpha buckets** — one `Path2D` and one `fill()` per
  bucket, rather than a fillStyle change per dot. A full-screen field is ~0.2ms
  a frame that way.
- It sizes off a **`ResizeObserver`**, not `window.resize`: collapsing the
  sidebar changes `.main`'s width without a window resize.
- The loop stops on `visibilitychange`, and the per-frame step is capped, so
  coming back from a long background stint resumes the wave instead of
  teleporting it forward.
- `prefers-reduced-motion` paints a **single still frame** — the dots stay, the
  motion doesn't.
- `.main` gets a `chatting` class (set alongside `.thread`'s `empty` in
  `renderThread`) that drops the canvas to 38% opacity once there's a
  transcript, so a moving field never competes with text.

## Testing the UI

`python gui_server.py --demo` (or `desktop.py --demo`) runs a scripted pipeline —
no NVIDIA key or Fusion needed — that emits a realistic event sequence including
a geometry review that fails, gets critiqued, and passes. Use it to verify UI
changes end to end.

Two things in that sequence are there to reach UI surfaces nothing else could,
and both go through the real code path rather than faked events:

- **It pauses for an answer** partway through, driving `setPauseUI()`, the
  composer swap and the a11y announcement via the real `pipeline.ask_user`.
- **The first build stalls.** Five scripts fail in a row on the hole cut and the
  harness stops the build, which is the only way to see `build_stalled`
  rendered. It also makes the demo *coherent*: the inspector's next line is
  "only 1 mounting hole present", and before the stall existed the demo asserted
  a missing feature with nothing on screen explaining where it went. Five is
  `pipeline.STALL_CONSECUTIVE_FAILURES`, not a number picked for the demo — if
  you retune the threshold, retune this too or the demo teaches a wrong one.
