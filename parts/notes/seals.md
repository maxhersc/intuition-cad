# seals: AS568 O-rings and static groove sheets

Category `interface`: an O-ring exists to seal the joint between two parts and its groove is a feature of
those parts' mating faces; `structure` is for load-carrying members. No bodies (a torus is not representable).

## Entered (50 entries, all in `parts/interface/`)

| ids | what | count |
|---|---|---|
| `as568-006` to `as568-030` | 000 series, CS 1.78 mm (0.070 in) | 25 |
| `as568-110` to `as568-120` | 100 series, CS 2.62 mm (0.103 in) | 11 |
| `as568-210` to `as568-220` | 200 series, CS 3.53 mm (0.139 in) | 11 |
| `o-ring-groove-cs-1.78`, `-2.62`, `-3.53` | static face-seal and radial groove sheets for those cross-sections | 3 |

Ring params: `inside_dia`, `cross_section` (mm, with tolerance, `verified`), `outside_dia` (derived, ID + 2 CS).
Millimetre values are as printed by the sources, not converted. Inch values and tolerances are in each entry's notes.
Groove params: MN's `static_gland_depth`, `static_groove_width`, derived `static_squeeze`; Apple's radial and axial
depth ranges, `groove_width_no_backup`, Table B `face_seal_groove_width/depth`. Apple publishes inches only, so
those values are converted x 25.4 (rounded to 0.001 mm), and each says so in its `note`. Squeeze percentages
are in the notes (no unit for a percentage).

## Sources (all retrieved 2026-11-07, all recorded as `facts`)

- Trelleborg Sealing Solutions, AS568 O-Rings catalogue, July 2022, Table 3 (pp. 8-12), manufacturer-catalogue.
  https://seauto.es/wp-content/uploads/2023/12/trelleborg-AS568_o-rings_en.pdf (a mirror; Trelleborg's own PDF was
  over WebFetch's 10 MB limit and was not downloaded). Read from page images.
- Seal & Design, Inc., O-Ring Sizes, distributor-table. https://www.sealanddesign.com/?p=22726 (text extracted by the fetch tool).
- Minnesota Rubber & Plastics, Groove Design: O-Ring Seals, manufacturer-catalogue (fetched twice, same numbers).
  https://www.mnrubber.com/tools-resources/design-guide/rubber-standard-parts/groove-design-o-ring-seals/
- Apple Rubber Products, Seal Types & Gland Design, Section 4, manufacturer-catalogue.
  https://www.applerubber.com/src/pdf/section4-seal-types-and-gland-design-tables.pdf

Ring ID, tolerances and cross-section are `verified`: Trelleborg (catalogue) and Seal & Design (distributor) agree
on all 47 rows (checked by script). Apple's inch IDs also agree, but Apple is the same kind as Trelleborg so it does not count.

## Disagreements (kept, not smoothed)

- `-113` ID tolerance: Apple prints 0.005 in (0.13 mm); Trelleborg and Seal & Design 0.007 in (0.18 mm). Recorded 0.18.
- `-022` ID tolerance: Apple's own Table B says 0.009 in, its Table C 0.010 in; the others 0.010 in. Recorded 0.25.
- Groove width: Minnesota's static width (2.03 / 2.92 / 3.94 mm) is much narrower than Apple's (Table A no-backup,
  Table B face seal). Both are entered under different names; none is averaged. Minnesota's depth lies inside Apple's
  radial range for all three sizes and inside the axial range only for 1.78.
- Seal & Design's header says AS568B and its text AS568F; sizes agree with Trelleborg regardless.

## Not entered

- Other dash sizes (-001 to -005, -031 to -050, -102 to -109, -121 to -178, -201 to -209, -221 and up, 300/400 series):
  sources have them; the owner's brief named this range. Neighbours answer `none`.
- ISO 3601 metric (non-AS568) sizes: no source for them was read.
- Groove sheets for 5.33 and 6.99 mm; dynamic seals; per-ring groove diameters (Apple Table B A/B columns).
- Squeeze and fill checks are not computed; groove values are starting dimensions.

## Not verified

- All groove values are `single-source` (the two publishers are the same kind and disagree on width).
- Trelleborg numbers were transcribed by eye from page images; the cross-check against two other tables catches slips.
- Apple's licence terms were not seen in the extracted text; recorded as `facts` per the owner's decision.
- No full test-suite run, no kernel step (no bodies).
