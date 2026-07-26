"""Does the design knowledge agree with itself?

Every number here is read by a planner choosing dimensions AND by a reviewer
judging them. When two parts of the knowledge disagree, the two agents reach
opposite conclusions from the same source, and the reviewer rejects a correct
part — which is not hypothetical: it happened in a real run, where a mug handle
sized correctly for two fingers was reported as too small because the rule did
not say which dimension it governed.

So this checks the tables arithmetically against the rules they are supposed to
obey. Two contradictions it was written to catch:

  * the general H/Ø ranges were tighter than the family table they govern, so a
    mug at Ø95 x H90 (0.95) satisfied its family entry and violated the vessel
    rule (1.0–1.4) at the same time;
  * "free-standing objects need a base >= 0.5 x their height" was violated by
    every tall vessel in the table — a bottle is 0.24 — so the rule would have
    pushed the planner towards squat, wrong-looking bottles or produced false
    stance failures on correct ones.

The family table holds real measured ranges, so where the two disagree the
table wins and the rule is what gets fixed.
"""

import re

from _harness import check, report, section

from agents.design_knowledge import (
    DESIGN_DERIVATION, PROCESS_RULES, PROPORTION, PROPORTION_LIBRARY)

# ── the ranges the general rules now state ───────────────────────────────────
def rule_range(label):
    m = re.search(rf"{label}\s+H/Ø\s+([\d.]+)[–-]([\d.]+)", PROPORTION)
    return (float(m.group(1)), float(m.group(2))) if m else None


MUGLIKE = rule_range(r"mug-like \(handled, squat\)")
TALL = rule_range(r"tall cup / tumbler / holder")
BOWL = rule_range("bowl")
NECKED = rule_range(r"bottle / vase \(necked\)")

section("the per-class ratios were actually parsed")
for label, rng in (("mug-like", MUGLIKE), ("tall cup", TALL),
                   ("bowl", BOWL), ("necked", NECKED)):
    check(f"a {label} H/Ø range is stated", rng is not None, str(rng))

# ── families, with the rule each is meant to satisfy ─────────────────────────
#: family -> (Ø min, Ø max), (H min, H max), governing range
FAMILIES = {
    "Coffee mug":  ((80, 95),   (90, 105),  MUGLIKE),
    "Tumbler/cup": ((70, 80),   (100, 140), TALL),
    "Pen cup":     ((70, 90),   (90, 110),  TALL),
    "Bowl":        ((140, 180), (60, 80),   BOWL),
    "Bottle":      ((60, 75),   (200, 250), NECKED),
}
# Vase is deliberately absent: its diameter is defined RELATIVE to its height
# (widest = 0.35–0.5 x H), so H/Ø is 2.0–2.86 regardless of size and cannot be
# derived from independent min/max pairs the way the others can.
VASE_RATIO = (1 / 0.5, 1 / 0.35)

section("family ranges fit inside the general ratio they are governed by")
for name, ((d_lo, d_hi), (h_lo, h_hi), rng) in FAMILIES.items():
    if rng is None:
        continue
    lo_ratio, hi_ratio = h_lo / d_hi, h_hi / d_lo
    ok = rng[0] <= lo_ratio and hi_ratio <= rng[1]
    check(f"{name}: H/Ø {lo_ratio:.2f}–{hi_ratio:.2f} within {rng[0]}–{rng[1]}",
          ok, "" if ok else "the table and the rule disagree — fix the RULE, "
                            "the table holds measured values")

check(f"Vase: H/Ø {VASE_RATIO[0]:.2f}–{VASE_RATIO[1]:.2f} within "
      f"{NECKED[0]}–{NECKED[1]}" if NECKED else "Vase ratio",
      NECKED is not None and NECKED[0] <= VASE_RATIO[0] and VASE_RATIO[1] <= NECKED[1])

section("the stability rule is true of the objects it governs")
# base width / height at the least favourable end of each family's range.
STANDING = {
    "Coffee mug":  ((80, 95),   (90, 105)),
    "Tumbler/cup": ((70, 80),   (100, 140)),
    "Vase":        ((105, 150), (150, 300)),   # widest = 0.35–0.5 x H
    "Bottle":      ((60, 75),   (200, 250)),
    "Pen cup":     ((70, 90),   (90, 110)),
}
worst = {n: d_lo / h_hi for n, ((d_lo, _), (_, h_hi)) in STANDING.items()}

check("the rule no longer demands base >= 0.5 x height",
      "≥ 0.5 × their height" not in PROPORTION
      and "base ≥ 0.5 x height" not in PROPORTION)
floor = re.search(r"base width ÷ height ≥ ([\d.]+)", PROPORTION)
check("a stability floor is stated", floor is not None,
      floor.group(1) if floor else "none")
