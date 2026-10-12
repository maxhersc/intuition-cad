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

import math
import re

from _harness import check, report, section

from agents.design_knowledge import (
    DESIGN_DERIVATION, PROCESS_RULES, PROPORTION, PROPORTION_LIBRARY)

# ── the ranges the general rules now state ───────────────────────────────────
def rule_range(label):
    m = re.search(rf"{label}\s+H/Ø\s+([\d.]+)[–-]([\d.]+)", PROPORTION)
    return (float(m.group(1)), float(m.group(2))) if m else None


MUGLIKE = rule_range(r"mug-like \(handled, squat\)")
TALL = rule_range(r"tall cup / tumbler / pen pot")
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

section("the capacity floors are true of the smallest object the table allows")
# The seventh contradiction of the shape this file keeps finding, and it was
# caught here rather than in a run: FUNCTION FIRST first said "bottle ≥ 500 ml"
# — but the table's smallest bottle, Ø60 x H200, holds 451 as a PERFECT
# cylinder and far less once it necks, so the rule demanded a bottle the table
# forbids. A floor above what a family's own worst corner can hold sends the
# planner outside the table it is told is authoritative.
from agents.design_knowledge import FAMILIES as FAM_DATA  # noqa: E402
from agents.design_knowledge import FUNCTIONAL_FIT as FIT  # noqa: E402

FLOOR_FAMILY = {"coffee mug": "Coffee mug", "tumbler": "Tumbler / cup",
                "bowl": "Bowl"}
floors = re.findall(r"(coffee mug|tumbler|bowl) ≥ (\d+)", FIT)
check("the knowledge states a capacity floor at all", len(floors) >= 3,
      f"{floors}")
for label, stated in floors:
    fam = FAM_DATA[FLOOR_FAMILY[label]]
    # The least the entry can hold: narrowest, shortest, thickest-walled, with
    # one wall of floor under the cavity — the derivation FUNCTION FIRST gives.
    wall = fam.wall[1]
    held = (math.pi / 4 * (fam.dia[0] - 2 * wall) ** 2
            * (fam.height[0] - wall) / 1000)
    check(f"  the smallest {label} the table allows holds {held:.0f} ml, "
          f"clearing the {stated} ml floor", held >= float(stated),
          "the floor and the table cannot both be met — fix the FLOOR, the "
          "table holds measured values")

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
dimensionless = 0
for name, fam in DATA.items():
    # A FEATURE-ONLY entry states no dimension at all, so there is nothing here
    # to compare and no prose ROW it has to have — what it claims is a feature,
    # and the section above holds that to the prose the agents are shown. Two of
    # those rows carry a Ø that names a FEATURE and not the part ("grip Ø12–16"
    # on a drawer pull, "pin Ø3–5" on a hinge); reading it as the family's own
    # diameter is what this loop would otherwise demand, and it would be wrong.
    if not (fam.dia or fam.height or fam.wall or fam.ratio):
        dimensionless += 1
        continue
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
check("  ...and the dimensionless entries were skipped deliberately, not lost",
      dimensionless >= 8, f"{dimensionless} feature-only families")

section("every defining feature in the data is one the prose already states")
# `Family.features` is the checkable form of PROPORTION_LIBRARY's DEFINING
# FEATURES paragraph, and the whole safety of `_family_feature_findings` rests
# on it staying that: a feature invented here would be the general rule inferred
# over the family table, which this project records losing all seven times it
# has been tried. So every entry has to be a word the prose uses for THAT
# family — either in its own table row, or in the sentence that names it.
DEFINING = re.search(r"DEFINING FEATURES ARE NOT OPTIONAL\.(.*?)$",
                     PROPORTION_LIBRARY, re.S)
check("the DEFINING FEATURES paragraph is still there", DEFINING is not None)
declared = 0
for name, fam in DATA.items():
    for names in getattr(fam, "features", ()):
        declared += 1
        word = names[0]
        entry = (table_entry(name) or "").lower()
        sentence = (DEFINING.group(1) if DEFINING else "").lower()
        check(f"  {name}: {word!r} is a word the prose uses for it",
              word in entry or word in sentence,
              "the PROSE is the source — state it there first, or drop it here")
        check(f"  {name}: {word!r} leads its own synonym list",
              names[0] == word and len(set(names)) == len(names))
check("the check actually found features to compare", declared >= 2,
      f"{declared} declared")
# And the other direction: a family with no entry claims nothing, which is what
# lets the table stay thin. A test that only walked the declared ones would pass
# with every feature deleted.
check("most families deliberately declare none",
      sum(1 for f in DATA.values() if not getattr(f, "features", ())) >= 6)


section("every family the harness can block on is one the table describes")
# A family in the data with no prose entry would let design_checks reject a
# part against a range no agent was ever shown.
for name, fam in DATA.items():
    if fam.dia or fam.height or fam.wall:
        check(f"{name} states its numbers in the prose too",
              table_entry(name) is not None)

section("the knowledge knows which objects it can describe")
# KNOWN_OBJECTS is what `research.py` asks "do we have an entry for this?", and
# its ABSENCE is the trigger: a brief naming an object no heading covers now
# costs a research stage instead of letting the planner invent the dimensions.
# So a heading present in the prose but missing from KNOWN_OBJECTS makes the
# system research an object it can already describe, and every run of it pays.
from agents.design_knowledge import KNOWN_OBJECTS, describes  # noqa: E402

headings = re.findall(r"^  ([A-Z][A-Za-z /]+?)\s{2,}", PROPORTION_LIBRARY, re.M)
check("the prose table's headings were found", len(headings) >= 14,
      f"{len(headings)} found")
for heading in headings:
    # Either half of a "Tumbler / cup" or "Washer/spacer" heading is a word a
    # brief would really use, so each has to be covered on its own.
    for half in re.split(r"\s*/\s*", heading):
        check(f"  the knowledge admits it describes a {half.lower()!r}",
              describes(half), "in the prose table but not in KNOWN_OBJECTS — "
                               "every run naming it would research it")

check("every family keyword is covered too",
      all(describes(kw) for fam in DATA.values() for kw in fam.keywords),
      str([kw for fam in DATA.values() for kw in fam.keywords
           if not describes(kw)]))

# The other direction. A word in KNOWN_OBJECTS that nothing describes silences
# the trigger for an object this file cannot actually help with, which is the
# failure the whole mechanism exists to end — and it is invisible, because the
# run just goes back to inventing numbers.
prose = (PROPORTION_LIBRARY + FIT).lower()
synonyms = {kw.lower() for fam in DATA.values() for kw in fam.keywords}
for word in KNOWN_OBJECTS:
    check(f"  {word!r} is a word the knowledge really covers",
          word in prose or word in synonyms
          or any(word in h.lower() for h in headings),
          "claims to describe an object that appears neither in the prose "
          "table nor as a family keyword")

