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


#: Holes THROUGH a solid, as the same Euler-Poincare arithmetic the add-in
#: exports for `through_holes`. Inlined into the cut templates because a
#: template is standalone — it is rendered and sent, and there is nowhere for
#: it to import from.
#:
#: WHY EVERY CUT NOW COUNTS IT. Each cut in this catalog asserted that it
#: removed SOMETHING; only `counterbore` ever asserted anything about what
#: SURVIVED. That gap is silent by construction, because the two obvious
#: witnesses both read healthy on a cut that ate the part: the body COUNT does
#: not change (a mug whose floor is gone is still one body — it is a tube) and
#: the VOLUME is supposed to drop, which is the whole point of a cut. Measured
#: against Fusion 2704.1.53, two live cases, neither of which raised anything:
#:
#:   clear_void from_z_mm=0 on a shelled Ø85 mug   genus 1 -> 2, floor gone,
#:                                                 reported as "19882.7 mm3
#:                                                 was sticking into it"
#:   cut_pocket depth 13 into a 12 mm plate        genus 0 -> 1, cut clean
#:                                                 through, "92% of the pocket"
#:
#: The genus sees both. It is a COUNT, so there is no threshold to argue over,
#: and it says exactly the thing the volume cannot: whether the part gained a
#: hole nobody asked for. A blind cut must leave it alone; a through cut must
#: raise it.
GENUS_FN = """\
def _genus_of(_b):
    try:
        _v, _e, _f = _b.vertices.count, _b.edges.count, _b.faces.count
        _l = sum(_x.loops.count for _x in _b.faces)
        try:
            _s = _b.shells.count or 1
        except Exception:
            _s = 1
        _d = 2 * _s - (_v - _e + 2 * _f - _l)
        return _d // 2 if _d >= 0 and _d % 2 == 0 else None
    except Exception:
        return None
"""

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
        expect="one new solid body, standing from base_z_mm to "
               "base_z_mm + height_mm; bbox_fill below 0.785 whenever "
               "foot < rim",
        tags=("body", "vessel"),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("rim_dia_mm", "mm", "outer diameter at the top"),
            Slot("foot_dia_mm", "mm", "outer diameter at the base"),
            Slot("height_mm", "mm", "overall height"),
            # THE SLOT WHOSE ABSENCE BUILT A WATER BOTTLE INSIDE OUT.
            # `20260818_183101` needed a neck stacked on a body and this action
            # could only ever stand a piece on z=0, so the builder hand-wrote
            # the second revolve — and hand-writing it is where the sign
            # convention gets lost. It counted the plan's numbers UP, which is
            # how they read, while sketch-Y on xZ runs DOWN; the neck landed on
            # the wrong side of the body's rim and the bottle came out as a
            # uniform cylinder with a sealed nub at one end and its mouth at
            # the other. `coord` rather than `mm`, like `loft`'s own base_z_mm:
            # the first piece of every vessel sits at 0, and `mm` refuses it.
            Slot("base_z_mm", "coord",
                 "height the FOOT of this piece sits at. 0 for the first piece "
                 "of a part; for a second piece stacked on the first, the top "
                 "of the one below — a neck on a 199.3 tall body starts at "
                 "199.3, not at 0",
                 required=False, default=0.0),
        ),
        template='''\
sk = root.sketches.add(root.xZConstructionPlane)
# Half-profile, rim at the top. poly() chains and CLOSES the loop — an open
# loop leaves profiles.count at 0 and the revolve dies on "Bad index parameter".
# On xZ, sketch-Y runs DOWNWARD in the model, so the rim sits at NEGATIVE
# sketch-Y: this is what makes the body stand from base_z_mm (foot) up to
# base_z_mm + height_mm (rim) instead of hanging below the origin. Getting this
# backwards is invisible on a plain cylinder (both caps read the same) and
# destructive the moment a second body stacks on top of this one.
_lo, _hi = float({base_z_mm}), float({base_z_mm}) + {height_mm}
poly(sk, [(0.0, -_lo),
          ({foot_dia_mm} / 2.0, -_lo),
          ({rim_dia_mm} / 2.0, -_hi),
          (0.0, -_hi)])
prof = profile_of(sk)
inp = root.features.revolveFeatures.createInput(
    prof, root.zConstructionAxis,
    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
feat = root.features.revolveFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
z_lo, z_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3, "
      f"z {{z_lo:.1f}}..{{z_hi:.1f}} mm")
# AND THE Z-RANGE IS CHECKED, not merely printed. Printing it was already the
# cheatsheet's advice for the single-piece case and it is not enforcement: the
# run that built the bottle inside out printed a bounding box the whole way and
# nothing compared it with anything. A revolve is exact, so the piece either
# landed where it was asked to or the sketch-Y sign is wrong — and that is the
# one mistake here that builds cleanly, reports success, and is invisible on
# any single untapered piece.
if abs(z_lo - _lo) > 0.05 or abs(z_hi - _hi) > 0.05:
    raise ValueError(
        f"{body_name} was asked to stand z {{_lo:.1f}}..{{_hi:.1f}} mm and "
        f"landed z {{z_lo:.1f}}..{{z_hi:.1f}} mm. A piece that came out "
        f"mirrored about z=0 means the profile's sketch-Y sign is wrong: on "
        f"xZ, sketch-Y runs DOWNWARD, so a height of z is sketch-y of MINUS z")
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
                     "gets reported as too small. And state the body's "
                     "diameter at BOTH attachment heights: a tapered or "
                     "flared body has a different one at each, and one number "
                     "for both is why a handle misses at one end and comes "
                     "through the wall at the other.",
        expect="still ONE body (the join worked), that body in ONE connected "
               "piece, genus 1 — a loop you can get fingers through — and "
               "NOTHING added inside the cavity",
        tags=("handle",),
        slots=(
            Slot("body_name", "name", "the body to join the handle to"),
            Slot("attach_dia_mm", "mm",
                 "OUTER diameter of the body at the TOP attachment height"),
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
            # Optional so every existing straight-sided call is unchanged, and
            # so a body that really is a cylinder does not have to say the
            # same number twice. Defaulting it to the TOP diameter is the
            # honest default — it is the shape the old single-slot action
            # assumed, made explicit instead of assumed.
            Slot("attach_dia_bottom_mm", "mm",
                 "OUTER diameter at the BOTTOM attachment height. State it "
                 "whenever the body tapers, waists or flares — omit it only "
                 "for a genuinely straight side, where it equals the top one",
                 required=False, default=None),
            # Strategy B from design_knowledge.ATTACHMENT, as something the
            # action can actually DO. Without it the only answers to an arc
            # too closed to land were "build a crease" or "refuse", and the
            # first is what shipped three times running.
            Slot("attach_mode", "enum",
                 "how the ends meet the wall. `land` sinks them into it, and "
                 "is REFUSED when the arc's own shape leaves no room for a "
                 "real overlap. `overlap_trim` drives them straight THROUGH "
                 "the wall on purpose, which always joins whatever the arc "
                 "looks like — and then you MUST call `clear_void` next to "
                 "take back what reached into the interior",
                 choices=("land", "overlap_trim"), required=False,
                 default="land"),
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
span = {top_z_mm} - {bottom_z_mm}
if span <= 0:
    raise ValueError(
        f"top_z_mm {top_z_mm} must be above bottom_z_mm {bottom_z_mm}")
# THE BODY HAS A DIFFERENT RADIUS AT EACH ATTACHMENT HEIGHT, and for two
# months this action had ONE. That is the whole of the reported failure: on
# a Ø85-rim / Ø72-foot mug the wall stands at r=37.4 at z=20 and r=41.5 at
# z=81, so a single stated radius buries one end 4 mm too deep — through a
# 3.5 mm wall and into the cup — while the other floats 4 mm out in the air
# and fuses nothing. Every logged mug tapers, because the design gate blocks
# a straight-sided revolve, so this fired on all of them.
r_top = {attach_dia_mm} / 2.0
# Bound to a name before the test: `74.74 is not None` is a SyntaxWarning in
# the script Fusion actually runs, and a warning in that console reads like a
# defect. A diameter is positive by the slot's own kind, so falsiness is None.
_dia_bot = {attach_dia_bottom_mm}
r_bot = (_dia_bot / 2.0) if _dia_bot else r_top
_r = {section_dia_mm} / 2.0
# READ BACK WHAT IS ACTUALLY THERE. A stated diameter wider than the body has
# ever been is not a taper the arithmetic can absorb — it is a number from the
# wrong part of the plan, and it puts BOTH ends in mid-air. An observed run
# stated r=48.5 on a body whose surface is at 42.5.
bb0 = body.boundingBox
r_actual = max(abs(bb0.maxPoint.x), abs(bb0.minPoint.x),
               abs(bb0.maxPoint.y), abs(bb0.minPoint.y)) * 10.0
if max(r_top, r_bot) > r_actual + 0.05:
    raise ValueError(
        f"you gave the body Ø{{2 * max(r_top, r_bot):.1f}} where {body_name} "
        f"is never wider than Ø{{2 * r_actual:.1f}}, so the handle's ends "
        f"would start outside it and the join would fuse nothing. Read the "
        f"diameter off the state, at each attachment height")
# THE SLOT IS THE OPENING, NOT THE BULGE. The path is a CENTRELINE, so the gap
# a finger goes through is the bulge MINUS half the section. Asking for the
# bulge made the builder do that sum, and an observed run got it wrong in the
# expensive direction: for a plan asking a 35 mm opening it derived
# "(arc radius - mug radius) + handle radius = 12" and built a 12 mm bulge on a
# 12 mm bar — a 6 mm opening, which no finger fits. The sum lives here now, and
# it is measured off the wall at MID-height, which is where the gap is tightest.
r_mid = (r_top + r_bot) / 2.0
z_mid = ({top_z_mm} + {bottom_z_mm}) / 2.0
x_mid = r_mid + {clear_depth_mm} + _r
# THE ENDS MUST BE BURIED IN THE WALL, AND MUST STAY INSIDE IT. Parked on the
# surface, the tube ends on a cap plane through the surface and meets the body
# along a single tangent line: Fusion joins nothing, the step reports success,
# and the handle hangs off the mug — an observed run's own edge-count script
# printed "Handle edges: 0". So the ends are sunk in. But the depth was
# `section_dia_mm / 2`, which is a fact about the BAR and none about the wall
# it has to fit inside, and on a mug it is always the larger: half a Ø12 bar is
# 6 mm and a mug wall is 3-4. Every handle this action built before that fix
# ended up INSIDE the cavity. The depth is set by the WALL.
# AND IT IS MEASURED PERPENDICULAR TO THE WALL, not along X. A tapered wall
# leans, so moving straight in by `embed` buries LESS than `embed`; the sum is
# dx = embed / cos(alpha), where alpha is the wall's own lean. On a straight
# side the slope is 0, cos is 1, and this is exactly what it always was.
slope = (r_top - r_bot) / span              # dr/dz along the wall
_sec = math.sqrt(1.0 + slope * slope)       # 1 / cos(alpha)
# THE END CAP IS A DISC, NOT A POINT, so the deepest bite is not the embed
# either. The cap sits perpendicular to the path's TANGENT, and unless that
# tangent is square to the wall the disc is tilted and its lower edge digs
# deeper. That tilt is not something to refuse: a two-finger handle is a MAJOR
# arc by construction (HUMAN_FACTORS wants >= 25 mm of depth over >= 45 mm of
# span), so its caps are ALWAYS tilted. The version of this action that fixed
# the embed at wall/2 and then added the tilt on top computed 3.48 mm into a
# 3.5 mm wall for an ordinary Ø85 mug with a Ø11 bar, and raised on a correct
# handle. So the tilt is measured and the embed is SOLVED against it instead.
def _circle(p0, p1, p2):
    (x0, z0), (x1, z1), (x2, z2) = p0, p1, p2
    det = 2.0 * (x0 * (z1 - z2) + x1 * (z2 - z0) + x2 * (z0 - z1))
    if abs(det) < 1e-9:
        raise ValueError(
            "the three arc points are collinear, so there is no arc to sweep "
            "— increase clear_depth_mm")
    s0, s1, s2 = x0 * x0 + z0 * z0, x1 * x1 + z1 * z1, x2 * x2 + z2 * z2
    cx = (s0 * (z1 - z2) + s1 * (z2 - z0) + s2 * (z0 - z1)) / det
    cz = (s0 * (x2 - x1) + s1 * (x0 - x2) + s2 * (x1 - x0)) / det
    return cx, cz, math.hypot(x0 - cx, z0 - cz)

# The wall's OUTWARD normal: away from the axis, leaning with the taper, and
# perpendicular to the wall direction (slope, 1) by construction.
n_x, n_z = 1.0 / _sec, -slope / _sec

def _tilts(embed_bot, embed_top):
    """How far past the centreline each END CAP digs, at these embeds."""
    pb = (r_bot - embed_bot * _sec, {bottom_z_mm})
    pt = (r_top - embed_top * _sec, {top_z_mm})
    ccx, ccz, radius = _circle(pb, (x_mid, z_mid), pt)
    out = []
    for px, pz in (pb, pt):
        t_x, t_z = -(pz - ccz) / radius, (px - ccx) / radius
        dot = abs(n_x * t_x + n_z * t_z)       # 1 when the cap meets it square
        out.append(_r * math.sqrt(max(0.0, 1.0 - dot * dot)))
    return out, (pb, pt), (ccx, ccz, radius)

# How much of the wall the deepest point of the handle may take. A quarter of
# it is left, which is what keeps the cavity's own surface unbroken; the floor
# under it is what keeps the OVERLAP real, since an attachment that merely
# grazes fuses nothing at all.
_allow = 0.75 * {wall_mm}
_floor = max(0.3, 0.15 * {wall_mm})
_start = min(_r, {wall_mm} / 2.0)
# One pass to read the tilt, then solve, then a second pass to VERIFY rather
# than to iterate: the arc's shape barely moves under a millimetre of end
# shift. The numbers checked below are the final ones, never the provisional.
_tilt, _, _ = _tilts(_start, _start)
embed_bot = min(_start, max(_floor, _allow - _tilt[0]))
embed_top = min(_start, max(_floor, _allow - _tilt[1]))
_tilt, (P_bot, P_top), (cx, cz, _R) = _tilts(embed_bot, embed_top)
x_bot, x_top = P_bot[0], P_top[0]
P_mid = (x_mid, z_mid)
# THE OVERLAP THE KNOWLEDGE ASKS FOR, which is not the same as "does not break
# through". design_knowledge.ATTACHMENT states the rule as 0.4-0.6 of the wall,
# and the solver above can be forced well under it: when the arc is far from a
# semicircle its end caps lean hard, the tilt eats the whole allowance, and the
# embed lands on `_floor`. That builds a JOIN — one body, real shared volume —
# but a shallow one, and it is what "the handle doesn't fully meet the body"
# looks like. Measured on Fusion 2704.1.53, a Ø90 mug with a Ø12 bar:
#     span 50, depth 35 -> 236 deg arc, embed 0.60, contact 110 mm3 per end
#     span 76, depth 35 -> 194 deg arc, embed 2.00, contact 216 mm3 per end
# Half the contact, for a handle that met every other check. Reported, never
# refused: a closed arc is what HUMAN_FACTORS' own minimum (>= 45 span over
# >= 25 depth) produces, so raising here would be the guard that no correct mug
# can satisfy — the exact failure the tilt rule replaced. The way out is named
# instead, and the second one always works because it has no tilt term at all.
# THE OVERLAP THE KNOWLEDGE ASKS FOR, which is not the same as "does not break
# through". design_knowledge.ATTACHMENT states the rule as 0.4-0.6 of the wall,
# and the solver above can be forced well under it: on an arc far from a
# semicircle the end caps lean hard, the lean comes out of the same wall the
# overlap needs, and the embed lands on `_floor`. That builds a JOIN — one
# body, real shared volume, every downstream check clear — but a shallow one,
# and it is exactly what "the handle doesn't fully meet the body" looks like.
# Measured on Fusion 2704.1.53, a Ø90 mug with a Ø12 bar, contact per end:
#     span 50, depth 35 -> 236 deg arc, embed 0.60, 110 mm3
#     span 76, depth 35 -> 194 deg arc, embed 2.00, 216 mm3
#
# THIS USED TO PRINT A WARNING AND BUILD ANYWAY, and 20260825_231559 is why it
# no longer does: the action printed the shortfall AND the fix, in those
# words, twice, and the builder went straight on to the next step. A diagnosis
# nothing is obliged to act on is a diagnosis that gets ignored. It refuses
# now — and `overlap_trim` below is how to comply without giving up the
# opening, so refusing never leaves a build with nowhere to go.
_mode = {attach_mode}
_want = 0.4 * {wall_mm}
if _mode == "overlap_trim":
    # Straight THROUGH the wall on purpose. The ends cannot miss, the cap's
    # lean stops mattering because the cap finishes inside the material and is
    # cut away, and `clear_void` restores the interior afterwards. This is the
    # general answer, and the only one that does not care about the arc.
    embed_bot = embed_top = {wall_mm}
    _tilt, (P_bot, P_top), (cx, cz, _R) = _tilts(embed_bot, embed_top)
    x_bot, x_top = P_bot[0], P_top[0]
    print(f"OVERLAP-AND-TRIM: both ends driven {wall_mm} mm through the wall, "
          f"so the join cannot miss whatever the arc looks like. THE INTERIOR "
          f"IS BREACHED BY DESIGN — call `clear_void` on {body_name} next, or "
          f"the part keeps two lumps inside it that no measurement of the "
          f"outside can see.")
else:
    for _label, _embed, _extra in (("lower", embed_bot, _tilt[0]),
                                   ("upper", embed_top, _tilt[1])):
        _pen = _embed + _extra
        print(f"{{_label}} end: centreline buried {{_embed:.2f}} mm, cap edge "
              f"{{_pen:.2f}} mm into a {wall_mm} mm wall")
        # The span that would make this arc a semicircle: there the cap meets
        # the wall square, the lean vanishes and the whole embed is available.
        # Sagitta == half-chord, and the sagitta is the clear depth plus half
        # a section plus the embed.
        _square = 2.0 * ({clear_depth_mm} + _r + _want)
        if _embed < _want:
            raise ValueError(
                f"the handle's {{_label}} end can only bury {{_embed:.2f}} mm "
                f"of centreline, where {{_want:.2f}} mm (0.4 x wall, which is "
                f"what design_knowledge.ATTACHMENT asks of any attachment) "
                f"makes a joint. Its end cap leans {{_extra:.2f}} mm past the "
                f"centreline and that comes out of the same {wall_mm} mm of "
                f"wall, so the handle would meet the body along a CREASE "
                f"rather than growing out of it — a join, but half the contact "
                f"of a real one. THE ARC'S SHAPE decides this, not where the "
                f"ends are put, so moving them does not help. Three ways out, "
                f"and the last always works: widen the span to about "
                f"{{_square:.0f}} mm (top_z_mm - bottom_z_mm), which squares "
                f"the caps up and makes the opening BIGGER, not smaller; or "
                f"reduce clear_depth_mm, which shortens the span a semicircle "
                f"needs; or pass attach_mode='overlap_trim' to drive the ends "
                f"through the wall on purpose and call `clear_void` after it")
        # THERE IS NO BREACH CHECK HERE ANY MORE, and its absence is a
        # result rather than an oversight. `land` gives the cap at most
        # `_allow` (0.75 x wall) and refuses anything that leaves the
        # centreline under 0.4 x wall, and those two together make the cap
        # edge arithmetically incapable of reaching the wall: driven over
        # every (wall, section, lean) combination, the worst cap edge that
        # is NOT refused above is exactly 0.75 of the wall. The guard that
        # used to sit here could no longer fire, and a branch no test can
        # fail on is worse than no branch. `test_actions` pins the invariant
        # instead, so if `_allow` or `_want` ever move, the check comes back
        # with evidence rather than by assumption.

# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a handle spanning world
# z=20..81 is sketched at y=-20..-81. Positive values here build it BELOW the
# origin, under the body it is meant to join.
path_sk = root.sketches.add(root.xZConstructionPlane)
arc = path_sk.sketchCurves.sketchArcs.addByThreePoints(
    p3d(x_bot, -{bottom_z_mm}), p3d(x_mid, -z_mid), p3d(x_top, -{top_z_mm}))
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
# THE BODY COUNT ABOVE IS WHAT CATCHES A JOIN THAT FUSED NOTHING, and this
# was written believing otherwise. Measured on Fusion 2704.1.53: a sweep whose
# ends stop short of the wall leaves a SECOND BODY (the count above fires) and
# the mug's own volume does not move at all. A single body in several lumps
# has never been seen here. The check stays because the claim is certain and
# costs nothing — a body in two lumps IS in two pieces — not because it is
# what guards this action.
joined = root.bRepBodies.itemByName({body_name})
try:
    _lumps = joined.lumps.count
except Exception:
    _lumps = None
print(f"connected pieces: {{_lumps}} (1 means the handle is really attached)")
if isinstance(_lumps, int) and _lumps > 1:
    raise ValueError(
        f"{body_name} is now ONE body in {{_lumps}} DISCONNECTED pieces — the "
        f"handle sits beside the mug without touching it. Its ends are not "
        f"inside the wall at the heights they land: check the diameter you "
        f"gave for each attachment against the state")
# THE COUNT ALONE CANNOT SEE A GRAZE either. A tube that merely touches the
# wall still leaves one body and (in some kernels) one lump, and still adds
# volume. What separates them is HOW MUCH it added: a handle embedded in the
# wall shares volume with the body, so the union gains strictly LESS than the
# tube's own volume, while one that only touches gains all of it.
_a0 = math.atan2(P_bot[1] - cz, P_bot[0] - cx)
_a1 = math.atan2(P_top[1] - cz, P_top[0] - cx)
_am = math.atan2(P_mid[1] - cz, P_mid[0] - cx)
_ccw = (_a1 - _a0) % (2.0 * math.pi)
_theta = _ccw if ((_am - _a0) % (2.0 * math.pi)) <= _ccw \
    else 2.0 * math.pi - _ccw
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
# nothing was added here to pretend otherwise. If the interior matters and the
# arithmetic is not worth deriving, use `clear_void` after this step: it re-cuts
# the space that has to stay clear and removes anything reaching into it.
print(f"opening {{{clear_depth_mm}:.1f}} deep x {{span - {section_dia_mm}:.1f}} "
      f"tall; ends at r={{x_bot:.2f}} (z={bottom_z_mm}) and r={{x_top:.2f}} "
      f"(z={top_z_mm}), against a wall at r={{r_bot:.2f}} and r={{r_top:.2f}}")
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
def _genus_of(_b):
    try:
        _v, _e, _f = _b.vertices.count, _b.edges.count, _b.faces.count
        _l = sum(_x.loops.count for _x in _b.faces)
        try:
            _s = _b.shells.count or 1
        except Exception:
            _s = 1
        _d = 2 * _s - (_v - _e + 2 * _f - _l)
        return _d // 2 if _d >= 0 and _d % 2 == 0 else None
    except Exception:
        return None
genus_before = _genus_of(body)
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
# A HOLE THAT DID NOT GO THROUGH IS A DIMPLE, and the volume cannot tell them
# apart: a drill that stops short, or one placed so it only clips the edge,
# removes material and reports success either way. The genus can — a hole
# through a solid adds one to it, by definition. This is the mirror of the
# rule `cut_pocket` and `clear_void` carry: a blind cut must not change the
# topology, a through cut must.
genus_after = _genus_of(body)
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
if (isinstance(genus_before, int) and isinstance(genus_after, int)
        and genus_after <= genus_before):
    raise ValueError(
        f"the hole did not go THROUGH {body_name} — the count of holes "
        f"through the part is still {{genus_after}}. It removed material, so "
        f"it bit into the surface, but it either stopped short or clipped an "
        f"edge and took a notch out instead of a bore. Check center_x_mm and "
        f"center_y_mm land on solid material")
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
def _genus_of(_b):
    try:
        _v, _e, _f = _b.vertices.count, _b.edges.count, _b.faces.count
        _l = sum(_x.loops.count for _x in _b.faces)
        try:
            _s = _b.shells.count or 1
        except Exception:
            _s = 1
        _d = 2 * _s - (_v - _e + 2 * _f - _l)
        return _d // 2 if _d >= 0 and _d % 2 == 0 else None
    except Exception:
        return None
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
before = body.physicalProperties.volume * 1000
genus_before = _genus_of(body)
# A POCKET IS BLIND — THAT IS WHAT MAKES IT A POCKET. Nothing here said so, and
# a depth larger than the part cut clean through it: measured against Fusion
# 2704.1.53, a 13 mm pocket in a 12 mm plate reported "removed 14400.0 mm3 of
# an expected 15600.0 mm3 (92% of the pocket)", passed every bar this template
# sets, and left a rectangular hole. Checked against the body's own height, so
# it needs nothing from the caller that could itself be wrong.
_span_z = (body.boundingBox.maxPoint.z - body.boundingBox.minPoint.z) * 10.0
if {depth_mm} >= _span_z:
    raise ValueError(
        f"a {depth_mm} mm pocket is as deep as {body_name} is tall "
        f"({{_span_z:.2f}} mm), so it would cut straight through and leave a "
        f"rectangular hole rather than a recess. A pocket is blind by "
        f"definition. Reduce depth_mm, or use `hole` if what you want really "
        f"does go through")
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
# AND THE PART MUST NOT HAVE GAINED A HOLE. The volume and the body count
# both read healthy on a pocket that went through — this is the one witness
# that does not.
genus_after = _genus_of(body)
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
if (isinstance(genus_before, int) and isinstance(genus_after, int)
        and genus_after > genus_before):
    raise ValueError(
        f"the pocket opened {{genus_after - genus_before}} new hole(s) through "
        f"{body_name} ({{genus_before}} -> {{genus_after}}) — it broke out of "
        f"the far side instead of stopping inside. A pocket is blind; reduce "
        f"depth_mm, or use `hole` for something meant to go through")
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
            # The same slot `sweep_handle` and `clear_void` carry, for the same
            # reason: a body that tapers has a different diameter at every
            # height, and this ring lands at ONE of them. Optional, so a
            # straight side is unchanged and reads its radius off the body.
            Slot("surface_dia_mm", "mm",
                 "the body's OUTER diameter AT center_z_mm. State it whenever "
                 "the body tapers, waists or flares — omit it only for a "
                 "straight side, where the widest section is the right one",
                 required=False, default=None),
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
r_widest = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
               abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
# ...AND THE WIDEST SECTION IS NOT THIS HEIGHT'S. That distinction used to be a
# comment here claiming the error was in the safe direction. Half of that is
# true and the other half cost a self-test failure the first time this ran
# against real Fusion: on a Ø70-rim / Ø62-foot tumbler the bounding box reads
# r=35 while the surface at z=12 is at r=31.4, so
#   * a CUT does bite shallower than asked — safe, and the volume guard sees a
#     ring that misses entirely;
#   * a RAISE is built from r_surface outward, so it lands 2.6 mm CLEAR of the
#     material and leaves a floating band. Measured: bodies 1 -> 2, and the
#     guard at the bottom fired. Correct behaviour, and an action that cannot
#     raise a band on any tapered body — which is every vessel here, since a
#     straight-sided revolve is blocked at the gate.
# So the radius at THIS height is a slot, exactly as it is for `sweep_handle`.
r_surface = ({surface_dia_mm} / 2.0) if {surface_dia_mm} else r_widest
if r_surface > r_widest + 0.05:
    raise ValueError(
        f"you gave {body_name} Ø{{2 * r_surface:.1f}} at z={center_z_mm} where "
        f"it is never wider than Ø{{2 * r_widest:.1f}} — read the diameter off "
        f"the state at the height the ring actually lands")
# One thing still follows from reading the bounding box when no diameter is
# given: a body that already carries a raised band reads THAT band's radius.
# Cut the grooves before raising the lips, not after.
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
        id="flute_band",
        purpose="Cut or raise a ring of evenly spaced flutes around a body — "
                "the fluted or knurled grip band, the ribbed shoulder.",
        planner_note="The fluted or knurled grip band round the middle of a "
                     "tumbler, vertical flutes running the full height of a "
                     "vase, a ribbed collar — this is what builds a SIGNATURE "
                     "of that kind. State how many, how wide each one is, how "
                     "deep it goes, and the two heights the band runs between. "
                     "`cut` sinks flutes IN, `raise` stands ribs OUT. 8-12 "
                     "flutes about 1.5 deep is the band the knowledge "
                     "describes; a knurl is more of them, shallower. Keep the "
                     "depth well under the wall thickness on a hollow vessel — "
                     "a flute through the wall opens the cavity.",
        expect="the body count and the number of holes through the part are "
               "both unchanged; the volume drops for a cut and rises for a "
               "raise",
        tags=("detail",),
        slots=(
            Slot("body_name", "name", "the body to flute"),
            Slot("count", "num",
                 "how many flutes, evenly spaced around the full turn"),
            Slot("flute_dia_mm", "mm",
                 "diameter of each flute — the width of the round cutter, not "
                 "the spacing between them"),
            Slot("depth_mm", "mm",
                 "how far each flute sinks in (cut) or stands out (raise), "
                 "measured from the surface"),
            # `coord`, never `mm`, for `groove`'s reason: a band that starts at
            # the foot has from_z_mm = 0, and `mm` refuses anything <= 0.
            Slot("from_z_mm", "coord", "height the band starts at"),
            Slot("to_z_mm", "coord", "height the band ends at"),
            # The slot `groove`, `sweep_handle` and `clear_void` all carry, for
            # the same reason: a body that tapers has a different diameter at
            # every height, and this band lands at one of them.
            Slot("surface_dia_mm", "mm",
                 "the body's OUTER diameter across the band. State it whenever "
                 "the body tapers, waists or flares — omit it only for a "
                 "straight side, where the widest section is the right one",
                 required=False, default=None),
            Slot("operation", "enum", "sink the flutes in, or stand them out",
                 choices=("cut", "raise"), required=False, default="cut"),
        ),
        template='''\
