"""A test over a range instead of one number (`ranges.py`,
TEST_AND_ADJUST.md section 3), with no kernel: a fake `measure` answers from
the arguments it is given, and what is checked is what the HARNESS decides.

The decisions that matter:

* Every combination of the ends is run, and nothing between them.
* PASS only when every end passes, FAIL only when every end fails; anything
  else is NOT MEASURED and names the ends.
* A `guess` never voids the verdict, ranged or not (SOURCES_INFORM.md): every
  source is left as the caller wrote it, the ends are judged on their numbers,
  and the verdict names the caller's own estimate.
* An end the kernel refused proves nothing: it is not counted as a failure.
* A range that is not `{"range": [low, high]}` is said so, never guessed at.
"""
import copy

from _harness import check, report, section

import acceptance as A
import llm
import one_agent
import ranges as R


def rejected(value):
    try:
        R.checked(value)
    except ValueError as exc:
        return str(exc)
    return ""


# ═════════════════════════════════════════════════════════════════════════════
section("Finding ranges and their ends")

beam = {"E_gpa": {"range": [1.6, 2.4]}, "load_n": {"range": [5, 10]},
        "source": "guess: no sheet read", "section": {"rect": [10, 2]}}
found = R.find(beam)
check("both ranges are found with their paths and ends",
      [(p, lo, hi) for p, lo, hi in found]
      == [(("E_gpa",), 1.6, 2.4), (("load_n",), 5, 10)], found)
check("a range deeper in the arguments is found",
      R.find({"masses": {"Servo": {"mass_g": {"range": [8, 10]}}}})[0][0]
      == ("masses", "Servo", "mass_g"))
check("two ranges give every combination of ends",
      len(R.ends(found)) == 4 and {tuple(e.values()) for e in R.ends(found)}
      == {(1.6, 5), (1.6, 10), (2.4, 5), (2.4, 10)})
check("a range with equal ends is one end",
      len(R.ends(R.find({"load_n": {"range": [5, 5]}}))) == 1)
check("`has` sees a range inside a list, and none where there is none",
      R.has({"loads": [{"force_n": [0, 0, {"range": [-2, -1]}]}]})
      and not R.has({"loads": [{"force_n": [0, 0, -1]}]}))
for bad in ({"x": {"range": [2, 1]}}, {"x": {"range": [1]}},
            {"x": {"range": [1, "two"]}}, {"x": {"range": [1, float("inf")]}},
            {"x": {"range": [1, True]}}):
    check(f"a malformed range is said so: {bad['x']['range']}",
          "low <= high" in rejected(bad), rejected(bad))
check("a range carries nothing else (its source goes beside it)",
      "nothing" in rejected({"x": {"range": [1, 2], "source": "guess"}}))
check("more than four ranges at once is said so",
      "at most 4" in rejected({k: {"range": [1, 2]} for k in "abcde"}))

# ═════════════════════════════════════════════════════════════════════════════
section("One end: the number is put in, and every source is left as the caller wrote it")

end = R.ends(found)[0]
got = R.at(beam, end)
check("the numbers of that end are put in",
      got["E_gpa"] == 1.6 and got["load_n"] == 5, got)
check("a guess speaking for the ranged modulus is left as written (nothing to re-word)",
      got["source"] == "guess: no sheet read", got["source"])
check("the caller's arguments are not changed",
      beam["E_gpa"] == {"range": [1.6, 2.4]} and beam["source"] == "guess: no sheet read")
mixed = dict(beam, yield_mpa=30)
check("a guess that also covers a yield given as one value is left as written too",
      R.at(mixed, end)["source"] == "guess: no sheet read")
check("and the answer's words give the range with its source, and no 'stays a guess'",
      "E_gpa 1.6..2.4 [guess: no sheet read]" in R.words(mixed) and "stays a guess" not in R.words(mixed),
      R.words(mixed))
both = dict(mixed, yield_mpa={"range": [25, 35]})
check("with both ranged, the source is still as written",
      R.at(both, R.ends(R.find(both))[0])["source"] == "guess: no sheet read")
own = {"E_gpa": {"range": [1, 2]}, "E_source": "guess", "poisson": 0.35,
       "poisson_source": "guess", "source": "guess"}
put = R.at(own, R.ends(R.find(own))[0])
check("a number's own source field is left as written",
      put["E_source"] == "guess" and put["poisson_source"] == "guess"
      and put["source"] == "guess" and put["E_gpa"] == 1, put)
solve = {"E_gpa": {"range": [70, 200]}, "poisson": 0.3, "yield_mpa": 100,
         "source": "guess: some metal"}
put = R.at(solve, R.ends(R.find(solve))[0])
check("a finite-element query: no source field is added for the ranged modulus",
      "E_source" not in put and put["source"] == "guess: some metal", put)
