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
import json
import math
import os
import types

import FreeCAD as App
import Part

from . import finish, geom, model, parts, plus, sandbox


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

_PLUS = ("frame", "get_frame", "direction", "make_part", "joint", "link", "bbox", "volume",
         "overlap", "clearance", "diametral", "farthest", "angle_from", "wall", "sweep",
         "strap_passes")


def namespace():
    """The names a program may use (before the fence wraps them)."""
    names = {"App": App, "Part": Part, "V": App.Vector, "math": math, "pi": math.pi,
             "add_body": model.add_body, "set_body": model.set_shape,
             "body": model.shape_of, "remove_body": model.remove_body}
    names.update({k: plus.API[k] for k in _PLUS if k in plus.API})
    names.update(finish.API)
    # The catalog's operations (gears, gear trains, hinges, threads, shells,
    # patterns, text, materials: everything the pipeline's builder had), each
    # acting on bodies by name, as `ops.<id>(...)` (2026-11-29).
    from . import ops
    names["ops"] = ops
    return names


class LibraryPart:
    """A real part from the parts library, built from its sourced numbers.

    `shape` is the solid in the part's own frame; `interfaces` maps each named
    interface (a shaft, a seat, a hole) to `origin` and `axis` in that frame;
    `at(origin, x, z)` is the solid moved so its frame's origin is at `origin`
    and its x and z axes point along `x` and `z`; `point(name, ...)` and
    `axis(name, ...)` give an interface after the same move."""

    def __init__(self, spec, made=None):
        self.id = spec.get("id")
        self.name = spec.get("name")
        self.category = spec.get("category")
        self._made = made if made is not None else {}
        self.shape = parts.build(spec)
        self._spec = spec
        self._made[id(self.shape)] = (self.shape, self.id, self.category, spec)
        self.interfaces = {i["name"]: types.SimpleNamespace(
            origin=App.Vector(*i["origin"]), axis=App.Vector(*i["axis"]),
            kind=i.get("kind"), dia=i.get("dia")) for i in spec.get("interfaces") or []}

    def _placement(self, origin, x, z):
        f = plus.Frame(f"{self.id}", tuple(origin), x, z)
        return f.placement()

    def at(self, origin=(0, 0, 0), x="+X", z="+Z"):
        moved = self.shape.copy()
        moved.Placement = self._placement(origin, x, z)
        self._made[id(moved)] = (moved, self.id, self.category, self._spec)
        return moved

    def point(self, name, origin=(0, 0, 0), x="+X", z="+Z"):
        return self._placement(origin, x, z).multVec(self._iface(name).origin)

    def axis(self, name, origin=(0, 0, 0), x="+X", z="+Z"):
        return self._placement(origin, x, z).Rotation.multVec(self._iface(name).axis)

    def _iface(self, name):
        if name not in self.interfaces:
            raise ProgramError(f"{self.id} has no interface {name!r}; it has "
                               f"{', '.join(self.interfaces) or 'none'}")
        return self.interfaces[name]

    def __repr__(self):
        return f"LibraryPart({self.id!r}, interfaces {sorted(self.interfaces)})"


def _library(specs, made):
    def library_part(part_id, length_mm=None):
        if not isinstance(part_id, str):
            raise ProgramError(f"library_part() takes the part's id as a string, "
                               f"not {part_id!r}")
        if length_mm is not None:
            try:
                length_mm = float(length_mm)
            except (TypeError, ValueError):
                raise ProgramError(f"library_part({part_id!r}, length_mm=) is a number, "
                                   f"not {length_mm!r}") from None
        k = part_id if length_mm is None else f"{part_id}@{length_mm:g}"
        if k not in specs:
            # The harness resolves it and runs the program again
            # (`program_recipe.run`): the kernel holds no library.
            raise ProgramError("library part needed: "
                               + json.dumps([part_id, length_mm]))
        return LibraryPart(specs[k], made)
    return library_part


def _stamping_add(made):
    """`add_body` that remembers a body is a library part when its shape is
    one `LibraryPart.shape` or `.at()` handed out, unchanged: `held` takes a
    library fastener as held by its thread. A shape fused, cut or copied is
    the program's own and is not stamped."""
    def add_body(name, shape):
        obj = model.add_body(name, shape)
        seen = made.get(id(shape))
        if seen is not None and seen[0] is shape:
            parts.stamp_library(obj, seen[3])
        return obj
    return add_body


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


def run(code, parts=None):
    """Replace the design with what *code* builds. Raises (rolling the
    transaction back) on any error, a refusal by the fence, or no body.
    *parts* holds the library parts the program names, resolved by the harness
    (`program_recipe.resolve_parts`): the kernel holds no library."""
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
    made = {}
    names["library_part"] = _library(dict(parts or {}), made)
    names["add_body"] = _stamping_add(made)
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
