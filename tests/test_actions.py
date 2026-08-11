"""The action catalog — does every template actually work, and can a slot lie?

The builder's whole reliability argument is that it stops writing Fusion API
Python and fills slots instead. That only holds if two things are true, and
this module exists to hold them:

  * **every template renders to code that survives the preflight.** A template
    is copied into every build that uses it, so a mistake in one is a mistake
    in all of them — the same reasoning `test_cheatsheet` applies to the
    snippets the builders used to copy by hand, except a template is executed
    verbatim rather than imitated, so the standard is higher.
  * **no slot value can become code.** The engine exists to take free-form
    Python away from the agent; a name spliced into a template unescaped would
    hand it straight back.

The gate half is judged the way `test_design_checks` judges everything: a plan
naming a real action must come back SILENT, because a check that blocks correct
plans is worse than no check.
"""

from _harness import check, report, section

import re

import design_checks
import fusion_actions
import llm

# One valid argument set per action. Kept complete on purpose: the loop below
# renders EVERY action, so a new action with no sample here fails loudly rather
# than being skipped — the vacuity failure this suite has hit before.
SAMPLE = {
    "user_parameters": {"names": "body_dia, wall", "values_mm": "85, 3.5"},
    "revolve_profile": {"body_name": "MugBody", "rim_dia_mm": 85,
                        "foot_dia_mm": 72, "height_mm": 95},
    "extrude_rectangle": {"body_name": "Plate", "length_mm": 100,
                          "width_mm": 100, "height_mm": 10},
    "shell_body": {"body_name": "MugBody", "wall_mm": 3.5, "open_face": "top"},
    "sweep_handle": {"body_name": "MugBody", "attach_dia_mm": 85,
                     "top_z_mm": 81, "bottom_z_mm": 20, "reach_mm": 38,
                     "section_dia_mm": 11},
    "fillet_edges": {"body_name": "MugBody", "radius_mm": 2},
}


# ── every template must be runnable code ────────────────────────────────────

section("every template renders and survives check_script")

check("every action has a sample to render",
      set(SAMPLE) == set(fusion_actions.ids()),
      f"missing: {sorted(set(fusion_actions.ids()) - set(SAMPLE))}; "
      f"stale: {sorted(set(SAMPLE) - set(fusion_actions.ids()))}")

for action in fusion_actions.ACTIONS:
    code = fusion_actions.render(action, SAMPLE[action.id])
    verdict = llm.check_script(code)
    check(f"{action.id} renders to code the preflight accepts",
          verdict is None, (verdict or "").strip()[:300])
    # The unit helpers must appear where the action takes a length: the whole
    # point of moving this into a template is that the conversion happens once,
    # in code nobody is rewriting.
    if any(s.kind == "mm" for s in action.slots):
        check(f"  {action.id} converts units through the helpers",
              any(h in code for h in ("mm(", "val_mm(", "val_deg(")),
              "a raw number in a length sink is the 10x error class")
    check(f"  {action.id} leaves no unfilled placeholder",
          "{" not in code.replace("{{", "").replace("}}", "")
          or "f\"" in code or "f'" in code)


# ── the templates must obey the geometry conventions the cheatsheet documents ─

section("a template is executed verbatim, so its conventions must be right")
# Neither of these can be run from here — that needs a live Fusion, which is
# what fusion_selftest.py is for. What CAN be checked is that the shipped
# template agrees with the convention the cheatsheet documents and the logged
# builds confirm, because the two disagreeing is how both of these got in.
# sweep_handle had never been executed once when they were found: no geometry
# build on record post-dates the catalog landing.
sweep = fusion_actions.render(fusion_actions.get("sweep_handle"),
                              SAMPLE["sweep_handle"])

# ON xZ, SKETCH-Y RUNS DOWNWARD. geometryAgent's REVOLVE recipe says so in
# capitals and every logged vessel confirms it — poly() with negative y built a
# body running z=0..97. The template used POSITIVE values, which puts the
# handle below the origin, under the body it is meant to join.
arc_pts = re.findall(r"p3d\(([^)]*)\)", sweep)
ys = [p.split(",")[1].strip() for p in arc_pts if "," in p]
check("sweep_handle sketches its path DOWNWARD on xZ, as the cheatsheet says",
      bool(ys) and all(y.startswith("-") for y in ys),
      f"sketch-Y values: {ys} — positive puts the handle below the origin")

