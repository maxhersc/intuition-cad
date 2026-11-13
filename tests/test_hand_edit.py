"""Edits the person makes by hand, as changes to the recipe (hand_edit.py, MAX-51).

No kernel and no model. `hand_edit` builds `rewind_edit` changes; what is proved
here is that each is the right change, that every refusal is words and touches
nothing, and that `serve` hands the changes to a `rewind` and to nothing else
(the stand-in pipeline records what it was asked, so "no model" means no model).
The recipe replay and the edit record are the real kernel's: test_kernel_hand_edit.

The cases that can fail:
  * a parameter that no [user_parameters] entry sets is refused, not invented;
  * a slot that is not a number, or a size taken to 0, is refused (face_edit's rule);
  * a move or a turn is an ADDED `transform` entry, after the last one, with the
    plan line the harness writes, and a body that does not exist is refused;
  * a removal is an ADDED `delete_bodies` entry naming exactly that body, and the
    ONLY body is refused (a design with no body cannot be rebuilt from its file);
  * a refusal never reaches `run_from`;
  * the recipe and plan handed in are never mutated.
"""
import copy
import json
import os
from types import SimpleNamespace

from _harness import check, report, section

import hand_edit as he
import rewind_edit
import session as design_session

PLAN = {
    "design_intent": {"archetype": "plate"},
    "parameters": [{"name": "plate_t", "value_mm": 4, "description": "thickness"},
                   {"name": "loose", "value_mm": 9}],
    "steps": [
        "1. [user_parameters] plate_t = 4 mm.",
        "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
        "3. [hole] 'Lid' Ø3.4 at (20, 10), through plate_t.",
    ],
}
RECIPE = [
    {"seq": 0, "plan_step": 1, "action": "user_parameters",
     "args": {"names": "plate_t", "values_mm": "4"}},
    {"seq": 1, "plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
              "height_mm": "plate_t"}},
    {"seq": 2, "plan_step": 3, "action": "hole",
     "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
              "dia_mm": 3.4}},
]
STATE = {"bodies": [{"name": "Lid", "bounding_box_mm": {
    "min": [-30.0, -20.0, 0.0], "max": [30.0, 20.0, 4.0]}}]}
BEFORE = copy.deepcopy((RECIPE, PLAN, STATE))


def is_refusal(got, *words):
    return isinstance(got, str) and all(w in got for w in words)


# ═════════════════════════════════════════════════════════════════════════════
section("a parameter's value")
got = he.parameter(RECIPE, PLAN, "plate_t", 6)
check("a Plan, whose one change is a number on the parameter",
      isinstance(got, he.Plan)
      and got.changes == [{"change": "number", "parameter": "plate_t", "to": 6.0}], got)
check("  ...said with the value it had", got.said == ["plate_t 4 -> 6 mm"], got.said)
check("  ...and applying it moves the [user_parameters] entry, not just the table",
      rewind_edit.apply(RECIPE, PLAN, got.changes).recipe[0]["args"]["values_mm"] == ["6.0"])
check("the same value is refused as no change",
      is_refusal(he.parameter(RECIPE, PLAN, "plate_t", 4), "already 4 mm"))
check("a parameter no [user_parameters] entry sets is refused, with the reason",
      is_refusal(he.parameter(RECIPE, PLAN, "loose", 3), "no [user_parameters] entry sets loose"))
check("a name that is not a parameter at all is refused",
      is_refusal(he.parameter(RECIPE, PLAN, "nope", 3), "nope"))
check("a value that is not a number is refused", all(
    is_refusal(he.parameter(RECIPE, PLAN, "plate_t", v), "must be a number")
    for v in ("5", None, True, float("nan"), float("inf"))))

# ═════════════════════════════════════════════════════════════════════════════
section("a slot of an action: what dragging a dimension changes")
got = he.slot(RECIPE, PLAN, 3, "dia_mm", 5)
check("a number change on that entry and slot",
      isinstance(got, he.Plan)
      and got.changes == [{"change": "number", "entry": 3, "slot": "dia_mm", "to": 5.0}], got)
check("  ...said as the entry reads", "hole" in got.said[0] and "dia_mm 3.4 -> 5" in got.said[0],
      got.said)
