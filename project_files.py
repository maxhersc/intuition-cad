"""Designs as files in a project folder (ENGINEERING_MCP.md sections 3, 4, 5).

A PROJECT is a folder (usually a git repository). A DESIGN is a Python file in
it: `parts/<name>.py`, today's design program (`P = {...}` and FreeCAD `Part`
code with `ops.<id>()`), plain text a client reads, edits, greps and diffs with
its own tools. THE FILE IS THE TRUTH and the kernel only holds a build of it:

    robot-arm/
      ATHENA.md           the person's rules (unchanged)
      parts/              one design program per part   base.py  shoulder.py
      assemblies/         (empty until assemblies are built)
      build/              written by the server, gitignored: renders, exports,
                          a record of each build, the last check, big answers

This module is the pure half: naming, reading, hashing and writing the files,
what a build leaves behind and how two builds differ, and the project in one
answer. No kernel, no model, no network. `athena_mcp.py` is the half that
builds.

HOW A DESIGN IS NAMED. A call's `design` is either a path inside the project
(`parts/base.py`, `assemblies/arm.py`) or a bare name (`base`, which is
`parts/base.py`, or `assemblies/base.py` when there is no such part). The server keeps one design per file; the file's path
relative to the project, in `/` form, is its identity (`DesignRef.rel`), so the
same file is the same design on every call, in every server process and across
restarts. A call that names no design acts on the server's SCRATCH design, the
old default, which has no file.

WHAT "BUILT" MEANS. `build` runs the file's text exactly as `program` runs
code, then records the SHA-256 of that text and a table of what it made. A
second `build` of text with the same hash is free as long as the kernel still
holds that part (the caller checks the kernel's state against the recorded
`fingerprint`); the record is also written under `build/` so a `project` in
another server process (an agent team's teammate) can say which files changed
since anyone last built them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import portable

PARTS = "parts"
ASSEMBLIES = "assemblies"
BUILD = "build"
SUFFIX = ".py"

#: A name that is not a path.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

#: Longest answer a tool puts in the conversation. Claude Code cuts a result
#: at 25,000 tokens; past this the whole answer goes to a file under `build/`
#: and the reply says where.
BIG_ANSWER_CHARS = 20_000


class DesignError(ValueError):
    """A design that cannot be named or read, in words for the client."""


@dataclass(frozen=True)
class DesignRef:
    """A design as the project names it."""
    project: Path
    rel: str                  # "parts/base.py", `/` form, relative to the project
    path: Path                # absolute

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def slug(self) -> str:
        """The file's identity as one folder-safe word (`parts__base`)."""
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", self.rel[:-len(SUFFIX)].replace("/", "__"))

    @property
    def exists(self) -> bool:
        return self.path.is_file()


def project_root(folder) -> Path | None:
    """The project folder as a resolved path, or None for none."""
    if not folder:
        return None
    try:
        root = Path(folder).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def resolve(project, design) -> DesignRef:
    """The design a client named: a path inside the project, or a bare name.

    Raises `DesignError` with a sentence when there is no project, the name
    is empty, the path leaves the project (a `..`, a link out) or is not a
    `.py` file. It does not need the file to exist (`program` makes it)."""
    root = project_root(project)
    if root is None:
        raise DesignError(
            "this server has no project folder, so a design cannot be a file. "
            "Start it in the project's folder (Claude Code does), or leave "
            "`design` out to work on the scratch design that lives only here.")
    text = str(design or "").strip()
    if not text:
        raise DesignError("`design` is empty: name a path in the project "
                          "(`parts/base.py`) or a part's name (`base`).")
    if "/" not in text and "\\" not in text and not text.endswith(SUFFIX):
        if not _NAME.match(text):
            raise DesignError(
                f"`{text}` is not a part name: use letters, digits, `_`, `-` "
                f"and `.`, up to 64 characters (or a path such as `parts/base.py`).")
        # a bare name is a part; if there is no such part but there is an
        # assembly of that name, it is the assembly (`integrate arm`)
        as_part = root / PARTS / f"{text}{SUFFIX}"
        as_assembly = root / ASSEMBLIES / f"{text}{SUFFIX}"
        text = (f"{ASSEMBLIES}/{text}{SUFFIX}"
                if not as_part.exists() and as_assembly.exists()
                else f"{PARTS}/{text}{SUFFIX}")
    if not text.endswith(SUFFIX):
        raise DesignError(f"`{text}` is not a design file: a design is a `{SUFFIX}` file.")
    raw = Path(text)
    path = raw if raw.is_absolute() else root / raw
    try:
        resolved = path.resolve(strict=False)
        rel = resolved.relative_to(root)
    except (ValueError, OSError, RuntimeError):
        raise DesignError(f"`{text}` is outside the project folder ({root}); a "
                          f"design is a file inside it.") from None
    if rel.parts and rel.parts[0] == BUILD:
        raise DesignError(f"`{rel.as_posix()}` is under `{BUILD}/`, which the server "
                          f"writes; keep designs in `{PARTS}/`.")
    if resolved.name.startswith("."):
        raise DesignError(f"`{rel.as_posix()}` is a hidden file, not a design.")
    return DesignRef(root, rel.as_posix(), resolved)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read(ref: DesignRef) -> str:
    """The file's text. `DesignError` says what is wrong in words."""
    if not ref.exists:
        raise DesignError(
            f"`{ref.rel}` does not exist. Write the design there with your file "
            f"tools, or call `program` with `design: \"{ref.rel}\"` and the code "
            f"to create it.")
    try:
        return ref.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DesignError(f"`{ref.rel}` could not be read as UTF-8 text: {exc}") from None