section("no family is left ungoverned")
listed = set(re.findall(r"^  ([A-Z][A-Za-z /]+?)\s{2,}", PROPORTION_LIBRARY, re.M))
check("the table still lists the families this file checks",
      all(any(f.split("/")[0] in entry for entry in listed) for f in FAMILIES),
      f"table has {len(listed)} families")
check("tip-prone is defined by a number, not a feeling",
      "Below ~0.2" in PROPORTION or "below ~0.2" in PROPORTION)

section("the worked example obeys the knowledge it demonstrates")
# EXAMPLE_PLAN is the most-copied artifact in the system: six logged plans
# returned its four prose fields verbatim, which is why design_checks imports
# it. That makes an error in it an error in every plan that copies it — and
# there were three, all pure arithmetic on numbers sitting in one dict:
#
#   * "3 deg taper narrowing to a Ø72 foot" — Ø85 → Ø72 over H95 is 3.9°, and
#     3° would have given Ø75;
#   * envelope width 115, when its own handle (arc bulging to x=72, Ø11
#     section) puts the outermost point at 77.5 and the far side of the body
#     at -42.5, i.e. 120 — an error in the ONE field the harness measures
#     arithmetically against the built part;
#   * "handle_opening: 45 — two fingers", a single number where HUMAN_FACTORS
#     insists on two and warns that conflating them is why a correct handle
#     gets called too small. Its own arc, 50 apart with a Ø11 section, builds a
#     39 mm clear span against a table that asks for 50 × 35.
#
# Nothing checked any of it, because the example is neither knowledge nor code.
from agents.designPlannerAgent import EXAMPLE_PLAN  # noqa: E402
import design_checks  # noqa: E402

EX = EXAMPLE_PLAN["design_intent"]
PARAMS = {p["name"]: p["value_mm"] for p in EXAMPLE_PLAN["parameters"]}
STEPS = " ".join(EXAMPLE_PLAN["steps"])


def num(pattern, text=STEPS):
    """A number the example states, or None if the wording moved.

    None FAILS the check that uses it rather than skipping it: a step rewritten
    past these patterns is a step whose arithmetic nobody has re-derived.
    """
    m = re.search(pattern, text)
    return float(m.group(1)) if m else None


# The self-referential one first: check_plan compares intent prose against this
# very dict, so the example is by construction a transcription of itself. That
# one finding is expected; anything else means the example teaches a plan the
# harness would reject.
example_blocking = {f.code for f in design_checks.check_plan(EXAMPLE_PLAN)
                    if f.blocking}
check("the example passes every plan check except the copy check it defines",
      example_blocking <= {"D2"},
      f"also blocking: {sorted(example_blocking - {'D2'})}")

rim = num(r"Ø(\d+(?:\.\d+)?) at the rim")
foot = num(r"tapering to Ø(\d+(?:\.\d+)?) at the base")
height = EX["envelope_mm"]["height"]
declared_deg = num(r"(\d+(?:\.\d+)?) deg taper", EX["stance"])
check("the stance, the steps and the parameters name the same rim diameter",
      rim is not None and rim == PARAMS.get("body_dia") == EX["envelope_mm"]["depth"],
      f"steps {rim}, param {PARAMS.get('body_dia')}, depth {EX['envelope_mm']['depth']}")
if check("the taper angle is stated and derivable",
         None not in (rim, foot, declared_deg)):
    real_deg = math.degrees(math.atan(((rim - foot) / 2) / height))
    check(f"  ...and {declared_deg:g}° really does take Ø{rim:g} to Ø{foot:g} "
          f"over {height:g}", abs(real_deg - declared_deg) < 0.5,
          f"the diameters need {real_deg:.2f}°")

ratio = num(r"H/Ø\s*=\s*([\d.]+)", EX["stance"])
check("the H/Ø the stance quotes is the envelope's own", ratio is not None
      and abs(ratio - height / EX["envelope_mm"]["depth"]) < 0.01,
      f"stance {ratio}, envelope {height / EX['envelope_mm']['depth']:.3f}")

# The envelope is the field _envelope_check measures against the bounding box,
# so it has to be derived from the geometry rather than guessed at.
#
# Read off the arc's MIDDLE POINT, which the example now states in full. This
# used to read a "bulging to x=N" phrase, and the phrase was the bug: it gives
# the reach without the height it happens at, so the builder invents that
# height, the arc stops being symmetric, and the middle point stops being the
# furthest point the width was derived from. The check below asserts the
# example does not have that hole — and it caught this rewrite, since dropping
# the phrase left the old pattern matching nothing.
bulge = num(r"through \((\d+(?:\.\d+)?),\s*\d+(?:\.\d+)?,\s*\d+(?:\.\d+)?\)")
bulge_z = num(r"through \(\d+(?:\.\d+)?,\s*\d+(?:\.\d+)?,\s*(\d+(?:\.\d+)?)\)")
section_dia = PARAMS.get("handle_section")
if check("the handle path and section are stated",
         None not in (bulge, section_dia, rim)):
    width = rim / 2 + bulge + section_dia / 2
    check(f"  ...and envelope width {EX['envelope_mm']['width']:g} is what they "
          f"actually produce",
          abs(EX["envelope_mm"]["width"] - width) < 1.0, f"geometry gives {width:g}")

# HUMAN_FACTORS: span is the vertical dimension, depth the horizontal, and the
# example must state both — one number for an opening is the exact ambiguity
# that got a correct handle reported as too small.
z0 = num(r"arc from \(\d+(?:\.\d+)?,\s*\d+(?:\.\d+)?,\s*(\d+(?:\.\d+)?)\)")
z1 = num(r"to \(\d+(?:\.\d+)?,\s*\d+(?:\.\d+)?,\s*(\d+(?:\.\d+)?)\)")
check("the opening is given as two named dimensions, not one number",
      {"handle_span", "handle_depth"} <= set(PARAMS),
      f"parameters: {sorted(PARAMS)}")