import math
op = {operation}
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
''' + GENUS_FN + '''\
n = int({count})
# Three is where "evenly spaced around a body" starts meaning anything: one is
# a pocket and two is a pair, and both are `cut_pocket`'s job rather than this
# one. The upper bound is not tidiness — each flute is its own profile and its
# own solve, so a plan asking for 500 spends the build's remaining clock inside
# one script.
if n < 3 or n > 64:
    raise ValueError(
        f"a flute band is 3 to 64 flutes; {{n}} was asked for. One or two is a "
        f"pocket, not a band — use cut_pocket. The knowledge asks for 8-12 on "
        f"a grip band.")
lo_mm, hi_mm = float({from_z_mm}), float({to_z_mm})
if hi_mm <= lo_mm:
    raise ValueError(
        f"the band runs from z={{lo_mm}} to z={{hi_mm}}, which is no height at "
        f"all — to_z_mm must be above from_z_mm")
bb = body.boundingBox
body_lo, body_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
if hi_mm <= body_lo or lo_mm >= body_hi:
    raise ValueError(
        f"a band spanning z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm lies outside "
        f"{body_name}, which runs z {{body_lo:.1f}}..{{body_hi:.1f}} mm — it "
        f"would cut air and report success")
# R_SURFACE IS READ OFF THE BODY UNLESS THE PLAN STATES IT, exactly as `groove`
# does, and for the reason that action learned by failing against real Fusion:
# the bounding box gives the WIDEST section, which on any tapered body is not
# the section this band lands on. A cut then bites shallower than asked, and a
# raise lands clear of the material and leaves floating ribs.
r_widest = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
               abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
