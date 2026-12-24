"""Airfoil coordinates (`kernel/athena_kernel/airfoil_shape.py`), with no FreeCAD: the order the
other modules rely on, the NACA families against the ordinate tables of NACA Report 824, files,
shape functions, flaps, and what is said of a section that cannot be. SKIPS without the kernel's
Python."""
import math
import os
import tempfile

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

af = kernel_module("airfoil_shape")
NotMeasured = kernel_module("stress_inputs").NotMeasured


def why(spec, **more):
    try:
        af.section(spec, **more)
    except NotMeasured as exc:
        return str(exc)
    return ""


def ordered(c, n=160):
    i = n // 2
    return (c.shape == (n + 1, 2) and np.allclose(c[i], 0, atol=1e-9)
            and abs(0.5 * (c[0, 0] + c[-1, 0]) - 1) < 3e-3 and c[i // 2, 1] > c[i + i // 2, 1]
            and af.nose(c) == i)


section("the order: trailing edge, upper side, (0, 0), lower side, trailing edge")
WAVY = {"cst": {"upper": [0.17, 0.2, 0.15], "lower": [-0.15, -0.1, 0.05], "te_mm_per_chord": 0.004}}
for spec in ("naca0012", "NACA 2412", "naca4415", "naca0012-64", "naca2412-34", "naca23012", "naca23112",
             "naca16-309", "circle", WAVY, {"section": "naca2412", "flap": {"hinge": 0.75, "deg": 5}}):
    s = af.section(spec)
    check(f"{spec if isinstance(spec, str) else sorted(spec)}", ordered(s.coords) or "flap" in spec
          and np.allclose(s.coords[80], 0) and s.coords[40, 1] > s.coords[120, 1], s.coords[[0, 80, 160]].tolist())
check("n is the number of steps round, made even", len(af.section("naca0012", 81).coords) == 83)

section("against the ordinate tables of NACA Report 824 (1945)")
# per cent of chord, read off the scan: NACA 0012 page 71, 2412 page 100, 23012 page 101
X = [1.25, 2.5, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90]
SYM = [1.894, 2.615, 3.555, 4.200, 4.683, 5.345, 5.737, 5.941, 6.002, 5.803, 5.294, 4.563, 3.664, 2.623, 1.448]
TABLES = {
    "naca0012": (SYM, [-v for v in SYM], 0.0011),
    # the cambered tables were worked by hand to two places: 0.018 and 0.030 is what they differ by
    "naca2412": ([2.15, 2.99, 4.13, 4.96, 5.63, 6.61, 7.26, 7.67, 7.88, 7.80, 7.24, 6.36, 5.18, 3.75, 2.08],
                 [-1.65, -2.27, -3.01, -3.46, -3.75, -4.10, -4.23, -4.22, -4.12, -3.80, -3.34, -2.76, -2.14,
                  -1.50, -0.82], 0.019),
    "naca23012": ([2.67, 3.61, 4.91, 5.80, 6.43, 7.19, 7.50, 7.60, 7.55, 7.14, 6.41, 5.47, 4.36, 3.08, 1.68],
                  [-1.23, -1.71, -2.26, -2.61, -2.92, -3.50, -3.97, -4.28, -4.46, -4.48, -4.17, -3.67, -3.00,
                   -2.16, -1.23], 0.031)}
for name, (upper, lower, tol) in TABLES.items():
    got = af.heights(af.section(name, 1600).coords, np.array(X) / 100)
    off = [np.abs(100 * g - np.array(t)) for g, t in zip(got, (upper, lower))]
    worst = max(o.max() for o in off)
    print(f"   {name}: greatest difference {worst:.4f}% of chord")
    check(f"{name} is the table within {tol}% of the chord", worst <= tol,
          [list(map(lambda v: round(float(v), 4), o)) for o in off])
radius = lambda c: 1 / (2 * np.polyfit(c[70:91, 1], c[70:91, 0], 2)[0])  # noqa: E731
check("the 0012's nose radius is the table's 1.58%", abs(radius(af.section("naca0012", 1600).coords[720:881])
                                                        * 100 - 1.58) < 0.02)

section("the other families, against their own definitions (NASA TM-4741)")
x = np.linspace(0, 1, 20001)
for index, m in ((6, 0.3), (6, 0.4), (3, 0.4), (4, 0.5), (9, 0.3), (0, 0.6)):
    y = af._thickness4_modified(x, 0.20, index, m)
    bend = np.diff(y, 2) / (x[1] - x[0]) ** 2
    k = int(round(m * 20000))
    want = -(0.588 - 2 * dict(af._D1)[m] * (1 - m)) / (1 - m) ** 2
    check(f"-{index}{m * 10:.0f}: 10% high at {m}, 0.2% at the tail, its curvature the report's, met smoothly",
          abs(y.max() - 0.1) < 1e-9 and abs(x[np.argmax(y)] - m) < 1e-4 and abs(y[-1] - 0.002) < 1e-12
          and abs(bend[k - 3] - want) < 0.02 and abs(bend[k + 3] - want) < 0.02, (bend[k - 3], bend[k + 3], want))
# NACA Report 492 (1934), Table I, page 358, shares of the chord, at 0.05, 0.1, 0.3, 0.5, 0.7, 0.9
for name, table in (("0012-63", [.0362, .0476, .0600, .0541, .0381, .0148]),
                    ("0009-62", [.0317, .0410, .0441, .0374, .0254, .0096]),
                    ("0009-64", [.0245, .0318, .0437, .0437, .0336, .0140]),
                    ("0009-66", [.0239, .0306, .0412, .0446, .0440, .0255]),
                    ("0009-93", [.0340, .0399, .0450, .0406, .0286, .0111]),
                    ("0009-35", [.0166, .0240, .0403, .0450, .0395, .0189]),
                    ("0009-03", [.0177, .0301, .0450, .0406, .0286, .0111])):
    got = af.heights(af.section("naca" + name, 1600).coords, np.array([.05, .1, .3, .5, .7, .9]))[0]
    check(f"{name} is Report 492's table to its last place", np.abs(got - table).max() < 1.1e-4,
          [round(float(v), 5) for v in got])
for place, m in ((2, 0.10), (3, 0.15), (4, 0.20), (5, 0.25)):
    for reflex in (False, True):
        y, slope = af._mean5(x, 0.3, place, reflex)
        check(f"mean line 2{place}{int(reflex)}: highest at {m}, ends on the chord, its slope its own",
              abs(x[np.argmax(y)] - m) < 0.003 and abs(y[-1]) < 1e-4 and y[0] == 0
              and np.abs(np.gradient(y, x) - slope)[2:-2].max() < 2e-3 * abs(slope).max() + 1e-4,
              (x[np.argmax(y)], y[-1]))
line = af.section("naca16-509").camber
check("16-509: camber cl ln 2 / 4 pi", abs(line - 0.5 * math.log(2) / 4 / math.pi) < 1e-4, line)
check("a 2412 is 12% thick and 2% cambered", abs(af.section("naca2412").thickness - 0.12) < 5e-4
      and abs(af.section("naca2412").camber - 0.02) < 1e-4)

section("files and points")
tmp = tempfile.mkdtemp()
fine = af.section("naca2412", 120).coords
selig = os.path.join(tmp, "selig.dat")
with open(selig, "w") as fh:
    fh.write("NACA 2412 by hand\n" + "\n".join(f" {a:.6f} {b:.6f}" for a, b in fine) + "\n")
up, low = af.sides(fine)
rows = "\n".join(f"{a:.6f}, {b:.6f}" for a, b in up) + "\n\n" + "\n".join(f"{a:.6f}, {b:.6f}" for a, b in low)
lednicer = os.path.join(tmp, "led.dat")
with open(lednicer, "w") as fh:
    fh.write(f"NACA 2412 the other way\n 61. 61.\n\n{rows}\n")
want = af.section("naca2412", 2000).coords
for spec in ({"file": selig}, {"file": lednicer}, {"dat": "no counts\n" + rows}, {"points": fine.tolist()},
             {"points": fine[::-1].tolist()}):
    s = af.section(spec)
    check(f"{list(spec)[0]} {s.name}: the section again, within 3e-5 of the chord", ordered(s.coords)
          and af.distance(s.coords, want).max() < 3e-5, (af.distance(s.coords, want).max(), s.source))
turned = fine @ np.array([[math.cos(0.1), -math.sin(0.1)], [math.sin(0.1), math.cos(0.1)]]) * 137 + [40, -9]
s = af.section({"points": turned.tolist()})
# its nose is the point farthest from the trailing edge, 0.1 deg from the 2412's own origin
check("points in mm, turned and moved, come back on their own chord, and it is said",
      ordered(s.coords) and abs(s.thickness - 0.12) < 5e-4 and abs(s.camber - 0.02) < 1.2e-3 and "deg" in s.source, s)

section("shape functions")
for name, order, tol in (("naca2412", 5, 6e-4), ("naca2412", 8, 4.5e-4), ("naca23012", 8, 1.5e-3)):
    c = af.section(name).coords
    w = af.fit_cst(c, order)
    back = af.section({"cst": {k: w[k] for k in ("upper", "lower", "te_mm_per_chord", "te_y")}}).coords
    off = af.distance(c, af.resample(back, 2000)).max()
    print(f"   {name}, order {order}: greatest difference {off:.2e} of the chord")
    check(f"{name} by {order + 1} weights a side is within {tol}", w["error"] < tol and off < 2 * tol, (w["error"], off))
w = af.fit_cst(af.section(WAVY).coords, 2)
check("weights fitted to a section made of weights are those weights", np.allclose(w["upper"], WAVY["cst"]["upper"])
      and np.allclose(w["lower"], WAVY["cst"]["lower"]) and abs(w["te_mm_per_chord"] - 0.004) < 1e-12, w)

section("changes and blends")
s = af.section({"section": "naca2412", "thickness": 0.09, "te_thickness": 0.01})
check("thickness and trailing edge as asked, camber kept", abs(s.thickness - 0.09) < 1.5e-3
      and abs(s.te_thickness - 0.01) < 1e-5 and abs(s.camber - 0.02) < 1e-4, s)
check("a trailing edge closed is sharp", af.section({"section": "naca0012", "te_thickness": 0}).te_thickness < 1e-12)
for deg in (10, -10, 25):
    s = af.section({"section": "naca0012", "flap": {"hinge": 0.7, "deg": deg}})
    tail = 0.5 * (s.coords[0] + s.coords[-1])
    check(f"a flap at {deg} deg turns the trailing edge about the hinge", abs(math.degrees(
        math.atan2(-tail[1], tail[0] - 0.7)) - deg) < 1e-6 and abs(np.hypot(tail[0] - 0.7, tail[1]) - 0.3) < 1e-9, tail.tolist())
    check("  ...the nose untouched, the points spaced with no jump",
          np.allclose(s.coords[80], 0) and np.hypot(*np.diff(s.coords, axis=0).T).max() < 0.03,
          np.hypot(*np.diff(s.coords, axis=0).T).max())
mid = af.blend("naca0012", "naca2416", 0.5)
check("half way from a 0012 to a 2416 is 14% thick and 1% cambered", abs(mid.thickness - 0.14) < 1e-3
      and abs(mid.camber - 0.01) < 1e-3, mid)
check("the ends of a blend are the sections themselves", af.blend("naca0012", "naca2416", 0).name == "NACA 0012"
      and af.blend("naca0012", "naca2416", 1).name == "NACA 2416")

section("what cannot be is said")
for spec, word in (("naca64-215", "6-series"), ("naca63a010", "6-series"), ("clark-y", "no section is called"),
                   ("naca2012", "camber's place"), ("naca0000", "no thickness"), ("naca26012", "second digit"),
                   ("naca0012-69", "tenths"), ({}, "none"), ({"points": [[0, 0], [1, 0]]}, "too few"),
                   ({"points": [[1, 0]] * 40}, "too few"), ({"file": "/nowhere/a.dat"}, "could not be read"),
                   ({"dat": "hello"}, "no line"), ({"points": [[k / 10, 0] for k in range(11)]}, "starting and ending"),
                   ({"points": [[1 - k / 10, 0] for k in range(11)] + [[k / 10, 0] for k in range(1, 11)]}, "encloses nothing"),
                   ({"points": [[1, float("nan")]] * 9}, "not a number"), ({"section": "naca0012", "chord": 3}, "chord"),
                   ({"section": "naca0012", "flap": {"deg": 90}}, "flap.deg"), ({"cst": {"upper": [0.1]}}, "lower"),
                   ({"cst": {"upper": [-0.2], "lower": [0.2]}}, "thickness"), (7, "int")):
    said = why(spec)
    check(f"{str(spec)[:44]}: {word}", word in said, said)
check("n out of range", "points" in why("naca0012", n=3) and "points" in why("naca0012", n=10 ** 7))

raise SystemExit(report(min_checks=70))
