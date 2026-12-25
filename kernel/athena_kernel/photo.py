"""Pictures for a person: the design lit like a product photograph.

`render.py` draws what the agent checks (flat light, black edges, parallel
projection); this draws what the person is shown: a camera with perspective, a
studio (a soft sky, one large key light, a rim light), soft shadows on the
floor, and each body in its own colour and finish. The same meshes and the same
rasteriser (`render._visible`), so nothing here can show a shape the design does
not have, and no GPU, window or browser is needed.

LIGHT IS MEASURED, NOT PAINTED. The part is drawn from every one of `Quality.sky`
directions over the hemisphere as a depth picture; a point the direction sees
gets that piece of sky. Their sum is the soft shading in a corner and the shadow
under a wheel. The key light is the same thing over a small cone.
"""
import math
import os
from concurrent.futures import ThreadPoolExecutor

from . import render

try:
    import numpy as np
    from PIL import Image
except Exception:                        # pragma: no cover - bundle has both
    np = None
    Image = None

#: roughness, how much it reflects seen head on, is it a metal
FINISHES = {
    "plastic": (0.42, 0.045, False), "matte": (0.75, 0.035, False),
    "gloss": (0.16, 0.05, False), "metal": (0.30, 1.0, True),
    "brushed": (0.44, 1.0, True), "rubber": (0.85, 0.03, False),
    "board": (0.34, 0.05, False),
}

BACKDROPS = {"light": ((0.965, 0.969, 0.976), (0.80, 0.82, 0.85)),
             "dark": ((0.13, 0.14, 0.17), (0.035, 0.04, 0.05)),
             "white": ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0))}


class Quality:
    """What a picture costs: supersampling, directions of sky and of key
    light, and the side of each depth picture."""

    def __init__(self, supersample, sky, key, depth):
        self.supersample, self.sky, self.key, self.depth = supersample, sky, key, depth


STILL = Quality(2, 72, 24, 1024)
FRAME = Quality(2, 28, 10, 640)


