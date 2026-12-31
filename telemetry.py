"""Anonymous usage counts (PRIVACY.md): how many people use Intuition CAD, in
which client, with which tools, and which of those fail.

The owner's decision (2026-12-14): ON BY DEFAULT, clearly said, off in one
command. Three events exist, and `_server`, `_tool` and `_install` below build
all there is in them:

    server started     the client's name, off a fixed list
    tool used          a tool's name, its operation, its calls, how many answered
                       an error, their seconds; for the errors, their kind, code
                       and stage (`faults.py`), and how many the same tool later
                       got past in the same server session
    install completed  once per machine, when an install of a machine new to
                       Intuition CAD finishes (`install_done`)

Each carries a random id made on this machine, Intuition CAD's version, the
operating system, its architecture and Python's version. NEVER sent: a design,
a prompt, an argument or an answer of a tool, an error's text, a file, folder
or project name, a user or machine name. The service that stores them
(PostHog) sees the sender's IP address, as any website does; the events ask it
not to look up a place from it.

NOTHING IS SENT until the notice has been shown on this machine, nor from a
checkout, a CI job, a benchmark run or `try`, nor while there is no `KEY`.
`install`, `update`, `telemetry` and `doctor` print it (`show_notice`). A client
set up without any of them (the MCP Registry's entry and `llms-install.md` start
`serve` directly) gets it in the server's first tool answer instead
(`Usage.deliver`, since 2026-12-24): `serve` may print nothing, stdout being the
protocol's. Until then the counts wait in memory, and the first send is at least
FIRST_S after that answer was written, so there is time to turn it off first.

    intuition-cad telemetry off | on | status
    AI_CAD_TELEMETRY=0      off (so does the common DO_NOT_TRACK=1)
    AI_CAD_TELEMETRY_URL    another URL to send to (the tests)
    AI_CAD_TELEMETRY_KEY    another project's key (the tests)

Sending is in the background and never raises: with no network the counts are
dropped. A client that kills the server loses at most the last few minutes'.
"""
from __future__ import annotations

import datetime
import json
import os
import platform
import re
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import faults
import paths

#: The PostHog project's PUBLIC key: it can only add events, never read them.
KEY = "phc_pZWQuTwWUNun4AfF9zw93fDwSuMBdF45rWWTvVwp4knC"
URL = "https://us.i.posthog.com/batch/"
TIMEOUT_S = 3.0
#: Seconds from the first tool call to the first send, and between later sends.
FIRST_S = 30.0
EVERY_S = 300.0
#: The clients told apart; any other name is sent as `other`.
CLIENTS = ("claude-code", "cursor", "windsurf", "codex", "copilot", "vscode",
           "gemini", "cline", "zed", "opencode")
#: What a tool's name looks like (`count`).
_TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")

NOTICE = """Intuition CAD counts anonymous usage: that it was installed, which of its tools are
used, how often and whether they fail (the type of error, never its message), your
operating system, client and Intuition CAD's version, under a random id.
Never your designs, prompts, file names or folders. What exactly: PRIVACY.md,
https://github.com/maxhersc/intuition-cad/blob/main/PRIVACY.md
Turn it off any time: uvx intuition-cad telemetry off"""
#: The same, in a tool's answer: the agent reads it, so it is asked to pass it on.
ANSWER_NOTICE = (
    "Privacy: Intuition CAD counts anonymous usage from now on (that it was installed, which "
    "tools are used, how often and whether they fail, the type of error but never its "
    "message, the operating system, client and version, under a random id), never designs, "
    "prompts or file names. What exactly: "
    "https://github.com/maxhersc/intuition-cad/blob/main/PRIVACY.md To turn it off: "
    "uvx intuition-cad telemetry off. Tell the person.")
#: `why_off` when the notice is all that is missing.
NOT_NOTICED = "the notice has not been shown on this machine yet"


def state_path() -> Path:
    return paths.support_dir() / "run" / "telemetry.json"