# THE SECTION MUST SIT ON THE PATH AND ACROSS IT. The template sketched it on
# xYConstructionPlane, which is neither — the "floating hook" the cheatsheet's
# own SWEEP recipe uses setByDistanceOnPath to avoid.
check("  ...and builds the section plane from the path, not a standard plane",
      "setByDistanceOnPath" in sweep)
check("  ...so the section is not sketched on a standard plane",
      "xYConstructionPlane" not in sweep and "yZConstructionPlane" not in sweep,
      "a circle on a standard plane is not across the path — the floating hook")

# The two arithmetic properties the template exists to get right, since both
# are mistakes the record is full of when a builder does it by hand.
check("  ...halves the section diameter for addByCenterRadius",
      re.search(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)", sweep)
      is not None,
      "6 of 7 logged hand-written sweeps passed the diameter in as the radius")
check("  ...and places the middle point at the ends' mid-height",
      "/ 2.0)" in sweep and str(SAMPLE["sweep_handle"]["reach_mm"]) in sweep,
      "an asymmetric arc's furthest point is not the reach it states")


# ── slots must validate, and must never become code ─────────────────────────

section("slot validation")


def _refuses(label: str, action_id: str, args: dict, expect: str = "") -> None:
    action = fusion_actions.get(action_id)
    try:
        fusion_actions.render(action, args)
    except fusion_actions.ActionError as exc:
        check(label, expect in str(exc) if expect else True, str(exc)[:160])
    else:
        check(label, False, "rendered instead of refusing")


_refuses("a missing required slot is refused", "shell_body",
         {"body_name": "MugBody", "wall_mm": 3.5}, "missing")
_refuses("an unknown slot is refused", "shell_body",
         {**SAMPLE["shell_body"], "wobble": 1}, "no slot")
_refuses("a non-numeric length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": "thick"}, "must be a number")
_refuses("a negative length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": -3}, "positive")
_refuses("a zero length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": 0}, "positive")
_refuses("an enum outside its choices is refused", "shell_body",
         {**SAMPLE["shell_body"], "open_face": "sideways"}, "must be one of")
_refuses("a non-numeric value in a numlist is refused", "user_parameters",
         {"names": "a, b", "values_mm": "85, thick"}, "NUMBERS")
_refuses("an empty list is refused", "user_parameters",
         {"names": "", "values_mm": "85"}, "empty")
_refuses("args that are not an object are refused", "shell_body",
         [], "must be an object")

# The engine exists to take free-form Python AWAY from the agent. A name that
# closes the literal and appends a statement would hand it straight back, so
# this is the one validation that is a security property and not a nicety.
for hostile in ["Mug'; import os; os.system('x')",
                'Mug"\nroot.bRepBodies.item(0).deleteMe()',
                "Mug\\', __import__('os')"]:
    _refuses(f"a name carrying code is refused: {hostile[:22]!r}",
             "shell_body", {**SAMPLE["shell_body"], "body_name": hostile},
             "plain name")

# ...and a legitimate name with a space or a digit still works, because
# refusing those would push the builder back to free-form code.
for benign in ["MugBody", "Mug Body", "Body-2", "handle.sweep", "Body_1"]:
    code = fusion_actions.render(
        fusion_actions.get("shell_body"),
        {**SAMPLE["shell_body"], "body_name": benign})
    check(f"a legitimate name is accepted: {benign!r}",
          repr(benign) in code and llm.check_script(code) is None)

# An optional slot may be omitted; that is what `where` on fillet_edges is for.
code = fusion_actions.render(fusion_actions.get("fillet_edges"),
                             {"body_name": "MugBody", "radius_mm": 2})
check("an optional slot falls back to its default",
      "'all'" in code, code[:120])


# ── naming an action in a plan step ─────────────────────────────────────────

section("plan steps naming actions")

check("a marker is extracted",
      fusion_actions.actions_named("2. [shell_body] Shell it, wall 3.5")
      == ["shell_body"])
