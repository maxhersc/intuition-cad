"""A parameter study: values against results (TEST_AND_ADJUST.md section 2).

Numbers the design's `P` states, each with the values to try, and the
tests to run. Each variant is the design's recipe replayed with those values in a
kernel process of its own, so the design, its file and its history are not
touched. No model is called. The answer is one table.

It is not a search or an optimiser: it runs what it is asked and says what it
measured.
"""

from __future__ import annotations

import contextlib
import itertools
import math
import os
import threading
import time
from dataclasses import dataclass, field

import acceptance
import kernel_client
import kernel_pool
import llm
import program_recipe
import ranges
import recipe_runs

#: Combinations held as a table. Time (`time_limit_s`) is what ends a study; this is memory only.
MAX_ROWS = 100_000
#: Seconds a study runs for when the call does not say (`time_limit_s`).
TIME_LIMIT = 300.0
#: The id of a test that was given as the harness's own `held` item.
HELD = acceptance.HELD_ID


class StudyError(ValueError):
    """Why a study cannot be run at all, in words."""


@dataclass
class Test:
    id: str
    item: dict | None = None        # an acceptance item
    query: str = ""                 # or a measure / simulate query
    args: dict = field(default_factory=dict)
    read: list = field(default_factory=list)
    problem: str = ""               # why it cannot be run as written
    held: bool = False              # the harness's own `held` item


@dataclass
class Row:
    values: dict
    as_is: bool = False
    ran: bool = False
    error: str = ""
    volume_mm3: float | None = None
    cells: list = field(default_factory=list)       # (verdict, text) per test
    seconds: float = 0.0


# ─── what is asked ──────────────────────────────────────────────────────────

def _numbers(name, values) -> list[float]:
    if not (isinstance(values, list) and values
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in values)):
        raise StudyError(f"`vary.{name}` is a list of numbers to try")
    return list(dict.fromkeys(values))


def variants(code: str, vary) -> tuple[list[str], list[tuple[dict, bool]]]:
    """(the names varied, [(values, is the design as it is)]), the design as it
    is first."""
    stated = program_recipe.params(code)
    if not isinstance(vary, dict) or not vary:
        raise StudyError("`vary` names numbers of `P`, each with the values "
                         "to try, e.g. {\"wall\": [1.5, 2, 3]}")
    names = list(vary)
    unknown = [n for n in names if n not in stated]
    if unknown:
        have = ", ".join(f"{k} = {v:g}" for k, v in stated.items()) or "none"
        raise StudyError(f"`P` states no number {', '.join(map(repr, unknown))}. It states: {have}")
    lists = [_numbers(n, vary[n]) for n in names]
    count = math.prod(map(len, lists))
    if count > MAX_ROWS:
        raise StudyError(f"`vary` makes {count:,} combinations, more than the {MAX_ROWS:,} a table holds: "
                         "give fewer values, or search with `run_code`")
    now = {n: stated[n] for n in names}
    rest = [dict(zip(names, combo)) for combo in itertools.product(*lists)]
    return names, [(now, True)] + [(v, False) for v in rest if v != now]


def tests_of(raw, items: list[dict], held: bool) -> list[Test]:
    """The tests to run. With none given, the design's acceptance list, and the
    `held` item where `check` would add it."""
    if raw in (None, []):
        out = [Test(i["id"], item=i) for i in items]
        if held and not any(i["kind"] == "held" for i in items):
            out.insert(0, Test(HELD, held=True))
        return out
    if not isinstance(raw, list):
        raise StudyError("`tests` is a list of objects, each with an `id` and a `kind` "
                         "(an acceptance item) or a `query`")
    out: list[Test] = []
    for n, entry in enumerate(raw, 1):
        if not isinstance(entry, dict):
            raise StudyError(f"test {n} is not an object")
        ident = str(entry.get("id") or f"t{n}").strip().lower()
        while any(t.id == ident for t in out):
            ident += f"_{n}"
        if entry.get("query"):
            args = entry.get("args")
            if args is None:
                args = {k: v for k, v in entry.items()
                        if k not in ("id", "query", "read", "args", "says")}
            read = entry.get("read") or []
            read = [read] if isinstance(read, str) else list(read)
            test = Test(ident, query=str(entry["query"]).strip(), args=args, read=read)
            if not isinstance(args, dict):
                test.problem = "`args` is an object of the query's arguments"
        elif entry.get("kind"):
            declared = {"says": ident, **entry, "id": ident}
            item, problems = acceptance.normalise_item(declared)
            test = Test(ident, item=item)
            if problems:
                test.problem = "; ".join(problems)
        else:
            raise StudyError(f"test `{ident}` has neither a `kind` (an acceptance item) "
                             f"nor a `query`")
        out.append(test)
    return out


