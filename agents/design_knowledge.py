"""
design_knowledge — the shared design vocabulary, not an agent.

Every other file in this package is one agent = NAME + INSTRUCTIONS. This one
is different on purpose: it holds the design facts that several agents must
agree on, so a number only ever has to be right once.

Why it exists: an LLM asked for "a mug" will invent dimensions with nothing
behind them, skip the finishing pass, and produce a spec-compliant object that
still looks machine-made. These constants give every design-deciding agent the
same concrete answers — real ergonomic clearances, real proportions for common
object families, and the specific defects that mark a part as CAD-generated.

Composition (import these, don't retype them):
    DESIGN_KNOWLEDGE     for the agents that DECIDE the design
                         (requirementsAgent, designPlannerAgent)
    DESIGN_REVIEW_RUBRIC for the agents that JUDGE it
                         (designReviewAgent, analysisAgent, critiqueAgent)

FAMILIES is the same object table as data, for `design_checks.py` to do
arithmetic with. Prose that only a language model ever reads is a rule nothing
enforces; see the comment above FAMILIES for why both forms exist.

All dimensions are millimetres.
"""

import re
from dataclasses import dataclass

# ═══════════════════════════════════════════════════════════════════════════
# Human factors — the hand is the one dimension that is never negotiable
# ═══════════════════════════════════════════════════════════════════════════

HUMAN_FACTORS = """
HUMAN FACTORS (mm — a part a hand touches must clear these, no exceptions)
  Finger breadth (95th pct)        23        Thumb pad width           25
  Power grip (whole hand) Ø     30 – 50      optimum 38
  Precision grip (knob/dial) Ø  10 – 25
  Full-hand grip length         ≥ 100
  Pressable button / key         ≥ 10

A HANDLE OPENING HAS TWO INDEPENDENT DIMENSIONS, and each has its own rule.
Getting them the wrong way round is why a correct handle gets reported as too
small — check each number against the matching rule, not against both:

  SPAN — the length the fingers lie along (for an upright mug handle, this is
  the VERTICAL dimension of the opening). This is what the finger count buys:
      1 finger ≥ 25      2 fingers ≥ 45      4 fingers ≥ 100
      (add 12 throughout if the part will be used with gloves)

  DEPTH — the gap between the handle and the body the fingers reach through
  (for an upright mug handle, the HORIZONTAL dimension):
      ≥ 25 for fingers only        ≥ 35 for a whole-hand grip

So a mug handle opening of 35 wide x 50 tall is CORRECT for two fingers: 50 is
the span (≥ 45) and 35 is the depth (≥ 25). It is not a 35 mm two-finger
opening. When a spec gives one number for an opening, say which of the two it
is before judging it.

A loop, handle, or grip that fails the matching rule is a BROKEN part, not a
stylistic choice — it is the single most common failure in generated CAD. Size
both dimensions of the opening first, then draw the geometry around them.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Proportion — what separates a designed object from a bounding box
# ═══════════════════════════════════════════════════════════════════════════

PROPORTION = """
PROPORTION AND STANCE
- Every part has an UP. Decide it before choosing a sketch plane, and let the
  proportions read at a glance: a drinking vessel is taller than wide, a bowl
  wider than tall, a plinth wider than tall.
  WHERE THE RATIO COMES FROM: if the object is in the family table below, that
  entry is authoritative — it holds real measured ranges. Use these only for an
  object the table does not list, and pick the class that matches the form
  rather than lumping all vessels together, because they genuinely differ:
      mug-like (handled, squat)   H/Ø 0.9–1.4
      tall cup / tumbler / pen pot H/Ø 1.0–2.0
      bowl                        H/Ø 0.3–0.6
      bottle / vase (necked)      H/Ø 2.0–4.5
  These are VESSELS. A holder sized by the articles it holds (cards, cells,
  tools, a device) is not one: its proportions are its pockets plus their
  walls, and no class band applies to it.
  A part inside its family's range is CORRECT even if it sits outside the class
  range; do not report it as off-proportion for that alone.
  THE CONVERSE IS NOT TRUE, AND THAT IS THE HALF THAT COSTS A ROUND. A part
  inside the CLASS range and outside its own family's is a REJECTED plan, not a
  tolerated one — the gate blocks it whenever the user did not fix the size.
  These four bands are wider than the family bands they cover, in both
  directions: a vase at the 4.5 printed here and a tumbler at the 1.0 printed
  here are both rejected. So for anything the family table lists, these numbers
  are not a fallback and not a second opinion. The band that actually decides is
  printed with the families themselves, under THE H/Ø BAND EACH FAMILY ENTRY
  PERMITS.
- Avoid accidental cubes. When three dimensions land within ~10% of each other
  and nothing in the brief demanded it, the form reads as unresolved — commit
  to a dominant axis. THE FAMILY TABLE OVERRIDES THIS, as it does the stability
  and wall rules: a mug at Ø95 x H90 is three dimensions within 6% and a legal
  Coffee mug entry at the same time, so a part inside its family's range is not
  a cube defect and must not be reported as one.
- STABILITY, honestly: base width ÷ height ≥ 0.4 for anything that should
  shrug off a knock (a mug is ~0.8, a pen cup ~0.65). Tall vessels legitimately
  go lower — a bottle is ~0.25, a vase is ~0.35 — and that is not a defect,
  because the mass sits low and the base is thickened. Below ~0.2 with a high
  centre of mass IS tip-prone: widen the foot or weight the base.
  A part with no flat base at all is a different failure (D6), not a ratio.
- Symmetry is the default. Break it only where a function requires it, and
  then break it decisively — a 2 mm offset reads as an error, 20 mm reads as
  intent.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Derivation — how to CHOOSE dimensions. Makers only.
# ═══════════════════════════════════════════════════════════════════════════
#
# Split out of PROPORTION because it is instruction for an agent picking
# numbers, and a reviewer never acts on it. It was costing every reviewer
# prompt ~2.4 KB it could not use, on a provider that 504s on a large prompt.

DESIGN_DERIVATION = """
DERIVING DIMENSIONS (for whoever is choosing them)
- ONE RADIUS FAMILY. Pick a base radius R from the part's wall thickness and
  derive the rest as R, 2R, 3R. Five unrelated radii is the clearest tell of
  a machine-assembled model.
- Relate dimensions to each other rather than inventing each one: derive
  features from the primary dimension (handle section = wall × 3) so the part
  scales coherently and the parameters mean something.
  WALL THICKNESS IS THE EXCEPTION — it does not scale with size. Wall ≈ Ø/25
  holds only up to about Ø100; past that, hold it at 4–5. Wall is set by the
  material and the process, not by diameter, so a 180 mm bowl has the same
  ~4 mm wall as a 90 mm mug rather than twice it. Scaling it linearly is how a
  large vessel ends up looking moulded from a solid block.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Function — the working dimension, which is the one nothing was measuring
# ═══════════════════════════════════════════════════════════════════════════
#
# Every rule above this line is about the OUTSIDE of the part: proportion,
# stance, wall, edges. A vessel is not its outside. An observed mug came back
# with the right diameter, the right height, the right handle and a cavity too
# shallow to drink from — correct from every angle that does not look into it,
# and useless. Nothing in the knowledge said how deep the inside goes, so
# nothing in the plan said it either, and every measured check passed the part.

FUNCTIONAL_FIT = """
FUNCTION FIRST — SIZE THE WORKING DIMENSION, THEN DRAW THE PART AROUND IT
What an object gives the thing it holds is what the object is. Fix that space
first and derive the outside from it; a part sized from the outside in comes
out looking right and doing nothing.

A VESSEL IS ITS CAVITY. Derive it in this order, and state every line:
    inner_dia    = outer_dia - 2 × wall
    floor        = wall        (a shell with the top face removed leaves
                                exactly one wall under the cavity — thicken it
                                only on purpose, never past 0.2 × height)
    cavity_depth = height - floor
    capacity_ml  = π/4 × inner_dia² × cavity_depth ÷ 1000
Then check that capacity against what the object is FOR, brim-full:
    coffee mug ≥ 250 ml   tumbler ≥ 250   bowl ≥ 400
    pen cup — not a volume: a pen is ~140 long, so the cavity needs ≥ 60 deep
    vase, bottle — water ≥ 60 deep, and the neck has to pass what goes in
Those floors are what the SMALLEST entry in the family table below still
clears; they say "this cannot be used", not "this is the right size".

A cavity that stops short is what this prevents: a mug hollowed 30 deep into a
95 tall body holds a mouthful, looks right from every angle that does not look
into it, and passes the bounding box, the fill ratio, the opening and the
stance. The plan is the only place it is visible, so the plan has to say it.

ANY working dimension gets the same treatment: a phone slot takes the phone
plus its case, a hook takes what hangs on it, a boss takes its screw. Name it
as a parameter and derive the enclosing form from it.

AN OBJECT BUILT AROUND AN ARTICLE IS SIZED BY THE ARTICLE. A dispenser, a
holder, a stand, a caddy, a dock: the thing it holds is the working dimension.
Name that thing's OWN dimensions as parameters first — roll_dia, roll_width,
core_dia — and derive every dimension of the part from them. A parameter list
that describes only the part itself has left the article nowhere to go, and
nothing downstream can see it: every measured check in this system looks at
the part, never at what the part is for.

A CASE IS SIZED BY THE DEVICE, AND A DEVICE IS NOT ITS CIRCUIT BOARD. A
board's length and width are its footprint; its HEIGHT is the tallest thing
on it (a connector stack, header pins, a cooler) plus whatever it stands on,
and a case built round a bare 1.6 mm board is a case the device does not fit.
Every connector the user plugs into sits on an edge and needs its own opening
in the wall it faces, the connector's size plus clearance; a header pointing
UP is reached through the lid, never through a side wall.
The board stands on STANDOFFS at its own mounting holes, 3 to 5 mm off the
floor, with a pilot for each screw; a board left loose slides about whenever a
plug goes in. Its openings are then centred at floor + standoff + board + half
the connector's height.

ANYTHING THAT TURNS HAS AN AXIS, AND THE AXIS IS HALF THE FIT. Say which way
it runs before choosing a sketch plane — "the roll turns about X" — because a
rotating article sweeps a cylinder, its outer diameter across and its own
width along, and that swept cylinder is a VOID the part has to leave empty:
    bore Ø     = core_dia + 0.4 at least. A turning fit is looser than a
                 clearance fit, and a printed hole needs the process oversize
                 (see PROCESS RULES) on top of that.
    bore AXIS  = along the article's WIDTH, never across its diameter
    clearance  = article_dia + 2, on BOTH axes perpendicular to the bore
    span       ≥ article_width + 1 between whatever two faces carry it
THE BORE COMES FROM THE CORE AND THE SPACE COMES FROM THE OUTSIDE, and mixing
those two is the whole failure. A Ø25 bore sunk down through a 40 tall block
is a perfectly good hole for the core of a Ø75 roll that then has nowhere to
be: the part is 25 wide and the roll needs 77 clear on both axes across that
bore. It builds, it renders, it measures correctly, and it does not work.
If the article hangs on a stub OUTSIDE the body instead, say so in the stance
— that is a different part, and the same arithmetic still decides it.

YOU DO NOT GET TO INVENT THE ARTICLE'S SIZE. It is a real thing in the world
with real dimensions, and guessing them is guessing the whole part. If the
numbers are not in the brief and not in the table below, SAY SO AND ASK FOR
THEM RATHER THAN ROUNDING — the harness researches an object it has no entry
for, and what comes back is marked VERIFIED with the sentence it was read
from. A researched figure outranks the table; the table outranks a derivation;
a derivation outranks a guess; and there is no tier below that a plan may use.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Connectors — the openings a case for a device has to leave
# ═══════════════════════════════════════════════════════════════════════════
#
# A case is sized by the device (FUNCTIONAL_FIT), and a device is reached
# through its connectors. Their sizes are published standards, the same on
# every board that carries them, and the agents guessed them: a live Pi 5
# run (20261011_033724) cut a 14 x 6 opening for an RJ45 jack that is 16 x
# 13.5, 12 x 3 for a USB-A plug whose shell alone is 12 x 4.5, and put every
# one of them through the lid, where no edge connector is reached from. Data,
# because `design_checks` does arithmetic with it; the prose below is rendered
# from it so the two cannot drift.


