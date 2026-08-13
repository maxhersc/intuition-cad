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

import ast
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
    "chamfer_edges": {"body_name": "Plate", "distance_mm": 1},
    # A negative X on purpose: a coordinate is the one length that may be
    # signed, and the sample is what the render loop above actually exercises.
    "hole": {"body_name": "Plate", "center_x_mm": -15, "center_y_mm": 0,
             "dia_mm": 4.5},
    # Deliberately OFF-CENTRE and asymmetric. With (0, 0) here, a template that
    # ignored its coordinate slots and hardcoded the origin renders identically
    # to one that reads them — the mutation "pocket ignores its centre slots"
    # was MISSED for exactly that reason. A fixture that cannot distinguish the
    # bug from the fix is the vacuity this suite keeps finding.
    "cut_pocket": {"body_name": "Plate", "center_x_mm": -10, "center_y_mm": 7.5,
                   "length_mm": 40, "width_mm": 30, "depth_mm": 5},
}


def _safe_render(action_id: str) -> str:
    """The action's code, or "" plus a FAIL — never a raised exception.

    A bare `render()` at module level ABORTS the module when it raises, which
    silently stops every check below it AND reports zero failures: two mutations
    written against the slot kinds did exactly that, and only the process exit
    code gave them away. CLAUDE.md records the same trap in `test_contracts`'
    two-candidate check. Catch and report, so a broken slot kind is one visible
    FAIL with the rest of the module still running.
    """
    try:
        return fusion_actions.render(fusion_actions.get(action_id),
                                     SAMPLE[action_id])
    except fusion_actions.ActionError as exc:
        check(f"{action_id} renders with its own sample", False, str(exc)[:200])
        return ""


# ── every template must be runnable code ────────────────────────────────────

section("every template renders and survives check_script")

check("every action has a sample to render",
      set(SAMPLE) == set(fusion_actions.ids()),
      f"missing: {sorted(set(fusion_actions.ids()) - set(SAMPLE))}; "
      f"stale: {sorted(set(SAMPLE) - set(fusion_actions.ids()))}")

for action in fusion_actions.ACTIONS:
    code = _safe_render(action.id)
    if not code:
        continue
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
sweep = _safe_render("sweep_handle")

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

# ── chamfer / hole / cut_pocket, the three CLAUDE.md named as the minimum ────
# "Mandatory markers stay available, behind one condition: the catalog has to be
# able to express a whole plan first. Chamfer is the minimum; hole and cut are
# the next two by frequency." A chamfer is 32 steps in the logged record against
# 29 for a fillet, EXAMPLE_PLAN's own step 4 chamfers the base, and PROCESS_RULES
# REQUIRES a chamfer rather than a fillet on the underside of a printed part.
# None of these can be executed from here either, so what is pinned is the same
# thing sweep_handle's section pins: the template agrees with the convention the
# cheatsheet and the knowledge document, since the two disagreeing is how both
# of sweep_handle's defects got in.
# Exact names out of the tree, never substrings of the source. Two reasons, and
# both bit this section while it was being written: a comment naming the OLD
# mistake satisfies a substring test (`"200" not in hole` failed on the comment
# explaining why a fixed 200 was wrong), and a substring cannot tell
# `setToEqualDistance` from `setToEqualDistance2` — renaming the call to the
# latter left every assertion here passing.
def _attrs(code: str) -> set[str]:
    """Every attribute name appearing anywhere in *code*."""
    return {n.attr for n in ast.walk(ast.parse(code))
            if isinstance(n, ast.Attribute)} if code else set()