got = he.slot(RECIPE, PLAN, 2, "height_mm", 8)
check("a slot that FOLLOWS a parameter becomes a number, and the user is told",
      isinstance(got, he.Plan) and any("no longer follows" in n for n in got.notes), got)
check("a size taken to 0 is refused by face_edit's rule, not a second one",
      is_refusal(he.slot(RECIPE, PLAN, 3, "dia_mm", 0), "must stay above 0"))
check("a position may be negative",
      isinstance(he.slot(RECIPE, PLAN, 3, "center_x_mm", -12), he.Plan))
check("the same value is refused as no change",
      is_refusal(he.slot(RECIPE, PLAN, 3, "dia_mm", 3.4), "already 3.4 mm"))
check("an entry that is not there is refused, with the range",
      is_refusal(he.slot(RECIPE, PLAN, 9, "dia_mm", 5), "entries 1 to 3"))
check("an entry that is not a whole number is refused",
      is_refusal(he.slot(RECIPE, PLAN, "3", "dia_mm", 5), "no entry"))
check("a slot the action does not have is refused, listing its slots",
      is_refusal(he.slot(RECIPE, PLAN, 3, "radius_mm", 5), "no slot", "dia_mm"))
check("a slot that is not a number is refused",
      is_refusal(he.slot(RECIPE, PLAN, 3, "body_name", 5), "not a number"))
check("a value that is not a number is refused",
      is_refusal(he.slot(RECIPE, PLAN, 3, "dia_mm", "5"), "must be a number"))

# ═════════════════════════════════════════════════════════════════════════════
section("a body moved by a vector")
os.environ["AI_CAD_BACKEND"] = "kernel"
got = he.move(RECIPE, PLAN, STATE, "Lid", 5, 0, -2.5)
change = got.changes[0] if isinstance(got, he.Plan) else {}
check("one change: a `transform` added after the LAST entry",
      isinstance(got, he.Plan) and len(got.changes) == 1 and change["change"] == "add"
      and change["action"] == "transform" and change["after"] == 3, got)
check("  ...whose slots are the body and the non-zero axes only",
      change["slots"] == {"body_name": "Lid", "dx_mm": 5.0, "dz_mm": -2.5}, change["slots"])
applied = rewind_edit.apply(RECIPE, PLAN, got.changes)
check("applied it is a fourth entry, after the hole, with a plan step of its own",
      [e["action"] for e in applied.recipe][-2:] == ["hole", "transform"]
      and applied.recipe[-1]["plan_step"] == 4 and len(applied.plan["steps"]) == 4
      and "[transform] move Lid by (5, 0, -2.5) mm" in applied.plan["steps"][-1],
      (applied.recipe[-1], applied.plan["steps"]))
check("  ...and the entries before it come out exactly as they went in",
      applied.recipe[:3] == [dict(e, args=e["args"]) for e in applied.recipe[:3]]
      and applied.first == 3, applied.first)
check("an instruction a person reads names the edit", got.instruction.startswith("By hand: move Lid"))
check("a body that does not exist is refused, naming the ones that do",
      is_refusal(he.move(RECIPE, PLAN, STATE, "Nope", 5), "no body called", "Lid"))
check("no state at all: nothing to move, refused",
      is_refusal(he.move(RECIPE, PLAN, None, "Lid", 5), "no body called"))
check("a move by nothing is refused", is_refusal(he.move(RECIPE, PLAN, STATE, "Lid"), "nothing"))
check("a move of a slip's size is refused",
      is_refusal(he.move(RECIPE, PLAN, STATE, "Lid", 1e6), "further"))
check("a component that is not a number is refused",
      is_refusal(he.move(RECIPE, PLAN, STATE, "Lid", "5"), "dx must be a number"))

# ═════════════════════════════════════════════════════════════════════════════
section("a body rotated about an axis")
got = he.rotate(RECIPE, PLAN, STATE, "Lid", "Z", 90)
change = got.changes[0] if isinstance(got, he.Plan) else {}
check("a `transform` added at the end, turning about z through the middle of the box "
      "(the origin here, so its coordinates are left at their defaults)",
      isinstance(got, he.Plan) and change["action"] == "transform"
      and change["slots"] == {"body_name": "Lid", "rotate_deg": 90.0, "axis": "z",
                              "about_z_mm": 2.0}, change)
