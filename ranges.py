"""A test over a range instead of one number (TEST_AND_ADJUST.md section 3).

Anywhere a test takes a number, the caller may give `{"range": [low, high]}`.
The test is run at every combination of the ends, and the ends are compared:
does the conclusion hold at all of them, or does it depend on the value?

Nothing is looked up. The range and its source tag are the caller's. Only the
ends are run, and every answer says so.

Pure: no model, no kernel. Also here: the headline numbers of a `measure` or
`simulate` answer, which a range's ends and a study's rows are compared by.
"""

from __future__ import annotations

import copy
import itertools
import math

#: How many numbers may be ranges in one test: the ends are every combination.
MAX_RANGES = 4

#: A source field and the numbers it speaks for, beside it in the same object.
_SPECIFIC = {"E_source": ("E_gpa",), "poisson_source": ("poisson",),
             "yield_source": ("yield_mpa",), "density_source": ("density_g_cm3",),
             "limit_source": ("max_load", "max_stress_mpa", "max_displacement_mm")}
#: Where an object takes `poisson` it is a finite-element solve, which also
#: reads a source field per number: the field for each.
_OWN_FIELD = {keys[0]: field for field, keys in _SPECIFIC.items() if len(keys) == 1}
#: What a plain `source` speaks for: a material's numbers (where they have no
#: source of their own), a stated mass, a rating, a force.
_PLAIN = ("E_gpa", "poisson", "yield_mpa", "density_g_cm3", "mass_g", "value",
          "force_n", "n")


def has(value) -> bool:
    """Whether anything in *value* is written as a range."""
    if isinstance(value, dict):
        return "range" in value or any(has(v) for v in value.values())
    if isinstance(value, list):
        return any(has(v) for v in value)
    return False


def dotted(path) -> str:
    return ".".join(str(p) for p in path) or "value"


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def find(value, path=()) -> list[tuple]:
    """Every range in *value* as `(path, low, high)`. Raises ValueError with a
    sentence for one that is not `{"range": [low, high]}`."""
    out: list[tuple] = []
    if isinstance(value, dict):
        if "range" in value:
            at = dotted(path)
            ends = value["range"]
            if set(value) != {"range"}:
                raise ValueError(f"{at}: a range is {{\"range\": [low, high]}} and nothing "
                                 f"else; its source goes where that number's source goes")
            if not (isinstance(ends, (list, tuple)) and len(ends) == 2
                    and all(map(_finite, ends)) and ends[0] <= ends[1]):
                raise ValueError(f"{at}: `range` is [low, high], two numbers with "
                                 f"low <= high")
            return [(tuple(path), ends[0], ends[1])]
        for key, v in value.items():
            out += find(v, (*path, key))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out += find(v, (*path, i))
    return out


def checked(value) -> list[tuple]:
    """`find`, held to `MAX_RANGES`."""
    found = find(value)
    if len(found) > MAX_RANGES:
        raise ValueError(f"at most {MAX_RANGES} numbers may be ranges in one test; "
                         f"this has {len(found)}")
    return found


def ends(found: list[tuple]) -> list[dict]:
    """Every combination of the ends: `{path: number}` each."""
    each = [[lo] if lo == hi else [lo, hi] for _, lo, hi in found]
    paths = [p for p, _, _ in found]
    return [dict(zip(paths, combo)) for combo in itertools.product(*each)]


def label(end: dict) -> str:
    return ", ".join(f"{dotted(p)}={v:g}" for p, v in end.items())


def _node(value, path):
    for p in path:
        value = value[p]
    return value


def _source_for(node: dict, key: str) -> str | None:
    """The field of *node* that speaks for the number under *key*."""
    for field, keys in _SPECIFIC.items():
        if key in keys and field in node:
            return field
    return "source" if key in _PLAIN and "source" in node else None


