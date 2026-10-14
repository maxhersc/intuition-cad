"""A part has to DO its job, and the plan has to argue it in directions.

Every measured rule in `design_checks` sized a form — a space, a wall, a member,
a proportion — and none asked what the part was FOR. So a plan could clear all
of them and be an object that does not work: a holder open at both ends is a
correctly proportioned, correctly walled, correctly finished slot, and no
number the harness exports tells a pocket that holds from a tunnel that does
not.

`design_intent.function` makes the plan state what the part holds and how, in
the one vocabulary every part shares — the six directions an article can leave
by — and `_function_findings` checks the declaration against ITSELF. It never
infers what an object is, so nothing here is written for any one object: the
articles below are deliberately a mix (a key tag, a pen, a cable, a napkin, a
coat), and a check that only worked for the case that prompted it would be a
patch rather than logic.

Half of this module is the false-positive half. A finding on a correct part is
the failure this codebase guards hardest against, so every kind of part that
legitimately breaks a naive rule — a hook that is open on all sides, a cable
clip open at both ends, a vessel whose one wall is all four sides — is driven
through and must come back silent.
"""

import json

from _harness import check, report, section

import agents.designPlannerAgent as planner
import design_checks
from design_checks import check_plan

BASE_STEPS = [
    "1. Create parameters and extrude the outer block 40 x 20 x 30 -> body 'Block'.",
    "2. Shell 'Block' with the top face removed, wall 3 mm — the floor is 3 mm.",
    "3. Fillet the outside edges R1.5.",
]


def plan(function, steps=None, params=None):
    return {
        "design_intent": {
            "archetype": "A small block-shaped holder with one pocket.",
            "stance": "Stands on XY, 40 x 20 x 30.",
            "key_move": "One extruded block with a pocket cut into it.",
            "signature": "A 1.5 mm rounded edge all round so it handles softly.",
            "finishing": "R1.5 on every outside edge.",
            "function": function,
            "envelope_mm": {"width": 40, "depth": 20, "height": 30},
        },
        "parameters": params if params is not None else [
            {"name": "wall", "value_mm": 3, "description": "wall"}],
        "steps": steps if steps is not None else BASE_STEPS,
    }


def fn_findings(function, **kw):
    return [f for f in check_plan(plan(function, **kw))
            if "design_intent.function" in f.text
            or "gravity" in f.text and f.code == "D3"
            or "can leave by" in f.text or "holding it up" in f.text]


def blocking(function, **kw):
    return [f for f in fn_findings(function, **kw) if f.blocking]


def advisory(function, **kw):
    return [f for f in fn_findings(function, **kw) if not f.blocking]


def says(findings, needle):
    return any(needle in f.text for f in findings)


# ═══════════════════════════════════════════════════════════════════════════
section("a part that holds nothing, and parts that hold correctly, are silent")

NONE = {"mode": "none", "holds": "none"}
check("a part that holds nothing needs no more than saying so",
      fn_findings(NONE) == [], [f.text[:90] for f in fn_findings(NONE)])
check("'none' in the planner's own words is still none",
      fn_findings({"mode": "none", "holds": "None — a plain decorative block"})
      == [])

CLOSED_ALL = {"-Z": "the 3 mm floor left by the shell (step 2)",
              "+X -X +Y -Y": "the 3 mm walls (step 2)"}
VESSEL = {"job": "holds a drink", "holds": "a drink, 300 ml", "mode": "encloses",
          "access": "+Z", "down": "-Z", "through": "none",
          "closed_by": {"-Z": "closed floor, one wall of shell (step 2)",
                        "sides": "the 3 mm wall all round (step 2)"},
          "retainer": "none — the opening faces straight up, so gravity keeps it in"}
check("a vessel: one wall that is all four sides, open straight up, no retainer",
      blocking(VESSEL) == [] and advisory(VESSEL) == [],
      [f.text[:100] for f in fn_findings(VESSEL)])
check("the planner's own worked example passes its own function check",
      [f for f in check_plan(planner.EXAMPLE_PLAN)
       if f.blocking and "function" in f.text] == [])

HOOK = {"holds": "a coat on a hanger loop", "mode": "supports", "down": "-Z",
        "closed_by": {"-Z": "the upturned 3 mm hook curl under the loop (step 2)"},
        "retainer": "none"}
check("a hook is open on every side and that is correct for something that "
      "SUPPORTS: only what is under the article matters",
      blocking(HOOK) == [], [f.text[:100] for f in fn_findings(HOOK)])

CLIP = {"holds": "a cable 6 mm across, longer than the clip", "mode": "encloses",
        "access": "+Y", "down": "any", "through": "Z",
        "closed_by": {"-Y": "the 3 mm back wall (step 2)",
                      "+X -X": "the 3 mm side walls (step 2)"},
        "retainer": "a 0.5 mm narrowing of the mouth so the cable snaps in "
                    "(step 3)"}
CLIP_STEPS = BASE_STEPS + [
    "4. Cut the mouth and narrow it by 0.5 mm so the cable snaps in."]
check("a cable clip is open at both ends on purpose: `through` says so",
      blocking(CLIP, steps=CLIP_STEPS) == [],
      [f.text[:100] for f in fn_findings(CLIP, steps=CLIP_STEPS)])
check("  ...and without `through` the same clip reports the ends it never closed",
      says(blocking({**CLIP, "through": "none"}, steps=CLIP_STEPS), "+Z")
      and says(blocking({**CLIP, "through": "none"}, steps=CLIP_STEPS), "-Z"))

RING = {"holds": "a rolled napkin 40 mm across", "mode": "encloses",
        "access": "+Z", "down": "-Z", "through": "Z",
        "closed_by": {"sides": "the 3 mm ring wall (step 2)"},
        "retainer": "none — it stands on a table with the napkin standing in it"}
check("a ring the article slides through, standing upright, needs no retainer",
      blocking(RING) == [], [f.text[:100] for f in fn_findings(RING)])

SIDEWAYS_OK = {"holds": "a flat key tag 30 x 12 x 2 mm", "mode": "encloses",
               "access": "+Y", "down": "-Z", "article_mm": [30, 12, 2],
               "cavity_mm": [32, 15, 3.5],
               "closed_by": {"-Y": "the 3 mm back wall (step 2)",
                             "+X -X": "the 3 mm side walls (step 2)",
                             "-Z": "the 3 mm floor (step 2)",
                             "+Z": "the 3 mm roof over the pocket (step 2)"},
               "retainer": "a 0.3 mm detent bump on each side wall 2 mm in from "
                           "the mouth (step 4)"}
SIDEWAYS_STEPS = BASE_STEPS + [
    "4. Add a 0.3 mm detent bump to each side wall, 2 mm in from the mouth.",
    "5. Cut the pocket 32 x 15 x 3.5 mm into the +Y face, with a 14 mm wide "
    "thumb notch 6 mm into the roof at the mouth so the tag can be slid out."]
check("a pocket entered from the SIDE is fine once something keeps the article in",
      blocking(SIDEWAYS_OK, steps=SIDEWAYS_STEPS) == [],
      [f.text[:100] for f in fn_findings(SIDEWAYS_OK, steps=SIDEWAYS_STEPS)])

# ═══════════════════════════════════════════════════════════════════════════
section("the declaration itself has to be there and readable")

for label, value in [("missing", None), ("empty", ""), ("a string", "holds a pen"),
                     ("a list", ["holds", "a pen"])]:
    found = blocking(value)
    check(f"function {label} blocks, as ONE finding",
          len(found) == 1 and found[0].code == "D3", len(found))
check("the missing-function finding says it is missing, and what to write",
      says(blocking(None), "is missing") and says(blocking(None), "holds")
      and says(blocking(None), "closed_by"))
check("an empty function is 'missing' too, not 'an object of the wrong type'",
      says(blocking(""), "is missing"))

check("an unknown mode blocks and names the three it can be",
      says(blocking({"mode": "contains", "holds": "a pen"}),
           "encloses") and says(blocking({"mode": "contains", "holds": "a pen"}),
                                "supports"))
check("none beside an article is a contradiction",
      says(blocking({"mode": "none", "holds": "a 6 mm pen"}), "cannot both be true"))
check("a holding mode with no article is refused",
      says(blocking({"mode": "encloses", "holds": "none",
                     "access": "+Z", "down": "-Z", "closed_by": {}}),
           "names no article"))

BROKEN = {"holds": "a pen", "mode": "encloses", "access": "the open end",
          "down": "downwards", "closed_by": ["floor"]}
found = blocking(BROKEN)
check("an unreadable declaration is ONE finding naming every unreadable field, "
      "not a pile of symptoms",
      len(found) == 1 and "access" in found[0].text and "down" in found[0].text
      and "closed_by" in found[0].text, len(found))

check("'access' with two directions is not an access",
      says(blocking({**VESSEL, "access": "+Z and -Z"}), "ONE"))
