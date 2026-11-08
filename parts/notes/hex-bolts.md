# hex-bolts: ISO 4014 and ISO 4017 hexagon head bolts and screws, M3 to M12

## Entered (14 entries, `parts/fastener/`)

`iso-4014-m{3,4,5,6,8,10,12}` (partially threaded bolt) and `iso-4017-m{...}` (fully threaded screw).
Revision string: ISO 4014/4017:2011, product grade A, coarse pitch. Parameters: `thread_dia`, `pitch`,
`across_flats` (s, nominal = max, tolerance down to the grade A minimum), `across_corners_min` (e min, grade A),
`head_height` (k nominal, tolerance to k min / k max, grade A), `bearing_dia_min` (dw min, grade A), and for ISO 4014
`thread_length_b` (lengths up to 125 mm) and `thread_length_b_125_200`.
Body: hex_prism head (z 0 to k) plus a cylinder shank of the nominal diameter (z -length to 0), the thread is not
modelled. Interfaces: `shank` (shaft) and `head_seat` (seat, outer diameter = bearing_dia_min).

| size | P | s | k | e min | dw min | b (<=125) |
|---|---|---|---|---|---|---|
| M3 | 0.5 | 5.5 | 2 | 6.01 | 4.57 | 12 |
| M4 | 0.7 | 7 | 2.8 | 7.66 | 5.88 | 14 |
| M5 | 0.8 | 8 | 3.5 | 8.79 | 6.88 | 16 |
| M6 | 1 | 10 | 4 | 11.05 | 8.88 | 18 |
| M8 | 1.25 | 13 | 5.3 | 14.38 | 11.63 | 22 |
| M10 | 1.5 | 16 | 6.4 | 17.77 | 14.63 | 26 |
| M12 | 1.75 | 18 | 7.5 | 20.03 | 16.63 | 30 |

## Sources (all read 2026-11-07)

- ISO 4014:2011(E) free sample copy, Table 1 (kind standard, publisher ISO), read as text from
  https://pppars.com/wp-content/uploads/2021/07/ISO-4014-2011.pdf
- ISO 4017:2011(E) free sample copy, Table 1, from
  https://fpg-co.com/Standards/ISO%204017-2011%20Hexagon%20head%20screws%20%E2%80%94%20Product%20grades%20A%20and%20B.pdf
  (third-party hosts of ISO's sample PDFs; recorded as `facts`, none of the text reproduced).
- Westfield Fasteners (distributor-table): https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-HexHd4014-M-THRpart.html
  and .../ScrewBolt-HexHd4017-M-THRfull.html. Its 4014 page lists the grade B minima only, its 4017 page both grades.
- fasten.it (reference-table): https://fasten.it/en/Norms/Norm/DIN%20EN%20ISO%204014 (06-2011 edition: s, e, k, b).

`verified` values agree between the standard and at least one table of another kind and publisher. Cross-checked by script
before writing (every cited column compared with the standard's).

## Disagreement kept

M5, e min grade A: the ISO standard text and Westfield's ISO 4017 page give 8.79; fasten.it's ISO 4014 page gives 8.87.
8.79 is recorded and, in `iso-4014-m5`, the value cites the standard only (single-source). Also seen and NOT cited:
fasteners.eu prints M5 pitch "0,38" (a typo; ISO says 0.8) and shows DIN 931 s/e (17/19 mm at M10/M12), which differ from ISO (16/18).

## Not entered, and why

- M1.6 to M2.5, M14 and larger: out of the requested range (M14+ is "non-preferred" in the standard's Table 2).
- Grade B minima (lengths over 10d or 150 mm), c, da, r, kw, the length tolerance table, b for lengths over 200 mm, the
  reference length `lg`/`ls` split: not needed for a solid; available in the standard.
- A partially threaded shank is not split into a plain and a threaded part (the body is one cylinder).
- Pages not usable: iteh.ai ISO-4014-1979 PDF (1979 edition, not read), Scribd, engineersedge (terms forbid copying, excluded),
  wermac (DIN values, no pitch/e), Andrews (M12 and up only).

## Not verified

- No dimension was checked against a paper or purchased copy of the standard; the two ISO texts are free sample copies on
  third-party hosts. The 2011 edition is what was read; ISO 4014/4017 have newer editions (2022) not read.
- dw min, e min (4014 only) and the interfaces' `head_seat` for ISO 4014 are single-source (the standard only).
- The thread is not modelled, so a tapped hole reads as an overlap in `fit`.
