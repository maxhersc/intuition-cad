"""What `thermal` (and `stress`'s `thermal` argument) takes in, and when it says NOT
MEASURED (docs/sim/thermal.md).

No FreeCAD in this file, so every rule runs and is tested on any machine
(`tests/test_thermal_inputs.py`), like `stress_inputs.py`, whose rules these follow:
every figure the caller states is USED and listed with its source; none or an untagged
source is kept as the caller's own estimate; only something MISSING, or that no solver
could use, is NOT MEASURED, naming it and what to give.

Units here are the caller's: W, W/m2, W/(m K), W/(m2 K), deg C, 1/K. `fem.py` states
the solver's and derives the factors between them.
"""
from . import structural
from .stress_inputs import NotMeasured, selectors, stated

ASSUMPTIONS = (
    "steady state: the temperatures after everything has settled; how long that takes, and any "
    "peak on the way, is not modelled",
    "heat moves by conduction inside the solid, and leaves or enters only where stated: a face "
    "with no temperature, heat or convection passes no heat (perfectly insulated)",
    "no radiation: a surface much hotter than its surroundings would in fact lose more heat",
    "each conductivity is one constant, the same in every direction and at every temperature, "
    "and the solid is fully dense (a printed part's infill and layers conduct less)",
)
FILM_ASSUMPTION = (
    "airflow is NOT simulated: each film coefficient h is the caller's figure, one value over its "
    "faces, and the air stays at the stated ambient temperature however much heat it takes")
AIR_ASSUMPTION = (
    "the cooling is the last `flow`'s, place by place: at the temperatures it had, the heat it carried off there, and for "
    "every degree the whole body is warmer, what that flow then takes more; a spot warmer than its body's change is given a "
    "little too much cooling behind it")
BONDED_ASSUMPTION = (
    "the bodies are BONDED where they touch, with no contact resistance: a real dry joint, screw "
    "or pad between them runs hotter on the hot side than this")
STRESS_ASSUMPTIONS = (
    "the thermal strain is `expansion_per_k` times the temperature less `reference_c`, the "
    "temperature at which the solid is taken to be free of stress; the shape's change does not "
    "change the heat flow",
    "the expansion coefficient is used as given at every temperature; no creep and no yielding",
)
JOINT_ASSUMPTION = (
    "a joint with a resistance has a temperature on each side, and is still BONDED for the stress: "
    "its two faces move as one, however the joint would slide or open, and its resistance does not "
    "change with the pressure on it")
HARD_ASSUMPTION = (
    "the modulus and yield stress are used as given at every temperature: most materials soften "
    "when hot, and `softening` [[deg C, share of E, share of yield], ...] says how much")
SOFT_ASSUMPTION = (
    "`softening` scales the modulus and yield stress straight between its rows and holds the last "
    "row's shares beyond them; the safety factor is the least of any place's own yield over its "
    "own stress")

NO_STEADY_STATE = (
    "there is no steady state: nothing fixes a temperature and nothing takes heat away (no "
    "`temperatures` and no `convection`), so the solid would heat or cool without end, or stay "
    "at whatever temperature it began. Give a face its temperature in `temperatures` "
    "[{faces, temp_c}], or `convection` [{faces, h_w_m2k, ambient_c}]")

BODY_KEYS = ("k_w_mk", "k_source", "source")
BODY_STRESS_KEYS = ("k_w_mk", "k_source", "expansion_per_k", "expansion_source", "source",
                    "softening", "softening_source")
#: What `stress`'s `thermal` argument may hold.
STRESS_KEYS = ("k_w_mk", "k_source", "temperatures", "heat", "convection", "materials", "source",
               "expansion_per_k", "expansion_source", "reference_c", "radiation", "streams", "contacts",
               "softening", "softening_source", "field")


def _number(value, name):
    try:
        return structural.number(value, name)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None


