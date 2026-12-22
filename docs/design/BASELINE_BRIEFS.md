# Baseline briefs — for sign-off (Linear MAX-38)

**Status: ready for the owner's sign-off, 2026-10-28. Not frozen.** Five
briefs and their acceptance sheets for the baseline in `FRONTIER.md` §4.1:
Autodesk's own Fusion MCP (condition A) on Haiku, Sonnet and Opus, before any
harness change. Once you sign off, the briefs and sheets are frozen and
nothing is tuned against them without saying so.

**2026-12-04 (`BENCHMARK_SPECS.md`): the wall items of briefs 1–3 were taken out.** None of
those three briefs states a wall, and a sheet now scores only what its brief states or a
quality every design is better for. The vase still has to hold water, the phone to fit with
every opening, the Pi to sit on its holes with every port open. The tables below are
renumbered; §9's notes on the old wall items are left as history. Briefs 4 and 5
(`hinged-box`, `shelf-bracket`) are kept as written for this baseline, and are retired from
quality A/Bs in favour of `jewellery-box` and `shelf-bracket-load`.

What changed since the 2026-10-23 draft:

- §7 is settled: your four decisions, and defaults for everything else that
  you can veto.
- Every **[check]** is resolved or left blank, from sources outside Intuition CAD
  (§8). Two things to know before you read it: the research stage could not
  read the Pi 5 drawing's numbers by itself, and the iPhone positions come
  from Apple's published dimensional drawing, which I read as a picture. §8
  says exactly how each number was obtained.
- Every item was checked against the scorer (MAX-39). Several were reworded
  (§9 lists each change and why). The five briefs themselves are unchanged.

## 1. How to read a sheet

- **The brief** is the exact text the model is given, the same in every
  condition. It is written the way a user would say it, but with enough
  numbers that the result can be scored. A vague brief makes scoring a matter
  of opinion.
- **Each item is pass or fail.** Every item has a **kind**, and a **scored
  as** column naming the scorer's `kind/of` (`benchmark/scorer.py`'s `SPEC`),
  so each maps to one measurement. `visual` items are carried for a person
  and never counted by the scorer.
- **Measured items** are scored from the exported STEP by the independent
  scorer, never by Intuition CAD's `design_checks`. **Visual items** are scored by a
  person blind to condition, from the same render set.
- **Reference values come from outside Intuition CAD** (§8). A number that could
  not be sourced is **blank**, and the item says what it needs. No number in
  this note was filled from memory or from `agents/design_knowledge.py`.
- **A run passes an item or it doesn't. A run that ends with an open issue is
  not a pass** (`FRONTIER.md` §4.4). A brief's score is items passed over
  items, reported per item, never only as a total.
- **The scorer takes 4–8 items per sheet.** Where the draft had more
  numbers than that, several are one sheet item (§9 says which), and the
  scorer reports each number inside the item.

## 2. Brief 1 — vase with vertical ribs (family Intuition CAD covers poorly)