r_surface = ({surface_dia_mm} / 2.0) if {surface_dia_mm} else r_widest
if r_surface > r_widest + 0.05:
    raise ValueError(
        f"you gave {body_name} Ø{{2 * r_surface:.1f}} across the band where it "
        f"is never wider than Ø{{2 * r_widest:.1f}} — read the diameter off "
        f"the state at the height the band actually lands")
fr = {flute_dia_mm} / 2.0
# WHERE THE CUTTER AXIS SITS is the whole of this action's arithmetic, and it
# differs by operation because depth is measured from the SURFACE in the
# direction the operation acts — the same rule `groove` follows.
#   cut:   the cutter's inner edge must reach r_surface - depth
#   raise: the rib's outer edge must reach r_surface + depth
if op == "cut":
    r_axis = r_surface - {depth_mm} + fr
    if r_surface - {depth_mm} <= 0.0:
        raise ValueError(
            f"depth {depth_mm} mm is not less than the radius of {body_name} "
            f"({{r_surface:.1f}} mm), so the flutes would meet at the axis and "
            f"there would be nothing left in the middle")
else:
    r_axis = r_surface + {depth_mm} - fr
    # A RIB STANDING PROUD HAS TO STILL BE TOUCHING. Its inner edge sits at
    # r_axis - fr = r_surface + depth - 2*fr, so once the depth reaches the
    # flute's full diameter the rib has left the surface behind — and a
    # floating rib is a second body, which is `groove`'s own logged failure
    # arriving here. Refused rather than built, because the body-count guard
    # below would catch it only after the solve.
    if {flute_dia_mm} <= {depth_mm}:
        raise ValueError(
            f"a raised flute Ø{flute_dia_mm} mm cannot stand {depth_mm} mm "
            f"proud — its inner edge would sit clear of the surface and the "
            f"ribs would be loose bodies. Make flute_dia_mm larger than "
            f"depth_mm, or cut the band instead of raising it")
