"""library_page.py: the parts library as the Mac app's Library page shows it.

The library (`parts_library.py`) is data the agents look up. This is the same
data shaped for a person to scroll and search: entries grouped by category,
sizes of one kind of part folded into one row with a size picker, and the
numbers of one entry with the source each was read from. Pure functions over
a loaded `Library`; no model and no network. The one thing here that needs the
CAD kernel is `preview_spec`, which only says what to build: the bridge asks
the kernel for the triangles (`part_mesh`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import parts_library as pl

#: The order the categories are listed in, and what each is called on screen.
CATEGORY_LABELS = {
    "fastener": "Fasteners",
    "motion": "Motion",
    "power": "Power",
    "board": "Boards",
    "connector": "Connectors",
    "device": "Components",
    "structure": "Structure",
    "interface": "Holes, grooves and seals",
}

#: A kind of part is folded into one row only when its sizes share at least
#: this many words of name in the same places. The sizes are already alike
#: in every word without a digit (`_skeleton`), so one is enough: "O-ring".
MIN_SHARED_WORDS = 1


def _words(name: str) -> list[str]:
    return str(name).split()


def _common_prefix(lists: list[list[str]]) -> list[str]:
    """The words every list starts with."""
    out = []
    for column in zip(*lists):
        if all(w == column[0] for w in column):
            out.append(column[0])
        else:
            break
    return out


#: Words that belong to the size before them ("3 mm", "10 x 26 x 8 mm)"), so a
#: label keeps its unit and the title does not read "a mm groove".
_UNIT_WORDS = {"mm", "mm)", "mm,", "x", "in", "in)", "inch"}


def _skeleton(name: str) -> str:
    """The name with every word that holds a digit taken out: what sizes of
    one kind of part have in common. `ISO 4762 M3 hexagon socket head cap
    screw` and `... M8 ...` are both `ISO hexagon socket head cap screw`."""
    return " ".join(w for w in _words(name) if not any(c.isdigit() for c in w)).lower()


def _tidy(words: list[str]) -> str:
    return " ".join(words).strip(" ,;:-")


def _fold(members: list[dict]) -> tuple[str, list[str]] | None:
    """(title, one label per member) when *members* read as sizes of one kind
    of part, else None.

    Names of the same length are compared word by word: the words every name
    has in the same place are the title, the others are each one's label,
    each with the unit words after it. Names of different lengths share a
    first and last run of words, and the middle is the label."""
    if len(members) < 2:
        return None
    names = [_words(m["name"]) for m in members]
    if len({len(n) for n in names}) == 1:
        same = [all(n[i] == names[0][i] for n in names) for i in range(len(names[0]))]
        in_label = [not s for s in same]
        for i in range(1, len(same)):
            if same[i] and in_label[i - 1] and names[0][i].lower() in _UNIT_WORDS:
                in_label[i] = True
        title = [w for w, lab in zip(names[0], in_label) if not lab]
        labels = [_tidy([w for w, lab in zip(n, in_label) if lab]) for n in names]
    else:
        head = _common_prefix(names)
        tail = list(reversed(_common_prefix([list(reversed(n[len(head):])) for n in names])))
        title = head + tail
        labels = [_tidy(n[len(head):len(n) - len(tail)]) for n in names]
    if len(title) < MIN_SHARED_WORDS or any(not label for label in labels) \
            or len(set(labels)) != len(labels):
        return None
    text = _tidy(title)
    if text.count("(") != text.count(")"):
        # A bracket the size split in two: "(AS568 0.070 in)".
        text = _tidy(text.replace("(", "").replace(")", "").split())
        labels = [label.replace("(", "").replace(")", "") for label in labels]
    return text, labels


_SIZE_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _size_order(label: str):
    """Sizes in the order a person reads them: M2, M2.5, M3 ... M12, and a
    fraction such as 1/4-20 by its value, then by text."""
    frac = re.match(r"#?(\d+)/(\d+)", label)
    if frac:
        return (float(frac.group(1)) / float(frac.group(2)), label)
    hit = _SIZE_NUMBER.search(label)
    return (float(hit.group()) if hit else float("inf"), label)


def _row(lib: pl.Library, eid: str) -> dict:
    e = lib.entries[eid]
    return {
        "id": eid,
        "name": e["name"],
        "status": e.get("status", "active"),
        "solid": bool(e.get("body")) and e.get("status") != "proposed",
        "mine": eid in lib.mine,
        "project": eid in lib.private,
        "aliases": list(e.get("aliases") or [])[:8],
    }


def catalogue(lib: pl.Library) -> dict:
    """Every entry, by category, sizes of one kind folded into one group.

    `{"count", "categories": [{"name", "label", "groups": [{"key", "title",
    "items": [{"id", "name", "label", "status", "solid", "mine",
    "project", "aliases"}]}]}], "problems"}`. A group of one is an entry on its own,
    titled with its full name and labelled "".
    """
    by_category: dict[str, list[str]] = {}
    for eid, e in lib.entries.items():
        by_category.setdefault(e["category"], []).append(eid)
    categories = []
    order = list(CATEGORY_LABELS) + sorted(set(by_category) - set(CATEGORY_LABELS))
    for cat in order:
        ids = by_category.get(cat)
        if not ids:
            continue
        families: dict[str, list[str]] = {}
        for eid in sorted(ids):
            families.setdefault(_skeleton(lib.entries[eid]["name"]), []).append(eid)
        groups = []
        for key, members in families.items():
            rows = [_row(lib, eid) for eid in members]
            folded = _fold(rows)
            if folded:
                title, labels = folded
                for row, label in zip(rows, labels):
                    row["label"] = label
                rows.sort(key=lambda r: _size_order(r["label"]))
                groups.append({"key": key, "title": title, "items": rows})
            else:
                for row in rows:
                    row["label"] = ""
                    groups.append({"key": row["id"], "title": row["name"], "items": [row]})
        groups.sort(key=lambda g: g["title"].lower())
        categories.append({"name": cat, "label": CATEGORY_LABELS.get(cat, cat.capitalize()),
                           "groups": groups})
    return {"count": len(lib.entries), "categories": categories,
            "problems": list(lib.problems)}


def _source_rows(lib: pl.Library, e: dict, ids) -> list[dict]:
    table = {**lib.sources, **(e.get("sources") or {})}
    out = []
    for sid in ids if isinstance(ids, list) else []:
        src = table.get(sid) or {}
        out.append({"id": sid, "title": src.get("title", sid),
                    "publisher": src.get("publisher", ""), "url": src.get("url", ""),
                    "kind": src.get("kind", ""), "retrieved": src.get("retrieved", "")})
    return out


def item(lib: pl.Library, eid: str) -> dict | None:
    """One entry for the detail pane: every number with its unit, status and
    sources, the interfaces by name, the notes, and whether it has a solid."""
    e = lib.entries.get(eid)
    if e is None:
        return None
    params = []
    for name, p in e.get("params", {}).items():
        params.append({
            "name": name,
            "value": p.get("value"),
            "unit": p.get("unit", ""),
            "tol": p.get("tol"),
            "status": p.get("status", ""),
            "formula": p.get("formula"),
            "sources": _source_rows(lib, e, p.get("source")),
        })
    cited: dict[str, dict] = {}
    for p in params:
        for s in p["sources"]:
            cited.setdefault(s["id"], s)
    return {
        **_row(lib, eid),
        "category": e["category"],
        "category_label": CATEGORY_LABELS.get(e["category"], e["category"]),
        "revision": e.get("revision", ""),
        "aliases": list(e.get("aliases") or []),
        "frame": e.get("frame", ""),
        "notes": e.get("notes", ""),
        "params": params,
        "interfaces": [{"name": i.get("name", ""), "kind": i.get("kind", "")}
                       for i in e.get("interfaces") or []],
        "sources": list(cited.values()),
        "takes_length": pl.uses_length(e),
        "preview_length_mm": preview_length(lib, eid),
    }


def preview_length(lib: pl.Library, eid: str) -> float | None:
    """A length to show a screw at when nobody has chosen one: five times its
    thread, which reads as a screw at every size. None for a part that takes
    no length."""
    e = lib.entries.get(eid)
    if e is None or not e.get("body") or not pl.uses_length(e):
        return None
    try:
        steps = pl.solid_spec(eid, e["revision"], 1.0, lib)["steps"]
    except pl.PartError:
        return None
    # The thinnest round step is the shank.
    dias = [float(s["dia"]) for s in steps if s.get("shape") == "cylinder" and s.get("op") == "add"
            and isinstance(s.get("dia"), (int, float))]
    return round(5 * min(dias), 1) if dias else 10.0


def preview_spec(lib: pl.Library, eid: str) -> dict:
    """What the kernel builds to show this entry: `solid_spec` at the entry's
    own revision and, for a screw, `preview_length`. Raises `PartError` for an
    entry with no solid, with the library's own sentence."""
    e = lib.entries.get(eid)
    if e is None:
        raise pl.PartError(f"the parts library has no entry {eid!r}")
    return pl.solid_spec(eid, e["revision"], preview_length(lib, eid), lib)


