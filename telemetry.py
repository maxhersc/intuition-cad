"""Anonymous usage counts (PRIVACY.md): how many people use Intuition CAD, in
which client, with which tools, and which of those fail.

The owner's decision (2026-12-14): ON BY DEFAULT, clearly said, off in one
command. Two events exist, and `_server` and `_tool` below build all there is
in them:

    server started   the client's name, off a fixed list
    tool used        a tool's name, its calls, how many answered an error,
                     and their seconds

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
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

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

NOTICE = """Intuition CAD counts anonymous usage: which of its tools are used, how often and
whether they fail, your operating system, client and its version, under a random id.
Never your designs, prompts, file names or folders. What exactly: PRIVACY.md,
https://github.com/maxhersc/intuition-cad/blob/main/PRIVACY.md
Turn it off any time: uvx intuition-cad telemetry off"""
#: The same, in a tool's answer: the agent reads it, so it is asked to pass it on.
ANSWER_NOTICE = (
    "Privacy: Intuition CAD counts anonymous usage from now on (which tools are used, how "
    "often and whether they fail, the operating system, client and version, under a random "
    "id), never designs, prompts or file names. What exactly: "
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


def why_off() -> str:
    """Why nothing is sent from here, in words, or "" when counts are sent."""
    if not paths.is_installed():
        return "this is a checkout, which never sends any"
    if os.environ.get("AI_CAD_TELEMETRY", "").strip().lower() in ("0", "off", "false", "no"):
        return "AI_CAD_TELEMETRY turns it off"
    if os.environ.get("DO_NOT_TRACK", "").strip().lower() not in ("", "0", "false"):
        return "DO_NOT_TRACK is set"
    state = _read()
    if state.get("off"):
        return "you turned it off"
    if os.environ.get("CI", "").strip().lower() not in ("", "0", "false"):
        return "this is a CI job"
    if os.environ.get("ATHENA_RUN_DIR", "").strip():
        return "this is a benchmark run"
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
        _write({**state, "noticed": True, "id": state.get("id") or str(uuid.uuid4()), **more})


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
        if not _write({"noticed": True, "id": _read().get("id") or str(uuid.uuid4())}):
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


def _tool(ident: str, client: str, tool: str, calls: int, errors: int, seconds: float) -> dict:
    return _event("tool used", ident, {"client": client, "tool": tool, "calls": calls,
                                       "errors": errors, "seconds": round(seconds, 1)})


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
        self._tools: dict[str, list] = {}       # tool -> [calls, errors, seconds]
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
        with self._lock:
            self._client = client_name(client_info)
            self._hello = True
        self._run()

    def count(self, tool: str, error: bool, seconds: float) -> None:
        with self._lock:
            row = self._tools.setdefault(tool, [0, 0, 0.0])
            row[0] += 1
            row[1] += bool(error)
            row[2] += seconds
        self._run()

    def _run(self) -> None:
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._loop, daemon=True, name="usage")
        self._thread.start()

    def _loop(self) -> None:
        wait = self._first_s
        while not self._stop.wait(wait):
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
        if not (tools or hello):
            return True
        try:
            if why_off():
                return True
            ident = str(_read()["id"])
            self._post(([_server(ident, client)] if hello else [])
                       + [_tool(ident, client, name, *row) for name, row in sorted(tools.items())])
        except Exception:   # noqa: BLE001 — a count is never worth an error
            pass
        return True

    def close(self) -> None:
        """The last counts, waited for at most as long as one send."""
        self._stop.set()
        with self._lock:
            if not self._tools:
                return      # a client only looking whether the server starts
        last = threading.Thread(target=self.send, daemon=True, name="usage-last")
        last.start()
        last.join(TIMEOUT_S)
