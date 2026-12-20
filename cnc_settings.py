"""The person's mill and cutters for the CNC check: the `[cnc]` table of the project's
`project.toml`, merged under a call's own arguments (CNC_SIM.md). No kernel, no model,
no network.

    [cnc]
    source = "datasheet: the tool catalog"
    setups = ["+z", "-z"]
    stock_margin_mm = 2
    tolerance_mm = 0.1
    [[cnc.tools]]
    type = "flat"
    diameter_mm = 6
    flute_mm = 20
    stickout_mm = 30

The call's argument wins over the table's, key by key (a call's `tools` replaces the
table's tools). A value takes the source of the side it came from. Nothing here writes
`project.toml`.
"""
from __future__ import annotations

import hashlib
import importlib
import json

import print_settings

TABLE = "cnc"
ORIGIN = f"{print_settings.TOML} [{TABLE}]"

#: The kernel's FreeCAD-free rules, loaded as `print_settings` loads the print ones.
inputs = importlib.import_module(f"{print_settings.inputs.__package__}.cnc_inputs")


def load(folder) -> tuple[dict, list[str]]:
    """(the `[cnc]` table of *folder*'s `project.toml`, sentences)."""
    return print_settings.load_table(folder, TABLE, "CNC settings")


def merge(args, table) -> tuple[dict, list[str]]:
    args = dict(args or {})
    table = dict(table or {})
    notes: list[str] = []
    stray = sorted(set(table) - set(inputs.KEYS))
    if stray:
        notes.append(f"in {ORIGIN}, not a CNC setting and ignored: {', '.join(stray)}")
    own = {k: v for k, v in args.items() if v is not None}
    theirs = {k: v for k, v in table.items() if k in inputs.KEYS}
    out = {**theirs, **own}
    out.pop("source", None)
    sides = ((own, own.get("source"), ""), (theirs, theirs.get("source"), f" ({ORIGIN})"))

    def sourced(value_keys, source_key):
        for values, blanket, origin in sides:
            if any(values.get(k) is not None for k in value_keys):
                said = inputs.print_inputs.source_of(values.get(source_key) or blanket)[1]
                out[source_key] = said + origin
                return
        out.pop(source_key, None)

    sourced(("stock_margin_mm", "stock_body"), "stock_source")
    sourced(("tolerance_mm",), "tolerance_source")
    if isinstance(out.get("tools"), list):
        values, blanket, origin = next(s for s in sides if s[0].get("tools") is not None)
        tools = []
        for tool in out["tools"]:
            if isinstance(tool, dict):
                said = inputs.print_inputs.source_of(tool.get("source") or blanket)[1]
                tool = {**tool, "source": said + origin}
            tools.append(tool)
        out["tools"] = tools
    return out, notes


def for_call(args, folder=None) -> dict:
    """A CNC query's arguments with the project's `[cnc]` table merged under them."""
    folder = folder if folder is not None else print_settings.project_folder()
    table, problems = load(folder)
    out, notes = merge(args, table)
    said = problems + notes
    if said:
        out["settings_notes"] = list(out.get("settings_notes") or []) + said
    return out


def signature(folder=None) -> str:
    """A hash of the `[cnc]` table: a kept measurement is stale when it changes."""
    folder = folder if folder is not None else print_settings.project_folder()
    text = json.dumps(list(load(folder)), sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()
