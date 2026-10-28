"""exports.py — the part as a STEP, STL or 3MF file, for both front ends.

The kernel writes the file (`handle_export`, by way of `llm.export_part`).
What is decided here is everything around that call, once, for the reason
`backend.choose` gives: the terminal's `/export` and the Mac app's File >
Export (through `gui_bridge.py`) ask the same function, so they cannot come
to disagree about what a file is called, where it goes or when one is refused.

    <project>/<Design name>.step      in the project folder, when there is one
    ./<Design name>.step              in the working directory, otherwise

Named after the design, beside where its `<Design name>.athena` file will
live (DESIGN_FILES.md, section 5). A second export of the same design
replaces the first: it is the same part, newer.

THE KERNEL HOLDS ONE PART, AND IT MAY NOT BE THIS DESIGN'S. One bridge
serves every design in the app's sidebar, and the kernel holds whatever was
built last. So before anything is written the part in the kernel is compared
with the snapshot the design's session took (`session.compare`): a kernel
holding none of this design's bodies is refused, rather than writing another
design's part under this one's name. Until designs are files that reopen
(DESIGN_FILES.md), the way to export an earlier design is to send it a
message, which rebuilds it.

No model, and the CAD only through `llm`'s bridge functions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import backend
import llm
import projects
import session as design_session

#: The words `/export` and the app take, each with its file's extension.
#: STEP for other CAD, STL and 3MF for printing.
FORMATS = {"step": ".step", "stl": ".stl", "3mf": ".3mf"}

#: What a bare `/export` writes. STEP keeps the solid exact; the other two
#: are triangles. DESIGN_FILES.md makes this a setting later.
DEFAULT = "step"

#: Other spellings a user types for the same format.
ALIASES = {"stp": "step", ".step": "step", ".stp": "step",
           ".stl": "stl", ".3mf": "3mf"}

#: The name a design no run has named yet is saved under (DESIGN_FILES.md).
UNTITLED = "Untitled"
#: Longer names make file names the file system refuses.
MAX_STEM = 100

#: Characters a file name cannot hold on macOS (and the ones Finder shows
#: oddly). Replaced, not dropped, so "M3/M4 bracket" stays readable.
_UNSAFE = re.compile(r'[/\\:*?"<>|\x00-\x1f]')


@dataclass
class Exported:
    """What came of asking for an export. `message` is a sentence either way."""
    ok: bool
    message: str
    path: str | None = None
    format: str | None = None
    bytes: int = 0


def resolve(word: object) -> str | None:
    """The format *word* names, or None. An empty word is the default."""
    text = str(word or "").strip().lower()
    if not text:
        return DEFAULT
    text = ALIASES.get(text, text)
    return text if text in FORMATS else None


def design_name(sess: "design_session.DesignSession | None") -> str:
    """What the design is called, for a front end that does not name it.

    The Mac app sends its own name for a design. The terminal has none, so
    this is the app's rule: the part the spec names, capitalised, else the
    first words of the brief, else Untitled.
    """
    if sess is None:
        return UNTITLED
    spec = sess.requirements if isinstance(sess.requirements, dict) else {}
    part = str(spec.get("part") or "").strip()
    if part:
        return part[0].upper() + part[1:]
    words = projects.slug(sess.brief or "")
    return (words[0].upper() + words[1:]) if words else UNTITLED


def filename(name: str, fmt: str) -> str:
    """`Mug.step` from the design's name and a format word."""
    stem = _UNSAFE.sub("-", str(name or ""))[:MAX_STEM]
    stem = stem.encode()[:200].decode(errors="ignore").strip().strip(".").strip()
    return (stem or UNTITLED) + FORMATS[fmt]


def holds_design(sess: "design_session.DesignSession | None",
                 state: dict | None) -> str | None:
    """Why the kernel's part is not this design's to export, or None if it is.

    A design whose session never saw a part has nothing to compare, and the
    kernel's part is then whatever ran last, so that is refused as well.
    """
    saved = (sess.snapshot if sess is not None else None) or {}
    if not saved.get("bodies"):
        return ("Nothing has been built for this design yet. Describe the "
                "part and let a run build it, then export it.")
    verdict = design_session.compare(saved, state)
    if verdict.kind == design_session.FOREIGN:
        # Empty is the usual case after the app restarts: the kernel starts
        # with nothing in it, and a design does not reopen from a file yet.
        held = ("holds no part right now" if not (state or {}).get("bodies")
                else "is holding another design's part right now, not this one's")
        return (f"Athena's CAD {held}. Send this design a message to rebuild "
                "it, then export it.")
    if verdict.kind == design_session.UNKNOWN:
        return "The part could not be read from Athena's CAD: " + verdict.detail
    return None


def export(fmt: object, *, sess: "design_session.DesignSession | None",
           folder: str | Path | None = None, path: str | Path | None = None,
           name: str | None = None, running: bool = False) -> Exported:
    """Export the design *sess* is about.

    *path* is a file the user chose (the app's save panel); otherwise the
    file is `filename(name)` in *folder* (the project), or in the working
    directory when there is no folder. Refused, with nothing written:

    * on Fusion, where there is no export (`llm.EXPORT_NEEDS_KERNEL`);
    * mid-run, when the part is half built;
    * for a format it does not write;
    * when the kernel holds another design's part (`holds_design`).
    """
    which = resolve(fmt)
    if which is None:
        return Exported(False, f"Athena exports STEP, STL or 3MF, not "
                               f"{str(fmt).strip()!r}.")
    if not backend.is_kernel():
        return Exported(False, llm.EXPORT_NEEDS_KERNEL, format=which)
    if running:
        return Exported(False, "Wait for the run to finish, or stop it, "
                               "before exporting: the part is half built.",
                        format=which)
    if path is not None:
        # The format asked for decides, not whatever the name happens to end
        # in: "Mug v1.2" is a name, and the kernel reads the extension.
        target = Path(path).expanduser()
        allowed = {FORMATS[which]} | ({".stp"} if which == "step" else set())
        if target.suffix.lower() not in allowed:
            target = target.with_name(target.name + FORMATS[which])
    else:
        try:
            base = projects.project_dir(folder) if folder else Path.cwd()
        except projects.ProjectError as exc:
            return Exported(False, str(exc), format=which)
        target = base / filename(name or design_name(sess), which)
    if sess is not None:
        llm.use_design(sess.id)
    try:
        reply = llm.get_fusion_state(timeout=30)
        refusal = holds_design(sess, reply.get("state"))
        if refusal:
            return Exported(False, refusal, format=which)
        written = llm.export_part(target)
    except llm.PipelineError as exc:
        return Exported(False, str(exc), format=which)
    return Exported(True, f"Exported {Path(written['path']).name} to "
                          f"{Path(written['path']).parent}.",
                    path=written["path"], format=which,
                    bytes=int(written.get("bytes") or 0))
