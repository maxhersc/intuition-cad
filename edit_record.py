"""edit_record.py — an edit to the part as a record, a diff and a decision.

FRONTIER.md §6.10 step 1: every change the lead makes to a part that exists
(the parametric fast path, `rewind`, `amend`) is shown as what it did, and the
user accepts it, rejects it, or goes back to an earlier one later. Those
decisions are outcome data (§6.8: "accepted, rejected, undone later"), so each
is written into the record where it is made.

PURE FUNCTIONS OVER PLAIN DICTS. No model, no CAD, no I/O: the edit's two
halves are numbers the harness already holds (the recipe before and after, and
a `measure` of the state before and after), and what happens to the PART when
an edit is rejected is not decided here — the harness replays a recipe, the
mechanism `undo` already uses (`pipeline._restore_design`). This module only
says WHICH recipe, and what the record then says happened.

A record (`new_record`) holds:

  id, n          "e3", 3: the id the app names it by, and its place in the session
  kind           "fast" | "rewind" | "amend": which path made it
  level          2 | 3: §6.10's inline edit and change (the fast path and a
                 rewind need no model beyond the lead; an amend plans)
  request        the user's words
  faces          the faces picked with the message, as `faces.normalize` left them
  at             when it was made
  diff           `make_diff`: the recipe actions added, removed and changed, the
                 parameters that moved, and the measured size before and after
  status, how    pending | accepted | rejected | reverted | undone | superseded,
                 and how it came to be (explicit | implicit | lead | newer)
  decided_at     when
  before         {"plan", "recipe"} to replay if it is put back; None once the
                 edit is decided against, superseded or too old to keep

A decision never deletes a record: the list is the session's edit stream.

2026-12-09: "the lead" and "the app" below are the ten-agent pipeline's lead
(removed 2026-11-29) and the Mac app (removed 2026-12-08, MCP_ONLY.md). Over
MCP an edit record is made by `rewind` and `undo` (`recipe_runs.py`); nothing
draws the diff (`gui/`'s `EditDiff.swift` went with the app).
"""

from __future__ import annotations

import copy
import difflib
import json
from datetime import datetime

#: Edits whose `before` is kept. A recipe is a few KB, but the session file is
#: written every turn and a revert further back than this is a rebuild.
MAX_LIVE_EDITS = 20

PENDING, ACCEPTED, REJECTED, REVERTED, UNDONE, SUPERSEDED = (
    "pending", "accepted", "rejected", "reverted", "undone", "superseded")
#: Statuses an edit can still be put back from.
LIVE = (PENDING, ACCEPTED)

KINDS = ("fast", "rewind", "amend")
#: §6.10's levels: 2 is an inline edit (no model beyond the lead), 3 a change.
LEVELS = {"fast": 2, "rewind": 2, "amend": 3}

ACCEPT, REJECT, REVERT = "accept", "reject", "revert"
DECISIONS = (ACCEPT, REJECT, REVERT)
#: Where a revert goes: the part as this edit left it, or as it found it.
AFTER, BEFORE = "after", "before"

#: A size that moved by less than this is the same size (the export rounds to
#: 3 decimals of a millimetre), and likewise a volume (4 decimals of a cm³).
SIZE_TOLERANCE_MM = 0.01
VOLUME_TOLERANCE_CM3 = 0.0005


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _shown(value) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_shown(v) for v in value) + "]"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


# ── measuring ────────────────────────────────────────────────────────────

