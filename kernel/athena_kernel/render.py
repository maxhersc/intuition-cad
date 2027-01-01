"""The review images: iso, front, right and top, drawn from the mesh.

A headless FreeCAD has no viewport to capture, and Intuition CAD draws the part
itself anyway. This is a small orthographic z-buffer rasteriser over the
triangles `mesh.py` produces, with the solid's real edges drawn on top. It draws
every picture `render` returns over MCP (and the reviewers' contact sheet it
was first written for).

Needs numpy and Pillow, both in the kernel's bundle. Without either it
returns False and the pipeline reviews from the state alone, which it already
knows how to do.
"""
import io
import math
import os
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import mesh, model, opcache, raster_native

try:
    import numpy as np
    from PIL import Image
except Exception:                        # pragma: no cover - bundle has both
    np = None
    Image = None

BACKGROUND = (246, 247, 249)
EDGE = (38, 44, 54)


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def basis(toward):
    """(right, up, toward) for a camera that sits along *toward* from the
    part, looking back at it: Z is up on the picture unless the camera looks
    straight along Z, where +Y is."""
    t = _unit(toward)
    hint = (0.0, 0.0, 1.0) if abs(t[2]) < 0.999 else (0.0, 1.0, 0.0)
    d = sum(a * b for a, b in zip(hint, t))
    up = _unit(tuple(a - d * b for a, b in zip(hint, t)))
    return _cross(up, t), up, t


#: Where each named camera sits, seen from the part. Front looks along +Y
#: (the camera on -Y), right along -X, top straight down, iso from the upper
#: front right; the others are the same pictures from the other sides.
DIRECTIONS = {
    "front": (0, -1, 0), "back": (0, 1, 0), "right": (1, 0, 0), "left": (-1, 0, 0),
    "top": (0, 0, 1), "bottom": (0, 0, -1),
    "iso": (1, -1, 1), "iso_front_left": (-1, -1, 1), "iso_back_right": (1, 1, 1),
    "iso_back_left": (-1, 1, 1), "iso_below": (1, -1, -1),
}

#: right, up, toward-the-camera, per named view.
VIEWS = {name: basis(d) for name, d in DIRECTIONS.items()}

#: The colour a section's cut faces are drawn in: no material's colour, so
#: what the plane cut through reads at once.
CUT = (222, 96, 72)


def _raster_reference(tri, shade, zbuf, img, colour):
    """Fill one screen-space triangle with a depth test. *shade* is one
    brightness per corner, blended across the triangle."""
    (x0, y0, d0), (x1, y1, d1), (x2, y2, d2) = tri
    h, w = zbuf.shape
    lo_x, hi_x = max(int(min(x0, x1, x2)), 0), min(int(max(x0, x1, x2)) + 1, w - 1)
    lo_y, hi_y = max(int(min(y0, y1, y2)), 0), min(int(max(y0, y1, y2)) + 1, h - 1)
    if lo_x > hi_x or lo_y > hi_y:
        return
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(area) < 1e-9:
        return
    xs = np.arange(lo_x, hi_x + 1) + 0.5
    ys = np.arange(lo_y, hi_y + 1) + 0.5
    gx, gy = np.meshgrid(xs, ys)
    w0 = ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / area
    w1 = ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / area
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
    if not inside.any():
        return
    depth = w0 * d0 + w1 * d1 + w2 * d2
    window = zbuf[lo_y:hi_y + 1, lo_x:hi_x + 1]
    win = inside & (depth > window)
    if not win.any():
        return
    window[win] = depth[win]
    light = (w0 * shade[0] + w1 * shade[1] + w2 * shade[2])[win]
    img[lo_y:hi_y + 1, lo_x:hi_x + 1][win] = (
        light[:, None] * np.array(colour, dtype=float)).clip(0, 255)