check("the unicode minus and en dash are read as a minus sign",
      blocking({**VESSEL, "down": "−Z", "access": "+Z",
                "closed_by": {"–Z": "floor (step 2)",
                              "sides": "wall (step 2)"}}) == [])
check("a stray word in `access` is not read as the four lateral directions",
      blocking({**VESSEL, "access": "+Z, the open side"}) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("encloses: one opening, every other direction closed")

TUNNEL = {"holds": "a flat key tag 30 x 12 x 2 mm", "mode": "encloses",
          "access": "+Y", "down": "-Z", "article_mm": [30, 12, 2],
          "cavity_mm": [32, 15, 3.5],
          "closed_by": {"+X -X": "the 3 mm side walls (step 2)",
                        "-Z": "the 3 mm floor (step 2)",
                        "+Z": "the 3 mm roof (step 2)"},
          "retainer": "a 0.3 mm detent bump on each side wall (step 4)"}
found = blocking(TUNNEL, steps=SIDEWAYS_STEPS)
check("a pocket open at BOTH ends is blocked, and the open end is named",
      len(found) == 1 and "-Y" in found[0].text and "can leave by 1 direction"
      in found[0].text, [f.text[:140] for f in found])
check("  ...with the fix: close it, or say the article runs through",
      "through" in found[0].text and "closed_by" in found[0].text)

NO_WALLS = {**TUNNEL, "closed_by": {"-Z": "the 3 mm floor (step 2)"}}
found = blocking(NO_WALLS, steps=SIDEWAYS_STEPS)
check("every direction left unclosed is counted, not just the first",
      len(found) == 1 and "can leave by 4 directions" in found[0].text,
      [f.text[:120] for f in found])

check("`closed_by` read the other way round — what, then the direction — closes "
      "the same directions",
      blocking({**VESSEL, "closed_by": {"floor": "-Z (step 2)",
                                         "wall": "+X -X +Y -Y (step 2)"}}) == [])
check("an access that is also listed as closed is a contradiction",
      says(blocking({**VESSEL, "closed_by": {"+Z": "a lid (step 2)",
                                              "-Z": "floor (step 2)",
                                              "sides": "wall (step 2)"}}),
           "AND as closed"))
check("an empty closed_by leaves five directions open",
      says(blocking({**VESSEL, "closed_by": {}}), "5 directions"))
check("`through` exempts both ends of its own axis and no other",
      blocking({**CLIP, "through": "Y"}, steps=CLIP_STEPS) != [])

# ═══════════════════════════════════════════════════════════════════════════
section("a sideways opening is held shut by gravity only if it faces up")

NO_RETAINER = {**SIDEWAYS_OK, "retainer": "none"}
found = blocking(NO_RETAINER, steps=SIDEWAYS_STEPS)
check("an opening that is not straight up needs a retainer",
      len(found) == 1 and "no retainer" in found[0].text
      and "tilted" in found[0].text, [f.text[:100] for f in found])
check("  ...in the planner's own words for 'nothing' too",
      says(blocking({**SIDEWAYS_OK, "retainer": "None — it fits snugly"},
                    steps=SIDEWAYS_STEPS), "no retainer"))
check("an empty retainer is the same as none",
      says(blocking({**SIDEWAYS_OK, "retainer": ""}, steps=SIDEWAYS_STEPS),
           "no retainer"))

check("a retainer is a feature with a size: 'a friction fit' is a wish",
      says(blocking({**SIDEWAYS_OK, "retainer": "a snug friction fit"},
                    steps=SIDEWAYS_STEPS), "carries no number"))
check("a retainer no step builds is blocked",
      says(blocking({**SIDEWAYS_OK,
                     "retainer": "a spring latch 4 mm wide on the rear"},
                    steps=BASE_STEPS), "builds no part of it"))
check("  ...and one a step builds is not, by its words",
      blocking(SIDEWAYS_OK, steps=SIDEWAYS_STEPS) == [])
check("  ...nor one whose NUMBER a step states, in different words",
      blocking({**SIDEWAYS_OK, "retainer": "a squeeze of 0.15 mm on the tag"},
               steps=BASE_STEPS + ["4. Cut the pocket 0.15 mm under the "
                                   "article's thickness.",
                                   "5. Cut the pocket 32 x 15 x 3.5 mm."])
      == [])
check("an access pointing DOWN needs one too",
      says(blocking({**VESSEL, "access": "-Z", "retainer": "none",
                     "closed_by": {"+Z": "a roof (step 2)",
                                   "sides": "wall (step 2)"}}), "no retainer"))
check("a part with no fixed orientation always needs one",
      says(blocking({**VESSEL, "down": "any", "retainer": "none"}),
           "orientation is not fixed"))
check("  ...and says why, differently from the sideways case",
      not says(blocking({**VESSEL, "down": "any", "retainer": "none"}),
               "does not face straight up"))
check("'carried' and 'mounted' read as 'any'",
      says(blocking({**VESSEL, "down": "carried in a bag", "retainer": "none"}),
           "orientation is not fixed"))

# ═══════════════════════════════════════════════════════════════════════════
section("supports: something has to be under it")

check("a support with nothing under the article is blocked",
      says(blocking({**HOOK, "closed_by": {"+Z": "a cap (step 2)"}}),
           "holding it up"))
check("a support with an unknown orientation needs a retainer",
      says(blocking({**HOOK, "down": "any", "retainer": "none"}),
           "no retainer"))
check("  ...and with one that is built and sized it is fine",
      blocking({**HOOK, "down": "any",
                "retainer": "a 25 mm spring clamp jaw (step 3)"},
               steps=BASE_STEPS + ["4. Add a 25 mm spring clamp jaw."]) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("what closes a direction has to be built — advisory, never a block")

GHOST = {**VESSEL, "closed_by": {"-Z": "an iridescent gasket seal (step 9)",
                                 "sides": "the 3 mm wall (step 2)"}}
check("a closure no step mentions is reported as a NOTE",
      says(advisory(GHOST), "iridescent") and blocking(GHOST) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("the check is reached from the real gate, and changes what is replanned")

check("check_plan reaches it",
      any(f.code == "D3" and f.blocking for f in check_plan(plan(None))))
check("a plan with a leaking pocket is blocked at the gate in the planner's words",
      any("can leave by" in t for t in design_checks.blocking_texts(
          check_plan(plan(TUNNEL, steps=SIDEWAYS_STEPS)))))

import pipeline  # noqa: E402

base = plan(VESSEL)
changed = json.loads(json.dumps(base))
changed["design_intent"]["function"]["holds"] = "a drink, 400 ml"
check("the function is part of the plan's buildable substance",
      pipeline._plan_substance(base) != pipeline._plan_substance(changed),
      "a replan whose only change is the function would otherwise be 'unchanged'")

check("the planner is told to emit it, in the protocol and in the checklist",
      '"closed_by"' in planner.INSTRUCTIONS
      and "WALK THROUGH USING IT" in planner.INSTRUCTIONS
      and "THE FUNCTION BLOCK" in planner.INSTRUCTIONS)
import agents.design_knowledge as dk  # noqa: E402
check("the reviewer is told to read it against the brief",
      "design_intent.function" in dk.DESIGN_REVIEW_RUBRIC
      and "BRIEF" in dk.DESIGN_REVIEW_RUBRIC)

# Nothing here may be written for one object: the words that prompted this work
# must not appear in the logic, the knowledge or the planner's instructions.
import inspect  # noqa: E402
import re  # noqa: E402
SRC = (inspect.getsource(design_checks._function_findings)
       + planner.INSTRUCTIONS + dk.DESIGN_DEFECTS)
check("no object-specific vocabulary anywhere in the mechanism",
      not re.search(r"\bSD\b|micro-?sd|memory card", SRC, re.I))

# ═══════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════
section("an article has to FIT the space the plan builds for it")
# The direction check asks whether the article can leave. These ask whether it
# can be there: a part can close five directions perfectly and have a slot a
# millimetre narrower than what it holds. Nothing here is about any one
# object — the articles are a card-shaped tag, a rod and a flat board.


def fit(cavity, article=(30, 12, 2), steps=None, envelope=None, **over):
    fn = {**SIDEWAYS_OK, "article_mm": list(article), "cavity_mm": cavity, **over}
    p = plan(fn, steps=steps if steps is not None else SIDEWAYS_STEPS)
    if envelope:
        p["design_intent"]["envelope_mm"] = envelope
    return [f for f in check_plan(p) if f.code == "D3" and
            ("cavity" in f.text or "cannot go into" in f.text
             or "goes into" in f.text or "rattle" in f.text)]


def fits(cavity, **kw):
    return [f for f in fit(cavity, **kw) if f.blocking]


check("a cavity sized to its article, with clearance, is silent",
      fit([32, 15, 3.5]) == [], [f.text[:90] for f in fit([32, 15, 3.5])])
check("a cavity narrower than the article is blocked, and says by how much",
      says(fits([32, 15, 1.9], steps=SIDEWAYS_STEPS + ["6. 1.9 deep."]),
           "cannot go into the cavity"))
check("a cavity EXACTLY the article's size has no clearance and is blocked",
      says(fits([30, 15, 2], steps=SIDEWAYS_STEPS + ["6. cut 30 x 15 x 2."]),
           "cannot go into the cavity"))
check("  ...and the press-fit minimum is accepted",
      fits([30.2, 15, 2.2], steps=SIDEWAYS_STEPS + ["6. cut 30.2 x 15 x 2.2."])
      == [])
check("the article may go in any orientation: a cross-section that fits only "
      "with the LONG side across is accepted",
      fits([12.6, 30, 2.6], steps=SIDEWAYS_STEPS + ["6. 12.6 x 30 x 2.6."],
           access="+Y", envelope={"width": 40, "depth": 40, "height": 30})
      == [], [f.text[:120] for f in fits([12.6, 30, 2.6])])
check("depth along the opening is not demanded: a deep article stands out",
      fits([32, 10, 3.5], steps=SIDEWAYS_STEPS + ["6. depth 10."]) == [])
NO_ARTICLE_FIELD = {k: v for k, v in SIDEWAYS_OK.items() if k != "article_mm"}
check("the article's size can be read from `holds` when article_mm is missing",
      says([f for f in check_plan(plan({**NO_ARTICLE_FIELD,
                                        "cavity_mm": [32, 15, 1.9]},
                                       steps=SIDEWAYS_STEPS + ["6. 1.9."]))
            if f.blocking], "cannot go into the cavity"))
check("a sized article with NO cavity_mm is blocked: state the space",
      says([f for f in check_plan(plan({k: v for k, v in SIDEWAYS_OK.items()
                                        if k != "cavity_mm"},
                                       steps=SIDEWAYS_STEPS)) if f.blocking],
           "cavity_mm"))
check("an article with no size is not judged (a liquid has nothing to fit)",
      [f for f in check_plan(plan({**VESSEL, "holds": "hot drink, 368 ml"}))
       if "cavity_mm" in f.text] == [])
check("an article that runs THROUGH the part is not judged",
      [f for f in check_plan(plan({**CLIP, "article_mm": [4, 4, 900]},
                                  steps=CLIP_STEPS)) if "cavity_mm" in f.text]
      == [])
check("a cavity far wider than the article rattles — advisory, not a block",
      says(fit([32, 15, 8], steps=SIDEWAYS_STEPS + ["6. 8 deep."]), "rattle")
      and fits([32, 15, 8], steps=SIDEWAYS_STEPS + ["6. 8 deep."]) == [])
# It used to be ADVISORY that an article fits only barely inside — "balanced
# in the mouth" — because the fit was judged in ANY orientation. A 2026-10-10
# SD card holder then cut a 31.6 x 23.6 x 2.1 cavity for a 32 x 24 x 2.1 card
# and passed, by standing the card on end in a 2.1 deep pocket. Only an
# orientation that holds the article is judged now.
check("an article that fits only standing barely inside is BLOCKED: it is not held",
      says(fits([32, 2, 3.5], steps=SIDEWAYS_STEPS + ["6. 2 deep."]),
           "in any way that holds it"))
_SD = {**SIDEWAYS_OK, "holds": "a standard SD card 32 x 24 x 2.1 mm",
       "access": "+Z", "article_mm": [32, 24, 2.1],
       "closed_by": {"-Z": "the floor (step 2)", "sides": "the walls (step 2)"},
       "retainer": "none — the opening faces straight up"}
_sd = [f for f in check_plan(plan({**_SD, "cavity_mm": [31.6, 23.6, 2.1]},
                                  steps=BASE_STEPS + ["4. pocket 31.6 x 23.6 x 2.1, "
                                                      "with a thumb notch 14 x 6"]))
       if f.blocking and "cannot go into" in f.text]
check("a card pocket smaller than the card is blocked, not passed on end",
      len(_sd) == 1 and "24 x 32" in _sd[0].text, [f.text[:160] for f in _sd])
check("  ...and the same pocket with clearance is not",
      [f for f in check_plan(plan({**_SD, "cavity_mm": [32.4, 24.4, 2.5]},
                                  steps=BASE_STEPS + ["4. pocket 32.4 x 24.4 x 2.5, "
                                                      "with a thumb notch 14 x 6"]))
       if f.blocking and "cannot go into" in f.text] == [])
check("a cavity bigger than the envelope with its walls is blocked",
      says(fits([39.5, 15, 3.5], steps=SIDEWAYS_STEPS + ["6. 39.5 wide."]),
           "does not fit inside the declared envelope"))
check("  ...a cavity that leaves no floor along the opening is blocked too",
      says(fits([32, 19.5, 3.5], steps=SIDEWAYS_STEPS + ["6. 19.5 deep."]),
           "does not fit inside the declared envelope"))
check("a cavity no step or parameter states is blocked: nothing builds it",
      says(fits([32, 15, 3.5], steps=BASE_STEPS), "nothing builds the space"))
check("  ...and one built from only some of its numbers is advisory",
      says(fit([32, 15, 3.5],
               steps=BASE_STEPS + ["4. 0.3 mm detent bump",
                            "5. slot 32 wide, thumb notch 14 x 6."]),
           "no step or parameter states")
      and not any(f.blocking for f in fit(
          [32, 15, 3.5],
          steps=BASE_STEPS + ["4. 0.3 mm detent bump",
                            "5. slot 32 wide, thumb notch 14 x 6."])))
check("  ...a cavity that leaves exactly one wall along the opening is fine",
      fits([32, 19, 3.5], steps=SIDEWAYS_STEPS + ["6. 19 deep."]) == [])
LEAKY_AND_TIGHT = plan({**TUNNEL, "closed_by": {"-Z": "floor (step 2)"},
                        "cavity_mm": [1, 1, 1]},
                       steps=SIDEWAYS_STEPS + ["6. cavity 1 x 1 x 1."])
leak_msgs = [f.text for f in check_plan(LEAKY_AND_TIGHT) if f.blocking]
check("a plan that still leaks is told about the leak first, not also the fit",
      any("can leave by" in t for t in leak_msgs)
      and not any("cannot go into" in t for t in leak_msgs),
      [t[:60] for t in leak_msgs])

# ═══════════════════════════════════════════════════════════════════════════
section("an article has to come OUT again: proud of the mouth, or a way in "
        "for a finger")
# 20261007_232546 cut a 2.5 mm pocket for a 2.1 mm SD card; a 2026-10-10
# baseline run sank each 50 mm AA cell into a 52 mm hole for a brief that said
# "pulled out with two fingers". Both fitted, so the fit check passed them.

CELL = {"holds": "one AA cell, 14.5 x 14.5 x 50.5 mm", "mode": "encloses",
        "access": "+Z", "down": "-Z", "article_mm": [14.5, 14.5, 50.5],
        "closed_by": {"-Z": "the 3 mm floor (step 2)",
                      "sides": "the 3 mm walls (step 2)"},
        "retainer": "none — the opening faces straight up"}


def release(depth, steps=None, params=None, **over):
    fn = {**CELL, "cavity_mm": [15, 15, depth], **over}
    p = plan(fn, steps=steps if steps is not None else BASE_STEPS + [
        f"4. Cut a Ø15 hole {depth:g} mm deep into the top face."],
        params=params)
    p["design_intent"]["envelope_mm"] = {"width": 40, "depth": 40,
                                         "height": 80}
    return [f for f in check_plan(p) if "cannot be taken out" in f.text]


def _one(found):
    """The single finding's text, or "" — so a missing finding FAILS the
    check that reads it rather than crashing the module."""
    return found[0].text if len(found) == 1 and found[0].blocking else ""


check("an article sunk below the mouth with no way in for a finger is blocked",
      "BELOW the mouth" in _one(release(52)))
check("  ...and the finding writes the depth that WOULD work",
      "no deeper than 44.5 mm" in _one(release(52)), _one(release(52)))
# A 2.1 mm SD card in a 2.5 mm pocket (20261012): the depth that would let
# 6 mm stand proud is negative, and the gate told a planner to build it.
_card = _one(release(2.5, holds="a full-size SD card, 32 x 24 x 2.1 mm",
                     article_mm=[32, 24, 2.1], cavity_mm=[32.4, 24.4, 2.5]))
check("an article too thin to stand proud is told only to cut a notch",
      "BELOW the mouth" in _card and "cannot stand 6 mm proud" in _card
      and "finger notch" in _card and "no deeper than -" not in _card, _card)
check("an article flush with the mouth is blocked too",
      "flush" in _one(release(50.5)))
check("one standing proud by less than a fingertip is blocked",
      "3.5 mm proud" in _one(release(47)))
check("one standing proud by enough to grip is silent",
      release(44.5) == [] and release(30) == [])
# 20261012_105938: five USB drives "at most 3 in long" got 70 mm pockets, and
# a 55 mm drive sank 15 mm under the rim. The cavity takes the longest; the
# depth has to let the SHORTEST stand proud.
def release_varied(depth, shortest):
    fn = {**CELL, "cavity_mm": [15, 15, depth]}
    p = plan(fn, steps=BASE_STEPS + [
        f"4. Cut a Ø15 hole {depth:g} mm deep into the top face."])
    p["design_intent"]["envelope_mm"] = {"width": 40, "depth": 40,
                                         "height": 80}
    req = {"article": {"what": "AA cell", "size_mm": [14.5, 14.5, 50.5],
                       "shortest_mm": shortest}}
    return [f for f in check_plan(p, req) if "cannot be taken out" in f.text]


check("a depth the longest stands proud of, but the shortest sinks in, is blocked",
      "no deeper than 34 mm" in _one(release_varied(44.5, 40.0)),
      _one(release_varied(44.5, 40.0)))
check("  ...and a depth the shortest stands proud of is silent",
      release_varied(34, 40.0) == [])
check("  ...as is the same depth when every real one is one length",
      release(44.5) == [])
NOTCH = BASE_STEPS + ["4. Cut a Ø15 hole 52 mm deep into the top face.",
                      "5. Cut a finger notch 14 mm wide and 8 mm deep through "
                      "the wall at the mouth of each hole."]
check("a sunk article with a finger notch that reaches it is silent",
      release(52, steps=NOTCH) == [])
SHALLOW = [{"name": "wall", "value_mm": 3, "description": "wall"},
           {"name": "grip_depth", "value_mm": 0.5,
            "description": "counterbore depth for easy finger grip"}]
check("a named finger feature too shallow to reach the article is blocked, "
      "and says so",
      "reaches at most 0.5 mm" in _one(release(52, params=SHALLOW)))
check("a step naming a notch with no size is taken at its word",
      release(52, steps=BASE_STEPS + ["4. Cut a Ø15 hole 52 mm deep.",
                                      "5. Cut a thumb notch at each mouth."])
      == [])
check("a step's own NUMBER is not read as the notch's size",
      len(release(52, steps=BASE_STEPS + [
          "4. Cut a Ø15 hole 52 mm deep.",
          "12. Add a finger scoop 1 mm deep."])) == 1)
check("an article that is INSTALLED (a magnet) sits flush on purpose",
      release(50.5, holds="a disc magnet 14.5 x 14.5 x 50.5 mm") == [])
check("a mouth a lid closes is silent: the article comes out when it is off",
      release(52, steps=BASE_STEPS + ["4. Cut a Ø15 hole 52 mm deep.",
                                      "5. Extrude the lid 2 mm on top."]) == [])
_side = [f for f in check_plan(plan(
    {**SIDEWAYS_OK}, steps=BASE_STEPS + [
        "4. Add a 0.3 mm detent bump to each side wall, 2 mm in from the mouth.",
        "5. Cut the pocket 32 x 15 x 3.5 mm into the +Y face."]))
    if "cannot be taken out" in f.text]
check("a sideways opening is judged along ITS axis: a tag slid fully into a "
      "side pocket with nothing to push it out by is blocked",
      "12 mm along Y in a cavity 15 mm deep" in _one(_side),
      [f.text[:120] for f in _side])

from agents.design_knowledge import MECHANISM_METHODS  # noqa: E402
from agents.requirementsAgent import INSTRUCTIONS as REQ  # noqa: E402

_flat = " ".join(MECHANISM_METHODS.split())
check("the check's numbers are the ones the method TEACHES the planner",
      f"at least {design_checks.RELEASE_MIN_PROUD_MM:g} mm of it standing proud"
      in _flat
      and f"at least {design_checks.RELEASE_NOTCH_WIDTH_MM:g} mm wide and "
          f"{design_checks.RELEASE_NOTCH_DEPTH_MM:g} deep" in _flat)
_req = " ".join(REQ.split())
check("  ...and the ones requirementsAgent is told, since it writes the "
      "pocket the planner then builds",
      f"at least {design_checks.RELEASE_MIN_PROUD_MM:g} mm of the article "
      f"standing proud" in _req
      and f"at least {design_checks.RELEASE_NOTCH_WIDTH_MM:g} mm wide" in _req)
section("the plan's article is the SPEC's article, at the spec's size")
# 2026-10-10: a holder for "a TV remote control, about 45 mm wide, 20 mm thick
# and 170 mm long". The spec put those numbers in dimensions_mm as the
# holder's size, and the planner declared the remote as 44 x 168 x 14 so it
# would fit — an article nobody stated.

REMOTE = {"what": "TV remote control", "size_mm": [45, 20, 170],
          "count": 1, "source": "user"}
_REMOTE_FN = {"holds": "a TV remote", "mode": "encloses", "access": "+Z",
              "down": "-Z", "article_mm": [45, 20, 170],
              "closed_by": {"-Z": "the floor (step 2)",
                            "sides": "the walls (step 2)"},
              "retainer": "none — the opening faces straight up"}


def article_findings(article_mm=None, spec_article=REMOTE, dims=None, **fn):
    f = {**_REMOTE_FN, **fn}
    if article_mm is None:
        f.pop("article_mm")
    else:
        f["article_mm"] = article_mm
    spec = {"part": "remote holder"}
    if spec_article is not None:
        spec["article"] = spec_article
    if dims is not None:
        spec["dimensions_mm"] = dims
    return [x for x in design_checks._article_spec_findings(
        {"function": f}, spec)]


_shrunk = article_findings([44, 168, 14])
check("an article DECLARED smaller than the spec's is blocked",
      len(_shrunk) == 1 and _shrunk[0].blocking
      and "44 x 168 x 14" in _shrunk[0].text and "45 x 20 x 170" in _shrunk[0].text,
      [x.text[:140] for x in _shrunk])
check("the spec's article, in any order, is silent",
      article_findings([170, 45, 20]) == [])
check("  ...and so is a rounding difference",
      article_findings([45.2, 20, 170]) == [])
_missing = article_findings(None)
check("an enclosing plan that does not state the spec's article is told to copy it",
      len(_missing) == 1 and _missing[0].blocking
      and "[45, 20, 170]" in _missing[0].text)
check("  ...but a part that only SUPPORTS it is not asked for article_mm",
      article_findings(None, mode="supports") == [])
check("a spec with no article — every spec before the field — is silent",
      article_findings([44, 168, 14], spec_article=None) == [])
check("  ...and so is one whose article has no readable size",
      article_findings([44, 168, 14], spec_article={"what": "water"}) == [])
_conflated = [x for x in article_findings(
    [45, 20, 170], dims={"length": 170, "width": 45, "thickness": 20})
    if not x.blocking]
check("a spec whose PART is the article's own size is pointed out — advisory",
      len(_conflated) == 1 and "larger than it" in _conflated[0].text)
check("  ...and a part larger than its article is not",
      [x for x in article_findings(
          [45, 20, 170], dims={"length": 180, "width": 55, "thickness": 28})
       if not x.blocking] == [])
_full = check_plan(plan({**_REMOTE_FN, "article_mm": [44, 168, 14],
                         "cavity_mm": [45, 15, 170]}),
                   {"part": "remote holder", "article": REMOTE})
check("the check is reached from check_plan with the spec",
      any("not yours to change" in x.text and x.blocking for x in _full))

from agents.requirementsAgent import INSTRUCTIONS as _REQ_TEXT  # noqa: E402
from agents.designPlannerAgent import INSTRUCTIONS as _PLAN_TEXT  # noqa: E402
check("requirementsAgent is told the article is not the part, and where it goes",
      "THE ARTICLE IS NOT THE PART" in _REQ_TEXT and '"size_mm"' in _REQ_TEXT)
check("  ...and the planner to copy it exactly",
      "EXACTLY its size_mm" in _PLAN_TEXT)

# ═══════════════════════════════════════════════════════════════════════════
section("a rejection carries the answer; the method is taught BEFORE the plan")
# Rejecting a plan teaches only after the fact, at a planner call a round. The
# same arithmetic that rejects a cavity can write one that fits, so the finding
# hands it back; and the order of the decisions is stated in the knowledge.
import re

import agents.design_knowledge as knowledge
import fusion_actions

hint = design_checks.cavity_hint([30, 12, 2], "+Y")
check("the hint stands the longest side along the opening",
      "30 mm" in hint and "along Y" in hint, hint)
check("  ...adds the slip clearance to the other two sides (2.4 and 12.4)",
      "12.4 x 2.4" in hint or "2.4 x 12.4" in hint, hint)
check("  ...and takes 40% of the length as depth, rounded up to half a mm",
      "12 mm deep" in hint, hint)
check("the hint works for any article, not a card: a rod 6 x 6 x 140",
      "6.4 x 6.4" in design_checks.cavity_hint([6, 6, 140], "+Z")
      and "56 mm deep" in design_checks.cavity_hint([6, 6, 140], "+Z"))
for label, found in (
        ("a cavity that cannot take the article",
         fits([32, 15, 1.9], steps=SIDEWAYS_STEPS + ["6. 1.9 deep."])),
        ("a missing cavity_mm",
         [f for f in check_plan(plan({k: v for k, v in SIDEWAYS_OK.items()
                                      if k != "cavity_mm"},
                                     steps=SIDEWAYS_STEPS)) if f.blocking]),
        ("a cavity that rattles",
         fit([32, 15, 8], steps=SIDEWAYS_STEPS + ["6. 8 deep."])),
        ("an article balanced in the mouth",
         fit([32, 2, 3.5], steps=SIDEWAYS_STEPS + ["6. 2 deep."]))):
    check(f"{label}: the finding includes numbers that would fit",
          says(found, "A workable cavity"), [f.text[-120:] for f in found])

# The method itself.
check("the method is in what the PLANNER reads",
      "HOW A PART THAT HOLDS SOMETHING IS MADE TO WORK"
      in knowledge.DESIGN_KNOWLEDGE)
check("  ...and not in the reviewers' rubric, which is sized by what it acts on",
      "HOW A PART THAT HOLDS SOMETHING IS MADE TO WORK"
      not in knowledge.DESIGN_REVIEW_RUBRIC)
named = set(re.findall(r"\[([a-z_]+)\]", knowledge.MECHANISM_METHODS))
check("every action the method names exists in the catalog",
      named and all(fusion_actions.get(a) for a in named),
      sorted(a for a in named if not fusion_actions.get(a)))
m = knowledge.MECHANISM_METHODS
check("the method states the fit ladder the check enforces (press 0.2)",
      "press fit 0.2" in m
      and design_checks.ARTICLE_MIN_CLEARANCE_MM == 0.2)
check("  ...the slip fit the hint uses (0.4)",
      "slip fit 0.4" in m and design_checks.ARTICLE_SLIP_CLEARANCE_MM == 0.4)
check("  ...the rattle limit (about 3 mm)",
      "~3 mm" in m and design_checks.ARTICLE_LOOSE_MM == 3.0)
check("  ...the insertion floor (a quarter) and the working depth (40%)",
      "quarter of the article's length" in m and "40%" in m
      and design_checks.ARTICLE_MIN_INSERTION == 0.25
      and design_checks.ARTICLE_WORKING_INSERTION == 0.4)
check("the method names no object: it is written by need",
      not re.search(r"\b(card|mug|phone|bottle|key|coin|pen|hinge)\b", m, re.I),
      re.findall(r"\b(card|mug|phone|bottle|key|coin|pen|hinge)\b", m, re.I))


section("a leaking declaration sent through the REAL gate is replanned, not approved")
# Every check above is on the function; this is the call site. Deleting
# `_function_findings` from `check_plan` leaves each of them passing a plan that
# the gate then waves through, which is the miss this suite records for every
# check that is not driven where it is used.

CALLS: list[str] = []
PROMPTS: dict[str, list[str]] = {}
FIXED = plan({**TUNNEL, "closed_by": {**TUNNEL["closed_by"],
                                      "-Y": "the 3 mm back wall (step 2)"}},
             steps=SIDEWAYS_STEPS)
LEAKING = plan(TUNNEL, steps=SIDEWAYS_STEPS)
REPLIES = {"designReviewAgent": {"thought": "fine", "tool": "verdict",
                                 "pass": True, "issues": []},
           "designPlannerAgent": {**FIXED, "thought": "closed it", "tool": "plan"}}


def fake(agent, prompt, image_path=None, status=None):
    CALLS.append(agent)
    PROMPTS.setdefault(agent, []).append(prompt)
    return pipeline.parse_agent_output(json.dumps(REPLIES[agent]), agent)


pipeline.get_agent_decision = fake
pipeline.emit = lambda kind, **kw: None
ctx = pipeline.PipelineContext(brief="a small holder")
ctx.requirements = {"part": "holder"}
ctx.plan = {k: LEAKING[k] for k in ("design_intent", "parameters", "steps")}
pipeline.stage_design_gate(ctx, lambda *a, **k: None)
check("a reviewer that approves a leaking plan is overruled and the plan goes back",
      CALLS.count("designPlannerAgent") == 1, CALLS)
check("  ...with the finding in the replan, naming the direction",
      "can leave by" in PROMPTS["designPlannerAgent"][0]
      and "-Y" in PROMPTS["designPlannerAgent"][0])
check("  ...and the reviewer was handed the same finding as a failed measurement",
      "can leave by" in PROMPTS["designReviewAgent"][0])
check("  ...and the corrected plan is what the builder gets",
      ctx.plan["design_intent"]["function"]["closed_by"].get("-Y") is not None
      and not ctx.design_notes)

# ═══════════════════════════════════════════════════════════════════════════
section("a box with a lid holds ALL of its article, lying flat")
# 20261011_214700: a Pi 5 case (85 x 56 x 17.6) with a 6.6 mm cavity was told
# "A workable cavity: 18 x 56.4 mm across ... 34 mm deep — the article's
# longest side stood along the opening ... 40% of its length inside": the
# holder's answer, standing the board on its edge in a box with a lid.
import design_checks as _dc  # noqa: E402
_PI_FN = {"holds": "Raspberry Pi 5 board", "mode": "encloses", "access": "+Z",
          "article_mm": [85, 56, 17.6]}
_BOX = {"steps": ["1. [enclosure] length 95, width 66, height 30, wall 2, "
                  "closure screws."]}
def _mine(found):
    """The findings about the fit itself, not the cavity's bookkeeping."""
    return [f for f in found if "workable cavity" in f.text.lower()
            or "under the lid" in f.text or "cannot go into" in f.text]


_shallow = _dc._article_fit_findings({**_PI_FN, "cavity_mm": [85.4, 56.4, 6.6]},
                                     {}, _BOX, "Raspberry Pi 5 board", "+Z", False)
check("an enclosed article standing out of a lidded box is blocked",
      any(f.blocking and "does not fit under the lid" in f.text
          and "18 mm deep along Z" in f.text for f in _mine(_shallow)),
      [f.text[:120] for f in _shallow])
check("  ...and the hint lays it flat, all of it inside",
      any("85.4 x 56.4 mm across" in f.text and "at least 18 mm deep" in f.text
          for f in _shallow), [f.text for f in _shallow])
_tight = _mine(_dc._article_fit_findings({**_PI_FN, "cavity_mm": [85, 56, 30]},
                                         {}, _BOX, "Raspberry Pi 5 board", "+Z", False))
check("  ...and a board that only goes in on its end is blocked, told to lie flat",
      any(f.blocking and "lying flat" in f.text and "40%" not in f.text
          for f in _tight), [f.text for f in _tight])
check("a lidded box deep enough for all of it is silent",
      _mine(_dc._article_fit_findings({**_PI_FN, "cavity_mm": [85.4, 56.4, 18]}, {},
                                      _BOX, "Raspberry Pi 5 board", "+Z", False)) == [])
check("a holder with no lid still takes a share, and is told the holder's way",
      not any(f.blocking for f in _mine(_dc._article_fit_findings(
          {**_PI_FN, "cavity_mm": [85.4, 56.4, 8]}, {}, {"steps": []},
          "Raspberry Pi 5 board", "+Z", False)))
      and "40% of its length" in _dc.cavity_hint([85, 56, 17.6], "+Z"))



# ═══════════════════════════════════════════════════════════════════════════
section("every pocket of a holder has a notch that actually reaches it")
# 20261012_035555, four SD cards in a row: all four notches cut through the
# end faces. Only the outer two pockets were reached; the kernel refused the
# two long notches meant for the inner ones, and two cards were left in
# pockets nothing could get them out of.
import design_checks as _dcn  # noqa: E402


def _tray(notches):
    return {"design_intent": {"function": {"article_mm": [32, 24, 2.1]}},
            "parameters": [{"name": "pl", "value_mm": 32.4},
                           {"name": "pw", "value_mm": 24.4},
                           {"name": "pd", "value_mm": 2.5}],
            "steps": ["1. [extrude_rectangle] length 36.4, width 107.6, height 4.5"]
            + [f"{i}. [cut_pocket] Cut a pocket at center (0, {y}), length pl, "
               f"width pw, depth pd." for i, y in enumerate((-39.6, -13.2, 13.2, 39.6), 2)]
            + [f"{i}. [face_pocket] Cut a finger notch on the {face} face, centered "
               f"at {at}, Z=2.3, length 12, through" for i, (face, at)
               in enumerate(notches, 6)]}


_ends = _dcn._notch_reach_findings(_tray([("-Y", "X=0"), ("-Y", "X=0"),
                                          ("+Y", "X=0"), ("+Y", "X=0")]))
check("notches all cut through the end faces leave the inner pockets unreached",
      len(_ends) == 1 and _ends[0].blocking and "2 of the 4 pockets" in _ends[0].text
      and "(0, -13.2) borders -X and +X" in _ends[0].text, _ends)
check("  ...a notch through each pocket's own side wall is silent",
      _dcn._notch_reach_findings(_tray([("+X", f"Y={y}") for y in
                                        (-39.6, -13.2, 13.2, 39.6)])) == [])
check("  ...and so is a holder whose card stands proud enough to grip",
      _dcn._notch_reach_findings({**_tray([("-Y", "X=0")]), "design_intent": {
          "function": {"article_mm": [32, 24, 12]}}}) == [])
check("  ...and check_plan carries it",
      any("cannot be emptied" in f.text for f in check_plan(_tray(
          [("-Y", "X=0"), ("-Y", "X=0"), ("+Y", "X=0"), ("+Y", "X=0")]))))


# ═══════════════════════════════════════════════════════════════════════════
section("the method says to lay a flat article flat, and to notch each cavity")
# 20261012_035555 notched four card pockets through the row's END faces and
# two cards could not come out; 20261012_0xxx stood four cards on edge in one
# slot behind a 0.5 mm lip. The method said neither.
from agents.design_knowledge import MECHANISM_METHODS as _MM  # noqa: E402
check("a FLAT article lies flat, opening up, one pocket per article",
      "LIE IT FLAT" in _MM and "one pocket per article" in _MM)
check("  ...and with several, each cavity's notch goes through its own side wall",
      "EVERY cavity needs its OWN way out" in _MM and "not through the row's ends" in _MM)

# ═══════════════════════════════════════════════════════════════════════════
section("a carried article is not held by gravity, and a lip has to overhang")
# 20261013's iPhone case declared `down: -Z` (how it lies on a table) and a
# 0.5 mm lip as the retainer, and built the lip as a ring OUTSIDE a screen
# opening exactly as large as the cavity. The phone fell out of the front.
_PHONE_FN = {
    "job": "Protects a phone.", "holds": "phone 71.6 x 147.6 x 7.8",
    "mode": "encloses", "access": "+Z", "down": "-Z", "through": "none",
    "article_mm": [71.6, 147.6, 7.8], "cavity_mm": [72, 148, 8.4],
    "closed_by": {"-Z": "the back wall", "sides": "the walls"},
    "retainer": "a 0.5 mm lip round the opening",
}
_PH_INTENT = plan(_PHONE_FN)["design_intent"]


def _fn(function, carried=False, steps=None):
    return design_checks._function_findings(
        plan(function, steps=steps)["design_intent"],
        plan(function, steps=steps), None, carried)


check("a fixed article under an up-facing mouth needs no retainer (a pen cup)",
      not [f for f in _fn({**_PHONE_FN, "retainer": "none - gravity",
                           "article_mm": None, "cavity_mm": None})
           if "retainer" in f.text])
_carried_none = _fn({**_PHONE_FN, "retainer": "none - gravity holds it"},
                    carried=True)
check("the same part, carried, is told gravity keeps nothing in it",
      any("CARRIED" in f.text and f.blocking for f in _carried_none),
      [f.text for f in _carried_none])
check("  ...and that `down` is any, not the way it lies on a table",
      any('"any"' in f.text for f in _carried_none))
_no_mouth = _fn({**_PHONE_FN, "retainer": "a 0.5 mm lip round the opening"},
                carried=True)
check("a lip retainer with no `mouth_mm` is asked for the mouth",
      any("mouth_mm" in f.text and f.blocking for f in _no_mouth),
      [f.text for f in _no_mouth])
_flush = _fn({**_PHONE_FN, "mouth_mm": [72, 148]}, carried=True)
check("a mouth as large as the cavity overhangs nothing, and is refused",
      any("overhangs the article by 0 mm" in f.text for f in _flush),
      [f.text for f in _flush])
check("  ...saying how the article is to get past a real lip",
      any("flexible wall" in f.text for f in _flush))
check("a mouth narrower than the cavity by a real overhang is silent",
      not [f for f in _fn({**_PHONE_FN, "mouth_mm": [70, 146]}, carried=True)
           if "mouth_mm" in f.text or "overhangs the article" in f.text])
check("a lip claimed by a part that gravity holds is not examined (no churn)",
      not [f for f in _fn({**_PHONE_FN, "mouth_mm": [72, 148]}, carried=False)
           if "mouth_mm" in f.text or "overhangs the article" in f.text])
check("a retainer that is not a lip (a detent bump) never asks for a mouth",
      not [f for f in _fn({**_PHONE_FN, "down": "any",
                           "retainer": "a 0.4 mm detent bump on the slot walls"},
                          carried=True) if "mouth_mm" in f.text])
check("_spec_carried reads the spec's own declaration, never the part's name",
      design_checks._spec_carried({"article": {"carried": True}})
      and not design_checks._spec_carried({"article": {"carried": False}})
      and not design_checks._spec_carried({"part": "phone case"})
      and not design_checks._spec_carried(None))
check("the requirements prompt asks for `carried`, the planner for `mouth_mm`",
      '"carried"' in __import__("agents.requirementsAgent",
                                fromlist=["x"]).INSTRUCTIONS
      and "mouth_mm" in planner.INSTRUCTIONS)


# ═══════════════════════════════════════════════════════════════════════════
section("the spec's openings have to be ON the part they are cut in")
# The same run: openings measured from the phone's bottom edge (`z_mm` 74, 84,
# 64, 94, 138) on a case 12 mm thick, which the plan copied as origin offsets.
_PHONE_SPEC = {
    "dimensions_mm": {"length": 75.6, "width": 151.6, "thickness": 12.0},
    "features": [
        {"type": "opening", "for": "screen", "face": "+Z", "along_mm": 0,
         "z_mm": 74, "width_mm": 72, "height_mm": 148},
        {"type": "opening", "for": "USB-C", "face": "-Y", "along_mm": 0,
         "z_mm": 0, "width_mm": 12.5, "height_mm": 7},
        {"type": "opening", "for": "volume up", "face": "-X", "along_mm": 0,
         "z_mm": 84, "width_mm": 3, "height_mm": 6},
        {"type": "opening", "for": "camera", "face": "-Z", "along_mm": 0,
         "z_mm": 138, "width_mm": 12, "height_mm": 9},
    ],
}
_probs = design_checks.spec_opening_problems(_PHONE_SPEC)
# ALL FOUR. This said "3 of the 4" while positions were read through
# `_number`, which is for sizes and drops zero and negatives: the USB-C
# opening's `z_mm: 0` was never checked, and it hangs 3.5 mm below the case.
check("openings measured from the article's edge are caught: all 4",
      len(_probs) == 4, _probs)
check("  ...the USB-C at z_mm 0 among them — a zero is a position",
      any("USB-C" in p and "-3.5" in p for p in _probs), _probs)
check("  ...and a NEGATIVE place is checked too",
      len(design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 75.6, "width": 151.6, "thickness": 12.0},
          "features": [{"type": "opening", "for": "volume up", "face": "-X",
                        "along_mm": -80, "z_mm": 6, "width_mm": 8,
                        "height_mm": 3}]})) == 1)
