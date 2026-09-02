#!/usr/bin/env python3
"""Neuter each check in turn and report the ones the suite does not notice.

CLAUDE.md records the same discovery on nearly every page: a check that was
written, reviewed and shipped, whose test passed **with the check deleted**.
The settled-row chip at `_settle`. `format_history` at `run_builder`.
`_drop_settled` and `_gate_history_block` at `stage_design_gate`. The
stiffener exception in `_member_findings`, which carried no member noun and so
was silent anyway. `ledger.record` in `_write_outcome`. Every one was found by
breaking the code on purpose, and every one was found by hand.

This is that, mechanically. For each check it takes in turn, it makes the
function return nothing at all, runs the test modules, and reports whether
anything went red. A check nothing notices is either untested or unreachable,
and the two need different fixes — but you cannot start on either until you
know which checks they are.

    python tests/vacuity_sweep.py                 # design_checks' findings
    python tests/vacuity_sweep.py --blocks        # pipeline's prompt blocks
    python tests/vacuity_sweep.py --preflight     # llm.py's check_script objections
    python tests/vacuity_sweep.py --predicates   # design_checks' bool rules, both ways
    python tests/vacuity_sweep.py --all
    python tests/vacuity_sweep.py --only _member_findings

NOT part of `run_tests.py`, and deliberately: it runs the suite once per
check, which is minutes rather than seconds, and it is a tool for the moment
you ADD a check rather than a regression gate. `run_tests.py` globs
`test_*.py`, so this name keeps it out.

IT REWRITES A SOURCE FILE, which is the one dangerous thing here. The original
bytes are restored in a `finally` and then VERIFIED, because a sweep that dies
half way and leaves `design_checks.py` neutered would be far worse than the
vacuity it is looking for. If the verification fails it says so in capitals and
exits non-zero.
"""

import argparse
import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent

#: (module, name predicate, what the neutered function returns instead).
#:
#: The third element may be a TUPLE, and for a boolean predicate it has to be.
#: One value proves half of it: a guard neutered to `False` that nothing
#: notices might still be well covered in the other direction, and a rule this
#: codebase has broken both ways — `_shares_a_word` was too narrow, the
#: `_SIGNATURE_STOP` list too short — needs asking twice.
#:
#: The neutral value has to match what callers expect, or the sweep measures
#: a TypeError rather than the absence of a finding — every module would go red
#: and every check would look covered. `*_findings` returns a list of findings;
#: `_*_block` returns the prompt text a stage splices in, whose empty case is
#: already a supported one ("silent when there is nothing to say").
def _returns(node: ast.FunctionDef, annotation: str) -> bool:
    return node.returns is not None and ast.unparse(node.returns) == annotation


TARGETS = {
    "findings":  ("design_checks.py",
                  lambda fn: fn.name.endswith("_findings"),
                  "[]"),
    "blocks":    ("pipeline.py",
                  lambda fn: fn.name.startswith("_") and fn.name.endswith("_block"),
                  '""'),
    # Every objection `check_script` can raise. Selected by SIGNATURE rather
    # than by a list of names — private, and returning the objection list — so
    # a preflight check added later is swept the day it lands, which is the
    # only version of this that stays true. It is also exactly what makes `[]`
    # the right neutral value for them.
    "preflight": ("llm.py",
                  lambda fn: (fn.name.startswith("_")
                              and _returns(fn, "list[str]")),
                  "[]"),
    # Both directions, because half a sweep proves half a predicate. Selected
    # by signature again — private, annotated `-> bool` — so a rule added later
    # is swept the day it lands. `__bool__` is excluded: neutering a
    # dataclass's own truthiness is a different question from neutering a rule,
    # and it makes every caller of that object behave arbitrarily.
    "predicates": ("design_checks.py",
                   lambda fn: (fn.name.startswith("_")
                               and fn.name != "__bool__"
                               and _returns(fn, "bool")),
                   ("True", "False")),
}

#: Tried in this order, and the sweep stops at the first module that goes red.
#: Ordering is only about speed — a check covered by the first module costs one
#: run instead of twenty-nine — so a module added later needs no entry here.
PRIORITY = ("test_design_checks.py", "design_coverage.py", "test_actions.py",
            "test_design_gate.py", "test_pipeline_flow.py",
            "test_context_economy.py", "test_contracts.py")


def test_modules() -> list[Path]:
    found = sorted(HERE.glob("test_*.py")) + sorted(HERE.glob("design_coverage.py"))
    order = {name: i for i, name in enumerate(PRIORITY)}
    return sorted(found, key=lambda p: (order.get(p.name, len(PRIORITY)), p.name))


def neuter(source: str, fn: ast.FunctionDef, value: str) -> str:
    """The module's source with *fn* returning *value* before anything else."""
    lines = source.split("\n")
    first = fn.body[0]
    # After the docstring, if there is one — inserting above it would turn the
    # docstring into dead code and, worse, silently change nothing when the
    # function's first statement IS the docstring.
    after = (first.end_lineno
             if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
             and isinstance(first.value.value, str)
             else first.lineno - 1)
    return "\n".join(lines[:after]
                     + [" " * first.col_offset + f"return {value}"]
                     + lines[after:])


