# Parts library — design note

Status: **second slice built** (see "Step 2 done" and "Step 3 done" at the end); the
rest is proposal. Specifies `FRONTIER.md` §6.9 (Linear MAX-22). Read §6.9 and
`CAD_BACKEND.md` first. Section 9 was answered with this note's own
recommended defaults.

No dimension in this note comes from memory. Where a part is named, its
values are to be **read from the source listed and recorded with that
source**; nothing below is a value.

## 1. What exists

`agents/design_knowledge.py`: `BOARDS` (5 `Board`s: footprint, hole centres,
screw, `ports` as `(connector, edge, along)`) and `CONNECTORS` (11 `Connector`s:
`min_mm`, `size_mm`, `above_board_mm`, `entry`, `round`). Numbers only. Readers:
`design_checks.py`, `plan_repair.py` (`_board_case_layout`, being removed under
`OBJECT_TOOLS.md` step 1 — not touched here), `pipeline.py`,
`web_facts.py`, `agents/requirementsAgent.py`, `tests/test_design_checks.py`.

## 2. The entry format

One entry = one purchasable part at one revision. Plain data (JSON), no code,
so users can add one and a test can read it without importing anything.

```
id            "rpi-5-b"                  stable, never reused
name, aliases ["Raspberry Pi 5", "Pi 5"] aliases replace the BOARDS regex
category      board | device | connector | fastener | motion | power | interface | structure
revision      "Rev 1.0", variants: ["4GB","8GB"]  (variants sharing a body share an entry)
body          the simplified solid, as a list of primitives (section 4)
params        {name: {value, tol:[-a,+b], unit, source:[ids], status}}
interfaces    [ {name, kind, ...} ]       section 2.1
keepouts      [ {name, box|cyl, why, params-ref} ]
sources       {id: {kind, title, url, retrieved, licence, pages}}
status        per value: verified | single-source | measured | outcome-corrected
notes         human text, never used by checks
```