@dataclass(frozen=True)
class Connector:
    """One standard connector, as a case wall sees it.

    `min_mm`  the smallest opening the PLUG's shell passes at all (plug
              shell + about 0.5 a side). Under this nothing plugs in.
    `size_mm` the opening to cut: room for a typical moulded plug body.
    `above_board_mm` how far the connector stands above the board it is
              soldered to — the device is at least this plus the board.
    `entry`   `edge` (the plug goes in sideways, through the wall the
              connector faces) or `top` (pins pointing up, reached through
              the lid).
    `round`   the opening is a hole, and the sizes are diameters.
    """
    name: str
    min_mm: tuple[float, float]
    size_mm: tuple[float, float]
    above_board_mm: float
    entry: str = "edge"
    round: bool = False


CONNECTORS: dict[str, Connector] = {c.name: c for c in (
    Connector("USB-A", (13.0, 5.5), (15.0, 8.0), 7.0),
    Connector("USB-A stacked pair", (13.0, 15.0), (15.0, 17.0), 16.0),
    Connector("USB-C", (9.3, 3.4), (12.5, 7.0), 3.3),
    Connector("micro-USB", (7.5, 2.8), (11.0, 7.0), 2.8),
    Connector("HDMI", (14.5, 5.0), (17.0, 8.0), 6.0),
    Connector("mini-HDMI", (11.0, 3.0), (13.0, 6.0), 3.5),
    Connector("micro-HDMI", (6.9, 3.2), (10.0, 7.0), 3.5),
    Connector("RJ45 Ethernet", (12.5, 11.5), (16.5, 14.0), 13.5),
    Connector("3.5 mm audio jack", (4.0, 4.0), (7.0, 7.0), 6.0, round=True),
    Connector("DC barrel jack", (6.0, 6.0), (9.0, 9.0), 11.0, round=True),
    # Sized by its pin count, so no one opening: 2.54 per pin pair x 5.1,
    # plus clearance. Here for its height and for which way it is reached.
    Connector("pin header", (0.0, 0.0), (0.0, 0.0), 8.5, entry="top"),
)}

#: A circuit board, which a device's connectors stand on.
BOARD_THICKNESS_MM = 1.6
#: The pitch of a standard pin header.
HEADER_PITCH_MM = 2.54


@dataclass(frozen=True)
class Board:
    """A widely used circuit board's published footprint.

    `holes_mm` are the mounting-hole centres measured from the corner where
    the board's X and Y edges meet, X along `size_mm[0]`. `edges` says which
    connectors sit on which edge, in that same frame.
    """
    name: str
    pattern: str            # regex naming it in a brief or spec
    size_mm: tuple[float, float]
    holes_mm: tuple[tuple[float, float], ...]
    screw: str
    edges: str
    #: (connector, edge, along) for each edge connector: the edge in the
    #: board's own frame, "+x" being the X = length edge and "-y" the Y = 0
    #: edge, and the connector's centre ALONG that edge (y on an x edge, x on
    #: a y edge) where the drawing gives it, else None. The same facts as
    #: `edges`, as data a check can turn with the board.
    ports: tuple[tuple[str, str, float | None], ...] = ()


_PI_HOLES = ((3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5))


#: Footprints a case is most often built around. Published mechanical
#: drawings; the same on every board of the family. Research could not read
#: them reliably — the Pi drawing's PDF text is bare numbers, and keyless
#: search rarely reaches it — so a Pi 5 case was designed on four live runs
#: with its standoffs guessed, once at the corners of the box where they
#: merged into the lid's screw bosses (20261011_123828).
BOARDS: dict[str, Board] = {b.name: b for b in (
    # Positions from Raspberry Pi Ltd's mechanical drawings (datasheets.
    # raspberrypi.com, rpi5/ and rpi4/). The 5 and the 4 put the Ethernet at
    # opposite ends of the same edge, so one row for both was wrong for one.
    Board("Raspberry Pi 5",
          r"raspberry\s*pi\s*5\b|\bpi\s*5\b",
          (85.0, 56.0), _PI_HOLES, "M2.5",
          "the RJ45 Ethernet (centre y 10.2) and two USB-A stacked pairs "
          "(y 29.1 and 47) on the X = 85 short edge, standing 3 mm past it; "
          "USB-C power (x 11.2) and two micro-HDMI (x 25.8 and 39.2) on the "
          "Y = 0 long edge; the 40-pin GPIO header along the Y = 56 long "
          "edge, centred x 32.5, y 52.5, pins up",
          ports=(("RJ45 Ethernet", "+x", 10.2), ("USB-A", "+x", 29.1),
                 ("USB-A", "+x", 47.0), ("USB-C", "-y", 11.2),
                 ("micro-HDMI", "-y", 25.8), ("micro-HDMI", "-y", 39.2))),
    Board("Raspberry Pi 4",
          r"raspberry\s*pi\s*4\b|\bpi\s*4\b",
          (85.0, 56.0), _PI_HOLES, "M2.5",
          "two USB-A stacked pairs (centre y 9 and 27) and the RJ45 Ethernet "
          "(y 45.75) on the X = 85 short edge; USB-C power (x 11.2), two "
          "micro-HDMI (x 26 and 39.5) and the 3.5 mm audio jack (x 54) on "
          "the Y = 0 long edge; the 40-pin GPIO header along the Y = 56 long "
          "edge, centred x 32.5, y 52.5, pins up",
          ports=(("USB-A", "+x", 9.0), ("USB-A", "+x", 27.0),
                 ("RJ45 Ethernet", "+x", 45.75), ("USB-C", "-y", 11.2),
                 ("micro-HDMI", "-y", 26.0), ("micro-HDMI", "-y", 39.5),
                 ("3.5 mm audio jack", "-y", 54.0))),
    Board("Raspberry Pi model B (Pi 2, 3)",
          r"raspberry\s*pi\s*(?:[23]|model\s*b)\b|\bpi\s*[23]\b",
          (85.0, 56.0), _PI_HOLES, "M2.5",
          "two USB-A stacked pairs and the RJ45 Ethernet on the X = 85 short "
          "edge; micro-USB power, a full-size HDMI and the 3.5 mm audio jack "
          "on the Y = 0 long edge; the 40-pin GPIO header along the Y = 56 "
          "long edge, pins up",
          ports=(("USB-A", "+x", None), ("RJ45 Ethernet", "+x", None),
                 ("micro-USB", "-y", None), ("HDMI", "-y", None),
                 ("3.5 mm audio jack", "-y", None))),
    Board("Raspberry Pi Zero",
          r"raspberry\s*pi\s*zero|\bpi\s*zero\b",
          (65.0, 30.0), ((3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)),
          "M2.5",
          "mini-HDMI and two micro-USB on the Y = 0 long edge; the GPIO "
          "header along the Y = 30 edge",
          ports=(("mini-HDMI", "-y", None), ("micro-USB", "-y", None))),
    Board("Arduino Uno",
          r"arduino\s*uno\b",
          (68.6, 53.3), ((14.0, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)),
          "M3",
          "USB-B and the DC barrel jack on the X = 0 short edge; the headers "
          "along both long edges, pins up",
          ports=(("DC barrel jack", "-x", None),)),
)}


def board_named(*texts: str | None) -> Board | None:
    """The board a brief or spec names, if it is one in `BOARDS`."""
    text = " ".join(str(t or "") for t in texts)
    # A Zero is also "a Raspberry Pi": test the narrower name first.
    for key in ("Raspberry Pi Zero", "Raspberry Pi 5", "Raspberry Pi 4",
                "Raspberry Pi model B (Pi 2, 3)",
                "Arduino Uno"):
        if re.search(BOARDS[key].pattern, text, re.I):
            return BOARDS[key]
    return None


#: What the board table can answer: a question about any of these on a board
#: it holds is answered from it, and anything else still goes to research.
_BOARD_FACT = re.compile(r"dimension|size|footprint|length|width|thick|height|"
                         r"tall|hole|mount|standoff|screw|connector|port|edge|"
                         r"layout|position|location|where|header|gpio|usb|hdmi|"
                         r"ethernet|rj45", re.I)


def board_answer(question: str) -> str:
    """What the tables say about the board *question* asks about, or "".

    A planner on 20261011_211124 was told by the gate that the Pi's Ethernet
    stands "13.5 above its 1.6 board", and asked research for the board's
    thickness anyway: a search, two unreadable PDFs and nothing verified.
    Every figure below is one the run already had.
    """
    board = board_named(question)
    if board is None or not _BOARD_FACT.search(question or ""):
        return ""
    holes = ", ".join(f"({x:g}, {y:g})" for x, y in board.holes_mm)
    on = [c for c in CONNECTORS.values()
          if re.search(rf"(?<![\w-]){re.escape(c.name)}s?(?![\w-])", board.edges, re.I)
          or (c.entry == "top" and re.search(r"\bheaders?\b", board.edges, re.I))]
    on = [c for c in on if not any(c.name != o.name and c.name in o.name for o in on)]
    heights = ", ".join(f"{c.name} {c.above_board_mm:g}" for c in on)
    return (f"{board.name}: board {board.size_mm[0]:g} x {board.size_mm[1]:g} "
            f"x {BOARD_THICKNESS_MM:g} mm thick; {board.screw} mounting holes "
            f"at {holes}, from the corner where its X and Y edges meet, X "
            f"along its length. {board.edges[0].upper()}{board.edges[1:]}. "
            f"Above the board, in mm: {heights}.{_header_cut(board)}")


def _header_cut(board: Board) -> str:
    """The opening a board's pin header needs, from its pin count."""
    hit = re.search(r"(\d+)-pin\b", board.edges)
    if not hit:
        return ""
    pairs = int(hit.group(1)) // 2
    span = pairs * HEADER_PITCH_MM
    return (f" The {hit.group(1)}-pin header is {pairs} pin pairs at "
            f"{HEADER_PITCH_MM:g} mm, {span:g} x {2 * HEADER_PITCH_MM:g} mm; "
            f"an opening through the lid for it is {span + 1:g} x 6 mm, "
            f"centred over it.")


def _board_table() -> str:
    rows = []
    for b in BOARDS.values():
        holes = ", ".join(f"({x:g}, {y:g})" for x, y in b.holes_mm)
        rows.append(f"    {b.name}: {b.size_mm[0]:g} x {b.size_mm[1]:g} mm; "
                    f"{b.screw} holes at {holes}. {b.edges}.")
    return "\n".join(rows)


def _connector_table() -> str:
    rows = []
    for c in CONNECTORS.values():
        if not c.size_mm[0]:
            rows.append(f"    {c.name:<20} cut 2.54 per pin pair x 6, over the "
                        f"whole header  stands {c.above_board_mm:g}  lid")
            continue
        shape = "Ø" if c.round else ""
        size = (f"{shape}{c.size_mm[0]:g}" if c.round
                else f"{c.size_mm[0]:g} x {c.size_mm[1]:g}")
        least = (f"{shape}{c.min_mm[0]:g}" if c.round
                 else f"{c.min_mm[0]:g} x {c.min_mm[1]:g}")
        reach = "lid" if c.entry == "top" else "wall"
        rows.append(f"    {c.name:<20} cut {size:<10} never under {least:<11} "
                    f"stands {c.above_board_mm:<5g} {reach}")
    return "\n".join(rows)


BOARD_FOOTPRINTS = f"""
BOARDS A CASE IS BUILT ROUND — THEIR HOLES AND EDGES ARE PUBLISHED
The board stands on a standoff under EACH of its mounting holes, never at the
corners of the box (that is where the lid's screws go). Hole centres are from
the board's own corner, X along its length; set the board in the cavity and
add its offset. The edges say which wall each port opening goes in.
{_board_table()}
"""


CONNECTOR_OPENINGS = f"""
CONNECTORS ARE STANDARD — LOOK THE OPENING UP HERE, NEVER GUESS IT
A port opening is sized by the connector's PLUG, and plugs are published
standards. "cut" is the opening to make (room for a moulded plug body);
"never under" is where the plug's metal shell stops passing at all.
"stands" is how far it rises above its board (mm) — the device is at least the
tallest of these plus a {BOARD_THICKNESS_MM:g} board. "wall" means the plug
goes in sideways, so the opening goes through the SIDE WALL the connector
faces, never the lid; "lid" means pins pointing up.
{_connector_table()}
Name the connector in the step that cuts its opening ("USB-C opening on the
-Y wall, 12.5 x 7"), so the size can be checked against this table, and give
its centre as THREE world coordinates: on a -Y or +Y wall (x along the wall,
the wall's own y, z), on a -X or +X wall (the wall's own x, y along it, z),
where z = floor + standoff + board + half the connector's "stands" height.
"""

