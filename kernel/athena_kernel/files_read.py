"""WHICH FILES A RUN OF THE PROJECT'S OWN CODE READ, so that a result kept from it is not used again
once one of them has changed (docs/sim/script.md, "As a requirement").

The code may import, open or list anything, so what it depends on cannot be read off its text. Each
process that runs it (`dyn_engine.py` for a world, `controller_host.py`, `link_host.py`,
`script_host.py`) calls `follow()`, and Python itself then says every file it opens and every folder it
lists (`sys.addaudithook`). Each is written at once to the file named by `VAR` in the environment, so a
process that is killed has still said what it read. The process that started it all reads that with
`marks`, which is {path: a hash of it}; `changed` says which are no longer so.

What this cannot see: a file opened by a library's own C code (the code names it with `w.file` or
`file(...)`, which are followed), a program the code starts, the network, the clock. Python's own files,
installed packages and this harness's are left out.

No FreeCAD; the harness imports this same file (`files_read.py` in the root)."""
import contextlib
import functools
import hashlib
import importlib.util
import json
import os
import sys
import tempfile

VAR = "ATHENA_FILES_READ"
_state = {"to": None, "seen": set(), "busy": False}


def _left_out():
    here = os.path.dirname(os.path.abspath(__file__))
    return tuple(os.path.join(os.path.realpath(p), "") for p in
                 {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix, here, "/proc", "/sys", "/dev"}
                 if p and os.path.realpath(p) != os.path.sep)


def _when(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def note(path, how="read"):
    """Say that *path* was read (or "wrote", "listed")."""
    to = _state["to"]
    if to is None or not isinstance(path, (str, bytes, os.PathLike)):
        return
    path = os.path.realpath(os.fsdecode(path))
    if os.path.basename(os.path.dirname(path)) == "__pycache__":
        if how != "read" or not path.endswith(".pyc"):
            return
        try:                                    # the compiled copy of a file beside it
            path = importlib.util.source_from_cache(path)
        except ValueError:
            return
    if (how, path) in _state["seen"] or path.startswith(_state["out"]) or path == to \
            or "site-packages" in path or "dist-packages" in path:
        return
    _state["seen"].add((how, path))
    with open(to, "a", encoding="utf-8") as fh:
        fh.write(json.dumps([how, path, _when(path)]) + "\n")


def _hear(event, args):
    if event not in ("open", "os.listdir", "os.scandir") or _state["busy"]:
        return
    _state["busy"] = True
    try:
        if event == "open":
            path, _, flags = args
            wrote = isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR)
            note(path, "wrote" if wrote else "read")
        else:
            if not sys._getframe(1).f_code.co_filename.startswith("<frozen importlib"):   # (looking for a module)
                note("." if args[0] is None else args[0], "listed")
    except Exception:                           # never the project's problem
        pass
    finally:
        _state["busy"] = False


def follow():
    """From here on, say what this process reads, if somebody asked (`VAR`)."""
    to = os.environ.get(VAR)
    if to and _state["to"] is None:
        _state.update(to=os.path.realpath(to), out=_left_out())
        sys.addaudithook(_hear)


def say(path, environ=None):
    """Say that a run rests on *path*, from the process that started it (`heard`)."""
    to = (os.environ if environ is None else environ).get(VAR)
    if to:
        with open(to, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(["read", os.path.realpath(path), _when(path)]) + "\n")


def now(paths) -> dict:
    """The marks of files the harness itself reads for a run."""
    return {str(p): _mark(str(p), "read") for p in paths}


def _mark(path, how):
    if how == "listed":
        try:
            names = sorted(n for n in os.listdir(path) if n != "__pycache__")
        except OSError:
            return "no folder"
        return "names " + hashlib.sha256("\n".join(names).encode("utf-8", "replace")).hexdigest()
    try:
        with open(path, "rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    except OSError:
        return "no file"


def said(query):
    """A kernel query that may run the project's code: its answer with `files_read` in it."""
    @functools.wraps(query)
    def asked(*args, **kwargs):
        with heard() as to:
            out = query(*args, **kwargs)
            got = marks(to) if to else {}
        if got and isinstance(out, dict):
            out["files_read"] = got
        return out
    return asked


def marks(to) -> dict:
    """{path: what it holds now} of what the processes that wrote to *to* read. A file they wrote
    first is their own, and left out."""
    first = {}
    try:
        with open(to, encoding="utf-8") as fh:
            for line in fh:
                how, path, when = json.loads(line)
                first.setdefault(path, (how, when))
    except (OSError, ValueError):
        pass
    return {path: _mark(path, how) if how == "listed" or _when(path) == when else "changed while it ran"
            for path, (how, when) in first.items() if how != "wrote"}


def changed(was) -> list[str]:
    """Those of {path: mark} that are no longer as they were."""
    return [p for p, mark in (was or {}).items()
            if _mark(p, "listed" if mark.startswith(("names ", "no folder")) else "read") != mark]


@contextlib.contextmanager
def heard(environ=None):
    """A file for the processes started inside the block to say what they read: its path, put in
    *environ* (this process's own if None). `marks` it before the block ends."""
    env = os.environ if environ is None else environ
    before = env.get(VAR)
    if before and environ is None:              # (a run inside a run: said once, by the outer one)
        yield None
        return
    fd, to = tempfile.mkstemp(prefix="athena-read-")
    os.close(fd)
    env[VAR] = to
    try:
        yield to
    finally:
        if before is None:
            env.pop(VAR, None)
        else:
            env[VAR] = before
        with contextlib.suppress(OSError):
            os.unlink(to)
