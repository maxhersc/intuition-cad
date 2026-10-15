"""Plans in an order that cannot run are fixed before the gate pays for them.

Every fixture here is a logged plan, trimmed to the steps that matter, and each
defect in it cost a design-gate round at ~113 s for the replan plus ~90 s for
the review:

  * 20261008_181909 filed the Pi case's base and lid, then filleted them by
    their PART names — in two plans running;
  * 20260911_143823 filed, hinged, then filleted — two defects in one plan;
  * 20261008_144235 listed +Z as the access AND as closed by the lid;
  * 20261005_121006 left its parameters step unmarked in a marked plan.

Replayed over the 170 logged plans, `plan_repair.repair` changes 38 and clears
22 distinct blocking findings. The one finding it adds in that replay is a
real defect `_function_findings` holds back until the access contradiction
is gone — 20261008_181909 spent its second round on exactly that.

Half of this module is the other direction: a plan the repair cannot be sure
about is left exactly as it was, because a "repair" that changes what a step
builds is a design decision nobody made.
"""

import copy
import json
import re

from _harness import check, report, section

import agents.designPlannerAgent
import design_checks
import pipeline
import plan_repair


def blocking(plan) -> list[str]:
    return design_checks.blocking_texts(design_checks.check_plan(plan, {}))


def texts(findings) -> list[str]:
    return [f.text for f in findings]


#: 20261008_181909's first plan, steps 11-19: the lid, its holes, then the
#: base and lid filed and THEN filleted, by the names of the parts.
PI_CASE = {
    "design_intent": {"archetype": "Pi 5 case", "function": {
        "mode": "encloses", "access": "+Z", "down": "-Z", "through": "none",
        "closed_by": {"-Z": "the base bottom (step 2)",
                      "sides": "the base walls (steps 2-4)"}}},
    "parameters": [{"name": "hole_x", "value_mm": 41.75,
                    "description": "lid holes, cut in steps 12-15"}],
    "steps": [
        "1. [user_parameters] Create parameters: overall_length=93.5, hole_x=41.75",
        "2. [extrude_rectangle] Extrude a rectangle 93.5 x 61.3, 22.6 high -> solid 'BaseBlock'",
        "3. [extrude_rectangle] Extrude a rectangle 89.5 x 57.3, 20.6 high from z=2 -> solid 'Cavity'",
        "4. [combine] Cut 'BaseBlock' with 'Cavity' -> solid 'BaseBodyWithSlot'",
        "5. [extrude_rectangle] Extrude a rectangle 93.5 x 61.3, 2 thick, standing from z=22.6 -> solid 'LidBlock'",
        "6. [hole] Cut a round hole: diameter 3.2, center (hole_x, 25.65) -> through 'LidBlock'",
        "7. [make_component] Make 'BaseBodyWithSlot' a component named 'Base'",
        "8. [make_component] Make 'LidBlock' a component named 'Lid'",
        "9. [fillet_edges] Fillet the outer vertical edges of 'Base' with radius=1.0",
        "10. [fillet_edges] Fillet the outer vertical edges of 'Lid' with radius=1.0",
    ],
}

#: 20260911_143823's first plan: filed at 6-7, hinged the PARTS at 8, and
#: filleted them after the hinge at 9-10.
HINGED_BOX = {
    "design_intent": {"archetype": "hinged box",
                      "signature": "R2 on the outside verticals, step 9"},
    "parameters": [{"name": "fillet_radius_mm", "value_mm": 2,
                    "description": "used in steps 9 and 10"}],
    "steps": [
        "1. [user_parameters] Create user parameters length_mm, width_mm, height_mm, wall_mm",
        "2. [extrude_rectangle] Rectangle 80 x 60 on XY, extrude up 43 -> solid 'BaseBlock'",
        "3. [shell_body] Shell 'BaseBlock' with wall_mm, removing the top face -> 'Base'",
        "4. [extrude_rectangle] Rectangle 80 x 60, 2 thick, standing from z=43 -> solid 'LidPlate'",
        "5. [face_pocket] On the bottom face of 'LidPlate', cut a 76 x 56 pocket 1 deep",
        "6. [make_component] Turn 'Base' into a component named 'BasePart'.",
        "7. [make_component] Turn 'LidPlate' into a component named 'LidPart'.",
        "8. [hinge] Create a pin hinge between 'BasePart' and 'LidPart' along max_y, pin 3 (edges broken in steps 9-10)",
        "9. [fillet_edges] Fillet all outside vertical edges of 'BasePart' with radius fillet_radius_mm.",
        "10. [fillet_edges] Fillet all outside vertical edges of 'LidPart' with radius fillet_radius_mm.",
    ],
}

# ═══════════════════════════════════════════════════════════════════════════
section("filing goes last, and the steps it stranded name the bodies")

fixed, notes = plan_repair.repair(PI_CASE)
steps = fixed["steps"]
check("the filing steps are now the last two",
      [pipeline.fusion_actions.step_action(s) for s in steps[-2:]]
      == ["make_component", "make_component"], steps[-3:])
check("the plan's blocking filing-order findings are gone",
      not [t for t in blocking(fixed) if "already filed" in t],
      blocking(fixed))
check("...and they were there to begin with",
      [t for t in blocking(PI_CASE) if "already filed" in t])
check("the fillet names the body it can reach, not the part not yet filed",
      "'BaseBodyWithSlot'" in steps[6] and "'Base'" not in steps[6], steps[6])
check("both fillets were renamed", "'LidBlock'" in steps[7], steps[7])
check("the filing steps still name their parts",
      "named 'Base'" in steps[8] and "named 'Lid'" in steps[9], steps[-2:])
check("every step is renumbered from 1 in order",
      [s.split(".", 1)[0] for s in steps] == [str(i) for i in range(1, 11)])
check("no step was lost or duplicated", len(steps) == len(PI_CASE["steps"]))
check("one note says what moved and why", len(notes) == 1
      and "16" not in notes[0] and "7, 8" in notes[0], notes)
check("the input plan was not touched",
      PI_CASE["steps"][6].startswith("7. [make_component]"))

# ═══════════════════════════════════════════════════════════════════════════
section("the hinge plan: finish, hinge, file — and every step reference follows")

fixed, notes = plan_repair.repair(HINGED_BOX)
order = [pipeline.fusion_actions.step_action(s) for s in fixed["steps"]]
check("finishing, then the hinge, then filing",
      order[5:] == ["fillet_edges", "fillet_edges", "hinge",
                    "make_component", "make_component"], order)
check("the fillet-after-hinge note no longer fires",
      not texts(design_checks._finish_after_hinge_findings(fixed)))
check("...and it fired on the plan as written",
      texts(design_checks._finish_after_hinge_findings(HINGED_BOX)))
check("the hinge works on the bodies, not the parts",
      "'Base' and 'LidPlate'" in fixed["steps"][7], fixed["steps"][7])
check("a parameter citing steps 9 and 10 now cites 6 and 7",
      fixed["parameters"][0]["description"] == "used in steps 6 and 7",
      fixed["parameters"][0]["description"])
check("a step citing moved steps cites their new numbers",
      fixed["steps"][7].endswith("(edges broken in steps 6-7)"), fixed["steps"][7])
check("so does the design intent", "step 6" in fixed["design_intent"]["signature"],
      fixed["design_intent"]["signature"])
check("two notes, one per repair", len(notes) == 2, notes)
again, more = plan_repair.repair(fixed)
check("a repaired plan needs no second repair", not more and again == fixed, more)

# ═══════════════════════════════════════════════════════════════════════════
section("it stands aside whenever the fix would be a guess")


def untouched(label, plan):
    out, notes = plan_repair.repair(plan)
    check(label, not notes and out == plan, notes)


def with_steps(plan, steps):
    out = copy.deepcopy(plan)
    out["steps"] = steps
    return out


untouched("the example plan, which is correct",
          agents.designPlannerAgent.EXAMPLE_PLAN)
untouched("a plan that already files last",
          with_steps(PI_CASE, PI_CASE["steps"][:6] + [
              PI_CASE["steps"][8], PI_CASE["steps"][9],
              PI_CASE["steps"][6], PI_CASE["steps"][7]]))
untouched("an unmarked step after filing — prose may itself be filing",
          with_steps(PI_CASE, PI_CASE["steps"][:8]
                     + ["9. Fillet the outer edges of the base and lid, R1"]
                     + PI_CASE["steps"][8:]))
untouched("a plan with [unfile_component], which chose its own order",
          with_steps(PI_CASE, PI_CASE["steps"][:8]
                     + ["9. [unfile_component] Unfile 'Base'"]
                     + PI_CASE["steps"][8:]))
untouched("a [gear_train] plan, whose finishing rule is delete, not move",
          {"steps": ["1. [extrude_rectangle] plate 120 x 50 -> 'Plate'",
                     "2. [gear_train] 3 gears, frame_body 'Plate'",
                     "3. [fillet_edges] Fillet the plate's outer edges R2"]})
geometry_between = with_steps(HINGED_BOX, HINGED_BOX["steps"][:5] + [
    "6. [hinge] Create a pin hinge between 'Base' and 'LidPlate' along max_y",
    "7. [face_pocket] Cut a 12 x 2 thumb notch in the front face of 'LidPlate'",
    "8. [fillet_edges] Fillet all outside vertical edges of 'LidPlate' R2"])
