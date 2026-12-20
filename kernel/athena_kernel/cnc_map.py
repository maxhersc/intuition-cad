"""The height maps of the CNC check (CNC_SIM.md section 2), numpy and scipy only.

One cubic grid in the body's axes. `cast` shoots a ray through every column along an
axis and gives, per column, where the solid's surface is met first and last and which
cells are inside. `machined` is what a cutter's shape leaves of a height map: the grey
closing of the map by the tool, held up by the holder when a stickout is stated.

Heights are measured along the direction the tool comes from: larger is nearer the
spindle. A column with nothing in it is at `floor`, the far end of the grid.
"""
import math

import numpy as np
from scipy import ndimage

#: Column centres are cast this fraction of a cell off centre, so a ray does not run
#: down an edge two triangles share and count it twice.
JITTER = (1.3e-6, 0.8e-6)


class Grid:
    """Cells of side `step` from `low`; `shape` cells along x, y, z."""

    def __init__(self, low, high, step):
        self.low = np.asarray(low, float)
        self.step = float(step)
        self.shape = tuple(max(1, int(math.ceil((h - l) / step - 1e-6)))
                           for l, h in zip(low, high))

    @property
    def cells(self):
        return self.shape[0] * self.shape[1] * self.shape[2]

    def centres(self, axis):
        return self.low[axis] + (np.arange(self.shape[axis]) + 0.5) * self.step


def cast(grid, tris, axis):
    """Rays along *axis* through every column of the two other axes (taken in x, y, z
    order), against triangles T x 3 x 3. Returns (inside, lowest, highest, odd):
    `inside` bool with the ray's axis LAST, the lowest and highest hit per column
    (+inf / -inf where nothing is met) and how many columns met an odd number of
    surfaces (their insides are read up to the last whole pair)."""
    a, b = [i for i in range(3) if i != axis]
    na, nb, nc = grid.shape[a], grid.shape[b], grid.shape[axis]
    s = grid.step
    low_a = grid.low[a] + 0.5 * s + JITTER[0] * s
    low_b = grid.low[b] + 0.5 * s + JITTER[1] * s
    pa, pb, pc = tris[:, :, a], tris[:, :, b], tris[:, :, axis]
    i0 = np.clip(np.ceil((pa.min(1) - low_a) / s), 0, na).astype(np.int64)
    i1 = np.clip(np.floor((pa.max(1) - low_a) / s) + 1, 0, na).astype(np.int64)
    j0 = np.clip(np.ceil((pb.min(1) - low_b) / s), 0, nb).astype(np.int64)
    j1 = np.clip(np.floor((pb.max(1) - low_b) / s) + 1, 0, nb).astype(np.int64)
    wide = np.maximum(i1 - i0, 0)
    count = wide * np.maximum(j1 - j0, 0)
    det = ((pa[:, 1] - pa[:, 0]) * (pb[:, 2] - pb[:, 0])
           - (pa[:, 2] - pa[:, 0]) * (pb[:, 1] - pb[:, 0]))
    count[np.abs(det) < 1e-12] = 0       # seen edge on: it covers no column
    cols, zs = [], []
    ends = np.cumsum(count)
    start = 0
    while start < len(tris):
        base = ends[start - 1] if start else 0
        stop = max(start + 1, int(np.searchsorted(ends, base + 2_000_000, "right")))
        n = count[start:stop]
        total = int(n.sum())
        if total:
            t = np.repeat(np.arange(start, stop), n)
            k = np.arange(total) - np.repeat(np.cumsum(n) - n, n)
            i = i0[t] + k % wide[t]
            j = j0[t] + k // wide[t]
            x, y = low_a + i * s, low_b + j * s
            dx, dy = x - pa[t, 0], y - pb[t, 0]
            u = (dx * (pb[t, 2] - pb[t, 0]) - (pa[t, 2] - pa[t, 0]) * dy) / det[t]
            v = ((pa[t, 1] - pa[t, 0]) * dy - dx * (pb[t, 1] - pb[t, 0])) / det[t]
            hit = (u >= 0) & (v >= 0) & (u + v <= 1)
            t, u, v = t[hit], u[hit], v[hit]
            cols.append((i[hit] * nb + j[hit]))
            zs.append(pc[t, 0] + u * (pc[t, 1] - pc[t, 0]) + v * (pc[t, 2] - pc[t, 0]))
        start = stop
    lowest = np.full(na * nb, np.inf)
    highest = np.full(na * nb, -np.inf)
    inside = np.zeros((na * nb, nc + 1), np.int32)
    odd = 0
    if cols:
        col, z = np.concatenate(cols), np.concatenate(zs)
        order = np.lexsort((z, col))
        col, z = col[order], z[order]
        np.minimum.at(lowest, col, z)
        np.maximum.at(highest, col, z)
        first = np.r_[True, col[1:] != col[:-1]]
        rank = np.arange(len(col)) - np.maximum.accumulate(np.where(first, np.arange(len(col)), 0))
        odd = int((np.bincount(col, minlength=na * nb) % 2).sum())
        enter = np.nonzero((rank % 2 == 0) & np.r_[col[1:] == col[:-1], False])[0]
        base = grid.low[axis] + 0.5 * s
        k0 = np.clip(np.ceil((z[enter] - base) / s), 0, nc).astype(np.int64)
        k1 = np.clip(np.ceil((z[enter + 1] - base) / s), 0, nc).astype(np.int64)
        np.add.at(inside, (col[enter], k0), 1)
        np.add.at(inside, (col[enter], k1), -1)
    inside = np.cumsum(inside[:, :nc], axis=1) > 0
    return (inside.reshape(na, nb, nc), lowest.reshape(na, nb), highest.reshape(na, nb), odd)


