"""The catalog of build actions: what this system knows how to make.

`geometryAgent` has always been handed ~590 lines of cheatsheet and asked to
WRITE Fusion API Python. That is where runs die — 17 of the 17 logged geometry
builds died inside it — and the failures are overwhelmingly API mechanics
rather than design reasoning:

    poly(s, [(mm(87/2), 0), ...])              a 8.7 mm mug, reported success
    shellFeatures.createInput([body], False)   list where ObjectCollection wanted
    e.pointOnEdge(0.5)                         property called as a method
    f.boundingBox.minPoint.z < body.bounding…  a comparison that cannot be true

An action catalog makes those *impossible* rather than merely detectable. The
builder stops writing code and instead names an action and fills its slots; the
harness renders the template. Units, `ObjectCollection` construction, face
selection and profile closure all live in the template, once, where they can be
proved — and `fusion_selftest.py` can EXECUTE each one against real Fusion,
which is a stronger guarantee than the cheatsheet has ever had (its snippets
are only ever syntax-checked).

## Two views of the same catalog, on purpose

`designPlannerAgent` needs to know **what exists and what each action does**, so
that a plan only ever asks for things that can be built. It does not need slots
or templates — that detail would be noise in a prompt about form and
proportion. `geometryAgent` needs the full entry, because it is the one
filling it in. `planner_view()` and `builder_view()` are those two renderings.

## Naming an action in a plan is what makes the gate able to check it

A step carries a `[action_id]` marker. `design_checks.check_plan` reads them and
blocks a plan naming an action that does not exist — arithmetic, at the gate,
costing no agent call and no build step. That is far better than discovering it
mid-build: the design gate is the only review that can redesign rather than
patch. The builder's `unknown_action` bounce still exists for whatever reaches
it, but it should be rare by construction.

Steps stay STRINGS. Turning them into objects would break `_steps_text`,
`_plan_substance`, `_self_consistency_findings` and every keyword check that
reads a step's prose (D1 looks for "fillet", D4 for "shell"), for no gain — the
marker is enough to bind a step to an action, and the prose is still what the
design checks measure.

## The constraint this imposes, stated plainly

The catalog defines what the system can build. An operation with no action
cannot be planned, so seeding it thinly makes the machine reliable and narrow.
Growing it is the ordinary way this file changes, and the bounce path is how
you find out which action to write next.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class ActionError(ValueError):
    """A slot value the catalog refuses to render."""


@dataclass(frozen=True)
class Slot:
    """One value the builder must supply.

    *kind* decides both validation and how the value reaches the template:

      ``mm``    a length in millimetres, rendered through the unit helpers so a
                double conversion (the 8.7 mm mug) cannot be expressed
      ``coord`` a POSITION in millimetres — same rendering as ``mm``, but any
                sign and zero are legal. A separate kind because ``mm`` refuses
                anything ``<= 0``, which is right for a thickness and wrong for
                a coordinate: a hole at ``x=0`` is on the axis and one at
                ``x=-15`` is on the other side, and neither is a mistake. No
                action could express a position at all until this existed.
      ``deg``   an angle in degrees, same reasoning
      ``num``   a unitless count — pattern quantity, edge counts
      ``name``  an identifier for a body/sketch/parameter, rendered as a repr'd
                string so nothing the agent writes becomes code
      ``enum``  one of *choices*
      ``namelist`` comma-separated identifiers, each validated as ``name``
      ``numlist``  comma-separated numbers, each validated as a number

    The two list kinds exist because a parameter table is genuinely plural and
    the alternative — repeated slots — would put a second shape into the engine
    for one action's benefit. Each element is validated individually, so the
    list kinds are no weaker a guard than the scalar ones.
    """

    name: str
    kind: str
    describe: str
    choices: tuple[str, ...] = ()
    required: bool = True
    default: object = None


@dataclass(frozen=True)
class Action:
    id: str
    purpose: str                 #: one line, and what the PLANNER sees
    slots: tuple[Slot, ...]
    template: str
    #: Extra guidance for the planner only — when to reach for this, and what
    #: it must state in the step so the builder can fill the slots.
    planner_note: str = ""
    #: What the design should look like afterwards, for the builder to verify.
    expect: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)

    def slot(self, name: str) -> Slot | None:
        return next((s for s in self.slots if s.name == name), None)


# ── rendering ────────────────────────────────────────────────────────────────

#: Only ever a legal Python identifier. A body named by the agent is rendered
#: as a repr'd STRING, never spliced into code, so a name containing a quote or
#: a newline cannot terminate the literal and become executable — the template
#: engine must not be a way to get free-form code back in through the side door.
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_ .\-]*$")


def _render_value(slot: Slot, value: object) -> str:
    """One slot value as the Python literal the template will carry."""
    if slot.kind in ("mm", "coord", "deg", "num"):
        try:
            number = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ActionError(
                f"`{slot.name}` must be a number ({slot.describe}), got "
                f"{value!r}") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ActionError(f"`{slot.name}` must be a finite number.")
        if slot.kind == "mm" and number <= 0:
            raise ActionError(
                f"`{slot.name}` is a length in MILLIMETRES and must be "
                f"positive, got {number}.")
        # Rendered bare; the template wraps it in mm()/val_mm()/val_deg() so
        # the conversion happens exactly once, in code nobody is rewriting.
        return repr(number)

    if slot.kind == "enum":
        text = str(value)
        if text not in slot.choices:
            raise ActionError(
                f"`{slot.name}` must be one of {', '.join(slot.choices)} — got "
                f"{text!r}.")
        return repr(text)

    if slot.kind in ("namelist", "numlist"):
        items = [part.strip() for part in str(value).split(",") if part.strip()]
        if not items:
            raise ActionError(
                f"`{slot.name}` is empty ({slot.describe}) — give a "
                f"comma-separated list.")
        for item in items:
            if slot.kind == "numlist":
                try:
                    float(item)
                except ValueError:
                    raise ActionError(
                        f"`{slot.name}` must be comma-separated NUMBERS "
                        f"({slot.describe}); {item!r} is not one.") from None
            elif not _IDENTIFIER.match(item):
                raise ActionError(
                    f"`{slot.name}` must be comma-separated names "
                    f"({slot.describe}); {item!r} is not one.")
        return repr(",".join(items))

    text = str(value)
    if not _IDENTIFIER.match(text):
        raise ActionError(
            f"`{slot.name}` must be a plain name ({slot.describe}), got "
            f"{text!r}.")
    return repr(text)


def render(action: Action, args: dict) -> str:
    """The Fusion script for *action* with *args* filled in.

    Raises ActionError with a message written FOR THE BUILDER — it is handed
    straight back as the step's failure, and the builder's next move depends on
    knowing which slot was wrong and what it wanted.
    """
    if not isinstance(args, dict):
        raise ActionError(f"`args` must be an object of slot values, got "
                          f"{type(args).__name__}.")

    known = {slot.name for slot in action.slots}
    unknown = sorted(set(args) - known)
    if unknown:
        raise ActionError(
            f"`{action.id}` has no slot {', '.join(unknown)}. Its slots are: "
            + ", ".join(sorted(known)) + ".")

    values: dict[str, str] = {}
    missing: list[str] = []
    for slot in action.slots:
        if slot.name in args and args[slot.name] is not None:
            values[slot.name] = _render_value(slot, args[slot.name])
        elif slot.required:
            missing.append(f"{slot.name} ({slot.describe})")
        else:
            values[slot.name] = repr(slot.default)
    if missing:
        raise ActionError(f"`{action.id}` is missing: " + "; ".join(missing))

    try:
        return action.template.format(**values)
    except KeyError as exc:  # a template referencing a slot that is not declared
        raise ActionError(
            f"`{action.id}` template references undeclared slot {exc}. This is "
            f"a catalog bug, not yours — report it and build the step another "
            f"way.") from None


# ── the two views ────────────────────────────────────────────────────────────

def planner_view() -> str:
    """What the PLANNER is shown: what exists, and what each thing does.

    No slots and no templates. The planner is deciding form and proportion, and
    a wall of Fusion API detail in that prompt is the bloat this project has
    already measured as a cause of runs failing to finish.
    """
    lines = ["Every step you write MUST name one of these actions in square "
             "brackets, e.g. `2. [shell_body] Shell the body, wall 3.5 mm`.",
             "There is nothing else this system can build. If the part you "
             "want needs an operation that is not here, say so in "
             "design_intent rather than inventing an action name.", ""]
    for action in ACTIONS:
        lines.append(f"  [{action.id}] {action.purpose}")
        if action.planner_note:
            lines.append(f"      {action.planner_note}")
    return "\n".join(lines)


def builder_view() -> str:
    """What the BUILDER is shown: every slot it has to fill."""
    lines = []
    for action in ACTIONS:
        lines.append(f"  [{action.id}] {action.purpose}")
        for slot in action.slots:
            unit = {"mm": " mm", "coord": " mm", "deg": " degrees", "num": "",
                    "name": "", "enum": ""}.get(slot.kind, "")
            detail = slot.describe + unit
            if slot.kind == "enum":
                detail += f" — one of: {', '.join(slot.choices)}"
            if not slot.required:
                detail += f" (optional, default {slot.default!r})"
            lines.append(f"      {slot.name}: {detail}")
        if action.expect:
            lines.append(f"      AFTERWARDS: {action.expect}")
    return "\n".join(lines)


#: `[action_id]` as a plan step names it.
STEP_ACTION = re.compile(r"\[([a-z][a-z0-9_]*)\]")


def actions_named(step: str) -> list[str]:
    """Every action id a plan step names, in order."""
    return STEP_ACTION.findall(step or "")


def get(action_id: str) -> Action | None:
    return _BY_ID.get(action_id)


def ids() -> list[str]:
    return [a.id for a in ACTIONS]


def suggest(action_id: str, n: int = 1) -> list[str]:
    """Nearest real action ids, for a plan or builder naming one that is not."""
    import difflib
    return difflib.get_close_matches(action_id or "", ids(), n=n, cutoff=0.5)


# ── the catalog ──────────────────────────────────────────────────────────────
#
# Seeded from the operations the logged builds actually attempted, and no
# wider. Each template carries the fix for a failure that is in the record:
# the unit helpers are applied exactly once, `poly` closes every profile,
# `ObjectCollection.createWithArray` is used where the binding demands it, and
# faces are picked by min/max over `body.faces` rather than by a comparison
# that can never be true.

ACTIONS: tuple[Action, ...] = (
    Action(
        id="user_parameters",
        purpose="Create or update the named parameters the rest of the build "
                "refers to.",
        planner_note="Always step 1. Name every dimension the later steps use.",
        expect="the parameters appear in the state's parameter table",
        tags=("setup",),
        slots=(
            Slot("names", "namelist", "parameter names"),
            Slot("values_mm", "numlist", "values in mm, same order as names"),
        ),
        template='''\
wanted = [n.strip() for n in {names}.split(",") if n.strip()]
values = [v.strip() for v in {values_mm}.split(",") if v.strip()]
if len(wanted) != len(values):
    raise ValueError(f"{{len(wanted)}} names but {{len(values)}} values")
for name, value in zip(wanted, values):
    existing = design.userParameters.itemByName(name)
    if existing is None:
        design.userParameters.add(name, val_mm(float(value)), "mm", "")
    else:
        # ASSIGN rather than add: `param name is not valid` is what Fusion says
        # when the name is already taken, and it is 74 of 217 logged failures.
        existing.expression = f"{{value}} mm"
    print(f"{{name}} = {{value}} mm")
''',
    ),
    Action(
        id="revolve_profile",
        purpose="Revolve a tapered half-profile into a solid of revolution — "
                "the body of any vessel.",
        planner_note="State the rim diameter, the foot diameter and the "
                     "height. A straight side is rim == foot, and saying so "
                     "is how the taper survives into the build.",
        expect="one new solid body; bbox_fill below 0.785 whenever foot < rim",
        tags=("body", "vessel"),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("rim_dia_mm", "mm", "outer diameter at the top"),
            Slot("foot_dia_mm", "mm", "outer diameter at the base"),
            Slot("height_mm", "mm", "overall height"),
        ),
        template='''\
sk = root.sketches.add(root.xZConstructionPlane)
# Half-profile, rim at the top. poly() chains and CLOSES the loop — an open
# loop leaves profiles.count at 0 and the revolve dies on "Bad index parameter".
poly(sk, [(0.0, 0.0),
          ({foot_dia_mm} / 2.0, 0.0),
          ({rim_dia_mm} / 2.0, {height_mm}),
          (0.0, {height_mm})])
prof = profile_of(sk)
inp = root.features.revolveFeatures.createInput(
    prof, root.zConstructionAxis,
    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
feat = root.features.revolveFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3")
''',
    ),
    Action(
        id="extrude_rectangle",
        purpose="Extrude a rectangular footprint into a solid block.",
        planner_note="For plates, enclosures and brackets. State length, "
                     "width and thickness.",
        expect="one new solid body of exactly those outside dimensions",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("length_mm", "mm", "size along X"),
            Slot("width_mm", "mm", "size along Y"),
            Slot("height_mm", "mm", "size along Z"),
        ),
        template='''\
sk = root.sketches.add(root.xYConstructionPlane)
hx, hy = {length_mm} / 2.0, {width_mm} / 2.0
poly(sk, [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)])
prof = profile_of(sk)
inp = root.features.extrudeFeatures.createInput(
    prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm({height_mm}))
feat = root.features.extrudeFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3")
''',
    ),
    Action(
        id="shell_body",
        purpose="Hollow a solid body, removing one face so the cavity is OPEN.",
        planner_note="Every vessel needs this. State the wall thickness and "
                     "which face opens — a shell with no face removed makes a "
                     "sealed box that holds nothing and cannot be printed.",
        expect="top_opening_mm2 above 0; volume drops sharply",
        tags=("hollow", "vessel"),
        slots=(
            Slot("body_name", "name", "the body to hollow"),
            Slot("wall_mm", "mm", "wall thickness"),
            Slot("open_face", "enum", "which face to remove",
                 choices=("top", "bottom")),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
# min/max over the faces always return one, so there is no not-found branch to
# silently fall through — the shape that made one logged script "succeed"
# having done nothing at all.
key = (lambda f: f.boundingBox.maxPoint.z) if {open_face} == "top" \\
    else (lambda f: f.boundingBox.minPoint.z)
face = (max if {open_face} == "top" else min)(body.faces, key=key)
faces = adsk.core.ObjectCollection.createWithArray([face])
# createInput wants an ObjectCollection, NOT a list — a list is answered with a
# SWIG overload dump naming two C++ prototypes and not the mistake.
inp = root.features.shellFeatures.createInput(faces, False)
inp.insideThickness = val_mm({wall_mm})
root.features.shellFeatures.add(inp)
print(f"shelled {body_name} wall {wall_mm} mm, "
      f"volume now {{body.physicalProperties.volume * 1000:.1f}} mm3")
''',
    ),
    Action(
        id="sweep_handle",
        purpose="Sweep a round section along an arc to make a handle, joined "
                "to the body.",
        planner_note="State the clear span and the depth of the opening "
                     "SEPARATELY — conflating them is why a correct handle "
                     "gets reported as too small.",
        expect="still ONE body (the join worked), and genus 1 — a loop you "
               "can get fingers through",
        tags=("handle",),
        slots=(
            Slot("body_name", "name", "the body to join the handle to"),
            Slot("attach_dia_mm", "mm", "diameter of the body at the handle"),
            Slot("top_z_mm", "mm", "height of the upper attachment"),
            Slot("bottom_z_mm", "mm", "height of the lower attachment"),
            Slot("reach_mm", "mm", "how far the handle bulges outward"),
            Slot("section_dia_mm", "mm", "thickness of the handle bar"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
x0 = {attach_dia_mm} / 2.0
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a handle spanning world
# z=20..81 is sketched at y=-20..-81. Positive values here build it BELOW the
# origin, under the body it is meant to join.
path_sk = root.sketches.add(root.xZConstructionPlane)
arc = path_sk.sketchCurves.sketchArcs.addByThreePoints(
    p3d(x0, -{bottom_z_mm}),
    p3d(x0 + {reach_mm}, -({top_z_mm} + {bottom_z_mm}) / 2.0),
    p3d(x0, -{top_z_mm}))
path = root.features.createPath(arc, False)
# THE SECTION MUST SIT ON THE PATH AND ACROSS IT. A circle sketched on a
# standard plane is not on the path, and Fusion sweeps it anyway — that is the
# floating hook. Build a plane perpendicular to the path's start instead.
pin = root.constructionPlanes.createInput()
pin.setByDistanceOnPath(path, adsk.core.ValueInput.createByReal(0))
sec_sk = root.sketches.add(root.constructionPlanes.add(pin))
sec_sk.sketchCurves.sketchCircles.addByCenterRadius(
    sec_sk.modelToSketchSpace(arc.startSketchPoint.worldGeometry),
    mm({section_dia_mm} / 2.0))
inp = root.features.sweepFeatures.createInput(
    sec_sk.profiles.item(0), path,
    adsk.fusion.FeatureOperations.JoinFeatureOperation)
root.features.sweepFeatures.add(inp)
# A Join leaves NOTHING to combine. A count of 1 means it worked and the next
# step is the next step — five steps were once lost combining a body with
# itself after reading this the other way round.
print(f"bodies now {{root.bRepBodies.count}} (1 means the join worked)")
# The path is a CENTRELINE and the section is swept ROUND it, so the solid tops
# out half a section above the arc's upper end. Three logged mugs came out
# taller than their own body this way.
top_expected = {top_z_mm} + {section_dia_mm} / 2.0
bb = root.bRepBodies.itemByName({body_name}).boundingBox
print(f"handle tops out at {{bb.maxPoint.z * 10:.1f}} mm "
      f"(the arc's upper end plus half the section is {{top_expected:.1f}})")
''',
    ),
    Action(
        id="fillet_edges",
        purpose="Round the edges of a body — the finishing pass that stops a "
                "part reading as machine-made.",
        planner_note="State the radius. Every part needs a finishing step.",
        expect="a FilletFeature in the timeline with that radius",
        tags=("finish",),
        slots=(
            Slot("body_name", "name", "the body to finish"),
            Slot("radius_mm", "mm", "fillet radius"),
            Slot("where", "enum", "which edges to round",
                 choices=("all", "top", "bottom"), required=False,
                 default="all"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
zs = [e.boundingBox.minPoint.z for e in body.edges]
lo, hi = (min(zs), max(zs)) if zs else (0.0, 0.0)
picked = []
for e in body.edges:
    z = e.boundingBox.minPoint.z
    if {where} == "all" or ({where} == "top" and z >= hi - 1e-6) \\
            or ({where} == "bottom" and z <= lo + 1e-6):
        picked.append(e)
edges = adsk.core.ObjectCollection.createWithArray(picked)
inp = root.features.filletFeatures.createInput()
inp.addConstantRadiusEdgeSet(edges, val_mm({radius_mm}), True)
root.features.filletFeatures.add(inp)
print(f"filleted {{len(picked)}} edges at {radius_mm} mm")
''',
    ),
    Action(
        id="chamfer_edges",
        purpose="Cut a 45° chamfer on the edges of a body — the finishing pass "
                "a printed part's underside needs instead of a fillet.",
        planner_note="PROCESS_RULES: on an FDM part, CHAMFER the bottom edge "
                     "and fillet the top and sides — a bottom fillet needs "
                     "support, a 45° chamfer prints clean. State the distance.",
        expect="a ChamferFeature in the timeline; the base footprint shrinks "
               "slightly",
        tags=("finish",),
        slots=(
            Slot("body_name", "name", "the body to finish"),
            Slot("distance_mm", "mm", "chamfer distance (equal on both faces)"),
            # Defaulted to "bottom" rather than "all", which is the one place
            # this differs from fillet_edges and is not a preference: the reason
            # to reach for a chamfer over a fillet is the underside, and a
            # default of "all" would chamfer the rim of a mug — where
            # PROCESS_RULES asks for a fillet — on any plan that omitted it.
            Slot("where", "enum", "which edges to chamfer",
                 choices=("all", "top", "bottom"), required=False,
                 default="bottom"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
zs = [e.boundingBox.minPoint.z for e in body.edges]
lo, hi = (min(zs), max(zs)) if zs else (0.0, 0.0)
picked = []
for e in body.edges:
    z = e.boundingBox.minPoint.z
    if {where} == "all" or ({where} == "top" and z >= hi - 1e-6) \\
            or ({where} == "bottom" and z <= lo + 1e-6):
        picked.append(e)
edges = adsk.core.ObjectCollection.createWithArray(picked)
# createInput takes the edges and a tangent-chain flag, then ONE call to say
# how big it is. setToEqualDistance is the 45 degree case PROCESS_RULES asks
# for; there is no radius on a chamfer and val_mm is still the unit sink.
inp = root.features.chamferFeatures.createInput(edges, True)
inp.setToEqualDistance(val_mm({distance_mm}))
root.features.chamferFeatures.add(inp)
print(f"chamfered {{len(picked)}} edges at {distance_mm} mm")
''',
    ),
    Action(
        id="hole",
        purpose="Cut a round hole all the way through a body.",
        planner_note="State the diameter and where the centre sits, as X and Y "
                     "from the origin. For a screw, oversize the clearance by "
                     "~0.3 on a printed part (holes print undersize).",
        expect="through_holes goes up by one; the volume drops",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to drill through"),
            Slot("center_x_mm", "coord", "hole centre X from the origin"),
            Slot("center_y_mm", "coord", "hole centre Y from the origin"),
            Slot("dia_mm", "mm", "hole diameter"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
before = body.physicalProperties.volume * 1000
# Cut from a plane BELOW the body up past its top, rather than from xY by a
# fixed 200 mm. The distance is read off the body, so this is through for any
# size — and starting below the body means it is through even for a body that
# does not begin at z=0, which a cut from xY silently is not.
bb = body.boundingBox
lo_mm = bb.minPoint.z * 10.0
span_mm = (bb.maxPoint.z - bb.minPoint.z) * 10.0
pin = root.constructionPlanes.createInput()
pin.setByOffset(root.xYConstructionPlane, val_mm(lo_mm - 1.0))
sk = root.sketches.add(root.constructionPlanes.add(pin))
# HALF the diameter: addByCenterRadius takes a RADIUS, and 6 of 7 logged
# hand-written sweeps passed the diameter straight in and built it twice as
# thick. mm() converts once, here.
sk.sketchCurves.sketchCircles.addByCenterRadius(
    p3d({center_x_mm}, {center_y_mm}), mm({dia_mm} / 2.0))
ext = root.features.extrudeFeatures
inp = ext.createInput(profile_of(sk),
                      adsk.fusion.FeatureOperations.CutFeatureOperation)
inp.setDistanceExtent(False, val_mm(span_mm + 2.0))
ext.add(inp)
after = body.physicalProperties.volume * 1000
print(f"Ø{dia_mm} hole at ({center_x_mm}, {center_y_mm}); "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3")
if after >= before:
    raise ValueError(
        "the hole removed no material — its centre is outside the body, "
        "or the diameter is smaller than the tolerance")
''',
    ),
    Action(
        id="cut_pocket",
        purpose="Cut a rectangular pocket into the top of a body, to a stated "
                "depth.",
        planner_note="For a recess, a battery bay, a lid rebate. State the "
                     "pocket's length, width, depth and where its centre sits.",
        expect="the volume drops; the body is still ONE body",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to cut into"),
            Slot("center_x_mm", "coord", "pocket centre X from the origin"),
            Slot("center_y_mm", "coord", "pocket centre Y from the origin"),
            Slot("length_mm", "mm", "pocket size along X"),
            Slot("width_mm", "mm", "pocket size along Y"),
            Slot("depth_mm", "mm", "how deep, measured DOWN from the top face"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
before = body.physicalProperties.volume * 1000
# A pocket is measured DOWN from the top, and an extrude on a standard plane
# runs UP. Rather than extruding a negative distance, sketch on a plane offset
# to (top - depth) and cut upward through the top: the direction is then never
# in question, which is the mistake class this template exists to remove.
bb = body.boundingBox
top_mm = bb.maxPoint.z * 10.0
pin = root.constructionPlanes.createInput()
pin.setByOffset(root.xYConstructionPlane, val_mm(top_mm - {depth_mm}))
sk = root.sketches.add(root.constructionPlanes.add(pin))
hx, hy = {length_mm} / 2.0, {width_mm} / 2.0
cx, cy = {center_x_mm}, {center_y_mm}
poly(sk, [(cx - hx, cy - hy), (cx + hx, cy - hy),
          (cx + hx, cy + hy), (cx - hx, cy + hy)])
ext = root.features.extrudeFeatures
inp = ext.createInput(profile_of(sk),
                      adsk.fusion.FeatureOperations.CutFeatureOperation)
# Past the top by 1 mm so the cut certainly breaks the surface; the pocket's
# depth is set by where the sketch plane sits, not by this number.
inp.setDistanceExtent(False, val_mm({depth_mm} + 1.0))
ext.add(inp)
after = body.physicalProperties.volume * 1000
print(f"{length_mm}x{width_mm} pocket {depth_mm} deep; "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3")
print(f"bodies now {{root.bRepBodies.count}} (a pocket must not split the body)")
if after >= before:
    raise ValueError(
        "the pocket removed no material — its centre is outside the body, "
        "or the depth is below the top face")
''',
    ),
)

_BY_ID: dict[str, Action] = {a.id: a for a in ACTIONS}
