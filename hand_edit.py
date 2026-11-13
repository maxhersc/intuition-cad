"""Edits the person makes by hand, on the same recipe the agent edits.

FRONTIER.md section 6.10, step 3: in Cursor you still type code, and in a CAD
editor you still drag a dimension. A hand edit is not a second mechanism. It is
a list of `rewind_edit` changes, so it is applied the way an agent's rewind is
(the recipe changed, rewound to the first entry that changed, replayed with no
model, every guard run, the part put back if an entry cannot be built) and
recorded the way one is (`edit_record`: a diff the user accepts, rejects or
undoes). Five hand edits:

  parameter  set a user parameter's value (`{"change": "number", "parameter"}`)
  slot       set one numeric slot of one recipe action, which is what dragging
             a dimension on the part changes (`{"change": "number", "entry"}`;
             the size and sign guard is `face_edit`'s, not a second copy)
  move       move a body by a vector, as a `transform` action added to the end
             of the recipe
  rotate     turn a body about the x, y or z axis through a point, likewise
  remove     delete a body, as a `delete_bodies` action added to the end of the
             recipe (PROJECTS.md, 1): exact and undoable, where dropping the
             actions that made it would be a guess about what else they touched

The pure functions (`parameter`, `slot`, `move`, `rotate`) return a `Plan` or a
string saying why the edit cannot be made: a refusal is words, and nothing has
been touched. `serve` is the one entry point that touches the part, and it takes
the pipeline module as an argument, as `face_edit.serve` does, so this module
imports nothing from it and the arithmetic is testable without a CAD.

Placing a library part by mate is not here (FRONTIER.md 6.9); neither is
dragging on the part, which is the app's.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import edit_record
import face_edit
import face_origin
import fusion_actions
import rewind_edit

KINDS = ("parameter", "slot", "move", "rotate", "remove")

#: A hand edit that moves a body further than this, or turns it more than a full
#: turn, is a slip of a digit, not a placement.
MAX_MOVE_MM = 10000.0
MAX_TURN_DEG = 360.0


@dataclass
class Plan:
    """A hand edit, as `rewind_edit` changes and the words that say them."""

    changes: list
    #: One clause per number set, for the user and for the instruction.
    said: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def instruction(self) -> str:
        return "By hand: " + "; ".join(self.said)


@dataclass
class Result:
    """What a hand edit did, for the bridge: whether, and a sentence to show."""

    ok: bool
    message: str
    kind: str = ""
    #: The id of the edit that was recorded, for Accept and Reject.
    edit: str = ""


def _number(value, what: str) -> float | str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        return f"{what} must be a number, not {value!r}"
    return round(float(value), 4)


def _checked(recipe, plan, changes, said, notes=()) -> Plan | str:
    """The `Plan` once `rewind_edit` accepts the changes, else its refusal."""
    applied = rewind_edit.apply(recipe, plan, changes)
    if isinstance(applied, str):
        return applied
    return Plan(changes=changes, said=list(said), notes=list(notes))


# ── a parameter, and a slot ────────────────────────────────────────────────

def parameter(recipe: list[dict] | None, plan: dict | None, name, value) -> Plan | str:
    """Set the user parameter *name* to *value* mm."""
    new = _number(value, "a parameter's value")
    if isinstance(new, str):
        return new
    name = str(name or "").strip()
    was = face_origin.parameter_table(plan).get(name)
    if was is not None and abs(was - new) < 1e-9:
        return f"{name} is already {new:g} mm"
    return _checked(recipe, plan, [{"change": "number", "parameter": name, "to": new}],
                    [f"{name} {'unset' if was is None else f'{was:g}'} -> {new:g} mm"])


def slot(recipe: list[dict] | None, plan: dict | None, entry, name, value) -> Plan | str:
    """Set the numeric slot *name* of recipe entry *entry* (1-based) to *value*."""
    new = _number(value, "a dimension")
    if isinstance(new, str):
        return new
    if isinstance(entry, bool) or not isinstance(entry, int) \
            or not 1 <= entry <= len(recipe or []):
        return (f"there is no entry {entry!r}; the recipe has entries 1 to "
                f"{len(recipe or [])}")
    action = fusion_actions.get(str(recipe[entry - 1].get("action") or ""))
    found = action.slot(str(name or "")) if action is not None else None
    if found is None:
        return (f"entry {entry} ([{recipe[entry - 1].get('action')}]) has no slot "
                f"{name!r}" + (f"; its slots are {', '.join(s.name for s in action.slots)}"
                               if action is not None else ""))
    if found.kind not in rewind_edit._NUMERIC_SLOTS:
        return f"{found.name} of entry {entry} is not a number, so it cannot be dragged"
    params = face_origin.parameter_table(plan)
    out = face_edit._Edits(recipe, params)
    was = face_origin._num(out.args(entry).get(found.name), params)
    if was is not None and abs(was - new) < 1e-9:
        return f"{found.name} of entry {entry} is already {new:g} mm"
    try:
        out.number(entry, found.name, new, "by hand")
    except face_edit._Refuse as exc:
        return str(exc)
    return _checked(recipe, plan, out.changes(), out.said, out.notes)


# ── a body, moved or turned ────────────────────────────────────────────────

def _body(state: dict | None, name) -> dict | str:
    bodies = (state or {}).get("bodies") or []
    found = next((b for b in bodies if b.get("name") == name), None)
    if found is None:
        names = ", ".join(str(b.get("name")) for b in bodies) or "none"
        return f"there is no body called {name!r}; the bodies are: {names}"
    return found


def _appended(recipe, plan, body: str, slots: dict, said: str, notes=()) -> Plan | str:
    """`transform` added after the last entry: the part as it stands, then moved."""
    if fusion_actions.get("transform") is None:
        return ("moving and turning a body are Athena's own kernel's; Fusion is "
                "frozen and has no such action")
    slots = {k: v for k, v in slots.items() if v not in (0, 0.0)}
    change = {"change": "add", "after": len(recipe or []), "action": "transform",
              "slots": {"body_name": body, **slots},
              "step": f"[transform] {said}"}
    return _checked(recipe, plan, [change], [said], notes)


def move(recipe: list[dict] | None, plan: dict | None, state: dict | None, body,
         dx=0, dy=0, dz=0) -> Plan | str:
    """Move *body* by (dx, dy, dz) mm."""
    found = _body(state, body)
    if isinstance(found, str):
        return found
    vector = [_number(v, axis) for v, axis in ((dx, "dx"), (dy, "dy"), (dz, "dz"))]
    for v in vector:
        if isinstance(v, str):
            return v
    if not any(vector):
        return "that moves the body by nothing"
    if max(abs(v) for v in vector) > MAX_MOVE_MM:
        return f"{max(abs(v) for v in vector):g} mm is further than a body is moved by hand"
    return _appended(recipe, plan, body,
                     {"dx_mm": vector[0], "dy_mm": vector[1], "dz_mm": vector[2]},
                     f"move {body} by ({vector[0]:g}, {vector[1]:g}, {vector[2]:g}) mm")


def rotate(recipe: list[dict] | None, plan: dict | None, state: dict | None, body,
           axis, degrees, about=None) -> Plan | str:
    """Turn *body* by *degrees* (right-handed) about the *axis* x, y or z.

    *about* is the point (x, y, z in mm) the axis passes through. Left out, it is
    the middle of the body's box, so the body turns in place, which is what
    turning something means to a person; when the body's box is not known the
    axis passes through the origin, and the notes say so.
    """
    found = _body(state, body)
    if isinstance(found, str):
        return found
    axis = str(axis or "").strip().lower()
    if axis not in ("x", "y", "z"):
        return f"the axis is x, y or z, not {axis!r}"
    deg = _number(degrees, "the angle")
    if isinstance(deg, str):
        return deg
    if deg == 0:
        return "that turns the body by nothing"
    if abs(deg) > MAX_TURN_DEG:
        return f"{deg:g} degrees is more than a full turn"
    notes: list[str] = []
    if about is None:
        box = found.get("bounding_box_mm") or {}
        lo, hi = box.get("min"), box.get("max")
        if isinstance(lo, list) and isinstance(hi, list) and len(lo) == len(hi) == 3:
            about = [round((a + b) / 2, 4) for a, b in zip(lo, hi)]
        else:
            about = [0.0, 0.0, 0.0]
            notes.append("the body's size is not known, so it turns about the origin")
    point = [_number(v, "the point") for v in (about if isinstance(about, (list, tuple))
                                               and len(about) == 3 else [None])]
    for v in point:
        if isinstance(v, str):
            return "the point the axis passes through is three numbers: " + v
    return _appended(recipe, plan, body,
                     {"rotate_deg": deg, "axis": axis, "about_x_mm": point[0],
                      "about_y_mm": point[1], "about_z_mm": point[2]},
                     f"turn {body} {deg:g} degrees about the {axis} axis through "
                     f"({point[0]:g}, {point[1]:g}, {point[2]:g}) mm", notes)


def remove(recipe: list[dict] | None, plan: dict | None, state: dict | None,
           body) -> Plan | str:
    """Delete *body*: a `delete_bodies` entry added after the last one.

    Refused for a body that does not exist, and for the only body: a design
    with no body left could not be rebuilt from its file, and what the person
    means by removing the whole part is deleting the design.
    """
    found = _body(state, body)
    if isinstance(found, str):
        return found
    if len((state or {}).get("bodies") or []) < 2:
        return (f"{body} is the only body of this part; delete the design "
                f"instead of its last body")
    if fusion_actions.get("delete_bodies") is None:
        return "this CAD has no action that deletes a body"
    change = {"change": "add", "after": len(recipe or []), "action": "delete_bodies",
              "slots": {"body_names": body},
              "step": f"[delete_bodies] remove {body}"}
    return _checked(recipe, plan, [change], [f"remove {body}"])


# ── the entry point ────────────────────────────────────────────────────────

def decide(kind: str, recipe, plan, state, args: dict) -> Plan | str:
    """The `Plan` for a hand edit of *kind* with *args*, or why it cannot be made."""
    if kind == "parameter":
        return parameter(recipe, plan, args.get("name"), args.get("value"))
    if kind == "slot":
        return slot(recipe, plan, args.get("entry"), args.get("slot"), args.get("value"))
    if kind == "move":
        return move(recipe, plan, state, args.get("body"), args.get("dx", 0),
                    args.get("dy", 0), args.get("dz", 0))
    if kind == "rotate":
        return rotate(recipe, plan, state, args.get("body"), args.get("axis"),
                      args.get("degrees"), args.get("about"))
    if kind == "remove":
        return remove(recipe, plan, state, args.get("body"))
    return f"a hand edit is one of {', '.join(KINDS)}, not {kind!r}"


def serve(p, sess, kind: str, args: dict) -> Result:
    """Make a hand edit on *sess*'s part, or say why not and leave it alone.

    *p* is the pipeline module. The part is brought up to date as a face edit's
    is (`sync_session`, `amend_refusal`); then the edit is a `rewind` with the
    changes `decide` made: no model, recorded as an edit, undoable.
    """
    if not getattr(sess, "recipe", None):
        return Result(False, "There is no built part to edit yet.", kind)
    before = (sess.sync, sess.plan)
    p.sync_session(sess)
    if (sess.sync, sess.plan) != before:
        p._save_between_runs(sess)
    p._heal_recipe_labels(sess)
    problem = p.amend_refusal(sess)
    if problem:
        return Result(False, f"I can't edit this part now: {problem}.", kind)
    state = p._quick_state() if kind in ("move", "rotate", "remove") else None
    made = decide(kind, sess.recipe, sess.plan, state, args or {})
    if isinstance(made, str):
        return Result(False, f"I couldn't do that: {made}.", kind)
    for note in made.notes:
        p.emit("note", text=note)
    count = len(sess.edits)
    try:
        summary = p.run_from(sess, "rewind", made.instruction, user_words=made.instruction,
                             changes=made.changes)
    except p.EntryRefused as exc:
        return Result(False, f"I couldn't make that change: {exc}", kind)
    if summary.startswith(p.REWIND_FAILED):
        return Result(False, summary, kind)
    live = edit_record.live(sess.edits) if len(sess.edits) > count else []
    return Result(True, summary, kind, edit=live[-1]["id"] if live else "")
