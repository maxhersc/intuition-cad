# Generative design: the `generate` tool

*Built 2026-12-29 at the owner's request: the part is generated from what it
must do, not optimized from a shape somebody drew. It goes further than
`TOPOLOGY.md`, whose `topology()` needs the region to carve from. It lifts two
things `TOPOLOGY.md` section 9 left out: a drawn space is no longer needed, and
there are several outcomes side by side.*

## What it takes

A design that holds only what is given, as bodies: pads and bosses it bolts or
mounts by (with their holes), and regions to stay out of. Then `generate` with:

| Argument | Meaning |
|---|---|
| `keep` | bodies the part is grown around |
| `fixed` | where it is held: a body or `"Body:faces(...)"` |
| `loads` | `[{at, force_n}]`, the total force in N on a region |
| `avoid` | bodies it must not enter |
| `space` | optional: the only room it may fill. Without it, the box around the connections and loads grown by `margins_mm` (default a tenth of its largest dimension) |
| `volumes` | share of the free room filled besides the kept bodies, one candidate each (0.05, 0.1, 0.18) |
| `materials` | `{name, E_gpa, poisson, density_g_cm3, yield_mpa, source, process, min_feature_mm}` |
| `limits` | `max_mass_g`, `min_safety_factor`, `max_displacement_mm` |
| `clear_holes` | keep holes through kept bodies clear along their axis, and nothing past a flat held face (on) |
| `cells`, `solve_limit_s`, `stress_limit_s`, `mesh_mm`, `time_limit_s` | resolution and time |

## What it does

`generate.py` (harness side, no model call). Each candidate is the design's own
program plus one `topology(...)` call, built in the study kernel, so the design
is not touched. A shape is grown per margin, volume and smallest feature; its
stress is solved once per Poisson's ratio and scaled to other materials by the
moduli. It answers a ranked table (mass, largest movement, stress away from the
supports, safety factor, the `make` figures), a picture of the best shapes, and
a design file for each alternative under `build/generate/<design>/`.

`*` marks an alternative no other is both lighter and stiffer than.

A figure that was not measured is NOT MEASURED and never meets a limit: an
unfinished solve, a stress check that ran out of time or did not balance, a
part in several pieces or one whose trim failed. A figure with no source is
named as the caller's estimate.

## Not built, and not verified

- Shapes are the stiffest for their material. Strength, buckling, fatigue,
  overhang and draft do not shape them; `make` and `simulate` measure them after.
- One load case set, solved together; no separate load cases.
- The result is a faceted solid, not smooth CAD surfaces.
- Only holes and flat held faces are kept clear by themselves; anything else
  that must go there is an `avoid` body.
- Shapes are grown one after another. It is slow: minutes each.
- No live agent run has used it, and nothing was compared with a bench or with
  another generative design program.
