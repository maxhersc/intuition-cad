"""The arithmetic of the machine-testing queries, with no kernel.

`kernel/athena_kernel/structural.py` imports nothing of FreeCAD, so it is
loaded by path and tested here on any machine. Every case has an answer worked
out by hand (a unit square's margin, a lever, a source tag), and each check was
broken on purpose: the list is in the commit that added it.
"""
import importlib.util
import math

from _harness import ROOT, check, report, section

_spec = importlib.util.spec_from_file_location(
    "athena_structural", ROOT / "kernel" / "athena_kernel" / "structural.py")
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)


def raises(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        return str(exc)
    return ""


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) <= tol


# ═════════════════════════════════════════════════════════════════════════════
section("Sources: a stated number says where it came from")

check("a datasheet source is read", S.parse_source("datasheet: SG90 page", "x")
      == ("datasheet", "datasheet: SG90 page"))
check("a bare tag is a source", S.parse_source("guess", "x")[0] == "guess")
check("the tag is case-blind", S.parse_source("Brief: the user", "x")[0] == "brief")
check("no source is refused and says what to give",
      "needs a `source`" in raises(S.parse_source, "", "the payload")
      and "the payload" in raises(S.parse_source, None, "the payload"))
check("a free-text source is refused", "must start with one of"
      in raises(S.parse_source, "I think it is about 9 g", "x"))
check("a tag in the middle of the text does not count",
      bool(raises(S.parse_source, "see datasheet", "x")))
check("a number is read, a bool and text are not",
      S.number("3.5", "n") == 3.5 and bool(raises(S.number, True, "n"))
      and bool(raises(S.number, "abc", "n")) and bool(raises(S.number, None, "n")))
check("nan and infinity are refused",
      bool(raises(S.number, float("nan"), "n"))
      and bool(raises(S.number, float("inf"), "n")))
check("positive and non-negative bounds are held",
      bool(raises(S.number, 0, "n", positive=True))
      and bool(raises(S.number, -1, "n", nonneg=True))
      and S.number(0, "n", nonneg=True) == 0)
check("a point is three numbers", S.point([1, 2, 3], "p") == (1, 2, 3)
      and bool(raises(S.point, [1, 2], "p")) and bool(raises(S.point, "xyz", "p")))

# ═════════════════════════════════════════════════════════════════════════════
section("Mass: the centre of several masses")

total, centre = S.combine([(100.0, (0, 0, 0)), (300.0, (40, 0, 0))])
check("a 100 g and a 300 g mass 40 mm apart balance 30 mm from the first",
      near(total, 400) and near(centre[0], 30) and near(centre[1], 0), centre)
total, centre = S.combine([(10.0, (1, 2, 3))])
check("one mass is its own centre", centre == (1, 2, 3) and total == 10)
check("no mass has no centre", S.combine([]) == (0.0, None))
check("a weight is grams over a thousand times g",
      near(S.weight_n(1000.0), 9.80665))

# ═════════════════════════════════════════════════════════════════════════════
section("Statics: the load on a joint")

# A 100 g mass 200 mm out along +x from a joint at the origin whose axis is +y,
# weight along -z: r x F = (200,0,0) x (0,0,-0.98) = (0, 196.1, 0): +y.
w = S.weight_n(100.0)
tau = S.joint_load("revolute", (0, 0, 0), (0, 1, 0), [((200, 0, 0), (0, 0, -w))])
check("a weight 200 mm out loads a +y axis by m g r, 0.196 N.m",
      near(tau, w * 0.2, 1e-12) and near(tau, 0.196133, 1e-6), tau)
check("the same weight on the other side of the axis loads it the other way",
      near(S.joint_load("revolute", (0, 0, 0), (0, 1, 0),
                        [((-200, 0, 0), (0, 0, -w))]), -w * 0.2, 1e-12))
check("a weight straight under the axis loads it by nothing",
      near(S.joint_load("revolute", (0, 0, 0), (0, 1, 0),
                        [((0, 0, -200), (0, 0, -w))]), 0, 1e-12))