untouched("geometry between the hinge and the fillet — moving would leave the "
          "notch sharp", geometry_between)
untouched("finishing already before the hinge — the later pass may be on purpose",
          with_steps(HINGED_BOX, HINGED_BOX["steps"][:5] + [
              "6. [fillet_edges] Fillet the inside verticals of 'Base' R1",
              "7. [hinge] Create a pin hinge between 'Base' and 'LidPlate'",
              "8. [fillet_edges] Fillet the outside verticals of 'LidPlate' R2"]))
untouched("a plan that is not a plan", {"steps": "1. extrude it"})
untouched("a plan with no steps", {"design_intent": {}})

# A part filed under its own body's name is not renamed, and neither is a part
# name some other step already uses for a body.
same_name = with_steps(PI_CASE, PI_CASE["steps"][:6] + [
    "7. [make_component] File 'Base' as component 'Base'",
    "8. [fillet_edges] Fillet the outer vertical edges of 'Base' R1"])
out, _ = plan_repair.repair(same_name)
check("a part named after its body keeps the name", "'Base'" in out["steps"][6],
      out["steps"])

# ═══════════════════════════════════════════════════════════════════════════
section("the access is not also closed — when it is the lid that closes it")

LIDDED = {"design_intent": {"function": {
    "job": "holds a Pi 5", "holds": "Raspberry Pi 5, 85 x 56 x 17",
    "mode": "encloses", "access": "+Z", "down": "-Z", "through": "none",
    "closed_by": {"-Z": "the base floor, step 2", "sides": "the walls, step 3",
                  "+Z": "the lid (a separate part, built in step 5)"},
    "retainer": "none"}}, "steps": []}
contradiction = "AND as closed"
before = texts(design_checks._function_findings(LIDDED["design_intent"], LIDDED))
fixed, notes = plan_repair.repair(LIDDED)
after = texts(design_checks._function_findings(fixed["design_intent"], fixed))
check("the plan as written is blocked for it",
      any(contradiction in t for t in before), before)
check("the repaired one is not", not any(contradiction in t for t in after), after)
check("only the +Z entry went",
      set(fixed["design_intent"]["function"]["closed_by"]) == {"-Z", "sides"})
check("one note", len(notes) == 1 and "+Z" in notes[0], notes)

walled = copy.deepcopy(LIDDED)
walled["design_intent"]["function"].update(
    access="+Y", closed_by={"-Z": "the floor", "+Z": "the lid, step 5",
                            "+Y": "the base wall with the slot cutout",
                            "-Y": "wall", "+X": "wall", "-X": "wall"})
untouched("a WALL listed on the access side — maybe the access is what is wrong",
          walled)
both = copy.deepcopy(LIDDED)
both["design_intent"]["function"]["closed_by"]["-Z"] = "the floor, opposite +Z"
untouched("removing the entry would not clear it — another entry names +Z too",
          both)

# A 2026-10-10 baseline listed its own opening as "none": the gate's first two
# rounds both asked for it to be removed.
OPEN = copy.deepcopy(LIDDED)
OPEN["design_intent"]["function"]["closed_by"]["+Z"] = (
    "none — the opening faces straight up, so gravity keeps the battery in")
before = texts(design_checks._function_findings(OPEN["design_intent"], OPEN))
fixed, notes = plan_repair.repair(OPEN)
after = texts(design_checks._function_findings(fixed["design_intent"], fixed))
check("an access entry that says NOTHING closes it is blocked as written",
      any(contradiction in t for t in before), before)
check("  ...and repaired: the entry goes, the finding with it",
      not any(contradiction in t for t in after)
      and set(fixed["design_intent"]["function"]["closed_by"]) == {"-Z", "sides"},
      after)
walled_open = copy.deepcopy(walled)
walled_open["design_intent"]["function"]["closed_by"]["+Y"] = (
    "the base wall, with an opening for the ports")
untouched("a wall that merely HAS an opening is not an entry saying it is open",
          walled_open)

# ═══════════════════════════════════════════════════════════════════════════
section("a parameters-only step in a marked plan gets its marker")

MARKED = ["2. [extrude_rectangle] 36 x 28 x 6.5 -> solid 'Holder'",
          "3. [face_pocket] 32.4 x 24.4 x 2.5 pocket in the top of 'Holder'"]
fixed, notes = plan_repair.repair(
    {"steps": ["1. Create user parameters card_w=24, card_l=32, wall=2"] + MARKED})
check("it is marked [user_parameters]",
      fixed["steps"][0] == "1. [user_parameters] Create user parameters "
                           "card_w=24, card_l=32, wall=2", fixed["steps"][0])
check("one note", len(notes) == 1, notes)
untouched("not when the step also builds — the example's step 1 revolves the body",
          {"steps": ["1. Create user parameters body_dia, wall; sketch the "
                     "half-profile and revolve it -> body 'MugBody'"] + MARKED})
untouched("not in a plan written in prose, which never adopted markers",
          {"steps": ["1. Create user parameters card_w=24",
                     "2. Extrude the holder 36 x 28 x 6.5"]})

# ═══════════════════════════════════════════════════════════════════════════
section("through the real call site: the planner's plan is repaired on arrival")

EVENTS: list[tuple[str, dict]] = []
reply = {"thought": "p", "tool": "plan", **copy.deepcopy(PI_CASE)}
pipeline.get_agent_decision = (
    lambda agent, prompt, image_path=None, status=None:
    pipeline.parse_agent_output(json.dumps(reply), agent))
pipeline.emit = lambda kind, **kw: EVENTS.append((kind, kw))
LOGGED: list = []
ctx = pipeline.PipelineContext(brief="make a case for a raspberry pi 5")
ctx.requirements = {"part": "Pi 5 case"}
pipeline.stage_plan(ctx, log=lambda *a: LOGGED.append(a))
check("ctx.plan is the repaired plan",
      pipeline.fusion_actions.step_action(ctx.plan["steps"][-1]) == "make_component",
      ctx.plan["steps"][-3:])
check("the user is told what was fixed",
      any(k == "note" and kw["text"].startswith("fixed in the plan:")
          for k, kw in EVENTS), [kw for k, kw in EVENTS if k == "note"])
plan_events = [kw for k, kw in EVENTS if k == "plan"]
check("the plan event carries the repaired steps",
      plan_events and plan_events[-1]["steps"] == ctx.plan["steps"])
check("the log records the repairs",
      LOGGED and LOGGED[-1][2].get("repairs"), LOGGED and LOGGED[-1][2])
check("the run's loop trail says a repair happened",
      any("repaired without a model call" in t for t in ctx.trail), ctx.trail)
section("a fillet of corners [enclosure] already rounded is dropped")
# 20261011_041913: [enclosure] closure screws, then "Fillet all external
# vertical edges of Base and Lid at R2mm". The kernel found no edge there to
# fillet, and the builder spent nine turns walking the radius down to 0.1.
_box_plan = {
    "design_intent": {"function": {"closed_by": {"-X": "the wall (step 2)",
                                                 "-Y": "the wall (step 4)"}}},
    "parameters": [{"name": "w", "value_mm": 2,
                    "description": "rounded in step 4"}],
    "steps": [
        "1. [user_parameters] Create the parameters.",
        "2. [enclosure] Build base and lid: length=90, width=61, height=20, "
        "closure='screws', base_body='Base', lid_body='Lid'.",
        "3. [face_pocket] Cut USB-C opening on Base: face='-Y', width=12.5, "
        "height=7, centre at (0, -30.5, 8), through=yes.",
        "4. [fillet_edges] Fillet all external vertical edges of Base and Lid "
        "at R4mm.",
        "5. [fillet_edges] Fillet the top edge of 'Lid' at R1 (where=top).",
        "6. [make_component] File 'Base' as part 'BasePart' (grounded)."]}
_fixed, _notes = plan_repair.repair(_box_plan)
check("the outer-vertical fillet after [enclosure] is removed",
      len(_fixed["steps"]) == 5
      and not any("vertical" in s for s in _fixed["steps"]), _fixed["steps"])
# 20261012_155437: with the fillet step gone, a gate reviewer read "R2 on all
# outer vertical corners" in the intent, found no fillet, and asked for it back.
check("  ...and the box step says its own rounding is that finish",
      "the plan's finish for its four upright outside corners" in _fixed["steps"][1],
      _fixed["steps"][1])
_fin = copy.deepcopy(_box_plan)
_fin["design_intent"] = {"finishing": "R2 on all outer vertical corners; no chamfers."}
_fin_fixed = plan_repair.repair(_fin)[0]
check("  ...as does the intent's finishing line",
      "rounds its own upright corners" in _fin_fixed["design_intent"]["finishing"],
      _fin_fixed["design_intent"])
check("  ...its radius goes to the box's corner_r_mm",
      "corner_r_mm=4" in _fixed["steps"][1], _fixed["steps"][1])
check("  ...the steps after it are renumbered",
      _fixed["steps"][3].startswith("4. [fillet_edges] Fillet the top edge")
      and _fixed["steps"][4].startswith("5. [make_component]"), _fixed["steps"])
check("  ...and a citation of the removed step now cites the box",
      _fixed["parameters"][0]["description"] == "rounded in step 2"
      and _fixed["design_intent"]["function"]["closed_by"]["-Y"]
      == "the wall (step 2)", _fixed)
