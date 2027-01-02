"""A world file of the project, found and read for `motion` (`world: "worlds/bench.py"` or `{file,
args, inputs, seed, limits}`, docs/sim/world.md). The kernel never reads the project.

Three names at the top of the file are read from its text. One that is not plain values (it has names, sums
or a comprehension in it) is found by importing the file in a process of its own (`stated`), when a run of it
was asked for and never to list it:

    DESIGN = "parts/arm.py"      the design it is for, or a list of them: the page offers it to drive
                                 there (with none stated, at every design)
    MOTION = {...}               `motion`'s own arguments for it: the controller, its actuators,
                                 dt_s, duration_s, `world` {args, inputs, seed, limits}, ... What the
                                 call states wins
    COUPLED = {...}              `coupled`'s arguments beside it (step_s, heat, states, runs, limits, ...):
                                 the other simulations it runs with, in `simulate("coupled")`

so a test can be one file, and the call that runs it `{"world": "worlds/bench.py"}`. It need not be: a
world may be a folder (`worlds/yard/world.py`, with whatever it imports), a scene some program made
(`.xml`, `.urdf`), a program in any language (`command`), or no more than other designs.

OTHER DESIGNS of the project (`designs: {name: "parts/dock.py" | {design, at_mm, yaw_deg, turn, motion}}`)
are each built in a kernel of their own and made ready there as `motion` would run them, with the
arguments in `motion`. Only the server that knows the project can do that, so it installs how for the
length of a call (`preparing`)."""
from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import controller_settings

FOLDER = "worlds"
FIELDS = ("file", "path", "args", "inputs", "seed", "limits", "prepare", "designs", "values", "command",
          "python", "live")
#: What a file's MOTION may state for its own world.
OWN = ("args", "inputs", "seed", "limits", "designs", "values", "python")
HOOKS = ("build", "start", "step", "finish")


_HOW = threading.local()


@contextlib.contextmanager
def preparing(fn):
    """Inside the block, *fn*(design's path, its `motion` arguments) builds another design of the project
    and gives (what `motion` made ready, the files it was made from)."""
    before, _HOW.fn = getattr(_HOW, "fn", None), fn
    try:
        yield
    finally:
        _HOW.fn = before


STATED = ("DESIGN", "MOTION", "COUPLED")
#: The longest the import that `stated` makes may take, s.
IMPORT_S = 120


