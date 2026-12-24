"""What `thermal` takes in beyond the plain steady problem: contact resistance, radiation,
air that warms, conductivity by direction, temperature or infill, and time
(docs/sim/cooling.md). `thermal_inputs.py`'s rules, and no FreeCAD."""
from __future__ import annotations

import bisect

from . import fluids
from .stress_inputs import NotMeasured, stated
from .thermal_inputs import _entries, _faces, _number

#: What makes `thermal` use its own solver (`heat_solver.py`) in place of CalculiX.
RADIATION_ASSUMPTION = (
    "radiation is to surroundings at one stated temperature, each face seeing only them: faces "
    "that see each other (fins, a chip under a lid) in fact lose less")
STREAM_ASSUMPTION = (
    "a stream's air is one temperature across each slice of it, all of the stated flow passes "
    "the stated faces, and h is one value: no bypass, no recirculation (`flow` solves those)")
TIME_ASSUMPTION = (
    "the film coefficients, ambients and flows hold still in time; only the stated heat follows "
    "`heat_schedule`")
INFILL_ASSUMPTION = (
    "the infill conducts the same in every direction; what its air carries is left out")
BODY_MORE = ("density_g_cm3", "density_source", "cp_j_kgk", "cp_source", "infill")
MAX_STEPS = 2000


def _positive(value, name, zero=False):
    n = _number(value, name)
    if n < 0 or (n == 0 and not zero):
        raise NotMeasured(f"`{name}` must be {'0 or more' if zero else 'above 0'}")
    return n


def conductivity(value, source, label):
    """(the one figure a summary shows, {name: figure}, axes, table) of `k_w_mk`: a number,
    [kx, ky, kz] along the world's axes, or {"table": [[deg C, k], ...]}."""
    unit = "W/(m K)"
    if isinstance(value, (list, tuple)):
        if len(value) != 3:
            raise NotMeasured(f"`{label}` by direction is [kx, ky, kz], W/(m K) along the "
                              f"world's X, Y and Z")
        rows = [stated(v, source, f"{label}.{a}", unit) for a, v in zip("xyz", value)]
        return (rows[0], {f"{label}.{a}": r for a, r in zip("xyz", rows)},
                tuple(r[0] for r in rows), None)
    if isinstance(value, dict):
        rows = value.get("table")
        if set(value) != {"table"} or not isinstance(rows, list) or len(rows) < 2 or not all(
                isinstance(r, (list, tuple)) and len(r) == 2 for r in rows):
            raise NotMeasured(f"`{label}` by temperature is {{\"table\": [[deg C, W/(m K)], ...]}}, "
                              f"two rows or more")
        temps = [_number(r[0], f"{label}.table") for r in rows]
        if temps != sorted(set(temps)):
            raise NotMeasured(f"`{label}.table`'s temperatures must rise from row to row")
        ks = [stated(r[1], source, f"{label} at {t:g} C", unit) for r, t in zip(rows, temps)]
        base = ks[0][0]
        return (ks[0], {f"{label} at {t:g} C": k for t, k in zip(temps, ks)}, (base,) * 3,
                [(t, k[0] / base) for t, k in zip(temps, ks)])
    one = stated(value, source, label, unit)
    return one, {label: one}, (one[0],) * 3, None


def parse_radiation(value, source=None):
    """[(selectors, emissivity figure, surroundings deg C)]."""
    out = []
    for n, row in enumerate(_entries(value, "radiation", ("faces", "emissivity",
                                                          "emissivity_source", "ambient_c"))):
        label = f"radiation[{n}]"
        sel = _faces(row, label)
        e = stated(row.get("emissivity"), row.get("emissivity_source") or source,
                   f"{label}.emissivity", "0 to 1")
        if e[0] > 1:
            raise NotMeasured(f"{label}.emissivity is a fraction, 0 to 1")
        if row.get("ambient_c") is None:
            raise NotMeasured(f"{label} needs `ambient_c`, the temperature of what the faces see "
                              f"(deg C)")
        out.append((sel, e, _number(row["ambient_c"], f"{label}.ambient_c")))
    return out


def parse_contacts(value, names, source=None):
    """[(body, body, area resistance m2 K/W, {name: figure})]."""
    out, seen = [], set()
    fields = ("bodies", "r_m2k_w", "k_w_mk", "thickness_mm", "source")
    for n, row in enumerate(_entries(value, "contacts", fields)):
        label = f"contacts[{n}]"
        pair = row.get("bodies")
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] == pair[1]:
            raise NotMeasured(f"{label}.bodies is the two bodies that touch there")
        for b in pair:
            if b not in names:
                raise NotMeasured(f"{label} names the body {b!r}, which is not one of the "
                                  f"analysed bodies {list(names)}")
        if frozenset(pair) in seen:
            raise NotMeasured(f"{label}: {pair[0]} and {pair[1]} have a contact already")
        seen.add(frozenset(pair))
        src = row.get("source") or source
        layer = row.get("k_w_mk") is not None or row.get("thickness_mm") is not None
        if layer == (row.get("r_m2k_w") is not None):
            raise NotMeasured(f"{label} needs `r_m2k_w` (the joint's resistance times its area, "
                              f"m2 K/W), or a paste's or pad's `k_w_mk` and `thickness_mm`")
        if layer:
            k = stated(row.get("k_w_mk"), src, f"{label}.k_w_mk", "W/(m K)")
            t = stated(row.get("thickness_mm"), src, f"{label}.thickness_mm", "mm")
            r, figures = t[0] / 1000 / k[0], {f"{label}.k_w_mk": k, f"{label}.thickness_mm": t}
        else:
            one = stated(row["r_m2k_w"], src, f"{label}.r_m2k_w", "m2 K/W")
            r, figures = one[0], {f"{label}.r_m2k_w": one}
        out.append((*pair, r, figures))
    return out


