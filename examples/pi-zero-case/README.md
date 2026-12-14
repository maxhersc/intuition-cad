# Snap-fit case for a Raspberry Pi Zero 2 W

![The case cut through the middle: the board on its bosses, the lid's skirt and hook windows](picture.png)

A PETG case for the Raspberry Pi Zero 2 W, with the board screwed to four
bosses by M2.5 screws from the parts library, slots for the mini HDMI and the
two micro USB ports, and a lid that snaps on with two hooks in the end walls.

The board's size, holes and port positions come from the parts library entry
`rpi-zero-2-w` (the `part` tool shows it with its sources). The library records
no solid for it, so the board is a stand-in plate said to stand for the
library part (`add_body(..., kind="bought", library="rpi-zero-2-w")`), and
`check` says its shape is compared with nothing.

| File | What it is |
|---|---|
| `parts/case.py` | Case, lid, the board stand-in, four screws, and the board's `mount`. |
| `project.toml` | The printer and seven requirements. |
| `ATHENA.md` | The person's preferences. |

## Open it

> Build the case and check the project.

Then try:

> Add vent slots in the lid over the processor that still print without support.

> Make a version for the Raspberry Pi 4 Model B from the parts library.

## What the checks show

| Requirement | Measured |
|---|---|
| `holds-together`: board screwed down, lid stays on, it all comes apart | PASS: nothing slides 1.5 mm; apart: lid +z, board +z, case last (the hooks flexing is STATED in `snap`, not measured) |
| `connector-room`: 3.5 mm between board and lid | PASS, 3.80 mm |
| `lid-fits`: no shared volume between lid and case | PASS, 0 mm3 |
| `case-prints`: at most 5 mm2 of overhang | PASS, 0 mm2 |
| `case-no-thin-spots`: nothing narrower than a line | PASS, 0 mm3 |
| `case-islands`: every layer stands on the one below | PASS, 0 islands |
| `walls`: at least 1.6 mm | PASS, 2.00 mm |

The print check caught a real fault on the way: with the hooks in the long
walls, one hook window ran into a USB port slot, so its top could not bridge
(15.4 mm2 unsupported). The hooks moved to the end walls. The PCB thickness
(1.2 mm) and the board's 10 g are figures the library does not hold: the first
is in `P` to check against your board, the second is stated as a `guess`.
