# ruff: noqa: F821  (query, variant, log, args, seed and time_left are `run_code`'s)
"""Many rough answers and a few fine ones: every design of a table is solved roughly, some finely,
and the rough answers are corrected by what the fine ones show of their error. Here the drag of a
block on a fine grid of cells from coarse ones.

run_code({design: "parts/block.py", file: "scripts/few_fine.py", time_limit_s: 900, args: {
    "vary": {"L": [20, 30, 40, 50, 60], "H": [20, 27.5, 35, 42.5, 50]},
    "query": "flow", "answer": ["bodies", 0, "force_n", 0],
    "common": {...the query's arguments...},
    "rough": {"cell_mm": [5, 10, 5]}, "fine": {"cell_mm": [1.7, 10, 1.7]},
    "fine_most": 10}})

An example to read and change: `solve` is the only part that knows what is being asked. The rough
answer need not be right, only wrong in a way that changes smoothly with the inputs. Whether it does
is MEASURED: each fine run in turn is left out and predicted from the rest (the form of correction
chosen again without it), and those misses are what `miss_share` says, beside how far apart the forms that do nearly as well stand. They are a guide, not a bound: a
feature between the fine points that the rough answer does not show is seen by neither.
`check: true` solves every design finely too and says what the miss really was.

`plan: true` solves one design each way and says what the whole would take, and nothing more.

`rough`, `fine` and `common` are the query's arguments. `vary` names values of the design's `P`.
`keep`: a file (beside this script) where each answer is written by its exact inputs, so that a run
that was stopped goes on where it was. Name the design's files in `keep_for`: an edit to one of
them starts afresh (nothing else does: delete the file after an update of the program).
"""
import hashlib
import itertools
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

# ── the correction ──────────────────────────────────────────────────────────
# Every form predicts the fine answer at `x` from the fine ones known at `X`, with the rough
# answers at both (`R`, `r`). Inputs are scaled to 0..1.


def _mean(X, d, x):
    return np.full(len(x), d.mean())


def _plane(X, d, x):
    A = np.column_stack([np.ones(len(X)), X])
    if np.linalg.matrix_rank(A) < A.shape[1]:
        raise np.linalg.LinAlgError("the points do not span a plane")
    return np.column_stack([np.ones(len(x)), x]) @ np.linalg.lstsq(A, d, rcond=None)[0]


def _spline(X, d, x):
    from scipy.interpolate import RBFInterpolator
    if len(X) < X.shape[1] + 2:
        raise np.linalg.LinAlgError("too few points for a spline")
    return RBFInterpolator(X, d, kernel="thin_plate_spline")(x)


SHAPES = {"constant": _mean, "linear": _plane, "spline": _spline}
FORMS = [(how, shape) for how in ("difference", "ratio", "alone") for shape in SHAPES]


def predict(form, X, R, F, x, r):
    """The fine answers at *x*, or None where the form cannot be made from these points.
    "difference": fine - rough is smoothed. "ratio": fine / rough. "alone": the rough answers are
    not used at all, which is what the correction has to beat to be worth its cost."""
    how, shape = form
    if how == "ratio" and (np.min(np.abs(R)) < 1e-12 or np.any(np.sign(R) != np.sign(R[0]))
                           or np.any(np.sign(r) != np.sign(R[0]))):
        return None
    d = F - R if how == "difference" else F / R if how == "ratio" else F
    try:
        got = SHAPES[shape](X, d, x)
    except (np.linalg.LinAlgError, ValueError):
        return None
    return r + got if how == "difference" else r * got if how == "ratio" else got


def left_out(form, X, R, F):
    """The miss at each fine point when it is predicted from the others, or None."""
    miss = []
    for i in range(len(X)):
        rest = np.arange(len(X)) != i
        got = predict(form, X[rest], R[rest], F[rest], X[i:i + 1], R[i:i + 1])
        if got is None:
            return None
        miss.append(float(got[0] - F[i]))
    return np.array(miss)


def choose(X, R, F):
    """(the form that misses least, {form: its root mean square miss})."""
    scores = {}
    for form in FORMS:
        miss = left_out(form, X, R, F)
        if miss is not None:
            scores[form] = float(np.sqrt(np.mean(miss ** 2)))
    return (min(scores, key=scores.get) if scores else ("difference", "constant")), scores


def honest_misses(X, R, F):
    """Each fine point predicted with the form chosen WITHOUT it, so that choosing the form does
    not flatter the figure."""
    miss = []
    for i in range(len(X)):
        rest = np.arange(len(X)) != i
        form, _ = choose(X[rest], R[rest], F[rest])
        got = predict(form, X[rest], R[rest], F[rest], X[i:i + 1], R[i:i + 1])
        miss.append(float("nan") if got is None else float(got[0] - F[i]))
    return np.array(miss)


