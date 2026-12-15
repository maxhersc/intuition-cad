"""A shared, on-disk cache of exact answers, for several kernel processes.

`contact.cached` (shared volume, distance, validity), `measure._WALLS` (a
body's sampled wall) and `held`'s slide and take-apart tests keep their answers
by a hash of the bodies' exact BREPs and where they sit. They kept them in the
kernel process only, so a restarted kernel, a second kernel of the pool and a
second server on the same workspace each measured everything again. This module
holds the same answers in files, so they are found by every process that uses
the folder, and across restarts.

    diskcache.get(namespace, key)        -> (hit, value)
    diskcache.put(namespace, key, value)
    diskcache.cached(namespace, key, compute, min_seconds=0.0)

*key* is a tuple of strings, numbers and tuples of them (its `repr` is what is
hashed, so it must be the same text every time); *value* must be JSON (floats,
bools, strings, lists, dicts with string keys, None). Nothing else is stored,
and a value that is not JSON is simply not kept.

Where: `AI_CAD_RESULT_CACHE` names the folder; `0`, `off` or `none` turns it
off; unset, it is `result-cache/` beside the kernel's settings folder
(`FREECAD_USER_HOME`), which is `<workspace>/kernel-home` (a pool kernel's `<workspace>/mcp-kernels/<pid>/k0/home`
is taken to the workspace), so a workspace's kernels share it and a test's temporary kernel gets its own. A kernel with
neither has no disk cache.

Safe for several processes: a file is written to a temporary name and renamed
into place (readers see the whole file or none), a file records its own key
text and is ignored when that differs (a hash collision), and a file that does
not parse is ignored and removed. Every error is swallowed: the cache can make
a run faster and can never make one fail.

A VERSION KEY: files live under `v-<hash>/`, where the hash covers this
module's source, the three modules whose answers it holds (`contact`,
`measure`, `held`) and the FreeCAD version, so a change to any of them starts
an empty folder; the folders of other versions are removed once untouched for
a day.

SIZE: at most `MAX_BYTES` (256 MB; `AI_CAD_RESULT_CACHE_MB` changes it). Every
`PRUNE_EVERY` writes the folder is measured and, past the cap, the files least
recently used (a read touches the file's modification time) are removed down
to 80 % of it.
"""
import hashlib
import json
import os
import time
from pathlib import Path

MAX_BYTES = int(float(os.environ.get("AI_CAD_RESULT_CACHE_MB", "256") or 256) * 1024 * 1024)
PRUNE_EVERY = 200
OLD_VERSION_SECONDS = 24 * 3600
#: Answers that took less than this to compute are not written: recomputing
#: them is cheaper than a file.
MIN_SECONDS = 0.01

STATS = {"hits": 0, "misses": 0, "writes": 0, "errors": 0}

_state = {"dir": None, "ready": False, "writes": 0}


def _version():
    here = Path(__file__).resolve().parent
    h = hashlib.sha1()
    for name in ("diskcache.py", "contact.py", "measure.py", "held.py"):
        try:
            h.update((here / name).read_bytes())
        except OSError:
            h.update(name.encode())
    try:
        import FreeCAD as App
        h.update(repr(App.Version()).encode())
    except Exception:
        pass
    return "v-" + h.hexdigest()[:12]


def folder():
    """The cache folder for this process, or None when there is none."""
    if _state["ready"]:
        return _state["dir"]
    _state["ready"] = True
    named = os.environ.get("AI_CAD_RESULT_CACHE", "").strip()
    if named.lower() in ("0", "off", "none", "false"):
        return None
    if named:
        base = Path(named)
    else:
        home = os.environ.get("FREECAD_USER_HOME", "").strip()
        if not home:
            return None
        parts = Path(home).parts
        if "mcp-kernels" in parts:
            # a pool kernel (`<workspace>/mcp-kernels/<pid>/k0/...`): the
            # workspace's own folder, so every kernel and server of it shares
            base = Path(*parts[:parts.index("mcp-kernels")]) / "result-cache"
        else:
            base = Path(home).parent / "result-cache"
    try:
        path = base / _version()
        path.mkdir(parents=True, exist_ok=True)
        _state["dir"] = path
        _prune_versions(base, path)
    except Exception:
        _state["dir"] = None
    return _state["dir"]


def reset():
    """Forget where the folder is (the tests change the environment)."""
    _state.update(dir=None, ready=False, writes=0)


def _prune_versions(base, current):
    now = time.time()
    for other in base.iterdir():
        if other == current or not other.name.startswith("v-") or not other.is_dir():
            continue
        try:
            if now - other.stat().st_mtime > OLD_VERSION_SECONDS:
                _remove_tree(other)
        except OSError:
            pass


def _remove_tree(path):
    for p in sorted(path.rglob("*"), key=lambda q: len(q.parts), reverse=True):
        try:
            p.rmdir() if p.is_dir() else p.unlink()
        except OSError:
            pass
    try:
        path.rmdir()
    except OSError:
        pass


def _file(namespace, key):
    text = repr((namespace, key))
    digest = hashlib.sha1(text.encode()).hexdigest()
    root = folder()
    return text, (None if root is None else root / digest[:2] / (digest + ".json"))


def get(namespace, key):
    """(True, value) when this answer is kept, else (False, None)."""
    try:
        text, path = _file(namespace, key)
        if path is None:
            return False, None
        with open(path, "rb") as f:
            data = json.loads(f.read())
        if data.get("k") != text:
            return False, None
        try:
            os.utime(path)
        except OSError:
            pass
        STATS["hits"] += 1
        return True, data["v"]
    except FileNotFoundError:
        return False, None
    except Exception:
        STATS["errors"] += 1
        try:
            if path is not None:
                os.unlink(path)
        except Exception:
            pass
        return False, None


def put(namespace, key, value):
    try:
        text, path = _file(namespace, key)
        if path is None:
            return
        body = json.dumps({"k": text, "v": value}, allow_nan=False).encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        with open(tmp, "wb") as f:
            f.write(body)
        os.replace(tmp, path)
        STATS["writes"] += 1
        _state["writes"] += 1
        if _state["writes"] % PRUNE_EVERY == 0:
            prune()
    except Exception:
        STATS["errors"] += 1


def prune(limit=None):
    """Remove the least recently used files until the folder holds at most 80 %
    of *limit* (default `MAX_BYTES`) bytes. Returns how many were removed."""
    root = folder()
    if root is None:
        return 0
    limit = MAX_BYTES if limit is None else limit
    files = []
    total = 0
    try:
        for p in root.glob("*/*.json"):
            try:
                st = p.stat()
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, p))
            total += st.st_size
    except OSError:
        return 0
    if total <= limit:
        return 0
    files.sort()
    removed = 0
    for _, size, p in files:
        if total <= limit * 0.8:
            break
        try:
            p.unlink()
            total -= size
            removed += 1
        except OSError:
            pass
    return removed


def cached(namespace, key, compute, min_seconds=MIN_SECONDS):
    """The kept answer for *key*, else `compute()`, kept when it took at least
    *min_seconds* (0 keeps every answer)."""
    hit, value = get(namespace, key)
    if hit:
        return value
    STATS["misses"] += 1
    started = time.monotonic()
    value = compute()
    if time.monotonic() - started >= min_seconds:
        put(namespace, key, value)
    return value
