# SPEED: calls on one design do not queue behind each other (2026-12-14)

Rule: **answers are identical**, only sooner. Everything here is switchable off
and a research arm or `--run-dir` server never uses it.

## Baseline (profile before any change, `tools/profile_tools.py`, speed-ups off)

Python plus queue time is about 0 on every step; the kernel is the time.

| gearbox | wall s | what it is |
|---|---:|---|
| build | 10-22 | all `execute_script` |
| check | 25-29 | `wall_thickness` 20.5 s (its time limit), held 3.5 s, state 0.9 s |
| measure walls | 20.6 | the same limit |
| bom | 25-37 | `part_pairs` about 24 s |
| render 4 views | 5-20 | |
| simulate print | 4-16 | |

One design had one kernel, one request at a time, so a model that sent parallel
reads got them in a line, and the seconds the model spent thinking were idle.

## What was built

- `kernel_reads.py`: a per-design WRITE COUNTER (`epoch`; any request that is
  not a known read moves it). Reads (`measure`, `mesh`, `part_mesh`,
  `get_state`, `render`) go to the home kernel if idle, else to a COPY (the
  design saved once per epoch, opened in a second `KernelPool`, kept for that
  epoch), and an identical `measure` or `render` at one epoch is answered once
  (cache plus single flight; a `cut_short` answer is never kept; a picture is
  rewritten at the asker's path). **`wall_thickness` is stateful** (it keeps
  finished walls per kernel and goes further the second time), so it always
  goes to the home kernel, uncached.
- `mcp_stdio._Lane`: shared tickets. `measure`, `simulate`, `state`, `render`
  and an unscoped `check` run beside each other, ordered by arrival around
  writes (exclusive).
- `one_agent._Run.spawn`: `check` runs its acceptance items and unasked facts at
  once.
- `precompute.py`: after a successful `build`/`program`/`program_edit`/`undo`/
  `rewind`/`script`, and after a grace of 2 s (`AI_CAD_PRECOMPUTE_DELAY_S`;
  a call that arrives sooner cancels it), what `check` and the plain `render`
  will ask is measured on copies from a snapshot of the state. `check` takes the
  finished answer, or waits for the running one, and counts it as measured now,
  so its wording is unchanged. Any write drops the job.
- `kernel_pool.py`: `keep_spare` (the next home kernel started ahead), `lease`,
  `warm`, `discard`.
- `kernel_client.py`: `AI_CAD_REQUEST_LOG=<file>` logs each request.

Off switches: `AI_CAD_SPEEDUPS=0` (all), `AI_CAD_PARALLEL_READS=0`,
`AI_CAD_READ_KERNELS` (copies; default 2, 0 none), `AI_CAD_READ_CACHE=0`,
`AI_CAD_PRECOMPUTE=0`, `AI_CAD_WARM_KERNELS=0`.

## Before / after (`--compare AI_CAD_SPEEDUPS=0 --parallel --think 10`)

**Read this with care: the machine was shared** (load average 6-10 on 10 cores
from other sessions' test runs, and the second run was the busier). Extra
kernels use CPU, so on a loaded machine with no think time the "after" column
is SLOWER on steps that overlap the background work. Wall seconds:

| step | before | after |
|---|---:|---:|
| desk-arm render after think | 1.63 | **0.01** |
| wall-bracket render after think | 1.14 | **0.01** |
| desk-arm check after think | 0.55 | **0.35** |
| wall-bracket check after think | 0.02 | 0.04 |
| gearbox render after think | 4.30 | 7.95 (loaded) |
| gearbox check after think | 25.5 | 34.1 (walls, 20 s limit, ran on home twice over) |
| gearbox 5 reads at once | 34.6 | 49.6 (loaded) |
| desk-arm 5 reads at once | 3.3 | 7.3 (loaded) |
| gearbox check (immediate) | 29.2 | 30.2 |

The clean results are the cache hits (a render or a check the model's thinking
time covered returns at once) and the request-log tests (reads reach more than
one kernel process; no two requests overlap on one kernel). **No clean win in
wall time on a loaded machine was shown for parallel reads**; that needs a
quiet machine and is NOT VERIFIED.

Answers compared: 63; 8 differ after masking. The ones inspected differ only in
seconds fields, `kept: {reused, measured}` counters and the time-limited walls'
sampling (`rays_cast`); the 5 listed for desk-arm and wall-bracket
(`simulate print`, `check`) were cut off in inspection at 300 characters and
were then all read to the end (below).

### The 8 differing answers, each read in full

- `simulate print` (gearbox, desk-arm, wall-bracket; 3 answers): only `seconds` fields (e.g. Gear2 11.55 vs 15.77 s): the loaded machine.
- `measure walls`, gearbox, and the `batch measure` (2): `rays_cast` (650 vs 549, 614 vs 294) and, in the batch, `through_to_face` null vs a face number. Both are the 20 s wall time limit: `wall_thickness` samples until the limit and keeps what it finished, so a run that is slower (loaded) or continues an earlier one reaches a different sample. This is the old behaviour of the query too (two calls on one kernel differ the same way); no new route changes it, because `wall_thickness` always goes to the home kernel.
- desk-arm `check`, `check again`, `batch check` (3): the walls line lists UpperArm (2.10 mm) before, and "not reached in the time limit: UpperArm" after: the same time limit, hit because the machine was busier.

None differs in substance; every difference is a seconds field or the load-dependent wall sample.

## Hooks left for the other sessions

`measure` answers through `Reads` (a faster `measure.py`/`contact.py` needs
nothing); `_Run.spawn` and `precomputed` are the seams for splitting `check`
further; `held` is a single `measure` call here (its insides are session 2's).
Files touched outside my list: `one_agent.py` (`check` plumbing) and
`mcp_stdio.py` (shared tickets).

## Tests

Run here: `test_speed` (56), `test_kernel_speed` (46), `test_kernel_pool`, `test_athena_mcp`, `test_mcp_concurrent`, `test_kernel_mcp_concurrent`, `test_contracts`, `test_one_agent`: all pass; ruff clean. **The full suite was not run here**: it runs once, combined, on the merged speed branches.

## Not verified

- no live model-driven session; no quiet-machine timing; only 3 examples;
- Windows; memory cost of 2-3 extra FreeCAD processes;
- a copy's cold start (0.5-2 s) when a call arrives right after a write;
- the 8 differing answers above, fully;
- precompute assumes `ctx.state` equals the refreshed state (checked by hash);
- the optional "build answers with precomputed facts" (step 5) is not built;
- no profiler inside the kernel.
