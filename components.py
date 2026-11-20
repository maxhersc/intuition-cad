"""Project parts: components a chat designed for every chat in the project to
design around (PROJECT_WORKSPACE.md, 3).

A COMPONENT is a part the user USES rather than makes: a screw, an Arduino, a
computer, a fan. A chat designs it like any part; when the part is right, the
lead publishes it (`component` tool, action `publish`) and it becomes a record
in the project folder, beside the files the user keeps:

    <project>/components/<id>.json    the record (below)
    <project>/components/<id>.brep    its exact solid, written by the kernel

so it travels with the project and with its git history, and every chat in the
project can `@` it, look it up (`component` action `show`) and place it in its
own design by mates (`place_part` with `part_id` `component:<id>`), as a
`reference` that is never exported. The solid is the kernel's own BREP, not a
mesh, so a placed component is the same exact solid the chat built.

THE NUMBERS ARE HONEST OR MARKED. This project's rule is that no dimension
comes from memory (PARTS_LIBRARY.md). A component's stated dimensions each say
where they came from, and the harness checks the claim instead of trusting it:

    research  a fact `research.py` VERIFIED in this chat (its quote was found
              on the page it was fetched from); named by the fact's field,
              and the value must be that fact's number
    user      the user's own words: the quote must appear in what the user
              wrote in this chat, and the number in the quote
    measured  read off the solid as built (its overall size); the harness
              compares it with the kernel's bounding box

A dimension whose source does not check is kept but marked UNCHECKED, and a
record with any unchecked dimension (or none at all) is `unverified`, shown
so on its card and said so to every agent that is told about it. Nothing
silently designs around a guess.

INTERFACES are what other parts mate to: a `seat` (a flat face the part rests
on), a `shaft` or `bore` (an axis), and `hole` / `port` / `face` for the lead
to read. A frame (origin, axis) is in the component's own coordinates, which
are the design's coordinates when it was published. The kernel checks every
seat and axis against the solid when the component is placed (`parts.build`),
so a frame that is not on the solid is refused there, not discovered later.

No model and no network. The kernel is reached only through the functions the
caller passes (`export`), so this module tests without one.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

FORMAT = 1
FOLDER = "components"
PREFIX = "component:"

MAX_NAME = 80
MAX_SUMMARY = 600
MAX_DIMENSIONS = 40
MAX_INTERFACES = 24
MAX_COMPONENTS = 200
MAX_RECORD_BYTES = 200_000
MAX_BREP_BYTES = 40_000_000

SOURCES = ("research", "user", "measured")
INTERFACE_KINDS = ("seat", "shaft", "bore", "hole", "port", "face")
#: The kinds the kernel can place a part by (`parts.solve`).
MATE_KINDS = ("seat", "shaft", "bore")
UNITS = ("mm", "deg", "g", "count")
#: How far a measured overall size may be from the kernel's box.
MEASURE_TOL_MM = 0.05
#: How far a research fact's number may be from the stated value.
VALUE_TOL = 1e-6

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z")


class ComponentError(ValueError):
    """A sentence for the lead or the user saying why."""


# ─── where they live ────────────────────────────────────────────────────────

def folder(project: str | Path | None) -> Path | None:
    """`<project>/components`, resolved; None with no project folder."""
    if not project:
        return None
    try:
        root = Path(project).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return root / FOLDER if root.is_dir() else None


def slug(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", str(name).lower())
    out = "-".join(words)[:62].strip("-")
    return out or "component"


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError, RuntimeError):
        return False


# ─── reading ────────────────────────────────────────────────────────────────

def load_all(project: str | Path | None) -> list[dict]:
    """Every readable record in the project, by name. A file that is not a
    record is skipped, never raised: a project folder is the user's."""
    base = folder(project)
    if base is None or not base.is_dir():
        return []
    out = []
    for path in sorted(base.glob("*.json"))[:MAX_COMPONENTS]:
        record = _read(base, path)
        if record is not None:
            out.append(record)
    return sorted(out, key=lambda r: r["name"].lower())


