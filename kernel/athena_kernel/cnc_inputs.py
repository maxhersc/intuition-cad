"""What the CNC check takes in, and what it cannot answer without it (CNC_SIM.md).

No FreeCAD in this file (`tests/test_cnc_inputs.py`), like `print_inputs.py`, whose
source rules it uses. Nothing has a default: a figure not stated is missing, one with
no source is kept and named a `guess`, one that cannot be a figure is not used and a
sentence says why. Nothing is refused.
"""
from . import print_inputs, structural

#: The sides a tool can come from.
DIRECTIONS = ("+x", "-x", "+y", "-y", "+z", "-z")
TYPES = ("flat", "ball", "drill")
#: A tool's lengths, each with `<name>_source`, else the tool's or the call's `source`.
TOOL_FIGURES = ("diameter_mm", "flute_mm", "stickout_mm", "holder_dia_mm")
#: Every key a call or the `[cnc]` table may carry.
KEYS = ("setups", "tools", "stock_margin_mm", "stock_body", "stock_source",
        "tolerance_mm", "tolerance_source", "source", "grid_mm")


def direction(value):
    """'+z' from 'z', '+Z' or '+z', or ValueError."""
    word = str(value).strip().lower()
    word = word if word[:1] in "+-" else "+" + word
    if word not in DIRECTIONS:
        raise ValueError(f"a setup is the side the tool comes from, one of "
                         f"{', '.join(DIRECTIONS)} (got {value!r})")
    return word


class Tool:
    __slots__ = ("name", "type", "figures")

    def __init__(self, name, type, figures):
        self.name, self.type, self.figures = name, type, figures

    def get(self, key):
        setting = self.figures.get(key)
        return None if setting is None else setting.value

    def as_dict(self):
        return {"name": self.name, "type": self.type,
                **{k: s.as_dict() for k, s in self.figures.items()}}


def _setting(value, source):
    tag, text = print_inputs.source_of(source)
    return print_inputs.Setting(value, tag, text)


def _positive(raw, name, zero=False):
    number = structural.number(raw, name)
    if number < 0 or (number == 0 and not zero):
        raise ValueError(f"`{name}` must be {'0 or more' if zero else 'above 0'}, not {raw!r}")
    return number


def _tool(raw, index, common, names, problems):
    if not isinstance(raw, dict):
        problems.append(f"tool {index + 1} is not a table of figures, so it was not used")
        return None
    name = " ".join(str(raw.get("name") or "").split()) or f"T{index + 1}"
    while name in names:
        name += "'"
    stray = sorted(set(raw) - {"name", "type", "source"} - set(TOOL_FIGURES)
                   - {f"{f}_source" for f in TOOL_FIGURES})
    if stray:
        problems.append(f"tool {name}: {', '.join(stray)} is not read (a tool takes name, "
                        f"type, {', '.join(TOOL_FIGURES)}, source)")
    kind = str(raw.get("type") or "").strip().lower()
    if kind not in TYPES:
        problems.append(f"tool {name}: `type` is one of {', '.join(TYPES)}, so it was not used")
        return None
    figures = {}
    for key in TOOL_FIGURES:
        if raw.get(key) is None:
            continue
        try:
            value = _positive(raw[key], key)
        except ValueError as exc:
            problems.append(f"tool {name}: {exc}; it was not used")
            continue
        figures[key] = _setting(value, raw.get(f"{key}_source") or raw.get("source") or common)
    if "diameter_mm" not in figures:
        problems.append(f"tool {name}: no `diameter_mm`, so it was not used")
        return None
    holder = figures.get("holder_dia_mm")
    if holder and holder.value < figures["diameter_mm"].value:
        problems.append(f"tool {name}: the holder is narrower than the cutter, so "
                        f"`holder_dia_mm` was not used")
        del figures["holder_dia_mm"]
    names.add(name)
    return Tool(name, kind, figures)


