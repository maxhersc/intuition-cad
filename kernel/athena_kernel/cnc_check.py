"""`cnc`: whether a 3-axis mill can make a body, and what the stated cutters would leave
(CNC_SIM.md).

    simulate("cnc", {body, setups, tools, stock_margin_mm | stock_body, tolerance_mm,
                     source, grid_mm, orientations, time_limit_s})

reached through the existing `measure` request (`mechanics.QUERIES`). The geometry is
`cnc_map.py`'s height maps over the exact solid's tessellation.

IT READS AND NEVER WRITES: no document, transaction, log entry or history step.
EVERY MACHINING NUMBER IS THE CALLER'S (`cnc_inputs.py`). THE HARNESS INFORMS: no
answer is a verdict, and no setup is chosen. Only MADE bodies unless one is named.

Cells are sets, nested by what stands in the way: `unreached` (no stated setup sees
the cell, even with a tool of no width), `cutter` (seen, but no stated cutter gets
in), `holder` (the cutters would, the stickout or holder does not), and apart from
them `past_flute` (removed, but only with the shank beyond the flutes).

Units: millimetres and cubic millimetres.
"""
import hashlib
import itertools
import json
import math
import time

import numpy as np
from scipy import ndimage

import FreeCAD as App
import Part

from . import cnc_inputs, cnc_map, kinds, measure, model, structural

V = App.Vector

DEFAULT_SECONDS = 45.0
MAX_SECONDS = 100.0
#: Cells of one body's grid, at most; a stated `grid_mm` finer than this allows is
#: coarsened and said.
MAX_CELLS = 6_000_000
#: Places listed per figure.
PLACES = 8
#: Chord deflection of the tessellation the rays meet.
DEFLECTION_MM = 0.01
FIGURES = ("unreached", "cutter", "holder", "past_flute")
_KEPT: dict = {}
MAX_KEPT = 100

ASSUMPTIONS = (
    "3-axis: the tool comes straight along the setup's direction, over one grid in the "
    "body's axes; lengths are good to about one grid step and volumes to about surface "
    "area x grid, and a leftover nowhere two cells thick is not claimed",
    "what is left in corners reads LOW (8 to 21 % under in the hand-worked cases), so "
    "leave room under a limit",
    "no fixtures, jaws or table, and no other body in the way; the cutter's shape, "
    "flutes, stickout and holder only: no feeds, forces, deflection or toolpaths",
    "a drill plunges only on a bore of its own diameter along the setup; its point "
    "angle is not modelled",
)


def _r(value, places=3):
    return round(float(value), places) + 0.0


def _triangles(shape, size):
    points, facets = shape.tessellate(min(DEFLECTION_MM, size / 500.0) if size < 5
                                      else DEFLECTION_MM)
    p = np.array([(v.x, v.y, v.z) for v in points])
    return p[np.asarray(facets, int)]


def _box(shape):
    box = model.bbox(shape)
    return (np.array((box.XMin, box.YMin, box.ZMin)), np.array((box.XMax, box.YMax, box.ZMax)))


def _bores(shape):
    """Concave cylinders: (axis index, diameter, (x, y, z) of a point on the axis)."""
    out = []
    for face in shape.Faces:
        surface = face.Surface
        if not isinstance(surface, Part.Cylinder):
            continue
        axis = surface.Axis
        along = [i for i, c in enumerate((axis.x, axis.y, axis.z)) if abs(c) > 0.9999]
        if not along:
            continue
        u0, u1, v0, v1 = face.ParameterRange
        p = face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
        normal = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        radial = p - surface.Center
        radial = radial - axis * radial.dot(axis)
        if radial.dot(normal) < 0:
            c = surface.Center
            out.append((along[0], 2.0 * surface.Radius, (c.x, c.y, c.z)))
    return out