check("the lever is measured from the joint's origin, not from zero",
      near(S.joint_load("revolute", (100, 0, 0), (0, 1, 0),
                        [((300, 0, 0), (0, 0, -w))]), w * 0.2, 1e-12))
check("the lever is the part of the offset across the axis",
      near(S.joint_load("revolute", (0, 0, 0), (0, 0, 1),
                        [((200, 0, 0), (0, 0, -w))]), 0, 1e-12))
check("two loads add",
      near(S.joint_load("revolute", (0, 0, 0), (0, 1, 0),
                        [((200, 0, 0), (0, 0, -w)), ((100, 0, 0), (0, 0, -w))]),
           w * 0.3, 1e-12))
check("a slider holds the force along its axis, in newtons",
      near(S.joint_load("slider", (0, 0, 0), (0, 0, 1),
                        [((5, 5, 5), (0, 0, -w)), ((9, 9, 9), (3, 0, 0))]), -w))

# What the joint's bearing or guide carries besides what drives it (2026-12-04:
# a turntable's servo output carried a whole arm's overturning moment and no
# answer said so). 10 N down at (100, 30, 0), axis +y through the origin:
# r x F = (30*-10, -(100*-10), 0) = (-300, 1000, 0) N*mm: 1.0 N.m about the
# axis (the drive), 0.3 N.m across it (bending); 10 N across, 0 along.
c = S.joint_carried((0, 0, 0), (0, 1, 0), [((100, 30, 0), (0, 0, -10.0))])
check("carried: the force across the axis and along it, in N",
      near(c["force_across_n"], 10.0, 1e-12) and near(c["force_along_n"], 0.0, 1e-12), c)
check("carried: the moment across the axis (bending) about the joint's origin, N.m",
      near(c["moment_across_nm"], 0.3, 1e-12), c)
check("carried: the moment about the axis is the drive torque joint_load gives",
      near(c["moment_along_nm"], 1.0, 1e-12)
      and near(c["moment_along_nm"], S.joint_load("revolute", (0, 0, 0), (0, 1, 0),
                                                     [((100, 30, 0), (0, 0, -10.0))]), 1e-12), c)
y = S.joint_carried((0, 0, 0), (0, 0, 1), [((200, 0, 50), (0, 0, -w))])
check("a vertical axis with a weight out to the side: no drive torque, all of the "
      "weight along the axis, m g r across it",
      near(y["moment_along_nm"], 0, 1e-12) and near(y["force_along_n"], -w, 1e-12)
      and near(y["force_across_n"], 0, 1e-12) and near(y["moment_across_nm"], w * 0.2, 1e-12), y)

# ═════════════════════════════════════════════════════════════════════════════
section("Support polygon: the hull and the margin")

square = [(0, 0), (40, 0), (40, 40), (0, 40), (20, 20), (20, 0), (40, 20)]
hull = S.convex_hull(square)
check("the hull of a square with inner and edge points is its four corners",
      sorted(hull) == [(0, 0), (0, 40), (40, 0), (40, 40)], hull)
check("two points and a line have no area",
      len(S.convex_hull([(0, 0), (1, 1)])) == 2
      and len(S.convex_hull([(0, 0), (1, 1), (2, 2)])) == 2)
check("a margin inside is the distance to the nearest edge",
      near(S.signed_margin((30, 20), hull), 10) and near(S.signed_margin((20, 20), hull), 20))
check("a point on an edge has margin 0", near(S.signed_margin((40, 17), hull), 0))
check("outside is negative, by the distance to the edge",
      near(S.signed_margin((43, 20), hull), -3))
check("outside past a corner is the distance to the corner",
      near(S.signed_margin((43, 44), hull), -5))
check("a hull with no area is never inside",
      S.signed_margin((1, 1), [(0, 0), (4, 0)]) < 0)
check("an empty hull is refused", bool(raises(S.signed_margin, (0, 0), [])))
check("the hull does not depend on the order of the points",
      sorted(S.convex_hull(list(reversed(square)))) == sorted(hull))
check("the margin is the same turned 45 degrees",
      near(S.signed_margin((0, 0), S.convex_hull(
          [(math.cos(a) * 10 * 2 ** 0.5, math.sin(a) * 10 * 2 ** 0.5)
           for a in (math.pi / 4 + k * math.pi / 2 for k in range(4))])), 10, 1e-9))