def run(module: Path) -> bool:
    """True when the module passes. `-B` because two edits of the same length
    within one second leave CPython serving the first one's .pyc — the trap
    CLAUDE.md records for mutation-testing `design_checks`."""
    try:
        done = subprocess.run([sys.executable, "-B", str(module)],
                              capture_output=True, text=True, timeout=900,
                              cwd=ROOT)
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0


def imports_cleanly(module_name: str) -> bool:
    """A mutation that breaks the import makes EVERY module go red, which reads
    exactly like a well-covered check. Checked separately so it cannot."""
    done = subprocess.run([sys.executable, "-B", "-c", f"import {module_name}"],
                          capture_output=True, text=True, cwd=ROOT)
    return done.returncode == 0


def sweep(target: str, only: str | None) -> list[tuple[str, str]]:
    filename, wanted, value = TARGETS[target]
    values = value if isinstance(value, tuple) else (value,)
    path = ROOT / filename
    original = path.read_text()
    module_name = path.stem
    fns = [n for n in ast.walk(ast.parse(original))
           if isinstance(n, ast.FunctionDef) and wanted(n)
           and (only is None or n.name == only)]
    if not fns:
        print(f"  no functions matched in {filename}"
              + (f" for --only {only}" if only else ""))
        return []

    print(f"\n=== {filename}: {len(fns)} check(s) ===")
    missed = []
    try:
        for fn in fns:
            for one in values:
                label = fn.name if len(values) == 1 else f"{fn.name} -> {one}"
                path.write_text(neuter(original, fn, one))
                if not imports_cleanly(module_name):
                    print(f"  SKIP    {label}  (neutering it breaks the "
                          f"import — the neutral value is wrong for this one)")
                    continue
                caught = next((m.name for m in test_modules() if not run(m)),
                              None)
                if caught:
                    print(f"  caught  {label:38} by {caught}")
                else:
                    print(f"  MISSED  {label:38} nothing went red")
                    missed.append((filename, label))
    finally:
        path.write_text(original)
        if path.read_text() != original:
            print(f"\n!!! {filename} WAS NOT RESTORED — restore it from git "
                  f"before doing anything else !!!")
            raise SystemExit(2)
    return missed


#: Held for as long as a sweep is rewriting the working tree.
#:
#: THE SWEEP EDITS SOURCE FILES IN PLACE, and anything that reads them while
#: it does gets a neutered check and reports a phantom regression. That is not
#: hypothetical: a full suite run alongside a sweep failed `test_budget` and
#: `test_lessons` on one pass and `test_preflight` on the next, with the tree
#: clean and every module green on its own — a DIFFERENT module each time,
#: which is the signature and also the reason it reads as flakiness rather
#: than as a race. The dangerous direction is the other one: a suite that
#: goes green against a mutated file says a check is fine when it is not.
#:
#: So the lock is not politeness. `run_tests.py` refuses to start while it is
#: held, and says which of the two is wrong — the D0 rule the runner already
#: applies to missing dependencies.
LOCK = ROOT / ".vacuity-sweep-running"


def _take_lock() -> bool:
    """Claim the tree, or report who has it. Exclusive create, never a check
    followed by a write — two sweeps started together would both pass that."""
    try:
        with open(LOCK, "x") as fh:
            fh.write(f"{os.getpid()}\n")
        return True
    except FileExistsError:
        held = LOCK.read_text().strip() or "?"
        print(f"A vacuity sweep is already running (pid {held}).\n"
              f"Two sweeps rewriting the same files would restore each "
              f"other's mutations.\nIf no such process exists, remove "
              f"{LOCK.name} and try again.")
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", action="store_true",
                    help="sweep pipeline.py's prompt blocks instead")
    ap.add_argument("--preflight", action="store_true",
                    help="sweep llm.py's check_script objections instead")
    ap.add_argument("--predicates", action="store_true",
                    help="sweep design_checks' bool rules, BOTH directions")
    ap.add_argument("--all", action="store_true", help="sweep every target")
    ap.add_argument("--only", metavar="NAME", help="sweep one function by name")
    args = ap.parse_args()

    if not _take_lock():
        return 2

    targets = (list(TARGETS) if args.all
               else ["blocks"] if args.blocks
               else ["preflight"] if args.preflight
               else ["predicates"] if args.predicates else ["findings"])
    missed = []
    try:
        for target in targets:
            missed += sweep(target, args.only)
    finally:
        # In a `finally` for the reason the byte restore is: a sweep that dies
        # holding the lock locks the suite out of a tree that is already fine.
        LOCK.unlink(missing_ok=True)

    print("\n" + "=" * 62)
    if not missed:
        print("Every check swept was noticed by the suite.")
        return 0
    print(f"{len(missed)} check(s) nothing noticed — untested, or unreachable:")
    for filename, name in missed:
        print(f"  {filename}::{name}")
    print("\nA check that can be deleted with the suite still green is not a\n"
          "check. Find out which of the two it is before adding another.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
