# Parts that look engineered — design note

Status: **proposal, 2026-11-29. Nothing here is built.** Written for the owner
to answer (section 9) before any code. It builds on two other notes that are
not built either: `ENGINEERING_MCP.md` (interfaces between parts) and
`GENERATIVE.md` §5 (the `stress` query, now part of `ENGINEERING_MCP.md`).

## 0. The question

The owner showed two photographs and asked: "How do we make designs look like
this?"

1. A racing car's front upright, machined from billet aluminium and anodised
   gold, bolted to a carbon-fibre tub. The wishbone and pushrod pickups, the
   hub, the steering arm and a four-piston caliper are all visible.
2. A Formula One upright printed in metal: an open, branching frame between
   the pickups, a lattice brake drum, sensors and their wiring.

Neither looks the way it does by decoration. Every surface on both has an
engineering reason. That is the point this note is built on.

## 1. What is measured today

From exp3 (`benchmark/research/REPORT.md`, 2026-11-27): looks score **1.8 of 5** in every
setup, judged by Sonnet on the owner's rubric (`benchmark/looks.py`), and
**uncalibrated**: the owner has rated 6 of the 30 parts on the rating page,
and calibration needs about 20.

- "Recognisable": 13 to 14 of 20 per setup. "Real features" (bosses, seats,
  access): 0 to 3. "Finished": 0 to 2.
- The judge's words: the gearboxes read "like a generic project box", sealed,
  with no hint of the gears; every shelf bracket is one triangular gusset.
- **Neither the finishing helpers (`finish.py`: `round_edges`,
  `chamfer_edges`, `boss`, `rib`) nor the design-review step (state an intent,
  look, critique) moved the score** (1.8 against 1.9).

So adding finishing touches to the part as it is now built does not work. The
problem is upstream: how the part is conceived.

## 2. Why those parts look the way they do

| | What you see | Where it comes from |
|---|---|---|
| **Load paths** | Material in webs and arms running between the pickups; everything else pocketed or open. | The designer starts from the hardpoints (pickups, bearing bore, steering arm, caliper mounts) and connects them along the forces. Stress analysis says where material does no work, and it goes. |
| **Process** | Machined: flat facets, pocket floors, inside corners rounded to a cutter's radius, spot-faces under bolts, chamfered edges. Printed metal: organic branches, sections that change along their length, lattices. | How the part is made decides what shapes are cheap. The same load paths look completely different made two ways. |
| **Real hardware** | A bolt in every hole, bearings, a circlip groove, a named caliper, a part number engraved on a face, sensor ports. | The part is designed around things that exist. Holes without hardware read as a diagram. |
| **The photograph** | Gold and blue anodising, carbon weave, bead-blasted titanium, studio light, shallow focus. | Materials and lighting, not geometry. Half the impression. |

## 3. Why ours don't

- **The agent starts from a block.** A program makes a box, then cuts holes and
  pockets into it. Nothing in its context says where the loads go, so nothing
  gives it a reason to remove material anywhere in particular.
- **There is no process.** The agent doesn't know whether a part will be
  printed, machined or cast, so it can't use any process's vocabulary, and
  nothing checks a pocket's corners against a cutter or an overhang against a
  printer.
- **Hardware is rarely placed.** `place_part` and the parts library exist; the
  agent leaves holes empty.
- **Everyone sees grey.** The kernel's renderer (`kernel/athena_kernel/render.py`)
  is a small z-buffer rasteriser: flat colour per body, one light, dark edges.
  The app's `PartView.swift` uses SceneKit's Blinn lighting with one colour per
  body. The agent's `look`, the judge and the person all see the same
  diagram-like picture.

## 4. Principles

1. **Looks come from engineering reasons, never decoration.** No operation
   adds a feature "to look better". Each one does a job: carries a load,
   removes material that does no work, seats real hardware, or is how the
   chosen process makes that shape.
2. **The process decides the vocabulary**, and each part has one.
3. **Primitives, not a workflow** (as in `ENGINEERING_MCP.md`): the agent gets
   operations, measurements and pictures; it decides how to use them.
4. **The harness informs, never refuses**: manufacturability findings are
   reported with numbers, not enforced.
5. **Every change is measured** against a calibrated judge, with the checklist
   sheet, `held` and `apart` not allowed to fall.

## 5. The pieces

### 5.1 Calibrate the judge first

Nothing else in this note can be measured until the judge agrees with the
owner. The owner rates about 14 more parts on the rating page; `python3 -m
benchmark.looks calibrate` must report `trusted`. The rubric now says "a real,
well-designed product you could print and use": it assumes printing (section 9,
question 1).

### 5.2 Rendering that shows materials

- **One appearance table** beside `ops.MATERIALS`: each material's colour,
  metalness and roughness, plus finishes (anodised in a named colour,
  bead-blasted, polished, machined, as-printed with layer lines suggested by
  roughness, carbon weave as a texture). `ops.set_material` already records a
  material on each body; a `finish` argument is added.
- **The kernel's renderer** gains what a numpy rasteriser can do cheaply:
  specular highlights by roughness, a simple environment term, ambient
  occlusion from the depth buffer, a soft ground shadow. The views stay the
  same four, so the agent's `look`, the judge and the run logs all improve
  together.
