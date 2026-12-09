# A print check: the part as the printer will make it — design note

Status: **steps 1 to 3 of section 8 are BUILT (2026-12-04), except the line in
`check`'s unasked facts (that block is on another branch); steps 4 and 5 are
not.** Where the build differs from section 5.1: the two-dimensional geometry is
`shapely`, from the kernel's FreeCAD bundle, because `makeOffset2D` gave wrong
areas on this machine (FreeCAD 1.1.4: 62.9 mm2 for a 0.3 mm ring that should
vanish). What is built, its measured speed and what is not verified are in
`CLAUDE.md` (**Layout**, the print check). The questions in section 10 are still
the owner's. It builds on `kernel/athena_kernel/measure.py`
(`wall_thickness`, sections), `mechanics.py` (`QUERIES`, `stress`),
`acceptance.py`, `project_check.py` (`project.toml`), `PART_KINDS.md` (only
`made` bodies are printed) and `CAD_GUIDE.md` (where real-world limits come
from).

## 0. The question and the short answer

The owner, 2026-12-04: "What if it could have its own slicer for more accurate
simulation?"

Yes, and it answers the gap the overnight quality diagnosis found (section 1).
The proposal is a PRINT CHECK: the CAD kernel slices the part at the person's
own layer height and reports, in numbers and places, what the printer would
make of it: features too thin to print, overhangs, parts with nothing under
them, contact with the bed, material. It produces no G-code, so it is
Intuition CAD's own code and stays closed source. A real slicer (BambuStudio,
OrcaSlicer, PrusaSlicer) can be called later for print time, filament and
supports, as a separate program, the way `gmsh` and `ccx` are; that raises the
same licence decision as they do (section 5). A third step makes the stress
answer know the part was printed (section 6).

Like every check here it informs and never refuses. It applies only to bodies
that are `made` and printed; machined or sheet-metal parts would need checks of
their own.

## 1. Why: what the diagnosis found

`/Users/Shared/athena-bench/quality/DIAGNOSIS.md` (2026-12-04) read 98 runs
and 121 failed scorer items:

- 35 failures were things **never checked**; 18 of them walls never measured.
- 19 were a **real-world fact the model did not know**; 8 of them a wall limit
  chosen too low.
- In the one live comparison, `check` told the model its thinnest walls (0.90
  mm and 1.00 mm, within 0.02 mm of the scorer) and **the model did nothing**:
  the brief stated no minimum, and a number with nothing to compare it to did
  not change a decision.

So measuring the wall more precisely is not enough. What is missing is the
reference: whether 0.9 mm prints on THIS printer. A rule such as "walls are at
least 1.2 mm" would be the kind of narrow rule the owner removed, and would be
wrong for a 0.25 mm nozzle and loose for a 0.8 mm one. A slice against the
person's own settings is a measurement, not a rule: it says "this rib is 0.9
mm; at a 0.4 mm nozzle and the line width you set, it prints as one line, and
the top 3 mm of it as nothing".

## 2. What the print check answers

One query, `simulate("print", {...})` (a `mechanics.QUERIES` entry, so it
needs no new protocol, as `stress` did not), on one body or every `made` body.
Read-only, like every measurement: no document, transaction or history step.

For the part in the orientation it is built in (Z up, the bed at its lowest
point unless `bed_z` is given), sliced at the middle of every layer:

1. **What vanishes or thins.** Regions of a layer narrower than one line width
   (they are not printed, or print as a single line), with their height range,
   area and place. Totalled as the volume that would not be printed.
2. **Perimeters.** For each region, how many perimeter lines fit before the
   walls meet. A wall that gets fewer than the person's perimeter count is
   named with its place.
3. **Overhangs.** Area of each layer that extends beyond the layer below by
   more than the allowed overhang (from the person's overhang angle and layer
   height), with the face it belongs to.
4. **Islands.** Regions of a layer with nothing under them in the layer below:
   they start in mid-air and need support or a different orientation.
5. **Bridges.** Overhanging regions supported at both ends, and their span.
6. **The bed.** Area and shape of the first layer's contact.
7. **Material.** Volume of the part (exact solid), and the volume of the
   regions that would not print.

Each answer carries the settings it used and where each came from, the layer
count, the seconds taken and, if a time limit cut it, which layers were not
read (`cut_short`), as `wall_thickness` does. It states no verdict except
against a limit someone stated (section 4).

