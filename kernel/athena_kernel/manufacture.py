"""Whether a body can be MADE the way it is meant to be (TOPOLOGY.md section 12):
`simulate("make", ...)`, read-only, beside `print` (which slices a printed body).

    make(body=None, process=None, pull=None, min_draft_deg=None, draft_source=None,
         tool_axes=None, tool_radius_mm=None, tool_source=None, time_limit_s=45)

A body's process is stated on it (`add_body(name, shape, process=...)`: printed,
machined, cast, molded) or for this call (`process`); a body with none is named and
not judged. What each process is asked, every figure from the body's own exact solid
sampled at points on every face (each point stands for its share of the face's area):

  * MOLDED and CAST: the PULL direction (stated, else each of x, y and z tried and
    the one with the least undercut given first). A point is an UNDERCUT when the
    straight line from it along the pull, on its own side of the parting, meets the
    body again: the mold could not slide off it. Its DRAFT is the angle of its face
    to the pull; a wall under `min_draft_deg` (the caller's figure, with its source)
    is counted; with none stated the area is given in bands (under 0.5, 1, 2 and 3
    degrees) and nothing is judged.
  * MACHINED: the tool comes from the stated `tool_axes`, each the side it comes from
    (`+z`: from above; default the six of a 3-axis
    machine with the part turned to each face, said so). A point is UNREACHABLE when
    no axis both faces it and has a clear straight line out. An inside corner whose
    edge runs along a tool axis and is SHARP (two flat faces, no radius) cannot be
    cut by a round tool: each is listed with its length; an inside radius smaller
    than a stated `tool_radius_mm` is listed with its radius.
  * PRINTED: `simulate("print")` slices it at the printer's settings; this says so.

THE HARNESS INFORMS: nothing here refuses; a body that is not a solid, a faceted body's
corners (it has no exact ones) and anything the time limit cut are said, never
counted as made or not made. A ray test samples: a narrow undercut or a hidden pocket
between two points can be missed, and every answer gives the spacing.
"""
from __future__ import annotations

import math
import time

import numpy as np

import FreeCAD as App
import Part

from . import kinds, model, structural

V = App.Vector
PROCESSES = ("printed", "machined", "cast", "molded")
DEFAULT_SECONDS = 45.0
MAX_SECONDS = 120.0
#: Points sampled on a body, at most (each a ray test per direction).
MAX_SAMPLES = 4000
DRAFT_BANDS = (0.5, 1.0, 2.0, 3.0)
AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0),
        "+z": (0, 0, 1), "-z": (0, 0, -1)}


def check_process(value, who="process"):
    if value is None:
        return None
    word = str(value).strip().lower()
    if word not in PROCESSES:
        raise ValueError(f"`{who}` is one of {', '.join(PROCESSES)} (got {value!r})")
    return word


def process_of(obj):
    return model.stamp_of(obj, "process")


def _axis(value, who):
    if isinstance(value, str):
        w = value.strip().lower()
        w = w if w[:1] in "+-" else "+" + w
        if w not in AXES:
            raise ValueError(f"`{who}` is x, y, z (or -x ...) or a vector [x, y, z]")
        return np.array(AXES[w], float), w
    v = np.array(structural.point(value, who), float)
    n = np.linalg.norm(v)
    if n == 0:
        raise ValueError(f"`{who}` has no length")
    return v / n, "[" + ", ".join(f"{c:.3g}" for c in v / n) + "]"


# ── sampling and rays ───────────────────────────────────────────────────────

def _triangles(shape, deflection):
    """(triangle corners T x 3 x 3, face index per triangle)."""
    tris, owner = [], []
    for i, face in enumerate(shape.Faces):
        try:
            pts, idx = face.tessellate(deflection)
        except Exception:
            continue
        if not idx:
            continue
        P = np.array([(p.x, p.y, p.z) for p in pts])
        tris.append(P[np.asarray(idx)])
        owner += [i] * len(idx)
    if not tris:
        return np.zeros((0, 3, 3)), np.zeros(0, int)
    return np.concatenate(tris), np.asarray(owner)


