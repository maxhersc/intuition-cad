# structure: aluminium extrusion and its hardware

Read 2026-11-07. Every number is single-source: all sources are manufacturers'
own pages or drawings (one kind), so nothing is `verified`. Cross-section
profiles carry no `body` (not a cylinder or hex prism); each has a `center_bore`
`hole` and a `side_face` `face` interface.

## Entered (13 active, 2 proposed)

| id | what | read |
|---|---|---|
| tslot-item-p5-2020 / 2040 / 4040 | item Profile 5 (I-type, slot 5, M5 core) | opening 5, depth 6.35 +/-0.15, cavity 11.5, lip 1.8 +/-0.1, core bore 4.3 +/-0.1; 2020 mass 0.48 kg/m |
| tslot-motedis-b6-2020 / 2040 | Motedis B-type slot 6 | opening 6, depth 5.5, M6 core (nominal) |
| tslot-motedis-i6-3030l | Motedis 30x30L I-type slot 6 | opening 6, depth 9.9, M6 core |
| tslot-motedis-i8-4040-2nvs | Motedis 40x40 2NVS I-type slot 8 | opening 8, depth 12, M8 core |
| tslot-halu-s6-2020 / 2040 | haluminium S6 | opening 6.2, "T-slot height" 6.1, hole 5, 0.50 / 0.90 kg/m |
| tnut-motedis-b6-hd-m4 / m5 / m6 | Motedis heavy-duty steel T-nut, slot 6 | 12 x 11.5 x 4 |
| tnut-motedis-b6-plate-m5 | Motedis threaded plate, slot 6 | 14 x 9 x 2.5 |
| tnut-motedis-i6-spring-ball-m5 | proposed: no dimensions on the page | none |
| bracket-2020-corner | proposed: no maker drawing read | none |

## Sources (all retrieved 2026-11-07, `facts`)

- item catalogue "Profiles 5" p. 51, hosted at https://www.chiefdelphi.com/uploads/default/original/3X/9/b/9b74648161aa378ad2d179dcb6148c5510aa9f47.pdf. The publisher is not printed on the page; read as item because it is titled Profiles 5 and its 500 N groove pull-out figure equals the one item24 prints.
- https://www.item24.com/cs-sk/profile-5-20x20-noir-37015 (mass, area)
- Motedis product pages: motedis.es Profile-20x20-B-type-slot-6, Profile-20x40-B-Typ-Slot-6, Profile-30x30L-I-Type-Slot-6, Aluminium-Profile-20x20-I-Typ-slot-5; motedis.com Profile-40x40-2NVS-I-Type-slot-8, the three T-nut-heavy-duty-steel-B-Type-slot-6 pages, Threaded-Plate-B-Type-slot-6-M5. Motedis's terms page was not read; the owner's decision for this batch is that catalogue tables are `facts`.
- haluminium.com "20 Series T-Slot Aluminium Extrusion Profile", read from a third party's PDF print (https://fabacademy.org/2021/labs/agrilab/students/antonio-anaya/files/week10/profile_alum_2020_datasheet.pdf).

## Disagreements and doubts

- item and Motedis agree on the 20x20 I-type slot 5: opening 5, depth 6.35, M5 core. Cited together on those two values; both manufacturer catalogues, so still single-source.
- haluminium (6.2 / 6.1 / phi 5) differs from Motedis B slot 6 (6 / 5.5): separate entries, not merged.
- A Voelkner listing (DOLD data) for the 20x20L B-type slot 6 reads slot 6.0 +0.3, core bore 5.5; that is the light series, so not used.
- Motedis T-nut pages print 12 x 11.5 x 4 for M4, M5 and M6 alike, and their header says [M3/M4/M5] against text M4, M5, M6. Entered as printed; doubt noted.
- item's "+0.2" on the opening and "+0.3" on the cavity are small superscripts; whether one-sided could not be read, so those carry no tol.

## Not entered

- OpenBuilds V-slot 2020 / 2040: openbuilds.com did not resolve from this machine (DNS), openbuildspartstore.com redirects to it. Misumi answered 403 and was not retried; alu-verkauf 429; systeal 406.
- 30x30 and 40x40 B-type slot 8, M-series, Bosch Rexroth, Kjnmotion: no readable dimension page found.
- Drop-in / hammer / roll-in nut dimensions beyond the Motedis items above, spring-ball nut sizes, corner bracket leg length and hole sizes (Motedis links drawing PDFs that were not read).

## Not verified

Everything (single-source). Profile slot depths are each maker's own definition; Motedis `core_thread_dia` is a nominal thread, not a bore. No kernel run (no bodies).
