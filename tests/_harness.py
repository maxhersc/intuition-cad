"""Minimal check helpers — no pytest, matching the project's zero-test-deps rule.

Each test module is a standalone script: it calls check() a number of times and
ends with `raise SystemExit(report())`. run_tests.py drives them as subprocesses.
"""

import sys
from pathlib import Path

#: Repo root, so tests can import llm/pipeline/agents wherever they are run from.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_failures: list[str] = []
_total = 0


def section(title: str) -> None:
    print(f"\n═══ {title} ═══")


def check(label: str, condition, detail="") -> bool:
    """Record one assertion. Returns the condition so callers can branch.

    *detail* is coerced to a string rather than required to be one. Callers
    routinely pass a list of finding texts, which is the most useful thing to
    see when an assertion fails — and which used to raise a TypeError inside
    this function the moment the list was non-empty, taking the whole module
    down mid-run and reporting every check below it as if it had never been
    written.
    """
    global _total
    _total += 1
    ok = bool(condition)
    shown = f"  — {detail}" if detail else ""
    print(f"{'PASS' if ok else 'FAIL'}  {label}{shown}")
    if not ok:
        _failures.append(label)
    return ok


def report(min_checks: int = 0) -> int:
    """Print the summary and return the process exit code.

    *min_checks* guards against the failure mode that has bitten this suite
    hardest: a check driven by a loop over something the extractor stopped
    finding runs ZERO times, so it cannot fail and the module still reports
    ALL PASSED. One module once passed while validating JSON fragments instead
    of the cheatsheet it was written for. Falling below the floor is itself a
    failure — set it just under the real count so ordinary edits do not churn
    it, but a collapsed section does.
    """
    if min_checks and _total < min_checks:
        _failures.append(
            f"only {_total} assertions ran, expected at least {min_checks} — "
            "a check that iterates over nothing passes silently; find out what "
            "stopped being found rather than lowering this floor"
        )
    if _failures:
        print(f"\nRESULT: {len(_failures)} FAILED  ({_total} assertions ran)")
        for f in _failures:
            print(f"  • {f}")
        return 1
    print(f"\nRESULT: ALL PASSED  ({_total} assertions)")
    return 0
