"""The Mac app's way into the pipeline: JSON Lines over stdin and stdout.

    python gui_bridge.py

The SwiftUI app (`gui/`) launches this once per session and never imports
anything: it writes one JSON command per line to stdin and reads one JSON event
per line from stdout. Everything a run does already arrives through
`runtime.emit` and `runtime.set_ask_handler`, the two hooks `tui.py` renders
from, so this module is the same thing `tui.Shell` is minus the drawing — the
pipeline itself does not change.

STDOUT BELONGS TO THE PROTOCOL, AND NOTHING ELSE MAY WRITE TO IT. `llm.console`
is a rich Console that prints to whatever stdout is at the moment it prints, so
one stray line from anywhere in the pipeline would land in the middle of the
event stream and break the reader. The first thing this module does, BEFORE it
imports anything that could print, is keep a private duplicate of the real
stdout for the protocol and point file descriptor 1 at stderr — which also
catches output from C extensions and subprocesses, which a `sys.stdout` swap
alone would not. The app shows stderr in its log window.

Commands (app -> bridge), one object per line:

    {"cmd": "hello"}                      -> ready, ledger
    {"cmd": "input", "session": id, "text": str, "image": path|null,
     "image_kind": "photo"|"sketch"|"annotation" (default "photo"),
     "selection": [face descriptor, ...] (the faces picked on the part),
     "board": {format, items, links} (the user's whiteboard, CANVAS_BOARD.md
              section 3, no photo bytes; with "image_kind": "board" when the
              image is the board's picture),
     "history": [...], "demo": bool,
     "project": path|null,
     "mentions": [...]}                   -> a run (or a chat reply); with a
                                             project, its results are also
                                             copied into that folder.
                                             `mentions` is what the user
                                             pointed at with @; see
                                             `mentions.py`
    {"cmd": "answer", "text": str}        -> unblocks a clarifying question
    {"cmd": "stop"} / {"cmd": "pause"} / {"cmd": "resume"}
    {"cmd": "set", "keep_awake": bool, "effort": "low"|"medium"|"high"}
                                          (effort: the app's model switcher,
                                          Haiku / Sonnet / Opus, between runs;
                                          answers with `provider`)
    {"cmd": "set", "provider": id, "model": id}
                                          (the message box's picker: a model of
                                          any provider that is ready, between
                                          runs; remembered. Answers `provider`)
    {"cmd": "provider_add", "name": str, "base_url": str, "key": str|null}
    {"cmd": "provider_edit", "id": str, "name"?, "base_url"?, "key"?,
     "clear_key"?: bool, "models"?: [str]}
    {"cmd": "provider_remove", "id": str} / {"cmd": "provider_refresh", "id": str}
                                          -> provider_result {ok, message, id},
                                             then provider. Settings > Models:
                                             the providers, their keys (never
                                             sent back) and their model lists
                                             (`provider_store.py`).
    {"cmd": "backend", "which": "kernel"} -> cad, then ready. Intuition CAD builds
                                             in its own CAD only; asking for
                                             Fusion is a notice saying it
                                             was removed.
    {"cmd": "refresh"}                    -> ready, ledger again
    {"cmd": "export", "session": id, "format": "step"|"stl"|"3mf",
     "name": str, "project": path|null, "path": path|null}
                                          -> exported: the part as a file,
                                             named after the design in its
                                             project folder, or at the path
                                             a save panel chose. A refusal
                                             is `exported` with ok false.
    {"cmd": "save_design", "session": id, "name": str,
     "project": path|null, "path": path|null}
                                          -> design_saved: the design as its
                                             `.athena` file (DESIGN_FILES.md).
                                             A run also does this when it ends.
    {"cmd": "open_design", "session": id|null, "file": path}
                                          -> design_opening, mesh,
                                             design_opened: replay the file's
                                             recipe into the kernel. A step
                                             that fails is named, and the file
                                             is left as it was.
    {"cmd": "edit_decision", "session": id, "edit": id,
     "decision": "accept"|"reject"|"revert", "to": "after"|"before"
     (revert only, default "after"), "project": path|null}
                                          -> edit_decided, then edit_history
                                             (and state, render and mesh when
                                             the part went back). The user's
                                             answer to an `edit` (FRONTIER.md
                                             6.10): accept keeps it, reject
                                             puts the part and the recipe back
                                             as the edit found them, revert
                                             goes to any earlier edit. The
                                             part is put back by replaying a
                                             recipe, no model. A decision that
                                             cannot be carried out is not
                                             recorded; `edit_decided` says why.
    {"cmd": "edit_history", "session": id}
                                          -> edit_history: every edit of the
                                             design, oldest first.
    {"cmd": "hand_edit", "session": id, "kind": "parameter"|"slot"|"move"|"rotate",
     ...the kind's fields, "project": path|null}
                                          -> hand_edited {edit_kind, ok, message,
                                             edit}, then the pipeline's
                                             `edit` (accept, reject and undo
                                             work as for an agent's edit).
                                             parameter: name, value. slot:
                                             entry, slot, value. move: body,
                                             dx, dy, dz. rotate: body, axis,
                                             degrees, about [x, y, z]|null.
                                             The person's edit of the same
                                             recipe (hand_edit.py): no model.
                                             A refusal is `ok` false with the
                                             reason, and the part is unchanged.

    {"cmd": "git", "op": str, "project": path, ...}
                                          -> git {op, project, ok, message, data}
        The Project page (GITHUB.md, `git_bridge.py`): status, log, commit,
        branches, merge, push, pull, publish, pull requests, issues,
        releases, people; `op: "part"` -> git_part {sha, path, mesh} draws a
        design as it was at a commit. A switch, pull or merge that changed
        design files is followed by git_designs_changed {paths}.
    {"cmd": "library", "project": path|null}
                                          -> library: every parts-library
                                             entry, grouped as the Library
                                             page lists them
                                             (`library_page.catalogue`), and
                                             `meshes`, the previews already
                                             built; the cards' missing ones
                                             are then built ahead of time.
    {"cmd": "library_item", "id": str, "project": path|null}
                                          -> library_item: one entry's
                                             numbers, each with its sources.
    {"cmd": "library_mesh", "id": str}    -> library_mesh {id, ok, path,
                                             message}: the entry's solid as a
                                             mesh file, built in no document
                                             by a kernel of the Library's own
                                             (never the design's) and kept, so
                                             it is built once. Queued; the
                                             newest request is built first.
    {"cmd": "workspace", "project": path}  -> workspace {project, components,
                                             notes}: what the project shares
                                             (PROJECT_WORKSPACE.md): its
                                             components (`components.card`)
                                             and its markdown notes.
    {"cmd": "component_mesh", "project": path, "id": str}
                                          -> library_mesh {id: "component:
                                             <project>|<id>", ok, path}: a
                                             component's solid as a mesh,
                                             built like a library preview.
    {"cmd": "library_add", "description": str, "project": path|null}
                                          -> library_progress (each step),
                                             library_added {ok, id, message,
                                             left_out}, then library again.
                                             A new item for the user's own
                                             library (`library_add.py`):
                                             researched, every number from a
                                             page that states it.

Events (bridge -> app): every `runtime.emit` event, stamped with the session
it belongs to, plus the bridge's own — `ready`, `ledger`, `run_state`, `chat`,
`run_meta`, `project_export`, `finished`, `failed`, `provider`, `provider_result`, `cad`, `exported`,
`design_saved`, `design_opening`, `design_opened`, `edit_decided`, `hand_edited`,
`notice`;
the pipeline's `edit` (a change just made, with its diff) and `edit_history`
(every edit and what the user did with it) travel as they are. A `stage` event gains a
`display` label (the user-facing name `tui._STAGE_NAMES` already defines), a
`state` event is reduced to what a screen shows plus the `+N −M` feature delta,
and a `render` event gains the image paths.

ON INTUITION CAD'S OWN KERNEL the app draws the part itself. Every `state` event is
followed by a `mesh` event naming a file of triangles (`latest_mesh.json`),
which the kernel wrote and this module moved into place whole, so the app
never reads a half-written one.
"""

