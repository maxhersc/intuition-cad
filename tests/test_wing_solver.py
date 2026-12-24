"""`wing_solver.py`: the vortex lattice against closed forms, published lifting-surface figures and a
published experiment, with no FreeCAD. Each check says its own error, bad ones too. SKIPS without
the kernel's Python. The polars are a formula (`_lift_standins.Formula`), not a real section's."""
import math
import time

from _harness import check, report, section
from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402
from _lift_standins import Formula, naca4  # noqa: E402

w = kernel_module("wing_solver")
NotMeasured = kernel_module("stress_inputs").NotMeasured
AIR = {"density": 1.225, "viscosity": 1.81e-5}
KEYS = ("y_mm", "x_le_mm", "z_mm", "chord_mm", "twist_deg", "coords")


def surface(name, *stations, **more):
    return w.Surface(name, [dict(zip(KEYS, s)) for s in stations], **more)


def plate(ar, chord=1000, **more):
    return surface("foil", (0, 0, 0, chord), (ar * chord / 2, 0, 0, chord), **more)


def ellipse(ar, chord=1000, cuts=41, **more):
    """An elliptical plan with a straight quarter chord."""
    half = ar * chord * math.pi / 8
    turn = np.linspace(0, math.pi / 2, cuts)
    return surface("foil", *((half * math.sin(t), -chord / 4 * math.cos(t), 0, chord * math.cos(t))
                             for t in turn), **more)


def solve(surfaces, speed=20.0, **more):
    surfaces = surfaces if isinstance(surfaces, list) else [surfaces]
    return w.solve(surfaces, speed, **{**AIR, "check": False, **more})


def slope(surfaces, **more):
    return solve(surfaces, alpha_deg=0.0, **more)["derivatives"]["alpha"]


def off(got, want):
    return f"{got:.5g} for {want:.5g}: {100 * (got / want - 1):+.2f} %"


def near(got, want, share):
    return abs(got / want - 1) <= share


section("sections in two dimensions, against thin aerofoil theory (Glauert)")
chord = w._Chord(8)
for hinge in (0.6, 0.75, 0.9):
    t = math.acos(1 - 2 * hinge)
    got = float(chord.share((w._XI > hinge) * 1.0) @ chord.lift)
    want = 2 * (math.pi - t + math.sin(t))
    check(f"a flap hinged at {hinge}: lift per radian {off(got, want)}", near(got, want, 5e-4))
# exact: Glauert's integral of the 4-digit mean line, which thickness does not enter
for digits, want, share in (("2401", -2.0772, 3e-3), ("2412", -2.0772, 3e-3), ("4412", -4.1545, 3e-3),
                            ("4415", -4.1545, 3e-3), ("6409", -6.2317, 3e-3), ("4424", -4.1545, 1e-2)):
    # the solver takes a mean line's slope off the angle, so the angle that undoes it is its mean by lift
    zero = math.degrees(float(chord.share(w._mean_line(naca4(digits))) @ chord.lift) / (2 * math.pi))
    check(f"no-lift angle of a {digits} from its coordinates, deg: {off(zero, want)}", near(zero, want, share))

section("flat rectangular plates: Tuck 1993, J. Austral. Math. Soc. B 35, table 1 (six figures)")
for ar, want in ((0.5, 0.77352), (1, 1.46023), (2, 2.47446), (4, 3.61205), (8, 4.58606), (20, 5.43349)):
    rows = [slope(plate(ar), chordwise=c, spanwise=n)["CL"] for c, n in ((4, 10), (8, 20))]
    check(f"aspect ratio {ar}: {off(rows[1], want)} (half as fine {100 * (rows[0] / want - 1):+.2f} %)",
          near(rows[1], want, 1e-3) and abs(rows[1] - want) < abs(rows[0] - want))

