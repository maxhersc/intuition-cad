"""A box of second-order tetrahedra made without gmsh, for the solvers' own tests."""
import importlib
import itertools
import os
import pathlib
import subprocess
import sys

KERNEL = pathlib.Path(__file__).resolve().parents[1] / "kernel"


def need_scipy():
    """numpy and scipy are the CAD kernel's, not the harness's: a module that needs them is
    run again by the kernel's own Python. With no kernel it SKIPS."""
    try:
        import numpy  # noqa: F401
        import scipy  # noqa: F401
        return
    except ImportError:
        pass
    import kernel_client
    found = None if os.environ.get("_TET_BOX_AGAIN") else kernel_client.find_kernel()
    if found:
        beside = pathlib.Path(found).resolve().parent
        for name in ("python", "python3", "python.exe"):
            if (beside / name).is_file():
                done = subprocess.run([str(beside / name), *sys.argv],
                                      env={**os.environ, "_TET_BOX_AGAIN": "1"})
                raise SystemExit(done.returncode)
    print("SKIP: no Python with numpy and scipy was found (they come with the CAD kernel)")
    print("RESULT: ALL PASSED (0 checks, skipped)")
    raise SystemExit(0)


def kernel_module(name):
    """`athena_kernel.<name>` with no FreeCAD (the modules that say they need none)."""
    import types
    if "athena_kernel" not in sys.modules:
        package = types.ModuleType("athena_kernel")
        package.__path__ = [str(KERNEL / "athena_kernel")]
        sys.modules["athena_kernel"] = package
    return importlib.import_module(f"athena_kernel.{name}")


def box(size, cells, region=lambda c: 1):
    """`fem.Mesh` of a box from the origin: *cells* bricks along each axis, each six
    tetrahedra; *region*(centre) numbers each brick. `tris` are the outside faces and those
    between two regions."""
    fem = kernel_module("fem")
    ids, nodes = {}, []

    def at(p):
        p = tuple(round(v, 9) for v in p)
        if p not in ids:
            ids[p] = len(nodes)
            nodes.append(p)
        return ids[p]

    def middle(a, b):
        return at([(u + v) / 2 for u, v in zip(nodes[a], nodes[b])])

    step = [s / c for s, c in zip(size, cells)]
    tets, regions, faces = [], [], {}
    for cell in itertools.product(*(range(c) for c in cells)):
        r = region([(i + 0.5) * d for i, d in zip(cell, step)])
        for order in itertools.permutations(range(3)):
            corner, path = list(cell), [tuple(cell)]
            for axis in order:
                corner[axis] += 1
                path.append(tuple(corner))
            t = [at([i * d for i, d in zip(c, step)]) for c in path]
            u, v, w = ([nodes[n][k] - nodes[t[0]][k] for k in range(3)] for n in t[1:])
            if sum(a * b for a, b in zip(u, fem.cross(v, w))) < 0:
                t[2], t[3] = t[3], t[2]
            a, b, c, d = t
            tets.append((a, b, c, d, middle(a, b), middle(b, c), middle(c, a), middle(d, a),
                         middle(d, c), middle(d, b)))
            regions.append(r)
            for f in fem.TET_FACES:
                tri = [t[k] for k in f]
                faces.setdefault(frozenset(tri), []).append((r, tri))
    tris = [(*t, middle(t[0], t[1]), middle(t[1], t[2]), middle(t[2], t[0]))
            for got in faces.values() if len({r for r, _ in got}) == 2 or len(got) == 1
            for t in [got[0][1]]]
    return fem.Mesh(nodes, tets, tris, regions=regions)


def on(mesh, axis, value):
    """The surface triangles lying on the plane axis = value."""
    return [t for t in mesh.tris if all(abs(mesh.nodes[n][axis] - value) < 1e-6 for n in t)]
