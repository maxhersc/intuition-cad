"""`prop_solver.py`: blade element momentum theory against its own momentum balance, closed forms, a
published design and published measurements, with no FreeCAD. Each check says its own error, bad
ones too. SKIPS without the kernel's Python."""
import math
import time

from _harness import check, report, section
from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402
from _lift_standins import Formula, Rows, naca4  # noqa: E402

p = kernel_module("prop_solver")
NotMeasured = kernel_module("stress_inputs").NotMeasured
AIR = (1.225, 1.81e-5, 340.0)
FT, LBF, HP, MPH = 304.8, 4.4482216, 745.69987, 0.44704


def blade(rows, count=2, hub=None, tip=None, **more):
    return p.Blade([{**dict(zip(("r_mm", "chord_mm", "pitch_deg", "sweep_mm"), r)), **more} for r in rows],
                   hub, tip, count)


def solve(b, rpm, v, polar=None, mode="propeller", fluid=AIR, **more):
    return p.solve(b, rpm, v, *fluid, polar or Formula(), mode, **more)


def off(got, want):
    return f"{got:.4g} for {want:.4g}: {100 * (got / want - 1):+.1f} %"


def near(got, want, share):
    return abs(got / want - 1) <= share


def momentum(b, r, rho=1.225):
    """(thrust, torque) from the stream each ring sped up and spun, loss and all."""
    s, dr = r["stations"], np.array([q["width_mm"] for q in r["loads"]]) * 1e-3
    x, u, t, f = (np.array([q[k] for q in s]) for k in ("r_mm", "induced_axial_m_s", "induced_swirl_m_s", "loss"))
    flow = 4 * math.pi * rho * x * 1e-3 * f * np.abs(r["speed_m_s"] + u) * dr
    return (flow * u).sum(), (flow * t * x * 1e-3).sum()


section("the blades' push is the stream's")
twisted = blade([(20, 18, 38), (50, 24, 24), (90, 19, 14.5), (127, 6, 10)])
for v in (0.0, 5.0, 15.0):
    r = solve(twisted, 6000, v)
    t, q = momentum(twisted, r)
    check(f"at {v:g} m/s: thrust {r['thrust_n']:.4g} N, by momentum {t:.4g}; torque {r['torque_nm']:.4g}, {q:.4g}",
          near(r["thrust_n"], t, 2e-3) and near(r["torque_nm"], q, 2e-3) and all(s["found"] for s in r["stations"]))
r = solve(twisted, 6000, 0.0)
check("hover works, with a figure of merit and no efficiency", 0.3 < r["figure_of_merit"] < 1 and r["efficiency"] is None)
loads = np.array([[q["axial_n"], q["in_plane_n"], q["r_mm"] * 1e-3] for q in r["loads"]])
check("one blade's loads add up to the rotor's", near(2 * loads[:, 0].sum(), r["thrust_n"], 1e-3)
      and near(2 * (loads[:, 1] * loads[:, 2]).sum(), r["torque_nm"], 1e-3))
check("the bending at the root is the loads' own", near(
    (loads[:, 0] * (loads[:, 2] - 0.02)).sum(), r["root_bending_nm"]["out_of_plane"], 1e-3))
coarse, fine = solve(twisted, 6000, 5.0, rings=20)["thrust_n"], solve(twisted, 6000, 5.0, rings=80)["thrust_n"]
check(f"20 rings are within {100 * abs(coarse / fine - 1):.2f} % of 80", near(coarse, fine, 5e-3))

section("the ideal disc")
clean = Formula(cd0=1e-9, rise=0.0, power=0.0, top=30.0)
d = p.design(400, 0.0, 1000, 50, 60, 1.225, 1.81e-5, None, clean, thrust_n=40.0, cl=0.5)
fm = d["check"]["figure_of_merit"]
check(f"many blades without drag, designed for hover: figure of merit {fm:.3f} for 1 (swirl and the hub take the "
      f"rest)", 0.93 < fm < 1.0, fm)
d = p.design(400, 20.0, 1000, 50, 60, 1.225, 1.81e-5, None, clean, thrust_n=200.0, cl=0.5)
disc = 200 / (0.5 * 1.225 * math.pi * 20 ** 2)
froude = 2 / (1 + math.sqrt(1 + disc))
check(f"flying, efficiency {off(d['check']['efficiency'], froude)} of Froude's", 0.95 < d["check"]["efficiency"] / froude < 1.0)

