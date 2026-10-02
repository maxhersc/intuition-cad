"""Athena's side of the CAD kernel: start it, talk to it, stop it.

The kernel is a headless FreeCAD running `kernel/main.py` as a child process.
Nobody sees it. This module owns its lifetime and speaks its protocol: one
JSON object per line on the child's stdin, one per line back on its stdout.

What the old bridge could not promise and this one can:

  * THERE IS ONE COPY. The code the kernel runs is `kernel/` in this
    checkout, loaded when the process starts. No installed copy to go stale,
    no module Fusion kept in memory, no checkout to be pointed at.
  * IT CANNOT BE WAITING ON A DIALOG, and macOS does not throttle it for
    being on another Space: it has no window.
  * A CRASH IS RECOVERABLE. The kernel saves the design after every script
    that succeeded; if the process dies the next request restarts it and
    reopens that file.

No model and no Fusion. The only thing here that is not pure Python is the
child process.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KERNEL_MAIN = ROOT / "kernel" / "main.py"

#: Where a kernel is looked for when AI_CAD_KERNEL does not name one.
_SEARCH = (
    Path.home() / "Library" / "Application Support" / "Athena" / "kernel",
    Path("/Applications"),
)
_RELATIVE = ("Contents/Resources/bin/freecadcmd", "Contents/MacOS/FreeCADCmd")

START_TIMEOUT_SECONDS = 60.0


def private_home() -> Path:
    """Where the kernel keeps its own settings.

    FreeCAD reads and writes a per-user configuration. Left alone, Athena's
    kernel would share it with any FreeCAD the user has installed: it would
    inherit that program's preferences and write its own back. So the kernel
    is started with a settings folder of its own, under Athena's.
    """
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Athena"
    else:
        base = Path.home() / ".local" / "share" / "Athena"
    return base / "kernel-home"


class KernelError(RuntimeError):
    """The kernel could not be started, or stopped answering."""


class KernelTimeout(KernelError):
    """A request got no answer in time. The kernel is still running it."""


def find_kernel() -> Path | None:
    """The `freecadcmd` to run, or None when there is none on this machine.

    `AI_CAD_KERNEL` wins when set. Otherwise the newest FreeCAD under
    Athena's own support folder, then one in /Applications.
    """
    named = os.environ.get("AI_CAD_KERNEL", "").strip()
    if named:
        path = Path(named).expanduser()
        if path.is_dir():
            for rel in _RELATIVE:
                if (path / rel).exists():
                    return path / rel
        return path if path.exists() else None
    for base in _SEARCH:
        if not base.is_dir():
            continue
        apps = sorted(base.glob("**/FreeCAD*.app") if base.name == "kernel"
                      else base.glob("FreeCAD*.app"), reverse=True)
        for app in apps:
            for rel in _RELATIVE:
                if (app / rel).exists():
                    return app / rel
    return None


def install_hint() -> str:
    return ("Athena's CAD kernel was not found. Set AI_CAD_KERNEL to a "
            "FreeCAD 1.1 `freecadcmd`, or unpack FreeCAD.app under "
            f"{_SEARCH[0]}.")


class Kernel:
    """One kernel process."""

    def __init__(self, executable: Path | None = None,
                 autosave: Path | None = None, log_path: Path | None = None,
                 home: Path | None = None):
        self.executable = executable
        self.autosave = autosave
        self.log_path = log_path
        self.home = home
        self.proc: subprocess.Popen | None = None
        self.info: dict = {}
        self._lines: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._log = None
        self.restarts = 0

    # ── lifetime ────────────────────────────────────────────────────────────

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> dict:
        if self.running():
            return self.info
        exe = self.executable or find_kernel()
        if exe is None:
            raise KernelError(install_hint())
        env = dict(os.environ)
        env["ATHENA_KERNEL_HOME"] = str(KERNEL_MAIN.parent)
        home = Path(self.home) if self.home is not None else private_home()
        home.mkdir(parents=True, exist_ok=True)
        env["FREECAD_USER_HOME"] = str(home)
        if self.autosave is not None:
            env["ATHENA_KERNEL_AUTOSAVE"] = str(self.autosave)
        else:
            env.pop("ATHENA_KERNEL_AUTOSAVE", None)
        self._log = (open(self.log_path, "ab") if self.log_path
                     else subprocess.DEVNULL)
        self._lines = queue.Queue()
        self.proc = subprocess.Popen(
            [str(exe), str(KERNEL_MAIN)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self._log, env=env,
            cwd=str(KERNEL_MAIN.parent))
        threading.Thread(target=self._pump, args=(self.proc, self._lines),
                         daemon=True).start()
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            try:
                line = self._lines.get(timeout=0.25)
            except queue.Empty:
                if not self.running():
                    break
                continue
            if line is None:
                break
            if isinstance(line, dict) and line.get("ready"):
                self.info = line
                return line
        self.stop()
        raise KernelError(
            f"the CAD kernel at {exe} did not start. " + (
                f"Its log is {self.log_path}." if self.log_path else ""))

    @staticmethod
    def _pump(proc, lines):
        try:
            for raw in proc.stdout:
                try:
                    lines.put(json.loads(raw.decode("utf-8", "replace")))
                except ValueError:
                    continue
        finally:
            lines.put(None)                  # EOF: the process is gone

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    proc.stdin.write(b'{"type": "quit"}\n')
                    proc.stdin.flush()
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
        finally:
            for stream in (proc.stdin, proc.stdout):
                try:
                    stream.close()
                except Exception:
                    pass
            if self._log not in (None, subprocess.DEVNULL):
                try:
                    self._log.close()
                except Exception:
                    pass
                self._log = None

    # ── requests ────────────────────────────────────────────────────────────

    def request(self, kind: str, *, timeout: float = 90.0, poll=None,
                **fields) -> dict:
        """Send one request and wait for its answer.

        *poll* is called about four times a second while waiting; raising
        from it abandons the wait (that is how a Stop reaches a run that is
        waiting on the kernel). A request abandoned that way is still running
        in the kernel, so the next one waits its turn behind it.
        """
        with self._lock:
            crashed = False
            if not self.running():
                crashed = self.proc is not None
                self._restart(restore=crashed)
            request_id = str(uuid.uuid4())
            payload = {"request_id": request_id, "type": kind, **fields}
            try:
                self.proc.stdin.write((json.dumps(payload) + "\n").encode())
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError):
                self._restart(restore=True)
                return self._crashed_reply(request_id)
            deadline = time.monotonic() + timeout
            while True:
                if poll is not None:
                    poll()
                try:
                    line = self._lines.get(timeout=0.25)
                except queue.Empty:
                    if time.monotonic() > deadline:
                        raise KernelTimeout(
                            f"the CAD kernel did not answer within "
                            f"{timeout:g}s. It is still running that "
                            f"operation.")
                    continue
                if line is None:
                    self._restart(restore=True)
                    return self._crashed_reply(request_id)
                if line.get("request_id") == request_id:
                    return line

    def _restart(self, *, restore: bool) -> None:
        self.stop()
        self.restarts += 1
        self.start()
        if restore and self.autosave is not None and Path(self.autosave).exists():
            self.proc.stdin.write((json.dumps(
                {"request_id": "restore", "type": "open_document",
                 "path": str(self.autosave)}) + "\n").encode())
            self.proc.stdin.flush()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    line = self._lines.get(timeout=0.25)
                except queue.Empty:
                    continue
                if line is None or line.get("request_id") == "restore":
                    break

    def _crashed_reply(self, request_id: str) -> dict:
        state = {}
        try:
            self.proc.stdin.write((json.dumps(
                {"request_id": "after-crash", "type": "get_state"}) + "\n").encode())
            self.proc.stdin.flush()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                line = self._lines.get(timeout=0.25)
                if line is None:
                    break
                if line.get("request_id") == "after-crash":
                    state = line.get("state") or {}
                    break
        except Exception:
            pass
        return {"request_id": request_id, "status": "failure", "stdout": "",
                "error": ("KernelCrash: the CAD kernel stopped while running "
                          "this operation. It was restarted and the design "
                          "is back at the last step that succeeded. The "
                          "operation itself is what stopped it: resending it "
                          "unchanged will do the same, so build this step "
                          "another way."),
                "state": state, "render_updated": False, "crashed": True}


# ── the one shared kernel ───────────────────────────────────────────────────

_shared: Kernel | None = None


def shared() -> Kernel:
    """The process-wide kernel, started on first use and stopped at exit."""
    global _shared
    if _shared is None:
        folder = Path(tempfile.gettempdir()) / f"athena-kernel-{os.getpid()}"
        folder.mkdir(parents=True, exist_ok=True)
        _shared = Kernel(autosave=folder / "design.FCStd",
                         log_path=ROOT / "athena_kernel.log")
        atexit.register(stop_shared)
    return _shared


def stop_shared() -> None:
    global _shared
    kernel, _shared = _shared, None
    if kernel is not None:
        kernel.stop()