def parse(args):
    """(settings, sentences). `settings` holds only what was stated and usable:
    `setups` [direction], `tools` [Tool], `margins` {direction: mm}, `stock_body`,
    `stock_source` and `tolerance_mm` (Setting), `grid_mm`."""
    args = dict(args or {})
    out, problems = {}, []
    stray = sorted(set(args) - set(KEYS))
    if stray:
        problems.append(f"not a CNC setting, ignored: {', '.join(stray)} (the settings are "
                        f"{', '.join(KEYS)})")
    common = args.get("source")

    setups = args.get("setups")
    if setups is not None:
        found = []
        for raw in [setups] if isinstance(setups, str) else list(setups):
            try:
                word = direction(raw)
            except ValueError as exc:
                problems.append(f"{exc}; it was not used")
                continue
            if word not in found:
                found.append(word)
        if found:
            out["setups"] = found

    tools = args.get("tools")
    if tools is not None:
        if not isinstance(tools, list):
            problems.append("`tools` is a list of tools, so it was not used")
        else:
            names: set = set()
            made = [_tool(t, i, common, names, problems) for i, t in enumerate(tools)]
            made = [t for t in made if t is not None]
            if made:
                out["tools"] = made

    margin = args.get("stock_margin_mm")
    if args.get("stock_body") is not None:
        out["stock_body"] = str(args["stock_body"])
        if margin is not None:
            problems.append("both `stock_body` and `stock_margin_mm` are given: the body "
                            "was used")
    elif margin is not None:
        sides = {}
        entries = margin.items() if isinstance(margin, dict) else [("all", margin)]
        for key, raw in entries:
            word = str(key).strip().lower()
            keys = (DIRECTIONS if word == "all" else
                    (f"+{word}", f"-{word}") if word in ("x", "y", "z") else
                    (word,) if word in DIRECTIONS else None)
            if keys is None:
                problems.append(f"`stock_margin_mm` has no side {key!r} (x, y, z, +x, -x ...)")
                continue
            try:
                value = _positive(raw, "stock_margin_mm", zero=True)
            except ValueError as exc:
                problems.append(f"{exc}; it was not used")
                continue
            for side in keys:
                sides[side] = value
        if sides:
            out["margins"] = {d: sides.get(d, 0.0) for d in DIRECTIONS}
    if "margins" in out or "stock_body" in out:
        out["stock_source"] = _setting(None, args.get("stock_source") or common)

    if args.get("tolerance_mm") is not None:
        try:
            out["tolerance_mm"] = _setting(
                _positive(args["tolerance_mm"], "tolerance_mm", zero=True),
                args.get("tolerance_source") or common)
        except ValueError as exc:
            problems.append(f"{exc}; it was not used")
    if args.get("grid_mm") is not None:
        try:
            out["grid_mm"] = _positive(args["grid_mm"], "grid_mm")
        except ValueError as exc:
            problems.append(f"{exc}; it was not used")
    return out, problems


#: question -> what it needs, in the words of the NOT MEASURED line.
def not_measured(settings):
    """{question: why} for every question a missing figure leaves unanswered."""
    out = {}

    def missing(question, what, names):
        out[question] = f"NOT MEASURED: {what} needs {names}, which was not stated"

    tools = settings.get("tools") or []
    if "setups" not in settings:
        for question, what in (("unreached", "what no setup reaches"),
                               ("leftover", "what is left on the part"),
                               ("past_flute", "what is cut past the flutes"),
                               ("removed", "the volume removed")):
            missing(question, what, "`setups`")
        return out
    if not tools:
        for question, what in (("leftover", "what the cutters leave"),
                               ("past_flute", "what is cut past the flutes"),
                               ("removed", "the volume removed")):
            missing(question, what, "`tools`")
        return out
    if not any(t.get("flute_mm") for t in tools):
        missing("past_flute", "what is cut past the flutes", "a tool's `flute_mm`")
    if "margins" not in settings and "stock_body" not in settings:
        missing("removed", "the volume removed", "`stock_margin_mm` or `stock_body`")
    return out


def guessed(settings):
    """The stated figures that are the caller's own estimate."""
    out = [f"{t.name} {k}" for t in settings.get("tools") or []
           for k, s in t.figures.items() if s.tag == "guess"]
    for key in ("stock_source", "tolerance_mm"):
        if key in settings and settings[key].tag == "guess":
            out.append("stock" if key == "stock_source" else key)
    return out


def describe(settings):
    """The settings for the answer."""
    out = {}
    if "setups" in settings:
        out["setups"] = list(settings["setups"])
    if "tools" in settings:
        out["tools"] = [t.as_dict() for t in settings["tools"]]
    if "stock_body" in settings:
        out["stock"] = {"body": settings["stock_body"],
                        "source": settings["stock_source"].source}
    elif "margins" in settings:
        out["stock"] = {"margin_mm": settings["margins"],
                        "source": settings["stock_source"].source}
    if "tolerance_mm" in settings:
        out["tolerance_mm"] = settings["tolerance_mm"].as_dict()
    return out
