"""`cooling`: how well a finned heat sink, a cold plate or a bare wall is cooled by a moving
or a still fluid, from published correlations: the film coefficient, the pressure drop,
where a fan or pump settles on its curve, how warm the fluid leaves, and which of the
stated sizes cools best (docs/sim/cooling.md).

    cooling(shape, ..., heat_w, inlet_c, flow_m3_h | curve, vary=)

It answers the figure `thermal` cannot: h. It reads no body: the sizes are the caller's, so
a hundred can be compared in a second before one is drawn, and `convection` in the answer
is ready for `thermal` on the part that is.

THE CORRELATIONS, each with its range said in the answer when a case leaves it:
  fins, forced      Teertstra, Yovanovich, Culham, Lemczyk 1999 (parallel plates, h on the
                    inlet temperature); pressure from Muzychka's apparent friction factor
                    and Kays' entrance and exit losses, as in Culham and Muzychka 2001
  fins, natural     Bar-Cohen and Rohsenow 1984 (upright isothermal plates)
  channels          laminar: Shah and London's rectangular-duct friction and Nusselt number,
                    with the entrance by Churchill's blend with Leveque; turbulent: Petukhov
                    and Gnielinski
  plate             laminar and turbulent boundary layer, and Churchill and Chu upright
Fins are given the efficiency of a straight fin with an insulated tip, tanh(mL) / mL.

No FreeCAD here (`tests/test_cooling.py`)."""
from __future__ import annotations

import itertools
import math

from . import fluids, structural
from .stress_inputs import NotMeasured, estimate_words, not_measured, stated

G = 9.80665
ASSUMPTIONS = (
    "steady; the base is one temperature under all of its fins or channels (a small chip on a "
    "wide base is hotter: put `convection` on the drawn part and run `thermal`)",
    "every channel gets the same share of the flow and all of the stated flow goes through them: "
    "nothing slips past the outside (a sink with open air beside or above it gets less)",
    "the fluid's properties are taken at its mean temperature; no radiation",
)
RANK = ("base_c", "resistance_c_w", "fluid_power_w", "pressure_pa", "mass_g")
MAX_CASES = 4000
SHAPES = {
    "fins": ("length_mm", "width_mm", "fin_height_mm", "fin_mm", "gap_mm", "count", "base_mm"),
    "fins_natural": ("length_mm", "width_mm", "fin_height_mm", "fin_mm", "gap_mm", "count",
                     "base_mm"),
    "channels": ("length_mm", "width_mm", "channel_width_mm", "channel_height_mm", "wall_mm",
                 "count", "base_mm"),
    "plate": ("length_mm", "width_mm"),
    "plate_natural": ("length_mm", "width_mm"),
}


# ── the correlations ────────────────────────────────────────────────────────

def _friction_developed(aspect):
    """f Re of a rectangular duct (Fanning, on the hydraulic diameter), short side over long."""
    a = aspect
    return 24 * (1 - 1.3553 * a + 1.9467 * a ** 2 - 1.7012 * a ** 3 + 0.9564 * a ** 4
                 - 0.2537 * a ** 5)


def _nusselt_developed(aspect):
    """Nu of a rectangular duct heated evenly along it, one wall temperature around it."""
    a = aspect
    return 8.235 * (1 - 2.0421 * a + 3.0853 * a ** 2 - 2.4765 * a ** 3 + 1.0578 * a ** 4
                    - 0.1861 * a ** 5)


