"""Solved results kept on disk, so a picture of one is drawn from what was solved
and never solves it again (docs/sim/pictures.md).

A RECORD is one `.npz` of arrays (32-bit, not packed: packing saved a tenth and
took ten times as long) with its facts as JSON beside them. Its name is its kind
and a hash of its arrays, so the same answer solved twice is one file, any
kernel of the workspace finds it, and it outlives a restart. A record holds its
own mesh: a result can be drawn after the design has changed, as it was, and
says so.

    save(kind, facts, arrays) -> id | None      never fails the analysis it is of
    load(id) -> Record                          a FieldError in words if it is gone
    with answering() as say: return say(answer) adds `drawable` to a query's answer

Where: `AI_CAD_FIELDS` names the folder (`0`, `off`: nothing is kept), else
`solved-fields/` in the workspace, beside the kernel's settings folder. Past
`AI_CAD_FIELDS_KEEP_GB` (1) the ones longest unused go.

No FreeCAD here."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path

try:
    import numpy as np
except ImportError:                          # pragma: no cover - the kernel has it
    np = None

KEEP_BYTES = float(os.environ.get("AI_CAD_FIELDS_KEEP_GB", "1") or 1) * 1e9
#: a record used within these seconds is never removed: its picture may be being drawn
JUST_USED_S = 60.0
_here = threading.local()


class FieldError(ValueError):
    """Why something cannot be drawn, in words."""


#: why the last result that was not kept was not, for whoever then asks for its picture
fault = ""


def failed(exc):
    """A result could not be kept. `AI_CAD_FIELDS_STRICT`, which the tests set, raises instead."""
    global fault
    if os.environ.get("AI_CAD_FIELDS_STRICT"):
        raise exc
    fault = f"{type(exc).__name__}: {exc}"[:300]


def folder():
    """The folder of records, or None where nothing is to be kept."""
    named = os.environ.get("AI_CAD_FIELDS", "").strip()
    if named.lower() in ("0", "off", "none", "false"):
        return None
    if named:
        return Path(named)
    home = os.environ.get("FREECAD_USER_HOME", "").strip()
    if not home:
        return None
    parts = Path(home).parts
    if "mcp-kernels" in parts:               # a pool kernel: the workspace's own folder
        return Path(*parts[:parts.index("mcp-kernels")]) / "solved-fields"
    return Path(home).parent / "solved-fields"


class Record:
    """One solved result: `facts` (a dict) and `arrays` (read when asked for)."""

    def __init__(self, id_, facts, arrays):
        self.id, self.facts, self._arrays = id_, facts, arrays

    def __getitem__(self, name):
        return self._arrays[name]

    def __contains__(self, name):
        return name in self._arrays

    @property
    def names(self):
        return [n for n in self._arrays if n != "facts"]


def _arrays(raw):
    out = {}
    for name, value in raw.items():
        if value is None:
            continue
        a = np.asarray(value)
        if a.dtype.kind == "f":
            a = a.astype(np.float32)
        elif a.dtype.kind in "iu" and a.dtype.itemsize > 4:
            a = a.astype(np.int32)
        out[name] = a
    return out


def save(kind, facts, arrays):
    """Keep a result. Its id, or None: a result that cannot be kept is only not drawn."""
    try:
        where = folder()
        if where is None or np is None:
            return None
        where.mkdir(parents=True, exist_ok=True)
        arrays = _arrays(arrays)
        facts = {"kind": kind, **context(), **facts}
        digest = hashlib.sha1(json.dumps(facts, sort_keys=True, default=str).encode())
        for name in sorted(arrays):
            digest.update(name.encode())
            digest.update(np.ascontiguousarray(arrays[name]))
        id_ = f"{kind}-{digest.hexdigest()[:10]}"
        path = where / f"{id_}.npz"
        if path.is_file():
            os.utime(path)
        else:
            facts["solved_at"] = time.time()
            handle, part = tempfile.mkstemp(dir=where, suffix=".part")
            try:
                with os.fdopen(handle, "wb") as fh:
                    np.savez(fh, facts=np.array(json.dumps(facts, default=str)), **arrays)
                os.replace(part, path)
            finally:
                with contextlib.suppress(OSError):
                    os.unlink(part)
            prune()
        note(id_, facts.get("fields") or [], path.stat().st_size)
        return id_
    except Exception as exc:    # noqa: BLE001 — never costs the analysis its answer
        return failed(exc)


def load(id_):
    where = folder()
    if where is None:
        raise FieldError("solved results are not being kept here (`AI_CAD_FIELDS` is off)")
    path = where / f"{id_}.npz"
    if not str(id_).replace("-", "").isalnum() or not path.is_file():
        raise FieldError(f"no solved result {str(id_)!r} is kept: it never was, or it went when newer ones "
                          f"passed {KEEP_BYTES / 1e9:g} GB. Run its `simulate` again")
    with contextlib.suppress(OSError):
        os.utime(path)
    got = np.load(path, allow_pickle=False)
    return Record(str(id_), json.loads(str(got["facts"])), got)


def rows():
    """[(id, facts-less row)] of what is kept, the latest used first."""
    where = folder()
    out = []
    for path in (where.glob("*.npz") if where and where.is_dir() else ()):
        with contextlib.suppress(OSError):
            s = path.stat()
            out.append((s.st_mtime, path.stem, s.st_size, path))
    return sorted(out, reverse=True)


def prune(keep=None):
    """Past *keep* bytes the records longest unused go; leftovers of a dead process too."""
    keep = KEEP_BYTES if keep is None else keep
    where = folder()
    now = time.time()
    for part in where.glob("*.part"):
        with contextlib.suppress(OSError):
            if now - part.stat().st_mtime > 3600:
                part.unlink()
    total = 0
    for used, _, size, path in rows():
        total += size
        if total > keep and now - used > JUST_USED_S:
            with contextlib.suppress(OSError):
                path.unlink()


# ── which record an answer is of ────────────────────────────────────────────

def _stack():
    if not hasattr(_here, "stack"):
        _here.stack, _here.context = [], []
    return _here.stack


def note(id_, fields, size=None):
    """This record is of the answer being made now (the last one said is the answer's own)."""
    if _stack():
        _stack()[-1].append((id_, list(fields), size))


def said():
    """The records kept so far for the answer being made now."""
    return [row[0] for row in _stack()[-1]] if _stack() else []


@contextlib.contextmanager
def answering():
    """Round one query: what it is called with, its answer, comes back naming its record."""
    _stack().append([])
    mine = _stack()[-1]

    def say(answer):
        if not mine or not isinstance(answer, dict) or answer.get("measured") is False:
            return answer
        id_, fields, size = mine[-1]
        row = {"result": id_, "fields": fields}
        if size:
            row["mb"] = round(size / 1e6, 2)
        return {"drawable": row, **answer}
    try:
        yield say
    finally:
        _stack().pop()


@contextlib.contextmanager
def during(**facts):
    """Facts every record kept within the block carries (`run`, `inputs`, `t_s`)."""
    _stack()
    _here.context.append(facts)
    try:
        yield
    finally:
        _here.context.pop()


def context():
    _stack()
    return {k: v for row in _here.context for k, v in row.items()}