def _draw_reference(bodies, basis, size, supersample, colours, marks=None):
    """The picture as pixels. *marks* ([(text, (x, y, z))]) are returned as
    screen points beside it when given: `(img, [(text, (sx, sy))])`."""
    right, up, toward = (np.array(v, dtype=float) for v in basis)
    width, height = size[0] * supersample, size[1] * supersample
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:] = BACKGROUND
    zbuf = np.full((height, width), -np.inf)

    clouds = [np.array(b[0], dtype=float).reshape(-1, 3) for b in bodies if b[0]]
    if not clouds:
        return (img, []) if marks is not None else img
    pts = np.vstack(clouds)
    u, v = pts @ right, pts @ up
    span = max(u.max() - u.min(), 1e-6), max(v.max() - v.min(), 1e-6)
    margin = 0.12
    scale = min(width * (1 - 2 * margin) / span[0],
                height * (1 - 2 * margin) / span[1])
    cu, cv = (u.max() + u.min()) / 2.0, (v.max() + v.min()) / 2.0

    def project(points):
        sx = (points @ right - cu) * scale + width / 2.0
        sy = height / 2.0 - (points @ up - cv) * scale
        return np.stack([sx, sy, points @ toward], axis=1)

    light = toward * 0.80 + up * 0.50 - right * 0.33
    light /= np.linalg.norm(light)
    depth_span = float((pts @ toward).max() - (pts @ toward).min()) or 1.0
    bias = 0.004 * max(depth_span, span[0] / 1.0, span[1] / 1.0)

    for index, (vertices, normals, triangles, _lines) in enumerate(bodies):
        if not vertices or not triangles:
            continue
        world = np.array(vertices, dtype=float).reshape(-1, 3)
        screen = project(world)
        tris = np.array(triangles, dtype=int).reshape(-1, 3)
        # Two-sided: the inside of a cup is lit like its outside.
        shades = 0.34 + 0.66 * np.abs(
            np.array(normals, dtype=float).reshape(-1, 3) @ light)
        colour = colours[index]
        for tri in tris:
            _raster_reference(screen[tri], shades[tri], zbuf, img, colour)

    # The outline of the whole part against the background. A revolved side
    # has no edge where it turns away from the eye, so without this a cylinder
    # has no drawn silhouette at all.
    solid = np.isfinite(zbuf)
    rim = solid.copy()
    for shift in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        rim &= np.roll(solid, shift, axis=(0, 1))
    outline = solid & ~rim
    for _ in range(max(0, supersample - 1)):
        grown = outline.copy()
        for shift in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            grown |= np.roll(outline, shift, axis=(0, 1))
        outline = grown & solid
    img[outline] = EDGE

    # The solid's own edges, hidden where something is in front of them.
    reach = range(-(supersample // 2), supersample // 2 + 1)
    for _vertices, _normals, _triangles, lines in bodies:
        for line in lines:
            path = project(np.array(line, dtype=float).reshape(-1, 3))
            for a, b in zip(path[:-1], path[1:]):
                steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 2
                t = np.linspace(0.0, 1.0, steps)[:, None]
                samples = a + (b - a) * t
                px = samples[:, 0].astype(int)
                py = samples[:, 1].astype(int)
                ok = (px >= 0) & (px < width) & (py >= 0) & (py < height)
                px, py, depth = px[ok], py[ok], samples[ok, 2]
                visible = depth >= zbuf[py, px] - bias
                px, py = px[visible], py[visible]
                for dx in reach:
                    for dy in reach:
                        qx = np.clip(px + dx, 0, width - 1)
                        qy = np.clip(py + dy, 0, height - 1)
                        img[qy, qx] = EDGE
    if marks is None:
        return img
    placed = []
    for text, point in marks:
        s = project(np.array([point], dtype=float))[0]
        placed.append((text, (float(s[0]), float(s[1]))))
    return img, placed


#: Pixels handled at once: small enough that every temporary stays in the
#: processor's cache, which is most of the speed (2,000,000 was ten times
#: slower for the same arithmetic).
CHUNK = 65536

#: How near the silhouette the picture is cropped to while it is drawn, in
#: pixels of the finished picture: past the reach of the Lanczos filter and of
#: the thickest line, so cropping changes no pixel.
PAD = 8


class _Scene:
    """What is drawn, as arrays, once for all the views of a picture: every
    vertex, its normal, the triangles with their body's colour, whether each
    triangle's back can be left out, and the edge lines as segments."""

    def __init__(self, parts, colours):
        parts = [(p, c) for p, c in zip(parts, colours) if len(p[0])]
        self.empty = not parts
        if self.empty:
            return
        base = np.cumsum([0] + [len(p[0]) for p, _c in parts])
        self.points = np.concatenate([p[0] for p, _c in parts])
        self.normals = np.concatenate([p[1] for p, _c in parts])
        self.triangles = np.concatenate([p[2] + b for (p, _c), b in zip(parts, base)])
        count = [len(p[2]) for p, _c in parts]
        self.colour = np.repeat(np.array([c for _p, c in parts], dtype=float), count, axis=0)
        self.closed = np.repeat(np.array([p[5] for p, _c in parts], dtype=bool), count)
        self.starts = np.concatenate([p[3] for p, _c in parts])
        self.ends = np.concatenate([p[4] for p, _c in parts])


def _arrays(body):
    """One body's mesh (`mesh.shape_mesh`'s lists) as the arrays `_Scene`
    joins: points, normals, triangles, the edge segments' starts and ends, and
    whether the mesh is closed (`_is_closed`)."""
    vertices, normals, triangles, lines = body
    points = np.array(vertices, dtype=float).reshape(-1, 3)
    tris = np.array(triangles, dtype=np.int64).reshape(-1, 3)
    starts = [p for line in lines for p in line[:-1]]
    ends = [p for line in lines for p in line[1:]]
    return (points, np.array(normals, dtype=float).reshape(-1, 3), tris,
            np.array(starts, dtype=float).reshape(-1, 3),
            np.array(ends, dtype=float).reshape(-1, 3),
            _is_closed(points, tris))


def _is_closed(points, tris):
    """Whether these triangles are closed surfaces that all face outward, so
    that one facing away from the camera is always behind one facing it and
    need not be drawn. Proved, not assumed: every directed edge is walked as
    often one way as the other, and every connected piece encloses a positive
    volume. False (an open shell, a face meshed on its own, a hollow inside)
    only costs time: both sides are drawn."""
    if not 4 <= len(tris) <= MAX_FINE_TRIANGLES:     # proving it would cost more
        return False
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
    except Exception:
        return False
    _, weld = np.unique(np.round(points / 1e-5).astype(np.int64), axis=0,
                        return_inverse=True)
    t = weld.ravel()[tris]
    a, b = t.ravel(), np.roll(t, -1, axis=1).ravel()
    real = a != b
    a, b = a[real], b[real]
    n = int(t.max()) + 1
    if not np.array_equal(np.sort(a * n + b), np.sort(b * n + a)):
        return False
    pieces, piece = connected_components(
        coo_matrix((np.ones(len(a), dtype=np.int8), (a, b)), shape=(n, n)), directed=False)
    corner = (points - points.mean(axis=0))[tris]
    volume = np.einsum("ij,ij->i", corner[:, 0], np.cross(corner[:, 1], corner[:, 2]))
    return bool((np.bincount(piece[t[:, 0]], volume, minlength=pieces) > 0).all())


def _visible(screen, scene, shape, depth_range):
    """The nearest triangle at every pixel of a *shape* (height, width) canvas.

    Returns `(buffer, bits, scale)`: a pixel of *buffer* is 0 where nothing is
    drawn, else `depth << bits | tag`, `depth` the integer
    `(d - depth_range[0]) * scale + 2 ** (60 - bits)` and `tag` the triangle
    counted from the end, so the largest value is the nearest triangle and, at
    equal depth, the EARLIER one: `_draw_reference`'s rule. One maximum per
    pixel then settles the picture in any order.

    Only pixels inside a triangle are ever made: each row of each triangle is
    one run between the two sides that cross it."""
    height, width = shape
    tris = scene.triangles
    total = len(tris)
    bits = total.bit_length()
    scale = float(1 << (60 - bits)) / max(depth_range[1] - depth_range[0], 1e-9)
    buffer = raster_native.visible(screen, tris, scene.closed, shape, depth_range)
    if buffer is not None:                       # the same pixels, in Rust
        return buffer, bits, scale
    corner = screen[tris]
    x, y, d = (corner[:, :, i] for i in range(3))
    x0, x1, x2 = x.T
    y0, y1, y2 = y.T
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    # a pixel row or column whose middle is inside the triangle's box
    lo_x = np.maximum(np.trunc(x.min(axis=1)).astype(np.int64), 0)
    hi_x = np.minimum(np.trunc(x.max(axis=1)).astype(np.int64) + 1, width - 1)
    lo_y = np.maximum(np.ceil(y.min(axis=1) - 0.501).astype(np.int64), 0)
    hi_y = np.minimum(np.floor(y.max(axis=1) - 0.499).astype(np.int64), height - 1)
    # y runs down the picture, so a triangle facing the camera has area < 0
    live = np.nonzero((np.abs(area) >= 1e-9) & (lo_x <= hi_x) & (lo_y <= hi_y)
                      & ((area < 0) | ~scene.closed))[0]
    # each corner's weight at (gx, gy) is wx * gx + wy * gy + wk
    inv = 1.0 / area[live]
    x0, x1, x2, y0, y1, y2 = (v[live] for v in (x0, x1, x2, y0, y1, y2))
    wx = np.stack([y1 - y2, y2 - y0, y0 - y1]) * inv
    wy = np.stack([x2 - x1, x0 - x2, x1 - x0]) * inv
    wk = np.stack([x1 * y2 - x2 * y1, x2 * y0 - x0 * y2, x0 * y1 - x1 * y0]) * inv
    deep = (d[live].T - depth_range[0]) * scale + float(1 << (60 - bits))
    planes = tuple((deep * w).sum(axis=0) for w in (wx, wy, wk))

    # one run of pixels per row of each triangle
    rows = (hi_y - lo_y + 1)[live]
    own = np.repeat(np.arange(len(live)), rows)
    row = np.arange(len(own)) - np.repeat(np.cumsum(rows) - rows - lo_y[live], rows)
    middle = row + 0.5
    first = lo_x[live][own].astype(float)
    last = hi_x[live][own].astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        for i in range(3):
            slope = wx[i][own]
            need = -1e-6 - (wy[i][own] * middle + wk[i][own])
            cross = need / slope - 0.5
            np.maximum(first, np.ceil(cross), out=first, where=slope > 0)
            np.minimum(last, np.floor(cross), out=last, where=slope < 0)
            last[(slope == 0) & (need > 0)] = -1.0
    kept = np.nonzero(first <= last)[0]
    own, row = own[kept], row[kept]
    first = first[kept].astype(np.int64)
    length = last[kept].astype(np.int64) - first + 1
    at = row * width + first
    per_x = planes[0][own]
    deep = per_x * (first + 0.5) + planes[1][own] * (row + 0.5) + planes[2][own]
    tag = total - live[own]
    ends = np.concatenate([[0], np.cumsum(length)])

    buffer = np.zeros(height * width, dtype=np.int64)
    i, stop = 0, len(length)
    while i < stop:
        j = min(stop, max(i + 1, int(np.searchsorted(ends, ends[i] + CHUNK, side="right")) - 1))
        n = length[i:j]
        before = ends[i:j] - ends[i]
        step = np.arange(int(ends[j] - ends[i]))
        pixel = np.repeat(at[i:j] - before, n)
        pixel += step
        z = np.repeat(per_x[i:j], n)
        z *= step
        z += np.repeat(deep[i:j] - per_x[i:j] * before, n)
        value = z.astype(np.int64)
        value <<= bits
        value |= np.repeat(tag[i:j], n)
        np.maximum.at(buffer, pixel, value)
        i = j
    return buffer, bits, scale


def _line_pixels(scene, project, shape, buffer, bits, scale, depth_low, bias):
    """The pixels of the solids' own edges, hidden where something is in front
    of them: the samples `_draw_reference` walks segment by segment."""
    height, width = shape
    mask = np.zeros(height * width, dtype=bool)
    if not len(scene.starts):
        return mask
    a, b = project(scene.starts), project(scene.ends)
    along = b - a
    steps = np.trunc(np.abs(along[:, :2]).max(axis=1)).astype(np.int64) + 2
    ends = np.concatenate([[0], np.cumsum(steps)])
    offset = float(1 << (60 - bits))
    i, stop = 0, len(a)
    while i < stop:
        j = min(stop, max(i + 1, int(np.searchsorted(ends, ends[i] + CHUNK, side="right")) - 1))
        n = steps[i:j]
        k = np.arange(int(ends[j] - ends[i])) - np.repeat(ends[i:j] - ends[i], n)
        # numpy's own `linspace(0, 1, n)`: k * (1 / (n - 1)), the end exactly 1
        t = k * np.repeat(1.0 / (n - 1), n)
        t[ends[i + 1:j + 1] - ends[i] - 1] = 1.0
        px, py, depth = (np.repeat(a[i:j, c], n) + np.repeat(along[i:j, c], n) * t
                         for c in range(3))
        px, py = px.astype(np.int64), py.astype(np.int64)
        i = j
        inside = (px >= 0) & (px < width) & (py >= 0) & (py < height)
        if not inside.all():
            px, py, depth = px[inside], py[inside], depth[inside]
        pixel = py * width + px
        deep = (depth + bias - depth_low) * scale + offset
        mask[pixel[deep >= (buffer[pixel] >> bits)]] = True
    return mask


def _spread(mask, square):
    """*mask* grown by one pixel each way; *square* takes the corners too."""
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    side = out.copy() if square else mask
    out[:, 1:] |= side[:, :-1]
    out[:, :-1] |= side[:, 1:]
    return out


def _outline(solid, supersample):
    """The outline of the whole part against the background. A revolved side
    has no edge where it turns away from the eye, so without this a cylinder
    has no drawn silhouette at all."""
    outline = _spread(~solid, False) & solid
    for _ in range(max(0, supersample - 1)):
        outline = _spread(outline, False) & solid
    return outline


def _packed(colour):
    """One colour (or three channel arrays) as the bytes R, G, B, 255."""
    r, g, b = colour
    return (r | (g << 8) | (b << 16) | (255 << 24)) if sys.byteorder == "little" \
        else ((r << 24) | (g << 16) | (b << 8) | 255)


def _draw(scene, basis, size, supersample, marks=None):
    """The finished picture of a `_Scene` at *size*, and *marks*
    ([(text, (x, y, z))]) as points of the supersampled canvas. The
    pixels of `_draw_reference` scaled down, but for a canvas pixel whose
    middle lies exactly on an edge (the tolerance and its reason are in
    `tests/test_kernel_render_speed.py`)."""
    picture = Image.new("RGB", size, BACKGROUND)
    if scene.empty:
        return picture, []
    right, up, toward = (np.array(v, dtype=float) for v in basis)
    width, height = size[0] * supersample, size[1] * supersample
    pts = scene.points
    u, v, d = pts @ right, pts @ up, pts @ toward
    span = max(u.max() - u.min(), 1e-6), max(v.max() - v.min(), 1e-6)
    margin = 0.12
    scale = min(width * (1 - 2 * margin) / span[0],
                height * (1 - 2 * margin) / span[1])
    cu, cv = (u.max() + u.min()) / 2.0, (v.max() + v.min()) / 2.0

    # only the part's own rectangle of the canvas is drawn, in whole pixels of
    # the finished picture
    half = span[0] * scale / 2 / supersample, span[1] * scale / 2 / supersample
    left, top, stop_x, stop_y = (
        max(0, int(size[0] / 2 - half[0]) - PAD), max(0, int(size[1] / 2 - half[1]) - PAD),
        min(size[0], int(size[0] / 2 + half[0]) + 1 + PAD),
        min(size[1], int(size[1] / 2 + half[1]) + 1 + PAD))
    shape = (stop_y - top) * supersample, (stop_x - left) * supersample
    shift_x, shift_y = left * supersample, top * supersample

    def place(across, upward, deep):
        return np.stack([(across - cu) * scale + width / 2.0 - shift_x,
                         height / 2.0 - (upward - cv) * scale - shift_y, deep], axis=1)

    def project(points):
        return place(points @ right, points @ up, points @ toward)

    light = toward * 0.80 + up * 0.50 - right * 0.33
    light /= np.linalg.norm(light)
    low, high = float(d.min()), float(d.max())
    bias = 0.004 * max((high - low) or 1.0, span[0], span[1])

    screen = place(u, v, d)
    buffer, bits, unit = _visible(screen, scene, shape, (low, high))
    ink = _line_pixels(scene, project, shape, buffer, bits, unit, low, bias).reshape(shape)
    for _ in range(supersample // 2):
        ink = _spread(ink, True)
    solid = buffer != 0
    ink |= _outline(solid.reshape(shape), supersample)
    canvas = np.full(shape[0] * shape[1], _packed(BACKGROUND), dtype=np.uint32)
    ink = ink.ravel()
    canvas[ink] = _packed(EDGE)
    _shade(screen, scene, light, buffer, bits, np.nonzero(solid & ~ink)[0], shape[1], canvas)

    drawn = Image.frombuffer("RGBX", (shape[1], shape[0]), canvas, "raw", "RGBX", 0, 1)
    if supersample > 1:
        drawn = drawn.resize((stop_x - left, stop_y - top), Image.LANCZOS)
    picture.paste(drawn.convert("RGB"), (left, top))
    placed = []
    for text, point in marks or []:
        s = project(np.array([point], dtype=float))[0]
        placed.append((text, (float(s[0]) + shift_x, float(s[1]) + shift_y)))
    return picture, placed


def _shade(screen, scene, light, buffer, bits, pixels, width, canvas):
    """Colour *pixels* by the triangle seen at each: its corners' brightness
    blended across it, times its body's colour."""
    total = len(scene.triangles)
    tag = (1 << bits) - 1
    # Two-sided: the inside of a cup is lit like its outside.
    shades = 0.34 + 0.66 * np.abs(scene.normals @ light)
    corner = screen[scene.triangles]
    (x0, x1, x2), (y0, y1, y2) = corner[:, :, 0].T, corner[:, :, 1].T
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    inv = np.divide(1.0, area, out=np.zeros_like(area), where=np.abs(area) >= 1e-9)
    s0, s1, s2 = shades[scene.triangles].T * inv
    per_x = s0 * (y1 - y2) + s1 * (y2 - y0) + s2 * (y0 - y1)
    per_y = s0 * (x2 - x1) + s1 * (x0 - x2) + s2 * (x1 - x0)
    base = (s0 * (x1 * y2 - x2 * y1) + s1 * (x2 * y0 - x0 * y2) + s2 * (x0 * y1 - x1 * y0)
            + 0.5 * (per_x + per_y))
    colour = scene.colour.T.copy()
    for i in range(0, len(pixels), CHUNK):
        at = pixels[i:i + CHUNK]
        t = total - (buffer[at] & tag)
        y, x = np.divmod(at, width)
        bright = per_x[t] * x
        bright += per_y[t] * y
        bright += base[t]
        canvas[at] = _packed([(bright * c[t]).clip(0, 255).astype(np.uint32) for c in colour])


AXES = {"x": 0, "y": 1, "z": 2}


def _section(section, boxes, first_view):
    """Normalise a section request against the boxes of what it cuts: {axis, at,
    keep}. *at* defaults to the middle of everything drawn; *keep* defaults to
    the side whose cut face looks at the first camera, so the cut is seen."""
    if not isinstance(section, dict):
        raise model.KernelError("`section` is {axis: x | y | z, at: mm, keep: + | -}")
    axis = str(section.get("axis", "")).strip().lower()
    if axis not in AXES:
        raise model.KernelError(f"a section's `axis` is x, y or z, not {axis!r}")
    i = AXES[axis]
    at = section.get("at")
    if at is None:
        at = (min(b[i] for b in boxes) + max(b[i + 3] for b in boxes)) / 2.0
    try:
        at = float(at)
    except (TypeError, ValueError):
        raise model.KernelError(f"a section's `at` is a number in mm, not {at!r}") from None
    keep = section.get("keep")
    if keep is None:
        # the kept material's cut face points +axis when '-' is kept
        keep = "-" if DIRECTIONS[first_view][i] > 0 else "+"
    keep = str(keep).strip()
    if keep not in ("+", "-"):
        raise model.KernelError("a section's `keep` is '+' (the material above `at`) "
                                "or '-' (below it)")
    return {"axis": axis, "at": round(at, 4), "keep": keep}


#: The bodies whose `opcache.shape_key` is known, by the kernel's own identity
#: of the stored solid (`isSame`) and its placement, so an unchanged body is
#: neither copied nor written out as text (0.11 s for a gearbox) to learn that
#: it is unchanged. The solid is held, so its identity cannot pass to another.
_KEYS: OrderedDict = OrderedDict()
MAX_KEYS = 512

#: Finished pictures, by everything that decides a pixel: the bodies' exact
#: shapes and colours, the view and the options. An unchanged view is a copy
#: of the file.
_PICTURES: OrderedDict = OrderedDict()
MAX_PICTURES = 64

#: Views drawn at once. numpy and Pillow work outside Python's lock, so views
#: beside each other really overlap.
THREADS = 4

#: Past this many triangles a picture is drawn without supersampling.
MAX_FINE_TRIANGLES = 400000


class _Body:
    """One body to draw: its exact shape's key, and the shape itself (a copy in
    world coordinates) only if something must be made from it."""

    def __init__(self, obj=None, shape=None):
        self._obj, self._shape = obj, shape
        self.key = self._known() if shape is None else opcache.shape_key(shape)

    @property
    def shape(self):
        if self._shape is None:
            self._shape = model.shape_of(self._obj)
        return self._shape

    def _known(self):
        if not opcache.enabled():
            return opcache.shape_key(self.shape)
        raw = self._obj.Shape
        at = tuple(self._obj.getGlobalPlacement().toMatrix().A)
        code = (raw.hashCode(), at)
        for held, key in _KEYS.get(code, ()):
            if held.isSame(raw) and held.Orientation == raw.Orientation:
                _KEYS.move_to_end(code)
                return key
        key = opcache.shape_key(self.shape)
        _KEYS.setdefault(code, []).append((raw, key))
        while len(_KEYS) > MAX_KEYS:
            _KEYS.popitem(last=False)
        return key

    def box(self):
        """`model.bbox`, remembered: the exact box is an optimisation over
        every face (0.4 s for a part of 149)."""
        def read():
            b = model.bbox(self.shape)
            return (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)
        return opcache.memo("draw_box", (self.key,), read)


def _meshed(body, deflection):
    """`mesh.shape_mesh` as `_arrays`, remembered by the exact shape and
    deflection: the next picture of a design, or of a body an edit did not
    touch, is not tessellated again. Read-only to every caller."""
    return opcache.memo("draw_mesh", (body.key, repr(deflection)),
                        lambda: _arrays(mesh.shape_mesh(body.shape, deflection)),
                        weight=lambda m: len(m[2]) // 40 + 1)


def _cut_meshes(shape, sec, deflection):
    """The part of *shape* on the kept side of the plane, as two meshes: its
    own faces (with every real edge) and the faces the plane cut, drawn in
    CUT: [(mesh, is it the cut)]. None when nothing of it is on that side."""
    import Part
    from FreeCAD import Vector
    i, at = AXES[sec["axis"]], sec["at"]
    big = 1.0e5
    lo = [-big, -big, -big]
    if sec["keep"] == "+":
        lo[i] = at
    else:
        lo[i] = at - big
    half = Part.makeBox(2 * big if i != 0 else big, 2 * big if i != 1 else big,
                        2 * big if i != 2 else big, Vector(*lo))
    try:
        kept = shape.common(half)
    except Exception:
        return None
    if not kept.Faces or abs(kept.Volume) < 1e-9:
        return None
    cut, own = [], []
    for face in kept.Faces:
        on_plane = False
        try:
            if face.Surface.__class__.__name__ == "Plane":
                n = face.normalAt(0, 0)
                c = face.CenterOfMass
                on_plane = abs(abs((n.x, n.y, n.z)[i]) - 1.0) < 1e-6 \
                    and abs((c.x, c.y, c.z)[i] - at) < 1e-4
        except Exception:
            on_plane = False
        (cut if on_plane else own).append(face)

    def surface(faces):
        if not faces:
            return [], [], []
        shown = Part.makeCompound(faces)
        return mesh.surface_mesh(shown, deflection, flat=mesh.flat_faces(shown))
    lines = mesh.edge_lines(kept, deflection, flat=mesh.flat_faces(kept))
    out = [((*surface(own), lines), False)]
    if cut:
        out.append(((*surface(cut), []), True))
    return out


def _cut_arrays(shape, sec, deflection):
    """`_cut_meshes` as `_arrays`. The two meshes close each other, so whether
    a back can be left out is asked of them together."""
    got = [(_arrays(body), is_cut) for body, is_cut in _cut_meshes(shape, sec, deflection) or []]
    if not got:
        return None
    bodies = [b for b, _cut in got]
    base = np.cumsum([0] + [len(b[0]) for b in bodies])
    closed = _is_closed(np.concatenate([b[0] for b in bodies]),
                        np.concatenate([b[2] + o for b, o in zip(bodies, base)]))
    return tuple((b[:5] + (closed,), is_cut) for b, is_cut in got)


def render_views(paths, size=(1280, 960), supersample=2, options=None):
    """Write one PNG per view in *paths* ({"iso": path, "front": path, ...};
    any name in `VIEWS`).

    *options* (all optional) change what is drawn, never the design:
      `bodies` [names] draws only those, `hide` [names] leaves those out;
      `pose` {joint: deg or mm} draws the machine in that pose, computed on
      copies (`mechanics.Scene`), each other joint at 0 as built;
      `section` {axis, at, keep} cuts everything drawn by the plane
      axis = at and keeps one side, the cut faces in CUT;
      `labels` true writes each body's name at the middle of its box;
      `size` [width, height] in pixels, 200 to 2000 each, for a smaller or
      larger picture than 1280 x 960.

    Returns the views written, or with *options* a dict: `views`, and what
    was drawn (`bodies`, `section`, `pose`). An empty design writes nothing:
    a blank image presented as a render is worse than no image. A request
    that names a body or a joint that is not there raises KernelError.
    """
    if np is None or Image is None:
        return [] if options is None else {"views": []}
    objs = model.bodies()
    if not objs:
        return [] if options is None else {"views": []}
    opts = options or {}
    if opts.get("size") is not None:
        try:
            width, height = (int(v) for v in opts["size"])
        except (TypeError, ValueError):
            raise model.KernelError("`size` is [width, height] in pixels") from None
        if not (200 <= width <= 2000 and 200 <= height <= 2000):
            raise model.KernelError("`size` is 200 to 2000 pixels each way")
        size = (width, height)
    unknown = [v for v in paths if v not in VIEWS]
    if unknown:
        raise model.KernelError(f"no view named {unknown[0]!r}; the views are "
                                f"{', '.join(VIEWS)}")
    names = [o.Label for o in objs]
    for key in ("bodies", "hide"):
        wanted = opts.get(key)
        if wanted is None:
            continue
        if isinstance(wanted, str):
            wanted = [wanted]
        missing = [w for w in wanted if w not in names]
        if missing:
            raise model.KernelError(f"`{key}` names {missing[0]!r}, which is not a "
                                    f"body; the bodies are {', '.join(names)}")
    keep = set(opts.get("bodies") or names) if not isinstance(opts.get("bodies"), str) \
        else {opts["bodies"]}
    hide = opts.get("hide") or []
    hide = {hide} if isinstance(hide, str) else set(hide)
    chosen = [o for o in objs if o.Label in keep and o.Label not in hide]
    if not chosen:
        raise model.KernelError("`bodies` and `hide` leave nothing to draw")
    pose = None
    if opts.get("pose"):
        from . import mechanics
        placed = mechanics.Scene().at(opts["pose"])
        world = placed.shapes()
        solids = [_Body(shape=world[o.Label]) for o in chosen]
        pose = {k: round(v, 4) for k, v in placed.wanted.items()}
    else:
        solids = [_Body(o) for o in chosen]
    colours_all = mesh.colours(objs)
    colour_of = {o.Label: c for o, c in zip(objs, colours_all)}
    boxes = [s.box() for s in solids]
    deflection = mesh.deflection_of(boxes)
    reference = os.environ.get("AI_CAD_RENDER_REFERENCE") == "1"
    order = [v for v in paths if v != "iso"] + (["iso"] if "iso" in paths else [])
    sec = None
    if opts.get("section"):
        sec = _section(opts["section"], boxes, order[0] if order else "iso")
        bodies, colours, drawn = [], [], []
        for o, solid in zip(chosen, solids):
            got = _cut_meshes(solid.shape, sec, deflection) if reference else opcache.memo(
                "draw_cut", (solid.key, repr(sorted(sec.items())), repr(deflection)),
                lambda solid=solid: _cut_arrays(solid.shape, sec, deflection),
                weight=lambda r: sum(len(b[2]) for b, _cut in r or []) // 40 + 1)
            for tri, is_cut in got or []:
                bodies.append(tri)
                colours.append(CUT if is_cut else colour_of[o.Label])
                if not is_cut:
                    drawn.append(o.Label)
        if not bodies:
            raise model.KernelError(
                f"nothing is on the kept side of {sec['axis']} = {sec['at']:g} mm "
                f"(keep {sec['keep']})")
    else:
        bodies = [mesh.shape_mesh(s.shape, deflection) if reference
                  else _meshed(s, deflection) for s in solids]
        colours = [colour_of[o.Label] for o in chosen]
        drawn = [o.Label for o in chosen]
    marks = None
    if opts.get("labels"):
        marks = []
        for o, b in zip(chosen, boxes):
            if o.Label in drawn:
                marks.append((o.Label, tuple((b[i] + b[i + 3]) / 2 for i in range(3))))
    triangles = sum(len(b[2]) for b in bodies)
    if triangles > MAX_FINE_TRIANGLES:
        supersample = 1
    scene = None if reference else _Scene(bodies, colours)
    what = (tuple(s.key for s in solids), tuple(tuple(c) for c in colours), repr(sec), repr(marks),
            tuple(size), supersample, repr(deflection))

    def png(view):
        kept = None if reference or not opcache.enabled() else _PICTURES.get((view, what))
        if kept is not None:
            return kept
        if reference:
            got = _draw_reference(bodies, VIEWS[view], size, supersample, colours, marks or [])
            picture = Image.fromarray(got[0], "RGB")
            if supersample > 1:
                picture = picture.resize(size, Image.LANCZOS)
        else:
            got = _draw(scene, VIEWS[view], size, supersample, marks)
            picture = got[0]
        if got[1]:
            _write_marks(picture, got[1], supersample)
        out = io.BytesIO()
        picture.save(out, "PNG")
        return out.getvalue()

    written = []
    # Iso last, so a caller reading file times sees the others as its
    # companions, the order the Fusion add-in used.
    for view, data in zip(order, _each(png, order)):
        try:
            if isinstance(data, Exception):
                raise data
            with open(paths[view], "wb") as handle:
                handle.write(data)
        except Exception:
            continue
        written.append(view)
        if not reference and opcache.enabled():
            _PICTURES[(view, what)] = data
            _PICTURES.move_to_end((view, what))
            while len(_PICTURES) > MAX_PICTURES:
                _PICTURES.popitem(last=False)
    if options is None:
        return written
    return {"views": written, "bodies": drawn, "section": sec, "pose": pose}


def _each(work, items):
    """`work(item)` of each item in order, up to `THREADS` at once; one that
    raises gives its exception in place of an answer."""
    def safely(item):
        try:
            return work(item)
        except Exception as exc:
            return exc
    if len(items) < 2:
        return [safely(i) for i in items]
    with ThreadPoolExecutor(min(THREADS, len(items), os.cpu_count() or 1)) as pool:
        return list(pool.map(safely, items))


def _write_marks(picture, marks, supersample):
    """Each body's name on a small white tag at the middle of its box."""
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(picture)
    try:
        font = ImageFont.load_default(size=15)
    except Exception:
        font = ImageFont.load_default()
    for text, (sx, sy) in marks:
        x, y = sx / supersample, sy / supersample
        box = draw.textbbox((x, y), text, font=font, anchor="mm")
        draw.rectangle((box[0] - 3, box[1] - 2, box[2] + 3, box[3] + 2),
                       fill=(255, 255, 255), outline=EDGE)
        draw.text((x, y), text, fill=EDGE, font=font, anchor="mm")
