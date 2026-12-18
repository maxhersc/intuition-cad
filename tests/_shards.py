"""Splitting the suite over several machines, and proving nothing was lost.

`run_tests.py --shard K/N --report FILE` runs one share of the modules and
writes what happened; `python3 tests/__shards.py collect DIR --shards N` reads
every share's report and passes only when all N arrived and together they ran
every `test_*.py` in this checkout exactly once, each with a passing verdict
(`.github/workflows/suite.yml`).

The shares are balanced by the seconds each module last took
(`module_times.json`). A module with no recorded time is still dealt out, at
`UNKNOWN_SECONDS`: the file decides only the balance, never what runs.
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMES = HERE / "module_times.json"

#: What a module nobody has timed is taken to cost.
UNKNOWN_SECONDS = 60


def all_modules(folder: Path = HERE) -> list[str]:
    return sorted(p.stem for p in folder.glob("test_*.py"))


def recorded_times(path: Path = TIMES) -> dict[str, float]:
    return json.loads(path.read_text()) if path.is_file() else {}


def parse_shard(text: str) -> tuple[int, int]:
    """`K/N`, K from 1 to N."""
    found = re.fullmatch(r"(\d+)/(\d+)", text)
    if not found or not 1 <= int(found[1]) <= int(found[2]):
        raise ValueError(f"--shard wants K/N with K from 1 to N, not {text!r}")
    return int(found[1]), int(found[2])


def split(modules: list[str], shards: int,
          times: dict[str, float]) -> list[list[str]]:
    """*modules* dealt into *shards* lists, longest first to the lightest so
    far. The same input gives the same answer on every machine."""
    out: list[list[str]] = [[] for _ in range(shards)]
    load = [0.0] * shards
    for name in sorted(modules, key=lambda m: (-times.get(m, UNKNOWN_SECONDS), m)):
        k = min(range(shards), key=lambda i: (load[i], i))
        out[k].append(name)
        load[k] += times.get(name, UNKNOWN_SECONDS)
    return [sorted(s) for s in out]


def write_report(path: Path, shard: tuple[int, int], results: list[dict]) -> None:
    path.write_text(json.dumps({"shard": shard[0], "shards": shard[1],
                                "results": results}, indent=1))


def collect(reports: list[dict], shards: int,
            modules: list[str]) -> tuple[list[str], list[tuple]]:
    """(problems, rows) from the shards' reports. No problem means every
    module ran exactly once and passed. A row is (shard, result)."""
    problems, rows = [], []
    seen = sorted(r.get("shard") for r in reports)
    for k in range(1, shards + 1):
        if seen.count(k) != 1:
            problems.append(f"shard {k}/{shards}: "
                            + ("no report (failed to finish, cancelled or "
                               "not run)" if k not in seen else "reported twice"))
    for r in reports:
        if r.get("shards") != shards or r.get("shard") not in range(1, shards + 1):
            problems.append(f"a report says shard {r.get('shard')}/{r.get('shards')}, "
                            f"not one of {shards}")
        rows += [(r.get("shard"), x) for x in r.get("results", [])]
    ran = [x["module"] for _, x in rows]
    for name in modules:
        if ran.count(name) != 1:
            problems.append(f"{name}: ran {ran.count(name)} times, not once")
    for name in sorted(set(ran) - set(modules)):
        problems.append(f"{name}: reported but not in this checkout")
    for k, x in rows:
        if x["code"] != 0:
            why = "no verdict" if x["code"] == 3 else f"exit {x['code']}"
            problems.append(f"{x['module']}: FAILED in shard {k} ({why})")
    if not modules:
        problems.append("no test modules found at all")
    return problems, sorted(rows, key=lambda row: row[1]["module"])


def summary(problems: list[str], rows: list[tuple], shards: int) -> str:
    """The one combined summary, as Markdown (GitHub's run page)."""
    checks = sum(x["assertions"] or 0 for _, x in rows)
    skipped = [x["module"] for _, x in rows if x["skip"]]
    lines = [f"## Test suite: {'FAILED' if problems else 'passed'}", "",
             f"{len(rows)} modules run over {shards} shards, {checks} assertions, "
             f"{sum(x['seconds'] for _, x in rows):.0f} s of module time."]
    if problems:
        lines += ["", "### Why it failed", ""] + [f"- {p}" for p in problems]
    lines += ["", "| Shard | Modules | Module time (s) | Failed |", "|--:|--:|--:|---|"]
    for k in range(1, shards + 1):
        mine = [x for s, x in rows if s == k]
        lines.append(f"| {k} | {len(mine)} | {sum(x['seconds'] for x in mine):.0f} | "
                     + (", ".join(x["module"] for x in mine if x["code"]) or "") + " |")
    lines += ["", f"SKIPPED: {', '.join(skipped) or 'none'}", "",
              "<details><summary>Every module</summary>", "",
              "| Module | Shard | Result | Assertions | Seconds |",
              "|---|--:|---|--:|--:|"]
    for k, x in rows:
        label = "FAIL" if x["code"] else "SKIP" if x["skip"] else "PASS"
        lines.append(f"| {x['module']} | {k} | {label} | "
                     f"{'?' if x['assertions'] is None else x['assertions']} | "
                     f"{x['seconds']:.0f} |")
    return "\n".join(lines + ["", "</details>", ""])


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Collect the shards' reports.")
    ap.add_argument("command", choices=["collect", "times"])
    ap.add_argument("folder", type=Path, help="holds the shard-*.json reports")
    ap.add_argument("--shards", type=int, required=True)
    ap.add_argument("--summary", type=Path, help="also append the summary here")
    args = ap.parse_args(argv)
    reports = [json.loads(p.read_text())
               for p in sorted(args.folder.rglob("shard-*.json"))]
    problems, rows = collect(reports, args.shards, all_modules())
    if args.command == "times":          # refresh module_times.json from a run
        if problems:
            print("\n".join(problems))
            return 1
        TIMES.write_text(json.dumps({x["module"]: round(x["seconds"])
                                     for _, x in rows}, indent=1) + "\n")
        print(f"wrote {len(rows)} times to {TIMES.name}")
        return 0
    text = summary(problems, rows, args.shards)
    print(text)
    if args.summary:
        with args.summary.open("a") as fh:
            fh.write(text)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
