# ruff: noqa: F821  (query, variant, log, args and time_left are `run_code`'s)
"""A cheap check on many, a costly one on the leaders: the lightest plate with a hole that carries a
pull. The cheap figure is the pull over the section left beside the hole, in a line of Python; the
costly one is the finite-element stress, which also has the hole's own concentration.

run_code({design: "parts/plate.py", file: "scripts/cheap_then_costly.py", time_limit_s: 1200, args: {
    "vary": {"w": [30, 40, 50, 60], "t": [2, 2.5, 3, 4, 5, 6, 8]}, "pull_n": 6000,
    "stress_mpa": 120, "at_once": 3}})

An example to read and change. The cheap figure need not be right, only wrong by much the same share
from one design to the next: each costly answer corrects it, and the leaders are chosen anew. The
costly check has the last word on what is given as the best."""
import itertools
from concurrent.futures import ThreadPoolExecutor

names = list(args["vary"])
designs = [dict(zip(names, v)) for v in itertools.product(*args["vary"].values())]
HOLE = 10


def cheap(d):
    """(what is made least, share of the limit used), at next to no cost."""
    return d["w"] * d["t"], args["pull_n"] / ((d["w"] - HOLE) * d["t"]) / args["stress_mpa"]


def costly(d):
    """The share of the limit used by the finite elements, or None."""
    pull = [args["pull_n"], 0, 0]
    got = variant(d).query("stress", body="Plate", fixed=["Plate:faces(at='min x')"],
                           loads=[{"faces": ["Plate:faces(at='max x')"], "force_n": pull}],
                           E_gpa=200, poisson=0.3, yield_mpa=250, source="brief: steel",
                           mesh_mm=args.get("mesh_mm", 2.5), away_mm=20)
    if not got["measured"]:
        return None
    peak = got["peak_away_from_constraints"]["von_mises_mpa"]
    log("solved", {"at": d, "stress_mpa": peak})        # kept in `log_file` even if the call is given up
    return peak / args["stress_mpa"]


solved, at_once = {}, args.get("at_once", 1)
first = {i: cheap(d) for i, d in enumerate(designs)}
with ThreadPoolExecutor(at_once) as pool:         # as many copies of the design are built side by side
    while time_left() > 60:
        known = {i: s for i, s in solved.items() if s is not None}

        def expected(i):
            """The cheap share, corrected as the nearest costly answers say."""
            if i in known:
                return known[i]
            near = sorted(known, key=lambda k: sum((designs[k][n] / designs[i][n] - 1) ** 2 for n in names))[:2]
            return first[i][1] * (sum(known[k] / first[k][1] for k in near) / len(near) if near else 1)

        holds = [i for i in known if known[i] <= 1]
        best = min(holds, key=lambda i: first[i][0], default=None)
        # what could still be lighter than the best that is known to hold, the likeliest first
        open_ = [i for i in range(len(designs)) if i not in solved and expected(i) <= args.get("doubt", 1.1)
                 and (best is None or first[i][0] < first[best][0])]
        if best is not None:
            result = {"best_found": designs[best], "limit_used": known[best], "costly_checks": len(solved),
                      "of": len(designs), "not_ruled_out": len(open_)}
        if not open_:
            break
        ask = sorted(open_, key=lambda i: first[i][0])[:at_once]
        solved.update(zip(ask, pool.map(costly, [designs[i] for i in ask])))