**Orientation.** The check reads the part as it stands. It may also be asked
for the six axis orientations and report the same numbers for each, side by
side; it does not choose one. Which way to print is the model's or the
person's decision.

## 3. Inputs: where the printer comes from

Every setting is a stated number with a source, like every other input here:

| Setting | Meaning |
|---|---|
| `nozzle_mm` | nozzle diameter |
| `layer_mm` | layer height |
| `line_width_mm` | extrusion width (defaults to nothing: see below) |
| `perimeters` | perimeter count |
| `overhang_deg` | largest overhang printed without support, from vertical |
| `bridge_mm` | longest bridge printed without support (optional) |

Where they come from, in order:

1. The call's own arguments.
2. A `[print]` table in the project's `project.toml` (the file that already
   holds `[[requirement]]`s), each value with a source tag (`datasheet`,
   `measured`, `brief`, `calculated`, `guess`).
3. Nothing else. `ATHENA.md` is the person's free text and is passed to the
   model as written (`project_rules.py`); it is NOT parsed for numbers, because
   reading "0.4 nozzle" out of prose is a guess. The model may read it and pass
   the numbers as arguments, saying where they came from.

**No setting is written into the code from memory.** A setting not stated is
not invented: the answer says which are missing and which questions it could
therefore not answer (with no line width, items 1 and 2 are NOT MEASURED; with
no overhang angle, item 3 is). A `guess` is used and marked, and an acceptance
item that leans on it can fail but never pass, as elsewhere.

## 4. How it reaches the model

- **The query** above, through `simulate`, which the one agent, the MCP server
  and the agent tree all have.
- **Acceptance kinds** so a person or the model can state a limit and have it
  re-measured at `check`: `print_unprinted` (volume that would not print, at
  most a stated figure), `print_overhang` (unsupported overhang area at most),
  `print_islands` (none, or at most), each with its own `limit_source`. A
  result built on a guessed setting, or cut short, is NOT MEASURED for a pass.
  (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, so a guessed setting or limit is judged both ways and named; a cut slice still cannot pass.)
- **The unasked facts** (`check`'s "MEASURED WITHOUT BEING ASKED", on the
  branch `overnight-quality-2026-12-04`): when `project.toml` has a `[print]`
  table, add one line per made body, "would not print: N mm3 at ...". No
  threshold, no verdict, as that block already works.
- **Text.** The `simulate` help names the query and its inputs. The MCP
  instructions (1,880 of 1,900 characters) get at most a word. No sentence
  says how to design for printing.

Nothing refuses. A design with unprintable features builds, checks and ends as
it does today; the answers just say so.

## 5. How it is built

### 5.1 Our own analysis slicer, in the kernel (first)

FreeCAD already gives what it needs, and the kernel already uses it:
`Shape.slice(normal, d)` returns the section's wires (used in
`measure.py` and `mechanics.py`'s section reading), faces are made from them,
and `makeOffset2D` offsets a face.

- **Section** each layer at its middle height: wires, then faces (outer and
  holes).
- **Vanishing:** offset each layer face inward by half the line width and back
  outward (a morphological opening); what does not come back is narrower than
  one line.
- **Perimeters:** offset inward by successive line widths until the region is
  empty; the count is the number of rings that fit.
- **Overhang and islands:** grow the layer below outward by
  `layer_mm * tan(overhang_deg)`; what of this layer lies outside it overhangs,
  and a region that touches nothing below is an island.
- **Bridges:** an overhanging region whose two opposite ends rest on the layer
  below.

Cost: a 60 mm part at 0.2 mm is 300 sections, each a few boolean and offset
operations. It gets one time limit (like `WALL_SECONDS`) and says what it cut;
results are kept by a hash of the body's exact BREP and the settings (as
`measure._WALLS` and `contact.cached` keep theirs), so a rebuilt design
re-slices only bodies that changed. How fast it is on the benchmark's parts is
**not measured** yet; step 1 measures it first.

It is not a slicer in the printing sense: no infill paths, no seams, no
G-code, no print time. It answers the geometric questions only.

### 5.2 A real slicer, called when one is installed (later)

BambuStudio is installed on this Mac (`/Applications/BambuStudio.app`, seen
2026-12-04); OrcaSlicer and PrusaSlicer are common. Each can slice from the
command line. Run as a separate program on an exported STL or 3MF, with the
person's own printer profile, it would add what 5.1 cannot: print time,
filament length and weight, the support volume it would generate, and its own
warnings.

