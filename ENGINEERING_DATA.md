# Engineering data: sourced limits for the checks to compare against

Status (2026-12-04): design note. The first slice (section 8) is built in the
commits after this one; the commits and `CLAUDE.md` say what each part does.

## 0. The question and the short answer

The checks measure well and compare against nothing. `stress`, `beam` and
`buckle` take a modulus and a yield stress the caller types in; `statics` and
`joint_torque` take a rating the caller types in; `integrate`'s `fit_class` is
echoed and never turned into numbers. So a limit is a guess or is missing, and
a guess once got tagged `datasheet` to make a check answer.

The answer is the parts library's own rule applied to limits: **a value is
stored only if a page fetched and read states it, with that page's address and
the day it was read**, and a check can take it by name. Nothing else changes:
the harness still informs and refuses nothing, a value the caller states still
wins, and no value says what to design.

## 1. What data

1. **Material properties** of named products and grades: density, modulus,
   Poisson's ratio, yield strength.
2. **Ratings of bought parts** already in the parts library, where a datasheet
   states them (a servo's stall torque and voltage, a stepper's holding torque
   and current).
3. **ISO 286 limit deviations** for a first set of tolerance classes.

## 2. Where it lives

| data | place | why |
|---|---|---|
| materials | `data/materials/<id>.json` | a material is not a part: it has no solid, no interfaces and no kind (made, bought, hardware), and as a library entry it would show as a part card and a body could "be" it |
| ratings | the part's own entry in `parts/`, as parameters | a rating belongs to the thing bought, and the entry already carries sources, status and revision |
| ISO 286 | `data/iso286.json` | a table of a standard, not a thing |

`data/` follows `parts/`' source rules and uses the same validator
(`parts_library.validate_source`): kind, publisher, title, url, retrieval date,
redistribution `facts` or `permitted`, licence. `tools/stage_bundle.py` copies
`data/` into a release. One module, `engineering_data.py`, loads and reads it:
no model, no kernel, no network.

## 3. What a material entry holds

A property is a **list of readings**, because sheets disagree and because a
printed part is not one material in every direction. Each reading has a name, a
value in the sheet's own terms, a qualifier (`minimum`, `typical`, `measured
mean`) and its sources. Readings are never averaged or merged.

The entry names **which reading a check takes** for each property, and every
answer names it and lists the others.

- Where several grades of source disagree, the entry takes a specification
  minimum over a typical figure, and otherwise the lowest.
- **A printed material** has a strength in the layer plane and a much lower one
  across the layers, and no check knows how a body will be printed. With
  nothing stated the check takes the **across-layers** figure, the lowest, and
  says what the in-plane figure would give. `yield_reading` chooses.
  A safety factor from the lowest figure is a lower bound, so in an acceptance
  item it can pass a minimum; when it misses a minimum that the in-plane figure
  would clear, the item is NOT MEASURED and says to state the direction. It
  FAILS when both figures miss.
- **A grade that varies with thickness** names the band it takes and lists the
  others.
- A range stays a range in the entry; a check takes its lower end and says so.
- A property no fetched page states is **absent**. The check that needs it says
  so (NOT MEASURED, or the answer without that line), as it does today.

**Names.** An entry is a product or a grade (`prusament-pla`, `al-6061-t6`,
`s275jr`). Its id and aliases resolve. A family word (`pla`, `aluminium`,
`mild steel`) resolves to nothing and answers with the ids that belong to it:
"PLA" is not Prusa's PLA, and picking one silently would put a number on a
material nobody chose.

## 4. How a tool reaches it

No new tool.

- `part` answers a material id, alias or family word with the readings, their
  sources and what is not stated; and a fit such as `H7/g6 8 mm` with its limits.
- A bought part's ratings print with its other parameters.
- `simulate` `stress`, `beam`, `buckle`: `material: "<id>"` (and
  `yield_reading`).
- `simulate` `statics`: `ratings: {joint: {"part": "<id>"}}`.
- Acceptance `fem_stress`, `fem_displacement`, `structure`: the same
  `material`; `joint_torque`: `limit_part: "<id>"` in place of `max_load` and
  `limit_source`.
- `integrate` interface kind `fit`: `fit_class: "H7/g6"`.

## 5. How a value reaches a check

The kernel holds no library, so the harness turns a name into numbers before
the kernel is asked, as it does for `library_part`: `llm.measure` (the one door
`simulate`, acceptance and the project check all use) expands `material` and
`ratings[..].part` through `engineering_data`. The kernel's checks keep their
arguments and rules.

- Each value arrives **with its source**, as the tag the checks already use:
  `datasheet: <source id>, <publisher> (<source kind>), read <date>`. The tag
  `datasheet` here means a fetched page is behind the number; its kind says
  whether that page is a maker's sheet, a standard, a stockist's table or a
  reference table.
- **What the caller states wins**, property by property, and the answer says
  which values were theirs and which were the entry's.
- An unknown name changes nothing: the arguments go through as given and the
  answer says the name matched no entry and which do.
- A rating carries its unit (N·m or N), so a torque is never compared with a
  slider's force. **A stall or holding torque is the figure the sheet states,
  not a torque the motor can sustain**, and every answer says which it is. No
  sheet read here states a continuous torque.

**Fits.** `fit_class` becomes numbers: the hole's and the shaft's limit
deviations at the basic size, and the clearance they allow. Those are limits on
**manufactured** parts, while a model is usually drawn at nominal size, so a
class alone judges nothing: the result shows the limits beside the modelled
diameters. PASS and FAIL still come only from `min_clearance_mm` /
`max_clearance_mm`. The basic size is `basic_mm`, else the modelled bore
diameter, and the result says which.

## 6. What is NOT stated

Anything without a fetched source. In the first slice that includes:

- Poisson's ratio of any printed polymer (none of the sheets read states one);
- unfilled nylon (no sheet for it could be fetched; the carbon-filled PA11 is
  a different material and is named as such);
- fatigue, creep, strength at temperature, anisotropy beyond the two directions
  above, strength at other print settings than the sheet's specimens;
- a motor's continuous or running torque, thermal limits, gear backlash;
- bearing load ratings, cell ratings, connector and wire ampacity;
- every tolerance class not in `data/iso286.json`, and sizes over 500 mm.

## 7. Not built

- Densities in the kernel's own table (`ops.MATERIALS`) still cite nothing; a
  body's `mass` does not read `data/materials`.
- No way to add a material from the app or from `/part`; no project-level
  `data/` folder.
- No electrical ratings flow into `electrical.json` by themselves.
- The 2010 edition of ISO 286 was not fetched: the tables are the 1988
  edition's, through its Indian adoption IS 919 (Part 2):1993.

## 8. First slice

Materials: Prusament PLA, PETG, ASA and PA11 Carbon Fiber (Prusa Research
sheets), Ultimaker ABS, 6061-T6 aluminium (Aalco, Proto Labs, MakeItFrom) and
S275JR structural steel (Ovako, thyssenkrupp, eurocodeapplied). Ratings: the
TowerPro SG90 (maker's page and a distributor's sheet) and the Pololu 2267
stepper (maker's page only). Fits: holes H5 to H11 and shafts d, e, f, g, h, k,
m, n, p up to 500 mm, from IS 919 (Part 2).
