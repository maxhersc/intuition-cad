# washers-more: ISO 7090, 7092, 7093-1, DIN 127 B, DIN 6798 A/J

55 entries in `parts/fastener/`, sources inline in each entry. All pages read on 2026-11-07.

## Entered

| Family | Ids | Sizes | Params | Form |
|---|---|---|---|---|
| ISO 7090 chamfered plain | `iso-7090-<size>` | M5, M6, M8, M10, M12 | inner_dia, outer_dia, thickness | ring body + bore, seat, seat_top |
| ISO 7092 small series | `iso-7092-<size>` | M2, M2.5, M3, M3.5, M4, M5, M6, M8, M10, M12 | same | same |
| ISO 7093-1 large series | `iso-7093-1-<size>` | M3, M3.5, M4, M5, M6, M8, M10, M12 | same | same |
| DIN 127 B spring | `din-127-b-<size>` | M2, M2.5, M3, M3.5, M4, M5, M6, M8, M10, M12 | inner_dia (d1 min), outer_dia (d2 max), width b, thickness s, free_height_min/max (h) | interfaces only (bore, seat) |
| DIN 6798 A and J toothed | `din-6798-a-<size>`, `din-6798-j-<size>` | M2, M2.5, M3, M3.5, M4, M5, M6, M7, M8, M10, M12 | inner_dia, outer_dia, thickness, teeth_min | interfaces only (bore, seat) |

`inner_dia` is the lower limit of the bore, `outer_dia` the upper limit of the outside, so tolerances run `[0, +]` and `[-, 0]`. Tolerances come from the second source's maximum/minimum columns, named in `tol_source`.

## Sources

| id | kind | publisher | URL |
|---|---|---|---|
| fastenit-iso7090 / -iso7092 / -iso7093-1 / -din127 / -din6798 | reference-table | fasten.it | https://fasten.it/norms/norm/din_en_iso_7090 (and `_7092`, `_7093-1`, `din_127`, `din_6798`) |
| fasteners-eu-iso7090 / -iso7092 / -iso7093 | distributor-table | fasteners.eu | https://www.fasteners.eu/standards/ISO/7090/ , `/ISO/7092/` , `/iso/7093/` |
| fasteners-eu-din6798a / -din6798j | distributor-table | fasteners.eu | https://www.fasteners.eu/standards/DIN/6798-A/ , `/DIN/6798-J/` |
| westfield-din127b | distributor-table | Westfield Fasteners | https://www.westfieldfasteners.co.uk/Standards/Washer-SprgRec-M.html |

All recorded as `facts` (the owner's decision for this batch). Judgement calls: fasteners.eu is classed `distributor-table` (a trade site with supplier inquiries; it says "as is" and "All rights reserved", no licence text); Westfield carries no licence text, only "E&OE". Every value is `verified` by fasten.it plus one of these, except the one noted below.

## Disagreements and oddities (kept, not smoothed)

- ISO 7093-1 M5 thickness: fasten.it 1 (min 0.9), fasteners.eu 1.2 (1.0 to 1.4). fasteners.eu's table is captioned "according to DIN 9021". The entry uses fasten.it's 1, single-source, no tolerance. All other 7093-1 thicknesses agree.
- ISO 7092 M2.5: fasteners.eu prints bore max 2.64 below min 2.7 (typo); no bore tolerance entered.
- ISO 7092 M12: the omdl open-source library table (read, not cited; no licence on its page) gives thickness 2.3 to 2.7; both cited sources say 2 (1.8 to 2.2). Kept as the cited.
- DIN 127 B M6: fasteners.eu prints bore min 6.4; fasten.it and Westfield say 6.1 (and Westfield's max 6.5 would not hold a 6.4 minimum comfortably). 6.1 kept. fasteners.eu otherwise matches Westfield for all sizes.
- DIN 6798: fasten.it's page heading says form V but its tables are forms A and J; fasteners.eu's A and J pages give the same bore, outside and thickness for both forms and the tooth counts agree with fasten.it. The A page's text came back with shifted row labels in one read; rows were matched by their numbers and the M2.5 row re-fetched. DIN 127 and DIN 6798 are marked cancelled on fasten.it; the entries' revision says so.

## Not entered, and why

- ISO 7090 below M5: both sources start at M5. M7 (fasteners.eu only), M14 and up: out of scope or single source.
- ISO 7093-1 M7: only on fasteners.eu (DIN 9021 caption), not on fasten.it. M2 and M2.5: not in the fasten.it table.
- DIN 127 B M2.2, M7; DIN 127 type A (tang): not asked, A has other columns.
- DIN 6798 M5 (5.1 bore) and M8 (8.2 bore), marked for hexagon screws only: not entered (mentioned in the M5 / M8 notes).
- DIN 6798 form V and DIN 6797 / 6796: not sourced.
- No body for lock washers (no exact form); the chamfer on ISO 7090 is not modelled, the solid is a plain ring.
- Tolerances on thickness for ISO 7093-1 M5 and on thickness/teeth of DIN 6798: not given by sources.

## Not verified

- No ISO / DIN document itself was read; all are secondary tables of the standards. Two secondary tables agreeing is the "two kinds" the library asks for, but both could descend from one source.
- kind classification of fasteners.eu and Westfield as `distributor-table` is a judgement.
- Kernel solids checked against arithmetic from the entries' own numbers only (`tests/test_kernel_parts_washers_more.py`).
