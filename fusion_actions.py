"""The catalog of build actions: what this system knows how to make.

Each action is one operation of Intuition CAD's own CAD kernel
(`kernel/athena_kernel/ops.py`): `render` turns an action and its slot values
into ONE call, `ops.<id>(slot=literal, ...)`. Fusion 360, which each action
also had a script template for, was removed on 2026-11-11 (CAD_BACKEND.md
section 11); the history below is why the catalog exists at all.

`geometryAgent` had been handed ~590 lines of cheatsheet and asked to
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
      ``line``  one line of structured text a kernel operation reads itself
                (a revision, a list of mates): up to 400 characters, rendered
                as a repr'd string and never code, refused with a newline.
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
    #: A slot only Intuition CAD's own CAD kernel understands (Fusion is frozen, so a
    #: new capability on an old action is a new slot that Fusion refuses and
    #: never lists). Fusion's template never reads it.
    kernel_only: bool = False
    #: Required on Fusion, omitted on the kernel when a kernel-only slot says
    #: the same thing another way (`open_face` or `open_faces`). The operation
    #: itself refuses a call that gives neither.
    kernel_optional: bool = False
    #: The value a REPLAY gives a required slot that a recipe saved before the
    #: slot became required does not carry. Never offered to a new call: a
    #: fit-deciding number has no default (2026-11-26: both typed hinged-box
    #: runs took the 0.35 mm-per-side default and failed a 0.2–0.5 mm
    #: diametral pin fit), but a design saved with the old default must still
    #: open as the part it was.
    replay_default: object = None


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

    if slot.kind == "line":
        text = " ".join(str(value).split())
        if not text:
            raise ActionError(f"`{slot.name}` is empty ({slot.describe}).")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(value).strip()
               if ch not in "\t"):
            raise ActionError(f"`{slot.name}` contains a newline or a control "
                              f"character. It is one line.")
        if len(text) > 400:
            raise ActionError(f"`{slot.name}` is {len(text)} characters; one "
                              f"line of 400 at most.")
        return repr(text)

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
    # A joint named by role, which says which part moves (2026-11-26).
    "moving": "component_one", "fixed": "component_two",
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


def render(action: Action, args: dict, replay: bool = False) -> str:
    """The kernel call for *action* with *args* filled in.

    Raises ActionError with a message written FOR THE BUILDER — it is handed
    straight back as the step's failure, and the builder's next move depends on
    knowing which slot was wrong and what it wanted.

    *replay* is for a recipe entry already saved: a required slot it lacks is
    given the slot's `replay_default`, the default it was built with.
    """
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
            values[slot.name] = _render_value(slot, args[slot.name])
        elif replay and slot.replay_default is not None:
            values[slot.name] = repr(slot.replay_default)
        elif slot.required and not slot.kernel_optional:
            missing.append(f"{slot.name} ({slot.describe})")
        else:
            values[slot.name] = repr(slot.default)
    if missing:
        raise ActionError(f"`{action.id}` is missing: " + "; ".join(missing))

    if action.id in KERNEL_PORTED or action.expand is None:
        return _kernel_call(action, values)
    return _kernel_macro(action, values)


#: The actions Intuition CAD's own kernel can perform (`kernel/athena_kernel/ops.py`).
#:
#: On the kernel backend THIS is the catalog: `ids()`, `get()` and all three
#: views show these and nothing else, so a plan cannot name an action the
#: kernel has not got, the gate blocks one that does, and the builder is never
#: shown a slot list it cannot use. It grows as the actions are ported, and
#: `tests/test_kernel.py` holds it equal to what the running kernel reports.
KERNEL_PORTED = frozenset({
    "user_parameters", "extrude_rectangle", "shell_body",
    "sweep", "extrude_profile", "revolve_section", "loft_sections", "drill",
    "mirror", "transform", "primitive", "scale_body", "helix", "split",
    "pattern_along", "offset_body", "thicken",
    "draft", "text_on_face",
    "fillet_edges", "chamfer_edges", "hole", "cut_pocket",
    "combine", "delete_bodies",
    "revolve_outline", "extrude_outline",
    "extrude_polygon", "extrude_ellipse", "loft", "rod", "face_pocket",
    "counterbore", "slot_cut", "groove", "pattern_circular",
    "pattern_rectangular",
    "flute_band", "perforate_surface", "radial_ribs", "angled_cut",
    "emboss_text",
    "make_component", "unfile_component", "joint", "joint_limit",
    "pin_socket", "hinge",
    "spur_gear", "stack_gear", "motion_link", "gear_train", "assemble_gears",
    "place_part",
})


#: Arguments the harness fills in itself when it renders an action for the
#: kernel, so the operation has them and the action has no slot for them.
KERNEL_INJECTED = {"place_part": ("spec",)}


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
    if action.id == "place_part":
        args += ", spec=" + repr(_part_spec(values))
    return f"ops.{action.id}({args})"


def _part_spec(values: dict[str, str]) -> dict:
    """`place_part`'s entry as numbers: the kernel holds no parts library, so
    the id and revision are resolved HERE, and a recipe step that names a
    revision the library no longer has fails at render, by name."""
    import ast as _ast

    import parts_library
    raw = {k: _ast.literal_eval(v) for k, v in values.items()}
    if str(raw.get("part_id", "")).startswith("component:"):
        # A project component (`components.py`): its solid is the BREP its
        # chat published, in the project folder the pipeline is pointed at.
        import components
        import pipeline
        if raw.get("length_mm") is not None:
            raise ActionError("a component has no length: leave length_mm out")
        try:
            return components.solid_spec(pipeline._project_folder, raw["part_id"], raw["revision"])
        except components.ComponentError as exc:
            raise ActionError(str(exc)) from None
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", str(raw.get("part_id", ""))):
        raise ActionError(f"`part_id` is a library id as `part` gives it, or component:<id>; "
                          f"{raw.get('part_id')!r} is neither")
    try:
        return parts_library.solid_spec(raw["part_id"], raw["revision"],
                                        raw.get("length_mm"))
    except parts_library.PartError as exc:
        raise ActionError(str(exc)) from None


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
    return tuple(a for a in ACTIONS if kernel_has(a))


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
             "builder runs these actions and writes no CAD code, so a step "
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
        elif slot.kernel_optional:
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


#: Where each action finds what it works on. This was read off each action's
#: Fusion template (`root.bRepBodies`, `occurrences`, `joints.add`) until
#: Fusion was removed (CAD_BACKEND.md section 11); the answers are stated here
#: unchanged, so the gate's filing-order findings say what they said. On the
#: kernel a filed body is still reachable by name, so a `(root)` action after
#: filing costs a replan, never a wrong part (CLAUDE.md, the kernel section).
#: An action not named here creates its own body: `new`.
_SCOPES = {
    "make_component": "door", "unfile_component": "door",
    "joint": "part",
    "joint_limit": "joint", "hinge": "joint", "motion_link": "joint",
    **{i: "root" for i in (
        "extrude_rectangle", "extrude_polygon", "shell_body", "fillet_edges",
        "chamfer_edges", "hole", "cut_pocket", "slot_cut", "groove",
        "flute_band", "counterbore", "combine", "delete_bodies",
        "pattern_rectangular", "pin_socket", "rod", "face_pocket",
        "emboss_text", "pattern_circular", "perforate_surface", "radial_ribs",
        "angled_cut", "spur_gear", "stack_gear")},
}


def action_scope(action: "Action") -> str:
    """`new` / `root` / `part` / `joint` / `door`; see `_SCOPES`."""
    return _SCOPES.get(action.id, "new")


def _applied_defaults(action: "Action") -> str:
    """The optional slots this action fills in for itself, as `name=value`.

    A DEFAULT IS EXACTLY "WHAT THE ACTION ALREADY DOES FOR YOU", which is the
    one thing a reviewer kept asking a planner to add by hand. All three of
    20260911_152344's verdicts objected that "the hinge is created with no
    clearance ... add a 0.35 mm clearance per side", and `hinge`'s own
    `clearance_mm` slot defaulted to 0.35 — the same number. The planner
    complied twice on a plan that was already correct. (Since 2026-11-26 a
    fit has no default at all, so the clearance is required and not listed.)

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
    if any(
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
#: (text wrapped onto a curved face, a cut on a revolved side; a helical
#: thread was one until [helix], 2026-11-11) — not a real action id. `focus_from_plan` already drops anything
#: outside `_BY_ID` on its own, so this needs no special-casing there; the
#: one place it matters is `_action_findings` in design_checks.py, which must
#: not read it as an INVENTED action rather than a deliberate opt-out.
MANUAL_MARKER = "manual"


def get(action_id: str) -> Action | None:
    action = _BY_ID.get(action_id)
    if action is None:
        return None
    return action if kernel_has(action) else None


def ids() -> list[str]:
    return [a.id for a in available()]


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

#: The most bodies one `delete_bodies` call may remove.
#:
#: The action iterates a FIXED list and so cannot run away whatever this is —
#: the cap is the second line, not the first. What it catches is a caller that
#: has lost track of what it is removing, and it is set well above anything the
#: record has ever wanted deleted at once (the largest teardown in the logs
#: names three bodies).
MAX_DELETE_BODIES = 64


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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        id="primitive",
        purpose="A sphere, a cone (or frustum) or a torus: a new body, or "
                "joined to or cut from one. Knobs, domes, ball ends, "
                "countersinks, tapers, O-ring grooves, rings.",
        planner_note="sphere: centred on the point, dia_mm across. cone: its "
                     "base circle (dia_mm) centred on the point, rising "
                     "height_mm along the axis to top_dia_mm (0 is a point). "
                     "torus: centred on the point, round the axis; dia_mm is "
                     "across the ring's CENTRE LINE and tube_dia_mm across the "
                     "tube. operation join or cut acts on the existing body "
                     "named body_name. A hemisphere is a sphere then [split].",
        expect="a PrimitiveFeature; the body weighs its arithmetic volume",
        tags=("primitive", "body", "revolve"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join it to or cut it from"),
            Slot("shape", "enum", "which solid",
                 choices=("sphere", "cone", "torus")),
            Slot("dia_mm", "mm", "sphere: its diameter; cone: the base; "
                 "torus: across the ring's centre line"),
            Slot("center_x_mm", "coord", "the centre (cone: of its base): x",
                 required=False, default=0.0),
            Slot("center_y_mm", "coord", "...y", required=False, default=0.0),
            Slot("center_z_mm", "coord", "...z", required=False, default=0.0),
            Slot("axis", "enum", "cone and torus: the axis they are round",
                 choices=("x", "y", "z"), required=False, default="z"),
            Slot("height_mm", "mm", "cone: base to top along the axis",
                 required=False, default=None),
            Slot("top_dia_mm", "coord", "cone: the top's diameter, 0 for a "
                 "point", required=False, default=0.0),
            Slot("tube_dia_mm", "mm", "torus: the tube's diameter",
                 required=False, default=None),
            Slot("operation", "enum", "new body, or join onto / cut out of "
                 "the existing body_name", choices=("new", "join", "cut"),
                 required=False, default="new"),
        ),
        template="",
    ),
    Action(
        id="scale_body",
        purpose="Make a body bigger or smaller: by one factor, or by a "
                "factor per axis, about a point. In place, or as a scaled "
                "copy.",
        planner_note="factor scales every axis alike (exact); factor_x / "
                     "factor_y / factor_z stretch one axis at a time (an "
                     "axis left out keeps its size; circles become ellipses). "
                     "Give one form, not both. It scales about the middle of "
                     "the body's box unless about_x/y/z_mm is given. Every "
                     "size scales with it, holes and walls included: to keep "
                     "a hole's size, cut it after the scale.",
        expect="a ScaleFeature; the body weighs its old volume times the "
               "factors",
        tags=("scale", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name", "the body to scale"),
            Slot("factor", "num", "one factor for every axis (2 doubles it)",
                 required=False, default=None),
            Slot("factor_x", "num", "the factor along x", required=False,
                 default=None),
            Slot("factor_y", "num", "the factor along y", required=False,
                 default=None),
            Slot("factor_z", "num", "the factor along z", required=False,
                 default=None),
            Slot("about_x_mm", "coord", "the point that stays put: x "
                 "(default the middle of the body's box)", required=False,
                 default=None),
            Slot("about_y_mm", "coord", "...y", required=False, default=None),
            Slot("about_z_mm", "coord", "...z", required=False, default=None),
            Slot("copy_as", "name", "make the scaled copy under this name "
                 "and keep the original", required=False, default=None),
        ),
        template="",
    ),
    Action(
        id="helix",
        purpose="A section carried round a helix: a spring, a coil, a screw "
                "thread, a worm, an auger flight. A new body, or joined to or "
                "cut from one.",
        planner_note="The helix starts at start_x/y/z_mm on the axis and "
                     "climbs pitch_mm per turn for `turns` turns; the "
                     "section's centre runs radius_mm from the axis. The "
                     "section lies in the plane through the axis: a circle "
                     "(a spring's wire) or a square of profile_size_mm, or a "
                     "60-degree TRIANGLE whose base (profile_size_mm, along "
                     "the axis) faces the axis and whose tip points away; its "
                     "base is 0.433 x profile_size_mm inside radius_mm and its "
                     "tip as far outside. AN EXTERNAL THREAD: a [rod] at the "
                     "root diameter, then a triangle helix JOINED with "
                     "radius_mm = root radius + 0.3 x profile_size_mm, so the "
                     "base sits just INSIDE the rod (a base that only touches "
                     "it is refused). AN INTERNAL THREAD (a nut, a screw "
                     "cap): a hole at the root diameter, then a triangle "
                     "helix CUT with the same radius_mm, so its tips cut into "
                     "the wall. "
                     "profile_size_mm a little under the pitch; the pitch "
                     "must be larger than it.",
        expect="a HelixFeature; the coil weighs its section's area times "
               "the length its centroid travels",
        tags=("helix", "sweep", "body"),
        kernel_only=True,
        slots=(
            Slot("body_name", "name",
                 "the new body, or the body to join it to or cut it from"),
            Slot("radius_mm", "mm", "from the axis to the section's centre"),
            Slot("pitch_mm", "mm", "how far it climbs per turn"),
            Slot("turns", "num", "how many turns (need not be whole)"),
            Slot("profile", "enum", "the section", choices=(
                "circle", "square", "triangle"), required=False,
                default="circle"),
            Slot("profile_size_mm", "mm", "circle: its diameter; square: its "
                 "side; triangle: its base along the axis"),
            Slot("start_x_mm", "coord", "where the helix starts, on its axis: "
                 "x", required=False, default=0.0),
            Slot("start_y_mm", "coord", "...y", required=False, default=0.0),
            Slot("start_z_mm", "coord", "...z", required=False, default=0.0),
            Slot("axis", "enum", "the axis it climbs", choices=("x", "y", "z"),
                 required=False, default="z"),
            Slot("hand", "enum", "right- or left-handed", choices=(
                "right", "left"), required=False, default="right"),
            Slot("operation", "enum", "new body, or join onto / cut out of "
                 "the existing body_name", choices=("new", "join", "cut"),
                 required=False, default="new"),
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
        id="place_part",
        purpose="Put a real part from the parts library (a screw, nut or "
                "washer), or a component this project designed (an Arduino, "
                "a fan), in the design, positioned by what it goes against: "
                "its solid is built from the library's sourced numbers, or is "
                "the component's own published solid.",
        planner_note="Look the part up with `part` first and copy its id and "
                     "its revision EXACTLY. mates is one line: interface="
                     "Body:selector pairs separated by ';'. A screw or nut "
                     "needs TWO: a seat (the flat face it rests on) and an "
                     "axis (the hole or cylinder it lines up with), e.g. "
                     "`head_seat=Plate:faces(normal=\"+z\", at=\"max z\"); "
                     "shank=Plate:faces(kind=\"cylinder\", dia=3.4)`. Each "
                     "selector must match exactly ONE face. Interfaces: a "
                     "screw has head_seat and shank; a nut has bore, seat "
                     "and seat_top; a washer the same. A screw takes "
                     "length_mm (chosen per use). role reference is for "
                     "checking the fit and is not exported; component is a "
                     "part of the product. The mates that do not fix the "
                     "part, or that disagree, are refused and nothing "
                     "changes. A placed part is checked with the `fit` "
                     "measurement (overlap with the design, clearance, "
                     "depth in the hole).",
        expect="a PlaceFeature; a new body named result_name, the library "
               "part with its seat on the face and its axis on the hole's",
        tags=("part", "library", "body"),
        kernel_only=True,
        slots=(
            Slot("part_id", "line", "the library entry's id, as `part` gives "
                 "it (\"iso-4762-m3\"), or a project component as "
                 "`component` gives it (\"component:arduino-uno\")"),
            Slot("revision", "line", "that entry's revision, copied exactly "
                 "from `part`; a recipe step names the revision it was built "
                 "against"),
            Slot("result_name", "name", "the placed part's body name"),
            Slot("mates", "line", "interface=Body:selector; interface="
                 "Body:selector (a seat and an axis)"),
            Slot("role", "enum", "reference (for fit, not exported) or "
                 "component (a part of the product)",
                 choices=("reference", "component"), required=False,
                 default="reference"),
            Slot("length_mm", "mm", "a screw's length, from under the head "
                 "to the tip; leave out for a nut or washer",
                 required=False, default=None),
            Slot("spin_deg", "deg", "turn the part about its own axis "
                 "(a hex nut's orientation)", required=False, default=0.0),
        ),
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
    ),
    Action(
        id="loft",
        purpose="Blend between two round sections at different heights — a "
                "shape whose section changes, like a neck or a flared foot.",
        planner_note="A STRAIGHT-SIDED CONE FRUSTUM, and nothing more. Two "
                     "circles on parallel planes blend with a RULED side — "
                     "this template asserts its own volume against "
                     "pi/3 x h x (r1^2 + r1 r2 + r2^2) and raises when the "
                     "body is not that shape — so it makes exactly what a "
                     "two-station `revolve_outline` makes. It builds the "
                     "frustum BETWEEN TWO HEIGHTS (`base_z_mm`), so it is the "
                     "action for a piece that stacks — a neck standing on a "
                     "body, a flared foot under one. Overlap what it sits on "
                     "rather than merely touching it, or the join leaves two "
                     "bodies. If the side must not be straight, that is "
                     "`revolve_outline`, which curves any run between its "
                     "stations. State both diameters and the height between "
                     "them.",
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
        template="",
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
        template="",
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
        template="",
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
            # WHICH PART MOVES WAS NOT SAID (2026-11-26): "the first part" and
            # "the second part" let a research run declare two arm joints
            # backwards, and five robot-arm items failed on it. The kernel
            # turns component_one about the axis; the slot says so.
            Slot("component_one", "name",
                 "the part that MOVES (the lid, the arm link, the drawer); "
                 "`moving` is accepted for it"),
            Slot("component_two", "name",
                 "the part it moves RELATIVE TO (the base, the link below, "
                 "the cabinet); `fixed` is accepted for it"),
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
        template="",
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
        template="",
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
                 "difference, not a diameter one, so the diametral fit is twice "
                 "it. No default: state the fit the brief or the printer needs "
                 "(0.2 is an FDM slip fit; see ASSEMBLY_FIT)",
                 replay_default=0.2),
        ),
        template="",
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
        template="",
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
                     "with the LID's component FIRST (a joint turns its "
                     "first part, so naming the base first inverts "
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
            Slot("clearance_mm", "mm", "per SIDE between pin and bore, a "
                 "RADIUS difference: the diametral fit is twice it. No default: "
                 "state the fit the brief or the printer needs (0.35 is "
                 "ASSEMBLY_FIT's free fit)", replay_default=0.35),
            Slot("gap_mm", "mm", "between knuckles, and knuckle to the other "
                 "part", required=False, default=0.4),
            Slot("wall_mm", "mm", "the wall on the hinge side; each leaf sinks "
                 "half of it", required=False, default=2.0),
            Slot("pin_name", "name", "name for the pin body",
                 required=False, default="HingePin"),
        ),
        template="",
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
        template="",
    ),
    Action(
        id="revolve_outline",
        purpose="Revolve an arbitrary half-profile — any number of (radius, "
                "height) stations, straight or CURVED between them — into a "
                "solid of revolution.",
        planner_note="THE ACTION FOR A SILHOUETTE THAT IS BOTH STEPPED AND "
                     "CURVED, which is most real vessels and was until now "
                     "not expressible with a single frustum or a single "
                     "curve from foot to rim: a contour bottle — "
                     "heel, swelling belly, waist, shoulder, neck, lip — is "
                     "one run of stations. State the stations as "
                     "`radius,height; radius,height; ...` in mm, from the "
                     "FOOT upward, with the height as the real height above "
                     "the table: the action puts them the right way up, which "
                     "is the sign convention that built a water bottle inside "
                     "out. Put a THIRD number on a station to CURVE the run "
                     "between it and the next one — that number is the bulge "
                     "in mm, how far the middle of the run stands off the "
                     "straight line joining the two, POSITIVE swelling "
                     "outward and NEGATIVE waisting in. State "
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
        template="",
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
    ),
)

_BY_ID: dict[str, Action] = {a.id: a for a in ACTIONS}