section("a published design: Adkins and Liebeck, J. Propulsion and Power 10 (1994), tables 1 and 2")
# 70 hp, 2 blades, 5.75 ft, 1 ft hub, 110 mph, 2400 rpm, lift 0.7: 207.61 lbf, efficiency 0.86996.
# The section's drag is not in the paper's text: a drag of 0.01 is taken here, and moves only the efficiency.
radii = np.array([0.5, 0.8958, 1.2917, 1.6875, 2.0833, 2.4792])
angle = np.array([54.8118, 38.3637, 28.7661, 22.7927, 18.7971, 15.9619])
wide = np.array([0.3424, 0.4605, 0.4269, 0.3569, 0.2796, 0.1913])
held = np.array([0.0348, 0.0644, 0.0804, 0.0890, 0.0938, 0.0968])
flat = Formula(slope=0.7 / math.radians(3.5007), top=1.6, cd0=0.01, rise=0.0, power=0.0)
d = p.design(2400, 110 * MPH, 2.875 * FT, 0.5 * FT, 2, 1.2256, 1.79e-5, None, flat, power_w=70 * HP, cl=0.7,
             hub_loss=False)
at = [s["r_mm"] / FT for s in d["stations"]]
got = np.interp(radii, at, [s["inflow_deg"] for s in d["sections"]])
check(f"inflow angles within {np.abs(got - angle).max():.2f} deg", np.abs(got - angle).max() < 0.15, got)
got = np.interp(radii, at, [s["chord_mm"] / FT for s in d["stations"]]) / wide - 1
check(f"chords {[f'{100 * x:+.1f} %' for x in got]} of the paper's (which integrates over seven stations)",
      np.abs(got).max() < 0.04, got)
check(f"thrust {off(d['thrust_n'] / LBF, 207.61)}, efficiency {off(d['efficiency'], 0.86996)}",
      near(d["thrust_n"] / LBF, 207.61, 0.01) and near(d["efficiency"], 0.86996, 0.01))
paper = blade([(a * FT, c * FT, b + 3.5007) for a, c, b in zip([*radii, 2.875], [*wide, 0.001], [*angle, 13.3552])],
              hub=0.5 * FT, tip=2.875 * FT)
r = solve(paper, 2400, 110 * MPH, flat, fluid=(1.2256, 1.79e-5, None), hub_loss=False)
at = [s["r_mm"] / FT for s in r["stations"]]
got = np.interp(radii[1:], at, [s["induced_axial_m_s"] / (110 * MPH) for s in r["stations"]])
check(f"the paper's blade analysed: {off(r['thrust_n'] / LBF, 207.61)} lbf, {off(r['power_w'] / HP, 70)} hp, axial "
      f"factor within {np.abs(got - held[1:]).max():.4f}", near(r["thrust_n"] / LBF, 207.61, 0.01)
      and near(r["power_w"] / HP, 70, 0.01) and np.abs(got - held[1:]).max() < 0.003)

section("a turbine measured: NREL Phase VI, 71.63 rpm, tip pitch 3 deg, S809")
# geometry (table A-1) and section (table A-7, Ohio State, Re 1e6; wake drag where given, else pressure
# drag) from NREL/TP-500-29955; torque READ OFF A CHART, +-20 N m: NREL/TP-500-29494, figure 8.
# Pitch is the table's twist + 4.815 deg, so that the 5.029 m tip stands at 3. Air density taken as 1.225.
S809 = Rows((-6.2, -.61, .0193), (-4.1, -.40, .0127), (-2.1, -.16, .0090), (0, .07, .0085), (2.1, .30, .0088),
            (4.1, .55, .0088), (6.1, .79, .0090), (8.2, .90, .0167), (10.1, .94, .0231), (11.2, .93, .0236),
            (12.2, .97, .0368), (13.3, 1.00, .0551), (14.2, 1.02, .0618), (15.2, 1.03, .0705), (16.2, 1.01, .0880),
            (17.2, .95, .1043), (18.1, .90, .1325), (19.2, .78, .3474), (20, .67, .3211), (22.1, .70, .3699),
            (24, .77, .4348), (26.1, .91, .5356))
TWIST = ((1257.5, 737, 20.04), (1510, 711, 14.292), (1952, 666, 7.979), (2343, 627, 4.715), (2867, 574, 2.083),
         (3476, 512, .494), (4023, 457, -.381), (4391, 420, -.92), (4780, 381, -1.469), (5029, 354.7, -1.815))
phase6 = blade([(a, b, c + 4.815) for a, b, c in TWIST])
for v, want, share in ((7, 800, 0.10), (10, 1340, 0.10), (13, 1310, None), (15, 1170, None)):
    r = solve(phase6, 71.63, v, S809, "turbine")
    if share:
        check(f"{v} m/s, little or no stall: {off(r['torque_nm'], want)} N m", near(r["torque_nm"], want, share))
    else:                      # the known fault of two-dimensional polars: turning holds the flow on
        check(f"{v} m/s, stalled inboard: {off(r['torque_nm'], want)} N m: LOW, as sections without the lift that "
              f"turning adds are", 0.4 * want < r["torque_nm"] < want)

