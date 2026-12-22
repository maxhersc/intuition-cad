"""Windows (docs/WINDOWS.md), with the platform FAKED: no Windows machine is
available to the cloud sessions this was written in, so every case here runs
on Linux or macOS and takes the Windows branch by setting `sys.platform =
"win32"` (path decisions, read at call time) or by passing `nt=True` with a fake
Windows API (a lock, a process question, a console flag), which is the code a
real Windows run would take, against an imitation of the system under it.

What it pins:
  * the support folder is %LOCALAPPDATA%\\Athena (named `Athena`, CLAUDE.md);
  * the kernel is found in Intuition CAD's kernel folder, on PATH, under
    Program Files or the per-user Programs folder, in a conda environment's
    Library\\bin, and through AI_CAD_KERNEL naming a folder; the hint names
    `intuition-cad kernel` and docs/WINDOWS.md;
  * a process is asked about without `os.kill` on Windows (which would kill
    it): OpenProcess / GetExitCodeProcess, each answer read right;
  * the contract's lock is `msvcrt.locking` on Windows, `flock` elsewhere,
    and a lock held elsewhere still waits and then says so;
  * gmsh.exe / ccx.exe are looked for beside the kernel; no child opens a
    console window; the controller's pipe is read without `select`;
  * the MCP server's stdin is read as UTF-8 and every stdout line ends "\\n";
  * Claude Desktop's config is %APPDATA%\\Claude\\claude_desktop_config.json.

The download and unpack of the Windows archive are in `test_kernel_fetch`.
"""
import ctypes
import importlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client
import paths
import portable

WORK = Path(tempfile.mkdtemp(prefix="intuition-cad-windows-"))
REAL_PLATFORM = sys.platform


