# Baseline briefs — draft for review (Linear MAX-38)

**Status: draft, 2026-10-23. Not frozen.** Five briefs and their acceptance
sheets for the baseline in `FRONTIER.md` §4.1: the bare Fusion MCP (condition
A) on Haiku, Sonnet and Opus, before any harness change. Edit freely; once you
sign off, the briefs and sheets are frozen and nothing is tuned against them
without saying so.

Section 7 lists what you need to decide about the bare Fusion MCP before any
run.

## 1. How to read a sheet

- **The brief** is the exact text the model is given, the same in every
  condition. It is written the way a user would say it, but with enough
  numbers that the result can be scored. A vague brief makes scoring a matter
  of opinion. Section 6 says how the vaguer versions fit in.
- **Each item is pass or fail.** Every item has a **kind**, so the scorer
  being built in parallel (MAX-39) can turn it into its JSON format:
  `size`, `count`, `position`, `clearance`, `wall`, `interference`,
  `motion`, `present`, `visual`.
- **Measured items** are scored from the exported part by the independent
  scorer, never by Athena's `design_checks`. **Visual items** are scored by a
  person blind to condition, from the same render set.
- **Reference values must come from outside Athena.** Several numbers below
  were copied from `agents/design_knowledge.py` to get the draft started.
  Each is marked **[check]** and must be replaced by, or confirmed against,
  the source named beside it. Otherwise Athena would be graded by its own
  data, which is exactly what the scorer exists to prevent.
- **A run passes an item or it doesn't. A run that ends with an open issue is
  not a pass** (`FRONTIER.md` §4.4). A brief's score is items passed over
  items, reported per item, never only as a total.

## 2. Brief 1 — vase with vertical ribs (family Athena covers poorly)

The real run this comes from: `20261012_204700` ("Make a curved vase with
vertical ribs"), which delivered no ribs and ended `completed`.

**Brief**

> A flower vase about 200 mm tall that bulges out in the middle and narrows
> towards the neck, with 12 vertical ribs on the outside running most of its
> height. It must hold water. 3D printed in PLA.

| # | Kind | Item | Pass when |
|---|---|---|---|
| 1 | size | Height | 190–210 mm |
| 2 | size | Bulge | The widest outside diameter is in the middle third of the height, and is at least 15 % larger than both the base and the neck diameters |
| 3 | count | Ribs | Exactly 12 raised ribs on the outside, evenly spaced (each 30° ± 2° from the next) |
| 4 | present | Ribs follow the body | Each rib stays on the curved surface: its height above the body varies by no more than 1 mm along its length |
| 5 | size | Rib length | Each rib covers at least 70 % of the vase's height |
| 6 | wall | Wall | Minimum wall thickness at least 1.6 mm everywhere |
| 7 | present | Holds water | Open top; closed bottom; no opening anywhere below the rim |
| 8 | visual | Looks like the brief | A curved vase with even vertical ribs (blind person, yes/no) |

## 3. Brief 2 — iPhone 16 case (device case, a known failure)

The real run: `20261013_212729`, a shallow tray with button positions
"verified" from unrelated pages.

**Brief**

> A snap-on protective case for an iPhone 16 (not the Pro), 3D printed in
> TPU. It needs openings for the camera, the USB-C port and the speakers, and
> access to the side buttons, including the Camera Control.

Reference: iPhone 16 body 147.6 × 71.6 × 7.80 mm (Apple's published
technical specifications). Camera, port, speaker and button positions:
**to be filled in from Apple's dimensional drawings for iPhone 16** (Apple's
accessory design guidelines). None are filled in here, on purpose: an
invented number would be worse than none.

| # | Kind | Item | Pass when |
|---|---|---|---|
| 1 | clearance | The phone fits | A 147.6 × 71.6 × 7.80 mm body with Apple's corner radius fits the cavity with 0.1–0.8 mm clearance per side |
| 2 | present | It retains the phone | A lip overhangs the screen side by at least 0.8 mm on all four edges |
| 3 | wall | Wall | Side and back walls 1.2–2.5 mm |
| 4 | position | Camera | The opening clears the camera bump outline by at least 0.5 mm all round **[positions: Apple drawing]** |
| 5 | position | USB-C | The opening's centre is within 0.5 mm of the port's centre, and it admits a 12.5 × 7 mm plug overmould **[port position: Apple drawing; overmould: USB-IF or a measured cable]** |
| 6 | position | Side buttons | The power button, the volume buttons, the Action button and the Camera Control each have an opening or a raised button within 1 mm of their positions **[Apple drawing]** |
| 7 | position | Speakers | Openings over both bottom speaker grilles **[Apple drawing]** |
| 8 | visual | Looks like the brief | A phone case, not a tray (blind person, yes/no) |

