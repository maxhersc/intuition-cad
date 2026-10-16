"""A change to a built part is changes to its recipe, applied without a model.

REWIND.md is the note. `rewind_edit.apply` takes the recipe a build left and
the plan it was built from, and three kinds of change against the numbered
entries: a number on one entry, an entry added, an entry removed. What these
tests hold it to:

  * an entry no change names comes out EXACTLY as it went in, timeline
    positions and all, because the replay rewinds to where `first` says and
    trusts everything before it;
  * the plan follows the recipe, so `plan_step` on every entry still names the
    plan step that built it after steps are inserted or removed;
  * every change it cannot apply is refused with a reason and applies nothing.
"""

import copy

from _harness import check, report, section

import plan_diff
import rewind_edit as rw

PLAN = {
    "design_intent": {"archetype": "plate"},
    "parameters": [{"name": "plate_t", "value_mm": 4, "description": "thickness"}],
    "steps": [
        "1. [user_parameters] plate_t = 4 mm.",
        "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
        "3. [hole] 'Lid' Ø3.4 at (20, 10), through plate_t.",
        "4. [chamfer_edges] 'Lid' 0.5 on the top edges, after step 3.",
    ],
}
RECIPE = [
    {"seq": 0, "plan_step": 1, "action": "user_parameters",
     "args": {"names": "plate_t", "values_mm": "4"},
     "timeline_before": 0, "params_before": []},
    {"seq": 1, "plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
              "height_mm": "plate_t"},
     "timeline_before": 1, "params_before": ["plate_t"]},
    {"seq": 2, "plan_step": 3, "action": "hole",
     "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
              "dia_mm": 3.4},
     "timeline_before": 2, "params_before": ["plate_t"]},
    {"seq": 3, "plan_step": 4, "action": "chamfer_edges",
     "args": {"body_name": "Lid", "distance_mm": 0.5},
     "timeline_before": 3, "params_before": ["plate_t"]},
]
BEFORE = copy.deepcopy((RECIPE, PLAN))

HOLE2 = {"change": "add", "after": 3, "action": "hole",
         "slots": {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": 10,
                   "dia_mm": 3.4},
         "step": "[hole] 'Lid' Ø3.4 at (-20, 10), through plate_t."}


def run(*changes, recipe=None, plan=None):
    return rw.apply(RECIPE if recipe is None else recipe,
                    PLAN if plan is None else plan, list(changes))


def same(a, b):
    return a == b


section("the agent is shown the recipe numbered, one line per entry")
view = rw.numbered(RECIPE)
check("one line per entry, numbered from 1",
      [ln.split(".")[0] for ln in view.splitlines()] == ["1", "2", "3", "4"], view)
check("  ...each says the action, its slots, and the plan step it built",
      "3. [hole] body_name=Lid, center_x_mm=20, center_y_mm=10, dia_mm=3.4  "
      "(plan step 3)" in view, view)
check("  ...and a long value is clipped, not dumped",
      "…" in rw.numbered([{"action": "extrude_outline", "plan_step": 1,
                           "args": {"outline_mm": ",".join(["1.5,2.5;"] * 40)}}]))

section("a number on one entry changes that entry and nothing else")
got = run({"change": "number", "entry": 3, "slot": "dia_mm", "to": 4})
check("the change is applied", not isinstance(got, str)
      and got.recipe[2]["args"]["dia_mm"] == 4, got)
check("  ...every other entry is exactly what it was",
      all(same(got.recipe[i], RECIPE[i]) for i in (0, 1, 3)))
check("  ...the changed entry keeps its position, step and where it was recorded",
      {k: v for k, v in got.recipe[2].items() if k != "args"}
      == {k: v for k, v in RECIPE[2].items() if k != "args"})
check("  ...the build is rewound to it, and only it is changed",
      got.first == 2 and got.changed == [2] and got.removed == [], got)
check("  ...the plan is as it was, and the result says its step still reads old",
      got.plan == PLAN and any("plan step 3 still reads" in n for n in got.notes),
      got.notes)