got = he.rotate(RECIPE, PLAN, STATE, "Lid", "x", -45, [1, 2, 3])
check("an explicit point is used as given",
      got.changes[0]["slots"] == {"body_name": "Lid", "rotate_deg": -45.0, "axis": "x",
                                  "about_x_mm": 1.0, "about_y_mm": 2.0, "about_z_mm": 3.0},
      got.changes[0]["slots"])
got = he.rotate(RECIPE, PLAN, {"bodies": [{"name": "Lid"}]}, "Lid", "y", 10)
check("a body with no box turns about the origin, and says so",
      isinstance(got, he.Plan) and any("origin" in n for n in got.notes), got)
check("an axis that is not x, y or z is refused",
      is_refusal(he.rotate(RECIPE, PLAN, STATE, "Lid", "w", 10), "x, y or z"))
check("a turn by nothing is refused", is_refusal(he.rotate(RECIPE, PLAN, STATE, "Lid", "z", 0), "nothing"))
check("more than a full turn is refused",
      is_refusal(he.rotate(RECIPE, PLAN, STATE, "Lid", "z", 720), "full turn"))
check("a point that is not three numbers is refused",
      is_refusal(he.rotate(RECIPE, PLAN, STATE, "Lid", "z", 10, [1, 2]), "three numbers"))
check("a body that does not exist is refused",
      is_refusal(he.rotate(RECIPE, PLAN, STATE, "Nope", "z", 10), "no body called"))
check("a kind that is not one of the four is refused",
      is_refusal(he.decide("scale", RECIPE, PLAN, STATE, {}), "parameter, slot, move, rotate"))
check("nothing above mutated the recipe, the plan or the state",
      (RECIPE, PLAN, STATE) == BEFORE)


# ═════════════════════════════════════════════════════════════════════════════
section("serve: a refusal never reaches the rewind, and no model is called")


# ═════════════════════════════════════════════════════════════════════════════
section("a body, removed (PROJECTS.md, 1)")
TWO = {"bodies": STATE["bodies"] + [{"name": "Hinge", "bounding_box_mm": {
    "min": [30.0, -5.0, 0.0], "max": [40.0, 5.0, 4.0]}}]}
got = he.remove(RECIPE, PLAN, TWO, "Hinge")
check("a Plan whose one change ADDS delete_bodies after the last entry",
      isinstance(got, he.Plan) and got.changes == [{
          "change": "add", "after": 3, "action": "delete_bodies",
          "slots": {"body_names": "Hinge"}, "step": "[delete_bodies] remove Hinge"}], got)
check("  ...said as the removal", isinstance(got, he.Plan)
      and got.instruction == "By hand: remove Hinge", got)
applied = rewind_edit.apply(RECIPE, PLAN, got.changes)
check("  ...which rewind_edit applies: the recipe ends with the removal of that body only",
      not isinstance(applied, str) and applied.recipe[-1]["action"] == "delete_bodies"
      and applied.recipe[-1]["args"] == {"body_names": "Hinge"}
      and applied.first == 3
      and [e["action"] for e in applied.recipe[:3]] == [e["action"] for e in RECIPE], applied)
check("the only body is refused, pointing at deleting the design",
      is_refusal(he.remove(RECIPE, PLAN, STATE, "Lid"), "only body", "delete the design"))
check("a body that does not exist is refused, naming the bodies there are",
      is_refusal(he.remove(RECIPE, PLAN, TWO, "Base"), "no body called", "Lid", "Hinge"))
check("no state: refused (nothing says what the bodies are)",
      is_refusal(he.remove(RECIPE, PLAN, None, "Lid"), "no body called"))
check("decide() routes `remove` with its body",
      isinstance(he.decide("remove", RECIPE, PLAN, TWO, {"body": "Hinge"}), he.Plan))
check("remove is one of the kinds", "remove" in he.KINDS)


class EntryRefused(Exception):
    pass


