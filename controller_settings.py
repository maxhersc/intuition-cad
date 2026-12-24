"""The person's controller file, found in the project for `simulate("motion",
controller=...)` (CONTROLLER_SIM.md section 6).

The kernel never reads the project: this turns `controller.file`
("controllers/arm.py", relative to the project folder, or an absolute path)
into the absolute `controller.path` the engine starts. A file that is not there
is refused in a sentence naming the controllers the project has. Nothing is
written and the file is not read here: the engine's own process imports it.

`controllers/` is where a project keeps them (beside `parts/` and
`assemblies/`); `init` does not make the folder.
"""
from __future__ import annotations

from pathlib import Path

FOLDER = "controllers"


def project_folder():
    """The project the current call belongs to (`runtime.use_project`)."""
    import runtime      # at call time: runtime imports llm, which asks this
    return getattr(runtime, "_project_folder", None)


def available(folder) -> list[str]:
    """The project's controllers, as `controllers/<name>.py`."""
    if not folder:
        return []
    root = Path(folder) / FOLDER
    if not root.is_dir():
        return []
    return sorted(f"{FOLDER}/{p.name}" for p in root.glob("*.py") if p.is_file())


#: More text than this is no file of a section's points.
SECTION_CHARS = 2_000_000


def for_sections(value, folder=None):
    """*value* with each {"file": path} in it, a wing's or a blade's section, as {"dat": the file's
    text, "name": its name}: the kernel reads no project file. Raises ValueError."""
    if isinstance(value, list):
        return [for_sections(v, folder) for v in value]
    if not isinstance(value, dict):
        return value
    if isinstance(value.get("file"), str):
        path = Path(project_file(value["file"], "a section's file", folder, "sections/x.dat"))
        if path.stat().st_size > SECTION_CHARS:
            raise ValueError(f"a section's file {value['file']!r} is too large to be a list of points")
        rest = {k: v for k, v in value.items() if k != "file"}
        return {"name": path.stem, **rest, "dat": path.read_text(encoding="utf-8", errors="replace")}
    return {k: for_sections(v, folder) for k, v in value.items()}


def project_file(raw, label: str, folder=None, like="links/delay.py") -> str:
    """The absolute path of the project's own file *raw* (relative to the project
    folder, or absolute). Raises ValueError naming what is wrong."""
    folder = folder if folder is not None else project_folder()
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label} is a {Path(like).suffix} file of the project, e.g. \"{like}\"")
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        path = Path(folder or Path.cwd()) / path
    if not path.is_file():
        raise ValueError(f"{label} {raw!r} is not a file ({path})"
                         + ("" if folder else "; there is no project folder"))
    return str(path.resolve())


def for_code(code, folder=None):
    """`coupled`'s `code` with each link's `path` set from its `file`."""
    if not isinstance(code, dict):
        return code                     # the kernel says what the shape is
    return {name: {**link, "path": project_file(link.get("file"), f"code.{name}.file", folder)}
            if isinstance(link, dict) else link for name, link in code.items()}


def for_call(args, folder=None) -> dict:
    """*args* with `controller.path` set. Raises ValueError for a file that is
    not there."""
    args = dict(args or {})
    ctl = args.get("controller")
    if not isinstance(ctl, dict) or not isinstance(ctl.get("file"), str):
        return args                     # the kernel says what the shape is
    folder = folder if folder is not None else project_folder()
    raw = ctl["file"].strip()
    path = Path(raw).expanduser()
    notes = []
    if not path.is_absolute():
        base = Path(folder) if folder else Path.cwd()
        if not folder:
            notes.append(f"there is no project folder, so controller.file {raw!r} was "
                         f"found from the working directory {base}")
        path = base / path
    if not path.is_file():
        have = available(folder)
        where = (f"the project's controllers are {', '.join(have)}" if have else
                 f"the project has no {FOLDER}/ folder with a .py file" if folder else
                 "there is no project folder")
        raise ValueError(f"controller.file {raw!r} is not a file ({path}); {where}")
    ctl = dict(ctl)
    ctl["path"] = str(path.resolve())
    args["controller"] = ctl
    if notes:
        args["settings_notes"] = list(args.get("settings_notes") or []) + notes
    return args
