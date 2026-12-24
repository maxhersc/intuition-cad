"""The parameter study (`study.py`, TEST_AND_ADJUST.md section 2) with no
kernel: a stand-in builds each variant and answers the tests from its values.
`test_kernel_study` is where the copies are real.

What has to stay true:

* the design as it is has a row of its own, and two names give every pair;
* an item is judged PASS, FAIL or NOT MEASURED; a query is judged only where it
  judges, and otherwise just shows its numbers;
* a variant that did not build, or a test that could not be answered, is said
  and never counted as passing;
* what the time limit or the variant limit left out is listed as not run;
* the recipe the study is given is not changed.
"""
import contextlib
import copy
from types import SimpleNamespace

from _harness import check, report, section

import acceptance as A
import athena_mcp
import kernel_client
import llm
import one_agent
import study as S

CODE = 'P = {"wall": 2, "hole": 5}\nadd_body("Box", Part.makeBox(10, 10, P["wall"]))\n'
ENTRIES = [{"seq": 1, "action": "program", "args": {"code": CODE}}]


def said(fn, *args):
    try:
        fn(*args)
    except S.StudyError as exc:
        return str(exc)
    return ""


# ═════════════════════════════════════════════════════════════════════════════
section("What is varied")

names, combos = S.variants(CODE, {"wall": [1, 2, 3]})
check("the design as it is comes first and is marked, and is not repeated",
      combos == [({"wall": 2}, True), ({"wall": 1}, False), ({"wall": 3}, False)], combos)
names, combos = S.variants(CODE, {"wall": [1, 3], "hole": [4, 6]})
check("two names give every combination, plus the design as it is",
      names == ["wall", "hole"] and len(combos) == 5 and combos[0] == ({"wall": 2, "hole": 5}, True),
      combos)
check("a value written twice is tried once",
      len(S.variants(CODE, {"wall": [3, 3]})[1]) == 2)
check("a name `P` does not state is said, with what it states",
      "states no number 'rib'" in said(S.variants, CODE, {"rib": [1]})
      and "wall = 2" in said(S.variants, CODE, {"rib": [1]}))
check("a table too large to hold is said, before it is made",
      "1,000,000 combinations" in said(S.variants, CODE, {"wall": list(range(1000)), "hole": list(range(1000))}))
for bad in ({}, None, ["wall"]):
    check(f"`vary` written as {bad!r} is said", "`vary`" in said(S.variants, CODE, bad))
for bad in ([], "1,2", [1, "2"], [float("nan")], [True]):
    check(f"values written as {bad!r} are said", "list of numbers" in
          said(S.variants, CODE, {"wall": bad}))

# ═════════════════════════════════════════════════════════════════════════════
section("What is tested")

declared, _, _ = A.merge([], [{"id": "thin", "says": "at least 250 mm3", "kind": "volume",
                              "min_mm3": 250}])
default = S.tests_of(None, declared, held=True)
check("with no tests: the acceptance list, and `held` where `check` adds it",
      [t.id for t in default] == ["held", "thin"] and default[0].held)
check("and without it where `check` would not",
      [t.id for t in S.tests_of([], declared, held=False)] == ["thin"])
given = S.tests_of([{"id": "m", "query": "mass", "read": "total_mass_g"},
                    {"id": "d", "query": "distance", "a": "A", "b": "B"},
                    {"id": "v", "kind": "volume", "min_mm3": 5},
                    {"id": "v", "kind": "volume"}], declared, held=True)
check("a query keeps its arguments, written beside it or in `args`",
      given[1].args == {"a": "A", "b": "B"} and given[0].read == ["total_mass_g"], given[1])
check("an item needs no sentence of its own", given[2].item and not given[2].problem)
check("an item written badly is kept with what is wrong, and ids stay apart",
      given[3].problem and given[3].id != "v", given[3])
check("a test that is neither is said",
      "neither" in said(S.tests_of, [{"id": "x"}], [], False))
check("`tests` that is not a list is said", "list" in said(S.tests_of, {"id": "x"}, [], False))

# ═════════════════════════════════════════════════════════════════════════════
section("Running the variants")

now = {}


def state_for(values):
    return {"bodies": [{"name": "Box", "volume_cm3": values.get("wall", 2) * 0.1}]}


@contextlib.contextmanager
def build(entries, plan, material, values):
    now.clear()
    now.update(values)
    if values.get("wall") == -1:
        yield "program (recipe step 1): the box has no height", {}
    elif values.get("wall") == 13:
        raise llm.PipelineError("the kernel stopped")
    else:
        yield "", state_for(values)


def measure(query, **args):
    wall = now["wall"]
    if query == "mass":
        return {"total_mass_g": wall * 0.8, "complete": True}
    if query == "statics":
        load = wall * args["payload"]["mass_g"] / 1000
        return {"joints": [{"joint": "J", "load_abs": load, "unit": "N*m", "rating": 0.2,
                            "within_rating": load <= 0.2, "complete": True}]}
    raise llm.PipelineError(f"no query {query}")