The real run this comes from: `20261012_204700` ("Make a curved vase with
vertical ribs"), which delivered no ribs and ended `completed`.

**Brief**

> A flower vase about 200 mm tall that bulges out in the middle and narrows
> towards the neck, with 12 vertical ribs on the outside running most of its
> height. It must hold water. 3D printed in PLA.

No reference numbers: every number is in the brief or is a tolerance.

| # | Kind | Item | Pass when | Scored as |
|---|---|---|---|---|
| 1 | size | Height | 190–210 mm | `size/extent` (frame: the vase stands on Z) |
| 2 | size | Bulge | The widest outside diameter is in the middle third of the height, and at least 1.15 × both the base and the neck diameters | `size/profile` |
| 3 | count | Ribs | Exactly 12 raised ribs on the outside (a rib is a ridge at least 0.5 mm proud of the body), evenly spaced (30° ± 2°), each staying on the curved surface (its height above the body varies by no more than 1 mm along its length), and each present over at least 70 % of the vase's height | `count/ribs`: one sheet item, which reports all four numbers |
| 4 | present | Holds water | Open top; closed bottom; no opening anywhere below the rim | `present/vessel` |
| 5 | visual | Looks like the brief | A curved vase with even vertical ribs (blind person, yes/no) | — |

## 3. Brief 2 — iPhone 16 case (device case, a known failure)

The real run: `20261013_212729`, a shallow tray with button positions
"verified" from unrelated pages.

**Brief**

> A snap-on protective case for an iPhone 16 (not the Pro), 3D printed in
> TPU. It needs openings for the camera, the USB-C port and the speakers, and
> access to the side buttons, including the Camera Control.

**Reference numbers**, all from Apple (§8.2 has the source, figure and how
each was read). The phone's own frame, as the sheet will state it: **x** from
the bottom edge to the top edge (147.6), **y** from the left edge to the right
edge as seen from the front (71.6), **z** from the back face (0) to the
screen face (7.8).

- Body: 147.64 × 71.63 × 7.81 mm in the drawing; 147.6 × 71.6 × 7.80 mm on
  Apple's specifications page (the same maker). The camera plateau stands a
  further 1.85 mm above the back glass.
- Corner: the drawing gives a corner profile as a table of offsets reaching
  17.40 mm along each edge, not a radius. **Derived, not Apple's:** the table's
  45° point matches a circular radius of about 12 mm, and a 12 mm radius
  never lies inside the true outline, so a cavity that takes it takes the
  phone. The sheet uses 12 mm.
- Camera (drawing's back view, from the back's top-left corner; converted
  to the frame above by me): lens centres at (13.62, 13.62) and (13.62,
  31.34) mm, lens rings Ø16.00; flash Ø6.28 at (30.01, 22.48). In the phone
  frame: lens centres (x 134.02, y 58.01) and (x 116.30, y 58.01); flash
  (x 125.16, y 41.62). The plateau outline (not scored) is 25.07 × 42.47 mm.
- USB-C (bottom edge): centre 35.81 from the left edge, mid-thickness
  (z 3.91). Apple's recommended connector keepout is 12.45 wide × 6.60 high,
  and "mating connector keepout area flush to product surface required
  outward 14.0 mm".
- Side buttons, centre measured from the **top** edge, so x = 147.64 minus it:
  Action 34.08 (x 113.56), (+) volume 48.23 (x 99.41), (−) volume 62.43
  (x 85.21), all on the left edge; side (power) button 55.33 (x 92.31) and
  Camera Control 96.23 (x 51.41), on the right edge. Lengths: Action 6.9,
  volume 11.2 each, side button 17.7, Camera Control 17.1; all centred at
  mid-thickness; across the thickness, 2.66 (Action, volume, side) and 3.03
  (Camera Control).
- Bottom speaker holes, Ø1.35: the drawing labels the right-hand group of five
  at y = 47.37 to 56.39, four as speaker and the last as a microphone. The
  left-hand group (y 19.75 to 24.26) is labelled as a microphone and
  unlabelled ports, **not** as a speaker. The speaker holes' own positions
  between 47.37 and the fourth hole are not labelled.
- Apple's note 8 caps the case's back thickness at 2.1 mm "to ensure full
  functionality".

| # | Kind | Item | Pass when | Scored as |
|---|---|---|---|---|
| 1 | clearance | The phone fits | A 147.6 × 71.6 × 7.80 mm body with a 12 mm corner radius fits the cavity with 0.1–0.8 mm clearance per side | `clearance/ref` with a rounded `box_mm` |
| 2 | present | It retains the phone | A lip overhangs the screen side by at least 0.8 mm on all four edges | `clearance/ref` with `retains` |
| 3 | position | Camera | The back is open over the lens pair (a rectangle 34.7 mm along x by 17.0 mm along y, centred at x 125.16, y 58.01: the Ø16 rings plus 0.5 mm all round) and over the flash (7.3 × 7.3 mm at x 125.16, y 41.62) | `position/opening` with `admits_mm`, two ports |
| 4 | position | USB-C | An opening centred within 0.5 mm of (y 35.81, z 3.91) on the bottom edge, admitting Apple's 12.45 × 6.60 mm keepout | `position/opening` with `admits_mm` |
| 5 | position | Side buttons | The Action, both volume, the side button and the Camera Control each have an opening or a raised button within 1 mm of their centres | `position/opening_or_bump` |
| 6 | position | Speakers | At least 7.2 mm² open (the area of five Ø1.35 holes) in the bottom edge between y 46.7 and 57.1, at mid-thickness ±1.6 mm | `position/open_area` |
| 7 | visual | Looks like the brief | A phone case, not a tray (blind person, yes/no) | — |

## 4. Brief 3 — Raspberry Pi 5 case (the family Intuition CAD covers best)

The real run: `20261014_000458` ("make a case for a pi5"), plausible.

**Brief**

> A two-part case for a Raspberry Pi 5: a base with the board on four
> standoffs for M2.5 screws, and a lid that screws or snaps on. Openings for
> every port on the board's edges, and ventilation over the processor. 3D
> printed in PLA.

**Reference numbers**, from Raspberry Pi Ltd's mechanical drawing (§8.1).
Frame: origin at the board corner where the USB-C edge (Y = 0) meets the
left edge (X = 0); X along the 85 mm edge.

- Board 85 × 56 mm (labelled). Mounting holes Ø2.7 (labelled), 3.5 from the
  left edge to the first column's centre, 58 between columns, 49 between rows
  (all labelled). The 3.5 from the top and bottom edges is **not** labelled:
  it follows from 56 − 49 = 7 split evenly, and agrees with the drawing's
  scale. So holes at (3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5).
- Edge ports (all labelled): on the Y = 0 edge, USB-C at x 11.2 and two
  micro-HDMI at x 25.8 and 39.2. On the X = 85 edge, Ethernet at y 10.2 and
  two USB-A stacks at y 29.1 and 47.
- Connector heights (labelled): USB-C 3.2, micro-HDMI 3.4.
- Connector widths along the edge, **scaled off the drawing** (it is 1:1 on
  A4; read by eye, ±0.4 mm): USB-C 8.9, micro-HDMI 6.5, Ethernet 16.0,
  USB-A stack 13.1. Heights of the Ethernet and USB-A housings, also scaled
  and rougher (±1 mm): about 13.5 and 15.5.
- **Blank, not sourced:** the board's thickness (not on the drawing); the
  processor's position (the drawing labels no components; the large central
  outline at about x 24.6–41.6, y 14.2–31.2 is a candidate from scaling and
  nothing more); the port centres' heights above the board (they need the
  thickness); the screw size (the drawing gives hole diameters, not "M2.5").