def stated(path, python=None) -> dict:
    """What a world file that is about to be run states, whatever Python it is written in."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    try:
        return literals(text)
    except NotPlain:
        pass
    say = ("import importlib.util as u, json, sys\n"
           "out, sys.stdout = sys.stdout, sys.stderr\n"
           "sys.path.append(sys.argv[2])\n"
           "s = u.spec_from_file_location('world_file', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)\n"
           f"got = {{n: getattr(m, n) for n in {STATED!r} if hasattr(m, n)}}\n"
           "print('\\n' + json.dumps(got, default=lambda v: v.tolist() if hasattr(v, 'tolist') else list(v)), file=out)")
    here = os.path.dirname(os.path.abspath(path))
    try:
        got = subprocess.run([python or sys.executable, "-I", "-c", say, str(path), here], cwd=here, timeout=IMPORT_S,
                             capture_output=True, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"the world's file could not be imported to read its {', '.join(STATED)}: {exc}") from None
    if got.returncode:
        raise ValueError("the world's file could not be imported to read what it states, which is not plain values: "
                         + got.stderr.strip()[-1500:])
    return _shaped(json.loads(got.stdout.strip().splitlines()[-1]))


class NotPlain(ValueError):
    """It is not written out as plain values, so the text alone does not say it."""


def literals(text: str, names=STATED) -> dict:
    """The DESIGN, MOTION and COUPLED a world file states. Raises NotPlain for one that is not a literal;
    a file that does not parse states none (running it says where)."""
    out = {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and {n.asname or n.name for n in node.names} & {"*", *names}:
            raise NotPlain(f"line {node.lineno} brings what it states from another file")
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        name = getattr(node.targets[0], "id", None)
        if name in names:
            try:
                out[name] = ast.literal_eval(node.value)
            except ValueError:
                raise NotPlain(f"`{name}` in the world's file (line {node.lineno}) is not plain values") from None
    return _shaped(out)


def _shaped(out):
    for name in ("MOTION", "COUPLED"):
        if not isinstance(out.get(name, {}), dict):
            raise ValueError(f"`{name}` in the world's file is {{argument of {name.lower()}: value}}")
    return out


def available(folder, design=None) -> list[str]:
    """The project's world files, `worlds/<name>.py` and `worlds/<name>/world.py`; with *design*, those for it: that name it, or
    name none and are a world (a file of shared code defines none of the functions)."""
    root = Path(folder or ".") / FOLDER
    out = []
    for p in sorted([*root.glob("*.py"), *root.glob("*/world.py")]) if root.is_dir() else []:
        if design is not None:
            try:
                text = p.read_text(encoding="utf-8")
                made = literals(text, ("DESIGN",)).get("DESIGN")
                if design not in (made if isinstance(made, (list, tuple)) else [made]) if made else not _hooks(text):
                    continue
            except (ValueError, OSError, UnicodeDecodeError):
                continue
        out.append(f"{FOLDER}/{p.relative_to(root).as_posix()}")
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
        raise ValueError('`world` is a file of the project, "worlds/bench.py", or {file, args, inputs, seed, limits, '
                         "designs, values, python}")
    world = dict(world)
    stray = sorted(set(world) - set(FIELDS))
    if stray:
        raise ValueError(f"`world` has no field {stray[0]!r}; it takes file or command, args, inputs, seed, "
                         f"limits, designs, values, python (what the file itself reads goes in `args`)")
    folder = folder if folder is not None else controller_settings.project_folder()
    said, read = {}, []
    if world.get("command") is not None:
        command = world["command"]
        if world.get("file") or not isinstance(command, list) or not command \
                or not all(isinstance(c, str) for c in command):
            raise ValueError('`world.command` is a program and its arguments, in place of `file`, e.g. '
                             '["node", "worlds/yard.js"]')
        world["command"], read = controller_settings.program(command, folder)
    elif world.get("file") or not world.get("designs"):
        path, said = _file(world, folder)
        world["path"] = path
    both = said.get("controller"), args.get("controller")
    if all(isinstance(c, dict) for c in both):
        args["controller"] = {**both[0], **both[1]}      # (another file, the same wiring)
    world["project"] = str(Path(folder or ".").resolve())
    if isinstance(world.get("inputs"), str):
        world["inputs"], world["inputs_from"] = _recorded(world["inputs"], folder)
    if world.get("python"):
        world["python"] = controller_settings.interpreter(world["python"], folder)
    if world.get("designs"):
        world["designs"], made = _others(world["designs"])
        read += made
    if read:
        world["read"] = sorted(set(read))
    return {**said, **args, "world": world}


def _file(world, folder):
    """(the path of the world's file, its MOTION) with what the file says of its world put under *world*."""
    try:
        path = controller_settings.project_file(world.get("file"), "world.file", folder, "worlds/bench.py")
    except ValueError as exc:
        have = available(folder)
        raise ValueError(f"{exc}" + (f"; the project's worlds are {', '.join(have)}" if have else "")) from None
    data = Path(path).read_bytes()
    world["sha256"] = hashlib.sha256(data).hexdigest()
    if not path.endswith(".py"):
        if not path.lower().endswith((".xml", ".mjcf", ".urdf")):
            raise ValueError(f"a world's file is Python, or a scene in MuJoCo's XML or URDF, not {world['file']!r}; a "
                             f"program in another language is `world: {{command: [...]}}`")
        return path, {}
    said = dict(stated(path, _own_python(world, folder)).get("MOTION") or {})
    own = said.pop("world", None) or {}
    if not isinstance(own, dict) or set(own) - set(OWN):
        raise ValueError(f"`world` in the file's MOTION is {{{', '.join(OWN)}}}")
    for name, value in own.items():
        if name in ("args", "limits", "designs", "values") and isinstance(value, dict) \
                and isinstance(world.get(name) or {}, dict):
            world[name] = {**value, **(world.get(name) or {})}
        else:
            world.setdefault(name, value)
    return path, said


def _own_python(world, folder):
    return controller_settings.interpreter(world["python"], folder) if world.get("python") else None


def _others(designs):
    """{name: the other design, made ready}, and the files it was made from."""
    if not isinstance(designs, dict):
        raise ValueError('`world.designs` is {name: "parts/dock.py" | {design, at_mm, yaw_deg, turn, motion}}')
    made, read = {}, []
    for name, one in designs.items():
        if isinstance(one, dict) and "request" in one:          # (made ready already)
            made[name] = one
            continue
        one = {"design": one} if isinstance(one, str) else one
        stray = sorted(set(one) - {"design", "at_mm", "yaw_deg", "turn", "motion"}) if isinstance(one, dict) else ["it"]
        if stray or not isinstance(one.get("design"), str) or not isinstance(one.get("motion") or {}, dict):
            raise ValueError(f"`world.designs.{name}` is a design of the project, \"parts/dock.py\", or {{design, at_mm, "
                             f"yaw_deg, turn, motion}}" + (f"; {stray[0]!r} is none of them" if stray else ""))
        if not name or "/" in name:
            raise ValueError(f"`world.designs`: {name!r} is not a name one can have (its parts are `name/part`)")
        how = getattr(_HOW, "fn", None)
        if how is None:
            raise ValueError("`world.designs` needs a server started in the project's folder, which builds them")
        ready, files = how(one["design"], dict(one.get("motion") or {}))
        if not ready.get("request"):
            raise ValueError(f"world.designs.{name}: {ready.get('summary') or 'it could not be made ready'}")
        made[name] = {**{k: one[k] for k in ("at_mm", "yaw_deg", "turn") if one.get(k) is not None}, "design": one["design"],
                      "request": {**ready["request"], "guessed": ready.get("guessed") or []}}
        read += files
    return made, read


def for_coupled(args, folder=None) -> dict:
    """*args* of `coupled` whose world's file says what runs beside it (COUPLED), under the call's own."""
    args = dict(args or {})
    motion = dict(args.get("motion") or {}) if isinstance(args.get("motion") or {}, dict) else None
    world = args.pop("world", None)
    if motion is None or world is None and motion.get("world") is None:
        return args if world is None else {**args, "world": world}
    if world is not None:
        motion["world"] = world
    args["motion"], world = motion, motion["world"]
    name = world if isinstance(world, str) else world.get("file") if isinstance(world, dict) else None
    if isinstance(name, str) and name.endswith(".py"):
        folder = folder if folder is not None else controller_settings.project_folder()
        try:
            path = controller_settings.project_file(name, "world.file", folder, "worlds/bench.py")
        except ValueError:
            return args                         # `for_call` says it, with those there are
        said = stated(path, _own_python(world if isinstance(world, dict) else {}, folder))
        beside = dict(said.get("COUPLED") or {})
        if isinstance(beside.get("motion"), dict):
            args["motion"] = {**beside.pop("motion"), **motion}
        for key, value in beside.items():
            args.setdefault(key, value)
        if args.get("duration_s") is None and (said.get("MOTION") or {}).get("duration_s") is not None:
            args["duration_s"] = said["MOTION"]["duration_s"]
    return args
