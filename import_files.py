"""Another CAD's files in a project: a STEP from Fusion, Onshape, SolidWorks or
anything else, or a mesh (STL, 3MF, OBJ), brought into a design so Intuition
CAD's checks act on it (the harness half; the kernel half is
`kernel/athena_kernel/imports.py`).

A design program says `import_step("imports/motor.step", name=, kind=, at=,
rotate=, part=)`. The file is read by the HARNESS, never by the program: the
server finds the file in the project (`resolve`: inside the folder, links
resolved, never under `build/`), hashes its bytes, and either finds its bodies
KEPT under `build/imports/<slug>-<hash12>/` (one exact `.brep` per solid and a
`manifest.json`, found by any server process on the folder) or has the kernel
read it there (`import_file`). The program then receives those files.

The file's hash is folded into the design's `tree_sha` (`assembly_files`), so a
changed STEP makes every design that imports it, and every assembly that places
one, STALE, naming the file.

`wrapper` is the design the `import` tool writes so that one call makes a
STEP checkable with no hand-written program. Pure: no kernel and no model.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import project_files

CACHE = "imports"
MANIFEST = "manifest.json"
STEP_EXT = (".step", ".stp")
MESH_EXT = (".stl", ".3mf", ".obj")
EXTENSIONS = STEP_EXT + MESH_EXT
#: A section's points, for `wing(...)`, `blade(...)` and `airfoil(...)` in a program.
SECTION_EXT = (".dat", ".txt")
ANY = EXTENSIONS + SECTION_EXT
#: More than this is no file of a section's points.
SECTION_BYTES = 2_000_000
#: What a kept read holds; raise it when the kernel writes out something new.
FORMAT = 1
#: A kept read nobody has used for this long is removed when a newer one of the
#: same file is written.
KEEP_SECONDS = 900


class ImportFileError(ValueError):
    """A file that cannot be named or read, in words for the client."""


@dataclass(frozen=True)
class ImportRef:
    project: Path
    rel: str            # "imports/motor.step", `/` form, relative to the project
    path: Path          # absolute

    @property
    def slug(self) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", self.rel.replace("/", "__"))

    @property
    def is_mesh(self) -> bool:
        return self.path.suffix.lower() in MESH_EXT


def section_text(ref: ImportRef) -> str:
    """The text of a section's file. Raises `ImportFileError`."""
    try:
        if ref.path.stat().st_size > SECTION_BYTES:
            raise ImportFileError(f"`{ref.rel}` is too large to be a section's points")
        return ref.path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ImportFileError(f"`{ref.rel}` could not be read: {exc}") from None


def resolve(project, path, extensions=EXTENSIONS) -> ImportRef:
    """The file a program or the `import` tool named, inside the project.
    Raises `ImportFileError` in words: no project, an empty path, a path that
    leaves the project or is under `build/`, a format this does not read, no
    such file."""
    root = project_files.project_root(project)
    if root is None:
        raise ImportFileError("this server has no project folder, so there is no file to "
                              "import. Start it in the project's folder.")
    text = str(path or "").strip()
    if not text:
        raise ImportFileError("the file's path is empty: name a file in the project, "
                              "e.g. `imports/motor.step`")
    raw = Path(text).expanduser()
    full = raw if raw.is_absolute() else root / raw
    try:
        resolved = full.resolve(strict=False)
        rel = resolved.relative_to(root)
    except (ValueError, OSError, RuntimeError):
        raise ImportFileError(f"`{text}` is outside the project folder ({root}): copy it "
                              f"into the project (e.g. `imports/`) first.") from None
    if rel.parts and rel.parts[0] == project_files.BUILD:
        raise ImportFileError(f"`{rel.as_posix()}` is under `{project_files.BUILD}/`, which "
                              f"the server writes; keep imported files in `imports/`.")
    if resolved.suffix.lower() not in extensions:
        if extensions == SECTION_EXT:
            raise ImportFileError(f"`{rel.as_posix()}` is not a section's points ({', '.join(SECTION_EXT)}).")
        raise ImportFileError(f"`{rel.as_posix()}` is not a file this reads: a STEP "
                              f"({', '.join(STEP_EXT)}) or a mesh ({', '.join(MESH_EXT)}).")
    if not resolved.is_file():
        raise ImportFileError(f"`{rel.as_posix()}` does not exist in the project.")
    return ImportRef(root, rel.as_posix(), resolved)


