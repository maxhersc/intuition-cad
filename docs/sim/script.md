# Analysis scripts: the project's own Python over any query

The tool `run_code({file, args, design, time_limit_s, seed, python, copies})`: the agent writes a Python file in the project that calls any simulation or measurement and passes results between them, for what no query does: its own couplings, searches, corrections, models with memory.

The same tool runs one `simulate` query that uses the project's own Python: `run_code({query: "motion", args: {controller: ...}})`, or `coupled` with `code` or a controller. `simulate`, `study` and every other tool marked read-only refuse those and name `run_code` (`llm.read_only_call`), because such a file can change anything on the computer. `check`, `accept` and `build` are not marked read-only and still measure items that have them.

```python
# scripts/thinnest.py
def sag(t):
    got = variant({"t": t}).query("beam", case="cantilever_tip", load_n=args["load_n"],
                                  section={"body": "Bar", "axis": "x", "load_along": "z"},
                                  E_gpa=200, source="brief: steel")
    return got["deflection_mm"]

low, high = 1.0, 6.0
for i in range(16):
    mid = (low + high) / 2
    low, high = (mid, high) if sag(mid) > 1.0 else (low, mid)
    log("bracket", [low, high])
result = high
```

```json
{"design": "parts/bar.py", "file": "scripts/thinnest.py", "args": {"load_n": 10}}
```

## What it may do

**Everything the person's own Python can.** It is not fenced: it can read, write and delete files, use the network and start programs. That is why it is a tool of its own and is not marked read-only as `simulate` is (settled by the owner, 2026-12-24): a client that lets read-only tools through without asking asks before this one. The tool's description says to read a file one did not write before running it.

Controllers (`controllers/*.py`) and `coupled`'s `code` links run the project's own Python in the same way, inside `simulate`, and its description says so.

## In the script's scope

| Name | What |
|---|---|
| `query(name, **args)` | the whole answer of a `measure` or `simulate` query, as data, asked as a call would ask it (project settings and all). `measured` is always there; NOT MEASURED comes back as `measured: false` with why, and the script goes on |
| `variant({P name: value}).query(...)` | the same on a copy of the design rebuilt with those numbers in the study's kernel; the design and its file are untouched. A value the program cannot build is NOT MEASURED with `built: false`; a name `P` does not state raises. `variant()` is the design as it is, on a copy |
| `log(name, value)` | kept by the server the moment it is said, in the answer and in the project's `build/run_code/<script>-<time>.jsonl` (`log_file`), so a stop, an error or a cancelled call does not lose it |
| `args`, `seed` | what the call passed |
| `time_left()` | seconds before the time limit |
| `result` | set it; it is the answer's `result`. Set as the script goes, it is kept as it stood at a stop or an error |

A field an answer does not have raises a KeyError that lists the ones it has.

The file runs top to bottom in a process of its own (`script_host.py`), with the file's folder as its working directory and on its import path, and `random` (and numpy) seeded with `seed`.

**Its Python** is the CAD kernel's own (3.11, with numpy, scipy and matplotlib), or the server's where that has no scipy. `python` names another: `"server"` (it has MuJoCo, and no scipy), or a program of the project such as `.venv/bin/python`. `AI_CAD_DYN_PYTHON` names one for every run. No dependency is added and no model is called.

**Side by side.** Any thread of the script may ask, and questions asked at once are answered at once: each variant on a kernel of its own (about 170 MB before it opens anything), up to `copies` of them (half the cores, at most 4, unless the call says). `ThreadPoolExecutor(3).map(...)` is all it takes. Two questions about one variant in a row build it once; going back to an earlier variant builds it again unless a kernel still holds it.

## The answer

`status` `DONE` | `STOPPED` | `ERROR`, `result`, `log`, `calls` (the last 20, each with its values, seconds, summary) and `queries` (all of them, counted), `printed` (the end of what it printed), and `error {error, line, code, traceback}`. `measured` is true only for `DONE`.

