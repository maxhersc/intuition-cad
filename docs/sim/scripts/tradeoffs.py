# ruff: noqa: F821  (query, variant, log, args and time_left are `run_code`'s)
"""Several goals: the set of best trade-offs, each of which can better one goal only by losing on
another. Here a finned heat sink's mass against how hot its base gets, on the fan's own curve.

run_code({file: "scripts/tradeoffs.py", time_limit_s: 300, args: {
    "bounds": {"fin_height_mm": [10, 60], "fin_mm": [0.6, 2], "gap_mm": [1, 8]},
    "cooling": {"shape": "fins", "length_mm": 100, "width_mm": 80, "base_mm": 5, ...},
    "points": 1500}})

An example to read and change: `goals` is the only part that knows what is being designed. A goal
to make large goes in with a minus sign; a limit is a return of None past it, or a goal."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

names = list(args["bounds"])
low, high = np.array([args["bounds"][n] for n in names], float).T
rng = np.random.default_rng(seed)


def goals(values):
    """The figures to make small, or None where there is no answer."""
    got = query("cooling", **args["cooling"], **values)
    return (got["mass_g"], got["base_c"]) if got["measured"] else None


def front(F):
    """Which rows no other row beats on every goal."""
    F = np.asarray(F)
    return np.array([not np.any(np.all(F <= f, axis=1) & np.any(F < f, axis=1)) for f in F])


def spread(F):
    """How far each row stands from its neighbours along the front; the ends stand furthest."""
    out = np.zeros(len(F))
    for f in F.T:
        order = np.argsort(f)
        gap = np.full(len(f), np.inf)
        gap[order[1:-1]] = (f[order[2:]] - f[order[:-2]]) / (np.ptp(f) or 1)
        out += gap
    return out


# Differential evolution on the front itself: each new point steps from one of the best trade-offs
# along the difference of two others, with thinly covered parts of the front stepped from first.
X, F, size, asked = np.empty((0, len(names))), None, 40, 0
new = rng.random((size, len(names)))
with ThreadPoolExecutor(args.get("threads", 1)) as pool:
    while asked < args.get("points", 1000) and time_left() > 10:
        found = list(pool.map(goals, [dict(zip(names, map(float, low + x * (high - low)))) for x in new]))
        asked += len(new)
        good = [i for i, g in enumerate(found) if g is not None]
        if good:
            X = np.vstack([X, new[good]])
            F = np.array([found[i] for i in good]) if F is None else np.vstack([F, [found[i] for i in good]])
            keep = front(F)
            X, F = X[keep], F[keep]
            if len(X) > 4 * size:
                best = np.argsort(-spread(F))[:4 * size]
                X, F = X[best], F[best]
        if len(X) < 3:
            new = rng.random((size, len(names)))
            continue
        first = np.argsort(-spread(F))[:max(3, len(X) // 2)]
        new = X[rng.choice(first, size)]
        a, b = X[rng.integers(len(X), size=size)], X[rng.integers(len(X), size=size)]
        step = 0.6 * (a - b) + 0.02 * rng.normal(size=new.shape)
        new = np.clip(new + step * (rng.random(new.shape) < 0.7), 0, 1)
        order = np.argsort(F[:, 0])
        pick = order[np.unique(np.linspace(0, len(order) - 1, 12).astype(int))]
        result = {"asked": asked, "on_the_front": len(X), "trade_offs": [
            {**dict(zip(names, (low + X[i] * (high - low)).round(3))), "goals": F[i].round(3)} for i in pick]}
log("front", {"names": names, "x": low + X * (high - low), "goals": F})