class _Body:
    """One body's grid, its cells and its height map from each side."""

    def __init__(self, shape, stock, margins, step, part_box):
        low, high = _box(shape)
        self.part_low, self.part_high = low, high
        if stock is not None:
            slow, shigh = _box(stock)
        else:
            m = margins or {}
            slow = low - [m.get("-x", 0), m.get("-y", 0), m.get("-z", 0)]
            shigh = high + [m.get("+x", 0), m.get("+y", 0), m.get("+z", 0)]
        want_low = np.minimum(low, slow)
        want_high = np.maximum(high, shigh)
        # cells line up with the part's own low faces
        def grid_at(s):
            start = low - np.ceil((low - want_low) / s - 1e-6) * s
            return cnc_map.Grid(start, want_high, s)
        grid = grid_at(step)
        while grid.cells > MAX_CELLS:
            step *= (grid.cells / MAX_CELLS) ** (1 / 3) * 1.02
            grid = grid_at(step)
        self.grid = grid
        size = float(max(high - low))
        tris = _triangles(shape, size)
        self.heights, self.odd = {}, 0
        for axis, name in enumerate("xyz"):
            inside, lowest, highest, odd = cnc_map.cast(grid, tris, axis)
            if axis == 2:
                self.part = inside
                self.odd = odd
            floor_up = grid.low[axis]
            floor_down = -(grid.low[axis] + grid.shape[axis] * grid.step)
            self.heights["+" + name] = (np.where(np.isfinite(highest), highest, floor_up),
                                        floor_up)
            self.heights["-" + name] = (np.where(np.isfinite(lowest), -lowest, floor_down),
                                        floor_down)
        xs = [grid.centres(i) for i in range(3)]
        within = [(c > slow[i] - 1e-9) & (c < shigh[i] + 1e-9) for i, c in enumerate(xs)]
        self.stock = (within[0][:, None, None] & within[1][None, :, None]
                      & within[2][None, None, :])
        if stock is not None:
            self.stock &= cnc_map.cast(grid, _triangles(stock, size), 2)[0]
        box = [(c > low[i] - 1e-9) & (c < high[i] + 1e-9) for i, c in enumerate(xs)]
        self.in_box = (box[0][:, None, None] & box[1][None, :, None] & box[2][None, None, :])
        #: cells that could be left on the part: inside its box, not part of it
        self.open = self.in_box & ~self.part
        self.bores = _bores(shape)

    def above(self, direction, surface):
        """The cells of the grid beyond *surface* on *direction*'s side."""
        axis = "xyz".index(direction[1])
        sign = 1.0 if direction[0] == "+" else -1.0
        centres = sign * self.grid.centres(axis)
        cells = centres[None, None, :] > surface[:, :, None] - 1e-9
        return np.moveaxis(cells, 2, axis)

    def surface(self, direction, tool, holder, flute):
        """The height map *tool* leaves from *direction*. `holder`: held up by the
        stickout; `flute`: and by the flute length, the shank taken as the wall."""
        height, floor = self.heights[direction]
        radius = tool.get("diameter_mm") / 2.0
        stick = tool.get("stickout_mm") if holder else None
        hold = (tool.get("holder_dia_mm") or tool.get("diameter_mm")) / 2.0
        if tool.type == "drill":
            return self._drilled(direction, tool, stick, hold, flute)
        out = cnc_map.machined(height, self.grid.step, floor, radius, tool.type == "ball",
                               stick, hold)
        if flute:
            # a wall beside the shank above the flutes: the same test as a holder of
            # the shank's own size at the flute length, one cell wider than the cutter
            out2 = cnc_map.machined(height, self.grid.step, floor, radius, tool.type == "ball",
                                    min(flute, stick or flute),
                                    radius + 1.5 * self.grid.step)
            out = np.maximum(out, out2)
        return out

    def _drilled(self, direction, tool, stick, hold, flute):
        height, floor = self.heights[direction]
        axis = "xyz".index(direction[1])
        a, b = [i for i in range(3) if i != axis]
        d = tool.get("diameter_mm")
        step = self.grid.step
        top = float(height.max()) + 1.0
        out = np.full(height.shape, top)
        ca, cb = self.grid.centres(a), self.grid.centres(b)
        for along, dia, point in self.bores:
            if along != axis or abs(dia - d) > step:
                continue
            r = np.hypot(ca[:, None] - point[a], cb[None, :] - point[b])
            hole = r < d / 2.0 - 0.5 * step
            if not hole.any():
                continue
            tip = float(height[hole].max())
            limit = min(x for x in (stick, flute, np.inf) if x is not None)
            if np.isfinite(limit):
                radius = hold if stick is not None and limit == stick else d / 2.0 + 1.5 * step
                around = height[r < radius]
                tip = max(tip, float(around.max()) - limit)
            disk = r < d / 2.0
            out[disk] = np.minimum(out[disk], tip)
        return np.maximum(out, height)