# EVERY FLUTE ON ONE SKETCH AND ONE EXTRUDE, rather than a circular pattern.
# That is not a shortcut: `pattern_rectangular` records Fusion's own pattern
# computation returning 6 elements for a 2x1 request on this installation,
# reproduced with no project code in the way. A loop that places each circle
# itself cannot be off by a factor nobody controls, and the profile count
# below is a stronger check than a pattern element count.
pin = root.constructionPlanes.createInput()
pin.setByOffset(root.xYConstructionPlane, val_mm(lo_mm))
sk = root.sketches.add(root.constructionPlanes.add(pin))
for i in range(n):
    a = 2.0 * math.pi * i / n
    # mm() converts ONCE, here. p3d() takes mm and converts itself, so the
    # centre goes in as millimetres and the radius through mm() — nesting the
    # two is the double conversion that built an 8.7 mm mug.
    sk.sketchCurves.sketchCircles.addByCenterRadius(
        p3d(r_axis * math.cos(a), r_axis * math.sin(a)), mm(fr))
# OVERLAPPING FLUTES MERGE INTO FEWER PROFILES, and nothing downstream can see
# it: the volume still moves, the body count still holds, and the part comes
# out with six flutes where twelve were asked for. Fusion answers that question
# exactly, so it is asked before anything is built.
if sk.profiles.count != n:
    raise ValueError(
        f"{{n}} flutes of Ø{flute_dia_mm} mm at r={{r_axis:.1f}} mm overlap "
        f"each other — they formed {{sk.profiles.count}} profile(s), not "
        f"{{n}}. Centre-to-centre spacing there is "
        f"{{2 * math.pi * r_axis / n:.1f}} mm, so reduce flute_dia_mm below "
        f"that or ask for fewer flutes")
