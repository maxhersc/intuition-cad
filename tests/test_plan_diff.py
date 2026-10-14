"""An amendment is edits applied to the plan, and nothing else moves.

20261012_231545 asked for counterbores on a finished Pi 5 case. The planner
wrote the whole plan again, four times; two of those replans moved every
coordinate, added standoffs and changed the case's height, while the prompt
said "keep everything it does not touch". `plan_diff` takes the planner's
EDITS instead and applies them itself, so the steps it was not asked to touch
cannot move. The fixture is that case's own plan, trimmed.

Half of this module is refusals. An edit that names a step that does not
exist, edits one step twice, or is really a new plan is refused with a
reason, never applied as a guess.
"""

import copy

from _harness import check, report, section

import plan_diff

PI = {
    "design_intent": {"key_move": "One [enclosure] step (step 2) makes the "
                                  "base and the lid; steps 3-8 cut the ports."},
    "parameters": [{"name": "lid_thickness", "value_mm": 3, "description":
                    "lid, sized for step 2"},
                   {"name": "wall_thickness", "value_mm": 2, "description": ""}],
    "steps": [
        "1. [user_parameters] Create user parameters wall_thickness, lid_thickness.",
        "2. [enclosure] Base and lid, closure=screws, screw=M3, lid_mm=lid_thickness.",
        "3. [face_pocket] RJ45 opening on the +X wall, through=yes.",
        "4. [face_pocket] USB-A opening on the +X wall, through=yes.",
        "5. [face_pocket] USB-A opening on the +X wall, through=yes.",
        "6. [face_pocket] USB-C opening on the -Y wall, through=yes.",
        "7. [face_pocket] micro-HDMI opening on the -Y wall, through=yes.",
        "8. [face_pocket] micro-HDMI opening on the -Y wall, through=yes.",
        "9. [face_pocket] GPIO opening in the lid (beside step 2's holes), through=yes.",
    ],
}
FROZEN = copy.deepcopy(PI)


def applied(edits, plan=PI):
    out = plan_diff.apply(plan, edits)
    if isinstance(out, str):
        print("   refused:", out)
    return out


section("an added feature at the end: nothing before it moves")
a = applied([{"op": "insert", "after": 9,
              "step": "10. [counterbore] the lid's screw heads, at step 2's holes"}])
check("the new step is step 10, numbered once (the model's own '10.' dropped)",
      a.plan["steps"][9] == "10. [counterbore] the lid's screw heads, at step 2's holes",
      a.plan["steps"][9])
check("steps 1-9 are byte-identical", a.plan["steps"][:9] == PI["steps"],
      a.plan["steps"][:9])
check("only the new step goes to the builder", a.changed() == [10], a.changed())
check("the build starts at step 10: everything before it already exists",
      a.first_touched() == 10, a.first_touched())
check("the input plan is not mutated", PI == FROZEN)
check("the user is told what changed", a.lines == [
    "added step 10: [counterbore] the lid's screw heads, at step 2's holes"], a.lines)

section("an insert before the end renumbers what follows, citations too")
a = applied([{"op": "insert", "after": 2, "step": "[counterbore] heads at step 2's holes"}])
check("the new step is 3 and the old 3-9 are 4-10",
      a.plan["steps"][2].startswith("3. [counterbore]")
      and a.plan["steps"][3] == "4. [face_pocket] RJ45 opening on the +X wall, through=yes."
      and len(a.plan["steps"]) == 10, a.plan["steps"])
check("the old step 9's text is unchanged but for its number",
      a.plan["steps"][9] == PI["steps"][8].replace("9.", "10.", 1), a.plan["steps"][9])
check("'steps 3-8' in the intent becomes 'steps 4-9', and 'step 2' stays",
      a.plan["design_intent"]["key_move"]
      == "One [enclosure] step (step 2) makes the base and the lid; steps 4-9 cut the ports.",
      a.plan["design_intent"])
check("the map says where every old step went",
      a.step_map == {1: 1, 2: 2, 3: 4, 4: 5, 5: 6, 6: 7, 7: 8, 8: 9, 9: 10}, a.step_map)
check("the build starts at the new step 3", a.first_touched() == 3)
check("every new step but 3 is unchanged from an old one",
      a.origin == [1, 2, None, 3, 4, 5, 6, 7, 8, 9], a.origin)

section("a removal needs no builder, and the build restarts where it was")
a = applied([{"op": "remove", "step": 9}])
check("nine steps become eight, and the builder has nothing to do",
      len(a.plan["steps"]) == 8 and a.changed() == [] and a.removed() == [9])
check("the build restarts at old step 9, which is now past the end",
      a.first_touched() == 9)
a = applied([{"op": "remove", "step": 4}])
check("removing step 4: the build restarts at 4, with the old 5-9 replayed as 4-8",
      a.first_touched() == 4 and a.origin == [1, 2, 3, 5, 6, 7, 8, 9]
      and a.step_map[4] is None and a.step_map[5] == 4, (a.origin, a.step_map))