section("other plans")
turn = np.linspace(0, math.pi / 2, 60)
disc = surface("disc", *((500 * math.sin(t), -500 * math.cos(t), 0, 1000 * math.cos(t)) for t in turn))
got = slope(disc)["CL"]
want = 32 / (8 + math.pi ** 2)            # Hauptmann and Miloh, as Tuck gives it (eq. 1.10)
check(f"a circular plate, exact: {off(got, want)}", near(got, want, 2e-3))
# Warren 12: Mason, Applied Computational Aerodynamics, ch. 6, fig. 6-33 (about the apex, mean chord)
warren = surface("w12", (0, 0, 0, 1500), (1414.21, 1914.21, 0, 500))
d = slope(warren, reference={"chord_mm": 1000})
check(f"Warren 12: CL_alpha {off(d['CL'], 2.743)}, Cm_alpha {off(d['Cm'], -3.10)}",
      near(d["CL"], 2.743, 5e-3) and near(d["Cm"], -3.10, 5e-3), d)

section("an elliptical wing")
for ar in (6, 12):
    r = solve(ellipse(ar), alpha_deg=4)
    a = r["derivatives"]["alpha"]["CL"]
    line = 2 * math.pi / (1 + 2 / ar)                       # lifting line, which is a little high
    check(f"aspect ratio {ar}: span efficiency {r['span_efficiency']:.4f} for 1",
          abs(r["span_efficiency"] - 1) < 6e-3, r["span_efficiency"])
    check(f"  lift slope {off(a, line)} of the lifting line's (a lifting surface gives less, and "
          f"nearer as it lengthens)", 0.90 < a / line < 1.0, a)

section("the drag of the wake against the push on the surfaces")
kinds = {"rectangular": [plate(8)], "with a winglet": [surface("foil", (0, 0, 0, 1000), (3000, 200, 0, 600),
                                                               (3100, 500, 500, 300))],
         "with a tail level with it": [plate(8), surface("tail", (0, 4000, 0, 600), (1200, 4000, 0, 600))],
         "with a tail above": [plate(8), surface("tail", (0, 4000, 300, 600), (1200, 4000, 300, 600))]}
for name, s in kinds.items():
    r = solve(s, alpha_deg=3, derivatives=False)
    ratio = r["CD_induced_near_field"] / r["CD_induced"]
    check(f"{name}: surfaces over wake {ratio:.4f}", abs(ratio - 1) < 0.015, ratio)
swept = surface("foil", (0, 0, 0, 1000), (2500, 2500, 0, 1000))
ratio = [(lambda r: r["CD_induced_near_field"] / r["CD_induced"])(
    solve(swept, alpha_deg=3, derivatives=False, chordwise=c, spanwise=n)) for c, n in ((4, 10), (8, 20), (12, 40))]
check(f"swept 45 deg the surfaces' figure is low, and closes slowly: {[round(x, 3) for x in ratio]} "
      f"(the wake's is the one given)", ratio[0] < ratio[1] < ratio[2] < 1, ratio)

section("a wing swept 45 deg: Weber and Brebner's experiment (R&M 2882), aspect ratio 5, RAE 101 12 %")
# SECONDARY source: their tables 3 and 4B as transcribed in BYU's FLOWPanel examples
measured = {4.2: 0.238, 8.4: 0.456, 10.5: 0.559}
span = [(0.041, 0.241), (0.163, 0.253), (0.367, 0.251), (0.510, 0.251), (0.653, 0.246), (0.949, 0.171)]
for alpha, want in measured.items():
    r = solve(swept, alpha_deg=alpha, derivatives=False)
    # what is left is boundary layer and thickness, neither of them in a lattice without polars
    check(f"CL at {alpha} deg: {off(r['CL'], want)}", near(r["CL"], want, 0.06), r["CL"])
rows = [s for s in solve(swept, alpha_deg=4.2, derivatives=False)["strips"] if s["y_mm"] > 0]
local = [float(np.interp(y, [s["y_mm"] / 2500 for s in rows], [s["cl"] for s in rows])) for y, _ in span]
worst = max(abs(a / b - 1) for a, (_, b) in zip(local[:-1], span))
check(f"cl along the span at 4.2 deg: {[round(c, 3) for c in local]} for {[c for _, c in span]}, "
      f"worst to 65 % span {100 * worst:.1f} %", worst < 0.06)
