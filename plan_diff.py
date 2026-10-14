"""
plan_diff.py — a change to a plan, as edits, applied without a model.

A change to a built part used to go through `replan`: the planner wrote the
whole plan again, and nothing held it to the steps it was not asked to touch.
20261012_231545 asked for counterbores on a Pi 5 case's lid; two of its four
replans moved every coordinate, added standoffs and changed the case's height.
`_change_block` said "keep everything it does not touch", and a sentence in a
prompt is all it was.

So for an amendment the planner does not write a plan. It writes EDITS
against the plan it is shown, by step number, and this module applies them.
A step no edit names comes out as it went in, apart from its own number and
any "step N" it cites, which follow the renumbering. That is a property of
the code here, not a request to the model. It is Fast Apply's observation one
level up: for an edit, the thing being edited is the draft.

Four edit shapes, every step number in the plan's CURRENT numbering:

    {"op": "insert", "after": N, "step": "..."}   N = 0 puts it first
    {"op": "replace", "step": N, "with": "..."}
    {"op": "remove", "step": N}
    {"op": "parameter", "name": "...", "value_mm": 4, "description": "..."}

No model and no Fusion, like `plan_repair.py`. `apply` returns an `Amended`,
or a string saying why the edits cannot be applied; a refusal is a result
the caller reports, never a guess at what was meant.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

import plan_repair

#: More edits than this is not an amendment: it is a new plan, and `replan`
#: is the honest way to ask for one. Six covers adding a feature and its
#: parameters, or removing three features, with room for the planner to
#: adjust what the change touches.
MAX_AMEND_EDITS = 6

OPS = ("insert", "replace", "remove", "parameter")

_LEADING_NUMBER = re.compile(r"^\s*\d+\s*[.)]\s*")


@dataclass
class Amended:
    """A plan with edits applied, and what a build needs to know about them."""

    plan: dict
    #: For each step of the NEW plan, the old step number it is unchanged
    #: from, or None when it is new or replaced. `origin[j]` is step j + 1.
    origin: list[int | None]
    #: Old step number -> new step number, or None for a removed step.
    step_map: dict[int, int | None]
    #: Parameters whose value the edits set or added, by name.
    parameters: dict[str, float]
    #: One line per edit, for the user and the log.
    lines: list[str] = field(default_factory=list)

    def changed(self) -> list[int]:
        """New step numbers that are new or replaced: the builder's steps."""
        return [j + 1 for j, old in enumerate(self.origin) if old is None]

    def removed(self) -> list[int]:
        """Old step numbers the edits removed."""
        return sorted(old for old, new in self.step_map.items() if new is None)

    def first_touched(self) -> int:
        """The earliest NEW step number the edits change, or one past the end.

        A step is touched when it is new or replaced, or when it now sits
        where a removed step was. Everything before it is exactly the build
        that already exists, so this is where a build has to start.
        """
        for j, old in enumerate(self.origin):
            if old is None or old != self._kept_before(j) + 1:
                return j + 1
        return len(self.origin) + 1

    def _kept_before(self, j: int) -> int:
        """The old number of the last unchanged step before new position j."""
        return next((old for old in reversed(self.origin[:j])
                     if old is not None), 0)


def _text(value) -> str:
    return _LEADING_NUMBER.sub("", str(value or "")).strip()


def _step_number(value, top: int, *, allow_zero: bool = False) -> int | str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{value!r} is not a step number"
    if value != int(value):
        return f"{value!r} is not a whole step number"
    n = int(value)
    low = 0 if allow_zero else 1
    if not low <= n <= top:
        return (f"there is no step {n}; the plan has steps 1 to {top}"
                + (" (use 0 to insert before step 1)" if allow_zero else ""))
    return n


def validate(edits, plan: dict | None) -> list[dict] | str:
    """The edits, checked against *plan*; or why they cannot be applied."""
    steps = (plan or {}).get("steps")
    if not isinstance(steps, list) or not steps:
        return "there is no plan to amend"
    if not isinstance(edits, list) or not edits:
        return "an amendment needs at least one edit"
    if len(edits) > MAX_AMEND_EDITS:
        return (f"{len(edits)} edits is a new plan, not an amendment (the most "
                f"is {MAX_AMEND_EDITS}): replan instead")
    top = len(steps)
    out: list[dict] = []
    touched: dict[int, str] = {}
    for k, edit in enumerate(edits, start=1):
        if not isinstance(edit, dict):
            return f"edit {k} is not an object"
        op = edit.get("op")
        if op not in OPS:
            return f"edit {k} has op {op!r}; the ops are {', '.join(OPS)}"
        if op == "parameter":
            name = str(edit.get("name") or "").strip()
            value = edit.get("value_mm")
            if not re.fullmatch(r"[A-Za-z_]\w*", name):
                return f"edit {k} sets a parameter with no usable name ({name!r})"
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return f"edit {k} sets {name} to {value!r}, which is not a number of mm"
            out.append({"op": op, "name": name, "value_mm": float(value),
                        "description": str(edit.get("description") or "").strip()})
            continue
        if op == "insert":
            n = _step_number(edit.get("after"), top, allow_zero=True)
            text = _text(edit.get("step"))
            if isinstance(n, str):
                return f"edit {k} inserts after a step that does not exist: {n}"
            if not text:
                return f"edit {k} inserts an empty step"
            out.append({"op": op, "after": n, "step": text})
            continue
        n = _step_number(edit.get("step"), top)
        if isinstance(n, str):
            return f"edit {k} names a step that does not exist: {n}"
        if n in touched:
            return (f"edits {touched[n]} and {k} both change step {n}; say "
                    f"what step {n} should become in one edit")
        touched[n] = str(k)
        if op == "replace":
            text = _text(edit.get("with"))
            if not text:
                return f"edit {k} replaces step {n} with nothing; remove it instead"
            out.append({"op": op, "step": n, "with": text})
        else:
            out.append({"op": op, "step": n})
    if sum(1 for e in out if e["op"] == "remove") >= top \
            and not any(e["op"] == "insert" for e in out):
        return "these edits remove every step: that is a new design"
    return out


