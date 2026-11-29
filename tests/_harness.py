"""Minimal check helpers — no pytest, matching the project's zero-test-deps rule.

Each test module is a standalone script: it calls check() a number of times and
ends with `raise SystemExit(report())`. run_tests.py drives them as subprocesses.
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

#: Repo root, so tests can import llm/pipeline/agents wherever they are run from.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# NO TEST WRITES INTO THE REPOSITORY'S OWN RUN LOGS. Several modules exercise
# code that creates a run directory, and `self_correction_logs/` is not scratch
# space: `lessons.py` mines it for standing instructions that enter every
# future run's prompt, and `ledger.py` groups it into the rows that settle the
# model question. A fixture's run sitting in there is a fixture's run in the
# evidence.
#
# `setdefault`, so a developer who set it themselves keeps their choice, and
# BEFORE any test module imports llm — which every one of them does after this
# line, since `from _harness import ...` comes first in all of them. Reading it
# at llm import time rather than per call is what makes that ordering enough.
if not os.environ.get("AI_CAD_LOG_DIR"):
    _log_dir = tempfile.mkdtemp(prefix="nurbs-test-logs-")
    os.environ["AI_CAD_LOG_DIR"] = _log_dir
    atexit.register(shutil.rmtree, _log_dir, ignore_errors=True)

# The user's own parts library (`parts_library.user_parts_dir`) is read by every
# lookup. A test must never read the developer's real one, so it is an empty
# folder of the suite's own unless a module names another.
# The model providers and their keys (`provider_store.py`) are the person's own,
# in Intuition CAD's support folder. A test must never read their real list or write a
# fixture's key beside it, so the file is in a folder of the suite's own.
if not os.environ.get("AI_CAD_PROVIDERS_FILE"):
    _providers_dir = tempfile.mkdtemp(prefix="athena-test-providers-")
    os.environ["AI_CAD_PROVIDERS_FILE"] = os.path.join(_providers_dir, "providers.json")
    atexit.register(shutil.rmtree, _providers_dir, ignore_errors=True)

if not os.environ.get("AI_CAD_USER_PARTS"):
    _user_parts = tempfile.mkdtemp(prefix="athena-test-parts-")
    os.environ["AI_CAD_USER_PARTS"] = _user_parts
    atexit.register(shutil.rmtree, _user_parts, ignore_errors=True)


def build_by_replay(ctx, actions):
    """Build *actions* (each `{"action", "plan_step", "args"}`) into the CAD the
    way a design's recipe is replayed (`recipe_runs._replay_entries`), and
    leave the replayed entries as *ctx*'s recipe. Returns a `BuildOutcome`.

    The tests that needed a part to edit built it with the ten agents' builder
    loop and a scripted model; the builder went with them (PIPELINE_REMOVAL.md),
    and a replay is how every later change rebuilds a part anyway.
    """
    import recipe_runs
    import runtime

    ctx.refresh_state()
    entries = [{"action": a["action"], "plan_step": a["plan_step"],
                "args": dict(a["args"])} for a in actions]
    error, replayed, state = recipe_runs._replay_entries(
        entries, ctx.plan, ctx.state or {}, render_last=False)
    if error:
        raise AssertionError(f"the test part did not build: {error}")
    for seq, entry in enumerate(replayed):
        entry["seq"] = seq           # as the builder numbered what it ran
    ctx.build_seq = len(replayed)
    ctx.recipe = replayed
    ctx.state = state
    return runtime.BuildOutcome(phase="geometry", ended="done", summary="built by replay")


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
