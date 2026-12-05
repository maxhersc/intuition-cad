"""Intuition CAD's side of the CAD kernel: start it, talk to it, stop it.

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
import collections
import contextlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import weakref
import uuid
from pathlib import Path

import paths

ROOT = Path(__file__).resolve().parent
KERNEL_MAIN = ROOT / "kernel" / "main.py"

#: Where a kernel is looked for when AI_CAD_KERNEL does not name one.
_SEARCH = (
    Path.home() / "Library" / "Application Support" / "Athena" / "kernel",
    Path("/Applications"),
)
_RELATIVE = ("Contents/Resources/bin/freecadcmd", "Contents/MacOS/FreeCADCmd")

START_TIMEOUT_SECONDS = 60.0

#: How many designs the kernel keeps open at once; it closes the least
#: recently used when another is named. Sent to it, so this and the number of
#: autosaves kept to recover from a crash are one figure.
MAX_OPEN_DESIGNS = 4


def private_home() -> Path:
    """Where the kernel keeps its own settings.

    FreeCAD reads and writes a per-user configuration. Left alone, Intuition CAD's
    kernel would share it with any FreeCAD the user has installed: it would
    inherit that program's preferences and write its own back. So the kernel
    is started with a settings folder of its own, under Intuition CAD's.
    """
    named = os.environ.get("AI_CAD_KERNEL_HOME", "").strip()
    if named:
        # A worker of a swarm (workspace.py) has a settings folder of its own:
        # two kernels writing one FreeCAD configuration corrupt each other's.
        return Path(named).expanduser()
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

    `AI_CAD_KERNEL` wins when set. Otherwise the FreeCAD inside the app
    (`Resources/kernel`, paths.py), then the newest under Intuition CAD's own support
    folder, then one in /Applications.
    """
    named = os.environ.get("AI_CAD_KERNEL", "").strip()
    if named:
        path = Path(named).expanduser()
        if path.is_dir():
            for rel in _RELATIVE:
                if (path / rel).exists():
                    return path / rel
        return path if path.exists() else None
    bundled = paths.bundled_kernel_dir()
    for base in ((bundled,) if bundled else ()) + _SEARCH:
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
    return ("Intuition CAD's CAD kernel was not found. Set AI_CAD_KERNEL to a "
            "FreeCAD 1.1 `freecadcmd`, or unpack FreeCAD.app under "
            f"{_SEARCH[0]}.")


#: Every Kernel made in this process, so a bridge that has lost its app can
#: kill them all without knowing who owns which (the shared one, the pool's, the
#: Library's preview kernel).
_INSTANCES: "weakref.WeakSet[Kernel]" = weakref.WeakSet()


def kill_all() -> int:
    """Kill every kernel process this process started, now. For a process that
    is about to exit and must not leave one behind; returns how many it killed.
    Never raises."""
    killed = 0
    for kernel in list(_INSTANCES):
        proc = getattr(kernel, "proc", None)
        try:
            if proc is not None and proc.poll() is None:
                proc.kill()
                killed += 1
        except Exception:
            pass
    return killed