# ═════════════════════════════════════════════════════════════════════════════
section("Sections: area and second moment, from the textbook")

rect = S.section_props({"rect": [10, 10]})
check("a 10 x 10 mm bar: I = b h^3 / 12 = 833.33 mm4, c = 5, A = 100",
      near(rect["i_mm4"], 10000 / 12, 1e-9) and rect["c_mm"] == 5 and rect["area_mm2"] == 100)
flat = S.section_props({"rect": [20, 5]})
check("a 20 x 5 mm flat bent across its 5 mm depth: I = 20 x 125 / 12 = 208.3 mm4, also its weak axis",
      near(flat["i_mm4"], 20 * 125 / 12, 1e-9) and near(flat["i_min_mm4"], 20 * 125 / 12, 1e-9))
upright = S.section_props({"rect": [5, 20]})
check("the same flat on edge (depth 20): bending I = 5 x 8000 / 12 = 3333 mm4, but its weak axis is still 208.3",
      near(upright["i_mm4"], 5 * 8000 / 12, 1e-9) and near(upright["i_min_mm4"], 20 * 125 / 12, 1e-9))
check("a 10 mm round bar: I = pi d^4 / 64 = 490.87 mm4", near(S.section_props({"circle": 10})["i_mm4"],
      math.pi * 10 ** 4 / 64, 1e-9))
tube = S.section_props({"tube": [20, 16]})
check("the 20 / 16 mm tube of SIMULATION.md: I = 4637 mm4 (4636.6)",
      near(tube["i_mm4"], math.pi * (20 ** 4 - 16 ** 4) / 64, 1e-9) and round(tube["i_mm4"]) == 4637, tube)
check("and its area is pi (20^2 - 16^2) / 4 = 113.1 mm2", near(tube["area_mm2"], 113.097, 1e-3))
check("a 24 / 20 tube (same 2 mm wall) is 1.82 times as stiff, the note's figure",
      near(S.section_props({"tube": [24, 20]})["i_mm4"] / tube["i_mm4"], 1.8187, 1e-3))
check("a section must be one kind", "one of" in raises(S.section_props, {"rect": [1, 1], "circle": 2})
      and "one of" in raises(S.section_props, [10]))
check("an unknown kind is refused", "no kind" in raises(S.section_props, {"hexagon": 5}))
check("a rect needs two sizes above 0", bool(raises(S.section_props, {"rect": [10]}))
      and bool(raises(S.section_props, {"rect": [10, 0]})))
check("a tube with a bore as big as its outside is refused",
      "smaller" in raises(S.section_props, {"tube": [10, 10]}))

# ═════════════════════════════════════════════════════════════════════════════
section("Beams: the textbook cases, 10 x 10 mm steel bar, 100 mm, E = 200 GPa")

SEC = {"rect": [10, 10]}
EI = 200000 * 10000 / 12            # N.mm2
SRC = "datasheet: textbook steel"


def b(case, **kw):
    return S.beam(case, 100, SEC, 200, SRC, yield_mpa=250, **kw)


tip = b("cantilever_tip", load_n=100)
check("SIMULATION.md's worked example: a 100 N tip load on the cantilever deflects 0.200 mm",
      near(tip["deflection_mm"], 0.2, 1e-9), tip["deflection_mm"])
check("its fixed-end moment is P L = 10000 N.mm and the stress M c / I = 60 MPa",
      near(tip["max_moment_nmm"], 10000) and near(tip["max_bending_stress_mpa"], 60, 1e-9), tip)
check("the safety factor against 250 MPa is 4.17", near(tip["safety_factor"], 250 / 60, 1e-9))
check("the reaction is the load and a moment P L", near(tip["reactions"]["force_n"], 100)
      and near(tip["reactions"]["moment_nmm"], 10000))
check("the answer writes the formula and the numbers in words",
      "P L^3 / 3 E I" in tip["summary"] and "0.2 mm" in tip["summary"]
      and "datasheet: textbook steel" in tip["summary"] and "(nominal)" in tip["summary"], tip["summary"])
