"""
rewind_edit.py — a change to a built part, as changes to its recipe.

REWIND.md is the design note. The recipe (`PipelineContext.recipe`) is every
catalog action a build ran, with its slots, in order. A change to the part is
a change to that list: a number on one entry, an entry added, an entry
removed. The harness then rewinds to the first entry that changed and replays
from there with no model (`pipeline._run_rewind`). This module is the first
half: the changes, checked and applied, to the recipe AND to the plan, so the
two cannot disagree afterwards.

Four kinds of change, every entry named by the number it has in
`numbered()`, which is what the agent is shown:

    {"change": "number", "entry": 2, "slot": "dia_mm", "to": 4}
    {"change": "number", "parameter": "lid_thickness", "to": 4}
    {"change": "add", "after": 2, "action": "counterbore", "slots": {...},
     "step": "[counterbore] ..."}
    {"change": "remove", "entry": 3}
    {"change": "split", "entry": 2, "centre": 2, "set": {"dia_mm": 10}}

A split takes ONE CENTRE out of a `hole` that cuts several at once and makes it
a hole of its own, with the slots in `set` changed. A bracket's two holes are one
action with one diameter, so without it "make this hole 10 mm" has nothing to
attach to: changing the number changes both, and removing and adding to get one
needs the lead to copy every other slot by hand. Nothing else moves; the hole
that is left behind keeps the other centres exactly as they were.

Every entry no change names comes out exactly as it went in, which is a
property of the code below and not a request to a model. The plan follows
through `plan_diff` (insert, replace, remove), so its numbering, the "step N"
a step cites and the `plan_step` on every entry move together.

No model and no CAD, like `plan_diff.py`. `apply` returns a `Rewound`, or a
string saying why the changes cannot be applied; a refusal is a result the
caller reports, never a guess at what was meant.

2026-12-09: "the lead" below is the pipeline's lead agent (removed
2026-11-29); the changes now come from the MCP tool `rewind`.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

import design_checks
import face_origin
import fusion_actions
import plan_diff
import program_recipe

#: More than this is not a change to a part: it is a new design, and `replan`
#: is the honest way to ask for one. The same figure as `plan_diff`'s, for the
#: same reason.
MAX_REWIND_CHANGES = 6

KINDS = ("number", "add", "remove", "split")

#: The actions a split can take a member out of, and the slot that lists the
#: rest. Only `hole` states several things at once.
SPLITTABLE = {"hole": "more_centers_mm"}

_NUMERIC_SLOTS = ("mm", "coord", "deg", "num")
_LIST_SLOTS = ("namelist", "numlist", "toothlist")


@dataclass
class Rewound:
    """A recipe and plan with changes applied, and what a replay needs."""

    recipe: list[dict]
    plan: dict
    #: Index of the first entry the changes touch. Everything before it is the
    #: same entry at the same index in the old recipe and the new one, so it
    #: is where the document has to be rewound to. Equal to the old recipe's
    #: length when the changes only add to the end.
    first: int
    #: Indexes, in the NEW recipe, of the entries the changes added or altered.
    changed: list[int]
    #: For each entry of the NEW recipe, the number it had in the list the agent
    #: was shown (1-based), or None for one the changes added. What lets a
    #: failure in the new recipe be reported in the numbers the lead knows.
    origin: list[int | None]
    #: The entries removed, as they were in the OLD recipe (index, action).
    removed: list[tuple[int, str]]
    #: One line per change, for the user and the log.
    lines: list[str] = field(default_factory=list)
    #: Notes on where the changes did not land as asked.
    notes: list[str] = field(default_factory=list)



#: HOW TO WRITE A REWIND: the one agent's `rewind` tool carries it in its
#: description (moved from the lead's prompt when the lead was removed,
#: PIPELINE_REMOVAL.md).
REWIND_PROTOCOL = """\
HOW TO WRITE A REWIND. `changes` is a list of at most 6 changes, each ONE of
four kinds. Every number is the number the action has in the list below, and
every value is in millimetres.
  {"change": "number", "entry": 3, "slot": "dia_mm", "to": 4}
  {"change": "number", "parameter": "lid_thickness", "to": 4}
  {"change": "add", "after": 3, "action": "counterbore",
   "slots": {"body_name": "Lid", "center_x_mm": 20, ...}}
  {"change": "remove", "entry": 4}
  {"change": "split", "entry": 2, "centre": 2, "set": {"dia_mm": 10}}
