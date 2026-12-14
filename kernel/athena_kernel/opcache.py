"""A memory of the expensive pure operations (SPEED_BUILDS.md).

Every `build` and `program_edit` re-runs the WHOLE program, so a one-number
edit rebuilds the gears, threads, fillets and booleans it did not touch. An
operation that is a pure function of its arguments (a gear's level solid from
its outline, a fillet of a shape, the volume two shapes share) is remembered
here by EXACT arguments, and a shape argument by the SHA-1 of its exact BREP
(15 ms for a 36-tooth gear, against 1.7 s for one boolean on two of them).

  * The key is `(CODE_VERSION, kind, arguments)`. `CODE_VERSION` is a hash of
    the source of the modules whose results are remembered and of FreeCAD's
    version, so changing the code that makes a shape forgets what it made.
  * A shape comes back as a COPY (`Shape.copy()`), never the stored object,
    and the stored one is a copy of what the caller was given, so neither side
    can change the other.
  * Only a call that RETURNED is remembered. One that raised is run again, so
    a refusal keeps its words. A cached function has no side effect (no print,
    no document change); the callers keep those outside it.
  * Bounded: `MAX_ENTRIES` entries and `MAX_FACES` faces of shapes in all, the
    least recently used leaving first.
  * `AI_CAD_OPCACHE=0` turns it off (the answers are identical either way,
    which `tests/test_kernel_opcache.py` checks on the real kernel).
"""
from __future__ import annotations

import hashlib
import os
import threading
from collections import OrderedDict
from pathlib import Path

import FreeCAD as App

#: Entries kept, and faces of remembered shapes in all.
MAX_ENTRIES = 256
MAX_FACES = 60000

_LOCK = threading.RLock()
_STORE: OrderedDict = OrderedDict()
_STORE_W: dict = {}
_FACES = [0]
STATS = {"hits": 0, "misses": 0, "seconds_saved": 0.0}

#: The modules whose output is remembered: a change to any of them forgets it.
_SOURCES = ("opcache.py", "gears.py", "core.py", "finish.py", "helpers.py",
            "assembly.py", "parts.py", "model.py")
_VERSION = [None]
#: Set by a test to stand for "the code changed".
SALT = ""


def enabled() -> bool:
    return os.environ.get("AI_CAD_OPCACHE", "1") != "0"


def code_version() -> str:
    if _VERSION[0] is None:
        h = hashlib.sha1(".".join(str(v) for v in App.Version()[:4]).encode())
        here = Path(__file__).parent
        for name in _SOURCES:
            try:
                h.update((here / name).read_bytes())
            except OSError:
                h.update(name.encode())
        _VERSION[0] = h.hexdigest()[:16]
    return _VERSION[0] + SALT


def clear() -> None:
    with _LOCK:
        _STORE.clear()
        _STORE_W.clear()
        _FACES[0] = 0


def shape_key(shape) -> str:
    """The identity of a shape's exact geometry, topology and placement."""
    return hashlib.sha1(shape.exportBrepToString().encode()).hexdigest()


def _is_shape(value) -> bool:
    return hasattr(value, "exportBrepToString") and hasattr(value, "Faces")


def _faces(value) -> int:
    if isinstance(value, tuple):
        return sum(_faces(v) for v in value)
    return len(value.Faces) if _is_shape(value) else 1


def _copy(value):
    if isinstance(value, tuple):
        return tuple(_copy(v) for v in value)
    return value.copy() if _is_shape(value) else value


def memo(kind, key, compute, weight=None):
    """`compute()` once per `(kind, key)`: *key* is a tuple of plain values
    and `shape_key` strings. A shape result is returned as a copy. *weight*
    (result -> faces) sizes a result that is not a shape against `MAX_FACES`."""
    if not enabled():
        return compute()
    full = (code_version(), kind, key)
    with _LOCK:
        if full in _STORE:
            _STORE.move_to_end(full)
            STATS["hits"] += 1
            return _copy(_STORE[full])
    STATS["misses"] += 1
    result = compute()
    keep = _copy(result)
    with _LOCK:
        if full not in _STORE:
            _STORE[full] = keep
            _STORE_W[full] = weight(keep) if weight else _faces(keep)
            _FACES[0] += _STORE_W[full]
        while _STORE and (len(_STORE) > MAX_ENTRIES or _FACES[0] > MAX_FACES):
            old, _gone = _STORE.popitem(last=False)
            _FACES[0] -= _STORE_W.pop(old, 0)
    return result


def keyed(shape_and_args) -> tuple:
    """A key from arguments, a shape being its `shape_key`."""
    return tuple(shape_key(a) if _is_shape(a) else
                 (keyed(a) if isinstance(a, (list, tuple)) else repr(a))
                 for a in shape_and_args)