if check("the handle arc's middle point is placed at the ends' mid-height",
         None not in (bulge_z, z0, z1)
         and abs(bulge_z - (z0 + z1) / 2) < 0.05,
         f"middle at {bulge_z}, mid-height of {z0}..{z1} is {(z0 + z1) / 2 if None not in (z0, z1) else '?'}"):
    # Symmetric, so the middle point really is the arc's furthest point — which
    # is the assumption the width check above and design_checks._arc_reach both
    # make, and the one the two-point form could not deliver.
    reach = design_checks._arc_reach(
        ((0.0, 0.0, z0), (0.0, 0.0, z1)), (bulge, 0.0, bulge_z), 2, 0)
    check("  ...so the arc's real furthest point IS the middle point it states",
          reach is not None and abs(reach - bulge) < 0.05,
          f"arc reaches {reach}, middle point at {bulge}")

if check("the handle arc's ends are stated", None not in (z0, z1, section_dia)):
    span = z1 - z0 - section_dia
    check(f"  ...and the clear span they build is the {PARAMS['handle_span']:g} "
          f"the parameter claims", abs(span - PARAMS["handle_span"]) < 1.0,
          f"the arc builds {span:g}")
    check("  ...which meets the two-finger span the table asks of a mug",
          span >= 45, f"span {span:g}, floor 45")
if None not in (bulge, section_dia, rim, foot, z0, z1):
    body_r = (foot + (rim - foot) * ((z0 + z1) / 2) / height) / 2
    depth = (bulge - section_dia / 2) - body_r
    check(f"the clear depth the arc builds is the {PARAMS['handle_depth']:g} the "
          f"parameter claims", abs(depth - PARAMS["handle_depth"]) < 1.0,
          f"the arc builds {depth:.1f}")
    check("  ...which meets the finger-depth floor", depth >= 25,
          f"depth {depth:.1f}, floor 25")

# The cavity: the one dimension that decides whether the object works, and the
# one no logged plan ever stated. Every number in it has to fall out of the
# ones beside it, or the example teaches a mug whose inside is a guess.
from agents.design_knowledge import FUNCTIONAL_FIT  # noqa: E402

cavity = PARAMS.get("cavity_depth")
wall = PARAMS["wall"]
step_depth = num(r"the inside runs ([\d.]+) deep")
check("the example states how deep its cavity goes", cavity is not None,
      f"parameters: {sorted(PARAMS)}")
if cavity is not None:
    check("  ...as body_height minus ONE wall of floor, which is what a "
          "top-face shell leaves",
          abs(cavity - (PARAMS["body_height"] - wall)) < 0.01,
          f"{cavity} vs {PARAMS['body_height'] - wall}")
    check("  ...and the hollowing step states the same depth the parameter does",
          step_depth is not None and abs(step_depth - cavity) < 0.01,
          f"step {step_depth}, parameter {cavity}")

# The capacity it quotes, against the frustum its own diameters build: the
# interior runs from (rim - 2 x wall) to (foot - 2 x wall).
claimed_ml = num(r"([\d.]+) ml", STEPS)
check("the example states what its mug holds", claimed_ml is not None,
      f"{claimed_ml}")
if None not in (claimed_ml, cavity, rim, foot):
    d_rim, d_foot = rim - 2 * wall, foot - 2 * wall
    real_ml = (math.pi / 12 * cavity
               * (d_rim ** 2 + d_rim * d_foot + d_foot ** 2) / 1000)
    check(f"  ...and Ø{d_rim:g} tapering to Ø{d_foot:g} over {cavity:g} really "
          f"is {real_ml:.0f} ml", abs(real_ml - claimed_ml) < 5,
          f"claimed {claimed_ml:g}, geometry gives {real_ml:.1f}")
    floor_ml = re.search(r"coffee mug ≥ (\d+) ml", FUNCTIONAL_FIT)
    check("the knowledge states what a mug has to hold", floor_ml is not None,
          floor_ml.group(1) if floor_ml else "none")
    if floor_ml:
        check(f"  ...and the example clears it ({real_ml:.0f} ≥ "
              f"{floor_ml.group(1)} ml)", real_ml >= float(floor_ml.group(1)))

check("the handle section is the wall x 3 the derivation rule names",
      section_dia is not None and abs(section_dia - PARAMS["wall"] * 3) <= 1.0,
      f"section {section_dia}, wall x 3 = {PARAMS['wall'] * 3}")

# Its parameters must sit in the family band it is an example OF, or the
# example teaches a mug the harness would call off-proportion.
mug = DATA["Coffee mug"]
for name, band in (("body_dia", mug.dia), ("body_height", mug.height),
                   ("wall", mug.wall)):
    check(f"the example's {name} sits in the Coffee mug band {band}",
          band[0] <= PARAMS[name] <= band[1], f"{PARAMS[name]}")

# The wasted round-trip: a plan step that only declares parameters costs a full
# agent call and changes no geometry, and geometryAgent is now told to fold
# them into the base body's script. The example has to ask for the same thing.
check("no step of the example creates parameters and nothing else",
      not any(re.search(r"parameter", s, re.I) and
              not re.search(r"sketch|revolve|extrude", s, re.I)
              for s in EXAMPLE_PLAN["steps"]),
      str([s[:40] for s in EXAMPLE_PLAN["steps"]]))

section("the signature — the knowledge, and the example that demonstrates it")
# SIGNATURE_MOVES is the one part of the knowledge that asks for a DESIGN rather
# than a floor, and design_checks blocks a plan without one. A blocking check on
# a field the planner is never shown how to answer is a check that spends the
# replan budget teaching nothing.
from agents.design_knowledge import (  # noqa: E402
    DESIGN_KNOWLEDGE, DESIGN_REVIEW_RUBRIC, PROCESS_RULES, SIGNATURE_MOVES)

check("the makers' payload carries it", SIGNATURE_MOVES in DESIGN_KNOWLEDGE)
# Matched as a HEADING at the start of a line, not as a substring anywhere in
# the block. The substring form passed when the "Lid" row was renamed to
# "Lid_gone", which still contains it — the vacuity this file keeps recording,
# found by mutating rather than by reading.
def _has_move(name):
    # The full name, or its first half: the moves list writes "Tumbler / cup"
    # in full and shortens "Enclosure / box" to "Enclosure".
    return any(re.search(rf"^  {re.escape(form)}\s{{2,}}", SIGNATURE_MOVES, re.M)
               for form in {name, name.split(" /")[0]})


check("  ...and every family in the checkable table has a move listed for it",
      [name for name in DATA if not _has_move(name)] == [],
      str([n for n in DATA if not _has_move(n)]))
check("it says a signature must carry a number, which is what the harness blocks on",
      "FEATURE WITH NUMBERS ON IT" in SIGNATURE_MOVES)

