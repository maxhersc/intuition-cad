"""design_file.py — a design as one plain JSON file, `<name>.athena`.

    {"format": 1, "id": ..., "name": ...,
     "brief": ..., "requirements": ..., "plan": ..., "materials_plan": ...,
     "recipe": [...]}

The recipe is how the part is made: every catalog action that succeeded, with
its slots. Opening replays it into a fresh kernel document (`design_store`),
which rebuilds the part AND the history rewind and the fast path need. The
spec, the plan (which holds the parameters) and the brief are what those
edits read. The chat is not in the file: the app keeps the conversation, so a
file someone shares carries none of it.

DESIGN_FILES.md has the reasoning, including what the first design of this
file had (a zip with the geometry and a fingerprint) and why it was dropped.

No model and no CAD, like `projects.py`. Pure functions over files and dicts.

WRITTEN ATOMICALLY: a temporary file in the same folder, flushed to disk, then
`os.replace`d over the target, so a crash leaves the old file or the new one
and never half of either (`session._atomic_write`'s rule). A file that was
written by a newer Intuition CAD is refused with the version it needs, never guessed
at.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

import portable

#: The file's extension, beside the hidden `.athena/` folder of run papers.
EXTENSION = ".athena"

#: Bumped when a field changes meaning. A newer file is refused.
FORMAT_VERSION = 1

#: What a file holds of a session. Nothing else is written: the conversation
#: is the app's, and a path on this Mac means nothing on another.
FIELDS = ("brief", "requirements", "plan", "materials_plan", "recipe")

#: The name a design no run has named yet is saved under.
UNTITLED = "Untitled"
#: A long part name made a file name the file system refused ("File name too
#: long"); room is left for " 2" and the extension.
MAX_STEM = 100

#: Characters a file name cannot hold on macOS. Replaced, not dropped, so
#: "M3/M4 bracket" stays readable.
_UNSAFE = re.compile(r'[/\\:*?"<>|\x00-\x1f]')


class DesignFileError(Exception):
    """The file cannot be read or written. The message says why, for a user."""


class TooNew(DesignFileError):
    """The file is from a newer Intuition CAD. `needs` is the format it was written in."""

    def __init__(self, needs: int):
        super().__init__(
            f"This design was saved by a newer Intuition CAD (file format {needs}; "
            f"this one reads up to {FORMAT_VERSION}). Update Intuition CAD to open it.")
        self.needs = needs


# ── names and places ────────────────────────────────────────────────────────

def file_name(name: str) -> str:
    """`Mug.athena` from a design's name."""
    stem = _UNSAFE.sub("-", str(name or ""))[:MAX_STEM]
    stem = stem.encode()[:200].decode(errors="ignore").strip().strip(".").strip()
    return (stem or UNTITLED) + EXTENSION


def unique_path(folder: str | Path, name: str) -> Path:
    """`Mug.athena` in *folder*, or `Mug 2.athena` when that is another
    design's. Nothing is created."""
    folder = Path(folder).expanduser()
    first = file_name(name)
    stem = first[: -len(EXTENSION)]
    candidate, number = folder / first, 1
    while candidate.exists():
        number += 1
        candidate = folder / f"{stem} {number}{EXTENSION}"
    return candidate


def default_folder() -> Path:
    """Where a design that is in no project is saved (DESIGN_FILES.md).

    Made on first use by whoever writes there, not here: asking where a file
    would go must not create folders.
    """
    return Path.home() / "Documents" / "Athena"


# ── the file ────────────────────────────────────────────────────────────────

def contents(design: dict, *, name: str) -> dict:
    """The file's contents for a session given as a dict (`to_dict()`).

    Only `FIELDS` are taken. There is no time in the file: the commit that
    holds it says when, and a time would make every design changed on two
    git branches conflict on that one line (GITHUB.md §3). Files written
    before this carry `saved`; `same_design` still ignores it.
    """
    out = {"format": FORMAT_VERSION, "id": str(design.get("id") or ""),
           "name": str(name or UNTITLED)}
    for key in FIELDS:
        out[key] = design.get(key)
    return out


def same_design(a: dict | None, b: dict | None) -> bool:
    """Whether two files hold the same design (all but an old file's `saved`)."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return ({k: v for k, v in a.items() if k != "saved"}
            == {k: v for k, v in b.items() if k != "saved"})


def write(path: str | Path, data: dict) -> Path:
    """Write *data* to *path* atomically. Returns the path.

    Raises `DesignFileError` for anything that stops it: a folder that is not
    there, a disk that is full. The file that was at *path* is untouched by a
    write that did not finish.
    """
    path = Path(path).expanduser()
    if not path.parent.is_dir():
        raise DesignFileError(f"The folder {path.parent} does not exist.")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        portable.replace(tmp, path)
    except OSError as exc:
        raise DesignFileError(f"{path.name} could not be written: {exc}")
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return path


def read(path: str | Path) -> dict:
    """The file at *path*, as the dict `contents` made. Raises `DesignFileError`
    (`TooNew` for a newer format) with a sentence for the user; never returns
    a half-read file."""
    path = Path(path).expanduser()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DesignFileError(f"{path.name} is not there.")
    except (OSError, UnicodeDecodeError):
        raise DesignFileError(f"{path.name} could not be read.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise DesignFileError(f"{path.name} is not an Intuition CAD design file, or "
                              "it is damaged.")
    if not isinstance(data, dict):
        raise DesignFileError(f"{path.name} is not an Intuition CAD design file.")
    version = data.get("format")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise DesignFileError(f"{path.name} has no readable format version.")
    if version > FORMAT_VERSION:
        raise TooNew(version)
    if not isinstance(data.get("id"), str) or not data["id"]:
        raise DesignFileError(f"{path.name} does not say which design it is.")
    recipe = data.get("recipe")
    if not isinstance(recipe, list) or not all(isinstance(e, dict) for e in recipe):
        raise DesignFileError(f"{path.name} has no recipe to rebuild the part "
                              "from.")
    for key in ("requirements", "plan", "materials_plan"):
        if data.get(key) is not None and not isinstance(data[key], dict):
            raise DesignFileError(f"{path.name} has a {key} that is not "
                                  "readable.")
    if data.get("brief") is not None and not isinstance(data["brief"], str):
        raise DesignFileError(f"{path.name} has a brief that is not readable.")
    return data