from __future__ import annotations

import atexit
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path


def _claim_stdout():
    """Keep the real stdout for the protocol; send everything else to stderr."""
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(proto_fd, "w", buffering=1, encoding="utf-8")


PROTOCOL = _claim_stdout()
PROTOCOL_VERSION = 1

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import paths  # noqa: E402 — first: it stops bytecode being written into the app
import backend  # noqa: E402 — must follow _claim_stdout
import board as board_mod  # noqa: E402
import components  # noqa: E402
import design_store  # noqa: E402
import edit_record  # noqa: E402
import exports  # noqa: E402
import filepicker  # noqa: E402
import git_bridge  # noqa: E402
import hand_edit  # noqa: E402
import keepawake  # noqa: E402
import kernel_client  # noqa: E402
import ledger  # noqa: E402
import library_add  # noqa: E402
import library_page  # noqa: E402
import llm  # noqa: E402
import provider_store  # noqa: E402
import providers  # noqa: E402
import parts_library  # noqa: E402
import pipeline  # noqa: E402
import recipe_runs  # noqa: E402
import runtime  # noqa: E402
import session as design_session  # noqa: E402
import mentions as mentions_mod  # noqa: E402
import workspace_tools  # noqa: E402
import projects  # noqa: E402
import tui  # noqa: E402 — for its stage names and the scripted demo

#: How much of a run's `summary.txt` travels with a ledger row. The app shows
#: it for runs made before the app existed, where it is the only record.
SUMMARY_CHARS = 6000
#: Ledger rows sent at startup. The sidebar lists them; older ones stay in
#: `self_correction_logs/` where `python ledger.py` can still read them.
LEDGER_ROWS = 60
#: The triangles the app draws the part from, on Intuition CAD's own kernel.
MESH_PATH = paths.runtime_dir() / "latest_mesh.json"
#: How long the Library's own preview kernel is kept with nothing to build.
PREVIEW_KERNEL_IDLE_SECONDS = 120
#: A placeholder is a key someone was told to replace. Reading it as a key
#: would let the app say "ready" and then fail every agent call.
PLACEHOLDER_KEYS = {"", "nvapi-your-key-here", "sk-ant-your-key-here"}


