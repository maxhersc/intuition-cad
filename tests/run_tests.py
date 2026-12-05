#!/usr/bin/env python3
"""Run every test module and summarise.

    python tests/run_tests.py          # all
    python tests/run_tests.py preflight gate    # only modules matching these

Each test_*.py is a standalone script exiting 0 (pass) or 1 (fail); they run
as subprocesses so one crash cannot take the rest down. No pytest — the
project has no test dependencies and these need none.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

#: import name -> distribution name, for the packages the suite cannot run
#: without. A fresh clone has none of them, and without this the runner
#: reported 24 of 29 modules FAILED with a ModuleNotFoundError apiece —
#: indistinguishable, at a glance, from 24 real regressions. That is this
#: project's own D0 rule applied to its test runner: a check that COULD NOT
#: RUN must be reported as such, never as a check that failed.
REQUIRED_IMPORTS = {"anthropic": "anthropic", "openai": "openai",
                    "dotenv": "python-dotenv", "rich": "rich"}

#: The other half of requirements.txt, and it must NEVER join the set above.
#: CLAUDE.md is explicit that both are enhancements the code degrades without
#: — Pillow costs the contact sheet, prompt_toolkit the pinned input box — and
#: `test_review_sheet` and `test_tui_shell` SKIP when they are absent, which is
#: a result rather than a problem. A runner that refused to start over either
#: would assert the opposite of what those two modules exist to prove.
OPTIONAL_IMPORTS = {"PIL": "pillow", "prompt_toolkit": "prompt_toolkit",
                    "certifi": "certifi",
                    # the dynamics engine's process (SIMULATION_DYNAMICS.md):
                    # without them simulate("motion") is NOT MEASURED and its
                    # tests SKIP
                    "mujoco": "mujoco", "coacd": "coacd"}


def missing_dependencies() -> list[str]:
    """Distribution names of the required packages this interpreter lacks."""
    return sorted(dist for module, dist in REQUIRED_IMPORTS.items()
                  if importlib.util.find_spec(module) is None)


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
    modules = sorted(HERE.glob("test_*.py"))
    if argv:
        modules = [m for m in modules if any(a in m.stem for a in argv)]
        if not modules:
            print(f"no test modules match {argv}")
            return 1

    absent = missing_dependencies()
    if absent:
        # Exit 2, not 1. One means the code is wrong; this means the machine
        # is not set up, and the two want completely different responses.
        print(f"{'━' * 70}\nSETUP — the suite did not run\n{'━' * 70}")
        print("\nMissing required package(s): " + ", ".join(absent))
        print("\n    pip install -r requirements.txt\n")
        print("Nothing below this line was executed. Every module imports the\n"
              "project, so all of them would have failed on the same import\n"
              "and none of the results would have meant anything.")
        return 2

    # A VACUITY SWEEP REWRITES SOURCE FILES IN PLACE, so a suite running
    # beside one reads a neutered check and reports a regression that is not
    # there. Observed exactly that: `test_budget` and `test_lessons` on one
    # pass, `test_preflight` on the next, tree clean and every module green
    # on its own — a different module each time, which reads as flakiness
    # rather than as a race and is what makes it worth refusing outright.
    #
    # The other direction is worse and is the real reason for this: a suite
    # that goes GREEN against a mutated file says a check is fine when the
    # sweep has just switched it off.
    #
    # Exit 2, like the missing-dependency case above, and for its reason —
    # the code is not wrong, the machine is busy.
    sweep_lock = HERE.parent / ".vacuity-sweep-running"
    if sweep_lock.exists():
        print(f"{'━' * 70}\nSETUP — the suite did not run\n{'━' * 70}")
        print(f"\nA vacuity sweep is rewriting the working tree "
              f"(pid {sweep_lock.read_text().strip() or '?'}).")
        print("\nIt neuters one check at a time and restores it afterwards, so\n"
              "anything reading the source meanwhile sees a defect that is not\n"
              "there — or worse, passes against a check that is switched off.\n"
              "Wait for it to finish. If no such process exists, remove\n"
              f"{sweep_lock.name} and try again.")
        return 2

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
        code = proc.returncode
        # A module that exits 0 without ever printing its verdict has not
        # shown that anything passed: on 2026-10-29 six modules (test_actions,
        # test_contracts, ...) printed nothing and exited 0 in a run of the
        # suite, and the summary counted them as PASS with "?" assertions.
        # That is the vacuity `min_checks` guards against, one level up again:
        # the checks may not have run, and no verdict reached anybody.
        if code == 0 and not skipped and not re.search(r"^RESULT:", out, re.M):
            print(f"\nNO VERDICT: {module.name} exited 0 but printed no "
                  f"'RESULT:' line ({len(out)} bytes of output); counted as "
                  f"a failure, not a pass.")
            code = 3
        results.append((module.stem, code,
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
