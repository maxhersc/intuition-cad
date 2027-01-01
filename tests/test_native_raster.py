"""The native renderer loops (`native/src/raster.rs`) draw what numpy draws.

`render._visible`, the depth pictures and the light of `photo.Lights`, and the
backdrop and tone curve of `photo.draw` have a Rust path beside the numpy one,
which is the reference. A picture that came out differently only on machines
with the library built would be seen by nobody, so both run here on the same
arrays: the rasteriser and the plain pictures byte for byte, the lit ones within
`MAX_PIXELS`/`MAX_LEVELS` (numpy's dot products go through BLAS and its `pow`
through SIMD, which round the last bit their own way), and no answer depends on
the number of threads.

Needs numpy and Pillow (the kernel's Python) but no FreeCAD. SKIPS when the
library is not built (`cargo build --release` in `native/`).
"""
import math
import os
import sys
import types

from _harness import check, report, section
from _tet_box import kernel_module, need_scipy

need_scipy()

os.environ.pop("AI_CAD_NATIVE", None)
native = kernel_module("native")
if native.load() is None:
    print("SKIP: the native library is not built (cargo build --release in native/)")
    print("RESULT: ALL PASSED (0 checks, skipped)")
    raise SystemExit(0)

import numpy as np  # noqa: E402

# the renderers import FreeCAD's side of the kernel, which nothing drawn here uses
for name in ("mesh", "model", "opcache"):
    sys.modules.setdefault(f"athena_kernel.{name}", types.ModuleType(f"athena_kernel.{name}"))
    setattr(sys.modules["athena_kernel"], name, sys.modules[f"athena_kernel.{name}"])
raster = kernel_module("raster_native")
render = kernel_module("render")
photo = kernel_module("photo")

#: pixels of a lit picture that may differ at all, and by how many of 255 levels
MAX_PIXELS, MAX_LEVELS = 120, 16
check("the library has the renderer's functions", raster._library() is not None)


def numpy_only(work):
    os.environ["AI_CAD_NATIVE"] = "0"
    try:
        return work()
    finally:
        os.environ.pop("AI_CAD_NATIVE")


def threaded(count, work):
    os.environ["AI_CAD_NATIVE_THREADS"] = str(count)
    try:
        return work()
    finally:
        os.environ.pop("AI_CAD_NATIVE_THREADS")


