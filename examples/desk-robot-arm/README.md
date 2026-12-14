# Desk robot arm, three servos

![The arm at yaw 30, shoulder 30 and elbow -45 degrees](picture.png)

A three-joint desk arm (base yaw, shoulder, elbow) driven by three TowerPro
SG90 micro servos from the parts library. Each servo is `bought`: its case is
the library's, it is `mount`ed in the link that carries it by two M2 screws
through its tabs, and the next link is held on its spline by an M2 horn screw.
The joints are declared between each link and the servo that drives it, so the
sweep, `held` and the joint loads read the arm as it goes together.

| File | What it is |
|---|---|
| `parts/arm.py` | Base, turret, upper arm, forearm, three servos, ten screws, three mounts and three joints. |
| `project.toml` | The printer and six requirements. |
| `ATHENA.md` | The person's preferences. |

## Open it

> Build the arm and check the project.

Then try:

> Lengthen the forearm until the shoulder needs 0.09 N.m with the 20 g load, and tell me the length.

> Run `simulate motion` with the shoulder servo lifting the arm from 0 to 90 degrees in one second.

## What the checks show

| Requirement | Measured |
|---|---|
| `holds-together`: every piece held; it comes apart with the screws out | PASS: nothing slides 1.5 mm; apart in the order forearm, S3, upper arm, S2, turret, S1, base |
| `joints-sweep`: each joint through its whole range, no self-collision | PASS, 853 poses over three joints, 20 part pairs |
| `shoulder-torque`: straight out with 20 g at the tip, under 0.09 N.m | PASS, 0.0432 N.m |
| `does-not-tip`: straight out with 20 g, the centre of mass 10 mm inside the base | PASS, 39.6 mm inside |
| `reach`: the forearm reaches 120 mm from the base block's top | PASS, 189.3 mm |
| `weight`: under 250 g | PASS, 157.7 g |

**Estimates, said as such.** The parts library gives the SG90's dimensions but
no torque, so the 0.09 N.m limit is stated in `project.toml` as a `guess` (half
the 1.8 kgf.cm stall torque sellers list) and the verdict says so; put your
servo's datasheet figure there. Each servo's 9 g is stated in the design with
the source the library entry's revision line cites. The sweep reports that each
horn screw already shares 6.3 mm3 with its servo's spline as built (no thread is
modelled), and counts only growth.