**Licence:** all three are AGPL-3.0, so this is the same question as `gmsh` and
`ccx` (`GENERATIVE.md` §2.1): running one the person installed themselves is
one thing, shipping it inside `Intuition CAD.app` is the owner's decision.
**Not checked yet:** each slicer's command-line flags, what output it writes
that can be read reliably, and whether its profiles can be found without the
person pointing at them. Those are step 4's first job, from the slicers' own
documentation, not from memory.

## 6. Strength of a printed part

`stress` today assumes one isotropic material and a solid body
(`stress_inputs.py` says so in every answer). A printed part is perimeters,
infill and layers, usually weakest across the layers. The steps, in order of
cost:

1. **Say it.** When a body has print settings, the `stress` answer names the
   build direction and says the result is for a solid, isotropic part, so a
   load across the layers is read with that in mind. Words, no new numbers.
2. **Orthotropic material.** CalculiX can take an orthotropic material
   (engineering constants). The caller states the moduli and Poisson's ratios
   along and across the layers, and strengths across them, each with a
   source; none is in the repository and none is looked up. With them, the
   solve and the safety factor follow the layers. To check before building:
   the exact CalculiX keyword and its ordering, against its manual.
3. **Shell and infill.** Use the perimeter count from section 2 to model the
   walls as solid and the core at an infill's effective stiffness. That needs
   sourced effective properties per infill pattern and density, which do not
   exist here; it is listed so it is not forgotten, and is not proposed now.

## 7. How it is judged

- **Against a real slicer.** On a set of test parts (thin ribs, overhangs at
  several angles, a bridge, a floating island), compare what 5.1 reports with
  what BambuStudio slices with the same settings: what vanishes, where
  supports go. Agreement within one line width and one layer is the bar.
- **Against the scorer.** The benchmark's wall item is a fixed 1.2 mm. With
  the print check, the scorer can also read "unprinted volume" for a stated
  printer, so the two can be compared on the 98 existing runs.
- **Live.** Briefs that state a printer (in `project.toml` or the brief),
  at least 10 runs an arm, with and without the query. "Helps" means fewer
  unprintable features and fewer wall failures at no worse brief score. Five
  runs prove nothing; the last comparison stopped at five.

## 8. Steps (small commits, each with its tests)

1. **Built.** `print_settings` parsing: `[print]` in `project.toml` and call arguments,
   sources, NOT MEASURED for what is missing. No kernel. Pure tests.
2. **Built.** The kernel query: sections, vanishing, perimeters, overhang, islands,
   bridges, bed, material, with a time limit and the cache. Tests on solids
   with known answers (a rib narrower than one line, a 30 and a 60 degree
   overhang, an island, a bridge), and its speed measured on benchmark parts.
3. Acceptance kinds (**built**) and the line in `check`'s unasked facts
   (not built).
4. The real-slicer comparison (section 7) with BambuStudio on this Mac, written
   up before any call to a slicer is added to the product.
5. The `stress` sentence (6.1). Then, only if the owner wants it, 6.2.

## 9. What it deliberately does not do

- Choose an orientation, a printer or settings.
- Fail, refuse or block anything.
- State any printing number itself: every limit is the person's or a source's.
- Replace a slicer for printing.

## 10. Open questions for the owner

1. Start with our own analysis slicer (5.1) and leave real slicers for later?
2. Is `[print]` in `project.toml` the right home for the printer, or should the
   app have a printer setting that writes it?
3. Should the real-slicer call (5.2) ever ship inside the app, given AGPL, or
   only use a slicer the person installed?
4. Is orthotropic stress (6.2) wanted now, knowing every value must be supplied
   with a source?
5. Other processes (CNC, sheet metal, moulding) later, as checks of their own?

## 11. Not verified

- How fast slicing 300 layers with offsets is in this kernel. (Measured since,
  on six benchmark parts: `CLAUDE.md`.)
- That `makeOffset2D` is robust on every section the benchmark's parts give.
  (It was not, and is not used.)
- Any slicer's command-line interface or output format.
- CalculiX's orthotropic keyword as this note describes it.
- That the model acts on the answers: the last comparison showed a measured
  number with no reference was ignored; whether a number WITH the person's
  printer behind it is acted on is the question step 7 answers.
