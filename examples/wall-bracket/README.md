# Wall shelf bracket

![The shelf: two printed brackets under an oak plank, from below](picture.png)

A PLA shelf bracket checked by a real finite-element solve, and a shelf that
places two of them under an oak plank.

| File | What it is |
|---|---|
| `parts/bracket.py` | The bracket, designed lying on its side as it prints: an L with a diagonal brace and two 4.5 mm screw holes. |
| `parts/plank.py` | A 400 x 90 x 18 mm oak plank (`kind="stock"`). |
| `assemblies/shelf.py` | Two brackets 300 mm apart, turned upright with `use(..., rotate=(90, 0, 0))`, and the plank on top. |
| `project.toml` | The printer (`[print]`) and nine requirements. |
| `ATHENA.md` | The person's preferences, read by every request. |

## Open it

Copy this folder, open Claude Code in the copy (with Intuition CAD registered:
see the main README), and ask:

> Build everything here and run `check` on the whole project.

Then try:

> Make the bracket carry 250 N instead of 100 N with a safety factor of 2, and
> keep it under 60 g.

> Make the shelf 600 mm long with three brackets.

## What the checks show

`check scope=project` measured, on this kernel (`tests/test_kernel_examples.py`):

| Requirement | Measured |
|---|---|
| `shelf-load-stress`: safety factor of at least 2 under 100 N, away from the screws | PASS, safety factor 31.2 (FEM, 3 mm mesh) |
| `shelf-load-sag`: the tip moves under 3 mm | PASS, 0.064 mm |
| `light`: under 60 g of PLA | PASS, 45.9 g |
| `prints-without-support`: at most 30 mm2 of overhang | PASS, 12.2 mm2 (the tops of the two horizontal screw holes) |
| `nothing-too-thin`: nothing narrower than a line | PASS, 0 mm3 |
| `screw-holes`: two screw holes and the window behind the brace | PASS, 3 through-holes |
| `plank-sits-on-brackets` | PASS, 0 mm3 shared |
| `shelf-height`: the shelf's top at 108 mm | PASS, 108.000 mm |
| `shelf-weight`: under 700 g | PASS, 577.9 g |

**Estimates, said as such.** PLA's modulus (3.5 GPa), Poisson's ratio (0.36)
and yield (50 MPa) are written in `project.toml` with `source = "guess"`: the
check uses them and every verdict names them as the caller's own estimate. Put
your filament's datasheet values there with `source = "datasheet: ..."`. The
printer settings are a guessed common profile too. The solve treats the print
as solid and isotropic and the back face as fully held by the wall; the
answer says both.