def radius_cells(radius, step):
    """The offsets (in cells) a disk of *radius* covers along an axis. A wall's face
    lies half a cell beyond the last empty cell centre, so a tool stands half a cell
    more than its offsets from it: the disk is `radius - step/2`, which lets a slot
    exactly as wide as the cutter admit it."""
    return int(math.floor(radius / step - 0.5 + 1e-6))


def disk(radius, step):
    """(footprint, distances) of the disk on the grid."""
    n = max(0, radius_cells(radius, step))
    i, j = np.mgrid[-n:n + 1, -n:n + 1]
    r = np.hypot(i, j) * step
    mask = r <= radius - 0.5 * step + 1e-9
    mask[n, n] = True
    return mask, r


def _flat_max(height, footprint, floor):
    """Grey dilation of *height* by a flat disk: one line maximum per row of the disk."""
    n = footprint.shape[0] // 2
    out = np.full(height.shape, floor, float)
    widths: dict = {}
    for row in range(-n, n + 1):
        half = int(footprint[row + n].sum()) // 2
        if not footprint[row + n].any():
            continue
        if half not in widths:
            widths[half] = ndimage.maximum_filter1d(height, 2 * half + 1, axis=1,
                                                    mode="constant", cval=floor)
        shifted = widths[half]
        if row >= 0:
            out[row:] = np.maximum(out[row:], shifted[:out.shape[0] - row]) if row else \
                np.maximum(out, shifted)
        else:
            out[:row] = np.maximum(out[:row], shifted[-row:])
    return out


def dilate(height, radius, step, floor, ball=False):
    """Lowest tip height at every column for a tool of *radius* over *height*."""
    mask, r = disk(radius, step)
    if not ball:
        return _flat_max(height, mask, floor)
    profile = radius - np.sqrt(np.clip(radius * radius - r * r, 0, None))
    return ndimage.grey_dilation(height, footprint=mask, structure=np.where(mask, -profile, 0.0),
                                 mode="constant", cval=floor)


def erode(tip, radius, step, ceiling, ball=False):
    """The surface left when the tool has been at every column's *tip*."""
    return -dilate(-tip, radius, step, -ceiling, ball)


def machined(height, step, floor, radius, ball=False, stickout=None, holder_radius=None):
    """The height map a tool leaves: never below *height*. Padded so a tool may stand
    outside the grid, where there is nothing."""
    reach = max(radius, holder_radius or 0.0)
    pad = max(0, radius_cells(reach, step)) + 2
    h = np.pad(height, pad, constant_values=floor)
    tip = dilate(h, radius, step, floor, ball)
    if stickout is not None:
        tip = np.maximum(tip, dilate(h, holder_radius or radius, step, floor) - stickout)
    top = float(tip.max()) + radius + 1.0
    return np.maximum(erode(tip, radius, step, top, ball), h)[pad:-pad, pad:-pad]


def regions(mask, most=None):
    """The connected regions of *mask* that are somewhere two cells thick, as a label
    array and their count, and the number of cells in the thinner ones."""
    labels, n = ndimage.label(mask, structure=np.ones((3, 3, 3)))
    if not n:
        return labels, 0, 0
    core = ndimage.binary_erosion(mask, structure=np.ones((2, 2, 2)))
    kept = np.unique(labels[core])
    kept = kept[kept > 0]
    table = np.zeros(n + 1, np.int64)
    table[kept] = np.arange(1, len(kept) + 1)
    out = table[labels]
    return out, len(kept), int(mask.sum() - (out > 0).sum())