def duct(width, height, length, velocity, fluid):
    """Flow in a rectangular channel (metres, m/s): {re, h on the local fluid temperature,
    friction pressure}, and the notes it needs."""
    d = 2 * width * height / (width + height)
    aspect = min(width, height) / max(width, height)
    re = velocity * d / fluid.nu
    notes = []

    def laminar(re):
        x = length / (d * re)
        f = math.sqrt((3.44 / math.sqrt(x)) ** 2 + _friction_developed(aspect) ** 2) / re
        graetz = d * re * fluid.prandtl / length
        return f, (_nusselt_developed(aspect) ** 3 + 1.615 ** 3 * graetz) ** (1 / 3)

    def turbulent(re):
        darcy = (0.79 * math.log(re) - 1.64) ** -2
        pr = fluid.prandtl
        nu = (darcy / 8) * (re - 1000) * pr / (1 + 12.7 * math.sqrt(darcy / 8) * (pr ** (2 / 3) - 1))
        return darcy / 4, nu * (1 + (d / length) ** (2 / 3))

    if re <= 2300:
        f, nu = laminar(re)
    elif re >= 4000:
        f, nu = turbulent(re)
    else:
        (fa, na), (fb, nb), t = laminar(2300), turbulent(4000), (re - 2300) / 1700
        f, nu = fa + t * (fb - fa), na + t * (nb - na)
        notes.append("the flow is between laminar and turbulent (Reynolds 2300 to 4000), where no "
                     "correlation is good: the figures are drawn straight between the two")
    if re > 5e6:
        notes.append("the Reynolds number is past 5 million, outside Gnielinski's range")
    return {"re": re, "h": nu * fluid.k / d, "diameter": d,
            "pressure": 4 * f * length / d * fluid.density * velocity ** 2 / 2}, notes


def plate_fins(gap, height, length, velocity, fluid):
    """Forced flow between plate fins (metres): `duct`'s answer, h on the INLET temperature."""
    re_star = velocity * gap / fluid.nu * gap / length
    pr = fluid.prandtl
    developed = re_star * pr / 2
    growing = 0.664 * math.sqrt(re_star) * pr ** (1 / 3) * math.sqrt(1 + 3.65 / math.sqrt(re_star))
    nu = (developed ** -3 + growing ** -3) ** (-1 / 3)
    d = 2 * gap * height / (gap + height)
    re = velocity * d / fluid.nu
    x = length / (d * re)
    f = math.sqrt((3.44 / math.sqrt(x)) ** 2
                  + _friction_developed(min(gap, height) / max(gap, height)) ** 2) / re
    notes = []
    if re > 2300:
        notes.append("the flow between the fins is past laminar (Reynolds above 2300), outside the "
                     "correlation: the real film coefficient and pressure drop are both higher")
    return {"re": re, "h": nu * fluid.k / gap, "diameter": d,
            "pressure": 4 * f * length / d * fluid.density * velocity ** 2 / 2}, notes


def upright_fins(gap, length, rise, fluid):
    """h between upright isothermal plates *length* tall, *rise* above still fluid."""
    ra = (G * fluid.expansion * rise * gap ** 4
          / (fluid.nu * fluid.diffusivity * length))
    nu = (576 / ra ** 2 + 2.873 / math.sqrt(ra)) ** -0.5
    best = 2.714 * gap / ra ** 0.25
    return nu * fluid.k / gap, best


def flat_plate(length, velocity, fluid):
    re, pr = velocity * length / fluid.nu, fluid.prandtl
    if re <= 5e5:
        nu = 0.664 * math.sqrt(re) * pr ** (1 / 3)
    else:
        nu = (0.037 * re ** 0.8 - 871) * pr ** (1 / 3)
    return re, nu * fluid.k / length


def upright_plate(length, rise, fluid):
    ra = G * fluid.expansion * rise * length ** 3 / (fluid.nu * fluid.diffusivity)
    f = (1 + (0.492 / fluid.prandtl) ** (9 / 16))
    nu = (0.68 + 0.670 * ra ** 0.25 / f ** (4 / 9) if ra <= 1e9
          else (0.825 + 0.387 * ra ** (1 / 6) / f ** (8 / 27)) ** 2)
    return ra, nu * fluid.k / length


def fin_efficiency(h, k, thickness, height):
    ml = math.sqrt(2 * h / (k * thickness)) * height
    return math.tanh(ml) / ml if ml > 1e-9 else 1.0


# ── the fan or pump ─────────────────────────────────────────────────────────

