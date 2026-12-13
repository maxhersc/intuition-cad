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
import contextlib
import json
import re
import threading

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


#: The program call that brings a real part from the parts library.
LIBRARY_CALL = "library_part"


def library_calls(code: str) -> list[tuple[str, float | None]]:
    """Every `library_part("id", length_mm=...)` the program makes with
    LITERAL arguments, as (id, length): the harness resolves each into
    numbers before the program runs (the kernel holds no library). A call
    whose id or length the program computes (`length_mm=P["screw"]`) is
    left to `run`, which resolves what the kernel says it reached."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ProgramError(f"the program does not parse: {exc.msg} (line {exc.lineno})")
    found: list[tuple[str, float | None]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == LIBRARY_CALL):
            continue
        if not node.args or not (isinstance(node.args[0], ast.Constant)
                                 and isinstance(node.args[0].value, str)):
            continue                     # a computed id: resolved by `run`
        length, computed = None, False
        for kw in node.keywords:
            if kw.arg == "length_mm":
                length = _number(kw.value)
                computed = length is None
        if computed:
            continue                     # a computed length: resolved by `run`
        key = (node.args[0].value, length)
        if key not in found:
            found.append(key)
    return found


def library_refs(code: str) -> list[tuple[str, float | None]]:
    """Every `add_body(name, shape, library="id", length_mm=...)` the program
    makes with a LITERAL id (and length), as (id, length): a stand-in for a
    library part (PART_KINDS.md). Resolved like a library part, except that a
    part the library cannot give is KEPT and said (the body has nothing to
    drift from), never a refusal."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    found: list[tuple[str, float | None]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "add_body"):
            continue
        ident, length, computed = None, None, False
        for kw in node.keywords:
            if kw.arg == "library":
                if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    ident = kw.value.value.strip()
                else:
                    computed = True
            elif kw.arg == "length_mm":
                length = _number(kw.value)
                computed = computed or length is None
        if ident and not computed and (ident, length) not in found:
            found.append((ident, length))
    return found


def _unresolved(part_id: str, why: str) -> dict:
    return {"id": part_id, "unresolved": why}


def key(part_id: str, length_mm: float | None) -> str:
    return part_id if length_mm is None else f"{part_id}@{length_mm:g}"


def resolve_parts(code: str, lib=None) -> dict[str, dict]:
    """The library's numbers for every part the program names, by `key`.
    Raises ProgramError naming a part the library cannot build."""
    import parts_library
    lib = lib or parts_library.library()
    out = {}
    for part_id, length in library_calls(code):
        entry = lib.entries.get(part_id)
        if entry is None:
            raise ProgramError(f"the parts library has no {part_id!r}; look the part "
                               f"up with `part` and use the id it gives")
        try:
            out[key(part_id, length)] = parts_library.solid_spec(
                part_id, entry["revision"], length, lib=lib)
        except parts_library.PartError as exc:
            raise ProgramError(str(exc))
    for part_id, length in library_refs(code):
        k = key(part_id, length)
        if k in out:
            continue
        out[k] = _standin_spec(lib, part_id, length)
    return out


def script(code: str, parts: dict | None = None, uses: dict | None = None,
           imports: dict | None = None) -> str:
    """The kernel script that runs *code* as the whole design, with the
    library parts it names (and, for an assembly, the designs it places, and
    the other CAD's files it imports) already resolved into numbers and files."""
    extra = ""
    if parts:
        extra += f", parts={parts!r}"
    if uses:
        extra += f", uses={uses!r}"
    if imports:
        extra += f", imports={imports!r}"
    return f"program_run({code!r}{extra})"


def script_for(code: str) -> str:
    """`script`, resolving the program's literal library parts and placed
    designs first."""
    return script(code, resolve_parts(code), resolve_uses(code), resolve_imports(code))


# ── placing other designs: `use("parts/shoulder.py", at=...)` ───────────────
#
# An assembly (`assemblies/<name>.py`, ENGINEERING_MCP.md section 4) is a
# program that places OTHER designs. Each design lives in a kernel of its own,
# so the harness does for them what it does for a library part: before the
# program runs it finds every design the program names, builds it or finds it
# kept by its content hash, has its kernel write each body as an exact BREP
# file, and hands the program those files (`uses`). Only the server that knows
# the project can do that, so it installs a RESOLVER for the length of a call
# (`using_designs`); with none installed (a test, a research arm) a `use(...)`
# is said to need a project, never guessed.