def _split(tris, owner, spacing):
    """Each triangle cut into n x n smaller ones, n from its longest side over
    *spacing*, so a large flat face is sampled as finely as a curved one."""
    out, own = [], []
    for t, f in zip(tris, owner):
        longest = max(np.linalg.norm(t[1] - t[0]), np.linalg.norm(t[2] - t[0]),
                      np.linalg.norm(t[2] - t[1]))
        n = max(1, min(64, int(math.ceil(longest / spacing))))
        if n == 1:
            out.append(t[None])
            own.append(f)
            continue
        a, e1, e2 = t[0], (t[1] - t[0]) / n, (t[2] - t[0]) / n
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        m = i + j < n
        i, j = i[m], j[m]
        p0 = a + i[:, None] * e1 + j[:, None] * e2
        up = np.stack([p0, p0 + e1, p0 + e2], 1)
        m2 = i + j < n - 1
        q0 = p0[m2] + e1 + e2
        down = np.stack([q0, q0 - e1, q0 - e2], 1)
        out += [up, down]
        own += [f] * (len(up) + len(down))
    return np.concatenate(out), np.asarray(own)


def _samples(shape, tris, owner, limit):
    """Points on the faces (triangle centres), each with its area, outward normal
    (from the face itself) and face index; at most about *limit*, merged by area."""
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    total = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()
    tris, owner = _split(tris, owner, math.sqrt(2.0 * total / limit))
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    cross = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(cross, axis=1)
    centre = (a + b + c) / 3.0
    keep = area > 1e-12
    centre, area, owner_k, cross = centre[keep], area[keep], owner[keep], cross[keep]
    if len(centre) > limit:
        # every k-th, carrying the area of the ones between
        k = int(math.ceil(len(centre) / limit))
        groups = np.arange(len(centre)) // k
        area = np.bincount(groups, weights=area)
        idx = np.arange(0, len(centre), k)
        centre, owner_k, cross = centre[idx], owner_k[idx], cross[idx]
    faces = shape.Faces
    normals = np.zeros_like(centre)
    for j, (p, f) in enumerate(zip(centre, owner_k)):
        face = faces[f]
        try:
            u, v = face.Surface.parameter(V(*p))
            n = face.normalAt(u, v)
            normals[j] = (n.x, n.y, n.z)
        except Exception:
            n = cross[j] / max(np.linalg.norm(cross[j]), 1e-12)
            normals[j] = n
    return centre, area, normals, owner_k


