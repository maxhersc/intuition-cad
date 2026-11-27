# Motion family (`parts/motion/`)

Entered 2026-11-07. Every number was read from a page or PDF fetched that day;
drawings that are images were rendered and read by eye. No dimension is from memory.

## Entered

| id | what | status of its numbers |
|---|---|---|
| `nema17-42-frame` | NEMA 17 mounting face: 42.3 square, holes 31 +-0.1 (M3, 4.5 min depth), pilot 22 (-0.05) high 2, shaft 5 (-0.012); pilot and shaft and four hole interfaces | square, spacing, thread, pilot dia, shaft dia `verified` (Bondtech drawing, Keshuo catalogue page, Designparams table; Pololu for square and shaft); pilot height and thread depth single-source (Bondtech) |
| `nema23-57-frame` | NEMA 23 mounting face: 56.4 square, holes 47.1 +-0.2 of dia 5, pilot 38.1 +-0.05 high 1.6; pilot and four hole interfaces | square, spacing, pilot dia `verified` (ATO drawing, Designparams); hole dia and pilot height single-source (ATO) |
| `gt2-belt-6mm` | GT2 belt: pitch 2, width 6, belt height 1.38, tooth height 0.75 | single-source (both sources are distributors) |
| `gt2-pulley-20t-5mm` | ONE VENDOR'S pulley (Adafruit 1251): 20 teeth, bore 5, flange 16, tooth section 12.2, length 16; bore interface; no body | single-source |
| `lm8uu` | LM8UU: bore 8, outer 15, length 24; bore and two seat interfaces; body = the tube (no grooves) | single-source (one distributor page fetched) |

| `towerpro-sg90` (2026-11-27) | the SG90 as a PLACEABLE SOLID: case 22.7 x 12.2, tabs 32.3 tip to tip x 1.524, boss, spline 4.668; interfaces `shaft`, `seat` (tab underside), `mount_hole_1/2` | every new value `single-source`: TowerPro's table A-F matched to its drawing (A 30.3 shaft top, B 22.7, C 27 boss top, D 12.2, E 32.3, F 17 tab underside), tab thickness, spline, hole dia and the case top from SparkFun ROB-09065, shaft position (5.8 from the case end) and hole centres (1.5 from the tab ends) SCALED off the SparkFun and Luxorparts drawings, not printed |
| `sg90-horn-set` (2026-11-27) | SparkFun's four horns: overall lengths and heights only; no body | single-source |
| `nema17-42-frame` body (2026-11-27) | a solid of Bondtech 13003's motor: 42.3 square x 25, pilot 22 x 2, shaft 5 x 20, four M3 x 4.5 holes; new `mounting_face` seat | body and shaft length single-source (that motor's); the face values as before |

Proposed (name only, NO numbers): `lm10uu`, `gt2-pulley-16t-5mm`, `t8-lead-screw`,
`t8-brass-nut-flange`, `kfl08-pillow-block`, `kp08-pillow-block`.

NEMA entries are per FRAME, not per motor: two sources of two kinds agree on the
mounting face, while body length, shaft length and D-flat vary by maker. The NEMA 17 has
a `body` since 2026-11-27 (the body vocabulary gained `box` and an off-centre cylinder, `cx`/`cy`):
Bondtech 13003's motor, because length is the motor's. NEMA 23 still has none.

## Sources (all recorded as `facts`; retrieved 2026-11-07)

- Bondtech AB, Nema 17 drawing 13003 rev A (copy on the Duet3D forum): https://forum.duet3d.com/assets/uploads/files/1643550366231-13003-nema17-25mm.pdf
- Shenzhen Keshuo Motor Co., NEMA 17 dimensions page: https://www.motormicro.com/nema-17-dimensions-size-chart-specs-guide
- Designparams, NEMA size table: https://designparams.com/parts/motors/nema-17/
- Pololu product 2267 specs: https://www.pololu.com/product/2267/specs
- ATO, Nema 23 specification sheet (drawing): https://cdn.shopify.com/s/files/1/0647/7702/7824/files/nema-23-stepper-motor-specs.pdf
- Handson Technology GT2 belt datasheet: https://naylampmechatronics.com/img/cms/000117/000117%20gt2-belt-B.pdf
- Adafruit 1184 (belt) https://www.adafruit.com/products/1184 and 1251 (pulley) https://www.adafruit.com/product/1251
- Probots LM8UU page: https://probots.co.in/linear-ball-bearing-lm8uu-for-rep-rap-3d-printer-robot.html

Terms: Bondtech, ATO, Keshuo, Probots and Pololu state "all rights reserved" and nothing
about reusing dimensions (ATO's Conditions of Use and Bondtech's terms were read and are
silent); the numbers are recorded as facts per the owner's step 4 decision, with no text or
drawing reproduced. Not reached: StepperOnline (403, not retried), motormicro's NEMA 23
page (403), kugellager-express (403), makerstore (403), sigmanortec (403), miniaturebearings
(429). The Trinamic QSH4218 catalogue page was read (flange max 42.2 mm, 5 mm shaft, 24 mm
length) but its drawing was not, so it is not cited.