class Bridge:
    def __init__(self) -> None:
        self._write_lock = threading.Lock()
        self.session: str | None = None
        self.worker: threading.Thread | None = None
        self.answers: list[str] = []
        self._answer_ready = threading.Condition()
        self.awaiting = False
        self.keep_awake = True
        self.keeper = keepawake.Keeper()
        self._timeline: int | None = None
        self._mesh_version = 0
        #: The run folders this turn created, and the project folder (if any)
        #: their results are copied into once the turn is over.
        self._run_dirs: list[Path] = []
        self._project: str | None = None
        #: The Library page's 3-D previews, built one at a time on a thread of
        #: their own so a slow one never holds up a Stop.
        self._library_jobs: list[str] = []
        #: Previews built ahead of time, in the order the page lists them.
        self._library_warm: list[str] = []
        self._library_ready = threading.Condition()
        self._library_thread: threading.Thread | None = None
        self._preview: kernel_client.Kernel | None = None
        #: The Project page's git and GitHub (`git_bridge.py`), on threads of its own.
        self.git = git_bridge.GitBridge(self)
        #: The model providers the person has added, their keys and the one in
        #: use (`provider_store.py`); keys are put in the environment now, so
        #: the first call reads them. The saved choice is applied once the app
        #: says hello (`restore_provider`).
        self.providers_state = provider_store.load()
        provider_store.apply_keys(self.providers_state)
        self._provider_restored = False

    # ── output ───────────────────────────────────────────────────────────

    def send(self, kind: str, **data) -> None:
        event = {"kind": kind, "t": time.time(), **data}
        line = json.dumps(event, default=str, ensure_ascii=False)
        with self._write_lock:
            PROTOCOL.write(line + "\n")
            PROTOCOL.flush()

    def sink(self, ev: dict) -> None:
        """`runtime.set_event_sink` target: reshape, stamp, forward."""
        ev = dict(ev)
        kind = ev.pop("kind", "")
        ev["session"] = self.session
        if kind == "stage":
            label = str(ev.get("label", ""))
            ev["display"] = tui._STAGE_NAMES.get(label, label)
        elif kind == "state":
            ev = self._state(ev)
        elif kind == "render":
            ev["path"] = str(llm.RENDER_PATH) if llm.RENDER_PATH.exists() else None
            sheet = llm.REVIEW_SHEET_PATH
            ev["sheet"] = str(sheet) if sheet.exists() else None
        elif kind == "pause":
            self.send("run_state", state="waiting", session=self.session)
        elif kind == "pause_answered":
            self.send("run_state", state="running", session=self.session)
        self.send(kind, **ev)
        if kind == "state":
            self.send_mesh()

    def send_mesh(self, design: str | None = None) -> None:
        """After a state: the triangles of the design as it now stands.

        *design* is the one to tessellate; it defaults to the session this
        turn is for. A design just opened from its file is not a turn's.

        The kernel writes the file under another name and it
        is moved into place in one step, because the app reads it the moment
        the event arrives. Best-effort: a view that could not be refreshed
        must not end a run, so a failure is a notice and nothing more.
        """
        try:
            scratch = MESH_PATH.with_suffix(".writing.json")
            reply = llm.send_request_to_fusion("mesh", path=str(scratch),
                                               timeout=60,
                                               design=design or self.session)
            info = reply.get("mesh") or {}
            if reply.get("status") != "success" or not scratch.exists():
                return
            os.replace(scratch, MESH_PATH)
            self._mesh_version += 1
            self.send("mesh", session=design or self.session,
                      path=str(MESH_PATH), bodies=int(info.get("bodies") or 0),
                      version=self._mesh_version)
        except pipeline.PipelineCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 — the view is an enhancement
            self.send("notice", session=self.session,
                      text=f"The 3-D view could not be refreshed: {exc}")

    def _state(self, ev: dict) -> dict:
        """The part of a state a screen shows, plus the feature delta.

        The delta is the TUI's `+N −M` counter, computed here so the app and
        the terminal cannot disagree about it: Fusion's timeline length is the
        feature count, a rise is features added and a fall is the add-in
        rolling a failed script back. The first state of a run is its baseline.
        """
        state = ev.get("state") or {}
        timeline = state.get("timeline")
        added = removed = 0
        length = len(timeline) if isinstance(timeline, list) else None
        if length is not None:
            if self._timeline is not None:
                change = length - self._timeline
                added, removed = max(change, 0), max(-change, 0)
            self._timeline = length
        bodies = [{"name": b.get("name", ""),
                   "volume_cm3": b.get("volume_cm3"),
                   "component": b.get("component")}
                  for b in state.get("bodies") or [] if isinstance(b, dict)]
        parameters = [{"name": p.get("name", ""),
                       "expression": p.get("expression") or p.get("value_mm")}
                      for p in state.get("parameters") or [] if isinstance(p, dict)]
        return {"session": ev.get("session"), "added": added, "removed": removed,
                "timeline": length, "bodies": bodies, "parameters": parameters}

    # ── status ───────────────────────────────────────────────────────────

    def provider_info(self) -> dict:
        p = llm.ACTIVE
        info = {"name": p.name, "host": p.host, "short": p.short(),
                "model": p.model, "vision_model": p.vision_model,
                "key_ok": self.key_ok(),
                # Every provider the person has added, with its models and
                # whether it is ready; never a key (`provider_store.describe`).
                "providers": provider_store.describe(self.providers_state),
                "active": {"provider": p.name, "model": p.model}}
        if p.kind == "anthropic":
            # What the app's model switcher offers, from the table (never a name
            # written twice), and which one is on.
            info["effort"] = p.effort
            info["efforts"] = [{"effort": e, "model": providers.ANTHROPIC_MODELS.agent(e)}
                               for e in providers.EFFORTS]
            info["pinned"] = bool((os.environ.get("AI_CAD_MODEL") or "").strip())
        return info

    def set_effort(self, value: str) -> None:
        """The older model switcher: low / medium / high, i.e. Haiku / Sonnet /
        Opus, on Claude. It is `choose_model` with Claude's model at that level."""
        if value not in providers.EFFORTS:
            self.send("notice", session=self.session, text=f"Unknown model level {value!r}.")
            self.send("provider", provider=self.provider_info())
            return
        self.choose_model(provider_store.ANTHROPIC_ID, providers.ANTHROPIC_MODELS.agent(value))

    def choose_model(self, provider_id: str, model: str) -> None:
        """The message box's picker: a model of any provider that is ready.
        Between runs only (a run's agents read the provider as they go), and
        remembered across launches."""
        try:
            if self.worker is not None:
                raise provider_store.ProviderError("Wait for the run to finish to change the model.")
            target = provider_store.select(self.providers_state, provider_id, model)
            llm.use_provider(provider_store.build_provider(target, model))
            if target["kind"] == "anthropic":
                os.environ[providers.EFFORT_ENV] = llm.ACTIVE.effort
            provider_store.save(self.providers_state)
        except provider_store.ProviderError as exc:
            self.send("notice", session=self.session, text=str(exc))
        self.send("provider", provider=self.provider_info())

    def restore_provider(self) -> None:
        """Once, at the app's hello: put back the provider and model the person
        last chose. Skipped when the environment names a host outright
        (`AI_CAD_PROVIDER=nvidia`, the one agent), and a provider that is no
        longer ready (its key was removed) leaves Claude in force."""
        if self._provider_restored:
            return
        self._provider_restored = True
        if providers.provider_selected() != providers.ANTHROPIC:
            return
        active = self.providers_state["active"]
        try:
            target = provider_store.entry(self.providers_state, active["provider"])
            if target["kind"] == "anthropic" and not active["model"]:
                return
            if not provider_store.ready(target):
                return
            provider_store.select(self.providers_state, target["id"], active["model"])
            llm.use_provider(provider_store.build_provider(target, active["model"]))
        except provider_store.ProviderError:
            return

    # ── the provider list (Settings > Models) ───────────────────────────

    def provider_result(self, ok: bool, message: str, provider_id: str | None = None) -> None:
        self.send("provider_result", ok=ok, message=message, id=provider_id)
        self.send("provider", provider=self.provider_info())

    def provider_command(self, cmd: dict) -> None:
        """add / edit / remove / refresh one provider. Each answers with
        `provider_result` (a sentence for the pane) and then `provider`.
        The list changes while a run is going; only choosing a model waits."""
        name = cmd.get("cmd")
        state = self.providers_state
        try:
            if name == "provider_add":
                new = provider_store.add_provider(
                    state, str(cmd.get("name", "")), str(cmd.get("base_url", "")),
                    needs_key=bool(str(cmd.get("key") or "").strip()))
                if str(cmd.get("key") or "").strip():
                    provider_store.set_key(new, str(cmd["key"]))
                provider_store.save(state)
                self.provider_result(True, f"Added {new['name']}.", new["id"])
                self.refresh_models(new["id"], quiet=True)
            elif name == "provider_edit":
                target = provider_store.entry(state, str(cmd.get("id", "")))
                said = []
                if cmd.get("name") is not None or cmd.get("base_url") is not None:
                    provider_store.update_provider(state, target["id"], cmd.get("name"), cmd.get("base_url"))
                    said.append("Saved.")
                if cmd.get("key") is not None:
                    provider_store.set_key(target, str(cmd["key"]))
                    said.append(f"{target['name']}'s key is saved.")
                if cmd.get("clear_key"):
                    provider_store.clear_key(target)
                    said.append(f"{target['name']}'s key is removed.")
                if isinstance(cmd.get("models"), list):
                    provider_store.set_models(state, target["id"], [str(m) for m in cmd["models"]])
                    said.append("Models saved.")
                provider_store.save(state)
                self.provider_result(True, " ".join(said) or "Nothing to change.", target["id"])
                if cmd.get("key") is not None and target["kind"] == "openai":
                    self.refresh_models(target["id"], quiet=True)
            elif name == "provider_remove":
                gone = provider_store.entry(state, str(cmd.get("id", "")))
                if self.worker is not None and state["active"]["provider"] == gone["id"]:
                    raise provider_store.ProviderError("That provider is in use: wait for the run to finish.")
                was_active = state["active"]["provider"] == gone["id"]
                provider_store.remove_provider(state, gone["id"])
                provider_store.save(state)
                if was_active:
                    llm.use_provider(provider_store.build_provider(provider_store.entry(state, provider_store.ANTHROPIC_ID), ""))
                self.provider_result(True, f"Removed {gone['name']}.", gone["id"])
            elif name == "provider_refresh":
                self.refresh_models(str(cmd.get("id", "")))
        except provider_store.ProviderError as exc:
            self.provider_result(False, str(exc), str(cmd.get("id") or "") or None)

    def refresh_models(self, provider_id: str, quiet: bool = False) -> None:
        """Ask the provider for its model list, on a thread so a slow or dead
        host never holds up the app. *quiet* keeps a failure out of the pane
        (a provider just added with no key yet is not an error)."""
        try:
            target = provider_store.entry(self.providers_state, provider_id)
        except provider_store.ProviderError as exc:
            self.provider_result(False, str(exc), provider_id)
            return

        def work() -> None:
            try:
                ids = provider_store.fetch_models(target)
                provider_store.set_available(self.providers_state, provider_id, ids)
                provider_store.save(self.providers_state)
                chosen = len(target["models"])
                self.provider_result(
                    True, f"{len(ids)} chat models from {target['name']}. "
                    + (f"{chosen} in the model menu." if chosen else "Tick the ones you want in the model menu."),
                    provider_id)
            except provider_store.ProviderError as exc:
                if quiet:
                    self.send("provider", provider=self.provider_info())
                else:
                    self.provider_result(False, str(exc), provider_id)
            except Exception as exc:  # noqa: BLE001 — a thread must never die silently
                self.provider_result(False, f"Could not list {target['name']}'s models: {exc}", provider_id)

        self.spawn(work, "provider-models")

    def spawn(self, work, name: str) -> None:
        """Run *work* on a thread of its own. A method so a test can run it inline."""
        threading.Thread(target=work, daemon=True, name=name).start()

    def key_ok(self) -> bool:
        keys = llm.ACTIVE.key_env
        if not keys:
            return True         # a host that needs no key
        return any(os.environ.get(k, "").strip() not in PLACEHOLDER_KEYS for k in keys)

    def cad_info(self) -> dict:
        """Which CAD a run builds in, and whether Intuition CAD's own is there.

        On the kernel there is nothing to open and nothing to install into,
        so the only thing that can be missing is the kernel itself.
        """
        found = kernel_client.find_kernel()
        # The picker's rows come from `backend.choices`: the app draws what
        # it is sent, so a CAD is called the same thing in its menu, in
        # Settings and by the terminal's `/cad`.
        return {"backend": backend.name(), "kernel_found": found is not None,
                "kernel": str(found) if found else None,
                "hint": "" if found else kernel_client.install_hint(),
                "choices": backend.choices()}

    def ready(self) -> None:
        self.restore_provider()
        self.send("ready", version=PROTOCOL_VERSION, root=str(ROOT),
                  python=sys.executable, provider=self.provider_info(),
                  key_ok=self.key_ok(),
                  cad=self.cad_info(),
                  keep_awake=self.keep_awake,
                  running=self.worker is not None, session=self.session)

    def send_ledger(self) -> None:
        rows = []
        for r in ledger.read(llm.LOG_DIR)[-LEDGER_ROWS:]:
            summary = ""
            try:
                summary = (llm.LOG_DIR / r.run / "summary.txt").read_text(
                    encoding="utf-8")[:SUMMARY_CHARS]
            except OSError:
                pass
            rows.append({"run": r.run, "at": r.at, "brief": r.brief,
                         "ended": r.ended, "stage": r.stage,
                         "seconds": r.seconds, "tokens": r.tokens,
                         "bodies": r.bodies, "dir": str(llm.LOG_DIR / r.run),
                         "summary": summary})
        self.send("ledger", rows=rows)

    # ── runs ─────────────────────────────────────────────────────────────

    def ask(self, question: str) -> str:
        """`runtime.set_ask_handler` target: wait for the app's answer.

        A stop while waiting returns an empty answer, which the pipeline
        replaces with its "use your best judgement" line and then stops at its
        very next checkpoint — the same path the TUI takes.
        """
        with self._answer_ready:
            self.awaiting = True
            try:
                while not self.answers and not llm._cancel_flag.is_set():
                    self._answer_ready.wait(timeout=0.25)
                return self.answers.pop(0) if self.answers else ""
            finally:
                self.awaiting = False

    def _run(self, session: str, text: str, image: str | None,
             history: list, demo: bool, project: str | None = None,
             mentions: list | None = None, image_kind: str = "photo",
             selection: list | None = None, board: dict | None = None,
             chat_kind: str | None = None) -> None:
        llm.reset_cancel()
        llm.reset_tokens()
        self._timeline = None
        self._run_dirs = []
        self._project = project
        runtime.use_project(project)
        runtime.use_chat_kind(chat_kind)
        if self.keep_awake:
            result = self.keeper.start()
            if not result.active:
                self.send("notice", session=session, text=result.message)
        try:
            reference = None
            referenced = mentions_mod.resolve(mentions, project)
            for note in referenced.notes:
                self.send("notice", session=session, text=note)
            if board and not demo:
                # Said before the run, so the user is never left thinking a note
                # the agent was not sent was one it considered.
                refused = board_mod.problem(board)
                kept = board_mod.normalize(board)
                for note in (refused, board_mod.not_shown_note(kept)):
                    if note:
                        self.send("notice", session=session, text=note)
                if not kept:
                    board = None
            if referenced.text and not demo:
                text = text + referenced.text
            if referenced.image is not None and not image:
                image = str(referenced.image)
            if image:
                attached = filepicker.attach(image, llm.REFERENCE_PATH)
                if attached.error:
                    self.send("notice", session=session,
                              text=f"The photo was not attached: {attached.error}")
                else:
                    reference = Path(attached.path)
            if demo:
                tui.run_demo(text, self.sink, pipeline,
                             session=runtime.get_session(session))
                reply = None
            else:
                # Only a drawing says what it is; a photo is the default, and
                # a caller that predates the canvas is called exactly as before.
                kind = {"image_kind": image_kind} if reference and image_kind != "photo" else {}
                if selection:
                    kind["selection"] = selection
                if board:
                    kind["board"] = board
                reply = pipeline.handle_input(text, history, reference_image=reference,
                                             session=session, **kind)
            if reply:
                self.send("chat", session=session, text=reply)
            self.send("finished", session=session, history=history,
                      tokens=llm.tokens_used())
        except pipeline.PipelineCancelled:
            self.send("failed", session=session, cancelled=True,
                      message="Stopped.", history=history)
        except pipeline.PipelineError as exc:
            self.send("failed", session=session, cancelled=False,
                      message=str(exc), history=history)
        except Exception as exc:  # noqa: BLE001 — top-level worker guard
            traceback.print_exc()
            self.send("failed", session=session, cancelled=False,
                      message=f"{type(exc).__name__}: {exc}", history=history)
        finally:
            # In the finally for the reason tui.Shell gives: a run that died
            # on an error must not leave the machine awake as its legacy.
            self.keeper.stop()
            self._export_to_project(session)
            if not demo:
                self._save_design(session, project, request=text)
            self.session = None
            self.worker = None
            self.send("run_state", state="idle", session=session)

    def _log_dir_hook(self):
        """Report each run's log folder, so the app can open it later."""
        original = llm.create_run_log_dir

        def create(user_prompt: str) -> Path:
            run_dir = original(user_prompt)
            self._run_dirs.append(run_dir)
            self.send("run_meta", session=self.session, run=run_dir.name,
                      dir=str(run_dir))
            return run_dir
        llm.create_run_log_dir = create

    def _export_to_project(self, session: str) -> None:
        """Copy this turn's results into the project folder, when there is one.

        Runs in `_run`'s `finally`, so it also covers a stopped or failed run:
        what a cancelled run got as far as is still worth having. Reported
        rather than raised, for the reason `projects` gives.
        """
        if not self._project:
            return
        for run_dir in self._run_dirs:
            try:
                saved = projects.export_run(run_dir, self._project)
            except projects.ProjectError as exc:
                self.send("notice", session=session, text=str(exc))
            except Exception as exc:  # noqa: BLE001 — a copy must not end the turn
                self.send("notice", session=session,
                          text=f"Could not save this run to the project folder: {exc}")
            else:
                self.send("project_export", session=session, dir=str(saved))

    def _save_design(self, session: str, project: str | None, request: str = "") -> None:
        """Write the design's `.athena` file when the turn that just ended left
        a part (DESIGN_FILES.md). Runs in `_run`'s `finally`, like the project
        export beside it, which is where every turn's design state is saved
        (a run, a fast-path edit, a rewind, an amend and an undo all go
        through `handle_input`). A turn that changed nothing writes nothing
        (`design_store.save` finds the file already holds this design); a
        design with no recipe yet is not an error, so it is silent."""
        sess = runtime.get_session(session)
        if not sess.recipe:
            return
        try:
            saved = design_store.save(sess, folder=project)
        except Exception as exc:  # noqa: BLE001 — a save must not end the turn
            self.send("notice", session=session,
                      text=f"Could not save the design file: {exc}")
            return
        self._report_saved(session, saved)
        if saved.wrote:
            design_session.save_current(sess, llm.LOG_DIR)
            self._commit_design(session, sess, saved.path, project, request)

    def _commit_design(self, session: str, sess, file: str | None,
                       project: str | None, request: str) -> None:
        """The automatic commit after a change (GITHUB.md §9, Q5). Only in a
        project that is tracked; a failure is a notice and never ends a turn."""
        try:
            sha = git_bridge.auto_commit(sess, file, project, request)
        except Exception as exc:  # noqa: BLE001 — a commit must not end the turn
            self.send("notice", session=session, text=f"Could not commit the change: {exc}")
            return
        if sha:
            self.send("git", op="committed", project=project, ok=True, message="",
                      data={"sha": sha, "file": file})
            self.git.handle({"op": "status", "project": project})

    def _report_saved(self, session: str, saved) -> None:
        self.send("design_saved", session=session, ok=saved.ok,
                  message=saved.message, path=saved.path, wrote=saved.wrote)
        if not saved.ok:
            self.send("notice", session=session, text=saved.message)

    # ── commands ─────────────────────────────────────────────────────────

    def handle(self, cmd: dict) -> None:
        name = cmd.get("cmd")
        if name in ("hello", "refresh"):
            self.ready()
            self.send_ledger()
        elif name == "input":
            self.start(cmd)
        elif name == "answer":
            with self._answer_ready:
                self.answers.append(str(cmd.get("text", "")))
                self._answer_ready.notify_all()
        elif name == "stop":
            if self.worker is None:
                self.send("notice", text="Nothing is running.")
                return
            llm.request_cancel()
            with self._answer_ready:
                self._answer_ready.notify_all()
        elif name == "pause":
            if self.worker is not None:
                llm.request_pause()
                self.send("run_state", state="paused", session=self.session)
        elif name == "resume":
            if self.worker is not None:
                llm.resume()
                self.send("run_state",
                          state="waiting" if self.awaiting else "running",
                          session=self.session)
        elif name == "set":
            if "keep_awake" in cmd:
                self.keep_awake = bool(cmd["keep_awake"])
            if "provider" in cmd and "model" in cmd:
                self.choose_model(str(cmd["provider"]), str(cmd["model"]))
            elif "effort" in cmd:
                self.set_effort(str(cmd["effort"]))
        elif name in ("provider_add", "provider_edit", "provider_remove", "provider_refresh"):
            self.provider_command(cmd)
        elif name == "backend":
            self.switch_backend(str(cmd.get("which", "")))
        elif name == "export":
            self.export(cmd)
        elif name == "save_design":
            self.save_design(cmd)
        elif name == "open_design":
            self.open_design(cmd)
        elif name == "edit_decision":
            self.edit_decision(cmd)
        elif name == "edit_history":
            self.edit_history(cmd)
        elif name == "hand_edit":
            self.hand_edit(cmd)
        elif name == "library":
            self.library(cmd)
        elif name == "library_item":
            self.library_item(cmd)
        elif name == "library_mesh":
            self.library_mesh(cmd)
        elif name == "workspace":
            self.workspace(cmd)
        elif name == "component_mesh":
            project, cid = str(cmd.get("project") or ""), str(cmd.get("id") or "")
            if project and cid:
                self._queue_previews([f"component:{project}|{cid}"], warm=False)
        elif name == "library_add":
            self.library_add(cmd)
        elif name == "git":
            self.git.handle(cmd)
        else:
            self.send("notice", text=f"Unknown command {name!r}.")

    def start(self, cmd: dict) -> None:
        if self.worker is not None:
            self.send("notice", session=cmd.get("session"),
                      text="Another design is running. Stop it before starting this one.")
            return
        session = str(cmd.get("session") or "")
        history = cmd.get("history")
        if not isinstance(history, list):
            history = []
        project = cmd.get("project")
        project = project if isinstance(project, str) and project else None
        self.session = session
        with self._answer_ready:
            self.answers.clear()
        self.send("run_state", state="running", session=session)
        self.worker = threading.Thread(
            target=self._run, daemon=True,
            args=(session, str(cmd.get("text", "")), cmd.get("image"),
                  history, bool(cmd.get("demo")), project, cmd.get("mentions"),
                  str(cmd.get("image_kind") or "photo"),
                  cmd.get("selection") if isinstance(cmd.get("selection"), list) else None,
                  cmd.get("board") if isinstance(cmd.get("board"), dict) else None,
                  str(cmd.get("chat_kind") or "") or None))
        self.worker.start()

    def workspace(self, cmd: dict) -> None:
        """What a project shares, for the app's new-chat screen."""
        project = str(cmd.get("project") or "")
        self.send("workspace", project=project,
                  components=[components.card(r) for r in components.load_all(project)],
                  notes=workspace_tools.list_notes(project))

    def switch_backend(self, which: str) -> None:
        """Choose the CAD the next run builds in.

        `backend.choose` decides, and the terminal's `/cad` asks the same
        function: refused mid-run, refused for a CAD it has never heard of,
        and refused for Intuition CAD's own when there is none on the machine.
        """
        choice = backend.choose(which, running=self.worker is not None)
        # `cad` is the answer to THIS request, which `ready` cannot be: the
        # app remembers a choice only once it was accepted, and a status
        # event says what is in force without saying whether anything asked.
        self.send("cad", ok=choice.ok, backend=choice.backend,
                  changed=choice.changed, message=choice.message)
        if not choice.ok:
            self.send("notice", text=choice.message)
        # Answered with the status either way: the app redraws its picker
        # from `cad.backend`, so a refusal has to put the picker back.
        self.ready()

    def export(self, cmd: dict) -> None:
        """Write the session's part to a file, and say where it went.

        `exports.export` decides, and the terminal's `/export` asks the same
        function. Answered on this thread, not a worker's: an export takes a
        second, and nothing the app could send meanwhile matters to it.
        """
        session = str(cmd.get("session") or "")

        def text(key: str) -> str | None:
            value = cmd.get(key)
            return value if isinstance(value, str) and value else None

        result = exports.export(
            cmd.get("format"), sess=runtime.get_session(session) if session else None,
            folder=text("project"), path=text("path"), name=text("name"),
            running=self.worker is not None)
        self.send("exported", session=session, ok=result.ok,
                  message=result.message, path=result.path,
                  format=result.format, bytes=result.bytes)

    def save_design(self, cmd: dict) -> None:
        """Write the session's design to its `.athena` file, and say where.

        On this thread, for `export`'s reason: it takes a second."""
        session = str(cmd.get("session") or "")
        if not session:
            self.send("notice", text="Which design? save_design needs a session.")
            return

        def text(key: str) -> str | None:
            value = cmd.get(key)
            return value if isinstance(value, str) and value else None

        saved = design_store.save(
            runtime.get_session(session), folder=text("project"),
            path=text("path"), name=text("name"),
            running=self.worker is not None)
        self._report_saved(session, saved)

    def open_design(self, cmd: dict) -> None:
        """Open a design file: replay its recipe into the kernel.

        On the bridge's one worker, reported as a run is (`run_state`), so the
        app shows the design as busy and refuses a second message into it:
        a recipe of a few dozen steps takes seconds, and a gear train longer.
        """
        session = str(cmd.get("session") or "")
        file = cmd.get("file")
        if not isinstance(file, str) or not file:
            self.send("notice", text="open_design needs a file.")
            return
        if self.worker is not None:
            self.send("notice", session=session or None,
                      text="Another design is running. Stop it before opening this one.")
            return
        self.session = session or None
        self.send("run_state", state="running", session=session)

        def work() -> None:
            try:
                self.send("design_opening", session=session, file=file)
                # `reuse`: selecting a design the kernel already holds is not
                # a reason to replay it.
                # `reload`: the file changed under it (a git switch, pull or
                # merge), so the design is replayed from the file again.
                opened = design_store.open_file(file, reuse=not cmd.get("reload"))
                self.send("design_opened", session=opened.session or session,
                          ok=opened.ok, message=opened.message, path=opened.path,
                          name=opened.name, reused=opened.reused,
                          seconds=opened.seconds)
                if opened.ok and not opened.reused:
                    self.send_mesh(design=opened.session)
                if not opened.ok:
                    self.send("notice", session=session or None,
                              text=opened.message)
            except Exception as exc:  # noqa: BLE001 — worker guard
                traceback.print_exc()
                self.send("notice", session=session or None,
                          text=f"{type(exc).__name__}: {exc}")
            finally:
                self.session = None
                self.worker = None
                self.send("run_state", state="idle", session=session)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def edit_history(self, cmd: dict) -> None:
        """Say every edit of a design and what became of it. Reads, never writes."""
        session = str(cmd.get("session") or "")
        if not session:
            self.send("notice", text="Which design? edit_history needs a session.")
            return
        self.send("edit_history", session=session,
                  edits=edit_record.history(runtime.get_session(session).edits))

    def edit_decision(self, cmd: dict) -> None:
        """Carry out the user's answer to an edit, and say what became of it.

        On the bridge's one worker, reported as a run is (`run_state`): putting
        a part back replays its recipe, which takes seconds on a real part, and
        nothing else may touch the document meanwhile. `recipe_runs.decide_edit`
        decides what each answer means; this only carries it and tells the app.
        """
        session = str(cmd.get("session") or "")
        edit = cmd.get("edit")
        decision = cmd.get("decision")
        if not session or not isinstance(edit, str) or not edit:
            self.send("notice", text="edit_decision needs a session and an edit.")
            return
        if self.worker is not None:
            self.send("edit_decided", session=session, edit=edit,
                      decision=decision, ok=False,
                      message="Another design is running. Stop it before changing this part.")
            return
        to = cmd.get("to") if cmd.get("to") in (edit_record.AFTER, edit_record.BEFORE) \
            else edit_record.AFTER
        project = cmd.get("project")
        project = project if isinstance(project, str) and project else None
        self.session = session
        self.send("run_state", state="running", session=session)

        def work() -> None:
            try:
                self._timeline = None
                result = recipe_runs.decide_edit(session, edit, str(decision or ""), to)
                self.send("edit_decided", session=session, edit=edit,
                          decision=result.decision or decision, ok=result.ok,
                          message=result.message)
                # The part going back emitted its own `state`, which the sink
                # follows with the mesh; the design file is rewritten here.
                if result.ok and decision != edit_record.ACCEPT:
                    self._save_design(session, project,
                                      request=f"{decision} the last change")
            except Exception as exc:  # noqa: BLE001 — worker guard
                traceback.print_exc()
                self.send("edit_decided", session=session, edit=edit,
                          decision=decision, ok=False,
                          message=f"{type(exc).__name__}: {exc}")
            finally:
                self.session = None
                self.worker = None
                self.send("run_state", state="idle", session=session)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def hand_edit(self, cmd: dict) -> None:
        """The person's edit of the recipe (`hand_edit.py`), on the one worker.

        Reported as a run is (`run_state`): it rewinds and replays the part.
        `hand_edit.serve` decides and carries it out; this only tells the app.
        """
        session, kind = str(cmd.get("session") or ""), str(cmd.get("kind") or "")
        if not session:
            self.send("notice", text="hand_edit needs a session.")
            return
        if self.worker is not None:
            self.send("hand_edited", session=session, edit_kind=kind, ok=False,
                      message="Another design is running. Stop it before changing this part.")
            return
        project = cmd.get("project")
        project = project if isinstance(project, str) and project else None
        self.session = session
        self.send("run_state", state="running", session=session)

        def work() -> None:
            try:
                self._timeline = None
                result = hand_edit.serve(pipeline, runtime.get_session(session), kind, cmd)
                self.send("hand_edited", session=session, edit_kind=kind, ok=result.ok,
                          message=result.message, edit=result.edit)
                if result.ok:
                    self._save_design(session, project)
            except Exception as exc:  # noqa: BLE001 — worker guard
                traceback.print_exc()
                self.send("hand_edited", session=session, edit_kind=kind, ok=False,
                          message=f"{type(exc).__name__}: {exc}")
            finally:
                self.session = None
                self.worker = None
                self.send("run_state", state="idle", session=session)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    # ── the Library page ─────────────────────────────────────────────────

    @staticmethod
    def _parts(cmd: dict) -> parts_library.Library:
        project = cmd.get("project")
        return parts_library.library(project if isinstance(project, str) and project else None)

    def library(self, cmd: dict) -> None:
        """Every entry, grouped as the page lists them, with the previews
        already built (`meshes`: id to file), so the page draws them at once.
        Then the cards' previews that are not built yet are queued, so they
        are made before anyone scrolls to them. Reads the library only."""
        lib = self._parts(cmd)
        catalogue = library_page.catalogue(lib)
        built, missing = library_page.previews(lib, catalogue)
        self.send("library", meshes=built, **catalogue)
        self._queue_previews(missing, warm=True)

    def library_item(self, cmd: dict) -> None:
        """One entry's numbers and sources, for the page's detail pane."""
        eid = str(cmd.get("id") or "")
        found = library_page.item(self._parts(cmd), eid)
        self.send("library_item", id=eid, ok=found is not None, item=found,
                  message="" if found else f"The library has no entry {eid!r}.")

    def library_mesh(self, cmd: dict) -> None:
        """Queue one entry's 3-D preview; `library_mesh` answers when built."""
        eid = str(cmd.get("id") or "")
        if eid:
            self._queue_previews([eid], warm=False)

    def _queue_previews(self, ids: list[str], warm: bool) -> None:
        """Asked for (a card on screen, a size chosen) goes first, newest
        first; warming up (every card's, in the order they are listed) after."""
        with self._library_ready:
            for eid in ids:
                if warm:
                    if eid not in self._library_jobs and eid not in self._library_warm:
                        self._library_warm.append(eid)
                elif eid not in self._library_jobs:
                    self._library_jobs.append(eid)
            self._library_ready.notify_all()
            if self._library_thread is None and ids:
                self._library_thread = threading.Thread(target=self._library_loop, daemon=True)
                self._library_thread.start()

    def _library_loop(self) -> None:
        while True:
            with self._library_ready:
                if not self._library_jobs and not self._library_warm:
                    # Nothing left: the preview kernel is let go after a
                    # while, and started again by the next request.
                    self._library_ready.wait(timeout=PREVIEW_KERNEL_IDLE_SECONDS)
                    if not self._library_jobs and not self._library_warm:
                        self._stop_preview_kernel()
                        continue
                eid = (self._library_jobs.pop() if self._library_jobs
                       else self._library_warm.pop(0))
            try:
                ok, path, message = self._build_preview(eid)
            except Exception as exc:  # noqa: BLE001 — one preview must not end the others
                traceback.print_exc()
                ok, path, message = False, None, f"{type(exc).__name__}: {exc}"
            self.send("library_mesh", id=eid, ok=ok, path=path, message=message)

    def _preview_kernel(self) -> kernel_client.Kernel | None:
        """The kernel previews are built in: one of their OWN, not the one a
        design is built in, so a preview never waits behind a replay or a
        running build, and never depends on which CAD the designs use. None
        when no kernel is installed. Started by its first request."""
        if self._preview is None:
            if kernel_client.find_kernel() is None:
                return None
            folder = Path(tempfile.gettempdir()) / f"athena-library-kernel-{os.getpid()}"
            folder.mkdir(parents=True, exist_ok=True)
            self._preview = kernel_client.Kernel(
                autosave=folder / "preview.FCStd", log_path=folder / "kernel.log",
                home=kernel_client.private_home().parent / "kernel-home-library")
            atexit.register(self._stop_preview_kernel)
        return self._preview

    def _stop_preview_kernel(self) -> None:
        kernel = self._preview
        if kernel is not None and kernel.running():
            kernel.stop()

    def _build_preview(self, eid: str) -> tuple[bool, str | None, str]:
        if eid.startswith("component:"):
            project, _, cid = eid.removeprefix("component:").rpartition("|")
            record = components.get(project, cid)
            if record is None or not record.get("has_solid"):
                return False, None, "That component has no solid in the project folder."
            spec = {"id": f"component-{record['id']}", "name": record["name"],
                    "brep": record["brep_path"], "interfaces": [],
                    "steps": [{"brep": record["revision"]}]}   # names the cached file
            path = library_page.mesh_path(spec)
        else:
            lib = parts_library.library()
            try:
                spec = library_page.preview_spec(lib, eid)
            except parts_library.PartError as exc:
                return False, None, str(exc)
            path = library_page.mesh_path(spec)
        if path.exists():
            return True, str(path), ""
        kernel = self._preview_kernel()
        if kernel is None:
            return False, None, ("3-D previews are drawn by Intuition CAD's own CAD, which isn't "
                                 "installed on this Mac.")
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_suffix(".writing.json")
        reply = kernel.request("part_mesh", spec=spec, path=str(scratch), timeout=60)
        if reply.get("status") != "success" or not scratch.exists():
            return False, None, str(reply.get("error") or "The kernel built no preview.")
        os.replace(scratch, path)
        return True, str(path), ""

    def library_add(self, cmd: dict) -> None:
        """Make a new item for the user's own library (`library_add.py`).

        On the bridge's one worker, as a run is: it researches pages and calls
        a model. Its events are stamped with the session `library`, which is
        no design's, so nothing it says lands in a conversation."""
        description = str(cmd.get("description") or "")
        if self.worker is not None:
            self.send("library_added", ok=False, id="", description=description,
                      message="A design is running. Add the part once it has finished.")
            return
        self.session = "library"

        def work() -> None:
            try:
                result = library_add.make(
                    description, progress=lambda text: self.send(
                        "library_progress", description=description, text=text))
                self.send("library_added", ok=result.ok, id=result.id, path=result.path,
                          description=description, message=result.message,
                          left_out=result.left_out)
                if result.ok:
                    self.library(cmd)
            except pipeline.PipelineCancelled:
                self.send("library_added", ok=False, id="", description=description,
                          message="Stopped. Nothing was added.")
            except Exception as exc:  # noqa: BLE001 — worker guard
                traceback.print_exc()
                self.send("library_added", ok=False, id="", description=description,
                          message=f"{type(exc).__name__}: {exc}")
            finally:
                self.session = None
                self.worker = None

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def serve(self) -> None:
        runtime.set_event_sink(self.sink)
        runtime.set_ask_handler(self.ask)
        self._log_dir_hook()
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                self.send("notice", text="The app sent a line that is not JSON.")
                continue
            if isinstance(cmd, dict):
                try:
                    self.handle(cmd)
                except Exception as exc:  # noqa: BLE001 — one bad command must not end the session
                    traceback.print_exc()
                    self.send("notice", text=f"{type(exc).__name__}: {exc}")
        # stdin closed: the app quit. Stop any run so it does not keep
        # calling models with nobody to show the result to.
        llm.request_cancel()
        self.keeper.stop()
        exit_watchdog()


#: How long the bridge gets to finish by itself once the app is gone.
EXIT_GRACE_SECONDS = 10.0


def exit_watchdog(grace: float = EXIT_GRACE_SECONDS, exit_fn=None) -> threading.Thread:
    """Make sure a bridge whose app has gone does not linger.

    Once the app's input closes the bridge winds down on its own and a normal
    exit stops the kernel. If anything holds it up (a run that will not stop,
    a kernel that will not answer) it would stay alive with FreeCAD running
    behind it, which the first run of the release app on a Mac showed: both
    were still there after the app was killed. So after `grace` seconds this
    kills every kernel process and exits. A daemon thread: a bridge that exits
    in time never notices it.
    """
    exit_fn = exit_fn or os._exit

    def watch() -> None:
        time.sleep(grace)
        kernel_client.kill_all()
        exit_fn(0)

    thread = threading.Thread(target=watch, daemon=True, name="exit-watchdog")
    thread.start()
    return thread


def main() -> None:
    # The app runs the one agent, not the ten-agent pipeline (the owner's
    # decision, 2026-11-20); `AI_CAD_AGENT=pipeline` in the environment goes back.
    providers.use_one_agent_by_default()
    Bridge().serve()


if __name__ == "__main__":
    main()
