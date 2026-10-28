"""An edit to the faces the user picked, served as numbers on the recipe.

FRONTIER.md section 6.10, level 2 ("inline edit"): the user clicks faces on the
part and says "3 mm thicker" or "make this hole 10 mm" or "move this hole 5 mm to
the right". The lead agent can do that, and it costs a model call of 60 to 1000
seconds. Here the face is already known to be the product of one recipe action
(`face_origin`), and the instruction is a number on that action's slots, which is
exactly what `rewind` takes (`rewind_edit`), so:

  1. `place` finds the action that made each picked face. A face `face_origin`
     does not place EXACTLY (no action claims it, or two could have) ends the
     attempt: the turn goes to the lead, unchanged.
  2. `parse` reads the words with a small closed grammar (a size by or to a
     number, a hole moved by or to a position). A word it does not know makes the
     instruction AMBIGUOUS, never a guess.
  3. `decide` turns the instruction and the placed faces into `rewind` changes.
     No model: the same arithmetic every time.
  4. Ambiguous: `choose` makes at most ONE model call whose only job is to name
     the edit as numbers on the actions the faces name, as a small JSON. The
     harness validates it (`_check_model_changes`): an entry no picked face
     names, a number on an action that made faces the user did not pick, a value
     that is not a number, or anything `rewind_edit` refuses, is not applied. The
     model never writes a script and never adds or removes an action.
  5. Still undecided: the user is asked through the existing pause
     (`pipeline.ask_user`), and their answer is tried by the same grammar; if it
     still does not decide, it travels to the lead beside the original words.

The change itself is `pipeline.run_from(sess, "rewind", ...)`: the recipe is
changed and replayed with no model, every guard runs, the part is put back if an
entry cannot be built, and `_record_edit` writes it down as a diff the user can
accept, reject or undo (`edit_record`). Nothing is built or recorded here.

`serve(pipeline, request, session)` is the one entry point. It takes the pipeline
module as an argument, as `one_agent.turn` does, so this module imports nothing
from it and the arithmetic is testable without a CAD.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

import face_origin
import fusion_actions
import rewind_edit

#: The most changes the model may name. A face edit is a number or two.
MAX_MODEL_CHANGES = 3

#: A value a numeric slot can be set to is a size in mm; none of these may reach 0.
_POSITIVE = ("dia_mm", "radius_mm", "distance_mm", "depth_mm", "length_mm",
             "width_mm", "height_mm")


# ── what the words say ─────────────────────────────────────────────────────

_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
_TOKEN = re.compile(r"[-+]?\d+(?:\.\d+)?|[-+]?[a-z]+|[=(),]")

_UP = {"thicker", "taller", "longer", "wider", "bigger", "larger", "deeper",
       "increase", "grow", "enlarge"}
_DOWN = {"thinner", "shorter", "narrower", "smaller", "shallower", "decrease",
         "reduce", "shrink"}
#: Comparatives that name no dimension of their own.
_NEUTRAL = {"bigger", "larger", "increase", "grow", "enlarge",
            "smaller", "decrease", "reduce", "shrink"}
_MOVE = {"move", "shift", "slide", "nudge", "relocate", "translate", "put", "place"}
#: A direction, as the review pictures name them (`faces.side_of`): the front is -Y.
_DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "front": (0, -1), "back": (0, 1),
               "+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}
#: A dimension named when a size is given as a total ("12 mm thick").
_DIMENSIONS = {"dia", "diameter", "radius", "thick", "thickness", "tall", "high",
               "height", "long", "length", "wide", "width", "deep", "depth"}
#: The kind of feature a noun in the sentence says, which must be what was picked.
_NOUNS = {"hole": "hole", "holes": "hole", "fillet": "fillet_edges",
          "chamfer": "chamfer_edges", "pocket": "cut_pocket"}
_FILLER = {"please", "can", "you", "could", "would", "make", "set", "change", "turn",
           "get", "this", "that", "it", "these", "those", "the", "a", "an", "face",
           "faces", "surface", "selected", "be", "is", "should", "i", "want", "need",
           "like", "now", "just", "and", "of", "me", "give", "mm", "millimeter",
           "millimeters", "millimetre", "millimetres", "toward", "towards",
           "direction", "in"}
#: A request that adds or removes a feature is not a change of a number.
_NOT_AN_EDIT = {"add", "create", "insert", "drill", "remove", "delete", "new",
                "another", "duplicate", "copy", "mirror", "pattern", "lid"}


@dataclass
class Intent:
    """What the user's words ask for, with no reference to the part."""

    #: size_by (a comparative and a number), size_to (a total), move_by, move_to.
    kind: str
    #: size_by: the signed change in mm. size_to: the total.
    amount: float = 0.0
    #: size_by: the comparative used. size_to: the dimension named, or "".
    word: str = ""
    #: move_by: the signed change along X and Y. move_to: the position (None =
    #: that axis is left where it is).
    x: float | None = None
    y: float | None = None
    #: The feature kinds the sentence names ("hole"), as action ids.
    nouns: set = field(default_factory=set)