# ...AND THE EXAMPLES OBEY IT, which is the half that was never checked and was
# the half that was wrong. The assertion above only says the RULE is stated; the
# worked examples beside it are what a planner copies, and 22 of the 31 carried
# no dimension at all while `_signature_findings` BLOCKS an undimensioned
# signature. This project's own measured evidence is that models copy the
# example — 6 of 12 logged plans returned EXAMPLE_PLAN's prose verbatim — so a
# menu of undimensioned phrases beside a blocking rule teaches the rejection,
# at 138-700 s a planner call and a design-gate round to find out.
#
# Driven through the REAL screens rather than a regex written here, so the
# example and the checker cannot drift the way EXAMPLE_PLAN and its checker
# were kept as one object for exactly this reason.
EXAMPLES_BLOCK = (SIGNATURE_MOVES.split("EXAMPLES BY FAMILY")[1]
                  .split("For an object not listed")[0])


def signature_examples():
    """Every worked move in the family list, one per ';'-separated clause."""
    for block in re.split(r"\n  (?=[A-Z])", EXAMPLES_BLOCK):
        block = block.strip()
        if len(block) < 20 or "  " not in block:
            continue
        family, _, rest = block.partition("  ")
        family = family.strip()
        joined = " ".join((family + " " + rest).split())[len(family):]
        for clause in joined.split(";"):
            clause = clause.strip()
            if len(clause) >= 12:
                yield family, clause


EXAMPLES = list(signature_examples())
# An extractor that stops finding examples asserts nothing, which is the silent
# vacuity `min_checks` exists for one level up.
check("the worked moves were actually found", len(EXAMPLES) >= 28,
      f"{len(EXAMPLES)} found across "
      f"{len({f for f, _ in EXAMPLES})} families")
for family, example in EXAMPLES:
    check(f"  {family}: a move the harness would not reject outright",
          bool(design_checks._HAS_NUMBER.search(example))
          and not design_checks._ABDICATION.match(example),
          example)

# MOST OF THE SIZES ARE RELATIVE, and that is what stops a dimensioned list
# being a menu: an absolute figure can be pasted into a plan, a fraction of a
# dimension the planner has not chosen yet has to be resolved against the part.
_relative = [e for _f, e in EXAMPLES
             if re.search(r"[\dØR][\d.]*\s*x\s|x\s*(?:body|height|width|"
                          r"knob|the bore)|%", e)]
check("a real share of them are stated relative to the part", len(_relative) >= 8,
      f"{len(_relative)} of {len(EXAMPLES)}")
# A single example turned absolute is fine and this floor is meant to allow it;
# what it catches is the list being converted wholesale into a menu of pasteable
# numbers. Confirmed by rewriting all ten fractions, which fails it at 1 of 31.

# ...AND THE MOVES ARE ONES THE CATALOG CAN ACTUALLY MAKE. This section already
# had exactly this defect once — CLAUDE.md records it using a fluted grip band
# as its worked example while the catalog's only pattern was rectangular — and
# knowledge asking a planner for something nothing can build is worse than
# silence, because it produces a plan the builder bounces after spending steps
# on it. Auditing all 31 against the catalog found two more:
#
#   Vase, "one asymmetric swell ... on one side only". EVERY body-maker that can
#   make a vase is a solid of REVOLUTION and symmetric by construction, and
#   `loft` blends two ROUND sections, so no action in the catalog can put a
#   bulge on one side of one. Replaced with a single flute, which `flute_band`
#   builds at count 1 and which serves the same idea.
#
#   Pen cup, "a top face angled 10 deg". No action cuts on a slant and the only
#   construction plane either cheatsheet teaches is `setByOffset`, so an
#   inclined cut is not reachable by an action or by the taught recipes.
#   Replaced with a flared rim, which `revolve_outline` states as stations.
#
import fusion_actions as _fa  # noqa: E402
_CATALOG_IDS = set(_fa.ids())
check("the catalog was read", len(_CATALOG_IDS) >= 20, f"{len(_CATALOG_IDS)} actions")
# The phrase-to-action mapping below follows the profile-first section's
# precedent rather than trying to be exhaustive: an exhaustive one would be a
# hand-maintained judgement about every clause, which is the kind of table that
# goes stale silently.
for _phrase, _action in (
        ("vertical flutes", "flute_band"),
        ("flute 10 wide", "flute_band"),
        ("grip band round the middle", "flute_band"),
        ("radial drainage flutes", "pattern_circular"),
        ("collar step", "groove"),
        # An enclosure is a BOX, and `groove` turns a ring about Z — so the
        # move this entry used to name ("a lip-and-groove joint") routed every
        # enclosure plan to an action that cannot follow a square edge, and
        # 20260911_101623's plans cut it into the front face of a box twice.
        ("inset lip 1.5 deep", "extrude_rectangle"),
        ("shoulder at 0.7 x height", "revolve_outline"),
        ("rim flaring out 6", "revolve_outline"),
        ("waist narrowing", "revolve_curved_profile"),
        ("soft-square section", "extrude_outline"),
        ("recessed 1.5 deep", "face_pocket"),
        ("cable pass-through", "face_pocket"),
):
    check(f"  a {_phrase!r} move has an action that builds it",
          _phrase in SIGNATURE_MOVES, "the example was reworded — re-audit it")
    check(f"    ...and {_action} is in the catalog",
          _action in _CATALOG_IDS, sorted(_CATALOG_IDS)[:6])
check("no example asks for an asymmetric solid of revolution",
      "asymmetric swell" not in SIGNATURE_MOVES,
      "every revolve action is symmetric by construction")
check("no example asks for a cut on a slant",
      "angled 10 deg" not in SIGNATURE_MOVES,
      "nothing builds one and no cheatsheet teaches an angled plane")
check("  ...and that the steps must build it, which is the other thing blocked",
      "HAS TO BE IN THE STEPS" in SIGNATURE_MOVES)
check("the reviewers are told to look for it too",
      "signature" in DESIGN_REVIEW_RUBRIC,
      "D2 is where a promised-and-unbuilt detail lands")

# The example's own signature is a foot recess cut into the base, so it eats the
# floor the shell left. Both numbers are in the plan and they have to agree —
# this is the arithmetic the prompt demands of every plan, demonstrated.
recess = num(r"cut it ([\d.]+) mm up into the body")
left = num(r"so ([\d.]+) remains above the recess")
check("the example states its recess depth and what it leaves", None not in (recess, left))
if None not in (recess, left, cavity):
    floor = PARAMS["body_height"] - cavity
    check(f"  ...and {floor:g} of floor minus a {recess:g} recess really is {left:g}",
          abs((floor - recess) - left) < 0.01,
          f"the shell leaves {floor:g}, so {floor - recess:g} remains")
    process_min = num(r"comfortable ([\d.]+)–", PROCESS_RULES)
    check("  ...and what remains clears the comfortable wall the process asks for",
          process_min is not None and left >= process_min,
          f"{left} vs {process_min}")