number  changes one slot of one action (or a parameter, by name). If that
        action's plan step states the old number, also give `step`: the plan
        line reworded with the new number.
add     puts a catalog action in after action `after` (0 puts it first),
        filling its slots exactly as the catalog lists them. `step`, the plan
        line for it ([action] marker, body, numbers), is optional: leave it
        out and the harness writes one from the slots.
remove  takes one action out; what came after it is built again without it.
split   takes ONE centre out of a `hole` that cuts several at once (`centre`
        counts them in the order the hole lists them, 1 for its own centre) and
        makes it a hole of its own, with the slots in `set` changed. Use it
        when only one of several alike holes is to change: a `number` on the
        hole changes every one of them. The others stay as they were. Do not
        also change that entry with `number` or `remove`; put it in `set`.
- When the user picked faces, the section FACES THE USER SELECTED says which
  action made each one, if the harness could tell. The change belongs to THAT
  action, and to the picked centre if it cut several: write the split for that
  centre and do not change the others.
- Change only what was asked. A resize is a `number`, not a remove and an add.
- Copy body names and numbers from the actions shown. Positions are from the
  same origin they use: a hole at (20, 10) with another 15 mm to its left is
  at (5, 10).
- A new action goes after the one that makes the body it cuts, and before the
  finishing actions (fillet, chamfer) when the finish should cover it.
- A value is a number, or an expression of the plan's PARAMETERS listed below
  ("plate_t + 1") where the slot takes a number: not the name of another
  action's slot.
- An action you leave as it is may still need a change of its own: when a
  thickness grows, an opening cut through it needs a depth to match.