def _blocked(origins, direction, tris, eps):
    """For each origin: does the ray origin + t * direction (t > eps) meet a
    triangle? Moller-Trumbore, all triangles at once, rays in chunks."""
    out = np.zeros(len(origins), bool)
    if not len(tris):
        return out
    v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    d = np.asarray(direction, float)
    pvec = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, pvec)
    ok = np.abs(det) > 1e-12
    v0, e1, e2, pvec, det = v0[ok], e1[ok], e2[ok], pvec[ok], det[ok]
    inv = 1.0 / det
    chunk = max(1, int(4e6 // max(1, len(v0))))
    for s in range(0, len(origins), chunk):
        o = origins[s:s + chunk]
        tvec = o[:, None, :] - v0[None, :, :]
        u = np.einsum("rtk,tk->rt", tvec, pvec) * inv
        qvec = np.cross(tvec, e1[None, :, :])
        v = np.einsum("rtk,k->rt", qvec, d) * inv
        t = np.einsum("rtk,tk->rt", qvec, e2) * inv
        hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (t > eps)
        out[s:s + chunk] = hit.any(1)
    return out


def _places(points, areas, faces, mask, n=5):
    """The largest few areas in *mask*, grouped by face."""
    by = {}
    for p, a, f in zip(points[mask], areas[mask], faces[mask]):
        row = by.setdefault(int(f), {"face": int(f), "area_mm2": 0.0, "at_mm": None, "_a": 0})
        row["area_mm2"] += float(a)
        if a > row["_a"]:
            row["_a"], row["at_mm"] = a, [round(float(c), 3) for c in p]
    rows = sorted(by.values(), key=lambda r: -r["area_mm2"])[:n]
    for r in rows:
        r.pop("_a")
        r["area_mm2"] = round(r["area_mm2"], 2)
    return rows


# ── the processes ───────────────────────────────────────────────────────────

def _molded(pts, areas, normals, faces, tris, eps, pull, min_draft):
    candidates = [pull] if pull is not None else [_axis(a, "pull") for a in ("z", "y", "x")]
    rows = []
    for vec, name in candidates:
        d = normals @ vec
        up, down = d > 1e-6, d < -1e-6
        under = np.zeros(len(pts), bool)
        origins = pts + normals * eps
        if up.any():
            under[up] = _blocked(origins[up], vec, tris, eps)
        if down.any():
            under[down] = _blocked(origins[down], -vec, tris, eps)
        draft = np.degrees(np.arcsin(np.clip(np.abs(d), 0, 1)))
        bands = {f"under_{b:g}_deg_mm2": round(float(areas[draft < b].sum()), 2)
                 for b in DRAFT_BANDS}
        row = {"pull": name, "undercut_mm2": round(float(areas[under].sum()), 2),
               "undercut_places": _places(pts, areas, faces, under),
               "draft_bands": bands}
        if min_draft is not None:
            low = draft < min_draft[0]
            row["under_min_draft_mm2"] = round(float(areas[low].sum()), 2)
            row["under_min_draft_places"] = _places(pts, areas, faces, low)
        rows.append(row)
    rows.sort(key=lambda r: r["undercut_mm2"])
    return rows


def _concave(shape, edge, faces_of):
    pair = faces_of(edge)
    if len(pair) != 2:
        return None
    p = edge.valueAt(0.5 * (edge.FirstParameter + edge.LastParameter))
    ns = []
    for f in pair:
        try:
            u, v = f.Surface.parameter(p)
            n = f.normalAt(u, v)
        except Exception:
            return None
        ns.append(np.array((n.x, n.y, n.z)))
    if abs(float(ns[0] @ ns[1])) > 0.999:
        return None
    eps = 1e-3 * max(1.0, edge.Length)
    t = ns[1] - ns[0]
    t /= max(np.linalg.norm(t), 1e-12)
    try:
        a = shape.isInside(p + V(*(eps * t)), 1e-7, True)
        b = shape.isInside(p - V(*(eps * t)), 1e-7, True)
    except Exception:
        return None
    return (a and b), pair


def _cut_sharp(mid, along, normals, axes, tris, eps):
    """Can a flat-ended tool cut this inside corner sharp? Yes when it comes along an
    axis square to the edge with one face as its floor (that face looking back up the
    axis), the other face as the wall it runs beside, and a clear line out: the
    floor-to-wall corner of a pocket. Otherwise a round tool leaves its radius there:
    the vertical corners of a pocket cut from above."""
    for vec, _ in axes:
        if abs(float(along @ vec)) > 1e-3:
            continue
        for floor, wall in ((normals[0], normals[1]), (normals[1], normals[0])):
            if float(floor @ vec) > 0.999 and abs(float(wall @ vec)) < 1e-3:
                origin = mid + (floor + wall) * max(eps, 1e-3) * 10
                if not _blocked(origin[None], vec, tris, eps)[0]:
                    return True
    return False


def _machined(shape, pts, areas, normals, faces, tris, eps, axes, tool_r, deadline):
    reach = np.zeros(len(pts), bool)
    origins = pts + normals * eps
    for vec, _name in axes:
        facing = (normals @ vec) >= -1e-6
        todo = facing & ~reach
        if todo.any():
            reach[todo] = ~_blocked(origins[todo], vec, tris, eps)
    out = {"unreachable_mm2": round(float(areas[~reach].sum()), 2),
           "unreachable_places": _places(pts, areas, faces, ~reach)}
    if model.is_faceted(shape):
        out["inside_corners"] = ("NOT MEASURED: a faceted body (a mesh, a topology result) "
                                 "has no exact corners to read")
        return out
    from . import helpers
    faces_of = helpers.edge_faces(shape)
    sharp, small, cut = [], [], False
    for edge in shape.Edges:
        if time.monotonic() > deadline:
            cut = True
            break
        if edge.Degenerated or not isinstance(edge.Curve, Part.Line):
            continue
        got = _concave(shape, edge, faces_of)
        if not got or not got[0]:
            continue
        pair = got[1]
        if not all(model.is_planar(f) for f in pair):
            continue
        d = edge.Curve.Direction
        dv = np.array((d.x, d.y, d.z))
        m = edge.valueAt(0.5 * (edge.FirstParameter + edge.LastParameter))
        mid = np.array((m.x, m.y, m.z))
        ns = [np.array(tuple(f.normalAt(*f.Surface.parameter(m)))) for f in pair]
        if _cut_sharp(mid, dv, ns, axes, tris, eps):
            continue
        sharp.append({"length_mm": round(edge.Length, 2),
                      "at_mm": [round(m.x, 3), round(m.y, 3), round(m.z, 3)]})
    if tool_r is not None:
        for i, f in enumerate(shape.Faces):
            s = f.Surface
            if not isinstance(s, Part.Cylinder):
                continue
            ax = np.array((s.Axis.x, s.Axis.y, s.Axis.z))
            if not any(abs(float(ax @ vec)) > 0.999 for vec, _ in axes):
                continue
            u0, u1, v0, v1 = f.ParameterRange
            p = f.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
            n = f.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
            radial = p - s.Center
            radial = radial - s.Axis * radial.dot(s.Axis)
            if radial.dot(n) < 0 and s.Radius < tool_r[0] - 1e-9:
                small.append({"face": i, "radius_mm": round(s.Radius, 3),
                              "at_mm": [round(p.x, 3), round(p.y, 3), round(p.z, 3)]})
    out["sharp_inside_corners"] = len(sharp)
    out["sharp_inside_length_mm"] = round(sum(r["length_mm"] for r in sharp), 2)
    out["sharp_inside_places"] = sorted(sharp, key=lambda r: -r["length_mm"])[:8]
    if tool_r is not None:
        out["inside_radius_under_tool"] = small[:8]
        out["inside_radius_under_tool_count"] = len(small)
    if cut:
        out["corners_cut_short"] = True
    return out


def make(body=None, process=None, pull=None, min_draft_deg=None, draft_source=None,
         tool_axes=None, tool_radius_mm=None, tool_source=None, time_limit_s=DEFAULT_SECONDS):
    from .stress_inputs import stated, NotMeasured
    started = time.monotonic()
    try:
        limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), MAX_SECONDS)
        stated_process = check_process(process)
        pull_axis = _axis(pull, "pull") if pull is not None else None
        min_draft = (stated(min_draft_deg, draft_source, "min_draft_deg", "degrees")
                     if min_draft_deg is not None else None)
        tool_r = (stated(tool_radius_mm, tool_source, "tool_radius_mm", "mm")
                  if tool_radius_mm is not None else None)
        if tool_axes is None:
            axes = [_axis(a, "tool_axes") for a in AXES]
            axes_said = "the six of a 3-axis machine with the part turned to each face (not stated)"
        else:
            if isinstance(tool_axes, str):
                tool_axes = [tool_axes]
            axes = [_axis(a, "tool_axes") for a in tool_axes]
            axes_said = "stated: " + ", ".join(n for _, n in axes)
    except (ValueError, NotMeasured) as exc:
        why = str(exc.args[0] if exc.args else exc)
        return {"measured": False, "status": "NOT MEASURED", "reasons": [why],
                "summary": "NOT MEASURED: " + why}
    deadline = started + limit
    if body is not None:
        objs = [model.get_body(body)]
    else:
        objs = [o for o in model.bodies() if kinds.kind_of(o)[0] == "made"]
    rows, lines, unstated = [], [], []
    for obj in objs:
        name = obj.Label
        proc = stated_process or process_of(obj)
        if proc is None:
            unstated.append(name)
            continue
        if proc == "printed":
            rows.append({"body": name, "process": proc,
                         "note": "printed: `simulate print` slices it at the printer's "
                                 "settings (overhang, thin walls, islands, bridges)"})
            continue
        if time.monotonic() > deadline:
            rows.append({"body": name, "process": proc, "measured": False,
                         "note": "NOT MEASURED: the time limit was reached first"})
            continue
        shape = model.shape_of(obj)
        if not shape.Solids:
            rows.append({"body": name, "process": proc, "measured": False,
                         "note": "NOT MEASURED: not a solid"})
            continue
        box = model.bbox(shape)
        size = max(box.XLength, box.YLength, box.ZLength)
        tris, owner = _triangles(shape, max(0.01, size / 300.0))
        pts, areas, normals, faces = _samples(shape, tris, owner, MAX_SAMPLES)
        eps = 1e-4 * size
        spacing = math.sqrt(float(areas.sum()) / max(1, len(pts)))
        row = {"body": name, "process": proc, "measured": True,
               "samples": int(len(pts)), "sample_spacing_mm": round(spacing, 3)}
        if proc in ("molded", "cast"):
            pulls = _molded(pts, areas, normals, faces, tris, eps, pull_axis, min_draft)
            row["pulls"] = pulls
            best = pulls[0]
            row["pull"] = best["pull"] + ("" if pull_axis else " (the least undercut of x, y, z)")
            row["undercut_mm2"] = best["undercut_mm2"]
            say = f"{name} ({proc}): {best['undercut_mm2']:g} mm2 undercut pulling {best['pull']}"
            if min_draft is not None:
                row["under_min_draft_mm2"] = best["under_min_draft_mm2"]
                say += (f", {best['under_min_draft_mm2']:g} mm2 under {min_draft[0]:g} deg "
                        f"of draft")
            else:
                say += (f", {best['draft_bands']['under_0.5_deg_mm2']:g} mm2 with under 0.5 deg "
                        f"of draft (no `min_draft_deg` stated: bands only)")
        else:
            got = _machined(shape, pts, areas, normals, faces, tris, eps, axes, tool_r, deadline)
            row.update(got)
            row["tool_axes"] = axes_said
            say = f"{name} (machined): {got['unreachable_mm2']:g} mm2 no tool axis reaches"
            if isinstance(got.get("sharp_inside_corners"), int):
                say += (f", {got['sharp_inside_corners']} sharp inside corner(s) along a tool "
                        f"axis ({got['sharp_inside_length_mm']:g} mm) a round tool cannot cut")
            if got.get("inside_radius_under_tool_count"):
                say += (f", {got['inside_radius_under_tool_count']} inside radius(es) under the "
                        f"tool's {tool_r[0]:g} mm")
        rows.append(row)
        lines.append(say)
    out = {"measured": True, "bodies": rows, "no_process": unstated,
           "assumptions": [
               "points on every face, each standing for its share of the area; a straight "
               "line from each along a direction tells whether something is in the way: a "
               "feature narrower than the sample spacing can be missed",
               "molded and cast: a two-part mold opening along the pull, no side actions or "
               "cores; machined: a round tool along the stated axes, its own length and "
               "holder not modelled (a deep narrow pocket reads as reachable)"]}
    if min_draft is not None:
        out["min_draft"] = {"value": min_draft[0], "source": min_draft[2]}
    if tool_r is not None:
        out["tool_radius"] = {"value": tool_r[0], "source": tool_r[2]}
    summary = "; ".join(lines) if lines else "no body here states a process other than printed"
    if unstated:
        summary += (f". No process stated for {', '.join(unstated)}: say it with "
                    f"add_body(..., process=) or this call's `process`")
    out["summary"] = summary
    out["seconds"] = round(time.monotonic() - started, 2)
    return out
