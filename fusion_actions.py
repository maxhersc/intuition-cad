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

The catalog defines what the system can build RELIABLY, which is not the same
as what it can build: `run_script` is still the ordinary path and the builder
writes Fusion code by hand for anything with no action. So seeding it thinly
costs reliability rather than capability. Growing it is the ordinary way this
file changes, and the bounce path is how you find out which action to write
next — `unknown_action` is for an operation this system cannot perform at all,
not merely one the catalog lacks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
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
    lines = ["Name the action in square brackets wherever one of these "
             "performs the step, e.g. `2. [shell_body] Shell the body, wall "
             "3.5 mm`.",
             # NOT "MUST", and not "there is nothing else this system can
             # build". Neither was true: `_action_findings` only checks steps
             # that already carry a marker, and the builder writes raw Fusion
             # code for anything the catalog lacks — `run_script` is the
             # ordinary path. A planner told otherwise refuses to plan
             # operations this system can in fact make.
             "Marking a step is worth doing twice over: the design gate "
             "checks the action exists before anything is built, and the "
             "builder is sent the full slot detail for the actions you name "
             "and a single line for the rest — so a marked plan spends its "
             "attention on the operation in hand rather than on a dozen it "
             "will not use.",
             "An operation that is NOT on this list can still be built — the "
             "builder writes the Fusion code itself. Do not invent an action "
             "name for it; write the step in plain prose and leave the "
             "brackets off.", ""]
    for action in ACTIONS:
        lines.append(f"  [{action.id}] {action.purpose}")
        if action.planner_note:
            lines.append(f"      {action.planner_note}")
    return "\n".join(lines)


def _slot_lines(action: Action) -> list[str]:
    """The fill-in-the-blanks detail for one action."""
    lines = []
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
    return lines


def builder_view(focus: "Iterable[str] | None" = None) -> str:
    """What the BUILDER is shown: an index, plus slots for what it will use.

    *focus* is the set of action ids this build actually needs — read off the
    plan's own `[action_id]` markers. Those get their full slot list; everything
    else gets one index line saying it exists and what it does. `None` means
    "nothing is known about what this build needs", and then EVERY action is
    rendered in full, which is what a plan carrying no markers gets.

    Two things motivate the split, and only one of them is context economy.

    The measured one: the whole catalog is 7.7% of this agent's system prompt
    against the cheatsheet's 92.3%, so at nine actions the saving here was
    real but small. It scales with the catalog, though — the detail is ~350
    characters per action, so a catalog wide enough to describe real CAD is
    thousands of characters of slots for operations this build will never call,
    resent on every one of 10-40 calls.

    The other is attention rather than tokens, and it matters more for the
    small local models this is aimed at: a builder about to shell a body is
    better served by the four slots of `shell_body` than by thirteen actions'
    worth of alternatives. The reranking literature's "lost in the middle" is
    the same effect `TIMELINE_SHOWN` and `HISTORY_FULL_STEPS` already answer.

    The index is never dropped, so an action outside the focus can still be
    named — `unknown_action` is for an operation that does not EXIST, and a
    builder that could not see an existing action would bounce a plan the
    catalog can actually build.
    """
    known = {a.id for a in ACTIONS}
    wanted = known if focus is None else {a for a in focus if a in known}
    lines = []
    for action in ACTIONS:
        lines.append(f"  [{action.id}] {action.purpose}")
        if action.id in wanted:
            lines.extend(_slot_lines(action))
    if wanted != known:
        missing = sorted(known - wanted)
        lines.append("")
        lines.append(
            "  The actions listed WITHOUT slots above are not in this plan. "
            "They exist and you may still call one if the plan turns out to "
            "need it — say so and its slots will be shown. Not listed at all "
            "means it does not exist: that is what unknown_action is for. "
            f"({', '.join(missing)})")
    return "\n".join(lines)


#: Where `builder_view()` is spliced into `geometryAgent.INSTRUCTIONS`.
#:
#: The catalog cannot be baked into that string any more: which actions get
#: their slots depends on the PLAN, and INSTRUCTIONS is built once at import.
#: So the prompt carries this token and `run_builder` substitutes the focused
#: view. An agent whose instructions do not contain it (materialsAgent) is
#: unaffected — the substitution is a no-op on a string without the marker.
CATALOG_MARK = "<<ACTION_CATALOG>>"


def focus_from_plan(plan: dict | None) -> set[str]:
    """Action ids the plan's steps actually name.

    Empty when the plan carries no markers — and the caller then asks for the
    full view, so a plan written in plain prose is no worse off than before.
    That was every plan in the record until `20260813_233134`, whose three
    plans marked every step and whose builder called `run_action` 17 times;
    the numbered prefix real plans carry (`1. [shell_body] Shell ...`) parses
    here without special handling.
    """
    found: set[str] = set()
    raw = (plan or {}).get("steps")
    steps = raw if isinstance(raw, list) else [raw] if isinstance(raw, str) else []
    for step in steps:
        if isinstance(step, str):
            found.update(actions_named(step))
    return {a for a in found if a in _BY_ID}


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
        expect="one new solid body, standing from z=0 to z=height_mm; "
               "bbox_fill below 0.785 whenever foot < rim",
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
# On xZ, sketch-Y runs DOWNWARD in the model, so the rim sits at NEGATIVE
# sketch-Y: this is what makes the body stand from z=0 (foot) up to
# z=+height_mm (rim) instead of hanging below the origin. Getting this
# backwards is invisible on a plain cylinder (both caps read the same) and
# destructive the moment a second body stacks on top of this one — see the
# REVOLVE recipe in the cheatsheet for the two-piece case.
poly(sk, [(0.0, 0.0),
          ({foot_dia_mm} / 2.0, 0.0),
          ({rim_dia_mm} / 2.0, -{height_mm}),
          (0.0, -{height_mm})])
prof = profile_of(sk)
inp = root.features.revolveFeatures.createInput(
    prof, root.zConstructionAxis,
    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
feat = root.features.revolveFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3, "
      f"z {{bb.minPoint.z*10:.1f}}..{{bb.maxPoint.z*10:.1f}} mm")
