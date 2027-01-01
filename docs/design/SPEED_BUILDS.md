# Faster rebuilds and pictures (2026-12-14)

Rule: answers IDENTICAL to before; only faster. Measuring aid: `AI_CAD_KERNEL_PROFILE=<dir>`
makes the kernel write one cProfile per request (`server._profiled`, off by default).

## Measured first (this Mac, other sessions' kernels running, so noisy)

The `tests/_*_fixture.py` files are raw FreeCAD scripts for the scorer, not designs the kernel
builds, so `examples/*/parts/*.py` and a synthetic gear + thread + fillet program were timed.

Examples, before: arm 0.32 s cold / 0.27 s edit; gearbox 4.8 / 4.7; hinged box 0.6 / 0.6;
pi-zero case 0.2 / 0.2; wall bracket 0.02. Renders 0.2-2 s a call. Only the gearbox is slow.

Gearbox profile (4.8 s): `gear_train` 3.6 s of which `Shape.common` (overlap checks) 1.6 s,
`isValid` 1.1 s, `copy` 0.4 s, `removeSplitter` 0.2 s; `state.export` (`body_info`) 0.9 s
after the script (not changed: `state.py` is outside this task). A 36-tooth gear's BREP hash costs
15 ms; one boolean on two such gears 1.7 s.

Render, 14k-triangle gear train, 1280x960 at 2x: tessellation 0.8 s, rasteriser 1.4 s (iso),
PNG 0.05 s. The rasteriser was one numpy call set per triangle.

## What changed

