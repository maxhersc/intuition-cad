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

import json

from _harness import check, report, section

import design_checks
from design_checks import Finding, blocking_texts, check_geometry, check_plan, render
from agents.design_knowledge import FAMILIES


def plan(archetype="Coffee mug", envelope=(85, 85, 95), steps=None, params=(),
         **intent):
    width, depth, height = envelope
    body = {"archetype": archetype, "stance": "stands upright on XY",
            "key_move": "one revolved taper", "finishing": "R2 rim",
            "envelope_mm": {"width": width, "depth": depth, "height": height}}
    body.update(intent)
    return {"design_intent": body,
            "parameters": [{"name": n, "value_mm": v} for n, v in params],
            "steps": list(steps if steps is not None else DEFAULT_STEPS)}


DEFAULT_STEPS = ["1. parameters", "2. revolve the half-profile",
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

for text in ("An L-bracket with a gusset", "A spur gear, module 1.5", ""):
    check(f"no family invented for {text[:26]!r}",
          design_checks.resolve_family(text) is None)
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
           "bodies": [dict({"name": "MugBody", "volume_cm3": 90.0,
                            "bbox_fill": 0.31, "base_footprint_mm2": 2827.4,
                            "top_opening_mm2": 4778.4},
                           **(bodies or {}))]}
    if timeline is not None:
        out["timeline"] = list(timeline)
    out.update(rest)
    return out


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

section("D4 built — a vessel that was never hollowed")
lump = check_geometry(plan(), state({"bbox_fill": 0.78}))
check("a mug filling 78% of its box is blocked", "D4" in blocking(lump))
check("  ...quoting the number that says so", "78%" in lump[0].text)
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
check("  ...and D0 stays quiet for a non-vessel, which never needed it",
      "D0" not in {f.code for f in check_geometry(
          plan("Coaster", (95, 95, 8)),
          state({"top_opening_mm2": None, "bbox_fill": 0.95}))})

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

section("D0 — a check that could not run must not read as a clean pass")
# Silence from a check that ran and silence from one that never ran look the
# same to whoever reads the result, while the coverage scorecard goes on
# calling those defects MEASURED. An observed run (20260727_125220) was built
# through an add-in predating _is_planar, so it reported neither field: D4 and
# D6 were inert for the whole build and nothing said so.
blind = check_geometry(plan(), state({"bbox_fill": None,
                                      "base_footprint_mm2": None}))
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

section("malformed input degrades instead of raising")
for bad in (None, {}, {"design_intent": "not a dict"}, {"design_intent": {}},
            {"design_intent": {"envelope_mm": {"width": "x"}}, "steps": None}):
    check(f"check_plan survives {json.dumps(bad, default=str)[:34]!r}",
          isinstance(check_plan(bad), list))
for bad_state in (None, {}, {"bodies": "nope"}, {"bodies": [None]},
                  {"bodies": [{}], "timeline": "nope"}):
    check(f"check_geometry survives {json.dumps(bad_state, default=str)[:30]!r}",
          isinstance(check_geometry(plan(), bad_state), list))

raise SystemExit(report(min_checks=103))