def _tokens(text: str) -> tuple[list[float], list[str]]:
    t = (text or "").lower()
    for a, b in (("ø", " dia "), ("⌀", " dia "), ("∅", " dia "), ("−", "-"),
                 ("–", "-")):
        t = t.replace(a, b)
    toks = _TOKEN.findall(t)
    nums = [float(x) for x in toks if _NUM.fullmatch(x)]
    words = [x for x in toks if not _NUM.fullmatch(x) and x not in "=(),"]
    return nums, words


def may_be_an_edit(text: str) -> bool:
    """Does *text* read like a change of a size or a position? Cheap, no model.

    Only a question worth the trouble of placing faces: "why is this here" and
    "add a lid" are the lead's and never cost the arithmetic below.
    """
    nums, words = _tokens(text)
    if set(words) & _NOT_AN_EDIT:
        return False
    return bool(nums or set(words) & (_UP | _DOWN | _MOVE))


def parse(text: str) -> Intent | None:
    """The words as an `Intent`, or None when they are not exactly one of the four.

    A closed grammar, on purpose: every word must be one this module knows, so
    "move this hole to the port" (a port is a place only the part knows) and
    "a bit thicker" (no number) are not guessed at. None sends the instruction
    to the model path, which is where "which number, to what" is decided.
    """
    nums, words = _tokens(text)
    known = (_FILLER | _MOVE | _UP | _DOWN | _DIMENSIONS | set(_DIRECTIONS)
             | set(_NOUNS) | {"by", "to", "x", "y"})
    if set(words) - known:
        return None
    wordset = set(words)
    nouns = {_NOUNS[w] for w in words if w in _NOUNS}
    moves, dirs = wordset & _MOVE, [w for w in words if w in _DIRECTIONS]
    ups, downs = wordset & _UP, wordset & _DOWN
    dims = [w for w in words if w in _DIMENSIONS]

    if moves:
        if ups or downs or dims:
            return None
        if dirs:                                    # move 5 mm to the right
            if len(dirs) != 1 or len(nums) != 1 or "x" in wordset or "y" in wordset:
                return None
            dx, dy = _DIRECTIONS[dirs[0]]
            return Intent("move_by", x=dx * nums[0], y=dy * nums[0], nouns=nouns)
        if "to" not in wordset:
            return None
        return _position(text, nums, words, nouns)

    if len(nums) != 1 or dirs:
        return None
    n = nums[0]
    if ups or downs:                                # 3 mm thicker, increase by 3
        if (ups and downs) or len(ups | downs) != 1 or "to" in wordset or dims or n < 0:
            return None
        word = next(iter(ups | downs))
        return Intent("size_by", amount=n if ups else -n, word=word, nouns=nouns)
    if "by" in wordset or len(set(dims)) > 1:
        return None
    if not dims and "mm" not in set(re.findall(r"[a-z]+", (text or "").lower())):
        return None                                 # a bare number: of what?
    if n <= 0:
        return None
    return Intent("size_to", amount=n, word=dims[0] if dims else "", nouns=nouns)