check(f"  ...but at 95 % span {off(local[-1], span[-1][1])}: LOW, a thick square tip lifts by a vortex along "
      f"its edge that a flat sheet has not", 0.7 < local[-1] / span[-1][1] < 1)

section("over a ground")
free = solve(ellipse(12), cl=0.5, derivatives=False)["CD_induced"]
for gap in (1 / 15, 0.2, 0.4):
    r = solve(ellipse(12), cl=0.5, derivatives=False, ground_mm=gap / 2 * 12 * 1000 * math.pi / 4)
    # Prandtl's fit, NACA TM 77 eq. 4 (h, wing to its image, 1/15 to 1/2 of the span)
    want = 1 - (1 - 0.66 * gap) / (1.05 + 3.7 * gap)
    got = r["CD_induced"] / free
    check(f"image {gap:.3f} spans away: induced drag {off(got, want)} of Prandtl's share",
          near(got, want, 0.03) and near(r["CD_induced_near_field"], r["CD_induced"], 0.02))
for ar, h, want in ((4, 0.4, 5.1), (2, 0.4, 3.3), (1, 0.4, 1.75)):
    # CHART reading, +-0.1: Mason ch. 6, fig. 6-31, Kalman, Rodden and Giesing's lines
    got = slope(plate(ar), ground_mm=h * 1000)["CL"]
    check(f"aspect ratio {ar}, {h} chords up: CL_alpha {off(got, want)} (read off a chart)", near(got, want, 0.06))

section("two surfaces: the neutral point against a hand calculation")
wing, tail = ellipse(10), surface("tail", (0, 4000, 200, 400), (600, 4000, 200, 400))
s_w, s_t, b = 1000 ** 2 * 10 * math.pi ** 2 / 16, 400 * 1200, 10 * 1000 * math.pi / 4
a_w, a_t = slope(wing)["CL"], slope(tail)["CL"]
y = (np.cos(np.linspace(0, math.pi, 4001)[1:] - math.pi / 8000)) * b / 2
step = np.abs(np.diff(np.cos(np.linspace(0, math.pi, 4001)))) * b / 2
load = np.sqrt(1 - (2 * y / b) ** 2)
back, up = 4100.0, 200.0
# lifting line of elliptical load (middle strength 1), felt at the tail's quarter chord
far = np.sqrt(back ** 2 + y ** 2 + up ** 2)
bound = (load * back / far ** 3 * step).sum()
trail = (-(4 * y / b ** 2) / load * -y / (y ** 2 + up ** 2) * (1 + back / far) * step).sum()
wash = (bound + trail) / (4 * math.pi) * 2 * a_w * s_w / (math.pi * b)       # angle per radian
lift_t = a_t * s_t / s_w * (1 - wash)
r = solve([wing, tail], alpha_deg=2)
x_w = 0.0 - slope(wing)["Cm"] / a_w * r["reference"]["chord_mm"]
x_t = -slope(tail)["Cm"] / a_t * 400
hand = (a_w * x_w + lift_t * x_t) / (a_w + lift_t)
arm = r["neutral_point_x_mm"] - x_w
check(f"downwash slope by hand {wash:.3f}; neutral point {r['neutral_point_x_mm']:.1f} mm for {hand:.1f}, "
      f"behind the wing's own {x_w:.1f}: shift {off(arm, hand - x_w)}", near(arm, hand - x_w, 0.06))
moved = solve([wing, tail], alpha_deg=2, cg_mm=(100, 0, 0))
check("it does not move with the point moments are taken about",
      abs(moved["neutral_point_x_mm"] - r["neutral_point_x_mm"]) < 0.5)
check("static margin is (neutral point - cg) / chord", abs(
    moved["static_margin"] - (r["neutral_point_x_mm"] - 100) / r["reference"]["chord_mm"]) < 1e-3)

section("signs, symmetry and what answers what")
fin = surface("fin", (0, 4000, 0, 600), (0, 4200, 900, 400), symmetric=False,
              controls=[{"name": "rudder", "y_from": 0, "y_to": 900, "hinge": 0.7, "deg": 0}])
main = surface("main", (0, 0, 0, 1000), (4000, 0, 200, 1000),
               controls=[{"name": "roll", "y_from": 2500, "y_to": 3900, "hinge": 0.75, "mirror": "opposite"}])