if floor:
    threshold = float(floor.group(1))
    for name, ratio in sorted(worst.items()):
        # Tall vessels must be named as legitimate exceptions rather than
        # silently failing the floor.
        if ratio >= threshold:
            check(f"{name}: {ratio:.2f} meets the {threshold} floor", True)
        else:
            named = name.split("/")[0].lower() in PROPORTION.lower()
            check(f"{name}: {ratio:.2f} is below {threshold} — named as legitimate",
                  named, "a real object the rule would otherwise fail must be "
                         "called out by name in the rule")

section("the exceptions carry their real numbers")
for obj, approx in (("bottle", 0.25), ("vase", 0.35)):
    m = re.search(rf"{obj} is ~([\d.]+)", PROPORTION)
    check(f"{obj} exception states a figure", m is not None,
          m.group(1) if m else "none")
    if m:
        stated, actual = float(m.group(1)), worst[obj.capitalize()]
        check(f"  ...and it matches the table ({actual:.2f})",
              abs(stated - actual) <= 0.06, f"stated {stated}, table {actual:.2f}")

section("the corner-radius rule agrees with the families that state one")
# The rule said R = 0.15–0.25 x the shorter face, which on any real enclosure
# face (60–100) demands R9–25 while the table said R3–5. Both could not be
# followed. The rule was the wrong one: real enclosures are ~R3–8, i.e. roughly
# 0.05–0.12 x. It had been written for small parts and applied to everything.
from agents.design_knowledge import EDGE_TREATMENT  # noqa: E402

frac = re.search(r"corner R = ([\d.]+)[–-]([\d.]+) × the shorter face", EDGE_TREATMENT)
check("the corner rule states a fraction", frac is not None,
      f"{frac.group(1)}–{frac.group(2)}" if frac else "none")
floor_r = re.search(r"never below R(\d+(?:\.\d+)?)", EDGE_TREATMENT)
check("  ...and a minimum radius", floor_r is not None,
      f"R{floor_r.group(1)}" if floor_r else "none")

encl = re.search(r"Enclosure / box.*?corner R(\d+)[–-](\d+)", PROPORTION_LIBRARY, re.S)
check("the enclosure entry states a corner radius", encl is not None)
if frac and encl and floor_r:
    f_lo, f_hi = float(frac.group(1)), float(frac.group(2))
    t_lo, t_hi = float(encl.group(1)), float(encl.group(2))
    r_min = float(floor_r.group(1))
    for face in (40, 60, 80, 100, 150):
        lo, hi = max(f_lo * face, r_min), f_hi * face
        overlap = not (hi < t_lo or lo > t_hi)
        check(f"  a {face} mm face: rule R{lo:.1f}–{hi:.1f} overlaps table R{t_lo:.0f}–{t_hi:.0f}",
              overlap, "" if overlap else "the rule and the table cannot both be "
                                          "followed — fix the RULE")
    check("  the fraction stays below the pill threshold it names",
          f_hi < 0.25, f"{f_hi} vs 0.25")

section("family wall thicknesses are buildable by the processes that apply")
# A family wall thinner than a process minimum would be unprintable or
# unmachinable as specified.
min_wall = re.search(r"Min wall ([\d.]+)", PROCESS_RULES)
check("a process minimum wall is stated", min_wall is not None,
      min_wall.group(1) if min_wall else "none")
if min_wall:
    floor_w = float(min_wall.group(1))
    walls = re.findall(r"wall ([\d.]+)[–-]([\d.]+)", PROPORTION_LIBRARY)
    check("families state wall ranges", len(walls) >= 4, f"{len(walls)} found")
    for lo, hi in walls:
        ok_wall = float(lo) >= floor_w
        check(f"  wall {lo}–{hi} clears the {floor_w} mm minimum", ok_wall,
              "" if ok_wall else f"{lo} is under the {floor_w} minimum")

section("the derivation rules produce what the families actually state")
# The fifth contradiction of the same shape: "wall = Ø/25" gave 5.6–7.2 mm for a
# 140–180 mm bowl against a table entry of 3–5. Wall is set by material and
# process, not diameter, so it stops scaling — the rule now caps it, and this
# checks the cap against every family that states both a diameter and a wall.
WALLED = {                       # family: (Ø min, Ø max), (wall min, wall max)
    "Coffee mug":    ((80, 95),   (3, 6)),
    "Tumbler / cup": ((70, 80),   (2.5, 4)),
    "Bowl":          ((140, 180), (3, 5)),
    "Pen cup":       ((70, 90),   (2, 3)),
}
cap = re.search(r"hold it at (\d+)[–-](\d+)", DESIGN_DERIVATION)
knee = re.search(r"up to about Ø(\d+)", DESIGN_DERIVATION)
check("the wall rule states where it stops scaling", knee is not None,
      f"Ø{knee.group(1)}" if knee else "none")