profiles = adsk.core.ObjectCollection.create()
for p in sk.profiles:
    profiles.add(p)
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
ext = root.features.extrudeFeatures
inp = ext.createInput(
    profiles,
    adsk.fusion.FeatureOperations.CutFeatureOperation if op == "cut"
    else adsk.fusion.FeatureOperations.JoinFeatureOperation)
inp.setDistanceExtent(False, val_mm(hi_mm - lo_mm))
ext.add(inp)
after_body = root.bRepBodies.itemByName({body_name})
bodies_after = root.bRepBodies.count
print(f"{{op}} {{n}} flutes Ø{flute_dia_mm} mm on {body_name}: "
      f"z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm, {depth_mm} mm off r "
      f"{{r_surface:.1f}} mm; bodies {{bodies_before}} -> {{bodies_after}}")
# THE BODY COUNT FIRST, for `groove`'s reason: once a body has been severed its
# physicalProperties no longer describes the thing that was measured, so a
# volume read after the fact is a number about something else.
if bodies_after != bodies_before:
    raise ValueError(
        f"the band changed the body count from {{bodies_before}} to "
        f"{{bodies_after}}. Cut deeper than the wall it severs the body; "
        f"raised clear of the surface it leaves the ribs loose. Neither shows "
        f"up in the volume. Reduce depth_mm below the wall thickness, or move "
        f"the band onto material that is there")
