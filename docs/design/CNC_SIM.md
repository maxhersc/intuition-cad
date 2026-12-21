# CNC simulation: what a 3-axis mill would leave behind

`simulate("cnc", ...)`, read-only, beside `print`. It says whether and how a made
body can be milled from the stated setups with the stated cutters, and where
material would be left. It informs; it refuses and gates nothing.

## 1. Call

```
simulate("cnc", {
  body,                      # default: every `made` body (PART_KINDS.md)
  setups: ["+z", "-z"],      # the side the tool comes from, of +-x +-y +-z
  tools: [{name, type: flat | ball | drill, diameter_mm, flute_mm,
           stickout_mm, holder_dia_mm, source}],
  stock_margin_mm: 2 | {"x": 2, "+z": 1},   # or stock_body: "Blank"
  stock_source, tolerance_mm, tolerance_source, source,
  grid_mm, orientations, time_limit_s
})
```

Every key can also come from a `[cnc]` table in `project.toml` (`[[cnc.tools]]`
for the tools); the call wins (`cnc_settings.py`). No machining number is written
in the code. A figure with no source is used and named a `guess`.

| Missing | NOT MEASURED |
|---|---|
| `setups` | everything except the `orientations` table |
| `tools` | what the cutters leave, depth and holder (undercuts are still measured) |
| a tool's `flute_mm` | what that run would cut past the flutes |
| a tool's `stickout_mm` | holder and depth (the tool is taken as long as needed) |
| stock | volume removed (the other figures are over the part's own box) |
| `tolerance_mm` | nothing: every leftover the grid can resolve is counted |

## 2. Method

One cubic grid in the body's axes over the stock. For each axis, rays through the
column centres meet the body's tessellated solid: the parity gives which cells are
part, the outermost hit gives the height map seen from each of the six sides.

For a tool from direction d, on that side's height map H (cell = column):

- lowest tip at a column = max over the tool's disk of (H - tool bottom profile):
  grey dilation. Flat: profile 0. Ball: R - sqrt(R^2 - r^2).
- with a stickout: the tip also may not go below (max H under the holder's disk)
  - stickout. No holder diameter stated: the holder is taken as wide as the tool,
  which it cannot be narrower than, so the collisions found are a lower bound.
- the surface left = min over the disk of (tip + profile): grey erosion.

Cells above that surface are removed. Sets are united over tools and setups, so
the three nested figures are:

| figure | meaning |
|---|---|
| `unreached` | no stated setup sees it, even with a tool of no width: an undercut |
| `cutter` | seen, but the stated cutters cannot get in (inside corners, narrow slots) |
| `holder` | the cutters would fit, but stickout or holder stops them short |
| `leftover` | the sum of the three: what is left on the part |
| `past_flute` | removed, but only with the shank beyond the flutes beside a wall |

`past_flute` is where the shank would have to run against a wall (within a grid
step or two) below the flutes. A cutter with clearance beside a deep wall goes
down without rubbing, and only the wall's skin is counted.

A **drill** plunges only, on the axis of a concave cylinder of the body that runs
along the setup and has the drill's diameter (within the grid). Its point angle is
not modelled.

Each figure has places: volume, a point, a box, and the nearest face of the exact
solid. `orientations: true` gives each of the six sides alone and the smallest
sets of sides that leave no undercut, and that leave the least with the cutters.
It chooses none.

## 3. Accuracy

Lengths are good to about one grid step and volumes to about surface area x step.
The default step is a twelfth of the smallest cutter's radius (or the body's
largest side / 200 with no cutter), coarsened so the grid stays under 6 million
cells; it is always reported. A leftover region that is nowhere two cells thick is
not claimed. A cutter under three cells in radius is warned about.

Measured on the owner's Mac (2026-12-19), 6 and 3 mm flat cutters, `+z` and `-z`:
`examples/wall-bracket` bracket 0.7 s (grid 0.32 mm; 6 s with `orientations`),
`examples/gearbox` four bodies 3.2 s (grid 0.13 to 0.30 mm; 18 s with
`orientations`). Against hand-worked answers: square pocket corners (flat
cutter) read 13 % under at the default grid, the floor edges of a ball-cut groove
20 % under, a cutter-wide slot's past-flute skin 7 % under. **Leftovers read low,
never high, in every case tried** (8 to 21 % over grids of 0.1 to 0.25 mm), and a
finer grid does not always help: it also depends on how walls fall on the cells. So
an item that passes by a hair may not; the answer says so in its assumptions.

A check the time limit cut leaves `leftover` an upper bound and `past_flute` no bound
at all; the acceptance kinds read NOT MEASURED wherever that could mislead.

## 4. Limits and what is not built

- 3-axis, setups along the body's own +-x, +-y, +-z. No tilted setup, no 4th or
  5th axis, no T-slot, lollipop or chamfer cutters.
- No fixtures, vice jaws, tabs or table: every setup sees the whole part, and the
  tool can go around it. Other bodies are not obstacles.
- No feeds, speeds, forces, deflection, chatter, time or cost. No toolpaths: the
  answer is what the cutter's shape allows, not what a CAM program would do.
- **G-code simulation is not built** (G0-G3, tool changes, gouges, rapids through
  material). It needs a stated work offset and its own comparison and was left for
  a change of its own; `cnc_map.py`'s height maps are what it would stamp into.