- `kernel/athena_kernel/opcache.py`: memo by exact arguments + SHA-1 of a shape's exact BREP +
  a code-version hash (source of the modules whose results are kept and FreeCAD's version).
  Returns a COPY, stores a copy, never remembers a raise, bounded (256 entries, 60,000 faces,
  LRU), `AI_CAD_OPCACHE=0` disables. Used for: gear level solids, gear overlap volumes, validity
  checks, axle fuses (`gears.py`), helix sweeps (`core.py`), fillet and chamfer (`finish.py`),
  tessellation and section cuts (`render.py`).
- `render.py`: triangles filled in batches with the same per-pixel arithmetic and tie rule, edge
  lines vectorised the same way. The old code stays as `_draw_reference`
  (`AI_CAD_RENDER_REFERENCE=1`). PNG encoding is unchanged.

## After (same machine, one run, cache off vs on)

| step | off | on |
|---|---|---|
| gear train + thread + fillet, cold | 10.2 s | 10.2 s |
| edit of an UNRELATED number | 10.4 s | 6.2 s |
| same program again | 10.4 s | 6.6 s |
| edit of the gear module | 10.9 s | 10.3 s |
| gearbox example, repeat | 4.7 s | 2.8 s |
| second render of an unchanged design (front) | 2.1 s | 0.9 s |

Rasteriser alone (14k triangles): front 2x 0.88 -> 0.29 s, front 1x 0.43 -> 0.12 s,
iso 2x 1.37 -> 1.15 s, iso 1x 0.98 -> 0.48 s. Large diagonal triangles are bound by per-pixel
work (~47M fragments), which batching cannot remove.

Identity: `tests/test_kernel_opcache.py` (cache off, on, and built from the cache: same bodies,
volumes, boxes and BREP file hashes; a changed code version forgets; bounded; raises not
remembered) and `tests/test_kernel_render_speed.py` (every view, a section, a pose, labels,
a size, one body: PNG files byte-equal to the reference rasteriser's; since 2026-12-18 within the
tolerance that file states, see the last section).

## Not verified / not done

- An edit of a number the gears depend on (module, thickness) is not faster: nothing it builds
  was built before. The cold build is not faster either.
- Still the biggest costs in a gear build: `state.export` after every script (`state.py`), the
  boolean/validity work on a changed gear, and `removeSplitter`.
- The reported `p90` 105 s edits and 388 s renders were not reproduced: no benchmark design was
  that heavy here. Nothing was timed on a design with a long thread or a fine tessellation.
- Cached fillets/chamfers are keyed on the exact BREP; a shape identical in BREP but arriving with
  different internal ordering would be a miss, not a wrong hit.
- Timings are from one noisy machine; no Windows or Linux run.
- Memory use of the cache at its bounds was not measured.

# Faster builds, second part (2026-12-18)

What `build`, `program`, `program_edit`, `undo` and `rewind` do: `program_recipe.run`, the
kernel's `program_run`, the transaction, the autosave and the state read. Profiled with
`AI_CAD_KERNEL_PROFILE` on the benchmark's 7 gearboxes and 7 robot arms
(`/Users/Shared/athena-bench/ab-2026-12-04b/after/*/program-held/r*/cwd/parts/*.py`) and an
iPhone dummy (149 faces).

## Where a build's time went (before)

- **The picture after every successful build: 50-80 % of it.** Four views drawn after the
  program (gearbox 8-10 s of 16 s under the profiler, phone 5 of 8 s, arm 2.5 of 4 s). Nothing
  over MCP reads it: only the run log copied it as `render.png`; `render` draws its own and
  `precompute.py` draws the plain views after a build anyway.
- **Extra runs for computed library parts.** `library_part("iso-4762-m3",
  length_mm=P["screw_len"])` at the end of a gearbox: the first run built every gear and then
  failed (5-7 s, plus a state read of the failure); an arm whose `screw(name, 8, ...)` helper
  passes the length ran 3 to 6 times. 12 of the 14 benchmark designs ran more than once.
- **The state read**: `isValid` per body (145 ms on a gear), the exact box read six times per
  body (0.2 s each on the phone), on every build even when nothing changed.
- The sandbox's syntax check, the transaction and the autosave (`saveCopy`, 0.02-0.2 s) were
  small; not changed.

## What changed

1. **Deliberate behaviour change: a build draws no picture.** `program_recipe.run` runs inside
   `llm.no_render()`; `AI_CAD_BUILD_RENDER=1` restores the picture. The run log no longer gets a
   `render.png` per build step. Nothing the agent reads changes.
2. **Computed parts are guessed before the first run** (`program_recipe.guessed_refs`,
   `_guess_specs`): values read off the text (`P["x"]`, top-level constants, a helper's
   parameter at its call sites, `for` over literals, `+ - * /`, `int`/`float`), plus the parts a
   run of this process needed (`NEEDED_KEPT` 64). Each guess goes to the kernel as
   `program_run(guessed={key: exact length})`; the kernel uses it only if the FIRST use of that
   key asks for exactly that length (`program._first_use`), otherwise it asks as before. A
   program with `try` or `with` gets no guesses (it could catch the request and build a
   fallback, which is what it built before).
3. **The state read** (`state.py`): the exact box is read once per body; a body of 40 faces or
   more has its measurements remembered (`opcache`) by the BREP of its solid and where it sits,
   and a body in no moved part shares the validity `add_body` already checked.

## Before / after (seconds, this Mac, other sessions' kernels running: noisy)

Quietest back-to-back run (load ~6), main vs this branch:

| design | build | before | after |
|---|---|---:|---:|
| iPhone dummy | first | 6.0 | 1.1 |
| | same text again | 5.7 | 0.5 |
| | one number of P changed | 7.4 | 0.7 |
| gearbox r3 (9 bodies, 2,791 faces) | first | 22.9 (2 runs) | 7.5 (1) |
| | same text again | 16.5 | 3.1 |
| | one number of P changed | 18.5 | 6.8 |
| robot arm r3 (19 bodies) | first | 7.6 (3 runs) | 0.7 (1) |
| | same text again | 3.2 | 0.5 |
| | one number of P changed | 3.1 | 0.5 |

All 14 benchmark designs (first, same, edit; a heavier load, so "before" is inflated): gearboxes
20-63 s before, 2.8-10.2 s after; arms 3.4-8.8 s before, 0.4-0.9 s after; every design ran once.
With `AI_CAD_BUILD_RENDER=1` (the identical-results changes alone, load ~9): arm first build
12.1 -> 4.4 s, gearbox edit 32.4 -> 27.0 s; the picture is most of what is left.

## Identity

Every build of the 14 benchmark designs and the phone (first, same, edit, back: 54 builds) was
compared with main field by field: status, error, stdout, notes and the whole state. All
identical. `tests/test_kernel_program.py` (a guess used, a wrong guess refused, a guess whose key
matches but whose length does not refused at first use, a `try` program gets none and builds its
fallback, a remembered part) and `tests/test_program_recipe.py`.

## Not verified

- A live MCP session; nothing timed over the server itself (`athena_mcp` adds its own state and
  check work around a build).
- The guesser on programs outside the benchmark; what it cannot read costs the old extra run.
- The `opcache` is now shared with state measurements (weight 1 each, 256 entries): on a design
  of hundreds of bodies it can push remembered gear solids out sooner. Not measured.
- Windows and Linux.

# The renderer (2026-12-18)

Batching had left drawing at about 2.7 s a view. Profiled on two real designs (a 149-face phone,
20,000 triangles; a 2,791-face gearbox, 24,700), the triangle fill was 98% of it; the outline was
0.03 s and the edge lines 0.01 to 0.1 s. `_draw` was rewritten, in numpy as before, on one thread
a view:

- **Only pixels inside a triangle are made.** Each row of a triangle is solved for its two ends;
  before, every pixel of every triangle's box was tested, most of them outside.
- **Small pieces.** 65,536 pixels at a time keeps every temporary in the processor's cache;
  2,000,000 at a time did not.
- **One maximum settles a pixel.** Depth and triangle number are one 64-bit integer, so
  `np.maximum.at` replaces the sort; brightness and colour are then worked out once per pixel
  SEEN.
- **Backs are left out** of a body whose mesh is PROVED closed and outward (`_is_closed`). An open
  shell, or a body with a hollow inside, is drawn from both sides as before.
- Only the part's own rectangle of the canvas is drawn; up to four views at once (numpy and Pillow
  release Python's lock; splitting ONE view between threads was slower and is not done).
- **A finished picture is kept** (64, by exact shapes, colours, view and options), and an unchanged
  body is recognised by the kernel's own identity, so asking again costs milliseconds.
- `mesh.py`: whether a face is flat is asked once, not once per edge it bounds, and a section no
  longer triangulates the cut body a second time only to get its edges.
- A design of 60,000 to 400,000 triangles is now antialiased too (it was drawn at 1x): 320,000
  triangles draw in 0.37 s.

VTK, PySide6 and pivy are in FreeCAD's bundle. Their 3-D drawing is OpenGL, which a headless Linux
may not have, so a second renderer would have had to stay; numpy was fast enough not to need one.

Not done: the first picture of a changed body still has to triangulate it (`meshFromShape` once a
face, and finding the edges to draw), and a section's first picture still has to cut the solids.

# The renderer in Rust (2026-12-31)

`show` spends its time drawing depth pictures, asking them for light point by point, and then
in whole-canvas numpy passes on one thread (backdrop, tone curve, the mean that antialiases).
Profiled with one thread on the example gearbox at `STILL`, 7.1 s: the light 3.4 s, the depth
pictures 2.3 s, shading 1.9 s with its share of the light. `render._draw` was already 60 to
90 ms a view. Those loops are now `native/src/raster.rs` (bound by `raster_native.py`):
`render._visible` (both renderers use it), the depth decode, `Lights.at`, the backdrop and the
end of `photo.draw`. The colour model of each pixel (`shade`) stays in numpy. The numpy code
stays and runs with no library or `AI_CAD_NATIVE=0`; `AI_CAD_NATIVE_THREADS` sets the light's
and the passes' threads, and no pixel depends on it.

Best of 4 on 4 cores shared with other work (Linux), seconds, numpy then native:

| Example | still 1600x1200 | frame 1280x800 |
|---|---|---|
| gearbox | 5.32, 1.56 | 2.03, 0.55 |
| desk-robot-arm | 4.18, 1.03 | 1.20, 0.33 |
| pi-zero-case | 6.24, 1.57 | 1.73, 0.54 |

Through the kernel on the arm (two runs each): `show` photo 4.1 to 1.4 s, a 3 s turntable
51-55 to 12-18 s, a 3 s motion video 59-60 to 20-22 s. `render`'s four views 1.2 to 1.4 times.

`render`'s pictures are byte for byte the numpy ones. A photo differs in 8 to 24 pixels of the
finished picture: 1 level where Rust's `exp` and `pow` round the last bit differently from
numpy's, and up to 7 levels (gearbox only) where a shadow sample falls on an edge, numpy's dot
products going through BLAS. With numpy's light written as plain sums the two are identical.
`tests/test_native_raster.py` holds both.

Not done: the release wheel does not carry the library, so an installed copy still draws in
numpy. Not verified: macOS, Windows, arm64.
