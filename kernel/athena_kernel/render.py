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
import math
import os

from . import mesh, model, opcache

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


#: Fragments (candidate pixels of triangles) handled at once; bounds memory.
FRAGMENT_CHUNK = 2_000_000


def _fill(screen, tris, shades, colour, zbuf, img):
    """Every triangle of one body, filled with a depth test: the pixels
    `_raster_reference` gives triangle by triangle, computed for many
    triangles at once. Each pixel's arithmetic is the same operations in the
    same order, and the nearest fragment wins with the EARLIER triangle on a
    tie (the reference replaces only on a strictly greater depth), so the
    picture is identical (`tests/test_kernel_render_speed.py`)."""
    h, w = zbuf.shape
    big = 1.0e9
    corner = screen[tris]                                   # (T, 3, 3)
    x, y, d = corner[:, :, 0], corner[:, :, 1], corner[:, :, 2]
    lo_x = np.maximum(np.trunc(np.clip(x.min(axis=1), -big, big)).astype(np.int64), 0)
    hi_x = np.minimum(np.trunc(np.clip(x.max(axis=1), -big, big)).astype(np.int64) + 1, w - 1)
    lo_y = np.maximum(np.trunc(np.clip(y.min(axis=1), -big, big)).astype(np.int64), 0)
    hi_y = np.minimum(np.trunc(np.clip(y.max(axis=1), -big, big)).astype(np.int64) + 1, h - 1)
    x0, x1, x2 = x[:, 0], x[:, 1], x[:, 2]
    y0, y1, y2 = y[:, 0], y[:, 1], y[:, 2]
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    live = (lo_x <= hi_x) & (lo_y <= hi_y) & (np.abs(area) >= 1e-9)
    order = np.nonzero(live)[0]
    if not len(order):
        return
    nx = (hi_x - lo_x + 1)[order]
    ny = (hi_y - lo_y + 1)[order]
    count = nx * ny
    colour = np.array(colour, dtype=float)
    start = 0
    while start < len(order):
        # as many triangles as fit one chunk (at least one)
        room = np.cumsum(count[start:])
        stop = start + max(1, int(np.searchsorted(room, FRAGMENT_CHUNK, side="right")))
        idx = order[start:stop]
        c = count[start:stop]
        total = int(c.sum())
        own = np.repeat(np.arange(len(idx)), c)
        first = np.cumsum(c) - c
        local = np.arange(total) - first[own]
        nxr = nx[start:stop][own]
        gx = (lo_x[idx][own] + local % nxr) + 0.5
        gy = (lo_y[idx][own] + local // nxr) + 0.5
        t = idx[own]
        ax0, ax1, ax2 = x0[t], x1[t], x2[t]
        ay0, ay1, ay2 = y0[t], y1[t], y2[t]
        ar = area[t]
        w0 = (ax1 - gx) * (ay2 - gy)
        w0 -= (ax2 - gx) * (ay1 - gy)
        w0 /= ar
        w1 = (ax2 - gx) * (ay0 - gy)
        w1 -= (ax0 - gx) * (ay2 - gy)
        w1 /= ar
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        keep = np.nonzero(inside)[0]
        start = stop
        if not len(keep):
            continue
        w0, w1, w2, t = w0[keep], w1[keep], w2[keep], t[keep]
        px = (gx[keep] - 0.5).astype(np.int64)
        py = (gy[keep] - 0.5).astype(np.int64)
        depth = w0 * d[t, 0] + w1 * d[t, 1] + w2 * d[t, 2]
        pix = py * w + px
        # the nearest fragment of each pixel, the earlier triangle on a tie;
        # only a pixel two fragments reach needs the sort
        seen = np.bincount(pix, minlength=h * w)[pix]
        many = np.nonzero(seen > 1)[0]
        best = np.nonzero(seen == 1)[0]
        if len(many):
            pick = many[np.lexsort((t[many], -depth[many], pix[many]))]
            pix_sorted = pix[pick]
            head = np.ones(len(pick), dtype=bool)
            head[1:] = pix_sorted[1:] != pix_sorted[:-1]
            best = np.concatenate([best, pick[head]])
        win = depth[best] > zbuf[py[best], px[best]]
        best = best[win]
        if not len(best):
            continue
        zbuf[py[best], px[best]] = depth[best]
        light = w0[best] * shades[t[best], 0] + w1[best] * shades[t[best], 1] \
            + w2[best] * shades[t[best], 2]
        img[py[best], px[best]] = (light[:, None] * colour).clip(0, 255)


def _draw_lines(bodies, project, zbuf, img, bias, supersample):
    """The solid's own edges, hidden where something is in front of them: the
    samples `_draw_reference` walks segment by segment, taken together."""
    height, width = zbuf.shape
    starts, ends = [], []
    for _vertices, _normals, _triangles, lines in bodies:
        for line in lines:
            path = project(np.array(line, dtype=float).reshape(-1, 3))
            if len(path) > 1:
                starts.append(path[:-1])
                ends.append(path[1:])
    if not starts:
        return
    a, b = np.vstack(starts), np.vstack(ends)
    steps = (np.trunc(np.clip(np.maximum(np.abs(b[:, 0] - a[:, 0]),
                                         np.abs(b[:, 1] - a[:, 1])),
                              0, 1.0e9)).astype(np.int64) + 2)
    reach = range(-(supersample // 2), supersample // 2 + 1)
    begin = 0
    while begin < len(a):
        room = np.cumsum(steps[begin:])
        end = begin + max(1, int(np.searchsorted(room, FRAGMENT_CHUNK, side="right")))
        n = steps[begin:end]
        total = int(n.sum())
        own = np.repeat(np.arange(len(n)), n)
        first = np.cumsum(n) - n
        k = np.arange(total) - first[own]
        # numpy's own `linspace(0, 1, n)`: k * (1 / (n - 1)), the end exactly 1
        t = k * (1.0 / (n[own] - 1))
        t[k == n[own] - 1] = 1.0
        sa, sb = a[begin:end][own], b[begin:end][own]
        samples = sa + (sb - sa) * t[:, None]
        begin = end
        px = samples[:, 0].astype(np.int64)
        py = samples[:, 1].astype(np.int64)
        ok = (px >= 0) & (px < width) & (py >= 0) & (py < height)
        px, py, depth = px[ok], py[ok], samples[ok, 2]
        visible = depth >= zbuf[py, px] - bias
        px, py = px[visible], py[visible]
        for dx in reach:
            for dy in reach:
                img[np.clip(py + dy, 0, height - 1), np.clip(px + dx, 0, width - 1)] = EDGE


def _draw(bodies, basis, size, supersample, colours, marks=None):
    """The picture as pixels. *marks* ([(text, (x, y, z))]) are returned as
    screen points beside it when given: `(img, [(text, (sx, sy))])`. The same
    pixels as `_draw_reference`, faster."""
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
        screen = project(np.array(vertices, dtype=float).reshape(-1, 3))
        tris = np.array(triangles, dtype=int).reshape(-1, 3)
        shades = 0.34 + 0.66 * np.abs(
            np.array(normals, dtype=float).reshape(-1, 3) @ light)
        _fill(screen, tris, shades[tris], colours[index], zbuf, img)

    _outline(zbuf, img, supersample)
    _draw_lines(bodies, project, zbuf, img, bias, supersample)
    if marks is None:
        return img
    placed = []
    for text, point in marks:
        s = project(np.array([point], dtype=float))[0]
        placed.append((text, (float(s[0]), float(s[1]))))
    return img, placed


def _outline(zbuf, img, supersample):
    """The outline of the whole part against the background."""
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


AXES = {"x": 0, "y": 1, "z": 2}


def _section(section, shapes, first_view):
    """Normalise a section request against the shapes it cuts: {axis, at,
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
        lo = min(getattr(model.bbox(s), ("XMin", "YMin", "ZMin")[i]) for s in shapes)
        hi = max(getattr(model.bbox(s), ("XMax", "YMax", "ZMax")[i]) for s in shapes)
        at = (lo + hi) / 2.0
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


def _meshed(shape, deflection):
    """`mesh.shape_mesh`, remembered by the exact shape and deflection: the
    next picture of a design, or of a body an edit did not touch, is not
    tessellated again. Read-only to every caller."""
    return opcache.memo("shape_mesh", (opcache.shape_key(shape), repr(deflection)),
                        lambda: mesh.shape_mesh(shape, deflection),
                        weight=lambda r: len(r[2]) // 40 + 1)


def _cut_meshes(name, shape, sec, deflection):
    """The part of *shape* on the kept side of the plane, as two meshes: its
    own faces (with every real edge) and the faces the plane cut, drawn in
    CUT. None when nothing of it is on that side."""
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
    vertices, normals, triangles, _ = mesh.shape_mesh(Part.makeCompound(own), deflection) \
        if own else ([], [], [], [])
    _, _, _, lines = mesh.shape_mesh(kept, deflection)
    out = [(name, (vertices, normals, triangles, lines), False)]
    if cut:
        v, n, t, _ = mesh.shape_mesh(Part.makeCompound(cut), deflection)
        out.append((name, (v, n, t, []), True))
    return out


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
        shapes = [world[o.Label] for o in chosen]
        pose = {k: round(v, 4) for k, v in placed.wanted.items()}
    else:
        shapes = [model.shape_of(o) for o in chosen]
    colours_all = mesh.colours(objs)
    colour_of = {o.Label: c for o, c in zip(objs, colours_all)}
    deflection = mesh.deflection_for(shapes)
    order = [v for v in paths if v != "iso"] + (["iso"] if "iso" in paths else [])
    sec = None
    if opts.get("section"):
        sec = _section(opts["section"], shapes, order[0] if order else "iso")
        bodies, colours, drawn = [], [], []
        for o, shape in zip(chosen, shapes):
            got = opcache.memo(
                "cut_meshes", (opcache.shape_key(shape), o.Label, repr(sorted(sec.items())),
                               repr(deflection)),
                lambda o=o, shape=shape: _cut_meshes(o.Label, shape, sec, deflection),
                weight=lambda r: sum(len(b[1][2]) for b in r or []) // 40 + 1)
            for name, tri, is_cut in got or []:
                bodies.append(tri)
                colours.append(CUT if is_cut else colour_of[name])
                if not is_cut:
                    drawn.append(name)
        if not bodies:
            raise model.KernelError(
                f"nothing is on the kept side of {sec['axis']} = {sec['at']:g} mm "
                f"(keep {sec['keep']})")
    else:
        bodies = [_meshed(s, deflection) for s in shapes]
        colours = [colour_of[o.Label] for o in chosen]
        drawn = [o.Label for o in chosen]
    marks = None
    if opts.get("labels"):
        marks = []
        for o, shape in zip(chosen, shapes):
            if o.Label in drawn:
                b = model.bbox(shape)
                marks.append((o.Label, ((b.XMin + b.XMax) / 2, (b.YMin + b.YMax) / 2,
                                        (b.ZMin + b.ZMax) / 2)))
    triangles = sum(len(b[2]) for b in bodies)
    if triangles > 60000:
        supersample = 1
    written = []
    # Iso last, so a caller reading file times sees the others as its
    # companions, the order the Fusion add-in used.
    for view in order:
        try:
            got = (_draw_reference if os.environ.get("AI_CAD_RENDER_REFERENCE") == "1"
                   else _draw)(bodies, VIEWS[view], size, supersample, colours, marks)
            pixels, placed_marks = got if marks is not None else (got, [])
            picture = Image.fromarray(pixels, "RGB")
            if supersample > 1:
                picture = picture.resize(size, Image.LANCZOS)
            if placed_marks:
                _write_marks(picture, placed_marks, supersample)
            picture.save(paths[view], "PNG")
            written.append(view)
        except Exception:
            continue
    if options is None:
        return written
    return {"views": written, "bodies": drawn, "section": sec, "pose": pose}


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