# PROCESS_RULES was changed so a handheld part gets a FILLET on the base rather
# than a chamfer — the edge a person sets down by is an edge a person touches.
# The example is a mug, and it used to chamfer its base.
check("the example does not chamfer the base of a part a hand picks up",
      not re.search(r"chamfer[^.]*\bbase\b", STEPS + EX["finishing"], re.I),
      EX["finishing"])


# ═════════════════════════════════════════════════════════════════════════════
section("the profile-first doctrine names shapes the catalog can build")
# Knowledge that asks a planner for something nothing can make is worse than
# silence: it produces a plan the builder bounces. SIGNATURE_MOVES had exactly
# that problem — it used a fluted grip band as its worked example of a good
# signature while the catalog's only pattern was rectangular.
import fusion_actions  # noqa: E402
from agents.design_knowledge import SKETCH_CRAFT  # noqa: E402

_ids = set(fusion_actions.ids())
for _what, _needs in (
        ("an outline that is not a rectangle or a circle", "extrude_outline"),
        ("a silhouette stated as stations", "revolve_outline"),
        ("a cut that lands on a named face", "face_pocket"),
        ("a corner radius drawn into a footprint", "extrude_rectangle"),
):
    check(f"the catalog can build {_what}", _needs in _ids,
          f"{_needs} is missing, so SKETCH_CRAFT asks for something that "
          f"cannot be made")
check("it says the outline carries the form",
      "THE PROFILE IS THE DESIGN" in SKETCH_CRAFT)
check("  ...that a form radius is drawn IN rather than added on",
      "GOES INTO THE PROFILE" in SKETCH_CRAFT)
check("  ...and points at EDGE TREATMENT for the edge-breaking case, so the "
      "two rules cannot be read as contradicting each other",
      "EDGE TREATMENT" in SKETCH_CRAFT)
check("  ...that a symmetric outline is stated once",
      "SYMMETRIC OUTLINE ONCE" in SKETCH_CRAFT)
check("  ...that a stepped silhouette is a list of stations",
      "LIST OF STATIONS" in SKETCH_CRAFT)
check("  ...and that a cut need not come down from the top",
      "NOT HAVE TO COME DOWN FROM THE TOP" in SKETCH_CRAFT)
# The planner must actually be TOLD to state it, not merely handed the
# knowledge: every check above passes with the instruction deleted.
import agents.designPlannerAgent as _planner  # noqa: E402

check("the planner is told a solid step must state its outline in numbers",
      "SAY WHAT ITS OUTLINE IS" in _planner.INSTRUCTIONS)
check("  ...and given the four cases, so it is not a vague exhortation",
      _planner.INSTRUCTIONS.count("  - ") >= 4
      and "changes direction" in _planner.INSTRUCTIONS)

# A BOW HAS A HEIGHT AS WELL AS A MAGNITUDE, and the knowledge says so because
# leaving it out does not leave it open: `revolve_curved_profile` puts the bow
# at exactly half the height, which is what built `20260906_014421` as a lens.
# This is knowledge and prompt only — no check enforces it, and the one that
# was written for it was measured and reverted (see CLAUDE.md). What IS pinned
# is that the claim stays TRUE of the action it is about.
import fusion_actions as _fa  # noqa: E402

check("SKETCH_CRAFT asks where the fullest point sits, not only how far out",
      "SAY WHERE THE FULLEST POINT IS" in SKETCH_CRAFT)
check("  ...and names the shape that follows from leaving it out",
      "is a lens rather than a vase" in SKETCH_CRAFT)
check("  ...and the action it is about really does put the bow at mid-height",
      "MID-HEIGHT" in _fa.get("revolve_curved_profile").planner_note.upper(),
      "the knowledge would otherwise assert something the catalog denies")
# The planner is TOLD, separately: the knowledge check above passes with the
# instruction deleted from the prompt.
check("the planner is told to place every part of the form it names",
      "say both how big it is AND how far up it sits" in _planner.INSTRUCTIONS)

# ── the step-granularity rule must not contradict the worked example ───────
# It read "keep every step ATOMIC and verifiable (one feature per step)" while
# EXAMPLE_PLAN's own step 1 deliberately does THREE things — declares the
# parameters, sketches the half-profile and revolves it — because a step that
# only declares parameters builds nothing and every logged plan that spent one
# on it spent a whole build step to change no geometry. The example is the
# artifact 6 of 12 logged plans transcribed verbatim, so a rule it contradicts
# is a rule that teaches its own exception.
_ex1 = _planner.EXAMPLE_PLAN["steps"][0].lower()
check("the example's first step really does fold parameters into the base solid",
      "parameter" in _ex1 and ("revolve" in _ex1 or "extrude" in _ex1),
      "if this stops being true the rule below should be re-read, not the test")
check("  ...so the prompt no longer demands one feature per step",
      "one feature per step" not in _planner.INSTRUCTIONS,
      "the rule and the example cannot both be followed")
check("  ...and says instead what a step IS: one buildable, checkable unit",
      "ONE THING THE BUILDER CAN BUILD AND CHECK IN ONE GO"
      in _planner.INSTRUCTIONS)
check("  ...naming both directions, since they pull opposite ways",
      "DO NOT SPLIT WHAT CANNOT BE CHECKED APART" in _planner.INSTRUCTIONS
      and "DO NOT MERGE WHAT THE BUILD WILL DO SEPARATELY"
      in _planner.INSTRUCTIONS)
check("  ...and that the plan's length follows the object",
      "LENGTH OF THE PLAN FOLLOWS THE OBJECT" in _planner.INSTRUCTIONS)
# The claim it makes about the harness has to be TRUE: the builder really is
# given a tick list keyed on the step number.
import pipeline as _pl  # noqa: E402

check("  ...and the tick list it promises really exists",
      "plan_step" in _pl.AGENT_OPTIONAL_FIELDS["geometryAgent"]["run_action"],
      "a prompt asserting a mechanism the harness does not have")


import agents.design_knowledge as design_knowledge  # noqa: E402
import design_checks  # noqa: E402

