# Boards (unit `boards`)

Three entries, all read by eye from Raspberry Pi Ltd's own mechanical drawings
(rendered to an image with `sips` and the dimension labels read), all
`single-source` (one publisher, one kind), retrieved 2026-11-07.

| id | board | size | holes (from corner) | ports entered |
|---|---|---|---|---|
| `rpi-5-b` | Raspberry Pi 5 | 85 x 56 | 3.5/3.5, 61.5/3.5, 3.5/52.5, 61.5/52.5; dia 2.7 | RJ45 y10.2, 2 USB stacks y29.1 and y47 (+x); USB-C x11.2, micro-HDMI x25.8 and x39.2 (-y) |
| `rpi-4-b` | Raspberry Pi 4 Model B | 85 x 56, corner radius 3.0 | same; dia 2.7 | USB stacks y9 and y27, RJ45 y45.75 (+x); USB-C x11.2, micro-HDMI x26.0 and x39.5 (-y) |
| `rpi-zero-2-w` | Raspberry Pi Zero 2 W | 65 x 30 | 3.5/3.5, 61.5/3.5, 3.5/26.5, 61.5/26.5 | mini-HDMI x12.4, micro-USB x41.4 and x54 (-y) |

Frame: origin at the corner where X and Y edges meet, X along the length, Z out
of the component side. Ports are interfaces with `facing`, `connector` (a
`CONNECTORS` name) and a frame whose numbers are params.

## Sources and their stated terms

- `rpi-pi5-mech`: https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-mechanical-drawing.pdf
  (redirects to pip-assets.raspberrypi.com, RP-008347-DS-1, created 2023-10-09).
  No licence statement. It says: "All dimensions are approximate and for
  reference purposes only. The dimensions shown should not be used for producing
  production data".
- `rpi-pi4-mech`: https://datasheets.raspberrypi.com/rpi4/raspberry-pi-4-mechanical-drawing.pdf
  (RP-008343-DS-1, PDF dated 2019-05-20). No licence or terms text.
- `rpi-zero2w-mech`: https://datasheets.raspberrypi.com/rpizero2/raspberry-pi-zero-2-w-mechanical-drawing.pdf
  (RP-008358-DS-1). Only "Note: all dimensions in mm".
All recorded as `facts` per the owner's decision for manufacturer drawings; none
of the drawings is reproduced.

## Agreement with `agents/design_knowledge.py` `BOARDS`

Pi 5 and Pi 4: size, all four hole centres and every port position agree
exactly (pinned in `tests/test_parts_boards.py`). The one difference: `BOARDS`
lists a Pi 4 3.5 mm audio jack at x 54.0; it is not dimensioned on the drawing
read, so the library entry leaves it out. `BOARDS` was not changed. The `Zero`
row in `BOARDS` (65 x 30, holes 3.5/61.5) agrees too, and a test compares size and holes
(its ports are not compared: BOARDS gives no positions).

## Not entered, and why

- Raspberry Pi Pico / Pico W, Arduino Uno R3, Arduino Nano, ESP32-DevKitC: not
  read this session. The Pico dimensions live in a 31-page datasheet, the others
  were not fetched; nothing is entered from memory. Pi 5's `BOARDS` neighbour
  Uno stays in `BOARDS` only.
- PCB thickness and component heights (tallest part): no drawing read states a
  reference plane for them; the Pi 4 drawing prints Z values (up to 16.0) only.
- Corner radius for Pi 5 and Zero 2 W, hole diameter for the Zero 2 W: not
  dimensioned on those drawings. Pi 5's "ø3" call-out (a fourth small hole by
  the header) is not entered.
- Connector types are identified from the outline shapes; the Zero 2 W's two
  micro-USB ports are not told apart (the drawing does not name them).
- Port height above the PCB and plug envelopes are not recorded.

## Not verified

Nothing is `verified`: each board has one source kind from one publisher. No
distributor/reference table was cross-checked. The renders were read visually;
the values were cross-checked by scale on the image (e.g. connector centres
within 0.2 mm of the labels) and against `BOARDS`.

## Library finding (not fixed here)

`part("Raspberry Pi Pico")` returns "ambiguous" among the three Pis, because
no word in it contains a digit; it should read as no match. A search change is
outside this unit.
