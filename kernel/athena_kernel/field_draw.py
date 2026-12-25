"""Pictures of solved fields that can be read (docs/sim/pictures.md).

Two ways of drawing, one scale. ON THE PART: the bodies in space, a cut of them, a slice
of the air round them, its paths. FLAT: a cut square on, with its axes in mm. In both a
pixel's colour is the number there on the scale beside it, exactly: no light, no shadow and
no smoothing touches it, so the picture can be measured with a colour picker, and is by the
tests. Every picture says what it is of, its unit, what its scale cuts off, how the bodies
are drawn when larger than true, and what the solver doubted.

`frames(folder, options)` is `show`'s `field`. Nothing here solves."""
import os
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import field_geometry as fg, field_scale as fs, field_source, field_store, photo, render
from .field_store import FieldError

BODY = (150, 155, 163)
WARN = (190, 30, 30)
INK = (44, 49, 58)
#: most pictures in one sheet, and instants a video shows the agent
MOST_PANELS = 9
QUALITY = photo.Quality(2, 28, 10, 640)


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except Exception:           # noqa: BLE001 — an old Pillow
        return ImageFont.load_default()


class View:
    """What of a result one picture shows: the same for every panel and frame of one request."""

    def __init__(self, options, sources):
        o = options
        self.o = o
        self.sources = sources
        self.bodies = [o["bodies"]] if isinstance(o.get("bodies"), str) else o.get("bodies")
        hide = [o["hide"]] if isinstance(o.get("hide"), str) else list(o.get("hide") or [])
        every = list(dict.fromkeys(b for s in sources for b in s.bodies))
        for key, given in (("bodies", self.bodies or []), ("hide", hide)):
            lost = [b for b in given if b not in every]
            if lost:
                raise FieldError(f"`{key}` names {lost[0]!r}, which this result does not have; it has "
                                 f"{', '.join(every)}")
        if hide:
            self.bodies = [b for b in (self.bodies or every) if b not in hide]
        self.field = sources[0].field(o.get("field"))
        for s in sources[1:]:
            s.field(self.field)
        try:
            self.mode = int(o.get("mode") or 1)
        except (TypeError, ValueError):
            raise FieldError("`mode` is one number") from None
        self.air = isinstance(sources[0], field_source._Air)
        self.lines = o.get("streamlines")
        self.section = self._section(o.get("section"))
        on_skin = self.air and self.field in ("pressure", "friction") and o.get("view") is not None
        if self.air and self.section is None and not self.lines and not on_skin and self.field != "friction":
            self.section = self._section({"axis": "xyz"[sources[0].slice_axis()]})
        self.flat = o.get("flat")
        if self.flat is None:
            self.flat = bool(self.section) and self.air and o.get("view") is None
        if self.flat and self.section is None:
            raise FieldError("`flat` is of a cut: give `section` {axis, at}")
        self.enlarge = self._enlarge(o.get("exaggerate"))

    def _section(self, raw):
        if raw in (None, False, {}):
            return None
        if isinstance(raw, str):
            raw = {"axis": raw}
        if not isinstance(raw, dict) or str(raw.get("axis", "")).lower() not in tuple("xyz"):
            raise FieldError("`section` is {axis: x | y | z, at: mm, keep: '+' | '-'}")
        axis = "xyz".index(str(raw["axis"]).lower())
        at = raw.get("at", raw.get("at_mm"))
        low, high = self.box()
        if at is None:
            # the middle, as a round number that is the middle to a thousandth of the size
            at = float(low[axis] + high[axis]) / 2
            fine = 10.0 ** np.floor(np.log10(max(float(high[axis] - low[axis]), 1e-9) / 1000))
            at = float(np.round(at / fine) * fine) + 0.0
        return {"axis": axis, "at": float(at), "keep": raw.get("keep")}

    def _enlarge(self, asked):
        """How many times larger than true the bodies' movement is drawn."""
        if self.air or not isinstance(self.sources[0], field_source.Solid):
            return 0.0
        moves = [s.move(self.mode) for s in self.sources]
        if any(m is None for m in moves):
            return 0.0
        if asked is not None:
            if float(asked) < 0:
                raise FieldError("`exaggerate` is 0 or more; 1 is true size")
            if self.field != "shape":
                return float(asked)
        most = max(float(np.linalg.norm(m, axis=1).max()) for m in moves)
        low, high = self.box()
        fit = 0.06 * float(np.linalg.norm(high - low)) / max(most, 1e-30)
        if self.field == "shape":
            return fit * (float(asked) if asked is not None else 1.0)
        if self.field == "displacement" or self.o.get("moved"):
            return max(1.0, float(f"{fit:.1g}"))
        return 1.0

    def box(self):
        boxes = [s.box(self.bodies) for s in self.sources]
        return np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0)


# ── the geometry of one picture ─────────────────────────────────────────────

def _grey(points, tris):
    return {**fg.patch(points, tris, {"v": np.full(len(points), np.nan)}, fg.creases(points, tris))}


def parts(view, source, t=None, share=1.0, carry=None):
    """[(patch, plain?)] of what stands in space. *share*: of the movement, for a video."""
    move = view.enlarge * share
    out = []
    if view.air:
        on_skin = view.section is None and view.field in ("pressure", "friction")
        if on_skin:
            out += source.surface(view.field, view.bodies)
        else:
            out += [_grey(p, t_) for n, p, t_ in source.skins() if view.bodies is None or n in view.bodies]
        if view.section is not None:
            cut = source.cut(view.field, view.section["axis"], view.section["at"])
            out.append(_near(cut, view, source))
        if view.lines:
            out.append(_paths(view, source, coloured=not on_skin and view.section is None and view.field == "speed"))
        return out
    s = view.section
    skin = source.surface(view.field, view.bodies, t, move, view.mode, carry)
    if s is None:
        return skin
    keep = _kept_side(view)
    out = [_clip(p, s["axis"], s["at"], keep) for p in skin]
    cut = source.cut(view.field, s["axis"], s["at"], view.bodies, t, view.mode)
    if move and len(cut["points"]):
        u = source.move(view.mode)
        a, b = cut["pairs"].T
        f = cut["share"][:, None]
        cut["built"] = cut["points"]
        cut["points"] = cut["points"] + move * (u[a] * (1 - f) + u[b] * f)
    if not len(cut["tris"]):
        raise FieldError(f"nothing is at {'xyz'[s['axis']]} = {s['at']:g} mm")
    return [*out, cut]


