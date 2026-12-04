# Test and adjust: iterating on a design from what the tests say

Status (2026-12-04): the two pieces in sections 2 and 3 are built; what is not
verified is in section 6.

## 0. The question and the short answer

An engineer with a prototype does not first need every limit to be certain.
They try it: change the wall, test again, keep what worked. And where a number
is unknown they ask whether the answer even depends on it.

Two things are missing, and this note adds them: **trying several values at
once and seeing the results side by side**, and **testing over a range** when a
number is not known.

Nothing here looks a value up, chooses a design, or refuses anything. A first
direction, a stored library of sourced materials, ratings and fits, was
started and **not pursued** (owner, 2026-12-04); it is only in this branch's
history (commits c4629a4, 61ea607 and 4b59152, removed by 8771901).

## 1. What exists

| step | what exists |
|---|---|
| design | a program with its numbers in `P`; `program_edit`; `rewind` changes a number with no model |
| say what it must do | `accept` items with limits, re-measured by `check` and `done` |
| test | `simulate` (sweep, mass, balance, statics, reach, beam, buckle, stress), `measure`, `held`, `render` |
| copy | `kernel_pool`: more kernel processes, each its own |

## 2. `study`: values against results

```
study {vary: {"wall": [1.5, 2, 3]},
       tests: [{id: "sag", kind: "structure", ...},
               {id: "m", query: "mass"}]}
```

- `vary`: one or two numbers the design's `P` states, each with the values to
  try. Two give every combination. The design as it is gets a row of its own.
- `tests`: an item with a `kind` is an acceptance item, judged PASS, FAIL or
  NOT MEASURED. An item with a `query` is a `measure` or `simulate` query with
  its arguments; the table shows its headline numbers, or the ones named in
  `read` (dotted paths into the answer). With no `tests`, the design's own
  acceptance list, with `held` where `check` would add it.
- Each variant is the design's recipe replayed, with that value in `P`, in a
  **kernel process of its own**. The design, its file and its history are not
  touched. No model is called.
- The answer is one table: each value, whether it built (and why not), volume,
  one column a test, the seconds it took; then the values at which every judged
  test passed, if any, and the total time. A variant not reached inside
  `time_limit_s` is listed as not run.

It is not a search or an optimiser: it runs what it is asked and says what it
measured. Changing the design to a value is the next edit.

## 3. A range instead of a number

Anywhere a test takes a number (a modulus, a yield, a load, a mass, a limit),
the caller may give `{"range": [low, high]}`, with its source tag where that
number's source always goes:

```
E_gpa: {range: [1.6, 2.4]}, E_source: "guess: no sheet read"
```

- The test runs at **both ends** of each range (every combination, at most four
  ranges at once).
- The verdict of an acceptance item is one of:
  `HOLDS AT BOTH ENDS` (PASS), `FAILS AT BOTH ENDS` (FAIL), or
  `DEPENDS ON THE VALUE: passes at ..., fails at ...` (NOT MEASURED).
  If any end could not be judged, the item is NOT MEASURED and says which.
- A `simulate` query with ranges answers its headline numbers at each end.
- A `guess` source on a ranged number does not by itself void the verdict:
  the doubt is what the range states. A guess covering a number given as one
  value still voids it, as before (a finite-element query reads a source per
  number, so there only the ranged number's is re-worded). The answer repeats the ranges and their
  sources, so a PASS reads as "for every end of what was assumed", never as
  evidence that the range is right.
- Only the ends are run. A result that is not monotonic in a number can differ
  between them; the answer says the ends are what was run.

## 4. Where the two live

`ranges.py` (pure: finding ranges, the ends, the combined verdict, headline
numbers) and `study.py` (variants and the table). `study` is a tool of the one
agent, so the app and any MCP client have it; ranges work in `accept` items,
`simulate` and `study` tests.

## 5. Not built

- Parameters of typed-action designs; more than two parameters; variants run in
  parallel; a plot; searching for the value where a verdict flips; ranges in
  `power` or `electrical`; ranges on a `held` item or a `measure` call outside a
  study; any automatic change to the design; `study` in a research arm.

## 6. Not verified

- No live model has been given either tool: nothing says an agent will use them,
  or use them well. No design has been iterated this way end to end.
- The Mac app has not been seen running a study.
- A study of an assembly has been run only on two placed cubes; none with
  library parts the program computes.
- A study of a large design: variants run one after another, each a whole replay,
  and the only timings are for a one-body bar. Cancelling a long study from an
  MCP client has not been tried.
- A study of a design built from typed actions that was changed by hand after its
  program (a program plus later entries) has not been run.
- A range over a finite-element solve has been run only on a small bar; each end
  is a whole solve.
- Only the ends of a range are run. A result that is not monotonic in the number
  can be worse between them.

## 7. Draft entry for `CLAUDE.md` (Layout), not yet added

> - `study.py` / `ranges.py` — TEST_AND_ADJUST.md (2026-12-04): testing a design
>   and adjusting it from the results, instead of comparing it with stored limits
>   (a sourced-data library was started and not pursued). `study` (a tool of the
>   one agent and of MCP, read-only, no model) rebuilds a program design with one
>   or two numbers of `P` set to the values asked, each variant in a kernel
>   process of its own (`study.pool`), and runs acceptance items or `measure` /
>   `simulate` queries on it; the answer is one table (value, volume, each test,
>   seconds) and the values at which every judging test passed. At most 40
>   variants; what `time_limit_s` (300, at most 900) leaves out is listed as not
>   run. Any number in an acceptance item, a `simulate` query or a study test may
>   be `{"range": [low, high]}`: the test runs at every combination of the ends
>   (at most four ranges); an item passes only if all pass, fails only if all
>   fail, else NOT MEASURED naming the ends; a `guess` that speaks only for
>   ranged numbers does not void the verdict. Not verified: any live use by a
>   model, the Mac app, a study of a large design or a long one cancelled; an
>   assembly and a ranged finite-element solve only on small test shapes.
>   `tests/test_study.py`, `test_ranges.py`,
>   `test_kernel_study.py`.