check("  ...with a note saying why",
      any("already rounds the box's four vertical outside corners" in n
          for n in _notes), _notes)
check("  ...and the plan it was given is untouched",
      len(_box_plan["steps"]) == 6)

_stated = copy.deepcopy(_box_plan)
_stated["steps"][1] = _stated["steps"][1].replace("closure=", "corner_r_mm=5, closure=")
check("a corner radius the box already states is kept",
      "corner_r_mm=5" in plan_repair.repair(_stated)[0]["steps"][1]
      and len(plan_repair.repair(_stated)[0]["steps"]) == 5)
_sharp = copy.deepcopy(_box_plan)
_sharp["steps"][1] = _sharp["steps"][1].replace("closure=", "corner_r_mm=0, closure=")
check("a box stated sharp takes the fillet's radius instead",
      "corner_r_mm=4," in plan_repair.repair(_sharp)[0]["steps"][1])
# A radius over 0 and no more than the wall cannot go on the box: the shell
# leaves its inside corner nothing to round (20261011_135349, R0.8 on a 0.8
# wall, never built).
_thin = copy.deepcopy(_box_plan)
_thin["steps"][1] = _thin["steps"][1].replace("closure=", "wall=0.8, closure=")
_thin["steps"][3] = "4. [fillet_edges] Fillet all external vertical edges of Base at R0.8mm."
_thin_fixed = plan_repair.repair(_thin)[0]
check("a fillet no bigger than the wall is dropped, its radius NOT put on the box",
      len(_thin_fixed["steps"]) == 5 and "corner_r_mm" not in _thin_fixed["steps"][1],
      _thin_fixed["steps"][1])
_thin_sharp = copy.deepcopy(_thin)
_thin_sharp["steps"][1] = _thin_sharp["steps"][1].replace("closure=", "corner_r_mm=0, closure=")
check("  ...and on a box stated square it is a real fillet, and stays",
      len(plan_repair.repair(_thin_sharp)[0]["steps"]) == 6)
import fusion_actions as _fa_r  # noqa: E402
_args = {"length_mm": 89, "width_mm": 60, "height_mm": 20, "closure": "screws",
         "wall_mm": 0.8, "lid_mm": 0.8, "corner_r_mm": 0.8, "center_x_mm": 0,
         "center_y_mm": 0, "lip_mm": 1.5, "clearance_mm": 0.2, "screw": "M3",
         "base_body": "Base", "lid_body": "Lid"}
try:
    _fa_r.enclosure_layout(_args)
    _why = ""
except _fa_r.ActionError as exc:
    _why = str(exc)
check("[enclosure] refuses a corner radius no bigger than its wall, and says why",
      "no more than the 0.8 mm wall" in _why, _why)
check("  ...and takes one just over it, or 0",
      bool(_fa_r.enclosure_layout(dict(_args, corner_r_mm=1.0)))
      and bool(_fa_r.enclosure_layout(dict(_args, corner_r_mm=0))))
_slot = copy.deepcopy(_box_plan)
_slot["steps"][3] = ("4. [fillet_edges] where = outer_vertical radius=0.5 "
                     "target='Base'")
check("written as slots, with the radius after the where",
      len(plan_repair.repair(_slot)[0]["steps"]) == 5
      and "corner_r_mm" not in plan_repair.repair(_slot)[0]["steps"][1])
_quoted = copy.deepcopy(_box_plan)
_quoted["steps"][3] = ("4. [fillet_edges] Fillet outer vertical edges of 'Base' "
                       "at radius 2 (where='outer_vertical').")
check("  ...and with the where quoted, as 20261011_123828 wrote it",
      len(plan_repair.repair(_quoted)[0]["steps"]) == 5)

for _why, _line in (
        ("a step that also breaks the top edges",
         "4. [fillet_edges] Fillet the outer vertical and top edges of Base at R2"),
        ("inner edges",
         "4. [fillet_edges] Fillet the inner vertical edges of Base at R1"),
        ("a body the box did not make",
         "4. [fillet_edges] Fillet the outer vertical edges of 'Bracket' at R2"),
        ("edges round an opening",
         "4. [fillet_edges] Fillet the outer vertical edges of the port opening at R1"),
        ("vertical edges that are not the outside",
         "4. [fillet_edges] Fillet the vertical edges of Base at R2")):
    _p = copy.deepcopy(_box_plan)
    _p["steps"][3] = _line
    check(f"left alone: {_why}",
          len(plan_repair.repair(_p)[0]["steps"]) == 6)
_before = copy.deepcopy(_box_plan)
_before["steps"][1], _before["steps"][3] = _box_plan["steps"][3], _box_plan["steps"][1]
check("left alone: a fillet before the box exists",
      not any("already rounds" in n for n in plan_repair.repair(_before)[1]))
check("left alone: no [enclosure] at all",
      not any("already rounds" in n for n in plan_repair.repair(
          {"steps": [_box_plan["steps"][3]]})[1]))
section("a minus sign typed as another character is written '-'")
# 20261011_051812: "Cut the first USB-A opening on the \u2011Y face ... centre
# at (\u201120,0)". To every regex in design_checks that names no face and no
# centre, so each check reading the step was silently skipped.
_dash = {"parameters": [{"name": "x0", "value_mm": -20,
                         "description": "\u2212X end of the slot"}],
         "design_intent": {"function": {"closed_by": {"\u2011Y": "the wall"}}},
         "steps": ["1. [face_pocket] Cut the USB\u2011A opening on the \u2011Y "
                   "face: width 15, centre at (\u201120, 0), through=yes \u2014 "
                   "for the plug, 3\u20135 mm deep at \u20132 mm"]}
_fixed, _notes = plan_repair.repair(_dash)
check("U+2011 and U+2212 in steps, parameters and intent become '-'",
      "-Y face" in _fixed["steps"][0] and "(-20, 0)" in _fixed["steps"][0]
      and "USB-A" in _fixed["steps"][0]
      and _fixed["parameters"][0]["description"].startswith("-X")
      and "-Y" in _fixed["design_intent"]["function"]["closed_by"], _fixed)
check("an en dash against a number is a minus; the em dash is prose and stays",
      "at -2 mm" in _fixed["steps"][0] and "\u2014" in _fixed["steps"][0]
      and "3-5 mm" in _fixed["steps"][0], _fixed["steps"][0])
check("  ...with a note counting them",
      any("minus sign" in n for n in _notes), _notes)
# 20261011_095845: "center X = +44\u202fmm, Y = +34.9\u202fmm" — a narrow no-break
# space between number and unit, and every size and centre read stopped there.
_spaced = plan_repair.repair({"steps": [
    "1. [face_pocket] USB-C: width 12.5\u202fmm, center X = +44\u00a0mm"]})[0]
check("a no-break space between a number and its unit is a plain space",
      "12.5 mm" in _spaced["steps"][0] and "+44 mm" in _spaced["steps"][0],
      _spaced["steps"][0])
check("  ...and the plan it was given is untouched",
      "\u2011Y" in _dash["steps"][0])
check("a plan with nothing to rewrite gets no note",
      not any("minus sign" in n for n in plan_repair.repair(
          {"steps": ["1. [extrude_rectangle] a plate \u2014 4 mm thick"]})[1]))

import re as _re_minus  # noqa: E402
import agents as _agents_minus  # noqa: E402
# The planner copied it from its own worked example ("body_height \u2212 one
# wall"); a prompt that types a minus another way teaches every plan to.
for _name, _mod in _agents_minus.AGENTS.items():
    check(f"{_name}'s prompt types every minus as '-'",
          not _re_minus.search("[\u2010\u2011\u2012\u2212]", _mod.INSTRUCTIONS))


# 20261011_191256 asked for the corners and the lid's top edges in ONE step,
# each with its own radius. Left whole, the builder kept failing the corner
# half, and the lid's edges with it.
_mixed = copy.deepcopy(_box_plan)
_mixed["steps"][3] = ("4. [fillet_edges] Fillet the outer vertical edges of Base "
                      "and Lid with radius 4, and the lid's top outer edges with "
                      "radius 1.")
_mfixed, _mnotes = plan_repair.repair(_mixed)
check("a step that also asks for the corners loses only that clause",
      _mfixed["steps"][3] == "4. [fillet_edges] Fillet the lid's top outer edges "
      "with radius 1." and len(_mfixed["steps"]) == 6, _mfixed["steps"])
check("  ...the corner clause's radius goes on the box",
      "corner_r_mm=4" in _mfixed["steps"][1], _mfixed["steps"][1])
check("  ...with a note saying which step",
      any("took the outer vertical edges out of step 4" in n for n in _mnotes), _mnotes)
_list = copy.deepcopy(_box_plan)
_list["steps"][3] = ("4. [fillet_edges] Fillet all external vertical edges at R4, "
                     "the lid lip inner edge at R1, and the standoff tops at R1")
check("  ...and from a list of three, as 20261011_070636 wrote it",
      plan_repair.repair(_list)[0]["steps"][3] == "4. [fillet_edges] Fillet the "
      "lid lip inner edge at R1, and the standoff tops at R1.",
      plan_repair.repair(_list)[0]["steps"][3])
_one_r = copy.deepcopy(_box_plan)
_one_r["steps"][3] = ("4. [fillet_edges] Fillet the outer vertical edges, and the "
                      "top edges of Base at R2")