def apply(plan: dict | None, edits) -> Amended | str:
    """*plan* with *edits* applied, or why they cannot be.

    Never mutates *plan*. Inserts after the same step keep the order they were
    given in. Every "step N" in the plan — in the steps, the parameters and the
    design intent, the new and replaced steps included, since the planner wrote
    them against the numbering it was shown — follows the renumbering.
    """
    checked = validate(edits, plan)
    if isinstance(checked, str):
        return checked
    old_steps = [str(s) for s in plan["steps"]]
    replaced = {e["step"]: e["with"] for e in checked if e["op"] == "replace"}
    removed = {e["step"] for e in checked if e["op"] == "remove"}
    inserts: dict[int, list[str]] = {}
    for e in checked:
        if e["op"] == "insert":
            inserts.setdefault(e["after"], []).append(e["step"])

    new_steps: list[str] = []
    order: list[int | None] = []          # old index (0-based) per new step
    origin: list[int | None] = []         # old number if unchanged, else None
    lines: list[str] = []

    def put_inserts(after: int) -> None:
        for text in inserts.get(after, []):
            new_steps.append(f"{len(new_steps) + 1}. {text}")
            order.append(None)
            origin.append(None)

    put_inserts(0)
    for n, line in enumerate(old_steps, start=1):
        if n in removed:
            lines.append(f"removed step {n}: {_clip(_text(line))}")
        elif n in replaced:
            new_steps.append(f"{len(new_steps) + 1}. {replaced[n]}")
            order.append(n - 1)
            origin.append(None)
            lines.append(f"changed step {n}: {_clip(replaced[n])}")
        else:
            new_steps.append(line)
            order.append(n - 1)
            origin.append(n)
        put_inserts(n)

    out = copy.deepcopy(plan)
    plan_repair._renumber(out, order, new_steps)
    for j, old in enumerate(order):
        if old is None:
            lines.append(f"added step {j + 1}: {_clip(_text(out['steps'][j]))}")

    parameters: dict[str, float] = {}
    params = out.get("parameters")
    params = [p for p in params if isinstance(p, dict)] if isinstance(params, list) else []
    for e in checked:
        if e["op"] != "parameter":
            continue
        found = next((p for p in params if str(p.get("name")) == e["name"]), None)
        if found is None:
            params.append({"name": e["name"], "value_mm": e["value_mm"],
                           "description": e["description"] or "added by an amendment"})
            lines.append(f"added parameter {e['name']} = {e['value_mm']:g} mm")
        else:
            was = found.get("value_mm")
            found["value_mm"] = e["value_mm"]
            if e["description"]:
                found["description"] = e["description"]
            lines.append(f"{e['name']} {was:g} -> {e['value_mm']:g} mm"
                         if isinstance(was, (int, float)) and not isinstance(was, bool)
                         else f"{e['name']} set to {e['value_mm']:g} mm")
        parameters[e["name"]] = e["value_mm"]
    if parameters:
        out["parameters"] = params

    step_map: dict[int, int | None] = {n: None for n in removed}
    for j, old in enumerate(order):
        if old is not None:
            step_map[old + 1] = j + 1
    # THE STEPS THE HARNESS BUILDS ITSELF follow their steps too. A board
    # case's laid-out posts and openings carry their plan step
    # (`plan_repair._board_case_layout`); left in the old numbering, an
    # insert before them would hand each to the wrong step. One whose step
    # was removed or replaced no longer describes anything in the plan.
    kept = {n: m for n, m in step_map.items()
            if m is not None and n not in replaced}
    if isinstance(out.get("harness_actions"), list):
        out["harness_actions"] = [
            {**item, "plan_step": kept[item["plan_step"]]}
            for item in out["harness_actions"]
            if isinstance(item, dict) and item.get("plan_step") in kept]
    if isinstance(out.get("harness_after_step"), int):
        after = kept.get(out["harness_after_step"])
        if after is None:
            out.pop("harness_after_step")
        else:
            out["harness_after_step"] = after
    return Amended(plan=out, origin=origin, step_map=step_map,
                   parameters=parameters, lines=lines)


