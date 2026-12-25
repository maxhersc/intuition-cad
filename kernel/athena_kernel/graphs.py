"""Graphs of what was solved over time: any names of any results together, one panel a unit.

The lines are told apart by colour, by dash and by a name at their end, so they read
without colour. Limits are drawn as lines, and where one was passed is marked. numpy and
Pillow, no FreeCAD."""
import numpy as np
from PIL import Image, ImageDraw

from . import field_store
from .field_draw import INK, font, ticks
from .field_store import FieldError

#: Okabe and Ito's colours, told apart by every kind of colour vision, and a dash each
LINES = [((0, 114, 178), None), ((213, 94, 0), (14, 6)), ((0, 158, 115), (4, 5)), ((204, 121, 167), (18, 5, 4, 5)),
         ((86, 180, 233), (8, 8)), ((230, 159, 0), None), ((0, 0, 0), (3, 3)), ((110, 110, 110), (20, 8))]
MOST_LINES, MOST_PANELS = 8, 6


class Line:
    def __init__(self, name, unit, t, y):
        self.name, self.unit = name, unit
        self.t, self.y = np.asarray(t, dtype=float), np.asarray(y, dtype=float)


def of_result(id_):
    """([Line], [limit rows], [event rows], whether something else is to be said)."""
    rec = field_store.load(id_)
    if "frame_t" in rec and "series" not in rec:
        # a march of temperatures: each body's hottest and coldest at the instants kept
        tets, body, temps = rec["tets"], rec["tet_body"], rec["frames"]
        mine = [(n, np.unique(tets[body == b])) for b, n in enumerate(rec.facts["bodies"])]
        lines = [Line(f"{n}.{what}", "°C", rec["frame_t"], pick(temps[:, at], axis=1))
                 for n, at in mine if len(at) for what, pick in (("max", np.max), ("min", np.min))]
        limits = [{**v, "of": f"{v['of']}.max"} for v in rec.facts.get("limits") or []]
        return lines, limits, [], []
    if "t" not in rec or "series" not in rec:
        raise FieldError(f"{id_} has no series over time: `graph` is of `motion`, `coupled`, a "
                         "`thermal` `transient` and a script's log")
    t, y, f = rec["t"], rec["series"], rec.facts
    lines = [Line(n, u, t, row) for n, u, row in zip(f["names"], f["units"], y)]
    said = [w for w in [f["status"] if f.get("status") not in (None, "measured", "MEASURED") else "",
                        "IN DOUBT: " + f["doubts"][0][:110] if f.get("doubts") else ""] if w]
    return lines, f.get("limits") or [], f.get("events") or [], said


def of_log(rows):
    """Lines of what a script logged: [name, value] rows. A value {t: .., a: ..} or [t, a, ...] is over
    its own first number, a lone number over its place in the log."""
    got = {}
    for n, (name, value) in enumerate(rows):
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            got.setdefault((name, "entry"), []).append((len(got.get((name, "entry"), [])), value))
        elif isinstance(value, dict):
            over = next((k for k in ("t", "t_s", "time", "x") if isinstance(value.get(k), (int, float))), None)
            for k, v in value.items():
                if k != over and isinstance(v, (int, float)) and not isinstance(v, bool):
                    key = (f"{name}.{k}", over or "entry")
                    got.setdefault(key, []).append((value[over] if over else len(got.get(key, [])), v))
        elif isinstance(value, list) and len(value) > 1 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            for i, v in enumerate(value[1:]):
                got.setdefault((name if len(value) == 2 else f"{name}[{i + 1}]", "first number"), []).append(
                    (value[0], v))
    return [Line(name, "", *zip(*points)) for (name, _), points in got.items() if len(points) > 1], \
        {over for _, over in got}


def choose(lines, names):
    """The lines asked for: each name whole, or the only ones that begin with it."""
    if not names:
        return lines[:MOST_LINES]
    out = []
    for name in [names] if isinstance(names, str) else names:
        got = [k for k in lines if k.name == name] or [k for k in lines if k.name.startswith(f"{name}.")] or \
            [k for k in lines if k.name.split(": ")[-1] == name]
        if not got:
            have = [k.name for k in lines]
            raise FieldError(f"nothing is called {name!r}; there are {', '.join(have[:60])}"
                             + (f" and {len(have) - 60} more" if len(have) > 60 else ""))
        out += [k for k in got if k not in out]
    return out


