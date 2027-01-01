"""The flow solver's native loops (`native/src/flow.rs`, `flow_native.py`) against the numpy and
scipy they stand in for: the flow the same to the last bit on any number of threads, heat solved
with another preconditioner to the same tolerance.

SKIPS without the kernel's Python, and without the library (`cargo build --release` in `native/`).
On x86-64 numpy and scipy round as written, so equal means equal; elsewhere their compilers may
fuse a multiply and an add, and SAME is a share of the largest value."""
import os
import platform

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402
import scipy.sparse as sp  # noqa: E402

os.environ.pop("AI_CAD_NATIVE", None)
v = kernel_module("voxel_flow")
fn = kernel_module("flow_native")
lib = fn.library()
if lib is None:
    print("SKIP: the native library is not built (cargo build --release in native/)")
    print("RESULT: ALL PASSED (0 checks, skipped)")
    raise SystemExit(0)

SAME = 0.0 if platform.machine().lower() in ("x86_64", "amd64") else 1e-9


def same(xs, ys):
    return all(x.shape == y.shape and np.isfinite(x).all()
               and np.abs(x - y).max() <= SAME * np.abs(y).max() for x, y in zip(xs, ys, strict=True))


def solver(case, native, threads=3):
    os.environ["AI_CAD_NATIVE"] = "1" if native else "0"
    os.environ["AI_CAD_NATIVE_THREADS"] = str(threads)
    s = v.Solver(case())
    assert (s.lib is not None) == native
    return s


def sides(n, **kinds):
    return {(a, e): np.full([m for b, m in enumerate(n) if b != a], kinds.get(f"{'xyz'[a]}{e}", v.WALL))
            for a in range(3) for e in (0, 1)}


def box(n, uneven=False, warm=False, loss=False, moving=(), **more):
    """A finned block in a duct of 120 x 70 x 50 mm, a fan at one end or (*warm*) none."""
    def case():
        solid = np.full(n, -1)
        at = [slice(m // 3, max(m // 3 + 1, 2 * m // 3)) for m in n]
        solid[at[0], at[1], :max(1, n[2] // 5)] = 0
        solid[at[0], at[1].start:at[1].stop:3, :max(1, n[2] // 2)] = 0
        solid[n[0] // 2, n[1] // 2, n[2] // 2] = 1
        heat = np.where(solid >= 0, 10 / (solid >= 0).sum(), 0.0)
        size = [np.full(m, wide / m) for m, wide in zip(n, (0.12, 0.07, 0.05))]
        if uneven:
            for w in size:
                w *= np.linspace(0.6, 1.4, len(w))
        j, k = (x.ravel() for x in np.meshgrid(range(n[1]), range(n[2]), indexing="ij"))
        fans = [] if warm else [v.Fan(0, 1, (np.zeros(j.size, int), j, k), True, 4e-3, 25.0)]
        return v.Case(solid, tuple(size), sides(n, **(dict(z0=v.OPEN, z1=v.OPEN) if warm else dict(x1=v.OPEN))),
                      1.2, 1.8e-5, 0.026, 1006, [200.0, 0.2], heat, fans, expansion=3.4e-3 * warm,
                      loss=np.random.default_rng(1).random((*n, 3)) * 20 if loss else None,
                      moving=list(moving), **more)
    return case


def march(s, steps):
    for i in range(steps):
        s.step(v.STRIDE / max(s._hurry(), 1.0))
        if s.case.expansion:                    # some warmth for buoyancy to act on
            s.temp = 20 + 30 * np.cos(np.arange(s.temp.size)).reshape(s.n) ** 2
    return [*s.u, s.p]


section("sparse matrices, whatever their rows look like")
rng = np.random.default_rng(3)
band = sp.diags([rng.random(9000) for _ in range(5)], [-90, -1, 0, 1, 90], shape=(9000, 9000)).tolil()
band[rng.integers(0, 9000, 300), rng.integers(0, 9000, 300)] = 1.5
band = band.tocsr()
mixed = band.copy()
for i in range(0, 9000, 7):                     # rows in no order, as a product of matrices leaves them
    row = slice(mixed.indptr[i], mixed.indptr[i + 1])
    mixed.indices[row], mixed.data[row] = mixed.indices[row][::-1].copy(), mixed.data[row][::-1].copy()
loose = sp.random(501, 77, 0.02, format="csr", random_state=4)
for name, a in (("a band with strays", band), ("rows out of order", mixed), ("wide gaps and empty rows", loose)):
    x = rng.random(a.shape[1]) - 0.5
    check(f"{name}: the product is scipy's", same([fn.Matrix(lib, a) @ x], [a @ x]))
bad = sp.csr_matrix((np.ones(3), np.array([0, 1, 2], np.int32), np.array([0, 1, 2, 3], np.int32)), shape=(3, 3))
bad.indices[2] = 7
for name, ask in (("a column out of range", lambda: fn.Matrix(lib, bad)),
                  ("a vector of the wrong length", lambda: fn.Matrix(lib, loose) @ np.ones(78))):
    try:
        ask()
        said = False
    except ValueError:
        said = True
    check(f"{name} is refused before it is read", said)

section("the march, step by step")
wheel = [v.Moving(0, spin=(0.0, 0.0, 30.0), about=(0.06, 0.035, 0.0)), v.Moving((2, 1), (0.5, 0.0, 0.0))]
CASES = (
    ("a duct with a finned block, turbulent", box((44, 26, 20)), 6),
    ("uneven cells, each at its own pace", box((44, 26, 20), uneven=True), 6),
    ("buoyancy, laminar", box((44, 26, 20), warm=True, turbulent=False), 6),
    ("a loss in the fluid", box((30, 20, 16), loss=True), 6),
    ("walls that move", box((44, 26, 20), uneven=True, moving=wheel), 6),
    ("one cell deep", box((40, 30, 1)), 6),
    ("two cells deep", box((2, 40, 30), warm=True), 6),
    ("long enough for its planes to be shared out", box((90, 14, 12)), 6))
for name, case, steps in CASES:
    want = march(solver(case, False), steps)
    got = [march(solver(case, True, t), steps) for t in (1, 3)]
    check(f"{name}: numpy's flow", same(got[0], want),
          [float(np.abs(x - y).max()) for x, y in zip(got[0], want)])
    check("  ...and with three threads", all((x == y).all() for x, y in zip(*got)))
    check("  ...which is one that moves", max(float(np.abs(x).max()) for x in want[:3]) > 1e-4)

section("a whole run")
ran = {}
for native in (False, True):
    s = solver(box((44, 26, 20)), native)
    ran[native] = s, s.run(max_steps=30)
(a, r), (b, q) = ran[False], ran[True]
check("the flow is numpy's", same([*q.u, q.p], [*r.u, r.p]) and q.steps == r.steps == 30)
span = float(np.ptp(r.temp))
off = float(np.abs(q.temp - r.temp).max())
# measured over 15 cases with conductivities 0.02 to 400 and cells up to 400 to 1: 3e-8 at the most
check("the temperatures are within a millionth of their span", span > 1 and off < 1e-6 * span, (off, span))
check("as much heat is carried off", abs(q.heat["carried_w"] - r.heat["carried_w"]) < 1e-5, (q.heat, r.heat))
(m, f), (k, g) = a.exchange(), b.exchange()
check("what the bodies give at any temperatures, likewise", np.abs(m - k).max() < 1e-5 * np.abs(m).max()
      and np.abs(f - g).max() < 1e-5, (m - k, f - g))
raise SystemExit(report(min_checks=33))