def _funcs(code: str) -> set[str]:
    """Every function/method name *called* in *code*, exactly."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(code)) if code else ():
        if isinstance(node, ast.Call):
            out.add(node.func.attr if isinstance(node.func, ast.Attribute)
                    else getattr(node.func, "id", ""))
    return out - {""}


def _guards_no_op(code: str) -> bool:
    """Does *code* raise when the volume did not move?

    The silent no-op is this project's most expensive shape — a script that
    "succeeded" having done nothing — so a cut that removes no material must
    raise rather than print and pass.
    """
    for node in ast.walk(ast.parse(code)) if code else ():
        if not isinstance(node, ast.If):
            continue
        names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
        if {"after", "before"} <= names and any(
                isinstance(x, ast.Raise) for x in ast.walk(node)):
            return True
    return False


chamfer = _safe_render("chamfer_edges")
hole = _safe_render("hole")
pocket = _safe_render("cut_pocket")

check("chamfer_edges uses the chamfer feature, not the fillet one",
      "chamferFeatures" in _attrs(chamfer)
      and "filletFeatures" not in _attrs(chamfer))
check("  ...sized with setToEqualDistance, the 45° case the rules ask for",
      "setToEqualDistance" in _funcs(chamfer),
      f"chamfer calls: {sorted(_funcs(chamfer))}")
check("  ...and never addConstantRadiusEdgeSet — a chamfer has no radius",
      "addConstantRadiusEdgeSet" not in _funcs(chamfer))
# PROCESS_RULES: "CHAMFER the bottom edge instead of filleting it; a bottom
# fillet prints badly, a 45 degree chamfer prints clean. Fillet the top and side
# edges freely." A default of "all" would chamfer a mug's RIM, where the same
# rules ask for a fillet, on every plan that left the slot out.
_where = fusion_actions.get("chamfer_edges").slot("where")
check("  ...and defaults to the BOTTOM edge, which is why it exists",
      _where is not None and not _where.required and _where.default == "bottom",
      f"{_where}")
check("  ...while fillet_edges still defaults to all edges",
      fusion_actions.get("fillet_edges").slot("where").default == "all")

check("hole cuts rather than joins or makes a new body",
      "CutFeatureOperation" in _attrs(hole)
      and "NewBodyFeatureOperation" not in _attrs(hole)
      and "JoinFeatureOperation" not in _attrs(hole))
check("  ...halves the diameter for addByCenterRadius",
      re.search(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)", hole)
      is not None,
      "the diameter passed straight in builds a hole twice as wide")
# The cheatsheet's own HOLE recipe cuts a fixed 200 mm from xY. That is through
# for a plate at z=0 and NOT through for a body that starts below it, and it is
# 200 mm of cut on a 10 mm part either way. Reading the span off the body makes
# it through for any size and any position.
#
# Asserted through the AST, not as a substring. `"200" not in hole` FAILED on
# this template — satisfied by the comment explaining why the fixed 200 was
# wrong, which is the same comment-vs-code trap CLAUDE.md records for the
# hardcoded PNG prefix, arriving from the other direction: there a broken
# implementation passed, here a correct one failed. Either way the source text
# is not the thing under test, so read the literals and names out of the tree.
def _names_in_call(code: str, func: str) -> set[str]:
    """Identifiers inside the arguments of `func(...)` or `.func(...)`.

    Both call shapes, because the unit helpers are BARE names (`val_mm(...)`)
    while the API is attribute calls (`.setDistanceExtent(...)`) — matching only
    attributes silently returns the empty set for a helper, which reads as "the
    name is absent" and fails a correct template.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(code)):
        if not isinstance(node, ast.Call):
            continue
        name = (node.func.attr if isinstance(node.func, ast.Attribute)
                else getattr(node.func, "id", None))
        if name == func:
            for arg in node.args:
                found |= {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
    return found


def _assigned_from(code: str, target: str) -> str:
    """The source of whatever `target` is assigned from, or "" if never set."""
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == target for t in node.targets):
            return ast.unparse(node.value)
    return ""


check("  ...reads its cut depth off the body rather than a fixed 200 mm",
      "span_mm" in _names_in_call(hole, "setDistanceExtent"),
      f"names in the extrude distance: "
      f"{sorted(_names_in_call(hole, 'setDistanceExtent'))}")
check("  ...and that span is MEASURED off the body, not assumed",
      "bb." in _assigned_from(hole, "span_mm")
      and "boundingBox" in _assigned_from(hole, "bb"),
      f"span_mm = {_assigned_from(hole, 'span_mm') or '(never assigned)'}; "
      f"bb = {_assigned_from(hole, 'bb') or '(never assigned)'}")
check("  ...and starts the cut BELOW the body, so it is through either way",
      "setByOffset" in _funcs(hole)
      and "lo_mm" in _names_in_call(hole, "setByOffset")
      and "minPoint" in _assigned_from(hole, "lo_mm"),
      f"offset args: {sorted(_names_in_call(hole, 'setByOffset'))}; "
      f"lo_mm = {_assigned_from(hole, 'lo_mm') or '(never assigned)'}")
check("  ...then proves material actually left, not just that it ran",
      _guards_no_op(hole),
      "a cut that removes nothing is the silent no-op class, not an error")

# A pocket is measured DOWN from the top face and an extrude on a standard plane
# runs UP. Extruding a negative distance is the other way to write this and is
# exactly the direction ambiguity that put three logged sweeps on the wrong
# plane, so the plane carries the depth and the extrude only ever goes up.
check("cut_pocket sets its depth with the sketch PLANE, not a negative extrude",
      "setByOffset" in _funcs(pocket) and "maxPoint" in _attrs(pocket)
      and "val_mm(-" not in pocket)
