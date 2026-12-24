"""What air and water are, at a temperature: density, viscosity, conductivity and heat
capacity, for `cooling`, `flow` and `thermal`'s streams (docs/sim/cooling.md).

These are properties of two standard substances, not ratings of a part, so they are kept
here and every answer that uses them says which and where from. Any of the four, or a
whole other coolant, may be stated instead with a source.

AIR: an ideal gas (R 287.05 J/(kg K)) at the stated pressure; viscosity and conductivity by
Sutherland's law with the constants of White, Viscous Fluid Flow (mu 1.716e-5 Pa s, S 111 K;
k 0.0241 W/(m K), S 194 K, both at 273 K); cp 1006 J/(kg K). WATER: liquid at one
atmosphere, linear between the rows of a table of handbook values.

No FreeCAD here."""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import structural
from .stress_inputs import NotMeasured, stated

ATMOSPHERE = 101325.0
#: deg C, kg/m3, Pa s, W/(m K), J/(kg K)
WATER = ((0.01, 999.8, 1.792e-3, 0.561, 4220.0), (10, 999.7, 1.307e-3, 0.580, 4195.0),
         (20, 998.2, 1.002e-3, 0.598, 4182.0), (30, 995.6, 7.98e-4, 0.615, 4178.0),
         (40, 992.2, 6.53e-4, 0.631, 4179.0), (50, 988.0, 5.47e-4, 0.644, 4181.0),
         (60, 983.2, 4.67e-4, 0.654, 4185.0), (70, 977.8, 4.04e-4, 0.663, 4190.0),
         (80, 971.8, 3.55e-4, 0.670, 4197.0), (90, 965.3, 3.15e-4, 0.675, 4205.0))
AIR_RANGE = (-50.0, 300.0)
FIELDS = ("density_kg_m3", "viscosity_pa_s", "conductivity_w_mk", "cp_j_kgk")
_KEYS = ("name", "pressure_pa", "source", "expansion_per_k", "vapour_pa", "sound_m_s", *FIELDS)
#: ln(p / pc) = Tc / T * sum of a (1 - T / Tc) ^ n: W. Wagner and A. Pruss, J. Phys. Chem. Ref.
#: Data 22 (1993) 783, the IAPWS equation for water's saturation line. Its own table gives
#: 611.657 Pa at 273.16 K and 0.101325 MPa at 373.1243 K, and both come back.
WATER_CRITICAL = (647.096, 22.064e6)                    # K, Pa
WATER_VAPOUR = ((-7.85951783, 1.0), (1.84408259, 1.5), (-11.7866497, 3.0), (22.6807411, 3.5),
                (-15.9618719, 4.0), (1.80122502, 7.5))


@dataclass
class Fluid:
    name: str
    density: float          # kg/m3
    viscosity: float        # Pa s
    k: float                # W/(m K)
    cp: float               # J/(kg K)
    expansion: float        # 1/K
    at_c: float
    words: str
    figures: dict           # {name: (number, tag, text)} the caller stated
    vapour_pa: float = None  # the pressure it boils at, at `at_c`; None: not known
    sound: float = None     # m/s; None: not known

    @property
    def nu(self):
        return self.viscosity / self.density

    @property
    def prandtl(self):
        return self.viscosity * self.cp / self.k

    @property
    def diffusivity(self):
        return self.k / (self.density * self.cp)

    def answer(self):
        return {"name": self.name, "at_c": round(self.at_c, 2), "density_kg_m3": round(self.density, 4),
                "viscosity_pa_s": float(f"{self.viscosity:.5g}"),
                "conductivity_w_mk": round(self.k, 5), "cp_j_kgk": round(self.cp, 1),
                "prandtl": round(self.prandtl, 4), "from": self.words}


def _air(t, pressure):
    if not AIR_RANGE[0] <= t <= AIR_RANGE[1]:
        raise NotMeasured(f"air at {t:.4g} C is outside {AIR_RANGE[0]:g} to {AIR_RANGE[1]:g} C, "
                          f"where its properties are kept: state them in `fluid`")
    k = t + 273.15
    x = k / 273.0
    return (pressure / (287.05 * k), 1.716e-5 * x ** 1.5 * (273 + 111) / (k + 111),
            0.0241 * x ** 1.5 * (273 + 194) / (k + 194), 1006.0, 1.0 / k)


