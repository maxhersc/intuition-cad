#!/usr/bin/env python3
"""Design-quality coverage: how each defect is caught, and how well.

    python tests/design_coverage.py

"Make it better at design" has no meaning without a way to tell. This is that
way. For each defect in the D1–D9 rubric it records HOW the system catches it,
graded by how much the catch can be trusted:

    MEASURED  the harness computes it from Fusion state. No model judgement, so
              it cannot be missed, and a regression shows up as a test failure.
    VISION    a reviewer must notice it in the render. Real, but it depends on
              the vision model and silently weakens when the render is missing
              or the model degrades to text-only.
    PROMPTED  only an instruction tells an agent to look for it. Weakest tier:
              nothing detects a miss.

Run it to see where design quality actually stands, and what moving a defect up
a tier would take. It also asserts the tiers do not regress, so a change that
downgrades a catch fails rather than quietly reducing coverage.

This measures the DETECTION of bad design, which is what can be checked without
a live model. It does not measure whether the parts are good — only a real run
can show that.
"""

import re

from _harness import ROOT, check, report, section

import llm
import pipeline
from agents.design_knowledge import DESIGN_DEFECTS

MEASURED, VISION, PROMPTED = "MEASURED", "VISION ", "PROMPTED"

#: defect -> (tier, the signal, what would move it up a tier)
COVERAGE = {
    "D1 UNFINISHED": (
        MEASURED,
        "fillet/chamfer features in the timeline, whose tail is no longer elided",
        None,
    ),
    "D2 NOT AN OBJECT": (
        VISION,
        "bbox_fill hints at a primitive, but 'reads as designed' is a judgement",
        "no deterministic signal exists for this; it is inherently visual",
    ),
    "D3 UNUSABLE": (
        VISION,
        "a grip's clear opening is not in the state at all",
        "export hole/loop inner dimensions from the add-in, then check against "
        "the human-factors numbers",
    ),
    "D4 HOLLOW MISSING": (
        MEASURED,
        "bbox_fill — a shelled vessel is far below the solid of the same envelope",
        None,
    ),
    "D5 DISJOINT": (
        MEASURED,
        "body count in the state",
        None,
    ),
    "D6 WRONG STANCE": (
        MEASURED,
        "base_footprint_mm2 for 'can it stand', envelope check for orientation",
        None,
    ),
    "D7 INCOHERENT": (
        PROMPTED,
        "fillet radii are not reported per feature, so nothing compares them",
        "export each fillet's radius from the add-in and check they form one "
        "family (R, 2R, 3R)",
    ),
    "D8 UNMAKEABLE": (
        PROMPTED,
        "wall thickness and overhang angles are not measured anywhere",
        "measure minimum wall thickness and maximum overhang angle in the "
        "add-in; both are computable from the BRep",
    ),
    "D9 OFF-PROPORTION": (
        MEASURED,
        "envelope_mm declared by the planner vs the built bounding box",
        None,
    ),
}

# ── the tiers have to be true, not just asserted ─────────────────────────────
STATE_SRC = (ROOT / "llm.py").read_text()
PIPE_SRC = (ROOT / "pipeline.py").read_text()
INSPECTOR = __import__("agents").analysisAgent.INSTRUCTIONS

#: defect -> (does the signal exist in the code?, the word the inspector must
#: be pointed at). Both halves matter: a signal nothing tells the reviewer to
#: read is not a catch, and an instruction with no signal behind it is PROMPTED.
SIGNAL_EXISTS = {
    "D1 UNFINISHED":     (lambda: hasattr(llm, "TIMELINE_SHOWN"), "timeline"),
    "D4 HOLLOW MISSING": (lambda: "bbox_fill" in STATE_SRC, "bbox_fill"),
    "D5 DISJOINT":       (lambda: "Bodies (" in STATE_SRC, "Bodies"),
    "D6 WRONG STANCE":   (lambda: "base_footprint_mm2" in STATE_SRC
                                  and hasattr(pipeline, "_envelope_check"),
                          "base_footprint_mm2"),
    "D9 OFF-PROPORTION": (lambda: "_envelope_check" in PIPE_SRC, "envelope"),
}

section("Design-quality coverage by defect")
rubric_codes = {f"D{n}" for n in range(1, 10)}
for name, (tier, signal, upgrade) in COVERAGE.items():
    print(f"  {tier}  {name:<20} {signal}")
    if upgrade:
        print(f"            {'':<20} → to upgrade: {upgrade}")

tiers = [t for t, _, _ in COVERAGE.values()]
measured = tiers.count(MEASURED)
vision = tiers.count(VISION)
prompted = tiers.count(PROMPTED)

section("Score")
print(f"  MEASURED  {measured}/9   — harness computes it; cannot be missed")
print(f"  VISION    {vision}/9   — reviewer must notice it in the render")
print(f"  PROMPTED  {prompted}/9   — only an instruction; nothing detects a miss")
print(f"\n  Deterministic coverage: {measured}/9 ({measured / 9:.0%})")

section("the scorecard describes the system as it actually is")
check("every rubric code is accounted for",
      {n.split()[0] for n in COVERAGE} == rubric_codes,
      f"missing: {sorted(rubric_codes - {n.split()[0] for n in COVERAGE})}")
for name, (probe, word) in SIGNAL_EXISTS.items():
    check(f"{name} really is MEASURED — the signal exists in the code", probe())
    check(f"  ...and the inspector is pointed at `{word}`",
          word.lower() in INSPECTOR.lower())
    check(f"  ...and the scorecard agrees {name} is MEASURED",
          COVERAGE[name][0] == MEASURED)
# Claiming MEASURED without a verifiable signal would be the easiest way to
# inflate this score, so every such claim must appear in SIGNAL_EXISTS above.
for name, (tier, _, upgrade) in COVERAGE.items():
    if tier == MEASURED:
        check(f"{name}: MEASURED is backed by a checked signal",
              name in SIGNAL_EXISTS)
    else:
        check(f"{name}: a non-MEASURED tier says what would upgrade it",
              bool(upgrade))

section("coverage must not regress")
# A change that downgrades a catch should fail here rather than quietly
# reducing what the system can detect.
check("at least 5 of 9 defects are deterministically measured", measured >= 5,
      f"{measured}/9")
check("no defect is entirely uncovered",
      all(t in (MEASURED, VISION, PROMPTED) for t in tiers))
check("the rubric still defines all nine",
      len({m for m in re.findall(r"\bD(\d)\b", DESIGN_DEFECTS)}) == 9)

raise SystemExit(report(min_checks=20))