check("left alone: clauses that share one radius",
      plan_repair.repair(_one_r)[0]["steps"][3] == _one_r["steps"][3])
section("a box whose corner the plan puts at the origin is built there")
# 20261011_191256: "[enclosure] ... extrude a rectangle outer_length_x by
# outer_width_y ... with one corner at origin (0,0,0)", every later position
# from that corner, and the box built centred on it.
_corner = {"steps": [
    "1. [user_parameters] Create parameters.",
    "2. [enclosure] Build base and lid: extrude a rectangle outer_length_x by "
    "outer_width_y by outer_height_z with one corner at origin (0,0,0), closure "
    "`screws`.",
    "3. [rod] standoff at (9.1, 9.1, 1.6)"]}
_fixed, _notes = plan_repair.repair(_corner)
check("the box is given the centre that puts its corner at the origin",
      "center_x_mm=outer_length_x/2, center_y_mm=outer_width_y/2" in _fixed["steps"][1]
      and any("corner at the origin" in n for n in _notes), _fixed["steps"][1])
_stated = copy.deepcopy(_corner)
_stated["steps"][1] = _stated["steps"][1].replace("closure", "center_x_mm=45, closure")
check("  ...and a box that states its centre is left alone",
      plan_repair.repair(_stated)[0]["steps"][1] == _stated["steps"][1])
check("  ...as is one that says nothing about its corner",
      not any("corner at the origin" in n for n in plan_repair.repair({"steps": [
          "2. [enclosure] Build base and lid: length 90, width 61, closure screws."]})[1]))


_named_wall = copy.deepcopy(_thin)
_named_wall["parameters"] = [{"name": "wall_thick", "value_mm": 1.6}]
_named_wall["steps"][1] = _named_wall["steps"][1].replace("wall=0.8", "shell with wall_thick")
_named_wall["steps"][3] = "4. [fillet_edges] Fillet all external vertical edges of Base at R1.8mm."
check("a wall given by its parameter's name is read through it",
      "corner_r_mm=1.8" in plan_repair.repair(_named_wall)[0]["steps"][1],
      plan_repair.repair(_named_wall)[0]["steps"][1])


section("a corner radius the wall leaves no room for is raised")
# 20261011_214700: "wall=wall_thickness (2) ... corner_r=2" — a box the
# kernel cannot shell, and one every check reading it went quiet on.
_cw = {"parameters": [{"name": "wall_thickness", "value_mm": 2}],
        "steps": ["1. [user_parameters] Create the parameters.",
                  "2. [enclosure] length=89, width=60, height=20, "
                  "wall=wall_thickness, lid=2, corner_r=2, closure=screws."]}
_cw_fixed, _cw_notes = plan_repair.repair(_cw)
check("a corner radius equal to the wall goes to just over it",
      "corner_r=3," in _cw_fixed["steps"][1]
      and any("cannot be built" in n for n in _cw_notes), _cw_fixed["steps"][1])
import fusion_actions as _fa_cw  # noqa: E402
check("  ...and the box it leaves is one [enclosure] builds",
      bool(_fa_cw.enclosure_layout({"length_mm": 89, "width_mm": 60, "height_mm": 20,
                                    "closure": "screws", "wall_mm": 2, "lid_mm": 2,
                                    "corner_r_mm": 3, "center_x_mm": 0,
                                    "center_y_mm": 0, "lip_mm": 1.5,
                                    "clearance_mm": 0.2, "screw": "M3",
                                    "base_body": "Base", "lid_body": "Lid"})))
for _r in ("corner_r=0", "corner_r_mm=4", "corner_r=2.5"):
    _ok = copy.deepcopy(_cw)
    _ok["steps"][1] = _ok["steps"][1].replace("corner_r=2", _r)
    check(f"left alone: {_r} on a 2 mm wall",
          plan_repair.repair(_ok)[0]["steps"][1].split(" The box's own")[0]
          == _ok["steps"][1])


section("a screwed box the device cannot go into grows to the size that clears")
# 20261012_003449: an 85 x 56 Pi 5 in a 93 x 61 box closed with screws. The
# gate said "Make the box at least 101 long" and the planner kept 93 through
# two replans: the spec had sized the box as the board plus its walls.
def _pibox(length="outer_length", closure="screws", params=None):
    return {"design_intent": {"function": {"mode": "encloses",
                                           "article_mm": [85, 56, 17.6]}},
            "parameters": params if params is not None else [
                {"name": "outer_length", "value_mm": 93},
                {"name": "outer_width", "value_mm": 61}],
            "steps": ["1. [user_parameters] Create the parameters.",
                      f"2. [enclosure] Build base and lid: length_mm={length}, "
                      f"width_mm=outer_width, height_mm=28, wall=2, lid=2, "
                      f"closure {closure}."]}


_g, _gn = plan_repair.repair(_pibox())
check("the box's length parameter is set to the length that clears the bosses",
      {p["name"]: p["value_mm"] for p in _g["parameters"]}["outer_length"] == 101
      and any("set outer_length to 101 (was 93)" in n for n in _gn), _gn)
check("  ...after which the gate finds nothing to say about the fit",
      not design_checks._device_fit_findings(_g))
_lit = plan_repair.repair(_pibox(length="93"))[0]
check("  ...a length written as a number is rewritten",
      "length_mm=101," in _lit["steps"][1], _lit["steps"][1])
for _why, _plan in (
        ("a box already big enough", _pibox(params=[
            {"name": "outer_length", "value_mm": 105},
            {"name": "outer_width", "value_mm": 61}])),
        ("a box closed without screws", _pibox(closure="plain")),
        ("a length it cannot rewrite", _pibox(length="(outer_width + 32)"))):
    check(f"left alone: {_why}",
          not any("screw bosses" in n for n in plan_repair.repair(_plan)[1]))


section("a known board's case is laid out from its drawing")
# Nine live Pi 5 cases, one coordinate mistake or more in every one: posts off
# the holes, ports in the wrong wall, beside or below their connectors,
# through the rim, into the bosses. The table holds every number.
_pi_plan = {
    "design_intent": {"archetype": "A Raspberry Pi 5 case",
                      "function": {"mode": "encloses", "holds": "a Raspberry Pi 5",
                                   "access": "+Z", "article_mm": [85, 56, 1.6]}},
    "parameters": [{"name": "L", "value_mm": 91}, {"name": "W", "value_mm": 62},
                   {"name": "H", "value_mm": 22}],
    "steps": ["1. [user_parameters] Create L, W, H.",
              "2. [enclosure] Build base and lid: length_mm=L, width_mm=W, "
              "height_mm=H, wall=2, lid=2, closure screws.",
              "3. [rod] Standoff 1 at (4.5, 4.5, 0), length 3, dia 6, join Base.",
              "4. [face_pocket] Cut the USB-C opening on the -Y face: centre at "
              "(0, -31, 3), width 12, height 6, through=yes.",
              "5. [face_pocket] Cut a vent: face=-X, centre at (-45.5, 0, 10), "
              "width 20, height 2, through=yes.",
              "6. [fillet_edges] Fillet the lid's top edges, radius 1."]}
_lay, _lay_notes = plan_repair.repair(copy.deepcopy(_pi_plan))
_txt = "\n".join(_lay["steps"])
check("the box grows to clear the bosses, the openings and the tallest jack",
      {p["name"]: p["value_mm"] for p in _lay["parameters"]}["L"] == 101
      and {p["name"]: p["value_mm"] for p in _lay["parameters"]}["W"] >= 68
      and {p["name"]: p["value_mm"] for p in _lay["parameters"]}["H"] >= 27,
      _lay["parameters"])
check("  ...the board stands on four posts under its own holes, each with a pilot",
      all(f"start at ({x:g}, {y:g}, 1)" in _txt for x, y in
          ((-39, -24.5), (19, -24.5), (-39, 24.5), (19, 24.5)))
      and _txt.count("[hole] Pilot for the board's M2.5") == 4, _txt)
check("  ...every port opens at the drawing's place, at its connector's height",
      "face=right (+X), centre at (50.5, -17.8, 13.35)" in _txt       # RJ45 at 10.2
      and "face=right (+X), centre at (50.5, 1.1, 14.6)" in _txt      # USB at 29.1
      and "face=front (-Y)" in _txt and "centre at (-31.3," in _txt,  # USB-C at 11.2
      _txt)
check("  ...and the header has its slot through the lid",
      "40-pin GPIO header slot through the lid" in _txt and "face=top (+Z)" in _txt)
check("  ...replacing the planner's own post and port, keeping its vent and fillet",
      "Standoff 1 at (4.5" not in _txt and "width 12, height 6" not in _txt
      and "Cut a vent" in _txt and "Fillet the lid's top edges" in _txt, _txt)
check("  ...and the vent it kept moves with the wall the box's growth moved",
      "Cut a vent: face=-X, centre at (-50.5, 0, 10)" in _txt, _txt)
check("  ...each laid-out step is also an exact action, for the harness to build",
      len(_lay["harness_actions"]) == 15 and _lay["harness_after_step"] == 2
      and _lay["harness_actions"][0] == {"plan_step": 3, "action": "rod", "args": {
          "body_name": "Base", "axis": "z", "start_x_mm": -39.0, "start_y_mm": -24.5,
          "start_z_mm": 1.0, "length_mm": 4.0, "dia_mm": 6.0, "operation": "join"}}
      and all(_lay["steps"][a["plan_step"] - 1].endswith(plan_repair.HARNESS_BUILT)
              for a in _lay["harness_actions"]), _lay.get("harness_actions", [])[:1])