check("cantilever, uniform 1 N/mm: w L^4 / 8 E I = 0.075 mm, M = w L^2 / 2 = 5000",
      near(b("cantilever_udl", load_n_per_mm=1)["deflection_mm"], 1e8 / (8 * EI), 1e-12)
      and near(b("cantilever_udl", load_n_per_mm=1)["deflection_mm"], 0.075, 1e-9)
      and near(b("cantilever_udl", load_n_per_mm=1)["max_moment_nmm"], 5000))
ss = b("supported_center", load_n=100)
check("simply supported, 100 N at the middle: P L^3 / 48 E I = 0.0125 mm, M = P L / 4 = 2500, 15 MPa",
      near(ss["deflection_mm"], 0.0125, 1e-9) and near(ss["max_moment_nmm"], 2500)
      and near(ss["max_bending_stress_mpa"], 15, 1e-9) and near(ss["reactions"]["each_end_n"], 50), ss)
check("simply supported, uniform 1 N/mm: 5 w L^4 / 384 E I = 0.0078125 mm, M = w L^2 / 8",
      near(b("supported_udl", load_n_per_mm=1)["deflection_mm"], 0.0078125, 1e-9)
      and near(b("supported_udl", load_n_per_mm=1)["max_moment_nmm"], 1250))
check("fixed at both ends, 100 N at the middle: P L^3 / 192 E I = 0.003125 mm, M = P L / 8",
      near(b("fixed_center", load_n=100)["deflection_mm"], 0.003125, 1e-9)
      and near(b("fixed_center", load_n=100)["max_moment_nmm"], 1250))
check("fixed at both ends, uniform 1 N/mm: w L^4 / 384 E I = 0.0015625 mm, M = w L^2 / 12",
      near(b("fixed_udl", load_n_per_mm=1)["deflection_mm"], 0.0015625, 1e-9)
      and near(b("fixed_udl", load_n_per_mm=1)["max_moment_nmm"], 1e4 / 12, 1e-9))
check("the stiffer 20 / 16 tube bends less than the bar in the same ratio as its I",
      near(S.beam("cantilever_tip", 100, {"tube": [20, 16]}, 200, SRC, load_n=100)["deflection_mm"],
           1e8 / (3 * 200000 * tube["i_mm4"]), 1e-9))
check("a deflection scales as the cube of the length",
      near(S.beam("cantilever_tip", 200, SEC, 200, SRC, load_n=100)["deflection_mm"], 0.2 * 8, 1e-9))
check("and the stress as the load", near(S.beam("cantilever_tip", 100, SEC, 200, SRC,
      load_n=50)["max_bending_stress_mpa"], 30, 1e-9))
check("with no yield given there is no safety factor and the summary says so",
      S.beam("cantilever_tip", 100, SEC, 200, SRC, load_n=100)["safety_factor"] is None
      and "no yield given" in S.beam("cantilever_tip", 100, SEC, 200, SRC, load_n=100)["summary"])

# Self weight: steel 7.85 g/cm3, area 100 mm2: 0.785 g/mm... w = 7.85e-3 g/mm3 x 100 mm2
# = 0.785 g per mm = 0.000785 kg/mm x g = 0.0076979 N/mm.
sw = S.beam("cantilever_tip", 100, SEC, 200, SRC, load_n=100, self_weight=True, density_g_cm3=7.85)
w_self = 7.85 / 1000 * 100 / 1000 * S.G      # g/cm3 -> g/mm3, x area -> g/mm, -> kg/mm, x g: N per mm
check("its own weight adds w L^4 / 8 E I and w L^2 / 2 by superposition",
      near(sw["inputs"]["self_weight_n_per_mm"], w_self, 1e-12)
      and near(sw["deflection_mm"], 0.2 + w_self * 1e8 / (8 * EI), 1e-12)
      and near(sw["max_moment_nmm"], 10000 + w_self * 1e4 / 2, 1e-9), sw)
check("self weight with no density is refused", "needs a density" in raises(
      S.beam, "cantilever_tip", 100, SEC, 200, SRC, load_n=100, self_weight=True))

