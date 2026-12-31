"""What the design page draws of the last `flow`: streamlines through the solved
velocity field and the pressure on the bodies' surfaces.

The picture only: nothing is solved again. `got` is what `flow` kept (the face
velocities in m/s, the pressure in Pa, which cells are solid, the cells' ends in
mm, the bodies' shapes where they were solved). Positions are mm, world, Z up.
The pressure at a surface point is read from the fluid cells beside it: the
solver's cells are boxes, so a slanted or round skin reads a staircase's
pressure."""
import base64

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

#: Streamlines drawn, candidates they are chosen from, and points kept of each.
LINES, CANDIDATES, POINTS = 60, 1600, 160
#: Across and up, the places a stream's lines start from.
RAKE = (5, 11)
MOST_STEPS = 700
#: Triangles of all the skins together.
MOST_TRIANGLES = 30_000


def _b64(values, kind):
    return base64.b64encode(np.ascontiguousarray(values, dtype=kind).tobytes()).decode("ascii")


class _Field:
    """Values stood at *lines* (one rising list of places per axis), read
    between them; past the first and last the nearest is held."""

    def __init__(self, values, lines):
        self.v, self.lines = np.asarray(values, float), lines

    def __call__(self, at):
        low, part = [], []
        for a, line in enumerate(self.lines):
            f = np.interp(at[:, a], line, np.arange(len(line)))
            i = np.minimum(f.astype(int), max(len(line) - 2, 0))
            low.append(i)
            part.append(f - i)
        out = 0.0
        for corner in np.ndindex(2, 2, 2):
            weight, index = 1.0, []
            for a, c in enumerate(corner):
                index.append(np.minimum(low[a] + c, len(self.lines[a]) - 1))
                weight = weight * (part[a] if c else 1 - part[a])
            out = out + weight * self.v[tuple(index)]
        return out


class _Box:
    """The solved box cells."""

    def __init__(self, got):
        self.edges = [np.asarray(e, float) for e in got["edges"]]
        self.mid = [(e[:-1] + e[1:]) / 2 for e in self.edges]
        self.lo = np.array([e[0] for e in self.edges])
        self.hi = np.array([e[-1] for e in self.edges])
        self.cell = float(min(np.diff(e).min() for e in self.edges))
        self.solid = np.asarray(got["solid"], bool)
        self.u = [_Field(got["u"][a], [self.edges[b] if a == b else self.mid[b] for b in range(3)])
                  for a in range(3)]

    def velocity(self, at):
        return np.stack([f(at) for f in self.u], 1)

    def open(self, at):
        """Which of the points are inside the box and in fluid."""
        inside = ((at >= self.lo) & (at <= self.hi)).all(1)
        cell = tuple(np.clip(np.searchsorted(self.edges[a], at[:, a], "right") - 1, 0,
                             self.solid.shape[a] - 1) for a in range(3))
        return inside & ~self.solid[cell]


def _seeds(box, boxes, fastest):
    """Places the lines are drawn through: spread evenly, most of them near the
    bodies, and only where something moves."""
    rng = np.random.default_rng(0)
    spans = [(box.lo, box.hi, 1)]
    if boxes:
        low, high = np.min([b[0] for b in boxes], 0), np.max([b[1] for b in boxes], 0)
        margin = 0.15 * (high - low).max()
        spans.append((np.maximum(low - margin, box.lo), np.minimum(high + margin, box.hi), 3))
    share = CANDIDATES // sum(n for _, _, n in spans)
    at = np.concatenate([lo + rng.random((share * n, 3)) * (hi - lo) for lo, hi, n in spans])
    at = at[box.open(at)]
    at = at[np.linalg.norm(box.velocity(at), axis=1) > 0.04 * fastest] if len(at) else at
    if len(at) <= LINES:
        return at
    # the farthest of the rest from those already taken, again and again
    taken = [0]
    far = np.linalg.norm(at - at[0], axis=1)
    while len(taken) < LINES:
        taken.append(int(far.argmax()))
        far = np.minimum(far, np.linalg.norm(at - at[taken[-1]], axis=1))
    return at[taken]


def _march(box, seeds, way, step, fastest):
    """Each seed carried *way* (+1 downstream, -1 up) in steps of *step* mm:
    (places, speeds m/s, seconds taken from the seed), per step, and how many
    of them each line has."""
    at = seeds.copy()
    speed = np.linalg.norm(box.velocity(at), axis=1)
    places, speeds, times = [at.copy()], [speed], [np.zeros(len(at))]
    count, alive = np.ones(len(at), int), np.ones(len(at), bool)
    slow = 0.01 * fastest
    for _ in range(MOST_STEPS):
        v = box.velocity(at)
        half = at + way * 0.5 * step * v / np.maximum(np.linalg.norm(v, axis=1), 1e-12)[:, None]
        v = box.velocity(half)
        new = at + way * step * v / np.maximum(np.linalg.norm(v, axis=1), 1e-12)[:, None]
        alive &= (np.linalg.norm(v, axis=1) > slow) & box.open(new)
        if not alive.any():
            break
        at = np.where(alive[:, None], new, at)
        times.append(times[-1] + np.where(alive, step / 1000 / np.maximum(
            np.linalg.norm(v, axis=1), slow), 0))
        places.append(at.copy())
        speeds.append(np.linalg.norm(box.velocity(at), axis=1))
        count += alive
    return np.array(places), np.array(speeds), np.array(times), count