def _step_for(shape, tools, stated):
    """The grid step, and a sentence when a choice was made for the caller."""
    low, high = _box(shape)
    if stated:
        return stated
    if tools:
        return min(t.get("diameter_mm") for t in tools) / 2.0 / 12.0
    return float(max(high - low)) / 200.0


def _count(body, mask, tolerance_mask):
    """(volume, label array, regions, volume below the grid) of the cells of *mask*
    that are claimed."""
    cell = body.grid.step ** 3
    labels, n, thin = cnc_map.regions(mask & tolerance_mask)
    return float((labels > 0).sum()) * cell, labels, n, thin * cell


def _nearest_face(shape, point):
    vertex = Part.Vertex(V(*point))
    best = None
    for index, face in enumerate(shape.Faces):
        box = face.BoundBox
        if best and math.sqrt(
                max(box.XMin - point[0], 0, point[0] - box.XMax) ** 2
                + max(box.YMin - point[1], 0, point[1] - box.YMax) ** 2
                + max(box.ZMin - point[2], 0, point[2] - box.ZMax) ** 2) >= best[0]:
            continue
        try:
            distance = face.distToShape(vertex)[0]
        except Exception:
            continue
        if best is None or distance < best[0]:
            best = (distance, index, type(face.Surface).__name__.lower())
    return None if best is None else {"index": best[1], "kind": best[2]}


def _places(body, shape, labels, n):
    if not n:
        return []
    grid = body.grid
    sizes = np.bincount(labels.ravel(), minlength=n + 1)[1:]
    found = ndimage.find_objects(labels)
    out = []
    for k in np.argsort(-sizes, kind="stable")[:PLACES]:
        window = found[k]
        cells = np.argwhere(labels[window] == k + 1) + [w.start for w in window]
        centre = cells.mean(axis=0)
        at = cells[np.argmin(((cells - centre) ** 2).sum(axis=1))]
        point = [float(grid.low[i] + (at[i] + 0.5) * grid.step) for i in range(3)]
        out.append({"volume_mm3": _r(sizes[k] * grid.step ** 3),
                    "at_mm": [_r(c) for c in point],
                    "box_mm": ([_r(grid.low[i] + window[i].start * grid.step) for i in range(3)]
                               + [_r(grid.low[i] + window[i].stop * grid.step)
                                  for i in range(3)]),
                    "face": _nearest_face(shape, point)})
    return out


