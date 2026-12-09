"""What the print check takes in, and what it cannot answer without it
(PRINT_CHECK.md section 3).

No FreeCAD in this file, so every rule here runs and is tested on any machine
(`tests/test_print_inputs.py`), like `stress_inputs.py`.

EVERY SETTING IS STATED WITH A SOURCE AND NONE IS WRITTEN HERE. There is no default
layer height, line width, perimeter count or overhang angle anywhere: a setting the
caller did not state is MISSING, and each question that needs it reads NOT MEASURED
naming it. A value with no source, or with a source that starts with no known tag, is
KEPT as a `guess` and says so (as `kinds.source` does): it is used like any other, and
an acceptance item that leans on it is judged both ways on the figure, the setting and
its source listed in the verdict (SOURCES_INFORM.md). A value that cannot be one (a layer of
0 mm, half a perimeter, an angle of 90 degrees) is not used, and a sentence says why.
Nothing is refused.

The same keys are a call's arguments and the entries of the `[print]` table of
`project.toml` (`print_settings.py` reads that one and merges, the call winning):

    nozzle_mm       nozzle_source          nozzle diameter
    layer_mm        layer_source           layer height
    line_width_mm   line_width_source      extrusion width
    perimeters      perimeters_source      perimeter count
    overhang_deg    overhang_source        largest overhang printed unsupported, from vertical
    bridge_mm       bridge_source          longest bridge printed unsupported (optional)
    source                                 stands for every setting with no source of its own
"""
from . import structural

#: The settings, in the order they are listed.
SETTINGS = ("nozzle_mm", "layer_mm", "line_width_mm", "perimeters", "overhang_deg",
            "bridge_mm")
#: The key a setting's own source is given under.
SOURCE_KEY = {"nozzle_mm": "nozzle_source", "layer_mm": "layer_source",
              "line_width_mm": "line_width_source", "perimeters": "perimeters_source",
              "overhang_deg": "overhang_source", "bridge_mm": "bridge_source"}
#: Every key a call or the `[print]` table may carry.
KEYS = SETTINGS + tuple(SOURCE_KEY[s] for s in SETTINGS) + ("source",)

#: question -> (the settings it cannot be answered without, what it answers).
QUESTIONS = {
    "unprinted": (("layer_mm", "line_width_mm"), "what is narrower than one line width"),
    "perimeters": (("layer_mm", "line_width_mm", "perimeters"),
                   "where fewer than the perimeter count fit"),
    "overhang": (("layer_mm", "overhang_deg"), "overhang beyond the allowed angle"),
    "bridges": (("layer_mm", "overhang_deg"), "overhangs supported at two ends, and their span"),
    "islands": (("layer_mm",), "regions that start with nothing under them"),
    "bed": (("layer_mm",), "the first layer's contact with the bed"),
}

NO_SOURCE = "guess: no source stated"


class Setting:
    """One stated setting: its number, its source tag and the source as written."""

    __slots__ = ("value", "tag", "source")

    def __init__(self, value, tag, source):
        self.value, self.tag, self.source = value, tag, source

    def as_dict(self):
        return {"value": self.value, "source": self.source}


def source_of(raw):
    """(tag, text) of a setting's source. None, or one that starts with no known tag,
    is a `guess` and says so."""
    text = " ".join(str(raw or "").split())
    if not text:
        return "guess", NO_SOURCE
    try:
        return structural.parse_source(text, "a setting")
    except ValueError:
        return "guess", (f"guess: {text} (no source tag: start with one of "
                         f"{', '.join(structural.SOURCE_TAGS)})")


def _value(name, raw):
    """The number of setting *name*, or ValueError with a sentence."""
    number = structural.number(raw, name)
    if name == "perimeters":
        if number != int(number) or number < 1:
            raise ValueError(f"`perimeters` is a whole number of loops, 1 or more, "
                             f"not {raw!r}")
        return int(number)
    if name == "overhang_deg":
        if not 0.0 <= number < 90.0:
            raise ValueError(f"`overhang_deg` is an angle from vertical, 0 or more and "
                             f"below 90, not {raw!r}")
        return number
    if number <= 0:
        raise ValueError(f"`{name}` must be above 0, not {raw!r}")
    return number


def parse(args):
    """({name: Setting}, [sentences about what could not be used]) from a dict of the
    keys in `KEYS`. A key that is not a setting is named; a value that cannot be one
    leaves the setting unstated."""
    args = dict(args or {})
    settings: dict = {}
    problems: list = []
    stray = sorted(set(args) - set(KEYS))
    if stray:
        problems.append(f"not a print setting, ignored: {', '.join(stray)} (the settings "
                        f"are {', '.join(SETTINGS)})")
    for name in SETTINGS:
        raw = args.get(name)
        own = args.get(SOURCE_KEY[name])
        if raw is None:
            if own is not None:
                problems.append(f"`{SOURCE_KEY[name]}` is given with no `{name}`, so it "
                                f"was not used")
            continue
        try:
            value = _value(name, raw)
        except ValueError as exc:
            problems.append(f"{exc}; it was not used")
            continue
        tag, text = source_of(own or args.get("source"))
        settings[name] = Setting(value, tag, text)
    return settings, problems


def missing(settings):
    """The settings not stated, in `SETTINGS` order."""
    return [name for name in SETTINGS if name not in settings]


def not_measured(settings):
    """{question: why} for every question a missing setting leaves unanswered."""
    out = {}
    for question, (needs, what) in QUESTIONS.items():
        lacking = [n for n in needs if n not in settings]
        if lacking:
            out[question] = (f"NOT MEASURED: {what} needs {', '.join(lacking)}, "
                             f"which {'was' if len(lacking) == 1 else 'were'} not stated")
    return out


def guessed(settings, names):
    """The settings among *names* that are stated as a guess."""
    return [n for n in names if n in settings and settings[n].tag == "guess"]


def describe(settings):
    """{name: {value, source}} for the answer."""
    return {name: settings[name].as_dict() for name in SETTINGS if name in settings}


def words(settings):
    """The stated settings as one phrase."""
    if not settings:
        return "no print setting stated"
    return ", ".join(f"{n} {settings[n].value:g}"
                     + (" (guess)" if settings[n].tag == "guess" else "")
                     for n in SETTINGS if n in settings)
