"""A CAMERA in a world (`w.camera`, docs/sim/world.md): what one would see from a place, drawn by MuJoCo's
own renderer of the very model that is being simulated, so that what is seen is what is touched: light,
shadow, pictures on things, the sky, the design itself as it is drawn (not the shapes it collides as) and
every other design. Distances and which thing is at each pixel come from the same view.

Where this computer has no OpenGL the same picture is made by rays, shaded and with no shadows, slowly,
and the answer says so.

Runs in the engine's process (`dyn_engine.py`)."""
import math
import sys


class Camera:
    """Call it for a picture now: uint8 [height, width, 3]. Everything about it may be changed at any time."""

    def __init__(self, world, name, on, at_mm, forward, up, fov_deg, width, height, film):
        self._world, self.name, self.on = world, name, on
        self.at_mm, self.forward, self.up = at_mm, forward, up
        self.fov_deg, self.width, self.height = fov_deg, int(width), int(height)
        self.hide, self.film = [], bool(film)
        self.taken = 0

    def place(self):
        """(origin, forward, right, up) now, world."""
        np, w = self._world._np, self._world
        f, u = np.asarray(self.forward, dtype=float), np.asarray(self.up, dtype=float)
        if self.on is None:
            at = np.asarray(self.at_mm, dtype=float) * 1e-3
        else:
            at, f, u = w.at(self.on, self.at_mm), w.way(self.on, f), w.way(self.on, u)
        f = f / np.linalg.norm(f)
        right = np.cross(f, u)
        if np.linalg.norm(right) < 1e-9:
            raise ValueError(f"the camera {self.name!r}: `up` is along `forward`")
        right /= np.linalg.norm(right)
        return at, f, right, np.cross(right, f)

    def __call__(self):
        return self.take("colour")

    def distances(self):
        """How far what is at each pixel is from the camera, along its forward axis, m; inf for the sky."""
        return self.take("distance")

    def things(self):
        """Which thing is at each pixel: a number into `names`, -1 for the sky."""
        return self.take("thing")

    @property
    def names(self):
        return self._world._names

    def pixel(self, point):
        """Where a point of the world (m) falls: (column, row, distance along forward), in pixels from the
        top left; outside the picture, or behind (a distance under 0), as the numbers say."""
        at, f, right, up = self.place()
        v = self._world._np.asarray(point, dtype=float) - at
        z = float(v @ f)
        k = self.width / 2 / math.tan(math.radians(self.fov_deg) / 2) / (abs(z) or 1e-12)
        return self.width / 2 + k * float(v @ right), self.height / 2 - k * float(v @ up), z

    def take(self, want):
        w = self._world
        if w.data is None:
            raise RuntimeError(f"the camera {self.name!r} sees only once the world is made: not in `build`")
        got = w._eyes().take(self, want)
        self.taken += 1
        if want == "colour":
            w._filmed(self, got)
        return got


#: Nearer than this, m, a camera sees nothing.
NEAR = 0.004


def _opengl():
    """Make sure MuJoCo has a way to draw with no window, which on Linux it is not given by itself."""
    try:
        from mujoco.rendering.classic import gl_context
    except ImportError:                         # where an earlier MuJoCo has it
        from mujoco import gl_context
    if sys.platform.startswith("linux"):
        from mujoco import egl
        gl_context.GLContext = egl.GLContext


