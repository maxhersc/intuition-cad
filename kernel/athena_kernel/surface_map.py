"""One solver's surface laid on another's: what a fluid does to each small face of a body in ITS cells,
given to the triangles of the same body in another mesh, with nothing lost on the way.

The two surfaces are not the same: box cells make a staircase of a slope, and one side may be far finer.
Each face's share goes to the triangles that are near it AND look the same way (so a thin plate's upper
side is never given the lower side's pressure), in shares that add up to one, balanced so that every
triangle is served in proportion to its own area (Sinkhorn's scaling: an even pressure stays even). A
triangle no face lies on (a hollow part's inside, where another body stands against it) is given none. What
is carried this way, a force or watts, therefore keeps its total to rounding, on any two meshes. The
moment moves a little, because the triangle is not where the face was; `force` puts that right with a
turning traction, and says how large it had to be.

No FreeCAD here (`tests/test_surface_map.py`)."""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.spatial import cKDTree

ROUNDS = 12                     # of the scaling: an even pressure is then even to about a per cent
MOST = 60                       # triangles one face may serve


class Map:
    """*faces* {centres mm, normals (out of the body), areas mm2} onto *tris* of the same fields."""

    def __init__(self, faces, tris):
        c, n, a = (np.asarray(faces[k], float) for k in ("centres", "normals", "areas"))
        self.places, self.areas = np.asarray(tris["centres"], float), np.asarray(tris["areas"], float)
        self.sources, facing = c, np.asarray(tris["normals"], float)
        self.count = len(self.areas)
        # a turn of the normal costs as much as a walk of this many mm: past the steps of a
        # staircase, and past a thin plate's thickness
        self.size = max(float(np.median(np.sqrt(a))), float(np.median(np.sqrt(self.areas))))
        turn = 3 * self.size
        near = cKDTree(np.hstack([c, turn * n])).query(np.hstack([self.places, turn * facing]), workers=4)[1]
        self.off = np.linalg.norm(c[near] - self.places, axis=1)
        self.wet = (self.off <= 1.5 * np.maximum(np.sqrt(a)[near], self.size)) & ((n[near] * facing).sum(1) > 0.3)
        if not self.wet.any():
            raise ValueError("no face of the one surface lies on the other")
        self.places, facing, self.areas = self.places[self.wet], facing[self.wet], self.areas[self.wet]
        tree = cKDTree(np.hstack([self.places, turn * facing]))
        many = int(np.clip(4 * self.size ** 2 / np.median(self.areas), 6, MOST))
        many = min(many, len(self.areas))
        off, near = tree.query(np.hstack([c, turn * n]), k=many, workers=4)
        off, near = off.reshape(len(c), many), near.reshape(len(c), many)
        reach = np.maximum(np.sqrt(a), self.size)[:, None]
        weight = np.exp(-((off ** 2 - off[:, :1] ** 2) / reach ** 2)) + 1e-12
        rows = np.repeat(np.arange(len(c)), many)
        self.apart = float(np.linalg.norm(c - self.places[near[:, 0]], axis=1).max())
        # how much of the real surface each face stands for: a step of a staircase stands for less
        seen = np.maximum((n * facing[near[:, 0]]).sum(1), 0.05) * a
        want = self.areas
        w = sp.csr_matrix(((weight * want[near]).ravel(), (rows, near.ravel())), (len(c), len(want)))
        for _ in range(ROUNDS):
            w = sp.diags(seen / np.maximum(np.asarray(w.sum(1)).ravel(), 1e-300)) @ w
            got = np.asarray(w.sum(0)).ravel()
            w = w @ sp.diags(np.where(got > 0, want / np.maximum(got, 1e-300), 0.0))
        self.share = (sp.diags(1 / np.asarray(w.sum(1)).ravel()) @ w).tocsr()      # each row adds up to 1

    def carry(self, amounts):
        """What each triangle is given of the faces' *amounts* (n,) or (n, m)."""
        return self._all(self.share.T @ np.asarray(amounts, float))

    def _all(self, on_wet):
        out = np.zeros((self.count, *on_wet.shape[1:]))
        out[self.wet] = on_wet
        return out

    def force(self, forces, moment=None, total=None):
        """(N on each triangle, {what it took}): the sums of force and of moment about the origin are
        those of *forces* on the faces (or *total*, N, and *moment*, N mm, where they are known better)."""
        forces = np.asarray(forces, float)
        out = self.share.T @ forces
        total = forces.sum(0) if total is None else np.asarray(total, float)
        moment = np.cross(self.sources, forces).sum(0) if moment is None else np.asarray(moment, float)
        middle = self.areas @ self.places / self.areas.sum()
        r = self.places - middle
        push = np.outer(self.areas / self.areas.sum(), total - out.sum(0))
        short = moment - np.cross(self.places, out + push).sum(0)
        turn = np.eye(3) * (self.areas @ (r ** 2).sum(1)) - (r * self.areas[:, None]).T @ r
        extra = np.cross(np.linalg.lstsq(turn, short, rcond=1e-10)[0], r) * self.areas[:, None] + push
        size = max(float(np.linalg.norm(out, axis=1).sum()), 1e-300)
        out = out + extra
        length = max(float(np.linalg.norm(np.ptp(self.places, axis=0))), 1e-300)
        return self._all(out), {
            "force_n": total, "moment_nmm": moment,
            "force_off_n": float(np.linalg.norm(out.sum(0) - total)),
            "moment_off_nmm": float(np.linalg.norm(np.cross(self.places, out).sum(0) - moment)),
            "put_right": float(np.linalg.norm(extra, axis=1).sum()) / size,
            "moment_share": float(np.linalg.norm(short)) / (size * length)}


def mirrored(faces, forces, at, axis):
    """The faces and forces with their mirror image across the plane *axis* = *at*."""
    flip = np.ones(3)
    flip[axis] = -1
    twin = np.asarray(faces["centres"]) * flip
    twin[:, axis] += 2 * at
    out = {"centres": np.vstack([faces["centres"], twin]),
           "normals": np.vstack([faces["normals"], np.asarray(faces["normals"]) * flip]),
           "areas": np.concatenate([faces["areas"], faces["areas"]])}
    if forces is None:
        return out, None
    return out, np.vstack([forces, np.asarray(forces) * flip]) if np.ndim(forces) == 2 else \
        np.concatenate([forces, forces])