def _read(base: Path, path: Path) -> dict | None:
    try:
        if not _inside(base, path) or path.stat().st_size > MAX_RECORD_BYTES:
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("format") != FORMAT:
        return None
    if not isinstance(record.get("id"), str) or record["id"] != path.stem:
        return None
    if not isinstance(record.get("name"), str):
        return None
    record["brep_path"] = str(base / f"{record['id']}.brep")
    record["has_solid"] = (base / f"{record['id']}.brep").is_file()
    return record


def get(project: str | Path | None, component_id: str) -> dict | None:
    cid = str(component_id or "").removeprefix(PREFIX)
    base = folder(project)
    if base is None or not _ID.match(cid):
        return None
    path = base / f"{cid}.json"
    return _read(base, path) if path.is_file() else None


def find(project: str | Path | None, query: str) -> list[dict]:
    """Records whose id or name match *query*: the exact one alone when there
    is one, else every record whose name holds all the query's words."""
    q = str(query or "").strip().lower().removeprefix(PREFIX)
    if not q:
        return []
    records = load_all(project)
    exact = [r for r in records if r["id"] == q or r["name"].lower() == q]
    if exact:
        return exact
    words = re.findall(r"[a-z0-9]+", q)
    return [r for r in records if words and all(w in r["name"].lower() or w in r["id"] for w in words)]


# ─── checking what a chat claims ────────────────────────────────────────────

def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) < 1e9


def _vector(v) -> list[float] | None:
    if isinstance(v, (list, tuple)) and len(v) == 3 and all(_number(c) for c in v):
        return [float(c) for c in v]
    return None


def _numbers_in(text: str) -> list[float]:
    return [float(m) for m in re.findall(r"-?\d+(?:\.\d+)?", text.replace(",", "."))]


def check_dimensions(raw, *, facts: list[dict], user_words: list[str],
                     box: tuple[float, float, float] | None) -> list[dict]:
    """The stated dimensions, each with `checked` and, when it does not
    check, `why`. Never raises: an unreadable entry is dropped."""
    out = []
    said = "\n".join(str(w) for w in user_words).lower()
    verified = [f for f in facts or [] if isinstance(f, dict) and f.get("status") == "verified"]
    for item in (raw if isinstance(raw, list) else [])[:MAX_DIMENSIONS]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not _number(item.get("value")):
            continue
        unit = item.get("unit") if item.get("unit") in UNITS else "mm"
        row = {"name": item["name"].strip()[:60], "value": float(item["value"]), "unit": unit,
               "source": item.get("source") if item.get("source") in SOURCES else "",
               "checked": False}
        value = row["value"]
        if row["source"] == "research":
            field = str(item.get("fact") or item["name"]).strip().lower()
            match = [f for f in verified if str(f.get("field", "")).strip().lower() == field]
            if not match:
                row["why"] = f"no fact named {field!r} was verified by research in this chat"
            elif not any(_number(f.get("value_mm")) and abs(f["value_mm"] - value) <= VALUE_TOL * max(1, abs(value))
                         or value in _numbers_in(str(f.get("value", ""))) for f in match):
                row["why"] = f"the verified fact {field!r} does not say {value:g}"
            else:
                row["checked"] = True
                row["page"] = str(match[0].get("best_source") or match[0].get("source") or "")[:300]
                row["quote"] = str(match[0].get("quote") or "")[:300]
        elif row["source"] == "user":
            quote = str(item.get("quote") or "").strip()
            if not quote:
                row["why"] = "no quote of the user's words was given"
            elif quote.lower() not in said:
                row["why"] = "the user did not write that in this chat"
            elif value not in _numbers_in(quote):
                row["why"] = f"the user's words do not say {value:g}"
            else:
                row["checked"] = True
                row["quote"] = quote[:300]
        elif row["source"] == "measured":
            if box is None:
                row["why"] = "the solid could not be measured"
            elif unit != "mm" or not any(abs(value - side) <= MEASURE_TOL_MM for side in box):
                sides = " x ".join(f"{s:.2f}" for s in box)
                row["why"] = f"the solid as built is {sides} mm, and none of those is {value:g}"
            else:
                row["checked"] = True
        else:
            row["why"] = "no source was given (research, user or measured)"
        out.append(row)
    return out