level = surface("level", (0, 4000, 0, 600), (1200, 4000, 0, 600),
                controls=[{"name": "pitch", "y_from": 0, "y_to": 1200, "hinge": 0.6}])
craft = [main, level, fin]
r = solve(craft, alpha_deg=3, cg_mm=(300, 0, 0))
D = r["derivatives"]
check("lift rises, and the nose drops, with alpha", D["alpha"]["CL"] > 0 > D["alpha"]["Cm"])
check("with dihedral, wind from the right lifts the right side and turns the nose into it",
      D["beta"]["Cl"] < 0 < D["beta"]["Cn"] and D["beta"]["CY"] < 0, D["beta"])
check("turning is resisted about all three axes", D["p"]["Cl"] < 0 and D["q"]["Cm"] < 0 and D["r"]["Cn"] < 0)
check("roll +: right side's edge down, rolls left", D["control roll"]["Cl"] < 0 and abs(D["control roll"]["CL"]) < 1e-6)
check("pitch +: edge down at the back, nose down", D["control pitch"]["Cm"] < 0 < D["control pitch"]["CL"])
check("rudder +: edge to the right, nose to the right", D["control rudder"]["Cn"] > 0 > D["control rudder"]["CY"])
check("nothing sideways in a symmetric stream", max(abs(r[k]) for k in ("CY", "Cl_roll", "Cn")) < 1e-9)
left, right = (solve(craft, alpha_deg=3, beta_deg=b) for b in (-5, 5))
check("sideslip either way mirrors", abs(left["Cn"] + right["Cn"]) < 1e-6 and abs(left["CL"] - right["CL"]) < 1e-6)
# the pull of roll rate on a rectangular wing against strips that each see p y / V: a bound above
strip = -solve(plate(8), alpha_deg=0)["derivatives"]["p"]["Cl"]
check(f"roll damping {strip:.3f} is under strip theory's {2 * math.pi / 6:.3f} (no induced flow)", 0.4 < strip < 1.047)
force = np.sum([s["force_n"] for s in r["strips"]], axis=0)
check("the strips' forces add up to the lift", abs(force[2] * math.cos(math.radians(3)) - force[0] * math.sin(
    math.radians(3)) - r["lift_n"]) < 1e-3 * r["lift_n"], (force, r["lift_n"]))
about = np.sum([np.cross(np.array(s["at_mm"]) - [300, 0, 0], s["force_n"]) + [0, s["twist_nmm"], 0]
                for s in r["strips"] if s["surface"] != "fin"], axis=0)[1] * 1e-3
check("  ...and with their twist to the pitching moment", abs(about - r["moments_nm"]["pitch"]) < 0.02 * abs(
    r["moments_nm"]["pitch"]), (about, r["moments_nm"]))

section("solving for a lift, and for no moment")
r = solve(craft, lift_n=900.0, trim="pitch", cg_mm=(300, 0, 0))
check("the lift asked for, with no moment", r["found"] and near(r["lift_n"], 900, 1e-4) and abs(r["Cm"]) < 1e-5,
      (r["lift_n"], r["Cm"], r["alpha_deg"], r["controls"]))
again = solve(craft, alpha_deg=r["alpha_deg"], controls=r["controls"], cg_mm=(300, 0, 0))
check("and the angle and control it found give it back", near(again["lift_n"], 900, 1e-3) and abs(again["Cm"]) < 1e-3)
r = solve(craft, alpha_deg=2, trim="pitch", cg_mm=(300, 0, 0))
check("trim alone at a stated angle", r["alpha_deg"] == 2 and abs(r["Cm"]) < 1e-5)

section("compressible: Prandtl and Glauert, as Goethert stretches it")
beta = math.sqrt(1 - 0.5 ** 2)
got = slope(plate(8), mach=0.5)["CL"]
want = slope(plate(8 * beta))["CL"] / beta                # the rule itself: a wing of beta A, over beta
check(f"Mach 0.5: {off(got, want)}", near(got, want, 1e-4))
check("past Mach 0.6 it warns", any("Mach" in x for x in solve(plate(8), alpha_deg=1, mach=0.7)["warnings"]))