def _wind(box):
    """(axis, +1 or -1) of a stream through the box, or None where it has none."""
    mean = [float(f.v.mean()) for f in box.u]
    fastest = max(float(np.abs(f.v).max()) for f in box.u)
    axis = int(np.argmax(np.abs(mean)))
    if abs(mean[axis]) < 0.3 * fastest:
        return None
    return axis, 1 if mean[axis] > 0 else -1


def _rake(box, boxes, wind):
    """Starts in a few upright sheets ahead of the bodies, as smoke in a wind
    tunnel: evenly spaced, so each line can be followed."""
    axis, way = wind
    low, high = np.min([b[0] for b in boxes], 0), np.max([b[1] for b in boxes], 0)
    size = high - low
    across, up = [a for a in range(3) if a != axis] if axis != 2 else (1, 0)
    start = low[axis] - 0.5 * size.max() if way > 0 else high[axis] + 0.5 * size.max()
    # from the middle away from where the page looks (the stream going left to
    # right), so few lines cross in front of the part
    far = float(np.cross([0, 0, 1], way * np.eye(3)[axis])[across]) or 1.0
    middle = (low[across] + high[across]) / 2
    seeds = []
    for a in np.linspace(middle, middle + np.sign(far) * 0.75 * size[across], RAKE[0]):
        for b in np.linspace(low[up] - 0.45 * size[up], high[up] + 0.45 * size[up], RAKE[1]):
            at = np.zeros(3)
            at[axis], at[across], at[up] = start, a, b
            seeds.append(at)
    seeds = np.clip(np.array(seeds), box.lo + 0.5 * box.cell, box.hi - 0.5 * box.cell)
    return seeds[box.open(seeds)]


def _smooth(places):
    for _ in range(3):
        places = np.concatenate([places[:1], (places[:-2] + 2 * places[1:-1] + places[2:]) / 4,
                                 places[-1:]])
    return places


def streamlines(box, boxes, fastest):
    """[(places, speeds, seconds from the line's start)], one per line, each in
    the order the fluid runs along it."""
    wind = _wind(box) if boxes else None
    seeds = _rake(box, boxes, wind) if wind else _seeds(box, boxes, fastest)
    if not len(seeds):
        return []
    step = max(0.6 * box.cell, float(np.linalg.norm(box.hi - box.lo)) / MOST_STEPS)
    down = _march(box, seeds, 1, step, fastest)
    up = _march(box, seeds, -1, step, fastest)
    out = []
    for i in range(len(seeds)):
        m, n = up[3][i], down[3][i]
        places = np.concatenate([up[0][:m, i][::-1], down[0][1:n, i]])
        speeds = np.concatenate([up[1][:m, i][::-1], down[1][1:n, i]])
        times = np.concatenate([-up[2][:m, i][::-1], down[2][1:n, i]])
        if wind:      # a line is cut where it turns back into the wake's eddies
            back = np.flatnonzero(np.diff(places[:, wind[0]]) * wind[1] < 0)
            end = back[0] + 1 if len(back) else len(places)
            places, speeds, times = places[:end], speeds[:end], times[:end]
        if len(places) < 6:
            continue
        places = _smooth(places)
        keep = np.unique(np.linspace(0, len(places) - 1, min(len(places), POINTS)).round().astype(int))
        out.append((places[keep], speeds[keep], times[keep] - times[0]))
    return out


def _triangles(shape, tolerance):
    """The shape's surface as (n, 3, 3) corners wound outward."""
    out = []
    for solid in shape.Solids:
        points, tris = solid.tessellate(tolerance)
        if not tris:
            continue
        p = np.array([(v.x, v.y, v.z) for v in points])[np.array(tris)]
        if np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() < 0:
            p = p[:, ::-1]
        out.append(p)
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def _split(tris, longest, most):
    """Long triangles halved across their longest side until none is longer than
    *longest*, so the colour can change across a flat face."""
    while len(tris):
        sides = np.linalg.norm(np.roll(tris, -1, 1) - tris, axis=2)    # 0-1, 1-2, 2-0
        long = np.flatnonzero(sides.max(1) > longest)
        room = most - len(tris)
        if not len(long) or room <= 0:
            break
        long = long[np.argsort(-sides[long].max(1))][:room]
        first = sides[long].argmax(1)
        t = np.stack([tris[long, (first + k) % 3] for k in range(3)], 1)
        mid = (t[:, 0] + t[:, 1]) / 2
        a = np.stack([t[:, 0], mid, t[:, 2]], 1)
        tris = tris.copy()
        tris[long] = a
        tris = np.concatenate([tris, np.stack([mid, t[:, 1], t[:, 2]], 1)])
    return tris


