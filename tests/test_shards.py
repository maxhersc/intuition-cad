"""The suite split over machines (tests/_shards.py, .github/workflows/suite.yml).

What a release rests on: every module lands in exactly one share, and the
collector refuses when a share is missing, a module did not run or ran twice,
or one failed or gave no verdict. Each refusal is provoked here.
"""
import copy
import re

import _shards as shards
from _harness import ROOT, check, report, section

mods = shards.all_modules()
times = shards.recorded_times()

section("the split")
check("this module is in the list (not vacuous)", "test_shards" in mods and len(mods) > 200,
      len(mods))
check("times are recorded for most modules",
      sum(m in times for m in mods) > 0.9 * len(mods))
for n in (1, 2, 16, 300):
    parts = shards.split(mods, n, times)
    check(f"{n} shares: every module exactly once",
          len(parts) == n and sorted(m for p in parts for m in p) == mods)
check("the same split on every machine",
      shards.split(mods, 16, times) == shards.split(list(reversed(mods)), 16, times))
fake = shards.split(["test_new", "test_a", "test_b"], 2, {"test_a": 100, "test_b": 5})
check("a module with no recorded time still runs, costed at the default",
      fake == [["test_a"], ["test_b", "test_new"]], fake)
loads = [sum(times.get(m, shards.UNKNOWN_SECONDS) for m in p)
         for p in shards.split(mods, 16, times)]
longest = max(times[m] for m in mods if m in times)
check("the shares are balanced by time",
      max(loads) <= max(longest, sum(loads) / 16 * 1.1), [round(v) for v in loads])
check("2/16 parses", shards.parse_shard("2/16") == (2, 16))
for bad in ("0/16", "17/16", "2", "a/b", "1/0"):
    try:
        shards.parse_shard(bad)
        refused = False
    except ValueError:
        refused = True
    check(f"--shard {bad} is refused", refused)

section("the collector")
names = ["test_a", "test_b", "test_c"]


def one(module, code=0):
    return {"module": module, "code": code, "skip": False, "assertions": 5, "seconds": 1.0}


good = [{"shard": 1, "shards": 2, "results": [one("test_a"), one("test_c")]},
        {"shard": 2, "shards": 2, "results": [one("test_b")]}]


def problems(change=None, reports=None, modules=names):
    reports = copy.deepcopy(good if reports is None else reports)
    if change:
        change(reports)
    return " | ".join(shards.collect(reports, 2, modules)[0])


check("all shares, all passing: no problem", problems() == "", problems())
for label, change, words in (
        ("a missing share", lambda r: r.pop(), "shard 2/2: no report"),
        ("a share twice", lambda r: r.append(r[0]), "reported twice"),
        ("a module nobody ran", lambda r: r[0]["results"].pop(), "test_c: ran 0 times"),
        ("a module run twice", lambda r: r[1]["results"].append(one("test_a")),
         "test_a: ran 2 times"),
        ("a failed module", lambda r: r[1]["results"][0].update(code=1),
         "test_b: FAILED in shard 2 (exit 1)"),
        ("a module with no verdict", lambda r: r[1]["results"][0].update(code=3),
         "no verdict"),
        ("a share of another split", lambda r: r[0].update(shards=3), "not one of 2")):
    got = problems(change)
    check(f"{label} fails", words in got, got)
check("no report at all fails", "no report" in problems(reports=[]))
check("an empty checkout fails", "no test modules" in problems(reports=[], modules=[]))
found, rows = shards.collect(good, 2, names + ["test_d"])
check("the summary says FAILED and why",
      "FAILED" in shards.summary(found, rows, 2) and "test_d: ran 0" in
      shards.summary(found, rows, 2))
check("and passed when nothing is wrong",
      "Test suite: passed" in shards.summary(*shards.collect(good, 2, names), 2))

section("the workflow")


def code(name):
    """A workflow without its comments."""
    text = (ROOT / ".github" / "workflows" / name).read_text()
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


wf = code("suite.yml")
size = int(re.search(r"SHARDS: (\d+)", wf)[1])
matrix = [int(v) for v in re.search(r"shard: \[([\d, ]+)\]", wf)[1].split(",")]
check("the matrix is every share", matrix == list(range(1, size + 1)), matrix)
check("each job runs its share and reports it",
      '--shard "${{ matrix.shard }}/$SHARDS"' in wf and "--report" in wf)
check("a failing share fails the step through the tee",
      "set -o pipefail" in wf and "shell: bash" in wf)
check("one failure does not cancel the others", "fail-fast: false" in wf)
check("the last job always runs and collects",
      re.search(r"  all:\n    needs: shard\n    if: always\(\)", wf) is not None
      and '_shards.py collect reports --shards "$SHARDS"' in wf)
scripts = re.findall(r"python3 (\S+\.py)", wf)
check("every script the workflow runs is there",
      len(scripts) >= 2 and all((ROOT / s).is_file() for s in scripts), scripts)
check("it can only read", "permissions:\n  contents: read\n" in wf and not re.search(r": write\b", wf)
      and "secrets" not in wf)
for system, runner in (("windows", "windows-latest"), ("macos", "macos-15")):
    text = code(f"{system}.yml")
    size = int(re.search(r"SHARDS: (\d+)", text)[1])
    matrix = [int(v) for v in re.search(r"shard: \[([\d, ]+)\]", text)[1].split(",")]
    check(f"{system} can be called, and runs every share of the full suite there",
          "  workflow_call:\n" in text and f"runs-on: {runner}\n" in text
          and matrix == list(range(1, size + 1))
          and '--shard "${{ matrix.shard }}/$SHARDS"' in text and "set -o pipefail" in text
          and "fail-fast: false" in text and not re.search(r"tests/run_tests.py [a-z]", text), matrix)
    check(f"{system}: its last job always runs, collects every share and fails a share that failed",
          re.search(r"  all:\n    needs: shard\n    if: always\(\)", text) is not None
          and '_shards.py collect reports --shards "$SHARDS"' in text
          and '[ "$RESULT" = success ]' in text
          and f"name: {system}-shard-" in text and f"pattern: {system}-shard-*" in text)
    check(f"{system}: a run by hand cannot cancel a release's",
          f"group: {system}-${{{{ github.workflow }}}}-" in text)
    check(f"{system}: it can only read",
          "permissions:\n  contents: read\n" in text and not re.search(r": write\b", text)
          and "secrets" not in text)
checking = code("suite-check.yml")
check("a change to any suite is checked before it merges",
      "needs: [test, windows, macos, native]" in checking and "- .github/workflows/windows.yml" in checking
      and "- .github/workflows/macos.yml" in checking)
check("the test-only workflow cannot publish",
      "contents: read" in checking and not re.search(r": write\b", checking)
      and "secrets" not in checking and "release.py" not in checking
      and "release.yml" not in checking)

raise SystemExit(report(min_checks=44))
