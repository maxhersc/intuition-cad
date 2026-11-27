# Hobby components (switches, LEDs, servo, OLED)

Read 2026-11-07. No dimension is from memory; every value cites a source held inline in its entry.

## Entered

| id | what | status |
|---|---|---|
| omron-b3f-1000 | 6x6 tactile switch: body 6 x 6, height 4.3, plunger 3.5, PCB holes 6.5 x 4.5 (dia 1.0), pretravel 0.25 | body size and height `verified` (Omron + Ozdisan listing); the rest single-source |
| omron-b3f-4000 | 12x12 tactile switch: body 12 x 12, height 4.3, plunger 7.1, holes 12.5 x 5 (dia 1.2), pretravel 0.3 | body size `verified` (Omron + Rapid); the rest single-source |
| kingbright-l-7113-5mm-led | 5 mm LED: body 5, flange 5.9, lens height 8.6, lead pitch 2.54 | single-source |
| kingbright-l-934-3mm-led | 3 mm LED: lens 2.9, flange 3.2, height 4.6, lead pitch 2.54 | single-source |
| towerpro-sg90 | SG90: the one listed "23 x 12.2 x 29" line | `verified` (TowerPro page + Rapid sheet) |
| adafruit-326-oled-096 | Adafruit 0.96" 128x64 OLED: PCB 29.2 x 26.7, thickness 6.2, hole spacing 24, screen 26.6 x 19 | single-source |

None has a body or interfaces: LEDs end in a dome, switches and the rest are not cylinders, so no kernel test.

## Sources (all `facts`; none reproduced)

- Omron B3F catalogue, https://omronfs.omron.com/en_US/ecb/products/pdf/en-b3f.pdf (manufacturer-catalogue). Read from the rendered drawing pages 3, 4, 6. General tolerance +-0.4 mm.
- Ozdisan B3F-1000 page, https://www.ozdisan.com/en/p/tactile-switches-485/omron-b3f-1000-613973 (distributor-table): "6.00x6.00 4.30mm".
- Rapid Electronics 78-0286, https://www.rapidonline.com/omron-tactile-pcb-switch-b3f-4000-12x12-flat-type-78-0286 (distributor-table): "12 x 12mm".
- Kingbright L-7113SRD-E sheet DSAA5804 V.11A, https://static.datasheets.com/doc/2556478-kingbright-l7113srd-e-ds.pdf (copy of the maker's sheet; publisher recorded as Kingbright). Tolerance +-0.25.
- Kingbright L-934SRD-J sheet DSAB5887 V.3, copy hosted by Conrad (URL in the entry).
- TowerPro SG90 page https://towerpro.com.tw/product/sg90-7/ (the http address redirects there) and Rapid sheet https://static.rapidonline.com/pdf/37-1330t.pdf.
- Adafruit product 326, https://www.adafruit.com/product/326.

## Disagreements and doubts

- B3F-4000 height: Rapid says "4.3mm actuator", other distributors say 0.8 mm actuator length; only Omron's drawing (4.3) is cited, so single-source.
- OLED visible area: DigiKey lists 23.74 x 12.86 mm, Adafruit 26.6 x 19 (glass); no visible area entered.
- SG90: resellers print 22 x 11.5 x 27 and 22.2 x 11.8 x 31; they are not sources. TowerPro's A-F table refers to a drawing not seen, so it is not entered.
- LED sheets: the drawing's reference lines for 8.6 / 4.6 (lens tip to which face of the flange) and 2.9 vs 2.8 are not labelled; noted in the entries.

## Not entered, and why

- MG90S, MG996R: no maker datasheet reachable here (TowerPro pages list only a weight/size line; none read).
- SG90 mounting tab span, hole size and spacing, spline position: no maker drawing was readable on 2026-11-07; the motion entry has them from 2026-11-27 (parts/notes/motion.md).
- 16 mm potentiometer: the Alpha document found was the 9 mm RV09 catalogue; the RV16AF sheet (Mouser) could not be fetched. KCD1 rocker: only reseller listings. N20 and 130 motors: Mabuchi's page carries no dimensions in text; N20 has no maker. Generic SSD1306 modules: no maker drawing.
- Switch operating force (N) has no unit in the schema; not entered.

## Not verified

Values come from rendered drawings read by eye; `verified` only on the two switch body sizes/height and the SG90 line. The aliases rely on the search's digit-word rule; checked in the test.