check("  ...a side opening is told its height above the floor is 0 to 12",
      any("volume up" in p and "0 to 12" in p for p in _probs), _probs)
check("  ...a top opening is told the place is along_mm and across_mm",
      any("screen" in p and "across_mm" in p for p in _probs), _probs)
check("  ...and spec_findings carries them, blocking",
      sum(1 for f in design_checks.spec_findings(_PHONE_SPEC, "a phone case")
          if f.blocking and "above the floor" in f.text
          or "across the face" in f.text) == 4)
_FIXED = {
    "dimensions_mm": {"length": 75.6, "width": 151.6, "thickness": 12.0},
    "features": [
        {"type": "opening", "for": "screen", "face": "+Z", "along_mm": 0,
         "across_mm": 0, "width_mm": 72, "height_mm": 148},
        {"type": "opening", "for": "USB-C", "face": "-Y", "along_mm": 0,
         "z_mm": 6, "width_mm": 12.5, "height_mm": 7},
        {"type": "opening", "for": "volume up", "face": "-X",
         "along_mm": 45, "z_mm": 6, "width_mm": 8, "height_mm": 3},
        {"type": "opening", "for": "camera", "face": "-Z", "along_mm": -20,
         "across_mm": 60, "width_mm": 30, "height_mm": 30},
    ],
}
check("the same case with positions measured from its centre is silent",
      design_checks.spec_opening_problems(_FIXED) == [])
