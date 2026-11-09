# metric-large: ISO 4762, 4032, 7089 and 273 at M1.6, M10 and M12

Twelve entries, built in the shape of the M2 to M8 entries (same parameter
names, interfaces and `body`), each carrying its own sources inline.

| Family | Ids | Values entered |
|---|---|---|
| ISO 4762 screw (with body) | `iso-4762-m1.6`, `-m10`, `-m12` | d, P, dk (max, min as tol), k (max, min as tol), s (nom, s min/max as tol), t min |
| ISO 4032 nut (with body) | `iso-4032-m1.6`, `-m10`, `-m12` | d, P, s (AF), e min, m (max, min as tol) |
| ISO 7089 washer (with body) | `iso-7089-m1.6`, `-m10`, `-m12` | bore d1, outside d2, thickness h, all with tolerance from min/max |
| ISO 273 hole sheet | `iso-273-m1.6-holes`, `-m10-holes`, `-m12-holes` | fine / medium / coarse clearance, tap drill |

M1.6: dk 3.0, k 1.6, s 1.5, t 0.7, P 0.35; nut s 3.2, e 3.41, m 1.3; washer 1.7 / 4.0 / 0.3.
M10: dk 16, k 10, s 8, t 5, P 1.5; nut s 16, e 17.77, m 8.4; washer 10.5 / 20 / 2.
M12: dk 18, k 12, s 10, t 6, P 1.75; nut s 18, e 20.03, m 10.8; washer 13 / 24 / 2.5.

## Sources (all read on 2026-11-07)

- fasten.it, DIN EN ISO 4762 (06-2004): https://fasten.it/norms/norm/din_en_iso_4762 (reference-table)
- TorqBolt, ISO 4762: https://torqbolt.com/iso-4762-socket-head-cap-screws-dimensions-standards-specifications (manufacturer-catalogue)
- fasten.it, DIN EN ISO 4032 (04-2013): https://fasten.it/norms/norm/din_en_iso_4032
- TorqBolt, ISO 4032: https://torqbolt.com/iso-4032-hexagon-nuts-dimensions-standards-specifications
- fasten.it, DIN EN ISO 7089 (11/2000): https://fasten.it/norms/norm/din_en_iso_7089
- TorqBolt, ISO 7089: https://torqbolt.com/iso-7089-flat-washers-200hv-dimensions-standards-specifications
- Bureau of Indian Standards, IS 1821:1987 (identical with ISO 273-1979), table 2, page 6 of the PDF, read from the page rendered as an image: https://law.resource.org/pub/in/bis/S01/is.1821.1987.pdf (standard)
- Optimas Solutions, tapping sizes, coarse thread table: https://optimas.com/technical-resources/tapping-sizes/ (distributor-table)

The same pages that sources.json cites for M2 to M8; each was fetched again and
its M1.6, M10 and M12 rows read, so each is repeated inline with the new date.
Web pages were read through a fetch tool that summarises the page, so the rows
below were also compared with each other (two publishers per value).

## What agrees, and what does not

- Every ISO 4762, 4032 and 7089 value in both fasten.it and TorqBolt agreed. Their
  tolerances are taken from the min/max columns; where only TorqBolt has them (the
  socket s min/s max, the nut's s min, the washer's d1 max, d2 min and h) the
  value's `tol_source` names TorqBolt alone.
- **ISO 273 M12 disagrees.** IS 1821 gives fine 13, medium 13.5, coarse 14.5;
  Optimas prints close 13, medium 14, free 15. The standard's figures are entered
  and the two disagreeing values are `single-source`; Optimas's are only in the
  note. M1.6 and M10 agree fully.
- **M12 tap drill**: Optimas prints 10.2; major diameter minus pitch is 10.25. It is
  entered as 10.2, `single-source`, with no formula. M1.6 (1.25) and M10 (8.5) match
  d - P and carry the formula.
- The TorqBolt nut page has no pitch column; the nut's pitch cites fasten.it's
  ISO 4032 table and the ISO 4762 pages of both.

## Not entered

- **ISO 7380-1 at M2 and M2.5**: the fasten.it ISO 7380-1 table starts at M3, and
  TorqBolt's ISO 7380-1 page was a 404 at the guessed URL; no other source was read.
  Nothing entered; a query for them answers none. (Inventing them from the
  ISO 4762 M2 shape would be a dimension from memory.)
- Other sizes (M14 and up) are outside this unit.

## Not verified

- The pages were read through a summarising fetch, not saved and diffed. IS 1821
  page 6 was read by eye from a render of the PDF.
- Cross-checked arithmetic only: no ISO standard text itself (paid) was read.
- A thread is not modelled (the kernel solids are plain cylinders and hexagons), as
  for M2 to M8. The kernel test builds all nine solids and checks volumes and boxes.
- Observation on an existing entry, not changed here: `iso-4032-m6` has no
  `thickness` parameter (the M2 to M5 and M8 nuts do), so no nut solid can be built
  at M6.