def shares(miss, truth, spread):
    """A miss as a share of the answer, or of a tenth of the table's range where the answer is
    near nothing."""
    return np.abs(miss) / np.maximum(np.abs(truth), max(0.1 * spread, 1e-300))


def spread_points(X, count):
    """*count* rows of X far from each other, the first row first (a corner of the table)."""
    picked = [0]
    far = ((X - X[0]) ** 2).sum(1)
    while len(picked) < min(count, len(X)):
        picked.append(int(np.argmax(far)))
        far = np.minimum(far, ((X - X[picked[-1]]) ** 2).sum(1))
    return picked


def most_doubtful(X, R, F_at, known):
    """The row to solve finely next: where the forms that do nearly as well disagree most, or the
    row farthest from any fine one where they agree everywhere."""
    have = sorted(known)
    _, scores = choose(X[have], R[have], F_at[have])
    near = [f for f, s in scores.items() if s <= 2 * min(scores.values()) + 1e-300] if scores else []
    rest = [i for i in range(len(X)) if i not in known]
    guesses = [predict(f, X[have], R[have], F_at[have], X[rest], R[rest]) for f in near]
    guesses = [g for g in guesses if g is not None]
    gap = np.sqrt(((X[rest][:, None] - X[have][None]) ** 2).sum(2)).min(1)
    doubt = np.ptp(guesses, axis=0) if len(guesses) > 1 else np.zeros(len(rest))
    # a disagreement is worth more the farther it is from what is already solved
    return rest[int(np.argmax(doubt * gap if doubt.max() > 0 else gap))]


# ── what is asked ───────────────────────────────────────────────────────────

names = list(args["vary"])
designs = [dict(zip(names, v)) for v in itertools.product(*args["vary"].values())]
low = np.array([min(args["vary"][n]) for n in names], float)
wide = np.array([max(args["vary"][n]) for n in names], float) - low
X = (np.array([[d[n] for n in names] for d in designs], float) - low) / np.where(wide > 0, wide, 1)

kept, lock = {}, threading.Lock()
about = hashlib.sha1()
for name in args.get("keep_for", []):
    about.update(open(name, "rb").read())
about = about.hexdigest()[:10]
if args.get("keep") and os.path.isfile(args["keep"]):
    with open(args["keep"]) as f:
        for line in f:
            try:
                key, value = json.loads(line)
            except ValueError:          # the line that was being written at a stop
                continue
            kept[key] = value
spent, doubtful = {"rough": [], "fine": []}, []


def solve(level, values):
    """The figure for one design at "rough" or "fine", or None where there is none."""
    asked = {**args.get("common", {}), **args[level]}
    key = json.dumps([args["query"], asked, args["answer"], values, about], sort_keys=True)
    if key not in kept:
        started = time.monotonic()
        got = variant(values).query(args["query"], **asked)
        spent[level].append(time.monotonic() - started)
        if not got["measured"]:
            return None
        # kept with the answer, so that one read back later is not taken for a sound one
        unsound = (["had not settled"] if got.get("settled") is False else []) + list(got.get("doubts") or [])
        for step in args["answer"]:
            got = got[step]
        with lock:
            kept[key] = [got, unsound]
            if args.get("keep"):
                with open(args["keep"], "a") as f:
                    f.write(json.dumps([key, kept[key]]) + "\n")
    value, unsound = kept[key]
    if unsound:
        with lock:
            doubtful.append({"level": level, "at": values, "why": unsound})
    return value


def solve_many(level, rows):
    with ThreadPoolExecutor(args.get("at_once", 2)) as pool:
        return list(pool.map(lambda i: solve(level, designs[i]), rows))


if args.get("plan"):
    one = {level: solve(level, designs[0]) for level in ("rough", "fine")}
    seconds = {level: round(s[0], 2) if s else 0.0 for level, s in spent.items()}
    most = min(args.get("fine_most", 2 * (2 ** len(names) + 1)), len(designs))
    result = {"one_run_s": seconds, "answers": one, "designs": len(designs),
              "expected_s": round(seconds["rough"] * len(designs) + seconds["fine"] * most),
              "every_design_finely_s": round(seconds["fine"] * len(designs))}
    raise SystemExit
rough = solve_many("rough", range(len(designs)))
usable = [i for i, v in enumerate(rough) if v is not None]
R = np.array([rough[i] if rough[i] is not None else np.nan for i in range(len(designs))], float)
F = np.full(len(designs), np.nan)
first = [usable[j] for j in spread_points(X[usable], args.get("first", 2 ** len(names) + 1))]
most = min(args.get("fine_most", 2 * len(first)), len(usable))
known, unsolved = set(), set()