check("and nothing says the modulus stays a guess", "stays a guess" not in R.words(solve),
      R.words(solve))
sheet = {"E_gpa": {"range": [1, 2]}, "source": "datasheet: p.2"}
check("a source that is not a guess is left as the caller wrote it",
      R.at(sheet, R.ends(R.find(sheet))[0])["source"] == "datasheet: p.2")
load = {"payload": {"mass_g": {"range": [40, 60]}, "source": "guess: a cup"}}
check("a payload's mass guess is left as written when its mass is the range",
      R.at(load, R.ends(R.find(load))[0])["payload"]["source"] == "guess: a cup")

# ═════════════════════════════════════════════════════════════════════════════
section("What the ends say together")

word, text = R.combine([("E=1", True, "1 mm"), ("E=2", True, "0.5 mm")])
check("every end passing holds", word == "holds" and text.startswith("HOLDS AT BOTH ENDS"), text)
word, text = R.combine([("E=1", False, "9 mm"), ("E=2", False, "8 mm")])
check("every end failing fails", word == "fails" and text.startswith("FAILS AT BOTH ENDS"), text)
word, text = R.combine([("E=1", False, "3 mm"), ("E=2", True, "1 mm")])
check("a split depends on the value and names both sides",
      word == "depends" and "passes at E=2: 1 mm" in text and "Fails at E=1: 3 mm" in text, text)
word, text = R.combine([("E=1", None, "no"), ("E=2", True, "1 mm")])
check("an end not judged is never a pass",
      word == "unjudged" and "not judged at E=1" in text and "Passes at E=2" in text, text)
check("four ends are counted as four",
      R.combine([(str(i), True, "") for i in range(4)])[1].startswith("HOLDS AT ALL 4 ENDS"))

# ═════════════════════════════════════════════════════════════════════════════
section("An acceptance item over ranges")


class Beam:
    """`measure beam`: deflection = load / E, guessed when the source says so."""

    def __init__(self, refuse_at=None):
        self.calls, self.refuse_at = [], refuse_at

    def __call__(self, query, **args):
        self.calls.append(args)
        if self.refuse_at == args["E_gpa"]:
            raise RuntimeError("no such section")
        d = args["load_n"] / args["E_gpa"]
        return {"deflection_mm": d, "max_bending_stress_mpa": 1.0, "reliable": True,
                "guessed": args["source"].startswith("guess"), "source": args["source"],
                "summary": f"deflection {d:g} mm"}


def declare(limit=None, **over):
    raw = {"id": "sag", "says": "it sags little", "kind": "structure",
           "case": "cantilever_tip", "section": {"rect": [10, 2]}, "length_mm": 40,
           "load_n": 6, "E_gpa": {"range": [1, 3]}, "source": "guess: no sheet",
           "max_deflection_mm": limit or 8}
    raw.update(over)
    return raw


def run(raw, kernel, state=None):
    items, _, notes = A.merge([], [raw])
    return A.evaluate(items, state or {"bodies": []}, measure=kernel)[0], notes


kernel = Beam()
got, notes = run(declare(), kernel)
check("an item whose limit the whole range meets is PASSED", got.status == A.PASS
      and "HOLDS AT BOTH ENDS" in got.measured, (got.status, got.measured))
check("exactly the two ends were run",
      sorted(c["E_gpa"] for c in kernel.calls) == [1, 3], kernel.calls)
check("the answer repeats the range, the caller's source and that only the ends ran",
      "E_gpa 1..3 [guess: no sheet]" in got.measured
      and "Only the ends were run" in got.measured, got.measured)
got, _ = run(declare(limit=1), Beam())
check("an item no end meets is FAILED", got.status == A.FAIL
      and "FAILS AT BOTH ENDS" in got.measured, (got.status, got.measured))
got, _ = run(declare(limit=3), Beam())
check("an item that holds at one end only is NOT MEASURED",
      got.status == A.UNMEASURED and "DEPENDS ON THE VALUE" in got.measured, got.measured)
check("and it names the value it passes at and the one it fails at",
      "passes at E_gpa=3" in got.measured and "Fails at E_gpa=1" in got.measured, got.measured)
got, _ = run(declare(E_gpa=2), Beam())
check("the same guess on one value is judged on its number (PASS), the estimate named",
      got.status == A.PASS and "ENDS" not in got.measured and "own estimate" in got.measured,
      got.measured)
got, _ = run(declare(yield_mpa=30), Beam())
check("a guess that also covers a single value is judged at every end (PASS at both)",
      got.status == A.PASS and "HOLDS AT BOTH ENDS" in got.measured
      and "stays a guess" not in got.measured, got.measured)
