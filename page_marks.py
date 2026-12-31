"""What a person MARKS on the design page, kept for the agent to read.

The page (`viewer/viewer.js`) saves them as they are made: faces and edges
clicked, numbered comments pinned on the part, and a drawing made over it. There
is no Send button: they go with the person's next message, as they did in the Mac
app, because the agent reads them (the `marks` tool) when that message says
"this" or "here". Reading them is what "sent" means: the page then lets the
selection and the drawing go and draws the pins hollow.

Two files per design under `build/page/`: `<design>.marks.json`, written only by
the page's server, and `<design>.marks.read.json`, written only by the reader, so
neither process ever writes over the other. A picked face or edge arrives with a
selector the kernel checked (`picked.py`). No model and no CAD here.
"""
from __future__ import annotations

import base64
import contextlib
import json
import math
import time
from pathlib import Path

import project_files

MOST_PICKS = 24
MOST_COMMENTS = 50
#: The largest drawing kept (PNG bytes).
MOST_IMAGE = 6_000_000


def _slug(rel: str) -> str:
    return rel.removesuffix(".py").replace("/", "-")


def _paths(project: Path, rel: str) -> tuple[Path, Path, Path]:
    """(the marks, what was read, the drawing)."""
    stem = project_files.build_dir(project) / "page" / _slug(rel)
    return (stem.with_name(stem.name + ".marks.json"),
            stem.with_name(stem.name + ".marks.read.json"),
            stem.with_name(stem.name + ".marks.png"))


def _load(path: Path) -> dict:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


# ── words ───────────────────────────────────────────────────────────────────

def _n(value) -> str:
    value = float(value)
    if abs(value) < 0.05:
        return "0"
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


def _numbers(value, size) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != size:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
               for v in value):
        return None
    return [float(v) for v in value]


def _text(value, most=200) -> str:
    return " ".join(str(value or "").split())[:most]


def _side(normal) -> str:
    for axis, sign, name in ((2, 1, "the top (+Z)"), (2, -1, "the bottom (-Z)"),
                             (1, -1, "the front (-Y)"), (1, 1, "the back (+Y)"),
                             (0, 1, "the right (+X)"), (0, -1, "the left (-X)")):
        if normal[axis] * sign > 0.98:
            return name
    return "an angle (" + ", ".join(_n(v) for v in normal) + ")"


def describe(mark: dict) -> str:
    """One clicked face or edge in words and millimetres: what, how big, where."""
    info = mark.get("info") if isinstance(mark.get("info"), dict) else {}
    kind = _text(info.get("kind"), 20)
    radius = info.get("radius_mm") if isinstance(info.get("radius_mm"), (int, float)) else None
    parts = []
    if mark.get("kind") == "edge":
        if radius is not None:
            parts.append(("circular edge Ø" + _n(2 * radius) + " mm") if kind == "circle"
                         else "arc R" + _n(radius) + " mm")
        else:
            parts.append("straight edge" if kind == "line" else "curved edge")
        if isinstance(info.get("length_mm"), (int, float)):
            parts.append(f"{_n(info['length_mm'])} mm long")
    else:
        normal = _numbers(info.get("normal"), 3)
        dia = f" Ø{_n(2 * radius)} mm" if radius is not None else ""
        if kind == "plane" and normal:
            parts.append(f"flat face facing {_side(normal)}")
        elif kind in ("cylinder", "cone"):
            parts.append(("hole" if info.get("concave") else "round face") + dia)
        elif kind == "sphere":
            parts.append("spherical face" + dia)
        else:
            parts.append("curved face")
        if isinstance(info.get("area_mm2"), (int, float)):
            parts.append(f"{_n(info['area_mm2'])} mm²")
    at = _numbers(mark.get("at"), 3)
    if at:
        parts.append(f"centred at x {_n(at[0])}, y {_n(at[1])}, z {_n(at[2])}")
    return ", ".join(parts)


# ── the page's side ─────────────────────────────────────────────────────────

def _faces(listed) -> list[dict]:
    out = []
    for one in (listed if isinstance(listed, list) else [])[:MOST_PICKS]:
        if not isinstance(one, dict) or not isinstance(one.get("index"), int):
            continue
        out.append({"kind": "edge" if one.get("kind") == "edge" else "face",
                    "body": _text(one.get("body"), 80), "index": one["index"],
                    "at": _numbers(one.get("at"), 3),
                    "info": one.get("info") if isinstance(one.get("info"), dict) else {}})
    return out