check("  ...the device is the board with its connectors on it",
      _lay["design_intent"]["function"]["article_mm"] == [85.0, 56.0, 17.6])
# 20261012_142145: a replan named its parameters after the box's slots —
# "length_mm, width_mm, height_mm, wall_mm, lid_thickness_mm" — the box read
# as nothing, and neither the layout nor any box check ran on it.
_slotted, _sn = plan_repair.repair({
    "design_intent": {"archetype": "A Raspberry Pi 4 case",
                      "function": {"mode": "encloses", "holds": "a Raspberry Pi 4",
                                   "access": "+Z", "article_mm": [85, 56, 17.6]}},
    "parameters": [{"name": "length_mm", "value_mm": 93},
                   {"name": "width_mm", "value_mm": 64},
                   {"name": "height_mm", "value_mm": 24},
                   {"name": "wall_mm", "value_mm": 2},
                   {"name": "lid_thickness_mm", "value_mm": 2}],
    "steps": ["1. [user_parameters] length_mm, width_mm, height_mm, wall_mm, "
              "lid_thickness_mm.",
              "2. [enclosure] Build base_body and lid_body: outer dimensions "
              "length_mm, width_mm, height_mm, wall_mm, lid_thickness_mm, "
              "closure screws (M3)."]})
check("a box sized by parameters named as its slots is read, grown and laid out",
      design_checks.box_size(_slotted) == {"length": 101.0, "width": 69.0,
                                           "height": 28.0}
      and len(_slotted.get("harness_actions") or []) == 16,
      (design_checks.box_size(_slotted), len(_slotted.get("harness_actions") or []), _sn))
# 20261012_144610: the box step named no size; the plan declared
# external_length/_width/_height and never said they were the box's.
_unsized, _un = plan_repair.repair({
    "design_intent": {"archetype": "A Raspberry Pi 4 case",
                      "function": {"mode": "encloses", "holds": "Raspberry Pi 4",
                                   "access": "+Z", "article_mm": [85, 56, 17.6]}},
    "parameters": [{"name": "external_length", "value_mm": 89},
                   {"name": "external_width", "value_mm": 60},
                   {"name": "external_height", "value_mm": 30},
                   {"name": "wall_thickness", "value_mm": 2},
                   {"name": "lid_thickness", "value_mm": 2}],
    "steps": ["1. [user_parameters] external_length, external_width, "
              "external_height, wall_thickness, lid_thickness.",
              "2. [enclosure] Build base_body and lid_body: base_body hollowed "
              "open at the top with wall_thickness, lid_body thickness "
              "lid_thickness, closure screws M3, base centered at origin."]})
check("a box step that names no size takes the plan's own outer-size parameters",
      "length_mm=external_length" in _unsized["steps"][1]
      and design_checks.box_size(_unsized) is not None
      and len(_unsized.get("harness_actions") or []) == 16,
      (_unsized["steps"][1][:160], len(_unsized.get("harness_actions") or []), _un))
_two = plan_repair.repair({
    "design_intent": {"archetype": "a box", "function": {"holds": "parts"}},
    "parameters": [{"name": "external_length", "value_mm": 89},
                   {"name": "outer_length", "value_mm": 80},
                   {"name": "external_width", "value_mm": 60},
                   {"name": "external_height", "value_mm": 30}],
    "steps": ["1. [enclosure] Build base and lid, closure screws."]})[0]
check("  ...but not when two parameters could be the length",
      "length_mm=" not in _two["steps"][0], _two["steps"][0])
# 20261012_151808: the box left its body names to the action's defaults; the
# laid-out header slot targeted 'Lid' and the gate's reviewer called it undefined.
check("the box step names the bodies its laid-out steps build on",
      "base_body='Base'" in _lay["steps"][1] and "lid_body='Lid'" in _lay["steps"][1],
      _lay["steps"][1])
# 20261012_155437_2: an SD holder's block was built centred and its pockets
# and notches were all measured from its corner.
def _blk(steps, params):
    return plan_repair.repair({"design_intent": {"archetype": "a holder"},
                               "parameters": [{"name": k, "value_mm": v}
                                              for k, v in params.items()],
                               "steps": steps})[0]["steps"][0]


_sd = _blk(["1. [extrude_rectangle] Extrude a rectangle of length L, width W, "
            "height 4.3 -> 'Holder'.",
            "2. [cut_pocket] Pocket in the top face: center at (18.2, 14.2, 3).",
            "3. [cut_pocket] Pocket in the top face: center at (121.4, 14.2, 3).",
            "4. [face_pocket] Notch through the -Y face: center at (18.2, 0, 3)."],
           {"L": 139.6, "W": 28.4})
check("a block whose features are measured from its corner is centred on its halves",
      "center_x_mm=L/2" in _sd and "center_y_mm=W/2" in _sd, _sd)
_gear = _blk(["1. [extrude_rectangle] Plate of length 160, width 30, thickness 4.",
              "2. [face_pocket] Pocket on the top face centred at (20, 0).",
              "3. [face_pocket] Pocket on the top face centred at (140, 0)."], {})
check("  ...only along the axis whose positions say so",
      "center_x_mm=160/2" in _gear and "center_y_mm" not in _gear, _gear)
# 20261013_085444: "size holder_width X, holder_depth Y, holder_height Z, with
# one corner at the origin", slots "at (slot_x1, 0, ...)".
_said = _blk(["1. [extrude_rectangle] Create a solid block 'Holder' with size "
              "hw X, hd Y, hh Z, with one corner at the origin (0,0,0).",
              "2. [face_pocket] Cut a slot on the front face (-Y) at (hx, 0, 14)."],
             {"hw": 17.5, "hd": 34.4, "hh": 27.4, "hx": 2.75})
check("  ...and a block that SAYS its corner is at the origin, sized by axis",
      "center_x_mm=hw/2" in _said and "center_y_mm=hd/2" in _said, _said)
check("  ...and not at all for a block whose features are measured from its centre",
      "center_" not in _blk(["1. [extrude_rectangle] Block of length 60, width 40.",
                             "2. [cut_pocket] Pocket on top centred at (-15, 0).",
                             "3. [cut_pocket] Pocket on top centred at (15, 0)."], {}))
check("  ...nor for a +Y-face notch at a centred block's half width",
      "center_" not in _blk(["1. [extrude_rectangle] Block of length 60, width 40.",
                             "2. [cut_pocket] Pocket on top centred at (0, 0).",
                             "3. [face_pocket] Notch on the +Y face centred at (0, 20)."], {}))
# 20261013_090617: four identical card pockets and no function.cavity_mm; the
# gate spent a round asking for "the space it sits in".
def _cav(steps, fn, params):
    return plan_repair.repair({"design_intent": {"archetype": "a holder",
                                                 "function": fn},
                               "parameters": [{"name": k, "value_mm": v}
                                              for k, v in params.items()],
                               "steps": steps})[0]["design_intent"]["function"]


_card_fn = {"holds": "a full-size SD card", "article_mm": [32, 24, 2.1]}
_pk = [f"{i}. [cut_pocket] Pocket into the top: length pl, width pw, depth pd, "
       f"centre at (0, {y}, 2)." for i, y in ((2, -13), (3, 13))]
_got = _cav(["1. [extrude_rectangle] Block length 36, width 60, height 4.5."] + _pk,
            dict(_card_fn), {"pl": 32.4, "pw": 24.4, "pd": 2.5})
check("identical pockets that hold the article are stated as its cavity",
      _got.get("cavity_mm") == [32.4, 24.4, 2.5], _got)
check("  ...not when the pockets differ",
      "cavity_mm" not in _cav(["1. [extrude_rectangle] Block length 36, width 60, height 4.5.",
                               _pk[0], "3. [cut_pocket] Pocket: length 10, width 10, "
                               "depth 1, centre at (0, 20, 2)."],
                              dict(_card_fn), {"pl": 32.4, "pw": 24.4, "pd": 2.5}))
check("  ...nor in a box, whose cavity is its inside",
      "cavity_mm" not in _cav(["1. [enclosure] Build base and lid: length_mm=101, "
                               "width_mm=69, height_mm=28, closure screws.",
                               "2. [cut_pocket] Board recess: length 86, width 57, "
                               "depth 0.8, centre at (0, 0, 2)."],
                              {"holds": "spare parts"}, {}))
# 20261012_151808 and _155437: no fillet step was ever written, so nothing told
# the gate's reviewer the box rounds its corners, and it asked for R2 fillets.
_plain = plan_repair.repair({"design_intent": {"archetype": "a box",
                                               "finishing": "R2 on the outer corners."},
                             "parameters": [],
                             "steps": ["1. [enclosure] Build base and lid: length_mm=80, "
                                       "width_mm=50, height_mm=30, closure=screws."]})[0]
check("a rounded box says its rounding is the corners' finish, fillet step or not",
      "the plan's finish for its four upright outside corners" in _plain["steps"][0]
      and "rounds its own upright corners" in _plain["design_intent"]["finishing"],
      (_plain["steps"][0], _plain["design_intent"]))
