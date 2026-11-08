# inch-fasteners

27 entries, all `fastener`, coarse (UNC) threads #2-56, #4-40, #6-32, #8-32, #10-24, 1/4-20, 5/16-18, 3/8-16, 1/2-13:
`asme-b18.3-<size>` (socket head cap screw, with interfaces and body), `asme-b18.2.2-<size>` (hex nut, with interfaces and body),
`asme-b1.1-<size>-holes` (clearance close/free and tap drill diameters). Slugs: `no2-56`, `no4-40`, `no6-32`, `no8-32`,
`no10-24`, `1-4-20`, `5-16-18`, `3-8-16`, `1-2-13`.

Every mm value is the inch figure x 25.4 exactly (4 decimals). The exceptions are the hex key sizes, kept as TorqBolt's printed
J-min mm (3.967 for 5/32 where 5/32 x 25.4 = 3.9688), as each entry's `notes` say.

## Sources (all retrieved 2026-11-07, inline in each entry)
| id | what | URL |
|---|---|---|
| fastenit-asme-b18-3-1a | fasten.it, ASME B18.3 table 1A (UNC, dk, k, t min, S nom) | https://www.fasten.it/en/norms/norm/asme_b18.3_table_1a |
| torqbolt-asme-b18-3 | TorqBolt, B18.3 socket head cap screws (basic dia, A, H, J; inch and mm) | https://torqbolt.com/asme-b18-3-hexagon-socket-head-cap-screws-dimensions-standards-specifications |
| fastenit-asme-b18-2-2-t4 | fasten.it, B18.2.2 table 4, hexagon nuts 1/4 to 1/2 | https://www.fasten.it/en/norms/norm/asme_b18.2.2_table_4 |
| torqbolt-asme-b18-2-2 | TorqBolt, B18.2.2 hex nuts 1/4 to 1/2 | https://torqbolt.com/asme-b18-2-2-hex-nuts-dimensions-standards-specifications |
| fastenit-asme-b18-2-2-t1-2 | fasten.it, B18.2.2 table 1-2 small pattern hex machine screw nuts #2 to #10 | https://fasten.it/en/productoverview/ASME_B18.2.2_TABLE_1-2 |
| trfastenings-tapping | TR Fastenings, tapping and clearance sizes (designations) | https://www.trfastenings.com/Knowledge-Base/Engineering-Data/tapping-sizes-and-clearance-holes |
| wikipedia-drill-tap | Wikipedia, List of drill and tap sizes (CC BY-SA 4.0; decimals) | https://en.wikipedia.org/wiki/Drill_and_tap_size_chart |

## Verified vs single-source
- Verified (two kinds, two publishers, agreeing): screw head_dia, head_height, hex_socket_size; TPI; the drill sheets (designations agree in both
  sources for all 27 drills, decimals from Wikipedia); nuts 1/4, 5/16, 1/2 flats, corners, thickness; nuts 1/4 to 1/2 thickness and corners.
- Single-source: thread_dia everywhere (TorqBolt basic dia; fasten.it prints only a mm column with errors); socket_depth_min (fasten.it t min; TorqBolt
  prints key engagement, a different quantity); all #2 to #10 nut dimensions (fasten.it table 1-2 only).

## Disagreements and oddities kept
- 3/8 nut across flats: TorqBolt 0.563 in, fasten.it 0.562 in. Entry keeps 0.563 and is single-source.
- fasten.it table 1-2 prints 0.625 for #3 thickness max (typo, #3 not entered); table 4 has impossible 7/16 values (7/16 not entered).
- fasten.it table 1A's inch-to-mm column is wrong for the big sizes; not used.
- An engineering-school chart (East Tennessee State University) lists some clearance drills differently (e.g. #6 close No. 28, #8 close No. 19) and TR
  and Wikipedia agree with each other against it. That chart states no reuse terms, so it is not cited; its tap drills agree with the entries.
- #10 is entered as #10-24 (UNC); #10-32 (UNF) and all UNF sizes are not entered.

## Not entered
- USS / SAE flat washers: the only table reached (ANSI B18.22.1-1965 R1998 "Type A preferred sizes" on globalfastener.com) prints ID equal to the
  bolt size (0.250 for 1/4), which cannot pass the bolt, and the columns had to be re-matched by order. Fastener Superstore's and Portland Bolt's
  washer tables were a PDF unreadable here and a 403 (not retried). No washer was entered rather than guess.
- #12, 7/16 and larger sizes, UNF, jam nuts, flat/button heads (other units), the sheets' thread depth percentages.

## Not verified
- Nothing was compared against the printed ASME standards (paywalled); every figure is a web table of them.
- The hole sheets give nominal drill diameters, not the fit of a tapped thread; the tap drill is the 75% drill, not for steel.
- A thread is not modelled; the kernel test reads a screw in a clearance hole, and a nut is placed on the shank.