got, _ = run(declare(), Beam(refuse_at=1))
check("an end the kernel refused is not judged, never failed",
      got.status == A.UNMEASURED and "NOT JUDGED AT EVERY END" in got.measured, got.measured)
got, _ = run(declare(max_deflection_mm={"range": [1, 7]}, E_gpa=2, source="brief: PLA"), Beam())
check("a limit may be the range",
      got.status == A.UNMEASURED and "passes at max_deflection_mm=7" in got.measured, got.measured)
got, _ = run(declare(load_n={"range": [1, 2]}), Beam())
check("two ranges run four ends", got.status == A.PASS and "ALL 4 ENDS" in got.measured,
      got.measured)

state = {"bodies": [{"name": "Bar", "volume_cm3": 5.0}]}
got, _ = run({"id": "v", "says": "enough material", "kind": "volume",
              "min_mm3": {"range": [4000, 6000]}}, None, state)
check("a kind read from the state takes a range too",
      got.status == A.UNMEASURED and "DEPENDS" in got.measured, (got.status, got.measured))
got, _ = run(declare(), None)
check("with no measure, a ranged machine item waits for `check`", got.status == A.UNCHECKED)

got, notes = run(declare(E_gpa={"range": [3, 1]}), Beam())
check("a malformed range is kept as NOT MEASURED and said",
      got.status == A.UNMEASURED and "low <= high" in got.measured, (got.measured, notes))
got, notes = run({"id": "w", "says": "thick", "kind": "wall",
                  "min_mm": {"range": [-1, 2]}}, Beam())
check("a range with an end the item cannot take says which end",
      got.status == A.UNMEASURED and "(with min_mm=-1)" in got.measured, got.measured)
got, notes = run({"id": "h", "says": "held", "kind": "held", "move_mm": {"range": [1, 2]}},
                 Beam())
check("a `held` item takes no range", "takes no range" in got.measured, got.measured)
items, _, _ = A.merge([], [declare()])
again, _, notes = A.merge(items, [declare(E_gpa={"range": [1, 4]})])
check("a range whose far end alone changed is reported as a revision",
      again[0].get("revised") == 1 and "1..3" in again[0]["was"], again[0].get("was"))
same, _, _ = A.merge(items, [copy.deepcopy(declare())])
check("the same declaration again is not a revision", not same[0].get("revised"))
check("the item's description shows the range",
      "over ranges: E_gpa 1..3" in A.describe(items[0]), A.describe(items[0]))
item, problems = A.normalise_item({
    "id": "t", "says": "the joint holds", "kind": "joint_torque", "joint": "shoulder",
    "max_load": {"range": [0.1, 0.2]}, "limit_source": "guess: servo class"})
check("a ranged limit keeps the caller's own limit source on the item",
      item and item["limit_source"] == "guess: servo class", (item, problems))


class Statics:
    def __call__(self, query, **args):
        return {"joints": [{"joint": "shoulder", "load_abs": 0.15, "unit": "N*m",
                            "complete": True, "missing": [], "guessed": False}]}


got = A.evaluate([item], {"bodies": []}, measure=Statics())[0]
check("and the guess on a ranged limit does not void the verdict (it depends on the value)",
      got.status == A.UNMEASURED and "passes at max_load=0.2" in got.measured, got.measured)

# ═════════════════════════════════════════════════════════════════════════════
section("Headline numbers of a query's answer")

check("a mass says its total and that it is incomplete",
      R.headline("mass", {"total_mass_g": 12.5, "complete": False})
      == "total 12.5 g [INCOMPLETE]")
rows = {"joints": [{"joint": "shoulder", "load_abs": 0.12, "unit": "N*m", "ratio": 0.8,
                    "rating": 0.15, "within_rating": True, "complete": True}]}
check("statics says each joint's load and share of its rating",
      R.headline("statics", rows) == "shoulder 0.12 N*m (80% of rating)",
      R.headline("statics", rows))
check("a sweep that collides says how many times",
      R.headline("sweep", {"ok": False, "sequences": [{"collisions": [1, 2]}]})
      == "COLLIDES, 2 collision(s)")
check("an answer that was not measured is never a number",
      R.headline("stress", {"measured": False, "summary": "no solver"})
      .startswith("NOT MEASURED: no solver"))
check("and says NOT MEASURED once",
      R.headline("stress", {"measured": False, "summary": "NOT MEASURED: a guess"})
      == "NOT MEASURED: a guess")
check("`read` picks the numbers by path, and says a path that is not there",
      R.headline("mass", {"total_mass_g": 3, "bodies": [{"mass_g": 1.5}]},
                 ["bodies.0.mass_g", "nope"]) == "bodies.0.mass_g 1.5, nope: not in the answer")
check("a guessed beam is marked as the caller's own estimate",
      "the caller's own estimate" in R.headline("beam", {"deflection_mm": 1, "guessed": True}))