def _linear(c):
    c = np.asarray(c, dtype=np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def _unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


class Camera:
    """A perspective camera at *eye* looking at *target*, *fov* degrees tall."""

    def __init__(self, eye, target, fov, size):
        self.eye = np.asarray(eye, dtype=float)
        toward = self.eye - np.asarray(target, dtype=float)
        self.right, self.up, self.toward = (np.array(v) for v in render.basis(tuple(toward)))
        self.width, self.height = size
        self.focal = self.height / 2 / math.tan(math.radians(fov) / 2)

    def finer(self, times):
        """The same view on a canvas *times* as fine."""
        out = Camera.__new__(Camera)
        out.__dict__.update(self.__dict__, width=self.width * times,
                            height=self.height * times, focal=self.focal * times)
        return out

    def project(self, points):
        """Pixel x, y and 1 / distance: the last blends straight across a
        triangle on the picture, and the largest is the nearest."""
        rel = points - self.eye
        inv = 1.0 / np.maximum(-(rel @ self.toward), 1e-6)
        return np.stack([self.width / 2 + (rel @ self.right) * self.focal * inv,
                         self.height / 2 - (rel @ self.up) * self.focal * inv, inv], axis=1)

    def rays(self, px, py):
        """The unit direction through each pixel's middle."""
        x = (px + 0.5 - self.width / 2) / self.focal
        y = (self.height / 2 - py - 0.5) / self.focal
        return _unit(x[:, None] * self.right + y[:, None] * self.up - self.toward)


def corners_of(low, high):
    """The eight corners of a box."""
    return np.array([[(low, high)[i][0], (low, high)[j][1], (low, high)[k][2]]
                     for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=float)


def frame(points, azimuth=-38.0, elevation=24.0, fov=26.0, size=(1600, 1200), fill=0.80):
    """A camera that sees all of *points* from *azimuth* degrees about Z (0 looks
    from +X, -90 is the front) and *elevation* above the floor."""
    corners = np.asarray(points, dtype=float)
    low, high = corners.min(axis=0), corners.max(axis=0)
    a, e = math.radians(azimuth), math.radians(elevation)
    way = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
    middle = (low + high) / 2
    reach = max(float(np.linalg.norm(high - low)), 1e-6)
    dist = reach * 4
    for _ in range(24):          # step to where they fill the picture, and centre them
        cam = Camera(middle + way * dist, middle, fov, size)
        s = cam.project(corners)
        across, down = np.ptp(s[:, 0]), np.ptp(s[:, 1])
        dx = (s[:, 0].max() + s[:, 0].min() - size[0]) / 2 / cam.focal * dist
        dy = (s[:, 1].max() + s[:, 1].min() - size[1]) / 2 / cam.focal * dist
        middle = middle + cam.right * dx - cam.up * dy
        # never closer than where the nearest point is well in front of the camera
        ahead = float(((corners - middle) @ way).max())
        dist = max(ahead + reach * 0.35,
                   ahead + (dist - ahead) * max(across / size[0], down / size[1]) / fill)
    return Camera(middle + way * dist, middle, fov, size)


def _hemisphere(count):
    """*count* directions over the upper half, thicker toward the top as a
    floor receives them (cosine weighted), evenly spread."""
    i = np.arange(count) + 0.5
    r, turn = np.sqrt(i / count), i * math.pi * (3 - math.sqrt(5))
    return np.stack([r * np.cos(turn), r * np.sin(turn), np.sqrt(np.maximum(1 - i / count, 0.0009))],
                    axis=1)


def _cone(axis, spread, count):
    """*count* directions within *spread* degrees of *axis*."""
    r, u, t = (np.array(v) for v in render.basis(tuple(axis)))
    i = np.arange(count) + 0.5
    s, turn = np.sqrt(i / count) * math.sin(math.radians(spread)), i * math.pi * (3 - math.sqrt(5))
    return _unit(t + (s * np.cos(turn))[:, None] * r + (s * np.sin(turn))[:, None] * u)


class _Depth:
    """The part seen along one direction, as the depth of its nearest surface."""

    def __init__(self, scene, way, side, box=None, under=None):
        self.right, self.up, self.toward = (np.array(v, dtype=np.float32)
                                            for v in render.basis(tuple(way)))
        p = scene.points
        u, v, d = p @ self.right, p @ self.up, p @ self.toward
        a, b = (u, v) if box is None else (box @ self.right, box @ self.up)
        self.u0, self.v0 = float(a.min()), float(b.min())
        extent = max(float(a.max()) - self.u0, float(b.max()) - self.v0, 1e-6)
        self.scale = (side - 5) / extent
        self.side = side
        screen = np.stack([(u - self.u0) * self.scale + 2.5,
                           side - ((v - self.v0) * self.scale + 2.5), d], axis=1)
        low, high = float(d.min()), float(d.max())
        buffer, bits, unit = render._visible(screen, scene, (side, side), (low, high))
        depth = ((buffer >> bits) - (1 << (60 - bits))) / unit + low
        self.depth = np.where(buffer == 0, -np.inf, depth).astype(np.float32)
        if under is not None:                  # what stands still, drawn once
            self.depth = np.maximum(self.depth, under.depth)
        self.texel = 1.0 / self.scale

    def sees(self, points, normals):
        """1 where nothing is between the point and this direction."""
        # stand off the surface by a texel or two, more where it is seen edge on
        off = points + normals * (1.6 * self.texel)
        x = ((off @ self.right - self.u0) * self.scale + 2.5).astype(np.int32)
        y = (self.side - ((off @ self.up - self.v0) * self.scale + 2.5)).astype(np.int32)
        d = off @ self.toward
        out = np.ones(len(points), dtype=np.float32)
        inside = (x >= 0) & (x < self.side) & (y >= 0) & (y < self.side)
        hit = self.depth[y[inside] * self.side + x[inside]]
        out[inside] = hit <= d[inside] + 0.8 * self.texel
        return out


def _threads():
    return max(2, min(8, os.cpu_count() or 2))


class Lights:
    """The studio round one arrangement of the part, asked at any points."""

    #: seen from the camera: the key from the upper left, a rim from behind
    def __init__(self, scene, camera, quality, box=None, under=None):
        """*box* (points) sets the depth pictures' frame, so that of the bodies
        that stand still (*under*, `Lights` of them alone) can be used again."""
        side = quality.depth
        flat = _unit([camera.toward[0], camera.toward[1], 0.0]) if abs(camera.toward[2]) < 0.98 \
            else np.array([0.0, -1.0, 0.0])
        right = np.array([-flat[1], flat[0], 0.0])
        self.key = _unit(flat * 0.42 - right * 0.62 + np.array([0, 0, 0.95]))
        self.rim = _unit(-flat * 0.75 + right * 0.55 + np.array([0, 0, 0.55]))
        self.sky = _hemisphere(quality.sky).astype(np.float32)
        self.keys = _cone(self.key, 9.0, quality.key).astype(np.float32)
        rims = _cone(self.rim, 7.0, max(3, quality.key // 4)).astype(np.float32)
        ways = [*self.sky, *self.keys, *rims]
        with ThreadPoolExecutor(_threads()) as pool:
            maps = list(pool.map(
                lambda i: _Depth(scene, ways[i], side, box,
                                 None if under is None else under.maps[i]), range(len(ways))))
        self.maps = maps
        a, b = len(self.sky), len(self.sky) + len(self.keys)
        self.sky_maps, self.key_maps, self.rim_maps = maps[:a], maps[a:b], maps[b:]
        self.rims = rims

    def at(self, points, normals):
        """(sky light, key light, rim light) at each point, 0 to about 1.
        The sky is a little blue from above and warm off the floor."""
        sky = np.zeros(len(points), dtype=np.float32)
        whole = np.zeros(len(points), dtype=np.float32)
        for way, seen in zip(self.sky, self.sky_maps):
            # the sample is already thick by the floor's cosine: undo it
            w = np.maximum(normals @ way, 0.0) / max(float(way[2]), 0.12)
            whole += w
            lit = w > 0
            if lit.any():
                sky[lit] += w[lit] * seen.sees(points[lit], normals[lit])
        sky /= len(self.sky)
        key = np.zeros(len(points), dtype=np.float32)
        rim = np.zeros(len(points), dtype=np.float32)
        for ways, maps, into in ((self.keys, self.key_maps, key), (self.rims, self.rim_maps, rim)):
            for way, seen in zip(ways, maps):
                w = np.maximum(normals @ way, 0.0)
                lit = w > 0
                if lit.any():
                    into[lit] += w[lit] * seen.sees(points[lit], normals[lit])
            into /= len(ways)
        return sky, key, rim


def _in_threads(work, count):
    """`work(slice)` over *count* points in pieces, all threads at once."""
    step = max(20000, count // (_threads() * 3) + 1)
    pieces = [slice(i, min(i + step, count)) for i in range(0, count, step)]
    with ThreadPoolExecutor(_threads()) as pool:
        return list(pool.map(work, pieces))


def _studio(way, key):
    """What a mirror would show in direction *way*: a soft room with one large
    window at the key light and a strip behind."""
    up = way[:, 2]
    room = 0.30 + 0.55 * np.clip(up * 0.5 + 0.5, 0, 1) ** 1.5
    window = np.clip((way @ key - 0.80) / 0.12, 0, 1)
    strip = np.clip(1 - np.abs(up - 0.42) / 0.16, 0, 1) * 0.55
    return room + 1.5 * window * window * (3 - 2 * window) + strip


class Look:
    """How one body is drawn: its colour (sRGB, 0 to 255) and its finish."""

    def __init__(self, colour, finish="plastic"):
        self.colour, self.finish = tuple(colour), finish


def lights_for(meshes, camera, quality=STILL, box=None, under=None):
    """The studio's light round *meshes*, to be given to several `draw`s of them:
    the camera of a turntable moves and the light does not."""
    return Lights(render._Scene(meshes, [(0, 0, 0)] * len(meshes)), camera, quality, box, under)


def draw(meshes, looks, camera, floor=None, backdrop="light", quality=STILL, edges=0.5,
         lights=None, values=None, paint=None):
    """One picture. *meshes* are `render._arrays` tuples, *looks* one `Look`
    each; *floor* the height of the table (the part's lowest point by default,
    False for none). *values* {index of a mesh: a number per
    vertex} with *paint* (numbers -> sRGB 0 to 1) draws a field that is to be READ:
    the number is blended across each triangle and then coloured, no light or shadow
    touches it, and the pixel is its colour on the scale exactly. NaN: no value there."""
    s = quality.supersample
    size = camera.width, camera.height
    camera = camera.finer(s)
    width, height = camera.width, camera.height
    scene = render._Scene(meshes, [look.colour for look in looks])
    low = scene.points.min(axis=0)
    reach = float(np.linalg.norm(scene.points.max(axis=0) - low))
    table = floor is not False
    floor = float(low[2]) if floor is None or floor is False else float(floor)
    inner, outer = (_linear(c) for c in BACKDROPS[backdrop])

    # what is seen at each pixel
    screen = camera.project(scene.points)
    deep = float(screen[:, 2].min()), float(screen[:, 2].max())
    buffer, bits, unit = render._visible(screen, scene, (height, width), deep)
    seen = np.nonzero(buffer)[0]
    tag = len(scene.triangles) - (buffer[seen] & ((1 << bits) - 1))
    tris = scene.triangles
    which = np.repeat(np.arange(len(meshes)), [len(m[2]) for m in meshes])
    field = None
    if values:
        field = np.full(len(scene.points), np.nan)
        starts = np.cumsum([0] + [len(m[0]) for m in meshes if len(m[0])])
        drawn = [i for i, m in enumerate(meshes) if len(m[0])]
        for i, v in values.items():
            if i in drawn:
                field[starts[drawn.index(i)]:starts[drawn.index(i) + 1]] = v
    if lights is None and (table or field is None or not np.isfinite(field).all()):
        lights = Lights(scene, camera, quality)

    look = [FINISHES.get(v.finish, FINISHES["plastic"]) for v in looks]
    rough = np.array([v[0] for v in look], dtype=np.float32)
    head_on = np.array([v[1] for v in look], dtype=np.float32)
    metal = np.array([v[2] for v in look], dtype=bool)
    base = _linear(np.array([v.colour for v in looks], dtype=np.float32) / 255.0)

    canvas = np.empty((height * width, 3), dtype=np.float32)

    # the backdrop and the table
    yy, xx = np.divmod(np.arange(height * width), width)
    away = np.hypot((xx / width - 0.5) * 1.15, yy / height - 0.52)
    blend = np.clip((away - 0.22) / 0.62, 0, 1)[:, None].astype(np.float32)
    blend = blend * blend * (3 - 2 * blend)
    canvas[:] = inner * (1 - blend) + outer * blend
    if table and camera.toward[2] > 0.02:
        # the table at a quarter of the pixels: it only ever holds soft shadow
        step = 2 * s
        gy, gx = np.mgrid[0:height:step, 0:width:step]
        px, py = gx.ravel() + step / 2 - 0.5, gy.ravel() + step / 2 - 0.5
        rays = camera.rays(px, py)
        t = (floor - camera.eye[2]) / np.minimum(rays[:, 2], -1e-6)
        where = camera.eye + rays * t[:, None]
        middle = (scene.points.max(axis=0) + low) / 2
        near = np.hypot(where[:, 0] - middle[0], where[:, 1] - middle[1]) < reach * 2.2
        near &= rays[:, 2] < -1e-4
        shade = np.ones(len(px), dtype=np.float32)
        at = where[near].astype(np.float32)
        up = np.tile(np.array([0, 0, 1], dtype=np.float32), (len(at), 1))
        got = _in_threads(lambda c: lights.at(at[c], up[c]), len(at)) if len(at) else []
        if got:
            sky = np.concatenate([g[0] for g in got])
            key = np.concatenate([g[1] for g in got])
            open_sky = float(np.mean(np.minimum(1.0, lights.sky[:, 2] / np.maximum(lights.sky[:, 2], 0.12))))
            open_key = float(lights.keys[:, 2].mean())
            shade[near] = np.clip(0.52 * sky / open_sky + 0.48 * key / open_key, 0, 1)
        soft = shade.reshape(gy.shape)
        for _ in range(2):                    # the few lights of a frame leave steps
            for axis in (0, 1):
                wide = np.pad(soft, [(1, 1) if i == axis else (0, 0) for i in (0, 1)], "edge")
                cut = [slice(None)] * 2
                left, mid, end = (list(cut) for _ in range(3))
                left[axis], mid[axis], end[axis] = slice(0, -2), slice(1, -1), slice(2, None)
                soft = (wide[tuple(left)] + 2 * wide[tuple(mid)] + wide[tuple(end)]) / 4
        soft = Image.fromarray(soft.astype(np.float32), "F")
        soft = np.asarray(soft.resize((width, height), Image.BICUBIC)).ravel()
        floor_light = np.clip(soft, 0.0, 1.0)[:, None]
        tint = np.array([0.93, 0.96, 1.0], dtype=np.float32)
        canvas *= floor_light + (1 - floor_light) * 0.16 * tint

    # the part
    corner = screen[tris]
    (x0, x1, x2), (y0, y1, y2) = corner[:, :, 0].T, corner[:, :, 1].T
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    inv = np.divide(1.0, area, out=np.zeros_like(area), where=np.abs(area) >= 1e-9)
    key = None if lights is None else lights.key.astype(np.float32)

    # a triangle is shaded once for a finished pixel, however many of the
    # canvas's own pixels it covers there: the edges stay as fine
    group = None
    if s > 1 and len(seen):
        y, x = np.divmod(seen, width)
        one = ((y // s) * (width // s) + x // s) * len(tris) + tag
        _, first, group = np.unique(one, return_index=True, return_inverse=True)
        shown, shown_tag = seen[first], tag[first]
    else:
        shown, shown_tag = seen, tag

    def number(piece):
        """The field's own value at each pixel, and its colour."""
        at, t = shown[piece], shown_tag[piece]
        y, x = np.divmod(at, width)
        gx, gy = x + 0.5, y + 0.5
        a = ((x1[t] - gx) * (y2[t] - gy) - (x2[t] - gx) * (y1[t] - gy)) * inv[t]
        b = ((x2[t] - gx) * (y0[t] - gy) - (x0[t] - gx) * (y2[t] - gy)) * inv[t]
        w = np.stack([a, b, 1 - a - b], axis=1) * corner[t, :, 2]
        w = np.clip(w / w.sum(axis=1, keepdims=True), 0, 1)
        worth = np.einsum("ij,ij->i", w, field[tris[t]])
        out, has = np.zeros((len(t), 3), dtype=np.float32), np.isfinite(worth)
        out[has] = _linear(paint(worth[has]))
        return out, has

    def shade(piece):
        at, t = shown[piece], shown_tag[piece]
        y, x = np.divmod(at, width)
        gx, gy = x + 0.5, y + 0.5
        a = ((x1[t] - gx) * (y2[t] - gy) - (x2[t] - gx) * (y1[t] - gy)) * inv[t]
        b = ((x2[t] - gx) * (y0[t] - gy) - (x0[t] - gx) * (y2[t] - gy)) * inv[t]
        w = np.stack([a, b, 1 - a - b], axis=1) * corner[t, :, 2]     # perspective
        w = np.clip(w / w.sum(axis=1, keepdims=True), 0, 1).astype(np.float32)
        ids = tris[t]
        point = np.einsum("ij,ijk->ik", w, scene.points[ids]).astype(np.float32)
        normal = _unit(np.einsum("ij,ijk->ik", w, scene.normals[ids]))
        view = _unit(camera.eye - point)
        facing = np.einsum("ij,ij->i", normal, view)
        normal = np.where(facing[:, None] < 0, -normal, normal).astype(np.float32)
        facing = np.abs(facing)
        sky, keyed, rim = lights.at(point, normal)
        body = which[t]
        colour = base[body]
        r, f0, is_metal = rough[body], head_on[body], metal[body]
        # light that has bounced off the floor and the part itself
        bounce = 0.13 + 0.20 * np.clip(-normal[:, 2], 0, 1)
        cool = np.array([0.94, 0.975, 1.03], dtype=np.float32)
        warm = np.array([1.05, 1.0, 0.94], dtype=np.float32)
        light = (0.60 * sky[:, None] * cool + 0.90 * keyed[:, None] * warm
                 + 0.30 * rim[:, None] * cool + bounce[:, None] * (0.45 + 0.55 * sky[:, None]))
        # what the surface mirrors: the room blurred by its roughness, and the key
        back = 2 * np.einsum("ij,ij->i", normal, view)[:, None] * normal - view
        room = _studio(_unit(back), key) * (1 - r) + 0.62 * r
        half = _unit(view + key)
        shine = np.maximum(np.einsum("ij,ij->i", normal, half), 0) ** (2 / np.maximum(r, 0.05) ** 2)
        shine *= (1.2 / np.maximum(r, 0.12)) * np.clip(keyed * 1.6, 0, 1) * 0.28
        fresnel = f0 + (1 - f0) * (1 - facing) ** 5 * (1 - r) ** 1.5
        dim = 0.35 + 0.65 * np.clip(sky * 1.5, 0, 1)            # a corner mirrors a corner
        out = colour * light * np.where(is_metal, 0.34, 1.0)[:, None]
        mirror = fresnel * room * dim
        tinted = np.where(is_metal[:, None], colour * 1.12, 1.0)
        out += tinted * mirror[:, None] * np.where(is_metal, 0.85, 1.0)[:, None]
        out += tinted * shine[:, None] * np.where(is_metal, 1.0, 0.16 + 0.25 * (1 - r))[:, None]
        return out

    exact = np.zeros(height * width, dtype=bool)
    if field is not None:
        exact[buffer == 0] = True
    if len(seen) and field is not None:
        got = _in_threads(number, len(shown))
        got, has = (np.concatenate([g[i] for g in got]) for i in (0, 1))
        whole, whole_tag, rest = shown, shown_tag, np.flatnonzero(~has)
        if len(rest):
            shown, shown_tag = whole[rest], whole_tag[rest]
            got[rest] = np.concatenate(_in_threads(shade, len(rest)))
        canvas[seen] = got if group is None else got[group.ravel()]
        exact[seen] = has if group is None else has[group.ravel()]
    elif len(seen):
        got = np.concatenate(_in_threads(shade, len(shown)))
        canvas[seen] = got if group is None else got[group.ravel()]

    # the solids' own edges, a darker line of the body's own colour
    if edges:
        bias = 0.0016 * (deep[1] - deep[0]) + 1e-9
        drawn = render._line_pixels(scene, camera.project, (height, width), buffer, bits, unit,
                                    deep[0], bias)
        line = np.nonzero(drawn & (buffer != 0))[0]
        dark = exact[line] & (canvas[line] @ np.array([0.2126, 0.7152, 0.0722]) < 0.09)
        canvas[line[~dark]] *= 1 - edges
        canvas[line[dark]] += (1 - canvas[line[dark]]) * 0.35 * edges     # a light line where the field is dark

    # a filmic shoulder only above the mid tones, so a colour stays its colour
    over = (canvas > 0.72) & ~exact[:, None]
    canvas[over] = 0.72 + 0.28 * (1 - np.exp(-(canvas[over] - 0.72) / 0.28))
    picture = canvas.reshape(height, width, 3)
    if s > 1:                                       # averaged as light, not as numbers
        picture = picture.reshape(size[1], s, size[0], s, 3).mean(axis=(1, 3))
    return Image.fromarray((_srgb(picture) * 255 + 0.5).astype(np.uint8), "RGB")
