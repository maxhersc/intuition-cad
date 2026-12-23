"""What colour and finish each body is shown in.

A LOOK is stated by whoever designs the part (`paint(bodies, colour, finish)`, or
`add_body(..., colour=, finish=)`), and is kept on the body as a stamp. It says
nothing about what the body is made of or weighs. A body nobody painted takes its
look from what is known of it: a metal its metal, a screw steel, a bought board
green, another bought part graphite; the made plastic parts share a small set of
colours that sit well together, bodies of one volume alike (four legs are one
colour). Every picture, video and page reads `of`, so they agree.
"""
import re

from . import kinds, model

NAMES = {
    "white": (238, 239, 241), "black": (34, 36, 40), "graphite": (62, 67, 76),
    "grey": (150, 155, 163), "gray": (150, 155, 163), "silver": (196, 200, 206),
    "red": (214, 54, 48), "orange": (250, 118, 42), "yellow": (248, 192, 50),
    "green": (62, 160, 92), "teal": (32, 150, 156), "blue": (48, 108, 206),
    "navy": (34, 58, 104), "purple": (124, 88, 196), "pink": (236, 124, 160),
    "brown": (128, 88, 60), "beige": (222, 206, 178), "cream": (240, 232, 214),
    "gold": (212, 172, 88), "brass": (204, 174, 104), "copper": (196, 124, 88),
    "slate": (96, 116, 146), "steel": (172, 177, 184),
}
FINISHES = ("plastic", "matte", "gloss", "metal", "brushed", "rubber", "board")

#: made parts, the largest first
PALETTE = ("white", "orange", "slate", "teal", "yellow", "blue", "grey", "red")

_METALS = ("aluminium", "aluminum", "stainless", "steel", "brass", "copper", "titanium", "bronze")
_SHINY = {"glass": "gloss", "acrylic": "gloss", "resin": "gloss", "polycarbonate": "gloss",
          "ceramic": "gloss", "porcelain": "gloss", "tpu": "rubber", "rubber": "rubber",
          "silicone": "rubber"}
_OWN_COLOUR = ("oak", "walnut", "wood", "plywood", "glass", "ceramic", "stoneware", "porcelain",
               "rubber")


def colour_of(value):
    """(r, g, b) of a name in `NAMES`, "#rrggbb", or three numbers 0 to 255."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in NAMES:
            return NAMES[text]
        found = re.fullmatch(r"#?([0-9a-f]{6})", text)
        if found:
            return tuple(int(found.group(1)[i:i + 2], 16) for i in (0, 2, 4))
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        try:
            got = tuple(int(round(float(c))) for c in value)
        except (TypeError, ValueError):
            got = ()
        if got and all(0 <= c <= 255 for c in got):
            return got
    raise model.KernelError(f"a colour is a name ({', '.join(sorted(NAMES))}), \"#rrggbb\" or "
                            f"[r, g, b] from 0 to 255, not {value!r}")


def _finish(value):
    text = str(value).strip().lower()
    if text not in FINISHES:
        raise model.KernelError(f"a finish is one of {', '.join(FINISHES)}, not {value!r}")
    return text


def set_look(obj, colour=None, finish=None):
    look = model.stamp_of(obj, "look") or {}
    if colour is not None:
        look["colour"] = list(colour_of(colour))
    if finish is not None:
        look["finish"] = _finish(finish)
    if look:
        model.stamp(obj, "look", look)


def paint(bodies, colour=None, finish=None):
    """Show *bodies* (a name or a list of names) in a colour and a finish. It
    changes how they are drawn and nothing else."""
    if colour is None and finish is None:
        raise model.KernelError("paint(bodies, colour, finish) needs a colour or a finish")
    for name in [bodies] if isinstance(bodies, str) else list(bodies):
        set_look(model.get_body(name), colour, finish)


API = {"paint": paint}


def of(objs):
    """[(colour, finish)] of the bodies *objs*, which are the whole design (the
    set's colours go by size among all of them)."""
    out, plain = [None] * len(objs), {}
    for i, obj in enumerate(objs):
        stated = model.stamp_of(obj, "look") or {}
        material = model.stamp_of(obj, "material") or {}
        key = material.get("key")
        kind = kinds.kind_of(obj)[0]
        category = (model.stamp_of(obj, "library") or {}).get("category")
        colour, finish = None, None
        if key in _METALS:
            colour, finish = material.get("colour"), "brushed" if "alumin" in key else "metal"
        elif kind in ("hardware", "stock"):
            colour, finish = NAMES["steel"], "metal"
        elif kind == "bought":
            if category == "board":
                colour, finish = (30, 116, 78), "board"
            elif category == "motion":
                colour, finish = NAMES["steel"], "metal"
            else:
                colour, finish = NAMES["graphite"], "plastic"
        elif kind == "reference":
            colour, finish = (205, 208, 212), "matte"
        elif key in _OWN_COLOUR:
            colour, finish = material.get("colour"), _SHINY.get(key, "matte")
        else:
            finish = _SHINY.get(key, "plastic")
        colour = stated.get("colour") or colour
        finish = stated.get("finish") or finish
        if colour is None:
            try:
                volume = float(obj.Shape.Volume)
            except Exception:
                volume = 0.0
            plain.setdefault(round(volume, 0), []).append((i, finish))
        else:
            out[i] = (tuple(int(c) for c in colour), finish)
    # the largest by what the group adds up to: a body and its four legs
    order = sorted(plain, key=lambda v: (-v * len(plain[v]), v))
    for place, volume in enumerate(order):
        for i, finish in plain[volume]:
            out[i] = (NAMES[PALETTE[place % len(PALETTE)]], finish)
    return out
