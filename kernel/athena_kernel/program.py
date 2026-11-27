"""A whole design as one FreeCAD `Part` program: the product's `program` tool.

`run(code)` replaces the design: it removes every body, part and joint, runs
the program, and keeps what it filed. It runs inside the kernel's script
transaction (the harness calls it as `program_run(code)`), so a program that
raises (a failed `assert`, a fillet that does not fit, a typo) leaves the
previous design exactly as it was.

The program sees FreeCAD's own API (`App`, `Part`, `V`, `math`), the calls
that put a shape in the design (`add_body`, `set_body`, `body`,
`remove_body`), named frames, parts and joints from `plus.py` (`frame`,
`direction`, `make_part`, `joint(name, moving=, fixed=, ...)`), its read-only
measurements (`bbox`, `volume`, `overlap`, `clearance`, `diametral`,
`farthest`, `angle_from`, `wall`, `sweep`), and the details of `finish.py`.
It is fenced exactly like an agent's script (`sandbox.py`).

The numbers a person might change are stated in a top-level `P = {...}`; each
is recorded as a design parameter, so the state lists it and the parametric
fast path can change it (`program_recipe.py` rewrites `P`, the program runs
again). Research behind it: `research/REPORT.md`, 2026-11-26.
"""
from __future__ import annotations

import ast
import math
import os

import FreeCAD as App
import Part

from . import finish, geom, model, plus, sandbox


class ProgramError(model.KernelError):
    pass


#: Kernel calls that make a feature the design checks read by name (a fillet
#: has to read as a fillet whoever made it), as `server._CALL_KINDS` reads a
#: script's.
_KINDS = (("makeFillet", "FilletFeature"), ("round_edges", "FilletFeature"),
          ("makeChamfer", "ChamferFeature"), ("chamfer_edges", "ChamferFeature"),
          ("makeThickness", "ShellFeature"), ("revolve", "RevolveFeature"),
          ("extrude", "ExtrudeFeature"), ("makeLoft", "LoftFeature"),
          (".fuse", "JoinFeature"), (".cut", "CutFeature"), ("hole(", "CutFeature"),
          ("counterbore(", "CutFeature"))

_PLUS = ("frame", "get_frame", "direction", "make_part", "joint", "bbox", "volume",
         "overlap", "clearance", "diametral", "farthest", "angle_from", "wall", "sweep",
         "strap_passes")


def namespace():
    """The names a program may use (before the fence wraps them)."""
    names = {"App": App, "Part": Part, "V": App.Vector, "math": math, "pi": math.pi,
             "add_body": model.add_body, "set_body": model.set_shape,
             "body": model.shape_of, "remove_body": model.remove_body}
    names.update({k: plus.API[k] for k in _PLUS if k in plus.API})
    names.update(finish.API)
    return names


def _params(code):
    """`P`'s literal numbers, as the harness reads them (program_recipe.params)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "P"
                and isinstance(node.value, ast.Dict)):
            out = {}
            for k, v in zip(node.value.keys, node.value.values):
                try:
                    value = ast.literal_eval(v)
                except Exception:
                    continue
                if (isinstance(k, ast.Constant) and isinstance(k.value, str)
                        and isinstance(value, (int, float)) and not isinstance(value, bool)):
                    out[k.value] = float(value)
            return out
    return {}


def run(code):
    """Replace the design with what *code* builds. Raises (rolling the
    transaction back) on any error, a refusal by the fence, or no body."""
    code = str(code or "")
    if not code.strip():
        raise ProgramError("the program is empty")
    fenced = os.environ.get("AI_CAD_KERNEL_UNFENCED") != "1"
    if fenced:
        problems = sandbox.check(code)
        if problems:
            raise sandbox.SandboxError(sandbox.refusal(problems))
    geom._clear()
    m = plus._meta()
    m[plus._KEY]["frames"] = {}
    m["params"] = {}
    model.set_meta(m)
    names = namespace()
    if fenced:
        names = sandbox.sandboxed(names)
    else:
        names["__builtins__"] = geom.safe_builtins()
    exec(compile(code, "<design program>", "exec"), names)
    if fenced and sandbox.REFUSED:
        raise sandbox.SandboxError(sandbox.REFUSED[0] + " " + sandbox.ALLOWED_SAY)
    if not model.bodies():
        raise ProgramError("the program put no body in the design: call "
                           "add_body(name, shape) for each body")
    stated = _params(code)
    if stated:
        m = model.meta()
        for name, value in stated.items():
            m["params"][name] = {"value_mm": value, "expression": f"{value:g} mm",
                                 "unit": "mm", "comment": "stated in the program's P"}
        model.set_meta(m)
    kinds = []
    for needle, kind in _KINDS:
        if needle in code and kind not in kinds:
            kinds.append(kind)
            model.log(kind, base=kind.replace("Feature", ""), by="program")
    parts = [p.Label for p in model.parts()]
    model.log("ProgramFeature", base="Program", bodies=model.body_names(), parts=parts)
    print(f"program built {len(model.bodies())} bod{'y' if len(model.bodies()) == 1 else 'ies'}, "
          f"{len(parts)} part(s), {len(model.meta().get('joints') or [])} joint(s)"
          + (f"; P: {', '.join(f'{k}={v:g}' for k, v in stated.items())}" if stated else ""))
