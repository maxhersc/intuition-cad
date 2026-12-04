"""The brief texts of the benchmark's own sheets, word for word.

`benchmark/sheets/<id>.json` is scored against the part built from the text
here, so a brief edited in one place only would be a different experiment from
the one the sheet measures. `hinged-box` is `baseline_run.BRIEFS`' (one of the
five baseline briefs, `BASELINE_BRIEFS.md`), `quad-frame` is the quoted brief
of `TREE_BRIEFS.md` section 1 (its three paragraphs, each joined into one
line, unchanged in wording), and `robot-arm` is the machine brief whose sheet
reads `joints.json` (`BENCHMARK.md`, "Joints"). `robot-arm-4` and
`quad-frame-open` are the harder, open ones (`BENCHMARK.md` 3.2). `shelf-bracket-load` and
`gearbox` are two function briefs written the way a person asks, whose sheets
measure whether the part does its job (`BENCHMARK.md` 3.3 and 3.4).

Since 2026-12-04 (`BENCHMARK_SPECS.md`) a brief states what the design
must DO, with numbers (what it lifts, how far it reaches and turns, what it
fits), and never how to build it: the wall thicknesses, the parallel axes, the
servo on each axis and the gear stages were taken out. The texts before are in
git; a run folder records which text it ran (`brief.json`).

Nothing here is imported by the scorer, and the scorer imports nothing of
Intuition CAD's. `tests/test_robot_arm_sheet.py` pins that each text still
agrees with its source.
"""

