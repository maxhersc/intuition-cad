# Incremental checks and a shared result cache (2026-12-14)

Goal: a repeated `check` / `held` / wall measurement on a changing design costs
only what changed, with the SAME answers. `tools/bench_incremental.py` times
`build`, `measure held`, `measure wall_thickness` and `check` on the example
projects through the real server (`--edit key=value` edits one number of `P`,
`--workspace DIR` keeps the workspace so a second run is a restarted server).
The digest column of its output hides timings and the `kept` counters, so two
runs can be compared for identical answers.

## What was found (before)

In ONE kernel process the pair answers were already kept (`contact.cached`, by
BREP hash and relative placement; `measure._WALLS`): "held again" 0.04-0.18 s.
What was not kept: anything across a kernel restart, a second kernel of the pool
or a second server (every design gets its own kernel), and the per-test work
in `held` (each slide test and each take-apart search re-walked its pairs).
A wall measurement cut by its 20 s limit is never kept (see below).

Before, seconds (this Mac, other sessions running; compare within a row):

| example | held cold | held after edit | walls cold | walls again | check cold |
|---|---|---|---|---|---|
| desk-robot-arm | 0.76 | 0.11 | 4.6-4.9 | 0.01 | 0.2-0.9 |
| gearbox | 3.4-3.7 | 3.4 (all gears change) | 20.5 (cut) | 20.5 (cut) | 22.0 |
| hinged-box | 0.37 | - | 6.9 | 0.01 | 0.11 |
| pi-zero-case | 0.98 | - | 8.4 | 0.01 | 0.16 |
| wall-bracket | 0.07 | - | 2.4 | 0.00 | 0.02 |

The examples are smaller than the benchmark designs the 46 s median `check`
came from; the quad frame and robot arm fixtures (`tests/_*_fixture.py`) are
built by hand-made scripts, not designs a server holds, and were NOT timed.

## What changed

* `kernel/athena_kernel/diskcache.py`: the shared on-disk cache. Files under
  `<workspace>/result-cache/v-<hash>/xx/<sha1>.json` (a pool kernel's
  `mcp-kernels/<pid>/k0/home` is mapped to the workspace; `AI_CAD_RESULT_CACHE`
  names another folder, `0` turns it off; no `FREECAD_USER_HOME`, no cache).
  Atomic (temp file + `os.replace`), each file records its own key text (a
  collision or a corrupt file is a miss), every error swallowed, 256 MB cap
  (`AI_CAD_RESULT_CACHE_MB`) with least-recently-used removal every 200 writes
  (a read touches the file), and a VERSION key: the hash of `diskcache.py`,
  `contact.py`, `measure.py`, `held.py` and the FreeCAD version, so a change to
  any starts an empty folder (other versions' folders are removed once a day old).
* API for other code (session 1): `diskcache.get(ns, key) -> (hit, value)`,
  `put(ns, key, value)`, `cached(ns, key, compute, min_seconds)`. Keys are
  tuples of strings, numbers and tuples (their `repr` is hashed); values JSON.
* `contact.cached` / `contact.valid` / `measure._wall_kept` read and write it
  (an exact answer is written only when it took 10 ms or more).
* `held`: each slide test (`_Scene.free`) and each take-apart search
  (`_Apart._clear`) is a function of the geometry hashes and placements of the
  bodies in it, so it is kept under that key (namespace `held`). A test none of
  whose bodies changed measures nothing; one that includes a changed body
  re-asks only the pairs with it. A take-apart search cut by its time limit is
  never kept.

## After

Seconds, a RESTARTED server on the same workspace (second run) against the first run; identical answers (digest, `kept` counters aside):

| example | held cold | held restarted | walls cold | walls restarted | check cold | check restarted |
|---|---|---|---|---|---|---|
| desk-robot-arm | 0.84 | 0.31 | 5.6 | 0.01 | 0.21 | 0.26 |
| gearbox | 4.09 | 0.18 | 20.4 (cut) | 20.6 (cut) | 22.2 | 22.2 (the cut walls) |
| pi-zero-case | 1.28 | 0.16 | 12.1 | 0.02 | 0.19 | 0.24 |

Gearbox after editing the module (every gear changes): held 4.2 s, so a change to every body re-measures every pair, as it should.
`check` on the examples is mostly walls, so it follows them. The full suite is NOT run on this branch: it runs once on the merged speed branches. Run here: `test_kernel_incremental`, `test_kernel_held`, `test_kernel_measure`, `test_contracts`, all passing.

## Walls: coarse-then-fine NOT done

A wall measurement cut by `WALL_SECONDS` reports what it reached when the clock
ran out, so its answer depends on machine speed and load: two runs of the
gearbox give different `rays_cast` and thinnest places. There is no identical
answer to reproduce, so a coarse-then-fine order could not be shown to give
identical reported answers on the fixtures where it matters (the cut ones). On
bodies that finish, the answer is already kept. Left as it was.

## Not verified

* The benchmark fixtures (quad frame, robot arm, gearbox from `tests/_*_fixture.py`) were not timed, only the examples.
* Several server processes writing one folder at once (atomic rename is relied on; not stress-tested).
* The 256 MB cap and eviction on a real long-running workspace; Windows (`os.replace` over an open file).
* That a model-driven session is faster end to end; no live run.