class Eyes:
    """The renderers of a run, one for each size of picture."""

    def __init__(self, world):
        import mujoco
        self.w, self.m, self.by_size, self.why = world, world.model, {}, None
        self.hulls, self.seen = world._drawn
        self.option = mujoco.MjvOption()
        self.option.geomgroup[:] = 1
        self.sky_was = False
        # near enough for a camera an inch from something, far enough for a landscape
        self.m.vis.map.znear = NEAR / max(self.m.stat.extent, 1e-6)
        self.m.vis.map.zfar = max(2000.0 / max(self.m.stat.extent, 1e-6), 2.0)
        try:
            _opengl()
            self.renderer(64, 48)
        except Exception as exc:                # no OpenGL, and whatever else a driver says
            self.why = f"{type(exc).__name__}: {exc}".splitlines()[0][:200]
            world.note(f"this computer could not draw the cameras' pictures with OpenGL ({self.why}): they were "
                       f"made by rays, with the things' own colours shaded by their slant and no shadows")

    def renderer(self, width, height):
        import mujoco
        if (width, height) not in self.by_size:
            g = self.m.vis.global_
            g.offwidth, g.offheight = max(int(g.offwidth), width), max(int(g.offheight), height)
            self.by_size[width, height] = mujoco.Renderer(self.m, height, width, max_geom=max(2000, 4 * self.m.ngeom))
            self.sky_was = False
        return self.by_size[width, height]

    def _sky(self):
        """The world's `sky` on the skybox kept for it."""
        w, t = self.w, self.w._skybox
        if w._sky is None or t is None or self.sky_was is w._sky:
            return
        import mujoco
        m = self.m
        h, a, n = int(m.tex_height[t]), int(m.tex_adr[t]), int(m.tex_nchannel[t])
        m.tex_data[a:a + h * int(m.tex_width[t]) * n] = w._on_cube(w._sky, int(m.tex_width[t])).reshape(-1)
        for r in self.by_size.values():
            r._gl_context.make_current()
            mujoco.mjr_uploadTexture(m, r._mjr_context, t)
        self.sky_was = w._sky

    def take(self, cam, want):
        np, m = self.w._np, self.m
        at, f, right, up = cam.place()
        if self.why is not None:
            return self._by_rays(cam, want, at, f, right, up)
        r = self.renderer(cam.width, cam.height)
        self._sky()
        # (one that is made clear by its colour still wears its material: that too comes off)
        rgba, hidden = m.geom_rgba, [g for name in cam.hide for g in self.w._geoms_of(name)]
        alpha = rgba[:, 3].copy()
        rgba[self.seen, 3] = 1.0                # the design as it is drawn, and not as it collides
        rgba[self.hulls, 3] = 0.0
        rgba[hidden, 3] = 0.0
        mat = m.geom_matid[hidden].copy()
        m.geom_matid[hidden] = -1
        try:
            r.update_scene(self.w.data, scene_option=self.option)
        finally:
            rgba[:, 3] = alpha
            m.geom_matid[hidden] = mat
        near = float(m.vis.map.znear * m.stat.extent)
        half = near * math.tan(math.radians(cam.fov_deg) / 2)
        for c in r.scene.camera:
            c.pos[:], c.forward[:], c.up[:] = at, f, up
            c.frustum_center, c.frustum_width = 0.0, half
            c.frustum_top = half * cam.height / cam.width
            c.frustum_bottom = -c.frustum_top
        # (a headlight is at the eye)
        for i in range(r.scene.nlight):
            if r.scene.lights[i].headlight:
                r.scene.lights[i].pos[:], r.scene.lights[i].dir[:] = at, f
        try:
            if want == "distance":
                r.enable_depth_rendering()
                z = r.render().astype(np.float32)
                z[z > 0.98 * m.vis.map.zfar * m.stat.extent] = np.inf
                return z
            if want == "thing":
                r.enable_segmentation_rendering()
                got = r.render()
                ids = np.where(got[:, :, 1] == 5, got[:, :, 0], -1)        # mjOBJ_GEOM
                return ids.astype(np.int32)
            return r.render().copy()
        finally:
            r.disable_depth_rendering()
            r.disable_segmentation_rendering()

    def _by_rays(self, cam, want, at, f, right, up):
        np, w = self.w._np, cam.width
        h = cam.height
        half = math.tan(math.radians(cam.fov_deg) / 2)
        x = ((np.arange(w) + 0.5) / w * 2 - 1) * half
        y = (1 - (np.arange(h) + 0.5) / h * 2) * half * h / w
        v = (f + x[None, :, None] * right + y[:, None, None] * up).reshape(-1, 3)
        ways = v / np.linalg.norm(v, axis=1, keepdims=True)
        rgba, hidden = self.m.geom_rgba, [g for name in cam.hide for g in self.w._geoms_of(name)]
        alpha = rgba[hidden, 3].copy()
        rgba[hidden, 3] = 0.0
        try:                                    # (from a little before it, as a lens does)
            got = self.w.rays(at + NEAR * v, v, 1e4, design=True)
        finally:
            rgba[hidden, 3] = alpha
        if want == "distance":
            return (got["distance"] * (ways @ f) + NEAR).reshape(h, w).astype(np.float32)
        if want == "thing":
            return got["geom"].reshape(h, w).astype(np.int32)
        light = np.where(got["geom"] < 0, 1.0, 0.45 + 0.55 * np.abs(np.einsum("ij,ij->i", got["normal"], ways)))
        return (np.clip(got["colour"] * light[:, None], 0, 1) * 255).round().astype(np.uint8).reshape(h, w, 3)


def creased(np, v, f, angle_deg=35.0):
    """A normal for each corner of each triangle, [faces * 3, 3]: smooth over a curve, sharp at an edge."""
    t = v[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    size = np.linalg.norm(n, axis=1, keepdims=True)
    unit = n / np.maximum(size, 1e-30)
    _, at = np.unique(np.round(v, 7), axis=0, return_inverse=True)
    at = at.reshape(-1)[f].reshape(-1)           # each corner's point, where several are one
    face = np.repeat(np.arange(len(f)), 3)
    order = np.argsort(at, kind="stable")
    starts = np.flatnonzero(np.r_[True, np.diff(at[order]) > 0])
    counts = np.diff(np.r_[starts, len(order)])
    out, least = np.empty((len(at), 3)), math.cos(math.radians(angle_deg))
    for k in np.unique(counts):                  # the points where as many corners meet, at once
        rows = order[starts[counts == k][:, None] + np.arange(k)]           # [points, k] corners
        some = max(1, 4_000_000 // (k * k))
        for a in range(0, len(rows), some):
            part = rows[a:a + some]
            u, s = unit[face[part]], n[face[part]]
            near = np.einsum("pik,pjk->pij", u, u) >= least
            out[part] = np.einsum("pij,pjk->pik", near.astype(float), s)
    length = np.linalg.norm(out, axis=1, keepdims=True)
    return np.where(length > 1e-30, out / np.maximum(length, 1e-30), np.repeat(unit, 3, axis=0))