after = after_body.physicalProperties.volume * 1000 if after_body else 0.0
print(f"volume {{before:.1f}} -> {{after:.1f}} mm3")
if op == "cut" and after >= before:
    raise ValueError(
        "the flutes removed no material — at that radius they sit outside the "
        "surface, so they cut air and reported success")
if op == "raise" and after <= before:
    raise ValueError(
        "the ribs added no material — at that radius they sit inside the "
        "surface, so nothing is standing proud of anything")
# A FLUTE THAT CUT THROUGH THE WALL IS A SLOT, and the volume reads healthier
# the deeper it goes, so it moves the wrong way for this defect. The genus
# answers it exactly: a band cut into a surface changes nothing about how many
# holes go through the part, and one that breaches the cavity adds one per
# flute. This is the rule `cut_pocket` and `clear_void` already carry — a blind
# cut must not change the topology — applied to a blind cut made n times.
genus_after = _genus_of(after_body) if after_body else None
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
if (isinstance(genus_before, int) and isinstance(genus_after, int)
        and genus_after > genus_before):
    raise ValueError(
        f"the flutes went THROUGH {body_name} — the count of holes through "
        f"the part went {{genus_before}} -> {{genus_after}}. They are deeper "
        f"than the wall, so the band has opened the cavity to the outside. "
        f"Reduce depth_mm below the wall thickness")