check("  ...one line says what changed",
      got.lines == ["entry 3 [hole] dia_mm 3.4 -> 4"], got.lines)
check("the inputs were not touched", (RECIPE, PLAN) == BEFORE)

got = run({"change": "number", "entry": 3, "slot": "dia_mm", "to": 4,
           "step": "[hole] 'Lid' Ø4 at (20, 10), through plate_t."})
check("a new plan line for the step replaces the old one, and no note is needed",
      got.plan["steps"][2] == "3. [hole] 'Lid' Ø4 at (20, 10), through plate_t."
      and got.plan["steps"][3] == PLAN["steps"][3] and got.notes == [], got.plan)

got = run({"change": "number", "entry": 2, "slot": "height_mm", "to": "plate_t + 1"})
check("a slot may be given as an expression of a parameter",
      got.recipe[1]["args"]["height_mm"] == "plate_t + 1", got.recipe[1])

section("a parameter is a number on the entry that sets it")
got = run({"change": "number", "parameter": "plate_t", "to": 6})
check("the [user_parameters] entry carries the new value",
      got.recipe[0]["args"]["values_mm"] == ["6.0"]
      and got.recipe[0]["args"]["names"] == ["plate_t"], got.recipe[0])
check("  ...so the replay starts there, and everything after it runs again",
      got.first == 0 and got.changed == [0], (got.first, got.changed))
check("  ...the plan's parameter follows",
      got.plan["parameters"][0]["value_mm"] == 6.0, got.plan["parameters"])
check("  ...the entries after it are as they were",
      all(same(got.recipe[i], RECIPE[i]) for i in (1, 2, 3)))
check("a parameter no entry sets is refused, saying where to change it instead",
      "no [user_parameters] entry sets wall_t" in
      run({"change": "number", "parameter": "wall_t", "to": 2}))

section("adding an entry inserts a plan step after the step it follows")
got = run(HOLE2)
check("the new entry sits after the one it follows",
      [e["action"] for e in got.recipe] ==
      ["user_parameters", "extrude_rectangle", "hole", "hole", "chamfer_edges"],
      [e["action"] for e in got.recipe])
check("  ...it is the first change, and the build is rewound to just before it",
      got.first == 3 and got.changed == [3], (got.first, got.changed))
check("  ...the plan has a new step 4, and the old step 4 is step 5",
      got.plan["steps"][3] == "4. " + HOLE2["step"]
      and got.plan["steps"][4].startswith("5. [chamfer_edges]"), got.plan["steps"])
check("  ...the chamfer's own entry now says it is plan step 5",
      [e["plan_step"] for e in got.recipe] == [1, 2, 3, 4, 5],
      [e["plan_step"] for e in got.recipe])
check("  ...and the step it cites moved with it (still step 3: before the insert)",
      "after step 3" in got.plan["steps"][4], got.plan["steps"][4])
check("  ...every entry the change did not make is exactly as it was",
      all(same(got.recipe[i], RECIPE[j]) for i, j in ((0, 0), (1, 1), (2, 2), (4, 3))
          if j != 3) and got.recipe[4]["action"] == "chamfer_edges"
      and {k: v for k, v in got.recipe[4].items() if k != "plan_step"}
      == {k: v for k, v in RECIPE[3].items() if k != "plan_step"})
check("  ...the new entry carries no record of where the timeline was",
      "timeline_before" not in got.recipe[3] and "seq" not in got.recipe[3])
check("  ...its slots are what the agent gave", got.recipe[3]["args"]["center_x_mm"] == -20)

got = run(dict(HOLE2, after=0, step="[hole] first"))
check("adding after entry 0 puts it first and numbers it step 1",
      got.recipe[0]["action"] == "hole" and got.recipe[0]["plan_step"] == 1
      and got.recipe[1]["plan_step"] == 2 and got.first == 0
      and got.plan["steps"][0] == "1. [hole] first", got.plan["steps"])