# ─── one variant ────────────────────────────────────────────────────────────

_pool: kernel_pool.KernelPool | None = None
#: One `study` at a time. What builds on a copy borrows one of `_copies` (`on_copy`).
_lock = threading.Lock()
DESIGN = "athena-study"
#: Kernels that hold variants at once unless the caller says: each is a process of its own,
#: about 170 MB before it opens anything large.
COPIES = max(1, min(4, (os.cpu_count() or 2) // 2))


class Copy:
    """One kernel that holds one variant, and which one (*holding*, the caller's own key: None when
    it holds nothing of anybody's)."""

    def __init__(self, number: int):
        self.design = DESIGN if number == 0 else f"{DESIGN}-{number}"
        self.member, self.holding, self.busy, self.lost, self.owner = None, None, False, False, None

    def request(self, kind, **fields):
        restarts = self.member.restarts
        try:
            return self.member.request(kind, **fields)
        except BaseException:
            self.lost = True        # it was given up: the kernel may be at it still
            raise
        finally:
            if self.member.restarts != restarts:
                self.holding = None         # it crashed: what it holds now is not known

    def __getattr__(self, name):
        return getattr(self.__dict__["member"], name)


_copies: list[Copy] = []
_free = threading.Condition()


def pool() -> kernel_pool.KernelPool:
    global _pool
    if _pool is None:
        # a kernel for each copy; how many copies there are is `on_copy`'s to say
        _pool = kernel_pool.KernelPool(size=10_000)
    return _pool


def use_pool(replacement: kernel_pool.KernelPool | None) -> None:
    """Replace (or, with None, drop) the pool. For tests."""
    global _pool
    _pool = replacement
    _copies.clear()


def shutdown() -> None:
    global _pool
    held, _pool = _pool, None
    _copies.clear()
    if held is not None:
        held.shutdown()


def _borrow(key, most: int, owner) -> Copy:
    """An idle copy: the one that holds *key*, else one whose kernel runs and that holds nothing, else
    the longest unused; a new one when none is idle. While *owner* has *most* of them it waits."""
    while True:
        with _free:
            if sum(c.busy and c.owner == owner for c in _copies) < max(1, most):
                idle = [c for c in _copies if not c.busy]
                found = next((c for c in idle if key is not None and c.holding == key), None) or min(
                    idle, key=lambda c: (c.member is None or not c.member.running(), c.holding is not None),
                    default=None)
                if found is None:
                    found = Copy(len(_copies))
                    _copies.append(found)
                found.busy, found.owner = True, owner
                # last in line, so that of the idle ones the longest unused is built over
                _copies.remove(found)
                _copies.append(found)
                return found
            _free.wait(0.25)
        llm.raise_if_cancelled()


def _stop(copy: Copy) -> None:
    """End its kernel. The next to borrow it starts another."""
    copy.holding, copy.lost = None, False
    if copy.member is not None:
        proc = copy.member.proc
        if proc is not None and proc.poll() is None:
            proc.kill()
        copy.member.stop()


@contextlib.contextmanager
def on_copy(key=None, most: int = 1, owner="study"):
    """This thread's requests go to a kernel that is not the design's inside the block, and no other
    thread's do. Gives the `Copy`; `copy.holding == key` says it still has that variant built. The
    threads of one *owner* have up to *most* kernels between them. One that was left at work by a
    request that was given up (a timeout, a cancel) is ended, so the next variant does not wait for
    it."""
    copy = _borrow(key, most, owner)
    try:
        copy.member = pool().home(copy.design)
        with llm.scoped_design(), kernel_client.using(copy), llm.no_render():
            llm.use_design(copy.design)
            yield copy
    finally:
        try:
            if copy.lost:
                _stop(copy)
        finally:
            with _free:
                copy.busy = False
                _free.notify_all()


def let_go(mine) -> None:
    """The copies whose `holding` *mine* accepts are done with: one kernel is kept for the next
    caller, with its document closed, and the rest are ended."""
    with _free:
        done = [c for c in _copies if not c.busy and (c.holding is None or mine(c.holding))]
        for copy in done:
            copy.busy = True
        keep = len(done) == len(_copies)
    for n, copy in enumerate(done):
        try:
            if keep and n == 0:
                if copy.holding is not None:
                    with llm.scoped_design(), kernel_client.using(copy):
                        llm.use_design(copy.design)
                        close_copy(copy)
                if copy.lost:
                    _stop(copy)
            else:
                _stop(copy)
        finally:
            with _free:
                copy.busy = False
                _free.notify_all()


def rebuild(entries: list, plan: dict | None, material: str, values: dict):
    """(error, state) of the recipe replayed with *values*, inside `on_copy`."""
    llm.send_request_to_fusion("new_document", label="study")
    error, _, state = recipe_runs._replay_entries(
        [dict(e) for e in entries], plan, {}, values=dict(values), render_last=False)
    if not error and material:
        recipe_runs._apply_material(material)
    if not error:
        state = llm.get_fusion_state().get("state") or state
    return error, state


def close_copy(copy: Copy) -> None:
    """Close what *copy* holds, inside `on_copy`. The next `rebuild` starts a new one anyway."""
    copy.holding = None
    if copy.lost:
        return                      # its kernel is about to be ended
    try:
        llm.send_request_to_fusion("close_document", timeout=30)
    except llm.PipelineCancelled:
        raise
    except Exception:       # noqa: BLE001
        pass


@contextlib.contextmanager
def built(entries: list, plan: dict | None, material: str, values: dict):
    """The recipe replayed with *values* in a kernel that is not the design's.
    Yields `(error, state)`; measurements made inside the block read that copy."""
    with on_copy() as copy:
        copy.holding = None
        try:
            yield rebuild(entries, plan, material, values)
        finally:
            close_copy(copy)


def _clip(text) -> str:
    """A cell on one line, whole: the caller sizes the reply (FULL_ANSWERS.md §1)."""
    return " ".join(str(text).split())


def _item_cell(results) -> tuple[bool | None, str]:
    """An acceptance item's results as one verdict and its words."""
    states = [r.status for r in results]
    if acceptance.FAIL in states:
        bad = [r for r in results if r.status == acceptance.FAIL]
        more = f" (+{len(bad) - 1} more)" if len(bad) > 1 else ""
        return False, f"FAIL {bad[0].measured}{more}"
    if results and all(s == acceptance.PASS for s in states):
        return True, f"PASS {results[0].measured}"
    other = next((r for r in results if r.status != acceptance.PASS), None)
    why = other.measured if other else ""
    return None, f"NOT MEASURED {why.removeprefix('NOT MEASURED:').strip()}"


def _query_cell(test: Test, measure) -> tuple[bool | None, str]:
    try:
        if not ranges.has(test.args):
            answer = measure(test.query, **test.args)
            return (ranges.verdict_of(test.query, answer),
                    ranges.headline(test.query, answer, test.read))
        found = ranges.checked(test.args)
        rows = []
        for end in ranges.ends(found):
            answer = measure(test.query, **ranges.at(test.args, end))
            rows.append((ranges.label(end), ranges.verdict_of(test.query, answer),
                         ranges.headline(test.query, answer, test.read)))
    except llm.PipelineCancelled:
        raise
    except Exception as exc:    # noqa: BLE001 — a question that failed is a cell
        return None, f"could not measure: {exc}"
    said = "; ".join(f"at {lab}: {text}" for lab, _, text in rows)
    verdicts = [v for _, v, _ in rows]
    if all(v is True for v in verdicts):
        return True, "holds at every end; " + said
    if all(v is False for v in verdicts):
        return False, "fails at every end; " + said
    if True in verdicts and False in verdicts:
        return None, "DEPENDS ON THE VALUE; " + said
    return None, said


def run_test(test: Test, state: dict, measure) -> tuple[bool | None, str]:
    if test.problem:
        return None, f"NOT MEASURED {test.problem}"
    if test.query:
        return _query_cell(test, measure)
    if test.held:
        return _item_cell(acceptance.evaluate([], state, measure=measure, held=True))
    return _item_cell(acceptance.evaluate([test.item], state, measure=measure, held=False))


def _volume(state: dict) -> float | None:
    bodies = (state or {}).get("bodies") or []
    sizes = [b.get("volume_cm3") for b in bodies]
    if not sizes or any(s is None for s in sizes):
        return None
    return 1000.0 * sum(sizes)


def run(entries: list, plan: dict | None, material: str, combos: list, tests: list[Test],
        *, measure, time_limit: float = TIME_LIMIT, build=None,
        clock=time.monotonic) -> list[Row]:
    """Every variant built and tested. A variant not reached inside
    *time_limit* is a row that did not run."""
    build = build or built
    rows = [Row(values, as_is) for values, as_is in combos]
    began = clock()
    with _lock:
        for n, row in enumerate(rows):
            llm.raise_if_cancelled()
            if n and clock() - began >= time_limit:
                break
            llm.note_progress(f"study: variant {n + 1} of {len(rows)} ({_values(row.values)})",
                              n, len(rows))
            started = clock()
            row.ran = True
            try:
                with build(entries, plan, material, row.values) as (error, state):
                    if error:
                        row.error = error
                    else:
                        row.volume_mm3 = _volume(state)
                        row.cells = [run_test(t, state, measure) for t in tests]
            except llm.PipelineCancelled:
                raise
            except Exception as exc:    # noqa: BLE001 — one variant's crash is its row
                row.error = row.error or f"the copy could not be built or measured: {exc}"
                row.cells = []
            row.seconds = clock() - started
    return rows


# ─── the table ──────────────────────────────────────────────────────────────

def _values(values: dict) -> str:
    return ", ".join(f"{k}={v:g}" for k, v in values.items())


def passing(rows: list[Row], tests: list[Test]) -> tuple[list[int], list[Row]]:
    """(the tests that judge, the rows at which every one of them passed). An
    acceptance item always judges; a query judges where it answered pass or
    fail for some variant. A row that could not judge one has not passed it."""
    judging = [i for i, t in enumerate(tests)
               if not t.query or any(len(r.cells) > i and r.cells[i][0] is not None
                                     for r in rows)]
    good = [r for r in rows if r.ran and not r.error and judging
            and all(r.cells[i][0] is True for i in judging)]
    return judging, good


def table(names: list[str], rows: list[Row], tests: list[Test], seconds: float) -> str:
    ran = [r for r in rows if r.ran]
    lines = [f"Study of {', '.join(names)}: each variant is the design rebuilt with that "
             f"value on a copy. The design is unchanged. * = the design as it is.",
             " | ".join([", ".join(names), "volume mm3", *[t.id for t in tests], "s"])]
    for row in ran:
        mark = ("*" if row.as_is else "") + ", ".join(f"{row.values[n]:g}" for n in names)
        if row.error:
            lines.append(f"{mark} | did not build: {_clip(row.error)} | {row.seconds:.1f}")
            continue
        volume = "-" if row.volume_mm3 is None else f"{row.volume_mm3:.0f}"
        lines.append(" | ".join([mark, volume, *[_clip(text) for _, text in row.cells],
                                 f"{row.seconds:.1f}"]))
    left = [r for r in rows if not r.ran]
    if left:
        lines.append(f"NOT RUN ({len(left)}, by the time limit; `time_limit_s` raises it): "
                     + _clip("; ".join(_values(r.values) for r in left)))
    judging, good = passing(rows, tests)
    if not tests:
        lines.append("No tests: the table shows what built and its volume.")
    elif not judging:
        lines.append("No test here judges pass or fail; compare the numbers.")
    else:
        which = ", ".join(tests[i].id for i in judging)
        lines.append(f"Every judging test ({which}) passed at: "
                     + (_clip("; ".join(_values(r.values) + (" (as it is)" if r.as_is else "")
                                        for r in good))
                        if good else "none of the variants run"))
    lines.append(f"{len(ran)} variant(s) in {seconds:.1f} s.")
    return "\n".join(lines)


# ─── the tool ───────────────────────────────────────────────────────────────

def _source(run_) -> tuple[list[dict], str, str]:
    """(the recipe, its program's code, a note) for the design *run_* holds. A
    design file is the program as it is NOW; else the recipe's program."""
    entries = [dict(e) for e in run_.ctx.recipe or []]
    at = next((i for i in range(len(entries) - 1, -1, -1)
               if program_recipe.is_program(entries[i])), None)
    built_code = str(entries[at]["args"].get("code") or "") if at is not None else None
    code, note = built_code, ""
    if run_.file is not None:
        text, why = run_.file.text()
        if text is None and code is None:
            raise StudyError(why)
        if text is not None:
            if built_code is not None and text != built_code:
                note = ("The design file has changed since its last build; the study "
                        "used the file as it is now.\n")
            code = text
    if code is None:
        raise StudyError("a study varies numbers a program states in `P`; this design "
                         "has no program")
    if at is None:
        entries = [{"seq": 1, "action": program_recipe.ACTION, "args": {"code": code}}]
    else:
        entries[at] = {**entries[at], "args": {**entries[at]["args"], "code": code}}
    return entries, code, note


def handle(run_, args: dict, *, measure, held: bool) -> tuple[str, bool]:
    """The `study` tool for one agent run (`one_agent._Run`)."""
    try:
        entries, code, note = _source(run_)
        names, combos = variants(code, args.get("vary"))
        tests = tests_of(args.get("tests"), list(run_.items), held)
        limit = args.get("time_limit_s")
        limit = TIME_LIMIT if limit is None else float(limit)
    except (StudyError, program_recipe.ProgramError) as exc:
        return f"No study: {exc}.", True
    except (TypeError, ValueError):
        return "No study: `time_limit_s` is a number of seconds.", True
    materials = getattr(run_.sess, "materials_plan", None) or {}
    material = recipe_runs._canonical_material(materials.get("material") or "")
    began = time.monotonic()
    rows = run(entries, run_.ctx.plan, material, combos, tests, measure=measure,
               time_limit=max(0.0, limit))
    return note + table(names, rows, tests, time.monotonic() - began), False