section("with section polars (a formula, not a section's)")
thin = Formula(top=1.4, cd0=0.008, rise=0.0, power=0.0)
bare, r = solve(plate(8), alpha_deg=5), solve(plate(8), alpha_deg=5, polar_table=thin)
check("a polar that is thin aerofoil theory's changes no lift", near(r["CL"], bare["CL"], 1e-3), (r["CL"], bare["CL"]))
check("profile drag is the polar's", near(r["CD_profile"], 0.008, 2e-3) and near(
    r["CD"], r["CD_induced"] + 0.008, 2e-3), r["CD_profile"])
check("the polar is asked for at the surface's own stations", 0 < min(thin.asked) and max(thin.asked) < 4000)
soft = solve(plate(8), alpha_deg=5, polar_table=Formula(slope=0.9 * 2 * math.pi, rise=0.0))
# lifting line, elliptical: a = a0 / (1 + a0 / (pi A)); the share of it that a 10 % weaker section keeps
want = 0.9 * (1 + 2 / 8) / (1 + 0.9 * 2 / 8)
check(f"a section 10 % weaker costs the wing {off(soft['CL'] / bare['CL'], want)}", near(soft["CL"] / bare["CL"], want, 0.01))
slower = solve(plate(8), speed=5, alpha_deg=5, polar_table=Formula(rise=0.0))
faster = solve(plate(8), speed=40, alpha_deg=5, polar_table=Formula(rise=0.0))
check("each strip is read at its own Reynolds number", near(slower["strips"][3]["re"], 1.225 * 5 / 1.81e-5, 0.01)
      and near(faster["CD_profile"] / slower["CD_profile"], 8 ** -0.2, 0.02))
back = solve(swept, alpha_deg=5, polar_table=Formula(slope=0.9 * 2 * math.pi, cd0=0.008, rise=0.02, power=0.0))
s = next(s for s in back["strips"] if s["y_mm"] > 1200)
# simple sweep theory at 45 deg: the section square to the span has half the stream's pressure and 0.707 of the
# chord, so twice the streamwise lift coefficient and half the Reynolds number; its lift drag counts cos cubed
lift, drag = 0.9 * 2 * math.pi * math.radians(s["alpha_section_deg"]), 0.008 + 0.02 * s["cl_section"] ** 2 / 8 ** 0.5
check(f"swept 45 deg a strip's section is read square to the span: cl {s['cl_section']} for {s['cl']} along the stream, "
      f"by its own angle {lift:.4f}, drag {s['cd']} for {drag:.5f}", near(s["cl_section"], 2 * s["cl"], 5e-3)
      and near(s["cl_section"], lift, 2e-3) and near(s["cd"], drag, 5e-3) and near(s["re"], 1.225 * 20 / 1.81e-5 / 2, 5e-3), s)
stall = r["stall_onset"]
check(f"a rectangular wing stalls from its root: {stall}", stall["station_mm"] < 500 and 14 < stall["alpha_deg"] < 20)
taper = surface("foil", (0, 0, 0, 1000), (4000, 187.5, 0, 250))
s2 = solve(taper, alpha_deg=5, polar_table=Formula(power=0.0))["stall_onset"]
check(f"a pointed one far out: {s2}", s2["station_mm"] > 2000, s2)
past = solve(plate(8), alpha_deg=22, polar_table=Formula())
check("past the stall it says so", any(x.startswith(("STALLED", "NOT CONVERGED")) for x in past["warnings"]), past["warnings"])
over = solve(plate(8), cl=2.5, polar_table=Formula())
check("a lift the sections cannot give is not claimed", not over["found"] and any("NOT CONVERGED" in x for x in over["warnings"]))


class Short(Formula):
    def at(self, station, re, alpha):
        return (*super().at(station, re, alpha)[:3], abs(alpha) < 4)


r = solve(plate(8), alpha_deg=8, polar_table=Short())
check("strips read outside the polar are counted, and the unknown stall is told",
      r["strips_outside_polar"] > 0 and r["stall_onset"] is None and r["strips"][20]["margin"] is None
      and any("outside" in x for x in r["warnings"]), r["warnings"])
