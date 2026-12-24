"""The person's controller file, found in the project for `simulate("motion",
controller=...)` (CONTROLLER_SIM.md section 6).

The kernel never reads the project: this turns `controller.file`
("controllers/arm.py", relative to the project folder, or an absolute path)
into the absolute `controller.path` the engine starts. A file that is not there
is refused in a sentence naming the controllers the project has. Nothing is
written and the file is not read here: the engine's own process imports it.
`controller.programs`, the project's own programs, have their folders and files
found the same way, and both the Python the project keeps (`python_for`).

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


#: Where a project's own Python environment usually is (uv, poetry in the project, `python -m venv`).
ENVIRONMENTS = (".venv", "venv", "env")


def _python_in(path: Path):
    """The interpreter of the environment *path*, or *path* itself when it is one. Links are kept:
    an environment's Python is a link to the one it was made from."""
    if path.is_file():
        return path
    for inside in ("bin/python", "Scripts/python.exe", "python.exe"):
        if (path / inside).is_file():
            return path / inside
    return None


def python_for(ctl, root: Path) -> tuple[str | None, str]:
    """(the Python the project's code runs in, or None for the simulation's own; why, in words)."""
    named = ctl.get("python")
    if named == "engine":
        return None, "the call asked for it"
    if named:
        path = Path(str(named)).expanduser()
        found = _python_in(path if path.is_absolute() else root / path)
        if found is None:
            raise ValueError(f"controller.python {named!r} is neither a Python nor an environment with one "
                             f"({path}); \"engine\" is the simulation's own")
        return str(found.absolute()), "the call's `python`"
    for name in ENVIRONMENTS:
        if (root / name / "pyvenv.cfg").is_file():
            found = _python_in(root / name)
            if found:
                return str(found.absolute()), f"the project's {name}"
    return None, ("the project has no .venv, venv or env folder; it has mujoco and numpy, and `python` in the "
                  "call names another")


def _import_folders(root: Path) -> list[str]:
    """Where the modules of a file with step() are looked for, after its own folder."""
    return [str(root)] + ([str(root / "src")] if (root / "src").is_dir() else [])


def _programs(ctl, root: Path) -> dict:
    """`controller.programs` and `replace` with every folder and file found in the project."""
    out = dict(ctl)
    if isinstance(ctl.get("programs"), dict):
        found = {}
        for name, p in ctl["programs"].items():
            if isinstance(p, (str, list)):
                p = {"run": p}
            if isinstance(p, dict):
                p = dict(p)
                cwd = Path(str(p.get("folder") or ".")).expanduser()
                cwd = (cwd if cwd.is_absolute() else root / cwd).resolve()
                if not cwd.is_dir():
                    raise ValueError(f"controller.programs.{name}.folder {p.get('folder')!r} is not a folder ({cwd})")
                p["cwd"] = str(cwd)
                if p.get("file"):
                    p["path"] = project_file(p["file"], f"controller.programs.{name}.file", root, "robot/drive.py")
            found[name] = p
        out["programs"] = found
    if isinstance(ctl.get("replace"), dict):
        swapped = {}
        for module, raw in ctl["replace"].items():
            path = Path(str(raw)).expanduser()
            path = path if path.is_absolute() else root / path
            if not path.exists():
                raise ValueError(f"controller.replace.{module} {raw!r} is not a file ({path})")
            swapped[module] = str(path.resolve())
        out["replace"] = swapped
    return out


#: Folders of a project that hold no code of its own.
NOT_CODE = {".git", "__pycache__", "node_modules", *ENVIRONMENTS}


def code_signature(ctl, folder=None) -> str:
    """A key that changes when any file of the project a controller could run changes, by every
    file's path, size and time: a program may import, include or read any of them."""
    import hashlib
    import os
    root = folder if folder is not None else project_folder()
    said = hashlib.sha256(repr(ctl).encode())
    for here, folders, files in os.walk(root or "."):
        folders[:] = sorted(f for f in folders if f not in NOT_CODE)
        for name in sorted(files):
            path = os.path.join(here, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            said.update(f"{path}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return said.hexdigest()


def for_call(args, folder=None) -> dict:
    """*args* with everything `controller` names found in the project: its `file` (`path`) or its
    `programs`' folders and files, the Python they run in, and where they import from. Raises
    ValueError for what is not there."""
    args = dict(args or {})
    ctl = args.get("controller")
    if not isinstance(ctl, dict) or not (isinstance(ctl.get("file"), str) or ctl.get("programs")):
        return args                     # the kernel says what the shape is
    folder = folder if folder is not None else project_folder()
    root = Path(folder or Path.cwd()).resolve()
    if ctl.get("programs"):
        ctl = _programs(ctl, root)
        python, why = python_for(ctl, root)
        ctl.update(root=str(root), roots=_import_folders(root), python=python, python_from=why)
        args["controller"] = ctl
        return args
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
    python, why = python_for(ctl, root)
    args["controller"] = dict(ctl, path=str(path.resolve()), root=str(root), roots=_import_folders(root),
                              python=python, python_from=why)
    if notes:
        args["settings_notes"] = list(args.get("settings_notes") or []) + notes
    return args
