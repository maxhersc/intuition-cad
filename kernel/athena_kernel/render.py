"""The review images: iso, front, right and top, drawn from the mesh.

A headless FreeCAD has no viewport to capture, and Athena draws the part
itself anyway. This is a small orthographic z-buffer rasteriser over the
triangles `mesh.py` produces, with the solid's real edges drawn on top. It is
for the reviewers' contact sheet; the Mac app has its own view.

Needs numpy and Pillow, both in the kernel's bundle. Without either it
returns False and the pipeline reviews from the state alone, which it already
knows how to do.
"""
import math

from . import mesh, model

try:
    import numpy as np
    from PIL import Image
except Exception:                        # pragma: no cover - bundle has both
    np = None
    Image = None

BACKGROUND = (246, 247, 249)
EDGE = (38, 44, 54)
#: One tint per body, so two parts that touch still read as two.
TINTS = ((172, 186, 204), (204, 190, 168), (176, 204, 184),
         (204, 176, 186), (186, 180, 208), (200, 202, 172))


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


#: right, up, toward-the-camera. Front looks along +Y, right along -X, top
#: straight down, iso from the upper front right.
VIEWS = {
    "front": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "right": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
    "top":   ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "iso":   (_unit((1, 1, 0)), _unit((-1, 1, 2)), _unit((1, -1, 1))),
}


def _raster(tri, shade, zbuf, img, colour):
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


def _draw(bodies, basis, size, supersample, colours):
    right, up, toward = (np.array(v, dtype=float) for v in basis)
    width, height = size[0] * supersample, size[1] * supersample
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:] = BACKGROUND
    zbuf = np.full((height, width), -np.inf)

    clouds = [np.array(b[0], dtype=float).reshape(-1, 3) for b in bodies if b[0]]
    if not clouds:
        return img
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
        colour = colours[index] or TINTS[index % len(TINTS)]
        for tri in tris:
            _raster(screen[tri], shades[tri], zbuf, img, colour)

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
    return img


def render_views(paths, size=(1280, 960), supersample=2):
    """Write one PNG per view in *paths* ({"iso": path, "front": path, ...}).

    Returns the views actually written. An empty design writes nothing: a
    blank image presented as a render is worse than no image.
    """
    if np is None or Image is None:
        return []
    objs = model.bodies()
    if not objs:
        return []
    shapes = [model.shape_of(o) for o in objs]
    deflection = mesh.deflection_for(shapes)
    bodies = [mesh.body_mesh(o, deflection) for o in objs]
    # A body with a material is drawn in that material's colour.
    colours = [tuple((model.stamp_of(o, "material") or {}).get("colour") or ())
               or None for o in objs]
    triangles = sum(len(b[2]) for b in bodies)
    if triangles > 60000:
        supersample = 1
    written = []
    # Iso last, so a caller reading file times sees the others as its
    # companions, the order the Fusion add-in used.
    for view in [v for v in ("front", "right", "top") if v in paths] + (
            ["iso"] if "iso" in paths else []):
        try:
            pixels = _draw(bodies, VIEWS[view], size, supersample, colours)
            picture = Image.fromarray(pixels, "RGB")
            if supersample > 1:
                picture = picture.resize(size, Image.LANCZOS)
            picture.save(paths[view], "PNG")
            written.append(view)
        except Exception:
            continue
    return written