Everything is in the **part's own frame**: origin and axes stated by the
entry (a board's corner where X and Y edges meet, as `Board` does today),
millimetres, right-handed.

### 2.1 Interfaces

| kind | fields |
|---|---|
| `hole` | position, diameter, thread (`M2.5`), through/blind depth, side |
| `port` | position, facing (`+x`… in part frame), `connector` (a `CONNECTORS` id or inline), **plug envelope** (box/cyl the plug+overmould occupies) and cable-exit direction |
| `button` | position, travel, pressing direction, finger keep-out |
| `shaft` / `bore` | axis, diameter + tol, length, flat/key if any |
| `face` | named mating face (plane + extent) for mates |
| `seat` | where the part rests (a board's underside on posts), with the supported area |

Each interface has a `frame` (origin + axis) so `place(..., mate=)` can align
frames rather than recompute positions.

### 2.2 Keep-outs

Solids that must stay empty when the part is *used*: plug overmould, cable
bend radius (from the cable's rule, a named param), finger reach for a button,
airflow in front of a heatsink. Each has a `why` the user is shown when a
check fails.

## 3. Where entries live

`parts/` at the repo root: `parts/<category>/<id>.json`, plus
`parts/sources.json` (the source table, one place per source so a licence is
recorded once) and `parts/README.md`. Loaded by `parts_library.py` (new, no
model, no kernel — like `design_checks.py`). Users' own parts: a project's
`parts/` folder, same format, private; merged over the built-in set at load,
never shared without consent (section 9, Q5).

Built-in entries ship as data in the repo. Whether the library is
redistributed with Intuition CAD.app depends on source licences (section 7); an entry
whose licence forbids redistribution is **not committed** — only a pointer and
the measured values we are entitled to hold.

## 4. Building a solid and testing it against itself

`kernel/athena_kernel/parts.py` (new) builds `body` on the kernel from
primitives already in `ops.py`/`model.py` (box, cylinder, cut, union, fillet):
the body is data, the build is generic — **no per-part code**.

Test for every entry, run on the real kernel (`tests/test_parts_library.py`,
SKIPs without a kernel like the other kernel tests; a no-kernel layer checks the
schema, references and arithmetic):

1. Schema valid; every value has ≥1 source; every `verified` has ≥2
   *independent* source kinds or `measured`.
2. Built solid is valid, one body, bbox equals the stated size parameters
   within the stated tolerance (via `model.bbox`, not `Shape.BoundBox`).
3. Every `hole` goes into material and its axis meets the solid; diameter
   read back from the cylindrical face equals the stated value.
4. Every `port` sits on a face of the solid, faces outward along its stated
   direction, and its envelope contains the connector's `min_mm`.
5. Keep-outs do not intersect the body except where the entry says so.
6. Mate frames: placing a part by each of its own mates puts frames
   coincident (round-trip).

Deliberately broken fixtures (a hole off the board, a port on the wrong edge,
a size 0.5 mm wrong) must each fail — run with the break in place and the
verdict read, per project rule.

## 5. The tools

**`part(query)`** — matches aliases/category/name (no model; token match, then
ranked). Returns, as numbers: params with tolerance, interfaces (named, in the
part frame), keep-outs, per-value sources and status, revision. More than one
match returns the candidates and asks, never picks silently between
revisions (a Pi 5 is not a Pi 4). No match says so, and the lead offers
research (`web_facts.py`), whose output is a *proposed* entry, never verified.

**`place(part, at, mate, as)`** — builds the solid on the kernel and puts it in
the design as a **reference** (for fit, not exported) or a **component**
(bill of materials). `mate` is a list of `(part_interface, target_selector)`
pairs using the core selectors (§6.7): "board `seat` on these posts", "screw
`shank` into this boss `hole`". Placement is a rigid transform solved from the
frames; an over/under-constrained mate fails with the reason. Placement is a
recipe action, so rewind/amend replay it (`REWIND.md`) with no model.

**`fit` against placed parts** adds, per placed part: interference volume with
the design (boolean, non-zero ⇒ finding); minimum clearance to each wall;
keep-out intersection (finding naming the keep-out and its `why`); for each
port, whether a cut/opening in the design contains the plug envelope (access);
for each button, a path of finger keep-out clear of material; for each screw, a
hole-engagement depth against the stated minimum. All are boolean/distance
queries on the kernel — arithmetic, no model.

**Interfaces drive features**: an `opening_for(part, port, clearance)`
helper emits the cut from the plug envelope plus a clearance on the face the
port points through — `_board_case_layout`'s idea, written once, from data.

## 6. Migrating `BOARDS` and `CONNECTORS`

Without breaking any check, in order, tests green at each commit:

1. Add the loader and schema with **no entries**; nothing else changes.
2. Add `parts/connector/*.json` and `parts/board/*.json` generated *from the
   existing tables* so values are identical and sources are the ones the code
   comments already cite (Raspberry Pi mechanical drawings), status
   `single-source` until re-checked against a second source.
3. Add a **equivalence test**: for every `BOARDS`/`CONNECTORS` entry the
   library gives identical numbers (size, holes, ports, min/size/above_board).
4. Make `BOARDS`/`CONNECTORS` *derived views* over the library
   (`Board`/`Connector` built from entries), keeping the dataclass shapes and
   `find_board`. Existing callers and `test_design_checks` untouched; the
   prose rendered into agent prompts still comes from the same objects.
5. Only then add new parts (section 7) and move readers off the old names, one
   at a time. `_board_case_layout` is left alone; when `OBJECT_TOOLS.md` step 1
   removes it the library is already what replaces it.

Mutation checks: change one hole in an entry and show both the equivalence test
and `test_design_checks` fail.

## 7. First categories and first ~10 parts

Order: **fasteners and connectors first**, boards second (open question Q1) —
fasteners are defined by standards (no vendor licence problem, every design with
screws needs them), and connectors are already half-present.

| # | Part | Category | Source to read values from | Licence note (to confirm before commit) |
|---|---|---|---|---|
| 1 | ISO 4762 socket head cap screw, M2–M8 | fastener | ISO 4762 (dimensions) | Standard text is copyrighted; the dimensions as facts may be recorded with citation, the text not reproduced. Cross-check ASME/DIN equivalents for a second source |
| 2 | ISO 4032 hex nut M2–M8 | fastener | ISO 4032 | as above |
| 3 | ISO 7089/7380 washers, ISO 7380 button head | fastener | ISO 7089, ISO 7380 | as above |
| 4 | Clearance and tap hole sizes (ISO 273, ISO 261 pitch) | fastener | ISO 273, ISO 724 | as above |
| 5 | Heat-set insert, one family (e.g. M3) | fastener | one manufacturer's published drawing | datasheets usually free to read, redistribution unclear — **ask Q4** |
| 6 | USB-C receptacle + plug envelope | connector | USB-IF USB Type-C spec (mechanical) | free download, but the spec's licence limits reuse; record measured dimensions with citation only |
| 7 | USB-A, micro-USB, HDMI types A/D | connector | USB-IF; HDMI Licensing spec | HDMI spec is not freely available — use a manufacturer connector drawing, or measure |
| 8 | Raspberry Pi 5 | board | Raspberry Pi mechanical drawing (datasheets.raspberrypi.com) | licence of the drawing unstated here; **to check**; second source: measure a board |
| 9 | Raspberry Pi 4 B | board | same | same |
| 10 | Arduino Uno R3 | board | Arduino's published datasheet/CAD page | Arduino hardware docs are published under Creative Commons; **check exact CC variant and its attribution/share-alike terms** |
| 11 | NEMA 17 stepper (mounting face, shaft) | motion | NEMA ICS 16 / a manufacturer drawing | NEMA standard is paywalled; use manufacturer drawing |
| 12 | 608 bearing | motion | ISO 15 (bearing boundary dimensions) | standard, facts only |
| 13 | 18650 cell | power | IEC 61960 / cell datasheet | datasheet; confirm |

(11–13 stretch; ~10 are 1–10.) Phones are deliberately **not** first: they are
the case that went wrong, their drawings are manufacturers' design guidelines
with restrictive terms, and measured entries need calipers — the user's call
(Q3).

Rule for every row: the value is **read from the document in front of us**
(or measured) when the entry is written; the source id, page and retrieval
date go in `sources`; if the licence forbids keeping the number in the repo,
the entry is not committed.

## 8. Tests (summary)

- `test_parts_library` (kernel): section 4, plus equivalence (section 6) and
  mutation fixtures that must fail.
- `test_parts_schema` (no kernel): every value sourced, status rules, aliases
  unambiguous (no query hits two entries unintentionally), no licence-restricted
  field present.
- `test_parts_tools`: `part`/`place` with scripted calls; `fit` findings on a
  deliberately wrong case (port outside opening, hole misaligned).
- `test_contracts`: prompts that mention `part`/`place` agree with
  `AGENT_TOOL_SPECS`; this note's figures if backticked.
- Live check on the kernel: place a real entry on posts in a case, run `fit`,
  break a dimension on purpose and see it caught.

## 9. Open questions (need answers before step 2)

1. **First categories**: fasteners + connectors first (recommended), or boards
   and devices as FRONTIER open question 10 suggests?
2. **Entry format**: JSON files in `parts/` (recommended, user-editable) or
   Python like `BOARDS`?
3. **Phones/devices**: out of the first batch (recommended) until a measuring
   workflow exists?
4. **Licences**: may we record numbers read from manufacturer drawings whose
   terms say nothing about redistribution, if cited? My default is no — such
   values are held only after being re-measured, or the entry waits.
5. **User parts**: private by default as the plan says; any sharing is out of
   scope for the first version?
6. **Verification bar**: is "two independent source kinds" enough for
   `verified`, or must a purchased part be measured at least once?
7. **Kernel dependency**: library data loads without the kernel (recommended);
   solids are built on demand and cached. OK?
8. **`Board`/`Connector` dataclasses**: keep as views (recommended) or retire at
   the end of migration?

## Step 2 done: the loader, the validator, `part(query)` and the first entries

What exists (MAX-22 is not finished; `place`, `fit`, mates, solids, boards,
phones, the `BOARDS` / `CONNECTORS` migration and any UI are not built):

- `parts_library.py`: the entry schema of section 2 as JSON (params with
  `tol`, per-value `source` and `status`, aliases, revision, variants;
  `interfaces` and `keepouts` are in the schema and checked when present, no
  entry uses them yet), the loader for `parts/**/*.json` with a project's own
  `parts/` merged over it, the validator, and the lookup. No kernel, no model,
  no network: it imports only the standard library.
- `parts/sources.json` (10 sources, each with kind, publisher, URL, retrieval
  date, page and a redistribution note) and `parts/fastener/` (33 entries).
  `parts/README.md` is the contributor's page.
- `part(query)`: tokens of the query against each entry's id, name and
  aliases; a name the query equals scores highest, then a name the query
  contains in full, then word overlap. A word with a digit in it (a size, a
  standard number, a revision) must appear in the entry, so an M7 nut is not
  answered with an M6. One match returns its numbers with tolerance, status,
  source ids, then each source's kind, URL and retrieval date; several return
  the candidates and ask; none says so, names the nearest parts as *not*
  matches, and offers `research` (the one agent, which has none, is told to ask
  the user or state an assumption). `python3 parts_library.py "M3 hex nut"`
  prints the reply; with no argument it validates the library.
- The tool, read-only, in two places: the lead's cheap tool `part`
  (`AGENT_TOOL_SPECS`, `LEAD_CHEAP_TOOLS`, the prompt, one branch in the lead
  loop), and the one agent's `part` tool (`one_agent.tools()`, `_Run.part`, one
  line in its system prompt). Both call `parts_library.part`, with the project
  folder the app set, so a project's own parts answer for that project only.
- `tests/test_parts_schema.py` (every rule has a fixture that breaks only that
  rule; the shipped numbers checked against themselves) and
  `tests/test_parts_tools.py` (the lookup, the reply, the lead and the one
  agent). Each rule was broken on purpose in a scratch copy: 30 mutations, all
  failed a test.

### The entries (section 7, rows 1 to 4)

Every number was parsed from a page fetched on 2026-10-28 and, where two
sources of different kinds were read, cross-checked by a script before it was
written; a mismatch stopped the script.

| Row | Entries | Sources read |
|---|---|---|
| 1 ISO 4762, M2 to M8 | 7: thread, pitch, head diameter and height, socket size and depth, with tolerances | fasten.it (reference table) and TorqBolt (manufacturer catalogue); `verified` |
| 2 ISO 4032, M2 to M8 | 7: thread, pitch, across flats, across corners, thickness | the same two kinds; `verified` |
| 3 ISO 7089 washers, M2 to M8 | 7: bore, outside diameter, thickness | the same two kinds; `verified` |
| 3 ISO 7380-1 button head, M3 to M8 | 5 (the table starts at M3) | fasten.it and a distributor's catalogue page (TDM), read off the rendered PDF; `verified` except pitch and tolerances, which only fasten.it gives |
| 4 ISO 273 clearance holes and tap drills, M2 to M8 | 7: fine, medium and coarse clearance, tap drill | the standard itself, as the identical Indian Standard IS 1821:1987 (law.resource.org), read off the rendered page, and Optimas's table; the tap drill is `thread_dia - pitch` and matches Optimas's printed value |

What the sources disagreed on, kept rather than smoothed:

- **ISO 4032 M6 thickness is not recorded.** fasten.it (2013 edition) prints
  5 max / 4.7 min and TorqBolt 5.2 max / 4.9 min; the entry's note carries both
  and says no third source was read. The M5 maximum agrees (4.7) and is kept
  without a tolerance, because the minima differ (4.4 and 4.5).
- **ISO 4762 M2.5 head height:** fasten.it prints a minimum of 2.66 above the
  2.5 maximum, plainly a typo; the tolerance comes from TorqBolt alone
  (`tol_source`).
- Engineers Edge also lists ISO 4762. It answered 403 "banned" to the next
  request and its site terms forbid copying, so none of it is used or cited.
- Optimas and Accu Components answered a browser-like fetch with 403; those
  pages were not retried with a disguised client. Optimas was read through the
  project's own `research.fetch`. Accu was not used.

### The defaults taken for section 9

1. **First categories:** fasteners first (done here), connectors next, boards
   after. No connector or board entry yet.
2. **Format:** JSON files in `parts/`.
3. **Phones and devices:** none.
4. **Licences:** a source whose terms say nothing about redistribution
   (`unstated`) or forbid it cannot be cited: the validator refuses the value,
   so that entry waits. The built-in sources are tables of standard dimensions,
   recorded as facts with the citation, none of the page's text reproduced
   (the note's row 1). Whether that reading is right for each site is the
   owner's to confirm; the heat-set insert (row 5) and every other
   manufacturer-drawing row stay unbuilt.
5. **User parts:** private. A project's own `parts/` folder is read for that
   project only, from inside the folder (symlinks resolved), size-bounded.
6. **`verified`:** two source kinds **and** two publishers (two websites
   reproducing one standard are one kind), or `measured`. A purchased part is
   not required to be measured.
7. **No kernel:** the library loads without it; no solid is built.
8. **`Board` / `Connector`:** untouched.

Added to section 2 by this slice: `formula` on a derived value, `tol_source`
for a tolerance read from fewer sources than its value, and the source fields
`publisher` and `redistribution` (the validator needs both for the two rules
above).

### Not done / not verified

- No solid, `place`, `fit`, mates, `opening_for`, interface or keep-out entry,
  connector, board, phone, motion or power entry, and no migration of `BOARDS`
  / `CONNECTORS`; `DESIGN_FILES.md` does not record which library entries a
  design used.
- ISO 7380-1 M2 and M2.5, the heat-set insert (row 5) and ISO 4033, 4017 and
  other standards are not entered.
- The standards' text was not read for rows 1 to 3 (the standards are
  paywalled): the values are two secondary reproductions that agree, and the
  edition is as dated by fasten.it. Only ISO 273 was read in a standard's own
  words (through its identical national adoption).
- DIN 912 is not an alias of ISO 4762: no page read here states they are
  identical.
- The lookup has not been run by a live model. Whether the lead chooses
  `part` over `research` for a screw is untested; the tests script the lead.
- The licence reading in default 4 is mine, not a lawyer's.


## Step 3 done: `place_part` and `fit`, for the fasteners

What exists (MAX-22 is still not finished; boards, connectors, phones, keep-outs,
`opening_for`, heat-set inserts, project-private parts in `place_part` and any UI
are not built):

- **Interfaces and a solid, as data, on 20 fastener entries.** ISO 4762 screws (7),
  ISO 4032 nuts (6 of 7) and ISO 7089 washers (7) carry `interfaces` (section 2.1)
  and a `body` (section 4): a short list of `add` / `cut` steps of a cylinder or a
  hex prism along the part's Z. A screw has a `shaft` (`shank`) and a `seat`
  (`head_seat`); a nut and a washer a `bore` and two `seat`s (`seat`, `seat_top`).
  A frame's origin and axis are 0, 1, -1 or the NAME of a parameter, and a size is a
  parameter or a formula over parameters, so an interface or a body holds no number
  of its own: `parts_library.solid_spec` evaluates them. An interface's `status` and
  `source` are those of the values it is made of (the weakest, and their union).
  Where an entry lacks a number the interface or body needs, it is left out: the
  M6 nut (its thickness is not recorded, above) has interfaces but no solid, and
  the ISO 7380-1 button heads have interfaces but no solid, because their domed
  head is not a cylinder and no exact form was read. `validate_entry` checks frames
  (three values, a non-zero axis, names that exist) and bodies (known shapes, sizes
  that resolve, `z1` above `z0`, the first step adds).
- **`place_part`**, a kernel-only catalog action (`kernel/athena_kernel/parts.py`,
  slots `part_id`, `revision`, `result_name`, `mates`, `role`, `length_mm`,
  `spin_deg`). The id and the REVISION are resolved on Intuition CAD's side
  (`fusion_actions._part_spec` -> `parts_library.solid_spec`) into plain numbers and
  handed to the kernel, which holds no library: so a recipe step naming a revision
  the library no longer has fails its replay at render, as `place_part (recipe step
  N): 'iso-4762-m3' is not at revision ...`, with the revision it has. The solid is
  built from those numbers in the part's own frame (cached by its steps; its box is
  checked against the arithmetic of the steps) and kept as the body's `Placement`,
  so a later move of the body keeps the frames right. A mate is
  `interface=Body:selector` (a new slot kind, `line`): a `seat` goes against ONE
  planar face, a `shaft` or `bore` against ONE cylindrical face (a hole, a pin, a
  placed screw's shank), by any selector of `pick.py`. The placement is a rigid
  transform solved from the frames (the seat's outward normal opposite the face's,
  the part's axis onto the cylinder's, the seat's plane onto the face) and checked
  after: every mated frame is measured where its mate says. One seat and one axis fix
  it; what is left is a spin about the axis (`spin_deg`). Refused, with the reason and
  nothing changed: a seat alone (where on the face?), an axis alone (how far, which
  way?), two seats, two axes, an axis that is not square to the seat's face (the
  angle is named), a selector that matches none or several faces, a seat on a round
  face, an axis against a flat one, a name in use, an interface the part lacks.
  `role` is `reference` (for fit; left out of an export unless asked for by name) or
  `component`. The body carries a `placed` stamp (id, revision, role, the interface
  frames, the mates), and the state lists `placed` on such a body.
- **`fit`**, a kernel measurement beside the other five (`measure.fit`, so
  `llm.measure("fit", body=...)`; reads and writes nothing): the volume the part
  shares with every other body (each a finding, with the volume), the gap to the
  bodies it does not touch and the bodies it rests against, for an axis mate the gap
  all round (`axis_gap_mm`, the hole's radius less the shank's; negative is an
  overlap) and, for a screw, `engagement_mm`: the length of its shank that lies
  inside the face it was mated to, read AGAIN from the design as it is now, against
  `min_engagement_mm`; `min_clearance_mm` is held against both gaps. It returns
  `fits`, `findings` and a sentence.
- **The one agent** reaches `fit` the way it reaches `clearance`: as an acceptance
  item (`kind: fit`, fields `body`, `min_engagement_mm`, `min_clearance_mm`), so
  `done` is refused while a placed part does not fit. The lead and the one agent get
  `place_part` through the catalog like any action. Nothing else in the prompts.
- Tests: `tests/test_kernel_parts.py` (real kernel; volumes and boxes against
  arithmetic; an M3 screw, washer and nut on a plate with a Ø3.4 hole fit with 5 mm
  of engagement and 0.2 mm all round; a Ø2.5 hole overlaps by 10.80 mm3 and `fit`
  says so; 14 bad mates each refused with the design's fingerprint and log
  unchanged; reference not exported; a hand-changed parameter moves the screw with
  its plate through `rewind`, undo puts it back; a missing revision and a missing
  entry fail the replay naming step 4), `test_parts_schema` (the frame and body
  rules, each broken on purpose, and `solid_spec`), `test_acceptance` (`fit` item).
  Each new check was broken on purpose; see the PR for the mutations and which
  caught.

### Not done / not verified (step 3)

- **A screw in a tapped hole reads as an overlap.** The helix is not modelled, so a
  M3 screw in the 2.5 tap drill overlaps by the thread's volume, as it should not.
  `fit` has no thread-aware mode; it says what it measures.
- **The solids are simple.** A thread is a plain cylinder of the major diameter, a
  hex nut is a hexagon with a plain bore, a socket is a hexagonal prism of the
  minimum depth; no chamfer, no under-head fillet, no domed button head. Heads and
  nuts are the standards' MAXIMA (the entries' `value`); a part at its minimum size
  is smaller.
- **Project-private parts cannot be placed** (the render resolves against the
  built-in library; the project folder is not known there). The lookup `part`
  reads them.
- **A placed part is a body.** The checks that count bodies or read each body's
  shape (`design_checks`, `bodies` acceptance items) see a reference screw as
  another body; `bodies` items should name what they count.
- **Mates are fasteners' mates**: a seat and one axis, parallel in the part. A
  `hole`, `port`, `face` or `button` interface cannot be mated; a part whose seat
  and axis are not parallel is refused. No `at` position without a mate; no mate to
  a point or an edge; the spin of a hex nut is `spin_deg` only, never a flat
  aligned to a neighbour.
- A body filed in a part (`make_component`) is placed in the world frame by its
  mates, which the kernel reads in the world; not exercised.
- A `transform` of a placed body keeps the placement (tested only by reading the
  frames, not by a test that moves a placed part and fits it again); a boolean on a
  placed body (a cut in a screw) resets its placement and `fit` would read the
  frames wrong. Neither is guarded.
- **Not live-tested with a model**: the tests script the catalog calls. Whether the
  lead or the one agent writes a correct `mates` line (the grammar is two selectors
  in one string) is untested.
- The Fusion backend has none of this (frozen, `kernel_only`).


## Step 4: populating, family by family

The library grows by families added in parallel, so nothing a family adds is
shared with another family's change:

- **Entries** go in `parts/<category>/<id>.json` as before.
- **Sources go inline**, in the entry's own `sources` object (the loader
  already reads it, `validate_entry` checks it like `sources.json`), never in
  `parts/sources.json`. A source cited by several entries of one family is
  repeated in each, and the copies must be IDENTICAL. A copy that differs in
  anything (another page, another date, another title) is reported as a
  problem naming the id and the file, and the first copy is kept: give the
  new one its own id. The first merge of all the families found eight entries
  whose source id, as loaded, named another page (six ruthex inserts, a
  Kingbright LED, the SG90) and eight `sources.json` ids re-read under their
  old id on a later date: first-wins had hidden all of them. The same holds for a project's own
  `sources.json`: it cannot quietly redefine a built-in source.
