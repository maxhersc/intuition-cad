"""Topology optimization on a voxel grid, and the density field made into a
closed triangle surface (TOPOLOGY.md sections 5 and 10).

No FreeCAD in this file: numpy and scipy only (and the native library when it is built), so every rule here runs and is
tested on any machine (`tests/test_topopt.py`). `topology.py` turns a design
(a region, bodies to keep and to avoid, faces held and loaded) into the arrays
this takes, and the surface it returns into a solid.

THE METHOD. Minimum compliance for a volume fraction: SIMP (penalty 3), a
density filter whose radius is the minimum feature size, a Heaviside projection
whose sharpness doubles in steps so the result is solid or empty, and
optimality-criteria updates. Eight-node hexahedra of one size, solved by conjugate
gradients with a geometric multigrid on the cells that hold material (`Solver`), on
coarse cells first and then finer ones (`optimize`). A stress term in the objective was
tried on 2026-12-30 (an 8-norm with its adjoint) and dropped: at the same volume both the
stiffness (17 %) and the measured stress (12 % at the 99th percentile) came out worse,
because a stiffest shape is already near evenly stressed. Strength comes from how much
material there is, which `size` finds.

HEAT is the same problem with one unknown a node: conductivity for stiffness, watts for
newtons, the heat-weighted temperature rise for compliance (`heat=True`).

Units: the grid is in cells; `topology.py` scales the modulus and the cell size,
so compliance comes back in N*mm.

Cells outside the design (outside the region, or inside a body to avoid) are
PASSIVE VOID, cells inside a body to keep PASSIVE SOLID: both hold their value in
every iteration. The volume fraction is of the cells that may change plus the
kept ones, which is the design the person sees.
"""
from __future__ import annotations

import ctypes
import math
import os
import time
import weakref
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

try:
    from . import native
except ImportError:             # `topopt_host.py` runs this file beside it, in no package
    import native

#: The modulus of an empty cell, as a fraction of a solid one (keeps K invertible).
EMIN = 1e-9
#: The same for conductivity: air to aluminium is about 1e-4, and less than 1e-3 changes
#: no shape but slows the solve.
KMIN = 1e-3
PENALTY = 3.0
#: (the projection's sharpness, the most iterations at it) on the coarsest grid, on each
#: finer one, and after those on the grid asked for.
FIRST = ((1, 35), (2, 25), (4, 25), (8, 25))
FINER = ((1, 20), (2, 20), (4, 15), (8, 15))
#: Not sharper: at 32 a bracket came out 2 % stiffer, and its thinnest struts necked (half
#: as much stress again at the same mass).
LAST = ((16, 30),)
#: And for a try at how much material the strength asked needs.
SIZING = ((1, 25), (2, 12), (4, 12), (8, 10), (16, 6))
#: No grid of fewer cells than this is started on: a coarse start is quicker and its
#: thicker struts end 4 to 7 % less stiff (measured on a bracket of 80,000 cells).
COARSEST = 60_000
#: Settled: the compliance of four iterations in a row within this share.
SETTLED = 0.003
#: A cell under this density is left out of the solve (its modulus is a millionth).
EMPTY = 0.01
#: The solve's relative residual during the optimization.
RTOL = 1e-3
#: A level with fewer unknowns than this is solved directly, not halved again.
DIRECT = 5000
#: The percentile of the cells' stress taken as the peak (one cell on a staircase edge
#: is not the part's stress), and how the peak goes with the material: as its share
#: to the power -1 / SHRINKS (measured, 1.2 to 1.4).
PEAK = 99.5
SHRINKS = 0.75
#: Tries at the amount of material, on cells twice the size.
SIZINGS = 6
#: Times a sized shape that came out in pieces is grown again, thicker.
REGROW = 2
MOVE = 0.05
#: A cell between these is "grey": neither solid nor empty.
GREY = (0.1, 0.9)


def ke_h8(nu: float) -> np.ndarray:
    """The 24x24 stiffness of a unit cube of unit modulus (2x2x2 Gauss points)."""
    g = 1 / np.sqrt(3)
    nod = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                    [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], float)
    lam = nu / ((1 + nu) * (1 - 2 * nu))
    mu = 1 / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[range(3), range(3)] += 2 * mu
    D[3:, 3:] = np.eye(3) * mu
    K = np.zeros((24, 24))
    for a in (-g, g):
        for b in (-g, g):
            for c in (-g, g):
                dN = np.array([nod[:, 0] * (1 + nod[:, 1] * b) * (1 + nod[:, 2] * c),
                               nod[:, 1] * (1 + nod[:, 0] * a) * (1 + nod[:, 2] * c),
                               nod[:, 2] * (1 + nod[:, 0] * a) * (1 + nod[:, 1] * b)]) / 4
                B = np.zeros((6, 24))
                for i in range(8):
                    x, y, z = dN[:, i]
                    B[0, 3 * i] = x
                    B[1, 3 * i + 1] = y
                    B[2, 3 * i + 2] = z
                    B[3, 3 * i], B[3, 3 * i + 1] = y, x
                    B[4, 3 * i + 1], B[4, 3 * i + 2] = z, y
                    B[5, 3 * i], B[5, 3 * i + 2] = z, x
                K += B.T @ D @ B / 8
    return K


def ke_heat() -> np.ndarray:
    """The 8x8 conductance of a unit cube of unit conductivity, corners as in `ke_h8`."""
    ends, mass = np.array([[1, -1], [-1, 1.0]]), np.array([[2, 1], [1, 2.0]]) / 6
    at = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    return np.array([[sum(np.prod([(ends if a == way else mass)[p[a], q[a]] for a in range(3)])
                          for way in range(3)) for q in at] for p in at])


