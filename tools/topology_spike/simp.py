"""Phase 0 spike: 3D SIMP with density filter, Heaviside projection, OC updates,
and multigrid-preconditioned CG. Not product code."""
import time
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla


def ke_h8(nu=0.3):
    g = 1 / np.sqrt(3)
    nod = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                    [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], float)
    lam = nu / ((1 + nu) * (1 - 2 * nu)); mu = 1 / (2 * (1 + nu))
    D = np.zeros((6, 6)); D[:3, :3] = lam; D[range(3), range(3)] += 2 * mu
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
                    B[0, 3*i] = x; B[1, 3*i+1] = y; B[2, 3*i+2] = z
                    B[3, 3*i] = y; B[3, 3*i+1] = x
                    B[4, 3*i+1] = z; B[4, 3*i+2] = y
                    B[5, 3*i] = z; B[5, 3*i+2] = x
                K += B.T @ D @ B / 8
    return K


def interp_1d(n):
    """Linear interpolation from n//2+1 coarse nodes to n+1 fine nodes (n even)."""
    nc = n // 2
    rows, cols, vals = [], [], []
    for i in range(n + 1):
        if i % 2 == 0:
            rows.append(i); cols.append(i // 2); vals.append(1.0)
        else:
            rows += [i, i]; cols += [i // 2, i // 2 + 1]; vals += [0.5, 0.5]
    return sp.csr_matrix((vals, (rows, cols)), shape=(n + 1, nc + 1))


class Grid:
    def __init__(self, nx, ny, nz):
        self.n = (nx, ny, nz)
        self.ne = nx * ny * nz
        nid = np.arange((nx+1)*(ny+1)*(nz+1)).reshape(nx+1, ny+1, nz+1)
        self.nid = nid
        i, j, k = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
        i, j, k = i.ravel(), j.ravel(), k.ravel()
        cn = np.stack([nid[i, j, k], nid[i+1, j, k], nid[i+1, j+1, k], nid[i, j+1, k],
                       nid[i, j, k+1], nid[i+1, j, k+1], nid[i+1, j+1, k+1], nid[i, j+1, k+1]], 1)
        self.edof = (3 * cn[:, :, None] + np.arange(3)).reshape(self.ne, 24)
        self.iK = np.repeat(self.edof, 24, 1).ravel()
        self.jK = np.tile(self.edof, 24).ravel()
        self.ndof = 3 * nid.size


def multigrid_levels(n, levels):
    """Prolongations for node-based geometric multigrid on the dof vector."""
    Ps, dims = [], list(n)
    for _ in range(levels):
        if any(d % 2 for d in dims) or min(dims) < 4:
            break
        Px, Py, Pz = (interp_1d(d) for d in dims)
        Pn = sp.kron(sp.kron(Px, Py), Pz).tocsr()
        Ps.append(sp.kron(Pn, sp.identity(3)).tocsr())
        dims = [d // 2 for d in dims]
    return Ps


class MG:
    def __init__(self, A, Ps, nu=2, omega=0.6):
        self.As = [A]
        for P in Ps:
            self.As.append((P.T @ self.As[-1] @ P).tocsr())
        self.Ps, self.nu, self.omega = Ps, nu, omega
        self.Dinv = [1.0 / A.diagonal() for A in self.As]
        self.coarse = sla.splu(self.As[-1].tocsc())

    def vcycle(self, lvl, b):
        if lvl == len(self.Ps):
            return self.coarse.solve(b)
        A, Di, w = self.As[lvl], self.Dinv[lvl], self.omega
        x = w * Di * b
        for _ in range(self.nu - 1):
            x += w * Di * (b - A @ x)
        r = b - A @ x
        x += self.Ps[lvl] @ self.vcycle(lvl + 1, self.Ps[lvl].T @ r)
        for _ in range(self.nu):
            x += w * Di * (b - A @ x)
        return x

    def op(self):
        n = self.As[0].shape[0]
        return sla.LinearOperator((n, n), matvec=lambda b: self.vcycle(0, b))


def density_filter(grid, rmin):
    nx, ny, nz = grid.n
    r = int(np.ceil(rmin)) - 1
    idx = np.arange(grid.ne).reshape(nx, ny, nz)
    rows, cols, vals = [], [], []
    for di in range(-r, r + 1):
        for dj in range(-r, r + 1):
            for dk in range(-r, r + 1):
                w = rmin - np.sqrt(di*di + dj*dj + dk*dk)
                if w <= 0:
                    continue
                a = idx[max(0, -di):nx - max(0, di), max(0, -dj):ny - max(0, dj), max(0, -dk):nz - max(0, dk)]
                b = idx[max(0, di):nx - max(0, -di) or None, max(0, dj):ny - max(0, -dj) or None, max(0, dk):nz - max(0, -dk) or None]
                rows.append(a.ravel()); cols.append(b.ravel()); vals.append(np.full(a.size, w))
    H = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(grid.ne, grid.ne))
    Hs = np.asarray(H.sum(1)).ravel()
    return H, Hs


def heaviside(xt, beta, eta=0.5):
    d = np.tanh(beta * eta) + np.tanh(beta * (1 - eta))
    xp = (np.tanh(beta * eta) + np.tanh(beta * (xt - eta))) / d
    dx = beta * (1 - np.tanh(beta * (xt - eta)) ** 2) / d
    return xp, dx


def solve_simp(nx, ny, nz, volfrac, F, fixed, rmin=1.5, penal=3.0, maxit=80, use_mg=True,
               passive_solid=None, passive_void=None, beta_steps=(1, 2, 4, 8, 16), verbose=True,
               tol=1e-3, log=None):
    grid = Grid(nx, ny, nz)
    KE = ke_h8()
    Emin, E0 = 1e-9, 1.0
    H, Hs = density_filter(grid, rmin)
    Ps = multigrid_levels(grid.n, 4) if use_mg else []
    free_mask = np.ones(grid.ndof, bool); free_mask[fixed] = False
    keep = sp.diags(free_mask.astype(float))
    fix = sp.diags((~free_mask).astype(float))
    x = np.full(grid.ne, volfrac)
    if passive_solid is not None:
        x[passive_solid] = 1.0
    if passive_void is not None:
        x[passive_void] = 0.0
    u = np.zeros(grid.ndof)
    beta_i, beta = 0, beta_steps[0]
    history = []
    t_all = time.time()
    loop = 0
    while loop < maxit:
        loop += 1
        t0 = time.time()
        xt = (H @ x) / Hs
        xp, dxp = heaviside(xt, beta)
        if passive_solid is not None:
            xp[passive_solid] = 1.0
        if passive_void is not None:
            xp[passive_void] = 0.0
        sK = (KE.ravel()[None, :] * (Emin + xp ** penal * (E0 - Emin))[:, None]).ravel()
        K = sp.coo_matrix((sK, (grid.iK, grid.jK)), shape=(grid.ndof, grid.ndof)).tocsr()
        K = (keep @ K @ keep + fix).tocsr()
        f = F * free_mask
        ta = time.time() - t0; t1 = time.time()
        if use_mg:
            M = MG(K, Ps).op()
        else:
            M = sp.diags(1.0 / K.diagonal())
        tsetup = time.time() - t1; t2 = time.time()
        its = [0]
        u, info = sla.cg(K, f, x0=u, rtol=1e-6, maxiter=2000, M=M, callback=lambda _: its.__setitem__(0, its[0] + 1))
        tsolve = time.time() - t2
        ue = u[grid.edof]
        ce = np.einsum("ij,jk,ik->i", ue, KE, ue)
        c = float(((Emin + xp ** penal * (E0 - Emin)) * ce).sum())
        dc = -penal * (E0 - Emin) * xp ** (penal - 1) * ce * dxp
        dv = np.ones(grid.ne) * dxp
        dc = H.T @ (dc / Hs); dv = H.T @ (dv / Hs)
        # OC update with bisection on the volume of the projected field
        l1, l2, move = 0.0, 1e9, 0.1
        xold = x.copy()
        while (l2 - l1) / (l1 + l2 + 1e-30) > 1e-4:
            lm = 0.5 * (l1 + l2)
            xn = np.clip(x * np.sqrt(np.maximum(-dc, 0) / (dv * lm + 1e-30)), np.maximum(0, x - move), np.minimum(1, x + move))
            if passive_solid is not None:
                xn[passive_solid] = 1.0
            if passive_void is not None:
                xn[passive_void] = 0.0
            xpn, _ = heaviside((H @ xn) / Hs, beta)
            if xpn.mean() > volfrac:
                l1 = lm
            else:
                l2 = lm
        x = xn
        change = np.abs(x - xold).max()
        grey = float(((xp > 0.1) & (xp < 0.9)).mean())
        history.append(dict(it=loop, c=c, vol=float(xp.mean()), change=change, grey=grey,
                            t_asm=ta, t_setup=tsetup, t_solve=tsolve, cg=its[0], beta=beta))
        if verbose:
            msg = (f"it {loop:3d} c {c:10.4f} vol {xp.mean():.3f} ch {change:.3f} grey {grey:.3f} "
                   f"beta {beta:4.0f} | asm {ta:.2f}s mg {tsetup:.2f}s cg {tsolve:.2f}s ({its[0]} it)")
            print(msg, flush=True)
            if log:
                log.write(msg + "\n"); log.flush()
        if (change < tol or loop % 25 == 0) and beta_i < len(beta_steps) - 1:
            beta_i += 1; beta = beta_steps[beta_i]
        elif change < tol and beta_i == len(beta_steps) - 1:
            break
    return xp.reshape(nx, ny, nz), history, time.time() - t_all


def cantilever(nx, ny, nz):
    """Fixed on x=0, a downward line load on the free end's bottom edge middle."""
    g = Grid(nx, ny, nz)
    fixed = (3 * g.nid[0].ravel()[:, None] + np.arange(3)).ravel()
    F = np.zeros(g.ndof)
    nodes = g.nid[nx, :, 0].ravel()
    F[3 * nodes + 2] = -1.0 / len(nodes)
    return F, fixed