def ball(centre, radius, n=24):
    """A closed sphere as `mesh.shape_mesh`'s lists, with rings as edge lines."""
    points, normals, triangles, lines = [], [], [], []
    for i in range(n + 1):
        a = math.pi * i / n
        for j in range(n):
            b = 2 * math.pi * j / n
            d = (math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a))
            normals.append(d)
            points.append(tuple(c + radius * v for c, v in zip(centre, d)))
    for i in range(n):
        for j in range(n):
            p, q = i * n + j, i * n + (j + 1) % n
            triangles += [(p, p + n, q), (q, p + n, q + n)]
    lines.append([points[n // 2 * n + j % n] for j in range(n + 1)])
    return points, normals, triangles, lines


def slab(x, y, z, w, d, h):
    points, normals, triangles = [], [], []
    for axis in range(3):
        for side in (0, 1):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            corners = []
            for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                p = [0, 0, 0]
                p[axis], p[u], p[v] = side, a, b
                corners.append((x + p[0] * w, y + p[1] * d, z + p[2] * h))
            if not side:
                corners.reverse()
            k = len(points)
            points += corners
            normal = [0, 0, 0]
            normal[axis] = 1 if side else -1
            normals += [tuple(normal)] * 4
            triangles += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
    return points, normals, triangles, [[points[0], points[1], points[2]]]


section("the rasteriser")
rng = np.random.default_rng(7)
screen = rng.uniform(-60, 500, (900, 3))
screen[::17] = np.round(screen[::17])                       # corners on pixel edges
tris = rng.integers(0, 900, (1500, 3))
tris[5] = tris[4]                                           # the same twice: a tie
tris[6] = (3, 3, 9)                                         # no area
scene = types.SimpleNamespace(triangles=tris, closed=rng.random(1500) < 0.5)
for kind in (np.float64, np.float32):
    s = screen.astype(kind)
    deep = float(s[:, 2].min()), float(s[:, 2].max())
    want = numpy_only(lambda: render._visible(s, scene, (400, 430), deep))[0]
    got = raster.visible(s, tris, scene.closed, (400, 430), deep)
    check(f"{kind.__name__}: every pixel is numpy's", got is not None and np.array_equal(got, want)
          and want.any(), None if got is None else int((got != want).sum()))
    bits = len(tris).bit_length()
    unit = render._visible(s, scene, (400, 430), deep)[2]
    under = rng.uniform(*deep, len(want)).astype(np.float32)
    for u in (None, under):
        ref = ((want >> bits) - (1 << (60 - bits))) / unit + deep[0]
        ref = np.where(want == 0, -np.inf, ref).astype(np.float32)
        ref = ref if u is None else np.maximum(ref, u)
        d = raster.depth(want, bits, unit, deep[0], u)
        check(f"{kind.__name__}: the depth picture is numpy's ({'alone' if u is None else 'over'})",
              d is not None and np.array_equal(d, ref))
bad = tris.copy()
bad[0, 0] = 5000
check("a triangle naming no point is left to numpy",
      raster.visible(screen, bad, scene.closed, (40, 40), (0.0, 1.0)) is None)
check("so is an array of the wrong shape",
      raster.visible(screen.ravel(), tris, scene.closed, (40, 40), (0.0, 1.0)) is None
      and raster.visible(screen, tris, scene.closed[:-1], (40, 40), (0.0, 1.0)) is None)

section("the light")
meshes = [render._arrays(m) for m in (ball((0, 0, 14), 12), slab(-30, -30, -4, 60, 60, 4),
                                      slab(8, -20, 0, 10, 10, 30))]
camera = photo.frame(np.concatenate([m[0] for m in meshes]), size=(480, 320))
quality = photo.Quality(2, 16, 8, 256)
scene = render._Scene(meshes, [(0, 0, 0)] * 3)
fast = photo.Lights(scene, camera, quality)
slow = numpy_only(lambda: photo.Lights(scene, camera, quality))
check("every depth picture is numpy's", all(np.array_equal(a.depth, b.depth)
                                            for a, b in zip(fast.maps, slow.maps)))
pick = rng.integers(0, len(scene.points), 30000)
points = (scene.points[pick] + rng.normal(0, 0.4, (30000, 3))).astype(np.float32)
normals = scene.normals[pick].astype(np.float32)
want = numpy_only(lambda: slow.at(points, normals))
got = raster.light(points, normals, fast.table, 16, 8)
check("the light is answered", got is not None)
for name, a, b in zip(("sky", "key", "rim"), got or want, want):
    off = np.abs(a - b)
    print(f"   {name}: {int((off > 1e-5).sum())} of {len(off)} points apart, at most {off.max():.2g}")
    check(f"{name}: numpy's but for a sample on a shadow's edge",
          (off > 1e-5).mean() < 0.002 and off.max() < 0.4 and b.max() > 0.3)
one, four = (threaded(n, lambda: raster.light(points, normals, fast.table, 16, 8))
             for n in (1, 4))
check("one thread and four give the same light",
      all(np.array_equal(a, b) for a, b in zip(one, four)))
check("points that are not float32 are left to numpy",
      raster.light(points.astype(float), normals, fast.table, 16, 8) is None)

section("the pictures")
looks = [photo.Look((200, 90, 60), "gloss"), photo.Look((90, 130, 200), "plastic"),
         photo.Look((180, 180, 185), "metal")]


def apart(a, b):
    off = np.abs(np.asarray(a, dtype=int) - np.asarray(b, dtype=int)).max(axis=2)
    return int((off > 0).sum()), int(off.max())


for name, options in {"with a table": {}, "no table": {"floor": False, "backdrop": "dark"},
                      "one sample a pixel": {"quality": photo.Quality(1, 16, 8, 256)}}.items():
    args = {"quality": quality, **options}
    a = numpy_only(lambda: photo.draw(meshes, looks, camera, **args))
    b = photo.draw(meshes, looks, camera, **args)
    n, levels = apart(a, b)
    print("  ", name, n, "pixels apart, at most", levels)
    check(f"{name}: the photo is numpy's within {MAX_PIXELS} pixels",
          n <= MAX_PIXELS and levels <= MAX_LEVELS and len(np.unique(np.asarray(a))) > 100, (n, levels))
    same = [threaded(t, lambda: photo.draw(meshes, looks, camera, **args)).tobytes()
            for t in (1, 3)]
    check(f"{name}: the same picture on any number of threads", same[0] == same[1] == b.tobytes())
drawn = render._Scene(meshes, [(200, 90, 60), (90, 130, 200), (180, 180, 185)])
for view in ("iso", "front", "top"):
    a = numpy_only(lambda: render._draw(drawn, render.VIEWS[view], (640, 480), 2))[0]
    b = render._draw(drawn, render.VIEWS[view], (640, 480), 2)[0]
    check(f"the {view} drawing is byte for byte numpy's", a.tobytes() == b.tobytes(), apart(a, b))
raise SystemExit(report(min_checks=23))