_SHA: dict[str, tuple[int, int, str]] = {}


def file_sha(path: Path) -> str:
    """The SHA-256 of the file's bytes ('' when it cannot be read), kept by size
    and modification time so a large STEP is hashed once per change."""
    try:
        st = path.stat()
    except OSError:
        return ""
    key = str(path)
    seen = _SHA.get(key)
    if seen and seen[0] == st.st_size and seen[1] == st.st_mtime_ns:
        return seen[2]
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return ""
    _SHA[key] = (st.st_size, st.st_mtime_ns, digest.hexdigest())
    return digest.hexdigest()


def cache_root(project: Path) -> Path:
    return project_files.build_dir(project) / CACHE


def cache_dir(project: Path, ref: ImportRef, sha: str) -> Path:
    return cache_root(project) / f"{ref.slug}-{sha[:12]}"


def read_manifest(project: Path, ref: ImportRef, sha: str) -> dict | None:
    """The kept read of *ref* at hash *sha*, with each body's `brep` made
    absolute, or None when none is kept (or a file of it is gone)."""
    folder = cache_dir(project, ref, sha)
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("sha256") != sha or data.get("format") != FORMAT:
        return None
    bodies = []
    for entry in data.get("bodies") or []:
        path = folder / str(entry.get("file") or "")
        if not path.is_file():
            return None
        bodies.append({**entry, "brep": str(path)})
    try:
        os.utime(folder / MANIFEST)
    except OSError:
        pass
    return {**data, "bodies": bodies}


def new_scratch(project: Path, ref: ImportRef) -> Path:
    root = cache_root(project)
    root.mkdir(parents=True, exist_ok=True)
    scratch = root / f".{ref.slug}.{os.getpid()}.{int(time.time() * 1000)}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    return scratch


def keep(project: Path, ref: ImportRef, sha: str, scratch: Path, reply: dict,
         seconds: float = 0.0) -> dict:
    """Make what the kernel wrote into *scratch* the kept read of *ref* at
    *sha*. Another process's identical read, if first, stands."""
    keys = ("name", "product", "volume_mm3", "size_mm", "faces", "notes", "mesh", "facets")
    bodies = [{**{k: b[k] for k in keys if b.get(k) is not None},
               "file": Path(b["brep"]).name} for b in reply.get("bodies") or []]
    data = {"format": FORMAT, "file": ref.rel, "sha256": sha,
            "kind": "mesh" if ref.is_mesh else "step",
            "units": list(reply.get("units") or []),
            "units_read_as": reply.get("units_read_as") or "millimetre",
            "bodies": bodies, "not_read": list(reply.get("not_read") or []),
            "notes": list(reply.get("notes") or []),
            "read_at": project_files.now_text(), "read_seconds": round(seconds, 2)}
    (scratch / MANIFEST).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    final = cache_dir(project, ref, sha)
    if read_manifest(project, ref, sha) is not None:
        shutil.rmtree(scratch, ignore_errors=True)
    else:
        shutil.rmtree(final, ignore_errors=True)
        os.replace(scratch, final)
    _tidy(project, ref, final)
    kept = read_manifest(project, ref, sha)
    if kept is None:
        raise ImportFileError(f"could not keep the read of {ref.rel} under "
                              f"{project_files.BUILD}/{CACHE}/")
    return kept


def _tidy(project: Path, ref: ImportRef, current: Path) -> None:
    try:
        for other in cache_root(project).iterdir():
            if other == current or not other.is_dir():
                continue
            if re.fullmatch(re.escape(ref.slug) + r"-[0-9a-f]{12}", other.name):
                stamp = other / MANIFEST
                age = time.time() - (stamp.stat().st_mtime if stamp.exists()
                                     else other.stat().st_mtime)
                if age > KEEP_SECONDS:
                    shutil.rmtree(other, ignore_errors=True)
    except OSError:
        pass


