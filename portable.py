"""What differs between macOS, Linux and Windows, in one place (docs/WINDOWS.md).

Everything here reads `sys.platform` (or `os.name`) AT CALL TIME, so a test can
set `sys.platform = "win32"` on Linux and take the Windows branch of a path
decision. What cannot be faked that way (a lock taken with `msvcrt`, a process
asked about with the Windows API, a flag only Windows' `CreateProcess` accepts)
takes an `nt=` argument, or a fake module, so its Windows branch is still run
by a test on Linux; a real Windows machine has NOT run any of it (docs/WINDOWS.md).

The kernel's own code (`kernel/athena_kernel/`) runs inside FreeCAD's Python and
does not import this module: the few lines it needs (`.exe` beside the kernel,
no console window for a child, reading a pipe without `select`) are written
there, each pointing here.

No model, no CAD, no network.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

#: `CreateProcess`'s CREATE_NO_WINDOW: a console program started by a process
#: that has no console (Claude Desktop starts the server that way) would
#: otherwise open a window of its own for every kernel, gmsh or ccx run.
CREATE_NO_WINDOW = 0x08000000
#: Windows' STILL_ACTIVE exit code, ERROR_ACCESS_DENIED, ERROR_INVALID_PARAMETER.
STILL_ACTIVE, ACCESS_DENIED, INVALID_PARAMETER = 259, 5, 87
#: PROCESS_QUERY_LIMITED_INFORMATION: enough to read an exit code.
QUERY_LIMITED = 0x1000


def system() -> str:
    """`darwin`, `win32` or `linux` (another platform's own name otherwise)."""
    p = sys.platform
    if p == "darwin":
        return "darwin"
    if p.startswith("win") or p == "cygwin":
        return "win32"
    if p.startswith("linux"):
        return "linux"
    return p


def windows() -> bool:
    return system() == "win32"


def support_dir() -> Path:
    """Intuition CAD's per-user folder, named `Athena` on every platform
    (CLAUDE.md: renaming it loses data). macOS `~/Library/Application Support/
    Athena`, Windows `%LOCALAPPDATA%\\Athena` (local, not roaming: the kernel
    alone is 2.3 GB), elsewhere `~/.local/share/Athena`."""
    plat = system()
    if plat == "darwin":
        return Path.home() / "Library" / "Application Support" / "Athena"
    if plat == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        return (Path(local) if local else Path.home() / "AppData" / "Local") / "Athena"
    return Path.home() / ".local" / "share" / "Athena"


def exe(name: str) -> str:
    """A program's file name here: `gmsh.exe` on Windows, `gmsh` elsewhere."""
    if windows() and not name.lower().endswith(".exe"):
        return name + ".exe"
    return name


def runnable(path: Path) -> bool:
    """A file that can be run. Windows has no execute bit (`os.access(X_OK)`
    says only that the file exists), so there a file is enough."""
    path = Path(path)
    if not path.is_file():
        return False
    return windows() or os.access(path, os.X_OK)


def popen_flags(nt: bool | None = None) -> dict:
    """Extra keyword arguments for `subprocess` so a child opens no console
    window on Windows; `{}` elsewhere (POSIX refuses `creationflags`)."""
    nt = (os.name == "nt") if nt is None else nt
    return {"creationflags": CREATE_NO_WINDOW} if nt else {}


# ── is a process alive ───────────────────────────────────────────────────────

def pid_alive(pid: int, nt: bool | None = None, kernel32=None,
              last_error=None) -> bool | None:
    """True when process *pid* is running, False when there is none, None when
    it cannot be told (another user's, say). A caller deletes what a dead
    process left only on False.

    NOT `os.kill(pid, 0)` on Windows: there `os.kill` with any signal but the
    two console events calls TerminateProcess, so asking would KILL the process
    asked about. Windows asks `OpenProcess` and `GetExitCodeProcess` instead."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    nt = (os.name == "nt") if nt is None else nt
    if nt:
        return _pid_alive_windows(pid, kernel32, last_error)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return None                      # alive, or not ours to ask
    return True


def _pid_alive_windows(pid: int, kernel32=None, last_error=None) -> bool | None:
    import ctypes
    if kernel32 is None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        last_error = ctypes.get_last_error  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(QUERY_LIMITED, False, pid)
    if not handle:
        err = last_error() if last_error else None
        if err == INVALID_PARAMETER:
            return False                 # no process has that id
        return None                      # ACCESS_DENIED: there is one, not ours
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


# ── putting a finished file in place ─────────────────────────────────────────

#: Seconds a replace waits for another program to let go of the file.
REPLACE_SECONDS = 5.0


def replace(source, target, nt: bool | None = None) -> None:
    """`os.replace`, which on Windows fails while any other program has *target* open,
    if only to read it (another server, an editor, a virus scan): it is tried again
    until it is let go."""
    nt = (os.name == "nt") if nt is None else nt
    until = time.monotonic() + REPLACE_SECONDS
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if not nt or time.monotonic() > until:
                raise
            time.sleep(0.02)


def read_text(path, nt: bool | None = None) -> str | None:
    """A file's text, or None when there is none. Not `exists()` and then a read: on
    Windows `exists()` answers False for a file another program is holding, and a record
    taken to be absent is then written over."""
    nt = (os.name == "nt") if nt is None else nt
    until = time.monotonic() + REPLACE_SECONDS
    while True:
        try:
            return Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except PermissionError:
            if not nt or time.monotonic() > until:
                raise
            time.sleep(0.02)


# ── an exclusive lock on an open file ────────────────────────────────────────

def try_lock(handle, nt: bool | None = None, msvcrt=None) -> bool:
    """Take an exclusive lock on the open file *handle* without waiting; True
    when it was taken. POSIX `fcntl.flock`; Windows `msvcrt.locking` on the
    file's first byte. Both are released by the system when the holder dies."""
    nt = (os.name == "nt") if nt is None else nt
    if nt:
        msvcrt = msvcrt or __import__("msvcrt")
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def unlock(handle, nt: bool | None = None, msvcrt=None) -> None:
    nt = (os.name == "nt") if nt is None else nt
    if nt:
        msvcrt = msvcrt or __import__("msvcrt")
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl
    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
