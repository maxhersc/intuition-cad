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
  `state`, `render`, `verdict`, `proposals`, `requirements`, `plan`,
  `materials_plan`, `build_done`, `note`, `escalation`, `pause`,
  `pause_answered`, `pipeline_done`, `cancelled`, `error`, plus
  `busy`/`idle`/`connected`. **If you add an event kind in `pipeline.py`, add a
  case in `handle()` here** or it's silently ignored.
- **User input goes back** via `POST /api/message` `{text, history, image?}`,
  pauses via `POST /api/answer` `{text}`, and a running pipeline is stopped via
  `POST /api/cancel` `{}`. `GET /api/render` serves the latest render. `image`
  is an optional reference photo the user attaches with the `+` button in the
  composer, sent as a `data:` URL; the server decodes it to
  `llm.REFERENCE_PATH`, forces the design path (skipping triage), and shows it to
  the requirements agent's vision model.
- One run at a time server-side; a second message while busy gets a 409.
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
`done` / `cancelled` / `error`, and once finished, `summary` / `meta` /
`renderURL`), `error`.

- **Chats persist in `localStorage`** under key `aicad.v2`
  (`{chats, activeId, sidebarOpen}`). They survive reload/restart, per browser
  (or per WKWebView data store in the desktop app).
- Render images are **not** persisted (too big for localStorage) — a completed
  run keeps its render only for the current session, via a blob URL. A `user`
  item's attached reference photo (`imageURL`) is stripped on save for the same
  reason, so it too shows only for the current session.
- Rendering re-renders the active chat from items on each event; expand state and
  scroll position are preserved. Keep that in mind before switching to
  incremental DOM mutation.

## Testing the UI

`python gui_server.py --demo` (or `desktop.py --demo`) runs a scripted pipeline —
no NVIDIA key or Fusion needed — that emits a realistic event sequence including
a geometry review that fails, gets critiqued, and passes. Use it to verify UI
changes end to end.
