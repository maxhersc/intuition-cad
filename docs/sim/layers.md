# The layers of a printed part

`print_frame` in `simulate`'s `stress`, `buckling`, `modal`, `beam` and `buckle`
(2026-12-23). A printed part is softer across its layers than along them, and
parts there first. All five answer read-only, use the caller's figures with their
sources, and refuse nothing because of a result.

## What it did before

- `build_axis` was read in the design's own axes and defaulted to +Z as modelled.
  Nothing tied it to `[print]` in `project.toml`, to the bed, or to the side that
  `export` with `format: "print"` picks. A part exported on its side was analysed
  as if it had been printed standing, and no answer said so.
- In `stress`, `modal` and `buckling` the frame was given to every bonded body,
  one with its own `materials` entry included: a steel pin took the plastic's
  constants.
- Shear on the layers was reported and judged against nothing. `infill` with
  `print_frame` was refused. `beam` and `buckle` knew nothing of layers.

## The call

```
print_frame {up | build_axis: "+x" | "-z" | [x, y, z],
             E_across_gpa + E_across_source,
             interlayer_mpa + interlayer_source,              tension that parts the layers
             interlayer_shear_mpa + interlayer_shear_source,  shear that slides them
             G_across_gpa + G_across_source,
             layer_mm + layer_source, line_width_mm + line_width_source}
orientations: true
```

`E_gpa` and `yield_mpa` are then the figures within a layer. `buckling` takes
`yield_mpa` as well, `beam` and `buckle` take `poisson` (needed only when the layers
lie at an angle to the member).

**Which way is up** comes from, in this order, and the answer says which:

1. `up` (or `build_axis`) in the call;
2. `up` in `[print]` of the project's `project.toml`: one direction, or a table
   `[print.up]` by body name;
3. as the body stands in the design, +z.

A body with its own entry in `materials` is left out of this; one that `[print.up]` does
not name beside one it does is taken the same way up, and the answer says so.

It is the body's own direction, in the design's axes. `layers.oriented(frame,
direction)` gives the frame for another one, for a caller that turns the body. A
section given by its sizes (`{"rect": [10, 10]}`) has no body, so `up` must be
stated; its member runs along x and its load along z.

The print-ready export reads the same `[print] up` as its default (the call's own
`up` wins, and the answer says when it came from the project). When the side the
export would choose stacks the layers another way than the one analysed, the
summary says so.

With a `[print]` table and no `print_frame`, a body made here gets one sentence:
its layers were not modelled. Its numbers do not change.

## The answer

`print` holds: `up`, `direction_from`, the stiffness and strength along and across
as given, `softest`, `weakest`, `criteria`, `governs`, `safety_factor`, `critical`
(where, the main stress there, its angle to the build direction, and in words
whether it lies across the layers), `layer_at_critical`, `export`, and with an
infill `core`.

- **Judged apart**: tension across the layers against `interlayer_mpa`, the von Mises
  stress within the layers against `yield_mpa`, the shear on the layers against
  `interlayer_shear_mpa`, and pressing across the layers against `yield_mpa` too, the
  strength within them, taken for want of one of its own and said so. The lowest safety
  factor governs. Without `interlayer_mpa` or `yield_mpa` what governs is NOT MEASURED,
  naming it; the ones judged are still given. Without `interlayer_shear_mpa` the others
  are still compared, and a shear over a hundredth of the largest stress is named beside
  what governs as one that could govern instead (`not_judged`). No combined criterion.
- **The safety factor to read is `print.safety_factor`.** The one `stress` has always
  given (the whole von Mises stress against `yield_mpa`) knows no layers, so the summary
  introduces it with "were it as strong across its layers as along them". `beam` gives
  the layers' own as its `safety_factor` and the other as `safety_factor_if_alike`.
- `buckling` with a strength missing gives `safety_factor_at_most`, and no safety factor.
  `buckle` on a column too stocky for Euler says its factor is at most that.
- `beam` reads both signs of the bending and of the shear over the depth of the section,
  and says how much deflection the formula leaves out as shear, with the modulus the
  member meets (a rectangle or a round bar; else NOT MEASURED, and so is the shear on
  the layers).
- `stress` judges away from the constraints, or at the peak when it has no such
  figure. `buckling` reads the stress at the critical load, from one more static
  solve: a strength reached before that load governs instead, and the summary says
  the part does NOT buckle first.
- **The modulus at an angle** `a` to the build direction is the standard off-axis
  one of a transversely isotropic material, used by `beam` and `buckle`:
  `1/E(a) = sin^4 a / E + cos^4 a / E_across + sin^2 a cos^2 a (1/G - 2 nu / E)`.
  `G` is `G_across_gpa`, or calculated as `E_across / 2(1 + nu)` and called so.
- `layer_at_critical`: the layer that crosses the critical point, counted from the
  bed, its height, and its area from the print check's own section. It needs
  `layer_mm` (the call or `[print]`); without it only this is NOT MEASURED.
