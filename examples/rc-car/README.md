# RC car, to drive and to follow a line

![The car with its front wheels turned](picture.png)

A small RC car, and two **worlds** to try it in. A world is a Python file of the
project that says what is around the design, what it senses there and what counts
as working ([docs/sim/world.md](../../docs/sim/world.md)). The car's own code sees
only what its sensors deliver.

| File | What it is |
|---|---|
| `parts/car.py` | Chassis, rear axle, four wheels, two steering knuckles, screws, and the bought parts as blocks. Five joints and a link between the front wheels. |
| `worlds/yard.py` | A 10 m yard with a ramp, a wet patch, cones, a ball and a breeze. **You drive**; in the agent's runs a script does. |
| `worlds/line.py` | A light floor with a closed line of black tape, and five reflectance sensors with noise, a delay and a spread between them. |
| `worlds/common.py` | The tyres, shared by both. |
| `controllers/rc.py`, `controllers/line.py` | The code on the car: stick to motor and servo; sensors to motor and servo. |
| `project.toml`, `ATHENA.md` | The printer and five requirements; the person's preferences. |

## Open it

> Build the car and give me the design page.

On the page choose `yard` and press **Try it**: W and S for the motor, A and D to
steer, or a game controller. Choose `line` to watch the car drive itself, and hold
Space to shove it off the line.

Then try:

> I drove it and it slid wide in the wet. Run my last drive again and tell me what happened.

> Make the line test harder: a dimmer floor, a gap in the tape, and a hill. Then fix the controller.

> Put the car on a slippery floor (`grip` 0.3) and find the fastest it can still follow the line.

## What the checks show

| Requirement | Measured |
|---|---|
| `follows-the-line`: once round on its own sensors and code | PASS, a lap in 7.35 s, never more than 28 mm off |
| `follows-it-in-glare`: with a lamp on the floor and a noisier converter | PASS, a lap in 7.39 s, never more than 36 mm off |
| `drives`: it moves off, corners and brakes in the yard, on its wheels | PASS, 1.46 m/s at most |
| `steers-clear`: to both stops with no wheel touching the chassis | PASS, 47 poses |
| `holds-together`: nothing falls off, and it comes apart | PASS, with the foam tape as stated |

A run that fails says why. With `{"file": "worlds/line.py", "args": {"grip": 0.3}}`:

    FAIL stays on the line: the bar was -122 mm off it after 0.35 of a lap, with the car at (-0.80, 0.98) m

**Estimates, said as such.** The motor, gearing, battery and sensor-bar figures are
guesses, named in every verdict that uses them, and the tyre's grip (0.8 to 0.9 dry,
0.35 wet) is an argument of the world. Put your own in before you trust a speed. The tyre is a
cylinder with a friction coefficient, the gears are a ratio, and the tie rod is a
link: none of them is a part here. Nothing was compared with a real car.
