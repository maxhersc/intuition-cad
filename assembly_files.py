"""Assemblies as files: which designs a design places, and when it is stale
(ENGINEERING_MCP.md section 4).

An ASSEMBLY is `assemblies/<name>.py`, a design program like a part's, with one
more name in scope: `use("parts/shoulder.py", at=(0, 0, 40), name="Shoulder")`
places another design of the project as one part (`kernel/athena_kernel/
program.py`, `use`). A design that places others DEPENDS on them, and the
dependency is stated in its own text, as a call with a literal path, so it can be
read without running anything. This module is the pure half, with no kernel and
no model:

  * `dependencies` / `closure`: the designs a file places, directly and
    recursively, found by reading the program with `ast`, and a CYCLE (an
    assembly that places itself, through any depth) named in words;
  * `tree_sha`: the content hash of a design INCLUDING every design it places,
    recursively. A file with none has `tree_sha == sha256` of its own text, so a
    part's record is what step 3 wrote. Editing a part changes the tree hash of
    every assembly above it, which is how `project` says STALE and how `build`
    rebuilds exactly what changed;
  * the cache of a design's BREP files under `build/uses/`, keyed by that hash,
    so an assembly in another server process (an agent team's teammate) finds a
    part someone built without building it again.

A path computed by the program (`use(P_NAME)`) is not in the static graph: the
server records what a build actually placed and `stale_reasons` checks that as
well.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import import_files
import program_recipe
import project_files
from project_files import DesignError, DesignRef

CACHE = "uses"
MANIFEST = "manifest.json"
#: A kept build of a design nobody has touched for this long is removed when a
#: newer one is written (a teammate may still be reading a recent one).
KEEP_SECONDS = 900
#: What a kept build holds. The hash that names it is of the design's TEXT, so
#: raise this whenever the kernel writes out something it did not before: an
#: older kept build is then built again instead of being read without it.
#: 2: bodies carry their kind stamp, and the manifest the design's mounts.
#: 3: bodies carry their `imported` stamp (the file another CAD wrote).
FORMAT = 3


class AssemblyError(ValueError):
    """A dependency that cannot be followed, in words for the client."""


@dataclass
class Node:
    ref: DesignRef
    sha: str                         # SHA-256 of the file's own text, '' if unreadable
    uses: list[str] = field(default_factory=list)       # direct, as rel paths
    missing: list[str] = field(default_factory=list)    # paths that name no file
    problems: list[str] = field(default_factory=list)   # unreadable, unparsable
    #: another CAD's files it imports (`import_step`) and the files its wings' and blades'
    #: sections are read from ({"file": path}): {rel: sha256 of the bytes}
    imports: dict[str, str] = field(default_factory=dict)
    bad_imports: list[str] = field(default_factory=list)  # named, but not readable


@dataclass
class Graph:
    """Every design reachable from one root, read from disk."""
    root: str
    nodes: dict[str, Node] = field(default_factory=dict)
    cycle: list[str] | None = None

    def order(self) -> list[str]:
        """Dependencies before the designs that place them (the root last)."""
        seen: list[str] = []

        def visit(rel, stack):
            if rel in seen or rel in stack:
                return
            for dep in self.nodes[rel].uses:
                if dep in self.nodes:
                    visit(dep, stack + [rel])
            seen.append(rel)
        visit(self.root, [])
        return seen


def read_node(project: Path, ref: DesignRef) -> Node:
    """One design's own dependencies, read from its text. Never raises."""
    node = Node(ref, "")
    try:
        text = project_files.read(ref)
    except DesignError as exc:
        node.problems.append(str(exc))
        return node
    node.sha = project_files.sha(text)
    try:
        paths = program_recipe.use_calls(text)
    except program_recipe.ProgramError as exc:
        node.problems.append(str(exc))
        return node
    named = [(p, import_files.EXTENSIONS) for p in program_recipe.import_calls(text)] + [
        (p, import_files.SECTION_EXT) for p in program_recipe.section_files(text)]
    for path, kinds in named:
        try:
            iref = import_files.resolve(project, path, kinds)
        except import_files.ImportFileError as exc:
            node.bad_imports.append(f"{path} ({exc})")
            continue
        node.imports.setdefault(iref.rel, import_files.file_sha(iref.path))
    for path in paths:
        try:
            dep = project_files.resolve(project, path)
        except DesignError as exc:
            node.missing.append(f"{path} ({exc})")
            continue
        if not dep.exists:
            node.missing.append(f"{path} (no such file: {dep.rel})")
            continue
        if dep.rel not in node.uses:
            node.uses.append(dep.rel)
    return node


