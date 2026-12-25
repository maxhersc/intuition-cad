"""Surfaces, cuts and streamlines of solved fields, as triangles with a value at each
corner: what `field_draw.py` paints. numpy only (scipy for a search tree), no FreeCAD,
so every cut is tested against fields that are known.

A PATCH is {points (n, 3) mm, tris (m, 3), values {name: n}, lines (k, 2) of points
drawn as edges, cells (k, 2) the mesh's own}: a value that belongs to a whole cell
has the cell's corners to itself, so a cell is one flat colour and is seen as one."""
from __future__ import annotations

import numpy as np

TET_EDGES = np.array([[0, 1], [1, 2], [2, 0], [3, 0], [3, 2], [3, 1]])      # gmsh's order of the middles


def patch(points, tris, values=None, lines=None, cells=None, body=None):
    empty = np.zeros((0, 2), dtype=np.int64)
    return {"points": np.asarray(points, dtype=float).reshape(-1, 3),
            "tris": np.asarray(tris, dtype=np.int64).reshape(-1, 3),
            "values": {k: np.asarray(v, dtype=float) for k, v in (values or {}).items()},
            "lines": empty if lines is None else np.asarray(lines, dtype=np.int64).reshape(-1, 2),
            "cells": empty if cells is None else np.asarray(cells, dtype=np.int64).reshape(-1, 2),
            "body": body}


def joined(patches):
    """Several patches as one. A name one of them lacks is NaN there: no value, drawn grey."""
    patches = [p for p in patches if len(p["tris"])]
    if not patches:
        return patch([], [])
    base = np.cumsum([0] + [len(p["points"]) for p in patches])
    names = dict.fromkeys(n for p in patches for n in p["values"])
    return patch(np.concatenate([p["points"] for p in patches]),
                 np.concatenate([p["tris"] + b for p, b in zip(patches, base)]),
                 {n: np.concatenate([p["values"].get(n, np.full(len(p["points"]), np.nan))
                                     for p in patches]) for n in names},
                 np.concatenate([p["lines"] + b for p, b in zip(patches, base)]),
                 np.concatenate([p["cells"] + b for p, b in zip(patches, base)]))


def _borders(tris, count=1):
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    pairs, times = np.unique(e, axis=0, return_counts=True)
    return pairs[times == count]