r = solve([plate(8), surface("tail", (0, 4000, 0, 500), (1000, 4000, 0, 500))], alpha_deg=3,
          polar_table={"foil": Formula()})
check("a surface with no polar is named", any("tail" in x for x in r["warnings"]) and r["CD_profile"] > 0)

section("hinge moments against NACA Report 721 (1941), figure 2")
# NACA 0009 with sealed plain flaps, 0.2 to 0.5 of the chord; per degree and per unit of lift, over the
# flap's own chord squared. READ OFF A CHART by eye, so good to a few per cent themselves; no reading of
# the slope with lift at 0.4. The bounds are the errors as they came, rounded up.
shape9 = kernel_module("airfoil_shape").section("0009").coords
for share, by_flap, by_lift, most in ((0.2, -0.0092, -0.054, 0.40), (0.3, -0.0087, -0.083, 0.12),
                                      (0.4, -0.0077, None, None), (0.5, -0.0064, -0.135, 0.10)):
    def ch(cl, deg):
        got, pin, wide = w._bent(shape9, 1 - share, deg)
        return got.turning(cl / wide, pin) / share ** 2
    flap, lift = (ch(0, 2) - ch(0, -2)) / 4, (ch(0.1, 0) - ch(-0.1, 0)) / 0.2
    check(f"a flap of {share} chord: {flap:.5f} a degree against {by_flap} ({100 * (flap / by_flap - 1):+.0f} %)",
          abs(flap / by_flap - 1) < 0.09, flap)
    if by_lift:
        check(f"  ...{lift:.4f} per unit of lift against {by_lift} ({100 * (lift / by_lift - 1):+.0f} %)",
              abs(lift / by_lift - 1) < most, lift)

section("in water: cavitation")
turn = np.linspace(0, 2 * math.pi, 201)
egg = np.column_stack([(1 + np.cos(turn)) / 2, 0.1 * np.sin(turn)])
low = w.LeastPressure(egg).at(0.0)
check(f"least pressure on a 20 % ellipse, exact: {off(low, 1 - 1.2 ** 2)}", near(low, 1 - 1.2 ** 2, 2e-3))
foil = surface("foil", (0, 0, 0, 200, 0, naca4("0012")), (800, 0, 0, 200, 0, naca4("0012")))
water = {"density": 998.2, "viscosity": 1.002e-3, "pressure_pa": 101325 + 9790 * 0.5, "vapour_pa": 2339.0}
slow, fast = (solve(foil, speed=v, alpha_deg=4, **water) for v in (5, 14))
check(f"none at 5 m/s, at 14 m/s it warns: margins {slow['cavitation']['margin']}, {fast['cavitation']['margin']}",
      slow["cavitation"]["margin"] > 0 > fast["cavitation"]["margin"]
      and any("CAVITATION" in x for x in fast["warnings"]) and not any("CAV" in x for x in slow["warnings"]))
check("half of what it needs is told as not measured", any(
    "NOT MEASURED" in x for x in solve(foil, alpha_deg=4, vapour_pa=2339.0)["warnings"]))

section("asked wrongly")
for text, more in (("exactly one", {}), ("exactly one", {"alpha_deg": 1, "cl": 0.5}), ("trim", {"cl": 0.4, "trim": "x"}),
                   ("Mach", {"alpha_deg": 1, "mach": 0.95}), ("ground", {"alpha_deg": 1, "ground_mm": -5})):
    try:
        said = str(solve(plate(6), **more).keys())
    except NotMeasured as exc:
        said = str(exc)
    check(f"told in words: {said[:70]}", text in said, said)

section("speed")
polar = Formula()
started = time.perf_counter()
r = w.solve(craft, 20, lift_n=900.0, trim="pitch", cg_mm=(300, 0, 0), polar_table=polar, **AIR)
took = time.perf_counter() - started
check(f"three surfaces, {r['lattice']['panels']} panels, trimmed on polars with derivatives, stall and "
      f"lattice check: {took:.2f} s", took < 5, took)
raise SystemExit(report(min_checks=84))