got = run(dict(HOLE2, after=4, step="[hole] last"))
check("adding after the last entry appends, and nothing is rewound",
      got.first == 4 and got.recipe[-1]["plan_step"] == 5
      and got.plan["steps"][-1] == "5. [hole] last", (got.first, got.plan["steps"]))

got = run(HOLE2, dict(HOLE2, step="[hole] another after the same step"))
check("two adds after the same entry keep the order they were given in",
      [e["plan_step"] for e in got.recipe] == [1, 2, 3, 4, 5, 6]
      and got.plan["steps"][4] == "5. [hole] another after the same step",
      got.plan["steps"])

two_in_a_step = copy.deepcopy(RECIPE)
two_in_a_step[2]["plan_step"] = 2          # the hole joins step 2's entries
two_in_a_step[3]["plan_step"] = 3
plan3 = dict(PLAN, steps=PLAN["steps"][:2] + [PLAN["steps"][3].replace("4.", "3.")])
got = rw.apply(two_in_a_step, plan3, [dict(HOLE2, after=2)])
check("an add after an entry mid-way through a plan step lands at that step's end",
      [e["action"] for e in got.recipe] ==
      ["user_parameters", "extrude_rectangle", "hole", "hole", "chamfer_edges"]
      and any("end of plan step 2" in n for n in got.notes), got.notes if not
      isinstance(got, str) else got)

section("removing an entry takes its plan step with it when it was the only one")
got = run({"change": "remove", "entry": 4})
check("the entry is gone, and so is its plan step",
      [e["action"] for e in got.recipe] ==
      ["user_parameters", "extrude_rectangle", "hole"]
      and len(got.plan["steps"]) == 3, got.plan["steps"])
check("  ...the build is rewound to where it was, and nothing replays after it",
      got.first == 3 and got.removed == [(3, "chamfer_edges")], (got.first, got.removed))
got = run({"change": "remove", "entry": 3})
check("removing from the middle renumbers what follows, in the recipe and the plan",
      [e["plan_step"] for e in got.recipe] == [1, 2, 3]
      and got.plan["steps"][2].startswith("3. [chamfer_edges]"), got.plan["steps"])
check("  ...the replay starts at the entry that took its place",
      got.first == 2 and got.removed == [(2, "hole")], (got.first, got.removed))
check("  ...and the unchanged entries are exactly as they were",
      same(got.recipe[0], RECIPE[0]) and same(got.recipe[1], RECIPE[1])
      and {k: v for k, v in got.recipe[2].items() if k != "plan_step"}
      == {k: v for k, v in RECIPE[3].items() if k != "plan_step"})

shared = copy.deepcopy(RECIPE)
shared[3]["plan_step"] = 3                 # chamfer is a second entry of step 3
plan_shared = dict(PLAN, steps=PLAN["steps"][:3])
got = rw.apply(shared, plan_shared, [{"change": "remove", "entry": 4}])
check("removing one of a step's two entries keeps the step, and says so",
      len(got.plan["steps"]) == 3 and any("plan step 3 still names" in n
                                          for n in got.notes), got.notes)

section("several changes at once are one change")
got = run({"change": "number", "entry": 3, "slot": "dia_mm", "to": 4},
          HOLE2, {"change": "remove", "entry": 4})
check("a number, an add and a remove together apply, and rewind to the earliest",
      not isinstance(got, str) and got.first == 2
      and [e["action"] for e in got.recipe] ==
      ["user_parameters", "extrude_rectangle", "hole", "hole"]
      and got.recipe[2]["args"]["dia_mm"] == 4 and got.removed == [(3, "chamfer_edges")],
      got)
check("  ...with the plan to match: the chamfer's step replaced by the new hole's",
      got.plan["steps"][3] == "4. " + HOLE2["step"] and len(got.plan["steps"]) == 4
      and [e["plan_step"] for e in got.recipe] == [1, 2, 3, 4], got.plan["steps"])