- **The app's part view** moves from Blinn to SceneKit's physically based
  lighting with an environment map, driven by the same table.
- **The control:** the same exp3 parts are judged rendered both ways. If the
  score rises from rendering alone, the judge is judging the picture, and its
  prompt is fixed before anything else is measured.

### 5.3 A process for each part

- `process("cnc_3axis", tool_d_mm=6)`, `process("fdm", nozzle_mm=0.4)`,
  `process("sla")`, `process("metal_am")`, `process("cast", draft_deg=1.5)`, in
  the program, read like `P`. With none stated, `ATHENA.md` decides (a printer
  named there means `fdm`), and otherwise the agent is told no process is set.
- **Operations in each process's vocabulary**, in `finish.py`, each doing a job:
  - `pocket(face, wall, floor, depth)`: removes material inside a face's
    outline, leaving a wall and a floor, inside corners at the tool radius;
  - `web(a, b, t)`: a member of thickness `t` between two hardpoints;
  - `spot_face(hole, d, depth)`: a flat seat under a bolt head;
  - `lighten(face, pattern)`: lightening holes in a web, spaced from its edges.
- **A `manufacture` measurement**, read-only, beside `measure`'s: inside corner
  radii against the tool, pocket depth against the tool's reach, faces a
  3-axis cutter cannot reach from any direction it has, overhangs past the
  printer's angle, walls under the process's minimum. Each finding names the
  face and the number. It never refuses.

### 5.4 Start from the hardpoints

- `hardpoint(name, at, kind, load=None)` in a program: a point or an axis with a
  role (pickup, bore, mount, seat), optionally with the load it carries.
  Members are then built between hardpoints (`web`, `rib`, a lofted arm), and
  `state` lists each hardpoint with what connects to it.
- These are the same records as `ENGINEERING_MCP.md`'s interfaces when another
  part meets them, so one declaration serves both the looks and the
  integration check.
- The hardpoint loads are what `stress` needs as its load case, so declaring
  them once gives the agent both a shape to build and a structure to check.

### 5.5 Hardware in its holes

`check` adds a plain line: the holes that are sized for a fastener and have
none in them ("4 × M5 clearance holes on Upright, no screw placed"). It's
informational only, so a hole meant for a press-fit pin can stay empty.

### 5.6 Where material does no work

With `stress` built (`ENGINEERING_MCP.md`, step 6a), `render` gains a stress
view: the part coloured by von Mises stress under its declared loads. The
agent can see the material that carries little load and pocket it away. This
is what makes a pocket an engineering decision rather than a pattern.

### 5.7 Topology guidance, then lattices

`GENERATIVE.md` stage (c): a picture of where material is needed inside a
design space, as guidance the agent redraws from, never a solid. Lattices like
the brake drum in photo 2 come last: in an exact-surface kernel a fine lattice
is tens of thousands of faces, so it would be a mesh feature that exports only
as STL or 3MF.

## 6. How it is measured

A new experiment on the exp-style runner (`benchmark/experiment.py`), Sonnet
5.5, five runs per cell:

- **Briefs that have loads and hardpoints**: a suspension upright for a small
  robot or kart, a robot arm link with two servo seats, a motor mount, the
  existing `shelf-bracket-load` and `arm-payload`. Each sheet is written
  before any run.
- **Arms, each adding one piece**: the base (today); + rendering; + process and
  its operations; + hardpoints; + the stress view.
- **Scores**: looks (calibrated), the checklist sheet, `held` and `apart`, and
  measured signals extended for this work: material removed against the
  convex hull, pockets per body, the spread of inside corner radii, the share
  of fastener holes with hardware in them.
- A piece is kept only if looks rises and nothing else falls.

## 7. Order

1. Calibrate the judge (the owner's ratings).
2. Rendering (5.2), with the control.
3. Process and its operations, plus the `manufacture` measurement (5.3).
4. Hardpoints (5.4) and the hardware line (5.5).
5. The stress view (5.6), after `stress` itself.
6. Topology guidance; lattices last (5.7).

Steps 2 to 4 don't depend on `ENGINEERING_MCP.md`'s work and could run beside
it, except that hardpoints should share its interface records once those
exist.

## 8. Risks

- **The renderer could fool the judge**: hence the control in 5.2.
- **Operations could become decoration**: pockets everywhere whatever the
  load. The stress view and the measured signals guard against it, and the
  judge's "proportions" mark should catch a part that is all holes.
- **The looks score is one model's opinion** until it is calibrated, and even
  then only on parts like the ones the owner rated.
- **Racing hardware is not the target for a printed hobby part.** The process
  decides what "looks right" means: a very good printed part, not an imitation
  of a five-axis titanium upright.

## 9. Questions for the owner

1. **The rubric** says "a real, well-designed product you could print and use".
   Make it process-aware ("...made the way it says it is made"), or keep it
   about printed parts?
2. **Ratings**: will you rate about 14 more parts so the judge can be
   calibrated? Nothing in this note can be measured until then.
3. **Processes first**: FDM printing and 3-axis CNC, then the rest?
4. **Rendering in the app too**, or only in the kernel's pictures (which the
   agent and the judge see) to start with?