# What an opening round a device's own feature has to clear. A case's openings
# were cut at the feature's bare size or at a round guess — a 6 x 6 hole for a
# phone camera module four times that size, 4 x 4 for a 26 mm volume rocker,
# 0.45 x 0.45 for a button whose datasheet figure was how far it stands proud
# (20261013_203643, 20261013_212729). An opening clears the feature, the
# finger or plug that reaches it, and the fit's tolerance, so each kind has a
# margin, and a size to fall back on that is the large end of real devices.
DEVICE_FEATURE_OPENINGS = """
DEVICE FEATURES — HOW BIG A CASE'S OPENING FOR EACH ONE IS
An opening is the feature's own outline PLUS the margin here, each side.
A datasheet's small figures (0.45, 1.85, 3.48) are how far a button or a
camera stands PROUD, never its size. Where nothing gives the feature's size,
use the fallback, which is the large end of real devices — too big costs
a little protection, too small makes the case useless.
  camera module / lens group   module footprint + 1.5 each side; fallback
                               phone 35 x 35 at the top corner of the back
  flash, sensor, single lens   + 1 each side; fallback dia 8
  button / rocker / switch     length + 2 each end, height >= 4 (the wall
                               is cut through so a finger reaches it);
                               fallback phone volume rocker 30 x 5, side
                               button 20 x 5, mute/action 10 x 5
  charging / data port         the CONNECTORS table's cut (USB-C 12.5 x 7)
  speaker or mic grille        the grille's extent + 1 each side; one slot
                               over a row of holes, not a hole per hole
  screen                       the harness opens it: footprint less a lip
  corner radius (the article)  fallback phone 10, tablet 15, remote 6
Openings for features side by side on one wall (volume up and down, a port
and its speakers) are listed apart, each at its own place.
WHERE NOTHING SAYS WHERE A FEATURE IS, COVER WHERE IT CAN BE — never a point
guessed in the middle of a face. One opening over the stretch the feature
occupies on devices of its kind is right on every one of them; a small hole
at a guessed place is wrong on nearly all. For a phone: its camera module in
the top-left corner of the back as seen from the back ("on": "back",
"from_mm": {"top": 20, "left": 20}, "seen_from": "back"), at the fallback
size; its buttons one slot per side over
the upper half of that side, 25 to 75 below the top end, 5 high; its
speakers and microphones one slot along the bottom end each side of the
port. Say in `assumptions` that the place is covered, not known.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Methods — how a part that holds something is made to work
# ═══════════════════════════════════════════════════════════════════════════
#
# Everything above says what a good part IS: its proportions, its clearances,
# its walls. The harness then checks a plan against those, and rejects the ones
# that miss. A rejection teaches only after the fact, and at 138-700 s a planner
# call a plan that is rejected twice has cost most of an evening. So this is the
# other half: the METHOD, stated before the plan is written, in the order the
# decisions depend on each other, with the sizes that make each step come out
# right. It is written by NEED — hold, keep in, get out, repeat — and never by
# object, so it applies to a part nobody has listed.

MECHANISM_METHODS = """
HOW A PART THAT HOLDS SOMETHING IS MADE TO WORK — the method, in order
Use this for any part that holds, carries, guards, supports or locates an
article. State each line in the plan; the harness checks the lines you state.

1. THE ARTICLE: its three sizes in mm, from the brief, the spec or a checked
   research fact. Never from memory — the whole part is sized from them.
2. ORIENTATION: which way is down while it is used, and which axis of the PART
   that is. Decide it before drawing anything; every later line depends on it.
3. ACCESS: the ONE direction the article goes in and out. Every other
   direction is closed by a wall, a floor or a stop. Two openings is a hole the
   article falls through.
4. THE CAVITY, from the article and a fit — add this TOTAL to each of the two
   cross-section sizes:
       press fit 0.2    slip fit 0.4 (the default)    free fit 0.7
   A printed slot needs its process oversize on top (see PROCESS RULES). The
   depth along the opening takes at least a quarter of the article's length and
   ordinarily 40%: shallower and it is balanced in the mouth, not held. Stand
   the article's LONGEST side along the opening — it needs the smallest slot
   and is held the most. More than ~3 mm of slack on a side and it rattles.
   A FLAT article (its thinnest size under a fifth of the next) is the
   exception: LIE IT FLAT, opening up, in a pocket its footprint plus the fit
   and its thickness plus 0.4 deep, one pocket per article — a slot standing
   it on its edge holds a fraction of it and lets it fall when tipped.
5. KEEP IT IN. Pick the ONE that fits how the part is used:
     - the opening faces straight up: gravity does it, no retainer needed;
     - FRICTION: a press fit with walls thin enough to flex (1.2-1.6 mm);
     - a DETENT: a bump 0.3-0.5 mm proud on two opposite walls, 60-70% of the
       way in — a Ø1 mm [rod] laid along the wall with its centre on the wall
       face stands 0.5 proud; it narrows the slot only where it sits;
     - a LIP: 0.8-1.2 mm of overhang across the mouth over at least a third
       of its width;
     - a MAGNET: a round pocket the magnet's Ø + 0.2 and its thickness + 0.2,
       with 0.8 mm left behind it ([face_pocket]).
   A retainer is a feature with a size, built by its own step.
6. LET IT OUT AGAIN. An article sunk into a slot with nothing to grip is
   stuck. Leave at least 6 mm of it standing proud of the mouth, or cut a
   finger notch through the wall at the mouth: at least 12 mm wide and 4 deep
   (an [extrude_rectangle] at the mouth with operation `cut`).
7. MORE THAN ONE: the pitch between neighbours is the cavity's size across the
   row plus a wall (1.6 mm at the least); the length is n x pitch + one wall.
   Build one cavity and repeat it with [pattern_rectangular], or give each its
   own step — and state the count, the pitch and the total as parameters.
   EVERY cavity needs its OWN way out (line 6): a notch through an outer face
   opens only the cavity nearest that face, never one further in. Lay them in
   ONE row, so each keeps a side wall to the outside, and cut each cavity's
   notch through that side wall, centred on it — not through the row's ends.
8. THE ENVELOPE is the cavity plus a wall on every side but the opening (and a
   floor under it), derived from lines 4 and 7 — never chosen first and fitted
   round the cavity afterwards.
9. THEN edges, proportions and the signature, exactly as for any other part.

Write the cavity's numbers in the step that cuts it AND as parameters. A
cavity that is declared and never cut is a part that does not hold anything.
"""


# ═══════════════════════════════════════════════════════════════════════════
# Attachment — where two pieces meet, which nothing was measuring either
# ═══════════════════════════════════════════════════════════════════════════
#
# FUNCTIONAL_FIT above is about the space a part leaves. This is about the
# place two pieces of it touch, and it is the same kind of hole in the
# knowledge: every rule in this file sizes ONE form, and a handle, a boss, a
# lug, a spout, a bracket arm and a foot are all a SECOND form landing on the
# first. Nothing said how they land, so every plan on record guessed — and the
# guess is visible in the numbers. Of the 23 logged plans that state a handle
# path, three put an end where there is no wall for it to land in: two stated
# both ends at the RIM radius of a body they had just tapered (9.3 mm of thin
# air at the lower end on one of them), and one stated both ends exactly ON the
# surface, which touches along a line and fuses nothing.
#
# The failure has two faces and they are the same mistake: the piece stops
# short of the body, or it carries on through it into a space that had to stay
# clear. Both come of aiming at a SURFACE — which is a thing with no thickness,
# so you cannot hit it — instead of aiming at an OVERLAP.

ATTACHMENT = """
WHERE TWO PIECES MEET, THEY MUST OVERLAP — CONTACT IS NOT CONNECTION
A handle, a lug, a boss, a spout, a rib, a bracket arm, a foot: each is a
second form landing on the first, and how it lands is a dimension of the
design like any other. State it. Two pieces that merely touch share a line or
a point, not a volume, and a modelling kernel fuses NOTHING across it — the
operation reports success and the part comes out in pieces that fall apart the
moment it is made. So the piece has to run INTO the body, and how far is a
number the plan owns:
    OVERLAP (each end)  0.4 – 0.6 x the wall it lands in, and never the whole
                        wall. On a 4 mm wall that is 1.5 – 2.5 mm.
    and NEVER measured off the arriving piece. Half a Ø12 bar is 6 mm; a mug
    wall is 4. Sink the bar by its own half-thickness and it comes out inside
    the cup.

A SWEPT PIECE DOES NOT END AT A POINT — IT ENDS ON A DISC, AND THE DISC LEANS.
The cut face at the end of a sweep sits square to the PATH, not square to the
wall, so its deep edge digs past the centreline by half the section times how
far the path is from meeting the wall head-on. That lean comes out of the same
wall the overlap needs. State the overlap as the DEEPEST POINT, and give it
the same 0.4 – 0.6 of the wall; the centreline then has to sit shallower than
that, not deeper.

WHICH MAKES A LOOP'S SPAN AND ITS DEPTH ONE DECISION, NOT TWO. The lean is
zero when the arc is a half-circle and grows as it closes up, so:
    span (between attachment centres) ~= 2 x (clear depth + half the section)
A mug handle 35 deep on a Ø12 bar therefore wants ~82 mm between its ends, not
50. Choose the depth from HUMAN FACTORS, then let the span follow — and note
that this makes the OPENING larger, never smaller, so nothing ergonomic is
given up by obeying it. A loop drawn much tighter than this cannot be landed
in a thin wall at all: whatever radius its ends are given, the lean has eaten
the overlap and the piece meets the body along a crease.

THE SURFACE IT LANDS ON HAS AN ANGLE, AND THE ANGLE IS THE HALF THAT GETS
MISSED. A body that tapers, waists, swells or curves does not have "a
diameter" — it has a different one at every height, and an attachment states
one number for a place where the answer is a function:
    on a straight-line taper   r(z) = r_foot + (r_rim - r_foot) x z / height
    the wall's outward normal is tilted from horizontal by
        alpha = atan((r_rim - r_foot) / height)
Both ends of a handle sit at DIFFERENT heights, so they sit at DIFFERENT
radii, and one radius cannot serve both. Ø88 rim to Ø65 foot over 98 puts the
wall 3.5 mm further in at z=18 than at z=80: state one radius for both ends
and the near end buries 3.5 mm too deep while the far end floats 3.5 mm clear
of anything — on a 4 mm wall, one end through into the cavity and the other
attached to air. Give every attachment its OWN radius, computed at ITS OWN
height, and aim it along the wall's normal there rather than straight in.

WHICH LEAVES TWO WAYS TO BUILD IT, AND BOTH ARE LEGITIMATE. Choose one and
say which in the step:

  A. LAND ON THE SURFACE. Compute r(z) at each attachment, put the end
     0.4–0.6 wall inside it, and angle the end to meet the wall square. Exact,
     one operation, and it needs the surface to be one you can write down —
     a cylinder, a straight taper, an arc whose radius you chose.

  B. OVERLAP AND TRIM — build it deliberately TOO FAR IN, then remove what
     you over-built. Run the piece well past the surface so it certainly
     intersects whatever the wall really is, join it, and then RE-CUT the
     space that had to stay clear: revolve the cavity profile again as a cut,
     or extrude a sketch of the clear zone and cut with it. The re-cut removes
     exactly the intrusion and nothing else, and on a piece that landed
     correctly it removes nothing at all — so it is safe to run either way.
     Use this whenever the surface is curved, splined, already filleted, or
     simply not worth deriving: it converts a two-sided precision problem
     ("must not miss, must not break through") into a one-sided robust one.
     THE RE-CUT IS BOUNDED BY WHAT HAS TO REMAIN, NOT BY WHAT HAS TO GO. A
     void is a space INSIDE the part, so it starts at the top of the floor —
     one wall thickness up from the base — and never at zero. Stated from the
     bottom it does not clear the cavity, it removes the cavity's floor, and
     the part becomes a tube: one body still, volume down as a cut should be,
     and nothing to stand on or hold anything in. Say where the void STOPS at
     both ends and what is left under it.

  Strategy B is the general answer and A is the tidy one, and B is the only
  one that works on a loop too tight to square up: driving the ends clean
  through the wall has no lean term in it at all, because the leaning cut face
  finishes inside the material and is removed with the re-cut. Measured on a
  Ø87.5 mug with a Ø12 handle 35 deep over a 62 mm span — a shape A cannot
  land — B shares 821 mm³ of material with the body against A's 246, and the
  re-cut takes back the 63 mm³ that reached into the cavity. A part with an
  interior that must stay clear — any vessel, any bore, any slot, any
  clearance the article needs — should say in its steps that the void is
  re-cut after the last feature that could reach into it.