_RESOLVER = threading.local()

#: The call a program places a design with.
USE_CALL = "use"
#: What the kernel's error starts with when a program reached a design it was
#: not given (`program.USE_NEEDED`), followed by the path as JSON.
USE_NEEDS = "design needed: "


@contextlib.contextmanager
def using_designs(resolver, importer=None):
    """Inside the block `run` and `script_for` resolve a program's `use(path)`
    through *resolver*, a function from the path as written to the design's
    manifest `{design, tree_sha, bodies: [{name, brep, stamps}]}`, and its
    `import_step(path)` through *importer*, a function from the path as written
    to the file's manifest `{file, sha256, units, bodies: [{name, brep, ...}],
    not_read}`. Each raises `ProgramError` with a sentence for what it cannot
    give (missing, a cycle, a build that failed, a file that cannot be read)."""
    before = getattr(_RESOLVER, "fn", None), getattr(_RESOLVER, "importer", None)
    _RESOLVER.fn, _RESOLVER.importer = resolver, importer
    try:
        yield
    finally:
        _RESOLVER.fn, _RESOLVER.importer = before


def use_calls(code: str) -> list[str]:
    """The path of every `use("...")` the program makes with a LITERAL path, in
    order, without repeats. A computed path is left to `run`, which resolves
    what the kernel says it reached. Raises ProgramError for text that does
    not parse."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ProgramError(f"the program does not parse: {exc.msg} (line {exc.lineno})")
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == USE_CALL):
            continue
        arg = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg == "path"), None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                and arg.value not in found:
            found.append(arg.value)
    return found


def _resolve_use(path: str) -> dict:
    resolver = getattr(_RESOLVER, "fn", None)
    if resolver is None:
        raise ProgramError(
            f"the program places the design {path!r} with use(), which works only in a "
            f"project's assembly built through the MCP server (`build` on a file under "
            f"`assemblies/`): no project is attached here")
    return resolver(path)


def resolve_uses(code: str, have: dict | None = None) -> dict[str, dict]:
    """The manifest of every design the program places by a literal path (and
    of those in *have*), by the path as written. {} for a program that places
    none. Raises ProgramError, in words, for one that cannot be given."""
    out = dict(have or {})
    for path in use_calls(code):
        if path not in out:
            out[path] = _resolve_use(path)
    return out


def needed_design(response: dict) -> str | None:
    """The path a failed run says it needed (`program.USE_NEEDED`), else None."""
    if response.get("status") == "success":
        return None
    m = re.search(re.escape(USE_NEEDS) + r'("(?:[^"\\]|\\.)*")', str(response.get("error") or ""))
    if not m:
        return None
    try:
        return str(json.loads(m.group(1)))
    except ValueError:
        return None


# ── another CAD's files: `import_step("imports/motor.step", ...)` ──────────
#
# A STEP (or a mesh) another CAD wrote is read by the HARNESS, in the kernel
# but outside the program's fence (`kernel/athena_kernel/imports.py`), and kept
# by the file's content hash as exact BREPs under `build/imports/`; the program
# receives those files, as an assembly receives a placed design's.

#: The program call that brings in another CAD's file.
IMPORT_CALL = "import_step"
#: What the kernel's error starts with when a program reached a file it was not
#: given (`program.IMPORT_NEEDED`), followed by the path as JSON.
IMPORT_NEEDS = "import needed: "


def import_calls(code: str) -> list[str]:
    """The path of every `import_step("...")` the program makes with a LITERAL
    path, in order, without repeats. [] for text that does not parse (`use_calls`
    says that)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == IMPORT_CALL):
            continue
        arg = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg == "path"), None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                and arg.value not in found:
            found.append(arg.value)
    return found


def _resolve_import(path: str) -> dict:
    importer = getattr(_RESOLVER, "importer", None)
    if importer is None:
        raise ProgramError(
            f"the program imports {path!r} with import_step(), which works only in a "
            f"project's design built through the MCP server: no project is attached here")
    return importer(path)


def resolve_imports(code: str, have: dict | None = None) -> dict[str, dict]:
    """The manifest of every file the program imports by a literal path (and of
    those in *have*), by the path as written. {} for a program that imports none."""
    out = dict(have or {})
    for path in import_calls(code):
        if path not in out:
            out[path] = _resolve_import(path)
    return out