class Kernel:
    """One kernel process."""

    def __init__(self, executable: Path | None = None,
                 autosave: Path | None = None, log_path: Path | None = None,
                 home: Path | None = None, store: Path | None = None,
                 max_open: int = MAX_OPEN_DESIGNS):
        self.executable = executable
        self.autosave = autosave
        self.log_path = log_path
        self.home = home
        #: Where a design closed to make room waits to be reopened.
        self.store = store
        self.max_open = max_open
        #: design id -> the file the kernel last autosaved it to, least
        #: recently used first. What a restarted kernel reopens.
        self.recovery: collections.OrderedDict = collections.OrderedDict()
        self.proc: subprocess.Popen | None = None
        _INSTANCES.add(self)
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
        # FreeCAD's Python writes a .pyc the first time it imports a module
        # with none cached. Left alone that lands inside FreeCAD.app, which
        # macOS App Management refuses to Intuition CAD ("Intuition CAD was prevented from
        # modifying apps on your Mac"). Cache beside the settings instead.
        env["PYTHONPYCACHEPREFIX"] = str(home / "pycache")
        if self.autosave is not None:
            env["ATHENA_KERNEL_AUTOSAVE"] = str(self.autosave)
        else:
            env.pop("ATHENA_KERNEL_AUTOSAVE", None)
        env["ATHENA_KERNEL_MAX_OPEN"] = str(self.max_open)
        # The dynamics engine (MuJoCo, SIMULATION_DYNAMICS.md) runs in a
        # process of its own with THIS Python, never in the kernel's FreeCAD
        # Python: the kernel starts it with this path.
        env.setdefault("ATHENA_ENGINE_PYTHON", sys.executable)
        if self.store is not None:
            Path(self.store).mkdir(parents=True, exist_ok=True)
            env["ATHENA_KERNEL_STORE"] = str(self.store)
        else:
            env.pop("ATHENA_KERNEL_STORE", None)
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
                    self._remember_design(payload.get("design"), line)
                    return line

    def _remember_design(self, design, reply: dict) -> None:
        """Note the file a design was autosaved to, and that it was just used."""
        if not design:
            return
        saved = reply.get("autosave")
        if saved:
            self.recovery[design] = saved
        if design in self.recovery:
            self.recovery.move_to_end(design)
            while len(self.recovery) > self.max_open:
                self.recovery.popitem(last=False)

    def _restart(self, *, restore: bool) -> None:
        self.stop()
        self.restarts += 1
        self.start()
        if not restore:
            return
        # Every design the kernel had open, the one in use last so it is the
        # one left active; or, for a caller that never names a design, the
        # one autosave.
        files = [(design, path) for design, path in self.recovery.items()
                 if Path(path).exists()]
        if not files and self.autosave is not None and Path(self.autosave).exists():
            files = [(None, str(self.autosave))]
        for design, path in files:
            fields = {"design": design} if design else {}
            self.proc.stdin.write((json.dumps(
                {"request_id": "restore", "type": "open_document",
                 "path": str(path), **fields}) + "\n").encode())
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


def _design_store() -> Path:
    """This process's folder for designs the kernel closed to make room.

    One folder per process, under Intuition CAD's support folder, so two Athenas
    never reopen each other's files; one left by a process that died without
    cleaning up is removed here.
    """
    import shutil
    root = private_home().parent / "open-designs"
    root.mkdir(parents=True, exist_ok=True)
    for old in root.iterdir():
        try:
            os.kill(int(old.name), 0)
        except ValueError:
            continue
        except ProcessLookupError:
            shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue                         # alive, or not ours to ask
    return root / str(os.getpid())


def shared() -> Kernel:
    """The process-wide kernel, started on first use and stopped at exit."""
    global _shared
    if _shared is None:
        folder = Path(tempfile.gettempdir()) / f"athena-kernel-{os.getpid()}"
        folder.mkdir(parents=True, exist_ok=True)
        _shared = Kernel(autosave=folder / "design.FCStd",
                         log_path=paths.runtime_dir() / "athena_kernel.log",
                         store=_design_store())
        atexit.register(stop_shared)
    return _shared


_local = threading.local()


def active() -> Kernel:
    """The kernel THIS THREAD's requests go to: the one it was pointed at with
    `using`, else `shared()`. Every bridge call in `llm.py` asks here, which is
    how a run of the real replay code can be aimed at a fork (`shadow.py`)
    without a global changing under anyone else's turn."""
    return getattr(_local, "kernel", None) or shared()


@contextlib.contextmanager
def using(kernel: Kernel):
    """Send this thread's bridge requests to *kernel* inside the block."""
    before = getattr(_local, "kernel", None)
    _local.kernel = kernel
    try:
        yield kernel
    finally:
        _local.kernel = before


def stop_shared() -> None:
    global _shared
    kernel, _shared = _shared, None
    if kernel is not None:
        kernel.stop()
        if kernel.store is not None:
            import shutil
            shutil.rmtree(kernel.store, ignore_errors=True)