CHECK IT, DO NOT ASSUME IT. A join that failed and a join that worked look
identical from outside, so name in the step what the build should read back:
one body, ONE CONNECTED PIECE (a body in two disconnected lumps is a join that
never happened), and the void still the size the plan gave it.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Substance — every rule above sizes a VOID. The solid needs a floor too.
# ═══════════════════════════════════════════════════════════════════════════
#
# HUMAN_FACTORS sizes the opening, FUNCTIONAL_FIT the cavity, PROCESS_RULES
# the wall, PROPORTION the envelope. All four measure space. Nothing measured
# the MATERIAL between them, so a plan could specify a Ø3 rod to carry a full
# mug and clear every check in `design_checks.py` — which is exactly what
# 20260825_180936 did, and it was reported as "the handle is really skinny".
#
# The lever paragraph is the load-bearing half. That run's design gate did not
# have ATTACHMENT in its rubric, reasoned about the join from scratch, and
# rejected a correct Ø9 handle for a defect the harness had already made
# impossible — the removed `sweep_handle` action solved the embed against the
# cap tilt and bounded it at wall/2, so a thick member could not reach the cavity. Its
# prescription, "reduce handle diameter to ≤ wall thickness (e.g. Ø3 mm)", was
# copied into the next plan parenthetical and all. A reviewer that pulls the
# wrong lever writes the defect itself, so say which lever it is.

MEMBER_STRENGTH = """
A SOLID MEMBER HAS A MINIMUM SECTION, THE WAY A WALL HAS A MINIMUM THICKNESS
A handle, a leg, an arm, a hook, a stem, a spoke, a prong, a bracket arm: each
is a piece of solid that carries a load, and its cross-section is a dimension
the plan owns. Every other rule here sizes a space — the opening, the cavity,
the wall, the envelope. A part can satisfy all of them and still be built out
of wire.
    SECTION (a member that carries load, or that a hand bears on)
        >= 3 x the wall it grows out of        (one radius family — the
                                                same derivation that gives
                                                every other feature its size)
        and never below the process structural minimum: 3 mm on FDM, where
        0.8 is what will merely PRINT and 3 is what will take a load.
    AND WHERE FINGERS WRAP IT, Ø8-14. Thinner cuts into the hand under load
    however strong the material is: a Ø3 rod holding 400 ml is a cheese wire.

THE ONE EXCEPTION IS A STIFFENER, and it goes the other way. A rib, a fin, a
gusset or a web is deliberately THINNER than the wall it braces — 40-60% of it
on a moulded part — because a rib as thick as its wall sinks the surface. A
stiffener holds a shape; a member holds a load. Size them by different rules.

SECTION AND EMBED ARE INDEPENDENT NUMBERS — PULL THE RIGHT ONE
A member that would reach through into a cavity is a fault in HOW FAR IT IS
SUNK, never in how thick it is. The overlap is 0.4-0.6 of the wall whatever
the arriving piece measures, so the fix is to sink it LESS. Thinning the
member to fit the wall is the standing mistake here: it reads as caution, it
resolves the intrusion, and it silently replaces a working part with one that
snaps. A Ø12 bar on a 4 mm wall is correct and sinks 2 mm; a Ø12 bar sunk 6 mm
is the same bar with the wrong embed.
"""

ASSEMBLY_FIT = """
AN OBJECT MADE OF SEVERAL PARTS IS SEVERAL PARTS, NOT ONE BODY WITH A LINE ON IT
Everything else here sizes a single solid. A box with a lid, a hinged case, a
knob on a shaft, a clamp that tightens: each is two or more pieces that are
MADE separately and go together afterwards, and the difference is not
cosmetic — a lid modelled as part of the box cannot be opened, printed or
assembled, however correct its shape.
    A PART is one piece that leaves the machine on its own. Give each one a
        name, build its geometry, and declare it a part.
    A JOINT is what one part is allowed to do relative to another. Two parts
        that merely touch have no stated relationship at all.
    Exactly ONE part is grounded — the base, the body, the frame. Everything
        else is positioned relative to it.
    A JOINT MAKES NOTHING YOU CAN PRINT. It tells Fusion how two parts may
        move; it adds no material. A hinged lid is a joint AND the hinge itself
        — knuckles on each part and a pin through them, or a pin standing out
        of one part into a socket in the other — and the hinge is geometry
        with its own steps, sizes and clearance. A plan whose only hinge is a
        [joint] step prints as a box and a loose flat lid. A pin hinge is ONE
        [hinge] step between the finished base and lid: its knuckles are
        bosses round a bore over the pin, never pegs at the pin's own size
        pushed into sockets — a peg across the hinge line cannot turn at all.

STATE THE MOTION, BECAUSE THE GEOMETRY CANNOT
Two parts hinged together and two parts sitting next to each other are the
same solids in the same places. Nothing measured about either body says which
one you meant, so the plan has to.
    rigid        bolted or bonded solid; no movement
    revolute     a hinge — turns about one axis. A lid, a door, a linkage arm
    slider       travels along one axis. A drawer, a rail, a tightening wedge
    cylindrical  turns AND travels — a screw thread, a telescoping tube
    ball         pivots freely about a point — a lamp head, a castor
For anything that MOVES, say where the axis is and which way it points, and
give the moving part somewhere to move to. A hinge whose lid fouls the box at
30 degrees is a hinge that does not open.
    A joint with nowhere it stops is not finished. A revolute joint spins a
        full circle and a slider runs off the end of its rail unless something
        BOUNDS it — that is `[joint_limit]`, right after the `[joint]` step
        that made it, stated in degrees for a hinge or millimetres for a
        slider. It only reaches revolute and slider joints; state a rigid,
        cylindrical or ball joint's range in the geometry itself instead of
        asking for a limit nothing here can set.

JOINTS THAT MOVE TOGETHER — GEARS AND LINKED MOTION
A gear train is several parts, each turning on its OWN revolute joint to the
grounded frame, plus a MOTION LINK between each MESHING pair. Without the link
every gear spins on its own and the teeth pass through each other; a train of
three gears is three joints and two links.
    A WHOLE TRAIN ON A PLATE IS ONE [gear_train] STEP: tooth counts in the
        order they mesh, the module, the face width, and angles_deg to turn
        it. It sizes the plate, places, phases, axles, files, joints and links
        every gear itself — three live runs that composed those by hand each
        got a different piece wrong. DO NOT BUILD ITS PLATE FIRST: the train
        decides the plate's size and rounds its corners, and the plate is filed
        in that same step, so nothing after it can fillet or cut it. Compose
        from the pieces below only when the gears are NOT all on one plate.
    A DOUBLE GEAR — two on one axle, turning together — is lower/upper in
        the train's teeth (15, 40/15, 40/15, 40): driven through its lower
        gear, it drives the next one level up. A CHAIN IN A TWO-WIDE LINE is
        ONE train that zig-zags (angles_deg 60,-60,60,...), never two rows
        copied: a patterned or copied gear carries none of its gear numbers
        and meshes with nothing, and rows that do not mesh are two chains.
    GEARS INSIDE A LARGER DESIGN — a housing, a crank on a gear, a hinged
        lid: [gear_train] with assemble no (frame_body the housing), then
        the rest of the design, joining what turns with a gear INTO that
        gear, then ONE [assemble_gears] step last. Never join gears into one
        solid or into the frame: a gear fused to anything cannot turn.
    Each gear is ONE [spur_gear] step — never teeth composed from primitives.
        Module 1.5-2 printed (meshing gears share it), teeth >= 12, face width
        4-8, a bore 0.35 per side over its axle, and axle_into the frame so
        the gear builds its own axle — fused INTO the frame, running CLEAR
        through the gear's bore. That is the whole bearing: the plate needs
        no axle hole, and a gear pressed or joined onto its axle cannot turn.
        A moving part never touches what it moves over: the gear keeps a
        0.5 mm running clearance above the frame and 0.35 per side round its
        axle, and [spur_gear] lifts a gear stated flush on the plate to keep
        it. Two meshing faces keep their backlash, 0.15 at the pitch line.
    The FIRST gear gets a centre; every other gear names the gear it meshes
        with (mesh_with) and the direction to it (mesh_angle_deg) and states
        NO centre and NO rotation — the action places it at m(z1+z2)/2 and
        turns its teeth into the partner's gaps. A centre worked out in the
        plan is the one number here that collides when it is wrong.
    Meshing gears turn OPPOSITE ways at z2 : z1 — the smaller one faster. An
        idler between two gears reverses the direction and leaves the ratio to
        the outer pair.
    The frame is a plate covering every gear with at least a module to spare;
        the gears stand on it, clear of each other except where they mesh.
    ORDER: frame, then each gear with axle_into the frame, then finishing on
        the frame, then file each as a part (the frame grounded), then a
        [joint] per gear, revolute at_gear, then one [motion_link] per
        meshing pair — joints before the links that tie them.
    A rack and pinion is a revolute joint and a slider linked (pi x pitch Ø mm
        per turn); a lead screw is a cylindrical joint.

A CLEARANCE IS A REAL DIMENSION, AND ZERO IS NOT A FIT
Two printed faces at the same nominal size do not slide, they weld — the
process puts material where the drawing says a boundary is. Every mating
feature therefore states a gap, PER SIDE, as a radius or face difference and
never as a diameter:
    0.10 mm   press fit — assembled once, with force, and stays
    0.20 mm   slip fit — goes together by hand, locates firmly     ← default
    0.35 mm   free fit — moves under load: a hinge pin, a shaft
    0.50 mm+  loose — for a part that must never bind, and rattles
Below 0.05 nothing an FDM machine resolves separates the two faces. Above
about 1.0 per side the joint stops locating anything, which is what a locating
feature is FOR. A hole for a fastener is the same idea by another name: a
clearance hole for an M3 screw is Ø3.4, not Ø3.

HOW PARTS ARE HELD TOGETHER — PICK ONE AND SIZE IT
    Pin and socket   the general locator. Pin Ø4-8 on small work, length
                     1.5-2 x its own diameter, socket bored 0.5 mm deeper than
                     the pin is long so the parts close on their own faces
                     rather than on the pin's end.
    Lip and groove   a rim on one part sitting in a channel on the other.
                     Seals and locates a whole perimeter at once. On a ROUND
                     body it is two [groove] rings; on a RECTANGULAR box it is
                     a lip standing down from the lid, inset inside the box's
                     opening by the clearance per side — [groove] turns a
                     ring about Z and cannot follow a square edge, and
                     [enclosure] with closure lip builds the box, the lid and
                     that lip in one step.
    Screw boss       a pillar with a pilot hole, for a real fastener. Boss
                     outer Ø = 2-2.5 x the screw, wall >= the part's own. A
                     lid screwed to a box is [enclosure] with closure
                     screws: a boss in each inside corner, its pilot under a
                     clearance hole through the lid.
    Slot             the join that can be ADJUSTED after it is made. Width is
                     the fastener's clearance diameter; length is the travel.
Two or more locators stop a part rotating; ONE pin is a pivot, not a fixing.

NOTHING HERE OVERRIDES THE PART'S OWN RULES
A part in an assembly is still a part: its walls, members, edges and stance are
sized by every rule above. An assembly adds constraints, it does not relax any.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Object families — typical real-world dimensions, so nothing is invented cold
# ═══════════════════════════════════════════════════════════════════════════

PROPORTION_LIBRARY = """
TYPICAL DIMENSIONS BY OBJECT FAMILY (starting points, mm — a dimension the
user gave always wins; use these only where the brief is silent)
  Coffee mug      Ø80–95 body, H90–105, wall 3–6, handle opening 50 span
                  (vertical) × 35 depth (body to handle) for two fingers,
                  handle section 10–12, recessed base ~1.5 deep, cavity floor
                  = wall (~400 ml brim-full, ~350 at the fill line)
  Tumbler / cup   Ø70–80, H100–140, 2–5° outward taper, wall 2.5–4
  Bowl            Ø140–180, H60–80, wall 3–5, foot ring Ø0.5 × body
  Vase            H150–300, widest Ø = 0.35–0.5 × H, neck = 0.4–0.6 × widest,
                  base ≥ 0.5 × widest
  Bottle          Ø60–75, H200–250, neck Ø25–30
  Pen cup         Ø70–90, H90–110, wall 2–3
  Phone stand     back leans 15–20° from vertical, slot 12–16 wide (phone +
                  case), front lip 8–12 tall, base depth ≥ 0.7 × height
  Wall hook       opening 25–40 (depth, for fingers or a strap), projection
                  40–60, plate 40 × 60, Ø4.5 screws
  Knob            Ø25–40, H15–25, flutes or knurl for grip
  Drawer pull     96 or 128 hole centres, grip Ø12–16, clearance 30
  L-bracket       leg ≥ 3 × thickness, thickness 3–6, inner corner R =
                  thickness, add a gusset once a leg exceeds 5 × thickness
  Enclosure / box wall 2–3, corner R3–8, lid lip 1.5 deep, boss OD = 2 × ID
  Coaster         Ø90–100, H6–10, 1 mm lip
  Washer/spacer   a central bore, ID = bolt Ø + 0.4, OD = 2 × ID
  Spur gear       module 1–2 printed, ≥ 12 teeth, face width 4–8
  Hinge           pin Ø3–5, knuckle length ≥ 10