def _position(text: str, nums, words, nouns) -> Intent | None:
    """`move to x 10 y 5`, `move to (10, 5)`, `move to x=10`: absolute."""
    toks = _TOKEN.findall((text or "").lower())
    labelled: dict[str, float] = {}
    i, loose = 0, []
    while i < len(toks):
        if toks[i] in ("x", "y"):
            j = i + 1
            if j < len(toks) and toks[j] == "=":
                j += 1
            if j < len(toks) and _NUM.fullmatch(toks[j]) and toks[i] not in labelled:
                labelled[toks[i]] = float(toks[j])
                i = j + 1
                continue
            return None
        if _NUM.fullmatch(toks[i]):
            loose.append(float(toks[i]))
        i += 1
    if labelled and not loose:
        return Intent("move_to", x=labelled.get("x"), y=labelled.get("y"), nouns=nouns)
    if not labelled and len(loose) == 2:
        return Intent("move_to", x=loose[0], y=loose[1], nouns=nouns)
    return None


# ── which action made each picked face ─────────────────────────────────────

@dataclass
class Placed:
    face: dict
    origin: face_origin.Origin

    @property
    def kind(self) -> str:
        """The thing this face is, for the arithmetic, or "" when none is known."""
        o = self.origin
        if o.action == "hole":
            return "hole"
        if o.action == "fillet_edges":
            return "fillet"
        if o.action == "chamfer_edges":
            return "chamfer"
        if o.action == "cut_pocket" and o.part.startswith("the floor of"):
            return "pocket"
        if o.action == "extrude_rectangle" and self.side() is not None:
            return "block"
        return ""

    def side(self) -> tuple[int, int] | None:
        """(axis, sign) of a block face the block's own box defines, else None."""
        part = self.origin.part
        if part == "the top of the block":
            return (2, 1)
        if part == "the bottom of the block":
            return (2, -1)
        m = re.fullmatch(r"the ([+-])([XY]) side of the block", part)
        return None if not m else ("XY".index(m.group(2)), 1 if m.group(1) == "+" else -1)


def place(recipe: list[dict] | None, faces: list[dict], parameters: dict | None
          ) -> list[Placed] | None:
    """Every picked face with the one action that made it, or None.

    None when ANY face is not placed exactly: a face no action claims, or two
    could have made, is `face_origin`'s "do not assume", and a half-placed
    selection is not served (the lead gets the turn, as before).
    """
    out: list[Placed] = []
    seen: set = set()
    for face in faces or []:
        found = face_origin.origins(recipe, face, parameters)
        if len(found) != 1:
            return None
        key = (found[0].entry, found[0].nth, found[0].part)
        if key not in seen:
            seen.add(key)
            out.append(Placed(face, found[0]))
    return out or None


# ── the arithmetic ─────────────────────────────────────────────────────────

class _Ambiguous(Exception):
    """The words and the faces do not settle the numbers: ask the model path."""


class _Refuse(Exception):
    """The words are clear and the change cannot be made: tell the user."""


@dataclass
class Decision:
    #: "edit" (changes ready), "ambiguous", "refuse", "ask" or "cannot".
    kind: str
    changes: list = field(default_factory=list)
    why: str = ""
    #: What was understood, one clause per number set, for the user.
    said: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    question: str = ""


class _Edits:
    """The changes being built: numbers on slots, and splits of multi-hole actions."""

    def __init__(self, recipe, params):
        self.recipe, self.params = recipe, params
        self.numbers: dict[tuple[int, str], float] = {}
        self.splits: list[dict] = []
        self.said: list[str] = []
        self.notes: list[str] = []

    def args(self, entry: int) -> dict:
        return self.recipe[entry - 1].get("args") or {}

    def current(self, entry: int, slot: str, default=None) -> float:
        raw = self.args(entry).get(slot, default)
        value = face_origin._num(raw, self.params)
        if value is None:
            raise _Ambiguous(f"{slot} of action {entry} is `{raw}`, which is not a "
                             f"number the harness can read")
        return value

    def number(self, entry: int, slot: str, new: float, label: str) -> None:
        new = round(float(new), 4)
        if slot in _POSITIVE and new <= 0:
            raise _Refuse(f"that would make {slot} {new:g} mm on action {entry} "
                          f"({label}); a size must stay above 0")
        key = (entry, slot)
        if key in self.numbers:
            raise _Ambiguous(f"two picked faces both set {slot} of action {entry}")
        was = self.args(entry).get(slot)
        if key not in self.numbers:
            self.said.append(f"action {entry} [{self.recipe[entry - 1].get('action')}] "
                             f"{slot} {_shown(was)} -> {new:g} ({label})")
            if isinstance(was, str) and face_origin._num(was, {}) is None:
                self.notes.append(f"{slot} of action {entry} was `{was}`; it is now "
                                  f"the number {new:g} and no longer follows it")
        self.numbers[key] = new

    def split(self, entry: int, centre: int, setting: dict, label: str) -> None:
        setting = {k: round(float(v), 4) for k, v in setting.items()}
        for k, v in setting.items():
            if k in _POSITIVE and v <= 0:
                raise _Refuse(f"that would make {k} {v:g} mm ({label}); a size must "
                              f"stay above 0")
        self.splits.append({"change": "split", "entry": entry, "centre": centre,
                            "set": setting})
        self.said.append(f"action {entry} [hole] centre {centre} on its own, "
                         + ", ".join(f"{k} -> {v:g}" for k, v in setting.items())
                         + f" ({label})")

    def changes(self) -> list[dict]:
        return self.splits + [{"change": "number", "entry": e, "slot": s, "to": v}
                              for (e, s), v in sorted(self.numbers.items())]


