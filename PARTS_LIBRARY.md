# Parts library — design note

Status: **proposal, nothing built.** Specifies `FRONTIER.md` §6.9 (Linear
MAX-22). Read §6.9 and `CAD_BACKEND.md` first. This note stops for answers
(section 9) before any code.

No dimension in this note comes from memory. Where a part is named, its
values are to be **read from the source listed and recorded with that
source**; nothing below is a value.

## 1. What exists

`agents/design_knowledge.py`: `BOARDS` (5 `Board`s: footprint, hole centres,
screw, `ports` as `(connector, edge, along)`) and `CONNECTORS` (11 `Connector`s:
`min_mm`, `size_mm`, `above_board_mm`, `entry`, `round`). Numbers only. Readers:
`design_checks.py`, `plan_repair.py` (`_board_case_layout`, being removed under
`OBJECT_TOOLS.md` step 1 — not touched here), `pipeline.py`,
`research.py`, `agents/requirementsAgent.py`, `tests/test_design_checks.py`.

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
redistributed with Athena.app depends on source licences (section 7); an entry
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
research (`research.py`), whose output is a *proposed* entry, never verified.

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
