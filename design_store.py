"""design_store.py — saving a design to its `.athena` file, and opening one.

`design_file.py` is the file; this is the part that needs the kernel
(DESIGN_FILES.md).

SAVE writes the session's brief, spec, plan and recipe. It needs no kernel
call, because the recipe IS the design: it writes nothing when the file
already holds exactly this design, so a turn that changed nothing leaves the
file (and a synced folder) alone.

OPEN reads the file and replays its recipe into a fresh kernel document for
the design, with the same `_replay_entries` the fast path and amend use. Every
action's guard runs again and the history rewind needs is recorded as it goes.
If an entry fails, the answer names the action and says why, and the file is
not touched: nothing here ever writes to a file it is opening.

Only Athena's own kernel: Fusion is frozen (CAD_BACKEND.md, section 11), and a
design built in Fusion stays in its Fusion document.

No model. The CAD is reached only through `llm`'s bridge functions, like
`exports.py`; `pipeline` is imported where it is used, because it calls this
module at the end of a turn.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import design_file
import exports
import llm
import projects
import session as design_session


@dataclass
class Saved:
    """What came of asking for a save. `message` is a sentence either way."""
    ok: bool
    message: str
    path: str | None = None
    #: False when the file already held this design, and was left alone.
    wrote: bool = False


@dataclass
class Opened:
    ok: bool
    message: str
    path: str | None = None
    session: str | None = None
    name: str = ""
    #: Already open in the kernel, so not replayed.
    reused: bool = False
    #: How long the replay took.
    seconds: float | None = None


def _needs_kernel() -> str | None:
    return None


# ── save ────────────────────────────────────────────────────────────────────

def target_for(sess: "design_session.DesignSession", *,
               folder: str | Path | None, name: str | None) -> Path:
    """Where the design's file lives, or will.

    The file the design already has, while its folder is still there;
    otherwise `<name>.athena` in the project folder; otherwise in
    `~/Documents/Athena/`, made on first use. Raises
    `design_file.DesignFileError` for a project folder that is gone.
    """
    if sess.file and Path(sess.file).expanduser().parent.is_dir():
        return Path(sess.file).expanduser()
    label = name or exports.design_name(sess)
    if folder:
        try:
            base = projects.project_dir(folder)
        except projects.ProjectError as exc:
            raise design_file.DesignFileError(str(exc))
    else:
        base = design_file.default_folder()
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise design_file.DesignFileError(
                f"The folder {base} could not be made: {exc}")
    return design_file.unique_path(base, label)


def save(sess: "design_session.DesignSession", *, folder: str | Path | None = None,
         path: str | Path | None = None, name: str | None = None,
         running: bool = False) -> Saved:
    """Write the design to its `.athena` file. Refused, with nothing written,
    on Fusion; mid-run (the recipe is half written); and for a design with no
    recipe, which could not be rebuilt from its file."""
    if (why := _needs_kernel()):
        return Saved(False, why)
    if running:
        return Saved(False, "Wait for the run to finish, or stop it, before "
                            "saving: the part is half built.")
    if not sess.recipe:
        return Saved(True, "Nothing to save yet: no part has been built for "
                           "this design.")
    try:
        target = (Path(path).expanduser() if path is not None
                  else target_for(sess, folder=folder, name=name))
        data = design_file.contents(sess.to_dict(),
                                    name=name or exports.design_name(sess))
        if target.exists():
            try:
                before = design_file.read(target)
            except design_file.DesignFileError:
                before = None            # unreadable: the new save replaces it
            if design_file.same_design(before, data):
                sess.file = str(target)
                return Saved(True, f"{target.name} is already up to date.",
                             path=str(target))
        design_file.write(target, data)
    except design_file.DesignFileError as exc:
        return Saved(False, str(exc))
    sess.file = str(target)
    return Saved(True, f"Saved {target.name} to {target.parent}.",
                 path=str(target), wrote=True)


# ── a version ───────────────────────────────────────────────────────────────

@dataclass
class Versioned:
    """A design copied into a new one (PROJECTS.md, 2). A sentence either way."""
    ok: bool
    message: str
    session: str | None = None
    path: str | None = None
    name: str = ""


def duplicate(sess: "design_session.DesignSession", *, name: str,
              folder: str | Path | None = None, new_id: str | None = None,
              running: bool = False) -> Versioned:
    """Copy *sess*'s design, as it stands, into a new design called *name*.

    A new `.athena` file with its own id beside the original's (else in the
    project *folder*, else the default folder), carrying the brief, spec, plan,
    material plan and recipe. Nothing is replayed: the copy is built when it is
    opened, as every design whose file exists is, and the original's file and
    kernel document are never touched. Refused, with nothing written, mid-run
    (the recipe is half written) and for a design with no part yet.
    """
    if (why := _needs_kernel()):
        return Versioned(False, why)
    if running:
        return Versioned(False, "Wait for the run to finish, or stop it, before "
                                "making a version: the part is half built.")
    if not sess.recipe:
        return Versioned(False, "There is no part to make a version of yet.")
    name = " ".join(str(name or "").split())[:design_file.MAX_STEM] \
        or exports.design_name(sess)
    sid = new_id or str(uuid.uuid4())
    if sid == sess.id:
        return Versioned(False, "A version needs an id of its own.")
    copy = design_session.DesignSession(
        id=sid, brief=sess.brief, requirements=sess.requirements,
        plan=sess.plan, materials_plan=sess.materials_plan,
        recipe=list(sess.recipe))
    if sess.file and Path(sess.file).expanduser().parent.is_dir():
        base = Path(sess.file).expanduser().parent
        target = design_file.unique_path(base, name)
    else:
        try:
            target = target_for(copy, folder=folder, name=name)
        except design_file.DesignFileError as exc:
            return Versioned(False, str(exc))
    try:
        design_file.write(target, design_file.contents(copy.to_dict(), name=name))
    except design_file.DesignFileError as exc:
        return Versioned(False, str(exc))
    return Versioned(True, f"Kept a version as {name} ({target.name}).",
                     session=sid, path=str(target), name=name)


# ── open ────────────────────────────────────────────────────────────────────

def held(design: str) -> bool:
    """Whether the kernel has *design* open or saved aside."""
    try:
        reply = llm.send_request_to_fusion("designs", timeout=15)
    except llm.PipelineError:
        return False
    return design in (reply.get("open") or []) + (reply.get("saved") or [])


def open_file(path: str | Path, *, reuse: bool = False) -> Opened:
    """Open a `.athena` file: replay its recipe into the kernel.

    *reuse* leaves a design the kernel already holds, and this process already
    has a session for, exactly as it is. The file is only ever read.
    """
    if (why := _needs_kernel()):
        return Opened(False, why)
    import pipeline
    path = Path(path).expanduser()
    try:
        data = design_file.read(path)
    except design_file.DesignFileError as exc:
        return Opened(False, str(exc), path=str(path))
    sid, name = data["id"], str(data.get("name") or design_file.UNTITLED)
    if reuse and sid in pipeline._sessions and held(sid):
        pipeline._sessions[sid].file = str(path)
        return Opened(True, f"{name} is already open.", path=str(path),
                      session=sid, name=name, reused=True)
    sess = design_session.DesignSession(
        id=sid, brief=data.get("brief") or "",
        requirements=data.get("requirements"), plan=data.get("plan"),
        materials_plan=data.get("materials_plan"),
        recipe=list(data["recipe"]), file=str(path))
    started = time.monotonic()
    try:
        error, entries, state = pipeline.replay_recipe(sess, label=name)
    except llm.PipelineError as exc:
        error, entries, state = str(exc), [], {}
    if error:
        return Opened(False, f"{name} could not be rebuilt: {error}. The file "
                             "was not changed.", path=str(path), session=sid,
                      name=name)
    sess.recipe = entries
    sess.snapshot = design_session.snapshot(state)
    sess.sync, sess.sync_detail = design_session.MATCH, ""
    sess.document = llm.state_digest(state)
    pipeline.adopt_session(sess)
    llm.use_design(sid)
    took = round(time.monotonic() - started, 2)
    return Opened(True, f"Opened {name}: {len(entries)} steps replayed.",
                  path=str(path), session=sid, name=name, seconds=took)