class Env:
    def __init__(self, **values):
        self.values, self.saved = values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = str(v)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def touch(path: Path, text: str = "MZ") -> Path:
    """A file that is not executable: Windows has no execute bit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o644)
    return path


import shutil  # noqa: E402
REAL_WHICH = shutil.which


def _host_which(cmd, *args, **kw):
    """`shutil.which` reads sys.platform and, set to win32, reaches for
    Windows' own API; the PATH search itself is what is tested, so it runs as
    this host."""
    faked, sys.platform = sys.platform, REAL_PLATFORM
    try:
        return REAL_WHICH(cmd, *args, **kw)
    finally:
        sys.platform = faked


class as_windows:
    def __enter__(self):
        sys.platform = "win32"
        shutil.which = _host_which

    def __exit__(self, *exc):
        sys.platform = REAL_PLATFORM
        shutil.which = REAL_WHICH


section("which platform")
for given, want in (("win32", "win32"), ("cygwin", "win32"), ("darwin", "darwin"),
                    ("linux", "linux"), ("freebsd14", "freebsd14")):
    sys.platform = given
    got = portable.system()
    sys.platform = REAL_PLATFORM
    check(f"sys.platform {given!r} is {want!r}", got == want, got)

section("the support folder")
local = WORK / "Local"
with as_windows(), Env(LOCALAPPDATA=local):
    got = paths.support_dir()
    home = kernel_client.private_home()
    kdir = kernel_client.kernel_dir()
check("on Windows it is %LOCALAPPDATA%\\Athena (the folder keeps the name Athena)",
      got == local / "Athena", got)
import parts_library  # noqa: E402
with as_windows(), Env(LOCALAPPDATA=local, AI_CAD_USER_PARTS=None):
    user_parts = parts_library.user_parts_dir()
check("the person's own parts library is %LOCALAPPDATA%\\Athena\\parts",
      user_parts == local / "Athena" / "parts", user_parts)
check("  ...the kernel's settings and the kernel folder are inside it",
      home == local / "Athena" / "kernel-home" and kdir == local / "Athena" / "kernel",
      (home, kdir))
with as_windows(), Env(LOCALAPPDATA=None):
    got = paths.support_dir()
check("with no LOCALAPPDATA it is ~/AppData/Local/Athena",
      got == Path.home() / "AppData" / "Local" / "Athena", got)
sys.platform = "linux"
got = paths.support_dir()
sys.platform = REAL_PLATFORM
check("Linux is unchanged: ~/.local/share/Athena", got == Path.home() / ".local" / "share" / "Athena")
sys.platform = "darwin"
got = paths.support_dir()
sys.platform = REAL_PLATFORM
check("macOS is unchanged: ~/Library/Application Support/Athena",
      got == Path.home() / "Library" / "Application Support" / "Athena")

section("program files")
plain = touch(WORK / "plain" / "freecadcmd.exe")
with as_windows():
    check("gmsh is gmsh.exe on Windows", portable.exe("gmsh") == "gmsh.exe")
    check("  ...and a name that has .exe keeps it", portable.exe("ccx.EXE") == "ccx.EXE")
    check("a file with no execute bit is runnable on Windows", portable.runnable(plain))
    check("  ...a missing one is not", not portable.runnable(WORK / "nothing.exe"))
check("off Windows the name is unchanged", os.name == "nt" or portable.exe("gmsh") == "gmsh")
check("  ...and the execute bit is still needed", os.name == "nt" or not portable.runnable(plain))
check("no console window: CREATE_NO_WINDOW on Windows",
      portable.popen_flags(nt=True) == {"creationflags": 0x08000000})
check("  ...nothing elsewhere (POSIX refuses creationflags)", portable.popen_flags(nt=False) == {})

section("finding the kernel on Windows")
saved_search = kernel_client._SEARCH
kernel_client._SEARCH = ()
empty_bin = WORK / "empty-bin"
empty_bin.mkdir()
BASE = dict(LOCALAPPDATA=WORK / "L", PROGRAMFILES=WORK / "PF", PATH=empty_bin,
            AI_CAD_KERNEL=None, CONDA_PREFIX=None)
try:
    with as_windows(), Env(**BASE):
        check("nothing installed: None", kernel_client.find_kernel() is None,
              kernel_client.find_kernel())
        hint = kernel_client.install_hint()
        check("the hint names `intuition-cad kernel`, the folder, AI_CAD_KERNEL and "
              "docs/WINDOWS.md",
              "intuition-cad kernel" in hint and str(WORK / "L" / "Athena" / "kernel") in hint
              and "AI_CAD_KERNEL" in hint and "docs/WINDOWS.md" in hint, hint)
        conda = touch(WORK / "conda" / "Library" / "bin" / "freecadcmd.exe")
        with Env(CONDA_PREFIX=WORK / "conda"):
            check("a conda environment's Library\\bin", kernel_client.find_kernel() == conda,
                  kernel_client.find_kernel())
        user = touch(WORK / "L" / "Programs" / "FreeCAD 1.0" / "bin" / "freecadcmd.exe")
        check("FreeCAD installed for one user (%LOCALAPPDATA%\\Programs\\FreeCAD*)",
              kernel_client.find_kernel() == user, kernel_client.find_kernel())
        allu = touch(WORK / "PF" / "FreeCAD 1.1" / "bin" / "freecadcmd.exe")
        check("FreeCAD installed for all users (%PROGRAMFILES%\\FreeCAD*) comes first",
              kernel_client.find_kernel() == allu, kernel_client.find_kernel())
        newer = touch(WORK / "PF" / "FreeCAD 1.2" / "bin" / "freecadcmd.exe")
        check("  ...the newest name first", kernel_client.find_kernel() == newer)
        pathbin = WORK / "pathbin"
        on_path = pathbin / ("freecadcmd.exe" if os.name == "nt" else "freecadcmd")
        touch(on_path).chmod(0o755)        # shutil.which on this host needs the bit
        with Env(PATH=f"{pathbin}{os.pathsep}{empty_bin}"):
            check("freecadcmd on PATH comes before an installer's",
                  kernel_client.find_kernel() == on_path, kernel_client.find_kernel())
            ours = touch(WORK / "L" / "Athena" / "kernel" / "FreeCAD-1.1.4" / "bin"
                         / "freecadcmd.exe")
            check("Intuition CAD's own kernel folder comes first of all",
                  kernel_client.find_kernel() == ours, kernel_client.find_kernel())
        by_hand = touch(WORK / "L" / "Athena" / "kernel" / "FreeCAD-1.1.5" / "bin"
                        / "freecadcmd.exe")
        check("  ...the newest folder in it first", kernel_client.find_kernel() == by_hand)
        named = touch(WORK / "named" / "bin" / "freecadcmd.exe")
        with Env(AI_CAD_KERNEL=WORK / "named"):
            check("AI_CAD_KERNEL naming a folder finds bin\\freecadcmd.exe in it",
                  kernel_client.find_kernel() == named, kernel_client.find_kernel())
        with Env(AI_CAD_KERNEL=named):
            check("AI_CAD_KERNEL naming the program is used as it is",
                  kernel_client.find_kernel() == named)
    sys.platform = "linux"
    with Env(**BASE, HOME=WORK / "linux-home"):
        check("on Linux none of the Windows layouts is found",
              kernel_client.find_kernel() is None, kernel_client.find_kernel())
    sys.platform = REAL_PLATFORM
finally:
    sys.platform = REAL_PLATFORM
    kernel_client._SEARCH = saved_search

section("is a process alive (Windows never asks with os.kill)")


class FakeKernel32:
    """OpenProcess / GetExitCodeProcess / CloseHandle, answering as told."""

    def __init__(self, handle=7, code=259, error=0, exit_ok=True):
        self.handle, self.code, self.error, self.exit_ok = handle, code, error, exit_ok
        self.calls, self.closed = [], []

    def OpenProcess(self, access, inherit, pid):
        self.calls.append((access, inherit, pid))
        return self.handle

    def GetExitCodeProcess(self, handle, ref):
        ref._obj.value = self.code
        return self.exit_ok

    def CloseHandle(self, handle):
        self.closed.append(handle)


real_kill = os.kill
killed = []
os.kill = lambda *a: killed.append(a)       # Windows' os.kill would terminate
try:
    k = FakeKernel32(code=259)
    got = portable.pid_alive(4242, nt=True, kernel32=k, last_error=lambda: 0)
    check("a running process (STILL_ACTIVE) is alive", got is True, got)
    check("  ...asked with PROCESS_QUERY_LIMITED_INFORMATION for that pid, and the "
          "handle closed", k.calls == [(0x1000, False, 4242)] and k.closed == [7], (k.calls, k.closed))
    got = portable.pid_alive(4242, nt=True, kernel32=FakeKernel32(code=0), last_error=lambda: 0)
    check("one that has exited is not", got is False, got)
    got = portable.pid_alive(4242, nt=True, kernel32=FakeKernel32(handle=0),
                             last_error=lambda: 87)
    check("no process of that id (ERROR_INVALID_PARAMETER) is not", got is False, got)
    got = portable.pid_alive(4242, nt=True, kernel32=FakeKernel32(handle=0),
                             last_error=lambda: 5)
    check("another user's (ERROR_ACCESS_DENIED) cannot be told: None, never deleted",
          got is None, got)
    got = portable.pid_alive(4242, nt=True, kernel32=FakeKernel32(exit_ok=False),
                             last_error=lambda: 0)
    check("an exit code that cannot be read: None", got is None, got)
    check("os.kill was never called on the Windows route", killed == [], killed)
finally:
    os.kill = real_kill
check("not a number, or 0: None", portable.pid_alive("abc") is None
      and portable.pid_alive(0) is None)
if os.name != "nt":
    check("POSIX: this process is alive", portable.pid_alive(os.getpid(), nt=False) is True)
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    check("POSIX: a process that has exited is not",
          portable.pid_alive(gone.pid, nt=False) is False)

# The two callers delete a dead process's folder and keep a live one's, on the
# Windows route too (where os.kill must not be reached at all).
store = WORK / "open-designs"
(store / "999999").mkdir(parents=True)
(store / str(os.getpid())).mkdir()
(store / "notes").mkdir()
real_alive = portable.pid_alive
portable.pid_alive = lambda pid, **kw: pid == os.getpid()
os.kill = lambda *a: killed.append(a)
try:
    with Env(AI_CAD_KERNEL_HOME=WORK / "kernel-home"):
        kernel_client._design_store()
    import athena_mcp
    pools = WORK / "pools"
    (pools / "999999").mkdir(parents=True)
    (pools / str(os.getpid())).mkdir()
    athena_mcp._clean_stale_pools(pools)
finally:
    portable.pid_alive = real_alive
    os.kill = real_kill
check("a dead process's open-designs folder is removed, a live one's and another "
      "name kept", sorted(p.name for p in store.iterdir()) == sorted([str(os.getpid()), "notes"]),
      sorted(p.name for p in store.iterdir()))
check("  ...and so are the MCP server's kernel folders",
      [p.name for p in pools.iterdir()] == [str(os.getpid())])
check("  ...without os.kill", killed == [], killed)

section("the contract's lock")


class FakeMsvcrt:
    LK_NBLCK, LK_UNLCK = 2, 0

    def __init__(self, busy=False):
        self.busy, self.calls = busy, []

    def locking(self, fd, mode, nbytes):
        self.calls.append((mode, nbytes))
        if self.busy and mode == self.LK_NBLCK:
            raise OSError(36, "Resource deadlock avoided")


lockfile = WORK / "x.lock"
with open(lockfile, "a+") as handle:
    handle.write("abc")
    m = FakeMsvcrt()
    taken = portable.try_lock(handle, nt=True, msvcrt=m)
    check("Windows: msvcrt.locking, non-blocking, one byte", taken and m.calls == [(2, 1)], m.calls)
    check("  ...at the file's start (an 'a+' handle sits at its end)", handle.tell() == 0)
    portable.unlock(handle, nt=True, msvcrt=m)
    check("  ...released the same way", m.calls[-1] == (0, 1), m.calls)
    check("a lock held elsewhere is not taken",
          portable.try_lock(handle, nt=True, msvcrt=FakeMsvcrt(busy=True)) is False)
if os.name != "nt":
    with open(lockfile, "a+") as one, open(lockfile, "a+") as two:
        check("POSIX: flock is taken", portable.try_lock(one, nt=False))
        check("  ...and a second handle cannot take it while it is held",
              portable.try_lock(two, nt=False) is False)
        portable.unlock(one, nt=False)
        check("  ...until it is released", portable.try_lock(two, nt=False))
        portable.unlock(two, nt=False)

import project_contract  # noqa: E402
project = WORK / "project"
project.mkdir()
real_try = portable.try_lock
portable.try_lock = lambda handle: False
try:
    try:
        with project_contract.locked(project, seconds=0.1):
            pass
        said = None
    except project_contract.ContractFileError as exc:
        said = str(exc)
finally:
    portable.try_lock = real_try
check("a lock that stays held is waited for and then said, in words",
      said and "stayed locked" in said, said)
with project_contract.locked(project):
    inside = True
check("  ...and an ordinary write still takes and releases it", inside)

section("gmsh and ccx beside the kernel")
_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")
check("Windows tries gmsh.exe, then gmsh", fem.tool_names("gmsh", nt=True) == ("gmsh.exe", "gmsh"))
check("  ...elsewhere gmsh only", fem.tool_names("gmsh", nt=False) == ("gmsh",))
kbin = WORK / "FreeCAD" / "bin"
fake_exe = touch(kbin / "freecadcmd.exe")
gmsh = touch(kbin / "gmsh.exe")
gmsh.chmod(0o755)
real_exe = sys.executable
sys.executable = str(fake_exe)
try:
    with Env(AI_CAD_GMSH=None, PATH=empty_bin):
        got = fem.find_tool("gmsh", nt=True)
        got_posix = fem.find_tool("gmsh", nt=False)
finally:
    sys.executable = real_exe
check("the kernel finds bin\\gmsh.exe beside freecadcmd.exe",
      got is not None and Path(got).resolve() == gmsh.resolve(), got)
check("  ...and off Windows looks for gmsh, not gmsh.exe", got_posix is None, got_posix)
check("fem's children open no console window on Windows (CREATE_NO_WINDOW in its run)",
      "**NO_WINDOW" in (ROOT / "kernel" / "athena_kernel" / "fem.py").read_text())

import athena_mcp_cli  # noqa: E402
ccx = touch(kbin / "ccx.exe")
with as_windows(), Env(AI_CAD_CCX=None, PATH=empty_bin):
    got = athena_mcp_cli._solver("ccx", fake_exe)
check("doctor finds ccx.exe beside the kernel on Windows",
      got is not None and Path(got).resolve() == ccx.resolve(), got)

section("no console window, and the kernel's start")
for rel in ("kernel/athena_kernel/motion.py", "kernel/athena_kernel/dyn_control.py"):
    check(f"{rel} starts its child with CREATE_NO_WINDOW on Windows",
          '{"creationflags": 0x08000000} if os.name == "nt" else {}' in (ROOT / rel).read_text())
check("kernel_client starts the kernel with portable.popen_flags()",
      "**portable.popen_flags()" in (ROOT / "kernel_client.py").read_text())

section("the controller's pipe without select")
dyn_control = importlib.import_module("athena_kernel.dyn_control")
echo = subprocess.Popen(
    [sys.executable, "-c",
     "import sys\nfor line in sys.stdin:\n"
     "    sys.stdout.write(line if line.strip() != '\"quiet\"' else '')\n"
     "    sys.stdout.flush()\n"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
pipe = dyn_control._Pipe(echo, threaded=True)
check("Windows reads the pipe with a thread", pipe.threaded and pipe.chunks is not None)
pipe.send({"a": 1, "t": "°"})
check("  ...a line sent comes back whole", pipe.recv(10) == {"a": 1, "t": "°"})
pipe.send("quiet")
try:
    pipe.recv(0.3)
    timed = False
except TimeoutError:
    timed = True
check("  ...no answer in time is a TimeoutError, as with select", timed)
echo.stdin.close()
try:
    pipe.recv(10)
    ended = False
except EOFError:
    ended = True
check("  ...and the controller's end is an EOFError", ended)
echo.wait()
check("POSIX still uses select by default",
      os.name == "nt" or dyn_control._Pipe(subprocess.Popen(
          [sys.executable, "-c", "pass"], stdout=subprocess.PIPE, stdin=subprocess.PIPE)
      ).threaded is False)

section("the MCP server's stdin and stdout")
import mcp_stdio  # noqa: E402
raw = io.BytesIO('{"t": "40 °, Ø 6"}\n'.encode("utf-8"))
ansi = io.TextIOWrapper(raw, encoding="cp1252")
got = mcp_stdio.utf8_stdin(ansi).readline()
check("a pipe opened in the ANSI code page is read as UTF-8", "°" in got and "Ø" in got, got)
for rel in ("mcp_stdio.py", "kernel/athena_kernel/server.py",
            "kernel/athena_kernel/controller_host.py"):
    text = (ROOT / rel).read_text()
    check(f"{rel}: its protocol stdout ends lines with \\n, never \\r\\n",
          'os.fdopen(os.dup(1), "w"' in text and 'newline="\\n")' in text)

section("Claude Desktop's config")
with as_windows(), Env(APPDATA=WORK / "Roaming"):
    got = athena_mcp_cli.desktop_config()
check("on Windows it is %APPDATA%\\Claude\\claude_desktop_config.json",
      got == WORK / "Roaming" / "Claude" / "claude_desktop_config.json", got)
with as_windows(), Env(APPDATA=None):
    got = athena_mcp_cli.desktop_config()
check("  ...~/AppData/Roaming when APPDATA is not set",
      got == Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json", got)
sys.platform = "linux"
got = athena_mcp_cli.desktop_config()
sys.platform = REAL_PLATFORM
check("Linux is unchanged", got == Path.home() / ".config" / "Claude" / "claude_desktop_config.json")

check("ctypes is importable here, as the Windows route needs", ctypes.c_ulong is not None)
section("putting a file in place while another program has it open")
one, two = WORK / "new.txt", WORK / "old.txt"
one.write_text("new")
two.write_text("old")
REAL_REPLACE, tries = os.replace, []


def held_twice(a, b):
    tries.append(1)
    if len(tries) < 3:
        raise PermissionError(13, "in use", str(b))
    REAL_REPLACE(a, b)


os.replace = held_twice
try:
    portable.replace(one, two, nt=True)
    check("it is tried again until it is let go", two.read_text() == "new" and len(tries) == 3)
    tries.clear()
    one.write_text("newer")
    try:
        portable.replace(one, two, nt=False)
        check("elsewhere a refusal is a refusal", False)
    except PermissionError:
        check("elsewhere a refusal is a refusal", len(tries) == 1)
finally:
    os.replace = REAL_REPLACE

raise SystemExit(report(min_checks=60))
