"""Analyse an experiment folder (CAD_RESEARCH.md §4) into tables and JSON.

    python3 benchmark/research/analyze.py /Users/Shared/athena-bench/exp1 [--json out.json]

Primary measure: the share of a run's countable items that pass (items a sheet
blocks, and items for a person, are left out). Each brief weighs the same when
an arm is pooled, because brief difficulty swamps everything else. Uncertainty
is a bootstrap over runs within each brief (10,000 resamples, fixed seed). With
two runs per cell it is wide, and the tables say so rather than hide it.
"""
from __future__ import annotations

import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from benchmark.experiment import rows  # noqa: E402

SEED = 20261126
B = 10000

#: Items whose brief reads two ways (REPORT §5, FIX_PLAN B1): every arm built
#: the other reading. Dropped for the SENSITIVITY table only, never the main one.
AMBIGUOUS = ("hinged-box|hinge-axis", "robot-arm|reach", "robot-arm-4|reach")


def frac(r):
    return r["items_passed"] / r["items_scored"] if r["items_scored"] else 0.0


def without(r: dict, drop=AMBIGUOUS) -> dict:
    """*r* rescored with the items in *drop* (`brief|item`) left out."""
    gone = {k.split("|", 1)[1] for k in drop if k.split("|", 1)[0] == r["brief"]}
    if not gone:
        return r
    kept = {i: v for i, v in r["item_results"].items() if i not in gone}
    passed = sum(1 for v in kept.values() if v == "pass")
    scored = sum(1 for v in kept.values() if v in ("pass", "fail", "could_not_measure"))
    return dict(r, item_results=kept, items_passed=passed, items_scored=scored,
                sheet_passed=scored > 0 and passed == scored)