section("a turbine's limits")
d = p.design(120, 10.0, 5000, 200, 3, 1.225, 1.81e-5, None, Formula(cd0=1e-9, rise=0, power=0.0), power_w=20000.0,
             mode="turbine", cl=0.8)
r = solve(blade([[s[k] for k in ("r_mm", "chord_mm", "pitch_deg")] for s in d["stations"]], 3, 200, 5000), 120, 10.0,
          Formula(cd0=1e-9, rise=0, power=0.0), "turbine")
check(f"designed for 20 kW it gives {r['power_w']:.5g} W: cp {r['cp']:.3f}, under Betz's 0.593",
      near(r["power_w"], 20000, 0.05) and r["cp"] < 16 / 27)
heavy = solve(blade([(500, 700, 6), (5000, 700, 0)], 3), 60, 5.0, mode="turbine")
check(f"a wide one at high tip speed is past momentum theory and told so: ct {heavy['ct']:.3f}, cp {heavy['cp']:.3f}",
      heavy["rings_past_momentum_theory"] > 0 and any("Buhl" in x for x in heavy["warnings"]) and heavy["cp"] < 16 / 27)
f, a = 0.9, np.linspace(0.401, 0.99, 7)
ct = 8 / 9 + (4 * f - 40 / 9) * a + (50 / 9 - 4 * f) * a * a
k, b = ct / (4 * f * (1 - a) ** 2), 60 / 9 - 4 * f
back = 1 - 4 / (b + np.sqrt(b * b + 8 * (4 * f * (k + 1) - 50 / 9)))
check("Buhl's curve is turned round exactly, and meets momentum theory at 0.4", np.abs(back - a).max() < 1e-12
      and abs(8 / 9 + (4 * f - 40 / 9) * 0.4 + (50 / 9 - 4 * f) * 0.16 - 4 * f * 0.4 * 0.6) < 1e-12)

section("small propellers measured: UIUC propeller database, volume 1 (Brandt, Deters, Ananda, Selig)")
# The database gives the blades and not their section: the polar is a formula set beforehand (4 deg of
# no-lift angle, lift to 1.25, drag 0.018 at Re 1e5), so this says how near a guess comes, no more.
guess = Formula(slope=0.95 * 2 * math.pi, zero_deg=-4.0, top=1.25, cd0=0.018, rise=0.015, power=-0.5, re0=1e5)
E10X7 = ((.15, .138, 37.86), (.2, .154, 45.82), (.25, .175, 44.19), (.3, .190, 38.35), (.4, .202, 29.9),
         (.5, .195, 24.67), (.6, .174, 20.88), (.7, .145, 17.98), (.8, .112, 15.79), (.9, .081, 13.86), (1, .04, 11.53))
SF10X47 = ((.15, .109, 21.11), (.2, .132, 23.9), (.25, .156, 24.65), (.3, .176, 24.11), (.4, .206, 21.01),
           (.5, .223, 17.06), (.6, .225, 13.82), (.7, .21, 11.36), (.8, .179, 9.32), (.9, .13, 7.27), (1, .042, 5.04))
for name, rows, rpm, points, share in (
        ("APC Electric 10x7", E10X7, 6531, ((.176, .1060, .0533), (.290, .0972, .0538), (.440, .0807, .0528)), 0.10),
        ("APC Slow Flyer 10x4.7", SF10X47, 6512, ((.176, .1059, .0500), (.445, .0562, .0381)), 0.60)):
    b = blade([(x * 127, c * 127, t) for x, c, t in rows], 2, 0.15 * 127, 127)
    said, worst = [], 0
    for j, ct, cp in points:
        r = solve(b, rpm, j * rpm / 60 * 0.254, guess)
        said.append(f"J {j}: ct {off(r['ct'], ct)}, cp {off(r['cp'], cp)}")
        worst = max(worst, abs(r["ct"] / ct - 1), abs(r["cp"] / cp - 1))
    check(f"{name}, section GUESSED: {'; '.join(said)}", worst < share, worst)

section("windmilling, braking and told limits")
r = solve(twisted, 3000, 40.0)
check(f"in a fast stream it is turned by it: {r['power_w']:.4g} W", r["power_w"] < 0 > r["thrust_n"]
      and any("windmilling" in x for x in r["warnings"]))
steps = [solve(twisted, 6000, v)["thrust_n"] for v in np.linspace(0, 40, 21)]
check("thrust falls smoothly from hover through windmilling", all(a > b for a, b in zip(steps, steps[1:])), steps)
r = solve(blade([(20, 18, 60), (127, 10, 45)]), 6000, 0.0)
check(f"rings read outside the polar are counted: {r['rings_outside_polar']}", r["rings_outside_polar"] > 10
      and any("outside" in x for x in r["warnings"]))
