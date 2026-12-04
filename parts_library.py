"""parts_library.py: real parts as sourced data the agents look up (MAX-22).

PARTS_LIBRARY.md is the design note; this is its first slice: the entry
schema, the loader for `parts/**/*.json`, the validator, and the lookup
`part(query)`. No model, no kernel and no network, like `design_checks.py`:
the library is data, and a solid is built from an entry on demand, later.

The rule the whole module exists to hold: NO DIMENSION COMES FROM MEMORY. A
value is recorded with the source it was read from (an id in `parts/sources.json`,
with its URL, retrieval date and licence note), or derived by a formula
written beside it from values that are. `validate` refuses an entry that
breaks that, and refuses `verified` unless the cited sources are of two
different kinds and come from two different publishers.

An entry is plain JSON so a user can write one (a project folder's own
`parts/`, merged over the built-in set, private to the project). A user entry
is checked by the same rules; one that fails is left out and reported, never
half-loaded.
"""

from __future__ import annotations

import ast
import datetime
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "parts"
#: The user's own library: items they asked Intuition CAD to add (`library_add.py`),
#: kept on this Mac rather than in any one project. `AI_CAD_USER_PARTS`
#: relocates it, and the test suite points it at an empty folder.
USER_PARTS_ENV = "AI_CAD_USER_PARTS"


def user_parts_dir() -> Path:
    """Where the user's own entries live (`USER_PARTS_ENV`, else Intuition CAD's
    support folder)."""
    named = os.environ.get(USER_PARTS_ENV)
    if named:
        return Path(named).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Athena" / "parts"
    return Path.home() / ".local" / "share" / "Athena" / "parts"
SOURCES_FILE = "sources.json"

CATEGORIES = ("board", "device", "connector", "fastener", "motion", "power",
              "interface", "structure")
#: How a thing comes to exist (PART_KINDS.md): what an entry IS to a design.
#: An entry may state `kind`; without it the category decides. The kernel's
#: `kinds.CATEGORY_KIND` is this table (a test pins that they agree), because
#: the kernel holds no library: the harness puts `kind` in every resolved spec.
PART_KINDS = ("made", "bought", "hardware", "stock", "reference")
KIND_OF_CATEGORY = {
    "fastener": "hardware", "interface": "hardware",
    "motion": "bought", "device": "bought", "board": "bought", "power": "bought",
    "connector": "bought", "structure": "stock",
}
#: A value's status. `proposed` is not one of them: it is an ENTRY status
#: (below) for a part known by name whose numbers have not been read yet.
STATUSES = ("verified", "single-source", "measured", "outcome-corrected")
ENTRY_STATUSES = ("active", "proposed")
#: What a source is. Two sources are independent only when both their kind and
#: their publisher differ: two websites reproducing one standard are one kind.
KINDS = ("standard", "manufacturer-drawing", "manufacturer-catalogue",
         "distributor-table", "reference-table", "measured")
#: What may be recorded from a source. `facts`: dimensions of a published
#: standard or a catalogue, cited, with none of the document reproduced.
#: `permitted`: an explicit licence says so. Anything else (`unstated`,
#: `forbidden`) is a source no value may cite: the entry waits (Q4).
REDISTRIBUTION = ("facts", "permitted")
UNITS = ("mm", "deg", "g", "count", "g/cm3", "kgf*cm", "N*m", "V", "A", "ohm", "s")
#: One kilogram-force centimetre in newton metres: standard gravity, by definition.
KGF_CM_IN_NM = 0.0980665
#: The units a torque rating may be printed in, and each in N*m.
TORQUE_UNITS = {"N*m": 1.0, "kgf*cm": KGF_CM_IN_NM}
#: What a torque rating is: the figure at which a motor stops, or the one a
#: stepper holds standing still. Neither is a torque it sustains.
TORQUE_KINDS = ("stall", "holding")
INTERFACE_KINDS = ("hole", "port", "button", "shaft", "bore", "face", "seat")
#: Strength of a status, for a value derived from others: it is never stronger
#: than the weakest value it is computed from.
_RANK = {"single-source": 1, "verified": 2, "measured": 2, "outcome-corrected": 2}

_ENTRY_KEYS = {"id", "name", "aliases", "category", "kind", "revision", "variants",
               "status", "frame", "body", "params", "interfaces", "keepouts",
               "sources", "notes", "ratings"}
_ID = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")
_PARAM = re.compile(r"[a-z][a-z0-9_]*\Z")
MAX_FILE_BYTES = 256_000
MAX_FILES = 2000


# ─── validation ─────────────────────────────────────────────────────────────

