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
a size, one body: PNG files byte-equal to the reference rasteriser's).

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
