# Set screws (ISO 4026 / 4027 / 4029) and DIN 7984 low head cap screws

Unit `set-screws`, read 2026-11-07. 26 entries in `parts/fastener/`.

## Entered

| ids | what | sizes |
|---|---|---|
| `iso-4026-m<s>` | hexagon socket set screw, flat point (DIN 913) | M2, M2.5, M3, M4, M5, M6, M8 |
| `iso-4027-m<s>` | same, cone point (DIN 914) | same |
| `iso-4029-m<s>` | same, cup point (DIN 916) | same |
| `din-7984-m<s>` | low head hexagon socket head cap screw | M3, M4, M5, M6, M8 |

Parameters (mm): `thread_dia`, `pitch`, the point (`point_dia` = dp max with dp min as lower deviation for 4026; `tip_flat_dia_max` for 4027; `cup_dia` = max with min as lower deviation for 4029), `hex_socket_size` (s nominal), `socket_depth_min` (t min for the shortest screws) and `socket_depth_min_long` (t min for the other lengths). DIN 7984: `head_dia`, `head_height` (maxima, minima as lower deviations), `hex_socket_size`, `socket_depth_min`.

Interfaces: set screws have a `shank` (shaft) and a `tip_seat`; the frame puts the TIP at Z=0 and the shank runs to +Z to the drive end, because a set screw has no head to rest on and the tip is what bottoms on a face. DIN 7984 mirrors `iso-4762-m3` (`shank`, `head_seat`).

Bodies: a set screw is a plain cylinder of the thread diameter minus the hex socket (depth = `socket_depth_min`, the shortest-screw minimum). **The point shape is not modelled** (flat, cone and cup differ only in a chamfer or cavity that cylinder/hex_prism cannot represent), so the volume is slightly over the real screw's, and for cone and cup `tip_seat` is the plane of the simplified solid's tip, not a contact face. DIN 7984 M3 to M6 have a body; **M8 has none** (see disagreements). Thread is not modelled.

## Sources (all retrieved 2026-11-07, recorded as `facts`)

| id (suffix 4026/4027/4029; DIN 7984) | kind | publisher | URL |
|---|---|---|---|
| `fastenit-iso40xx` | reference-table | fasten.it | https://fasten.it/norms/norm/din_en_iso_4026 (and `_4027`, `_4029`); edition 05-2004 as dated by the page |
| `feu-iso40xx`, `feu-din7984` | reference-table | Fasteners.eu | https://www.fasteners.eu/standards/ISO/4026/ (and `/4027/`, `/4029/`), https://www.fasteners.eu/standards/DIN/7984/ |
| `westfield-iso40xx`, `westfield-din7984` | distributor-table | Westfield Fasteners | https://westfieldfasteners.co.uk/Standards/ScrewBolt-GrubFlat-M.html (`-GrubCone-M`, `-GrubCup-M`), https://westfieldfasteners.co.uk/Standards/ScrewBolt-SHCapLow-M.html |

Sources are inline in each entry; `parts/sources.json` is untouched. Fasteners.eu carries a copyright line (all rights reserved) and no reuse licence; Westfield states no terms; only the standard's dimensions are recorded. fasten.it's page for DIN 7984 and Westfield's PDFs were not used (the PDFs did not extract as text). Column names differ: fasten.it `d1 max` = dp max (4026), dt max (4027), cup dia max (4029); Fasteners.eu calls the cup diameter `dv`; Westfield `dz`. Set screw values are `verified` (fasten.it or Fasteners.eu against Westfield, two kinds, two publishers); DIN 7984 values are `verified` (Fasteners.eu against Westfield). Tolerances from one page only say so in `tol_source`.

## Disagreements and oddities (kept, not smoothed)

* **Socket tolerance, s min / s max.** Fasteners.eu and Westfield print different limits for most sizes (e.g. M3 s max 1.545 against 1.58; M2 0.889 / 0.902 against 0.887 / 0.913). The tolerance is entered only where both agree: M6 [+0.02, +0.08] and M8 [+0.02, +0.095] (ISO 4026 and 4029); for ISO 4027 only M6, because Westfield prints s min 4.20 for M8 (probably 4.02). Elsewhere `tol` is null.
* Westfield's ISO 4029 M2 s max reads 0.713, below s nominal 0.9 (a typo on the page); not used.
* **DIN 7984 M8 socket depth**: t min 3.62 (Fasteners.eu) against 3.65 (Westfield). Left out, hence no body. Also ds min 7.7 against 7.78 (not entered).
* **t min for long screws**: Westfield prints two rows ("shortest lengths", "other lengths"); fasten.it prints 4027/4029 as a range "depending on l" whose ends equal those rows, so `socket_depth_min_long` is verified for 4027/4029 on that reading. For ISO 4026 fasten.it and Fasteners.eu print one t min (the short value), so the long value is `single-source` (Westfield).
* ISO 4026:2026 exists (a web search listing); this table is the 2004 edition. DIN 7984:2022 (reduced loadability) exists too. Neither was read; the revision strings say so.

## Not entered

* Set screw `e` (socket across corners), `df`, `z`: not needed, and `df` is only "about the minor diameter".
* Lengths and their ranges, masses, DIN 7984 `b` and `ds` min.
* M1.6, M10 and larger set screws; DIN 7984 M2.5/M10+ (the pages read give no row).
* Other point types (ISO 4028 dog point, etc.).
* The disputed DIN 7984 M8 body; the set screw point shapes.

## Not verified

* No dimension was checked against the printed standards (ISO, DIN); all are tables on the web pages above.
* The tip-at-origin frame and `tip_seat` are this entry's convention and were only exercised on a flat floor in `tests/test_kernel_parts_set_screws.py`.
