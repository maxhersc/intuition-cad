#!/usr/bin/env python3
"""Run every test module and summarise.

    python tests/run_tests.py          # all
    python tests/run_tests.py preflight gate    # only modules matching these

Each test_*.py is a standalone script exiting 0 (pass) or 1 (fail); they run
as subprocesses so one crash cannot take the rest down. No pytest — the
project has no test dependencies and these need none.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _drop_stale_bytecode() -> None:
    """Remove __pycache__ so no test can read a stale module.

    Python invalidates a .pyc by (source mtime, source size). Much of what
    these tests assert on is prose inside Python modules — the design knowledge
    and the agent prompts — where an edit very often leaves the size unchanged.
    Change `1.0` to `0.9` inside the same second and the cache still looks
    valid, so the test reads the OLD text and fails against an edit that is
    actually present. That happened, and cost real time chasing a contradiction
    that had already been fixed. Cheap to prevent, expensive to diagnose.
    """
    for cache in ROOT.rglob("__pycache__"):
        if ".git" not in cache.parts:
            shutil.rmtree(cache, ignore_errors=True)


def main(argv: list[str]) -> int:
    modules = sorted(list(HERE.glob("test_*.py"))
                     + list(HERE.glob("design_coverage.py")))
    if argv:
        modules = [m for m in modules if any(a in m.stem for a in argv)]
        if not modules:
            print(f"no test modules match {argv}")
            return 1

    _drop_stale_bytecode()
    # -B on the children so a run never leaves a cache behind for the next one.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    results: list[tuple[str, int, str]] = []
    for module in modules:
        print(f"\n{'━' * 70}\n{module.name}\n{'━' * 70}")
        proc = subprocess.run([sys.executable, "-B", str(module)], cwd=HERE,
                              capture_output=True, text=True, env=env)
        out = proc.stdout + proc.stderr
        print(out.rstrip())
        skipped = out.lstrip().startswith("SKIP")
        # Surface the assertion count: a module whose number quietly drops is
        # a check that stopped running, which is how this suite once passed
        # while validating nothing.
        found = re.search(r"\((\d+) assertions?(?: ran)?\)", out)
        count = found.group(1) if found else "?"
        results.append((module.stem, proc.returncode,
                        "SKIP" if skipped else "", count))

    print(f"\n{'━' * 70}\nSUMMARY\n{'━' * 70}")
    failed = total_checks = 0
    for name, code, note, count in results:
        if note == "SKIP":
            label = "SKIP"
        elif code == 0:
            label = "PASS"
        else:
            label = "FAIL"
            failed += 1
        if count.isdigit():
            total_checks += int(count)
        print(f"  {label}  {name:<26} {count:>4} assertions")
    print(f"\n{len(results) - failed}/{len(results)} modules passed, "
          f"{total_checks} assertions")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