def write_atomic(path: Path, text: str) -> None:
    """Replace *path* with *text* in one step, so a reader (another server, the
    person's editor, git) never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        portable.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── what a build leaves ─────────────────────────────────────────────────────

def body_table(state: dict | None) -> list[dict]:
    """The bodies of a state as `{name, size_mm, volume_cm3, part}`, in order."""
    table = []
    for body in (state or {}).get("bodies") or []:
        if not isinstance(body, dict) or "name" not in body:
            continue
        box = body.get("bounding_box_mm") or {}
        try:
            size = [round(float(b) - float(a), 3)
                    for a, b in zip(box["min"], box["max"])]
        except (KeyError, TypeError, ValueError):
            size = None
        table.append({"name": str(body["name"]), "size_mm": size,
                      "volume_cm3": body.get("volume_cm3"),
                      "part": body.get("component")})
    return table


def fingerprint(state: dict | None) -> str:
    """What identifies the part a kernel holds: its bodies' names, sizes and
    volumes, rounded to what a rebuild reproduces. Two states with the same
    fingerprint are the same part for the question "is this build still
    here"."""
    rows = [[b["name"], b["size_mm"], round(float(b["volume_cm3"] or 0), 3), b["part"]]
            for b in sorted(body_table(state), key=lambda b: b["name"])]
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]


def _size_text(size) -> str:
    return " x ".join(f"{v:g}" for v in size) + " mm" if size else "size unknown"


def table_lines(table: list[dict]) -> list[str]:
    return [f"  {b['name']}  {_size_text(b['size_mm'])}  "
            f"{(b['volume_cm3'] or 0):g} cm3" + (f"  (part {b['part']})" if b["part"] else "")
            for b in table]


def diff(before: list[dict] | None, after: list[dict]) -> list[str]:
    """Lines saying what a build changed against the one before it: bodies
    added, removed, resized or changed in volume. Empty when nothing did."""
    if before is None:
        return []
    old = {b["name"]: b for b in before}
    new = {b["name"]: b for b in after}
    lines = []
    for name in new:
        if name not in old:
            lines.append(f"+ {name}  {_size_text(new[name]['size_mm'])}")
    for name in old:
        if name not in new:
            lines.append(f"- {name}")
    for name in new:
        if name in old:
            a, b = old[name], new[name]
            bits = []
            if a["size_mm"] != b["size_mm"]:
                bits.append(f"size {_size_text(a['size_mm'])} -> {_size_text(b['size_mm'])}")
            va, vb = a["volume_cm3"] or 0, b["volume_cm3"] or 0
            if abs(va - vb) > 0.0005 * max(1.0, abs(va)):
                bits.append(f"volume {va:g} -> {vb:g} cm3")
            if a["part"] != b["part"]:
                bits.append(f"part {a['part']} -> {b['part']}")
            if bits:
                lines.append(f"~ {name}  " + "; ".join(bits))
    return lines


def total_volume(table: list[dict]) -> float:
    return round(sum(float(b["volume_cm3"] or 0) for b in table), 4)


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ── the build record, on disk ───────────────────────────────────────────────

def build_dir(project: Path) -> Path:
    return project / BUILD


def record_path(ref: DesignRef) -> Path:
    return build_dir(ref.project) / f"{ref.slug}.build.json"


def write_record(ref: DesignRef, record: dict) -> bool:
    """Leave the record of a build under `build/`. Never raises: a project
    folder that cannot be written costs the caller its `project` answer, not
    the build."""
    try:
        write_atomic(record_path(ref), json.dumps(record, indent=1) + "\n")
        return True
    except OSError:
        return False