class Curve:
    """A fan's or pump's stated curve: `points` [[m3/h, Pa], ...], `parallel` or `series` of them."""

    def __init__(self, spec, source):
        keys = {"points", "parallel", "series", "source", "efficiency"}
        points = spec.get("points") if isinstance(spec, dict) and not set(spec) - keys else None
        try:
            points = [(structural.number(q, "curve.points", nonneg=True),
                       structural.number(p, "curve.points", nonneg=True)) for q, p in points]
        except (TypeError, ValueError):
            points = []
        if len(points) < 2:
            raise NotMeasured("`curve` is {points: [[m3/h, Pa], ...] from the datasheet, source, "
                              "parallel?, series?, efficiency?}")
        points.sort()
        if any(b[0] <= a[0] or b[1] > a[1] for a, b in zip(points, points[1:])):
            raise NotMeasured("`curve.points` must fall: more flow, less pressure (leave out a "
                              "stall dip)")
        self.parallel = int(structural.number(spec.get("parallel", 1), "curve.parallel", positive=True))
        self.series = int(structural.number(spec.get("series", 1), "curve.series", positive=True))
        self.points = [(q * self.parallel, p * self.series) for q, p in points]
        self.figure = stated(points[-1][0], spec.get("source") or source, "curve.points", "m3/h")
        self.efficiency = (None if spec.get("efficiency") is None else
                           stated(spec["efficiency"], spec.get("source") or source,
                                  "curve.efficiency", "0 to 1"))

    def pressure(self, q):
        pts = self.points
        if q <= pts[0][0]:
            return pts[0][1]
        for (qa, pa), (qb, pb) in zip(pts, pts[1:]):
            if q <= qb:
                return pa + (pb - pa) * (q - qa) / (qb - qa)
        return -math.inf

    def settle(self, resists):
        """The flow (m3/h) at which *resists*(flow) in Pa is what the curve gives."""
        lo, hi = self.points[0][0], self.points[-1][0]
        lo = max(lo, hi * 1e-4)
        if self.pressure(hi) >= resists(hi):
            return hi, "the curve's last point: the system asks for less pressure than it ends at"
        if self.pressure(lo) < resists(lo):
            return None, ("the system resists more than the curve gives at its lowest flow: "
                          "nothing moves through it as stated")
        for _ in range(80):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if self.pressure(mid) > resists(mid) else (lo, mid)
        return lo, None


# ── one case ────────────────────────────────────────────────────────────────

def _layout(shape, s):
    """(count, gap or None) that fits the width: from `count` or the gap, the other follows."""
    if shape.startswith("plate"):
        return 1, None
    if shape == "channels":
        w, wall = s["channel_width_mm"], s["wall_mm"]
        n = int(s["count"]) if s.get("count") else int((s["width_mm"] - wall) / (w + wall) + 1e-9)
        if n < 1 or n * (w + wall) + wall > s["width_mm"] + 1e-6:
            raise NotMeasured(f"{n or 'no'} channel(s) of {w:g} mm between {wall:g} mm walls do not "
                              f"fit in {s['width_mm']:g} mm")
        return n, w
    fin = s["fin_mm"]
    if s.get("count"):
        n = int(s["count"])
        gap = (s["width_mm"] - n * fin) / (n - 1) if n > 1 else 0
    else:
        n = int((s["width_mm"] + s["gap_mm"]) / (fin + s["gap_mm"]) + 1e-9)
        gap = (s["width_mm"] - n * fin) / (n - 1) if n > 1 else 0
    if n < 2 or gap <= 0:
        raise NotMeasured(f"{n} fin(s) of {fin:g} mm do not leave a gap in {s['width_mm']:g} mm")
    return n, gap