def check_interfaces(raw) -> tuple[list[dict], list[str]]:
    """The interfaces as frames, and a sentence for each one dropped."""
    out, problems, names = [], [], set()
    for item in (raw if isinstance(raw, list) else [])[:MAX_INTERFACES]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        kind = item.get("kind")
        origin, axis = _vector(item.get("origin")), _vector(item.get("axis"))
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", name):
            problems.append(f"an interface name must be a word (letters, digits, _): {name!r}")
            continue
        if name in names:
            problems.append(f"two interfaces are named {name!r}")
            continue
        if kind not in INTERFACE_KINDS:
            problems.append(f"{name}: kind is one of {', '.join(INTERFACE_KINDS)}")
            continue
        if origin is None or axis is None or sum(c * c for c in axis) < 1e-12:
            problems.append(f"{name}: origin and axis are three numbers each, the axis not zero")
            continue
        row = {"name": name, "kind": kind, "origin": origin, "axis": axis}
        if _number(item.get("dia")) and item["dia"] > 0:
            row["dia"] = float(item["dia"])
        note = str(item.get("note") or "").strip()
        if note:
            row["note"] = note[:200]
        names.add(name)
        out.append(row)
    return out, problems


# ─── publishing ─────────────────────────────────────────────────────────────

def publish(project: str | Path | None, decision: dict, *, design: str, design_name: str,
            facts: list[dict], user_words: list[str], export, note_path: str | None = None) -> dict:
    """Write the component *decision* describes into the project.

    *export(path, bodies)* asks the kernel to write the solid as BREP and
    returns `(x, y, z)` of its overall size in mm. Returns the record.
    Raises `ComponentError` with the reason; nothing is left half-written.
    """
    base = folder(project)
    if base is None:
        raise ComponentError("this chat is in no project folder, so there is nowhere to keep a component")
    name = str(decision.get("name") or "").strip()[:MAX_NAME]
    if not name:
        raise ComponentError("a component needs a name (\"Arduino Uno R3\")")
    cid = slug(decision.get("id") or name)
    existing = get(project, cid)
    if existing and existing.get("made_in") != design and not decision.get("replace"):
        raise ComponentError(f"the project already has a component {cid!r} ({existing['name']}), made in "
                             "another chat. Give this one another name, or set replace to true to "
                             "overwrite it")
    interfaces, problems = check_interfaces(decision.get("interfaces"))
    if problems:
        raise ComponentError("interfaces: " + "; ".join(problems))
    bodies = [str(b) for b in decision.get("bodies") or [] if str(b).strip()]
    base.mkdir(parents=True, exist_ok=True)
    scratch = base / f".{cid}.tmp.brep"
    try:
        box = export(scratch, bodies or None)
        if not scratch.is_file() or scratch.stat().st_size == 0:
            raise ComponentError("the kernel wrote no solid")
        if scratch.stat().st_size > MAX_BREP_BYTES:
            raise ComponentError("the solid is too large to keep as a component")
        dims = check_dimensions(decision.get("dimensions"), facts=facts, user_words=user_words, box=box)
        unchecked = [d["name"] for d in dims if not d["checked"]]
        digest = hashlib.sha256(scratch.read_bytes()).hexdigest()[:16]
        record = {
            "format": FORMAT, "id": cid, "name": name,
            "summary": str(decision.get("summary") or "").strip()[:MAX_SUMMARY],
            "kind": "reference",
            "revision": digest,
            "made_in": design, "made_in_name": str(design_name)[:120],
            "made_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "size_mm": [round(s, 3) for s in box] if box else None,
            "bodies": bodies,
            "dimensions": dims,
            "interfaces": interfaces,
            "status": "verified" if dims and not unchecked else "unverified",
            "unchecked": unchecked,
        }
        if note_path:
            record["note"] = note_path
        record_path = base / f"{cid}.json"
        tmp = base / f".{cid}.json.part"
        tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        scratch.replace(base / f"{cid}.brep")
        tmp.replace(record_path)
    finally:
        for leftover in (scratch, base / f".{cid}.json.part"):
            try:
                leftover.unlink()
            except OSError:
                pass
    record["brep_path"] = str(base / f"{cid}.brep")
    record["has_solid"] = True
    return record