# (`thermal_more_inputs.py` reads what the plain steady problem does not take)
def _entries(value, name, fields):
    """The list of objects *value* holds, each with only *fields*."""
    if value in (None, []):
        return []
    if isinstance(value, dict):
        value = [value]
    said = "{" + ", ".join(fields) + "}"
    if not isinstance(value, list):
        raise NotMeasured(f"`{name}` is a list of {said}")
    for n, row in enumerate(value):
        if not isinstance(row, dict):
            raise NotMeasured(f"{name}[{n}] is {said}")
        extra = sorted(set(row) - set(fields))
        if extra:
            raise NotMeasured(f"{name}[{n}] has no field {extra[0]!r}; its fields are "
                              f"{', '.join(fields)}")
    return value


def _faces(row, label):
    sel = selectors(row.get("faces"), f"{label}.faces")
    if not sel:
        raise NotMeasured(f"{label} names no `faces`")
    return sel


def parse_temperatures(value):
    """[(selectors, deg C)]: faces held at a temperature."""
    out = []
    for n, row in enumerate(_entries(value, "temperatures", ("faces", "temp_c"))):
        label = f"temperatures[{n}]"
        if row.get("temp_c") is None:
            raise NotMeasured(f"{label} needs `temp_c`, the temperature its faces are held at "
                              f"(deg C)")
        out.append((_faces(row, label), _number(row["temp_c"], f"{label}.temp_c")))
    return out


def parse_heat(value):
    """[(kind, selectors or a body's name, number)]: kind `power` (W over the faces),
    `flux` (W/m2) or `body` (W made evenly inside a body). Positive heats the solid."""
    out = []
    for n, row in enumerate(_entries(value, "heat", ("faces", "body", "heat_w", "flux_w_m2"))):
        label = f"heat[{n}]"
        if (row.get("faces") in (None, [], "")) == (row.get("body") is None):
            raise NotMeasured(f"{label} needs exactly one of `faces` (the heat enters there) or "
                              f"`body` (the heat is made evenly inside it)")
        if (row.get("heat_w") is None) == (row.get("flux_w_m2") is None):
            raise NotMeasured(f"{label} needs exactly one of `heat_w` (the total, W) or "
                              f"`flux_w_m2` (W/m2, on faces)")
        if row.get("body") is not None:
            if row.get("heat_w") is None:
                raise NotMeasured(f"{label}: heat made inside a body is its total, `heat_w` (W)")
            if not isinstance(row["body"], str):
                raise NotMeasured(f"{label}.body is a body's name")
            out.append(("body", row["body"], _number(row["heat_w"], f"{label}.heat_w")))
        elif row.get("heat_w") is not None:
            out.append(("power", _faces(row, label), _number(row["heat_w"], f"{label}.heat_w")))
        else:
            out.append(("flux", _faces(row, label),
                        _number(row["flux_w_m2"], f"{label}.flux_w_m2")))
    return out


def split_air(value):
    """(the entries that are a flow's own cooling, the others)."""
    rows = [value] if isinstance(value, dict) else value
    if not isinstance(rows, list):
        return [], value
    airs = [r for r in rows if isinstance(r, dict) and "from" in r]
    for r in airs:
        if set(r) - {"from", "job"}:
            raise NotMeasured("a `convection` entry with `from` is {\"from\": \"flow\"}: the last `flow`'s cooling, by "
                              "place, on every body that was in it")
    if len(airs) > 1:
        raise NotMeasured("`convection` takes one {\"from\": \"flow\"}: there is one last flow")
    return airs, [r for r in rows if r not in airs]


def parse_convection(value, source=None):
    """[(selectors, h as (W/(m2 K), tag, text), ambient deg C)]."""
    out = []
    for n, row in enumerate(_entries(value, "convection",
                                     ("faces", "h_w_m2k", "h_source", "ambient_c"))):
        label = f"convection[{n}]"
        sel = _faces(row, label)
        h = stated(row.get("h_w_m2k"), row.get("h_source") or source, f"{label}.h_w_m2k",
                   "W/(m2 K)")
        if row.get("ambient_c") is None:
            raise NotMeasured(f"{label} needs `ambient_c`, the temperature of the air or liquid "
                              f"there (deg C)")
        out.append((sel, h, _number(row["ambient_c"], f"{label}.ambient_c")))
    return out


