"""Topology optimization on a voxel grid, and the density field made into a
closed triangle surface (TOPOLOGY.md sections 5 and 10).

No FreeCAD in this file: numpy and scipy only, so every rule here runs and is
tested on any machine (`tests/test_topopt.py`). `topology.py` turns a design
(a region, bodies to keep and to avoid, faces held and loaded) into the arrays
this takes, and the surface it returns into a solid.

THE METHOD. Minimum compliance for a volume fraction: SIMP (penalty 3), a
density filter whose radius is the minimum feature size, a Heaviside projection
whose sharpness doubles in steps so the result is solid or empty, and
optimality-criteria updates. Eight-node hexahedra of one size; the stiffness is
solved by conjugate gradients preconditioned with a node-based geometric
multigrid (Galerkin coarse levels, damped Jacobi smoothing, a direct solve at
the coarsest), which a plain Jacobi preconditioner is not: with densities from
1e-9 to 1 it needed 961 iterations a solve against 46 (TOPOLOGY.md section 10).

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

import time

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

#: The modulus of an empty cell, as a fraction of a solid one (keeps K invertible).
EMIN = 1e-9
#: The same for conductivity: air to aluminium is about 1e-4, and less than 1e-3 changes
#: no shape but slows the solve.
KMIN = 1e-3
PENALTY = 3.0
#: The projection's sharpness, doubled when the design settles or every BETA_EVERY.
BETAS = (1, 2, 4, 8, 16)
BETA_EVERY = 25
#: The design has settled when no cell moves more than this in one iteration.
SETTLED = 0.01
MOVE = 0.1
#: A cell between these is "grey": neither solid nor empty.
GREY = (0.1, 0.9)


class TimeUp(Exception):
    """The time limit passed during an iteration."""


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
        self.ne = nx * ny * nz
        self.nid = np.arange((nx + 1) * (ny + 1) * (nz + 1)).reshape(nx + 1, ny + 1, nz + 1)
        i, j, k = (a.ravel() for a in np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz),
                                                   indexing="ij"))
        nid = self.nid
        cn = np.stack([nid[i, j, k], nid[i + 1, j, k], nid[i + 1, j + 1, k], nid[i, j + 1, k],
                       nid[i, j, k + 1], nid[i + 1, j, k + 1], nid[i + 1, j + 1, k + 1],
                       nid[i, j + 1, k + 1]], 1)
        self.edof = (dofs * cn[:, :, None] + np.arange(dofs)).reshape(self.ne, 8 * dofs)
        self.ndof = dofs * nid.size


def round_up(n: int, to: int = 8) -> int:
    """Cells along an axis, padded so the multigrid can halve it three times."""
    return max(to, -(-n // to) * to)


def _interp_1d(n: int):
    rows, cols, vals = [], [], []
    for i in range(n + 1):
        if i % 2 == 0:
            rows.append(i); cols.append(i // 2); vals.append(1.0)
        else:
            rows += [i, i]; cols += [i // 2, i // 2 + 1]; vals += [0.5, 0.5]
    return sp.csr_matrix((vals, (rows, cols)), shape=(n + 1, n // 2 + 1))


def prolongations(n, levels: int = 4, dofs: int = 3):
    Ps, dims = [], list(n)
    for _ in range(levels):
        if any(d % 2 for d in dims) or min(dims) < 4:
            break
        Pn = sp.kron(sp.kron(_interp_1d(dims[0]), _interp_1d(dims[1])), _interp_1d(dims[2]))
        Ps.append(sp.kron(Pn.tocsr(), sp.identity(dofs)).tocsr())
        dims = [d // 2 for d in dims]
    return Ps


def _damping(A, Dinv, steps=12):
    """4 / (3 x the largest eigenvalue of D^-1 A), by power iteration from a fixed
    start, with a tenth added because the estimate comes from below."""
    v = np.random.default_rng(0).random(A.shape[0])
    largest = 1.0
    for _ in range(steps):
        v = Dinv * (A @ v)
        largest = float(np.linalg.norm(v)) or 1.0
        v /= largest
    return 4.0 / (3.0 * 1.1 * largest)


class _Multigrid:
    def __init__(self, A, Ps, smooth=1):
        self.As = [A]
        for P in Ps:
            self.As.append((P.T @ self.As[-1] @ P).tocsr())
        self.Ps, self.smooth = Ps, smooth
        self.Dinv = [1.0 / a.diagonal() for a in self.As]
        # Each level's Jacobi damping from its own largest eigenvalue: a fixed 0.6 is
        # past what 3D hexahedra take, and CG then needed hundreds of iterations.
        self.omega = [_damping(a, d) for a, d in zip(self.As[:-1], self.Dinv)]
        self.coarse = sla.splu(self.As[-1].tocsc())

    def _cycle(self, lvl, b):
        if lvl == len(self.Ps):
            return self.coarse.solve(b)
        A, Di, w = self.As[lvl], self.Dinv[lvl], self.omega[lvl]
        x = w * Di * b
        for _ in range(self.smooth - 1):
            x += w * Di * (b - A @ x)
        x += self.Ps[lvl] @ self._cycle(lvl + 1, self.Ps[lvl].T @ (b - A @ x))
        for _ in range(self.smooth):
            x += w * Di * (b - A @ x)
        return x

    def operator(self):
        n = self.As[0].shape[0]
        return sla.LinearOperator((n, n), matvec=lambda b: self._cycle(0, b))


class _Stiffness:
    """K assembled into a FIXED sparsity pattern: an iteration only sums the
    element terms into it (no sort), and held dofs are rows and columns of the
    identity."""

    def __init__(self, grid: Grid, ke: np.ndarray, fixed: np.ndarray):
        each = grid.edof.shape[1]
        iK = np.repeat(grid.edof, each, 1).ravel()
        jK = np.tile(grid.edof, each).ravel()
        key = iK.astype(np.int64) * grid.ndof + jK
        uniq, self.slot = np.unique(key, return_inverse=True)
        self.rows = (uniq // grid.ndof).astype(np.int64)
        self.cols = (uniq % grid.ndof).astype(np.int64)
        self.n, self.nnz = grid.ndof, len(uniq)
        held = np.zeros(grid.ndof, bool)
        held[fixed] = True
        self.drop = held[self.rows] | held[self.cols]
        self.diag_held = np.flatnonzero(held[self.rows] & (self.rows == self.cols))
        self.ke = ke.ravel()
        # the CSR structure of the pattern, built once
        # unique() sorted the keys, so the pattern is already in row-then-column order
        self.indptr = np.concatenate([[0], np.cumsum(np.bincount(self.rows, minlength=self.n))])

    def matrix(self, stiffness: np.ndarray):
        data = np.bincount(self.slot, weights=(stiffness[:, None] * self.ke[None, :]).ravel(),
                           minlength=self.nnz)
        data[self.drop] = 0.0
        data[self.diag_held] = 1.0
        return sp.csr_matrix((data, self.cols, self.indptr), shape=(self.n, self.n))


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
    return ((np.tanh(beta * eta) + np.tanh(beta * (xt - eta))) / d,
            beta * (1 - np.tanh(beta * (xt - eta)) ** 2) / d)


def optimize(n, design, solid, force, fixed, volume, radius, nu=0.3, max_iterations=150,
             deadline=None, progress=None, betas=BETAS, out=None, heat=False):
    """The density of each cell (nx*ny*nz, in [0, 1]) and the history.

    *design*: cells that may change; *solid*: cells kept solid; every other cell is
    empty. *force*: the load per dof (N), *fixed*: held dof indices. *volume*: the
    fraction of design+solid cells to fill. Compliance is in the units of *force*
    times the displacement for a modulus of 1 and a cell of 1 (`topology.py` scales).
    Raises nothing for the time limit: it stops and says so in the history. A dict
    passed as *out* gets `filtered`: the filtered density before projection, a
    smooth field whose 0.5 level is the design's surface (what `smooth_surface`
    meshes). *heat*: *force* is watts a node, *fixed* the nodes held at one temperature."""
    dofs, least = (1, KMIN) if heat else (3, EMIN)
    grid = Grid(*n, dofs)
    ke = ke_heat() if heat else ke_h8(nu)
    stiff = _Stiffness(grid, ke, np.asarray(fixed))
    H, Hs = density_filter(n, radius)
    Ps = prolongations(n, dofs=dofs)
    design = np.asarray(design, bool)
    solid = np.asarray(solid, bool) & ~design
    void = ~(design | solid)
    region = int(design.sum() + solid.sum())
    target = volume * region
    free = force.copy()
    free[fixed] = 0.0

    def clamp(x):
        x = x.copy()
        x[solid] = 1.0
        x[void] = 0.0
        return x

    start_fill = min(1.0, max(0.0, (target - solid.sum()) / max(1, design.sum())))
    x = clamp(np.where(design, start_fill, 0.0))
    u = np.zeros(grid.ndof)
    beta_i = 0
    history = []
    stopped = "iterations"
    started = time.monotonic()
    xp = x
    for it in range(1, max_iterations + 1):
        if deadline is not None and time.monotonic() > deadline:
            stopped = "time"
            break
        beta = betas[beta_i]
        xp, dxp = project((H @ x) / Hs, beta)
        xp = clamp(xp)
        dxp = np.where(design, dxp, 0.0)
        e = least + xp ** PENALTY * (1 - least)
        K = stiff.matrix(e)
        mg = _Multigrid(K, Ps).operator() if Ps else sp.diags(1.0 / K.diagonal())
        count = [0]
        u, info = sla.cg(K, free, x0=u, rtol=1e-6, maxiter=3000, M=mg,
                         callback=lambda _: count.__setitem__(0, count[0] + 1))
        ue = u[grid.edof]
        ce = np.einsum("ij,jk,ik->i", ue, ke, ue)
        c = float((e * ce).sum())
        dc = -PENALTY * (1 - least) * xp ** (PENALTY - 1) * ce * dxp
        dc = H.T @ (dc / Hs)
        dv = H.T @ (dxp / Hs)
        lo_, hi_ = 0.0, 1e9
        old = x
        while (hi_ - lo_) / (lo_ + hi_ + 1e-30) > 1e-4:
            mid = 0.5 * (lo_ + hi_)
            xn = np.clip(x * np.sqrt(np.maximum(-dc, 0) / (dv * mid + 1e-30)),
                         np.maximum(0, x - MOVE), np.minimum(1, x + MOVE))
            xn = clamp(np.where(design, xn, x))
            fill = clamp(project((H @ xn) / Hs, beta)[0])
            if fill[design | solid].sum() > target:
                lo_ = mid
            else:
                hi_ = mid
        x = xn
        change = float(np.abs(x - old).max())
        live = xp[design]
        grey = float(((live > GREY[0]) & (live < GREY[1])).mean()) if live.size else 0.0
        row = {"iteration": it, "compliance": c, "volume": float(xp[design | solid].sum() / region),
               "change": change, "grey": grey, "beta": beta, "cg": count[0],
               "cg_converged": info == 0, "seconds": time.monotonic() - started}
        history.append(row)
        if progress:
            progress(row)
        last = beta_i == len(betas) - 1
        if change < SETTLED and last:
            stopped = "settled"
            break
        if (change < SETTLED or it % BETA_EVERY == 0) and not last:
            beta_i += 1
    if out is not None:
        out["filtered"] = clamp((H @ x) / Hs)
    return xp, history, stopped


def full_compliance(n, design, solid, force, fixed, nu=0.3, heat=False):
    """The compliance of the whole region solid (the design that removes nothing),
    to compare the optimum with."""
    dofs, least = (1, KMIN) if heat else (3, EMIN)
    grid = Grid(*n, dofs)
    ke = ke_heat() if heat else ke_h8(nu)
    stiff = _Stiffness(grid, ke, np.asarray(fixed))
    x = (np.asarray(design, bool) | np.asarray(solid, bool)).astype(float)
    e = least + x ** PENALTY * (1 - least)
    K = stiff.matrix(e)
    Ps = prolongations(n, dofs=dofs)
    mg = _Multigrid(K, Ps).operator() if Ps else sp.diags(1.0 / K.diagonal())
    free = force.copy()
    free[fixed] = 0.0
    u, _ = sla.cg(K, free, rtol=1e-6, maxiter=3000, M=mg)
    ue = u[grid.edof]
    return float((e * np.einsum("ij,jk,ik->i", ue, ke, ue)).sum())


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


def taubin(verts, tris, iterations=15, lam=0.5, mu=-0.53, fixed_mask=None):
    """Smooths without shrinking; vertices in *fixed_mask* do not move."""
    n = len(verts)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.concatenate([e, e[:, ::-1]])
    deg = np.maximum(np.bincount(e[:, 0], minlength=n), 1).astype(float)
    v = verts.copy()
    for _ in range(iterations):
        for f in (lam, mu):
            s = np.zeros_like(v)
            np.add.at(s, e[:, 0], v[e[:, 1]])
            step = f * (s / deg[:, None] - v)
            if fixed_mask is not None:
                step[fixed_mask] = 0.0
            v = v + step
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


def smooth_surface(field, upsample=3, sigma=0.6, taubin_iterations=10, cells_solid=None):
    """(vertices in grid units, triangles) of a smooth level surface of *field*
    (the filtered density): sampled `upsample` times finer by cubic interpolation,
    blurred by `sigma` cells, and cut at the level that keeps the solid's volume
    (`cells_solid` cells' worth, else the level 0.5), then Taubin-smoothed. The
    surface follows the field between the cells instead of their staircase. Closed
    and oriented outward."""
    from scipy import ndimage
    f = np.pad(np.asarray(field, float), 2)
    n = f.shape
    axes = [(np.arange(k * upsample) + 0.5) / upsample - 0.5 for k in n]
    grid = np.meshgrid(*axes, indexing="ij")
    fine = ndimage.map_coordinates(f, grid, order=3, mode="constant", cval=0.0)
    if sigma:
        fine = ndimage.gaussian_filter(fine, sigma * upsample)
    fine = np.clip(fine, 0.0, 1.0)
    iso = 0.5
    if cells_solid:
        count = int(round(cells_solid * upsample ** 3))
        flat = fine.ravel()
        if 0 < count < flat.size:
            iso = float(np.partition(flat, flat.size - count)[flat.size - count])
            iso = min(0.8, max(0.2, iso))
    fine = unpinch(fine, iso)
    verts, tris = surface_nets(fine, iso)
    if len(tris) == 0:
        return verts, tris
    verts = taubin(verts, tris, taubin_iterations)
    verts = verts / upsample - 2.0
    if signed_volume(verts, tris) < 0:
        tris = tris[:, ::-1]
    return verts, tris