section("the knowledge says which job a plan is doing")
# Everything in SIGNATURE_MOVES is written for designing an ORIGINAL member of
# a family, and "ONE SIGNATURE, NOT FIVE" is exactly wrong for reproducing a
# specific object — a contour bottle has a heel, a belly, a waist, a shoulder,
# a neck, a lip bead and ten flutes, and dropping nine of them to leave one
# considered detail is not the object that was asked for. The exception has to
# be stated where the reviewer reads it, not only in the planner's prompt.
_moves = design_knowledge.SIGNATURE_MOVES
check("SIGNATURE_MOVES states the replica exception to its own rule",
      "ONE SIGNATURE, NOT FIVE" in _moves
      and "EXCEPTION IS A REPLICA" in _moves, _moves[-400:])
check("  ...naming the field a plan says it in",
      "fidelity" in _moves, _moves[-400:])
# ...and that the softening is EVIDENCED, which is what stops the mode being a
# free escape from every proportion band in design_checks.
check("  ...and that evidence, not the word, is what outranks the table",
      "evidence" in _moves and "never on the word alone" in _moves,
      _moves[-400:])
# The two words have to agree with the code, or a plan following the knowledge
# is refused by the checker for using a value it was told to use.
# BACKTICKED, which is how this file writes a literal field value everywhere
# else. The looser "the word appears somewhere" form passed with the mode
# names taken out, because the surrounding prose says "the best ORIGINAL
# member of a family" for entirely different reasons.
for _mode in design_checks.FIDELITIES:
    check(f"  ...and names {_mode!r} as one of the two values",
          f"`{_mode}`" in _moves, _moves[-500:])


# ═════════════════════════════════════════════════════════════════════════════
section("the decomposition doctrine names shapes the catalog can build")
# ═════════════════════════════════════════════════════════════════════════════
# CONSTRUCTION_STRATEGY is the answer to "this form cannot be built here". Every
# action makes ONE simple thing, so a form that is none of them is built by
# taking it apart — and until this landed, nothing anywhere told the planner
# that, or how. A tape dispenser asked for without it came back as a solid
# block with a hole in it, and every measured check passed the result.
#
# It is held to the same bar SIGNATURE_MOVES and SKETCH_CRAFT are: knowledge
# that asks a planner for something nothing can make is worse than silence,
# because it produces a plan the builder bounces. Every action it names is
# checked against the catalog rather than against a list written here, so a
# renamed action fails this the day it is renamed.
from agents.design_knowledge import CONSTRUCTION_STRATEGY  # noqa: E402

check("the makers' payload carries it",
      CONSTRUCTION_STRATEGY in design_knowledge.DESIGN_KNOWLEDGE)
# Deliberately NOT in the reviewer's rubric. A reviewer acts on the built form;
# it does not choose how the form gets made, and this bundle's own rule is that
# a reviewer gets only what it acts on. MEMBER_STRENGTH is the exception there
# and had a logged reviewer getting the lever backwards behind it; nothing here
# has an observed case.
check("  ...and the reviewers' rubric deliberately does not",
      CONSTRUCTION_STRATEGY not in design_knowledge.DESIGN_REVIEW_RUBRIC)

_named = sorted(set(re.findall(r"\[([a-z_]+)\]", CONSTRUCTION_STRATEGY)))
# An extractor that stops finding them asserts nothing — the floor SIGNATURE
# MOVES' own example sweep records.
check("its worked moves name real catalog actions", len(_named) >= 8,
      f"only found {_named} — the extractor stopped working")
for _id in _named:
    check(f"  ...and [{_id}] is one the catalog has", _id in _ids,
          f"CONSTRUCTION_STRATEGY asks for {_id}, which cannot be made")

for _heading, _probe in (
        ("model the void and subtract it", "SUBTRACT THE NEGATIVE"),
        ("build the complement of an unmakeable cut", "BUILD THE COMPLEMENT"),
        ("union two simple solids", "DECOMPOSE AND UNION"),
        ("make a hard feature separately and join it", "MAKE THE HARD FEATURE"),
        ("make one and pattern it", "MAKE ONE AND REPEAT IT"),
        ("order the build so faces stay findable", "KEEPS FACES FINDABLE"),
):
    check(f"it says how to {_heading}", _probe in CONSTRUCTION_STRATEGY)
check("  ...and that a stuck operation is a strategy problem, not a spelling one",
      "CHANGE THE STRATEGY, NOT THE CODE" in CONSTRUCTION_STRATEGY)
check("  ...and that the pieces get NAMED in the plan",
      "NAME THE PIECES" in CONSTRUCTION_STRATEGY)
# The one claim in it that no measurement downstream can check for itself: a
# lid that opens and a lid modelled onto its box measure identically on every
# number this system takes, so the plan is the only place that decision exists.
check("  ...and that a piece which moves or comes off is its own part",
      "IS ITS OWN\nPART" in CONSTRUCTION_STRATEGY,
      CONSTRUCTION_STRATEGY[:1400])

# ...and the planner must actually be TOLD, not merely handed the knowledge:
# every check above passes with the instruction deleted from its prompt. That
# is the same trap the profile-first section records one page up.
check("the planner is told to name the pieces its build creates",
      "NAME THE PIECES" in _planner.INSTRUCTIONS)
check("  ...and given the four questions that take a hard shape apart",
      all(_q in _planner.INSTRUCTIONS
          for _q in ("VOID", "COMPLEMENT", "SIMPLE", "hollowed or\nfiled")),
      _planner.INSTRUCTIONS[-2000:])
check("  ...and told that a piece which moves is its own part",
      "IS ITS OWN\nPART" in _planner.INSTRUCTIONS
      and "make_component" in _planner.INSTRUCTIONS)



section("the swept-loop arithmetic the planner is given is the gate's own")
# THE DENSEST CLUSTER OF BLOCKING CHECKS IN THE GATE IS A SWEPT LOOP, and until
# now the prompt taught it as spot examples rather than as a construction. Two
# of those examples could not both be right: the envelope paragraph illustrated
# "a handle sticking out 30" on a Ø85 body as width 115, while the plan's own
# `handle_depth` is the CLEAR GAP — and a Ø11 bar then adds its whole diameter,
# not half of it. Measured against the shipped gate before this landed: of the
# handle plans that already obeyed ATTACHMENT's span rule, 8 of 48 came back
# clean, and the two survivors were both the envelope. Built by the block's own
# arithmetic instead, 624 of 624 do.
#
# So the block is checked by DRIVING IT, never by grepping for its words — the
# device `sweep_recipe()` uses one file over, and the reason is the same: a
# paragraph that merely mentions half a section satisfies any substring test
# while teaching the wrong number.
import design_checks as _dc  # noqa: E402