What the queries said about their own answers is carried up whatever the script did with the numbers, each tagged with its call: `estimates`, `warnings`, `doubts` (cut short, coarse step, not settled, not converged) and `not_measured`. What many calls said with other figures in it is given once, with how many. **Nothing checks the script's own arithmetic**, and the answer says so.

## Time, and stopping

`time_limit_s` is 300 by default, with no most. The call reports progress and can be cancelled, as `study` does. The script leads a process group of its own, so at the limit, at a cancel or when the server ends, it is stopped with everything it started (a program that leaves the group on purpose is not). What was logged, the calls that finished and `result` as it stood are kept. A question on a variant that is given up (a stop, a cancel, a build that takes too long) ends the kernel it was on, so the next one does not wait for it; one on the design itself is left to finish.

`study` stays the short way for numbers in a table.

## Searching

There is no optimizer among the queries, because a script with scipy needs none (decided 2026-12-24 on the figures below). Examples to read and change, in [scripts/](scripts/):

| Script | Question | How |
|---|---|---|
| [`lightest.py`](scripts/lightest.py) | one goal under limits | a few points spread over the range, then scipy's COBYQA from the best two |
| [`tradeoffs.py`](scripts/tradeoffs.py) | several goals: the set of best trade-offs | differential evolution on the front itself, thinly covered parts first |
| [`cheap_then_costly.py`](scripts/cheap_then_costly.py) | a cheap check on many, a costly one on the leaders | each costly answer corrects the cheap one near it, until nothing lighter is left in doubt |
| [`few_fine.py`](scripts/few_fine.py) | a whole table at near the fine answer's accuracy | every design roughly, a few finely (below) |

What each says is the best it FOUND, with how much of each limit it uses.

What was learned writing them:

- **Answers are rounded** (a mass to 0.01 g, a drag coefficient to five figures), so a slope taken over scipy's default step of 1e-8 is zero or noise. Use a method without slopes, or a step of a thousandth or more.
- **A mesh is noise too.** Peak stress times thickness, constant for a plate with a hole, moved by 0.2 % between plates 0.05 mm apart on 4 mm cells and 1 % on 2.5 mm cells. The cell size itself moved it by 13 %: the best design under a stress limit is the best for that mesh until `converge` is asked.
- **Some designs will not build.** Start from a point that did, and count one that did not as past the limits; an infinite value or NaN stops the search from finding its way back.
- **`cooling`'s `vary`** answers a grid of thousands of sizes in one call, which is quicker to write than a search.

### Measured (`tests/test_kernel_script_search.py`, and by hand on 2026-12-24)

| Search | Known answer | Found |
|---|---|---|
| Lightest cantilever, stress governs | 124.611 g, closed form | 124.657 g, 60 designs, 4 s |
| the same, deflection governs | 157.000 g | 157.003 g, 58 designs |
| the same, with everything taller than 28 mm refusing to build | 124.611 g | 124.757 g, 65 designs |
| Heat sink, mass against temperature | a `vary` grid of 3,990 sizes | 1.0009 of the area the grid's trade-offs cover, with 1,320 sizes |
| Plate with a hole under a stress limit | all 28 designs solved | the same design, 5 of 28 solved |
| Twist of a rectangular wing of aspect ratio 8, least induced drag | CL²/(π AR), an elliptic load | 3.3 % above it untwisted, 0.6 % twisted, 46 solves |
| Rosenbrock's function in 2 and 4 numbers, three seeds | 1 | 1.0000 and at worst 1.0051 |
| Hock and Schittkowski's problem 76, three seeds | −4.681818 (scipy's SLSQP) | −4.68182 |
| A coil spring of three sizes under four limits, three seeds | 0.0126652 (10,857 evaluations of differential evolution) | 0.01272 to 0.01274, 110 to 160 evaluations |
| ZDT1 and ZDT2 in 6 numbers | their fronts | 0.0016 and 0.0011 from the front on average |

