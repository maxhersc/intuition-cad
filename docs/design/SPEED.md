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
- `timing.py`: `AI_CAD_REQUEST_LOG=<file>` logs each tool call (waiting apart
  from work) and each kernel request; `tools/profile_tools.py --summary` reads it.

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

## The state and the home kernel (2026-12-18)

Profiled through the real server on three real designs (the gearbox and the
robot arm of `ab-2026-12-04b`, an iPhone dummy) with the call sequence of their
transcripts: build, `state`, `check`, `accept`, `check`, `accept`, `check`, an
edit and a rebuild, `state`, `check`, `check`, `done`, with 8 s of "thinking"
after a build and 3 s after any other call. Three things were found, all in the
layer above the kernel's queries:

1. **Every `state`, `accept`, `check` and `done` asked the kernel for a fresh
   state export** (2.2 to 3.7 s on the gearbox, 1 to 2.5 s on the iPhone dummy,
   0.1 to 0.4 s on the arm), `done` twice, of a design that had not changed.
   The state is now KEPT for its epoch when the home kernel gave it, and a
   script that succeeded leaves its own reply's state as the next one
   (`SEEDS_STATE`): the kernel builds both with `state.export()` on the same
   document, and on all three designs the script's reply, a `get_state` after a
   `measure` and a second `get_state` were byte-identical. A state a copy gave is
   used and not kept. A failed script seeds nothing; any other write drops it.
2. **`KernelPool.home` took the member's request lock on every call** to start
   a member that was already running. That lock is held for the whole of a
   request, so every call waited out the request in flight before it could even
   see the kernel was busy and read from a copy: a `state` arriving while the
   head start's 20 s `wall_thickness` ran on the home took 16 s, and a `check`'s
   eight sweeps all started when that wall ended. This is on `main` too (the new
   `test_speed` checks fail there). It now starts a member only when it is not
   running.
3. **A balanced read with the home busy and no copy free went straight into the
   home's queue**, behind a 20 s wall, while a copy came free a second later. It
   now waits for whichever kernel is free first (`WAIT_STEP_S`, 0.05 s; a
   `home_claim` lock so two readers never both take the idle home), when a
   snapshot at the epoch exists; without one it waits for the home as before.

Before / after, back to back, wall seconds of the reading calls only (`state`,
`accept`, `check`, `done`; builds left out), on a machine shared with four other
sessions (load 4-10):

| design | before | after |
|---|---:|---:|
| gearbox | 235.8 | 204.3 |
| robot arm | 116.5 | 91.6 |
| iPhone dummy, pair 1 (before first) | 24.1 | 30.2 |
| iPhone dummy, pair 2 (after first) | 24.8 | 8.0 |
| arm, one `check` of 8 motion items 8 s after a build | 46.8 | 26.9 |

Per call: `state` 3.5-18 s to 0.01-0.04 s; `accept` 0.2-4.1 s to 0.00 s;
`done` 0.3-5.5 s to 0.03-0.08 s; a repeated `check` 0.2-2.7 s to 0.01 s. The
first iPhone pair is the load: its builds were twice as slow in the "after" run
(18.7 s against 9.0 s), and with `state` no longer absorbing the wait for the
head start's wall and picture, that wait shows in the next `check` instead. What
is left in `check` is the kernel's own queries (the 20 s wall samples, the
sweeps, `held`), which other sessions are speeding up.

Answers: every reply of the six runs compared with timings masked. All differ
only in time-limited samples: the walls line of the unasked facts (a body
reached or not in the 20 s, a thinner sample found) and one motion sweep cut
short at 323 of 324 poses before (NOT MEASURED) and finished after (PASS). No
verdict, item, count or text differs otherwise. Running sweeps on copies beside
the home's wall sample shares the CPU, so on a loaded machine a wall sample may
reach less than it did; that is the known time-limit behaviour, not a new one.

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
- no profiler inside the kernel;
- (2026-12-18) the state kept across a kernel crash and reopen (assumed equal, as the measure cache already assumes); the wait-for-a-free-kernel loop with more than two copies; a quiet-machine timing of either.
