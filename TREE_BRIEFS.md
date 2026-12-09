# Tree briefs — large briefs for the agent tree

> **2026-12-09:** The agent tree went with the model loop on 2026-12-08 (`MCP_ONLY.md`); the briefs and sheets stay, for scoring any run.

**Status: written 2026-11-04, for the owner's sign-off. Not frozen, and one
item is blocked (§5).** `VISION_AGENT_TREE.md` proposes a tree of leads and
sub-agents that builds a big design in sections. Whether that beats one agent
is only known by scoring both on the same brief. The five baseline briefs
(`BASELINE_BRIEFS.md`) are single parts; none of them has sections that have
to fit each other. This file holds the briefs that do.

**Why a new file, and not `BASELINE_BRIEFS.md` or `BENCHMARK.md`.**
`BASELINE_BRIEFS.md` is the baseline's frozen set (condition A on five briefs,
`baseline_run.BRIEFS`, and `test_baseline_sheets` pins its five); a sixth brief
there would change a frozen document. `BENCHMARK.md` describes the
instruments, not briefs. A tree brief also has a different job (it is judged
at the interfaces between bodies, and has more items than the scorer's
default eight), so it gets its own file that other tree briefs can join. The
sheet is `benchmark/sheets/<brief>.json`, as for every other brief.

The reading rules of `BASELINE_BRIEFS.md` §1 apply unchanged: the brief is the
exact text the model is given; every item is pass, fail or **could not be
measured**; reference values come from outside Intuition CAD or from the brief
itself; a number that could not be sourced is blank and its item is
**blocked** (`BENCHMARK.md` §2), never filled by a guess; `visual` items go to
a person blind to the condition.

## 1. Brief 6 — a 5-inch FPV quadcopter frame (eleven bodies)

**Brief**

> A 5-inch FPV quadcopter frame, to be 3D printed, as separate parts that
> bolt together. Z is up and the front of the quad is +X. It is for 2207
> motors (the 22 × 07 mm class), which mount on a 16 × 16 mm square of four M3
> screws, and it carries 5.1-inch propellers. Motor centres are on a square
> 158 mm on a side (223 mm corner to corner), so the four arms leave the
> middle at 45° and each ends in a round motor boss 32 mm across.
>
> Make eleven bodies: two square plates, 100 × 100 × 3 mm, one under the
> other with 30 mm between them; four flat arms, 5 mm thick and 22 mm wide;
> four round standoffs, 8 mm across and 30 mm long, with a 3.4 mm hole along
> the middle; and one camera mount. The arms lie on top of the bottom plate and
> each is held by four M3 bolts on a 14 mm square, centred 36 mm out from the
> middle of the plate along the arm. The standoffs stand between the plates at
> (±12, ±36) mm and each is held by an M3 bolt through both plates. A
> flight-controller stack goes between the plates, on the usual 30.5 mm square
> of four M3 holes through both plates. A battery strap passes through two
> slots in the bottom plate, each at least 16 × 3 mm. The camera mount holds a
> 19 × 19 mm camera at the front, wholly between the plates, and bolts to the
> bottom plate with two M3 bolts. Every bolt hole is 3.2–3.6 mm, and no bolt is
> modelled: the holes just have to line up. The motors and propellers are not
> modelled either.
>
> No two bodies may overlap. Nothing may be thinner than 2 mm. The propeller
> discs may come no closer to each other than 20 mm, and may clear the frame
> by a margin the designer chooses. The whole frame must take no more than
> 125 cm³ of material. Export it as one STEP file with the eleven bodies
> separate.

What is in the brief and not sourced, so it is the brief's own and not a claim
about motors: the 158 mm square (§3 below says what it was compared with), the
plate, arm and standoff sizes, the bolt squares and standoff positions, the
20 mm gap, the 2 mm wall, the 125 cm³, the strap slot size, the camera's
19 × 19 mm. **They are the interface numbers the sections must agree on**,
which is what a tree is for: the brief states them, the scorer reads them from
the sheet, and a builder that moves one of them fails the interface item that
names it.