Time: 28 finite-element solves took 64.5 s one at a time and 29.0 s with three threads, with the same answers. A simple part is rebuilt in hundredths of a second; the example gearbox took 3 to 14 s a variant with other work on the computer.

**Not verified:** no search was run on airflow or on more than six numbers; nothing found was built or tested.

## Few fine runs: rough answers corrected by good ones

[`few_fine.py`](scripts/few_fine.py) solves every design of a table roughly and some finely, and corrects the rough answers by what the fine ones show of their error. It tries nine forms (the difference, the ratio, or the fine answers alone; each a constant, a plane or a thin-plate spline) and takes the one that predicts a left-out fine run best. The miss it says is each fine run predicted from the others, the form chosen again without it. `plan: true` says the expected time first, `keep` picks the answers up after a stop (with what was unsettled about them), `check: true` solves the rest to measure the real miss. Its table goes into a `coupled` run through [`table_link.py`](scripts/table_link.py), a code link.

No part of the product was added for it: the script tool, `variant`, a file of the script's own and a `coupled` code link were enough.

**It only works where the rough answer's error changes smoothly with the inputs.** On box cells that means body faces on cell boundaries at every design and both cell sizes: a face that lands mid-cell is snapped, and the error jumps from one design to the next.

Drag of a block in a stream, 2-D, built-in box solver, on an Apple-silicon Mac, 2026-12-24 (shares of the fine answer; "typical" is the median):

| Table | Fine runs | Miss said, typical / worst | Real miss, typical / worst | Rough alone | Fine alone, no rough |
|---|---|---|---|---|---|
| 5 x 4, 5 mm cells by 2.5 mm, faces on cells | 9 of 20 | 0.10 / 0.95 % | 0.08 / 0.67 % | 4.7 / 5.4 % | 1.4 / 2.8 % |
| 5 x 5, 5 mm by 1.7 mm, faces between cells | 14 of 25 | 3.6 / 19.7 % | 3.5 / 14.6 % | 9.1 / 20.6 % | the correction chose this |

The time saved there is small (first table: 17 s rough and 9 fine runs of about 3 s, against 60 s for all 20 finely). It is worth its cost when a fine answer is many times dearer than a rough one.

Made-up functions, 12 random ones of each kind, 2 inputs (10 fine of 36) and 3 (14 of 64), medians over the 12, worst miss over the designs:

| The rough answer's error | Said, 2 / 3 inputs | Real, 2 / 3 inputs | Real more than twice the said |
|---|---|---|---|
| smooth | 3.3 / 4.0 % | 1.9 / 4.0 % | 3 of 24 |
| a step partway along one input | 8.4 / 9.3 % | 10.8 / 12.3 % | 4 of 24 |
| a bump in one place | 5.4 / 3.6 % | 14.3 / 5.3 % | **15 of 24** |
| 5 % noise | 8.8 / 18.7 % | 14.4 / 14.8 % | 6 of 24 |
| unrelated to the truth | 62 / 73 % | 58 / 90 % | 2 of 24 |

**The said miss is a guide, not a bound.** What no fine run falls near is seen by neither: the worst bump was missed by 31 % of the range. `forms_apart`, how far the forms that do nearly as well differ on the designs not solved finely, catches more of the noisy cases and no more of the bumps. The correction aims at the fine answer, whose own error (the fine mesh, the model) it cannot see. A run of the real fitted airflow engine as the fine answer was not tried.

## Measured (`tests/test_kernel_analysis_script.py`)

| Check | Result |
|---|---|
| The script's own Euler of `dx/dt = -x/2`, 200 steps, against `coupled` | the same to the 6 figures `coupled` keeps |
| Bisection on `P["t"]` for 1 mm of cantilever deflection, 16 copies | 2.71448 mm against 20^(1/3) = 2.71442 (the bracket's width) |
| A variant of an assembly | built and measured, the assembly untouched |

**Not verified:** no live agent has been watched writing one.
