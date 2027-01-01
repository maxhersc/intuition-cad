"""What a world looks like and the air and ground round it: pictures laid on things and
on the sky, a terrain of heights, and the push of moving air (`dyn_world.World.image`,
`.sky`, `.terrain`, `.wind`; docs/sim/world.md). No MuJoCo model is made or read here but
what a `World` hands over; numpy only, and Pillow to open a picture file.

ONE PICTURE, SEEN TWICE. A picture is laid by `across`, the same rule `viewer/sim_world.js`
draws by, so what a camera or a colour sensor of the design reads (`rays`, `look`) is what
the person sees on the page, without the page's light and shadow."""
import base64
import io
import math
import os
import struct
import zlib

#: The longest side of a picture kept: pixels, on a thing and on the sky.
LONGEST, SKY_LONGEST = 2048, 4096
#: Facets of a round thing, for the wind on it.
ROUND = 24


def picture(np, given, folder, longest=LONGEST, grey=False):
    """*given* (a file of the project, an array [rows, columns(, 3)] of 0..1 or 0..255 with its
    top row first, or one [r, g, b]) as uint8 [rows, columns, 3]; *grey*: as floats 0..1."""
    if isinstance(given, (str, os.PathLike)):
        name = str(given)
        tried = [name] if os.path.isabs(name) else [os.path.join(folder, name),
                                                    os.path.join(os.path.dirname(folder), name)]
        path = next((p for p in tried if os.path.isfile(p)), None)
        if path is None:
            raise ValueError(f"there is no picture {name!r} beside the world's file or in the project "
                             f"(looked at {', '.join(tried)})")
        try:
            from PIL import Image
        except ImportError:
            raise ValueError("opening a picture file needs Pillow (pip install pillow); an array of "
                             "numbers works without it") from None
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(path) as im:
            if grey:                            # (16-bit heights keep their steps)
                a = np.asarray(im if im.mode.startswith(("I", "F")) else im.convert("L"), dtype=float)
                top = 65535.0 if im.mode.startswith("I") else 1.0 if im.mode == "F" else 255.0
                return a / top
            im = im.convert("RGB")
            im.thumbnail((longest, longest))
            return np.asarray(im, dtype=np.uint8).copy()
    a = np.asarray(given, dtype=float)
    if grey:
        return a
    if a.ndim == 1 and a.shape[0] in (3, 4):
        a = a[None, None, :]
    if a.ndim == 2:
        a = np.repeat(a[:, :, None], 3, axis=2)
    if a.ndim != 3 or a.shape[2] not in (3, 4) or not a.size:
        raise ValueError(f"a picture is a file, [r, g, b], or an array [rows, columns, 3], not one of shape {a.shape}")
    a = a[:, :, :3]
    k = max(1, math.ceil(max(a.shape[:2]) / longest))
    a = a[::k, ::k]
    return np.clip(a * (255.0 if float(a.max()) <= 1.0 else 1.0), 0, 255).round().astype(np.uint8)


