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


def section(title: str) -> None:
    print(f"\n═══ {title} ═══")


def check(label: str, condition, detail: str = "") -> bool:
    """Record one assertion. Returns the condition so callers can branch."""
    ok = bool(condition)
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  — ' + detail) if detail else ''}")
    if not ok:
        _failures.append(label)
    return ok


def report() -> int:
    """Print the summary and return the process exit code."""
    if _failures:
        print(f"\nRESULT: {len(_failures)} FAILED")
        for f in _failures:
            print(f"  • {f}")
        return 1
    print("\nRESULT: ALL PASSED")
    return 0