class Grid:
    """nx x ny x nz cells; nodes (nx+1)(ny+1)(nz+1), three dofs each (one for heat).
    Node (i, j, k) is at i, j, k cells from the grid's origin."""

    def __init__(self, nx: int, ny: int, nz: int, dofs: int = 3):
        self.n = (nx, ny, nz)
        self.nid = np.arange((nx + 1) * (ny + 1) * (nz + 1)).reshape(nx + 1, ny + 1, nz + 1)
        self.ndof = dofs * self.nid.size


def round_up(n: int, to: int = 8) -> int:
    """Cells along an axis, padded so the multigrid can halve it three times."""
    return max(to, -(-n // to) * to)


#: A cell's corners, in the order of the element matrices.
CORNERS = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                    [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]])


def _child_maps(dofs: int) -> np.ndarray:
    """For each of a coarse cell's eight children, the matrix taking the coarse cell's
    nodal values to the child's (trilinear)."""
    out = []
    for child in CORNERS:
        at = (child + CORNERS) / 2
        N = np.array([[np.prod(np.where(q == 1, x, 1 - x)) for q in CORNERS] for x in at])
        out.append(np.kron(N, np.eye(dofs)))
    return np.array(out)


def _cell_nodes(n, ijk):
    step = np.array([(n[1] + 1) * (n[2] + 1), n[2] + 1, 1])
    return (ijk @ step)[:, None] + CORNERS @ step


def _numbered(nodes, dofs):
    """(the nodes used, each cell's dofs numbered among them)."""
    used, inv = np.unique(nodes, return_inverse=True)
    inv = inv.reshape(nodes.shape)
    return used, (dofs * inv[:, :, None] + np.arange(dofs)).reshape(len(nodes), -1)


def _library():
    """The native library with this file's functions declared, or None."""
    lib = native.load()
    if lib is None or getattr(lib, "topopt_declared", False):
        return lib
    u64, at = ctypes.c_uint64, ctypes.c_void_p
    try:
        for name, takes, gives in (
                ("topopt_new", (at, u64, at, at, u64, ctypes.c_double, at, u64), at),
                ("topopt_setup", (at, at, at, u64), ctypes.c_int32),
                ("topopt_solve", (at, at, at, u64, ctypes.c_double, u64, at, at), ctypes.c_int32),
                ("topopt_free", (at,), None),
                ("topopt_matvec", (u64, u64, u64, at, at, at, at, at), ctypes.c_int32)):
            call = getattr(lib, name)
            call.argtypes, call.restype = takes, gives
    except AttributeError:
        return None
    lib.topopt_declared = True
    return lib