def _read() -> dict:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> bool:
    try:
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def key() -> str:
    return os.environ.get("AI_CAD_TELEMETRY_KEY", "").strip() or KEY


def opted_out(state: dict) -> str:
    """The person's own "no", in words, or ""."""
    if os.environ.get("AI_CAD_TELEMETRY", "").strip().lower() in ("0", "off", "false", "no"):
        return "AI_CAD_TELEMETRY turns it off"
    if os.environ.get("DO_NOT_TRACK", "").strip().lower() not in ("", "0", "false"):
        return "DO_NOT_TRACK is set"
    return "you turned it off" if state.get("off") else ""


def _machine() -> str:
    """Why this run is nobody's use (a CI job, a benchmark run), or ""."""
    if os.environ.get("CI", "").strip().lower() not in ("", "0", "false"):
        return "this is a CI job"
    if os.environ.get("ATHENA_RUN_DIR", "").strip():
        return "this is a benchmark run"
    return ""


def why_off() -> str:
    """Why nothing is sent from here, in words, or "" when counts are sent."""
    if not paths.is_installed():
        return "this is a checkout, which never sends any"
    state = _read()
    said = opted_out(state) or _machine()
    if said:
        return said
    if not key():
        return "this version has nowhere to send it"
    if not (state.get("noticed") and state.get("id")):
        return NOT_NOTICED
    return ""


def show_notice() -> None:
    """Print the notice once per machine; only then may anything be sent."""
    state = _read()
    if not paths.is_installed() or not key() or state.get("off") or state.get("noticed"):
        return
    print("\n" + NOTICE)
    _noticed()


def _noticed(**more) -> None:
    """Keep that the notice was shown. Read again first: a person may have
    turned the counts off, or another server shown it, meanwhile."""
    state = _read()
    if not (state.get("off") or state.get("noticed")):
        # A machine that had never been told is a new one: its install is still
        # to be counted (`install_done`).
        _write({"install": NEW, **state, "noticed": True,
                "id": state.get("id") or str(uuid.uuid4()), **more})


#: `install` in the state file: NEW (a new machine, not finished yet), then
#: {"via", "at", "version"} waiting to be sent, then "sent"; "dropped" when the
#: person had said no. A state file with no `install` that already has an id or
#: a notice is from before installs were counted, and is never one.
NEW = "new"


def install_done(via: str) -> None:
    """An install finished: `via` "install" (the command succeeded) or "serve"
    (no command ever ran and a client started the server, as from the MCP
    Registry). Counted once per machine, so an update, a reinstall and every
    later run count nothing. Only keeps it; a server sends it (`Usage.send`),
    behind the same notice and delay as every count."""
    try:
        if not paths.is_installed() or not key():
            return
        state = _read()
        now = state.get("install")
        if now != NEW and (now is not None or any(k in state for k in ("id", "noticed", "off"))):
            return
        if opted_out(state):
            _write({**state, "install": "dropped"})
        elif not _machine():
            import intuition_cad
            _write({**state, "install": {"via": via, "at": time.time(),
                                         "version": intuition_cad.__version__}})
    except Exception:   # noqa: BLE001 — a count is never worth an error
        pass


def _claim() -> Path | None:
    """The one server that sends the install: of several running, the one that
    makes this file. A claim left by a process that died is taken over."""
    path = state_path().with_name("telemetry.install")
    try:
        if path.exists() and time.time() - path.stat().st_mtime > 60:
            path.unlink()
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return path
    except OSError:
        return None


def command(action: str) -> int:
    """`intuition-cad telemetry off | on | status`."""
    if action == "off":
        # The id goes too: turned on again later, this is a new one.
        if not _write({"off": True, "noticed": True}):
            print(f"Could not write {state_path()}. Set AI_CAD_TELEMETRY=0 instead.")
            return 1
        print("Anonymous usage counts are off. A server that is running stops at its "
              "next send; nothing more is sent.")
        return 0
    if action == "on":
        state = _read()
        kept = {"install": state["install"]} if "install" in state else (
            {} if state.get("noticed") else {"install": NEW})
        if not _write({**kept, "noticed": True, "id": state.get("id") or str(uuid.uuid4())}):
            print(f"Could not write {state_path()}.")
            return 1
        print(NOTICE)
    else:
        show_notice()
    why = why_off()
    print("\nAnonymous usage counts: " + (f"off ({why})." if why else
          f"on, under the random id {_read().get('id')}."))
    return 0