check("a board case's openings (z 3.6 above the floor, 6 mm of 20) are silent",
      design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 93, "width": 64, "height": 20},
          "features": [{"type": "opening", "for": "USB-C", "face": "-Y",
                        "along_mm": -20, "z_mm": 3.6, "width_mm": 12.5,
                        "height_mm": 7}]}) == [])
check("a spec that states no size, or no position, is left alone",
      design_checks.spec_opening_problems({"features": _PHONE_SPEC["features"]})
      == []
      and design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 40, "width": 20, "height": 10},
          "features": [{"type": "opening", "face": "-Y"}]}) == [])
check("a wall opening that runs to the very edge (a notch) is not a position fault",
      design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 40, "width": 20, "height": 10},
          "features": [{"type": "opening", "for": "notch", "face": "-Y",
                        "along_mm": 0, "z_mm": 5, "width_mm": 40,
                        "height_mm": 10}]}) == [])
_copying = {"parameters": [{"name": "volume_up_z", "value_mm": 84.0}],
            "steps": ["1. [face_pocket] Cut volume up opening on face -X at "
                      "Y=volume_up_z."]}
_plan_findings = design_checks._spec_position_findings(_copying, _PHONE_SPEC)
check("the plan gate tells the planner not to copy the spec's numbers",
      len(_plan_findings) == 1 and _plan_findings[0].blocking
      and "Do not copy" in _plan_findings[0].text and "states 84" in _plan_findings[0].text,
      _plan_findings)