- `orientations: true`: the same with each of the six axes up, on the same mesh.
  Opposite ways up stack the same layers, so there are at most three solves. One
  that would not fit what is left of the time limit is not started and says so.
  `orientations_that_change` lists those that change what governs, or carry the
  safety factor past 1. None is chosen.

## With an infill

The walls are solid and layered. The core keeps the walls' ratio: every one of its
constants is the walls' times one factor, the infill's modulus over `E_gpa`, the
same estimate (or stated figure) that `infill` already uses. That is an ESTIMATE and
the answer says so. For a pattern with walls that run straight up, the modulus
across cannot exceed `percent x E_across`, which is given as a ceiling.

The core's **strength across its layers is NOT MEASURED**: how cells bond at their
necks does not follow from a percentage. The answer gives the tension it would have
to carry and the most it could be (the plastic's share of the section times
`interlayer_mpa`).

## Measured

gmsh 4.15.0, ccx 2.23 (macOS), quadratic tetrahedra; the E across 0.3, `beam` tip and pressed post
rows on Linux with gmsh 4.15.2, ccx 2.24. E 3.5 GPa along, 2.0 across, nu 0.35
unless said.

| Case | By hand | Measured | Error |
|---|---|---|---|
| Bar pulled across the layers, E | 2.0 GPa | 2.0000 | -0.0003 % |
| Pulled along them | 3.5 GPa | 3.5000 | -0.0002 % |
| Pulled at 45 degrees (4 mm mesh) | 2.06642 GPa | 2.06698 | +0.027 % |
| The same, 2.5 mm mesh | 2.06642 GPa | 2.06643 | +0.0006 % |
| Cantilever, layers across the span, stress across them at the middle | 6.000 MPa | 6.005 | +0.08 % |
| Column, layers across it, `buckling` | 102.81 N | 102.79 | -0.02 % |
| Column, layers along it | 179.91 N | 179.87 | -0.03 % |
| Column, layers at 45 degrees | 106.22 N | 106.46 | +0.22 % |
| Bar pulled across the layers, E across 0.3 GPa | 0.3 GPa | 0.3000 | under 0.05 % |
| Cantilever, G across 0.2 GPa, tip: `beam`'s figure and the shear it says it leaves out (3 mm mesh) | 2.4057 mm | 2.3868 | -0.8 % |
| A 10 x 10 post pressed by 5000 N across its layers, yield 40 MPa, safety factor | 0.800 | 0.797 | -0.4 % |
| The three columns by `buckle` | as above | the same | under 0.001 % |
| Square bar twisted about its build direction, G 0.4 GPa, 3 mm mesh | 5.3352e-3 rad/mm | 5.2871e-3 | -0.90 % |
| The same, 2 mm mesh | 5.3352e-3 rad/mm | 5.3203e-3 | -0.28 % |
| What G 0.2 against 0.7407 GPa adds to a cantilever's tip | 0.0876 mm | 0.0888 | +1.4 % |
| 20 % infill in 2 mm walls, layers across the span, 2 mm mesh | 6.523 mm | 6.995 | +7.2 % |
| The same, 1.5 mm mesh | 6.523 mm | 6.557 | +0.5 % |
| The same, layers through the depth, 1.5 mm mesh | 3.998 mm | 4.005 | +0.2 % |
| 100 % infill against the layered solid | equal | equal | 0 |

The infill's hand figure is a sandwich, `P L^3 / 3 (E (Io - Ic) + 0.04 E Ic)`, plus
the shear of its two webs.

An angle bracket held at its top and loaded on its foot changes what governs with
the way it is printed: upright, tension across the layers at a safety factor under
1; on its side, the stress within the layers at one over 1
(`tests/test_kernel_layers.py`).

The material is stable when `1 - nu - 2 nu^2 E_across / E_along > 0`; one that is not is NOT
MEASURED. Until 2026-12-23 the ratio was upside down, and a print under about an eighth as
stiff across its layers as along them (at a ratio of 0.35) was turned away.

## Not verified

- Against a coupon, a printed part or a real datasheet. Every case above is
  arithmetic or a closed form.
- Pressing across the layers against `yield_mpa`: no strength of its own is asked for.
- On a face shared by a printed body and one with its own material, a node's stress is the
  average of both.
- The strengths are judged apart: tension and shear together on one layer part it
  sooner than either alone, and no combined criterion is applied.
- The core's constants. Only its bending inside stiff walls is checked, where it
  carries little.
- `buckle` leaves out shear, which a low `G_across` makes larger, and says so; `buckling`
  includes it.
- `infill` is not taken by `modal` or `buckling`, and `thermal` with `print_frame`
  is still NOT MEASURED.
- Bodies printed different ways up in one analysis: NOT MEASURED, said.
- The acceptance items `fem_stress` and `structure` take no `print_frame`.
- No live agent run has used it.
