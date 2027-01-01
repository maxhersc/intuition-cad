"""A world file of the project, found and read for `motion` (`world: "worlds/bench.py"` or `{file,
args, inputs, seed, limits}`, docs/sim/world.md). The kernel never reads the project.

Two literals at the top of the file are read from its text, which is not run here:

    DESIGN = "parts/arm.py"      the design it is for, or a list of them: the page offers it to drive
                                 there (with none stated, at every design)
    MOTION = {...}               `motion`'s own arguments for it: the controller, its actuators,
                                 dt_s, duration_s, `world` {args, inputs, seed, limits}, ... What the
                                 call states wins

so a test is one file, and the call that runs it is `{"world": "worlds/bench.py"}`."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import controller_settings

FOLDER = "worlds"
FIELDS = ("file", "path", "args", "inputs", "seed", "limits", "prepare")
HOOKS = ("build", "start", "step", "finish")


def literals(text: str) -> dict:
    """The DESIGN and MOTION a world file states. Raises ValueError for one that is not a literal;
    a file that does not parse states none (running it says where)."""
    out = {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        name = getattr(node.targets[0], "id", None)
        if name in ("DESIGN", "MOTION"):
            try:
                out[name] = ast.literal_eval(node.value)
            except ValueError:
                raise ValueError(f"`{name}` in the world's file (line {node.lineno}) is read without "
                                 f"running the file, so it is written out as plain values, with no "
                                 f"names or sums in it") from None
    if not isinstance(out.get("MOTION", {}), dict):
        raise ValueError("`MOTION` in the world's file is {argument of motion: value}")
    return out


def available(folder, design=None) -> list[str]:
    """The project's world files, as `worlds/<name>.py`; with *design*, those for it: that name it, or
    name none and are a world (a file of shared code defines none of the functions)."""
    root = Path(folder or ".") / FOLDER
    out = []
    for p in sorted(root.glob("*.py")) if root.is_dir() else []:
        if design is not None:
            try:
                text = p.read_text(encoding="utf-8")
                made = literals(text).get("DESIGN")
                if design not in (made if isinstance(made, (list, tuple)) else [made]) if made else not _hooks(text):
                    continue
            except (ValueError, OSError, UnicodeDecodeError):
                continue
        out.append(f"{FOLDER}/{p.name}")
    return out


def _hooks(text: str) -> bool:
    """Whether a file has any of a world's functions, its own or brought in by name."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    return any(isinstance(n, ast.FunctionDef) and n.name in HOOKS
               or isinstance(n, ast.ImportFrom) and any((a.asname or a.name) in HOOKS for a in n.names)
               for n in tree.body)


def _recorded(raw, folder) -> tuple[dict, str]:
    """The inputs in a file the design page kept of a person's drive."""
    path = controller_settings.project_file(raw, "world.inputs", folder, "build/page/arm.drive.json")
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8"))
        return dict(got["inputs"]), f"the drive kept in {raw}"
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"world.inputs {raw!r} holds no `inputs`: it is a file the design page writes "
                         f"when a person has driven") from None


def for_call(args, folder=None) -> dict:
    """*args* of `motion` with its world found and the file's own MOTION under them."""
    args = dict(args or {})
    world = args.get("world")
    if world is None or world == {"prepare": True}:
        return args
    if isinstance(world, str):
        world = {"file": world}
    if not isinstance(world, dict):
        raise ValueError('`world` is a file of the project, "worlds/bench.py", or {file, args, inputs, seed, limits}')
    stray = sorted(set(world) - set(FIELDS))
    if stray:
        raise ValueError(f"`world` has no field {stray[0]!r}; it takes file, args, inputs, seed, "
                         f"limits (what the file itself reads goes in `args`)")
    folder = folder if folder is not None else controller_settings.project_folder()
    try:
        path = controller_settings.project_file(world.get("file"), "world.file", folder, "worlds/bench.py")
    except ValueError as exc:
        have = available(folder)
        raise ValueError(f"{exc}" + (f"; the project's worlds are {', '.join(have)}" if have else "")) from None
    data = Path(path).read_bytes()
    stated = dict(literals(data.decode("utf-8", errors="replace")).get("MOTION") or {})
    own = stated.pop("world", None) or {}
    if not isinstance(own, dict) or set(own) - {"args", "inputs", "seed", "limits"}:
        raise ValueError("`world` in the file's MOTION is {args, inputs, seed, limits}")
    for name in ("args", "limits"):
        if isinstance(own.get(name), dict) and isinstance(world.get(name) or {}, dict):
            own[name] = {**own[name], **(world.get(name) or {})}
            world.pop(name, None)
    world = dict(own, **world, path=path, project=str(Path(folder or ".").resolve()),
                 sha256=hashlib.sha256(data).hexdigest())
    if isinstance(world.get("inputs"), str):
        world["inputs"], world["inputs_from"] = _recorded(world["inputs"], folder)
    both = stated.get("controller"), args.get("controller")
    if all(isinstance(c, dict) for c in both):
        args["controller"] = {**both[0], **both[1]}      # (another file, the same wiring)
    return {**stated, **args, "world": world}
