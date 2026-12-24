"""The person's printer for the print check: the `[print]` table of the project's
`project.toml`, merged under a call's own arguments (PRINT_CHECK.md section 3). No
kernel, no model, no network.

    [print]
    source = "datasheet: the printer's 0.4 mm profile"   # stands for each without its own
    nozzle_mm = 0.4
    layer_mm = 0.2
    line_width_mm = 0.45
    line_width_source = "measured: a single-wall cube"
    perimeters = 2
    overhang_deg = 45
    overhang_source = "guess"

Where a setting comes from, in order: the call's argument, then the table, then nowhere
(it is missing, and what needs it reads NOT MEASURED). A value travels with its own
source: a call that states a layer height does not borrow the table's source for it.
`ATHENA.md` is the person's free text and is NOT read for numbers. Nothing here writes
`project.toml`, and a file that cannot be read is a sentence in the answer.

The kernel never sees the project: the harness hands it the merged settings as the
query's arguments (`llm.measure`), so the answer and a requirement measured from
`project.toml` read the same printer.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path

TOML = "project.toml"
TABLE = "print"
ORIGIN = f"{TOML} [{TABLE}]"


def _inputs():
    """The kernel's FreeCAD-free settings rules (`kernel/athena_kernel/print_inputs.py`),
    loaded from beside this file: one copy of the rules for both sides."""
    name = "athena_kernel_print"
    if name not in sys.modules:
        folder = Path(__file__).resolve().parent / "kernel" / "athena_kernel"
        spec = importlib.util.spec_from_file_location(
            name, folder / "__init__.py", submodule_search_locations=[str(folder)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        spec.loader.exec_module(package)
    return importlib.import_module(f"{name}.print_inputs")


inputs = _inputs()
#: The keys only `slicer=true` reads; they come from the call or the table like the rest.
slicer = importlib.import_module("athena_kernel_print.print_slicer")
KEYS = inputs.KEYS + slicer.KEYS
SOURCE_KEY = {**inputs.SOURCE_KEY, **slicer.SOURCE_KEY}
#: The bed, [width, depth] or [width, depth, height]: read by `export` (`format: "print"`)
#: to lay parts out, and no setting of the print check.
BED = "bed_mm"
#: The way up a body is printed: "+x" or [x, y, z] in the design's axes for every body, or
#: `[print.up]` with one per body. Read by `export` (`format: "print"`) and by the analyses
#: that model the layers, and no setting of the print check, which reads a body as it stands.
UP = "up"
#: The analyses a `print_frame` turns into a layered part (`layers.py` in the kernel).
LAYERED = ("stress", "modal", "buckling", "beam", "buckle")


def load_table(folder, name, what) -> tuple[dict, list[str]]:
    """(the `[name]` table of *folder*'s `project.toml`, sentences about what could
    not be read). No folder, no file or no table is ({}, [])."""
    if not folder:
        return {}, []
    path = Path(folder) / TOML
    if not path.is_file():
        return {}, []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return {}, [f"{TOML} could not be read, so its {what} were not used: {exc}"]
    except tomllib.TOMLDecodeError as exc:
        return {}, [f"{TOML} is not valid TOML ({exc}), so its {what} were not used"]
    table = data.get(name)
    if table is None:
        return {}, []
    if not isinstance(table, dict):
        return {}, [f"`{name}` in {TOML} must be a table `[{name}]`, so it was not used"]
    return table, []


def load(folder) -> tuple[dict, list[str]]:
    """(the `[print]` table, sentences)."""
    return load_table(folder, TABLE, "print settings")


def merge(args, table) -> tuple[dict, list[str]]:
    """(the arguments with every setting resolved, sentences). The call's own value
    wins over the table's; each keeps its own source (`<x>_source`, else that side's
    `source`), written out per setting so no blanket `source` is left. A key that is
    no setting stays with the call (the query's door names it) and is named for the
    table."""
    args = dict(args or {})
    table = dict(table or {})
    notes: list[str] = []
    stray = sorted(set(table) - set(KEYS) - {BED, UP})
    if stray:
        notes.append(f"in {ORIGIN}, not a print setting and ignored: {', '.join(stray)} "
                     f"(the settings are {', '.join(SOURCE_KEY)})")
    out = {k: v for k, v in args.items() if k not in KEYS}
    for name in SOURCE_KEY:
        key = SOURCE_KEY[name]
        if args.get(name) is not None:
            out[name] = args[name]
            out[key] = inputs.source_of(args.get(key) or args.get("source"))[1]
        elif table.get(name) is not None:
            out[name] = table[name]
            said = inputs.source_of(table.get(key) or table.get("source"))[1]
            out[key] = f"{said} ({ORIGIN})"
            if args.get(key) is not None:
                notes.append(f"`{key}` was given with no `{name}`, so the value and "
                             f"source of {ORIGIN} were used")
        elif args.get(key) is not None:
            notes.append(f"`{key}` is given with no `{name}`, so it was not used")
    return out, notes


def project_folder():
    """The project the current turn or call belongs to (`runtime.use_project`)."""
    import runtime      # at call time: runtime imports llm, which asks this
    return getattr(runtime, "_project_folder", None)


def for_call(args, folder=None) -> dict:
    """A print query's arguments with the project's `[print]` table merged under
    them, and what could not be used named in `settings_notes`."""
    table, problems = load(folder if folder is not None else project_folder())
    out, notes = merge(args, table)
    said = problems + notes
    if said:
        out["settings_notes"] = list(out.get("settings_notes") or []) + said
    return out


def layers_for_call(args, folder=None) -> dict:
    """A `LAYERED` query's arguments with what the project's `[print]` table says of the
    layers as `print_table`: the way `up`, the layer height, the line width and the overhang
    angle, each with its source. No table, or a call that hands its own over: unchanged."""
    if args.get("print_table") is not None:
        return args
    table, _ = load(folder if folder is not None else project_folder())
    if not table:
        return args
    known = {k: table[k] for k in (UP, *KEYS) if k in table}
    told, _ = merge({}, {k: v for k, v in known.items() if k != UP})
    if UP in known:
        told[UP] = known[UP]
    return {**args, "print_table": told or {"stated": False}}


def signature(folder=None) -> str:
    """A hash of the project's `[print]` table: a measurement kept for an unchanged
    design is not the answer any more when the printer changed."""
    table, problems = load(folder if folder is not None else project_folder())
    text = json.dumps([table, problems], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def open_in_slicer(paths) -> str:
    """Open the files in the slicer installed here, as a person would, and say so in one
    sentence. Nothing is sliced or sent to a printer: the person does that there."""
    found, why = slicer.find()
    if found is None:
        return (f"Not opened: {why}. The file opens in any slicer; PrusaSlicer, OrcaSlicer "
                f"and Bambu Studio are free.")
    program = Path(found)
    app = next((p for p in program.parents if p.suffix == ".app"), None)
    files = [str(p) for p in paths]
    argv = ["open", "-a", str(app), *files] if sys.platform == "darwin" and app else \
        [str(program), *files]
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return f"Not opened: {program.name} could not be started: {exc}"
    return (f"Opening in {app.stem if app else program.name}: pick the printer and filament "
            f"there, slice, and print.")