# ...but blocks only a plan that DOES copy one: the planner cannot change the
# spec, and 20261013_200602's gate failed every plan for a number none used.
_clean_plan = design_checks._spec_position_findings(
    {"parameters": [], "steps": ["1. [extrude_rectangle] Block -> solid 'Case'."]},
    _PHONE_SPEC)
check("  ...and leaves a plan that copies none of them with a note, not a block",
      len(_clean_plan) == 1 and not _clean_plan[0].blocking, _clean_plan)
check("  ...and is silent for a correct spec",
      design_checks._spec_position_findings({}, _FIXED) == [])
check("the requirements prompt defines the frame for every face",
      "FROM ITS OWN CENTRE" in __import__(
          "agents.requirementsAgent", fromlist=["x"]).INSTRUCTIONS
      and "across_mm" in __import__(
          "agents.requirementsAgent", fromlist=["x"]).INSTRUCTIONS)



# ═══════════════════════════════════════════════════════════════════════════
section("a spec opening becomes a face_pocket call by arithmetic, not by model")
# 20261013_154755 converted each opening's place three times, by model, in
# three frames, and never got the volume buttons onto the part. The harness
# now does the sum once, against the body as built.
_box = {"min": [-37.8, -75.8, -6.0], "max": [37.8, 75.8, 6.5]}
_place = {f["for"]: design_checks.spec_opening_place(f) for f in _FIXED["features"]}
check("every opening of the centre-measured spec has a complete place",
      all(_place.values()), _place)