def read_record(ref: DesignRef) -> dict | None:
    try:
        data = json.loads(record_path(ref).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def check_path(ref: DesignRef) -> Path:
    return build_dir(ref.project) / f"{ref.slug}.check.json"


def write_check(ref: DesignRef, record: dict) -> bool:
    try:
        write_atomic(check_path(ref), json.dumps(record, indent=1) + "\n")
        return True
    except OSError:
        return False


def read_check(ref: DesignRef) -> dict | None:
    try:
        data = json.loads(check_path(ref).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def big_answer(project: Path | None, name: str, text: str) -> str:
    """*text* if it fits in a reply; else a short answer that names the file the
    whole of it was written to under `build/` (Claude Code cuts a result at
    25,000 tokens, so it can read the file with its own tools)."""
    if len(text) <= BIG_ANSWER_CHARS or project is None:
        return text
    path = build_dir(project) / name
    try:
        write_atomic(path, text)
    except OSError:
        return text[:BIG_ANSWER_CHARS] + "\n...(cut; the project folder could not be written)"
    head = text[:1500].rsplit("\n", 1)[0]
    return (f"{head}\n...\nThe whole answer is {len(text):,} characters; it is in "
            f"{path.relative_to(project).as_posix()} (read it with your file tools).")


# ── the layout ──────────────────────────────────────────────────────────────

def parts_listing(project: Path) -> list[DesignRef]:
    """Every `.py` design under `parts/` and `assemblies/`, by path."""
    out = []
    for folder in (PARTS, ASSEMBLIES):
        base = project / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob(f"*{SUFFIX}")):
            if any(p.startswith(".") or p == "__pycache__" for p in path.relative_to(project).parts):
                continue
            try:
                out.append(resolve(project, path.relative_to(project).as_posix()))
            except DesignError:
                continue
    return out


def init(project, name: str | None = None) -> tuple[list[str], list[str]]:
    """Lay the project out in *project*: `parts/`, `assemblies/`, `build/`
    (gitignored). Returns (what was made, what was already there). Nothing that
    exists is touched; `.gitignore` gains one line if it lacks `build/`."""
    root = project_root(project)
    if root is None:
        raise DesignError("there is no project folder to lay out: start the "
                          "server in the project's folder.")
    made, kept = [], []

    def folder(rel):
        path = root / rel
        if path.is_dir():
            kept.append(f"{rel}/")
        else:
            path.mkdir(parents=True, exist_ok=True)
            made.append(f"{rel}/")

    folder(PARTS)
    folder(ASSEMBLIES)
    keep = root / ASSEMBLIES / ".gitkeep"       # git does not track an empty folder
    if not keep.exists() and not any((root / ASSEMBLIES).iterdir()):
        keep.write_text("", encoding="utf-8")
    folder(BUILD)
    ignore = root / ".gitignore"
    try:
        text = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None:
        kept.append(".gitignore (could not be read, so `build/` was not added)")
    elif not any(line.strip().rstrip("/") == BUILD for line in text.splitlines()):
        ignore.write_text(text + ("" if not text or text.endswith("\n") else "\n")
                          + f"{BUILD}/\n", encoding="utf-8")
        made.append(".gitignore (a `build/` line)" if text else ".gitignore")
    else:
        kept.append(".gitignore")
    if name:
        toml = root / "project.toml"
        if toml.exists():
            kept.append("project.toml")
        else:
            toml.write_text(f"name = {json.dumps(str(name).strip())}\n", encoding="utf-8")
            made.append("project.toml")
    return made, kept


# ── a design the server holds ───────────────────────────────────────────────

class DesignFile:
    """A design file as one server process holds it: where it is, and the
    last build it made of it (`built`, None until it builds one)."""

    def __init__(self, ref: DesignRef):
        self.ref = ref
        #: {"sha256", "fingerprint", "bodies", "findings", "built_at", "seconds"}
        self.built: dict | None = None
        #: The last `check` this process ran on it: {"at", "failing", ...}.
        self.last_check: dict | None = None

    def text(self) -> tuple[str | None, str]:
        """(the file's text, '') or (None, why not)."""
        try:
            return read(self.ref), ""
        except DesignError as exc:
            return None, str(exc)

    def save(self, code: str) -> str:
        """Make the file say *code*. A sentence for the answer; '' when it
        already did. A file that cannot be written is said, never raised: the
        design was built, and the client is told its file is not."""
        try:
            if self.ref.exists and self.ref.path.read_text(encoding="utf-8") == code:
                return ""
        except (OSError, UnicodeDecodeError):
            pass
        try:
            write_atomic(self.ref.path, code)
        except OSError as exc:
            return f"WARNING: could not write {self.ref.rel}: {exc}"
        return f"Wrote {self.ref.rel} ({len(code.splitlines())} lines): the file is now the program."

    def staleness(self) -> str:
        """'' when the file is what was built; else a sentence saying so."""
        text, why = self.text()
        if self.built is None:
            return (f"({self.ref.rel} has not been built in this server yet: "
                    f"`build` reads the file and makes the part.)")
        if text is None:
            return f"({self.ref.rel} is gone from disk; this is the part as last built.)"
        if sha(text) != self.built.get("sha256"):
            return (f"({self.ref.rel} changed on disk since its last build; this is "
                    f"the part as built from the older text. `build` rebuilds.)")
        return ""