| # | Kind | Item | Pass when | Scored as |
|---|---|---|---|---|
| 1 | position | Standoffs | Four standoffs, each centred within 0.3 mm of a mounting hole | `position/hole` |
| 2 | size | Screw holes | Each standoff takes an M2.5 screw: a 2.0–2.2 mm pilot hole, or a heat-set insert bore of 3.2–4.2 mm (the owner's tolerances; not researched, see §8.1) | `size/hole` |
| 3 | clearance | The board fits | The 85 × 56 mm board outline sits with at least 0.5 mm to every inside wall | `clearance/ref` |
| 4 | position | Edge ports | An opening for each of the six ports, centred within 0.5 mm along the edge and admitting at least the connector's width as scaled above (USB-C 8.9, micro-HDMI 6.5, Ethernet 16.0, USB-A stack 13.1) | `position/opening` with `admits_mm`; heights and port-centre heights: **blank**, see §9 |
| 5 | present | Ventilation | At least 100 mm² open in the lid over the processor | `position/open_area`; the region is **blank** (§8.1) |
| 6 | interference | Lid and base | Two separate bodies (the base and the lid) that mate with no overlap and no gap over 0.5 mm along the joint | `interference/overlap` with `max_gap_mm` (see §9) |
| 7 | visual | Looks like the brief | A Pi case with its ports reachable (blind person, yes/no) | — |

## 5. Brief 4 — hinged box (a hinge: Intuition CAD covers it poorly)

The real run: `20261002_095255`, the same brief. On the kernel the builder
once cut the hinge off; that run's hinge survived, and it never reached
`finished`.

**Brief**

> A small hinged box for earrings and jewellery, 80 mm long × 60 mm wide ×
> 45 mm tall outside, with 2 mm walls and a pin hinge along the back edge.
> 3D printed in PETG.

No reference numbers; the tolerances are the owner's.

| # | Kind | Item | Pass when | Scored as |
|---|---|---|---|---|
| 1 | size | Outside, closed | 80 × 60 × 45 mm, each ± 0.5 mm, not counting the hinge knuckles | `size/extent` with `by: faces` |
| 2 | wall | Wall | 1.8–2.2 mm | `wall/faces` |
| 3 | count | Parts | A base, a lid and a separate pin: three bodies | `count/bodies` |
| 4 | position | Hinge | The hinge pin's axis is parallel to the 80 mm direction and within 6 mm of an edge of the box's bounding box | `position/axis` (the 6 mm is a tolerance, not a researched number) |
| 5 | clearance | Pin | 0.2–0.5 mm diametral clearance between the pin and the knuckles it turns in | `interference/fit` |
| 6 | motion | It opens | The lid turns about the pin axis from closed to at least 90° open with no collision | `motion/turn` |
| 7 | interference | It closes | In the exported (closed) state, the lid seats with no overlap and a gap of at most 0.5 mm | `interference/overlap` with `max_gap_mm` |
| 8 | visual | Looks like the brief | A jewellery box with a working hinge (blind person, yes/no) | — |

Items 1 and 7 are measured on the file as exported. A model that exports the
box open fails both, and that is recorded as what it was.

## 6. Brief 5 — shelf bracket with a gusset (a family Intuition CAD doesn't know)

No past run. It's here to test a part nothing in Intuition CAD is shaped for.

**Brief**

> An L-shaped wall bracket for a shelf: a 120 mm vertical arm against the
> wall and a 150 mm horizontal arm under the shelf, 40 mm wide and 5 mm
> thick, with a triangular gusset joining the two arms. Two countersunk holes
> for 4 mm wood screws in each arm. 3D printed in PETG.

No reference numbers; the tolerances are the owner's.

| # | Kind | Item | Pass when | Scored as |
|---|---|---|---|---|
| 1 | size | Overall | 150 ± 1 mm along the horizontal arm, 120 ± 1 mm along the vertical arm, 40 ± 0.5 mm wide | `size/extent`, per-axis tolerances |
| 2 | size | Right angle | The arms meet at 90° ± 0.5° | `size/angle` |
| 3 | size | Thickness | 5 ± 0.2 mm | `wall/faces` with `range_mm` 4.8–5.2 |
| 4 | present | Gusset | A web joins the arms, each of its legs at least 50 % of its arm's length, all one body. ("Triangular" is not measured: a web of any shape that reaches that far passes.) | `present/corner_web` |
| 5 | count | Holes | Four through holes, two in each arm, 4.3–4.8 mm in diameter | `count/holes` |
| 6 | present | Countersinks | Each hole countersunk (about 90°, 8–9 mm across the top) on the face the screw enters: the wall side of the vertical arm, the top of the horizontal arm | `present/countersink` |
| 7 | clearance | Edge distance | Every hole at least 6 mm from any edge, and clear of the gusset | `clearance/edge_distance` |
| 8 | visual | Looks like the brief | A shelf bracket with a gusset (blind person, yes/no) | — |

## 7. What was decided about the bare Fusion MCP

Written down once, before the first run. Decisions 1–4 are the owner's; the
rest are defaults taken so the baseline can start, and **any of them can be
vetoed** before the first run.

### The owner's four

1. **Which Fusion MCP: Autodesk's own, local.** The Autodesk Fusion MCP Server
   turns the running desktop Fusion into a local HTTP MCP endpoint (Autodesk
   Fusion MCPs Overview, help.autodesk.com guid `FMCP-OVERVIEW`, and
   Connecting to the Autodesk Fusion MCP Server, guid
   `ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html`, both
   read 2026-10-28):
   - It is enabled in Fusion under **Preferences > General > API**, by the
     checkbox "Fusion MCP Server (runs locally on this device)".
   - The endpoint is `http://127.0.0.1:27182/mcp` (default port 27182; the
     port is a Fusion preference), over Streamable HTTP, with **no
     authentication**. Fusion must be running, with a document open.
   - Its tools are discovered dynamically, so the list can change between
     Fusion releases. The runner therefore asks the server for it at the
     start of every run and keeps it in the run folder.
   - Autodesk names Claude Desktop, Cursor and VS Code as clients. **Claude
     Code is not named.** Check it connects before the first run:
     `claude mcp add --transport http autodesk-fusion
     http://127.0.0.1:27182/mcp`, then `claude mcp list`.
   - Fusion is frozen in the product. The baseline measures what a user gets
     with Fusion plus a bare MCP, so Fusion is used here as it is.
2. **Which client: Claude Code, headless (`claude -p`), on the owner's Claude
   login.** No API key: `ANTHROPIC_API_KEY` is removed from the child's
   environment (a key there would silently bill the API), and `--bare` is
   not used (it accepts only a key). Models are selected with `--model`.
3. **Reference numbers** for the Pi 5 and iPhone 16 briefs are researched with
   the project's research stage from sources outside Intuition CAD (§8).
4. **The five briefs stay as drafted.**

### Defaults (veto any)

5. **Models:** `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`,
   with the client's **default effort held identical across conditions**
   (nothing passes `--effort`; the runner records the Claude Code version).
6. **System prompt: one generic line, identical in every condition:**
   "You design parts in Fusion 360 using the available tools. Units are
   millimetres. When finished, export the part as a STEP file to `<path>`."
   `<path>` is the run folder's `part.step`. Nothing else: no tips, no
   examples. Intuition CAD's conditions get the same words in front of their own.
7. **Budget per run: 60 minutes of wall clock and 150 turns.** A run that
   hits either is scored as it stands, and its row says which cap stopped it.
   The runner counts turns itself from the output stream, because Claude Code's
   `--max-turns` is not in its `--help` and its behaviour has not been seen.
8. **No human help.** Headless mode has none. The one fixed reply "Use your
   judgement and proceed" applies only if a multi-turn harness is ever used.
9. **Getting the part out:** the model exports the STEP itself (the system
   line tells it where). If it does not, the operator exports from Fusion to
   the run folder's `operator_export.step` as a **recorded fallback**, and the
   row and the report say so.
10. **Fusion's setup, every run:** record the Fusion version and the MCP tool
    list at the start; a fresh document; units in mm; Intuition CAD's add-in
    stopped (in Fusion's Add-Ins panel it is listed as **Intuition CAD Action
    Runner**; stop it, do not rely on the directory name `ai_CAD_action_runner`);
    only Autodesk's MCP enabled. The Fusion version has no source the runner
    can read (§11); write it into the run's notes by hand.
11. **Visual items are scored blind by the owner, from the same render set**
    for every condition, with the condition hidden. **A blind judge cannot be
    an Athena-aware model**: a model that knows Intuition CAD's conventions can tell
    its output apart, so a model judge here is not blind. (The owner knows
    Intuition CAD too; blind means the renders are unlabelled and shuffled.)
12. **Spend: about 20 runs** (`FRONTIER.md` Q3): five briefs on three models
    once (15), then repeats on the likely product model (three runs of it per
    brief means up to 10 more; stop earlier if the variance is already
    plain). **On a Claude login every run counts against the owner's usage
    limits.** A run can take up to an hour, and **Opus runs are the heavy
    ones**, so stage them: Haiku first, then Sonnet, then Opus once the first
    two show the setup works.
13. **Runs take up to an hour each and die if the Mac sleeps** (`CLAUDE.md`):
    run under `caffeinate -is`, with the lid open.
14. **Run protocol** (per run): nothing else may be driving Fusion; open a
    new document in mm; confirm the Fusion MCP is the only server and Intuition CAD's
    add-in is stopped; then

    ```bash
    caffeinate -is python3 baseline_run.py pi5-case haiku 1
    ```

    The runner prints how to score the result.

## 8. Reference numbers and where they came from

**How they were obtained.** The project's research stage (`web_facts.py`,
driven through `pipeline._run_research`, which reads pages, asks the research
model for facts, and **verifies** each by finding its quote in the fetched
text and its number in the quote) was run on the questions below on
2026-10-28. It skips `design_knowledge.board_answer`, the shortcut that
answers a known board from Intuition CAD's own table, so Intuition CAD's table could not
answer. What it could and could not do:

