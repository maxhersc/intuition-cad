"""`simulate("bolts")`'s arithmetic (`kernel/athena_kernel/bolts.py`), no kernel.

Each case is worked by hand in the comment above it; the code is compared with
that arithmetic, not with itself. Then: the same joint turned and moved in
space gives the same margins, a missing figure makes only what needs it NOT
MEASURED, and a range runs the query at its ends through `ranges.py`.
"""
import importlib
import importlib.util
import math
import sys

from _harness import ROOT, check, report, section

# the package without its FreeCAD-importing __init__, as `test_stress_inputs` does
_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
bolts = importlib.import_module("athena_kernel.bolts")

import llm  # noqa: E402
import one_agent  # noqa: E402

SRC = "datasheet: a test figure"


def joint(points, **kw):
    kw.setdefault("source", SRC)
    return bolts.analyse([{"name": f"bolt {i + 1}", "position": tuple(p)}
                          for i, p in enumerate(points)], **kw)


def near(a, b, rel=1e-4):
    return a is not None and abs(a - b) <= rel * max(1.0, abs(b))


def margin(answer, key):
    return answer["checks"][key].get("margin")


def refused(**kw):
    try:
        joint(RECT, axis=(0, 0, 1), **kw)
    except ValueError as exc:
        return str(exc)
    return ""


RECT = [(30, 20, 0), (30, -20, 0), (-30, 20, 0), (-30, -20, 0)]

# ═════════════════════════════════════════════════════════════════════════════
section("Four bolts in a rectangle, eccentric shear: slip governs")
# F = (0, -1000, 0) at (100, 0, 0): torsion M = 100 x -1000 = -100000 N*mm.
# J = 4 (30^2 + 20^2) = 5200. Shear = F/4 + M/J (z x r) = (0,-250) + 19.2308 (ry, -rx).
# r = (30, 20): (384.615, -826.923), |V| = 911.99. r = (-30, 20): (384.615, 326.923),
# |V| = 504.79. No force along z: no tension. mu 0.2, P 5000: capacity 1000 N,
# margin 1000 / 911.99 = 1.09645.
worst = math.hypot(100000 / 5200 * 20, 250 + 100000 / 5200 * 30)
other = math.hypot(100000 / 5200 * 20, 100000 / 5200 * 30 - 250)
got = joint(RECT, axis=(0, 0, 1), preload_n=5000, mu=0.2, force_n=(0, -1000, 0), at=(100, 0, 0))
rows = got["bolts"]
check("the outer bolts carry 912.0 N and the inner 504.8 N",
      near(rows[0]["shear_n"], worst) and near(rows[1]["shear_n"], worst)
      and near(rows[2]["shear_n"], other) and near(worst, 911.99), [r["shear_n"] for r in rows])
check("slip margin is 0.2 x 5000 / 911.99 = 1.0965, at bolt 1",
      near(margin(got, "slip"), 1000 / worst) and got["checks"]["slip"]["bolt"] == "bolt 1"
      and got["checks"]["slip"]["status"] == "holds", got["checks"]["slip"])
check("slip governs and the summary says so first",
      got["governs"] == "slip" and got["summary"].startswith("Closest to its limit: slip, margin 1.1"),
      got["summary"][:200])
check("no bolt is pulled, so separation holds with no margin",
      got["checks"]["separation"]["status"] == "holds" and margin(got, "separation") is None
      and "no bolt is pulled" in got["summary"].lower(), got["summary"])
check("with no strength given the bolt load is NOT MEASURED, naming what it needs",
      got["checks"]["bolt_load"]["status"] == "NOT MEASURED"
      and "stress_area_mm2" in got["checks"]["bolt_load"]["needs"] and got["ok"] is True,
      got["checks"]["bolt_load"])
check("what is not modelled is said", "Not modelled: prying" in got["summary"], got["summary"])
two = joint(RECT, axis=(0, 0, 1), preload_n=5000, mu=0.2, interfaces=2,
            force_n=(0, -1000, 0), at=(100, 0, 0))
