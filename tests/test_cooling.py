"""`cooling.py` and `fluids.py` with no FreeCAD: each correlation at a value a handbook or a
hand calculation gives, the fan's operating point, and the sweep (docs/sim/cooling.md)."""
import math

from _harness import check, report, section

from _tet_box import kernel_module

c, fluids = kernel_module("cooling"), kernel_module("fluids")
SRC = "datasheet: the test's own"


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


section("what air and water are")
air, water = fluids.fluid("air", 26.85), fluids.fluid("water", 25)
check("air at 300 K: 1.177 kg/m3, 1.85e-5 Pa s, 0.026 W/(m K), Prandtl 0.71", near(
    air.density, 1.177, 0.002) and near(air.viscosity, 1.85e-5, 0.006) and near(air.k, 0.0262, 0.01)
    and near(air.prandtl, 0.71, 0.02), air)
check("water at 25 C: 997 kg/m3, 0.89e-3 Pa s, Prandtl 6.1", near(water.density, 997, 0.001)
      and near(water.viscosity, 0.89e-3, 0.015) and near(water.prandtl, 6.13, 0.03), water)
for spec, words in (({"name": "glycol", "density_kg_m3": 1050}, "needs viscosity_pa_s"),
                    ("water", "outside 0 to 90"), ({"nme": "air"}, "`fluid` is")):
    try:
        fluids.fluid(spec, 120)
        said = ""
    except Exception as exc:
        said = str(exc)
    check(f"  ...{spec} is asked for what is missing", words in said, said)

section("ducts and plates against the handbooks")
check("friction f Re: 24 between plates, 14.23 in a square; Nusselt 8.235 and 3.61", near(
    c._friction_developed(0), 24, 1e-6) and near(c._friction_developed(1), 14.23, 0.002)
    and near(c._nusselt_developed(0), 8.235, 1e-6) and near(c._nusselt_developed(1), 3.61, 0.005))
got, _ = c.duct(0.002, 0.2, 10, 0.5, air)
check("a long wide slit is Poiseuille's: 12 mu V L / gap^2", near(
    got["pressure"], 12 * air.viscosity * 0.5 * 10 / 0.002 ** 2, 0.02), got)
got, _ = c.duct(0.02, 0.02, 2.0, 1e4 * air.nu / 0.02, air)
check("turbulent at Reynolds 10,000: Blasius' 0.316 Re^-1/4 and Dittus and Boelter's Nusselt, "
      "to 8 %", near(4 * got["pressure"] * 0.02 / 2 / (air.density * (1e4 * air.nu / 0.02) ** 2 / 2) / 4,
                     0.0316, 0.03) and near(got["h"] * 0.02 / air.k, 0.023 * 1e4 ** 0.8
                                            * air.prandtl ** 0.4, 0.08), got)
_, notes = c.duct(0.02, 0.02, 2.0, 3000 * air.nu / 0.02, air)
check("between laminar and turbulent it says no correlation is good", "Reynolds 2300" in notes[0])
got, _ = c.plate_fins(0.001, 0.03, 0.5, 0.2, air)
v = air.density * 0.2 * 0.001 * air.cp / 2          # one side of a gap, per metre of height
check("long tight fins give the air all it can take: h L = m cp / 2 a side", near(
    got["h"] * 0.5, v, 0.01), (got["h"] * 0.5, v))
re, h = c.flat_plate(0.1, 5, air)
check("a 100 mm plate at 5 m/s: Reynolds 32,000, h 27", near(re, 31800, 0.02) and near(h, 27.5, 0.03),
      (re, h))
ra, h = c.upright_plate(0.2, 40, fluids.fluid("air", 45))
check("a 200 mm wall 40 C above still air: h about 5", 4.4 < h < 5.6, (ra, h))

section("a sink with a stated flow")
SINK = dict(shape="fins", heat_w=100, inlet_c=25, k_w_mk=200, k_source=SRC, length_mm=100, width_mm=100,
            fin_height_mm=40, fin_mm=1, gap_mm=2, base_mm=5)