def graph(project: Path, ref: DesignRef) -> Graph:
    """The designs *ref* places, recursively, and the first cycle found."""
    g = Graph(ref.rel)

    def visit(r: DesignRef, stack: list[str]):
        node = g.nodes.get(r.rel)
        if node is None:
            node = g.nodes[r.rel] = read_node(project, r)
        path = stack + [r.rel]
        for dep in node.uses:
            if dep in path:
                if g.cycle is None:
                    g.cycle = path[path.index(dep):] + [dep]
            elif dep not in g.nodes:
                visit(project_files.resolve(project, dep), path)
    visit(ref, [])
    return g


def cycle_text(cycle: list[str]) -> str:
    return " -> ".join(cycle)


def tree_sha(g: Graph, rel: str | None = None, _stack: tuple = ()) -> str:
    """The content hash of *rel* (default the graph's root) with everything it
    places folded in. A design that places nothing: its own text's hash."""
    rel = rel or g.root
    node = g.nodes[rel]
    if not node.uses and not node.missing and not node.imports and not node.bad_imports:
        return node.sha
    parts = [node.sha]
    # another CAD's file it imports: its bytes are part of what the design is
    for path, digest in sorted(node.imports.items()):
        parts.append(f"IMPORT:{path}:{digest}")
    for gone in sorted(node.bad_imports):
        parts.append(f"IMPORT-MISSING:{gone}")
    for dep in sorted(node.uses):
        if dep in _stack or dep == rel:
            parts.append(f"{dep}:CYCLE")
        else:
            parts.append(f"{dep}:{tree_sha(g, dep, _stack + (rel,))}")
    for gone in sorted(node.missing):
        parts.append(f"MISSING:{gone}")
    return project_files.sha("\n".join(parts))


def tree_of(project: Path, ref: DesignRef) -> tuple[str, Graph]:
    g = graph(project, ref)
    return tree_sha(g), g


def stale_reasons(project: Path, ref: DesignRef, record: dict | None) -> list[str]:
    """Why a design's recorded build is not what its files say now: its own
    text changed, or a design it placed did (named, so a client knows which
    file to look at). [] when the record is current. A design never built has
    no record and no reasons here."""
    if not record:
        return []
    g = graph(project, ref)
    reasons = []
    if g.nodes[ref.rel].sha != record.get("sha256"):
        reasons.append(f"{ref.rel} itself changed")
    built_uses = record.get("uses") or {}
    for rel, was in sorted(built_uses.items()):
        try:
            other = project_files.resolve(project, rel)
        except DesignError:
            reasons.append(f"{rel} (placed by the last build) is no longer a design")
            continue
        if not other.exists:
            reasons.append(f"{rel} (placed by the last build) is gone")
            continue
        sub = graph(project, other)
        if tree_sha(sub) != was:
            node = sub.nodes[other.rel]
            deeper = (" (itself, a design it places or a file it imports)" if node.imports
                      else " (itself, or a design it places)" if node.uses else "")
            reasons.append(f"{rel} changed{deeper}")
    for rel in g.nodes[ref.rel].uses:
        if rel not in built_uses:
            reasons.append(f"{rel} is placed now but was not by the last build")
    reasons += import_reasons(project, record, g.nodes[ref.rel])
    if g.cycle:
        reasons.append("a cycle: " + cycle_text(g.cycle))
    return reasons


