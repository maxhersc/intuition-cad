# The benchmark's instruments — design note

*For MAX-39 and MAX-40. `FRONTIER.md` §4 is the plan this serves; this note
covers only the parts that are code: the acceptance-sheet format, the scorer,
the ledger's `condition` column and condition K's bare-kernel MCP. The briefs
and their real sheets are MAX-38 and are not written here.*

## 1. What gets scored, and from what

**One input for every condition: a STEP file of the finished part.** Condition
A builds in Fusion and K, B and B2 build on the kernel, so the only artefact
they share is an exported solid. K, B and B2 export with the kernel's own
`export` request; A exports from Fusion. An edit brief is scored from two
STEPs: the starting part and the result.

**The scorer is two files and shares no code with Athena's judgement:**

- `benchmark/scorer.py` reads a sheet, validates it, and runs the measuring
  script in a *fresh one-shot `freecadcmd` process* with its own settings
  folder. It imports the standard library and `kernel_client.find_kernel`
  (to locate the binary). Nothing else from Athena.
- `benchmark/measure.py` runs inside that process and uses only FreeCAD's own
  `Part` API on `Part.read(step)`. It never loads `kernel/athena_kernel`, so
  neither Athena's operations nor its state export (which computes things the
  checks read: overhangs, tangent edges, footprints) are involved.

`test_contracts` gets one more pin: neither file imports `design_checks`,
`agents`, `pipeline`, `fusion_actions`, `plan_repair` or `athena_kernel`.

Measured on the Pi 5 STEP below: reading it takes 0.02 s, a point-in-solid
test 0.6 ms and a line-against-solid intersection 2 ms. The ray-based kinds
below are affordable at a 1–2 mm grid.

## 2. The acceptance sheet

One JSON file per brief, `benchmark/sheets/<brief>.json`. The worked example
lives in `benchmark/sheets/examples/pi5-case.json` so it cannot be mistaken
for a benchmark brief.

```json
{
  "schema": 1,
  "brief": "pi5-case",
  "kind": "new",
  "frame": ["longest", "middle", "shortest"],
  "bodies": {
    "case": {"by": "volume", "rank": 1},
    "lid":  {"by": "volume", "rank": 2}
  },
  "items": [
    {"id": "outer-size", "says": "about 92 x 62 x 28 mm overall",
     "kind": "size", "body": "all", "mm": [92, 62, 28], "tol_mm": 4}
  ]
}
```

- **4–8 items**, each with an `id`, `says` (the plain-words line a person
  reads, as §4.4 asks) and a `kind` with its numbers. The validator refuses a
  sheet outside 4–8, an unknown kind, or a missing number.
- **Bodies are chosen by geometry, never by name.** Names come from whoever
  built the part, so a sheet that said `"Lid"` would fail every condition that
  called it something else. A selector is `"all"` (every solid as one) or
  `{"by": "volume" | "zmax" | "zmin", "rank": n}`.
- **Faces are named by axis**: `+X -X +Y -Y +Z -Z`, the outermost side of the
  chosen body in that direction. `"X"` means *either* `+X` or `-X`, for the
  sheets whose brief does not say which side (a Pi 5 brief says "the ports",
  not "the ports on +Y").
- **`frame`** fixes axis order without fixing orientation: the part is turned,
  by right angles only, so its longest extent is X, then Y, then Z. A model
  that built the case standing on its end is still measured as a case.
  `"as_built"` turns it off. Position never matters: everything is measured
  from the part's own bounding box.

## 3. The measurement kinds

Every item's result is `pass`, `fail`, or **`could_not_measure`** with the
reason, never folded into fail (the D0 rule). A sheet passes only when every
item passes, so an unmeasurable item still stops a pass. Each result carries
the numbers it measured, so a failure says by how much.

