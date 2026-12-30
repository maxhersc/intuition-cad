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
| `loads` | `[{at, force_n, case?}]`, the total force in N on a region. Loads that do not act at once name different `case`s: the part is grown for all of them, and judged on the worst |
| `avoid` | bodies it must not enter |
| `space` | optional: the only room it may fill. Without it, the box around the connections and loads grown by `margins_mm` (default a tenth of its largest dimension) |
| `volumes` | share of the free room filled besides the kept bodies, one candidate each. Left out: with a `yield_mpa`, one sized for strength per material plus 0.07 and 0.12; without, 0.08, 0.12 and 0.2 |
| `materials` | `{name, E_gpa, poisson, density_g_cm3, yield_mpa, source, process, min_feature_mm}` |
| `limits` | `max_mass_g`, `min_safety_factor`, `max_displacement_mm` |
| `clear_holes` | keep holes through kept bodies clear along their axis, and nothing past a flat held face (on) |
| `cells`, `solve_limit_s`, `stress_limit_s`, `mesh_mm`, `time_limit_s` | resolution and time; past `time_limit_s` no new shape is started, and one under way is finished |

## What it does

`generate.py` (harness side, no model call). Each candidate is the design's own
program plus one `topology(...)` call, built in the study kernel, so the design
is not touched. A shape is grown per margin, volume and smallest feature, the
optimizations side by side in processes of their own (`topopt_host.py`); its
stress is solved once per Poisson's ratio and scaled to other materials by the
moduli. It answers a ranked table (mass, largest movement, stress away from the
supports, safety factor, the `make` figures), a picture of the best shapes, and
a design file for each alternative under `build/generate/<design>/`.

**Sized for strength** (`topopt._sized`): the least material whose stress stays
under the yield over the safety factor (`min_safety_factor`, else 2). The amount
is found on a grid of half the resolution, by trying less until the stress is
over or the part breaks, and only then is the shape grown. A grid of cells reads
low at a joint, so it is held to a third of the limit (`topology.ABOVE_GRID`, a
factor set on ONE bracket). The finished solid is measured by `stress`, and one
that misses is grown once more, thicker by what was measured. A sized part can
still end well over the safety factor: struts have a least thickness the grid
can hold, and thinner ones part.

**Stress** in the table is what 99.9 % of the material is under
(`von_mises_under_mpa`); the highest single point is beside it as `local peak`.
The peak of a faceted solid sits at a crease or a sliver of the mesh and moves
with the mesh. A brittle part, or one loaded many times, is judged on it.

**The surface** is the level of a smoothed distance to the material, joined to
the kept bodies by a smooth union so struts flare into them, then trimmed by
their exact shapes.

`*` marks an alternative no other is both lighter and stiffer than.

A figure that was not measured is NOT MEASURED and never meets a limit: an
unfinished solve, a stress check that ran out of time or did not balance, a
part in several pieces or one whose trim failed. A figure with no source is
named as the caller's estimate.

## Not built, and not verified

- Shapes are the stiffest for their material; strength sets only how much
  material. Buckling, fatigue, overhang and draft do not shape them; `make` and `simulate` measure them after.
- The result is a faceted solid, not smooth CAD surfaces.
- Only holes and flat held faces are kept clear by themselves; anything else
  that must go there is an `avoid` body.
- It is slow: about six and a half minutes for four shapes and six alternatives on four
  cloud cores (2026-12-30), most of it building and measuring the solids.
- No live agent run has used it, and nothing was compared with a bench or with
  another generative design program.