def _one_body(shape, stock, settings, deadline, orientations):
    """Every figure of one body."""
    started = time.monotonic()
    tools = settings.get("tools") or []
    setups = settings.get("setups") or []
    step = _step_for(shape, tools, settings.get("grid_mm"))
    body = _Body(shape, stock, settings.get("margins"), step, None)
    step = body.grid.step
    cell = step ** 3
    tolerance = settings["tolerance_mm"].value if "tolerance_mm" in settings else 0.0
    far = np.ones(body.grid.shape, bool)
    if tolerance > 0:
        far = ndimage.distance_transform_edt(~body.part) * step > tolerance + 1e-9
    row = {"grid_mm": _r(step, 4), "cells": body.grid.cells,
           "volume_mm3": _r(shape.Volume), "complete": True}
    if body.odd:
        row["rays_unpaired"] = body.odd
    if stock is not None:
        outside = body.part & ~body.stock
        if outside.any():
            row["part_outside_stock_mm3"] = _r(outside.sum() * cell)

    sides = list(cnc_inputs.DIRECTIONS) if orientations else list(setups)
    ideal = {d: body.above(d, body.heights[d][0]) for d in sides}
    have = {d: {"cutter": np.zeros(body.grid.shape, bool),
                "holder": np.zeros(body.grid.shape, bool),
                "flute": np.zeros(body.grid.shape, bool)} for d in sides}
    holder_asked = any(t.get("stickout_mm") for t in tools)
    flute_asked = any(t.get("flute_mm") for t in tools)
    runs, cut = [], []
    for d in list(setups) + [s for s in sides if s not in setups]:
        for tool in tools:
            if time.monotonic() > deadline:
                cut.append(f"{tool.name} {d}")
                continue
            free = body.above(d, body.surface(d, tool, False, None))
            held = free
            if tool.get("stickout_mm"):
                held = body.above(d, body.surface(d, tool, True, None))
            have[d]["cutter"] |= free
            have[d]["holder"] |= held
            flute = tool.get("flute_mm")
            if flute:
                have[d]["flute"] |= body.above(d, body.surface(d, tool, True, flute))
            elif flute_asked:
                have[d]["flute"] |= held
            if d in setups:
                runs.append({"tool": tool.name, "setup": d,
                             "reaches_mm3": _r((held & body.stock & ~body.part).sum() * cell)})
    if cut:
        row.update(complete=False, cut_short=cut)

    def union(names, key=None):
        total = np.zeros(body.grid.shape, bool)
        for d in names:
            total |= ideal[d] if key is None else have[d][key]
        return total

    if setups:
        seen = union(setups)
        volume, labels, n, thin = _count(body, body.open & ~seen, far)
        row["unreached_mm3"] = _r(volume)
        row["places"] = {"unreached": _places(body, shape, labels, n)}
        below = thin
        if tools:
            cutter = union(setups, "cutter")
            holder = union(setups, "holder")
            for key, mask in (("cutter", body.open & seen & ~cutter),
                              ("holder", body.open & cutter & ~holder)):
                volume, labels, n, thin = _count(body, mask, far)
                row[f"{key}_mm3"] = _r(volume)
                row["places"][key] = _places(body, shape, labels, n)
                below += thin
            row["leftover_mm3"] = _r(row["unreached_mm3"] + row["cutter_mm3"]
                                     + row["holder_mm3"])
            if flute_asked:
                deep = body.stock & ~body.part & holder & ~union(setups, "flute")
                volume, labels, n, thin = _count(body, deep, far)
                row["past_flute_mm3"] = _r(volume)
                row["places"]["past_flute"] = _places(body, shape, labels, n)
                below += thin
            removed = body.stock & ~body.part & holder
            row["removed_mm3"] = _r(removed.sum() * cell)
            row["stock_left_outside_box_mm3"] = _r(
                (body.stock & ~body.part & ~holder & ~body.in_box).sum() * cell)
            row["tool_runs"] = runs
            if not holder_asked:
                row["holder_not_checked"] = True
        row["below_grid_mm3"] = _r(below)

    if orientations:
        table = []
        for d in cnc_inputs.DIRECTIONS:
            entry = {"setup": d,
                     "unreached_mm3": _r(_count(body, body.open & ~ideal[d], far)[0])}
            if tools:
                entry["left_mm3"] = _r(_count(body, body.open & ~have[d]["holder"], far)[0])
            table.append(entry)
        row["orientations"] = table
        sets = {}
        for key, field in (("unreached", None),) + ((("left", "holder"),) if tools else ()):
            best = None
            for size in range(1, 7):
                if time.monotonic() > deadline and best is not None:
                    break
                found = []
                for names in itertools.combinations(cnc_inputs.DIRECTIONS, size):
                    volume = _count(body, body.open & ~union(names, field), far)[0]
                    found.append((volume, list(names)))
                low = min(v for v, _ in found)
                if best is None or low < best[0] - cell / 2:
                    best = (low, [n for v, n in found if v <= low + cell / 2])
                if best[0] == 0:
                    break
            sets[key] = {"left_mm3": _r(best[0]), "setups": best[1][:6],
                         "count": len(best[1])}
        row["smallest_setups"] = sets
    row["seconds"] = _r(time.monotonic() - started, 2)
    return row


def _kept(shape, stock, settings, deadline, orientations):
    try:
        text = shape.exportBrepToString()
        if stock is not None:
            text += stock.exportBrepToString()
        key = (hashlib.sha1(text.encode()).hexdigest(),
               json.dumps(cnc_inputs.describe(settings), sort_keys=True),
               settings.get("grid_mm"), orientations)
    except Exception:
        return _one_body(shape, stock, settings, deadline, orientations)
    if key in _KEPT:
        return dict(_KEPT[key], kept=True)
    got = _one_body(shape, stock, settings, deadline, orientations)
    if got["complete"]:
        if len(_KEPT) >= MAX_KEPT:
            _KEPT.clear()
        _KEPT[key] = got
    return got


def _not_measured(reasons, **extra):
    reasons = [reasons] if isinstance(reasons, str) else list(reasons)
    return {"measured": False, "status": "NOT MEASURED", "reasons": reasons,
            "summary": "NOT MEASURED: " + "; ".join(reasons),
            "assumptions": list(ASSUMPTIONS), **extra}