before = copy.deepcopy(ENTRIES)
names, combos = S.variants(CODE, {"wall": [1, 3, -1, 13]})
tests = S.tests_of([{"id": "big", "kind": "volume", "min_mm3": 150},
                    {"id": "m", "query": "mass"},
                    {"id": "torque", "query": "statics", "payload": {"mass_g": 80}},
                    {"id": "odd", "query": "nonsense"}], [], False)
rows = S.run(ENTRIES, {}, "", combos, tests, measure=measure, build=build)
by = {r.values["wall"]: r for r in rows}
check("each variant ran with its own value",
      round(by[1].volume_mm3) == 100 and round(by[3].volume_mm3) == 300, [r.values for r in rows])
check("an item is judged against its limit",
      by[1].cells[0][0] is False and by[3].cells[0][0] is True, (by[1].cells, by[3].cells))
check("a query that judges nothing shows its numbers",
      by[3].cells[1] == (None, "total 2.4 g"), by[3].cells[1])
check("a statics with a rating is judged",
      by[1].cells[2][0] is True and by[3].cells[2][0] is False, (by[1].cells, by[3].cells))
check("a query that could not be answered says so and judges nothing",
      by[3].cells[3][0] is None and "could not measure" in by[3].cells[3][1])
check("a variant that did not build is its row, with why", "no height" in by[-1].error)
check("a kernel failure on one variant is its row, and the rest still ran",
      "kernel stopped" in by[13].error and all(r.ran for r in rows), by[13])
check("the recipe given is unchanged", ENTRIES == before)
judging, good = S.passing(rows, tests)
check("the items and the queries that judged are the judging tests",
      judging == [0, 2], judging)
check("no variant that failed either, or did not build, is counted as passing",
      [r.values["wall"] for r in good] == [2], [r.values for r in good])
judging, good = S.passing(rows, tests[:2])
check("with the item alone, only the values that built and passed",
      [r.values["wall"] for r in good] == [2, 3], [r.values for r in good])
text = S.table(names, rows, tests[:2], 4.0)
check("the table names the columns and marks the design as it is",
      "wall | volume mm3 | big | m | s" in text and "\n*2 | 200 | PASS" in text, text)
check("it ends with the values that passed and the total time",
      "passed at: wall=2 (as it is); wall=3" in text and "5 variant(s) in 4.0 s." in text, text)
check("it says a variant did not build and that the design is unchanged",
      "-1 | did not build" in text and "design is unchanged" in text, text)
only = S.tests_of([{"id": "m", "query": "mass"}], [], False)
plain = S.run(ENTRIES, {}, "", S.variants(CODE, {"wall": [3]})[1], only,
              measure=measure, build=build)
check("a study of numbers alone judges nothing and says so",
      "No test here judges pass or fail" in S.table(["wall"], plain, only, 1.0))
check("a study with no tests shows what built",
      "No tests" in S.table(["wall"], S.run(ENTRIES, {}, "", combos[:1], [], measure=measure,
                                           build=build), [], 1.0))
ranged = S.tests_of([{"id": "torque", "query": "statics",
                      "payload": {"mass_g": {"range": [50, 90]}}}], [], False)
rows = S.run(ENTRIES, {}, "", S.variants(CODE, {"wall": [1, 3, 5]})[1], ranged,
             measure=measure, build=build)
cells = {r.values["wall"]: r.cells[0] for r in rows}
check("a ranged query holds, depends or fails over its ends",
      cells[1][0] is True and cells[3][0] is None and "DEPENDS" in cells[3][1]
      and cells[5][0] is False, cells)

_, good = S.passing(rows, ranged)
check("a value where a judging test could not decide is not counted as passing",
      [r.values["wall"] for r in good] == [2, 1], [r.values for r in good])

# ── limits ──
clock = [0.0]


@contextlib.contextmanager
def slow(entries, plan, material, values):
    clock[0] += 10
    now.update(values)
    yield "", state_for(values)


names, combos = S.variants(CODE, {"wall": [1, 3, 4, 5, 6]})
rows = S.run(ENTRIES, {}, "", combos, [], measure=measure, build=slow,
             time_limit=25, clock=lambda: clock[0])
check("variants stop at the time limit", [r.ran for r in rows] == [True, True, True, False, False,
                                                                 False], [r.ran for r in rows])
text = S.table(names, rows, [], 30.0)
check("and what was not reached is listed as not run",
      "NOT RUN (3" in text and "wall=4; wall=5; wall=6" in text, text)
rows = S.run(ENTRIES, {}, "", combos, [], measure=measure, build=slow,
             time_limit=0, clock=lambda: clock[0])
check("the design as it is runs even with no time", sum(r.ran for r in rows) == 1)
names, combos = S.variants(CODE, {"wall": list(range(3, 60))})
rows = S.run(ENTRIES, {}, "", combos, [], measure=measure, build=slow,
             time_limit=900, clock=lambda: 0.0)
check("only time ends a study, not a count", len(rows) == 58 and all(r.ran for r in rows))
many = S.tests_of([{"id": f"q{i}", "query": "mass"} for i in range(4)], [], False)
rows = S.run(ENTRIES, {}, "", combos, many, measure=measure, build=build)
text = S.table(names, rows, many, 1.0)
check("a full table of whole cells fits one MCP reply (a longer one goes to build/ "
      "through `athena_mcp._fit`, as any answer does)", len(text) <= 20000, len(text))