| kind | numbers | how it is measured |
|---|---|---|
| `size` | `mm: [x, y, z]`, `tol_mm` (one or per axis) | the exact bounding box (`optimalBoundingBox`; the loose one is wrong on curved faces) of the selected body, in the sheet's frame |
| `count` | `of: bodies \| holes \| openings`, then `equals` or `min`/`max`, and filters | **bodies**: solids above `min_volume_mm3` (default 1). **holes**: round holes — cylindrical faces whose axis lies outside the material, grouped by axis line, kept when they cover ≥ 270° (so a fillet is not a hole), filtered by `diameter_mm: [lo, hi]` and `axis`. **openings**: through-openings on a `face`, below |
| `on_face` | `face`, `feature: opening \| hole`, `min_mm: [w, h]`, optional `at_mm: [u, v]` and `tol_mm` | an opening (or hole) of at least that size on that face, and, when given, centred within `tol_mm` of `at_mm` from the face's centre |
| `clearance` | `box_mm: [x, y, z]`, `body`, `gap_mm: {"+X": [lo, hi], ...}`, optional `against` | a reference box (the board, the phone) is lowered into `body` from above until it touches, slid in X and Y until opposite gaps are equal (a loose part can move), then each listed side's gap is read. `against` (for example `"all"`, with the lid on) measures the gaps against other bodies than the one it was placed in. Fails if the box intersects, or comes to rest above the walls |
| `min_wall` | `min_mm`, `axes` (default X Y Z), `grid_mm` (default 2) | rays along each axis on a grid; every stretch of a ray inside the material is a wall crossing, kept only when both ends leave through a face within 30° of square to the ray (a ray grazing a fillet or a hole's tangent is not a thin wall). The thinnest kept crossing, and where it is |
| `interference` | `a`, `b`, `max_mm3` | volume of the intersection of two bodies: "the lid closes" without it passing through the case |
| `unchanged` | `before` (the starting STEP), `except` (boxes in the starting part's frame), `tol_mm3`, `size_tol_mm` | edit briefs only: the volume of the symmetric difference of before and after, outside the edited region, is at most `tol_mm3`; the overall size is unchanged within `size_tol_mm`. An edit sheet also names `base_sheet`, and every item of the starting part's sheet is scored again (§4.7: "nothing else changed") |

**Openings** are found by casting rays along the face's inward normal over a
1 mm grid of the face. A cell is open when the ray meets no material within
`depth_mm` (default 5) of the outer face. Open cells are joined into
connected regions; a region touching the grid's side or bottom border is the
air beside a rounded corner, not an opening, and is dropped. A notch that runs
up to the top edge (a case whose lid is separate) is kept. Each opening has a
size and a centre, which is what `on_face` and the filters read. `min_mm`
drops slivers.

`interference` and `on_face` go one beyond the list in MAX-39: "the lid
closes" is §4.4's own example and needs the first; "a feature on a named
face" needs a position as well as a count, which is the second.

## 4. The worked example: the Pi 5 case

From the saved session `process-89322-1791950686`: a 92 × 62 × 28 mm case,
base 23 974 mm³ and lid 11 602 mm³, ports cut in `+X` (Ethernet, two USB-A
stacks) and `-Y` (USB-C, two micro-HDMI), four standoffs, a GPIO slot in the
lid. Its replay on the kernel took 3.9 s with no model. The example sheet has
seven items: overall size, two bodies, the board (85 × 56 × 17.6 mm) fits
with 0.5–3 mm side gaps and clears the lid, three openings on a long side,
three on a short side, a slot in the top, minimum wall ≥ 1.2 mm, and the lid
does not intersect the case. Each number is written from the brief and the
board's drawing, not read off this build, and the PR reports what the build
scored, including any item it fails.

## 5. The ledger

- **`condition` is configuration**, so it goes in `config` beside `model`
  (which is already recorded per run there, from `llm.MODEL`, at record
  time). Being configuration is what makes the grouped table split A from K.
- Values: `A K B B2 D pipeline`. A pipeline run records `pipeline`; a
  benchmark runner passes its own `config` with the condition and model it
  used. `AI_CAD_CONDITION` sets it for a process; a value outside the set is
  recorded as `unknown` rather than refused, since the ledger never raises.
- **An old row reads as `unknown`, never as `pipeline`**, even though every
  old row was a pipeline run. `normalised` recovers `provider` and `cad`
  because their old values were certain; this one is deliberately not
  recovered, as MAX-40 asks. The cost is that pipeline history sits in an
  `unknown` group of its own.
- `describe` shows `[K]` and so on, and shows `[?]` for unknown.

## 6. Condition K: the bare-kernel MCP

`benchmark/kernel_mcp.py`, a stdio MCP server written against the protocol
directly (JSON-RPC 2.0, one message per line): `initialize`, `tools/list`,
`tools/call`, `ping`. **No new dependency.** The official `mcp` package would
be one, and the protocol surface three tools need is about a hundred lines.

Three tools, over `kernel_client`:

- **`script`**: run Python in the kernel. Returns stdout, the error, and the
  body list.
- **`state`**: bodies (name, volume, exact bounding box, solid or not, face
  and edge counts) and nothing derived: the kernel's full state carries
  Athena's own analysis (overhang, tangent edges, footprints), which a bare
  CAD would not give, so the server passes a fixed subset of it.
- **`render`**: the iso view as an MCP image.

**The one kernel change:** the kernel's script namespace includes Athena's
operations (`ops`, `assembly`, `helpers`), which are the catalog's kernel
half. K must not have them. `execute_script` gains `bare: true`, which runs
the script with `App`, `Part`, `math` and the four body calls the document
needs (`add_body`, `set_body`, `body`, `remove_body`) and nothing else. Every
other caller is unchanged.

Tested by driving the server as a subprocess over stdio against the real
kernel (`tests/_kernel_harness.py`'s skip when none is installed), and
verified from a real MCP client, Claude Code, with `--mcp-config`.

## 7. Commits after approval

1. The sheet format and validator, with the example sheet (no geometry yet).
2. The scorer, one kind per commit with its pass/fail parts, each check
   broken on purpose and its test seen to fail.
3. The ledger's `condition`.
4. `bare` scripts in the kernel, then the MCP server.
5. The Pi 5 example scored on the real replayed build, and the PR's "not
   verified" list.

## 8. Not in this PR

The briefs and their sheets (MAX-38); the runner that runs a brief under a
condition and records it; any blind visual scoring; condition A's Fusion MCP
(third-party); B and B2 (Phase 2).