def _kept_side(view):
    """The side left standing is the far one, so the cut is seen."""
    asked = view.section.get("keep")
    if asked in ("+", "-"):
        return 1 if asked == "+" else -1
    a, e = np.radians(angles(view.o))
    toward = (np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e))[view.section["axis"]]
    return -1 if toward >= 0 else 1


def _clip(p, axis, at, keep):
    """A surface with the side of the plane that is not kept taken off."""
    d = (p["points"][:, axis] - at) * keep
    up = d[p["tris"]] >= 0
    n = up.sum(axis=1)
    whole = p["tris"][n == 3]
    points, values = [p["points"]], [p["values"]["v"]]
    base, tris = len(p["points"]), [whole]

    def between(a, b):
        nonlocal base
        f = d[a] / (d[a] - d[b])
        points.append(p["points"][a] * (1 - f[:, None]) + p["points"][b] * f[:, None])
        values.append(p["values"]["v"][a] * (1 - f) + p["values"]["v"][b] * f)
        base += len(a)
        return np.arange(base - len(a), base)
    for count in (1, 2):
        pick = np.flatnonzero(n == count)
        if not len(pick):
            continue
        lone = (up[pick] == (count == 1)).argmax(axis=1)
        a, b, c = (p["tris"][pick, (lone + i) % 3] for i in range(3))
        ab, ac = between(a, b), between(a, c)
        tris += [np.stack([a, ab, ac], 1)] if count == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    line = {}
    for name in ("lines", "cells"):
        e = p[name]
        line[name] = e[(d[e] >= 0).all(axis=1)] if len(e) else e
    return fg.patch(np.concatenate(points), np.concatenate(tris), {"v": np.concatenate(values)}, **line)


def _window(view, source):
    """The part of the plane that is shown: [[low], [high]] along the two other axes."""
    axis = view.section["axis"]
    b, c = (x for x in range(3) if x != axis)
    asked = view.o.get("window")
    low, high = source.box(view.bodies)
    if asked == "all" and view.air:
        low, high = source.low, source.high
    elif isinstance(asked, (list, tuple)):
        try:
            (x0, y0), (x1, y1) = (tuple(map(float, p)) for p in asked)
        except (TypeError, ValueError):
            raise FieldError("`window` is [[low, low], [high, high]] in mm along the picture's two axes, "
                             "or \"all\"") from None
        return np.array([min(x0, x1), min(y0, y1)]), np.array([max(x0, x1), max(y0, y1)])
    elif view.air:
        size = max(float((high - low)[[b, c]].max()), 1e-6)
        way = np.zeros(3) if source.stream is None else np.sign(np.array(source.stream, dtype=float))
        low = np.maximum(low - 0.6 * size - 0.2 * size * (way < 0), source.low)
        high = np.minimum(high + 0.6 * size + 0.9 * size * (way > 0), source.high)
    else:
        pad = 0.04 * float((high - low)[[b, c]].max())
        low, high = low - pad, high + pad
    return low[[b, c]], high[[b, c]]


def _near(cut, view, source):
    """A slice of the air, only as much of it as is shown."""
    low, high = _window(view, source)
    b, c = (x for x in range(3) if x != view.section["axis"])
    cut["tris"] = cut["tris"][np.isfinite(cut["values"]["v"][cut["tris"]]).all(axis=1)]
    if not view.o.get("mesh"):
        cut["cells"] = cut["cells"][:0]
    for k, x0, x1 in ((b, low[0], high[0]), (c, low[1], high[1])):
        cut = _clip(_clip(cut, k, x0, 1), k, x1, -1)
    return cut


