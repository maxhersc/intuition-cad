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
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent

#: (module, name predicate, what the neutered function returns instead).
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
            path.write_text(neuter(original, fn, value))
            if not imports_cleanly(module_name):
                print(f"  SKIP    {fn.name}  (neutering it breaks the import — "
                      f"the neutral value is probably wrong for this one)")
                continue
            caught = next((m.name for m in test_modules() if not run(m)), None)
            if caught:
                print(f"  caught  {fn.name:34} by {caught}")
            else:
                print(f"  MISSED  {fn.name:34} nothing went red")
                missed.append((filename, fn.name))
    finally:
        path.write_text(original)
        if path.read_text() != original:
            print(f"\n!!! {filename} WAS NOT RESTORED — restore it from git "
                  f"before doing anything else !!!")
            raise SystemExit(2)
    return missed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", action="store_true",
                    help="sweep pipeline.py's prompt blocks instead")
    ap.add_argument("--preflight", action="store_true",
                    help="sweep llm.py's check_script objections instead")
    ap.add_argument("--all", action="store_true", help="sweep every target")
    ap.add_argument("--only", metavar="NAME", help="sweep one function by name")
    args = ap.parse_args()

    targets = (list(TARGETS) if args.all
               else ["blocks"] if args.blocks
               else ["preflight"] if args.preflight else ["findings"])
    missed = []
    for target in targets:
        missed += sweep(target, args.only)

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