The reference assembly `tests/_quad_frame_fixture.py` builds exactly this by
hand in plain `Part` solids. It exists to show the sheet can pass and to give
each item a part that fails it; it is not a model of what the tree will make.

## 2. The acceptance sheet — `benchmark/sheets/quad-frame.json`

Fourteen items (the scorer's default limit of 8 is raised for this sheet by
its `max_items`, which a sheet may set up to 16; §4 says why): twelve
measured, one blocked and one visual. "Scored as" is the scorer's `kind/of`.

| # | Id | Kind | Pass when | Scored as |
|---|---|---|---|---|
| 1 | `overall-size` | size | 190 × 190 × 36 mm, each ± 6 mm (motor centres 158 + the 32 mm boss; the 30 + 3 + 3 mm stack) | `size/extent`, frame longest, middle, shortest |
| 2 | `plate-size` | size | the lowest body (the bottom plate) is 100 × 100 × 3 mm, each ± 1 | `size/extent` on a body picked by `zmin` |
| 3 | `parts` | count | exactly eleven bodies | `count/bodies` |
| 4 | `motor-holes` | count | the motor's 16 × 16 mm hole pattern, 3.2–3.6 mm holes, occurs exactly four times (square to the arm or to X and Y) | `count/hole_patterns` |
| 5 | `stack-holes` | count | the 30.5 mm square pattern occurs once, and its four holes run through **two** bodies (both plates) | `count/hole_patterns` with `in_bodies_min` 2 |
| 6 | `arm-bolts` | count | the 14 mm bolt square occurs exactly four times and each runs through **two** bodies (an arm and the bottom plate) | `count/hole_patterns` with `in_bodies_min` 2 |
| 7 | `standoff-holes` | count | the 24 × 72 mm standoff pattern occurs once and runs through **three** bodies (both plates and the standoff) | `count/hole_patterns` with `in_bodies_min` 3 |
| 8 | `no-overlap` | interference | no two of the bodies share more than 0.5 mm³ | `interference/pairwise` |
| 9 | `props-apart` | clearance | with a 5.1-inch (129.54 mm) disc on each of the four motors, the discs are at least 20 mm apart | `clearance/props_apart` |
| 10 | `props-over-frame` | clearance | **BLOCKED** (§5): the discs clear every body by a margin | `clearance/props_frame` |
| 11 | `wall` | wall | the thinnest wall anywhere is at least 2 mm | `wall/min` |
| 12 | `volume` | size | total volume at most 125 000 mm³ | `size/volume` |
| 13 | `strap-slots` | count | two through-openings of at least 16 × 3 mm in the bottom plate's underside | `count/openings` |
| 14 | `looks` | visual | a quad frame: four arms out of a two-plate stack, a camera mount at the front (blind person, yes/no) | — |

**An interface item is three tests in one.** Items 4 to 7 find a pattern of
holes wherever it occurs in the whole assembly, so a pattern with one hole 2
mm out of place is not found, a pattern that is right in one body and wrong
in its neighbour is found with fewer bodies than it needs, and a count that
is too low or too high fails. That is the question a tree has to answer and a
single part never asks: do the holes that the arm lead drew meet the holes
that the plate lead drew. A hole counts as one site where two bodies' holes
fall within 0.3 mm of each other in the plane across the axis, and the site
remembers how many bodies it goes through.

## 3. Reference numbers and where they came from

All pages were fetched on **2026-11-04** with `research.fetch`, the project's
guarded fetcher (address guard, size cap), and read in the text it returned;
the sha-256 prefix is of that text. Nothing was filled from memory or from
`agents/design_knowledge.py`. A number is used only for what the second
column says.