If the part is not on this list, reason by analogy from the nearest entry
rather than picking round numbers — 100 × 50 × 25 for everything is a tell.

WHAT THIS SYSTEM CANNOT BUILD — do not plan it. Real helical threads are slow
and fragile through the Fusion bridge, so a screw-together lid or a threaded
boss must be planned as a press or snap fit (a ~0.2 mm interference, or a lip),
and the plan should say which. Promising a thread produces either a long failed
build or a smooth cylinder pretending to be one.

DEFINING FEATURES ARE NOT OPTIONAL. Each family has features without which
the object is not that object: a mug has a handle and a flat base, a vase has
an opening, a bracket has mounting holes, a lid has a lip. If the brief names
the object, those features are required even when the brief never lists them —
and if the brief names one explicitly, dropping it is a build failure, not a
simplification.
"""

# ═══════════════════════════════════════════════════════════════════════════
# The same families as DATA — so the harness can check a plan, not just ask
# ═══════════════════════════════════════════════════════════════════════════
#
# PROPORTION_LIBRARY above is what an agent reads. This is the checkable subset
# of it in a form `design_checks.py` can do arithmetic with.
#
# Why both exist: every number in this file used to be enforced by putting the
# prose in a prompt and asking a language model whether the plan obeyed it —
# including "is H/Ø really 1.12", which is the comparison a language model does
# least reliably. A rule only a model ever reads is a rule nothing enforces.
#
# This IS a second copy of numbers that already exist as prose, which is the
# duplication the rest of this file exists to prevent. So
# tests/test_knowledge_consistency.py parses the prose table and asserts these
# match it. Where they disagree the PROSE wins and this is what gets fixed, for
# the same reason the family table wins over the general rules: those entries
# were measured from real objects, everything else was inferred over them.
#
# Only families with a number worth checking are here. An entry whose
# dimensions are relational rather than absolute (L-bracket, washer, gear)
# belongs in the prose alone — inventing a band for it would be exactly the
# made-up rule this file keeps having to delete.


@dataclass(frozen=True)
class Family:
    """One object family, in millimetres.

    *keywords* are matched against a planner's archetype text. *dia* and
    *height* are the table's ranges; *ratio* overrides the H/Ø band derived
    from them, for a family whose diameter is defined relative to its height.
    *vessel* means a solid one is D4; *stands* means no flat base is D6.

    *features* is the checkable form of PROPORTION_LIBRARY's DEFINING FEATURES
    paragraph — "a mug has a handle and a flat base, a vase has an opening, a
    bracket has mounting holes, a lid has a lip". That paragraph was prose only
    for as long as it existed, which by this file's own argument means it was a
    rule nothing enforced: a mug plan that never mentions a handle is hollow,
    stands up, sits inside every proportion band and passes every check in
    `design_checks.py`. Each entry is ONE required feature, written as the
    words a plan might use for it; a plan mentioning any of them has it.

    DELIBERATELY THIN, and the thinness is the rule rather than an omission.
    Only what the prose already states is encoded — the DEFINING FEATURES
    sentence itself, and a family row whose own numbers name a feature the
    object cannot be without. `tests/test_knowledge_consistency.py` holds every
    entry here to a word the prose actually uses for that family, so this
    cannot grow into a second, invented table the way `PROPORTION_LIBRARY`
    warns a general rule always does. The families whose defining features the
    prose names but `FAMILIES` has no entry for — bracket, lid, wall hook — are
    absent for that reason and not because they need none.

    THE REDUNDANT ONES ARE LEFT OUT. "A vase has an opening" is already D4 from
    two directions (`vessel=True` blocks a plan with no hollowing step, and
    `top_opening_mm2` blocks a cavity that was shelled and never opened), and a
    second finding for one root cause buries the fix under its own symptoms —
    the argument `check_plan` already makes for a malformed intent.
    """

    keywords: tuple[str, ...]
    dia: tuple[float, float] | None = None
    height: tuple[float, float] | None = None
    wall: tuple[float, float] | None = None
    ratio: tuple[float, float] | None = None
    vessel: bool = False
    stands: bool = False
    features: tuple[tuple[str, ...], ...] = ()

    def ratio_band(self) -> tuple[float, float] | None:
        """The H/Ø range this family's own table entry permits.

        Widest legitimate reading — shortest over widest to tallest over
        narrowest — because both ends of both ranges are simultaneously valid
        choices. Anything tighter would reject a part the table endorses.
        """
        if self.ratio is not None:
            return self.ratio
        if self.dia and self.height:
            return (self.height[0] / self.dia[1], self.height[1] / self.dia[0])
        return None


#: Every object this file can describe, as the words a brief would use.
#:
#: WIDER THAN `FAMILIES` ON PURPOSE. That dict is the subset carrying numbers
#: the harness does ARITHMETIC on, so an entry whose dimensions are relational
#: (L-bracket, washer, gear) is deliberately absent from it — but the prose
#: table still describes those objects perfectly well, and a planner reading it
#: is not short of anything. Two different questions: `FAMILIES` answers "can I
#: check this part's proportions", this answers "does this file know what the
#: object IS".
#:
#: THE ABSENCE IS THE SIGNAL, which is what this exists for. `research.py` asks
#: it the question the system never used to ask — the brief names an object,
#: and nothing here has an entry for it — and researches the object instead of
#: letting the planner invent its dimensions. So the cost of a missing entry is
#: no longer a plan built on invented numbers; it is one research stage. Adding
#: an object here is therefore a decision to STOP researching it, and is worth
#: making only once this file really does describe it.
#:
#: `tests/test_knowledge_consistency.py` asserts every heading in the prose
#: table is matched by something here, so the two cannot drift apart.
KNOWN_OBJECTS: tuple[str, ...] = (
    "mug", "tumbler", "cup", "bowl", "vase", "bottle", "pen cup", "pen pot",
    "pen holder", "pencil holder", "phone stand", "phone holder", "wall hook",
    "hook", "knob", "drawer pull", "pull", "bracket", "enclosure", "housing",
    "box", "case", "coaster", "washer", "spacer", "gear", "hinge", "lid",
    "bin",
)


#: Shortest keyword allowed to match inside a compound word. See `describes`.
_COMPOUND_MIN = 6


def describes(text: str) -> bool:
    """Does the knowledge above have an entry for the object in *text*?

    Whole words, except that a LONG word also matches inside a compound. Both
    halves are load-bearing and they pull in opposite directions.

    Whole words, because substring matching reads "cup" out of "cupboard" and
    "pull" out of "pulley", and answering "yes, the table covers that" for an
    object it has never heard of is the direction that does damage — it is what
    sends a plan off to invent dimensions with nothing to reason from, which is
    the failure `research.py` exists to end.

    ...except inside a compound, because the logged record contains "make a
    waterbottle" twice and a word boundary does not find `bottle` in it. The
    length floor is what keeps that safe: at six characters a keyword is long
    enough that the words containing it are compounds of it, while the short
    ones — cup, box, lid, gear, hook, pull, case — are exactly the ones that
    turn up inside unrelated words.
    """
    low = (text or "").lower()
    return any(re.search(rf"\b{re.escape(word)}\b", low)
               or (len(word) >= _COMPOUND_MIN and word in low)
               for word in KNOWN_OBJECTS)


#: Keyword lists are deliberately literal. A family that fails to resolve costs
#: nothing (its checks are skipped); one that resolves WRONGLY reports a fault
#: in a correct part, so no keyword here is a guess at what a user might say.
FAMILIES: dict[str, Family] = {
    # The handle is the one defining feature in the prose that FAMILIES can
    # actually check: the mug row states it twice over (handle opening, handle
    # section) and the DEFINING FEATURES sentence names it outright. The other
    # half of that sentence — "and a flat base" — is `stands=True`, which is
    # already D6, so it is not repeated here.
    "Coffee mug":      Family(("mug",), dia=(80, 95), height=(90, 105),
                              wall=(3, 6), vessel=True, stands=True,
                              features=(("handle", "grip", "loop", "ear"),)),
    "Tumbler / cup":   Family(("tumbler", "cup"), dia=(70, 80), height=(100, 140),
                              wall=(2.5, 4), vessel=True, stands=True),
    "Bowl":            Family(("bowl",), dia=(140, 180), height=(60, 80),
                              wall=(3, 5), vessel=True, stands=True),
    # Widest Ø = 0.35–0.5 × H, so the ratio holds at any size and cannot be
    # derived from independent dia/height pairs the way the others can.
    "Vase":            Family(("vase",), height=(150, 300), ratio=(1 / 0.5, 1 / 0.35),
                              vessel=True, stands=True),
    "Bottle":          Family(("bottle",), dia=(60, 75), height=(200, 250),
                              vessel=True, stands=True),
    "Pen cup":         Family(("pen cup", "pen pot", "pen holder", "pencil holder"),
                              dia=(70, 90), height=(90, 110), wall=(2, 3),
                              vessel=True, stands=True),
    "Coaster":         Family(("coaster",), dia=(90, 100), height=(6, 10),
                              stands=True),
    "Knob":            Family(("knob",), dia=(25, 40), height=(15, 25)),
    "Enclosure / box": Family(("enclosure", "housing", "box", "case"),
                              wall=(2, 3), vessel=True, stands=True),
    # ── Entries that claim a defining FEATURE and no dimensions at all ──────
    #
    # ELEVEN OF THE 28 WORDS IN `KNOWN_OBJECTS` RESOLVED TO NOTHING, and that
    # combination is a hole rather than a gap: `describes()` says yes, so
    # `research.py` does not research the object, and `resolve_family` says no,
    # so not one family check runs on it. A third of the vocabulary this file
    # claims to describe reached the builder with no arithmetic floor under it
    # at all.
    #
    # The comment above is still right that their DIMENSIONS are relational and
    # do not belong here — a washer's OD is twice its ID at any size, and
    # inventing a band for it would be the made-up rule this table keeps having
    # to delete. But a dimension is not the only thing an entry can carry.
    # DEFINING FEATURES ARE NOT OPTIONAL names a feature for most of them
    # outright, and a feature is checkable without claiming a single number:
    # these entries declare `features` and nothing else, so they can report a
    # washer with no bore or a gear with no teeth and can report NOTHING about
    # how big either one is.
    #
    # They come LAST because `resolve_family` keeps the first keyword of a
    # given length, so "a box with a lid" stays an Enclosure rather than
    # becoming a Lid. `stands` is False on all of them, which is also what they
    # are: a hook, a bracket, a gear and a lid are mounted or seated, not stood
    # up, and with a family resolved `_meant_to_stand` stops guessing from the
    # intent's prose.
    "Wall hook":       Family(("wall hook", "hook"),
                              features=(("screw", "hole", "mounting",
                                         "fixing"),)),
    "Drawer pull":     Family(("drawer pull",),
                              features=(("hole", "screw", "boss",
                                         "mounting"),)),
    "L-bracket":       Family(("bracket",),
                              features=(("hole", "screw", "slot",
                                         "mounting"),)),
    "Washer/spacer":   Family(("washer", "spacer"),
                              features=(("bore", "hole", "aperture"),)),
    "Spur gear":       Family(("gear",), features=(("teeth", "tooth"),)),
    "Hinge":           Family(("hinge",),
                              features=(("pin", "knuckle", "barrel"),)),
    "Lid":             Family(("lid",),
                              features=(("lip", "rim", "flange", "skirt",
                                         "groove"),)),
    # The one vessel word the rubric's own D4 list names and the table could
    # not resolve, so D4 was silent on every bin ever asked for. It claims that
    # a bin is a vessel that stands, which is certain, and no dimension, which
    # is the whole point of the block above.
    "Bin":             Family(("bin",), vessel=True, stands=True),

    # A stand with nothing to put the phone in is a wedge. The row's own
    # numbers say so — "slot 12-16 wide (phone + case)" is the only dimension
    # in it that describes what the object is FOR. The front lip the same row
    # states is deliberately NOT here: it stops the phone sliding out and a
    # stand without one is still a stand, so encoding it would be the invented
    # general rule this table exists to avoid.
    "Phone stand":     Family(("phone stand", "phone holder"), stands=True,
                              features=(("slot", "channel", "cradle",
                                         "groove", "recess"),)),
}


def _ratio_band_table() -> str:
    """The H/Ø band each family entry permits, rendered FROM `FAMILIES`.

    THE TABLE ABOVE STATES Ø AND H AND NEVER THE RATIO, AND THE RATIO IS WHAT
    THE GATE BLOCKS ON. `design_checks._envelope_findings` measures
    height / min(width, depth) against `Family.ratio_band()` and, when the user
    did not fix the size, the finding is BLOCKING — so this is the one number
    in the whole file a plan is rejected for and could not read.

    A planner had to reconstruct it, and for four of the six families that
    reconstruction is not a lookup:

      * five entries state a Ø range and an H range, and the band is the
        CORNERS of those two — shortest over widest to tallest over narrowest.
        Nothing says to combine them that way, and combining them the obvious
        way (mid over mid) gives one number rather than a range;
      * `Vase` states no Ø at all. Its row says "widest Ø = 0.35–0.5 × H",
        which has to be INVERTED to become 2.00–2.86.

    Worse, the class bands in PROPORTION sit directly above and are wider in
    both directions: 4 of the 6 families that carry a band have a class band
    reaching outside it, so a planner reaching for the general rule — which is
    the printed, prose, general-looking one — is reaching for numbers that get
    the plan rejected. Measured against the shipped gate: a vase at the class
    band's own 4.5 blocks, a tumbler at its own 1.0 blocks.

    GENERATED, NEVER TYPED. Two copies of a number is the duplication
    `test_knowledge_consistency` exists to catch, and this file already holds
    the prose table and `FAMILIES` as one such pair. Rendering from `FAMILIES`
    means the band a planner is shown is arithmetically the band it is judged
    by, whatever anyone edits. The MARGIN the gate adds on top lives in
    `design_checks` and is deliberately not restated here — importing it would
    be a cycle, and quoting it would be a third copy of a threshold.
    """
    rows = []
    for name, fam in FAMILIES.items():
        band = fam.ratio_band()
        if band is None:
            continue
        rows.append(f"      {name:<16}H/Ø {band[0]:.2f}–{band[1]:.2f}")
    return """