section("every entry of the new recipe remembers the number it was shown as")
got = run({"change": "number", "entry": 3, "slot": "dia_mm", "to": 4})
check("with no entry added or removed the numbers are the same", got.origin == [1, 2, 3, 4], got.origin)
got = run(HOLE2)
check("an added entry has no number, and what follows it keeps its own",
      got.origin == [1, 2, 3, None, 4], got.origin)
got = run({"change": "remove", "entry": 2})
check("a removed entry is gone from the list, and the rest keep theirs",
      got.origin == [1, 3, 4], got.origin)
got = run(dict(HOLE2, after=0, step="[hole] first"), {"change": "remove", "entry": 4})
check("an add first and a remove last", got.origin == [None, 1, 2, 3], got.origin)

section("the plan line for an add is optional: the harness writes one")
got = run(dict(HOLE2, step=""))
check("an add with no plan line is applied, not refused",
      not isinstance(got, str) and len(got.plan["steps"]) == 5, got)
check("  ...with a line in the plan's own form, from the action and its slots",
      got.plan["steps"][3] == "4. [hole] body_name=Lid, center_x_mm=-20, "
                              "center_y_mm=10, dia_mm=3.4", got.plan["steps"][3])
check("  ...and the result says it wrote it",
      any("wrote the plan line for the added `hole`" in n for n in got.notes), got.notes)
got = run({k: v for k, v in HOLE2.items() if k != "step"})
check("  ...the same when the key is absent altogether",
      not isinstance(got, str) and got.plan["steps"][3].startswith("4. [hole] body_name=Lid"))

section("a change that cannot be applied is refused, and says why")
refusals = [
    ("no changes", [], "at least one"),
    ("no recipe", None, "no recipe"),
    ("too many", [{"change": "remove", "entry": 1}] * 7, "replan instead"),
    ("a kind that does not exist", [{"change": "rotate", "entry": 1}], "the kinds are"),
    ("an entry that does not exist", [{"change": "remove", "entry": 9}],
     "there is no entry 9"),
    ("entry 0", [{"change": "remove", "entry": 0}], "there is no entry 0"),
    ("an entry named by a string", [{"change": "remove", "entry": "3"}],
     "not an entry number"),
    ("an action that is not in the catalog",
     [dict(HOLE2, action="teleport")], "not in the catalog"),
    ("a slot the action does not have",
     [dict(HOLE2, slots={"body_name": "Lid", "depth_furlongs": 2})], "has no slot"),
    ("an add with no slots", [dict(HOLE2, slots={})], "no `slots`"),
    ("a number on a slot the action does not have",
     [{"change": "number", "entry": 3, "slot": "radius_mm", "to": 2}], "has no slot"),
    ("a number that is not a value",
     [{"change": "number", "entry": 3, "slot": "dia_mm", "to": None}], "not a value"),
    ("a list where one number goes",
     [{"change": "number", "entry": 3, "slot": "dia_mm", "to": [1, 2]}],
     "one value, not a list"),
    ("the same slot set twice",
     [{"change": "number", "entry": 3, "slot": "dia_mm", "to": 4},
      {"change": "number", "entry": 3, "slot": "dia_mm", "to": 5}], "a second time"),
    ("an entry removed twice",
     [{"change": "remove", "entry": 3}, {"change": "remove", "entry": 3}],
     "a second time"),
    ("an entry both changed and removed",
     [{"change": "number", "entry": 3, "slot": "dia_mm", "to": 4},
      {"change": "remove", "entry": 3}], "both changed and removed"),
    ("an add after an entry another change removes",
     [{"change": "remove", "entry": 3}, HOLE2], "which another change removes"),
    ("every entry removed",
     [{"change": "remove", "entry": n} for n in (1, 2, 3, 4)], "remove every entry"),
    ("a parameter that is not a number",
     [{"change": "number", "parameter": "plate_t", "to": "thick"}], "not a number of mm"),
]
for what, changes, said in refusals:
    got = rw.apply(None if what == "no recipe" else RECIPE, PLAN, changes)
    check(f"refused on {what}, saying so", isinstance(got, str) and said in got, got)