def _stroke(pen, points, colour, dash, width):
    """A line of many points, whole or in dashes measured along it."""
    if dash is None or len(points) < 2:
        pen.line([tuple(p) for p in points], fill=colour, width=width, joint="curve")
        return
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
    turn, at, on, k = np.array(dash, dtype=float) * width / 2.5, 0.0, True, 0
    while at < along[-1]:
        end = min(at + turn[k % len(turn)], along[-1])
        if on and end > at:
            inner = (along > at) & (along < end)
            s = np.concatenate([[at], along[inner], [end]])
            pen.line([tuple(p) for p in np.stack([np.interp(s, along, points[:, i]) for i in (0, 1)], axis=1)],
                     fill=colour, width=width)
        at, on, k = end, not on, k + 1


def draw(lines, path, size=(1500, 1000), limits=(), events=(), said=(), over="time, s", title=""):
    """The graph, written to *path*: what the agent is told of each line, in words."""
    groups = {}
    for one in lines:
        groups.setdefault(one.unit, []).append(one)
    panels = [(u, rows[i:i + MOST_LINES]) for u, rows in groups.items() for i in range(0, len(rows), MOST_LINES)]
    if len(panels) > MOST_PANELS:
        raise FieldError(f"{len(lines)} lines in {len(panels)} panels is more than can be read: name fewer than "
                         f"{MOST_LINES} of each of {MOST_PANELS} units with `names`")
    w, h = size
    h = max(h, 230 * len(panels) + 120)
    picture = Image.new("RGB", (w, h), (255, 255, 255))
    pen = ImageDraw.Draw(picture)
    small, big = font(max(13, int(w * 0.0125))), font(max(15, int(w * 0.017)))
    top, foot, left = int(h * 0.02) + 22 + 26 * len(said), 62, int(w * 0.075)
    longest = max(pen.textlength(k.name, font=small) for k in lines)
    right = int(min(max(longest + 40, w * 0.08), w * 0.34))
    pen.text((left, 12), title, fill=INK, font=big)
    for i, words in enumerate(said):
        pen.text((left, 40 + 26 * i), words, fill=(190, 30, 30), font=small)
    low_t = min(float(np.nanmin(k.t)) for k in lines)
    high_t = max(float(np.nanmax(k.t)) for k in lines)
    high_t = high_t if high_t > low_t else low_t + 1
    each = (h - top - foot) / len(panels)
    told = []

    def across(t):
        return left + (np.asarray(t, dtype=float) - low_t) / (high_t - low_t) * (w - left - right)
    for n, (unit, rows) in enumerate(panels):
        y0, y1 = top + each * n + 30, top + each * (n + 1) - 16
        mine = [(lim, lim["max"] if lim.get("max") is not None else lim.get("min")) for lim in limits
                if any(k.name.split(": ")[-1] == str(lim["of"]).strip().lstrip("=").strip() for k in rows)]
        every = np.concatenate([k.y[np.isfinite(k.y)] for k in rows] + [[float(b)] for _, b in mine if b is not None])
        low, high = (float(every.min()), float(every.max())) if len(every) else (0.0, 1.0)
        pad = 0.06 * (high - low) or max(abs(high) * 0.05, 1e-9)
        low, high = low - pad, high + pad

        def up(v, low=low, high=high, y0=y0, y1=y1):
            return y1 - (np.asarray(v, dtype=float) - low) / (high - low) * (y1 - y0)
        for v in ticks(low, high, 5 if y1 - y0 > 220 else 3):
            pen.line([left, up(v), w - right, up(v)], fill=(226, 229, 233))
            pen.text((left - 8, up(v)), f"{v:.6g}", fill=INK, font=small, anchor="rm")
        for v in ticks(low_t, high_t, 8):
            pen.line([across(v), y0, across(v), y1], fill=(238, 240, 243))
            if n == len(panels) - 1:
                pen.text((across(v), y1 + 8), f"{v:.6g}", fill=INK, font=small, anchor="ma")
        pen.rectangle([left, y0, w - right, y1], outline=(150, 155, 163))
        pen.text((left, y0 - 5), unit or "no unit stated", fill=INK, font=small, anchor="ls")
        for e in events:
            if low_t <= e["t_s"] <= high_t:
                x = float(across(e["t_s"]))
                pen.line([x, y0, x, y1], fill=(170, 175, 183), width=1)
                if n == 0:
                    pen.text((x + 3, y0 + 4 + 16 * (events.index(e) % 3 + 1)), e["what"], fill=(110, 115, 123),
                             font=font(12))
        for lim, bound in mine:
            if bound is None:
                continue
            _stroke(pen, np.array([[left, float(up(bound))], [w - right, float(up(bound))]]), (190, 30, 30), (6, 6), 2)
            pen.text((w - right - 6, up(bound) - 3), f"{lim['of'].lstrip('=')} {'at most' if lim.get('max') is not None else 'at least'} "
                     f"{bound:g}: {'kept' if lim['ok'] else 'NOT MEASURED' if lim['ok'] is None else 'BROKEN'}",
                     fill=(190, 30, 30), font=font(13), anchor="rs")
            if lim.get("passed_at_s") is not None:
                x, y = float(across(lim["passed_at_s"])), float(up(bound))
                pen.ellipse([x - 6, y - 6, x + 6, y + 6], outline=(190, 30, 30), width=3)
        ends = []
        for i, k in enumerate(rows):
            colour, dash = LINES[i % len(LINES)]
            ok = np.isfinite(k.y) & np.isfinite(k.t)
            if not ok.any():
                continue
            points = np.stack([across(k.t[ok]), up(k.y[ok])], axis=1)
            _stroke(pen, _thin(points), colour, dash, 3)
            if ok.sum() <= 40:
                for x, y in points:
                    pen.ellipse([x - 3, y - 3, x + 3, y + 3], fill=colour)
            ends.append([float(points[-1, 1]), k.name, colour])
            a, b = int(np.argmax(k.y[ok])), int(np.argmin(k.y[ok]))
            t, y = k.t[ok], k.y[ok]
            u, at = f" {unit}" if unit else "", f" at {'t = ' if over.startswith('time') else ''}"
            told.append(f"{k.name}: {y[0]:.4g} to {y[-1]:.4g}{u}, least {y[b]:.4g}{at}{t[b]:.4g}, most {y[a]:.4g}"
                        f"{at}{t[a]:.4g}")
        # the names at the lines' ends, moved apart where they would overlap
        ends.sort()
        gap = small.size * 1.25 if hasattr(small, "size") else 16
        for i in range(1, len(ends)):
            ends[i][0] = max(ends[i][0], ends[i - 1][0] + gap)
        over_by = ends[-1][0] - y1 if ends else 0
        for i, (y, name, colour) in enumerate(ends):
            y = y - max(over_by, 0)
            dash = next(d for c, d in LINES if c == colour)
            _stroke(pen, np.array([[w - right + 5, y], [w - right + 30, y]]), colour, dash, 3)
            while pen.textlength(name, font=small) > right - 40 and len(name) > 4:
                name = name[:-2].rstrip(".…") + "…"
            pen.text((w - right + 35, y), name, fill=INK, font=small, anchor="lm")
    pen.text((left + (w - left - right) / 2, h - 22), over, fill=INK, font=small, anchor="mm")
    picture.save(path, "PNG", compress_level=6)
    return told, picture.size


def _thin(points, most=6000):
    """Many points a pixel as their highest and lowest there, so no peak is lost."""
    if len(points) <= most:
        return points
    column = np.floor(points[:, 0] / 1.0).astype(int)
    keep = np.zeros(len(points), bool)
    keep[[0, -1]] = True
    order = np.lexsort((points[:, 1], column))
    first = np.concatenate([[True], column[order][1:] != column[order][:-1]])
    keep[order[first]] = True
    keep[order[np.concatenate([first[1:], [True]])]] = True
    return points[keep]