short = S.beam("cantilever_tip", 30, SEC, 200, SRC, load_n=100)
check("a stubby beam (3 times its depth) warns that shear is ignored and the deflection reads low",
      any("reads LOW" in w for w in short["warnings"]) and "reads LOW" in short["summary"], short["warnings"])
check("a slender one does not", not tip["warnings"], tip["warnings"])
huge = S.beam("cantilever_tip", 1000, {"rect": [10, 5]}, 200, SRC, load_n=500)
check("a deflection over a tenth of the span warns the linear theory fails and is not reliable",
      any("no longer holds" in w for w in huge["warnings"]) and huge["reliable"] is False, huge["warnings"])
check("a guessed source is printed as a guess",
      "own estimate" in S.beam("cantilever_tip", 100, SEC, 200, "guess", load_n=100)["summary"]
      and S.beam("cantilever_tip", 100, SEC, 200, "guess", load_n=100)["guessed"] is True)

check("no source is refused", "needs a `source`" in raises(S.beam, "cantilever_tip", 100, SEC, 200, "", load_n=100))
check("a free-text source is refused", "must start with" in raises(S.beam, "cantilever_tip", 100, SEC, 200,
      "steel, I think", load_n=100))
check("a point case with a line load is refused and says which to give",
      "`load_n` (N)" in raises(S.beam, "cantilever_tip", 100, SEC, 200, SRC, load_n_per_mm=1))
check("a line-load case with a point load is refused",
      "`load_n_per_mm`" in raises(S.beam, "supported_udl", 100, SEC, 200, SRC, load_n=10))
check("an unknown case lists the cases", "cantilever_tip" in raises(S.beam, "propped", 100, SEC, 200, SRC, load_n=1))
check("a zero length, modulus or load is refused",
      bool(raises(S.beam, "cantilever_tip", 0, SEC, 200, SRC, load_n=1))
      and bool(raises(S.beam, "cantilever_tip", 100, SEC, 0, SRC, load_n=1))
      and bool(raises(S.beam, "cantilever_tip", 100, SEC, 200, SRC, load_n=0)))

# ═════════════════════════════════════════════════════════════════════════════
section("Buckling: Euler, and where it stops holding")


def col(**kw):
    kw.setdefault("end", "pinned")
    return S.buckle(500, SEC, 200, SRC, yield_mpa=250, **kw)


pin = col()
check("a 10 x 10 x 500 mm bar, pinned: pi^2 E I / L^2 = 6579.7 N",
      near(pin["critical_load_n"], math.pi ** 2 * EI / 500 ** 2, 1e-6)
      and round(pin["critical_load_n"], 1) == 6579.7, pin["critical_load_n"])
check("fixed-free is a quarter of it (K = 2), fixed-fixed four times (K = 0.5), fixed-pinned 1 / 0.49",
      near(col(end="fixed_free")["euler_load_n"], pin["euler_load_n"] / 4, 1e-6)
      and near(col(end="fixed_fixed")["euler_load_n"], pin["euler_load_n"] * 4, 1e-6)
      and near(col(end="fixed_pinned")["euler_load_n"], pin["euler_load_n"] / 0.49, 1e-6))
check("but fixed-fixed (slenderness 86.6) and fixed-pinned (121.2) are BELOW the limit: Euler is not a result there",
      col(end="fixed_fixed")["euler_valid"] is False and col(end="fixed_fixed")["critical_load_n"] is None
      and col(end="fixed_pinned")["euler_valid"] is False and col(end="fixed_free")["euler_valid"] is True)
check("an explicit K is used", near(col(k=1.2, end=None)["critical_load_n"], pin["critical_load_n"] / 1.44, 1e-6))
check("slenderness K L / r = 500 / 2.8868 = 173.2, above the limit pi sqrt(2E / yield) = 125.66",
      near(pin["slenderness"], 500 / math.sqrt(10000 / 12 / 100), 1e-9)
      and near(pin["slenderness_limit"], math.pi * math.sqrt(2 * 200000 / 250), 1e-9)
      and pin["euler_valid"] is True, pin)