STREAM_FIELDS = ("faces", "h_w_m2k", "h_source", "inlet_c", "flow_m3_h", "flow_source", "fluid",
                 "direction")
DIRECTIONS = {f"{s}{a}": tuple((1.0 if s != "-" else -1.0) * (a == b) for b in "xyz")
              for s in ("", "+", "-") for a in "xyz"}


def direction(value, label):
    if isinstance(value, str) and value.strip().lower() in DIRECTIONS:
        return DIRECTIONS[value.strip().lower()]
    if isinstance(value, (list, tuple)) and len(value) == 3:
        v = tuple(_number(x, label) for x in value)
        if any(v):
            return v
    raise NotMeasured(f"`{label}` is which way it flows: \"+x\", \"-z\", ... or [x, y, z]")


def parse_streams(value, source=None):
    """[{faces, h, inlet, flow, fluid, direction, figures}]."""
    out = []
    for n, row in enumerate(_entries(value, "streams", STREAM_FIELDS)):
        label = f"streams[{n}]"
        sel = _faces(row, label)
        h = stated(row.get("h_w_m2k"), row.get("h_source") or source, f"{label}.h_w_m2k",
                   "W/(m2 K)")
        flow = stated(row.get("flow_m3_h"), row.get("flow_source") or source,
                      f"{label}.flow_m3_h", "m3/h")
        if row.get("inlet_c") is None:
            raise NotMeasured(f"{label} needs `inlet_c`, the temperature it arrives at (deg C)")
        inlet = _number(row["inlet_c"], f"{label}.inlet_c")
        fluid = fluids.fluid(row.get("fluid"), inlet, source)
        out.append({"faces": sel, "h": h, "inlet": inlet, "flow": flow, "fluid": fluid,
                    "direction": direction(row.get("direction"), f"{label}.direction"),
                    "said": row.get("direction"),
                    "figures": {f"{label}.h_w_m2k": h, f"{label}.flow_m3_h": flow,
                                **{f"{label}.{k}": v for k, v in fluid.figures.items()}}})
    return out


class Transient:
    """`transient`: how long, from what, and how the stated heat goes with time."""

    FIELDS = ("duration_s", "step_s", "start_c", "heat_schedule", "repeat_s", "limit_c")

    def __init__(self, value):
        said = "{" + ", ".join(self.FIELDS) + "}"
        if not isinstance(value, dict) or set(value) - set(self.FIELDS):
            raise NotMeasured(f"`transient` is {said}")
        if value.get("duration_s") is None or value.get("start_c") is None:
            raise NotMeasured("`transient` needs `duration_s`, and `start_c`: the temperature it "
                              "starts at (deg C), or \"steady\" for the steady state of the "
                              "schedule's first factor")
        self.duration = _positive(value["duration_s"], "transient.duration_s")
        start = value["start_c"]
        self.start = ("steady" if isinstance(start, str) and start.strip().lower() == "steady"
                      else _number(start, "transient.start_c"))
        rows = value.get("heat_schedule") or [[0, 1]]
        if not isinstance(rows, list) or not all(isinstance(r, (list, tuple)) and len(r) == 2
                                                 for r in rows):
            raise NotMeasured("`transient.heat_schedule` is [[from s, factor], ...]: the stated "
                              "heat times the factor from that time until the next")
        self.times = [_number(r[0], "transient.heat_schedule") for r in rows]
        self.factors = [_number(r[1], "transient.heat_schedule") for r in rows]
        if self.times[0] != 0 or self.times != sorted(set(self.times)):
            raise NotMeasured("`transient.heat_schedule` starts at 0 s and its times rise")
        self.repeat = (None if value.get("repeat_s") is None
                       else _positive(value["repeat_s"], "transient.repeat_s"))
        if self.repeat is not None and self.repeat <= self.times[-1]:
            raise NotMeasured("`transient.repeat_s` must be after the schedule's last time")
        self.limit = (None if value.get("limit_c") is None
                      else _number(value["limit_c"], "transient.limit_c"))
        ends = self.times + [self.repeat or self.duration]
        spans = [b - a for a, b in zip(ends, ends[1:]) if b > a and a < self.duration]
        self.shortest = min(spans) if len(self.times) > 1 and spans else self.duration
        if value.get("step_s") is not None:
            self.step = _positive(value["step_s"], "transient.step_s")
            self.step_was = "stated"
        else:
            self.step = max(min(self.duration / 200, self.shortest / 10),
                            self.duration / MAX_STEPS)
            self.step_was = "chosen: a 200th of the time, or a tenth of the shortest burst"
        if self.duration / self.step > MAX_STEPS + 1:
            raise NotMeasured(f"{self.duration / self.step:,.0f} steps is more than {MAX_STEPS}: "
                              f"give a larger `step_s` or a shorter `duration_s`")

    def factor(self, t):
        """The factor in force just BEFORE *t*: a step ending at a change ends on the old one."""
        t -= 1e-9 * self.duration
        if self.repeat is not None and t > 0:
            t %= self.repeat
        return self.factors[max(0, bisect.bisect_left(self.times, t) - 1)]

    def warnings(self):
        if self.step > self.shortest / 3:
            return [f"the step ({self.step:.3g} s) is not small against the schedule's shortest "
                    f"stretch ({self.shortest:.3g} s): its peak may be missed, give a smaller "
                    f"`step_s`"]
        return []