section("a replaced step is the builder's; the rest replay")
a = applied([{"op": "replace", "step": 2, "with": "[enclosure] Base and lid, "
              "closure=screws, screw=M3, screw_head=counterbore, lid_mm=4."}])
check("step 2 is the new text, numbered 2",
      a.plan["steps"][1] == "2. [enclosure] Base and lid, closure=screws, screw=M3, "
                            "screw_head=counterbore, lid_mm=4.", a.plan["steps"][1])
check("...and only step 2 goes to the builder; 3-9 are unchanged",
      a.changed() == [2] and a.origin[2:] == [3, 4, 5, 6, 7, 8, 9] and a.first_touched() == 2)

section("parameters are set or added, and said")
a = applied([{"op": "parameter", "name": "lid_thickness", "value_mm": 4},
             {"op": "parameter", "name": "head_depth", "value_mm": 3,
              "description": "M3 head recess"}])
check("an existing parameter takes the new value and keeps its description",
      a.plan["parameters"][0] == {"name": "lid_thickness", "value_mm": 4.0,
                                  "description": "lid, sized for step 2"},
      a.plan["parameters"])
check("a new one is appended with its description",
      a.plan["parameters"][2] == {"name": "head_depth", "value_mm": 3.0,
                                  "description": "M3 head recess"})
check("the edits report the change and the addition",
      a.lines == ["lid_thickness 3 -> 4 mm", "added parameter head_depth = 3 mm"], a.lines)
check("...and say which parameters moved", a.parameters == {"lid_thickness": 4.0,
                                                            "head_depth": 3.0})
check("a parameter-only amendment touches no step: the caller finds the first "
      "step that reads it", a.first_touched() == 10 and a.changed() == [])
check("steps_naming finds the steps that name a parameter as a whole word",
      plan_diff.steps_naming(PI, ["lid_thickness"]) == [1, 2]
      and plan_diff.steps_naming(PI, ["lid"]) == [2, 9]
      and plan_diff.steps_naming(PI, []) == [])

section("inserts after one step keep their order; insert 0 goes first")
a = applied([{"op": "insert", "after": 9, "step": "[counterbore] A"},
             {"op": "insert", "after": 9, "step": "[counterbore] B"},
             {"op": "insert", "after": 0, "step": "[user_parameters] first"}])
check("0 goes before step 1, and the two after 9 stay A then B",
      a.plan["steps"][0] == "1. [user_parameters] first"
      and a.plan["steps"][-2:] == ["11. [counterbore] A", "12. [counterbore] B"],
      a.plan["steps"])
check("an insert at the front means the whole build is redone",
      a.first_touched() == 1)

section("refused, with a reason, never guessed at")


def refused(edits, plan=PI) -> str:
    out = plan_diff.apply(plan, edits)
    return out if isinstance(out, str) else ""


check("a step that does not exist",
      "there is no step 12" in refused([{"op": "remove", "step": 12}]))
check("an insert after a step that does not exist",
      "there is no step 10" in refused([{"op": "insert", "after": 10, "step": "x"}]))
check("a step number that is a bool, a string or a fraction",
      all(refused([{"op": "remove", "step": v}]) for v in (True, "3", 2.5)))
check("one step edited twice",
      "both change step 3" in refused([{"op": "remove", "step": 3},
                                       {"op": "replace", "step": 3, "with": "x"}]))
check("an empty insert or replacement",
      "empty step" in refused([{"op": "insert", "after": 1, "step": "  "}])
      and "remove it instead" in refused([{"op": "replace", "step": 1, "with": ""}]))
check("an op that is not one of the four",
      "the ops are" in refused([{"op": "move", "step": 3}]))
check("a parameter with no name, or a value that is not a number",
      "no usable name" in refused([{"op": "parameter", "name": "2x", "value_mm": 3}])
      and "not a number" in refused([{"op": "parameter", "name": "x", "value_mm": "3"}])
      and "not a number" in refused([{"op": "parameter", "name": "x", "value_mm": True}]))
check("more edits than an amendment is: replan",
      "replan instead" in refused([{"op": "remove", "step": n} for n in range(1, 8)]))
check("removing every step is a new design",
      "new design" in refused([{"op": "remove", "step": n} for n in range(1, 3)],
                              {"steps": ["1. a", "2. b"]}))
check("no edits at all", "at least one edit" in refused([]))
check("no plan to amend", "no plan" in refused([{"op": "remove", "step": 1}], {}))

section("the steps the harness builds itself follow their steps")
laid = dict(copy.deepcopy(PI), harness_after_step=2, harness_actions=[
    {"action": "face_pocket", "plan_step": 3, "args": {}},
    {"action": "face_pocket", "plan_step": 4, "args": {}}])
a = applied([{"op": "insert", "after": 2, "step": "[hole] a vent"},
             {"op": "remove", "step": 4}], laid)