def solve(shape, s, q_w, inlet, fluid_of, k, flow=None, curve=None, extra=None, rise=None):
    """One size solved. *flow* m3/h; *extra*(flow) Pa of the rest of the system; *rise*: the
    stated rise of the base when there is no heat."""
    n, gap = _layout(shape, s)
    length, width = s["length_mm"] / 1000, s["width_mm"] / 1000
    row = {key: s[key] for key in SHAPES[shape] if s.get(key) is not None}
    notes = []
    if gap is not None and shape != "channels":
        row.update(count=n, gap_mm=round(gap, 4))
    elif shape == "channels":
        row["count"] = n
    base = 0.0
    if s.get("base_mm"):
        base = s["base_mm"] / 1000 / (k * length * width)
    natural = shape.endswith("natural")
    if natural:
        return _natural(shape, s, row, n, gap, q_w, inlet, fluid_of, k, base, notes)

    if shape == "plate":
        fluid = fluid_of(inlet)
        speed = s["speed_m_s"]
        re, h = flat_plate(length, speed, fluid)
        row.update(h_w_m2k=h, speed_m_s=speed, reynolds=re, resistance_c_w=1 / (h * length * width),
                   base_c=inlet + q_w / (h * length * width), outlet_c=None, pressure_pa=0.0)
        return row, notes, fluid
    if shape == "fins":
        open_area = (n - 1) * gap / 1000 * s["fin_height_mm"] / 1000
        front = width * s["fin_height_mm"] / 1000
        channels = n - 1
    else:
        open_area = n * gap / 1000 * s["channel_height_mm"] / 1000
        front = width * (s["channel_height_mm"] + 2 * (s.get("base_mm") or 0)) / 1000
        channels = n
    sigma = min(open_area / front, 1.0)
    losses = 0.42 * (1 - sigma ** 2) + (1 - sigma ** 2) ** 2
    tall = s["fin_height_mm" if shape == "fins" else "channel_height_mm"] / 1000

    def through(q, fluid):
        v = q / 3600 / open_area
        got, said = (plate_fins if shape == "fins" else duct)(gap / 1000, tall, length, v, fluid)
        got["ends"] = losses * fluid.density * v ** 2 / 2
        return v, got, said

    fluid, q, end_note = fluid_of(inlet), flow, None
    for _ in range(25):                                 # the properties at the mean temperature
        if curve is not None:
            def resists(x, fluid=fluid):
                got = through(x, fluid)[1]
                return got["pressure"] + got["ends"] + extra(x)
            q, end_note = curve.settle(resists)
            if q is None:
                raise NotMeasured(end_note)
        capacity = fluid.density * q / 3600 * fluid.cp
        mean = inlet + q_w / capacity / 2
        again = fluid_of(mean)
        if abs(again.at_c - fluid.at_c) < 1e-3:
            break
        fluid = again
    if end_note:
        notes.append("the operating point is " + end_note)
    v, got, said = through(q, fluid)
    notes += said
    h = got["h"]
    if shape == "fins":
        eta = fin_efficiency(h, k, s["fin_mm"] / 1000, tall)
        area = (n - 1) * gap / 1000 * length + eta * 2 * (n - 1) * tall * length
        film = 1 / (h * area)                           # h is on the inlet temperature
    else:
        # heated through the base: the walls between channels are its fins, tip at the lid
        eta = fin_efficiency(h, k, s["wall_mm"] / 1000, tall)
        area = n * gap / 1000 * length + eta * 2 * n * tall * length
        # one base temperature along the flow: effectiveness on the inlet temperature
        ntu = h * area / capacity
        film = 1 / (capacity * -math.expm1(-ntu))
    total = got["pressure"] + got["ends"]
    system = extra(q)
    if v > 0.3 * 343 and fluid.name == "air":
        notes.append("the air is past a third of the speed of sound, where its density is no longer "
                     "constant: the figures do not hold")
    row.update(h_w_m2k=h, fin_efficiency=eta, reynolds=got["re"], speed_m_s=v, flow_m3_h=q,
               pressure_pa=total, system_pressure_pa=total + system,
               fluid_power_w=(total + system) * q / 3600, outlet_c=inlet + q_w / capacity,
               resistance_c_w=film + base, base_c=inlet + q_w * (film + base),
               h_is_on="the inlet temperature" if shape == "fins" else "the local fluid temperature",
               channels=channels)
    if curve is not None and curve.efficiency:
        row["electrical_power_w"] = row["fluid_power_w"] / curve.efficiency[0]
    return row, notes, fluid


