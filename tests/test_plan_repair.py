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


section("blocks are measured from their corner")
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


# ═══════════════════════════════════════════════════════════════════════════
section("a case's openings are not placed by the harness from the spec")
# 20261013_154755's iPhone 16 plan, trimmed: every opening as a prose step
# restating the spec's place in another frame ("centre at Z=volume_up_along,
# Y=volume_up_z on the -X face"). The harness used to cut each one itself at
# the spec's place; the planner and builder do now, and repair() leaves them be.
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
_kept, _kept_notes = plan_repair.repair(copy.deepcopy(_PHONE_PLAN), _PHONE_SPEC)
check("the spec's openings are the builder's to cut: repair() leaves every opening "
      "step as the planner wrote it, and hands none to the harness",
      _kept["steps"] == _PHONE_PLAN["steps"] and "harness_actions" not in _kept
      and not any("harness" in n for n in _kept_notes), (_kept_notes, _kept["steps"][4]))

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


raise SystemExit(report(min_checks=72))