def _same_step(text: str) -> str:
    """A step as compared across two plans: no number, citations unnumbered.

    A kept step's own number and the "step N" it cites both move when a step
    is inserted before it, and neither changes what the step builds.
    """
    body = _LEADING_NUMBER.sub("", str(text or ""))
    return " ".join(plan_repair._STEP_REFS.sub(
        lambda m: m.group(1) + m.group(2) + "#", body).split())


def _harness_steps(plan: dict | None) -> set[int]:
    """The plan steps the harness lays out itself (`harness_actions`).

    A known board's case has its posts, pilots, port openings and header slot
    written by `plan_repair._board_case_layout` from the drawing, not by the
    planner: a function of the box. They are in the plan as ordinary steps so
    the build and the checks read them, and they move when the box does.
    """
    return {item["plan_step"] for item in (plan or {}).get("harness_actions") or []
            if isinstance(item, dict) and isinstance(item.get("plan_step"), int)}


def compare(old: dict | None, new: dict | None) -> Amended | str:
    """What changed from *old* to *new*, step by step, as an `Amended`.

    For a plan arrived at some other way than `apply` — the planner wrote a
    whole plan when asked for edits, or `plan_repair` moved a step after the
    edits were applied. Steps are matched by their text with numbers and
    citations set aside (`_same_step`), in order, so a step the new plan
    reworded is a changed step: that is the guarantee `apply` gives, checked
    rather than assumed. More changed steps than `MAX_AMEND_EDITS` is refused:
    it is a replan, whoever wrote it.

    THE STEPS THE HARNESS LAYS OUT DO NOT COUNT TOWARD THAT CAP, though they are
    changed steps all the same (the build makes them again). The cap is there to
    stop a planner rewriting a plan; a step whose numbers are a function of the
    box is not the planner's edit. A live amendment that switched a Pi 5 case to
    screws had one edit and was refused as "7 steps changed": the screw bosses
    grew the box 92 x 62 -> 100 x 69, and the six port openings on its outer
    walls moved with it (20261014_004308).
    """
    import difflib

    a = [str(s) for s in (old or {}).get("steps") or []]
    b = [str(s) for s in (new or {}).get("steps") or []]
    if not a or not b:
        return "there is no plan to compare"
    match = difflib.SequenceMatcher(a=[_same_step(s) for s in a],
                                    b=[_same_step(s) for s in b], autojunk=False)
    origin: list[int | None] = [None] * len(b)
    step_map: dict[int, int | None] = {n: None for n in range(1, len(a) + 1)}
    lines: list[str] = []
    edits = 0
    derived_old, derived_new = _harness_steps(old), _harness_steps(new)
    for op, i1, i2, j1, j2 in match.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                origin[j1 + k] = i1 + k + 1
                step_map[i1 + k + 1] = j1 + k + 1
            continue
        edits += max(sum(1 for n in range(i1 + 1, i2 + 1) if n not in derived_old),
                     sum(1 for n in range(j1 + 1, j2 + 1) if n not in derived_new))
        if op == "replace" and i2 - i1 == j2 - j1:
            lines += [f"changed step {i1 + k + 1}: {_clip(_text(b[j1 + k]))}"
                      for k in range(i2 - i1)]
            continue
        lines += [f"removed step {n}: {_clip(_text(a[n - 1]))}"
                  for n in range(i1 + 1, i2 + 1)]
        lines += [f"added step {j + 1}: {_clip(_text(b[j]))}"
                  for j in range(j1, j2)]
    if edits > MAX_AMEND_EDITS:
        return (f"{edits} steps changed, which is a new plan rather than an "
                f"amendment (the most is {MAX_AMEND_EDITS}): replan instead")
    parameters: dict[str, float] = {}
    was = {str(p.get("name")): p.get("value_mm")
           for p in (old or {}).get("parameters") or [] if isinstance(p, dict)}
    for p in (new or {}).get("parameters") or []:
        if not isinstance(p, dict):
            continue
        name, value = str(p.get("name")), p.get("value_mm")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if was.get(name) != value:
            parameters[name] = float(value)
            lines.append(f"{name} {was[name]:g} -> {value:g} mm"
                         if isinstance(was.get(name), (int, float))
                         else f"added parameter {name} = {value:g} mm")
    return Amended(plan=copy.deepcopy(new), origin=origin, step_map=step_map,
                   parameters=parameters, lines=lines)


def steps_naming(plan: dict | None, names) -> list[int]:
    """Step numbers whose text names any of *names* as a whole word."""
    wanted = [n for n in names if n]
    if not wanted:
        return []
    pattern = re.compile(r"(?<![\w])(?:" + "|".join(map(re.escape, wanted))
                         + r")(?![\w])")
    return [i for i, st in enumerate((plan or {}).get("steps") or [], start=1)
            if pattern.search(str(st))]


def numbered(plan: dict | None) -> str:
    """The plan's steps one per line, as the planner is shown them to edit."""
    return "\n".join(str(st) for st in (plan or {}).get("steps") or [])


def _clip(text: str, n: int = 110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"
