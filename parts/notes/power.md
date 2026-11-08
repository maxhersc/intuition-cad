# power: batteries (first slice)

Read 2026-11-07. Sources are inline in each entry; `parts/sources.json` is untouched.

## Entered (15 files in `parts/power/`)

| id | what | dia x height / length (mm, maximum envelope) | status |
|---|---|---|---|
| iec-cr2032 | CR2032 coin | 20.0 x 3.2 | verified |
| iec-cr2025 | CR2025 coin | 20.0 x 2.5 | verified |
| iec-cr2016 | CR2016 coin | 20.0 x 1.6 | verified |
| iec-cr1220 | CR1220 coin | 12.5 x 2.0 | verified |
| iec-cr2450 | CR2450 coin | 24.5 x 5.0 | verified |
| iec-lr44 | LR44 (alias SR44, A76, AG13) | 11.6 x 5.4, lower limits 11.25 / 4.9 | verified (SR44 alias: Wikipedia only) |
| iec-lr6-aa | AA | 14.5 x 50.5 (lower 13.5 / 49.5) | verified |
| iec-lr03-aaa | AAA | 10.5 x 44.5 (lower 9.5 / 43.3) | verified |
| iec-lr14-c | C | 26.2 x 50.0 (lower 24.9 / 48.5) | verified |
| iec-lr20-d | D | 34.2 x 61.5 (lower 32.3 / 59.5) | verified |
| iec-6lr61-9v | 9V, no solid | 48.5 x 26.5 x 17.5 (box) | verified |
| panasonic-ncr18650b | Panasonic 18650, unprotected | 18.5 x 65.3, 48.5 g max | single-source |
| molicel-inr21700-p42a | Molicel 21700, unprotected | 21.7 x 70.2, 70 g max | single-source |
| samsung-inr18650-30q | proposed, no numbers | | proposed |
| lg-inr18650-mj1 | proposed, no numbers | | proposed |

Cells have a cylinder `body` (the maximum envelope) and interfaces `seat` (flat end at z=0), `seat_top` and `shaft` (its axis). Values are maxima, so a tolerance, where read, only goes downward. The parameter for a round cell's length is `overall_length`, because `length` is reserved in a body (chosen per use). Weights are `mass_typ` (typical or approximate) or `mass_max`.

## Sources

- Panasonic Energy CR2032, CR2025, CR2016, CR1220, CR2450 datasheets, `https://energy.panasonic.com/dam/master/pdf/en/datasheet/lithium/<model>_Datasheet_EN.pdf`: "Diameter(Max.)", "Height(Max.)", weight "approx.". Text read from the PDF after decrypting with the empty password.
- Wikipedia "List of battery sizes", `https://en.wikipedia.org/wiki/List_of_battery_sizes` (reference-table, only figures recorded; it gives no tolerances): the second source that agrees with every cell above.
- Energizer datasheets (limits drawn as unlabelled upper/lower pairs, upper recorded): A76 (LR44) `https://www.acdcshop.gr/content/a76.pdf`; E91 AA, E92 AAA, E93 C `https://cdn.connectec.uk/Files/Products/Batteries/energizer_batteries/e9{1_aa,2_aaa,3_c}_battery_datasheet.pdf`; E95 D `https://www.bto.pl/pdf/05306/e95.pdf`; 522 (9V) `https://data.energizer.com/pdfs/522.pdf`. Most are copies hosted by distributors: Energizer's own URLs for E91-E95 and the coin cells answered 404.
- Panasonic NCR18650B datasheet (copy on `e2e.ti.com`) and Molicel INR-21700-P42A data sheet (copy on `rcscomponents.kiev.ua`).

Manufacturer datasheet tables are recorded as `facts` by the owner's decision for this batch; no text is reproduced.

## Disagreements and cautions

- Panasonic, Energizer and Wikipedia agree on all coin and round cells. Datasheets for the same IEC size vary per maker inside the IEC limits; the maximum is recorded.
- 18650/21700: sellers quote 18.25 to 18.5 mm and 65.1 to 65.3 mm (NCR18650B), 21.2 x 71.7 mm vs 21.7 x 70.2 mm (P42A). The datasheet maximum is used. A protected cell is longer (sellers list about 69 mm for a protected NCR18650B): it is a different part and not entered.
- Energizer 522's drawing prints 48.50/46.50, 26.50/24.50, 17.50/15.50 unnamed; Wikipedia's names (height, length, width) fix them. Its 12.95/12.45 and 46.40 are not recorded.
- Energizer weights: E91 23.0 g, E92 11.5, E93 66.2, E95 144.0 (another print run of E95 says 148 or 139 g). Single-source.

## Not entered, and why

- Samsung INR18650-30Q and LG INR18650 MJ1: the only copies read are marked Confidential Proprietary / CONFIDENTIAL and were posted on forums or reseller sites. Entered as `proposed`, no numbers. (A public datasheet would replace them.) Other Samsung, LG, Molicel M35A and Panasonic GA cells were not looked for.
- SR44 as its own cell: no datasheet with readable dimensions (Energizer 357's drawing is an image); it is an alias of LR44 resting on Wikipedia's row.
- Keystone 2xAA / 18650 holders: Keystone's product page answered 403 (not retried), and the datasheet host (globalspec) 403; a catalogue PDF found by guess was a different product. Nothing entered.
- Panasonic and Energizer coin cells' minimum limits, tolerances for the Panasonic ones, the positive button's step, protected cells, IEC 60086 itself (paywalled).

## Not verified

- Li-ion cells are single-source (one publisher, one kind each). Nothing here was measured on a physical cell. The cell solids are plain cylinders; real cells are slightly smaller than the maxima.
- The decision that `redistribution: facts` covers Energizer's datasheets (which carry a copyright line) is the owner's batch decision, not a reading of a licence.
- A possible code issue, not changed: the lookup returns `none` for the bare query "18650" (the digit word matches names with too small a Dice share); "18650 cell" asks among the three models.