| Id | Page | What it states, and what the sheet uses | sha-256 (text) |
|---|---|---|---|
| S1 | iFlight, "XING-E Pro 2207 2-6S FPV Motor", `https://shop.iflight.com/xing-e-pro-2207-2-6s-fpv-nextgen-motor-pro874` (manufacturer) | "16x16mm hole pattern"; "Mounting Holes: 16*16 φ3mm"; "Shaft Diameter: 5mm"; "Dimension: φ28.5*33.1mm"; "Shaft Protruding Length: 13.5mm". **Used for the motor's 16 × 16 mm pattern** (items 4 and 9). | `0552c00a3ebb8b5c` |
| S2 | Flying Tech, "Sequre S2207 ... Brushless Motor for 5 Inch FPV Drones", `https://www.flyingtech.co.uk/product/sequre-s2207-1500kv-1850kv-2100kv-brushless-motor-for-5-inch-fpv-drones/` (retailer) | property `pa_motor-mounting-pattern: ⌀16mm M3`; "Stator Size: 22 × 7mm"; "M3 × 8mm semi-round hex socket screws × 5" included. **Used for the M3 screw size and as a second reading of 16 mm** (it prints "⌀16mm", not "16 × 16"; the two pages agree on 16 and S1 alone says it is a square). | `f46bd996e0a58bf4` |
| S3 | Racer.lt, "iFlight TITAN FH5 5inch 223mm ... Frame Kit", `https://racer.lt/item/iflight-titan-fh5-5inch-223mm-3k-carbon-fiber-hd-freestyle-frame-kit-5mm-arm-compatible-5inch-props-for-dji-digital-fpv-system-23058.html` (retailer, a real 5-inch frame) | "Mounting Holes: 30.5*30.5mm"; "Fits both 30.5x and 20x stacks"; wheelbase 223 mm; arm 5 mm; bottom plate 3 mm; top plate 2.5 mm; bottom to top distance 35 mm; "Recommended motors: 22xx, 23xx"; camera sizes 19\*19 and 22\*22 mm. **Used for the 30.5 mm stack square** (items 5), and as the yardstick the brief's own 158 mm square (223 mm corner to corner), 5 mm arms and 3 mm plates were chosen against. Not used as a reference value for anything else. | `8d9006be634e4de2` |
| S4 | Mall of Aviation, "Which Flight Controller is Best For FPV Drones.", `https://mallofaviation.com/?p=22516` (retailer's report) | "The industry coalesced around the 30.5mm x 30.5mm mounting standard"; for the GEPRC TAKER F405 BLS 60A V2 stack, "Mounting Standard: 30.5mm x 30.5mm (M3 holes)". **Used as the second publisher for the 30.5 mm square and for M3 on it.** | `5e3c90fef6d539bb` |
| S5 | Probots, "Gemfan Hurricane 51466 V2 3-Blade 5-Inch Propellers", `https://probots.co.in/gemfan-hurricane-51466-v2-5-inch-propellers-4-pack-orange.html` (retailer) | "Diameter: 5.1 inches"; "Mounting Hole: 5mm (Standard)". **Used for the prop diameter: 5.1 in × 25.4 mm/in = 129.54 mm** (an inch is exactly 25.4 mm), in items 9 and 10. The 5 mm hub matches S1's 5 mm shaft. | `0f88454152c2be7b` |
| S6 | Unmanned Tech Shop, "FPV Drone Propeller Size Guide", `https://www.unmannedtechshop.co.uk/blogs/knowledge-base/fpv-drone-propeller-size-guide-how-to-choose` (retailer's guide) | "A 5" frame takes props up to 5.1 inches. Larger props hit the frame"; "Even 0.5" over can cause props to strike the frame or each other under load." **Second reading of 5.1 in** as what a 5-inch frame is made for. It gives **no clearance figure**. | `884ffc896ec00271` |
| L1 | `parts/fastener/iso-273-m3-holes.json` (the parts library, ISO 273 as read in `parts/sources.json`) | M3 clearance holes 3.2 (fine), 3.4 (medium), 3.6 mm (coarse). **Used for the bolt-hole range 3.2–3.6 mm** in items 4 to 7, and the fixture's 3.4 mm. | — |

Retrieved and not used: `myfpvstore.com` (403), `robu.in` (403), `getfpv.com`
(403), `helidirect.com`, `nextfpv.com`, `iflight-rc.eu`, `racedayquads.com`,
`risingsunfpv.com.au` (429 too many requests); `kiwiquads.co.nz` and two
`aviationrc.odoo.com` pages (404). The search that found the first of them
mentioned a 4 mm hole diameter on SpeedyBee stack boards; **that page was not
fetched, so it is not used.**

**Not on any fetched page, so the brief does not claim it:** the clearance a
5.1-inch propeller needs from an arm or a plate; how far above the motor's
mounting face the propeller sits (S1 gives an overall height of 33.1 mm and a
shaft protrusion of 13.5 mm, not the seat); the diameter of the holes in a
stack board; any strap width; any density for printed or carbon-fibre
material, which is why the weight limit is a volume.

## 4. Why the sheet has fourteen items, and what is new in the scorer

`BASELINE_BRIEFS.md` §1 said the scorer takes 4 to 8 items, and
`BENCHMARK.md` §5 left room for "raised to 10 for this brief" when a brief has
more numbers than that. A frame of eleven bodies has more interfaces than
eight items can carry without bundling several into one, which would hide
which interface failed, so this sheet says `"max_items": 14` and the scorer
accepts a `max_items` between 8 and 16. A sheet without it is held to 8, as
before.

Five of the things the sheet had to ask were not measurable with the
kinds the scorer had, because they are about **several bodies at once**.
Each is a new `of`, added to `benchmark/scorer.py`'s `SPEC` and
`benchmark/measure.py`'s `MEASURES` (the two are pinned to agree):

| `kind/of` | What it measures |
|---|---|
| `count/hole_patterns` | how many times a pattern of holes (points, diameter range, tolerance, optional turns) occurs in the whole assembly, and how many bodies each occurrence runs through (`in_bodies_min`) |
| `interference/pairwise` | the largest volume shared by any two of the bodies |
| `size/volume` | the volume of a body, or of all of them |
| `clearance/props_apart` | discs of the stated diameter on each occurrence of a motor pattern are at least the stated gap apart |
| `clearance/props_frame` | the same discs, as cylinders of a given thickness at a given height above the motor-bearing body, cut no body (the blocked item) |

They share nothing with Intuition CAD's checks, like the rest of the scorer, and they
read only the STEP. `tests/test_quad_frame_sheet.py` scores a part built to
pass each and a part built to fail it.

## 5. The blocked item the owner must decide

**`props-over-frame` (#10).** The sheet carries it as `blocked` with the
reason in the item. Two numbers are missing and both are the owner's to give
or to approve:

1. **The propeller plane.** How high above the motor-mounting face the
   propeller spins, and how thick the swept slab is. Neither is on any page
   fetched (S1 gives an overall height and a shaft protrusion only). It comes
   from a motor drawing, or the owner chooses it for this brief.
2. **The margin** the discs must keep from the frame. No page fetched states
   one (S6 only says a prop too big "hits the frame"). The brief says the
   designer chooses it, and `props-apart` already holds the 20 mm between
   discs; this item holds the frame, which depends on the plane above.

Until it is decided a sheet **cannot pass**: the item reads `could not
measure`, never fail and never pass (`BENCHMARK.md` §2). The kind is built and
tested with explicit numbers (`quad_tall` in the fixture is the part that
fails it), so deciding is filling in `plane_mm`, `margin_mm` and removing
`blocked`.

## 6. What this brief does not score

The camera mount's 19 × 19 mm window and its two bolt holes, the stand-off
and plate shapes beyond the holes, and the frame's strength are not scored:
a body cannot be picked out of an assembly by what it is (the scorer picks
bodies by geometry only), and no scorer kind reads a window in an unnamed
body. The camera mount is covered by the body count, the volume, the
no-overlap and wall items, and by the visual item.