''',
    ),
    Action(
        id="revolve_curved_profile",
        purpose="Revolve a CURVED silhouette into a solid of revolution — a "
                "body whose side swells or waists instead of running straight.",
        planner_note="Reach for this whenever the side is not a straight line: "
                     "a waist that narrows to hand width and flares again, a "
                     "shoulder that swells before the neck, a belly. State the "
                     "rim and foot diameters, the height, and the BULGE — how "
                     "far the middle stands out from the straight line joining "
                     "rim to foot. Bulge is signed: positive swells outward, "
                     "NEGATIVE waists inward. A straight side is "
                     "`revolve_profile`, not a bulge of zero.",
        expect="one new solid body standing z=0..height_mm, whose volume "
               "differs from the equivalent straight frustum in the same "
               "direction as the bulge",
        tags=("body", "vessel"),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("rim_dia_mm", "mm", "outer diameter at the top"),
            Slot("foot_dia_mm", "mm", "outer diameter at the base"),
            Slot("height_mm", "mm", "overall height"),
            # `coord`, never `mm`: a waist is a NEGATIVE bulge, and kind `mm`
            # refuses anything <= 0. Half the shapes this action exists for
            # would be unexpressible under `mm`.
            Slot("bulge_mm", "coord",
                 "how far the middle stands out from the straight rim-to-foot "
                 "line; negative waists inward"),
            Slot("profile_kind", "enum",
                 "arc: one circular arc, the verified path. spline: a fitted "
                 "curve through several stations, for a softer swell",
                 choices=("arc", "spline"), required=False, default="arc"),
        ),
        template='''\
import math
kind = {profile_kind}
rim_r = {rim_dia_mm} / 2.0
foot_r = {foot_dia_mm} / 2.0
h = {height_mm}
bulge = {bulge_mm}
# A BULGE OF ~ZERO IS THREE COLLINEAR POINTS, which is a degenerate arc: Fusion
# either refuses it or silently builds the straight frustum `revolve_profile`
# already builds. Refusing here means the plan says which shape it wanted.
if abs(bulge) < 0.1:
    raise ValueError(
        f"bulge {{bulge}} mm is too small to curve anything — three collinear "
        f"points are not an arc. For a straight side use revolve_profile; to "
        f"curve this one, state a bulge of at least 0.1 mm either way")
mid_r = (rim_r + foot_r) / 2.0
if mid_r + bulge <= 0.0:
    raise ValueError(
        f"a bulge of {{bulge}} mm waists the middle to radius "
        f"{{mid_r + bulge:.2f}} mm, which crosses the axis it is revolved "
        f"about — there would be nothing left to turn")
sk = root.sketches.add(root.xZConstructionPlane)
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL. The rim therefore sits at
# NEGATIVE sketch-Y, which is what makes the body stand from z=0 (foot) up to
# z=+height_mm (rim) instead of hanging below the origin. Getting this backwards
# is invisible on a plain cylinder and destructive the moment a second body
# stacks on top — the same sign that hung every revolve_profile body for months.
lines = sk.sketchCurves.sketchLines
if kind == "arc":
    # poly() CANNOT build this: it chains straight lines only. The arc carries
    # the curve and the three closing lines return through the axis.
    sk.sketchCurves.sketchArcs.addByThreePoints(
        p3d(foot_r, 0.0), p3d(mid_r + bulge, -h / 2.0), p3d(rim_r, -h))
else:
    # A fitted spline through several stations: the deviation follows a half
    # sine, so it is 0 at both ends and `bulge` at mid-height. NOT verified
    # against real Fusion the way the arc branch is.
    pts = adsk.core.ObjectCollection.create()
    for i in range(9):
        t = i / 8.0
        r = foot_r + (rim_r - foot_r) * t + bulge * math.sin(math.pi * t)
        # A FITTED SPLINE OVERSHOOTS ITS FIT POINTS. A station at or past the
        # axis revolves into a self-intersecting solid, which Fusion may build
        # and report as a success, so refuse before drawing anything.
        if r <= 0.0:
            raise ValueError(
                f"spline station {{i}} lands at radius {{r:.2f}} mm, on or "
                f"past the axis — reduce the bulge or widen the diameters")
        pts.add(p3d(r, -h * t))
    sk.sketchCurves.sketchFittedSplines.add(pts)