def needed_import(response: dict) -> str | None:
    """The path a failed run says it needed (`program.IMPORT_NEEDED`), else None."""
    if response.get("status") == "success":
        return None
    m = re.search(re.escape(IMPORT_NEEDS) + r'("(?:[^"\\]|\\.)*")',
                  str(response.get("error") or ""))
    if not m:
        return None
    try:
        return str(json.loads(m.group(1)))
    except ValueError:
        return None


#: What the kernel's error starts with when a program reached a library part
#: it was not given (`program._library`), followed by [id, length] as JSON.
NEEDS = "library part needed: "
#: Most runs `run` makes to resolve parts the program computes.
MAX_PASSES = 8


def needed(response: dict):
    """(id, length) the kernel asked for in a failed run, else None."""
    import json
    import re
    if response.get("status") == "success":
        return None
    m = re.search(re.escape(NEEDS) + r"(\[[^\]]*\])", str(response.get("error") or ""))
    if not m:
        return None
    try:
        part_id, length = json.loads(m.group(1))
    except ValueError:
        return None
    return str(part_id), (None if length is None else float(length))


#: What the kernel's error starts with when a program's `add_body(library=)`
#: names a part it was not given (`program.STANDIN_NEEDED`), then [id, length].
NEEDS_STANDIN = "library stand-in needed: "


def needed_standin(response: dict):
    """(id, length) the kernel asked for as a stand-in's part, else None."""
    import json
    import re
    if response.get("status") == "success":
        return None
    m = re.search(re.escape(NEEDS_STANDIN) + r"(\[[^\]]*\])", str(response.get("error") or ""))
    if not m:
        return None
    try:
        part_id, length = json.loads(m.group(1))
    except ValueError:
        return None
    return str(part_id), (None if length is None else float(length))


def _standin_spec(lib, part_id: str, length) -> dict:
    """The library's numbers for a stand-in's part, or `{unresolved: why}` with
    whatever the entry still says of it (its kind, revision and mass)."""
    import parts_library
    entry = lib.entries.get(part_id)
    if entry is None:
        return _unresolved(part_id, f"the parts library has no {part_id!r}; look the "
                                    f"part up with `part` and use the id it gives")
    try:
        return parts_library.solid_spec(part_id, entry["revision"], length, lib=lib)
    except parts_library.PartError as exc:
        # no solid to read a size from; the entry's other numbers still stand
        out = _unresolved(part_id, str(exc))
        out.update(kind=parts_library.kind_of(entry), revision=entry.get("revision"))
        mass = parts_library.entry_mass(entry, lib)
        if mass is not None:
            out["mass"] = mass
        return out


def run(code: str, runner, lib=None) -> dict:
    """Run *code* as the whole design through *runner* (a script -> response
    function), resolving library parts as the program reaches them.

    The literal ones are resolved first. A part whose id or length the
    program computes is named by the kernel when the program reaches it (the
    run fails and changes nothing, `program._library`); it is resolved here
    and the program runs again. A program is deterministic, so each pass
    gets further. 5 of 39 exp5 program calls were refused for a computed
    `length_mm` before this (2026-11-28)."""
    import parts_library
    lib = lib or parts_library.library()
    parts = resolve_parts(code, lib)
    uses = resolve_uses(code)
    imports = resolve_imports(code)
    response = {}
    for _ in range(MAX_PASSES):
        response = runner(script(code, parts, uses, imports))
        design = needed_design(response)
        if design is not None and design not in uses:
            uses[design] = _resolve_use(design)
            continue
        wanted = needed_import(response)
        if wanted is not None and wanted not in imports:
            imports[wanted] = _resolve_import(wanted)
            continue
        standin = needed_standin(response)
        if standin is not None and key(*standin) not in parts:
            # a stand-in for a library part the program computes: resolved, and
            # a part the library cannot give is KEPT with why, never refused
            parts[key(*standin)] = _standin_spec(lib, *standin)
            continue
        want = needed(response)
        if want is None or key(*want) in parts:
            return response
        part_id, length = want
        entry = lib.entries.get(part_id)
        if entry is None:
            raise ProgramError(f"the parts library has no {part_id!r}; look the part "
                               f"up with `part` and use the id it gives")
        try:
            parts[key(part_id, length)] = parts_library.solid_spec(
                part_id, entry["revision"], length, lib=lib)
        except parts_library.PartError as exc:
            raise ProgramError(str(exc))
    return response
