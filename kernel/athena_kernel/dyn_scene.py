"""What the things in a world LOOK like and what their outsides are, read off the compiled MuJoCo
model (`dyn_world.py`, docs/sim/world.md). Nothing here is a way to make anything: a world's file adds
meshes, height fields, textures, materials and a skybox to `w.spec` as MuJoCo has them, and this reads
what it made.

ONE RULE FOR A PICTURE. Where a texture lies on a shape is worked out here alone: a design's camera
(`World.rays`, `.look`) asks it at the points its rays meet, and the page is sent triangles with the
answer at their corners. The rule is MuJoCo's own, measured off its renderer
(tests/test_dyn_scene.py compares the two where OpenGL is there).

numpy only, and Pillow for a picture file."""
import base64
import io
import math
import struct
import zlib

#: Facets round a round thing.
ROUND = 48


# ── pictures ────────────────────────────────────────────────────────────────

def pixels(np, given):
    """An array [rows, columns(, 1, 3 or 4)] of 0..1 or 0..255, or one [r, g, b], as uint8 [.., .., 3]."""
    a = np.asarray(given)
    whole = a.dtype == np.uint8
    a = a.astype(float)
    if a.ndim == 1 and a.shape[0] in (3, 4):
        a = a[None, None, :]
    if a.ndim == 2:
        a = a[:, :, None]
    if a.ndim == 3 and a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    if a.ndim != 3 or a.shape[2] not in (3, 4) or not a.size:
        raise ValueError(f"a picture is [r, g, b] or an array [rows, columns, 3], not one of shape {a.shape}")
    a = a[:, :, :3]
    return np.clip(a * (255.0 if not whole and float(a.max()) <= 1.0 else 1.0), 0, 255).round().astype(np.uint8)


def data_uri(rgb, longest):
    """*rgb* as the page loads it: a JPEG, or a PNG when there is no Pillow or it is small. Past
    *longest* pixels a side it is thinned."""
    import numpy as np
    k = max(1, math.ceil(max(rgb.shape[:2]) / longest))
    rgb = np.ascontiguousarray(rgb[::k, ::k])
    h, w = rgb.shape[:2]
    if h * w > 65536:
        try:
            from PIL import Image
            out = io.BytesIO()
            Image.fromarray(rgb).save(out, "JPEG", quality=90)
            return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        except ImportError:
            pass

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\0" + rgb[r].tobytes() for r in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def sample(np, rgb, u, v):
    """The colours 0..1 at (u, v), v down from the first row; it repeats past its edges."""
    h, w = rgb.shape[:2]
    return rgb[np.minimum((np.mod(v, 1.0) * h).astype(int), h - 1),
               np.minimum((np.mod(u, 1.0) * w).astype(int), w - 1)] / 255.0


def panorama(np, way):
    """(u, v) of directions on a picture of everything round: its middle is +X, its left edge -X, +Y a
    quarter in from the left, its top row straight up."""
    way = way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12)
    return (0.5 - np.arctan2(way[:, 1], way[:, 0]) / (2 * np.pi),
            0.5 - np.arcsin(np.clip(way[:, 2], -1, 1)) / np.pi)


def cube(np, c, six):
    """(u, v) of directions *c* on a cube's pictures, which are stacked right, left, up, down, front,
    back when there are *six*, and else one for all."""
    k = np.argmax(np.abs(c), axis=1)
    big = np.take_along_axis(c, k[:, None], 1)[:, 0]
    low, x, y, z = big < 0, *c.T
    s = np.choose(k, [np.where(low, z, -z), x, np.where(low, -x, x)])
    t = np.choose(k, [-y, np.where(low, -z, z), -y])
    a = np.maximum(np.abs(big), 1e-12)
    s, t = 0.5 + 0.5 * s / a, np.clip(0.5 + 0.5 * t / a, 1e-4, 1 - 1e-4)
    return np.clip(s, 1e-4, 1 - 1e-4), (2 * k + low + t) / 6 if six else t


# ── the shapes ──────────────────────────────────────────────────────────────

