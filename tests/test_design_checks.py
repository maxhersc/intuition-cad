"""Does the harness actually measure what the scorecard says it measures?

design_checks turns the prose in design_knowledge into arithmetic. Two things
have to hold, and the second matters more than the first:

  1. a real defect is caught — a solid mug, an unfinished plan, a part that
     cannot stand, a body count that says the handle never joined;
  2. a CORRECT part is never caught. A false positive here reports a fault in
     good geometry, and this project's record is that when a general rule
     disagreed with the measured family table, the rule was wrong five times
     out of five. So every blocking check is driven against the extremes of
     the family table itself and must stay silent on all of them.

Every check below was confirmed to fail when the thing it tests was broken on
purpose; a check that cannot fail on its own subject is worse than none.
"""

import copy
import json

from _harness import check, report, section

import agents.designPlannerAgent
import design_checks
from design_checks import (Finding, _joint_lid_first, _limit_side,
                           blocking_texts,
                           check_geometry, check_plan, render)
from agents.design_knowledge import FAMILIES


def plan(archetype="Coffee mug", envelope=(85, 85, 95), steps=None, params=(),
         **intent):
    width, depth, height = envelope
    # The default signature is one DEFAULT_STEPS actually builds — it names the
    # rim and the R2 that step 4 puts on it. That is the point of this helper:
    # everything it returns has to be a CORRECT plan, so a check firing on it is
    # the check being wrong. A default naming a feature no step makes would put
    # a spurious blocking D2 into every other case in this file.
    body = {"archetype": archetype, "stance": "stands upright on XY",
            "key_move": "one revolved taper", "finishing": "R2 rim",
            "signature": "The rim is rolled to R2 so the lip meets the mouth flat.",
            "function": {"mode": "none", "holds": "none"},
            "envelope_mm": {"width": width, "depth": depth, "height": height}}
    body.update(intent)
    return {"design_intent": body,
            "parameters": [{"name": n, "value_mm": v} for n, v in params],
            "steps": list(steps if steps is not None else DEFAULT_STEPS)}


# THE HANDLE STEP IS LOAD-BEARING, and it is here for the same reason the
# default signature above names a feature step 4 really makes. This helper's
# archetype is "Coffee mug", and `PROPORTION_LIBRARY` states outright that a mug
# without a handle is not a mug — so a fixture that omits one is not a correct
# plan being tested, it is an incorrect plan every other case in this file was
# silently resting on. `_family_feature_findings` fired on three of them the day
# it landed, all three asserting total silence on "a correct mug".
#
# Deliberately stated in PROSE and not in coordinates: `_handle_geometry` reads
# an arc only when the step gives it points, so this adds a handle without
# handing the attachment, opening and reach checks a path to judge — which is a
# different fixture's job and would put their findings into every case here.
DEFAULT_STEPS = ["1. parameters", "2. revolve the half-profile",
                 "3. shell it, top face removed",
                 "4. sweep the handle onto the side and join it",
                 "5. fillet the rim R2 and chamfer the base"]

#: The same plan with nothing a loop check could read. Every case below whose
#: subject is the ARCHETYPE — is a thumb recess a loop, is a grip hole one —
#: has to say so with steps that are silent on the question, or the assertion
#: is really about `DEFAULT_STEPS` and passes whatever the archetype says.
NO_HANDLE_STEPS = ["1. parameters", "2. revolve the half-profile",
                   "3. shell it, top face removed",
                   "4. fillet the rim R2 and chamfer the base"]


def blocking(findings):
    return [f.code for f in findings if f.blocking]


def advisory(findings):
    return [f.code for f in findings if not f.blocking]


# ═════════════════════════════════════════════════════════════════════════════
section("family resolution — the longest keyword wins")
# Getting this wrong is the worst failure mode in the module: a family that
# fails to resolve merely skips its checks, but one that resolves WRONGLY
# measures a part against another object's table.
for text, want in [
    ("Desk mug: a vessel with a rim, a foot and a graspable handle", "Coffee mug"),
    ("A pen cup for a desk", "Pen cup"),          # must not resolve to Tumbler
    ("Tall tumbler, straight sided", "Tumbler / cup"),
    ("Serving bowl", "Bowl"),
    ("Slim vase for single stems", "Vase"),
    ("Sealed enclosure for a PCB", "Enclosure / box"),
]:
    hit = design_checks.resolve_family(text)
    check(f"{want!r} from {text[:28]!r}...", hit is not None and hit[0] == want,
          hit[0] if hit else "no match")

# "An L-bracket with a gusset" and "A spur gear" used to be the examples here.
# Both now resolve to a FEATURE-ONLY entry — one that claims a defining feature
# and no dimension at all — so they no longer test what this section is about,
# which is that nothing is invented for an object the table does not carry.
for text in ("A ratchet strap tensioner", "A trombone mouthpiece", ""):
    check(f"no family invented for {text[:26]!r}",
          design_checks.resolve_family(text) is None)
# ...and the two that DO resolve now claim a feature and nothing else, which is
# the whole point of that tier: a bracket with no mounting holes is reportable,
# and how big the bracket should be is still not something this table says.
for text, want in (("An L-bracket with a gusset", "L-bracket"),
                   ("A spur gear, module 1.5", "Spur gear")):
    hit = design_checks.resolve_family(text)
    check(f"{text[:26]!r} resolves to a feature-only entry",
          hit is not None and hit[0] == want
          and hit[1].features and not (hit[1].dia or hit[1].height
                                       or hit[1].wall or hit[1].ratio),
          hit[0] if hit else "no match")
check("a spec's part name resolves it when the archetype does not",
      (design_checks.resolve_family("a nice thing", "mug") or ("",))[0] == "Coffee mug")


# ═════════════════════════════════════════════════════════════════════════════
section("no entry in the family table can be blocked by its own rules")
# This is the anti-false-positive test. It drives every corner of every family
# range through check_plan and demands silence. It is what would have caught
# the accidental-cube rule, which flags a mug at Ø95 x H90 — three dimensions
# within 10% AND a legal Coffee mug entry at the same time.
corners = 0
for name, fam in FAMILIES.items():
    if not (fam.dia and fam.height):
        continue                      # dimensions stated relationally, below
    steps = list(DEFAULT_STEPS) if fam.vessel else [
        "1. parameters", "2. extrude the body", "3. fillet the outside corners"]
    for dia in fam.dia:
        for height in fam.height:
            found = blocking(check_plan(plan(name, (dia, dia, height), steps)))
            corners += 1
            check(f"{name} at Ø{dia:g} x H{height:g} passes clean", not found,
                  ", ".join(found))
check("every dimensioned family was actually exercised", corners >= 20,
      f"{corners} corners")

# Vase states its diameter as a fraction of its height, so its corners are the
# ends of that fraction rather than a dia range.
for height in (150, 300):
    for fraction in (0.35, 0.5):
        dia = height * fraction
        found = blocking(check_plan(plan("Vase", (dia, dia, height))))
        check(f"Vase at H{height:g} x Ø{dia:g} passes clean", not found,
              ", ".join(found))


# ═════════════════════════════════════════════════════════════════════════════
section("D9 — proportion against the family the planner named")
check("a mug at H/Ø 2.4 is blocked",
      "D9" in blocking(check_plan(plan(envelope=(85, 85, 204)))))
check("  ...and says which range it missed",
      "Coffee mug entry allows" in check_plan(plan(envelope=(85, 85, 204)))[0].text)
check("a mug at H/Ø 1.4 is NOT blocked — the class range allows mug-likes there",
      not blocking(check_plan(plan(envelope=(85, 85, 119)))))
check("a bowl built as a tall cup is blocked",
      "D9" in blocking(check_plan(plan("Bowl", (160, 160, 300)))))
check("an unknown object is never blocked on proportion — there is no range "
      "to measure it against",
      "D9" not in blocking(check_plan(plan("A jig for holding tubing",
                                           (40, 40, 300),
                                           ["1. extrude", "2. fillet"]))))

# "a dimension the user gave always wins" — PROPORTION_LIBRARY says so, and
# without this the harness would refuse a 200 mm mug the user asked for.
pinned = {"part": "mug", "dimensions_mm": {"dia": 85, "height": 204}}
found = check_plan(plan(envelope=(85, 85, 204)), pinned)
check("the same mug is only a NOTE once the brief pins the size",
      "D9" in advisory(found) and "D9" not in blocking(found))
check("  ...and says whose call it is",
      any("user's call" in f.text for f in found))
check("an empty spec does not count as pinned",
      "D9" in blocking(check_plan(plan(envelope=(85, 85, 204)),
                                  {"part": "mug", "dimensions_mm": {}})))

# ...BUT THE SPEC IS NOT THE USER, and reading it as the user disarmed this on
# every run that has ever happened. `_dims_pinned` returned True on ANY number
# under any dimension key, `requirementsAgent`'s contract makes `dimensions_mm`
# mandatory and tells it to fill the numbers in from the same family table this
# check measures against — so the one blocking check on the part's overall
# proportion was a note, always, and the note said "the brief pins the size"
# about briefs that had said nothing about size at all.
WALL_ONLY = {"part": "mug", "dimensions_mm": {"wall_thickness": 3.5},
             "assumptions": ["wall assumed 3.5 mm (user did not specify)"]}
OVERSIZE = plan(envelope=(300, 300, 95))
check("a lone wall thickness pins no proportion",
      "D9" in blocking(check_plan(OVERSIZE, WALL_ONLY, "Design a coffee mug")),
      str([f.text[:70] for f in check_plan(OVERSIZE, WALL_ONLY, "Design a coffee mug")
           if f.code == "D9"]))
OVERALL = {"part": "mug", "dimensions_mm": {"body_dia": 300, "height": 95}}
check("nor do overall dimensions when the brief never mentioned size",
      "D9" in blocking(check_plan(OVERSIZE, OVERALL, "Design a standard coffee mug")))
# The soft direction is the safe one: a wrongly-softened finding costs a catch,
# a wrongly-blocking one refuses the part the user asked for by name.
for why, brief in (("a measurement in the brief", "A coffee mug 300 mm across"),
                   ("a plain size word", "A really big coffee mug"),
                   ("  ...in either direction", "A tiny espresso mug"),
                   ("an inch measurement", 'A mug 12" across')):
    soft = check_plan(OVERSIZE, OVERALL, brief)
    check(f"{why} makes it the user's call",
          "D9" in advisory(soft) and "D9" not in blocking(soft), brief)
check("  ...and the finding says WHICH of them it was",
      any("the brief gives the size" in f.text
          for f in check_plan(OVERSIZE, OVERALL, "A coffee mug 300 mm across")))
check("  ...never claiming the brief did it when only the spec did",
      any("the spec pins the size" in f.text
          for f in check_plan(OVERSIZE, OVERALL)))
# A caller that cannot supply a brief keeps the old reading exactly, so nothing
# starts blocking that did not block before.
check("no brief supplied means the old reading, unchanged",
      "D9" not in blocking(check_plan(OVERSIZE, OVERALL, None)))
# BOTH DIRECTIONS, ASSERTED ON THE FUNCTION ITSELF, because it is no longer in
# `vacuity_sweep.py --predicates`. That sweep selects private rules annotated
# `-> bool`, which is what makes a rule added later swept the day it lands —
# and also what makes one that CHANGES its signature leave without a word.
# `_dims_pinned` returns the REASON now, so it dropped out, and `_negated`
# arriving in the same change kept the printed count at five. Nothing noticed.
check("_dims_pinned answers yes and no, and neither answer is unreachable",
      bool(design_checks._dims_pinned(OVERALL, "a 300 mm mug"))
      and not design_checks._dims_pinned(OVERALL, "a mug")
      and not design_checks._dims_pinned(WALL_ONLY, "a mug")
      and not design_checks._dims_pinned(None, "a mug"))
check("  ...and a per-feature size still pins nothing even then",
      "D9" in blocking(check_plan(OVERSIZE, WALL_ONLY, None)))
# And the in-band mug is silent through every one of those paths, which is the
# half that matters: this narrowing can only make the check FIRE more.
for _brief in (None, "Design a standard coffee mug", "A really big coffee mug"):
    check(f"an in-band mug stays silent with brief={_brief!r}",
          "D9" not in {f.code for f in check_plan(plan(envelope=(85, 85, 95)),
                                                  OVERALL, _brief)},
          str([f.text[:60] for f in check_plan(plan(envelope=(85, 85, 95)),
                                               OVERALL, _brief) if f.code == "D9"]))

section("D9 — an envelope that cannot be measured at all")
for broken, why in [(None, "absent"), ({"width": 85}, "partial"),
                    ({"width": 85, "depth": 0, "height": 95}, "zero axis"),
                    ({"width": 85, "depth": True, "height": 95}, "a bool")]:
    p = plan()
    if broken is None:
        del p["design_intent"]["envelope_mm"]
    else:
        p["design_intent"]["envelope_mm"] = broken
    check(f"an envelope that is {why} is blocked", "D9" in blocking(check_plan(p)))


# ═════════════════════════════════════════════════════════════════════════════
section("D1 — the finishing pass the plan's own rules call mandatory")
no_finish = ["1. parameters", "2. revolve", "3. shell it"]
check("a plan that breaks no edge is blocked", "D1" in blocking(check_plan(
    plan(steps=no_finish))))
check("chamfer alone counts as finishing", not blocking(check_plan(
    plan(steps=no_finish + ["4. chamfer every outside edge 0.5x45"]))))
check("'break the edges' counts too", not blocking(check_plan(
    plan(steps=no_finish + ["4. break all edges at R0.5"]))))
mid = check_plan(plan(steps=["1. parameters", "2. revolve", "3. fillet the rim",
                             "4. shell it"]))
check("finishing that is not the LAST step is a note, not a block",
      "D1" in advisory(mid) and "D1" not in blocking(mid))

# FINISHING IS LAST ON THE GEOMETRY, NOT LAST IN THE PLAN. An assembly files
# its parts after breaking their edges, because make_component moves a body
# out of the root where every fillet looks. Reading the literal last line told
# a correct assembly plan to move its fillet after the filing — into a step
# that cannot run. 20260910_130331's first hinged-box plan was in that order.
_finish = no_finish + ["4. [fillet_edges] fillet the rim R1"]
_marked_asm = check_plan(plan(steps=_finish + [
    "5. [make_component] file 'Lid' as part 'LidPart'",
    "6. [joint] revolute joint between 'LidPart' and 'BoxPart' along X",
    "7. [joint_limit] bound 'LidHinge' to 0-110 deg"]))
check("filing, jointing and bounding AFTER the finishing pass is not a D1",
      "D1" not in advisory(_marked_asm) + blocking(_marked_asm),
      str([f.text[:80] for f in _marked_asm if f.code == "D1"]))
# The run's own prose, verbatim in shape — no markers at all.
_prose_asm = check_plan(plan(steps=_finish + [
    "5. Make component: convert 'LidBody' to component 'LidComp'.",
    "6. Create revolute joint: axis along X-axis through point (0, 0, 43) "
    "connecting BaseComp and LidComp, allowing rotation about hinge line.",
    "7. Apply joint limit: restrict revolute joint to 0 to 120 deg open."]))
check("  ...and the same steps written in prose are not one either",
      "D1" not in advisory(_prose_asm) + blocking(_prose_asm),
      str([f.text[:80] for f in _prose_asm if f.code == "D1"]))
_hole_after = check_plan(plan(steps=_finish + [
    "5. [make_component] file 'Lid' as part 'LidPart'",
    "6. [hole] drill a Ø4 hole through 'Lid'"]))
check("  ...but GEOMETRY after the finishing pass still is, filed or not",
      "D1" in advisory(_hole_after))
_prose_geom = check_plan(plan(steps=_finish + [
    "5. Cut a Ø4 hole through the lid component for the hinge pin."]))
check("  ...and a prose step that names a component but CUTS still is",
      "D1" in advisory(_prose_geom))
_pin_after = check_plan(plan(steps=_finish + [
    "5. [pin_socket] a Ø4 pin on 'Box' into a socket in 'Lid'"]))
check("  ...and pin_socket is geometry, though it is tagged assembly",
      "D1" in advisory(_pin_after))
check("the no-material set is DERIVED, and excludes the one that builds",
      design_checks._moves_no_material()
      == {"make_component", "unfile_component", "joint", "joint_limit",
          "motion_link"},
      str(sorted(design_checks._moves_no_material())))

section("D4 — a vessel that no step hollows")
check("a mug with no shell step is blocked", "D4" in blocking(check_plan(
    plan(steps=["1. parameters", "2. revolve", "3. fillet the rim"]))))
for word in ("shell the body", "hollow it out", "cut an inner pocket",
             "cut out the inside"):
    check(f"{word!r} satisfies it", not blocking(check_plan(
        plan(steps=["1. parameters", "2. revolve", f"3. {word}", "4. fillet"]))))
check("a non-vessel needs no hollowing step",
      not blocking(check_plan(plan("Coaster", (95, 95, 8),
                                   ["1. extrude", "2. fillet the edge"]))))

section("D3 — an opening nothing passes through")
check("a 20 mm opening is blocked", "D3" in blocking(check_plan(
    plan(params=[("handle_opening", 20)]))))
# The observed false alarm: 35 mm was reported as an unusable two-finger
# opening when 35 is a correct DEPTH. The floor is 25 because that is the
# minimum on BOTH readings, so this case has to stay silent.
check("a 35 mm opening is NOT blocked — it is a valid depth for two fingers",
      not blocking(check_plan(plan(params=[("handle_opening", 35)]))))
# A FINGER NOTCH IS NOT AN OPENING. 20260910_181603's first plan carried
# finger_notch_radius 2 and finger_notch_depth 5 — a thumb recess on the lid —
# and the bare word `finger` read both as openings fingers pass through: the
# only two BLOCKING firings of this check in the whole record, and the gate
# then told the planner to cut the notch 25 mm deep into a 2 mm lid.
for _name, _v in (("finger_notch_radius", 2), ("finger_notch_depth", 5),
                  ("thumb_notch_depth", 3)):
    check(f"a {_name} of {_v} mm is a recess, not an opening — no D3",
          "D3" not in blocking(check_plan(plan(params=[(_name, _v)]))))
for _name in ("finger_gap", "finger_loop_dia"):
    check(f"  ...while a {_name} of 18 mm still is an opening, and blocks",
          "D3" in blocking(check_plan(plan(params=[(_name, 18)]))))
check("a handle SECTION is not mistaken for an opening",
      not blocking(check_plan(plan(params=[("handle_section", 11)]))))

section("D8 — walls below what any process can make")
check("a 0.5 mm wall is blocked",
      "D8" in blocking(check_plan(plan(params=[("wall", 0.5)]))))
thick = check_plan(plan(params=[("wall", 9)]))
check("a wall outside the family band is a note, not a block",
      "D8" in advisory(thick) and "D8" not in blocking(thick))
check("a wall inside the family band is silent",
      not check_plan(plan(params=[("wall", 4)])))

section("D6 — a stance that falls over, and one that legitimately does not")
check("a standing part at base/height 0.1 is blocked",
      "D6" in blocking(check_plan(plan("Vase", (30, 30, 300)))))
check("a bottle at 0.24 is not — the table says that is a real bottle",
      "D6" not in blocking(check_plan(plan("Bottle", (60, 60, 250)))))
# Nothing balances a pen, so the floor must not apply to it.
pen = plan("A pen barrel", (8, 8, 140), ["1. revolve", "2. chamfer both ends"],
           stance="held in the hand, axis horizontal in use")
check("a part nothing says stands is exempt from the floor",
      "D6" not in blocking(check_plan(pen)))


# ═════════════════════════════════════════════════════════════════════════════
section("D2 — the accidental cube, and the table's right to override it")
cube = check_plan(plan("A sealed cable junction module", (60, 60, 62),
                       ["1. extrude", "2. shell", "3. fillet the corners"]))
check("a cube with no family behind it is noted", "D2" in advisory(cube))
check("  ...and never blocked — 'reads as unresolved' is a judgement",
      "D2" not in blocking(cube))
check("a mug at Ø95 x H90 is NOT called a cube: its own family allows it",
      not check_plan(plan(envelope=(95, 95, 90))),
      "three dimensions within 6%, and a legal Coffee mug entry")


# ═════════════════════════════════════════════════════════════════════════════
section("D2 — an intent that was filled in rather than written")
# Across the twelve logged runs that produced a design_intent, NINE contained
# no design: six returned the planner prompt's own worked example verbatim
# (every "Design a standard coffee mug" run since the example was written) and
# three answered "None" for the key move. The design gate approved all twelve.
# Only envelope_mm was ever measured, and a copied envelope is arithmetically
# fine, so the whole apparatus downstream built and reviewed a transcription.
EXAMPLE_INTENT = agents.designPlannerAgent.EXAMPLE_PLAN["design_intent"]

copied = check_plan({"design_intent": dict(EXAMPLE_INTENT), "steps": DEFAULT_STEPS})
check("the prompt's own example, returned verbatim, is blocked",
      "D2" in blocking(copied))
check("  ...naming which fields were copied",
      any("archetype" in f.text and "key_move" in f.text
          for f in copied if f.blocking))

# Every logged transcription changed the numbers — the spec forced that — and
# kept the sentences. Normalising digits away is what makes those match.
renumbered = dict(EXAMPLE_INTENT)
renumbered["stance"] = "Stands on XY, H97.5 x Ø87.5 (H/Ø = 1.11), 3 deg taper narrowing to a Ø73 foot."
renumbered["envelope_mm"] = {"width": 119, "depth": 87.5, "height": 97.5}
check("the same example with the numbers swapped is still the example",
      "D2" in blocking(check_plan({"design_intent": renumbered,
                                   "steps": DEFAULT_STEPS})),
      "the observed 20260728_213222 plan")

# The false-positive half. ONE short line landing on the example's wording is
# not proof of transcription, and rejecting a correct plan is the failure this
# module guards hardest against.
one_field = dict(EXAMPLE_INTENT)
one_field["archetype"] = "Travel mug: a tall vessel that fits a car cup holder."
one_field["stance"] = "Stands on XY, H150 x Ø70 (H/Ø = 2.14), straight sided."
one_field["key_move"] = "A stepped foot that drops into a Ø65 holder."
# Its own signature too, for the same reason as the three fields above it: with
# the example's still in place this fixture matches TWO of the example's fields
# and is a transcription by the check's own definition, which would make the
# case pass for the wrong reason. Written against DEFAULT_STEPS so the unbuilt
# half stays silent as well.
one_field["signature"] = "A rim rolled to R2 so it drinks cleanly through a lid."
check("one field matching the example is NOT called a transcription",
      "D2" not in blocking(check_plan({"design_intent": one_field,
                                       "steps": DEFAULT_STEPS})),
      "only `finishing` still matches")

# The three genuine water-bottle intents from the logs. They are the proof the
# check reads DESIGN rather than mug-shaped text: same object class, same
# vocabulary, written rather than copied.
#
# `signature` is added to each, and it is NOT in the logged original: the field
# postdates every run in the record. Without it these fixtures trip the
# missing-signature block and stop testing the transcription check they exist
# for. Each is written against DEFAULT_STEPS so only the field under test can
# speak.
for label, intent in [
    ("20260727_184927", {
        "archetype": "Water bottle: a vessel with a neck and an opening.",
        "stance": "Stands upright, H230 x Ø70 (H/Ø = 3.29), with a slightly tapered body.",
        "key_move": "A smooth, continuous curve from the neck to the body, with a subtle shoulder at the transition.",
        "finishing": "R1 on the neck and body, 0.5x45 chamfer on the base for printing.",
        "signature": "A 2 mm fillet all round the base edge so it never scuffs a table.",
        "function": {"mode": "none", "holds": "none"},
        "envelope_mm": {"width": 70, "depth": 70, "height": 230}}),
    ("20260727_191656", {
        "archetype": "Water bottle: a vessel with a neck, a body, and a flat base.",
        "stance": "Stands on XY, H230 x Ø75 (H/Ø = 3.07), with a neck of Ø30 and height of 20 mm.",
        "key_move": "One continuous curved profile — the body tapers slightly from the neck to the base.",
        "finishing": "R1 on the neck and body edges, 0.5x45 chamfer on the base for demolding.",
        "signature": "A 2 mm fillet all round the base edge so it never scuffs a table.",
        "function": {"mode": "none", "holds": "none"},
        "envelope_mm": {"width": 80, "depth": 75, "height": 230}}),
]:
    found = [f.code for f in check_plan({"design_intent": intent,
                                         "steps": DEFAULT_STEPS}) if f.blocking]
    check(f"the written {label} bottle intent passes clean", "D2" not in found,
          ", ".join(found))

# The other half of the observed record: the planner saying outright that it
# did not design anything, on all three cube runs.
for logged in ("None, as it's a simple cube", "None, as it is a basic cube shape",
               "None"):
    found = check_plan(plan("cube", (20, 20, 20),
                            ["1. extrude", "2. chamfer all edges 0.5x45"],
                            key_move=logged))
    check(f"key_move {logged!r} is blocked as a refusal, not accepted",
          "D2" in blocking(found))

check("  ...and the finding says what to write instead",
      any("crisp or softened" in f.text for f in check_plan(
          plan("cube", (20, 20, 20), ["1. extrude", "2. chamfer 0.5x45"],
               key_move="None")) if f.blocking))

# Anchored at the START and required to end there: the same words describing
# the form are ordinary prose. Both of these are real.
check("'no taper or sweep' inside a stance is description, not abdication",
      "D2" not in blocking(check_plan(plan(
          "cube", (20, 20, 20), ["1. extrude", "2. chamfer 0.5x45"],
          stance="Stands on XY, 20x20x20 mm (equal dimensions), no taper or sweep",
          key_move="Edges broken just enough to read as made, not cast"))),
      "the 20260728_140442 stance, with a real key move")
check("a key_move that merely STARTS with 'No' is not a refusal",
      "D2" not in blocking(check_plan(plan(
          key_move="No seam anywhere — one revolve from foot to rim"))))

empty = check_plan(plan(key_move=""))
check("an empty prose field is noted", "D2" in advisory(empty))
check("  ...but not blocked — absence is weaker evidence than a refusal",
      "D2" not in blocking(empty))


# ═════════════════════════════════════════════════════════════════════════════
section("D2 plan — the signature, the field that asks for a design")
# Every other prose field can be answered correctly by describing the GENERIC
# member of the family: a mug that tapers, that stands up, whose organising idea
# is one continuous revolve, whose edges are filleted. All of that is true of
# every mug ever made and none of it is a decision. 58 logged runs of exactly
# that is what this file was built on top of without ever asking for more.
SIG_STEPS = ["1. parameters; sketch the half-profile on XZ and revolve it",
             "2. shell it, top face removed, wall 3.5",
             "3. cut 8 flutes 1.5 into the side around the middle",
             "4. fillet the rim R2"]


def sig_plan(signature, steps=None, **kw):
    p = plan(steps=steps if steps is not None else SIG_STEPS, **kw)
    if signature is None:
        p["design_intent"].pop("signature", None)
    else:
        p["design_intent"]["signature"] = signature
    return p


check("a plan with no signature at all is blocked",
      "D2" in blocking(check_plan(sig_plan(None))))
check("  ...and the finding names what a signature IS, not just that it is absent",
      any("considered detail" in f.text
          for f in check_plan(sig_plan(None)) if f.blocking))

# A mood is the shape every one of these takes when a model is asked for one
# and has nothing: it reads as an answer and commits to nothing measurable.
for mood in ("A clean, ergonomic and refined form.",
             "Sleek and modern, with a premium feel.",
             "A minimalist aesthetic throughout."):
    check(f"a signature with no number is blocked: {mood[:28]!r}",
          "D2" in blocking(check_plan(sig_plan(mood))))
check("  ...and says the size is what proves it was decided for THIS part",
      any("decided for THIS part" in f.text
          for f in check_plan(sig_plan("A clean, ergonomic form.")) if f.blocking))

# Asserted on the finding's own words, and one case carries a NUMBER. Both are
# load-bearing: a bare "None" has no digit either, so a test that only asked for
# a blocking D2 passed with the abdication branch deleted outright — the number
# check below it caught every case and reported the wrong reason.
for refusal in ("None", "None, it is a simple mug.", "N/A",
                "None, as the 20 mm cube needs nothing."):
    check(f"a signature of {refusal!r} is a refusal, not a decision",
          any("a refusal rather than a decision" in f.text
              for f in check_plan(sig_plan(refusal)) if f.blocking))

# THE ONE WORTH HAVING. The sentence goes in the intent, the number goes in
# nobody's step, the builder builds the generic object — and every measured
# check downstream passes it, because they all measure whether the part is
# CORRECT and it is.
BARE_STEPS = ["1. parameters; sketch the half-profile on XZ and revolve it",
              "2. shell it, top face removed, wall 3.5",
              "3. fillet the rim R2"]
for promise in (
        "A knurled grip band of 8 flutes, each 1.5 into the side, at mid-height.",
        "A 20 flattened thumb rest moulded onto the top of the grip.",
        "A 12 wide finger notch cut in so it lifts off a wet table."):
    check(f"a signature nothing builds is blocked: {promise[:32]!r}",
          "D2" in blocking(check_plan(sig_plan(promise, steps=BARE_STEPS))))
check("  ...and says the part will pass every downstream check anyway",
      any("measure whether the part is CORRECT" in f.text for f in check_plan(
          sig_plan("A 20 flattened thumb rest on the top of the grip.",
                   steps=BARE_STEPS)) if f.blocking))

# The false-positive half, which is the larger one. Both halves of the match
# have to be able to keep quiet on a plan that really does build the thing.
check("the same signature is silent once a step builds it",
      "D2" not in blocking(check_plan(sig_plan(
          "A knurled grip band of 8 flutes, each 1.5 into the side, at mid-height."))),
      "step 3 of SIG_STEPS cuts exactly those flutes")
check("a signature carried by the WORDS alone is silent",
      "D2" not in blocking(check_plan(sig_plan(
          "Flutes around the middle, 9 of them.", steps=SIG_STEPS))),
      "'flutes' is in step 3; the count differs and that is not this check's business")
# The prefix rule, exercised by a pair that EXACT matching misses: `fluted`
# against step 3's `flutes`. Every other case here shares a word verbatim, so
# all of them passed with `_shares_a_word` reduced to equality — and
# under-merging is the direction that reports a plan building what it promised.
check("a word the steps state in another form still counts",
      "D2" not in blocking(check_plan(sig_plan(
          "A fluted zone worked round the middle, 9 of them.", steps=SIG_STEPS))),
      "'fluted' vs step 3's 'flutes' — one word, and exact matching misses it")
# And the stoplist, which only bites when the ONLY thing the two share is a
# measurement word. Without it "1.5 deep" matched the shell step's "deep" and
# the check went quiet on a plan that cuts no flutes at all.
# ...and the other end of the same constant. At a three-character prefix `cap`
# merges with `capacity`, which is in every vessel step ever written here, and
# `proud` with `profile`. Nothing else in this section distinguishes 3 from 4,
# so the constant passed every check when lowered.
check("a three-character opening is not a shared word",
      "D2" in blocking(check_plan(sig_plan(
          "A cap seating 6 proud of the mouth.",
          steps=["1. revolve the half-profile",
                 "2. shell it, top face removed, so the capacity is 350 ml",
                 "3. fillet R2"]))),
      "'cap' vs 'capacity' and 'proud' vs 'profile' are not features in common")

check("sharing only a measurement word is not sharing a feature",
      "D2" in blocking(check_plan(sig_plan(
          "A knurled zone of 8 ribs, each 1.5 deep.",
          steps=["1. revolve the half-profile",
                 "2. shell it 3.5, so the inside runs 91.5 deep",
                 "3. fillet the rim R2"]))),
      "'deep' is in both and names nothing; no other word or number is")
check("a signature carried by the NUMBER alone is silent",
      "D2" not in blocking(check_plan(sig_plan(
          "A knurled zone worked into the surface, 1.5 proud.", steps=SIG_STEPS))),
      "1.5 is step 3's own depth; no word survives the stoplist")
check("a signature whose dimension is a PARAMETER, not a step, is silent",
      "D2" not in blocking(check_plan(sig_plan(
          "A grip band recessed 2.5 at mid-height.", steps=BARE_STEPS,
          params=(("grip_recess", 2.5),)))),
      "a parameter is as legitimate a home for the number as the step is")

# The measurement that settled the blocking tier. No logged plan has a
# signature — the field is new — so the unbuilt condition was driven over the
# four prose fields that DO exist, each of them a planner's own description of
# the part its own steps build. 148 field/plan pairs, 0 fired. These two are
# the pairs from that sweep with the least vocabulary in common.
check("a real logged key_move against its own real steps stays silent",
      "D2" not in blocking(check_plan(sig_plan(
          "A smooth, continuous curve from the neck to the body, with a subtle "
          "R40 shoulder at the transition.",
          steps=["1. revolve the bottle profile with a shoulder at z=170",
                 "2. shell it, top face removed", "3. fillet R1, chamfer the base"],
          archetype="Water bottle"))),
      "20260727_184927's own prose, plus the number the field requires")
# ...and that added number is the point: the logged prose has NO digit in it,
# which is the difference between a key_move and a signature stated in one
# line. The sweep that measured this check over the record drove the unbuilt
# condition alone for exactly that reason.
check("  ...while the same prose WITHOUT a number is caught by the number check",
      any("carries no number" in f.text for f in check_plan(sig_plan(
          "A smooth, continuous curve from the neck to the body, with a subtle "
          "shoulder at the transition.")) if f.blocking))
check("a plan whose steps are one block of PROSE still gets a fair reading",
      "D2" not in blocking(check_plan(sig_plan(
          "A rim rolled to R2 so the lip meets the mouth flat.",
          steps="1. revolve it. 2. shell it. 3. fillet the rim R2."))),
      "_steps_text uses a bare string as-is; the signature must still match it")

# One finding, never a pile — a missing signature has no number and names
# nothing, and reporting all three would bury the fix under its own symptoms.
# Counted over EVERY finding, advisory included: `_intent_findings` notes an
# empty prose field too, so an absent signature drew a blocking D2 saying what
# to write and an advisory D2 beside it saying the same thing more weakly.
for degenerate in (None, "", "Sleek and modern.", "None"):
    sigs = [f for f in check_plan(sig_plan(degenerate)) if "signature" in f.text]
    check(f"exactly one signature finding for {str(degenerate)[:18]!r}",
          len(sigs) == 1, f"{len(sigs)}: {[f.text[:44] for f in sigs]}")

check("a signature is one of the fields the transcription check screens",
      "signature" in agents.designPlannerAgent.INTENT_PROSE_FIELDS)
check("  ...and the worked example carries one its own steps build",
      "D2" not in [f.code for f in design_checks._signature_findings(
          agents.designPlannerAgent.EXAMPLE_PLAN["design_intent"],
          agents.designPlannerAgent.EXAMPLE_PLAN)])


# ═════════════════════════════════════════════════════════════════════════════
section("D2 built — the signature promised, and the geometry that arrived")
# _signature_findings checks the STEPS claim to build it. This is the other end:
# the steps can say anything, and the record is full of builds where they said
# one thing and the geometry came out another — three vessel plans whose step 2
# read "Ø87.5 tapering to Ø73" while the builder sketched a straight rectangle,
# thirteen shell_body calls reporting success having removed the wrong face.
FOOT_RING = "A 1.5 recess inside a Ø56 foot ring so it stands on a rim."


def built(faces, finished=True, signature=FOOT_RING):
    state = {"bodies": [{"name": "MugBody", "volume_cm3": 120.0,
                         **({"face_count": faces} if faces is not None else {})}],
             "timeline": [{"entity_type": "RevolveFeature", "name": "Revolve1"}]}
    if finished:
        state["timeline"].append({"entity_type": "FilletFeature", "name": "Fillet1"})
    intent = dict(plan()["design_intent"])
    if signature is None:
        intent.pop("signature", None)
    else:
        intent["signature"] = signature
    return design_checks._articulation_findings(state["bodies"], intent, state)


check("a finished part still at a bare cylinder's 3 faces is reported",
      [f.code for f in built(3)] == ["D2"])
check("  ...and at a bare block's 6, the other primitive", bool(built(6)))
check("  ...advisory, never blocking — no logged run has this defect yet",
      not any(f.blocking for f in built(3)),
      "the blocking tier is for defects with a run behind them")
check("  ...and it names the two likely readings, so it is actionable",
      any("cut nothing" in f.text and "skipped after failing" in f.text
          for f in built(3)))
check("  ...and admits the one shape it cannot see",
      any("silhouette move" in f.text for f in built(3)),
      "a waist adds no face; _form_findings is what measures that")

check("an articulated part is silent", built(11) == [])
check("a MID-BUILD part is silent however few faces it has", built(3, finished=False) == [],
      "a base solid is supposed to be three faces at step 2")
check("an add-in that exports no face_count is silent", built(None) == [],
      "absent is an old bridge, not a defect")
check("a plan with no signature is not judged here", built(3, signature=None) == [])
check("  ...nor one that refused to state a signature", built(3, signature="None") == [],
      "_signature_findings owns that one; two findings for one cause buries it")

# The gate is the finishing pass, and it has to tell 'no fillet' from 'cannot
# say'. An add-in too old to export a timeline reports neither.
# THE CALL SITE, not the function. Every check above drives
# `_articulation_findings` directly and every one of them passes with the call
# deleted from `check_geometry` — the miss CLAUDE.md records for the settled-row
# chip at `_settle` and `format_history` at `run_builder`.
wired = check_geometry(
    plan(signature=FOOT_RING),
    {"bodies": [{"name": "MugBody", "volume_cm3": 120.0, "face_count": 3}],
     "timeline": [{"entity_type": "RevolveFeature", "name": "Revolve1"},
                  {"entity_type": "FilletFeature", "name": "Fillet1"}]})
check("check_geometry itself reports it, not just the function under test",
      any("no feature on it beyond the primitive" in f.text for f in wired))

check("_finishing_ran distinguishes ran / did not / cannot say",
      (design_checks._finishing_ran({"timeline": [{"entity_type": "FilletFeature"}]}),
       design_checks._finishing_ran({"timeline": [{"entity_type": "ExtrudeFeature"}]}),
       design_checks._finishing_ran({})) == (True, False, None))
check("  ...and check_geometry still reports the missing finishing pass itself",
      "D1" in blocking(check_geometry(plan(), {
          "bodies": [{"name": "B", "volume_cm3": 1.0}],
          "timeline": [{"entity_type": "ExtrudeFeature", "name": "E"}]})),
      "the refactor onto _finishing_ran must not have dropped D1")
check("  ...and stays silent when the bridge reports no timeline at all",
      "D1" not in blocking(check_geometry(plan(), {
          "bodies": [{"name": "B", "volume_cm3": 1.0}]})))

# ROLLED BACK IS NOT BUILT. Fusion applies a feature only while the timeline
# marker sits past it, so an entry behind the marker is listed and touches no
# body — and every timeline reader here asked only "is there a fillet
# anywhere in this timeline". A rolled-back fillet therefore made the
# BLOCKING D1 go quiet on a part that is genuinely sharp on every edge: a
# false negative, which is the quiet direction and still a check reading its
# evidence wrongly. Nothing in this system moves the marker, so this speaks
# only for a document the user had rolled back — which
# AI_CAD_FRESH_DOCUMENT=0 allows a run to build into.
check("a rolled-back fillet is not a finishing pass",
      design_checks._finishing_ran({"timeline": [
          {"entity_type": "FilletFeature", "is_rolled_back": True}]}) is False)
check("  ...and check_geometry blocks D1 on that part, as it should",
      "D1" in blocking(check_geometry(plan(), {
          "bodies": [{"name": "B", "volume_cm3": 1.0}],
          "timeline": [{"entity_type": "ExtrudeFeature", "name": "E"},
                       {"entity_type": "FilletFeature", "name": "F",
                        "is_rolled_back": True}]})))
check("  ...while a fillet that IS applied still clears it",
      "D1" not in blocking(check_geometry(plan(), {
          "bodies": [{"name": "B", "volume_cm3": 1.0}],
          "timeline": [{"entity_type": "ExtrudeFeature", "name": "E"},
                       {"entity_type": "FilletFeature", "name": "F",
                        "is_rolled_back": False}]})))
# ONLY AN EXPLICIT True COUNTS. An add-in too old to export the flag sends it
# absent, and reading absent as rolled back reports every part built through
# an older bridge as unfinished — the direction that actually costs a correct
# build, and the one this file guards hardest against.
for _missing in ({}, {"is_rolled_back": None}):
    check("a feature that cannot say is treated as applied",
          design_checks._finishing_ran({"timeline": [
              {"entity_type": "FilletFeature", **_missing}]}) is True,
          str(_missing))
# A NON-BOOL TRUTHY IS TREATED AS APPLIED, which is the safe direction and
# the one that distinguishes `is not True` from a plain `not`. The add-in
# wraps this in bool() now — as `_joint_info` already did and this did not —
# so Fusion cannot produce the case; what the check pins is which way an
# unrecognised value falls, since reporting a fault on one is how a correct
# build gets blocked. Without this the two spellings are equivalent mutants.
check("an unrecognised flag value does not make a part unfinished",
      design_checks._finishing_ran({"timeline": [
          {"entity_type": "FilletFeature", "is_rolled_back": "yes"}]}) is True)
# The hollow test reads the timeline the same way and had the same hole: a
# rolled-back shell is not a cavity, and `_hollowed` gates the cavity checks.
check("a rolled-back shell does not count as hollowed",
      design_checks._hollowed({}, {"timeline": [
          {"entity_type": "ShellFeature", "is_rolled_back": True}]}) is False)
check("  ...while an applied one does",
      design_checks._hollowed({}, {"timeline": [
          {"entity_type": "ShellFeature"}]}) is True)


# ═════════════════════════════════════════════════════════════════════════════
section("D9 — a plan that contradicts the SPEC it was given")
# Nothing in check_plan had ever compared a plan against the spec — every other
# check measures it against the knowledge — so a pinned dimension could be
# replaced with no stage noticing. This is the one check here with NO logged
# instance behind it: sweeping all 19 (spec, plan) pairs in
# self_correction_logs/ finds zero. That is exactly why it is advisory. It is
# also why the false-positive block below is the larger half of this section.
BRACKET_SPEC = {"part": "L-bracket",
                "dimensions_mm": {"thickness": 4, "leg_length": 60}}
BRACKET = plan("L-bracket: two legs at 90 deg", (40, 40, 40),
               ["1. extrude the L profile", "2. two Ø4 holes",
                "3. fillet R1 and chamfer the edges"],
               params=(("leg_length", 40), ("thickness", 4)))
found = check_plan(BRACKET, BRACKET_SPEC)
check("the replaced dimension is reported", "D9" in advisory(found))
check("  ...but does NOT block — no run has ever shown this defect",
      not any("pins the same dimension" in f.text
              for f in found if f.blocking))
check("  ...naming both numbers, so the fix is unambiguous",
      any("'leg_length' is 40 mm" in f.text and "60 mm" in f.text
          for f in found))
check("the dimension the plan kept is silent",
      not any("thickness" in f.text for f in found))

check("a name that differs only in case and separators still matches",
      any("pins the same dimension" in f.text for f in check_plan(
          plan("L-bracket", (40, 40, 40), params=(("Leg Length", 40),)),
          BRACKET_SPEC)))
check("agreement inside the rounding slack is not a contradiction",
      not any("pins the same dimension" in f.text for f in check_plan(
          plan("L-bracket", (40, 40, 40), params=(("leg_length", 60.4),)),
          BRACKET_SPEC)))

# The false-positive half, which is the half that matters. Loose matching was
# the natural repair for spec/plan naming drift and would have reported faults
# in these correct plans.
VASE_SPEC = {"part": "Vase",
             "dimensions_mm": {"diameter": 67.5, "height": 225,
                               "neck_diameter": 27.5}}
check("a plan's hole_diameter is NOT read as the spec's diameter",
      not any("pins the same dimension" in f.text for f in check_plan(
          plan("Vase", (67.5, 67.5, 225), params=(("hole_diameter", 4),)),
          VASE_SPEC)))
MUG_SPEC = {"part": "mug",
            "dimensions_mm": {"body_diameter": 85, "height": 100,
                              "wall_thickness": 4}}
check("differently-named plan parameters are simply not compared",
      not any("pins the same dimension" in f.text for f in check_plan(
          plan(envelope=(85, 85, 100),
               params=(("body_dia", 85), ("wall", 4), ("body_height", 100))),
          MUG_SPEC)))
check("a plan agreeing with the spec is silent",
      not any("pins the same dimension" in f.text for f in check_plan(
          plan("L-bracket", (40, 40, 40),
               params=(("leg_length", 60), ("thickness", 4))), BRACKET_SPEC)))
for junk, why in [(None, "no spec"), ({}, "an empty spec"),
                  ({"dimensions_mm": None}, "a null dimensions block"),
                  ({"dimensions_mm": [60, 40]}, "a list of dimensions"),
                  ({"dimensions_mm": {"leg_length": "sixty"}}, "a non-numeric")]:
    check(f"{why} degrades to silence",
          not any("pins the same dimension" in f.text
                  for f in check_plan(BRACKET, junk)))


# ═════════════════════════════════════════════════════════════════════════════
section("the plan must agree with ITSELF, not just with the knowledge")
# Every check above measures the plan against design_knowledge. None noticed a
# plan contradicting its own steps — and all three cases below were sitting in
# EXAMPLE_PLAN, the artifact six logged plans copied verbatim.
HANDLE_STEP = ("4. Sketch the handle path as an arc from (42,0,20) to "
               "(42,0,70) bulging to x=72; sweep a Ø11 circle along it, "
               "joined to 'MugBody' -> one body.")
TAPER_STEP = ("2. Sketch the half-profile on XZ: Ø85 at the rim tapering to "
              "Ø72 at the base; revolve 360 deg -> body 'MugBody'.")
SELF_STEPS = ["1. parameters", TAPER_STEP, "3. shell it, top face removed",
              HANDLE_STEP, "5. fillet the rim R2 and chamfer the base"]


def self_plan(stance=None, envelope=(115, 85, 95), steps=None, params=()):
    kw = {"stance": stance} if stance else {}
    return plan(envelope=envelope, steps=steps or SELF_STEPS, params=params, **kw)


# The arc's ends are 50 apart and the section is Ø11, so it builds 39 — not the
# 45 the parameter claims. That mug's handle is a whole finger-width smaller
# than the design was judged on.
mismatch = check_plan(self_plan(params=(("handle_opening", 45),)))
check("an opening parameter the steps do not build is reported",
      "D3" in advisory(mismatch))
check("  ...quoting both numbers and the arithmetic between them",
      any("45" in f.text and "39" in f.text and "Ø11" in f.text
          for f in mismatch if f.code == "D3"))
check("  ...but not blocking — the part is buildable, just not as described",
      "D3" not in blocking(mismatch))
check("the same steps with an honest parameter are silent",
      "D3" not in {f.code for f in check_plan(
          self_plan(params=(("handle_opening", 39),)))})

# The one that DOES block: below the floor nothing passes through, which
# HUMAN_FACTORS calls a broken part rather than a stylistic choice.
tiny = check_plan(self_plan(steps=[
    "1. parameters", TAPER_STEP, "3. shell it",
    "4. arc from (42,0,20) to (42,0,50) bulging to x=72; sweep a Ø11 circle",
    "5. fillet the rim R2"]))
check("a handle whose own geometry builds under 25 mm is blocked",
      "D3" in blocking(tiny))
check("  ...and says what to change", any("thin the section" in f.text
                                          for f in tiny if f.code == "D3"))

# 3° for a taper the same sentence says is Ø85 → Ø72 over 95, which is 3.9°.
# The slack is exactly whole-degree rounding, so 4° must be silent and 3° not.
skew = check_plan(self_plan(
    stance="Stands on XY, H95 x Ø85, 3 deg taper narrowing to a Ø72 foot."))
check("a taper angle that contradicts the diameters beside it is reported",
      "D9" in advisory(skew))
check("  ...naming the angle those diameters actually make",
      any("3.9" in f.text for f in skew if f.code == "D9"))
check("rounding the same taper to 4 deg is silent — the slack IS the rounding",
      not any("taper and, in the same breath" in f.text for f in check_plan(
          self_plan(stance="Stands on XY, H95 x Ø85, 4 deg taper narrowing "
                           "to a Ø72 foot."))))

# A too-small envelope is worse than untidy: _envelope_check measures the BUILT
# part against it, so a correct build then reports as the wrong size.
short = check_plan(self_plan(envelope=(115, 85, 95)))
check("an envelope smaller than the plan's own handle reach is reported",
      "D9" in advisory(short))
check("  ...naming what the steps actually need",
      any("needs 120" in f.text for f in short if f.code == "D9"))
check("an envelope that does fit is silent",
      not any("outer face at" in f.text
              for f in check_plan(self_plan(envelope=(120, 85, 95)))))

# ── the same handle, measured UPWARD ─────────────────────────────────────────
# The reported defect: three logged mugs built a handle standing proud of the
# rim, and nothing anywhere said so. This is the sibling of the width check
# above and it BLOCKS, because the width case still gets caught downstream (a
# correct part reports as oversized) and this one does not — _envelope_check's
# ±10% swallowed the observed +7.4% and printed "Within tolerance on every
# axis ... Do not raise size as an issue".
def reach_plan(top, section, height, bottom=20, envelope_wh=(128, 85)):
    step = (f"4. Sketch the handle path as an arc from (42,0,{bottom}) to "
            f"(42,0,{top}) bulging to x=72; sweep a Ø{section} circle along "
            f"it, joined to 'MugBody' -> one body.")
    return self_plan(envelope=(*envelope_wh, height),
                     steps=SELF_STEPS[:3] + [step, "5. fillet the rim R2"])


# 20260803_001125, verbatim: an arc ending at 93 swept with Ø13.5 tops out at
# 99.75 inside a declared 97.5. The one plan of the six on record that
# overshoots its own envelope.
proud = check_plan(reach_plan(top=93, section=13.5, height=97.5))
check("a handle reaching above the envelope it is declared inside is blocked",
      "D9" in blocking(proud))
check("  ...naming the centreline, the half-section and the total",
      any("CENTRELINE" in f.text and "6.75" in f.text and "99.75" in f.text
          for f in proud if f.code == "D9"))
check("  ...and the upper end that would finish flush",
      any("down to 90.75" in f.text for f in proud if f.code == "D9"))

# The false-positive half, which matters more. A handle that fits must be
# silent, and "fits" includes landing exactly flush: 91 + 6 = 97 is the plan
# 20260803_225901 actually wrote, and it is self-consistent. Its built part was
# 104.2 tall — but that came from the BUILDER halving nothing, not from this
# plan, and reporting the plan for it would be a fault raised in correct work.
for why, kwargs in [
    ("a handle with room to spare", dict(top=70, section=11, height=95)),
    ("a handle landing exactly flush", dict(top=91, section=12, height=97)),
    ("an overshoot inside the rounding slack",
     dict(top=91.5, section=12, height=97)),
]:
    check(f"{why} is silent", not any(
        "above the top of the part" in f.text
        for f in check_plan(reach_plan(**kwargs))), why)

# A bucket bail, a basket handle and a kettle all rise above the body BY
# DESIGN. design_knowledge has no rule against that and this check must not
# invent one — it reports a plan contradicting ITSELF, so declaring the reach
# makes it silent.
check("a handle above the body, declared in the envelope, is silent",
      not any("above the top of the part" in f.text
              for f in check_plan(reach_plan(top=120, section=12, height=130))))

# Degradation. Each of these is a parse that is not describing this part's
# vertical extent, and a guess would block a plan with nothing wrong with it.
for why, kwargs in [
    ("no envelope to measure against", dict(top=93, section=13.5, height=0)),
    ("coordinates far outside the declared box",
     dict(top=400, section=12, height=95)),
    # No guard makes this one silent — the arithmetic does: a negative reach
    # cannot exceed a positive height. Kept as coverage of the case, not as a
    # test of a branch, since the `0 <= span_top` floor that used to sit here
    # was unreachable by any plan that was not already nonsense.
    ("a path stated in negative sketch coordinates",
     dict(top=-20, bottom=-91, section=12, height=97)),
]:
    check(f"{why} → no reach finding invented", not any(
        "above the top of the part" in f.text
        for f in check_plan(reach_plan(**kwargs))), why)

# The span axis identifies the direction without being told, so a handle whose
# ends differ on X is spanning HORIZONTALLY — a tray or drawer pull lying flat.
# Its top is not derivable from the path at all, and the coordinate that looks
# like one is an x. Deliberately kept INSIDE the parse limit (75 against a
# declared 60, limit 90): with a top past that, the absurd-coordinate bound
# would make this silent for the wrong reason and the axis guard could be
# deleted with nothing failing. It was, and it could be.
side = check_plan(self_plan(envelope=(200, 120, 60), steps=SELF_STEPS[:3] + [
    "4. arc from (10,0,8) to (75,0,8) bulging to y=40; sweep a Ø11 circle",
    "5. fillet R2"]))
check("a handle spanning horizontally is not judged on a vertical reach",
      not any("above the top of the part" in f.text for f in side))

# EXAMPLE_PLAN is the most-copied artifact here; an error in it is an error in
# every plan that copies it. Its own handle must clear this.
check("EXAMPLE_PLAN's handle fits inside EXAMPLE_PLAN's envelope",
      not any("above the top of the part" in f.text
              for f in check_plan(agents.designPlannerAgent.EXAMPLE_PLAN)))


# ── a path stated in full, so the arc can be measured rather than believed ───
# "from (40,0,20) to (40,0,81) bulging to x=80" is seven of the eight numbers a
# three-point arc needs. The builder invents the eighth, and invented it LOW in
# all three logged builds — which sags the handle and swings the curve out past
# the bulge the envelope was derived from.
TWO_POINT = ("4. Sketch the handle path as an arc from (42,0,20) to (42,0,81) "
             "bulging to x=72; sweep a Ø11 circle along it, joined.")
THREE_POINT = ("4. Sketch the handle path as an arc from (42,0,20) through "
               "(72,0,50.5) to (42,0,81); sweep a Ø11 circle along it, joined.")


# Width 120 is what the planner's own sum gives for this handle: 42.5 for the
# far side of the Ø85 body, 72 out to the middle point, 5.5 for half the
# section. That is the number a plan derives from the bulge it declared, so it
# is the honest envelope to hold both arcs to below.
def arc_plan(step, envelope=(120, 85, 95)):
    return self_plan(envelope=envelope,
                     steps=SELF_STEPS[:3] + [step, "5. fillet the rim R2"])


# THE LOAD-BEARING ONE. Reading points[0] and points[1] positionally made a
# fully-stated arc parse as NOTHING — its first two points are the start and
# the MIDDLE, which differ on two axes — so every handle check went silent on
# exactly the plans that described their handle best. The instruction to state
# it in full would have switched off the checks that instruction exists for.
full = design_checks._handle_geometry(THREE_POINT)
check("a three-point arc is parsed at all", full is not None)
check("  ...with the ENDS identified, not the first two points listed",
      full is not None and full.span_top == 81 and full.clear_span == 50,
      str(full))
check("  ...and the middle point read as the standoff",
      full is not None and full.standoff == 72, str(full))
check("the two-point form still parses exactly as before",
      (lambda h: h is not None and h.standoff == 72 and h.clear_span == 50
       and h.reach is None)(design_checks._handle_geometry(TWO_POINT)))

# The arithmetic that makes the fuller form worth asking for. A symmetric arc's
# furthest point IS its middle point; a sagging one's is further out, and only
# the curve knows by how much.
check("a symmetric arc reaches exactly its middle point",
      abs(design_checks._handle_geometry(THREE_POINT).reach - 72) < 0.05)
# 20260803_225901's arc as the BUILDER drew it: ends 20..91, middle dropped to
# 35.5 where the mid-height is 55.5. Fusion measured that part at 141.4 wide;
# 43.5 (body) + 85.93 (this reach) + 12 (the section the builder also doubled)
# is 141.4, which is where this number is checked against reality.
sag = design_checks._handle_geometry(
    "4. arc from (40,0,20) through (80,0,35.5) to (40,0,91); sweep a Ø12 circle")
check("a sagging arc reaches PAST the middle point it states",
      abs(sag.reach - 85.93) < 0.01, f"reach {sag.reach}")
check("  ...which is the width Fusion actually measured on that build",
      abs((43.5 + sag.reach + 12) - 141.4) < 0.05,
      f"{43.5 + sag.reach + 12}")

# A handle on the far side bulges into NEGATIVE x, so its extreme is the other
# end of the same circle. Taking the +side unconditionally reads a mirrored
# handle as reaching back through the body.
mirror = design_checks._handle_geometry(
    "4. arc from (-40,0,20) through (-80,0,35.5) to (-40,0,91); sweep a Ø12 "
    "circle")
check("a handle bulging the other way reaches the other way too",
      mirror is not None and abs(mirror.reach + 85.93) < 0.01,
      f"reach {mirror.reach if mirror else None}")

# A middle point off the sketch plane entirely leaves no single standoff axis,
# so there is no plane to fit a circle in and the reach is not claimed.
skew_mid = design_checks._handle_geometry(
    "4. arc from (42,0,20) through (72,15,50.5) to (42,0,81); sweep a Ø11 "
    "circle")
check("a middle point off the ends' plane yields no reach",
      skew_mid is None or skew_mid.reach is None,
      str(skew_mid))

# So the width check gets sharper when the arc is stated, and unchanged when it
# is not. Same envelope, same ends, same section — only the sag differs.
check("an arc that reaches what it says is silent on width",
      not any("outer face at" in f.text for f in check_plan(arc_plan(
          "4. arc from (42,0,20) through (72,0,50.5) to (42,0,81); sweep a "
          "Ø11 circle"))))
lopsided = check_plan(arc_plan(
    "4. arc from (42,0,20) through (72,0,30) to (42,0,81); sweep a Ø11 circle"))
check("the SAME envelope with the middle point dropped is reported",
      any("outer face at" in f.text for f in lopsided))
check("  ...saying the middle point is not the furthest point",
      any("not the furthest point" in f.text for f in lopsided))

# The incomplete form is reported as D0 — could-not-check, which is what is
# true — and never as a defect. Advisory, because every plan on record states
# it this way and blocking the whole history is what _action_findings refuses.
undet = check_plan(arc_plan(TWO_POINT))
check("a bulge with no height to place it at is reported as unmeasurable",
      "D0" in advisory(undet))
check("  ...showing the form that would fix it",
      any("through (72,0,z_mid)" in f.text for f in undet if f.code == "D0"))
check("  ...but never blocking — the plan is buildable, just uncheckable",
      "D0" not in blocking(undet))
check("stating the arc in full clears it",
      "D0" not in {f.code for f in check_plan(arc_plan(THREE_POINT))})
check("a plan with no handle at all raises no D0 about one",
      not any("bulge" in f.text for f in check_plan(self_plan(
          steps=["1. parameters", TAPER_STEP, "3. shell it", "4. fillet R2"]))))

# Reading three points instead of two widens what can be MISREAD as a handle,
# and the guard against it is that exactly one pair may look like the ends.
# Three collinear positions are every pair looking like the ends, so nothing
# says which point is the middle — and a plan drilling a row of holes beside
# the word "circle" is otherwise read as a swept handle and judged as one.
for why, steps in [
    ("a row of hole positions", SELF_STEPS[:3] + [
        "4. drill at (20,20,0), (40,20,0) and (60,20,0); sketch a Ø5 circle "
        "and cut through", "5. fillet R2"]),
    ("three points spread along the arc's own axis", SELF_STEPS[:3] + [
        "4. arc from (42,0,20) through (42,0,50) to (42,0,81); sweep a Ø11 "
        "circle", "5. fillet R2"]),
]:
    found = [f.code for f in check_plan(self_plan(envelope=(128, 85, 95),
                                                  steps=steps))]
    check(f"{why} is not read as a handle", "D3" not in found and
          "D0" not in found, str(found))

# ── the false-positive half ──────────────────────────────────────────────────
# Every extractor must degrade to silence rather than guess. A plan that says
# nothing about a handle, or says it differently, is not defective.
for why, steps in [
    ("no handle at all", ["1. parameters", TAPER_STEP, "3. shell it",
                          "4. fillet the rim R2"]),
    ("a handle with no numbers", SELF_STEPS[:3] + [
        "4. sweep a handle from the rim to the belly, joined",
        "5. fillet the rim R2"]),
    ("one lone coordinate", SELF_STEPS[:3] + [
        "4. cut a Ø6 hole at (20,20,0) through the base", "5. fillet R2"]),
    # Two points that differ on more than one axis are not a swept path's ends,
    # whatever else they are. Without this guard the pair below is read as an
    # 8 mm opening and blocked — a fault reported in a plan that has no handle.
    ("two points that are not a path's ends", SELF_STEPS[:3] + [
        "4. cut pockets at (20,20,0) and (40,10,8); sweep a Ø11 circle later",
        "5. fillet R2"]),
    ("a section thicker than the gap it leaves", SELF_STEPS[:3] + [
        "4. arc from (42,0,20) to (42,0,28) bulging to x=72; sweep a Ø11 circle",
        "5. fillet R2"]),
]:
    found = [f.code for f in check_plan(self_plan(envelope=(128, 85, 95),
                                                  steps=steps))]
    check(f"{why} → no D3 invented", "D3" not in found, str(found))

# The prompt must describe the check, or the planner keeps writing "3 deg"
# next to a Ø72 foot and spends the replan budget learning it. Both directions
# matter: test_contracts already guards prompts claiming things the harness
# does not do; this guards the harness doing things no prompt mentions.
PLANNER = agents.designPlannerAgent.INSTRUCTIONS
for what, needle in [("the taper cross-check", "3.9°"),
                     ("the opening cross-check", "39 mm clear span"),
                     ("the envelope cross-check", "reported as the wrong size"),
                     ("the handle-reach cross-check", "tops out at 99.75"),
                     ("the fully-stated-path rule",
                      "STATE A SWEPT PATH AS THREE FULL POINTS"),
                     ("the cavity cross-check", "65 mm of solid under it"),
                     ("the capacity cross-check", "437 ml straight-sided")]:
    check(f"designPlannerAgent's prompt describes {what}", needle in PLANNER)
check("  ...and tells the planner to derive rather than assert",
      "DERIVE every figure" in PLANNER)

check("a plan with no taper angle stated is not judged on one",
      not any("in the same breath" in f.text for f in check_plan(self_plan(
          stance="Stands on XY, H95 x Ø85, tapering to a Ø72 foot."))))


# ═════════════════════════════════════════════════════════════════════════════
section("D4 — the cavity, which is the only part of a vessel that does anything")
# The defect this whole section exists for, reported off a real run: a mug with
# the right diameter, the right height and the right handle, whose drink cavity
# was a shallow dish. It looked correct from every angle that did not look into
# it. NOTHING caught it, and the reason is upstream of the checks — no logged
# plan has ever stated how deep its cavity goes, so there was no number to
# check. Every measured check passes it: the envelope is right, bbox_fill for a
# 30 mm cavity in a 95 tall mug is 0.44 against a 0.55 threshold, the top face
# is genuinely open, and it stands.
SHELL_STEP = ("3. Shell 'MugBody' with the top face removed, wall 3.5 — one "
              "wall of floor, so the inside runs 91.5 deep from the rim.")
SHALLOW_STEP = ("3. Cut a Ø78 pocket 30 mm deep into the top face to form the "
                "interior.")


def mug(steps=None, params=(), **intent):
    return plan(envelope=(85, 85, 95), params=params,
                steps=steps if steps is not None else
                ["1. parameters", "2. revolve the half-profile", SHELL_STEP,
                 "4. sweep the handle onto the side and join it",
                 "5. fillet the rim R2"], **intent)


BODY = (("body_dia", 85), ("body_height", 95), ("wall", 3.5))

shallow = check_plan(mug(params=BODY + (("cavity_depth", 30),)))
check("a 30 mm cavity in a 95 tall mug is blocked", "D4" in blocking(shallow))
check("  ...naming the solid left under it, which is the fix",
      any("65 mm of solid" in f.text and "68%" in f.text
          for f in shallow if f.code == "D4"))
check("  ...and what it holds against what it could hold",
      any("143 ml" in f.text and "437" in f.text for f in shallow))
check("  ...and the depth to take it to", any("down to 91.5" in f.text
                                              for f in shallow))
check("the same defect stated in a STEP rather than a parameter is caught too",
      "D4" in blocking(check_plan(mug(
          steps=["1. parameters", "2. revolve", SHALLOW_STEP, "4. fillet R2"],
          params=BODY))),
      "a plan need not name a parameter to have decided the cavity")

# ── the false-positive half, which is the larger one ─────────────────────────
check("the correct mug — cavity to within one wall of the base — is silent",
      not check_plan(mug(params=BODY + (("cavity_depth", 91.5),))))
# 334 ml. A heavy stoneware mug really is built like this, and the threshold is
# set from exactly this case: nothing may be said about a usable part.
check("a deliberately heavy 25 mm base is NOT blocked — it still holds 334 ml",
      not blocking(check_plan(mug(params=BODY + (("cavity_depth", 70),)))))
check("a plan that states no cavity at all is not judged on one",
      not blocking(check_plan(mug(params=BODY))),
      "silence is what an extractor does when the plan phrases it differently")
# These two must NOT state the depth anywhere else, or the extractor takes the
# real cavity from the shell step and the guard under test never runs. Both
# were written that way first and passed with the guard deleted.
check("a foot ring is not read as the cavity — it is a pocket in the BASE",
      not blocking(check_plan(mug(
          steps=["1. parameters", "2. revolve", "3. shell it, top face removed",
                 "4. Recess the base: cut a Ø60 pocket 1.5 mm deep into the "
                 "underside, so the rim of the foot is what meets the table",
                 "5. fillet R2"], params=BODY))),
      "it names the rim, so only the underside guard keeps it out")
check("nor is a rim detail — a groove is not a hollowing step",
      not blocking(check_plan(mug(
          steps=["1. parameters", "2. revolve", "3. shell it, top face removed",
                 "4. Cut a 5 mm deep decorative groove around the rim",
                 "5. fillet R2"], params=BODY))))
check("a handle_depth is not mistaken for the cavity's depth",
      not blocking(check_plan(mug(params=BODY + (("handle_depth", 35),)))))
# An enclosure states a wall and no height, because its interior is decided by
# what goes in it: a lid with a 5 mm recess in a 10 mm shell is a correct part
# that any floor ratio would reject.
check("a family whose height the table does not pin is left alone",
      not blocking(check_plan(plan(
          "Enclosure / box", (120, 80, 50),
          ["1. parameters", "2. extrude the block",
           "3. cut a 15 mm deep pocket into the top face to seat the PCB",
           "4. fillet the corners R3"],
          params=(("height", 50),)))),
      "35 mm under a 15 mm well is a correct instrument base, and no entry in "
      "the table says how tall an enclosure is")
deeper = check_plan(mug(params=BODY + (("cavity_depth", 120),)))
check("a cavity deeper than the part is tall is reported", "D9" in advisory(deeper))
check("  ...but not blocked — one of two numbers is wrong, not the design",
      "D9" not in blocking(deeper))

section("D4 — a capacity the plan's own interior cannot reach")
claimed = check_plan(mug(
    steps=["1. parameters", "2. revolve",
           "3. Shell it, top face removed — a 30 deep cavity holding 350 ml",
           "4. fillet R2"], params=BODY))
check("claiming 350 ml over an interior that builds 143 is reported",
      any("350 ml" in f.text and "143 ml" in f.text for f in claimed))
check("  ...as advisory — the blocking finding above is the same defect "
      "measured without an extractor in the way",
      not any("brim-full" in f.text for f in claimed if f.blocking))
# One-sided on purpose: pi/4 x dia^2 x depth is an UPPER bound on any interior
# that curves, tapers or necks inward, so a computed figure ABOVE the claim is
# the ordinary case. A necked vase is the extreme of it — its interior is
# nowhere near the cylinder that encloses it — and a two-sided band reports it.
NECKED = plan("Vase", (100, 100, 250),
              ["1. parameters", "2. revolve the profile, Ø100 belly, Ø40 neck",
               "3. Shell it, top face removed, wall 4 — the inside runs 246 "
               "deep and holds 800 ml of water to the shoulder",
               "4. fillet the rim R2"],
              params=(("body_dia", 100), ("body_height", 250), ("wall", 4)))
check("a capacity far BELOW the cylinder figure is not a contradiction",
      not any("its own numbers build" in f.text for f in check_plan(NECKED)),
      "1635 ml of enclosing cylinder against 800 claimed — the neck is real")
check("a plan that quotes no capacity is not judged on one",
      not any("its own numbers build" in f.text
              for f in check_plan(mug(params=BODY))))


# ═════════════════════════════════════════════════════════════════════════════
GOOD_TIMELINE = [{"index": 0, "name": "BaseProfile", "entity_type": "Sketch"},
                 {"index": 1, "name": "Revolve1", "entity_type": "RevolveFeature"},
                 {"index": 2, "name": "Shell1", "entity_type": "ShellFeature"},
                 {"index": 3, "name": "Fillet1", "entity_type": "FilletFeature"}]


def state(bodies=None, timeline=GOOD_TIMELINE, **rest):
    out = {"design_name": "T",
           # A healthy mug by default: shelled (low fill), standing on a real
           # base, and OPEN at the top — the last one matters because a sealed
           # cavity weighs the same as an open one and is the defect
           # `top_opening_mm2` exists to catch.
           # `disjoint_lumps` 1 for the same reason as `fillet_radii_mm`
           # below: a CURRENT bridge reports it, and leaving it out would put
           # the out-of-date-add-in D0 on every fixture in this module.
           "bodies": [dict({"name": "MugBody", "volume_cm3": 90.0,
                            "bbox_fill": 0.31, "base_footprint_mm2": 2827.4,
                            "top_opening_mm2": 4778.4, "disjoint_lumps": 1},
                           **(bodies or {}))],
           # A CURRENT bridge reports its fillet radii. Without this every
           # fixture below carries a Fillet1 in the timeline and no radius for
           # it, which is exactly the out-of-date-add-in case D0 reports — so
           # omitting it would bury a real signal in every unrelated test.
           "fillet_radii_mm": [2.0]}
    if timeline is not None:
        out["timeline"] = list(timeline)
    out.update(rest)
    return out


section("a path stated in the parameters the plan was asked to declare")

# 20260825_203551, reported as "the handle doesn't fully meet the body". The
# plan stated its arc in the fullest form this file asks a planner for —
# three points, every number traceable to a declared parameter:
#
#   start point at (handle_sweep_radius,0,handle_attach_low_z), mid point at
#   (handle_sweep_radius+10,0,(handle_attach_low_z+handle_attach_high_z)/2)
#
# and `_POINT` needed numerals, so it matched NOTHING, `_handle_geometry`
# returned None, and `check_plan` returned ZERO findings on a plan whose arc
# ends sit at r=85.5 against a wall at r=45. Forty millimetres of thin air,
# and the design gate passed it. Same trap as the section diameter one field
# over: the plan is asked to name its parameters and then penalised for using
# them.
PARAM_PATH = plan(
    envelope=(180, 90, 100),
    stance="Stands on XY, height 100 mm, outer diameter 90 mm, straight "
           "sides (no taper).",
    steps=["1. [user_parameters] Create user parameters.",
           "2. [revolve_profile] Sketch a half-profile through (0,0,0), "
           "(body_dia/2,0,0), (body_dia/2,0,body_height) and "
           "(0,0,body_height); revolve that circle of diameter body_dia "
           "360 deg about Z -> 'MugBody'.",
           "3. [shell_body] Shell 'MugBody', removing the top face.",
           "4. [sweep_handle] Sketch the handle path as an arc: start point "
           "at (handle_sweep_radius,0,handle_attach_low_z), mid point at "
           "(handle_sweep_radius+10,0,(handle_attach_low_z+"
           "handle_attach_high_z)/2), end point at (handle_sweep_radius,0,"
           "handle_attach_high_z); sweep a circle of diameter handle_section "
           "along the path, joining to 'MugBody'.",
           "5. [cut_pocket] Sketch a circle of diameter foot_recess_dia on "
           "the base face and cut it foot_recess_depth inward.",
           "6. [fillet_edges] Fillet the rim at R2."],
    params=(("body_dia", 90), ("body_height", 100), ("wall", 4),
            ("handle_span", 50), ("handle_depth", 35), ("handle_section", 12),
            ("handle_attach_low_z", 25), ("handle_attach_high_z", 75),
            ("handle_sweep_radius", 85.5), ("foot_recess_dia", 86),
            ("foot_recess_depth", 1.5)))

_params = dict(design_checks._parameters(PARAM_PATH))
_steps = design_checks._steps_text(PARAM_PATH)
check("a coordinate written as a PARAMETER NAME resolves",
      (85.5, 0.0, 25.0) in design_checks._points_in(_steps, _params),
      str(design_checks._points_in(_steps, _params)))
check("  ...and so does one written as ARITHMETIC over two of them",
      (95.5, 0.0, 50.0) in design_checks._points_in(_steps, _params))
# Nothing is invented: only the plan's own table may resolve a name.
check("  ...while a name the plan never declared resolves to nothing",
      design_checks._points_in("path from (mystery_x,0,10) to (mystery_x,0,60)",
                               _params) == [])
check("  ...and prose that merely has brackets in it is not a point",
      design_checks._points_in("fillet the junctions (both ends) at R1.5",
                               _params) == [])
# A section stated with no Ø at all — "a circle of diameter handle_section".
check("a section stated in plain English, with no Ø, is read",
      (lambda h: h is not None and h.section_dia == 12)(
          design_checks._handle_geometry(_steps, _params)),
      str(design_checks._handle_geometry(_steps, _params)))
# ...but ONLY from the step that sweeps. Step 5 cuts "a circle of diameter
# foot_recess_dia" for the foot ring, and reading THAT as the handle's section
# would measure the handle against the base.
check("  ...scoped to the sweep step, so a foot recess is not the section",
      design_checks._section_plain(
          "5. cut a circle of diameter foot_recess_dia in the base.",
          _params) is None)
# The scoping has to beat a "diameter" that appears EARLIER than the sweep —
# step 2 revolves "a circle of diameter body_dia", and a whole-plan search
# reads 90 as the handle's section, which is wider than the span and takes
# the whole parse down with it.
check("  ...and beats a diameter stated BEFORE the sweep step",
      design_checks._section_plain(_steps, _params) == 12,
      str(design_checks._section_plain(_steps, _params)))

# THE POINT OF ALL OF IT: the gate now sees the handle it could not see.
_seen = check_plan(PARAM_PATH)
check("the plan that was passed with a handle 40 mm out in the air is BLOCKED",
      "D5" in blocking(_seen), [f.code for f in _seen])
check("  ...naming the radius stated and the wall that is really there",
      any("r=85.5" in f.text and "r=45.0" in f.text for f in _seen),
      [f.text[:120] for f in _seen])

# And the path search is scoped to the sweep step for the same reason the
# section is. Resolving names made every point in the plan readable, including
# the REVOLVE step's half-profile — `(body_dia/2, 0, body_height)` resolves,
# sorts ahead of the handle's arc, and would be read AS the handle.
check("the REVOLVE step's own profile is not mistaken for the handle path",
      (lambda h: h is not None and h.attach_lo == 85.5)(
          design_checks._handle_geometry(_steps, _params)),
      "the arc belongs to the step that sweeps it")


section("D5 — where the handle MEETS the body, which nothing ever measured")

# The reported failure, in the user's own words: "the handle either doesn't
# meet the body of the mug, or the handle goes through." Those are not two
# bugs. They are one plan, seen from its two ends: on a body that tapers, the
# wall is at a different radius at every height, so a handle stated at ONE
# radius buries its lower end through the wall and into the cup while its
# upper end floats clear of the body and fuses nothing — or the other way
# round, depending which radius was picked.
#
# 25 of the 25 logged plans that state a handle path do exactly this, and so
# did `designPlannerAgent.EXAMPLE_PLAN`, which six of them transcribed.
def taper_plan(step4, **over):
    fields = {"archetype": "Coffee mug",
              "stance": "Stands on XY, H95 x Ø85, 4 deg taper narrowing to a "
                        "Ø72 foot"}
    fields.update(over)
    return plan(envelope=(128, 85, 95),
                steps=["1. Create user parameters.",
                       "2. Sketch the half-profile on XZ: Ø85 at the rim "
                       "tapering to a Ø72 foot; revolve 360 deg -> 'MugBody'.",
                       "3. Shell 'MugBody' with the top face removed, wall "
                       "3.5 mm.",
                       step4,
                       "5. Fillet the rim R2 and chamfer the base."],
                params=(("body_dia", 85), ("foot_dia", 72),
                        ("body_height", 95), ("wall", 3.5),
                        ("handle_section", 11)),
                **fields)


ONE_RADIUS = ("4. Sketch the handle path as an arc from (40,0,20) through "
              "(80,0,50.5) to (40,0,81); sweep a Ø11 circle along it, joined "
              "to 'MugBody'.")
# Ø85 at the rim over 95 mm to a Ø72 foot puts the wall at r=36.5 at z=8 and
# r=41.8 at z=85. Each end sunk 1.75 mm into the wall AT ITS OWN HEIGHT: 34.8
# and 40.1. This is the corrected EXAMPLE_PLAN, and it must be silent.
#
# THE SPAN IS 77, NOT 61, AND THAT IS THE SECOND CORRECTION. A swept end stops
# on a disc square to the PATH, so a tight arc's disc leans and its deep edge
# eats the wall the overlap needs. At the 61 mm span this fixture used to
# carry, the same handle could bury only 0.94 mm of a 3.5 mm wall and met the
# body along a crease — which is what was reported, twice.
PER_END = ("4. Sketch the handle path as an arc from (34.8,0,8) through "
           "(79.7,0,46.5) to (40.1,0,85); sweep a Ø11 circle along it, joined "
           "to 'MugBody'.")

# END TO END through check_plan, not through _attachment_findings — every
# assertion written against the function alone passes with the call site
# deleted, which is the miss this suite keeps recording for `_settle` and for
# `format_history`. The call-site mutation is caught only here.
_one = check_plan(taper_plan(ONE_RADIUS))
check("one radius for two different walls is BLOCKED at the gate",
      "D5" in blocking(_one), [f.code for f in _one])
check("  ...naming the radius stated and the radius the wall is really at",
      any("r=37.4" in f.text and "r=40" in f.text for f in _one),
      [f.text[:90] for f in _one])
check("  ...and reporting how far short of the material the cap stops",
      any("SHORT of the material" in f.text for f in _one))
check("  ...and saying the ends must differ, which is what a taper needs",
      any("DIFFERENT distances from the axis" in f.text for f in _one))
check("  ...and offering the trim strategy as the way out that needs no taper "
      "arithmetic",
      any("re-cut the interior" in f.text for f in _one))

# The other direction, and the one that matters most: a plan that states each
# end at its own height's radius must be COMPLETELY silent. A check that
# blocked both would detect nothing while scoring full marks.
_per = check_plan(taper_plan(PER_END))
check("a handle stated per-end, each just inside its own wall, is silent",
      not [f for f in _per if f.code in ("D4", "D5")],
      [f.text[:100] for f in _per if f.code in ("D4", "D5")])
# ...which the parser has to be able to READ at all. Ends at different radii
# differ on TWO axes, and the rule that found the ends — "the unique pair
# differing on exactly one axis" — could not see them. The instruction to
# state each end correctly would have switched off every handle check.
_ok_path = design_checks._handle_geometry(PER_END)
check("  ...because an arc with ends at DIFFERENT radii parses at all",
      _ok_path is not None and _ok_path.attach_lo is not None,
      str(_ok_path))
check("  ...with the ends still identified, not the first two points listed",
      _ok_path is not None and _ok_path.span_top == 85
      and _ok_path.clear_span == 66, str(_ok_path))
check("  ...and each end's own attachment radius read off separately",
      _ok_path is not None and abs(_ok_path.attach_lo - 34.8) < 1e-9
      and abs(_ok_path.attach_hi - 40.1) < 1e-9, str(_ok_path))
check("  ...and the arc's reach still measured through all three points",
      _ok_path is not None and abs(_ok_path.reach - 79.7) < 0.05,
      str(_ok_path.reach if _ok_path else None))

# ── THE ARC'S SHAPE, which decides the join before its radius does ─────────
# 20260825_231559, the third report of "the handle doesn't fully meet the
# body". That plan stated BOTH ends 0.5 x wall inside the surface — exactly
# what the knowledge asks — and still built a crease: a 62 mm span over a
# 35 mm reach on a Ø12 bar leans 1.89 mm, and the lean comes out of the same
# 4 mm of wall the overlap needs, leaving 1.11 where 1.60 makes a joint. No
# choice of attachment radius fixes that; only the SHAPE does.
TIGHT_ARC = ("4. Sketch the handle path as an arc from (31.8,0,20) through "
             "(78.8,0,51) to (39.8,0,82); sweep a Ø12 circle along it, "
             "joined to 'MugBody'.")
_tight_arc = check_plan(plan(
    envelope=(180, 87.5, 98),
    stance="Stands on XY, H97.5 x Ø87.5, 7.3 deg taper narrowing to a "
           "Ø62.5 foot.",
    steps=["1. parameters", "2. revolve the tapered half-profile",
           "3. shell it, top face removed", TIGHT_ARC, "5. fillet the rim R2"],
    params=(("body_dia", 87.5), ("foot_dia", 62.5), ("body_height", 97.5),
            ("wall", 4), ("handle_section", 12))))
check("an arc too closed to bury its ends is BLOCKED at the gate",
      "D5" in blocking(_tight_arc), [f.code for f in _tight_arc])
check("  ...saying the SHAPE decides it, not where the ends are put",
      any("SHAPE, not by where the ends are put" in f.text
          for f in _tight_arc))
check("  ...quantifying the lean against the wall it comes out of",
      any("leans 1.87 mm" in f.text and "0.4 x wall" in f.text
          for f in _tight_arc),
      [f.text[:200] for f in _tight_arc if f.code == "D5"])
check("  ...and offering a wider span, a shorter reach, and the trim route",
      any("widen the span" in f.text and "two-finger" in f.text
          and "re-cut the interior" in f.text for f in _tight_arc))
# The rule is about the LEAN, which is what a tight arc costs. Without it the
# reachable embed is just "half a section or half a wall" and this passes.
_h = design_checks._handle_geometry(TIGHT_ARC)
_sil = design_checks.Silhouette(rim_r=43.75, foot_r=31.25, height=98.0)
check("  ...and the lean is what makes the embed unreachable",
      (lambda lean, reach: lean > 1.5 and reach < 0.4 * 4)(
          design_checks._cap_lean(_h, _sil, 20.0, 31.8, 82.0, 20.0),
          design_checks._reachable_embed(_h, _sil, 20.0, 31.8, 82.0, 20.0, 4)),
      f"lean {design_checks._cap_lean(_h, _sil, 20.0, 31.8, 82.0, 20.0):.2f}, "
      f"reachable "
      f"{design_checks._reachable_embed(_h, _sil, 20.0, 31.8, 82.0, 20.0, 4):.2f}")
# And an arc OPEN enough must be silent, or the check detects nothing while
# scoring full marks. Same body, same reach, the span a semicircle wants.
_open_arc = check_plan(plan(
    envelope=(180, 87.5, 98),
    stance="Stands on XY, H97.5 x Ø87.5, 7.3 deg taper narrowing to a "
           "Ø62.5 foot.",
    steps=["1. parameters", "2. revolve the tapered half-profile",
           "3. shell it, top face removed",
           "4. Sketch the handle path as an arc from (31.8,0,6) through "
           "(78.8,0,49) to (41.0,0,92); sweep a Ø12 circle along it, joined.",
           "5. fillet the rim R2"],
    params=(("body_dia", 87.5), ("foot_dia", 62.5), ("body_height", 97.5),
            ("wall", 4), ("handle_section", 12))))
check("  ...while an arc near a semicircle is silent",
      "D5" not in blocking(_open_arc),
      [f.text[:110] for f in _open_arc if f.code == "D5"])

# The through-the-wall half. Both ends at r=33 is inside the inner surface at
# both heights (37.4 - 3.5 = 33.9 and 41.5 - 3.5 = 38.0), so the bar is in
# the cup.
_through = check_plan(taper_plan(
    "4. Sketch the handle path as an arc from (34,0,20) through (80,0,50.5) "
    "to (34,0,81); sweep a Ø11 circle along it, joined to 'MugBody'."))
check("an end past the INNER surface is blocked as well",
      "D4" in blocking(_through), [f.code for f in _through])
check("  ...saying the lump it leaves is invisible from outside",
      any("inside the part" in f.text for f in _through))

# A straight-sided body is the case where one radius IS right, so the check
# must be judging the wall rather than the taper.
#
# AND THE BOUNDARY IS THE END CAP, NOT THE CENTRELINE, which is the correction
# real Fusion forced. A centreline parked exactly ON the surface still fuses,
# because the swept solid ends on a DISC perpendicular to the tangent and its
# deepest edge sits `section/2 x tilt` further in — about 1.1 mm here. This
# check first blocked that case on the grounds that "a surface has no
# thickness to hit", and Fusion 2704.1.53 disagreed: at r=42.5 on a Ø85
# cylinder the join takes and the body gains 10,427.7 mm3.
#
# The measurement, one scratch document per sample, Ø11 bar, ends z=20/80,
# bulging to x=80 (`_cap_bite` for the same geometry in brackets):
#     r=43.0 [+1.14] 1 body   r=43.4 [+0.08] 1 body   r=43.5 [+0.07] 1 body
#     r=43.6 [-0.05] 2 BODIES r=43.8 [-0.28] 2 BODIES r=44.0 [-0.51] 2 BODIES
# The sign of `_cap_bite` and Fusion's own fuse/no-fuse boundary agree to
# 0.05 mm, which is the only reason this is arithmetic rather than a guess.
STRAIGHT = dict(stance="Stands on XY, H95 x Ø85, vertical sides, no taper")


def straight_at(attach):
    return check_plan(taper_plan(
        f"4. Sketch the handle path as an arc from ({attach},0,20) through "
        f"(80,0,50.5) to ({attach},0,81); sweep a Ø11 circle along it, "
        f"joined.", **STRAIGHT))


_tangent = straight_at(42.5)
check("a centreline parked ON the surface is NOT blocked — Fusion fuses it",
      not blocking(_tangent),
      [f.text[:110] for f in _tangent])
check("  ...nor is one a whole millimetre outside it",
      not blocking(straight_at(43.4)),
      [f.text[:110] for f in straight_at(43.4)])
# ...and just past the measured boundary, where Fusion leaves two bodies.
check("  ...while one the cap cannot reach from IS blocked",
      "D5" in blocking(straight_at(43.6)),
      [f.code for f in straight_at(43.6)])
check("  ...as is the 6 mm miss the record actually contains",
      "D5" in blocking(straight_at(48.5)))
check("  ...saying the sweep leaves the handle as a SECOND body",
      any("SECOND BODY" in f.text for f in straight_at(48.5)))
# Sunk in, AND on an arc open enough to bury them: the straight fixture's
# 61 mm span leans too hard for a 3.5 mm wall, so the span goes to 77 for the
# same reason the tapered one did.
_inside = check_plan(taper_plan(
    "4. Sketch the handle path as an arc from (41,0,8) through (80,0,46.5) "
    "to (41,0,85); sweep a Ø11 circle along it, joined.", **STRAIGHT))
check("  ...and ends properly sunk into it are silent",
      not [f for f in _inside if f.code in ("D4", "D5")],
      [f.text[:100] for f in _inside if f.code in ("D4", "D5")])
# A recessed foot RING is a detail cut into the underside, not the body's
# silhouette. Reading one as a taper would invent 6.5 mm of lean on a
# straight-sided mug and report a fault in a correct plan — 20260821_010418
# carries exactly that pair of parameters.
_ring = check_plan(plan(
    envelope=(128, 85, 95),
    stance="Stands on XY, H95 x Ø85, vertical sides, no taper",
    steps=["1. parameters", "2. revolve a straight Ø85 profile -> 'MugBody'",
           "3. shell it, top face removed, wall 3.5",
           "4. Sketch the handle path as an arc from (41,0,20) through "
           "(80,0,50.5) to (41,0,81); sweep a Ø11 circle along it, joined.",
           "5. cut a Ø70 foot recess 1.5 deep in the base",
           "6. fillet the rim R2"],
    params=(("body_dia", 85), ("foot_outer_dia", 78), ("foot_inner_dia", 70),
            ("body_height", 95), ("wall", 3.5))))
check("a recessed foot RING is not read as a taper",
      not [f for f in _ring if f.code in ("D4", "D5")],
      [f.text[:110] for f in _ring if f.code in ("D4", "D5")])


section("check_geometry is silent when there is nothing to measure")
check("no bodies → no findings", check_geometry(plan(), {"bodies": []}) == [])
check("no state at all → no findings", check_geometry(plan(), None) == [])
check("a clean build → no findings", check_geometry(plan(), state()) == [],
      str([f.code for f in check_geometry(plan(), state())]))

section("D1 built — a timeline with no fillet and no chamfer")
sharp = check_geometry(plan(), state(timeline=GOOD_TIMELINE[:-1]))
check("an unfinished build is blocked", "D1" in blocking(sharp))
check("  ...naming how much timeline was searched",
      "3-entry timeline" in sharp[0].text)
check("a chamfer alone satisfies it", not check_geometry(plan(), state(
    timeline=GOOD_TIMELINE[:-1] + [{"name": "Chamfer1",
                                    "entity_type": "ChamferFeature"}])))
# An add-in too old to report a timeline must degrade, not fail every part.
check("no timeline key at all → silent, not a failure",
      check_geometry(plan(), state(timeline=None)) == [])

section("D5 built — bodies that should have been joined")
two = {"bodies": [{"name": "MugBody", "volume_cm3": 90, "bbox_fill": 0.31,
                   "base_footprint_mm2": 2827.4},
                  {"name": "Handle", "volume_cm3": 8, "bbox_fill": 0.2,
                   "base_footprint_mm2": 0}],
       "timeline": GOOD_TIMELINE}
check("two bodies for a one-piece part are blocked",
      "D5" in blocking(check_geometry(plan(), two)))
check("  ...naming them, so the fix is locatable",
      "MugBody, Handle" in check_geometry(plan(), two)[0].text)
lid = plan(steps=DEFAULT_STEPS + ["5. build the lid as a second body"])
check("a plan that describes a lid is not blocked for having two",
      "D5" not in blocking(check_geometry(lid, two)))
check("nor is one whose spec calls it an assembly",
      "D5" not in blocking(check_geometry(plan(), two, {"part": "hinge assembly"})))

# THE WORD "LID" EXEMPTED THE PLAN WHATEVER ITS STEPS DID. 20260910_130331
# wrote "combine 'Base', 'Lid', and 'Hinge' into one body 'Box'", the union
# fused nothing, and the lid in its own prose silenced the one check counting
# bodies. Replayed over the record, 5 of 15 multi-body plan-states were
# exempted by the word; the 2 whose steps union into one body are both real
# defects and the 3 water bottles keep their lid apart. Advisory, not
# blocking: a mechanism whose parts are each built by joining sub-pieces
# "into one body" reads the same and is right.
_union_lid = plan(steps=DEFAULT_STEPS + [
    "5. Model lid: extrude rectangle -> body 'Lid'.",
    "6. Union bodies: combine 'MugBody', 'Lid' into one body 'Box' (join)."])
_ul = check_geometry(_union_lid, two)
check("a lid plan whose own step unions everything into ONE body is noted",
      "D5" in advisory(_ul) and "D5" not in blocking(_ul),
      str([f.text[:90] for f in _ul if f.code == "D5"]))
check("  ...quoting the step that said so",
      any("into one body 'Box'" in f.text for f in _ul if f.code == "D5"))
_fixed_body = plan(steps=DEFAULT_STEPS + [
    "5. Join 'Boss' into one fixed body with 'MugBody'.",
    "6. build the lid as a second body"])
check("  ...and 'into one fixed body' reads as the same claim",
      "D5" in advisory(check_geometry(_fixed_body, two)))
check("the water-bottle shape — a lid kept apart, no union — stays silent",
      "D5" not in advisory(check_geometry(lid, two))
      + blocking(check_geometry(lid, two)))

section("D5 built — ONE body, in pieces that do not touch")

# The measured half of the same defect, and the stronger of the two: it needs
# no plan, no taper arithmetic and no parse. Fusion does not FAIL a join
# between two solids that never overlap — it returns one BRepBody holding two
# lumps that do not touch — so the body COUNT reads 1, the bounding box is the
# size the handle makes it, and the volume went up by the whole swept tube.
# Every check written before this one passes it.
_apart = check_geometry(plan(), state({"disjoint_lumps": 2}))
check("a body in two disconnected lumps is blocked", "D5" in blocking(_apart),
      [f.code for f in _apart])
check("  ...naming the cause a builder can act on",
      any("attached to a surface instead of INTO it" in f.text
          for f in _apart))
check("  ...and it is not the body COUNT that catches it",
      "D5" not in blocking(check_geometry(plan(), state())),
      "one connected body must stay silent")
# `None` is could-not-tell, not one-connected-piece. Reading it as 1 would let
# exactly this defect through on any bridge too old to report the field, which
# is the degradation rule the whole module follows — and D0 says so separately.
_older = check_geometry(plan(), state({"disjoint_lumps": None}))
check("an unreported lump count is NOT read as one connected piece",
      "D5" not in blocking(_older), [f.code for f in _older])
check("  ...and is reported as a check that could not run",
      "D0" in {f.code for f in _older}, [f.code for f in _older])


section("D4 built — a vessel that was never hollowed")
lump = check_geometry(plan(), state({"bbox_fill": 0.78}))
check("a mug filling 78% of its box is blocked", "D4" in blocking(lump))
check("  ...quoting the number that says so", "78.0%" in lump[0].text)
check("a shelled one at 31% is silent",
      not check_geometry(plan(), state({"bbox_fill": 0.31})))
check("a solid non-vessel is fine",
      not check_geometry(plan("Coaster", (95, 95, 8)), state({"bbox_fill": 0.95})))
check("an unreported fill is not read as solid",
      "D4" not in blocking(check_geometry(plan(), state({"bbox_fill": None}))))

section("D4 built — a cavity that is SEALED, not open")
# From a render: a shelled cylinder with the top face still on, and the handle
# floating beside it. Volume cannot see this. A Ø85 x 95 mug with a 3.5 wall
# fills 0.148 of its box open and 0.173 sealed, against a 0.55 threshold — so
# the hollow check passes both, and the part is not a mug and cannot be
# printed, since nothing gets out of a sealed void.
sealed = check_geometry(plan(), state({"top_opening_mm2": 0.0}))
check("a sealed mug is blocked", "D4" in blocking(sealed))
check("  ...and is told the cavity is sealed, not that it is solid",
      any("SEALED" in f.text for f in sealed))
check("  ...and how to fix it — remove the top face when shelling",
      any("removed-faces" in f.text or "cut the opening" in f.text
          for f in sealed))
check("the same body with a real opening is silent",
      not blocking(check_geometry(plan(), state({"top_opening_mm2": 4778.4}))))
check("a sealed NON-vessel is fine — a solid knob has no opening to want",
      not blocking(check_geometry(plan("Coaster", (95, 95, 8)),
                                  state({"top_opening_mm2": 0.0,
                                         "bbox_fill": 0.95}))))
check("an unreported opening is NOT read as sealed",
      "D4" not in blocking(check_geometry(
          plan(), state({"top_opening_mm2": None}))))
check("  ...but D0 says the check could not run",
      "D0" in {f.code for f in check_geometry(
          plan(), state({"top_opening_mm2": None}))})
# Two silences. None on every body is "asked, and the geometry gave no
# answer" — a hinged box whose knuckles stand above its rim has no flat top to
# measure an opening in (20261002_095255). A field that is not there at all
# is a bridge too old to send it. Only the second is an add-in to reinstall.
_none = [f.text for f in check_geometry(plan(), state({"top_opening_mm2": None}))
         if f.code == "D0"]
check("a measurement that came back None is NOT called a stale add-in",
      len(_none) == 1 and "could not be measured" in _none[0]
      and "install_action_runner_addin" not in _none[0]
      and "not a stale bridge" in _none[0], _none)
_gone = state()
del _gone["bodies"][0]["top_opening_mm2"]
_gone = [f.text for f in check_geometry(plan(), _gone) if f.code == "D0"]
check("a measurement the state does not carry at all still is",
      len(_gone) == 1 and "install_action_runner_addin" in _gone[0]
      and "`top_opening_mm2`" in _gone[0], _gone)
_both = state({"top_opening_mm2": None})
del _both["bodies"][0]["disjoint_lumps"]
_both = [f.text for f in check_geometry(plan(), _both) if f.code == "D0"]
check("each kind of silence is reported under its own heading",
      len(_both) == 2
      and sum("install_action_runner_addin" in t for t in _both) == 1
      and any("`disjoint_lumps`" in t and "install_action" in t for t in _both)
      and any("`top_opening_mm2`" in t and "could not be measured" in t
              for t in _both), _both)
check("  ...and D0 stays quiet for a non-vessel, which never needed it",
      "D0" not in {f.code for f in check_geometry(
          plan("Coaster", (95, 95, 8)),
          state({"top_opening_mm2": None, "bbox_fill": 0.95}))})

section("D4 built — a cavity that was cut, but not to the depth it was planned")
# `bbox_fill` answers "was this ever hollowed" against a fixed constant, and a
# half-depth cavity clears it: the shallow mug above fills 0.44 of its box
# against the 0.55 that blocks a solid, its top face is genuinely open, and it
# stands. So the build side passed the defect too. This compares the part with
# its own PLAN rather than with a constant — Ø85 x 95 outside and Ø78 x 91.5
# inside is ~102 cm³ of material.
PLANNED = mug(params=BODY + (("cavity_depth", 91.5),))
check("a mug built to its planned cavity is silent — 120 cm³ against ~102",
      "D4" not in {f.code for f in check_geometry(
          PLANNED, state({"volume_cm3": 120.0}))},
      "the margin has to hold the handle, the foot and the fillets")
heavy = check_geometry(PLANNED, state({"volume_cm3": 396.0}))
check("the same mug hollowed only 30 deep is reported — 396 cm³",
      "D4" in {f.code for f in heavy})
check("  ...naming the inside the plan asked for, so the fix is locatable",
      any("Ø78 x 91.5 inside" in f.text for f in heavy if f.code == "D4"))
check("  ...but never blocking — a solid foot or a heavy handle land here too",
      "D4" not in blocking(heavy))
# Mid-build a base body is SUPPOSED to weigh this, and the builder reads these
# findings. Reporting it before the shell would send it after a step it has
# not reached — the mistake this project has made six times.
check("before the hollowing step runs, nothing is said at all",
      "D4" not in {f.code for f in check_geometry(
          PLANNED, state({"volume_cm3": 539.0, "top_opening_mm2": None,
                          "bbox_fill": 0.31},
                         timeline=GOOD_TIMELINE[:2]))})
check("a plan that states no interior is not judged on one",
      "D4" not in {f.code for f in check_geometry(
          plan(), state({"volume_cm3": 396.0}))})
check("a non-vessel is never judged on its cavity",
      "D4" not in {f.code for f in check_geometry(
          plan("Coaster", (95, 95, 8)),
          state({"volume_cm3": 396.0, "bbox_fill": 0.95}))})

section("D6 built — nothing flat to stand on")
cone = check_geometry(plan(), state({"base_footprint_mm2": 0.0}))
check("a zero footprint is blocked", "D6" in blocking(cone))
check("  ...and names the cause a builder can act on",
      "cone, not a taper" in cone[0].text)
# None means "could not be measured" and is deliberately not zero — reading it
# as zero would fail every part on a Fusion build where planarity detection
# does not work.
check("an unmeasurable footprint is NOT read as zero",
      "D6" not in blocking(check_geometry(
          plan(), state({"base_footprint_mm2": None}))))
check("a part nothing says stands is exempt",
      not blocking(check_geometry(pen, state({"base_footprint_mm2": 0.0,
                                              "bbox_fill": 0.6}))))

section("D6 built — the base and the opening, swapped")
# 20260818_183101, replayed against ALL 225 (run, step) states in
# self_correction_logs that carry both a body and a preceding plan: this
# fires on every step of that one run from the shell onward and on nothing
# else in the whole logged history. A water bottle declared body_dia=60,
# neck_dia=28; the neck was stacked BELOW the body (see
# fusion_actions.revolve_profile and the REVOLVE cheatsheet recipe for the
# sketch-y sign), so the shell opened the body's own cap (2463 mm^2, close to
# the 60 mm body) while the neck became a closed nub at the base (530.9 mm^2,
# close to the 28 mm neck) — exactly reversed from a correctly stacked build.
BOTTLE = plan("Water bottle", (60, 60, 219.3),
              ["1. parameters", "2. revolve the body", "3. revolve the neck",
               "4. combine", "5. shell it, top face removed", "6. chamfer",
               "7. fillet the junction", "8. fillet the rim"],
              params=(("body_dia", 60), ("neck_dia", 28)))
swapped = check_geometry(BOTTLE, state({"base_footprint_mm2": 530.93,
                                        "top_opening_mm2": 2463.01}))
check("the observed swap is blocked", "D6" in blocking(swapped))
swapped_d6 = next(f for f in swapped if f.code == "D6")
check("  ...and names both ends, not just one",
      "60 mm body" in swapped_d6.text and "28 mm neck" in swapped_d6.text)
CORRECT = check_geometry(BOTTLE, state({"base_footprint_mm2": 2650.0,
                                        "top_opening_mm2": 450.0}))
check("a correctly stacked body+neck (wide footprint, narrow opening) is silent",
      "D6" not in {f.code for f in CORRECT}, [f.text for f in CORRECT])
# A mug commonly declares a handle section diameter far narrower than its
# body — and is CORRECTLY built with the rim opening WIDER than the base
# footprint, since it tapers rim-to-foot. Naming that pair "handle_dia" and
# "rim_dia" rather than "body_dia"/"neck_dia" must not trip this check on an
# otherwise healthy mug, which is exactly the default `state()` fixture used
# everywhere else in this module.
MUG_WITH_HANDLE = plan(params=(("rim_dia", 85), ("handle_section_dia", 11)))
check("an unrelated narrow diameter (a handle, not a neck) does not trip this",
      "D6" not in {f.code for f in check_geometry(MUG_WITH_HANDLE, state())})
check("nothing fires with only one of the two names declared",
      "D6" not in {f.code for f in check_geometry(
          plan(params=(("body_dia", 60),)),
          state({"base_footprint_mm2": 530.93, "top_opening_mm2": 2463.01}))})
check("a body/neck pair too close in size is exempt (not a real neck)",
      "D6" not in {f.code for f in check_geometry(
          plan(params=(("body_dia", 60), ("neck_dia", 50))),
          state({"base_footprint_mm2": 530.93, "top_opening_mm2": 2463.01}))})

section("D2 built — the declared taper that never reached the geometry")
# 20260728_213222 and the two runs before it. The plan committed to "Ø87.5 at
# the rim tapering to Ø73 at the base" with a key_move of "the taper runs
# unbroken from rim to foot"; the builder sketched a straight rectangle lifted
# from the cheatsheet's own REVOLVE example, Fusion returned bbox_fill 0.785 —
# π/4, a right cylinder — and every measured check passed it. One number from
# the plan was ever compared against the part, and a bounding box cannot see a
# silhouette.
TAPERED = plan(key_move="one revolved taper from rim to foot")
cyl = check_geometry(TAPERED, state({"bbox_fill": 0.785, "face_count": 3}))
check("a straight-sided revolve under a plan that declared a taper is blocked",
      "D2" in blocking(cyl))
# Joined rather than indexed: with the check removed this section must report
# its failures, not abort the module on an IndexError and hide the rest.
d2 = " ".join(f.text for f in cyl if f.code == "D2")
check("  ...naming the constant, so the reader can check the arithmetic",
      "78.5%" in d2 and "cylinder" in d2)
check("  ...and overriding the builder's default 'a later step clears this'",
      "does NOT clear itself" in d2)
check("  ...and giving the profile that fixes it", "foot_r < rim_r" in d2)
check("a block at exactly 1.0 is caught the same way",
      "D2" in blocking(check_geometry(
          plan("Enclosure / box", (120, 80, 40),
               key_move="a 2 deg draft on all four walls"),
          state({"bbox_fill": 1.0, "face_count": 6}))))

# The half that matters more: the taper WAS built.
check("the same taper actually built is silent — Ø87.5 → Ø73 is 0.662",
      "D2" not in blocking(check_geometry(
          TAPERED, state({"bbox_fill": 0.662, "face_count": 3}))))
# The tolerance is set from this case: 1° is the shallowest draft PROCESS_RULES
# accepts, and it must clear the band comfortably or the check would reject the
# mildest legitimate taper there is.
check("  ...and so is the shallowest draft the rules allow, at 0.755",
      "D2" not in blocking(check_geometry(
          TAPERED, state({"bbox_fill": 0.755, "face_count": 3}))))
check("a plan that declares no taper is not judged here at all — a plain "
      "cylinder is the right answer to a request for one",
      "D2" not in blocking(check_geometry(
          plan(key_move="a single unbroken cylinder, crisp at both ends",
               steps=DEFAULT_STEPS),
          state({"bbox_fill": 0.785, "face_count": 3}))))
# The false positive this regex is shaped to avoid: every logged mug plan calls
# its HANDLE an arc or a curve while the body is legitimately a straight
# revolve, so matching those words would fail a correct part.
check("a handle described as an arc does not count as declaring a silhouette",
      "D2" not in blocking(check_geometry(
          plan(key_move="the handle sweeps as a single arc, curved to the body",
               steps=DEFAULT_STEPS),
          state({"bbox_fill": 0.785, "face_count": 3}))))
check("the window is the solid base body — once shelled, fill stops "
      "describing the outline and the check says nothing",
      "D2" not in blocking(check_geometry(
          TAPERED, state({"bbox_fill": 0.31, "face_count": 12}))))
check("a shaped body landing near π/4 by coincidence is not called a cylinder",
      "D2" not in blocking(check_geometry(
          TAPERED, state({"bbox_fill": 0.785, "face_count": 22}))))
# Both guards degrade to silence rather than failing every part built through
# an add-in that does not report them.
check("an add-in that reports no face_count degrades to silence",
      "D2" not in blocking(check_geometry(TAPERED, state({"bbox_fill": 0.785}))))
check("  ...and so does one that reports no bbox_fill",
      "D2" not in blocking(check_geometry(
          TAPERED, state({"bbox_fill": None, "face_count": 3}))))

section("D3 built — a handle that came out a slab, not a loop")
# "A handle/grip is a loop you can get fingers through, not a flat plate" is
# stated in geometryAgent's own instructions and nothing could check it: a
# swept loop and a tab against the side are one body either way, with the same
# bounding box and a similar volume, so every other measured check passes both.
# Topology is the difference — a mug with a handle is the textbook genus-1
# solid — and `through_holes` is that count.
HANDLED = plan(steps=["1. parameters", "2. revolve the half-profile",
                      "3. shell it, top face removed",
                      "4. sweep the handle along an arc, joined to the body",
                      "5. fillet the rim R2 and chamfer the base"])
check("a handle that really is a loop is silent",
      "D3" not in {f.code for f in check_geometry(
          HANDLED, state({"through_holes": 1}))})
slab = check_geometry(HANDLED, state({"through_holes": 0}))
check("a handle with no hole through it is blocked", "D3" in blocking(slab))
check("  ...naming the topology, not guessing at a cause",
      any("genus 0" in f.text for f in slab if f.code == "D3"))
check("  ...and pointing at the join that did not close",
      any("both reach the body" in f.text or "reach the body" in f.text
          for f in slab if f.code == "D3"))
check("a part whose plan describes no handle is never judged for lacking one",
      "D3" not in {f.code for f in check_geometry(
          plan(steps=NO_HANDLE_STEPS), state({"through_holes": 0}))})
# Before the join the handle is legitimately its own body and NEITHER has a
# hole. D5 already reports that; reporting D3 as well would blame the wrong
# step and send the builder after a join it has not reached.
two_bodies = {"bodies": [{"name": "MugBody", "through_holes": 0, "volume_cm3": 90,
                          "bbox_fill": 0.31, "base_footprint_mm2": 2827.4},
                         {"name": "Handle", "through_holes": 0, "volume_cm3": 8,
                          "bbox_fill": 0.2, "base_footprint_mm2": 0}],
              "timeline": GOOD_TIMELINE, "fillet_radii_mm": [2.0]}
check("mid-build, before the join, D3 stays quiet and D5 speaks",
      "D3" not in blocking(check_geometry(HANDLED, two_bodies))
      and "D5" in blocking(check_geometry(HANDLED, two_bodies)))
check("unreadable topology is not read as a missing hole",
      "D3" not in blocking(check_geometry(HANDLED, state({"through_holes": None}))))

section("D3 built — a GRIP is not a loop, and saying so cost 22 findings")
# The trigger vocabulary was copied from geometryAgent's own sentence, "a
# handle/grip is a loop you can get fingers through, not a flat plate". That
# means a grip OF THE LOOP KIND; the bare word means a place the hand goes,
# which is usually a recess, a knurl, a waist or a band — none of which has a
# hole in it, all of which are correct.
#
# Replayed over the whole logged record the word was wrong EVERY time it spoke.
# 11 plans matched on it and none described a loop; on built geometry that was
# 22 of the 43 blocking D3 findings in the record — more than half — each one
# telling a builder its part had no hole through it when none was ever meant to
# be there. The three cases below are those runs, in their own words.
SOLID = {"through_holes": 0}

for why, text in (
        # 20260821_121808, "Design a tape dispenser" — the grip is a RECESS.
        ("a concave thumb recess",
         "A 3 mm deep, 12 mm wide concave thumb recess centered on the front "
         "face, providing a comfortable grip for one-hand operation."),
        # 20260819_185559 / 20260820_170655, water bottles — a waist.
        ("a waisted grip zone",
         "A waisted grip zone at mid-height, Ø reduced 8% over 60 mm."),
        # 20260804_120111, a basketball — a moulded surface texture.
        ("a moulded grip texture",
         "Inflated ball with leather panels and a moulded grip texture."),
):
    found = check_geometry(plan(archetype=text, steps=NO_HANDLE_STEPS),
                           state(SOLID))
    check(f"{why} is not read as a loop", "D3" not in {f.code for f in found},
          str([f.text[:60] for f in found if f.code == "D3"]))

# The other direction: narrowing the vocabulary must not go silent on a grip
# that really IS a loop, which is the false negative the narrowing risks.
for why, text in (("a grip hole", "a grip hole cut through the side wall"),
                  ("a finger loop", "a finger loop swept from the body"),
                  ("a grip opening", "a grip opening for two fingers")):
    found = check_geometry(plan(archetype=text, steps=NO_HANDLE_STEPS),
                           state(SOLID))
    check(f"  ...but {why} still blocks", "D3" in blocking(found))

# And the finding no longer talks about mugs at a part that is not one: it
# names the feature the plan actually used, since this fires on anything with
# a loop in it. "the difference between a mug and a mug-shaped object" and
# "check that the handle arc's two ends" both read as a copy-paste to whoever
# is holding a tape dispenser, and both assume a SWEPT handle besides.
tape = check_geometry(plan(archetype="a grip hole for one finger",
                           steps=NO_HANDLE_STEPS),
                      state(dict(SOLID, name="DispenserBlock")))
d3 = [f.text for f in tape if f.code == "D3"]
check("the finding names the feature the plan named",
      any("grip hole" in t for t in d3), str(d3))
check("  ...and quotes the body it measured", any("DispenserBlock" in t for t in d3))
for stock in ("mug", "handle arc"):
    check(f"  ...and does not assume {stock!r}",
          not any(stock in t.lower() for t in d3), str(d3))

section("D8 built — an overhang steeper than the process holds")
PRINTED = plan(steps=DEFAULT_STEPS + ["6. FDM print it in PLA"])
steep = check_geometry(PRINTED, state({"max_overhang_deg": 90.0}))
check("a 90 deg down-face on a printed part is reported", "D8" in advisory(steep))
check("  ...never blocking — PROCESS_RULES says it needs SUPPORT, not that "
      "it is a defect", "D8" not in blocking(steep))
check("  ...and offers the chamfer the rules actually prescribe",
      any("chamfer" in f.text for f in steep if f.code == "D8"))
check("an overhang inside 45 deg is silent",
      "D8" not in {f.code for f in check_geometry(
          PRINTED, state({"max_overhang_deg": 30.0}))})
check("the same 90 deg on a part nothing says is printed is silent — the rule "
      "is FDM's, and a machined part has no business being held to it",
      "D8" not in {f.code for f in check_geometry(
          plan(), state({"max_overhang_deg": 90.0}))})
check("an unreported overhang is not read as zero or as steep",
      "D8" not in {f.code for f in check_geometry(
          PRINTED, state({"max_overhang_deg": None}))})

section("D7 built — the edge treatment that was approved vs the one built")
# Until the bridge exported radii, the timeline said a FilletFeature was
# PRESENT and never how big it was, so all of edge treatment past "is there any
# fillet at all" was judged by eye.
FINISHED = plan(finishing="R2 on the rim, R1.5 at the handle junction, "
                          "0.5x45 chamfer on the base")
check("the radii the plan asked for are silent",
      "D7" not in {f.code for f in check_geometry(
          FINISHED, state(fillet_radii_mm=[1.5, 2.0]))})
shrunk = check_geometry(FINISHED, state(fillet_radii_mm=[0.8, 1.5]))
check("a radius that was never built at its declared size is reported",
      "D7" in advisory(shrunk))
check("  ...listing declared and built side by side",
      any("R1.5, R2" in f.text and "R0.8, R1.5" in f.text
          for f in shrunk if f.code == "D7"))
# THE POINT OF THIS WHOLE CHECK BEING ADVISORY. Both builder prompts say, in
# design_knowledge's own words, "if a fillet fails on a specific edge, reduce
# the radius or select fewer edges". A smaller radius is the documented correct
# response, so failing a build for it would report a fault in work the system
# asked for.
check("  ...but never blocking — the knowledge tells the builder to reduce it",
      "D7" not in blocking(shrunk))
check("  ...and the finding says so, so a reviewer does not treat it as a fault",
      any("not necessarily wrong" in f.text for f in shrunk if f.code == "D7"))
grown = check_geometry(FINISHED, state(fillet_radii_mm=[2.0, 9.0]))
check("a radius that GREW far past the declared one is reported too — nothing "
      "endorses that direction",
      any("Nothing endorses a radius growing" in f.text for f in grown))

# With no declared radii there is nothing to compare against but the set itself.
# No radius anywhere — not in `finishing` and not in the steps either, which
# DEFAULT_STEPS does carry ("fillet the rim R2"). Missing that is what makes a
# fixture exercise the wrong branch and pass for the wrong reason.
LOOSE = plan(finishing="soften every edge",
             steps=["1. parameters", "2. revolve", "3. shell it",
                    "4. break all the edges"])
check("four radii that are multiples of the smallest are one family",
      "D7" not in {f.code for f in check_geometry(
          LOOSE, state(fillet_radii_mm=[1.0, 2.0, 3.0, 4.0]))})
scatter = check_geometry(LOOSE, state(fillet_radii_mm=[0.5, 1.2, 2.0, 3.7]))
check("four unrelated radii read as the scatter D7 names",
      "D7" in advisory(scatter))
check("  ...naming which ones do not belong",
      any("R1.2, R3.7" in f.text for f in scatter if f.code == "D7"))
check("three radii are never called a scatter — a family of three is the norm",
      "D7" not in {f.code for f in check_geometry(
          LOOSE, state(fillet_radii_mm=[0.5, 1.2, 3.7]))})

# Degradation, and the honesty that has to come with it.
check("no radii reported and no fillet in the timeline → silent",
      "D0" not in {f.code for f in check_geometry(
          FINISHED, state(timeline=GOOD_TIMELINE[:-1], fillet_radii_mm=None))})
old_bridge = check_geometry(FINISHED, state(fillet_radii_mm=None))
check("a fillet in the timeline with no radius for it is reported as unmeasured",
      "D0" in {f.code for f in old_bridge})
check("  ...pointing at the reinstall, not at the design",
      any("install_action_runner_addin" in f.text for f in old_bridge))
check("  ...and never blocking", "D0" not in blocking(old_bridge))

section("D0 — a check that could not run must not read as a clean pass")
# Silence from a check that ran and silence from one that never ran look the
# same to whoever reads the result, while the coverage scorecard goes on
# calling those defects MEASURED. An observed run (20260727_125220) was built
# through an add-in predating _is_planar, so it reported neither field: D4 and
# D6 were inert for the whole build and nothing said so.
# An old add-in does not send the fields AT ALL, which is what separates it
# from a current bridge that asked and got no answer (None).
_old_state = state()
for _field in ("bbox_fill", "base_footprint_mm2"):
    del _old_state["bodies"][0][_field]
blind = check_geometry(plan(), _old_state)
check("the missing measurements are reported", "D0" in {f.code for f in blind})
check("  ...naming both checks that went unrun",
      "D4" in blind[0].text and "D6" in blind[0].text)
check("  ...and the reinstall that restores them",
      "install_action_runner_addin.py" in blind[0].text)
check("  ...but never blocking — a missing measurement is not a defect",
      not blocking(blind))
check("a bridge reporting both fields says nothing about them",
      "D0" not in {f.code for f in check_geometry(
          plan(), state({"bbox_fill": 0.31, "base_footprint_mm2": 2827.4}))})


# ═════════════════════════════════════════════════════════════════════════════
section("rendering — a finding has to arrive as a fact, not a suggestion")
hard = [Finding("D4", "solid lump", blocking=True)]
soft = [Finding("D9", "a little tall", blocking=False)]
check("a blocking finding is marked FAIL", "FAIL  D4" in render(hard, "clean"))
check("an advisory one is marked NOTE", "NOTE  D9" in render(soft, "clean"))
check("blocking findings say the review is already failed",
      "ALREADY failed" in render(hard, "clean"))
check("advisory ones do NOT — they are evidence, not verdicts",
      "ALREADY failed" not in render(soft, "clean"))
check("  ...and say so", "not verdicts" in render(soft, "clean"))
check("no findings renders the caller's clean note", render([], "clean") == "clean")
check("blocking_texts carries the rubric code into the issue list",
      blocking_texts(hard + soft) == ["D4: solid lump"])

section("a design_intent of the wrong SHAPE must not disable the whole gate")
# check_plan used to open with `if not isinstance(intent, dict): return
# findings`. So a planner that emitted design_intent as a STRING — a shape
# nothing rejects, since AGENT_TOOL_SPECS only requires the field to be present
# — turned the entire measured half of the design gate off and handed the
# reviewer a clean sheet. The reviewer is the one that passed 12 of 12 logged
# plans, so nothing else was going to stop it either.
#
# The plan below carries FIVE separate blocking defects that have nothing to do
# with the intent: a wall under the process minimum, an opening nothing fits
# through, no hollowing step for a vessel, no finishing step, and (by way of
# the intent itself) no envelope to measure against. It returned zero findings.
WRONG_SHAPE = {
    "design_intent": "A mug, Ø85 x 95, tapering to a Ø72 foot, R2 on the rim.",
    "parameters": [{"name": "wall", "value_mm": 0.3},
                   {"name": "handle_opening", "value_mm": 12}],
    "steps": ["1. revolve the profile", "2. sweep the handle"],
}
shaped = check_plan(WRONG_SHAPE, {"part": "coffee mug"})
check("the malformed intent is itself reported", "D9" in blocking(shaped))
check("  ...naming the type it actually got, so the fix is obvious",
      any("str, not an object" in f.text for f in shaped))
for code, what in (("D1", "the missing finishing pass"),
                   ("D4", "the vessel nobody hollowed"),
                   ("D8", "the 0.3 mm wall"),
                   ("D3", "the 12 mm opening")):
    check(f"{code} still reports — {what} does not need the intent",
          code in blocking(shaped))
check("that is five blocking findings where there were none",
      len(blocking(shaped)) == 5, f"{blocking(shaped)}")

# Every other shape the same field can arrive in, for the same reason.
for wrong in ("prose", ["a", "list"], 42, None):
    variant = dict(WRONG_SHAPE, design_intent=wrong)
    found = blocking(check_plan(variant, {"part": "coffee mug"}))
    check(f"design_intent={json.dumps(wrong)!r} still reaches the parameters",
          "D8" in found and "D3" in found, f"{found}")

# The false-positive half: a WELL-FORMED intent must not pick up the shape
# finding, and must not be told its envelope is missing twice over.
good = check_plan(plan())
check("a well-formed plan is unaffected", blocking(good) == [], f"{blocking(good)}")
check("  ...and gets no shape complaint",
      not any("not an object" in f.text for f in good))
# One root cause, one finding: a missing intent must not also produce the four
# empty-prose notes and a separate missing-envelope FAIL on top of the shape
# finding, or the fix is buried under its own symptoms.
envelope_gripes = [f for f in shaped if "envelope_mm is missing" in f.text]
check("the missing envelope is not reported a second time",
      envelope_gripes == [], f"{len(envelope_gripes)}")
check("nor are the four prose fields reported empty one by one",
      not any("is empty" in f.text for f in shaped))
# ...but a well-formed intent that really is missing its envelope still says so.
no_env = check_plan({"design_intent": {"archetype": "Mug"}, "steps": [], "parameters": []})
check("a real missing envelope is still reported on a well-formed intent",
      any("envelope_mm is missing" in f.text for f in no_env))


section("parameters or steps arriving in the wrong SHAPE")
# `parameters` is documented as a list of {name, value_mm} objects and `steps`
# as a list of per-step strings — the same kind of undocumented-shape gap the
# design_intent section above exists to close, on the plan's other two
# required fields. AGENT_TOOL_SPECS only checks presence, never shape.

# A dict silently drops every parameter: iterating it yields its KEYS, plain
# strings, which `isinstance(param, dict)` filters out. Before this was
# reported, a 0.1 mm wall and a 5 mm handle opening — both blocking floor
# violations — came back clean, the same silent-clean-sheet failure the
# design_intent fix above exists to prevent.
list_params = plan(params=(("wall", 0.1), ("handle_opening", 5)))
dict_params = dict(list_params, parameters={"wall": 0.1, "handle_opening": 5})
list_found = check_plan(list_params)
dict_found = check_plan(dict_params)
check("the list form catches both floor violations",
      "D8" in blocking(list_found) and "D3" in blocking(list_found))
check("the dict form catches neither — nothing could read it",
      "D8" not in blocking(dict_found) and "D3" not in blocking(dict_found))
check("  ...but says so, rather than a quiet pass", "D0" in advisory(dict_found))
check("  ...naming the type it actually got",
      any("dict, not a list" in f.text for f in dict_found))
check("a well-formed list gets no shape complaint", "D0" not in advisory(list_found))
check("parameters simply absent is not a shape complaint — that is normal",
      "D0" not in advisory(check_plan({"design_intent": plan()["design_intent"],
                                       "steps": DEFAULT_STEPS})))

# A single string used to be iterated CHARACTER BY CHARACTER — every keyword
# this file matches ("shell", "fillet", a Ø figure) is more than one
# character, so a plan that genuinely hollows and finishes the part came back
# FAILING both — a fault reported in a correct plan.
list_steps = plan()
string_steps = dict(list_steps, steps="\n".join(DEFAULT_STEPS))
check("the list form is silent — it is a correctly finished, hollowed plan",
      blocking(check_plan(list_steps)) == [], f"{blocking(check_plan(list_steps))}")
check("the string form must be equally silent, not report D1/D4 that aren't there",
      blocking(check_plan(string_steps)) == [],
      f"{blocking(check_plan(string_steps))}")


section("malformed input degrades instead of raising")
for bad in (None, {}, {"design_intent": "not a dict"}, {"design_intent": {}},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "steps": None},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "parameters": 42},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "parameters": "x"},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "steps": 42},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "steps": {}}):
    check(f"check_plan survives {json.dumps(bad, default=str)[:34]!r}",
          isinstance(check_plan(bad), list))
for bad_state in (None, {}, {"bodies": "nope"}, {"bodies": [None]},
                  {"bodies": [{}], "timeline": "nope"}):
    check(f"check_geometry survives {json.dumps(bad_state, default=str)[:30]!r}",
          isinstance(check_geometry(plan(), bad_state), list))


# ═════════════════════════════════════════════════════════════════════════════
section("a member too thin to carry what hangs off it")
# Every other check in this file measures a space — the opening, the cavity,
# the wall, the envelope. 20260825_180936 shipped a Ø3 rod holding a 400 ml mug
# and cleared all of them, and was reported as "the handle is really skinny".
#
# Replayed over all 58 plans in the logged record this fires ONCE, on that
# run's final plan, which is the standard this module sets for a blocking
# check: the defect caught and every correct plan silent.

MUG_WALL = 3.0


def member(section_mm, name="handle_section", wall=MUG_WALL, extra=()):
    """The motivating plan reduced to the two numbers that decide it."""
    params = [("body_dia", 85), ("body_height", 95), (name, section_mm)]
    if wall is not None:
        params.append(("wall", wall))
    return plan(params=tuple(params) + tuple(extra))


# --- the defect, exactly as it was logged -----------------------------------
found = design_checks._member_findings(member(3.0))
check("Ø3 handle on a 3 mm wall blocks", blocking(found) == ["D8"])
check("it is reported as D8 (unmakeable), not D3",
      all(f.code == "D8" for f in found))

# The sentence that stops the loop that produced the defect. That run's gate
# prescribed "reduce handle diameter to <= wall thickness (e.g. Ø3 mm)" and the
# next plan copied it; a finding saying only "too thin" sends the planner
# straight back into the same trade.
text = found[0].text.lower()
check("the finding names the EMBED as the lever, not the section",
      "embed" in text)
check("the finding says thinning the member buys nothing",
      "thinning" in text)
check("the finding quotes the 0.4-0.6 overlap rule", "0.4" in text)

# --- correct plans stay silent ----------------------------------------------
# The gate REJECTED this one and it is sound: Ø9 is wall x 3 exactly, the
# derivation DESIGN_DERIVATION teaches. A check that fired here would be
# endorsing the reasoning that caused the defect.
check("Ø9 on a 3 mm wall is silent (wall x 3, the rule)",
      design_checks._member_findings(member(9.0)) == [])
check("Ø12 on a 4 mm wall is silent",
      design_checks._member_findings(member(12.0, wall=4)) == [])
check("Ø6 on a 4 mm wall is silent — thin, but it works, not broken",
      design_checks._member_findings(member(6.0, wall=4)) == [])

# A section stated as a RADIUS is half the number that has to clear the floor.
# The record's own case (section_radius 6.0 on wall 4) lands EXACTLY on the
# floor and so passes either way — it cannot demonstrate the doubling. This one
# can: 5 read as a diameter is under the 6.0 floor and would fire falsely.
check("section_radius 5 on a 4 mm wall is silent (it is a Ø10 rod)",
      design_checks._member_findings(
          member(5.0, name="section_radius", wall=4)) == [])
check("...and firing here is what the doubling prevents",
      design_checks._member_findings(
          member(5.0, name="section_dia", wall=4)) != [])

# The stiffener exception, which runs the opposite way: a rib is deliberately
# 40-60% of the wall it braces, because a rib as thick as its wall sinks the
# surface. Reporting one as starved reports a fault in correct work.
# `rib_section` is the case that makes the exclusion load-bearing: `section`
# alone is enough to name a member (the record carries `section_dia` with no
# noun at all), so without the stiffener test a correctly-thin rib fires.
for stiffener in ("rib_thickness", "fin_thickness", "gusset_thickness",
                  "web_thickness", "rib_section", "web_section",
                  "handle_rib_thickness"):
    check(f"{stiffener} at 40% of wall is silent",
          design_checks._member_findings(
              member(1.6, name=stiffener, wall=4)) == [])

# An opening is not a section. On the motivating plan `handle_span` and
# `handle_depth` are the two dimensions of the OPENING, sized by HUMAN_FACTORS
# under a different rule and already checked by _parameter_findings.
for opening in ("handle_span", "handle_depth", "handle_width"):
    check(f"{opening} is not read as a cross-section",
          design_checks._member_findings(
              member(9.0, extra=((opening, 2.0),))) == [])

# A diameter that is not a member's. These are the ordinary contents of any
# vessel plan's parameter table and none of them is a piece of solid.
for other in ("body_dia", "foot_dia", "neck_dia", "hole_dia", "bore_dia",
              "rim_dia", "inner_dia"):
    check(f"{other} is not read as a member",
          design_checks._member_findings(
              member(9.0, extra=((other, 2.0),))) == [])

# Tokens, never substrings: `post` is inside `position` and `rod` inside
# `product`, and these are names written by a model rather than a fixed list.
for innocent in ("position_dia", "product_thickness", "warm_dia"):
    check(f"{innocent} does not match a member noun by substring",
          design_checks._member_findings(
              member(9.0, extra=((innocent, 1.0),))) == [])

# --- the absolute floor, when the plan states no wall ------------------------
# PROCESS_RULES' own ladder: 0.8 is what will merely print, 3 is what takes a
# load. A member IS the structural case, so it gets the structural number.
check("Ø2 leg with no wall stated blocks on the absolute floor",
      blocking(design_checks._member_findings(
          member(2.0, name="leg_dia", wall=None))) == ["D8"])
check("Ø4 leg with no wall stated is silent",
      design_checks._member_findings(
          member(4.0, name="leg_dia", wall=None)) == [])

# The rule is general — it is not a rule about handles. These are the members
# the knowledge names, and every one of them carries a load.
for noun in ("hook", "pull", "lug", "arm", "leg", "stem", "spoke", "prong",
             "strut", "post", "rod", "spout"):
    check(f"a starved {noun} blocks too",
          blocking(design_checks._member_findings(
              member(2.0, name=f"{noun}_dia", wall=None))) == ["D8"])

# --- the call site, which every function-level check above passes without ----
# The miss this file records for the settled-row chip at _settle and
# format_history at run_builder: assert the entry point, not the helper.
check("check_plan itself blocks the starved member",
      "D8" in blocking(check_plan(member(3.0))))
check("check_plan is silent on the sound one",
      "D8" not in blocking(check_plan(member(9.0))))

# --- the knowledge the reviewer reasons from --------------------------------
# The run that produced the defect had a gate with no ATTACHMENT in its rubric.
# It reasoned about the join from scratch, got the lever backwards, and wrote
# the defect into its own issue list.
from agents.design_knowledge import (DESIGN_KNOWLEDGE, DESIGN_REVIEW_RUBRIC,
                                     MEMBER_STRENGTH)
check("the planner is told a member has a minimum section",
      MEMBER_STRENGTH in DESIGN_KNOWLEDGE)
check("the REVIEWER is told it too — it is the stage that got this wrong",
      MEMBER_STRENGTH in DESIGN_REVIEW_RUBRIC)
check("the knowledge names the embed as the lever",
      "SECTION AND EMBED ARE INDEPENDENT" in MEMBER_STRENGTH)
check("the knowledge carries the stiffener exception",
      "STIFFENER" in MEMBER_STRENGTH)


# ═════════════════════════════════════════════════════════════════════════════
section("a mating clearance that is not a fit")
# Everything else in this file sizes ONE solid. A clearance is the first
# dimension here that is about two pieces going together, and a declared zero
# is invisible to every other check: both parts come out exactly the shape
# they were asked to be, and they weld on the print bed.
#
# THE CHECK SPEAKS IN ONE DIRECTION ONLY, and these cases are what that buys.
def fit(name, value):
    return plan(params=[("body_dia", 85), ("wall", 3.5), (name, value)])


check("a zero clearance is reported",
      "D8" in advisory(check_plan(fit("pin_clearance", 0))))
check("  ...and so is one below what the process resolves",
      "D8" in advisory(check_plan(fit("socket_clearance", 0.02))))
check("a real slip fit is silent",
      "D8" not in advisory(check_plan(fit("pin_clearance", 0.2))))
check("  ...and so is a press fit at the bottom of the ladder",
      "D8" not in advisory(check_plan(fit("dowel_clearance", 0.1))))
# THE TRAP THIS CHECK IS MOST LIKELY TO FALL INTO, and the reason for
# `_FIT_NOT`: HUMAN_FACTORS sizes a finger gap at >= 25 mm and ASSEMBLY_FIT
# sizes a fit at 0.2, two orders of magnitude apart under the same word. A
# check that read one as the other would report a correct handle.
check("a FINGER clearance is not a fit, and is left alone",
      "D8" not in advisory(check_plan(fit("handle_clearance", 30))))
check("  ...even when it is small enough to look like one",
      "D8" not in advisory(check_plan(fit("finger_clearance", 0.0))))
# The other end has no unambiguous reading, so nothing is said about it. A
# sloppy fit is a judgement; a zero gap is arithmetic.
check("a loose fit is NOT reported — the check is one-sided on purpose",
      "D8" not in advisory(check_plan(fit("pin_clearance", 5.0))))
check("a parameter that is not a clearance at all is untouched",
      "D8" not in advisory(check_plan(fit("wall_thickness", 0.0))))
check("it never blocks — no logged run has ever built an assembly",
      "D8" not in blocking(check_plan(fit("pin_clearance", 0))))


# ═════════════════════════════════════════════════════════════════════════════
section("an assembly the plan describes and the build did not make")
# The defect with no other witness in this file. A lid that cannot open and a
# lid that can are the same bodies in the same places: bounding box, volume,
# fill, genus, footprint and envelope all read identically. What separates
# them is whether the pieces are separate pieces, which only the component
# list says.
ASM_STEPS = ["1. [user_parameters] the numbers",
             "2. [extrude_rectangle] the box",
             "3. [extrude_rectangle] the lid",
             "4. [make_component] the box becomes a part",
             "5. [make_component] the lid becomes a part",
             "6. [joint] hinge the lid to the box"]


def asm_state(components=None, joints=None, has_key=True):
    body = {"name": "Box", "volume_cm3": 24.0, "bbox_fill": 0.9,
            "bounding_box_mm": {"min": [0, 0, 0], "max": [60, 40, 10]}}
    state = {"bodies": [body]}
    if has_key:
        state["components"] = components or []
        state["joints"] = joints or []
    return state


ASM_PLAN = plan(steps=ASM_STEPS)
GOOD_PARTS = [{"component_name": "BoxUnit", "body_count": 1, "is_grounded": True},
              {"component_name": "LidUnit", "body_count": 1, "is_grounded": False}]
GOOD_JOINTS = [{"name": "LidHinge", "motion": "revolute",
                "occurrence_one": "BoxUnit", "occurrence_two": "LidUnit"}]

#: The assembly check's own sentences. Matched on these rather than on the
#: word "part", which turns up in half the findings in this module — a filter
#: that loose reported `bbox_fill` prose as an assembly defect and made the
#: silence cases unfalsifiable.
_ASM_MARKS = ("one undivided lump", "nothing says how these parts move",
              "hold no geometry", "floats: nothing fixes",
              "is SUPPRESSED")


def _is_asm(finding):
    return any(mark in finding.text for mark in _ASM_MARKS)


def asm_only(findings):
    return [f.text[:60] for f in findings if _is_asm(f)]


check("a plan that builds parts, against a design with none, is reported",
      "D9" in advisory(check_geometry(ASM_PLAN, asm_state())))
check("  ...naming the lump rather than a measurement",
      any("undivided lump" in f.text
          for f in check_geometry(ASM_PLAN, asm_state()) if not f.blocking))
check("a plan that states a joint and built none is reported",
      any("nothing says how these parts move" in f.text
          for f in check_geometry(ASM_PLAN, asm_state(GOOD_PARTS, []))))
check("a part that holds no geometry is reported",
      any("hold no geometry" in f.text for f in check_geometry(
          ASM_PLAN, asm_state([{"component_name": "LidUnit", "body_count": 0}]
                              + GOOD_PARTS, GOOD_JOINTS))))
# NAMED THE WAY THE STATE TEXT NAMES IT. The finding read `component_name`
# while format_state_for_prompt prints the OCCURRENCE, so it said "LidUnit"
# about a line reading "LidUnit:2" — and a component instanced twice has one
# empty instance the component name cannot point at. The fixture above sets
# no `name` at all, so it passes whichever field is read and cannot see this.
_TWO_INSTANCES = [{"name": "LidUnit:1", "component_name": "LidUnit",
                   "body_count": 1, "is_grounded": True},
                  {"name": "LidUnit:2", "component_name": "LidUnit",
                   "body_count": 0, "is_grounded": False}]
_empty_text = " ".join(f.text for f in check_geometry(
    ASM_PLAN, asm_state(_TWO_INSTANCES, GOOD_JOINTS)) if "hold no geometry" in f.text)
check("  ...by the occurrence the state prints, not by its component",
      "LidUnit:2" in _empty_text, _empty_text[:120])
check("  ...so the instance that is fine is not named",
      "LidUnit:1" not in _empty_text, _empty_text[:120])
check("an assembly with nothing grounded is reported",
      any("floats" in f.text for f in check_geometry(
          ASM_PLAN,
          asm_state([{**c, "is_grounded": False} for c in GOOD_PARTS],
                    GOOD_JOINTS))))
# A SUPPRESSED JOINT COUNTS AS A JOINT to every test above it: the design
# holds one, so the "built none" branch is silent, and the mechanism is
# frozen. The add-in has exported `is_suppressed` since assemblies landed
# and nothing read it — the `top_opening_mm2` shape on the one field that
# decides whether an assembly is an assembly.
check("an assembly whose only joint is suppressed is reported",
      any("is SUPPRESSED" in f.text for f in check_geometry(
          ASM_PLAN, asm_state(GOOD_PARTS,
                              [{**GOOD_JOINTS[0], "is_suppressed": True}]))))
check("  ...naming the joint, since a design may hold several",
      any("LidHinge" in f.text and "SUPPRESSED" in f.text
          for f in check_geometry(
              ASM_PLAN, asm_state(GOOD_PARTS,
                                  [{**GOOD_JOINTS[0], "is_suppressed": True}]))))
# THE FALSE-POSITIVE DIRECTION, which is the one that matters. A mechanism
# may legitimately carry a switched-off joint beside working ones — an
# alternate constraint, a joint kept for a variant — and reporting that is a
# fault found in an assembly that moves perfectly well.
check("one suppressed joint beside a live one is NOT reported",
      not any("SUPPRESSED" in f.text for f in check_geometry(
          ASM_PLAN, asm_state(GOOD_PARTS, [
              {**GOOD_JOINTS[0], "is_suppressed": True},
              {"name": "SlideRail", "motion": "slider",
               "occurrence_one": "BoxUnit", "occurrence_two": "LidUnit"}]))))
# NONE IS NOT TRUE. An add-in that cannot report suppression sends the field
# absent or None, and reading either as "suppressed" would report every
# assembly built through an older bridge as frozen — a warning about nothing,
# which is the D0 distinction this file keeps.
for _missing in ({}, {"is_suppressed": None}):
    check("a joint that cannot say whether it is suppressed is silent",
          not any("SUPPRESSED" in f.text for f in check_geometry(
              ASM_PLAN, asm_state(GOOD_PARTS,
                                  [{**GOOD_JOINTS[0], **_missing}]))),
          str(_missing))

# TWO PARTS AT THE SAME ORIGIN IS WHAT A CORRECT BUILD LOOKS LIKE HERE, and
# the add-in's own comment used to call it "the signature of an assembly that
# was created and never positioned". It is backwards for this system: eleven
# catalog actions place their geometry by a z coordinate, and
# `make_component`'s offset call is guarded by `dx or dy or dz` because
# Fusion's parametric mode can refuse it — so the ordinary path files parts
# already in the right place and leaves every occurrence at the identity.
# A check on that signature reports a fault in every correct assembly this
# system can make, which is the failure this module guards hardest against.
check("every part sitting at the origin is NOT a defect",
      not asm_only(check_geometry(ASM_PLAN, asm_state(
          [{**c, "origin_mm": [0.0, 0.0, 0.0]} for c in GOOD_PARTS],
          GOOD_JOINTS))),
      "the geometry is placed by the body-makers, not by the occurrence "
      "transform — see _component_info's comment")

check("a correctly built assembly is SILENT",
      not asm_only(check_geometry(ASM_PLAN, asm_state(GOOD_PARTS, GOOD_JOINTS))),
      str(asm_only(check_geometry(ASM_PLAN, asm_state(GOOD_PARTS, GOOD_JOINTS)))))
# SCOPED TO THE MARKERS, for `_action_findings`' reason. Every plan in the
# logged record predates assemblies, and a check triggered on the WORDS would
# be reading intent out of vocabulary hundreds of single-part plans use — with
# no way to measure the false-positive rate, since the record holds no
# assembly to measure against.
check("a single-part plan is never asked about parts",
      not asm_only(check_geometry(plan(), asm_state())))
check("  ...even one whose prose is full of hinges and lids",
      not asm_only(check_geometry(
          plan(steps=["1. revolve the body", "2. add the hinged lid detail",
                      "3. the two parts of the form meet at the waist"]),
          asm_state())))
# `components` ABSENT is an older add-in and is not the same claim as
# `components: []`. Reading "could not tell" as "there are none" is what turns
# a check into a false alarm on a build that is fine.
check("a state from an add-in that cannot report parts stays silent",
      not asm_only(check_geometry(ASM_PLAN, asm_state(has_key=False))))
# THE CASE THAT MAKES THE SCOPING GUARD FALSIFIABLE. Every silence check above
# passes with the marker scoping deleted outright, because a plan with no
# markers and a state with no components reaches the same silence either way.
# What separates them is a plan that never asked for an assembly meeting a
# state that HAS one — leftovers in the document, or a part the plan does not
# describe. Without the guard the grounded and empty-part checks both fire and
# report a defect against a plan that never mentioned parts.
check("a plan that never asked for parts is silent about the ones there are",
      not asm_only(check_geometry(
          plan(), asm_state([{"component_name": "Stray", "body_count": 0,
                              "is_grounded": False},
                             {"component_name": "Other", "body_count": 1,
                              "is_grounded": False}], []))),
      "a plan with no [make_component] marker is not making an assembly, so "
      "the components in the document are not its to answer for")
# EVERY state that produces an assembly finding, not just the first one. With
# only the no-components case here, making the grounded finding blocking was a
# mutation the suite MISSED — that branch never ran. A tier check has to walk
# every branch that can speak.
_ASM_CASES = [
    asm_state(),                                              # no parts at all
    asm_state(GOOD_PARTS, []),                                # no joint
    asm_state([{"component_name": "LidUnit", "body_count": 0}] + GOOD_PARTS,
              GOOD_JOINTS),                                   # an empty part
    asm_state([{**c, "is_grounded": False} for c in GOOD_PARTS],
              GOOD_JOINTS),                                   # nothing grounded
    asm_state(GOOD_PARTS, [{**GOOD_JOINTS[0], "is_suppressed": True}]),
]                                                             # frozen joint
check("nothing here blocks — the tier is for defects with a run behind them",
      not [f for case in _ASM_CASES
           for f in check_geometry(ASM_PLAN, case)
           if f.blocking and _is_asm(f)],
      "no logged run has ever built an assembly, so a blocking finding here "
      "would spend a replan on a hypothesis")
check("  ...and every one of those cases really does produce a finding",
      all(asm_only(check_geometry(ASM_PLAN, case)) for case in _ASM_CASES),
      "a tier check over cases that say nothing asserts nothing")
# THE CALL SITE, which every check above would pass without. `_assembly_findings`
# could be deleted from `check_geometry` outright and the function-level cases
# would all still hold — the miss this project records for the settled-row chip
# at `_settle` and `format_history` at `run_builder`.
check("check_geometry actually CALLS it",
      any("undivided lump" in f.text
          for f in check_geometry(ASM_PLAN, asm_state())),
      "every case above passes with the call site removed")


# ═════════════════════════════════════════════════════════════════════════════
section("filing a part is a one-way door for every other action")
# 15 of the catalog's actions find their body with `root.bRepBodies`, and
# make_component moves it out — so a plan that files a part and THEN fillets,
# shells or cuts one of its bodies has written a step that cannot run. The
# error is `no body named X`, which is false and reads as "never built", so
# the recovery a builder reaches for is to build it again and leave a
# duplicate beside the original.
def order(*steps):
    return plan(steps=list(steps))


BUILD = "1. [extrude_rectangle] build the box 'Base'"
FILE_ = "2. [make_component] file 'Base' into the part BaseUnit"
EDIT = "3. [fillet_edges] round the top edges of 'Base' R2"

check("a step that edits a body already filed is reported",
      "D9" in blocking(check_plan(order(BUILD, FILE_, EDIT))))
check("  ...naming both steps, so the fix is obvious",
      any("step 3" in f.text and "step 2" in f.text
          for f in check_plan(order(BUILD, FILE_, EDIT))),
      str([f.text[:80] for f in check_plan(order(BUILD, FILE_, EDIT))]))
check("  ...and warning against building the body again",
      any("no body named" in f.text and "never having" in f.text
          for f in check_plan(order(BUILD, FILE_, EDIT))))
# The correct order is SILENT — this is the ordinary way to write the plan,
# and reporting it would be a fault raised against correct work.
check("editing BEFORE filing is silent",
      not [f for f in check_plan(order(BUILD, EDIT, FILE_))
           if "already filed" in f.text])
check("  ...and so is a plan that unfiles the part first",
      not [f for f in check_plan(order(
          BUILD, FILE_, "3. [unfile_component] dissolve BaseUnit",
          "4. [fillet_edges] round 'Base' R2")) if "already filed" in f.text])
check("a plan with no markers is never asked about filing order",
      not [f for f in check_plan(order("1. build the box", "2. fillet it"))
           if "already filed" in f.text])
check("a single-part plan is untouched by it",
      not [f for f in check_plan(plan()) if "already filed" in f.text])
# TWO BRANCHES, TWO TIERS. The NAMED branch blocks: the plan itself says which
# body and which step filed it, so there is no inference to be wrong about, and
# `unfile_component` clears the record wholesale. Promoted 2026-09-12 on the
# condition the docstring used to state — "no logged run has ever built an
# assembly" stopped being true, and 20260912_133121 built a plan this check had
# already diagnosed as unbuildable at step 10. Replayed over 125 logged plans:
# 16 blocking findings in 4 runs, every one a step that cannot run.
check("naming a filed body BLOCKS — the claim has no inference in it",
      "D9" in blocking(check_plan(order(BUILD, FILE_, EDIT))))
# And blocking cannot dead-end a build: at MAX_DESIGN_REVISIONS the gate falls
# through with the findings handed to the builder, so the worst case is the
# rounds it already spends.

# THE QUOTED-NAME RULE IS BLIND TO "the body and lid". 20260910_151335's second
# plan filed all three parts at steps 18-20, then cut a pocket "on the bottom
# face of the body" and filleted "the body and lid" at 24-25, and this check
# returned nothing. Replayed over the record's 85 plans, the extension fires on
# that run's two assembly plans only — three real steps, nothing else.
_NO_NAME = "names no body that is still in the root"
_blind = check_plan(order(
    BUILD, FILE_,
    "3. [cut_pocket] cut a pocket on the bottom face of the body",
    "4. [fillet_edges] fillet all external vertical edges of the body and lid"))
check("geometry after filing that quotes no body is reported too",
      len([f for f in _blind if _NO_NAME in f.text]) == 2,
      str([f.text[:70] for f in _blind if f.code == "D9"]))
# The INFERRED branch stays ADVISORY, and this is the case that decides it:
# it reasons from an ABSENCE, and that inference has a measured false positive —
# 20260911_131053's step 8 cuts a pocket in 'LipBlank', which IS still in the
# root, and names it without quotes. 7 findings over 3 runs, 1 of them wrong.
check("  ...but only ADVISORY: an absence is not evidence",
      all(not f.blocking for f in _blind if _NO_NAME in f.text))
# THE REAL FALSE POSITIVE, from the record, as its own case: a step working on a
# body that was never filed, named without quotes, after filing has begun. It
# must not block, or a correct plan is refused.
_REAL_FP = check_plan(order(
    BUILD, FILE_,
    "3. [extrude_rectangle] build the lip blank LipBlank",
    "4. [cut_pocket] cut a rectangular pocket in the top face of LipBlank"))
check("the record's own false positive is never blocking",
      not [f for f in _REAL_FP if f.blocking and f.code == "D9"],
      str([f.text[:80] for f in _REAL_FP if f.blocking]))
# The joint_limit step quotes NOTHING, the way 20260910_151335's own step 23
# did ("Limit the revolute joint to ... 110°"). Quoting a joint name here made
# this case pass on the unfiled-name exemption instead of the guard it exists
# for — joint_limit carries a name slot, so it is root-scoped by the rule the
# check starts from — and the mutation putting it back in scope was MISSED.
_tail = check_plan(order(
    BUILD, "2. [fillet_edges] round 'Base' R2", FILE_,
    "3. [joint] revolute joint between 'BaseUnit' and 'LidUnit' along X",
    "4. [joint_limit] limit the revolute joint to 0-110 deg"))
check("a correct assembly tail — file, joint, joint_limit — stays silent",
      not [f for f in _tail if _NO_NAME in f.text],
      str([f.text[:70] for f in _tail if _NO_NAME in f.text]))
check("  ...so is a step quoting a body nothing filed",
      not [f for f in check_plan(order(
          BUILD, FILE_, "3. [fillet_edges] round 'Lid' R1"))
           if _NO_NAME in f.text])
check("  ...and an unquoted edit after the part is unfiled again",
      not [f for f in check_plan(order(
          BUILD, FILE_, "3. [unfile_component] dissolve BaseUnit",
          "4. [fillet_edges] round the top edges R2")) if _NO_NAME in f.text])

# A COMBINE THAT NAMES ITS RESULT MAKES THAT BODY. 20260910_181603's first plan
# wrote "[combine] Join 'LidKnuckle' into 'Lid' → body 'LidWithKnuckle'" and
# nothing used the result afterwards; _body_order_findings reported the RESULT
# as a body no step makes, which is backwards — the gate's reviewer read the
# same line correctly, as a result left dangling.
_MAKE_LID = ["1. [extrude_rectangle] the lid slab -> body 'Lid'",
             "2. [rod] the lid knuckle -> body 'LidKnuckle'"]
_NOBODY = "no other step in this plan mentions one by that name"
for _join in ("3. [combine] Join 'LidKnuckle' into 'Lid' → body 'LidWithKnuckle'.",
              "3. [combine] join 'LidKnuckle' into 'Lid' as 'Hinged'"):
    _res = check_plan(plan(steps=_MAKE_LID + [_join]))
    check(f"a combine's own RESULT is not a body no step makes: {_join[14:60]!r}",
          not [f for f in _res if _NOBODY in f.text],
          str([f.text[:90] for f in _res if _NOBODY in f.text]))
# ...and a result named after a DESCRIPTION is one too. 20260820_170655 wrote
# "[shell_body] Shell 'Outer' ... -> hollow bottle 'Bottle'" in both of its
# plans, and a pattern that allowed only determiners between the arrow and the
# name reported 'Bottle' as a body no step makes — the only two firings in the
# record besides run 20260910_151335's real phantom knuckles.
check("  ...nor is a result named after a description — the record's 'Bottle'",
      not [f for f in check_plan(plan(steps=[
          "1. [revolve_profile] the body -> body 'Outer'",
          "2. [shell_body] Shell 'Outer' removing the top face -> hollow "
          "bottle 'Bottle'."])) if _NOBODY in f.text])

# A JOINT CONNECTS COMPONENTS, SO IT CANNOT COME BEFORE THE PARTS ARE FILED.
# 20260910_181603's second plan jointed at steps 10-11 and filed at 14-15, and
# the gate's arithmetic returned nothing. Driven through check_plan, so the
# call site is part of what is tested.
_EARLY = "before any part is filed"
_jo = check_plan(plan(steps=_MAKE_LID + [
    "3. [joint] rigid joint between 'HingePin' and 'Base'",
    "4. [joint] revolute joint between 'Lid' and 'Base' along X",
    "5. [make_component] file 'Base' as component 'BasePart'",
    "6. [make_component] file 'Lid' as component 'LidPart'"]))
check("a [joint] step before any part is filed is reported, once per step",
      len([f for f in _jo if _EARLY in f.text]) == 2,
      str([f.text[:80] for f in _jo if f.code == "D9"]))
check("  ...advisory, like every assembly check",
      all(not f.blocking for f in _jo if _EARLY in f.text))
check("  ...and a [joint_limit] before filing is reported too",
      any(_EARLY in f.text and "[joint_limit]" in f.text for f in check_plan(
          plan(steps=_MAKE_LID + ["3. [joint_limit] limit the hinge to 110 deg",
                                  "4. [make_component] file 'Lid' as 'LidPart'"]))))
check("  ...while file, joint, joint_limit in that order is silent",
      not [f for f in check_plan(plan(steps=_MAKE_LID + [
          "3. [make_component] file 'Lid' as component 'LidPart'",
          "4. [joint] revolute joint between 'LidPart' and 'BasePart'",
          "5. [joint_limit] limit the revolute joint to 0-110 deg"]))
           if _EARLY in f.text])

check("  ...while a body no step makes, read by a step, still is",
      any("'Ghost'" in f.text and _NOBODY in f.text for f in check_plan(plan(
          steps=_MAKE_LID + ["3. [fillet_edges] round 'Ghost' R2"]))))
# The action list is DERIVED from the catalog rather than written out here, so
# an action added later is covered the day it lands and one renamed cannot
# leave a stale name behind.
import fusion_actions as _fa_order  # noqa: E402
_scoped = design_checks._root_scoped_actions()
check("the root-scoped list is derived from the catalog",
      "fillet_edges" in _scoped and "shell_body" in _scoped
      and "cut_pocket" in _scoped, str(sorted(_scoped))[:120])
check("  ...and the assembly actions are excluded from it",
      not ({"make_component", "unfile_component", "joint"} & _scoped),
      "these three are the ones that legitimately act on a filed part")
check("  ...and every id in it is a real action",
      not (_scoped - set(_fa_order.ids())))

from agents.design_knowledge import ASSEMBLY_FIT
check("the planner is told what a part and a joint are",
      ASSEMBLY_FIT in DESIGN_KNOWLEDGE)
check("the REVIEWER is told too — it judges whether the design works",
      ASSEMBLY_FIT in DESIGN_REVIEW_RUBRIC)
check("the knowledge gives the clearance ladder the check cites",
      "0.20 mm   slip fit" in ASSEMBLY_FIT)
check("  ...and says a clearance is per side, never a diameter",
      "PER SIDE" in ASSEMBLY_FIT)
check("  ...and that exactly one part is grounded",
      "grounded" in ASSEMBLY_FIT)


# ═════════════════════════════════════════════════════════════════════════════
section("sketches left open in the document")
# The state has carried `sketches` since the export was written and nothing
# has ever read them, so a build whose profile attempts were piling up open
# said nothing anywhere.


def _debris(sketches, bodies=None):
    state = {"bodies": bodies if bodies is not None
             else [{"name": "B", "volume_cm3": 10}],
             "sketches": sketches}
    return design_checks._sketch_debris_findings(state)


_STRAY = [{"name": "S1", "profile_count": 0, "open_ends": 2},
          {"name": "S2", "profile_count": 0, "open_ends": 1}]
_found = _debris(_STRAY + [{"name": "Good", "profile_count": 1,
                            "open_ends": 0}])
check("two abandoned sketches are reported", len(_found) == 1, str(_found))
check("  ...naming them", "S1" in _found[0].text and "S2" in _found[0].text,
      _found[0].text[:160])
check("  ...and never the one that closed",
      "Good" not in _found[0].text, _found[0].text[:200])
check("  ...as ADVISORY — no logged run has been measured for this",
      not _found[0].blocking)
check("  ...under D0, which is not a verdict on the part's form",
      _found[0].code == "D0", _found[0].code)
check("  ...saying the part beside them is not what is at fault",
      "not a fault in the part" in _found[0].text, _found[0].text[:300])
check("  ...and naming the helpers that cannot leave a loop open",
      "arc_poly()" in _found[0].text, _found[0].text[-200:])

# ONE is the sketch the builder may be part way through: check_geometry runs
# MID-BUILD as well as after it, and reporting the step in hand is a fault
# found in work that is going fine.
check("one open sketch is the step in hand, not debris",
      _debris(_STRAY[:1]) == [], str(_debris(_STRAY[:1])))
# A sketch with a profile is doing its job whatever else it carries: a closed
# circle beside an open sweep path is exactly that.
check("a sketch that HAS a profile is never debris, loose ends or not",
      _debris([{"name": "A", "profile_count": 1, "open_ends": 2},
               {"name": "B", "profile_count": 2, "open_ends": 4}]) == [])
# And the deliberately open path with no profile asked of it: two of them is
# the shape this check reports, which is the honest limit of it — it cannot
# see what a sketch was FOR. Stated here so the limit is on the record.
check("a sketch with no profile and no loose ends is not reported",
      _debris([{"name": "A", "profile_count": 0, "open_ends": 0},
               {"name": "B", "profile_count": 0, "open_ends": 0}]) == [])

# SILENT WITHOUT open_ends. An add-in predating the field reports no sketch as
# open; reading that as "nothing is wrong" claims a measurement never made.
check("an older add-in's state says nothing either way",
      _debris([{"name": "S1", "profile_count": 0},
               {"name": "S2", "profile_count": 0}]) == [])
check("  ...and one sketch carrying the field is enough to speak",
      len(_debris([{"name": "S1", "profile_count": 0, "open_ends": 2},
                   {"name": "S2", "profile_count": 0, "open_ends": 2},
                   {"name": "S3", "profile_count": 0}])) == 1)
check("no sketches at all is silence, not a clean bill", _debris([]) == [])

# THE CALL SITE, which every check above passes without: the same miss this
# file records for the settled-row chip at `_settle`.
_wired = check_geometry(plan(), {"bodies": [{"name": "B", "volume_cm3": 10}],
                                 "sketches": _STRAY})
check("check_geometry actually runs it",
      any("loose ends" in f.text for f in _wired),
      str([f.text[:60] for f in _wired]))
check("  ...and it is not blocking there either",
      not [f for f in _wired if f.blocking and "loose ends" in f.text])


section("D2 built — a form that was meant to flow and came out stacked")
# The defect no other number in this system can see. A shoulder that flows into
# a neck and one that meets it in a hard ring have the SAME face count, the
# same edge count, the same bounding box, the same bbox_fill and the same
# genus — so a plan that stated a blend and got a sharp step passed every
# measured check there was, and the only reader who could have caught it is a
# vision review this project has reached twice in its whole logged history.
BLENDED = plan(steps=["1. parameters",
                      "2. [revolve_outline] revolve the contour, corner_r_mm 6 "
                      "so the shoulder blends into the neck",
                      "3. shell it, top face removed",
                      "4. fillet the rim R2 and chamfer the base"])
def _crease(findings):
    """This finding, by its own words.

    Scoped to the text rather than to the code, because D2 is a whole rubric
    entry: `_articulation_findings` also files an advisory D2, and on a bare
    primitive it legitimately fires — so a case written as "no D2 here" passes
    or fails on a check that is not the one under test.
    """
    return [f for f in findings if "tangent edges" in f.text]


_creased = check_geometry(BLENDED, state({"face_count": 9, "tangent_edges": 0}))
check("a blended form with no tangent edge anywhere is reported",
      len(_crease(_creased)) == 1 and _crease(_creased)[0].code == "D2",
      str([f"{f.code}{'!' if f.blocking else ''}: {f.text[:40]}"
           for f in _creased]))
_d2 = " ".join(f.text for f in _creased if f.code == "D2")
check("  ...saying every junction on it is a crease", "hard crease" in _d2, _d2)
check("  ...and naming the lever, which is the profile and not a fillet pass",
      "corner_r_mm" in _d2, _d2)
# ADVISORY, and by this file's tiering rule it has to be: no logged run has
# ever built a blended silhouette, because until revolve_outline grew corner
# radii nothing could.
check("  ...and it does not block a build on a defect with no run behind it",
      not [f for f in _crease(_creased) if f.blocking],
      str([f.text[:50] for f in _crease(_creased) if f.blocking]))

# ── the false-positive half, which is the half that matters ─────────────────
check("the same plan with its blends BUILT is silent",
      not _crease(check_geometry(
          BLENDED, state({"face_count": 9, "tangent_edges": 4}))))
# A BARE PRIMITIVE HAS NOTHING TO BLEND. These checks are read MID-BUILD, and a
# base solid at step 2 is supposed to be three faces with no blend on it — the
# gate `_articulation_findings` already draws, for the same reason.
check("a base solid the blend step has not reached yet is silent",
      not _crease(check_geometry(
          BLENDED, state({"face_count": 3, "tangent_edges": 0}))))
# THE LOGGED PHRASE. Three vessel plans said "the taper runs unbroken from rim
# to foot", which means the taper is not INTERRUPTED and says nothing about the
# rim being tangent to the top face. A straight frustum has no tangent edge
# anywhere on it and is exactly right, so reading either "unbroken" or "taper"
# as a promise of tangency would report a fault in every one of them.
for _phrase in ("the taper runs unbroken from rim to foot",
                "one revolved taper from rim to foot",
                "tapering to a narrow foot, flaring at the rim"):
    check(f"a plan whose only claim is {_phrase[:32]!r}... is silent",
          not _crease(check_geometry(
              plan(key_move=_phrase),
              state({"face_count": 9, "tangent_edges": 0}))))
# D0's rule: could-not-measure is not measured-and-creased. An add-in too old
# to export the flag, or a Fusion whose property failed, must not report every
# part built through it as having no blends anywhere.
check("an add-in too old to export it is silent, not a report of a creased part",
      not _crease(check_geometry(BLENDED, state({"face_count": 9}))))
check("  ...and so is a Fusion that could not read it",
      not _crease(check_geometry(
          BLENDED, state({"face_count": 9, "tangent_edges": None}))))

# THE CALL SITE, which every check above passes without — the miss this file
# records for the settled-row chip at `_settle`.
check("check_geometry actually runs it", bool(_crease(_creased)),
      str([f.text[:50] for f in _creased]))


section("a plan reproducing a real object, and what that is allowed to outrank")
# Every mechanism in this file is built to design an ORIGINAL member of a
# family: the proportion bands, the derivations, EARN EVERY FEATURE, ONE
# SIGNATURE. None of it fits "make me a Coca-Cola bottle", which is not a
# design decision at any point — it is a specific artifact whose proportions
# are facts and whose details are numerous on purpose. Asked for that, the
# knowledge argued the planner OUT of the features the request was about.


def _fid(fidelity=None, archetype="vase", envelope=(60, 60, 300)):
    """A plan whose H/Ø is outside its family's band on purpose.

    A Vase is 2.00–2.86 and this is 5.0, so the ratio band BLOCKS unless
    something outranks it. That is the lever under test — the height and
    diameter notes are advisory whatever happens, so a fixture built on those
    would pass with the whole mechanism deleted.
    """
    return plan(archetype=archetype, envelope=envelope,
                **({"fidelity": fidelity} if fidelity is not None else {}))


def _ratio(findings):
    return [f for f in findings if "H/Ø" in f.text]


check("a plan with no fidelity at all is judged exactly as it always was",
      _ratio(check_plan(_fid()))
      and _ratio(check_plan(_fid()))[0].blocking,
      str([f.text[-60:] for f in _ratio(check_plan(_fid()))]))
# DECLARING IT BUYS NOTHING, which is the whole design. A mode a plan could
# simply assert would be a free escape from every proportion rule in the file.
check("declaring `replica` into a run that looked at nothing changes nothing",
      _ratio(check_plan(_fid("replica")))
      and _ratio(check_plan(_fid("replica")))[0].blocking,
      str([f.text[-60:] for f in _ratio(check_plan(_fid("replica")))]))
check("  ...and it is REPORTED as unevidenced rather than passing quietly",
      any(f.code == "D0" and "REPLICA" in f.text
          for f in check_plan(_fid("replica"))),
      str([(f.code, f.text[:50]) for f in check_plan(_fid("replica"))]))
check("  ...as a note, not a block: an unevidenced replica is still buildable",
      not [f for f in check_plan(_fid("replica"))
           if f.blocking and "REPLICA" in f.text])
# EVIDENCE is what outranks the table, and only evidence.
_ev = check_plan(_fid("replica"), evidenced=True)
check("a replica the run holds evidence for softens the band to a note",
      _ratio(_ev) and not _ratio(_ev)[0].blocking,
      str([f.text[-70:] for f in _ratio(_ev)]))
check("  ...saying WHY, so the reader can disagree with the reason",
      _ratio(_ev) and "outranks the family table" in _ratio(_ev)[0].text,
      str([f.text[-70:] for f in _ratio(_ev)]))
check("  ...and the unevidenced note is gone once there is evidence",
      not [f for f in _ev if f.code == "D0" and "REPLICA" in f.text])
# Evidence alone is not the lever either — an ORIGINAL plan in a run with a
# reference photo is still designing from the knowledge, and the bands still
# hold. Without this the check would pass on the evidence flag alone.
check("evidence without the mode changes nothing",
      _ratio(check_plan(_fid("original"), evidenced=True))
      and _ratio(check_plan(_fid("original"), evidenced=True))[0].blocking,
      str([f.text[-60:] for f in _ratio(check_plan(_fid("original"),
                                                   evidenced=True))]))
check("  ...and neither does no mode at all",
      _ratio(check_plan(_fid(), evidenced=True))
      and _ratio(check_plan(_fid(), evidenced=True))[0].blocking)
# A VALUE NOBODY CAN READ blocks, on instruction-following grounds — the
# footing `_signature_findings` stands on. Downstream cannot tell which set of
# rules to judge the plan by, and guessing is how a plan is measured against
# rules nobody chose.
for _bad in ("faithful-ish", "REPLICA-ish", "", 3, ["replica"]):
    _found = [f for f in check_plan(_fid(_bad)) if "fidelity" in f.text]
    check(f"a fidelity of {_bad!r} is refused, naming the two words",
          len(_found) == 1 and _found[0].blocking
          and "original, replica" in _found[0].text,
          str([(f.code, f.blocking, f.text[:60]) for f in _found]))
check("  ...and an unreadable one does not ALSO soften the band it cannot read",
      _ratio(check_plan(_fid("faithful-ish"), evidenced=True))
      and _ratio(check_plan(_fid("faithful-ish"), evidenced=True))[0].blocking)
# Case and whitespace are the planner's, not the protocol's.
for _ok in ("replica", "Replica", "  REPLICA  "):
    check(f"{_ok!r} is read as the mode it plainly is",
          not _ratio(check_plan(_fid(_ok), evidenced=True))[0].blocking
          and not [f for f in check_plan(_fid(_ok)) if "fidelity is" in f.text],
          str([(f.code, f.text[:50]) for f in check_plan(_fid(_ok))]))

section("D2 plan — a feature the SPEC asked for that no step builds")
# `design_checks.py` read exactly two fields of the requirements spec: `part`,
# to resolve the family, and `dimensions_mm`. `features` — the field carrying
# what the user actually asked for beyond its size — was read by NOTHING, so a
# planner could drop a hole the brief named and every measured check here would
# pass the result. The only thing between that and a delivered part was the
# reviewer CLAUDE.md records as having approved 12 of 12 logged plans.
FEAT = design_checks._dropped_requirement_findings


def spec(features, **rest):
    return dict({"part": "Coffee mug", "features": features}, **rest)


# The structured shape requirementsAgent's own worked example emits.
DRAIN = {"type": "drainage hole", "diameter_mm": 5,
         "positions_mm": [[20, 0], [-20, 0]]}
dropped = FEAT(plan(), spec([DRAIN]))
check("a spec feature no step mentions is reported", len(dropped) == 1)
check("  ...as D2 — the part is not the object that was asked for",
      dropped[0].code == "D2")
check("  ...advisory, because the detector's false-positive rate is unmeasured",
      not dropped[0].blocking)
check("  ...quoting the entry, so the planner knows which one",
      "drainage hole" in dropped[0].text)
check("  ...and naming both signals it looked for",
      "drainage" in dropped[0].text and "20" in dropped[0].text)

# EITHER SIGNAL IS ENOUGH TO STAY QUIET, and both halves have to be exercised:
# a check that only ever matched on words would pass every case written with
# matching numbers in it, and the other way round.
check("a step that names the feature silences it",
      FEAT(plan(steps=DEFAULT_STEPS + ["6. drill the drainage holes"]),
           spec([DRAIN])) == [])
check("a step that states its size silences it too",
      FEAT(plan(steps=DEFAULT_STEPS + ["6. two bores 20 mm off the axis"]),
           spec([DRAIN])) == [])
check("  ...and so does a PARAMETER, which is a commitment in its own right",
      FEAT(plan(params=[("drain_dia", 5)]), spec([DRAIN])) == [])
check("a plan that shares neither is what gets reported",
      len(FEAT(plan(), spec([DRAIN]))) == 1)

# THE BAR: an entry is judged only when it both NAMES something and SIZES it.
# That is where the safety comes from — see the docstring. A requirement with no
# number cannot be told apart from one a plan satisfies without saying so.
check("a feature with no size is not judged",
      FEAT(plan(), spec([{"type": "drainage hole"}])) == [])
check("a bare number with no noun is not judged",
      FEAT(plan(), spec([{"diameter_mm": 5}])) == [])
check("an empty features list says nothing", FEAT(plan(), spec([])) == [])
check("no spec at all says nothing", FEAT(plan(), None) == [])
check("a spec whose features are not a list does not raise",
      isinstance(FEAT(plan(), {"features": 42}), list))

# A COUNT IS NOT A DIMENSION, and this is the case that caught it: `count: 2`
# read as a size matched every plan of two or more steps, and the check went
# silent on the very first defect it was pointed at.
COUNTED = {"type": "drainage hole", "diameter_mm": 5, "count": 2}
check("a quantity is not read as a size",
      len(FEAT(plan(), spec([COUNTED]))) == 1)
# And a step's own ordinal is not one either — "1." through "9." otherwise land
# in every plan's numbers before it has said anything at all.
check("a step's own ordinal is not read as a dimension",
      len(FEAT(plan(steps=["1. parameters", "2. revolve", "3. shell",
                           "4. sweep the handle", "5. fillet R2"]),
               spec([{"type": "boss", "height_mm": 5}]))) == 1)

# WORDS COME FROM THE STRING VALUES, never the keys: matching a plan against
# `diameter_mm` is matching it against this system's own schema, and the plan
# would have to have adopted the spec's field names to score.
# The first version of this case asked whether a plan echoing `diameter_mm` and
# `positions_mm` silenced the check, and passed with the mutation in: every word
# in those two keys is in the stoplist already, so it proved nothing. It needs a
# key whose word is NOT stopped and which the plan happens to use.
SPACED = {"type": "drainage hole", "spacing_mm": 40}
check("a plan sharing nothing with the entry is reported",
      len(FEAT(plan(steps=DEFAULT_STEPS + ["6. check the spacing of the ribs"]),
               spec([SPACED]))) == 1)
check("  ...so the spec's own KEY names are not the vocabulary — only its "
      "string values are",
      "spacing" not in design_checks._requirement_signals(SPACED)[0])

# `constraints` WAS TRIED AND IS NOT READ. The first spec this was driven
# against said "must hold at least 350 ml", and EXAMPLE_PLAN — whose step 2
# states 368 ml — was reported for dropping it: 368 is not 350 and the plan
# never writes "hold". Number equality cannot decide an inequality, and a check
# that reports a fault in correct work is the failure this file guards hardest
# against.
check("a constraint is not judged by this method",
      FEAT(plan(), {"part": "Coffee mug",
                    "constraints": ["must hold at least 350 ml"]}) == [])

section("D2 plan — a feature without which the object is not that object")
# PROPORTION_LIBRARY states it outright and, until now, only in prose: "a mug
# has a handle and a flat base". A mug plan with no handle is hollow, upright,
# in proportion, correctly walled and correctly filleted, and every other check
# in this file passes it.
FAM = design_checks._family_feature_findings


def famcheck(p, requirements=None):
    hit = design_checks.resolve_family(
        p["design_intent"].get("archetype"),
        design_checks._spec_part(requirements))
    name, fam = hit if hit else (None, None)
    return FAM(p, requirements, name, fam)


handleless = famcheck(plan(steps=NO_HANDLE_STEPS))
check("a mug plan with no handle step is reported", len(handleless) == 1)
check("  ...as an advisory D2",
      handleless[0].code == "D2" and not handleless[0].blocking)
check("  ...naming the family and the word it looked for",
      "Coffee mug" in handleless[0].text and "handle" in handleless[0].text)
check("the default mug fixture, which HAS a handle step, is silent",
      famcheck(plan()) == [])
check("a parameter is enough — the plan has decided there is one",
      famcheck(plan(steps=NO_HANDLE_STEPS,
                    params=[("handle_span", 66)])) == [])

# THE SYNONYMS ARE WIDE ON PURPOSE. Going quiet costs a finding; firing on a
# plan that builds exactly what it promised costs a correct plan a round.
for word in ("grip", "loop", "ear"):
    check(f"  ...and so is a step calling it a {word!r}",
          famcheck(plan(steps=NO_HANDLE_STEPS + [f"5. sweep the {word}"])) == [])

# THE NEGATION GUARD — the one false positive with a plausible brief behind it.
for why, requirements in (
        ("a handleless mug", {"part": "Handleless coffee mug"}),
        ("a mug with no handle",
         {"part": "Coffee mug", "constraints": ["no handle — it is a beaker"]}),
        ("a mug without a handle",
         {"part": "Coffee mug", "assumptions": ["built without a handle"]}),
):
    check(f"{why} is not reported for lacking one",
          famcheck(plan(steps=NO_HANDLE_STEPS), requirements) == [],
          str(famcheck(plan(steps=NO_HANDLE_STEPS), requirements)))
check("  ...but a plain mug spec does not silence it",
      len(famcheck(plan(steps=NO_HANDLE_STEPS), {"part": "Coffee mug"})) == 1)

# A family with no declared features, and no family at all, are both silent.
check("a bowl has no defining feature in the table, so nothing is claimed",
      famcheck(plan(archetype="Serving bowl", steps=NO_HANDLE_STEPS)) == [])
check("an object with no family entry is never judged",
      famcheck(plan(archetype="A ratchet strap tensioner",
                    steps=NO_HANDLE_STEPS)) == [])
check("a feature-only family reports its feature and claims no size",
      [f.code for f in famcheck(plan(archetype="An L-bracket with a gusset",
                                     envelope=(400, 400, 400),
                                     steps=NO_HANDLE_STEPS))] == ["D2"])
check("  ...and is silent once a step drills the mounting holes",
      famcheck(plan(archetype="An L-bracket with a gusset",
                    envelope=(400, 400, 400),
                    steps=NO_HANDLE_STEPS + ["5. drill the mounting holes"]))
      == [])
# A family that endorses no SHAPE must not silence the checks that judge one.
# `_envelope_findings` used to `return` the moment any family resolved, so
# adding an entry like this switched the accidental-cube note off for that
# object without anything saying so.
_cube = check_plan(plan(archetype="An L-bracket with a gusset",
                        envelope=(60, 60, 62),
                        steps=NO_HANDLE_STEPS + ["5. drill the mounting holes"]))
check("a feature-only family still gets the accidental-cube note",
      any("within 10% of a cube" in f.text for f in _cube),
      str([f.text[:50] for f in _cube]))
check("  ...while a family that DOES state ranges still overrides it",
      not any("within 10% of a cube" in f.text
              for f in check_plan(plan(envelope=(95, 95, 90)))))
check("a phone stand with no slot is reported",
      len(famcheck(plan(archetype="A phone stand", steps=NO_HANDLE_STEPS))) == 1)
check("  ...and one with a cradle is not",
      famcheck(plan(archetype="A phone stand",
                    steps=NO_HANDLE_STEPS + ["5. cut the cradle"])) == [])

# THE FALSE-POSITIVE SWEEP, which is the larger half. The record is gitignored
# and absent from this checkout, so the replay CLAUDE.md asks for could not be
# made; what stands in its place is every corner of every family range in this
# module driven through both new checks with a plan that builds what its family
# requires. Weaker, and it should be read as such.
_sweep = 0
for _name, _fam in FAMILIES.items():
    _dia = _fam.dia or (60, 60)
    _hi = _fam.height or (60, 60)
    for _d in _dia:
        for _h in _hi:
            _needs = " and a ".join(names[0] for names in
                                     getattr(_fam, "features", ()))
            _p = plan(archetype=_name, envelope=(_d, _d, _h),
                      steps=DEFAULT_STEPS
                      + ["6. cut the cradle slot"]
                      + ([f"7. build the {_needs}"] if _needs else []))
            _sweep += 1
            check(f"{_name} at {_d:g} x {_h:g}: no requirement finding",
                  famcheck(_p) == [] and FEAT(_p, {"part": _name}) == [],
                  str(famcheck(_p) + FEAT(_p, {"part": _name})))
check("the sweep actually ran over every family", _sweep == 4 * len(FAMILIES),
      f"{_sweep} corners")

# THE CALL SITES, which every check above passes without — the same miss this
# file records for the settled-row chip at `_settle`.
_via_plan = check_plan(plan(steps=NO_HANDLE_STEPS), spec([DRAIN]))
check("check_plan runs the spec-feature check",
      any("spec lists this feature" in f.text for f in _via_plan),
      str([f.text[:50] for f in _via_plan]))
check("check_plan runs the defining-feature check",
      any("mentions a handle" in f.text for f in _via_plan),
      str([f.text[:50] for f in _via_plan]))
check("  ...and neither blocks a build",
      not [f for f in _via_plan if f.blocking
           and ("spec lists this feature" in f.text
                or "mentions a handle" in f.text)])


# ═══════════════════════════════════════════════════════════════════════════
section("D9 plan — a capacity floor the plan's own interior cannot reach")
# ═══════════════════════════════════════════════════════════════════════════
# `constraints` was the last field of the spec nothing read, and it was TRIED
# and abandoned rather than overlooked. Matching it the way a FEATURE is
# matched reported `EXAMPLE_PLAN` — the artifact this file holds up as correct
# — for dropping "must hold at least 350 ml", because its step 2 states 368,
# 368 is not 350, and the plan never writes the word "hold". The note left
# behind says what would make it possible: read the INEQUALITY, and compare it
# against what the plan DERIVES rather than against the numbers it states.
CON = design_checks._constraint_findings
EXAMPLE = agents.designPlannerAgent.EXAMPLE_PLAN
_ENV = design_checks._envelope(EXAMPLE.get("design_intent"))
_INS = design_checks._interior(EXAMPLE, _ENV)
_CAP = design_checks._capacity_ml(_INS["inner_dia"], _INS["depth"])


def conspec(constraints):
    return {"part": "Coffee mug", "process": "3d_print", "features": [],
            "constraints": constraints, "assumptions": []}


_MUG = agents.design_knowledge.FAMILIES["Coffee mug"]


_KEEP = object()   # `fam=None` is a REAL case here, so None cannot mean
                   # "use the default" — that made the unresolved-family
                   # check silently test the mug instead.


def con(constraints, p=None, fam=_KEEP):
    p = p if p is not None else EXAMPLE
    return CON(p, conspec(constraints),
               design_checks._envelope(p.get("design_intent")),
               _MUG if fam is _KEEP else fam)


check("the worked example really does clear the constraint that broke this",
      _CAP is not None and _CAP >= 350, f"derives {_CAP}")
check("  ...so 'must hold at least 350 ml' is SILENT on it",
      con(["must hold at least 350 ml"]) == [],
      [f.text for f in con(["must hold at least 350 ml"])])

# The other half of the original objection, and the reason a non-comparative
# constraint is skipped rather than judged: ASSEMBLY_FIT puts 0.2 mm of
# clearance per side on a shaft, so the number that SATISFIES the constraint
# is deliberately not the number the constraint states.
check("a constraint with no inequality in it is not judged",
      con(["must fit a 20 mm shaft"]) == [])
check("  ...nor one with no number in it at all",
      con(["symmetric about the long axis"]) == [])
check("a spec with no constraints at all is silent",
      CON(EXAMPLE, {"part": "Coffee mug"}, _ENV, _MUG) == [])

# THE SCOPE IS THE WORK. A first version read LENGTHS too, and every false
# positive it produced came from there — each one a plan that SATISFIES its
# constraint being reported, which is the failure this file guards hardest
# against. Answering them one at a time with a stoplist, a nearest-axis
# tiebreak and a word boundary just moved the next one out of reach, which is
# this file's own verdict arriving again: no stoplist of common nouns is ever
# finished. A millimetre in freeform prose can be the part, a feature, a
# process parameter, a clearance or a defect budget. A millilitre cannot.
_lengths = ["maximum 0.3 mm layer height", "at most 0.4 mm nozzle width",
            "no more than 2 mm of warp across the base",
            "at least 120 mm wide and 90 mm tall",
            "body no more than 100 mm across",
            "the lid must cover 150 mm wide",
            "the drainage hole must be no more than 6 mm across",
            "at most 3 mm of clearance; the part must be no more than 60 mm wide",
            "no more than 60 mm tall", "at least 250 mm tall",
            "wall thickness at least 2 mm"]
check("no length bound is judged at all — including ones that LOOK decidable",
      all(con([c]) == [] for c in _lengths),
      [(c, [f.text for f in con([c])]) for c in _lengths if con([c])])

# And the defect it exists for.
_low = con(["must hold at least 900 ml"])
check("a capacity floor the interior cannot reach is reported",
      len(_low) == 1 and _low[0].code == "D9", [f.text for f in _low])
check("  ...advisory, because no false-positive rate could be measured here",
      _low and not _low[0].blocking,
      "self_correction_logs/ is gitignored, so the detector is unmeasured")
check("  ...naming the constraint's own words back",
      _low and "must hold at least 900 ml" in _low[0].text)
check("  ...and saying the figure is BRIM FULL, which is what makes it a fact",
      _low and "BRIM FULL" in _low[0].text)
check("units are converted, not assumed",
      con(["must hold at least 0.3 litres"]) == []
      and len(con(["must hold at least 2 litres"])) == 1,
      "0.3 l is 300 ml and passes; 2 l is 2000 ml and does not")

# ONE-SIDED, and deliberately. `_capacity_ml` is brim-full for a STRAIGHT
# interior, so any taper takes the real figure below it — the example's own
# step 2 says 368 where the straight interior computes 437.
check("a capacity CEILING is not judged from an upper bound",
      con(["must hold no more than 100 ml"]) == [],
      "a necked vessel that satisfies this computes the same 437")

check("a bound the interior misses by rounding is not reported",
      con([f"must hold at least {_CAP * 1.01:.0f} ml"]) == []
      and len(con([f"must hold at least {_CAP * 1.5:.0f} ml"])) == 1,
      "1% over the derived figure is inside CONSTRAINT_SLACK; 50% is not")

# `over` is a direction word and also lives inside `cover` and `leftover`.
check("a direction word inside another word is not a bound",
      con(["the jug must cover 900 ml of spill"]) == [],
      "without a word boundary this invents a 900 ml minimum")
# A volume quoted about a sub-feature is not the vessel's capacity.
check("a volume about a recess is not the vessel's capacity",
      con(["the lid recess must hold at least 900 ml"]) == [])

# A plan whose interior cannot be derived says nothing rather than guessing.
check("an underivable interior is silent, not a finding",
      CON({"design_intent": {}, "parameters": [], "steps": []},
          conspec(["must hold at least 900 ml"]), None, _MUG) == [])

# The false-positive direction, which is the one that matters.
_quiet = ["food safe", "must be printable without supports",
          "should feel balanced in the hand", "PLA or PETG",
          "must fit in a dishwasher", "no sharp edges"]
check("ordinary constraint prose is silent",
      all(con([c]) == [] for c in _quiet),
      [(c, [f.text for f in con([c])]) for c in _quiet if con([c])])

# THE FAMILY SCOPING, and it is the false positive this section's second
# review pass found. `_capacity_ml` is pi/4 x d^2 x h — a ROUND interior. A
# bin or an enclosure is rectangular and holds about 4/pi more than that, so
# the derived figure is not an upper bound on it at all: a 200x150 bin with a
# 194 mm cavity derives 3159 ml and really holds 5420, and "must hold at least
# 5 litres" was reported against a plan that meets it — with the message
# asserting 3159 was the most any shape could hold, which for a box is false.
check("a rectangular vessel is not judged by a round interior's arithmetic",
      con(["must hold at least 5 litres"],
          fam=agents.design_knowledge.FAMILIES["Bin"]) == [],
      "Bin and Enclosure / box are vessel=True and state no height, which is "
      "the line _cavity_findings already draws for the same reason")
check("  ...nor is a family that is not a vessel at all",
      con(["must hold at least 350 ml"],
          fam=agents.design_knowledge.FAMILIES["Lid"]) == [])
check("  ...and an unresolved family says nothing rather than guessing",
      con(["must hold at least 900 ml"], fam=None) == [])

# A bound is read from what comes BEFORE the number, never after. Scanning
# after it silenced ordinary vessel prose, and a greedy trailing group made
# a discarded mm match swallow the ml clause behind it.
check("a following bound is not swallowed by the one before it",
      len(con(["no more than 60 mm tall, and must hold at least 900 ml"])) == 1,
      "the mm match is discarded and must not take the ml clause with it")
check("  ...and ordinary prose after the number does not silence it",
      all(len(con([c])) == 1 for c in
          ["must hold at least 900 ml without a lid",
           "must hold at least 900 ml and have a drainage hole in the base"]),
      "only what comes BEFORE the number can say what the number is about")
check("a thousands separator is read, not dropped",
      len(con(["must hold at least 1,500 ml"])) == 1,
      "four-digit ml figures are the litre-scale case this exists for")


# THE CALL SITE. Every check above drives `_constraint_findings` directly and
# passes with the call deleted from `check_plan` — the miss CLAUDE.md records
# for the settled-row chip at `_settle` and `format_history` at `run_builder`.
# Confirmed: deleting that one line left this module green.
def via_plan(constraints):
    return [f for f in design_checks.check_plan(EXAMPLE, conspec(constraints))
            if "constrains this part" in f.text]


check("the constraint check is REACHED from check_plan",
      len(via_plan(["must hold at least 900 ml"])) == 1,
      "deleting `findings += _constraint_findings(...)` from check_plan "
      "passes every check above this one")
check("  ...and stays silent there on the constraint that broke the first try",
      via_plan(["must hold at least 350 ml"]) == [])


# ═════════════════════════════════════════════════════════════════════════════
section("a step that works on a body no earlier step ever makes")
# ═════════════════════════════════════════════════════════════════════════════
# THE CHECK THAT ONLY BITES ON A COMPLEX PLAN, which is the whole reason it is
# here. A nine-step mug plan evolves ONE solid and cannot get this wrong. A
# plan that takes a hard form apart the way CONSTRUCTION_STRATEGY asks — the
# void as its own solid, a wedge to subtract, two primitives to union, a lid
# filed as its own part — carries five or six named bodies, and the step that
# fillets 'BracketArm' when every earlier step called it 'Arm' is a step that
# cannot run. Fusion answers `no body named X`, whose obvious reading is that
# the body was never built, so the builder's usual recovery is to build a
# second one beside the original.
#
# Advisory: the claim is certain, but self_correction_logs/ is gitignored and
# absent from a fresh checkout, so no false-positive rate has been measured
# over real plans. Replay it over a record and promote it if it comes back
# silent — the argument `_dropped_requirement_findings` already makes.

def _bodies(steps):
    return design_checks._body_order_findings({"steps": steps})


_missing = _bodies([
    "1. [revolve_profile] Revolve the half-profile Ø60 rim to Ø52 foot over 90 "
    "-> body 'BodyShell'.",
    "2. [extrude_rectangle] Extrude a 40 x 20 plate 6 tall from z=90 -> body 'Arm'.",
    "3. [fillet_edges] Fillet R2 on 'BracketArm'.",
])
check("a body the plan never made is reported", len(_missing) == 1,
      [f.text for f in _missing])
check("  ...naming the step and the body",
      _missing and "step 3" in _missing[0].text
      and "'BracketArm'" in _missing[0].text, _missing[0].text if _missing else "")
check("  ...and advisory, not blocking",
      _missing and not _missing[0].blocking)

# ── false positives: every one of these is a CORRECT plan ────────────────────
check("a plan whose steps carry no markers says nothing at all",
      _bodies(["1. Revolve the half-profile -> body 'MugBody'.",
               "2. Shell 'MugBody', top face removed, wall 3.5."]) == [],
      "scoped to marked steps, the discipline _action_findings already follows")
check("a body introduced UNQUOTED is still introduced",
      _bodies(["1. [revolve_profile] Revolve 360 deg about Z -> body MugBody.",
               "2. [shell_body] Shell 'MugBody', top face removed, wall 3.5."]) == [],
      "a plan writes `-> body MugBody` as often as it quotes it")
check("a body made in an UNMARKED step is introduced too",
      _bodies(["1. Revolve the half-profile 360 deg about Z -> body 'MugBody'.",
               "2. [shell_body] Shell 'MugBody', wall 3.5."]) == [],
      "an unmarked step could have made anything")
check("a rename mid-plan is not a missing body",
      _bodies([
          "1. [revolve_profile] Revolve -> body 'BodyShell'.",
          "2. [extrude_rectangle] Extrude a plate -> body 'Arm'.",
          "3. [combine] Join 'Arm' to 'BodyShell', renaming the result 'Bracket'.",
          "4. [fillet_edges] Fillet R2 on 'Bracket'.",
      ]) == [])
# The FACE case, and it is the one that would have shipped a fault raised
# against correct work: `[face_pocket]` legitimately quotes the face it lands
# on, and 'Front' is capitalised like a body name. `_slot_value_words` reads
# the catalog's own enum choices, so a choice added later is covered.
check("a face the catalog itself names is not read as a body",
      _bodies([
          "1. [extrude_rectangle] Extrude an 80 x 40 plate 12 tall -> body 'Block'.",
          "2. [face_pocket] Cut a 20 x 10 pocket 4 deep into the 'Front' face "
          "of 'Block'.",
      ]) == [],
      "'front' is one of the catalog's own slot values")
check("  ...and the exclusion comes from the catalog, not a list written here",
      "front" in design_checks._slot_value_words()
      and "top" in design_checks._slot_value_words()
      and "MugBody".lower() not in design_checks._slot_value_words())
# emboss_text's quoted token is a LABEL a person reads, ambiguous by
# construction — reading one as a missing body reports a correct plan.
check("an engraved label is not read as a body",
      _bodies([
          "1. [extrude_rectangle] Extrude a plate -> body 'Block'.",
          "2. [emboss_text] Engrave 'Athena' 0.6 deep on the top face of 'Block'.",
      ]) == [])
check("a body-MAKING step is never judged as a consumer",
      _bodies(["1. [revolve_profile] Revolve the half-profile -> body 'MugBody'."]) == [],
      "makers take a name slot too — the name of the solid they create")
# ...and the clause that does that is only load-bearing on a step naming BOTH,
# which is exactly what batching a marked plan encourages. Written with a lone
# maker this case was VACUOUS — a pure maker is not in the consumer set either,
# so the mutation that deletes the clause still passed it.
check("  ...including a batched step that makes a body and then uses it",
      _bodies([
          "1. [extrude_rectangle] Extrude an 80 x 40 plate 12 tall -> body 'Block'.",
          "2. [extrude_polygon] Extrude the wedge -> body 'Wedge'. "
          "[combine] cut 'Wedge' from 'Block'.",
      ]) == [],
      "the wedge is made and consumed in one step — CONSTRUCTION_STRATEGY's "
      "own build-the-complement move")
# `sweep_handle` is tagged `handle` rather than `body` — for what it is FOR,
# not for what it makes — and it makes a solid like any other body-maker. The
# one hand-written entry in `_body_making_actions`, and without it every swept
# handle's own name is reported as a body the plan never made.
check("a swept handle names the solid it makes, not one it is missing",
      _bodies([
          "1. [revolve_profile] Revolve the half-profile -> body 'MugBody'.",
          "2. [sweep_handle] Sweep a Ø11 section along the arc onto 'MugBody' "
          "-> body 'Grip'.",
      ]) == [],
      "sweep_handle is a body-maker whatever its tag says")
check("a lowercase name is missed rather than misreported",
      _bodies(["1. [extrude_rectangle] Extrude an 80 x 40 panel -> body 'block'.",
               "2. [fillet_edges] Fillet R1 on 'lid'."]) == [],
      "quiet is the safe direction: body names here are CamelCase. The first "
      "version of this case quoted a word step 1 also used in prose, so it "
      "passed whatever the capitalisation rule did")
check("  ...while the same case capitalised IS reported",
      len(_bodies(["1. [extrude_rectangle] Extrude an 80 x 40 panel -> body 'Block'.",
                   "2. [fillet_edges] Fillet R1 on 'Lid'."])) == 1,
      "otherwise the case above is silent for some other reason")
check("the worked example the planner shows comes back silent",
      _bodies(agents.designPlannerAgent.EXAMPLE_PLAN["steps"]) == [],
      "an example the checker rejects teaches the rejection")

# ── the call site, which every check above passes without ────────────────────
_via = [f for f in design_checks.check_plan(
            plan(steps=["1. [revolve_profile] Revolve -> body 'BodyShell'.",
                        "2. [fillet_edges] Fillet R2 on 'BracketArm'."]))
        if "BracketArm" in f.text]
check("check_plan runs it", len(_via) == 1,
      "every unit check above passes with the call deleted from check_plan")


# ═════════════════════════════════════════════════════════════════════════════
section("the user asked for something that moves, and the plan makes one lump")
# ═════════════════════════════════════════════════════════════════════════════
# THE ONE DEFECT NOTHING DOWNSTREAM CAN CATCH. Two parts hinged together and
# one solid with a line modelled on it are the same bodies in the same places,
# so bbox_fill, base_footprint_mm2, base_span_mm, top_opening_mm2,
# through_holes, disjoint_lumps and the envelope all read identically — a lid
# that cannot open passes every check in this module. The plan is the only
# place it can be caught.
#
# 20260821_121808 is the logged case: "I asked for a tape holder and it wasn't
# even functional". The plan cut a spindle bore through a solid block and every
# measured check passed the result.

def _mech(brief, steps, req=None):
    return design_checks._mechanism_findings({"steps": steps}, req, brief)


_LOGGED = ["1. Extrude the block 66 x 25 x 40 -> body 'DispenserBlock'.",
           "2. Cut the Ø25.6 spindle bore through the full height.",
           "3. Fillet R3 on the outer edges."]
_fired = _mech("Design a tape dispenser with a modern, sleek, and sculptural "
               "aesthetic", _LOGGED)
check("the logged tape-dispenser plan is reported", len(_fired) == 1,
      [f.text for f in _fired])
check("  ...advisory, not blocking", _fired and not _fired[0].blocking)
check("  ...filed D5, the code for parts left as one object",
      _fired and _fired[0].code == "D5", _fired[0].code if _fired else "")
check("  ...naming the word that fired it",
      _fired and "'spindle'" in _fired[0].text, _fired[0].text if _fired else "")
check("  ...and saying outright that nothing downstream catches it",
      _fired and "NOTHING DOWNSTREAM CAN CATCH THIS" in _fired[0].text)

# THAT RUN'S BRIEF CONTAINS NO MOTION WORD AT ALL, which is why the plan is
# read as well as the request. A plan naming a spindle has asserted a rotating
# article itself, and building it as one lump is the same contradiction
# _self_consistency_findings reports one field over.
check("the brief alone would not have fired it",
      _mech("Design a tape dispenser with a modern, sleek, and sculptural "
            "aesthetic", ["1. Extrude the block.", "2. Fillet R3."]) == [],
      "so the plan's own words are what catch this run")
check("a request that says it plainly fires on the brief alone",
      len(_mech("a box with a hinged lid",
                ["1. Extrude the box.", "2. Shell it."])) == 1)
for _where, _spec in (
        ("part", {"part": "hinged phone case"}),
        ("features", {"part": "case",
                      "features": [{"type": "hinge", "pin_dia_mm": 3}]}),
        ("constraints", {"part": "case",
                         "constraints": ["the two halves must screw together"]}),
):
    check(f"  ...and so does one recorded only in the spec's {_where}",
          len(_mech("make me the thing from the photo",
                    ["1. Extrude the box.", "2. Shell it."], _spec)) == 1,
          "requirementsAgent resolves the brief, and the user may have said it "
          "once. Written against ONE field this passed the mutation that stops "
          "reading the other two")

# ── the plan half is WIDE, so a plan that thought about it is left alone ─────
for _how, _steps in (
        ("files a part", ["1. Extrude -> 'Box'.",
                          "2. [make_component] file 'Box' as a part."]),
        ("states a joint", ["1. Extrude the box.",
                            "2. [joint] revolute between 'Box' and 'Lid'."]),
        ("builds a second body", ["1. Extrude the box.",
                                  "2. Extrude the lid as its own body."]),
        ("states a mating clearance", ["1. Extrude the box.",
                                       "2. Bore the pin hole with 0.2 clearance."]),
):
    check(f"a plan that {_how} is left alone",
          _mech("a box with a hinged lid", _steps) == [],
          "the silencing vocabulary is WIDE on purpose: a word too many costs "
          "a catch, a word too few costs a correct plan a whole round")

# ── false positives: every one of these is an ordinary single-piece request ──
for _what, _brief, _steps in (
        ("a plain mug", "Design a standard coffee mug",
         ["1. Revolve the half-profile.", "2. Shell it.", "3. Fillet the rim R2."]),
        ("a lid asked for on its own", "Design a lid for a 90 mm jar",
         ["1. Revolve the lid.", "2. Fillet the edge R1."]),
        ("a water bottle", "Design a usable water bottle",
         ["1. Revolve the body.", "2. Shell it.", "3. Fillet the rim."]),
        ("an L-bracket", "Design an L-bracket with two M4 mounting holes",
         ["1. Extrude the L outline.", "2. Cut two Ø4.5 holes.",
          "3. Fillet the inside corner R3."]),
        ("a cube", "a cube 20 mm on each side",
         ["1. Extrude a 20 x 20 square 20 tall."]),
        # "bearing surface" and "load-bearing" are ordinary prose for a face
        # that does not move at all, which is why `bearing` was taken back out
        # of the firing vocabulary.
        ("a stand whose plan says 'bearing surface'", "Design a phone stand",
         ["1. Extrude the wedge.",
          "2. Cut the slot; the back face is the bearing surface."]),
        # `handle` and `grip` are absent for the reason A GRIP IS NOT A LOOP
        # records: the bare word cost 22 of the record's 43 blocking D3s.
        ("a mug whose plan is full of handle prose",
         "Design a mug with a comfortable grip",
         ["1. Revolve the body.", "2. Sweep the handle onto it.",
          "3. Fillet where the grip meets the body."]),
):
    check(f"{_what} says nothing", _mech(_brief, _steps) == [],
          [f.text for f in _mech(_brief, _steps)])
check("the worked example the planner shows says nothing",
      _mech("Design a standard coffee mug with a handle",
            agents.designPlannerAgent.EXAMPLE_PLAN["steps"]) == [])

# ── TOKENS, NEVER SUBSTRINGS, and it bit immediately ────────────────────────
# `_DECOMPOSED` carries "pin", and 's-pin-dle' contains it — so the one logged
# run this check exists for silenced itself on the very word that should have
# fired it. The rule `_member_findings` already records for `post` inside
# `position` and `rod` inside `product`.
check("a word is matched at a boundary, not as a substring",
      design_checks._says("cut the spindle bore", ["pin"]) == []
      and design_checks._says("bore the pin hole", ["pin"]) == ["pin"])
check("  ...anchored only at the START, so a prefix still reaches its forms",
      design_checks._says("file it as an assembly", ["assembl"]) == ["assembl"])

# ── the call site, which every check above passes without ───────────────────
_via_mech = [f for f in design_checks.check_plan(
                 plan(steps=["1. Extrude the box.", "2. Shell it."]),
                 None, "a box with a hinged lid")
             if "moves or comes apart" in f.text]
check("check_plan runs it", len(_via_mech) == 1,
      "every unit check above passes with the call deleted from check_plan")
check("  ...and passes the BRIEF through, not only the plan",
      [f for f in design_checks.check_plan(
           plan(steps=["1. Extrude the box.", "2. Shell it."]), None, None)
       if "moves or comes apart" in f.text] == [],
      "dropping ctx.brief at the call site is the miss this file keeps "
      "recording")


section("a revolute joint over nothing — the lid prints loose")
# 20260910_192750's three plans, in their own words: a box, a lid, five
# decorative holes, and a revolute [joint] as the whole of the hinge. The gate's
# arithmetic returned nothing on the first of them.
_JOINT_ONLY = [
    "1. [extrude_rectangle] a rectangle 80 x 60, extruded 45 -> solid 'BaseBlock'",
    "2. [shell_body] shell 'BaseBlock' 2 mm, removing the top face",
    "3. [extrude_rectangle] a rectangle 80 x 60, extruded 2 -> solid 'LidBlock'",
    "4. [fillet_edges] R1 on the outer edges of 'BaseBlock' and 'LidBlock'",
    "5. [make_component] turn 'BaseBlock' into component 'BasePart'",
    "6. [make_component] turn 'LidBlock' into component 'LidPart'",
    "7. [joint] Revolute joint between LidPart and BasePart: axis along +X, "
    "origin at (0,0,45)",
    "8. [joint_limit] limit the revolute joint to 0 and 90 degrees",
]
_piv = design_checks._pivot_findings({"steps": _JOINT_ONLY})
check("a revolute [joint] with nothing built to turn on is reported",
      len(_piv) == 1 and _piv[0].code == "D5" and "step 7" in _piv[0].text,
      f"{_piv}")
check("  ...ADVISORY — no correct hinge in the record to measure it against",
      _piv and not _piv[0].blocking)
check("  ...and it names [hinge] as the step to add",
      _piv and "[hinge]" in _piv[0].text)
check("  ...and check_plan carries it, so the gate actually says it",
      any(f.code == "D5" and "revolute [joint]" in f.text
          for f in check_plan({"steps": _JOINT_ONLY})))
for _pivot in ("[hinge] a pin hinge between 'BaseBlock' and 'LidBlock'",
               "[rod] a knuckle along the back edge, joined to 'BaseBlock'",
               "[pin_socket] a pin on 'BaseBlock' into 'LidBlock'"):
    check(f"  ...silent once a marked step builds a pivot: {_pivot[:12]}",
          not design_checks._pivot_findings(
              {"steps": _JOINT_ONLY[:4] + [f"4b. {_pivot}"] + _JOINT_ONLY[4:]}))
# MARKERS, NEVER VOCABULARY: 192750's plans said "knuckle" and "socket" about
# pegs that could not turn, so prose naming a pivot must not silence it...
check("prose saying 'knuckles and a pin' does not silence it",
      len(design_checks._pivot_findings({"steps": _JOINT_ONLY[:4] + [
          "4b. [extrude_outline] knuckles and a pin socket on the lid"]
          + _JOINT_ONLY[4:]})) == 1)
# ...and prose naming a revolute joint must not fire it without the marker.
check("a revolute joint stated in prose, with no [joint] marker, is left alone",
      not design_checks._pivot_findings({"steps": [
          s.replace("[joint] ", "") for s in _JOINT_ONLY]}))
check("a RIGID [joint] needs nothing to turn on, so it is silent",
      not design_checks._pivot_findings({"steps": [
          s.replace("Revolute", "Rigid") for s in _JOINT_ONLY]}))
check("malformed steps degrade to silence",
      design_checks._pivot_findings({"steps": 42}) == []
      and design_checks._pivot_findings(None) == [])


section("nothing moves a body — the lid is built where it goes")
# 20260911_101623's plans in their own words: the lid extruded at z=0, inside
# the base, then "positioned" by a step nothing in the catalog performs. The
# record carries 19 such steps in 14 plans across six runs.
_MOVED = [
    "1. [extrude_rectangle] Sketch a rectangle 80 mm × 60 mm on the XY plane "
    "and extrude it 45 mm upward (+Z) → solid 'BoxBase'.",
    "2. [shell_body] Shell 'BoxBase' with wall thickness 2 mm, opening the top "
    "face → solid 'Box'.",
    "3. [extrude_rectangle] Sketch a rectangle 80 mm × 60 mm on the XY plane "
    "and extrude it 2 mm upward (+Z) → solid 'LidBlank'.",
    "4. [manual] Position 'LidBlank' so its bottom face coincides with the top "
    "face of 'Box' (lid sits flush on box).",
    "5. [hinge] Create a hinge between 'Box' and 'LidBlank' at the back edge, "
    "pin diameter 4 mm.",
]
_mv = design_checks._move_step_findings({"steps": _MOVED})
check("a step that positions a body after it is made is reported",
      len(_mv) == 1 and "step 4" in _mv[0].text and "'LidBlank'" in _mv[0].text,
      f"{_mv}")
check("  ...ADVISORY — a move is expensive, not impossible",
      _mv and not _mv[0].blocking)
check("  ...and it names the lever: a start height on the step that makes it",
      _mv and "base_z_mm" in _mv[0].text and "[extrude_rectangle]" in _mv[0].text)
check("  ...naming every body-maker the CATALOG says takes one",
      _mv and "revolve_profile" in design_checks._stands_at_actions()
      and all(f"[{a}]" in _mv[0].text
              for a in design_checks._stands_at_actions()))
for _verb in ("Move 'LidBlank' up by 45 mm.",
              "translate 'LidBlank' by (0, 0, 45) so it sits on the base.",
              "Place the 'LidBlank' on top of 'Box'."):
    check(f"  ...in any of the record's verbs: {_verb[:22]!r}",
          len(design_checks._move_step_findings(
              {"steps": _MOVED[:3] + [f"4. {_verb}"]})) == 1)
# A placement stated in the step that MAKES the thing is exactly what is
# wanted, and the record is full of "positioned" in that sense.
for _fine in (
        "3. [extrude_rectangle] a rectangle 80 x 60, 2 thick, standing from "
        "z=45 -> solid 'Lid'",
        "4. [hole] two Ø4 mounting holes positioned 15 mm from the corner of "
        "'Plate'",
        "7. [rod] Create a hinge knuckle cylinder along X. Position its "
        "centreline at the back face (Y = -width/2)",
        "5. [extrude_rectangle] Extrude rectangle 60 x 40 x 1.5, positioned "
        "with its top face flush with the bottom face of 'LidPlate' -> "
        "'LipBlank'"):
    check(f"  ...silent on a placement made in the maker step: {_fine[3:30]!r}",
          design_checks._move_step_findings({"steps": [_fine]}) == [])
check("check_plan carries it, so the gate and the replan actually say it",
      any("moves 'LidBlank'" in f.text for f in check_plan({"steps": _MOVED})),
      "every unit check above passes with the call deleted from check_plan")
check("malformed steps degrade to silence",
      design_checks._move_step_findings({"steps": 42}) == []
      and design_checks._move_step_findings(None) == [])


section("a ring turned about Z is not a lip on a box")
# 20260911_101623's first two plans, in their own words: a [groove] cut into the
# FRONT FACE of a rectangular box and another raised on its lid. `groove` turns
# a ring about Z, and its note used to offer "the lip-and-groove joint that
# makes a lid self-locate" with no word about the body having to be round.
_GROOVED = [
    "1. [extrude_rectangle] Sketch a rectangle 80 mm × 60 mm on the XY plane "
    "and extrude it 45 mm upward (+Z) → solid 'BoxBase'.",
    "2. [shell_body] Shell 'BoxBase' with wall thickness 2 mm, opening the top "
    "face → solid 'Box'.",
    "3. [extrude_rectangle] Sketch a rectangle 80 mm × 60 mm on the XY plane "
    "and extrude it 2 mm upward (+Z) → solid 'LidBlank'.",
    "4. [groove] Cut a groove on the front face (Y = 0) of 'Box': centre "
    "height 44.25 mm, width 2.4 mm, depth 1.5 mm, operation cut.",
    "5. [groove] Raise a lip on the front face (Y = 0) of 'LidBlank': centre "
    "height 1 mm, width 2 mm, height 1.5 mm, operation raise.",
]
_rg = design_checks._ring_on_square_findings({"steps": _GROOVED})
check("a [groove] on a box and on its lid are both reported",
      len(_rg) == 2 and "step 4" in _rg[0].text and "step 5" in _rg[1].text,
      f"{_rg}")
check("  ...BLOCKING — the step cannot make what it says",
      all(f.blocking for f in _rg) and len(_rg) == 2)
check("  ...the lineage carries through the shell's rename: 'Box' is step 1's",
      _rg and "'Box', which step 1 made with [extrude_rectangle]" in _rg[0].text,
      _rg[0].text[:120] if _rg else "")
check("  ...and it names the construction that does work on a box",
      _rg and "[extrude_rectangle] lip" in _rg[0].text)
check("the ring actions are read off the catalog, not listed",
      {"groove", "flute_band"} <= design_checks._ring_actions()
      and "shell_body" not in design_checks._ring_actions())
check("  ...so a [flute_band] on a box is reported too",
      len(design_checks._ring_on_square_findings({"steps": _GROOVED[:2] + [
          "3. [flute_band] eight flutes round 'Box' between 10 and 30 mm"]}))
      == 1)
# The false-positive direction: a band on a solid of revolution is the action
# doing its job. 20260827_133857's bottle carries exactly this.
check("silent on a groove round a REVOLVED body",
      design_checks._ring_on_square_findings({"steps": [
          "1. [revolve_profile] the bottle, rim Ø45 foot Ø60 over 200 -> solid "
          "'Bottle'",
          "2. [groove] cut a label band round 'Bottle' at 100 mm"]}) == [])
check("silent when a square foot is JOINED to a round body (mixed lineage)",
      design_checks._ring_on_square_findings({"steps": [
          "1. [revolve_profile] the cup, Ø80 over 90 -> solid 'Cup'",
          "2. [extrude_rectangle] a 90 x 90 x 5 foot -> solid 'Foot'",
          "3. [combine] join 'Foot' into 'Cup' as 'Mug'",
          "4. [groove] a grip band round 'Mug' at 50 mm"]}) == [])
check("silent on a maker that quotes a neighbour without naming a result",
      design_checks._ring_on_square_findings({"steps": [
          "1. [revolve_profile] the mug, Ø85 over 95 -> solid 'Mug'",
          "2. [extrude_rectangle] a 20 x 20 x 3 foot block under 'Mug'",
          "3. [groove] a grip band round 'Mug' at 50 mm"]}) == [])
check("silent on a many-sided polygon, which is round enough for a band",
      design_checks._ring_on_square_findings({"steps": [
          "1. [extrude_polygon] a 12-sided knob, 30 across, 20 tall -> solid "
          "'Knob'",
          "2. [flute_band] 12 flutes round 'Knob' between 4 and 16 mm"]}) == [])
check("check_plan carries it, blocking",
      any(f.blocking and "[groove] on 'Box'" in f.text
          for f in check_plan({"steps": _GROOVED})),
      "every unit check above passes with the call deleted from check_plan")
check("malformed steps degrade to silence",
      design_checks._ring_on_square_findings({"steps": 42}) == []
      and design_checks._ring_on_square_findings(None) == [])


section("[cut_pocket] reaches only the top face, and only as a rectangle")
# The record's own steps. Its note used to offer "a lid rebate" — which is on a
# lid's UNDERSIDE — and 23 of its 35 logged steps asked for a face it cannot
# reach, or for a circle.
for _step, _asked in (
        ("5. [cut_pocket] On the bottom face of 'LidPlate' (the face that "
         "contacts the box), cut a rectangular pocket 8 by 12 by 2, centred at "
         "X = 40, Y = 11", "bottom face"),                   # 20260911_143823
        ("5. [cut_pocket] On the base face, sketch a Ø56 mm circle and cut it "
         "1.5 mm into the body, leaving a foot ring", "base face"),  # 0825_004830
        ("12. [cut_pocket] Finger notch: on the front face of the lid "
         "(y=width), sketch a circle of radius 6, cut to depth 3 -> body "
         "'LidNotched'", "front face"),                      # 20260910_181603
        ("6. [cut_pocket] Cut a shallow circular pocket (base recess) centred "
         "at (0,0,0), diameter 82 mm, depth 1.5 mm", "round pocket")):
    _pr = design_checks._pocket_reach_findings({"steps": [_step]})
    check(f"a [cut_pocket] asked for the {_asked} is reported",
          len(_pr) == 1 and _asked in _pr[0].text, f"{_pr}")
    check("  ...BLOCKING, and it names [face_pocket]",
          _pr and _pr[0].blocking and "[face_pocket]" in _pr[0].text)
for _fine in (
        "6. [cut_pocket] Cut pocket on top face of 'Box': length 80mm (X), "
        "width 2.4mm (Y), depth 1.5mm (Z), centre at (40, 1.2, 44.25)",
        "5. [face_pocket] On the bottom face of 'Lid', cut a round pocket Ø10, "
        "2 deep",
        "5. Cut a round pocket in the bottom face of 'Lid'"):
    check(f"  ...silent on {_fine[3:40]!r}",
          design_checks._pocket_reach_findings({"steps": [_fine]}) == [])
check("check_plan carries it, blocking",
      any(f.blocking and "asks [cut_pocket]" in f.text for f in check_plan(
          {"steps": ["1. [cut_pocket] a pocket in the underside of 'Lid'"]})),
      "every unit check above passes with the call deleted from check_plan")


section("a pocket as deep as the block is thick goes through it")
# 20260911_131053's plans in their own words. The height is the THIRD of the
# maker's "A x B x C" — the lone "by wall" later in the same step is prose, and
# reading it would call a 1.5 mm block 2 mm thick and pass the plan.
_LIP_PARAMS = [{"name": "length", "value_mm": 60},
               {"name": "width", "value_mm": 40},
               {"name": "wall", "value_mm": 2},
               {"name": "lid_lip_depth", "value_mm": 1.5}]
_LIP_MAKER = ("5. [extrude_rectangle] Extrude rectangle length × width × "
              "lid_lip_depth, positioned with its top face flush with the "
              "bottom face of 'LidPlate' (i.e., offset downward by wall) → "
              "'LipBlank'.")
_LIP_POCKET = ("6. [cut_pocket] From the top face of 'LipBlank', cut a "
               "rectangular pocket: dimensions (length - 2×wall) × (width - "
               "2×wall) × lid_lip_depth, centered on the face → leaves a "
               "wall‑thick rim all around.")
_tp = design_checks._through_pocket_findings(
    {"parameters": _LIP_PARAMS, "steps": [_LIP_MAKER, _LIP_POCKET]})
check("a pocket as deep as its block is reported, resolved through the table",
      len(_tp) == 1 and "1.5 mm [cut_pocket] into 'LipBlank'" in _tp[0].text
      and "1.5 mm thick" in _tp[0].text, f"{_tp}")
check("  ...ADVISORY — the numbers come out of prose",
      _tp and not _tp[0].blocking)
# One feature since 2026-10-09: an [extrude_rectangle] with operation cut, not
# a tool body and a [combine].
check("  ...and it names the construction for an opening that goes through",
      _tp and "[extrude_rectangle]" in _tp[0].text
      and "operation cut" in _tp[0].text)
check("  ...silent once the pocket is shallower than the block",
      design_checks._through_pocket_findings(
          {"parameters": _LIP_PARAMS + [{"name": "notch", "value_mm": 1.0}],
           "steps": [_LIP_MAKER, _LIP_POCKET.replace(
               "× lid_lip_depth, centered", "× notch, centered")]}) == [])
check("  ...silent when a [combine] may have grown the block in between",
      design_checks._through_pocket_findings(
          {"parameters": _LIP_PARAMS, "steps": [
              _LIP_MAKER,
              "5b. [combine] join 'Rim' into 'LipBlank'", _LIP_POCKET]}) == [])
check("  ...silent when a name the table does not carry is used",
      design_checks._through_pocket_findings(
          {"parameters": _LIP_PARAMS, "steps": [
              _LIP_MAKER, _LIP_POCKET.replace("lid_lip_depth, centered",
                                              "lip_lip_depth, centered")]})
      == [])
# 20260911_143823's two plans: the same 2 mm notch in a 2 mm lid, first as a
# [cut_pocket], then — after the planner moved it to the right face — as a
# [face_pocket] on the underside, still through.
_NOTCH = {"parameters": [{"name": "lid_thickness_mm", "value_mm": 2},
                         {"name": "finger_notch_length_mm", "value_mm": 8},
                         {"name": "finger_notch_width_mm", "value_mm": 12},
                         {"name": "finger_notch_depth_mm", "value_mm": 2}],
          "steps": [
              "4. [extrude_rectangle] Sketch a rectangle length_mm by width_mm "
              "on the XY plane, extrude upward lid_thickness_mm to form the "
              "lid plate -> solid 'Lid', positioned with its bottom face at Z "
              "= 43",
              "5. [face_pocket] On the bottom face of 'Lid' (the face that "
              "contacts the box), cut a rectangular pocket "
              "finger_notch_length_mm by finger_notch_width_mm by "
              "finger_notch_depth_mm, centred at X = 40"]}
_tn = design_checks._through_pocket_findings(_NOTCH)
check("a [face_pocket] through the underside is reported the same way",
      len(_tn) == 1 and "2 mm [face_pocket] into 'Lid'" in _tn[0].text,
      f"{_tn}")
check("  ...but not a [face_pocket] in a SIDE, measured against the width",
      design_checks._through_pocket_findings(
          {**_NOTCH, "steps": [_NOTCH["steps"][0],
                               _NOTCH["steps"][1].replace("bottom", "front")]})
      == [])
check("check_plan carries it",
      any("goes clean through" in f.text for f in check_plan(_NOTCH)),
      "every unit check above passes with the call deleted from check_plan")
check("malformed input degrades to silence",
      design_checks._through_pocket_findings({"steps": 42}) == []
      and design_checks._through_pocket_findings(None) == []
      and design_checks._pocket_reach_findings(None) == [])
check("  ...silent on a [face_pocket] that SAYS it goes through: the action allows it",
      design_checks._through_pocket_findings(
          {**_NOTCH, "steps": [_NOTCH["steps"][0],
                               _NOTCH["steps"][1].replace(
                                   "cut a rectangular pocket",
                                   "cut a rectangular window THROUGH it,")]}) == [])

section("a [slot_cut] cannot open a side wall — 20261002_145745")
# The three plans that run's first gate saw, verbatim. `slot_cut` cuts down
# along Z; its note never said so, and nothing arithmetic caught it either.
_PI_PARAMS = [{"name": "wall_thickness", "value_mm": 2.0},
              {"name": "external_width", "value_mm": 60.9},
              {"name": "gpio_slot_width", "value_mm": 6.0}]
_PI_SLOTS = [
    "5. [slot_cut] Cut a through slot on the side face of 'Bottom' (face at Y "
    "= -external_width/2): width slot_width, length slot_length, through=true, "
    "centered at X=0, Z=external_height/2.",
    "4. [slot_cut] Cut GPIO slot in 'Bottom': on outer face at Y = "
    "-external_width/2, width gpio_slot_width, length gpio_slot_length, "
    "through=true, centered at X=0, Z=(bottom_height + lid_height)/2.",
]
for _step in _PI_SLOTS:
    _sr = design_checks._slot_reach_findings({"steps": [_step]})
    check(f"blocked: {_step[:58]}…",
          len(_sr) == 1 and _sr[0].blocking and "[face_pocket]" in _sr[0].text
          and "`through`" in _sr[0].text, f"{_sr}")
for _fine in (
        "3. [slot_cut] Cut an adjustment slot through 'Plate', 20 long, 5 "
        "wide, centred at X=10, Y=0.",
        "3. [slot_cut] A blind slot 3 deep in the top of 'Rail', 4 mm from "
        "its side wall, centered at X=0, Y=6.",
        "3. [face_pocket] A window through the front face of 'Box', instead "
        "of a [slot_cut], centered at X=0, Z=7.5.",
        "3. Cut a slot on the side face of 'Box', centered at Z=5."):
    check(f"silent: {_fine[:58]}…",
          design_checks._slot_reach_findings({"steps": [_fine]}) == [])
check("check_plan carries it, blocking",
      any(f.blocking and "[slot_cut] cuts straight DOWN" in f.text
          for f in check_plan({"steps": _PI_SLOTS[:1]})))
check("  and malformed input degrades to silence",
      design_checks._slot_reach_findings({"steps": 42}) == []
      and design_checks._slot_reach_findings(None) == [])

section("a blind [face_pocket] as deep as the shelled wall it is cut into")
# The replan that followed: "[face_pocket] ... depth wall_thickness" on a body
# step 3 had shelled at wall_thickness. A pocket is blind, so the action
# refused it, three times across two builds.
_SHELL = ("3. [shell_body] Shell 'BottomBase' with wall_thickness, removing "
          "the top face -> solid 'Bottom'.")
_WINDOW = ("4. [face_pocket] Cut GPIO slot in 'Bottom' on outer face at Y = "
           "-external_width/2: length gpio_slot_length, width gpio_slot_width, "
           "depth wall_thickness, centered at X=0, Y=-external_width/2, "
           "Z=external_height/2.")
_ww = design_checks._wall_window_findings(
    {"parameters": _PI_PARAMS, "steps": [_SHELL, _WINDOW]})
check("it is reported, with both numbers resolved through the table",
      len(_ww) == 1 and "2 mm [face_pocket]" in _ww[0].text
      and "shelled to a 2 mm wall" in _ww[0].text, f"{_ww}")
check("  ADVISORY, and it names the fix: say THROUGH",
      _ww and not _ww[0].blocking and "say THROUGH" in _ww[0].text)
check("  silent once the step says it goes through",
      design_checks._wall_window_findings(
          {"parameters": _PI_PARAMS,
           "steps": [_SHELL, _WINDOW.replace("Cut GPIO slot",
                                             "Cut a window THROUGH")]}) == [])
check("  silent for a recess shallower than the wall",
      design_checks._wall_window_findings(
          {"parameters": _PI_PARAMS + [{"name": "recess", "value_mm": 0.8}],
           "steps": [_SHELL, _WINDOW.replace("depth wall_thickness",
                                             "depth recess")]}) == [])
check("  silent on a body nothing shelled",
      design_checks._wall_window_findings(
          {"parameters": _PI_PARAMS, "steps": [_WINDOW]}) == [])
check("  silent on the top face, which is _through_pocket_findings' to judge",
      design_checks._wall_window_findings(
          {"parameters": _PI_PARAMS,
           "steps": [_SHELL, _WINDOW.replace("on outer face at Y = "
                                             "-external_width/2", "on the top "
                                             "face")]}) == [])
check("  check_plan carries it",
      any("breaks into the cavity" in f.text for f in check_plan(
          {"parameters": _PI_PARAMS, "steps": [_SHELL, _WINDOW]})))
check("  and malformed input degrades to silence",
      design_checks._wall_window_findings({"steps": 42, "parameters": 7}) == []
      and design_checks._wall_window_findings(None) == [])


section("[hinge] comes after the finishing pass, and D1 lets it")
# 20260911_143823 — the first pipeline run to build a hinge — filleted the base
# before [hinge] and the lid after it. The base's fillet held and the hinge
# built on it; the lid's, round two knuckles, failed four ways and stalled the
# build. So the order is finish, hinge, file, joint, and D1 must not tell a
# plan written that way to move its finishing after the hinge.
_HINGED_ORDER = ("1. [extrude_rectangle] the base block\n"
                 "2. [shell_body] shell it, open at the top\n"
                 "3. [extrude_rectangle] the lid, standing from z=43\n"
                 "4. [fillet_edges] R2 on the outside edges of 'Base' and "
                 "'Lid'\n"
                 "5. [hinge] a pin hinge between 'Base' and 'Lid'\n"
                 "6. [make_component] file 'Base'\n"
                 "7. [make_component] file 'Lid'\n"
                 "8. [joint] revolute, lid to base, at the axis [hinge] "
                 "printed\n"
                 "9. [joint_limit] -110 to 0 degrees")
check("finish, then hinge, then file: no 'finishing is not last' note",
      not [f for f in design_checks._step_findings(_HINGED_ORDER, None, None)
           if f.code == "D1"])
check("  ...while a HOLE after the fillet still earns it",
      any(f.code == "D1" and "last GEOMETRY" in f.text
          for f in design_checks._step_findings(
              _HINGED_ORDER.replace("5. [hinge] a pin hinge between 'Base' "
                                    "and 'Lid'",
                                    "5. [hole] a Ø4 hole through 'Lid'"),
              None, None)))
check("  ...and the note names [hinge] among what comes after finishing",
      any("A [hinge]" in f.text for f in design_checks._step_findings(
          _HINGED_ORDER.replace("5. [hinge] a pin hinge between 'Base' "
                                "and 'Lid'", "5. [hole] a Ø4 hole"),
          None, None)))


section("a [joint] that mentions [hinge] is a joint, not a hinge")
# 20260911_152344's first plan, in its own words — finish, hinge, file, joint,
# the order the notes now ask for. The joint step quoted the [hinge] action
# because `hinge`'s note tells it to, and `_filing_order_findings` read that as
# a hinge step on filed parts; the reviewer then asked for the joint to move
# before the filing, which cannot run.
_JOINT_AFTER_FILING = {"steps": [
    "5. [fillet_edges] Fillet all edges of 'Base' except those on the bottom "
    "face with radius fillet_radius.",
    "7. [hinge] Join 'Base' and 'Lid' with a hinge along the back edge, using "
    "pin diameter hinge_pin_dia.",
    "8. [make_component] File 'Base' as component 'BasePart'.",
    "9. [make_component] File 'Lid' as component 'LidPart'.",
    "10. [joint] Create a revolute joint between 'BasePart' and 'LidPart' "
    "along the hinge axis (as generated by the [hinge] action), base first.",
    "11. [joint_limit] Limit the revolute joint to a range of -110 to 0 "
    "degrees."]}
check("a [joint] step quoting [hinge] in its prose is not reported",
      design_checks._filing_order_findings(_JOINT_AFTER_FILING) == [],
      f"{design_checks._filing_order_findings(_JOINT_AFTER_FILING)}")
check("  ...while a real [hinge] after the filing still is",
      any("step 5 works on 'BasePart'" in f.text
          for f in design_checks._filing_order_findings(
              {"steps": _JOINT_AFTER_FILING["steps"][:4] + [
                  "10. [hinge] a pin hinge between 'BasePart' and "
                  "'LidPart'"]})))


section("breaking the edges of a body after [hinge] put knuckles on it")
# 20260911_143823's third plan in its own words: [hinge] at step 7, then both
# parts filleted. The base's fillet ran before the hinge (the builder took it
# out of order) and held; the lid's ran after and failed four ways. 11 of the
# record's 12 hinge plans wrote this order, which the hinge note itself asked
# for until this round.
_FINISH_AFTER = {"steps": [
    "4. [extrude_rectangle] the lid plate, standing from Z = height_mm - "
    "lid_thickness_mm -> solid 'Lid'",
    "7. [hinge] Create a pin hinge between 'Base' and 'Lid' along their mating "
    "back edge.",
    "8. [fillet_edges] Fillet all outside vertical edges of 'Base' with radius "
    "fillet_radius_mm.",
    "9. [fillet_edges] Fillet all outside vertical edges of 'Lid' with radius "
    "fillet_radius_mm."]}
_fa_h = design_checks._finish_after_hinge_findings(_FINISH_AFTER)
check("a fillet on each hinged part after [hinge] is reported, once per step",
      len(_fa_h) == 2 and "'Base'" in _fa_h[0].text
      and "'Lid'" in _fa_h[1].text, f"{_fa_h}")
check("  ...ADVISORY — one live failure is evidence, not a measurement",
      _fa_h and not any(f.blocking for f in _fa_h))
check("  ...and it says to break the edges BEFORE the hinge",
      _fa_h and "BEFORE [hinge]" in _fa_h[0].text)
check("silent on the order the notes ask for: finish, then hinge",
      design_checks._finish_after_hinge_findings({"steps": [
          _FINISH_AFTER["steps"][2], _FINISH_AFTER["steps"][3],
          _FINISH_AFTER["steps"][1]]}) == [])
check("silent on a fillet of a body the [hinge] does not name",
      design_checks._finish_after_hinge_findings({"steps": [
          _FINISH_AFTER["steps"][1],
          "8. [fillet_edges] R1 on the edges of 'Knob'"]}) == [])
check("silent on a [joint] after the hinge that merely quotes a part",
      design_checks._finish_after_hinge_findings({"steps": [
          _FINISH_AFTER["steps"][1],
          "8. [joint] revolute between 'Base' and 'Lid' at the [hinge] "
          "axis"]}) == [])
check("check_plan carries it",
      any("after step 2's [hinge]" in f.text for f in check_plan(_FINISH_AFTER)),
      "every unit check above passes with the call deleted from check_plan")
# The FIRST-MARKER rule, on the one case it decides: no [hinge] step at all,
# only a [joint] whose prose mentions the action. Reading every bracketed word
# would take that joint for a hinge and report the fillet after it. The case
# above with a real [hinge] first cannot tell the two readings apart — that
# mutation was MISSED until this was written.
check("  ...and a [joint] that only MENTIONS [hinge] puts no knuckles on "
      "anything",
      design_checks._finish_after_hinge_findings({"steps": [
          "7. [joint] revolute between 'Base' and 'Lid' at the [hinge] axis",
          "8. [fillet_edges] R1 on the outside edges of 'Base'"]}) == [])


import fusion_actions  # noqa: E402

section("a step is judged by the action it RUNS, never one it mentions")
# THE WHOLE CLASS, not the one case. 20260911_152344's "[joint] ... (as
# generated by the [hinge] action)" was fixed in `_filing_order_findings`
# alone, and eight other checks read the same prose the same wrong way.
#
# Each pair below is the same check twice: a step that merely CITES the
# action must be silent, and a step that RUNS it must still speak. Only the
# pair can fail a mutation — the "fires" half alone passes with the scoping
# reverted, and the "silent" half alone passes with the check deleted.
#
# THE PROSE IS NOT INVENTED. The catalog's own planner notes route 9 of its
# 35 actions to another action ("a rectangular box needs an
# [extrude_rectangle] lip, not this"), and `_ring_on_square_findings` and
# `_pocket_reach_findings` PRINT that routing as their remedy — so a plan
# that takes the advice and says what it is not using is the ordinary
# result, and blocking it refuses a plan for complying.
check("step_action reads the leading marker",
      fusion_actions.step_action(
          "10. [joint] revolute along the axis [hinge] printed") == "joint")
check("  ...and None when the step is unmarked",
      fusion_actions.step_action("1. Extrude the block") is None)

_SQUARE = "1. [extrude_rectangle] Extrude an 80 x 60 x 43 block -> solid 'Box'"
check("a lip step CITING [groove] on a square body is silent",
      design_checks._ring_on_square_findings({"steps": [_SQUARE,
          "2. [extrude_rectangle] A lip inset inside 'Box' -> solid 'Lip' "
          "([groove] cannot follow a rectangular edge)"]}) == [])
check("  ...and a real [groove] on that body still BLOCKS",
      blocking(design_checks._ring_on_square_findings({"steps": [_SQUARE,
          "2. [groove] Cut a groove into the front face of 'Box'"]})))

check("a [face_pocket] step CITING [cut_pocket] is silent",
      design_checks._pocket_reach_findings({"steps": [_SQUARE,
          "2. [face_pocket] The notch in the underside of 'Box' (not "
          "[cut_pocket], which only reaches the top face)"]}) == [])
check("  ...and a real [cut_pocket] on the underside still BLOCKS",
      blocking(design_checks._pocket_reach_findings({"steps": [_SQUARE,
          "2. [cut_pocket] Cut a recess into the underside of 'Box'"]})))

_FILED = ["1. [hinge] Hinge 'Base' to 'Lid', Ø4 pin",
          "2. [make_component] File 'Base'", "3. [make_component] File 'Lid'"]
check("a [joint] after filing that CITES [make_component] is silent",
      design_checks._joint_order_findings({"steps": _FILED + [
          "4. [joint] revolute (stated after [make_component], since a joint "
          "connects components)"]}) == [])
check("  ...and a [joint] genuinely before any filing still speaks",
      advisory(design_checks._joint_order_findings({"steps": [
          "1. [joint] revolute between 'Base' and 'Lid'",
          "2. [make_component] File 'Base'"]})))

check("a step that only CITES a maker contributes no body to the inventory",
      design_checks.plan_bodies({"steps": [_SQUARE,
          "2. [joint] Joint the parts [extrude_rectangle] built, 'Ghost' "
          "included"]}) == ["Box"])

check("a [joint] citing [hinge] moves no material",
      design_checks._assembly_only(
          "9. [joint] revolute along the hinge axis (as generated by the "
          "[hinge] action)") is True)
check("  ...and a real [hinge] step does move material",
      design_checks._assembly_only(
          "9. [hinge] Hinge 'Base' to 'Lid', Ø4 pin") is False)

_ORDERED = ["1. [extrude_rectangle] block -> solid 'Base'",
            "2. [fillet_edges] Break all outside edges of 'Base' R2",
            "3. [hinge] Hinge 'Base' to 'Lid', Ø4 pin",
            "4. [make_component] File 'Base'"]
check("D1 is silent on a correctly ordered plan whose last step cites "
      "[combine]",
      not [f for f in design_checks._step_findings("\n".join(_ORDERED + [
          "5. [joint_limit] Bound the joint on the part [combine] named "
          "'Box'"]), "Enclosure", None) if f.code == "D1"])
check("  ...and still fires when the finishing really is not last",
      [f for f in design_checks._step_findings("\n".join([
          "1. [extrude_rectangle] block -> solid 'Base'",
          "2. [fillet_edges] Break all edges of 'Base' R2",
          "3. [hole] Drill a Ø5 vent in 'Base'"]), "Enclosure", None)
       if f.code == "D1"])

check("an invented action a plan says it is NOT using is silent",
      design_checks._action_findings({"steps": [
          "1. [extrude_rectangle] The lid stands at base_z_mm (no [translate] "
          "action exists)"]}) == [])
check("  ...and one the step actually runs still BLOCKS",
      blocking(design_checks._action_findings({"steps": [
          "1. [translate] Move the lid into place"]})))

check("a plan that only CITES [make_component] is not read as an assembly",
      design_checks._assembly_findings({"steps": [
          "1. [extrude_rectangle] block -> solid 'Box' (one piece: no "
          "[make_component] step is needed)"]}, {"components": [],
          "joints": []}) == [])
check("  ...and one that files a part still speaks",
      advisory(design_checks._assembly_findings({"steps": [
          "1. [extrude_rectangle] block -> solid 'Box'",
          "2. [make_component] File 'Box' as a part"]},
          {"components": [], "joints": []})))


# THE FIVE CASES BELOW WERE ADDED BECAUSE THE MUTATION WAS MISSED. Each pair
# above it looked like it covered its check and did not: the citation the case
# used happened to land on a branch that reads the same either way. A case only
# decides the scoping when the action it CITES would send the step down a
# DIFFERENT branch from the one it runs.
_FILE_CITES_JOINT = {"steps": [
    "1. [extrude_rectangle] block -> solid 'Base'",
    "2. [make_component] File 'Base' as a part, before the revolute [joint] "
    "is stated"]}
check("a [make_component] step citing [joint] is not a joint before filing",
      design_checks._joint_order_findings(_FILE_CITES_JOINT) == [])
check("  ...nor a revolute joint with nothing to turn on",
      design_checks._pivot_findings(_FILE_CITES_JOINT) == [])
check("an [extrude_rectangle] citing [cut_pocket] cuts no pocket",
      design_checks._through_pocket_findings({"steps": [
          "1. [extrude_rectangle] Extrude the lid 80 x 60 x 2 -> solid 'Lid'",
          "2. [extrude_rectangle] Make the rim opening 74 x 54 x 2 its own "
          "body through 'Lid' and remove it with [combine] cut — not a "
          "[cut_pocket], which is blind"]}) == [])
check("a maker citing [fillet_edges] reads no body it did not make",
      design_checks._body_order_findings({"steps": [
          "1. [extrude_rectangle] block -> solid 'Base'",
          "2. [extrude_rectangle] Extrude 'LidBlank' 80 x 60 x 2 -> solid "
          "'Lid', then [fillet_edges] its outside edges"]}) == [])
# The trailing-step skip, in the direction that LOSES a true finding: reading
# the mention pops a real geometry step and the D1 note goes quiet on a plan
# whose finishing genuinely is not last.
check("a trailing [hole] citing [hinge] is still geometry, so D1 speaks",
      [f for f in design_checks._step_findings("\n".join([
          "1. [extrude_rectangle] block -> solid 'Base'",
          "2. [fillet_edges] Break all outside edges of 'Base' R2",
          "3. [hole] Drill the pin bore in 'Base' for the [hinge] pin"]),
          "Enclosure", None) if f.code == "D1"])


# A PLANNER THAT DOES NOT QUOTE ITS BODY NAMES. 20260912_002353's third plan
# wrote "Fillet all outside vertical edges of Base" — no quotes — on the very
# round the reviewer had told it to move its fillets after the [hinge]. The
# check existed, the defect was there, and it went silent for want of a quote.
_UNQUOTED_HINGE = {"steps": [
    "7. [hinge] Hinge Base Lid: knuckles, a bore and a free pin",
    "8. [fillet_edges] Fillet all outside vertical edges of Base, R1"]}
check("a fillet after [hinge] speaks even when no body name is quoted",
      advisory(design_checks._finish_after_hinge_findings(_UNQUOTED_HINGE)))
check("  ...one finding per fillet step, not one per body named",
      len(design_checks._finish_after_hinge_findings({"steps": [
          "7. [hinge] Hinge 'Base' to 'Lid', Ø4 pin",
          "8. [fillet_edges] Fillet 'Base' and 'Lid' R1"]})) == 1)
check("  ...and check_plan carries it",
      any("after step 1's [hinge]" in f.text
          for f in check_plan(_UNQUOTED_HINGE)),
      "the unquoted case passes with the call deleted from check_plan")

section("a [joint_limit] on the side the [hinge] does not open")
# THE BUILDER SENDS 0..110 OUT OF HABIT AND IT IS RIGHT HALF THE TIME, and
# WHICH half is not a function of the side alone. Fusion turns a revolute
# joint's FIRST geometry, so the sign holds only when the [joint] names the
# LID first; naming the base first inverts it on every side. Measured live
# 2026-09-19 by driving the joint on all four sides in both orders, scored on
# the volume the lid and base actually SHARE: lid-first agrees 4 of 4,
# base-first inverts 4 of 4 and buries 3202-3914 mm3 of lid in the base.
#
# BOTH OF PR #180's VERDICTS WERE READ OFF THAT SIGN WITHOUT ITS PRECONDITION,
# and this section used to repeat them:
#
#   20260916_205543  max_y, BASE-first, nothing grounded -> POSITIVE opens,
#                    so its 0..110 was RIGHT and the two findings this check
#                    used to raise on it were the exact inverse of the truth
#   20260916_220103  min_y, BASE-first, but its BUILDER grounded 'BasePart'
#                    (step 31), which swaps the mover back -> 0..110 right,
#                    for a reason its plan text never states
#
# That second run is why the check cannot simply invert for a base-first plan:
# grounding decides the mover too and is routinely a BUILD-time decision. So
# the sign is decidable at the gate in one configuration only — the lid named
# first — and everything else is silent.

#: The two runs' own hinge and limit steps, verbatim.
_MAXY_HINGE = ("10. [hinge] Create a pin hinge between 'Base' and 'LidPlate' "
               "with hinge axis along X at the back edge (Y = +width/2), pin "
               "diameter hinge_pin_dia, knuckles alternating 3:2.")
_MINY_HINGE = ("6. [hinge] Create a pin hinge between 'Base' and 'LidBlock' "
               "along the back edge (Y = -external_width/2, the –Y side). "
               "Use pin diameter hinge_pin_dia.")
_LIMIT_POS = ("14. [joint_limit] Limit the revolute joint between 'BaseComp' "
              "and 'LidComp' to 0° minimum and 110° maximum.")
_LIMIT_NEG = ("14. [joint_limit] Limit the revolute joint between 'BaseComp' "
              "and 'LidComp' to -110° minimum and 0° maximum.")
#: THE ORDER IS THE PRECONDITION, so every case that expects this check to
#: speak has to state one. `hinge` takes its bodies base-then-lid, so the
#: joint's first component is tied to whichever of those two names it shares a
#: prefix with — read from the plan's own words, not from a vocabulary.
_JOINT_LID = ("13. [joint] Create a revolute joint between 'LidComp' and "
              "'BaseComp' with axis along X at the hinge axis.")
_JOINT_BASE = ("13. [joint] Create a revolute joint between 'BaseComp' and "
               "'LidComp' with axis along X at the hinge axis.")

_wrong = plan(steps=[_MAXY_HINGE, _JOINT_LID, _LIMIT_POS])
_texts = [f.text for f in check_plan(_wrong)]
check("the max_y plan that shipped is reported",
      any("opens at NEGATIVE" in t for t in _texts), str(_texts)[:300])
check("  ...and it names the side and the range to use instead",
      any("max_y" in t and "-110 to 0" in t for t in _texts), str(_texts)[:300])

# THE OTHER RUN IS SILENT, and that is the half that makes this worth having:
# the same 0..110 on the other side is correct, so a check that merely
# distrusted 0..110 would report a correct plan.
check("the min_y plan with the SAME limit is silent",
      not [f for f in check_plan(plan(steps=[_MINY_HINGE, _JOINT_LID,
                                             _LIMIT_POS]))
           if "opens at" in f.text],
      "0 to 110 is correct on min_y")
check("a max_y hinge bounded NEGATIVE is silent",
      not [f for f in check_plan(plan(steps=[_MAXY_HINGE, _JOINT_LID,
                                             _LIMIT_NEG]))
           if "opens at" in f.text])

# ALL FOUR SIDES, against the shared rule rather than against a second copy.
for _edge, _opens in (("min_y", True), ("max_y", False),
                      ("min_x", False), ("max_x", True)):
    _steps = [f"1. [hinge] hinge 'Base' to 'Lid' on the {_edge} edge",
              "2. [joint] revolute joint between 'Lid' and 'Base'",
              "3. [joint_limit] limit 0° to 110°"]
    _fired = [f for f in check_plan(plan(steps=_steps)) if "opens at" in f.text]
    check(f"  {_edge}: a POSITIVE bound {'passes' if _opens else 'is reported'}",
          bool(_fired) != _opens,
          f"opens_positive={fusion_actions.hinge_opens_positive(_edge)}")

# EVERY DOUBT MAKES IT QUIETER, and each of these is a real shape a plan takes.
check("a hinge whose side cannot be read is silent",
      not [f for f in check_plan(plan(steps=[
          "1. [hinge] hinge 'Base' to 'Lid' along the back edge",
          "2. [joint] revolute joint between 'Lid' and 'Base'",
          "3. [joint_limit] limit 0° to 110°"])) if "opens at" in f.text],
      "'back' names a side of the OBJECT, not an axis")
check("a limit with no angle in it is silent",
      not [f for f in check_plan(plan(steps=[
          _MAXY_HINGE, _JOINT_LID,
          "2. [joint_limit] limit the slider to 30 mm of travel"]))
          if "opens at" in f.text])
check("a limit STRADDLING zero is silent",
      not [f for f in check_plan(plan(steps=[
          _MAXY_HINGE, _JOINT_LID, "2. [joint_limit] limit -45° to 45°"]))
          if "opens at" in f.text],
      "a two-way stop is never this defect")
check("two hinges on different sides make it silent",
      not [f for f in check_plan(plan(steps=[
          _MAXY_HINGE, _MINY_HINGE, _JOINT_LID, _LIMIT_POS]))
          if "opens at" in f.text],
      "which hinge the limit belongs to is not decidable from the markers")
check("a plan with no hinge at all is silent",
      not [f for f in check_plan(plan(steps=[
          "1. [extrude_rectangle] the box", _LIMIT_POS]))
          if "opens at" in f.text])

# JUDGED BY WHAT THE STEP PERFORMS, never by every action it names — a limit
# step routinely cites the [hinge] that made its axis, and a hinge step that
# also says "joint_limit" must not be read as one.
check("a limit step CITING the hinge is still judged as a limit",
      any("opens at NEGATIVE" in f.text for f in check_plan(plan(steps=[
          _MAXY_HINGE, _JOINT_LID,
          "14. [joint_limit] bound the [hinge] axis 0° to 110°"]))),
      "step_action reads the FIRST marker")

# THE PRECONDITION, which is the whole of what this check got wrong. Measured
# 2026-09-19 by driving the joint: base-first inverts every side, so the same
# (side, limit) pair that IS the defect under a lid-first joint is CORRECT
# under a base-first one. These four are the same two plans read both ways.
check("a BASE-first joint silences the max_y + 0..110 case",
      not [f for f in check_plan(plan(steps=[_MAXY_HINGE, _JOINT_BASE,
                                             _LIMIT_POS]))
           if "opens at" in f.text],
      "base-first max_y opens POSITIVE, so 0..110 is right — and grounding "
      "could flip it back, so the gate must not rule either way")
check("  ...and the max_y + -110..0 case too",
      not [f for f in check_plan(plan(steps=[_MAXY_HINGE, _JOINT_BASE,
                                             _LIMIT_NEG]))
           if "opens at" in f.text])
check("a plan with NO [joint] step at all is silent",
      not [f for f in check_plan(plan(steps=[_MAXY_HINGE, _LIMIT_POS]))
           if "opens at" in f.text],
      "the order is the precondition; with no joint there is no order")
# GROUNDING SWAPS THE MOVER AND IS A BUILD-TIME DECISION. 20260916_220103's
# plan reads "Turn 'Base' into a component named 'BasePart'" and its step 31
# printed "'BasePart' is GROUNDED" — so a plan that grounds anything is one
# this cannot rule on even when the order reads clean.
check("a plan that grounds anything is silent",
      not [f for f in check_plan(plan(steps=[
          _MAXY_HINGE, _JOINT_LID, _LIMIT_POS,
          "12. [make_component] Turn 'Base' into 'BaseComp', grounded"]))
           if "opens at" in f.text])
# TWO JOINTS ARE TWO ORDERS, the rule two hinges already follow. THE ORDER OF
# THE PAIR IS WHAT MAKES THIS CASE BITE: base-first THEN lid-first, so a check
# that simply kept the LAST joint it saw would read lid-first, judge the limit
# and fire. With `_JOINT_LID` first the case passes either way and proves
# nothing — that version was written first and the mutation walked through it.
check("two [joint] steps make it silent",
      not [f for f in check_plan(plan(steps=[
          _MAXY_HINGE, _JOINT_BASE, _JOINT_LID, _LIMIT_POS]))
           if "opens at" in f.text],
      "which order the limit belongs to is not decidable from the markers")
# THE ORDER IS READ FROM THE PLAN'S OWN NAMES, never from the words
# "lid"/"base": the joint's first component is tied to whichever of the
# [hinge] step's two bodies it shares a prefix with.
check("the order is read against the hinge step's own body names",
      _joint_lid_first("[joint] joint between 'Cover' and 'Tray'",
                       "[hinge] hinge between 'Tray' and 'Cover'") is True)
check("  ...and an ambiguous first name says nothing",
      _joint_lid_first("[joint] joint between 'Part1' and 'Part2'",
                       "[hinge] hinge between 'Tray' and 'Cover'") is None)
# THE PREFIX FLOOR IS LOAD-BEARING AT THE SHORT END. 'Cap' shares exactly one
# letter with 'Cover' and none with 'Tray', so a one-character floor would tie
# it to the lid and rule on a plan naming neither part — three is what keeps a
# single shared letter from deciding the sign.
check("  ...and one shared letter is not a match",
      _joint_lid_first("[joint] joint between 'Cap' and 'Tray'",
                       "[hinge] hinge between 'Tray' and 'Cover'") is None)
check("  ...end to end, so the floor cannot be loosened unnoticed",
      not [f for f in check_plan(plan(steps=[
          "1. [hinge] hinge 'Tray' to 'Cover' on the max_y edge",
          "2. [joint] revolute joint between 'Cap' and 'Tray'",
          "3. [joint_limit] limit 0° to 110°"])) if "opens at" in f.text])

# THE SIGN RULE IS SHARED WITH THE TEMPLATE, not restated here.
check("an unknown side has no opinion",
      fusion_actions.hinge_opens_positive("back") is None)

# THE CALL SITE, the trap this file records for the settled-row chip at
# `_settle`: every check above passes with the line deleted from check_plan.
check("check_plan itself runs it",
      any("opens at NEGATIVE" in f.text for f in check_plan(_wrong)),
      "the finding must come through check_plan, not only the helper")
# AN APPROXIMATION IS NOT A BOUND, and this is the one shape the record's own
# phrasing broke. 20260918_094710 — the first live plan ever to carry a
# [hinge], a [joint] AND a [joint_limit] — wrote its limit as
# "-80 deg ... 0 deg (lid opens upward ~80 deg)". The range is correct and
# NEGATIVE; the parenthetical MAGNITUDE made it look like it straddled zero,
# so the check went silent on the very case it exists for.
_RUN2_LIMIT = ("12. [joint_limit] Limit the revolute joint to -80° to "
               "0° (lid opens upward ~80°).")
check("a tilde magnitude is not read as a bound",
      _limit_side(_RUN2_LIMIT) == "negative", str(_limit_side(_RUN2_LIMIT)))
# ...and the same line as that run actually wrote it: U+2212 for the minus and
# U+202F narrow no-break spaces around the ellipsis, which is why the number is
# stripped of EVERY kind of space rather than only the ASCII one.
check("  ...through a Unicode minus and narrow no-break spaces",
      _limit_side("10. [joint_limit] Limit the revolute joint to "
                  "−80° … 0° "
                  "(lid opens upward ~80°).") == "negative")
check("  ...and the words do it too",
      _limit_side("limit to -80° to 0° (about 80° of swing)")
      == "negative")

# THE OTHER 44 LOGGED PHRASINGS ARE UNAFFECTED, which is what makes this safe:
# a parenthetical that states a REAL bound, or restates the magnitude with the
# same sign, still counts exactly as it did.
check("a parenthetical that IS a bound still counts",
      _limit_side("Limit to 0° (closed) and +90° (open)") == "positive")
check("  ...and one that restates the maximum still counts",
      _limit_side("minimum angle 0°, maximum angle 120° "
                  "(allowing the lid to open at least 120°)") == "positive")
check("a genuine two-way stop is still silent",
      _limit_side("limit -45° to 45°") is None)

# AND IT FIRES END TO END on that run's own steps, which is the whole point:
# the limit is right for max_y and would have been reported as wrong had the
# hinge side been readable — so this case pairs it with a side that IS.
check("the run-2 limit on a min_y hinge is REPORTED",
      any("opens at POSITIVE" in f.text for f in check_plan(plan(steps=[
          "1. [hinge] hinge 'Base' to 'Lid' on the min_y edge",
          "2. [joint] revolute joint between 'Lid' and 'Base'",
          _RUN2_LIMIT]))),
      "min_y opens positive, so a -80..0 bound is the wrong side")
check("  ...and on a max_y hinge it is silent, because it is correct there",
      not [f for f in check_plan(plan(steps=[
          "1. [hinge] hinge 'Base' to 'Lid' on the max_y edge",
          "2. [joint] revolute joint between 'Lid' and 'Base'",
          _RUN2_LIMIT]))
          if "opens at" in f.text])


# AN [enclosure] STEP HOLLOWS ITS BASE whatever words it is written in. The
# D4 screen read only the steps' prose, so a box plan whose enclosure step
# said "closure screws" and nothing about a shell was a lump to it — silent
# until then only because a later [face_pocket] said "pocket".
_box = ["1. [enclosure] Base and lid 93.5 x 65 x 30, closure screws M3, "
        "corner R5 -> 'Base' and 'Lid'",
        "2. [fillet_edges] Fillet the top edges of 'Lid' R1"]
check("an [enclosure] box is not told it was never hollowed",
      not [f for f in check_plan(plan("Raspberry Pi case", (93.5, 65, 30),
                                      steps=_box))
           if f.code == "D4" and "No step hollows" in f.text])
check("  ...while the same box built as a block still is",
      any(f.code == "D4" and f.blocking and "No step hollows" in f.text
          for f in check_plan(plan("Raspberry Pi case", (93.5, 65, 30), steps=[
              "1. [extrude_rectangle] a 93.5 x 65 x 30 block -> 'Base'",
              "2. [fillet_edges] Fillet the top edges of 'Base' R1"]))))


section("positions measured from a corner, on a body built round the origin")
# A live 2026-10-10 Pi 5 case built its box at x -45..45 and put its bosses at
# (10, 10) ... (84, 51), straight off the board's drawing; the bosses would not
# join and the build stalled. Three logged runs did this.
_FR_INTENT = {"envelope_mm": {"width": 90, "depth": 61, "height": 30}}


def _frame(steps):
    return design_checks._frame_findings({"steps": steps}, _FR_INTENT)


_CORNER = ["1. [user_parameters] sizes",
           "2. [enclosure] Build the base and lid, 90 x 61 x 30, closure screws.",
           "3. Add a boss at (10, 10).", "4. Add a boss at (84, 10).",
           "5. Add a boss at (10, 51).", "6. Add a boss at (84, 51)."]
_f = _frame(_CORNER)
check("corner positions on a centred enclosure are blocked, with both fixes",
      len(_f) == 1 and _f[0].blocking and "(84, 10)" in _f[0].text
      and "center_x_mm=45" in _f[0].text and "subtract (45, 30.5)" in _f[0].text,
      [x.text[:160] for x in _f])
check("centred positions on a centred body are silent",
      _frame(_CORNER[:2] + ["3. boss at (-35, -20)", "4. boss at (35, -20)",
                            "5. boss at (-35, 20)", "6. boss at (35, 20)"]) == [])
check("a body placed by its centre is silent",
      _frame([_CORNER[0], _CORNER[1].replace("closure screws",
              "closure screws, center_x_mm 45, center_y_mm 30.5")]
             + _CORNER[2:]) == [])
check("a body placed from its corner is silent",
      _frame([_CORNER[0], "2. [extrude_rectangle] block from (0, 0) to "
              "(90, 61), 30 tall"] + _CORNER[2:]) == [])
check("a negative position means the plan is not in the corner frame — silent",
      _frame(_CORNER + ["7. hinge knuckle at (-50, 0)"]) == [])
check("one stray position is not a frame — silent",
      _frame(_CORNER[:2] + ["3. boss at (10, 10)", "4. boss at (84, 10)"]) == [])
check("a plan with no centred-default body step is not judged",
      _frame(["1. [revolve_profile] mug", "2. handle at (84, 10)",
              "3. foot at (84, 51)"]) == [])
check("the check is reached from check_plan",
      any("CENTRED on the origin" in x.text for x in design_checks.check_plan(
          {"design_intent": {**_FR_INTENT, "archetype": "Case"},
           "parameters": [], "steps": _CORNER})))

section("a box and its lid composed by hand, when [enclosure] builds both")
_BOXED = ["1. [user_parameters] sizes",
          "2. [extrude_rectangle] base block 90 x 61 x 25 -> 'Base'",
          "3. [shell_body] shell 'Base' open at the top, wall 2",
          "4. bosses for M3 screws in each corner",
          "5. [extrude_rectangle] lid 90 x 61 x 2 on top -> 'Lid'"]
_e = design_checks._enclosure_findings({"steps": _BOXED})
check("a hand-composed box with a screwed lid is sent to [enclosure], closure screws",
      len(_e) == 1 and _e[0].blocking and "closure `screws`" in _e[0].text,
      [x.text[:120] for x in _e])
check("  ...a hinged one gets closure plain, for the [hinge] after it",
      "closure `plain`" in design_checks._enclosure_findings({"steps": [
          "1. [extrude_rectangle] box 80 x 60 x 40 -> 'Base'",
          "2. [shell_body] hollow it", "3. lid plate 2 mm",
          "4. [hinge] on the back edge"]})[0].text)
check("a plan already using [enclosure] is silent",
      design_checks._enclosure_findings({"steps": [
          "1. [enclosure] 90 x 61 x 25, closure screws",
          "2. [face_pocket] ports through the -Y side of 'Base'"]}) == [])
check("a revolved vessel with a cap is not a box — silent",
      design_checks._enclosure_findings({"steps": [
          "1. [revolve_profile] bottle body", "2. [shell_body] hollow it",
          "3. a screw lid on the neck"]}) == [])
check("a part that is only a lid, or a box with no cavity, is silent",
      design_checks._enclosure_findings({"steps": ["1. a lid 90 x 61 x 2"]}) == []
      and design_checks._enclosure_findings({"steps": [
          "1. [extrude_rectangle] solid base block", "2. a lid on top"]}) == [])

section("lid holes drilled again after [enclosure] closure screws drilled them")
_ENC = "2. [enclosure] base and lid: length=90, width=61, height=22, wall_mm=2, lid_mm=2, closure=screws, center_x_mm=45, center_y_mm=30.5"
_rd = design_checks._enclosure_redrill_findings({"steps": [
    "1. [user_parameters] sizes", _ENC,
    "3. [hole] clearance holes through lid_body at (5,5), (85,5), (5,56), (85,56)"]})
check("re-drilling the lid after a screwed [enclosure] is blocked, with the "
      "enclosure's OWN hole positions",
      len(_rd) == 1 and _rd[0].blocking and "(3.94, 3.94)" in _rd[0].text
      and "(86.06, 57.06)" in _rd[0].text, [x.text for x in _rd])
check("  ...a counterbore cut as a face_pocket on the lid counts too",
      len(design_checks._enclosure_redrill_findings({"steps": [
          _ENC, "3. [face_pocket] counterbore for the screw heads on Lid"]})) == 1)
check("  ...a hole in the BASE (a port, a vent) is silent",
      design_checks._enclosure_redrill_findings({"steps": [
          _ENC, "3. [hole] vent holes through the Base floor"]}) == [])
check("  ...and so is a lid hole after an enclosure that is NOT screwed",
      design_checks._enclosure_redrill_findings({"steps": [
          _ENC.replace("screws", "lip"), "3. [hole] a finger hole in the lid"]}) == [])

check("  ...and sends a counterbore to the enclosure's screw_head slot, never "
      "to its own centres: 20261012_231545 centred one as told and the kernel "
      "refused it",
      "screw_head counterbore" in _rd[0].text
      and "centre it on exactly" not in _rd[0].text, _rd[0].text)

section("[enclosure] screw_head counterbore needs a lid deep enough for the head")
_SUNK = _ENC + ", screw=M3, screw_head=counterbore"
_hf = design_checks._enclosure_head_findings({"steps": [_SUNK]})
check("a 2 mm lid cannot sink an M3 head flush: blocked, with the 4 mm to use",
      len(_hf) == 1 and _hf[0].blocking and "at least 4 mm thick" in _hf[0].text,
      [x.text for x in _hf])
check("  ...a 4 mm lid is silent",
      design_checks._enclosure_head_findings(
          {"steps": [_SUNK.replace("lid_mm=2", "lid_mm=4")]}) == [])
check("  ...plain heads on the 2 mm lid are silent",
      design_checks._enclosure_head_findings({"steps": [_ENC]}) == [])
check("  ...and the box is still READ, so the checks that measure it keep "
      "working on the plan whose lid is too thin",
      design_checks.box_size({"steps": [_SUNK]}) is not None)
check("  ...and check_plan carries the finding",
      any("at least 4 mm thick" in f.text for f in design_checks.check_plan(
          {"design_intent": {"archetype": "a case"}, "parameters": [],
           "steps": [_SUNK]}, None)))

section("a signature promising a lip the screwed [enclosure] cannot build")
# 20261012_212825 and _231545, verbatim: the lip went into the box step's
# prose, the box is closed with screws, and nothing built it.
_LIP_SIG = ("A 1 mm deep internal lip on the lid's inner perimeter that seats "
            "inside the base's outer wall, giving a self-locating fit.")
_PI_BOX = ("2. [enclosure] Build base and lid with screw closure: base external "
           "footprint external_length × external_width, height external_height "
           "- lid_thickness (lid sits on top), wall thickness wall_thickness, "
           "lid thickness lid_thickness; closure=screws, screw=M3, corner_r_mm=3. "
           + _LIP_SIG)
_lp = design_checks._enclosure_lip_promise_findings(
    {"signature": _LIP_SIG}, {"steps": ["1. [user_parameters] sizes", _PI_BOX,
                                        "3. [fillet_edges] the inner lip edges at R0.2"]})
check("a lip signature on a screw-closed [enclosure] with no step building it "
      "is blocked, even though the words are in the box step",
      len(_lp) == 1 and _lp[0].blocking and "step 2" in _lp[0].text
      and "closed with screws" in _lp[0].text, [x.text for x in _lp])
check("  ...a box closed with a lip builds it: silent",
      design_checks._enclosure_lip_promise_findings(
          {"signature": _LIP_SIG},
          {"steps": [_PI_BOX.replace("closure=screws, screw=M3", "closure=lip")
                     .replace("screw closure", "lid")]}) == [])
check("  ...a step that really makes geometry and names the lip may build it: "
      "silent",
      design_checks._enclosure_lip_promise_findings(
          {"signature": _LIP_SIG},
          {"steps": [_PI_BOX, "3. [extrude_rectangle] the lip ring under 'Lid', "
                              "operation join"]}) == [])
check("  ...and check_plan carries it",
      any("promises a lip" in f.text for f in design_checks.check_plan(
          {"design_intent": {"signature": _LIP_SIG}, "parameters": [],
           "steps": ["1. [user_parameters] sizes", _PI_BOX]}, None)))
check("  ...a signature with no lip in it: silent",
      design_checks._enclosure_lip_promise_findings(
          {"signature": "Recessed screw heads"}, {"steps": [_PI_BOX]}) == [])

section("an inspector asking for the R3 corners the [enclosure] already drew")
# 20261012_231545's inspector, verbatim. The box drew R3 into its footprint,
# the state lists only fillet radii, and the rebuild this started never ended.
_D1 = ("D1: Outer vertical edges lack the required R3 fillet; state fillet "
       "radii are R0.2 and R0.3 only, leaving sharp edges where a hand "
       "contacts the case.")
_ref = design_checks.refuted_issues([_D1], {"steps": [_PI_BOX]})
check("the objection is answered by the plan, with the box's radius",
      len(_ref) == 1 and "R3 into the footprint" in _ref[0][1], _ref)
check("  ...an unstated radius is the box's default 3, not sharp",
      len(design_checks.refuted_issues(
          [_D1], {"steps": [_PI_BOX.replace(", corner_r_mm=3", "")]})) == 1)
check("  ...a box drawn square (corner_r_mm=0) leaves the objection standing",
      design_checks.refuted_issues(
          [_D1], {"steps": [_PI_BOX.replace("corner_r_mm=3", "corner_r_mm=0")]})
      == [])
check("  ...an objection asking for a DIFFERENT radius stands",
      design_checks.refuted_issues(
          ["D1: the outer vertical edges are sharp; the intent asks for R6"],
          {"steps": [_PI_BOX]}) == [])
check("  ...as does one about an opening's edges, not the outside corners",
      design_checks.refuted_issues(
          ["D1: the USB opening's vertical edges are sharp"],
          {"steps": [_PI_BOX]}) == [])
check("  ...and with no [enclosure] at all",
      design_checks.refuted_issues(
          [_D1], {"steps": ["1. [extrude_rectangle] a block"]}) == [])

section("an [enclosure] not closed with screws, then screwed shut by hand")
_PLAIN = "2. [enclosure] base and lid: length_mm=90, width_mm=61, height_mm=34"
_hs = design_checks._enclosure_hand_screws_findings({"steps": [
    "1. [user_parameters] sizes", _PLAIN,
    "3. bosses: [rod] axis Z, diameter 6.4, joined to 'Base' at the corners",
    "4. [hole] clearance holes 3.2 through 'Lid' at the corners"]},
    "a screw on lid for m3 screws")
check("hand-built bosses and lid holes on a plain [enclosure] are sent to "
      "closure screws",
      len(_hs) == 1 and _hs[0].blocking and "closure screws" in _hs[0].text
      and "steps 3, 4" in _hs[0].text, [x.text[:120] for x in _hs])
check("  ...an [enclosure] already closed with screws is silent",
      design_checks._enclosure_hand_screws_findings({"steps": [
          _PLAIN + ", closure=screws", "3. [rod] boss"]}, "m3 screws") == [])
check("  ...as is a plain one for a [hinge] with no screw in sight",
      design_checks._enclosure_hand_screws_findings({"steps": [
          _PLAIN, "3. [hinge] on the back edge"]}, "a hinged box") == [])

section("an [enclosure]'s rounded corners are finished edges, not 'sharp on every edge'")
_TL = {"timeline": [{"entity_type": "ExtrudeFeature", "name": "Extrude1"},
                    {"entity_type": "ShellFeature", "name": "Shell1"}],
       "bodies": [{"name": "Base", "tangent_edges": 8}]}
_EP = {"steps": ["1. [enclosure] 91 x 62 x 29, closure screws"]}
check("a box from [enclosure] with smooth corners in the state is not D1",
      design_checks._finishing_findings(_TL, _EP) == [])
check("  ...but naming the action proves nothing without the smooth edges",
      len(design_checks._finishing_findings(
          {**_TL, "bodies": [{"name": "Base", "tangent_edges": 0}]}, _EP)) == 1)
check("  ...nor does an [enclosure] told corner_r_mm 0",
      len(design_checks._finishing_findings(
          _TL, {"steps": ["1. [enclosure] 91 x 62 x 29, corner_r_mm=0"]})) == 1)
check("  ...and a hand-built box with no fillet is still D1",
      len(design_checks._finishing_findings(
          _TL, {"steps": ["1. [extrude_rectangle] box", "2. [shell_body]"]})) == 1)

section("a part the user named, that no step builds")
_OPEN_BOX = {"steps": ["1. [extrude_rectangle] case block 90 x 61 x 20",
                       "2. [shell_body] open at the top, wall 2",
                       "3. [face_pocket] port cut-outs on the -Y side"]}
_np = design_checks._named_part_findings(
    _OPEN_BOX, "make a case for a raspberry pi 5 with a screw on lid for m3 screws")
check("a brief's lid that the plan never builds is blocked, quoting the brief",
      len(_np) == 1 and _np[0].blocking and "screw on lid" in _np[0].text
      and "[enclosure]" in _np[0].text, [x.text[:140] for x in _np])
check("  ...and a plan that builds it, in any of its words, is silent",
      design_checks._named_part_findings(
          {"steps": _OPEN_BOX["steps"] + ["4. a 2 mm cover plate on top"]},
          "a case with a screw on lid") == [])
check("  ...as is a brief that says it has NONE",
      design_checks._named_part_findings(_OPEN_BOX, "an open tray, no lid") == []
      and design_checks._named_part_findings(_OPEN_BOX, "a lidless box") == [])
check("  ...and a hinge or a handle the brief names is held to the same",
      len(design_checks._named_part_findings(_OPEN_BOX, "a box with a hinge")) == 1
      and len(design_checks._named_part_findings(_OPEN_BOX, "a mug with a handle")) == 1)
check("  ...silent with no brief at all",
      design_checks._named_part_findings(_OPEN_BOX, None) == [])

section("a brief that wants the plugs reachable, and a plan that cuts no opening")
_SHUT = {"steps": ["1. [enclosure] 91 x 62 x 29, closure screws",
                   "2. [face_pocket] lip-recess pocket on each boss",
                   "3. [fillet_edges] outer vertical edges R1"]}
_op = design_checks._named_part_findings(
    _SHUT, "a case for a raspberry pi 5, it needs all the plugs accessible")
check("no opening for the plugs the brief wants reachable is blocked",
      len(_op) == 1 and _op[0].blocking and "connectors reachable" in _op[0].text,
      [x.text[:120] for x in _op])
for _cut in ("4. [face_pocket] cut a pocket through the -Y wall to expose the "
             "HDMI/USB/Ethernet connectors",
             "4. Cut the port cutouts as four holes",
             "4. Cut port slots in the front face: USB-A slot_cut 12 x 4.5"):
    check(f"  ...a step that cuts an opening is enough: {_cut[3:40]!r}",
          design_checks._named_part_findings(
              {"steps": _SHUT["steps"] + [_cut]},
              "a case, all the plugs accessible") == [])
check("  ...and a brief with no ports in it is not judged",
      design_checks._named_part_findings(_SHUT, "a sealed box") == [])

section("a case for a device, sized for its bare circuit board")
def _dev(article, holds="Raspberry Pi 5 board", brief="a case, all the plugs accessible"):
    intent = {"function": {"mode": "encloses", "holds": holds, "article_mm": article}}
    return design_checks._device_height_findings(intent, {}, None, brief)


_dh = _dev([85, 56, 1.6])
check("a board with plugs, sized at its PCB thickness, is blocked",
      len(_dh) == 1 and _dh[0].blocking and "TALLEST CONNECTOR" in _dh[0].text)
check("  ...the device at its real height is silent", _dev([85, 56, 17]) == [])
check("  ...a low board (5 mm) clears the floor", _dev([65, 30, 5]) == [])
check("  ...an SD card is not a board", _dev([32, 24, 2.1], holds="SD card") == [])
check("  ...and with no connectors anywhere in sight it is not judged",
      _dev([85, 56, 1.6], brief="a sleeve for a circuit board, sealed") == [])


section("openings through one face that overlap are one opening")
# The live 2026-10-10 Pi 5 case: eight port slots along -Y, each running into
# the next. Every cut after the first found its space gone and failed.
_ports = {"parameters": [
    {"name": "wall_thickness", "value_mm": 2},
    {"name": "port_slot_height", "value_mm": 10},
    {"name": "slot1_width", "value_mm": 6.5}, {"name": "slot1_x", "value_mm": 10},
    {"name": "slot2_width", "value_mm": 13}, {"name": "slot2_x", "value_mm": 22},
    {"name": "slot3_width", "value_mm": 13}, {"name": "slot3_x", "value_mm": 34},
    {"name": "slot_z", "value_mm": 8}],
    "steps": [
        "1. [enclosure] Build base and lid: length 90, width 60, height 25",
        "2. [face_pocket] Cut port slot 1: width slot1_width, height "
        "port_slot_height, depth wall_thickness, through=yes on base_body's -Y "
        "face, centre at (slot1_x, wall_thickness/2, slot_z).",
        "3. [face_pocket] Cut port slot 2: width slot2_width, height "
        "port_slot_height, depth wall_thickness, through=yes on base_body's -Y "
        "face, centre at (slot2_x, wall_thickness/2, slot_z).",
        "4. [face_pocket] Cut port slot 3: width slot3_width, height "
        "port_slot_height, depth wall_thickness, through=yes on base_body's -Y "
        "face, centre at (slot3_x, wall_thickness/2, slot_z)."]}
_ov = design_checks._overlapping_opening_findings(_ports)
check("overlapping slots on one face are found", len(_ov) == 1, _ov)
check("the finding blocks", bool(_ov) and _ov[0].blocking, _ov)
check("it names the clashing steps and their spans",
      bool(_ov) and "steps 3 and 4 (15.5-28.5 and 27.5-40.5)" in _ov[0].text, _ov)
check("it gives the merged span", bool(_ov) and "15.5 to 40.5" in _ov[0].text, _ov)
check("slots 1 and 2 are 2.25 mm apart, which is wall enough",
      bool(_ov) and "steps 2 and 3" not in _ov[0].text, _ov)
check("check_plan carries it",
      any("overlap" in f.text for f in design_checks.check_plan(_ports)))

# Silence: spaced apart, on different faces, or numbers that cannot be read.
_spaced = json.loads(json.dumps(_ports))
_spaced["parameters"][7]["value_mm"] = 40          # slot3_x: 33.5-46.5
_spaced["parameters"][5]["value_mm"] = 24          # slot2_x: 17.5-30.5
check("openings 3 mm apart are silent",
      design_checks._overlapping_opening_findings(_spaced) == [])
_faces = json.loads(json.dumps(_ports))
_faces["steps"][2] = _faces["steps"][2].replace("-Y face", "+Y face")
check("the same span on opposite faces is silent",
      all("steps 2 and 3" not in f.text and "steps 3 and 4" not in f.text
          for f in design_checks._overlapping_opening_findings(_faces)))
_side = {"parameters": [], "steps": [
    "1. [face_pocket] Cut slot: width 10, height 4, through on the +X face, "
    "centre at (0, 10, 5).",
    "2. [face_pocket] Cut slot: width 10, height 4, through on the +X face, "
    "centre at (0, 30, 5)."]}
check("a side face is read along Y: 20 mm apart is silent",
      design_checks._overlapping_opening_findings(_side) == [])
_side["steps"][1] = _side["steps"][1].replace("(0, 30, 5)", "(0, 18, 5)")
check("a side face is read along Y: 8 mm apart with 10 mm widths overlaps",
      len(design_checks._overlapping_opening_findings(_side)) == 1)
_unknown = {"parameters": [], "steps": [
    "1. [face_pocket] Cut slot: width w_unknown, through on the -Y face, "
    "centre at (10, 0, 5).",
    "2. [face_pocket] Cut slot: width w_unknown, through on the -Y face, "
    "centre at (12, 0, 5)."]}
check("a width the plan never defines is not guessed",
      design_checks._overlapping_opening_findings(_unknown) == [])
check("a face written as a quoted slot value is read",
      len(design_checks._overlapping_opening_findings({"steps": [
          "1. [face_pocket] Cut A: face='-Y', width=12, height=7, centre at "
          "(-10, -30.5, 7), through=yes.",
          "2. [face_pocket] Cut B: face='-Y', width=12, height=7, centre at "
          "(0, -30.5, 7), through=yes."]})) == 1)
# 20261011_055920 wrote face_pocket's own slots: `length` along the face,
# `width` up it. USB-C at x -16.25..-3.75 and micro-HDMI at -3.75..6.25 met
# with no wall between them, and both read as "7 wide, no height" — skipped.
check("openings written in face_pocket's own slots (length along, width up)",
      len(design_checks._overlapping_opening_findings({"steps": [
          "11. [face_pocket] USB-C opening on the -Y face: length=12.5mm, "
          "width=7.0mm, depth=2, center at (-10.0, -32.0, 14.0) -> cut through "
          "'Base'.",
          "12. [face_pocket] Micro-HDMI 1 opening on the -Y face: length=10.0mm, "
          "width=7.0mm, depth=2, center at (1.25, -32.0, 14.0) -> cut through "
          "'Base'."]})) == 1)
# 20261011_095845 wrote every centre "center X = +44 mm, Y = 19.15 mm, Z =
# 15.1 mm + (8/2) = 19.1 mm" — and every check reading a centre skipped it.
check("a centre written as named coordinates, with its sum shown, is read",
      design_checks._centre_parts(
          "center X = +44 mm, Y = +34.9 mm, Z = 22.6 mm + (7/2) = 26.1 mm, "
          "operation cut") == ["+44 mm", "+34.9 mm", "26.1 mm"]
      and design_checks._plan_value("+34.9 mm", {}) == 34.9)
check("  ...and openings written that way are compared",
      len(design_checks._overlapping_opening_findings({"steps": [
          "9. [face_pocket] HDMI: face +X, width 17 mm, height 8 mm, center "
          "X = +44 mm, Y = 10 mm, Z = 19.1 mm, operation cut, through yes.",
          "10. [face_pocket] USB-C: face +X, width 12.5 mm, height 7 mm, center "
          "X = +44 mm, Y = 20 mm, Z = 19.1 mm, operation cut, through yes."]})) == 1)
check("a centre tuple that names its axes inside the brackets is read",
      len(design_checks._overlapping_opening_findings({"steps": [
          "7. [face_pocket] USB-A #1: face +Y, width 15 mm, height 8 mm, "
          "through=yes, centre at (x=-30, y=+30.5, z=10).",
          "8. [face_pocket] USB-A #2: face +Y, width 15 mm, height 8 mm, "
          "through=yes, centre at (x=-18, y=+30.5, z=10)."]})) == 1)
# 20261011_142659: five openings in one step, `face_pocket` unbracketed,
# later items "Z = same as above".
_five = {"steps": ["4. Add the port cutouts on the base side faces (through holes):\n"
                   "   a. RJ45 on +X face: face_pocket, face +X, centre at (X = 44, "
                   "Y = 10, Z = 10), width 16.5, height 14, through=yes.\n"
                   "   b. USB-A on +X face: face_pocket, face +X, centre at (X = 44, "
                   "Y = -2, Z = same as above), width 15, height 8, through=yes."]}
check("openings listed as lettered items of one step are each read",
      len(design_checks._opening_items(_five["steps"])) == 2
      and len(design_checks._overlapping_opening_findings(_five)) == 1)
check("a hole step is not read as an opening on a face",
      design_checks._overlapping_opening_findings({"steps": [
          "1. [hole] width 5 on the -Y face, centre at (10, 0, 5)",
          "2. [hole] width 5 on the -Y face, centre at (11, 0, 5)"]}) == [])

# The 2026-10-11 sweep's two false positives: a corner written "(-X,-Y)" read
# as a face, against a port on that face. And openings stacked one above the
# other share a span along the face without touching.
check("a corner written (-X,-Y) is not a face",
      design_checks._overlapping_opening_findings({"steps": [
          "3. [face_pocket] Cut lip-recess pocket on boss at (-X,-Y): width 6, "
          "height 6, through, center at (-40, -25, 22).",
          "8. [face_pocket] Cut port access on -X face: width 20, height 10, "
          "through, center at (-45, -24, 22)."]}) == [])
check("openings stacked at different heights are silent",
      design_checks._overlapping_opening_findings({"steps": [
          "1. [face_pocket] USB upper: width 13, height 6, through the -Y face, "
          "centre at (20, 0, 6)",
          "2. [face_pocket] USB lower: width 13, height 6, through the -Y face, "
          "centre at (20, 0, 14)"]}) == [])
check("blind pockets are not openings through the wall",
      design_checks._overlapping_opening_findings({"steps": [
          "1. [face_pocket] Label recess: width 13, height 6, depth 0.5 on the "
          "-Y face, centre at (20, 0, 6)",
          "2. [face_pocket] Logo recess: width 13, height 6, depth 0.5 on the "
          "-Y face, centre at (25, 0, 6)"]}) == [])
section("a lid the user asked to be screwed down is built with screws")
# Eight of the nineteen logged [enclosure] plans, all of them Pi 5 cases whose
# brief said "a screw on lid on the top for m3 screws", built the lid plain or
# on a lip, and the gate passed every one.
_pi_brief = ("make a case for a raspberry pi 5, it needs all the plugs "
             "accessible, and a screw on lid on the top for m3 screws.")
_pi_spec = {"part": "protective enclosure for Raspberry Pi 5",
            "constraints": ["removable top lid secured by M3 screws"]}


def _box(slots):
    return {"steps": ["1. [user_parameters] Create the parameters.",
                      f"2. [enclosure] Build the base and lid: length 93, width "
                      f"64, height 30, {slots}.",
                      "3. [make_component] File base_body as 'Base'."]}


for _cl in ("closure=lip", "closure `plain`", "wall_mm 2"):
    _f = design_checks._asked_closure_findings(_box(_cl), _pi_spec, _pi_brief)
    check(f"a screwed lid asked for, built with {_cl!r}: blocked",
          len(_f) == 1 and _f[0].blocking and "closure=screws" in _f[0].text
          and "screw=M3" in _f[0].text, _f)
check("the finding quotes what the user asked",
      "m3 screws" in design_checks._asked_closure_findings(
          _box("closure=lip"), None, _pi_brief)[0].text)
check("the spec alone is enough to ask",
      len(design_checks._asked_closure_findings(_box("closure=lip"), _pi_spec,
                                                "a pi 5 case")) == 1)
check("closure=screws at the asked size is silent",
      design_checks._asked_closure_findings(
          _box("closure=screws, screw=M3"), _pi_spec, _pi_brief) == [])
check("closure=screws at the default size, which is the asked M3, is silent",
      design_checks._asked_closure_findings(
          _box("closure `screws`"), _pi_spec, _pi_brief) == [])
_wrong = design_checks._asked_closure_findings(
    _box("closure=screws, screw=M2.5"), None, _pi_brief)
check("screws of the wrong size are named",
      len(_wrong) == 1 and "M2.5" in _wrong[0].text
      and "screw=M3" in _wrong[0].text, _wrong)
_m4 = design_checks._asked_closure_findings(
    _box("closure=screws"), None, "a box whose lid is held by four M4 bolts")
check("a different size asked, and the slot left at its M3 default",
      len(_m4) == 1 and "screw=M4" in _m4[0].text, _m4)
check("no screws asked for: silent",
      design_checks._asked_closure_findings(
          _box("closure=lip"), None, "a box with a lid for my pencils") == [])
check("a threaded screw-top lid is a different closure: silent",
      design_checks._asked_closure_findings(
          _box("closure=lip"), None, "a jar with a screw-top lid") == [])
check("screws that mount the board, not the lid: silent",
      design_checks._asked_closure_findings(
          _box("closure=lip"), None,
          "a case with a lid. Mount the board on top of standoffs with M2.5 "
          "screws.") == [])
check("cap screws are not a cap: silent",
      design_checks._asked_closure_findings(
          _box("closure=lip"), None, "fixed to the wall with M3 cap screws") == [])
check("a plan with no [enclosure] step is not this check's business",
      design_checks._asked_closure_findings(
          {"steps": ["1. [extrude_rectangle] a plate"]}, None, _pi_brief) == [])
check("check_plan carries it",
      any("screwed down" in f.text for f in design_checks.check_plan(
          _box("closure=lip"), _pi_spec, _pi_brief)))
section("a case's port openings, against the connectors they are for")
from agents.design_knowledge import CONNECTOR_OPENINGS, CONNECTORS  # noqa: E402

for _c in CONNECTORS.values():
    check(f"{_c.name}: the opening to cut is at least the plug's",
          all(a >= b for a, b in zip(_c.size_mm, _c.min_mm)))
    check(f"{_c.name}: in the table the agents are shown",
          _c.name in CONNECTOR_OPENINGS)
# 20261011_070636: the spec gave openings as bare pairs ("[[0,-30]]") and the
# builder paused to ask the USER which two axes they were.
import agents.requirementsAgent as _req  # noqa: E402
check("the spec places an opening by named coordinates, never a bare pair",
      '"along_mm"' in _req.INSTRUCTIONS and '"z_mm"' in _req.INSTRUCTIONS
      and "bare pair" in _req.INSTRUCTIONS)
check("the planner is told an opening's centre is three world coordinates",
      "THREE world coordinates" in CONNECTOR_OPENINGS)
check("every connector the table holds can be named",
      {n for n, _ in design_checks._CONNECTOR_NAMES} == set(CONNECTORS))

_ports_brief = "make a case for a raspberry pi 5, it needs all the plugs accessible"


def _case(*openings, article=(85, 56, 20)):
    return {"design_intent": {"function": {
        "mode": "encloses", "holds": "Raspberry Pi 5 board",
        "article_mm": list(article)}},
        "parameters": [{"name": "usbc_w", "value_mm": 12.5},
                       {"name": "usbc_h", "value_mm": 7}],
        "steps": ["1. [enclosure] base and lid, closure=screws"]
        + [f"{i}. {o}" for i, o in enumerate(openings, 2)]}


_cf = design_checks._connector_findings
# 20261011_033724: seven openings, all through the lid, none named.
_lid = _case(*["[face_pocket] Cut a through slot on the lid's outer face: "
               f"width=12 mm, height=3 mm, center at X={x} mm, Y=-20 mm"
               for x in (-30, 0, 30)])
_f = _cf(_lid, None, _ports_brief)
check("a port case whose every opening goes through the lid is blocked",
      len(_f) == 1 and _f[0].blocking and "side wall" in _f[0].text, _f)
check("one opening in a wall clears it",
      _cf(_case(_lid["steps"][1][3:], _lid["steps"][2][3:],
                "[face_pocket] Cut a through slot on base_body's -Y face: "
                "width=12, height=7, centre at (0, -30, 10)"),
          None, _ports_brief) == [])
check("a brief with no ports in it: openings in the lid are its business",
      _cf(_lid, None, "a box with a lid for my pencils") == [])

_f = _cf(_case("[face_pocket] USB-C opening through the lid: width 12.5, "
               "height 7"), None, _ports_brief)
check("a named edge connector cut through the lid is blocked",
      len(_f) == 1 and "USB-C" in _f[0].text and "sideways" in _f[0].text, _f)
check("a header reached through the lid is right",
      _cf(_case("[face_pocket] GPIO header opening through the lid: width 52, "
                "height 6"), None, _ports_brief) == [])

_f = _cf(_case("[face_pocket] Ethernet opening through the -X wall: width 14, "
               "height 6, centre at (-45, 0, 10)"), None, _ports_brief)
check("an RJ45 opening of 14 x 6 is too small, and the size to cut is given",
      len(_f) == 1 and "12.5 x 11.5" in _f[0].text and "16.5 x 14" in _f[0].text,
      _f)
check("sizes are resolved through the plan's parameters",
      _cf(_case("[face_pocket] USB-C opening through the -Y wall: width usbc_w, "
                "height usbc_h"), None, _ports_brief) == [])
check("the opening's two sizes may come either way round",
      _cf(_case("[face_pocket] USB-C opening through the -Y wall: width 4, "
                "height 10"), None, _ports_brief) == [])
check("a micro-HDMI opening is not judged as a full HDMI one",
      _cf(_case("[face_pocket] micro-HDMI opening through the -Y wall: width "
                "10, height 7"), None, _ports_brief) == [])
check("a round audio opening is judged by its diameter",
      len(_cf(_case("[hole] audio jack opening through the +Y wall, diameter "
                    "3"), None, _ports_brief)) == 1
      and _cf(_case("[hole] audio jack opening through the +Y wall, diameter "
                    "7"), None, _ports_brief) == [])
check("each lettered opening of one step is held to its own connector",
      len(_cf(_case("[face_pocket] Add the port cutouts (through):\n"
                    "   a. USB-C on the -Y wall: face_pocket, width 12.5, height 7\n"
                    "   b. Ethernet on the -Y wall: face_pocket, width 14, height 6"),
              None, _ports_brief)) == 1)
check("one opening for two connectors is not held to either's size",
      _cf(_case("[face_pocket] USB-A and Ethernet opening through the +X "
                "wall: width 20, height 6"), None, _ports_brief) == [])

# The device's height: 6, 1.6 and 10 mm Pi 5s were planned, and the Ethernet
# jack alone stands 13.5 over its board.
_tall = _cf(_case(article=(85, 56, 10)), None,
            "a Pi case with access to the USB, Ethernet and HDMI ports")
check("a device planned under its tallest connector is blocked",
      len(_tall) == 1 and "RJ45 Ethernet" in _tall[0].text
      and "15.1" in _tall[0].text, _tall)
check("a device tall enough for it is silent",
      _cf(_case(article=(85, 56, 17)), None,
          "a Pi case with access to the USB, Ethernet and HDMI ports") == [])
check("a holder for a connector's own cable is sized by the cable",
      _cf({"design_intent": {"function": {
          "mode": "encloses", "holds": "an HDMI cable's plug end",
          "article_mm": [21, 11, 40]}}, "steps": []},
          None, "a dock that holds an HDMI plug") == [])
check("a part holding something that is not a device is not sized by plugs",
      _cf({"design_intent": {"function": {
          "mode": "encloses", "holds": "a bundle of patch cables",
          "article_mm": [5, 5, 100]}}, "steps": []},
          None, "a comb that keeps my Ethernet leads tidy") == [])
check("check_plan carries it",
      any("goes through the lid" in f.text
          for f in design_checks.check_plan(_lid, None, _ports_brief)))


# 20261011_041913: the spec named an RJ45 opening 16.5 x 14 and declared the
# Pi it was for 85 x 56 x 2 — the bare board — and the gate then held the plan
# to both. The floor is certain, so the harness raises the spec, once.
_dev_spec = {"part": "case for a Raspberry Pi 5",
             "article": {"what": "Raspberry Pi 5 board", "size_mm": [85, 56, 2],
                         "count": 1, "source": "research"},
             "features": [{"type": "opening", "for": "RJ45 Ethernet",
                           "face": "-Y", "width_mm": 16.5, "height_mm": 14}],
             "assumptions": ["board 2 mm thick"]}
_raised = design_checks.raise_device_height(_dev_spec, "a pi 5 case")
check("a device declared as its bare board is raised to its connectors",
      _raised is not None and _raised[0]["article"]["size_mm"] == [85, 56, 15.1],
      _raised)
check("  ...and the spec says so in its assumptions",
      _raised is not None and "raised from 2 to 15.1" in
      _raised[0]["assumptions"][-1] and "RJ45" in _raised[1], _raised)
check("  ...without touching the spec it was given",
      _dev_spec["article"]["size_mm"] == [85, 56, 2])
_cased = design_checks.raise_device_height(
    dict(_dev_spec, dimensions_mm={"length": 90, "width": 61, "height": 11}),
    "a pi 5 case")
check("a case height under the raised device is left for the planner",
      _cased is not None and "height" not in _cased[0]["dimensions_mm"]
      and _cased[0]["dimensions_mm"]["length"] == 90
      and "left for the planner" in _cased[1], _cased)
_tall_case = design_checks.raise_device_height(
    dict(_dev_spec, dimensions_mm={"length": 90, "width": 61, "height": 24}),
    "a pi 5 case")
check("  ...and one tall enough for it is kept",
      _tall_case is not None and _tall_case[0]["dimensions_mm"]["height"] == 24)
check("a device already that tall is left alone",
      design_checks.raise_device_height(
          dict(_dev_spec, article=dict(_dev_spec["article"],
                                       size_mm=[85, 56, 17])), "a pi case")
      is None)
check("a size the user gave is never overruled",
      design_checks.raise_device_height(_dev_spec,
                                        "a case for my 85 x 56 x 2 mm board")
      is None)
check("a spec with no article has nothing to raise",
      design_checks.raise_device_height({"part": "a box"}, "a box") is None)
check("an article that is not a device is not sized by plugs",
      design_checks.raise_device_height(
          dict(_dev_spec, article={"what": "patch cables",
                                   "size_mm": [5, 5, 100]}), "cable comb")
      is None)

import pipeline as _plr  # noqa: E402
_saved_decide = _plr.get_agent_decision
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _dev_spec}), agent)
    _ctxr = _plr.PipelineContext(brief="make a case for a raspberry pi 5")
    _plr.stage_requirements(_ctxr)
    check("the REAL requirements stage raises the device before planning",
          _ctxr.requirements["article"]["size_mm"][2] == 15.1,
          _ctxr.requirements.get("article"))
finally:
    _plr.get_agent_decision = _saved_decide
section("a lid nobody asked for is dropped from the spec")
# 20261012_073018: "a holder for 6 AA batteries standing upright" was given a
# snap-fit lid by the spec, and the planner spent three gate rounds on it.
_aa_spec = {"part": "Holder for six AA batteries",
            "features": [{"type": "hole", "diameter_mm": 14.7, "depth_mm": 40},
                         {"type": "closure", "by": "snap fit"}],
            "assumptions": ["Lid thickness assumed 2 mm"]}
_AA_BRIEF = ("A holder for six AA batteries arranged upright in two rows of "
             "three, to securely hold the batteries in place.\n\nThe user's "
             "own words:\nmake a holder for 6 AA batteries standing upright, "
             "in two rows of three")
_dropped = design_checks.drop_unasked_closure(_aa_spec, _AA_BRIEF)
check("a holder the user never asked to close loses its closure",
      _dropped is not None
      and not design_checks.spec_closures(_dropped[0])
      and len(_dropped[0]["features"]) == 1
      and "no [enclosure]" in _dropped[0]["assumptions"][-1], _dropped)
check("  ...and the spec it was handed is not changed in place",
      len(_aa_spec["features"]) == 2)
for _words in ("make a case for a raspberry pi 5",
               "a box for my SD cards",
               "an AA holder with a lid",
               "a battery holder, closed with two M3 screws",
               "a pill organiser that snaps shut",
               "a dust cover for the board",
               "an enclosure for a sensor",
               "a hinged holder for 6 AA cells"):
    check(f"  ...kept when the user said {_words!r}",
          design_checks.drop_unasked_closure(_aa_spec, _words) is None)
check("  ...a spec with no closure has nothing to drop",
      design_checks.drop_unasked_closure(
          {"features": [{"type": "hole"}]}, "a holder") is None)
check("  ...nor does a spec with no features",
      design_checks.drop_unasked_closure({"part": "x"}, "a holder") is None)
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _aa_spec}), agent)
    _ctxl = _plr.PipelineContext(brief=_AA_BRIEF)
    _plr.stage_requirements(_ctxl)
    check("the REAL requirements stage drops it before planning",
          not design_checks.spec_closures(_ctxl.requirements),
          _ctxl.requirements.get("features"))
    _ctxl.requirements = dict(_aa_spec)
    _plr.stage_requirements(_ctxl, instruction="make the pockets 1 mm wider")
    check("  ...but a lid the spec being changed already had is kept",
          design_checks.spec_closures(_ctxl.requirements),
          _ctxl.requirements.get("features"))
finally:
    _plr.get_agent_decision = _saved_decide
section("a spec's pockets leave a floor and the article standing proud")
# 20261012_093056: six AA cells, a 48 mm block, every pocket 48 mm deep "to
# leave 2 mm of battery protruding for grip". The gate held the plan to 44;
# the inspector held the build to the spec's 48 and the builder cut through
# the floor twice. And the spec recorded no `article` at all.
def _cells(depth, **extra):
    return {"part": "Holder for six AA batteries",
            "dimensions_mm": {"length": 51.2, "width": 34.8, "height": 48.0},
            "features": [{"type": "pocket", "diameter_mm": 14.9,
                          "depth_mm": depth, "positions_mm": [x, y]}
                         for x in (-16.4, 0, 16.4) for y in (-8.2, 8.2)]
            + [{"type": "fillet", "radius_mm": 2}],
            "article": {"what": "AA battery", "size_mm": [14.5, 14.5, 50.5],
                        "count": 6, "source": "research"},
            "assumptions": ["pocket depth 48 mm to leave 2 mm proud"], **extra}
_HOLD = "make a holder for 6 AA batteries standing upright"
_sl = design_checks.sink_less(_cells(48.0), _HOLD)
check("pockets that sink the article are made shallow enough to grip",
      _sl is not None and {f.get("depth_mm") for f in _sl[0]["features"]
                           if f["type"] == "pocket"} == {44.5}
      and _sl[0]["features"][-1] == {"type": "fillet", "radius_mm": 2}, _sl)
check("  ...the spec's own depth assumption is replaced by the reason",
      _sl is not None and not any("2 mm proud" in a
                                  for a in _sl[0]["assumptions"])
      and "6 mm" in _sl[1], _sl and _sl[0]["assumptions"])
check("  ...and the spec handed in is not changed in place",
      _cells(48.0)["features"][0]["depth_mm"] == 48.0)
# 20261012_102504: 51 mm pockets in a 54 mm block were made 44.5 deep and the
# block kept its 54 — a 9.5 mm floor where the spec had chosen 3.
_tall = dict(_cells(51.0), dimensions_mm={"length": 53, "width": 36,
                                          "height": 54.0})
_kept = design_checks.sink_less(_tall, _HOLD)
check("  ...and the part shrinks with them, keeping the spec's own floor",
      _kept is not None and _kept[0]["dimensions_mm"]["height"] == 47.5
      and _kept[0]["dimensions_mm"]["length"] == 53 and "47.5 mm tall" in _kept[1],
      _kept and (_kept[0]["dimensions_mm"], _kept[1]))
check("  ...but a part whose pockets left no floor keeps its height to be asked about",
      _sl is not None and _sl[0]["dimensions_mm"]["height"] == 48.0)

for _why, _spec, _brief in (
        ("already shallow enough", _cells(44.0), _HOLD),
        ("a size the user gave", _cells(48.0), _HOLD + ", pockets 48 mm deep"),
        ("an installed article", dict(_cells(48.0), article={
            "what": "round magnet", "size_mm": [14.5, 14.5, 50.5]}), _HOLD),
        ("a lid over the mouth", _cells(48.0, ), _HOLD + " with a lid"),
        ("a finger notch the spec lists", dict(_cells(48.0), features=_cells(
            48.0)["features"] + [{"type": "finger notch", "width_mm": 12}]),
         _HOLD),
        ("an article too short to stand 6 mm proud and be held",
         dict(_cells(10.0), article={"what": "coin cell",
                                     "size_mm": [10, 10, 11]}), _HOLD),
        ("a pocket not sized for the article on end",
         dict(_cells(48.0), article={"what": "AA battery",
                                     "size_mm": [20, 20, 50.5]}), _HOLD),
        ("no article", {k: v for k, v in _cells(48.0).items()
                        if k != "article"}, _HOLD)):
    if "lid" in _brief:
        _spec = dict(_spec, features=_spec["features"]
                     + [{"type": "closure", "by": "snap fit"}])
    check(f"  ...left alone: {_why}",
          design_checks.sink_less(_spec, _brief) is None)

_floor = [f.text for f in design_checks.spec_findings(
    _cells(48.0), _HOLD) if "no floor" in f.text]
check("a blind pocket as deep as the part is sent back: it has no floor",
      len(_floor) == 1 and "6 blind pocket" in _floor[0], _floor)
check("  ...silent for pockets that leave one",
      not [f for f in design_checks.spec_findings(_cells(44.0), _HOLD)
           if "no floor" in f.text])
check("  ...and for a pocket stated to go through",
      not [f for f in design_checks.spec_findings(dict(_cells(48.0), features=[
          dict(f, through="yes") for f in _cells(48.0)["features"]]), _HOLD)
           if "no floor" in f.text])
_no_art = {k: v for k, v in _cells(44.0).items() if k != "article"}
check("a holder's spec with pockets and no article is sent back for one",
      any("records no `article`" in f.text
          for f in design_checks.spec_findings(_no_art, _HOLD)))
check("  ...silent once it records one",
      not any("records no `article`" in f.text
              for f in design_checks.spec_findings(_cells(44.0), _HOLD)))
check("  ...and for a part that holds nothing",
      not any("records no `article`" in f.text
              for f in design_checks.spec_findings(
                  _no_art, "a paperweight with six decorative recesses")))
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _cells(48.0)}), agent)
    _ctxs = _plr.PipelineContext(brief=_HOLD)
    _plr.stage_requirements(_ctxs)
    check("the REAL requirements stage hands the planner the grip depth",
          {f.get("depth_mm") for f in _ctxs.requirements["features"]
           if f["type"] == "pocket"} == {44.5},
          _ctxs.requirements.get("features"))
finally:
    _plr.get_agent_decision = _saved_decide
section("the article a holder holds is recorded from verified research")
# 20261012_105938: five USB drives, a spec with five pockets and no article,
# sent back for one and answered again without it. Research had verified the
# sizes; the harness records them.
import research as _rs  # noqa: E402


def _fact(field, value, mm, status=_rs.VERIFIED):
    return _rs.Fact(field=field, value=value, value_mm=mm, status=status)


_USB_FACTS = [_fact("thickness", "Less than 0.5 inches", 12.7),
              _fact("maximum_length", "3 inches", 76.2),
              _fact("maximum_width", "1 inch", 25.4)]
_USB_SPEC = {"dimensions_mm": {"length": 155, "width": 24.7, "height": 82.2},
             "features": [{"type": "pocket", "width_mm": 27.4, "depth_mm": 60}]}
_USB_BRIEF = ("A desk holder for five USB drives.\n\nThe user's own words:\n"
              "make a desk holder for 5 USB flash drives standing upright")
_rec = design_checks.article_from_research(_USB_SPEC, _USB_FACTS,
                                           "USB flash drive", _USB_BRIEF)
check("a holder's missing article is recorded from the verified sizes",
      _rec is not None and _rec[0]["article"] == {
          "what": "USB flash drive", "size_mm": [76.2, 25.4, 12.7],
          "source": "research", "count": 5}, _rec and _rec[0].get("article"))
_aa_facts = [_fact("diameter", "13.7–14.5", 13.7), _fact("length", "49.5–50.5", 49.5),
             _fact("diameter_mm", "14.2", 14.2)]
_rec_aa = design_checks.article_from_research(
    {"features": [{"type": "pocket", "diameter_mm": 14.4, "depth_mm": 40}]},
    _aa_facts, "AA battery", "make a holder for six AA batteries")
check("  ...each size the largest the facts give: a range's upper end",
      _rec_aa is not None and _rec_aa[0]["article"]["size_mm"] == [14.5, 14.5, 50.5]
      and _rec_aa[0]["article"]["count"] == 6, _rec_aa and _rec_aa[0]["article"])
_rec_usb2 = design_checks.article_from_research(
    _USB_SPEC, _USB_FACTS + [_fact("length", "1.5 to 3 inches", 38.1)],
    "USB flash drive", _USB_BRIEF)
check("  ...and the shortest a verified length range gives, for the depth",
      _rec_usb2 is not None and _rec_usb2[0]["article"]["size_mm"][0] == 76.2
      and _rec_usb2[0]["article"].get("shortest_mm") == 38.1,
      _rec_usb2 and _rec_usb2[0]["article"])
_usb_upright = {"dimensions_mm": {"length": 155, "width": 24.7, "height": 74.2},
                "features": [{"type": "pocket", "length_mm": 27.4,
                              "width_mm": 14.5, "depth_mm": 70.2}],
                "article": {"what": "USB flash drive",
                            "size_mm": [76.2, 25.4, 12.7], "shortest_mm": 38.1}}
_sl_usb = design_checks.sink_less(_usb_upright, _USB_BRIEF)
check("  ...which sink_less lets stand proud, not the longest",
      _sl_usb is not None and _sl_usb[0]["features"][0]["depth_mm"] == 32.1
      and _sl_usb[0]["dimensions_mm"]["height"] == 36.1,
      _sl_usb and (_sl_usb[0]["features"], _sl_usb[0]["dimensions_mm"]))
check("  ...nothing when the facts lack a size",
      design_checks.article_from_research(_USB_SPEC, _USB_FACTS[1:],
                                          "USB flash drive", _USB_BRIEF) is None)
check("  ...nothing from facts that were not verified",
      design_checks.article_from_research(
          _USB_SPEC, [_fact(f.field, f.value, f.value_mm, _rs.MISQUOTED)
                      for f in _USB_FACTS], "USB flash drive", _USB_BRIEF) is None)
check("  ...nothing when the spec already records one",
      design_checks.article_from_research(
          dict(_USB_SPEC, article={"what": "x", "size_mm": [1, 2, 3]}),
          _USB_FACTS, "USB flash drive", _USB_BRIEF) is None)
check("  ...nor for a part that holds nothing",
      design_checks.article_from_research(
          _USB_SPEC, _USB_FACTS, "USB flash drive",
          "a paperweight with five decorative recesses") is None)
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _USB_SPEC}), agent)
    _ctxu = _plr.PipelineContext(brief=_USB_BRIEF)
    _ctxu.research = _rs.Research(subject="USB flash drive", facts=_USB_FACTS)
    _plr.stage_requirements(_ctxu)
    check("the REAL requirements stage records it when the agent will not",
          (_ctxu.requirements.get("article") or {}).get("size_mm")
          == [76.2, 25.4, 12.7], _ctxu.requirements.get("article"))
finally:
    _plr.get_agent_decision = _saved_decide
section("a case for a known board builds its box with [enclosure]")
# 20261012_114328: a Pi 4 case built its own box and eleven openings of its
# own, on the wrong faces, and none of the board machinery saw it.
_pi4_plan = {"design_intent": {"archetype": "protective enclosure",
                               "function": {"holds": "a Raspberry Pi 4 board"}},
             "parameters": [],
             "steps": ["1. [extrude_rectangle] Base block 90 x 61 x 19 mm -> 'Base'.",
                       "2. [shell_body] Shell 'Base', top removed, wall 2 mm.",
                       "3. [revolve_profile] Standoff at (-29, -24.5), diameter 6.",
                       "4. [extrude_rectangle] Lid 90 x 61 x 2 mm -> 'Lid'."]}
_PI4_BRIEF = "make a case for a raspberry pi 4 with every port reachable"
_bx = design_checks._board_case_box_findings(_pi4_plan, {}, _PI4_BRIEF)
check("a Pi 4 case planned without [enclosure] is sent back to use it",
      len(_bx) == 1 and _bx[0].blocking and "Raspberry Pi 4" in _bx[0].text
      and "ONE [enclosure] step" in _bx[0].text, [f.text for f in _bx])
check("  ...and check_plan raises it",
      any("no step builds it with [enclosure]" in f.text
          for f in design_checks.check_plan(_pi4_plan, {}, brief=_PI4_BRIEF)))
_with_box = dict(_pi4_plan, steps=["1. [enclosure] Build base and lid: length "
                                   "95, width 66, height 30, wall 2, lid 2, "
                                   "closure='screws'."])
check("  ...silent once it does",
      design_checks._board_case_box_findings(_with_box, {}, _PI4_BRIEF) == [])
check("  ...silent for a mount, which is not a box",
      design_checks._board_case_box_findings(
          dict(_pi4_plan, design_intent={"archetype": "mounting plate",
                                         "function": {"holds": "a Raspberry Pi 4"}}),
          {}, "make a wall mount plate for a raspberry pi 4") == [])
check("  ...and for a box that holds no board the table knows",
      design_checks._board_case_box_findings(
          dict(_pi4_plan, design_intent={"archetype": "box",
                                         "function": {"holds": "a Jetson Nano"}}),
          {}, "make a case for a jetson nano") == [])
section("a case for a known board records the board as its article")
# 20261012_120658: a Pi 4 case spec with no article and a 7 mm case height;
# the reviewer stopped the run to ask how tall the case should be.
_pi4_spec = {"part": "Raspberry Pi 4 Model B case with removable lid",
             "dimensions_mm": {"length": 90, "width": 61, "height": 7}}
_PI4_SAID = "make a case for a raspberry pi 4 with every port reachable"
_ab = design_checks.article_from_board(_pi4_spec, _PI4_SAID)
check("the board the case is for is recorded from the table, at its tallest",
      _ab is not None and _ab[0]["article"] == {
          "what": "Raspberry Pi 4", "size_mm": [85.0, 56.0, 17.6],
          "count": 1, "source": "table"}, _ab and _ab[0]["article"])
check("  ...and a case height shorter than the board is left to be derived",
      _ab is not None and _ab[0]["dimensions_mm"] == {"length": 90, "width": 61},
      _ab and _ab[0]["dimensions_mm"])
_ab5 = design_checks.article_from_board(
    {"part": "Raspberry Pi 5 case", "dimensions_mm": {"height": 20}},
    "make a case for a raspberry pi 5")
check("  ...a Pi 5 at its stacked USB-A too, and a case tall enough keeps its height",
      _ab5 is not None and _ab5[0]["article"]["size_mm"][2] == 17.6
      and _ab5[0]["dimensions_mm"] == {"height": 20},
      _ab5 and (_ab5[0]["article"], _ab5[0]["dimensions_mm"]))
check("  ...a height the user gave stays",
      design_checks.article_from_board(_pi4_spec, _PI4_SAID + ", 7 mm tall")[0]
      ["dimensions_mm"]["height"] == 7)
check("  ...and sink_less reads a spec with an article and no features",
      design_checks.sink_less(_ab[0], _PI4_SAID) is None)
check("  ...nothing when the spec already records an article",
      design_checks.article_from_board(
          dict(_pi4_spec, article={"what": "x", "size_mm": [1, 2, 3]}),
          _PI4_SAID) is None)
check("  ...nor for a case for a board the table does not hold",
      design_checks.article_from_board(
          {"part": "Jetson Nano case"}, "make a case for a jetson nano") is None)
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _pi4_spec}), agent)
    _ctxb = _plr.PipelineContext(brief=_PI4_SAID)
    _plr.stage_requirements(_ctxb)
    check("the REAL requirements stage records it before planning",
          (_ctxb.requirements.get("article") or {}).get("what") == "Raspberry Pi 4"
          and "height" not in _ctxb.requirements.get("dimensions_mm", {}),
          _ctxb.requirements)
finally:
    _plr.get_agent_decision = _saved_decide
section("a box whose corners [enclosure] rounds has broken its edges")
# 20261012_124230: the planner added "fillet the outer vertical edges", the
# repair removed it ([enclosure] already rounds them), D1 then blocked for no
# edge break, and the planner added it again — two planner calls for nothing.
def _d1(steps):
    plan = {"design_intent": {"archetype": "a box"}, "parameters": [],
            "steps": steps}
    return [f for f in design_checks.check_plan(plan)
            if "breaks any edge" in f.text or "breaks edges, but" in f.text]


_BOX = ("1. [enclosure] Build base and lid: length_mm=101, width_mm=69, "
        "height_mm=28, wall=2, lid=2, closure='screws'.")
check("a plan whose only edge treatment is [enclosure]'s rounding passes D1",
      _d1([_BOX, "2. [make_component] Base -> 'Base'."]) == [],
      [f.text[:80] for f in _d1([_BOX])])
check("  ...but not a box built with square corners and no fillet",
      len(_d1([_BOX.replace("closure=", "corner_r_mm=0, closure="),
               "2. [make_component] Base -> 'Base'."])) == 1)
check("  ...nor a plan with no box and no fillet",
      len(_d1(["1. [extrude_rectangle] Block 40 x 30 x 10 mm -> 'Block'."])) == 1)
section("an inspector objection the plan itself answers")
_ENC = {"steps": ["1. [enclosure] Build base and lid: length_mm=60, width_mm=40, "
                  "height_mm=30, closure='screws'."]}
_J = "D5: Base and Lid are separate bodies with no joint relationship"
check("'base and lid have no joint' on an [enclosure] plan is answered by it",
      [i for i, _ in design_checks.refuted_issues([_J], _ENC)] == [_J])
check("  ...but not on a hinged box, where a missing hinge is a real claim",
      design_checks.refuted_issues([_J], {"steps": _ENC["steps"] + [
          "2. [hinge] Hinge the lid to the base along the back edge."]}) == [])
check("  ...nor on a plan that composed its own box",
      design_checks.refuted_issues([_J], {"steps": [
          "1. [extrude_rectangle] Base 60 x 40 x 28.",
          "2. [extrude_rectangle] Lid 60 x 40 x 2."]}) == [])
check("an objection that says itself nothing fails is answered by itself",
      len(design_checks.refuted_issues(
          ["D6: base_span is 101 mm, so D6 (wrong stance) is not violated"],
          {"steps": []})) == 1)
for _o in ("D2: The OUTLINE shows a solid black rectangle with no openings, but "
           "every port must be reachable",
           "D1: Edges appear sharp in the OUTLINE view, indicating missing fillets",
           "D1: The OUTLINE view is missing — a solid black rectangle indicates the "
           "silhouette could not be read"):
    check(f"an OUTLINE misread is answered by what the outline is: {_o[:40]!r}",
          len(design_checks.refuted_issues([_o], {"steps": []})) == 1)
check("  ...but a PROFILE objection read off the outline stands",
      design_checks.refuted_issues(
          ["D2: the OUTLINE shows the widest point at the top, not the belly the "
           "plan committed to"], {"steps": []}) == [])
check("  ...while a real objection on the same plan stands",
      design_checks.refuted_issues(
          ["D2: the USB-C opening is 3 mm short of the plug"], _ENC) == [])
section("a known board's case is told, in its spec, that it is [enclosure]")
# Four of four Pi 4 case runs planned their own box first and were sent back.
_bn = design_checks.board_case_note(_pi4_spec, _PI4_SAID)
check("the spec of a Pi 4 case says it is ONE [enclosure] step",
      _bn is not None and "ONE [enclosure] step" in _bn[0]["assumptions"][-1]
      and "Raspberry Pi 4" in _bn[0]["assumptions"][-1], _bn)
check("  ...once",
      _bn is not None and design_checks.board_case_note(_bn[0], _PI4_SAID) is None)
check("  ...not for a mount",
      design_checks.board_case_note({"part": "wall mount plate"},
                                    "make a wall mount plate for a raspberry pi 4")
      is None)
check("  ...nor for a board the table does not hold",
      design_checks.board_case_note({"part": "Jetson Nano case"},
                                    "make a case for a jetson nano") is None)
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _pi4_spec}), agent)
    _ctxn = _plr.PipelineContext(brief=_PI4_SAID)
    _plr.stage_requirements(_ctxn)
    check("the REAL requirements stage writes it before planning",
          any("ONE [enclosure] step" in a
              for a in _ctxn.requirements.get("assumptions") or []),
          _ctxn.requirements.get("assumptions"))
finally:
    _plr.get_agent_decision = _saved_decide
section("the spec's size follows the box the gate approved")
# 20261012_135202: a Pi 4 case grown by the harness to 101 x 69 was failed by
# the inspector for not being the spec's first guess, 93 x 64.
_grown = {"parameters": [{"name": "outer_length", "value_mm": 101},
                         {"name": "outer_width", "value_mm": 69},
                         {"name": "outer_height", "value_mm": 27}],
          "steps": ["2. [enclosure] Build base and lid: length outer_length, "
                    "width outer_width, height_mm outer_height, wall_mm 2, "
                    "lid_mm 2, closure screws."]}
_first = {"part": "Pi 4 case", "dimensions_mm": {"length": 93, "width": 64,
                                                  "height": 16}}
_sb = design_checks.spec_from_box(_first, _grown, "make a case for a raspberry pi 4")
check("the spec takes the approved box's length, width and height",
      _sb is not None and _sb[0]["dimensions_mm"] == {"length": 101, "width": 69,
                                                      "height": 27}, _sb)
check("  ...not over a size the user gave",
      design_checks.spec_from_box(_first, _grown, "a pi 4 case 93 x 64 mm") is None)
check("  ...nothing when they already agree",
      design_checks.spec_from_box(dict(_first, dimensions_mm={
          "length": 101, "width": 69, "height": 27}), _grown, "a pi 4 case") is None)
check("  ...nor for a plan with no box",
      design_checks.spec_from_box(_first, {"steps": ["1. [extrude_rectangle] x"]},
                                  "a block") is None)
_saved_lg = _plr._light_gate
try:
    _plr._light_gate = lambda ctx, log: {"pass": True, "issues": []}
    _ctxg = _plr.PipelineContext(brief="make a case for a raspberry pi 4")
    _ctxg.requirements, _ctxg.plan = dict(_first), _grown
    _plr.stage_design_gate(_ctxg, lambda *a, **k: None, light=True)
    check("the REAL gate stage writes it once the plan is approved",
          _ctxg.requirements["dimensions_mm"]["length"] == 101,
          _ctxg.requirements.get("dimensions_mm"))
finally:
    _plr._light_gate = _saved_lg
section("a box the harness resizes is the spec's size before the gate reads it")
# 20261012_142145: the layout grew a Pi 4 case to 101x69x28 and the gate's
# reviewer rejected it for not being the spec's 93x64x24.
def _plan_reply(steps, holds):
    return {"thought": "p", "tool": "plan",
            "design_intent": {"archetype": "a protective case",
                              "function": {"mode": "encloses", "holds": holds,
                                           "access": "+Z",
                                           "article_mm": [85, 56, 17.6]}},
            "parameters": [], "steps": steps}


_spec0 = {"part": "Raspberry Pi 5 case",
          "dimensions_mm": {"length": 91, "width": 62, "height": 22}}
for _label, _steps, _holds, _grows in (
        ("a box the board layout grew",
         ["1. [enclosure] Build base and lid: length_mm=91, width_mm=62, "
          "height_mm=22, wall=2, lid=2, closure screws."], "a Raspberry Pi 5", True),
        ("a box the planner sized and the repair left alone",
         ["1. [enclosure] Build base and lid: length_mm=120, width_mm=80, "
          "height_mm=40, wall=2, lid=2, closure screws.",
          "2. [fillet_edges] Round the lid's top edges, radius 1."], "spare parts", False)):
    try:
        _plr.get_agent_decision = (lambda reply: lambda agent, prompt, image_path=None,
                                   status="": _plr.parse_agent_output(
                                       json.dumps(reply), agent))(_plan_reply(_steps, _holds))
        _ctxp = _plr.PipelineContext(brief="make a case for a raspberry pi 5")
        _ctxp.requirements = json.loads(json.dumps(_spec0))
        _plr.stage_plan(_ctxp)
        _box = design_checks.box_size(_ctxp.plan)
        _dims = _ctxp.requirements["dimensions_mm"]
        if _grows:
            check(f"{_label}: the spec takes its size at once",
                  _box is not None and _dims["length"] == _box["length"] != 91,
                  (_dims, _box))
        else:
            check(f"{_label}: the spec is left for the reviewer to judge against",
                  _dims == _spec0["dimensions_mm"], (_dims, _box))
    finally:
        _plr.get_agent_decision = _saved_decide
section("a box step's sizes are read however the plan writes them")
check("sizes written as parameters named after the slots",
      design_checks.box_size({"parameters": [
          {"name": "length_mm", "value_mm": 93}, {"name": "width_mm", "value_mm": 64},
          {"name": "height_mm", "value_mm": 24}, {"name": "wall_mm", "value_mm": 2},
          {"name": "lid_thickness_mm", "value_mm": 2}],
          "steps": ["2. [enclosure] Build base_body and lid_body: outer dimensions "
                    "length_mm, width_mm, height_mm, wall_mm, lid_thickness_mm, "
                    "closure screws (M3)."]})
      == {"length": 93.0, "width": 64.0, "height": 24.0})
check("sizes written as one triple of parameters",
      design_checks.box_size({"parameters": [
          {"name": "length", "value_mm": 90}, {"name": "width", "value_mm": 61},
          {"name": "height", "value_mm": 26}, {"name": "wall", "value_mm": 2}],
          "steps": ["2. [enclosure] Build a block length×width×height, wall "
                    "thickness wall, lid thickness 2, closure screws."]})
      == {"length": 90.0, "width": 61.0, "height": 26.0})
check("  ...or of numbers",
      design_checks.box_size({"parameters": [], "steps": [
          "2. [enclosure] Build base and lid: base external dimensions 90×61×22 mm, "
          "wall 2 mm, lid 2 mm, closure=screws."]})
      == {"length": 90.0, "width": 61.0, "height": 22.0})
section("a box step that never says how big the box is")
# 20261012_144610: "[enclosure] ... hollowed open at the top with wall_thickness
# ... closure screws" and no size; approved, and built with no port at all.
_nosize = {"design_intent": {"archetype": "a box"}, "parameters": [],
           "steps": ["1. [enclosure] Build base_body and lid_body: base_body "
                     "hollowed open at the top with wall_thickness, lid_body "
                     "thickness lid_thickness, closure screws M3."]}
check("an [enclosure] step with no size in it is sent back",
      any("never says how big it is" in f.text and f.blocking
          for f in design_checks.check_plan(_nosize)))
check("  ...not one that names its size",
      design_checks._unsized_box_findings({"steps": [
          "1. [enclosure] Build base and lid: length_mm=90, width_mm=60, "
          "height_mm=25, closure=screws."]}) == [])
check("  ...nor one that names it in words the reader cannot use",
      design_checks._unsized_box_findings({"parameters": [], "steps": [
          "1. [enclosure] Build base and lid: length outer_length, width "
          "outer_width, height outer_height, closure screws."]}) == [])
section("the spec's openings follow the board's laid-out openings")
# 20261012_155437: a Pi 5 case laid out from the drawing (83/83 as built)
# kept a spec with every opening at z 3.6 and the header on the +Y wall.
_pi5spec = {"part": "Raspberry Pi 5 case",
            "features": [{"type": "opening", "for": "GPIO header", "face": "+Y",
                          "z_mm": 3.6, "width_mm": 50.8, "height_mm": 2.5},
                         {"type": "opening", "for": "RJ45 Ethernet", "face": "+X",
                          "z_mm": 3.6},
                         {"type": "closure", "by": "screws"}]}
try:
    _plr.get_agent_decision = (lambda reply: lambda agent, prompt, image_path=None,
                               status="": _plr.parse_agent_output(
                                   json.dumps(reply), agent))(_plan_reply(
        ["1. [enclosure] Build base and lid: length_mm=91, width_mm=62, "
         "height_mm=22, wall=2, lid=2, closure screws."], "a Raspberry Pi 5"))
    _ctxo = _plr.PipelineContext(brief="make a case for a raspberry pi 5")
    _ctxo.requirements = json.loads(json.dumps(_pi5spec))
    _plr.stage_plan(_ctxo)
    _ops = [f for f in _ctxo.requirements["features"] if f.get("type") == "opening"]
    check("the REAL plan stage gives the spec the openings the layout placed",
          len(_ops) == len([a for a in _ctxo.plan["harness_actions"]
                            if a["action"] == "face_pocket"])
          and any(f["face"] == "+Z" and "GPIO" in f["for"] for f in _ops)
          and not any(f.get("z_mm") == 3.6 for f in _ops), _ops)
    check("  ...keeping the spec's other features",
          any(f.get("type") == "closure" for f in _ctxo.requirements["features"]))
finally:
    _plr.get_agent_decision = _saved_decide
check("  ...and leaves a spec alone when nothing was laid out",
      design_checks.spec_openings_from_layout(_pi5spec, {"steps": []}) is None)
section("the spec's article goes into a plan that leaves it out")
_specA = {"part": "SD holder", "article": {"what": "full-size SD card",
                                           "size_mm": [32, 24, 2.1]}}
_pA = {"design_intent": {"function": {"holds": "a full-size SD card"}}}
check("a plan that leaves the article out gets the spec's",
      design_checks.article_into_plan(_pA, _specA) != ""
      and _pA["design_intent"]["function"]["article_mm"] == [32.0, 24.0, 2.1])
_pB = {"design_intent": {"function": {"holds": "a card", "article_mm": [30, 20, 2]}}}
check("  ...one that states it differently is left for the gate to refuse",
      design_checks.article_into_plan(_pB, _specA) == ""
      and _pB["design_intent"]["function"]["article_mm"] == [30, 20, 2])
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps({
            "thought": "p", "tool": "plan",
            "design_intent": {"archetype": "a card tray",
                              "function": {"mode": "encloses",
                                           "holds": "a full-size SD card",
                                           "access": "+Z"}},
            "parameters": [],
            "steps": ["1. [extrude_rectangle] Block length 40, width 30, height 5."]}),
            agent)
    _ctxa = _plr.PipelineContext(brief="an sd card tray")
    _ctxa.requirements = json.loads(json.dumps(_specA))
    _plr.stage_plan(_ctxa)
    check("the REAL plan stage writes it before the gate reads the plan",
          _ctxa.plan["design_intent"]["function"].get("article_mm") == [32.0, 24.0, 2.1],
          _ctxa.plan["design_intent"]["function"])
finally:
    _plr.get_agent_decision = _saved_decide
section("a wall opening is kept clear of the screw bosses behind it")
# 20261011_041913: a 90 x 61 box closed with M3 screws, an RJ45 opening 16.5
# wide centred at x 35 on the -Y wall. The boss in that corner stands behind
# the wall from x 37.76, and the cut opened nothing four times running.
_bc = design_checks._boss_clearance_findings


def _boxed(*openings, closure="screws", centre=""):
    return {"parameters": [{"name": "external_length", "value_mm": 90},
                           {"name": "rj_x", "value_mm": 35}],
            "steps": [f"1. [enclosure] Build base and lid: length="
                      f"external_length, width=61, height=20, wall=2, lid=2, "
                      f"closure='{closure}'{centre}."]
            + [f"{i}. {o}" for i, o in enumerate(openings, 2)]}


_rj = ("[face_pocket] Cut RJ45 opening on Base: face='-Y', width=16.5, "
       "height=14, centre at (rj_x, -30.5), through=yes.")
_f = _bc(_boxed(_rj))
check("an opening running into a corner boss is blocked",
      len(_f) == 1 and _f[0].blocking and "26.75 to 43.25" in _f[0].text, _f)
check("  ...naming where the bosses stand and the span the wall can take",
      bool(_f) and "37.76 to 44.36" in _f[0].text
      and "between x -37.26 and 37.26" in _f[0].text, _f)
check("  ...and where to centre it instead",
      bool(_f) and "centre it between -29.01 and 29.01" in _f[0].text, _f)
_dot = _boxed(_rj)
_dot["steps"][0] = _dot["steps"][0].replace("closure='screws'.", "closure=screws.")
check("a box step that ends its sentence on the closure is still read",
      len(_bc(_dot)) == 1, _dot["steps"][0])
_named_screw = _boxed(_rj)
_named_screw["steps"][0] = _named_screw["steps"][0].replace("closure='screws'", "screw M3")
check("a box that names its screw size and no closure is a screwed box",
      len(_bc(_named_screw)) == 1, _named_screw["steps"][0])
check("an opening clear of the bosses is silent",
      _bc(_boxed(_rj.replace("rj_x", "20"))) == [])
check("a box held by a lip has no bosses to hit",
      _bc(_boxed(_rj, closure="lip")) == [])
check("a box in the corner frame is read in its own frame",
      len(_bc(_boxed(_rj.replace("rj_x", "10").replace("-30.5", "0"),
                     centre=", center_x_mm=45, center_y_mm=30.5"))) == 1
      and _bc(_boxed(_rj.replace("rj_x", "45").replace("-30.5", "0"),
                     centre=", center_x_mm=45, center_y_mm=30.5")) == [])
check("a side wall is read along Y",
      len(_bc(_boxed("[face_pocket] HDMI opening: face='+X', width=17, "
                     "height=8, centre at (45, 18), through=yes."))) == 1)
_off = _bc(_boxed(_rj.replace("rj_x", "70")))
check("an opening hanging off the end of its wall is blocked",
      len(_off) == 1 and "hangs off its end" in _off[0].text
      and "runs only from x -45 to 45" in _off[0].text, _off)
_wide = _bc(_boxed("[face_pocket] Vent: face='-Y', width=80, height=4, "
                   "centre at (0, -30.5), through=yes."))
check("an opening wider than the wall can take is told to narrow",
      len(_wide) == 1 and "narrow it to 74.52 or less" in _wide[0].text, _wide)
check("check_plan carries it",
      any("screw bosses" in f.text for f in design_checks.check_plan(_boxed(_rj))))


section("a case for a board holds the board")
# 35 of the 38 logged board-case plans built walls, lid, screws and openings
# and nothing to stand the board on. 20261011_051812 completed that way.
_dm = design_checks._device_mount_findings


def _board_case(*extra, holds="Raspberry Pi 5 board, 85 x 56 x 17 mm"):
    return {"design_intent": {"function": {"mode": "encloses", "holds": holds,
                                            "article_mm": [85, 56, 17]}},
            "steps": ["1. [enclosure] Base and lid, closure=screws, with M3 "
                      "bosses in the corners and holes through the lid."]
            + [f"{i}. {e}" for i, e in enumerate(extra, 2)]}


_f = _dm(_board_case("[face_pocket] USB-C opening on the -Y wall, 12.5 x 7, "
                     "through=yes."))
check("a board case with nothing holding the board is blocked",
      len(_f) == 1 and _f[0].blocking and "STANDOFFS" in _f[0].text, _f)
check("  ...the lid's screw bosses are not standoffs",
      len(_dm(_board_case("[rod] Four M3 bosses in the corners for the lid "
                          "screws."))) == 1)
for _how in ("[rod] Four standoffs, Ø6, 4 mm tall at the board's holes.",
             "[hole] Four M2.5 mounting holes through the floor.",
             "[extrude_rectangle] A 1.5 mm ledge round the inside the board "
             "rests on.",
             "[rod] Four board posts with pilots."):
    check(f"held: {_how[:44]}", _dm(_board_case(_how)) == [])
_m25 = _board_case()
_m25["steps"][0] = ("1. [enclosure] Base and lid, closure=screws, screw=M2.5, "
                    "mounting the lid on corner bosses.")
check("the box's own lid screws, even at M2.5, do not hold the board",
      len(_dm(_m25)) == 1, _m25)
check("a case for something that is not a device is not this check's",
      _dm(_board_case(holds="a deck of playing cards")) == [])
check("a holder for a cable's plug is not a board",
      _dm(_board_case(holds="an HDMI cable's plug end")) == [])
check("check_plan carries it",
      any("STANDOFFS" in f.text for f in design_checks.check_plan(_board_case())))
section("an opening is cut in the wall it names, at a point on that wall")
# 20261011_055920: "USB-C opening on back face (-Y)" — back is +Y — and
# "Ethernet opening on right face (+X) ... center at (-15.0, 32.0, 14.0)" on a
# 93 x 64 box whose right wall is at x 46.5; y 32 is the back wall.
_fp = design_checks._face_position_findings


def _walls(*openings, centre=""):
    return {"steps": ["1. [enclosure] Build base and lid: length=93, width=64, "
                      f"height=28, wall=2, lid=2, closure=screws{centre}."]
            + [f"{i}. {o}" for i, o in enumerate(openings, 2)]}


_f = _fp(_walls("[face_pocket] USB-C opening on back face (-Y): length=12.5, "
                "width=7, center at (-10, -32, 14) -> cut through 'Base'."))
check("a face word and an axis that disagree are blocked",
      len(_f) == 1 and _f[0].blocking and 'write "front (-Y)"' in _f[0].text, _f)
check("  ...and ones that agree are not",
      _fp(_walls("[face_pocket] USB-C opening on front face (-Y): length=12.5, "
                 "width=7, center at (-10, -32, 14) -> cut through 'Base'.")) == [])
_f = _fp(_walls("[face_pocket] Ethernet opening on right face (+X): "
                "length=16.5, width=14, center at (-15.0, 32.0, 14.0) -> cut "
                "through 'Base'."))
check("a centre on another wall than the one named is blocked, naming it",
      len(_f) == 1 and "stands at x = 46.5" in _f[0].text
      and "on the +Y wall" in _f[0].text, _f)
check("a centre on the wall's inside face is on the wall",
      _fp(_walls("[face_pocket] Ethernet opening on the +X face: length=16.5, "
                 "width=14, center at (44.5, 0, 14), through=yes.")) == [])
check("a box in the corner frame is read in its own frame",
      _fp(_walls("[face_pocket] Ethernet opening on the +X face: length=16.5, "
                 "width=14, center at (93, 32, 14), through=yes.",
                 centre=", center_x_mm=46.5, center_y_mm=32")) == []
      and len(_fp(_walls("[face_pocket] Ethernet opening on the +X face: "
                         "length=16.5, width=14, center at (46.5, 32, 14), "
                         "through=yes.",
                         centre=", center_x_mm=46.5, center_y_mm=32"))) == 1)
check("a face given as a slot value is read",
      len(_fp(_walls("[face_pocket] USB-A: face='-Y', length=15, width=8, "
                     "center at (0, 20, 14), through=yes."))) == 1)
check("a centre written as named X, Y and Z is read too",
      len(_fp(_walls("[face_pocket] Ethernet opening on right face (+X): "
                     "width 16.5 mm, height 14 mm, center X = -15 mm, Y = 32 mm, "
                     "Z = 14 mm, operation cut, through yes."))) == 1)
check("a two-number centre says nothing across the wall: silent",
      _fp(_walls("[face_pocket] USB-A on the -Y face: length=15, width=8, "
                 "centre at (0, 14), through=yes.")) == [])
check("no [enclosure]: no walls to place against",
      _fp({"steps": ["1. [face_pocket] on the +X face: centre at (-15, 32, 14)"]}) == [])
check("check_plan carries it",
      any("calls one wall two things" in f.text for f in design_checks.check_plan(
          _walls("[face_pocket] USB-C opening on back face (-Y): length=12.5, "
                 "width=7, center at (-10, -32, 14) -> cut through 'Base'."))))
section("a board's standoff is not put inside the lid's screw boss")
# 20261011_123828: standoffs at (+-40, +-25.5) in a 90 x 61 screws box, whose
# bosses stand at (+-41.06, +-26.56): four corner columns, nothing under the board.
_sb = design_checks._standoff_boss_findings


def _posts(x, y, closure="screws"):
    return {"steps": [
        f"1. [enclosure] Build base and lid: length 90, width 61, height 24, "
        f"wall 2, lid 2, closure {closure}.",
        f"2. [rod] Join a rod of diameter 6, length 3.8, along Z, starting at "
        f"( {x}, {y}, 2 ) -> 'standoff1' joined to 'base_body'."]}


_f = _sb(_posts(-40, -25.5))
check("a standoff inside a corner boss is blocked",
      len(_f) == 1 and _f[0].blocking and "(-41.06, -26.56)" in _f[0].text, _f)
check("a standoff under the board's own hole, clear of the bosses, is not",
      _sb(_posts(-29, -24.5)) == [])
check("a box with no screws has no bosses to stand in",
      _sb(_posts(-40, -25.5, closure="lip")) == [])
check("check_plan carries it",
      any("screw boss" in f.text and "holds nothing" in f.text
          for f in design_checks.check_plan(_posts(-40, -25.5))))


section("a known board's standoffs go under its own holes")
# Every logged Pi case that gave its posts a position put them wrong — 80 x 50,
# 76 x 47, 75 x 46, 64 x 35, 85 x 56 apart against the board's 58 x 49 — and
# 20261011_123828 put them inside the lid's screw bosses.
from agents.design_knowledge import BOARDS, BOARD_FOOTPRINTS, board_named  # noqa: E402
_bh = design_checks._board_hole_findings
_PI = "make a case for a raspberry pi 5 with a screw-on lid"


def _on(points, more=""):
    return {"steps": ["1. [enclosure] Build base and lid: length 90, width 61, "
                      f"height 24, wall 2, lid 2, closure screws{more}."]
            + [f"{i}. [rod] standoff {i}, Ø6 x 4, along Z, starting at "
               f"({x}, {y}, 2)" for i, (x, y) in enumerate(points, 2)]}


_f = _bh(_on([(-40, -25.5), (-40, 25.5), (40, -25.5), (40, 25.5)]), None, _PI)
check("posts at the box corners are not under a Pi's holes",
      len(_f) == 1 and _f[0].blocking and "58 x 49 apart" in _f[0].text
      and "(-39, -24.5), (19, -24.5), (-39, 24.5), (19, 24.5)" in _f[0].text, _f)
check("posts at the suggested positions are",
      _bh(_on([(-39, -24.5), (19, -24.5), (-39, 24.5), (19, 24.5)]), None, _PI) == [])
check("  ...and so is the same board shifted, and turned end for end",
      _bh(_on([(-14, -20), (44, -20), (-14, 29), (44, 29)]), None, _PI) == []
      and _bh(_on([(39, -24.5), (-19, -24.5), (39, 24.5), (-19, 24.5)]), None, _PI) == [])
check("  ...and a quarter turn",
      _bh(_on([(-24.5, -39), (24.5, -39), (-24.5, 19), (24.5, 19)]), None, _PI) == [])
check("posts written +-name are read both ways round",
      design_checks._post_points(["[rod] standoffs at (±sx, ±sy, 2)"],
                                 {"sx": 29.0, "sy": 24.5})
      == [(-29.0, -24.5), (-29.0, 24.5), (29.0, -24.5), (29.0, 24.5)])
check("a Pi Zero is held to its own pattern",
      len(_bh(_on([(-39, -24.5), (-39, 24.5)]), None, "a pi zero case")) == 1
      and _bh(_on([(-29, -11.5), (29, -11.5), (-29, 11.5), (29, 11.5)]), None,
              "a pi zero case") == [])
check("an Arduino Uno is held to its own pattern",
      _bh(_on([(14, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)]), None,
          "an arduino uno enclosure") == [])
check("a board the table does not know is not judged",
      _bh(_on([(-40, -25.5), (40, 25.5)]), None, "a case for my custom pcb") == [])
check("an opening whose height mentions the standoffs is not a post",
      design_checks._post_points([
          "3. [rod] standoffs at (4, 4, 0), (62, 4, 0), (4, 53, 0), (62, 53, 0)",
          "4. Add the port cutouts: RJ45 on +X face: face_pocket, centre at "
          "(44, 0, wall + standoff_h)"], {"wall": 2, "standoff_h": 4})
      == [(4.0, 4.0), (4.0, 53.0), (62.0, 4.0), (62.0, 53.0)])
check("a single post says nothing about a pattern",
      _bh(_on([(-40, -25.5)]), None, _PI) == [])
check("the planner and the spec are shown the table",
      all(b.name in BOARD_FOOTPRINTS for b in BOARDS.values())
      and "BOARDS A CASE IS BUILT ROUND" in agents.designPlannerAgent.INSTRUCTIONS)
check("a Zero is not read as a model B",
      board_named("raspberry pi zero 2 w").name == "Raspberry Pi Zero")
check("check_plan carries it",
      any("holds nothing" in f.text and "58 x 49" in f.text
          for f in design_checks.check_plan(
              _on([(-40, -25.5), (-40, 25.5), (40, -25.5), (40, 25.5)]), None, _PI)))
section("the device fits between the bosses, and openings leave the rim")
# 20261011_182839: an 85 x 56 Pi in a 90 x 61 box closed with M3 screws — the
# corner bosses sat on the board's corners — and two 45 x 25 port windows cut
# from the floor up through the rim of a 26 mm base.
_df = design_checks._device_fit_findings


def _pi_box(L=90, W=61, more=()):
    return {"design_intent": {"function": {"mode": "encloses",
                                            "holds": "Raspberry Pi 5",
                                            "article_mm": [85, 56, 17]}},
            "steps": [f"2. [enclosure] Build base and lid: length_mm {L}, width_mm "
                      f"{W}, height_mm 27, wall_mm 2, lid_thickness_mm 1, closure "
                      f"screws."] + list(more)}


_f = _df(_pi_box())
check("a board whose corners sit on the screw bosses is blocked",
      len(_f) == 1 and _f[0].blocking and "does not fit between" in _f[0].text
      and "at least 101 long" in _f[0].text, _f)
check("  ...and one in a box sized as the finding says is not",
      _df(_pi_box(L=101)) == [] and _df(_pi_box(W=72)) == [])
check("the box's lid is read from lid_thickness_mm, not from 'base and lid:'",
      design_checks._enclosure_box(_pi_box()["steps"][0], {})["slots"]["lid_mm"] == 1)
_notch = _df(_pi_box(L=101, more=[
    "7. [face_pocket] USB opening: face -Y, center at (0, -30.5, 13.5), "
    "width_mm 45, height_mm 25, through yes."]))
check("an opening that runs up through the rim is blocked",
      len(_notch) == 1 and "through the rim" in _notch[0].text, _notch)
check("  ...a port opening clear of the rim is not, nor a small cable notch",
      _df(_pi_box(L=101, more=[
          "7. [face_pocket] USB-C: face -Y, center at (0, -30.5, 10), width_mm "
          "12.5, height_mm 7, through yes.",
          "8. [face_pocket] cable notch: face +Y, center at (0, 30.5, 24), "
          "width_mm 6, height_mm 4, through yes."])) == [])
check("a standoff written 'at (x, y, z)' is read",
      len(design_checks._standoff_boss_findings(_pi_box(more=[
          "3. [rod] Join a Ø6mm rod 3mm tall along Z at (-39, -24.5, 2) to "
          "base_body"]))) == 1)
check("check_plan carries it",
      any("does not fit between" in f.text
          for f in design_checks.check_plan(_pi_box())))
section("a numbered port opening, or its coordinate, is not a hand opening")
# Every blocking firing of the 25 mm opening floor in the logs was a port
# cut-out's size or position: opening2_height_mm 7, opening1_z_mm 1. The last
# Pi case went to the builder with two of them standing against it.
def _op_params(**vals):
    return {"parameters": [{"name": k, "value_mm": v} for k, v in vals.items()]}


check("opening1_z_mm 1 and opening2_height_mm 7 are not under-size hand openings",
      not any("is the floor" in f.text or "floor on either" in f.text
              for f in design_checks._parameter_findings(
                  _op_params(opening1_z_mm=1, opening2_height_mm=7,
                             opening_x_center=5), None, None)))
check("a handle opening under 25 mm still is",
      any("floor on either" in f.text for f in design_checks._parameter_findings(
          _op_params(handle_opening=20), None, None)))


section("a known board's port openings go in the walls its ports face")
# 20261011_211124 stood a Pi 5 on posts exactly under its holes, then cut the
# USB-A and Ethernet openings in the long -Y wall and two more USB-A in +Y:
# the board has them on its short X = 85 edge, which there faces +X.
_pe = design_checks._port_edge_findings
_CENTRED = [(-39, -24.5), (19, -24.5), (-39, 24.5), (19, 24.5)]


def _ports(points, openings, box="length 90, width 61"):
    """Openings as (name, face) at (0, 0), or (name, face, (x, y))."""
    plan = _on(points)
    plan["steps"][0] = plan["steps"][0].replace("length 90, width 61", box)
    plan["steps"] += [f"{len(plan['steps']) + i}. [face_pocket] Cut the {o[0]} "
                      f"opening on the {o[1]} face: width 15, height 8, centre at "
                      f"({(o[2] if len(o) > 2 else (0, 0))[0]}, "
                      f"{(o[2] if len(o) > 2 else (0, 0))[1]}, 10), through=yes"
                      for i, o in enumerate(openings, 1)]
    return plan


# A Pi 5 centred on _CENTRED's posts: its Ethernet at y -17.8 and USB at
# 1.1 and 19 on +X, its USB-C at x -31.3 and micro-HDMI at -16.7 and -3.3 on
# -Y (the drawing's 10.2, 29.1, 47, 11.2, 25.8, 39.2 less half the board).
_RIGHT = [("RJ45 Ethernet", "+X", (45, -17.8)), ("USB-A", "+X", (45, 1.1)),
          ("USB-A", "+X", (45, 19)), ("USB-C", "-Y", (-31.3, -30.5)),
          ("micro-HDMI", "-Y", (-16.7, -30.5)), ("micro-HDMI", "-Y", (-3.3, -30.5))]
_f = _pe(_ports(_CENTRED, [("USB-A", "-Y"), ("RJ45 Ethernet", "-Y"),
                           _RIGHT[3]]), None, _PI)
check("USB-A and Ethernet in a long wall of a Pi case are blocked",
      len(_f) == 1 and _f[0].blocking and "USB-A opening in -Y" in _f[0].text
      and "RJ45 Ethernet opening in -Y" in _f[0].text
      and "faces +X" in _f[0].text and "faces +X or" not in _f[0].text
      and "USB-C opening" not in _f[0].text, _f)
_ee = _pe(_ports([(39, -24.5), (-19, -24.5), (39, 24.5), (-19, 24.5)],
                 [("USB-A", "+X")]), None, _PI)
check("  ...and the posts fix which end: a board turned end for end faces -X",
      len(_ee) == 1 and "faces -X." in _ee[0].text.replace(" —", "."), _ee)
check("every port in its wall, centred on it, passes",
      _pe(_ports(_CENTRED, _RIGHT), None, _PI) == [],
      _pe(_ports(_CENTRED, _RIGHT), None, _PI))
_mir = _pe(_ports(_CENTRED, [("micro-HDMI", "+Y")]), None, _PI)
check("  ...and a mirror image is not a way a board lies: the micro-HDMI "
      "edge faces -Y only", len(_mir) == 1 and "faces -Y —" in _mir[0].text, _mir)
check("  ...with the board a quarter turn round in a box set the other way",
      _pe(_ports([(-24.5, -39), (24.5, -39), (-24.5, 19), (24.5, 19)],
                 [("USB-A", "+Y", (-1.1, 45)), ("USB-C", "+X", (30.5, -31.3))],
                 box="length 61, width 90"), None, _PI) == [])

section("and in the right place along that wall")
# 20261011_22xx paused to ask the user where the Pi 5's USB and Ethernet sit
# along their edge: the table had the edge and not the place. Raspberry Pi
# Ltd's drawing gives both.
_f = _pe(_ports(_CENTRED, [("USB-C", "-Y", (0, -30.5)), _RIGHT[1]]), None, _PI)
check("an opening on the right wall but beside its port is blocked",
      len(_f) == 1 and _f[0].blocking
      and "centres the USB-C opening at x 0, and the USB-C stands at x -31.3"
      in _f[0].text, _f)
_f = _pe(_ports(_CENTRED, [("USB-A", "+X", (45, 10))]), None, _PI)
check("  ...an opening between two of the same ports names both",
      len(_f) == 1 and "stand at y 1.1 or 19" in _f[0].text, _f)
_wide = _ports(_CENTRED, [("USB-A", "+X", (45, 10))])
_wide["steps"][-1] = _wide["steps"][-1].replace("width 15", "width 34")
check("  ...and one opening wide enough for both stacks passes",
      _pe(_wide, None, _PI) == [])
check("a board whose drawing gives no places is held to its walls only",
      _pe(_ports(_CENTRED, [("USB-A", "+X", (45, 10))]), None,
          "a case for a raspberry pi 3") == [])
check("the Pi 4 is not the Pi 5: its Ethernet is at the other end",
      _pe(_ports(_CENTRED, [("RJ45 Ethernet", "+X", (45, -17.8))]), None,
          "a raspberry pi 4 case") != []
      and _pe(_ports(_CENTRED, [("RJ45 Ethernet", "+X", (45, 17.75))]), None,
              "a raspberry pi 4 case") == [])
_f = _pe(_ports([], [("USB-A", "-Y"), ("USB-A", "-X")]), None, _PI)
check("with no posts the board lies along the box: a short-edge port in a long "
      "wall is blocked",
      len(_f) == 1 and "USB-A opening in -Y" in _f[0].text
      and "opening in -X" not in _f[0].text and "+X or -X" in _f[0].text, _f)
check("  ...and a box near square, with nothing to go by, is left alone",
      _pe(_ports([], [("USB-A", "-Y")], box="length 70, width 64"), None, _PI) == [])
check("an opening naming no connector, and a board the table does not know, "
      "are left alone",
      _pe(_ports(_CENTRED, [("vent", "-Y")]), None, _PI) == []
      and _pe(_ports(_CENTRED, [("USB-A", "-Y")]), None, "a case for my pcb") == [])
check("check_plan carries it",
      any("walled in" in f.text for f in design_checks.check_plan(
          _ports(_CENTRED, [("USB-A", "-Y")]), None, _PI)))


section("a port opening covers the height its connector stands at")
# 20261011_214700 stood a Pi on 3 mm posts on a 2 mm floor and centred every
# opening at z = 1.6, the board's thickness read as a height: each ran down
# through the floor and stopped before its connector began.
_ph = design_checks._port_height_findings


def _tall(openings, post="starting at (-39, -24.5, 2), length 4"):
    return {"steps": ["1. [enclosure] Build base and lid: length 95, width 66, "
                      "height 30, wall 2, lid 2, closure screws.",
                      f"2. [rod] standoff, Ø6, along Z, {post}."]
            + [f"{i}. [face_pocket] Cut the {name} opening on the +X face: "
               f"width 15, height {h}, centre at (47.5, 0, {z}), through=yes"
               for i, (name, z, h) in enumerate(openings, 3)]}


# Posts 2 to 6, the board 6 to 7.6: a USB-C (3.3) stands 7.6 to 10.9, an
# RJ45 (13.5) 7.6 to 21.1.
_f = _ph(_tall([("USB-C", 1.6, 7), ("RJ45 Ethernet", 10, 8)]))
check("openings below their connectors are blocked, each with its centre",
      len(_f) == 1 and _f[0].blocking and "USB-C opening runs z -1.9 to 5.1" in _f[0].text
      and "centre it at z 9.25" in _f[0].text and "RJ45 Ethernet stands from 7.6 to 21.1"
      in _f[0].text, _f)
check("openings that cover their connectors pass",
      _ph(_tall([("USB-C", 9.25, 7), ("RJ45 Ethernet", 14.35, 14)])) == [])
check("  ...the post height read from a parameter too",
      _ph({**_tall([("USB-C", 1.6, 7)], post="at (-39, -24.5)"),
           "parameters": [{"name": "standoff_height", "value_mm": 4}]}) != [])
check("posts with no stated height, a header, and an unnamed opening are left alone",
      _ph(_tall([("USB-C", 1.6, 7)], post="at (-39, -24.5, 2)")) == []
      and _ph(_tall([("pin header", 1.6, 7), ("vent", 1.6, 7)])) == [])
check("check_plan carries it",
      any("striking the wall" in f.text for f in design_checks.check_plan(
          _tall([("USB-C", 1.6, 7)]), None, "a box")))
section("a position named by a negative parameter is read")
# 20261011_214700 centred its box on the origin and named every position:
# `standoff1_x = -37.5`, `usb_a_y = -12`. `_parameters` keeps only positive
# numbers (it is read as sizes), so each of those names resolved to nothing.
_neg = {"parameters": [{"name": "a_y", "value_mm": -12},
                       {"name": "b_y", "value_mm": -3},
                       {"name": "w", "value_mm": 12}],
        "steps": [
            "1. [face_pocket] Cut slot: width w, height 4, through on the -X face, "
            "centre at (-44.5, a_y, 5).",
            "2. [face_pocket] Cut slot: width w, height 4, through on the -X face, "
            "centre at (-44.5, b_y, 5)."]}
check("openings centred by negative parameters are compared",
      len(design_checks._overlapping_opening_findings(_neg)) == 1)
check("  ...and sizes still read only what is positive",
      dict(design_checks._parameters(_neg)) == {"w": 12.0}
      and design_checks._plan_params(_neg) == {"a_y": -12.0, "b_y": -3.0, "w": 12.0})
check("a standoff placed by negative parameters is read too (20261011_214700)",
      len(_sb({**_posts("sx", "sy"), "parameters": [
          {"name": "sx", "value_mm": -40}, {"name": "sy", "value_mm": -25.5}]})) == 1)
check("  ...and an opening centred by one",
      len(_bc({**_boxed(_rj.replace("rj_x", "ox")), "parameters": [
          {"name": "external_length", "value_mm": 90},
          {"name": "ox", "value_mm": -35}]})) == 1)
# 20261011_214700 named three of its four posts by negative parameters, and
# the check saw one post — too few to judge, so a 75 x 46 pattern passed.
_negposts = _on([("p1x", "p1y"), ("p2x", "p1y"), ("p1x", "p2y"), ("p2x", "p2y")])
_negposts["parameters"] = [{"name": "p1x", "value_mm": -37.5},
                           {"name": "p2x", "value_mm": 37.5},
                           {"name": "p1y", "value_mm": -23},
                           {"name": "p2y", "value_mm": 23}]
check("posts placed by negative parameters are all read, and judged",
      len(_bh(_negposts, None, _PI)) == 1, _bh(_negposts, None, _PI))
_negp = _ports([("ax", "ay"), ("bx", "ay"), ("ax", "by"), ("bx", "by")],
               [("USB-A", "-Y")])
_negp["parameters"] = [{"name": "ax", "value_mm": -39}, {"name": "bx", "value_mm": 19},
                       {"name": "ay", "value_mm": -24.5}, {"name": "by", "value_mm": 24.5}]
_npf = _pe(_negp, None, _PI)
check("posts placed by negative parameters still fix how the board lies",
      len(_npf) == 1 and "faces +X" in _npf[0].text
      and "faces +X or" not in _npf[0].text, _npf)
_negw = _walls("[face_pocket] Ethernet opening on right face (+X): "
               "length=16.5, width=14, center at (ex, ey, 14) -> cut through 'Base'.")
_negw["parameters"] = [{"name": "ex", "value_mm": -15}, {"name": "ey", "value_mm": -32}]
check("a centre named by negative parameters is read (20261011_214700)",
      len(_fp(_negw)) == 1 and "on the -Y wall" in _fp(_negw)[0].text, _fp(_negw))


section("one reader for an [enclosure] closure, however the step says it")
# 20261012_231545/01, verbatim in the part that matters. Three readers took
# this step three ways: `_enclosure_box` read the closure as "base" and gave
# up on the box, `_box_closure` read screws, and the asked-for-screws check
# read it as unstated and blocked the plan — in both 2026-10-12 Pi 5 runs.
_SAID_BOX = ("2. [enclosure] length_mm=external_length, width_mm=external_width, "
             "height_mm=external_height; Build base and lid with screw closure: "
             "base external footprint external_length × external_width, height "
             "external_height - lid_thickness (lid sits on top), wall thickness "
             "wall_thickness, lid thickness lid_thickness; add M3 screw bosses in "
             "each inside corner; closure set to screws, screw=M3, corner_r_mm=3.")
_SAID_PARAMS = {"external_length": 101.0, "external_width": 69.0,
                "external_height": 29.0, "wall_thickness": 2.0,
                "lid_thickness": 3.0}
for _said, _want in (("closure=screws.", "screws"), ("closure: lip", "lip"),
                     ("closure set to lip", "lip"), ("closure is plain", "plain"),
                     ("Build base and lid with screw closure", "screws"),
                     ("a lip closure, 1 mm", "lip"),
                     ("screw=M3 base_body=Tray", "screws"),
                     ("with no screws, closure=lip", "lip"),
                     ("Build the box, wall 2", None)):
    check(f"closure_said({_said!r}) is {_want}",
          design_checks.closure_said(_said) == _want,
          design_checks.closure_said(_said))
_sb = design_checks._enclosure_box(_SAID_BOX, _SAID_PARAMS)
check("the logged step is read as a box, closed with screws",
      _sb is not None and _sb["slots"]["closure"] == "screws",
      _sb and _sb["slots"])
check("  ...its lid is the plan's 3 mm lid_thickness, not the 2 mm default "
      "('lid with', 'lid thickness' are prose, not sizes)",
      _sb is not None and _sb["slots"]["lid_mm"] == 3.0
      and _sb["slots"]["wall_mm"] == 2.0, _sb and _sb["slots"])
_SAID_BRIEF = ("Design a case for a Raspberry Pi 5 that leaves all ports "
               "accessible, and includes a screw-on lid for M3 screws.")
_sa = design_checks._asked_closure_findings(
    {"steps": ["1. [user_parameters] sizes", _SAID_BOX],
     "parameters": [{"name": k, "value_mm": v} for k, v in _SAID_PARAMS.items()]},
    None, _SAID_BRIEF)
check("a box that says 'screw closure ... closure set to screws' is not "
      "blocked as unstated when the user asked for screws",
      _sa == [], [f.text for f in _sa])
_sp = design_checks._asked_closure_findings(
    {"steps": ["1. [user_parameters] sizes",
               _SAID_BOX.replace("screw closure", "lid").replace(
                   "closure set to screws, screw=M3", "closure set to lip")
                        .replace("add M3 screw bosses in each inside corner; ", "")],
     "parameters": [{"name": k, "value_mm": v} for k, v in _SAID_PARAMS.items()]},
    None, _SAID_BRIEF)
check("  ...one that says 'closure set to lip' still is",
      len(_sp) == 1 and "closure lip" in _sp[0].text, [f.text for f in _sp])

section("a gate reviewer's claim that the plan leaves out what it holds")
# Verbatim from 20261012_212825 and _231545's gate reviews.
_FP = {"design_intent": {"function": {
           "mode": "encloses", "access": "+Z",
           "article_mm": [85, 56, 17.6], "cavity_mm": [97, 65, 25],
           "closed_by": {"-Z": "the floor (step 2)", "+X": "wall", "-X": "wall",
                         "+Y": "wall", "-Y": "wall"}}},
       "parameters": [{"name": k, "value_mm": v} for k, v in _SAID_PARAMS.items()],
       "steps": ["1. [user_parameters] sizes", _SAID_BOX]}
_OMITS_Z = ("The design intent's function.closed_by omits the +Z direction "
            "(the lid). Add \"+Z\": \"the lid held down by M3 screws in the "
            "corner bosses\" to closed_by.")
_NO_CLOSURE = ("Step 2 [enclosure] does not explicitly set closure=screws and "
               "screw=M3 (as required by the user's request for a screw-on "
               "lid). Add closure=screws and screw=M3 to the parameters of the "
               "[enclosure] step.")
_NO_CAVITY = ("The design_intent.function does not state the cavity dimensions "
              "(cavity_mm) that the part provides, preventing a fit check.")
_NO_ARTICLE = ("The design_intent.function.article_mm is missing; it should be "
               "set to [85, 56, 17.6].")
_r = dict(design_checks.refuted_issues(
    [_OMITS_Z, _NO_CLOSURE, _NO_CAVITY, _NO_ARTICLE], _FP))
check("'closed_by omits +Z' when +Z is the access: answered, and why",
      "is the access" in _r.get(_OMITS_Z, ""), _r)
check("'does not set closure=screws and screw=M3' on a box closed with screws "
      "at M3: answered", "closed with screws, at M3" in _r.get(_NO_CLOSURE, ""), _r)
check("'does not state cavity_mm' beside a stated cavity_mm: answered",
      "[97, 65, 25]" in _r.get(_NO_CAVITY, ""), _r)
check("'article_mm is missing' beside a stated article_mm: answered",
      "[85, 56, 17.6]" in _r.get(_NO_ARTICLE, ""), _r)
_lists_y = copy.deepcopy(_FP)
check("  ...'closed_by is missing -Y' where it lists -Y: answered",
      len(design_checks.refuted_issues(
          ["design_intent.function.closed_by is missing -Y."], _lists_y)) == 1)
_no_y = copy.deepcopy(_FP)
del _no_y["design_intent"]["function"]["closed_by"]["-Y"]
check("  ...where it does NOT list -Y, and -Y is not the access: stands",
      design_checks.refuted_issues(
          ["design_intent.function.closed_by is missing -Y."], _no_y) == [])
_no_cav = copy.deepcopy(_FP)
del _no_cav["design_intent"]["function"]["cavity_mm"]
check("  ...'does not state cavity_mm' with none stated: stands",
      design_checks.refuted_issues([_NO_CAVITY], _no_cav) == [])
check("  ...an objection to the cavity's VALUE names no absence: stands",
      design_checks.refuted_issues(
          ["cavity_mm [97, 65, 25] is too tight for the board's connectors; "
           "raise it to 30 mm tall."], _FP) == [])
check("  ...'does not set screw=M4' on a box at M3: stands (a different screw)",
      design_checks.refuted_issues(
          ["Step 2 [enclosure] does not set screw=M4; the user asked for M4."],
          _FP) == [])
_lipped = copy.deepcopy(_FP)
_lipped["steps"][1] = _SAID_BOX.replace(
    "screw closure", "lid").replace("closure set to screws, screw=M3",
                                    "closure=lip").replace(
    "add M3 screw bosses in each inside corner; ", "")
check("  ...'does not set closure=screws' on a box closed with a lip: stands",
      design_checks.refuted_issues([_NO_CLOSURE], _lipped) == [])

section("a reviewer asking for edge finishing AFTER the [hinge]")
# 6 of the 20 logged objections pairing finishing with a hinge asked for it
# after; 7 asked for it before, which is what `_finish_before_hinge` does.
_HINGED = {"steps": ["1. [extrude_rectangle] Base", "2. [extrude_rectangle] Lid",
                     "3. [fillet_edges] Base and Lid at R1",
                     "4. [hinge] base_body=Base lid_body=Lid"]}
_AFTER = ("The fillet_edges step (step 5) occurs before the hinge (step 6), so "
          "hinge edges remain sharp; move the fillet_edges step to after the "
          "hinge (or add a second fillet after hinge) to ensure all external "
          "edges are finished.")                            # 20261002_071405
_SECOND = ("Finishing step (fillet_edges) occurs before hinge, leaving hinge "
           "knuckles sharp. Add a second fillet_edges step after hinge (before "
           "make_component) with radius 2 mm.")             # 20261002_095255
_FIRST = ("Filleting of external edges is performed before the hinge is "
          "created. Create the hinge first, then fillet all external edges.")
_BEFORE = ("The [fillet_edges] step (step 6) runs after the hinge geometry is "
           "added, requiring the fillet to navigate around the knuckles. Fix: "
           "Move the fillet operation to before the [hinge] step.")
_ra = dict(design_checks.refuted_issues([_AFTER, _SECOND, _FIRST, _BEFORE], _HINGED))
check("'move the fillet after the hinge': answered by the hinge's own rule",
      "knuckles" in _ra.get(_AFTER, ""), _ra)
check("  ...'add a second fillet after hinge': answered", _SECOND in _ra, _ra)
check("  ...'create the hinge first, then fillet': answered", _FIRST in _ra, _ra)
check("  ...'move the fillet before the hinge' agrees with the repair: stands",
      _BEFORE not in _ra, _ra)
check("  ...and with no [hinge] in the plan, every one stands",
      design_checks.refuted_issues(
          [_AFTER, _SECOND, _FIRST],
          {"steps": ["1. [extrude_rectangle] Base", "2. [fillet_edges] R1"]}) == [])

section("a re-ask that makes the spec worse is not the one kept")
# 20261013_200602: one finding sent back a good spec, and the answer swapped
# the case's axes, lost every opening's name and put one 129.7 mm up a 12 mm
# wall — and it was the spec built from.
_good = {"part": "Phone case", "dimensions_mm": {"length": 150, "width": 75,
                                                "thickness": 12},
         "features": [{"type": "opening", "for": "USB-C", "face": "-X",
                       "along_mm": 0, "z_mm": 30, "width_mm": 12, "height_mm": 6}]}
_worse = {"part": "Phone case", "dimensions_mm": {"length": 75, "width": 150,
                                                 "thickness": 12},
          "features": [{"type": "opening", "face": f, "along_mm": 0, "z_mm": z,
                        "width_mm": 12, "height_mm": 6}
                       for f, z in (("-Y", 129.7), ("-X", 75.9), ("+X", 75.9))]}
_specs = iter([_good, _worse])
try:
    _plr.get_agent_decision = lambda agent, prompt, image_path=None, status="": \
        _plr.parse_agent_output(json.dumps(
            {"thought": "s", "tool": "requirements", "spec": next(_specs)}), agent)
    _ctxw = _plr.PipelineContext(brief="make a phone case")
    _plr.stage_requirements(_ctxw)
    check("the spec with fewer problems is kept when the revision has more",
          _ctxw.requirements["dimensions_mm"]["length"] == 150
          and _ctxw.requirements["features"][0].get("for") == "USB-C",
          _ctxw.requirements)
finally:
    _plr.get_agent_decision = _saved_decide


raise SystemExit(report(min_checks=1047))
