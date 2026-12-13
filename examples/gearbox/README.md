# Two-stage gearbox, 9:1

![The gearbox: a pinion, a compound gear and an output gear on a plate](picture.png)

A 12-tooth pinion drives a 36/12 compound gear, which drives a 36-tooth output
gear: 9:1 in two stages, module 1.5, standard 20 degree involute teeth with
0.15 mm backlash. One call, `ops.gear_train(teeth="12, 36/12, 36", ...)`, builds
the plate, every gear on its axle, and the parts, joints and motion links that
make the train turn together.

| File | What it is |
|---|---|
| `parts/gearbox.py` | The whole gearbox, with module, face width and plate thickness in `P`. |
| `project.toml` | The printer and five requirements. |
| `ATHENA.md` | The person's preferences. |

## Open it

> Build the gearbox and check the project.

Then try:

> Make it 16:1 with the same plate, and show me it still turns freely.

> Put a closed housing round the gears and check nothing touches it when it turns.

## What the checks show

| Requirement | Measured |
|---|---|
| `turns-freely`: the input turns one full turn, no gear touches another gear or the plate | PASS, no collision over 96 poses, every surface within 1 mm between samples, 6 part pairs |
| `teeth-clear-at-rest`: the pinion does not dig into the first wheel | PASS, 0 mm3 shared |
| `fits-the-shelf`: no longer than 125 mm | PASS, 121 mm |
| `light`: under 100 g of PLA | PASS, 77.4 g |
| `gears-print-flat`: the output gear has nothing narrower than a line | PASS, 0 mm3 |

The sweep turns the input one full turn, which turns the output a ninth of a
turn; ask for `from = 0, to = 3240` to see the output make a whole turn (it
takes about nine times as long). The gear links are the kernel's motion links:
teeth are checked for collision at each step, not for contact forces.