check("several markers are extracted in order",
      fusion_actions.actions_named("[fillet_edges] then [shell_body]")
      == ["fillet_edges", "shell_body"])
check("prose with no marker yields nothing",
      fusion_actions.actions_named("2. Shell the body, wall 3.5 mm") == [])
check("a near-miss id gets a suggestion",
      fusion_actions.suggest("shell_bodies") == ["shell_body"],
      str(fusion_actions.suggest("shell_bodies")))


# ── the gate: blocks the unbuildable, and NOTHING else ───────────────────────

section("the design gate checks the plan against the catalog")


def _codes(plan):
    return [f.code for f in design_checks._action_findings(plan)]


check("an action that does not exist is blocked",
      _codes({"steps": ["1. [carve_runes] engrave the rim"]}) == ["D9"])

blocked = design_checks._action_findings(
    {"steps": ["1. [shell_bodies] hollow it"]})
check("  ...and the finding suggests the real action",
      blocked and "[shell_body]" in blocked[0].text, blocked[0].text[:140])
check("  ...and lists what does exist",
      blocked and "[revolve_profile]" in blocked[0].text)
check("  ...and it blocks", blocked and blocked[0].blocking)

check("a real action is silent",
      _codes({"steps": ["1. [revolve_profile] Ø85 to Ø72 over 95"]}) == [])
check("every catalog action is accepted by the gate",
      all(_codes({"steps": [f"1. [{i}] do it"]}) == []
          for i in fusion_actions.ids()))

# The false-positive half, and the reason this check is scoped the way it is:
# every plan in the logged history predates the catalog. Blocking those would
# stop the system dead on its own record.
check("a plan with NO markers is not judged",
      _codes({"steps": ["1. Create parameters", "2. Shell it, wall 3.5"]}) == [])
check("a half-adopted plan still gets its named actions checked",
      _codes({"steps": ["1. Create parameters",
                        "2. [carve_runes] engrave"]}) == ["D9"])
check("the same bad action is reported once, not per step",
      _codes({"steps": ["1. [carve_runes] a", "2. [carve_runes] b"]}) == ["D9"])
check("malformed steps degrade to silence", _codes({"steps": 42}) == [])
check("a missing steps field degrades to silence", _codes({}) == [])
check("steps as one prose block is still read",
      _codes({"steps": "1. [carve_runes] engrave the rim"}) == ["D9"])

# Driven through check_plan, not just _action_findings: the wiring INTO
# check_plan is what the design gate actually calls, and a test that only
# exercises the helper passes with the call site deleted.
via_check_plan = [f for f in design_checks.check_plan(
    {"design_intent": "x", "steps": ["1. [carve_runes] engrave"]})
    if "build action" in f.text]
check("check_plan reports an unbuildable action", len(via_check_plan) == 1,
      str([f.text[:60] for f in via_check_plan]))
check("  ...and it blocks", via_check_plan and via_check_plan[0].blocking)

# check_plan as a whole must not have regressed: the example plan is the most
# copied artifact in the system and carries no markers yet.
from agents.designPlannerAgent import EXAMPLE_PLAN  # noqa: E402
example_actions = [f for f in design_checks.check_plan(EXAMPLE_PLAN)
                   if "build action" in f.text]
check("EXAMPLE_PLAN raises no action finding", example_actions == [],
      str(example_actions)[:160])


# ── the two views ───────────────────────────────────────────────────────────

section("planner and builder views")

planner = fusion_actions.planner_view()
builder = fusion_actions.builder_view()

for action in fusion_actions.ACTIONS:
    check(f"{action.id} is offered to the planner", f"[{action.id}]" in planner)
    check(f"{action.id} is offered to the builder", f"[{action.id}]" in builder)

check("the planner is told markers are mandatory",
      "square brackets" in planner)
check("the planner view carries NO slots — it decides form, not API",
      "rim_dia_mm" not in planner,
      "slot detail in the planner prompt is the bloat this project measured "
      "as a cause of runs failing to finish")
check("the builder view DOES carry slots", "rim_dia_mm" in builder)
check("the builder view states units for every mm slot",
      builder.count(" mm") >= sum(1 for a in fusion_actions.ACTIONS
                                  for s in a.slots if s.kind == "mm"))

raise SystemExit(report(min_checks=72))