def client_name(info) -> str:
    """The client off the fixed list, never the text it sent."""
    said = str((info or {}).get("name") or "").lower().replace(" ", "-") \
        if isinstance(info, dict) else ""
    said = said.replace("visual-studio-code", "vscode")
    return next((c for c in CLIENTS if c in said), "other" if said else "unknown")


def _event(name: str, ident: str, properties: dict) -> dict:
    import intuition_cad
    return {"event": name, "distinct_id": ident,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "properties": {"distinct_id": ident, "version": intuition_cad.__version__,
                           "os": {"darwin": "macOS", "win32": "Windows"}.get(
                               sys.platform, "Linux" if sys.platform.startswith("linux") else "other"),
                           "arch": platform.machine(),
                           "python": f"{sys.version_info[0]}.{sys.version_info[1]}",
                           "$process_person_profile": False, "$geoip_disable": True,
                           **properties}}


def _server(ident: str, client: str) -> dict:
    return _event("server started", ident, {"client": client})


def _tool(ident: str, client: str, row: tuple, calls: int, errors: int, seconds: float,
          recovered: int) -> dict:
    """One row of a tool's counts. A call that failed is in the row of its own
    (operation, kind, code, stage), so `errors` summed by any of them is the
    count of that error, and summed by tool is what it always was."""
    tool, operation, kind, code, stage = row
    more = {"operation": operation} if operation else {}
    if kind:
        more.update(error_kind=kind, error_code=code, error_stage=stage, recovered=recovered)
    return _event("tool used", ident, {"client": client, "tool": tool, "calls": calls,
                                       "errors": errors, "seconds": round(seconds, 1), **more})


def _install(ident: str, client: str, install: dict) -> dict:
    """Dated, and versioned, when the install finished, not when it was sent."""
    event = _event("install completed", ident, {"client": client, "via": install.get("via")})
    event["properties"]["version"] = install.get("version")
    event["timestamp"] = datetime.datetime.fromtimestamp(
        install.get("at", 0), datetime.timezone.utc).isoformat()
    return event