- Do not remove an action that later ones depend on without changing them.
- The harness checks every change before anything runs. One it refuses comes
  back with the reason: keep every change that was right, fix only what the
  reason names, and write the list again. Do not switch to a different
  approach because one change was refused; a slot of an action you already
  have (a hole's `dia_mm`, say) is often the whole answer.
- A size the user did not give is yours to choose only where the change cannot
  be made without one; say what you chose when the harness reports back.
- A change no action in the catalog can make is a change to the program
  (`program_edit`) or a new one; a different form is a new design.
"""

def _is_step(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def infer_plan_steps(recipe: list[dict] | None) -> tuple[list[dict], int]:
    """*recipe* with an unlabelled entry given its neighbour's plan step, and how many.

    A builder that sends a batch of the same action labels some of them and
    forgets one: 20261014_000458's Pi 5 case has three fillets, the first with
    no plan step and the next two with step 18, and a recipe with ONE
    unlabelled entry is refused by `amend` and `rewind` as "not tied to a plan
    step" — on the very build they exist for.

    CONSERVATIVE ON PURPOSE. An entry takes a step only from an ADJACENT entry
    that has one AND is the same action: the next one first (the builder began
    the run unlabelled), else the one before it. A run of unlabelled entries
    takes it from whichever end of the run has a labelled neighbour. Anything
    else stays unlabelled and the recipe is still refused, because what
    belongs to what is then a guess. An inferred entry says so
    (`plan_step_inferred`). Never mutates *recipe*.
    """
    out = [dict(e) for e in recipe or []]
    count = 0

    def adopt(i: int, j: int) -> int:
        if (0 <= j < len(out) and not _is_step(out[i].get("plan_step"))
                and _is_step(out[j].get("plan_step"))
                and out[j].get("action") == out[i].get("action")):
            out[i]["plan_step"] = out[j]["plan_step"]
            out[i]["plan_step_inferred"] = True
            return 1
        return 0

    for i in range(len(out) - 1, -1, -1):       # from the entry after it
        count += adopt(i, i + 1)
    for i in range(len(out)):                   # else from the entry before it
        count += adopt(i, i - 1)
    return out, count


def _text(value) -> str:
    return " ".join(str(value or "").split())


def _clip(text: str, n: int = 70) -> str:
    text = _text(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def _shown(value) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_shown(v) for v in value) + "]"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def numbered(recipe: list[dict] | None) -> str:
    """The recipe as the agent is shown it: one numbered line per entry.

    The number is the name the agent uses in a change, so it is the entry's
    position and nothing else: it moves when an entry is added or removed,
    which is why every change is written against THIS list.
    """
    lines = []
    for n, entry in enumerate(recipe or [], start=1):
        args = entry.get("args") or {}
        body = ", ".join(f"{k}={_clip(_shown(v), 48)}" for k, v in args.items())
        step = entry.get("plan_step")
        lines.append(f"{n}. [{entry.get('action')}] {body}"
                     + (f"  (plan step {step})" if isinstance(step, int) else ""))
    return "\n".join(lines)


def with_value(args: dict, name: str, value_mm: float) -> dict:
    """A `[user_parameters]` step's slots with *name* set to *value_mm*.

    A parameters step INSIDE the replayed range would otherwise set the old
    number straight back, and the change would replay the build it replaced.
    """
    def items(raw):
        if isinstance(raw, (list, tuple)):
            return [str(x).strip() for x in raw]
        return [x.strip() for x in str(raw or "").split(",") if x.strip()]

    names, values = items(args.get("names")), items(args.get("values_mm"))
    want = design_checks._dim_name(name)
    values = [str(value_mm) if i < len(names)
              and design_checks._dim_name(names[i]) == want else v
              for i, v in enumerate(values)]
    return {**args, "names": names, "values_mm": values}


def _sets(entry: dict, name: str) -> bool:
    """Does this `[user_parameters]` entry set parameter *name*? A program
    entry sets every number its `P` states (`program_recipe.py`)."""
    if program_recipe.states(entry, name):
        return True
    if entry.get("action") != "user_parameters":
        return False
    raw = (entry.get("args") or {}).get("names")
    names = ([str(n) for n in raw] if isinstance(raw, (list, tuple))
             else [n for n in re.split(r"\s*,\s*", str(raw or "")) if n])
    want = design_checks._dim_name(name)
    return any(design_checks._dim_name(n) == want for n in names)


def _entry_number(value, top: int, what: str, *, allow_zero: bool = False) -> int | str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{what} {value!r} is not an entry number"
    if value != int(value):
        return f"{what} {value!r} is not a whole entry number"
    n = int(value)
    if not (0 if allow_zero else 1) <= n <= top:
        return (f"there is no entry {n}; the recipe has entries 1 to {top}"
                + (" (use 0 to add before entry 1)" if allow_zero else ""))
    return n


def validate(changes, recipe: list[dict] | None,
             plan: dict | None) -> list[dict] | str:
    """The changes, checked against *recipe* and *plan*; or why they cannot apply."""
    if not recipe:
        return "there is no recipe to change"
    steps = (plan or {}).get("steps")
    if not isinstance(steps, list) or not steps:
        return "there is no plan to change"
    if not isinstance(changes, list) or not changes:
        return "a change needs at least one entry in `changes`"
    if len(changes) > MAX_REWIND_CHANGES:
        return (f"{len(changes)} changes is a new design, not a change (the most "
                f"is {MAX_REWIND_CHANGES}): replan instead")
    top = len(recipe)
    params = face_origin.parameter_table(plan)
    out: list[dict] = []
    split_at: set[tuple[int, int]] = set()
    numbered_slots: set[tuple[int, str]] = set()
    removed: set[int] = set()
    for k, change in enumerate(changes, start=1):
        if not isinstance(change, dict):
            return f"change {k} is not an object"
        kind = change.get("change")
        if kind not in KINDS:
            return f"change {k} has change {kind!r}; the kinds are {', '.join(KINDS)}"
        if kind == "remove":
            n = _entry_number(change.get("entry"), top, "entry")
            if isinstance(n, str):
                return f"change {k} removes an entry that does not exist: {n}"
            if n in removed:
                return f"change {k} removes entry {n} a second time"
            removed.add(n)
            out.append({"change": kind, "entry": n})
            continue
        if kind == "add":
            n = _entry_number(change.get("after"), top, "entry", allow_zero=True)
            if isinstance(n, str):
                return f"change {k} adds after an entry that does not exist: {n}"
            action = fusion_actions.get(str(change.get("action") or ""))
            if action is None:
                return (f"change {k} adds `{change.get('action')}`, which is not in "
                        f"the catalog: use a catalog action, or say `cannot`")
            slots = change.get("slots")
            if not isinstance(slots, dict) or not slots:
                return f"change {k} adds `{action.id}` with no `slots` object"
            unknown = sorted(set(slots) - {s.name for s in action.slots})
            if unknown:
                return (f"change {k}: `{action.id}` has no slot {', '.join(unknown)}. "
                        f"Its slots are: {', '.join(s.name for s in action.slots)}")
            out.append({"change": kind, "after": n, "action": action.id,
                        "slots": dict(slots),
                        "step": plan_diff._text(change.get("step"))})
            continue
        if kind == "split":
            n = _entry_number(change.get("entry"), top, "entry")
            if isinstance(n, str):
                return f"change {k} splits an entry that does not exist: {n}"
            entry = recipe[n - 1]
            action = fusion_actions.get(str(entry.get("action") or ""))
            if entry.get("action") not in SPLITTABLE or action is None:
                return (f"change {k}: entry {n} is [{entry.get('action')}], which cuts "
                        f"one thing; only {', '.join(sorted(SPLITTABLE))} can be split. "
                        f"Change its number instead")
            centres = face_origin._centres(entry.get("args") or {}, params)
            if centres is None:
                return (f"change {k}: the centres of entry {n} cannot be read "
                        f"(a position that is not a number or a plan parameter)")
            if len(centres) < 2:
                return (f"change {k}: entry {n} has one centre, so there is nothing to "
                        f"split off; change its number instead")
            centre = change.get("centre")
            if isinstance(centre, bool) or not isinstance(centre, (int, float)) \
                    or centre != int(centre) or not 1 <= int(centre) <= len(centres):
                return (f"change {k}: `centre` must be a whole number from 1 to "
                        f"{len(centres)} (entry {n} has {len(centres)} centres, "
                        f"counted in the order it lists them)")
            centre = int(centre)
            if (n, centre) in split_at:
                return f"change {k} splits centre {centre} of entry {n} a second time"
            split_at.add((n, centre))
            setting = change.get("set")
            if not isinstance(setting, dict) or not setting:
                return (f"change {k} splits centre {centre} off entry {n} but `set` "
                        f"changes nothing: say what the new hole differs by, e.g. "
                        f"{{\"dia_mm\": 10}}")
            for name, value in setting.items():
                slot = action.slot(str(name))
                if slot is None:
                    return (f"change {k}: `{action.id}` has no slot {name!r}. Its slots "
                            f"are: {', '.join(s.name for s in action.slots)}")
                if name == SPLITTABLE[action.id]:
                    return (f"change {k}: {name} is what the split itself manages; set "
                            f"center_x_mm and center_y_mm to move the new hole")
                if value is None or isinstance(value, (bool, dict, list, tuple)):
                    return f"change {k} sets {name} to {value!r}, which is not a value"
            out.append({"change": kind, "entry": n, "centre": centre,
                        "set": dict(setting),
                        "step": plan_diff._text(change.get("step"))})
            continue
        # number
        if "parameter" in change:
            name = str(change.get("parameter") or "").strip()
            value = change.get("to")
            if not re.fullmatch(r"[A-Za-z_]\w*", name):
                return f"change {k} sets a parameter with no usable name ({name!r})"
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return f"change {k} sets {name} to {value!r}, which is not a number of mm"
            at = next((i for i, e in enumerate(recipe, start=1) if _sets(e, name)), None)
            if at is None:
                return (f"change {k}: no [user_parameters] entry sets {name}. Change "
                        f"the number on the entry that uses it instead")
            if (at, "values_mm") in numbered_slots:
                return f"change {k} sets {name} twice"
            numbered_slots.add((at, "values_mm"))
            out.append({"change": kind, "parameter": name, "to": float(value),
                        "entry": at})
            continue
        n = _entry_number(change.get("entry"), top, "entry")
        if isinstance(n, str):
            return f"change {k} changes an entry that does not exist: {n}"
        action = fusion_actions.get(str(recipe[n - 1].get("action") or ""))
        if program_recipe.is_program(recipe[n - 1]):
            return (f"change {k}: entry {n} is a [program], which has no slots. "
                    f"Change a number its P states with "
                    f"{{\"change\": \"number\", \"parameter\": name, \"to\": value}}, "
                    f"or run a changed program")
        if recipe[n - 1].get("action") == "script":
            return (f"change {k}: entry {n} is a [script], which has no slots to "
                    f"change by number. Remove it and write the new one with "
                    f"the `script` tool, or leave it")
        if action is None:
            return (f"change {k}: entry {n} is `{recipe[n - 1].get('action')}`, which "
                    f"this catalog no longer has")
        slot = action.slot(str(change.get("slot") or ""))
        if slot is None:
            return (f"change {k}: `{action.id}` (entry {n}) has no slot "
                    f"{change.get('slot')!r}. Its slots are: "
                    f"{', '.join(s.name for s in action.slots)}")
        value = change.get("to")
        if value is None or isinstance(value, (bool, dict)):
            return f"change {k} sets {slot.name} to {value!r}, which is not a value"
        if slot.kind in _NUMERIC_SLOTS and isinstance(value, (list, tuple)):
            return f"change {k}: {slot.name} is one value, not a list"
        if (n, slot.name) in numbered_slots:
            return f"change {k} sets {slot.name} on entry {n} a second time"
        numbered_slots.add((n, slot.name))
        out.append({"change": kind, "entry": n, "slot": slot.name, "to": value,
                    "step": plan_diff._text(change.get("step"))})
    numbered_entries = {c["entry"] for c in out if c["change"] == "number"}
    both = sorted(numbered_entries & removed)
    if both:
        return f"entry {both[0]} is both changed and removed; remove it, or change it"
    split_entries = {c["entry"] for c in out if c["change"] == "split"}
    clash = sorted(split_entries & (numbered_entries | removed))
    if clash:
        return (f"entry {clash[0]} is split and also changed or removed; put its "
                f"change in the split's `set`, or leave the split out")
    for c in out:
        if c["change"] == "add" and c["after"] in removed:
            return (f"a change adds after entry {c['after']}, which another change "
                    f"removes; say which entry it follows once that one is gone")
    if len(removed) >= top and not any(c["change"] == "add" for c in out):
        return "these changes remove every entry: that is a new design"
    return out


def apply(recipe: list[dict] | None, plan: dict | None, changes) -> Rewound | str:
    """*recipe* and *plan* with *changes* applied, or why they cannot be.

    Never mutates either. An added entry goes after the last entry of the PLAN
    STEP that holds the entry it names, because the recipe is in plan order
    and a step the plan says is one thing must not be split by an entry that
    belongs to another; the result says where it went when that is not where
    it was asked. The entries returned carry no `timeline_before` or `seq`
    when they are new: the replay records those as it runs them.
    """
    checked = validate(changes, recipe, plan)
    if isinstance(checked, str):
        return checked
    old = [copy.deepcopy(e) for e in recipe]
    for n, entry in enumerate(old, start=1):
        if not isinstance(entry.get("plan_step"), int) or isinstance(
                entry.get("plan_step"), bool):
            return (f"entry {n} ([{entry.get('action')}]) is not tied to a plan "
                    f"step, so the harness cannot tell what it belongs to — "
                    f"replan instead")
    top_step = len(plan["steps"])
    if any(e["plan_step"] > top_step for e in old):
        return "the recipe names a plan step the plan does not have — replan instead"
    holders: dict[int, list[int]] = {}
    for i, entry in enumerate(old):
        holders.setdefault(entry["plan_step"], []).append(i)

    removed = {c["entry"] - 1 for c in checked if c["change"] == "remove"}
    numbered_at: dict[int, list[dict]] = {}
    for c in checked:
        if c["change"] == "number":
            numbered_at.setdefault(c["entry"] - 1, []).append(c)

    lines: list[str] = []
    notes: list[str] = []
    plan_edits: list[dict] = []
    replaced: set[int] = set()
    entries: list[dict | None] = list(old)
    changed_old: set[int] = set()

    # NUMBERS
    for i, items in sorted(numbered_at.items()):
        entry = old[i]
        if program_recipe.is_program(entry):
            # A whole-design program: its stated numbers are rewritten in `P`
            # and the program runs again on replay.
            args = dict(entry.get("args") or {})
            try:
                args["code"] = program_recipe.with_params(
                    str(args.get("code") or ""),
                    {c["parameter"]: c["to"] for c in items if "parameter" in c})
            except program_recipe.ProgramError as exc:
                return f"entry {i + 1} [program]: {exc}"
            if any("parameter" not in c for c in items):
                return (f"entry {i + 1} is a [program], which has no slots; change "
                        f"a number in its P by name, or run a changed program")
            for c in items:
                lines.append(f"{c['parameter']} -> {c['to']:g} mm (entry {i + 1}, [program] P)")
                plan_edits.append({"op": "parameter", "name": c["parameter"],
                                   "value_mm": c["to"]})
            entry["args"] = args
            changed_old.add(i)
            continue
        action = fusion_actions.get(entry["action"])
        args = dict(entry.get("args") or {})
        for c in items:
            if "parameter" in c:
                args = with_value(args, c["parameter"], c["to"])
                lines.append(f"{c['parameter']} -> {c['to']:g} mm "
                             f"(entry {i + 1}, [{entry['action']}])")
                plan_edits.append({"op": "parameter", "name": c["parameter"],
                                   "value_mm": c["to"]})
            else:
                was = args.get(c["slot"])
                args[c["slot"]] = c["to"]
                lines.append(f"entry {i + 1} [{entry['action']}] {c['slot']} "
                             f"{_shown(was) if was is not None else 'unset'} -> "
                             f"{_shown(c['to'])}")
        entry["args"] = fusion_actions.normalise_args(action, args)
        texts = [c["step"] for c in items if c.get("step")]
        if texts:
            step = entry["plan_step"]
            if step in replaced:
                return (f"two changes give step {step} a new line; say what step "
                        f"{step} should read as in one")
            replaced.add(step)
            plan_edits.append({"op": "replace", "step": step, "with": texts[-1]})
        elif not any("parameter" in c for c in items):
            notes.append(f"plan step {entry['plan_step']} still reads as it did; "
                         f"its number changed on entry {i + 1}")
        changed_old.add(i)

    # SPLITS. A member of an entry that cuts several things at once becomes an
    # entry of its own, carrying every other slot as it was. The entry that
    # stays keeps the remaining centres, in their order; if none remain, the
    # first split-out takes its place.
    params = face_origin.parameter_table(plan)
    split_new: dict[int, list[dict]] = {}
    for c in checked:
        if c["change"] == "split":
            split_new.setdefault(c["entry"] - 1, []).append(c)
    for i, items in sorted(split_new.items()):
        entry = old[i]
        action = fusion_actions.get(entry["action"])
        args = dict(entry.get("args") or {})
        centres = face_origin._centres(args, params)
        taken = {c["centre"] - 1: c for c in items}
        keep = [ctr for j, ctr in enumerate(centres) if j not in taken]

        def pair(ctr):
            return {"center_x_mm": ctr[0], "center_y_mm": ctr[1]}

        group: list[dict] = []
        if keep:
            rest = {k: v for k, v in args.items() if k != SPLITTABLE[entry["action"]]}
            if 0 in taken:      # the first centre left: the next one is now first
                rest.update(pair(keep[0]))
            if len(keep) > 1:
                rest[SPLITTABLE[entry["action"]]] = ",".join(
                    f"{v:g}" for ctr in keep[1:] for v in ctr)
            entry["args"] = fusion_actions.normalise_args(action, rest)
            group.append(entry)
        for n, j in enumerate(sorted(taken)):
            made = {k: v for k, v in args.items() if k != SPLITTABLE[entry["action"]]}
            made.update(pair(centres[j]))
            made.update(taken[j]["set"])
            if not keep and n == 0:
                new = entry
            else:
                new = {k: v for k, v in entry.items()
                       if k not in ("args", "timeline_before", "seq", "params_before")}
            new["args"] = fusion_actions.normalise_args(action, made)
            group.append(new)
            c = taken[j]
            shown = ", ".join(f"{key} {_shown(args.get(key)) if args.get(key) is not None else 'unset'}"
                              f" -> {_shown(value)}" for key, value in c["set"].items())
            lines.append(f"entry {i + 1} [{entry['action']}]: centre {c['centre']} "
                         f"({_shown(centres[j][0])}, {_shown(centres[j][1])}) is now a "
                         f"{entry['action']} of its own; {shown}")
        split_new[i] = group
        step = entry["plan_step"]
        texts = [c["step"] for c in items if c.get("step")]
        if texts:
            if step in replaced:
                return (f"two changes give step {step} a new line; say what step "
                        f"{step} should read as in one")
            replaced.add(step)
            plan_edits.append({"op": "replace", "step": step, "with": texts[-1]})
        else:
            notes.append(f"plan step {step} still reads as it did; entry {i + 1} was "
                         f"split into {len(group)} entries")
        changed_old.add(i)

    # REMOVES
    for i in sorted(removed):
        entry = old[i]
        lines.append(f"removed entry {i + 1} [{entry['action']}]")
        entries[i] = None
        step = entry["plan_step"]
        if all(j in removed for j in holders[step]):
            plan_edits.append({"op": "remove", "step": step})
        else:
            notes.append(f"plan step {step} still names the entry removed at "
                         f"{i + 1}; its other entries remain")

    # ADDS. Each is placed, and numbered among the adds after the same plan
    # step, before anything is renumbered.
    adds_at: dict[int, list[dict]] = {}
    per_step: dict[int, int] = {}
    for c in checked:
        if c["change"] != "add":
            continue
        n = c["after"]
        if n == 0:
            anchor, position = 0, 0
        else:
            anchor = old[n - 1]["plan_step"]
            position = max(holders[anchor]) + 1
            if position != n:
                notes.append(f"added `{c['action']}` goes after entry {position}, the "
                             f"end of plan step {anchor}, not after entry {n}")
        per_step[anchor] = per_step.get(anchor, 0) + 1
        if not c["step"]:
            # THE PLAN LINE IS OPTIONAL: the harness can write one from the
            # action and its slots, in the plan's own `[action] ...` form, and a
            # change that was right should not be refused for the line.
            c = {**c, "step": f"[{c['action']}] " + ", ".join(
                f"{key}={_shown(value)}" for key, value in c["slots"].items())}
            notes.append(f"wrote the plan line for the added `{c['action']}` "
                         f"from its slots")
        adds_at.setdefault(position, []).append(
            {**c, "anchor": anchor, "nth": per_step[anchor]})
        plan_edits.append({"op": "insert", "after": anchor, "step": c["step"]})

    amended = plan_diff.apply(plan, plan_edits) if plan_edits else None
    if isinstance(amended, str):
        return amended

    new_plan = amended.plan if amended else copy.deepcopy(plan)
    step_map = amended.step_map if amended else {n: n for n in range(1, top_step + 1)}

    result: list[dict] = []
    origin: list[int | None] = []
    changed_new: list[int] = []
    removed_info = [(i, old[i]["action"]) for i in sorted(removed)]

    def put_adds(position: int) -> None:
        for c in adds_at.get(position, []):
            step = (step_map[c["anchor"]] if c["anchor"] else 0) + c["nth"]
            action = fusion_actions.get(c["action"])
            changed_new.append(len(result))
            origin.append(None)
            result.append({"action": c["action"], "plan_step": step,
                           "args": fusion_actions.normalise_args(
                               action, dict(c["slots"]))})
            lines.append(f"added [{c['action']}] as plan step {step}: "
                         f"{_clip(c['step'], 90)}")

    put_adds(0)
    for i, entry in enumerate(entries):
        if entry is not None:
            mapped = step_map.get(entry["plan_step"])
            if mapped is None:
                return (f"entry {i + 1} belongs to plan step {entry['plan_step']}, "
                        f"which the changes remove")
            # A split entry is several, all of them the lead's entry `i + 1`.
            for member in split_new.get(i, [entry]):
                member["plan_step"] = mapped
                if i in changed_old:
                    changed_new.append(len(result))
                origin.append(i + 1)
                result.append(member)
        put_adds(i + 1)

    first = min(list(changed_old | removed) + list(adds_at) or [len(old)])
    return Rewound(recipe=result, plan=new_plan, first=first, changed=changed_new,
                   origin=origin, removed=removed_info, lines=lines, notes=notes)