check("  ...and what it holds at beyond that", cap is not None,
      f"{cap.group(1)}–{cap.group(2)}" if cap else "none")
check("  ...and says wall is set by material, not diameter",
      "not by diameter" in DESIGN_DERIVATION)

if cap and knee:
    knee_d, c_lo, c_hi = float(knee.group(1)), float(cap.group(1)), float(cap.group(2))

    def derived(dia):
        return dia / 25 if dia <= knee_d else None      # None => use the cap

    for name, ((d_lo, d_hi), (w_lo, w_hi)) in WALLED.items():
        vals = [derived(d) for d in (d_lo, d_hi)]
        lo = vals[0] if vals[0] is not None else c_lo
        hi = vals[1] if vals[1] is not None else c_hi
        ok = not (hi < w_lo or lo > w_hi)
        check(f"  {name}: rule gives {lo:.1f}–{hi:.1f}, table says {w_lo}–{w_hi}",
              ok, "" if ok else "the derivation and the table disagree — fix the RULE")

check("the un-capped form is gone",
      "(wall = Ø/25," not in PROPORTION + DESIGN_DERIVATION)

section("the cube rule yields to the table, like every rule before it")
# The sixth contradiction of the same shape, found by making the rule
# executable: "three dimensions within ~10% reads as unresolved" flags a mug at
# Ø95 x H90 — 6% apart and squarely inside the Coffee mug entry. Every general
# rule here that met a real measured object has lost; this one loses too.
mug_d, mug_h = 95, 90
spread = (mug_d - mug_h) / mug_d
check(f"a legal Coffee mug really does trip the 10% test ({spread:.0%} apart)",
      spread <= 0.10)
check("  ...so the rule names the table as overriding it",
      "FAMILY TABLE OVERRIDES THIS" in PROPORTION)
check("  ...and says a part inside its family range is not a cube defect",
      "not\n  a cube defect" in PROPORTION or "not a cube defect" in PROPORTION)

section("the machine-readable families agree with the prose table")
# design_checks does arithmetic on FAMILIES; the agents read PROPORTION_LIBRARY.
# Two copies of one number is the duplication this file exists to catch, so the
# prose is parsed and compared. The PROSE wins: it is the measured entry.
from agents.design_knowledge import FAMILIES as DATA  # noqa: E402


def table_entry(name):
    """The prose line(s) for one family, up to the next family heading."""
    m = re.search(rf"^  {re.escape(name)}\s+(.*?)(?=^  [A-Z]|\Z)",
                  PROPORTION_LIBRARY, re.S | re.M)
    return m.group(1) if m else None


def prose_range(entry, pattern):
    m = re.search(pattern, entry)
    return (float(m.group(1)), float(m.group(2))) if m else None


compared = 0
for name, fam in DATA.items():
    entry = table_entry(name)
    if not check(f"{name} is in the prose table", entry is not None):
        continue
    for label, want, pattern in (
            ("Ø", fam.dia, r"Ø(\d+(?:\.\d+)?)[–-](\d+(?:\.\d+)?)"),
            ("H", fam.height, r"H(\d+(?:\.\d+)?)[–-](\d+(?:\.\d+)?)"),
            ("wall", fam.wall, r"wall (\d+(?:\.\d+)?)[–-](\d+(?:\.\d+)?)")):
        got = prose_range(entry, pattern)
        if want is None and got is None:
            continue
        compared += 1
        check(f"  {name} {label}: data {want} == table {got}",
              got is not None and want is not None
              and abs(got[0] - want[0]) < 1e-9 and abs(got[1] - want[1]) < 1e-9,
              "the PROSE is the measured entry — fix FAMILIES, not the table")
check("the comparison actually found numbers to compare", compared >= 12,
      f"{compared} ranges compared")

section("every family the harness can block on is one the table describes")
# A family in the data with no prose entry would let design_checks reject a
# part against a range no agent was ever shown.
for name, fam in DATA.items():
    if fam.dia or fam.height or fam.wall:
        check(f"{name} states its numbers in the prose too",
              table_entry(name) is not None)

section("no family is left ungoverned")
listed = set(re.findall(r"^  ([A-Z][A-Za-z /]+?)\s{2,}", PROPORTION_LIBRARY, re.M))
check("the table still lists the families this file checks",
      all(any(f.split("/")[0] in entry for entry in listed) for f in FAMILIES),
      f"table has {len(listed)} families")
check("tip-prone is defined by a number, not a feeling",
      "Below ~0.2" in PROPORTION or "below ~0.2" in PROPORTION)

raise SystemExit(report(min_checks=60))
