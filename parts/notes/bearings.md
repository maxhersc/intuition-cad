# bearings (category `motion`)

Open single-row deep groove ball bearings (ISO 15 boundary dimensions), 25 entries `bearing-<designation>`.
Each is a plain ring: outer cylinder D minus bore d, Z from 0 to B. Interfaces: `bore` (on d), `seat` (Z=0) and
`seat_top` (Z=B), the outer cylinder as the param `outer_dia`. **Balls, races, cage, seals and chamfers are not modelled.**

| series | designations |
|---|---|
| miniature | 623, 624, 625, 626, 608, 609, 698 |
| 60xx | 6000-6005 |
| 62xx | 6200-6205 |
| 68xx | 6800-6805 |

## Sources (all retrieved 2026-11-07, recorded as `facts`)

- NSK Ltd., one product page per bearing, boundary dimensions table (`manufacturer-catalogue`):
  `https://www.nsk.com/engineering/<des>-dgbb-sr.html` for 60xx, 62xx, 68xx;
  `https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/extra-small-ball-bearings-and-miniature-ball-bearings-metric-series/<des>-esm-md.html`
  for 623-626, 608, 609 and `698-esm-md.html`.
- igus GmbH ball bearing dimension table (`distributor-table`): `https://www.igus.co.uk/ball-bearings/wiki/ball-bearing-dimension-table`. No r column.

d, D and B agree between the two for all 25 (checked by script) so they are `verified`. The chamfer `chamfer_min` is
NSK's r (min.), a single source: `single-source`. The igus page states no licence; it is cited as dimension facts of ISO 15 (owner to confirm).

## Disagreement (kept, not smoothed)

boltsparts.github.io DIN 625-1 (an open-source parts library; read for comparison only, **not cited**, its terms were not checked)
gives different r values for most of these: 608 0.5 (NSK 0.3), 6000 0.5 (0.3), 6004 1.0 (0.6), 6200 1.0 (0.6), 6204 1.5 (1.0),
623 0.3 (0.15), 624 0.4 (0.2). The page itself says some come from an old paper catalogue. d, D, B agree. A Koyo page also gave 0.6 for 6200, agreeing with NSK.
Treat `chamfer_min` as the minimum chamfer of one maker.

## Not entered

- 688: igus lists 8x16x5, but NSK's page for it is 404 and NSK's 688A is 4 mm wide (688AZZ1 5 mm); the open 688's width is therefore unclear. Left out.
- 607, 627, 629, 6006+ , 6206+, 63xx: not asked / not read.
- Flanged F623, F608: only NSK F608ZZ was read (D1 25, C1 1.5, single source, shielded); the body shapes cannot model a flange alongside. Note the query "F608 bearing" still finds the plain 608 (search ignores the leading letter).
- Tolerances (ISO 492 classes): not read, `tol` is null.
- Shielded/sealed variants: widths not all equal to the open bearing; only `608ZZ` is an alias (NSK lists 608 series 7 mm wide).

## Not verified

No live check beyond the kernel test (`tests/test_kernel_parts_bearings.py`): every solid's volume and box equal the arithmetic; a 608 mates onto an 8 mm pin
and `fit` reads 0 overlap (17.81 mm3 on an 8.2 mm pin). A bearing seated in a pocket (outer cylinder mate) is not tested: the outer seat is not an interface kind.
Page content was read through a summarising fetch tool, not a verbatim download; values were consistent with the second source.