# ── what an import says ─────────────────────────────────────────────────────

def _size(size) -> str:
    return " x ".join(f"{v:g}" for v in size or []) + " mm"


def report_lines(manifest: dict, outcome: str = "") -> list[str]:
    """The import in words: the file, its units, each body with its size and
    volume, and everything that is NOT a body, each with why."""
    n = len(manifest.get("bodies") or [])
    how = f", {outcome}" if outcome else ""
    lines = [f"Imported {manifest.get('file')} (sha256 {str(manifest.get('sha256'))[:12]}"
             f"{how}): {n} bod{'y' if n == 1 else 'ies'} read."]
    units = manifest.get("units") or []
    if manifest.get("kind") == "mesh":
        lines.append("  It is a MESH: each body is a faceted solid (one flat per triangle), "
                     "so no exact cylinder, fillet or hole can be read on it: `fit` and "
                     "`coaxial` find no bore, and a wall, a stress or a print slice is "
                     "read off the facets. A mesh states no unit; it was read as mm.")
    elif units:
        said = ", ".join(units)
        lines.append(f"  Units: the file states lengths in {said}; every length was "
                     f"converted to millimetres on reading"
                     + ("" if units == ["millimetre"] else " (check the sizes below)") + ".")
    for b in manifest.get("bodies") or []:
        product = (f" (\"{b['product']}\" in the file)"
                   if b.get("product") and b.get("product") != b.get("name") else "")
        extra = ""
        if b.get("mesh"):
            extra = f", MESH of {b.get('facets', '?')} triangles"
        lines.append(f"  {b['name']}{product}: {_size(b.get('size_mm'))}, "
                     f"{float(b.get('volume_mm3') or 0) / 1000:g} cm3, "
                     f"{b.get('faces', '?')} faces{extra}")
        for note in b.get("notes") or []:
            lines.append(f"    {note}")
    for gone in manifest.get("not_read") or []:
        lines.append(f"  NOT READ as a body, so NOT MEASURED by any check: "
                     f"{gone.get('name')}: {gone.get('why')}")
    for note in manifest.get("notes") or []:
        lines.append(f"  note: {note}")
    return lines


# ── the design the `import` tool writes ─────────────────────────────────────

#: The first line of a design the `import` tool wrote; such a file may be
#: written again by `import`, a file without it never is.
WRAPPER_MARK = "# Written by Intuition CAD's `import` tool"


def design_rel(file_rel: str) -> str:
    """Where `import` puts the design wrapping *file_rel*: `parts/<stem>.py`."""
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(file_rel).stem) or "imported"
    return f"{project_files.PARTS}/{stem}{project_files.SUFFIX}"


def wrapper(file_rel: str, kind: str | None = None, part: str | None = None,
            name: str | None = None) -> str:
    """The text of a design whose only content is the file: every body it
    holds, filed as one part (so `held` tests them against each other) unless
    `part` is ""."""
    args = [repr(file_rel)]
    if name:
        args.append(f"name={name!r}")
    if kind:
        args.append(f"kind={kind!r}")
    stem = Path(file_rel).stem
    part = stem if part is None else part
    if part:
        args.append(f"part={part!r}")
    return (f"{WRAPPER_MARK} from {file_rel}.\n"
            f"# Edit it freely (add bodies around the file, a `mount`, a material);\n"
            f"# once edited, `import` will not write over it.\n"
            f"bodies = import_step({', '.join(args)})\n")


def is_wrapper(text: str | None) -> bool:
    """True for a design exactly as `wrapper` writes it (comments aside): one
    `bodies = import_step(...)` line. An edited one is the person's design."""
    if not text or not text.startswith(WRAPPER_MARK):
        return False
    code = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return len(code) == 1 and code[0].startswith("bodies = import_step(")