unlabelled = copy.deepcopy(RECIPE)
unlabelled[2]["plan_step"] = None
got = rw.apply(unlabelled, PLAN, [{"change": "remove", "entry": 4}])
check("a recipe with an entry tied to no plan step is refused, not guessed at",
      isinstance(got, str) and "not tied to a plan step" in got, got)
check("a plan with no steps is refused",
      "no plan to change" in str(rw.apply(RECIPE, {"steps": []}, [HOLE2])))
check("a recipe naming a plan step the plan lacks is refused",
      "plan step the plan does not have" in str(
          rw.apply(RECIPE, dict(PLAN, steps=PLAN["steps"][:3]), [HOLE2])))
check("a refusal changed nothing", (RECIPE, PLAN) == BEFORE)

section("the plan and the recipe agree afterwards, whatever the changes")
for label, changes in {
    "an add in the middle": [HOLE2],
    "an add first": [dict(HOLE2, after=0, step="[hole] first")],
    "a remove": [{"change": "remove", "entry": 2}],
    "an add and a remove": [HOLE2, {"change": "remove", "entry": 2}],
}.items():
    got = run(*changes)
    steps = [e["plan_step"] for e in got.recipe]
    check(f"after {label}, recipe order is plan order and no step is out of range",
          steps == sorted(steps) and (not steps or max(steps) <= len(got.plan["steps"]))
          and min(steps) >= 1, (steps, got.plan["steps"]))
    check(f"  ...and every plan step is numbered in order ({label})",
          [s.split(".")[0] for s in got.plan["steps"]]
          == [str(i) for i in range(1, len(got.plan["steps"]) + 1)], got.plan["steps"])

check("plan_diff's own numbering helper agrees with what the agent was shown",
      plan_diff.numbered(PLAN).splitlines()[2].startswith("3. [hole]"))

section("an unlabelled entry takes its step from an adjacent entry of the same action")
FILLETS = [
    {"seq": 0, "action": "face_pocket", "plan_step": 17, "args": {}},
    {"seq": 1, "action": "fillet_edges", "plan_step": None, "args": {"body_name": "Base"}},
    {"seq": 2, "action": "fillet_edges", "plan_step": 18, "args": {"body_name": "Lid"}},
    {"seq": 3, "action": "fillet_edges", "plan_step": 18, "args": {"body_name": "Lid"}},
    {"seq": 4, "action": "make_component", "plan_step": 19, "args": {}},
]
keep = copy.deepcopy(FILLETS)
got, n = rw.infer_plan_steps(FILLETS)
check("the first of a run of fillets, sent without a step, takes the next one's",
      n == 1 and got[1]["plan_step"] == 18 and got[1]["plan_step_inferred"] is True, got[1])
check("  ...and it says so, and nothing else changed",
      [e for i, e in enumerate(got) if i != 1] == [e for i, e in enumerate(FILLETS) if i != 1]
      and "plan_step_inferred" not in got[2])
check("  ...the input was not touched", FILLETS == keep)
got, n = rw.infer_plan_steps([{"action": "hole", "plan_step": 3}, {"action": "hole", "plan_step": None}])
check("the last of a run takes the previous one's", n == 1 and got[1]["plan_step"] == 3, got)
got, n = rw.infer_plan_steps([{"action": "hole", "plan_step": None},
                              {"action": "hole", "plan_step": None},
                              {"action": "hole", "plan_step": 5}])
check("a run of unlabelled entries takes it from the end that has a neighbour",
      n == 2 and [e["plan_step"] for e in got] == [5, 5, 5], got)
got, n = rw.infer_plan_steps([{"action": "hole", "plan_step": 3},
                              {"action": "chamfer_edges", "plan_step": None}])
check("a different action beside it is not enough: it stays unlabelled",
      n == 0 and got[1]["plan_step"] is None and "plan_step_inferred" not in got[1], got)
