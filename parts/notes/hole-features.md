# Hole features (unit `hole-features`)

Hole sheets, not solids. 37 entries, all in `parts/fastener/`. Read 2026-11-07.

## Entered

| Ids | Count | What | Status |
|---|---|---|---|
| `iso-261-m{1,1.2,1.4,1.6,1.8,2,2.5,3,3.5,4,5,6,7,8,10,12,14,16,18,20,22,24}-pitch` | 22 | coarse pitch and the ISO 262 fine pitch(es) | verified (Wikipedia ISO 262 table, reference-table, and Optimas, distributor-table, agree) |
| `iso-273-m{1,1.2,1.4,14,16,20,24}-holes` | 7 | clearance fine/medium/coarse, tap drill | per value: verified where the standard and Optimas agree, else single-source |
| `din-974-1-m{3,4,5,6,8,10,12}-counterbore` | 7 | counterbore diameter, depth for a flush head | single-source (Noramark) |
| `iso-15065-countersink` | 1 | proposed, no numbers | proposed |

## Sources

- Wikipedia, "ISO metric screw thread", table "ISO 262 selected sizes", https://en.wikipedia.org/wiki/ISO_metric_screw_thread, read from raw wikitext 2026-11-07 (CC BY-SA). ISO 262 is a subset of ISO 261; the paywalled standards were not seen.
- Optimas, "ISO Metric Thread Dimensions", https://international.optimas.com/technical-resources/metric-thread-dimensions/, 2026-11-07 (pitches, coarse and fine).
- Optimas, "Tapping Drill & Clearance Hole Sizes", https://optimas.com/technical-resources/tapping-sizes/, re-read 2026-11-07 (existing id `optimas-tapping`: tap drills, clearance columns, and the fine-thread table, which has M24 x 2).
- IS 1821:1987 = ISO 273-1979, https://law.resource.org/pub/in/bis/S01/is.1821.1987.pdf (existing id `is1821-iso273`). The page is a CCITT image; I decoded page 6, rebuilt it and read the rows M1, M1.4, M14, M16, M20, M24 (the strips are out of order but each row is whole).
- Noramark, "Counterbore Dimensions for Socket Head Cap Screws", https://www.noramark.com/resources/charts/counterbore-dimensions/, 2026-11-07. It cites DIN 974-1 for the metric table. No reuse terms are stated; entered as `facts` under the owner's catalogue-table decision.

## Disagreements (kept, not smoothed)

- **Optimas against ISO 273 for M12, M14, M16 clearance.** The standard (read from the image): M12 13 / 13.5 / 14.5, M14 15 / 15.5 / 16.5, M16 17 / 17.5 / 18.5. Optimas prints M12 13 / 14 / 15, M14 15 / 16 / 17, M16 17 / 18 / 19. M18 to M24 and M10 agree. M14 and M16 are entered with the standard's values, single-source where they differ. **M12 is the metric-large worker's size: do not take its medium and coarse clearance from Optimas.**
- **Counterbore diameters.** FreeCAD's Hole feature table for "ISO 4762" (`src/Mod/PartDesign/Resources/Hole/iso4762.json`, LGPL, fetched, not cited) gives M3 6.0 x 3.4, M4 8.0 x 4.4, M5 10.0 x 5.4, M6 11.0 x 6.4, M8 15.0 x 8.6, M10 18.0 x 10.6, M12 20.0 x 12.6: the same diameters as Noramark except M3 (6.0, not 6.5), and depths 0.4 to 0.6 mm deeper than the head. Search summaries (not fetched) report other sites with M4 8.25 or 8.5 and M6 11.2, so there is no one number in practice. MechCodex (not cited, states no terms) agrees with Noramark's diameters.
- **Optimas fine pitches** go beyond ISO 262 (e.g. M10 x 0.75, M12 x 1, M14 x 1, 1.25). Only the ISO 262 selection is entered.

## Not entered, and why

- **ISO 15065 / DIN 74 countersinks for ISO 10642 (the whole of unit part c).** The standard's table is paywalled; the iTeh sample PDF is encrypted (no text could be extracted); Böllhoff, Misumi and the Landefeld catalogue answered 403 or gave only head sizes, and I did not retry. The numbers that ARE open (Westfield's ISO 10642 table, FreeCAD's "ISO 10642" table) are the screw head's dk (6.72, 8.96, 11.20, 13.44, 17.92, 22.40, 26.88), not the countersink the standard gives, so entering them as ISO 15065 would be wrong. One proposed entry, no numbers.
- Counterbores for M2, M2.5 and for M16 to M24: the source tables do not cover M2, and M16 to M24 were not requested.
- ISO 273 sheets for M10 and M12 (left to the metric-large worker), M18, M22. M1.2 fine and coarse (clipped in the rendered page). M1, M1.4 fine/coarse rest on the standard alone.
- Fractional or odd sizes of ISO 261 outside ISO 262 (M1.1, M2.2, M4.5, M27 and up).

## Not verified

- Nothing was read from ISO 261, ISO 262, DIN 974-1 or ISO 273 as published by ISO or DIN; the standard-kind source for ISO 273 is the Indian reprint, read by eye from a scanned image.
- The Wikipedia table is a secondary source for ISO 262; the cross-check is Optimas, itself a distributor.
- Counterbore values are one distributor's chart. `depth_flush` equals the head height in that chart; DIN 974-1's own depth may differ.
- No kernel use: there are no bodies in this unit.