def body_figures(names, top, materials, keys):
    """Per body {field: (number, tag, text)}: `k` and, when *keys* takes it,
    `expansion`, from the body's own entry in *materials*, else *top* ({field: (value,
    source)}). NotMeasured names every body and figure that is missing."""
    from .thermal_more_inputs import conductivity
    materials = materials or {}
    said = "{body: {" + ", ".join(keys) + "}}"
    if not isinstance(materials, dict):
        raise NotMeasured(f"`materials` is {said}")
    for name, spec in materials.items():
        if name not in names:
            raise NotMeasured(f"`materials` names {name!r}, which is not one of the analysed "
                              f"bodies {list(names)}")
        if not isinstance(spec, dict):
            raise NotMeasured(f"materials[{name!r}] is an object with {', '.join(keys)}")
        extra = sorted(set(spec) - set(keys))
        if extra:
            raise NotMeasured(f"materials[{name!r}] has no field {extra[0]!r}; its fields are "
                              f"{', '.join(keys)}")
    fields = [("k", "k_w_mk", "k_source", "W/(m K)")]
    if "expansion_per_k" in keys:
        fields.append(("expansion", "expansion_per_k", "expansion_source",
                       "1/K, so 1 um per metre per kelvin is 1e-6"))
    out, problems = [], []
    for name in names:
        spec, row = materials.get(name) or {}, {}
        for short, key, src, unit in fields:
            own = spec.get(key) is not None
            value, source = (spec[key], spec.get(src) or spec.get("source")) if own else top[short]
            label = f"materials[{name}].{key}" if own else key
            try:
                if short == "k":
                    row["k"], row["k_figures"], *row["k_law"] = conductivity(value, source, label)
                    continue
                row[short] = stated(value, source, label, unit)
            except NotMeasured as exc:
                if exc.args[0] not in problems:
                    problems.append(exc.args[0])
        out.append(row)
    if problems:
        raise NotMeasured(problems)
    return out


def softening(names, thermal, materials, source=None):
    """({body index: [(deg C, share of E, share of yield)]}, {name: figure})."""
    out, figures = {}, {}
    for b, name in enumerate(names):
        spec = (materials or {}).get(name) or {}
        own = spec.get("softening") is not None
        rows = spec["softening"] if own else thermal.get("softening")
        if rows is None:
            continue
        label = f"materials[{name}].softening" if own else "softening"
        src = (spec.get("softening_source") or spec.get("source") if own
               else thermal.get("softening_source")) or source
        if not isinstance(rows, list) or not rows or not all(
                isinstance(r, (list, tuple)) and len(r) == 3 for r in rows):
            raise NotMeasured(f"`{label}` is [[deg C, share of E, share of yield], ...], shares of the "
                              f"stated figures (0.8 is 80 %)")
        table = [tuple(_number(v, label) for v in r) for r in rows]
        if [r[0] for r in table] != sorted({r[0] for r in table}):
            raise NotMeasured(f"`{label}`'s temperatures must rise from row to row")
        if any(not 0 < v <= 2 for r in table for v in r[1:]):
            raise NotMeasured(f"`{label}`'s shares are fractions of the stated figures, above 0")
        for at, e, y in table:
            figures[f"{label} at {at:g} C"] = (min(e, y), *stated(min(e, y), src, label, "share")[1:])
        out[b] = table
    return out, figures


def reference(value):
    if value is None:
        raise NotMeasured("`thermal.reference_c` is needed: the temperature (deg C) at which the "
                          "solid is free of stress, such as the room it was assembled in")
    return _number(value, "thermal.reference_c")


def check_stress_keys(thermal):
    if not isinstance(thermal, dict):
        raise NotMeasured("`thermal` is {" + ", ".join(STRESS_KEYS) + "}: `simulate thermal`'s "
                          "arguments, with the expansion coefficient and the stress-free "
                          "temperature")
    extra = sorted(set(thermal) - set(STRESS_KEYS))
    if extra:
        raise NotMeasured(f"`thermal` has no field {extra[0]!r}; its fields are "
                          f"{', '.join(STRESS_KEYS)} (the bodies, mesh and probes are `stress`'s "
                          f"own)")
