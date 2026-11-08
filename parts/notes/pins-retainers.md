# Pins and retainers (dowel pins, spring pins, circlips, E-clips)

Read 2026-11-07. 75 entries, all `fastener`, sources inline in each entry.

## Entered

| Family | Ids | Sizes | Solid | Status |
|---|---|---|---|---|
| ISO 8734 parallel (dowel) pins, hardened | `iso-8734-d<d>` | d 2, 3, 4, 5, 6, 8, 10 | cylinder of `length`, seat + shaft | single-source (ISO preview) |
| ISO 2338 parallel pins, unhardened | `iso-2338-d<d>` | same | same | single-source |
| ISO 8752 slotted spring pins, heavy duty | `iso-8752-d<d>` | 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 6, 8, 10 | tube (outside `dia`, wall `wall`), seat + shaft | verified |
| DIN 471 external circlips | `din-471-d<d>` | shaft 3 to 20 (18) | none | single-source |
| DIN 472 internal circlips | `din-472-d<d>` | bore 8 to 20 (13) | none | single-source |
| DIN 6799 E-clips | `din-6799-g<groove>` | groove 0.8 to 30 (18) | none | single-source |

Parameters: pins `dia` (m6 deviation as `tol`), `chamfer` (c, approximate); spring pins `dia` (nominal d1 = hole), `dia_before_max/min`, `wall`, `chamfer_max/min`; circlips `shaft_dia`/`bore_dia`, `ring_thickness` s, `groove_dia` d2, `groove_width` m, `edge_margin_min` n, `ring_free_dia` d3, `groove_depth` t (derived, half the diameter difference, equal to the catalogue's own t column); E-clips `groove_dia`, `shaft_dia_min/max`, `ring_thickness`, `groove_width`, `edge_margin_min`, `ring_outer_dia_seated`.

Pin frame: one flat end at Z=0 (the `tip_seat`, axis -Z, out of the pin), the pin runs to +Z (`shank`, axis +Z); it mates into a blind hole by the hole bottom and the hole wall (tested on the kernel).

## Sources (all retrieved 2026-11-07, recorded as `facts`)

- ISO 8734:1997, ISO 2338:1997, ISO 8752:2009: the public preview PDFs on cdn.standards.iteh.ai (the dimension tables are in the preview pages; kind `standard`, publisher ISO). Read as page images.
- Westfield Fasteners product sheets (kind `manufacturer-catalogue`): `westfieldfasteners.co.uk/Standards/Pin-Dowel.pdf` (DIN 7; only its table 3, the ISO 286 m6 deviations, is used), `Pin-RollSlot.pdf` (ISO 8752), `Clip-CircExt.pdf` (DIN 471), `Clip-CircInt.pdf` (DIN 472), `Clip-EClip.pdf` (DIN 6799).
- Maedler catalogue sheets: DIN 471 (`static.mercateo.com/.../K43_726_EN.pdf`), DIN 472 (`smarthost.maedler.de/datenblaetter/K43_N79_EN.pdf`).

## Agreements and disagreements

- ISO 8752: the ISO preview and Westfield agree on every entered number (so `verified`). Westfield prints 22.5 kN for the 18 mm double-shear strength, a typo against the standard's own 222.5 kN; shear strength is not entered.
- DIN 471 / 472: Westfield and Maedler agree on s, d3, d2, m and n at every size both list (asserted by the generator before writing). Maedler has no 13 mm (471) and no 9 mm (472) row, so those rest on Westfield alone. Both are manufacturer catalogues, one kind, so nothing is `verified`.
- DIN 7 (Westfield) gives a different, larger chamfer c max (e.g. 0.30 at d 2) than ISO 8734/2338 (c ~ 0.35); they are different standards, ISO's value is entered and DIN 7 is not.
- ISO 8734 and ISO 2338 give the same c for every size entered.
- Sunhyings' sample table disagrees with both catalogues (DIN 471 20 mm groove 19.2 against 19.0) and says its numbers are examples; not used.

## Not entered, and why

- ISO 8734 d 1, 1.5, 2.5, 12, 16, 20; ISO 2338 other sizes; ISO 8752 12 mm and above: outside the "common 2 to 10 mm" scope (the standards list them).
- h8 deviations for ISO 2338 (no source read); lengths and length tolerances.
- DIN 471/472 tolerances on s, d3, d2, m (merged cells in the catalogues, rows could not be assigned with certainty); sizes over 20 mm; ring lug dimensions a, b, d5.
- DIN 6799 tolerances, opening a and corner distance g.
- ISO 8752 d2 ("for reference only") and shear strength.
- Rings and clips have no `body`: a flat spring ring with lugs is not a cylinder or hex prism step. `place_part` refuses them with the reason.

## Not verified

- The ISO tables were read as page images; the preview is the standard's own text but I did not compare it with a paid copy.
- DIN 471/472/6799 never read from the DIN standard itself (paywalled); revision strings say which catalogue and the edition that catalogue states.
- Dowel and spring-pin solids are simplified: no end chamfers, no slot (a spring-pin tube volume is an upper bound).
- The E-clip 5, 6 and 7 mm groove values agree with two distributors' product pages (spot check, not entered as sources).