_D, _S, _DIA, _H = 35.0, 11.0, 85.0, 95.0          # the block's worked case
_ENDS = 2 * (_D + _S / 2)
_TOP = _H - _S / 2
_BOT = _TOP - _ENDS
_STANDOFF = _DIA / 2 + _D + _S / 2
_WIDTH = _STANDOFF + _S / 2 + _DIA / 2


def _loop_plan(width):
    """A mug whose handle is placed by the prompt's own formulas."""
    return {
        "design_intent": {
            "archetype": "Everyday mug: a vessel held with two fingers.",
            "stance": f"Stands on XY, H{_H:g} x Ø{_DIA:g}, straight sided.",
            "key_move": "One revolved cylinder; the rim and the foot carry it.",
            "signature": f"A {_S:g} mm wide flat turned into the outside of the "
                         f"rim, so the lip reads as a band.",
            "finishing": "R2 on the rim, R1.5 at the handle junctions.",
            "function": {"mode": "none", "holds": "none"},
            "envelope_mm": {"width": width, "depth": _DIA, "height": _H},
        },
        "parameters": [
            {"name": "body_dia", "value_mm": _DIA, "description": "outer"},
            {"name": "body_height", "value_mm": _H, "description": "tall"},
            {"name": "wall", "value_mm": 3.5, "description": "wall"},
            {"name": "cavity_depth", "value_mm": _H - 3.5,
             "description": "one wall of floor"},
            {"name": "handle_section", "value_mm": _S, "description": "rod"},
        ],
        "steps": [
            f"1. Create the parameters; revolve a Ø{_DIA:g} x {_H:g} "
            f"half-profile on XZ -> body 'MugBody'.",
            f"2. Shell 'MugBody' with only the top face removed, wall 3.5 mm; "
            f"the cavity runs {_H - 3.5:g} deep.",
            f"3. Sketch the handle path as an arc from "
            f"({_DIA / 2 - 1.75:g},0,{_BOT:g}) through "
            f"({_STANDOFF:g},0,{(_BOT + _TOP) / 2:g}) to "
            f"({_DIA / 2 - 1.75:g},0,{_TOP:g}); sweep a Ø{_S:g} circle along "
            f"it joined to 'MugBody'.",
            "4. Fillet the rim R2 and the handle junctions R1.5.",
        ],
    }


_REQ = {"part": "Coffee mug", "dimensions_mm": {},
        "features": [{"type": "handle"}]}
_BLOCKING = [f for f in _dc.check_plan(_loop_plan(_WIDTH), _REQ, "design a mug")
             if f.blocking]
check("a loop built by the block's own arithmetic clears the gate",
      _BLOCKING == [], "; ".join(f.text[:160] for f in _BLOCKING))

# ...and the check is not vacuous: the ONE mistake the old envelope
# illustration taught — stopping the width at the gap — must still be reported.
_SHORT = [f for f in _dc.check_plan(_loop_plan(_DIA + _D), _REQ, "design a mug")
          if "envelope_mm.width" in f.text]
check("  ...while stopping the width at the gap is still reported",
      len(_SHORT) == 1, f"{len(_SHORT)} findings mention the width")

for _label, _value in (("ends apart", _ENDS), ("clear opening", _ENDS - _S),
                       ("upper end", _TOP), ("lower end", _BOT),
                       ("standoff", _STANDOFF), ("envelope width", _WIDTH)):
    check(f"  the block states the worked {_label} as {_value:g}",
          f"{_value:g}" in _planner.INSTRUCTIONS)

# The envelope paragraph's own illustration, recomputed rather than trusted.
# It is a different body and gap from the worked case above precisely so that
# one right number cannot cover for the other.
_ILLUS = [f for f in _dc.check_plan(_loop_plan(115), _REQ, "design a mug")
          if "envelope_mm.width" in f.text]
check("the width the gate needs is the one the envelope paragraph now prints",
      '{"width": 126,' in _planner.INSTRUCTIONS
      and 85 + 30 + 11 == 126 and _ILLUS != [],
      "the old 115 is what the gate reports as short")
check("  ...and the superseded number is kept as the named wrong answer",
      '{"width": 115, ...} either' in _planner.INSTRUCTIONS)


section("the H/Ø band the gate blocks on is printed, and printed from FAMILIES")
# `PROPORTION_LIBRARY` states Ø and H and never the RATIO, and the ratio is the
# one proportion number a plan is REJECTED for. Worse, the class bands in
# PROPORTION sit above it and are wider in both directions, so a planner
# reaching for the general rule reaches for numbers the gate refuses: measured,
# a vase at the class band's own 4.5 and a tumbler at its own 1.0 both block.
from agents.design_knowledge import (  # noqa: E402
    DESIGN_KNOWLEDGE, DESIGN_REVIEW_RUBRIC, FAMILIES as _FAM, PROPORTION_BANDS)

_banded = {n: f.ratio_band() for n, f in _FAM.items() if f.ratio_band()}
check("every family that has a band prints it", len(_banded) >= 8,
      f"{len(_banded)} printed")
for _name, _band in _banded.items():
    check(f"  {_name} prints its own {_band[0]:.2f}–{_band[1]:.2f}",
          f"{_name:<16}H/Ø {_band[0]:.2f}–{_band[1]:.2f}" in PROPORTION_BANDS,
          "the band is rendered from FAMILIES, so a mismatch means the "
          "renderer stopped reading the table it is supposed to quote")

# The call site, which every check above passes without: the block is worth
# nothing sitting in a constant nobody composes.
check("the planner is actually shown it", PROPORTION_BANDS in DESIGN_KNOWLEDGE
      and PROPORTION_BANDS in _planner.INSTRUCTIONS)
check("  ...and so is the gate that judges the same ratio",
      PROPORTION_BANDS in DESIGN_REVIEW_RUBRIC)

# The claim PROPORTION now makes about its own class bands, recomputed.
_CLASSES = {"Coffee mug": MUGLIKE, "Tumbler / cup": TALL, "Pen cup": TALL,
            "Bowl": rule_range("bowl"), "Vase": NECKED, "Bottle": NECKED}
_margin = _dc.RATIO_MARGIN
_outside = [n for n, cls in _CLASSES.items()
            if cls and (cls[0] < _banded[n][0] * (1 - _margin)
                        or cls[1] > _banded[n][1] * (1 + _margin))]
# 20261012_053609: "tall cup / tumbler / holder" made an SD-card holder a
# vessel, and the gate rejected it for a 2.18 H/Ø against the band's 2.0.
check("a holder of articles is not named as a vessel class",
      not re.search(r"tumbler / holder", design_knowledge.DESIGN_KNOWLEDGE)
      and "is not one: its proportions are its pockets"
      in design_knowledge.DESIGN_KNOWLEDGE)