- A `proposed` entry may leave out `params`, `interfaces` and `keepouts`
  entirely; every whole-library check reads them with a default.
- **Each family has a note**, `parts/notes/<family>.md`: what was entered, the
  sources read and when, what the sources disagreed on, what was not entered and
  why. This section is not edited per family.
- **Each family has its own test**, `tests/test_parts_<family>.py` (no kernel:
  the family's numbers checked against themselves and a few pinned by hand, its
  queries found, a neighbouring size not entered answering none), and
  `tests/test_kernel_parts_<family>.py` when any of its entries has a `body`.
- `test_parts_schema` and `test_parts_tools` hold their counts and lookups over
  the first slice's 33 entries only; every whole-library rule (each alias finds
  its own entry, every source cited, an ISO retrieval date, `facts` or
  `permitted`) still covers every family.
- **Aliases carry the family**: the standard number or the family word, as in
  "M3 ISO 4026 set screw", never a bare "M3 screw", so two families never claim
  one alias.
- A manufacturer's catalogue or datasheet table is a source of kind
  `manufacturer-catalogue` / `manufacturer-drawing` recorded as `facts` (the
  owner's answer to Q4 for this step, 2026-11-07). A part whose only source
  states no terms or forbids reuse is entered `"status": "proposed"`, with no
  numbers.
