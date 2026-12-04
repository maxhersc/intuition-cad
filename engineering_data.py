"""Sourced real-world limits the checks compare against (ENGINEERING_DATA.md).

Material properties live in `data/materials/<id>.json`, one product or grade a
file, under the parts library's source rules (`parts_library.validate_source`):
every value cites a page that was fetched and read, with its address and the
day. NO NUMBER FROM MEMORY. A property no fetched page states is absent.

A property is a list of READINGS, because sheets disagree and a printed part is
not one material in every direction. The entry names the reading a check takes
(`use`), and every answer names it and lists the others.

Pure: no model, no kernel, no network.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import parts_library

ROOT = Path(__file__).resolve().parent / "data"

#: The properties a material entry may hold, with their units.
PROPERTIES = {"density_g_cm3": "g/cm3", "E_gpa": "GPa", "poisson": "", "yield_mpa": "MPa"}
#: What each is called in a sentence.
WORDS = {"density_g_cm3": "density", "E_gpa": "modulus E", "poisson": "Poisson's ratio",
         "yield_mpa": "yield strength"}

_ENTRY_KEYS = {"id", "name", "aliases", "families", "revision", "process", "properties",
               "not_stated", "notes", "sources"}
_ID = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")


# ─── loading ────────────────────────────────────────────────────────────────

def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _text(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def validate_material(entry) -> list[str]:
    """Problems with one material entry; an entry with any is not loaded."""
    if not isinstance(entry, dict):
        return ["not an object"]
    eid = entry.get("id")
    if not (_text(eid) and _ID.match(eid)):
        return [f"id {eid!r} is not a lower-case id"]
    out = [f"{eid}: unknown field {k!r}" for k in sorted(set(entry) - _ENTRY_KEYS)]
    for key in ("name", "revision", "process"):
        if not _text(entry.get(key)):
            out.append(f"{eid}: no {key}")
    for key in ("aliases", "families", "not_stated"):
        value = entry.get(key, [])
        if not (isinstance(value, list) and all(_text(v) for v in value)):
            out.append(f"{eid}: {key} is a list of words")
    sources = entry.get("sources")
    if not (isinstance(sources, dict) and sources):
        return out + [f"{eid}: no sources"]
    for sid, src in sources.items():
        out += [f"{eid}: {p}" for p in parts_library.validate_source(sid, src)]
    props = entry.get("properties")
    if not (isinstance(props, dict) and props):
        return out + [f"{eid}: no properties"]
    for name, prop in props.items():
        where = f"{eid}.{name}"
        if name not in PROPERTIES:
            out.append(f"{where}: not one of {', '.join(PROPERTIES)}")
            continue
        readings = prop.get("readings") if isinstance(prop, dict) else None
        if not (isinstance(readings, list) and readings):
            out.append(f"{where}: no readings")
            continue
        names = []
        for r in readings:
            if not (isinstance(r, dict) and _text(r.get("name"))):
                out.append(f"{where}: a reading needs a name")
                continue
            at = f"{where}[{r['name']}]"
            names.append(r["name"])
            if not (_number(r.get("value")) and r["value"] > 0):
                out.append(f"{at}: value is not a positive number")
            elif name == "poisson" and r["value"] >= 0.5:
                out.append(f"{at}: Poisson's ratio is under 0.5")
            if not _text(r.get("qualifier")):
                out.append(f"{at}: no qualifier (minimum, typical or stated)")
            tol = r.get("tol")
            if tol is not None and not (isinstance(tol, list) and len(tol) == 2
                                        and all(map(_number, tol)) and tol[0] <= tol[1]):
                out.append(f"{at}: tol is [lower deviation, upper deviation]")
            out += parts_library._check_sources(at, r.get("source"), sources)
        if len(set(names)) != len(names):
            out.append(f"{where}: a reading name is used twice")
        for key in ("use", "in_plane"):
            if (key == "use" or key in prop) and prop.get(key) not in names:
                out.append(f"{where}: {key} {prop.get(key)!r} names no reading")
    return out


def materials(root: Path | None = None) -> tuple[dict, list[str]]:
    """({id: entry}, problems). A file with a problem is left out and said."""
    folder = Path(root or ROOT) / "materials"
    found, problems = {}, []
    for path in sorted(folder.glob("*.json")):
        try:
            if path.stat().st_size > parts_library.MAX_FILE_BYTES:
                raise ValueError("too large")
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: not read: {exc}")
            continue
        wrong = validate_material(entry)
        if not wrong and entry["id"] != path.stem:
            wrong = [f"{path.name}: holds the id {entry['id']!r}"]
        if wrong:
            problems += wrong
        else:
            found[entry["id"]] = entry
    return found, problems


# ─── names ──────────────────────────────────────────────────────────────────

def _key(text) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find(query, found: dict | None = None) -> tuple[dict | None, list[str]]:
    """(entry, []) for an id or alias; (None, ids) for a family word, which
    never picks a material by itself; (None, []) for anything else."""
    found = materials()[0] if found is None else found
    wanted = _key(query)
    if not wanted:
        return None, []
    for entry in found.values():
        if wanted in {_key(n) for n in (entry["id"], *entry.get("aliases", []))}:
            return entry, []
    return None, sorted(e["id"] for e in found.values()
                        if wanted in {_key(f) for f in e.get("families", [])})


# ─── readings ───────────────────────────────────────────────────────────────

def reading(entry: dict, prop: str, name: str | None = None) -> dict | None:
    """The reading a check takes for *prop* (or the one called *name*); None
    when the entry states no such property or reading."""
    block = entry.get("properties", {}).get(prop)
    if not block:
        return None
    wanted = name or block["use"]
    return next((r for r in block["readings"] if r["name"] == wanted), None)


def status(entry: dict, r: dict) -> str:
    """The parts library's rule: `verified` needs two kinds of source from two
    publishers for this one value."""
    known = [entry["sources"][s] for s in r["source"]]
    two = (len({s["kind"] for s in known}) > 1 and len({s["publisher"] for s in known}) > 1)
    return "verified" if two else "single-source"


def source_text(entry: dict, ids) -> str:
    """A value's source in the form the checks take: `datasheet: ...`. The tag
    means a fetched page is behind the number; the kind says what sort."""
    said = [f"{sid}, {s['publisher']} ({s['kind']}), read {s['retrieved']}"
            for sid in ids for s in [entry["sources"][sid]]]
    return "datasheet: " + "; ".join(said)


def _value(prop: str, r: dict) -> str:
    unit = PROPERTIES[prop]
    tol = r.get("tol")
    spread = f" (+/- {tol[1]:g})" if tol and -tol[0] == tol[1] else ""
    return f"{r['value']:g}{spread}" + (f" {unit}" if unit else "")


def render(entry: dict) -> str:
    """One material as the agents are shown it."""
    lines = [f"{entry['name']} [{entry['id']}] (a material; revision {entry['revision']})",
             f"Specimens or form: {entry['process']}."]
    for prop in PROPERTIES:
        block = entry["properties"].get(prop)
        if not block:
            continue
        lines.append(f"{WORDS[prop]}:")
        for r in block["readings"]:
            taken = "  <- a check takes this" if r["name"] == block["use"] else ""
            says = f"; {r['says']}" if r.get("says") else ""
            lines.append(f"  {r['name']}: {_value(prop, r)}, {r['qualifier']}, "
                         f"{status(entry, r)} [{', '.join(r['source'])}]{says}{taken}")
    absent = [WORDS[p] for p in PROPERTIES if p not in entry["properties"]]
    missing = list(entry.get("not_stated", []))
    missing += [w for w in absent if w.lower() not in {m.lower() for m in missing}]
    if missing:
        lines.append("Not stated by any page read: " + "; ".join(missing) + ".")
    if entry.get("notes"):
        lines.append(entry["notes"])
    lines.append("Sources:")
    lines += [f"  {sid}: {s['publisher']}, {s['title']} ({s['kind']}), {s['url']}, "
              f"read {s['retrieved']}" for sid, s in entry["sources"].items()]
    lines.append(f"A check takes it by name: `material: \"{entry['id']}\"` in `simulate` "
                 f"stress, beam or buckle.")
    return "\n".join(lines)


def lookup(query) -> str | None:
    """`part`'s answer about a material, or None when the words name none."""
    found = materials()[0]
    entry, family = find(query, found)
    if entry:
        return render(entry)
    if family:
        return (f"No material is called {str(query).strip()!r}: a family word picks none. "
                f"Sourced sheets of that family: "
                + "; ".join(f"{i} ({found[i]['name']})" for i in family)
                + ". Ask for one by its id.")
    return None


if __name__ == "__main__":
    import sys
    entries, wrong = materials()
    for line in wrong:
        print("problem:", line)
    asked = " ".join(sys.argv[1:])
    print(lookup(asked) or "\n".join(sorted(entries)))
    raise SystemExit(1 if wrong else 0)
