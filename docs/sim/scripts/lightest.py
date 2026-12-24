# ruff: noqa: F821  (query, variant, log, args and time_left are `run_code`'s)
"""One goal under limits: the lightest bar that is stiff, strong and stable enough.

run_code({design: "parts/bar.py", file: "scripts/lightest.py", time_limit_s: 600, args: {
    "bounds": {"b": [2, 40], "h": [5, 60]}, "load_n": 200,
    "sag_mm": 1, "stress_mpa": 120, "slender": 8}})

An example to read and change: `measured` is the only part that knows what is being designed."""
import numpy as np
from scipy.optimize import minimize
from scipy.stats import qmc

names = list(args["bounds"])
low, high = np.array([args["bounds"][n] for n in names], float).T


def measured(values):
    """(what is made least, {limit: share of it used}), or None where it does not build or measure."""
    copy = variant(values)
    beam = copy.query("beam", case="cantilever_tip", load_n=args["load_n"], E_gpa=200, yield_mpa=250,
                      source="brief: steel", section={"body": "Bar", "axis": "x", "load_along": "z"})
    mass = copy.query("mass")
    if not (beam["measured"] and mass["measured"]):
        return None
    return mass["total_mass_g"], {"sag": beam["deflection_mm"] / args["sag_mm"],
                                  "stress": beam["max_bending_stress_mpa"] / args["stress_mpa"],
                                  "slender": values["h"] / values["b"] / args["slender"]}


tried, best = {}, None


def at(x):
    """Every point is measured once, and the best that holds is kept as `result` as it is found."""
    global best, result
    key = tuple(np.round(low + np.clip(x, 0, 1) * (high - low), 4))
    if key not in tried:
        values = dict(zip(names, map(float, key)))
        got = tried[key] = measured(values)
        if got and max(got[1].values()) <= 1 + 1e-6 and (best is None or got[0] < best):
            best = got[0]
            result = {"best_found": values, "mass_g": got[0], "limits_used": got[1],
                      "at_a_bound": [n for n, v, a, b in zip(names, key, low, high) if v in (a, b)]}
            log("best", result)
    return tried[key]


def rank(x):
    """Points that hold come first, by what is made least; then the rest by how far past a limit."""
    got = at(x)
    past = max(got[1].values()) if got else np.inf
    return (0, got[0]) if past <= 1 else (1, past)


# A few points spread over the whole range come first, so that a start is one that builds; then a
# search from the best of them. Answers are rounded (a mass to 0.01 g), so slopes taken over a tiny
# step are noise: COBYQA uses none. It works in shares of the bounds and of the first mass, so that
# every number is near 1. A point that did not build counts as twice past a limit.
spread = qmc.LatinHypercube(len(names), seed=seed).random(args.get("first", 8 * len(names)))
starts = sorted(spread, key=rank)[:args.get("starts", 2)]
if at(starts[0]) is None:
    raise SystemExit            # nothing was measured: the answer's `not_measured` says why
scale, limits = at(starts[0])
for start in starts:
    minimize(lambda x: (at(x) or [scale])[0] / scale, start, method="COBYQA", bounds=[(0, 1)] * len(names),
             constraints={"type": "ineq", "fun": lambda x: [1 - v for v in at(x)[1].values()] if at(x)
                          else [-1] * len(limits)},
             options={"initial_tr_radius": 0.1, "final_tr_radius": 1e-4, "maxfev": 150})
if result:
    result["measured_points"] = len(tried)