def _water(t):
    if not WATER[0][0] <= t <= WATER[-1][0]:
        raise NotMeasured(f"water at {t:.4g} C is outside 0 to 90 C, where its properties are "
                          f"kept: state them in `fluid`")
    i = max(1, next(n for n, row in enumerate(WATER) if t <= row[0]))
    a, b = WATER[i - 1], WATER[i]
    f = (t - a[0]) / (b[0] - a[0])
    row = [u + f * (v - u) for u, v in zip(a[1:], b[1:])]
    return (*row, -(b[1] - a[1]) / (b[0] - a[0]) / row[0])


def water_vapour_pa(t):
    """The absolute pressure under which water at *t* deg C boils."""
    k = t + 273.15
    if not 273.15 <= k < WATER_CRITICAL[0]:
        raise NotMeasured(f"water at {t:.4g} C has no vapour pressure here: 0 C to "
                          f"{WATER_CRITICAL[0] - 273.15:.0f} C")
    left = 1 - k / WATER_CRITICAL[0]
    return WATER_CRITICAL[1] * math.exp(WATER_CRITICAL[0] / k * sum(a * left ** n for a, n in WATER_VAPOUR))


def fluid(spec, at_c, source=None, needs=FIELDS):
    """The `Fluid` of *spec*: "air" (the default), "water", or {name, pressure_pa, and any of
    `FIELDS` with a `source`}. One that is neither needs all of *needs*; `vapour_pa` and
    `sound_m_s` may be stated of any."""
    if spec is None:
        spec = "air"
    if isinstance(spec, str):
        spec = {"name": spec}
    if not isinstance(spec, dict) or set(spec) - set(_KEYS):
        raise NotMeasured("`fluid` is \"air\", \"water\" or {" + ", ".join(_KEYS) + "}")
    name = str(spec.get("name") or "air").strip().lower()
    figures = {}
    for key in FIELDS:
        if spec.get(key) is not None:
            figures[f"fluid.{key}"] = stated(spec[key], spec.get("source") or source,
                                             f"fluid.{key}", "SI units")
    expansion = 0.0
    if name == "air":
        pressure = spec.get("pressure_pa")
        try:
            pressure = (ATMOSPHERE if pressure is None
                        else structural.number(pressure, "fluid.pressure_pa", positive=True))
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        *base, expansion = _air(at_c, pressure)
        words = (f"dry air at {at_c:.4g} C and {pressure:g} Pa (ideal gas; Sutherland's law, "
                 f"White's constants)")
    elif name == "water":
        *base, expansion = _water(at_c)
        words = f"water at {at_c:.4g} C (handbook values)"
    else:
        missing = [k for k in needs if f"fluid.{k}" not in figures]
        if missing:
            raise NotMeasured(f"only air and water are kept: `fluid` {name!r} needs "
                              f"{', '.join(missing)}, with a `source`")
        base, words = [0.0] * 4, f"{name}, as stated"
    values = [figures.get(f"fluid.{k}", (b,))[0] for k, b in zip(FIELDS, base)]
    if figures and name in ("air", "water"):
        words += ", but " + ", ".join(k.split(".")[1] for k in figures) + " as stated"
    if spec.get("expansion_per_k") is not None:
        figures["fluid.expansion_per_k"] = stated(spec["expansion_per_k"],
                                                  spec.get("source") or source,
                                                  "fluid.expansion_per_k", "1/K")
        expansion = figures["fluid.expansion_per_k"][0]
    more = {"vapour_pa": water_vapour_pa(at_c) if name == "water" else None,
            "sound_m_s": math.sqrt(1.4 * 287.05 * (at_c + 273.15)) if name == "air" else None}
    for key, unit in (("vapour_pa", "Pa, absolute"), ("sound_m_s", "m/s")):
        if spec.get(key) is not None:
            figures[f"fluid.{key}"] = stated(spec[key], spec.get("source") or source, f"fluid.{key}", unit)
            more[key] = figures[f"fluid.{key}"][0]
    return Fluid(name, *values, expansion, at_c, words, figures, more["vapour_pa"], more["sound_m_s"])