def _field_of(value, path) -> tuple[tuple, str] | None:
    """(the object holding it, the source field) for a ranged number; a number
    inside a list (a force's components) is spoken for by the list's key."""
    for cut in range(len(path) - 1, -1, -1):
        key = path[cut]
        if isinstance(key, str):
            node = _node(value, path[:cut])
            field = _source_for(node, key) if isinstance(node, dict) else None
            return (path[:cut], field) if field else None
    return None


def _splits(node: dict, field: str, key) -> bool:
    """Whether a ranged number under a plain `source` can be given a source
    field of its own, leaving the guess on the numbers given as one value."""
    return field == "source" and "poisson" in node and key in _OWN_FIELD


def at(value, end: dict):
    """*value* with each range replaced by its number at *end*.

    A `guess` that speaks only for ranged numbers is re-worded for this run:
    the doubt is what the range states, so it does not by itself void the
    verdict. A guess that also speaks for a number given as one value stays
    a guess, and the check treats it as it always does; where the query reads
    a source per number, only the ranged number's own is re-worded."""
    out = copy.deepcopy(value)
    for path, number in end.items():
        _node(out, path[:-1])[path[-1]] = number
    fields: dict[tuple, str] = {}
    for path in end:
        held = _field_of(value, path)
        if held:
            fields[held] = held[1]
    ranged = set(end)
    for holder, field in fields:
        node = _node(out, holder)
        was = str(node.get(field) or "")
        if was.split(":", 1)[0].strip().lower() != "guess":
            continue
        spoken = [k for k in node if _source_for(node, k) == field]
        covered = [k for k in spoken
                   if any(p[:len(holder) + 1] == (*holder, k) for p in ranged)]
        worded = f"calculated: an end of the caller's range, stated as {was}"
        if len(covered) == len(spoken):
            node[field] = worded
            continue
        for key in covered:
            if _splits(node, field, key):
                node[_OWN_FIELD[key]] = worded
    return out


def _single_beside(value, holder, field, found) -> list[str]:
    """The numbers *field* also speaks for that were given as one value."""
    node = _node(value, holder)
    ranged = [p[:len(holder) + 1] for p, _, _ in found]
    return [k for k in node
            if _source_for(node, k) == field and (*holder, k) not in ranged]


def words(value, found: list[tuple] | None = None) -> str:
    """The ranges with their sources, as the caller gave them. A guess that also
    speaks for a number given as one value is said to stay a guess."""
    found = find(value) if found is None else found
    out = []
    for path, lo, hi in found:
        held = _field_of(value, path)
        source = str(_node(value, held[0]).get(held[1])) if held else "no source field"
        also = ""
        if held and source.split(":", 1)[0].strip().lower() == "guess":
            single = _single_beside(value, held[0], held[1], found)
            if single and not _splits(_node(value, held[0]), held[1], path[len(held[0])]):
                also = (f" (this source also covers {', '.join(single)}, given as one "
                        f"value, so it stays a guess)")
        out.append(f"{dotted(path)} {lo:g}..{hi:g} [{source}]{also}")
    return "; ".join(out)


def combine(rows: list[tuple]) -> tuple[str, str]:
    """What the ends say together. *rows* is `(label, verdict, text)` with the
    verdict True (passes), False (fails) or None (not judged). Returns
    (`holds` | `fails` | `depends` | `unjudged`, the sentence)."""
    def listed(want):
        return "; ".join(f"at {lab}: {text}" if text else f"at {lab}"
                         for lab, v, text in rows if v == want)
    every = "BOTH ENDS" if len(rows) == 2 else f"ALL {len(rows)} ENDS"
    verdicts = [v for _, v, _ in rows]
    if all(v is True for v in verdicts):
        return "holds", f"HOLDS AT {every}: " + listed(True)
    if all(v is False for v in verdicts):
        return "fails", f"FAILS AT {every}: " + listed(False)
    if True in verdicts and False in verdicts:
        said = (f"DEPENDS ON THE VALUE: passes {listed(True)}. Fails {listed(False)}")
        if None in verdicts:
            said += f". Not judged {listed(None)}"
        return "depends", said
    said = f"NOT JUDGED AT EVERY END: not judged {listed(None)}"
    for want, name in ((True, "Passes"), (False, "Fails")):
        if want in verdicts:
            said += f". {name} {listed(want)}"
    return "unjudged", said