def import_reasons(project: Path, record: dict, node: Node) -> list[str]:
    """Which imported files changed, appeared or went since the build in
    *record* (its `imports`: {rel: sha256})."""
    reasons = []
    built = record.get("imports") or {}
    for rel, was in sorted(built.items()):
        try:
            now = import_files.file_sha(import_files.resolve(project, rel, import_files.ANY).path)
        except import_files.ImportFileError:
            reasons.append(f"{rel} (imported by the last build) is gone")
            continue
        if now != was:
            reasons.append(f"{rel} (an imported file) changed")
    for rel in node.imports:
        if rel not in built:
            reasons.append(f"{rel} is imported now but was not by the last build")
    for bad in node.bad_imports:
        reasons.append(f"it imports a file that cannot be read: {bad}")
    return reasons


# ── the kept BREPs of a design, by content hash ─────────────────────────────

def cache_root(project: Path) -> Path:
    return project_files.build_dir(project) / CACHE


def cache_dir(project: Path, ref: DesignRef, tree: str) -> Path:
    return cache_root(project) / f"{ref.slug}-{tree[:12]}"


def read_manifest(project: Path, ref: DesignRef, tree: str) -> dict | None:
    """The kept build of *ref* at content hash *tree*: `{design, tree_sha,
    bodies: [{name, brep (absolute), stamps}]}`, or None when none is kept, a
    file of it is missing, or it was written in another `FORMAT`."""
    folder = cache_dir(project, ref, tree)
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(data, dict) or data.get("tree_sha") != tree
            or data.get("format") != FORMAT):
        return None
    bodies = []
    for entry in data.get("bodies") or []:
        path = folder / str(entry.get("file") or "")
        if not path.is_file():
            return None
        bodies.append({"name": entry["name"], "brep": str(path),
                       "stamps": entry.get("stamps") or {}})
    if not bodies:
        return None
    try:
        os.utime(folder / MANIFEST)           # a read keeps it from being cleaned
    except OSError:
        pass
    return {**data, "bodies": bodies}


def new_scratch(project: Path, ref: DesignRef) -> Path:
    """An empty folder the kernel can write BREP files into, beside where they
    will be kept (so the move that keeps them is atomic)."""
    root = cache_root(project)
    root.mkdir(parents=True, exist_ok=True)
    scratch = root / f".{ref.slug}.{os.getpid()}.{int(time.time() * 1000)}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    return scratch


def keep(project: Path, ref: DesignRef, tree: str, scratch: Path,
         written: list[dict], mounts: list[dict] | None = None) -> dict:
    """Make what the kernel wrote into *scratch* the kept build of *ref* at
    *tree*. If another process kept the same one first, theirs stands. Returns
    the manifest as `read_manifest` does."""
    entries = []
    for entry in written:
        entries.append({"name": entry["name"], "file": Path(entry["brep"]).name,
                        "stamps": entry.get("stamps") or {}})
    data = {"format": FORMAT, "design": ref.rel, "tree_sha": tree,
            "built_at": project_files.now_text(), "bodies": entries}
    if mounts:
        # what the design says carries what (`mount(servo, on=link, by=[...])`): the
        # assembly that places it makes each bought body a part of its own
        data["mounts"] = [m for m in mounts if isinstance(m, dict)]
    (scratch / MANIFEST).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    final = cache_dir(project, ref, tree)
    if read_manifest(project, ref, tree) is not None:      # someone kept it first
        shutil.rmtree(scratch, ignore_errors=True)
    else:
        shutil.rmtree(final, ignore_errors=True)
        os.replace(scratch, final)
    _tidy(project, ref, final)
    kept = read_manifest(project, ref, tree)
    if kept is None:
        raise AssemblyError(f"could not keep the build of {ref.rel} under "
                            f"{project_files.BUILD}/{CACHE}/")
    return kept


def _tidy(project: Path, ref: DesignRef, current: Path) -> None:
    """Remove this design's older kept builds that nobody has used lately."""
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