def measure(state: dict | None) -> dict:
    """What a state says about the part, for a before-and-after.

    Per body: name, volume, size (the bounding box's three extents) and
    through-holes. Overall: the union box's extents and the total volume.
    Everything is read from numbers the state already carries, and a body that
    lacks one leaves it None rather than guessing.
    """
    bodies, lows, highs = [], [None] * 3, [None] * 3
    for b in (state or {}).get("bodies") or []:
        if not isinstance(b, dict) or not b.get("name"):
            continue
        box = b.get("bounding_box_mm") if isinstance(b.get("bounding_box_mm"), dict) else {}
        lo, hi = box.get("min"), box.get("max")
        size = None
        if (isinstance(lo, (list, tuple)) and isinstance(hi, (list, tuple))
                and len(lo) == 3 and len(hi) == 3
                and all(_num(v) is not None for v in (*lo, *hi))):
            size = [round(hi[i] - lo[i], 3) for i in range(3)]
            for i in range(3):
                lows[i] = lo[i] if lows[i] is None else min(lows[i], lo[i])
                highs[i] = hi[i] if highs[i] is None else max(highs[i], hi[i])
        holes = b.get("through_holes")
        bodies.append({"name": str(b["name"]),
                       "volume_cm3": _num(b.get("volume_cm3")),
                       "size_mm": size,
                       "holes": holes if isinstance(holes, int)
                       and not isinstance(holes, bool) else None})
    volumes = [b["volume_cm3"] for b in bodies if b["volume_cm3"] is not None]
    overall = ([round(highs[i] - lows[i], 3) for i in range(3)]
               if all(v is not None for v in lows + highs) else None)
    return {"bodies": bodies, "size_mm": overall,
            "volume_cm3": round(sum(volumes), 4) if volumes else None}


def _sizes_differ(a, b) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    return any(abs(x - y) > SIZE_TOLERANCE_MM for x, y in zip(a, b))


def _volumes_differ(a, b) -> bool:
    if a is None or b is None:
        return (a is None) != (b is None)
    return abs(a - b) > VOLUME_TOLERANCE_CM3


def diff_measures(before: dict | None, after: dict | None) -> dict:
    """The measured effect of an edit: overall size and volume, and each body.

    `bodies` lists only bodies that were added, removed or changed. `changed`
    is False when nothing measurable moved, which the app says in words
    instead of showing an empty table.
    """
    before, after = before or measure(None), after or measure(None)
    old = {b["name"]: b for b in before.get("bodies") or []}
    new = {b["name"]: b for b in after.get("bodies") or []}
    bodies = []
    for name in list(old) + [n for n in new if n not in old]:
        a, b = old.get(name), new.get(name)
        if a is None:
            bodies.append({"name": name, "change": "added", "after": b})
        elif b is None:
            bodies.append({"name": name, "change": "removed", "before": a})
        elif (_sizes_differ(a["size_mm"], b["size_mm"])
              or _volumes_differ(a["volume_cm3"], b["volume_cm3"])
              or a["holes"] != b["holes"]):
            bodies.append({"name": name, "change": "changed",
                           "before": a, "after": b})
    size_moved = _sizes_differ(before.get("size_mm"), after.get("size_mm"))
    volume_moved = _volumes_differ(before.get("volume_cm3"), after.get("volume_cm3"))
    return {"size_mm": {"before": before.get("size_mm"), "after": after.get("size_mm")},
            "volume_cm3": {"before": before.get("volume_cm3"),
                           "after": after.get("volume_cm3")},
            "bodies": bodies,
            "changed": bool(bodies or size_moved or volume_moved)}


# ── the recipe ───────────────────────────────────────────────────────────

def _items(raw) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(x).strip() for x in raw]
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def parameters_of(recipe: list[dict] | None) -> dict[str, str]:
    """The user parameters a recipe sets, name -> value as written.

    A later `[user_parameters]` entry sets the same name again, so the last
    one wins, which is what the replay does.
    """
    out: dict[str, str] = {}
    for entry in recipe or []:
        if entry.get("action") != "user_parameters":
            continue
        args = entry.get("args") or {}
        names, values = _items(args.get("names")), _items(args.get("values_mm"))
        for name, value in zip(names, values):
            out[name] = value
    return out


def _key(entry: dict) -> tuple:
    return (entry.get("action"),
            json.dumps(entry.get("args") or {}, sort_keys=True, default=str))