def footer(value, found=None) -> str:
    return f"(Ranges: {words(value, found)}. Only the ends were run.)"


#: What "passes" means for a `simulate` query that judges its own answer.
PASSES = {"statics": "every rated joint within its rating", "sweep": "no collision",
          "balance": "the centre of mass over the support", "held": "everything held"}


def report(query: str, rows: list[tuple], warnings: list[str], value,
           limit: int | None = None) -> str:
    """A query's answers at the ends: WHOLE with no *limit* (a handler's answer,
    FULL_ANSWERS.md §1), else within *limit* characters (a caller that sizes
    it, the app's loop). *rows* is `(label, verdict, headline)`; the verdict is
    None where nothing judged."""
    many = len(rows) > 4
    per = None if limit is None else max(48, limit // 2 // len(rows))
    mark = {True: "[passes] ", False: "[fails] ", None: ""}
    lines = [f"{query} at the ends of the ranges:"]
    lines += [f"- at {lab}: {mark[v] if many else ''}{_clip(text, per)}"
              for lab, v, text in rows]
    verdicts = [v for _, v, _ in rows]
    if query not in PASSES:
        tail = "This query judges nothing; compare the numbers."
    elif all(v is None for v in verdicts):
        tail = "Not judged at any end."
    elif many:
        counts = ", ".join(f"{verdicts.count(v)} {w}" for v, w in
                           ((True, "pass"), (False, "fail"), (None, "not judged"))
                           if v in verdicts)
        word = ("HOLDS AT ALL ENDS" if all(v is True for v in verdicts) else
                "FAILS AT ALL ENDS" if all(v is False for v in verdicts) else
                "DEPENDS ON THE VALUE" if True in verdicts and False in verdicts else
                "NOT JUDGED AT EVERY END")
        tail = f"{word} ({counts}; passes = {PASSES[query]})"
    else:
        _, said = combine([(lab, v, "") for lab, v, _ in rows])
        tail = f"{said} (passes = {PASSES[query]})"
    lines += [tail, _clip(footer(value), None if limit is None else max(200, limit // 4))]
    body = "\n".join(lines)
    room = None if limit is None else limit - len(body) - 12
    if warnings and (room is None or room > 80):
        lines.insert(1, "Warnings: " + _clip("; ".join(warnings), room))
        body = "\n".join(lines)
    return body


# ─── the headline numbers of an answer ──────────────────────────────────────

def _num(x) -> str:
    return f"{x:.4g}" if _finite(x) else str(x)


def _clip(text, n: int | None = None) -> str:
    """*text* on one line; cut to *n* characters only when a caller asks."""
    text = " ".join(str(text or "").split())
    return text if n is None or len(text) <= n else text[:n - 1] + "…"


def dig(answer, path: str):
    """The value at a dotted path (`joints.0.load_abs`); KeyError when absent."""
    here = answer
    for part in str(path).split("."):
        if isinstance(here, list) and part.lstrip("-").isdigit() \
                and -len(here) <= int(part) < len(here):
            here = here[int(part)]
        elif isinstance(here, dict) and part in here:
            here = here[part]
        else:
            raise KeyError(path)
    return here


def verdict_of(query: str, answer: dict):
    """True or False where the query itself judges (a sweep, a balance, a held,
    a statics with ratings), else None."""
    if not isinstance(answer, dict) or answer.get("measured") is False:
        return None
    if query == "statics":
        rows = [r.get("within_rating") for r in answer.get("joints") or [] if "rating" in r]
        if not rows:
            return None
        return False if False in rows else None if None in rows else True
    if query == "balance":
        if not answer.get("complete", True):
            return None
        over = answer.get("over_support")
        return over if isinstance(over, bool) else None
    if query in ("sweep", "held"):
        ok = answer.get("ok")
        return ok if isinstance(ok, bool) else None
    return None


def _parts(query: str, a: dict) -> list[str]:
    def got(name, key, unit=""):
        return [f"{name} {_num(a[key])}{unit}"] if a.get(key) is not None else []
    if query == "mass":
        return got("total", "total_mass_g", " g")
    if query == "balance":
        return got("margin", "margin_mm", " mm")
    if query == "statics":
        out = []
        for row in a.get("joints") or []:
            share = f" ({row['ratio'] * 100:.0f}% of rating)" if _finite(row.get("ratio")) else ""
            out.append(f"{row.get('joint')} {_num(row.get('load_abs'))} {row.get('unit')}{share}")
        return out
    if query == "sweep":
        hits = sum(len(s.get("collisions") or []) for s in a.get("sequences") or [])
        word = {True: "clear", False: "COLLIDES", None: "not finished"}[a.get("ok")]
        reach = (a.get("reach") or {}).get("max_mm")
        return [word + (f", {hits} collision(s)" if hits else "")] + (
            [f"reach {_num(reach)} mm"] if reach is not None else [])
    if query == "beam":
        return (got("deflection", "deflection_mm", " mm")
                + got("stress", "max_bending_stress_mpa", " MPa")
                + got("safety factor", "safety_factor"))
    if query == "buckle":
        return (got("critical load", "critical_load_n", " N") + got("factor", "factor")) \
            if a.get("critical_load_n") is not None and a.get("factor") is not None \
            else got("critical load", "critical_load_n", " N")
    if query == "stress":
        away = (a.get("peak_away_from_constraints") or {}).get("von_mises_mpa")
        return (got("displacement", "max_displacement_mm", " mm")
                + ([f"von Mises away from supports {_num(away)} MPa"] if away is not None else [])
                + got("safety factor away", "safety_factor_away_from_constraints"))
    if query == "held":
        loose = len(a.get("loose") or [])
        return ["held" if a.get("ok") else f"{loose} loose"]
    if query == "distance":
        return got("distance", "distance_mm", " mm")
    if query == "clearance":
        return [str(a.get("verdict"))] + got("gap", "gap_mm", " mm")
    if query == "interference":
        return got("shared", "total_volume_mm3", " mm3")
    if query == "wall_thickness":
        on = f" on {a['body']}" if a.get("body") else ""
        return [f"thinnest {_num(a['min_mm'])} mm{on}"] if a.get("min_mm") is not None else []
    return []


def headline(query: str, answer, read=None) -> str:
    """The numbers a row or an end is compared by, with the answer's own marks
    (NOT MEASURED, INCOMPLETE, GUESSED, cut short). *read* names the numbers
    instead, as dotted paths into the answer."""
    if not isinstance(answer, dict):
        return _clip(answer)
    if answer.get("measured") is False:
        why = str(answer.get("summary") or "").removeprefix("NOT MEASURED:")
        return "NOT MEASURED: " + _clip(why)
    if read:
        parts = []
        for path in read:
            try:
                parts.append(f"{path} {_num(dig(answer, path))}")
            except KeyError:
                parts.append(f"{path}: not in the answer")
    else:
        parts = _parts(query, answer) or [_clip(answer.get("summary"))]
    marks = []
    if answer.get("complete") is False or any(
            r.get("complete") is False for r in answer.get("joints") or []
            if isinstance(r, dict)):
        marks.append("INCOMPLETE")
    if answer.get("guessed") or any(r.get("guessed") for r in answer.get("joints") or []
                                    if isinstance(r, dict)):
        marks.append("GUESSED")
    if answer.get("reliable") is False:
        marks.append("past the theory's limits")
    return _clip(", ".join(parts) + (f" [{', '.join(marks)}]" if marks else ""))