#: question -> the row figure it totals.
ANSWERS = {"unreached": "unreached_mm3", "leftover": "leftover_mm3",
           "past_flute": "past_flute_mm3", "removed": "removed_mm3"}


def _answers(rows, settings, skipped):
    gaps = cnc_inputs.not_measured(settings)
    out = {}
    for question, key in ANSWERS.items():
        if question in gaps:
            out[question] = {"measured": False, "why": gaps[question]}
            continue
        complete = bool(rows) and not skipped and all(
            key in r and (question == "unreached" or r["complete"]) for r in rows)
        guessed = [] if question == "unreached" else cnc_inputs.guessed(settings)
        if question == "unreached" and "tolerance_mm" in settings \
                and settings["tolerance_mm"].tag == "guess":
            guessed = ["tolerance_mm"]
        out[question] = {"measured": any(key in r for r in rows) or not rows,
                         "volume_mm3": _r(sum(r.get(key, 0) for r in rows)),
                         "complete": complete, "guessed": guessed}
    return out


def _spot(places):
    top = places[0]
    face = top.get("face")
    return (f"{len(places)} place(s) listed, largest {top['volume_mm3']:g} mm3 at "
            f"[{', '.join(f'{c:g}' for c in top['at_mm'])}]"
            + (f" (face {face['index']}, {face['kind']})" if face else ""))


def _body_line(row):
    bits = []
    for key, words in (("unreached_mm3", "no setup reaches"),
                       ("cutter_mm3", "the cutters cannot get into"),
                       ("holder_mm3", "stickout or holder stops short of"),
                       ("past_flute_mm3", "only reached with the shank past the flutes")):
        if row.get(key):
            places = row.get("places", {}).get(key[:-4]) or []
            bits.append(f"{words} {row[key]:g} mm3" + (f" ({_spot(places)})" if places else ""))
    if not bits:
        bits.append("nothing left in what was measured" if "leftover_mm3" in row else
                    "no undercut" if "unreached_mm3" in row else "not measured")
    if "removed_mm3" in row:
        bits.append(f"removes {row['removed_mm3']:g} mm3")
    text = f"{row['body']} (grid {row['grid_mm']:g} mm): " + "; ".join(bits)
    if row.get("cut_short"):
        text += (f" - CUT SHORT before {', '.join(row['cut_short'])}: what is left is an upper "
                 f"bound")
    sets = row.get("smallest_setups")
    if row.get("orientations"):
        text += ". Each side alone, mm3 unreached" + (" / left" if "left" in sets else "") + ": "
        text += " | ".join(f"{e['setup']} {e['unreached_mm3']:g}"
                           + (f" / {e['left_mm3']:g}" if "left_mm3" in e else "")
                           for e in row["orientations"])
        for key, words in (("unreached", "see everything"), ("left", "leave the least")):
            if key in sets:
                got = sets[key]
                text += (f". Fewest sides that {words} ({got['left_mm3']:g} mm3 left): "
                         + " or ".join("+".join(s) if len(s) == 1 else ", ".join(s)
                                       for s in got["setups"][:3])
                         + (f" (and {got['count'] - 3} more)" if got["count"] > 3 else ""))
        text += " (none is chosen)"
    return text