check("  ...and one with a position missing has none",
      design_checks.spec_opening_place({"type": "opening", "face": "-Y",
                                        "width_mm": 5, "height_mm": 3}) is None)
_vol, _why = design_checks.opening_pocket_args(_place["volume up"], _box)
check("a -X wall opening lands ON that wall, 45 along +Y, 6 above the bottom",
      _vol is not None and _vol["face"] == "left"
      and (_vol["center_x_mm"], _vol["center_y_mm"], _vol["center_z_mm"])
      == (-37.8, 45.0, 0.0), (_vol, _why))
check("  ...its size along the wall first (face_pocket's first axis is Y there)",
      _vol["length_mm"] == 8 and _vol["width_mm"] == 3 and _vol["shape"] == "rect")
_usb = design_checks.opening_pocket_args(_place["USB-C"], _box)[0]
check("a -Y wall opening is on the front face, centred on the line",
      _usb["face"] == "front" and _usb["center_y_mm"] == -75.8
      and _usb["center_x_mm"] == 0.0 and _usb["length_mm"] == 12.5, _usb)
_cam = design_checks.opening_pocket_args(_place["camera"], _box)[0]
check("a -Z opening takes along_mm in X and across_mm in Y from the centre",
      _cam["face"] == "bottom" and (_cam["center_x_mm"], _cam["center_y_mm"])
      == (-20.0, 60.0) and _cam["center_z_mm"] == -6.0, _cam)
