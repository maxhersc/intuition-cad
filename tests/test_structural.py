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

raise SystemExit(report(min_checks=30))