def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _text(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def _evaluate(formula: str, names: dict[str, float]) -> float:
    """A formula over the entry's own parameters: numbers, names, + - * / ()."""
    def walk(n):
        if isinstance(n, ast.Expression):
            return walk(n.body)
        if isinstance(n, ast.Constant) and _number(n.value):
            return float(n.value)
        if isinstance(n, ast.Name) and n.id in names:
            return names[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = walk(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = walk(n.left), walk(n.right)
            return {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b,
                    ast.Div: a / b if b else math.nan}[type(n.op)]
        raise ValueError("only numbers, parameter names and + - * / are allowed")
    return walk(ast.parse(formula, mode="eval"))


_FORMULA_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
                  ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)


def _formula_names(formula: str) -> list[str]:
    nodes = list(ast.walk(ast.parse(formula, mode="eval")))
    if not all(isinstance(n, _FORMULA_NODES) for n in nodes):
        raise ValueError("only numbers, parameter names and + - * / are allowed")
    return [n.id for n in nodes if isinstance(n, ast.Name)]


def validate_source(sid: str, src) -> list[str]:
    """Problems with one entry of the source table."""
    where = f"source {sid!r}"
    if not isinstance(src, dict):
        return [f"{where}: not an object"]
    out = []
    for key in ("kind", "publisher", "title", "url", "retrieved", "redistribution", "licence"):
        if not _text(src.get(key)):
            out.append(f"{where}: no {key}")
    if src.get("kind") and src["kind"] not in KINDS:
        out.append(f"{where}: kind {src['kind']!r} is not one of {', '.join(KINDS)}")
    if _text(src.get("url")) and not src["url"].startswith(("https://", "http://")):
        out.append(f"{where}: url is not a web address")
    if _text(src.get("retrieved")):
        try:
            day = datetime.date.fromisoformat(src["retrieved"])
            if day > datetime.date.today() + datetime.timedelta(days=1):
                out.append(f"{where}: retrieved {src['retrieved']} is in the future")
        except ValueError:
            out.append(f"{where}: retrieved {src['retrieved']!r} is not a date (YYYY-MM-DD)")
    if src.get("redistribution") and src["redistribution"] not in REDISTRIBUTION + ("unstated", "forbidden"):
        out.append(f"{where}: redistribution {src['redistribution']!r} is not one of "
                   f"{', '.join(REDISTRIBUTION + ('unstated', 'forbidden'))}")
    return out


def _check_sources(where: str, ids, sources: dict) -> list[str]:
    """Every id exists and may be cited."""
    if not isinstance(ids, list) or not ids:
        return [f"{where}: no source"]
    out = []
    for sid in ids:
        src = sources.get(sid) if isinstance(sid, str) else None
        if not isinstance(src, dict):
            out.append(f"{where}: source {sid!r} is not in the source table")
        elif src.get("redistribution") not in REDISTRIBUTION:
            out.append(f"{where}: source {sid!r} has redistribution "
                       f"{src.get('redistribution')!r}: its numbers may not be recorded")
    return out


def _check_param(entry_id: str, name: str, p, sources: dict) -> list[str]:
    where = f"{entry_id}.{name}"
    if not isinstance(p, dict):
        return [f"{where}: not an object"]
    out = []
    if not _PARAM.match(name):
        out.append(f"{where}: parameter names are lower-case letters, digits and _")
    if not _number(p.get("value")):
        out.append(f"{where}: value is not a finite number")
    if p.get("unit") not in UNITS:
        out.append(f"{where}: unit {p.get('unit')!r} is not one of {', '.join(UNITS)}")
    tol = p.get("tol")
    if tol is not None and not (isinstance(tol, list) and len(tol) == 2 and all(map(_number, tol))
                                and tol[0] <= tol[1]):
        out.append(f"{where}: tol is null or [lower deviation, upper deviation] with lower <= upper")
    status = p.get("status")
    if status not in STATUSES:
        out.append(f"{where}: status {status!r} is not one of {', '.join(STATUSES)}")
    formula = p.get("formula")
    cited = p.get("source")
    # a derived value may cite sources only to say what else agrees with it
    if formula is None or cited:
        out += _check_sources(where, cited, sources)
    if "tol_source" in p:
        if tol is None:
            out.append(f"{where}: tol_source without a tol")
        else:
            out += _check_sources(f"{where}.tol_source", p["tol_source"], sources)
    known = [sources[s] for s in (cited if isinstance(cited, list) else [])
             if isinstance(s, str) and isinstance(sources.get(s), dict)]
    if formula is not None:
        pass        # its status is held to its inputs' by `_check_derived`
    elif status == "verified":
        kinds = {s.get("kind") for s in known}
        pubs = {s.get("publisher") for s in known}
        if len(kinds) < 2 or len(pubs) < 2:
            out.append(f"{where}: verified needs sources of two different kinds from two different "
                       f"publishers, got kinds {sorted(map(str, kinds))} and {len(pubs)} publisher(s)")
    elif status == "measured":
        if not any(s.get("kind") == "measured" for s in known):
            out.append(f"{where}: measured needs a source of kind 'measured'")
    elif status == "outcome-corrected" and not _text(p.get("note")):
        out.append(f"{where}: outcome-corrected needs a note saying what corrected it")
    return out


def _check_derived(entry_id: str, params: dict) -> list[str]:
    out = []
    for name, p in params.items():
        formula = p.get("formula") if isinstance(p, dict) else None
        if formula is None:
            continue
        where = f"{entry_id}.{name}"
        if not isinstance(formula, str):
            out.append(f"{where}: formula is not a string")
            continue
        try:
            names = _formula_names(formula)
            values = {}
            for n in names:
                q = params.get(n)
                if n == name or not isinstance(q, dict) or not _number(q.get("value")):
                    raise ValueError(f"{n!r} is not another parameter of this entry")
                if q.get("formula") is not None:
                    raise ValueError(f"{n!r} is itself derived")
                values[n] = float(q["value"])
            result = _evaluate(formula, values)
        except (ValueError, SyntaxError) as exc:
            out.append(f"{where}: formula {formula!r}: {exc}")
            continue
        if _number(p.get("value")) and not math.isclose(result, p["value"], abs_tol=1e-6):
            out.append(f"{where}: value {p['value']} is not {formula} = {result:g}")
        weakest = min((_RANK.get(params[n].get("status"), 0) for n in names), default=0)
        if _RANK.get(p.get("status"), 0) > weakest:
            out.append(f"{where}: status {p.get('status')!r} is stronger than the values it is "
                       f"computed from")
    return out


def _quantity(value, names) -> float:
    """A number, or an expression over the entry's parameters (`names`):
    what a frame's origin and a body step's size may be."""
    if _number(value):
        return float(value)
    if not isinstance(value, str):
        raise ValueError("a number or an expression over the parameters")
    for n in _formula_names(value):
        if n not in names:
            raise ValueError(f"{n!r} is not a parameter of this entry")
    return _evaluate(value, names)


def _check_frame(where: str, item: dict, params: dict) -> list[str]:
    """An interface's `frame`: where it is in the part's own frame and which
    way it points. Every number is a literal or a formula over the entry's own
    parameters, so a frame holds no number of its own."""
    frame = item.get("frame")
    if frame is None:
        return []
    if not (isinstance(frame, dict) and set(frame) <= {"origin", "axis"}):
        return [f"{where}: frame is {{origin: [x, y, z], axis: [x, y, z]}}"]
    out = []
    values = {n: float(p["value"]) for n, p in params.items()
              if isinstance(p, dict) and _number(p.get("value"))}
    for key in ("origin", "axis"):
        triple = frame.get(key)
        if not (isinstance(triple, list) and len(triple) == 3):
            out.append(f"{where}: frame.{key} is three values [x, y, z]")
            continue
        try:
            nums = [_quantity(v, values) for v in triple]
        except (ValueError, SyntaxError) as exc:
            out.append(f"{where}: frame.{key}: {exc}")
            continue
        if key == "axis" and math.sqrt(sum(v * v for v in nums)) < 1e-9:
            out.append(f"{where}: frame.axis is the zero vector")
    for name in item.get("params") or []:
        if name not in params:
            out.append(f"{where}: params names {name!r}, which is not a parameter of this entry")
    for key in ("dia", "outer_dia"):
        if key in item:
            try:
                _quantity(item[key], values)
            except (ValueError, SyntaxError) as exc:
                out.append(f"{where}: {key}: {exc}")
    return out


def _check_listed(entry_id: str, what: str, items, sources: dict, kinds=None,
                  params: dict | None = None) -> list[str]:
    """Interfaces and keep-outs: named, sourced, and (keep-outs) explained."""
    if not isinstance(items, list):
        return [f"{entry_id}: {what} is not a list"]
    out = []
    for i, item in enumerate(items):
        where = f"{entry_id}.{what}[{i}]"
        if not isinstance(item, dict) or not _text(item.get("name")):
            out.append(f"{where}: needs a name")
            continue
        if kinds and item.get("kind") not in kinds:
            out.append(f"{where}: kind {item.get('kind')!r} is not one of {', '.join(kinds)}")
        if what == "keepouts" and not _text(item.get("why")):
            out.append(f"{where}: a keep-out says why, in words the user is shown")
        if item.get("status") not in STATUSES:
            out.append(f"{where}: status {item.get('status')!r} is not one of {', '.join(STATUSES)}")
        out += _check_sources(where, item.get("source"), sources)
        if what == "interfaces":
            out += _check_frame(where, item, params or {})
    if what == "interfaces":
        names = [it.get("name") for it in items if isinstance(it, dict)]
        out += [f"{entry_id}.interfaces: the name {n!r} is used twice"
                for n in sorted({n for n in names if names.count(n) > 1}, key=str)]
    return out


#: A solid is built from these steps, each `add`ed to or `cut` from what is
#: there. Along the part's Z axis from `z0` to `z1`. The name `length` is the
#: one number an entry does not hold: a screw's length is chosen per use.
BODY_SHAPES = {"cylinder": ("dia",), "hex_prism": ("across_flats",),
               "box": ("x0", "x1", "y0", "y1")}
#: Keys a shape MAY carry besides its sizes: a cylinder's centre (default 0, 0).
BODY_OPTIONAL = {"cylinder": ("cx", "cy")}
BODY_OPS = ("add", "cut")
BODY_USE = "length"


def _check_body(entry_id: str, body, params: dict) -> list[str]:
    where = f"{entry_id}.body"
    if not isinstance(body, list) or not body:
        return [f"{where}: a list of steps"]
    values = {n: float(p["value"]) for n, p in params.items()
              if isinstance(p, dict) and _number(p.get("value"))}
    values[BODY_USE] = 1.0
    out = []
    for i, step in enumerate(body):
        label = f"{where}[{i}]"
        if not isinstance(step, dict) or step.get("op") not in BODY_OPS \
                or step.get("shape") not in BODY_SHAPES:
            out.append(f"{label}: {{op: add|cut, shape: {'|'.join(BODY_SHAPES)}, ...}}")
            continue
        if i == 0 and step["op"] != "add":
            out.append(f"{label}: the first step adds")
        want = set(BODY_SHAPES[step["shape"]]) | {"op", "shape", "z0", "z1"}
        extra = set(BODY_OPTIONAL.get(step["shape"], ()))
        if not want <= set(step) <= want | extra:
            out.append(f"{label}: a {step['shape']} has exactly {', '.join(sorted(want))}"
                       + (f" and may have {', '.join(sorted(extra))}" if extra else ""))
            continue
        try:
            nums = {k: _quantity(step[k], values) for k in set(step) - {"op", "shape"}}
        except (ValueError, SyntaxError) as exc:
            out.append(f"{label}: {exc}")
            continue
        if nums["z1"] <= nums["z0"]:
            out.append(f"{label}: z1 must be above z0")
        if step["shape"] == "box":
            if nums["x1"] <= nums["x0"] or nums["y1"] <= nums["y0"]:
                out.append(f"{label}: x1 must be above x0 and y1 above y0")
        elif any(nums[k] <= 0 for k in BODY_SHAPES[step["shape"]]):
            out.append(f"{label}: a size of 0 or less")
    return out


def _check_ratings(entry_id: str, ratings, params: dict) -> list[str]:
    """`ratings` says which parameters are a bought part's limits. It holds no
    number: `{"torque": {"param": ..., "kind": "stall" | "holding",
    "at": the parameter it is stated at}}`."""
    if not (isinstance(ratings, dict) and set(ratings) <= {"torque"}):
        return [f"{entry_id}: ratings is an object with `torque`"]
    out = []
    for name, r in ratings.items():
        where = f"{entry_id}.ratings.{name}"
        if not (isinstance(r, dict) and set(r) <= {"param", "kind", "at"}):
            out.append(f"{where}: {{param, kind, at}}")
            continue
        p = params.get(r.get("param"))
        if not (isinstance(p, dict) and p.get("unit") in TORQUE_UNITS):
            out.append(f"{where}: param names a torque parameter ({', '.join(TORQUE_UNITS)})")
        if r.get("kind") not in TORQUE_KINDS:
            out.append(f"{where}: kind is one of {', '.join(TORQUE_KINDS)}")
        if "at" in r and r["at"] not in params:
            out.append(f"{where}: at names {r['at']!r}, which is not a parameter of this entry")
    return out


def validate_entry(entry, sources: dict) -> list[str]:
    """Problems with one entry, against the source table it cites."""
    if not isinstance(entry, dict):
        return ["entry is not an object"]
    eid = entry.get("id")
    if not (isinstance(eid, str) and _ID.match(eid)):
        return [f"id {eid!r}: lower-case letters, digits and . _ -"]
    out = []
    stray = sorted(set(entry) - _ENTRY_KEYS)
    if stray:
        out.append(f"{eid}: unknown field(s) {', '.join(stray)}")
    if not _text(entry.get("name")):
        out.append(f"{eid}: no name")
    aliases = entry.get("aliases", [])
    if not (isinstance(aliases, list) and all(_text(a) for a in aliases)):
        out.append(f"{eid}: aliases is a list of non-empty strings")
    if entry.get("category") not in CATEGORIES:
        out.append(f"{eid}: category {entry.get('category')!r} is not one of {', '.join(CATEGORIES)}")
    if "kind" in entry and entry["kind"] not in PART_KINDS:
        out.append(f"{eid}: kind {entry['kind']!r} is not one of {', '.join(PART_KINDS)}")
    if not _text(entry.get("revision")):
        out.append(f"{eid}: no revision (a Pi 5 is not a Pi 4: say which one this is)")
    variants = entry.get("variants", [])
    if not (isinstance(variants, list) and all(_text(v) for v in variants)):
        out.append(f"{eid}: variants is a list of non-empty strings")
    status = entry.get("status", "active")
    if status not in ENTRY_STATUSES:
        out.append(f"{eid}: status {status!r} is not one of {', '.join(ENTRY_STATUSES)}")
    params = entry.get("params", {})
    if not isinstance(params, dict):
        return out + [f"{eid}: params is not an object"]
    if status == "proposed":
        if params or entry.get("interfaces") or entry.get("keepouts") or entry.get("body") \
                or entry.get("ratings"):
            out.append(f"{eid}: a proposed entry carries no numbers: no params, interfaces, keep-outs or body")
        return out
    if not params:
        out.append(f"{eid}: an active entry has parameters; one without is `proposed`")
    local = entry.get("sources", {})
    if not isinstance(local, dict):
        return out + [f"{eid}: sources is not an object"]
    table = {**sources, **local}
    for sid, src in local.items():
        out += validate_source(sid, src)
    for name, p in params.items():
        out += _check_param(eid, str(name), p, table)
    out += _check_derived(eid, params)
    out += _check_listed(eid, "interfaces", entry.get("interfaces", []), table, INTERFACE_KINDS,
                         params)
    out += _check_listed(eid, "keepouts", entry.get("keepouts", []), table)
    if "body" in entry:
        out += _check_body(eid, entry["body"], params)
    if "ratings" in entry:
        out += _check_ratings(eid, entry["ratings"], params)
    return out


#: Words that say nothing about which part is meant.
_STOP = {"a", "an", "the", "for", "of", "with", "mm", "please", "find", "look", "up", "me",
         "what", "is", "are", "size", "sizes", "dimension", "dimensions", "part", "specs",
         "spec", "and", "to", "in", "on", "my", "i", "need", "want", "get", "give"}


def tokens(text: str) -> list[str]:
    """The words and numbers of a name or query, lower-case, without the words
    that say nothing; a thread size (m3, m2.5) stays one word."""
    return [t for t in re.findall(r"m\d+(?:\.\d+)?|\d+(?:\.\d+)?|[a-z]+", str(text).lower())
            if t not in _STOP]


def _names(entry: dict) -> list[str]:
    return [entry.get("id", ""), entry.get("name", "")] + list(entry.get("aliases") or [])


def validate_all(entries: dict[str, dict]) -> list[str]:
    """What only shows across entries: an alias two entries share answers
    neither of them, so it is a defect, not a tie."""
    out = []
    owner: dict[tuple, str] = {}
    for eid, entry in sorted(entries.items()):
        seen = set()
        for alias in (entry.get("aliases") or []):
            key = tuple(tokens(alias))
            if not key:
                out.append(f"{eid}: alias {alias!r} has no words")
            elif key in seen:
                out.append(f"{eid}: alias {alias!r} is listed twice")
            seen.add(key)
        for name in _names(entry)[1:]:
            key = tuple(tokens(name))
            other = owner.get(key)
            if other and other != eid:
                out.append(f"{name!r} names both {other} and {eid}: a query for it could not be answered")
            owner.setdefault(key, eid)
    for eid in sorted(entries):
        other = owner.get(tuple(tokens(eid)))
        if other and other != eid:
            out.append(f"the id {eid!r} is also a name of {other}")
    return out


# ─── loading ────────────────────────────────────────────────────────────────

@dataclass
class Library:
    entries: dict[str, dict] = field(default_factory=dict)
    sources: dict[str, dict] = field(default_factory=dict)
    #: Everything that was left out and why, one line each. Empty for a
    #: library that loaded whole.
    problems: list[str] = field(default_factory=list)
    #: Entry ids that came from the project folder, not the built-in set.
    private: set[str] = field(default_factory=set)
    #: Entry ids from the user's own library (`user_parts_dir`): added by the
    #: user through Intuition CAD, on this Mac, in no project.
    mine: set[str] = field(default_factory=set)


def _read_json(path: Path, root: Path, problems: list[str]):
    try:
        if not path.resolve().is_relative_to(root.resolve()):
            problems.append(f"{path.name}: outside the parts folder, not read")
            return None
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"{path.name}: over {MAX_FILE_BYTES} bytes, not read")
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        problems.append(f"{path.name}: not read ({type(exc).__name__}: {exc})")
        return None


def _add_source(table: dict, sid: str, src: dict, where: str, problems: list[str]) -> None:
    """Put one source in the table. The first definition of an id is kept; a
    later one that differs is named in `problems`, never merged silently.

    Families add their sources inline, each entry carrying its own copy
    (PARTS_LIBRARY.md, step 4), so one id can arrive many times. Identical
    copies are the normal case. A differing copy is a citation that says two
    things (another page, another date, another licence), and the entries
    citing it would otherwise be shown whichever copy happened to load first.
    """
    if sid not in table:
        table[sid] = src
    elif table[sid] != src:
        problems.append(f"{where}: source {sid!r} differs from the copy already loaded "
                        f"(the first is kept; give the new one its own id)")


def _load_folder(root: Path, lib: Library, private: bool, mine: bool = False) -> None:
    if not root.is_dir():
        return
    table = lib.sources
    declared = _read_json(root / SOURCES_FILE, root, lib.problems) if (root / SOURCES_FILE).exists() else {}
    if not isinstance(declared, dict):
        lib.problems.append(f"{SOURCES_FILE}: not an object")
        declared = {}
    for sid, src in list(declared.items()):
        bad = validate_source(sid, src)
        if bad:
            lib.problems += bad
            declared.pop(sid)
    for sid, src in declared.items():
        _add_source(table, sid, src, SOURCES_FILE, lib.problems)
    files = sorted(p for p in root.rglob("*.json") if p.name != SOURCES_FILE)
    if len(files) > MAX_FILES:
        lib.problems.append(f"{len(files)} parts files: only the first {MAX_FILES} are read")
        files = files[:MAX_FILES]
    for path in files:
        entry = _read_json(path, root, lib.problems)
        if entry is None:
            continue
        bad = validate_entry(entry, table)
        if bad:
            lib.problems += [f"{path.name}: {b}" for b in bad]
            continue
        eid = entry["id"]
        if eid in lib.entries and not private:
            lib.problems.append(f"{path.name}: id {eid!r} is already used by another built-in entry")
            continue
        lib.entries[eid] = entry
        lib.private.discard(eid)
        lib.mine.discard(eid)
        if private:
            (lib.mine if mine else lib.private).add(eid)
        for sid, src in (entry.get("sources") or {}).items():
            _add_source(table, sid, src, path.name, lib.problems)


def load(project_dir: str | Path | None = None, root: Path | None = None,
         user_dir: str | Path | None = None) -> Library:
    """The built-in library, with the user's own entries (*user_dir*) and then
    the project's own `parts/` merged over it.

    Data only: reading it needs no kernel and no network. A file that fails
    validation is left out and named in `problems`; the rest still loads.
    """
    lib = Library()
    _load_folder(Path(root) if root else ROOT, lib, private=False)
    if user_dir:
        _load_folder(Path(user_dir), lib, private=True, mine=True)
    if project_dir:
        _load_folder(Path(project_dir) / "parts", lib, private=True)
    for bad in validate_all(lib.entries):
        lib.problems.append(bad)
    return lib


# ─── the lookup ─────────────────────────────────────────────────────────────

#: How well a query must cover a name to count at all.
MIN_SCORE = 0.5
MAX_CANDIDATES = 6
_LENGTH = re.compile(r"\b(m\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\b", re.I)


def _query_words(query: str) -> tuple[list[str], list[str]]:
    """The words of a query, and what was set aside: `M3x10` names the size M3;
    the length is chosen per use and is no part of the entry."""
    ignored = []

    def size_only(m):
        ignored.append(f"length {m.group(2)} mm")
        return m.group(1)
    text = _LENGTH.sub(size_only, query)
    return tokens(text), ignored


def _score(q: set[str], name_tokens: list[str]) -> float:
    """3 for the name itself, 2 and a little for a name the query contains in
    full (the longer, the more specific), else how much they share (Dice)."""
    t = set(name_tokens)
    if not t:
        return 0.0
    if q == t:
        return 3.0
    if t <= q:
        return 2.0 + len(t) / 100
    inter = len(q & t)
    return 2 * inter / (len(q) + len(t)) if inter else 0.0


def search(lib: Library, query: str) -> dict:
    """Match a query against names and aliases. No model.

    `found`: one entry. `ambiguous`: several, returned as candidates for the
    caller to ask about, never picked between. `none`: nothing, with the
    nearest by words (marked as not matching) so the miss is not a dead end.
    A word with a digit in it (a size, a standard number, a revision) must
    appear in an entry for the entry to match: an M4 is not an M3, a Pi 5 is
    not a Pi 4.
    """
    words, ignored = _query_words(query)
    q = set(words)
    hard = {w for w in q if any(c.isdigit() for c in w)}
    soft = q - hard
    scored, near = [], []
    for eid, entry in lib.entries.items():
        names = _names(entry)
        universe = set().union(*(tokens(n) for n in names))
        # a name that shares only the size says nothing about the part asked for
        best = max((_score(q, tokens(n)) for n in names if not soft or soft & set(tokens(n))),
                   default=0.0)
        if best < MIN_SCORE:
            continue
        if hard - universe:
            near.append((best, eid))
            continue
        scored.append((best, eid))
    scored.sort(key=lambda s: (-s[0], s[1]))
    base = {"query": query, "ignored": ignored}
    if not q or not scored:
        near.sort(key=lambda s: (-s[0], s[1]))
        return {**base, "status": "none",
                "near": [{"id": e, "name": lib.entries[e]["name"]} for _, e in near[:3]]}
    top = scored[0][0]
    if top >= 2.0:
        winners = [e for s, e in scored if abs(s - top) < 1e-9]
        also = [e for s, e in scored if s >= 2.0 and e not in winners]
    else:
        winners, also = [e for _, e in scored], []
    if len(winners) == 1:
        return {**base, "status": "found", "entry": winners[0], "also": also,
                "exact": top >= 3.0, "loose": top < 2.0}
    return {**base, "status": "ambiguous", "candidates": winners[:MAX_CANDIDATES],
            "more": max(0, len(winners) - MAX_CANDIDATES)}


# ─── what the tool returns ──────────────────────────────────────────────────

def _g(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".")


def _param_line(name: str, p: dict) -> str:
    line = f"  {name} = {_g(p['value'])} {p['unit']}"
    if p.get("tol"):
        lo, hi = p["tol"]
        line += f", tol {lo:+g} / {hi:+g}" if (lo or hi) else ""
    if p.get("formula"):
        line += f" = {p['formula']}"
    cited = ", ".join(p.get("source") or [])
    line += f"  [{p['status']}" + (f"; {cited}" if cited else "")
    if p.get("tol") and p.get("tol_source"):
        line += f"; tol from {', '.join(p['tol_source'])}"
    return line + "]"


def torque_rating(entry: dict) -> dict | None:
    """A bought part's torque limit as its entry states it, with the same
    figure in N*m; None when the entry states none."""
    r = (entry.get("ratings") or {}).get("torque")
    if not r:
        return None
    p = entry["params"][r["param"]]
    at = entry["params"].get(r.get("at")) if r.get("at") else None
    return {"param": r["param"], "kind": r["kind"], "value": p["value"], "unit": p["unit"],
            "nm": round(p["value"] * TORQUE_UNITS[p["unit"]], 6), "source": list(p["source"]),
            "status": p["status"],
            "at": f"{at['value']:g} {at['unit']}" if at else ""}


def rating_words(r: dict) -> str:
    """One line for a rating: the printed figure, in N*m, and what it is not."""
    printed = f"{r['value']:g} {r['unit']}" + (f" = {r['nm']:.4g} N*m" if r["unit"] != "N*m" else "")
    at = f" at {r['at']}" if r["at"] else ""
    return (f"{r['kind']} torque {printed}{at} ({r['status']}; the {r['kind']} figure, not a "
            f"torque it sustains in motion)")


def render_entry(lib: Library, eid: str) -> str:
    """One entry as the numbers and where each came from."""
    e = lib.entries[eid]
    kind = kind_of(e)
    lines = [f"{e['name']}  [{eid}]  category {e['category']}, kind {kind}",
             f"Revision: {e['revision']}"]
    if kind == "bought":
        lines.append("BOUGHT: one purchased unit. In a design program `library_part(\"" + eid + "\").at(...)` "
                     "builds it where the entry has a solid, with its interfaces; a stand-in for it "
                     "says `add_body(name, shape, kind=\"bought\", library=\"" + eid + "\", mass_g=, "
                     "mass_source=)`. Its walls and mass are the maker's, not a printed part's. "
                     "`mount(body, on=, by=[screws])` says what carries it and makes it its own "
                     "part, so a joint it drives names that part.")
    elif kind == "hardware":
        lines.append("HARDWARE: bought by standard and size, in quantity. Place it with "
                     "`library_part(\"" + eid + "\", ...).at(...)`; held by its thread.")
    if e.get("variants"):
        lines.append("Variants sharing this body: " + ", ".join(e["variants"]))
    if e.get("frame"):
        lines.append(f"Frame: {e['frame']}")
    if eid in lib.private:
        lines.append("From this project's own parts folder (private to the project).")
    if eid in lib.mine:
        lines.append("From the user's own library: added through Intuition CAD, from the sources below.")
    if e.get("status") == "proposed":
        lines.append("STATUS PROPOSED: this part is known by name and has NO numbers in the library. "
                     "Nothing here may be used as a dimension.")
    else:
        lines.append("Parameters (millimetres unless said; tol is the deviation from the value, "
                     "lower / upper):")
        lines += [_param_line(n, p) for n, p in e["params"].items()]
    rated = torque_rating(e) if e.get("status") != "proposed" else None
    if rated:
        lines.append("Rating: " + rating_words(rated) + ".")
    for what in ("interfaces", "keepouts"):
        for item in e.get(what) or []:
            lines.append(f"{what[:-1].capitalize()} {item['name']} ({item.get('kind', 'keep-out')}): "
                         + json.dumps({k: v for k, v in item.items() if k not in ("name", "kind")},
                                      ensure_ascii=False))
    if e.get("body"):
        lines.append("Solid: yes, `place_part` can place it (id " + eid + ", revision as above)"
                     + (", with a length_mm chosen per use." if uses_length(e) else "."))
    used = []
    for p in e.get("params", {}).values():
        for key in ("source", "tol_source"):
            used += [s for s in p.get(key) or [] if s not in used]
    if used:
        lines.append("Sources:")
        local = e.get("sources") or {}
        for sid in used:
            s = lib.sources.get(sid) or local.get(sid) or {}
            lines.append(f"  {sid}: {s.get('kind')}, {s.get('publisher')}, \"{s.get('title')}\", "
                         f"{s.get('url')}, retrieved {s.get('retrieved')}, {s.get('pages', 'no page given')}")
    if e.get("notes"):
        lines.append("Notes: " + e["notes"])
    return "\n".join(lines)


def render(lib: Library, result: dict, research: bool = True) -> str:
    """The reply to `part(query)`, as text for a model: numbers with sources."""
    head = []
    if result.get("ignored"):
        head.append(f"(Set aside: {'; '.join(result['ignored'])}: a part is by size, "
                    "the length is chosen per use.)")
    if result["status"] == "found":
        body = render_entry(lib, result["entry"])
        if result.get("loose"):
            body = ("Closest match by words only, check it is the part meant:\n" + body)
        if result.get("also"):
            body += ("\nAlso matched, less exactly: "
                     + ", ".join(f"{lib.entries[e]['name']} [{e}]" for e in result["also"]))
        return "\n".join(head + [body])
    if result["status"] == "ambiguous":
        lines = [f"{len(result['candidates']) + result['more']} parts match \"{result['query']}\". "
                 "Do not choose between them silently: ask which is meant, or say which you took."]
        lines += [f"  {e}: {lib.entries[e]['name']}; {lib.entries[e]['revision']}"
                  for e in result["candidates"]]
        if result["more"]:
            lines.append(f"  ...and {result['more']} more: narrow the query.")
        return "\n".join(head + lines)
    lines = [f"No part in the library matches \"{result['query']}\"."]
    if result.get("near"):
        lines.append("Nearest by words, NOT a match (a size or revision differs): "
                     + "; ".join(f"{n['name']} [{n['id']}]" for n in result["near"]))
    lines.append("Do not fill in its dimensions from memory. "
                 + ("Use `research` to look the part up: what it finds is a proposed entry, never verified."
                    if research else
                    "Ask the user for the dimensions, or say that a figure is an assumption."))
    return "\n".join(head + lines)


_default: Library | None = None


def library(project_dir: str | Path | None = None) -> Library:
    """The built-in library and the user's own entries (loaded once), with the
    project's parts over them."""
    global _default
    if project_dir:
        return load(project_dir, user_dir=user_parts_dir())
    if _default is None:
        _default = load(user_dir=user_parts_dir())
    return _default


def forget() -> None:
    """Drop the loaded library, so the next `library()` reads the folders
    again: after the user's own library gained an entry."""
    global _default
    _default = None


def part(query: str, project_dir: str | Path | None = None, research: bool = True) -> str:
    """`part(query)`: the library's answer as text. Read-only, no model."""
    query = " ".join(str(query or "").split())
    if not query:
        return "part needs a `query`: a part name, a standard and a size, e.g. \"M3 socket head cap screw\"."
    lib = library(project_dir)
    return render(lib, search(lib, query), research=research)


# ─── the solid and its frames, as numbers ───────────────────────────────────

class PartError(ValueError):
    """A part cannot be placed: unknown id, a revision the library no longer
    has, no solid defined for it. The message says what to do about it."""


def uses_length(entry: dict) -> bool:
    """True when the entry's solid takes a length chosen per use (a screw)."""
    return any(BODY_USE in re.findall(r"[a-z_][a-z0-9_]*", str(v))
               for step in entry.get("body") or []
               for k, v in step.items() if k not in ("op", "shape"))


def kind_of(entry: dict) -> str:
    """What the entry IS to a design: its own `kind`, else its category's."""
    return entry.get("kind") or KIND_OF_CATEGORY.get(entry.get("category"), "bought")


def entry_mass(entry: dict, lib: "Library") -> dict | None:
    """The maker's mass the entry states (`mass_typ`, else `mass_max`, in g),
    as `{g, key, source}` with the pages it was read from, or None. Nothing is
    looked up: an entry that states none has none."""
    for key, word in (("mass_typ", "typical"), ("mass_max", "maximum")):
        p = (entry.get("params") or {}).get(key)
        if isinstance(p, dict) and _number(p.get("value")) and p.get("unit", "g") == "g":
            cited = ", ".join(_source_words(s, lib) for s in p.get("source") or [])
            return {"g": float(p["value"]), "key": key,
                    "source": f"datasheet: parts library {entry['id']} {key} ({word}; "
                              f"{p.get('status', '')}): {cited}"}
    return None


def solid_spec(part_id: str, revision: str, length_mm: float | None = None,
               lib: Library | None = None) -> dict:
    """The entry *part_id* at *revision* as plain numbers a solid is built from.

    `{"id", "revision", "name", "category", "steps": [{op, shape, <sizes>, z0, z1}],
    "interfaces": [{name, kind, origin, axis, ...}], "length_mm"}`: every
    formula already evaluated, so the CAD kernel, which holds no library, is
    given only numbers. The id AND the revision must exist: a recipe step that
    names a revision the library no longer has fails with the revision it has
    now, instead of building a different part under the old name.
    """
    lib = lib or library()
    entry = lib.entries.get(str(part_id))
    if entry is None:
        like = sorted(e for e in lib.entries if str(part_id)[:6] and e.startswith(str(part_id)[:6]))
        raise PartError(
            f"the parts library has no entry {part_id!r}"
            + (f" (similar: {', '.join(like[:6])})" if like else "")
            + ". Look the part up with `part` and use its id")
    have = " ".join(str(entry["revision"]).split())
    if " ".join(str(revision or "").split()) != have:
        raise PartError(
            f"{part_id!r} is not at revision {str(revision)!r} in the library. "
            f"Its revision is {entry['revision']!r}: the recipe was written "
            f"against another revision, so the part is not rebuilt silently "
            f"as a different one. Use the revision above, and check the "
            f"dimensions with `part`")
    if entry.get("status") == "proposed" or not entry.get("body"):
        raise PartError(
            f"{part_id!r} has no solid defined in the library (it has "
            f"numbers"
            + (" and interfaces" if entry.get("interfaces") else "")
            + " but no `body`), so it cannot be placed yet")
    needs = uses_length(entry)
    if needs and length_mm is None:
        raise PartError(f"{part_id!r} takes a length: give length_mm (chosen per use, "
                        f"it is no part of the entry)")
    if not needs and length_mm is not None:
        raise PartError(f"{part_id!r} has no length: leave length_mm out")
    if needs and not (_number(length_mm) and length_mm > 0):
        raise PartError(f"length_mm must be a number above 0, got {length_mm!r}")
    values = {n: float(p["value"]) for n, p in entry["params"].items()}
    if needs:
        values[BODY_USE] = float(length_mm)
    steps = []
    for step in entry["body"]:
        steps.append({k: (v if k in ("op", "shape") else _quantity(v, values))
                      for k, v in step.items()})
    interfaces = []
    for item in entry.get("interfaces") or []:
        frame = item.get("frame")
        if not frame:
            continue
        row = {"name": item["name"], "kind": item["kind"],
               "origin": [_quantity(v, values) for v in frame["origin"]],
               "axis": [_quantity(v, values) for v in frame["axis"]]}
        for key in ("dia", "outer_dia"):
            if key in item:
                row[key] = _quantity(item[key], values)
        interfaces.append(row)
    out = {"id": entry["id"], "revision": entry["revision"], "name": entry["name"],
           "category": entry.get("category"), "kind": kind_of(entry),
           "steps": steps, "interfaces": interfaces,
           "length_mm": float(length_mm) if needs else None}
    mass = entry_mass(entry, lib)
    if mass is not None:
        out["mass"] = mass          # the maker's number: `mass` counts it, sourced
    density = entry["params"].get("density")
    if density is not None and density.get("unit") == "g/cm3":
        # The part's mass then counts: `mass` reads it with this source.
        cited = ", ".join(_source_words(s, lib) for s in density.get("source") or [])
        out["density"] = {"g_cm3": float(density["value"]),
                          "source": f"parts library {entry['id']}: {cited}"}
    return out


def _source_words(sid, lib):
    src = lib.sources.get(sid) or {}
    return f"{src.get('publisher', sid)}, {src.get('url', '')}".strip(", ")


def main(argv: list[str]) -> int:
    lib = load()
    if len(argv) > 1:
        print(part(" ".join(argv[1:])))
        return 0
    kinds: dict[str, int] = {}
    for e in lib.entries.values():
        kinds[e["category"]] = kinds.get(e["category"], 0) + 1
    print(f"{len(lib.entries)} entries ({', '.join(f'{n} {k}' for k, n in sorted(kinds.items()))}), "
          f"{len(lib.sources)} sources, {len(lib.problems)} problem(s).")
    for p in lib.problems:
        print("  PROBLEM:", p)
    return 1 if lib.problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
