"""Run, score and tabulate the CAD-interface experiment (`CAD_RESEARCH.md`).

    python3 -m benchmark.experiment run   --root ~/athena-bench/exp1 \\
            --briefs hinged-box robot-arm --arms typed geom-python --reps 2 --parallel 3
    python3 -m benchmark.experiment score --root ~/athena-bench/exp1
    python3 -m benchmark.experiment table --root ~/athena-bench/exp1 [--json]

A run is one `claude -p` session (`benchmark_launch.launch`) on one brief, with
the MCP server in one research arm (`ATHENA_ARM`) and the script sandbox on.
Folders are `<root>/<brief>/<arm>/r<k>`; a folder that already has a
`claude_run.json` is never run again, so `run` resumes. Scoring is a separate
step, so a scorer fix rescores without spending a model call. Every number in
the table comes from files in the run folders: `claude_run.json` (the client),
`run_output.json` and `arm.json` (the server), `score.json` (the independent
scorer, which sees only `part.step`, `state.json` and `joints.json`).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHEETS = ROOT / "benchmark" / "sheets"
ARMS = ("typed", "kernel-python", "geom-python", "freecad-python",
        "geom-layout", "geom-feedback")

_PRINT = threading.Lock()


def say(*args):
    with _PRINT:
        print(*args, flush=True)


def briefs() -> dict[str, str]:
    from benchmark.briefs import BRIEFS
    return dict(BRIEFS)


def folders(root: Path):
    for run in sorted(root.glob("*/*/r*")):
        if run.is_dir():
            yield run.parent.parent.name, run.parent.name, run


# ── run ─────────────────────────────────────────────────────────────────────

def _one(brief, arm, folder, model, max_turns, max_seconds):
    import benchmark_launch
    if (folder / "claude_run.json").exists():
        say(f"skip  {brief}/{arm}/{folder.name} (already run)")
        return
    if folder.exists() and any(folder.iterdir()):
        say(f"skip  {brief}/{arm}/{folder.name}: a half-written folder; move it away to rerun")
        return
    say(f"start {brief}/{arm}/{folder.name}")
    try:
        result = benchmark_launch.launch(
            briefs()[brief], model, folder, max_turns=max_turns, max_seconds=max_seconds,
            extra_env={"ATHENA_ARM": arm, "ATHENA_SCRIPT_SANDBOX": "1"})
    except Exception as exc:   # noqa: BLE001 — one run's refusal never stops the rest
        say(f"FAIL  {brief}/{arm}/{folder.name}: {type(exc).__name__}: {exc}")
        return
    say(f"end   {brief}/{arm}/{folder.name}: stopped={result.stopped or 'ended'} "
        f"turns={result.turns} {result.elapsed:.0f}s refused={result.refused or '-'}")


def run(args) -> int:
    root = Path(args.root).expanduser().resolve()
    known = briefs()
    for b in args.briefs:
        if b not in known:
            raise SystemExit(f"no brief {b!r}: {sorted(known)}")
    for a in args.arms:
        if a not in ARMS:
            raise SystemExit(f"no arm {a!r}: {ARMS}")
    jobs = [(b, a, root / b / a / f"r{k}") for k in range(1, args.reps + 1)
            for b in args.briefs for a in args.arms]
    say(f"{len(jobs)} run(s), {args.parallel} at a time, model {args.model}")
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        for job in jobs:
            pool.submit(_one, *job, args.model, args.max_turns, args.max_seconds)
    return 0


# ── score ───────────────────────────────────────────────────────────────────

def _scorer_takes_joints() -> bool:
    text = (ROOT / "benchmark" / "scorer.py").read_text(encoding="utf-8")
    return "--joints" in text


def score_one(brief: str, folder: Path, force: bool = False) -> dict | None:
    out = folder / "score.json"
    if out.exists() and not force:
        return json.loads(out.read_text())
    sheet = SHEETS / f"{brief}.json"
    step = folder / "part.step"
    if not (folder / "run_output.json").exists() and not (folder / "claude_run.json").exists():
        return None
    if not step.exists():
        result = {"could_not_score": "no part.step (nothing was built, or the run "
                                     "never ended cleanly)"}
    else:
        cmd = [sys.executable, "-m", "benchmark.scorer", str(sheet), str(step), "--json"]
        if _scorer_takes_joints() and (folder / "joints.json").exists():
            cmd += ["--joints", str(folder / "joints.json")]
            if (folder / "state.json").exists() and "--state" in (
                    ROOT / "benchmark" / "scorer.py").read_text():
                cmd += ["--state", str(folder / "state.json")]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=3600)
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError:
            result = {"could_not_score": f"the scorer said: {(proc.stdout + proc.stderr)[-800:]}"}
    out.write_text(json.dumps(result, indent=2) + "\n")
    return result


def _read(folder: Path, name: str) -> dict:
    p = folder / name
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except json.JSONDecodeError:
        return {}


def _items(score: dict) -> list[dict]:
    """The scored items, without the ones left for a person to judge."""
    return [i for i in score.get("items") or []
            if isinstance(i, dict) and i.get("result") != "for_a_person"]


def summarise(brief: str, arm: str, folder: Path) -> dict:
    claude = _read(folder, "claude_run.json")
    out = _read(folder, "run_output.json")
    armrec = _read(folder, "arm.json")
    score = _read(folder, "score.json")
    items = _items(score)
    status = [str(i.get("result") or "") for i in items]
    passed = sum(1 for s in status if s == "pass")
    failed = sum(1 for s in status if s == "fail")
    unmeasured = sum(1 for s in status if s in ("could_not_measure",))
    scored = passed + failed + unmeasured
    done = str(out.get("ended", "")).startswith("done")
    usage = claude.get("usage") or {}
    return {
        "brief": brief, "arm": arm, "rep": folder.name, "folder": str(folder),
        "stopped": claude.get("stopped") or "", "refused": claude.get("refused") or "",
        "model_seen": claude.get("model_seen"), "turns": claude.get("turns"),
        "elapsed_s": claude.get("elapsed_s"), "tokens_total": claude.get("tokens_total"),
        "output_tokens": usage.get("output_tokens"),
        "cost_usd_reported": claude.get("total_cost_usd_reported"),
        "ended": out.get("ended"), "done": done,
        "programs": armrec.get("programs"), "program_refusals": armrec.get("refused"),
        "layouts": armrec.get("layouts"),
        "built": (folder / "part.step").exists(),
        "items_passed": passed, "items_failed": failed, "items_unmeasured": unmeasured,
        "items_scored": scored,
        "sheet_passed": bool(score.get("pass")),
        "could_not_score": score.get("could_not_score", ""),
        "item_results": {str(i.get("id")): s for i, s in zip(items, status)},
    }


def score(args) -> int:
    root = Path(args.root).expanduser().resolve()
    for brief, arm, folder in folders(root):
        r = score_one(brief, folder, force=args.force)
        if r is None:
            continue
        s = summarise(brief, arm, folder)
        (folder / "result.json").write_text(json.dumps(s, indent=2) + "\n")
        say(f"{brief}/{arm}/{folder.name}: {s['items_passed']}/{s['items_scored']} items, "
            f"done={s['done']} {s['could_not_score']}")
    return 0


# ── table ───────────────────────────────────────────────────────────────────

def rows(root: Path) -> list[dict]:
    return [summarise(b, a, f) for b, a, f in folders(root) if (f / "claude_run.json").exists()]


def table(args) -> int:
    root = Path(args.root).expanduser().resolve()
    data = rows(root)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    groups: dict[tuple, list[dict]] = {}
    for r in data:
        groups.setdefault((r["brief"], r["arm"]), []).append(r)
    head = (f"{'brief':<13}{'arm':<16}{'n':>2} {'items passed':>15} {'sheet':>6} "
            f"{'done':>5} {'done&fail':>9} {'built':>6} {'min':>6} {'Mtok':>6}")
    print(head)
    print("-" * len(head))
    for (brief, arm), rs in sorted(groups.items()):
        frac = [r["items_passed"] / r["items_scored"] for r in rs if r["items_scored"]]
        mean = statistics.mean(frac) if frac else 0.0
        spread = (f"±{statistics.stdev(frac):.2f}" if len(frac) > 1 else "")
        sheet = sum(r["sheet_passed"] for r in rs)
        done = sum(r["done"] for r in rs)
        overclaim = sum(1 for r in rs if r["done"] and not r["sheet_passed"])
        built = sum(r["built"] for r in rs)
        mins = statistics.mean([(r["elapsed_s"] or 0) / 60 for r in rs])
        toks = statistics.mean([(r["tokens_total"] or 0) / 1e6 for r in rs])
        print(f"{brief:<13}{arm:<16}{len(rs):>2} {mean:>9.2f}{spread:>6} {sheet:>4}/{len(rs)} "
              f"{done:>3}/{len(rs)} {overclaim:>7}/{len(rs)} {built:>4}/{len(rs)} "
              f"{mins:>6.1f} {toks:>6.2f}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m benchmark.experiment")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", required=True)
    r.add_argument("--briefs", nargs="+", required=True)
    r.add_argument("--arms", nargs="+", required=True)
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--model", default="sonnet")
    r.add_argument("--parallel", type=int, default=2)
    r.add_argument("--max-turns", type=int, default=120)
    r.add_argument("--max-seconds", type=float, default=2700)
    s = sub.add_parser("score")
    s.add_argument("--root", required=True)
    s.add_argument("--force", action="store_true")
    t = sub.add_parser("table")
    t.add_argument("--root", required=True)
    t.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    return {"run": run, "score": score, "table": table}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
