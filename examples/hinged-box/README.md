# Hinged box

![The box with its lid open at 75 degrees](picture.png)

A PETG tray and lid joined by a five-knuckle pin hinge (`ops.hinge`), with a
steel ISO 2338 4 mm dowel pin from the parts library through the knuckles, and
a 50 degree wedge under each of the tray's knuckles so the tray prints upright
with no support.

| File | What it is |
|---|---|
| `parts/box.py` | Tray, lid, hinge, pin and the revolute joint `lid hinge` (0 to 110 degrees). |
| `project.toml` | The printer and six requirements. |
| `ATHENA.md` | The person's preferences. |

## Open it

> Build the box and check the project.

Then try:

> Add a magnet pocket in the front of the tray and the lid, 6 x 3 mm, and check the walls.

> Show me the lid at 110 degrees, cut through the hinge.

## What the checks show

| Requirement | Measured |
|---|---|
| `lid-opens`: shut to 110 degrees with no collision | PASS, 130 poses, 1 part pair |
| `lid-clears-the-tray`: shut, no shared volume | PASS, 0 mm3 |
| `holds-together`: the pin keeps the lid, and it comes apart with the pin out | PASS: nothing slides 1.5 mm; with the pin out the lid lifts off +z, then the tray |
| `walls`: nothing thinner than 2 mm | PASS, 2.35 mm (the knuckles) |
| `tray-prints`: at most 50 mm2 of overhang | PASS, 40.5 mm2 |
| `light`: under 80 g | PASS, 74.9 g |

How it got there, which is the point of the checks: the first version printed
the pin and pressed it in, and `held` said the box could then never be taken
apart; its knuckle walls were 1.85 mm, under the 2 mm in `ATHENA.md`; and the
tray's knuckles hung 225 mm2 out over nothing. A library dowel pin, a 4 mm pin
(thicker knuckles) and the wedges fixed all three. The pin's mass (6.3 g) is
stated in the requirement as `calculated` from its volume, because the library
entry gives no density.