@contextlib.contextmanager
def broken(entries, plan, material, values):
    yield "START " + "a very long reason " * 40 + "END", None


rows = S.run(ENTRIES, {}, "", S.variants(CODE, {"wall": [3]})[1], [], measure=measure,
             build=broken)
text = S.table(["wall"], rows, [], 1.0)
check("a cell is WHOLE (FULL_ANSWERS.md §1; it was cut to 220 characters before): "
      "a variant's whole build error", "START " in text and " END |" in text, text)

# ═════════════════════════════════════════════════════════════════════════════
section("The tool on an agent's run")


class File:
    def __init__(self, text):
        self.value = text

    def text(self):
        return (self.value, "") if self.value is not None else (None, "no such file")


def agent(recipe, file=None, items=()):
    return SimpleNamespace(ctx=SimpleNamespace(recipe=recipe, plan={}), file=file,
                           items=list(items), sess=SimpleNamespace(materials_plan=None))


seen = []


@contextlib.contextmanager
def spy(entries, plan, material, values):
    seen.append((copy.deepcopy(entries), values))
    now.update(values)
    yield "", state_for(values)


was, S.built = S.built, spy
try:
    text, bad = S.handle(agent(ENTRIES, items=declared), {"vary": {"wall": [3]}},
                         measure=measure, held=False)
    check("a study with no tests uses the design's acceptance list",
          not bad and "| thin |" in text and "wall=3" in text, text)
    seen.clear()
    changed = CODE.replace('"hole": 5', '"hole": 7')
    text, bad = S.handle(agent(ENTRIES, File(changed)), {"vary": {"wall": [3]}},
                         measure=measure, held=False)
    check("a design file is studied as it is now, and the answer says it changed",
          "changed since its last build" in text and seen[0][0][-1]["args"]["code"] == changed, text)
    check("without changing the run's recipe", ENTRIES == before)
    seen.clear()
    text, bad = S.handle(agent([], File(CODE)), {"vary": {"wall": [3]}}, measure=measure, held=False)
    check("a file never built can be studied", not bad and seen[0][0][0]["action"] == "program",
          text)
    text, bad = S.handle(agent([{"action": "extrude_rectangle", "args": {}}]),
                         {"vary": {"wall": [3]}}, measure=measure, held=False)
    check("a design with no program is told so", bad and "has no program" in text, text)
    text, bad = S.handle(agent(ENTRIES), {"vary": {"rib": [3]}}, measure=measure, held=False)
    check("a bad `vary` answers in words and builds nothing", bad and "states no number" in text)
    text, bad = S.handle(agent(ENTRIES), {"vary": {"wall": [3]}, "time_limit_s": "soon"},
                         measure=measure, held=False)
    check("a bad time limit answers in words", bad and "seconds" in text, text)
finally:
    S.built = was

section("The copies a variant is built on")


class Member:
    """A kernel that answers, gives up on `slow`, or dies and is started again on `dies`."""

    def __init__(self):
        self.proc, self.restarts, self.stopped = None, 0, 0

    def running(self):
        return True

    def request(self, kind, **_):
        if kind == "slow":
            raise kernel_client.KernelTimeout("no answer")
        self.restarts += kind == "dies"
        return {"status": "success"}

    def stop(self):
        self.stopped += 1


members = {}
S.use_pool(SimpleNamespace(home=lambda design: members.setdefault(design, Member())))
try:
    with S.on_copy("a", 2) as first:
        first.holding = "a"
        with S.on_copy("b", 2) as second:
            second.holding = "b"
    with S.on_copy("a", 2) as again:
        check("two at once are two kernels, and each is found again by what it holds",
              len(members) == 2 and again is first, members)
    with S.on_copy("b", 2) as again:
        again.request("dies")
        check("a kernel that died holds nothing that can be trusted", again is second and again.holding is None)
        again.holding = "b"
    try:
        with S.on_copy("a", 2) as again:
            again.request("slow")
    except kernel_client.KernelTimeout:
        pass
    check("one given up at work is ended, and only that one",
          first.member.stopped == 1 and first.holding is None and second.member.stopped == 0)
finally:
    S.use_pool(None)

tool = next(t for t in one_agent.tools() if t["name"] == "study")
check("the agent has the tool, with what it does and does not do",
      all(w in tool["description"] for w in ("`vary`", "not changed", "NOT MEASURED",
                                             "searches for nothing")))
mcp = {t["name"]: t for t in athena_mcp.mcp_tools()}
check("the MCP server lists it as read-only and takes a design",
      mcp["study"]["annotations"] == {"readOnlyHint": True}
      and "design" in mcp["study"]["inputSchema"]["properties"])
check("the server's instructions name it and still fit",
      "`study`" in athena_mcp.instructions() and len(athena_mcp.instructions()) <= athena_mcp.MCP_LIMIT,
      len(athena_mcp.instructions()))

raise SystemExit(report(min_checks=50))
