#!/usr/bin/env python3
"""Run every test module and summarise.

    python tests/run_tests.py          # all
    python tests/run_tests.py preflight gate    # only modules matching these
    python tests/run_tests.py -j 4     # four modules at once (output per module)
    python tests/run_tests.py --shard 2/16 --report shard-2.json
                                       # one machine's share (_shards.py)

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
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import _shards as shards

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

#: import name -> distribution name, for the packages the suite cannot run
#: without. A fresh clone has none of them, and without this the runner
#: reported 24 of 29 modules FAILED with a ModuleNotFoundError apiece —
#: indistinguishable, at a glance, from 24 real regressions. That is this
#: project's own D0 rule applied to its test runner: a check that COULD NOT
#: RUN must be reported as such, never as a check that failed.
REQUIRED_IMPORTS = {"dotenv": "python-dotenv", "rich": "rich"}

#: The other half of requirements.txt, and it must NEVER join the set above.
#: CLAUDE.md is explicit that Pillow is an enhancement the code degrades
#: without (it costs the contact sheet), and `test_review_sheet` SKIPS when it
#: is absent, which is a result rather than a problem. A runner that refused to
#: start over it would assert the opposite of what that module exists to prove.
#: (prompt_toolkit, the terminal UI's pinned input box, went with the terminal
#: UI, MCP_ONLY.md.)
OPTIONAL_IMPORTS = {"PIL": "pillow",
                    "certifi": "certifi",
                    # the dynamics engine's process (SIMULATION_DYNAMICS.md):
                    # without them simulate("motion") is NOT MEASURED and its
                    # tests SKIP
                    "mujoco": "mujoco", "coacd": "coacd",
                    # `show` writes a GIF without it (visuals.py)
                    "av": "av"}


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


#: Modules that run ALONE after the others under `-j`: they time two things
#: running at once against one after the other, which other modules loading
#: every core makes meaningless (test_kernel_mcp_concurrent read 33 s against
#: 27 s for its two designs in a row, four at a time on 2026-12-16).
ALONE = {"test_kernel_mcp_concurrent", "test_mcp_concurrent"}


def _jobs(argv: list[str]) -> tuple[int, list[str]]:
    """`-j N` / `-jN` / `--jobs N` out of argv: how many modules run at once.
    `-j 0` means one per CPU."""
    jobs, rest, i = 1, [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("-j", "--jobs") and i + 1 < len(argv):
            jobs, i = int(argv[i + 1]), i + 2
            continue
        if a.startswith("-j") and a[2:].isdigit():
            jobs = int(a[2:])
        else:
            rest.append(a)
        i += 1
    if jobs == 0:
        jobs = os.cpu_count() or 1
    return max(1, jobs), rest


def _option(argv: list[str], name: str) -> tuple[str | None, list[str]]:
    """`name VALUE` out of argv."""
    if name not in argv:
        return None, argv
    i = argv.index(name)
    if i + 1 >= len(argv):
        raise SystemExit(f"{name} wants a value")
    return argv[i + 1], argv[:i] + argv[i + 2:]


def _run_module(module: Path, env: dict, parallel: bool) -> tuple[str, int, float]:
    """Run one module; its whole output, exit code and seconds.

    In parallel each module writes its runtime files (renders,
    `latest_mesh.json`) to a folder of its own: they are fixed names, so two
    modules sharing one folder would read each other's picture. The kernel's
    settings and caches are already per module (`_kernel_harness`), and the
    run logs too (`_harness`). Its temporary folder is its own as well
    (`TMPDIR`), so a check that no solver folder was left behind
    (test_kernel_buckling) does not see another module's."""
    child = dict(env)
    scratch = None
    if parallel:
        scratch = tempfile.mkdtemp(prefix=f"athena-{module.stem[5:]}-")
        child["TMPDIR"] = scratch
        if not env.get("AI_CAD_RUNTIME_DIR"):
            run = Path(scratch) / "run"
            run.mkdir()
            child["AI_CAD_RUNTIME_DIR"] = str(run)
    start = time.monotonic()
    try:
        proc = subprocess.run([sys.executable, "-B", str(module)], cwd=HERE,
                              capture_output=True, text=True, env=child)
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
    return proc.stdout + proc.stderr, proc.returncode, time.monotonic() - start


def main(argv: list[str]) -> int:
    jobs, argv = _jobs(argv)
    shard_text, argv = _option(argv, "--shard")
    report_path, argv = _option(argv, "--report")
    if report_path and not shard_text:
        print("--report goes with --shard")
        return 2
    modules = sorted(HERE.glob("test_*.py"))
    shard = None
    if shard_text:
        shard = shards.parse_shard(shard_text)
        mine = shards.split([m.stem for m in modules], shard[1],
                            shards.recorded_times())[shard[0] - 1]
        modules = [m for m in modules if m.stem in mine]
        print(f"Shard {shard[0]}/{shard[1]}: {len(modules)} modules: "
              + " ".join(mine), flush=True)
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

    results: list[tuple[str, int, str, str]] = []
    seconds: dict[str, float] = {}

    def record(module: Path, out: str, code: int, took: float) -> None:
        print(f"\n{'━' * 70}\n{module.name}  ({took:.0f} s)\n{'━' * 70}")
        print(out.rstrip(), flush=True)
        skipped = out.lstrip().startswith("SKIP")
        # Surface the assertion count: a module whose number quietly drops is
        # a check that stopped running, which is how this suite once passed
        # while validating nothing.
        found = re.search(r"\((\d+) assertions?(?: ran)?\)", out)
        count = found.group(1) if found else "?"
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
        results.append((module.stem, code, "SKIP" if skipped else "", count))
        seconds[module.stem] = took

    began = time.monotonic()
    if jobs == 1:
        for module in modules:
            record(module, *_run_module(module, env, parallel=False))
    else:
        # Longest first (the kernel modules), so the last minutes are not one
        # slow module running alone; each module's output is printed whole
        # when it finishes, never interleaved with another's.
        alone = [m for m in modules if m.stem in ALONE]
        order = sorted((m for m in modules if m.stem not in ALONE),
                       key=lambda m: (not m.stem.startswith("test_kernel"),
                                      -m.stat().st_size))
        print(f"Running {len(order)} modules, {jobs} at a time"
              + (f", then {len(alone)} alone" if alone else "") + ".", flush=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(_run_module, m, env, True): m for m in order}
            for future in as_completed(futures):
                record(futures[future], *future.result())
        for module in alone:
            record(module, *_run_module(module, env, parallel=False))
        results.sort(key=lambda r: r[0])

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
          f"{total_checks} assertions, {time.monotonic() - began:.0f} s"
          + (f" ({jobs} at a time)" if jobs > 1 else ""))
    if report_path:
        shards.write_report(Path(report_path), shard, [
            {"module": name, "code": code, "skip": note == "SKIP",
             "assertions": int(count) if count.isdigit() else None,
             "seconds": round(seconds[name], 1)}
            for name, code, note, count in results])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