check("the class bands really do reach outside 4 of the 6 family bands",
      len(_outside) == 4 and len(_CLASSES) == 6, str(_outside))
check("  ...and PROPORTION says so where the class bands are printed",
      "THE CONVERSE IS NOT TRUE" in PROPORTION
      and "4 of the 6" in PROPORTION_BANDS)
for _fam, _ratio in (("Vase", NECKED[1]), ("Tumbler / cup", TALL[0])):
    _lo, _hi = _banded[_fam]
    check(f"  a {_fam} at the class band's own {_ratio:g} is outside its family band",
          not _lo * (1 - _margin) <= _ratio <= _hi * (1 + _margin))


section("the planner's MODELING ORDER files parts after finishing, as "
        "CONSTRUCTION_STRATEGY says")
# The numbered order the planner is told to "follow" ended at "FINISHING —
# fillets and chamfers LAST" and never mentioned filing a part, while
# CONSTRUCTION_STRATEGY said "file parts LAST OF ALL". 20260910_130331's first
# hinged-box plan followed the numbered list: it filed at steps 6-7 and
# filleted at 10 — a step that cannot run, since make_component moves the body
# out of the root where every fillet looks. Two statements of one rule, and
# the one the planner was told to follow was the one that was wrong.
from agents import designPlannerAgent as _dpa  # noqa: E402
from agents.design_knowledge import CONSTRUCTION_STRATEGY as _CS  # noqa: E402
_order = _dpa.INSTRUCTIONS[_dpa.INSTRUCTIONS.index("MODELING ORDER"):]
check("MODELING ORDER carries an ASSEMBLY step",
      "7. ASSEMBLY" in _order)
check("  ...and it comes AFTER the finishing step",
      "6. FINISHING" in _order
      and _order.index("6. FINISHING") < _order.index("7. ASSEMBLY"))
check("  ...which is the order CONSTRUCTION_STRATEGY states",
      "file parts LAST OF ALL" in _CS and "break the edges LAST" in _CS)
check("  ...and finishing is no longer called the literal last step of a plan",
      "whose last step is not a finishing pass" not in _dpa.INSTRUCTIONS)

section("a printed hinge, in PROCESS_RULES, uses the numbers the knowledge "
        "already states")
# 20260910_130331: requirementsAgent chose "a living hinge ... 0.8 mm (minimum
# printable)", the gate suggested it back as a fix, and the replan fused the
# lid to the box on a 0.8 mm web — rejected next round as a lid printed over
# air. PROCESS_RULES, which requirementsAgent reads, said nothing about how a
# printed hinge is made. The sentence added there invents no number: each one
# is a second statement of a figure stated elsewhere, held to it here.
from agents.design_knowledge import (  # noqa: E402
    ASSEMBLY_FIT as _AFIT, PROCESS_RULES as _PR, PROPORTION_LIBRARY as _PL,
    SIGNATURE_MOVES as _SMV)
_hinge_rule = _PR[_PR.index("A HINGE ON A PRINTED PART"):]
_hinge_rule = _hinge_rule[:_hinge_rule.index("  cnc")]
check("PROCESS_RULES says how a printed hinge is made",
      "KNUCKLES AND A PIN" in _hinge_rule and "SEPARATE parts" in _hinge_rule)
check("  ...its pin Ø3–5 is the Hinge row's",
      "pin Ø3–5" in _hinge_rule
      and re.search(r"Hinge\s+pin Ø3–5", _PL) is not None)
check("  ...its 0.35 per side is ASSEMBLY_FIT's free fit for a hinge pin",
      "0.35 free" in _hinge_rule
      and re.search(r"0\.35 mm\s+free fit — moves under load: a hinge pin", _AFIT)
      is not None)
check("  ...and its 3-and-2 knuckles are SIGNATURE_MOVES' 3 : 2",
      "(3 on one, 2 on the other)" in _hinge_rule
      and "knuckles alternating 3 : 2" in _SMV)
# 20260910_151335's first plan drew its knuckles at Ø4.7 — the BORE a Ø4 pin
# needs at 0.35 per side — as a solid rod, with no bore cut and no join to its
# part, and neither the gate's arithmetic nor its reviewer noticed. A knuckle
# is a boss round the pin, and the knowledge already states the boss rule.
check("  ...and a knuckle is a boss at the boss rule's OD = 2 × its bore",
      "OD = 2 × its bore, the boss rule" in _hinge_rule
      and re.search(r"boss OD = 2 × ID", _PL) is not None)
import fusion_actions as _fa  # noqa: E402
check("  ...which rod's planner note builds as a join at the OD and a cut "
      "at the bore",
      "A knuckle is TWO rods: a `join` at its OUTER diameter, then a `cut` "
      "through it at the bore" in _fa.get("rod").planner_note)

# 20260910_192750, _195431 and _204238: three specs, three hinges broken into
# parts before the planner saw them — five Ø4 holes at mid-height, two bosses
# at OD = 2 x the PIN at the ends, the same again with holes — and in the third
# the planner built those bosses as well as calling [hinge]. The planner builds
# what the spec lists, so the spec must list a hinge as one thing.
import agents.requirementsAgent as _req  # noqa: E402
import design_checks as _dc  # noqa: E402
check("requirementsAgent lists a hinge as ONE feature, never its parts",
      "A HINGE IS ONE FEATURE" in _req.INSTRUCTIONS
      and '{"type": "hinge", "edge": "back", "pin_dia_mm": 4}'
      in _req.INSTRUCTIONS)
_HINGE_SPEC = {"part": "small hinged box", "dimensions_mm": {"length": 80},
               "features": [{"type": "hinge", "edge": "back",
                             "pin_dia_mm": 4}]}
check("  ...and a plan whose [hinge] step builds it satisfies that feature",
      not _dc._dropped_requirement_findings(
          {"steps": ["1. [extrude_rectangle] the box -> 'Box'",
                     "2. [hinge] a pin hinge between 'Box' and 'Lid' on the "
                     "min_y side, pin Ø4"]}, _HINGE_SPEC))
check("  ...while a plan with no hinge at all is still told it dropped it",
      bool(_dc._dropped_requirement_findings(
          {"steps": ["1. [extrude_rectangle] the box 80 x 60 -> 'Box'",
                     "2. [shell_body] shell 'Box' 2 mm"]}, _HINGE_SPEC)))

raise SystemExit(report(min_checks=344))