def _slots(entry: dict) -> str:
    args = entry.get("args") or {}
    return ", ".join(f"{k}={_shown(v)}" for k, v in args.items())


def _slot_changes(old: dict, new: dict) -> list[dict]:
    a, b = old.get("args") or {}, new.get("args") or {}
    out = []
    for slot in list(a) + [s for s in b if s not in a]:
        if slot in a and slot in b and a[slot] == b[slot]:
            continue
        out.append({"slot": slot, "from": a.get(slot), "to": b.get(slot)})
    return out


def _line(change: str, entry: dict, slots: list[dict] | None = None) -> str:
    action = f"[{entry.get('action')}]"
    if change == "changed":
        what = ", ".join(f"{s['slot']} {_shown(s['from'])} → {_shown(s['to'])}"
                         for s in slots or [])
        return f"changed {action} {what}"
    return f"{change} {action} {_slots(entry)}".rstrip()


def diff_recipes(before: list[dict] | None, after: list[dict] | None) -> list[dict]:
    """Which recipe entries an edit added, removed and changed.

    Entries that are the same action with the same slots are matched in order
    (the longest common run), so an entry that only MOVED in the list because
    one was added before it is not reported. Between matches, an entry that
    went away and one of the same action that appeared are paired as one
    `changed` entry with its slots; what is left over is `added` or `removed`.
    `seq`, the timeline bookkeeping and the plan step are not slots: a replay
    renumbers them, and they say nothing about the part.

    Each item: {change, action, line, slots, before_n, after_n} — `before_n`
    and `after_n` are the entry's 1-based place in the recipe before and after
    (None where it does not exist), the numbering the lead's `recipe` look uses.
    """
    before, after = list(before or []), list(after or [])
    out: list[dict] = []
    matcher = difflib.SequenceMatcher(
        a=[_key(e) for e in before], b=[_key(e) for e in after], autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        olds, news = list(range(i1, i2)), list(range(j1, j2))
        paired: list[tuple[int, int]] = []
        free = list(news)
        for i in olds:
            j = next((j for j in free
                      if after[j].get("action") == before[i].get("action")), None)
            if j is not None:
                free.remove(j)
                paired.append((i, j))
        gone = [i for i in olds if i not in {p[0] for p in paired}]
        for i, j in paired:
            slots = _slot_changes(before[i], after[j])
            out.append({"change": "changed", "action": before[i].get("action"),
                        "line": _line("changed", after[j], slots),
                        "slots": slots, "before_n": i + 1, "after_n": j + 1})
        for i in gone:
            out.append({"change": "removed", "action": before[i].get("action"),
                        "line": _line("removed", before[i]), "slots": [],
                        "before_n": i + 1, "after_n": None})
        for j in free:
            out.append({"change": "added", "action": after[j].get("action"),
                        "line": _line("added", after[j]), "slots": [],
                        "before_n": None, "after_n": j + 1})
    out.sort(key=lambda c: (c["after_n"] if c["after_n"] is not None
                            else c["before_n"] - 0.5))
    return out


def diff_parameters(before: list[dict] | None, after: list[dict] | None) -> list[dict]:
    """The user parameters an edit moved: {name, from, to}, None where absent."""
    old, new = parameters_of(before), parameters_of(after)
    return [{"name": name, "from": old.get(name), "to": new.get(name)}
            for name in list(old) + [n for n in new if n not in old]
            if old.get(name) != new.get(name)]


# ── the diff ─────────────────────────────────────────────────────────────

def make_diff(before_recipe: list[dict] | None, after_recipe: list[dict] | None,
              before: dict | None, after: dict | None) -> dict:
    """An edit's diff: recipe actions, parameters, and the measured effect.

    *before* and *after* are `measure` results. The `summary` is a sentence
    the app can show on its own; the rest is what it draws a list from.
    """
    actions = diff_recipes(before_recipe, after_recipe)
    parameters = diff_parameters(before_recipe, after_recipe)
    measured = diff_measures(before, after)
    diff = {"actions": actions, "parameters": parameters, "measured": measured}
    diff["summary"] = summary(diff)
    return diff


def _dims(size) -> str:
    return " × ".join(f"{v:g}" for v in size) + " mm" if size else "?"


def summary(diff: dict) -> str:
    """One sentence: what changed in the recipe, and what that did to the part."""
    counts = {k: sum(1 for a in diff.get("actions") or [] if a["change"] == k)
              for k in ("added", "removed", "changed")}
    parts = [f"{n} {k}" for k, n in counts.items() if n]
    moved = diff.get("parameters") or []
    if moved:
        parts.append(f"{len(moved)} parameter{'s' if len(moved) != 1 else ''} moved")
    text = ", ".join(parts) if parts else "no recipe step changed"
    measured = diff.get("measured") or {}
    size, vol = measured.get("size_mm") or {}, measured.get("volume_cm3") or {}
    if _sizes_differ(size.get("before"), size.get("after")):
        text += f"; size {_dims(size.get('before'))} → {_dims(size.get('after'))}"
    elif size.get("after"):
        text += f"; size unchanged at {_dims(size.get('after'))}"
    if _volumes_differ(vol.get("before"), vol.get("after")):
        text += f"; volume {_shown(vol.get('before'))} → {_shown(vol.get('after'))} cm³"
    return text


# ── the record ───────────────────────────────────────────────────────────

def new_record(*, n: int, kind: str, request: str, faces: list | None,
               before_recipe: list[dict], before_plan: dict | None,
               after_recipe: list[dict], before_state: dict | None,
               after_state: dict | None) -> dict:
    """A pending edit. Its snapshot is a copy: later runs must not reach into it."""
    if kind not in KINDS:
        raise ValueError(f"an edit is one of {KINDS}, not {kind!r}")
    return {"id": f"e{n}", "n": n, "kind": kind, "level": LEVELS[kind],
            "request": (request or "").strip(), "faces": copy.deepcopy(faces or []),
            "at": _now(),
            "diff": make_diff(before_recipe, after_recipe,
                              measure(before_state), measure(after_state)),
            "status": PENDING, "how": "", "decided_at": "",
            "before": copy.deepcopy({"plan": before_plan, "recipe": before_recipe})}


def live(edits: list[dict] | None) -> list[dict]:
    """The edits that can still be put back, oldest first."""
    return [e for e in edits or [] if e.get("status") in LIVE and e.get("before")]


def _mark(edit: dict, status: str, how: str) -> None:
    edit["status"], edit["how"], edit["decided_at"] = status, how, _now()
    # A decided-against edit has no use for its snapshot, and the file is
    # written every turn.
    if status not in LIVE:
        edit["before"] = None


def begin(edits: list[dict], record: dict) -> None:
    """Add a new edit. Carrying on from a pending one accepts it, implicitly.

    The distinction is kept (`how`): a button press says more than moving on.
    The oldest edits give up their snapshot past `MAX_LIVE_EDITS` and stay in
    the list, accepted, as record and not as something to go back to.
    """
    for e in edits:
        if e.get("status") == PENDING:
            _mark(e, ACCEPTED, "implicit")       # accepted is still revertible
    edits.append(record)
    keep = live(edits)
    for old in keep[:max(len(keep) - MAX_LIVE_EDITS, 0)]:
        old["before"] = None


def supersede_all(edits: list[dict] | None) -> int:
    """A design built from scratch: nothing before it can be put back."""
    n = 0
    for e in edits or []:
        if e.get("status") in LIVE:
            _mark(e, SUPERSEDED, "newer")
            n += 1
    return n


def mark_undone(edits: list[dict] | None) -> str:
    """The lead's `undo` took the newest live edit back. Returns its id, or ''."""
    now = live(edits)
    if not now:
        return ""
    _mark(now[-1], UNDONE, "lead")
    return now[-1]["id"]


class Decision:
    """What a decision on an edit asks for. `restore` is None when the part
    is not touched (an accept, or a revert to where it already is)."""

    def __init__(self, ok: bool, message: str = "", *, edit: str = "",
                 decision: str = "", restore: dict | None = None,
                 marks: list[tuple[str, str, str]] | None = None):
        self.ok, self.message, self.edit, self.decision = ok, message, edit, decision
        self.restore = restore
        #: (edit id, new status, how), applied by `commit` once the part is
        #: where the decision wants it — never before.
        self.marks = marks or []


def plan_decision(edits: list[dict] | None, edit_id: str, decision: str,
                  to: str = AFTER) -> Decision:
    """Work out what accepting, rejecting or reverting to *edit_id* means.

    * accept: a pending edit becomes accepted. Nothing moves.
    * reject: a PENDING edit goes back to the part it found, and is marked
      rejected. Only a pending edit can be rejected; an accepted one is
      reverted, which is the same replay and says it was a second thought.
    * revert: the part goes to `to`: "after" (as this edit left it, so every
      newer edit is reverted) or "before" (as it found it, so this edit is
      reverted too). Reverting to the state the part is already in is refused
      with that reason rather than replayed.
    """
    edits = edits or []
    found = next((e for e in edits if e.get("id") == edit_id), None)
    if found is None:
        return Decision(False, f"there is no edit {edit_id!r} in this design")
    if decision not in DECISIONS:
        return Decision(False, f"a decision is one of {DECISIONS}, not {decision!r}")
    if to not in (AFTER, BEFORE):
        return Decision(False, f"revert goes to {AFTER!r} or {BEFORE!r}, not {to!r}")
    chain = live(edits)
    if decision == ACCEPT:
        if found.get("status") != PENDING:
            return Decision(False, f"edit {edit_id} is {found.get('status')}, "
                                   "not waiting for a decision")
        return Decision(True, f"Kept edit {edit_id}.", edit=edit_id,
                        decision=decision, marks=[(edit_id, ACCEPTED, "explicit")])
    if found not in chain:
        why = (f"it is {found.get('status')}" if found.get("status") not in LIVE
               else "it is older than the history the app keeps")
        return Decision(False, f"edit {edit_id} cannot be put back: {why}")
    at = chain.index(found)
    if decision == REJECT:
        if found.get("status") != PENDING:
            return Decision(False, f"edit {edit_id} is already accepted; "
                                   "revert to before it instead")
        to = BEFORE
    newer = chain[at + 1:]
    if to == AFTER:
        if not newer:
            return Decision(False, f"the part is already as edit {edit_id} left it")
        restore = newer[0]["before"]
        marks = [(e["id"], REVERTED, "explicit") for e in newer]
        message = f"Went back to the part as edit {edit_id} left it."
    else:
        restore = found["before"]
        gone = chain[at:]
        status = REJECTED if decision == REJECT else REVERTED
        marks = [(e["id"], status if e["id"] == edit_id else REVERTED, "explicit")
                 for e in gone]
        message = (f"Rejected edit {edit_id}; the part is back as it was."
                   if decision == REJECT else
                   f"Went back to the part before edit {edit_id}.")
    return Decision(True, message, edit=edit_id, decision=decision,
                    restore=copy.deepcopy(restore), marks=marks)


def commit(edits: list[dict], decision: Decision) -> None:
    """Write a decision into the records, once the part is where it asks."""
    by_id = {e.get("id"): e for e in edits}
    for edit_id, status, how in decision.marks:
        if edit_id in by_id:
            _mark(by_id[edit_id], status, how)


def public(edit: dict) -> dict:
    """An edit as the app is sent it: no snapshot, and whether it can be put back."""
    out = {k: v for k, v in edit.items() if k != "before"}
    out["restorable"] = bool(edit.get("before")) and edit.get("status") in LIVE
    return out


def history(edits: list[dict] | None) -> list[dict]:
    """Every edit, oldest first, as the app is sent them."""
    return [public(e) for e in edits or []]
