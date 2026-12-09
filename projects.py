"""Project folders: where a run's results land when the user is working in one.

A project in the Mac app is a real folder the user picked. The pipeline's own
per-run logs stay in ``self_correction_logs/`` — ``lessons.py`` mines that tree
across every run and ``ledger.py`` groups it into the rows that compare model
configurations, and splitting it per project would silently starve both. What
the user came for is the *result*, so after a run this copies the parts of it
a person wants into a folder of Intuition CAD's own inside theirs:

    <project>/.athena/<run id> <what was asked>/
        request.txt      the brief, in the user's words
        summary.txt      how the run ended, per stage, with what it cost
        context.json     the spec and plan the design was built from
        render.png       the last picture the CAD produced for it

The ``.athena`` folder is hidden on purpose. What a person keeps in a project
folder is THEIR files — it is what the message box offers when they type ``@`` —
and a run's request, summary, spec and render are the app's own working papers,
which they would otherwise have to pick out of their own list among every run
they have ever made. Runs exported before this went straight into the project
folder, named ``<run id> <request>``; ``is_run_folder`` recognises those so the
list can leave them out too.

No model and no Fusion, like ``ledger.py``. Pure functions over files.

Best-effort by construction, and a failure is *reported* rather than raised:
the run has already finished by the time this executes, and a folder that
vanished or went read-only must not read as the design having failed.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

#: The folder Intuition CAD keeps its exports in, inside the project. A leading dot
#: hides it from Finder and from the message box's `@` list.
HIDDEN = ".athena"

#: A folder an earlier version exported straight into the project: the run id
#: (`YYYYMMDD_HHMMSS`) then the request. A person's own folder is not named
#: like that, so these can be recognised and left out of what they are offered.
_RUN_FOLDER = re.compile(r"^\d{8}_\d{6}( .*)?(\(\d+\))?$")


def is_run_folder(name: str) -> bool:
    """Whether *name* is a run folder from before exports moved into ``.athena``."""
    return bool(_RUN_FOLDER.match(name))


#: Copied as-is when present. A run cancelled early has fewer of these, and
#: that is an ordinary outcome rather than an error.
ARTIFACTS = ("request.txt", "summary.txt", "context.json")

#: Longest the request part of the folder name may be, so a pasted paragraph
#: does not become a 200-character path.
MAX_SLUG = 40


class ProjectError(Exception):
    """The project folder cannot be written to. The message names why."""


def slug(text: str) -> str:
    """A short, filesystem-safe phrase from the first line of *text*."""
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    words = re.sub(r"[^\w\s-]", "", first, flags=re.UNICODE).split()
    out = " ".join(words)
    if len(out) > MAX_SLUG:
        out = out[:MAX_SLUG].rsplit(" ", 1)[0] or out[:MAX_SLUG]
    return out


def project_dir(path: str | Path) -> Path:
    """The project folder at *path*, or `ProjectError` saying what is wrong."""
    folder = Path(path).expanduser()
    if not folder.exists():
        raise ProjectError(f"The project folder {folder} no longer exists.")
    if not folder.is_dir():
        raise ProjectError(f"{folder} is not a folder.")
    return folder


def latest_render(run_dir: Path) -> Path | None:
    """The newest ``render.png`` any step of the run saved, if there is one.

    Steps are numbered ``NN_agent``, so the lexicographic last is the latest.
    """
    steps = sorted((d for d in run_dir.iterdir() if d.is_dir()), key=lambda d: d.name)
    for step in reversed(steps):
        render = step / "render.png"
        if render.is_file():
            return render
    return None


def export_run(run_dir: str | Path, project: str | Path) -> Path:
    """Copy the user-facing parts of *run_dir* into *project*; return the folder.

    Raises `ProjectError` when the project folder is missing, not a folder, or
    cannot be written to. Nothing is deleted or overwritten: a name that is
    already taken gets a numeric suffix, like ``llm.create_run_log_dir``.
    """
    run = Path(run_dir)
    folder = project_dir(project)
    if not run.is_dir():
        raise ProjectError(f"The run folder {run} does not exist.")

    request = ""
    request_file = run / "request.txt"
    if request_file.is_file():
        request = request_file.read_text(encoding="utf-8", errors="replace")
    name = f"{run.name} {slug(request)}".strip()

    exports = folder / HIDDEN
    target = exports / name
    suffix = 2
    while target.exists():
        target = exports / f"{name} ({suffix})"
        suffix += 1
    try:
        target.mkdir(parents=True)
        for artifact in ARTIFACTS:
            source = run / artifact
            if source.is_file():
                shutil.copy2(source, target / artifact)
        render = latest_render(run)
        if render is not None:
            shutil.copy2(render, target / "render.png")
    except OSError as exc:
        raise ProjectError(f"Could not save into {folder}: {exc.strerror or exc}") from exc
    return target