def analyse(root: Path, drop=()) -> dict:
    data = [without(r, drop) for r in rows(root)] if drop else rows(root)
    cells = defaultdict(list)
    for r in data:
        cells[(r["arm"], r["brief"])].append(r)
    arms = sorted({a for a, _ in cells})
    briefs = sorted({b for _, b in cells})
    rng = random.Random(SEED)

    def pooled(arm, use=None):
        """Mean over briefs of the mean over runs; bootstrap CI."""
        bs = [b for b in briefs if cells.get((arm, b)) and (use is None or b in use)]
        if not bs:
            return None
        point = statistics.mean(statistics.mean(frac(r) for r in cells[(arm, b)]) for b in bs)
        draws = []
        for _ in range(B):
            draws.append(statistics.mean(
                statistics.mean(frac(rng.choice(cells[(arm, b)])) for _ in cells[(arm, b)])
                for b in bs))
        draws.sort()
        return {"mean": point, "lo": draws[int(0.025 * B)], "hi": draws[int(0.975 * B)],
                "briefs": bs, "n": sum(len(cells[(arm, b)]) for b in bs)}

    out = {"arms": {}, "cells": {}, "items": {}, "paired_vs_typed": {},
           "dropped": list(drop)}
    for (arm, brief), rs in cells.items():
        out["cells"][f"{arm}|{brief}"] = {
            "n": len(rs), "fracs": [round(frac(r), 3) for r in rs],
            "mean": statistics.mean(frac(r) for r in rs),
            "sheet_passed": sum(r["sheet_passed"] for r in rs),
            "built": sum(r["built"] for r in rs), "done": sum(r["done"] for r in rs),
            "overclaim": sum(1 for r in rs if r["done"] and not r["sheet_passed"]),
            "minutes": statistics.mean((r["elapsed_s"] or 0) / 60 for r in rs),
            "mtok": statistics.mean((r["tokens_total"] or 0) / 1e6 for r in rs),
            "turns": statistics.mean(r["turns"] or 0 for r in rs),
            "stopped": [r["stopped"] for r in rs],
        }
        for r in rs:
            for item, res in r["item_results"].items():
                key = f"{brief}|{item}"
                out["items"].setdefault(key, {}).setdefault(arm, []).append(res)
    for arm in arms:
        rs = [r for b in briefs for r in cells.get((arm, b), [])]
        out["arms"][arm] = {
            "all": pooled(arm), "runs": len(rs),
            # every countable item of the sheet passed
            "sheet_passed": sum(r["sheet_passed"] for r in rs),
            # said `done` and the sheet did not pass: the claim the gate exists for
            "done": sum(r["done"] for r in rs),
            "overclaim": sum(1 for r in rs if r["done"] and not r["sheet_passed"]),
            # The looks judge's mean score (benchmark/looks.py), over judged runs.
            "looks": (statistics.mean(r["looks_score"] for r in rs if r.get("looks_score"))
                      if any(r.get("looks_score") for r in rs) else None),
            "looks_n": sum(1 for r in rs if r.get("looks_score")),
            "looks_calibrated": all(r.get("looks_calibrated") for r in rs if r.get("looks_score"))}
    # Paired by brief against `typed`, on the briefs both ran.
    for arm in arms:
        if arm == "typed":
            continue
        common = [b for b in briefs if cells.get((arm, b)) and cells.get(("typed", b))]
        if not common:
            continue
        diffs = [statistics.mean(frac(r) for r in cells[(arm, b)])
                 - statistics.mean(frac(r) for r in cells[("typed", b)]) for b in common]
        draws = []
        for _ in range(B):
            d = []
            for b in common:
                a1 = [frac(rng.choice(cells[(arm, b)])) for _ in cells[(arm, b)]]
                a0 = [frac(rng.choice(cells[("typed", b)])) for _ in cells[("typed", b)]]
                d.append(statistics.mean(a1) - statistics.mean(a0))
            draws.append(statistics.mean(d))
        draws.sort()
        out["paired_vs_typed"][arm] = {
            "briefs": common, "per_brief": dict(zip(common, [round(x, 3) for x in diffs])),
            "mean": statistics.mean(diffs), "lo": draws[int(0.025 * B)],
            "hi": draws[int(0.975 * B)],
            "wins": sum(1 for x in diffs if x > 0), "losses": sum(1 for x in diffs if x < 0)}
    out["briefs"], out["arm_list"] = briefs, arms
    return out


def markdown(a: dict) -> str:
    lines = ["| arm | " + " | ".join(a["briefs"]) + " | pooled (95% CI) "
             "| full sheet | done, sheet failed | looks (1-5) |",
             "|---|" + "---|" * len(a["briefs"]) + "---|---|---|---|"]
    for arm in a["arm_list"]:
        row = [arm]
        for b in a["briefs"]:
            c = a["cells"].get(f"{arm}|{b}")
            row.append("—" if not c else " / ".join(f"{x:.2f}" for x in c["fracs"]))
        d = a["arms"][arm]
        p = d["all"]
        row.append(f"{p['mean']:.2f} ({p['lo']:.2f}–{p['hi']:.2f})" if p else "—")
        row.append(f"{d['sheet_passed']}/{d['runs']}")
        row.append(f"{d['overclaim']}/{d['done']}")
        row.append("—" if d.get("looks") is None else
                   f"{d['looks']:.1f} (n={d['looks_n']}"
                   + ("" if d.get("looks_calibrated") else ", uncalibrated") + ")")
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    result = analyse(root)
    print(markdown(result))
    print()
    print("Sensitivity, without " + ", ".join(AMBIGUOUS) + ":")
    result["sensitivity"] = analyse(root, drop=AMBIGUOUS)
    print(markdown(result["sensitivity"]))
    print()
    for arm, d in result["paired_vs_typed"].items():
        print(f"{arm:15} vs typed: {d['mean']:+.2f} ({d['lo']:+.2f}..{d['hi']:+.2f}) "
              f"wins {d['wins']} losses {d['losses']} {d['per_brief']}")
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(result, indent=1, default=str))