def _natural(shape, s, row, n, gap, q_w, inlet, fluid_of, k, base, notes):
    length, width = s["length_mm"] / 1000, s["width_mm"] / 1000

    def at(rise):
        fluid = fluid_of(inlet + rise / 2)
        if fluid.expansion <= 0:
            raise NotMeasured("natural convection needs the fluid's `expansion_per_k`")
        if shape == "plate_natural":
            ra, h = upright_plate(length, rise, fluid)
            return fluid, h, 1.0, h * length * width, {"rayleigh": ra}
        h, best = upright_fins(gap / 1000, length, rise, fluid)
        eta = fin_efficiency(h, k, s["fin_mm"] / 1000, s["fin_height_mm"] / 1000)
        area = ((n - 1) * gap / 1000 + eta * 2 * (n - 1) * s["fin_height_mm"] / 1000) * length
        return fluid, h, eta, h * area, {"best_gap_mm": best * 1000}

    lo, hi = 1e-4, 1.0
    top = {"air": 250.0, "water": 60.0}.get(fluid_of(inlet).name, 1000.0)
    while at(hi)[3] * hi < q_w:
        lo, hi = hi, hi * 1.6
        if hi > top:
            raise NotMeasured(f"{q_w:g} W would take it more than {top:g} C above the fluid: it "
                              f"cannot be cooled this way")
    for _ in range(70):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if at(mid)[3] * mid < q_w else (lo, mid)
    fluid, h, eta, _, more = at(hi)
    row.update(h_w_m2k=h, fin_efficiency=eta, resistance_c_w=hi / q_w + base,
               base_c=inlet + hi + q_w * base, pressure_pa=0.0, **more)
    if shape == "plate_natural":
        row.pop("fin_efficiency")
    return row, notes, fluid


# ── the query ───────────────────────────────────────────────────────────────

def cooling(shape=None, heat_w=None, inlet_c=None, fluid=None, k_w_mk=None, k_source=None,
            flow_m3_h=None, flow_source=None, speed_m_s=None, curve=None, system=None, vary=None,
            rank_by="base_c", max_pressure_pa=None, max_base_c=None, density_g_cm3=None,
            source=None, top=10, length_mm=None, width_mm=None, fin_height_mm=None, fin_mm=None,
            gap_mm=None, count=None, base_mm=None, channel_width_mm=None, channel_height_mm=None,
            wall_mm=None):
    """See the module's own words and docs/sim/cooling.md."""
    sizes = {k: v for k, v in (
        ("length_mm", length_mm), ("width_mm", width_mm), ("fin_height_mm", fin_height_mm),
        ("fin_mm", fin_mm), ("gap_mm", gap_mm), ("count", count), ("base_mm", base_mm),
        ("channel_width_mm", channel_width_mm), ("channel_height_mm", channel_height_mm),
        ("wall_mm", wall_mm)) if v is not None}
    try:
        return _cooling(shape, heat_w, inlet_c, fluid, k_w_mk, k_source, flow_m3_h, flow_source,
                        speed_m_s, curve, system, vary, rank_by, max_pressure_pa, max_base_c,
                        density_g_cm3, source, top, sizes)
    except NotMeasured as exc:
        return {**not_measured(exc.args[0]), "assumptions": list(ASSUMPTIONS)}
    except ValueError as exc:
        return {**not_measured(str(exc)), "assumptions": list(ASSUMPTIONS)}


def _system(spec, source):
    """The rest of the system's resistance: {pressure_pa, at_flow_m3_h}, growing as the square."""
    if spec is None:
        return (lambda q: 0.0), {}
    if not isinstance(spec, dict) or set(spec) - {"pressure_pa", "at_flow_m3_h", "source"}:
        raise NotMeasured("`system` is {pressure_pa, at_flow_m3_h, source}: what the rest of the "
                          "path (filters, grilles, hoses) resists at one flow")
    src = spec.get("source") or source
    p = stated(spec.get("pressure_pa"), src, "system.pressure_pa", "Pa")
    q = stated(spec.get("at_flow_m3_h"), src, "system.at_flow_m3_h", "m3/h")
    return (lambda x: p[0] * (x / q[0]) ** 2), {"system.pressure_pa": p, "system.at_flow_m3_h": q}