def _paths(view, source, coloured):
    low, high = source.box(view.bodies)
    size = high - low
    reach = float(np.linalg.norm(size))
    count = 48
    if isinstance(view.lines, dict):
        count = int(view.lines.get("count") or count)
    elif not isinstance(view.lines, bool):
        count = int(view.lines)
    if not 1 <= count <= 2000:
        raise FieldError("`streamlines` is true, a number of them up to 2000, or {count, from: [[x, y, z], ...]}")
    seeds = view.lines.get("from") if isinstance(view.lines, dict) else None
    if seeds is None:
        # a rake across the stream, as far up it as the bodies are long, a little wider than they are
        way = source.stream if source.stream is not None else (1, 0, 0)
        a = int(np.abs(way).argmax())
        b, c = (x for x in range(3) if x != a)
        wide = [min(high[k] + 0.25 * size[k], source.high[k]) - max(low[k] - 0.25 * size[k], source.low[k]) for k in (b, c)]
        rows = max(1, int(round(np.sqrt(count * wide[1] / max(sum(wide) - wide[1], 1e-9)))))
        rows = min(rows, count)
        across = max(1, count // rows)
        seeds = np.zeros((rows * across, 3))
        start = low[a] - 0.4 * reach if way[a] > 0 else high[a] + 0.4 * reach
        inside = 0.02 * (source.high[a] - source.low[a])
        seeds[:, a] = np.clip(start, source.low[a] + inside, source.high[a] - inside)
        u, v = ((np.arange(n) + 0.5) / n for n in (across, rows))
        u, v = (x.ravel() for x in np.meshgrid(u, v))
        for k, w, x in ((b, wide[0], u), (c, wide[1], v)):
            seeds[:, k] = max(low[k] - 0.25 * size[k], source.low[k]) + w * x
    lines = fg.streamlines(source.flow(), np.array(seeds, dtype=float).reshape(-1, 3), reach / 90, most=500)
    # kept near the bodies: a wake is shown for about two of their lengths
    lines = [(p[near], s[near]) for p, s in lines
             if (near := ((p >= low - 0.7 * reach) & (p <= high + 1.5 * reach)).all(axis=1)).sum() > 3]
    if not lines:
        raise FieldError("no streamline could be followed from there: name where they start with "
                         "`streamlines` {from: [[x, y, z], ...]}")
    out = fg.tubes(lines, reach * 0.0028)
    out["values"] = {"v": out["values"]["speed"] if coloured else np.full(len(out["points"]), np.nan)}
    return out


# ── on the part ─────────────────────────────────────────────────────────────

VIEWS = {"hero": (-38, 24), "front": (-90, 0), "back": (90, 0), "right": (0, 0), "left": (180, 0),
         "top": (-90, 89), "bottom": (-90, -89), "three_quarter_left": (-142, 24), "back_right": (38, 24),
         "back_left": (142, 24), "low": (-38, 6), "high": (-38, 48)}


def angles(options):
    view = options.get("view") or "hero"
    if isinstance(view, str):
        if view not in VIEWS:
            raise FieldError(f"no view {view!r}; the views are {', '.join(VIEWS)}, or [degrees about Z, "
                             f"degrees above the floor]")
        return VIEWS[view]
    try:
        azimuth, elevation = (float(v) for v in view)
    except (TypeError, ValueError):
        raise FieldError("`view` is a name or [degrees about Z, degrees above the floor]") from None
    return azimuth, max(-89.0, min(89.0, elevation))


def _shaded(points, tris, smooth=0.8):
    """Its own three corners for every triangle, with the normal of what meets there about as
    flat as it: round things look round, and an edge stays an edge."""
    c = points[tris]
    way = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    flat = way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-30)
    at = tris.ravel()                                   # corner -> its point
    order = np.argsort(at, kind="stable")
    count = np.bincount(at, minlength=len(points))
    first = np.concatenate([[0], np.cumsum(count)])[:-1]
    many = count[at]                                    # corners that meet where this one is
    mine = np.repeat(np.arange(len(at)), many)
    step = np.arange(len(mine)) - np.repeat(np.cumsum(many) - many, many)
    other = order[first[at[mine]] + step] // 3
    alike = np.einsum("ij,ij->i", flat[mine // 3], flat[other]) > smooth
    n = np.stack([np.bincount(mine[alike], way[other[alike], k], len(at)) for k in range(3)], axis=1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    return points[at], n, np.arange(len(at)).reshape(-1, 3)


def _mesh(p, cells):
    if len(p["tris"]) and not np.isfinite(p["values"]["v"]).any():      # lit, having no colours
        points, n, tris = _shaded(p["points"], p["tris"])
        ends = p["points"][p["lines"]]
        return points, n, tris, ends[:, 0], ends[:, 1], False
    lines = np.concatenate([p["lines"], p["cells"]]) if cells else p["lines"]
    n = np.zeros_like(p["points"])
    c = p["points"][p["tris"]]
    way = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    for i in range(3):
        np.add.at(n, p["tris"][:, i], way)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    return (p["points"], n, p["tris"], p["points"][lines[:, 0]], p["points"][lines[:, 1]], False)


def camera_for(clouds, options, size):
    cloud = np.concatenate(clouds)
    if len(cloud) > 60000:
        ends = np.concatenate([cloud.argmin(axis=0), cloud.argmax(axis=0)])
        cloud = np.concatenate([cloud[::len(cloud) // 50000], cloud[ends]])
    return photo.frame(cloud, *angles(options), size=size, fill=0.74)


def draw(patches, camera, scale, cells=False, extra=()):
    """The bodies of *patches* in the colours of *scale*; *extra*: [(mesh, look)] with none."""
    meshes = [_mesh(p, cells) for p in patches] + [m for m, _ in extra]
    looks = [photo.Look(BODY, "matte")] * len(patches) + [k for _, k in extra]
    values = {i: p["values"]["v"] for i, p in enumerate(patches) if np.isfinite(p["values"]["v"]).any()}
    picture = photo.draw(meshes, looks, camera, floor=False, backdrop="white", quality=QUALITY,
                         edges=0.75, values=values, paint=scale.paint)
    _triad(picture, camera)
    return picture


def _triad(picture, camera):
    """Which way X, Y and Z go, at the lower left."""
    w, h = picture.size
    r = 0.055 * h
    x, y = 2.0 * r, h - 3.1 * r
    pen = ImageDraw.Draw(picture)
    ends = [(float(camera.right[i]), float(-camera.up[i]), float(camera.toward[i]), "XYZ"[i]) for i in range(3)]
    for dx, dy, near, name in sorted(ends, key=lambda e: e[2]):
        if np.hypot(dx, dy) > 0.12:
            pen.line([x, y, x + dx * r, y + dy * r], fill=INK, width=max(2, h // 400))
            pen.text((x + dx * r * 1.32, y + dy * r * 1.32), name, fill=INK, font=font(int(h * 0.022)), anchor="mm")


# ── flat ────────────────────────────────────────────────────────────────────

def raster(cut, axis, low, high, size):
    """The numbers of a cut on a grid of pixels, first row at the top: {name: (h, w)}, NaN where
    nothing is. A pixel holds the number at its middle."""
    w, h = size
    b, c = (x for x in range(3) if x != axis)
    p = cut["points"]
    n = len(p)
    blank = {k: np.full(h * w, np.nan) for k in cut["values"]}
    if not len(cut["tris"]):
        return {k: v.reshape(h, w) for k, v in blank.items()}
    sx, sy = w / (high[0] - low[0]), h / (high[1] - low[1])
    screen = np.stack([(p[:, b] - low[0]) * sx, (high[1] - p[:, c]) * sy, np.zeros(n)], axis=1)

    class scene:                        # noqa: N801 — what `render._visible` reads
        triangles, closed = cut["tris"], np.zeros(len(cut["tris"]), bool)
    buffer, bits, _ = render._visible(screen, scene, (h, w), (0.0, 1.0))
    seen = np.flatnonzero(buffer)
    tag = len(cut["tris"]) - (buffer[seen] & ((1 << bits) - 1))
    y, x = np.divmod(seen, w)
    corner = screen[cut["tris"][tag]]
    (x0, x1, x2), (y0, y1, y2) = corner[:, :, 0].T, corner[:, :, 1].T
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    gx, gy = x + 0.5, y + 0.5
    u = ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / area
    v = ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / area
    share = np.clip(np.stack([u, v, 1 - u - v], axis=1), 0, 1)
    for k in blank:
        blank[k][seen] = (share * cut["values"][k][cut["tris"][tag]]).sum(axis=1)
    return {k: v.reshape(h, w) for k, v in blank.items()}


def _outline(points, tris, axis, at):
    """Where a plane crosses a surface: (k, 2, 3)."""
    d = points[:, axis] - at
    d = np.where(np.abs(d) < 1e-9, 1e-9, d)
    up = (d[tris] > 0).sum(axis=1)
    t = tris[(up > 0) & (up < 3)]
    if not len(t):
        return np.zeros((0, 2, 3))
    ends = []
    for i in range(3):
        a, b = t[:, i], t[:, (i + 1) % 3]
        f = np.where((d[a] > 0) != (d[b] > 0), d[a] / np.where(d[a] == d[b], 1, d[a] - d[b]), np.nan)[:, None]
        ends.append(points[a] * (1 - f) + points[b] * f)
    ends = np.stack(ends, axis=1)
    return ends[np.isfinite(ends[..., 0])].reshape(-1, 2, 3)


def _unit(size):
    """What letters and lines are sized by, so a low wide picture has no tiny ones."""
    return max(size[1], 0.5625 * size[0])


def flat_size(size, windows):
    """No taller than what is cut needs, so a long part is not a strip in an empty page."""
    w, h = size
    tall = max(float((b - a)[1] / (b - a)[0]) for a, b in windows)
    return w, min(h, max(int(h * 0.42), int(w * 0.905 * tall + 0.12 * _unit(size)))) // 2 * 2


def flat_frame(size, low, high):
    """(x0, y0, wide, tall, pixels a mm) of the plane within a flat picture of *size*."""
    w, h = size
    unit = _unit(size)
    left, right, top, foot = int(w * 0.075), int(w * 0.02), int(unit * 0.04), int(unit * 0.075)
    room = w - left - right, h - top - foot
    each = min(room[0] / (high[0] - low[0]), room[1] / (high[1] - low[1]))
    wide, tall = (max(2, int(round((high[i] - low[i]) * each))) for i in (0, 1))
    return left + (room[0] - wide) // 2, top + (room[1] - tall) // 2, wide, tall, each


def flat(view, source, scale, size, t=None, window=None):
    """A cut square on, axes in mm. Drawn twice as fine, so its lines are smooth; a pixel inside
    one cell or element keeps its colour, being the mean of four alike."""
    size = size[0] * 2, size[1] * 2
    return _flat(view, source, scale, size, t, window).resize((size[0] // 2, size[1] // 2), Image.BOX)


def _flat(view, source, scale, size, t, window):
    axis, at = view.section["axis"], view.section["at"]
    b, c = (x for x in range(3) if x != axis)
    low, high = window or _window(view, source)
    lines = bool(view.lines) and view.air
    cut = source.cut(view.field, axis, at, flow=True) if lines else source.cut(
        view.field, axis, at, bodies=view.bodies, t=t, mode=view.mode)
    if not len(cut["tris"]):
        raise FieldError(f"nothing is at {'xyz'[axis]} = {at:g} mm")
    w, h = size
    unit = _unit(size)
    small = font(int(unit * 0.021))
    x0, y0, wide, tall, each = flat_frame(size, low, high)
    got = raster(cut, axis, low, high, (wide, tall))
    has = np.isfinite(got["v"])
    colour = np.empty((tall, wide, 3))
    colour[:] = np.array(BODY if view.air else (255, 255, 255)) / 255.0
    colour[has] = scale.paint(got["v"][has])
    picture = Image.new("RGB", (w, h), (255, 255, 255))
    inner = Image.fromarray((colour * 255 + 0.5).astype(np.uint8), "RGB")
    pen = ImageDraw.Draw(inner)

    def spot(p):
        return (p[..., 0] - low[0]) * each, (high[1] - p[..., 1]) * each

    def strokes(segments, fill, width):
        x, y = spot(segments[:, :, [b, c]])
        for (xa, xb), (ya, yb) in zip(x.tolist(), y.tolist()):
            pen.line([xa, ya, xb, yb], fill=fill, width=width)
    if view.o.get("mesh") and len(cut["cells"]):
        strokes(cut["points"][cut["cells"]], (90, 95, 105), 1)
    if view.air:
        for _, p, tris in source.skins():
            strokes(_outline(p, tris, axis, at), (20, 22, 26), max(2, int(unit) // 500))
    else:
        strokes(cut["points"][cut["lines"]], (20, 22, 26), max(2, int(unit) // 500))
    if lines:
        _draw_paths(pen, got, axis, (wide, tall), unit)
    picture.paste(inner, (x0, y0))
    pen = ImageDraw.Draw(picture)
    pen.rectangle([x0 - 1, y0 - 1, x0 + wide, y0 + tall], outline=INK)
    for i, name in ((0, "xyz"[b]), (1, "xyz"[c])):
        for v in ticks(low[i], high[i], 6 if (wide, tall)[i] > 0.35 * unit else 3):
            if i == 0:
                x = x0 + (v - low[0]) * each
                pen.line([x, y0 + tall, x, y0 + tall + 6], fill=INK)
                pen.text((x, y0 + tall + 9), f"{v:.6g}", fill=INK, font=small, anchor="ma")
            else:
                y = y0 + (high[1] - v) * each
                pen.line([x0 - 6, y, x0, y], fill=INK)
                pen.text((x0 - 10, y), f"{v:.6g}", fill=INK, font=small, anchor="rm")
    pen.text((x0 + wide, y0 + tall + 9 + unit * 0.024), f"{'xyz'[b]}, mm", fill=INK, font=small, anchor="ra")
    pen.text((x0 - 10, y0 - unit * 0.014), f"{'xyz'[c]}, mm", fill=INK, font=small, anchor="rs")
    return picture


def _draw_paths(pen, got, axis, size, h):
    """In-plane paths of the air, about evenly spread, with heads that point its way."""
    w, tall = size
    u, v = (got[f"u{x}"] for x in range(3) if x != axis)
    ok = np.isfinite(u) & np.isfinite(v)
    fast = np.where(ok, np.hypot(u, v), 0.0)
    least = 1e-3 * max(float(fast.max()), 1e-30)
    gap = max(10.0, h / 34)
    used = np.zeros((int(tall / gap) + 2, int(w / gap) + 2), bool)
    order = [(x, y) for y in np.arange(gap / 2, tall, gap) for x in np.arange(gap / 2, w, gap)]

    def way(x, y):
        i, j = int(y), int(x)
        if not (0 <= i < tall and 0 <= j < w) or not ok[i, j] or fast[i, j] <= least:
            return None
        return u[i, j] / fast[i, j], -v[i, j] / fast[i, j]
    for start in order:
        if used[int(start[1] / gap), int(start[0] / gap)]:
            continue
        here = int(start[1] / gap), int(start[0] / gap)
        mine, both = {here}, []
        for sign in (-1, 1):
            x, y = start
            path, last = [(x, y)], here
            for _ in range(int(3 * (w + tall) / 2)):
                a = way(x, y)
                m = a and way(x + sign * a[0], y + sign * a[1])
                if not m:
                    break
                x, y = x + sign * 2 * m[0], y + sign * 2 * m[1]
                if not (0 <= x < w and 0 <= y < tall):
                    break
                cell = int(y / gap), int(x / gap)
                if used[cell] or (cell != last and cell in mine):       # another's, or round to its own
                    break
                mine.add(cell)
                last = cell
                path.append((x, y))
            both.append(path)
        path = both[0][::-1] + both[1][1:]
        if len(path) * 2 < 2.5 * gap:
            continue
        for cell in mine:
            used[cell] = True
        pen.line(path, fill=(255, 255, 255), width=max(3, int(h) // 330))
        pen.line(path, fill=(15, 15, 15), width=max(1, int(h) // 900))
        for k in range(len(path) // 2 if len(path) < 160 else 80, len(path) - 1, 160):
            (x, y), a = path[k], way(*path[k])
            if a:
                r = h / 130
                pen.polygon([(x + a[0] * r, y + a[1] * r), (x - a[0] * r - a[1] * r * 0.7, y - a[1] * r + a[0] * r * 0.7),
                             (x - a[0] * r + a[1] * r * 0.7, y - a[1] * r - a[0] * r * 0.7)], fill=(15, 15, 15))


def ticks(low, high, count=5):
    """Round numbers from *low* to *high*, about *count* of them."""
    wide = max(float(high - low), 1e-300)
    raw = wide / count
    power = 10.0 ** np.floor(np.log10(raw))
    step = next(power * m for m in (1, 2, 2.5, 5, 10) if power * m >= raw * 0.999)
    first = np.ceil(low / step - 1e-9)
    return [float(k * step) + 0.0 for k in np.arange(first, np.floor(high / step + 1e-9) + 1)]


# ── the words, the scale, and several in one ────────────────────────────────

def legend(picture, scale, box, size):
    """The scale in *box* (x, y, width, height), its two ends past it shown when it cuts any off."""
    x, y, w, h = box
    pen = ImageDraw.Draw(picture)
    bar = max(12, int(picture.size[0] * 0.014))
    tall = h - 5 * size
    y += 3 * size
    rows = scale.paint(scale.low + (scale.high - scale.low) * np.linspace(1, 0, tall))
    picture.paste(Image.fromarray(np.repeat((rows * 255 + 0.5).astype(np.uint8)[:, None], bar, axis=1), "RGB"), (x, y))
    pen.rectangle([x - 1, y - 1, x + bar, y + tall], outline=INK)
    for v in ticks(scale.low, scale.high, 6):
        at = y + tall * (scale.high - v) / (scale.high - scale.low)
        pen.line([x + bar, at, x + bar + 5, at], fill=INK)
        pen.text((x + bar + 9, at), f"{v:.5g}", fill=INK, font=font(size), anchor="lm")
    if scale.over:
        pen.polygon([(x, y - 3), (x + bar, y - 3), (x + bar / 2, y - 3 - bar)], fill=tuple((fs.OVER * 255).astype(int)))
    if scale.under:
        low = y + tall + 3
        pen.polygon([(x, low), (x + bar, low), (x + bar / 2, low + bar)], fill=tuple((fs.UNDER * 255).astype(int)))
    pen.text((x, y - 3 - bar - size * 0.4), scale.unit or "share", fill=INK, font=font(size), anchor="ls")


def finish(panels, titles, scale, head, warn, foot):
    """The panels side by side under one heading with one scale."""
    w, h = panels[0].size
    unit = _unit((w, h))
    n = len(panels)
    across = int(np.ceil(np.sqrt(n)))
    down = int(np.ceil(n / across))
    side, band = int(w * 0.13), int(unit * 0.058)
    below = int(unit * 0.036) * max(1, len(foot)) + int(unit * 0.02)
    if n > 1:
        shrink = 1.0 / across
        panels = [p.resize((int(w * shrink), int(h * shrink)), Image.LANCZOS) for p in panels]
    pw, ph = panels[0].size
    row = int(unit * 0.032) if any(titles) else 0
    out = Image.new("RGB", (pw * across + side, band + (ph + row) * down + below), (255, 255, 255))
    pen = ImageDraw.Draw(out)
    big, small = font(int(unit * 0.028)), font(int(unit * 0.021))
    pen.text((int(w * 0.02), int(band * 0.55)), head, fill=INK, font=big, anchor="lm")
    if warn:
        words = "  ".join(warn)
        wide = pen.textlength(words, font=big)
        x = out.size[0] - wide - int(w * 0.03)
        pen.rectangle([x - 10, band * 0.1, x + wide + 10, band * 0.98], fill=WARN)
        pen.text((x, band * 0.55), words, fill=(255, 255, 255), font=big, anchor="lm")
    for i, p in enumerate(panels):
        x, y = (i % across) * pw, band + (i // across) * (ph + row)
        if titles[i]:
            pen.text((x + int(w * 0.02), y + row * 0.5), titles[i], fill=INK, font=small, anchor="lm")
        out.paste(p, (x, y + row))
    tall = min(int(max(h * 0.96, unit * 0.5)), (ph + row) * down)
    legend(out, scale, (pw * across + int(w * 0.012), band + ((ph + row) * down - tall) // 2, side, tall),
           max(12, int(unit * 0.021)))
    for i, words in enumerate(foot):
        pen.text((int(w * 0.02), out.size[1] - below + int(unit * 0.036) * (i + 0.6)), words, fill=INK, font=small,
                 anchor="lm")
    return out


# ── the request ─────────────────────────────────────────────────────────────

def _instants(asked, source, field):
    """[(seconds, title)] of the instants that are asked for."""
    times = source.times
    if asked is None or times is None:
        return None
    out = []
    for one in asked if isinstance(asked, (list, tuple)) else [asked]:
        if one in ("start", "end"):
            t = float(times[0 if one == "start" else -1])
            out.append((t, f"t = {t:.4g} s, the {one}"))
        elif one == "peak":
            tops = [float(source.values(field, t).max()) for t in times]
            t = float(times[int(np.argmax(tops))])
            out.append((t, f"t = {t:.4g} s, the hottest"))
        else:
            try:
                t = float(one)
            except (TypeError, ValueError):
                raise FieldError("`at` is seconds, \"start\", \"peak\" or \"end\", or a list of them") from None
            if not times[0] - 1e-9 <= t <= times[-1] + 1e-9:
                raise FieldError(f"`at` {t:g} s is outside what was solved, {times[0]:g} to {times[-1]:g} s")
            out.append((t, title_at(times, t)))
    return out


def title_at(times, t):
    near = float(np.abs(times - t).min())
    if near < 1e-6 * max(times[-1], 1e-9) + 1e-9:
        return f"t = {t:.4g} s"
    i = int(np.searchsorted(times, t))
    return f"t = {t:.4g} s, between the kept {times[i - 1]:.4g} and {times[i]:.4g} s"


def where_most(patches):
    """(the largest, its place, the smallest, its place) on what is drawn."""
    points = np.concatenate([p.get("built", p["points"]) for p in patches])
    v = np.concatenate([p["values"]["v"] for p in patches])
    ok = np.zeros(len(v), bool)
    base = 0
    for p in patches:
        ok[p["tris"].ravel() + base] = True
        base += len(p["points"])
    ok &= np.isfinite(v)
    if not ok.any():
        return None
    points, v = points[ok], v[ok]
    i, j = int(v.argmax()), int(v.argmin())
    return float(v[i]), points[i], float(v[j]), points[j]


def _place(p):
    return "[" + ", ".join(f"{x + 0.0:.4g}" for x in p) + "]"


def one_scale(view, sets, options):
    """One scale over every patch of *sets*, with what it cuts off noted on it."""
    samples = [p["values"]["v"][np.unique(p["tris"])] for s in sets for p in s if len(p["tris"])]
    try:
        scale = fs.scale_for(view.field, samples, options.get("range"))
    except (TypeError, ValueError):
        raise FieldError("`range` is [lowest, highest], the second larger") from None
    said = fs.clipped(scale, samples)
    scale.over, scale.under = "is pink" in said, "is black" in said
    return scale, said


def heading(view, scale, source):
    head = scale.words[0].upper() + scale.words[1:] + (f", {scale.unit}" if scale.unit else "")
    if view.field == "shape" and source.shapes:
        v = source.shapes[view.mode - 1]
        head = f"Mode {view.mode}: " + (f"{v:.5g} Hz" if source.facts["kind"] == "modal" else f"load factor {v:.4g}")
    if view.section is not None:
        head += f", cut at {'xyz'[view.section['axis']]} = {view.section['at']:.4g} mm"
    return head


def size_words(view):
    if not view.enlarge or view.field == "shape":
        return "the size of the movement means nothing in a mode" if view.field == "shape" else ""
    return "movement at true size" if view.enlarge == 1 else f"movement drawn {view.enlarge:g} times larger than it is"


def _notes(sources):
    """(what is so of every one of them, {id: what is so of it alone})."""
    every = [s.notes() for s in sources]
    shared = [n for n in every[0] if all(n in e for e in every)]
    return shared, {s.id: [n for n in e if n not in shared] for s, e in zip(sources, every)}


def picture(options, folder, changed=lambda source: False, carrier=None):
    """One picture, or one sheet of them at one scale: {frames, says, ...}."""
    began = time.monotonic()
    ids = options["result"] if isinstance(options["result"], (list, tuple)) else [options["result"]]
    if len(ids) > MOST_PANELS:
        raise FieldError(f"at most {MOST_PANELS} results in one picture")
    sources = [field_source.open_(i) for i in ids]
    view = View(options, sources)
    jobs = []                                   # (source, instant, title, mode)
    notes, own = _notes(sources)
    old = [s.id for s in sources if changed(s)]
    for s in sources:
        was = ["not the design as it is now"] if len(old) < len(sources) and s.id in old else []
        name = ", ".join([s.id, *own[s.id], *was]) if len(sources) > 1 else ""
        for t, title in _instants(options.get("at"), s, view.field) or [(None, "")]:
            jobs.append((s, t, "   ".join(x for x in (name, title) if x), view.mode))
    if len(jobs) > MOST_PANELS:
        raise FieldError(f"that is {len(jobs)} pictures: at most {MOST_PANELS} in one sheet")
    size = options["size"]
    if view.flat:
        windows = [_window(view, s) for s in sources]
        window = np.min([w[0] for w in windows], axis=0), np.max([w[1] for w in windows], axis=0)
        sets = [[_shown(s.cut(view.field, view.section["axis"], view.section["at"], bodies=view.bodies, t=t,
                              mode=view.mode), view, window)] for s, t, _, _ in jobs]
        scale, cut_off = one_scale(view, sets, options)
        size = flat_size(size, [window])
        panels = [flat(view, s, scale, size, t, window) for s, t, _, _ in jobs]
    else:
        carried = [carrier(s, t) if carrier and t is not None and view.section is None else (None, [])
                   for s, t, _, _ in jobs]
        sets = [parts(view, s, t, 1.0, carry) for (s, t, _, _), (carry, _) in zip(jobs, carried)]
        scale, cut_off = one_scale(view, sets, options)
        camera = camera_for([p["points"][np.unique(p["tris"])] for s in sets for p in s]
                            + [m[0] for _, extra in carried for m, _ in extra], options, size)
        panels = [draw(s, camera, scale, bool(options.get("mesh")), extra) for s, (_, extra) in zip(sets, carried)]
    warn = list(dict.fromkeys(w for s in sources for w in s.words()))
    if len(old) == len(sources):                # some of several: each says so over its own panel
        warn.append("NOT THE DESIGN AS IT IS NOW")
    foot = [x for x in ("; ".join([*notes, *filter(None, [
        size_words(view)])]), (("scale as asked; " if scale.stated else "") + cut_off).strip("; ")) if x]
    out = finish(panels, [j[2] for j in jobs], scale, heading(view, scale, sources[0]), warn, foot)
    path = os.path.join(folder, "0000.png")
    out.save(path, "PNG", compress_level=6)
    says = []
    for (s, t, title, _), patches in zip(jobs, sets):
        got = where_most(patches)
        if got:
            says.append(f"{title or s.id}: {scale.words} {got[2]:.5g} at {_place(got[3])} to {got[0]:.5g} "
                        f"{scale.unit} at {_place(got[1])} mm{' as built' if view.enlarge else ''}, on what is drawn")
    says.append(f"scale {scale.low:.4g} to {scale.high:.4g} {scale.unit}" + (f"; {cut_off}" if cut_off else "")
                + ("; one scale for all of them" if len(jobs) > 1 else ""))
    says += [w for w in foot[:1] if w]
    says += [f"{w}" for w in warn]
    if old:
        says.append(f"{', '.join(old)}: the design has changed since, so it is drawn as it was when it was solved")
    rest = [f for f in sources[0].fields if f != view.field]
    if rest:
        says.append("it also has " + ", ".join(rest))
    return {"frames": [path], "order": [0], "fps": 1, "size": list(out.size), "says": says, "still": True,
            "seconds": round(time.monotonic() - began, 2), "bodies": None, "tag": view.field,
            "scale": [scale.low, scale.high]}


def _shown(cut, view, window):
    """Only what is inside the window counts for the scale."""
    low, high = window
    b, c = (x for x in range(3) if x != view.section["axis"])
    if len(cut["tris"]):
        m = cut["points"][cut["tris"]].mean(axis=1)[:, [b, c]]
        cut["tris"] = cut["tris"][((m >= low) & (m <= high)).all(axis=1)]
    return cut


def kept_words():
    """What is kept, for a request that named nothing or something that is gone."""
    rows = field_store.rows()
    lost = f". The last one could not be kept ({field_store.fault})" if field_store.fault else ""
    if not rows:
        return lost[2:] if lost else "nothing solved is kept yet: `simulate` stress, thermal, modal, buckling, flow, motion or coupled first"
    return (f"{len(rows)} results are kept ({sum(r[2] for r in rows) / 1e6:.0f} MB; past "
            f"{field_store.KEEP_BYTES / 1e9:g} GB the longest unused go): " + ", ".join(r[1] for r in rows[:12]) + lost)


# ── moving pictures ─────────────────────────────────────────────────────────

#: seconds a result that has its own time is shown for, when nobody says
USUAL_S = 6.0


def expand(options):
    """`field` "run.speed" of a `coupled` result: every state that run was solved in, in order.
    [(id, title)], or None."""
    given, name = options["result"], str(options.get("field") or "")
    if isinstance(given, (list, tuple)) or "." not in name or not str(given).startswith("coupled-"):
        return None
    run, field = name.rsplit(".", 1)
    facts = field_store.load(given).facts
    rows = (facts.get("runs") or {}).get(run)
    if rows is None:
        raise FieldError(f"{given} has no run {run!r} with fields; it has "
                         f"{', '.join(facts.get('runs') or {}) or 'none'}")
    options["field"] = field
    if rows.get("at"):
        return [(r["result"], f"t = {r['t_s']:.4g} s, {r['why']}") for r in sorted(rows["at"], key=lambda r: r["t_s"])]
    solved = sorted(rows["solved"], key=lambda r: list(r["inputs"].values()))
    return [(r["result"], ", ".join(f"{k} = {v:.4g}" for k, v in r["inputs"].items())) for r in solved]


def video(options, folder, fps, carrier=None, changed=lambda source: False):
    """A result moving, every frame on one scale: {frames, order, fps, moments, says}. *moments*
    are the frames the agent is shown: those that matter, or the instants it named.

    What moves: time, where the result has it; else the states of a list of results, one after
    another; else the bodies' own movement, out and back; else the camera, once round."""
    began = time.monotonic()
    listed = expand(options) or [(i, i) for i in options["result"]] if isinstance(
        options["result"], (list, tuple)) or expand(dict(options)) else None
    ids = [i for i, _ in listed] if listed else [options["result"]]
    if len(ids) > 200:
        raise FieldError("at most 200 states in one video")
    opened = {i: field_source.open_(i) for i in dict.fromkeys(ids)}
    sources = [opened[i] for i in ids]
    view, first, size = View(options, sources), sources[0], options["size"]
    said, seconds = [], options.get("seconds")
    states = []                                 # (source, t, share, azimuth, title)
    moments, order = [], None
    if listed:
        states = [(s, None, 1.0, None, title) for s, (_, title) in zip(sources, listed)]
        hold = max(1, int(round(fps * (seconds or min(20.0, max(3.0, 0.8 * len(states)))) / len(states))))
        order = [i for i in range(len(states)) for _ in range(hold)]
        said.append(f"{len(states)} solved states, each held still: nothing is made up between them")
        moments = _spread(len(states))
    elif first.times is not None and len(first.times) > 1 and view.field == "temperature":
        asked = _instants(options.get("at"), first, view.field)
        t0, t1 = float(first.times[0]), float(first.times[-1])
        n = max(8, int(round(fps * (seconds or USUAL_S))))
        spots = np.linspace(t0, t1, n)
        pace = (t1 - t0) / (n / fps)
        speed = f"{pace:.3g} times faster than real" if pace > 1.05 else \
            f"{1 / pace:.3g} times slower than real" if pace < 0.95 else "in real time"
        marks = [(t, w) for t, w in asked] if asked else _moments_of(first, view)
        # the instants that matter are drawn as they are, not as the nearest frame
        every = np.union1d(spots, [t for t, _ in marks])
        states = [(first, float(t), 1.0, None, title_at(first.times, t).split(",")[0]) for t in every]
        order = [int(np.argmin(np.abs(every - t))) for t in spots]
        moments = [int(np.argmin(np.abs(every - t))) for t, _ in marks]
        for i, (_, words) in zip(moments, marks):
            states[i] = (*states[i][:4], words)
        said.append(f"{t0:g} to {t1:g} s, {speed}; {len(first.times)} instants were kept, and a frame between two "
                    f"of them is drawn straight between them")
    elif view.enlarge and view.field in ("displacement", "shape", "von_mises") and first.move(view.mode) is not None:
        n = max(8, int(round(fps * (seconds or 3.0) / 2)))
        if view.field == "shape":
            shares = np.sin(np.linspace(0, 2 * np.pi, 2 * n, endpoint=False))
            order = list(range(2 * n)) * 2
        else:
            shares = np.linspace(0, 1, n)
            order = list(range(n)) + [n - 1] * (n // 2) + list(range(n - 1, -1, -1))
        states = [(first, None, float(f), None, "" if view.field == "shape" else f"{100 * f:.0f} % of the load")
                  for f in shares]
        moments = [n // 2, 3 * n // 2] if view.field == "shape" else [0, n // 2, n - 1]
        said.append("the colours stay those of the full movement" if view.field == "shape" else
                    "the load comes on evenly, and stress and movement with it (a linear solve)")
    else:
        n = max(8, int(round(fps * (seconds or 6.0))))
        start = angles(options)[0]
        states = [(first, None, 1.0, start + 360.0 * i / n, "") for i in range(n)]
        order, moments = list(range(n)), [0, n // 4, n // 2, 3 * n // 4]
        said.append("the camera goes once round it: this result has no time of its own")
        if view.flat:
            raise FieldError("a steady result cut flat does not move: ask for the picture, or give a `view`")
    inner = (int(size[0] / 1.13) // 2 * 2, int((size[1] - 0) / 1.21) // 2 * 2)
    window = None
    if view.flat:                               # one frame of reference for all, whatever moves in it
        ends = [_window(view, s) for s in opened.values()]
        window = np.min([e[0] for e in ends], axis=0), np.max([e[1] for e in ends], axis=0)
        inner = flat_size(inner, [window])
    sets, extras = [], []
    linear = view.field in ("displacement", "von_mises")
    fixed = {}
    for s, t, share, _, _ in states:
        key = (s.id, t, share)
        if key not in fixed:
            carry, extra = carrier(s, t) if carrier and t is not None and view.section is None else (None, [])
            if view.flat:
                patches = [_shown(s.cut(view.field, view.section["axis"], view.section["at"], bodies=view.bodies,
                                        t=t, mode=view.mode), view, window)]
            else:
                patches = parts(view, s, t, share, carry)
                if linear and share != 1.0:
                    for p in patches:
                        p["values"] = {"v": p["values"]["v"] * share}
            fixed[key] = (patches, extra)
        sets.append(fixed[key][0])
        extras.append(fixed[key][1])
    scale, cut_off = one_scale(view, list({id(s): s for s in sets}.values()), options)
    warn = list(dict.fromkeys(w for s in sources for w in s.words()))
    if any(changed(s) for s in opened.values()):
        warn.append("NOT THE DESIGN AS IT IS NOW")
    notes, own = _notes(list(opened.values()))
    foot = ["; ".join(filter(None, [*notes, size_words(view)])),
            f"one scale throughout{'; ' + cut_off if cut_off else ''}"]
    camera = None
    if not view.flat:
        clouds = [p["points"][np.unique(p["tris"])][::max(1, len(sets) // 8)] for s in sets for p in s if len(p["tris"])]
        clouds += [m[0] for extra in extras[::max(1, len(extras) // 6)] for m, _ in extra]
        camera = camera_for(clouds, options, inner)
        if states[0][3] is not None:
            cloud = np.concatenate(clouds)
            low, high = cloud.min(axis=0), cloud.max(axis=0)
            r = float(np.hypot(*(cloud - (low + high) / 2)[:, :2].T).max())
            a = np.linspace(0, 2 * np.pi, 24, endpoint=False)
            ring = np.concatenate([np.stack([(low + high)[0] / 2 + r * np.cos(a), (low + high)[1] / 2 + r * np.sin(a),
                                             np.full(24, z)], axis=1) for z in (low[2], high[2])])
    paths = []
    for i, (s, t, _, azimuth, title) in enumerate(states):
        if view.flat:
            inside = flat(view, s, scale, inner, t, window)
        else:
            cam = camera if azimuth is None else photo.frame(
                ring, azimuth, angles(options)[1], size=inner, fill=0.74)
            inside = draw(sets[i], cam, scale, bool(options.get("mesh")), extras[i])
        told = [w for w in own[s.id] if not (w.startswith("posed") and "pose." in title)] if len(opened) > 1 else []
        out = finish([inside], [", ".join(filter(None, [title, *told])) or " "], scale, heading(view, scale, s), warn, foot)
        out = out.resize((size[0] // 2 * 2, size[1] // 2 * 2), Image.LANCZOS) if not view.flat and abs(
            out.size[0] - size[0]) + abs(out.size[1] - size[1]) > 40 else _even(out)
        paths.append(os.path.join(folder, f"{i:04d}.png"))
        out.save(paths[-1], "PNG", compress_level=1)
    wide = Image.open(paths[0]).size
    says = [*said, f"scale {scale.low:.4g} to {scale.high:.4g} {scale.unit}, one for every frame"
            + (f"; {cut_off}" if cut_off else ""), *filter(None, [size_words(view)]), *warn]
    return {"frames": paths, "order": order, "fps": fps, "size": list(wide), "says": says, "still": False,
            "moments": list(dict.fromkeys(moments))[:MOST_PANELS], "seconds": round(time.monotonic() - began, 2),
            "bodies": None, "tag": view.field, "scale": [scale.low, scale.high],
            "titles": [s[4] for s in states]}


def _even(picture):
    w, h = (v // 2 * 2 for v in picture.size)
    return picture.crop((0, 0, w, h))


def _spread(n, most=6):
    return sorted({int(round(v)) for v in np.linspace(0, n - 1, min(n, most))})


def _moments_of(source, view):
    """[(seconds, why)] worth a look: the start, the hottest, where a limit was passed, the end."""
    rows = _instants(["start", "peak", "end"], source, view.field)
    for one in source.facts.get("limits") or []:
        t = one.get("passed_at_s")
        if t is not None and source.times[0] <= t <= source.times[-1]:
            bound = one["max"] if one.get("max") is not None else one.get("min")
            rows.append((float(t), f"t = {t:.4g} s, {one['of']} passes {bound:g}"))
    got = {}
    for t, words in rows:
        got.setdefault(round(t, 9), (t, words))
    return [got[k] for k in sorted(got)]