lines.addByTwoPoints(p3d(rim_r, -h), p3d(0.0, -h))
lines.addByTwoPoints(p3d(0.0, -h), p3d(0.0, 0.0))
lines.addByTwoPoints(p3d(0.0, 0.0), p3d(foot_r, 0.0))
prof = profile_of(sk)
inp = root.features.revolveFeatures.createInput(
    prof, root.zConstructionAxis,
    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
feat = root.features.revolveFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
built = body.physicalProperties.volume * 1000
# The straight frustum with the SAME rim, foot and height — the shape
# revolve_profile would have built. The difference between them is exactly the
# curve, and its SIGN is the whole assertion.
frustum = math.pi * h / 3.0 * (rim_r ** 2 + rim_r * foot_r + foot_r ** 2)
delta = built - frustum
print(f"{{body.name}} volume {{built:.1f}} mm3 vs straight frustum "
      f"{{frustum:.1f}} mm3 ({{delta:+.1f}}), "
      f"z {{bb.minPoint.z*10:.1f}}..{{bb.maxPoint.z*10:.1f}} mm")
# A CURVE THAT CAME OUT STRAIGHT IS THIS ACTION'S WHOLE FAILURE, and it is
# silent: the body builds, the bounding box is right, bbox_fill lands on the
# frustum value and every downstream check passes it. Compare against the
# frustum rather than against zero, and demand the sign MATCH the bulge — an
# outward bulge that removed volume means the profile was mirrored.
if abs(delta) < 0.005 * frustum:
    raise ValueError(
        f"the silhouette came out straight: volume {{built:.1f}} mm3 is the "
        f"frustum {{frustum:.1f}} mm3 to within 0.5%. The arc collapsed to its "
        f"chord — check bulge_mm actually reached the sketch")
if (delta > 0) != (bulge > 0):
    raise ValueError(
        f"a bulge of {{bulge}} mm should have moved the volume "
        f"{{'up' if bulge > 0 else 'down'}} from the frustum, and it went the "
        f"other way ({{delta:+.1f}} mm3) — the profile is mirrored")
''',
    ),
    Action(
        id="extrude_rectangle",
        purpose="Extrude a rectangular footprint into a solid block.",
        planner_note="For plates, enclosures and brackets. State length, "
                     "width and thickness. STATE corner_r_mm too: EDGE_TREATMENT "
                     "asks for every outside vertical corner to be rounded, and "
                     "rounding the footprint here draws the curve INTO the "
                     "profile instead of leaving four tall sharp edges for a "
                     "finishing pass to find. R = 0.05-0.12 x the shorter side.",
        expect="one new solid body of exactly those outside dimensions, with "
               "rounded vertical corners when corner_r_mm is given",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("length_mm", "mm", "size along X"),
            Slot("width_mm", "mm", "size along Y"),
            Slot("height_mm", "mm", "size along Z"),
            # `coord`, not `mm`: 0 is the legal "leave the corners square"
            # value and kind `mm` refuses anything <= 0. The template rejects
            # a negative separately, so 0 stays meaningful.
            Slot("corner_r_mm", "coord", "radius of the four vertical corners, "
                                         "drawn into the sketch; 0 leaves them "
                                         "square", required=False, default=0.0),
        ),
        template='''\
hx, hy = {length_mm} / 2.0, {width_mm} / 2.0
r = {corner_r_mm}
# VALIDATE BEFORE TOUCHING FUSION. A radius that cannot fit should not leave a
# stray sketch behind for the next step to trip over, and checking first means
# the objection arrives without a bridge round-trip.
if r < 0:
    raise ValueError(f"corner_r_mm {corner_r_mm} cannot be negative")
if r >= min(hx, hy) and r > 0:
    raise ValueError(
        f"corner_r_mm {corner_r_mm} does not fit a "
        f"{length_mm}x{width_mm} rectangle: the radius must be under half "
        f"the shorter side ({{min(hx, hy):.1f}} mm), and EDGE_TREATMENT "
        f"asks for {{0.05 * min({length_mm}, {width_mm}):.1f}}-"
        f"{{0.12 * min({length_mm}, {width_mm}):.1f}} mm here")
sk = root.sketches.add(root.xYConstructionPlane)
poly(sk, [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)])
if r > 0:
    # A ROUNDED CORNER IS DRAWN, NOT ADDED AFTERWARDS. Filleting four tall
    # vertical edges in 3D means finding them again once the part has holes,
    # pockets and a shell in it; rounding the footprint here is one call per
    # corner against geometry nothing has touched yet, and the extrude carries
    # the curve up the whole height for free.
    # addFillet takes the radius as a RAW FLOAT IN INTERNAL CENTIMETRES, like
    # createByReal and unlike val_mm — mm() is the conversion, and passing the
    # millimetre figure straight in builds a corner ten times too big.
    arcs = sk.sketchCurves.sketchArcs
    # Re-read the line collection each time: addFillet TRIMS the two lines it
    # joins, so a list captured up front goes stale after the first corner.
    for _ in range(4):
        lines = [ln for ln in sk.sketchCurves.sketchLines]
        joined = False
        for i in range(len(lines)):
            a, b = lines[i], lines[(i + 1) % len(lines)]
            pa, pb = a.endSketchPoint, b.startSketchPoint
            if pa.geometry.distanceTo(pb.geometry) > 1e-6:
                continue
            try:
                arcs.addFillet(a, pa.geometry, b, pb.geometry, mm(r))
                joined = True
                break
            except Exception:
                continue
        if not joined:
            break
    if arcs.count != 4:
        raise ValueError(
            f"rounding the footprint produced {{arcs.count}} arcs, not 4 — "
            f"the corners are not all rounded. Reduce corner_r_mm (currently "
            f"{corner_r_mm}) or leave it at 0 and finish the edges in 3D")
prof = profile_of(sk)
inp = root.features.extrudeFeatures.createInput(
    prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm({height_mm}))
feat = root.features.extrudeFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3, "
      f"{{(bb.maxPoint.x - bb.minPoint.x) * 10:.1f}} x "
      f"{{(bb.maxPoint.y - bb.minPoint.y) * 10:.1f}} mm footprint, "
      f"corner R{corner_r_mm}")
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
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
# THE FACE IS CHOSEN BY WHICH WAY IT LOOKS, NEVER BY HOW HIGH ITS BOX REACHES.
# On a revolved body the lateral CYLINDER face and the top cap share a
# maxPoint.z, so `max(body.faces, key=maxPoint.z)` returns whichever Fusion
# happens to iterate first — the side. Measured on Fusion 2704.1.36 against a
# Ø90 x 100 cylinder: it picked the Cylinder, and shelling that split the mug
# into TWO 25446.9 mm3 discs while printing a cheerful success line.
up = 1.0 if {open_face} == "top" else -1.0
flat = [f for f in body.faces
        if isinstance(f.geometry, adsk.core.Plane)
        and f.geometry.normal.z * up > 0.0]
# A filter can come back empty where min/max cannot, so this says so rather
# than falling through to a face that points the wrong way.
if not flat:
    raise ValueError(
        f"{body_name} has no flat {open_face} face to remove — it cannot be "
        f"opened that way. Give it a flat cap first, or open the other end")
face = (max(flat, key=lambda f: f.boundingBox.maxPoint.z) if {open_face} == "top"
        else min(flat, key=lambda f: f.boundingBox.minPoint.z))