## Disagreements and gaps

- NEMA 17 shaft length: 20 mm (Bondtech drawing), 22 mm (joy-it NEMA17-06 sheet, 4 mm flat), 24 mm (Trinamic catalogue, Adafruit): not entered. D-flat depth: not found.
- NEMA 17 square: Bondtech "42.3 MAX", Keshuo 42, inch frame 1.7 in. Entered 42.3.
- NEMA 23 shaft: ATO's drawing says only Dh7 (6.35 or 8 mm sold): not entered. Hole thread: ATO draws 5 mm clearance holes, Designparams says M4/M5: only the 5 mm is entered. Spacing 47.1 (ATO, Designparams); a table of unstated terms (not cited) says 47.14, and a search result suggested 46.2 for one other motor: check the maker's drawing.
- Pilot height (2.0 and 1.6) is single-source; an uncitable table agrees on 2 and 1.6.
- GT2 belt thickness: 1.38 mm (Handson) against 1.52 mm and tooth 0.76 in a retailer listing seen only in search results. GT2 pulley outer diameters seen in search results: 15, 16, 16.8 mm, so pulleys are per vendor.
- LM8UU circlip groove position and width: not found in any page read.

## Not entered, and why

LM10UU, T8 lead screw, T8 brass nut flange (22 mm flange / 16 mm hole pitch in several listings but tapped versus clearance holes disagree), KFL08 (36 mm hole spacing in one listing; no centre height anywhere), KP08 (nothing read), GT2 16T pulley (vendors disagree), the 9 mm GT2 belt, any per-model motor (Oriental Motor, Nanotec, Moons' pages gave no readable drawing text). Each is `proposed` or absent rather than guessed.

## Not verified

No hole is mated (the library cannot mate a `hole` yet; the interfaces are data). The LM8UU placement is exercised on the real kernel (`tests/test_kernel_parts_motion.py`); nothing else in the family has a body.

## SG90, horn and NEMA 17 solids (2026-11-27)

Sources read that day (all `facts`; terms of the SparkFun and Luxorparts sheets not found or silent): TowerPro's
A-F drawing (https://torqpro.com/wp-content/uploads/2014/07/小馬達尺寸標示圖B.jpg, linked from
https://towerpro.com.tw/product/sg90-7/), SparkFun's dimensioned drawing
https://cdn.sparkfun.com/datasheets/Robotics/Small%20Servo%20-%20ROB-09065.pdf, Luxorparts 87897
https://www.kjell.com/globalassets/mediaassets/701916_87897_datasheet_en.pdf, Rapid 37-1330 (drawing: 22.2, 32.2, 11.8, 31, 16),
Bondtech 13003 (body 25 +-0.8, shaft 20 +-1, pilot 2.0, a 16 x 6.5 connector).

**The SG90 solid is one servo's envelope.** The makers differ by about 1 mm (body length 22.2 / 22.7 / 22.8 / 23.1, tab span
32.0 / 32.2 / 32.3 / 31.75, tab underside 15.0 / 15.6 / 16 / 17, spline top 29.0 / 30.3 / 31), so nothing here is `verified`.
Frame: z along the spline, x=y=0 on its axis, z=0 the tab underside (the case hangs below to -17, so the tabs rest on a plate face and the case goes
through a cut-out). Two kinds of number, kept apart in the notes: PRINTED (TowerPro A-F; SparkFun tab 1.524, spline 4.668, hole 2.032, boss and
spline heights) and SCALED (shaft 5.8 mm from one end, to 0.2 mm, two drawings agree; hole centres 1.5 from the tab ends). One assumption:
the boss is drawn flush with the case end, so its diameter is 11.6 (2 x 5.8). The hole diameter is a reading of SparkFun's '(mount)' mark; the
other drawings scale it at 1.9 and 2.8. Cross-check that holds: the solid's span, 32.3 x 30.3, is TowerPro's E and A, though built from two makes.

**Not modelled / not found:** the second gear housing beside the boss, the sloped case top, the tab slots, the cable, the spline teeth; a printed
shaft position, hole spacing and boss diameter; the tooth count (21 on M5Stack, 23 on a gear-train diagram).

**The horn:** SparkFun's drawing gives overall lengths and heights of its single-arm (17.78 x 4.318), double-arm (28.804), cross (19.355 span, 4.293)
and circle (R 9.792, 3.937) horns. Hub diameter, arm width, hole pitch and diameter and the spline bore are in NO drawing read (TowerPro's and Rapid's draw
the cross horn with no numbers), so they are not entered and the horn has no body and no interfaces.

**NEMA 17 solid:** the chamfered corners are drawn by Bondtech but not dimensioned, so the body is a plain square. Body length and shaft length are that
one motor's (shaft 22 and 24 mm also seen); the D-flat, rear shaft and connector are not modelled.

Tests: `tests/test_parts_servo_motor.py` (data), `tests/test_kernel_parts_servo_motor.py` (placed on a plate: SG90 by `seat` + `shaft`, NEMA 17 by
`mounting_face` + `pilot`). `place_part` mates `seat` and `shaft`/`bore` only; the tab and NEMA `hole` interfaces are data.