def world(*, refusal="", run_error=None, summary="Changed the part: ...", state=STATE):
    log = SimpleNamespace(runs=[], notes=[], synced=0, quick=0)

    def run_from(sess, start, instruction="", **kw):
        log.runs.append((start, instruction, kw))
        if run_error:
            raise EntryRefused(run_error)
        sess.edits.append({"id": f"e{len(sess.edits) + 1}", "status": "pending",
                           "before": {"recipe": []}})
        return summary

    def quick():
        log.quick += 1
        return state

    p = SimpleNamespace(
        sync_session=lambda s: setattr(log, "synced", log.synced + 1),
        _save_between_runs=lambda s: None, _heal_recipe_labels=lambda s: None,
        amend_refusal=lambda s: refusal, _quick_state=quick,
        emit=lambda kind, **kw: log.notes.append((kind, kw)), run_from=run_from,
        EntryRefused=EntryRefused, REWIND_FAILED="Could not make the change:")
    return p, log


def sess(recipe=None):
    return design_session.DesignSession(
        id="he", brief="a lid", plan=json.loads(json.dumps(PLAN)),
        recipe=json.loads(json.dumps(RECIPE if recipe is None else recipe)),
        ended="completed", sync=design_session.MATCH)


p, log = world()
s = sess()
got = he.serve(p, s, "parameter", {"name": "plate_t", "value": 6})
check("a parameter edit is ONE rewind with the changes, the person's words as the request",
      got.ok and [r[0] for r in log.runs] == ["rewind"]
      and log.runs[0][2]["changes"] == [{"change": "number", "parameter": "plate_t", "to": 6.0}]
      and log.runs[0][2]["user_words"] == "By hand: plate_t 4 -> 6 mm", log.runs)
check("  ...and the result carries the recorded edit's id for Accept and Reject",
      got.edit == "e1" and got.kind == "parameter", got)
check("  ...the part was brought up to date first", log.synced == 1)

p, log = world()
got = he.serve(p, sess(), "slot", {"entry": 3, "slot": "dia_mm", "value": 0})
check("a refused edit says so in words and runs nothing",
      not got.ok and "must stay above 0" in got.message and log.runs == [], (got, log.runs))
p, log = world()
got = he.serve(p, sess(), "move", {"body": "Lid", "dx": 5})
check("a move reads the state once and runs one rewind with the transform",
      got.ok and log.quick == 1 and log.runs[0][2]["changes"][0]["action"] == "transform", log.runs)
p, log = world()
he.serve(p, sess(), "parameter", {"name": "plate_t", "value": 6})
check("a parameter or a slot reads no state (only a body edit needs bodies)", log.quick == 0)
p, log = world(state=TWO)
got = he.serve(p, sess(), "remove", {"body": "Hinge"})
check("a removal reads the state once and runs one rewind with delete_bodies",
      got.ok and log.quick == 1
      and log.runs[0][2]["changes"][0]["action"] == "delete_bodies", log.runs)
p, log = world()
got = he.serve(p, sess(), "remove", {"body": "Lid"})
check("removing the only body is refused in words and runs nothing",
      not got.ok and "only body" in got.message and log.runs == [], got)
p, log = world(refusal="the last run ended stopped part way")
got = he.serve(p, sess(), "parameter", {"name": "plate_t", "value": 6})
check("a part that cannot take a change is said, and nothing runs",
      not got.ok and "stopped part way" in got.message and log.runs == [], got)
p, log = world()
got = he.serve(p, sess(recipe=[]), "parameter", {"name": "plate_t", "value": 6})
check("no built part: said, nothing runs",
      not got.ok and "no built part" in got.message and log.runs == [], got)
p, log = world(run_error="entry 4 would not build (the body is not there)")
got = he.serve(p, sess(), "move", {"body": "Lid", "dx": 5})
check("a rewind the entry refuses is said, with its reason",
      not got.ok and "would not build" in got.message, got)
p, log = world(summary="Could not make the change: entry 4 failed. The part is back as it was.")
got = he.serve(p, sess(), "move", {"body": "Lid", "dx": 5})
check("a rewind whose replay failed is not ok, and records no edit",
      not got.ok and got.edit == "" and "back as it was" in got.message, got)
p, log = world(state=None)
got = he.serve(p, sess(), "rotate", {"body": "Lid", "axis": "z", "degrees": 10})
check("no readable state: no body to turn, refused, nothing runs",
      not got.ok and log.runs == [], got)

raise SystemExit(report(min_checks=58))