r = solve(blade([(100, 60, 20), (1000, 60, 8)]), 2700, 50.0)
check(f"a tip at Mach {r['tip_mach']} is told", any("Mach" in x for x in r["warnings"]))
r = solve(blade([(20, 18, -5), (127, 10, -5)]), 6000, 0.0)
check("pitched backward it pushes backward", r["thrust_n"] < 0 < r["power_w"], (r["thrust_n"], r["power_w"]))
straight, swept = solve(twisted, 6000, 5.0), solve(
    blade([(20, 18, 38, 0), (50, 24, 24, 5), (90, 19, 14.5, 25), (127, 6, 10, 55)]), 6000, 5.0)
check("sweep takes lift off the sections", 0.6 < swept["thrust_n"] / straight["thrust_n"] < 1)

section("in water")
water = (1025.0, 1.2e-3, 1500.0)
wide_blade = blade([(60, 80, 45), (120, 120, 32), (200, 110, 22), (250, 40, 18)], 4, coords=naca4("0006"))
r = solve(wide_blade, 400, 3.0, fluid=water, pressure_pa=101325 + 1025 * 9.81 * 2, vapour_pa=1700.0)
quick = solve(wide_blade, 1500, 11.0, fluid=water, pressure_pa=101325 + 1025 * 9.81 * 2, vapour_pa=1700.0)
check(f"a marine propeller: {r['thrust_n']:.4g} N; cavitation margin {r['cavitation']['margin']}, and "
      f"{quick['cavitation']['margin']} at 1500 rpm", r["cavitation"]["margin"] > 0 > quick["cavitation"]["margin"]
      and any("CAVITATION" in x for x in quick["warnings"]))

section("matched to what turns it")
motor = {"kv_rpm_per_v": 920, "resistance_ohm": 0.12, "no_load_current_a": 0.6, "voltage_v": 11.1,
         "source": "guess: a test's"}
m = p.match(twisted, motor, 5.0, *AIR, Formula())
k = 30 / (math.pi * 920)
amps = (11.1 - k * m["rpm"] * math.pi / 30) / 0.12
check(f"a motor settles at {m['rpm']} rpm, {m['drive']['current_a']} A, {m['drive']['efficiency']} efficient",
      near(k * (amps - 0.6), m["torque_nm"], 2e-3) and near(amps, m["drive"]["current_a"], 2e-3)
      and near(m["drive"]["electrical_w"], 11.1 * amps, 2e-3), (amps, m["drive"]))
named = {"type": "dc", "stall_torque_nm": 0.9, "no_load_speed_rpm": 9000, "stall_current_a": 80, "voltage_v": 11.1,
         "source": "guess: a test's"}
g = p.match(twisted, named, 0.0, *AIR, Formula(), ratio=1.5)
check("by its torque line and through a gear too", near(g["drive"]["rpm"], 1.5 * g["rpm"], 1e-4)
      and near(1.5 * 0.9 * (1 - g["drive"]["rpm"] / 9000), g["torque_nm"], 2e-3), g["drive"])
load = p.match(phase6, {"curve": [[20, 0], [70, 700], [140, 1800]]}, 8.0, *AIR, S809, "turbine")
check(f"a turbine settles against its load's curve: {load['rpm']} rpm", near(
    load["torque_nm"], np.interp(load["rpm"], [20, 70, 140], [0, 700, 1800]), 5e-3))
rows = p.sweep(twisted, [4000, 6000], [0, 5, 10], *AIR, Formula())
check("a sweep is the single points", len(rows) == 6 and rows[4]["thrust_n"] == solve(twisted, 6000, 5.0)["thrust_n"])

section("asked wrongly")
for text, call in (("speed_m_s", lambda: solve(twisted, 6000, -3.0)), ("rpm", lambda: solve(twisted, 0, 3.0)),
                   ("polar_table", lambda: p.solve(twisted, 6000, 1.0, *AIR, None)),
                   ("two stations", lambda: solve(p.Blade([{"r_mm": 5}]), 6000, 1.0)),
                   ("most", lambda: p.design(60, 5.0, 1000, 100, 3, *AIR, Formula(), power_w=5000.0, mode="turbine")),
                   ("do not meet", lambda: p.match(twisted, {"curve": [[100, 9], [200, 9]]}, 0.0, *AIR, Formula()))):
    try:
        said = f"gave {type(call())}"
    except NotMeasured as exc:
        said = str(exc)
    check(f"told in words: {said[:80]}", text in said, said)

section("speed")
reader = p._reader(Formula())
solve(twisted, 6000, 5.0, reader)
started = time.perf_counter()
for rpm in range(5000, 6000, 100):
    solve(twisted, rpm, 5.0, reader)
took = (time.perf_counter() - started) / 10
check(f"one running point {1000 * took:.0f} ms", took < 0.5, took)
raise SystemExit(report(min_checks=45))