check("  ...offsetting to (top - depth), so the pocket opens at the top",
      re.search(r"setByOffset\([^)]*val_mm\(top_mm - [\d.]+\)", pocket)
      is not None,
      "offsetting anywhere else puts the pocket inside or under the part")
check("  ...cuts past the top so the surface certainly breaks",
      re.search(r"setDistanceExtent\(False, val_mm\([\d.]+ \+ 1\.0\)\)", pocket)
      is not None)
check("  ...cuts rather than adding material",
      "CutFeatureOperation" in _attrs(pocket)
      and "NewBodyFeatureOperation" not in _attrs(pocket))
check("  ...closes its rectangle through poly(), which cannot leave it open",
      "poly" in _funcs(pocket))
check("  ...reports the body count, since a pocket must not split the body",
      "bRepBodies" in _attrs(pocket) and "count" in _attrs(pocket))
check("  ...and proves material actually left", _guards_no_op(pocket))

# Both positional actions place their feature from the slot values rather than
# hardcoding a spot. Checked because a template that ignored the coordinates
# would render, pass the preflight, and quietly drill every hole in one place.
check("hole places the centre from its own slots",
      "p3d(-15.0, 0.0)" in hole, hole[hole.find("addByCenterRadius"):][:80])
check("cut_pocket centres the rectangle on its own slots",
      f"cx, cy = {float(SAMPLE['cut_pocket']['center_x_mm'])}, "
      f"{float(SAMPLE['cut_pocket']['center_y_mm'])}" in pocket,
      pocket[pocket.find("cx, cy"):][:40])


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

# A `coord` is the one length that may be signed, and it is a separate kind for
# exactly that: `mm` refuses `<= 0`, which is right for a wall thickness and
# wrong for a position. Both halves are asserted, because a coord that silently
# behaved like `mm` would reject a hole on the axis, and an `mm` that silently
# behaved like a coord would let a 0 mm wall through — the floor `_cavity_
# findings` exists to catch.
for value in (-15, 0, 0.5, 42.25):
    args = {**SAMPLE["hole"], "center_x_mm": value}
    try:
        rendered = fusion_actions.render(fusion_actions.get("hole"), args)
    except fusion_actions.ActionError as exc:
        # Reported, never raised: a raise here aborts the module and reports
        # zero failures, which is how "coord rejects 0 and negatives" hid.
        check(f"a coordinate may be {value}", False, str(exc)[:160])
        continue
    check(f"a coordinate may be {value}",
          f"p3d({float(value)}," in rendered
          and llm.check_script(rendered) is None,
          rendered[rendered.find("p3d("):][:40])

_refuses("a coordinate must still be a number", "hole",
         {**SAMPLE["hole"], "center_x_mm": "left"}, "must be a number")
_refuses("  ...and still finite", "hole",
         {**SAMPLE["hole"], "center_x_mm": float("inf")}, "finite")
_refuses("a DIAMETER beside it is still refused at zero", "hole",
         {**SAMPLE["hole"], "dia_mm": 0}, "positive")
check("the two kinds really are different",
      fusion_actions.get("hole").slot("center_x_mm").kind == "coord"
      and fusion_actions.get("hole").slot("dia_mm").kind == "mm")
# The builder has to be told a coordinate is in millimetres, or it will guess.
check("the builder view states mm for a coord slot too",
      "hole centre X from the origin mm" in fusion_actions.builder_view())

# A catalog-wide invariant rather than a check on one slot. Downgrading
# cut_pocket's `center_y_mm` from `coord` to `num` was MISSED by the per-slot
# assertions above: `num` renders identically, so nothing breaks at render
# time — it only stops the builder being told the value is in millimetres, and
# starts accepting a count where a position belongs. Every future positional
# action is covered by this without anyone remembering to add a check.
# `numlist` is legitimately plural lengths (user_parameters.values_mm), and
# builder_view prints no unit for it — so the requirement is that the builder is
# told the unit ONE way or the other: by the kind, or by the slot's own prose.
# Stated that way rather than by widening the kind set, which would let a
# `num`-typed length through on the strength of a sibling's exemption.
_UNITED = {"mm", "coord"}
for action in fusion_actions.ACTIONS:
    for slot in action.slots:
        if slot.name.endswith("_mm"):
            check(f"{action.id}.{slot.name} tells the builder it is in mm",
                  slot.kind in _UNITED or "mm" in slot.describe.lower(),
                  f"kind={slot.kind!r}, describe={slot.describe!r} — neither "
                  f"states a unit, so the builder has to guess")
        if slot.kind == "num":
            check(f"{action.id}.{slot.name} is a genuine unitless count",
                  "_mm" not in slot.name, f"kind={slot.kind!r}")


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

raise SystemExit(report(min_checks=138))
