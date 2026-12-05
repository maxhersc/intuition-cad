"""The arithmetic of `thrust` and `drag` (SIMULATION_DYNAMICS.md section 5, tiers A and B).

No FreeCAD in this file, so every rule runs and is tested on any machine, like
`structural.py`. There is no flow solver anywhere: thrust is read from a static
table the caller states (a maker's or a bench measurement of one motor and
propeller pair), and drag is `1/2 rho v^2 Cd A` with a stated Cd.

EVERY PHYSICAL NUMBER IS THE CALLER'S, with a tagged source. One with no source,
or no tag, is kept and tagged `guess`. None is stored here: not an air density,
not a drag coefficient. Nothing is extrapolated past a table.
"""
import math

from . import structural

#: What a table may be stated against.
AGAINST = ("throttle", "rpm")
ROW_FIELDS = ("throttle", "rpm", "thrust_g", "thrust_n", "current_a")
TABLE_FIELDS = ("rows", "source", "voltage_v", "disc_diameter_mm", "name")


class NotMeasured(Exception):
    """Raised while taking the inputs to answer NOT MEASURED with this reason."""


def not_measured(reasons, **extra):
    """An answer that could not be made: never a number, always why."""
    reasons = [reasons] if isinstance(reasons, str) else list(reasons)
    return {"measured": False, "status": "NOT MEASURED", "reasons": reasons,
            "summary": "NOT MEASURED: " + "; ".join(reasons), **extra}


def tagged(source):
    """(tag, text): the stated source, or `guess` when there is none or no tag."""
    text = " ".join(str(source or "").split())
    tag = text.split(":", 1)[0].strip().lower()
    if tag in structural.SOURCE_TAGS:
        return tag, text
    return "guess", (f"guess: {text}" if text else "guess: no source was stated")


def number(value, name, positive=False, nonneg=False):
    try:
        return structural.number(value, name, positive=positive, nonneg=nonneg)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None


def optional(value, source, name):
    """{value, tag, source} of a stated positive number, or None when not stated."""
    if value is None:
        return None
    tag, text = tagged(source)
    return {"value": number(value, name, positive=True), "tag": tag, "source": text}


# ── thrust tables ───────────────────────────────────────────────────────────

def read_table(raw, label):
    """A static thrust table: {against, rows: [{x, thrust_n, current_a}], tag,
    source, voltage_v, disc_diameter_mm}."""
    if not isinstance(raw, dict):
        raise NotMeasured(f"{label} is needed: {{rows: [{{throttle or rpm, thrust_g or "
                          f"thrust_n, current_a}}], source}}")
    stray = sorted(set(raw) - set(TABLE_FIELDS))
    if stray:
        raise NotMeasured(f"{label} has no field {stray[0]!r}. Its fields are "
                          f"{', '.join(TABLE_FIELDS)}")
    rows = raw.get("rows")
    if not isinstance(rows, list) or not rows:
        raise NotMeasured(f"{label} needs `rows`: the measured points")
    against, out = None, []
    for n, row in enumerate(rows):
        where = f"{label}.rows[{n}]"
        if not isinstance(row, dict) or set(row) - set(ROW_FIELDS):
            raise NotMeasured(f"{where} is {{{', '.join(ROW_FIELDS)}}}")
        keys = [k for k in AGAINST if row.get(k) is not None]
        against = against or (keys[0] if keys else None)
        if against is None or row.get(against) is None:
            raise NotMeasured(f"{where} needs `{against or 'throttle or rpm'}`, the same "
                              f"in every row")
        thrusts = [k for k in ("thrust_g", "thrust_n") if row.get(k) is not None]
        if len(thrusts) != 1:
            raise NotMeasured(f"{where} needs exactly one of `thrust_g` or `thrust_n`")
        value = number(row[thrusts[0]], f"{where}.{thrusts[0]}", nonneg=True)
        if thrusts[0] == "thrust_g":
            value = structural.weight_n(value)       # grams-force
        current = (None if row.get("current_a") is None else
                   number(row["current_a"], f"{where}.current_a", nonneg=True))
        out.append({"x": number(row[against], f"{where}.{against}", nonneg=True),
                    "thrust_n": value, "current_a": current})
    out.sort(key=lambda r: r["x"])
    if any(a["x"] == b["x"] for a, b in zip(out, out[1:])):
        raise NotMeasured(f"{label} has two rows at the same {against}")
    tag, text = tagged(raw.get("source"))
    table = {"against": against, "rows": out, "tag": tag, "source": text,
             "voltage_v": None, "disc_diameter_mm": None,
             "falls": any(b["thrust_n"] < a["thrust_n"] for a, b in zip(out, out[1:]))}
    for key in ("voltage_v", "disc_diameter_mm"):
        if raw.get(key) is not None:
            table[key] = number(raw[key], f"{label}.{key}", positive=True)
    return table


