# Example projects

Seven small projects, each a folder you can copy and open in Claude Code with
Intuition CAD registered. Each has its designs in `parts/` (and `assemblies/`),
a `project.toml` whose `[[requirement]]` items `check scope=project` measures,
an `ATHENA.md` with the printer and preferences, and a README saying what to ask.

| Example | What it shows |
|---|---|
| [`wall-bracket/`](wall-bracket/) | A PLA shelf bracket under a 100 N load, checked by a finite-element solve; an assembly placing two under an oak plank. |
| [`gearbox/`](gearbox/) | A two-stage 9:1 spur gearbox from one `gear_train` call, swept a full input turn with no collision. |
| [`hinged-box/`](hinged-box/) | A box with a pin hinge and a library dowel pin: the lid swept to 110 degrees, held, taken apart, print-checked. |
| [`desk-robot-arm/`](desk-robot-arm/) | A 3-servo arm with library SG90 servos mounted by screws: sweep, joint torque, balance, reach. |
| [`pi-zero-case/`](pi-zero-case/) | A snap-fit case for a Raspberry Pi Zero 2 W from the parts library, print-checked layer by layer. |
| [`rc-car/`](rc-car/) | A small RC car in two worlds of the project's own: a yard to drive it in yourself on the design page, and a taped line it follows on five noisy sensors. |
| [`dock-robot/`](dock-robot/) | A robot and its charging dock, two designs each with its own code, in a furnished room somebody walks through: it finds the dock by camera with a small trained network, docks and is charged. |

Every requirement in every example passes on the kernel; `tests/test_kernel_examples.py`
builds each one through the real server and fails if any requirement FAILS.
Figures that are estimates (a filament's modulus, a servo's torque limit, the
printer profile) are stated with `source = "guess"` and every verdict that uses
one names it; replace them with your own datasheet values.

To use one: copy the folder somewhere of your own, `cd` into it, start Claude Code,
and ask it to build everything and check the project.

```bash
cp -r examples/gearbox ~/my-gearbox
```

```bash
cd ~/my-gearbox && claude
```

The pictures are drawn by the server's own `render`
(`ATHENA_EXAMPLES_PICTURES=1 python3 tests/test_kernel_examples.py` redraws them).