check("the factor on a 3000 N load is 2.19", near(col(load_n=3000)["factor"], pin["critical_load_n"] / 3000, 1e-9))
check("the summary says Euler holds and gives the load",
      "Euler holds" in pin["summary"] and "6579.7" in pin["summary"], pin["summary"])
stub = S.buckle(100, SEC, 200, SRC, yield_mpa=250, load_n=1000)
check("a 100 mm bar (slenderness 34.6) is BELOW the limit: Euler is not given as a result",
      stub["euler_valid"] is False and stub["critical_load_n"] is None and "factor" not in stub
      and near(stub["yield_load_n"], 25000), stub)
check("and the summary says it yields before it buckles and the yield load is only an upper bound",
      "BELOW" in stub["summary"] and "upper bound only" in stub["summary"], stub["summary"])
noy = S.buckle(500, SEC, 200, SRC)
check("without a yield stress Euler cannot be judged: no result, and the summary says why",
      noy["euler_valid"] is None and noy["critical_load_n"] is None
      and "NOT a result" in noy["summary"], noy)
flat_col = S.buckle(500, {"rect": [20, 5]}, 200, SRC, yield_mpa=250)
check("a flat bar buckles about its WEAKER axis: I = 20 x 5^3 / 12",
      near(flat_col["second_moment_mm4"], 20 * 125 / 12, 1e-9), flat_col)
check("a column needs a known end and a source",
      "one of" in raises(S.buckle, 500, SEC, 200, SRC, end="welded")
      and "needs a `source`" in raises(S.buckle, 500, SEC, 200, ""))

# ═════════════════════════════════════════════════════════════════════════════
section("A section from triangles: the moments, exact for the triangles")

sq = S.triangle_moments([((0, 0), (10, 0), (10, 10)), ((0, 0), (10, 10), (0, 10))])
check("a 10 x 10 square as two triangles: A = 100, centroid (5, 5), I = 833.33 about each axis",
      near(sq["area"], 100) and near(sq["cu"], 5) and near(sq["cv"], 5)
      and near(sq["iu"], 10000 / 12, 1e-9) and near(sq["iv"], 10000 / 12, 1e-9)
      and near(sq["puv"], 0, 1e-9), sq)
far = S.triangle_moments([((100, 200), (110, 200), (110, 210)), ((100, 200), (110, 210), (100, 210))])
check("moved 100 and 200 mm away it has the same moments (they are about its own centroid)",
      near(far["iu"], 10000 / 12, 1e-6) and near(far["cu"], 105) and near(far["cv"], 205), far)
bar = S.triangle_moments([((0, 0), (20, 0), (20, 5)), ((0, 0), (20, 5), (0, 5))])
check("a 20 wide x 5 deep bar: I about the u axis (load along v) = 20 x 125 / 12, the other 5 x 8000 / 12",
      near(bar["iv"], 20 * 125 / 12, 1e-9) and near(bar["iu"], 5 * 8000 / 12, 1e-9), bar)
tri = S.triangle_moments([((0, 0), (30, 0), (0, 30))])
check("a right triangle 30 x 30: I = b h^3 / 36 = 22500 and the product of inertia -b^2 h^2 / 72",
      near(tri["iu"], 22500, 1e-6) and near(tri["iv"], 22500, 1e-6) and near(tri["puv"], -11250, 1e-6), tri)
check("its weaker principal moment is 22500 - 11250 = 11250",
      near(S.principal_min(tri["iu"], tri["iv"], tri["puv"]), 11250, 1e-6))
check("a symmetric section's principal minimum is its smaller moment",
      near(S.principal_min(bar["iu"], bar["iv"], 0), min(bar["iu"], bar["iv"]), 1e-9))
check("no triangles is refused", "no area" in raises(S.triangle_moments, []))
meas = S.section_props({"measured": {"area_mm2": 100, "i_mm4": 833.3, "i_min_mm4": 833.3,
                                     "c_mm": 5, "depth_mm": 10, "text": "from a body"}})
check("a measured section is passed through with its text", meas["i_mm4"] == 833.3 and meas["text"] == "from a body")
check("a measured section missing a number is refused",
      "measured needs" in raises(S.section_props, {"measured": {"area_mm2": 1}}))

raise SystemExit(report(min_checks=90))
