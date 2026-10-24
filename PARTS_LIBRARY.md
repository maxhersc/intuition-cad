# Parts library — design note

Status: **proposal, nothing built.** Specifies `FRONTIER.md` §6.9 (Linear
MAX-22). Read §6.9 and `CAD_BACKEND.md` first. This note stops for answers
(section 9) before any code.

No dimension in this note comes from memory. Where a part is named, its
values are to be **read from the source listed and recorded with that
source**; nothing below is a value.

## 0. Why a library, and what goes in it

Evidence of the failure: the iPhone case went wrong on dimensions read off the
web; a live Pi 5 case guessed its standoffs on four runs; an RJ45 opening was
cut at the wrong size. Each needed an exact value the model does not hold and
research cannot reliably read, and a wrong value is a part that does not fit.

**The test for an entry: a bought component that sits inside the design and
that the agent would not design itself.** Motors, batteries and holders,
boards (Raspberry Pi, Arduino), bearings, switches, display modules,
connector modules. A part is admitted only with a body and interfaces that
`place` can mate; a list of facts is not an entry (the agent can research
facts, via `research.py`).

Out of scope:
- Things the agent designs (brackets, cases, gears).
- Phones and other devices (decided: left out of the first version).
- Fasteners: bought, but their geometry follows a standard formula, so they are
  a later *generated* part category, not a first-batch entry.

Counter-case, kept honest: better research might fix some of this more cheaply,
and only the Pi cases have been fixed so far (by `BOARDS`, now being removed).
The library earns its place only for parts that are common and exact-or-it-fails.
An evidence pass over the benchmark briefs and run logs (which failures traced
to a part's dimensions) should confirm the first batch before any entry is
written.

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

Scope per section 0: bought components placed inside a design. Fasteners and
phones are not in the first batch. Values are **read from the source when the
entry is written**, never from memory; licence checked per source first.

| # | Part | Category | Source to read values from | Licence note (to confirm) |
|---|---|---|---|---|
| 1 | Raspberry Pi 5 | board | Raspberry Pi mechanical drawing (datasheets.raspberrypi.com) | terms unchecked; second source: measure a board |
| 2 | Raspberry Pi 4 B | board | same | same |
| 3 | Arduino Uno R3 | board | Arduino's published documentation | Arduino hardware docs are Creative Commons; confirm the variant and attribution terms |
| 4 | NEMA 17 stepper | motion | one named manufacturer's drawing (NEMA standard is paywalled) | datasheet; redistribution unclear |
| 5 | Hobby servo, SG90 class | motion | a manufacturer datasheet, plus measuring one | clones differ; pick one named model |
| 6 | 608 bearing | motion | ISO 15 boundary dimensions | standard; facts cited, text not copied |
| 7 | 18650 cell + single-cell holder | power | cell datasheet (IEC 61960 for size limits), a named holder's drawing | confirm |
| 8 | USB-C breakout module | board/connector | a named module's drawing; USB-IF Type-C spec for the receptacle | spec licence limits reuse: record cited measurements only |
| 9 | Small OLED display module | interface | a named module's datasheet | confirm |
| 10 | Tactile switch / toggle switch | interface | a named part's datasheet | confirm |

Rule for every row: source id, page and retrieval date go in `sources`; if a
licence forbids keeping the number in the repo, the entry is not committed and
waits for a measurement. Entries are named models, not generic classes (a
"servo" is not an entry; one specific servo is).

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

Decided: devices/phones out; first batch is bought components, not fasteners;
a part must be placeable (body + interfaces), not a fact list.

1. **Entry format**: JSON files in `parts/` (recommended, user-editable), with
   computed geometry as named generators; or Python like `BOARDS`?
2. **Licences**: record numbers from drawings whose terms say nothing about
   redistribution? Default: only if cited and re-measured, else the entry waits.
3. **Evidence pass**: do it before writing entries (recommended)?
4. **User parts**: private by default; sharing out of scope for version one?
5. **Verification bar**: two independent source kinds, or at least one
   physical measurement of a purchased part?
6. **Kernel dependency**: data loads without the kernel; solids built on demand
   and cached. OK?
7. **`Board`/`Connector`**: keep as views over the library, or retire after
   migration?
8. **On-demand research**: may the lead research a missing part and propose an
   entry (never auto-verified)?