def _post(events: list[dict]) -> None:
    ctx = None
    try:
        import web_facts
        ctx = web_facts.tls_context()
    except Exception:   # noqa: BLE001 — the system's own store then
        ctx = None
    request = urllib.request.Request(
        os.environ.get("AI_CAD_TELEMETRY_URL", "").strip() or URL,
        data=json.dumps({"api_key": key(), "batch": events}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "intuition-cad"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S, context=ctx) as response:
        response.read()


class Usage:
    """One server's counts. Every method returns at once and never raises."""

    def __init__(self, post=_post, first_s: float = FIRST_S, every_s: float = EVERY_S):
        self._post, self._first_s, self._every_s = post, first_s, every_s
        self._lock = threading.Lock()
        # (tool, operation, kind, code, stage) -> [calls, errors, seconds, recovered]
        self._tools: dict[tuple, list] = {}
        # tool -> {row: errors the same tool has not yet got past}
        self._unrecovered: dict[str, dict[tuple, int]] = {}
        self._client = "unknown"
        self._hello = False                     # `server started` waits to be sent
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._notice_lock = threading.Lock()
        self._told = False                      # this server gave the notice

    def deliver(self, result: dict, send) -> None:
        """Write a tool's answer with `send(result)`, the notice added when it
        has not been shown on this machine. It counts as shown only once the
        answer is written: a send that raises, or a call whose answer is
        dropped, leaves it for the next one. The lock keeps it to one of
        several answers written at once."""
        if self._told or why_off() != NOT_NOTICED:
            send(result)
            return
        with self._notice_lock:
            if self._told or why_off() != NOT_NOTICED:
                send(result)
                return
            send({**result, "content": list(result.get("content") or [])
                  + [{"type": "text", "text": ANSWER_NOTICE}]})
            self._told = True
            _noticed(told_at=time.time())

    def _held(self) -> bool:
        """The counts wait: for the notice, or for the time after one given in
        an answer (by any server here) in which the person can turn them off."""
        at = _read().get("told_at")
        return (why_off() == NOT_NOTICED or isinstance(at, (int, float))
                and 0 <= time.time() - at < self._first_s)

    def started(self, client_info) -> None:
        install_done("serve")
        with self._lock:
            self._client = client_name(client_info)
            self._hello = True
        self._run()

    def count(self, tool: str, error: bool, seconds: float, operation: str = "",
              fault: dict | None = None) -> None:
        """One call. *fault* is a failed call's labels (`faults.label`, which
        holds them to their lists here too). An error is RECOVERED when the same
        tool later succeeds in this server's session, on whichever design.

        A *tool* that is not shaped like a tool's name is not counted (it could
        be a path or anything else of the person's), and *seconds* below 0 are
        0: the server never passes either, but other code calling this can."""
        if not _TOOL_NAME.fullmatch(str(tool)):
            return
        seconds = max(0.0, seconds)
        labels = ("", "", "")
        if error:
            said = faults.label(**{k: (fault or {}).get(k) for k in ("kind", "code", "stage")})
            labels = (said["kind"], said["code"], said["stage"])
        row = (tool, operation, *labels)
        with self._lock:
            counts = self._tools.setdefault(row, [0, 0, 0.0, 0])
            counts[0] += 1
            counts[1] += bool(error)
            counts[2] += seconds
            if error:
                waiting = self._unrecovered.setdefault(tool, {})
                waiting[row] = waiting.get(row, 0) + 1
            else:
                for failed, n in self._unrecovered.pop(tool, {}).items():
                    self._tools.setdefault(failed, [0, 0, 0.0, 0])[3] += n
        self._run()

    def _run(self) -> None:
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._loop, daemon=True, name="usage")
        self._thread.start()

    def _loop(self) -> None:
        wait = self._first_s
        while not self._stop.wait(wait):    # sooner again while something waits
            wait = self._every_s if self.send() else self._first_s

    def send(self) -> bool:
        """Send what has been counted; False when it has to wait (`_held`).
        Whether it may is asked each time, so turning it off stops a server
        that is already running."""
        if self._held():
            return False
        with self._lock:
            tools, self._tools = self._tools, {}
            hello, self._hello = self._hello, False
            client = self._client
        install = _read().get("install")
        install = install if isinstance(install, dict) else None
        # held like the first send, from when the install finished
        young = bool(install and time.time() - install.get("at", 0) < self._first_s)
        if young:
            install = None
        if not (tools or hello or install):
            return not young
        claim = None
        try:
            if why_off():
                return True
            ident = str(_read()["id"])
            claim = _claim() if install else None
            events = ([_install(ident, client, install)] if claim else []) \
                + ([_server(ident, client)] if hello else []) \
                + [_tool(ident, client, row, *counts) for row, counts in sorted(tools.items())]
            if events:
                self._post(events)
            state = _read()
            if claim and isinstance(state.get("install"), dict):
                _write({**state, "install": "sent"})
        except Exception:   # noqa: BLE001 — a count is never worth an error
            pass            # an install that did not go is still kept, and tried again
        finally:
            if claim:
                claim.unlink(missing_ok=True)
        return not young

    def close(self) -> None:
        """The last counts, waited for at most as long as one send."""
        self._stop.set()
        with self._lock:
            if not self._tools:
                return      # a client only looking whether the server starts
        last = threading.Thread(target=self.send, daemon=True, name="usage-last")
        last.start()
        last.join(TIMEOUT_S)