def _skin(tris):
    """(vertices, their outward ways, triangles): a vertex shared only where the
    surface runs on smoothly, so a sharp edge keeps both its sides."""
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
    corners = tris.reshape(-1, 3)
    ways = np.repeat(normal, 3, 0)
    key = np.concatenate([np.round(corners, 3), np.round(ways * 2)], 1)
    _, first, back = np.unique(key, axis=0, return_index=True, return_inverse=True)
    total = np.zeros((len(first), 3))
    np.add.at(total, back.ravel(), ways)
    total /= np.maximum(np.linalg.norm(total, axis=1), 1e-12)[:, None]
    return corners[first], total, back.reshape(-1, 3)


def view(got):
    box = _Box(got)
    fastest = max(float(np.abs(f.v).max()) for f in box.u)
    # a solid cell takes the nearest fluid cell's pressure, so reading beside a
    # wall never mixes in the inside of the body
    near = ndimage.distance_transform_edt(box.solid, return_distances=False, return_indices=True)
    pressure = _Field(np.asarray(got["p"], float)[tuple(near)], box.mid)

    surfaces, boxes, volumes = [], [], []
    tolerance = max(0.02, float(np.linalg.norm(box.hi - box.lo)) / 1500)
    for name, shape in zip(got["names"], got["shapes"]):
        tris = _triangles(shape, tolerance)
        if not len(tris):
            continue
        surfaces.append((name, tris))
        boxes.append((tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)))
        volumes.append(float(shape.Volume))
    longest = max(1.5 * box.cell, float(np.linalg.norm(box.hi - box.lo)) / 90)
    skins, values = [], []
    for (name, tris), (low, high), volume in zip(surfaces, boxes, volumes):
        tris = _split(tris, longest, max(len(tris), MOST_TRIANGLES // len(surfaces)))
        at, ways, back = _skin(tris)
        value = pressure(at + ways * 0.75 * box.cell)
        values.append(value)
        # a hollow body round most of the fluid is drawn as glass, or it hides it
        span = np.minimum(high, box.hi) - np.maximum(low, box.lo)
        hollow = volume < 0.4 * float(np.prod(np.maximum(high - low, 1e-9)))
        skins.append({"body": name, "glass": bool(hollow and (span > 0.7 * (box.hi - box.lo)).all()),
                      "positions": _b64(at, "<f4"), "indices": _b64(back, "<u4"),
                      "values": _b64(value, "<f4")})
    all_values = np.concatenate(values) if values else np.zeros(1)
    low, top = (float(v) for v in np.percentile(all_values, [1, 99]))
    wind = _wind(box) if boxes else None

    lines = streamlines(box, boxes, fastest) if fastest > 1e-9 else []
    # how close each point of a path runs to a skin: the page draws the far ones faint
    close = np.zeros(0)
    if lines:
        close = np.ones(sum(len(p) for p, _, _ in lines))
        if surfaces:
            tree = cKDTree(np.concatenate([t.reshape(-1, 3) for _, t in surfaces] +
                                          [t.mean(1) for _, t in surfaces]))
            size = np.linalg.norm(np.max([b[1] for b in boxes], 0) - np.min([b[0] for b in boxes], 0))
            far, _ = tree.query(np.concatenate([p for p, _, _ in lines]))
            close = np.exp(-(far / max(0.15 * size, box.cell)) ** 2)
    speeds = np.concatenate([s for _, s, _ in lines]) if lines else np.zeros(1)
    return {"fluid": str(got.get("fluid") or "air"), "settled": bool(got.get("settled", True)),
            "fastest_m_s": fastest, "speed_top": float(max(np.percentile(speeds, 98.5), 1e-9)),
            "pressure": {"low": low, "top": max(top, low + 1e-9)}, "skins": skins,
            "wind": None if wind is None else {
                "way": [float(wind[1] * (a == wind[0])) for a in range(3)],
                "low": np.min([b[0] for b in boxes], 0).tolist(),
                "high": np.max([b[1] for b in boxes], 0).tolist()},
            "lengths": [len(s) for _, s, _ in lines],
            "points": _b64(np.concatenate([p for p, _, _ in lines]) if lines else [], "<f4"),
            "speeds": _b64(speeds if lines else [], "<f4"),
            "close": _b64(np.round(255 * close), "u1"),
            "times": _b64(np.concatenate([t for _, _, t in lines]) if lines else [], "<f4")}