_square = plan_repair.repair({"design_intent": {"archetype": "a box"}, "parameters": [],
                              "steps": ["1. [enclosure] Build base and lid: length_mm=80, "
                                        "width_mm=50, height_mm=30, corner_r_mm=0, "
                                        "closure=screws."]})[0]
check("  ...and a box stated square says nothing of the kind",
      "upright outside corners" not in _square["steps"][0], _square["steps"][0])
# 20261012_155437: closed_by left -X out of a Pi 5 case built on [enclosure],
# and the gate spent a round on "the board can leave by -X".
_cb = plan_repair.repair({"design_intent": {"archetype": "a case", "function": {
    "mode": "encloses", "holds": "spare parts", "access": "+Z",
    "closed_by": {"-Z": "floor (step 1)", "+X": "wall", "-Y": "wall", "+Y": "wall"}}},
    "parameters": [], "steps": ["1. [enclosure] Build base and lid: length_mm=80, "
                                "width_mm=50, height_mm=30, closure=screws."]})[0]
check("an enclosure plan's closed_by gains the walls the box builds and it left out",
      "-X" in _cb["design_intent"]["function"]["closed_by"]
      and "[enclosure]" in _cb["design_intent"]["function"]["closed_by"]["-X"],
      _cb["design_intent"]["function"]["closed_by"])
_nob = plan_repair.repair({"design_intent": {"archetype": "a tray", "function": {
    "mode": "encloses", "holds": "parts", "access": "+Z",
    "closed_by": {"-Z": "floor"}}},
    "parameters": [], "steps": ["1. [extrude_rectangle] Tray 80 x 50 x 10."]})[0]
check("  ...but not a plan with no box to close them",
      list(_nob["design_intent"]["function"]["closed_by"]) == ["-Z"])
# 20261013_095457: the plan's Pi 5 was the spec's 85 x 56 x 18; the layout
# wrote the table's 17.6 over it and the gate refused the plan for it.
_tall_pi = copy.deepcopy(_pi_plan)
_tall_pi["design_intent"]["function"]["article_mm"] = [85, 56, 18]
_tp = plan_repair.repair(_tall_pi)[0]
check("the layout keeps a stated board taller than its table height",
      _tp["design_intent"]["function"]["article_mm"] == [85.0, 56.0, 18.0],
      _tp["design_intent"]["function"]["article_mm"])
_PI_BRIEF = "a case for a raspberry pi 5 with a screwed lid"
_layout_checks = [
    design_checks._board_hole_findings(_lay, None, _PI_BRIEF),
    design_checks._port_edge_findings(_lay, None, _PI_BRIEF),
    design_checks._port_height_findings(_lay),
    design_checks._boss_clearance_findings(_lay),
    design_checks._standoff_boss_findings(_lay),
    design_checks._device_fit_findings(_lay),
    design_checks._overlapping_opening_findings(_lay),
    design_checks._face_position_findings(_lay),
    design_checks._connector_findings(_lay, None, _PI_BRIEF),
    design_checks._device_mount_findings(_lay)]
check("  ...and every check on posts, ports, bosses and fit is silent",
      not any(f.blocking for found in _layout_checks for f in found),
      [f.text[:120] for found in _layout_checks for f in found])
for _why, _swap in (("a board whose drawing gives no places",
                     ("Raspberry Pi 5", "Raspberry Pi 3")),
                    ("no [enclosure]", ("[enclosure]", "[extrude_rectangle]"))):
    _other = json.loads(json.dumps(_pi_plan).replace(*_swap))
    check(f"left to the planner: {_why}",
          not any("laid out" in n for n in plan_repair.repair(_other)[1]))


section("the box step's own names, screw and lid are taken as it states them")
# 20261012_0xxx: "[enclosure] ... screw=M3 base_body=BaseBody lid_body=LidBody"
# with no closure, and access "-Z (lid removal)".
_named = copy.deepcopy(_pi_plan)
_named["steps"][1] = ("2. [enclosure] length_mm=L width_mm=W height_mm=H wall=2 "
                      "lid=2 screw=M3 base_body=BaseBody lid_body=LidBody.")
_named["design_intent"]["function"]["access"] = "-Z (lid removal)"
_named["design_intent"]["function"]["closed_by"] = {
    "-Z": "the base floor (step 2)", "+Z": "the lid (step 2)"}
_nm, _nm_notes = plan_repair.repair(_named)
_nm_txt = "\n".join(_nm["steps"])
check("a box that names its screw and no closure is closed with screws",
      "closure=screws" in _nm["steps"][1]
      and any("set closure=screws" in n for n in _nm_notes), _nm["steps"][1])
check("  ...and the laid-out steps build on the bodies it names",
      "body_name='BaseBody'" in _nm_txt and "body_name='LidBody'" in _nm_txt
      and "body_name='Base'" not in _nm_txt, _nm_txt)
check("an [enclosure] plan's access that names the lid points up",
      _nm["design_intent"]["function"]["access"].startswith("+Z")
      and "+Z" not in _nm["design_intent"]["function"]["closed_by"],
      _nm["design_intent"]["function"])
_side = copy.deepcopy(_pi_plan)
_side["design_intent"]["function"]["access"] = "-Y (a slot for the card)"
check("  ...and one that does not name a lid is left alone",
      plan_repair.repair(_side)[0]["design_intent"]["function"]["access"]
      == "-Y (a slot for the card)")


section("parameters written as \"name=value\" text are read as objects")
# 20261012_0xxx: parameters ['outer_length=89', 'outer_width=60', ...]. Every
# check reading the plan's numbers, and the board-case layout, found none.
_txtp, _txtn = plan_repair.repair({"parameters": ["outer_length=89", "wall: 2 mm",
                                                  "lid_t = 2.5 - the lid's thickness"],
                                   "steps": ["1. [user_parameters] Create them."]})
check("each \"name=value\" is a {name, value_mm}, its note kept",
      _txtp["parameters"] == [{"name": "outer_length", "value_mm": 89.0},
                              {"name": "wall", "value_mm": 2.0},
                              {"name": "lid_t", "value_mm": 2.5,
                               "description": "the lid's thickness"}]
      and any("read 3 parameters" in n for n in _txtn), _txtp["parameters"])
check("  ...and a list with text that is not one value is left for the gate",
      plan_repair.repair({"parameters": ["outer_length is about 90 or so"],
                          "steps": ["1. x"]})[0]["parameters"]
      == ["outer_length is about 90 or so"])


section("a box's bodies called by their slot names are given those names")
# 20261012's AA-cell holder: "[enclosure] ... -> base_body, lid_body", then
# "Cut 'LidInner' from 'lid_body'" — the box was built as 'Base' and 'Lid',
# and every step naming 'lid_body' was refused.
_slots, _slot_notes = plan_repair.repair({"steps": [
    "1. [enclosure] Length 50, width 34, height 60, closure plain -> base_body, lid_body.",
    "2. [combine] Cut 'LidInner' from 'lid_body' -> solid 'LidWithLip'.",
    "3. [face_pocket] Cut a pocket on the +Z face of 'base_body'."]})
check("the box step names its bodies as the plan calls them",
      "base_body='base_body', lid_body='lid_body'" in _slots["steps"][0]
      and any("call the box's bodies" in n for n in _slot_notes), _slots["steps"][0])
check("  ...a box step that names them already is left alone",
      not any("call the box's bodies" in n for n in plan_repair.repair({"steps": [
          "1. [enclosure] Length 50, width 34, height 60, closure plain, "
          "base_body='Tray', lid_body='Cover'.",
          "2. [fillet_edges] Fillet 'Tray' at R1."]})[1]))


section("a closure said in words is written as the slot")
# 20261012_212825 and _231545: "Build base and lid with screw closure ...
# closure set to screws". The reviewer asked for closure=screws round after
# round; the builder is now handed it.
_worded = copy.deepcopy(_pi_plan)
_worded["steps"][1] = ("2. [enclosure] Build base and lid with screw closure: "
                       "length_mm=L, width_mm=W, height_mm=H, wall=2, lid=2; "
                       "closure set to screws, screw=M3.")
_wd, _wd_notes = plan_repair.repair(_worded)
check("'closure set to screws' gains closure=screws",
      "closure=screws" in _wd["steps"][1]
      and any("set closure=screws" in n and "in words" in n for n in _wd_notes),
      (_wd["steps"][1], _wd_notes))
_lipword = copy.deepcopy(_pi_plan)
_lipword["steps"][1] = ("2. [enclosure] Build base and lid with a lip closure: "
                        "length_mm=L, width_mm=W, height_mm=H, wall=2, lid=2.")
check("  ...'a lip closure' gains closure=lip",
      "closure=lip" in plan_repair.repair(_lipword)[0]["steps"][1])
_slotted = copy.deepcopy(_pi_plan)
_slotted["steps"][1] = ("2. [enclosure] length_mm=L, width_mm=W, height_mm=H, "
                        "wall=2, lid=2, closure=screws.")
check("  ...a closure already written as the slot is left as it is",
      len(_re_minus.findall(r"\bclosure\b",
                     plan_repair.repair(_slotted)[0]["steps"][1])) == 1,
      plan_repair.repair(_slotted)[0]["steps"][1])
_unsaid = copy.deepcopy(_pi_plan)
_unsaid["steps"][1] = ("2. [enclosure] length_mm=L, width_mm=W, height_mm=H, "
                       "wall=2, lid=2.")