def _shown(value) -> str:
    return "unset" if value is None else str(value)


def _size(intent: Intent, current: float, words_ok: set, dims_ok: set) -> float:
    """The new size for a size intent, once its word is one this feature takes."""
    if intent.kind == "size_by":
        if intent.word not in words_ok:
            raise _Ambiguous(f"\"{intent.word}\" does not say which dimension of "
                             f"this face changes")
        return current + intent.amount
    if intent.word not in dims_ok:
        raise _Ambiguous("the instruction gives a total size without saying which "
                         "dimension it is" if not intent.word else
                         f"\"{intent.word}\" is not a dimension of this face")
    return intent.amount


def _hole(intent: Intent, items: list[Placed], out: _Edits) -> None:
    entry = items[0].origin.entry
    args = out.args(entry)
    centres = face_origin._centres(args, out.params)
    if centres is None:
        raise _Ambiguous(f"the centres of action {entry} are not numbers the "
                         f"harness can read")
    picked = sorted({i.origin.nth for i in items})
    whole = len(picked) == len(centres)
    label = items[0].origin.part if len(picked) == 1 else f"{len(picked)} holes"
    if intent.kind in ("size_by", "size_to"):
        current = out.current(entry, "dia_mm")
        if intent.kind == "size_to" and intent.word == "radius":
            new = 2 * intent.amount
        else:
            new = _size(intent, current, _NEUTRAL | {"wider", "narrower"},
                        {"", "dia", "diameter"})
        if whole:
            out.number(entry, "dia_mm", new, label)
        else:
            for n in picked:
                out.split(entry, n, {"dia_mm": new}, items[0].origin.part
                          if len(picked) == 1 else f"hole {n}")
        return
    if whole and len(centres) > 1:
        raise _Ambiguous(f"moving all {len(centres)} holes of action {entry} together")
    for n in picked:
        cx, cy = centres[n - 1]
        if intent.kind == "move_by":
            nx, ny = cx + (intent.x or 0.0), cy + (intent.y or 0.0)
        else:
            nx = cx if intent.x is None else intent.x
            ny = cy if intent.y is None else intent.y
        setting = {k: v for k, v in (("center_x_mm", nx), ("center_y_mm", ny))
                   if abs(v - (cx if k == "center_x_mm" else cy)) > 1e-9}
        if not setting:
            raise _Refuse(f"the hole is already at ({cx:g}, {cy:g})")
        if len(centres) == 1:
            for slot, v in setting.items():
                out.number(entry, slot, v, label)
        else:
            out.split(entry, n, setting, f"hole {n}, was ({cx:g}, {cy:g})")


def _plain(intent: Intent, item: Placed, out: _Edits, slot: str, words_ok: set,
           dims_ok: set) -> None:
    entry = item.origin.entry
    new = _size(intent, out.current(entry, slot), words_ok, dims_ok)
    out.number(entry, slot, new, item.origin.part)