def cnc_check(body=None, setups=None, tools=None, stock_margin_mm=None, stock_body=None,
              stock_source=None, tolerance_mm=None, tolerance_source=None, source=None,
              grid_mm=None, orientations=False, time_limit_s=DEFAULT_SECONDS,
              settings_notes=None):
    """What a 3-axis mill would leave. See the module."""
    started = time.monotonic()
    given = dict(setups=setups, tools=tools, stock_margin_mm=stock_margin_mm,
                 stock_body=stock_body, stock_source=stock_source, tolerance_mm=tolerance_mm,
                 tolerance_source=tolerance_source, source=source, grid_mm=grid_mm)
    settings, problems = cnc_inputs.parse({k: v for k, v in given.items() if v is not None})
    problems = [str(n) for n in (settings_notes or [])] + problems
    try:
        limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), MAX_SECONDS)
    except ValueError as exc:
        return _not_measured(str(exc))
    stock = None
    if "stock_body" in settings:
        stock = model.shape_of(model.get_body(settings["stock_body"]))
        if not stock.Solids:
            return _not_measured(f"the stock body {settings['stock_body']} is not a solid")
    skipped_kind, not_solid, shapes = {}, [], {}
    for name in measure._body_names(body, "body"):
        obj = model.get_body(name)
        if body is None and name == settings.get("stock_body"):
            continue
        shape = model.shape_of(obj)
        kind = kinds.kind_of(obj)[0]
        if body is None and kind != "made":
            skipped_kind[name] = kind
        elif not shape.Solids:
            not_solid.append(name)
        else:
            shapes[name] = shape
    extra = {"settings": cnc_inputs.describe(settings)}
    if skipped_kind:
        extra["skipped_kind"] = [{"body": n, "kind": k} for n, k in sorted(skipped_kind.items())]
    if not_solid:
        extra["skipped_not_solid"] = not_solid
    gaps = cnc_inputs.not_measured(settings)
    if not shapes:
        return _not_measured(["there is no made solid body to mill"] + problems, **extra)
    if "setups" not in settings and not orientations:
        return _not_measured(
            ["no `setups` (the sides the tool comes from, such as [\"+z\", \"-z\"]) was "
             "stated; give them here or in `[cnc]` of project.toml, or ask "
             "`orientations: true` to compare the six"] + problems,
            answers=_answers([], settings, True), **extra)

    deadline = started + limit
    rows, unread = [], []
    for name in sorted(shapes, key=lambda n: len(shapes[n].Faces)):
        if time.monotonic() > deadline:
            unread.append(name)
            continue
        rows.append(dict(_kept(shapes[name], stock, settings, deadline, bool(orientations)),
                         body=name))
    out = {"measured": True, "status": "MEASURED", **extra, "bodies": rows,
           "complete": not unread and all(r["complete"] for r in rows),
           "answers": _answers(rows, settings, unread)}
    if unread:
        out["not_read"] = unread
    stated = [f"setups {', '.join(settings['setups'])}" if "setups" in settings
              else "no setups stated"]
    stated += [f"{t.name} {t.type} {t.get('diameter_mm'):g} mm" for t in
               settings.get("tools") or []]
    lines = [f"cnc check: {', '.join(stated)}"]
    lines += [_body_line(r) for r in rows]
    lines += sorted(set(gaps.values()))
    if unread:
        lines.append(f"Not read (time limit): {', '.join(unread)}")
    if skipped_kind:
        lines.append("Not made here, so not milled: " + ", ".join(
            f"{n} ({k})" for n, k in sorted(skipped_kind.items())))
    warnings = list(problems)
    guesses = cnc_inputs.guessed(settings)
    if guesses:
        warnings.append(f"the caller's own estimate (source `guess` or none): "
                        f"{', '.join(guesses)}; used as stated")
    for row in rows:
        for tool in settings.get("tools") or []:
            if tool.get("diameter_mm") / 2.0 < 3.0 * row["grid_mm"]:
                warnings.append(f"{row['body']}: {tool.name} is under 3 grid cells in radius "
                                f"(grid {row['grid_mm']:g} mm), so what it reaches is coarse; "
                                f"name one `body` or give a finer `grid_mm`")
        if settings.get("grid_mm") and row["grid_mm"] > settings["grid_mm"] * 1.001:
            warnings.append(f"{row['body']}: the grid is {row['grid_mm']:g} mm, not "
                            f"{settings['grid_mm']:g}: finer is more than {MAX_CELLS} cells")
        if row.get("rays_unpaired"):
            warnings.append(f"{row['body']}: {row['rays_unpaired']} column(s) of the "
                            f"tessellated solid did not close; they may read as empty")
        if row.get("part_outside_stock_mm3"):
            warnings.append(f"{row['body']}: {row['part_outside_stock_mm3']:g} mm3 of the part "
                            f"lies outside the stock")
        if row.get("holder_not_checked"):
            warnings.append("no `stickout_mm` on any tool: holder collisions and depth were "
                            "not checked")
    if not out["complete"]:
        warnings.append(f"the {limit:g} s time limit cut the check short: name one `body` or "
                        f"raise `time_limit_s` (at most {MAX_SECONDS:g})")
    out["warnings"] = list(dict.fromkeys(warnings))
    out["assumptions"] = list(ASSUMPTIONS)
    out["summary"] = ". ".join(lines)
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out