got, n = rw.infer_plan_steps([{"action": "hole", "plan_step": None}])
check("an entry with no neighbour at all stays unlabelled", n == 0 and got[0]["plan_step"] is None)
got, n = rw.infer_plan_steps([{"action": "hole", "plan_step": True},
                              {"action": "hole", "plan_step": 3}])
check("True is not plan step 1", n == 1 and got[0]["plan_step"] == 3, got)
two_holes = copy.deepcopy(RECIPE)
two_holes.insert(2, dict(RECIPE[2], plan_step=None))   # a hole sent without its step
widen = [{"change": "number", "entry": 4, "slot": "dia_mm", "to": 5}]
check("the raw recipe, with a hole sent without its step, is refused",
      "not tied to a plan step" in str(rw.apply(two_holes, PLAN, widen)),
      rw.apply(two_holes, PLAN, widen))
healed, _n = rw.infer_plan_steps(two_holes)
got = rw.apply(healed, PLAN, widen)
check("  ...and the same change applies once the step is inferred from its twin",
      not isinstance(got, str) and got.recipe[3]["args"]["dia_mm"] == 5
      and [e["plan_step"] for e in got.recipe] == [1, 2, 3, 3, 4], got)

section("a split takes one centre out of a hole that cuts several")
MULTI = copy.deepcopy(RECIPE)
MULTI[2]["args"] = {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": 10, "dia_mm": 3.4,
                    "more_centers_mm": "20,10, 0,-10"}
MULTI_BEFORE = copy.deepcopy(MULTI)
split = lambda centre, **kw: {"change": "split", "entry": 3, "centre": centre,
                              "set": {"dia_mm": 5}, **kw}
got = run(split(2), recipe=MULTI)
holes = [e for e in got.recipe if e["action"] == "hole"] if not isinstance(got, str) else []
check("the picked centre becomes a hole of its own, with the new diameter and every "
      "other slot as it was",
      len(holes) == 2 and holes[1]["args"] == {"body_name": "Lid", "center_x_mm": 20.0,
                                                 "center_y_mm": 10.0, "dia_mm": 5}, holes)
check("  ...the hole left behind keeps the other centres, in order, at the old size",
      holes[0]["args"] == {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": 10,
                           "dia_mm": 3.4, "more_centers_mm": "0,-10"}, holes[0])
check("  ...both belong to the plan step the hole had, and nothing else moved",
      [e["plan_step"] for e in got.recipe] == [1, 2, 3, 3, 4]
      and [e["action"] for e in got.recipe]
      == ["user_parameters", "extrude_rectangle", "hole", "hole", "chamfer_edges"], got.recipe)
check("  ...entries before and after are exactly as they were, timeline and all",
      got.recipe[0] == MULTI[0] and got.recipe[1] == MULTI[1] and got.recipe[4] == MULTI[3])
check("  ...the replay starts at the split hole and covers both of its parts",
      got.first == 2 and got.changed == [2, 3], (got.first, got.changed))
check("  ...both are the lead's entry 3, for a failure to be reported in its numbers",
      got.origin == [1, 2, 3, 3, 4], got.origin)
check("  ...the new entry carries no recorded timeline: the replay records its own",
      "timeline_before" not in got.recipe[3] and "seq" not in got.recipe[3], got.recipe[3])
check("  ...it says what it did, and that the plan line still reads as before",
      any("centre 2 (20, 10)" in ln and "dia_mm 3.4 -> 5" in ln for ln in got.lines)
      and any("plan step 3 still reads" in n for n in got.notes), (got.lines, got.notes))
check("  ...the input was not touched", MULTI == MULTI_BEFORE)

got = run(split(1), recipe=MULTI)
check("splitting the FIRST centre makes the next one the hole's own first centre",
      got.recipe[2]["args"]["center_x_mm"] == 20.0
      and got.recipe[2]["args"]["more_centers_mm"] == "0,-10"
      and got.recipe[3]["args"]["center_x_mm"] == -20.0, got.recipe[2:4])
