"""Run one agent-written build123d program in its OWN Python process.

    <venv>/bin/python benchmark/research/b123d_runner.py program.py OUT_DIR

The research arm `b123d-python` (CAD_RESEARCH.md). build123d's OpenCascade
binding (OCP) cannot share a process with FreeCAD's, so the program runs here,
in a separate virtual environment, and leaves each body as a BREP file plus
`manifest.json` (bodies, parts, joints) in OUT_DIR. The harness files them into
the kernel with `geom.file_breps`, so state, measurement, `done` and the scorer
see exactly what they see for every other arm.

The program gets the same `body`, `part`, `joint`, `overlap` and `distance` as
the `geom` arm, with the same signatures, so the arms differ only in the
geometry vocabulary. It runs with restricted builtins: no `open`, no `eval`,
imports limited to `build123d` and `math`. On failure OUT_DIR gets
`error.json` with the traceback cut to the program's own lines.
"""
import builtins
import json
import math
import sys
import traceback
from pathlib import Path

from build123d import export_brep  # noqa: E402

ALLOWED = {"build123d", "math"}
BLOCKED = ("open", "exec", "eval", "compile", "input", "breakpoint", "globals",
           "locals", "vars", "help", "exit", "quit", "memoryview")
NAME = "<design program>"


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.split(".")[0] not in ALLOWED:
        raise ImportError(f"import {name!r} is not allowed in a design program "
                          f"(only {sorted(ALLOWED)})")
    return __import__(name, globals, locals, fromlist, level)


class Refused(Exception):
    pass


def main(code_path, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bodies, parts, joints = {}, {}, []

    def body(name, shape):
        if not isinstance(name, str) or not name.strip():
            raise Refused("a body needs a name")
        if name in bodies:
            raise Refused(f"there is already a body called {name!r}")
        solids = shape.solids() if hasattr(shape, "solids") else []
        if len(solids) != 1:
            raise Refused(f"body {name!r} is {len(solids)} solids; a body is one solid "
                          "(make each piece its own body)")
        bodies[name] = solids[0]
        return shape

    def part(name, body_names, grounded=False):
        names = [body_names] if isinstance(body_names, str) else list(body_names)
        if name in parts:
            raise Refused(f"there is already a part called {name!r}")
        parts[name] = {"bodies": names, "grounded": bool(grounded)}
        return name

    def joint(name, moving, fixed, kind="revolute", origin=(0, 0, 0), axis="z", range=None):
        if str(axis).lower().lstrip("+") not in ("x", "y", "z"):
            raise Refused("axis must be 'x', 'y' or 'z'")
        joints.append({"name": name, "moving": moving, "fixed": fixed, "kind": kind,
                       "origin": [float(c) for c in origin],
                       "axis": str(axis).lower().lstrip("+"),
                       "range": list(range) if range is not None else None})
        return name

    def overlap(a, b):
        common = a & b
        try:
            return float(common.volume)
        except Exception:
            return 0.0

    def distance(a, b):
        return float(a.distance_to(b))

    safe = {k: v for k, v in vars(builtins).items() if k not in BLOCKED}
    safe["__import__"] = _import
    namespace = {"__builtins__": safe, "body": body, "part": part, "joint": joint,
                 "overlap": overlap, "distance": distance, "math": math}
    code = Path(code_path).read_text(encoding="utf-8")
    try:
        exec(compile(code, NAME, "exec"), namespace)
        if not bodies:
            raise Refused("the program registered no body: call body(name, shape)")
    except BaseException as exc:   # noqa: BLE001 — every failure is the program's result
        tb = traceback.extract_tb(exc.__traceback__)
        lines = [f"  line {f.lineno}: {f.line}" for f in tb if f.filename == NAME]
        msg = f"{type(exc).__name__}: {exc}"
        (out / "error.json").write_text(json.dumps(
            {"error": "\n".join(lines[-4:] + [msg])}), encoding="utf-8")
        return 1
    files = {}
    for name, solid in bodies.items():
        path = out / f"body-{len(files):03d}.brep"
        export_brep(solid, str(path))
        files[name] = str(path)
    (out / "manifest.json").write_text(json.dumps(
        {"bodies": files, "parts": parts, "joints": joints}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