faces = adsk.core.ObjectCollection.createWithArray([face])
# createInput wants an ObjectCollection, NOT a list — a list is answered with a
# SWIG overload dump naming two C++ prototypes and not the mistake.
inp = root.features.shellFeatures.createInput(faces, False)
inp.insideThickness = val_mm({wall_mm})
root.features.shellFeatures.add(inp)
after = body.physicalProperties.volume * 1000
print(f"shelled {body_name} wall {wall_mm} mm, "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3")
# A shell that hollowed nothing, or that fell apart into loose pieces, must
# RAISE. One logged run shelled the same body 13 times, was told "success" and
# an identical volume every time, and spent its whole 40-step budget on it.
if after >= before:
    raise ValueError(
        "the shell removed no material — nothing was hollowed, and a sealed "
        "body holds nothing and cannot be printed")
if root.bRepBodies.count > bodies_before:
    raise ValueError(
        f"the shell split {body_name} into "
        f"{{root.bRepBodies.count - bodies_before + 1}} pieces — the face it "
        f"removed was a side, not a cap")
''',
    ),
    Action(
        id="sweep_handle",
        purpose="Sweep a round section along an arc to make a handle, joined "
                "to the body.",
        planner_note="State the clear span and the depth of the opening "
                     "SEPARATELY — conflating them is why a correct handle "
                     "gets reported as too small.",
        expect="still ONE body (the join worked), genus 1 — a loop you can get "
               "fingers through — and NOTHING added inside the cavity",
        tags=("handle",),
        slots=(
            Slot("body_name", "name", "the body to join the handle to"),
            Slot("attach_dia_mm", "mm",
                 "OUTER diameter of the body where the handle lands"),
            Slot("wall_mm", "mm",
                 "wall thickness there — the handle's ends are buried in this "
                 "and must not break through into the cavity. For a SOLID "
                 "body pass its radius"),
            Slot("top_z_mm", "mm", "height of the upper attachment"),
            Slot("bottom_z_mm", "mm", "height of the lower attachment"),
            Slot("clear_depth_mm", "mm",
                 "the finger GAP between the body and the inside of the "
                 "handle (HUMAN_FACTORS: >= 25 for fingers, >= 35 for a whole "
                 "hand). NOT the bulge to the bar's centreline"),
            Slot("section_dia_mm", "mm", "thickness of the handle bar"),
        ),
        template='''\
import math
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
x0 = {attach_dia_mm} / 2.0
span = {top_z_mm} - {bottom_z_mm}
if span <= 0:
    raise ValueError(
        f"top_z_mm {top_z_mm} must be above bottom_z_mm {bottom_z_mm}")
_r = {section_dia_mm} / 2.0
# THE SLOT IS THE OPENING, NOT THE BULGE. The path is a CENTRELINE, so the gap a
# finger goes through is the bulge MINUS half the section. Asking for the bulge
# made the builder do that sum, and an observed run got it wrong in the
# expensive direction: for a plan asking a 35 mm opening it derived
# "(arc radius - mug radius) + handle radius = 12" and built a 12 mm bulge on a
# 12 mm bar — a 6 mm opening, which no finger fits. The sum lives here now.
reach = {clear_depth_mm} + _r
# THE ENDS MUST BE BURIED IN THE WALL, AND MUST STAY INSIDE IT. Parked on the
# surface, the tube ends on a cap plane through the surface and meets the body
# along a single tangent line: Fusion joins nothing, the step reports success,
# and the handle hangs off the mug — an observed run's own edge-count script
# printed "Handle edges: 0". So the ends are sunk in. But the depth was
# `section_dia_mm / 2`, which is a fact about the BAR and none about the wall it
# has to fit inside, and on a mug it is always the larger: half a Ø12 bar is
# 6 mm and a mug wall is 3-4. Every handle this action ever built therefore
# ended up INSIDE the cavity. Measured on run 20260821_010418 (Ø85 body, wall 4,
# Ø12 bar): the end plane landed at r=36.5 against an inner wall at 38.5, and
# the cap disc reached 5 mm into the mug. Two lumps in the drinking cavity, and
# the step printed three cheerful lines. The depth is set by the WALL now.
embed = min(_r, {wall_mm} / 2.0)
# AND THE CAP IS A DISC, NOT A POINT. It sits perpendicular to the path's
# tangent, so unless that tangent is square to the wall the disc is tilted and
# its lower edge digs deeper than `embed`. For a three-point arc of sagitta s
# and half-chord h the circle is R = (s*s + h*h) / (2*s), and the identity
# h*h + (R-s)*(R-s) == R*R makes the tangent (h, -(R-s))/R — so the tilt is
# |R-s|/R and the deepest the handle reaches into the wall is:
_sag = reach + embed
_half = span / 2.0
_R = (_sag * _sag + _half * _half) / (2.0 * _sag)
_tilt = abs(_R - _sag) / _R          # sin of the angle cap-to-wall
# Measured at y=0, which is both the strictest slice and the right one: the
# disc's deepest point lies on the tilt axis, which is in the sketch plane. Off
# to either side the cylinder curves away from the disc AND from the cavity by
# nearly the same amount, so the wall band there is no thinner.
_pen = embed + _r * _tilt
_theta = 2.0 * math.asin(min(1.0, _half / _R))
if _sag > _R:                        # sagitta past the radius is a MAJOR arc
    _theta = 2.0 * math.pi - _theta
# THE TILT IS ZERO AT A SEMICIRCLE, WHICH IS THE OPPOSITE OF WHAT THIS ACTION
# USED TO SAY. It refused `reach > span/2` on the grounds that past 180 deg "the
# tangent at each end points back OUTWARD, away from the body". That is false:
# the tangent's outward component is h/R, which is positive for EVERY arc. s == h
# is where R == s and the tilt vanishes — the cap meets the wall dead square —
# and the tilt grows as the arc departs from a semicircle in EITHER direction.
# The old guard therefore forbade the good side and left the bad side wide open:
# it rejected a 210 deg two-finger handle (tilt 0.26) while accepting a 67 deg
# stub (tilt 0.84). Worse, it could not be satisfied at all by a correct mug —
# HUMAN_FACTORS wants a >= 25 mm opening over a >= 45 mm span, which is always
# past a semicircle once half a section is added, so the only way out it offered
# was a handle no finger fits. What is checked now is the thing that matters.
if _pen >= {wall_mm}:
    raise ValueError(
        f"the handle's ends would reach {{_pen:.2f}} mm into a {wall_mm} mm "
        f"wall, so they break through into the cavity and the mug gets two "
        f"lumps inside it. The arc is {{math.degrees(_theta):.0f}} deg and its "
        f"end caps are tilted {{_tilt:.2f}} off the wall. Squarest fix, and it "
        f"keeps the opening: "
        f"widen the span to about {{2.0 * _sag:.1f}} mm (set top_z_mm - "
        f"bottom_z_mm to that), which makes the arc a semicircle and the tilt "
        f"nearly zero. Otherwise thin section_dia_mm, or attach where the wall "
        f"is thicker")
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a handle spanning world
# z=20..81 is sketched at y=-20..-81. Positive values here build it BELOW the
# origin, under the body it is meant to join.
path_sk = root.sketches.add(root.xZConstructionPlane)
arc = path_sk.sketchCurves.sketchArcs.addByThreePoints(
    p3d(x0 - embed, -{bottom_z_mm}),
    p3d(x0 + reach, -({top_z_mm} + {bottom_z_mm}) / 2.0),
    p3d(x0 - embed, -{top_z_mm}))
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
before_vol = body.physicalProperties.volume * 1000
before_bodies = root.bRepBodies.count
root.features.sweepFeatures.add(inp)
# A Join leaves NOTHING to combine. A count of 1 means it worked and the next
# step is the next step — five steps were once lost combining a body with
# itself after reading this the other way round.
after_bodies = root.bRepBodies.count
print(f"bodies now {{after_bodies}} (1 means the join worked)")
if after_bodies != before_bodies:
    raise ValueError(
        f"the sweep left {{after_bodies}} bodies where there were "
        f"{{before_bodies}}: the handle did not fuse with {body_name}")
# THE COUNT ALONE CANNOT SEE A GRAZE, which is the failure this action actually
# had. A tube that merely touches the wall still leaves one body and still adds
# volume, so both of the obvious checks pass. What separates them is HOW MUCH it
# added: a handle embedded in the wall shares volume with the body, so the union
# gains strictly LESS than the tube's own volume, while one that only touches
# gains all of it. Compare against the swept tube computed from the path.
_tube = math.pi * _r * _r * _R * _theta
after_vol = body.physicalProperties.volume * 1000
gained = after_vol - before_vol
print(f"handle added {{gained:.1f}} mm3 against a free-standing tube of "
      f"{{_tube:.1f}} mm3 (less means it is embedded in the wall)")
if gained >= 0.99 * _tube:
    raise ValueError(
        f"the handle added {{gained:.1f}} mm3, essentially the whole "
        f"{{_tube:.1f}} mm3 of the tube, so it shares no volume with "
        f"{body_name} — it is touching the wall, not joined to it")
# THIS NUMBER CANNOT SEE THE OTHER FAILURE, and saying so is the point. The
# volume a breached end adds inside the cavity is a sliver of a Ø12 bar a few mm
# long — a few hundred mm3 against a 120,000 mm3 mug — so run 20260821_010418
# read 86.5% of its tube with the ends 5 mm inside the drinking cavity and this
# check passed it. Deeper intrusion shares MORE volume, so the bound above moves
# the wrong way for it and no bound here separates the two. That is why the
# cavity is defended by the arithmetic ABOVE, before anything is built, and why
# nothing was added here to pretend otherwise.
print(f"opening {{{clear_depth_mm}:.1f}} deep x {{span - {section_dia_mm}:.1f}} "
      f"tall; ends buried {{embed:.2f}} mm, reaching {{_pen:.2f}} mm into a "
      f"{wall_mm} mm wall")
# The path is a CENTRELINE and the section is swept ROUND it, so the solid tops
# out half a section above the arc's upper end. Three logged mugs came out
# taller than their own body this way.
top_expected = {top_z_mm} + _r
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
# AN EMPTY SELECTION IS NOT A FINISHING PASS. Picking nothing and filleting it
# is the never-true guard this codebase has already paid for twice: the feature
# is skipped, the part keeps its sharp edges, and the step reports success.
if not picked:
    raise ValueError(
        f"no edges matched where={where} on {body_name} — nothing was "
        f"filleted. The body has {{len(list(body.edges))}} edges in total")
faces_before = body.faces.count
edges = adsk.core.ObjectCollection.createWithArray(picked)
inp = root.features.filletFeatures.createInput()
inp.addConstantRadiusEdgeSet(edges, val_mm({radius_mm}), True)
root.features.filletFeatures.add(inp)
# EVERY OTHER ACTION HERE RAISES WHEN NOTHING MOVED AND THIS ONE DID NOT, which
# is why a reported mug came back with square corners. Volume cannot be the
# test — a fillet REMOVES material on a convex edge and ADDS it on a concave one,
# so on a part with both the sign is meaningless. Faces can: every edge that
# actually rounds becomes a new face, so a fillet that took always widens the
# count, and one that silently did nothing never does.
faces_after = body.faces.count
print(f"filleted {{len(picked)}} edges at {radius_mm} mm; "
      f"faces {{faces_before}} -> {{faces_after}}")
if faces_after <= faces_before:
    raise ValueError(
        f"the fillet added no faces, so nothing was rounded: {{len(picked)}} "
        f"edges were selected at {radius_mm} mm and the count stayed at "
        f"{{faces_before}}. The radius is probably larger than an adjacent "
        f"face — reduce it, or narrow `where`")
''',
    ),
    Action(
        id="chamfer_edges",
        purpose="Cut a 45° chamfer on the edges of a body — the finishing pass "
                "for an underside NOBODY handles by that edge, instead of a "
                "fillet.",
        planner_note="PROCESS_RULES: on an FDM part, chamfer the bottom edge "
                     "only when it is not a contact surface (a bracket, an "
                     "enclosure foot) — a bottom fillet needs support there, "
                     "a 45° chamfer does not. A handheld consumer part (a "
                     "mug, bottle, cup) gets fillet_edges on the base too. "
                     "State the distance.",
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
# REMOVING *SOMETHING* IS NOT REMOVING THE POCKET. A rectangle laid on a ROUND
# top face keeps its corners at radius hypot(L, W)/2 while its edges sit much
# closer in, so on a vessel the square can miss the rim entirely and still bite
# four notches out of it — which is exactly what an observed mug run did: a
# 60x60 pocket on a 85 mm rim with a 3 mm wall cut four notches at the corners
# and reported success. Compare what came out against what a pocket landing
# wholly on solid material would have removed.
expected = {length_mm} * {width_mm} * {depth_mm}
removed = before - after
print(f"removed {{removed:.1f}} mm3 of an expected {{expected:.1f}} mm3 "
      f"({{100.0 * removed / expected:.0f}}% of the pocket)")
if removed < 0.6 * expected:
    raise ValueError(
        f"the pocket removed only {{removed:.1f}} mm3 of the "
        f"{{expected:.1f}} mm3 it describes, so most of it is cutting air: a "
        f"rectangle this size does not fit on the face it landed on. On a "
        f"round top a {length_mm}x{width_mm} rectangle reaches "
        f"{{(({length_mm} ** 2 + {width_mm} ** 2) ** 0.5) / 2.0:.1f}} mm from "
        f"the centre at its CORNERS. Shrink it, move it onto solid material, "
        f"or use `hole` if what you want is round")
''',
    ),
    Action(
        id="groove",
        purpose="Turn a ring around a body at a stated height — a groove cut "
                "in, or a band raised out.",
        planner_note="The lip-and-groove joint that makes a lid self-locate, "
                     "a grip band, a collar step at the foot, a defined "
                     "shoulder where the widest point steps in. State the "
                     "height of the ring's CENTRE, how tall it is, how deep "
                     "it goes, and whether it is cut or raised. Two calls at "
                     "the same centre — one `cut` on the box, one `raise` on "
                     "the lid, the raise a couple of tenths narrower and "
                     "shallower for clearance — are the whole joint.",
        expect="the body COUNT is unchanged; the volume drops for a cut and "
               "rises for a raise",
        tags=("detail",),
        slots=(
            Slot("body_name", "name", "the body to turn the ring into"),
            # `coord`, never `mm`: a collar ring sits at the foot, so
            # center_z_mm = 0 is an ordinary value, and `mm` refuses anything
            # <= 0. A slot kind chosen for the unit rather than for the
            # meaning is how a position becomes unexpressible.
            Slot("center_z_mm", "coord", "height of the ring's CENTRE"),
            Slot("width_mm", "mm", "how tall the ring is, along Z"),
            Slot("depth_mm", "mm", "how far it sinks in (cut) or stands out "
                                   "(raise), measured from the surface"),
            Slot("operation", "enum", "cut the ring in, or raise it out",
                 choices=("cut", "raise"), required=False, default="cut"),
        ),
        template='''\
op = {operation}
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
bb = body.boundingBox
# R_SURFACE IS READ OFF THE BODY, NEVER ASSUMED. It is the largest half-span of
# the body's own bounding box across X and Y, in mm — and for a solid of
# revolution standing on the Z axis, which is every body this action is for,
# that half-span IS the outer radius. Taking it from the plan's stated diameter
# instead would put the ring where the plan THINKS the surface is, and a shell,
# a taper or a fillet has already moved it.
r_surface = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
                abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
# Two things follow from it being a BOUNDING box, and both are stated rather
# than guarded because the guards at the bottom are what catch them:
#   * on a TAPERED body the surface at this height sits inside the widest
#     section, so the ring bites shallower than depth_mm asks. That is the safe
#     direction — the outward overshoot below is still outside the surface — and
#     a ring that misses the material entirely is caught by the volume guard.
#   * a body that already carries a raised band reads THAT band's radius. Cut
#     the grooves before raising the lips, not after.
lo_mm = {center_z_mm} - {width_mm} / 2.0
hi_mm = {center_z_mm} + {width_mm} / 2.0
if hi_mm <= bb.minPoint.z * 10.0 or lo_mm >= bb.maxPoint.z * 10.0:
    raise ValueError(
        f"a ring spanning z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm lies outside "
        f"{body_name}, which runs z {{bb.minPoint.z * 10:.1f}}.."
        f"{{bb.maxPoint.z * 10:.1f}} mm — it would turn air and report success")
# Overshoot 1 mm INTO the existing material either way, so the ring certainly
# meets the surface instead of leaving a sliver of it behind: the trick
# cut_pocket uses vertically, applied radially. depth_mm is always measured
# FROM the surface in the direction the operation acts, so a 2 mm cut sinks
# 2 mm and a 2 mm raise stands 2 mm proud — a fixed 1 mm on both sides would
# build a 1 mm lip whatever the plan asked for, which is a silent wrong size.
inner = (r_surface - {depth_mm}) if op == "cut" else (r_surface - 1.0)
outer = (r_surface + 1.0) if op == "cut" else (r_surface + {depth_mm})
if inner <= 0.0:
    raise ValueError(
        f"depth {depth_mm} mm is not less than the radius of {body_name} "
        f"({{r_surface:.1f}} mm), so the profile would cross the axis it is "
        f"revolved about and there would be nothing left to turn")
sk = root.sketches.add(root.xZConstructionPlane)
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a height of z is sketch-y of
# MINUS z. Getting this backwards is what hung every revolve_profile body below
# the origin for two months. poly() chains and CLOSES the loop — an open one
# leaves profiles.count at 0 and the revolve dies on "Bad index parameter".
poly(sk, [(inner, -lo_mm), (outer, -lo_mm), (outer, -hi_mm), (inner, -hi_mm)])
revs = root.features.revolveFeatures
inp = revs.createInput(
    profile_of(sk), root.zConstructionAxis,
    adsk.fusion.FeatureOperations.CutFeatureOperation if op == "cut"
    else adsk.fusion.FeatureOperations.JoinFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
revs.add(inp)
bodies_after = root.bRepBodies.count
print(f"{{op}} ring on {body_name}: z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm, "
      f"depth {depth_mm} mm off r {{r_surface:.1f}} mm; "
      f"bodies {{bodies_before}} -> {{bodies_after}}")
# THE BODY COUNT IS THE LOAD-BEARING ASSERTION HERE, not the volume, and it is
# checked FIRST because a severed body's physicalProperties no longer describes
# the thing that was measured. A groove cut deeper than the wall SEVERS a
# shelled vessel into two loose rings, and the volume drop that comes with it
# looks entirely healthy: `after < before` passes it. That is the shell bug's
# own signature — every bar cleared, the wrong thing built quietly — arriving
# through a different action.
if bodies_after != bodies_before:
    raise ValueError(
        f"the ring changed the body count from {{bodies_before}} to "
        f"{{bodies_after}}. Cut deeper than the wall it severs the body into "
        f"loose rings; raised clear of the surface it leaves a floating band. "
        f"Neither shows up in the volume. Reduce depth_mm below the wall "
        f"thickness, or move center_z_mm onto material that is there")
after = body.physicalProperties.volume * 1000
print(f"volume {{before:.1f}} -> {{after:.1f}} mm3")
if op == "cut" and after >= before:
    raise ValueError(
        "the groove removed no material — at that height the ring sits "
        "outside the surface, so it turned air and reported success")
if op == "raise" and after <= before:
    raise ValueError(
        "the raised band added no material — at that height it sits inside "
        "the surface, so nothing is standing proud of anything")
''',
    ),
    Action(
        id="counterbore",
        purpose="Cut a screw hole with a recess at the top for the head to "
                "sit in.",
        planner_note="A mounting hole in a bracket or an enclosure lid almost "
                     "always wants one. M3 cap: Ø3.4 clear, Ø6 head, 3 deep. "
                     "M4: Ø4.5, Ø8, 4. M5: Ø5.5, Ø10, 5.",
        expect="through_holes goes up by one; the volume drops twice",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to drill through"),
            Slot("center_x_mm", "coord", "hole centre X from the origin"),
            Slot("center_y_mm", "coord", "hole centre Y from the origin"),
            Slot("clearance_dia_mm", "mm", "the through hole for the shank"),
            Slot("head_dia_mm", "mm", "the recess for the head"),
            Slot("head_depth_mm", "mm", "how deep the recess goes"),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
if {head_dia_mm} <= {clearance_dia_mm}:
    raise ValueError(
        "the head recess must be WIDER than the shank hole — "
        "{head_dia_mm} is not wider than {clearance_dia_mm}")
before = body.physicalProperties.volume * 1000
bb = body.boundingBox
lo_mm = bb.minPoint.z * 10.0
top_mm = bb.maxPoint.z * 10.0
span_mm = top_mm - lo_mm
if {head_depth_mm} >= span_mm:
    raise ValueError(
        "the head recess is as deep as the whole part, which leaves no "
        "material for the screw to pull against")
ext = root.features.extrudeFeatures
# 1. the shank, all the way through, from below the body upward.
pin = root.constructionPlanes.createInput()
pin.setByOffset(root.xYConstructionPlane, val_mm(lo_mm - 1.0))
shank_sk = root.sketches.add(root.constructionPlanes.add(pin))
shank_sk.sketchCurves.sketchCircles.addByCenterRadius(
    p3d({center_x_mm}, {center_y_mm}), mm({clearance_dia_mm} / 2.0))
inp = ext.createInput(profile_of(shank_sk),
                      adsk.fusion.FeatureOperations.CutFeatureOperation)
inp.setDistanceExtent(False, val_mm(span_mm + 2.0))
ext.add(inp)
# 2. the head recess, cut DOWN from the top — which is done by sketching at
# (top - depth) and cutting upward, so the extrude direction is never in
# question. The cheatsheet's own example cut this from xY, which puts the
# recess in the BOTTOM of a part standing on z=0.
pin2 = root.constructionPlanes.createInput()
pin2.setByOffset(root.xYConstructionPlane, val_mm(top_mm - {head_depth_mm}))
head_sk = root.sketches.add(root.constructionPlanes.add(pin2))
head_sk.sketchCurves.sketchCircles.addByCenterRadius(
    p3d({center_x_mm}, {center_y_mm}), mm({head_dia_mm} / 2.0))
inp2 = ext.createInput(profile_of(head_sk),
                       adsk.fusion.FeatureOperations.CutFeatureOperation)
inp2.setDistanceExtent(False, val_mm({head_depth_mm} + 1.0))
ext.add(inp2)
after = body.physicalProperties.volume * 1000
print(f"counterbore Ø{clearance_dia_mm} shank, Ø{head_dia_mm} head "
      f"{head_depth_mm} deep; volume {{before:.1f}} -> {{after:.1f}} mm3")
if after >= before:
    raise ValueError(
        "the counterbore removed no material — its centre is outside the body")
''',
    ),
    Action(
        id="combine",
        purpose="Join, cut or intersect two bodies that already exist.",
        planner_note="Only when there really are two separate bodies. An "
                     "extrude/sweep/revolve built with a join has ALREADY "
                     "fused — there is nothing left to combine.",
        expect="the body count drops by one for a join or a cut",
        tags=("boolean",),
        slots=(
            Slot("target_body", "name", "the body that survives"),
            Slot("tool_body", "name", "the body consumed by the operation"),
            Slot("operation", "enum", "what to do with the tool",
                 choices=("join", "cut", "intersect")),
        ),
        template='''\
op = {operation}
# Compared as NAMES, before either lookup, and NOT as fetched objects.
# Fusion's SWIG bindings hand back a fresh Python wrapper on every property
# read, so `itemByName(x) is itemByName(x)` compares two different wrapper
# objects around what might be the SAME body and can NEVER be True — verified
# against a real Fusion build, where `app.activeDocument is doc` was False
# for a document `doc.isActive` reported True and `doc.name` matched on. An
# object-identity guard here would silently let through the exact mistake it
# exists to catch, which is worse than no guard: it LOOKS like protection.
if {target_body} == {tool_body}:
    raise ValueError(
        "target and tool are the same body name — combining a body with "
        "itself is what a build does when it mistakes a completed join for "
        "a loose body")
target = root.bRepBodies.itemByName({target_body})
tool = root.bRepBodies.itemByName({tool_body})
# Named lookups, never an index. `root.bRepBodies.item(1)` is guesswork and
# answers "Bad index parameter" — one logged run lost five steps to it.
if target is None or tool is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"combine needs two EXISTING bodies; the design holds {{have}}. "
        f"If there is only one, a previous step already joined them and "
        f"there is nothing left to combine.")