def _block(intent: Intent, item: Placed, out: _Edits) -> None:
    """Push or pull a face of an `extrude_rectangle` block; the opposite face stays."""
    entry = item.origin.entry
    axis, sign = item.side()
    label = item.origin.part
    if axis == 2:
        words = _NEUTRAL | {"thicker", "thinner", "taller", "shorter"}
        dims = {"thick", "thickness", "tall", "high", "height"}
        h = out.current(entry, "height_mm")
        base = out.current(entry, "base_z_mm", 0.0)
        new = _size(intent, h, words, dims)
        out.number(entry, "height_mm", new, label)
        if sign < 0:                                # the bottom moves, the top stays
            out.number(entry, "base_z_mm", base + h - new, label)
        return
    size, centre = (("length_mm", "center_x_mm"), ("width_mm", "center_y_mm"))[axis]
    words = _NEUTRAL | {"longer", "shorter"} | (
        {"wider", "narrower"} if axis == 1 else set())
    dims = {"long", "length"} if axis == 0 else {"wide", "width"}
    length = out.current(entry, size)
    middle = out.current(entry, centre, 0.0)
    new = _size(intent, length, words, dims)
    fixed = middle - sign * length / 2              # the opposite face
    out.number(entry, size, new, label)
    out.number(entry, centre, fixed + sign * new / 2, label)


def _plan_changes(intent: Intent, placed: list[Placed], recipe, params) -> _Edits:
    out = _Edits(recipe, params)
    kinds = {p.origin.action for p in placed}
    if intent.nouns and not intent.nouns <= kinds:
        raise _Ambiguous("the words name a different kind of feature than the one "
                         "picked")
    holes: dict[int, list[Placed]] = {}
    for item in placed:
        kind = item.kind
        if kind == "hole":
            holes.setdefault(item.origin.entry, []).append(item)
            continue
        if intent.kind in ("move_by", "move_to"):
            raise _Ambiguous("moving is served for holes only")
        if kind == "fillet":
            _plain(intent, item, out, "radius_mm", _NEUTRAL, {"", "radius"})
        elif kind == "chamfer":
            _plain(intent, item, out, "distance_mm", _NEUTRAL, {""})
        elif kind == "pocket":
            _plain(intent, item, out, "depth_mm", _NEUTRAL | {"deeper", "shallower"},
                   {"", "deep", "depth"})
        elif kind == "block":
            _block(intent, item, out)
        else:
            raise _Ambiguous(f"{item.origin.part} (action {item.origin.entry} "
                             f"[{item.origin.action}]) is not a dimension served "
                             f"by number")
    for items in holes.values():
        _hole(intent, items, out)
    return out


def decide(request: str, placed: list[Placed], recipe: list[dict], plan: dict
           ) -> Decision:
    """The `rewind` changes for *request* on the picked faces, with no model.

    "edit" carries changes already accepted by `rewind_edit.apply`; "ambiguous"
    means the words or the faces do not settle it; "refuse" means they do and
    the answer is no (a size that would reach 0, a hole that is already there).
    """
    intent = parse(request)
    if intent is None:
        return Decision("ambiguous", why="the words are not a size or a move by a "
                                         "number that this module reads")
    try:
        out = _plan_changes(intent, placed, recipe, face_origin.parameter_table(plan))
    except _Ambiguous as exc:
        return Decision("ambiguous", why=str(exc))
    except _Refuse as exc:
        return Decision("refuse", why=str(exc))
    changes = out.changes()
    applied = rewind_edit.apply(recipe, plan, changes)
    if isinstance(applied, str):
        return Decision("refuse", why=applied)
    return Decision("edit", changes=changes, said=out.said, notes=out.notes)


# ── one model call, and what is accepted from it ───────────────────────────