check("a laid-out step moves with its step, and one whose step went goes too",
      a.plan["harness_actions"] == [{"action": "face_pocket", "plan_step": 4, "args": {}}]
      and a.plan["harness_after_step"] == 2, a.plan.get("harness_actions"))
a = applied([{"op": "replace", "step": 3, "with": "[face_pocket] a wider RJ45"}], laid)
check("  ...and a replaced step's laid-out action no longer describes it",
      [h["plan_step"] for h in a.plan["harness_actions"]] == [4])

section("a whole plan written when edits were asked for is compared, step by step")
# A planner that answers an amendment with a full plan is held to the same
# guarantee by comparing: what it reworded is a changed step, said as such.
via_edits = applied([{"op": "insert", "after": 2, "step": "[counterbore] heads at step 2's holes"}])
same = plan_diff.compare(PI, via_edits.plan)
check("comparing the old plan with the edited one finds exactly the edit",
      same.origin == via_edits.origin and same.step_map == via_edits.step_map
      and same.first_touched() == 3, (same.origin, same.step_map))
check("  ...a kept step whose citations were renumbered is still the same step",
      same.origin[9] == 9)
whole = copy.deepcopy(PI)
whole["steps"][3] = "4. [face_pocket] USB-A opening on the +X wall, 1 mm wider, through=yes."
whole["parameters"][0]["value_mm"] = 4
cmp = plan_diff.compare(PI, whole)
check("a reworded step is a changed step, and nothing else is",
      cmp.changed() == [4] and cmp.first_touched() == 4
      and cmp.lines[0].startswith("changed step 4:"), (cmp.changed(), cmp.lines))
check("  ...and a parameter that moved is said and reported",
      cmp.parameters == {"lid_thickness": 4.0} and "lid_thickness 3 -> 4 mm" in cmp.lines,
      cmp.lines)
drifted = copy.deepcopy(PI)
drifted["steps"] = [f"{n}. [face_pocket] something else {n}" for n in range(1, 10)]
check("a 'plan' that rewrote every step is refused: that is a replan",
      "replan instead" in str(plan_diff.compare(PI, drifted)))
check("  ...and with no plan on either side, refused",
      isinstance(plan_diff.compare(PI, {}), str))

section("steps the harness lays out do not count toward the cap, and still count as changed")
# 20261014_004308: a Pi 5 case switched to screws had ONE edit and was refused as
# "7 steps changed": the screw bosses grew the box and the six port openings on
# its outer walls (laid out by the harness from the drawing) moved with it.
OLD = {"parameters": [], "steps": [f"{n}. [face_pocket] step {n}" for n in range(1, 11)],
       "harness_actions": [{"plan_step": n, "action": "face_pocket"} for n in range(3, 10)]}
NEW = copy.deepcopy(OLD)
NEW["steps"] = [OLD["steps"][0], "2. [enclosure] now with screws"] + [
    f"{n}. [face_pocket] step {n} moved" for n in range(3, 10)] + [OLD["steps"][9]]
got = plan_diff.compare(OLD, NEW)
check("eight changed steps, seven of them the harness's, is one amendment",
      not isinstance(got, str) and got.changed() == [2, 3, 4, 5, 6, 7, 8, 9], got)
check("  ...every one is still a changed step: the build makes them again",
      got.first_touched() == 2 and len(got.changed()) == 8)
bare = {k: v for k, v in OLD.items() if k != "harness_actions"}
bare_new = {k: v for k, v in NEW.items() if k != "harness_actions"}
check("the same eight with nothing laid out by the harness are refused: that is a replan",
      "replan instead" in str(plan_diff.compare(bare, bare_new)))
mixed = copy.deepcopy(NEW)
mixed["steps"][0] = "1. [user_parameters] reworded"
mixed["steps"][9] = "10. [fillet_edges] a step the planner added a finish to"
check("a planner's own edits still count: two of its own plus the harness's is fine, "
      "seven of its own are not",
      not isinstance(plan_diff.compare(OLD, mixed), str))
many = copy.deepcopy(OLD)
many["steps"] = [f"{n}. [hole] the planner rewrote {n}" for n in range(1, 11)]
many["harness_actions"] = OLD["harness_actions"]
check("  ...rewriting the planner's own steps (1, 2, 10) plus all else is only three of its own",
      not isinstance(plan_diff.compare(OLD, many), str))
only_own = {"parameters": [], "steps": [f"{n}. [hole] own {n}" for n in range(1, 11)],
            "harness_actions": [{"plan_step": 1, "action": "hole"}]}
rewritten = copy.deepcopy(only_own)
rewritten["steps"] = [f"{n}. [hole] rewritten {n}" for n in range(1, 11)]
check("a plan with ONE harness step, every step rewritten, is still a replan",
      "replan instead" in str(plan_diff.compare(only_own, rewritten)))

raise SystemExit(report(min_checks=50))
