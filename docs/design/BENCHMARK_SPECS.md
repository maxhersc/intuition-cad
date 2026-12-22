# Briefs as specifications, sheets that score the output (design note, 2026-12-04)

The owner, 2026-12-04:

- "It shouldn't evaluate if an agent follows some path we think is right. It should just evaluate the quality of the output: weight, strength, and any relevant things like balance, or freedom of movement for robotic arms."
- "Change the prompts to include specifications the designs have to meet, like an arm that can lift a certain weight, and have a certain range of motion."

Step one is done (`342e9e4`): `arm-payload` and `jewellery-box` lost the items their briefs never stated. This note is step two, every brief. **Nothing below is built until the owner says yes**; the numbers in particular are proposals.

## The rules

1. **A brief states what the design must DO, with numbers**, plus the constraints a person really has:
   - what it lifts, how far it reaches, how far each joint turns, what it fits or attaches to;
   - the bought parts it uses, with their rating and weight;
   - the material, the print bed, and a material or weight budget.
2. **A brief never says how to build it.** That rules out wall thicknesses, pins, gussets, the number of gear stages, parallel axes and a servo on each axis.
3. **Format rules stay, because the scorer needs them.** These are:
   - Z up;
   - where the base sits;
   - "make the moving parts separate and declare the joints";
   - "model the servo as a block of this size".

   They describe how the answer is handed in, not the design.
4. **A sheet item scores only one of two things:**
   - a number the brief states;
   - a quality every design is better for, with no number of ours that could be tuned. Examples: no overlap, it turns without hitting, it stays together, it can be assembled.

   Every limit comes from the brief.
5. **Figures** carry what is better without a limit, compared between designs and never judged:
   - weight or material;
   - torque margin and tipping margin;
   - deflection margin and stress margin.
6. **The standing `held` sheet (stays together, comes apart) applies to every machine, unchanged.**

## Brief by brief

**Arms.** All three use the SG90 stand-in, a 0.15 N·m rating, 9 g per servo and PLA at 1.24 g/cm³. The torque is checked with the arm straight out, the hardest pose for a lift. Shared changes:
- **Keeps** `holds-payload`, `no-tipping`, `no-collision` and `no-overlap`.
- **Drops** the parallel-axes, servo-on-axis and wall items, which were sheet-only.
- **Figures:** weight, torque margin and tipping margin.

| brief | the specification (new text in bold) |
|---|---|
| `arm-payload` | Turning base and two more joints; **reach at least 180 mm**; **holds 50 g at the tip straight out**; must not tip; **base turns at least 90° each way, the shoulder and the elbow at least 90° each**. Was "about 180 mm" and "a quarter turn": now stated as numbers. |
| `robot-arm` | Three joints, base axis at x = 0, y = 0 (format); **reach at least 150 mm**; **holds 75 g at the tip straight out** (a heavy lift: the shoulder needs about 0.13 of its 0.15 N·m, so the arm has to be light); base ±90°, shoulder and elbow 90° each; must not tip; bed 220 × 220 × 250 mm. **Removed:** parallel axes, servo shaft = joint axis, servo in a pocket, 2 mm walls. |
| `robot-arm-4` | Four joints; **reach at least 230 mm**; **holds 20 g at the tip straight out**; base within 120 × 120 mm; must not tip; base ±90°, the other three 90° each, also together; same bed. **Removed:** as for `robot-arm`. |

**Other machines and parts:**

| brief | the specification (new text in bold) | sheet |
|---|---|---|
| `jewellery-box` | About 80 × 60 × 45 mm, PETG; **the lid opens to at least 90° at the back, stays on its hinge, and closed sits flat on the box**. | Unchanged from `342e9e4` (`lid-on` is already there); the 90° and "stays on" become the brief's own words. |
| `gearbox` | 9:1 ±5 %, shafts out ≥ 10 mm, spur gears that really mesh, turning parts separate with declared joints (format), input half a turn with no collision, bed 180 × 180 × 100 mm. **Removed:** "in two stages", "no housing wall thinner than 2.5 mm". | **Drops** `gears` (≥ 4, the two stages) and `wall`. **Keeps** ratio, meshing, shafts out, no collision and the bed. **Figure:** material volume. |
| `quad-frame-open` | As now, minus **"Nothing may be thinner than 2 mm"**. The 110 cm³ material budget, the hole patterns (what the motors and stack bolt to), the strap slots and the prop spacing are the person's specs and stay. | **Drops** `wall`. **Figure:** material volume. |
| `shelf-bracket-load` | Already a performance brief (5 kg, ≤ 2 mm sag, stress under half the yield, ≥ 150 mm out, screws). **Removed:** "Nothing may be thinner than 3 mm". | **Drops** `wall`. **Figures:** volume, deflection margin, stress margin. |

**Proposed for retirement from quality A/Bs, not deleted.** Each one's sheet scores obedience to a drawing:

| brief | why | replaced by |
|---|---|---|
| `quad-frame` | Eleven bodies at given sizes and places. | `quad-frame-open` |
| `hinged-box` | 2 mm walls, a pin hinge, three bodies. | `jewellery-box` |
| `shelf-bracket` | 5 mm thick, a gusset, countersinks. | `shelf-bracket-load` |

They stay in the repository for what they were for: the agent tree, and the Fusion baseline comparison (`BASELINE_BRIEFS.md`).

**Baseline briefs kept, walls dropped** (`vase`, `iphone16-case`, `pi5-case`):
- What the person asks for stays. The vase holds water and has 12 ribs. The phone fits and every opening is there. The Pi sits on its four holes, every port is open, and there's ventilation.
- The wall items go, because none of these briefs states a wall.
- `pi5-case` keeps `screw-holes`. It accepts either a pilot hole or a heat-set insert, so it asks that an M2.5 screw can go in, not how.

## Consequences

- **Old runs aren't comparable on changed briefs.**
  - exp1–exp4 and today's A/B used the old texts; git keeps them.
  - A table that pools old and new runs of one brief would be wrong, so `experiment.py` will record a brief version in every run folder and the table will keep versions apart.
- **The research report** (`benchmark/research/REPORT.md`) is left exactly as it is.
- **The torque check assumes the servo drives its joint directly.**
  - A geared or belt-driven joint is judged against the servo's rating at the joint. With a reduction, that is conservative: it may fail a design that would hold.
  - The brief says nothing about transmission, so this is stated in the sheet's note and in the answer, not fixed.
- **Not measurable by the scorer today, so not in any spec:**
  - a gear's tooth strength or the torque a gearbox transmits;
  - a quad frame's stiffness or crash strength;
  - a box hinge's durability.

  Each could be a figure later, from the kernel's finite-element solver.

## Commits, once approved

1. **The briefs** (`benchmark/briefs.py`, `BASELINE_BRIEFS.md` for the three walls) and a brief version in run folders.
2. **The arm sheets** (`robot-arm`, `robot-arm-4`, the `arm-payload` wording): items, figures and tests (`test_robot_arm_sheet`, `test_robot_arm_4_sheet`, fixtures, kernel runs).
3. **`gearbox`, `quad-frame-open` and `shelf-bracket-load`**: items, figures and tests.
4. **The baseline sheets' walls**, the retirement marks, and `BENCHMARK.md`.
5. **A rerun of the A/B**, 10 runs per version, on `robot-arm` (the heavy lift) and `gearbox`.

## Not verified

- **That 75 g on `robot-arm` and 20 g on `robot-arm-4` are achievable** by a printed arm on SG90s. These are worked by hand above, not built.
- **That the new briefs tell designs apart better** than the old ones. Only a run shows that.