m = c.cooling(flow_m3_h=50, flow_source=SRC, **SINK)
capacity = m["fluid"]["density_kg_m3"] * 50 / 3600 * m["fluid"]["cp_j_kgk"]
check("the air leaves warmer by Q / (m cp)", near(m["outlet_c"] - 25, 100 / capacity, 1e-3), m["summary"])
check("  ...the base is Q (R film + R base) above the inlet", near(
    m["base_c"] - 25, 100 * m["resistance_c_w"], 1e-4) and m["estimates"] == [])
check("  ...and the fins fill the width", near(m["count"] * 1 + (m["count"] - 1) * m["gap_mm"], 100, 1e-4))
check("the answer hands `thermal` its convection", m["convection"]["ambient_c"] == 25
      and m["convection"]["h_w_m2k"] == m["h_w_m2k"])
short = c.cooling(flow_m3_h=50, flow_source=SRC, **{**SINK, "k_w_mk": 5})
check("a poor conductor's fins are worth less", short["fin_efficiency"] < 0.4 < m["fin_efficiency"]
      and short["base_c"] > m["base_c"] + 10, (short["fin_efficiency"], m["fin_efficiency"]))

section("the fan settles where its curve crosses what the fins resist")
FAN = {"points": [[0, 60], [50, 40], [100, 0]], "source": SRC}
m = c.cooling(curve=FAN, **SINK)
q = m["flow_m3_h"]
curve = 40 + (60 - 40) * (50 - q) / 50 if q < 50 else 40 * (100 - q) / 50
check("the flow is on the curve at the sink's own pressure", near(curve, m["pressure_pa"], 1e-3),
      (q, curve, m["pressure_pa"]))
two = c.cooling(curve={**FAN, "series": 2}, **SINK)
clogged = c.cooling(curve=FAN, system={"pressure_pa": 30, "at_flow_m3_h": 50, "source": SRC}, **SINK)
check("two in series push more; a filter in the way, less", two["flow_m3_h"] > q > clogged["flow_m3_h"]
      and near(clogged["system_pressure_pa"] - clogged["pressure_pa"],
               30 * (clogged["flow_m3_h"] / 50) ** 2, 1e-3), (two["flow_m3_h"], q, clogged["flow_m3_h"]))
bad = c.cooling(curve={"points": [[0, 10], [50, 40]]}, **SINK)
check("a curve that rises is asked about", not bad["measured"] and "must fall" in bad["summary"])

section("the sweep finds the size, and the trap in it")
BARE = {k: v for k, v in SINK.items() if k not in ("gap_mm",)}
gaps = [0.4, 0.6, 0.8, 1, 1.25, 1.5, 2, 3, 4, 6, 8]
m = c.cooling(curve=FAN, vary={"gap_mm": gaps}, top=20, **BARE)
fixed = c.cooling(flow_m3_h=50, flow_source=SRC, vary={"gap_mm": gaps}, top=20, **BARE)
check("with a real fan the best gap is neither the tightest nor the widest", 0.4 < m["gap_mm"] < 8
      and not any("end of the values" in w for w in m["warnings"]), m["summary"])
check("with the flow merely stated, the tightest always wins: said to sit at the end",
      fixed["gap_mm"] < 0.45 and any("end of the values" in w for w in fixed["warnings"]),
      fixed["summary"])
check("the list is in order", [r["base_c"] for r in m["ranked"]] == sorted(r["base_c"] for r in m["ranked"])
      and len(m["ranked"]) == len(gaps))
light = c.cooling(curve=FAN, vary={"gap_mm": gaps, "fin_mm": [0.3, 0.5, 1]}, density_g_cm3=2.7,
                  source=SRC, rank_by="mass_g", max_base_c=m["base_c"] + 5,
                  **{k: v for k, v in BARE.items() if k != "fin_mm"})
check("the lightest that stays under a limit is under it", light["base_c"] <= m["base_c"] + 5
      and light["meets_limits"] and 0 < light["within_limits"] < 33, light["summary"])
