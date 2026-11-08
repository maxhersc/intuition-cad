# flat-pan-heads: ISO 10642, 7046-1, 7045, 1207 (M2 to M8)

28 entries, `parts/fastener/iso-<std>-m<size>.json`, sizes M2, M2.5, M3, M4, M5, M6, M8. All sources inline, retrieved 2026-11-07, recorded as `facts`.

| Family | Entries | Body | Parameters |
|---|---|---|---|
| ISO 10642 hex socket countersunk | `iso-10642-m*` | none (cone) | thread_dia, pitch, head_dia_theoretical, head_dia_actual_min/max, head_height, hex_socket_size (+tol), socket_depth_min, hex_socket_across_corners_min, countersink_angle (90) |
| ISO 7046-1 cross recessed countersunk | `iso-7046-1-m*` | none (cone) | thread_dia, pitch, head_dia, head_height, recess_no |
| ISO 7045 cross recessed pan head | `iso-7045-m*` | none (dome) | thread_dia, pitch, head_dia, head_height, recess_no (not M2) |
| ISO 1207 slotted cheese head | `iso-1207-m*` | head + shank cylinders (slot not cut: a box) | thread_dia, pitch, head_dia, head_height (+tol), slot_width (+tol), slot_depth_min |

Every entry has interfaces `shank` (shaft) and `head_seat` (seat; conical for the countersunk heads, said in its note).

## Sources
- fasten.it, https://fasten.it/norms/norm/din_en_iso_10642 / `_7046_1` / `din_en_iso_7045` / `din_en_iso_1207` (reference-table). Editions: 10642 02/2020, 7046-1 12/2011, 7045 12-2011, 1207 10/2011.
- Westfield Fasteners, https://www.westfieldfasteners.co.uk/Standards/ScrewBolt_SHCsk_M.html (ISO 10642 table; distributor-table). Page states no terms.
- Fasteners.eu, https://www.fasteners.eu/standards/ISO/7045/ and `/1207/` (distributor-table). Footer "All rights reserved", no copying terms read; recorded as `facts` under the owner's catalogue decision.
- Wuerth eshop product pages (manufacturer-catalogue), one per size M3 to M8 for ISO 7046-1, giving dk, k1, pitch (and the drive for M4 to M6).

## Disagreements and cautions
- fasten.it's page titled ISO 7045 says "countersunk flat head" in its title; its numbers are the pan head's. Noted in the source title.
- Fasteners.eu's ISO 7045 table is headed "DIN 7985" (the predecessor); only dk and k are relied on (they equal fasten.it's on every size).
- Fasteners.eu and Westfield "ISO 7046" / DIN 965 tables are the OLD data (M4 dk 7.5, k 2.2), not ISO 7046-1 (M4 dk 8.4, k 2.7, confirmed by Wuerth). Fasteners.eu's ISO 10642 page is DIN 7991 data (M3 dk 6). None used.
- ISO 7045 recess number for M2: fasten.it 0, Fasteners.eu 1: left out. Recess reference depth m differs between sources everywhere: not entered for 7045 or 7046-1.
- ISO 10642 angle: the column reads "alpha +2 deg" with 90 on every row; recorded as 90 single-source, no tolerance.

## Not entered
- M3.5 and M10 (outside the unit); M1.6 and M10 likewise.
- Bodies for cones and domes (not representable). Slot geometry of ISO 1207.
- fasten.it ISO 7046-1 lists M3.5 with k 1.35, out of line with its neighbours; not entered.
- ISO PDF samples (iteh) and the ANSI preview were fetched but gave no readable table (403 / image-only); not cited.

## Not verified
- Single-source: ISO 7046-1 M2, M2.5 dimensions and the recess number of M2, M2.5, M3, M8; ISO 10642 angle and actual max head diameter; the socket tolerance (Westfield only); ISO 1207 tolerances (Fasteners.eu only).
- No standard document itself was read; "verified" means two websites of different kinds agree.
- Whether Westfield's and Fasteners.eu's terms allow recording the facts is unstated; recorded as `facts` on the owner's decision.