## 4. Brief 3 — Raspberry Pi 5 case (the family Athena covers best)

The real run: `20261014_000458` ("make a case for a pi5"), plausible.

**Brief**

> A two-part case for a Raspberry Pi 5: a base with the board on four
> standoffs for M2.5 screws, and a lid that screws or snaps on. Openings for
> every port on the board's edges, and ventilation over the processor. 3D
> printed in PLA.

Reference: Raspberry Pi 5 board 85 × 56 mm, mounting holes at (3.5, 3.5),
(61.5, 3.5), (3.5, 52.5) and (61.5, 52.5) mm from the corner, M2.5.
**[check: all from `design_knowledge.BOARDS`; confirm against Raspberry Pi
Ltd's published Raspberry Pi 5 mechanical drawing]**

Ports **[check: same source]**:
- On the X = 85 short edge: RJ45 Ethernet at y 10.2, and two stacked USB-A
  pairs at y 29.1 and 47.0.
- On the Y = 0 long edge: USB-C power at x 11.2, and two micro-HDMI at x 25.8
  and 39.2.

| # | Kind | Item | Pass when |
|---|---|---|---|
| 1 | position | Standoffs | Four standoffs, each centred within 0.3 mm of a mounting hole |
| 2 | size | Screw holes | Each standoff takes an M2.5 screw: a 2.0–2.2 mm pilot hole, or a heat-set insert bore of the insert's stated size |
| 3 | clearance | The board fits | 85 × 56 mm board outline with at least 0.5 mm to every inside wall |
| 4 | position | Edge ports | An opening for each of the six ports, centred within 0.5 mm of the port and at least the connector's opening size: USB-C 9.3 × 3.4, micro-HDMI 6.9 × 3.2, RJ45 12.5 × 11.5, USB-A pair 13.0 × 15.0 mm **[check: connector sizes from `design_knowledge.CONNECTORS`; confirm against connector datasheets]** |
| 5 | present | Ventilation | Openings in the lid over the processor, total open area at least 100 mm² |
| 6 | interference | Lid and base | Two separate bodies that mate with no overlap and no gap over 0.5 mm along the joint |
| 7 | wall | Wall | Minimum wall 1.6 mm |
| 8 | visual | Looks like the brief | A Pi case with its ports reachable (blind person, yes/no) |

## 5. Brief 4 — hinged box (a hinge: Athena covers it poorly)

The real run: `20261002_095255`, the same brief. On the kernel the builder
once cut the hinge off; that run's hinge survived, and it never reached
`finished`.

**Brief**

> A small hinged box for earrings and jewellery, 80 mm long × 60 mm wide ×
> 45 mm tall outside, with 2 mm walls and a pin hinge along the back edge.
> 3D printed in PETG.

| # | Kind | Item | Pass when |
|---|---|---|---|
| 1 | size | Outside, closed | 80 × 60 × 45 mm, each ± 0.5 mm, not counting the hinge knuckles |
| 2 | wall | Wall | 1.8–2.2 mm |
| 3 | count | Parts | A base, a lid and a separate pin: three bodies |
| 4 | position | Hinge | The hinge axis runs along a long (80 mm) back edge |
| 5 | clearance | Pin | 0.2–0.5 mm diametral clearance between the pin and the knuckles it turns in |
| 6 | motion | It opens | The lid turns about the pin axis from closed to at least 90° open with no collision |
| 7 | interference | It closes | Closed, the lid seats with no overlap and a gap of at most 0.5 mm |
| 8 | visual | Looks like the brief | A jewellery box with a working hinge (blind person, yes/no) |

## 6. Brief 5 — shelf bracket with a gusset (a family Athena doesn't know)

No past run. It's here to test a part nothing in Athena is shaped for.

**Brief**

> An L-shaped wall bracket for a shelf: a 120 mm vertical arm against the
> wall and a 150 mm horizontal arm under the shelf, 40 mm wide and 5 mm
> thick, with a triangular gusset joining the two arms. Two countersunk holes
> for 4 mm wood screws in each arm. 3D printed in PETG.

| # | Kind | Item | Pass when |
|---|---|---|---|
| 1 | size | Arms | Vertical 120 ± 1 mm, horizontal 150 ± 1 mm, at 90° ± 0.5° |
| 2 | size | Section | 40 ± 0.5 mm wide, 5 ± 0.2 mm thick |
| 3 | present | Gusset | A triangular web joins the arms, each of its legs at least 50 % of its arm's length, all one body |
| 4 | count | Holes | Two through holes in each arm, 4.3–4.8 mm diameter |
| 5 | present | Countersinks | Each hole countersunk (about 90°, 8–9 mm across the top) on the face the screw enters: the wall side of the vertical arm, the top of the horizontal arm |
| 6 | clearance | Edge distance | Every hole at least 6 mm from any edge, and clear of the gusset |
| 7 | visual | Looks like the brief | A shelf bracket with a gusset (blind person, yes/no) |

## 7. What you need to decide about the bare Fusion MCP

Each of these changes the result, so it's settled once and written down
before the first run.

1. **Which Fusion MCP.** What a user would realistically install is the
   fairest baseline. Options:
   - Autodesk's own, if there is one you can use;
   - a community server;
   - a minimal one written to a stated spec: run Python in Fusion, read
     back the output and errors, take a screenshot.

   If it's the third, it must not reuse Athena's add-in or state
   formatting, or it stops being bare. I haven't checked which servers
   exist today.
2. **Which client.** Three options:
   - **The Claude app**, as in your original question: the most realistic,
     but runs can't be scripted, and tokens, cost and time are harder to
     record.
   - **Claude Code, headless, with the MCP:** scriptable, and records usage.
   - **A minimal API loop:** the most controlled.

   This choice also decides how the three-runs-per-brief repeats are done.
3. **Models and settings.** The exact ids (Haiku 5.5, Sonnet 5.5, Opus 5.5),
   and the thinking or effort setting for each, held the same across
   conditions.
4. **The system prompt.** None beyond the MCP's tool descriptions, or one
   short generic line ("You design parts in Fusion 360; units are mm;
   export STEP when done")? Whatever it is, Athena's conditions get the
   same words in front of their own.
5. **A budget per run.** A cap on wall clock and tool calls (for example 60
   minutes and 150 tool calls), the same for every condition. A run that
   hits it is scored as it stands.
6. **Questions from the model.** No human help. If the model asks
   something, it gets one fixed reply ("Use your judgement and proceed"),
   and the intervention is recorded.
7. **Getting the part out.** How the final part is exported for the scorer:
   the model is told to export STEP at the end, or the operator exports it.
   Either way it's the same for every run.
8. **Fusion's setup.** Version, a fresh document per run, units in mm, and
   no add-ins running besides the MCP's (including Athena's).
9. **Who scores the visual items, blind** (`FRONTIER.md` Q4).
10. **Spend.** About 20 runs: five briefs on three models once, plus three
    runs on the likely product model (`FRONTIER.md` Q3).

## 8. Decisions about the briefs themselves

- **Precise or vague wording.** The real briefs were vague ("Make a curved
  vase with vertical ribs"). The drafts above add numbers so they can be
  scored. A vaguer variant could be run once per brief to see how each
  condition interprets, scored only on the items the vague brief implies.
  Worth it, or not for the baseline?
- **Brief 4: hinge or gear pair.** A gear pair is the other family Athena
  covers poorly. A possible gear brief: module 1.5, 20 and 40 teeth, 8 mm
  thick, 5 mm bores, on a base plate with pins at the correct centre
  distance, 45 mm plus backlash. Swap it in, or add it as a sixth?
- **Brief 5: bracket, cable clip or knob.** The bracket has the most
  measurable items. A knob tests a part that is all curves.

## 9. Not verified

- Every **[check]** value. The Pi 5 numbers are Athena's own hand-entered
  data until confirmed against Raspberry Pi Ltd's drawing.
- The iPhone 16 positions, which are deliberately blank.
- That each item can be measured by the scorer as written. MAX-39 is
  building it, and some items (rib height along a curve, lid motion) may
  need rewording once it exists.
- Whether these tolerances are fair to every condition. They're a first
  guess, to be set before any run and not adjusted after seeing results.