def fine(rows):
    for i, v in zip(rows, solve_many("fine", rows)):
        if v is None:
            unsolved.add(i)
        else:
            known.add(i)
            F[i] = v


if usable:
    fine(first[:1])
    if spent["fine"]:                   # said before the long part, from the first fine run
        one = spent["fine"][0]
        log("expected_s", {"one_fine_run": round(one, 1), "the_fine_runs_to_come": round(one * (most - 1), 1),
                           "every_design_finely": round(one * len(usable), 1)})
    fine(first[1:most])


def answer():
    """The corrected table as it stands, and the miss to expect of it."""
    have = sorted(known)
    form, _ = choose(X[have], R[have], F[have])
    rest = [i for i in usable if i not in known]
    guess = predict(form, X[have], R[have], F[have], X[rest], R[rest]) if rest else []
    miss = honest_misses(X[have], R[have], F[have])
    table_range = float(np.ptp(np.concatenate([F[have], guess])))
    share = shares(miss, F[have], table_range)
    share = share[np.isfinite(share)]
    # how far the other forms that do nearly as well stand from the chosen one, where nothing is known
    _, scores = choose(X[have], R[have], F[have])
    others = [predict(f, X[have], R[have], F[have], X[rest], R[rest])
              for f, s in scores.items() if rest and s <= 2 * min(scores.values())]
    others = [o for o in others if o is not None]
    apart = float(shares(np.abs(np.array(others) - guess).max(0), guess, table_range).max()) if others else None
    value = {**dict(zip(rest, map(float, guess))), **{i: float(F[i]) for i in have}}
    return {"correction": " ".join(form), "fine_runs": len(have), "designs": len(designs),
            "no_answer": len(designs) - len(usable) + len(unsolved),
            "miss_share": {"typical": float(np.median(share)), "worst": float(share.max()),
                           "forms_apart": apart,
                           "how": "typical and worst: each fine run predicted from the others; forms_apart: "
                                  "the most that nearly-as-good forms differ on a design not solved finely"}
            if len(share) else None,
            "miss_abs_worst": float(np.nanmax(np.abs(miss))),
            "inputs": names,
            "table": [[*(designs[i][n] for n in names), float(f"{value[i]:.6g}"),
                       "fine" if i in known else "corrected"] for i in sorted(value)]}


if len(known) > 2:
    result = answer()
    while len(known) + len(unsolved) < most and time_left() > 2 * max(spent["fine"] or [1]):
        miss = result["miss_share"]
        worst = miss and max(miss["worst"], miss["forms_apart"] or 0)
        if args.get("good_to") and worst is not None and worst <= args["good_to"] and len(known) >= len(first):
            break
        i = most_doubtful(X, R, F, known) if len(known | unsolved) < len(usable) else None
        if i is None or i in unsolved:
            break
        fine([i])
        result = answer()
        log("miss", [len(known), result["correction"], result["miss_share"]])

    if args.get("check"):
        have = sorted(known)
        rest = [i for i in usable if i not in known]
        fine(rest)
        rest = [i for i in rest if i in known]
        if rest:
            guess = np.array([r[len(names)] for r in result["table"]], float)
            at = {tuple(r[:len(names)]): v for r, v in zip(result["table"], guess)}
            guess = np.array([at[tuple(designs[i][n] for n in names)] for i in rest])
            span = float(np.ptp(F[usable if not unsolved else sorted(known)]))
            real = shares(guess - F[rest], F[rest], span)
            raw = shares(R[rest] - F[rest], F[rest], span)
            alone = predict(("alone", "spline"), X[have], R[have], F[have], X[rest], R[rest])
            result["check"] = {
                "designs_not_solved_finely_before": len(rest),
                "corrected": {"typical": float(np.median(real)), "worst": float(real.max())},
                "rough_uncorrected": {"typical": float(np.median(raw)), "worst": float(raw.max())},
                **({} if alone is None else {"fine_runs_alone": {
                    "typical": float(np.median(shares(alone - F[rest], F[rest], span))),
                    "worst": float(shares(alone - F[rest], F[rest], span).max())}})}
else:
    result = {"measured_nothing": "fewer than three fine answers: see the answer's not_measured",
              "no_answer": len(designs) - len(usable) + len(unsolved)}
if doubtful:
    result["doubtful_answers"] = doubtful[:20]
    result["doubtful_count"] = len(doubtful)
result["seconds"] = {level: {"runs": len(s), "total": round(sum(s), 1)} for level, s in spent.items()}
