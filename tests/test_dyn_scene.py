"""Where a picture lies on a thing of a world, for a design's own cameras and for the page
(`kernel/athena_kernel/dyn_scene.py`), against MuJoCo's own renderer, which is the reference.

Each shape wears a picture that is nowhere the same twice and repeats without a step, so a rendered pixel
says where on the picture it came from. The same rays are cast here, and the colours must be the
renderer's. Pixels at an edge are mixed by the renderer, so a few may differ.

Without OpenGL those checks are said to be left out, and the page's triangles are still held to the rays.
SKIPS when mujoco is not installed."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from _harness import ROOT, check, report, section

def opengl():
    """Whether MuJoCo can draw here, asked in a process of its own: a failed start can end one."""
    for how in ([os.environ["MUJOCO_GL"]] if os.environ.get("MUJOCO_GL") else
                ["egl", "osmesa"] if sys.platform.startswith("linux") else [""]):
        env = {**os.environ, **({"MUJOCO_GL": how} if how else {})}
        code = ("import mujoco\nm = mujoco.MjModel.from_xml_string('<mujoco><worldbody><light pos=\"0 0 3\"/><geom size=\".3\"/>"
                "</worldbody></mujoco>')\nd = mujoco.MjData(m)\nmujoco.mj_forward(m, d)\nr = mujoco.Renderer(m, 32, 32)\n"
                "r.update_scene(d)\nassert r.render().max() > 0")
        try:
            if subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, timeout=60).returncode == 0:
                return how
        except subprocess.TimeoutExpired:
            pass
    return None


how = opengl()              # MuJoCo reads the variable as it is imported
if how:
    os.environ["MUJOCO_GL"] = how

try:
    import mujoco
    import numpy as np
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

_spec = importlib.util.spec_from_file_location("athena_dyn_scene", Path(ROOT) / "kernel/athena_kernel/dyn_scene.py")
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

N, PX = 256, 128
GEOM, TEX = mujoco.mjtGeom, mujoco.mjtTexture
RAMP = np.zeros((N, N, 3), np.uint8)
RAMP[:, :, 0], RAMP[:, :, 1] = np.arange(N)[None, :], np.arange(N)[:, None]
_turn = (np.arange(N) + .5) / N * 2 * np.pi
WAVE = np.zeros((N, N, 3), np.uint8)                # the same with no step at its edges
WAVE[:, :, 0], WAVE[:, :, 1] = 128 + 120 * np.sin(_turn)[None, :], 128 + 120 * np.cos(_turn)[None, :]
WAVE[:, :, 2] = 128 + 120 * np.cos(_turn - 1)[:, None]
SIX = np.concatenate([np.dstack([RAMP[:, :, 0], RAMP[:, :, 1], np.full((N, N), 40 * (i + 1), np.uint8)])
                      for i in range(6)])
V = [-.5, -.3, 0, .5, -.3, 0, .5, .3, 0, -.5, .3, 0, 0, 0, -.2]
F = [0, 1, 2, 0, 2, 3, 1, 0, 4, 2, 1, 4, 3, 2, 4, 0, 3, 4]
OWN = dict(usertexcoord=[0, 0, .5, 0, .5, 1, 0, 1, .2, .2], userfacetexcoord=F)
EYES = ((1, -.7, .8), (-1, .6, .3), (.4, .5, -1))


def model(kind, size, rep=(1, 1), uniform=0, six=False, mesh=None):
    s = mujoco.MjSpec()
    for k in ("ambient", "diffuse", "specular"):
        setattr(s.visual.headlight, k, [0, 0, 0])
    t = s.add_texture(name="t", type=TEX.mjTEXTURE_CUBE if six else TEX.mjTEXTURE_2D, width=N,
                      height=N * (6 if six else 1), nchannel=3)
    t.data = (SIX if six else WAVE).tobytes()
    m = s.add_material(name="m", emission=1, specular=0, shininess=0, texuniform=uniform, texrepeat=rep)
    m.textures[int(mujoco.mjtTextureRole.mjTEXROLE_RGB)] = "t"
    more = {}
    if kind == "HFIELD":
        x, y = np.meshgrid(np.linspace(-1, 1, 9), np.linspace(-1, 1, 7))
        s.add_hfield(name="h", nrow=7, ncol=9, userdata=(x * x + .5 * y * y).ravel().tolist(), size=[*size[:2], .1, .1])
        more["hfieldname"] = "h"
    elif kind == "MESH":
        s.add_mesh(name="me", uservert=V, userface=F, **(mesh or {}))
        more["meshname"] = "me"
    else:
        more["size"] = size
    s.worldbody.add_geom(type=getattr(GEOM, "mjGEOM_" + kind), material="m", **more)
    return s.compile()


def rays(m, eye, look, colour):
    """Directions of every pixel, and where each meets the one geom: (row, distance, colours here)."""
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    eye = np.array(eye, float)
    eye *= 2.2 / np.linalg.norm(eye)
    f = -eye / np.linalg.norm(eye)
    right = np.cross(f, [0, 0, 1])
    right /= np.linalg.norm(right)
    up, half = np.cross(right, f), np.tan(np.radians(45) / 2)
    at = (np.arange(PX) + .5) / PX * 2 - 1
    way = (f + at[None, :, None] * half * right - at[:, None, None] * half * up).reshape(-1, 3)
    way /= np.linalg.norm(way, axis=1, keepdims=True)
    geom, dist, n = np.zeros(len(way), np.int32), np.zeros(len(way)), np.zeros(3 * len(way))
    mujoco.mj_multiRay(m, d, eye, way.reshape(-1), None, 1, -1, geom, dist, n, len(way), 50.0)
    hit = dist > 0
    rot = d.geom_xmat[0].reshape(3, 3)
    p, n = (eye + way * dist[:, None] - d.geom_xpos[0]) @ rot, n.reshape(-1, 3) @ rot
    got = np.zeros((len(way), 3))
    got[hit] = colour(look, p[hit], n[hit])
    return d, eye, f, hit, p, n, got


def rendered(m, d, eye, f):
    r = mujoco.Renderer(m, PX, PX)
    cam = mujoco.MjvCamera()
    cam.type, cam.distance = 0, float(np.linalg.norm(eye))
    cam.azimuth, cam.elevation = np.degrees(np.arctan2(f[1], f[0])), np.degrees(np.arcsin(f[2]))
    r.update_scene(d, cam)
    out = r.render().astype(float) / 255
    r.close()
    return out.reshape(-1, 3)


def inside(hit):
    """Pixels whose neighbours all met the thing too: not on its outline."""
    h = np.pad(hit.reshape(PX, PX), 1)
    return (h[1:-1, 1:-1] & h[:-2, 1:-1] & h[2:, 1:-1] & h[1:-1, :-2] & h[1:-1, 2:]).reshape(-1)


CASES = [(k, s, False, None) for k, s in (
    ("PLANE", [.5, .3, .1]), ("PLANE", [0, 0, .1]), ("PLANE", [0, .3, .1]), ("BOX", [.5, .3, .2]), ("SPHERE", [.5, 0, 0]),
    ("ELLIPSOID", [.5, .3, .2]), ("CYLINDER", [.4, .3, 0]), ("CAPSULE", [.3, .3, 0]), ("HFIELD", [.5, .3, 0]),
    ("MESH", None))] + [("MESH", None, False, OWN)] + [(k, s, True, None) for k, s in (
        ("BOX", [.5, .3, .2]), ("SPHERE", [.5, 0, 0]), ("CYLINDER", [.4, .3, 0]), ("MESH", None))]

section("A design's camera sees the picture where MuJoCo's renderer puts it" if how is not None else
        "NO OpenGL HERE: not compared with MuJoCo's renderer")
for kind, size, six, mesh in CASES:
    worst = []
    for rep, uniform in (((1, 1), 0), ((1, 1), 1), ((1.4, 1.2), 0), ((2, 1.5), 1)):
        if how is None or (six and rep != (1, 1)):
            continue
        m = model(kind, size, rep, uniform, six, mesh)
        for eye in EYES:
            if kind == "PLANE" and eye[2] < 0:
                continue
            look = S.Look(np, m)
            d, at, f, hit, p, n, got = rays(m, eye, look, lambda k, a, b: k.colour(0, a, b))
            far = np.linalg.norm(p[:, :2], axis=1) < 1.2
            on = inside(hit) & far
            want = rendered(m, d, at, f)
            off = np.abs(got - want)[on].max(axis=1)
            worst.append((round(float((off > .15).mean()), 2), rep, uniform, eye))
    if worst:
        name = f"{kind.lower()}{' without end' if size and 0 in size[:2] and kind == 'PLANE' else ''}" \
               f"{', its own coordinates' if mesh else ''}{', six pictures' if six else ''}"
        check(f"{name}: at each of {len(worst)} sizes and sides", max(w[0] for w in worst) < .1, sorted(worst)[-4:])

section("The page draws the same")
for kind, size, six, mesh in CASES:
    if size == [0, .3, .1]:
        continue
    m = model(kind, size, (2, 1.5), 1, six, mesh)
    look = S.Look(np, m)
    made = look.papered(0, 3.0)
    corner, uv = made["v"], made["uv"]
    f = made.get("f", np.arange(len(corner)).reshape(-1, 3))
    rng = np.random.default_rng(1)
    w = rng.dirichlet([4, 4, 4], len(f))
    at = np.einsum("ij,ijk->ik", w, corner[f])
    way = np.cross(corner[f][:, 1] - corner[f][:, 0], corner[f][:, 2] - corner[f][:, 0])
    way /= np.linalg.norm(way, axis=1, keepdims=True)
    drawn = np.einsum("ij,ijk->ik", w, uv[f])
    seen = S.sample(np, look.texture(0), drawn[:, 0], 1 - drawn[:, 1])
    off = np.abs(seen - look.colour(0, at, way)).max(axis=1)
    check(f"{kind.lower()}{', its own coordinates' if mesh else ''}{', six pictures' if six else ''}: "
          f"{len(f)} triangles, each where a ray says", (off > .06).mean() < .06,
          (round(float((off > .06).mean()), 3), round(float(np.median(off)), 4)))

section("The sky")
s = mujoco.MjSpec()
t = s.add_texture(name="t", type=TEX.mjTEXTURE_SKYBOX, width=N, height=6 * N, nchannel=3)
t.data = SIX.tobytes()
s.worldbody.add_geom(size=[.001, 0, 0])
m = s.compile()
look = S.Look(np, m)
ends = np.array([[1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1], [0, -1, 0], [0, 1, 0]], float)
check("a skybox's six pictures are right, left, up, down, front, back, with the front to -Y",
      [round(float(c[2]) * 255 / 40) for c in look.sky(ends)] == [1, 2, 3, 4, 5, 6], look.sky(ends).tolist())
if how is not None:
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    bad = []
    for az, el in ((20, 10), (100, -30), (190, 50), (290, 0)):
        r = mujoco.Renderer(m, PX, PX)
        cam = mujoco.MjvCamera()
        cam.type, cam.distance, cam.azimuth, cam.elevation = 0, .01, az, el
        r.update_scene(d, cam)
        g = r.scene.camera[0]
        f, up = np.array(g.forward, float), np.array(g.up, float)
        at, top = (np.arange(PX) + .5) / PX * 2 - 1, g.frustum_top / g.frustum_near
        way = (f + at[None, :, None] * top * np.cross(f, up) - at[:, None, None] * top * up).reshape(-1, 3)
        bad.append(float((np.abs(look.sky(way) - r.render().reshape(-1, 3) / 255).max(axis=1) > .05).mean()))
        r.close()
    check("and every direction between is the renderer's", max(bad) < .1, bad)
u, v = S.panorama(np, ends)
check("a panorama's middle is +X, a quarter in from its left +Y, its top up",
      abs(u[0] - .5) < 1e-9 and abs(u[5] - .25) < 1e-9 and v[2] < 1e-9 and abs(v[3] - 1) < 1e-9, (u.tolist(), v.tolist()))

section("Outsides")
for kind, size, want in (("box", (.5, .3, .2), 2 * (1 * .6 + 1 * .4 + .6 * .4)), ("sphere", (.5, 0, 0), np.pi),
                         ("cylinder", (.4, .3, 0), 2 * np.pi * .4 * .6 + 2 * np.pi * .16),
                         ("capsule", (.3, .3, 0), 2 * np.pi * .3 * .6 + 4 * np.pi * .09)):
    t, n = S.triangles(np, kind, size)
    c = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    fine = S.finer(np, t, .05)
    d = np.linalg.norm(np.cross(fine[:, 1] - fine[:, 0], fine[:, 2] - fine[:, 0]), axis=1)
    check(f"a {kind}'s is closed, faces out, and is as large cut finer",
          abs(np.linalg.norm(c, axis=1).sum() / 2 / want - 1) < .01 and np.abs(c.sum(axis=0)).max() < 1e-9
          and (np.einsum("ij,ij->i", c, t.mean(axis=1)) > 0).all() and (np.einsum("ij,ij->i", c, n[:, 0]) > 0).all()
          and abs(d.sum() - np.linalg.norm(c, axis=1).sum()) < 1e-9
          and np.linalg.norm(fine - np.roll(fine, -1, 1), axis=2).max() <= .05, np.linalg.norm(c, axis=1).sum() / 2)

raise SystemExit(report(min_checks=36 if how is not None else 20))