check("two slipping faces double the slip margin", near(margin(two, "slip"), 2000 / worst), two["checks"])
low = joint(RECT, axis=(0, 0, 1), preload_n=4000, mu=0.2, force_n=(0, -1000, 0), at=(100, 0, 0),
            stress_area_mm2=20.1)
# 0.2 x 4000 / 911.99 = 0.877; shear stress 911.99 / 20.1 = 45.38 MPa
check("below 1 it FAILS, and the shear the bolt would take is said",
      low["checks"]["slip"]["status"] == "fails" and low["ok"] is False
      and f"{worst / 20.1:.4g} MPa" in low["summary"], low["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("A bracket on a wall: the overturning moment pulls the top bolts")
# Wall face x = 0, the joint opens along +x. Bolts at y = +-30, z = +-40. 500 N down
# at x = 120: M = (120,0,0) x (0,0,-500) = (0, 60000, 0). Each bolt's external
# tension is g z with sum(z^2) = 4 x 1600 = 6400: g = 60000 / 6400 = 9.375 and
# T = +-375 N, the TOP bolts pulled. Shear 125 N each. P = 2000, mu 0.3:
# separation (C unknown) 2000 / 375 = 5.333 at C = 0; slip on a top bolt
# 0.3 x (2000 - 375) / 125 = 3.9 at C = 0, 0.3 x 2000 / 125 = 4.8 at C = 1.
WALL = [(0, 30, 40), (0, -30, 40), (0, 30, -40), (0, -30, -40)]
got = joint(WALL, axis=(1, 0, 0), preload_n=2000, mu=0.3, force_n=(0, 0, -500), at=(120, 0, 0))
rows = got["bolts"]
check("the top bolts are pulled 375 N and the bottom pushed 375 N",
      [round(r["external_tension_n"], 3) for r in rows] == [375, 375, -375, -375], rows)
check("each carries 125 N of shear", all(near(r["shear_n"], 125) for r in rows), rows)
check("separation margin 2000 / 375 = 5.333 at C = 0, unlimited at C = 1",
      near(margin(got, "separation"), 2000 / 375)
      and got["checks"]["separation"]["margin_high"] is None, got["checks"]["separation"])
check("slip margin 3.9 at C = 0 to 4.8 at C = 1",
      near(margin(got, "slip"), 3.9) and near(got["checks"]["slip"]["margin_high"], 4.8),
      got["checks"]["slip"])
check("the two bounds of C are said, not one invented",
      got["C"] is None and "C = 0" in got["summary"] and "C = 1" in got["summary"], got["summary"])
check("the bolt's load runs from P to P + T", rows[0]["bolt_load_n"] == [2000, 2375], rows[0])
# the same, with the positions read 5 mm proud of the face and the face stated
proud = joint([(5, y, z) for _, y, z in WALL], axis=(1, 0, 0), interface_at=(0, 0, 0),
              preload_n=2000, mu=0.3, force_n=(0, 0, -500), at=(120, 0, 0))
check("`interface_at` sets the face the moment is taken on",
      near(margin(proud, "separation"), 2000 / 375) and near(margin(proud, "slip"), 3.9),
      proud["checks"])
staggered = joint([(0, 30, 40), (5, -30, 40), (0, 30, -40), (0, -30, -40)], axis=(1, 0, 0),
                  preload_n=2000, mu=0.3, force_n=(0, 0, -500), at=(120, 0, 0))
check("bolts at different heights with a force along the face need `interface_at`",
      staggered["measured"] is False and "interface_at" in staggered["summary"], staggered["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("Torque to preload")
# F = T / (K d) = 10 N*m x 1000 / (0.2 x 8 mm) = 6250 N
got = joint([(0, 0, 0)], axis=(0, 0, 1), torque_nm=10, nut_factor=0.2, d_mm=8,
            force_n=(0, 0, 100), at=(0, 0, 0))
check("10 N*m on M8 with K 0.2 is 6250 N", near(got["bolts"][0]["preload_n"], 6250),
      got["bolts"][0])
check("the formula and numbers are in the answer",
      "T / (K d) = 10 N*m / (0.2 x d) = 6250 N (d 8 mm)" in got["summary"], got["summary"])
no_k = joint([(0, 0, 0)], axis=(0, 0, 1), torque_nm=10, d_mm=8, force_n=(0, 0, 100), at=(0, 0, 0))
check("a torque with no nut factor: the loads are still given, the margins name it",
      no_k["measured"] and no_k["checks"]["separation"]["status"] == "NOT MEASURED"
      and "nut_factor" in no_k["summary"] or "preload" in no_k["checks"]["separation"]["needs"],
      no_k["summary"])
check("  and the tension is there", near(no_k["bolts"][0]["external_tension_n"], 100), no_k["bolts"])

# ═════════════════════════════════════════════════════════════════════════════
section("One bolt in pure tension with a stated C")
# P 5000, T 2000, C 0.25: bolt 5000 + 500 = 5500; clamp 5000 - 1500 = 3500;
# separation 5000 / 1500 = 3.3333; proof 600 MPa x 20.1 mm2 = 12060 N, /5500 = 2.1927
ONE = dict(axis=(0, 0, 1), preload_n=5000, force_n=(0, 0, 2000), at=(0, 0, 0))
got = joint([(0, 0, 0)], C=0.25, proof_mpa=600, stress_area_mm2=20.1, **ONE)
row = got["bolts"][0]
check("bolt load 5500 N and 3500 N of clamp left",
      row["bolt_load_n"] == [5500, 5500] and row["clamp_left_n"] == [3500, 3500], row)
check("separation margin 3.333 and proof margin 2.193",
      near(margin(got, "separation"), 5000 / 1500) and near(margin(got, "bolt_load"), 12060 / 5500),
      got["checks"])
check("separation is not what governs: the bolt is (2.19 < 3.33)",
      got["governs"] == "bolt_load" and got["ok"] is True, got["summary"])
both = joint([(0, 0, 0)], proof_n=12060, **ONE)
check("without C: bolt load 5000 to 7000, separation 2.5 at C = 0",
      both["bolts"][0]["bolt_load_n"] == [5000, 7000] and near(margin(both, "separation"), 2.5)
      and near(margin(both, "bolt_load"), 12060 / 7000)
      and near(both["checks"]["bolt_load"]["margin_high"], 12060 / 5000), both["checks"])
edge = joint([(0, 0, 0)], axis=(0, 0, 1), preload_n=1000, force_n=(0, 0, 1500), at=(0, 0, 0))
check("a tension past the preload opens only if C is small: NOT DECIDED, not a failure",
      edge["checks"]["separation"]["status"] == "depends on C" and edge["ok"] is None
      and "NOT DECIDED" in edge["summary"], edge["summary"])
opened = joint([(0, 0, 0)], C=0.2, axis=(0, 0, 1), preload_n=1000, force_n=(0, 0, 1500),
               at=(0, 0, 0))
check("at C 0.2 it has opened (1000 / 1200) and the bolt takes all 1500 N",
      opened["checks"]["separation"]["status"] == "fails"
      and near(margin(opened, "separation"), 1000 / 1200)
      and opened["bolts"][0]["bolt_load_n"] == [1500, 1500], opened["bolts"])

# ═════════════════════════════════════════════════════════════════════════════
section("Separation governs")
# four bolts, P 1000, F = (40, 0, 3600) through the centre, mu 0.3: T = 900, shear 10.
# separation 1000 / 900 = 1.111 (C = 0); slip 0.3 x 100 / 10 = 3 (C = 0)
got = joint(RECT, axis=(0, 0, 1), preload_n=1000, mu=0.3, force_n=(40, 0, 3600), at=(0, 0, 0))
check("separation 1.111 governs over slip 3",
      got["governs"] == "separation" and near(margin(got, "separation"), 1000 / 900)
      and near(margin(got, "slip"), 3.0) and got["summary"].startswith("Closest to its limit: separation"),
      got["summary"][:200])

# ═════════════════════════════════════════════════════════════════════════════
section("A moment alone")
# Mz = 1000 N*mm on the rectangle: shear M r / J = 1000 x sqrt(1300) / 5200 = 6.934 N
got = joint(RECT, axis=(0, 0, 1), preload_n=100, mu=0.5, moment_nmm=(0, 0, 1000))
check("a twisting moment gives M r / J = 6.934 N on every bolt",
      all(near(r["shear_n"], 1000 * math.sqrt(1300) / 5200) for r in got["bolts"]), got["bolts"])

# ═════════════════════════════════════════════════════════════════════════════
section("Turned and moved in space: the same margins")


def turn(v):
    """A rotation of 37 deg about (1, 2, 3), by Rodrigues' formula."""
    k = tuple(c / math.sqrt(14) for c in (1, 2, 3))
    c, s = math.cos(math.radians(37)), math.sin(math.radians(37))
    cr = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    d = sum(a * b for a, b in zip(k, v))
    return tuple(v[i] * c + cr[i] * s + k[i] * d * (1 - c) for i in range(3))


def move(p):
    return tuple(a + b for a, b in zip(turn(p), (112.5, -40.0, 7.25)))


ARGS = dict(preload_n=2000, mu=0.3, C=0.3, proof_n=9000, moment_nmm=(4000, -7000, 9000))
F, AT = (150.0, -300.0, 400.0), (20.0, 70.0, 55.0)
flat = joint(RECT, axis=(0, 0, 1), force_n=F, at=AT, **ARGS)
moved = joint([move(p) for p in RECT], axis=turn((0, 0, 1)), force_n=turn(F), at=move(AT),
              **{**ARGS, "moment_nmm": turn(ARGS["moment_nmm"])})
errs = [abs(flat["bolts"][i][k] - moved["bolts"][i][k]) for i in range(4)
        for k in ("shear_n", "external_tension_n", "slip_margin", "load_margin")]
check("every bolt's shear, tension and margins are unchanged", max(errs) < 2e-4, max(errs))
check("and so are the governing margins",
      all(near(margin(flat, k), margin(moved, k)) for k in ("slip", "separation", "bolt_load")),
      (flat["checks"], moved["checks"]))
# the moment about the face's x and y axes is really carried: sum(r x T n) = M in plane
M = [ARGS["moment_nmm"][i] + (AT[1] * F[2] - AT[2] * F[1], AT[2] * F[0] - AT[0] * F[2],
                              AT[0] * F[1] - AT[1] * F[0])[i] for i in range(3)]
T = [r["external_tension_n"] for r in flat["bolts"]]
check("the tensions add to the force and balance the moment in the face",
      near(sum(T), F[2]) and near(sum(t * p[1] for t, p in zip(T, RECT)), M[0])
      and near(-sum(t * p[0] for t, p in zip(T, RECT)), M[1]), (T, M))

# ═════════════════════════════════════════════════════════════════════════════
section("What a bolt pattern cannot carry")
line = joint([(-20, 0, 0), (20, 0, 0)], axis=(0, 0, 1), preload_n=1000, mu=0.2,
             moment_nmm=(500, 0, 0))
check("two bolts in a line, moment about the line: no tension is invented",
      line["checks"]["separation"]["status"] == "NOT MEASURED"
      and "overturning" in line["summary"], line["summary"])
across = joint([(-20, 0, 0), (20, 0, 0)], axis=(0, 0, 1), preload_n=1000, mu=0.2,
               moment_nmm=(0, 800, 0))
check("  about the other axis it is carried: 800 / 40 = 20 N each, opposite",
      sorted(r["external_tension_n"] for r in across["bolts"]) == [-20, 20], across["bolts"])
single = joint([(0, 0, 0)], axis=(0, 0, 1), preload_n=1000, mu=0.2, force_n=(0, 0, 10),
               at=(0, 0, 0), moment_nmm=(0, 0, 500))
check("one bolt cannot resist a twist by shear: slip is NOT MEASURED, separation is",
      single["checks"]["slip"]["status"] == "NOT MEASURED"
      and single["checks"]["separation"]["status"] == "holds" and single["ok"] is None,
      single["summary"])
counted = bolts.analyse([{"name": f"bolt {i}", "position": None} for i in range(4)],
                        axis=(0, 0, 1), preload_n=1000, mu=0.2, force_n=(100, 0, 400),
                        source=SRC, counted=True)
check("a count shares a central force equally and says that is assumed",
      all(near(r["shear_n"], 25) and near(r["external_tension_n"], 100) for r in counted["bolts"])
      and "only a `count`" in counted["summary"].lower().replace("Only", "only"), counted["summary"])
counted = bolts.analyse([{"name": "b", "position": None}] * 4, axis=(0, 0, 1), preload_n=1000,
                        force_n=(100, 0, 0), at=(0, 0, 50), source=SRC, counted=True)
check("  with `at` it needs positions", counted["measured"] is False
      and "positions" in counted["summary"], counted["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("Missing figures, sources, refusals, creep")
FULL = dict(axis=(0, 0, 1), preload_n=5000, mu=0.2, force_n=(0, -1000, 500), at=(100, 0, 0))


def without(name):
    return joint(RECT, **{k: v for k, v in FULL.items() if k != name})


got = without("mu")
check("no mu: slip NOT MEASURED naming it; separation still measured",
      got["checks"]["slip"] == {"status": "NOT MEASURED", "needs": "`mu`"}
      and got["checks"]["separation"]["status"] == "holds", got["checks"])
got = without("preload_n")
check("no preload: the bolts' loads are given and the margins name it",
      got["measured"] and got["bolts"][0]["shear_n"] > 0 and "preload_n" in got["summary"]
      or "the preload" in got["summary"], got["summary"])
for name in ("axis", "at", "force_n"):
    got = without(name)
    check(f"no {name}: NOT MEASURED naming it",
          got["measured"] is False and f"`{name}`" in got["summary"], got["summary"])
own = joint(RECT, source=None, preload_source="guess: a feel", mu_source=SRC, force_source=SRC,
            **FULL)
check("a guessed and an untagged figure are used and named",
      own["guessed"] == ["preload_n"] and "preload_n 5000" in own["summary"], own["summary"])
own = joint(RECT, source=None, **FULL)
check("  no source at all is the caller's own estimate",
      set(own["guessed"]) == {"preload_n", "mu", "force_n"}, own["guessed"])
check("a preload and a torque together are refused",
      "not both" in refused(preload_n=1, torque_nm=1))
check("a C above 1 is refused", "0 to 1" in refused(C=1.5))
check("no interfaces is refused", "1 or more" in refused(interfaces=0))
creep = joint(RECT, plastics=[("Bracket", "petg")], **FULL)
check("a clamped plastic is said to creep, with no factor",
      "Bracket is petg, a plastic" in creep["summary"] and "no factor" in creep["summary"]
      and near(margin(creep, "slip"), margin(joint(RECT, **FULL), "slip")), creep["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("Ranges, through `simulate` and ranges.py")
seen = []


def measure(query, **args):
    seen.append(args)
    positions = args.pop("positions")
    return bolts.analyse([{"name": f"bolt {i + 1}", "position": tuple(p)}
                          for i, p in enumerate(positions)], **args)


real, llm.measure = llm.measure, measure
me = one_agent._Run.__new__(one_agent._Run)
me.sess = None


def simulate(mu):
    return me.simulate({"query": "bolts", "args": {
        "positions": [list(p) for p in RECT], "axis": [0, 0, 1], "preload_n": 5000,
        "mu": mu, "force_n": [0, -1000, 0], "at": [100, 0, 0], "source": SRC}})


try:
    text, bad = simulate({"range": [0.2, 0.4]})
    check("both ends of mu are run and it holds at both",
          not bad and [a["mu"] for a in seen] == [0.2, 0.4] and "HOLDS AT BOTH ENDS" in str(text)
          and "slip holds (margin 1.097)" in str(text), str(text))
    check("the range's source is said", "mu 0.2..0.4 [datasheet: a test figure]" in str(text),
          str(text))
    text, _ = simulate({"range": [0.1, 0.3]})
    check("a range that crosses 1 depends on the value", "DEPENDS ON THE VALUE" in str(text),
          str(text))
    text, _ = simulate({"range": [0.05, 0.1]})
    check("below 1 at both ends fails at both", "FAILS AT BOTH ENDS" in str(text), str(text))
finally:
    llm.measure = real

raise SystemExit(report(min_checks=40))