BRIEFS = {
    "hinged-box": (
        "A small hinged box for earrings and jewellery, 80 mm long × 60 mm "
        "wide × 45 mm tall outside, with 2 mm walls and a pin hinge along "
        "the back edge. 3D printed in PETG."),
    "quad-frame": (
        "A 5-inch FPV quadcopter frame, to be 3D printed, as separate parts "
        "that bolt together. Z is up and the front of the quad is +X. It is "
        "for 2207 motors (the 22 × 07 mm class), which mount on a 16 × 16 "
        "mm square of four M3 screws, and it carries 5.1-inch propellers. "
        "Motor centres are on a square 158 mm on a side (223 mm corner to "
        "corner), so the four arms leave the middle at 45° and each ends in "
        "a round motor boss 32 mm across.\n\n"
        "Make eleven bodies: two square plates, 100 × 100 × 3 mm, one under "
        "the other with 30 mm between them; four flat arms, 5 mm thick and "
        "22 mm wide; four round standoffs, 8 mm across and 30 mm long, with "
        "a 3.4 mm hole along the middle; and one camera mount. The arms lie "
        "on top of the bottom plate and each is held by four M3 bolts on a "
        "14 mm square, centred 36 mm out from the middle of the plate along "
        "the arm. The standoffs stand between the plates at (±12, ±36) mm "
        "and each is held by an M3 bolt through both plates. A "
        "flight-controller stack goes between the plates, on the usual 30.5 "
        "mm square of four M3 holes through both plates. A battery strap "
        "passes through two slots in the bottom plate, each at least 16 × 3 "
        "mm. The camera mount holds a 19 × 19 mm camera at the front, "
        "wholly between the plates, and bolts to the bottom plate with two "
        "M3 bolts. Every bolt hole is 3.2–3.6 mm, and no bolt is modelled: "
        "the holes just have to line up. The motors and propellers are not "
        "modelled either.\n\n"
        "No two bodies may overlap. Nothing may be thinner than 2 mm. The "
        "propeller discs may come no closer to each other than 20 mm, and "
        "may clear the frame by a margin the designer chooses. The whole "
        "frame must take no more than 125 cm³ of material. Export it as one "
        "STEP file with the eleven bodies separate."),
    "robot-arm": (
        "A 3D-printed desktop robot arm with three joints, in PLA at 1.24 "
        "g/cm³. Z is up and the table is z = 0. A fixed base sits flat on "
        "the table. Joint 1 (the base joint) turns everything above the "
        "base about the vertical axis through x = 0, y = 0; joint 2 (the "
        "shoulder) and joint 3 (the elbow) raise and lower the arm. With "
        "every joint at its starting position the arm points straight out "
        "along +X, horizontally, and its far tip is at least 150 mm from "
        "the base axis. In that pose, the hardest one for it, the arm must "
        "hold a 75 g weight at its far tip, and it must not tip over while "
        "it holds it. Each joint is driven by a TowerPro SG90 micro servo; "
        "take each as able to hold 0.15 N·m and to weigh 9 g. Model each "
        "servo as a stand-in body: a 23 × 12.2 × 29 mm block with a 5 mm "
        "diameter output shaft, 4 mm long, standing out of one of its 23 × "
        "12.2 mm faces, the shaft's centre 6 mm from one 12.2 mm edge of "
        "that face and centred across it. Make the base and each moving "
        "link separate parts, and declare the three joints. The base joint "
        "must turn at least 90° each way, and the shoulder and the elbow "
        "each at least 90° from the starting position, with no two parts "
        "overlapping at any point. Every body must fit on a 220 × 220 mm "
        "print bed and be at most 250 mm tall."),
    "robot-arm-4": (
        "A 3D-printed desktop robot arm with four joints, in PLA at 1.24 "
        "g/cm³. Z is up and the table is z = 0. A fixed base sits flat on "
        "the table and fits within a 120 × 120 mm square. Joint 1 (the base"
        " joint) turns everything above the base about the vertical axis "
        "through x = 0, y = 0; joint 2 (the shoulder), joint 3 (the elbow) "
        "and joint 4 (the wrist) raise and lower the arm. With every joint "
        "at its starting position the arm points straight out along +X, "
        "horizontally, and its far tip is at least 230 mm from the base "
        "axis. In that pose, the hardest one for it, the arm must hold a 20"
        " g weight at its far tip, and it must not tip over while it holds "
        "it. Each joint is driven by a TowerPro SG90 micro servo; take each"
        " as able to hold 0.15 N·m and to weigh 9 g. Model each servo as a "
        "stand-in body: a 23 × 12.2 × 29 mm block with a 5 mm diameter "
        "output shaft, 4 mm long, standing out of one of its 23 × 12.2 mm "
        "faces, the shaft's centre 6 mm from one 12.2 mm edge of that face "
        "and centred across it. Make the base and each moving link separate"
        " parts, and declare the four joints. The base joint must turn at "
        "least 90° each way, and the shoulder, elbow and wrist each at "
        "least 90° from the starting position, also all three together, "
        "with no two parts overlapping at any point. Every body must fit on"
        " a 220 × 220 mm print bed and be at most 250 mm tall."),
    "quad-frame-open": (
        "A 5-inch FPV quadcopter frame, to be 3D printed, as separate parts "
        "that bolt together. Z is up and the front is +X. It carries four "
        "2207-class motors, each mounting on a 16 × 16 mm square of four M3 "
        "holes, and 5.1-inch (130 mm) propellers. A flight-controller stack "
        "mounts on the usual 30.5 × 30.5 mm square of four M3 holes, and "
        "those holes must go through two separate plates, one above the "
        "other, so the stack sits between them. A battery strap passes "
        "through two slots in the bottommost part, each at least 16 × 3 mm, "
        "with nothing above the slot within 5 mm to block the strap. You "
        "choose the layout: the size and shape of the plates and arms, the "
        "wheelbase, and how the parts bolt together. Every bolt hole is 3.2 "
        "to 3.6 mm, and no bolt is modelled: wherever two parts bolt "
        "together, their holes line up through both. The motors and "
        "propellers are not modelled. No two bodies may overlap. The "
        "propeller discs, centred on the "
        "motor squares, must be at least 15 mm apart from each other. The "
        "whole frame must take no more than 110 cm³ of material. Export it "
        "as one STEP file with every body separate."),
    # The two briefs below are asked the way a person asks (BENCHMARK.md 3.3):
    # plain words, no coordinates, no dimension the designer should choose.
    "jewellery-box": (
        "A small hinged box for earrings, about 80 × 60 × 45 mm, 3D printed"
        " in PETG. The lid swings open at the back to at least 90°, stays "
        "on its hinge, and closes flat."),
    "arm-payload": (
        "A desktop robot arm with a turning base and two more joints, "
        "driven by SG90 micro servos. Its tip must reach at least 180 mm "
        "out from the middle of the turning base, and it must hold a 50 g "
        "weight at the tip with the arm stretched straight out, the hardest"
        " pose for it; show it stretched out like that. It just sits on the"
        " table and must not tip over while it holds the weight. The base "
        "must turn at least 90° each way, and the shoulder and the elbow at"
        " least 90° each, without the parts hitting each other. Take each "
        "servo as able to hold 0.15 N·m and to weigh 9 g, and the printed "
        "parts as PLA at 1.24 g/cm³. Model each servo as a plain block, "
        "about 23 × 12.2 × 29 mm."),
    "shelf-bracket-load": (
        "A wall shelf bracket, 3D printed in PETG as one piece. Z is up, the "
        "wall is the plane x = 0 and the bracket sticks out of it towards "
        "+X. It holds up a shelf 200 mm deep: with 5 kg standing at the "
        "shelf's front edge, 200 mm out from the wall, the front edge must "
        "not sink by more than 2 mm. Take PETG as E = 2 GPa with a yield of "
        "40 MPa, and keep the bending stress under half of the yield. The "
        "bracket reaches at least 150 mm out from the wall and has a flat "
        "back against the wall at least 40 mm wide and 40 mm tall. It is "
        "screwed to the wall with at least two 4 mm wood screws with 8 mm "
        "round heads. It must fit on a 220 × 220 mm print bed and be at "
        "most 250 mm tall."),
    "gearbox": (
        "A 3D-printed spur gearbox that slows a small motor down nine to "
        "one: the output shaft turns once for every nine turns of the input"
        " shaft, give or take 5 %. The input shaft and the output shaft "
        "each stick out of the housing at least 10 mm, so a pulley or a "
        "coupling can be fitted. The gears are ordinary straight-cut spur "
        "gears and they really mesh. Make the housing and every turning "
        "part (a gear, or gears on one shaft, with its shaft) separate "
        "parts, and declare how each one turns as a revolute joint. Turning"
        " the input half a turn must not make any gear run into the housing"
        " or into a part it should not touch. In PLA, and every body must "
        "fit on a 180 × 180 mm print bed and be at most 100 mm tall."),
}
