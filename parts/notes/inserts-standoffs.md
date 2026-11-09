# Heat-set inserts and hex standoffs

Unit `inserts-standoffs` of the parts library population (PARTS_LIBRARY.md, step 4). Read 2026-11-07.
Every value below was read from a page or PDF fetched that day; none is from memory. All sources are
recorded as `facts` (the owner's decision for manufacturer and distributor catalogue tables); no source's
text is reproduced. Sources are inline in each entry.

## Entered (24, all `fastener`, all with a solid)

| Entries | Source (kind, publisher) | Numbers |
|---|---|---|
| `cnc-kitchen-insert-` m2x3, m2.5x4, m3x5.7, m3x3 (short), m3x4-voron, m4x8.1, m4x4 (short), m5x9.5, m5x5.8 (short) | distributor-table, 3DJake: the comparison table on the CNC Kitchen M3 / M5 product pages (https://www.3djake.com/cnc-kitchen/threaded-inserts-m3-standard) | length L, insert diameter D1, centre point D2, hole D3, min wall W |
| `cnc-kitchen-insert-m3x5.7` additionally | manufacturer-catalogue, CNC Kitchen blog (https://cnckitchen.com/blog/are-our-heat-set-insert-datasheets-wrong) | length 5.7, outside 4.6, hole 4.0: the three values agree, so they are `verified` |
| `ruthex-insert-` m2x4, m2.5x5.7, m3x5.7, m3x4, m4x8.1, m4x4, m5x9.5 | distributor-table, 3DJake, one product page per size (`https://www.3djake.com/ruthex/<page>`, URL in each entry) | D1, D2, D3, L, W |
| `generic-heat-set-insert-` m2, m2.5, m3, m4, m5 | distributor-table, Albany County Fasteners, "Heat-Set Insert Specifications" PDF (https://www.albanycountyfasteners.com/media/64/3d/5a/1764619189/heat-set-insert-specs.pdf) | recommended hole, insert OD, length range, minimum boss OD, minimum wall |
| `wurth-wa-sstii-m3-sw5.5-ff`, `wurth-wa-sstii-m3-sw5-ff` | manufacturer-drawing (datasheets 970100321 and 970100351) and manufacturer-catalogue (product page article table), Wuerth Elektronik | thread M3, SW 5.5 / 5, through thread, orderable lengths as `variants` |
| `wurth-wa-sstii-m2.5-sw5-ff` | manufacturer-catalogue, Wuerth product page article table only | thread M2.5, SW 5, lengths 5 to 22 |

Inserts have a `bore` (the thread), a `seat` (the top end, installed flush) and a `shaft` (lines up with the
recommended hole) interface; the solid is a cylinder of the outside diameter less the thread bore. A maker's
insert has its own `insert_length`; the generic rows take `length_mm` per use (range in `length_min/max`).
Standoffs are a hex prism less the thread, `length_mm` per use, `bore` and `seat` interfaces.
Knurl and thread are not modelled; placed in a hole of the recommended size the insert overlaps it by the
knurl interference (23.1 mm3 for ruthex M3 x 5.7, matching the ring between O4.0 and O4.6 over 5.7 mm).

## Statuses

Everything is `single-source` (one maker's part from one publisher) except the CNC Kitchen M3 x 5.7 length,
outside and hole (blog and table). Different makers' inserts are separate entries and are never combined.

## Disagreements (kept here, not merged)

- M2.5: ruthex 5.7 long, outside 4.6, hole 4.0; CNC Kitchen 4.0 long, same diameters; Albany generic hole 3.7, outside 4.0.
- M4: makers 5.6 hole, outside 6.3; Albany generic hole 5.3, outside 6.0. M2: makers hole 3.2 / outside 3.6; Albany 3.2 / 3.5.
  M3 and M5 holes (4.0, 6.4) agree across all three.
- CNC Kitchen's blog says its datasheet hole sizes sometimes do not let the insert seat; the table is recorded as published, not as a tested fit.
- Wuerth M3: SW 5, 5.5 and 6 versions exist; the 5.5 and 5 are entered, SW 6 (codes 97x...361, seen only in a listing and the product page table of the male-female series) is not.

## Not entered, and why

- Hole depth for inserts: no fetched source states one. Not entered (a designer adds clearance below the insert).
- Male-female standoffs (Wuerth WA-SSTIE, Keystone): the external thread length was not readable (PDF text layer unreadable here; Keystone's catalogue PDF and globalspec returned 403/unreadable). Keystone, Harwin not entered.
- Blind rivet nuts M3 to M6: no source read.
- McMaster-Carr pages (their M3 insert says installed length 3.4, max hole 4 mm, min material 4.2 mm) were read but McMaster's terms were not checked and the page lacks OD; not entered. Accu-Components answered 403 and was not retried. Prusa's product page gives only lengths (5.7 and short 3.0). Tappex, PEM: no readable table found. ruthex.de has no dimension table (names only, 429 on product pages once).
- ruthex M5 short, ruthex M6/M8, CNC Kitchen M6/M8 and 1/4-20: outside this unit's sizes or not fetched.

## Not verified

- 3DJake does not define D1/D2/D3; the CNC Kitchen pages label them (insert diameter, centre point, hole), and the ruthex pages are read the same way.
- The 3DJake and Albany pages' reuse terms were not read (3DJake's terms page text was not retrievable); recorded as facts under the owner's decision.
- Web page text was read through a fetch tool's summary, except the Albany and Wuerth PDFs, which were read directly.
- The M2.5 Wuerth bore being a through thread is assumed from the M3 datasheets.
- Nothing was run against a live printer: no recommended hole has been test-printed.
