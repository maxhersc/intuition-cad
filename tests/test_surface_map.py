"""`surface_map.py` with no FreeCAD: a pressure or watts laid from one mesh of a surface on another
keep their totals, stay on their own side of a thin plate, and stay even where they were even."""
from _harness import check, report, section
from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

sm = kernel_module("surface_map")


def plate(n, m, size=(200.0, 100.0), tall=2.0, up=(0, 0, 1)):
    x, y = np.meshgrid((np.arange(n) + 0.5) * size[0] / n, (np.arange(m) + 0.5) * size[1] / m, indexing="ij")
    top = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, tall)])
    way = np.tile(np.array(up, float), (x.size, 1))
    return {"centres": np.vstack([top, top * [1, 1, 0]]), "normals": np.vstack([way, -way]),
            "areas": np.full(2 * x.size, size[0] * size[1] / n / m)}


def ball(n, r=50.0, squash=1.0):
    """Even spots on a sphere, each with its share of it."""
    i = np.arange(n) + 0.5
    z, a = 1 - 2 * i / n, np.pi * (1 + 5 ** 0.5) * i
    way = np.column_stack([np.sqrt(1 - z ** 2) * np.cos(a), np.sqrt(1 - z ** 2) * np.sin(a), z])
    return {"centres": r * way * [1, 1, squash], "normals": way, "areas": np.full(n, 4 * np.pi * r ** 2 / n)}


def stairs(cell, r=50.0):
    """The faces of the box cells whose middles lie in a ball."""
    k = int(r / cell) + 2
    mid = (np.arange(-k, k) + 0.5) * cell
    inside = (mid[:, None, None] ** 2 + mid[None, :, None] ** 2 + mid[None, None] ** 2) < r * r
    c, n = [], []
    for a in range(3):
        for step in (1, -1):
            hit = np.argwhere(inside & ~np.roll(inside, -step, a))
            way = np.zeros(3)
            way[a] = step
            c.append(mid[hit] + way * cell / 2)
            n.append(np.tile(way, (len(hit), 1)))
    c, n = np.vstack(c), np.vstack(n)
    return {"centres": c, "normals": n, "areas": np.full(len(c), cell ** 2)}


section("totals, on meshes finer and coarser than the faces")
rng = np.random.default_rng(1)
for name, faces, tris in (("box cells on a ball", stairs(5.0), ball(3000)), ("  ...a coarse mesh", stairs(3.0), ball(200)),
                          ("  ...a fine one", stairs(10.0), ball(20000)), ("a plate", plate(40, 20), plate(33, 9))):
    f = rng.normal(0, 1, faces["centres"].shape) + faces["normals"]
    got, said = sm.Map(faces, tris).force(f)
    m = np.cross(faces["centres"], f).sum(0)
    check(f"{name}: force and moment are the faces' own", np.allclose(got.sum(0), f.sum(0), atol=1e-8)
          and np.allclose(np.cross(tris["centres"], got).sum(0), m, atol=1e-6) and said["force_off_n"] < 1e-8, said)
    q = rng.random(len(f))
    check("  ...and so are watts", abs(sm.Map(faces, tris).carry(q).sum() - q.sum()) < 1e-9 * q.sum())

faces, tris = stairs(5.0), ball(3000)
got, said = sm.Map(faces, tris).force(-faces["normals"], [1e3, 0, 5e3], [10, 20, 30])
check("a total and a moment known better than the faces' own are the ones kept", np.allclose(got.sum(0), [10, 20, 30])
      and np.allclose(np.cross(tris["centres"], got).sum(0), [1e3, 0, 5e3]), said)

section("where it lands")
faces, tris = plate(40, 20), plate(66, 34)
half = len(faces["areas"]) // 2
f = -faces["normals"] * faces["areas"][:, None] * np.where(np.arange(2 * half) < half, 3.0, 1.0)[:, None]
got, said = sm.Map(faces, tris).force(f)
p = -(got * tris["normals"]).sum(1) / tris["areas"]
top = len(p) // 2
print(f"   even pressures of 3 and 1 on a 2 mm plate: {p[:top].min():.4f} to {p[:top].max():.4f}, "
      f"{p[top:].min():.4f} to {p[top:].max():.4f}")
check("each side of a plate a fifth of a cell thick keeps its own even pressure, to 1 %",
      abs(p[:top] - 3).max() < 0.03 and abs(p[top:] - 1).max() < 0.03, (p[:top].min(), p[top:].max()))
ramp = f * (faces["centres"][:, :1] / 100)
p = -(sm.Map(faces, tris).force(ramp)[0] * tris["normals"]).sum(1) / tris["areas"]
want = tris["centres"][:, 0] / 100 * np.where(np.arange(2 * top) < top, 3.0, 1.0)
check("a pressure that rises along it still does, to a cell's width", abs(p - want).max() < 0.11, abs(p - want).max())
for cell in (10.0, 5.0, 2.5):
    faces, tris = stairs(cell), ball(3000)
    # the pressure of a stream without friction on a ball: 1 - 9/4 sin^2
    way = faces["centres"] / np.linalg.norm(faces["centres"], axis=1)[:, None]
    p = lambda w: 1 - 2.25 * (1 - w[:, 0] ** 2)             # noqa: E731
    f = -faces["normals"] * (faces["areas"] * p(way))[:, None]
    got, said = sm.Map(faces, tris).force(f)
    on = -(got * tris["normals"]).sum(1) / tris["areas"]
    off = np.sqrt(np.mean((on - p(tris["normals"])) ** 2))
    print(f"   a ball in {100 / cell:.0f} cells across: the pressure on it is {off:.3f} off (it spans 2.25), "
          f"{100 * said['put_right']:.2g} % of the force to put the moment right")
    check(f"  ...{cell:g} mm cells: under {0.025 * cell:.2g}", off < 0.025 * cell, off)

faces, outer, inner = stairs(5.0), ball(3000), ball(3000, 48.0)
shell = {k: np.concatenate([outer[k], -inner[k] if k == "normals" else inner[k]]) for k in outer}
got, _ = sm.Map(faces, shell).force(-faces["normals"] * faces["areas"][:, None])
check("a hollow ball 2 mm thick takes it all on its outside", np.abs(got[3000:]).max() == 0
      and np.linalg.norm(got[:3000], axis=1).sum() > 0.9 * outer["areas"].sum())
f = plate(40, 20)
bare = f["centres"][:, 0] < 100
got, _ = sm.Map({k: v[bare] for k, v in f.items()}, plate(66, 34)).force(-f["normals"][bare])
check("where no face lies (another body stands there) the load stops within a cell and a half",
      plate(66, 34)["centres"][np.abs(got).sum(1) > 0][:, 0].max() < 100 + 1.5 * 5)

section("a half and its mirror image")
faces = plate(10, 10)
whole, both = sm.mirrored(faces, np.tile([1.0, 2.0, 3.0], (200, 1)), 0.0, 0)
check("the forces across the plane cancel and the others double", np.allclose(both.sum(0), [0, 800, 1200])
      and whole["centres"][:, 0].min() < -100, both.sum(0).tolist())

raise SystemExit(report(min_checks=16))
