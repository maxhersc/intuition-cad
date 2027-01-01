"""A world, `worlds/<name>.py`, to take apart. Every function in it is ordinary MuJoCo and numpy: change
any of it, or write something else. It works as it is, around any design that stands free. (An agent
is given this text by `simulate`, motion, args {"help": "world"}; tests/test_dyn_world.py runs it.)

Axes: X and Y level, Z up; m, kg, s, N, rad."""
import mujoco
import numpy as np

MOTION = {"duration_s": 2.0, "dt_s": 0.002, "base": "table"}         # DESIGN = "parts/<name>.py" ties it to one
WIND = np.array([0.0, 6.0, 0.0])                                     # m/s


# ── the ground: any function of (x, y), or a picture of heights ─────────────

def height(x, y):
    return 0.05 * np.sin(1.5 * x) * np.cos(1.2 * y)


def ground(w, size=6.0, cells=161):
    x, y = np.meshgrid(np.linspace(-size, size, cells), np.linspace(-size, size, cells))
    z = height(x, y)                         # from a picture: np.asarray(Image.open(w.file("hills.png")))[::-1]
    low, rise = float(z.min()), float(np.ptp(z))
    w.spec.add_hfield(name="hills", nrow=cells, ncol=cells, userdata=((z - low) / rise).ravel().tolist(),
                      size=[size, size, rise, 0.2])              # first row at -Y
    g = w.spec.worldbody.add_geom(name="ground", type=mujoco.mjtGeom.mjGEOM_HFIELD, hfieldname="hills",
                                  pos=[0, 0, low], friction=[0.9, 0.005, 0.0001])
    floor = w.spec.geom("table")             # the flat floor every run starts with: out of the way
    floor.contype = floor.conaffinity = 0
    floor.rgba = [0, 0, 0, 0]
    return g


# ── pictures, on anything ───────────────────────────────────────────────────

def paper(w, geom, rgb, repeat=(1, 1), every_metre=False):
    """Lay a picture [rows, columns, 3] of 0..255 on a geom: cameras, rays and the page all see it."""
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    name = f"{geom.name}_picture"
    t = w.spec.add_texture(name=name, type=mujoco.mjtTexture.mjTEXTURE_2D, nchannel=3,
                           width=rgb.shape[1], height=rgb.shape[0])
    t.data = rgb.tobytes()
    m = w.spec.add_material(name=name, texrepeat=repeat, texuniform=every_metre)
    m.textures[int(mujoco.mjtTextureRole.mjTEXROLE_RGB)] = name
    geom.material = name


def turf():
    y, x = np.mgrid[0:512, 0:512] / 512 * 2 * np.pi
    shade = 120 + 25 * np.sin(9 * x + 2 * np.sin(5 * y)) * np.cos(7 * y)
    rgb = np.dstack([0.55 * shade, 0.8 * shade, 0.4 * shade])
    rgb[:, 250:262] = 235                     # a white line along Y, for something to follow
    return rgb                               # a photograph: np.asarray(Image.open(w.file("lawn.jpg")).convert("RGB"))


def evening(way):
    """The sky as a colour for each direction. A photograph is as good: w.sky = an array [rows, 2 rows, 3]."""
    up = np.clip(way[:, 2:], 0, 1)
    sun = np.exp(60 * (way @ [0.94, 0.20, 0.28] - 1))[:, None]
    far = np.array([0.95, 0.62, 0.42]) * (1 - up) ** 3 + np.array([0.20, 0.35, 0.65]) * (1 - (1 - up) ** 3)
    return np.where(way[:, 2:] < 0, [0.35, 0.33, 0.30], np.clip(far + sun * [1, 0.9, 0.6], 0, 1))


# ── what acts on a surface: wind with a lee, and water ──────────────────────

def blow(w, part, wind, density=1.2, coefficient=1.2):
    """A pressure on every facet that meets the air, and none in the lee of anything."""
    s = w.surface(part, size_m=0.06)          # smaller: a finer lee, and slower
    into = -((wind - s.velocities) * s.normals).sum(axis=1)          # speed onto each facet
    k = np.flatnonzero(into > 0)
    up_wind = w.rays(s.points[k] + 2e-3 * s.normals[k], -wind, reach=5.0, design=True)
    k = k[up_wind["geom"] < 0]
    press = 0.5 * density * coefficient * into[k] ** 2 * s.areas[k]
    w.push(part, -press[:, None] * s.normals[k], at=s.points[k])
    return float(press.sum())


def float_in(w, part, level, density=1000.0, drag=1.0):
    """Water below *level*: its weight pushes on every wet facet, and slows it."""
    s = w.surface(part, size_m=0.02)
    deep = np.maximum(level - s.points[:, 2], 0.0)
    speed = (s.velocities * s.normals).sum(axis=1)
    press = density * np.linalg.norm(w.gravity) * deep + np.where(
        deep > 0, 0.5 * density * drag * speed * np.abs(speed), 0.0)
    w.push(part, -(press * s.areas)[:, None] * s.normals, at=s.points)


# ── the hooks ───────────────────────────────────────────────────────────────

def build(w):
    paper(w, ground(w), turf(), repeat=(6, 6))
    w.sky = evening
    w.gravity = w.arg("gravity", 9.80665)                # a number, or a vector; any hook may change it
    wall = w.spec.worldbody.add_geom(name="wall", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.6, 0.03, 0.4],
                                     pos=[0.6, -0.8, 0.35], rgba=[0.6, 0.3, 0.2, 1])
    wall.friction[0] = 0.7
    w.place((0, 0, 1000 * (height(0, 0) + 0.05)))
    first = w.parts[0]
    w.sensor("down", lambda: eye(w, first), rate_hz=100, delay_s=0.01,
             about="brightness of one point of the ground under the design; no light or shadow")
    w.note("wind: a stated pressure coefficient and a lee that ends at 5 m; no wake, suction or gusts")


def eye(w, part):
    hit = w.ray(w.at(part), (0, 0, -1))
    return (hit.brightness if hit else 0.0) + w.rng.normal(0, 0.02)


def step(w):
    gust = WIND * w.arg("wind", 1.0) * (1 + 0.3 * np.sin(4 * w.t))
    if gust.any():
        w.log("wind_n", sum(blow(w, p, gust) for p in w.parts))
    if w.arg("water_m") is not None:
        for p in w.parts:
            float_in(w, p, w.arg("water_m"))


def finish(w):
    part = w.parts[0]
    x, y, z = w.at(part)
    w.check("still on the ground", z > height(x, y) - 0.05, f"{part} is at {x:.2f}, {y:.2f}, {z:.2f} m")
    return {"moved_m": float(np.hypot(x, y))}