check("  ...and a box that states no closure at all is not given one",
      not _re_minus.search(r"\bclosure\b", plan_repair.repair(_unsaid)[0]["steps"][1]))

section("a rounded box says its corner radius as a number")
# Written as read, the reviewer was told of "3. mm" corners when the slot
# ended its sentence, and of "corner_r_mm. mm" ones when it named a parameter.
_r_end = plan_repair.repair({"steps": [
    "1. [enclosure] length_mm=90, width_mm=60, height_mm=30, closure=plain, "
    "corner_r_mm=3."], "design_intent": {"finishing": "R3 on edges."}})[0]
check("'corner_r_mm=3.' is said as 3 mm, not '3. mm'",
      "own 3 mm rounded" in _r_end["steps"][0] and "3. mm" not in _r_end["steps"][0]
      and "at 3 mm." in _r_end["design_intent"]["finishing"], _r_end)
_r_name = plan_repair.repair({
    "parameters": [{"name": "corner_r_mm", "value_mm": 4}],
    "steps": ["1. [enclosure] length_mm=90, width_mm=60, height_mm=30, "
              "closure=plain, corner_r_mm=corner_r_mm."],
    "design_intent": {"finishing": "R4 on edges."}})[0]
check("  ...and 'corner_r_mm=corner_r_mm' as the parameter's 4 mm",
      "own 4 mm rounded" in _r_name["steps"][0]
      and "corner_r_mm. mm" not in _r_name["steps"][0], _r_name["steps"][0])



# ═══════════════════════════════════════════════════════════════════════════
section("a case's openings are placed by the harness from the spec")
# 20261013_154755's iPhone 16 plan, trimmed: every opening as a prose step
# restating the spec's place in another frame ("centre at Z=volume_up_along,
# Y=volume_up_z on the -X face"), which the builder then converted a third
# time. With the spec in the case's own frame, each is handed to the harness.
_PHONE_PLAN = {
    "design_intent": {
        "envelope_mm": {"width": 75.6, "depth": 151.6, "height": 12.0},
        "function": {"mode": "encloses", "access": "+Z",
                     "holds": "iPhone 16", "article_mm": [71.6, 147.6, 7.8]}},
    "parameters": [{"name": "wall_thickness", "value_mm": 1.8},
                   {"name": "outer_height", "value_mm": 12.0}],
    "steps": [
        "1. [user_parameters] Create all parameters listed above.",
        "2. [extrude_rectangle] Outer block 75.6 x 151.6 x 12, base_z_mm = "
        "-outer_height/2 \u2192 solid 'Outer'.",
        "3. [extrude_rectangle] Inner block 72 x 148 x 8.4 \u2192 solid 'Inner'.",
        "4. [combine] Cut 'Inner' from 'Outer' operation cut \u2192 solid 'Case'.",
        "5. [face_pocket] Cut screen opening on face +Z: width screen_opening_width, "
        "height screen_opening_height, depth wall_thickness (through), centre at "
        "X=screen_opening_along, Y=screen_opening_z \u2192 modifies 'Case'.",
        "6. [face_pocket] Cut USB-C opening on face -Y: depth wall_thickness "
        "(through), centre at X=usb_c_along, Z=usb_c_z on the -Y face.",
        "7. [face_pocket] Cut speaker 1 opening on face -Y: depth wall_thickness.",
        "8. [face_pocket] Cut speaker 2 opening on face -Y: depth wall_thickness.",
        "9. [face_pocket] Cut volume-up opening on face -X: depth wall_thickness "
        "(through), centre at Z=volume_up_along, Y=volume_up_z on the -X face.",
        "10. [face_pocket] Cut volume-down opening on face -X: depth wall_thickness.",
        "11. [face_pocket] Cut both microphone holes on face -Y: depth 1.8.",
        "12. [face_pocket] Cut side button opening on face -X: depth wall_thickness.",
        "13. [fillet_edges] Fillet all outer vertical edges of 'Case' R0.5.",
    ]}
_PHONE_SPEC = {
    "dimensions_mm": {"length": 75.6, "width": 151.6, "thickness": 12.0},
    "article": {"what": "iPhone 16", "size_mm": [71.6, 147.6, 7.8]},
    "features": [
        {"type": "opening", "for": "iPhone 16 screen", "face": "+Z", "along_mm": 0,
         "across_mm": 0, "width_mm": 72, "height_mm": 148},
        {"type": "opening", "for": "USB-C", "face": "-Y", "along_mm": 0,
         "z_mm": 6, "width_mm": 12.5, "height_mm": 7},
        {"type": "opening", "for": "speaker", "face": "-Y", "along_mm": -20,
         "z_mm": 6, "width_mm": 14, "height_mm": 3},
        {"type": "opening", "for": "speaker", "face": "-Y", "along_mm": 20,
         "z_mm": 6, "width_mm": 14, "height_mm": 3},
        {"type": "opening", "for": "volume up", "face": "-X", "along_mm": 30,
         "z_mm": 6, "width_mm": 10, "height_mm": 3},
        {"type": "opening", "for": "volume down", "face": "-X", "along_mm": 16,
         "z_mm": 6, "width_mm": 10, "height_mm": 3},
        {"type": "opening", "for": "microphone", "face": "-Y", "along_mm": -30,
         "z_mm": 6, "width_mm": 2, "height_mm": 2},
        {"type": "opening", "for": "side button", "face": "+X", "along_mm": 25,
         "z_mm": 6, "width_mm": 12, "height_mm": 3},
    ]}
_laid, _notes = plan_repair.repair(_PHONE_PLAN, _PHONE_SPEC)
_acts = {a["plan_step"]: a for a in _laid.get("harness_actions") or []}
check("each one-opening step naming a spec opening is handed to the harness",
      sorted(_acts) == [5, 6, 7, 8, 9, 10, 12], sorted(_acts))
check("  ...and said so in the plan, once",
      any("placed by the harness from the spec" in n for n in _notes), _notes)
check("  ...carrying the spec's PLACE, not a world point the plan guessed",
      _acts[9]["opening"]["face"] == "-X" and _acts[9]["opening"]["along"] == 30
      and _acts[9]["opening"]["level"] == 6 and _acts[9]["args"]["depth_mm"] == 1.8,
      _acts[9])
check("  ...the step text says where, in the spec's frame, and that the harness cuts it",
      "volume up opening, placed by the harness" in _laid["steps"][8]
      and "30 mm along the wall" in _laid["steps"][8]
      and plan_repair.HARNESS_PLACED in _laid["steps"][8], _laid["steps"][8])
check("two openings with one name go to their two steps in order",
      (_acts[7]["opening"]["along"], _acts[7]["opening"]["spec_index"],
       _acts[8]["opening"]["along"]) == (-20, 2, 20), (_acts[7], _acts[8]))
check("the article's own name does not count as a word to match ('iPhone 16 screen')",
      _acts[5]["opening"]["name"] == "iPhone 16 screen" and _acts[5]["args"]["body_name"] == "Case",
      _acts[5])
check("a step naming SEVERAL openings is left to the builder",
      11 not in _acts and "[face_pocket] Cut both microphone holes" in _laid["steps"][10])
# A step restating a uniquely named opening on another face was left to the
# builder, which cut it there: 20261014_202310's replan put the side button
# and the volume buttons on the sides opposite the spec's. The spec decides.
check("a step naming one opening on a face the spec does not give it is cut "
      "where the spec puts it",
      _acts[12]["opening"]["face"] == "+X" and "face +X" in _laid["steps"][11],
      (_acts.get(12), _laid["steps"][11]))
_twin = copy.deepcopy(_PHONE_PLAN)
_twin["steps"][6] = "7. [face_pocket] Cut speaker opening on face +Y: depth wall_thickness."
check("  ...but not when two spec openings share the name, and neither is on "
      "that face", 7 not in {a["plan_step"] for a in plan_repair.repair(
          _twin, _PHONE_SPEC)[0].get("harness_actions") or []})
check("the fillet and the body-making steps are untouched",
      _laid["steps"][:4] == _PHONE_PLAN["steps"][:4]
      and _laid["steps"][12] == _PHONE_PLAN["steps"][12])
_again, _n2 = plan_repair.repair(_laid, _PHONE_SPEC)
check("repairing the laid-out plan again changes nothing",
      _again == _laid and not any("placed by the harness" in n for n in _n2), _n2)
check("no spec, no layout — repair() alone is what it always was",
      plan_repair.repair(_PHONE_PLAN)[0].get("harness_actions") is None)
_bad = copy.deepcopy(_PHONE_SPEC)
_bad["features"][4].update(z_mm=84)          # the run's own frame mistake
_badlaid = plan_repair.repair(_PHONE_PLAN, _bad)[0]
check("an opening the declared part cannot hold is not handed over",
      9 not in {a["plan_step"] for a in _badlaid["harness_actions"]}
      and 10 in {a["plan_step"] for a in _badlaid["harness_actions"]})
_lip = copy.deepcopy(_PHONE_PLAN)
_lip["design_intent"]["function"].update(retainer="a 1.5 mm lip", mouth_mm=[68, 144])
_liplaid = plan_repair.repair(_lip, _PHONE_SPEC)[0]
_scr = next(a for a in _liplaid["harness_actions"] if a["plan_step"] == 5)
check("the opening on a lipped part's access face is cut at the plan's mouth_mm",
      (_scr["opening"]["w"], _scr["opening"]["h"]) == (68.0, 144.0), _scr)