def save(project: Path, rel: str, sent: dict, sha: str, select) -> dict:
    """Keep what the page holds now. *select* asks the kernel for the selectors
    of a list of picks."""
    marks, _, image = _paths(project, rel)
    drawing = sent.get("drawing") if isinstance(sent.get("drawing"), dict) else None
    picks = _faces(sent.get("picks"))
    over = _faces(drawing.get("over")) if drawing else []
    inside = _faces(drawing.get("inside")) if drawing else []
    crossed = {(m["body"], m["kind"], m["index"]) for m in over}
    inside = [m for m in inside if (m["body"], m["kind"], m["index"]) not in crossed]
    every = picks + over + inside
    got = select([{k: m[k] for k in ("body", "kind", "index", "at")} for m in every]) if every else []
    for mark, said in zip(every, got):
        mark["selector"] = said.get("selector") if said.get("ok") else None

    comments = []
    for one in (sent.get("comments") if isinstance(sent.get("comments"), list) else [])[:MOST_COMMENTS]:
        words = _text(one.get("text"), 500) if isinstance(one, dict) else ""
        at = _numbers(one.get("at"), 3) if words else None
        if at:
            comments.append({"id": _text(one.get("id"), 40), "text": words, "at": at,
                             "body": _text(one.get("body"), 80), "sent": bool(one.get("sent"))})

    record = {"design": rel, "sha": sha, "at": project_files.now_text(), "stamp": str(time.time_ns()),
              "picks": picks, "comments": comments, "joints": {
                  _text(k, 80): v for k, v in (sent.get("joints") or {}).items()
                  if isinstance(v, (int, float)) and v}}
    data = str(drawing.get("image") or "") if drawing else ""
    marks.parent.mkdir(parents=True, exist_ok=True)
    if data.startswith("data:image/png;base64,") and len(data) < MOST_IMAGE * 4 // 3:
        with contextlib.suppress(ValueError):
            image.write_bytes(base64.b64decode(data.split(",", 1)[1]))
            record["drawing"] = {"image": image.relative_to(project).as_posix(),
                                 "over": over, "inside": inside}
    project_files.write_atomic(marks, json.dumps(record, indent=1))
    return {"ok": True, "stamp": record["stamp"]}


def kept(project: Path, rel: str) -> dict:
    """What a page opened again puts back (the pins), and the last read."""
    marks, read, _ = _paths(project, rel)
    record, seen = _load(marks), _load(read)
    ids = set(seen.get("comments") or [])
    return {"comments": [{**c, "sent": c.get("sent") or c.get("id") in ids}
                         for c in record.get("comments") or []],
            "read": seen.get("stamp") or ""}


def read_stamp(project: Path, rel: str) -> str:
    return str(_load(_paths(project, rel)[1]).get("stamp") or "")


# ── the agent's side ────────────────────────────────────────────────────────

def _line(mark: dict) -> str:
    selector = mark.get("selector")
    how = (f"selector {selector} on body \"{mark['body']}\"" if selector
           else f"on body \"{mark['body']}\" (no selector picks it alone; go by its position)")
    return f"{describe(mark)}: {how}"


def read(project: Path, rel: str = "") -> tuple[str, Path | None]:
    """(what the person marked, in words; the drawing's picture or None), for
    design *rel* or the one marked last. Marks them as read."""
    if not rel:
        every = sorted((project_files.build_dir(project) / "page").glob("*.marks.json"),
                       key=lambda p: p.stat().st_mtime_ns)
        rel = str(_load(every[-1]).get("design") or "") if every else ""
    record = _load(_paths(project, rel)[0]) if rel else {}
    seen_path = _paths(project, rel)[1] if rel else None
    seen = _load(seen_path) if record else {}
    before = set(seen.get("comments") or [])
    comments = record.get("comments") or []
    drawing = record.get("drawing")
    if not (record.get("picks") or comments or drawing):
        return ("The person has marked nothing on the design page"
                + (f" for {rel}." if rel else ".")), None

    fresh = seen.get("stamp") != record["stamp"]
    out = [f"What the person marked on {rel} on the design page ({record.get('at')})."
           + ("" if fresh else " You have read this before; nothing new since.")]
    file = project / rel
    with contextlib.suppress(OSError):
        if project_files.sha(file.read_text(encoding="utf-8")) != record.get("sha"):
            out.append(f"{rel} HAS CHANGED since they marked it: check each selector still "
                       "means the face they meant.")
    if record.get("picks"):
        out.append("Selected:")
        out += [f"  {i}. {_line(m)}" for i, m in enumerate(record["picks"], 1)]
    if comments:
        out.append("Comments pinned on the part (mm, the design's own axes):")
        for i, c in enumerate(comments, 1):
            at = ", ".join(f"{k} {_n(v)}" for k, v in zip("xyz", c["at"]))
            old = " (given to you before)" if c.get("sent") or c.get("id") in before else ""
            out.append(f"  {i}. \"{c['text']}\" on {c.get('body') or 'the part'} at {at}{old}")
    image = None
    if drawing:
        image = project / drawing["image"]
        out.append("Drawing: the picture shows the part as they saw it, their marks in red.")
        for title, name in (("Their strokes pass over", "over"), ("Inside the loop they drew", "inside")):
            if drawing.get(name):
                out.append(f"{title}:")
                out += [f"  - {_line(m)}" for m in drawing[name]]
    if record.get("joints"):
        out.append("Joints as they had them: "
                   + ", ".join(f"{k} {_n(v)}" for k, v in record["joints"].items()))
    out.append("This is what \"this\", \"here\" and \"that edge\" mean in their message.")

    if fresh:
        project_files.write_atomic(seen_path, json.dumps({
            "stamp": record["stamp"],
            "comments": sorted(before | {c.get("id") for c in comments})}))
    return "\n".join(out), image if image and image.is_file() else None