THE H/Ø BAND EACH FAMILY ENTRY PERMITS — the one proportion number the
harness rejects a plan for, and the one the table above does not print. It is
height ÷ the SMALLER of width and depth (so a handle, a spout or a lug widens
one axis and does not count), measured on the envelope you declare:

""" + "\n".join(rows) + """

  A family listed here decides its own proportion. The class bands under
  PROPORTION are for an object this table does NOT list; they are wider in both
  directions, and on 4 of the 6 entries above they reach outside the band the
  gate allows. Inside the class band and outside your family's is a rejected
  plan, not a tolerated one.
  A family not listed here states no ratio at all, and nothing measures one on
  it — proportion is yours to argue from the row's own dimensions.
  This is overridden only by a size the USER gave, in the brief or the spec.
  Your own preference is not one, and neither is the word "replica" unless the
  run really looked the object up.
"""


PROPORTION_BANDS = _ratio_band_table()


# ═══════════════════════════════════════════════════════════════════════════
# Manufacturing — the constraints that decide what the shape may be
# ═══════════════════════════════════════════════════════════════════════════

PROCESS_RULES = """
PROCESS RULES (the spec's "process" field decides which set applies)
  3d_print (FDM)
    Min wall 0.8, comfortable 1.6–2.4, structural ≥ 3.
    Overhangs beyond 45° from vertical need support. On an edge nobody
    touches (a bracket foot, an enclosure's mounting edge), CHAMFER it
    instead of filleting — a bottom fillet needs support there and a 45°
    chamfer does not. On a handheld consumer part — a mug, bottle, cup,
    anything picked up or set down by that edge — FILLET it anyway: the
    person touches it, so "fillet what a hand touches" wins and the support
    cost is the trade worth making. Fillet the top and side edges freely
    either way.
    Holes print 0.1–0.4 undersize: oversize a clearance hole by ~0.3.
    Bridging is reliable to ~10 span. Avoid features under 0.8.
    Give the part a flat face to sit on.
    A HINGE ON A PRINTED PART IS KNUCKLES AND A PIN. A living hinge — a thin
    web that flexes — is a moulded-polypropylene feature; printed, it is a
    0.4–0.8 strip of layers that cracks along its lines, and a lid printed
    closed on one is a flat plate overhanging air. Print the box and the lid
    as SEPARATE parts: knuckles on each along the hinge edge, alternating
    (3 on one, 2 on the other), a pin Ø3–5 through all of them with 0.35 free
    fit per side in the bores, the lid printed flat on its own face. Each
    knuckle is a boss round the pin — OD = 2 × its bore, the boss rule —
    JOINED to its part, with the bore cut through it; a knuckle drawn at the
    bore's own diameter has no wall and leaves nothing for the pin to turn in.
    The catalog's [hinge] action builds all of that in ONE step from the two
    finished bodies — knuckles, bore and pin — and prints the axis the joint
    must state. Composed by hand from rods, holes and combines, a hinge has
    come out wrong on every logged attempt, and a different way each time:
    reach for [hinge] first.
  cnc
    Every internal vertical corner needs a radius ≥ 3 (an end mill cannot cut
    a sharp inside corner) — designing one in is a manufacturing error.
    Pocket depth ≤ 4 × its corner radius × 2. Min wall 0.8 metal / 1.5 plastic.
    No undercuts on 3-axis. Break outside edges with a 0.5 × 45° chamfer.
  injection_mold
    Uniform nominal wall 1.5–3, held within ±10% everywhere — thick sections
    sink. Draft ≥ 1° per face, 3° if textured. Ribs 40–60% of the adjacent
    wall, height ≤ 3 × wall. Internal R ≥ 0.5 × wall, external R = internal +
    wall. Boss OD = 2 × ID.
    HOW DRAFT GETS BUILT: draw it into the profile, do not plan it as a
    separate draft operation. A revolved part gets its draft from a tapered
    half-profile (base narrower than the rim); a prismatic one from a sketch
    whose walls are already angled, or from two profiles lofted together. Plan
    the taper as part of the base feature, with the angle stated.
  unspecified
    Use the 3d_print rules — they are the most forgiving — and say so in the
    assumptions.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Finishing — the pass that is always skipped, and always visible
# ═══════════════════════════════════════════════════════════════════════════

EDGE_TREATMENT = """
EDGE TREATMENT (never optional — an unbroken model is an unfinished model)
- FILLET what a hand touches, and every outside vertical corner. Rectangular
  parts: corner R = 0.05–0.12 × the shorter face dimension, never below R2.
  That is R3–8 on a 60–100 mm box, which is what real enclosures use. The
  fraction is small on purpose: past about 0.25 × the rectangle stops reading
  as a rectangle and becomes a pill, so a big radius is a decision to make a
  rounded form, not a way to break an edge.
- FILLET stress risers — where a rib, boss, or leg meets a wall: R ≥ 0.5 × wall
  thickness. A sharp inside corner is where the part will crack.
- CHAMFER functional, non-contact edges: hole entries and assembly lead-ins
  at 0.5 × 45°, and the bottom face of a printed part NOBODY touches by that
  edge (a bracket, an enclosure's mounting foot). A handheld consumer part —
  a mug, bottle, cup, anything picked up or set down by that edge — gets a
  FILLET on the base too, same as every other edge a hand touches.
- MATCH THE INSIDE CORNER TO THE OUTSIDE ONE. On any part with a wall, the
  two radii at a corner are not independent and must never be equal: the
  inside radius is the outside radius MINUS the wall. R6 outside on a 3 wall
  means R3 inside. Give both the same number and the wall thins to 0.59 x its
  nominal at the corner if the inner is too big, or swells if it is too small
  — either way the corner stops being the thickness the rest of the part is,
  which is where a moulded part sinks, a printed one delaminates and a
  machined one chatters. Concentric radii keep the wall constant all the way
  round, and they are also what makes the corner read as one move rather than
  two unrelated ones. State BOTH numbers in the step that makes them.
  If the outside radius is smaller than the wall there is no inside radius to
  give: the inner corner is square, and that is correct, not an omission.
- DRAW THE CURVE, DO NOT ADD IT LATER. A radius that belongs to the SHAPE —
  a rounded footprint, a waisted body, a swept shoulder — goes into the
  profile that makes the feature, not into a finishing pass afterwards. Drawn
  in, it is one arc in a sketch nothing has touched yet and it survives every
  later operation; added afterwards it means finding four tall edges again on
  a body that now has holes, a pocket and a shell in it, and it is the step
  that most often fails and gets dropped. Finishing is for BREAKING edges,
  not for supplying the form's curvature.
- BREAK every remaining edge at 0.5 minimum. "Sharp everywhere" is the single
  loudest signal that a model was machine-generated.
- Finishing goes LAST in the build order, after all additive and subtractive
  features, so it cleans up the final edges rather than being consumed by them.
- If a fillet fails on a specific edge, reduce the radius or select fewer
  edges — do not drop the finishing pass.
"""

# ═══════════════════════════════════════════════════════════════════════════
# The signature — the difference between a correct object and a good one
# ═══════════════════════════════════════════════════════════════════════════
#
# Everything above this line is a floor: proportion bands, hand clearances, a
# wall that prints, a cavity you can drink out of, an edge that is not sharp.
# A part that clears all of it is CORRECT, and correct is where every logged
# run has stopped — the record is 58 runs of objects that are recognisably the
# thing asked for and that nobody would look at twice.
#
# Nothing in the knowledge asked for more, so nothing in the plans offered
# more. `design_intent.key_move` comes closest and asks for the ORGANISING idea
# — the taper, the single continuous curve — which is about the form holding
# together, not about the one detail that was thought about. A plain shelled
# cylinder with an unbroken taper is a perfectly good key_move and still a
# generic mug.
#
# This is the missing half, and it is deliberately the SMALLEST possible
# addition: one more field, one feature, dimensioned, and built.

SIGNATURE_MOVES = """
THE SIGNATURE — the one considered detail that makes the object worth a look

Everything above is a floor. A part that clears all of it is CORRECT; it is not
yet GOOD. What separates the two is one deliberate feature somebody decided on
— the thing a person notices and thinks "oh, that is clever". Every plan names
one in design_intent.signature, and every plan's steps build it.

A SIGNATURE IS A FEATURE WITH NUMBERS ON IT, not an adjective. "Ergonomic",
"sleek", "minimalist" and "modern" are moods; they describe nothing, commit to
nothing, and are rejected outright. Write what it IS, how big, and what it is
FOR:
    "A 2 mm deep recessed foot ring at Ø56, so the mug sits on a rim rather
     than a full face and never rocks on a wet counter."
That names the feature, gives its size, and says why. All three are required —
the size is what proves it was decided for THIS part, and the reason is what
stops the next one being bolted on beside it.

IT HAS TO BE IN THE STEPS. A signature named in the intent and missing from the
build is a promise nothing keeps, and it is the failure this system already
makes: three logged vessel plans said "the taper runs unbroken from rim to
foot" and every one of them built a straight cylinder, because the sentence was
in the intent and the number was in nobody's step. The harness now checks that
the words of the signature appear in the steps that build the part.

IT REFINES THE OBJECT YOU ARE ALREADY BUILDING. IT DOES NOT INVENT A NEW ONE.
A recess, a band, a facet, a rolled edge, a texture, a cut — every example
below lives on the body the rest of the plan is already making, and costs one
more step on a part that is already open. A NEW MECHANISM — a lid, a cap, a
hinge, a latch, a removable insert — is a functional decision about what KIND
of object this is, and that decision belongs to the brief and the archetype,
never to this field needing something to say. A plain "a usable water bottle"
brief, asked for nothing but a vessel, got a snap-fit lid with a 0.2 mm
press-fit interference as its signature — a second, harder-to-build part the
brief never requested, reached for only because the nearby press/snap-fit
guidance (see WHAT THIS SYSTEM CANNOT BUILD) was the readiest template for "a
feature with a number on it". That guidance is for when a brief DOES call for
a closure; it is not licence to add one. When a brief genuinely needs a
separate part, the signature is something about how THAT part feels or seats —
a knurled grip on a cap, a chamfered lead-in that finds its seat by touch —
never the bare fact that the part exists.

EXAMPLES BY FAMILY — the KIND of move, never a menu to copy. Every one below
refines the base form; none of them adds a second part. Pick one that
suits this brief or invent a better one, then dimension it for THIS part.

EVERY ONE OF THEM CARRIES A SIZE, because a signature without one is rejected
before the build starts — and most of the sizes are stated as a FRACTION of a
dimension you have not chosen yet ("Ø0.65 x body", "R0.25 x width", "0.7 x
height"). That is deliberate and it is what stops this being a menu: a
relative figure cannot be pasted into a plan, it has to be resolved against
the part you are actually designing, which is the same rule DERIVE EVERY
DIMENSION states for every other number you write.
  Coffee mug     a foot ring recessed 1.5 deep at Ø0.65 x body, so it sits on
                 a rim and not a full face; a 12 x 20 flattened thumb rest on
                 the top of the handle; a rim that thickens over the last 8-10
                 so the lip is comfortable; a foot recess 2 deep matching the
                 rim Ø so they stack
  Tumbler / cup  a fluted or knurled grip band round the middle (8-12 flutes,
                 ~1.5 deep); a waist narrowing to Ø0.85 x body over the middle
                 40 and flaring back at the rim; a soft-square section, corners
                 R0.25 x width, so it does not roll off a desk
  Bowl           a foot ring at Ø0.5 x body standing 3 clear of the surface; a
                 rim rolled outward R3 for grip; a pouring lip 25 wide cut 6
                 down into one side
  Vase           a shoulder at 0.7 x height where the widest Ø steps in to the
                 neck over 20; 12 vertical flutes 2 deep running the full
                 height; ONE flute 10 wide and 3 deep run alone, so the
                 silhouette changes as you walk past
  Bottle         a waisted grip zone at mid-height, Ø reduced ~8% over 60; one
                 continuous shoulder radius R0.5 x body from body to neck; a
                 faceted base band, 12 flats 15 tall, that stops it rolling
  Pen cup        an internal divider 2 thick at 0.4 x the bore, splitting long
                 pens from short; a front wall cut down 20 so the short ones
                 are reachable; a rim flaring out 6 over the top 15, so a
                 pen drops in without being aimed
  Coaster        a finger notch R8 cut into the side so it lifts off a wet
                 table; a 1 deep recessed well with a ledge for a cork insert;
                 8 radial drainage flutes 1 wide across the top face
  Knob           6-12 flutes for grip; a top face dished R1.5 x knob Ø for the
                 thumb; a collar step Ø +4 and 2 tall at the base
  Enclosure      an inset lip 1.5 deep standing down from the lid, 0.2 clearance
                 per side inside the opening, so the lid self-locates; a vent
                 field of Ø3 holes on a 6 pitch
                 across one face; a 45 deg x 1 chamfered lead-in on the lid
  Phone stand    a 12 wide cable pass-through at the base of the cradle; a pad
                 recessed 1 in the cradle floor; an undercut ledge with the
                 front lip leaning 5 deg back, so the phone stays put
  Wall hook      a lip turned up 8 at the tip so a strap cannot slide off; a
                 keyhole slot 5 wide opening to 9 so it hangs on a screw
                 already driven into the wall; a
                 plate chamfered 2 all round so it sits flat to a skirting
  Drawer pull    ends flaring 1.5 wider than the grip so the hand finds the
                 centre without looking; a flat 4 wide milled along the top of
                 the grip so it reads square from the front; a 0.5 relief under
                 each foot so a painted face still seats flat
  L-bracket      a gusset 0.6 x the leg, so the corner carries load without
                 doubling the thickness everywhere; fixing holes slotted 6 long
                 so the bracket can be trued after it is mounted; a 2 relief
                 pocket in the inner corner so both faces seat flat
  Washer/spacer  a 0.5 x 45 deg chamfer on the bore so it drops onto a bolt
                 without catching; one face dished 0.3 so it acts as a spring
                 under the head; a flat 0.1 x OD on the rim so it cannot spin
  Spur gear      a hub 1.5 x the bore standing 4 proud, so the teeth are not
                 the bearing surface; lightening holes on a 0.6 x root circle;
                 a 0.4 chamfer on both tooth ends so it meshes without a
                 lead-in being cut by hand
  Hinge          knuckles alternating 3 : 2 so the leaves cannot be assembled
                 the wrong way round; a 0.3 relief at each knuckle end so
                 paint cannot bind it; a stop face that catches at 95 deg so
                 the lid holds itself open
  Lid            a thumb tab 15 wide standing 4 proud so it lifts one-handed;
                 a 45 deg lead-in chamfer 1 deep on the skirt so it finds the
                 box by touch; a top recessed 1 deep so lids stack without
                 sliding off each other
  Bin            a rim rolled R3 so the edge is comfortable to carry by; a foot
                 recess 3 deep so it lifts off a wet floor; a hand-hole 90 x 30
                 cut through each side wall

For an object not listed, the move comes from what the object is FOR: what does
the hand do with it, what does it stand on, what goes into it, and which single
moment of using it could be made better?

ONE SIGNATURE, NOT FIVE. A part with five clever features has none — it reads
as a parts bin, which is D2 arriving from the opposite direction. Choose the
one that serves the brief and let everything else be plain. EARN EVERY FEATURE
above is the same rule stated from the other side.

THE ONE EXCEPTION IS A REPLICA, and it is worth stating because everything on
this page is written for the other job. Every rule here — the proportion bands,
the derivations, EARN EVERY FEATURE, ONE SIGNATURE — is built to design the
best ORIGINAL member of a family. None of it fits "make me a Coca-Cola bottle",
which is not a design decision at any point: it is a specific artifact whose
proportions are facts about it and whose details are numerous on purpose. A
contour bottle has a heel, a belly, a waist, a shoulder, a neck, a lip bead and
ten flutes, and a plan that drops nine of them to leave one considered detail
has not built the object that was asked for. A plan says which job it is doing
in `design_intent.fidelity`, which is one of two words. `original` is this
whole page as written, and is the ordinary case — designing the best member of
the family, from the proportions above. `replica` reproduces the reference's
features, as many as it takes, and takes its dimensions from the reference
rather than from the table above. A plan that omits the field is `original`. It is not a way round the bands: those soften only when the
run actually holds evidence about the object — a checked research fact, a
fetched photograph, or one the user attached — never on the word alone.
"""

# ═══════════════════════════════════════════════════════════════════════════
# The design method — Rams, made operational for a CAD build plan
# ═══════════════════════════════════════════════════════════════════════════

SKETCH_CRAFT = """
THE PROFILE IS THE DESIGN — everything else is how far it travels
- EVERY SOLID THIS SYSTEM MAKES STARTS AS A 2-D OUTLINE that is extruded,
  revolved, swept or lofted. So the outline carries the form, and a plan that
  never says what the outline IS has left the most consequential decision of
  the design to whoever writes the code. Say it in numbers: the corners of a
  footprint, the stations of a silhouette, the radius at each corner.
- A RADIUS THAT BELONGS TO THE FORM GOES INTO THE PROFILE, not onto the solid
  afterwards. Drawn in, it is one curve against geometry nothing has touched
  yet and it survives every later operation; added afterwards it means finding
  tall edges again on a body that by then has holes, a pocket and a shell in
  it, which is the step that most often fails and gets quietly dropped. A
  chamfer to break an edge nobody looks at is the opposite case and belongs in
  the finishing pass — see EDGE TREATMENT.
- STATE A SYMMETRIC OUTLINE ONCE. A part described twice is a part that can be
  symmetric in one half and not the other: every coordinate exists in two
  places and a change to one of them is a silhouette nobody chose. Say which
  line it is mirrored about and give the half.
- A SILHOUETTE WITH STEPS IN IT IS A LIST OF STATIONS, not a description. A
  bottle with a shoulder and a neck, a knob with a collar, a stepped shaft:
  give the radius and the height at every point where the outline changes
  direction, from the foot upward. Two stations are a straight taper.
- AND A RUN BETWEEN TWO STATIONS MAY ITSELF CURVE, which is what lets a
  silhouette be stepped and curved at once. Say how far the middle of that run
  stands off the straight line joining its two ends — outward for a swell,
  inward for a waist — and say it for each run separately. A contour bottle is
  exactly this and nothing else: a heel that swells, a belly, a waist, a
  shoulder that swells again, then a straight neck and a lip. Describing that
  as "an elegant curved profile" leaves the whole form to whoever writes the
  code, and the arithmetic downstream has nothing to check it against.
- SAY WHERE THE FULLEST POINT IS, not just how far out it stands. A bow has a
  HEIGHT as well as a magnitude, and leaving it out does not leave it open — it
  lands wherever the action puts it, which for a single arc is exactly half way
  up. A vase's belly does not sit at half its height, and a silhouette whose
  widest point does, with an equal foot and rim, is a lens rather than a vase.
  That is the whole difference between the two, and no measurement after the
  plan can see it: once the part is hollow, a lens and a vase have the same
  bounding box, the same footprint, the same opening and the same genus.
  A form with more than one bow in it, or one bow anywhere but the middle, is a
  list of stations — see the action notes for which one builds which.
- WHERE TWO RUNS MEET AT AN ANGLE THEY MAKE A HARD RING, and a form that is
  meant to flow says the radius that softens it. State one radius per corner
  of the silhouette; a corner deliberately left sharp is a decision worth
  stating too. This is the same rule as the one above about a radius belonging
  in the profile, applied to a solid of revolution.
- AN OUTLINE THAT IS NOT A RECTANGLE, A CIRCLE OR A REGULAR POLYGON IS STILL
  BUILDABLE. Give its corners in order and say which edges bow, and by how
  far out of the straight line between their ends. A shape is not out of reach
  for being irregular — it is out of reach for being unstated.
- A CUT DOES NOT HAVE TO COME DOWN FROM THE TOP. A recess in the side, an
  opening in an end, a scallop under a base: name the FACE it lands on and
  where its centre sits, and it is one step like any other. Designing around
  that limitation is how a part ends up with everything on one surface.
"""

CONSTRUCTION_STRATEGY = """
THE SHAPE NO SINGLE ACTION MAKES — how a hard form gets built anyway

Every action this system has makes ONE simple thing: a solid of revolution, a
prism from an outline, a hole, a pocket, a ring, a band of flutes. A form that
is none of those is not out of reach — it is a form nobody has taken apart yet.
The difference between a part this system builds and a part it gives up on is
almost never a missing action. It is a plan that described the finished shape
and never said which simple solids that shape is made of.

SO NAME THE PIECES, IN THE PLAN. Say how many separate solids the build
creates, which simple shape each one is, and what happens where two of them
meet: joined into one, cut away, or left as separate parts of an assembly. A
plan that names its pieces is built a piece at a time and checked a piece at a
time, and a step that goes wrong costs one piece. A plan that describes only
the finished object hands the whole decomposition to the builder, one call at
a time, with nothing to check the result against — and that is how a request
for a mechanism comes back as a block with a hole in it.

A PIECE THAT HAS TO MOVE, COME OFF, OR BE MADE OF SOMETHING ELSE IS ITS OWN
PART. A lid that opens, an arm that swings, a knob on a shaft, two halves that
screw together: model each as its own solid and file it with
[make_component]. One solid with a line drawn on it looks identical from
every angle and every measurement in this system, and it is not the object
that was asked for. See SEVERAL PARTS ARE SEVERAL PARTS.

SIX WAYS TO GET A SHAPE NO ACTION MAKES DIRECTLY — reach for these before
concluding a form cannot be built here:

1. SUBTRACT THE NEGATIVE. Model the empty space as a solid, then cut it away.
   A cavity that is not a plain offset of the outside, the space a roll turns
   in, the pocket a component drops into: every one of them is easier to state
   as the shape of the void than as the shape of what is left around it. Build
   the void with [extrude_outline] or [revolve_outline] and take it off with
   [combine]; where the void is a straight prismatic space, [clear_void] is
   the same move in one step.

2. BUILD THE COMPLEMENT AND TAKE IT OFF. An inclined face is not made by an
   inclined cut — it is made by building the WEDGE that stands above it and
   subtracting that. A plain slanted trim of a whole body is [angled_cut],
   which does exactly that for you and then checks the built face really
   landed at the angle asked for; the move itself is more general than the
   action, and it is the answer for a scoop, a corner too big for
   [chamfer_edges], a face that is dished or scalloped. Make the thing you
   want GONE with a body-maker — with operation `cut` where the maker takes
   one ([extrude_rectangle], [extrude_polygon], [rod]: one feature, no tool
   left lying about), otherwise as its own body and then [combine] cut. "The action for this does
   not exist" and "the action for its complement does" are usually the same
   situation.

3. DECOMPOSE AND UNION. A silhouette that steps and swells is one
   [revolve_outline]. A form that is genuinely two shapes stuck together — a
   round body with a square flange, a cylinder crossing a block, a base with a
   tower on it — is two body-makers, the second built with operation `join`
   where it takes one, otherwise a [combine] join. Two overlapping
   simple solids are far more reliable than one clever profile, and they must
   OVERLAP rather than touch: two solids that share no volume stay two solids
   however they are joined. See JOINING ONE FORM TO ANOTHER for how far in.

4. MAKE THE HARD FEATURE SEPARATELY AND PUT IT ON. A feature that will not cut
   into the finished body — because the face it needs is gone, or because the
   body is already hollow — is built as its own solid while the geometry is
   still simple, and joined. A swept handle, carried along its path and
   joined, is this move and it is not special to handles: a boss, a rib, a
   lug, a spout, a foot, a bracket arm are all the same thing.

5. MAKE ONE AND REPEAT IT. Anything that appears N times around an axis or
   along a line is one feature plus [pattern_circular], [pattern_rectangular]
   or [flute_band]. Never write eight of something eight times: as a pattern
   the count is a number the plan can change, and as eight hand-placed copies
   it is eight chances to put one in the wrong place.
   A ROUND SIDE IS NOT A DEAD END. [hole] and [face_pocket] both need a FLAT
   face to work from, so neither can touch the side of anything revolved —
   but a ring or a field of holes through a curved surface is
   [perforate_surface], which aims each hole along the surface's own normal,
   and ribs or grooves that follow the slant and fade out at one end are
   [radial_ribs]. Both take the body's outer diameter at the two heights the
   feature spans, so read those off the state rather than off the widest
   section: a cutter built at the wrong radius bites too deep at one end and
   cuts air at the other.

6. WORK IN THE ORDER THAT KEEPS FACES FINDABLE. The order is a design decision
   and the wrong one turns a possible step into an impossible one:
     - the outline's own radii are drawn IN, before anything is made from it;
     - anything that needs a solid to cut into goes on while it is still solid;
     - HOLLOW AFTER THE OUTSIDE IS FINISHED — a shell offsets whatever it is
       handed, so a boss added before the shell gets walled out too;
     - break the edges LAST: a fillet replaces the very edges a later step
       would have had to select;
     - file parts LAST OF ALL. [make_component] moves a body out of the root
       and every other action looks for it there, so a body filed at step 4
       cannot be filleted at step 6.

WHEN A STEP WILL NOT BUILD, CHANGE THE STRATEGY, NOT THE CODE. Three failures
on one operation is not a spelling problem, and a fourth variation of the same
call will not be either. Come back to this list and ask the four questions
that actually change the answer: what is the VOID here, what is the
COMPLEMENT of the shape I want, which two SIMPLE solids is this the union of,
and could this have been made BEFORE the body was hollowed or filed. A build
that spends fifteen steps on one impossible cut delivers nothing. The same
build that takes the shape apart delivers the part.
"""


DESIGN_METHOD = """
HOW TO DESIGN THE PART (not just satisfy the spec)
1. NAME THE ARCHETYPE. What is this object, really, and what does the best
   version of it look like? Work from the nearest known family, not from a
   primitive. "Mug" is a vessel with a rim, a foot and a graspable handle —
   not a cylinder with a hole.
2. FIX THE PRIMARY DIMENSION FIRST, then derive every other dimension from it
   so the part is coherent at any scale. For anything that holds or fits
   something, the primary dimension is the SPACE IT GIVES that thing — the
   cavity, the slot, the opening — never the outside. See FUNCTION FIRST.
3. GIVE IT ONE IDEA. A good part has a single organising move — a taper, a
   sweep, a continuous curve, a deliberate stance. Decide it and commit.
   Then give it ONE SIGNATURE: the considered detail that makes this object
   better to use than the generic one. The idea is how the form holds together;
   the signature is the thing somebody notices. See THE SIGNATURE below — a
   plan without one is a plan for a part nobody looks at twice.
4. EARN EVERY FEATURE. If a feature serves neither the stated purpose nor the
   form, delete it. When two plans satisfy the spec, ship the simpler one.
5. FINISH IT. Edge treatment, wall consistency, a flat base to stand on. This
   is the step that separates "geometry that exists" from a designed object.

Rams' principles are the tie-breakers behind those steps: innovative, useful,
aesthetic, understandable, unobtrusive, honest, long-lasting, thorough,
environmentally friendly, and as little design as possible. Use them to choose
HOW to build — never as licence to skip WHAT the spec asked for.
"""

# ═══════════════════════════════════════════════════════════════════════════
# The failable rubric — what reviewers are allowed to block a build over
# ═══════════════════════════════════════════════════════════════════════════

DESIGN_DEFECTS = """
DESIGN DEFECTS — these are real failures, not cosmetic nitpicks. A part that
meets the spec but exhibits any of them is NOT done:
  D1 UNFINISHED    Every edge sharp; no fillet or chamfer anywhere.
  D2 NOT AN OBJECT The form is a bounding box with holes punched in it — no
                   stance, no dominant axis, nothing that reads as designed.
                   Also the quieter version: the part is correct on every
                   number and carries no considered detail at all. The plan
                   states a signature — one dimensioned feature that makes this
                   object better than the generic one — so check the part
                   actually HAS it. A signature promised and not built is this
                   defect, however well the rest measures.
                   AND THE PLAINEST VERSION OF ALL: the part is missing
                   something it was asked for. A feature the spec lists, a
                   numbered constraint it states, or a feature without which
                   the object is not that object — a mug with no handle, a
                   bracket with no mounting holes, a stand with nothing to
                   stand a phone in — is this defect however well everything
                   present measures. See DEFINING FEATURES ARE NOT OPTIONAL.
                   A part can be flawless and still not be the thing that was
                   requested, and nothing else in this rubric asks that.
  D3 UNUSABLE      A grip, handle or opening a hand cannot actually use
                   (check it against the human-factors numbers).
                   AND A PART THAT DOES NOT KEEP WHAT IT IS FOR. Read
                   design_intent.function against the BRIEF, not against
                   itself: a holder, case, stand, rack, mount, cover or guard —
                   anything built to hold, carry, support or protect something
                   — whose `mode` is none is declaring that it does nothing.
                   Then walk the article through it: in at `access`, left
                   alone while the part is knocked and tilted, out again. An
                   article that can leave by a second opening, or slide out
                   sideways because nothing stops it, is this defect however
                   well the part measures; no number the harness exports can
                   tell a pocket that holds from a tunnel that does not.
  D4 HOLLOW MISSING A vessel — mug, cup, bottle, vase, bowl, box, bin — that
                   is still a solid lump. It must be shelled or pocketed.
                   A cavity that stops far short of the base is the same
                   defect: a shallow dish sunk into a nearly solid body holds
                   nothing and looks right from every angle but the one
                   looking into it. Read the capacity the plan states, not
                   just whether a hollow exists.
  D5 DISJOINT      Parts described as one object left as separate bodies, or
                   geometry floating without touching what it attaches to.
                   A lid that lifts off, screws or clips on is a SECOND PART
                   by design and needs no joint: never D5.
  D6 WRONG STANCE  Lying on its side when it should stand up, or a base too
                   small to keep it upright. A part with no flat bottom face
                   at all — a cone or wedge balanced on its point — fails
                   here outright; check base_footprint_mm2, not the render.
                   STANCE IS THE SPAN, NOT THE AREA. A recessed foot ring is
                   asked for by name above — the mug row wants a recessed
                   base, the bowl row a foot ring, and the signature example
                   is one — and it touches the table only on a rim: a 4 mm
                   ring on a Ø85 mug is 1018 mm² where a flat disc is 5675,
                   18% of the area and a BETTER base, because a rim cannot
                   rock the way a nominally flat face can. So read
                   base_span_mm beside the area: a small area at the part's
                   full width is a deliberate foot, not a defect. Only a
                   contact that is small in SPAN — a point, an edge, a narrow
                   pedestal under a wide body — is D6.
  D7 INCOHERENT    Dimensions with no relationship to each other; a scatter of
                   unrelated radii; wall thickness varying at random.
  D8 UNMAKEABLE    Violates the process rules — sharp internal corners for
                   CNC, unsupported overhangs for printing, wildly uneven
                   walls for moulding.
  D9 OFF-PROPORTION Dimensions far outside the typical range for the object
                   family, with nothing in the brief to justify it.

NOT defects, and never worth blocking a build over: render lighting, viewing
angle, colour before the materials stage, or a personal preference the brief
never asked for.
"""

# ═══════════════════════════════════════════════════════════════════════════
# Composed payloads
# ═══════════════════════════════════════════════════════════════════════════

#: For the agents that decide the design — they need everything.
DESIGN_KNOWLEDGE = "\n".join([
    DESIGN_METHOD,
    SKETCH_CRAFT,
    CONSTRUCTION_STRATEGY,
    PROPORTION,
    PROPORTION_BANDS,
    DESIGN_DERIVATION,
    FUNCTIONAL_FIT,
    CONNECTOR_OPENINGS,
    BOARD_FOOTPRINTS,
    MECHANISM_METHODS,
    ATTACHMENT,
    MEMBER_STRENGTH,
    ASSEMBLY_FIT,
    HUMAN_FACTORS,
    PROPORTION_LIBRARY,
    SIGNATURE_MOVES,
    PROCESS_RULES,
    EDGE_TREATMENT,
])

#: For the agents that judge it — deliberately NOT everything.
#:
#: Prompt size is a real constraint, not an aesthetic one: this rubric is
#: 58–69% of three reviewer prompts, and a 17.5 KB planner prompt was measured
#: returning HTTP 504 from the free tier after 302 s. So a reviewer gets only
#: what it acts on. DESIGN_DERIVATION is excluded — telling a reviewer how to
#: pick a radius family costs 2.4 KB in every review and changes no verdict.
#: PROCESS_RULES likewise: manufacturability shows up as D8, which the rubric
#: already names, and the detail belongs to whoever is choosing the process.
DESIGN_REVIEW_RUBRIC = "\n".join([
    DESIGN_DEFECTS,
    PROPORTION,
    PROPORTION_BANDS,
    HUMAN_FACTORS,
    MEMBER_STRENGTH,
    ASSEMBLY_FIT,
    PROPORTION_LIBRARY,
    EDGE_TREATMENT,
])

__all__ = [
    "FAMILIES",
    "Family",
    "DESIGN_KNOWLEDGE",
    "DESIGN_REVIEW_RUBRIC",
    "DESIGN_METHOD",
    "DESIGN_DERIVATION",
    "FUNCTIONAL_FIT",
    "CONNECTORS",
    "CONNECTOR_OPENINGS",
    "BOARDS",
    "BOARD_FOOTPRINTS",
    "Board",
    "board_named",
    "Connector",
    "MECHANISM_METHODS",
    "ATTACHMENT",
    "MEMBER_STRENGTH",
    "ASSEMBLY_FIT",
    "DESIGN_DEFECTS",
    "PROPORTION",
    "PROPORTION_BANDS",
    "PROPORTION_LIBRARY",
    "SIGNATURE_MOVES",
    "CONSTRUCTION_STRATEGY",
    "HUMAN_FACTORS",
    "PROCESS_RULES",
    "EDGE_TREATMENT",
]