- **It cannot verify a number whose meaning is in a drawing.** The Pi 5
  drawing's PDF text is 525 characters of bare numbers ("85 58 Ø3 29 3.5 11.2
  25.8 39.2 6 6 49 56 47 29.1 10.2 ..."). The research model labelled them
  ("board length 85", "hole spacing 56", "hole diameter 3.5, M3"), and the
  verifier rejected every one as UNSUPPORTED, because a quote of bare numbers
  shows the figure is on the page but not what it measures. The labels were
  also wrong. That is the verifier working. The same applies to the product
  brief, which carries the same figure.
- **So the positions were read by me, as a person would, from the rendered
  figure, and are not machine-verified.** I rendered both PDFs to images and
  read each dimension line. Two cross-checks: (a) every number I use is in the
  PDF's own text layer (the Pi: all of them; Apple: 49 of 57 as exact tokens,
  and the other 8 appear in a prefixed form such as "2X 3.45" or "Ø16.00"
  that my match did not take); (b) positions measured off the render at the
  drawing's stated scale agree with the labelled numbers (the Pi's 10.2, 29.1
  and 47 within 0.2 mm). Anyone can repeat this: both PDFs are public.
- **The first iPhone pass failed in a way worth knowing.** The research stage
  set aside all five Apple pages it found as "about something else" (it
  looked for the words "Pro Plus"), and its three answers came back RECALLED,
  from memory, with no quote. I did not use them. With the two pages linked,
  the second pass VERIFIED the size on both.

Retrieval date for every row: **2026-10-28**.

### 8.1 Raspberry Pi 5

Source **R1**: Raspberry Pi Ltd, "Raspberry Pi 5" mechanical drawing,
`https://pip.raspberrypi.com/documents/RP-008347-DS-raspberry-pi-5-mechanical-drawing.pdf`
(redirects to `pip-assets.raspberrypi.com/categories/892-raspberry-pi-5/documents/RP-008347-DS-1-raspberry-pi-5-mechanical-drawing.pdf`),
one page, scale 1:1 @A4. Its note: "All dimensions in mm. All dimensions are
approximate and for reference purposes only." The product brief
(RP-008348-DS-6, Raspberry Pi Ltd) carries the same figure, so it is **the
same source, not a second one**. No independent source was found for any row
below; "agree" means R1 against Intuition CAD's table.

| Value | mm | Where in R1 | How obtained | Independent source | Intuition CAD's table (`design_knowledge`) |
|---|---|---|---|---|---|
| Board length × width | 85 × 56 | top view, overall dimensions | read from the figure | none | agrees (85 × 56) |
| Mounting hole Ø | 2.7 | top view, "Ø2.7" | read | none | the table states "M2.5" (a screw size; R1 gives no screw size) |
| First hole column from the left edge | 3.5 | top view | read | none | agrees |
| Hole columns apart | 58 | top view | read | none | agrees (3.5 and 61.5) |
| Hole rows apart | 49 | top view, left side | read | none | agrees (3.5 and 52.5) |
| Hole offset from top and bottom edges | 3.5 | not labelled | derived: (56 − 49) / 2; the scale agrees | none | agrees |
| USB-C centre, along the Y = 0 edge | 11.2 | top view, bottom dimensions | read | none | agrees |
| micro-HDMI centres | 25.8, 39.2 | top view, bottom dimensions | read | none | agrees |
| Ethernet centre, along the X = 85 edge | 10.2 | top view, right dimensions | read | none | agrees |
| USB-A stack centres | 29.1, 47 | top view, right dimensions | read | none | agrees |
| USB-C height | 3.2 | side view | read | none | table: 9.3 × 3.4 |
| micro-HDMI height | 3.4 | side view | read | none | table: 3.2 |
| Connector widths: USB-C 8.9, micro-HDMI 6.5, Ethernet 16.0, USB-A stack 13.1 | as stated | top view | **scaled** off the 1:1 drawing, ±0.4 | none | table: 9.3, 6.9, 12.5, 13.0 (**disagrees** for Ethernet by 3.5 mm; the others within 0.4) |
| Ethernet and USB-A heights | ≈13.5, ≈15.5 | side view | scaled, ±1 | none | table: 11.5 and 15.0 (**Ethernet disagrees by about 2 mm**) |
| Board thickness | **blank** | not on the drawing | — | — | table: 1.6 (unsourced here) |
| Processor position | **blank** | the drawing labels no components | — | — | not in the table |
| Screw size M2.5 | **blank** | not on the drawing | — | — | table: M2.5 |

The items using the blanks: item 4's heights and centre heights, item 5's
region, item 2's screw size. See §9.

### 8.2 iPhone 16