check("statics judges only where a rating was given",
      R.verdict_of("statics", rows) is True
      and R.verdict_of("statics", {"joints": [{"joint": "a"}]}) is None
      and R.verdict_of("statics", {"joints": [{"rating": 1, "within_rating": False}]}) is False
      and R.verdict_of("statics", {"joints": [{"rating": 1, "within_rating": None}]}) is None)
check("an incomplete balance judges nothing",
      R.verdict_of("balance", {"over_support": True, "complete": False}) is None
      and R.verdict_of("balance", {"over_support": False, "complete": True}) is False)
check("a sweep cut short judges nothing; a mass never judges",
      R.verdict_of("sweep", {"ok": None}) is None
      and R.verdict_of("mass", {"total_mass_g": 1}) is None)
long_rows = [("a_rather_long_name=1.5, another_long_name=2.5, third=3, fourth=4",
              i % 2 == 0, "shoulder 0.12 N*m (80% of rating), elbow 0.05 N*m " * 4)
             for i in range(16)]
text = R.report("statics", long_rows[:4], ["w" * 900],
                {"payload": {"mass_g": {"range": [1, 2]}, "source": "guess"}}, 1700)
check("an answer over four ends is held under the limit, warnings included",
      len(text) <= 1700 and "Warnings:" in text and "DEPENDS ON THE VALUE" in text,
      (len(text), text[:200]))
short = [(f"load_n={i}", i < 8, "shoulder 0.12 N*m") for i in range(16)]
text = R.report("statics", short, [], {"load_n": {"range": [1, 2]}}, 1700)
check("past four ends the conclusion counts them and each row is marked",
      "8 pass, 8 fail" in text and "[passes]" in text and "[fails]" in text, text)

# ═════════════════════════════════════════════════════════════════════════════
section("`simulate` with ranges")

asked = []


def measure(query, design=None, **args):
    asked.append((query, args))
    mass = args["payload"]["mass_g"]
    if mass == 999:
        raise llm.PipelineError("the kernel refused")
    return {"joints": [{"joint": "shoulder", "load_abs": mass / 1000, "unit": "N*m",
                        "ratio": mass / 100, "rating": 0.1,
                        "within_rating": mass <= 100, "complete": True}],
            "warnings": ["static only"], "summary": "loads"}


was, llm.measure = llm.measure, measure
try:
    me = object.__new__(one_agent._Run)

    def simulate(mass):
        return me.simulate({"query": "statics", "args": {
            "payload": {"mass_g": mass, "source": "guess: a cup", "at": [0, 0, 0]}}})

    text, bad = simulate({"range": [50, 80]})
    check("the query runs once at each end with that number",
          [a["payload"]["mass_g"] for _, a in asked] == [50, 80] and not bad, asked)
    check("the answer holds at both ends and says what passing means",
          "HOLDS AT BOTH ENDS" in text and "within its rating" in text
          and "payload.mass_g=80: shoulder 0.08 N*m (80% of rating)" in text, text)
    check("with the range, its source, the warnings and that only the ends ran",
          "payload.mass_g 50..80 [guess: a cup]" in text and "static only" in text
          and "Only the ends were run" in text, text)
    long_warn = "W-START " + "a long warning " * 40 + "W-END"
    rows = [("a=1", True, "H-START " + "number " * 60 + "H-END"), ("a=2", False, "short")]
    whole = R.report("statics", rows, [long_warn], {"a": {"range": [1, 2]}})
    check("a ranged report is WHOLE from its handler: every headline and warning "
          "(FULL_ANSWERS.md §1)", "H-END" in whole and "W-END" in whole, whole)
    check("  ...and a caller with a limit still gets it inside the limit",
          len(R.report("statics", rows, [long_warn], {"a": {"range": [1, 2]}}, 600)) <= 600
          and len(whole) > 600)
    text, _ = simulate({"range": [50, 200]})
    check("a rating only one end meets depends on the value",
          "DEPENDS ON THE VALUE: passes at payload.mass_g=50" in text
          and "Fails at payload.mass_g=200" in text, text)
    text, _ = simulate({"range": [50, 999]})
    check("an end the kernel refused is said and not judged",
          "could not simulate" in text and "NOT JUDGED AT EVERY END" in text, text)
    asked.clear()
    text, bad = simulate({"range": [80, 50]})
    check("a malformed range runs nothing and says why",
          bad and "low <= high" in text and not asked, text)
finally:
    llm.measure = was

tools = {t["name"]: t["description"] for t in one_agent.tools()}
check("the agent is told ranges exist, on `simulate` and `accept`",
      '{"range": [low, high]}' in tools["simulate"]
      and '{"range": [low, high]}' in tools["accept"])

raise SystemExit(report(min_checks=65))
