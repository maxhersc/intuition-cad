"""The topology optimizer's native solver (`native/src/topopt.rs`) against its numpy one
(`topopt.Solver`), which is the reference (docs/design/TOPOLOGY.md, "The native solver").

The filter's product is the same to the last bit on x86-64 (elsewhere scipy may fuse a multiply
and an add); a solve and a design differ by rounding, and no answer depends on the thread count. SKIPS without numpy and scipy (the CAD kernel's
Python has them) or without the library (`cargo build --release` in `native/`)."""
import hashlib
import os
import platform
import subprocess
import sys

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

os.environ.pop("AI_CAD_NATIVE", None)
T = kernel_module("topopt")

if T._library() is None:
    print("SKIP: the native library is not built (cargo build --release in native/)")
    print("RESULT: ALL PASSED (0 checks, skipped)")
    raise SystemExit(0)

#: The largest difference in a cell's density: 3e-7 measured on 12,000 to 221,000 cells,
#: 1.1e-5 on one sized for its strength.
DENSITY = 1e-5


def numpy_only(work):
    os.environ["AI_CAD_NATIVE"] = "0"
    try:
        return work()
    finally:
        del os.environ["AI_CAD_NATIVE"]


def problem(n, dofs, cases=1):
    """Held on one end, loaded on the other, with some of it kept."""
    g = T.Grid(*n, dofs)
    solid = np.zeros(n, bool)
    solid[:1], solid[-2:, :, n[2] // 2 - 1:n[2] // 2 + 1] = True, True
    tip = g.nid[-1, :, n[2] // 2]
    forces = []
    for case in range(cases):
        f = np.zeros(g.ndof)
        f[dofs * tip + (dofs - 1 - case)] = -1 / len(tip)
        forces.append(f)
    fixed = (dofs * g.nid[0].ravel()[:, None] + np.arange(dofs)).ravel()
    return ~solid.ravel(), solid.ravel(), forces, fixed


def design(n, dofs, cases=1):
    d, s, forces, fixed = problem(n, dofs, cases)
    more = {}
    x, history, _ = T.optimize(n, d, s, forces, fixed, 0.3, 1.6, out=more, heat=dofs == 1)
    return x, more["filtered"], history


BOTH = ((32, 12, 16), 3, 2), ((32, 12, 16), 1, 1)
if "--digest" in sys.argv:              # a run of this file with another number of threads
    print(hashlib.sha1(b"".join(np.concatenate(design(*p)[:2]).tobytes() for p in BOTH)).hexdigest())
    raise SystemExit(0)

section("the filter")
n = (24, 16, 9)
#: as test_flow_native's: a share of the largest value, where numpy's compiler fuses
SAME = 0.0 if platform.machine().lower() in ("x86_64", "amd64") else 1e-12


def same(a, b):
    return a.shape == b.shape and np.abs(a - b).max() <= SAME * np.abs(b).max()


H, _ = T.density_filter(n, 2.4)
v = np.random.default_rng(3).standard_normal(H.shape[1])
check("its product is the same to the last bit", same(T._times_matrix(H, v), H @ v))
check("and so is its transpose's, which is the same matrix", same(T._times_matrix(H, v), H.T @ v))

section("one solve")


def solvers(n, dofs, density, rtol, guess=None):
    """(the native answer, numpy's, the solver) for random moduli in the dense cells."""
    _, s, forces, fixed = problem(n, dofs)
    x = np.where(s, 1.0, density)
    held = np.zeros(len(forces[0]), bool)
    held[fixed] = True
    ke = T.ke_h8(0.3) if dofs == 3 else T.ke_heat()
    f = np.where(held, 0.0, forces[0])

    def work():
        solver = T.Solver(n, ke, held, dofs)
        solver.setup(x ** 3, x > 0.01)
        return solver.solve(f, guess, rtol), solver
    (native, solver), (plain, reference) = work(), numpy_only(work)
    check(f"{n}, {dofs} a node: the library solved one and numpy the other",
          bool(solver.native) and not reference.native)
    check("  each reads the same cells of an answer",
          np.array_equal(solver.of_cells(plain[0]), reference.of_cells(plain[0])))
    return native, plain


rng = np.random.default_rng(5)
for n, dofs in (((32, 16, 24), 3), ((32, 16, 24), 1), ((16, 24, 40), 3), ((9, 7, 5), 3), ((48, 24, 24), 3)):
    # soft, stiff and empty cells; those far from the load come in islands
    cells = 0.2 + 0.8 * rng.random(n)
    if min(n) >= 16:        # not without a multigrid: rounding alone moves CG's count there
        cells[: n[0] // 2, : n[1] // 2] *= rng.random((n[0] // 2, n[1] // 2, n[2])) > 0.7
    (u, its, good), (w, want, _) = solvers(n, dofs, cells.ravel(), 1e-10)
    off = np.linalg.norm(u - w) / np.linalg.norm(w)
    # a wrong preconditioner still converges, only slower: the count is what shows it
    check("  the same answer in as many iterations", good and off < 1e-7 and abs(its - want) <= 1,
          f"{off:.1e}, {its} against {want}")
(u, its, _), (w, want, _) = solvers((32, 16, 24), 3, 0.5 * np.ones(32 * 16 * 24), 1e-3)
(again, less, _), (_, want_less, _) = solvers((32, 16, 24), 3, 0.5 * np.ones(32 * 16 * 24), 1e-6, u)
check("a start near the answer is used", its == want and less == want_less < want * 2.5 and less > 0,
      (its, want, less, want_less))

section("a design")
for p in BOTH:
    (x, filtered, h), (y, same, k) = design(*p), numpy_only(lambda: design(*p))
    off = max(np.abs(x - y).max(), np.abs(filtered - same).max())
    check(f"{p}: every cell's density within {DENSITY:g}", off < DENSITY, f"{off:.1e}")
    check("  the same iterations and compliance", len(h) == len(k)
          and abs(h[-1]["compliance"] / k[-1]["compliance"] - 1) < 1e-7,
          (h[-1]["compliance"], k[-1]["compliance"]))
seen = set()
for threads in ("1", "3"):
    env = {**os.environ, "AI_CAD_NATIVE_THREADS": threads}
    seen.add(subprocess.run([sys.executable, __file__, "--digest"], env=env, capture_output=True,
                            text=True).stdout.strip())
check("one thread and three give the same design to the last bit", len(seen) == 1 and "" not in seen, seen)

section("what the library cannot take")
n = (16, 8, 8)
d, s, forces, fixed = problem(n, 3)
held = np.zeros(len(forces[0]), bool)
held[fixed] = True
solver = T.Solver(n, T.ke_h8(0.3), held)
e, active = np.ones(16 * 8 * 8), np.ones(16 * 8 * 8, bool)
native = solver.native
check("arrays of another size are refused before the call", not native.setup(e[:-1], active[:-1]))
check("a solve with nothing set up answers nothing", native.solve(forces[0], None, 1e-6, 100) is None)
check("moduli that are not numbers have no factor", not native.setup(e * np.nan, active))
solver.setup(e, active)
want, _, _ = solver.solve(forces[0])
check("moduli as single precision are taken as double",
      native.setup(e.astype(np.float32), active)
      and np.array_equal(solver.solve(forces[0])[0], want))
native.setup(e * np.nan, active)                # it now holds nothing, and numpy takes over
u, _, good = solver.solve(forces[0])
check("when it gives no answer numpy solves it", good and solver.native is None
      and np.linalg.norm(u - want) < 1e-5 * np.linalg.norm(want))

if __name__ == "__main__":
    raise SystemExit(report(min_checks=28))