''',
    ),
    Action(
        id="clear_void",
        purpose="Re-cut a round space that has to stay EMPTY — a vessel's "
                "cavity, a bore, a clearance — so anything that has since "
                "poked into it is removed.",
        planner_note="The general answer to \"will this feature reach into "
                     "the space that must stay clear?\", and the reason a "
                     "plan does not have to derive the answer. Put it AFTER "
                     "the step that could intrude — a handle join, a boss, a "
                     "rib, a lug — naming the void's diameter and the two "
                     "heights it runs between. On geometry that landed "
                     "correctly it removes nothing and says so, so it is "
                     "safe to include either way: that is what makes "
                     "\"overlap deliberately, then trim\" a strategy a plan "
                     "can commit to in advance.",
        expect="the body COUNT is unchanged; the volume either drops by "
               "exactly what had intruded or does not move at all, and BOTH "
               "are a pass",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body whose void is being cleared"),
            Slot("inner_dia_mm", "mm",
                 "diameter of the space that must stay empty. For a shelled "
                 "vessel with a STRAIGHT side that is outer_dia - 2 x wall; "
                 "on a TAPERED side the shell offsets along the surface "
                 "NORMAL, so the interior is outer_dia - 2 x wall / cos(a) "
                 "where a is the taper's own lean — verified against Fusion, "
                 "where the naive subtraction shaved 168.77 mm3 off the wall "
                 "of an ordinary mug and reported it as an intrusion"),
            Slot("from_z_mm", "coord",
                 "height the void starts at — for a vessel, the top of the "
                 "floor, i.e. one wall thickness"),
            Slot("to_z_mm", "coord",
                 "height it ends at. Set this AT or ABOVE the rim for an open "
                 "vessel: past the rim there is only air, so overshooting "
                 "costs nothing and guarantees the cut breaks the surface"),
            # The void of a tapered vessel tapers with it — the SAME mistake
            # this action exists to clean up after, one level down. A single
            # diameter cut into a tapered mug is wider than the wall low down
            # and severs it, which the body-count guard below would catch, but
            # catching it is not the same as being able to express the shape.
            Slot("inner_dia_bottom_mm", "mm",
                 "diameter of the void at from_z_mm. State it whenever the "
                 "body tapers — omit it only for a void with parallel sides",
                 required=False, default=None),
        ),
        template='''\