def data_uri(pixels):
    """*pixels* as the page loads them: a JPEG, or a PNG when there is no Pillow or it is small."""
    h, w = pixels.shape[:2]
    if h * w > 65536:
        try:
            from PIL import Image
            out = io.BytesIO()
            Image.fromarray(pixels).save(out, "JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        except ImportError:
            pass

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\0" + pixels[r].tobytes() for r in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def panorama(np, v):
    """(u, v) in 0..1 of directions *v* on a picture of everything round: its middle is +X, its left
    edge -X, +Y a quarter in from the left, and up is its top."""
    v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    return 0.5 - np.arctan2(v[:, 1], v[:, 0]) / (2 * np.pi), 0.5 + np.arcsin(np.clip(v[:, 2], -1, 1)) / np.pi


def across(np, shape, half, metres, p, n):
    """(u, v) of points *p* of a thing with normals *n*, both in its own axes, from the middle of
    its box of half-size *half*. A ball takes a picture of everything round. Anything else is
    papered from the side each bit of it faces, the picture upright and read from outside, once
    over that side, or every *metres* (wide, high)."""
    if shape in ("sphere", "ellipsoid"):
        u, v = panorama(np, p / np.maximum(half, 1e-12))
        return 1.0 - u, v                       # (read from outside, as a globe is)
    k = np.argmax(np.abs(n), axis=1) if shape not in ("plane", "heights") else np.full(len(p), 2)
    sign = np.where(np.take_along_axis(n, k[:, None], 1)[:, 0] < 0, -1.0, 1.0)
    if shape in ("plane", "heights"):
        sign = np.ones(len(p))
    round_ = shape in ("cylinder", "capsule")
    s = np.where(k == 2, p[:, 0] * sign, np.where(k == 0, p[:, 1] * sign, -p[:, 0] * sign))
    t = np.where(k == 2, p[:, 1], p[:, 2])
    wide = np.where(k == 0, half[1], half[0]) * 2
    high = np.where(k == 2, half[1], half[2]) * 2
    if round_:
        r = float(half[0])
        side = k != 2
        s = np.where(side, np.arctan2(p[:, 1], p[:, 0]) * r, s)
        wide = np.where(side, 2 * np.pi * r, wide)
    if metres is not None:
        wide, high = np.full(len(p), float(metres[0])), np.full(len(p), float(metres[1]))
    return s / np.maximum(wide, 1e-12) + 0.5, t / np.maximum(high, 1e-12) + 0.5


def sample(np, pixels, u, v):
    """The colours 0..1 of *pixels* there; it repeats past its edges."""
    h, w = pixels.shape[:2]
    c = np.minimum((np.mod(u, 1.0) * w).astype(int), w - 1)
    r = np.minimum((np.mod(1.0 - v, 1.0) * h).astype(int), h - 1)
    return pixels[r, c] / 255.0


def skin(np, shape, size, vertices=None, faces=None):
    """The outside of a thing as triangles [n, 3, 3] in its own axes, for the wind on it."""
    x, y, z = (float(s) for s in size)
    if shape == "mesh":
        return vertices[faces]
    if shape == "box":
        out = []
        for k, a in enumerate((x, y, z)):
            i, j = (k + 1) % 3, (k + 2) % 3
            b = (x, y, z)
            for side in (1, -1):
                c = np.zeros((4, 3))
                c[:, k] = side * a
                c[:, i] = np.array([-1, 1, 1, -1]) * b[i]
                c[:, j] = np.array([-1, -1, 1, 1]) * b[j] * side
                out += [c[[0, 1, 2]], c[[0, 2, 3]]]
        return np.array(out)
    a = np.linspace(0, 2 * np.pi, ROUND + 1)
    if shape in ("sphere", "ellipsoid"):
        rings = [(math.sin(b), -math.cos(b)) for b in np.linspace(0, math.pi, ROUND // 2 + 1)]
        scale = (x, x, x) if shape == "sphere" else (x, y, z)
    elif shape == "cylinder":
        rings, scale = [(0, -y), (x, -y), (x, y), (0, y)], (1, 1, 1)
    elif shape == "capsule":
        b = np.linspace(0, math.pi / 2, ROUND // 4 + 1)
        rings = [(x * math.sin(t), -y - x * math.cos(t)) for t in b] + \
                [(x * math.cos(t), y + x * math.sin(t)) for t in b]
        scale = (1, 1, 1)
    else:
        return np.zeros((0, 3, 3))                # a plane or a terrain is the ground
    ring = [np.column_stack([r * np.cos(a), r * np.sin(a), np.full(len(a), h)]) * scale for r, h in rings]
    out = []
    for lo, hi in zip(ring, ring[1:]):
        for i in range(ROUND):
            out += [[lo[i], lo[i + 1], hi[i + 1]], [lo[i], hi[i + 1], hi[i]]]
    return np.array(out)


class Skin:
    """A body's outside: each facet's middle, outward normal and area, in the body's axes."""

    def __init__(self, np, triangles):
        a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
        cross = np.cross(b - a, c - a)
        twice = np.linalg.norm(cross, axis=1)
        keep = twice > 1e-14
        self.middle = ((a + b + c) / 3)[keep]
        self.normal = cross[keep] / twice[keep, None]
        self.area = twice[keep] / 2

    def only(self, keep):
        self.middle, self.normal, self.area = self.middle[keep], self.normal[keep], self.area[keep]

    def drag(self, np, rot, at, com, v, w, air, density, coefficient):
        """(force, torque about *com*), world: on every facet that moves into the air, the pressure
        of the flow's part across it, 1/2 rho C u^2. *air*: a velocity, or a function of the
        facets' places that gives one each."""
        p = self.middle @ rot.T + at
        n = self.normal @ rot.T
        flow = np.asarray(air(p) if callable(air) else air, dtype=float)
        past = flow - (v + np.cross(w, p - com))
        into = np.minimum(np.einsum("ij,ij->i", past, n), 0.0)
        f = -(0.5 * density * coefficient * into ** 2 * self.area)[:, None] * n
        return f.sum(axis=0), np.cross(p - com, f).sum(axis=0)


def heights(np, given, size_m, high_m, cells, folder):
    """A terrain's heights in m, rows along +Y from the -Y edge and columns along +X: from a function
    of (x, y), an array laid the same way, or a picture (its top is +Y, black 0 and white *high_m*)."""
    wide, deep = size_m
    if callable(given):
        x, y = np.linspace(-wide / 2, wide / 2, cells), np.linspace(-deep / 2, deep / 2, cells)
        z = np.array([[float(given(float(a), float(b))) for a in x] for b in y])
    elif isinstance(given, (str, os.PathLike)):
        if high_m is None:
            raise ValueError("terrain: a picture of heights needs `high_m`, how high its white is")
        z = picture(np, given, folder, grey=True)[::-1] * float(high_m)
    else:
        z = np.array(given, dtype=float)
    if z.ndim != 2 or min(z.shape) < 2 or not np.all(np.isfinite(z)):
        raise ValueError("terrain: the heights are rows and columns of finite numbers, two or more each way")
    return z