#: Where previews are kept once built. `AI_CAD_LIBRARY_CACHE` relocates it.
CACHE_ENV = "AI_CAD_LIBRARY_CACHE"
#: Bumped when the mesh a preview is drawn from changes shape, so old files
#: are not read as new ones.
MESH_FORMAT = 1


def mesh_path(spec: dict) -> Path:
    """The file one preview is kept in, named by what is built: an entry whose
    numbers change gets a new file, so a stale preview is never shown."""
    named = os.environ.get(CACHE_ENV)
    folder = Path(named).expanduser() if named else pl.user_parts_dir().parent / "library-meshes"
    key = json.dumps({"format": MESH_FORMAT, "steps": spec.get("steps")}, sort_keys=True)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return folder / f"{spec.get('id', 'part')}-{digest}.json"


def previews(lib: pl.Library, catalogue: dict) -> tuple[dict[str, str], list[str]]:
    """({id: mesh file} for every entry whose preview is already built, [ids
    of the cards' own previews still to build, in the order they are listed]).

    A card shows its group's middle size (`LibraryGroup.standard` in the app
    takes the same one), so those are the previews worth building ahead."""
    built: dict[str, str] = {}
    for eid, e in lib.entries.items():
        if e.get("body") and e.get("status") != "proposed":
            try:
                path = mesh_path(preview_spec(lib, eid))
            except pl.PartError:
                continue
            if path.exists():
                built[eid] = str(path)
    missing = []
    for c in catalogue["categories"]:
        for g in c["groups"]:
            shown = g["items"][len(g["items"]) // 2]
            if shown["solid"] and shown["id"] not in built:
                missing.append(shown["id"])
    return built, missing
