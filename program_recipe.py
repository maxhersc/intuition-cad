"""A design program as a recipe entry, and the numbers it states (`P`).

The one agent builds a design as ONE FreeCAD `Part` program (`program` tool,
`kernel/athena_kernel/program.py`): every call rebuilds the whole design from
the program, so the program IS the design and the recipe entry is its code.
The research behind it (`research/REPORT.md`, 2026-11-26): an agent writing one
whole-design program did as well as the typed actions at about half the cost.

A program states the numbers a person might change in one top-level dict,

    P = {"wall": 2.0, "length": 80, "pin_d": 3.0}

and this module reads and rewrites them WITHOUT a model and without running
anything: the parametric fast path, a hand edit and a rewind `number` change
set a value here and the program runs again. A number the program does not
put in `P` is the agent's to change.

Pure functions over source text (the `ast` module only): no kernel, no model.
"""
from __future__ import annotations

import ast

#: The recipe entry's `action`.
ACTION = "program"

#: The name of the numbers dict.
PARAMS = "P"


class ProgramError(ValueError):
    """A program whose `P` cannot be read or changed, in words."""


def _p_node(code: str) -> ast.Dict | None:
    """The dict literal assigned to `P` at the top level, or None."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ProgramError(f"the program does not parse: {exc.msg} (line {exc.lineno})")
    found = None
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == PARAMS):
            if found is not None:
                raise ProgramError(f"`{PARAMS}` is assigned twice at the top level; "
                                   f"state the numbers once")
            if not isinstance(node.value, ast.Dict):
                raise ProgramError(f"`{PARAMS}` must be a dict literal of numbers, "
                                   f"e.g. {PARAMS} = {{\"wall\": 2.0}}")
            found = node.value
    return found


def _number(node) -> float | None:
    """A literal number (with an optional sign), else None."""
    try:
        value = ast.literal_eval(node)
    except Exception:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def params(code: str) -> dict[str, float]:
    """The program's stated numbers, `{name: value}`, in their order.

    Only literal numbers count: an entry computed from others (`"r": P["d"] / 2`
    cannot be written that way, but `"r": 1.5 * 2` could) is left out, because
    setting it would not be the number the program uses.
    """
    node = _p_node(code)
    if node is None:
        return {}
    out: dict[str, float] = {}
    for key, value in zip(node.keys, node.values):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            continue
        number = _number(value)
        if number is not None:
            out[key.value] = number
    return out


def _text(value: float) -> str:
    return repr(int(value)) if float(value).is_integer() else repr(float(value))


def with_params(code: str, values: dict[str, float]) -> str:
    """*code* with each named number in `P` set, the rest of the text as it was.

    Raises ProgramError for a name `P` does not state or a value that is not a
    number. Names not in *values* keep their text exactly (comments, spacing).
    """
    node = _p_node(code)
    if node is None:
        raise ProgramError(f"the program states no `{PARAMS}` dict, so it has no "
                           f"number to set without a model")
    where: dict[str, ast.AST] = {}
    for key, value in zip(node.keys, node.values):
        if isinstance(key, ast.Constant) and isinstance(key.value, str) \
                and _number(value) is not None:
            where[key.value] = value
    for name, value in values.items():
        if name not in where:
            raise ProgramError(f"`{PARAMS}` has no number {name!r}; it has "
                               f"{', '.join(where) or 'none'}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ProgramError(f"{name} must be set to a number, got {value!r}")
    lines = code.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    edits = []
    for name, value in values.items():
        n = where[name]
        a = starts[n.lineno - 1] + _col(lines[n.lineno - 1], n.col_offset)
        b = starts[n.end_lineno - 1] + _col(lines[n.end_lineno - 1], n.end_col_offset)
        edits.append((a, b, _text(value)))
    out = code
    for a, b, text in sorted(edits, reverse=True):
        out = out[:a] + text + out[b:]
    return out


def _col(line: str, byte_offset: int) -> int:
    """`ast` columns count UTF-8 bytes; strings count characters."""
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8", "ignore"))


def is_program(entry: dict) -> bool:
    return isinstance(entry, dict) and entry.get("action") == ACTION


def states(entry: dict, name: str) -> bool:
    """Does this recipe entry's program state number *name* in `P`?"""
    if not is_program(entry):
        return False
    try:
        return name in params(str((entry.get("args") or {}).get("code") or ""))
    except ProgramError:
        return False


def script(code: str) -> str:
    """The kernel script that runs *code* as the whole design."""
    return f"program_run({code!r})"