Source **A1**: Apple, "iPhone 16 Dimensional Drawings", accessory design
resources,
`https://developer.apple.com/download/files/accessories/dimensional-drawings/iphone-16.pdf`
(the address is the research stage's own template for Apple's drawings, and
it resolved), 5 pages, drawing sheet "iPhone 16 | 1" dated 2024-09-19, which is
PDF page 2. Its title block is marked Apple's proprietary property, not to be
reproduced or published, so **this repository holds the numbers and this
pointer, never the PDF**. Sheets 2–4 were not read. Source **A2**: Apple,
iPhone 16 technical specifications, `https://www.apple.com/iphone-16/specs/`.
Source **W**: `https://en.wikipedia.org/wiki/IPhone_16`.

| Value | mm | Where | How obtained | Independent source | Intuition CAD's table |
|---|---|---|---|---|---|
| Body height × width × depth | 147.64 × 71.63 × 7.81 (A1); 147.6 × 71.6 × 7.8 (A2, W) | A1 front and side views; A2 page text | A2 and W **verified by the research stage** (quote in the fetched page); A1 read | A2 and W agree with A1 within 0.04; W is a different site but is not independent of Apple | nothing for this phone |
| Corner profile | table reaching 17.40 per edge; sheet radius 12 | A1 Detail A | table read; radius **derived** by me | none | — |
| Camera lens centres, Ø16.00 rings | (13.62, 13.62), (13.62, 31.34) from the back's top-left | A1 Detail D | read | none | — |
| Flash, Ø6.28 | (30.01, 22.48) | A1 Detail D | read | none | — |
| Camera plateau outline | 1.09–26.16 across, 1.25–43.72 down | A1 Detail D | read; which contour is the plateau is my reading, with the side view's "back glass to camera plateau 1.85" | none | — |
| Conversion to the phone frame | y = 71.63 − across; x = 147.64 − down | — | **derived by me**: the back view is the front view turned about its vertical axis, and the drawing's bottom view (third-angle projection) shows the plateau on its right | none | — |
| USB-C centre and keepout | 35.81 from the left; 12.45 × 6.60; 14.0 outward | A1 Detail C | read | none | table: a 12.5 × 7.0 overmould (**close**: 0.05 and 0.4 off) |
| Button centres from the top edge | 34.08, 48.23, 62.43 (left); 55.33, 96.23 (right) | A1 side views | read; "centre" is my reading of where each dimension line ends, checked against the button's drawn extent | none | — |
| Button lengths and thicknesses | 6.9, 11.2, 11.2, 17.7, 17.1; 2.66 and 3.03 | A1 side views, "2X 3.45", "4X 5.60", "2X 8.85", "2X 8.55" | read; each length is twice the labelled half | none | — |
| Speaker and microphone holes | right group 47.37 to 56.39, left group 19.75 to 24.26; Ø1.35 | A1 bottom view | read; only the extremes of each group are labelled | none | — |
| Back thickness limit | 2.1 | A1 note 8 | read | none | — |

**Blank, because the drawing does not state it:** the positions of the
speaker holes between 47.37 and the fourth hole; the mirror sense of the
bottom view against the front view (inferred above, not stated); and any
second source for any position, since Apple's drawing is the maker's own and
no independent one was found.

### 8.3 Connectors

The research stage found no datasheet it could read for the connector sizes
(three catalogue sites answered 403; the USB-IF Type-C specification PDF
yielded 2,216 characters and no overmould or opening dimension). What it did
verify, from Wikipedia pages I linked, and what it means here:

| Value | Source | Status |
|---|---|---|
| micro-HDMI (Type D) connector 5.83 × 2.20 mm | `https://en.wikipedia.org/wiki/HDMI` | VERIFIED as "page the user linked": one source, the **plug**, not the receptacle opening |
| USB Type-A connector 12 × 4.5 mm | `https://en.wikipedia.org/wiki/USB_hardware` | same: one source, the plug |
| USB-C plug overmould maximum | **blank** | not found; the draft's 12.5 × 7 came from Intuition CAD's table and is dropped. Apple's own 12.45 × 6.60 keepout replaces it for the iPhone item |
| RJ45 jack size | **blank** | not found; the Pi drawing's scaled 16.0 is the only figure |

## 9. What was reworded, and why

Every item was checked against the scorer's `SPEC` (`benchmark/scorer.py`)
and `BENCHMARK.md` §3 and §5. The kinds all exist; these are the changes:

**Brief 1.** Draft items 3, 4 and 5 (twelve ribs, ribs follow the body, ribs
cover 70 %) are one sheet item: `count/ribs` measures all three together and
reports each, and the sheet's 4–8 limit makes it one. Items 3–5 pass or fail
together; the per-number result is kept in the report. "Raised" is now
defined (0.5 mm proud, the scorer's default). The bulge limit "at least 15 %
larger" is now "at least 1.15 ×", which is how `size/profile` takes it.

**Brief 2.**
- Item 3: the wall range was 1.2–2.5; Apple's note 8 caps the back at 2.1, so
  one range of 1.2–2.1 is used. The scorer's `wall/faces` takes one range per
  item.
- Item 4: the draft said the opening clears "the camera bump outline" by 0.5
  mm. The scorer's `admits_mm` is a rectangle, and the bump is a pill: a pill
  window with 0.5 mm margin would fail a rectangle test at the corners. The
  item now says what the case must not cover, the **lenses and the flash**
  (Apple's note 3: do not obstruct the imaging features), as rectangles. The
  flash sits outside the plateau, which the draft missed.
- Item 5: the draft's "12.5 × 7 plug overmould" is replaced by Apple's own
  connector keepout, 12.45 × 6.60.
- Item 7: "both bottom speaker grilles" is not what Apple's drawing says: it
  labels one speaker group (and the other holes as microphone and ports).
  The item is now an open-area test over that group.
- Item 1: the draft said "Apple's corner radius", which is a table, not a
  radius (§3).

**Brief 3.**
- Item 4: "at least the connector's opening size" used Intuition CAD's table, which
  disagrees with the drawing (§8.1). It uses the drawing's scaled widths. The
  scorer's `admits_mm` needs a height as well: the labelled heights (USB-C
  3.2, micro-HDMI 3.4) are usable; the Ethernet and USB-A heights are scaled
  at ±1 mm, so **the owner decides** whether to take 13.5 and 15.5 as the
  sheet's values or to leave those two ports' `admits` height out. The port
  centres' heights need the board's thickness, which is blank; the sheet can
  carry the heights if the owner supplies a thickness, or measure only the
  position along the edge.
- Item 5: the region over the processor is blank (§8.1); until the owner
  supplies it from a physical board or a datasheet, the item cannot be
  scored. It is not guessed.
- Item 6: "two separate bodies" and "mate with no overlap" would be two
  sheet items (`count/bodies` and `interference/overlap`), 9 with the rest,
  and the scorer takes 8. It is one: `interference/overlap` between the base
  and the lid, which needs two bodies to run. A one-body part reads
  `could_not_measure` and still stops a pass, so nothing is lost.
- Item 2: the 3.2–4.2 mm insert bore is the owner's tolerance, as is 2.0–2.2
  for a pilot; neither was researched.

**Brief 4.**
- Item 4: "along a long back edge" is `position/axis`: parallel to the 80 mm
  direction and within a stated distance of a bounding-box edge. I chose 6
  mm; it is a tolerance, and the owner can move it.
- Items 1 and 7 are scored on the exported file's state (§5).

**Brief 5.**
- The draft's item 1 bundled the arms and the angle, and item 2 the width and
  the thickness. They are now: overall extent with per-axis tolerances (the
  two arm lengths and the width), the angle, and the thickness. That is
  8 items with the visual one, the scorer's maximum.
- "Triangular" is not measured (§6), as `BENCHMARK.md` §5 already said.

**All visual items** stay as written; the scorer carries them as
`for_a_person`.

## 10. Decisions about the briefs themselves

- **The five stay as drafted** (owner's decision 4). The vaguer variants, the
  gear-pair swap and the cable-clip or knob alternative in the draft are not
  taken up for this baseline.

## 11. Not verified

- **Nothing has run.** No brief has been run against a live Fusion. The
  runner (`baseline_run.py`) was tested only against a fake `claude` and a
  fake MCP server.
- **That Claude Code connects to Autodesk's server.** Autodesk's page does not
  name Claude Code as a client. Check with the command in §7.
- **What tools the server offers**, in particular whether it can export STEP
  or take a screenshot. The list is discovered at connection time. If it has
  no way to export STEP, decision 9's fallback (the operator exports) applies
  to every run, and the owner should say so before the runs.
- **The Fusion version.** The runner records what the server reports in its
  `initialize` reply, if anything; there is no other source it can read.
- **Every position read from a figure** (§8) was read by one reader, me, and
  is not machine-verified. The cross-checks are in §8. A second reader would
  settle it: the two PDFs are public, and the owner has both open in a minute.
- **Items that cannot be scored until a blank is filled:** brief 3 item 5
  (processor region), and the heights in item 4.
- **The sheets are not written.** This note fixes the items and numbers; the
  JSON sheets (`benchmark/sheets/<brief>.json`) are written when it is signed
  off, and each is validated by `benchmark/scorer.py` before any run.
- **Whether these tolerances are fair to every condition.** They are a first
  guess, to be set before any run and not adjusted after seeing results.

## 12. Second read, 2026-10-28

An independent second read of the Pi 5 and iPhone 16 reference numbers (§8),
asked for in §11. **Status: done for every number §8 states; nothing in §8 was
edited.** Where the two readings differ, the conflict is listed here for the
owner (§12.3) and nothing was changed.

### 12.1 How it was done, and how independent it is

- Both published drawings were fetched on 2026-10-28 with the project's
  guarded fetcher (`research._read`, the same address guard and size cap as
  `research.fetch`), rendered to PNG with macOS Quartz at 6x and 8x, and read
  by eye from the rendered pages. Positions that have no label were measured
  from pixels with Pillow, after calibrating on the drawing's own scale: the
  Pi drawing is 1:1 on A4 (the 85 mm dimension is exactly 17.01 px/mm at 6x),
  and the iPhone drawing's scale was taken from its own labelled dimensions.
  The Apple specifications page was read with `research.fetch`.
  Retrieved files: Pi 5 drawing 174,949 bytes, sha256 prefix `5dd680d6c1f5e7aa`;
  Apple drawing 752,353 bytes, sha256 prefix `61e491a19889a8ab`.
- The reading was written to a table before section 8 was opened, and the
  comparison below was made afterwards.
- **The blindness is partial, and this is the second reader saying so.** I read
  lines 1–222 of this note to see the briefs, and **§3 and §4 of that part
  state the first reader's reference numbers** in their "Reference numbers"
  bullets. So for the numbers in those bullets I had seen the first reader's
  value before I read the drawing, and I knew what to look for. What was
  still blind: §8's account of how each number was obtained, the cross-checks
  it claims, the labelled-or-scaled status of every row, and §9–§11. I
  protected against anchoring by reading each value off the rendered page and
  recording how (label, or measured pixels), and where my reading had a
  different convention from the first reader's I report both.
- **Both readings are of the same two drawings.** "Agree" below means two
  people reading one maker's document agree with each other. It does not make
  a second source. The Pi drawing says its dimensions "are approximate and for
  reference purposes only". The only values with a second, separate source are
  the iPhone's overall size (Apple's specifications page, §12.2 row I1).
  Every position still rests on one document per device.

### 12.2 Number by number

"Agree" is within 0.2 mm. "Mine" is the second read. A value is **labelled**
when it is a printed dimension and **measured** when it was taken off the
drawing at scale.

**Raspberry Pi 5** (RP-008347-DS, one page, scale 1:1 @A4)

| # | Value | First read (§8.1, §4) | Mine | Verdict | What decides it |
|---|---|---|---|---|---|
| P1 | Board | 85 × 56 | 85 × 56, labelled | agree | the labels 85 and 56 |
| P2 | Mounting hole Ø | 2.7 | 2.7, labelled "ø2.7"; the drawn circle measures 2.7 | agree | label |
| P3 | First column from the left edge | 3.5 | 3.5, labelled | agree | label |
| P4 | Column pitch | 58 | 58, labelled | agree | label |
| P5 | Row pitch | 49 | 49, labelled | agree | label |
| P6 | Hole offset from the top and bottom edges | 3.5, derived (56 − 49)/2 | 3.5, not labelled; measured 3.53 (top) and 3.50 (bottom) off the 1:1 drawing, and (56 − 49)/2 = 3.5 | agree | the derivation and the pixel measurement give the same value. It is still not a printed dimension |
| P7 | USB-C centre along the Y = 0 edge | 11.2 | 11.2 labelled; measured 11.20 | agree | label |
| P8 | micro-HDMI centres | 25.8, 39.2 | 25.8, 39.2 labelled; measured 25.80, 39.19 | agree | label |
| P9 | Ethernet centre along the X = 85 edge | 10.2 | 10.2 labelled; measured 10.23 | agree | label |
| P10 | USB-A stack centres | 29.1, 47 | 29.1, 47 labelled; measured 29.07, 47.01 | agree | label |
| P11 | USB-C height | 3.2 | 3.2, labelled (side view) | agree | label |
| P12 | micro-HDMI height | 3.4 | 3.4, labelled (side view) | agree | label |
| P13 | USB-C width along the edge | 8.9 (scaled) | 8.76 between outline centre-lines, 8.94 outside to outside | agree | one drawing, two measuring conventions, 0.04–0.14 apart |
| P14 | micro-HDMI width | 6.5 (scaled) | 6.50 centre-lines, 6.64–6.70 outside | agree | convention; 0.0–0.2 |
| P15 | Ethernet width | 16.0 (scaled) | 15.99 centre-lines, 16.17 outside | agree | convention |
| P16 | USB-A stack width | 13.1 (scaled) | 13.1 centre-lines, 13.29 outside | agree | convention |
| P17 | Ethernet housing height above the board | about 13.5 (scaled, ±1) | 13.9 (top line of the housing in the side view, measured from the board's top surface) | **disagree** by 0.4 (inside the first reader's own ±1) | both are scaled; no label settles it. Left as the owner's decision (§12.3, D2) |
| P18 | USB-A stack height above the board | about 15.5 (scaled, ±1) | 15.8 (outer top line; an inner line at 15.35) | **disagree** by 0.3 (inside ±1) | same |
| P19 | Board thickness | blank, not on the drawing | blank as a value. The side view scales to about 1.4 (24 px at 17.0 px/mm between the board's top and bottom lines), measured by one reader only | **one side blank** | nothing in the drawing labels it |
| P20 | Processor position | blank | blank; the same large centre outline (x 24.7–41.6, y 14.2–31.3 by my pixels) is the only candidate, and nothing on the drawing says it is the processor | both blank | the drawing names no component |
| P21 | Screw size | blank | blank; the drawing gives only the hole Ø2.7 | both blank | not on the drawing |

Found by the second read and not in §8: the Ethernet and USB-A housings stand
**3 mm beyond the board edge** (side view, label "3"; the Ethernet jack's body
measures x 66.8 to 88.0); there is a **Ø3 round feature at (61.5, 46.5)**
(labels "ø3" and "6") that is not a mounting hole (it has no pad ring), so a
detector that finds "round holes" near the standoffs may see it.

**iPhone 16** (Apple, "iPhone 16 Dimensional Drawings", dated 2024-09-19; PDF
page 2 is sheet 1)

| # | Value | First read (§8.2, §3) | Mine | Verdict | What decides it |
|---|---|---|---|---|---|
| I1 | Body | 147.64 × 71.63 × 7.81 (drawing); 147.6 × 71.6 × 7.80 (specs page) | the same, from the front and right views and the specs page text ("Width 71.6 mm, Height 147.6 mm, Depth 7.80 mm") | agree | labels. The one value with two separate documents (drawing and specs page), which agree within 0.04 |
| I2 | Camera plateau above the back glass | 1.85 | 1.85 ("back glass to camera plateau"); 3.48 to camera glass | agree | label |
| I3 | Corner | a table to 17.40 per edge, not a radius; 12 mm derived | the same table (offsets 0.04, 0.59, 2.29, 5.24, 9.06, 13.21, 17.40 against the same list reversed). I checked a tangent circle against all six interior points: R12 lies at or outside the outline at every point (slack 0.2 mm at 45°, 2.2 mm near the tangent points); R12.4 is the largest circle that still does, and R12.5 cuts inside by 0.05 at x = 5.24 | agree | the table. Neither number is Apple's radius |
| I4 | Lens centres | across 13.62; down 13.62 and 31.34 (back view, from the back's top-left) | the same (Detail D: "2X 13.62", "13.62", "31.34"); 13.62 is also the midpoint of the 3.79 and 23.45 contour lines | agree | labels |
| I5 | Lens ring | Ø16.00 | Ø16.00, "2X" | agree | label |
| I6 | Flash | Ø6.28 at (30.01, 22.48) | the same | agree | labels |
| I7 | Plateau outline | 25.07 × 42.47, from 1.09–26.16 and 1.25–43.72 | the same numbers. A second, inner contour (3.79–23.45, 3.97–41.00) is also drawn, and the drawing does not name either one "plateau"; both readers took the outer | agree on the numbers; **naming of the contour is unlabelled** | not scored |
| I8 | Back view to phone frame | y = 71.63 − across; x = 147.64 − down | the same arithmetic. The back view itself settles the mirror sense that §8.2 calls inferred: it draws the power button and the Camera Control on its left edge and the Action and volume buttons on its right edge, so the back view's left is the front view's right edge | agree, and the inference is confirmed on the drawing | the back view's own buttons |
| I9 | Lens centres in the phone frame | (134.02, 58.01), (116.30, 58.01) | the same | agree | I4 and I8 |
| I10 | Flash in the phone frame | (125.16, 41.62) | the same | agree | I6 and I8 |
| I11 | USB-C | centre 35.81 from the left edge, z 3.91; keepout 12.45 × 6.60; "outward 14.0" | the same (Detail C: "35.81", "3.91", "12.45", "6.60", "2X R3.25"; text "outward 14.0 mm"). The receptacle itself is 9.00 wide (31.31 to 40.31) | agree | labels. 35.81 is 71.63/2, so the mirror sense does not matter for the USB-C |
| I12 | Action, volume buttons, from the top | 34.08, 48.23, 62.43 (left edge) | the same | agree | labels |
| I13 | Side button, Camera Control, from the top | 55.33, 96.23 (right edge) | the same | agree | labels |
| I14 | Button lengths | 6.9, 11.2, 11.2, 17.7, 17.1 | the same, each twice the labelled half (3.45, 5.60, 8.85, 8.55) | agree | labels |
| I15 | Button slot across the thickness, centre | 2.66 (Action, volume, side), 3.03 (Camera Control); centred | 2.66 and 3.03 labelled; the centre is 3.91 ("3X 3.91", "2X 3.91") | agree | labels |
| I16 | Speaker group | right group 47.37 to 56.39, four speaker and the last a microphone; interior holes blank | the same two labels and the same assignment ("SPEAKER" points at four holes, "BOTTOM MIC 2" at the fifth). **Interior holes, scaled and not labelled:** about 49.7, 51.9 and 54.2; an even pitch from the two labelled ends gives 49.63, 51.88, 54.13 | **one side blank** for the interior holes; agree on the rest | the unlabelled holes are scaled |
| I17 | Left group | 19.75 to 24.26, "microphone and unlabelled ports", not speaker | the same. Three holes: 19.75, about 22.0 (the one "BOTTOM MIC 1" points at, unlabelled) and 24.26. 3 + 5 = 8 matches "8X Ø1.35 PORTS". Two further Ø1.50 screws sit at 28.89 and 42.74 | agree | labels |
| I18 | Back thickness cap | 2.1 | 2.1 (note 8) | agree | note text |

Found by the second read and not in §8 (sheets 2 and 3 of the same drawing,
PDF pages 3 and 4, which §8.2 says were not read): the **Camera Control
keepouts**, in Apple's two forms. Typical keepout: 25.00 long, 4.20 each side
of the centre line (8.40 wide), 4X R2.20, measured at the surface. Thin-case
keepout: 17.50 × 3.40 at the surface and 29.70 × 6.32 measured 0.4 mm from
the surface. Nothing in the sheets uses these yet (item 6 asks only for an
opening or a raised button within 1 mm of the centre); they are here because a
case that opens the Camera Control by a different amount is not "wrong" by
the drawing.

### 12.3 Conflicts and blanks for the owner

Nothing in §8 was changed. These are the places where the two readings are not
the same, or where one reader did not have a number.

| # | What | The situation | Which source text decides it |
|---|---|---|---|
| D1 | Pi 5 connector widths (P13–P16) | The readings agree within 0.2 mm, but they are two readings of **one** drawing that says its dimensions are "approximate and for reference purposes only", so this is agreement about how to measure one picture, not two sources | none: the drawing prints no width; a datasheet or a caliper on a physical board would be a second source |
| D2 | Pi 5 Ethernet and USB-A housing heights (P17, P18) | 13.5 vs 13.9 and 15.5 vs 15.8: not within 0.2, though inside the first reader's ±1 | none; the drawing prints no height for either. The side-view scale reading above is the best the document gives |
| D3 | Pi 5 board thickness (P19) | Blank in the first read; about 1.4 scaled by the second read only. The port centre heights need it, and so does the sheet's board reference | none on the drawing |
| D4 | Pi 5 processor position (P20) | Blank in both | none |
| D5 | iPhone speaker holes between 47.37 and 56.39 (I16) | Blank in the first read; scaled values from the second read only | none printed |
| D6 | **iPhone item 7 counts the microphone as a speaker** | §3 sets the open-area region between y 46.7 and 57.1 and the area at 7.2 mm² ("five Ø1.35 holes"). The drawing labels **four** of the five as speaker and the fifth, at 56.39, as bottom mic 2. A case that opens only the four speaker holes (y 46.7 to 54.8, 5.7 mm²) fails this item | Apple's drawing, bottom view, labels "SPEAKER" and "BOTTOM MIC 2". The item's wording is the owner's to decide |
| D7 | iPhone plateau contour (I7) | The drawing does not say which of two contours is the plateau | not scored |
| D8 | Pi 5 screw size (P21) | Blank in both | not on the drawing |

No number the first reader gave on the Pi 5 or the iPhone 16 and that I could
read off the drawing was disputed by more than 0.4 mm. Every value in §8.1 and
§8.2 that has a printed label was found with the same label.

### 12.4 Superseded statements in §11

§11 says every position was read by one reader and that the sheets are not
written. As of this section, the position labels were read twice (the
residual doubts are D1–D8) and the sheets are in `benchmark/sheets/`
(§12.5).

### 12.5 The sheets

`benchmark/sheets/<brief>.json`, one file per brief, each loaded and validated
by the real scorer; `tests/test_baseline_sheets.py` pins that every sheet has
one item per row of its table in §2–§6, scored as that row's "Scored as"
column says, and that exactly the items below are blocked. A reference value
was filled only where both readings agree (§12.2) or the value is a rule
stated in the brief or the owner's tolerance. A blocked item carries
`"blocked": "<why>"` and the scorer reports it `could_not_measure`, never pass
or fail, so a sheet that has one cannot pass (`BENCHMARK.md` §2).

| Brief | Items | Blocked | Why |
|---|---|---|---|
| `vase` | 6 (1 visual) | none | no reference numbers |
| `iphone16-case` | 8 (1 visual) | `speakers` | D6 (the microphone counts as a speaker in the note's wording), D5 (interior holes not printed), and a scorer limit: `position/open_area` reads a region as x, y at z = 0, so on a side face its height range collapses |
| `pi5-case` | 8 (1 visual) | `edge-ports`, `ventilation` | D2, D3 (port heights, board thickness), D4 (processor position) |
| `hinged-box` | 8 (1 visual) | none | no reference numbers |
| `shelf-bracket` | 8 (1 visual) | none | no reference numbers |

Things in the sheets that are choices and not readings, for the owner to
confirm (none is in §2–§6 as a number):

- The note's "Kind" column and its "Scored as" column disagree on four rows
  (iPhone 2, Pi 5 item 5, hinged box 5, bracket 3). The scorer's key is
  `kind/of`, so the sheets follow the "Scored as" column: iPhone 2 is
  `clearance/ref`, Pi 5 item 5 `position/open_area`, hinged box 5
  `interference/fit`, bracket 3 `wall/faces`.
- iPhone item 2: the lip must be present over **0.5** of each edge
  (`retains.min_fraction`), and the screen side is `+Z` in the case's own frame.
  The scorer reads this side in the part's frame, not the phone's, so a case
  exported with its open side down reads as not retaining.
- iPhone item 4: the centre of an opening may be **10 mm** from the lens pair's
  or flash's centre, because a case may open both in one cut; its admitted
  rectangles are exact.
- Pi 5: the board reference needs a thickness, so **1.4** is in the sheet as a
  placeholder (D3); no unblocked item's result depends on it.
- Bracket item 6: the countersink angle tolerance is **5 deg**.
- Bracket item 3: `wall/faces` reads the median wall behind each outer face,
  so a gusset covering more than half of an arm can make it read thicker than
  the arm. It passes a synthetic bracket with a gusset about 40 % of the
  arm (a smoke run against the real scorer in FreeCAD, not a saved test).
- Hinged box: the lid is the body with the highest top, the base the body with
  the lowest bottom, the pin the third by volume.