_shifted = {"min": [10.0, 20.0, 5.0], "max": [85.6, 171.6, 17.0]}
_vol2 = design_checks.opening_pocket_args(_place["volume up"], _shifted)[0]
check("a part NOT centred on the origin is placed from its own centre and bottom",
      (_vol2["center_x_mm"], _vol2["center_y_mm"], _vol2["center_z_mm"])
      == (10.0, 140.8, 11.0), _vol2)
_off = dict(_place["volume up"], along=80.0)
check("an opening that does not fit on its wall is refused, not moved",
      design_checks.opening_pocket_args(_off, _box)[0] is None
      and "151.6" in design_checks.opening_pocket_args(_off, _box)[1])
_turned = {"min": [-75.8, -37.8, -6.0], "max": [75.8, 37.8, 6.5]}
check("  ...and so is the spec's camera on a part turned the other way round",
      design_checks.opening_pocket_args(_place["camera"], _turned)[0] is None)
check("a round opening (dia_mm only) is cut round",
      design_checks.opening_pocket_args(design_checks.spec_opening_place(
          {"type": "opening", "for": "lanyard", "face": "+Y", "along_mm": 30,
           "z_mm": 6, "dia_mm": 4}), _box)[0]["shape"] == "round")
check("no bounding box, no placement",
      design_checks.opening_pocket_args(_place["USB-C"], {})[0] is None)



# ═══════════════════════════════════════════════════════════════════════════
section("a case round a device holds it, and leaves a screen open")
# Both live iPhone 16 cases of 20261013 wrote `article: null` and listed no
# screen: each plan shut the phone in a box with a 5 mm hole over its display.
import research  # noqa: E402
_F = lambda f, v: research.Fact(field=f, value=f"{v} mm", value_mm=v,  # noqa: E731
                                source="https://example.com", quote=f"{v} mm",
                                status=research.VERIFIED)
_dims = [_F("height", 147.6), _F("width", 71.6), _F("depth", 7.8)]
_brief = "A protective case.\n\nThe user's own words:\nMake a phone case for an iPhone 16"
_live = {"dimensions_mm": {"length": 152.0, "width": 76.0, "thickness": 12.2},
         "article": None, "features": [
    {"type": "opening", "for": "rear camera", "face": "-Z", "along_mm": 45,
     "across_mm": -20, "width_mm": 26, "height_mm": 26},
    {"type": "opening", "for": "front speaker", "face": "+Z", "along_mm": 70,
     "across_mm": 0, "width_mm": 3, "height_mm": 3}]}
_art = design_checks.article_from_research(_live, _dims, "", _brief, device="iPhone 16")
check("a case round a named device records it as the article, carried",
      _art is not None and _art[0]["article"]["what"] == "iPhone 16"
      and _art[0]["article"]["size_mm"] == [147.6, 71.6, 7.8]
      and _art[0]["article"]["carried"] is True and "count" not in _art[0]["article"],
      _art and _art[0]["article"])
check("  ...never over an article the spec already has",
      design_checks.article_from_research(_art[0], _dims, "", _brief,
                                          device="iPhone 16") is None)
check("  ...and not from unverified sizes",
      design_checks.article_from_research(_live, [], "", _brief, device="iPhone 16") is None)
_scr = design_checks.screen_opening(_art[0], "iPhone 16", _brief)
_feats = {f["for"]: f for f in _scr[0]["features"]} if _scr else {}
check("the screen is left open: its footprint less the lip, on +Z, along the case's length",
      _scr is not None and _feats.get("screen", {}).get("face") == "+Z"
      and (_feats["screen"]["width_mm"], _feats["screen"]["height_mm"])
      == (round(147.6 - 2 * design_checks.SCREEN_LIP_MM, 2),
          round(71.6 - 2 * design_checks.SCREEN_LIP_MM, 2)), _scr)
check("  ...an earpiece hole inside it goes, the camera on the back stays",
      "front speaker" not in _feats and "rear camera" in _feats, list(_feats))
check("  ...and the screen opening is one the harness can place",
      design_checks.opening_pocket_args(
          design_checks.spec_opening_place(_feats["screen"]),
          {"min": [-76, -38, 0], "max": [76, 38, 12.2]})[0] is not None)
check("a spec that already opens the face is left alone",
      design_checks.screen_opening(_scr[0], "iPhone 16", _brief) is None)
check("a device used through no face, or a part that is not a case, is left alone",
      design_checks.screen_opening(_art[0], "Jetson Nano", _brief) is None
      and design_checks.screen_opening(
          _art[0], "iPhone 16", "Make a stand that holds an iPhone 16") is None)


