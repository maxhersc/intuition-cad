#!/usr/bin/env python3
"""Run every test module and summarise.

    python tests/run_tests.py          # all
    python tests/run_tests.py preflight gate    # only modules matching these

Each test_*.py is a standalone script exiting 0 (pass) or 1 (fail); they run
as subprocesses so one crash cannot take the rest down. No pytest — the
project has no test dependencies and these need none.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv: list[str]) -> int:
    modules = sorted(HERE.glob("test_*.py"))
    if argv:
        modules = [m for m in modules if any(a in m.stem for a in argv)]
        if not modules:
            print(f"no test modules match {argv}")
            return 1

    results: list[tuple[str, int, str]] = []
    for module in modules:
        print(f"\n{'━' * 70}\n{module.name}\n{'━' * 70}")
        proc = subprocess.run([sys.executable, str(module)], cwd=HERE,
                              capture_output=True, text=True)
        out = proc.stdout + proc.stderr
        print(out.rstrip())
        skipped = out.lstrip().startswith("SKIP")
        results.append((module.stem, proc.returncode, "SKIP" if skipped else ""))

    print(f"\n{'━' * 70}\nSUMMARY\n{'━' * 70}")
    failed = 0
    for name, code, note in results:
        if note == "SKIP":
            label = "SKIP"
        elif code == 0:
            label = "PASS"
        else:
            label = "FAIL"
            failed += 1
        print(f"  {label}  {name}")
    print(f"\n{len(results) - failed}/{len(results)} modules passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