# The tools MUST be an ObjectCollection. A bare body is answered with a SWIG
# overload dump that names two C++ prototypes and not the mistake.
tools = adsk.core.ObjectCollection.create()
tools.add(tool)
comb = root.features.combineFeatures
inp = comb.createInput(target, tools)
inp.operation = {{
    "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
    "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
    "intersect": adsk.fusion.FeatureOperations.IntersectFeatureOperation,
}}[op]
inp.isKeepToolBodies = False
comb.add(inp)
print(f"{{op}} done: bodies now {{root.bRepBodies.count}}")
''',
    ),
    Action(
        id="pattern_rectangular",
        purpose="Repeat a body in a grid — a row or a rectangular array.",
        planner_note="For bolt holes, fins, a row of slots. State how many "
                     "each way and the spacing between them. One direction is "
                     "count_y = 1.",
        expect="the body count goes up by (count_x * count_y - 1)",
        tags=("pattern",),
        slots=(
            Slot("body_name", "name", "the body to repeat"),
            Slot("count_x", "num", "how many along X, including the original"),
            Slot("spacing_x_mm", "mm", "centre-to-centre spacing along X"),
            Slot("count_y", "num", "how many along Y, including the original",
                 required=False, default=1),
            Slot("spacing_y_mm", "mm", "centre-to-centre spacing along Y",
                 required=False, default=1.0),
        ),
        template='''\