def read_at(table, x, field="thrust_n"):
    """The table's *field* at *x*, linear between rows; None outside the table, or
    where a row it needs has no such number."""
    rows = table["rows"]
    span = 1e-9 * max(1.0, abs(rows[-1]["x"]))
    if x < rows[0]["x"] - span or x > rows[-1]["x"] + span:
        return None
    for a, b in zip(rows, rows[1:]):
        if x <= b["x"] + span:
            t = min(1.0, max(0.0, (x - a["x"]) / (b["x"] - a["x"])))
            if t <= 1e-12:
                return a[field]
            if t >= 1 - 1e-12:
                return b[field]
            if a[field] is None or b[field] is None:
                return None
            return a[field] + t * (b[field] - a[field])
    return rows[0][field]


def strongest(table):
    """The row with the most thrust."""
    return max(table["rows"], key=lambda r: (r["thrust_n"], r["x"]))


def hover_setting(motors, weight_n):
    """The one setting, common to every motor, whose total upward thrust is
    *weight_n*. *motors* is [(table, up)] where `up` is the +Z part of the unit
    thrust axis. Returns (x, notes); NotMeasured says why there is none."""
    kinds = sorted({t["against"] for t, _ in motors})
    if len(kinds) > 1:
        raise NotMeasured(f"the tables are against {' and '.join(kinds)}, so there is no one "
                          f"setting for all the motors")
    low = max(t["rows"][0]["x"] for t, _ in motors)
    high = min(t["rows"][-1]["x"] for t, _ in motors)
    if high < low:
        raise NotMeasured("the motors' tables share no range of settings")
    xs = sorted({low, high} | {r["x"] for t, _ in motors for r in t["rows"]
                               if low < r["x"] < high})

    def lift(x):
        return sum(read_at(t, x) * up for t, up in motors)

    values = [lift(x) for x in xs]
    word = kinds[0]
    found = []
    for i, (x, v) in enumerate(zip(xs, values)):
        if abs(v - weight_n) <= 1e-9:
            found.append(x)
        elif i + 1 < len(xs) and (v - weight_n) * (values[i + 1] - weight_n) < 0:
            found.append(x + (xs[i + 1] - x) * (weight_n - v) / (values[i + 1] - v))
    if not found:
        if max(values) < weight_n:
            raise NotMeasured(f"the most upward thrust in the tables is {max(values):.4f} N "
                              f"and the weight is {weight_n:.4f} N: no setting in the tables "
                              f"holds it")
        raise NotMeasured(f"the weight {weight_n:.4f} N is below the upward thrust of the "
                          f"lowest {word} the tables share ({low:g}: {lift(low):.4f} N), and "
                          f"nothing is extrapolated: add rows below it")
    notes = []
    if len(found) > 1:
        notes.append(f"the thrust crosses the weight at more than one {word}; the lowest is given")
    return found[0], notes


def ideal_hover_power_w(thrust_n, disc_diameter_mm, air_density_kg_m3):
    """Momentum theory's induced power of an ideal disc in hover:
    P = T^1.5 / sqrt(2 rho A). A LOWER BOUND on the shaft power; a real
    propeller needs more."""
    area = math.pi * (disc_diameter_mm / 2000.0) ** 2
    return thrust_n ** 1.5 / math.sqrt(2.0 * air_density_kg_m3 * area)


# ── drag ────────────────────────────────────────────────────────────────────

def drag_force_n(air_density_kg_m3, speed_m_s, cd, area_mm2):
    """1/2 rho v^2 Cd A, with A in mm2."""
    return 0.5 * air_density_kg_m3 * speed_m_s ** 2 * cd * area_mm2 * 1e-6


def unit(vector, name):
    try:
        v = structural.point(vector, name)
    except ValueError:
        raise NotMeasured(f"`{name}` must be a direction [x, y, z]") from None
    length = math.sqrt(structural.dot(v, v))
    if length < 1e-9:
        raise NotMeasured(f"`{name}` is a direction and cannot be [0, 0, 0]")
    return tuple(c / length for c in v)