def _cooling(shape, heat_w, inlet_c, fluid, k_w_mk, k_source, flow, flow_source, speed, curve,
             system, vary, rank_by, max_pressure, max_base, density, source, top, sizes):
    if shape not in SHAPES:
        raise NotMeasured(f"`shape` is one of {', '.join(SHAPES)}")
    known = set(SHAPES[shape]) | ({"speed_m_s"} if shape == "plate" else set())
    wrong = sorted(set(sizes) - known)
    if wrong:
        raise NotMeasured(f"`{wrong[0]}` is not a size of {shape!r}: it takes "
                          f"{', '.join(SHAPES[shape])}")
    if heat_w is None or inlet_c is None:
        raise NotMeasured("`heat_w` (W) and `inlet_c` (deg C, the fluid as it arrives) are needed")
    q_w = structural.number(heat_w, "heat_w", positive=True)
    inlet = structural.number(inlet_c, "inlet_c")
    figures = {}
    finned = not shape.startswith("plate")
    k = None
    if finned:
        figures["k_w_mk"] = stated(k_w_mk, k_source or source, "k_w_mk", "W/(m K)")
        k = figures["k_w_mk"][0]
    rho = None
    if density is not None:
        figures["density_g_cm3"] = stated(density, source, "density_g_cm3", "g/cm3")
        rho = figures["density_g_cm3"][0]
    values = {}
    if speed is not None and shape == "plate":
        sizes["speed_m_s"] = speed
    if vary is not None and not isinstance(vary, dict):
        raise NotMeasured("`vary` is {size: [values]}")
    for key, value in {**sizes, **(vary or {})}.items():
        if key not in known:
            raise NotMeasured(f"`vary` names {key!r}, which is not a size of {shape!r}: "
                              f"{', '.join(sorted(known))}")
        rows = value if isinstance(value, (list, tuple)) else [value]
        values[key] = [structural.number(v, key, positive=True) for v in rows]
    # one of the gap and the count decides the other
    either = {"fins": ("gap_mm", "count"), "fins_natural": ("gap_mm", "count")}.get(shape, ())
    optional = {"base_mm", *either} | ({"count"} if shape == "channels" else set())
    missing = [s for s in sorted(known - optional) if s not in values]
    if either and not any(e in values for e in either):
        missing.append("gap_mm (or count)")
    if missing:
        raise NotMeasured(f"{shape!r} needs {', '.join(missing)}")
    if either and all(e in values for e in either):
        raise NotMeasured("give `gap_mm` or `count`: with the width and the fin, one is the other")
    extra, more = _system(system, source)
    figures.update(more)
    fan = None
    if finned and not shape.endswith("natural"):
        if (flow is None) == (curve is None):
            raise NotMeasured("give `flow_m3_h`, or the fan's or pump's `curve`: one of them")
        if curve is not None:
            fan = Curve(curve, source)
            figures["curve.points"] = fan.figure
            if fan.efficiency:
                figures["curve.efficiency"] = fan.efficiency
        else:
            figures["flow_m3_h"] = stated(flow, flow_source or source, "flow_m3_h", "m3/h")
            flow = figures["flow_m3_h"][0]
    if rank_by not in RANK:
        raise NotMeasured(f"`rank_by` is one of {', '.join(RANK)}")
    if rank_by == "mass_g" and (rho is None or not finned):
        raise NotMeasured("`rank_by` mass_g needs fins or channels and `density_g_cm3`")

    def fluid_of(t):
        return fluids.fluid(fluid, t, source)

    figures.update(fluid_of(inlet).figures)
    cases = math.prod(len(v) for v in values.values())
    if cases > MAX_CASES:
        raise NotMeasured(f"`vary` asks for {cases:,} sizes; at most {MAX_CASES:,}")
    rows, dropped = [], {}
    for combo in itertools.product(*values.values()):
        s = dict(zip(values, combo))
        try:
            row, notes, used = solve(shape, s, q_w, inlet, fluid_of, k, flow, fan, extra)
        except NotMeasured as exc:
            dropped.setdefault(str(exc), 0)
            dropped[str(exc)] += 1
            continue
        if rho is not None and finned:
            row["mass_g"] = _mass(shape, s, row, rho)
        why = []
        if max_pressure is not None and row["pressure_pa"] > float(max_pressure):
            why.append(f"over {float(max_pressure):g} Pa")
        if max_base is not None and row["base_c"] > float(max_base):
            why.append(f"over {float(max_base):g} C")
        rows.append((row, notes, used, why, s))
    if not rows:
        raise NotMeasured("; ".join(f"{why} ({n} size(s))" for why, n in dropped.items()))
    rows.sort(key=lambda r: (bool(r[3]), r[0][rank_by]))
    best, notes, used, why, asked = rows[0]
    names, said = estimate_words(figures)
    out = {"measured": True, "status": "MEASURED", "shape": shape,
           **{key: _tidy(v) for key, v in best.items()},
           "fluid": used.answer(), "cases": cases, "warnings": list(notes),
           "inputs": {key: {"value": f[0], "source": f[2]} for key, f in figures.items()},
           "estimates": names, "assumptions": list(ASSUMPTIONS) + ([said] if said else [])}
    out["assumptions"].append(
        "published correlations, each good to about 10 to 25 % on the shapes it was fitted to; "
        "nothing here was compared with a measurement of your part")
    out["convection"] = {"h_w_m2k": _tidy(best["h_w_m2k"]), "h_source": f"calculated: `cooling` {shape}",
                         "ambient_c": inlet}
    if shape == "channels":
        out["convection"] = None
        out["stream"] = {"h_w_m2k": _tidy(best["h_w_m2k"]), "h_source": "calculated: `cooling` channels",
                         "inlet_c": inlet, "flow_m3_h": _tidy(best["flow_m3_h"]),
                         "flow_source": "calculated: `cooling`"}
    if why:
        out["warnings"].insert(0, f"no size meets the limits: the best is {' and '.join(why)}")
    out["meets_limits"] = not why
    if cases > 1:
        shown = [_short(r, shape, values, w) for r, _, _, w, _ in rows[:max(1, int(top))]]
        out["ranked"], out["ranked_by"] = shown, rank_by
        out["within_limits"] = sum(not r[3] for r in rows)
        if dropped:
            out["not_solved"] = [{"why": w, "sizes": n} for w, n in dropped.items()]
        ends = [key for key, v in values.items() if len(v) > 2 and asked[key] in (min(v), max(v))]
        if ends:
            out["warnings"].append(f"the best size sits at the end of the values given for "
                                   f"{', '.join(ends)}: the true best may lie past it")
    size = ", ".join(f"{key} {best[key]:g}" for key in SHAPES[shape] if best.get(key) is not None)
    out["summary"] = (
        (f"best of {cases} sizes by {rank_by}: " if cases > 1 else "") + f"{size}: base "
        f"{best['base_c']:.1f} C ({best['resistance_c_w']:.4g} C/W), h {best['h_w_m2k']:.4g} W/(m2 K)"
        + (f", {best['flow_m3_h']:.4g} m3/h at {best['pressure_pa']:.4g} Pa, fluid leaves at "
           f"{best['outlet_c']:.1f} C" if best.get("flow_m3_h") else "")
        + ("; NO SIZE MEETS THE LIMITS" if why else "")
        + (f"; resting on the caller's own estimate of {', '.join(names)}" if names else ""))
    return out


def _tidy(v):
    return float(f"{v:.6g}") if isinstance(v, float) else v


def _short(row, shape, values, why):
    keys = [k for k in (*values, "count", "gap_mm", "base_c", "resistance_c_w", "h_w_m2k",
                        "flow_m3_h", "pressure_pa", "fluid_power_w", "mass_g") if row.get(k) is not None]
    out = {k: _tidy(row[k]) for k in dict.fromkeys(keys)}
    if why:
        out["fails"] = why
    return out


def _mass(shape, s, row, rho):
    base = (s.get("base_mm") or 0) * s["length_mm"] * s["width_mm"]
    if shape == "channels":
        solid = s["length_mm"] * s["channel_height_mm"] * (
            s["width_mm"] - row["count"] * s["channel_width_mm"])
        base *= 2                                       # and a lid as thick as the base
    else:
        solid = row["count"] * s["fin_mm"] * s["fin_height_mm"] * s["length_mm"]
    return (base + solid) * rho / 1000
