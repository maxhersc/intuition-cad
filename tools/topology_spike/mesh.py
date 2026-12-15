"""Phase 0 spike: density field -> smooth closed triangle mesh -> binary STL.
Surface nets on a smoothed, padded field, then Taubin smoothing. Not product code."""
import struct
import sys
import numpy as np


def blur(f, passes=2):
    for _ in range(passes):
        g = f.copy()
        for ax in range(3):
            g = (np.roll(g, 1, ax) + 2 * g + np.roll(g, -1, ax)) / 4
        f = g
    return f


def surface_nets(field, iso=0.5, cell=1.0):
    """field: values at voxel centres, padded with zeros so the surface closes.
    Returns vertices (one per active cube of 8 samples) and quads as 2 triangles."""
    f = np.pad(field, 1)
    nx, ny, nz = f.shape
    inside = f > iso
    # cubes between sample points: (nx-1, ny-1, nz-1)
    corners = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
    edges = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
    sl = lambda c: (slice(c[0], nx - 1 + c[0]), slice(c[1], ny - 1 + c[1]), slice(c[2], nz - 1 + c[2]))
    vals = np.stack([f[sl(c)] for c in corners], -1)
    ins = vals > iso
    active = ins.any(-1) & ~ins.all(-1)
    idx = np.argwhere(active)
    vid = -np.ones(active.shape, np.int64)
    vid[active] = np.arange(len(idx))
    v = vals[active]
    acc = np.zeros((len(idx), 3)); cnt = np.zeros(len(idx))
    cpos = np.array(corners, float)
    for a, b in edges:
        va, vb = v[:, a], v[:, b]
        cross = (va > iso) != (vb > iso)
        t = np.where(cross, (iso - va) / np.where(va == vb, 1, vb - va), 0)
        p = cpos[a] + t[:, None] * (cpos[b] - cpos[a])
        acc[cross] += p[cross]; cnt[cross] += 1
    verts = idx + acc / cnt[:, None]
    tris = []
    # one quad per sample-grid edge that crosses the surface, joining the 4 cubes around it
    for axis in range(3):
        o1, o2 = [a for a in range(3) if a != axis]
        dims = (nx, ny, nz)
        s0 = [slice(1, n) for n in dims]; s1 = list(s0)
        s0[axis] = slice(0, dims[axis] - 1); s1[axis] = slice(1, dims[axis])
        p0 = inside[tuple(s0)]; p1 = inside[tuple(s1)]
        cross = p0 != p1
        off = np.ones(3, int); off[axis] = 0
        pts = np.argwhere(cross) + off
        flip = p0[cross]
        def cube(dx1, dx2):
            q = pts.copy(); q[:, o1] -= dx1; q[:, o2] -= dx2
            return vid[q[:, 0], q[:, 1], q[:, 2]]
        c00, c10, c11, c01 = cube(1, 1), cube(0, 1), cube(0, 0), cube(1, 0)
        good = (c00 >= 0) & (c10 >= 0) & (c11 >= 0) & (c01 >= 0)
        c00, c10, c11, c01, flip = c00[good], c10[good], c11[good], c01[good], flip[good]
        t1 = np.stack([c00, c10, c11], 1); t2 = np.stack([c00, c11, c01], 1)
        sw = flip if axis != 1 else ~flip
        t1[sw] = t1[sw][:, ::-1]; t2[sw] = t2[sw][:, ::-1]
        tris += [t1, t2]
    tris = np.concatenate(tris)
    return (verts - 1) * cell, tris


def taubin(verts, tris, iters=20, lam=0.5, mu=-0.53):
    n = len(verts)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e = np.concatenate([e, e[:, ::-1]])
    deg = np.maximum(np.bincount(e[:, 0], minlength=n), 1).astype(float)
    v = verts.copy()
    for _ in range(iters):
        for f in (lam, mu):
            s = np.zeros_like(v)
            np.add.at(s, e[:, 0], v[e[:, 1]])
            v = v + f * (s / deg[:, None] - v)
    return v


def volume(verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def write_stl(path, verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    nrm = np.cross(b - a, c - a)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-30
    data = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("x", "<u2")])
    data["n"], data["a"], data["b"], data["c"] = nrm, a, b, c
    with open(path, "wb") as fh:
        fh.write(b"topology spike".ljust(80, b" "))
        fh.write(struct.pack("<I", len(tris)))
        fh.write(data.tobytes())


def unpinch(field, iso=0.5, max_rounds=20):
    """Fill one corner of every 2x2 sample square whose inside corners touch only
    diagonally, so no edge of the surface is shared by four faces."""
    f = np.pad(field, 1).astype(float)
    for _ in range(max_rounds):
        ins = f > iso
        fixed = 0
        for a, b in ((0, 1), (0, 2), (1, 2)):
            s = [slice(None)] * 3
            def at(da, db):
                q = list(s); q[a] = slice(da, f.shape[a] - 1 + da); q[b] = slice(db, f.shape[b] - 1 + db)
                return tuple(q)
            p00, p10, p01, p11 = ins[at(0, 0)], ins[at(1, 0)], ins[at(0, 1)], ins[at(1, 1)]
            amb = (p00 & p11 & ~p10 & ~p01) | (~p00 & ~p11 & p10 & p01)
            if amb.any():
                fixed += int(amb.sum())
                # fill the outside corner(s) of each ambiguous square: p10 when p00 is in, else p00
                v = f[at(1, 0)]; m = amb & p00; v[m] = np.maximum(v[m], iso + 0.05); f[at(1, 0)] = v
                v = f[at(0, 0)]; m = amb & ~p00; v[m] = np.maximum(v[m], iso + 0.05); f[at(0, 0)] = v
        if not fixed:
            break
    return f[1:-1, 1:-1, 1:-1]


if __name__ == "__main__":
    src, out, cell = sys.argv[1], sys.argv[2], float(sys.argv[3])
    passes = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    x = np.load(src)
    v, t = surface_nets(unpinch(blur(x, passes)), 0.5, cell)
    v = taubin(v, t, 15)
    vol = volume(v, t)
    if vol < 0:
        t = t[:, ::-1]; vol = -vol
    write_stl(out, v, t)
    print(f"{src}: {len(v)} vertices, {len(t)} triangles, mesh volume {vol:.0f} mm3 "
          f"vs voxels {x.sum() * cell**3:.0f} mm3 (solid fraction {(x > 0.5).mean():.3f})")