def _json_answer(text: str) -> dict | None:
    """The last JSON object in *text* that has a `decision`, else None."""
    decoder, found = json.JSONDecoder(), None
    for m in re.finditer(r"\{", text or ""):
        try:
            value, _ = decoder.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(value, dict) and "decision" in value:
            found = value
    return found


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _check_model_changes(changes, placed: list[Placed], recipe, plan) -> str:
    """Why the model's *changes* may not be applied, or "" when they may.

    The model chooses numbers; the harness decides what it may touch. Each change
    is a `number` on a slot or a `split`, of an action a picked face names, with
    a numeric value; an action that made faces the user did not pick (a hole
    with other centres) is changed only by splitting out a picked one.
    """
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_MODEL_CHANGES:
        return f"it must name 1 to {MAX_MODEL_CHANGES} changes"
    named = {p.origin.entry for p in placed}
    params = face_origin.parameter_table(plan)
    for k, c in enumerate(changes, start=1):
        if not isinstance(c, dict):
            return f"change {k} is not an object"
        kind, entry = c.get("change"), c.get("entry")
        if kind not in ("number", "split") or "parameter" in c:
            return f"change {k}: only a number on a slot, or a split, is allowed"
        if entry not in named:
            return (f"change {k} names entry {entry}; the picked faces are entries "
                    f"{', '.join(str(n) for n in sorted(named))}")
        values = [c.get("to")] if kind == "number" else list(
            (c.get("set") or {}).values()) if isinstance(c.get("set"), dict) else [None]
        if not values or not all(_is_number(v) for v in values):
            return f"change {k}: every value must be a number of mm"
        mine = [p for p in placed if p.origin.entry == entry]
        if recipe[entry - 1].get("action") == "hole":
            centres = face_origin._centres(recipe[entry - 1].get("args") or {}, params)
            picked = {p.origin.nth for p in mine}
            if kind == "split" and c.get("centre") not in picked:
                return f"change {k} splits centre {c.get('centre')}, which was not picked"
            if kind == "number" and centres and len(centres) > 1 and (
                    len(picked) < len(centres) or str(c.get("slot", "")).startswith("center_")):
                return (f"change {k}: action {entry} makes {len(centres)} holes and "
                        f"only {len(picked)} were picked, so a number on it changes "
                        f"the others; use a split")
    applied = rewind_edit.apply(recipe, plan, changes)
    return applied if isinstance(applied, str) else ""


def _prompt(request: str, face_lines: list[str], recipe, placed: list[Placed]) -> str:
    slots = []
    for entry in sorted({p.origin.entry for p in placed}):
        action = fusion_actions.get(recipe[entry - 1].get("action") or "")
        if action is not None:
            slots.append(f"entry {entry} [{action.id}] slots: "
                         + ", ".join(f"{s.name} ({s.kind})" for s in action.slots))
    return "\n".join([
        "You choose ONE edit to a built part, as numbers on the recipe actions that "
        "made the faces the user picked. You never write code and you never add or "
        "remove an action.",
        "", "THE USER'S WORDS: " + request, "",
        "THE FACES THEY PICKED (the harness matched each to the action that made it):",
        *face_lines, "", "THE RECIPE (entry numbers are the ones you use):",
        rewind_edit.numbered(recipe), "", *slots, "",
        "Answer with ONE JSON object and nothing else:",
        '{"decision": "edit", "changes": [CHANGE, ...]}   when the words and the part '
        "settle the numbers. A CHANGE is one of",
        '  {"change": "number", "entry": N, "slot": "dia_mm", "to": 10}',
        '  {"change": "split", "entry": N, "centre": 2, "set": {"dia_mm": 10}}   '
        "(only for a hole action that cuts several centres: it makes the picked centre "
        "a hole of its own so only it changes; `centre` counts the centres in the order "
        "the action lists them; `set` may also move it with center_x_mm and center_y_mm)",
        '{"decision": "ask", "question": "one short question"}   when it is not clear '
        "WHICH number changes or to WHAT value",
        '{"decision": "cannot", "reason": "..."}   when this is not a change of a number '
        "on those actions (a new feature, a different design)",
        "Rules: entries must be ones a picked face names; values are plain numbers in "
        "mm (work out any position from the recipe's own numbers); positions are "
        "absolute, in the same frame as the recipe; change as few numbers as the words "
        "need.",
    ])


def choose(ask_model, request: str, face_lines: list[str], placed: list[Placed],
           recipe, plan, passthrough: tuple = ()) -> Decision:
    """At most ONE call to *ask_model*; its answer as a validated `Decision`.

    A model that fails is a question for the user, except for *passthrough*
    (a cancel), which is raised as it always was.
    """
    try:
        raw = ask_model(_prompt(request, face_lines, recipe, placed))
    except passthrough:
        raise
    except Exception as exc:    # noqa: BLE001 — a model that fails is a question
        return Decision("ask", why=f"{type(exc).__name__}", question=_question(placed))
    answer = _json_answer(raw)
    if answer is None:
        return Decision("ask", why="unreadable answer", question=_question(placed))
    verdict = answer.get("decision")
    if verdict == "cannot":
        return Decision("cannot", why=str(answer.get("reason") or ""))
    if verdict == "ask":
        question = " ".join(str(answer.get("question") or "").split())
        return Decision("ask", question=question[:300] or _question(placed))
    if verdict != "edit":
        return Decision("ask", why="no decision", question=_question(placed))
    problem = _check_model_changes(answer.get("changes"), placed, recipe, plan)
    if problem:
        return Decision("ask", why=problem, question=_question(placed))
    changes = answer["changes"]
    return Decision("edit", changes=changes,
                    said=[f"{c['change']} on action {c['entry']}: "
                          + (f"{c.get('slot')} -> {c.get('to'):g}" if c["change"] == "number"
                             else f"centre {c.get('centre')} -> "
                                  + ", ".join(f"{k} {v:g}" for k, v in c['set'].items()))
                          for c in changes])