body = root.bRepBodies.itemByName({body_name})
if body is None:
    raise ValueError(f"no body named {body_name}")
nx, ny = int({count_x}), int({count_y})
if nx < 1 or ny < 1:
    raise ValueError("a pattern count is at least 1 (1 means no repeat)")
if nx == 1 and ny == 1:
    raise ValueError(
        "count_x and count_y are both 1, so this pattern would build nothing")
before = root.bRepBodies.count
entities = adsk.core.ObjectCollection.create()
entities.add(body)
pats = root.features.rectangularPatternFeatures
# createByReal is CORRECT here and only here: a quantity is a unitless COUNT,
# not a length. The spacing beside it is a length and goes through val_mm.
inp = pats.createInput(entities, root.xConstructionAxis,
                       adsk.core.ValueInput.createByReal(nx),
                       val_mm({spacing_x_mm}),
                       adsk.fusion.PatternDistanceType.SpacingPatternDistanceType)
if ny > 1:
    inp.setDirectionTwo(root.yConstructionAxis,
                        adsk.core.ValueInput.createByReal(ny),
                        val_mm({spacing_y_mm}))
feat = pats.add(inp)
after = root.bRepBodies.count
expected = before + (nx * ny - 1)
print(f"patterned {body_name} {{nx}}x{{ny}}; bodies {{before}} -> {{after}} "
      f"(expected {{expected}}, {{feat.patternElements.count}} pattern elements)")
