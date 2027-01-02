# A robot, its charging dock and the room they are in

![The rover in its dock, the contacts down on its lid](picture.png)

Two designs that are made, controlled and placed apart, and tried together: a small
floor robot that looks for its dock with a camera and drives home, and the dock, which
feels it arrive and lowers two contacts on to it. They are tried in a **world**
([docs/sim/world.md](../../docs/sim/world.md)): a furnished room, with somebody walking
through it.

| File | What it is |
|---|---|
| `parts/rover.py`, `parts/dock.py` | The two designs. `parts/stool.py` is a third, a piece of furniture, put in the room twice. |
| `assemblies/charging.py` | The rover home in its dock, to see that they fit. |
| `worlds/room.py` | The room: walls, floorboards, a door, an armchair, a person, a lamp. All of it is made in Python; a model file (`.glb`, `.obj`, ...) goes in the same way, with `w.add`. |
| `worlds/home.py` | The test. Camera, distance sensor, voltage and a light beam in the dock; what counts as working; and the charge, which the other simulation on the same clock works out. |
| `controllers/rover.py`, `controllers/dock.py` | The code on each. They do not talk to each other, and neither is told where anything is. |
| `worlds/pictures.py`, `training/` | Where the rover's network comes from: 5000 pictures from its own camera in rooms made at random, and what learned from them (numpy). |
| `project.toml`, `ATHENA.md` | The printer and three requirements; the person's preferences. |

## Open it

> Build the rover and give me the design page.

Press **Try it** to watch it live, with what its camera sees in the corner. Then try:

> Put the rover behind the armchair and see if it still gets home.

> Turn the lamp down and make the camera grainier. When does it stop finding the dock?

> Add my own living room: it is in `scan.glb`.

> Replace the numpy network with a small PyTorch one from `.venv`, and train it on twice the pictures.

## What the checks show

| Requirement | Measured |
|---|---|
| `comes-home`: from across the room, waiting for somebody who walks by | PASS, charged after 18.5 s, never under 3.2 V |
| `comes-home-from-the-other-side`: from beside the furniture, in another light | PASS, charged after 19 s |
| `arm-clears`: the dock's arm swings down without touching the dock | PASS |

**It does not always get home.** Of six starting places tried, it failed from one: from
(1000, -900) mm it and the person ran into each other (they walk on, whatever is there) and it was not
home after 30 s. From (1300, 600) mm it was caught on a wing of the dock, backed out and
came again. To see it fail:

```json
{"query": "coupled", "args": {"world": {"file": "worlds/home.py", "args": {"from": [1000, -900, 90]}, "seed": 3}}}
```

To make the network again: `run_code` on `parts/dock.py` with `{"query": "motion", "args":
{"world": "worlds/pictures.py"}}`, then `python3 training/train.py`. On 500 pictures it never
saw it is right about whether the dock is there in 97 of 100, and off by 2.4 degrees and a
ninth of the distance.

**Estimates, said as such.** The motors, the servo, the 4 A charger and the 2.7 V limit are
guesses. The camera has a perfect lens and no blur; the room is plain, and a network trained
in it would have to be trained again on pictures of a real one. The contacts
have no resistance. Nothing was compared with a real robot.