def triangles(np, shape, size, far=None):
    """The outside of a primitive in its own axes: corners [n, 3, 3] and the normals there. *far*: how
    far an endless plane is drawn."""
    x, y, z = (float(s) for s in size)
    if shape == "plane":
        x, y = x or far, y or far
        quad = np.array([[-x, -y, 0], [x, -y, 0], [x, y, 0], [-x, y, 0]], dtype=float)
        t = quad[[[0, 1, 2], [0, 2, 3]]]
        return t, np.broadcast_to([0.0, 0.0, 1.0], t.shape)
    if shape == "box":
        t, n, half = [], [], (x, y, z)
        for k in range(3):
            i, j = (k + 1) % 3, (k + 2) % 3
            for side in (1, -1):
                c, way = np.zeros((4, 3)), np.zeros(3)
                c[:, k], way[k] = side * half[k], side
                c[:, i] = np.array([-1, 1, 1, -1]) * half[i]
                c[:, j] = np.array([-1, -1, 1, 1]) * half[j] * side
                t += [c[[0, 1, 2]], c[[0, 2, 3]]]
                n += [np.tile(way, (3, 1))] * 2
        return np.array(t), np.array(n)
    a = np.linspace(0, 2 * np.pi, ROUND + 1)
    b = np.linspace(-np.pi / 2, np.pi / 2, ROUND // 2 + 1)
    if shape in ("sphere", "ellipsoid"):
        rows = [[(math.cos(q), math.sin(q), math.cos(q), math.sin(q)) for q in b]]
        scale = (x, x, x) if shape == "sphere" else (x, y, z)
    elif shape == "cylinder":
        rows, scale = [[(0, -y, 0, -1), (x, -y, 0, -1)], [(x, -y, 1, 0), (x, y, 1, 0)],
                       [(x, y, 0, 1), (0, y, 0, 1)]], (1, 1, 1)
    elif shape == "capsule":
        rows = [[(x * math.cos(q), x * math.sin(q) + (y if q > 0 else -y), math.cos(q), math.sin(q))
                 for q in (*b[:ROUND // 4 + 1], *np.nextafter(b[ROUND // 4:], 9))]]
        scale = (1, 1, 1)
    else:
        return np.zeros((0, 3, 3)), np.zeros((0, 3, 3))
    t, n, scale = [], [], np.array(scale, dtype=float)
    cos, sin = np.cos(a), np.sin(a)
    for strip in rows:
        p = np.array([np.column_stack([r * cos, r * sin, np.full(len(a), h)]) for r, h, _, _ in strip]) * scale
        q = np.array([np.column_stack([r * cos, r * sin, np.full(len(a), h)]) for _, _, r, h in strip]) / scale
        q /= np.maximum(np.linalg.norm(q, axis=2, keepdims=True), 1e-12)
        for out, g in ((t, p), (n, q)):
            lo0, lo1, hi0, hi1 = g[:-1, :-1], g[:-1, 1:], g[1:, :-1], g[1:, 1:]
            out += [np.stack([lo0, lo1, hi1], 2).reshape(-1, 3, 3), np.stack([lo0, hi1, hi0], 2).reshape(-1, 3, 3)]
    t, n = np.concatenate(t), np.concatenate(n)
    solid = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) > 1e-15
    return t[solid], n[solid]


def finer(np, t, size):
    """Triangles cut until no side is longer than *size*. (What a corner has past its place is shared out.)"""
    while True:
        side = np.linalg.norm((t - np.roll(t, -1, axis=1))[:, :, :3], axis=2)
        big = side.max(axis=1) > size
        if not big.any():
            return t
        g, k = t[big], side[big].argmax(axis=1)
        g = np.take_along_axis(g, ((k[:, None] + np.arange(3)) % 3)[:, :, None], 1)     # its longest side first
        mid = (g[:, 0] + g[:, 1]) / 2
        t = np.concatenate([t[~big], np.stack([g[:, 0], mid, g[:, 2]], 1), np.stack([mid, g[:, 1], g[:, 2]], 1)])


def split_cube(np, t, n, scale):
    """Triangles *t* (corner normals *n*) cut where a cube's sides meet, which is where two of the
    coordinates over *scale* are as large."""
    for i, j, sign in ((0, 1, 1), (0, 1, -1), (0, 2, 1), (0, 2, -1), (1, 2, 1), (1, 2, -1)):
        side = t[:, :, i] / scale[i] - sign * t[:, :, j] / scale[j]
        side = np.where(np.abs(side) < 1e-9 * np.abs(t / scale).max(initial=1e-12), 0.0, side)
        cut = (side.max(axis=1) > 0) & (side.min(axis=1) < 0)
        if not cut.any():
            continue
        both, s = np.concatenate([t, n], axis=2)[cut], side[cut]
        # the corner that is alone on its side first (or one on the line, between the other two)
        up = np.sign(s)
        alone = np.array([next((k for k in range(3) if u[k] and u[k] * u[(k + 1) % 3] <= 0
                                and u[k] * u[(k + 2) % 3] <= 0), 0) for u in up])
        k = (alone[:, None] + np.arange(3)) % 3
        b, s = np.take_along_axis(both, k[:, :, None], 1), np.take_along_axis(s, k, 1)
        a1 = (s[:, 0] / (s[:, 0] - s[:, 1]))[:, None]
        a2 = (s[:, 0] / (s[:, 0] - s[:, 2]))[:, None]
        p, q = b[:, 0] + a1 * (b[:, 1] - b[:, 0]), b[:, 0] + a2 * (b[:, 2] - b[:, 0])
        new = np.concatenate([np.stack([b[:, 0], p, q], 1), np.stack([p, b[:, 1], b[:, 2]], 1),
                              np.stack([p, b[:, 2], q], 1)])
        big = np.linalg.norm(np.cross(new[:, 1, :3] - new[:, 0, :3], new[:, 2, :3] - new[:, 0, :3]), axis=1)
        new = new[big > 1e-9 * big.max(initial=1e-30)]
        t, n = np.concatenate([t[~cut], new[:, :, :3]]), np.concatenate([n[~cut], new[:, :, 3:]])
    return t, n


class Look:
    """The model's geoms as they look and as they are."""

    def __init__(self, np, model):
        import mujoco
        self._np, self.m, self._mj, m = np, model, mujoco, model
        G = mujoco.mjtGeom
        names = {"PLANE": "plane", "HFIELD": "heights", "SPHERE": "sphere", "CAPSULE": "capsule",
                 "ELLIPSOID": "ellipsoid", "CYLINDER": "cylinder", "BOX": "box", "MESH": "mesh"}
        kinds = {int(getattr(G, "mjGEOM_" + k)): v for k, v in names.items()}
        self.shape = [kinds.get(int(t)) for t in m.geom_type]
        self.tint()
        self.worn = {}                          # geom -> (texture, repeats, uniform)
        R = mujoco.mjtTextureRole
        for g in range(m.ngeom):
            mat = int(m.geom_matid[g])
            if mat < 0:
                continue
            tex = next((int(m.mat_texid[mat, int(r)]) for r in (R.mjTEXROLE_RGB, R.mjTEXROLE_RGBA)
                        if m.mat_texid[mat, int(r)] >= 0), -1)
            if tex >= 0 and self.shape[g]:
                self.worn[g] = tex, np.array(m.mat_texrepeat[mat], dtype=float), bool(m.mat_texuniform[mat])
        self._pixels = {}
        T = mujoco.mjtTexture
        self._cubes = {t for t in range(m.ntex) if int(m.tex_type[t]) != int(T.mjTEXTURE_2D)}
        self.skybox = next((t for t in range(m.ntex) if int(m.tex_type[t]) == int(T.mjTEXTURE_SKYBOX)), None)

    def tint(self):
        """The colour of each geom, its material's when it states none of its own."""
        np, m = self._np, self.m
        self.rgba = np.array(m.geom_rgba, dtype=float)
        plain = (m.geom_matid >= 0) & np.all(np.isclose(self.rgba, [0.5, 0.5, 0.5, 1.0]), axis=1)
        self.rgba[plain] = m.mat_rgba[m.geom_matid[plain]]

    def texture(self, t):
        """A texture as uint8 [rows, columns, 3], its first row first."""
        if t not in self._pixels:
            m, n = self.m, int(self.m.tex_nchannel[t])
            h, w, a = int(m.tex_height[t]), int(m.tex_width[t]), int(m.tex_adr[t])
            self._pixels[t] = pixels(self._np, self._np.array(m.tex_data[a:a + h * w * n], dtype=self._np.uint8)
                                     .reshape(h, w, n))
        return self._pixels[t]

    def half(self, g):
        """The half-size a texture is measured by, in the geom's own axes."""
        m, s, shape = self.m, [float(x) for x in self.m.geom_size[g]], self.shape[g]
        return self._np.array({"sphere": [s[0]] * 3, "cylinder": [s[0], s[0], s[1]], "capsule": [s[0], s[0], s[1]],
                               "heights": [float(x) for x in m.hfield_size[int(m.geom_dataid[g])][:3]]
                               if shape == "heights" else s}.get(shape, s))

    def mesh(self, g):
        m, i = self.m, int(self.m.geom_dataid[g])
        return (m.mesh_vert[m.mesh_vertadr[i]:m.mesh_vertadr[i] + m.mesh_vertnum[i]].astype(float),
                m.mesh_face[m.mesh_faceadr[i]:m.mesh_faceadr[i] + m.mesh_facenum[i]])

    def _mesh_uv(self, g):
        """The corners' own (u, v) of a mesh that has them, [faces, 3, 2]."""
        m, i = self.m, int(self.m.geom_dataid[g])
        if self.shape[g] != "mesh" or not m.mesh_texcoordnum[i]:
            return None
        a, f = int(m.mesh_texcoordadr[i]), int(m.mesh_faceadr[i])
        return m.mesh_texcoord[a:a + m.mesh_texcoordnum[i]].astype(float)[
            m.mesh_facetexcoord[f:f + m.mesh_facenum[i]]]

    def heights(self, g):
        """A height field's points [rows, columns, 3] in its own axes."""
        np, m, i = self._np, self.m, int(self.m.geom_dataid[g])
        r, c, a = int(m.hfield_nrow[i]), int(m.hfield_ncol[i]), int(m.hfield_adr[i])
        s = m.hfield_size[i]
        x, y = np.meshgrid(np.linspace(-s[0], s[0], c), np.linspace(-s[1], s[1], r))
        return np.stack([x, y, m.hfield_data[a:a + r * c].reshape(r, c) * float(s[2])], axis=2)

    # where a picture lies

    def _cube_scale(self, g):
        """What a geom's points are divided by before a cube's pictures are asked."""
        np = self._np
        a = np.maximum(self.half(g), 1e-12)
        if self.shape[g] == "mesh":                     # its points are its own, a primitive's are a unit one's
            return 1 / a if self.worn[g][2] else np.ones(3)
        return np.ones(3) if self.worn[g][2] else a

    def uv(self, g, p, n, own=None):
        """(u, v) on its texture of points *p* of a geom with normals *n*, in its own axes. *own*: a
        mesh's own coordinates there."""
        np, (tex, rep, uniform), shape, a = self._np, self.worn[g], self.shape[g], self.half(g)
        if tex in self._cubes:
            return cube(np, p / self._cube_scale(g),
                        self.texture(tex).shape[0] >= 6 * self.texture(tex).shape[1])
        endless = a[:2] <= 0
        scale = rep * (np.where(endless, 1.0, a[:2]) if uniform else 1.0)
        if own is not None:
            return own[:, 0] * scale[0], own[:, 1] * scale[1]
        q = p / np.where(a > 0, a, 1.0)
        x, y, z = q.T
        if shape in ("heights", "mesh"):                 # measured from its middle
            return 0.5 + scale[0] * x / 2, 0.5 - scale[1] * y / 2
        if shape == "plane":
            if not endless.any():
                return scale[0] * (0.5 + x / 2), scale[1] * (0.5 - y / 2)
            return (0.5 + scale[0] * (x / 2 + (0.0 if endless[0] else 0.5)),
                    0.5 + scale[1] * (-y / 2 + (0.0 if endless[1] else 0.5)))
        k = np.argmax(np.abs(n), axis=1)
        if shape == "box":
            u, v = 0.5 + np.where(k == 0, y, x) / 2, 0.5 - np.where(k == 2, y, z) / 2
        else:
            u = np.mod(np.arctan2(y, x) / (2 * np.pi), 1.0)
            if shape in ("sphere", "ellipsoid"):
                v = 0.5 - np.arcsin(np.clip(z / np.maximum(np.linalg.norm(q, axis=1), 1e-12), -1, 1)) / np.pi
            else:
                v, flat = 0.5 - z / 2, np.abs(n[:, 2]) > 1 - 1e-9
                if shape == "cylinder":
                    u, v = np.where(flat, 0.5 + x / 2, u), np.where(flat, 0.5 + y / 2, v)
                else:                                     # a capsule's ends are half balls with the picture once each
                    end = np.abs(z) > 1
                    over = np.clip((np.abs(p[:, 2]) - a[2]) / a[0], 0, 1)
                    turn = np.arcsin(over) * 2 / np.pi
                    v = np.where(end, np.where(z > 0, 1 - turn, turn), v)
        return u * scale[0], v * scale[1]

    def colour(self, g, p, n):
        """The colours 0..1 of a geom at points *p* with normals *n*, in its own axes: flat, unlit."""
        np, own = self._np, None
        if g not in self.worn:
            return np.broadcast_to(self.rgba[g, :3], (len(p), 3))
        corners = self._mesh_uv(g)
        if corners is not None:
            v, f = self.mesh(g)
            own = self._across(v[f], corners, p)
        return sample(np, self.texture(self.worn[g][0]), *self.uv(g, p, n, own)) * self.rgba[g, :3]

    def _across(self, t, values, p):
        """*values* [n, 3, k] at the corners of triangles *t*, at the points *p* on them."""
        np = self._np
        out = np.empty((len(p), values.shape[2]))
        e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        n = np.cross(e1, e2)
        d = np.maximum(np.einsum("ij,ij->i", n, n), 1e-30)
        size = np.sqrt(d)
        for i, x in enumerate(p):
            r = x - t[:, 0]
            b2 = np.einsum("ij,ij->i", np.cross(e1, r), n) / d
            b1 = np.einsum("ij,ij->i", np.cross(r, e2), n) / d
            off = np.abs(np.einsum("ij,ij->i", r, n)) / size
            outside = np.maximum.reduce([-b1, -b2, b1 + b2 - 1, np.zeros(len(t))]) * np.sqrt(size)
            k = int(np.argmin(off + outside))
            w = np.clip([1 - b1[k] - b2[k], b1[k], b2[k]], 0, 1)
            out[i] = w @ values[k] / w.sum()
        return out

    def sky(self, way):
        """The colours of the model's own skybox in world directions, or None."""
        if self.skybox is None:
            return None
        np, rgb = self._np, self.texture(self.skybox)
        c = np.column_stack([way[:, 0], way[:, 2], -way[:, 1]])
        return sample(np, rgb, *cube(np, c, rgb.shape[0] >= 6 * rgb.shape[1]))

    # as triangles

    def outside(self, g):
        """A geom's outside in its own axes: corners [n, 3, 3]. An endless plane has none."""
        np, shape = self._np, self.shape[g]
        if shape == "mesh":
            v, f = self.mesh(g)
            return v[f]
        if shape == "heights":
            p, f = self.heights(g).reshape(-1, 3), self._cells(g)
            return p[f]
        if shape is None or shape == "plane" and min(self.m.geom_size[g][:2]) <= 0:
            return np.zeros((0, 3, 3))
        return triangles(np, shape, self.m.geom_size[g])[0]

    def _cells(self, g):
        np, i = self._np, int(self.m.geom_dataid[g])
        r, c = int(self.m.hfield_nrow[i]), int(self.m.hfield_ncol[i])
        at = (np.arange(r - 1)[:, None] * c + np.arange(c - 1)).reshape(-1)
        return np.concatenate([np.column_stack([at, at + 1, at + c + 1]), np.column_stack([at, at + c + 1, at + c])])

    def papered(self, g, far):
        """A geom that wears a picture, as the page draws it: {v, n, uv, and f when corners are shared},
        v in the geom's own axes (m), uv as WebGL has it (up from the bottom row)."""
        np, shape, m = self._np, self.shape[g], self.m
        if shape == "heights" and self.worn[g][0] not in self._cubes:
            p = self.heights(g)
            dy, dx = np.gradient(p[:, :, 2], p[:, 0, 1], p[0, :, 0])
            n = np.stack([-dx, -dy, np.ones_like(dx)], axis=2).reshape(-1, 3)
            n /= np.linalg.norm(n, axis=1, keepdims=True)
            u, v = self.uv(g, p.reshape(-1, 3), n)
            return {"v": p.reshape(-1, 3), "n": n, "uv": np.column_stack([u, 1 - v]), "f": self._cells(g)}
        own = None
        if shape in ("mesh", "heights"):
            t = self.outside(g)
            face = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            n = np.repeat(face[:, None] / np.maximum(np.linalg.norm(face, axis=1), 1e-30)[:, None, None], 3, axis=1)
            own = self._mesh_uv(g)
            if shape == "mesh":
                i = int(m.geom_dataid[g])
                f = int(m.mesh_faceadr[i])
                n = m.mesh_normal[int(m.mesh_normaladr[i]) + m.mesh_facenormal[f:f + int(m.mesh_facenum[i])]].astype(float)
        else:
            t, n = triangles(np, shape, m.geom_size[g], far)
        if self.worn[g][0] in self._cubes:
            t, n = split_cube(np, t, np.array(n), self._cube_scale(g))
            if shape in ("mesh", "heights"):     # across a facet that leans, such a picture is not straight
                both = finer(np, np.concatenate([t, n], axis=2), float(np.ptp(t.reshape(-1, 3), axis=0).max()) / 12)
                t, n = both[:, :, :3], both[:, :, 3:]
        flat = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        flat = np.repeat(flat / np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-30), 3, axis=0)
        p = t.reshape(-1, 3)
        tex, rep, uniform = self.worn[g]
        if tex in self._cubes:                  # each triangle on the one side its middle looks to
            mid = np.repeat(t.mean(axis=1), 3, axis=0)
            u, v = self._on_side(g, p, mid)
        else:
            mid = np.repeat(t.mean(axis=1), 3, axis=0)         # (each corner from its triangle's side of a rim)
            u, v = self.uv(g, p + (mid - p) * 1e-7, flat, None if own is None else own.reshape(-1, 2))
            if shape in ("sphere", "ellipsoid", "cylinder", "capsule"):
                turn = float(rep[0] * (self.half(g)[0] if uniform else 1.0))
                w = u.reshape(-1, 3)
                round_ = np.abs(flat[::3, 2]) < 1 - 1e-9 if shape == "cylinder" else np.ones(len(w), dtype=bool)
                axis = np.hypot(*t[:, :, :2].reshape(-1, 2).T).reshape(-1, 3) < 1e-9 * max(1.0, abs(turn)) + 1e-12
                lead = np.where(axis, -np.inf, w).max(axis=1)         # (a corner on the axis faces nowhere)
                w = np.where(round_[:, None] & axis, lead[:, None], w)
                w = np.where(round_[:, None] & (lead[:, None] - w > turn / 2), w + turn, w)   # over the seam
                u = w.reshape(-1)
        return {"v": p, "n": n.reshape(-1, 3), "uv": np.column_stack([u, 1 - v])}

    def _on_side(self, g, p, mid):
        np, tex, scale = self._np, self.worn[g][0], self._cube_scale(g)
        c, way = p / scale, mid / scale
        rgb = self.texture(tex)
        six = rgb.shape[0] >= 6 * rgb.shape[1]
        k = np.argmax(np.abs(way), axis=1)
        big, low = np.take_along_axis(c, k[:, None], 1)[:, 0], np.take_along_axis(way, k[:, None], 1)[:, 0] < 0
        x, y, z = c.T
        s = np.choose(k, [np.where(low, z, -z), x, np.where(low, -x, x)])
        t = np.choose(k, [-y, np.where(low, -z, z), -y])
        d = np.maximum(np.abs(big), 1e-12)
        s, t = (np.clip(0.5 + 0.5 * q / d, 1e-3, 1 - 1e-3) for q in (s, t))
        return s, (2 * k + low + t) / 6 if six else t