_backdoor = copy.deepcopy(_PHONE_PLAN)
_backdoor["design_intent"]["function"].update(access="-Y", mouth_mm=[68, 8])
_bdacts = {a["plan_step"]: a["opening"] for a in
           plan_repair.repair(_backdoor, _PHONE_SPEC)[0]["harness_actions"]}
check("  ...never a small hole that only shares the access face with it",
      (_bdacts.get(7, {}).get("w"), _bdacts.get(7, {}).get("h")) == (14, 3),
      _bdacts.get(7))
check("  ...and only that one: a side opening keeps the spec's size",
      next(a for a in _liplaid["harness_actions"]
           if a["plan_step"] == 6)["opening"]["w"] == 12.5)
_pi = {"steps": ["1. [face_pocket] Cut USB-C opening on face -Y: depth 2."],
       "harness_actions": [{"plan_step": 9, "action": "rod", "args": {}}]}
check("never over a board case the drawing already laid out",
      plan_repair.repair(_pi, _PHONE_SPEC)[0]["harness_actions"]
      == _pi["harness_actions"])

# 20261013_181818's planner named no opening at all: "On the -X face, cut a
# rectangular opening size spk_w x spk_h, centered at (along_mm=-20,
# z_mm=5.9)". The face and the place are the spec's, so those match it.
_bypos = {
    "design_intent": {"envelope_mm": {"width": 151.6, "depth": 75.6, "height": 11.8},
                      "function": {"mode": "encloses", "access": "+Z"}},
    "parameters": [{"name": "wall", "value_mm": 2.0}],
    "steps": [
        "1. [extrude_rectangle] Outer block \u2192 solid 'CaseBlock'.",
        "2. [face_pocket] On the -X face (bottom), cut a rectangular opening size "
        "usb_w \u00d7 usb_h, centered at (along_mm=0, z_mm=5.9) as per spec.",
        "3. [face_pocket] On the -X face, cut a rectangular opening size spk_w "
        "\u00d7 spk_h, centered at (along_mm=-20, z_mm=5.9), operation `cut`.",
        "4. [face_pocket] On the -Y face (left side), cut an opening at 30, 5.9.",
        "5. [face_pocket] On the -X face, cut an opening centered at "
        "(along_mm=-7, z_mm=5.9).",
        "6. [face_pocket] On the +Z face (front), cut a rectangular opening size "
        "fc_w \u00d7 fc_h, centered at (along_mm=+50, across_mm=0)."]}
_posspec = {"dimensions_mm": {"length": 151.6, "width": 75.6, "thickness": 11.8},
            "features": [
    {"type": "opening", "for": "USB-C", "face": "-X", "along_mm": 0, "z_mm": 5.9,
     "width_mm": 12.5, "height_mm": 7},
    {"type": "opening", "for": "Speaker", "face": "-X", "along_mm": -20,
     "z_mm": 5.9, "width_mm": 6, "height_mm": 2},
    {"type": "opening", "for": "Volume Up", "face": "-Y", "along_mm": 30,
     "z_mm": 5.9, "width_mm": 2, "height_mm": 4},
    {"type": "opening", "for": "Front Camera", "face": "+Z", "along_mm": 50,
     "across_mm": 0, "width_mm": 5, "height_mm": 5}]}
_posacts = {a["plan_step"]: a["opening"]["name"] for a in
            plan_repair.repair(_bypos, _posspec)[0].get("harness_actions") or []}
check("an opening the plan names only by its face and place is matched by them",
      _posacts == {2: "USB-C", 3: "Speaker", 4: "Volume Up", 6: "Front Camera"},
      _posacts)
check("  ...and a place the spec does not have is left to the builder",
      5 not in _posacts)

# 20261013_183315: the replan copied the laid-out steps as TEXT — with the
# camera's face rewritten to "-Y (back)" — and returned no harness_actions,
# so nothing owned them and the builder cut them itself on the wrong faces.
_copied = copy.deepcopy(_laid)
_copied.pop("harness_actions")
_copied["steps"][8] = _copied["steps"][8].replace("face -X (left)", "face -Z (bottom)")
_relaid, _ = plan_repair.repair(_copied, _PHONE_SPEC)
_racts = {a["plan_step"]: a for a in _relaid.get("harness_actions") or []}
check("a replan's copied harness steps are the harness's again",
      sorted(_racts) == sorted(_acts), sorted(_racts))
check("  ...written again from the spec, not from the copy's face",
      _racts[9]["opening"]["face"] == "-X"
      and "face -X (left)" in _relaid["steps"][8], _relaid["steps"][8])
_orphan = copy.deepcopy(_copied)
_orphan["steps"][5] = _orphan["steps"][5].replace("USB-C", "lanyard loop")
_unlaid, _ = plan_repair.repair(_orphan, _PHONE_SPEC)
check("  ...and one that matches nothing in the spec loses the claim, not the step",
      6 not in {a["plan_step"] for a in _unlaid["harness_actions"]}
      and plan_repair.HARNESS_PLACED not in _unlaid["steps"][5]
      and "[face_pocket]" in _unlaid["steps"][5], _unlaid["steps"][5])

# 20261013_191526 spent two gate rounds on "+Z": "the opening for phone
# insertion; retained by the internal lip" — its access, listed as closed.
_ins = {"design_intent": {"function": {
    "mode": "encloses", "access": "+Z",
    "retainer": "internal lip 0.5 mm high x 2 mm inward (step 15)",
    "closed_by": {"-Z": "the closed floor (step 3)",
                  "+Z": "the opening for phone insertion; retained by the internal lip (step 15)",
                  "-X": "the 2 mm wall (step 3)", "+X": "the 2 mm wall (step 3)",
                  "-Y": "the 2 mm wall (step 3)", "+Y": "the 2 mm wall (step 3)"}}},
    "parameters": [], "steps": ["1. [extrude_rectangle] Block -> solid 'Case'."]}
_insfix, _insn = plan_repair.repair(_ins)
check("an access entry that describes the way in is not a closure",
      "+Z" not in _insfix["design_intent"]["function"]["closed_by"]
      and any("retainer, not a closure" in n for n in _insn), _insn)
_wallish = copy.deepcopy(_ins)
_wallish["design_intent"]["function"]["closed_by"]["+Z"] = (
    "the front wall with the opening for the screen (step 5)")
check("  ...while one that names a WALL is the gate's question, and stays",
      "+Z" in plan_repair.repair(_wallish)[0]["design_intent"]["function"]["closed_by"])

# 20261013_203643's last plan had no markers at all.
_unmarked = copy.deepcopy(_bypos)
_unmarked["steps"] = [re.sub(r"\[face_pocket\]\s*", "", st) for st in _bypos["steps"]]
_unacts = {a["plan_step"] for a in
           plan_repair.repair(_unmarked, _posspec)[0].get("harness_actions") or []}
check("an unmarked step that cuts a spec opening on a named face is the harness's too",
      _unacts == {2, 3, 4, 6}, _unacts)
check("  ...while an unmarked step that matches no spec opening is left alone",
      1 not in _unacts and 5 not in _unacts)

# 20261013_210938 marked every opening [extrude_rectangle] — "Cut on face -X
# ... centered at (Y=15, Z=5.9)" — which makes a body and cannot cut a wall.
_bodymade = copy.deepcopy(_bypos)
_bodymade["steps"] = [st.replace("[face_pocket] On the", "[extrude_rectangle] Cut on the")
                      for st in _bypos["steps"]]
_bmfix, _ = plan_repair.repair(_bodymade, _posspec)
check("a cut marked with a body-maker is the harness's, written as the cut it is",
      {a["plan_step"] for a in _bmfix.get("harness_actions") or []} == {2, 3, 4, 6}
      and "[face_pocket]" in _bmfix["steps"][1], _bmfix["steps"][1])
check("  ...while the body-maker step that cuts nothing is left as it was",
      _bmfix["steps"][0] == _bypos["steps"][0])
_nameless = {"dimensions_mm": _posspec["dimensions_mm"], "features": [
    {k: v for k, v in f.items() if k != "for"} for f in _posspec["features"]]}
_nlfix, _ = plan_repair.repair(_bypos, _nameless)
check("  ...and a spec opening with no name is written as the face's opening",
      "the -X opening, placed by the harness" in _nlfix["steps"][1], _nlfix["steps"][1])

# 20261013_212729's replan rewrote the laid-out steps with depth_mm=11.91,
# the whole case; three openings went through both walls.
_deep = copy.deepcopy(_PHONE_PLAN)
_deep["parameters"] = [{"name": "wall_xy", "value_mm": 2.1},
                       {"name": "wall_z", "value_mm": 2.0},
                       {"name": "envelope_thk", "value_mm": 12.0}]
_deep["steps"] = [st.replace("depth wall_thickness", "depth envelope_thk")
                  for st in _deep["steps"]]
_dacts = {a["plan_step"]: a["args"]["depth_mm"] for a in
          plan_repair.repair(_deep, _PHONE_SPEC)[0]["harness_actions"]}
check("a window's depth thicker than every wall becomes the wall on its face's axis",
      _dacts.get(5) == 2.0 and _dacts.get(9) == 2.1 and _dacts.get(6) == 2.1, _dacts)


raise SystemExit(report(min_checks=146))
