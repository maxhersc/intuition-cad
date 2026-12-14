"""The design as ONE self-contained HTML page a person can turn in a browser.

`athena_mcp._view` (the MCP tool `view`) asks the kernel for every body's
triangles and edge lines (the `mesh` request, `kernel/athena_kernel/mesh.py`:
the picture of the exact solid, nothing is measured from it), reads the state
(name, kind, material, part, size) and the joint records, and hands them here.
This module is pure: no kernel, no model, no network. It writes
`build/view/<design>.html` with three.js (vendored in `viewer/`, MIT) and the
viewer's own code inlined, so the page opens from `file://` with no server
and no network, and can be mailed to someone as one file.

Each body's mesh is carried as base64 of little-endian Float32 (positions,
normals) and Uint32 (triangle indices) arrays, beside a JSON record that says
how many triangles it has, so a reader (and the test) can check one against
the other without running the page.
"""
from __future__ import annotations

import base64
import html
import json
import math
import re
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
VIEWER = HERE / "viewer"
THREE = VIEWER / "three-viewer.min.js"
APP = VIEWER / "viewer.js"
PAGE = VIEWER / "page.html"

#: A body kind as the page shows it, and its colour when its material gives
#: none: bought and hardware parts read apart from what is made here.
KIND_TINT = {"bought": (120, 128, 140), "hardware": (150, 150, 156),
             "reference": (210, 214, 220), "stock": (190, 176, 150)}


def _b64(fmt: str, values) -> str:
    values = list(values)
    return base64.b64encode(struct.pack(f"<{len(values)}{fmt}", *values)).decode("ascii")


#: The kernel's named joint axes (`assembly.AXES`), as vectors.
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1),
        "-x": (-1, 0, 0), "-y": (0, -1, 0), "-z": (0, 0, -1)}


def _axis(value):
    """A joint's axis as three numbers: a name (`z`, `-x`, `+Z`) or a vector."""
    if isinstance(value, str):
        got = AXES.get(value.strip().lower().lstrip("+"))
        return list(got) if got else None
    if (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in value)
            and any(value)):
        return [float(v) for v in value]
    return None


def _segments(polylines) -> list[float]:
    """Edge polylines (flat x,y,z lists) as line-segment pairs."""
    out: list[float] = []
    for line in polylines or []:
        pts = [line[i:i + 3] for i in range(0, len(line) - len(line) % 3, 3)]
        for a, b in zip(pts, pts[1:]):
            out += a + b
    return out


def _dims(box: dict | None):
    lo, hi = (box or {}).get("min"), (box or {}).get("max")
    if lo and hi and len(lo) == len(hi) == 3:
        return [round(float(b) - float(a), 3) for a, b in zip(lo, hi)]
    return None


def payload(mesh: dict, state: dict, joints: list | None = None, *, design: str = "",
            stale: str = "", generated: str = "") -> dict:
    """What the page draws: every body of the kernel's `mesh` scene, joined to
    its state record by name, plus the parts and the joint records."""
    listed = {b.get("name"): b for b in state.get("bodies") or [] if isinstance(b, dict)}
    bodies = []
    for one in mesh.get("bodies") or []:
        name = str(one.get("name"))
        info = listed.get(name) or {}
        verts = one.get("vertices") or []
        tris = one.get("triangles") or []
        kind = info.get("kind") or "made"
        colour = list(one.get("colour") or [180, 186, 196])
        if not one.get("material") and kind in KIND_TINT:
            colour = list(KIND_TINT[kind])
        edges = _segments(one.get("edges"))
        bodies.append({
            "name": name,
            "kind": kind,
            "kind_stated": bool(info.get("kind_stated")),
            "material": one.get("material") or info.get("material"),
            "part": one.get("component") or info.get("component"),
            "colour": colour,
            "size_mm": _dims(info.get("bounding_box_mm")),
            "box_mm": info.get("bounding_box_mm"),
            "volume_cm3": info.get("volume_cm3"),
            "mass_g": info.get("mass_g"),
            "library": (info.get("library") or {}).get("id")
            if isinstance(info.get("library"), dict) else None,
            "vertex_count": len(verts) // 3,
            "triangle_count": len(tris) // 3,
            "edge_segments": len(edges) // 6,
            "positions": _b64("f", verts),
            "normals": _b64("f", one.get("normals") or []),
            "indices": _b64("I", tris),
            "edges": _b64("f", edges),
        })
    parts = [{"name": c.get("name"), "kind": c.get("kind"), "grounded": bool(c.get("is_grounded")),
              "bodies": list(c.get("bodies") or [])}
             for c in state.get("components") or [] if isinstance(c, dict)]
    shown_joints = []
    for j in joints or []:
        if not isinstance(j, dict):
            continue
        axis = _axis(j.get("axis"))
        origin = j.get("origin_mm")
        ok = (axis is not None and isinstance(origin, (list, tuple)) and len(origin) == 3
              and all(isinstance(v, (int, float)) for v in origin))
        shown_joints.append({"name": j.get("name"), "motion": j.get("motion"),
                             "moving": j.get("moving"), "fixed": j.get("fixed"),
                             "axis": axis if ok else None,
                             "origin_mm": list(origin) if ok else None,
                             "min": j.get("min"), "max": j.get("max"),
                             "mount": bool(j.get("mount"))})
    return {"design": design, "stale": stale, "generated": generated,
            "deflection_mm": mesh.get("deflection_mm"),
            "bodies": bodies, "parts": parts, "joints": shown_joints}


def _script_safe(text: str) -> str:
    """Text that cannot end the `<script>` element it is put in."""
    return text.replace("</", "<\\/").replace("<!--", "<\\!--")


def page(data: dict) -> str:
    """The whole HTML document: the template with the style, three.js, the
    viewer and the design's data put in."""
    title = f"{data.get('design') or 'design'} - Intuition CAD"
    banner = ""
    if data.get("stale"):
        banner = f'<div id="stale" role="alert">{html.escape(data["stale"])}</div>'
    fills = {"__TITLE__": html.escape(title), "__STALE__": banner,
             "__THREE__": _script_safe(THREE.read_text(encoding="utf-8")),
             "__APP__": _script_safe(APP.read_text(encoding="utf-8")),
             "__DATA__": _script_safe(json.dumps(data, separators=(",", ":")))}
    # one pass, so a placeholder's name inside three.js or the data is left alone
    return re.sub("|".join(fills), lambda m: fills[m.group(0)],
                  PAGE.read_text(encoding="utf-8"))


def triangles(text: str) -> dict:
    """{body name: triangle count} read back from a written page's data block,
    with each count checked against the length of its index buffer (the test's
    and a reader's check; raises ValueError when the two disagree)."""
    start = text.index('<script type="application/json" id="design-data">')
    start = text.index(">", start) + 1
    end = text.index("</script>", start)
    data = json.loads(text[start:end].replace("<\\/", "</").replace("<\\!--", "<!--"))
    out = {}
    for body in data["bodies"]:
        got = len(base64.b64decode(body["indices"])) // 12
        if got != body["triangle_count"]:
            raise ValueError(f"{body['name']}: {got} triangles in the buffer, "
                             f"{body['triangle_count']} stated")
        out[body["name"]] = got
    return out