class _NativeSolver:
    """`Solver`'s work in the native library (`native/src/topopt.rs`). Each call answers None
    when the library did not, and `Solver` then goes on in numpy.

    The same steps; sums are made in another order and the coarsest level is factored by
    Cholesky, so an answer differs by rounding (TOPOLOGY.md, "The native solver")."""

    def __init__(self, lib, n, ke, held, dofs, top):
        self.lib, self.size, self.cells, self.handle = lib, held.size, int(np.prod(n)), None
        coarse = dofs * int(np.prod([k // 2 + 1 for k in n]))
        n, ke = np.array(n, np.uint64), np.ascontiguousarray(ke, float)
        held, start = np.ascontiguousarray(held, bool), np.random.default_rng(0).random(coarse)
        if ke.shape != (8 * dofs, 8 * dofs) or held.shape != (dofs * int(np.prod(n + np.uint64(1))),):
            return
        self.handle = lib.topopt_new(n.ctypes.data, dofs, ke.ctypes.data, held.ctypes.data, held.size,
                                     top, start.ctypes.data, start.size)
        if self.handle:
            weakref.finalize(self, lib.topopt_free, self.handle)

    def setup(self, e, active):
        e, active = np.ascontiguousarray(e, float), np.ascontiguousarray(active, bool)
        if not self.handle or e.shape != (self.cells,) or active.shape != e.shape:
            return False
        return self.lib.topopt_setup(self.handle, e.ctypes.data, active.ctypes.data, e.size) == 0

    def solve(self, f, guess, rtol, most):
        f = np.ascontiguousarray(f, float)
        guess = None if guess is None else np.ascontiguousarray(guess, float)
        if f.shape != (self.size,) or (guess is not None and guess.shape != f.shape):
            return None
        u, count = np.empty(self.size), ctypes.c_uint64()
        how = self.lib.topopt_solve(self.handle, f.ctypes.data, None if guess is None else guess.ctypes.data,
                                    f.size, rtol, most, u.ctypes.data, ctypes.addressof(count))
        return None if how < 0 else (u, count.value, how == 1)


def _times_matrix(A, x):
    """A @ x of a matrix by rows; the same to the last bit by the native library."""
    lib = _library()
    if (lib is None or A.indices.dtype != np.int32 or A.indptr.dtype != np.int32
            or A.data.dtype != float or x.dtype != float or x.shape != (A.shape[1],)):
        return A @ x
    x, y = np.ascontiguousarray(x), np.empty(A.shape[0])
    done = lib.topopt_matvec(*A.shape, A.nnz, A.indptr.ctypes.data, A.indices.ctypes.data,
                             A.data.ctypes.data, x.ctypes.data, y.ctypes.data)
    return y if done == 0 else A @ x


class _Level:
    """One grid of the multigrid: its nodes, cells, matrix and the way down to the next."""


class Solver:
    """K u = f on the cells that hold material, by conjugate gradients with a geometric
    multigrid preconditioner (Galerkin coarse levels, damped Jacobi, a direct solve at the
    coarsest).

    THE EMPTY CELLS ARE LEFT OUT: a part that fills a tenth of its box is a tenth of the
    work. The finest level is never assembled (gather, one matrix product, scatter), and a
    coarse cell's matrix is the sum of its children's, so a new density costs a few matrix
    products. 80,000 cells with a tenth full: 0.25 s a solve against 4.2 s assembled whole
    (2026-12-30), the same compliance."""

    LEVELS = 4

    def __init__(self, n, ke, held, dofs=3):
        self.n, self.ke, self.dofs = tuple(int(k) for k in n), ke, dofs
        self.held = held                                # a boolean per dof of the grid
        self.maps = _child_maps(dofs)
        self.scaled = np.einsum("cki,kl,clj->cij", self.maps, ke, self.maps).reshape(8, -1)
        d = np.diag(ke)
        # the finest level's largest Jacobi eigenvalue is at most one cell's own
        self.top = float(np.linalg.eigvalsh(ke / np.sqrt(d[:, None] * d[None])).max())

        lib = _library()
        self.native = lib and _NativeSolver(lib, self.n, ke, held, dofs, self.top)

    def setup(self, e, active):
        """Take the moduli *e* of the *active* cells (a boolean per cell)."""
        self.given = e, active
        self.cells = np.flatnonzero(active)
        if self.native:
            if self.native.setup(e, active):
                ijk = np.stack(np.unravel_index(self.cells, self.n), 1)
                self.corners = _cell_nodes(self.n, ijk)
                return
            self.native = None
        self._setup(e, active)

    def _setup(self, e, active):
        dofs, n, m = self.dofs, self.n, 8 * self.dofs
        ijk, e = np.argwhere(active.reshape(n)), e[active]
        fine = _Level()
        fine.nodes, fine.at = _numbered(_cell_nodes(n, ijk), dofs)
        self.dof = (dofs * fine.nodes[:, None] + np.arange(dofs)).ravel()
        self.free = ~self.held[self.dof]
        self.e, self.e32, self.ke32 = e, e.astype(np.float32), self.ke.astype(np.float32)
        diag = np.bincount(fine.at.ravel(), (e[:, None] * np.diag(self.ke)).ravel(), len(self.dof))
        fine.inverse = np.where(self.free, 1 / diag, 0).astype(np.float32)
        fine.damp = np.float32(4 / (3 * self.top))
        self.levels, level, K = [fine], fine, None
        partly = (~self.free)[fine.at].any(1)
        for depth in range(1, self.LEVELS):
            if any(k % 2 for k in n) or min(n) < 4 or (
                    depth > 1 and dofs * len(level.nodes) < DIRECT):
                break
            cn = tuple(k // 2 for k in n)
            child = np.array([[[0, 4], [3, 7]], [[1, 5], [2, 6]]])[tuple((ijk % 2).T)]
            key, parent = np.unique(np.ravel_multi_index((ijk // 2).T, cn), return_inverse=True)
            if depth == 1:
                shares = np.zeros((len(key), 8))
                shares[parent, child] = e * ~partly
                Kc = (shares @ self.scaled).reshape(-1, m, m)
                some = np.flatnonzero(partly)           # cells with a held corner, one by one
                if len(some):
                    f = self.free[fine.at[some]].astype(float)
                    own = e[some][:, None, None] * self.ke * f[:, :, None] * f[:, None, :]
                    I = self.maps[child[some]]
                    np.add.at(Kc, parent[some], I.transpose(0, 2, 1) @ own @ I)
            else:
                Kc = np.zeros((len(key), m, m))
                for c, I in enumerate(self.maps):
                    q = np.flatnonzero(child == c)
                    Kc[parent[q]] += I.T @ K[q] @ I
            coarse = _Level()
            cijk = np.stack(np.unravel_index(key, cn), 1)
            coarse.nodes, coarse.at = _numbered(_cell_nodes(cn, cijk), dofs)
            size = dofs * len(coarse.nodes)
            A = sp.coo_matrix((Kc.ravel(), (np.repeat(coarse.at, m, 1).ravel(),
                                            np.tile(coarse.at, m).ravel())), (size, size)).tocsr()
            diag = A.diagonal()
            some = diag > 1e-14 * diag.max()
            coarse.inverse = np.where(some, 1 / np.where(some, diag, 1), 0).astype(np.float32)
            coarse.damp = np.float32(_damping(A, coarse.inverse))
            coarse.A = A.astype(np.float32)
            level.up = self._interpolation(level.nodes, n, coarse.nodes, cn)
            if depth == 1:
                level.up = (sp.diags(self.free.astype(np.float32)) @ level.up).tocsr()
            level.down = level.up.T.tocsr()
            self.levels.append(coarse)
            level, n, ijk, K, last = coarse, cn, cijk, Kc, A
        if len(self.levels) > 1:
            diag = last.diagonal()
            # an island of cells joined to nothing leaves the coarsest matrix singular
            lift = np.where(diag <= 1e-14 * diag.max(), 1.0, 1e-8 * diag)
            self.direct = sla.splu((last + sp.diags(lift)).tocsc())

    def _interpolation(self, nodes, n, below, cn):
        at = np.stack(np.unravel_index(nodes, tuple(k + 1 for k in n)), 1)
        where = np.zeros(np.prod([k + 1 for k in cn]), int)
        where[below] = np.arange(len(below))
        low, odd = at // 2, at % 2
        rows, cols, vals = [], [], []
        for c in CORNERS:
            w = np.prod(np.where(c == 1, odd * 0.5, np.where(odd == 1, 0.5, 1.0)), 1)
            q = np.flatnonzero(w)
            rows.append(q)
            cols.append(where[np.ravel_multi_index((low[q] + c).T, tuple(k + 1 for k in cn))])
            vals.append(w[q])
        P = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                          (len(nodes), len(below)))
        return sp.kron(P, sp.identity(self.dofs), "csr").astype(np.float32)

    def _times(self, u, ke, e):
        at = self.levels[0].at
        return np.bincount(at.ravel(), ((u[at] @ ke) * e[:, None]).ravel(), len(u)) * self.free

    def _cycle(self, depth, b):
        level = self.levels[depth]
        if depth and depth == len(self.levels) - 1:
            return self.direct.solve(b.astype(float)).astype(np.float32)
        times = ((lambda x: self._times(x, self.ke32, self.e32).astype(np.float32)) if not depth
                 else (lambda x: level.A @ x))
        x = level.damp * level.inverse * b
        if len(self.levels) == 1:
            return x
        x += level.up @ self._cycle(depth + 1, level.down @ (b - times(x)))
        x += level.damp * level.inverse * (b - times(x))
        return x

    def solve(self, f, guess=None, rtol=1e-6, most=1000):
        """(u over the whole grid, iterations, whether it converged)."""
        if self.native:
            got = self.native.solve(f, guess, rtol, most)
            if got:
                return got
            self.native = None
            self._setup(*self.given)
        b = f[self.dof] * self.free
        size = np.linalg.norm(b)
        x = np.zeros(len(b)) if guess is None else guess[self.dof] * self.free
        r = b - self._times(x, self.ke, self.e)
        if np.linalg.norm(r) > size:
            x[:], r = 0, b.copy()
        p, rz, count = None, 1.0, 0
        while np.linalg.norm(r) > rtol * size and count < most:
            z = self._cycle(0, r.astype(np.float32)).astype(float)
            new = r @ z
            p = z if p is None else z + (new / rz) * p
            rz, q = new, self._times(p, self.ke, self.e)
            a = rz / (p @ q)
            x += a * p
            r -= a * q
            count += 1
        u = np.zeros(len(f))
        u[self.dof] = x
        return u, count, bool(np.linalg.norm(r) <= rtol * size)

    def solve_each(self, forces, guesses, rtol):
        """`solve` for each load case, beside each other."""
        if len(forces) == 1:
            return [self.solve(forces[0], guesses[0], rtol)]
        with ThreadPoolExecutor(min(len(forces), os.cpu_count() or 1)) as pool:
            return list(pool.map(lambda f, g: self.solve(f, g, rtol), forces, guesses))

    def of_cells(self, u):
        """The nodal values of each active cell, in the order of `cells`."""
        if self.native:
            return u.reshape(-1, self.dofs)[self.corners].reshape(len(self.corners), -1)
        return u[self.dof][self.levels[0].at]


def _damping(A, inverse, steps=10):
    """4 / (3 x the largest eigenvalue of D^-1 A), by power iteration from a fixed
    start, with a tenth added because the estimate comes from below."""
    v = np.random.default_rng(0).random(A.shape[0])
    largest = 1.0
    for _ in range(steps):
        v = inverse * (A @ v)
        largest = float(np.linalg.norm(v)) or 1.0
        v /= largest
    return 4.0 / (3.0 * 1.1 * largest)


def density_filter(n, radius: float):
    """The filter matrix H (cones of the given radius in cells) and its row sums."""
    nx, ny, nz = n
    r = max(1, int(np.ceil(radius)) - 1)
    idx = np.arange(nx * ny * nz).reshape(n)
    rows, cols, vals = [], [], []
    for di in range(-r, r + 1):
        for dj in range(-r, r + 1):
            for dk in range(-r, r + 1):
                w = radius - np.sqrt(di * di + dj * dj + dk * dk)
                if w <= 0:
                    continue
                a = idx[max(0, -di):nx - max(0, di), max(0, -dj):ny - max(0, dj),
                        max(0, -dk):nz - max(0, dk)]
                b = idx[max(0, di):nx - max(0, -di), max(0, dj):ny - max(0, -dj),
                        max(0, dk):nz - max(0, -dk)]
                rows.append(a.ravel()); cols.append(b.ravel()); vals.append(np.full(a.size, w))
    H = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                      shape=(idx.size, idx.size))
    return H, np.asarray(H.sum(1)).ravel()


def project(xt, beta, eta=0.5):
    d = np.tanh(beta * eta) + np.tanh(beta * (1 - eta))
    t = np.tanh(beta * (xt - eta))
    return (np.tanh(beta * eta) + t) / d, beta * (1 - t ** 2) / d


def _stress_rows(nu):
    """Strain at a cell's centre to stress there (unit cell, unit modulus), and the
    quadratic form whose value is the square of the von Mises stress."""
    lam, mu = nu / ((1 + nu) * (1 - 2 * nu)), 1 / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[range(3), range(3)] += 2 * mu
    D[range(3, 6), range(3, 6)] = mu
    B = np.zeros((6, 24))
    for i, (x, y, z) in enumerate((2 * CORNERS - 1) * 0.25):
        B[0, 3 * i], B[1, 3 * i + 1], B[2, 3 * i + 2] = x, y, z
        B[3, 3 * i], B[3, 3 * i + 1] = y, x
        B[4, 3 * i + 1], B[4, 3 * i + 2] = z, y
        B[5, 3 * i], B[5, 3 * i + 2] = z, x
    form = np.diag([1.0, 1, 1, 3, 3, 3])
    form[:3, :3] -= 0.5 * (1 - np.eye(3))
    return D @ B, form


def _halved(n, design, solid, forces, held, dofs, least=None):
    """The same problem on cells twice the size, or None when it does not carry over."""
    c = tuple(k // 2 for k in n)
    if any(k % 2 for k in n) or min(c) < 4 or np.prod(c) < (least or COARSEST):
        return None

    def children(mask):
        return mask.reshape(c[0], 2, c[1], 2, c[2], 2).sum((1, 3, 5)).ravel()
    kept = children(solid)
    down = sp.identity(1)
    for k in n:
        i = np.arange(k + 1)
        rows = np.concatenate([i, i[i % 2 == 1]])
        cols = np.concatenate([i // 2, i[i % 2 == 1] // 2 + 1])
        vals = np.concatenate([np.where(i % 2, 0.5, 1.0), np.full((i % 2).sum(), 0.5)])
        down = sp.kron(down, sp.csr_matrix((vals, (rows, cols)), (k + 1, k // 2 + 1)))
    down = sp.kron(down, sp.identity(dofs)).T.tocsr()
    held_c, forces_c = down @ held.astype(float) >= 1 - 1e-9, [down @ f for f in forces]
    # a cell with a held or loaded corner and any kept child stays kept
    busy = held_c | np.any([f != 0 for f in forces_c], 0)
    ijk = np.stack(np.unravel_index(np.arange(np.prod(c)), c), 1)
    touched = busy.reshape(-1, dofs).any(1)[_cell_nodes(c, ijk)].any(1)
    solid_c = (kept >= 4) | (touched & (kept > 0))
    design_c = (children(design | solid) >= 4) & ~solid_c
    if not held_c.any() or not design_c.any():
        return None
    return c, design_c, solid_c, forces_c, held_c


class _Run:
    """What the stages of one optimization share."""

    def __init__(self, ke, nu, heat, deadline, progress, most):
        self.ke, self.heat, self.deadline = ke, heat, deadline
        self.progress, self.most = progress, most
        self.dofs, self.least = (1, KMIN) if heat else (3, EMIN)
        self.history, self.started = [], time.monotonic()
        self.stopped, self.rate, self.peak = None, 1.0, None
        self.stress = None if heat else _stress_rows(nu)

    def stage(self, n, design, solid, forces, held, share, radius, x, plan, size=None):
        """Optimize on one grid. *plan*: (sharpness, most iterations) in order. *size*:
        (stress not to pass, least share, most share), and the share follows the stress.
        Returns (x, projected, filtered, share)."""
        H, Hs = density_filter(n, radius)
        solver = Solver(n, self.ke, held, self.dofs)
        us = [None] * len(forces)
        both = design | solid
        room, kept = int(both.sum()), int(solid.sum())
        near = _grown(solid.reshape(n), 2).ravel()

        def clamp(a):
            return np.where(design, a, solid)

        xp = x
        for beta, most in plan:
            recent: list = []
            for turn in range(most):
                if self.deadline is not None and time.monotonic() > self.deadline:
                    self.stopped = "time"
                elif len(self.history) >= self.most:
                    self.stopped = "iterations"
                if self.stopped:
                    return x, xp, clamp(_times_matrix(H, x) / Hs), share
                xp, dxp = project(_times_matrix(H, x) / Hs, beta)
                xp, dxp = clamp(xp), np.where(design, dxp, 0.0)
                e = self.least + xp ** PENALTY * (1 - self.least)
                # what is as good as empty is left out; air conducts, so heat keeps it
                active = both if self.heat else xp > EMPTY
                solver.setup(e, active)
                some = solver.cells
                c, dc, vm = 0.0, np.zeros(len(x)), 0.0
                count, good = 0, True
                for i, (u, its, fine) in enumerate(solver.solve_each(forces, us, RTOL)):
                    us[i] = u
                    count, good = count + its, good and fine
                    ue = solver.of_cells(us[i])
                    ce = np.einsum("ij,ij->i", ue @ self.ke, ue)
                    c += float((e[some] * ce).sum())
                    dc[some] -= PENALTY * (1 - self.least) * xp[some] ** (PENALTY - 1) * ce
                    if not self.heat:
                        s = ue @ self.stress[0].T
                        vm = np.maximum(vm, np.einsum("ij,ij->i", s @ self.stress[1], s))
                if not self.heat:
                    look = (xp[some] > 0.7) & ~near[some]
                    self.peak = float(np.sqrt(np.percentile(vm[look], PEAK))) if look.sum() > 20 \
                        else None
                if size and self.peak and beta == LAST[0][0]:
                    # a small correction: thinner by more than this and struts part
                    step = min(1.03, max(0.985, (self.peak / size[0]) ** SHRINKS))
                    share = min(size[2], max(size[1], (kept + (share * room - kept) * step) / room))
                gone = _times_matrix(H, dc * dxp / Hs)          # H is its own transpose
                dv = _times_matrix(H, dxp / Hs)
                move = MOVE * (2 if beta <= 2 else 1)
                low, high = np.maximum(0, x - move), np.minimum(1, x + move)
                root = x * np.sqrt(np.maximum(-gone, 0) / (dv + 1e-30))
                old, target = x, share * room

                def filled(rate):
                    new = clamp(np.clip(root / np.sqrt(rate), low, high))
                    return new, clamp(project(_times_matrix(H, new) / Hs, beta)[0]).sum() > target
                lo, hi = self.rate / 4, self.rate * 4
                while lo > 1e-30 and not filled(lo)[1]:
                    lo /= 16
                while hi < 1e30 and filled(hi)[1]:
                    hi *= 16
                while hi / lo > 1.0005:
                    self.rate = float(np.sqrt(lo * hi))
                    x, more = filled(self.rate)
                    lo, hi = (self.rate, hi) if more else (lo, self.rate)
                live = xp[design]
                row = {"iteration": len(self.history) + 1, "cells": int(np.prod(n)), "compliance": c,
                       "volume": float(xp[both].sum() / room),
                       "change": float(np.abs(x - old)[design].sum() / max(1e-9, x[design].sum())),
                       "grey": float(((live > GREY[0]) & (live < GREY[1])).mean()),
                       "beta": beta, "cg": count, "cg_converged": good, "peak": self.peak,
                       "seconds": time.monotonic() - self.started}
                self.history.append(row)
                if self.progress:
                    self.progress(row)
                recent = recent[-3:] + [c]
                if len(recent) == 4 and max(recent) < (1 + SETTLED) * min(recent) and (
                        not size or beta < LAST[0][0] or turn > 12):
                    break
        return x, xp, clamp(_times_matrix(H, x) / Hs), share


def _grown(mask, by):
    """The mask and every cell within *by* cells of it along the axes."""
    from scipy import ndimage
    return ndimage.binary_dilation(mask, iterations=by)


def optimize(n, design, solid, force, fixed, volume, radius, nu=0.3, max_iterations=150,
             deadline=None, progress=None, out=None, heat=False, size=None):
    """The density of each cell (nx*ny*nz, in [0, 1]) and the history.

    *design*: cells that may change; *solid*: cells kept solid; every other cell is
    empty. *force*: the load per dof (N), or a list of them, one per LOAD CASE (each acts
    alone; the sum of their compliances is least). *fixed*: held dof indices. *volume*: the
    fraction of design+solid cells to fill. *size* (stress, least, most) finds that fraction
    from the strength asked instead (`_sized`): the least, between the two, whose stress away
    from the kept cells (at their centres, for a cell of 1) stays under the one stated.

    IT STARTS ON COARSE CELLS: where the struts go is found on cells twice (four times) as
    large, at an eighth of the cost each, and the finer grids only sharpen it.

    Compliance is in the units of *force* times the displacement for a modulus of 1 and a
    cell of 1 (`topology.py` scales). Raises nothing for the time limit: it stops and says
    so. *out* gets `filtered` (the filtered density before projection, a smooth field whose
    0.5 level is the design's surface), `share` and `peak`. *heat*: *force* is watts a node,
    *fixed* the nodes held at one temperature."""
    run = _Run(ke_heat() if heat else ke_h8(nu), nu, heat, deadline, progress, max_iterations)
    n = tuple(int(k) for k in n)
    design = np.asarray(design, bool).ravel()
    solid = np.asarray(solid, bool).ravel() & ~design
    held = np.zeros(run.dofs * int(np.prod([k + 1 for k in n])), bool)
    held[np.asarray(fixed)] = True
    forces = [np.where(held, 0.0, f) for f in (force if isinstance(force, (list, tuple)) else [force])]
    grids = [(n, design, solid, forces, held)]
    while len(grids) < 3:
        smaller = _halved(*grids[-1], run.dofs)
        if smaller is None:
            break
        grids.append(smaller)
    room, kept = design.sum() + solid.sum(), solid.sum()
    parts = lambda share: (share * room - kept) / max(1, design.sum())     # of the free cells
    free, most = parts(volume), parts(volume)
    if size:
        free = parts(_sized(run, grids[0], nu, radius, size, volume))
    for again in range(REGROW + 1):
        near = None
        if size:            # corrected on the grid asked for by this much at most
            near = (size[0], *((kept + min(most, k * free) * design.sum()) / room
                               for k in (0.9, 1.3)))
        x, xp, filtered, share = _down(run, grids, radius, max(0.0, free), near)
        if not size or run.stopped or free >= most or _whole(filtered, solid, n):
            break
        free = min(most, 1.35 * parts(share))       # it parted: thicker, from the start
    if out is not None:
        out.update(filtered=filtered, share=share, peak=run.peak)
    return xp, run.history, run.stopped or "settled"


def _down(run, grids, radius, free, size):
    """From the coarsest of *grids* to the one asked for, filling *free* of the free cells."""
    from scipy import ndimage

    def finer(x, k):
        return ndimage.zoom(x.reshape(grids[k + 1][0]), 2, order=1, grid_mode=True,
                            mode="nearest").ravel()
    x = None
    for k in range(len(grids) - 1, -1, -1):
        n, d, s, forces, held = grids[k]
        start = max(1e-3, free) if x is None else np.clip(finer(x, k), 0, 1)
        plan = (FIRST if x is None else FINER) + (LAST if k == 0 else ())
        x = np.where(s, 1.0, np.where(d, start, 0.0))
        share = float((s.sum() + free * d.sum()) / (d.sum() + s.sum()))
        x, xp, filtered, share = run.stage(n, d, s, forces, held, share, max(1.5, radius / 2 ** k),
                                           x, plan, size if k == 0 else None)
        if run.stopped:
            for j in range(k - 1, -1, -1):          # stopped coarse: carried to the grid asked for
                filtered = finer(filtered, j)
                xp = filtered = np.where(grids[j][1], filtered, grids[j][2])
            break
    return x, xp, filtered, share


def _sized(run, grid, nu, radius, size, volume):
    """The share of the cells to fill for the stress asked, found on cells twice the size
    (an eighth of the work, and its peak is within a tenth of the finer grid's).

    THE AMOUNT IS SET BEFORE THE STRUTS ARE. Thinning a finished shape down to its stress
    was tried first: struts snapped one after another and the peak went up, where a shape
    grown at the smaller amount from the start is whole at half the stress (2026-12-30)."""
    small = _halved(*grid, run.dofs, least=500) or grid
    scale = (grid[0][0] // small[0][0]) ** 2        # N over a cell's face
    n, d, s, forces, held = small
    room, kept = d.sum() + s.sum(), s.sum()
    base = grid[2].sum() / (grid[1].sum() + grid[2].sum())
    to_free = lambda v: max(1e-3, (v - base) / (1 - base))
    least, most = to_free(size[1]), to_free(volume)
    free, low, high = min(most, max(least, 0.08)), None, None          # low: too weak; high: holds
    for turn in range(SIZINGS):
        one = _Run(run.ke, nu, False, run.deadline, run.progress, run.most)
        x = np.where(s, 1.0, np.where(d, free, 0.0))
        _, _, filtered, _ = one.stage(n, d, s, forces, held, (kept + free * d.sum()) / room,
                                max(1.5, radius / 2), x, SIZING)
        if one.stopped == "time":
            run.stopped = "time"
            break
        whole = _whole(filtered, s, n)
        ratio = (one.peak or 0) * 1.0 / (size[0] * scale)
        if whole and ratio <= 1:
            high = free
        else:
            low = free
        if whole and (0.9 <= ratio <= 1.02 or (free <= least and ratio <= 1)
                      or (free >= most and ratio > 1)):
            break
        guess = free * (min(4.0, max(0.35, ratio ** SHRINKS)) if whole else 1.4)
        if low and high:
            if high < 1.15 * low:       # as near as the grid tells them apart
                free = high
                break
            if not 1.05 * low < guess < 0.95 * high:
                guess = math.sqrt(low * high)
        free = min(most, max(least, guess))
    else:
        free = high or free
    return base + free * (1 - base)


def _whole(filtered, solid, n):
    """Whether every kept cell is in one piece of the surface made from this density: it is
    blurred as that is, so a strut of one cell does not count."""
    from scipy import ndimage
    pieces, _ = ndimage.label(ndimage.gaussian_filter(filtered.reshape(n), 0.6) > 0.5)
    joined = np.unique(pieces[solid.reshape(n)])
    return len(joined[joined > 0]) == 1


def full_compliance(n, design, solid, force, fixed, nu=0.3, heat=False):
    """The compliance of the whole region solid (the design that removes nothing),
    to compare the optimum with. A list of forces is their sum, each alone."""
    ke = ke_heat() if heat else ke_h8(nu)
    dofs, least = (1, KMIN) if heat else (3, EMIN)
    held = np.zeros(dofs * int(np.prod([k + 1 for k in n])), bool)
    held[np.asarray(fixed)] = True
    whole = np.asarray(design, bool).ravel() | np.asarray(solid, bool).ravel()
    solver = Solver(n, ke, held, dofs)
    solver.setup(np.where(whole, 1.0, least), whole)
    total = 0.0
    for f in force if isinstance(force, (list, tuple)) else [force]:
        f = np.where(held, 0.0, f)
        total += float(f @ solver.solve(f)[0])
    return total


# ── the density as a closed surface ─────────────────────────────────────────

def blur(f, passes=1):
    for _ in range(passes):
        g = f.copy()
        for ax in range(3):
            g = (np.roll(g, 1, ax) + 2 * g + np.roll(g, -1, ax)) / 4
        f = g
    return f


def unpinch(field, iso=0.5, max_rounds=20):
    """Fill one corner of every 2x2 square whose inside corners touch only
    diagonally, so no surface edge is shared by four faces."""
    f = np.pad(field, 1).astype(float)
    for _ in range(max_rounds):
        ins = f > iso
        fixed = 0
        for a, b in ((0, 1), (0, 2), (1, 2)):
            def at(da, db):
                q = [slice(None)] * 3
                q[a] = slice(da, f.shape[a] - 1 + da)
                q[b] = slice(db, f.shape[b] - 1 + db)
                return tuple(q)
            p00, p10, p01, p11 = ins[at(0, 0)], ins[at(1, 0)], ins[at(0, 1)], ins[at(1, 1)]
            amb = (p00 & p11 & ~p10 & ~p01) | (~p00 & ~p11 & p10 & p01)
            if amb.any():
                fixed += int(amb.sum())
                v = f[at(1, 0)]
                m = amb & p00
                v[m] = np.maximum(v[m], iso + 0.05)
                f[at(1, 0)] = v
                v = f[at(0, 0)]
                m = amb & ~p00
                v[m] = np.maximum(v[m], iso + 0.05)
                f[at(0, 0)] = v
        if not fixed:
            break
    return f[1:-1, 1:-1, 1:-1]


def surface_nets(field, iso=0.5):
    """(vertices, triangles) of the iso-surface of a field sampled at cell centres,
    vertices in grid units (cell (i, j, k) spans i..i+1, j..j+1, k..k+1); the field is
    padded with empty cells so the surface closes."""
    f = np.pad(field, 1)
    nx, ny, nz = f.shape
    inside = f > iso
    corners = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
    edges = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5),
             (2, 6), (3, 7)]

    def sl(c):
        return (slice(c[0], nx - 1 + c[0]), slice(c[1], ny - 1 + c[1]), slice(c[2], nz - 1 + c[2]))
    vals = np.stack([f[sl(c)] for c in corners], -1)
    ins = vals > iso
    active = ins.any(-1) & ~ins.all(-1)
    idx = np.argwhere(active)
    vid = -np.ones(active.shape, np.int64)
    vid[active] = np.arange(len(idx))
    v = vals[active]
    acc = np.zeros((len(idx), 3))
    cnt = np.zeros(len(idx))
    cpos = np.array(corners, float)
    for a, b in edges:
        va, vb = v[:, a], v[:, b]
        cross = (va > iso) != (vb > iso)
        t = np.where(cross, (iso - va) / np.where(va == vb, 1, vb - va), 0)
        p = cpos[a] + t[:, None] * (cpos[b] - cpos[a])
        acc[cross] += p[cross]
        cnt[cross] += 1
    verts = idx + acc / np.maximum(cnt, 1)[:, None]
    tris = []
    dims = (nx, ny, nz)
    for axis in range(3):
        o1, o2 = [a for a in range(3) if a != axis]
        s0 = [slice(1, d) for d in dims]
        s1 = list(s0)
        s0[axis] = slice(0, dims[axis] - 1)
        s1[axis] = slice(1, dims[axis])
        p0, p1 = inside[tuple(s0)], inside[tuple(s1)]
        cross = p0 != p1
        off = np.ones(3, int)
        off[axis] = 0
        pts = np.argwhere(cross) + off
        flip = p0[cross]

        def cube(d1, d2):
            q = pts.copy()
            q[:, o1] -= d1
            q[:, o2] -= d2
            return vid[q[:, 0], q[:, 1], q[:, 2]]
        c00, c10, c11, c01 = cube(1, 1), cube(0, 1), cube(0, 0), cube(1, 0)
        good = (c00 >= 0) & (c10 >= 0) & (c11 >= 0) & (c01 >= 0)
        c00, c10, c11, c01, flip = c00[good], c10[good], c11[good], c01[good], flip[good]
        t1 = np.stack([c00, c10, c11], 1)
        t2 = np.stack([c00, c11, c01], 1)
        sw = flip if axis != 1 else ~flip
        t1[sw] = t1[sw][:, ::-1]
        t2[sw] = t2[sw][:, ::-1]
        tris += [t1, t2]
    tris = np.concatenate(tris) if tris else np.zeros((0, 3), np.int64)
    return verts - 0.5, tris


def taubin(verts, tris, iterations=15, lam=0.5, mu=-0.53):
    """Smooths without shrinking."""
    n = len(verts)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.concatenate([e, e[:, ::-1]])
    next_to = sp.csr_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n))
    mean = sp.diags(1 / np.maximum(np.asarray(next_to.sum(1)).ravel(), 1)) @ next_to
    v = verts.copy()
    for _ in range(iterations):
        for f in (lam, mu):
            v = v + f * (mean @ v - v)
    return v


def signed_volume(verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def closed(tris) -> tuple[int, int]:
    """(directed edges with no opposite twin, directed edges used more than once):
    both 0 for a closed, consistently oriented, edge-manifold surface."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]).astype(np.int64)
    m = int(e.max()) + 1 if len(e) else 1
    key = e[:, 0] * m + e[:, 1]
    uniq, counts = np.unique(key, return_counts=True)
    twin = e[:, 1] * m + e[:, 0]
    missing = int((~np.isin(twin, uniq)).sum())
    return missing, int((counts > 1).sum())


def surface(density, smooth_passes=1, taubin_iterations=15):
    """(vertices in cell units, triangles, outward) of the 0.5 iso-surface of the
    projected density: blurred, unpinched, surface nets, Taubin-smoothed, oriented
    outward (positive volume)."""
    field = unpinch(blur(density, smooth_passes))
    verts, tris = surface_nets(field)
    if len(tris) == 0:
        return verts, tris
    verts = taubin(verts, tris, taubin_iterations)
    if signed_volume(verts, tris) < 0:
        tris = tris[:, ::-1]
    return verts, tris


def reach_into(field, regions, cells=2):
    """The field with each cell of *regions* (a boolean array) within *cells* of their
    edge given the value of the NEAREST cell outside them (0 deeper in): material that
    meets a region carries straight on into it by that much and spreads no wider, so
    the surface CROSSES the region's exact boundary instead of lying along it
    (`topology.py` then trims or joins the solid there exactly)."""
    from scipy import ndimage
    regions = np.asarray(regions, bool)
    if not regions.any() or regions.all():
        return np.where(regions, 0.0, field)
    dist, idx = ndimage.distance_transform_edt(regions, return_indices=True)
    nearest = field[tuple(idx)]
    return np.where(regions, np.where(dist <= cells, nearest, 0.0), field)


def _distance(inside):
    """The signed distance (in samples) to a mask's edge, negative inside."""
    from scipy import ndimage
    return (ndimage.distance_transform_edt(~inside) - ndimage.distance_transform_edt(inside)
            + np.where(inside, 0.5, -0.5))


def smooth_surface(field, upsample=2, sigma=1.0, taubin_iterations=40, kept=None, inset=1.0,
                   blend=3.0):
    """(vertices in grid units, triangles) of a smooth surface round the material of *field*
    (the filtered density), closed and oriented outward.

    The 0.5 level is taken on a grid `upsample` times finer and turned into a signed
    distance, which is blurred by `sigma` cells: the staircase and the waves between cells
    go, and the level is then moved so the blur takes no volume from thin struts.

    *kept* (a boolean array on the finer grid): the bodies the material joins. They are
    joined by a smooth union of radius `blend` cells, so a strut FLARES into a pad instead
    of meeting it at a crease; the bodies themselves are held `inset` cells back, inside
    their exact faces, which `topology.py` fuses on after."""
    from scipy import ndimage
    pad = 2
    f = np.pad(np.asarray(field, float), pad)
    fine = ndimage.zoom(f, upsample, order=1, grid_mode=True, mode="nearest")
    fine = ndimage.gaussian_filter(fine, 0.5 * upsample)
    inside = fine > 0.5
    if not inside.any():
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    # only the box round the material
    grow = 4 * upsample
    whole = inside if kept is None else inside | np.pad(kept, pad * upsample)
    box = tuple(slice(max(0, int(i.min()) - grow), int(i.max()) + grow + 1)
                for i in np.nonzero(whole))
    inside, fine = inside[box], fine[box]
    d = _distance(inside)
    # beside the surface, from the field's own slope: whole samples leave a staircase
    slope = np.sqrt(sum(g * g for g in np.gradient(fine)))
    beside = (np.abs(d) < 2) & (slope > 0.02)
    d[beside] = np.clip((0.5 - fine[beside]) / slope[beside], -2, 2)
    if sigma:
        d = ndimage.gaussian_filter(d, sigma * upsample)
        d = d - np.partition(d.ravel(), int(inside.sum()))[int(inside.sum())]
    if kept is not None and kept.any():
        k = blend * upsample
        body = ndimage.gaussian_filter(_distance(np.pad(kept, pad * upsample)[box]), 0.5 * upsample)
        body = body + inset * upsample
        near = np.maximum(k - np.abs(d - body), 0) / k
        d = np.minimum(d, body) - near * near * k / 4
    level = unpinch(np.clip(0.5 - d / 16, 0, 1))
    verts, tris = surface_nets(level)
    if len(tris) == 0:
        return verts, tris
    verts = taubin(verts, tris, taubin_iterations)
    verts = (verts + [b.start for b in box]) / upsample - pad
    if signed_volume(verts, tris) < 0:
        tris = tris[:, ::-1]
    return verts, tris