section("the spec's frame is the part's frame — 20261013_185334")
# Its spec was 150.64 x 74.63 x 10.81 (X along the length) with the display
# 71.63 x 147.64 — the phone's own size, turned across — and the USB-C and
# microphones placed with across_mm on the -X wall. Its plan stood the part
# on end: envelope 74.63 x 10.81 x 150.64.
_turned_spec = {
    "dimensions_mm": {"length": 150.64, "width": 74.63, "thickness": 10.81},
    "article": {"what": "iPhone 16", "size_mm": [71.63, 147.64, 7.81], "carried": True},
    "features": [
        {"type": "opening", "for": "display", "face": "+Z", "along_mm": 0,
         "across_mm": 0, "width_mm": 71.63, "height_mm": 147.64},
        {"type": "opening", "for": "USB-C", "face": "-X", "along_mm": 0,
         "across_mm": 0, "width_mm": 6.6, "height_mm": 3.91},
        {"type": "opening", "for": "bottom mic", "face": "-X", "along_mm": 10,
         "z_mm": 5.4, "diameter_mm": 2.0}]}
_tp = design_checks.spec_opening_problems(_turned_spec)
check("a top opening is measured along X and across Y, each against its own side",
      any("display" in p and "74.63 mm across in Y" in p for p in _tp), _tp)
check("  ...a side-wall opening placed with across_mm is told to use z_mm",
      any("USB-C" in p and "gives across_mm" in p for p in _tp), _tp)
check("  ...and a ±X wall is as long as the part is wide, not as long as it is long",
      design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 150, "width": 75, "thickness": 11},
          "features": [{"type": "opening", "for": "button", "face": "-X",
                        "along_mm": 50, "z_mm": 5, "width_mm": 8,
                        "height_mm": 3}]}) != [])
check("diameter_mm is read as a round opening's size",
      design_checks.spec_opening_place(_turned_spec["features"][2])["w"] == 2.0)
_fixed_scr = design_checks.screen_opening(_turned_spec, "iPhone 16", _brief)
_disp = [f for f in (_fixed_scr[0]["features"] if _fixed_scr else [])
         if f.get("face") == "+Z"]
check("a display opening as big as the phone is given its lip, along the length",
      len(_disp) == 1 and (_disp[0]["width_mm"], _disp[0]["height_mm"])
      == (round(147.64 - 2 * design_checks.SCREEN_LIP_MM, 2),
          round(71.63 - 2 * design_checks.SCREEN_LIP_MM, 2))
      and "leaves no lip" in _fixed_scr[1], _fixed_scr)
_on_end = {"design_intent": {"envelope_mm": {"width": 74.63, "depth": 10.81,
                                             "height": 150.64}}, "steps": []}
_ff = design_checks._spec_frame_findings(_on_end, _turned_spec)
check("a plan that builds the spec's part on other axes is blocked",
      len(_ff) == 1 and _ff[0].blocking and "X 150.64" in _ff[0].text, _ff)
check("  ...and silent when it builds it in the spec's axes, or sized otherwise",
      design_checks._spec_frame_findings({"design_intent": {"envelope_mm": {
          "width": 150.64, "depth": 74.63, "height": 10.81}}}, _turned_spec) == []
      and design_checks._spec_frame_findings({"design_intent": {"envelope_mm": {
          "width": 80, "depth": 12, "height": 160}}}, _turned_spec) == [])
check("  ...or when the spec places no opening, where the frame decides nothing",
      design_checks._spec_frame_findings(_on_end, {
          "dimensions_mm": _turned_spec["dimensions_mm"], "features": []}) == [])

_stacked = {"dimensions_mm": {"length": 151.6, "width": 75.6, "thickness": 11.8},
            "features": [
    {"type": "opening", "for": f, "face": "+Y", "along_mm": 0, "z_mm": z,
     "width_mm": 4, "height_mm": 4} for f, z in (("volume up", 5.9),
                                                 ("volume down", 3.9))]}
check("two openings stacked into one place on a wall are one hole, and said so",
      any("volume up and volume down" in p and "overlap" in p
          for p in design_checks.spec_opening_problems(_stacked)),
      design_checks.spec_opening_problems(_stacked))
_spaced = json.loads(json.dumps(_stacked))
_spaced["features"][1].update(along_mm=-12, z_mm=5.9)
check("  ...while the same buttons in a row along the wall are not",
      design_checks.spec_opening_problems(_spaced) == [])

# 20261013_200602: the overlap check sent back a good spec for a front camera
# inside (and just clipping) the screen opening, and the re-ask was worse.
_win = {"dimensions_mm": {"length": 151.8, "width": 75.8, "thickness": 12},
        "features": [
    {"type": "opening", "description": "Screen opening (lip 1 mm)", "face": "+Z",
     "along_mm": 0, "across_mm": 0, "width_mm": 145.64, "height_mm": 69.63},
    {"type": "opening", "description": "Front camera opening", "face": "+Z",
     "along_mm": 71.82, "across_mm": 0, "width_mm": 3.83, "height_mm": 3.83},
    {"type": "opening", "description": "Earpiece", "face": "+Z",
     "along_mm": 60, "across_mm": 0, "width_mm": 10, "height_mm": 2}]}
check("a hole inside or clipping a window is not two openings in one place",
      design_checks.spec_opening_problems(_win) == [],
      design_checks.spec_opening_problems(_win))
check("an opening's name is read from its description when it has no `for`",
      [design_checks._opening_name(f) for f in _win["features"]]
      == ["Screen", "Front camera", "Earpiece"])

# 20261013_203643: buttons 0.45 mm across (the drawing's protrusion read as
# a size), and the rear camera, flash and rear mic placed on the screen side.
check("an opening under a millimetre is reported as not a size",
      any("0.45 mm across" in p for p in design_checks.spec_opening_problems({
          "dimensions_mm": {"length": 152, "width": 76, "thickness": 12.2},
          "features": [{"type": "opening", "for": "side button", "face": "-Y",
                        "along_mm": 20, "z_mm": 6, "width_mm": 0.45,
                        "height_mm": 0.45}]})))
_rearz = {"dimensions_mm": {"length": 152, "width": 76, "thickness": 12.2},
          "article": {"what": "iPhone 16", "size_mm": [147.64, 71.63, 7.81]},
          "features": [{"type": "opening", "for": n, "face": "+Z", "along_mm": 60,
                        "across_mm": a, "width_mm": 8, "height_mm": 8}
                       for n, a in (("rear camera module", 25), ("flash", 15),
                                    ("front camera", 0))]}
_rz = design_checks.screen_opening(_rearz, "iPhone 16", _brief)
_rzf = {f.get("for"): f.get("face") for f in _rz[0]["features"]} if _rz else {}
check("a rear camera and flash on the screen side go to the back, not into the window",
      _rzf.get("rear camera module") == "-Z" and _rzf.get("flash") == "-Z"
      and "front camera" not in _rzf and _rzf.get("screen") == "+Z", _rzf)

check("an opening the spec gives no name is reported",
      any("says nothing of what it is for" in p
          for p in design_checks.spec_opening_problems({
              "dimensions_mm": {"length": 152, "width": 76, "thickness": 12},
              "features": [{"type": "opening", "face": "-X", "along_mm": 0,
                            "z_mm": 6, "width_mm": 12, "height_mm": 6}]})))

# 20261013_212729: USB-C and speakers on the back, the rear camera on an end.
_wrongfaces = {"article": {"what": "iPhone 16", "size_mm": [147.6, 71.6, 7.8]},
               "dimensions_mm": {"length": 152, "width": 76, "thickness": 12},
               "features": [
    {"type": "opening", "for": f, "face": face, "along_mm": a, "z_mm": 6,
     "across_mm": 0, "width_mm": 6, "height_mm": 4} for f, face, a in (
        ("USB-C", "-Z", -38), ("rear camera", "-X", -20), ("volume up", "+Y", 30),
        ("front camera", "+Z", 60), ("bottom speaker", "-X", 15))]}
_wf = design_checks._device_face_findings(_wrongfaces, _brief)
check("a phone case's connector on the back and rear camera on an end are reported",
      len(_wf) == 1 and "USB-C on -Z" in _wf[0].text and "rear camera on -X" in _wf[0].text
      and "volume up" not in _wf[0].text and "front camera" not in _wf[0].text, _wf)
check("  ...and not for a part that is not a case round a screened device",
      design_checks._device_face_findings(_wrongfaces, "Make a stand for an iPhone 16") == []
      and design_checks._device_face_findings(
          dict(_wrongfaces, article={"what": "Jetson Nano", "size_mm": [100, 80, 29]}),
          _brief) == [])

# 20261013_223041: a plain "camera" on +Z, on a spec with no article yet.
_noart = {k: v for k, v in _wrongfaces.items() if k != "article"}
check("the device is named by the brief when the spec has no article yet",
      len(design_checks._device_face_findings(_noart, _brief)) == 1)
_plaincam = dict(_rearz, features=[dict(_rearz["features"][0], **{"for": "camera"})])
_pc = design_checks.screen_opening(_plaincam, "iPhone 16", _brief)
check("  ...and a plain 'camera' on the screen side goes to the back, not into the window",
      _pc is not None and {f.get("for"): f.get("face") for f in _pc[0]["features"]}.get("camera") == "-Z",
      _pc and _pc[0]["features"])


raise SystemExit(report(min_checks=158))