got = run(split(1), split(3), recipe=MULTI)
check("two centres split at once: the middle one stays, the others move out",
      [e["args"]["center_x_mm"] for e in got.recipe if e["action"] == "hole"]
      == [20.0, -20.0, 0.0], got.recipe)
two = {"change": "split", "entry": 3, "centre": 1, "set": {"dia_mm": 5}}
three = dict(two, centre=2, set={"dia_mm": 6})
four = dict(two, centre=3, set={"dia_mm": 7})
got = run(two, three, four, recipe=MULTI)
check("splitting EVERY centre leaves no hole behind: three holes, the first in its place",
      [(e["args"]["center_x_mm"], e["args"]["dia_mm"]) for e in got.recipe if e["action"] == "hole"]
      == [(-20.0, 5), (20.0, 6), (0.0, 7)]
      and got.recipe[2].get("timeline_before") == 2, got.recipe)
got = run(split(2, step="3. [hole] 'Lid' Ø3.4 at (-20, 10) and (0, -10), Ø5 at (20, 10)"),
          recipe=MULTI)
check("a `step` rewrites the plan line, as it does for a number",
      not isinstance(got, str) and "Ø5 at (20, 10)" in got.plan["steps"][2], got)
check("a split can move the new hole as well as resize it",
      run({"change": "split", "entry": 3, "centre": 2,
           "set": {"center_x_mm": 30, "dia_mm": 5}}, recipe=MULTI).recipe[3]["args"]["center_x_mm"] == 30)
check("a split and a number on another entry travel together",
      not isinstance(run(split(2), {"change": "number", "entry": 4, "slot": "distance_mm",
                                    "to": 0.3}, recipe=MULTI), str))

for name, changes, why in (
    ("an action that cuts one thing",
     [{"change": "split", "entry": 2, "centre": 1, "set": {"length_mm": 5}}], "only hole can be split"),
    ("a hole with one centre", [split(1)], "nothing to split off"),
    ("a centre it does not have", [split(4)], "from 1 to 3"),
    ("centre 0", [split(0)], "from 1 to 3"),
    ("a centre named by a string", [split("2")], "whole number"),
    ("a fractional centre", [split(1.5)], "whole number"),
    ("nothing set", [{"change": "split", "entry": 3, "centre": 2}], "changes nothing"),
    ("an empty set", [split(2, **{"set": {}})], "changes nothing"),
    ("a slot the hole does not have", [split(2, **{"set": {"depth_mm": 3}})], "no slot"),
    ("the list the split manages", [split(2, **{"set": {"more_centers_mm": "1,2"}})],
     "split itself manages"),
    ("a list as a value", [split(2, **{"set": {"dia_mm": [4, 5]}})], "not a value"),
    ("the same centre twice", [split(2), split(2)], "a second time"),
    ("an entry that does not exist", [dict(split(2), entry=9)], "no entry 9"),
    ("a split and a number on one entry",
     [split(2), {"change": "number", "entry": 3, "slot": "dia_mm", "to": 4}],
     "split and also changed"),
    ("a split and a remove of one entry", [split(2), {"change": "remove", "entry": 3}],
     "split and also changed or removed"),
):
    recipe = RECIPE if name == "a hole with one centre" else MULTI
    got = run(*changes, recipe=recipe)
    check(f"refused: {name}", isinstance(got, str) and why in got, got)
unreadable = copy.deepcopy(MULTI)
unreadable[2]["args"]["center_x_mm"] = "hole_x"
check("a centre that is not a number or a parameter is refused, not guessed",
      "cannot be read" in str(run(split(2), recipe=unreadable)))
named = copy.deepcopy(MULTI)
named[2]["args"]["center_x_mm"] = "hole_x"
param_plan = dict(PLAN, parameters=PLAN["parameters"] + [{"name": "hole_x", "value_mm": -20}])
got = rw.apply(named, param_plan, [split(2)])
check("  ...but one stated in the plan's parameters is read, and stays parametric when it stays",
      not isinstance(got, str) and got.recipe[2]["args"]["center_x_mm"] == "hole_x", got)

raise SystemExit(report(min_checks=77))