def _question(placed: list[Placed]) -> str:
    what = "; ".join(p.origin.part for p in placed[:3])
    return (f"I could not tell what to change on {what}. Which number should change "
            f"(for example its size, or its position), and to what value in mm?")


# ── the entry point ────────────────────────────────────────────────────────

@dataclass
class Served:
    """What a face edit did with a turn."""

    #: The reply to show when the turn is answered here without a run, or the
    #: summary of the run when `ran`.
    text: str = ""
    #: A run happened (the part was changed, or the change was tried).
    ran: bool = False
    #: Set when the turn goes on to the lead with these words instead of the user's.
    words: str = ""

    @property
    def handled(self) -> bool:
        return bool(self.ran or self.text)


def _run(p, sess, request: str, decision: Decision) -> Served:
    for note in decision.notes:
        p.emit("note", text=note)
    p.emit("note", text="Read as a change to the picked face"
                        + ("s" if len(decision.said) > 1 else "") + ": "
                        + "; ".join(decision.said) + ".")
    try:
        summary = p.run_from(sess, "rewind", request.strip(), user_words=request,
                             changes=decision.changes)
    except p.EntryRefused as exc:
        return Served(text=f"I couldn't make that change: {exc}")
    return Served(text=summary, ran=True)


def serve(p, request: str, sess) -> Served:
    """Serve *request* on the faces picked in *sess*, or leave the turn to the lead.

    *p* is the pipeline module. Returns `Served()` (nothing handled, no new words)
    whenever the faces are not all placed exactly, the words do not read as an
    edit, the part cannot take a rewind now, or the model says it is something
    else: the lead's turn then runs exactly as it did before this module.
    """
    faces = list(getattr(sess, "selected_faces", None) or [])
    if not faces or not getattr(sess, "recipe", None) or not may_be_an_edit(request):
        return Served()
    placed = place(sess.recipe, faces, face_origin.parameter_table(sess.plan))
    if placed is None:
        return Served()
    before = (sess.sync, sess.plan)
    p.sync_session(sess)
    if (sess.sync, sess.plan) != before:
        p._save_between_runs(sess)
    p._heal_recipe_labels(sess)
    if p.amend_refusal(sess):
        return Served()
    # Placed again: the sync may have re-read the plan the parameters come from.
    placed = place(sess.recipe, faces, face_origin.parameter_table(sess.plan))
    if placed is None:
        return Served()

    decision = decide(request, placed, sess.recipe, sess.plan)
    if decision.kind == "ambiguous":
        def ask_model(prompt: str) -> str:
            with p.llm.usage_scope("faceEdit"):
                return p.call_vision_model(prompt, None, text_model=p.model_for("leadAgent"))
        decision = choose(ask_model, request, p._face_lines(sess), placed,
                          sess.recipe, sess.plan, passthrough=(p.PipelineCancelled,))
    if decision.kind == "edit":
        return _run(p, sess, request, decision)
    if decision.kind == "refuse":
        return Served(text=f"I couldn't do that: {decision.why}.")
    if decision.kind == "ask":
        answer = p.ask_user(decision.question)
        again = decide(answer, placed, sess.recipe, sess.plan)
        if again.kind == "edit":
            return _run(p, sess, request, again)
        if again.kind == "refuse":
            return Served(text=f"I couldn't do that: {again.why}.")
        return Served(words=f"{request}\n\n(Asked: {decision.question} They answered: "
                            f"{answer})")
    return Served()         # cannot: not a change of a number, the lead's