def _genus_of(_b):
    try:
        _v, _e, _f = _b.vertices.count, _b.edges.count, _b.faces.count
        _l = sum(_x.loops.count for _x in _b.faces)
        try:
            _s = _b.shells.count or 1
        except Exception:
            _s = 1
        _d = 2 * _s - (_v - _e + 2 * _f - _l)
        return _d // 2 if _d >= 0 and _d % 2 == 0 else None
    except Exception:
        return None
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
if {to_z_mm} <= {from_z_mm}:
    raise ValueError(
        f"to_z_mm {to_z_mm} must be above from_z_mm {from_z_mm}")
bb = body.boundingBox
r_top = {inner_dia_mm} / 2.0
_dia_bot = {inner_dia_bottom_mm}
r_bot = (_dia_bot / 2.0) if _dia_bot else r_top
r_outer = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
              abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
# A void as wide as the body is not a void, it is the body. Caught here rather
# than by the body count below, because "I turned the whole mug into air" is
# not a message anyone can act on.
if max(r_top, r_bot) >= r_outer:
    raise ValueError(
        f"a Ø{{2 * max(r_top, r_bot):.1f}} void is not narrower than "
        f"{body_name}, which is Ø{{2 * r_outer:.1f}} at its widest — that "
        f"would cut the part away rather than clear a space inside it")
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
# A VOID IS A SPACE INSIDE THE PART, SO SOMETHING HAS TO BE UNDER IT. Nothing
# here used to say so, and the whole floor of a mug went in one call: a run
# passed from_z_mm=0 on a shelled Ø85 x 95 body, this action cut from the very
# bottom, and the 4 mm floor came away with the handle's overshoot. It printed
# "19882.7 mm3 was sticking into it" — the floor, described as an intrusion —
# and reported success. The body count could not see it (a mug with no bottom
# is still one body) and neither could the volume (a cut is meant to remove
# material). Checked against the body's OWN lowest point rather than a stated
# thickness, so it needs nothing from the caller it could get wrong.
z_bottom = bb.minPoint.z * 10.0
if {from_z_mm} <= z_bottom + 1e-6:
    raise ValueError(
        f"from_z_mm {from_z_mm} is at or below the bottom of {body_name} "
        f"(z={{z_bottom:.2f}}), so this is not a void inside the part — it "
        f"opens the underside and takes the floor with it. A vessel's cavity "
        f"starts at the TOP of its floor: one wall thickness up from the "
        f"base, not at zero. If a bore really is meant to go all the way "
        f"through, `hole` is the action that does that")
print(f"floor left under the void: {{{from_z_mm} - z_bottom:.2f}} mm")
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a height of z is sketch-y of
# MINUS z. The profile runs from the AXIS out to the void's radius, which is
# what makes the revolve a solid cylinder of space rather than a ring.
sk = root.sketches.add(root.xZConstructionPlane)
poly(sk, [(0.0, -{from_z_mm}), (r_bot, -{from_z_mm}),
          (r_top, -{to_z_mm}), (0.0, -{to_z_mm})])
revs = root.features.revolveFeatures
# REMOVING NOTHING IS A LEGITIMATE OUTCOME HERE, and it is the outcome on a
# part that was built correctly — which is the whole point of being able to
# run this unconditionally. Fusion may answer a cut that meets no material by
# raising, so that is caught and REPORTED as the good news it is rather than
# failing the step.
_cut = True
try:
    inp = revs.createInput(profile_of(sk), root.zConstructionAxis,
                           adsk.fusion.FeatureOperations.CutFeatureOperation)
    inp.setAngleExtent(False, val_deg(360))
    revs.add(inp)
except Exception as exc:
    _cut = False
    print(f"the void was already clear — Fusion found nothing to cut "
          f"({{type(exc).__name__}})")
bodies_after = root.bRepBodies.count
after = body.physicalProperties.volume * 1000 if _cut else before
print(f"void Ø{{2 * r_bot:.1f}} at z={from_z_mm} to Ø{{2 * r_top:.1f}} at "
      f"z={to_z_mm}: "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3 "
      f"({{before - after:.1f}} mm3 was sticking into it)")
# THE BODY COUNT FIRST, for the reason `groove` gives: a cut that severs the
# part leaves a healthy-looking volume drop behind it, and after that `body`
# no longer names the thing that was measured.
if bodies_after != bodies_before:
    raise ValueError(
        f"clearing the void changed the body count from {{bodies_before}} to "
        f"{{bodies_after}} — the void is cutting through material that was "
        f"holding the part together. Check inner_dia_mm against the wall")
# AND THE PART MUST NOT HAVE GAINED A HOLE. This is the general form of the
# floor check above: re-cutting a void can only ever remove what intruded INTO
# it, so the part's topology cannot change. A genus that went up means the cut
# broke out of the void and through a wall somewhere — the underside, the
# side, anywhere — and that is invisible to both the body count and the volume.
genus_after = _genus_of(root.bRepBodies.itemByName({body_name}))
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
if (isinstance(genus_before, int) and isinstance(genus_after, int)
        and genus_after > genus_before):
    raise ValueError(
        f"clearing the void opened {{genus_after - genus_before}} new hole(s) "
        f"through {body_name} ({{genus_before}} -> {{genus_after}}). A void "
        f"re-cut can only take back what reached INTO it, so the part's "
        f"topology must not change; a new hole means the cut broke out "
        f"through a wall. Check from_z_mm, to_z_mm and inner_dia_mm against "
        f"the space that is actually meant to be empty")
if before - after <= 1e-6:
    print("nothing had intruded: the space was already empty, which is what "
          "a correctly attached feature leaves behind")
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