if after <= before:
    raise ValueError(
        "the pattern added no bodies — it ran and nothing reached the design")
if after != expected:
    # Confirmed live against Fusion 2704.1.36: a clean, raw-API pattern of a
    # single box (no project code involved — no poly(), no val_mm(), no
    # itemByName) with quantityOne=2 produced 6 pattern elements, not 2 —
    # reproduced at quantityOne=3 (9) and 4 (12), a consistent 3x, regardless
    # of entity type (BRepBody vs the feature itself), direction reference
    # (a construction axis vs a real body edge), or patternComputeOption
    # (Adjust/Identical/Optimized all gave 6). Every property read back off
    # the RectangularPatternFeatureInput before .add() was exactly what was
    # asked for. This is Fusion's own pattern computation on this
    # installation, not anything a script controls — so the fix is to CATCH
    # the mismatch, never to "compensate" by requesting a different quantity:
    # a fudge factor tuned to one machine's behaviour would silently build
    # the WRONG count on any Fusion where this quirk does not hold, which is
    # the failure this whole codebase exists to prevent.
    raise ValueError(
        f"expected {{expected}} bodies ({{nx}}x{{ny}} = {{nx * ny}} instances) "
        f"but got {{after}} — Fusion's pattern computed a different count "
        f"than requested. Do not retry with a different quantity to "
        f"compensate; delete the RectangularPatternFeature and the extra "
        f"bodies, then copy {body_name} by hand with "
        f"body.copyToComponent() and a moveFeatures translation instead.")