def creases(points, tris, degrees=25.0):
    """The edges where a surface turns by more than *degrees*, or ends, as pairs of points."""
    if not len(tris):
        return np.zeros((0, 2), dtype=np.int64)
    size = max(float(np.ptp(points, axis=0).max()), 1e-9)
    _, first, weld = np.unique(np.round(points / (size * 1e-6)).astype(np.int64), axis=0,
                               return_index=True, return_inverse=True)
    t = weld.ravel()[tris]
    c = points[tris]
    n = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    whose = np.tile(np.arange(len(t)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, whose = e[order], whose[order]
    same = (e[1:] == e[:-1]).all(axis=1)
    start = np.concatenate([[True], ~same])
    group = np.cumsum(start) - 1
    count = np.bincount(group)
    at = np.flatnonzero(start)
    two = count == 2
    sharp = ~two
    a, b = whose[at[two]], whose[at[two] + 1]
    sharp[np.flatnonzero(two)[np.einsum("ij,ij->i", n[a], n[b]) < np.cos(np.radians(degrees))]] = True
    return first[e[at[sharp]]]


# ── solid meshes of second-order tetrahedra ─────────────────────────────────

def skin(nodes, tris, surfaces, values, node_body=None, bodies=None):
    """The outside of a solid mesh. One corner per node and face, so an edge between
    two faces stays sharp. *node_body* and *bodies* leave out the others."""
    tris = np.asarray(tris, dtype=np.int64)
    if bodies is not None and node_body is not None:
        keep = np.isin(node_body[tris[:, 3:]], list(bodies)).all(axis=1)
        tris, surfaces = tris[keep], None if surfaces is None else np.asarray(surfaces)[keep]
    if not len(tris):
        return patch([], [])
    face = np.arange(len(tris)) if surfaces is None else np.asarray(surfaces, dtype=np.int64)
    t = np.concatenate([tris[:, [0, 3, 5]], tris[:, [3, 1, 4]], tris[:, [5, 4, 2]], tris[:, [3, 4, 5]]])
    key = np.repeat(np.tile(face, 4), 3) * len(nodes) + t.ravel()
    only, back = np.unique(key, return_inverse=True)
    node = only % len(nodes)
    out = patch(nodes[node], back.reshape(-1, 3), {k: v[node] for k, v in values.items()})
    out["node"] = node
    out["lines"] = _borders(out["tris"]) if surfaces is not None else \
        creases(out["points"], out["tris"])
    whole = back.reshape(4, -1, 3)
    # each element's own rim: corner, middle, corner
    out["cells"] = np.unique(np.sort(np.concatenate([
        whole[0][:, [0, 1]], whole[1][:, [0, 1]], whole[1][:, [1, 2]], whole[2][:, [1, 2]],
        whole[2][:, [2, 0]], whole[0][:, [2, 0]]]), axis=1), axis=0)
    return out


#: a tetrahedron of ten nodes as eight of four: the four corners, and the middle's four
_EIGHT = np.array([[0, 4, 6, 7], [4, 1, 5, 9], [6, 5, 2, 8], [7, 9, 8, 3],
                   [4, 5, 6, 7], [4, 5, 7, 9], [5, 6, 7, 8], [5, 7, 8, 9]])


def cut_tets(nodes, tets, axis, at, values, keep=None):
    """A solid mesh cut by a plane: the values on it, straight between the nodes of each
    of an element's eight parts. *keep*: which tetrahedra."""
    tets = np.asarray(tets, dtype=np.int64)
    if keep is not None:
        tets = tets[keep]
    d = nodes[:, axis] - at
    # a plane exactly through nodes would cut nothing beside them: it is moved a hair
    size = max(float(np.ptp(nodes[:, axis])), 1e-9)
    if (np.abs(d) < 1e-9 * size).any():
        d = d + (1e-7 if at <= (nodes[:, axis].max() + nodes[:, axis].min()) / 2 else -1e-7) * -size
    low, high = d[tets].min(axis=1), d[tets].max(axis=1)
    near = tets[(low < 0) & (high > 0)]
    if not len(near):
        return patch([], [])
    parts = near[:, _EIGHT].reshape(-1, 4)
    whose = np.repeat(np.arange(len(near)), 8)
    up = d[parts] > 0
    n = up.sum(axis=1)
    pieces, owner = [], []
    for count, flip in ((1, False), (3, True)):
        pick = np.flatnonzero(n == count)
        if len(pick):
            lone = (up[pick] != flip).argmax(axis=1)
            others = np.array([[1, 2, 3], [0, 2, 3], [0, 1, 3], [0, 1, 2]])[lone]
            p = parts[pick]
            a = p[np.arange(len(p)), lone]
            pieces.append(np.stack([np.stack([a, p[np.arange(len(p)), others[:, i]]], axis=1)
                                    for i in range(3)], axis=1))
            owner.append(whose[pick])
    pick = np.flatnonzero(n == 2)
    if len(pick):
        p, order = parts[pick], np.argsort(~up[pick], axis=1, kind="stable")
        a, b, c, e = (p[np.arange(len(p)), order[:, i]] for i in range(4))
        quad = [np.stack(x, axis=1) for x in ((a, c), (a, e), (b, e), (b, c))]
        for i, j, k in ((0, 1, 2), (0, 2, 3)):
            pieces.append(np.stack([quad[i], quad[j], quad[k]], axis=1))
            owner.append(whose[pick])
    pairs = np.concatenate(pieces).reshape(-1, 2)
    owner = np.concatenate(owner)
    pairs = np.sort(pairs, axis=1)
    key = pairs[:, 0] * len(nodes) + pairs[:, 1]
    only, back = np.unique(key, return_inverse=True)
    a, b = only // len(nodes), only % len(nodes)
    f = (d[a] / (d[a] - d[b]))[:, None]
    points = nodes[a] * (1 - f) + nodes[b] * f
    points[:, axis] = at
    tris = back.reshape(-1, 3)
    out = patch(points, tris, {k: v[a] * (1 - f[:, 0]) + v[b] * f[:, 0] for k, v in values.items()})
    out["pairs"], out["share"] = np.stack([a, b], axis=1), f[:, 0]
    out["lines"] = _borders(tris)
    # where one element ends and the next begins
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    who = np.tile(owner, 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, who = e[order], who[order]
    twin = np.flatnonzero((e[1:] == e[:-1]).all(axis=1) & (who[1:] != who[:-1]))
    out["cells"] = e[twin]
    return out


# ── box cells ───────────────────────────────────────────────────────────────

def _quads(corners, values):
    """Quads (n, 4, 3) as a patch of their own corners each, with a value a quad."""
    n = len(corners)
    at = np.arange(4 * n).reshape(-1, 4)
    return patch(corners.reshape(-1, 3), np.concatenate([at[:, [0, 1, 2]], at[:, [0, 2, 3]]]),
                 {k: np.repeat(v, 4) for k, v in values.items()},
                 cells=np.concatenate([at[:, [i, (i + 1) % 4]] for i in range(4)]))


def cut_boxes(edges, axis, at, values, solid, inside=()):
    """The layer of box cells the plane passes through: (the patch of the cells that have
    a value, the layer's number). *inside*: names whose value inside a body counts too."""
    edge = edges[axis]
    k = int(np.clip(np.searchsorted(edge, at, "right") - 1, 0, len(edge) - 2))
    b, c = (x for x in range(3) if x != axis)
    layer = np.take(solid, k, axis)
    i, j = (x.ravel() for x in np.meshgrid(*(np.arange(n) for n in layer.shape), indexing="ij"))
    corner = np.zeros((len(i), 4, 3))
    corner[:, :, axis] = at
    for q, (di, dj) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        corner[:, q, b], corner[:, q, c] = edges[b][i + di], edges[c][j + dj]
    got = {}
    for name, v in values.items():
        flat = np.take(v, k, axis).astype(float).ravel()
        got[name] = flat if name in inside else np.where(layer.ravel() < 0, flat, np.nan)
    return _quads(corner, got), k


def skin_of_boxes(edges, solid, body, values):
    """The faces between a body's cells and the fluid, each with the fluid cell's value: the
    staircase that was solved."""
    out = []
    mine = solid == body
    for a in range(3):
        b, c = (x for x in range(3) if x != a)
        s, f = np.moveaxis(mine, a, 0), np.moveaxis(solid < 0, a, 0)
        for up in (True, False):
            hit = np.argwhere(s[:-1] & f[1:] if up else f[:-1] & s[1:])
            if not len(hit):
                continue
            corner = np.zeros((len(hit), 4, 3))
            corner[:, :, a] = edges[a][hit[:, 0] + 1][:, None]
            turn = ((0, 0), (1, 0), (1, 1), (0, 1))
            # the face looks into the fluid, whichever way round the two other axes go
            if up != (a != 1):
                turn = turn[::-1]
            for q, (di, dj) in enumerate(turn):
                corner[:, q, b], corner[:, q, c] = edges[b][hit[:, 1] + di], edges[c][hit[:, 2] + dj]
            at = (hit[:, 0] + (1 if up else 0), hit[:, 1], hit[:, 2])
            out.append(_quads(corner, {k: np.moveaxis(v, a, 0)[at] for k, v in values.items()}))
    got = joined(out)
    got["lines"] = creases(got["points"], got["tris"], 45)
    return got


# ── cells of any shape (OpenFOAM's), as faces with an owner on each side ────

def cut_cells(points, starts, labels, owner, neighbour, axis, at, values):
    """Cells of any convex shape cut by a plane, each piece with its cell's value. *starts* and
    *labels*: each face's corners; *owner* (of every face), *neighbour* (of the first ones)."""
    d = points[:, axis] - at
    size = max(float(np.abs(d).max()), 1e-12)
    d = np.where(np.abs(d) < 1e-9 * size, 1e-9 * size, d)
    count = np.diff(starts)
    face = np.repeat(np.arange(len(count)), count)
    follow = np.arange(len(labels)) + 1
    follow[starts[1:][count > 0] - 1] = starts[:-1][count > 0]
    a, b = labels, labels[follow]
    cross = np.flatnonzero((d[a] > 0) != (d[b] > 0))
    if not len(cross):
        return patch([], [])
    # a convex face is crossed twice: those two spots are one side of each cell's cut
    f = (d[a[cross]] / (d[a[cross]] - d[b[cross]]))[:, None]
    spot = points[a[cross]] * (1 - f) + points[b[cross]] * f
    spot[:, axis] = at
    of = face[cross]
    first = np.concatenate([[True], of[1:] != of[:-1]])
    rank = np.arange(len(of)) - np.flatnonzero(first)[np.cumsum(first) - 1]
    lead = np.flatnonzero((rank % 2 == 0) & np.concatenate([of[1:] == of[:-1], [False]]))
    ends = np.stack([spot[lead], spot[lead + 1]], axis=1)
    of = of[lead]
    inner = of < len(neighbour)
    cell = np.concatenate([owner[of], neighbour[of[inner]]])
    ends = np.concatenate([ends, ends[inner]])
    order = np.argsort(cell, kind="stable")
    cell, ends = cell[order], ends[order]
    ids, start, sides = np.unique(cell, return_index=True, return_counts=True)
    which = np.repeat(np.arange(len(ids)), sides)
    middle = np.add.reduceat(ends.mean(axis=1), start, axis=0) / sides[:, None]
    # a fan from the middle of each cut; a side is turned to face along +axis
    u, v = [(1, 2), (2, 0), (0, 1)][axis]
    p, q = ends[:, 0] - middle[which], ends[:, 1] - middle[which]
    turn = p[:, u] * q[:, v] - p[:, v] * q[:, u] < 0
    ends[turn] = ends[turn][:, ::-1]
    n = len(ends)
    corners = np.concatenate([ends.reshape(-1, 3), middle])
    tris = np.stack([np.arange(n) * 2, np.arange(n) * 2 + 1, 2 * n + which], axis=1)
    whose = np.concatenate([np.repeat(ids[which], 2), ids])
    return patch(corners, tris, {k: x[whose] for k, x in values.items()},
                 cells=np.stack([np.arange(n) * 2, np.arange(n) * 2 + 1], axis=1))


def polygons(points, faces, values):
    """Faces of any number of corners, each one flat colour."""
    corners, tris, whose, cells, base = [], [], [], [], 0
    sides = np.array([len(f) for f in faces])
    for k in np.unique(sides):
        at = np.flatnonzero(sides == k)
        p = points[np.array([faces[i] for i in at])]
        n = len(at)
        own = np.arange(n * k).reshape(n, k) + base
        corners.append(p.reshape(-1, 3))
        whose.append(np.repeat(at, k))
        tris += [own[:, [0, i, i + 1]] for i in range(1, k - 1)]
        cells += [np.stack([own[:, i], own[:, (i + 1) % k]], axis=1) for i in range(k)]
        base += n * k
    whose = np.concatenate(whose)
    out = patch(np.concatenate(corners), np.concatenate(tris), {n: v[whose] for n, v in values.items()},
                cells=np.concatenate(cells))
    out["lines"] = creases(out["points"], out["tris"], 30)
    return out


# ── streamlines ─────────────────────────────────────────────────────────────

class BoxFlow:
    """The velocity anywhere among box cells, straight between their middles; None in a body."""

    def __init__(self, edges, speed, solid):
        self.edges = edges
        self.mid = [(e[:-1] + e[1:]) / 2 for e in edges]
        self.speed, self.solid = speed, solid
        self.low, self.high = (np.array([e[i] for e in edges]) for i in (0, -1))

    def __call__(self, p):
        out, ok = np.zeros_like(p), ((p >= self.low) & (p <= self.high)).all(axis=1)
        cell = [np.clip(np.searchsorted(e, p[:, a], "right") - 1, 0, len(e) - 2) for a, e in enumerate(self.edges)]
        ok &= self.solid[tuple(cell)] < 0
        low, share = [], []
        for a, m in enumerate(self.mid):
            i = np.clip(np.searchsorted(m, p[:, a], "right") - 1, 0, max(len(m) - 2, 0))
            low.append(i)
            wide = m[np.minimum(i + 1, len(m) - 1)] - m[i]
            share.append(np.clip(np.divide(p[:, a] - m[i], wide, out=np.zeros(len(p)), where=wide > 0), 0, 1))
        for corner in np.ndindex(2, 2, 2):
            w = np.prod([share[a] if c else 1 - share[a] for a, c in enumerate(corner)], axis=0)
            at = tuple(np.minimum(low[a] + c, len(self.mid[a]) - 1) for a, c in enumerate(corner))
            out += w[:, None] * self.speed[at]
        return out, ok


class CellFlow:
    """The velocity anywhere among cells of any shape, from the middles of the nearest ones."""

    def __init__(self, middles, speed, size, low, high):
        from scipy.spatial import cKDTree
        self.tree, self.speed, self.size = cKDTree(middles), speed, size
        self.low, self.high = low, high

    def __call__(self, p):
        far, at = self.tree.query(p, k=8)
        w = 1 / np.maximum(far, 1e-9) ** 2
        out = (w[..., None] * self.speed[at]).sum(axis=1) / w.sum(axis=1)[:, None]
        # nearer to no cell than that cell is wide: in a body, or outside
        ok = far[:, 0] <= 1.0 * self.size[at[:, 0]]
        return out, ok & (p >= self.low).all(axis=1) & (p <= self.high).all(axis=1)


def streamlines(flow, seeds, step, most=600):
    """The paths through *seeds*, both ways, in steps of *step* mm (fourth-order Runge-Kutta
    along the direction of flow): [(points, speeds)]."""
    out = []
    for way in (-1.0, 1.0):
        p = np.array(seeds, dtype=float)
        v, live = flow(p)
        path, fast = [p.copy()], [np.where(live, np.linalg.norm(v, axis=1), np.nan)]
        typical = max(float(np.nanmax(np.where(live, np.linalg.norm(v, axis=1), 0))), 1e-30)

        def way_at(q):
            u, ok = flow(q)
            size = np.linalg.norm(u, axis=1)
            return u / np.maximum(size, 1e-30)[:, None] * way, ok & (size > 1e-4 * typical), size
        for _ in range(most):
            if not live.any():
                break
            a, k1, _ = way_at(p)
            b, k2, _ = way_at(p + a * step / 2)
            c, k3, _ = way_at(p + b * step / 2)
            d, k4, _ = way_at(p + c * step)
            live = live & k1 & k2 & k3 & k4
            p = np.where(live[:, None], p + (a + 2 * b + 2 * c + d) * step / 6, p)
            _, ok, size = way_at(p)
            live = live & ok
            path.append(p.copy())
            fast.append(np.where(live, size, np.nan))
        out.append((np.array(path), np.array(fast)))
    lines = []
    for i in range(len(seeds)):
        back, ahead = (w[1][:, i] == w[1][:, i] for w in out)
        p = np.concatenate([out[0][0][back, i][::-1], out[1][0][ahead, i][1:]])
        s = np.concatenate([out[0][1][back, i][::-1], out[1][1][ahead, i][1:]])
        if len(p) > 3:
            lines.append((p, s))
    return lines


def tubes(lines, radius, sides=6, name="speed"):
    """Lines as thin round tubes, so the renderer that draws solids draws them."""
    out = []
    turn = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    for p, s in lines:
        along = np.gradient(p, axis=0)
        along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
        up = np.tile([0.0, 0.0, 1.0], (len(p), 1))
        up[np.abs(along[:, 2]) > 0.9] = [1.0, 0.0, 0.0]
        a = np.cross(along, up)
        a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-30)
        b = np.cross(along, a)
        ring = p[:, None] + radius * (np.cos(turn)[None, :, None] * a[:, None] + np.sin(turn)[None, :, None] * b[:, None])
        i = (np.arange(len(p) - 1)[:, None] * sides + np.arange(sides)).ravel()
        j = (np.arange(len(p) - 1)[:, None] * sides + (np.arange(sides) + 1) % sides).ravel()
        tris = np.concatenate([np.stack([i, j, j + sides], 1), np.stack([i, j + sides, i + sides], 1)])
        out.append(patch(ring.reshape(-1, 3), tris, {name: np.repeat(s, sides)}))
    return joined(out)
