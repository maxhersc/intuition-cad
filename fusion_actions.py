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

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import backend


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
      ``namelist`` a list of identifiers, each validated as ``name`` — given
                either as a JSON array or as one comma-separated string
      ``numlist``  a list of numbers, same two shapes, each validated
      ``points``   an OUTLINE: ``x,y; x,y; ...`` in mm, where a third number on
                a point is the BULGE of the edge leaving it (the sagitta, as
                ``arc_poly`` takes it). Rendered as a list of tuples, so the
                template hands it straight to a loop helper. Until this
                existed no action could express an outline at all: the
                catalog could build a rectangle, a regular N-gon, a circle
                and an obround slot, and nothing else.
      ``selector``  a SELECTOR: one line that picks faces or edges of the
                body by what they are, e.g. ``edges(parallel="z", at="max
                z")`` (kernel/athena_kernel/pick.py). Rendered as a repr'd
                string and read by the kernel with ``ast``, never evaluated,
                so nothing the agent writes becomes code. Its syntax is
                checked where it runs, against the body it selects on.
      ``points3``   a PATH in 3-D: ``x,y,z; x,y,z; ...`` in mm, or a list of
                (x, y, z) triples. Rendered as a list of tuples.
      ``text``  a LABEL a person reads — spaces and punctuation and all. Still
                rendered as a repr'd string, so it is a literal and never
                code, and still refused if it carries a newline or a control
                character, which would break out of the line it is written on.

    The two list kinds exist because a parameter table is genuinely plural and
    the alternative — repeated slots — would put a second shape into the engine
    for one action's benefit. Each element is validated individually, so the
    list kinds are no weaker a guard than the scalar ones.

    BOTH LIST KINDS TAKE A JSON ARRAY AS WELL AS A COMMA-SEPARATED STRING, and
    that is not a convenience. `user_parameters` is step 1 of nearly every
    plan, its `names`/`values_mm` are genuinely plural, and an agent emitting
    JSON writes a plural thing as an array — so `{"names": ["base_dia", ...]}`
    was the natural output and the only one refused. Read as a string it
    stringifies to `"['base_dia', ...]"` and splits into `"['base_dia'"`,
    which is not an identifier, so the step failed on the FIRST element with a
    message about quoting rather than about shape. **23 logged steps died that
    way** — 21 on `names` and 2 on `values_mm` — every one of them the first
    action of a build, at the 50-1000 s a call this endpoint measures. Nothing
    in `_slot_lines` ever said which shape was wanted either, so there was no
    way to get it right except by being told after the fact. `points` had
    accepted both shapes since it landed; this is that precedent applied to
    the two kinds that predate it.
    """

    name: str
    kind: str
    describe: str
    choices: tuple[str, ...] = ()
    required: bool = True
    default: object = None
    #: A slot only Athena's own CAD kernel understands (Fusion is frozen, so a
    #: new capability on an old action is a new slot that Fusion refuses and
    #: never lists). Fusion's template never reads it.
    kernel_only: bool = False
    #: Required on Fusion, omitted on the kernel when a kernel-only slot says
    #: the same thing another way (`open_face` or `open_faces`). The operation
    #: itself refuses a call that gives neither.
    kernel_optional: bool = False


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
    #: A MACRO: given the slot values as Python values, the list of
    #: (action_id, args) it stands for. The rendered script is those actions'
    #: own templates run in order in ONE bridge request, so the add-in rolls
    #: the whole of it back if any piece raises, and every piece keeps the
    #: outcome guards it was proved with. `template` is unused when set.
    expand: object = None
    #: For a macro, every action its expansion may use. On the kernel a macro
    #: the kernel has no operation for runs as those actions, one call each,
    #: and it is available exactly when every one of them is ported — so the
    #: catalog never offers a step one of its pieces cannot perform.
    uses: tuple[str, ...] = ()
    #: FUSION IS FROZEN (MAX-57, CAD_BACKEND.md section 11): an action added
    #: from now on is a kernel operation and nothing else. Set this, give it
    #: an empty `template` and no `expand`, and list it in `KERNEL_PORTED`.
    #: Fusion neither lists nor renders it. `tests/test_fusion_freeze.py` pins
    #: the set of actions that still have a Fusion template.
    kernel_only: bool = False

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

    if slot.kind == "points":
        raw = value
        if isinstance(raw, str):
            groups = [g.strip() for g in raw.split(";") if g.strip()]
            raw = [[n.strip() for n in g.split(",")] for g in groups]
        try:
            items = [tuple(point) for point in raw]
        except TypeError:
            raise ActionError(
                f"`{slot.name}` is an outline ({slot.describe}): give it as "
                f"`x,y; x,y; x,y` in mm, or as a list of (x, y) pairs — got "
                f"{value!r}.") from None
        if len(items) < 3:
            raise ActionError(
                f"`{slot.name}` has {len(items)} point(s); an outline needs at "
                f"least 3 to enclose any area.")
        cleaned: list[tuple[float, ...]] = []
        for index, point in enumerate(items):
            if len(point) not in (2, 3):
                raise ActionError(
                    f"`{slot.name}` point {index} has {len(point)} number(s): "
                    f"every point is `x,y`, or `x,y,bulge` to curve the edge "
                    f"leaving it.")
            try:
                numbers = tuple(float(n) for n in point)
            except (TypeError, ValueError):
                raise ActionError(
                    f"`{slot.name}` point {index} is {point!r}: every "
                    f"coordinate must be a number in millimetres.") from None
            for number in numbers:
                if number != number or number in (float("inf"), float("-inf")):
                    raise ActionError(
                        f"`{slot.name}` point {index} is not finite.")
            cleaned.append(numbers)
        return repr(cleaned)

    if slot.kind == "selector":
        text = str(value).strip()
        if not text:
            raise ActionError(
                f"`{slot.name}` is empty ({slot.describe}) — write a "
                f"selector such as faces(normal=\"+z\").")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            raise ActionError(
                f"`{slot.name}` contains a newline or a control character. "
                f"A selector is one line.")
        if len(text) > 400:
            raise ActionError(
                f"`{slot.name}` is {len(text)} characters; a selector is one "
                f"short line (400 at most).")
        return repr(text)

    if slot.kind == "points3":
        raw = value
        if isinstance(raw, str):
            groups = [g.strip() for g in raw.split(";") if g.strip()]
            raw = [[n.strip() for n in g.split(",")] for g in groups]
        try:
            items = [tuple(point) for point in raw]
        except TypeError:
            raise ActionError(
                f"`{slot.name}` is a path ({slot.describe}): give it as "
                f"`x,y,z; x,y,z` in mm, or as a list of (x, y, z) triples "
                f"— got {value!r}.") from None
        if len(items) < 2:
            raise ActionError(
                f"`{slot.name}` has {len(items)} point(s); a path needs at "
                f"least 2.")
        cleaned3: list[tuple[float, ...]] = []
        for index, point in enumerate(items):
            if len(point) != 3:
                raise ActionError(
                    f"`{slot.name}` point {index} has {len(point)} "
                    f"number(s): every point is `x,y,z` in mm.")
            try:
                numbers = tuple(float(n) for n in point)
            except (TypeError, ValueError):
                raise ActionError(
                    f"`{slot.name}` point {index} is {point!r}: every "
                    f"coordinate must be a number in millimetres.") from None
            if any(n != n or n in (float("inf"), float("-inf"))
                   for n in numbers):
                raise ActionError(
                    f"`{slot.name}` point {index} is not finite.")
            cleaned3.append(numbers)
        return repr(cleaned3)

    if slot.kind == "text":
        label = str(value).strip()
        if not label:
            raise ActionError(
                f"`{slot.name}` is empty ({slot.describe}) — give the words to "
                f"put on the part.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in label):
            raise ActionError(
                f"`{slot.name}` contains a newline or a control character. A "
                f"label is one line of readable text.")
        if len(label) > 64:
            raise ActionError(
                f"`{slot.name}` is {len(label)} characters. A label engraved "
                f"into a part is a few words, not a paragraph — 64 at most.")
        return repr(label)

    if slot.kind == "toothlist":
        # Tooth counts, each a number or a DOUBLE gear's lower/upper pair.
        items = ([str(p).strip() for p in value] if isinstance(value, (list, tuple))
                 else [p.strip() for p in str(value).split(",")])
        items = [p for p in items if p]
        if not items:
            raise ActionError(f"`{slot.name}` is empty ({slot.describe}).")
        for item in items:
            try:
                parts = [float(x) for x in item.split("/")]
            except ValueError:
                parts = []
            if len(parts) not in (1, 2):
                raise ActionError(
                    f"`{slot.name}` entries are tooth counts, or lower/upper "
                    f"pairs for a double gear ({slot.describe}); {item!r} is "
                    f"neither.")
        return repr(",".join(items))

    if slot.kind in ("namelist", "numlist"):
        # A JSON array or a comma-separated string, the two shapes `points`
        # already takes. `str(["a", "b"]).split(",")` yields `"['a'"`, so
        # without this branch the array form fails on its first element with a
        # message about quoting rather than about shape.
        if isinstance(value, (list, tuple)):
            items = [str(part).strip() for part in value if str(part).strip()]
        else:
            items = [part.strip() for part in str(value).split(",")
                     if part.strip()]
        if not items:
            raise ActionError(
                f"`{slot.name}` is empty ({slot.describe}) — give a "
                f"list, either as [\"a\", \"b\"] or as \"a,b\".")
        for item in items:
            if slot.kind == "numlist":
                try:
                    float(item)
                except ValueError:
                    raise ActionError(
                        f"`{slot.name}` is a list of NUMBERS "
                        f"({slot.describe}); {item!r} is not one. Give it as "
                        f"[1, 2, 3] or as \"1,2,3\".") from None
            elif not _IDENTIFIER.match(item):
                raise ActionError(
                    f"`{slot.name}` is a list of NAMES "
                    f"({slot.describe}); {item!r} is not one. Give it as "
                    f"[\"a\", \"b\"] or as \"a,b\".")
        return repr(",".join(items))

    text = str(value)
    if not _IDENTIFIER.match(text):
        raise ActionError(
            f"`{slot.name}` must be a plain name ({slot.describe}), got "
            f"{text!r}.")
    return repr(text)


#: A slot name a builder writes for one this catalog spells differently, where
#: the meaning is EXACTLY the same. Each was a refusal in the record, and each
#: refusal is a model call spent being told a spelling.
SLOT_ALIASES = {
    "diameter_mm": "dia_mm",
    "side_count": "sides", "num_sides": "sides", "n_sides": "sides",
    "body": "body_name", "name": "body_name",
    # `combine` names its two bodies differently from every other action, and
    # a builder reaching for it outside the plan's marked actions sees only its
    # index line: 2026-10-10 sent `body_name` and `tool_body_name`. Applied
    # only to an action that has no `body_name` and does have the target.
    "body_name": "target_body", "target_body_name": "target_body",
    "target": "target_body", "tool_body_name": "tool_body", "tool": "tool_body",
    # A base height by any other name (`base_mm`, 2026-10-10).
    "base_mm": "base_z_mm", "base_z": "base_z_mm", "z_base_mm": "base_z_mm",
}

#: A slot an action does not have, given the value that slot would mean
#: "nothing" on the actions that do have it. Square corners are what an action
#: with no corner radius already makes, so `corner_r_mm: 0` on one is a
#: restatement of its default, not a request — 2026-10-10 sent it to
#: `slot_cut` and was refused for it.
NOOP_SLOTS = {"corner_r_mm": 0}

#: Actions that go straight through along Z, so a Z centre cannot change what
#: they do. `hole` was sent `center_z_mm` three times on 2026-10-10 alone, each
#: one a refusal and a model call.
THROUGH_Z = ("hole",)


#: A face named by the axis it looks along, for an action that names faces by
#: word. The plan, the design intent and the spec all say "-Y"; `face_pocket`
#: says "front", and refused "-Y" outright (20261011_041913) — one model call
#: spent on a spelling. The mapping is the one the action's own template
#: turns a word back into: front looks along -Y, right along +X.
FACE_BY_AXIS = {"+z": "top", "-z": "bottom", "-y": "front", "+y": "back",
                "-x": "left", "+x": "right"}


def normalise_args(action: Action, args: dict) -> dict:
    """*args* with the slips whose meaning is certain repaired.

    SPELLING IS NOT A DESIGN DECISION, and the record pays a model call for
    each one: `rod` given `diameter_mm` (twice in 20261008_091621),
    `delete_bodies` given `body_name` (three times), `axis` 'X' for 'x',
    `through` 'False' for 'no', and `extrude_rectangle` given `center_z_mm`
    (twice in 20261008_181909). Each of these has exactly one meaning, so it is
    rewritten here rather than refused:

      * an alias in `SLOT_ALIASES`, onto a slot the action has and was not given;
      * `body_name` for an action whose slot is `body_names`, as a list of one;
      * an enum in the wrong case, and a yes/no enum given a boolean;
      * a face named by the axis it looks along (`FACE_BY_AXIS`): '-Y' is
        `front`, exactly as the action's template reads it back;
      * `center_z_mm` for a body-maker that stands on `base_z_mm`, as the base
        that centre implies (centre - height/2), when both are numbers;
      * `radius_mm` for an action that takes `dia_mm`, or a polygon's
        `across_mm` measured across its corners.

    And a slot the action does not have, given the value that means "nothing"
    on the actions that do (`NOOP_SLOTS`), is dropped.

    Anything else, or any case where the target slot was ALSO given, is left
    alone for `render` to refuse as before: two values for one slot is a
    conflict, and choosing between them would be a guess.
    """
    if not isinstance(args, dict):
        return args
    names = {slot.name for slot in action.slots}
    out = dict(args)

    def take(old, new, value=None):
        if old in out and old not in names and new in names and new not in out:
            out[new] = out.pop(old) if value is None else value
            if value is not None:
                out.pop(old, None)

    for old, new in SLOT_ALIASES.items():
        take(old, new)
    if action.id in THROUGH_Z and "center_z_mm" not in names:
        out.pop("center_z_mm", None)
    for slot_name, nothing in NOOP_SLOTS.items():
        if slot_name in out and slot_name not in names:
            try:
                if float(out[slot_name]) == nothing:
                    out.pop(slot_name)
            except (TypeError, ValueError):
                pass
    if ("body_name" in out and "body_name" not in names
            and "body_names" in names and "body_names" not in out):
        value = out.pop("body_name")
        out["body_names"] = value if isinstance(value, list) else [value]

    def number(v):
        if isinstance(v, bool):
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    if "center_z_mm" in out and "center_z_mm" not in names \
            and "base_z_mm" in names and "base_z_mm" not in out:
        c, h = number(out["center_z_mm"]), number(out.get("height_mm"))
        if c is not None and h is not None:
            out.pop("center_z_mm")
            out["base_z_mm"] = round(c - h / 2.0, 6)
    if "radius_mm" in out and "radius_mm" not in names:
        r = number(out["radius_mm"])
        if r is not None and "dia_mm" in names and "dia_mm" not in out:
            out.pop("radius_mm")
            out["dia_mm"] = 2.0 * r
        elif (r is not None and "across_mm" in names and "across_mm" not in out
                and out.get("measured_across", "corners") == "corners"):
            out.pop("radius_mm")
            out["across_mm"] = 2.0 * r
            out["measured_across"] = "corners"

    for slot in action.slots:
        if slot.kind != "enum" or slot.name not in out:
            continue
        value = out[slot.name]
        if set(slot.choices) == {"yes", "no"}:
            if value is True or str(value).strip().lower() in ("true", "1"):
                out[slot.name] = "yes"
                continue
            if value is False or str(value).strip().lower() in ("false", "0"):
                out[slot.name] = "no"
                continue
        if isinstance(value, str) and value not in slot.choices:
            folded = [c for c in slot.choices
                      if c.lower() == value.strip().lower()]
            if len(folded) == 1:
                out[slot.name] = folded[0]
            elif set(FACE_BY_AXIS.values()) <= set(slot.choices):
                axis = re.sub(r"\s+|face$", "", value.strip().lower())
                axis = {"x+": "+x", "x-": "-x", "y+": "+y", "y-": "-y",
                        "z+": "+z", "z-": "-z"}.get(axis, axis)
                if axis in FACE_BY_AXIS:
                    out[slot.name] = FACE_BY_AXIS[axis]
    return out


def _slot_hints(action: Action, unknown: list[str], known: set[str]) -> str:
    """For each slot that is not this action's, where it came from.

    A builder that names a slot an action lacks is almost always carrying it
    over from another action (20261012_204700 sent `radial_ribs`' heights and
    thickness to `flute_band`, was told which slots `flute_band` has, fixed two
    of the three and sent `thickness_mm` again). Naming the action it belongs
    to, or the nearest real slot, is the part the bare list does not say.
    """
    import difflib
    hints = []
    for name in unknown:
        owners = [a.id for a in ACTIONS
                  if a.id != action.id and name in {s.name for s in a.slots}]
        close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.6)
        if owners:
            owned = ", ".join(f"`{o}`" for o in owners[:3])
            hints.append(f"`{name}` is a slot of {owned}, not of "
                         f"`{action.id}` — leave it out or choose the action "
                         f"it belongs to")
        elif close:
            hints.append(f"`{name}` is not a slot; did you mean `{close[0]}`?")
        else:
            hints.append(f"`{name}` is not a slot of any action — drop it")
    if not hints:
        return ""
    text = "; ".join(hints)
    return " " + text + ("" if text.endswith("?") else ".")


def render(action: Action, args: dict) -> str:
    """The Fusion script for *action* with *args* filled in.

    Raises ActionError with a message written FOR THE BUILDER — it is handed
    straight back as the step's failure, and the builder's next move depends on
    knowing which slot was wrong and what it wanted.
    """
    if action.kernel_only and not backend.is_kernel():
        raise ActionError(
            f"`{action.id}` exists only on Athena's own CAD kernel. Fusion is "
            f"frozen and has no template for it; build this step another way.")
    if not isinstance(args, dict):
        raise ActionError(f"`args` must be an object of slot values, got "
                          f"{type(args).__name__}.")
    args = normalise_args(action, args)

    known = {slot.name for slot in action.slots}
    unknown = sorted(set(args) - known)
    if unknown:
        raise ActionError(
            f"`{action.id}` has no slot {', '.join(unknown)}. Its slots are: "
            + ", ".join(sorted(known)) + "." + _slot_hints(action, unknown, known))

    values: dict[str, str] = {}
    missing: list[str] = []
    for slot in action.slots:
        if slot.name in args and args[slot.name] is not None:
            if slot.kernel_only and not backend.is_kernel():
                raise ActionError(
                    f"`{slot.name}` of `{action.id}` exists only on Athena's "
                    f"own CAD kernel. Fusion is frozen and cannot read it; "
                    f"state the step with the slots Fusion has.")
            values[slot.name] = _render_value(slot, args[slot.name])
        elif slot.required and not (slot.kernel_optional
                                    and backend.is_kernel()):
            missing.append(f"{slot.name} ({slot.describe})")
        else:
            values[slot.name] = repr(slot.default)
    if missing:
        raise ActionError(f"`{action.id}` is missing: " + "; ".join(missing))

    if backend.is_kernel():
        if action.id in KERNEL_PORTED or action.expand is None:
            return _kernel_call(action, values)
        return _kernel_macro(action, values)

    if action.expand is not None:
        import ast as _ast
        raw = {k: _ast.literal_eval(v) for k, v in values.items()}
        steps = action.expand(raw)
        parts = []
        for index, (sub_id, sub_args) in enumerate(steps, start=1):
            if sub_id == "__check__":
                # A guard the macro needs that no catalog action states — run
                # in the same request, before the pieces that depend on it.
                parts.append(sub_args)
                continue
            # A piece that runs only when a condition computed IN FUSION holds
            # — `assemble_gears` links a pair only if its gears turn out to
            # mesh, which is known from their stamps and not from the plan.
            cond = None
            if isinstance(sub_args, dict) and "__if__" in sub_args:
                sub_args = dict(sub_args)
                cond = sub_args.pop("__if__")
            sub = get(sub_id)
            if sub is None or sub.expand is not None:
                raise ActionError(
                    f"`{action.id}` expanded to `{sub_id}`, which is not a "
                    f"plain catalog action. This is a catalog bug.")
            try:
                body = render(sub, sub_args)
            except ActionError as exc:
                raise ActionError(
                    f"`{action.id}` part {index} ({sub_id}): {exc}") from None
            if cond is not None:
                import textwrap as _tw
                body = (f"if {cond}:\n" + _tw.indent(body, "    ")
                        + f"\nelse:\n    print('   (skipped: {sub_id} not "
                          f"needed here)')")
            parts.append(f"print('── {action.id} {index}/{len(steps)}: "
                         f"{sub_id}')\n" + body)
        return "\n".join(parts)

    try:
        return action.template.format(**values)
    except KeyError as exc:  # a template referencing a slot that is not declared
        raise ActionError(
            f"`{action.id}` template references undeclared slot {exc}. This is "
            f"a catalog bug, not yours — report it and build the step another "
            f"way.") from None


#: The actions Athena's own kernel can perform (`kernel/athena_kernel/ops.py`).
#:
#: On the kernel backend THIS is the catalog: `ids()`, `get()` and all three
#: views show these and nothing else, so a plan cannot name an action the
#: kernel has not got, the gate blocks one that does, and the builder is never
#: shown a slot list it cannot use. It grows as the actions are ported, and
#: `tests/test_kernel.py` holds it equal to what the running kernel reports.
KERNEL_PORTED = frozenset({
    "user_parameters", "revolve_profile", "extrude_rectangle", "shell_body",
    "sweep", "extrude_profile", "revolve_section", "loft_sections", "drill",
    "mirror", "transform", "split", "pattern_along", "offset_body", "thicken",
    "draft", "text_on_face",
    "sweep_handle", "fillet_edges", "chamfer_edges", "hole", "cut_pocket",
    "clear_void", "combine", "delete_bodies",
    "revolve_curved_profile", "revolve_outline", "extrude_outline",
    "extrude_polygon", "extrude_ellipse", "loft", "rod", "face_pocket",
    "counterbore", "slot_cut", "groove", "pattern_circular",
    "pattern_rectangular",
    "flute_band", "perforate_surface", "radial_ribs", "angled_cut",
    "emboss_text",
    "make_component", "unfile_component", "joint", "joint_limit",
    "pin_socket", "hinge",
    "spur_gear", "stack_gear", "motion_link", "gear_train", "assemble_gears",
})


def _kernel_call(action: Action, values: dict[str, str]) -> str:
    """*action* as ONE call into the kernel's operation of the same name.

    On the kernel an action is a function with its outcome guards in real,
    tested code, not a script template: the slot values, already validated and
    rendered as literals above, become its keyword arguments. Nothing the
    builder wrote is spliced in as code.
    """
    if action.id not in KERNEL_PORTED:
        raise ActionError(
            f"`{action.id}` is not available on the CAD kernel yet. The "
            f"actions it has are: {', '.join(sorted(KERNEL_PORTED))}.")
    args = ", ".join(f"{name}={literal}" for name, literal in values.items())
    return f"ops.{action.id}({args})"


def _kernel_macro(action: Action, values: dict[str, str]) -> str:
    """A macro the kernel has no operation for, as ONE call per piece.

    The same expansion Fusion runs, so the arithmetic exists once: each piece
    is validated and rendered like any other action and becomes a call into
    the kernel's operation of that name, outcome guards and all. The script
    runs in one transaction, so a piece that raises leaves nothing behind —
    the same all-or-nothing the add-in gives the Fusion rendering.

    The Fusion-only escapes a macro can carry, `__check__` and `__if__`, are
    Fusion code and have no kernel meaning; a macro using one has to be ported
    as an operation of its own, the way `gear_train` was.
    """
    import ast as _ast
    if not kernel_has(action):
        raise ActionError(
            f"`{action.id}` is not available on the CAD kernel yet. The "
            f"actions it has are: {', '.join(ids())}.")
    raw = {k: _ast.literal_eval(v) for k, v in values.items()}
    calls = []
    for index, (sub_id, sub_args) in enumerate(action.expand(raw), start=1):
        if (sub_id == "__check__" or sub_id not in action.uses
                or (isinstance(sub_args, dict) and "__if__" in sub_args)):
            raise ActionError(
                f"`{action.id}` expanded to `{sub_id}`, which the kernel "
                f"cannot run as part of a macro. This is a catalog bug.")
        try:
            calls.append(render(_BY_ID[sub_id], sub_args))
        except ActionError as exc:
            raise ActionError(
                f"`{action.id}` part {index} ({sub_id}): {exc}") from None
    return "\n".join(calls)


def kernel_has(action: Action) -> bool:
    """Whether the kernel can perform *action*: an operation of its own, or
    a macro every one of whose pieces it has."""
    if action.id in KERNEL_PORTED:
        return True
    return (action.expand is not None and bool(action.uses)
            and set(action.uses) <= KERNEL_PORTED)


def available() -> tuple[Action, ...]:
    """The catalog as the active backend has it."""
    if backend.is_kernel():
        return tuple(a for a in ACTIONS if kernel_has(a))
    return tuple(a for a in ACTIONS if not a.kernel_only)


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
             # Every clause below is a mechanism that exists, and each was
             # added after this paragraph was first written — the gate check,
             # then the recipe/topic trim, then `run_actions`. A planner told
             # marking is worth doing has to be told what it is worth, or the
             # instruction is an exhortation and reads like one.
             "MARKING A STEP IS WORTH DOING THREE TIMES OVER, and the third "
             "is the one that decides whether the run finishes at all. The "
             "design gate checks the action exists before anything is built, "
             "so a step that cannot be performed is caught without spending a "
             "build step on it. The builder is sent the full slot detail for "
             "the actions you name and a single line for the rest — a plan "
             "that marks its handful of actions sends the builder about half "
             "the prompt the same plan sends in prose. And CONSECUTIVE marked steps are run "
             "TOGETHER in one model call instead of one call each; a model "
             "call is the slowest thing in this system by two orders of "
             "magnitude, and it is what these runs actually run out of. So "
             "mark every step the catalog covers, and keep marked steps that "
             "belong together next to each other in the plan.",
             "An operation that is NOT on this list cannot be built: the "
             "builder runs these actions and writes no Fusion code, so a step "
             "none of them covers is sent back to you. Do not invent an action "
             "name for it; reach the form with the actions listed.", ""]
    for action in available():
        lines.append(f"  [{action.id}] {action.purpose}")
        if action.planner_note:
            lines.append(f"      {action.planner_note}")
        # The planner is shown no slots, so the one slot that decides WHERE a
        # solid stands was invisible to it — and every hinge plan on record
        # built its lid at z=0, inside the base, then asked for it to be
        # "positioned" by a step nothing in this catalog performs. Derived
        # from the slot, so a body-maker that gains `base_z_mm` later is
        # described the day it lands.
        if "body" in action.tags and any(s.name == "base_z_mm"
                                         for s in action.slots):
            lines.append(f"      {STANDS_AT_LINE}")
    return "\n".join(lines)


#: The sentence every body-maker with a `base_z_mm` slot carries into the
#: planner's view. One constant, so the planner prompt, the tests and the
#: gate's move-step finding quote the same text.
STANDS_AT_LINE = ("STARTS AT A HEIGHT YOU STATE (base_z_mm), not only at z=0: "
                  "a piece that sits ON another is built AT that piece's top, "
                  "in the step that makes it. Nothing here moves a body after "
                  "it is made.")


def _slot_lines(action: Action) -> list[str]:
    """The fill-in-the-blanks detail for one action."""
    lines = []
    for slot in action.slots:
        if slot.kernel_only and not backend.is_kernel():
            continue
        unit = {"mm": " mm", "coord": " mm", "deg": " degrees", "num": "",
                "name": "", "enum": ""}.get(slot.kind, "")
        detail = slot.describe + unit
        # The SHAPE of a list slot, which nothing here used to state — so the
        # array form was the natural thing to send and the only one refused.
        if slot.kind in ("namelist", "numlist"):
            detail += (' — a list, either ["a", "b"] or "a,b"'
                       if slot.kind == "namelist"
                       else ' — a list, either [1, 2] or "1,2"')
        if slot.kind == "toothlist":
            detail += ' — a list, either [20, "40/15"] or "20,40/15"'
        if slot.kind == "enum":
            detail += f" — one of: {', '.join(slot.choices)}"
        if slot.kind == "selector":
            detail += ' — one line; see SELECTORS below'
        if slot.kind == "points3":
            detail += ' — a path: "x,y,z; x,y,z" or a list of (x, y, z)'
        if not slot.required:
            detail += f" (optional, default {slot.default!r})"
        elif slot.kernel_optional and backend.is_kernel():
            detail += " (optional here: give this or its selector slot)"
        lines.append(f"      {slot.name}: {detail}")
    if action.expect:
        lines.append(f"      AFTERWARDS: {action.expect}")
    return lines


#: Where an action looks for the thing it works on, derived from its own
#: template rather than declared. `make_component` moves a body out of the
#: root, so an action reading `root.bRepBodies` has to run BEFORE the filing
#: and one reading `occurrences` has to run after — which is the fact
#: 20260911_152344's reviewer had backwards twice, telling the planner to
#: "move the [joint] and [joint_limit] steps before the [make_component]
#: steps" when a joint connects components and can do no such thing.
_SCOPE_LEGEND = (
    "  (new)    builds a body from nothing — no existing body needed\n"
    "  (root)   finds its body LOOSE IN THE ROOT, so it must run BEFORE the\n"
    "           [make_component] step that files that body\n"
    "  (part)   works on FILED parts, so it must run AFTER [make_component]\n"
    "  (joint)  works on a joint some earlier step already made\n"
    "  (door)   moves bodies between the root and a part\n")


def action_scope(action: "Action") -> str:
    """`new` / `root` / `part` / `joint` / `door` — read off the template."""
    if action.id in ("make_component", "unfile_component"):
        return "door"
    template = action.template
    if "occurrences" in template:
        return "part"
    if "root.joints" in template or "joints.add" in template:
        return "joint"
    if "root.bRepBodies" in template:
        return "root"
    return "new"


def _applied_defaults(action: "Action") -> str:
    """The optional slots this action fills in for itself, as `name=value`.

    A DEFAULT IS EXACTLY "WHAT THE ACTION ALREADY DOES FOR YOU", which is the
    one thing a reviewer kept asking a planner to add by hand. All three of
    20260911_152344's verdicts objected that "the hinge is created with no
    clearance ... add a 0.35 mm clearance per side", and `hinge`'s own
    `clearance_mm` slot defaults to 0.35 — the same number. The planner
    complied twice on a plan that was already correct.

    A DEFAULT OF ZERO IS LEFT OUT, and that is the point rather than a
    filter: `base_z_mm=0.0`, `corner_r_mm=0.0`, `rotate_deg=0.0` all mean the
    action does NOTHING unless asked, so listing them would say the opposite
    of what this line is for and add sixteen entries of noise.
    """
    shown = [f"{s.name}={s.default}" for s in action.slots
             if not s.required and s.default not in (None, "", 0.0)]
    return ", ".join(shown)


def reviewer_view() -> str:
    """What the DESIGN GATE is shown: what exists, where it looks, what it
    already does.

    THE REVIEWER HAD NEVER SEEN THE CATALOG. It reads the plan — markers and
    all — and judges it, while `planner_view` and `builder_view` went to the
    other two stages and nothing went to this one. Measured over the 104
    designReviewAgent verdicts in the logged record: they name an action 36
    times, and 6 of those name an action that does not exist — [translate]
    twice, [cylinder] twice, [extrude_cylinder], [join]. The planner follows
    that advice, and `_action_findings` then BLOCKS the plan for the invented
    marker, so an invented action costs a whole gate round.

    DERIVED, never declared. Purpose, scope and defaults all come off the
    action itself, so a new action is covered the day it lands and none of
    this can go stale — the bargain `planner_view` and `PROPORTION_BANDS`
    already make. There is no new hand-maintained field.

    THE PLANNER NOTES ARE HERE, AND THEY WERE NOT AT FIRST. This shipped
    without them on a size argument — 17,155 characters against 6,122 for
    everything else — with the stated condition "add them when a verdict is
    wrong in a way a note would have answered, not before". The first live run
    on this view (20260912_002353) met that condition TWICE in two rounds, so
    they are in:

      - Round 1 asked for "[cut_pocket] (or [slot_cut]) on the Lid front face
        (Y = 0)". `cut_pocket`'s PURPOSE says "into the top of a body" — the
        fact was there and read straight past; its NOTE says "CUTS A RECTANGLE
        DOWN INTO THE TOP FACE, and nowhere else" in capitals and routes to
        [face_pocket]. The planner complied, `_pocket_reach_findings` blocked
        the plan, and the round was spent.
      - Round 2 asked to "move the [fillet_edges] steps to after the hinge",
        which is the order the first live hinge stalled on. That fact is in
        `hinge`'s note — "BREAK BOTH PARTS' EDGES FIRST" — and appears NOWHERE
        in a purpose line, so this view could not have prevented it at all.

    So the sizing rule this reversed is worth stating: a one-line purpose says
    what an action IS FOR, and every wrong verdict here turned on what an
    action CANNOT DO. Those live in the notes, which is also where this
    project has been careful to put them — several notes were rewritten
    specifically to LEAD with the limitation.

    THE GATE NOW SEES WHAT THE PLANNER SAW, plus the two things the planner
    does not need: the scope tag and the defaults. That is the shape to keep.
    """
    lines = [
        "These are the ONLY actions this system has. A plan step names one in "
        "brackets — `2. [shell_body] Shell the body, wall 3.5 mm`.",
        "",
        "DO NOT ASK FOR AN ACTION THAT IS NOT ON THIS LIST. Past reviews have "
        "asked for [translate], [cylinder], [extrude_cylinder] and [join], and "
        "none of them exists; the planner followed the advice and the plan was "
        "then refused for naming an action that is not real. If a step needs an "
        "operation this list does not cover, say so in plain words: the builder "
        "runs only these actions, so the plan has to reach that form with "
        "the ones listed.",
        "",
        "DO NOT ASK FOR SOMETHING AN ACTION ALREADY DOES. The `already "
        "applies` line under an action is what it fills in for itself when the "
        "plan says nothing, so asking the plan to add it by hand is asking for "
        "a change that alters nothing.",
        "",
        "ORDER IS DECIDED BY WHERE AN ACTION LOOKS:",
        _SCOPE_LEGEND,
    ]
    for action in available():
        lines.append(f"  [{action.id}] ({action_scope(action)}) "
                     f"{action.purpose}")
        # THE LIMITS LIVE HERE, not in the purpose line — see the docstring
        # for the two verdicts in 20260912_002353 that turned on exactly that.
        if action.planner_note:
            lines.append(f"      {action.planner_note}")
        applied = _applied_defaults(action)
        if applied:
            lines.append(f"      already applies: {applied}")
    return "\n".join(lines)


#: Shown to the builder, on the kernel, after any action that has a selector
#: slot. Hand-written because the catalog cannot import the kernel; a test
#: reads `pick.FILTERS` from the running kernel and demands every filter
#: appears here.
SELECTOR_GUIDE = (
    "SELECTORS pick faces or edges by what they ARE, resolved against the "
    "body as it is now, never by index. One line: faces(...), edges(...) or "
    "bodies(...) with named filters, ANDed in the order written. A selector "
    "that matches nothing is refused and says which filter emptied it; add "
    "count=N to be refused when it matches another number.\n"
    "    faces: normal (\"+z\", \"-x\", \"x\", \"top\", (x,y,z)), axis, at "
    "(\"max z\", \"z=12.5\"), reaches, within (x0,y0,z0,x1,y1,z1), nearest "
    "(x,y,z), area ((lo,hi) or a number), kind (plane, cylinder, cone, "
    "sphere, torus, bspline), dia, concave (True: a bore), adjacent_to "
    "(another selector), made_by (a step number or a feature name such as "
    "\"ShellFeature\"; the operation that made or last reshaped the face)\n"
    "    edges: parallel, perpendicular, axis, at, reaches, within, nearest, "
    "length, kind (line, circle, ...), dia, closed, smooth (False drops the "
    "seams of a round already there), of (faces whose edges), between "
    "((faces A, faces B): the edges they share)\n"
    "    bodies: name (\"Lid*\"), volume, within, nearest, at, part\n"
    "    combine with `-` (without), `|`, `&`. Options: count, tol, tol_deg.\n"
    "    e.g. edges(of=faces(normal=\"+z\"), kind=\"line\", count=4)   "
    "faces(kind=\"cylinder\", concave=True, dia=6)   "
    "edges(between=(faces(at=\"max z\"), faces(kind=\"cylinder\")))")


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
    known = {a.id for a in available()}
    wanted = known if focus is None else {a for a in focus if a in known}
    lines = []
    for action in available():
        lines.append(f"  [{action.id}] {action.purpose}")
        if action.id in wanted:
            lines.extend(_slot_lines(action))
    if backend.is_kernel() and any(
            s.kind == "selector" for a in available() if a.id in wanted
            for s in a.slots):
        lines.append("")
        lines.append("  " + SELECTOR_GUIDE)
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
#: view. An agent whose instructions do not contain it (any agent but geometryAgent) is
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
    return {a for a in found if get(a) is not None}


#: `[action_id]` as a plan step names it.
STEP_ACTION = re.compile(r"\[([a-z][a-z0-9_]*)\]")


def actions_named(step: str) -> list[str]:
    """Every action id a plan step names, in order.

    NAMES, not PERFORMS. A step that explains itself — "[joint] ... along the
    hinge axis (as generated by the [hinge] action)" — names two. Use
    `step_action` for the one the step actually runs; this is for the rare
    caller that genuinely wants every mention, and each one says why.
    """
    return STEP_ACTION.findall(step or "")


def step_action(step: str) -> str | None:
    """The action a plan step PERFORMS: its FIRST marker, or None if unmarked.

    A CHECK THAT ASKS "WHAT DOES THIS STEP DO" MUST USE THIS, never
    `actions_named`. The plan format is `N. [action] description`, so the
    leading marker is the step's own action and every later one is prose
    citing another step — and a check reading the whole list judges a step by
    an action it merely mentions.

    That is not hypothetical. 20260911_152344's plan wrote "[joint] Create a
    revolute joint ... along the hinge axis (as generated by the [hinge]
    action)" — the wording `hinge`'s own note asks for — and
    `_filing_order_findings` read it as a [hinge] on filed parts. The
    reviewer turned that false note into "move the [joint] before
    [make_component]", which cannot run, and the planner complied.

    FIRST rather than LEADING-ANCHORED, and that is measured rather than
    assumed: across all 891 plan steps in the logged record, 669 carry a
    marker, exactly 3 name more than one (all three the step above), and the
    first marker is the leading one on every single step — 0 disagreements.
    A leading anchor would buy nothing and would go silent on any plan that
    words its steps differently.
    """
    named = actions_named(step)
    return named[0] if named else None


#: The four sides `hinge` accepts, and which way its lid swings on each.
HINGE_EDGES = ("min_y", "max_y", "min_x", "max_x")


def hinge_opens_positive(edge: str) -> bool | None:
    """Does a `hinge` on *edge* open at POSITIVE joint angles?

    TRUE ONLY IF THE LID IS THE JOINT'S FIRST PART, and that precondition is
    the whole of what went wrong here. Fusion turns a revolute joint's FIRST
    geometry relative to its second, so the sign is a function of the edge AND
    of which part moves — not of the edge alone, which is how this was stated
    for months. `hinge` therefore tells the builder to name the lid first.

    THE SECOND STATEMENT OF A FACT THE TEMPLATE ALSO MAKES, and deliberately
    so. The `hinge` template computes `opens_positive = (s < 0) if along == 0
    else (s > 0)` and prints it for the builder to act on; nothing could
    compare a plan's `[joint_limit]` against that, because a plan is written
    before anything has printed. This is the same arithmetic in a form the
    gate can run — and `test_actions` EXECUTES the rendered template on all
    four sides and requires the two to agree, so they cannot drift.

    THAT AGREEMENT IS NOT EVIDENCE, and mistaking it for evidence is how a
    reversed hinge shipped. Both statements are the same expression, so the
    check only ever proved the expression equals itself; no test drove a
    joint. The note here used to read "measured live on 2026-09-10, all four
    sides, with the base as the joint's first part" — and a joint built that
    way inverts every one of these four answers.

    Measured live 2026-09-18 by DRIVING the joint and reading the lid's own
    bounding box, all four sides, both orders: lid-first agrees with this
    function 4 of 4, base-first contradicts it 4 of 4. `fusion_selftest.py`'s
    "a hinge that opens the way the sign says" group is that measurement, kept
    as a standing check.

    `None` for anything that is not one of the four sides, so a caller that
    could not tell which side a plan meant says nothing at all.
    """
    if edge not in HINGE_EDGES:
        return None
    along = 0 if edge in ("min_y", "max_y") else 1
    s = -1.0 if edge.startswith("min") else 1.0
    return (s < 0) if along == 0 else (s > 0)


#: The declared escape hatch for a step this catalog genuinely cannot build
#: (a helical thread, text wrapped onto a curved face, a cut on a revolved
#: side) — not a real action id. `focus_from_plan` already drops anything
#: outside `_BY_ID` on its own, so this needs no special-casing there; the
#: one place it matters is `_action_findings` in design_checks.py, which must
#: not read it as an INVENTED action rather than a deliberate opt-out.
MANUAL_MARKER = "manual"


def get(action_id: str) -> Action | None:
    action = _BY_ID.get(action_id)
    if action is None:
        return None
    if backend.is_kernel():
        return action if kernel_has(action) else None
    return None if action.kernel_only else action


def ids() -> list[str]:
    return [a.id for a in available()]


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

#: Two helpers the extrude body-makers share. Doubled braces: this is spliced
#: into a template before `.format`.
#:
#: `_lift` STARTS an extrude at a height instead of sketching on an offset
#: construction plane — one feature fewer for every raised body, probed live on
#: 2026-10-09 (a sketch on XY extruded from 20 mm lands z 20..25, and a cut
#: started that way removes exactly its volume).
#:
#: `_into` adds a JOIN or CUT extrude scoped to one existing body and checks it
#: did what it says, which is what `rod` checks: the body count unchanged, a
#: cut removed something, a join added something and did not merely touch.
EXTRUDE_FN = """\
def _lift(_inp, _z):
    if _z:
        _inp.startExtent = adsk.fusion.OffsetStartDefinition.create(val_mm(_z))


def _into(_ext, _inp, _target, _name, _op, _full, _where):
    _inp.participantBodies = [_target]
    _count = root.bRepBodies.count
    _before = _target.physicalProperties.volume * 1000
    _ext.add(_inp)
    _moved = _target.physicalProperties.volume * 1000 - _before
    _tb = _target.boundingBox
    _span = (f"{{_name}} spans x {{_tb.minPoint.x * 10:.1f}}.."
             f"{{_tb.maxPoint.x * 10:.1f}}, y {{_tb.minPoint.y * 10:.1f}}.."
             f"{{_tb.maxPoint.y * 10:.1f}}, z {{_tb.minPoint.z * 10:.1f}}.."
             f"{{_tb.maxPoint.z * 10:.1f}} mm")
    print(f"{{_op}} on {{_name}}: volume {{_before:.1f}} -> "
          f"{{_before + _moved:.1f}} mm3 (the shape alone is {{_full:.1f}}), "
          f"{{_where}}")
    if root.bRepBodies.count != _count:
        raise ValueError(
            f"the body count went {{_count}} -> {{root.bRepBodies.count}}: a "
            f"{{_op}} must leave it unchanged. A join that does not overlap "
            f"{{_name}} leaves the shape loose; a cut right across it severs "
            f"it. {{_span}}")
    if _op == "cut" and not 1e-6 < -_moved <= _full * 1.001:
        raise ValueError(
            f"the cut removed nothing: the shape does not overlap {{_name}}. "
            f"{{_span}}")
    if _op == "join" and not 1e-6 < _moved:
        raise ValueError(
            f"the join added nothing: the shape lies wholly inside {{_name}} "
            f"already. {{_span}}")
    if _op == "join" and _moved >= 0.999 * _full:
        raise ValueError(
            f"the join added the whole shape ({{_moved:.1f}} mm3): it only "
            f"touches {{_name}}, so the two share no material. Run it INTO the "
            f"body. {{_span}}")
    return _target
"""


#: The add-in's own arc arithmetic, inlined because a template is standalone
#: and has nowhere to import from — the bargain `GENUS_FN` already makes. A
#: template that computed an arc differently from the helper DRAWING that arc
#: would assert against a shape nobody built, so `test_actions` compares the
#: two as ASTs.
ARC_GEOMETRY_FN = """\
def _arc_geometry(a, b, bulge):
    dx, dy = b[0] - a[0], b[1] - a[1]
    chord = math.hypot(dx, dy)
    ux, uy = dx / chord, dy / chord
    nx, ny = -uy, ux                       # left normal
    mid = ((a[0] + b[0]) / 2.0 + nx * bulge,
           (a[1] + b[1]) / 2.0 + ny * bulge)
    half = chord / 2.0
    radius = (bulge * bulge + half * half) / (2.0 * abs(bulge))
    offset = (bulge * bulge - half * half) / (2.0 * bulge)
    centre = ((a[0] + b[0]) / 2.0 + nx * offset,
              (a[1] + b[1]) / 2.0 + ny * offset)
    return mid, centre, radius
"""

#: Which edges a finishing pass rounds or chamfers, shared by `fillet_edges`
#: and `chamfer_edges` so the two cannot drift on a rule they both state.
#:
#: `bottom` MEANS THE BASE PLANE, and it did not use to. A vertical edge's
#: `minPoint.z` is the body's own low water mark, so testing the low end
#: matched every vertical along with the base: measured live on a shelled
#: 80x60x43 box, `bottom` returned 8 edges, four of them the outer corners.
#: PR #180 left that alone on the grounds that changing a value every live
#: self-test had passed did not belong in a PR adding two others — and then
#: run 20260916_220103 showed what it COSTS. Its builder sent `where=bottom`
#: and then `where=outer_vertical` on the same body, which is a sensible
#: finishing pair, and the second came back FILLET_NO_EDGE_FOUND because the
#: first had already taken the verticals. So the test is the edge's maxPoint
#: now, and the description carries a COUNT: this is the one value whose
#: selection has moved, so the log has to show what it really took.
#:
#: `all` and `top` are unchanged, byte for byte, and `top` never had the same
#: bug: it tests `minPoint.z >= max(minPoint.z)`, and a vertical edge's
#: minPoint sits at the BOTTOM, so it has never matched.
#:
#: TWO NEW VALUES, and the second is the one every stalled plan asked for.
#: `vertical` is every edge running along Z, which is certain: an edge parallel
#: to Z has extent in z and none in x or y, read off the same `boundingBox`
#: surface this pick has always used, so it adds no API the record has not
#: already executed. `outer_vertical` is those at the greatest distance from
#: the body's own axis.
#:
#: THE SPLIT IS NOT DECORATION. On a SHELLED body `vertical` picks the cavity's
#: corners too, and a 2 mm wall carries an outer and an inner corner 2 mm
#: apart: round both at R2 and the two rounds MEET and consume the corner —
#: which is the collapse 20260912_142100 logged at step 82, the one the
#: consumed-part guard below exists for. So on the shape this was built for,
#: `outer_vertical` is the safe value and `vertical` is the dangerous one.
#: `fillet_edges`' own collapse message has been telling builders to "narrow
#: `where` to the outer edges" since PR #179, naming a value that did not
#: exist — the note-promises-what-the-template-cannot-build defect this file
#: records for `revolve_curved_profile` and `loft`, in an error string.
#:
#: OUTER IS DECIDED BY DISTANCE FROM THE AXIS, which is exact for the
#: rectangular and round bodies this catalog makes — a cavity's corners are
#: strictly nearer the axis than the outside's. It is NOT exact for a body
#: whose outer corners sit at different radii (an L-bracket), where it picks
#: only the farthest. That under-selects, which is the safe direction: fewer
#: edges are rounded, the empty-selection and face-count guards still hold,
#: and the printed line names how many of how many were taken so a wrong pick
#: is visible in the log rather than silent.
#:
#: Squared distances, compared without a square root, so this needs no `import
#: math` in a template that would otherwise not have one; the report takes the
#: root only to print a number a person reads.
EDGE_PICK_FN = """\
def _edge_span(_e):
    _bb = _e.boundingBox
    return ((_bb.maxPoint.x - _bb.minPoint.x) * 10.0,
            (_bb.maxPoint.y - _bb.minPoint.y) * 10.0,
            (_bb.maxPoint.z - _bb.minPoint.z) * 10.0)


def _pick_edges(_body, _where):
    _all = list(_body.edges)
    _zs = [e.boundingBox.minPoint.z for e in _all]
    _lo, _hi = (min(_zs), max(_zs)) if _zs else (0.0, 0.0)
    if _where == "all":
        return _all, "every edge"
    if _where == "top":
        return ([e for e in _all if e.boundingBox.minPoint.z >= _hi - 1e-6],
                "the top edges")
    if _where == "bottom":
        # THE WHOLE EDGE, not merely an end of it. A vertical edge's
        # minPoint.z IS the body's low water mark, so testing the low end
        # took every vertical along with the base. Testing the HIGH end
        # asks that the edge lie in the base plane, which is what the word
        # says. A body with no flat base -- a cone on its apex -- now
        # matches nothing and is refused by the guard below, where before
        # it silently chamfered a lateral seam.
        _base = [e for e in _all if e.boundingBox.maxPoint.z <= _lo + 1e-6]
        return (_base, "the edges in the base plane (%d of %d edges)"
                       % (len(_base), len(_all)))
    _vert = []
    for e in _all:
        _dx, _dy, _dz = _edge_span(e)
        if _dz > 1e-4 and _dx < 1e-4 and _dy < 1e-4:
            _vert.append(e)
    if _where == "vertical" or not _vert:
        return _vert, "the vertical edges (%d of %d edges)" % (len(_vert),
                                                               len(_all))
    _bb = _body.boundingBox
    _cx = (_bb.maxPoint.x + _bb.minPoint.x) / 2.0
    _cy = (_bb.maxPoint.y + _bb.minPoint.y) / 2.0
    _rad = []
    for e in _vert:
        _eb = e.boundingBox
        _ex = (_eb.maxPoint.x + _eb.minPoint.x) / 2.0 - _cx
        _ey = (_eb.maxPoint.y + _eb.minPoint.y) / 2.0 - _cy
        _rad.append(((_ex * _ex + _ey * _ey) ** 0.5) * 10.0)
    _far = max(_rad)
    # 0.05 mm, and it is a LINEAR slack on purpose. Held as a squared radius
    # this read 0.0005 in cm-squared, which at a 50 mm corner is five ten-
    # thousandths of a millimetre — far tighter than the comment beside it
    # claimed, and a tolerance whose real size depends on how far out the
    # corner happens to be is not one anybody can reason about.
    _keep = [e for e, r in zip(_vert, _rad) if r >= _far - 0.05]
    return (_keep, "the outermost vertical edges (%d of %d vertical, at "
                   "r=%.1f mm from the axis)"
                   % (len(_keep), len(_vert), _far))
"""

#: The EXACT volume of a closed sketch loop revolved about the sketch's y axis.
#:
#: Every revolve template in this catalog asserts its own outcome against a
#: closed-form volume, because a revolve that came out mirrored, collapsed to
#: its chord or drawn at a tenth scale BUILDS CLEANLY and reports success —
#: this file's most expensive shape. `revolve_profile` and the old
#: `revolve_outline` could do that by summing conical frustums, which is exact
#: for straight segments and says nothing about an arc. So a curved silhouette
#: could not be checked at all, and that was the reason `revolve_outline`
#: refused a bulge outright rather than a fact about what Fusion can revolve.
#:
#: Green's theorem closes it. The first moment of the enclosed area about the
#: axis is the contour integral of x^2/2 dy, so V = pi * |contour of x^2 dy| —
#: and that integral is elementary for BOTH edge kinds arc_poly can draw:
#:
#:   straight  (y1 - y0) * (x0^2 + x0*x1 + x1^2) / 3    (the frustum formula)
#:   arc       R * [cx^2 sin t + cx R (t + sin 2t / 2)
#:                  + R^2 (sin t - sin^3 t / 3)]  over the swept angle
#:
#: Verified against a cylinder, a cone, a frustum, a sphere and a torus, all to
#: within 1e-6 relative — the torus being the one that checks the arc term on
#: its own, since Pappus gives its volume independently.
#:
#: It takes the loop in SKETCH coordinates rather than in (radius, height)
#: stations, deliberately: the bulge sign is defined relative to the direction
#: of travel, and mirroring the height axis flips handedness. Measuring the
#: loop that is actually DRAWN means the arithmetic and the drawing cannot
#: disagree about which way a curve bows.
REVOLVE_VOLUME_FN = ARC_GEOMETRY_FN + """\
def _arc_sweep(a, b, bulge):
    # Centre, radius, start angle and SIGNED sweep of the arc as drawn. The
    # arc is the way round that PASSES THROUGH the midpoint — the add-in's own
    # rule, because a bulge past a semicircle sweeps the long way and reading
    # it as the short way describes a curve on the wrong side of the chord.
    mid, centre, radius = _arc_geometry(a, b, bulge)
    cx, cy = centre

    def _ang(p):
        return math.atan2(p[1] - cy, p[0] - cx)

    def _wrap(t):
        return (t + math.pi) % (2.0 * math.pi) - math.pi

    start = _ang(a)
    to_end = _wrap(_ang(b) - start)
    to_mid = _wrap(_ang(mid) - start)
    if to_end == 0.0 or (to_mid > 0.0) != (to_end > 0.0) \
            or abs(to_mid) > abs(to_end):
        to_end -= math.copysign(2.0 * math.pi, to_end or 1.0)
    return centre, radius, start, to_end


def _revolved_volume(loop):
    total = 0.0
    n = len(loop)
    for _i in range(n):
        a, b = loop[_i], loop[(_i + 1) % n]
        bulge = a[2] if len(a) > 2 else 0.0
        x0, y0, x1, y1 = a[0], a[1], b[0], b[1]
        if not bulge:
            total += (y1 - y0) * (x0 * x0 + x0 * x1 + x1 * x1) / 3.0
            continue
        centre, radius, start, to_end = _arc_sweep((x0, y0), (x1, y1), bulge)
        cx = centre[0]

        def _F(t, _cx=cx, _r=radius):
            return _r * (_cx * _cx * math.sin(t)
                         + _cx * _r * (t + math.sin(2.0 * t) / 2.0)
                         + _r * _r * (math.sin(t) - math.sin(t) ** 3 / 3.0))

        total += _F(start + to_end) - _F(start)
    return abs(math.pi * total)


def _loop_min_x(loop):
    # (smallest x anywhere on the loop, the edge it happens on). A silhouette
    # is measured OUT from the axis, so a loop reaching x < 0 revolves into a
    # solid that passes through itself — which Fusion may well build. The
    # STATIONS are checked one by one before this; what this adds is the arc
    # BETWEEN two perfectly good stations, whose deepest point is nowhere in
    # the numbers the plan stated.
    best, where = None, 0
    n = len(loop)
    for _i in range(n):
        a, b = loop[_i], loop[(_i + 1) % n]
        bulge = a[2] if len(a) > 2 else 0.0
        candidates = [a[0], b[0]]
        if bulge:
            centre, radius, start, to_end = _arc_sweep(
                (a[0], a[1]), (b[0], b[1]), bulge)
            # x = cx + R cos t is smallest at t = pi, so the arc dips below its
            # own endpoints only when the sweep actually crosses that angle.
            lo = min(start, start + to_end)
            hi = max(start, start + to_end)
            k = math.ceil((lo - math.pi) / (2.0 * math.pi))
            if lo <= math.pi + 2.0 * math.pi * k <= hi:
                candidates.append(centre[0] - radius)
        here = min(candidates)
        if best is None or here < best:
            best, where = here, _i
    return best, where
"""


# ── the catalog ──────────────────────────────────────────────────────────────
#
# Seeded from the operations the logged builds actually attempted, and no
# wider. Each template carries the fix for a failure that is in the record:
# the unit helpers are applied exactly once, `poly` closes every profile,
# `ObjectCollection.createWithArray` is used where the binding demands it, and
# faces are picked by min/max over `body.faces` rather than by a comparison
# that can never be true.

#: The most bodies one `delete_bodies` call may remove.
#:
#: The action iterates a FIXED list and so cannot run away whatever this is —
#: the cap is the second line, not the first. What it catches is a caller that
#: has lost track of what it is removing, and it is set well above anything the
#: record has ever wanted deleted at once (the largest teardown in the logs
#: names three bodies).
MAX_DELETE_BODIES = 64

#: An involute spur gear's outline, in plain arithmetic so it can be inlined
#: into a template (a template is standalone and has nowhere to import from —
#: the bargain `GENUS_FN` makes) AND executed by the tests without Fusion.
#: BRACE-FREE ON PURPOSE: it is concatenated into templates that go through
#: `str.format`, so a dict literal or an f-string here would be read as a slot.
#:
#: The profile is the textbook one, and it is written out rather than traced
#: because every number in it is load-bearing for two gears to turn together:
#: pitch radius m*z/2, base radius rp*cos(pressure angle), tip rp + m, root
#: rp - 1.25 m (0.25 m of clearance under the mating tip), and a tooth whose
#: half-angle at radius r is psi(r) = psi_p + inv(a) - inv(acos(rb / r)) with
#: inv(t) = tan t - t. Below the base circle the flank runs radially down to
#: the root. Each flank is FLANK_POINTS straight chords: the outline is a
#: polygon, so its area is exact by the shoelace formula and the built body's
#: volume can be ASSERTED rather than estimated — the identity
#: `extrude_outline` already rests on.
#:
#: Backlash thins every tooth by half the given amount on each side of the
#: pitch line, so two gears built with it leave that much play between the
#: flanks — which is what lets printed gears turn at all, and what makes the
#: interference check below measure a clearance rather than a coincidence.
GEAR_OUTLINE_FN = """\
def _gear_outline(m, z, pa_deg, backlash, phase_deg, cx, cy):
    a = math.radians(pa_deg)
    rp = m * z / 2.0
    rb = rp * math.cos(a)
    ra = rp + m
    rf = rp - 1.25 * m

    def _inv(t):
        return math.tan(t) - t

    psi_p = math.pi / (2.0 * z) - (backlash / 2.0) / rp

    def _psi(r):
        r = max(r, rb)
        return psi_p + _inv(a) - _inv(math.acos(min(1.0, rb / r)))

    if _psi(ra) <= 0.0 or rf <= 0.0:
        return None, (rp, rb, ra, rf)
    r0 = max(rb, rf)
    n = 8
    radii = [r0 + (ra - r0) * i / (n - 1.0) for i in range(n)]
    pitch = 2.0 * math.pi / z
    ph = math.radians(phase_deg)
    polar = []
    for k in range(int(z)):
        c = ph + k * pitch
        if rf < rb:
            polar.append((rf, c - _psi(rb)))
        for r in radii:
            polar.append((r, c - _psi(r)))
        polar.append((ra, c))
        for r in reversed(radii):
            polar.append((r, c + _psi(r)))
        if rf < rb:
            polar.append((rf, c + _psi(rb)))
        polar.append((rf, c + pitch / 2.0))
    pts = [(cx + r * math.cos(t), cy + r * math.sin(t)) for r, t in polar]
    return pts, (rp, rb, ra, rf)


def _shoelace(p):
    s = 0.0
    for i in range(len(p)):
        x0, y0 = p[i]
        x1, y1 = p[(i + 1) % len(p)]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0
"""

#: Where two meshing gears put a tooth, given the partner's. Written ONCE and
#: executed by the tests, because this is the one number in a gear train that
#: nothing downstream can see is wrong until the teeth collide.
#:
#: The partner has a tooth centred every tau1 = 360/z1 degrees from its own
#: phase. d1 is how far the contact direction theta sits past the partner's
#: nearest tooth. Along the common tangent the partner's tooth then lies at a
#: pitch-arc distance d1*r1 from the contact point, and that same arc on the
#: new gear runs COUNTER-clockwise from its own contact direction theta+180 —
#: an external mesh mirrors the sense of travel — so the new gear needs a GAP
#: there: its tooth sits half its own pitch before it.
GEAR_PHASE_FN = """\
def _mesh_phase(theta_deg, partner_phase_deg, z1, z2):
    tau1 = 360.0 / z1
    d1 = (theta_deg - partner_phase_deg) % tau1
    return (theta_deg + 180.0 + d1 * z1 / z2 - (360.0 / z2) / 2.0) % 360.0
"""

#: Reading back what `spur_gear` stamped on a body. A body carries its gear
#: numbers as ATTRIBUTES so every later step — a meshing gear, the joint at its
#: centre, the motion link — reads the same figures the outline was drawn from
#: rather than re-deriving them from prose, which is where a gear train's
#: arithmetic goes wrong. None when the body is not a gear this action built.
GEAR_READ_FN = """\
_GEAR_KEYS = ("module", "teeth", "cx", "cy", "phase_deg",
              "pressure_angle_deg", "z_lo", "z_hi")


def _gear_levels(body):
    # Every gear level on a body, lowest first: [] when it is not a gear. A
    # [spur_gear] body carries one level, stamped under "athena_gear". A
    # DOUBLE gear — [stack_gear] adds a second level on the same axle —
    # carries the next under "athena_gear_2", and so on. Readers that mesh a
    # gear pick the level that shares a height with the gear they mesh it to.
    # A body filed into a part is reached through its occurrence as a PROXY,
    # and a proxy carries NO attributes — measured live on 2705.1.15: the
    # proxy reported 0 where its native body held all nine. So the native
    # body is read, and its centre is moved by the occurrence's translation,
    # since the stamp was written in the coordinates the gear was built in.
    holders = [body]
    try:
        native = body.nativeObject
    except Exception:
        native = None
    if native is not None:
        holders.append(native)
    for idx, holder in enumerate(holders):
        levels = []
        for group in ["athena_gear"] + ["athena_gear_%d" % n
                                        for n in range(2, 7)]:
            out = []
            for key in _GEAR_KEYS:
                try:
                    a = holder.attributes.itemByName(group, key)
                except Exception:
                    a = None
                if a is None:
                    break
                try:
                    out.append(float(a.value))
                except Exception:
                    break
            if len(out) != len(_GEAR_KEYS):
                break
            g = dict(zip(_GEAR_KEYS, out))
            g["group"] = group
            if idx > 0:
                try:
                    t = body.assemblyContext.transform.translation
                    g["cx"] += t.x * 10.0
                    g["cy"] += t.y * 10.0
                    g["z_lo"] += t.z * 10.0
                    g["z_hi"] += t.z * 10.0
                except Exception:
                    pass
            levels.append(g)
        if levels:
            return sorted(levels, key=lambda g: g["z_lo"])
    return []


def _gear_of(body):
    # The body's first level — the gear itself, for a single gear. A caller
    # that meshes a gear to a DOUBLE one uses _gear_level_at instead.
    levels = _gear_levels(body)
    return levels[0] if levels else None


def _gear_level_at(body, z_lo, z_hi):
    # The level of `body` that shares height with z_lo..z_hi — the one a gear
    # at that height could mesh with — or None.
    for g in _gear_levels(body):
        if z_lo < g["z_hi"] - 0.01 and z_hi > g["z_lo"] + 0.01:
            return g
    return None


def _every_body():
    # The root's bodies AND every filed part's, as proxies in assembly space.
    # A gear filed into a part is not in root.bRepBodies, so a check that
    # looked only there let a rebuild build a SECOND 'Gear1' straight through
    # the first — which is what a reviewer asking to "create gear 1" on a
    # finished train asks for.
    out = list(root.bRepBodies)
    try:
        for occ in root.allOccurrences:
            out.extend(occ.bRepBodies)
    except Exception:
        pass
    return out


def _overlap_mm3(one, two):
    tbm = adsk.fusion.TemporaryBRepManager.get()
    a = tbm.copy(one)
    b = tbm.copy(two)
    tbm.booleanOperation(a, b, adsk.fusion.BooleanTypes.IntersectionBooleanType)
    try:
        return a.volume * 1000.0
    except Exception:
        return 0.0
"""


def _expand_gear_train(a: dict) -> list:
    """The catalog steps a `gear_train` stands for, with its layout checked.

    Every number a plan used to get wrong is derived here once: each centre
    from the one before at m(z1+z2)/2, the frame from the union of every tip
    circle plus a margin, the gears' height from the frame's top (each gear
    then lifts itself to its running clearance), one joint per gear and one
    link per meshing pair. Three live runs composed this by hand and each got
    a different piece of the layout wrong — the `hinge` argument, met again.
    Refused BEFORE Fusion is touched: a tooth count that is not a whole
    number, a list of angles of the wrong length, and two gears that do not
    mesh but would still run into each other.
    """
    import math as _m
    raw = a["teeth"]
    items = ([str(x) for x in raw] if isinstance(raw, (list, tuple))
             else [x for x in str(raw).split(",")])
    items = [x.strip() for x in items if x.strip()]
    # A SHAFT IS ONE GEAR ("20") OR A DOUBLE ("40/15": lower level / upper
    # level), two gears fixed together on one axle.
    shafts = []
    for item in items:
        try:
            nums = [float(p) for p in item.split("/")]
        except ValueError:
            raise ActionError(
                f"`teeth` entries are whole numbers, or lower/upper pairs for "
                f"a double gear, e.g. 20, 40/15, 30 — got {item!r}") from None
        if len(nums) not in (1, 2) or any(t != int(t) or t < 10 for t in nums):
            raise ActionError(
                f"`teeth` entry {item!r}: tooth counts are whole numbers of at "
                f"least 10 — one, or two (lower/upper) for a double gear")
        shafts.append(tuple(int(t) for t in nums))
    if len(shafts) < 2:
        raise ActionError(
            f"`teeth` needs two or more gears, in the order they mesh; got "
            f"{a['teeth']!r}")
    n = len(shafts)
    angles = ([float(x) for x in str(a["angles_deg"]).split(",") if x.strip()]
              if a.get("angles_deg") is not None else [0.0] * (n - 1))
    if len(angles) != n - 1:
        raise ActionError(
            f"`angles_deg` gives the direction from each gear to the next, so "
            f"{n} gears take {n - 1} angles; got {len(angles)}")
    m, thick = float(a["module_mm"]), float(a["thickness_mm"])
    gap_levels = float(a.get("level_gap_mm") or 1.5)
    doubles = any(len(sh) == 2 for sh in shafts)
    if doubles and gap_levels < 1.3:
        raise ActionError(
            f"level_gap_mm {gap_levels} is too tight: an axle stands 1 mm past "
            f"its gear, so the levels need at least 1.3 mm between them")
    # WHICH LEVEL EACH GEAR TURNS ON — a compound train STEPS UP. A double
    # is driven through its lower gear and drives the next shaft through its
    # upper gear, one level higher; a single gear stays on the level it is
    # driven on. Two neighbours then share exactly one level, the one they
    # mesh on. With only two levels, a chain of doubles puts each pair's
    # OTHER gears at the same centre distance, where they mesh as well and
    # lock the train — measured on 40/15 doubles: 55 mm apart, tips 59.
    recv = [0] * n
    for k in range(n - 1):
        recv[k + 1] = recv[k] + (1 if len(shafts[k]) == 2 else 0)
    pair_level = [recv[k + 1] for k in range(n - 1)]

    def levels_of(k):
        return [recv[k], recv[k] + 1] if len(shafts[k]) == 2 else [recv[k]]

    def teeth_at(k, lv):
        return shafts[k][lv - recv[k]] if len(shafts[k]) == 2 else shafts[k][0]

    prefix = a["name_prefix"]
    names = [f"{prefix}{i}" for i in range(1, n + 1)]
    cx, cy = float(a["center_x_mm"]), float(a["center_y_mm"])
    centres = [(cx, cy)]
    for i, ang in enumerate(angles):
        lv = pair_level[i]
        d = m * (teeth_at(i, lv) + teeth_at(i + 1, lv)) / 2.0
        px, py = centres[-1]
        centres.append((px + d * _m.cos(_m.radians(ang)),
                        py + d * _m.sin(_m.radians(ang))))
    gears = [(k, lv, teeth_at(k, lv)) for k in range(n) for lv in levels_of(k)]
    tip = {(k, lv): m * (z / 2.0 + 1.0) for k, lv, z in gears}
    tips = [max(tip[(k, lv)] for lv in levels_of(k)) for k in range(n)]
    meshing = {(i, i + 1, pair_level[i]) for i in range(n - 1)}
    def lv_name(lv):
        return f" (level {lv + 1})" if doubles else ""

    for gi, (k, lv, _z) in enumerate(gears):
        for (k2, lv2, _z2) in gears[gi + 1:]:
            if k2 == k or lv2 != lv or (min(k, k2), max(k, k2), lv) in meshing:
                continue
            gap = _m.dist(centres[k], centres[k2])
            if gap < tip[(k, lv)] + tip[(k2, lv)] + 1.0:
                raise ActionError(
                    f"{names[k]} and {names[k2]} do not mesh"
                    f"{lv_name(lv)} and would run into "
                    f"each other ({gap:.1f} mm apart, tips reach "
                    f"{tip[(k, lv)] + tip[(k2, lv)]:.1f}) — turn "
                    f"`angles_deg` so the train does not fold back on itself"
                    + (", or change the double gears' tooth counts"
                       if doubles else ""))
    # EVERY AXLE STANDS FROM THE PLATE TO 1 MM PAST ITS SHAFT'S TOP LEVEL, so
    # a gear on another shaft at a level that axle passes must clear it.
    axle_r = (float(a["bore_dia_mm"]) - 0.7) / 2.0
    for (k, lv, _z) in gears:
        for i in range(n):
            if i == k or lv > max(levels_of(i)):
                continue
            gap = _m.dist(centres[k], centres[i])
            if gap < tip[(k, lv)] + axle_r + 0.5:
                raise ActionError(
                    f"{names[k]}{lv_name(lv)} would "
                    f"run into {names[i]}'s axle ({gap:.1f} mm from it, its "
                    f"tips reach {tip[(k, lv)]:.1f}) — turn `angles_deg` or "
                    f"change the tooth counts")
    frame = a.get("frame_body")
    steps = []
    if frame is None:
        frame = f"{prefix}Frame"
        margin = max(5.0, 2.0 * m)
        x0 = min(c[0] - r for c, r in zip(centres, tips)) - margin
        x1 = max(c[0] + r for c, r in zip(centres, tips)) + margin
        y0 = min(c[1] - r for c, r in zip(centres, tips)) - margin
        y1 = max(c[1] + r for c, r in zip(centres, tips)) + margin
        t = float(a["frame_thickness_mm"])
        # THE PLATE'S CORNERS ARE ROUNDED HERE, because nothing can round them
        # afterwards: the plate is filed as a part in this same step, and a
        # fillet written after it cannot reach it (20260923_174445's plan
        # tried). EDGE_TREATMENT's 0.05-0.12 x the shorter side, and never
        # more than the margin, so a corner never eats into a tip circle.
        corner = a.get("frame_corner_r_mm")
        if corner is None:
            corner = round(min(0.08 * min(x1 - x0, y1 - y0), margin), 1)
        steps.append(("extrude_rectangle", {
            "body_name": frame, "length_mm": round(x1 - x0, 3),
            "width_mm": round(y1 - y0, 3), "height_mm": t,
            "corner_r_mm": float(corner),
            "center_x_mm": round((x0 + x1) / 2, 3),
            "center_y_mm": round((y0 + y1) / 2, 3)}))
        base_z = t if a.get("base_z_mm") is None else float(a["base_z_mm"])
    else:
        if a.get("base_z_mm") is None:
            raise ActionError(
                "an existing frame_body needs base_z_mm — the height of its "
                "top under the gears; the gears lift themselves to run clear")
        base_z = float(a["base_z_mm"])
        # A PLATE THE PLAN BUILT MUST COVER THE TRAIN. 20260923_174445
        # centred its 200 mm plate on the origin and started the train there,
        # so the 40-tooth gear's tip reached x = 162. The train's own extent is
        # known here; the plate's is known only in Fusion, so this runs first
        # in the same request and names the centre that would fit.
        lo_x = min(c[0] - r for c, r in zip(centres, tips))
        hi_x = max(c[0] + r for c, r in zip(centres, tips))
        lo_y = min(c[1] - r for c, r in zip(centres, tips))
        hi_y = max(c[1] + r for c, r in zip(centres, tips))
        steps.append(("__check__", (
            f"_gt_frame = root.bRepBodies.itemByName({frame!r})\n"
            f"if _gt_frame is None:\n"
            f"    raise ValueError('frame_body {frame} is not a body in the "
            f"root — build it first, or leave frame_body out and gear_train "
            f"sizes a plate itself')\n"
            f"_gb = _gt_frame.boundingBox\n"
            f"_fx0, _fx1 = _gb.minPoint.x * 10, _gb.maxPoint.x * 10\n"
            f"_fy0, _fy1 = _gb.minPoint.y * 10, _gb.maxPoint.y * 10\n"
            f"if not ({lo_x!r} >= _fx0 - 0.01 and {hi_x!r} <= _fx1 + 0.01 "
            f"and {lo_y!r} >= _fy0 - 0.01 and {hi_y!r} <= _fy1 + 0.01):\n"
            f"    _dx = (_fx0 + _fx1) / 2 - ({lo_x!r} + {hi_x!r}) / 2\n"
            f"    _dy = (_fy0 + _fy1) / 2 - ({lo_y!r} + {hi_y!r}) / 2\n"
            f"    _fits = ({hi_x - lo_x!r} <= _fx1 - _fx0 and "
            f"{hi_y - lo_y!r} <= _fy1 - _fy0)\n"
            f"    raise ValueError(\n"
            f"        'the gears run past {frame}: the train spans x %.1f..%.1f,"
            f" y %.1f..%.1f and {frame} spans x %.1f..%.1f, y %.1f..%.1f. ' "
            f"% ({lo_x!r}, {hi_x!r}, {lo_y!r}, {hi_y!r}, _fx0, _fx1, _fy0, "
            f"_fy1)\n"
            f"        + (('Centre it with center_x_mm=%.2f center_y_mm=%.2f.' "
            f"% ({cx!r} + _dx, {cy!r} + _dy)) if _fits else ('The plate is too "
            f"small for the train (%.1f x %.1f needed) — leave frame_body out "
            f"and gear_train sizes one.' % ({hi_x - lo_x!r}, "
            f"{hi_y - lo_y!r}))))\n"
            f"print('the train spans x %.1f..%.1f, y %.1f..%.1f, inside "
            f"{frame}' % ({lo_x!r}, {hi_x!r}, {lo_y!r}, {hi_y!r}))\n")))
    run = float(a["running_clearance_mm"])
    # THE LEVELS' HEIGHTS. Each gear is stood its running clearance above the
    # frame's top here rather than lifted by spur_gear, so the upper level can
    # be placed from the lower one's real height.
    def z_level(lv):
        return base_z + run + lv * (thick + gap_levels)

    common = {"module_mm": m, "thickness_mm": thick,
              "bore_dia_mm": float(a["bore_dia_mm"]), "axle_into": frame,
              "running_clearance_mm": run}
    for k in range(n):
        where = ({"center_x_mm": cx, "center_y_mm": cy} if k == 0 else
                 {"mesh_with": names[k - 1], "mesh_angle_deg": angles[k - 1]})
        steps.append(("spur_gear", {"body_name": names[k],
                                    "teeth": teeth_at(k, recv[k]),
                                    "base_z_mm": round(z_level(recv[k]), 4),
                                    **where, **common}))
        if len(shafts[k]) == 2:
            steps.append(("stack_gear", {
                "onto": names[k], "teeth": teeth_at(k, recv[k] + 1),
                "thickness_mm": thick,
                "base_z_mm": round(z_level(recv[k] + 1), 4),
                "axle_into": frame, "running_clearance_mm": run}))
    # BUILT, NOT YET ASSEMBLED, when the plan has more to do to these parts:
    # a crank joined into the first gear, a pointer on the last, a lid hinged
    # to the housing the train stands in. Filing is a one-way door for every
    # action that edits a body, so the train stops here and one
    # [assemble_gears] step at the end files, joints and links it.
    if str(a.get("assemble") or "yes") == "no":
        steps.append(("__check__", (
            f"print('GEARS BUILT, NOT ASSEMBLED: {', '.join(names)} on "
            f"{frame}. Join anything that turns with a gear INTO that gear, "
            f"then finish with [assemble_gears] frame_body {frame}, gears "
            f"{','.join(names)}')\n")))
        return steps
    steps.extend(_assembly_steps(frame, names, [
        (names[i - 1], names[i]) for i in range(1, len(names))]))
    return steps


def _assembly_steps(frame: str, names: list, pairs: list,
                    fixed: list | None = None) -> list:
    """File the frame (grounded) and each gear, joint every gear at its own
    axle, and link each meshing pair — the assembly half of a gear train,
    shared by `gear_train` and `assemble_gears` so the two cannot drift."""
    steps = [("make_component", {
        "component_name": frame,
        "body_names": ",".join([frame] + list(fixed or [])),
        "grounded": "yes"})]
    for n in names:
        steps.append(("make_component", {"component_name": n,
                                         "body_names": n}))
    for n in names:
        steps.append(("joint", {"joint_name": f"{n} axle",
                                "component_one": n, "component_two": frame,
                                "motion": "revolute", "at_gear": n}))
    for a_, b_ in pairs:
        steps.append(("motion_link", {"link_name": f"{a_}-{b_} mesh",
                                      "joint_one": f"{a_} axle",
                                      "joint_two": f"{b_} axle"}))
    return steps



#: Per screw size: the pilot a self-tapping screw cuts its own thread in, and
#: the clearance hole it passes through (ASSEMBLY_FIT: "a clearance hole for
#: an M3 screw is Ø3.4, not Ø3").
ENCLOSURE_SCREWS = {"M2": (1.6, 2.4), "M2.5": (2.0, 2.9),
                    "M3": (2.5, 3.4), "M4": (3.3, 4.5)}
#: (recess diameter, recess depth) for a cap screw's head sunk flush in the
#: lid — the counterbore planner note's M3 and M4 figures, and the same
#: proportions (head about twice the thread, as tall as the thread) below.
ENCLOSURE_HEADS = {"M2": (4.0, 2.0), "M2.5": (5.0, 2.5),
                   "M3": (6.0, 3.0), "M4": (8.0, 4.0)}
#: What a sunk head must leave under it for the screw to pull against.
ENCLOSURE_HEAD_FLOOR_MM = 1.0


def enclosure_head_problem(a: dict) -> str:
    """Why `[enclosure]`'s screw heads cannot be sunk flush, or "".

    Its own function because two places ask: `enclosure_layout` refuses the
    box, and `design_checks` turns the same sentence into a plan finding — a
    refusal there alone would make every check that reads the box through
    `enclosure_layout` go quiet instead.
    """
    if a.get("closure") != "screws" or a.get("screw_head") != "counterbore":
        return ""
    screw = a.get("screw") or "M3"
    if screw not in ENCLOSURE_HEADS:
        return ""
    depth = ENCLOSURE_HEADS[screw][1]
    need = depth + ENCLOSURE_HEAD_FLOOR_MM
    lid = float(a.get("lid_mm") or 0)
    if lid < need:
        return (f"an {screw} head sunk flush needs a recess {depth:g} mm deep "
                f"and {ENCLOSURE_HEAD_FLOOR_MM:g} mm of lid under it, so the "
                f"lid must be at least {need:g} mm thick; lid_mm is {lid:g}. "
                f"Set lid_mm to {need:g} or more (height_mm is the closed box, "
                f"so keep it and the cavity gives up the difference)")
    return ""


def enclosure_layout(a: dict) -> dict:
    """Every number `[enclosure]` builds, derived once from its slots.

    THE PLANNER GOT THESE WRONG IN A DIFFERENT WAY EACH TIME. 21 of the 49
    ledgered runs were boxes with lids — hinged boxes, Raspberry Pi cases, SD
    card holders — and the gate's reviewer found the same handful of faults
    in them, never the same one twice: the lid extruded from z=0 inside the
    box it closes, a lid with no lip or a lip with no clearance, screw holes
    placed inside the cavity with nothing to bite (20261008_181909's M3 holes
    at x=41.75 over a cavity reaching 44.75), no bosses at all, holes in the
    lid and the base that do not line up. That is `hinge`'s finding again —
    arithmetic spread over fifteen steps — so it lives here once.

    Raises ActionError, written for whoever filled the slots, when the box
    cannot hold what it is asked to.
    """
    length, width = float(a["length_mm"]), float(a["width_mm"])
    height, wall = float(a["height_mm"]), float(a["wall_mm"])
    lid, r = float(a["lid_mm"]), float(a["corner_r_mm"])
    cx, cy = float(a["center_x_mm"]), float(a["center_y_mm"])
    closure = a["closure"]
    short = min(length, width)
    if a["base_body"] == a["lid_body"]:
        raise ActionError(
            f"the base and the lid are both {a['base_body']!r} — an "
            f"enclosure is TWO parts")
    if 2.0 * wall + 2.0 > short:
        raise ActionError(
            f"a {wall:g} mm wall leaves no room inside a {length:g} x "
            f"{width:g} box: two walls and 2 mm of space need {2 * wall + 2:g}")
    if r < 0 or r >= short / 2.0:
        raise ActionError(
            f"corner_r_mm {r:g} has to be 0 or more and under half the "
            f"shorter side ({short / 2.0:g} mm)")
    if 0 < r <= wall:
        # A rounded box shelled by its own wall or more has NO radius left on
        # the inside corner, and the kernel's shell returns a null shape for
        # every such pair (measured: wall 0.8 fails for r 0.3-0.8, wall 2 for
        # r 0.3-2.0; both shell for r just over the wall). 20261011_135349's
        # box was given corner_r 0.8 on a 0.8 wall and never got built.
        raise ActionError(
            f"corner_r_mm {r:g} is more than 0 and no more than the {wall:g} mm "
            f"wall, so the hollow's inside corners would have no radius left "
            f"and the box cannot be shelled. Use 0 for square corners, or a "
            f"radius over {wall:g} (the default is 3)")
    base_h = height - lid
    depth = base_h - wall
    if depth < 2.0:
        raise ActionError(
            f"a {height:g} mm box with a {lid:g} mm lid and a {wall:g} mm "
            f"floor is {depth:g} mm deep inside — there is no cavity. "
            f"height_mm is the CLOSED box, lid included")
    out = {"base_h": base_h, "height": height, "cavity": (
        length - 2 * wall, width - 2 * wall, depth), "bosses": [],
        "closure": closure}
    if closure == "lip":
        c, lip = float(a["clearance_mm"]), float(a["lip_mm"])
        if lip > depth - 1.0:
            raise ActionError(
                f"a {lip:g} mm lip does not fit a cavity {depth:g} mm deep")
        outer = (length - 2 * (wall + c), width - 2 * (wall + c))
        inner = (outer[0] - 2 * wall, outer[1] - 2 * wall)
        if min(inner) < 2.0:
            raise ActionError(
                f"the lip ring leaves {min(inner):.1f} mm inside it — the box "
                f"is too small for a lip on a {wall:g} mm wall")
        r_out = round(max(r - wall - c, 0.0), 3)
        out["lip"] = {"outer": tuple(round(v, 3) for v in outer),
                      "inner": tuple(round(v, 3) for v in inner),
                      "r_out": r_out, "r_in": round(max(r_out - wall, 0.0), 3),
                      "depth": lip, "clearance": c}
    elif closure == "screws":
        pilot, clear = ENCLOSURE_SCREWS[a["screw"]]
        nominal = float(a["screw"][1:])
        boss = round(max(2.2 * nominal, pilot + 2.0 * wall), 1)
        # ON THE CORNER'S DIAGONAL, half a boss into the walls. A boss placed
        # by the flat walls alone sits inside the wall of a well-rounded
        # corner; this one stands where the cavity's own corner is, so it
        # bites both walls whatever the radius.
        r_in = max(r - wall, 0.0)
        surface = r - r_in / math.sqrt(2.0) if r > wall else wall
        t = surface + boss / 4.0
        if 2.0 * t + boss + 1.0 > short:
            raise ActionError(
                f"four Ø{boss:g} bosses do not fit a {length:g} x {width:g} "
                f"box — use a smaller screw or a bigger box")
        problem = enclosure_head_problem(a)
        if problem:
            raise ActionError(problem)
        if a.get("screw_head") == "counterbore":
            out["head"] = ENCLOSURE_HEADS[a["screw"]]
        out.update(boss_dia=boss, pilot=pilot, clearance=clear,
                   pilot_depth=round(min(depth - 1.0, 4.0 * nominal), 1),
                   inset=round(t, 2), bosses=[
                       (round(cx + sx * (length / 2.0 - t), 2),
                        round(cy + sy * (width / 2.0 - t), 2))
                       for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    return out


def _expand_enclosure(a: dict) -> list:
    """The base, the lid standing on it, and how the two are held together.

    Built from catalog actions only, so each piece keeps the outcome guard it
    was proved with: the shell must remove material, a boss must fuse into
    the walls, a pilot must bite the boss and a lid hole must go through.
    """
    k = enclosure_layout(a)
    base, lid = a["base_body"], a["lid_body"]
    box = {"length_mm": a["length_mm"], "width_mm": a["width_mm"],
           "corner_r_mm": a["corner_r_mm"], "center_x_mm": a["center_x_mm"],
           "center_y_mm": a["center_y_mm"]}
    wall = float(a["wall_mm"])
    steps = [
        ("extrude_rectangle", {"body_name": base, "height_mm": k["base_h"],
                               "base_z_mm": 0.0, **box}),
        ("shell_body", {"body_name": base, "wall_mm": wall,
                        "open_face": "top"}),
        ("extrude_rectangle", {"body_name": lid, "height_mm": a["lid_mm"],
                               "base_z_mm": k["base_h"], **box}),
    ]
    if k["closure"] == "lip":
        lip = k["lip"]
        # The ring rises half a lid into the lid, so the join shares a volume
        # and not only a face; the void runs a millimetre past both ends.
        rise = lip["depth"] + float(a["lid_mm"]) / 2.0
        ring, void = f"{lid}Lip", f"{lid}LipVoid"
        centre = {"center_x_mm": a["center_x_mm"],
                  "center_y_mm": a["center_y_mm"]}
        steps += [
            ("extrude_rectangle", {
                "body_name": ring, "length_mm": lip["outer"][0],
                "width_mm": lip["outer"][1], "height_mm": rise,
                "corner_r_mm": lip["r_out"],
                "base_z_mm": k["base_h"] - lip["depth"], **centre}),
            ("extrude_rectangle", {
                "body_name": void, "length_mm": lip["inner"][0],
                "width_mm": lip["inner"][1], "height_mm": rise + 2.0,
                "corner_r_mm": lip["r_in"],
                "base_z_mm": k["base_h"] - lip["depth"] - 1.0, **centre}),
            ("combine", {"target_body": ring, "tool_body": void,
                         "operation": "cut"}),
            ("combine", {"target_body": lid, "tool_body": ring,
                         "operation": "join"}),
        ]
    elif k["closure"] == "screws":
        for x, y in k["bosses"]:
            steps.append(("rod", {
                "body_name": base, "axis": "z", "start_x_mm": x,
                "start_y_mm": y, "start_z_mm": wall - 0.5,
                "length_mm": k["base_h"] - wall + 0.5,
                "dia_mm": k["boss_dia"], "operation": "join"}))
        for x, y in k["bosses"]:
            steps.append(("rod", {
                "body_name": base, "axis": "z", "start_x_mm": x,
                "start_y_mm": y,
                "start_z_mm": k["base_h"] - k["pilot_depth"],
                "length_mm": k["pilot_depth"] + 1.0,
                "dia_mm": k["pilot"], "operation": "cut"}))
        for x, y in k["bosses"]:
            if "head" in k:
                steps.append(("counterbore", {
                    "body_name": lid, "center_x_mm": x, "center_y_mm": y,
                    "clearance_dia_mm": k["clearance"],
                    "head_dia_mm": k["head"][0],
                    "head_depth_mm": k["head"][1]}))
            else:
                steps.append(("hole", {"body_name": lid, "center_x_mm": x,
                                       "center_y_mm": y,
                                       "dia_mm": k["clearance"]}))
    return steps


def _expand_assemble_gears(a: dict) -> list:
    """Make a finished design's gears MOVE: file the frame (grounded, with any
    other fixed bodies), file each gear with whatever was joined into it,
    joint every gear at its own axle, and link each pair that meshes.

    Which pairs mesh is decided IN FUSION from the gears' stamps — a level of
    one at the other's height at m(z1 + z2)/2 — because the gears may have
    been placed by [spur_gear] or [gear_train] steps the plan describes only
    in prose. The check runs first, while every gear is still loose, and each
    link piece runs only for a pair it found.
    """
    names = [n.strip() for n in str(a["gears"]).split(",") if n.strip()]
    if len(names) < 1:
        raise ActionError("`gears` names the gear bodies to assemble")
    if len(set(names)) != len(names):
        raise ActionError(f"`gears` names a gear twice: {a['gears']!r}")
    frame = a["frame_body"]
    if frame in names:
        raise ActionError(f"{frame} is the frame and cannot also be a gear")
    fixed = [n.strip() for n in str(a.get("fixed_bodies") or "").split(",")
             if n.strip()]
    pairs = [(names[i], names[j]) for i in range(len(names))
             for j in range(i + 1, len(names))]
    check = GEAR_READ_FN + (
        f"_ag_names = {names!r}\n"
        f"_ag_missing = [n for n in _ag_names + {[frame] + fixed!r} "
        f"if root.bRepBodies.itemByName(n) is None]\n"
        f"if _ag_missing:\n"
        f"    raise ValueError('assemble_gears needs every body loose in the "
        f"root, and %s are not — a body already filed cannot be filed again; "
        f"assemble once, at the end' % _ag_missing)\n"
        f"_ag_levels = dict()\n"
        f"for _n in _ag_names:\n"
        f"    _ag_levels[_n] = _gear_levels(root.bRepBodies.itemByName(_n))\n"
        f"    if not _ag_levels[_n]:\n"
        f"        raise ValueError('%s is not a gear built with [spur_gear] or "
        f"[gear_train], so it has no axle to turn on' % _n)\n"
        f"_ag_pairs = set()\n"
        f"for _i, _a in enumerate(_ag_names):\n"
        f"    for _b in _ag_names[_i + 1:]:\n"
        f"        for _ga in _ag_levels[_a]:\n"
        f"            for _gb in _ag_levels[_b]:\n"
        f"                if abs(_ga['module'] - _gb['module']) > 1e-6:\n"
        f"                    continue\n"
        f"                if not (_ga['z_lo'] < _gb['z_hi'] - 0.01 and "
        f"_ga['z_hi'] > _gb['z_lo'] + 0.01):\n"
        f"                    continue\n"
        f"                _d = math.hypot(_ga['cx'] - _gb['cx'], "
        f"_ga['cy'] - _gb['cy'])\n"
        f"                if abs(_d - _ga['module'] * (_ga['teeth'] + "
        f"_gb['teeth']) / 2.0) <= 0.05:\n"
        f"                    _ag_pairs.add((_a, _b))\n"
        f"_ag_alone = [n for n in _ag_names if not any(n in p for p in "
        f"_ag_pairs)]\n"
        f"if len(_ag_names) > 1 and _ag_alone:\n"
        f"    raise ValueError('%s mesh with none of the other gears, so "
        f"nothing would drive them — place each with mesh_with' % _ag_alone)\n"
        f"print('MESHING PAIRS: ' + ', '.join('%s-%s' % p for p in "
        f"sorted(_ag_pairs)))\n")
    steps = [("__check__", "import math\n" + check)]
    for sub_id, sub_args in _assembly_steps(frame, names, pairs, fixed):
        if sub_id == "motion_link":
            key = (sub_args["joint_one"][:-len(" axle")],
                   sub_args["joint_two"][:-len(" axle")])
            sub_args = {**sub_args, "__if__": f"{key!r} in _ag_pairs"}
        steps.append((sub_id, sub_args))
    # READ BACK, NEVER TRUSTED: every gear a part with its joint, the frame
    # grounded, and a link for every pair the check found meshing.
    steps.append(("__check__", (
        f"_ag_occ = dict((o.component.name, o) for o in root.occurrences)\n"
        f"_ag_joints = set(j.name for j in root.joints)\n"
        f"_ag_links = set(l.name for l in root.motionLinks)\n"
        f"_ag_bad = [n for n in _ag_names if n not in _ag_occ "
        f"or n + ' axle' not in _ag_joints]\n"
        f"_ag_bad += ['%s-%s mesh' % p for p in _ag_pairs "
        f"if '%s-%s mesh' % p not in _ag_links]\n"
        f"if {frame!r} not in _ag_occ or not _ag_occ[{frame!r}].isGrounded:\n"
        f"    _ag_bad.append({frame!r} + ' grounded')\n"
        f"if _ag_bad:\n"
        f"    raise ValueError('assemble_gears did not finish: %s' % _ag_bad)\n"
        f"print('ASSEMBLED: %d gears turning on {frame}, %d meshing pairs "
        f"linked' % (len(_ag_names), len(_ag_pairs)))\n")))
    return steps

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
    # READ IT BACK. `20260728_224517` is the run where the plan's numbers never
    # landed: every add was skipped by an `if itemByName(...) is None` guard and
    # the state went on reporting the PREVIOUS design's values, which is the
    # table every reviewer downstream then read. Assigning rather than adding
    # fixed that half; nothing checked that the assignment took. A parameter
    # that is driven by an expression, locked, or written in a unit Fusion
    # rejects leaves the old value in place and raises nothing.
    landed = design.userParameters.itemByName(name)
    if landed is None:
        raise ValueError(
            f"parameter {{name}} does not exist after writing it — the add "
            f"silently did nothing, so every later step reading {{name}} will "
            f"read whatever the document already held")
    got = landed.value * 10.0            # internal cm -> mm
    print(f"{{name}} = {{value}} mm (reads back {{got:.4g}})")
    if abs(got - float(value)) > 1e-6:
        raise ValueError(
            f"parameter {{name}} was set to {{value}} mm and reads back "
            f"{{got:.4g}} mm. It did not take — the parameter is probably "
            f"driven by an expression or locked, so the plan's number is NOT "
            f"what this design is built from")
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
        planner_note="ONE BOW, AND ITS WIDEST POINT IS AT EXACTLY MID-HEIGHT. "
                     "That is not a style, it is what this action builds: the "
                     "arc runs through three points and the middle one sits at "
                     "half the height, so the swell or the waist lands there "
                     "and nowhere else. Reach for it when the side is a single "
                     "curve between the foot and the rim and you want its "
                     "fullest point halfway up. State the rim and foot "
                     "diameters, the height, and the BULGE — how far the "
                     "middle stands out from the straight line joining rim to "
                     "foot. Bulge is signed: positive swells outward, NEGATIVE "
                     "waists inward. A straight side is `revolve_profile`, not "
                     "a bulge of zero. "
                     "ANYTHING ELSE IS `revolve_outline`, and most real "
                     "vessels are anything else: a belly AND a neck is two "
                     "bows, a shoulder that swells before the neck is two, and "
                     "a belly that sits low — which is where a vase's belly "
                     "actually sits — is one bow this action cannot place. "
                     "Asking for those here does not fail; it quietly builds "
                     "the one symmetric arc it can, and a vase planned that "
                     "way came out a lens on a stem that passed every measured "
                     "check downstream.",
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
                     "finishing pass to find. R = 0.05-0.12 x the shorter side. "
                     "IT NEED NOT BE CENTRED ON THE ORIGIN: state "
                     "center_x_mm/center_y_mm to place it, which is how a lid "
                     "sits flush at the hinge edge and inset by a clearance on "
                     "the other three. Nothing here moves a body after it is "
                     "made, so place it in the step that makes it. "
                     "operation `cut` takes the block OUT of the existing "
                     "body named body_name in the same step (a cavity, a "
                     "port opening, a slot through a wall) and `join` adds "
                     "it on (a flange, a boss, a rib) — never a separate "
                     "tool body and a [combine].",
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
            # `revolve_profile` and `loft` both take one of these and this did
            # not, so a rectangular part could only ever stand on z=0 — which
            # made a two-part assembly of blocks unexpressible: a lid and a box
            # would both extrude from the origin and occupy each other. `coord`
            # rather than `mm` for their reason, since 0 is the ordinary value
            # and `mm` refuses it.
            Slot("base_z_mm", "coord",
                 "height the BOTTOM of this block sits at. 0 for a part "
                 "standing on the origin; for a lid resting on a 10 mm box, 10",
                 required=False, default=0.0),
            # EVERY BLOCK THIS CATALOG MAKES WAS CENTRED ON THE ORIGIN, so a
            # lid inset by a clearance on three sides and flush at the back —
            # the ordinary hinged-box shape, because the hinge needs the back
            # flush — could not be asked for at all. 20260915_172014 stalled
            # hand-writing exactly that and invented `setStartExtent` three
            # times. `center_x_mm`/`center_y_mm` are the names `hole`,
            # `cut_pocket` and `counterbore` already use for a position in
            # this plane, and `coord` rather than `mm` for `base_z_mm`'s
            # reason: 0 is the ordinary value and `mm` refuses it. At 0 the
            # arithmetic below is byte for byte what it has always been.
            Slot("center_x_mm", "coord",
                 "X the block's CENTRE sits at. 0 centres it on the origin, "
                 "which is where every block in this catalog has stood until "
                 "now; for a block spanning x=-39.5..39.5, 0, and for one "
                 "spanning y=-29.5..30, 0.25",
                 required=False, default=0.0),
            Slot("center_y_mm", "coord",
                 "Y the block's CENTRE sits at", required=False, default=0.0),
            # ONE FEATURE, NOT A TOOL AND A COMBINE. Every cut this catalog
            # could make with a block was a second body and a [combine]: a
            # construction plane, a sketch, an extrude and a combine, and a
            # combine that fails ("the cut removed nothing") with the tool
            # left lying in the design. 31 of the logged combines were that
            # pair. `rod` already took an operation; this is the same three.
            Slot("operation", "enum",
                 "new body named body_name; or `join` onto / `cut` out of the "
                 "EXISTING body named body_name, as one feature",
                 required=False, default="new",
                 choices=("new", "join", "cut")),
        ),
        template='''\
import math
''' + EXTRUDE_FN + '''\
hx, hy = {length_mm} / 2.0, {width_mm} / 2.0
cx, cy = {center_x_mm}, {center_y_mm}
r = {corner_r_mm}
op = {operation}
target = root.bRepBodies.itemByName({body_name}) if op != "new" else None
if op != "new" and target is None:
    raise ValueError(
        f"no body named {body_name} to {{op}} this block into. The root holds "
        f"{{[b.name for b in root.bRepBodies]}}")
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
# THE SKETCH IS ALWAYS ON XY, and a raised block STARTS its extrude at
# base_z_mm (`_lift`, below). It used to sketch on an offset construction
# plane, which is a third feature on the timeline for every block that does
# not stand on z=0 — 13 of 52 in 20261008_181909. An offset start was probed
# live on 2026-10-09: a sketch on XY extruded from 20 mm lands z 20..25, and a
# cut started the same way removes exactly its volume.
sk = root.sketches.add(root.xYConstructionPlane)
poly(sk, [(cx - hx, cy - hy), (cx + hx, cy - hy),
          (cx + hx, cy + hy), (cx - hx, cy + hy)])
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
inp = root.features.extrudeFeatures.createInput(prof, {{
    "new": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
    "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
    "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
}}[op])
inp.setDistanceExtent(False, val_mm({height_mm}))
_lift(inp, {base_z_mm})
if target is not None:
    # SCOPED TO THE BODY NAMED: an unscoped cut takes every body it passes
    # through, and an unscoped join fuses whatever it touches.
    body = _into(
        root.features.extrudeFeatures, inp, target, {body_name}, op,
        ({length_mm} * {width_mm} - (4.0 - math.pi) * r * r) * {height_mm},
        f"block x {{cx - hx:.1f}}..{{cx + hx:.1f}}, y {{cy - hy:.1f}}.."
        f"{{cy + hy:.1f}}, z {base_z_mm}..{{{base_z_mm} + {height_mm}:.1f}} mm")
else:
    # A NEW BODY is checked where it stands; a join or a cut is checked by
    # `_into` against the body it changed.
    feat = root.features.extrudeFeatures.add(inp)
    body = feat.bodies.item(0)
    body.name = {body_name}
    bb = body.boundingBox
    _z_lo, _z_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
    _x_lo, _x_hi = bb.minPoint.x * 10.0, bb.maxPoint.x * 10.0
    _y_lo, _y_hi = bb.minPoint.y * 10.0, bb.maxPoint.y * 10.0
    print(f"{{body.name}} volume {{body.physicalProperties.volume * 1000:.1f}} mm3, "
          f"{{(bb.maxPoint.x - bb.minPoint.x) * 10:.1f}} x "
          f"{{(bb.maxPoint.y - bb.minPoint.y) * 10:.1f}} mm footprint, "
          f"corner R{corner_r_mm}, x {{_x_lo:.1f}}..{{_x_hi:.1f}}, "
          f"y {{_y_lo:.1f}}..{{_y_hi:.1f}}, z {{_z_lo:.1f}}..{{_z_hi:.1f}} mm")
    # CHECKED, not merely printed — `revolve_profile`'s own lesson, which cost a
    # water bottle built inside out. A block that landed somewhere other than
    # where it was asked to stand builds cleanly and reports success, and on a
    # single part nothing downstream can see it; the moment a second part stacks
    # on this one it is the difference between an assembly and two solids
    # occupying each other.
    #
    # ALL THREE AXES, and the two new ones are not symmetry with the first. A
    # rounded corner is TANGENT to both sides, so it stays inside the corner and
    # moves no extent: the box of this block is exactly its footprint about its
    # centre, whatever corner_r_mm is, which makes this an identity rather than a
    # tolerance. And it is the only thing that can see the sketch plane's own
    # orientation. A CENTRED rectangle is symmetric about both axes, so a plane
    # whose sketch-x ran the other way, or whose axes were swapped, drew the
    # identical loop and nothing could tell — which is how `sweep_handle` and
    # `revolve_profile` each shipped a sign defect on a plane that had "worked"
    # for a symmetric case. The moment a centre is off-origin the mistake has
    # somewhere to show, and this is where it shows.
    if abs(_z_lo - {base_z_mm}) > 0.05 or abs(_z_hi - ({base_z_mm} + {height_mm})) > 0.05:
        raise ValueError(
            f"{body_name} was asked to stand z {base_z_mm}.."
            f"{{{base_z_mm} + {height_mm}:.1f}} mm and landed z {{_z_lo:.1f}}.."
            f"{{_z_hi:.1f}} mm")
    if abs(_x_lo - (cx - hx)) > 0.05 or abs(_x_hi - (cx + hx)) > 0.05 \
            or abs(_y_lo - (cy - hy)) > 0.05 or abs(_y_hi - (cy + hy)) > 0.05:
        raise ValueError(
            f"{body_name} was asked for x {{cx - hx:.1f}}..{{cx + hx:.1f}}, "
            f"y {{cy - hy:.1f}}..{{cy + hy:.1f}} mm and landed x {{_x_lo:.1f}}.."
            f"{{_x_hi:.1f}}, y {{_y_lo:.1f}}..{{_y_hi:.1f}} mm — the footprint is "
            f"the right size and in the wrong place, so the sketch plane's axes "
            f"are not the world's")
''',
    ),
    Action(
        id="extrude_polygon",
        purpose="Extrude a regular polygon into a prism — a hex knob, an "
                "octagonal base, a triangular bracket gusset.",
        planner_note="The catalog's other body-makers are round (revolve, "
                     "loft) or square (extrude_rectangle), so anything faceted "
                     "had to be hand-written. State the number of sides, the "
                     "size across, and WHICH size that is — a hexagon is 15% "
                     "wider corner-to-corner than flat-to-flat, and reading "
                     "one as the other builds a part that is silently the "
                     "wrong size. Round the vertical corners afterwards with "
                     "`fillet_edges`. operation `join` stands it on an "
                     "existing body in one step — a boss on an enclosure "
                     "floor, sunk into the floor it stands on — and `cut` "
                     "takes it out of one (a hex recess for a nut).",
        expect="one new solid body whose volume equals the polygon's own area "
               "times the height, standing base_z_mm..base_z_mm+height_mm "
               "(z=0.. when base_z_mm is left out)",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("sides", "num", "how many sides (3-24)"),
            Slot("across_mm", "mm", "the size across the polygon"),
            Slot("height_mm", "mm", "size along Z"),
            # The slot that stops a hexagon coming out 15% too big. Across
            # FLATS is how hex stock, nuts and spanners are specified in the
            # real world, so it is the default; across CORNERS is the only
            # measure that means anything for an odd number of sides, since
            # there a flat sits opposite a vertex and "across the flats" names
            # no single distance at all.
            Slot("measured_across", "enum",
                 "flats: the distance between two opposite faces, as a nut is "
                 "specified — EVEN number of sides only. corners: the diameter "
                 "of the circle through the vertices, meaningful for any number",
                 choices=("flats", "corners"), required=False, default="flats"),
            Slot("rotate_deg", "deg",
                 "turn the polygon about Z; 0 puts a vertex on +X",
                 required=False, default=0.0),
            # Placement, the same three slots extrude_ellipse has. Without
            # them a polygon could only stand at the origin from z=0, and a
            # builder placing a boss at (38, 23.5) at z=2.5 — which is what a
            # plan says — sent these names anyway, was refused, and fell back to
            # a SQUARE block under its own body name (20261008_144235).
            Slot("center_x_mm", "coord", "centre of the polygon, X",
                 required=False, default=0.0),
            Slot("center_y_mm", "coord", "centre of the polygon, Y",
                 required=False, default=0.0),
            Slot("base_z_mm", "coord",
                 "height the BOTTOM of the body sits at", required=False,
                 default=0.0),
            Slot("operation", "enum",
                 "new body named body_name; or `join` onto / `cut` out of the "
                 "EXISTING body named body_name, as one feature — a boss "
                 "standing on a floor, a hex recess for a nut",
                 required=False, default="new",
                 choices=("new", "join", "cut")),
        ),
        template='''\
''' + EXTRUDE_FN + '''\
import math
n = int({sides})
if n < 3 or n > 24:
    raise ValueError(
        f"a polygon has 3 to 24 sides here, not {{n}} — for a round body use "
        f"revolve_profile or loft, which build a real circle rather than a "
        f"24-sided approximation of one")
across = {across_mm}
# ACROSS THE FLATS IS NOT A DISTANCE ON AN ODD POLYGON. A pentagon has a vertex
# opposite every face, so "flat to flat" names nothing; silently treating it as
# the circumdiameter would build a part 1/cos(36 deg) = 24% too small.
if {measured_across} == "flats" and n % 2:
    raise ValueError(
        f"a {{n}}-sided polygon has a VERTEX opposite every flat, so there is "
        f"no across-flats distance to build to. State measured_across as "
        f"'corners' (the circle through the vertices) and give that diameter")
# The circumradius is what the sketch is drawn from; everything else converts
# into it here, once, rather than in a builder's head.
if {measured_across} == "flats":
    R = (across / 2.0) / math.cos(math.pi / n)
else:
    R = across / 2.0
start = math.radians({rotate_deg})
cx, cy = {center_x_mm}, {center_y_mm}
pts = [(cx + R * math.cos(start + 2.0 * math.pi * k / n),
        cy + R * math.sin(start + 2.0 * math.pi * k / n)) for k in range(n)]
# On XY, started at base_z_mm — see extrude_rectangle: no construction plane.
sk = root.sketches.add(root.xYConstructionPlane)
op = {operation}
target = root.bRepBodies.itemByName({body_name}) if op != "new" else None
if op != "new" and target is None:
    raise ValueError(
        f"no body named {body_name} to {{op}} this prism into. The root holds "
        f"{{[b.name for b in root.bRepBodies]}}")
# poly() chains AND closes: an open loop leaves profiles.count at 0 and the
# extrude dies on "Bad index parameter", naming neither the sketch nor the gap.
poly(sk, pts)
prof = profile_of(sk)
ext = root.features.extrudeFeatures
inp = ext.createInput(prof, {{
    "new": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
    "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
    "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
}}[op])
inp.setDistanceExtent(False, val_mm({height_mm}))
_lift(inp, {base_z_mm})
if target is not None:
    # One feature onto (or out of) the body named — a boss on a floor, a
    # hex recess for a nut — checked by `_into` against the body it changed.
    _into(ext, inp, target, {body_name}, op,
          (n / 2.0) * R * R * math.sin(2.0 * math.pi / n) * {height_mm},
          f"prism x {{cx - R:.1f}}..{{cx + R:.1f}}, y {{cy - R:.1f}}.."
          f"{{cy + R:.1f}}, z {base_z_mm}..{{{base_z_mm} + {height_mm}:.1f}} mm")
else:
    feat = ext.add(inp)
    body = feat.bodies.item(0)
    body.name = {body_name}
    built = body.physicalProperties.volume * 1000
    # A PRISM'S VOLUME IS EXACT, so this is an equality rather than a bound. The
    # failure it catches is the one this catalog keeps meeting: a body that builds
    # cleanly, reports success and is the wrong size. A polygon drawn from the
    # across-flats figure as though it were the circumdiameter comes out 15% small
    # on a hexagon, and no downstream check measures a facet count.
    area = (n / 2.0) * R * R * math.sin(2.0 * math.pi / n)
    expected = area * {height_mm}
    across_flats = 2.0 * R * math.cos(math.pi / n)
    print(f"{{body.name}}: {{n}} sides, {{2 * R:.2f}} mm across corners / "
          f"{{across_flats:.2f}} mm across flats, volume {{built:.1f}} mm3 "
          f"(expected {{expected:.1f}})")
    if abs(built - expected) > 0.005 * expected:
        raise ValueError(
            f"{body_name} came out {{built:.1f}} mm3 where a {{n}}-gon "
            f"{{2 * R:.2f}} mm across corners by {height_mm} mm tall is "
            f"{{expected:.1f}} mm3. The profile is not the polygon that was asked "
            f"for — check sides and measured_across")
    _bb = body.boundingBox
    _z_lo, _z_hi = _bb.minPoint.z * 10.0, _bb.maxPoint.z * 10.0
    _mid_x = (_bb.minPoint.x + _bb.maxPoint.x) * 5.0
    _mid_y = (_bb.minPoint.y + _bb.maxPoint.y) * 5.0
    if abs(_z_lo - {base_z_mm}) > 0.05 or abs(_z_hi - ({base_z_mm} + {height_mm})) > 0.05:
        raise ValueError(
            f"{body_name} was asked to stand z {base_z_mm}.."
            f"{{{base_z_mm} + {height_mm}:.1f}} mm and landed z {{_z_lo:.1f}}.."
            f"{{_z_hi:.1f}} mm")
    # A polygon's bounding box is symmetric only for an even count of sides on the
    # axes, so this compares the CENTRE of the box with a tolerance of one
    # circumradius rather than demanding equality.
    if abs(_mid_x - cx) > R or abs(_mid_y - cy) > R:
        raise ValueError(
            f"{body_name} was asked to be centred at ({{cx}}, {{cy}}) mm and its box "
            f"is centred at ({{_mid_x:.1f}}, {{_mid_y:.1f}}) mm")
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
                 choices=("top", "bottom"), kernel_optional=True),
            Slot("open_faces", "selector",
                 "instead of open_face: the faces to remove, picked by what "
                 "they are, e.g. faces(normal=\"+x\") for a side. Give this "
                 "or open_face, not both",
                 required=False, default=None, kernel_only=True),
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
# A WALL AS THICK AS THE BODY LEAVES NO CAVITY. 20260910_181603 shelled a 2 mm
# lid plate with a 2 mm wall, open at the bottom, and Fusion answered "Shell2 /
# Compute Failed // ASM_RBI_INTERNAL" — nothing in it names the cause, and the
# builder re-sent the identical call twice. Opened at a cap, a shell needs more
# than one wall of height and more than two walls of width to leave anything.
_bb = body.boundingBox
_ext = ((_bb.maxPoint.x - _bb.minPoint.x) * 10.0,
        (_bb.maxPoint.y - _bb.minPoint.y) * 10.0,
        (_bb.maxPoint.z - _bb.minPoint.z) * 10.0)
# 0.01 mm of slack, because the extent is read in cm and scaled: a plate exactly
# as thick as its wall reads 2.000000000000002 mm, and `>=` alone lets it by.
if ({wall_mm} >= _ext[2] - 0.01
        or 2.0 * {wall_mm} >= min(_ext[0], _ext[1]) - 0.01):
    raise ValueError(
        f"a {wall_mm} mm wall leaves no cavity in {body_name}: it is "
        f"{{_ext[0]:.1f}} x {{_ext[1]:.1f}} x {{_ext[2]:.1f}} mm, and shelling "
        f"it open at the {open_face} needs more than one wall of height and "
        f"more than two walls of width. Make the body thicker than its wall, "
        f"or use a thinner wall — resending this cannot succeed")
# THE FACE IS CHOSEN BY WHICH WAY IT LOOKS, NEVER BY HOW HIGH ITS BOX REACHES.
# On a revolved body the lateral CYLINDER face and the top cap share a
# maxPoint.z, so `max(body.faces, key=maxPoint.z)` returns whichever Fusion
# happens to iterate first — the side. Measured on Fusion 2704.1.36 against a
# Ø90 x 100 cylinder: it picked the Cylinder, and shelling that split the mug
# into TWO 25446.9 mm3 discs while printing a cheerful success line.
def _looks(f):
    # A PLANE'S OWN NORMAL IS NOT THE WAY THE FACE LOOKS. An extrude's bottom
    # face lies on its sketch plane, whose normal points UP, with the face's
    # parameterisation reversed — so 20260910_151335 asked this action for a
    # plate's 'bottom' face and was told it had none. The add-in's own state
    # export already flips it (`_overhang`); the templates did not.
    n = f.geometry.normal
    s = -1.0 if getattr(f, "isParamReversed", False) else 1.0
    return (s * n.x, s * n.y, s * n.z)


up = 1.0 if {open_face} == "top" else -1.0
flat = [f for f in body.faces
        if isinstance(f.geometry, adsk.core.Plane)
        and _looks(f)[2] * up > 0.0]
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
        id="sweep",
        purpose="Carry a profile along a 3-D path: a new body, or joined to "
                "or cut from one. Rails, cables, pipes, handles, wires.",
        planner_note="Give the path as points (x,y,z) and say whether it is "
                     "a smooth spline through them, a polyline with sharp "
                     "corners, or an arc (exactly three points: start, one "
                     "on the arc, end). The profile (a circle, a rectangle "
                     "or an outline) sits at the first point, square to the "
                     "path. To JOIN to a body, start and end the path "
                     "INSIDE it: a path that only touches the surface "
                     "joins nothing and is refused.",
        expect="a SweepFeature in the timeline; the body's volume is the "
               "profile's area times the path's length (a new body), more "
               "than before and still ONE piece (join), or less (cut)",
        tags=("sweep", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join to or cut from"),
            Slot("path_points_mm", "points3",
                 "the path in mm, from its start: x,y,z; x,y,z; ..."),
            Slot("profile", "enum", "the section carried along the path",
                 choices=("circle", "rect", "outline"), required=False,
                 default="circle"),
            Slot("profile_dia_mm", "mm", "diameter of a circle profile",
                 required=False, default=None),
            Slot("profile_width_mm", "mm",
                 "rect: size to the right of the direction of travel",
                 required=False, default=None),
            Slot("profile_height_mm", "mm",
                 "rect: size along the path's up (world Z; X if the path "
                 "starts along Z)", required=False, default=None),
            Slot("profile_outline_mm", "points",
                 "outline: points (right, up) or (right, up, bulge) in mm "
                 "from the path's first point", required=False, default=None),
            Slot("path_style", "enum", "how the path runs through its points",
                 choices=("spline", "polyline", "arc"), required=False,
                 default="spline"),
            Slot("operation", "enum", "new body, join to one, or cut from one",
                 choices=("new", "join", "cut"), required=False,
                 default="new"),
        ),
        template="",
    ),
    Action(
        id="extrude_profile",
        purpose="Draw a profile on ANY plane or planar face and push it "
                "along the normal: a new body, a join or a cut. A circle, "
                "rectangle, slot, ellipse, outline with arcs and rounded "
                "corners, or a closed spline. Bosses, pockets, through "
                "cuts, plates standing in any orientation.",
        planner_note="Say WHERE: a plane (xy, xz or yz) with an offset along "
                     "its normal, or a face of a body picked with a "
                     "selector (on_face). The profile's coordinates are "
                     "(u, v) in that plane: xy is x,y (normal +z), yz is "
                     "y,z (normal +x), xz is x,z (normal -y); on a face u "
                     "is the world x axis (y when the face is square to x) "
                     "and the origin is the world origin projected onto "
                     "the face, so a position on a face reads as its world "
                     "coordinate. On a face a join goes OUT of the body and "
                     "a cut goes IN unless you say direction. Give a "
                     "distance_mm, or through=yes for a cut through "
                     "everything.",
        expect="an ExtrudeFeature (new), JoinFeature or CutFeature; a new "
               "body's volume is the profile's area times the distance; a "
               "join is more volume and still ONE piece; a cut is less",
        tags=("extrude", "body", "profile"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join to or cut from"),
            Slot("shape", "enum", "the profile",
                 choices=("rect", "circle", "slot", "ellipse", "outline",
                          "spline"), required=False, default="rect"),
            Slot("plane", "enum", "the plane it is drawn on, unless on_face "
                 "is given", choices=("xy", "xz", "yz"), required=False,
                 default="xy"),
            Slot("offset_mm", "coord", "move the plane along its normal",
                 required=False, default=0.0),
            Slot("on_face", "selector",
                 "draw on this planar face instead, e.g. "
                 "faces(normal=\"+z\", at=\"max z\")", required=False,
                 default=None),
            Slot("face_body", "name",
                 "the body that face belongs to (default body_name)",
                 required=False, default=None),
            Slot("center_u_mm", "coord", "centre of a circle, rect, slot or "
                 "ellipse, along u", required=False, default=0.0),
            Slot("center_v_mm", "coord", "...and along v", required=False,
                 default=0.0),
            Slot("dia_mm", "mm", "circle: diameter", required=False,
                 default=None),
            Slot("length_mm", "mm", "rect, slot: size along u; ellipse: the "
                 "diameter along u", required=False, default=None),
            Slot("width_mm", "mm", "rect, slot: size along v; ellipse: the "
                 "diameter along v", required=False, default=None),
            Slot("corner_r_mm", "num", "rect or outline: round every corner",
                 required=False, default=0.0),
            Slot("outline_mm", "points",
                 "outline or spline: u,v; u,v; ... in mm, closed for you; a "
                 "third number on an outline point is the bulge of the edge "
                 "leaving it", required=False, default=None),
            Slot("distance_mm", "mm", "how far along the normal",
                 required=False, default=None),
            Slot("through", "enum", "yes: a cut all the way through",
                 choices=("no", "yes"), required=False, default="no"),
            Slot("direction", "enum", "normal, reverse, or symmetric about "
                 "the plane", choices=("normal", "reverse", "symmetric"),
                 required=False, default=None),
            Slot("operation", "enum", "new body, join to one, or cut from "
                 "one", choices=("new", "join", "cut"), required=False,
                 default="new"),
        ),
        template="",
    ),
    Action(
        id="revolve_section",
        purpose="Draw a profile on any plane or planar face and turn it "
                "about a line in that plane: a new body, a join or a cut. "
                "Any axis, any angle, not only about the z axis.",
        planner_note="Give the profile as for extrude_profile, and the axis "
                     "as u1,v1,u2,v2 (two points) in the same plane. The whole "
                     "profile must lie on one side of the axis. angle_deg "
                     "under 360 makes a partial turn (a quarter ring, a "
                     "wedge). To turn a half-profile about the z axis draw "
                     "it on xz and take the axis 0,0,0,1.",
        expect="a RevolveFeature; a new body's volume is the profile's area "
               "times the path its centroid travels",
        tags=("revolve", "body", "profile"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join to or cut from"),
            Slot("axis_mm", "numlist",
                 "the axis as two points in the plane: u1,v1,u2,v2"),
            Slot("shape", "enum", "the profile",
                 choices=("outline", "rect", "circle", "slot", "ellipse",
                          "spline"), required=False, default="outline"),
            Slot("plane", "enum", "the plane it is drawn on, unless on_face "
                 "is given", choices=("xy", "xz", "yz"), required=False,
                 default="xz"),
            Slot("offset_mm", "coord", "move the plane along its normal",
                 required=False, default=0.0),
            Slot("on_face", "selector", "draw on this planar face instead",
                 required=False, default=None),
            Slot("face_body", "name",
                 "the body that face belongs to (default body_name)",
                 required=False, default=None),
            Slot("center_u_mm", "coord", "centre of a circle, rect, slot or "
                 "ellipse, along u", required=False, default=0.0),
            Slot("center_v_mm", "coord", "...and along v", required=False,
                 default=0.0),
            Slot("dia_mm", "mm", "circle: diameter", required=False,
                 default=None),
            Slot("length_mm", "mm", "rect, slot, ellipse: size along u",
                 required=False, default=None),
            Slot("width_mm", "mm", "rect, slot, ellipse: size along v",
                 required=False, default=None),
            Slot("corner_r_mm", "num", "rect or outline: round every corner",
                 required=False, default=0.0),
            Slot("outline_mm", "points",
                 "outline or spline: u,v; u,v; ... in mm; a third number is "
                 "the bulge of the edge leaving the point", required=False,
                 default=None),
            Slot("angle_deg", "deg", "how far to turn, up to 360",
                 required=False, default=360.0),
            Slot("operation", "enum", "new body, join to one, or cut from "
                 "one", choices=("new", "join", "cut"), required=False,
                 default="new"),
        ),
        template="",
    ),
    Action(
        id="loft_sections",
        purpose="A solid through circles or rectangles at distances along "
                "the normal of any plane or planar face, each with its own "
                "size and centre: a taper, a transition from round to "
                "square, a bottle's neck. A new body, a join or a cut.",
        planner_note="List the sections as parallel lists, one value for "
                     "each: distances_mm along the normal (increasing, e.g. "
                     "0,40,90), sizes_mm (diameters for circles, lengths "
                     "along u for rects), widths_mm (rects only), and "
                     "optionally centers_u_mm / centers_v_mm to shift a "
                     "section sideways. All sections are the same shape. "
                     "ruled=yes joins them with straight lines instead of "
                     "a smooth blend.",
        expect="a LoftFeature; its volume lies between the smallest and the "
               "largest section carried the whole way",
        tags=("loft", "body", "profile"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join to or cut from"),
            Slot("distances_mm", "numlist",
                 "where each section is, along the normal, increasing"),
            Slot("sizes_mm", "numlist",
                 "circle: diameters; rect: lengths along u"),
            Slot("section", "enum", "the shape of every section",
                 choices=("circle", "rect"), required=False,
                 default="circle"),
            Slot("widths_mm", "numlist", "rect: sizes along v",
                 required=False, default=None),
            Slot("centers_u_mm", "numlist", "each section's centre along u",
                 required=False, default=None),
            Slot("centers_v_mm", "numlist", "each section's centre along v",
                 required=False, default=None),
            Slot("ruled", "enum", "straight blends between sections",
                 choices=("no", "yes"), required=False, default="no"),
            Slot("plane", "enum", "the plane of the first section's "
                 "distance 0", choices=("xy", "xz", "yz"), required=False,
                 default="xy"),
            Slot("offset_mm", "coord", "move the plane along its normal",
                 required=False, default=0.0),
            Slot("on_face", "selector", "use this planar face as the plane "
                 "instead", required=False, default=None),
            Slot("face_body", "name",
                 "the body that face belongs to (default body_name)",
                 required=False, default=None),
            Slot("operation", "enum", "new body, join to one, or cut from "
                 "one", choices=("new", "join", "cut"), required=False,
                 default="new"),
        ),
        template="",
    ),
    Action(
        id="drill",
        purpose="Holes in a planar face, in any orientation: simple, "
                "counterbore, countersink or tapped (M2..M12 at the tap "
                "drill), blind or through, several at once.",
        planner_note="Pick the face with a selector (on_face, e.g. "
                     "faces(normal=\"+z\", at=\"max z\")) and give the "
                     "centres as two lists, centers_u_mm and centers_v_mm, "
                     "one value for each hole. Positions on a face are "
                     "world coordinates: u is x and v is y on a top face; "
                     "u is y and v is z on a face square to x. Holes go "
                     "INTO the body. Leave depth_mm out for a through "
                     "hole. A counterbore needs cbore_dia_mm and "
                     "cbore_depth_mm; a countersink csk_dia_mm (and "
                     "csk_angle_deg, 90 by default); a tapped hole names "
                     "its thread (M3) instead of a diameter and is drilled "
                     "at the tap size (the helix is not modelled).",
        expect="a HoleFeature; the body loses the holes' volume; a through "
               "hole adds one hole through it (genus), a blind one adds "
               "none",
        tags=("hole", "cut", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to drill"),
            Slot("on_face", "selector",
                 "the planar face the holes start on, e.g. "
                 "faces(normal=\"+z\", at=\"max z\")"),
            Slot("centers_u_mm", "numlist", "each hole's position along u "
                 "on that face"),
            Slot("centers_v_mm", "numlist", "...and along v (the same "
                 "number of values)"),
            Slot("dia_mm", "mm", "diameter (not for a tapped hole)",
                 required=False, default=None),
            Slot("depth_mm", "mm", "how deep; leave out for a through hole",
                 required=False, default=None),
            Slot("kind", "enum", "the kind of hole",
                 choices=("simple", "counterbore", "countersink", "tapped"),
                 required=False, default="simple"),
            Slot("cbore_dia_mm", "mm", "counterbore: its diameter",
                 required=False, default=None),
            Slot("cbore_depth_mm", "mm", "counterbore: its depth",
                 required=False, default=None),
            Slot("csk_dia_mm", "mm", "countersink: its diameter at the face",
                 required=False, default=None),
            Slot("csk_angle_deg", "deg", "countersink: the cone's included "
                 "angle", required=False, default=90.0),
            Slot("thread", "enum", "tapped: the thread",
                 choices=("M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10",
                          "M12"), required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="mirror",
        purpose="Reflect a body in a plane or a planar face: a mirrored "
                "copy, the body joined to its own reflection, or the body "
                "flipped in place.",
        planner_note="Name the plane (xy, xz, yz with an offset) or a face "
                     "(on_face, optionally of another body via face_body). "
                     "operation copy needs result_name; join fuses the body "
                     "with its reflection and needs them to touch (model "
                     "half and mirror it in the face they share); replace "
                     "moves the body to its reflection.",
        expect="a MirrorFeature; the copy weighs what the original does",
        tags=("mirror", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to reflect"),
            Slot("plane", "enum", "the mirror plane, unless on_face is given",
                 choices=("xy", "xz", "yz"), required=False, default="yz"),
            Slot("offset_mm", "coord", "move the plane along its normal",
                 required=False, default=0.0),
            Slot("on_face", "selector", "mirror in this planar face instead",
                 required=False, default=None),
            Slot("face_body", "name",
                 "the body that face belongs to (default body_name)",
                 required=False, default=None),
            Slot("operation", "enum", "copy, join or replace",
                 choices=("copy", "join", "replace"), required=False,
                 default="copy"),
            Slot("result_name", "name", "the copy's name (operation copy)",
                 required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="transform",
        purpose="Move and turn a body (or a copy of it): rotate about the x, "
                "y or z axis through any point, then translate.",
        planner_note="The rotation is done FIRST, about the axis (x, y or "
                     "z) through the point about_x/y/z_mm, then the body is "
                     "moved by dx/dy/dz. A positive angle turns right-handed "
                     "about the axis. copy_as leaves the original where it "
                     "is and puts the moved copy under a new name; a copy "
                     "that overlaps the original is refused.",
        expect="a MoveFeature; the body weighs what it did, and sits where "
               "the turn and move put it",
        tags=("transform", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to move"),
            Slot("dx_mm", "coord", "move along x", required=False,
                 default=0.0),
            Slot("dy_mm", "coord", "move along y", required=False,
                 default=0.0),
            Slot("dz_mm", "coord", "move along z", required=False,
                 default=0.0),
            Slot("rotate_deg", "deg", "turn, right-handed about the axis",
                 required=False, default=0.0),
            Slot("axis", "enum", "the axis it turns about",
                 choices=("x", "y", "z"), required=False, default="z"),
            Slot("about_x_mm", "coord", "a point the axis passes through: x",
                 required=False, default=0.0),
            Slot("about_y_mm", "coord", "...y", required=False, default=0.0),
            Slot("about_z_mm", "coord", "...z", required=False, default=0.0),
            Slot("copy_as", "name", "make the moved copy under this name "
                 "and keep the original", required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="split",
        purpose="Cut a body in two by a plane or the plane of a planar "
                "face; keep one side, or both as two bodies.",
        planner_note="The plane is a named plane with an offset, or a face "
                     "(on_face, optionally of another body via face_body). "
                     "keep=above keeps the side the plane's normal points "
                     "to (xy +z, yz +x, xz -y; a face's outward normal); "
                     "below the other; both makes two bodies: body_name "
                     "keeps the side below and other_name takes the side "
                     "above. A side that would be several pieces is "
                     "refused.",
        expect="a SplitFeature; the two sides' volumes add up to the "
               "original's",
        tags=("split", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to cut"),
            Slot("plane", "enum", "the plane, unless on_face is given",
                 choices=("xy", "xz", "yz"), required=False, default="xy"),
            Slot("offset_mm", "coord", "move the plane along its normal",
                 required=False, default=0.0),
            Slot("on_face", "selector", "cut at this planar face's plane "
                 "instead", required=False, default=None),
            Slot("face_body", "name",
                 "the body that face belongs to (default body_name)",
                 required=False, default=None),
            Slot("keep", "enum", "which side to keep",
                 choices=("above", "below", "both"), required=False,
                 default="both"),
            Slot("other_name", "name", "keep=both: the name of the side "
                 "above the plane", required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="pattern_along",
        purpose="Copies of a body at equal spacing along a path (a line, an "
                "arc or a spline), optionally turned to follow it.",
        planner_note="The body is the first copy, and it should sit at the "
                     "path's first point. count includes it; the copies are "
                     "named Body_2, Body_3, ... Give the path as points "
                     "and say whether it is a polyline, a spline or an arc "
                     "(three points). Two points make a straight row in "
                     "any direction. align=yes turns each copy to follow "
                     "the path's direction. Copies that overlap are "
                     "refused.",
        expect="count - 1 new bodies; the spacing is the path's length "
               "divided by count - 1",
        tags=("pattern", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to repeat"),
            Slot("path_points_mm", "points3",
                 "the path, from its start: x,y,z; x,y,z; ..."),
            Slot("count", "num", "how many bodies there are AFTERWARDS, "
                 "including the original"),
            Slot("path_style", "enum", "how the path runs through its points",
                 choices=("polyline", "spline", "arc"), required=False,
                 default="polyline"),
            Slot("align", "enum", "turn each copy to follow the path",
                 choices=("no", "yes"), required=False, default="no"),
        ),
        template="",
    ),
    Action(
        id="offset_body",
        purpose="Grow or shrink a whole body evenly on every face: a clearance "
                "round a part, a wall inside one, a mould's cavity.",
        planner_note="A positive distance grows the body by that much on "
                     "every side (rounding its convex edges); a negative "
                     "one shrinks it. A shrink cannot take a rounded "
                     "corner tighter than its radius, and it cannot be more "
                     "than half the thinnest direction. To make a hollow "
                     "part, copy the body, offset the copy inward and cut "
                     "it out with combine.",
        expect="an OffsetFeature; the bounding box moved by the distance on "
               "all six sides",
        tags=("offset", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to grow or shrink"),
            Slot("distance_mm", "coord", "positive grows, negative shrinks"),
        ),
        template="",
    ),
    Action(
        id="thicken",
        purpose="A layer of constant thickness on picked faces of a body: "
                "joined to it, or as a new body (a skin, a pad, a gasket).",
        planner_note="Pick the faces with a selector, e.g. "
                     "faces(normal=\"+z\", at=\"max z\"). direction out "
                     "builds the layer on the outside of those faces and "
                     "joins it; direction in builds it inside (give it as a "
                     "NEW body, a skin cut from the body's face). For a "
                     "new layer give it a name of its own as body_name and "
                     "the body the faces belong to as face_body.",
        expect="a ThickenFeature; the body gains area x thickness",
        tags=("thicken", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the body to join to, or the name of the new layer"),
            Slot("faces", "selector", "the faces to thicken"),
            Slot("thickness_mm", "mm", "the layer's thickness"),
            Slot("face_body", "name",
                 "the body the faces belong to (default body_name)",
                 required=False, default=None),
            Slot("direction", "enum", "out of the faces or into the body",
                 choices=("out", "in"), required=False, default="out"),
            Slot("operation", "enum", "join to the body, or make a new body",
                 choices=("join", "new"), required=False, default="join"),
        ),
        template="",
    ),
    Action(
        id="draft",
        purpose="Tilt flat side faces by a draft angle so the part releases "
                "from a mould (or a printer's bed) opening along a pull "
                "direction.",
        planner_note="Pick the side faces with a selector, give the angle "
                     "and the direction the mould opens (pull, e.g. +z). "
                     "Each face turns about its line on the neutral plane "
                     "(by default the foot of the picked faces, which makes "
                     "the draft only remove material) so the part narrows "
                     "toward the pull. Flat faces only; a round wall is a "
                     "cone, made with revolve_section.",
        expect="a DraftFeature; the picked faces lean by the angle and "
               "nothing else moved",
        tags=("draft", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to draft"),
            Slot("faces", "selector", "the flat side faces to tilt"),
            Slot("angle_deg", "deg", "the draft angle, up to 45"),
            Slot("pull", "enum", "the direction the mould opens",
                 choices=("+x", "-x", "+y", "-y", "+z", "-z"),
                 required=False, default="+z"),
            Slot("neutral_mm", "coord", "where the neutral plane is, along "
                 "the pull axis (default: the foot of the faces)",
                 required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="text_on_face",
        purpose="A label on any planar face, in any orientation: cut in, or "
                "standing proud.",
        planner_note="Pick the face with a selector. The text runs along u "
                     "and up v of that face (on a top face u is x and v is "
                     "y; on a face square to x u is y and v is z), centred "
                     "on centre_u/v in the face's world coordinates, then "
                     "turned by rotate_deg. engrave cuts into the part "
                     "(keep depth under the thickness); raise stands the "
                     "letters out of the face. A centre off the face is "
                     "refused.",
        expect="a CutFeature (engrave) or JoinFeature (raise); the body "
               "changes by the letters' area x depth",
        tags=("text", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to mark"),
            Slot("text", "text", "the label"),
            Slot("on_face", "selector", "the planar face it goes on"),
            Slot("cap_height_mm", "mm", "height of a capital letter"),
            Slot("depth_mm", "mm", "how deep it is cut, or how far it stands"),
            Slot("center_u_mm", "coord", "centre of the text along u",
                 required=False, default=0.0),
            Slot("center_v_mm", "coord", "...and along v", required=False,
                 default=0.0),
            Slot("mode", "enum", "cut in or stand proud",
                 choices=("engrave", "raise"), required=False,
                 default="engrave"),
            Slot("rotate_deg", "deg", "turn the text on the face",
                 required=False, default=0.0),
        ),
        template="",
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
        planner_note="State the radius. Every part needs a finishing step. "
                     "`where` picks the edges: `all`, `top`, `bottom`, "
                     "`vertical` (every edge running up the part) or "
                     "`outer_vertical` (only the outside corners). ON A "
                     "SHELLED PART ASK FOR `outer_vertical`: `vertical` takes "
                     "the cavity's corners too, and two rounds meeting across "
                     "a thin wall consume it. `bottom` is the base plane "
                     "alone, so it is not the way to reach the corners.",
        expect="a FilletFeature in the timeline with that radius",
        tags=("finish",),
        slots=(
            Slot("body_name", "name", "the body to finish"),
            Slot("radius_mm", "mm", "fillet radius"),
            # See EDGE_PICK_FN for why the `vertical`/`outer_vertical`
            # split matters on a shelled part, and why `bottom` is the base
            # plane alone rather than everything that reaches down to it.
            Slot("where", "enum", "which edges to round",
                 choices=("all", "top", "bottom", "vertical", "outer_vertical"),
                 required=False, default="all"),
            Slot("edges", "selector",
                 "instead of where: the edges to round, picked by what they "
                 "are, e.g. edges(of=faces(normal=\"+z\"), kind=\"line\")",
                 required=False, default=None, kernel_only=True),
        ),
        template=EDGE_PICK_FN + '''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
picked, _desc = _pick_edges(body, {where})
# AN EMPTY SELECTION IS NOT A FINISHING PASS. Picking nothing and filleting it
# is the never-true guard this codebase has already paid for twice: the feature
# is skipped, the part keeps its sharp edges, and the step reports success.
if not picked:
    raise ValueError(
        f"no edges matched where={where} ({{_desc}}) on {body_name} — nothing "
        f"was filleted. The body has {{len(list(body.edges))}} edges in total")
faces_before = body.faces.count
_ext_before = ((body.boundingBox.maxPoint.x - body.boundingBox.minPoint.x) * 10.0,
               (body.boundingBox.maxPoint.y - body.boundingBox.minPoint.y) * 10.0,
               (body.boundingBox.maxPoint.z - body.boundingBox.minPoint.z) * 10.0)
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
print(f"filleted {{len(picked)}} edges at {radius_mm} mm — {{_desc}}; "
      f"faces {{faces_before}} -> {{faces_after}}")
if faces_after <= faces_before:
    raise ValueError(
        f"the fillet added no faces, so nothing was rounded: {{len(picked)}} "
        f"edges were selected at {radius_mm} mm and the count stayed at "
        f"{{faces_before}}. The radius is probably larger than an adjacent "
        f"face — reduce it, or narrow `where`")

# A FINISHING PASS ROUNDS EDGES AND NEVER REMOVES THE PART. The face-count guard
# above cannot see this: 20260912_142100 step 82 filleted every edge of a box
# shelled to a 2 mm wall at R2 — two R2 rounds meet across a 2 mm wall and
# consume it — and Fusion kept the floor. Faces went 11 -> 34 and the step
# printed success, while the box went from 33 mm tall to 3.303 mm and from
# 21.4 to 7.2 cm3, taking the hinge built twenty steps earlier with it.
# 20260910_130331 met the identical collapse, to the same 3.303 mm, by hand.
# A sound fillet leaves every extreme face in place, so the bounding box holds;
# only a knife-edge extreme may pull in, and by a few radius at most. Both
# bounds have to be exceeded before this speaks. Raising makes the add-in roll
# the whole script back, so the walls come back with it.
_ext_after = ((body.boundingBox.maxPoint.x - body.boundingBox.minPoint.x) * 10.0,
              (body.boundingBox.maxPoint.y - body.boundingBox.minPoint.y) * 10.0,
              (body.boundingBox.maxPoint.z - body.boundingBox.minPoint.z) * 10.0)
for _axis, _b, _a in zip("xyz", _ext_before, _ext_after):
    if _b - _a > max(4.0 * {radius_mm}, 0.25 * _b):
        raise ValueError(
            f"the fillet CONSUMED the part: {{body.name}} went from "
            f"{{_b:.1f}} to {{_a:.1f}} mm along {{_axis}}. Rounding edges does not "
            f"shrink a body; at {radius_mm} mm the rounds on the two faces of a "
            f"thin wall meet and remove it. Use a radius under half the "
            f"thinnest wall, or narrow `where` to the outer edges — "
            f"resending this cannot succeed")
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
                 choices=("all", "top", "bottom", "vertical", "outer_vertical"),
                 required=False, default="bottom"),
            Slot("edges", "selector",
                 "instead of where: the edges to chamfer, picked by what "
                 "they are, e.g. edges(kind=\"circle\", dia=20, at=\"min z\")",
                 required=False, default=None, kernel_only=True),
        ),
        template=EDGE_PICK_FN + '''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
picked, _desc = _pick_edges(body, {where})
# AN EMPTY SELECTION IS NOT A FINISHING PASS — the same guard fillet_edges
# carries, and this action is the one MORE likely to hit it: `where` defaults
# to "bottom" here, so a body whose lowest edges do not match leaves `picked`
# empty, chamfers nothing, and prints a cheerful count of zero. Likelier again
# now that "bottom" means the base PLANE: a body with no flat base reaches this
# instead of chamfering whatever happened to hang down to the low water mark.
if not picked:
    raise ValueError(
        f"no edges matched where={where} ({{_desc}}) on {body_name} — nothing "
        f"was chamfered. The body has {{len(list(body.edges))}} edges in total")
faces_before = body.faces.count
_ext_before = ((body.boundingBox.maxPoint.x - body.boundingBox.minPoint.x) * 10.0,
               (body.boundingBox.maxPoint.y - body.boundingBox.minPoint.y) * 10.0,
               (body.boundingBox.maxPoint.z - body.boundingBox.minPoint.z) * 10.0)
edges = adsk.core.ObjectCollection.createWithArray(picked)
# createInput takes the edges and a tangent-chain flag, then ONE call to say
# how big it is. setToEqualDistance is the 45 degree case PROCESS_RULES asks
# for; there is no radius on a chamfer and val_mm is still the unit sink.
inp = root.features.chamferFeatures.createInput(edges, True)
inp.setToEqualDistance(val_mm({distance_mm}))
root.features.chamferFeatures.add(inp)
# THE SAME OUTCOME GUARD fillet_edges CARRIES, AND FOR THE SAME REASON. That
# one was added because a reported mug came back with square corners; the fix
# never reached this action, which is the MORE requested of the pair — 32
# chamfer steps in the logged record against 29 fillets. Volume cannot be the
# test (a chamfer removes material on a convex edge and adds it on a concave
# one, so the sign is meaningless on a part with both) and faces can: every
# edge that actually cuts becomes a new face, so a chamfer that took always
# widens the count and one that silently did nothing never does.
faces_after = body.faces.count
print(f"chamfered {{len(picked)}} edges at {distance_mm} mm — {{_desc}}; "
      f"faces {{faces_before}} -> {{faces_after}}")
if faces_after <= faces_before:
    raise ValueError(
        f"the chamfer added no faces, so nothing was cut: {{len(picked)}} "
        f"edges were selected at {distance_mm} mm and the count stayed at "
        f"{{faces_before}}. The distance is probably larger than an adjacent "
        f"face — reduce it, or narrow `where`")

# A FINISHING PASS ROUNDS EDGES AND NEVER REMOVES THE PART. The face-count guard
# above cannot see this: 20260912_142100 step 82 filleted every edge of a box
# shelled to a 2 mm wall at R2 — two R2 rounds meet across a 2 mm wall and
# consume it — and Fusion kept the floor. Faces went 11 -> 34 and the step
# printed success, while the box went from 33 mm tall to 3.303 mm and from
# 21.4 to 7.2 cm3, taking the hinge built twenty steps earlier with it.
# 20260910_130331 met the identical collapse, to the same 3.303 mm, by hand.
# A sound chamfer leaves every extreme face in place, so the bounding box holds;
# only a knife-edge extreme may pull in, and by a few distance at most. Both
# bounds have to be exceeded before this speaks. Raising makes the add-in roll
# the whole script back, so the walls come back with it.
_ext_after = ((body.boundingBox.maxPoint.x - body.boundingBox.minPoint.x) * 10.0,
              (body.boundingBox.maxPoint.y - body.boundingBox.minPoint.y) * 10.0,
              (body.boundingBox.maxPoint.z - body.boundingBox.minPoint.z) * 10.0)
for _axis, _b, _a in zip("xyz", _ext_before, _ext_after):
    if _b - _a > max(4.0 * {distance_mm}, 0.25 * _b):
        raise ValueError(
            f"the chamfer CONSUMED the part: {{body.name}} went from "
            f"{{_b:.1f}} to {{_a:.1f}} mm along {{_axis}}. Chamfering edges does not "
            f"shrink a body; at {distance_mm} mm the cuts on the two faces of a "
            f"thin wall meet and remove it. Use a distance under half the "
            f"thinnest wall, or narrow `where` to the outer edges — "
            f"resending this cannot succeed")
''',
    ),
    Action(
        id="hole",
        purpose="Cut a round hole straight down Z, all the way through a body.",
        # 20260910_151335's third plan bored its X-axis hinge knuckles with
        # [hole] "through the axis of 'Knuckle1_Body'", five steps of it. The
        # template sketches on xY and so drills along Z — across a knuckle
        # lying on its side rather than along it — and the note said nothing
        # about which way it runs. Pinned against the template in test_actions.
        planner_note="It drills VERTICALLY: the sketch is on XY, so the hole "
                     "runs along Z whatever it passes through. A bore along X "
                     "or Y — through a hinge knuckle lying on its side, into a "
                     "side wall — is [rod] with operation `cut`; [hole] there "
                     "cuts ACROSS the part instead of along it. State the "
                     "diameter and where the centre sits, as X and Y from the "
                     "origin. For a screw, oversize the clearance by ~0.3 on a "
                     "printed part (holes print undersize). SEVERAL HOLES OF "
                     "ONE SIZE ARE ONE STEP: state the first centre and the "
                     "rest in more_centers_mm — four corner screw holes are "
                     "one sketch and one cut, not four steps.",
        expect="through_holes goes up by one per centre; the volume drops",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to drill through"),
            Slot("center_x_mm", "coord", "hole centre X from the origin"),
            Slot("center_y_mm", "coord", "hole centre Y from the origin"),
            Slot("dia_mm", "mm", "hole diameter"),
            # ONE CUT FOR A BOLT PATTERN. Four corner screw holes were four
            # actions — four planes, four sketches, four cuts (20261008_144235)
            # — for what Fusion does as one sketch of four circles.
            Slot("more_centers_mm", "numlist",
                 "further centres of the SAME hole in mm, as x,y pairs in one "
                 "list: "
                 "\"30,20, -30,20, 30,-20\" adds three more",
                 required=False, default=None),
        ),
        template='''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
_more = {more_centers_mm}
_extra = [float(v) for v in _more.split(",")] if _more else []
if len(_extra) % 2:
    raise ValueError(
        f"more_centers_mm is x,y PAIRS and has {{len(_extra)}} numbers — one "
        f"coordinate is missing")
centres = [({center_x_mm}, {center_y_mm})] + list(zip(_extra[0::2], _extra[1::2]))
''' + GENUS_FN + EXTRUDE_FN + '''\
genus_before = _genus_of(body)
before = body.physicalProperties.volume * 1000
# Cut from a plane BELOW the body up past its top, rather than from xY by a
# fixed 200 mm. The distance is read off the body, so this is through for any
# size — and starting below the body means it is through even for a body that
# does not begin at z=0, which a cut from xY silently is not.
bb = body.boundingBox
lo_mm = bb.minPoint.z * 10.0
span_mm = (bb.maxPoint.z - bb.minPoint.z) * 10.0
# On XY and STARTED below the body (`_lift`): no construction plane.
sk = root.sketches.add(root.xYConstructionPlane)
# HALF the diameter: addByCenterRadius takes a RADIUS, and 6 of 7 logged
# hand-written sweeps passed the diameter straight in and built it twice as
# thick. mm() converts once, here.
for _x, _y in centres:
    sk.sketchCurves.sketchCircles.addByCenterRadius(
        p3d(_x, _y), mm({dia_mm} / 2.0))
ext = root.features.extrudeFeatures
if len(centres) == 1:
    _prof = profile_of(sk)
else:
    # Every closed region of the sketch is a hole: several circles are several
    # profiles, which profile_of() rightly refuses to choose between.
    _prof = adsk.core.ObjectCollection.create()
    for _p in sk.profiles:
        _prof.add(_p)
inp = ext.createInput(_prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
inp.setDistanceExtent(False, val_mm(span_mm + 2.0))
_lift(inp, lo_mm - 1.0)
inp.participantBodies = [body]
ext.add(inp)
after = body.physicalProperties.volume * 1000
print(f"Ø{dia_mm} hole(s) at {{centres}}; "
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
        and len(centres) > 1 and genus_after - genus_before < len(centres)):
    raise ValueError(
        f"{{len(centres)}} holes were asked for and the part has "
        f"{{genus_after - genus_before}} new hole(s) through it: at least one "
        f"centre of {{centres}} is not on solid material, or two overlap. "
        f"Check each lands on the body")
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
        planner_note="CUTS A RECTANGLE DOWN INTO THE TOP FACE, and nowhere "
                     "else: a recess, a tray well, a battery bay opened from "
                     "above. A pocket in the underside, a side or an end, or a "
                     "ROUND one, is [face_pocket], which picks the face by "
                     "which way it looks. State the "
                     "pocket's length, width, depth and where its centre sits. "
                     "A POCKET IS BLIND: it stops inside the part, and a depth "
                     "as deep as the body is tall is refused. An opening "
                     "THROUGH a part — a frame, a window, a rim left round an "
                     "open middle — is not a pocket: it is an "
                     "[extrude_rectangle] standing clean through the part "
                     "with operation `cut`, one step and one feature. A round "
                     "one is [hole].",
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
''' + GENUS_FN + '''\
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
# WITH SLACK, because the height is read back through floating point: a 2 mm
# plate standing at z 28..30 reads (3.0 - 2.8) * 10 = 2.0000000000000018 mm,
# so a bare `depth >= span` says a 2 mm pocket is SHALLOWER than the plate.
# 20260911_131053 asked for exactly that — a 2 mm pocket in a 2 mm 'LipBlank'
# — and it got past this guard, cut through, and was refused by the genus
# guard below instead, three times, with advice that only named a round hole.
# The same 0.01 mm `shell_body` already allows, for the same reason.
if {depth_mm} >= _span_z - 0.01:
    raise ValueError(
        f"a {depth_mm} mm pocket is as deep as {body_name} is tall "
        f"({{_span_z:.2f}} mm), so it would cut straight through and leave a "
        f"rectangular hole rather than a recess. A pocket is blind by "
        f"definition, and resending this cannot succeed. If the opening "
        f"really does go through — a frame, a window, a rim round an open "
        f"middle — it is an `extrude_rectangle` standing clean through "
        f"{body_name} with operation `cut`; a round one is `hole`. Otherwise "
        f"reduce depth_mm")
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
        f"the far side instead of stopping inside. A pocket is blind, and "
        f"resending this cannot succeed: reduce depth_mm, or — if the opening "
        f"is meant to go through — it is an `extrude_rectangle` with "
        f"operation `cut` (`hole` if round)")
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
        id="slot_cut",
        purpose="Cut an obround slot — a rounded rectangle — DOWN through a "
                "body or to a depth. The adjustable-fixing hole.",
        planner_note="CUTS STRAIGHT DOWN FROM THE TOP, ALONG Z, and nowhere "
                     "else: its centre is an X and a Y, and it has no height. "
                     "A slot or window in a SIDE wall is [face_pocket] with "
                     "`through`, on the face that wall looks out of — asked "
                     "of this action it takes a notch out of the wall's top "
                     "edge and is refused. "
                     "A slot is what lets an assembly be ADJUSTED after it is "
                     "made: a bracket whose screw can slide, a mount with "
                     "travel in it. `hole` pins a position exactly; this one "
                     "leaves a run of them. State the OVERALL length (end to "
                     "end, not centre to centre), the width — which is the "
                     "fastener's clearance diameter — and whether it goes "
                     "through.",
        expect="the volume drops by about the slot's own area times its depth; "
               "the body is still ONE body; a through slot adds a hole, a "
               "blind one adds none",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to cut into"),
            Slot("center_x_mm", "coord", "slot centre X"),
            Slot("center_y_mm", "coord", "slot centre Y"),
            Slot("length_mm", "mm",
                 "OVERALL length, end to end, including both rounded ends"),
            Slot("width_mm", "mm",
                 "width of the slot — the diameter of its rounded ends, and "
                 "the clearance diameter of whatever passes through it"),
            Slot("depth_mm", "mm",
                 "how deep, measured DOWN from the top face. Ignored when "
                 "through is 'yes'", required=False, default=1.0),
            Slot("through", "enum", "cut clean through the body, or stop at "
                                    "depth_mm", choices=("yes", "no"),
                 required=False, default="yes"),
            Slot("rotate_deg", "deg", "turn the slot about its own centre; 0 "
                                      "runs it along X",
                 required=False, default=0.0),
        ),
        template='''\
import math
''' + GENUS_FN + '''\
body = None
for b in root.bRepBodies:
    if b.name == {body_name}:
        body = b
        break
if body is None:
    raise ValueError(f"no body named {body_name}")
length, width = {length_mm}, {width_mm}
# A SLOT NARROWER THAN IT IS LONG IS THE WHOLE POINT OF ONE. Equal is a circle,
# and less is the two numbers swapped — which would build a slot at right
# angles to the one that was asked for and still cut cleanly.
if length <= width:
    raise ValueError(
        f"a slot's length ({{length}} mm) must exceed its width ({{width}} mm): "
        f"equal is just a round hole, so use `hole`; smaller means the two are "
        f"the wrong way round and the slot would run across its own travel")
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
bb = body.boundingBox
top_mm = bb.maxPoint.z * 10.0
bot_mm = bb.minPoint.z * 10.0
_span_z = top_mm - bot_mm
_through = {through} == "yes"
if not _through and {depth_mm} >= _span_z:
    raise ValueError(
        f"a {depth_mm} mm slot is as deep as {body_name} is tall "
        f"({{_span_z:.2f}} mm), so it would cut through rather than stop "
        f"inside. Reduce depth_mm, or set through to 'yes' if it is meant to "
        f"go all the way")
depth = _span_z + 2.0 if _through else {depth_mm}
# Sketched on a plane at (top - depth) and cut UPWARD, never as a negative
# extrude: a slot is measured down from the top and an extrude on a standard
# plane runs up, so offsetting the plane is what keeps the direction out of
# the question. Same reasoning as `cut_pocket` and `hole`.
pin = root.constructionPlanes.createInput()
pin.setByOffset(root.xYConstructionPlane, val_mm(top_mm - depth))
sk = root.sketches.add(root.constructionPlanes.add(pin))
r = width / 2.0
c = (length - width) / 2.0        # centre of each end arc, from the middle
ang = math.radians({rotate_deg})
ca, sa = math.cos(ang), math.sin(ang)
cx, cy = {center_x_mm}, {center_y_mm}

def _at(u, v):
    """A point in slot coordinates, placed and turned in the sketch."""
    return p3d(cx + u * ca - v * sa, cy + u * sa + v * ca)

# TWO LINES AND TWO ARCS AS ONE CLOSED LOOP, never a rectangle overlapping two
# circles. Overlapping shapes leave Fusion computing several sub-profiles, and
# on a stadium drawn that way one of them is a single end cap — so a cut built
# from it comes out as a round hole and the volume still drops, looking like
# success. `profile_of(sk)` now refuses to pick among several profiles on its
# own (see the add-in's helper), but the check below stays: its message names
# what a slot builder should actually do about it, rather than the general
# "check profiles.count yourself" profile_of() has no way to be specific about.
lines = sk.sketchCurves.sketchLines
arcs = sk.sketchCurves.sketchArcs
lines.addByTwoPoints(_at(-c, r), _at(c, r))
arcs.addByThreePoints(_at(c, r), _at(c + r, 0.0), _at(c, -r))
lines.addByTwoPoints(_at(c, -r), _at(-c, -r))
arcs.addByThreePoints(_at(-c, -r), _at(-c - r, 0.0), _at(-c, r))
if sk.profiles.count != 1:
    raise ValueError(
        f"the slot outline closed into {{sk.profiles.count}} profiles, not 1 — "
        f"the loop did not join up, so the cut would take the wrong region")
ext = root.features.extrudeFeatures
inp = ext.createInput(profile_of(sk),
                      adsk.fusion.FeatureOperations.CutFeatureOperation)
# SCOPED TO ONE BODY. A cut extrude in Fusion consumes EVERY body it passes
# through unless the participants are named — which never mattered while a
# design was one evolving solid, and is destructive the moment it is an
# assembly: a slot through a bracket would also slot the part sitting under
# it, in silence, and the bracket's own volume drop would look exactly right.
inp.participantBodies = [body]
# Past the top by 1 mm so the cut certainly breaks the surface; the depth is
# set by where the sketch plane sits, not by this number.
inp.setDistanceExtent(False, val_mm(depth + 1.0))
ext.add(inp)
after = body.physicalProperties.volume * 1000
removed = before - after
area = math.pi * r * r + (length - width) * width
expected = area * min(depth, _span_z)
genus_after = _genus_of(body)
print(f"{length_mm}x{width_mm} slot ({{'through' if _through else str({depth_mm}) + ' deep'}}); "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3, removed {{removed:.1f}} of "
      f"an expected {{expected:.1f}} mm3; bodies {{bodies_before}} -> "
      f"{{root.bRepBodies.count}}; holes {{genus_before}} -> {{genus_after}}")
if after >= before:
    raise ValueError(
        "the slot removed no material — its centre is outside the body, or it "
        "sits below the top face")
# THE TOPOLOGY IS THE WITNESS THE VOLUME CANNOT BE. A cut is SUPPOSED to remove
# material, so "it removed some" says nothing about whether it removed the
# right thing: a blind slot that broke out of the far side, and a through slot
# that stopped short, both look perfectly healthy as a volume drop and as a
# body count. The genus is a COUNT, so there is no threshold to argue over.
if isinstance(genus_before, int) and isinstance(genus_after, int):
    if _through and genus_after <= genus_before:
        raise ValueError(
            f"the slot was meant to go THROUGH {body_name} and the part gained "
            f"no hole ({{genus_before}} -> {{genus_after}}) — it stopped inside "
            f"the material, or it clipped an edge and took a notch instead")
    if not _through and genus_after > genus_before:
        raise ValueError(
            f"the slot opened {{genus_after - genus_before}} new hole(s) "
            f"through {body_name} ({{genus_before}} -> {{genus_after}}) — a "
            f"blind slot must stop inside. Reduce depth_mm, or set through to "
            f"'yes' if it really is meant to break out")
if root.bRepBodies.count > bodies_before:
    raise ValueError(
        f"the slot split {body_name} into pieces — it cut across the whole "
        f"part rather than through a wall of it")
# A slot laid partly off the material still cuts, and still reports a healthy
# volume drop. Compare what came out against what a slot landing wholly on
# solid material would have removed — the same bar `cut_pocket` sets.
if removed < 0.6 * expected:
    raise ValueError(
        f"the slot removed only {{removed:.1f}} mm3 of the {{expected:.1f}} "
        f"mm3 it describes, so most of it is cutting air: it reaches "
        f"{{length / 2.0:.1f}} mm either side of ({center_x_mm}, "
        f"{center_y_mm}) and is running off the material. Shorten it or move "
        f"it onto solid material")
''',
    ),
    Action(
        id="groove",
        purpose="Turn a ring around a body at a stated height — a groove cut "
                "in, or a band raised out.",
        planner_note="A RING TURNED ABOUT THE Z AXIS, so it is only ever right "
                     "on a ROUND body — a solid of revolution standing on Z. "
                     "On a rectangular box a ring cuts arcs through the "
                     "corners and is never a lip round the edge. On a round "
                     "body: a grip band, a collar step at the foot, a defined "
                     "shoulder where the widest point steps in, and the "
                     "lip-and-groove joint that makes a round lid "
                     "self-locate — two calls at the same centre, one `cut` "
                     "on the body and one `raise` on the lid, the raise a "
                     "couple of tenths narrower and shallower for clearance. "
                     "State the height of the ring's CENTRE, how tall it is, "
                     "how deep it goes, and whether it is cut or raised. A "
                     "lid that locates on a RECTANGULAR box is an "
                     "[extrude_rectangle] lip standing down from the lid, "
                     "inset inside the box's opening by the clearance per "
                     "side and joined to the lid with [combine].",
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
            # ...AND ONE DIAMETER IS STILL ONE DIAMETER. A ring is narrow but
            # not flat, and on a shoulder sloping at 45 degrees a 6 mm ring
            # crosses 6 mm of radius: a 2 mm cut then bites 5 mm at one edge
            # and misses at the other, cleanly, reporting success. Stating both
            # EDGES makes the cutter a cone that follows the surface.
            Slot("surface_dia_bottom_mm", "mm",
                 "the body's outer diameter at the ring's LOWER edge. State "
                 "it together with surface_dia_top_mm where the diameter "
                 "changes across the ring itself — on a shoulder or a heel — "
                 "instead of surface_dia_mm",
                 required=False, default=None),
            Slot("surface_dia_top_mm", "mm",
                 "the body's outer diameter at the ring's UPPER edge, with "
                 "surface_dia_bottom_mm",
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
# TWO EDGES, OR ONE CENTRE, NEVER A MIX. A ring on a sloping surface has a
# different radius at each of its own edges, and a cutter built from one of
# them is wrong at the other — deeper on one side, clear of the material on
# the other, and the volume moves either way so nothing downstream sees it.
_edge_lo, _edge_hi = {surface_dia_bottom_mm}, {surface_dia_top_mm}
if (_edge_lo is None) != (_edge_hi is None):
    raise ValueError(
        "surface_dia_bottom_mm and surface_dia_top_mm state the diameter at "
        "the ring's two edges and only mean anything together — give both, or "
        "give surface_dia_mm alone for a surface that does not change across "
        "the ring")
if _edge_lo is not None and {surface_dia_mm}:
    raise ValueError(
        f"surface_dia_mm Ø{surface_dia_mm} says the surface is one diameter "
        f"across the ring and the edge pair Ø{{_edge_lo}}/Ø{{_edge_hi}} says "
        f"it is not. State one or the other")
if _edge_lo is not None:
    r_lo_surface, r_hi_surface = _edge_lo / 2.0, _edge_hi / 2.0
else:
    r_lo_surface = r_hi_surface = (
        ({surface_dia_mm} / 2.0) if {surface_dia_mm} else r_widest)
r_surface = (r_lo_surface + r_hi_surface) / 2.0
for _which, _r in (("lower edge", r_lo_surface), ("upper edge", r_hi_surface)):
    if _r > r_widest + 0.05:
        raise ValueError(
            f"you gave {body_name} Ø{{2 * _r:.1f}} at its {{_which}} where it "
            f"is never wider than Ø{{2 * r_widest:.1f}} — read the diameter "
            f"off the state at the height the ring actually lands")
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
def _ring_edge(_r):
    _in = (_r - {depth_mm}) if op == "cut" else (_r - 1.0)
    _out = (_r + 1.0) if op == "cut" else (_r + {depth_mm})
    return _in, _out


inner_lo, outer_lo = _ring_edge(r_lo_surface)
inner_hi, outer_hi = _ring_edge(r_hi_surface)
inner = min(inner_lo, inner_hi)
if inner <= 0.0:
    raise ValueError(
        f"depth {depth_mm} mm is not less than the radius of {body_name} "
        f"({{min(r_lo_surface, r_hi_surface):.1f}} mm), so the profile would "
        f"cross the axis it is revolved about and there would be nothing left "
        f"to turn")
sk = root.sketches.add(root.xZConstructionPlane)
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a height of z is sketch-y of
# MINUS z. Getting this backwards is what hung every revolve_profile body below
# the origin for two months. poly() chains and CLOSES the loop — an open one
# leaves profiles.count at 0 and the revolve dies on "Bad index parameter".
# A TRAPEZOID, not a rectangle, whenever the two edges differ: the ring's
# profile follows the surface instead of cutting a cylinder into a cone. With
# one diameter the four corners collapse back onto the rectangle this action
# has always drawn, so the path that has executed against real Fusion is not
# rerouted for the benefit of a slope it does not have.
poly(sk, [(inner_lo, -lo_mm), (outer_lo, -lo_mm),
          (outer_hi, -hi_mm), (inner_hi, -hi_mm)])
revs = root.features.revolveFeatures
inp = revs.createInput(
    profile_of(sk), root.zConstructionAxis,
    adsk.fusion.FeatureOperations.CutFeatureOperation if op == "cut"
    else adsk.fusion.FeatureOperations.JoinFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
# FUSION REFUSES BEFORE THE GUARDS BELOW CAN SPEAK. A ring stated at a diameter
# the body does not have at that height turns air from end to end, and a cut
# with nothing to cut is rejected outright — "3 : failed to execute the
# request: No target body found to cut or intersect!", which names neither the
# ring nor the height nor the diameter. Measured live on 2704.1.53: a groove
# handed a shoulder's diameters read at the wrong two heights failed exactly
# that way, and the volume guard at the bottom — written for this case — never
# ran. So Fusion's message is caught and answered in the action's own terms.
try:
    revs.add(inp)
except Exception as exc:
    raise ValueError(
        f"the ring spanning z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm never met "
        f"{body_name}: Fusion refused it with {{exc}}. It was built off a "
        f"surface radius of {{r_lo_surface:.1f}} mm at the lower edge and "
        f"{{r_hi_surface:.1f}} mm at the upper, which is not what the body "
        f"measures there — read the diameter off the state at the ring's own "
        f"two edges rather than at its centre or off the widest section")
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
                     "a flute through the wall opens the cavity. A BAND IS "
                     "LONG, so where the body's diameter changes across it — "
                     "a waist, a shoulder, a contour bottle — state the "
                     "diameter at BOTH ends with surface_dia_bottom_mm and "
                     "surface_dia_top_mm rather than one across the whole "
                     "band, and every flute stays the depth you asked for "
                     "from end to end instead of fading off the surface at "
                     "one and reaching through the wall at the other.",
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
            # ...AND A BAND IS LONG. `groove`'s ring is a few mm tall and one
            # diameter is nearly right; a grip band or a run of vertical flutes
            # crosses a real change of diameter, and a cutter built at one
            # radius is at the stated depth in exactly one place along it.
            Slot("surface_dia_bottom_mm", "mm",
                 "the body's outer diameter at from_z_mm. State it together "
                 "with surface_dia_top_mm where the diameter changes across "
                 "the band — a shoulder, a waist, a contour bottle — instead "
                 "of surface_dia_mm, and the flutes follow the surface",
                 required=False, default=None),
            Slot("surface_dia_top_mm", "mm",
                 "the body's outer diameter at to_z_mm, with "
                 "surface_dia_bottom_mm",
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
# TWO ENDS, OR ONE DIAMETER, NEVER A MIX — the rule `groove` carries, and it
# matters more here because a band is long: over a contour bottle's fluted
# height the radius moves by more than twice a 1.5 mm flute's depth.
_end_lo, _end_hi = {surface_dia_bottom_mm}, {surface_dia_top_mm}
if (_end_lo is None) != (_end_hi is None):
    raise ValueError(
        "surface_dia_bottom_mm and surface_dia_top_mm state the diameter at "
        "the band's two ends and only mean anything together — give both, or "
        "give surface_dia_mm alone for a surface that does not change across "
        "the band")
if _end_lo is not None and {surface_dia_mm}:
    raise ValueError(
        f"surface_dia_mm Ø{surface_dia_mm} says the surface is one diameter "
        f"across the band and the pair Ø{{_end_lo}}/Ø{{_end_hi}} says it is "
        f"not. State one or the other")
if _end_lo is not None:
    r_lo_surface, r_hi_surface = _end_lo / 2.0, _end_hi / 2.0
else:
    r_lo_surface = r_hi_surface = (
        ({surface_dia_mm} / 2.0) if {surface_dia_mm} else r_widest)
r_surface = (r_lo_surface + r_hi_surface) / 2.0
for _which, _r in (("from_z_mm", r_lo_surface), ("to_z_mm", r_hi_surface)):
    if _r > r_widest + 0.05:
        raise ValueError(
            f"you gave {body_name} Ø{{2 * _r:.1f}} at {{_which}} where it is "
            f"never wider than Ø{{2 * r_widest:.1f}} — read the diameter off "
            f"the state at the height the band actually lands")
fr = {flute_dia_mm} / 2.0
# WHERE THE CUTTER AXIS SITS is the whole of this action's arithmetic, and it
# differs by operation because depth is measured from the SURFACE in the
# direction the operation acts — the same rule `groove` follows.
#   cut:   the cutter's inner edge must reach r_surface - depth
#   raise: the rib's outer edge must reach r_surface + depth
def _flute_axis(_r):
    return (_r - {depth_mm} + fr) if op == "cut" else (_r + {depth_mm} - fr)


if op == "cut":
    if min(r_lo_surface, r_hi_surface) - {depth_mm} <= 0.0:
        raise ValueError(
            f"depth {depth_mm} mm is not less than the radius of {body_name} "
            f"({{min(r_lo_surface, r_hi_surface):.1f}} mm), so the flutes "
            f"would meet at the axis and there would be nothing left in the "
            f"middle")
else:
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
r_axis_lo, r_axis_hi = _flute_axis(r_lo_surface), _flute_axis(r_hi_surface)
before = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
if abs(r_axis_hi - r_axis_lo) < 1e-9:
    r_axis = r_axis_lo
    # EVERY FLUTE ON ONE SKETCH AND ONE EXTRUDE, rather than a circular
    # pattern. That is not a shortcut: `pattern_rectangular` records Fusion's
    # own pattern computation returning 6 elements for a 2x1 request on this
    # installation, reproduced with no project code in the way. A loop that
    # places each circle itself cannot be off by a factor nobody controls, and
    # the profile count below is a stronger check than a pattern element count.
    pin = root.constructionPlanes.createInput()
    pin.setByOffset(root.xYConstructionPlane, val_mm(lo_mm))
    sk = root.sketches.add(root.constructionPlanes.add(pin))
    for i in range(n):
        a = 2.0 * math.pi * i / n
        # mm() converts ONCE, here. p3d() takes mm and converts itself, so the
        # centre goes in as millimetres and the radius through mm() — nesting
        # the two is the double conversion that built an 8.7 mm mug.
        sk.sketchCurves.sketchCircles.addByCenterRadius(
            p3d(r_axis * math.cos(a), r_axis * math.sin(a)), mm(fr))
    # OVERLAPPING FLUTES MERGE INTO FEWER PROFILES, and nothing downstream can
    # see it: the volume still moves, the body count still holds, and the part
    # comes out with six flutes where twelve were asked for. Fusion answers
    # that question exactly, so it is asked before anything is built.
    if sk.profiles.count != n:
        raise ValueError(
            f"{{n}} flutes of Ø{flute_dia_mm} mm at r={{r_axis:.1f}} mm "
            f"overlap each other — they formed {{sk.profiles.count}} "
            f"profile(s), not {{n}}. Centre-to-centre spacing there is "
            f"{{2 * math.pi * r_axis / n:.1f}} mm, so reduce flute_dia_mm "
            f"below that or ask for fewer flutes")
    profiles = adsk.core.ObjectCollection.create()
    for p in sk.profiles:
        profiles.add(p)
    ext = root.features.extrudeFeatures
    inp = ext.createInput(
        profiles,
        adsk.fusion.FeatureOperations.CutFeatureOperation if op == "cut"
        else adsk.fusion.FeatureOperations.JoinFeatureOperation)
    inp.setDistanceExtent(False, val_mm(hi_mm - lo_mm))
    ext.add(inp)
else:
    # THE SURFACE MOVES ACROSS THE BAND, SO THE CUTTER HAS TO MOVE WITH IT.
    # A straight extrude makes each flute a CYLINDER at one radius, and on a
    # body whose diameter changes over the band that flute is at the stated
    # depth in exactly one place: shallower or clean off the surface at one
    # end, deeper or through the wall at the other. The volume moves either
    # way, the body count holds, and the part comes out with flutes that fade
    # out half way up — the silent-wrong-success shape this catalog exists to
    # remove. On a Coca-Cola style contour bottle the radius changes by more
    # than twice a 1.5 mm flute's depth over the fluted height.
    #
    # An OBLIQUE cylinder is the right cutter for a conical surface, and a loft
    # between two equal circles at different radii is exactly that. It is one
    # loft per flute because a loft pairs sections, and each end is its own
    # single-circle sketch so the pairing cannot be got wrong — `sk.profiles`
    # is not ordered by the order the circles were drawn, and pairing profile i
    # of one sketch with profile i of another would cross the lofts silently.
    #
    # OVERLAP IS ANSWERED BY ARITHMETIC HERE rather than by a profile count,
    # because with one circle per sketch every count is 1 and Fusion has
    # nothing to say about whether two flutes meet. It is exact rather than a
    # heuristic: n equal circles centred on a circle of radius r are spaced
    # 2*r*sin(pi/n) apart along the chord, the nearest pair is always adjacent,
    # and they overlap exactly when that is under the flute diameter.
    r_tight = min(r_axis_lo, r_axis_hi)
    spacing = 2.0 * r_tight * math.sin(math.pi / n)
    if spacing <= {flute_dia_mm}:
        raise ValueError(
            f"{{n}} flutes of Ø{flute_dia_mm} mm would overlap each other on "
            f"a taper: at r={{r_tight:.1f}} mm the centre-to-centre spacing is "
            f"{{spacing:.1f}} mm, so reduce flute_dia_mm below that or ask for "
            f"fewer flutes")
    lofts = root.features.loftFeatures
    for i in range(n):
        a = 2.0 * math.pi * i / n
        ends = []
        for _r_axis, _z in ((r_axis_lo, lo_mm), (r_axis_hi, hi_mm)):
            _pin = root.constructionPlanes.createInput()
            _pin.setByOffset(root.xYConstructionPlane, val_mm(_z))
            _sk = root.sketches.add(root.constructionPlanes.add(_pin))
            _sk.sketchCurves.sketchCircles.addByCenterRadius(
                p3d(_r_axis * math.cos(a), _r_axis * math.sin(a)), mm(fr))
            ends.append(_sk)
        linp = lofts.createInput(
            adsk.fusion.FeatureOperations.CutFeatureOperation if op == "cut"
            else adsk.fusion.FeatureOperations.JoinFeatureOperation)
        # profile_of() refuses a sketch that closed into more than one region,
        # so a circle that somehow did not close is caught here rather than
        # lofting whichever piece Fusion happened to order first.
        linp.loftSections.add(profile_of(ends[0]))
        linp.loftSections.add(profile_of(ends[1]))
        linp.isSolid = True
        lofts.add(linp)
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
''' + GENUS_FN + '''\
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
                     "M4: Ø4.5, Ø8, 4. M5: Ø5.5, Ø10, 5. An [enclosure] "
                     "lid: use its screw_head counterbore.",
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
                     "fused — there is nothing left to combine. The result "
                     "keeps the TARGET's name unless the step gives it a new "
                     "one — write \"join 'Tool' into 'Target' as 'Result'\" "
                     "and every later step must call it 'Result'.",
        expect="the body count drops by one for a join or a cut",
        tags=("boolean",),
        slots=(
            Slot("target_body", "name", "the body that survives"),
            Slot("tool_body", "name", "the body consumed by the operation"),
            Slot("operation", "enum", "what to do with the tool",
                 choices=("join", "cut", "intersect")),
            # THE RESULT OF A COMBINE HAD NO NAME OF ITS OWN, and plans give it
            # one. 13 of the 21 [combine] steps in the logged record write
            # "join 'Base' and 'Cup' into one body 'BaseCup'", and 9 of those
            # names are used by a later step — while the template leaves the
            # survivor called 'Base'. 20260905_205055 batched exactly that
            # combine with a clear_void on 'BaseCup', died on `no body named
            # 'BaseCup'`, and spent its next step hand-writing a rename. The
            # plan's phrasing is the natural one; the action is what was short.
            Slot("result_name", "name", "rename the surviving body to this "
                 "— the name the plan's later steps use for the result",
                 required=False, default=None),
        ),
        template='''\
''' + GEAR_READ_FN + '''\
op = {operation}
result_name = {result_name}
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
# A GEAR JOINED INTO ANYTHING BUT ANOTHER GEAR CANNOT TURN. 20260923_155029's
# builder combined Gear1 into the plate "per review note" — the gate's reviewer
# had asked to fuse the axle — and a finished gear became part of its frame.
# A gear's axle comes from spur_gear's `axle_into`. Joining one gear INTO
# ANOTHER is refused too, now that [stack_gear] builds a double gear on one
# axle with both levels stamped: a join keeps only the target's stamps, so the
# tool gear's teeth, phase and axle would be forgotten, and two gears on
# different axles fused together jam the train.
if op == "join" and _gear_of(tool) is not None and _gear_of(target) is not None:
    raise ValueError(
        f"{tool_body} and {target_body} are both gears, and joining them "
        f"fuses two gears into one body that remembers only {target_body}'s "
        f"teeth. A DOUBLE gear on one axle is [stack_gear] onto the first; "
        f"gears that mesh stay separate bodies and [assemble_gears] links "
        f"them")
if op == "join" and _gear_of(tool) is not None and _gear_of(target) is None:
    raise ValueError(
        f"{tool_body} is a gear, and joining it into {target_body} fuses it to "
        f"something that does not turn with it — the gear can then never "
        f"turn. A gear turns on the axle spur_gear's axle_into stands in the "
        f"frame; file the gear as its own part and joint it revolute instead")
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
bodies_before = root.bRepBodies.count
target_volume_before = target.physicalProperties.volume
comb.add(inp)
# THE COUNT WAS PRINTED AND COMPARED WITH NOTHING. A combine that fused
# nothing is the defect reported three times as "the handle doesn't meet the
# body", and it is invisible from outside: two solids that merely touch, or do
# not meet at all, leave the target's volume unmoved and BOTH bodies in place
# — which the old `bodies now N` line reported as a successful join.
bodies_after = root.bRepBodies.count
if op == "join" and bodies_after != bodies_before - 1:
    raise ValueError(
        f"the join did not fuse anything: {{bodies_before}} bodies before and "
        f"{{bodies_after}} after, where a join consumes the tool and leaves "
        f"one fewer. {target_body} and {tool_body} do not SHARE A VOLUME — "
        f"two solids that merely touch along a face, an edge or a point are "
        f"still two solids. Move the tool so it runs INTO the target (see "
        f"JOINING ONE FORM TO ANOTHER) and combine again; a boolean cannot "
        f"fuse what does not overlap, so re-running this will not help")
# A cut or an intersect consumes the tool either way, so the count says
# nothing about whether either did any work. The target's own volume does.
if op in ("cut", "intersect"):
    # Re-looked-up by NAME: a cut can sever the target, and after that the
    # handle above no longer names the thing that was measured — the ordering
    # `groove` already learned the hard way.
    target_after = root.bRepBodies.itemByName({target_body})
    if target_after is None:
        raise ValueError(
            f"the {{op}} consumed {target_body} entirely — nothing is left of "
            f"the target. {tool_body} covered all of it, so this removed the "
            f"part rather than shaping it")
    target_volume_after = target_after.physicalProperties.volume
    if target_volume_after >= target_volume_before - 1e-9:
        raise ValueError(
            f"the {{op}} removed nothing: {target_body} weighs "
            f"{{target_volume_after * 1000:.1f}} mm3, unchanged. {tool_body} "
            f"does not overlap it, so there was nothing to {{op}} away")
print(f"{{op}} done: bodies {{bodies_before}} -> {{bodies_after}}")
# THE RENAME IS READ BACK, NEVER ASSUMED. Fusion disambiguates a name that is
# already taken — `MugBody` silently became `MugBody (1)` in 20260728_224517,
# and the next step shelled the wrong body — so a rename that did not land
# must stop here, not surface three steps later as `no body named X`, whose
# obvious reading (the body was never built) is the wrong one. Refused BEFORE
# assigning when another body already holds the name, for the same reason.
if result_name is not None and result_name != {target_body}:
    if root.bRepBodies.itemByName(result_name) is not None:
        have = [b.name for b in root.bRepBodies]
        raise ValueError(
            f"cannot name the result {{result_name!r}}: another body already "
            f"has that name ({{have}}). The {{op}} itself succeeded and the "
            f"result is still called {target_body}")
    survivor = root.bRepBodies.itemByName({target_body})
    survivor.name = result_name
    if survivor.name != result_name:
        raise ValueError(
            f"the result was renamed to {{survivor.name!r}}, not "
            f"{{result_name!r}} — Fusion disambiguated the name. Later steps "
            f"looking for {{result_name!r}} would not find it")
    print(f"result named {{result_name!r}}")
''',
    ),
    Action(
        id="delete_bodies",
        purpose="Delete named bodies outright — a wrong build, a scratch "
                "solid, a teardown before rebuilding.",
        planner_note="THE ONLY ACTION THAT REMOVES A BODY. Every other action "
                     "here adds or modifies material, so a build that made "
                     "the wrong solid had nothing to undo it with and the "
                     "builder hand-wrote the teardown — 22% of all "
                     "hand-written scripts in the record delete something. "
                     "State EVERY body by name. There is deliberately no "
                     "'delete everything' slot: looping over a collection "
                     "while emptying it is what hung a run. For a teardown, "
                     "read the names off the state and list them all. A "
                     "cutter is better never made: [extrude_rectangle], "
                     "[extrude_polygon] and [rod] cut straight out of a body "
                     "with operation `cut`. "
                     "This does NOT reach a body already filed into a part — "
                     "bring it back with [unfile_component] first.",
        expect="every named body is gone from the root, the root's body count "
               "has dropped by exactly that many, and nothing else changed",
        # `teardown` is its own tag rather than `cut`: a cut removes material
        # FROM a body and has to leave something behind, which is the whole
        # subject of the `cutting` topic. This removes the body itself, and a
        # plan that deletes one needs none of that section.
        tags=("teardown",),
        slots=(
            Slot("body_names", "namelist",
                 "the bodies to delete, each stated by name"),
        ),
        template='''\
names = [n.strip() for n in {body_names}.split(",") if n.strip()]
if not names:
    raise ValueError(
        "no body was named. Name every body to delete — this action never "
        "removes whatever it happens to find")
if len(names) > 64:
    raise ValueError(
        f"{{len(names)}} bodies named and 64 is the ceiling for one call — "
        f"split it across steps. A list this long is usually a step that has "
        f"lost track of what it is removing")
dupes = sorted(set([n for n in names if names.count(n) > 1]))
if dupes:
    raise ValueError(
        f"named twice: {{dupes}}. Each body is deleted once, and a repeated "
        f"name means the step is not sure what it is removing")

# EVERY NAME IS RESOLVED BEFORE ANYTHING IS DELETED, so a step naming one body
# that does not exist removes none of the others — the preflight bargain
# `run_actions` already makes for a batch.
before = root.bRepBodies.count
missing = [n for n in names if root.bRepBodies.itemByName(n) is None]
if missing:
    have = [b.name for b in root.bRepBodies]
    filed = dict()
    for occ in root.allOccurrences:
        for b in occ.bRepBodies:
            if b.name in missing:
                filed[b.name] = occ.name
    detail = ""
    if filed:
        detail = (f" {{sorted(filed)}} are NOT loose in the root — they sit "
                  f"inside {{sorted(set(filed.values()))}}. Bring them back "
                  f"with [unfile_component] first.")
    raise ValueError(
        f"no body in the root named {{missing}}. The root holds "
        f"{{have}}.{{detail}}")

# THE OTHER BODIES ARE NOTED BY NAME, because a delete can rename them.
keep = [b.name for b in root.bRepBodies if b.name not in names]

# ONE PASS OVER A FIXED LIST, looked up BY NAME each time — never a
# `while collection.count > 0`. `deleteMe()` returns a Boolean, and a False
# leaves the count exactly where it was, so that loop spins for ever on the
# first body Fusion declines to remove. 20260916_205543 step 42 wrote four of
# them; Fusion sat at 170% CPU until the 90 s bridge timeout ended the run,
# with every body and all 51 features still in place. A refusal is REPORTED
# here instead, on the spot.
#
# IN A PARAMETRIC DESIGN A BODY IS REMOVED WITH A REMOVE FEATURE, NEVER
# deleteMe(). deleteMe() deletes the FEATURE that made the body, and every
# later feature that joined into it is recomputed without it: measured on
# Fusion 2705.1.15, deleting a gear-train plate turned the two axles that had
# been joined into it into loose bodies named 'Body4' and 'Body5', in either
# order. A Remove feature takes the body out of the result and leaves the
# history — and every other body and its name — exactly as it was.
parametric = (design.designType ==
              adsk.fusion.DesignTypes.ParametricDesignType)
refused = []
for n in names:
    b = root.bRepBodies.itemByName(n)
    if b is None:
        continue
    if parametric:
        try:
            ok = root.features.removeFeatures.add(b) is not None
        except Exception as e:
            ok = False
            print(f"removing {{n!r}}: {{e}}")
    else:
        ok = b.deleteMe()
    if not ok:
        refused.append(n)
if refused:
    raise ValueError(
        f"Fusion REFUSED to delete {{refused}}: the body is still there. "
        f"Resending this cannot succeed. A body that a later feature consumes "
        f"cannot be removed on its own — delete that feature first, or build "
        f"the design in a new document")

# ...AND THE COLLECTION IS CHECKED, because the call's answer is only a claim.
left = [n for n in names if root.bRepBodies.itemByName(n) is not None]
if left:
    raise ValueError(
        f"the delete reported success and {{left}} are still in the root")
after = root.bRepBodies.count
now = [b.name for b in root.bRepBodies]
if after != before - len(names) or sorted(now) != sorted(keep):
    raise ValueError(
        f"the root went from {{before}} to {{after}} bodies where deleting "
        f"{{len(names)}} should have left {{before - len(names)}} — something "
        f"other than the named bodies changed: it should hold {{sorted(keep)}} "
        f"and holds {{sorted(now)}}")
print(f"deleted {{len(names)}}: {{names}}; root bodies {{before}} -> {{after}}")
''',
    ),
    Action(
        id="pattern_rectangular",
        purpose="Repeat a body in a grid — a row or a rectangular array.",
        planner_note="For bolt holes, fins, a row of slots. State how many "
                     "each way and the spacing between them. One direction is "
                     "count_y = 1. Never name the copies; write 'the patterned "
                     "body and every copy'.",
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
        planner_note="A STRAIGHT-SIDED CONE FRUSTUM, and nothing more. Two "
                     "circles on parallel planes blend with a RULED side — "
                     "this template asserts its own volume against "
                     "pi/3 x h x (r1^2 + r1 r2 + r2^2) and raises when the "
                     "body is not that shape — so it makes exactly what "
                     "`revolve_profile` makes. The note here used to say to "
                     "reach for it when 'a straight taper is not enough', "
                     "which is the one thing it cannot do. What it has that "
                     "`revolve_profile` does not is `base_z_mm`: it builds "
                     "the frustum BETWEEN TWO HEIGHTS, so it is the action "
                     "for a piece that stacks — a neck standing on a body, a "
                     "flared foot under one. Overlap what it sits on rather "
                     "than merely touching it, or the join leaves two bodies. "
                     "If the side must not be straight, that is "
                     "`revolve_curved_profile` for one bow or "
                     "`revolve_outline` for any number. State both diameters "
                     "and the height between them.",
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
import math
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
# THIS ACTION ASSERTED NOTHING AT ALL — the only one in the catalog that
# printed a number and compared it with none. A loft between two circles on
# parallel planes is a CONICAL FRUSTUM, so what it must weigh is closed-form
# from the three numbers already in hand:  V = pi/3 * h * (r1^2 + r1*r2 + r2^2).
# The same assertion `extrude_outline` and `revolve_outline` already make, and
# for the same reason: a section drawn at the wrong scale, a height read in
# centimetres, or the two profiles landing on ONE plane — which this template's
# own first comment warns about and nothing checked — all build cleanly and
# report success.
_r_lo = {bottom_dia_mm} / 2.0
_r_hi = {top_dia_mm} / 2.0
expected = (math.pi / 3.0) * {height_mm} * (_r_lo * _r_lo + _r_lo * _r_hi
                                            + _r_hi * _r_hi)
built = body.physicalProperties.volume * 1000
print(f"{{body.name}} volume {{built:.1f}} mm3 (frustum expects {{expected:.1f}})")
# 5%, not the 1% `extrude_outline` uses, and the asymmetry is deliberate. That
# one's identity is exact by construction — a prism weighs its area times its
# height whatever Fusion does. This one assumes Fusion's two-profile loft is
# RULED, which is almost certainly true and has NOT been executed against real
# Fusion from here. Every failure this catches is off by tens of percent or by
# orders of magnitude — a same-plane loft is degenerate, a scale error is 1000x,
# a centimetre height is 10x — so a wide band loses nothing and cannot stop a
# correct build. If a live run ever reports a near-miss, the loft is not ruled
# and this NUMBER is what to revisit, not the check.
if abs(built - expected) > 0.05 * expected:
    raise ValueError(
        f"the loft weighs {{built:.1f}} mm3 where the frustum between "
        f"{bottom_dia_mm} and {top_dia_mm} over {height_mm} mm is "
        f"{{expected:.1f}} — it is not the shape those numbers describe. A "
        f"loft whose two sections ended up on the SAME plane, or a height in "
        f"the wrong unit, both build and report success")
''',
    ),

    # ── the assembly ─────────────────────────────────────────────────────────
    #
    # Everything above this line builds ONE evolving body in the root
    # component, which is what this system has always done and is the whole of
    # what it could express: `combine` fuses two solids into one and there was
    # no other sense in which two things could be related. A hinge, a lid that
    # opens, a knob that turns, a part that is screwed to another part — none
    # of them is a boolean, and none of them was buildable.
    #
    # The three actions below are that missing vocabulary, and they are
    # deliberately additive: NOT ONE TEMPLATE ABOVE CHANGED. Every existing
    # action still builds into `root`, still finds its bodies by
    # `root.bRepBodies`, and still reports the outcome it always did. A part
    # becomes a part AFTERWARDS, by being moved, which is why `make_component`
    # takes bodies rather than every body-maker taking a component.
    #
    # THE PRECONDITION FOR ANY OF THIS IS THE STATE EXPORT, and it landed with
    # them. `export_design_state` walked `root.bRepBodies` and nothing else, so
    # the first body moved into a component would have vanished from the state
    # — and with it bbox_fill, base_footprint_mm2, base_span_mm,
    # top_opening_mm2, through_holes, disjoint_lumps and the envelope check.
    # Not one of them would have FAILED; they would all have gone quiet, which
    # is the silently-inert failure this project has already paid for twice.
    Action(
        id="make_component",
        purpose="Turn built bodies into a named PART — a component that can be "
                "positioned and jointed to other parts.",
        planner_note="This is what makes an assembly an assembly. A lid and a "
                     "box that are one body cannot come apart; two bodies "
                     "sitting next to each other are two loose solids with no "
                     "stated relationship. Name each part in its own step, "
                     "after the steps that build its geometry, and ground the "
                     "one that does not move. A mechanism needs at least two.",
        expect="the named bodies leave the root and appear under this "
               "component in the state's components list; the root body count "
               "drops by exactly that many",
        tags=("assembly",),
        slots=(
            Slot("component_name", "name", "name for the part"),
            Slot("body_names", "namelist",
                 "the bodies that make up this part, comma separated. A part "
                 "may be several bodies — a bracket and the boss on it"),
            # The offset is OPTIONAL and defaults to no move at all, which is
            # not laziness: setting an occurrence transform is the one call
            # here that Fusion's parametric mode can refuse, so the ordinary
            # path never makes it. Every body-maker above already takes
            # coordinates, so a part is usually built where it belongs.
            Slot("offset_x_mm", "coord", "move the finished part this far in X",
                 required=False, default=0.0),
            Slot("offset_y_mm", "coord", "move the finished part this far in Y",
                 required=False, default=0.0),
            Slot("offset_z_mm", "coord", "move the finished part this far in Z",
                 required=False, default=0.0),
            Slot("grounded", "enum",
                 "yes fixes this part in space. An assembly needs exactly one "
                 "grounded part — the base, the body, the thing the others "
                 "move relative to — or the whole mechanism floats",
                 choices=("yes", "no"), required=False, default="no"),
        ),
        template='''\
wanted = [n.strip() for n in {body_names}.split(",") if n.strip()]
missing = [n for n in wanted if root.bRepBodies.itemByName(n) is None]
if missing:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"make_component needs bodies that are loose in the root; "
        f"{{missing}} are not there. The root holds {{have}}. A body already "
        f"moved into another component cannot be moved again from here")
before = root.bRepBodies.count
occs = root.occurrences
# CREATED AT IDENTITY, ALWAYS, and moved afterwards only if asked. Creating it
# at the offset instead would leave the bodies where they were built and merely
# renumber their local coordinates, which reads as a part that was positioned
# and is a part that did not move.
matrix = adsk.core.Matrix3D.create()
occ = occs.addNewComponent(matrix)
occ.component.name = {component_name}
moved = []
for name in wanted:
    # RE-LOOKED-UP EVERY TIME, never captured up front. moveToComponent
    # restructures the collection under it, so a list of bodies taken before
    # the loop goes stale after the first move — the same trap
    # `extrude_rectangle`'s corner fillet already records for sketch lines.
    body = root.bRepBodies.itemByName(name)
    if body is None:
        raise ValueError(
            f"{{name}} disappeared from the root part-way through — the "
            f"previous move took it with something else")
    body.moveToComponent(occ)
    moved.append(name)
after = root.bRepBodies.count
# THE MOVE IS CHECKED, NOT TRUSTED. `moveToComponent` returns a Boolean that
# nothing here reads, and a call that quietly did nothing would leave the
# bodies in the root, the component empty, and every later `joint` referring
# to a part with no geometry in it — an assembly that looks built and is not.
inside = 0
try:
    inside = occ.bRepBodies.count
except Exception:
    inside = -1
print(f"component {component_name}: {{len(moved)}} bodies moved "
      f"({{', '.join(moved)}}); root bodies {{before}} -> {{after}}; "
      f"component holds {{inside}}")
if after != before - len(wanted):
    raise ValueError(
        f"asked to move {{len(wanted)}} bodies out of the root and the root "
        f"went from {{before}} to {{after}} — the move did not take. The part "
        f"is not a part, and jointing it would fix a component with no "
        f"geometry in it")
if inside == 0:
    raise ValueError(
        f"{component_name} was created and holds no bodies, so it is an empty "
        f"part. Whatever the root lost did not arrive here")
# The offset, only when one was asked for. Setting an occurrence transform is
# refused outright in some parametric states, so it is attempted through both
# spellings Fusion has used and then VERIFIED against the geometry rather than
# assumed from the call not raising — the lesson `documents.add()` taught,
# where the call returned happily and the document had not activated yet.
dx, dy, dz = {offset_x_mm}, {offset_y_mm}, {offset_z_mm}
if dx or dy or dz:
    def _where():
        bb = occ.bRepBodies.item(0).boundingBox
        return (bb.minPoint.x * 10.0, bb.minPoint.y * 10.0, bb.minPoint.z * 10.0)
    was = _where()
    shift = adsk.core.Matrix3D.create()
    shift.translation = adsk.core.Vector3D.create(mm(dx), mm(dy), mm(dz))
    placed = False
    for attr in ("transform2", "transform"):
        if not hasattr(occ, attr):
            continue
        try:
            current = getattr(occ, attr)
            current.transformBy(shift)
            setattr(occ, attr, current)
            placed = True
            break
        except Exception:
            continue
    now = _where()
    got = (now[0] - was[0], now[1] - was[1], now[2] - was[2])
    print(f"moved {component_name} by ({{got[0]:.2f}}, {{got[1]:.2f}}, "
          f"{{got[2]:.2f}}) mm, asked for ({{dx}}, {{dy}}, {{dz}})")
    if not placed or max(abs(got[i] - v) for i, v in enumerate((dx, dy, dz))) > 0.05:
        raise ValueError(
            f"{component_name} did not move: asked for ({{dx}}, {{dy}}, "
            f"{{dz}}) mm and the geometry shifted by ({{got[0]:.2f}}, "
            f"{{got[1]:.2f}}, {{got[2]:.2f}}). Fusion refused the occurrence "
            f"transform in this design state. Build the part at the position "
            f"it belongs — every body-maker takes coordinates — and leave the "
            f"offsets at 0")
if {grounded} == "yes":
    try:
        occ.isGrounded = True
        print(f"{component_name} is GROUNDED — the assembly is fixed to it")
    except Exception as exc:
        # Reported, never swallowed: an assembly whose base is not actually
        # fixed drifts the moment a joint is added, and it would look exactly
        # like a joint placed wrongly.
        raise ValueError(
            f"{component_name} could not be grounded ({{exc}}). Without a "
            f"grounded part the whole assembly floats and a joint will move "
            f"the wrong half") from None
else:
    # FUSION PINS THE FIRST PART MADE IN A DESIGN TO THE ROOT
    # (`isGroundToParent`), measured live on 2705.1.15: in every document the
    # first occurrence read True and every later one False. A frame filed
    # first never noticed. A GEAR filed first was pinned: run 9 filed Gear1
    # before its plate, and that gear's revolute joint read 0.0 whatever it
    # was driven to, while the others turned. With the plate left ungrounded
    # it is worse — the pinned gear cannot move, so dragging it swings the
    # whole base round it. A part not asked to be grounded is left FREE, and
    # the assembly is fixed by the part the plan grounds.
    if bool(getattr(occ, "isGroundToParent", False)):
        _why = "it still reads pinned"
        try:
            occ.isGroundToParent = False
            _freed = not bool(occ.isGroundToParent)
        except Exception as exc:
            _freed, _why = False, str(exc)
        if not _freed:
            raise ValueError(
                f"{component_name} is pinned to the root (Fusion pins the "
                f"first part made in a design) and could not be freed "
                f"({{_why}}), so no joint could move it. File the base part "
                f"first, grounded")
        print(f"{component_name} was pinned to the root by Fusion (the first "
              f"part made in a design is) — freed, so a joint can move it")
''',
    ),
    Action(
        id="unfile_component",
        purpose="Bring a part's bodies back out into the root so they can be "
                "changed again — the inverse of make_component.",
        planner_note="Only needed when a part that has already been filed has "
                     "to be modified. Plan the geometry BEFORE the "
                     "[make_component] step and this is never required; it "
                     "exists because a review can ask for a change after the "
                     "parts are made, and every other action reaches bodies "
                     "in the root only.",
        expect="the root gains this part's bodies, the part itself is gone, "
               "and the bodies can be cut, filleted and shelled again",
        tags=("assembly",),
        slots=(
            Slot("component_name", "name", "the part to dissolve"),
        ),
        template='''\
occ = None
for o in root.occurrences:
    try:
        if o.component.name == {component_name} or o.name == {component_name}:
            occ = o
            break
    except Exception:
        continue
if occ is None:
    have = []
    for o in root.occurrences:
        try:
            have.append(o.component.name)
        except Exception:
            pass
    raise ValueError(
        f"no part named {component_name}; the design holds {{have}}. A body "
        f"loose in the root is not a part and does not need unfiling")
names = []
for b in occ.bRepBodies:
    try:
        names.append(b.name)
    except Exception:
        pass
if not names:
    raise ValueError(
        f"{component_name} holds no bodies, so there is nothing to bring "
        f"back. An empty part is a make_component that did not take")
before = root.bRepBodies.count
before_names = [b.name for b in root.bRepBodies]
# WHAT THE MECHANISM LOSES WITH THE PART. Removing the occurrence deletes
# every joint that names it and every motion link on those joints — Fusion
# does it without a word. 20260923_140617's rebuild unfiled its frame and a
# finished three-gear train lost all three joints and both links. Recorded
# BEFORE, and reported after, so the builder knows to state them again.
# A REPORT, so it degrades to silence where the collections cannot be read.


def _mechanism_names():
    try:
        return ([j.name for j in root.joints],
                [root.motionLinks.item(i).name
                 for i in range(root.motionLinks.count)])
    except Exception:
        return None


_mech_before = _mechanism_names()
# THE API FOR THIS IS NOT ONE CALL, AND WHICH ONE WORKS IS NOT KNOWN HERE.
# `moveToComponent` is documented as taking an Occurrence, and the root is a
# Component rather than an occurrence of one, so the obvious spelling may
# simply be refused. Both plausible routes are tried and the RESULT IS
# COUNTED — a body that did not come back must not be reported as one that
# did, which is the failure `make_component` guards on the way in and
# `documents.add()` taught this project on a different call entirely.
moved, failed = [], []
for name in names:
    body = None
    for b in occ.bRepBodies:
        if b.name == name:
            body = b
            break
    if body is None:
        failed.append(name)
        continue
    ok = False
    for attempt in ("move", "copy"):
        try:
            if attempt == "move":
                body.moveToComponent(root)
            else:
                copy = body.copyToComponent(root)
                if copy is not None:
                    try:
                        copy.name = name
                    except Exception:
                        pass
                    body.deleteMe()
            ok = True
            break
        except Exception:
            continue
    (moved if ok else failed).append(name)
after = root.bRepBodies.count
print(f"unfiled {component_name}: {{moved}} back to the root; "
      f"root bodies {{before}} -> {{after}}")
# COUNTED, NEVER TRUSTED. Both calls above can return without raising and
# without having moved anything, and a part reported as dissolved whose
# bodies are still inside it sends the next step back to the same dead end
# with the error that started all this — "no body named X".
if after != before + len(names):
    raise ValueError(
        f"unfiling {component_name} was meant to return {{len(names)}} "
        f"bodies ({{names}}) to the root and it went from {{before}} to "
        f"{{after}}. This Fusion refused both ways of moving a body out of a "
        f"component, so the part cannot be modified in place. Build the "
        f"replacement geometry as NEW bodies in the root and file them as a "
        f"new part instead of trying to edit this one")
if failed:
    raise ValueError(
        f"{{failed}} could not be brought back out of {component_name}")
# MARK THE BODIES THAT ARRIVED, because removing the empty part below can put
# a SECOND copy of each beside them and the two are identical by name. Which
# bodies arrived is read off the root rather than assumed from `names`: Fusion
# disambiguates a name that is already taken, so a move can land as `Panel (1)`
# and a lookup by the original name would then rename the wrong body.
_pending = list(before_names)
_marks = {{}}
for _b in root.bRepBodies:
    if _b.name in _pending:
        _pending.remove(_b.name)
        continue
    _was = _b.name
    _b.name = _was + "__unfiled"
    _marks[_b.name] = _was
# The part is empty now, and an empty part is itself a reported defect — so
# it is removed rather than left behind as the residue of a repair.
try:
    occ.deleteMe()
    _gone = True
except Exception as exc:
    _gone = False
    print(f"NOTE: {component_name} is empty but could not be removed "
          f"({{exc}}). Its bodies are back in the root and can be worked on; "
          f"file them into a NEW part rather than this one.")
# ...AND REMOVING IT UNDOES THE FILING. On a parametric design `occ.deleteMe()`
# deletes the TIMELINE FEATURE that moved the bodies into the part, so the
# originals come back — beside the copies just moved out. Measured live on
# 2704.1.53: the root went from ['Panel'] to ['Panel', 'Panel'] and the group
# that asserts one body caught it. Every guard above had already passed, since
# all of them run BEFORE the part is removed. So the reconciliation is by the
# marker: where the original came back on its own the marked copy is surplus,
# and where it did not the marked copy IS the body and takes the name back.
for _marked, _orig in list(_marks.items()):
    _copy = root.bRepBodies.itemByName(_marked)
    if _copy is None:
        continue
    if root.bRepBodies.itemByName(_orig) is None:
        _copy.name = _orig
    else:
        # A surplus copy that will not delete leaves the root holding two of
        # the same part, and the count below is what says so — in these terms
        # rather than as whatever Fusion raised, which names a body and not
        # the repair that produced it.
        try:
            _copy.deleteMe()
        except Exception:
            pass
final = root.bRepBodies.count
_missing = [n for n in names if root.bRepBodies.itemByName(n) is None]
if final != before + len(names) or _missing:
    raise ValueError(
        f"unfiling {component_name} left the root holding {{final}} bodies "
        f"where {{before + len(names)}} were expected"
        + (f", and {{_missing}} cannot be found by name" if _missing else "")
        + ". Removing the part put copies back that could not be reconciled; "
          "build the replacement geometry as NEW bodies in the root instead "
          "of editing this part")
if _gone:
    print(f"{component_name} is gone; its bodies are loose in the root again")
_mech_after = _mechanism_names()
_lost_j = _lost_l = []
if _mech_before is not None and _mech_after is not None:
    _lost_j = [n for n in _mech_before[0] if n not in _mech_after[0]]
    _lost_l = [n for n in _mech_before[1] if n not in _mech_after[1]]
if _lost_j or _lost_l:
    print(f"  REMOVED WITH IT: joints {{_lost_j}} and motion links "
          f"{{_lost_l}}. The mechanism is gone until they are stated again: "
          f"re-file the part, then re-add each [joint] and [motion_link]")
''',
    ),
    Action(
        id="joint",
        purpose="Connect two parts with a stated MOTION — rigid, or a hinge, "
                "slide, screw axis or ball.",
        # "a revolute joint is a hinge" was the note, and it is what a plan
        # took at its word: 20260910_130331's first hinged-box plan filed a box
        # and a flat lid, joined them revolute, and built no knuckle, no pin
        # and no socket — the design gate rejected it for exactly that. This
        # template adds construction points and a joint and NO body, so the
        # note must not describe it as the hinge. `test_actions` pins the note
        # against the template the way `loft`'s is pinned against its formula.
        planner_note="This is the only way a design says a part MOVES — and "
                     "it BUILDS NO MATERIAL. A revolute joint is the MOTION "
                     "of a hinge, not the hinge: the knuckles, the pin and "
                     "the socket it turns in are geometry the plan builds in "
                     "its own steps — [hinge] makes all three — before the "
                     "parts are filed. A slider is "
                     "a drawer's motion, cylindrical a screw's or a "
                     "telescoping tube's, rigid two pieces bolted solid. "
                     "State where the axis is and which way it points. Both "
                     "parts must exist as components first — see "
                     "`make_component`.",
        expect="the joint appears in the state's joints list with this motion, "
               "and NEITHER part moves when it is added",
        tags=("assembly", "mechanism"),
        slots=(
            Slot("joint_name", "name", "name for the joint"),
            Slot("component_one", "name", "the first part"),
            Slot("component_two", "name", "the second part"),
            Slot("motion", "enum",
                 "rigid: bolted solid, no movement. revolute: a hinge, turns "
                 "about the axis. slider: travels along the axis. "
                 "cylindrical: turns AND travels — a screw thread, a "
                 "telescoping tube. ball: pivots freely about the point",
                 choices=("rigid", "revolute", "slider", "cylindrical",
                          "ball")),
            # OPTIONAL now, because a gear states its own centre: `at_gear`
            # reads it off the gear body instead. One of the two is required,
            # and the template refuses a step that gives neither.
            Slot("origin_x_mm", "coord",
                 "where the joint sits, in the same coordinates the parts were "
                 "built in", required=False, default=None),
            Slot("origin_y_mm", "coord", "the joint's Y",
                 required=False, default=None),
            Slot("origin_z_mm", "coord", "the joint's Z",
                 required=False, default=None),
            Slot("axis", "enum",
                 "which way the axis points — the hinge pin, the direction of "
                 "travel. Ignored for rigid and ball",
                 choices=("x", "y", "z"), required=False, default="z"),
            Slot("at_gear", "name",
                 "a [spur_gear] body in one of the two parts: the joint sits "
                 "at that gear's centre, on its underside, about z — leave "
                 "the origin out", required=False, default=None),
        ),
        template='''\
''' + GEAR_READ_FN + '''\
def _find(name):
    for occ in root.occurrences:
        try:
            if occ.component.name == name or occ.name == name:
                return occ
        except Exception:
            continue
    return None

one = _find({component_one})
two = _find({component_two})
if one is None or two is None:
    have = []
    for occ in root.occurrences:
        try:
            have.append(occ.component.name)
        except Exception:
            pass
    raise ValueError(
        f"a joint connects two PARTS and the design holds {{have}}. A body is "
        f"not a part — call make_component on it first. Missing: "
        f"{{[n for n, o in (({component_one}, one), ({component_two}, two)) if o is None]}}")
# Compared as NAMES, before either lookup is trusted, for the reason `combine`
# records at length: Fusion's SWIG bindings hand back a fresh wrapper on every
# property read, so `one is two` compares two different Python objects around
# what may be the same occurrence and can never be True.
if {component_one} == {component_two}:
    raise ValueError(
        "component_one and component_two are the same part — a joint relates "
        "two different parts, and a part jointed to itself states nothing")

_ox, _oy, _oz = {origin_x_mm}, {origin_y_mm}, {origin_z_mm}
_axis = {axis}
_at = {at_gear}
if _at is not None:
    _g = None
    for _occ in (one, two):
        for _b in _occ.bRepBodies:
            if _b.name == _at:
                _g = _gear_of(_b)
    if _g is None:
        raise ValueError(
            f"at_gear names {at_gear}, which is not a [spur_gear] body in "
            f"{component_one} or {component_two}. File the gear into one of "
            f"the two parts first")
    for _given, _got, _lab in ((_ox, _g["cx"], "x"), (_oy, _g["cy"], "y"),
                               (_oz, _g["z_lo"], "z")):
        if _given is not None and abs(_given - _got) > 0.05:
            raise ValueError(
                f"the step states origin {{_lab}} {{_given}} and gear "
                f"{at_gear}'s centre is at {{_lab}} {{_got:.2f}} — leave the "
                f"origin out and it is read off the gear")
    if _axis != "z":
        raise ValueError(
            f"a [spur_gear] turns about z; at_gear with axis {{_axis}} would "
            f"spin it on its side")
    _ox, _oy, _oz = _g["cx"], _g["cy"], _g["z_lo"]
if _ox is None or _oy is None or _oz is None:
    raise ValueError(
        "give origin_x_mm, origin_y_mm and origin_z_mm, or at_gear naming the "
        "gear whose centre the joint turns about")

def _translation(occ):
    try:
        t = occ.transform.translation
        return (t.x, t.y, t.z)
    except Exception:
        return None

def _point_in(occ):
    """The joint's world position, expressed in this part's own space.

    A construction point added to a component is in the COMPONENT's
    coordinates, and the joint aligns the two points it is given. If they do
    not already coincide in world space Fusion MOVES a part to make them, so
    a joint stated in world coordinates and added naively silently teleports
    half the assembly. Subtracting the occurrence's own translation is what
    puts both points at the same world place, which is what makes the joint
    describe the assembly rather than rearrange it.
    """
    t = occ.transform.translation
    return adsk.core.Point3D.create(
        mm(_ox) - t.x, mm(_oy) - t.y, mm(_oz) - t.z)

geos = []
for occ in (one, two):
    # A SKETCH POINT, NEVER A CONSTRUCTION POINT.
    # `ConstructionPointInput.setByPoint` takes a raw Point3D and Fusion then
    # refuses the add outright in a PARAMETRIC design — "3 : Environment is
    # not supported", measured live on 2704.1.53 in the ROOT component as well
    # as in a sub-component, and activating the occurrence first does not
    # help. So every joint this action has ever rendered died on its first
    # call. A sketch point is accepted everywhere, keeps the height it is
    # given (a point placed on the part's own xY plane at z came back with
    # exactly that world z), and makes the same JointGeometry.
    sk = occ.component.sketches.add(occ.component.xYConstructionPlane)
    sk.name = {joint_name} + " point"
    point = sk.sketchPoints.add(_point_in(occ))
    # The joint lives in the ASSEMBLY, so it needs the point as seen through
    # the occurrence, not the component's own native handle.
    try:
        point = point.createForAssemblyContext(occ)
    except Exception:
        pass
    geos.append(adsk.fusion.JointGeometry.createByPoint(point))

before_one, before_two = _translation(one), _translation(two)
count_before = root.joints.count
# THE FIRST GEOMETRY IS THE ONE FUSION MOVES, and it refuses the joint outright
# when that part is grounded: "3 : First component to move is grounded, it can
# not move." Exactly one part of an assembly is grounded by design — that is
# what `make_component`'s `grounded` slot is for, and an assembly with nothing
# fixed floats — so naming the grounded part first is the ORDINARY case and
# not a mistake to report.
#
# THE SWAP DOES NOT COST NOTHING, and this comment said for a long time that
# it did. Neither part MOVES either way — both points are put at the same
# world position above, so the swap is immaterial to where the parts sit, and
# that much was right. What it is NOT immaterial to is the SIGN OF THE
# ROTATION: a revolute joint turns its FIRST geometry relative to its second,
# so swapping them reverses which way a positive angle drives the assembly.
# Measured live 2026-09-18 on all four hinge sides. That is why the mover is
# printed below rather than left to be inferred — a silent swap silently
# inverts every [joint_limit] the plan wrote.
# AN ASSEMBLY WITH NOTHING GROUNDED FLOATS, and a gear train that floats
# turns its PLATE when its gears are driven: the solver is free to satisfy a
# joint by moving either part. 20260923_140617 — the first working LLM-built
# train — filed its plate with `grounded` left at its default, and the whole
# base swung when the gears were turned. Its joints gave explicit origins
# rather than at_gear, so the frame is found by what the parts HOLD: where
# exactly one of the two holds a [spur_gear] gear, the other is the frame, and
# when nothing in the design is grounded it is grounded HERE and said so. Any
# other joint is only warned about: which part is the base is the plan's call.
def _holds_gear(occ):
    try:
        return any(_gear_of(b) is not None for b in occ.bRepBodies)
    except Exception:
        return False


try:
    _grounded_any = any(bool(o.isGrounded) for o in root.allOccurrences)
except Exception:
    _grounded_any = True          # cannot tell: change nothing
_gear_one, _gear_two = _holds_gear(one), _holds_gear(two)
_auto_ground = None
if not _grounded_any and _gear_one != _gear_two:
    _frame, _frame_name = ((two, {component_two}) if _gear_one
                           else (one, {component_one}))
    try:
        _frame.isGrounded = True
    except Exception as exc:
        raise ValueError(
            f"nothing in this assembly is grounded, so driving the gear would "
            f"turn {{_frame_name}} with it, and {{_frame_name}} could not be "
            f"grounded ({{exc}}). File the frame with [make_component] "
            f"grounded yes")
    if not bool(getattr(_frame, "isGrounded", False)):
        raise ValueError(
            f"grounding {{_frame_name}} did not take — it still reads "
            f"ungrounded, so the frame would turn with the gears")
    _auto_ground = _frame_name
# A GEAR PINNED TO THE ROOT CANNOT TURN. Fusion pins the first part made in a
# design (`isGroundToParent`), and `make_component` now frees every part it is
# not asked to ground — but a part filed before that, or by hand, is still
# pinned, and its joint reads 0.0 whatever it is driven to (run 9's Gear1).
# Only the GEAR is freed: which of a hinge's parts is the base is the plan's
# call, and freeing a pinned base would set it floating.
_freed_gear = None
if _gear_one != _gear_two:
    _gpart, _gname = ((one, {component_one}) if _gear_one
                      else (two, {component_two}))
    if (bool(getattr(_gpart, "isGroundToParent", False))
            and not bool(getattr(_gpart, "isGrounded", False))):
        try:
            _gpart.isGroundToParent = False
        except Exception as exc:
            raise ValueError(
                f"{{_gname}} holds a gear and is pinned to the root, so it could "
                f"never turn, and it could not be freed ({{exc}})")
        if bool(getattr(_gpart, "isGroundToParent", False)):
            raise ValueError(
                f"{{_gname}} holds a gear and is pinned to the root; freeing it "
                f"did not take, so its joint could never turn")
        _freed_gear = _gname
_one_fixed = bool(getattr(one, "isGrounded", False))
_two_fixed = bool(getattr(two, "isGrounded", False))
if _one_fixed and _two_fixed:
    raise ValueError(
        f"both {component_one} and {component_two} are grounded, so neither "
        f"can move and a joint between them states nothing. Ground exactly "
        f"one part of an assembly")
first, second = (geos[1], geos[0]) if _one_fixed else (geos[0], geos[1])
inp = root.joints.createInput(first, second)
motion = {motion}
if motion == "rigid":
    inp.setAsRigidJointMotion()
else:
    if motion == "ball":
        # A ball joint takes a PITCH and a YAW direction rather than one axis.
        # X and Y are the conventional pair and leave Z as the roll.
        names = ("XAxisJointDirection", "YAxisJointDirection")
    else:
        names = (_axis.upper() + "AxisJointDirection",)
    dirs = []
    for member in names:
        # Resolved by NAME through getattr with an explicit failure rather
        # than referenced directly: this add-in's own log carries 41 failures
        # of a VisualStyles member that was documented and absent, so an adsk
        # enum member is checked before it is used.
        if not hasattr(adsk.fusion.JointDirections, member):
            raise ValueError(
                f"this Fusion has no JointDirections.{{member}}, so the axis "
                f"cannot be set. Use motion 'rigid', which needs no axis")
        dirs.append(getattr(adsk.fusion.JointDirections, member))
    if motion == "revolute":
        inp.setAsRevoluteJointMotion(dirs[0])
    elif motion == "slider":
        inp.setAsSliderJointMotion(dirs[0])
    elif motion == "cylindrical":
        inp.setAsCylindricalJointMotion(dirs[0])
    else:
        inp.setAsBallJointMotion(dirs[0], dirs[1])
joint = root.joints.add(inp)
joint.name = {joint_name}
after_one, after_two = _translation(one), _translation(two)
print(f"joint {joint_name}: {component_one} <-{motion}-> {component_two} "
      f"about {{_axis}} at ({{_ox:g}}, {{_oy:g}}, {{_oz:g}}); "
      f"joints {{count_before}} -> {{root.joints.count}}")
# WHICH PART A POSITIVE VALUE DRIVES, said outright. For a motion with a sign
# this decides the physical direction, and the grounded swap above can change
# it without the caller having asked for anything — so it is reported rather
# than left to be inferred from a rule somebody would have to remember.
_mover = {component_two} if _one_fixed else {component_one}
if _freed_gear is not None:
    print(f"  {{_freed_gear!r}} was pinned to the root (Fusion pins the first "
          f"part made in a design) — freed, or its gear could never turn")
if _auto_ground is not None:
    print(f"  {{_auto_ground!r}} is now GROUNDED — nothing in the assembly was, "
          f"and an ungrounded frame turns with its gears")
elif not _grounded_any:
    print(f"  NOTHING IS GROUNDED: this assembly floats, so driving the joint "
          f"can move {component_two} instead of {component_one}. File the base "
          f"with [make_component] grounded yes")
if motion in ("revolute", "slider", "cylindrical"):
    print(f"  A POSITIVE {motion} value drives {{_mover}} (Fusion turns the "
          f"joint's first part). State [joint_limit] about {{_mover}}"
          + (" — SWAPPED from the order given, because the part named first "
             "is grounded and cannot move" if _one_fixed else ""))
if root.joints.count <= count_before:
    raise ValueError(
        "the joint was not added — the parts are unrelated and nothing "
        "constrains how they move")
# NEITHER PART MAY HAVE MOVED. This is the failure with no other witness: a
# joint whose two geometries did not coincide drags one part onto the other,
# and the result is a complete, valid, jointed assembly with a part in the
# wrong place. Every measurement of the bodies still reads healthy, because
# the geometry is untouched — only its position is wrong.
for label, was, now in (({component_one}, before_one, after_one),
                        ({component_two}, before_two, after_two)):
    if was is None or now is None:
        continue
    shift = max(abs(now[i] - was[i]) for i in range(3)) * 10.0
    if shift > 0.05:
        raise ValueError(
            f"adding this joint moved {{label}} by {{shift:.2f}} mm. The two "
            f"joint points did not coincide, so Fusion pulled the parts "
            f"together to make them. Check the origin is where the parts "
            f"actually meet, in the coordinates they were built in")
''',
    ),
    Action(
        id="joint_limit",
        purpose="Bound how far an existing revolute or slider joint can "
                "move — a hinge that stops at an angle, a drawer that stops "
                "before it slides out.",
        planner_note="A `[joint]` states WHAT can move; this states HOW "
                     "FAR. Without it a revolute joint spins a full circle "
                     "and a slider runs off the end of its rail — a lid "
                     "that opens is a joint AND a limit, not a joint alone. "
                     "Give degrees for a revolute joint or millimetres for "
                     "a slider, never both, and give at least one of "
                     "min/max — a one-sided limit (a stop with nothing "
                     "past it, nothing before it) is legitimate. This does "
                     "NOT reach rigid, cylindrical or ball joints: state "
                     "the design without a limit on those rather than "
                     "guessing at one. Call it right after the `[joint]` "
                     "step that made the joint.",
        expect="the joint's own motion gains the stated bound(s), read back "
               "unchanged from what was asked; the joint itself does not "
               "move and does not change type",
        tags=("assembly", "mechanism"),
        slots=(
            Slot("joint_name", "name", "the joint to bound — from the "
                                       "`[joint]` step that made it"),
            Slot("min_angle_deg", "deg",
                 "the smallest angle the REVOLUTE joint may reach. Omit for "
                 "no lower stop", required=False, default=None),
            Slot("max_angle_deg", "deg",
                 "the largest angle the REVOLUTE joint may reach. Omit for "
                 "no upper stop", required=False, default=None),
            # `coord`, never `mm`: travel is measured from wherever the
            # joint's own origin sits, so a slider legitimately runs
            # negative on one side of it — the same reasoning `origin_x_mm`
            # and every other position slot in this catalog already follow.
            Slot("min_travel_mm", "coord",
                 "the least the SLIDER joint may travel from its origin. "
                 "Omit for no lower stop", required=False, default=None),
            Slot("max_travel_mm", "coord",
                 "the most the SLIDER joint may travel from its origin. "
                 "Omit for no upper stop", required=False, default=None),
        ),
        template='''\
import math
joint = None
for j in root.joints:
    if j.name == {joint_name}:
        joint = j
        break
if joint is None:
    have = [j.name for j in root.joints]
    raise ValueError(
        f"no joint named {joint_name} — the design holds {{have}}. Add it "
        f"with [joint] first, then bound it in a later step")

_lo_deg, _hi_deg = {min_angle_deg}, {max_angle_deg}
_lo_mm, _hi_mm = {min_travel_mm}, {max_travel_mm}
_deg_given = _lo_deg is not None or _hi_deg is not None
_mm_given = _lo_mm is not None or _hi_mm is not None
if _deg_given and _mm_given:
    raise ValueError(
        "give degrees for a revolute joint OR millimetres for a slider on "
        "one call, never both — a joint is one motion or the other")
if not _deg_given and not _mm_given:
    raise ValueError(
        "nothing to bound — give min_angle_deg/max_angle_deg for a "
        "revolute joint or min_travel_mm/max_travel_mm for a slider, at "
        "least one of the pair")

# THE ORDINALS ARE THE ADD-IN'S OWN `_JOINT_TYPE_NAMES`, not guessed here —
# 1 is revolute and 2 is slider on every build this project has run, and
# `test_actions` compares this literal against that dict so the two cannot
# silently drift apart.
motion = joint.jointMotion
motion_type = getattr(motion, "jointType", None)
if _deg_given and motion_type != 1:
    raise ValueError(
        f"{joint_name} is not a revolute joint (motion type {{motion_type}}, "
        f"not 1), so it has no angle to bound. Use min_travel_mm/"
        f"max_travel_mm for a slider, or leave this joint without a limit")
if _mm_given and motion_type != 2:
    raise ValueError(
        f"{joint_name} is not a slider joint (motion type {{motion_type}}, "
        f"not 2), so it has no travel to bound. Use min_angle_deg/"
        f"max_angle_deg for a revolute, or leave this joint without a "
        f"limit")

# ANGLE LIMITS ARE RADIANS AND TRAVEL LIMITS ARE THE INTERNAL LENGTH UNIT —
# neither is a ValueInput, unlike every dimension elsewhere in this catalog,
# because JointLimits exposes plain settable floats rather than a feature
# dialog input. `mm()` already returns that same internal unit for a length;
# `math.radians()` is the equivalent conversion for an angle.
if _deg_given:
    lo = math.radians(_lo_deg) if _lo_deg is not None else None
    hi = math.radians(_hi_deg) if _hi_deg is not None else None
    limits = getattr(motion, "rotationLimits", None)
    lo_shown, hi_shown, unit = _lo_deg, _hi_deg, "deg"
else:
    lo = mm(_lo_mm) if _lo_mm is not None else None
    hi = mm(_hi_mm) if _hi_mm is not None else None
    limits = getattr(motion, "slideLimits", None)
    lo_shown, hi_shown, unit = _lo_mm, _hi_mm, "mm"

if limits is None:
    raise ValueError(
        f"the motion on {joint_name} has no limits object to set on this "
        f"Fusion build. The joint itself is unaffected — leave the design "
        f"without a limit rather than guessing at a workaround")
if lo is not None and hi is not None and lo >= hi:
    raise ValueError(
        f"the lower bound ({{lo_shown}} {{unit}}) is not below the upper "
        f"({{hi_shown}} {{unit}})")

try:
    if lo is not None:
        limits.minimumValue = lo
        limits.isMinimumValueEnabled = True
    if hi is not None:
        limits.maximumValue = hi
        limits.isMaximumValueEnabled = True
except Exception as exc:
    raise ValueError(
        f"setting the limit on {joint_name} raised: {{exc}}. The joint "
        f"itself is unaffected") from exc

# READ BACK RATHER THAN TRUSTED — the outcome guard every action in this
# catalog carries. A property write that silently did not take is a step
# reporting success having done nothing, which this project has paid for
# more than once (shell_body's thirteen identical "successes" being the
# worst of them).
_tol = math.radians(0.01) if _deg_given else 0.0001
ok = True
if lo is not None:
    ok = ok and bool(limits.isMinimumValueEnabled) \\
        and abs(limits.minimumValue - lo) < _tol
if hi is not None:
    ok = ok and bool(limits.isMaximumValueEnabled) \\
        and abs(limits.maximumValue - hi) < _tol
if not ok:
    raise ValueError(
        f"set a limit on {joint_name} and read it back different from "
        f"what was asked. This Fusion did not accept the write the way "
        f"this action expects it to")
print(f"joint_limit {joint_name}: {{unit}} [{{lo_shown}}, {{hi_shown}}]")
''',
    ),
    Action(
        id="pin_socket",
        purpose="Add a locating pin to one part and the matching socket to "
                "another, with a printing clearance between them.",
        planner_note="The join that lets two printed parts actually go "
                     "together: a lid onto a box, two halves of an enclosure, "
                     "a knob onto a shaft. The pin grows UPWARD out of the "
                     "lower part and the socket is bored into the underside "
                     "of the upper one, so state them that way round. The "
                     "clearance is what decides whether the two pieces slip "
                     "together or have to be forced — ASSEMBLY_FIT gives the "
                     "numbers; a socket cut to the pin's own diameter does "
                     "not fit at all.",
        expect="the pin part gains about the pin's own volume and the socket "
               "part loses about the socket's; both are still ONE body each, "
               "and the socket does not break through the far side",
        tags=("assembly", "join"),
        slots=(
            Slot("pin_body", "name", "the body the pin grows out of (lower)"),
            Slot("socket_body", "name",
                 "the body the socket is bored into (upper)"),
            Slot("center_x_mm", "coord", "where the pin stands, X"),
            Slot("center_y_mm", "coord", "where the pin stands, Y"),
            Slot("base_z_mm", "coord",
                 "the height the pin starts at — the face it grows out of"),
            Slot("pin_dia_mm", "mm", "diameter of the pin itself"),
            Slot("pin_length_mm", "mm", "how far the pin stands proud"),
            # RADIAL, and the docstring says so twice, because the same number
            # read as diametral is half the gap and the two parts jam.
            Slot("clearance_mm", "mm",
                 "the gap on EACH SIDE between pin and socket wall — a RADIUS "
                 "difference, not a diameter one. 0.2 is an FDM slip fit; see "
                 "ASSEMBLY_FIT", required=False, default=0.2),
        ),
        template='''\
import math
''' + GENUS_FN + '''\
pin_body = root.bRepBodies.itemByName({pin_body})
socket_body = root.bRepBodies.itemByName({socket_body})
if pin_body is None or socket_body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"pin_socket needs two EXISTING bodies in the root; the design holds "
        f"{{have}}. Bodies already moved into a component cannot be reached "
        f"from here — add the pin and socket BEFORE calling make_component")
if {pin_body} == {socket_body}:
    raise ValueError(
        "the pin and the socket are the same body, so this would bore a hole "
        "straight back into the pin it just made. A join relates two parts")
clear = {clearance_mm}
# THE CLEARANCE IS THE WHOLE POINT OF THIS ACTION, so its range is checked
# rather than left to whatever number arrived. Both ends are real failures on
# a printed part and neither is visible in any measurement of the finished
# geometry: too little and the parts fuse into one lump on the print bed or
# split it forcing them together, too much and the joint rattles and does not
# locate anything, which is what a locating pin is FOR.
if clear < 0.05:
    raise ValueError(
        f"a {{clear}} mm clearance is below anything an FDM printer resolves — "
        f"the pin and socket would be the same size, which does not assemble. "
        f"ASSEMBLY_FIT: 0.1 press, 0.2 slip, 0.35 free")
if clear > 1.0:
    raise ValueError(
        f"a {{clear}} mm clearance per side is {{2 * clear}} mm of slop across "
        f"the joint — a locating pin that loose locates nothing. "
        f"ASSEMBLY_FIT: 0.1 press, 0.2 slip, 0.35 free")
pin_r = {pin_dia_mm} / 2.0
sock_r = pin_r + clear
# The socket is cut DEEPER than the pin is long, so the parts close on their
# own faces rather than the pin bottoming out on the socket floor and holding
# them apart — a gap no measurement of either part on its own can see.
relief = 0.5
depth = {pin_length_mm} + relief
pin_before = pin_body.physicalProperties.volume * 1000
sock_before = socket_body.physicalProperties.volume * 1000
sock_genus_before = _genus_of(socket_body)
bodies_before = root.bRepBodies.count
sock_bb = socket_body.boundingBox
sock_bottom = sock_bb.minPoint.z * 10.0
sock_span = (sock_bb.maxPoint.z - sock_bb.minPoint.z) * 10.0
if depth >= sock_span:
    raise ValueError(
        f"the socket needs {{depth:.2f}} mm of depth and {socket_body} is "
        f"only {{sock_span:.2f}} mm tall, so it would bore straight through "
        f"and out the top. Shorten pin_length_mm")
# ── the pin ──────────────────────────────────────────────────────────────
sk_pin_in = root.constructionPlanes.createInput()
sk_pin_in.setByOffset(root.xYConstructionPlane, val_mm({base_z_mm}))
sk_pin = root.sketches.add(root.constructionPlanes.add(sk_pin_in))
# addByCenterRadius takes a RADIUS as a plain float in internal centimetres —
# mm() is the conversion. Passing the DIAMETER here is the mistake 6 of the 7
# logged handle sweeps made, and it builds a pin twice as thick in silence.
sk_pin.sketchCurves.sketchCircles.addByCenterRadius(
    p3d({center_x_mm}, {center_y_mm}), mm(pin_r))
ext = root.features.extrudeFeatures
pin_in = ext.createInput(profile_of(sk_pin),
                         adsk.fusion.FeatureOperations.JoinFeatureOperation)
# SCOPED, and this one is the whole action's correctness. The pin stands in
# exactly the space the socket is about to be bored out of, so an unscoped
# JOIN would fuse the pin part and the socket part into ONE BODY — the two
# pieces of a two-piece assembly welded together, reported as a successful
# join, with a volume gain that reads perfectly healthy.
pin_in.participantBodies = [pin_body]
pin_in.setDistanceExtent(False, val_mm({pin_length_mm}))
ext.add(pin_in)
pin_after = pin_body.physicalProperties.volume * 1000
pin_gain = pin_after - pin_before
pin_expect = math.pi * pin_r * pin_r * {pin_length_mm}
# ── the socket ───────────────────────────────────────────────────────────
sk_sock_in = root.constructionPlanes.createInput()
sk_sock_in.setByOffset(root.xYConstructionPlane, val_mm(sock_bottom))
sk_sock = root.sketches.add(root.constructionPlanes.add(sk_sock_in))
sk_sock.sketchCurves.sketchCircles.addByCenterRadius(
    p3d({center_x_mm}, {center_y_mm}), mm(sock_r))
sock_in = ext.createInput(profile_of(sk_sock),
                          adsk.fusion.FeatureOperations.CutFeatureOperation)
# Scoped for the mirror-image reason: the bore runs down the same axis the pin
# occupies, so an unscoped CUT would take the pin straight back off again and
# leave both parts with a hole where the join should be.
sock_in.participantBodies = [socket_body]
sock_in.setDistanceExtent(False, val_mm(depth))
ext.add(sock_in)
sock_after = socket_body.physicalProperties.volume * 1000
sock_loss = sock_before - sock_after
sock_expect = math.pi * sock_r * sock_r * depth
sock_genus_after = _genus_of(socket_body)
print(f"pin Ø{pin_dia_mm} x {pin_length_mm} on {pin_body}: "
      f"{{pin_before:.1f}} -> {{pin_after:.1f}} mm3 (+{{pin_gain:.1f}}, "
      f"expected +{{pin_expect:.1f}})")
print(f"socket Ø{{2 * sock_r:.2f}} x {{depth:.2f}} deep in {socket_body}: "
      f"{{sock_before:.1f}} -> {{sock_after:.1f}} mm3 (-{{sock_loss:.1f}}, "
      f"expected -{{sock_expect:.1f}}); clearance {{clear}} mm per side")
print(f"bodies {{bodies_before}} -> {{root.bRepBodies.count}}; socket holes "
      f"{{sock_genus_before}} -> {{sock_genus_after}}")
# A JOIN THAT ADDED NOTHING IS THE FAILURE THIS ACTION EXISTS TO PREVENT, and
# it is silent: the extrude runs, the step reports success, and the two parts
# have nothing to locate them. A pin standing on air joins to no body at all.
if pin_gain < 0.5 * pin_expect:
    raise ValueError(
        f"the pin added only {{pin_gain:.1f}} mm3 of an expected "
        f"{{pin_expect:.1f}} — it is not standing on {pin_body}. base_z_mm "
        f"{base_z_mm} is not a face of that part, or ({center_x_mm}, "
        f"{center_y_mm}) is off the edge of it")
if sock_loss < 0.5 * sock_expect:
    raise ValueError(
        f"the socket removed only {{sock_loss:.1f}} mm3 of an expected "
        f"{{sock_expect:.1f}} — it is boring mostly air. ({center_x_mm}, "
        f"{center_y_mm}) is not over solid material on {socket_body}")
if root.bRepBodies.count != bodies_before:
    raise ValueError(
        f"the body count went {{bodies_before}} -> {{root.bRepBodies.count}}. "
        f"The pin was meant to JOIN its part and the socket to cut its own: a "
        f"new body means the pin landed clear of {pin_body} and is a loose "
        f"peg floating beside it")
# The socket is blind by construction, and the genus is the only witness that
# says so — the volume drop of a socket that broke through the top looks
# exactly like the volume drop of one that stopped.
if (isinstance(sock_genus_before, int) and isinstance(sock_genus_after, int)
        and sock_genus_after > sock_genus_before):
    raise ValueError(
        f"the socket opened a hole clean through {socket_body} "
        f"({{sock_genus_before}} -> {{sock_genus_after}}) — it is a blind "
        f"pocket, not a bore. Shorten pin_length_mm")
''',
    ),
    Action(
        id="rod",
        purpose="A cylinder along X, Y or Z from a stated start point — a "
                "hinge pin, a knuckle, an axle, a dowel, a bore through a side.",
        # NOTHING ELSE HERE LIES ON ITS SIDE. Every other body-maker sketches
        # on xY and runs up Z, or revolves about Z, so a hinge — knuckles
        # along an edge and a pin through them — had no action at all, and
        # 20260910_130331 is a hinged box whose plans could not name one.
        planner_note="The one body-maker that can lie on its side: every "
                     "other extrude runs up Z and every revolve turns about "
                     "it. `new` makes its own body — a pin that must stay free "
                     "of the knuckles it passes through. `join` fuses it onto "
                     "a body — a knuckle along a hinge edge, a boss on a side. "
                     "`cut` bores it into one — the hole a pin turns in, at "
                     "the pin's diameter plus twice ASSEMBLY_FIT's clearance. "
                     "A whole hinge between two parts is [hinge], not rods. "
                     "A knuckle is TWO rods: a `join` at its OUTER diameter, "
                     "then a `cut` through it at the bore. "
                     "State the axis, the centre of the START face, the length "
                     "it runs in the POSITIVE direction of that axis, and the "
                     "diameter.",
        expect="`new` adds one body of exactly this length and diameter; "
               "`join` and `cut` leave the body count unchanged and move the "
               "target's volume the right way",
        tags=("body", "join", "cut"),
        slots=(
            Slot("body_name", "name", "for `new`, the rod's own name; for "
                 "`join`/`cut`, the body it fuses onto or bores into"),
            Slot("axis", "enum", "the direction the rod runs",
                 choices=("x", "y", "z")),
            Slot("start_x_mm", "coord", "X of the centre of the rod's START face"),
            Slot("start_y_mm", "coord", "Y of the centre of the START face"),
            Slot("start_z_mm", "coord", "Z of the centre of the START face"),
            Slot("length_mm", "mm", "how far it runs from the start, in the "
                 "POSITIVE direction of its axis"),
            Slot("dia_mm", "mm", "its diameter — a DIAMETER, halved here"),
            Slot("operation", "enum", "new body, fused onto body_name, or "
                 "bored into body_name", choices=("new", "join", "cut")),
        ),
        template='''\
import math
axis, op = {axis}, {operation}
sx, sy, sz = {start_x_mm}, {start_y_mm}, {start_z_mm}
L, d = {length_mm}, {dia_mm}
base_plane, off, u = {{
    "x": (root.yZConstructionPlane, sx, (1.0, 0.0, 0.0)),
    "y": (root.xZConstructionPlane, sy, (0.0, 1.0, 0.0)),
    "z": (root.xYConstructionPlane, sz, (0.0, 0.0, 1.0)),
}}[axis]
target = root.bRepBodies.itemByName({body_name})
if op == "new" and target is not None:
    raise ValueError(
        f"a body named {body_name} already exists — a new rod needs a name of "
        f"its own, or use operation 'join'/'cut' to act on that body")
if op != "new" and target is None:
    raise ValueError(f"no body named {body_name} to {{op}} the rod into")


def _sketch_at(offset):
    if abs(offset) < 1e-9:
        return root.sketches.add(base_plane)
    ci = root.constructionPlanes.createInput()
    ci.setByOffset(base_plane, val_mm(offset))
    return root.sketches.add(root.constructionPlanes.add(ci))


# WHERE THE PLANE LANDS IS MEASURED, NOT ASSUMED. An offset runs along the
# base plane's own normal and nothing here states which way that points for
# yZ and xZ — the sketch-Y sign on xZ is this catalog's most expensive lesson.
# The START point has to lie ON the sketch; if the offset went the other way it
# sits 2 x off away, and the plane is rebuilt on the side that puts it there.
sk = _sketch_at(off)
if abs(sk.modelToSketchSpace(p3d(sx, sy, sz)).z) * 10.0 > 0.01:
    sk.deleteMe()
    sk = _sketch_at(-off)
_start = sk.modelToSketchSpace(p3d(sx, sy, sz))
if abs(_start.z) * 10.0 > 0.01:
    raise ValueError(
        f"could not put a sketch through the start point ({{sx}}, {{sy}}, "
        f"{{sz}}): it lands {{_start.z * 10.0:.2f}} mm off every plane tried")
sk.sketchCurves.sketchCircles.addByCenterRadius(_start, mm(d / 2.0))
# WHICH WAY IS +AXIS IS MEASURED TOO — face_pocket's idiom, verified live: the
# signed distance is whatever the sketch makes of the rod's far end.
_end = sk.modelToSketchSpace(p3d(sx + u[0] * L, sy + u[1] * L, sz + u[2] * L))
_reach = (_end.z - _start.z) * 10.0
if abs(abs(_reach) - L) > 0.05:
    raise ValueError(
        f"the sketch plane is not square to the {{axis}} axis — a {{L}} mm rod "
        f"measures {{_reach:.2f}} mm along it")
bodies_before = root.bRepBodies.count
seen = {{b.name for b in root.bRepBodies}}
before = target.physicalProperties.volume * 1000 if target is not None else 0.0
inp = root.features.extrudeFeatures.createInput(profile_of(sk), {{
    "new": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
    "join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
    "cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
}}[op])
inp.setDistanceExtent(False, val_mm(_reach))
if target is not None:
    # SCOPED: an unscoped join or cut takes every body it passes through, and
    # a bore through a knuckle would also bore the pin sitting in it.
    inp.participantBodies = [target]
root.features.extrudeFeatures.add(inp)
full = math.pi / 4.0 * d * d * L
if op == "new":
    made = [b for b in root.bRepBodies if b.name not in seen]
    if root.bRepBodies.count != bodies_before + 1 or len(made) != 1:
        raise ValueError(
            f"a new rod should add ONE body; the count went {{bodies_before}} "
            f"-> {{root.bRepBodies.count}}")
    rod = made[0]
    rod.name = {body_name}
    if rod.name != {body_name}:
        raise ValueError(f"the rod came out named {{rod.name!r}}, not "
                         f"{body_name} — Fusion disambiguated the name")
    bb = rod.boundingBox
    lo = (bb.minPoint.x * 10, bb.minPoint.y * 10, bb.minPoint.z * 10)
    hi = (bb.maxPoint.x * 10, bb.maxPoint.y * 10, bb.maxPoint.z * 10)
    k = "xyz".index(axis)
    s0 = (sx, sy, sz)[k]
    vol = rod.physicalProperties.volume * 1000
    print(f"rod {body_name} along {{axis}}: {{lo[k]:.2f}} -> {{hi[k]:.2f}} mm, "
          f"volume {{vol:.1f}} of {{full:.1f}} mm3")
    if abs(lo[k] - s0) > 0.05 or abs(hi[k] - (s0 + L)) > 0.05:
        raise ValueError(
            f"the rod runs {{lo[k]:.2f}} -> {{hi[k]:.2f}} along {{axis}}, not "
            f"{{s0}} -> {{s0 + L}} — it was built in the wrong direction")
    if abs(vol - full) > 0.01 * full:
        raise ValueError(
            f"the rod weighs {{vol:.1f}} mm3 where a Ø{{d}} x {{L}} cylinder is "
            f"{{full:.1f}} — the section is not the diameter asked for")
else:
    after = target.physicalProperties.volume * 1000
    moved = after - before
    print(f"rod {{op}} on {body_name} along {{axis}}: volume {{before:.1f}} -> "
          f"{{after:.1f}} mm3 (a free rod is {{full:.1f}})")
    if root.bRepBodies.count != bodies_before:
        raise ValueError(
            f"the body count went {{bodies_before}} -> "
            f"{{root.bRepBodies.count}}: a {{op}} must leave it unchanged. "
            f"A join that does not overlap {body_name} leaves the rod loose; a "
            f"cut that crosses it severs it")
    if op == "join" and not 0 < moved <= full * 1.001:
        raise ValueError(
            f"the join added {{moved:.1f}} mm3 — the rod does not overlap "
            f"{body_name}, so nothing fused. Start it INSIDE the body")
    if op == "cut" and not 0 < -moved <= full * 1.001:
        raise ValueError(
            f"the cut removed {{-moved:.1f}} mm3 — the rod does not pass through "
            f"{body_name} where it was stated")
''',
    ),
    Action(
        id="enclosure",
        purpose="A box and its lid as two parts: the base hollowed open at "
                "the top, the lid standing on its rim, and how they are held "
                "together.",
        # 21 OF THE 49 LEDGERED RUNS WERE BOXES WITH LIDS, and the gate found
        # the same faults in them a different way each time — see
        # `enclosure_layout`. Composed from primitives it is ten to twenty
        # steps of arithmetic; here it is one step whose pieces each keep the
        # outcome guard they were proved with.
        planner_note="THE BOX AND ITS LID IN ONE STEP — use it for any case, "
                     "box or enclosure with a lid instead of composing one. "
                     "It builds `base_body` hollowed open at the top and "
                     "`lid_body` STANDING ON ITS RIM. height_mm is the CLOSED "
                     "box, lid included: envelope_mm is length x width x "
                     "height, and cavity_mm is (length - 2 wall) x (width - "
                     "2 wall) x (height - lid - wall). closure `plain` adds "
                     "nothing (for a [hinge] after it); `lip` hangs a "
                     "locating ring under the lid; `screws` puts a boss with "
                     "a pilot hole in each inside corner and a clearance hole "
                     "through the lid above it — keep mounted parts clear of "
                     "the corners; screw_head `counterbore` sinks the heads "
                     "(lid 4 for M3) and nothing drills the lid again. Then, BEFORE filing: port cutouts "
                     "([face_pocket] through=yes on the base's sides), edge "
                     "breaks, any [hinge]; then [make_component] the base "
                     "(grounded) and the lid. access is +Z, and the lid is "
                     "NOT listed under closed_by. The box is CENTRED on "
                     "(center_x_mm, center_y_mm), the origin by default: a "
                     "position from a corner is shifted by minus half the "
                     "length and width.",
        expect="exactly two new bodies, the base and the lid; the base is "
               "hollow and open at the top and the lid's underside is at the "
               "base's rim; with screws, the lid gains four holes through it "
               "and the base none",
        tags=("body", "hollow", "vessel", "assembly", "join", "cut"),
        slots=(
            Slot("length_mm", "mm", "outside size along X"),
            Slot("width_mm", "mm", "outside size along Y"),
            Slot("height_mm", "mm", "outside height of the CLOSED box, lid "
                 "included"),
            Slot("closure", "enum", "how the lid is held: `plain` (none — "
                 "for a [hinge]), `lip` (a locating ring under the lid) or "
                 "`screws` (four corner bosses and lid holes)",
                 choices=("plain", "lip", "screws")),
            Slot("wall_mm", "mm", "wall and floor thickness, 2–3 for a "
                 "printed enclosure", required=False, default=2.0),
            Slot("lid_mm", "mm", "lid thickness", required=False,
                 default=2.0),
            Slot("corner_r_mm", "coord", "radius of the four vertical "
                 "outside corners, R3–8 for an enclosure",
                 required=False, default=3.0),
            Slot("center_x_mm", "coord", "centre of the box in X",
                 required=False, default=0.0),
            Slot("center_y_mm", "coord", "centre of the box in Y",
                 required=False, default=0.0),
            Slot("lip_mm", "mm", "lip only: how far the lip hangs into the "
                 "box", required=False, default=1.5),
            Slot("clearance_mm", "mm", "lip only: gap per SIDE between lip "
                 "and wall — 0.2 slips in by hand", required=False,
                 default=0.2),
            Slot("screw", "enum", "screws only: the screw size",
                 choices=tuple(ENCLOSURE_SCREWS), required=False,
                 default="M3"),
            Slot("screw_head", "enum", "screws only: `plain` clearance "
                 "holes in the lid, or `counterbore` to sink each head "
                 "flush in them", choices=("plain", "counterbore"),
                 required=False, default="plain"),
            Slot("base_body", "name", "name for the base", required=False,
                 default="Base"),
            Slot("lid_body", "name", "name for the lid", required=False,
                 default="Lid"),
        ),
        template="",
        expand=_expand_enclosure,
        uses=("extrude_rectangle", "shell_body", "combine", "rod", "hole",
              "counterbore"),
    ),
    Action(
        id="hinge",
        purpose="A pin hinge between two parts: alternating knuckles, a "
                "bore through them, a free pin.",
        # FIFTEEN PLANS IN FIVE LIVE RUNS COMPOSED THIS FROM PRIMITIVES AND NOT
        # ONE CAME OUT RIGHT (20260910_130331, _151335, _181603, _192750 and
        # the pencil case of _195431). The knowledge was in the prompt
        # every time — a knuckle is a boss at OD = 2 x its bore, 0.35 per side
        # on the pin, 3 : 2 alternating — and each plan still got at least
        # three of six independent facts wrong, a DIFFERENT three each time:
        # the knuckle drawn at the bore or at the pin, the bore missing or
        # drilled across the axis, knuckles overlapping along it, the axis
        # buried in a wall or on the wrong side, no pin, no clearance. The
        # design gate's reviewer prescribed the wrong geometry back as a fix.
        # That is not a rule being misread; it is arithmetic spread over ten to
        # thirty steps, so it lives here once, where it can be checked — the
        # move `pin_socket`, `flute_band` and `rod` each already made.
        planner_note="THE HINGE ITSELF — knuckles, bore and pin — in one step, "
                     "and the only reliable way this system has to make one. "
                     "Build the base and the lid first, the lid STANDING ON "
                     "the base (its base_z at the base's top) and both flush "
                     "on the hinge side. BREAK BOTH PARTS' EDGES FIRST, then "
                     "call this, then file the parts: once the knuckles are on, "
                     "each body's bounding box includes them and an 'all "
                     "edges' fillet has to run round them, which is where a "
                     "live run's lid fillet failed four ways while the base's, "
                     "done before the hinge, held. It reads both bodies, "
                     "stands the hinge axis just OUTSIDE that side at the lid "
                     "line, sizes every knuckle at twice its bore (the boss "
                     "rule) round a bore 0.35 per side over the pin, gives "
                     "the base both end knuckles, and adds the pin as its own "
                     "body. It PRINTS the axis and which way the lid opens: "
                     "after filing, state the [joint] revolute at that point "
                     "with the LID's component FIRST (Fusion turns the "
                     "joint's first part, so naming the base first inverts "
                     "the sign), and the [joint_limit] with the sign it "
                     "gives — on two of the four sides the lid opens at "
                     "NEGATIVE angles. STATE envelope_mm WITH THE KNUCKLES "
                     "IN: they reach pin + 0.7 mm above the base's top and "
                     "2 x (pin + 0.7) + 0.4 mm past the hinge face, and a "
                     "build measured over its envelope gets trimmed.",
        expect="each knuckle fuses to its own part and each part gains one "
               "hole through it per knuckle once the bore is cut; the pin is "
               "exactly one new body of the stated diameter and span",
        tags=("body", "assembly", "mechanism", "join", "cut"),
        slots=(
            Slot("base_body", "name", "the part that STAYS; its top is the "
                 "hinge line"),
            Slot("lid_body", "name", "the part that SWINGS, standing on it"),
            Slot("edge", "enum", "the side the hinge runs along: `min_y` is "
                 "the parts' lowest-Y side",
                 choices=("min_y", "max_y", "min_x", "max_x")),
            Slot("pin_dia_mm", "mm", "the pin's diameter, Ø3–5 printed"),
            Slot("knuckles", "num", "ODD, >= 3; the base takes both ends",
                 required=False, default=5),
            Slot("span_mm", "coord", "length of edge the knuckles occupy, "
                 "centred; 0 takes 80%", required=False, default=0.0),
            Slot("clearance_mm", "mm", "per SIDE between pin and bore",
                 required=False, default=0.35),
            Slot("gap_mm", "mm", "between knuckles, and knuckle to the other "
                 "part", required=False, default=0.4),
            Slot("wall_mm", "mm", "the wall on the hinge side; each leaf sinks "
                 "half of it", required=False, default=2.0),
            Slot("pin_name", "name", "name for the pin body",
                 required=False, default="HingePin"),
        ),
        template='''\
import math
''' + GENUS_FN + '''\
base = root.bRepBodies.itemByName({base_body})
lid = root.bRepBodies.itemByName({lid_body})
if base is None or lid is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"hinge needs both parts as bodies in the root; the design holds "
        f"{{have}}. A body already filed with make_component cannot be reached "
        f"from here — build the hinge BEFORE filing the parts")
if {base_body} == {lid_body}:
    raise ValueError(
        f"the base and the lid are both {base_body} — a hinge joins TWO parts")
if root.bRepBodies.itemByName({pin_name}) is not None:
    raise ValueError(
        f"a body named {pin_name} already exists — give the pin a name of its "
        f"own")
edge = {edge}
pin_d, c, gap, wall = {pin_dia_mm}, {clearance_mm}, {gap_mm}, {wall_mm}
n = {knuckles}
if n != int(n) or n < 3 or int(n) % 2 == 0:
    raise ValueError(
        f"knuckles must be an ODD whole number, at least 3 — the base takes "
        f"both ends, so the parts alternate 3 : 2 or 4 : 3; got {{n}}")
n = int(n)
# THE NUMBERS TWELVE PLANS GOT WRONG, derived once. The bore is the pin plus
# the free fit on each side; the knuckle is a boss round that bore at twice its
# diameter, so its RADIUS is the bore's diameter; each leaf sinks half a wall.
bore = pin_d + 2.0 * c
r = bore
e = wall / 2.0


def _box(b):
    bb = b.boundingBox
    return ((bb.minPoint.x * 10, bb.minPoint.y * 10, bb.minPoint.z * 10),
            (bb.maxPoint.x * 10, bb.maxPoint.y * 10, bb.maxPoint.z * 10))


b_lo, b_hi = _box(base)
l_lo, l_hi = _box(lid)
z_p = b_hi[2]
# 20260910_192750's plans extruded the lid from z=0, INSIDE the box it was
# meant to close. There is no hinge line to find on that geometry.
if l_hi[2] <= z_p + 0.01 or l_lo[2] < (b_lo[2] + z_p) / 2.0:
    raise ValueError(
        f"{lid_body} does not stand ON {base_body}: the base's top is at "
        f"z={{z_p:.1f}} and the lid spans z {{l_lo[2]:.1f}}..{{l_hi[2]:.1f}}. "
        f"Build the lid on the base (extrude_rectangle's base_z_mm at the "
        f"base's height) — the hinge line is the base's top edge")
along = 0 if edge in ("min_y", "max_y") else 1
perp = 1 - along
s = -1.0 if edge.startswith("min") else 1.0
face = (b_lo if s < 0 else b_hi)[perp]
lid_face = (l_lo if s < 0 else l_hi)[perp]
if abs(lid_face - face) > 1.0:
    raise ValueError(
        f"the parts are not flush on the {{edge}} side: {base_body}'s face is at "
        f"{{face:.1f}} and {lid_body}'s at {{lid_face:.1f}}. A hinge runs along a "
        f"side both parts share")
a0, a1 = max(b_lo[along], l_lo[along]), min(b_hi[along], l_hi[along])
shared = a1 - a0
span = {span_mm} if {span_mm} > 0 else 0.8 * shared
if span > shared + 1e-6:
    raise ValueError(
        f"a {{span:.1f}} mm hinge does not fit the {{shared:.1f}} mm the two "
        f"parts share along that side")
k_len = (span - (n - 1) * gap) / n
if k_len < max(3.0, pin_d):
    raise ValueError(
        f"{{n}} knuckles in {{span:.1f}} mm are {{k_len:.1f}} mm long each — "
        f"shorter than the pin is thick. Ask for fewer knuckles or a longer "
        f"span")
start = (a0 + a1) / 2.0 - span / 2.0
# THE AXIS STANDS OUTSIDE THE FACE by a knuckle's radius and the running gap,
# so one part's knuckles clear the OTHER part's face, closed and swinging.
axis_p = face + s * (r + gap)
h_base = min(r, z_p - b_lo[2])
h_lid = min(r, l_hi[2] - z_p)


def _w(a, p, z):
    v = [0.0, 0.0, 0.0]
    v[along], v[perp], v[2] = a, p, z
    return p3d(v[0], v[1], v[2])


base_plane = root.yZConstructionPlane if along == 0 else root.xZConstructionPlane


def _plane_at(off):
    if abs(off) < 1e-9:
        return root.sketches.add(base_plane)
    ci = root.constructionPlanes.createInput()
    ci.setByOffset(base_plane, val_mm(off))
    return root.sketches.add(root.constructionPlanes.add(ci))


def _sketch_at(a):
    # rod's idiom: which side of the base plane an offset lands on is
    # MEASURED — the plane is rebuilt on the side that holds the axis point.
    probe = _w(a, axis_p, z_p)
    sk = _plane_at(a)
    if abs(sk.modelToSketchSpace(probe).z) * 10.0 > 0.01:
        sk.deleteMe()
        sk = _plane_at(-a)
    if abs(sk.modelToSketchSpace(probe).z) * 10.0 > 0.01:
        raise ValueError(
            f"could not put a sketch square to the hinge axis at {{a:.2f}} mm")
    return sk


def _extrude(sk, a, length, op, targets):
    # ...and so is which way +axis runs along the sketch.
    reach = (sk.modelToSketchSpace(_w(a + length, axis_p, z_p)).z
             - sk.modelToSketchSpace(_w(a, axis_p, z_p)).z) * 10.0
    if abs(abs(reach) - length) > 0.05:
        raise ValueError(
            f"the sketch is not square to the hinge axis — {{length:.2f}} mm "
            f"measures {{reach:.2f}} mm along it")
    profs = adsk.core.ObjectCollection.create()
    for p in sk.profiles:
        profs.add(p)
    if profs.count == 0:
        raise ValueError("a hinge sketch closed into no profile")
    inp = root.features.extrudeFeatures.createInput(profs, op)
    inp.setDistanceExtent(False, val_mm(reach))
    if targets:
        # SCOPED: an unscoped join or cut takes every body it passes through,
        # and the bore must not reach the pin or anything else in the design.
        inp.participantBodies = targets
    root.features.extrudeFeatures.add(inp)


def _union_area(h):
    # circle of radius r, plus the leaf from the axis to e inside the face over
    # a height h, less the quarter-disc band the two share
    shared_ = (h / 2.0) * math.sqrt(max(r * r - h * h, 0.0)) \\
        + (r * r / 2.0) * math.asin(min(h / r, 1.0))
    return math.pi * r * r + (r + gap + e) * h - shared_


ops = adsk.fusion.FeatureOperations
bodies0 = root.bRepBodies.count
g_base0, g_lid0 = _genus_of(base), _genus_of(lid)
count = {{"base": 0, "lid": 0}}
for i in range(n):
    owner, key = (base, "base") if i % 2 == 0 else (lid, "lid")
    a = start + i * (k_len + gap)
    z_lo, z_hi = ((z_p - h_base, z_p) if key == "base"
                  else (z_p, z_p + h_lid))
    sk = _sketch_at(a)
    sk.sketchCurves.sketchCircles.addByCenterRadius(
        sk.modelToSketchSpace(_w(a, axis_p, z_p)), mm(r))
    sk.sketchCurves.sketchLines.addTwoPointRectangle(
        sk.modelToSketchSpace(_w(a, axis_p, z_lo)),
        sk.modelToSketchSpace(_w(a, face - s * e, z_hi)))
    before = owner.physicalProperties.volume * 1000
    _extrude(sk, a, k_len, ops.JoinFeatureOperation, [owner])
    if root.bRepBodies.count != bodies0:
        raise ValueError(
            f"knuckle {{i + 1}} did not fuse to its part: the body count went "
            f"{{bodies0}} -> {{root.bRepBodies.count}}. Its leaf sinks {{e:.1f}} "
            f"mm into the {{edge}} face — the part is not solid there")
    gained = owner.physicalProperties.volume * 1000 - before
    h = z_hi - z_lo
    top = _union_area(h) * k_len
    if not (_union_area(h) - e * h) * k_len * 0.97 <= gained <= top * 1.01:
        raise ValueError(
            f"knuckle {{i + 1}} added {{gained:.1f}} mm3 where a knuckle and "
            f"its leaf are {{(_union_area(h) - e * h) * k_len:.1f}}-{{top:.1f}} "
            f"— it did not land where the hinge axis is")
    count[key] += 1

# ONE BORE THROUGH EVERY KNUCKLE, a millimetre past each end, cutting only the
# two parts. Bored, each knuckle is a ring on its leaf: one new hole through
# its part per knuckle, which is what separates a knuckle the pin turns in from
# a solid peg (20260910_192750) or a bore that missed the axis.
a_b = start - 1.0
sk = _sketch_at(a_b)
sk.sketchCurves.sketchCircles.addByCenterRadius(
    sk.modelToSketchSpace(_w(a_b, axis_p, z_p)), mm(bore / 2.0))
_extrude(sk, a_b, span + 2.0, ops.CutFeatureOperation, [base, lid])
if root.bRepBodies.count != bodies0:
    raise ValueError(
        f"the bore changed the body count {{bodies0}} -> "
        f"{{root.bRepBodies.count}} — it severed a knuckle from its part")
for part, g0, k, nm in ((base, g_base0, "base", {base_body}),
                        (lid, g_lid0, "lid", {lid_body})):
    g1 = _genus_of(part)
    if g0 is not None and g1 is not None and g1 - g0 != count[k]:
        raise ValueError(
            f"{{nm}} gained {{g1 - g0}} hole(s) through it where its "
            f"{{count[k]}} bored knuckle(s) should give {{count[k]}} — the bore "
            f"missed a knuckle or broke into the part")

# THE PIN, its own body: 0.35 per side of air all round, so nothing fuses it.
seen = {{b.name for b in root.bRepBodies}}
sk = _sketch_at(start)
sk.sketchCurves.sketchCircles.addByCenterRadius(
    sk.modelToSketchSpace(_w(start, axis_p, z_p)), mm(pin_d / 2.0))
_extrude(sk, start, span, ops.NewBodyFeatureOperation, None)
made = [b for b in root.bRepBodies if b.name not in seen]
if root.bRepBodies.count != bodies0 + 1 or len(made) != 1:
    raise ValueError(
        f"the pin should be ONE new body; the count went {{bodies0}} -> "
        f"{{root.bRepBodies.count}}")
pin = made[0]
pin.name = {pin_name}
if pin.name != {pin_name}:
    raise ValueError(f"the pin came out named {{pin.name!r}}, not {pin_name}")
full = math.pi / 4.0 * pin_d * pin_d * span
vol = pin.physicalProperties.volume * 1000
if abs(vol - full) > 0.01 * full:
    raise ValueError(
        f"the pin weighs {{vol:.1f}} mm3 where a Ø{{pin_d}} x {{span:.1f}} pin "
        f"is {{full:.1f}} — it was not built where the bore is")
ax = "x" if along == 0 else "y"
o = [0.0, 0.0, z_p]
o[along], o[perp] = start + span / 2.0, axis_p
print(f"hinge on the {{edge}} side: {{n}} knuckles ({{count['base']}} on "
      f"{base_body}, {{count['lid']}} on {lid_body}), {{k_len:.2f}} mm long, "
      f"OD {{2 * r:.2f}} round a Ø{{bore:.2f}} bore; pin {pin_name} "
      f"Ø{{pin_d}} x {{span:.2f}} mm")
print(f"HINGE AXIS along {{ax}} through ({{o[0]:.2f}}, {{o[1]:.2f}}, "
      f"{{o[2]:.2f}}) — state the [joint] revolute there, axis {{ax}}")
# WHICH WAY IS OPEN depends on the side AND on WHICH PART FUSION TURNS, which
# is the joint's FIRST geometry. Right-hand rule about +axis with the LID as
# that first part: the lid lies inward of the axis, so about +x it rises for a
# positive angle on the min_y side and a negative one on max_y, and about +y
# the reverse.
#
# NAMING THE LID FIRST IS LOAD-BEARING, not a preference. `joints.add` turns
# the FIRST geometry relative to the second, so with the BASE first a positive
# angle turns the base and the lid is seen to swing the OTHER way — every sign
# here inverts. This arithmetic was stated for years as a function of the edge
# alone, and the precondition it needs was never written down or checked:
# `test_actions` only ever asserted this expression against the identical
# expression in `hinge_opens_positive`, so the pair agreed with each other and
# neither had been compared with a joint anybody had actually driven.
# Measured live on all four sides, both orders (2026-09-18): lid-first matches
# this arithmetic 4 of 4, base-first inverts it 4 of 4. `20260918_094710`
# named the base first with nothing grounded, and its lid swung down THROUGH
# the box — at -60 deg the lid's underside sat below the base's own floor.
opens_positive = (s < 0) if along == 0 else (s > 0)
print(f"THE LID OPENS at {{'POSITIVE' if opens_positive else 'NEGATIVE'}} "
      f"angles. State the [joint] with the LID's component FIRST and the "
      f"base's SECOND — Fusion turns the first one, and naming them the "
      f"other way round reverses this sign. Then bound it with [joint_limit] "
      f"{{'0 to 110' if opens_positive else '-110 to 0'}} degrees")
''',
    ),
    Action(
        id="extrude_outline",
        purpose="Extrude an ARBITRARY closed outline — any run of straight "
                "edges and arcs — into a solid.",
        planner_note="The catalog's other body-makers each build one fixed "
                     "shape: a rectangle, a regular N-gon, a circle, a solid "
                     "of revolution. Anything whose plan view is none of "
                     "those — a bracket with a waisted arm, a D-handle, a "
                     "teardrop base, a cam, a tab with a rounded nose — had "
                     "no action at all and had to be hand-written. State the "
                     "outline's corners in order as `x,y; x,y; ...` in mm, "
                     "and put a THIRD number on a point to curve the edge "
                     "leaving it: that number is how far the middle of the "
                     "edge stands out from the straight line, positive to the "
                     "LEFT of the direction you are travelling. State "
                     "corner_r_mm instead when every corner takes the same "
                     "round — EDGE_TREATMENT asks for that on an outside "
                     "corner, and drawn into the profile it survives every "
                     "later operation.",
        expect="one new solid body whose volume is exactly the outline's own "
               "area times the height — the action computes that area and "
               "refuses anything else",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("outline_mm", "points",
                 "the outline's corners in order, `x,y; x,y; ...`, all in "
                 "mm; a third number on a point BULGES the edge leaving it"),
            Slot("height_mm", "mm", "how far it is extruded, along Z"),
            Slot("corner_r_mm", "coord",
                 "one radius applied to EVERY corner, drawn into the profile; "
                 "0 leaves them as stated. Cannot be combined with a per-edge "
                 "bulge — state one or the other",
                 required=False, default=0.0),
            Slot("base_z_mm", "coord",
                 "height the BOTTOM of the body sits at; 0 stands it on the "
                 "origin", required=False, default=0.0),
        ),
        template='''\
import math
pts = {outline_mm}
r = {corner_r_mm}
flat = [(p[0], p[1]) for p in pts]
bulges = [(p[2] if len(p) > 2 else 0.0) for p in pts]
if r < 0:
    raise ValueError(f"corner_r_mm {corner_r_mm} cannot be negative")
if r and any(bulges):
    raise ValueError(
        f"corner_r_mm {corner_r_mm} rounds EVERY corner of a straight-sided "
        f"outline, and this outline already states curves of its own "
        f"(bulges {{[b for b in bulges if b]}}). State one or the other: put "
        f"the radius in as bulges if the corners differ, or drop the bulges")
# THE AREA IS COMPUTED, NOT GUESSED, and that is what makes the check below
# worth having. Shoelace over the corners, plus each arc's circular segment
# signed by which side of its own edge the bulge falls on: a bulge to the LEFT
# of travel eats into a counter-clockwise outline and adds to a clockwise one,
# which `abs(shoelace - sum)` gets right either way round.
shoelace = 0.0
for _i in range(len(flat)):
    _a, _b = flat[_i], flat[(_i + 1) % len(flat)]
    shoelace += _a[0] * _b[1] - _b[0] * _a[1]
shoelace /= 2.0
segments = 0.0
for _i, _bulge in enumerate(bulges):
    if not _bulge:
        continue
    _a, _b = flat[_i], flat[(_i + 1) % len(flat)]
    _half = math.hypot(_b[0] - _a[0], _b[1] - _a[1]) / 2.0
    _rad = (_bulge * _bulge + _half * _half) / (2.0 * abs(_bulge))
    _ang = 2.0 * math.atan2(_half, _rad - abs(_bulge))
    segments += math.copysign(
        _rad * _rad / 2.0 * (_ang - math.sin(_ang)), _bulge)
area = abs(shoelace - segments)
if area <= 0.0:
    raise ValueError(
        f"the outline encloses no area — its points are collinear, or every "
        f"arc cancels the polygon they close. Check the coordinates")
if {base_z_mm}:
    _pin = root.constructionPlanes.createInput()
    _pin.setByOffset(root.xYConstructionPlane, val_mm({base_z_mm}))
    sk = root.sketches.add(root.constructionPlanes.add(_pin))
else:
    sk = root.sketches.add(root.xYConstructionPlane)
# round_poly and arc_poly both CLOSE the loop themselves and both refuse a
# self-intersecting outline before Fusion sees it, so the "profiles.count is
# 0" and "closed into 3 profiles" failures cannot arrive from here.
if r:
    round_poly(sk, flat, r)
else:
    arc_poly(sk, [tuple(p) for p in pts])
prof = profile_of(sk)
inp = root.features.extrudeFeatures.createInput(
    prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm({height_mm}))
feat = root.features.extrudeFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
built = body.physicalProperties.volume * 1000
square = area * {height_mm}
_z_lo, _z_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
print(f"{{body.name}} volume {{built:.1f}} mm3 from a {{area:.1f}} mm2 outline "
      f"x {height_mm} mm, corner R{corner_r_mm}, "
      f"{{(bb.maxPoint.x - bb.minPoint.x) * 10:.1f}} x "
      f"{{(bb.maxPoint.y - bb.minPoint.y) * 10:.1f}} mm, "
      f"z {{_z_lo:.1f}}..{{_z_hi:.1f}} mm")
# AN EXTRUDE IS EXACT: area x height, to the last decimal. So this compares
# against the number rather than against zero, which is what separates "a body
# appeared" from "the body the outline describes appeared". A profile drawn at
# a tenth scale, a mirrored outline, a height in centimetres all build cleanly
# and report success, and all of them fail here.
if r:
    # Rounding only ever REMOVES material, so the exact figure is not
    # available — but "less than square, and actually less" is, and it is the
    # assertion that matters: extrude_rectangle's addFillet loop can come up
    # short and leave a part-rounded outline that reports success.
    if built >= square - 1e-9:
        raise ValueError(
            f"rounding to R{corner_r_mm} removed nothing: {{built:.1f}} mm3 "
            f"against the {{square:.1f}} mm3 of the square-cornered outline. "
            f"The corners did not take")
    if built < 0.5 * square:
        raise ValueError(
            f"rounding to R{corner_r_mm} took {{100 * (1 - built / square):.0f}}% "
            f"of the part with it ({{built:.1f}} of {{square:.1f}} mm3) — that "
            f"is a radius eating the shape, not softening it")
elif abs(built - square) > 0.01 * square:
    raise ValueError(
        f"the body came out {{built:.1f}} mm3 where the outline's own "
        f"{{area:.1f}} mm2 over {height_mm} mm is {{square:.1f}} mm3 "
        f"({{100 * built / square:.0f}}%). The profile is not the outline that "
        f"was asked for — check the coordinates and the height")
if abs(_z_lo - {base_z_mm}) > 0.05 or abs(_z_hi - ({base_z_mm} + {height_mm})) > 0.05:
    raise ValueError(
        f"{body_name} was asked to stand z {base_z_mm}.."
        f"{{{base_z_mm} + {height_mm}:.1f}} mm and landed z {{_z_lo:.1f}}.."
        f"{{_z_hi:.1f}} mm")
''',
    ),
    Action(
        id="revolve_outline",
        purpose="Revolve an arbitrary half-profile — any number of (radius, "
                "height) stations, straight or CURVED between them — into a "
                "solid of revolution.",
        planner_note="THE ACTION FOR A SILHOUETTE THAT IS BOTH STEPPED AND "
                     "CURVED, which is most real vessels and was until now "
                     "not expressible at all: `revolve_profile` is one "
                     "straight frustum and `revolve_curved_profile` is a "
                     "single curve from foot to rim, so a contour bottle — "
                     "heel, swelling belly, waist, shoulder, neck, lip — fell "
                     "between the two. State the stations as "
                     "`radius,height; radius,height; ...` in mm, from the "
                     "FOOT upward, with the height as the real height above "
                     "the table: the action puts them the right way up, which "
                     "is the sign convention that built a water bottle inside "
                     "out. Put a THIRD number on a station to CURVE the run "
                     "between it and the next one — that number is the bulge "
                     "in mm, how far the middle of the run stands off the "
                     "straight line joining the two, POSITIVE swelling "
                     "outward and NEGATIVE waisting in, the same word and the "
                     "same sign `revolve_curved_profile` uses. State "
                     "corner_r_mm instead to round every corner of the "
                     "silhouette by one radius — a heel that is not a sharp "
                     "ring, a shoulder that flows into the neck. Give the "
                     "foot a real radius: a profile taken to r=0 at the "
                     "bottom is a cone standing on its point.",
        expect="one new solid body standing on the lowest station and "
               "reaching the highest, whose volume is exactly the solid the "
               "stations describe",
        tags=("body", "vessel"),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("stations_mm", "points",
                 "the silhouette as `radius,height; radius,height; ...` in "
                 "mm, from the foot upward; a third number on a station is "
                 "the outward bulge of the run leaving it"),
            Slot("corner_r_mm", "coord",
                 "round every corner of the silhouette to this radius; omit "
                 "for sharp corners. Not usable together with per-station "
                 "bulges — state one or the other",
                 required=False, default=0.0),
        ),
        template='''\
import math
''' + REVOLVE_VOLUME_FN + '''\
stations = [tuple(p) for p in {stations_mm}]
corner_r = float({corner_r_mm})
prof = [(float(p[0]), float(p[1]), (float(p[2]) if len(p) > 2 else 0.0))
        for p in stations]
if corner_r < 0:
    raise ValueError(
        f"corner_r_mm {corner_r_mm} cannot be negative — a corner rounds "
        f"inward or not at all")
# ONE OR THE OTHER, the rule `extrude_outline` already sets. A corner radius is
# a tangent arc computed from the two STRAIGHT edges meeting at the corner, so
# there is no defined answer for a corner where one of those edges is itself an
# arc. Say which shape you meant.
if corner_r and any(_b for _r, _z, _b in prof):
    raise ValueError(
        f"corner_r_mm {corner_r_mm} rounds every corner of a straight-sided "
        f"silhouette, and these stations already carry bulges "
        f"({{[_b for _r, _z, _b in prof if _b]}}). State one or the other: "
        f"put the curve in as bulges if the runs differ, or drop the bulges "
        f"and round the corners")
for _i, (_r, _z, _b) in enumerate(prof):
    if _r < 0:
        raise ValueError(
            f"station {{_i}} has radius {{_r}} mm. A half-profile is measured "
            f"OUT from the axis, so every radius is zero or more — a negative "
            f"one is the profile written on the wrong side of the axis")
for _i in range(len(prof) - 1):
    if prof[_i + 1][1] < prof[_i][1] - 1e-9:
        raise ValueError(
            f"station {{_i + 1}} sits at height {{prof[_i + 1][1]}} mm, "
            f"BELOW station {{_i}} at {{prof[_i][1]}} mm. State the "
            f"silhouette from the foot upward; two stations at the same "
            f"height are a horizontal step and are fine")
# A BULGE IS SIGNED OUTWARD, and "outward" is only defined while the run is
# going somewhere in height. On a horizontal step the run is purely radial, its
# two sides are up and down rather than in and out, and a plan asking to curve
# one has almost certainly meant to round the corner instead.
for _i in range(len(prof) - 1):
    if prof[_i][2] and abs(prof[_i + 1][1] - prof[_i][1]) < 1e-9:
        raise ValueError(
            f"station {{_i}} bulges {{prof[_i][2]}} mm into a run that ends at "
            f"the same height {{prof[_i][1]}} mm. That step is a flat ring, so "
            f"there is no outward for the bulge to mean — round the corner "
            f"with corner_r_mm, or give the two stations different heights")
# The last station's bulge would belong to the run LEAVING it, and what leaves
# the last station is the return down the axis rather than any silhouette.
if prof[-1][2]:
    raise ValueError(
        f"the last station carries a bulge of {{prof[-1][2]}} mm, but nothing "
        f"leaves it — a bulge curves the run from its own station to the NEXT "
        f"one. Put it on the station below, or add the station it was meant "
        f"to curve towards")
if max(_r for _r, _z, _b in prof) <= 0:
    raise ValueError("every station is on the axis — there is nothing to turn")
z_lo = min(_z for _r, _z, _b in prof)
z_hi = max(_z for _r, _z, _b in prof)
if z_hi - z_lo <= 0:
    raise ValueError(
        f"every station is at height {{z_lo}} mm, so the profile is a flat "
        f"line and revolving it makes a disc with no thickness")
# ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a height above the table is a
# NEGATIVE sketch-Y. Getting this backwards hangs the body below the origin,
# which is invisible on a single untapered piece and destructive the moment a
# second one stacks on it — it is what built a water bottle with its neck at
# the bottom, and every measured check passed that part.
#
# THE MIRROR IS ALSO WHY THE BULGE PASSES THROUGH UNTOUCHED. arc_poly's bulge
# is signed to the LEFT of travel; travelling from a station to a higher one
# means travelling in -y here, whose left normal is +x — straight out from the
# axis. So "left of travel" and "outward" are the same direction for every run
# this action draws, and negating the bulge to "correct" for the mirror is what
# would put the curve on the wrong side.
loop = [(_r, -_z, _b) for _r, _z, _b in prof]
# Return down the axis. A station already ON the axis must not be repeated:
# poly() refuses a zero-length segment, correctly, and that would refuse a
# perfectly good profile whose top or bottom closes at r=0.
for _corner in ((0.0, -z_hi, 0.0), (0.0, -z_lo, 0.0)):
    if abs(loop[-1][0] - _corner[0]) > 1e-9 or abs(loop[-1][1] - _corner[1]) > 1e-9:
        loop.append(_corner)
if abs(loop[-1][0] - loop[0][0]) < 1e-9 and abs(loop[-1][1] - loop[0][1]) < 1e-9:
    loop.pop()
if corner_r:
    # PER CORNER, and every corner ON THE AXIS gets ZERO. A single radius
    # rounds the whole loop, and the two corners closing it are the return path
    # rather than any part of the silhouette: rounding them draws a shape the
    # plan never asked for, and at r=0 the arc crosses the axis outright and
    # revolves into a solid that passes through itself.
    radii = [corner_r if abs(_pt[0]) > 1e-9 else 0.0 for _pt in loop]
    if not any(radii):
        raise ValueError(
            f"corner_r_mm {corner_r_mm} has no corner to round — every "
            f"station sits on the axis")
    loop = round_loop([(_x, _y) for _x, _y, _b in loop], radii)
else:
    loop = [(_x, _y, _b) if _b else (_x, _y) for _x, _y, _b in loop]
# EXACT for both edge kinds — see REVOLVE_VOLUME_FN. Measured on the loop that
# is about to be DRAWN rather than on the stations, so a rounded corner is
# inside the number too and this stays an identity rather than becoming a band.
expected = _revolved_volume(loop)
if expected <= 0:
    raise ValueError(
        "the stations enclose no volume once revolved — check the radii")
_min_x, _edge = _loop_min_x(loop)
if _min_x < -1e-6:
    raise ValueError(
        f"the silhouette reaches {{_min_x:.2f}} mm on the run leaving point "
        f"{{_edge}} — that is PAST the axis it is revolved about, so the solid "
        f"would pass through itself. Every station is on or outside the axis, "
        f"so it is a bulge that swings across: reduce it, or widen the "
        f"stations it runs between")
sk = root.sketches.add(root.xZConstructionPlane)
arc_poly(sk, loop)
prof_region = profile_of(sk)
inp = root.features.revolveFeatures.createInput(
    prof_region, root.zConstructionAxis,
    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setAngleExtent(False, val_deg(360))
feat = root.features.revolveFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
built = body.physicalProperties.volume * 1000
_z0, _z1 = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
_curves = sum(1 for _pt in loop if len(_pt) > 2 and _pt[2])
print(f"{{body.name}} volume {{built:.1f}} mm3 of an expected "
      f"{{expected:.1f}} mm3 over {{len(prof)}} stations "
      f"({{_curves}} curved), z {{_z0:.1f}}..{{_z1:.1f}} mm")
if abs(built - expected) > 0.01 * expected:
    raise ValueError(
        f"the body came out {{built:.1f}} mm3 where the outline describes "
        f"{{expected:.1f}} mm3 ({{100 * built / expected:.0f}}%). The profile "
        f"that got revolved is not the one stated")
# CHECKED, not merely printed. A revolve is exact, so a piece that came back
# mirrored about z=0 or standing somewhere other than on its own lowest
# station has had its sketch-Y sign lost — the one mistake here that builds
# cleanly, reports success, and is invisible on a single piece.
if abs(_z0 - z_lo) > 0.05 or abs(_z1 - z_hi) > 0.05:
    raise ValueError(
        f"{body_name} was asked to stand z {{z_lo:.1f}}..{{z_hi:.1f}} mm and "
        f"landed z {{_z0:.1f}}..{{_z1:.1f}} mm. On xZ a height above the table "
        f"is a NEGATIVE sketch-Y")
''',
    ),
    Action(
        id="extrude_ellipse",
        purpose="Extrude an ellipse into an oval body — a pill-section grip, "
                "an oval base, a stadium boss.",
        planner_note="An oval is not a squashed circle you can get any other "
                     "way here: `extrude_rectangle` is square, "
                     "`extrude_polygon` is faceted, and a circle is one "
                     "diameter. Reach for this whenever a section is longer "
                     "one way than the other and still wants to be smooth — a "
                     "grip a hand closes around, an oval spout, a foot that "
                     "resists tipping along one axis. State BOTH diameters "
                     "across the whole shape, not the semi-axes.",
        expect="one new solid body of exactly pi/4 x major x minor x height",
        tags=("body",),
        slots=(
            Slot("body_name", "name", "name to give the new body"),
            Slot("center_x_mm", "coord", "centre of the ellipse, X"),
            Slot("center_y_mm", "coord", "centre of the ellipse, Y"),
            Slot("major_dia_mm", "mm", "the LONG diameter, corner to corner "
                                       "across the whole oval"),
            Slot("minor_dia_mm", "mm", "the SHORT diameter, likewise across "
                                       "the whole oval"),
            Slot("height_mm", "mm", "how far it is extruded, along Z"),
            Slot("rotate_deg", "deg",
                 "turn the long axis this far from +X", required=False,
                 default=0.0),
            Slot("base_z_mm", "coord",
                 "height the BOTTOM of the body sits at", required=False,
                 default=0.0),
        ),
        template='''\
import math
a = {major_dia_mm} / 2.0
b = {minor_dia_mm} / 2.0
if b > a:
    raise ValueError(
        f"minor_dia_mm {minor_dia_mm} is larger than major_dia_mm "
        f"{major_dia_mm}. The MAJOR one is the long diameter — swap them "
        f"rather than turning the oval, or the rotate_deg you state will be "
        f"measured from the wrong axis")
if {base_z_mm}:
    _pin = root.constructionPlanes.createInput()
    _pin.setByOffset(root.xYConstructionPlane, val_mm({base_z_mm}))
    sk = root.sketches.add(root.constructionPlanes.add(_pin))
else:
    sk = root.sketches.add(root.xYConstructionPlane)
t = math.radians({rotate_deg})
cx, cy = {center_x_mm}, {center_y_mm}
# add(centre, a point at the END of the major axis, a point ON the curve).
# The third point is what sets the minor axis, so it is put a full `b` out
# along the perpendicular — half of the SHORT diameter, not half the long one.
sk.sketchCurves.sketchEllipses.add(
    p3d(cx, cy),
    p3d(cx + a * math.cos(t), cy + a * math.sin(t)),
    p3d(cx - b * math.sin(t), cy + b * math.cos(t)))
prof = profile_of(sk)
inp = root.features.extrudeFeatures.createInput(
    prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm({height_mm}))
feat = root.features.extrudeFeatures.add(inp)
body = feat.bodies.item(0)
body.name = {body_name}
bb = body.boundingBox
built = body.physicalProperties.volume * 1000
expected = math.pi / 4.0 * {major_dia_mm} * {minor_dia_mm} * {height_mm}
_z_lo, _z_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
print(f"{{body.name}} volume {{built:.1f}} mm3 of an expected "
      f"{{expected:.1f}} mm3, Ø{major_dia_mm} x Ø{minor_dia_mm} turned "
      f"{rotate_deg} deg, z {{_z_lo:.1f}}..{{_z_hi:.1f}} mm")
# AN ELLIPSE HAS THREE DEFINING POINTS AND ONLY ONE ORDER OF THEM IS RIGHT.
# Passing the minor point at the major's distance builds a CIRCLE, which is a
# clean body with a sensible bounding box that every downstream check passes —
# and pi/4 x major x minor is what tells the two apart.
if abs(built - expected) > 0.01 * expected:
    raise ValueError(
        f"the body came out {{built:.1f}} mm3 where an "
        f"Ø{major_dia_mm} x Ø{minor_dia_mm} ellipse {height_mm} mm tall is "
        f"{{expected:.1f}} mm3 ({{100 * built / expected:.0f}}%) — the section "
        f"that got extruded is not the oval that was asked for")
if abs(_z_lo - {base_z_mm}) > 0.05 or abs(_z_hi - ({base_z_mm} + {height_mm})) > 0.05:
    raise ValueError(
        f"{body_name} was asked to stand z {base_z_mm}.."
        f"{{{base_z_mm} + {height_mm}:.1f}} mm and landed z {{_z_lo:.1f}}.."
        f"{{_z_hi:.1f}} mm")
''',
    ),
    Action(
        id="face_pocket",
        purpose="Cut a pocket, or a window THROUGH a wall, into a picked "
                "FACE of a body — a side, an end, the underside, the top.",
        planner_note="Every other cut in this catalog is sketched on a plane "
                     "square to Z and driven down; this one cuts the SIDE of "
                     "a part: a cable exit, a switch cut-out, a pocket "
                     "underneath. Say which face by "
                     "which way it LOOKS — top (+Z), bottom (-Z), front (-Y), "
                     "back (+Y), left (-X), right (+X) — and give the pocket's centre in ordinary world "
                     "coordinates; the action finds the face, converts the "
                     "point onto it and cuts INWARD. State a round shape for "
                     "anything a cable or a fastener passes into. A POCKET "
                     "IS BLIND unless the step says THROUGH: a depth as deep "
                     "as the part is thick is refused. A WINDOW THROUGH A "
                     "WALL — a port cut-out, a header slot, a vent, an "
                     "opening in a shelled box — is this action with "
                     "`through` and a depth of that ONE wall's thickness; it "
                     "is the only action that opens a side wall.",
        expect="the body loses about the pocket's own volume and is still ONE "
               "body; a blind pocket adds no hole through it and a through "
               "one adds exactly one",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to cut into"),
            Slot("face", "enum",
                 "which face, by the direction it looks in",
                 choices=("top", "bottom", "front", "back", "left", "right"),
                 kernel_optional=True),
            Slot("center_x_mm", "coord", "centre of the pocket, world X"),
            Slot("center_y_mm", "coord", "centre of the pocket, world Y"),
            Slot("center_z_mm", "coord", "centre of the pocket, world Z"),
            Slot("length_mm", "mm",
                 "size across the face's FIRST axis — and for a round pocket, "
                 "the DIAMETER"),
            Slot("depth_mm", "mm", "how far it cuts INTO the body"),
            Slot("shape", "enum",
                 "rect: a rectangle, and width_mm is required. round: a "
                 "circle of length_mm across, and width_mm must be left out",
                 choices=("rect", "round"), required=False, default="rect"),
            Slot("width_mm", "mm",
                 "size across the face's SECOND axis. Required for a rect "
                 "pocket, and must be omitted for a round one",
                 required=False, default=None),
            Slot("corner_r_mm", "coord",
                 "round the rectangle's four corners by this much, drawn into "
                 "the profile", required=False, default=0.0),
            Slot("through", "enum",
                 "yes: a window through the wall behind this face, and "
                 "depth_mm is that wall's thickness. no: a blind pocket",
                 choices=("yes", "no"), required=False, default="no"),
            Slot("on_face", "selector",
                 "instead of face: the ONE flat face to cut into, picked by "
                 "what it is, e.g. faces(normal=\"+x\", nearest=(30, 0, 5)). "
                 "It must look along x, y or z",
                 required=False, default=None, kernel_only=True),
        ),
        template='''\
import math
''' + GENUS_FN + '''\
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}. A body "
        f"already moved into a component cannot be reached from here")
shape = {shape}
_through = {through} == "yes"
_w = {width_mm}
if shape == "rect" and not _w:
    raise ValueError(
        "a rect pocket needs width_mm as well as length_mm — those are its "
        "two sides. For a single diameter, state shape='round'")
if shape == "round" and _w:
    raise ValueError(
        f"a round pocket is one diameter, and length_mm already carries it "
        f"({length_mm} mm). Drop width_mm, or state shape='rect'")
if shape == "round" and {corner_r_mm}:
    raise ValueError("a round pocket has no corners to round")
# THE FACE IS CHOSEN BY WHICH WAY IT LOOKS, never by an extreme coordinate
# alone: a revolved body's side is a CYLINDER whose bounding box ties with the
# cap's, and `max(body.faces, key=maxPoint.z)` returns whichever Fusion
# happened to order first — the tie that shelled thirteen mugs down their side
# and reported success every time.
_dirs = {{"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0),
          "front": (0.0, -1.0, 0.0), "back": (0.0, 1.0, 0.0),
          "left": (-1.0, 0.0, 0.0), "right": (1.0, 0.0, 0.0)}}
_axes = {{"top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
          "bottom": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
          "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
          "back": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
          "left": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
          "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0))}}
nx, ny, nz = _dirs[{face}]


def _looks(f):
    # The face's OUTWARD normal: a plane's own normal, flipped where the face's
    # parameterisation is reversed — an extrude's bottom face lies on its
    # sketch plane and reports +Z. See shell_body; the add-in already does this.
    n = f.geometry.normal
    s = -1.0 if getattr(f, "isParamReversed", False) else 1.0
    return (s * n.x, s * n.y, s * n.z)


flat = [f for f in body.faces
        if isinstance(f.geometry, adsk.core.Plane)
        and (_looks(f)[0] * nx + _looks(f)[1] * ny + _looks(f)[2] * nz) > 0.9]
# A filter can come back EMPTY where min/max cannot, and answering that by
# falling back to the unfiltered pick is how the wrong face gets chosen with
# no error at all.
if not flat:
    raise ValueError(
        f"{body_name} has no flat {face} face to cut into. A round side is a "
        f"cylinder, not a plane, so it cannot carry a sketch this way — flatten "
        f"it first, or cut from a face that is flat")
# The OUTERMOST of them, along the direction it looks in. A planar face has
# zero extent along its own normal, and all six directions here are world
# axes, so its min, max and centre agree on that axis — this is written as the
# centre because that stays true if a face at an angle is ever allowed, not
# because any case here can tell the three apart.
face_obj = max(flat, key=lambda f: (
    (f.boundingBox.minPoint.x + f.boundingBox.maxPoint.x) / 2.0 * nx
    + (f.boundingBox.minPoint.y + f.boundingBox.maxPoint.y) / 2.0 * ny
    + (f.boundingBox.minPoint.z + f.boundingBox.maxPoint.z) / 2.0 * nz))
before = body.physicalProperties.volume * 1000
genus_before = _genus_of(body)
bodies_before = root.bRepBodies.count
sk = root.sketches.add(face_obj)
# FUSION AUTO-PROJECTS THE FACE'S OWN BOUNDARY into a sketch created on a
# face — four reference curves on a rectangular face, measured live on
# 2704.1.53 — so the sketch already closes into ONE profile before the pocket
# is drawn, and drawing the pocket inside it makes TWO: the pocket, and the
# ring of face left around it. profile_of() then refuses to guess, which is
# right, and made this action unusable on every face of every body until it
# was executed. The sketch is brand new, so anything already in it is Fusion's
# and none of it is the pocket.
for _stale in list(sk.sketchCurves):
    try:
        _stale.deleteMe()
    except Exception:
        pass
if sk.sketchCurves.count:
    raise ValueError(
        f"the sketch on the {face} face came with "
        f"{{sk.sketchCurves.count}} projected edge(s) of the face itself that "
        f"could not be removed, so the pocket's own outline cannot be told "
        f"from the face's. Cut this one from above with cut_pocket instead")

def _on_face(x, y, z):
    q = sk.modelToSketchSpace(p3d(x, y, z))
    return (q.x * 10.0, q.y * 10.0)

cx, cy, cz = {center_x_mm}, {center_y_mm}, {center_z_mm}
if shape == "round":
    sk.sketchCurves.sketchCircles.addByCenterRadius(
        sk.modelToSketchSpace(p3d(cx, cy, cz)), mm({length_mm} / 2.0))
    area = math.pi / 4.0 * {length_mm} * {length_mm}
else:
    (ux, uy, uz), (vx, vy, vz) = _axes[{face}]
    ha, hb = {length_mm} / 2.0, _w / 2.0
    corners = [_on_face(cx + ux * sa * ha + vx * sb * hb,
                        cy + uy * sa * ha + vy * sb * hb,
                        cz + uz * sa * ha + vz * sb * hb)
               for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    if {corner_r_mm}:
        round_poly(sk, corners, {corner_r_mm})
    else:
        poly(sk, corners)
    area = {length_mm} * _w
prof = profile_of(sk)
# WHICH WAY IS INTO THE BODY IS MEASURED, NOT ASSUMED. The sketch sits on the
# face and Fusion chooses its own axes there; the sign of the extrude is
# whatever the sketch makes of a world point one depth BELOW the surface. A
# guessed sign cuts outward into air, which removes nothing and reports
# success.
_near = sk.modelToSketchSpace(p3d(cx, cy, cz))
_into = sk.modelToSketchSpace(p3d(cx - nx * {depth_mm}, cy - ny * {depth_mm},
                                  cz - nz * {depth_mm}))
_reach = (_into.z - _near.z) * 10.0
if abs(abs(_reach) - {depth_mm}) > 0.05:
    raise ValueError(
        f"the {face} face is not square to the direction it looks in — a "
        f"{depth_mm} mm cut into it measures {{_reach:.2f}} mm along the "
        f"sketch. This action cuts perpendicular to a flat face")


# A POCKET CUT FROM A SURFACE CANNOT LEAVE A SEALED VOID. Probed live on
# 2704.1.53: with the face picked by its raw plane normal, the self-test's
# 'bottom' pocket on a block chose the front pocket's LOWER wall — a face
# looking up, whose raw normal reads down — and cut a 60 x 30 cavity sealed
# inside the part. It reported 99% of the volume, holes 0 -> 0 and one body,
# and the real underside kept its full area. A void is an inner SHELL, and
# that count is the one thing that tells the two apart. Unreadable -> skipped.
def _shells(b):
    try:
        return b.shells.count
    except Exception:
        return None


def _pocket_miss():
    # WHY A POCKET REMOVED NOTHING, AND WHERE IT COULD GO. "Not on the face,
    # or off the edge of it" sent 20261008_181909's builder round eight times
    # changing Z, for four M3 holes over the cavity of a box whose top was a
    # 1.7 mm rim. This says what is under the point, where the nearest
    # material of that face is and how wide it runs, and either a centre that
    # fits or that none can. The kernel's `ops._pocket_miss` is the same
    # measurement, executed in the suite; every call here is guarded, so a
    # member this Fusion lacks degrades to the plain sentence.
    plain = (f"the pocket removed nothing: ({center_x_mm}, {center_y_mm}, "
             f"{center_z_mm}) is not on the {face} face of {body_name}, or it "
             f"is off the edge of it")
    try:
        # ON counts as material: the last step of a walk across a rim lands
        # on its far wall, and reading that as air reported a 1.7 mm rim as
        # 1.65 (measured live).
        _pc = adsk.fusion.PointContainment
        solid_codes = (_pc.PointInsidePointContainment,
                       _pc.PointOnPointContainment)
        bb = face_obj.boundingBox
        level = ((bb.minPoint.x + bb.maxPoint.x) * nx
                 + (bb.minPoint.y + bb.maxPoint.y) * ny
                 + (bb.minPoint.z + bb.maxPoint.z) * nz) * 5.0
        off = cx * nx + cy * ny + cz * nz - level
        px, py, pz = cx - nx * off, cy - ny * off, cz - nz * off

        def solid_at(x, y, z):
            return body.pointContainment(
                p3d(x - nx * 0.1, y - ny * 0.1, z - nz * 0.1)) in solid_codes

        where = f"({{px:.2f}}, {{py:.2f}}, {{pz:.2f}})"
        if solid_at(px, py, pz):
            return (f"the pocket removed nothing, though {{where}} has "
                    f"material under it — the {face} face picked is not the "
                    f"one at that point")
        # THE NEAREST POINT IS ON THE FACE'S BOUNDARY, and is found there.
        # measureMinimumDistance was the obvious call and is wrong here: probed
        # live on this exact case it measured to the face's unbounded PLANE and
        # answered 0 mm from a point over the cavity. A point off a flat face
        # is nearest to one of its edges, so each edge is measured itself —
        # exactly for a straight one, by sampling for a curve.
        best = None
        for _e in face_obj.edges:
            try:
                _g = _e.geometry
                if isinstance(_g, adsk.core.Line3D):
                    _a = _e.startVertex.geometry
                    _b = _e.endVertex.geometry
                    ax, ay, az = _a.x * 10.0, _a.y * 10.0, _a.z * 10.0
                    bx, by, bz = _b.x * 10.0, _b.y * 10.0, _b.z * 10.0
                    ex, ey, ez = bx - ax, by - ay, bz - az
                    _l2 = ex * ex + ey * ey + ez * ez
                    _t = 0.0 if _l2 <= 0 else max(0.0, min(1.0, (
                        (px - ax) * ex + (py - ay) * ey + (pz - az) * ez) / _l2))
                    cands = [(ax + ex * _t, ay + ey * _t, az + ez * _t)]
                else:
                    _ev = _e.evaluator
                    _ok, _t0, _t1 = _ev.getParameterExtents()
                    cands = []
                    for _i in range(129):
                        _ok, _q = _ev.getPointAtParameter(
                            _t0 + (_t1 - _t0) * _i / 128.0)
                        if _ok:
                            cands.append((_q.x * 10.0, _q.y * 10.0, _q.z * 10.0))
            except Exception:
                continue
            for c in cands:
                d2 = (c[0] - px) ** 2 + (c[1] - py) ** 2 + (c[2] - pz) ** 2
                if best is None or d2 < best[0]:
                    best = (d2, c)
        if best is None:
            return plain
        mx, my, mz = best[1]
        dx, dy, dz = mx - px, my - py, mz - pz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist < 1e-6:
            return plain
        dx, dy, dz = dx / dist, dy / dist, dz / dist
        run = 0.0
        while run < 500.0 and solid_at(mx + dx * (run + 0.05),
                                       my + dy * (run + 0.05),
                                       mz + dz * (run + 0.05)):
            run += 0.05
        (ux, uy, uz), (vx, vy, vz) = _axes[{face}]
        hu = {length_mm} / 2.0
        hv = hu if shape == "round" else _w / 2.0
        du = abs(dx * ux + dy * uy + dz * uz)
        dv = abs(dx * vx + dy * vy + dz * vz)
        along, across = du * hu + dv * hv, du * hv + dv * hu
        sx, sy, sz = dy * nz - dz * ny, dz * nx - dx * nz, dx * ny - dy * nx
        size = (f"Ø{{{length_mm}:g}}" if shape == "round"
                else f"{{{length_mm}:g}} x {{_w:g}}")
        head = (f"the pocket removed nothing: there is no material under "
                f"{{where}} (it is over an opening or off the part). The "
                f"nearest {face} face is {{dist:.2f}} mm away at ({{mx:.2f}}, "
                f"{{my:.2f}}, {{mz:.2f}}) and runs {{run:.2f}} mm wide there")
        fx, fy, fz = mx + dx * run / 2.0, my + dy * run / 2.0, mz + dz * run / 2.0
        if run >= 2.0 * along and all(
                solid_at(fx + sx * k * across, fy + sy * k * across,
                         fz + sz * k * across) for k in (-1.0, 1.0)):
            return (f"{{head}}; a {{size}} opening fits centred at "
                    f"({{fx:.2f}}, {{fy:.2f}}, {{fz:.2f}})")
        return (f"{{head}}, narrower than a {{size}} opening — no position on "
                f"that face can take it. This needs a plan change (a boss or "
                f"a thicker wall to cut into, or a smaller opening); "
                f"resending cannot work")
    except Exception:
        return plain


shells_before = _shells(body)
inp = root.features.extrudeFeatures.createInput(
    prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
inp.setDistanceExtent(False, val_mm(_reach))
# SCOPED TO THIS BODY. An unscoped cut consumes every body it passes through,
# which is harmless while a design is one evolving solid and destructive the
# moment it is an assembly.
inp.participantBodies = [body]
root.features.extrudeFeatures.add(inp)
after = body.physicalProperties.volume * 1000
removed = before - after
expected = area * {depth_mm}
print(f"{face} pocket in {body_name}: removed {{removed:.1f}} mm3 of an "
      f"expected {{expected:.1f}} mm3 ({{100.0 * removed / expected:.0f}}%), "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3")
if removed <= 0:
    raise ValueError(_pocket_miss())
genus_after = _genus_of(body)
shells_after = _shells(body)
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
_counted = isinstance(genus_before, int) and isinstance(genus_after, int)
# A WINDOW IS ONE NEW PASSAGE. Breaking into a sealed cavity merges two shells
# instead of adding a handle, so that counts as the passage as well.
_merged = (max(0, shells_before - shells_after)
           if isinstance(shells_before, int) and isinstance(shells_after, int)
           else 0)
_opened = (genus_after - genus_before) + _merged if _counted else None
if _through and _counted and _opened < 1:
    raise ValueError(
        f"the opening was meant to go THROUGH {body_name} and it opened no "
        f"passage ({{genus_before}} -> {{genus_after}}): depth_mm {depth_mm} "
        f"stops inside the material. Make depth_mm at least the wall's "
        f"thickness there")
if _through and _counted and _opened > 1:
    raise ValueError(
        f"the opening went through {{_opened}} walls of {body_name}, not one: "
        f"depth_mm {depth_mm} carries it across the cavity and out of the far "
        f"side. Make depth_mm the thickness of the one wall")
if not _through and _counted and genus_after > genus_before:
    raise ValueError(
        f"the pocket opened {{genus_after - genus_before}} new hole(s) through "
        f"{body_name} ({{genus_before}} -> {{genus_after}}) — it came out of "
        f"the far side. A pocket is blind unless it is sent with through "
        f"'yes', and resending this cannot succeed: if the opening is MEANT "
        f"to go through the wall (a port, a slot, a window), send the same "
        f"call with through 'yes'; otherwise reduce depth_mm below the part's "
        f"thickness")
if root.bRepBodies.count != bodies_before:
    raise ValueError(
        f"the body count went {{bodies_before}} -> {{root.bRepBodies.count}}: "
        f"the cut severed {body_name} into pieces. The pocket is deeper than "
        f"the material behind it")
# WHERE THE POCKET STANDS says whether it hangs off the face; how much it
# removed does not. A counterbore over a hole removes only the RING the hole
# left (a 3.5 mm pocket over a 2.8 mm hole is 36% of the cylinder it
# describes), and testing the volume alone refused that correct pocket and the
# rest of its batch (20261008_144235). So the shortfall counts only when the
# pocket's outline is NOT inside the picked face's extent. The face's bounding
# box is a superset of its outline, so on a face that is not a plain
# rectangle this can miss a pocket off a concave corner but can never refuse a
# good one. Unreadable -> treated as off the face, which keeps the old test.
_on_face = False
try:
    (_ux, _uy, _uz), (_vx, _vy, _vz) = _axes[{face}]
    _iu = max(range(3), key=lambda i: abs((_ux, _uy, _uz)[i]))
    _iv = max(range(3), key=lambda i: abs((_vx, _vy, _vz)[i]))
    _bb = face_obj.boundingBox
    _lo = (_bb.minPoint.x * 10.0, _bb.minPoint.y * 10.0, _bb.minPoint.z * 10.0)
    _hi = (_bb.maxPoint.x * 10.0, _bb.maxPoint.y * 10.0, _bb.maxPoint.z * 10.0)
    _ha = {length_mm} / 2.0
    _hb = _ha if shape == "round" else _w / 2.0
    _c = (cx, cy, cz)
    _on_face = (_c[_iu] - _ha >= _lo[_iu] - 0.05
                and _c[_iu] + _ha <= _hi[_iu] + 0.05
                and _c[_iv] - _hb >= _lo[_iv] - 0.05
                and _c[_iv] + _hb <= _hi[_iv] + 0.05)
except Exception:
    _on_face = False
if not _through and removed < 0.6 * expected and _on_face:
    print(f"the pocket lies wholly on the {face} face; the rest of the "
          f"cylinder or box it describes was already empty (a hole or pocket "
          f"cut earlier)")
if not _through and removed < 0.6 * expected and not _on_face:
    raise ValueError(
        f"the pocket removed only {{removed:.1f}} mm3 of the {{expected:.1f}} "
        f"it describes, so most of it is cutting air — it hangs off the edge "
        f"of the {face} face. Shrink it or move it onto solid material")
if (isinstance(shells_before, int) and isinstance(shells_after, int)
        and shells_after > shells_before):
    raise ValueError(
        f"the pocket left a SEALED void inside {body_name} (shells "
        f"{{shells_before}} -> {{shells_after}}): it was cut from a face inside "
        f"the material, not from the {face} surface, so the part measures as "
        f"cut and nothing shows on the outside. Check which face looks {face} "
        f"at ({center_x_mm}, {center_y_mm}, {center_z_mm})")
''',
    ),
    Action(
        id="emboss_text",
        purpose="Engrave a label into a face, or raise it proud of one.",
        planner_note="A size, a capacity, a part number, a name, an arrow, a "
                     "unit mark: a real object usually carries one and nothing "
                     "here could put one on. State the words, where the "
                     "surface is, how tall the letters stand and how deep the "
                     "cut goes. Engraved is the safe choice on a printed part "
                     "— raised letters that thin need support — and 0.4-0.6 mm "
                     "of depth is enough to read.",
        expect="the volume moves the way the mode says: down for engrave, up "
               "for raise",
        tags=("finish",),
        slots=(
            Slot("body_name", "name", "the body carrying the label"),
            Slot("text", "text", "the words themselves"),
            Slot("center_x_mm", "coord", "middle of the label, X"),
            Slot("center_y_mm", "coord", "middle of the label, Y"),
            Slot("base_z_mm", "coord",
                 "the height of the surface it goes on — the body's top face"),
            Slot("cap_height_mm", "mm", "how tall the letters are"),
            Slot("depth_mm", "mm", "how far it is cut in, or stands proud"),
            Slot("mode", "enum", "engrave cuts in; raise stands proud",
                 choices=("engrave", "raise"), required=False,
                 default="engrave"),
        ),
        template='''\
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}")
# BOUND TO A NAME, NEVER SPLICED INTO A MESSAGE. This is the first slot kind
# whose value may legally contain a quote, and repr("it's 350 ml") is
# DOUBLE-quoted — which terminates any double-quoted f-string it is dropped
# into, turning a label with an apostrophe into a SyntaxError before Fusion
# sees the script. Every message below reads the variable instead.
label = {text}
before = body.physicalProperties.volume * 1000
_pin = root.constructionPlanes.createInput()
_pin.setByOffset(root.xYConstructionPlane, val_mm({base_z_mm}))
sk = root.sketches.add(root.constructionPlanes.add(_pin))
texts = sk.sketchTexts
_make = getattr(texts, "createInput2", None) or getattr(texts, "createInput", None)
if _make is None:
    raise ValueError(
        "this Fusion's SketchTexts has neither createInput2 nor createInput, "
        "so text cannot be sketched from a script here. Build the label as "
        "geometry instead, or leave it off")
tin = _make(label, mm({cap_height_mm}))
# The label is placed by the BOX it is set in, and centred in that box, so the
# stated centre is the centre of the words rather than a corner they grow away
# from. A generous box: a proportional face is wider than cap height x letters.
_half_w = max(mm({cap_height_mm}),
               mm({cap_height_mm} * 0.75 * len(label)))
_half_h = mm({cap_height_mm})
_h_align = getattr(getattr(adsk.core, "HorizontalAlignments", None),
                   "CenterHorizontalAlignment", None)
_v_align = getattr(getattr(adsk.core, "VerticalAlignments", None),
                   "MiddleVerticalAlignment", None)
if _h_align is None or _v_align is None:
    raise ValueError(
        "this Fusion does not expose the text alignment enums this action "
        "needs. Leave the label off rather than placing it by guesswork")
tin.setAsMultiLine(
    p3d({center_x_mm} - _half_w * 10.0, {center_y_mm} - _half_h * 10.0),
    p3d({center_x_mm} + _half_w * 10.0, {center_y_mm} + _half_h * 10.0),
    # characterSpacing is Fusion's INTERNAL CENTIMETRES, like every other raw
    # length slot in this API — mm(0.0) is still 0 either way, but a bare
    # literal here is the same class of mistake as addFillet's radius, and
    # the preflight is right to refuse it on shape alone.
    _h_align, _v_align, mm(0.0))
text_obj = texts.add(tin)
# A SKETCH TEXT MAKES NO PROFILES AT ALL, and this action was written expecting
# one region per closed letter loop. Measured on 2704.1.53: after texts.add the
# sketch reports profiles=0 and four curves — the boundary box of the multi-line
# placement, not the letters. So collecting sk.profiles came back empty on every
# label ever passed, and the action raised "produced no profile to build from"
# on a string that renders perfectly well. The SketchText object ITSELF is what
# the extrude takes, and it is what carries the letters.
if text_obj is None:
    raise ValueError(
        f"this Fusion did not create a sketch text for {{label!r}}. Leave the "
        f"label off rather than building the part without it silently")
up = 1.0 if {mode} == "raise" else -1.0
op = (adsk.fusion.FeatureOperations.JoinFeatureOperation if {mode} == "raise"
      else adsk.fusion.FeatureOperations.CutFeatureOperation)
inp = root.features.extrudeFeatures.createInput(text_obj, op)
inp.setDistanceExtent(False, val_mm({depth_mm} * up))
inp.participantBodies = [body]
root.features.extrudeFeatures.add(inp)
after = body.physicalProperties.volume * 1000
print(f"{mode}d {{label!r}} on {body_name} at {cap_height_mm} mm cap, "
      f"volume {{before:.1f}} -> {{after:.1f}} mm3")
# THE DIRECTION IS THE WHOLE FAILURE. A label extruded the wrong way cuts
# nothing and joins nothing — the feature builds, the step reports success,
# and the part comes out blank.
if {mode} == "engrave" and after >= before:
    raise ValueError(
        f"engraving {{label!r}} removed no material ({{before:.1f}} -> "
        f"{{after:.1f}} mm3). base_z_mm {base_z_mm} is not the surface the "
        f"letters sit on, or they land off the edge of {body_name}")
if {mode} == "raise" and after <= before:
    raise ValueError(
        f"raising {{label!r}} added no material ({{before:.1f}} -> {{after:.1f}} "
        f"mm3). base_z_mm {base_z_mm} is not the surface the letters sit on, "
        f"or they land off the edge of {body_name}")
''',
    ),
    Action(
        id="pattern_circular",
        purpose="Repeat a body N times about an axis — spokes, lugs, feet, "
                "bolt holes on a circle.",
        planner_note="The catalog's only repetition was RECTANGULAR, so "
                     "anything arranged around a centre — three feet under a "
                     "bowl, six lugs round a cap, a bolt circle, the spokes "
                     "of a handwheel — had to be placed one at a time. State "
                     "how many copies IN TOTAL (the original counts as one) "
                     "and which axis they turn about. Leave the angle at 360 "
                     "for an even ring; a smaller one fans them across part "
                     "of a turn.",
        expect="the design gains exactly count-1 new bodies, and each is the "
               "same size as the original",
        tags=("pattern",),
        slots=(
            Slot("body_name", "name", "the body to repeat"),
            Slot("count", "num",
                 "how many there are AFTERWARDS, counting the original"),
            Slot("axis", "enum", "the axis they turn about",
                 choices=("x", "y", "z"), required=False, default="z"),
            Slot("angle_deg", "deg",
                 "the total angle the copies are spread over",
                 required=False, default=360.0),
        ),
        template='''\
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}")
count = int({count})
if count < 2:
    raise ValueError(
        f"count {count} makes no copies — a pattern of one is the body you "
        f"already have. State how many there are AFTERWARDS")
if not 0 < {angle_deg} <= 360:
    raise ValueError(
        f"angle_deg {angle_deg} must be over 0 and at most 360")
before_volume = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
entities = adsk.core.ObjectCollection.create()
entities.add(body)
axis = {{"x": root.xConstructionAxis, "y": root.yConstructionAxis,
         "z": root.zConstructionAxis}}[{axis}]
feats = root.features.circularPatternFeatures
inp = feats.createInput(entities, axis)
# createByReal is CORRECT here and nowhere else in this catalog: a quantity is
# a unitless count, not a length. val_mm(6) would be six millimetres of
# copies, which is not a number of anything.
inp.quantity = adsk.core.ValueInput.createByReal(count)
inp.totalAngle = val_deg({angle_deg})
inp.isSymmetric = False
feats.add(inp)
made = root.bRepBodies.count - bodies_before
print(f"patterned {body_name} into {count} about {axis} over {angle_deg} deg: "
      f"bodies {{bodies_before}} -> {{root.bRepBodies.count}}")
# THE EXACT COUNT, never `more than before`. This installation's
# RECTANGULAR pattern returns 6 elements for a 2x1 request — reproduced with
# no project code in the way, every input property reading back exactly as
# asked — and the weaker guard reads 6 as a success. Whatever Fusion does
# here, the step must not report a ring of six as the ring of three that was
# planned.
if made != count - 1:
    raise ValueError(
        f"asked for {count} copies of {body_name} and the body count moved by "
        f"{{made}}, where {count} - 1 = {{count - 1}} was expected. Do NOT "
        f"compensate by asking for a different number: copy the body by hand "
        f"instead, with copyToComponent() and a moveFeatures rotation, so the "
        f"count is one this script controls")
''',
    ),
    Action(
        id="perforate_surface",
        purpose="Drill a ring — or a field of rings — of holes through a "
                "CURVED surface, along the surface's own normal.",
        planner_note="The vents in a shaker top, the holes in a colander, a "
                     "speaker grille, the rose of a watering can, a drain "
                     "field in a bowl. `hole` and `face_pocket` both need a "
                     "FLAT face to sketch on, so the round side of anything "
                     "revolved could not be pierced at all. State the band of "
                     "the surface the holes sit in — its two heights and the "
                     "body's outer diameter at each — how many holes go round "
                     "the turn, how many rings of them, and how far each one "
                     "runs in. On a hollow part say `through` so the harness "
                     "checks every hole actually broke into the inside; a "
                     "blind dimple is `through=no`.",
        expect="the body count is unchanged, the volume drops, and for a "
               "through field the number of holes through the part rises by "
               "exactly the number of holes drilled",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to pierce"),
            Slot("hole_dia_mm", "mm", "diameter of each hole"),
            Slot("count", "num",
                 "how many holes in each ring, evenly spaced around the full "
                 "turn. 1 drills a single hole"),
            # `coord`, never `mm`, for `groove`'s reason: a band that starts
            # at the foot has from_z_mm = 0, and `mm` refuses anything <= 0.
            Slot("from_z_mm", "coord", "height the band of holes starts at"),
            Slot("to_z_mm", "coord", "height the band of holes ends at"),
            # BOTH, ALWAYS, and unlike `flute_band` there is no one-diameter
            # shorthand: the two of them are what state the SLOPE, and the
            # slope is the direction each hole is drilled in. A single
            # diameter would silently mean "vertical wall" on a dome.
            Slot("surface_dia_bottom_mm", "mm",
                 "the body's outer diameter at from_z_mm"),
            Slot("surface_dia_top_mm", "mm",
                 "the body's outer diameter at to_z_mm — equal to the bottom "
                 "one for a straight side, smaller for a dome or a shoulder"),
            Slot("depth_mm", "mm",
                 "how far each hole runs INTO the material, measured from the "
                 "surface. For a through hole state a little more than the "
                 "wall thickness"),
            Slot("rings", "num",
                 "how many rings of holes up the band, spaced evenly inside "
                 "it", required=False, default=1),
            Slot("through", "enum",
                 "yes: every hole must break into the inside, and the harness "
                 "checks it. no: a blind dimple that must NOT break through",
                 choices=("yes", "no"), required=False, default="yes"),
        ),
        template='''\
import math
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}. A body "
        f"already moved into a component cannot be reached from here")
''' + GENUS_FN + '''\
n, rings = int({count}), int({rings})
through = {through} == "yes"
if n < 1 or n > 64:
    raise ValueError(
        f"a ring is 1 to 64 holes; {{n}} was asked for. Each hole is its own "
        f"solid and its own solve, so a plan asking for hundreds spends the "
        f"build's remaining clock inside one script")
if rings < 1 or rings > 12:
    raise ValueError(f"rings is 1 to 12; {{rings}} was asked for")
holes = n * rings
if holes > 128:
    raise ValueError(
        f"{{n}} holes x {{rings}} rings is {{holes}} separate solids to build, "
        f"pattern and subtract. 128 is the ceiling — ask for a coarser field, "
        f"or perforate one band at a time")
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
        f"{body_name}, which runs z {{body_lo:.1f}}..{{body_hi:.1f}} mm — "
        f"every hole would be drilled in mid-air and report success")
r_widest = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
               abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
r_lo, r_hi = {surface_dia_bottom_mm} / 2.0, {surface_dia_top_mm} / 2.0
for _which, _r in (("surface_dia_bottom_mm", r_lo),
                   ("surface_dia_top_mm", r_hi)):
    if _r > r_widest + 0.05:
        raise ValueError(
            f"you gave {body_name} Ø{{2 * _r:.1f}} at {{_which}} where it is "
            f"never wider than Ø{{2 * r_widest:.1f}} — read the diameter off "
            f"the state at the height the holes actually land")
# THE HOLE IS DRILLED ALONG THE SURFACE NORMAL, and the normal is derived from
# the two diameters rather than guessed. Over the band the silhouette runs
# (dr, dz) in the meridian plane, so the OUTWARD normal is (dz, -dr) normalised
# — radial on a straight side, tilted down on a surface that flares upward,
# tilted up on a dome or a shoulder that narrows. A radial hole drilled into a
# dome enters at a slant, breaks out as an oval and can miss the wall
# altogether where the surface is steep.
dr, dz = r_hi - r_lo, hi_mm - lo_mm
slant = math.hypot(dr, dz)
nr, nz = dz / slant, -dr / slant
# Far enough outside the surface that the cutter certainly breaks it. The band
# is a straight cone through two stated points and the real surface may bow
# between them, so starting ON the surface is the one place a hole can fail to
# open at all.
stand = 1.0
if n > 1:
    # EXACT, not a heuristic, and the same arithmetic `flute_band` uses: n
    # equal circles centred on a circle of radius r sit 2*r*sin(pi/n) apart
    # along the chord, and the nearest pair is always adjacent. Holes that
    # overlap merge into a slot, and the genus count below then comes up short
    # for a reason that has nothing to do with the drilling.
    r_tight = min(r_lo, r_hi)
    spacing = 2.0 * r_tight * math.sin(math.pi / n)
    if spacing <= {hole_dia_mm}:
        raise ValueError(
            f"{{n}} holes of Ø{hole_dia_mm} mm would run into each other: at "
            f"r={{r_tight:.1f}} mm the centre-to-centre spacing is "
            f"{{spacing:.1f}} mm. Ask for fewer holes, or a smaller diameter")
if rings > 1:
    # The rings are spaced evenly INSIDE the band rather than on its edges, so
    # no ring lands exactly where the stated surface runs out.
    ring_gap = slant / (rings + 1.0)
    if ring_gap <= {hole_dia_mm}:
        raise ValueError(
            f"{{rings}} rings across a band {{slant:.1f}} mm long leaves "
            f"{{ring_gap:.1f}} mm between them, which is under Ø{hole_dia_mm}. "
            f"The rings would run into each other — ask for fewer, or widen "
            f"the band")


def _shells_of(_b):
    """How many separate shells the body has, or None if it cannot be told.

    `GENUS_FN` guards this same read and degrades to 1 rather than raising,
    because a member documented on one Fusion build is missing on another —
    this add-in's own log carries 41 failures of exactly that shape. A bare
    read here would kill the action at the point where every other check in
    it degrades to silence, which is the D0 rule read backwards.
    """
    try:
        return _b.shells.count
    except Exception:
        return None


before_volume = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
shells_before = _shells_of(body)
placed = []
for j in range(rings):
    t = (j + 1.0) / (rings + 1.0)
    z_s, r_s = lo_mm + t * dz, r_lo + t * dr
    x_out, z_out = r_s + nr * stand, z_s + nz * stand
    x_in, z_in = r_s - nr * {depth_mm}, z_s - nz * {depth_mm}
    if x_in <= 0.0:
        raise ValueError(
            f"a hole {depth_mm} mm deep at r={{r_s:.1f}} mm reaches the axis "
            f"and comes out of the far side — depth_mm is measured from the "
            f"surface INWARD, so it is the wall thickness plus a little, not "
            f"the diameter of the part")
    # ONE CUTTER, SWEPT IN THE xZ MERIDIAN, THEN PATTERNED ROUND. A sketch is
    # planar and the only vertical plane this catalog can name is xZ, so a
    # cutter for a hole at some other azimuth cannot be sketched directly —
    # the pattern is how the other n-1 get placed, not a convenience.
    #
    # ON xZ, SKETCH-Y RUNS DOWNWARD IN THE MODEL, so a point at world z is
    # sketched at -z. Positive values here build the cutter below the origin,
    # under the body it is meant to pierce.
    seen = set(b.name for b in root.bRepBodies)
    path_sk = root.sketches.add(root.xZConstructionPlane)
    line = path_sk.sketchCurves.sketchLines.addByTwoPoints(
        p3d(x_out, -z_out), p3d(x_in, -z_in))
    path = root.features.createPath(line, False)
    # THE SECTION MUST SIT ON THE PATH AND ACROSS IT — `sweep_handle`'s own
    # rule, and the reason this action can drill in any direction at all. A
    # circle sketched on a standard plane is not across a slanted path, and
    # Fusion sweeps it anyway, which is the floating hook.
    pin = root.constructionPlanes.createInput()
    pin.setByDistanceOnPath(path, adsk.core.ValueInput.createByReal(0))
    sec_sk = root.sketches.add(root.constructionPlanes.add(pin))
    sec_sk.sketchCurves.sketchCircles.addByCenterRadius(
        sec_sk.modelToSketchSpace(line.startSketchPoint.worldGeometry),
        mm({hole_dia_mm} / 2.0))
    swp = root.features.sweepFeatures
    cutter = swp.add(swp.createInput(
        profile_of(sec_sk), path,
        adsk.fusion.FeatureOperations.NewBodyFeatureOperation)).bodies.item(0)
    if n > 1:
        ents = adsk.core.ObjectCollection.create()
        ents.add(cutter)
        cf = root.features.circularPatternFeatures
        cinp = cf.createInput(ents, root.zConstructionAxis)
        # createByReal is CORRECT here and nowhere else: a quantity is a
        # unitless count, not a length.
        cinp.quantity = adsk.core.ValueInput.createByReal(n)
        cinp.totalAngle = val_deg(360.0)
        cinp.isSymmetric = False
        cf.add(cinp)
    # COLLECTED BY ELIMINATION, never by the name the pattern gave them.
    # Fusion disambiguates a name that is already taken and nothing here
    # controls what it calls a patterned copy, so the cutters are whatever is
    # in the root that was not there a moment ago.
    tools = [b for b in root.bRepBodies if b.name not in seen]
    # THE EXACT COUNT, never `more than before`. This installation's
    # RECTANGULAR pattern returns 6 elements for a 2x1 request, reproduced
    # with no project code in the way — so a ring of six drilled where three
    # were planned is a real outcome here, and the weaker guard reads it as
    # success. Checked BEFORE the cut, while the mistake is still only loose
    # bodies and the part is untouched.
    if len(tools) != n:
        raise ValueError(
            f"ring {{j + 1}} asked for {{n}} cutters and the pattern left "
            f"{{len(tools)}}. Do NOT compensate by asking for a different "
            f"number — drill the ring as {{n}} separate steps instead, so the "
            f"count is one this script controls")
    tool_col = adsk.core.ObjectCollection.create()
    for b in tools:
        tool_col.add(b)
    comb = root.features.combineFeatures
    ci = comb.createInput(root.bRepBodies.itemByName({body_name}), tool_col)
    ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
    ci.isKeepToolBodies = False
    comb.add(ci)
    placed.append((z_s, r_s))
after_body = root.bRepBodies.itemByName({body_name})
if after_body is None:
    raise ValueError(
        f"the holes consumed {body_name} entirely — nothing is left of the "
        f"part. Ø{hole_dia_mm} at {{holes}} places is more material than it "
        f"had")
after_volume = after_body.physicalProperties.volume * 1000
print(f"pierced {body_name} with {{holes}} hole(s) Ø{hole_dia_mm} mm: "
      f"{{rings}} ring(s) of {{n}} at z "
      + ", ".join(f"{{z:.1f}}" for z, _ in placed)
      + f"; volume {{before_volume:.1f}} -> {{after_volume:.1f}} mm3")
# EVERY CUTTER CONSUMED AND THE PART STILL WHOLE. A combine with
# isKeepToolBodies False leaves the count where it started, so anything else
# is a cutter that missed the body and is still sitting there as a loose
# solid, or a hole field that severed the part into pieces.
bodies_after = root.bRepBodies.count
if bodies_after != bodies_before:
    raise ValueError(
        f"the body count went {{bodies_before}} -> {{bodies_after}}. Either a "
        f"cutter did not meet {body_name} and is still loose in the design, "
        f"or the holes are close enough to have cut the part into pieces")
if after_volume >= before_volume:
    raise ValueError(
        "the holes removed no material — at that diameter and depth they sit "
        "outside the surface, so they cut air and reported success. Check the "
        "two surface diameters against the state")
# THE GENUS IS THE PER-HOLE CHECK, and it is the only one there is. A field
# where one hole missed the wall still removes material, still leaves one
# body and still prints a healthy volume drop; what it does not do is add a
# passage. A through hole adds exactly one hole through the part, UNLESS it is
# the one that first opens a sealed cavity to the outside — that hole merges
# two shells instead of adding a handle, so the shell drop is subtracted.
genus_after = _genus_of(after_body)
shells_after = _shells_of(after_body)
print(f"holes through the part: {{genus_before}} -> {{genus_after}}, "
      f"shells {{shells_before}} -> {{shells_after}}")
if isinstance(genus_before, int) and isinstance(genus_after, int):
    delta = genus_after - genus_before
    # WITHOUT THE SHELL COUNTS THE EXACT RULE CANNOT BE STATED, so it is not
    # stated. A field that opens a sealed cavity spends its first hole merging
    # two shells rather than adding a handle, and with no way to tell whether
    # that happened, `delta == holes` would fail every vented sealed box.
    # Reporting less is the degradation; asserting a number that might be one
    # out is a fault found in correct work.
    countable = (isinstance(shells_before, int)
                 and isinstance(shells_after, int))
    opened = max(0, shells_before - shells_after) if countable else 0
    if through and not countable:
        if delta <= 0:
            raise ValueError(
                f"{{holes}} holes were drilled through {body_name} and the "
                f"count of holes through the part did not move. None of them "
                f"broke into the inside: depth_mm ({depth_mm}) is measured "
                f"from the surface inward and has to be MORE than the wall "
                f"is thick")
    elif through and delta != holes - opened:
        raise ValueError(
            f"{{holes}} holes were drilled through {body_name} and the count "
            f"of holes through the part moved by {{delta}}, where "
            f"{{holes - opened}} was expected. "
            + ("Some of them stopped inside the wall: depth_mm "
               f"({depth_mm}) is measured from the surface inward and has to "
               f"be MORE than the wall is thick."
               if delta < holes - opened else
               "More passages opened than holes were drilled, so they are "
               "running into each other or into a feature already there.")
            + " State through='no' if these were meant to be blind")
    if not through and delta != 0:
        raise ValueError(
            f"these holes were stated blind and the count of holes through "
            f"{body_name} moved {{genus_before}} -> {{genus_after}} — they "
            f"came out of the far side. Reduce depth_mm below the wall "
            f"thickness, or state through='yes'")
if not through:
    # A blind hole leaves the topology alone, so nothing above can tell one
    # that landed from one that grazed the surface. The volume can: a hole
    # standing off the material removes a sliver of its own cylinder. 0.6 is
    # `face_pocket`'s threshold, for its reason — wide enough that a curved
    # surface's own bow cannot trip it, tight enough that a field mostly
    # cutting air cannot pass.
    want = holes * math.pi / 4.0 * {hole_dia_mm} * {hole_dia_mm} * {depth_mm}
    got = before_volume - after_volume
    if got < 0.6 * want:
        raise ValueError(
            f"the field removed {{got:.1f}} mm3 of the {{want:.1f}} mm3 it "
            f"describes, so most of it is cutting air — the stated surface "
            f"diameters do not match where the material actually is")
''',
    ),
    Action(
        id="radial_ribs",
        purpose="Stand N ribs out of — or sink N grooves into — a tapered or "
                "conic surface, running along its slant and fading to nothing "
                "at one end.",
        planner_note="Heat-sink fins round a boss, the gussets bracing a "
                     "tapered stem, cutting or grip ridges on a cone, "
                     "decorative spikes narrowing to a point. `flute_band` "
                     "runs N flutes of CONSTANT section across a band; a rib "
                     "is a fin standing in the meridian plane whose height is "
                     "stated at each end, so 0 at one end makes it fade into "
                     "the surface there — which is what 'radiating from the "
                     "apex' actually is. State the band it runs over, the "
                     "body's outer diameter at each end of that band, how "
                     "thick each rib is and how far it stands out at each "
                     "end. `raise` stands ribs out, `cut` sinks grooves in.",
        expect="the body count is unchanged, the number of holes through the "
               "part is unchanged, and the volume rises for a raise and drops "
               "for a cut",
        tags=("detail",),
        slots=(
            Slot("body_name", "name", "the body to rib"),
            Slot("count", "num",
                 "how many ribs, evenly spaced around the full turn. 1 "
                 "stands a single fin or gusset"),
            # `coord`, never `mm`, for `groove`'s reason: a rib that starts at
            # the foot has from_z_mm = 0, and `mm` refuses anything <= 0.
            Slot("from_z_mm", "coord", "height the ribs start at"),
            Slot("to_z_mm", "coord", "height the ribs end at"),
            # BOTH, ALWAYS, and for `perforate_surface`'s reason: the pair is
            # what states the SLOPE, and a rib that does not follow the slope
            # lifts off the surface at one end.
            Slot("surface_dia_bottom_mm", "mm",
                 "the body's outer diameter at from_z_mm"),
            Slot("surface_dia_top_mm", "mm",
                 "the body's outer diameter at to_z_mm"),
            Slot("thickness_mm", "mm", "how thick each rib is"),
            # `coord`, because ZERO is the whole point of this action: a rib
            # standing nothing proud at one end is one that converges there.
            Slot("height_bottom_mm", "coord",
                 "how far the rib stands out (raise) or sinks in (cut) at "
                 "from_z_mm. 0 fades it into the surface at that end"),
            Slot("height_top_mm", "coord",
                 "the same at to_z_mm. 0 at one end and a real height at the "
                 "other is a rib that narrows to nothing"),
            Slot("operation", "enum", "stand the ribs out, or sink them in",
                 choices=("raise", "cut"), required=False, default="raise"),
        ),
        template='''\
import math
op = {operation}
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}. A body "
        f"already moved into a component cannot be reached from here")
''' + GENUS_FN + '''\
n = int({count})
if n < 1 or n > 64:
    raise ValueError(
        f"a rib ring is 1 to 64 ribs; {{n}} was asked for. Each rib is its "
        f"own solid and its own solve, so a plan asking for hundreds spends "
        f"the build's remaining clock inside one script")
lo_mm, hi_mm = float({from_z_mm}), float({to_z_mm})
if hi_mm <= lo_mm:
    raise ValueError(
        f"the ribs run from z={{lo_mm}} to z={{hi_mm}}, which is no length at "
        f"all — to_z_mm must be above from_z_mm")
h_lo, h_hi = float({height_bottom_mm}), float({height_top_mm})
if h_lo < 0 or h_hi < 0:
    raise ValueError(
        f"height_bottom_mm {{h_lo}} and height_top_mm {{h_hi}} are how far "
        f"the rib stands off the surface, measured outward for a raise and "
        f"inward for a cut — neither can be negative. To run the ribs the "
        f"other way, swap the two")
if h_lo <= 0 and h_hi <= 0:
    raise ValueError(
        "both ends stand 0 mm off the surface, so there is no rib — give at "
        "least one end a real height. Zero at ONE end is the converging rib")
bb = body.boundingBox
body_lo, body_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
if hi_mm <= body_lo or lo_mm >= body_hi:
    raise ValueError(
        f"ribs spanning z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm lie outside "
        f"{body_name}, which runs z {{body_lo:.1f}}..{{body_hi:.1f}} mm — "
        f"they would be built in mid-air and report success")
r_widest = max(abs(bb.maxPoint.x), abs(bb.minPoint.x),
               abs(bb.maxPoint.y), abs(bb.minPoint.y)) * 10.0
r_lo, r_hi = {surface_dia_bottom_mm} / 2.0, {surface_dia_top_mm} / 2.0
for _which, _r in (("surface_dia_bottom_mm", r_lo),
                   ("surface_dia_top_mm", r_hi)):
    if _r > r_widest + 0.05:
        raise ValueError(
            f"you gave {body_name} Ø{{2 * _r:.1f}} at {{_which}} where it is "
            f"never wider than Ø{{2 * r_widest:.1f}} — read the diameter off "
            f"the state at the height the ribs actually land")
if n > 1:
    # EXACT, not a heuristic, and `flute_band`'s own arithmetic: n equal
    # shapes centred on a circle of radius r sit 2*r*sin(pi/n) apart along the
    # chord, and the nearest pair is always adjacent. Ribs that touch merge
    # into a collar, which the volume reads as a healthy gain.
    r_tight = min(r_lo, r_hi)
    spacing = 2.0 * r_tight * math.sin(math.pi / n)
    if spacing <= {thickness_mm}:
        raise ValueError(
            f"{{n}} ribs {thickness_mm} mm thick would run into each other: "
            f"at r={{r_tight:.1f}} mm the centre-to-centre spacing is "
            f"{{spacing:.1f}} mm. This is the end a converging rib is "
            f"narrowest at — ask for fewer ribs, or a thinner one")
dr, dz = r_hi - r_lo, hi_mm - lo_mm
slant = math.hypot(dr, dz)
# THE RIB STANDS ALONG THE SURFACE NORMAL, derived from the two diameters
# rather than guessed: over the band the silhouette runs (dr, dz) in the
# meridian plane, so the OUTWARD normal is (dz, -dr) normalised. A rib stood
# radially on a cone leans away from the surface and its foot lifts off at one
# end.
nr, nz = dz / slant, -dr / slant
if op == "cut":
    if min(r_lo, r_hi) - max(h_lo, h_hi) <= 0.0:
        raise ValueError(
            f"a groove {{max(h_lo, h_hi)}} mm deep at r="
            f"{{min(r_lo, r_hi):.1f}} mm reaches the axis — height_bottom_mm "
            f"and height_top_mm are measured from the surface, so on a cut "
            f"they are the depth, not the diameter of the part")
# Far enough past the surface that the rib certainly SHARES A VOLUME with the
# body rather than touching it along a face. `ATTACHMENT` states the rule this
# is an instance of: two solids that do not share a volume are two solids, and
# a join between them leaves both and reports success. The band is a straight
# cone through two stated points and the real surface may bow between them, so
# a foot placed exactly ON the stated surface is the one place a rib can fail
# to fuse at all.
bury = 1.0
# The rib's OUTLINE, in the meridian plane, running foot -> foot -> tip -> tip
# so the loop closes without crossing itself. On a raise the feet are sunk
# INTO the material and the tips stand `height` proud of the surface; on a cut
# the feet stand clear of the surface and the tips reach `height` inside it,
# which is the same four points with the normal reversed.
face = 1.0 if op == "raise" else -1.0
outline = [
    (r_lo - face * bury * nr, lo_mm - face * bury * nz),
    (r_hi - face * bury * nr, hi_mm - face * bury * nz),
    (r_hi + face * h_hi * nr, hi_mm + face * h_hi * nz),
    (r_lo + face * h_lo * nr, lo_mm + face * h_lo * nz),
]
before_volume = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
genus_before = _genus_of(body)
seen = set(b.name for b in root.bRepBodies)
# ONE RIB, BUILT IN THE xZ MERIDIAN, THEN PATTERNED ROUND. A sketch is planar
# and the only vertical plane this catalog can name is xZ, so a rib at some
# other azimuth cannot be sketched directly — the pattern is how the other
# n-1 get placed, not a convenience.
#
# LOFTED BETWEEN TWO PARALLEL COPIES OF THE OUTLINE rather than extruded from
# one. A symmetric extrude would need to know whether Fusion reads its
# distance as the half-thickness or the whole, and a rib half as thick as it
# was asked for builds cleanly and reports success. Two planes half a
# thickness either side of xZ are the same shape with nothing to get wrong.
walls = []
for side in (-1.0, 1.0):
    pin = root.constructionPlanes.createInput()
    pin.setByOffset(root.xZConstructionPlane,
                    val_mm(side * {thickness_mm} / 2.0))
    sk = root.sketches.add(root.constructionPlanes.add(pin))
    # WORLD POINTS CONVERTED ONTO THE SKETCH, never written in the sketch's
    # own axes. Fusion chooses those axes itself and xZ's sketch-Y runs
    # DOWNWARD in the model, so a point written the obvious way builds the rib
    # under the body — `sweep_handle` and `revolve_profile` each shipped with
    # exactly that. The conversion is what `face_pocket` does, and it is right
    # whatever Fusion chose.
    pts = []
    for x_mm, z_mm in outline:
        q = sk.modelToSketchSpace(p3d(x_mm, side * {thickness_mm} / 2.0, z_mm))
        pts.append((q.x * 10.0, q.y * 10.0))
    poly(sk, pts)
    walls.append(profile_of(sk))
lofts = root.features.loftFeatures
linp = lofts.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
linp.loftSections.add(walls[0])
linp.loftSections.add(walls[1])
linp.isSolid = True
rib = lofts.add(linp).bodies.item(0)
# THE RIB'S OWN THICKNESS, READ BACK. The loft is between two planes stated
# half a thickness either side of xZ, so this is arithmetic rather than a
# hope — but a plane offset the wrong way, or a loft that matched the two
# outlines corner to corner across a twist, both build cleanly and report
# success. Measured here while the rib is still a body of its own; once it is
# combined there is nothing left to measure.
rib_bb = rib.boundingBox
built = (rib_bb.maxPoint.y - rib_bb.minPoint.y) * 10.0
if abs(built - {thickness_mm}) > 0.01 + 0.01 * {thickness_mm}:
    raise ValueError(
        f"the rib came out {{built:.2f}} mm thick where {thickness_mm} mm was "
        f"asked for. The two outlines are stated half a thickness either side "
        f"of the xZ plane, so this is the loft or the plane offset, not the "
        f"arithmetic")
if n > 1:
    ents = adsk.core.ObjectCollection.create()
    ents.add(rib)
    cf = root.features.circularPatternFeatures
    cinp = cf.createInput(ents, root.zConstructionAxis)
    # createByReal is CORRECT here and nowhere else: a quantity is a unitless
    # count, not a length.
    cinp.quantity = adsk.core.ValueInput.createByReal(n)
    cinp.totalAngle = val_deg(360.0)
    cinp.isSymmetric = False
    cf.add(cinp)
# COLLECTED BY ELIMINATION, never by the name the pattern gave them: Fusion
# disambiguates a name that is already taken and nothing here controls what it
# calls a patterned copy.
tools = [b for b in root.bRepBodies if b.name not in seen]
# THE EXACT COUNT, never `more than before`, and checked BEFORE the combine
# while the mistake is still loose bodies. This installation's RECTANGULAR
# pattern returns 6 elements for a 2x1 request, reproduced with no project
# code in the way, so a ring of six ribs where three were planned is a real
# outcome here and the weaker guard reads it as success.
if len(tools) != n:
    raise ValueError(
        f"{{n}} ribs were asked for and the pattern left {{len(tools)}}. Do "
        f"NOT compensate by asking for a different number — stand the ribs as "
        f"{{n}} separate steps instead, so the count is one this script "
        f"controls")
tool_col = adsk.core.ObjectCollection.create()
for b in tools:
    tool_col.add(b)
comb = root.features.combineFeatures
ci = comb.createInput(root.bRepBodies.itemByName({body_name}), tool_col)
ci.operation = (adsk.fusion.FeatureOperations.JoinFeatureOperation
                if op == "raise"
                else adsk.fusion.FeatureOperations.CutFeatureOperation)
ci.isKeepToolBodies = False
comb.add(ci)
after_body = root.bRepBodies.itemByName({body_name})
if after_body is None:
    raise ValueError(
        f"the ribs consumed {body_name} entirely — nothing is left of the "
        f"part")
after_volume = after_body.physicalProperties.volume * 1000
print(f"{{op}} {{n}} rib(s) on {body_name}: z {{lo_mm:.1f}}..{{hi_mm:.1f}} mm, "
      f"{thickness_mm} mm thick, standing {{h_lo}}..{{h_hi}} mm off r "
      f"{{r_lo:.1f}}..{{r_hi:.1f}} mm; volume {{before_volume:.1f}} -> "
      f"{{after_volume:.1f}} mm3")
# EVERY RIB CONSUMED AND THE PART STILL WHOLE. A combine with isKeepToolBodies
# False leaves the count where it started, so anything else is a rib that
# never met the body — which is the defect `ATTACHMENT` is about and which
# reports success from every other angle: the volume still moved, because the
# ribs that DID land moved it.
bodies_after = root.bRepBodies.count
if bodies_after != bodies_before:
    raise ValueError(
        f"the body count went {{bodies_before}} -> {{bodies_after}}. "
        + ("Some ribs did not SHARE A VOLUME with {body_name} and are still "
           "loose in the design — two solids that merely touch along a face "
           "are still two solids. Check the two surface diameters against "
           "the state."
           if op == "raise" else
           "The grooves cut {body_name} into pieces — they are deeper than "
           "the material behind them."))
if op == "raise" and after_volume <= before_volume:
    raise ValueError(
        "the ribs added no material — at that radius they sit inside the "
        "surface, so nothing is standing proud of anything")
if op == "cut" and after_volume >= before_volume:
    raise ValueError(
        "the grooves removed no material — at that radius they sit outside "
        "the surface, so they cut air and reported success")
# A rib is a blind feature at both ends: it stands on the surface or sinks
# into it, and neither opens a passage. This is the rule `cut_pocket` and
# `clear_void` already carry, and here it is the only thing that can see a
# groove cut clean through a hollow wall — that reads as a healthy volume drop
# and leaves one body.
genus_after = _genus_of(after_body)
print(f"holes through the part: {{genus_before}} -> {{genus_after}}")
if (isinstance(genus_before, int) and isinstance(genus_after, int)
        and genus_after != genus_before):
    raise ValueError(
        f"the ribs changed the count of holes through {body_name} "
        f"{{genus_before}} -> {{genus_after}}. A rib stands on the surface "
        f"and a groove sinks into it; neither opens a passage. A groove "
        f"deeper than the wall has gone through into the cavity — reduce "
        f"height_bottom_mm and height_top_mm below the wall thickness")
''',
    ),
    Action(
        id="angled_cut",
        purpose="Trim a body with an INCLINED plane — a slanted top, a "
                "bevelled end, a wedge taken out of a face.",
        planner_note="A pen cup whose top face is angled 10 deg, a stand "
                     "whose foot is wedged so the part leans, a bevelled end "
                     "on a bar. Every other cut in this catalog is square to "
                     "an origin axis, and both cheatsheets teach exactly one "
                     "construction plane — `setByOffset`, which is parallel "
                     "to a face — so a slanted face was reachable by neither "
                     "an action nor a taught recipe. State the height the cut "
                     "passes through ON THE AXIS, how many degrees it tilts, "
                     "which horizontal axis it tilts ABOUT, and which side "
                     "survives. This is not a chamfer: a chamfer breaks an "
                     "edge, this removes a whole corner of the part.",
        expect="the body loses material, is still ONE body, and carries a "
               "flat face at exactly the stated angle",
        tags=("cut",),
        slots=(
            Slot("body_name", "name", "the body to trim"),
            Slot("center_z_mm", "coord",
                 "the height the cut plane passes through ON THE AXIS "
                 "(x=0, y=0). The face rises above it on one side and falls "
                 "below it on the other"),
            Slot("angle_deg", "deg",
                 "how far the face tilts from horizontal. Positive rises "
                 "toward +x (tilting about y) or +y (tilting about x)"),
            Slot("tilt_about", "enum",
                 "the horizontal axis the face tilts about",
                 choices=("x", "y"), required=False, default="y"),
            Slot("keep", "enum",
                 "which side of the plane survives — below it, or above it",
                 choices=("below", "above"), required=False, default="below"),
        ),
        template='''\
import math
body = root.bRepBodies.itemByName({body_name})
if body is None:
    have = [b.name for b in root.bRepBodies]
    raise ValueError(
        f"no body named {body_name} in the root; it holds {{have}}. A body "
        f"already moved into a component cannot be reached from here")
ang = float({angle_deg})
# A CUT THIS ACTION CANNOT VERIFY IS ONE IT MUST NOT MAKE. The outcome guard
# is the built face's own normal, and at 0 degrees that normal is (0, 0, 1) —
# which any flat top the body already had would satisfy, so the check would
# pass whether or not this cut did anything. A branch no test can fail on is
# worse than no branch, and the same reasoning applies to a guard.
if abs(ang) < 0.5:
    raise ValueError(
        f"an angled cut of {{ang}} deg is a flat trim, and this action cannot "
        f"tell the face it would make from one the body already has. Use "
        f"cut_pocket or face_pocket for a square cut")
if abs(ang) > 80.0:
    raise ValueError(
        f"{{ang}} deg is past vertical for practical purposes — at that "
        f"angle the plane is nearly parallel to the axis and 'below' stops "
        f"meaning anything. Cut it as a pocket from the side instead")
about = {tilt_about}
keep_below = {keep} == "below"
bb = body.boundingBox
x_lo, x_hi = bb.minPoint.x * 10.0, bb.maxPoint.x * 10.0
y_lo, y_hi = bb.minPoint.y * 10.0, bb.maxPoint.y * 10.0
z_lo, z_hi = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
if not (z_lo - 0.001 <= {center_z_mm} <= z_hi + 0.001):
    raise ValueError(
        f"the cut passes through z={center_z_mm} mm on the axis, and "
        f"{body_name} runs z {{z_lo:.1f}}..{{z_hi:.1f}} mm — the plane misses "
        f"the part entirely, so this would remove all of it or none of it")
# THE CUTTER IS THE WHOLE HALF-SPACE, bounded to a box that certainly covers
# the body. `CONSTRUCTION_STRATEGY`'s own move, done once here so a plan does
# not have to: Fusion offers no slant-cut primitive, so an inclined face is
# built as the WEDGE standing over it and subtracted.
pad = 10.0
# u runs IN the sketch plane and the face tilts along it; v is the other
# horizontal axis, which the cutter is simply thick enough to span.
if about == "y":
    u_half = max(abs(x_lo), abs(x_hi)) + pad
    v_half = max(abs(y_lo), abs(y_hi)) + pad
    base_plane = root.xZConstructionPlane
else:
    u_half = max(abs(y_lo), abs(y_hi)) + pad
    v_half = max(abs(x_lo), abs(x_hi)) + pad
    base_plane = root.yZConstructionPlane
slope = math.tan(math.radians(ang))
z_at_lo = {center_z_mm} - u_half * slope
z_at_hi = {center_z_mm} + u_half * slope
# Past the far side of the body AND past both ends of the cut line, so the
# box really is the half-space over the part rather than a slab through it.
far = (max(z_hi, z_at_lo, z_at_hi) + pad if keep_below
       else min(z_lo, z_at_lo, z_at_hi) - pad)
outline_uz = [(-u_half, z_at_lo), (u_half, z_at_hi), (u_half, far),
              (-u_half, far)]
before_volume = body.physicalProperties.volume * 1000
bodies_before = root.bRepBodies.count
seen = set(b.name for b in root.bRepBodies)
# LOFTED BETWEEN TWO PARALLEL COPIES rather than extruded symmetrically from
# one. A symmetric extrude would need to know whether Fusion reads its
# distance as the half-thickness or the whole, and a cutter half as wide as
# the body trims only the middle of the face and reports success. Two planes
# either side of the origin are the same shape with nothing to get wrong —
# and stated as +/- the same number, so which way `setByOffset` measures does
# not matter either.
walls = []
for side in (-1.0, 1.0):
    pin = root.constructionPlanes.createInput()
    pin.setByOffset(base_plane, val_mm(side * v_half))
    sk = root.sketches.add(root.constructionPlanes.add(pin))
    pts = []
    for u_mm, z_mm in outline_uz:
        # WORLD POINTS CONVERTED ONTO THE SKETCH, never written in the
        # sketch's own axes: Fusion chooses those itself, and on xZ sketch-Y
        # runs DOWNWARD in the model. The conversion is `face_pocket`'s, and
        # it is right whatever Fusion chose.
        world = ((u_mm, side * v_half, z_mm) if about == "y"
                 else (side * v_half, u_mm, z_mm))
        q = sk.modelToSketchSpace(p3d(world[0], world[1], world[2]))
        pts.append((q.x * 10.0, q.y * 10.0))
    poly(sk, pts)
    walls.append(profile_of(sk))
lofts = root.features.loftFeatures
linp = lofts.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
linp.loftSections.add(walls[0])
linp.loftSections.add(walls[1])
linp.isSolid = True
lofts.add(linp)
tools = [b for b in root.bRepBodies if b.name not in seen]
if len(tools) != 1:
    raise ValueError(
        f"the wedge came out as {{len(tools)}} bodies, not 1 — the two "
        f"outlines did not loft into one solid")
tool_col = adsk.core.ObjectCollection.create()
tool_col.add(tools[0])
comb = root.features.combineFeatures
ci = comb.createInput(root.bRepBodies.itemByName({body_name}), tool_col)
ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
ci.isKeepToolBodies = False
comb.add(ci)
after_body = root.bRepBodies.itemByName({body_name})
if after_body is None:
    raise ValueError(
        f"the cut removed {body_name} entirely — the surviving side of the "
        f"plane holds none of it. Check center_z_mm against the body's own z "
        f"range, and which side `keep` names")
after_volume = after_body.physicalProperties.volume * 1000
print(f"trimmed {body_name} at {{ang}} deg about {{about}} through "
      f"z={center_z_mm} mm, keeping the side {keep}: volume "
      f"{{before_volume:.1f}} -> {{after_volume:.1f}} mm3")
if after_volume >= before_volume:
    raise ValueError(
        f"the cut removed nothing — the whole of {body_name} is already on "
        f"the {keep} side of that plane. Move center_z_mm into the part, or "
        f"swap which side `keep` names")
if root.bRepBodies.count != bodies_before:
    raise ValueError(
        f"the body count went {{bodies_before}} -> {{root.bRepBodies.count}}: "
        f"the plane cut {body_name} into separate pieces. A plane through a "
        f"part that is not convex can do that — trim it somewhere else, or "
        f"combine the pieces afterwards")
# THE ANGLE IS READ BACK OFF THE BUILT FACE, never assumed from the input.
# The plane, the loft and the boolean each have a way of landing somewhere
# other than where the arithmetic says — a plane offset the wrong way, a loft
# that paired the two outlines across a twist, a cutter that only reached part
# of the body — and every one of them leaves a part that lost material and is
# still one body. What none of them leaves is a flat face at exactly the
# stated angle.
sin_a, cos_a = math.sin(math.radians(ang)), math.cos(math.radians(ang))
face_dir = ((-sin_a, 0.0, cos_a) if about == "y" else (0.0, -sin_a, cos_a))
if not keep_below:
    face_dir = (-face_dir[0], -face_dir[1], -face_dir[2])
best, best_dot = None, -2.0
for f in after_body.faces:
    if not isinstance(f.geometry, adsk.core.Plane):
        continue
    nrm = f.geometry.normal
    # The OUTWARD normal — a reversed face reports its plane's normal the other
    # way round, and would read -1 against the face it is. See shell_body.
    _rev = -1.0 if getattr(f, "isParamReversed", False) else 1.0
    dot = _rev * (nrm.x * face_dir[0] + nrm.y * face_dir[1]
                  + nrm.z * face_dir[2])
    if dot > best_dot:
        best, best_dot = f, dot
if best is None:
    raise ValueError(
        f"{body_name} carries no flat face at all after the cut, so the "
        f"angled face this action exists to make is not there")
off_by = math.degrees(math.acos(max(-1.0, min(1.0, best_dot))))
print(f"the flattest face nearest the cut is {{off_by:.2f}} deg off the "
      f"{{ang}} deg that was asked for")
if off_by > 0.5:
    raise ValueError(
        f"the closest flat face on {body_name} points {{off_by:.2f}} deg away "
        f"from a face cut at {{ang}} deg about {{about}}. The material came "
        f"off, but not along the plane that was asked for — so the wedge "
        f"landed at some other angle, or it only reached part of the body")
''',
    ),
    # ── gears and linked motion ──────────────────────────────────────────────
    #
    # A GEAR TRAIN IS THE SMALLEST MECHANISM WHOSE PARTS DEPEND ON EACH OTHER.
    # Every joint before this one related a part to the ground: a lid to its
    # box, a slider to its rail. Two meshing gears are two revolute joints that
    # are NOT independent — one turning forces the other — and Fusion states
    # that as a MOTION LINK. Without one, the assembly says each gear spins
    # freely on its own axle while their teeth pass through each other, which
    # is a picture of a gear train rather than a gear train.
    #
    # The geometry is where a train goes wrong, and it goes wrong silently:
    # the centre distance is m(z1+z2)/2 to the hundredth of a millimetre, the
    # second gear has to be ROTATED so a gap faces the first gear's tooth, and
    # the link's ratio and direction follow from the tooth counts. Each of those
    # is arithmetic an LLM writing a plan does badly and every measured check
    # passes when it is wrong — two gears whose teeth overlap are still two
    # bodies with sensible volumes. So the numbers live here, the gear stamps
    # them onto its body, and each later step reads them back.
    Action(
        id="spur_gear",
        purpose="An involute spur gear: a toothed disc of stated module and "
                "tooth count, optionally placed and phased to MESH with a "
                "gear already built.",
        planner_note="The gear, teeth and all, in one step — never compose "
                     "teeth from primitives. State MODULE (1.5-2 mm prints "
                     "well; meshing gears MUST share it), TEETH (>= 12), "
                     "thickness, axle bore, and axle_into (the plate): that "
                     "builds the axle itself, FUSED to the plate and 0.35 "
                     "per side clear of the gear's bore, so the gear turns "
                     "on it — no hole in the plate, no separate axle, no "
                     "press fit — and it holds 0.5 mm running clearance "
                     "above the plate, lifting a gear stated flush on it. "
                     "Give the FIRST gear a centre; "
                     "build each other gear with mesh_with (the gear it "
                     "meshes with) and mesh_angle_deg (direction from that "
                     "gear) and NO centre — it is placed at m(z1+z2)/2 and "
                     "turned so the teeth interleave, and refused if they "
                     "collide. Meshing gears turn OPPOSITE ways at z2 : z1. "
                     "Then file each gear as a part, [joint] it revolute "
                     "at_gear, and [motion_link] each meshing pair.",
        expect="one new solid gear body whose volume is exactly its outline's "
               "area times the thickness less the bore, centred where stated "
               "or derived; a meshing gear shares no volume with its partner",
        tags=("body", "mechanism"),
        slots=(
            Slot("body_name", "name", "name for the gear body"),
            Slot("module_mm", "mm",
                 "tooth size: pitch diameter / teeth. Meshing gears share it"),
            Slot("teeth", "num", "number of teeth, a whole number >= 10"),
            Slot("thickness_mm", "mm", "face width along Z"),
            Slot("bore_dia_mm", "coord",
                 "axle hole through the centre; 0 for none",
                 required=False, default=0.0),
            Slot("base_z_mm", "coord", "height of the gear's underside",
                 required=False, default=0.0),
            Slot("center_x_mm", "coord",
                 "X of the first gear's centre. Leave out on a meshing gear — "
                 "it is derived", required=False, default=None),
            Slot("center_y_mm", "coord", "Y of the first gear's centre",
                 required=False, default=None),
            Slot("rotation_deg", "deg",
                 "turn the first gear's teeth about its centre. Leave out on "
                 "a meshing gear — its phase is derived",
                 required=False, default=None),
            Slot("mesh_with", "name",
                 "an existing gear body this one meshes with",
                 required=False, default=None),
            Slot("mesh_angle_deg", "deg",
                 "direction from the mesh_with gear's centre to this one, "
                 "0 = +X, 90 = +Y", required=False, default=0.0),
            Slot("pressure_angle_deg", "deg", "20 is the standard",
                 required=False, default=20.0),
            Slot("backlash_mm", "coord",
                 "play between meshing flanks at the pitch circle",
                 required=False, default=0.15),
            # THE AXLE IS BUILT HERE, not in a later [rod] step, because a
            # meshing gear's centre is DERIVED — a plan cannot state where an
            # axle goes before the gear on it exists, and an axle stated from
            # the plan's own arithmetic misses the bore by exactly the error
            # this action exists to remove.
            Slot("axle_into", "name",
                 "the frame body (a plate, a housing) to stand this gear's "
                 "axle on: a pin 0.35 per side under the bore, fused into "
                 "the frame and reaching 1 mm past the gear",
                 required=False, default=None),
            # A MOVING PART NEEDS A GAP UNDER IT. 20260923_140617 stood its
            # gears at base_z = the plate's thickness — the obvious reading
            # of "on the plate" — so every gear face lay flush on the plate
            # and would print welded to it. The default is ASSEMBLY_FIT's
            # free-running fit rounded up: a face that turns over another
            # face must never bind.
            Slot("running_clearance_mm", "coord",
                 "gap kept between the gear's underside and the axle_into "
                 "frame anywhere under it; the gear is lifted to keep it",
                 required=False, default=0.5),
        ),
        template='''\
import math
''' + GEAR_OUTLINE_FN + GEAR_PHASE_FN + GEAR_READ_FN + '''\
_m, _z = {module_mm}, {teeth}
_pa, _bl = {pressure_angle_deg}, {backlash_mm}
_t, _bz, _bore = {thickness_mm}, {base_z_mm}, {bore_dia_mm}
_mate = {mesh_with}
if abs(_z - round(_z)) > 1e-9 or _z < 10 or _z > 200:
    raise ValueError(
        f"teeth must be a whole number from 10 to 200, got {{_z}} — below 10 "
        f"an involute tooth is undercut away at its root and the gear will "
        f"not turn smoothly")
_z = int(round(_z))
if not 14.5 <= _pa <= 25.0:
    raise ValueError(
        f"pressure_angle_deg {{_pa}} is outside 14.5-25; 20 is the standard "
        f"and meshing gears must share it")
if _bl < 0 or _bl > 0.25 * _m:
    raise ValueError(
        f"backlash_mm {{_bl}} must be between 0 and a quarter of the module "
        f"({{0.25 * _m:.2f}} mm); 0.1-0.2 suits printed gears")
if _bore < 0:
    raise ValueError(f"bore_dia_mm {{_bore}} cannot be negative")
_same = [b for b in _every_body() if b.name == {body_name}]
if _same:
    _where = getattr(_same[0].assemblyContext, "name", None)
    raise ValueError(
        f"a body named {body_name} already exists"
        + (f", filed in the part {{_where}}" if _where else "")
        + f" — building it again puts a second gear through the first. If the "
          f"gear is there, it is built; to change it, unfile its part first")
_cx, _cy, _phase = {center_x_mm}, {center_y_mm}, {rotation_deg}
_partner = None
if _mate is not None:
    _partner = root.bRepBodies.itemByName(_mate)
    if _partner is None:
        _gears = [b.name for b in root.bRepBodies if _gear_of(b) is not None]
        raise ValueError(
            f"mesh_with names {{_mate}}, which is not a body in the root. The "
            f"gears in the root are {{_gears}}. Mesh gears BEFORE filing them "
            f"as parts")
    _plevels = _gear_levels(_partner)
    if not _plevels:
        raise ValueError(
            f"{{_mate}} is not a gear this action built, so its module, tooth "
            f"count, centre and phase are unknown and a mesh cannot be placed. "
            f"Build it with [spur_gear] too")
    # A DOUBLE gear has a level per height; this gear meshes the one it
    # shares a height with.
    _pg = _gear_level_at(_partner, _bz, _bz + _t) or _plevels[0]
    if abs(_pg["module"] - _m) > 1e-6:
        raise ValueError(
            f"{{_mate}} has module {{_pg['module']}} mm and this gear "
            f"{{_m}} mm — gears only mesh when their modules are equal")
    if abs(_pg["pressure_angle_deg"] - _pa) > 1e-6:
        raise ValueError(
            f"{{_mate}} has a {{_pg['pressure_angle_deg']}} deg pressure angle "
            f"and this gear {{_pa}} deg — meshing gears must share it")
    _a = _m * (_pg["teeth"] + _z) / 2.0
    _th = {mesh_angle_deg}
    _dx = _pg["cx"] + _a * math.cos(math.radians(_th))
    _dy = _pg["cy"] + _a * math.sin(math.radians(_th))
    if _cx is not None or _cy is not None:
        if abs((_cx if _cx is not None else _dx) - _dx) > 0.05 or \\
                abs((_cy if _cy is not None else _dy) - _dy) > 0.05:
            raise ValueError(
                f"a gear meshing with {{_mate}} at {{_th}} deg must sit at "
                f"({{_dx:.2f}}, {{_dy:.2f}}) — centre distance {{_a:.2f}} mm = "
                f"module x (teeth + teeth) / 2 — and the step states "
                f"({{_cx}}, {{_cy}}). Leave the centre out and it is derived")
    if _phase is not None:
        raise ValueError(
            "rotation_deg is derived for a meshing gear — its teeth have to "
            "fall between its partner's. Leave it out")
    _cx, _cy = _dx, _dy
    _phase = _mesh_phase(_th, _pg["phase_deg"], _pg["teeth"], _z)
    if not (_bz < _pg["z_hi"] - 0.01 and _bz + _t > _pg["z_lo"] + 0.01):
        raise ValueError(
            f"{{_mate}} spans z {{_pg['z_lo']:.2f}}..{{_pg['z_hi']:.2f}} and "
            f"this gear would span z {{_bz:.2f}}..{{_bz + _t:.2f}} — they do "
            f"not share a plane, so their teeth never touch. Give base_z_mm "
            f"so the faces overlap")
_cx = 0.0 if _cx is None else _cx
_cy = 0.0 if _cy is None else _cy
# A GEAR PLACED BY HAND IS CHECKED AGAINST EVERY GEAR ALREADY BUILT. The live
# run 20260923_140617's plan stated every centre itself and no mesh_with, so
# nothing would have phased the teeth — at the right distance they overlap
# unless one gear is turned half a tooth — and a centre off by a millimetre
# either misses the partner or runs through it, all building cleanly. At
# EXACTLY the meshing distance the placement is right
# and only the phase is missing, so it is taken from that gear, the same
# arithmetic mesh_with uses; closer than the two tips reach is a collision,
# and anything between is a train whose teeth do not meet.
if _partner is None:
    for _other, _og in [(b, g) for b in _every_body() for g in _gear_levels(b)]:
        if not (_bz < _og["z_hi"] - 0.01 and _bz + _t > _og["z_lo"] + 0.01):
            continue
        _d = math.hypot(_cx - _og["cx"], _cy - _og["cy"])
        _a = _og["module"] * (_og["teeth"] + _z) / 2.0
        _reach = _og["module"] * (_og["teeth"] / 2.0 + 1) + _m * (_z / 2.0 + 1)
        if abs(_d - _a) <= 0.05 and abs(_og["module"] - _m) < 1e-6 and \
                abs(_og["pressure_angle_deg"] - _pa) < 1e-6:
            if _phase is not None:
                raise ValueError(
                    f"this gear sits at the meshing distance from "
                    f"{{_other.name}}, so its teeth have to be phased into that "
                    f"gear's gaps — leave rotation_deg out, or state mesh_with "
                    f"{{_other.name}}")
            # `_a` is left holding THIS pair's centre distance by the break.
            _partner, _pg, _mate = _other, _og, _other.name
            _phase = _mesh_phase(
                math.degrees(math.atan2(_cy - _og["cy"], _cx - _og["cx"])),
                _og["phase_deg"], _og["teeth"], _z)
            print(f"  placed at the meshing distance from {{_mate}}, so "
                  f"phased to mesh with it")
            break
        if _d < 0.05:
            # ON THE SAME AXLE AT THE SAME HEIGHT: two gears through each
            # other. 20260924_144340's builder placed a 15-tooth gear on a
            # 40-tooth gear's axle, meaning a double gear, and was told to
            # use mesh_with — advice for a gear BESIDE another.
            raise ValueError(
                f"this gear is on {{_other.name}}'s axle at the same height, "
                f"so the two are one gear through another. A DOUBLE gear — a "
                f"second gear fixed on the same axle — is [stack_gear] onto "
                f"{{_other.name}} with its base_z_mm above or below it; inside "
                f"a train, write it as lower/upper teeth in [gear_train]")
        if _d < _reach - 0.05:
            raise ValueError(
                f"this gear's centre is {{_d:.2f}} mm from {{_other.name}}'s "
                f"and their tips reach {{_reach:.2f}}, so the teeth run into "
                f"each other — yet meshing needs exactly {{_a:.2f}}. Build it "
                f"with mesh_with {{_other.name}} and mesh_angle_deg, and leave "
                f"the centre out")
_phase = 0.0 if _phase is None else _phase
# THE RUNNING CLEARANCE, MEASURED UNDER THE WHOLE GEAR. The frame's highest
# point anywhere inside the tip circle is found by intersecting the frame with
# a cylinder that size, which sees a boss, a rim or a raised pad under the
# teeth as well as the plate's own top — checking only the centre is how a
# gear sitting flush on a plate with a small pocket under its axle passed.
# A stated height that leaves less than the clearance is the plan meaning "on
# the plate", so the gear is LIFTED to keep it and says so, by up to 3 mm;
# more than that means the gear is buried in its frame, which is refused.
_run = {running_clearance_mm}
if _run < 0:
    raise ValueError(f"running_clearance_mm {{_run}} cannot be negative")
_lift = 0.0
_frame0 = root.bRepBodies.itemByName({axle_into}) if {axle_into} else None
if _frame0 is not None:
    _tbm = adsk.fusion.TemporaryBRepManager.get()
    _ra0 = _m * (_z / 2.0 + 1.0)
    _fb0 = _frame0.boundingBox
    _cyl = _tbm.createCylinderOrCone(
        adsk.core.Point3D.create(mm(_cx), mm(_cy), _fb0.minPoint.z - 0.1),
        mm(_ra0),
        adsk.core.Point3D.create(mm(_cx), mm(_cy), mm(_bz + _t)), mm(_ra0))
    _under = _tbm.copy(_frame0)
    _tbm.booleanOperation(_under, _cyl,
                          adsk.fusion.BooleanTypes.IntersectionBooleanType)
    if _under.volume > 1e-9:
        _top = _under.boundingBox.maxPoint.z * 10.0
        _need = _top + _run
        if _bz < _need - 1e-6:
            if _need - _bz > 3.0:
                raise ValueError(
                    f"{axle_into} reaches z {{_top:.2f}} under this gear "
                    f"and the gear's underside is stated at z {{_bz:.2f}} — "
                    f"the gear would be buried in its frame. Stand it at "
                    f"base_z_mm {{_need:.2f}} or higher ({{_run}} mm running "
                    f"clearance above the frame)")
            _lift = _need - _bz
            _bz = _need
            print(f"  LIFTED {{_lift:.2f}} mm: {axle_into} reaches z "
                  f"{{_top:.2f}} under this gear, so it stands at z "
                  f"{{_bz:.2f}} to run {{_run}} mm clear")
_pts, (_rp, _rb, _ra, _rf) = _gear_outline(_m, _z, _pa, _bl, _phase, _cx, _cy)
if _pts is None:
    raise ValueError(
        f"with {{_z}} teeth at module {{_m}} and {{_bl}} mm backlash the "
        f"teeth come to a point before the tip circle — use more teeth or "
        f"less backlash")
if _bore and _bore / 2.0 > _rf - _m:
    raise ValueError(
        f"a {{_bore}} mm bore leaves less than one module of rim under the "
        f"teeth (root diameter {{2 * _rf:.2f}} mm). Use a bore of at most "
        f"{{2 * (_rf - _m):.1f}} mm, or more teeth")
before = root.bRepBodies.count
if _bz:
    _pin = root.constructionPlanes.createInput()
    _pin.setByOffset(root.xYConstructionPlane, val_mm(_bz))
    _plane = root.constructionPlanes.add(_pin)
else:
    _plane = root.xYConstructionPlane
sk = root.sketches.add(_plane)
sk.name = {body_name} + " gear outline"
poly(sk, _pts)
inp = root.features.extrudeFeatures.createInput(
    profile_of(sk), adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm(_t))
body = root.features.extrudeFeatures.add(inp).bodies.item(0)
body.name = {body_name}
if _bore:
    skb = root.sketches.add(_plane)
    skb.name = {body_name} + " bore"
    skb.sketchCurves.sketchCircles.addByCenterRadius(
        p3d(_cx, _cy), mm(_bore / 2.0))
    cin = root.features.extrudeFeatures.createInput(
        profile_of(skb), adsk.fusion.FeatureOperations.CutFeatureOperation)
    cin.setDistanceExtent(False, val_mm(_t))
    cin.participantBodies = [body]
    root.features.extrudeFeatures.add(cin)
    body = root.bRepBodies.itemByName({body_name})
for key, val in (("module", _m), ("teeth", _z), ("cx", _cx), ("cy", _cy),
                 ("phase_deg", _phase), ("pressure_angle_deg", _pa),
                 ("z_lo", _bz), ("z_hi", _bz + _t), ("backlash_mm", _bl)):
    body.attributes.add("athena_gear", key, repr(float(val)))
# THE OUTCOME, CHECKED. A polygon's area is exact, so the gear must weigh
# exactly its outline times its thickness less the bore — a sketch at the
# wrong scale, a profile that picked the wrong region or a bore that cut
# nothing all build cleanly and fail this.
vol = body.physicalProperties.volume * 1000.0
want = (_shoelace(_pts) - math.pi * (_bore / 2.0) ** 2) * _t
bb = body.boundingBox
_x0, _x1 = bb.minPoint.x * 10.0, bb.maxPoint.x * 10.0
_y0, _y1 = bb.minPoint.y * 10.0, bb.maxPoint.y * 10.0
_z0, _z1 = bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0
print(f"spur gear {body_name}: module {{_m}}, {{_z}} teeth, pitch "
      f"Ø{{2 * _rp:.2f}}, tip Ø{{2 * _ra:.2f}}, root Ø{{2 * _rf:.2f}}, "
      f"centre ({{_cx:.2f}}, {{_cy:.2f}}), z {{_z0:.2f}}..{{_z1:.2f}}, "
      f"phase {{_phase:.3f}} deg, bore Ø{{_bore:g}}; volume {{vol:.1f}} mm3 "
      f"of {{want:.1f}}")
if root.bRepBodies.count != before + 1:
    raise ValueError(
        f"expected one new body and the root went {{before}} -> "
        f"{{root.bRepBodies.count}}")
if abs(vol - want) > 0.002 * want:
    raise ValueError(
        f"{body_name} weighs {{vol:.1f}} mm3 where its outline says "
        f"{{want:.1f}} — the tooth profile or the bore did not build as drawn")
if abs(_z0 - _bz) > 0.02 or abs(_z1 - (_bz + _t)) > 0.02:
    raise ValueError(
        f"{body_name} was asked for z {{_bz}}..{{_bz + _t}} and landed "
        f"z {{_z0:.2f}}..{{_z1:.2f}}")
_lo = _ra * math.cos(math.pi / _z) - 0.05
for label, reach in (("-x", _cx - _x0), ("+x", _x1 - _cx),
                     ("-y", _cy - _y0), ("+y", _y1 - _cy)):
    if not _lo <= reach <= _ra + 0.05:
        raise ValueError(
            f"{body_name} reaches {{reach:.2f}} mm from its centre toward "
            f"{{label}}, where its tip radius is {{_ra:.2f}} — the gear is not "
            f"where it was drawn")
_axle = {axle_into}
if _axle is not None:
    frame = root.bRepBodies.itemByName(_axle)
    if frame is None:
        raise ValueError(
            f"axle_into names {{_axle}}, which is not a body in the root — "
            f"build the frame first, and stand the axles before filing it")
    if not _bore:
        raise ValueError("an axle needs a bore to pass through; give "
                         "bore_dia_mm")
    _ad = _bore - 0.7
    if _ad < 2.0:
        raise ValueError(
            f"a {{_bore}} mm bore leaves a {{_ad:.2f}} mm axle at 0.35 per "
            f"side, too thin to print; use a bore of at least 2.7 mm")
    fb = frame.boundingBox
    _fbot = fb.minPoint.z * 10.0
    # THE FRAME'S SURFACE UNDER THIS GEAR, found by containment rather than
    # read off the bounding box: once one gear has stood its axle on the
    # frame, the box's top IS that axle's tip, and every later gear was
    # refused as sitting "inside" a plate it cleared by a millimetre
    # (measured live, 2705.1.15). A binary search down the gear's own axis.
    _PC = adsk.fusion.PointContainment

    def _solid_at(z):
        return frame.pointContainment(adsk.core.Point3D.create(
            mm(_cx), mm(_cy), mm(z))) in (_PC.PointInsidePointContainment,
                                           _PC.PointOnPointContainment)

    if not _solid_at(_fbot + 0.01):
        _over = (fb.minPoint.x * 10 < _cx < fb.maxPoint.x * 10
                 and fb.minPoint.y * 10 < _cy < fb.maxPoint.y * 10)
        # TWO DIFFERENT MISTAKES, and 20260923_155029 got the wrong message:
        # its plan had DRILLED an axle hole at the gear's centre, so the centre
        # was over the plate and there was no plate under it.
        raise ValueError(
            (f"{{_axle}} has a HOLE at this gear's centre ({{_cx:.2f}}, "
             f"{{_cy:.2f}}). axle_into IS the axle — it is fused into solid "
             f"frame there, so the frame must not be drilled at a gear's "
             f"centre. Build the gear on frame with no hole under it"
             if _over else
             f"the gear's centre ({{_cx:.2f}}, {{_cy:.2f}}) is not over "
             f"{{_axle}}, so its axle would stand on nothing — make the frame "
             f"cover every gear centre"))
    if _solid_at(_bz - 0.2):
        raise ValueError(
            f"{{_axle}} is solid at z {{_bz - 0.2:.2f}} under the gear's "
            f"centre, and the gear's underside is at z {{_bz:.2f}} — the gear "
            f"must stand clear of its frame to turn. Raise base_z_mm")
    _lo, _hi = _fbot + 0.01, _bz - 0.2
    for _ in range(40):
        _mid = (_lo + _hi) / 2.0
        if _solid_at(_mid):
            _lo = _mid
        else:
            _hi = _mid
    _ftop = _lo
    _start = _ftop - min(1.0, (_ftop - _fbot) / 2.0)
    _end = _bz + _t + 1.0
    _fvol = frame.physicalProperties.volume * 1000.0
    _ain = root.constructionPlanes.createInput()
    _ain.setByOffset(root.xYConstructionPlane, val_mm(_start))
    ska = root.sketches.add(root.constructionPlanes.add(_ain))
    ska.name = {body_name} + " axle"
    ska.sketchCurves.sketchCircles.addByCenterRadius(p3d(_cx, _cy),
                                                     mm(_ad / 2.0))
    ain = root.features.extrudeFeatures.createInput(
        profile_of(ska), adsk.fusion.FeatureOperations.JoinFeatureOperation)
    ain.setDistanceExtent(False, val_mm(_end - _start))
    ain.participantBodies = [frame]
    root.features.extrudeFeatures.add(ain)
    frame = root.bRepBodies.itemByName(_axle)
    _gained = frame.physicalProperties.volume * 1000.0 - _fvol
    _want_gain = math.pi * (_ad / 2.0) ** 2 * (_end - _ftop)
    print(f"  axle Ø{{_ad:.2f}} stands on {{_axle}} from z {{_ftop:.2f}} to "
          f"{{_end:.2f}}; {{_axle}} gained {{_gained:.1f}} mm3 of "
          f"{{_want_gain:.1f}}")
    if abs(_gained - _want_gain) > 0.01 * _want_gain + 0.5:
        raise ValueError(
            f"the axle added {{_gained:.1f}} mm3 to {{_axle}} where it should "
            f"add {{_want_gain:.1f}} — it did not fuse to the frame as a "
            f"single pin")
    if root.bRepBodies.count != before + 1:
        raise ValueError("the axle made a body of its own instead of fusing "
                         "into the frame")
    _rub = _overlap_mm3(body, frame)
    if _rub > 0.01:
        raise ValueError(
            f"{body_name} shares {{_rub:.2f}} mm3 with {{_axle}} — the gear "
            f"is not clear of its axle and frame")
    # CHECKED, NOT TRUSTED: a copy of the gear moved down by just under the
    # clearance must still touch nothing — which is the gap itself, measured.
    if _run > 0:
        _tb = adsk.fusion.TemporaryBRepManager.get()
        _low = _tb.copy(body)
        _shift = adsk.core.Matrix3D.create()
        _shift.translation = adsk.core.Vector3D.create(0, 0, -mm(_run - 0.01))
        _tb.transform(_low, _shift)
        _fr = _tb.copy(frame)
        _tb.booleanOperation(_low, _fr,
                             adsk.fusion.BooleanTypes.IntersectionBooleanType)
        _hit = _low.volume * 1000.0
        print(f"  runs {{_run}} mm clear of {{_axle}}: shifted down that far "
              f"it touches {{_hit:.3f}} mm3")
        if _hit > 0.001:
            raise ValueError(
                f"{body_name} is less than {{_run}} mm above {{_axle}} "
                f"somewhere under it ({{_hit:.2f}} mm3 would touch) — a "
                f"moving gear must run clear of its frame")
print(f"  JOINT IT revolute about z at ({{_cx:.2f}}, {{_cy:.2f}}, {{_bz:.2f}}) "
      f"— [joint] at_gear {body_name} states exactly this")
if _partner is not None:
    ov = _overlap_mm3(body, _partner)
    print(f"  MESHES with {{_mate}} ({{int(_pg['teeth'])}} teeth) at centre "
          f"distance {{_a:.2f}} mm: {body_name} turns "
          f"{{_pg['teeth'] / _z:.4g}} x as far, the OPPOSITE way; teeth "
          f"overlap {{ov:.3f}} mm3")
    if ov > 0.01:
        raise ValueError(
            f"{body_name} and {{_mate}} share {{ov:.2f}} mm3 — their teeth "
            f"collide as placed, so the phase is wrong. This is a catalog "
            f"bug: report it")
''',
    ),
    Action(
        id="stack_gear",
        purpose="Add a second gear level on the same axle as an existing gear "
                "— a DOUBLE (compound) gear that turns as one part.",
        planner_note="A DOUBLE gear: a second level on a [spur_gear] gear's "
                     "axle, joined by a hub so both turn as one part; gears "
                     "mesh only at their own height. In a train, write "
                     "[gear_train] teeth as lower/upper (40/15) instead.",
        expect="the gear body gains one level of exactly its outline's area "
               "times its thickness plus the hub between the levels, on the "
               "same centre; still one body",
        tags=("body", "mechanism"),
        slots=(
            Slot("onto", "name", "the existing [spur_gear] body to stack on"),
            Slot("teeth", "num", "teeth on the new level, a whole number >= 10"),
            Slot("thickness_mm", "mm", "the new level's face width along Z"),
            Slot("base_z_mm", "coord",
                 "the new level's underside: above the top level, or with "
                 "its top below the lowest"),
            Slot("module_mm", "mm",
                 "tooth size of the new level; leave out to match the first",
                 required=False, default=None),
            Slot("rotation_deg", "deg",
                 "turn the new level's teeth; usually left out",
                 required=False, default=None),
            Slot("backlash_mm", "coord",
                 "play between meshing flanks at the pitch circle",
                 required=False, default=0.15),
            Slot("axle_into", "name",
                 "the frame whose axle is carried up through the new level",
                 required=False, default=None),
            Slot("running_clearance_mm", "coord",
                 "gap under a level stacked below, to the frame",
                 required=False, default=0.5),
        ),
        template='''\
import math
''' + GEAR_OUTLINE_FN + GEAR_PHASE_FN + GEAR_READ_FN + '''\
_onto = {onto}
body0 = root.bRepBodies.itemByName(_onto)
if body0 is None:
    _filed = [b for b in _every_body() if b.name == _onto]
    raise ValueError(
        f"no body in the root named {{_onto}}"
        + (" — it is filed in a part; stack the level BEFORE filing it"
           if _filed else ". Build the first level with [spur_gear] first"))
_levels = _gear_levels(body0)
if not _levels:
    raise ValueError(
        f"{{_onto}} is not a gear this catalog built, so its axle, tooth "
        f"count and bore are unknown. Build it with [spur_gear] first")
if len(_levels) >= 6:
    raise ValueError(f"{{_onto}} already has {{len(_levels)}} levels")
_base = _levels[0]
_m = {module_mm}
_m = _base["module"] if _m is None else _m
_z, _t, _bz = {teeth}, {thickness_mm}, {base_z_mm}
_pa, _bl = _base["pressure_angle_deg"], {backlash_mm}
_cx, _cy = _base["cx"], _base["cy"]
if abs(_z - round(_z)) > 1e-9 or _z < 10 or _z > 200:
    raise ValueError(
        f"teeth must be a whole number from 10 to 200, got {{_z}}")
_z = int(round(_z))
if _bl < 0 or _bl > 0.25 * _m:
    raise ValueError(
        f"backlash_mm {{_bl}} must be between 0 and a quarter of the module")
_top = max(g["z_hi"] for g in _levels)
_bot = min(g["z_lo"] for g in _levels)
# ABOVE THE TOP LEVEL OR BELOW THE LOWEST, never through one: two levels
# occupying the same height are one gear with two tooth profiles.
if _bz >= _top - 0.01:
    _above, _gap_lo, _gap_hi = True, _top, _bz
elif _bz + _t <= _bot + 0.01:
    _above, _gap_lo, _gap_hi = False, _bz + _t, _bot
else:
    raise ValueError(
        f"{{_onto}}'s levels span z {{_bot:.2f}}..{{_top:.2f}} and the new "
        f"level would span z {{_bz:.2f}}..{{_bz + _t:.2f}} — stack it at or "
        f"above z {{_top:.2f}}, or with its top at or below z {{_bot:.2f}}")
if _gap_hi - _gap_lo > 20.0:
    raise ValueError(
        f"a {{_gap_hi - _gap_lo:.1f}} mm hub between the levels is a shaft, "
        f"not a double gear — stack the level within 20 mm")
_n = len(_levels) + 1


# THE BORE IS READ OFF THE GEAR rather than restated: the new level turns on
# the same axle, and a different bore either binds on it or rattles.
def _solid(b, x, y, z):
    _PC = adsk.fusion.PointContainment
    return b.pointContainment(adsk.core.Point3D.create(
        mm(x), mm(y), mm(z))) in (_PC.PointInsidePointContainment,
                                   _PC.PointOnPointContainment)


_zm = (_base["z_lo"] + _base["z_hi"]) / 2.0
_rf0 = _base["module"] * (_base["teeth"] / 2.0 - 1.25)
if _solid(body0, _cx, _cy, _zm):
    _bore = 0.0
else:
    _lo, _hi = 0.0, _rf0
    for _ in range(40):
        _mid = (_lo + _hi) / 2.0
        if _solid(body0, _cx + _mid, _cy, _zm):
            _hi = _mid
        else:
            _lo = _mid
    _bore = round(2.0 * _hi, 3)
_pts, (_rp, _rb, _ra, _rf) = _gear_outline(_m, _z, _pa, _bl, 0.0, _cx, _cy)
if _pts is None:
    raise ValueError(
        f"with {{_z}} teeth at module {{_m}} the teeth come to a point before "
        f"the tip circle — use more teeth")
if _bore and _bore / 2.0 > _rf - _m:
    raise ValueError(
        f"the axle bore Ø{{_bore:.2f}} leaves less than one module of rim "
        f"under the new level's teeth (root Ø{{2 * _rf:.2f}}) — use more teeth")
# THE HUB joins the levels: a tube round the bore, inside both roots, reaching
# 0.5 mm into each level so the join fuses rather than meeting on a face —
# two solids that merely touch stay two solids.
_nb = min(_levels, key=lambda g: abs(g["z_hi"] - _gap_lo) if _above
          else abs(g["z_lo"] - _gap_hi))
_rf_nb = _nb["module"] * (_nb["teeth"] / 2.0 - 1.25)
_hub_r = min(_rf, _rf_nb) - 0.5 * _m
if _hub_r < _bore / 2.0 + 1.0:
    raise ValueError(
        f"no room for a hub between the levels: the smaller root radius "
        f"{{min(_rf, _rf_nb):.2f}} mm leaves under 1 mm of wall round the "
        f"Ø{{_bore:.2f}} bore — use more teeth on the smaller level")
_h0, _h1 = _gap_lo - 0.5, _gap_hi + 0.5
# THE NEW LEVEL IS CHECKED AGAINST EVERY OTHER GEAR AT ITS HEIGHT: at exactly
# the meshing distance it is phased to mesh; closer than the tips reach it
# would run into that gear and is refused.
_phase = {rotation_deg}
_mate = None
for _other, _og in [(b, g) for b in _every_body() if b.name != _onto
                    for g in _gear_levels(b)]:
    if not (_bz < _og["z_hi"] - 0.01 and _bz + _t > _og["z_lo"] + 0.01):
        continue
    _d = math.hypot(_cx - _og["cx"], _cy - _og["cy"])
    _a = _og["module"] * (_og["teeth"] + _z) / 2.0
    _reach = _og["module"] * (_og["teeth"] / 2.0 + 1) + _m * (_z / 2.0 + 1)
    if abs(_d - _a) <= 0.05 and abs(_og["module"] - _m) < 1e-6:
        if _phase is not None:
            raise ValueError(
                f"the new level sits at the meshing distance from "
                f"{{_other.name}}, so its phase is derived — leave "
                f"rotation_deg out")
        _mate = _other
        _phase = _mesh_phase(
            math.degrees(math.atan2(_cy - _og["cy"], _cx - _og["cx"])),
            _og["phase_deg"], _og["teeth"], _z)
        continue
    if _d < _reach - 0.05:
        raise ValueError(
            f"the new level would run into {{_other.name}}: centres "
            f"{{_d:.2f}} mm apart and their tips reach {{_reach:.2f}} at the "
            f"same height. Move the level to another height, or change the "
            f"teeth")
_phase = 0.0 if _phase is None else _phase
_pts, _radii = _gear_outline(_m, _z, _pa, _bl, _phase, _cx, _cy)
before = root.bRepBodies.count
_v0 = body0.physicalProperties.volume * 1000.0


def _plane_at(z):
    if abs(z) < 1e-9:
        return root.xYConstructionPlane
    _pin = root.constructionPlanes.createInput()
    _pin.setByOffset(root.xYConstructionPlane, val_mm(z))
    return root.constructionPlanes.add(_pin)


_plane = _plane_at(_bz)
# NAMED "level N outline", never "gear outline": a sketch called
# "<body> gear outline" with no body of that name is how the harness spots a
# gear that was consumed, and this level's own body is joined away on purpose.
sk = root.sketches.add(_plane)
sk.name = _onto + f" level {{_n}} outline"
poly(sk, _pts)
inp = root.features.extrudeFeatures.createInput(
    profile_of(sk), adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
inp.setDistanceExtent(False, val_mm(_t))
lvl = root.features.extrudeFeatures.add(inp).bodies.item(0)
if _bore:
    skb = root.sketches.add(_plane)
    skb.name = _onto + f" level {{_n}} bore"
    skb.sketchCurves.sketchCircles.addByCenterRadius(p3d(_cx, _cy),
                                                     mm(_bore / 2.0))
    cin = root.features.extrudeFeatures.createInput(
        profile_of(skb), adsk.fusion.FeatureOperations.CutFeatureOperation)
    cin.setDistanceExtent(False, val_mm(_t))
    cin.participantBodies = [lvl]
    root.features.extrudeFeatures.add(cin)
skh = root.sketches.add(_plane_at(_h0))
skh.name = _onto + f" level {{_n}} hub"
skh.sketchCurves.sketchCircles.addByCenterRadius(p3d(_cx, _cy), mm(_hub_r))
if _bore:
    skh.sketchCurves.sketchCircles.addByCenterRadius(p3d(_cx, _cy),
                                                     mm(_bore / 2.0))
_ring = None
for _i in range(skh.profiles.count):
    _p = skh.profiles.item(_i)
    if _p.profileLoops.count == (2 if _bore else 1):
        _ring = _p
if _ring is None:
    raise ValueError("the hub sketch did not close into a ring")
hin = root.features.extrudeFeatures.createInput(
    _ring, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
hin.setDistanceExtent(False, val_mm(_h1 - _h0))
hub = root.features.extrudeFeatures.add(hin).bodies.item(0)
tools = adsk.core.ObjectCollection.create()
tools.add(lvl)
tools.add(hub)
cjin = root.features.combineFeatures.createInput(body0, tools)
cjin.operation = adsk.fusion.FeatureOperations.JoinFeatureOperation
root.features.combineFeatures.add(cjin)
body = root.bRepBodies.itemByName(_onto)
if body is None or root.bRepBodies.count != before:
    raise ValueError(
        f"joining the new level into {{_onto}} left {{root.bRepBodies.count}} "
        f"bodies where there were {{before}} — the level and hub did not fuse "
        f"into the gear")
# THE OUTCOME, CHECKED: the level is exactly its outline times its thickness
# less the bore, and the hub adds its ring over the gap between the levels
# (its 0.5 mm into each level lies inside solid rim and adds nothing).
_lvl_v = (_shoelace(_pts) - math.pi * (_bore / 2.0) ** 2) * _t
_hub_v = math.pi * (_hub_r ** 2 - (_bore / 2.0) ** 2) * (_gap_hi - _gap_lo)
_gain = body.physicalProperties.volume * 1000.0 - _v0
if abs(_gain - (_lvl_v + _hub_v)) > 0.003 * (_lvl_v + _hub_v) + 0.5:
    raise ValueError(
        f"{{_onto}} gained {{_gain:.1f}} mm3 where the level and hub add "
        f"{{_lvl_v + _hub_v:.1f}} — the level did not build where it was drawn")
_grp = "athena_gear_%d" % _n
for key, val in (("module", _m), ("teeth", _z), ("cx", _cx), ("cy", _cy),
                 ("phase_deg", _phase), ("pressure_angle_deg", _pa),
                 ("z_lo", _bz), ("z_hi", _bz + _t), ("backlash_mm", _bl)):
    body.attributes.add(_grp, key, repr(float(val)))
print(f"DOUBLE GEAR {{_onto}}: level {{_n}} of {{_z}} teeth, module {{_m}}, "
      f"tip Ø{{2 * _radii[2]:.2f}}, z {{_bz:.2f}}..{{_bz + _t:.2f}}, on the "
      f"same axle at ({{_cx:.2f}}, {{_cy:.2f}}); hub Ø{{2 * _hub_r:.2f}} over "
      f"z {{_gap_lo:.2f}}..{{_gap_hi:.2f}}; gained {{_gain:.1f}} mm3 of "
      f"{{_lvl_v + _hub_v:.1f}}")
print("  levels now: " + ", ".join(
    f"{{int(g['teeth'])}} teeth at z {{g['z_lo']:.2f}}..{{g['z_hi']:.2f}}"
    for g in _gear_levels(body)))
_axle = {axle_into}
if _axle is not None:
    frame = root.bRepBodies.itemByName(_axle)
    if frame is None:
        raise ValueError(f"axle_into names {{_axle}}, which is not a body in "
                         f"the root")
    if not _bore:
        raise ValueError("an axle needs a bore to pass through")
    if not _solid(frame, _cx, _cy, _zm):
        raise ValueError(
            f"{{_axle}} has no axle through {{_onto}} — stand it with "
            f"[spur_gear] axle_into on the first level")
    # WHERE THE AXLE ENDS, by containment up the gear's own axis.
    _lo, _hi = _zm, max(_top, _bz + _t) + 5.0
    for _ in range(40):
        _mid = (_lo + _hi) / 2.0
        if _solid(frame, _cx, _cy, _mid):
            _lo = _mid
        else:
            _hi = _mid
    _atop = _lo
    _lo, _hi = 0.0, _bore / 2.0
    for _ in range(40):
        _mid = (_lo + _hi) / 2.0
        if _solid(frame, _cx + _mid, _cy, _zm):
            _lo = _mid
        else:
            _hi = _mid
    _ar = _lo
    _want_top = max(_top, _bz + _t) + 1.0
    if _atop < _want_top - 0.05:
        _fcount = root.bRepBodies.count
        ska = root.sketches.add(_plane_at(_atop - 0.5))
        ska.name = _onto + f" level {{_n}} axle"
        ska.sketchCurves.sketchCircles.addByCenterRadius(p3d(_cx, _cy),
                                                         mm(_ar))
        ain = root.features.extrudeFeatures.createInput(
            profile_of(ska), adsk.fusion.FeatureOperations.JoinFeatureOperation)
        ain.setDistanceExtent(False, val_mm(_want_top - _atop + 0.5))
        ain.participantBodies = [frame]
        root.features.extrudeFeatures.add(ain)
        frame = root.bRepBodies.itemByName(_axle)
        if root.bRepBodies.count != _fcount or frame is None:
            raise ValueError("the axle extension did not fuse into the frame")
        print(f"  axle Ø{{2 * _ar:.2f}} carried up from z {{_atop:.2f}} to "
              f"{{_want_top:.2f}} through the new level")
    elif not _solid(frame, _cx, _cy, _bz + _t / 2.0):
        raise ValueError(
            f"the axle does not pass through the new level at z "
            f"{{_bz:.2f}}..{{_bz + _t:.2f}}")
    _rub = _overlap_mm3(body, frame)
    if _rub > 0.01:
        raise ValueError(
            f"{{_onto}} shares {{_rub:.2f}} mm3 with {{_axle}} — the new level "
            f"is not clear of its axle and frame")
    _run = {running_clearance_mm}
    if not _above and _run > 0:
        _tb = adsk.fusion.TemporaryBRepManager.get()
        _low = _tb.copy(body)
        _shift = adsk.core.Matrix3D.create()
        _shift.translation = adsk.core.Vector3D.create(0, 0, -mm(_run - 0.01))
        _tb.transform(_low, _shift)
        _tb.booleanOperation(_low, _tb.copy(frame),
                             adsk.fusion.BooleanTypes.IntersectionBooleanType)
        if _low.volume * 1000.0 > 0.001:
            raise ValueError(
                f"the level stacked below is less than {{_run}} mm above "
                f"{{_axle}} — a moving gear must run clear of its frame")
if _mate is not None:
    _ov = _overlap_mm3(body, _mate)
    print(f"  the new level MESHES with {{_mate.name}}; teeth overlap "
          f"{{_ov:.3f}} mm3")
    if _ov > 0.01:
        raise ValueError(
            f"the new level and {{_mate.name}} share {{_ov:.2f}} mm3 — their "
            f"teeth collide as placed")
print(f"  ONE PART, ONE JOINT: file {{_onto}} as a part and [joint] it "
      f"revolute at_gear {{_onto}} — both levels turn together")
''',
    ),
    Action(
        id="motion_link",
        purpose="Tie two joints together so one moving drives the other — "
                "meshing gears, a rack and pinion, a screw and its nut.",
        planner_note="Ties two joints so one moving drives the other. Two "
                     "meshing gears are two revolute joints to the frame plus "
                     "ONE link — without it the teeth pass through each "
                     "other. Link each meshing pair once, never gears that do "
                     "not touch. Between two [spur_gear] gears leave the "
                     "values out: the ratio and direction are derived and "
                     "checked. Otherwise give value_one/value_two (deg for "
                     "revolute, mm for slider; a pinion of pitch Ø d moves a "
                     "rack pi x d mm per 360 deg).",
        expect="the design gains one motion link between the two joints; "
               "driving the first joint moves the second by the stated ratio, "
               "and two linked gears turn through a pitch without their teeth "
               "touching",
        tags=("assembly", "mechanism"),
        slots=(
            Slot("link_name", "name", "name for the motion link"),
            Slot("joint_one", "name", "the driving joint"),
            Slot("joint_two", "name", "the driven joint"),
            Slot("value_one", "coord",
                 "how far joint_one moves (deg or mm). Leave out between two "
                 "gears", required=False, default=None),
            Slot("value_two", "coord",
                 "how far joint_two moves meanwhile. Leave out between two "
                 "gears", required=False, default=None),
            Slot("reversed", "enum",
                 "yes turns joint_two the opposite way. Leave out between two "
                 "gears — it is measured", choices=("yes", "no"),
                 required=False, default=None),
        ),
        template='''\
import math
''' + GEAR_READ_FN + '''\
def _joint(name):
    for j in root.joints:
        if j.name == name:
            return j
    return None


j1, j2 = _joint({joint_one}), _joint({joint_two})
if j1 is None or j2 is None:
    raise ValueError(
        f"no joint named "
        f"{{[n for n, j in (({joint_one}, j1), ({joint_two}, j2)) if j is None]}}"
        f" — the design holds {{[j.name for j in root.joints]}}. Make each "
        f"joint with [joint] first")
if {joint_one} == {joint_two}:
    raise ValueError("a motion link ties TWO different joints together")
if root.motionLinks.itemByName({link_name}) is not None:
    raise ValueError(f"a motion link named {link_name} already exists")
_MT = adsk.fusion.JointMotionTypes
_KINDS = (None, ("revolute", _MT.RevoluteJointRotateMotionType, "deg"),
          ("slider", _MT.SliderJointSlideMotionType, "mm"))


def _kind(j):
    t = getattr(j.jointMotion, "jointType", None)
    if t in (1, 2):
        return _KINDS[t]
    raise ValueError(
        f"{{j.name}} is motion type {{t}}: a link here joins revolute and "
        f"slider joints only")


k1, k2 = _kind(j1), _kind(j2)


def _value(j):
    m = j.jointMotion
    return m.rotationValue if hasattr(m, "rotationValue") else m.slideValue


def _drive(j, v):
    m = j.jointMotion
    if hasattr(m, "rotationValue"):
        m.rotationValue = v
    else:
        m.slideValue = v


def _gear_occ(j):
    # One entry per gear LEVEL: a double gear turns two levels on one joint.
    found = []
    for occ in (j.occurrenceOne, j.occurrenceTwo):
        if occ is None:
            continue
        for b in occ.bRepBodies:
            for g in _gear_levels(b):
                found.append((occ, b, g))
    return found


_v1, _v2, _rev = {value_one}, {value_two}, {reversed}
gears = None
if _v1 is None and _v2 is None:
    g1, g2 = _gear_occ(j1), _gear_occ(j2)
    if k1[0] != "revolute" or k2[0] != "revolute" or not g1 or not g2:
        raise ValueError(
            f"value_one/value_two may be left out only between two REVOLUTE "
            f"joints that each turn a [spur_gear] gear; {joint_one} is "
            f"{{k1[0]}} with {{len(g1)}} gear level(s) and {joint_two} is "
            f"{{k2[0]}} with {{len(g2)}}. Give both values")
    # THE PAIR THAT MESHES: the same module, the same height, and centres
    # exactly m(z1 + z2)/2 apart. A double gear has two levels, and only the
    # one at the partner's height is in mesh with it.
    _pairs = []
    for _a in g1:
        for _b in g2:
            ga, gb = _a[2], _b[2]
            if abs(ga["module"] - gb["module"]) > 1e-6:
                continue
            if not (ga["z_lo"] < gb["z_hi"] - 0.01
                    and ga["z_hi"] > gb["z_lo"] + 0.01):
                continue
            d = math.hypot(ga["cx"] - gb["cx"], ga["cy"] - gb["cy"])
            want = ga["module"] * (ga["teeth"] + gb["teeth"]) / 2.0
            if abs(d - want) <= 0.05:
                _pairs.append((_a, _b))
    if not _pairs:
        ga, gb = g1[0][2], g2[0][2]
        d = math.hypot(ga["cx"] - gb["cx"], ga["cy"] - gb["cy"])
        raise ValueError(
            f"the gears on {joint_one} and {joint_two} do not mesh: no level "
            f"of one sits at the other's height at m(z1 + z2)/2 — their "
            f"centres are {{d:.2f}} mm apart. Link each MESHING pair — a "
            f"train of three is two links")
    if len(_pairs) > 1:
        raise ValueError(
            f"the gears on {joint_one} and {joint_two} mesh on {{len(_pairs)}} "
            f"levels at once, so the pair is locked unless every level has the "
            f"same ratio. Put the double gears' levels at different heights")
    gears = _pairs[0]
    ga, gb = gears[0][2], gears[1][2]
    # 360 deg of the first is z1/z2 turns of the second.
    _v1, _v2 = 360.0, 360.0 * ga["teeth"] / gb["teeth"]
elif _v1 is None or _v2 is None or _v1 == 0 or _v2 == 0:
    raise ValueError("give both value_one and value_two, neither zero")


def _real(k, v):
    return math.radians(v) if k[2] == "deg" else mm(v)


count_before = root.motionLinks.count
inp = root.motionLinks.createInput(j1, j2)
inp.motionOne = k1[1]
inp.motionTwo = k2[1]
# AS A STRING WITH ITS UNIT, so the link's parameters read "360 deg" in the
# state rather than "6.2831853 rad" — the inspector of the first live gear
# train was handed radians for a ratio it had to judge. Ten significant
# figures, because `:g`'s six turns 360 x 20/17 into 423.529 and the drive
# check below — which is what proves the ratio — holds it to 1e-4.
inp.valueOne = adsk.core.ValueInput.createByString(f"{{_v1:.10g}} {{k1[2]}}")
inp.valueTwo = adsk.core.ValueInput.createByString(f"{{_v2:.10g}} {{k2[2]}}")
inp.isReversed = (_rev == "yes") if _rev is not None else True
link = root.motionLinks.add(inp)
if link is None or root.motionLinks.count != count_before + 1:
    raise ValueError("Fusion did not add the motion link")
link.name = {link_name}
base1, base2 = _value(j1), _value(j2)


def _gap():
    return _overlap_mm3(gears[0][1], gears[1][1])


def _probe(step):
    _drive(j1, base1 + step)
    moved = _value(j2) - base2
    return moved


# DRIVEN, NEVER TRUSTED. The link is only worth anything if moving one joint
# moves the other by the ratio asked for, so the action turns the first joint
# and reads the second back — and between gears it also turns them through
# fractions of a tooth pitch and measures whether the teeth collide, which is
# the ONLY evidence of the right direction: the sign of a joint's positive
# rotation depends on which part it names first, so "external gears counter-
# rotate" does not decide isReversed on its own.
try:
    one_step = _real(k1, _v1) / 36.0
    moved = _probe(one_step)
    # THE DRIVEN JOINT HAS TO MOVE FIRST. 20260923_190310's gear-train rebuild
    # jointed a gear that would not turn at all — set to 0.1745 it read back
    # 0.0 — and the message then blamed the LINK, so the builder resent the
    # link four times. A joint that ignores its own value is fixed some other
    # way, and no link can change that.
    turned = _value(j1) - base1
    if abs(turned) < 1e-3 * abs(one_step):
        raise ValueError(
            f"{joint_one} did not turn when driven: set to "
            f"{{base1 + one_step:.4f}} it reads {{_value(j1):.4f}}. The JOINT is "
            f"stuck, not the link — something else holds that part still. "
            f"Resending the link cannot succeed: remove that joint and state it "
            f"again, or rebuild the mechanism in a new document")
    ratio_want = _real(k2, _v2) / _real(k1, _v1)
    if abs(abs(moved) - abs(one_step) * ratio_want) > 1e-4 * max(1.0, abs(one_step * ratio_want)):
        raise ValueError(
            f"driving {joint_one} by {{one_step:.4f}} moved {joint_two} by "
            f"{{moved:.4f}}, where the link asks for "
            f"{{one_step * ratio_want:.4f}} — the link does not carry the motion")
    if gears is not None:
        pitch = 2.0 * math.pi / gears[0][2]["teeth"]
        worst = {{}}
        for rev in (link.isReversed, not link.isReversed):
            link.isReversed = rev
            worst[rev] = 0.0
            for frac in (0.25, 0.5, 0.75, 1.3):
                _probe(frac * pitch)
                worst[rev] = max(worst[rev], _gap())
            if worst[rev] <= 0.01:
                break
        if link.isReversed not in worst or worst[link.isReversed] > 0.01:
            raise ValueError(
                f"turning the linked gears, their teeth collide either way "
                f"(worst {{max(worst.values()):.2f}} mm3) — the gears are not "
                f"meshed where their joints put them. Joint each gear at_gear")
finally:
    _drive(j1, base1)
print(f"motion link {link_name}: {joint_one} {{_v1:g}} {{k1[2]}} <-> "
      f"{joint_two} {{_v2:g}} {{k2[2]}}"
      f"{{', reversed' if link.isReversed else ''}}; links "
      f"{{count_before}} -> {{root.motionLinks.count}}")
if gears is not None:
    print(f"  {{gears[0][1].name}} ({{int(gears[0][2]['teeth'])}} teeth) and "
          f"{{gears[1][1].name}} ({{int(gears[1][2]['teeth'])}} teeth) turned "
          f"through 1.3 pitches together with teeth overlapping at most "
          f"{{worst[link.isReversed]:.3f}} mm3")
''',
    ),
    Action(
        id="gear_train",
        purpose="A whole working gear train in one step: meshing gears on "
                "axles, a plate under them, each gear its own part, jointed "
                "and linked.",
        planner_note="THE way to make gears that drive each other — ONE "
                     "step, never composed from [spur_gear], [joint] and "
                     "[motion_link]. State the tooth counts in the "
                     "order they mesh, the module and the face thickness; "
                     "angles_deg turns the train (the direction from each "
                     "gear to the next — leave it out for a straight line). "
                     "A DOUBLE gear (two on one axle) is lower/upper, e.g. "
                     "15, 40/15, 40/15, 40: driven through its lower gear, it "
                     "drives the next one level UP; angles_deg 60,-60,60 "
                     "lays the train in a two-wide zig-zag. IN A FULL "
                     "DESIGN (a housing, a crank on a gear, a hinged lid) "
                     "use assemble no, build the rest, then [assemble_gears]. "
                     "It sizes a plate under every gear, stands each gear on "
                     "its own axle with running clearance, grounds the "
                     "plate, files every gear as a part, joints it revolute "
                     "and links each meshing pair, and refuses a layout that "
                     "folds back on itself. The gears are named "
                     "<prefix>1..N and the plate <prefix>Frame. DO NOT BUILD "
                     "THE PLATE YOURSELF — the "
                     "train sizes it. frame_body (+ base_z_mm) puts it on a "
                     "plate you built — never a reason to compose the gears "
                     "by hand — if that plate covers every gear. ITS OWN "
                     "FINISHING PASS: the plate comes rounded and an "
                     "involute tooth is never filleted; nothing after it "
                     "may edit the parts it files, so write no fillet step.",
        expect="N gear parts and a grounded plate part, N revolute joints and "
               "N-1 motion links, every link driven through 1.3 tooth pitches "
               "without a collision and every gear clear of the plate",
        tags=("body", "assembly", "mechanism"),
        slots=(
            Slot("teeth", "toothlist",
                 "tooth count of each gear in the order they mesh, e.g. "
                 "20,30,40; a DOUBLE gear (two on one axle) is lower/upper, "
                 "e.g. 20, 40/15, 40/15, 30"),
            Slot("module_mm", "mm", "tooth size, shared by every gear"),
            Slot("thickness_mm", "mm", "face width of every gear",
                 required=False, default=6.0),
            Slot("angles_deg", "numlist",
                 "direction from each gear to the next, one fewer than the "
                 "gears; leave out for a straight line along +X",
                 required=False, default=None),
            Slot("bore_dia_mm", "mm", "axle hole in every gear",
                 required=False, default=5.7),
            Slot("center_x_mm", "coord", "X of the first gear's centre",
                 required=False, default=0.0),
            Slot("center_y_mm", "coord", "Y of the first gear's centre",
                 required=False, default=0.0),
            Slot("frame_body", "name",
                 "an existing plate to stand the gears on; leave out and one "
                 "is sized under them", required=False, default=None),
            Slot("frame_thickness_mm", "mm", "thickness of the plate built",
                 required=False, default=4.0),
            Slot("frame_corner_r_mm", "coord",
                 "corner radius of the plate built; leave out for 0.08 x its "
                 "shorter side", required=False, default=None),
            Slot("base_z_mm", "coord",
                 "the frame's top under the gears; derived for a built plate",
                 required=False, default=None),
            Slot("running_clearance_mm", "coord",
                 "gap between each gear and the plate", required=False,
                 default=0.5),
            Slot("name_prefix", "name", "gears are named <prefix>1..N",
                 required=False, default="Gear"),
            Slot("level_gap_mm", "coord",
                 "height between a double gear's two levels, filled by its hub",
                 required=False, default=1.5),
            Slot("assemble", "enum",
                 "yes files, joints and links the train now; no leaves the "
                 "gears loose so later steps can add to them, then "
                 "[assemble_gears] finishes it",
                 choices=("yes", "no"), required=False, default="yes"),
        ),
        template="",
        expand=_expand_gear_train,
    ),
    Action(
        id="assemble_gears",
        purpose="Make a design's gears move: file the frame and each gear as "
                "parts, joint every gear at its axle, link the pairs that mesh.",
        planner_note="THE LAST STEP of a design whose gears are built but not "
                     "yet parts — a [gear_train] with assemble no, or gears "
                     "placed with [spur_gear] mesh_with and [stack_gear]. "
                     "Anything that turns with a gear (a crank, a knob, a "
                     "pointer, a drum) is joined INTO that gear with "
                     "[combine] first and moves with it. The frame is "
                     "grounded; fixed_bodies are filed with it. Which pairs "
                     "mesh is read off the gears themselves.",
        expect="the frame and one part per gear, a revolute joint per gear, "
               "and a motion link for every pair that meshes, each driven "
               "through 1.3 tooth pitches without a collision",
        tags=("assembly", "mechanism"),
        slots=(
            Slot("frame_body", "name",
                 "the body the gears' axles stand on; it becomes the grounded "
                 "part"),
            Slot("gears", "namelist", "every gear body to set turning"),
            Slot("fixed_bodies", "namelist",
                 "other bodies that do not move, filed with the frame",
                 required=False, default=None),
        ),
        template="",
        expand=_expand_assemble_gears,
    ),
)

_BY_ID: dict[str, Action] = {a.id: a for a in ACTIONS}
