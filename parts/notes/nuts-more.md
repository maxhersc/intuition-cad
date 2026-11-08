# nuts-more: thin, nyloc, flange and square nuts

All sources read 2026-11-07 (page text through WebFetch; no page reproduced). Source
ids are inline in each entry. Every dimension is from a fetched table; statuses are
computed from which sources agree (`verified` = two kinds, two publishers).

## Entered (29)

| Family | Sizes | Sources | Body |
|---|---|---|---|
| ISO 4035 thin hex (jam) nut `iso-4035-m*` | M2, M2.5, M3, M4, M5, M6, M8 | fasten.it (reference-table) + TorqBolt (manufacturer-catalogue) | hex prism, bore |
| ISO 7040 nylon-insert nut `iso-7040-m*` | M3, M4, M5, M6, M8, M10, M12 | fasten.it + Global Fastener (both reference-table) + TorqBolt (M5 up) | hex prism of h max, bore |
| DIN EN 1661 hex flange nut `din-en-1661-m*` | M5, M6, M8, M10, M12 | fasten.it + Global Fastener (both reference-table) | flange disc + hex prism, bore |
| DIN 562 thin square nut `din-562-m*` | M2, M2.5, M3, M4, M5, M6, M8 | fasten.it + Fastenerdata (distributor-table) | none |
| DIN 557 square nut `din-557-m*` | M5, M6, M8 | fasten.it only | none |

URLs: fasten.it `/Norms/Norm/DIN_EN_ISO_4035`, `DIN_EN_ISO_7040`, `DIN_EN_1661`, `DIN_562`, `DIN_557`;
torqbolt.com `iso-4035-hexagon-thin-nuts-dimensions-standards-specifications`,
`iso-7040-nylon-insert-lock-nuts-nylock-nuts-dimensions-standards-specifications`;
globalfastener.com `standards/detail.php?sid=NDEz` (ISO 7040:1997) and `standards/detail_5221.html` (DIN EN 1661);
fastenerdata.co.uk `metric-coarse-square-thin-nut-grade-46-din562.html`.

## Disagreements (kept out of the entries; the value named is the one entered)

- ISO 4035 M3 pitch: TorqBolt 0.45, fasten.it 0.5 (0.5 entered). M5 across corners: TorqBolt 9.79 (more than s/cos 30), fasten.it 8.79.
- ISO 4035 M10/M12: fasten.it s 16/18, e 17.77/20.03; TorqBolt s 17/19, e 18.9/21.1. Not entered.
- ISO 7040 M3 e: fasten.it 6.1, Global Fastener 6.01 (6.01 entered).
- ISO 7040: TorqBolt's table is labelled ISO 7040 but carries DIN 982 values for M5 h (6.3 against 6.8), M10 (s 17, e 18.9, h 11.5) and M12 (s 19, e 21.1, h 14, s min 19.67 which exceeds s max). The ISO pair (fasten.it, Global Fastener) is entered; TorqBolt agrees and so verifies M6 and M8.
- DIN 562: Fastenerdata's across corners is 1.3 x nominal s (M8 16.6205, M3 6.955) and does not match fasten.it's e min (16.5, 7); fasten.it's is entered, single-source. M10: s 16 (fasten.it) against 17 (Fastenerdata); not entered.
- DIN EN 1661 M6 e on fasten.it reads "11-05" (typo; Global Fastener 11.05).

## Not entered

- ISO 7040 M14 and up, DIN EN 1661 M14 and up, DIN 557 M10, M12 (two key sizes each) and M16.
- ISO 4161 (flange): fasten.it has its table only as an image; no readable ISO 4161 source. fasten.it notes ISO 4161 M10 key is 15 mm against 16 in DIN EN 1661, so DIN EN 1661 numbers are not claimed for ISO 4161.
- DIN 985 / ISO 10511 (thin nyloc): fasten.it (ISO 10511) and Westfield (DIN 985) differ at M3 (h 3.9/4) and M8 (6.76/8); each has one source and the Westfield extraction was misaligned. Not entered rather than guess.
- DIN 1587 domed (acorn) nuts: fasten.it declined to give its table; supplier fragments had unlabeled columns.
- A cdefasteners DIN 562 PDF could not be read (no PDF tooling); not cited.

## Not verified

- No dimension was checked against a paid copy of a standard. Pages were read through a summarising fetch; Global Fastener and TorqBolt have flattened tables whose columns were mapped by order. Cross-checks: independent pages agree, and s/e satisfy the hexagon geometry.
- Editions: fasten.it dates 4035 (03/2001), 7040 (04/2013), 1661 (02/1998), 562 (05/2013), 557 (01/1994); ISO 7040:2025 exists and was not read.
- Bodies are simplified: the nyloc is a plain hex prism of h max (no round collar or insert); the flange is a flat disc of c min where the real one is conical; chamfers are not modelled. A square nut's seat uses across flats as outer_dia.
- Tolerances on s and on heights come from one source or the second source only (`tol_source` names them).
- The existing `iso-4032-m6` has no `thickness` (first-slice gap, not touched); tests skip that comparison.