''',
    ),
    Action(
        id="loft",
        purpose="Blend between two round sections at different heights — a "
                "shape whose section changes, like a neck or a flared foot.",
        planner_note="Use when a revolve cannot describe it and a straight "
                     "taper is not enough. State both diameters and the "
                     "height between them.",
        expect="one new solid body of that height",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("bottom_dia_mm", "mm", "diameter at the base"),
            Slot("top_dia_mm", "mm", "diameter at the top"),
            Slot("height_mm", "mm", "distance between the two sections"),
            Slot("base_z_mm", "coord", "height of the lower section",
                 required=False, default=0.0),
        ),
        template='''\
# Each section is a circle on its OWN plane. Both on one plane lofts to nothing.
pin_lo = root.constructionPlanes.createInput()
pin_lo.setByOffset(root.xYConstructionPlane, val_mm({base_z_mm}))
sk_lo = root.sketches.add(root.constructionPlanes.add(pin_lo))
sk_lo.sketchCurves.sketchCircles.addByCenterRadius(
    p3d(0.0, 0.0), mm({bottom_dia_mm} / 2.0))
pin_hi = root.constructionPlanes.createInput()
pin_hi.setByOffset(root.xYConstructionPlane,
                   val_mm({base_z_mm} + {height_mm}))
sk_hi = root.sketches.add(root.constructionPlanes.add(pin_hi))
sk_hi.sketchCurves.sketchCircles.addByCenterRadius(
    p3d(0.0, 0.0), mm({top_dia_mm} / 2.0))
lofts = root.features.loftFeatures
inp = lofts.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.loftSections.add(profile_of(sk_lo))
inp.loftSections.add(profile_of(sk_hi))
inp.isSolid = True
feat = lofts.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3")
''',
    ),
)

_BY_ID: dict[str, Action] = {a.id: a for a in ACTIONS}