# ─── using one ──────────────────────────────────────────────────────────────

def solid_spec(project: str | Path | None, part_id: str, revision: str) -> dict:
    """`place_part`'s spec for a component: the BREP file and the frames,
    at the revision the recipe was written against."""
    record = get(project, part_id)
    if record is None:
        raise ComponentError(f"this project has no component {str(part_id).removeprefix(PREFIX)!r}. "
                             "List them with the `component` tool")
    if not record.get("has_solid"):
        raise ComponentError(f"{record['name']} has no solid in the project folder")
    if " ".join(str(revision or "").split()) != record["revision"]:
        raise ComponentError(f"{record['name']} is at revision {record['revision']!r}, not {revision!r}: it "
                             "was published again since this was written. Check it with `component` "
                             "and use its revision")
    mates = [i for i in record["interfaces"] if i["kind"] in MATE_KINDS]
    return {"id": PREFIX + record["id"], "revision": record["revision"], "name": record["name"],
            "brep": record["brep_path"], "interfaces": mates, "length_mm": None}


def describe(record: dict) -> str:
    """A component for an agent: what it is, its numbers and where they came
    from, its interfaces, and how to place it."""
    lines = [f"{record['name']} (component:{record['id']}, revision {record['revision']}), "
             f"made in the chat {record.get('made_in_name') or record.get('made_in')}."]
    if record.get("summary"):
        lines.append(record["summary"])
    if record.get("status") != "verified":
        lines.append("UNVERIFIED: "
                     + (f"{', '.join(record.get('unchecked') or [])} did not check against a source; "
                        if record.get("unchecked") else "it states no checked dimension; ")
                     + "treat those numbers as the chat's estimate, and say so before relying on one.")
    if record.get("size_mm"):
        lines.append("Overall size as built: " + " x ".join(f"{s:g}" for s in record["size_mm"]) + " mm.")
    for d in record.get("dimensions") or []:
        where = {"research": f"research: {d.get('page', '')}", "user": f"the user: \"{d.get('quote', '')}\"",
                 "measured": "measured on the solid"}.get(d.get("source"), "no source")
        mark = "" if d.get("checked") else f"  [UNCHECKED: {d.get('why', '')}]"
        lines.append(f"- {d['name']} = {d['value']:g} {d['unit']} ({where}){mark}")
    if record.get("interfaces"):
        lines.append("Interfaces (in the component's own coordinates):")
        for i in record["interfaces"]:
            extra = f", dia {i['dia']:g} mm" if "dia" in i else ""
            lines.append(f"- {i['name']}: {i['kind']} at {i['origin']} axis {i['axis']}{extra}"
                         + (f" — {i['note']}" if i.get("note") else ""))
    mates = [i["name"] for i in record.get("interfaces") or [] if i["kind"] in MATE_KINDS]
    if record.get("has_solid") and mates:
        lines.append(f"To put it in a design: place_part with part_id \"component:{record['id']}\", revision "
                     f"\"{record['revision']}\", role reference, and mates on {', '.join(mates)} "
                     "(a seat and an axis).")
    elif record.get("has_solid"):
        lines.append("It has no seat and axis to place it by, so it cannot be placed yet; design around "
                     "its numbers.")
    if record.get("note"):
        lines.append(f"Its notes: [file {record['note']}].")
    return "\n".join(lines)


def listing(project: str | Path | None) -> str:
    records = load_all(project)
    if not records:
        return "This project has no components yet."
    return "Components in this project:\n" + "\n".join(
        f"- {r['name']} (component:{r['id']}){'' if r.get('status') == 'verified' else ' — unverified'}"
        for r in records)


def card(record: dict) -> dict:
    """What the app shows for one (the shelf, `@`)."""
    return {"id": record["id"], "name": record["name"], "summary": record.get("summary", ""),
            "status": record.get("status", "unverified"), "made_in": record.get("made_in"),
            "made_in_name": record.get("made_in_name"), "size_mm": record.get("size_mm"),
            "has_solid": bool(record.get("has_solid")), "brep": record.get("brep_path"),
            "revision": record.get("revision")}