none = c.cooling(curve=FAN, vary={"gap_mm": gaps}, max_base_c=26, **BARE)
check("no size that meets the limit is said first", not none["meets_limits"]
      and "no size meets" in none["warnings"][0], none["warnings"])

section("still air")
STILL = dict(shape="fins_natural", heat_w=20, inlet_c=25, k_w_mk=200, k_source=SRC, length_mm=150,
             width_mm=100, fin_height_mm=30, fin_mm=1.5, base_mm=4)
m = c.cooling(vary={"gap_mm": [2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20]}, **STILL)
check("the best gap found is the one Bar-Cohen and Rohsenow's formula gives (7 to 9 mm here)",
      6 <= m["gap_mm"] <= 10.5 and near(m["gap_mm"], m["best_gap_mm"], 0.3),
      (m["gap_mm"], m["best_gap_mm"]))
warm = c.cooling(gap_mm=8, **{**STILL, "heat_w": 40})
cool = c.cooling(gap_mm=8, **STILL)
check("twice the heat is less than twice the rise: h grows with it",
      1.5 < (warm["base_c"] - 25) / (cool["base_c"] - 25) < 1.9, (warm["base_c"], cool["base_c"]))

section("a cold plate")
PLATE = dict(shape="channels", heat_w=500, inlet_c=30, fluid="water", k_w_mk=390, k_source=SRC, length_mm=60,
             width_mm=60, channel_width_mm=0.5, channel_height_mm=3, wall_mm=0.5, base_mm=2)
m = c.cooling(flow_m3_h=0.06, flow_source=SRC, **PLATE)
check("1 l/min of water carries 500 W with 7.2 C of rise", near(m["outlet_c"] - 30, 7.2, 0.01)
      and 59 == m["count"] and m["stream"]["flow_m3_h"] == 0.06, m["summary"])
check("  ...the base is hotter than the water leaving it", m["base_c"] > m["outlet_c"])

section("the pressure water boils at")
fl = kernel_module("fluids")
for at, want in ((273.16, 611.657), (373.1243, 101325.0)):      # the check values printed with the equation
    got = fl.water_vapour_pa(at - 273.15)
    check(f"at {at} K {got:.3f} Pa, as Wagner and Pruss (1993) print it", abs(got / want - 1) < 2e-6, got)
check("water knows it and its own density alone; air does not boil", fl.fluid("water", 20).vapour_pa > 2000
      and fl.fluid("air", 20).vapour_pa is None and abs(fl.fluid("air", 15).sound - 340.3) < 0.2, fl.fluid("air", 15))
mine = fl.fluid({"density_kg_m3": 850, "viscosity_pa_s": 0.03, "vapour_pa": 10}, 20, SRC, needs=("density_kg_m3", "viscosity_pa_s"))
check("a fluid of the caller's own may state it", mine.vapour_pa == 10 and mine.density == 850, mine)

section("what is missing is asked for")
for change, words in (({"shape": "pins"}, "`shape` is one of"), ({"flow_m3_h": None}, "give `flow_m3_h`"),
                      ({"wall_mm": 1}, "`wall_mm` is not a size"), ({"k_w_mk": None}, "`k_w_mk` is needed"),
                      ({"gap_mm": None}, "gap_mm"), ({"count": 9}, "`gap_mm` or `count`"),
                      ({"fin_mm": 200}, "do not leave a gap")):
    args = {**SINK, "flow_m3_h": 50, **change}
    m = c.cooling(**{k: v for k, v in args.items() if v is not None})
    check(f"  {change}", m["measured"] is False and words in m["summary"], m["summary"])
m = c.cooling(flow_m3_h=50, **SINK)
check("a flow with no source is used and named", m["measured"] and m["estimates"] == ["flow_m3_h"])
check("no figure is lost to rounding noise", all(math.isfinite(v) for v in m.values()
                                                if isinstance(v, float)))
raise SystemExit(report(min_checks=40))
