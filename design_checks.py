"""
design_checks — the design rules, as arithmetic the harness performs itself.

`agents/design_knowledge.py` states what a good part is: proportion bands per
object family, a stability floor, hand clearances, a mandatory hollowing step
and a mandatory finishing pass. Until now every one of those was enforced by
putting the prose in a prompt and asking a language model whether the plan
obeyed it — including the comparisons a language model does worst, like "is
H/Ø really 1.12" and "is there a fillet anywhere in this 24-entry timeline".
A rule only a model ever reads is a rule nothing enforces.

This module does those comparisons in Python. Two entry points, one per side
of the build:

    check_plan(plan, requirements)          before anything is built, on the
                                            planner's own numbers — the only
                                            point where a bad FORM can still be
                                            redesigned rather than patched
    check_geometry(plan, state, reqs)       after a build, on what Fusion
                                            actually reports

Both return `Finding`s. A **blocking** finding is a measured fact the harness
acts on itself: `pipeline` merges it into the review's issues and refuses to
record a pass. An advisory finding is handed to the reviewer as evidence and
nothing more.

WHY THE BLOCKING SET IS SMALL AND THE MARGINS ARE WIDE
A false positive here reports a fault in a correct part, and this project's
record on that is unambiguous: five times a general rule has disagreed with the
measured family table, and five times the rule was the thing that was wrong.
So a check blocks only where the knowledge states a hard floor (nothing passes
through a 20 mm opening; a part with no flat face cannot stand; an unshelled
mug is a lump) or where the plan omits a step its own instructions call
mandatory. Anything requiring taste stays advisory, and every band check yields
to a dimension the user actually specified.

Nothing here can permanently block a build. The design gate is capped by
MAX_DESIGN_REVISIONS and falls through to `ctx.design_notes`; the review loop
is capped by MAX_REVIEW_ITERATIONS and escalates to the user. The worst case
for a wrong finding is a wasted replan, not a design that cannot be built.
"""

import ast
import json
import math
import re
from dataclasses import dataclass
from typing import NamedTuple

import fusion_actions
from agents.design_knowledge import (BOARD_THICKNESS_MM, CONNECTORS, FAMILIES,
                                     Family, board_named)
from agents.designPlannerAgent import EXAMPLE_PLAN, INTENT_PROSE_FIELDS


@dataclass(frozen=True)
class Finding:
    """One measured fact about a plan or a built part.

    *code* is the D1–D9 rubric code, so a finding lands in the same vocabulary
    the reviewers already use rather than inventing a second one.
    """

    code: str
    text: str
    blocking: bool = False


# ═══════════════════════════════════════════════════════════════════════════
# Thresholds — each one traceable to a line of design_knowledge
# ═══════════════════════════════════════════════════════════════════════════

#: Slack on a family's own H/Ø band before a part is called off-proportion.
#: ratio_band() is already the widest reading of the table (shortest ÷ widest
#: to tallest ÷ narrowest), so this is slack on top of slack. It is set where
#: the family band widened by it covers the general class band in PROPORTION —
#: a mug's 0.95–1.31 becomes 0.80–1.51, which contains the 0.9–1.4 the prose
#: allows mug-likes — so a part the prose endorses can never be blocked here.
RATIO_MARGIN = 0.15

#: base ÷ height at or below which PROPORTION calls a part tip-prone outright
#: ("Below ~0.2 with a high centre of mass IS tip-prone"). Every standing
#: family in the table clears it, the worst being a bottle at 0.24.
TIP_PRONE = 0.2

#: Fraction of its bounding box a vessel body may fill before it is judged
#: never to have been hollowed. A solid revolved cylinder is ~0.79 and the
#: same vessel shelled lands near 0.15, so this sits in empty space between
#: the two rather than near either.
VESSEL_SOLID_FILL = 0.55

#: mm. The smallest opening anything passes through: HUMAN_FACTORS puts one
#: finger at ≥ 25 span and finger-only depth at ≥ 25, so 25 is the floor on
#: BOTH readings of an opening. Deliberately not the 45 mm two-finger span —
#: which dimension a lone number refers to is exactly the ambiguity that has
#: already caused a correct handle to be reported as too small.
MIN_OPENING = 25.0

#: mm. PROCESS_RULES' absolute FDM minimum wall — below this nothing prints.
MIN_WALL = 0.8

#: mm. Absolute floor on a load-bearing member's cross-section. PROCESS_RULES
#: states the whole ladder for FDM — "Min wall 0.8, comfortable 1.6–2.4,
#: structural >= 3" — so 0.8 is what will merely PRINT and 3 is what will take
#: a load. A member IS the structural case by definition, so it gets the
#: structural number rather than `MIN_WALL`.
MEMBER_MIN_MM = 3.0

#: Multiple of the wall a member grows out of, below which its section is
#: reported. DESIGN_DERIVATION says to derive one at wall x 3, and the record
#: agrees with the rule far more tightly than a threshold needs: all 26 swept
#: members in the logged history sit between 2.75 and 3.14 x their own wall,
#: and the one observed defect — 20260825_180936, a Ø3 rod on a 3 mm wall,
#: reported as "the handle is really skinny" — sits at exactly 1.0.
#:
#: 1.5 is therefore in a wide empty gap rather than near either side: 1.8x
#: below the tightest good plan on record and 1.5x above the defect. It is
#: deliberately HALF the rule the knowledge teaches, because this reports a
#: broken part and not an undesigned one — a member at 2 x wall is thinner
#: than it should be and would still work, so nothing is said about it.
MEMBER_WALL_MULTIPLE = 1.5

#: How much solid a vessel may carry UNDER its cavity before the cavity is a
#: dish sunk into a lump rather than the inside of the vessel. Stated two ways
#: and the larger wins, because both are legitimate: a base is a few walls
#: thick (thermal mass, a recessed foot) and a taller vessel scales that with
#: its size. FUNCTIONAL_FIT states the rule — the floor is one wall, "never
#: past 0.2 x height" — and these are DOUBLE it, because the rule describes
#: good practice while a block has to describe a broken part.
#:
#: Set from the capacity, not from taste. On the Ø85 x 95 mug this file keeps
#: coming back to: a 25 mm base leaves a 70 mm cavity holding 334 ml, which is
#: a heavy mug and a perfectly good one, so nothing may be said about it. The
#: line lands at a 38 mm floor / 272 ml, and the observed defect — a 30 mm
#: cavity in a 95 tall body, 143 ml — sits far past it.
FLOOR_WALL_MULTIPLE = 6.0
FLOOR_HEIGHT_FRACTION = 0.4

#: Fraction of a stated capacity the plan's own interior must reach. The
#: comparison is one-sided on purpose: π/4 x dia² x depth is an UPPER bound on
#: any interior that curves, tapers or necks inward, so a computed volume ABOVE
#: the claim means the planner quoted a fill line or a tapered interior (both
#: real — the worked example's own taper takes 437 to 368), while one far below
#: it is a claim the geometry cannot deliver at any shape.
CAPACITY_SHORTFALL = 0.6

#: How many times its own planned solid volume a hollowed vessel may weigh
#: before the cavity is reported as unbuilt. Wide, and only ever advisory: the
#: expected figure treats the part as a straight tube, so a handle, a foot and
#: the fillets all sit inside it, while a rounded or necked form makes it an
#: overestimate — which errs toward silence, since only an EXCESS is reported.
CAVITY_VOLUME_FACTOR = 2.0

#: What a mathematically bare solid fills of its own bounding box, exactly.
#: These are constants, not measurements: a right cylinder is π/4 whatever its
#: size, and a right prism fills its box completely. Nothing SHAPED lands on
#: them — a 2° taper over a 97 mm vessel already takes a cylinder to 0.726, and
#: the Ø87.5 → Ø73 the logged plan asked for lands at 0.662.
PRIMITIVE_FILL = {
    "a plain right cylinder": math.pi / 4,
    "a plain rectangular block": 1.0,
}

#: How close to one of those constants counts as "is that primitive". Set from
#: the other side: a 1° draft — the shallowest PROCESS_RULES accepts — moves a
#: 97 mm tall Ø87 revolve to 0.755, which is 0.030 away, six times this. So the
#: band is wide enough to absorb Fusion's rounding and far too narrow to reach
#: anything that was actually drafted.
PRIMITIVE_TOL = 0.005

#: The largest face count a bare primitive can have. A cylinder is 3 (side, top,
#: bottom) and a rectangular block is 6; a filleted cylinder reaches 5 and is
#: still, for this check's purpose, a cylinder. Corroboration only — the fill
#: ratio is what identifies the solid — but it rules out a shaped body landing
#: on π/4 by coincidence.
PRIMITIVE_FACES = 6

# ── phrase matching. Deliberately literal: a keyword that fails to match costs
#    a skipped check, one that matches wrongly reports a fault in a good part.
_FINISHING = re.compile(
    r"fillet|chamfer|deburr|break\s+(?:the\s+|all\s+)?edge|round\s+(?:over|the\s+edge)",
    re.I)
_HOLLOW = re.compile(
    r"shell|hollow|cavity|pocket|bore\b|scoop|cut\s+(?:out\s+)?the\s+(?:inside|interior)",
    re.I)
#: A step that already asked for a JOIN. When one of these is present a second
#: body is not a missing combine — the join ran and fused nothing — so the
#: advice has to name the cause instead of repeating the operation.
_JOINED_STEP = re.compile(r"\bjoin(?:ed|ing)?\b|\bfuse[ds]?\b|\bweld(?:ed)?\b",
                          re.I)

#: A step saying the plan unions its pieces into ONE body — which takes back
#: whatever `_MULTI_BODY` language elsewhere in the plan says about a lid.
_UNION_INTO_ONE = re.compile(
    r"into\s+(?:a\s+single|one)\s+(?:\w+\s+)?(?:body|solid)", re.I)

#: Language that makes more than one body a deliberate choice rather than D5.
#: `make_component` and `motion_link` are here because `\bcomponent` cannot
#: see them — the underscore is a word character, so "make_component" has no
#: boundary before "component" — and a plan that files parts or links joints
#: has declared itself several bodies. A gear train builds three gears and a
#: frame loose in the root before filing them, and was blocked for it.
_MULTI_BODY = re.compile(
    r"\blid\b|\bcap\b|\binsert\b|\bassembl|\bcomponent|separate\s+(?:bod|part|piece)"
    r"|two\s+(?:bod|part|piece)|second\s+(?:bod|part|piece)"
    r"|make_component|motion_link|\bgears\b",
    re.I)
#: Parameter names that unambiguously denote a gap something must pass through.
#: "handle" and "clearance" are excluded on purpose — a handle_section is the
#: rod's thickness, not its opening, and flagging it would be the exact
#: misreading HUMAN_FACTORS warns about.
#: `finger` ALONE is not an opening, the lesson A GRIP IS NOT A LOOP records
#: for `grip`: it names where a finger goes, and a notch or a thumb recess is a
#: place a fingertip PRESSES rather than a gap fingers pass through. Replayed
#: over the record, this pattern matched 8 parameters: 6 real openings, all at
#: or above the floor, and run 20260910_181603's `finger_notch_radius` (2) and
#: `finger_notch_depth` (5) — the only two BLOCKING firings in the record, both
#: wrong. The gate then told the planner to cut that notch 25 mm deep into a
#: 2 mm lid. A finger word counts only with an opening noun attached.
_OPENING_PARAM = re.compile(
    r"opening|finger_(?:gap|loop|hole|clear)|grip_gap|clear_gap", re.I)
#: An "opening" parameter that is no gap a hand passes through: a numbered
#: opening (`opening2_height_mm` — a port cut-out in a case wall) or a
#: coordinate (`opening1_z_mm`, `opening_x_center`). Every blocking firing of
#: the rule above in the logged plans was one of these — 21 of them, across Pi
#: case plans, the last of which (20261011_182839) went to the builder with
#: "opening1_z_mm is 1 mm, 25 mm is the floor" standing against it.
_NOT_A_HAND_GAP = re.compile(
    r"opening_?\d|(?:^|_)[xyz](?:_|$)|cent(?:er|re)|(?:^|_)pos(?:ition)?(?:_|$)|offset",
    re.I)
_WALL_PARAM = re.compile(r"wall", re.I)
#: Parameters naming the INSIDE of a vessel — the dimension that decides
#: whether it works, and the one no logged plan has ever stated. An interior
#: word AND a dimension word are both required: `inner_dia` is not a depth,
#: and `handle_depth` is not the cavity.
_CAVITY_DEPTH_PARAM = re.compile(
    r"(?:cavity|interior|internal|inner|bore|pocket)_?\s*(?:depth|height)"
    r"|(?:depth|height)_?\s*(?:of_)?\s*(?:cavity|interior|bore|pocket)", re.I)
_CAVITY_DIA_PARAM = re.compile(
    r"(?:cavity|interior|internal|inner|bore)_?\s*(?:dia|diameter|width)", re.I)
#: The part's own overall dimensions. Anchored on the whole name, so a
#: `handle_depth` or a `hole_diameter` can never be read as the body's.
_BODY_HEIGHT_PARAM = re.compile(
    r"^(?:body|overall|total|outer|part|vessel)?_?height$", re.I)
_BODY_DIA_PARAM = re.compile(
    r"^(?:body|overall|outer|part|vessel)?_?(?:dia|diameter)$", re.I)
#: Only a name that says THICKNESS. A bare `base` is as likely to be the foot
#: diameter, and reading 72 mm as a floor would block a correct mug outright.
_FLOOR_PARAM = re.compile(r"^floor$|^(?:floor|base|bottom)_?(?:thickness|thick)$",
                          re.I)
#: The body's own base diameter, as a parameter. Anchored whole, and
#: deliberately NOT matching `foot_outer_dia` / `foot_ring_dia`: a recessed
#: foot RING is a detail cut into the underside, not the silhouette, and
#: reading one as the body's base would invent a taper on a straight-sided
#: mug — `20260821_010418` carries exactly that pair of parameters.
_FOOT_DIA_PARAM = re.compile(r"^(?:foot|base|bottom)_?(?:dia|diameter)$", re.I)
#: A plan saying, in as many words, that the side is NOT tapered. Needed
#: because `_SHAPED_SILHOUETTE` matches the word `taper` inside `no taper`,
#: and a stance of "vertical sides, no taper" is a real one from the record.
_NO_TAPER = re.compile(
    r"\bno\s+taper|\bnot\s+taper|\bwithout\s+(?:a\s+)?taper|\bno\s+draft"
    r"|straight[-\s]?sided|vertical\s+sides?|\bparallel\s+sides?", re.I)

#: A plan declaring that the base body's SILHOUETTE is not straight-sided.
#: Deliberately excludes "arc", "curve" and "sweep": every logged mug plan
#: describes its HANDLE as an arc while the body is legitimately a straight
#: revolve, so those words would report a fault in a correct part. These six
#: can only be about the body's own outline.
_SHAPED_SILHOUETTE = re.compile(
    r"taper(?:s|ed|ing)?|draft(?:ed)?|flar(?:e|es|ed|ing)|waist(?:ed)?"
    r"|barrel(?:led)?|narrow(?:s|ing)\s+(?:to|toward)",
    re.I)
#: A plan promising that two runs of the silhouette meet TANGENTIALLY rather
#: than in a hard ring. Deliberately much narrower than `_SHAPED_SILHOUETTE`:
#: a taper is not a promise of tangency, and "the taper runs unbroken from rim
#: to foot" — the phrase three logged vessel plans actually used — says the
#: taper is not interrupted, not that the rim is tangent to anything. A
#: straight frustum has no tangent edge on it and is exactly right, so reading
#: either as a promise here would report a fault in correct work. These can
#: only be about a junction.
_BLENDED_FORM = re.compile(
    r"\bblend(?:s|ed|ing)?\b|\btangent(?:ial|ially)?\b"
    r"|\bfair(?:s|ed|ing)?\s+into\b|\bflow(?:s|ing)?\s+into\b"
    r"|\bcorner[_\s]?r(?:adius|_mm)?\b"
    r"|\b(?:shoulder|heel|foot|rim|neck)\s+radius\b",
    re.I)

#: Intent text that says the part is meant to sit on a surface.
_STANDS = re.compile(r"\bstand|\bupright\b|sits?\s+on|\bfoot\b|\bbase\b", re.I)

#: A step is read as stating the CAVITY's depth only when it hollows something
#: (`_HOLLOW`), names the inside, and says nothing about the underside. All
#: three are needed: "cut a Ø60 pocket 1.5 deep in the base" is a foot ring and
#: "a 5 mm deep groove around the rim" is a detail, and reading either as the
#: cavity would report a fault in a correct plan.
_INTERIOR_MARKER = re.compile(r"\btop\b|\brim\b|inside|interior|cavity|inner",
                              re.I)
_UNDERSIDE_MARKER = re.compile(r"\bbase\b|\bfoot\b|underside|bottom", re.I)
_DEPTH_MM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?deep", re.I)
#: A capacity the plan states in words, in any of the units a planner uses.
_CAPACITY_ML = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ml\b|millilit|milliliter|cc\b)",
                          re.I)

#: A design_intent field that says there is no design. Anchored at the START of
#: the field and required to END there or run into a reason clause, because the
#: same words mid-sentence are ordinary description: a stance of "20x20x20 mm,
#: no taper or sweep" is a fact about the form, while a key_move of "None, as
#: it's a simple cube" is a refusal to state one. Both are real, from logged
#: runs, and only the second is a defect.
_ABDICATION = re.compile(
    r"^\s*(?:none|n/?a|nil|nothing|not\s+applicable|no\s+(?:key\s+move|"
    r"organising\s+idea|particular\s+\w+|specific\s+\w+))"
    r"\s*[.,;:—-]?\s*(?:$|as\b|since\b|because\b|needed\b|required\b|"
    r"applicable\b|it'?s\b|it\s+is\b|this\s+is\b)",
    re.I)

#: Words that cannot, on their own, name a feature. Used for two things: to
#: decide whether a signature named anything at all, and to decide whether the
#: thing it named appears among the plan's own steps.
#:
#: THE MEMBERSHIP RULE IS WHAT KEEPS THIS HONEST, because the list is long and
#: a long stoplist is the dangerous direction here: the steps check fires when
#: the signature and the steps share NO word, so every word struck off is a
#: chance to report a plan that builds exactly what it promised. So a word is
#: here only if it CANNOT NAME A PART OF AN OBJECT — a measurement (`deep`,
#: `width`, `radius`), a direction (`inner`, `mid`, `vertical`), a modelling
#: verb (`sketch`, `extrude`, `leaving`) or ordinary glue. Every noun that
#: could be a feature stays out of it, however common: `rim`, `foot`, `wall`,
#: `edge`, `face`, `base` and `handle` are all frequent enough to look like
#: noise and are all exactly what a signature names.
#:
#: The measurement words are why it exists at all. Without them a signature
#: reading "8 flutes 1.5 deep" matched the example's own "the inside runs 91.5
#: deep" and the check went quiet on a plan that builds no flutes at all — a
#: word two texts share because both state a size is not two texts describing
#: the same feature. `wall` is in for the same reason and is the one judgement
#: call in the list: it names a real part of a vessel, but every vessel step
#: ever written here states one, and a signature that is genuinely ABOUT the
#: wall says so in other words too ("thickens toward the base").
_SIGNATURE_STOP = frozenset("""
a an the and or but of to in on at by for with from into onto over under off
is are was were be been being it its this that these those there here not no
so then than as if when where which who whose what how why while both either
one two three four five six seven eight nine ten half twice
mm cm deg degree degrees about approx approximately around roughly some each
every any all other another same more most less least very just only still
part parts object piece thing things design designed
deep deeper depth wide wider width high higher height tall taller thick
thickness thin thinner long longer length size sized big small large clear
clearance radius radii diameter dia across along apart
top bottom upper lower inner outer inside outside interior exterior front
back rear side sides mid middle centre center above below beneath left right
vertical vertically horizontal horizontally axis axes
sketch sketched step steps create creates created make makes made build
builds built add adds added set sets use uses used using run runs leave
leaves leaving name named names give gives given take takes plane point
points profile shape form feature features geometry wall walls
""".split())

#: The shortest word that can name a feature. Three, not four: `rim`, `lip`,
#: `web`, `cut` and `pad` are the vocabulary this check exists to follow, and a
#: floor of four drops all of them.
_MIN_CONTENT_WORD = 3

#: A signature has to carry a size. Any digit will do — the check is that a
#: number was committed to, not which one, since a signature's number is a
#: dimension of a feature the family table has no entry for.
#: A number SPELLED OUT counts when a unit follows it: 20260923_135157's
#: "Ten mm end margins" states a size and was blocked for having none, which
#: cost a planner round. The unit is required so "one considered detail" and
#: "a single swell" still read as sizeless.
_HAS_NUMBER = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
    r"twelve|fifteen|twenty|thirty|forty|fifty)[\s\u202f\u00a0-]*"
    r"(?:mm|millimet|cm|deg|degree)", re.I)

#: How many of the prose fields must match the prompt's own example before
#: a plan is called a transcription. Two, not one: `finishing` in particular is
#: a short line that a genuinely-reasoned mug plan could independently land on
#: ("R2 on the rim, chamfer the base"), and rejecting a correct plan is the
#: failure mode this file is most careful about. All six logged transcriptions
#: matched on all FOUR, so the margin costs nothing against the real case.
EXAMPLE_COPY_FIELDS = 2


# ═══════════════════════════════════════════════════════════════════════════
# Reading the plan / spec
# ═══════════════════════════════════════════════════════════════════════════

def resolve_family(*texts) -> tuple[str, Family] | None:
    """Match a planner's archetype text to a family in the table.

    The LONGEST matching keyword wins, so "pen cup" resolves to Pen cup rather
    than Tumbler / cup. Returns None when nothing matches, which simply skips
    every family-dependent check — an unknown object is not a defect.
    """
    haystack = " ".join(str(t) for t in texts if t).lower()
    if not haystack.strip():
        return None
    best: tuple[int, str, Family] | None = None
    for name, fam in FAMILIES.items():
        for keyword in fam.keywords:
            if not re.search(rf"\b{re.escape(keyword)}\b", haystack):
                continue
            if best is None or len(keyword) > best[0]:
                best = (len(keyword), name, fam)
    return (best[1], best[2]) if best else None


def _number(value) -> float | None:
    """A positive real, or None. `bool` is an int in Python and is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value > 0 else None


def _coord(value) -> float | None:
    """A position: any finite real, zero and negatives included.

    `_number` is for SIZES and returns None for anything not positive, which
    is right for a size and wrong for a place. `spec_opening_problems` read
    `along_mm` through it, so an opening centred on the line or left of it
    (`along_mm: 0`, `-45`) was never checked at all — half the openings a
    case has, in a check written to catch openings placed off the part.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _envelope(intent: dict) -> dict | None:
    """The declared envelope, only when all three axes are usable numbers."""
    declared = intent.get("envelope_mm")
    if not isinstance(declared, dict):
        return None
    out = {}
    for axis in ("width", "depth", "height"):
        value = _number(declared.get(axis))
        if value is None:
            return None
        out[axis] = value
    return out


def _steps_text(plan: dict) -> str:
    """The plan's steps, joined into one block of text for the regex checks.

    `steps` is documented as a LIST of per-step strings, and AGENT_TOOL_SPECS
    only checks the field is PRESENT, never that shape. A model that instead
    emits the whole plan as one block of prose used to iterate that string
    CHARACTER BY CHARACTER — each one already `isinstance(s, str)` — and
    rejoin them with a newline between every character. Every keyword this
    file matches ("shell", "fillet", a Ø figure) is more than one character
    long, so it could never match the mangled text again: a plan that
    genuinely hollows and finishes the part came back with a blocking D1 (no
    finishing step) and D4 (no hollowing step) — a fault reported in a correct
    plan, which is the one failure this module's own docstring says it is
    most careful about. A bare string is used as-is instead. Anything else
    that is not a list (None, a number, a dict) degrades to empty, as before.
    """
    steps = (plan or {}).get("steps")
    if isinstance(steps, str):
        return steps
    if not isinstance(steps, list):
        return ""
    return "\n".join(s if isinstance(s, str) else json.dumps(s) for s in steps)


def _parameters(plan: dict):
    """(name, value_mm) for every parameter that states a usable number.

    `raw` has to be checked as a list before it is iterated. A dict degrades
    safely on its own — iterating one yields its KEYS, plain strings, and
    `isinstance(param, dict)` filters every one of them out — but a number
    (`"parameters": 42`) is not iterable at all and raised `TypeError`
    straight through `check_plan`, which is a harder failure than the silent
    drop `_parameters_shape_findings` exists to report.
    """
    raw = (plan or {}).get("parameters")
    if not isinstance(raw, list):
        return
    for param in raw:
        if not isinstance(param, dict):
            continue
        value = _number(param.get("value_mm"))
        if value is not None:
            yield str(param.get("name", "?")), value


def _plan_params(plan: dict) -> dict[str, float]:
    """Every parameter a step's expressions are worked out against.

    `_parameters` keeps only POSITIVE numbers, because the checks that loop
    over it read each one as a size. A position is not a size: a box centred
    on the origin puts half of everything at a negative x or y, and
    20261011_214700 named every one of them (`standoff1_x = -37.5`,
    `usb_a_y = -12`). Read through `_parameters`, those names resolved to
    nothing, so every check placing a post or an opening by them skipped it
    — three of four posts went unseen. Coordinates resolve through this.
    """
    raw = (plan or {}).get("parameters")
    out: dict[str, float] = {}
    if not isinstance(raw, list):
        return out
    for param in raw:
        if not isinstance(param, dict):
            continue
        value = param.get("value_mm")
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                and math.isfinite(value):
            out[str(param.get("name", "?"))] = float(value)
    return out


def _parameters_shape_findings(plan: dict) -> list[Finding]:
    """Say when `parameters` cannot be read at all, instead of a quiet pass.

    `parameters` is documented as a LIST of `{name, value_mm}` objects, and
    AGENT_TOOL_SPECS only requires the field to be PRESENT, never that shape.
    A plan that instead emits it as a dict (`{"wall": 0.1, "handle_opening":
    5}`) does not crash `_parameters()` — iterating a dict yields its KEYS,
    plain strings, and `isinstance(param, dict)` filters every one of them
    out — but it silently drops every parameter, and with it the checks that
    read them: a 0.1 mm wall under the process floor and a 5 mm handle
    opening nothing fits through both come back clean. That is the same
    silent-clean-sheet failure `check_plan` was hardened against for a
    malformed `design_intent`, on a different field the fix never reached.

    Advisory, not blocking, unlike the `design_intent` case — there is no
    logged run of this shape to point to, and this file's own rule is that a
    blocking finding with no observed case is a replan spent on a hypothesis
    (`_spec_conflict_findings` states the same reasoning). What this can say
    for certain is that the parameter-based checks did not run.
    """
    raw = (plan or {}).get("parameters")
    if raw is None or isinstance(raw, list):
        return []
    return [Finding(
        "D0",
        f"`parameters` is a {type(raw).__name__}, not a list of "
        f"{{name, value_mm}} objects — so nothing could read it, and "
        f"every check that depends on a parameter (the opening floor, the "
        f"wall-thickness band) ran with none to look at. Re-emit `parameters` "
        f"as the documented list.",
        blocking=False)]


def _spec_part(requirements) -> str:
    """The object named by the spec, for family resolution."""
    if not isinstance(requirements, dict):
        return ""
    return " ".join(str(requirements.get(k, "")) for k in ("part", "name", "object"))


#: Spec keys under which requirementsAgent records a size the user asked for.
_DIM_KEYS = ("dimensions_mm", "dimensions", "size_mm", "size", "overall_mm")


#: A spec dimension that sizes ONE FEATURE rather than the part. None of these
#: constrains the overall proportion, so none of them can make the proportion
#: the user's call.
_PER_FEATURE_DIM = re.compile(
    r"wall|thick|fillet|chamfer|radius|corner|hole|bore|clear|gap|opening|"
    r"section|pitch|slot|boss|rib|lip|groove|tolerance|draft|taper", re.I)

#: The brief asking about SIZE without giving a number. Deliberately a short
#: list of unambiguous size adjectives: the effect of a match is to SOFTEN a
#: blocking finding, so a word wrongly included costs a catch and a word wrongly
#: left out costs nothing but a note the planner can answer.
_SIZE_WORD = re.compile(
    r"\b(?:tall|short|tiny|big|bigger|large|larger|small|smaller|huge|giant|"
    r"oversized|mini|miniature|compact|slim|narrow|wide|wider|deep|deeper|"
    r"shallow|travel|jumbo|family[- ]siz|over[- ]?siz|under[- ]?siz)\w*\b",
    re.I)

#: A measurement in the user's own words — any number with a unit on it.
_BRIEF_MEASUREMENT = re.compile(
    r"\d[\d.]*\s*(?:mm|cm|m\b|in\b|inch|inches|\x22|ml\b|l\b|litre|liter)",
    re.I)


def _dims_pinned(requirements, brief=None) -> str:
    """Did the USER fix the part's size? Returns the reason, or "" for no.

    PROPORTION_LIBRARY is explicit that "a dimension the user gave always
    wins", so when the size is the user's choice the family bands stop being
    grounds for rejection and become notes. Without that, asking for a 200 mm
    tall mug would be refused by the harness on the user's own instruction.

    IT USED TO ANSWER A DIFFERENT QUESTION, AND THE ANSWER WAS ALMOST ALWAYS
    YES. It returned True when ANY number appeared anywhere under any of
    `_DIM_KEYS` — so a lone `wall_thickness: 3.5` pinned the part's
    proportions. `requirementsAgent`'s contract makes `dimensions_mm`
    mandatory and tells it to fill the numbers in from the family table when
    the brief is silent, recording each one under `assumptions`; so on a real
    run the spec always carried numbers, this always said yes, and **the one
    blocking check on the part's overall proportion was disarmed on every run
    that ever happened**. Driven against a realistic mug spec, a 300 x 300 x 95
    envelope — H/Ø 0.32 against a band of 0.95-1.31 — came back as a NOTE.

    Worse, it made the finding say something FALSE. "The brief pins the size,
    so this is the user's call" reached the reviewer, the planner and the
    builder about a brief that had said nothing about size at all, which is
    the class of defect `test_contracts` exists for, arriving from inside a
    measurement rather than from a prompt.

    TWO NARROWINGS, and they are independent:

    A PER-FEATURE SIZE PINS NOTHING. A wall thickness, a fillet radius, a hole
    diameter constrain no overall proportion, so they cannot make one the
    user's call. This one applies whether or not a brief is available, because
    it is true either way.

    AND THE USER HAS TO HAVE ASKED. The spec is not the user: most of what is
    in `dimensions_mm` was chosen by an agent reading the same family table
    this check measures against, so treating it as the user's instruction lets
    the pipeline overrule the pipeline. When the brief is supplied it decides —
    a measurement in it, or a plain size word ("a big mug", "a slim vase") is
    enough. **The soft direction is the safe one here**, which is why the word
    list is generous and why a brief that cannot be read at all falls back to
    the old reading: a wrongly-softened finding costs a catch, and a wrongly
    blocking one refuses a part the user asked for by name.

    `brief=None` means the caller cannot say, and only the first narrowing
    applies — so no caller that passes no brief starts blocking something it
    did not block before.
    """
    if not isinstance(requirements, dict):
        return ""
    overall = []
    for key in _DIM_KEYS:
        value = requirements.get(key)
        if isinstance(value, dict):
            pairs = value.items()
        elif isinstance(value, (list, tuple)):
            pairs = [("", v) for v in value]
        else:
            continue
        for name, raw in pairs:
            if _number(raw) and not _PER_FEATURE_DIM.search(str(name)):
                overall.append(str(name) or "a size")
    if not overall:
        return ""
    if brief is None:
        return "the spec pins the size"
    text = str(brief)
    if _BRIEF_MEASUREMENT.search(text):
        return "the brief gives the size"
    if _SIZE_WORD.search(text):
        return "the brief asks for a size"
    return ""


#: The two design modes a plan can be in. ORIGINAL is everything this system
#: has ever done: design the best member of a family, from the knowledge's own
#: proportion bands and derivations. REPLICA is reproducing a SPECIFIC object
#: that already exists, where the proportions are facts about that object and
#: not choices the planner gets to make.
FIDELITIES = ("original", "replica")


def _fidelity(intent) -> str:
    """Which mode this plan says it is in. Absent means `original`.

    DEFAULTING TO ORIGINAL IS WHAT MAKES THIS SAFE TO ADD. Every plan in the
    logged record predates the field, and reading a missing value as `replica`
    would switch the family bands off for the entire history at once.
    """
    if not isinstance(intent, dict):
        return FIDELITIES[0]
    value = intent.get("fidelity")
    if not isinstance(value, str):
        return FIDELITIES[0]
    return value.strip().lower()


def _fidelity_findings(intent: dict, evidenced: bool) -> list[Finding]:
    """Is this plan reproducing something, and does the run hold the evidence?

    WHY THE MODE EXISTS AT ALL. Every mechanism in this file is built to design
    an ORIGINAL object: `PROPORTION_LIBRARY`'s bands, the derivations, EARN
    EVERY FEATURE, and SIGNATURE_MOVES' "one signature, not five". They are all
    right for "design a good mug" and all wrong for "make me a Coca-Cola
    bottle", which is not a design decision at any point — it is a specific
    artifact with a published specification, whose proportions are facts and
    whose details are numerous on purpose. Asked for that, the knowledge argued
    the planner OUT of the very features the request was about.

    WHY THE SOFTENING IS EVIDENCED RATHER THAN DECLARED, which is the whole of
    the design here. `replica` relaxes the family bands, so a mode a plan could
    simply assert would be a free escape from every proportion rule in the
    system — declare it, and a 400 mm mug stops being a finding. Nothing about
    the WORD is evidence. What is evidence is that the harness fetched
    something: a research fact it checked against the page text itself, a
    photograph it downloaded and decoded in this run, or an image the user
    attached. So the softening is gated on the RUN holding one of those, and a
    plan declaring `replica` into an empty run buys nothing at all — which
    means there is no incentive to declare it falsely and no need to block it.
    That is `research.py`'s own discipline one tier up: the harness does the
    checking and the claim is worth what the evidence behind it is worth.

    An unrecognised value BLOCKS, on instruction-following grounds rather than
    judgement — the same footing `_signature_findings` stands on. Downstream
    cannot tell which mode "faithful-ish" means, and guessing at it is how a
    plan ends up judged by rules nobody chose.
    """
    findings: list[Finding] = []
    raw = intent.get("fidelity")
    if raw is None:
        return findings
    if not isinstance(raw, str) or _fidelity(intent) not in FIDELITIES:
        findings.append(Finding(
            "D9",
            f"design_intent.fidelity is {raw!r}. It is one of "
            f"{', '.join(FIDELITIES)} — `original` designs the best member of "
            f"the family from the knowledge's own proportions, `replica` "
            f"reproduces a specific object that already exists. Nothing "
            f"downstream can tell which set of rules to judge this plan by "
            f"until it says.",
            blocking=True))
        return findings
    if _fidelity(intent) == "replica" and not evidenced:
        findings.append(Finding(
            "D0",
            "This plan says it is a REPLICA of a specific object and nothing "
            "in this run has looked at one — no checked research fact, no "
            "fetched or attached photograph. The family proportion bands "
            "therefore still apply to it, because the only thing that can "
            "outrank them is evidence about the object itself. Give the brief "
            "a link or a product name so the research stage has something to "
            "fetch, attach a photograph with /image, or plan this as "
            "`original` and design it from the knowledge.",
            blocking=False))
    return findings


def _prose_key(text) -> str:
    """Normalise an intent sentence down to the words the planner chose.

    Digits collapse to `#` and punctuation drops out, so a plan that took the
    example's sentence and swapped Ø85 for Ø87.5 still keys the same. That is
    the whole point: every logged transcription changed the numbers and kept
    the prose, because the numbers are what the spec forced it to change.
    """
    text = re.sub(r"[\d]+(?:\.[\d]+)?", "#", str(text).lower())
    return re.sub(r"[^a-z#]+", " ", text).strip()


_EXAMPLE_PROSE = {
    field: _prose_key(EXAMPLE_PLAN["design_intent"][field])
    for field in INTENT_PROSE_FIELDS
}


def _intent_findings(intent: dict) -> list[Finding]:
    """Check that design_intent's prose was WRITTEN, not filled in.

    design_intent has five fields and until now exactly one of them —
    `envelope_mm` — was ever measured. The other four carry the design, and
    across the twelve logged runs that produced an intent, nine of them
    contained no design at all: six returned the planner prompt's own worked
    example verbatim, three answered "None" for the key move. The design gate
    approved all twelve. Everything downstream then faithfully built, measured
    and reviewed a transcription.

    Neither defect is a matter of taste, which is why both can block: one is
    string equality against an example this module imports, the other is the
    planner saying outright that it did not design anything.
    """
    findings: list[Finding] = []

    # Exact match after the digits are normalised away, not a similarity score.
    # All six logged transcriptions were exact, and a fuzzy threshold would put
    # every genuinely-written mug intent — which shares this vocabulary by
    # necessity — at risk of being rejected for prose it arrived at honestly.
    # A near-copy therefore still gets through; the prompt now names the
    # behaviour, which is the half of this that scales past one example.
    copied = [f for f in INTENT_PROSE_FIELDS
              if _prose_key(intent.get(f)) and
              _prose_key(intent.get(f)) == _EXAMPLE_PROSE[f]]
    if len(copied) >= EXAMPLE_COPY_FIELDS:
        findings.append(Finding(
            "D2",
            f"design_intent {', '.join(copied)} — {len(copied)} of "
            f"{len(INTENT_PROSE_FIELDS)} fields — is the worked EXAMPLE from "
            f"designPlannerAgent's own instructions, returned with only the "
            f"numbers changed. The example shows the shape of the answer, not "
            f"the answer, so nothing in this plan's intent was decided for this "
            f"brief. The intent has to be written from what the good version of "
            f"THIS object is.",
            blocking=True))

    for field in INTENT_PROSE_FIELDS:
        value = str(intent.get(field, "") or "").strip()
        if not value:
            # `signature` is excluded: `_signature_findings` reports an absent
            # one as a BLOCKING finding that says what a signature is and how
            # to write one, and an advisory note beside it saying the same
            # thing more weakly is two findings for one cause — the pile
            # `check_plan` already refuses to make of a malformed intent.
            if field == "signature":
                continue
            findings.append(Finding(
                "D2",
                f"design_intent.{field} is empty. It is one of the "
                f"{len(INTENT_PROSE_FIELDS)} fields the built part is judged "
                f"against, so an empty one means that much of the design is "
                f"decided by nobody.",
                blocking=False))
        elif _ABDICATION.match(value) and field in ("archetype", "key_move"):
            findings.append(Finding(
                "D2",
                f"design_intent.{field} is {value!r} — a refusal to state one, "
                f"not a design decision. The simpler the object the more the "
                f"organising idea carries: a plain cube still decides whether "
                f"its edges are crisp or softened, which face is up, and how it "
                f"sits in a hand. That decision is what belongs in the field.",
                blocking=True))

    return findings


def _content_words(text) -> set[str]:
    """The words of *text* that could name a feature."""
    return {word.strip("-") for word in
            re.findall(r"[a-z][a-z-]*", str(text or "").lower())
            if len(word.strip("-")) >= _MIN_CONTENT_WORD
            and word.strip("-") not in _SIGNATURE_STOP}


#: How much of an opening two words must share before they are the same word.
#: Four, because three is where a shared opening stops meaning anything: `cap`
#: is a lid and `capacity` is in every vessel step ever written here.
_SHARED_PREFIX = 4


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _shares_a_word(promised: set[str], built: set[str]) -> bool:
    """Do these two vocabularies name the same thing?

    A SHARED PREFIX — not stemming, and not one-is-a-prefix-of-the-other. The
    pairs that have to connect are `flute`/`fluted`/`flutes`/`fluting` and
    `recess`/`recessed`, and every stemmer that gets those right gets something
    else wrong. The first version asked whether either word starts with the
    other, which reads as though it covers exactly those cases and does not:
    `fluted` and `flutes` are the same word and NEITHER is a prefix of the
    other. Found by writing the pair down as a test, not by reading the code.

    It matters which way this errs. A match means SILENCE, so over-merging
    costs a finding nobody sees; failing to merge two words a person would call
    the same word reports a plan that builds exactly what it promised. So a
    spurious merge (`recess` against `receive`, which share four) is the
    acceptable mistake and a missed one is not.

    Words shorter than `_SHARED_PREFIX` match only exactly, which costs
    nothing: `rim`, the case the three-character floor exists for, needs no
    prefix rule to match `rim`.
    """
    return any(x == y or (len(x) >= _SHARED_PREFIX and len(y) >= _SHARED_PREFIX
                          and _common_prefix(x, y) >= _SHARED_PREFIX)
               for x in promised for y in built)


def _numbers(text) -> set[float]:
    """Every number *text* states, as floats so `Ø56` and `56 mm` are one."""
    out = set()
    for raw in re.findall(r"\d+(?:\.\d+)?", str(text or "")):
        try:
            out.add(float(raw))
        except ValueError:                                   # pragma: no cover
            pass
    return out


_LIP_WORD = re.compile(r"\blip\b", re.I)
#: Actions that finish or file what exists and so never build a lip.
_NOT_A_BUILDER = ("enclosure", "fillet_edges", "chamfer_edges",
                  "make_component", "user_parameters")


def _enclosure_lip_promise_findings(intent: dict, plan: dict) -> list[Finding]:
    """A signature promising a lip that the plan's `[enclosure]` cannot build.

    20261012_212825's Pi 5 case named "a 1 mm deep internal lip on the lid's
    inner perimeter" as its signature and wrote that sentence into its
    `[enclosure]` step — closed with screws, which hangs no ring under the
    lid. `_signature_findings` passed it, because the words were in a step.
    The case was built without a lip, and the change run after it was failed
    by its inspector for the missing lip and sent into a rebuild that cut an
    87 x 58 pocket into the lid's underside to fake one.

    Silent when any `[enclosure]` is closed with a lip, or when a step that
    really makes geometry (anything but the box itself, a finishing pass or
    filing) mentions the lip — that one may build it.
    """
    if not _LIP_WORD.search(str(intent.get("signature") or "")):
        return []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    boxes = [(i, c) for i, c in ((i, _box_closure(st, params))
                                 for i, st in enumerate(steps)
                                 if fusion_actions.step_action(st) == "enclosure")
             if c]
    if not boxes or any(c == "lip" for _, c in boxes):
        return []
    if any(_LIP_WORD.search(st)
           and fusion_actions.step_action(st) not in _NOT_A_BUILDER
           for st in steps):
        return []
    at, closure = boxes[0]
    return [Finding(
        "D2",
        f"design_intent.signature promises a lip, and nothing in the plan "
        f"builds one: step {at + 1}'s [enclosure] is closed with {closure}, "
        f"which hangs no ring under the lid, and no other step makes it. "
        f"Closure lip builds that ring (and then no screws); otherwise name a "
        f"signature a step really builds.",
        blocking=True)]


def _signature_findings(intent: dict, plan: dict) -> list[Finding]:
    """The one field that asks for a design rather than a description.

    Every other prose field can be satisfied by describing the GENERIC member
    of the family and be entirely correct doing it: a mug that tapers, that
    stands up, whose organising idea is one continuous revolve, whose edges are
    filleted. Nothing in that is wrong and nothing in it is a design decision,
    and 58 logged runs of exactly that is what this whole file was built on top
    of without ever asking for more.

    So `signature` asks for one considered detail and three things are checked
    about it, in order of how fundamental they are. ONE finding, never a pile:
    a missing signature has no number and names nothing, and reporting all
    three would bury the fix under its own symptoms — the rule `check_plan`
    already follows for a malformed intent.

    THE LAST CHECK IS THE ONE WORTH HAVING. A signature that is present,
    dimensioned and absent from every step is the failure this system actually
    makes: the sentence goes in the intent, the number goes in nobody's step,
    the builder builds the generic object, and every measured check downstream
    passes it — because they all measure whether the part is CORRECT, and it
    is.

    TWO INDEPENDENT SIGNALS, AND BOTH HAVE TO BE ABSENT. The words, matched
    generously (`_shares_a_word`), and the NUMBERS — which are the exact half:
    a signature promising "8 flutes 1.5 deep" beside a plan whose steps and
    parameters state neither 8 nor 1.5 did not carry its dimension into the
    build, and that is arithmetic rather than reading. Requiring both to fail
    is what makes this safe to block on: either alone fires on ordinary
    coincidence in the other direction (every vessel plan says "rim"
    somewhere; 12 and 2 turn up in every parameter list), and a signature
    sharing neither a word nor a number with the plan that is supposed to
    build it is not a subtle mismatch.

    MEASURED BEFORE SHIPPING, which is what settled it as blocking. No logged
    plan carries a `signature` — the field is new, and all 37 produce the
    missing-signature finding above, which is the whole point and not a
    measurement of anything. So the unbuilt condition was driven over the four
    prose fields that DO exist instead: `key_move`, `archetype`, `stance` and
    `finishing`, each of them a planner's own description of the part its own
    steps build, so a finding on one is this check misfiring on real prose.
    **148 field/plan pairs across the whole record, 0 fired.** That is the
    standard this file sets for a new check and the only reason a blocking
    tier is defensible on a field with no runs behind it yet.
    """
    text = str(intent.get("signature") or "").strip()

    if not text:
        return [Finding(
            "D2",
            "design_intent.signature is missing. It is the field that names the "
            "ONE considered detail making this object better than the generic "
            "member of its family — the recessed foot ring, the thumb rest, the "
            "grip flutes, the cut-down front. Every other field can be answered "
            "correctly by describing any object of this kind, so a plan without "
            "this one is a plan for the generic object. Name a feature, give its "
            "size, say what it is for, and build it in a step.",
            blocking=True)]

    if _ABDICATION.match(text):
        return [Finding(
            "D2",
            f"design_intent.signature is {text!r} — a refusal rather than a "
            f"decision. There is no object so plain that nothing about it could "
            f"be made better: a 20 mm cube can have a chamfer on one edge only, "
            f"so it always sits the same way up. Name a feature, its size, and "
            f"what it is for.",
            blocking=True)]

    if not _HAS_NUMBER.search(text):
        return [Finding(
            "D2",
            f"design_intent.signature carries no number: {text!r}. A signature "
            f"is a feature with a size on it, and the size is what proves it was "
            f"decided for THIS part rather than admired in the abstract — "
            f"'a comfortable grip' is a wish, 'a 12 mm wide grip band recessed "
            f"1.5, at mid-height' is a thing that can be built and measured. "
            f"State the dimension.",
            blocking=True)]

    # The build is the steps plus the parameters they draw on: a signature's
    # dimension is as legitimately carried by `flute_depth = 1.5` as by the
    # step that cuts it.
    # json.dumps rather than `_parameters`, which yields (name, value) pairs
    # and drops the descriptions — where a planner most often states what a
    # dimension is FOR, and so where a signature's own words most often are.
    # Serialised whatever the shape, because a malformed `parameters` is
    # somebody else's finding and must not make this one speak wrongly.
    build_text = "\n".join([_steps_text(plan),
                            json.dumps((plan or {}).get("parameters"),
                                       default=str)])

    promised = _content_words(text)
    built = _content_words(build_text)
    if promised and built and _shares_a_word(promised, built):
        return []
    if _numbers(text) & _numbers(build_text):
        return []
    if not promised and not _numbers(text):                  # nothing to look for
        return []

    return [Finding(
        "D2",
        f"design_intent.signature promises {text!r}, and this plan builds no "
        f"part of it: not one word of that sentence and not one of its numbers "
        f"appears in any step or parameter. The steps are what gets built, so as "
        f"written the signature is a sentence and the part is the generic one — "
        f"which will then pass every measured check downstream, because those "
        f"measure whether the part is CORRECT and it will be. Add the step that "
        f"makes this feature, stating its dimensions the way the step will state "
        f"them, or write a signature you are actually going to build.",
        blocking=True)]


# ═══════════════════════════════════════════════════════════════════════════
# design_intent.function — does the part DO its job, argued in directions
# ═══════════════════════════════════════════════════════════════════════════
#
# Every other measured rule here sizes a form: a space, a wall, a member, a
# proportion. None asks what the part is FOR, so a plan could satisfy all of
# them and be an object that does not work — a holder with both ends open and
# nothing to keep its contents in is a correctly proportioned, correctly walled,
# correctly finished slot. `fusion_selftest`-style execution cannot see it
# either: the bodies, the genus, the footprint and the envelope read the same
# for a pocket that holds a thing and a tunnel that lets it fall through.
#
# So the plan is made to ARGUE it, in the one vocabulary a part has that does
# not depend on what it is: directions. An article can only leave a part in six
# ways, ±X ±Y ±Z of the part's own axes. A part that holds something has to
# close every one of them but at most one, and the one left open has to be
# either straight up (gravity keeps the article in) or carry something that
# stops it leaving when the part is tilted or knocked. That is arithmetic over
# what the planner DECLARED, so it can be certain — it never guesses what an
# object is — and it is deliberately not worded for any one object.
#
# WHAT IT CANNOT DO, and the limit is stated rather than hidden: a planner that
# declares `mode: none` for a part that holds something walks straight past it.
# The declaration is checked for consistency with itself and nothing else; the
# reviewer is told to check the mode against the brief (DESIGN_DEFECTS, D3),
# and that part is a judgement.

FUNCTION_MODES = ("encloses", "supports", "none")

_DIRECTION = re.compile(r"(?<![A-Za-z0-9])([+\-−–—])\s?([XYZxyz])(?![A-Za-z0-9])")
#: Words that stand for the four lateral directions at once. A revolved vessel
#: has one wall that is all of ±X ±Y, and a plan has to be able to say so.
_LATERAL = re.compile(
    r"\b(?:sides?|lateral|radial(?:ly)?|around|perimeter|circumference)\b", re.I)
_ALL_DIRECTIONS = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
_OPPOSITE = {"+X": "-X", "-X": "+X", "+Y": "-Y", "-Y": "+Y",
             "+Z": "-Z", "-Z": "+Z"}
_ANY_DOWN = re.compile(
    r"^\s*(?:any|anything|varies|variable|none|n/?a|not\s+fixed|carried|worn|"
    r"hand-?held|mounted|whichever)\b", re.I)


def _directions(text, lateral: bool = False) -> set[str]:
    """The ±X ±Y ±Z tokens in *text*.

    *lateral* also reads "sides", "wall all around" and the like as the four
    lateral directions. Only for the keys of `closed_by`, where a revolved
    vessel's one wall has to be sayable in a word: in `access` a stray "the
    open side" would otherwise name four directions at once.
    """
    raw = str(text or "")
    found = {("-" if m.group(1) != "+" else "+") + m.group(2).upper()
             for m in _DIRECTION.finditer(raw)}
    if lateral and _LATERAL.search(raw):
        found |= {"+X", "-X", "+Y", "-Y"}
    return found


#: A field that says "nothing" in the planner's own way: "none", "none — gravity
#: holds it", "n/a", "no". Anchored at the start, because what follows is the
#: planner explaining why, which is not a retainer. `_ABDICATION` is the wrong
#: tool here: it wants the word to be followed by a terminator, and "none —
#: gravity holds it" is exactly the sentence this has to recognise.
_NOTHING_HELD = re.compile(
    r"^\s*(?:none|nothing|nil|n/?a|no\b|not\s+applicable|[-—–]+\s*$)", re.I)


def _through_axis(raw) -> str | None:
    m = re.match(r"^\s*([XYZxyz])\b", str(raw or ""))
    return m.group(1).upper() if m else None


#: Total slack a rigid article needs in a cavity it is pushed into, per axis.
#: ASSEMBLY_FIT's press fit is 0.1 mm per SIDE; below that nothing goes in.
ARTICLE_MIN_CLEARANCE_MM = 0.2
#: Slack past which an article rattles instead of sitting: more than this many
#: millimetres AND more than a quarter of the article's own size on that axis.
ARTICLE_LOOSE_MM = 3.0
#: Share of the article's length along the opening that has to go INTO the
#: part for it to count as held rather than balanced in the mouth.
ARTICLE_MIN_INSERTION = 0.25

#: How much of a held article must stand proud of the mouth for a hand to take
#: it out again with no other help — MECHANISM_METHODS line 6, "LET IT OUT
#: AGAIN". Below this the plan has to cut a way in for a finger.
RELEASE_MIN_PROUD_MM = 6.0

#: A notch at the mouth that a fingertip can reach the article through —
#: MECHANISM_METHODS line 6 again: at least 12 mm wide and 4 mm deep.
RELEASE_NOTCH_WIDTH_MM = 12.0
RELEASE_NOTCH_DEPTH_MM = 4.0
#: The largest lip a `[fitted_case]` can be peeled back over to let its
#: article out. A rim this narrow flexes; a wider one is a wall the article
#: is shut behind, and then it needs the notch like any other pocket.
FITTED_SNAP_LIP_MM = 3.0

#: Words in a step or a parameter that name a way for a finger to reach an
#: article that does not stand proud. Matched in the BUILD (steps and
#: parameters) and never in the function prose: "removed with two fingers" in
#: `job` is the claim being checked, not a feature that delivers it.
_RELEASE_WORDS = re.compile(
    r"notch|finger|thumb|scoop|cut-?out|push[- ]?(?:hole|through|out)|"
    r"eject|pull[- ]?tab|ribbon|lever|slot (?:in|through) the (?:side|wall)|"
    r"grip (?:cut|recess|notch|slot)", re.I)

#: An article that is INSTALLED rather than taken in and out by hand — a
#: magnet, a nut, a bearing, a threaded insert — sits flush on purpose.
_INSTALLED_ARTICLE = re.compile(
    r"magnet|\bnut\b|bearing|insert|bushing|glued|permanent|press[- ]?fit",
    re.I)

#: A lid or cover over the mouth: the article comes out when that is removed,
#: by its edges or its connectors, and a case is not the place for a notch.
_COVERED_MOUTH = re.compile(r"\[(?:enclosure|hinge)\]|\blid\b|\bcover\b",
                            re.I)

_DIM_SPLIT = re.compile(r"\s*(?:x|×|by|\*)\s*", re.I)
_DIMS_IN_TEXT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:x|×|by)\s*(\d+(?:\.\d+)?)\s*(?:mm)?"
    r"\s*(?:x|×|by)\s*(\d+(?:\.\d+)?)", re.I)


def _three_dims(raw) -> list[float] | None:
    """Three positive sizes from a list or from "A x B x C"; else None."""
    if isinstance(raw, (list, tuple)):
        vals = [_number(v) for v in raw]
    elif isinstance(raw, str):
        vals = [_number(v) for v in _DIM_SPLIT.split(raw.replace("mm", " ").strip())]
    else:
        return None
    if len(vals) != 3 or any(v is None or v <= 0 for v in vals):
        return None
    return [float(v) for v in vals]


#: Total clearance a slip fit adds to each cross-section side (ASSEMBLY_FIT:
#: 0.2 per side), and the share of the article's length a held article should
#: sit inside.
ARTICLE_SLIP_CLEARANCE_MM = 0.4
ARTICLE_WORKING_INSERTION = 0.4


def cavity_hint(article: list[float], access: str, lidded: bool = False) -> str:
    """Numbers that WOULD fit, for a finding to hand back instead of a refusal.

    A finding that only says "this does not fit" sends the planner away to
    guess again, and a guess is how a plan reaches its third round. The
    arithmetic that rejected the plan is the same arithmetic that can write the
    answer, so it is attached to the rejection: stand the article's longest
    side along the opening (the smallest cross-section, the most held), add the
    slip clearance to the other two, and take the working insertion depth.
    Pure arithmetic over the declared article, and not about any one object.
    """
    a = sorted(article)
    if lidded:
        # A case, not a holder: the WHOLE article goes in, lying flat under
        # the lid. 20261011_214700 was told to stand a Pi 5 on its edge with
        # 40% of it inside — the holder's answer — for a box with a lid.
        big, mid, small = (v + ARTICLE_SLIP_CLEARANCE_MM for v in reversed(a))
        return (f"A workable cavity for an article this box closes a lid over: "
                f"{big:g} x {mid:g} mm across (either way round, in the two "
                f"axes other than {access[1]}) and at least {small:g} mm deep "
                f"along {access[1]} — the whole article inside, lying flat, a "
                f"slip fit ({ARTICLE_SLIP_CLEARANCE_MM:g} mm in total) round "
                f"every side. Whatever it stands on (posts, a ledge) adds to "
                f"the depth; add a wall round that for the envelope.")
    cross = (a[0] + ARTICLE_SLIP_CLEARANCE_MM, a[1] + ARTICLE_SLIP_CLEARANCE_MM)
    depth = math.ceil(ARTICLE_WORKING_INSERTION * a[2] * 2) / 2
    return (f"A workable cavity: {cross[0]:g} x {cross[1]:g} mm across (either "
            f"way round, in the two axes other than {access[1]}) and "
            f"{depth:g} mm deep along {access[1]} — the article's longest side "
            f"({a[2]:g} mm) stood along the opening, a slip fit "
            f"({ARTICLE_SLIP_CLEARANCE_MM:g} mm in total) round the other two, "
            f"and {ARTICLE_WORKING_INSERTION:.0%} of its length inside. Add a "
            f"wall round that for the envelope.")


_POCKET_STEP = re.compile(r"\[(?:cut_pocket|clear_void)\]")
_SIDE_BODY = re.compile(r"\[(?:extrude_rectangle|enclosure)\]")


def _axis_value(step: str, axis: str, params: dict) -> float | None:
    """A step's X or Y, from its centre tuple or a named "X = ..."."""
    parts = _centre_parts(step)
    if parts and len(parts) >= 2:
        return _plan_value(parts["xy".index(axis)], params)
    tup = re.search(r"\bcent(?:re|er)(?:ed)?\s*(?:at)?\s*\(([^()]*)\)", step, re.I)
    if tup:
        bits = _top_level_split(tup.group(1))
        if len(bits) >= 2:
            return _plan_value(bits["xy".index(axis)], params)
    hit = re.search(rf"\b{axis}\s*=\s*([^,;)]+)", step, re.I)
    return _plan_value(hit.group(1).split("=")[-1], params) if hit else None


def _notch_reach_findings(plan: dict) -> list[Finding]:
    """Each sunk pocket of a holder, against the notch that has to reach it.

    20261012_035555, "an sd card holder for 4 full-size sd cards": four
    pockets in a row along Y, each 2.5 deep for a 2.1 mm card, and a finger
    notch for each — all four cut through the -Y and +Y END faces. A notch
    through an outer face opens only the pocket nearest that face; the two
    meant for the inner pockets had to cut through an outer pocket and the
    wall beyond it, mostly air, and the kernel refused them ("the pocket
    removed only 182.4 mm3 of the 528.0 it"). They were set aside, and the
    finished holder kept two of its four cards in pockets nothing can get
    them out of, while the release check passed the plan for naming notches.

    Blocking, for two or more pockets cut into one body, when an article
    sunk in them (standing less than `RELEASE_MIN_PROUD_MM` proud) has a
    pocket that no notch reaches. The finding names the outer walls that
    pocket does border, where its notch can go.
    """
    intent = plan.get("design_intent") if isinstance(plan, dict) else None
    fn = intent.get("function") if isinstance(intent, dict) else None
    article = _three_dims(fn.get("article_mm")) if isinstance(fn, dict) else None
    raw = plan.get("steps") if isinstance(plan, dict) else None
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    if article is None or not steps:
        return []
    params = _plan_params(plan)
    body = next((st for st in steps if _SIDE_BODY.search(st)), None)
    if body is None:
        return []
    size = [_plan_value(m.group(1), params) if (m := re.search(
        rf"\b{k}(?:_mm)?\s*[=:]?\s*([\w.+\-*/()]+)", body, re.I)) else None
        for k in ("length", "width")]
    if None in size:
        return []
    pockets = []
    for n, st in enumerate(steps, 1):
        if not _POCKET_STEP.search(st) or _RELEASE_WORDS.search(st):
            continue
        x, y = _axis_value(st, "x", params), _axis_value(st, "y", params)
        ln, wd, dp = (_plan_value((_size_expr(st, w) or "").rstrip(".,; "), params)
                      for w in ("length", "width", "depth"))
        if None in (x, y, ln, wd, dp):
            continue
        pockets.append({"step": n, "x": x, "y": y, "lx": ln / 2.0, "ly": wd / 2.0,
                        "depth": dp, "reached": []})
    if len(pockets) < 2:
        return []
    thin = min(article)
    if thin - min(p["depth"] for p in pockets) >= RELEASE_MIN_PROUD_MM:
        return []                     # the article stands proud enough to grip
    notches = []
    for n, st in enumerate(steps, 1):
        if fusion_actions.step_action(st) not in ("face_pocket", "slot_cut") \
                or not _RELEASE_WORDS.search(st):
            continue
        face = _OPENING_FACE.search(st)
        if not face:
            continue
        word = next(g for g in face.groups() if g).lower()
        key = _FACE_AXIS.get(word, word)
        along = "x" if key[1] == "y" else "y"
        a = _axis_value(st, along, params)
        if a is None:
            continue
        notches.append((n, key, along, a))
    if not notches:
        return []                     # `_release_findings` says there is none
    for n, key, along, a in notches:
        normal, sign = key[1], (1 if key[0] == "+" else -1)
        span = "lx" if along == "x" else "ly"
        under = [p for p in pockets if abs(p[along] - a) <= p[span]]
        if under:
            near = max(under, key=lambda p: sign * p[normal])
            near["reached"].append(n)

    def faces_of(p):
        out = []
        for key in ("-x", "+x", "-y", "+y"):
            normal, sign = key[1], (1 if key[0] == "+" else -1)
            along = "y" if normal == "x" else "x"
            span = "ly" if along == "y" else "lx"
            between = [q for q in pockets if q["step"] != p["step"]
                       and abs(q[along] - p[along]) < q[span] + p[span]
                       and sign * (q[normal] - p[normal]) > 0]
            if not between:
                out.append(key.upper())
        return out

    lost = [p for p in pockets if not p["reached"]]
    if not lost:
        return []
    by = ", ".join(f"step {n} through {k.upper()}" for n, k, _a, _v in notches)
    where = "; ".join(
        f"the pocket of step {p['step']} at ({p['x']:g}, {p['y']:g}) borders "
        f"{' and '.join(faces_of(p)) or 'no outer wall'}" for p in lost)
    return [Finding(
        "D3",
        f"{len(lost)} of the {len(pockets)} pockets cannot be emptied: no "
        f"notch reaches them ({by}). A notch through an outer face opens only "
        f"the pocket nearest that face; one meant for a pocket further in "
        f"cuts through another pocket and the wall beyond it, which is mostly "
        f"air and does not build. Cut each pocket's notch through a wall that "
        f"pocket borders on the outside, centred on that pocket: {where}.",
        blocking=True)]


def _release_findings(fn: dict, plan: dict, holds: str, access: str,
                      length: float, depth: float) -> list[Finding]:
    """Can a hand take the article OUT again? MECHANISM_METHODS line 6.

    THE FIT CHECK ASKED WHETHER IT GOES IN AND NEVER WHETHER IT COMES OUT. An
    SD card holder (20261007_232546) cut a 2.5 mm pocket for a 2.1 mm card:
    the card lay below the top face with nothing to take hold of. An AA
    battery stand (a 2026-10-10 baseline run) sank each 50 mm cell into a
    52 mm hole for a brief that said "pulled out with two fingers". Both
    passed every check here and three review rounds: the article fitted, and
    a part that holds something for good is indistinguishable, on the fit
    alone, from one that holds it for use.

    So when less than `RELEASE_MIN_PROUD_MM` of the article stands proud of
    the mouth, the BUILD has to name a way in for a finger — a notch, a scoop,
    a thumb cut, a push-through hole. Silent for an article that is installed
    rather than handled (a magnet, a nut, an insert), and for a mouth a lid or
    cover closes: the article comes out by its edges once that is off.
    """
    proud = length - depth
    if proud >= RELEASE_MIN_PROUD_MM:
        return []
    if _INSTALLED_ARTICLE.search(" ".join(
            [holds, str(fn.get("retainer") or "")])):
        return []
    build_text = "\n".join([_steps_text(plan),
                            json.dumps((plan or {}).get("parameters"),
                                       default=str)])
    if _COVERED_MOUTH.search(build_text):
        return []
    # A FITTED CASE IS SNAPPED OVER ITS ARTICLE AND PEELED OFF IT. Its lip is
    # a rim of a millimetre or two over the article's front edge, so the
    # article comes out by flexing that rim, as every phone case does; a
    # finger notch through the wall asked for here was what 20261013_212729's
    # planner added to satisfy this, and it is a hole in the side for nothing.
    if any(0 < c["lip"] <= FITTED_SNAP_LIP_MM for c in fitted_cases(plan)):
        return []
    # A NAMED WAY IN HAS TO REACH THE ARTICLE. The battery stand above named
    # one — a 0.5 mm counterbore "for easy finger grip" — and a word test
    # passed it. A fingertip has to get RELEASE_NOTCH_DEPTH_MM below the
    # article's top, so the feature's largest stated size must at least reach
    # that far below the mouth. Read off the parameters and steps that name the
    # feature; a step naming one with no number at all is taken at its word.
    reach = max(RELEASE_NOTCH_DEPTH_MM, -proud + RELEASE_NOTCH_DEPTH_MM)
    params = [q for q in ((plan or {}).get("parameters") or [])
              if isinstance(q, dict)]
    values = {str(q.get("name")): _number(q.get("value_mm")) for q in params}
    sizes: list[float] = []
    unsized = False
    for q in params:
        if _RELEASE_WORDS.search(f"{q.get('name')} {q.get('description')}"):
            v = _number(q.get("value_mm"))
            if v:
                sizes.append(v)
    raw_steps = (plan or {}).get("steps")
    for step in (raw_steps if isinstance(raw_steps, list) else [raw_steps]):
        text = re.sub(r"^\s*\d+[.)]\s*", "", str(step or ""))  # its number
        if not _RELEASE_WORDS.search(text):
            continue
        named = [values[n] for n in values if n and n in text and values[n]]
        numbers = sorted(_numbers(text)) + named
        sizes += numbers
        unsized = unsized or not numbers
    if unsized or (sizes and max(sizes) >= reach):
        return []
    shallower = length - RELEASE_MIN_PROUD_MM
    stands = (f"stands only {proud:g} mm proud of the mouth" if proud > 0 else
              "sits flush with the mouth" if proud == 0 else
              f"sits {-proud:g} mm BELOW the mouth")
    named = (f"the finger feature this plan names reaches at most "
             f"{max(sizes):g} mm, short of the {reach:g} mm below the mouth "
             f"a fingertip needs to get under the article's top"
             if sizes else "no step builds a way for a finger to reach it")
    notch = (f"cut a finger notch through the wall at the mouth, at least "
             f"{RELEASE_NOTCH_WIDTH_MM:g} mm wide and reaching "
             f"{RELEASE_NOTCH_DEPTH_MM:g} mm below the top of the article, in "
             f"its own step ([extrude_rectangle] with operation cut, or a "
             f"[face_pocket] on the side face).")
    if shallower <= 0:
        # A 2.1 mm SD card cannot stand 6 mm proud of anything: the shallower
        # pocket would be -3.9 mm deep, which 20261012's gate told a planner
        # to build. Only the notch reaches it.
        return [Finding(
            "D3",
            f"The {holds} cannot be taken out again: it is {length:g} mm along "
            f"{access[1]} in a cavity {depth:g} mm deep, so it {stands}, and "
            f"{named}. At {length:g} mm it cannot stand "
            f"{RELEASE_MIN_PROUD_MM:g} mm proud and still be held, so "
            + notch, blocking=True)]
    return [Finding(
        "D3",
        f"The {holds} cannot be taken out again: it is {length:g} mm along "
        f"{access[1]} in a cavity {depth:g} mm deep, so it {stands}, and "
        f"{named}. Either make the cavity "
        f"no deeper than {shallower:g} mm, so {RELEASE_MIN_PROUD_MM:g} mm "
        f"stands proud to grip (this holds even where the spec states a "
        f"deeper pocket — a sunk article fails the brief), or cut a finger "
        f"notch through the wall at the mouth, at least "
        f"{RELEASE_NOTCH_WIDTH_MM:g} mm wide and reaching "
        f"{RELEASE_NOTCH_DEPTH_MM:g} mm below the top of the article, in its "
        f"own step ([extrude_rectangle] with operation cut, or a "
        f"[face_pocket] on the side face).",
        blocking=True)]


def _article_fit_findings(fn: dict, intent: dict, plan: dict, holds: str,
                          access: str, through: bool,
                          shortest: float | None = None) -> list[Finding]:
    """Does the article actually go into the cavity the plan builds for it?

    The direction check asks whether the article can leave; this asks whether
    it can be there at all, and whether the plan builds the space it declared.
    A part can close five directions perfectly and have a slot a millimetre
    narrower than the article, or loose enough to rattle, or a cavity wider
    than the whole part. Nothing else measured any of that.

    ONLY WHAT THE PLAN STATED IS JUDGED. The article's three sizes come from
    `article_mm`, or from an "A x B x C" in `holds`; with neither the check is
    silent, because a liquid, a hand or an unsized article has nothing to fit.
    That is the stated limit: an article with no size is not checked.

    The article's orientation is not declared, so the fit is the exact test for
    an axis-aligned box in a box: SOME orientation puts one of its sizes along
    the opening and the other two inside the cavity's cross-section, each with
    room to spare. The depth along the opening is not demanded (a pen stands
    out of its cup), only that a useful share goes in.
    """
    article = _three_dims(fn.get("article_mm"))
    if article is None:
        found = _DIMS_IN_TEXT.search(holds)
        article = [float(g) for g in found.groups()] if found else None
    if article is None or through:      # unsized, or runs THROUGH the part
        return []
    mm = lambda v: " x ".join(f"{d:g}" for d in v)         # noqa: E731
    # A box with a lid over the article — `[enclosure]` — holds ALL of it.
    # "encloses" alone does not say so: a pen cup and a key-tag holder
    # enclose too, and hold a share.
    raw_steps = plan.get("steps") if isinstance(plan, dict) else None
    lidded = any("[enclosure]" in str(st) for st in raw_steps or [])
    hint = cavity_hint(article, access, lidded)
    raw_cavity = fn.get("cavity_mm")
    cavity = _three_dims(raw_cavity)
    if cavity is None:
        return [Finding(
            "D3",
            f"design_intent.function holds a {holds!r} sized {mm(article)} mm "
            f"and gives no readable `cavity_mm`. State the space it sits in as "
            f"three sizes in the PART's own axes, X x Y x Z in mm (got "
            f"{raw_cavity!r}), so the fit can be checked: the article's size "
            f"is what the part is sized from. {hint}",
            blocking=True)]

    findings: list[Finding] = []
    axis = "XYZ".index(access[1])
    cross = sorted(c for i, c in enumerate(cavity) if i != axis)
    depth = cavity[axis]

    # ONLY ORIENTATIONS THAT HOLD IT. A 2026-10-10 SD card holder cut a
    # 31.6 x 23.6 x 2.1 cavity for a 32 x 24 x 2.1 card, and this passed it by
    # standing the card ON END — the one orientation its cross-section fits —
    # in a pocket 2.1 deep, 6% of it inside. An orientation that puts less than
    # `ARTICLE_MIN_INSERTION` of the article in the cavity is not how the part
    # holds it, so it is only considered when no orientation does.
    holding = [i for i in range(3)
               if depth >= ARTICLE_MIN_INSERTION * article[i]] or [0, 1, 2]
    best = None                                   # (rank, slack, i)
    for i in holding:
        rest = sorted(a for j, a in enumerate(article) if j != i)
        if all(c >= a + ARTICLE_MIN_CLEARANCE_MM for c, a in zip(cross, rest)):
            slack = sum(c - a for c, a in zip(cross, rest))
            # Under a lid, a way round that leaves it all inside comes first.
            rank = 0 if not lidded or depth >= article[i] else 1
            if best is None or (rank, slack) < best[:2]:
                best = (rank, slack, i)
    if lidded and (best is None or best[0] == 1):
        # Under a lid ALL of it has to go in, and no way round does.
        small, mid, big = sorted(article)
        findings.append(Finding(
            "D3",
            f"The {holds} ({mm(article)} mm) does not fit under the lid any "
            f"way round: the cavity is {cross[0]:g} x {cross[1]:g} mm across "
            f"and {depth:g} mm deep along {access[1]}. Lying flat it needs at "
            f"least {big + ARTICLE_MIN_CLEARANCE_MM:g} x "
            f"{mid + ARTICLE_MIN_CLEARANCE_MM:g} mm across and {small:g} mm "
            f"deep, and the lid cannot close over less. {hint}",
            blocking=True))
    elif best is None:
        # The smallest cross-section among the orientations that HOLD it —
        # which, for a card in a shallow pocket, is the card lying flat.
        narrowest = min((sorted(a for j, a in enumerate(article) if j != i)
                         for i in holding), key=lambda pair: pair[0] * pair[1])
        findings.append(Finding(
            "D3",
            f"The {holds} ({mm(article)} mm) cannot go into the cavity in any "
            f"way that holds it: through the {access} opening the cavity is "
            f"{cross[0]:g} x {cross[1]:g} mm and {depth:g} deep, and the "
            f"article's cross-section that way is {narrowest[0]:g} x "
            f"{narrowest[1]:g} mm, which needs at least "
            f"{narrowest[0] + ARTICLE_MIN_CLEARANCE_MM:g} x "
            f"{narrowest[1] + ARTICLE_MIN_CLEARANCE_MM:g} mm with the "
            f"{ARTICLE_MIN_CLEARANCE_MM:g} mm total a press fit takes. Make "
            f"the cavity larger than the article it holds, or declare the "
            f"article's real size. {hint}",
            blocking=True))
    else:
        _, _, i = best
        rest = sorted(a for j, a in enumerate(article) if j != i)
        loose = [(c, a) for c, a in zip(cross, rest)
                 if c - a > ARTICLE_LOOSE_MM and c - a > 0.25 * a]
        if loose:
            c, a = loose[0]
            findings.append(Finding(
                "D3",
                f"The cavity is {c - a:g} mm wider than the {holds} on one side "
                f"of its cross-section ({c:g} against {a:g} mm). That is loose "
                f"enough to rattle and to let it tip out: size the cavity to "
                f"the article plus the clearance a slip fit takes, or name a "
                f"retainer that takes up the slack. "
                f"{hint}", blocking=False))
        length = article[i]
        # THE SHORTEST REAL ONE HAS TO STAND PROUD, not the size the cavity
        # is cut to take. Five USB drives "at most 3 in long" had 70 mm
        # pockets; a 55 mm drive sank 15 mm under the rim (20261012_105938).
        grip = (shortest if shortest and article[i] == max(article)
                and shortest < article[i] else article[i])
        findings += _release_findings(fn, plan, holds, access, grip, depth)
        if not lidded and depth < ARTICLE_MIN_INSERTION * length:
            findings.append(Finding(
                "D3",
                f"Only {depth:g} mm of the {length:g} mm {holds} goes into the "
                f"cavity (under {ARTICLE_MIN_INSERTION:.0%} of its length): it "
                f"is balanced in the mouth rather than held. Deepen the "
                f"cavity, or say how else it is kept. "
                f"{hint}", blocking=False))

    # The cavity has to fit INSIDE the part, with a wall round it.
    env = intent.get("envelope_mm")
    box = ([_number(env.get(k)) for k in ("width", "depth", "height")]
           if isinstance(env, dict) else [])
    if len(box) == 3 and all(v and v > 0 for v in box):
        over = [f"{'XYZ'[i]}: cavity {cavity[i]:g} + "
                f"{(1 if i == axis else 2) * MIN_WALL:g} of wall > {box[i]:g}"
                for i in range(3)
                if cavity[i] + (1 if i == axis else 2) * MIN_WALL > box[i]]
        if over:
            findings.append(Finding(
                "D3",
                "The declared cavity does not fit inside the declared envelope "
                "with a wall round it (" + "; ".join(over) + "). One of "
                "`cavity_mm` and `envelope_mm` is wrong, and the part cannot be "
                "built with both.", blocking=True))

    # The plan has to BUILD the space it declared.
    build_text = "\n".join([_steps_text(plan),
                            json.dumps((plan or {}).get("parameters"),
                                       default=str)])
    stated = _numbers(build_text)
    # A [fitted_case] derives its cavity from the article it is given, so the
    # cavity's numbers are what the step BUILDS whether or not it writes them.
    fitted = fitted_cases(plan)
    for case in fitted:
        stated = list(stated) + [round(v, 2) for v in case["cavity"]]
    present = [c for c in cavity
               if c in stated or any(abs(c - v) <= 0.05 for v in stated)]
    if fitted and len(set(present)) < len(set(cavity)):
        built = fitted[0]["cavity"]
        findings.append(Finding(
            "D3",
            f"design_intent.function.cavity_mm is {mm(cavity)} mm, but the "
            f"[fitted_case] step builds a cavity of "
            f"{mm([round(v, 2) for v in built])} mm (the article plus "
            f"clearance_mm a side and over it). State the cavity it builds, "
            f"or change the article or clearance the step is given.",
            blocking=True))
    elif not present:
        findings.append(Finding(
            "D3",
            f"design_intent.function.cavity_mm is {mm(cavity)} mm and not one "
            f"of those numbers appears in any step or parameter, so as written "
            f"nothing builds the space the {holds} goes into. State the "
            f"cavity's dimensions in the step that cuts it, and as parameters.",
            blocking=True))
    elif len(set(present)) < len(set(cavity)):
        missing = sorted(set(cavity) - set(present))
        findings.append(Finding(
            "D3",
            "design_intent.function.cavity_mm gives "
            + ", ".join(f"{m:g}" for m in missing)
            + " mm that no step or parameter states. If a step builds it as "
              "an expression, ignore this; if not, the cavity is not the size "
              "the fit was checked at.", blocking=False))
    return findings


#: A retainer that is a LIP: something standing over the article's edge.
_LIP_RETAINER = re.compile(r"\b(?:lip|bezel|overhang\w*|flange|ledge|rim|"
                           r"shoulder|hook|catch)\b", re.I)
#: The least a lip must stand over the article's edge, per side. Under this it
#: is a scratch on the wall, not a stop.
MOUTH_OVERHANG_MM = 0.5


def _mouth_findings(fn: dict, access: str | None, retainer: str) -> list[Finding]:
    """A lip that overhangs nothing: the mouth is as big as the article.

    20261013's iPhone case named a 0.5 mm LIP as what kept the phone in, and
    built it as a raised ring standing on the outside of a screen opening cut
    exactly as large as the cavity. Nothing stood over the phone's edge, so the
    phone fell out of the front the moment the case was turned over — and a
    plan reads fine in words, since every word of it ("lip", "0.5") was built.
    `mouth_mm` is the size of the opening at the access face; a lip is a
    mouth smaller than the article by the lip's own overhang, per side, on every
    edge it holds. Judged only when the retainer names a lip and the plan is
    one that needs a retainer (`down` any, an opening that does not face up, or
    an article the spec says is carried).
    """
    if not _LIP_RETAINER.search(retainer) or _NOTHING_HELD.match(retainer.strip()):
        return []
    cavity = fn.get("cavity_mm")
    cav = [_number(v) for v in cavity] if isinstance(cavity, list) else []
    mouth_raw = fn.get("mouth_mm")
    mouth = ([_number(v) for v in mouth_raw]
             if isinstance(mouth_raw, list) else [])
    if len(cav) != 3 or None in cav or access is None:
        return []
    lateral = [c for c, a in zip(cav, "XYZ") if a != access[1]]
    if len(mouth) != 2 or None in mouth or min(mouth) <= 0:
        return [Finding(
            "D3",
            f"design_intent.function.retainer is a lip ({retainer.strip()!r}) "
            f"and `mouth_mm` is not stated. A lip is the difference between "
            f"the opening and the article: state `mouth_mm`, the size [a, b] "
            f"of the opening at the {access} face in the part's own axes "
            f"(across X and Y, or X and Z, whichever are not {access[1]}), "
            f"so the harness can check that something stands over the "
            f"article's edge.", blocking=True)]
    over = [(c - m) / 2.0 for c, m in zip(lateral, mouth)]
    if max(over) < MOUTH_OVERHANG_MM:
        return [Finding(
            "D3",
            f"The retainer is a lip, and the mouth is {mouth[0]:g} x "
            f"{mouth[1]:g} mm against a cavity {lateral[0]:g} x {lateral[1]:g} "
            f"mm: it overhangs the article by {max(over):g} mm a side, so "
            f"nothing stands over its edge and the article leaves through the "
            f"mouth as freely as it went in. A lip is a mouth SMALLER than the "
            f"cavity — by at least {MOUTH_OVERHANG_MM:g} mm on each edge it "
            f"holds. Narrow the opening so the wall's own rim overhangs the "
            f"article (a ring added OUTSIDE an opening as large as the "
            f"cavity overhangs nothing), and say how the article gets past it: "
            f"a flexible wall that springs over, a second piece, or an end "
            f"it slides in through.", blocking=True)]
    return []


def _spec_carried(requirements) -> bool:
    """Whether the spec says the article travels in the part: carried, worn, held.

    DECLARED, never inferred from the part's name: `article.carried` is the
    requirements stage's own answer (a phone in a case, glasses in a sleeve —
    true; a pen in a cup, a screw in a bench tray — false). Gravity keeps an
    article in a part that stays where it is used. It keeps nothing in a part
    that is picked up, pocketed or swung with the article inside it.
    """
    art = (requirements or {}).get("article") if isinstance(
        requirements, dict) else None
    flag = art.get("carried") if isinstance(art, dict) else None
    return flag is True or str(flag).strip().lower() in ("true", "yes", "carried")


def _function_findings(intent: dict, plan: dict,
                       shortest: float | None = None,
                       carried: bool = False) -> list[Finding]:
    """Check what the part says it holds against how it says it holds it.

    ONE FINDING PER KIND OF PROBLEM, never a pile, and the structural ones come
    first and stop the rest: a field that cannot be read has no direction to
    reason about, and reporting its downstream symptoms as well would bury the
    fix under them — the rule `_signature_findings` already follows.

    Blocking throughout, on `_signature_findings`' footing: every one of these is
    the plan contradicting ITS OWN declaration, or declining to make it, and
    neither is a matter of taste. What keeps it from reporting a fault in a
    correct plan is that it judges only what was declared and never infers an
    object's purpose: a mug, a hook, a coaster and a cable clip each have a
    declaration that passes.
    """
    raw = intent.get("function")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return [Finding(
            "D3",
            "design_intent.function is missing. It is where the plan says what "
            "the part HOLDS and how: every other field describes the form, and "
            "a form can be correct on every number and still not do its job — a "
            "holder open at both ends passes every measured check there is. "
            "State `holds` (the article, or none), `mode` (encloses | supports | "
            "none), and for a part that holds something `access`, `down` and "
            "`closed_by`, as the output protocol shows.",
            blocking=True)]
    if not isinstance(raw, dict):
        return [Finding(
            "D3",
            f"design_intent.function is {type(raw).__name__}, not an object. "
            f"It has to be a JSON object with holds, mode, access, down, "
            f"closed_by and retainer, as the output protocol shows it — in "
            f"this shape none of it can be checked.",
            blocking=True)]

    fn = raw
    mode = str(fn.get("mode") or "").strip().lower()
    holds = str(fn.get("holds") or "").strip()
    nothing = (not holds) or bool(_NOTHING_HELD.match(holds))

    if mode not in FUNCTION_MODES:
        return [Finding(
            "D3",
            f"design_intent.function.mode is {mode!r}. It has to be exactly one "
            f"of: encloses (the article sits INSIDE a slot, pocket, sleeve, "
            f"case or cavity), supports (it rests ON or hangs FROM the part — a "
            f"shelf, stand, hook, tray), or none (the part holds nothing).",
            blocking=True)]
    if mode == "none":
        if not nothing:
            return [Finding(
                "D3",
                f"design_intent.function says the part holds {holds!r} and its "
                f"mode is none. Those cannot both be true: a part that holds an "
                f"article is `encloses` or `supports`, and has to say how it "
                f"keeps it.",
                blocking=True)]
        return []
    if nothing:
        return [Finding(
            "D3",
            f"design_intent.function.mode is {mode} and `holds` names no "
            f"article ({holds or 'empty'!r}). Name what it holds, with its size "
            f"— the article's own dimensions are what the part is sized from — "
            f"or set the mode to none.",
            blocking=True)]

    problems: list[str] = []
    down_raw = str(fn.get("down") or "").strip()
    down_set = _directions(down_raw)
    down = next(iter(down_set)) if len(down_set) == 1 else None
    down_any = down is None and bool(_ANY_DOWN.match(down_raw))
    if down is None and not down_any:
        problems.append(
            f"`down` is {down_raw!r}: say which way gravity pulls while the part "
            f"is in use as one direction of the part's own axes (-Z for a part "
            f"that stands on a table), or 'any' for a part that is carried, "
            f"worn or mounted at an angle")

    closed: set[str] = set()
    closed_by = fn.get("closed_by")
    if not isinstance(closed_by, dict):
        problems.append(
            "`closed_by` has to be an object mapping directions to what closes "
            "them, e.g. {\"-Z\": \"floor, step 2\", \"sides\": \"wall, step 2\"}")
        closed_by = {}
    else:
        for key, what in closed_by.items():
            closed |= _directions(key, lateral=True) | _directions(what)

    access_set = _directions(fn.get("access"))
    access = next(iter(access_set)) if len(access_set) == 1 else None
    if mode == "encloses" and access is None:
        problems.append(
            f"`access` is {str(fn.get('access'))!r}: an enclosing part has ONE "
            f"direction the article goes in and out, named as ±X, ±Y or ±Z of "
            f"the part's own axes")
    if problems:
        return [Finding("D3", "design_intent.function cannot be checked: "
                        + "; ".join(problems) + ".", blocking=True)]

    findings: list[Finding] = []
    exempt: set[str] = set()
    if mode == "encloses":
        axis = _through_axis(fn.get("through"))
        if axis:
            exempt = {f"+{axis}", f"-{axis}"}
        if access in closed:
            findings.append(Finding(
                "D3",
                f"design_intent.function lists {access} as the article's access "
                f"AND as closed. It cannot be both: the access is the one way "
                f"left open, and `closed_by` is for every other direction.",
                blocking=True))
        open_ = [d for d in _ALL_DIRECTIONS
                 if d not in closed and d != access and d not in exempt]
        if open_:
            findings.append(Finding(
                "D3",
                f"As planned, the {holds} can leave by {len(open_)} direction"
                f"{'s' if len(open_) != 1 else ''} the plan never closes "
                f"({', '.join(open_)}) as well as by its access, {access}. A "
                f"part that holds something is open in ONE direction and closed "
                f"in the rest: every direction named here needs a wall, a floor, "
                f"a lip or a stop that actually stops it, listed under "
                f"`closed_by` and built by a step. If the article is longer "
                f"than the part and runs through it (a cable, a pipe, a rod), "
                f"name that axis in `through` instead.",
                blocking=True))
    else:                                          # supports
        if down is not None and down not in closed:
            findings.append(Finding(
                "D3",
                f"The plan says gravity pulls the {holds} toward {down} and "
                f"names nothing on that side holding it up. Something has to "
                f"be under it: list the surface, ledge or hook in `closed_by` "
                f"under {down} and build it in a step.",
                blocking=True))

    # Whether the one open way needs something to keep the article in. Straight
    # up is held by gravity alone; every other opening — sideways, down, or any
    # direction at all for a part nobody knows the orientation of — lets the
    # article slide out the first time the part is tilted or knocked. A part
    # that only SUPPORTS is held by what is under it when its orientation is
    # known, so it needs a retainer only when it is not.
    if mode == "encloses":
        needs_retainer = (down is None or access != _OPPOSITE.get(down)
                          or carried)
    else:
        needs_retainer = down is None
    if needs_retainer:
        retainer = str(fn.get("retainer") or "").strip()
        why = ("the part's orientation is not fixed, so nothing keeps the "
               "article in" if down is None else
               "its opening does not face straight up, so gravity does not "
               "keep the article in" if access != _OPPOSITE.get(down) else
               "the spec says the article is CARRIED in this part (picked up, "
               "pocketed, worn), and gravity keeps nothing in a part that is "
               "moved with the article inside it — `down` is not the way the "
               "part lies on a table, it is \"any\"")
        if not retainer or _NOTHING_HELD.match(retainer):
            findings.append(Finding(
                "D3",
                f"design_intent.function has no retainer, and {why}: the {holds} "
                f"slides out when the part is tilted, knocked, or carried. Name "
                f"what stops it — a detent bump, a lip or snap hook that closes "
                f"over it, a friction fit sized by an interference, a latch, a "
                f"magnet, a closing lid — with its size, and build it in a "
                f"step. (An opening that faces straight up needs none; this "
                f"one does.)",
                blocking=True))
        elif not _HAS_NUMBER.search(retainer):
            findings.append(Finding(
                "D3",
                f"design_intent.function.retainer carries no number: "
                f"{retainer!r}. A retainer is a feature with a size on it — "
                f"'a friction fit' is a wish, 'a 0.15 mm interference on the "
                f"slot walls' or 'a 0.4 mm detent bump at 1 mm from the mouth' "
                f"is something that can be built and measured. State it.",
                blocking=True))
        else:
            build_text = "\n".join([_steps_text(plan),
                                    json.dumps((plan or {}).get("parameters"),
                                               default=str)])
            promised = _content_words(retainer)
            built = _content_words(build_text)
            shares = bool(promised and built and _shares_a_word(promised, built))
            if not shares and not (_numbers(retainer) & _numbers(build_text)):
                findings.append(Finding(
                    "D3",
                    f"design_intent.function.retainer promises {retainer!r}, "
                    f"and this plan builds no part of it: not one word of that "
                    f"sentence and not one of its numbers appears in any step "
                    f"or parameter. The steps are what gets built, so as "
                    f"written nothing keeps the {holds} in. Add the step that "
                    f"makes it, stating its dimensions, or name a retainer you "
                    f"are going to build.",
                    blocking=True))

    if mode == "encloses" and needs_retainer:
        findings += _mouth_findings(fn, access, str(fn.get("retainer") or ""))

    # The fit is judged once the directions are right: a plan that still leaks
    # has the bigger fix to make first, and reporting both buries it.
    if (mode == "encloses" and access is not None
            and not any(f.blocking for f in findings)):
        findings += _article_fit_findings(fn, intent, plan, holds, access,
                                          bool(exempt), shortest)

    # What closes each direction has to be BUILT. Advisory: these entries are
    # mostly the base solid's own walls and floor, which a plan states in
    # whatever words it likes ("shell", "outer skin"), so a vocabulary miss here
    # is far likelier than a missing wall.
    build_text = "\n".join([_steps_text(plan),
                            json.dumps((plan or {}).get("parameters"),
                                       default=str)])
    built = _content_words(build_text)
    unbuilt = []
    for key, what in closed_by.items():
        promised = _content_words(what)
        if (promised and built and not _shares_a_word(promised, built)
                and not (_numbers(what) & _numbers(build_text))):
            unbuilt.append(f"{key}: {what}")
    if unbuilt:
        findings.append(Finding(
            "D3",
            "design_intent.function says these directions are closed by "
            "features no step or parameter mentions: " + "; ".join(unbuilt)
            + ". If a step builds one under another name, ignore this; if "
              "not, the article is not held there.",
            blocking=False))
    return findings


def _meant_to_stand(fam: Family | None, intent: dict) -> bool:
    if fam is not None:
        return fam.stands
    return bool(_STANDS.search(" ".join(
        str(intent.get(k, "")) for k in ("stance", "archetype"))))


# ═══════════════════════════════════════════════════════════════════════════
# check_plan — before the build, where form can still change
# ═══════════════════════════════════════════════════════════════════════════

def check_plan(plan: dict | None, requirements: dict | None = None,
               brief: str | None = None, *,
               evidenced: bool = False) -> list[Finding]:
    """Measure a plan against the design knowledge. Needs no Fusion, no render.

    This is the check the design gate never had. The gate is the only review
    that can redesign rather than patch, and it was handed nothing but prose to
    judge — so the numbers in the plan reached the build unexamined.

    EVERY CHECK THAT CAN STILL RUN, RUNS. This function used to open with
    `if not isinstance(intent, dict): return findings`, which meant a
    `design_intent` arriving in the wrong SHAPE turned the entire measured half
    of the design gate off and returned a clean sheet. Not a narrow failure: a
    plan with a 0.3 mm wall, a 12 mm handle opening, no hollowing step, no
    finishing step and no envelope — five separate blocking findings — comes
    back with zero when its intent is a string instead of an object. The
    reviewer that sees that clean sheet is the one CLAUDE.md records as having
    passed 12 of 12 logged plans, so nothing else would have stopped it either.

    Nothing about `parameters`, `steps` or the spec needs the intent to be
    well-formed, and `check_geometry` has always handled the same shape by
    normalising it (`intent if isinstance(intent, dict) else {}`) rather than
    giving up — so this was an oversight on one side of a pair, not a decision.
    A malformed intent is now itself a blocking finding, and every check that
    does not depend on it still reports.
    """
    findings: list[Finding] = []
    raw_intent = (plan or {}).get("design_intent")
    well_formed = isinstance(raw_intent, dict)
    intent = raw_intent if well_formed else {}

    if well_formed:
        findings += _intent_findings(intent)
        findings += _signature_findings(intent, plan or {})
        findings += _enclosure_lip_promise_findings(intent, plan or {})
        findings += _function_findings(intent, plan or {},
                                       _article_shortest(requirements),
                                       _spec_carried(requirements))
        findings += _article_spec_findings(intent, requirements)
        findings += _frame_findings(plan or {}, intent)
        findings += _enclosure_findings(plan or {})
        findings += _enclosure_redrill_findings(plan or {})
        findings += _enclosure_head_findings(plan or {})
        findings += _enclosure_hand_screws_findings(plan or {}, brief)
        findings += _named_part_findings(plan or {}, brief)
        findings += _device_height_findings(intent, plan or {}, requirements,
                                            brief)
    else:
        # Subsumes both _intent_findings and the missing-envelope finding
        # below: with no object there, neither has anything to read, and three
        # findings for one root cause buries the fix under its own symptoms.
        findings.append(Finding(
            "D9",
            f"design_intent is {type(raw_intent).__name__}, not an object. It "
            f"has to be a JSON object with archetype, stance, key_move, "
            f"finishing and envelope_mm — those five fields are what every "
            f"stage after this one checks the part against, and in this shape "
            f"none of them can be read. Re-emit the plan with design_intent as "
            f"an object, as the output protocol shows it.",
            blocking=True))
    findings += _overlapping_opening_findings(plan or {})
    findings += _notch_reach_findings(plan or {})
    findings += _connector_findings(plan or {}, requirements, brief)
    findings += _device_mount_findings(plan or {})
    findings += _boss_clearance_findings(plan or {})
    findings += _face_position_findings(plan or {})
    findings += _standoff_boss_findings(plan or {})
    findings += _device_fit_findings(plan or {})
    findings += _unsized_box_findings(plan or {})
    findings += _board_case_box_findings(plan or {}, requirements, brief)
    findings += _fitted_case_findings(plan or {}, requirements, brief)
    findings += _corner_radius_findings(plan or {})
    findings += _board_hole_findings(plan or {}, requirements, brief)
    findings += _port_edge_findings(plan or {}, requirements, brief)
    findings += _port_height_findings(plan or {})

    hit = resolve_family(intent.get("archetype"), _spec_part(requirements))
    fam_name, fam = hit if hit else (None, None)
    if well_formed:
        findings += _fidelity_findings(intent, evidenced)
    # WHAT OUTRANKS THE FAMILY TABLE, and the clause that says so. Two things
    # can: a size the user gave, and a real object the harness has actually
    # looked at. Nothing else — a plan simply DECLARING itself a replica
    # changes nothing here, which is what stops the mode being a free escape
    # from every proportion rule in the file.
    #
    # `_dims_pinned` returns the REASON rather than a bool, because the first
    # of those two used to be asserted in words the run could not support: it
    # said "the brief pins the size" about briefs that had never mentioned
    # size. See its own docstring — it now takes the brief and answers whether
    # the USER fixed the size, not whether the spec happens to carry a number.
    authority = ""
    given = _dims_pinned(requirements, brief)
    if given:
        authority = f"{given}, so this is the user's call"
    elif _fidelity(intent) == "replica" and evidenced:
        authority = ("this plan is a REPLICA and the run holds evidence about "
                     "the object itself, which outranks the family table")
    pinned = bool(authority)

    envelope = _envelope(intent)
    if envelope is None:
        if well_formed:
            findings.append(Finding(
                "D9",
                "design_intent.envelope_mm is missing or is not three positive "
                "numbers. Nothing downstream can then measure the built part "
                "against this plan. Declare width, depth and height in mm, in "
                "the orientation the part actually stands in.",
                blocking=True))
    else:
        findings += _envelope_findings(envelope, fam_name, fam, pinned, intent,
                                       authority)

    findings += _step_findings(_steps_text(plan), fam_name, fam)
    findings += _parameters_shape_findings(plan)
    findings += _parameter_findings(plan, fam_name, fam)
    findings += _member_findings(plan)
    findings += _cavity_findings(plan, fam_name, fam, envelope, intent)
    findings += _spec_conflict_findings(plan, requirements)
    findings += _spec_position_findings(plan, requirements)
    findings += _spec_frame_findings(plan, requirements)
    findings += _dropped_requirement_findings(plan, requirements)
    findings += _constraint_findings(plan, requirements, envelope, fam)
    findings += _family_feature_findings(plan, requirements,
                                         fam_name, fam)
    findings += _self_consistency_findings(plan, intent, envelope)
    findings += _action_findings(plan)
    findings += _marker_coverage_findings(plan)
    findings += _clearance_findings(plan)
    findings += _filing_order_findings(plan)
    findings += _joint_order_findings(plan)
    findings += _finish_after_hinge_findings(plan)
    findings += _pivot_findings(plan)
    findings += _gear_train_findings(plan)
    findings += _gear_feature_findings(plan, requirements, brief)
    findings += _joint_limit_sign_findings(plan)
    findings += _move_step_findings(plan)
    findings += _ring_on_square_findings(plan)
    findings += _pocket_reach_findings(plan)
    findings += _slot_reach_findings(plan)
    findings += _through_pocket_findings(plan)
    findings += _wall_window_findings(plan)
    findings += _body_order_findings(plan)
    findings += _mechanism_findings(plan, requirements, brief)
    findings += _asked_closure_findings(plan, requirements, brief)
    return findings


#: Actions that reach their bodies through `root.bRepBodies`, so a body filed
#: into a part is out of their reach. Derived from the catalog rather than
#: listed by hand: an action added later gets this check for free, and one
#: renamed cannot leave a stale name behind here.
def _root_scoped_actions() -> set[str]:
    scoped = set()
    for action in fusion_actions.ACTIONS:
        if action.id in ("make_component", "unfile_component", "joint"):
            continue
        slot = next((s for s in action.slots
                     if s.kind in ("name", "namelist")), None)
        if slot is None:
            continue
        scoped.add(action.id)
    return scoped


def _filing_order_findings(plan: dict | None) -> list[Finding]:
    """A step that modifies a body the plan has already filed into a part.

    FILING IS A ONE-WAY DOOR FOR EVERY OTHER ACTION. 15 of the catalog's
    actions find their body with `root.bRepBodies`, and `make_component` moves
    it out of the root — so a plan that files a part and then fillets, shells
    or cuts one of its bodies has written a step that cannot run. The error it
    gets is `no body named X`, which is FALSE (the body is in the design, just
    inside a component) and whose obvious reading is that the body was never
    built, so the recovery a builder reaches for is to build it again and
    leave a duplicate.

    CAUGHT AT THE GATE, which is the whole point: this costs no agent call and
    no build step, where meeting it in the builder costs a step at the
    measured 50-1000 s plus whatever the duplicate then confuses. That is the
    same argument `_action_findings` makes for checking action ids here.

    TWO BRANCHES, TWO TIERS, and the split is the whole of the tiering here.

    The NAMED branch is BLOCKING: the step quotes a body a specific earlier
    step filed, so there is no inference in it at all — the plan itself says
    which body and which step, and `unfile_component` clears the record
    wholesale, so nothing can make the claim wrong. Replayed over 125 logged
    plans it fires 16 times across 4 runs and every one is a step that cannot
    run. That is the bar this module sets: the defect caught, every correct
    plan silent.

    The INFERRED branch stays ADVISORY, because it reasons from an ABSENCE —
    a geometry step after filing that names no body still in the root — and
    that inference has a measured false positive: 20260911_131053's step 8
    cuts a pocket in 'LipBlank', which IS still in the root, and names it
    without quotes. 7 findings across 3 runs, 1 of them wrong. An absence is
    not evidence, and blocking on it would refuse a correct plan.

    Promoted on 2026-09-12, which is the condition this docstring used to
    state: it read "no logged run has ever built an assembly, so there is no
    observed case behind it", and that stopped being true — PR #177 finished
    two hinged boxes and 20260912_133121 built a plan this check had already
    diagnosed as unbuildable at step 10. BLOCKING CANNOT DEAD-END A BUILD
    here: at `MAX_DESIGN_REVISIONS` the gate falls through with the findings
    handed to the builder, so the worst case is the rounds it already spends.

    Scoped to plans that mark their steps, so it can only ever speak about a
    plan that has said outright which action each step performs.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    if not lines:
        return []

    # `joint_limit` carries a name slot, so it is root-scoped by the rule
    # above — and it is exactly the step that SHOULD follow filing. The
    # assembly actions that move no material are never geometry after filing.
    scoped = _root_scoped_actions() - _moves_no_material()
    not_bodies = _slot_value_words()
    filed: dict[str, int] = {}          # body name -> the step that filed it
    first_filing: int | None = None
    train_step: int | None = None
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        named = fusion_actions.actions_named(line)
        if not named:
            continue
        # A body name is any quoted or backticked token in the step. Read the
        # step's own words rather than a slot table, because a plan's steps
        # are prose by design and always have been.
        words = set(re.findall(r"['\"`]([A-Za-z_][\w .\-]*)['\"`]", line))
        if "unfile_component" in named:
            # The way back, and the record is cleared WHOLESALE rather than
            # for the names this step happens to mention. An unfile step names
            # the PART, and a plan's steps are prose — there is no reliable way
            # to tell from them which quoted word is a part and which is one of
            # its bodies. Clearing everything can only ever make this check
            # quieter, which is the right direction to be wrong in for a check
            # whose whole risk is reporting a fault in a correct plan.
            filed.clear()
            first_filing = train_step = None
            continue
        if "make_component" in named:
            for word in words:
                filed.setdefault(word, index)
            first_filing = first_filing or index
            continue
        # A [gear_train] FILES ITS PLATE AND ITS GEARS in the same step, so a
        # fillet on the plate after it cannot run — 20260923_174445's plan
        # wrote exactly that. Its frame is named by `frame_body`, quoted or
        # not, and defaults to "<prefix>Frame".
        # `assemble no` builds the train and files NOTHING — that is the
        # point of it: the plan goes on to join a crank into a gear or hinge
        # a lid to the housing, and [assemble_gears] files it all at the end.
        if named[0] == "gear_train" and re.search(r"assemble\W{0,3}no\b",
                                                  line, re.I):
            continue
        if named[0] in ("gear_train", "assemble_gears"):
            framed = re.findall(
                r"frame_body\W{0,3}([A-Za-z_][\w.\-]*)", line)
            for word in set(words) | set(framed) | {"GearFrame"}:
                filed.setdefault(word, index)
            first_filing = first_filing or index
            train_step = train_step or index
            continue
        # A FINISHING PASS AFTER A [gear_train] THAT NAMES NOTHING ELSE.
        # 20260923_190310's first plan was [gear_train] then "fillet the
        # outside vertical edges of the plate". The generic note below told
        # it to break the edges BEFORE filing; the reviewer turned that into
        # "build and fillet the plate first, then frame_body", and the next
        # round's reviewer rejected that as a misuse of frame_body — a round
        # lost each way, when the answer is one line: delete the step, since
        # the train rounds the plate it builds and an involute tooth is never
        # filleted. BLOCKING: the step cannot run, and deleting it is the
        # whole fix. Silent when it quotes a body the train did not file.
        if (train_step and named[0] in ("fillet_edges", "chamfer_edges")
                and not {w for w in words if w not in filed
                         and w[:1].isupper() and w.lower() not in not_bodies}):
            findings.append(Finding(
                "D9",
                f"step {index} is a [{named[0]}] after step {train_step}'s "
                f"[gear_train], which filed the plate and every gear into "
                f"parts — so it has nothing to act on. DELETE IT: [gear_train] "
                f"is its own finishing pass (its plate comes with rounded "
                f"corners, and an involute tooth is never filleted). Do not "
                f"build the plate yourself to fillet it either — let the "
                f"train size and round its own.",
                blocking=True))
            continue
        # JUDGED BY THE STEP'S OWN MARKER — the first one — never by every
        # bracketed word in its prose. 20260911_152344's first plan ended
        # "[joint] Create a revolute joint ... along the hinge axis (as
        # generated by the [hinge] action)" — the wording `hinge`'s own note
        # asks for — and reading that as a [hinge] step reported the joint as
        # geometry on filed parts. The reviewer then turned the false note
        # into "move the [joint] before [make_component]", which cannot run.
        if named[0] not in scoped:
            continue
        # A GEOMETRY STEP AFTER FILING THAT NAMES NO BODY STILL IN THE ROOT.
        # The quoted-name rule below is blind to "fillet the body and lid":
        # 20260910_151335's second plan filed all three of its parts at steps
        # 18-20 and then cut a pocket and filleted "the body" at 24-25, and
        # this whole check returned nothing. Silent whenever the step quotes a
        # body nothing filed, since that one may genuinely still be in the root.
        unfiled = {w for w in words
                   if w not in filed and w[:1].isupper()
                   and w.lower() not in not_bodies}
        if first_filing is not None and not (words & set(filed)) and not unfiled:
            action = sorted(set(named) & scoped)[0]
            findings.append(Finding(
                "D9",
                f"step {index} is a [{action}] after step {first_filing} began "
                f"filing the parts, and it names no body that is still in the "
                f"root. Every geometry action finds its body in the ROOT and "
                f"make_component moves them out, so this step has nothing to "
                f"act on. Cut and break edges BEFORE the parts are filed, or add "
                f"an [unfile_component] step first.",
                blocking=False))
            continue
        for word in sorted(words & set(filed)):
            findings.append(Finding(
                "D9",
                f"step {index} works on '{word}', which step {filed[word]} "
                f"already filed into a part. Every action except the assembly "
                f"ones finds its body in the ROOT, and make_component moves it "
                f"out — so this step cannot run, and the error it gets says "
                f"'no body named {word}', which reads as the body never having "
                f"been built. Do the geometry BEFORE the make_component step, "
                f"or add an [unfile_component] step to bring the part's bodies "
                f"back first.",
                blocking=True))
    return findings


def _joint_order_findings(plan: dict | None) -> list[Finding]:
    """A [joint] or [joint_limit] step before any part has been filed.

    `joint` connects two COMPONENTS and `joint_limit` bounds a joint that
    already exists, and both refuse while the parts are still loose bodies in
    the root. 20260910_181603's second plan jointed the pin to the base and
    the lid to the base at steps 10-11 and filed the parts at 14-15, and the
    gate's arithmetic returned nothing on it. The claim is certain — it follows
    from what the actions accept — and the tier is ADVISORY for the reason
    every assembly check here is: two assembly runs are the whole record.
    Scoped to marked steps, since only a marker says which action a step runs.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    filed = False
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS, never every action it mentions — see
        # `fusion_actions.step_action`. A joint step routinely cites the
        # [hinge] that built its axis, and a filing step can cite the
        # [fillet_edges] pass it has to follow.
        performs = fusion_actions.step_action(line)
        if performs == "make_component":
            filed = True
            continue
        if performs in ("joint", "joint_limit") and not filed:
            findings.append(Finding(
                "D9",
                f"step {index} is a [{performs}] before any part is filed. A "
                f"joint connects two COMPONENTS, and every part is still a loose "
                f"body in the root until a [make_component] step files it — so "
                f"this step cannot run. File the parts first, then joint them, "
                f"then bound the joint (MODELING ORDER step 7).",
                blocking=False))
    return findings


def _finish_after_hinge_findings(plan: dict | None) -> list[Finding]:
    """A fillet or chamfer on a body after [hinge] has put knuckles on it.

    THE FIRST LIVE HINGE STALLED HERE. 20260911_143823 built its hinge at step
    18 — the first pipeline run to — and then failed four ways to fillet the
    lid: after [hinge] the lid's bounding box includes its knuckles, so a
    hand-written corner search found no corner, and `fillet_edges` 'all' had
    to run round the knuckles and would not take. The base, which the builder
    happened to fillet BEFORE the hinge, held, and the hinge still built on
    it. `hinge`'s own note used to ask for exactly the failing order ("before
    the finishing pass"), and 11 of the record's 12 hinge plans wrote it.

    It is also the harness's answer to the reviewer. 20260911_152344's first
    plan finished first and hinged after, as the notes now ask; the reviewer
    told it to hinge first and fillet after, and the planner did — with
    BREAK BOTH PARTS' EDGES FIRST in its own prompt. A finding in the plan's
    own terms is what reaches the planner beside the reviewer's advice.

    Judged by each step's FIRST marker, never by every bracketed word, the
    rule `_filing_order_findings` learned from the same run. ADVISORY: one
    live failure is evidence, not a measurement.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    hinged: dict[str, int] = {}          # body name -> the [hinge] step
    hinge_at: int | None = None          # the first [hinge] step, named or not
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        performs = fusion_actions.step_action(line)
        if performs is None:
            continue
        words = re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line)
        if performs == "hinge":
            hinge_at = hinge_at or index
            for word in words:
                hinged.setdefault(word, index)
            continue
        if performs not in ("fillet_edges", "chamfer_edges") or hinge_at is None:
            continue
        # ONE FINDING PER FILLET STEP, and the body name is used when the plan
        # QUOTES one and dropped when it does not.
        #
        # THE NAMES WERE LOAD-BEARING AND SHOULD NOT HAVE BEEN. This read only
        # quoted, capitalised tokens, so it went silent on a planner that
        # writes "Fillet all outside vertical edges of Base" without quotes —
        # which is what 20260912_002353's third plan did, on the very round it
        # had just been told by the reviewer to move its fillets after the
        # hinge. The check existed, the defect was there, and nothing spoke.
        # Replayed over all 113 logged plans: the name-free form fires on
        # every plan the quoted form did, adds the two it missed entirely
        # (20260910_204238 and that run), and drops the duplicate finding a
        # step naming three bodies used to produce — 34 findings become 25.
        hit = next((w for w in dict.fromkeys(words) if w in hinged), None)
        # A step that names a DIFFERENT body stays silent, the guard the
        # quoted form already had: filleting a part the hinge never touched
        # after the hinge is not this defect. What changes is the step that
        # names NO body, which used to be silent for want of a quote rather
        # than for want of a defect.
        if hit is None and words:
            continue
        whose = f"the edges of '{hit}'" if hit else "edges"
        after = hinged[hit] if hit else hinge_at
        findings.append(Finding(
            "D1",
            f"step {index} breaks {whose} after step {after}'s [hinge] put "
            f"knuckles on it. Break both parts' edges BEFORE [hinge]: "
            f"afterwards the body's bounding box includes its knuckles and an "
            f"'all edges' fillet has to run round them, which is where the "
            f"first live hinge's lid fillet failed four ways. The knuckles "
            f"are cylinders round a bore and need no fillet of their own.",
            blocking=False))
    return findings


#: The four sides, as a plan is likely to WRITE them rather than as the slot
#: spells them. Every pattern has to pin BOTH an axis and a sign, because the
#: whole finding turns on which of the two the lid swings away from.
#:
#: Deliberately narrow. A side this cannot read makes the check SILENT, which
#: costs a catch; a side it reads WRONGLY inverts a correct plan's limit and
#: is the false positive that matters, so nothing here guesses from "back",
#: "front" or "rear" — those name a side of the OBJECT, not an axis, and which
#: axis they mean depends on how the plan happened to orient the part.
_HINGE_SIDE_PATTERNS: tuple[tuple[str, str], ...] = (
    # the slot's own spelling, which a marked plan may quote outright
    (r"\b(min|max)[_ ]([xy])\b", "slot"),
    # "the -Y side", "+X side"
    (r"([+\-])\s*([xy])\s+side\b", "sign"),
    # "Y = +width/2", "at Y=-external_width/2"
    (r"\b([xy])\s*=\s*([+\-])", "axis"),
)

#: "about 80 degrees" is a magnitude, never a stated stop. Anchored at the END
#: so it only ever describes the number that follows it.
_APPROXIMATE = re.compile(r"(?:~|\bapprox(?:\.|imately)?\b|\babout\b|"
                          r"\broughly\b)\s*$")

#: An angle a `[joint_limit]` step states, with its sign. `°` or the word.
_LIMIT_ANGLE = re.compile(r"([+\-]?\s*\d+(?:\.\d+)?)\s*(?:°|deg\b|degree)",
                          re.I)


def _dash_normal(text: str) -> str:
    """En-dash and Unicode minus read as a hyphen.

    20260916_220103's own plan writes "the –Y side" with U+2013, so a check
    that only knew the ASCII hyphen would have gone silent on one of the two
    runs it was written for.
    """
    return text.replace("–", "-").replace("—", "-").replace(
        "−", "-")


def _hinge_side(line: str) -> str | None:
    """The `min_y`/`max_y`/`min_x`/`max_x` a hinge step names, or None.

    None whenever two patterns disagree, which is the safe direction: a step
    that says two different things about its own side is exactly the one this
    must not rule on.
    """
    text = _dash_normal(line).lower()
    found: set[str] = set()
    for pattern, kind in _HINGE_SIDE_PATTERNS:
        for one, two in re.findall(pattern, text):
            if kind == "slot":
                found.add(f"{one}_{two}")
            elif kind == "sign":
                found.add(f"{'max' if one == '+' else 'min'}_{two}")
            else:
                found.add(f"{'max' if two == '+' else 'min'}_{one}")
    return found.pop() if len(found) == 1 else None


def _limit_side(line: str) -> str | None:
    """"positive", "negative", or None for a limit that straddles zero.

    A range on BOTH sides of zero is a two-way stop and is never this defect,
    so it is silent. So is a limit with no angle in it — a slider's travel is
    stated in millimetres and has no sign to be wrong about here.
    """
    text = _dash_normal(line)
    angles = []
    for hit in _LIMIT_ANGLE.finditer(text):
        # AN APPROXIMATION IS NOT A BOUND, and reading one as a bound is what
        # made this silent on the first real plan that had every step it needs.
        # 20260918_094710 wrote "-80 deg ... 0 deg (lid opens upward ~80 deg)":
        # the range is correct and NEGATIVE, and the parenthetical magnitude
        # made it look like it straddled zero. Measured over the record: 2 of
        # the 46 logged [joint_limit] steps carry a tilde and both are that
        # run's, so this can only make the check SPEAK where it was silent.
        if _APPROXIMATE.search(text[:hit.start()]):
            continue
        # Strip EVERY kind of space, not just the ASCII one: that plan wrote
        # its range with U+202F narrow no-break spaces.
        angles.append(float(re.sub(r"\s", "", hit.group(1))))
    if not angles:
        return None
    if all(a >= 0 for a in angles) and any(a > 0 for a in angles):
        return "positive"
    if all(a <= 0 for a in angles) and any(a < 0 for a in angles):
        return "negative"
    return None


#: The shortest prefix that may tie a joint's component name to one of the
#: bodies the `[hinge]` step named. THREE, because the domain's own word is
#: `Lid` and nothing shorter discriminates it from `Base`/`Box`. Safe at three
#: here and nowhere else in this file: this is not a search over a vocabulary
#: but a two-way test between the plan's OWN two body names, and a tie is
#: resolved by going silent rather than by guessing.
_MIN_PART_PREFIX = 3


def _same_part(one: str, two: str) -> bool:
    """Do these two names refer to the same piece of the plan's own assembly?"""
    one, two = (one or "").lower(), (two or "").lower()
    shared = 0
    for a, b in zip(one, two):
        if a != b:
            break
        shared += 1
    return shared >= _MIN_PART_PREFIX


def _joint_lid_first(joint_line: str, hinge_line: str) -> bool | None:
    """Does the `[joint]` step name the LID first? None when it cannot be told.

    THE WHOLE SIGN RESTS ON THIS. Fusion turns a revolute joint's FIRST
    geometry relative to its second, so `hinge_opens_positive` — and the
    `[hinge]` template's printed advice — are true only of a lid-first joint.
    Measured live on 2026-09-19 by driving the joint and reading the volume the
    lid and base actually SHARE: lid-first matches that arithmetic on 4 of 4
    sides, base-first inverts all 4, burying 3202-3914 mm3 of lid in the base.

    Read from the plan's OWN words rather than from a vocabulary: `[hinge]`
    takes its bodies in slot order (base first, lid second), so the joint's
    first component is matched against those two names and must tie to exactly
    one of them. A tie to both, or to neither, is None.
    """
    hinge_names = re.findall(r"['\"`]([A-Za-z_][\w .\-]*)['\"`]", hinge_line)
    joint_names = re.findall(r"['\"`]([A-Za-z_][\w .\-]*)['\"`]", joint_line)
    if len(hinge_names) < 2 or len(joint_names) < 2:
        return None
    base_body, lid_body = hinge_names[0], hinge_names[1]
    first = joint_names[0]
    to_lid, to_base = _same_part(first, lid_body), _same_part(first, base_body)
    if to_lid == to_base:               # both or neither — say nothing
        return None
    return to_lid


def _joint_limit_sign_findings(plan: dict | None) -> list[Finding]:
    """A `[joint_limit]` bounded on the side the `[hinge]` does NOT open.

    THE BUILDER SENDS 0..110 OUT OF HABIT AND IT IS RIGHT HALF THE TIME. Both
    of PR #180's runs sent exactly that. 20260916_220103 hinged on `min_y`,
    which opens at POSITIVE angles, and 0..110 was correct. 20260916_205543
    hinged on `max_y`, where `[hinge]` printed in as many words — "THE LID
    OPENS at NEGATIVE angles ... bound it with [joint_limit] -110 to 0
    degrees" — and the plan said 0° to 110° anyway, so the lid can only swing
    into its own box. One run looks fine and hides the defect in the other,
    which is why this has to be arithmetic rather than a reading of the logs.

    The sign is a pure function of the SIDE (`fusion_actions.
    hinge_opens_positive`), so the gate can run it on a plan written before
    anything has been built — which is where the defect originates: the
    planner wrote 0°..110° and the builder faithfully executed it.

    EVERY DOUBT MAKES IT QUIETER. An unreadable side, an unreadable angle, a
    range that straddles zero, no hinge step, no limit step: all silent.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    side: str | None = None
    hinge_at: int | None = None
    hinge_line: str = ""
    joint_line: str = ""
    findings: list[Finding] = []
    # GROUNDING SWAPS THE MOVER, so a plan that grounds anything is one this
    # cannot rule on: `joint` reverses the two geometries when the part named
    # first is grounded, which flips the sign again. No logged plan grounds
    # anything and the self-test always does, which is exactly why the two
    # disagreed for months. Silence is the safe answer.
    if any(re.search(r"\bground(ed|ing)?\b", l, re.I) for l in lines):
        return []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS, never every action it names — a limit step
        # routinely cites the [hinge] that made the axis.
        performs = fusion_actions.step_action(line)
        if performs == "hinge":
            if hinge_at is not None:          # two hinges, two sides
                return []
            hinge_at, side, hinge_line = index, _hinge_side(line), line
            continue
        if performs == "joint":
            if joint_line:                    # two joints, two orders
                return []
            joint_line = line
            continue
        if performs != "joint_limit" or side is None:
            continue
        opens_positive = fusion_actions.hinge_opens_positive(side)
        bounded = _limit_side(line)
        if opens_positive is None or bounded is None:
            continue
        # THE ARITHMETIC ABOVE IS TRUE OF A LID-FIRST JOINT AND OF NOTHING
        # ELSE, and this check did not ask. Naming the base first inverts it on
        # every side — measured 2026-09-19 by driving the joint on all four
        # sides in both orders and scoring the volume the lid and base SHARE:
        # lid-first agrees 4 of 4, base-first inverts 4 of 4 and buries
        # 3202-3914 mm3 of lid inside the base.
        #
        # SILENT ON ANYTHING BUT A LID-FIRST JOINT, and inverting the sign for
        # a base-first one was written first and is WRONG. The mover is not a
        # function of the plan alone: `joint` reverses the two geometries when
        # the part named first is GROUNDED, and grounding is routinely decided
        # by the BUILDER rather than stated in the plan — 20260916_220103's
        # plan says only "Turn 'Base' into a component named 'BasePart'" while
        # its step 31 printed "'BasePart' is GROUNDED", which swaps the mover
        # back and makes that plan's 0..110 correct. A gate reading plan text
        # cannot tell those apart, so the sign is decidable here only in the
        # configuration this system now prescribes and `hinge` prints: the LID
        # named first. That is a narrower check than before and a correct one —
        # its two historical firings (20260916_205543) were both base-first,
        # where the advice it gave was the exact inverse of the truth.
        if _joint_lid_first(joint_line, hinge_line) is not True:
            continue
        lid_first = True
        if bounded == ("positive" if opens_positive else "negative"):
            continue
        wanted = "0 to 110" if opens_positive else "-110 to 0"
        way = "POSITIVE" if opens_positive else "NEGATIVE"
        findings.append(Finding(
            "D9",
            f"step {index} bounds the hinge on the {bounded} side, and step "
            f"{hinge_at}'s [hinge] is on the {side} edge with the "
            f"{'LID' if lid_first else 'BASE'} named first in the [joint], "
            f"where the lid opens "
            f"at {way} angles. Bound it {wanted} degrees instead. A lid "
            f"limited to the other side can only swing into the box it "
            f"closes onto — and the [hinge] action prints which way it opens, "
            f"so the build cannot discover this for itself.",
            blocking=False))
    return findings


#: The catalog actions that BUILD something a revolute joint can turn about.
#: `rod` and `pin_socket` are here because a plan can compose a pivot out of
#: them; whether it composed it WELL is not something a marker can say, and the
#: record says it never has. `hinge` is the one that builds the whole of it.
#: `spur_gear` is here because a gear turns on the axle it builds itself
#: (`axle_into`), and without it every gear train — revolute joints and no
#: hinge in sight — was reported as a lid printing loose.
_PIVOT_ACTIONS = frozenset({"hinge", "rod", "pin_socket", "spur_gear",
                            "stack_gear", "gear_train", "assemble_gears"})


def _pivot_findings(plan: dict | None) -> list[Finding]:
    """A revolute [joint] with no step that builds anything to turn on.

    A JOINT MAKES NOTHING YOU CAN PRINT — `ASSEMBLY_FIT` says it, the joint's
    own planner note says it, and the plans still did it. 20260910_192750's
    three plans each stated a revolute [joint] on the lid and built no
    knuckle, no bore and no pin with any marked step, and this gate's
    arithmetic returned nothing at all on the first of them; the pencil case
    of 20260910_195431 stood two bosses up along Z under an X-axis joint and
    built no pin. Every one of them prints as a box and a loose lid.

    MARKERS ONLY, and that is what keeps it out of the vocabulary trap: the
    trigger is a [joint] step naming the catalog's own enum value `revolute`,
    and what silences it is a marked step running one of `_PIVOT_ACTIONS` —
    not a word like "knuckle" or "pin" in the prose, which the plans above
    used freely about pegs that could not turn.

    ADVISORY. The claim is close to certain — a revolute joint over nothing
    is a lid that is not attached — but no plan in the record builds a
    CORRECT hinge, so the false-positive rate on a correct one has never been
    measured, and the blocking tier is for defects with that behind them.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    # THE TRIGGER READS WHAT EACH STEP PERFORMS and the SILENCER reads every
    # action mentioned. The asymmetry is deliberate and both halves point the
    # same way: a step that merely cites [joint] must not be read as stating
    # one, while a plan that mentions a pivot-builder anywhere is given the
    # benefit of the doubt, because going quiet costs a note and firing
    # wrongly costs a correct plan a round.
    performs = [fusion_actions.step_action(line) for line in lines]
    named = [set(fusion_actions.actions_named(line)) for line in lines]
    revolute = [index for index, (line, act) in
                enumerate(zip(lines, performs), start=1)
                if act == "joint" and re.search(r"\brevolute\b", line, re.I)]
    if not revolute or any(_PIVOT_ACTIONS & acts for acts in named):
        return []
    return [Finding(
        "D5",
        f"step {revolute[0]} states a revolute [joint], and no step builds "
        f"anything for it to turn on — no [hinge], [rod] or [pin_socket]. A "
        f"joint makes nothing you can print (ASSEMBLY_FIT), so this lid prints "
        f"loose whatever the joint says. Add one [hinge] step between the two "
        f"bodies after both are built and their edges broken, and before the "
        f"parts are filed: it builds "
        f"the knuckles, the bore and the pin, and prints the axis the joint "
        f"should state.",
        blocking=False)]


def _gear_train_findings(plan: dict | None) -> list[Finding]:
    """Meshing gears whose joints are not all linked, or linked too early.

    A gear train is one revolute joint per gear and one MOTION LINK per
    meshing pair. Without the link each gear turns on its own and the teeth
    pass through each other — and nothing measured about the bodies, the parts
    or the joints can see that, since a linked and an unlinked train are the
    same solids in the same places. So the plan is where it is caught.

    COUNTED, never read out of prose: n marked [spur_gear] steps that mesh
    with one another form a tree of n-1 meshing pairs, so fewer than n-1
    [motion_link] steps is a pair left unlinked, and fewer [joint] steps than
    gears is a gear with nothing to turn on. A link written before the joints
    it ties is a step that cannot run. MARKERS ONLY, judged by what each step
    PERFORMS (`step_action`), so a step that merely cites [motion_link] is not
    read as one.

    The COUNTS are ADVISORY: no logged plan had built a gear train when this
    landed, so there is no record to measure a false-positive rate against,
    and a gear standing alone on a shaft is a real object the counts cannot
    tell from a meshing one. The one BLOCKING finding is a later gear the plan
    LINKS but places without mesh_with — see its comment.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    performs = [fusion_actions.step_action(line) for line in lines]
    gears = [i for i, a in enumerate(performs, start=1) if a == "spur_gear"]
    # A [gear_train] is the whole mechanism in one step — its joints and
    # links are its own — and [assemble_gears] makes them for any gears the
    # plan placed, so there is nothing here to count against either.
    if len(gears) < 2 or "gear_train" in performs \
            or "assemble_gears" in performs:
        return []
    joints = [i for i, a in enumerate(performs, start=1) if a == "joint"]
    links = [i for i, a in enumerate(performs, start=1) if a == "motion_link"]
    findings = []
    # A TRAIN ON ONE FRAME, COMPOSED BY HAND. Every live gear plan that did
    # this got a DIFFERENT piece wrong — discs for gears (135157), centres
    # with no mesh_with (140617), axle holes drilled where the axles stand
    # (155029), a fillet after filing (182347), no joints and no links at all
    # (185027) — and the findings below then taught each planner to compose
    # MORE rather than to stop. `hinge`'s argument met again: the arithmetic
    # is spread over a dozen steps, and one step that owns it is the fix.
    # BLOCKING, and the condition is what makes that safe: the gears MESH
    # (a later one names mesh_with) and are ALL axled into ONE frame, which is
    # exactly what [gear_train] builds — with `frame_body` when the plate is
    # the user's. Gears on separate frames, or a rack and pinion, stay silent.
    frames = {m.group(1) for i in gears for m in [re.search(
        r"axle(?:_into|[\w ]{0,20}?\binto)\W{0,4}(?:the\s+|a\s+)?"
        r"([A-Za-z_]\w*)", lines[i - 1], re.I)] if m}
    # A later gear placed WITH mesh_with, or any link between the gears:
    # either way the plan means them to mesh.
    meshing = bool(links) or any(re.search(r"mesh[_ ]with", lines[i - 1], re.I)
                                 for i in gears[1:])
    if meshing and len(frames) == 1:
        frame = frames.pop()
        findings.append(Finding(
            "D5",
            f"steps {gears[0]}-{gears[-1]} compose a gear train by hand — "
            f"{len(gears)} meshing [spur_gear] steps axled into '{frame}' — "
            f"where ONE [gear_train] step builds the plate, every gear, its "
            f"axle, its part, its joint and every motion link, each proved "
            f"against real Fusion. Replace the plate step, the gear steps and "
            f"any filing, joint and link steps for them with one [gear_train] "
            f"(the tooth counts in the order they mesh, the module, the face "
            f"thickness), and write no fillet after it. Composed by hand, "
            f"every one of the 15 composed gear plans on record got a "
            f"different piece wrong."
            + (" DOUBLE gears go in the same step: write each as lower/upper "
               "teeth (e.g. 15, 40/15, 40/15, 40) — each double is driven "
               "through its lower gear and drives the next one level up; "
               "angles_deg 60,-60,60 makes a two-wide zig-zag."
               if "stack_gear" in performs else "")
            + " If the design goes on past the gears (a housing, a crank, a "
              "hinged lid), use assemble no and finish with one "
              "[assemble_gears] step.",
            blocking=True))
    if len(links) < len(gears) - 1:
        findings.append(Finding(
            "D5",
            f"the plan builds {len(gears)} gears and ties {len(links)} "
            f"[motion_link](s), where {len(gears)} meshing gears are "
            f"{len(gears) - 1} meshing pairs. An unlinked pair turns "
            f"independently with its teeth passing through each other. Add "
            f"one [motion_link] per meshing pair, after the gears' joints.",
            blocking=False))
    if len(joints) < len(gears):
        findings.append(Finding(
            "D5",
            f"the plan builds {len(gears)} gears and states {len(joints)} "
            f"[joint](s): each gear needs its own revolute [joint] to the "
            f"frame, at_gear, or it has no axis to turn about.",
            blocking=False))
    # A LATER GEAR PLACED BY THE PLAN'S OWN ARITHMETIC. 20260923_140617's
    # plan stated all three centres as parameters and named no mesh_with; the
    # reviewer objected to the missing phase on the third and last round, too
    # late to change the plan, and the build was saved only because the
    # BUILDER added mesh_with itself. The centres happened to be right (20,
    # 40 and 20 teeth at 60 mm); the phase would not have been. When
    # the plan links its gears it means them to mesh, and only mesh_with
    # derives the centre and the phase — so a later gear without it is a
    # train whose teeth either miss or collide. BLOCKING on that condition,
    # because the claim is the harness's own: the action's note says to leave
    # the centre out, and nothing else places a tooth into a gap.
    unplaced = [i for i in gears[1:]
                if not re.search(r"mesh[_ ]with", lines[i - 1], re.I)]
    if links and unplaced:
        findings.append(Finding(
            "D5",
            f"step {unplaced[0]} places a gear that the plan links to another "
            f"without mesh_with — so its centre and its tooth phase come from "
            f"the plan's own arithmetic, and a centre off by a millimetre "
            f"either misses the partner's teeth or runs through them. Give "
            f"every gear after the first mesh_with (the gear it meshes with) "
            f"and mesh_angle_deg (the direction to it), and NO centre.",
            blocking=True))
    # NOTHING GROUNDED. 20260923_140617 filed its plate without `grounded`,
    # so the whole train floated; the inspector said so, correctly, among a
    # list of things that were not true. Advisory: a frame held by a jig is
    # a real design, and the mesh works either way.
    filing = [lines[i - 1] for i, a in enumerate(performs, start=1)
              if a == "make_component"]
    if joints and filing and not any(re.search(r"\bground", ln, re.I)
                                     for ln in filing):
        findings.append(Finding(
            "D5",
            "no [make_component] step grounds a part, so the whole train "
            "floats. File the frame the gears turn on with grounded yes.",
            blocking=False))
    # AN AXLE HOLE DRILLED UNDER A GEAR THAT BUILDS ITS OWN AXLE.
    # 20260923_155029's reviewer asked for "a hole in the base plate for each
    # gear axle"; the plan drilled three, and `axle_into` — which fuses the
    # axle INTO solid frame at the gear's centre — then had nothing to stand
    # on. BLOCKING: the two steps cannot both run, and the plan says so in
    # its own markers and its own word for what the hole is for.
    if any("axle_into" in lines[i - 1] for i in gears):
        drilled = [i for i, a in enumerate(performs, start=1)
                   if a in ("hole", "face_pocket", "counterbore")
                   and re.search(r"\baxle", lines[i - 1], re.I)]
        if drilled:
            findings.append(Finding(
                "D5",
                f"step {drilled[0]} drills a hole for a gear's axle, and the "
                f"gears build their own axles with axle_into — FUSED into "
                f"solid frame at each gear's centre. Drop the axle holes: the "
                f"axle is the bearing, the gear's bore turns on it.",
                blocking=True))
    early = [i for i in links if sum(1 for j in joints if j < i) < 2]
    if early:
        findings.append(Finding(
            "D5",
            f"step {early[0]} ties a [motion_link] before two [joint] steps "
            f"exist — a link joins two joints that must already be made. Move "
            f"the links after the joints.",
            blocking=False))
    return findings


def _spec_gear_count(requirements: dict | None) -> int:
    """How many gears the spec's features list, by the feature's own type."""
    features = (requirements or {}).get("features")
    if not isinstance(features, list):
        return 0
    return sum(1 for f in features if isinstance(f, dict)
               and re.search(r"\bgears?\b", str(f.get("type", "")), re.I))


_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12}

#: "three meshing spur gears", "3 gears", "four gears": a count, up to three
#: adjectives, then the noun. The words in between may NOT be a size or a tooth
#: count — "20 teeth gear" and "2 mm module gear" state no number of gears.
_BRIEF_GEAR_COUNT = re.compile(
    r"\b(\d+|" + "|".join(_COUNT_WORDS) + r")\s+"
    r"((?:(?!gears?\b|teeth\b|tooth\b|mm\b|cm\b|module\b|t\b|and\b|or\b)"
    r"[a-z-]+\s+){0,3})gears?\b",
    re.I)


#: The user asked for gears fixed in pairs on one axle.
_DOUBLE_GEAR = re.compile(
    r"\b(double|compound|stacked|cluster|two-level|twin)\b[\w\s-]{0,20}?"
    r"\bgears?\b", re.I)


def brief_gear_count(*texts: str | None) -> int | None:
    """How many gears the USER asked for, when their own words say so.

    None unless every count stated agrees — "three gears ... the first gear"
    is three; a brief stating two different counts has not said one. The
    user's number always wins over the spec's list, the rule `_dims_pinned`
    already follows for a size: 20260923_182347's brief said "three meshing
    spur gears", requirementsAgent listed FOUR gear features, and the gate
    then BLOCKED the planner for building the three the user had asked for
    and confirmed at its own pause.
    """
    counts = set()
    for text in texts:
        for m in _BRIEF_GEAR_COUNT.finditer(text or ""):
            word = m.group(1).lower()
            n = _COUNT_WORDS.get(word) or (int(word) if word.isdigit() else 0)
            if 1 <= n <= 50:
                counts.add(n)
    return counts.pop() if len(counts) == 1 else None


def _gear_tip_dias(requirements: dict | None) -> list[float]:
    """Each spec gear's tip diameter, m x (z + 2), where both are stated."""
    out = []
    for f in (requirements or {}).get("features") or []:
        if not (isinstance(f, dict)
                and re.search(r"\bgears?\b", str(f.get("type", "")), re.I)):
            continue
        m, raw = _number(f.get("module_mm")), f.get("teeth")
        # A double gear's teeth come as a list, one count per level.
        counts = raw if isinstance(raw, (list, tuple)) else [raw]
        zs = [z for z in (_number(c) for c in counts) if z]
        if m and zs:
            out.append(m * (max(zs) + 2))
    return out


_SPEC_OPENING = re.compile(r"opening|cut-?out|window|port|slot|notch|vent",
                           re.I)
_SPEC_FACE_WORDS = {"top": "+Z", "bottom": "-Z", "front": "-Y", "back": "+Y",
                    "left": "-X", "right": "+X"}
#: How far past the part's edge a stated position may run before it is wrong
#: rather than rounded.
SPEC_POSITION_SLACK_MM = 1.0
#: Smallest opening a case lists: under this, a size is not a size.
SPEC_OPENING_MIN_MM = 1.0


def _spec_face(raw) -> str | None:
    text = str(raw or "").strip().lower()
    if text in _SPEC_FACE_WORDS:
        return _SPEC_FACE_WORDS[text]
    hit = re.fullmatch(r"([+-])\s*([xyz])", text)
    return f"{hit.group(1)}{hit.group(2).upper()}" if hit else None


def _spec_extents(spec: dict) -> tuple[float | None, float | None, float | None]:
    """The part's X, Y and Z sizes as the spec states them, or None for each.

    Named the way the planner's own actions name them: length runs along X,
    width (or depth) along Y, height (or thickness) along Z.
    """
    dims = spec.get("dimensions_mm")
    out: list[float | None] = [None, None, None]
    if not isinstance(dims, dict):
        return tuple(out)
    for key, raw in dims.items():
        v = _number(raw)
        if not v or v <= 0:
            continue
        k = _dim_name(key)
        for i, rx in enumerate((r"length|^x$|^l$", r"width|depth|^y$|^w$",
                                r"height|thickness|^h$|^z$|^t$")):
            if out[i] is None and re.search(rx, k):
                out[i] = v
                break
    return tuple(out)


def assumed_openings(spec: dict | None) -> list[str]:
    """Names of the openings the spec marks `assumed`: placed from no fact.

    ADVISORY, and said to the user: an opening the requirements stage placed
    because nothing it was given said where is a guess about the real device,
    and the part can be perfect to the spec and still be wrong. A feature with
    no `source` at all is not counted — that is a spec from before the field.
    """
    feats = (spec or {}).get("features") if isinstance(spec, dict) else None
    if not isinstance(feats, list):
        return []
    return [_opening_name(f)
            for f in feats if isinstance(f, dict)
            and _SPEC_OPENING.search(str(f.get("type") or ""))
            and str(f.get("source") or "").strip().lower() == "assumed"]


def spec_opening_problems(spec: dict | None) -> list[str]:
    """Openings whose stated position or size runs off the part they are in.

    ARITHMETIC ON THE SPEC'S OWN NUMBERS, and the one place the position
    frame can be caught before it is built into a plan. 20261013's iPhone
    case listed its openings measured from the PHONE'S bottom edge — the
    screen at `z_mm: 74`, the volume buttons at 84 and 64, the camera at 138 —
    on a case 12 mm thick. The prompt defines `z_mm` as the height above the
    case's floor, so none of those can be on the part; the planner copied them
    as offsets from the origin, the screen opening ran 72 mm past its face, and
    half the front stayed shut. Each opening is checked against the part's own
    size: its height range against the wall's height (`z_mm` +- half its
    height, within 0..height), and its place along the wall against the wall's
    length. A top or bottom opening takes its place across the face from
    `across_mm` (or, in an older spec, `z_mm`). Only what the spec states in
    full is checked; anything missing is left alone.
    """
    spec = spec if isinstance(spec, dict) else {}
    feats = spec.get("features")
    x, y, z = _spec_extents(spec)
    problems: list[str] = []
    slack = SPEC_POSITION_SLACK_MM
    for f in feats if isinstance(feats, list) else []:
        if not isinstance(f, dict) or not _SPEC_OPENING.search(
                str(f.get("type") or "")):
            continue
        face = _spec_face(f.get("face"))
        if face is None:
            continue
        name = _opening_name(f)
        w, h = _number(f.get("width_mm")), _number(f.get("height_mm"))
        along = _coord(f.get("along_mm"))
        if (spec_opening_place(f) is not None
                and not any(str(f.get(k) or "").strip()
                            for k in ("for", "name", "description"))):
            problems.append(
                f"an opening on the {face} face says nothing of what it is for: "
                f"give it \"for\" (\"USB-C\", \"volume buttons\") — the "
                f"plan, the build and the user are told which opening is which "
                f"by it")
        # AN OPENING NOTHING PASSES THROUGH. 20261013_203643's buttons were
        # 0.45 x 0.45: Apple's drawing says "SIDE BUTTON 0.45", how far the
        # button stands PROUD, and that was read as its size.
        least = min(v for v in (w, h, _number(f.get("dia_mm")),
                                _number(f.get("diameter_mm")), 99.0) if v)
        if least < SPEC_OPENING_MIN_MM:
            problems.append(
                f"the {name} opening is {least:g} mm across, too small for a "
                f"finger, a plug or sound to pass: check that the number is "
                f"the feature's size and not how far it stands proud or a "
                f"clearance")
        if face[1] in "XY":
            # THE WALL'S OWN LENGTH: a ±X wall runs along Y, a ±Y wall along
            # X. This took the longer of the two for every wall, so a spec
            # that swapped them still passed — and 20261013_185334 stood a
            # 147.64 mm display along a 74.63 mm side that way. The frame is
            # the prompt's (X along the length), so a swap is a fault.
            run = (y if face[1] == "X" else x) or (
                max(v for v in (x, y) if v) if (x or y) else None)
            zc = _coord(f.get("z_mm"))
            if zc is None and f.get("across_mm") is not None:
                problems.append(
                    f"the {name} opening on the {face} wall gives across_mm, "
                    f"which places an opening on a top or bottom face. On a "
                    f"side wall the place is along_mm (along the wall from "
                    f"its centre line) and z_mm (the height of its centre "
                    f"above the part's outside bottom)")
            if z and zc is not None and h:
                lo, hi = zc - h / 2.0, zc + h / 2.0
                if lo < -slack or hi > z + slack:
                    problems.append(
                        f"the {name} opening on the {face} face spans "
                        f"{lo:g} to {hi:g} mm above the floor (z_mm {zc:g}, "
                        f"height {h:g}), but the part is only {z:g} mm tall. "
                        f"`z_mm` is the height of the opening's centre above "
                        f"the part's own floor, 0 to {z:g} — not a distance "
                        f"along the article")
            if run and along is not None and w and abs(along) + w / 2.0 > (
                    run / 2.0 + slack):
                problems.append(
                    f"the {name} opening on the {face} face is centred "
                    f"{along:g} mm along the wall and {w:g} mm wide, so it "
                    f"runs to {abs(along) + w / 2.0:g} mm from the centre line "
                    f"of a wall only {run:g} mm long (±{run / 2.0:g}). "
                    f"`along_mm` is measured from the part's centre line, "
                    f"never from its edge or the article's")
        else:
            reach = y or (max(v for v in (x, y) if v) if (x or y) else None)
            across = _coord(f.get("across_mm"))
            if across is None:
                across = _coord(f.get("z_mm"))
            if x and along is not None and w and abs(along) + w / 2.0 > (
                    x / 2.0 + slack):
                problems.append(
                    f"the {name} opening on the {face} face is centred "
                    f"{along:g} mm along X and {w:g} mm wide that way, so it "
                    f"runs to {abs(along) + w / 2.0:g} mm from the centre of a "
                    f"part {x:g} mm long in X (±{x / 2.0:g}). On a top or "
                    f"bottom face width_mm runs along X, the part's length, "
                    f"and height_mm along Y")
            if reach and across is not None and h and abs(across) + h / 2.0 > (
                    reach / 2.0 + slack):
                problems.append(
                    f"the {name} opening on the {face} face is centred "
                    f"{across:g} mm across the face and {h:g} mm long, so it "
                    f"runs to {abs(across) + h / 2.0:g} mm from the centre of "
                    f"a part {reach:g} mm across in Y (±"
                    f"{reach / 2.0:g}). On a top or bottom face the place is "
                    f"`along_mm` (X) and `across_mm` (Y), each measured from "
                    f"the part's centre, never from its edge or the "
                    f"article's")
    # TWO OPENINGS IN ONE PLACE ARE ONE HOLE. 20261013_191526 stacked four
    # buttons at one spot on the +Y wall, 4 mm tall at 2 mm steps: they
    # merged into one slot, and the lowest ran into the floor. Each opening
    # on a face needs its own place on it.
    placed = [p for p in (spec_opening_place(f) for f in (
        feats if isinstance(feats, list) else [])) if p]
    for i, a in enumerate(placed):
        for b in placed[i + 1:]:
            if a["face"] != b["face"]:
                continue
            gap_u = abs(a["along"] - b["along"]) - (a["w"] + b["w"]) / 2.0
            gap_v = abs(a["level"] - b["level"]) - (a["h"] + b["h"]) / 2.0
            # A hole INSIDE a window is not two holes in one place: the
            # window opens it (a front camera inside the screen opening).
            small, big = sorted((a, b), key=lambda p: p["w"] * p["h"])
            inside = (abs(small["along"] - big["along"]) + small["w"] / 2.0
                      <= big["w"] / 2.0 + 0.01
                      and abs(small["level"] - big["level"]) + small["h"] / 2.0
                      <= big["h"] / 2.0 + 0.01)
            # Nor is a pinhole clipping a window: it notches it. What merges
            # two openings into one is two of comparable size.
            minor = small["w"] * small["h"] < 0.1 * big["w"] * big["h"]
            if gap_u < -0.01 and gap_v < -0.01 and not inside and not minor:
                problems.append(
                    f"the {a['name']} and {b['name']} openings on the "
                    f"{a['face']} face overlap ({a['w']:g} x {a['h']:g} at "
                    f"{a['along']:g}, {a['level']:g} and {b['w']:g} x "
                    f"{b['h']:g} at {b['along']:g}, {b['level']:g}), so they "
                    f"cut one hole. Give each its own place on the face — "
                    f"buttons in a row along a wall differ in along_mm")
    return problems


def _opening_name(f: dict) -> str:
    """What an opening is FOR, in the spec's words: `for`, else `name`, else
    the head of its `description` ("USB-C charging port opening (position
    from ...)" -> "USB-C charging port"). 20261013_200602's spec gave only
    descriptions, and every opening was reported as "opening"."""
    for key in ("for", "name"):
        if str(f.get(key) or "").strip():
            return str(f[key]).strip()
    head = re.split(r"[(:;,]", str(f.get("description") or ""), maxsplit=1)[0]
    head = re.sub(r"(?i)\s+(?:opening|cut-?out|hole|window)s?\s*$", "", head.strip())
    return head or str(f.get("type") or "opening")


def spec_opening_place(f) -> dict | None:
    """A spec opening's place on the part, when the spec states all of it.

    {"name", "face" ("+X"...), "along", "level" (z_mm on a side wall,
    across_mm on a top or bottom), "w", "h"}, or None when the feature is not
    an opening or leaves any of those out. `w` runs along the wall (X on a
    top or bottom), `h` up it (Y on a top or bottom).
    """
    if not isinstance(f, dict) or not _SPEC_OPENING.search(str(f.get("type") or "")):
        return None
    face = _spec_face(f.get("face"))
    if face is None:
        return None
    level = _coord(f.get("z_mm")) if face[1] in "XY" else (
        _coord(f.get("across_mm")) if f.get("across_mm") is not None
        else _coord(f.get("z_mm")))
    dia = _number(f.get("dia_mm")) or _number(f.get("diameter_mm"))
    w = _number(f.get("width_mm")) or dia
    h = _number(f.get("height_mm")) or dia
    along = _coord(f.get("along_mm"))
    if None in (level, along) or not w or not h or w <= 0 or h <= 0:
        return None
    return {"name": _opening_name(f), "face": face, "along": along, "level": level, "w": w, "h": h,
            "round": bool(dia) and not _number(f.get("width_mm"))}


#: The ARTICLE's own sides, as a datasheet names them, and the face of the
#: case each one looks out of. The article lies on its back in the case,
#: length along X with its bottom end at -X, its front up through the mouth;
#: seen from that front with its top end away, its left edge is +Y.
ARTICLE_SIDES = {"front": "+Z", "back": "-Z", "bottom": "-X", "top": "+X",
                 "left": "+Y", "right": "-Y"}
_ARTICLE_SIDE_WORDS = (
    ("front", r"front|screen|display|face"), ("back", r"back|rear"),
    ("bottom", r"bottom|lower"), ("top", r"top|upper"),
    ("left", r"left"), ("right", r"right"))
#: The axis of the article each of its sides faces along.
_SIDE_AXIS = {"bottom": "x", "top": "x", "left": "y", "right": "y",
              "front": "z", "back": "z"}
#: Case wall and clearance assumed round an article when the spec states no
#: thickness for the part, to put a side opening at the article's height.
ARTICLE_DEFAULT_WALL_MM = 2.0


#: The least an ESTIMATED opening for each kind of feature is cut at, as
#: (along, across) in mm — `DEVICE_FEATURE_OPENINGS`, which the requirements
#: stage is shown and did not keep to: 20261014_194041 estimated its buttons
#: at 2.5 x 2.5, its camera at 12 x 12 and its grilles at 2 x 2. At a guessed
#: place a hole that small misses the feature it is for; one this size takes
#: in the feature wherever on its stretch it really is.
ESTIMATED_OPENING_MIN_MM = (
    (re.compile(r"button|key|switch|rocker|volume|power|action|mute", re.I),
     (10.0, 5.0)),
    (re.compile(r"speaker|grille|grill|micro|\bmic\b", re.I), (6.0, 2.5)),
)
#: A rear camera module's estimated opening, as a share of the article's
#: width, and the most that share asks for.
ESTIMATED_CAMERA_SHARE = 0.45
ESTIMATED_CAMERA_MAX_MM = 35.0


def _estimated_floor(name: str, width: float) -> tuple[float, float] | None:
    """The least size (along, across) an estimated opening for *name* is cut at."""
    if re.search(r"camera|lens", name, re.I) and not re.search(r"front|selfie",
                                                                name, re.I):
        side = min(ESTIMATED_CAMERA_MAX_MM, ESTIMATED_CAMERA_SHARE * width)
        return side, side
    return next((least for rx, least in ESTIMATED_OPENING_MIN_MM
                 if rx.search(name)), None)


def _article_side(raw) -> str | None:
    text = str(raw or "").strip().lower()
    # A case face is one side of the article as it lies (`ARTICLE_SIDES`):
    # 20261014_194041 wrote "on": "+Y" for the side button.
    face = re.fullmatch(r"([+-])\s*([xyz])", text)
    if face:
        want = f"{face.group(1)}{face.group(2).upper()}"
        return next((k for k, v in ARTICLE_SIDES.items() if v == want), None)
    for side, words in _ARTICLE_SIDE_WORDS:
        if re.search(rf"\b(?:{words})\b", text):
            return side
    return None


def place_on_article(spec: dict | None) -> tuple[dict, list[str]] | None:
    """The spec with every opening placed ON THE ARTICLE put on the case.

    A DATASHEET PLACES A FEATURE ON THE DEVICE, AND THE MODEL COULD NOT MOVE
    IT ONTO THE CASE. Every iPhone 16 case logged (20261013_154755 to
    20261014_174328) was asked to turn "the camera is 10 mm from the top and
    the left edge of the back" into a case face, a signed offset from the
    case's centre and a height above its outside bottom, and none did it
    right: the USB-C on the back, the camera on a side wall, the speakers on
    the back, the USB-C and a speaker on one spot, buttons at 6.18 mm from a
    centre line nobody measured. The prompt said how, the gate measured it,
    and it was still wrong — because it is arithmetic and orientation, which
    the harness does once and exactly. So an opening may say which side of
    the ARTICLE it is on and how far its centre is from the article's edges,
    in the article's own words:

        {"type": "opening", "for": "rear camera", "on": "back",
         "from_mm": {"top": 18, "left": 17}, "seen_from": "back",
         "size_mm": [32, 32]}

    `from_mm` measures the centre from the named edges (an edge it leaves
    out is the centre of that side); `seen_from: "back"` says left and right
    were read off a drawing of the back, where they swap. `size_mm` is
    [along, across]: on the front or back, along the article's length then
    its width; on a left or right side, along the length then the
    thickness; on the top or bottom end, along the width then the thickness.

    The article lies in the case as `ARTICLE_SIDES` says, centred in the
    case's length and width and in its thickness; the case's thickness is the
    spec's, else the article's with `ARTICLE_DEFAULT_WALL_MM` each side. The
    case-frame keys (`face`, `along_mm`, `z_mm`/`across_mm`, `width_mm`,
    `height_mm`) are WRITTEN, replacing any the spec gave for that opening:
    two frames for one opening is the confusion this removes. Returns None
    when no opening says `on`; otherwise (spec, notes), each note a problem
    for the spec to fix (an opening off the article, an unknown side).
    """
    if not isinstance(spec, dict):
        return None
    feats = spec.get("features")
    if not isinstance(feats, list) or not any(
            isinstance(f, dict) and f.get("on") is not None for f in feats):
        return None
    art = spec.get("article") if isinstance(spec.get("article"), dict) else {}
    size = _three_dims(art.get("size_mm"))
    problems: list[str] = []
    if not size:
        return spec, ["openings are placed `on` the article, and the spec "
                      "records no `article` with its three sizes to place "
                      "them by: give `article.size_mm`"]
    length, width, thick = sorted(size, reverse=True)
    # THE CASE LIES AS ITS ARTICLE DOES. 20261014_192223 sized its case
    # "height 152.24, width 76.23, thickness 12.41" — a phone's height is its
    # length — and read in the part's frame (height is Z) the case stood 152
    # tall: the buttons went 78 mm up its wall and a right spec was sent
    # back, to come back worse. Three sizes that each hold the article's,
    # sorted alike, are the case's length, width and thickness, whatever the
    # spec called them.
    dims = spec.get("dimensions_mm") if isinstance(spec.get("dimensions_mm"), dict) else {}
    sizes = [v for v in (_number(x) for x in dims.values()) if v]
    if len(sizes) == 3 and all(c >= a - SPEC_POSITION_SLACK_MM for c, a in zip(
            sorted(sizes, reverse=True), (length, width, thick))):
        flat = dict(zip(("length", "width", "thickness"), sorted(sizes, reverse=True)))
        if _spec_extents(dict(spec, dimensions_mm=flat)) != _spec_extents(spec):
            problems_note = (f"dimensions_mm read as the case lying as its "
                             f"article does: {flat}")
            spec = dict(spec, dimensions_mm=flat,
                        assumptions=list(spec.get("assumptions") or [])
                        + [problems_note])
    _x, _y, case_z = _spec_extents(spec)
    case_z = case_z if case_z and case_z >= thick else (
        thick + 2 * ARTICLE_DEFAULT_WALL_MM)
    lift = (case_z - thick) / 2.0           # the article's back above the floor
    out = []
    for f in feats:
        if not isinstance(f, dict) or f.get("on") is None:
            out.append(f)
            continue
        f = dict(f)
        name = _opening_name(f)
        side = _article_side(f.get("on"))
        if side is None:
            problems.append(
                f"the {name} opening is `on` {f.get('on')!r}, which is not a "
                f"side of the article: say front, back, top, bottom, left or "
                f"right")
            out.append(f)
            continue
        raw = f.get("from_mm") if isinstance(f.get("from_mm"), dict) else {}
        back_view = _article_side(f.get("seen_from")) == "back"
        dist: dict[str, float] = {}
        for key, val in raw.items():
            edge = _article_side(key)
            v = _coord(val)
            if edge is None or v is None:
                problems.append(
                    f"the {name} opening's from_mm names {key!r}: {val!r}; "
                    f"each entry is an edge of the article (top, bottom, "
                    f"left, right, front, back) and the distance in mm from "
                    f"it to the opening's centre")
                continue
            # A DISTANCE IS NEVER BELOW NOTHING, and none lies on the edge of
            # the side the opening is on. 20261014_202310 wrote volume down at
            # "top": -15.2 and every button at "front": 0, an offset from the
            # centre and "centred" written as distances: one ran 163 mm along
            # a 148 mm phone, the others sat on the screen's edge.
            normal = _SIDE_AXIS[side]
            if v < 0 or (v == 0 and _SIDE_AXIS[edge] != normal):
                problems.append(
                    f"the {name} opening is {v:g} mm from the article's "
                    f"{edge}: from_mm is the DISTANCE from that edge to the "
                    f"opening's centre, more than 0 — not an offset from the "
                    f"centre. Leave the edge out where the opening is centred "
                    f"that way")
                continue
            if back_view and edge in ("left", "right"):
                edge = "right" if edge == "left" else "left"
            dist[edge] = v
        # BOTH ENDS OF ONE AXIS have to agree: 20261014_190553 gave the
        # camera 29 from the top AND 118.6 from the bottom of a 147.6 mm
        # phone, which says the same place twice. Two that do not add up
        # to the article say two places, and neither can be chosen.
        for a, b, span in (("bottom", "top", length), ("right", "left", width),
                           ("back", "front", thick)):
            if a in dist and b in dist and abs(dist[a] + dist[b] + 0 - span) > (
                    2 * SPEC_POSITION_SLACK_MM):
                problems.append(
                    f"the {name} opening is {dist[b]:g} mm from the {b} and "
                    f"{dist[a]:g} mm from the {a}, which add up to "
                    f"{dist[a] + dist[b]:g} on an article {span:g} mm that "
                    f"way: give one of them")
        # Article coordinates: from its bottom end, its right edge, its back.
        ax = (dist["bottom"] if "bottom" in dist else
              length - dist["top"] if "top" in dist else length / 2.0)
        ay = (dist["right"] if "right" in dist else
              width - dist["left"] if "left" in dist else width / 2.0)
        az = (dist["back"] if "back" in dist else
              thick - dist["front"] if "front" in dist else thick / 2.0)
        for axis, val, span in (("its length", ax, length),
                                ("its width", ay, width),
                                ("its thickness", az, thick)):
            if val < -SPEC_POSITION_SLACK_MM or val > span + SPEC_POSITION_SLACK_MM:
                problems.append(
                    f"the {name} opening's centre is {val:g} mm along "
                    f"{axis} from the article's edge, and the article is "
                    f"only {span:g} mm that way: from_mm is the distance from "
                    f"the named edge of the ARTICLE to the opening's centre")
        dims = f.get("size_mm")
        pair = ([_number(v) for v in dims] if isinstance(dims, (list, tuple))
                else [])
        # "size_mm": {"dia_mm": 5.5} (20261014_194041's flash) is a round one.
        inner = dims if isinstance(dims, dict) else {}
        dia = (_number(f.get("dia_mm")) or _number(f.get("diameter_mm"))
               or _number(inner.get("dia_mm")) or _number(inner.get("diameter_mm")))
        if dia and inner:
            f["dia_mm"] = dia
        if len(pair) == 2 and all(pair):
            a, b = pair
        elif dia:
            a = b = dia
        else:
            a, b = _number(f.get("width_mm")), _number(f.get("height_mm"))
        floor = (_estimated_floor(name, width)
                 if str(f.get("source") or "assumed").lower() not in (
                     "user", "research") else None)
        if floor and not (dia and len(pair) != 2):
            grown = (max(a or 0, floor[0]), max(b or 0, floor[1]))
            if grown != (a, b):
                f.setdefault("estimated_mm", [a, b])
                a, b = grown
        elif floor and dia and dia < min(floor):
            f.setdefault("estimated_mm", [dia])
            f["dia_mm"] = min(floor)
        face = ARTICLE_SIDES[side]
        ox, oy = ax - length / 2.0, ay - width / 2.0
        for key in ("face", "along_mm", "z_mm", "across_mm"):
            f.pop(key, None)
        f["face"] = face
        if face[1] == "Z":
            f.update(along_mm=round(ox, 3), across_mm=round(oy, 3))
        else:
            f.update(along_mm=round(oy if face[1] == "X" else ox, 3),
                     z_mm=round(lift + az, 3))
        if a and b and not (dia and len(pair) != 2):
            f.update(width_mm=round(a, 3), height_mm=round(b, 3))
            f.pop("dia_mm", None)
            f.pop("diameter_mm", None)
        out.append(f)
    # THE HARNESS MAKES NO FAULT THE SPEC DID NOT HAVE. A grown opening that
    # now overlaps another on its face (20261014_194041's 2 mm microphone,
    # 3 mm from the USB-C) goes back to the size the spec estimated.
    for i, f in enumerate(out):
        was = f.get("estimated_mm") if isinstance(f, dict) else None
        if not was:
            continue
        mine = spec_opening_place(f)
        others = [spec_opening_place(g) for j, g in enumerate(out) if j != i]
        if mine and any(o and o["face"] == mine["face"]
                        and abs(o["along"] - mine["along"]) < (o["w"] + mine["w"]) / 2
                        and abs(o["level"] - mine["level"]) < (o["h"] + mine["h"]) / 2
                        for o in others):
            g = {k: v for k, v in f.items() if k != "estimated_mm"}
            if len(was) == 2:
                g.update(width_mm=was[0], height_mm=was[1])
            else:
                g["dia_mm"] = was[0]
            out[i] = g
    return dict(spec, features=out), problems


def opening_pocket_args(place: dict, bbox: dict) -> tuple[dict | None, str]:
    """The `face_pocket` slots that cut a spec opening into a body as built.

    THE SPEC'S FRAME, TURNED INTO WORLD COORDINATES BY ARITHMETIC. A spec
    places an opening on the part itself: a wall, an offset from that wall's
    centre line, and a height above the part's outside bottom (or, on a top
    or bottom face, offsets from its centre). `face_pocket` takes a face word
    and a world point. 20261013_154755's iPhone case went through that
    conversion three times, by model, in three frames: the spec's
    `z_mm: 84` became a plan's `Y=volume_up_z`, a builder's
    `Y_case = -73.8 + z_mm`, and, after a rewind, the original 84 again — off
    a part whose walls end at 75.8. Every one of those is a sum the harness
    can do once, against the body's own bounding box (*bbox*, the state's
    `bounding_box_mm`), so nothing downstream has a frame to get wrong.

    Returns (slots without body_name, depth or through; "") or (None, why):
    an opening that does not fit on its face of THIS body is refused rather
    than moved, because a part turned the other way round from the spec, or
    a spec that is simply wrong, is not something arithmetic can settle.
    """
    try:
        lo = [float(v) for v in bbox["min"]]
        hi = [float(v) for v in bbox["max"]]
    except (KeyError, TypeError, ValueError):
        return None, "the body has no bounding box to place the opening on"
    if len(lo) != 3 or len(hi) != 3:
        return None, "the body has no bounding box to place the opening on"
    face, along, level = place["face"], place["along"], place["level"]
    w, h = place["w"], place["h"]
    centre = [(a + b) / 2.0 for a, b in zip(lo, hi)]
    size = [b - a for a, b in zip(lo, hi)]
    axis = "XYZ".index(face[1])
    plane = hi[axis] if face[0] == "+" else lo[axis]
    slack = SPEC_POSITION_SLACK_MM
    if face[1] in "XY":
        run = 1 if face[1] == "X" else 0           # the axis the wall runs along
        point = [0.0, 0.0, lo[2] + level]
        point[run] = centre[run] + along
        point[axis] = plane
        if abs(along) + w / 2.0 > size[run] / 2.0 + slack:
            return None, (f"the {place['name']} opening on the {face} wall is "
                          f"{along:g} mm along it and {w:g} mm wide, but that "
                          f"wall of the part is {size[run]:g} mm long")
        if level - h / 2.0 < -slack or level + h / 2.0 > size[2] + slack:
            return None, (f"the {place['name']} opening on the {face} wall is "
                          f"{level:g} mm above the part's bottom and {h:g} mm "
                          f"tall, but the part is {size[2]:g} mm tall")
    else:
        point = [centre[0] + along, centre[1] + level, plane]
        if (abs(along) + w / 2.0 > size[0] / 2.0 + slack
                or abs(level) + h / 2.0 > size[1] / 2.0 + slack):
            return None, (f"the {place['name']} opening on the {face} face is "
                          f"at {along:g}, {level:g} from its centre and "
                          f"{w:g} x {h:g} mm, but that face of the part is "
                          f"{size[0]:g} x {size[1]:g} mm")
    word = {v: k for k, v in _SPEC_FACE_WORDS.items()}[face]
    slots = {"face": word, "center_x_mm": round(point[0], 3),
             "center_y_mm": round(point[1], 3), "center_z_mm": round(point[2], 3),
             "length_mm": round(w, 3)}
    if place.get("round"):
        slots["shape"] = "round"
    else:
        slots.update(shape="rect", width_mm=round(h, 3))
    return slots, ""


#: Where a screened handheld's features are, in the case's frame (it lies on
#: its back, face +Z, its length along X): (what, faces it may be on).
_DEVICE_FACES = (
    (re.compile(r"usb|charg|lightning|connector|\bport\b", re.I), ("-X", "+X"),
     "a connector is on an END of the device (its bottom, -X), never its face, "
     "its back or a long side"),
    (re.compile(r"button|volume|switch|power|action|\bside\b", re.I), ("-Y", "+Y"),
     "a button is on a long SIDE (±Y)"),
    (re.compile(r"^(?=.*(?:camera|flash|lens))(?!.*front)", re.I), ("-Z",),
     "a rear camera or flash is on the BACK (-Z)"),
)


def _device_face_findings(spec: dict, brief: str | None) -> list[Finding]:
    """A screened device's features placed on faces the device has none on.

    20261013_212729's spec put the iPhone 16's USB-C and speakers on -Z (its
    back) and its rear camera on the -X end; the prompt states which way the
    phone lies, and the model did not keep to it. Only for a case round a
    device used through its face, whose `article` names it.
    """
    art = spec.get("article") if isinstance(spec.get("article"), dict) else {}
    # The brief names the device too: this runs on the spec as WRITTEN, and
    # the harness records the article only after it (20261013_223041's
    # camera on +Z went unreported that way).
    named = str(art.get("what") or "") or (brief or "").split("own words:")[-1]
    if not (_SCREEN_DEVICE.search(named) and _CARRIED_CASE.search(brief or "")):
        return []
    wrong = []
    for f in spec.get("features") or []:
        place = spec_opening_place(f) if isinstance(f, dict) else None
        if not place:
            continue
        for rx, faces, why in _DEVICE_FACES:
            if rx.search(place["name"]):
                if place["face"] not in faces:
                    wrong.append(f"the {place['name']} on {place['face']} ({why})")
                break
    if not wrong:
        return []
    return [Finding(
        "D9",
        "Openings on faces the device has no such feature on: " + "; ".join(wrong)
        + ". In the case's frame the device lies on its back with its screen +Z "
        "and its length along X, bottom end at -X: its left edge is +Y, its "
        "right edge -Y, its back -Z.", blocking=True)]


def spec_findings(requirements: dict | None,
                  brief: str | None = None) -> list[Finding]:
    """The SPEC contradicting the user, or a frame too small for its gears.

    Everything else in this module judges a plan against the spec; nothing
    judged the spec, and the spec is what every later stage — the planner, the
    reviewer, this module's own `_gear_feature_findings` — treats as
    authoritative. 20260923_182347 is the whole cost in one run:
    requirementsAgent listed four gears for a brief asking for three, and a
    148 x 12 mm plate under gears up to 63 mm across (its own assumption:
    "width 12 mm to accommodate gear face plus 2 mm clearance", the face width
    read as the plate's width). The planner paused to ask, was told three
    twice, and was then blocked by the gate for building three; the reviewer
    told it to shrink its correctly sized plate to 12 mm.

    Two claims, both arithmetic on the spec's own numbers, both CERTAIN:
    a gear count the user's own words contradict, and a frame whose SHORT
    side is narrower than its biggest gear's tip circle (whatever the layout,
    a gear wider than the plate overhangs it). Anything subtler — a line of
    gears longer than the plate, say — depends on a layout the spec does not
    state, and stays unsaid. Meant for requirementsAgent, which can fix it.
    """
    findings: list[Finding] = []
    spec = requirements or {}
    # Openings placed on the ARTICLE are judged where they land on the case.
    placed = place_on_article(spec)
    if placed:
        spec, misplaced = placed
        findings += [Finding("D9", f"{p}.", blocking=True) for p in misplaced]
    listed = _spec_gear_count(spec)
    asked = brief_gear_count(brief)
    # A DOUBLE gear is two gears on one axle, and a spec may list it as one
    # feature or as one per level: "six double gears" is six or twelve.
    # 20260924_132329 listed twelve, was told the brief asked for six, and
    # answered with six plain 20-tooth gears — the doubles gone.
    agrees = {asked, 2 * asked} if asked and _DOUBLE_GEAR.search(brief or "") \
        else {asked}
    if asked and listed and listed not in agrees:
        findings.append(Finding(
            "D9",
            f"the brief asks for {asked} gear(s) and the spec's features list "
            f"{listed}. List exactly one gear feature per gear the user asked "
            f"for — the user's count wins.", blocking=True))
    tips = _gear_tip_dias(spec)
    where = " ".join([str(spec.get("part", "")), brief or ""]).lower()
    frame = (re.search(r"\b(plate)\b", where)
             or re.search(r"\b(base|frame|board|bracket|housing|panel)\b", where))
    dims = spec.get("dimensions_mm") if isinstance(spec.get("dimensions_mm"),
                                                   dict) else {}
    sides = [v for k, v in ((k, _number(v)) for k, v in dims.items())
             if v and re.search(r"length|width|depth|^x$|^y$", str(k), re.I)]
    if tips and frame and len(sides) >= 2 and min(sides) < max(tips):
        findings.append(Finding(
            "D9",
            f"the {frame.group(1)} is {min(sides):g} mm across at its narrowest, "
            f"and the largest gear's tip circle is {max(tips):g} mm (module x "
            f"(teeth + 2)) — a gear wider than the {frame.group(1)} hangs off "
            f"it. Size the {frame.group(1)} to span every tip circle with a "
            f"margin; the gears' face width is their THICKNESS, not the "
            f"{frame.group(1)}'s width.", blocking=True))
    for problem in spec_opening_problems(spec):
        findings.append(Finding("D9", f"{problem}.", blocking=True))
    findings += _device_face_findings(spec, brief)
    if needs_article(spec, brief):
        findings.append(Finding(
            "D9",
            "the brief asks for a part that holds something and the spec "
            "records no `article`, so nothing downstream can size a pocket "
            "against it or check it can be taken out. Record what it holds "
            "in `article`: its three real sizes (the LARGEST a real one comes "
            "in — the upper end where the research gives a range) and how "
            "many.", blocking=True))
    height = _spec_height(spec)
    floorless = [f for f in _spec_cavities(spec)
                 if height and _number(f["depth_mm"]) >= height - 0.05]
    if floorless:
        deep = max(_number(f["depth_mm"]) for f in floorless)
        findings.append(Finding(
            "D9",
            f"{len(floorless)} blind pocket(s) are {deep:g} mm deep in a part "
            f"{height:g} mm tall, so they leave no floor: whatever stands in "
            f"them falls through. Make the part taller than its deepest "
            f"pocket by a floor (2 mm or more), or the pockets shallower.",
            blocking=True))
    return findings


#: A measurement in the user's own words: the size is theirs, and the harness
#: does not rewrite it however it compares with the gears.
_BRIEF_MEASUREMENT = re.compile(r"\d+(?:\.\d+)?\s*(?:mm|cm|in\b|inch|\")", re.I)


def widen_frame(requirements: dict | None,
                brief: str | None = None) -> tuple[dict, str] | None:
    """The spec with its frame widened to span its gears, and a note saying so.

    `spec_findings` sends a too-narrow frame back to requirementsAgent once,
    and 20260923_185027 showed that is not enough: told "the plate is 8 mm
    across and the largest gear's tip circle is 44 mm", it answered with a
    20 mm plate under a 64 mm gear, its assumption again reading "width ... to
    accommodate gear face width". Four gear runs out of four made the same
    mistake, so a second prompt is not the fix.

    The correction is arithmetic on the spec's OWN numbers and the knowledge's
    own rule, the rule `gear_train` applies to the plate it builds: the short
    side becomes the largest tip circle plus max(5, 2 x module) either side.
    Only that side, because it is the one claim certain for any layout; how
    LONG a plate a line of gears needs depends on a layout the spec does not
    state. And never when the user gave a size — their number always wins,
    and the finding then goes on to the gate instead.
    """
    spec = requirements or {}
    if _BRIEF_MEASUREMENT.search(brief or ""):
        return None
    tips = _gear_tip_dias(spec)
    dims = spec.get("dimensions_mm")
    if not tips or not isinstance(dims, dict):
        return None
    where = " ".join([str(spec.get("part", "")), brief or ""]).lower()
    if not re.search(r"\b(plate|base|frame|board|bracket|housing|panel)\b", where):
        return None
    sides = {k: _number(v) for k, v in dims.items()
             if _number(v) and re.search(r"length|width|depth|^x$|^y$",
                                          str(k), re.I)}
    if len(sides) < 2:
        return None
    key = min(sides, key=sides.get)
    if sides[key] >= max(tips):
        return None
    modules = [_number(f.get("module_mm")) or 0
               for f in spec.get("features") or [] if isinstance(f, dict)]
    margin = max(5.0, 2.0 * max(modules or [0]))
    wanted = float(math.ceil(max(tips) + 2 * margin))
    note = (f"{key} {sides[key]:g} mm raised to {wanted:g} mm by the harness: "
            f"the largest gear's tip circle is {max(tips):g} mm and the frame "
            f"spans it with a {margin:g} mm margin either side")
    fixed = dict(spec)
    fixed["dimensions_mm"] = dict(dims, **{key: wanted})
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


def _gear_feature_findings(plan: dict | None,
                           requirements: dict | None,
                           brief: str | None = None) -> list[Finding]:
    """The spec lists gears and the plan builds fewer with [spur_gear].

    20260923_135157, the first gear train anybody asked for: the spec listed
    three gears as `{"type": "gear", "teeth": 20, ...}` exactly as
    requirementsAgent is told to, and the plan built each one as a revolved
    CYLINDER and joined it into the plate. A cylinder has no teeth and a gear
    fused to its base cannot turn; the reviewer approved it, and every
    measured check passed it — a toothless disc and a gear have the same
    envelope, the same stance and the same genus. `_mechanism_findings` went
    quiet on the word "clearance" in "clearance hole", which is its wide
    silencer doing what it was built to do.

    BLOCKING, because the claim is certain rather than read out of prose:
    [spur_gear] is the only thing in this system that cuts a tooth, the
    knowledge says never to compose teeth from primitives, and the count is
    of the spec's own feature TYPES against the steps' own markers. At the
    revision cap it falls through to the builder like any other finding.
    """
    wanted = _spec_gear_count(requirements)
    # The user's own count wins over the list the spec made of it.
    if wanted:
        wanted = brief_gear_count(brief) or wanted
    if not wanted:
        return []
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    built = sum(1 for line in lines
                if fusion_actions.step_action(line) == "spur_gear")
    trains = [line for line in lines
              if fusion_actions.step_action(line) == "gear_train"]
    # THE USER ASKED FOR DOUBLE GEARS AND THE TRAIN BUILDS NONE. A double is
    # `lower/upper` in the teeth; without one, the train is single gears on
    # one level however the list reads. 20260924_133808's replan wrote the
    # six doubles as twelve tooth counts, [40,15,40,15,...] — a flat chain of
    # alternating sizes with no gear on a second level. CERTAIN: the double is
    # in the user's or the spec's words, and no pair and no [stack_gear] is in
    # the plan.
    spec_text = " ".join([str((requirements or {}).get("part", ""))]
                         + [str(f.get("type", "")) for f in
                            (requirements or {}).get("features") or []
                            if isinstance(f, dict)])
    if trains and (_DOUBLE_GEAR.search(brief or "")
                   or _DOUBLE_GEAR.search(spec_text)) \
            and not any(re.search(r"[\w)]\s*/\s*[\w(]", t) for t in trains) \
            and not any(fusion_actions.step_action(line) == "stack_gear"
                        for line in lines):
        return [Finding(
            "D5",
            "the user asked for DOUBLE gears and the [gear_train] step "
            "builds none: a double is written lower/upper in its teeth "
            "(e.g. 15, 40/15, 40/15, 40 — one entry per axle), and a flat "
            "list of counts is single gears on one level. Each double is "
            "driven through its lower gear and drives the next one level up; "
            "angles_deg has one entry fewer than the axles.",
            blocking=True)]
    # BUILT AND NEVER ASSEMBLED. `assemble no` files, joints and links
    # nothing, so without an [assemble_gears] after it the gears are loose
    # bodies with no axis to turn about and no mesh between them — a model
    # of a gear train that cannot move. 20260924_140329 wrote exactly that,
    # then joined everything into one solid. CERTAIN from the markers.
    unassembled = [i for i, line in enumerate(lines, start=1)
                   if fusion_actions.step_action(line) == "gear_train"
                   and re.search(r"assemble\W{0,3}no\b", line, re.I)]
    if unassembled and not any(
            fusion_actions.step_action(line) == "assemble_gears"
            for line in lines[unassembled[0]:]):
        return [Finding(
            "D5",
            f"step {unassembled[0]} builds the gear train with assemble no — "
            f"loose gears, no joints, no links — and no [assemble_gears] step "
            f"follows, so nothing ever turns. Finish the design with ONE "
            f"[assemble_gears] step (frame_body, every gear by name) after "
            f"anything that is joined into a gear. Never [combine] gears "
            f"into one solid or into the frame: a gear fused to anything but "
            f"its own add-ons cannot turn.",
            blocking=True)]
    # A [gear_train] step builds every gear it lists — and states its own
    # joints and links — so a plan carrying one has built the spec's gears.
    if trains:
        return []
    if built >= wanted:
        return []
    return [Finding(
        "D5",
        f"the spec lists {wanted} gear(s) and the plan builds {built} with "
        f"[spur_gear]. A gear is a [spur_gear] step — a revolved or extruded "
        f"disc has no teeth, and a gear joined into its base cannot turn. "
        f"Gears that mesh on one plate are ONE [gear_train] step, which "
        f"builds the plate, the gears, their parts, joints and links. Only "
        f"gears on separate frames are composed: [spur_gear] each (axle_into "
        f"its frame, mesh_with its partner), file it, [joint] it revolute "
        f"at_gear, and [motion_link] each meshing pair."
        + (" The user asked for DOUBLE gears: write each as lower/upper teeth "
           "in the [gear_train] (e.g. 15, 40/15, 40/15, 40, one entry per "
           "axle), never two gears joined with [combine]; angles_deg "
           "60,-60,60 lays one chain in a two-wide zig-zag."
           if _DOUBLE_GEAR.search(brief or "") else ""),
        blocking=True)]


#: A step that MOVES a body some earlier step already made: the verb, then the
#: body's quoted name. The verb has to be followed by the NAME, which is what
#: separates "Position 'LidBlank' so its bottom face sits on 'Box'" (a move)
#: from "two holes positioned 15 mm from the corner" and "[rod] ... Position
#: its centreline at the back face" (a placement stated in the step that makes
#: the thing, which is exactly what is wanted).
_MOVE_STEP = re.compile(
    r"\b(position|move|translate|relocate|shift|place)\w*\s+(?:the\s+)?"
    r"['\"`]([A-Z][\w .\-]*)['\"`]", re.I)


def _stands_at_actions() -> list[str]:
    """The body-makers that build from a stated height — the lever this
    finding names. Derived from the catalog, the rule `_root_scoped_actions`
    follows, so the list in the sentence cannot go stale."""
    return [a.id for a in fusion_actions.ACTIONS
            if "body" in a.tags and any(s.name == "base_z_mm" for s in a.slots)]


def _move_step_findings(plan: dict | None) -> list[Finding]:
    """A step that moves, translates or positions a body after it is made.

    NOTHING IN THE CATALOG MOVES A BODY, and the planner was never told so.
    It is shown no slots, so `base_z_mm` — the one slot that decides where a
    solid stands — was invisible to it, and 14 of the 104 logged plans (in six
    runs) built a piece at z=0 and then wrote a step to put it somewhere else:
    every hinge plan's lid inside its base, a neck under its body, a lid inside
    its bottle. What that step costs is on record, because the builder has to
    hand-write a `moveFeatures` call it keeps getting wrong:
    20260819_185559 spent five scripts on one move, 20260911_101623 six (two
    of them printing "Failed" and recorded as successes), 20260910_204238's
    died on "invalid transform".

    THE FIX IS UPSTREAM of this check — `fusion_actions.planner_view` now
    prints STANDS_AT_LINE under every body-maker that takes a start height —
    and this is the backstop that says so in the plan's own terms when the
    planner writes one anyway.

    ADVISORY. A move is expensive, not impossible: the builder can write one,
    and has. The blocking tier is for a step that cannot run.

    Replayed over the 104 logged plans before shipping: see CLAUDE.md for the
    count and the hand check of every firing.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    findings: list[Finding] = []
    makers = ", ".join(f"[{a}]" for a in _stands_at_actions())
    for index, line in enumerate(lines, start=1):
        match = _MOVE_STEP.search(line)
        if not match:
            continue
        findings.append(Finding(
            "D9",
            f"step {index} moves '{match.group(2)}' after it is made "
            f"(\"{match.group(1)} '{match.group(2)}'\"). Nothing in this "
            f"catalog moves a body, so this is left to a hand-written script, "
            f"and in the logged record those have cost builds several failed "
            f"steps each. Build the piece where it goes: state the height its "
            f"underside starts at in the step that MAKES it — {makers} take a "
            f"start height (base_z_mm) — and for a piece that sits on another, "
            f"that height is the other piece's top.",
            blocking=False))
    return findings


#: Body-makers whose section is NOT a circle, so no feature turned about the Z
#: axis can follow their side. `extrude_polygon` is deliberately absent: a
#: twelve-sided knob is round enough for a grip band, and a word struck off
#: here costs a catch where one too many costs a correct plan a round.
_SQUARE_MAKERS = frozenset({"extrude_rectangle", "extrude_outline",
                            "extrude_ellipse"})


def _ring_actions() -> set[str]:
    """Actions that turn their feature about the Z axis round a body and read
    its outer DIAMETER to do it — `groove`, `flute_band`, `radial_ribs`,
    `perforate_surface` today. Derived from that slot rather than listed, so an
    action added later that takes the body's surface diameter is covered the
    day it lands."""
    return {a.id for a in fusion_actions.ACTIONS
            if any(s.name in ("surface_dia_mm", "surface_dia_bottom_mm")
                   for s in a.slots)}


def _ring_on_square_findings(plan: dict | None) -> list[Finding]:
    """A ring feature — [groove], [flute_band] — on a body with flat sides.

    `groove` turns a ring about the Z axis at the body's own diameter. On a
    solid of revolution that is a band round the side; on a rectangular box it
    is a circle cutting arcs through the corners, and it is never a lip along
    the edge. Its planner note said "the lip-and-groove joint that makes a lid
    self-locate" and `SIGNATURE_MOVES` offered that joint to the Enclosure
    family — a box — so 20260911_101623's first two plans cut a [groove] into
    "the front face (Y = 0) of 'Box'" and raised another on the lid. Both
    texts are corrected; this is the arithmetic behind them.

    THE BODY'S LINEAGE IS READ OFF THE PLAN'S OWN MARKED STEPS: a name a
    `_SQUARE_MAKERS` step produces is square, and a later step that produces a
    new name from square inputs only ("Shell 'BoxBase' -> solid 'Box'") passes
    it on. Anything mixed or unknown is NOT square — a round cup joined to a
    square foot can legitimately carry a band round the cup — so every doubt
    makes this quieter.

    BLOCKING, because the claim is certain rather than likely: the action's
    template builds a ring about Z and nothing else, so the step cannot make
    what it says on a body with flat sides. That is `_action_findings`'
    footing — a step that cannot run as written. Replayed over the record
    before shipping; see CLAUDE.md.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    rings = _ring_actions()
    not_bodies = _slot_value_words()
    square: dict[str, tuple[int, str]] = {}     # name -> (step, maker action)
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS. This finding BLOCKS, so reading a mention
        # as a use is the worst shape it could have: the remedy it prints is
        # "use an [extrude_rectangle] lip instead", and a plan that takes that
        # advice and says why ("[groove] cannot follow a rectangular edge")
        # would be blocked by the very check that asked for it.
        performs = fusion_actions.step_action(line)
        if performs is None:
            continue
        words = [w for w in re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line)
                 if w.lower() not in not_bodies]
        results = [m.group(1) or m.group(2)
                   for m in _STEP_RESULT.finditer(line)]
        if performs in rings:
            for word in dict.fromkeys(words):
                if word in square:
                    made_at, maker = square[word]
                    findings.append(Finding(
                        "D9",
                        f"step {index} runs [{performs}] on '{word}', which "
                        f"step {made_at} made with [{maker}] — a body with "
                        f"flat sides. [{performs}] turns its feature about "
                        f"the Z axis at the body's diameter, so on this body "
                        f"it cuts arcs through the corners and never follows "
                        f"an edge. Use it only on a solid of revolution. A lid "
                        f"that locates on a rectangular box is an "
                        f"[extrude_rectangle] lip standing down from the lid, "
                        f"inset inside the opening by the clearance per side "
                        f"and joined to it with [combine].",
                        blocking=True))
            continue
        if performs in _SQUARE_MAKERS:
            # Only the name the step says it PRODUCES ("-> solid 'Box'"). A
            # maker step that quotes a neighbour ("a foot block under 'Mug'")
            # without stating a result would otherwise mark the neighbour
            # square, and a later band round a revolved mug would be refused.
            for word in results:
                square[word] = (index, performs)
            continue
        inputs = [w for w in words if w not in results]
        for word in results:
            if inputs and all(w in square for w in inputs):
                square[word] = square[inputs[0]]
            else:
                square.pop(word, None)
    return findings


#: A face [cut_pocket] cannot reach, or a shape it cannot draw. The template
#: sketches a RECTANGLE on a plane below the body's top and cuts UP through
#: the top, so the only face a pocket opens into is the top one.
_POCKET_OTHER_FACE = re.compile(
    r"\b(?:bottom|base|under|front|back|rear|side|end|outer)[\s-]*"
    r"(?:face|surface)\b|\bunderside\b", re.I)
_POCKET_ROUND = re.compile(r"\bcircle\b|\bcircular\b|\bround pocket\b", re.I)


def _pocket_reach_findings(plan: dict | None) -> list[Finding]:
    """A [cut_pocket] asked for a face other than the top, or for a circle.

    THE NOTE INVITED IT. `cut_pocket`'s planner note read "For a recess, a
    battery bay, a lid rebate" — and a lid rebate is on the lid's UNDERSIDE —
    while the template cuts a rectangle down into the top face and nothing
    else. Of the 35 [cut_pocket] steps in the logged record, 23 asked for the
    base face, the bottom of a lid, a front face or the outer surface of a
    mug, or for a circle. Five of them (four runs:
    20260910_151335, 20260910_181603, 20260910_192750 twice,
    20260911_143823) were written after `face_pocket` landed on 2026-08-29,
    so the action that does it existed and was not chosen.

    BLOCKING, because the claim is about the action, not a guess about the
    part: a marked [cut_pocket] step asking for the underside gets a pocket
    in the TOP, and one asking for a circle gets a rectangle. The step
    cannot make what it says, which is `_action_findings`' footing. Two
    phrases only, both direct: a named face other than the top, and a circle.
    Replayed over the record before shipping; see CLAUDE.md.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS. Blocking, and its own remedy is "use
        # [face_pocket]" — so a step that does exactly that and names the
        # action it rejected would otherwise be blocked for complying.
        if fusion_actions.step_action(line) != "cut_pocket":
            continue
        face = _POCKET_OTHER_FACE.search(line)
        round_ = _POCKET_ROUND.search(line)
        if not (face or round_):
            continue
        asked = " and ".join(part for part in (
            f"the {face.group(0).lower()}" if face else "",
            "a round pocket" if round_ else "") if part)
        findings.append(Finding(
            "D9",
            f"step {index} asks [cut_pocket] for {asked}. [cut_pocket] cuts a "
            f"RECTANGLE down into the TOP face and nowhere else, so this step "
            f"cannot make what it says: the pocket would land in the top, or "
            f"come out square. A pocket in the underside, a side or an end, "
            f"or a round one, is [face_pocket] — it picks the face by which "
            f"way it looks (bottom, front, ...) and cuts inward, rectangular "
            f"or round.",
            blocking=True))
    return findings


#: A [slot_cut] asked for a wall rather than the top: a side face or wall the
#: slot is to be cut ON or THROUGH, or a centre stated at a HEIGHT — the action
#: takes an X and a Y and has nowhere to put a Z.
_SLOT_SIDE = re.compile(
    r"\b(?:on|in|into|through)\s+(?:the\s+|a\s+|an\s+|one\s+)?"
    r"(?:outer\s+|long\s+|short\s+)?"
    r"(?:front|back|rear|side|end|outer)[\s-]*(?:face|surface|wall)\b"
    r"|\bface\s+at\s+[XY]\s*=", re.I)
_SLOT_HEIGHT = re.compile(r"\bcent(?:er|re)d?\b[^.;]*\bZ\s*=", re.I)


def _slot_reach_findings(plan: dict | None) -> list[Finding]:
    """A [slot_cut] asked to cut a side wall, which it cannot reach.

    `slot_cut` sketches on a plane square to Z and cuts straight down. Its
    note never said so, and 20261002_145745's planner asked it for the GPIO
    opening in a case's side wall: "on outer face at Y = -external_width/2 ...
    centered at X=0, Z=7.5". The action took a notch out of the wall's top
    edge and refused itself twice, the builder cut the opening another way,
    and thirty-five steps later bounced the finished build to the planner
    over that step — which then replanned it with another action that could
    not do it either.

    BLOCKING on `_pocket_reach_findings`' footing: the claim is about the
    action, the step cannot make what it says, and the remedy names the
    action that can. Two direct phrases only — a side face or wall the slot
    is cut on or through, and a centre given a Z.
    """
    findings: list[Finding] = []
    for index, line in enumerate(_step_lines(plan), start=1):
        if fusion_actions.step_action(line) != "slot_cut":
            continue
        side = _SLOT_SIDE.search(line)
        height = _SLOT_HEIGHT.search(line)
        if not (side or height):
            continue
        asked = (f"\"{' '.join(side.group(0).split())}\"" if side
                 else "a centre stated at a height (Z=)")
        findings.append(Finding(
            "D9",
            f"step {index} asks [slot_cut] for {asked}. [slot_cut] cuts "
            f"straight DOWN from the top face, along Z: its centre is an X "
            f"and a Y, and it cannot open a side wall — it would notch the "
            f"wall's top edge and be refused. An opening in a wall is "
            f"[face_pocket] with `through`, on the face the wall looks out of "
            f"(front, back, left, right), centred at its X, Y and Z, with a "
            f"depth of that wall's thickness.",
            blocking=True))
    return findings


def _step_lines(plan: dict | None) -> list[str]:
    steps = (plan or {}).get("steps")
    return ([steps] if isinstance(steps, str)
            else [s for s in steps if isinstance(s, str)]
            if isinstance(steps, list) else [])


_SIDE_FACE = re.compile(
    r"\b(?:front|back|rear|left|right|side|end|outer)[\s-]*(?:face|surface|wall)\b"
    r"|\bface\s+at\s+[XY]\s*=", re.I)
_SAYS_THROUGH = re.compile(r"\bthrough\b", re.I)


def _wall_window_findings(plan: dict | None) -> list[Finding]:
    """A [face_pocket] as deep as the shelled wall it is cut into, not said THROUGH.

    A pocket is blind, so a depth equal to the wall of a shelled body breaks
    into the cavity and the action refuses it. 20261002_145745's replan cut
    its GPIO opening with "[face_pocket] ... depth wall_thickness" on a body
    step 3 had shelled at `wall_thickness`; the builder met the refusal three
    times across two builds. Both numbers are in the plan.

    Read off the plan's own words: the body a [shell_body] step shelled and
    the wall it stated, then a [face_pocket] on a SIDE face of that body
    whose depth resolves to at least that wall, in a step that does not say
    "through". ADVISORY: the depth and the wall come out of prose.
    """
    raw = (plan or {}).get("parameters")
    params = {_dim_name(p.get("name")): p.get("value_mm")
              for p in (raw if isinstance(raw, list) else [])
              if isinstance(p, dict) and p.get("name")}

    def value(term):
        return _eval_coord(term.strip().strip("()"), params) if term else None

    shelled: dict[str, tuple[int, float]] = {}
    findings: list[Finding] = []
    for index, line in enumerate(_step_lines(plan), start=1):
        performs = fusion_actions.step_action(line)
        words = re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line)
        if performs == "shell_body":
            wall = _SHELL_WALL.search(line)
            thickness = value(wall.group(1)) if wall else None
            if thickness:
                for word in words:
                    shelled[word] = (index, thickness)
            continue
        if performs != "face_pocket" or _SAYS_THROUGH.search(line):
            continue
        if not _SIDE_FACE.search(line):
            continue
        depth_match = _DEPTH_TERM.search(line)
        depth = value(depth_match.group(1)) if depth_match else None
        if depth is None:
            continue
        for word in dict.fromkeys(words):
            if word not in shelled:
                continue
            at, wall = shelled[word]
            if depth >= wall - 0.01:
                findings.append(Finding(
                    "D9",
                    f"step {index} cuts a {depth:g} mm [face_pocket] into a "
                    f"side of '{word}', which step {at} shelled to a "
                    f"{wall:g} mm wall — so it breaks into the cavity, and a "
                    f"blind pocket is refused for that. If it is meant to be "
                    f"an opening through the wall, say THROUGH in the step "
                    f"(the action's `through` slot); if it is a recess, make "
                    f"it shallower than the wall.",
                    blocking=False))
    return findings


#: One dimension in a step: a parenthesised expression, a parameter name or a
#: number, with an optional unit.
_DIM_TERM = r"(\([^()]*\)|[A-Za-z_]\w*|\d+(?:\.\d+)?)(?:\s*mm)?"
#: Three dimensions in a row, "A x B x C" or "A by B by C". The third is the
#: depth of a pocket and the height of a block. Only a chain of three counts —
#: a lone "by" is prose ("offset downward by wall"), and reading it as a
#: height gave the wrong answer on the very plan this check exists for.
_DIM_TRIPLE = re.compile(
    rf"{_DIM_TERM}\s*(?:×|\bx\b|\bby\b)\s*{_DIM_TERM}\s*(?:×|\bx\b|\bby\b)\s*"
    rf"{_DIM_TERM}", re.I)
_DEPTH_TERM = re.compile(rf"\bdepth\s*(?:=|:|of|to)?\s*{_DIM_TERM}", re.I)
_EXTRUDE_TERM = re.compile(
    rf"\bextrude[sd]?\s+(?:it\s+)?(?:upward\s+|up\s+)?(?:to\s+|by\s+)?"
    rf"{_DIM_TERM}", re.I)
_EXTRUDERS = frozenset({"extrude_rectangle", "extrude_outline",
                        "extrude_ellipse", "extrude_polygon"})
_TOP_OR_BOTTOM = re.compile(
    r"\b(?:top|bottom|base|under)[\s-]*(?:face|surface)\b|\bunderside\b", re.I)
#: The wall a [shell_body] step states: "with wall_thickness", "wall 2",
#: "to a 2 mm wall".
_SHELL_WALL = re.compile(
    rf"\b(?:with|wall(?:[\s_]*thickness)?|to\s+a)\s*(?:=|:|of)?\s*{_DIM_TERM}", re.I)


def _through_pocket_findings(plan: dict | None) -> list[Finding]:
    """A [cut_pocket] as deep as the block it is cut into is thick.

    THE KNOWLEDGE WAS IN THE PROMPT AND THE SUM WAS NOT DONE. After the note
    said in capitals that a pocket is blind and a depth as deep as the body
    is refused, 20260911_143823's first plan still cut a
    `finger_notch_depth_mm` = 2 pocket into a `lid_thickness_mm` = 2 lid.
    20260911_131053's three plans cut `lid_lip_depth` into a block extruded
    `lid_lip_depth` tall, and the builder spent five steps on it. So this is
    arithmetic rather than more prose: both numbers are in the plan, the
    action refuses the combination, and the planner can see neither fact
    until a builder has paid for it.

    Read off the plan's own words and its own parameter table, never
    invented: the pocket's depth ("depth X", else the third of "A x B x C"),
    the block's height from the marked extrude step that PRODUCES that name
    ("extrude upward X", else its own triple), both resolved with
    `_eval_coord`. Anything unreadable, a block some later [combine] may have
    grown, or a name no extrude made keeps it silent.

    ADVISORY: the claim about the action is certain, but the numbers come out
    of prose, and a parse is not a measurement. The template refuses the cut
    anyway, now in words that name the construction that works.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    raw = (plan or {}).get("parameters")
    # A non-list here is a malformed plan, not an empty table: iterating an
    # int raises, which is the bug `_parameters()` already paid for once.
    params = {_dim_name(p.get("name")): p.get("value_mm")
              for p in (raw if isinstance(raw, list) else [])
              if isinstance(p, dict) and p.get("name")}

    def value(term: str | None) -> float | None:
        if not term:
            return None
        return _eval_coord(term.strip().strip("()"), params)

    def third(line: str) -> str | None:
        found = list(_DIM_TRIPLE.finditer(line))
        return found[-1].group(3) if found else None

    blocks: dict[str, tuple[int, str, float]] = {}  # name -> step, maker, height
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS, never every action it mentions — see
        # `fusion_actions.step_action`.
        performs = fusion_actions.step_action(line)
        if performs is None:
            continue
        named = {performs}
        words = re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line)
        # A [face_pocket] in a SIDE is measured against the block's width,
        # not its height, so only the top and the underside are judged.
        if performs == "face_pocket" and _SAYS_THROUGH.search(line):
            continue                # a window, said so: the action allows it
        if performs in ("cut_pocket", "face_pocket") and (
                performs == "cut_pocket" or _TOP_OR_BOTTOM.search(line)):
            depth_match = _DEPTH_TERM.search(line)
            depth = value(depth_match.group(1) if depth_match else third(line))
            for word in dict.fromkeys(words):
                if word not in blocks or depth is None:
                    continue
                made_at, maker, height = blocks[word]
                if depth >= height - 0.01:
                    findings.append(Finding(
                        "D9",
                        f"step {index} cuts a {depth:g} mm [{performs}] into "
                        f"'{word}', which step {made_at} made {height:g} mm "
                        f"thick with [{maker}] — so it goes clean through, "
                        f"and [{performs}] refuses that: a pocket is blind. "
                        f"If the opening is meant to go through (a frame, a "
                        f"window, a rim round an open middle), make it a "
                        f"[face_pocket] that says THROUGH, or an "
                        f"[extrude_rectangle] standing through '{word}' with "
                        f"operation cut ([hole] if round). If it is a recess, "
                        f"make it shallower than "
                        f"the part.",
                        blocking=False))
            continue
        results = [m.group(1) or m.group(2)
                   for m in _STEP_RESULT.finditer(line)]
        if named & _EXTRUDERS:
            extrude = _EXTRUDE_TERM.search(line)
            height = value(third(line)) or value(
                extrude.group(1) if extrude else None)
            for word in results:
                if height:
                    blocks[word] = (index, sorted(named & _EXTRUDERS)[0],
                                    height)
                else:
                    blocks.pop(word, None)
            continue
        # Anything else that touches a block may have changed its height —
        # a join grows it — so what this step names is no longer known.
        for word in words:
            if "combine" in named:
                blocks.pop(word, None)
        for word in results:
            blocks.pop(word, None)
    return findings


#: Actions that CREATE a solid, derived from the catalog's own tags rather than
#: written out here — the rule `_root_scoped_actions` already follows, for its
#: reason: an action added later is covered the day it lands, and one renamed
#: cannot leave a stale name behind.
#:
#: `sweep_handle` is in by hand and is the one entry that is: it is tagged
#: `handle` rather than `body` because of what it is FOR, and it makes a solid
#: like any other body-maker. Getting that wrong would report every swept
#: handle's own name as a body the plan never made.
def _body_making_actions() -> set[str]:
    made = {a.id for a in fusion_actions.ACTIONS if "body" in a.tags}
    return made | {"sweep_handle"}


def plan_bodies(plan: dict | None) -> list[str]:
    """The solids a MARKED plan says it makes, in the order it makes them.

    The inventory a complex build needs and has never had. A plan that takes a
    hard form apart the way `CONSTRUCTION_STRATEGY` asks makes five or six
    named solids — the void as its own body, a wedge to subtract, a lid filed
    as its own part — and the builder sees a flat list of thirty steps with no
    statement anywhere of what should exist when it is finished. A piece
    silently never built is the one failure nothing downstream can catch: an
    object that was never taken apart measures exactly like one that was.

    Derived from the plan's own marked steps, so it costs no agent call and
    invents nothing. Same four rules that keep `_body_order_findings` quiet —
    marked steps only, maker actions only, a capitalised quoted token, and
    never a word the catalog itself uses as a slot value — because the two
    read the same convention out of the same prose and disagreeing about what
    a body name is would put a name in one and not the other.

    ORDERED AND DE-DUPLICATED rather than a set: the order is the build order,
    which is what makes the list readable beside a plan, and a plan that names
    the same solid in two maker steps has renamed or rebuilt it rather than
    made two.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    makers = _body_making_actions()
    not_bodies = _slot_value_words()
    out: list[str] = []
    for line in lines:
        # WHAT THE STEP PERFORMS: a step that merely cites a maker ("joint the
        # parts [extrude_rectangle] built") makes no body, and listing its
        # quoted names as pieces would tell the builder to expect solids the
        # plan never asked for.
        if fusion_actions.step_action(line) not in makers:
            continue
        for word in re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line):
            if word.lower() in not_bodies or word in out:
                continue
            out.append(word)
    return out


#: A quoted token in a consumer step that is NOT read as a body name.
#:
#: `emboss_text` is the whole of it, and it has to be: its label is a `text`
#: slot whose value is a quoted string a person reads — "350 ml", "Ø8" — so
#: every quoted token in one of its steps is ambiguous by construction, and
#: reading a label as a missing body is a fault reported in a correct plan.
#: `pin_socket` names two bodies AND creates the pin, so it is both consumer
#: and maker in one step; excluding it can only make this check quieter, which
#: is the right direction to be wrong in.
_NOT_A_BODY_CONSUMER = ("emboss_text", "pin_socket")


#: Words a step quotes that the CATALOG itself uses as a slot value, so they
#: name a face, a direction, a mode or an operation and never a body: 'front',
#: 'top', 'join', 'cut', 'z'. Derived from the catalog's own enum choices
#: rather than written out, the rule `_root_scoped_actions` already follows —
#: a choice added later is covered the day it lands.
#:
#: A `[face_pocket]` step legitimately reads "cut a pocket into the 'Front'
#: face of 'Block'", and without this the face is reported as a body the plan
#: never made — a fault raised against a correct plan, which is the failure
#: this module guards hardest against. The cost is that a body genuinely named
#: 'Back' or 'Top' is missed. That is the right way round: a word struck off
#: costs a finding, and firing wrongly costs a correct plan a whole round.
def _slot_value_words() -> set[str]:
    words = set()
    for action in fusion_actions.ACTIONS:
        for slot in action.slots:
            for choice in getattr(slot, "choices", None) or ():
                words.add(str(choice).lower())
    return words


#: A quoted name a step introduces as the body it PRODUCES. After an ARROW,
#: whatever words sit between: the record writes "-> hollow bottle 'Bottle'"
#: (20260820_170655), and a tighter form reported that as a body no step makes
#: in both of that run's plans. After "as" it stays tight — "as" is ordinary
#: English, and "as well as 'Lid'" is not a result.
_STEP_RESULT = re.compile(
    r"(?:→|->)[^'\"`\n]*['\"`]([A-Z][\w .\-]*)['\"`]"
    r"|\bas\s+(?:(?:a|an|one|the|new|single|fixed|moving)\s+)*"
    r"(?:body\s+|solid\s+)?['\"`]([A-Z][\w .\-]*)['\"`]", re.I)


def _body_order_findings(plan: dict | None) -> list[Finding]:
    """A step that works on a body no earlier step ever mentions.

    THIS IS THE CHECK THAT ONLY BITES ON A COMPLEX PLAN, which is exactly why
    it is worth having. A nine-step mug plan evolves ONE solid and cannot get
    this wrong; a plan that takes a hard form apart — the void as its own
    solid, a wedge to subtract, two primitives to union, a lid filed as its
    own part — carries five or six named bodies, and the step that fillets
    'BracketArm' when every earlier step called it 'Arm' is a step that cannot
    run. See THE SHAPE NO SINGLE ACTION MAKES: decomposition is what makes a
    difficult part buildable here, and this is the arithmetic that says the
    decomposition holds together.

    The error it earns in Fusion is `no body named X`, whose obvious reading is
    that the body was never built — so the recovery a builder reaches for is to
    build it again and leave a duplicate beside the original. That is the same
    false lesson `_filing_order_findings` exists to head off, arriving from the
    other direction: there the body exists and is out of reach, here it never
    existed under that name at all.

    CAUGHT AT THE GATE, where it costs no agent call and no build step, rather
    than in the builder at the measured 50-1000 s a call plus whatever the
    duplicate then confuses.

    Four things keep it quiet, and each closes a way of being wrong:

    * IT READS THE WHOLE PLAN, not a table of names the makers declared, and
      not only the steps before this one. A plan writes `-> body MugBody`
      unquoted as often as it quotes it, and a step that joins two solids and
      names the result introduces a name in its own step. So what is reported
      is a name the plan uses EXACTLY ONCE, in a step that only ever operates
      on a body that already exists — which is a name no step can have made.
      Reading only the earlier steps was tried first and reported the rename,
      which is a fault raised against a correct plan; the cost of reading the
      whole plan is that a step ordered before the one that makes its body is
      missed, and that is the right way round.
    * A STEP THAT MAKES A BODY IS NEVER JUDGED AS A CONSUMER. `revolve_profile`
      and its siblings take a name slot too — the name of the solid they are
      about to create — so reading them as consumers would report the first
      step of every marked plan.
    * A WORD THE CATALOG ITSELF USES AS A SLOT VALUE IS NOT A BODY — 'Front',
      'Top', 'Join', 'Z'. See `_slot_value_words`.
    * ONLY A CAPITALISED TOKEN COUNTS. A consumer step legitimately quotes
      things that are not bodies: the 'front' face, the 'top' plane, a 'slip'
      fit. Body names in this system's own plans, catalog and self-test are
      CamelCase — 'MugBody', 'BasePlate', 'Panel', 'Probe' — so the leading
      capital is the convention, and a plan that names a body 'base' is missed
      rather than misreported.
    * AND IT IS SCOPED TO MARKED STEPS, the discipline `_action_findings` and
      `_filing_order_findings` already follow: it can only ever speak about a
      plan that has said outright which action each step performs. An unmarked
      step could have made anything, and its text still introduces every name
      in it.

    ADVISORY. The claim itself is certain — an action cannot find a body the
    plan has never named — but this module's tier is set by the RECORD, and
    `self_correction_logs/` is gitignored and absent from a fresh checkout, so
    no false-positive rate has been measured over real plans. Replay it over a
    real record and promote it if it comes back silent. That is the same
    argument `_dropped_requirement_findings` makes.
    """
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    if not lines:
        return []

    makers = _body_making_actions()
    consumers = (_root_scoped_actions() - makers - set(_NOT_A_BODY_CONSUMER))
    not_bodies = _slot_value_words()

    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        # WHAT THE STEP PERFORMS, never every action it mentions.
        performs = fusion_actions.step_action(line)
        if performs not in consumers:
            continue
        elsewhere = "\n".join(lines[:index - 1] + lines[index:])
        words = re.findall(r"['\"`]([A-Z][\w .\-]*)['\"`]", line)
        # A name the step introduces as its RESULT — "join 'Tool' into
        # 'Target' → body 'Result'", or "... as 'Result'" — is made by the
        # step, not read by it. `combine` can name its result now, and
        # 20260910_181603's first plan wrote exactly that for two joins that
        # nothing used afterwards; this reported both as bodies no step made.
        results = {arrow or as_ for arrow, as_ in _STEP_RESULT.findall(line)}
        for word in sorted(set(words)):
            if word in elsewhere or word in results or word.lower() in not_bodies:
                continue
            findings.append(Finding(
                "D9",
                f"step {index} works on a body called '{word}', and no other "
                f"step in this plan mentions one by that name. Every action here "
                f"finds its body by name, so this step cannot run: Fusion "
                f"answers 'no body named {word}', which reads as the body never "
                f"having been built at all, and the builder's usual recovery is "
                f"to build a second one beside the original. Either add the step "
                f"that makes '{word}', or correct this step to the name the body "
                f"was actually given.",
                blocking=False))
    return findings


#: Words in the USER'S OWN REQUEST that assert one piece moves relative to
#: another, or comes off it. NARROW on purpose and in the loud direction: every
#: entry here has to mean relative motion or separability and nothing else, or
#: this reports a fault in a perfectly ordinary single-piece brief.
#:
#: `handle`, `grip` and `lid` are deliberately ABSENT. A handle does not move,
#: a grip is a place the hand goes — see A GRIP IS NOT A LOOP, where the bare
#: word cost 22 of the record's 43 blocking D3 findings — and a lid is a real
#: object somebody can ask for on its own, which `FAMILIES` has an entry for
#: and which is correctly built as one solid.
_MOVING_PARTS = (
    "hinge", "hinged", "pivot", "pivots", "pivoting", "swivel", "swivels",
    "axle", "spindle", "gear", "gears", "ratchet", "latch",
    "clasp", "detachable", "removable", "screws together", "screw together",
    "unscrew", "unscrews", "snaps together", "snap together", "comes apart",
    "takes apart", "two-part", "two part", "two-piece", "two piece",
    "multi-part", "moving part", "moving parts", "that opens", "which opens",
    "opens and closes",
)

#: Words in the PLAN that say it has thought about a second piece. WIDE on
#: purpose and in the quiet direction, the bargain `_negated`'s synonym lists
#: already make: a match here silences the finding, so a word too many costs a
#: catch and a word too few costs a correct plan a whole round at the measured
#: 138-700 s a planner call.
_DECOMPOSED = (
    "make_component", "unfile_component", "joint", "pin_socket",
    "component", "occurrence", "assembl", "sub-part", "subpart",
    "separate body", "separate solid", "second body", "its own body",
    "as a part", "two parts", "both parts", "mating", "clearance",
    "press fit", "press-fit", "snap fit", "snap-fit", "hinge", "pin",
    "grounded",
)


def _says(text: str, words) -> list[str]:
    """Which of `words` the text uses, matched at a WORD BOUNDARY.

    TOKENS, NEVER SUBSTRINGS — the rule `_member_findings` already records for
    `post` inside `position` and `rod` inside `product`, and it bit here
    immediately: `_DECOMPOSED` carries "pin", 's-**pin**-dle' contains it, and
    the one logged run this check exists for silenced itself on the very word
    that should have fired it. Anchored only at the START, so "assembl"
    reaches assembly and assemblies and "gear" reaches geared.
    """
    return [w for w in words
            if re.search(r"\b" + re.escape(w), text)]


_SCREWED = re.compile(r"\bscrew(?:s|ed)?\b|\bbolt(?:s|ed)?\b|\bm(?:2|2\.5|3|4)\b", re.I)
_LID_WORD = re.compile(r"\b(?:lids?|covers?|closure)\b", re.I)
_THREADED = re.compile(r"\bthread(?:s|ed)?\b|\bscrew[- ]?(?:top|cap)\b", re.I)
_SCREW_SIZE = re.compile(r"\bm(2\.5|2|3|4)\b", re.I)
_SCREW_SLOT = re.compile(r"\bscrew\s*[=:]?\s*`?m(2\.5|2|3|4)\b", re.I)


def _asked_lid_screws(requirements, brief) -> tuple[str, str | None] | None:
    """The sentence asking for a screwed-down lid, and the screw size it names."""
    req = requirements if isinstance(requirements, dict) else {}
    spec = req.get("spec") if isinstance(req.get("spec"), dict) else req
    pieces = [str(brief or "")]
    for key in ("part", "constraints", "features"):
        val = spec.get(key)
        pieces += ([json.dumps(v, default=str) if not isinstance(v, str) else v
                    for v in val] if isinstance(val, list) else [str(val or "")])
    for piece in pieces:
        for sentence in re.split(r"(?<=[.;!?])\s+|\n", piece):
            screw, lid = _SCREWED.search(sentence), _LID_WORD.search(sentence)
            if screw and lid and not _THREADED.search(sentence):
                size = _SCREW_SIZE.search(sentence)
                lo = max(0, min(screw.start(), lid.start()) - 25)
                hi = max(screw.end(), lid.end()) + 25
                lo = sentence.find(" ", lo) + 1 if lo else 0
                hi = len(sentence) if sentence.find(" ", hi) < 0 else sentence.find(" ", hi)
                quote = ("..." if lo else "") + sentence[lo:hi].strip() + (
                    "..." if hi < len(sentence) else "")
                return quote, (f"M{size.group(1)}" if size else None)
    return None


def _asked_closure_findings(plan: dict | None, requirements,
                            brief) -> list[Finding]:
    """A lid the user asked to be screwed down, built held by something else.

    A live 2026-10-11 Pi 5 run, brief: "a screw on lid on the top for m3
    screws". The spec carried it — "removable top lid secured by M3 screws" —
    and the plan built `[enclosure] ... closure=lip`. The reviewer spent its
    one round on the lip's depth. Nothing measured the plan against the one
    requirement about how the part goes together, and `[enclosure]` has a
    `screws` closure that builds exactly what was asked.

    Blocking: an `[enclosure]` step whose closure is not `screws`, when the
    brief or the spec has a sentence pairing the lid with screws or bolts (a
    THREADED screw-top is a different closure and is left alone).

    The closure is read by `_box_closure`, the reader every other box check
    uses. This one had its own, stricter pattern (`closure=screws` and nothing
    else), so "Build base and lid with screw closure ... closure set to
    screws, screw=M3" read as UNSTATED here while the lip check beside it read
    the same step as screws. Both 2026-10-12 Pi 5 runs (212825, 231545) were
    blocked on it, six plans between them, each one a full gate round spent
    asking for what the step already said.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    asked = _asked_lid_screws(requirements, brief)
    if asked is None:
        return []
    sentence, size = asked
    params = _plan_params(plan or {})
    findings: list[Finding] = []
    for n, st in enumerate(steps, 1):
        if "[enclosure]" not in st:
            continue
        closure = _box_closure(st, params)
        if closure == "screws":
            named = _SCREW_SLOT.search(st)
            built = f"M{named.group(1)}" if named else "M3"   # the slot default
            if size and built != size:
                findings.append(Finding(
                    "D9",
                    f"Step {n} screws the lid down with {built}, and the user "
                    f"asked for {size} "
                    f"(\"{sentence}\"). Set screw={size}.",
                    blocking=True))
            continue
        findings.append(Finding(
            "D9",
            f"Step {n} builds the box with closure "
            f"{closure or 'unstated'}, and the user asked for the lid to be "
            f"screwed down (\"{sentence}\"). Set closure=screws"
            f"{f' and screw={size}' if size else ''} on the [enclosure] step: "
            f"it builds the corner bosses with their pilot holes and the "
            f"clearance holes through the lid. A lid held some other way is "
            f"not the part that was asked for.",
            blocking=True))
    return findings


def _mechanism_findings(plan: dict | None,
                        requirements: dict | None,
                        brief: str | None) -> list[Finding]:
    """The user asked for something that moves, and the plan makes one lump.

    THE ONE DEFECT NOTHING DOWNSTREAM CAN CATCH, and this file says so twice
    already from the other end. Two parts hinged together and one solid with a
    line modelled on it are the same bodies in the same places: `bbox_fill`,
    `base_footprint_mm2`, `base_span_mm`, `top_opening_mm2`, `through_holes`,
    `disjoint_lumps` and the envelope are computed per body and read
    identically for both. A lid that cannot open passes every check in this
    module. So the plan is the only place the decomposition can be caught, and
    until now nothing looked.

    `20260821_121808` is the logged case: *"I asked for a tape holder and it
    wasn't even functional"*. The plan cut a spindle bore straight through a
    solid block, every measured check passed the result, and the object had no
    moving part in it at all.

    THE TWO VOCABULARIES POINT IN OPPOSITE DIRECTIONS, and that is the whole
    safety argument:

    * `_MOVING_PARTS` is read out of the USER'S OWN WORDS and is NARROW. It is
      what makes the check fire, so every entry has to mean relative motion or
      separability and nothing else. `handle`, `grip` and `lid` are absent —
      the first two do not move, and `grip` alone is the word that cost 22 of
      the record's 43 blocking D3 findings; the third is an object somebody
      can ask for on its own and `FAMILIES` has an entry for.
    * `_DECOMPOSED` is read out of the PLAN and is WIDE. It is what SILENCES
      the check, so a word too many costs a catch and a word too few costs a
      correct plan a round. A plan that has thought about a second piece at
      all — a component, a joint, a separate body, a mating clearance — is
      left alone.

    IT READS THE SPEC AND THE PLAN TOO, not only the brief. The spec because
    `requirementsAgent` resolves the request into `part`, `features` and
    `constraints`, and a user who said "hinged" once may have it recorded
    there rather than in the sentence they typed. THE PLAN because the logged
    case needs it: *"Design a tape dispenser with a modern, sleek, and
    sculptural aesthetic"* contains no motion word at all, and the plan that
    followed it cut a `spindle bore` through a solid block. A plan naming a
    spindle, an axle or a gear has asserted a rotating article itself, and
    building it as one lump is the same contradiction `_self_consistency_
    findings` reports one field over. That widens the LOUD side, which is why
    the vocabulary stays tight — `bearing` was taken back out, because
    "bearing surface" and "load-bearing" are ordinary prose for a face that
    does not move.

    ADVISORY, and by this module's own tiering rule it has to be: the record
    holds exactly one run of this shape, `self_correction_logs/` is gitignored
    and absent from a fresh checkout, and a blocking finding whose detector has
    never been replayed over real plans spends a replan on a hypothesis. The
    same argument `_spec_conflict_findings` and `_articulation_findings` make.
    Replay it over a real record and promote it if it comes back silent.
    """
    plan_text = (_steps_text(plan or {}) + " "
                 + json.dumps((plan or {}).get("parameters") or [])).lower()
    text = " ".join(str(x) for x in (
        brief or "",
        (requirements or {}).get("part") or "",
        json.dumps((requirements or {}).get("features") or []),
        json.dumps((requirements or {}).get("constraints") or []),
        plan_text,
    )).lower()
    asked = _says(text, _MOVING_PARTS)
    if not asked:
        return []

    if _says(plan_text, _DECOMPOSED):
        return []
    # A plan that already makes several named solids has taken the object
    # apart whatever words it used for it.
    if len(plan_bodies(plan)) > 1:
        return []

    return [Finding(
        "D5",
        f"this design has something in it that moves or comes apart — the "
        f"request or the plan says {asked[0]!r} — and the plan builds it as a "
        f"single solid: no step "
        f"makes a second body, files a part with [make_component], or states a "
        f"joint or a mating clearance. NOTHING DOWNSTREAM CAN CATCH THIS. Two "
        f"parts hinged together and one lump with a line modelled on it have "
        f"the same bodies in the same places, so the fill, the footprint, the "
        f"stance, the genus and the envelope all read identically and every "
        f"measured check passes the lump. Decide it here: which pieces are "
        f"separate, which one is grounded, what each may do relative to its "
        f"neighbour, and what clearance sits between them. See SEVERAL PARTS "
        f"ARE SEVERAL PARTS and THE SHAPE NO SINGLE ACTION MAKES.",
        blocking=False)]


#: A parameter whose name says it is a MATING GAP between two made pieces.
#: Deliberately short: every word here has to mean a fit and nothing else.
_FIT_WORDS = ("clearance", "clearence", "tolerance", "slop", "backlash")

#: ...except when the same word is being used for a gap a BODY PART goes
#: through, which HUMAN_FACTORS sizes by a completely different rule — 25 mm
#: for fingers against 0.2 mm for a slip fit, two orders of magnitude apart.
#: `handle_clearance` is a finger gap; `pin_clearance` is a fit. Reading one as
#: the other is the conflation `_member_findings` already records for `span`
#: and `depth`, and it is why this check speaks only in the direction where no
#: innocent reading survives.
_FIT_NOT = ("finger", "hand", "grip", "handle", "knuckle", "opening", "thumb",
            "head", "body", "arm", "leg", "wrist", "palm")

#: Below this, two printed faces are not separated by anything the process
#: resolves — they fuse. ASSEMBLY_FIT states the ladder that starts here.
MIN_FIT_CLEARANCE_MM = 0.05


def _clearance_findings(plan: dict | None) -> list[Finding]:
    """A mating clearance a printed part could not actually be assembled at.

    ADVISORY, and by this file's own tiering rule it has to be: no logged run
    has ever built an assembly, so there is no observed case behind it, and a
    blocking finding with no run behind it spends a replan on a hypothesis —
    the same argument `_spec_conflict_findings` and `_articulation_findings`
    already make.

    IT SPEAKS ONLY IN THE TOO-TIGHT DIRECTION, and that is what makes it safe
    rather than what makes it weak. A clearance of zero is unambiguous: the two
    faces are nominally the same size, the process puts material where the
    boundary is, and the pieces weld together on the bed or split forcing
    apart. There is no design in which that is what was meant. The other end
    has no such reading — a 30 mm "clearance" is almost certainly a finger gap
    wearing a fit word, and reporting it would be a fault raised against
    correct work, which is the failure this module guards hardest against.

    A DECLARED ZERO IS THE POINT. `_parameter_findings` reads a parameter table
    for sizes; nothing anywhere reads it for a gap, so a plan stating
    `pin_clearance = 0` passes every check in this file and builds two parts
    that cannot come apart — and no measurement of either finished body can
    see it, because both are exactly the shape they were asked to be.
    """
    findings: list[Finding] = []
    # READ RAW, NOT THROUGH `_parameters()`, and this is the one check that
    # has to. That helper yields only POSITIVE numbers — correct for every
    # other caller, since a wall or a diameter of zero is meaningless — and
    # zero is precisely the value this check exists to catch. Going through it
    # made the check silent on the exact defect it was written for, which is
    # the vacuity this file keeps recording: the tests passed on the tight-but-
    # nonzero case and the headline case fired on nothing.
    raw = (plan or {}).get("parameters")
    if not isinstance(raw, list):
        return findings
    for param in raw:
        if not isinstance(param, dict):
            continue
        value = param.get("value_mm")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        name = str(param.get("name", "?"))
        lowered = name.lower()
        if not any(word in lowered for word in _FIT_WORDS):
            continue
        if any(word in lowered for word in _FIT_NOT):
            continue
        if value >= MIN_FIT_CLEARANCE_MM:
            continue
        findings.append(Finding(
            "D8",
            f"`{name}` is {value:g} mm, which is not a fit — below "
            f"{MIN_FIT_CLEARANCE_MM:g} mm there is nothing between the two "
            f"faces that the process can resolve, so the pieces fuse where "
            f"they were meant to separate. ASSEMBLY_FIT: 0.1 press, 0.2 slip, "
            f"0.35 free, per side. State the gap as a radius or face "
            f"difference, never as a diameter.",
            blocking=False))
    return findings


def _action_findings(plan: dict | None) -> list[Finding]:
    """A step naming a build action this system does not have.

    The builder can only execute what `fusion_actions` carries, so a plan
    asking for anything else is unbuildable — and the gate is the only review
    that can redesign rather than patch. Catching it here costs no agent call
    and no build step; catching it in the builder costs a bounce back to the
    planner at 60-1000 s a call, which is the whole reason the planner is shown
    the catalog in the first place.

    SCOPED TO PLANS THAT USE MARKERS AT ALL. A step with no `[action]` marker
    is not judged, because every plan in the logged history predates the
    catalog and blocking those would stop the system dead on its own history.
    The check tightens by itself as the planner starts emitting markers — the
    prompt asks for them, and a plan that half-adopts them still gets its named
    actions checked.
    """
    steps = (plan or {}).get("steps")
    if isinstance(steps, str):
        lines = [steps]
    elif isinstance(steps, list):
        lines = [s for s in steps if isinstance(s, str)]
    else:
        return []

    findings: list[Finding] = []
    seen: set[str] = set()
    for line in lines:
        # THE ACTION THE STEP RUNS, not one it mentions. This BLOCKS, so a
        # plan naming a rejected action to say it is NOT using it ("no
        # [translate] action exists, so the lid is built at base_z_mm")
        # must not be refused for the mention. Measured before scoping it:
        # all 4 invented actions in the logged record are their step's own
        # first marker, and none appears only in a later position, so this
        # gives up nothing the record can show.
        for action_id in [fusion_actions.step_action(line)]:
            if (action_id is None or action_id in seen
                    or action_id == fusion_actions.MANUAL_MARKER
                    or fusion_actions.get(action_id) is not None):
                continue
            seen.add(action_id)
            close = fusion_actions.suggest(action_id)
            hint = f" Did you mean [{close[0]}]?" if close else ""
            findings.append(Finding(
                "D9",
                f"the plan names a build action `[{action_id}]` that does not "
                f"exist, so that step cannot be built.{hint} The actions this "
                f"system has are: "
                + ", ".join(f"[{i}]" for i in fusion_actions.ids())
                + ". Re-plan the step using one of them, or say in "
                "design_intent that the part needs an operation this system "
                "does not have.",
                blocking=True))
    return findings


def _marker_coverage_findings(plan: dict | None) -> list[Finding]:
    """A plan that adopted markers on SOME steps and left others silent.

    ADVISORY, deliberately, and not the mandatory gate CLAUDE.md describes
    waiting on. That file states two conditions before a missing marker may
    BLOCK: `fusion_selftest.py` proving every action's outcome against real
    Fusion (done, 2026-09-03) and a SECOND marked run
    (`MIN_RUNS_PER_CONFIG`'s own reasoning — one run is one run; only
    `20260813_233134` has ever produced one). Only the first is met, so this
    stops at advisory — blocking on one run's evidence is the "replan spent
    on a hypothesis" failure this file argues against everywhere else.

    SCOPED TO PLANS THAT ALREADY USE A MARKER AT LEAST ONCE. A plan written
    entirely in prose — every plan in the logged record — is untouched here,
    exactly as `_action_findings` leaves it untouched: flagging a plan for
    never having adopted markers at all would just be that check with its own
    scoping deleted. What this catches is PARTIAL adoption: a plan that
    marked its shell and its fillet and left its hole in plain prose gets
    none of `run_actions`' batching for that step and none of the recipe trim
    for whatever topic region the hole belongs to, with nothing saying so.

    `[manual]` is the declared opt-out for a step the catalog genuinely
    cannot build — a helical thread, text wrapped onto a curved face. It is
    not a real action id; `fusion_actions.actions_named` reports it exactly
    like a real marker, so writing it here is enough to clear this check
    without also tripping `_action_findings`' "invented action" finding.
    """
    steps = (plan or {}).get("steps")
    if isinstance(steps, str):
        lines = [steps]
    elif isinstance(steps, list):
        lines = [s for s in steps if isinstance(s, str)]
    else:
        return []

    if not any(fusion_actions.actions_named(line) for line in lines):
        return []

    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        if fusion_actions.actions_named(line):
            continue
        findings.append(Finding(
            "D9",
            f"step {index} carries no `[action_id]` marker, and other steps "
            f"in this plan do — once a plan starts marking, an unmarked step "
            f"reads as forgotten rather than deliberate, and it gets none of "
            f"the batching or prompt-trimming a marked step gets. Either give "
            f"it the catalog action that builds it, or write "
            f"`[{fusion_actions.MANUAL_MARKER}]` if this is genuinely "
            f"something the catalog cannot do.",
            blocking=False))
    return findings


# ═══════════════════════════════════════════════════════════════════════════
# Does the plan agree with ITSELF?
# ═══════════════════════════════════════════════════════════════════════════
#
# Every check above measures the plan against the design KNOWLEDGE. None of
# them notice when the plan contradicts its own steps — and that is a real,
# observed defect rather than a hypothetical one, because it was sitting in
# `EXAMPLE_PLAN`, the artifact six logged plans copied verbatim:
#
#   design_intent said       "3 deg taper narrowing to a Ø72 foot"
#   but Ø85 → Ø72 over H95 is 3.9°
#
#   design_intent said       envelope width 115
#   but its own handle (arc bulging to x=72, Ø11 section) needs 120
#
#   parameters said          handle_opening: 45 — "two fingers"
#   but its own arc (50 apart, Ø11 section) builds a 39 mm clear span
#
# The last one is the one that produces an unusable object, and it is the only
# one that blocks: HUMAN_FACTORS states a hard floor, and a handle that misses
# it is a broken part rather than a stylistic choice. The other two are
# advisory — the builder resolves a contradiction by using the concrete
# dimension and ignoring the summary, so the part comes out right and the
# plan merely reads as careless.
#
# EVERY EXTRACTOR HERE DEGRADES TO SILENCE. A plan that phrases its steps
# differently is not defective, so a pattern that does not match skips the
# check rather than reporting anything.

#: A swept handle's path: two endpoints differing in exactly one axis, plus the
#: bulge that sets how far it stands off the body.
#: A parenthesised group, however deeply nested, so a coordinate written as an
#: EXPRESSION can be found before it is evaluated. The old form matched three
#: numerals and nothing else, which is why a plan stating its path in the
#: parameter names it had just been asked to declare parsed as nothing at all
#: — see `_points_in`.
_POINT = re.compile(r"\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")


def _split_top_level(text: str) -> list[str]:
    """*text* split on commas that are not inside brackets."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def _eval_coord(text: str, params: dict) -> float | None:
    """One coordinate, which may be a number, a parameter name, or arithmetic.

    Evaluated over the plan's OWN parameter table and nothing else, so no
    number is ever invented: a name the plan never declared makes the whole
    coordinate unreadable, and the point is dropped exactly as it was before.
    Parsed with `ast` rather than `eval` — these strings are written by a
    model, and a step is prose that happens to contain brackets.
    """
    text = text.strip()
    if not text:
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    def walk(node):
        if isinstance(node, ast.Constant):
            return float(node.value) if isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool) else None
        if isinstance(node, ast.Name):
            # A COORDINATE MAY BE ZERO OR NEGATIVE. This read through
            # `_number`, which only passes a positive size, so on a box built
            # round the origin a parameter like `usb_c_y = 0` or `eth_x = -20`
            # was unreadable: the builder's `center_y_mm: "usb_c_y"` was
            # refused as not a number (20261011_080957), and every point
            # naming one was dropped from the checks without a word.
            found = params.get(_dim_name(node.id))
            if isinstance(found, bool) or not isinstance(found, (int, float)):
                return None
            return float(found) if found == found and abs(found) != float("inf") else None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd,
                                                                 ast.USub)):
            inner = walk(node.operand)
            if inner is None:
                return None
            return -inner if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            return left / right if right else None
        return None

    return walk(tree.body)


def _points_in(steps: str, params: dict | None) -> list[tuple]:
    """Every (x, y, z) the steps state, with parameter names resolved.

    THE PLAN IS ASKED TO NAME ITS PARAMETERS AND WAS THEN PENALISED FOR USING
    THEM. `20260825_203551` stated its handle path as

        start point at (handle_sweep_radius,0,handle_attach_low_z), mid point
        at (handle_sweep_radius+10,0,(handle_attach_low_z+handle_attach_high_z)/2)

    which is the fullest form this file asks a planner for — three points,
    every number traceable to a declared parameter — and `_POINT` needed
    numerals, so it matched nothing, `_handle_geometry` returned None, and
    EVERY handle check went silent. `check_plan` returned zero findings on a
    plan whose arc ends sit at r=85.5 against a wall at r=45: forty millimetres
    of thin air, and the design gate passed it. This is the same trap the
    section diameter already cost (`_section_from_parameter`) arriving one
    field over, and the same one CLAUDE.md records for the three-point arc.

    Resolution is over the plan's own parameters only, so nothing is invented.
    A group that is not three readable coordinates — prose like "(both ends)",
    a name the plan never declared — is skipped, which is what the numerals-only
    form did with everything.
    """
    if not params:
        return [tuple(float(v) for v in m) for m in _POINT.findall(steps)]
    by_name = {_dim_name(k): v for k, v in params.items()}
    found: list[tuple] = []
    depth = start = 0
    for i, ch in enumerate(steps):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth:
                continue
            parts = _split_top_level(steps[start + 1:i])
            if len(parts) != 3:
                continue
            coords = [_eval_coord(part, by_name) for part in parts]
            if all(c is not None for c in coords):
                found.append(tuple(coords))
    return found
_BULGE = re.compile(
    r"bulging\s+to\s+(?P<axis>[xyz])\s*=\s*(?P<value>-?[\d.]+)", re.I)
#: The swept section's diameter — "sweep a Ø11 circle", "a Ø11 profile".
_SECTION = re.compile(r"sweep\s+a\s+Ø\s*([\d.]+)|Ø\s*([\d.]+)\s*(?:circle|profile|rod|section)",
                      re.I)
#: The same, written as the PARAMETER that holds it: "Sweep a Øhandle_section
#: circle along an arc...". A plan is asked to name its parameters and then
#: penalised for using them — `20260821_010418` stated its path in full, in
#: the three-point form this file asks for, and every handle check went silent
#: because the one number it wrote as a name instead of a figure was the
#: section. The plan's own parameter table is what resolves it, so this can
#: only ever read a number the plan itself declared.
_SECTION_PARAM = re.compile(
    r"sweep\s+a\s+Ø\s*([A-Za-z_][A-Za-z0-9_]*)"
    r"|Ø\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:circle|profile|rod|section)", re.I)
#: A taper the plan states as an ANGLE, alongside the diameters it also states.
_TAPER_DEG = re.compile(r"([\d.]+)\s*(?:deg|°)\s*(?:taper|draft)", re.I)
_RIM_DIA = re.compile(r"Ø\s*([\d.]+)\s*(?:at\s+the\s+rim|rim\b)", re.I)
_FOOT_DIA = re.compile(r"(?:to|a)\s+Ø\s*([\d.]+)\s*(?:foot|base)\b", re.I)

#: Degrees of slack before a stated taper angle is called inconsistent with the
#: diameters beside it. Exactly the largest error honest rounding to a whole
#: degree can produce, so "4 deg" for a real 3.91° is silent and nothing
#: tighter would be. Set at 1.0 first, which let the observed case — 3° stated
#: for a real 3.91° — through by 0.09; a threshold that misses the case it was
#: written for is the failure this file's own docstring is about.
TAPER_SLACK_DEG = 0.5

#: mm of slack on a declared envelope against the one its steps imply. A
#: millimetre or two is rounding; the observed error was 5.
ENVELOPE_SLACK_MM = 3.0

#: mm of slack on a handle's VERTICAL reach against the declared envelope
#: height. Deliberately tighter than ENVELOPE_SLACK_MM: that one absorbs
#: rounding across a sum of derived widths, while this is an exact sum of two
#: figures the plan states outright — a path endpoint and a section diameter.
#: 3.0 was tried first and let the one observed case (20260803_001125, which
#: needs 99.75 against a declared 97.5) through by 0.75, which is the failure
#: TAPER_SLACK_DEG's own comment is about.
HANDLE_REACH_SLACK_MM = 1.0

#: mm of BITE — how far the deepest point of an attachment's end cap reaches
#: inside the surface — below which the join is called a sliver rather than a
#: joint. Zero is the real boundary and it is MEASURED, not chosen: on Fusion
#: 2704.1.53, a Ø11 bar swept onto a Ø85 cylinder fuses at a bite of +0.07 mm
#: (one body) and leaves TWO BODIES at -0.05 mm. So anything at or below zero
#: certainly does not join, and this is the band above it that technically
#: joins by a sliver and is reported without blocking.
ATTACH_MIN_BITE_MM = 0.5

#: Index of the vertical axis in a plan's `(x, y, z)` step coordinates. The
#: planner is told outright that height is Z, so the check below only speaks
#: about a handle whose two ends differ on THAT axis.
_Z_AXIS = 2

#: Multiple of the declared height past which a parsed path endpoint is not
#: describing this part at all — a plan writing its arc in some other frame,
#: or a parse that landed on unrelated coordinates. `_handle_geometry` already
#: refuses a parse this inconsistent; this is the same rule for the one number
#: it does not itself sanity-check.
_REACH_PARSE_LIMIT = 1.5


def _group_mm(match, group=1) -> float | None:
    """A positive number out of a regex group, or None.

    Separate from `_number`, which takes a JSON value and rejects a str — and
    rejects it SILENTLY, which is how every extractor below returned None on
    text they had matched correctly. Caught by driving the checks against the
    real logged plan rather than by the tests, which were written after.
    """
    if match is None:
        return None
    try:
        value = float(match if isinstance(match, str) else match.group(group))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


class HandlePath(NamedTuple):
    """A swept handle exactly as the plan states it: a centreline and a section.

    The distinction that matters to every reader here is that the path is a
    CENTRELINE. The solid reaches `section_dia / 2` beyond it in every
    direction, so nothing about the handle's extent can be read off the
    coordinates alone — which is precisely the sum the plans on record keep
    leaving out.
    """

    #: What the opening leaves once the section is swept along the path.
    clear_span: float
    #: How far the path bulges off the axis. The STATED figure — for a
    #: three-point arc that is the middle point, which is only the furthest
    #: point of the curve when the arc is symmetric. See `reach`.
    standoff: float | None
    section_dia: float
    #: Which of (x, y, z) the two ends differ on — the span's direction.
    span_axis: int
    #: The higher of the two end coordinates on that axis.
    span_top: float
    #: How far the centreline ACTUALLY gets from the body, computed from the
    #: circle through all three stated points. None when the steps give a bulge
    #: with no coordinate to place it at, which leaves the arc undetermined —
    #: `standoff` is then the plan's own claim and nothing can check it.
    reach: float | None = None
    #: Which of (x, y, z) the handle stands off the body along.
    out_axis: int | None = None
    #: How far from the axis each END sits — the radius the plan attaches at,
    #: at the low end of the span and at the high end. TWO numbers, because
    #: the wall is at two different radii on any body that is not a straight
    #: cylinder, and stating one for both is the defect this exists to see.
    #: None when nothing in the steps says which way the handle stands off.
    attach_lo: float | None = None
    attach_hi: float | None = None
    #: Where the middle point sits ALONG the span. Needed to fit the circle
    #: the arc really is, which is what decides how far each end cap reaches
    #: past its own centreline. None for the two-point form, where the
    #: symmetric reading (the ends' mid-height) is the plan's own meaning.
    mid_span: float | None = None


def _arc_reach(ends, mid, span_axis: int, out_axis: int) -> float | None:
    """How far the circle through three stated points gets from the body.

    A three-point arc's furthest point is NOT the middle point unless the arc
    is symmetric, and every logged plan's arc was drawn asymmetric by a builder
    filling in the coordinate the plan left out. `20260803_225901` stated a
    bulge at x=80 and the arc the builder drew reaches **85.9** — which, with
    the section it then also doubled, is the whole of that run's 141.4 mm width
    against a declared 130.

    Works in the plane of (span axis, standoff axis), through the general
    circumcentre. It used to assume the two ends SHARE their standoff
    coordinate, which is true of every plan on record and is exactly the
    defect: a handle landing on a tapered wall has its two ends at two
    different radii, so a correctly-stated arc was the one shape this could
    not measure.

    None when the three points are collinear, which is a degenerate arc rather
    than a curve with an extreme.
    """
    u0, v0 = ends[0][out_axis], ends[0][span_axis]
    u1, v1 = ends[1][out_axis], ends[1][span_axis]
    um, vm = mid[out_axis], mid[span_axis]
    det = 2.0 * (u0 * (vm - v1) + um * (v1 - v0) + u1 * (v0 - vm))
    if abs(det) < 1e-9:
        return None
    s0, sm, s1 = u0 ** 2 + v0 ** 2, um ** 2 + vm ** 2, u1 ** 2 + v1 ** 2
    cu = (s0 * (vm - v1) + sm * (v1 - v0) + s1 * (v0 - vm)) / det
    cv = (s0 * (u1 - um) + sm * (u0 - u1) + s1 * (um - u0)) / det
    radius = math.hypot(u0 - cu, v0 - cv)
    # The handle bulges AWAY from the body, so the extreme that matters is the
    # one on the middle point's side of the chord.
    return cu + radius if um > (u0 + u1) / 2.0 else cu - radius


def _ends_by_bulge(points):
    """(ends, middle, span axis) for an arc whose ends are at DIFFERENT radii.

    The rule above this one — "the unique pair of points differing on exactly
    one axis" — identifies the ends without being told, and cannot see a
    handle that lands correctly on a tapered wall, because there the two ends
    differ on the standoff axis as well as on the span. So the instruction to
    give each end its own radius would have switched off every handle check,
    which is the trap `_handle_geometry`'s own docstring already records for
    the three-point form.

    What identifies the middle instead is what a handle IS: the middle point
    bulges strictly past both ends on the standoff axis, and sits strictly
    between them along the span. Two axis assignments can both satisfy that,
    so the tiebreak is the physical fact — both ENDS land on the same wall, so
    the pairing where their standoff values are closest together is the arc.
    """
    if len(points) != 3:
        return None
    best = None
    for m in range(3):
        mid = points[m]
        pair = [p for n, p in enumerate(points) if n != m]
        for span_axis in range(3):
            for out_axis in range(3):
                if out_axis == span_axis:
                    continue
                a, b = pair[0][span_axis], pair[1][span_axis]
                if abs(a - b) < 1e-9:
                    continue
                if not (min(a, b) < mid[span_axis] < max(a, b)):
                    continue
                oa, ob, om = (pair[0][out_axis], pair[1][out_axis],
                              mid[out_axis])
                if not (om > max(oa, ob) or om < min(oa, ob)):
                    continue
                score = abs(oa - ob)
                if best is None or score < best[0]:
                    best = (score, (pair[0], pair[1]), mid, span_axis)
    return best[1:] if best else None


#: "a circle of diameter handle_section", "a circle of diameter 12" — the
#: plain-English form, with no Ø anywhere. Searched ONLY inside the step that
#: does the sweeping, because a bare "diameter X" is ambiguous across a whole
#: plan: `20260825_203551`'s step 5 cuts "a circle of diameter foot_recess_dia"
#: for the foot ring, and reading that as the handle's section would measure
#: the handle against the base.
_SECTION_PLAIN = re.compile(
    r"diameter\s+([A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?)", re.I)
#: The step that actually sweeps something.
_SWEEP_STEP = re.compile(r"^.*\bswe(?:ep|pt)\b.*$", re.I | re.M)


def _section_plain(steps: str, params: dict | None) -> float | None:
    """The swept section stated without a Ø, inside the sweep step only."""
    step = _SWEEP_STEP.search(steps)
    if step is None:
        return None
    hit = _SECTION_PLAIN.search(step.group(0))
    if hit is None:
        return None
    token = hit.group(1)
    if token[0].isdigit():
        return _group_mm(token)
    if not params:
        return None
    wanted = _dim_name(token)
    for key, value in params.items():
        if _dim_name(key) == wanted:
            return _number(value)
    return None


def _section_from_parameter(steps: str, params: dict | None) -> float | None:
    """The swept section where the step names the parameter instead of a size.

    Only ever resolves against the plan's OWN parameter table, so nothing is
    invented: a name the plan never declared reads as no section at all, and
    every handle check stays silent exactly as it did before. A plan is asked
    to name its parameters and was then penalised for using them —
    `20260821_010418` stated its path in the full three-point form this file
    asks for, and every handle check went quiet because the one number it
    wrote as a name rather than a figure was the section.
    """
    if not params:
        return None
    named = _SECTION_PARAM.search(steps)
    if named is None:
        return None
    name = next((g for g in named.groups() if g), None)
    if name is None:
        return None
    wanted = _dim_name(name)
    for key, value in params.items():
        if _dim_name(key) == wanted:
            return _number(value)
    return None


def _handle_geometry(steps: str, params: dict | None = None) -> HandlePath | None:
    """The swept handle a plan's steps describe, or None.

    Reads both forms a plan may state the path in:

      two points and a bulge   "from (40,0,20) to (40,0,81) bulging to x=80"
      three points             "from (40,0,20) through (80,0,50.5) to (40,0,81)"

    The second is the one the planner is now asked for, because the first
    leaves the arc UNDETERMINED — a bulge with no coordinate to place it at is
    three of the four numbers a three-point arc needs, and the builder invents
    the fourth. All three logged mug builds invented it low, which sags the
    handle and puts the curve's real extreme past the bulge the plan declared
    its envelope from.

    Returns None unless the two endpoints differ in exactly ONE axis — which
    both identifies the span direction without being told and rejects a parse
    that landed on unrelated coordinates.
    """
    # THE PATH BELONGS TO THE STEP THAT SWEEPS IT. Resolving parameter names
    # made every point in the plan readable, including the REVOLVE step's
    # half-profile — `20260821_010418` states its body as
    # `(body_dia/2, 0, body_height)`, which now resolves, sorts ahead of the
    # handle's arc, and is what `points[:3]` would read as the handle. So the
    # sweep step is searched first and the whole text is only the fallback,
    # which is what a plan that states its arc in a separate step still gets.
    step = _SWEEP_STEP.search(steps)
    points = _points_in(step.group(0), params) if step else []
    if len(points) < 2:
        points = _points_in(steps, params)
    if len(points) < 2:
        return None
    section = _SECTION.search(steps)
    if section:
        section_dia = _group_mm(next(g for g in section.groups() if g))
    else:
        section_dia = (_section_from_parameter(steps, params)
                       or _section_plain(steps, params))
    if section_dia is None:
        return None

    # Which of the stated points are the ENDS. Reading points[0] and points[1]
    # positionally is what made a fully-stated arc parse as nothing at all: its
    # first two points are the start and the MIDDLE, which differ on two axes,
    # so the whole function returned None and every handle check — the opening
    # floor, the width, the vertical reach — went silent on the plans that
    # described their handle best.
    ends = mid = axis = None
    ambiguous = False
    for i, j in ((0, 1), (0, 2), (1, 2)):
        if j >= len(points[:3]):
            continue
        moved = [k for k in range(3)
                 if abs(points[i][k] - points[j][k]) > 1e-9]
        if len(moved) != 1:
            continue
        if ends is not None:
            ambiguous = True     # two pairs could be the ends
            break
        ends, axis = (points[i], points[j]), moved[0]
        mid = next((p for n, p in enumerate(points[:3])
                    if n not in (i, j)), None)
    if ambiguous:
        return None
    if ends is None:
        # No pair shares its standoff coordinate, which is what a handle
        # landing on a TAPERED wall looks like when it is stated correctly:
        # each end at the radius of its own height. Identify the middle by
        # what it does instead.
        found = _ends_by_bulge(points[:3])
        if found is None:
            return None
        ends, mid, axis = found

    span = abs(ends[0][axis] - ends[1][axis])
    if section_dia >= span:
        return None          # a parse this inconsistent is a parse, not a plan
    span_top = max(ends[0][axis], ends[1][axis])

    reach = standoff = out_axis = None
    if mid is not None:
        # The standoff axis is the one the middle point leaves the chord on.
        off = [k for k in range(3)
               if k != axis and abs(mid[k] - ends[0][k]) > 1e-9]
        if len(off) == 1:
            out_axis = off[0]
            standoff = mid[out_axis]
            reach = _arc_reach(ends, mid, axis, out_axis)
    if standoff is None:
        bulge = _BULGE.search(steps)
        standoff = _group_mm(bulge, "value")
        if out_axis is None and bulge is not None:
            out_axis = "xyz".index(bulge.group("axis").lower())
    if out_axis is None:
        # No middle point and no bulge to name an axis. The two ends share
        # both non-span coordinates, and the one they share a NON-ZERO value
        # on is the one they stand off along: a handle on +X reads (40, 0, z).
        # Ambiguous if both are non-zero, and then nothing is claimed.
        shared = [k for k in range(3)
                  if k != axis and abs(ends[0][k]) > 1e-9]
        out_axis = shared[0] if len(shared) == 1 else None
    attach_lo = attach_hi = None
    if out_axis is not None:
        low, high = sorted(ends, key=lambda p: p[axis])
        # ABSOLUTE, because a handle on the far side of the body attaches at
        # x = -40 and is at radius 40 like any other. The sign says which way
        # it points and says nothing about how deep it lands.
        attach_lo, attach_hi = abs(low[out_axis]), abs(high[out_axis])
    return HandlePath(span - section_dia, standoff, section_dia,
                      axis, span_top, reach, out_axis, attach_lo, attach_hi,
                      mid[axis] if mid is not None else None)


def _self_consistency_findings(plan, intent: dict, envelope) -> list[Finding]:
    findings: list[Finding] = []
    steps = _steps_text(plan)
    stance = str(intent.get("stance", "") or "")

    # ── the stated taper angle against the diameters stated beside it ────────
    declared = _TAPER_DEG.search(stance + "\n" + steps)
    rim = _RIM_DIA.search(steps + "\n" + stance)
    foot = _FOOT_DIA.search(stance + "\n" + steps)
    if declared and rim and foot and envelope:
        deg = _group_mm(declared)
        rim_d, foot_d = _group_mm(rim), _group_mm(foot)
        height = envelope["height"]
        if None not in (deg, rim_d, foot_d) and rim_d > foot_d:
            real = math.degrees(math.atan(((rim_d - foot_d) / 2) / height))
            if abs(real - deg) > TAPER_SLACK_DEG:
                findings.append(Finding(
                    "D9",
                    f"This plan states a {deg:g}° taper and, in the same breath, "
                    f"Ø{rim_d:g} narrowing to Ø{foot_d:g} over {height:g} mm — "
                    f"which is {real:.1f}°. The two describe different parts. "
                    f"State one and derive the other; at {deg:g}° the foot would "
                    f"be Ø{rim_d - 2 * height * math.tan(math.radians(deg)):.1f}.",
                    blocking=False))

    handle = _handle_geometry(steps, dict(_parameters(plan)))
    if handle is None:
        return findings
    clear_span, standoff, section_dia = (
        handle.clear_span, handle.standoff, handle.section_dia)

    # ── the opening the steps BUILD, against the floor and the declaration ───
    # This is the one that blocks. HUMAN_FACTORS: 25 mm is the floor on either
    # reading of an opening, and a loop that misses it is a broken part.
    if clear_span < MIN_OPENING:
        findings.append(Finding(
            "D3",
            f"The handle these steps describe builds a {clear_span:g} mm clear "
            f"opening — the path's two ends are {clear_span + section_dia:g} mm "
            f"apart and the swept section is Ø{section_dia:g}, which leaves "
            f"{clear_span:g}. {MIN_OPENING:g} mm is the floor on either reading "
            f"of an opening, so nothing passes through this one. Move the ends "
            f"further apart or thin the section.",
            blocking=True))
    else:
        for name, value in _parameters(plan):
            if not _OPENING_PARAM.search(name) or _NOT_A_HAND_GAP.search(name):
                continue
            if abs(value - clear_span) > 1.0:
                findings.append(Finding(
                    "D3",
                    f"Parameter '{name}' claims a {value:g} mm opening, but the "
                    f"handle these steps describe builds {clear_span:g} — its "
                    f"ends are {clear_span + section_dia:g} apart and the "
                    f"section is Ø{section_dia:g}. The parameter is what the "
                    f"design was judged on; the steps are what gets built.",
                    blocking=False))
            break

    # ── the declared envelope against the reach of those same steps ──────────
    # A too-small envelope is worse than untidy: `_envelope_check` measures the
    # BUILT part against it, so a correct build then reports as oversized.
    #
    # Measured off the ARC where the plan states it in full, and off the stated
    # bulge otherwise. For a symmetric arc the two are the same number, so a
    # plan that adopts the fuller form sees no change; for a sagging one the
    # curve's real extreme is further out than the bulge, and only the arc
    # knows by how much.
    outer = handle.reach if handle.reach is not None else standoff
    if outer is not None and envelope:
        needed = envelope["depth"] / 2 + outer + section_dia / 2
        if needed - envelope["width"] > ENVELOPE_SLACK_MM:
            drawn = ""
            if handle.reach is not None and standoff is not None \
                    and abs(handle.reach - standoff) > 0.5:
                drawn = (f" The middle point sits at {standoff:g}, but it is "
                         f"not the furthest point of an arc this lopsided — "
                         f"the curve through your three points swings out to "
                         f"{handle.reach:.1f} before it comes back. Put the "
                         f"middle point at the mid-height of the two ends and "
                         f"the two figures become one.")
            findings.append(Finding(
                "D9",
                f"envelope_mm.width is {envelope['width']:g}, but these steps "
                f"put the handle's outer face at {outer + section_dia / 2:g} "
                f"from the axis, which with the Ø{envelope['depth']:g} body "
                f"needs {needed:g}. The built part is measured against this "
                f"envelope, so as it stands a correct build will be reported as "
                f"the wrong size." + drawn,
                blocking=False))

    findings += _undetermined_arc_findings(handle)
    findings += _handle_reach_findings(handle, envelope)
    findings += _attachment_findings(plan, intent, envelope, handle)
    return findings


def _undetermined_arc_findings(handle: HandlePath) -> list[Finding]:
    """A handle path stated with one of its four numbers missing.

    A three-point arc needs both coordinates of all three points. "from
    (40,0,20) to (40,0,81) bulging to x=80" gives seven of eight and leaves the
    height the bulge happens at to the builder — who has invented it in every
    logged build, and low every time: 47 against a midpoint of 56.5, 35 against
    55, 35.5 against 55.5. Two things follow, and the plan can see neither.
    The handle sags, which is a form the planner never chose. And the arc stops
    being symmetric, so the bulge the plan declared its envelope width from is
    no longer the curve's furthest point — `20260803_225901` said x=80 and the
    arc the builder drew reaches 85.9.

    Reported as D0 rather than as a defect, and that is the honest code for it:
    D0 is what this file already says when a measurement could not be taken
    (`_unmeasurable_findings` for a state the bridge did not report), and this
    is the same thing one stage earlier — the plan did not state the number, so
    the width check above is running on the plan's own claim with nothing to
    check it against. Saying "this is wrong" would be a claim; saying "this
    could not be checked" is what is true.

    ADVISORY, and it has to be. Every plan in the logged record states its arc
    this way, and `_action_findings` records what blocking the whole history
    costs: the planner is being asked for a format it has never yet produced —
    it has emitted an action marker in 0 of 32 plans — so a blocking finding
    here spends the entire MAX_DESIGN_REVISIONS budget at 138–700 s a call and
    then falls through to the builder regardless. That is `20260729_154924`'s
    54 minutes on three identical plans, bought again. Tighten it once a run
    shows the fuller form actually being written.
    """
    if handle.reach is not None or handle.standoff is None:
        return []
    return [Finding(
        "D0",
        f"This handle's path is stated as two ends and a bulge at "
        f"{handle.standoff:g}, which leaves the height that bulge happens at "
        f"for the builder to invent — and it has invented it low in every "
        f"build on record, which sags the handle and swings the curve out past "
        f"the {handle.standoff:g} your envelope was derived from. State the "
        f"arc's middle point in full, as a coordinate: "
        f"`from (x,0,z0) through ({handle.standoff:g},0,z_mid) to (x,0,z1)`, "
        f"with z_mid at the mid-height of the two ends. Then the bulge IS the "
        f"furthest point, and the harness can check the envelope against the "
        f"curve rather than against your word for it.",
        blocking=False)]


def _handle_reach_findings(handle: HandlePath, envelope) -> list[Finding]:
    """The handle's VERTICAL reach against the envelope it is declared inside.

    The sibling check above measures the same handle across the WIDTH, and the
    two are not symmetrical — which is why this one blocks and that one does
    not.

    A too-small width is untidy: the steps are right, the declaration is
    under-stated, and `_envelope_check` then reports a correct part as
    oversized. Someone downstream sees a number that is wrong. Height has no
    such backstop. `_envelope_check`'s tolerance is ±10%, and on the observed
    part (20260803_225901: a 97 mm mug whose handle built to 104.2) that is
    +7.4% — inside it. The block the reviewer and the builder were both handed
    read, verbatim:

        Within tolerance on every axis — the part is the size and orientation
        the intent commits to. Do not raise size as an issue unless the
        requirements themselves are unmet.

    So the one measurement that could catch a handle standing proud of the rim
    instead instructs everyone downstream not to mention it, and the defect
    travels the rest of the run invisible. Advisory here would leave it with no
    enforcement anywhere.

    THIS IS A CONTRADICTION CHECK, NEVER A RULE ABOUT HANDLES. `design_knowledge`
    says nothing about a handle clearing the rim, and inventing that here would
    report a fault in a bucket, a basket or a kettle — objects whose handle is
    above the body by design, and the seventh time a general rule invented over
    the family table would have lost to the specific case. Those plans pass by
    declaring the reach in `envelope_mm`, which is the plan they should have
    written anyway: the planner's own prompt calls that field the one that
    cannot be argued with, so it has to include the handle.

    `span_top + section_dia / 2` is the top of the swept solid whenever the
    path meets the body horizontally, which is every handle that attaches into
    an upright wall — both shapes on record, and the arc `fusion_actions
    .sweep_handle` itself renders. Where the path arrives vertically the end
    cap lies flat and adds less, so the figure is an upper bound there; the
    slack is what covers that and the planner's rounding.
    """
    if handle.span_axis != _Z_AXIS or not envelope:
        return []
    height = envelope["height"]
    # A path endpoint far above the declared box is not describing this part at
    # all — a parse that landed on unrelated coordinates. `_handle_geometry`
    # already refuses a parse this inconsistent; staying silent is the same
    # call for the one figure it does not check itself.
    #
    # There is deliberately no matching floor. A plan stating its arc in XZ
    # SKETCH coordinates puts both ends negative, and the arithmetic below
    # already makes that silent — `reach` comes out negative and cannot exceed
    # a positive height. A `0 <= span_top` guard was written here first and
    # then removed: nothing could reach it that was not already nonsense, so it
    # was a branch no test could fail on, which is worse than no branch at all.
    if handle.span_top > height * _REACH_PARSE_LIMIT:
        return []
    reach = handle.span_top + handle.section_dia / 2
    if reach - height <= HANDLE_REACH_SLACK_MM:
        return []
    return [Finding(
        "D9",
        f"envelope_mm.height is {height:g}, but these steps put the handle's "
        f"upper end at {handle.span_top:g} and sweep a Ø{handle.section_dia:g} "
        f"section along it — and the path is a CENTRELINE, so the solid "
        f"reaches {handle.section_dia / 2:g} past it to {reach:g}. The handle "
        f"stands {reach - height:g} above the top of the part it is declared "
        f"inside. Pick one: bring the upper end down to "
        f"{height - handle.section_dia / 2:g} so it finishes flush, or declare "
        f"the envelope the handle actually needs. Do not leave it as it "
        f"stands — the built part is measured against this envelope with a "
        f"±10% tolerance, so an overshoot this size is reported as being "
        f"within tolerance and nothing downstream sees it again.",
        blocking=True)]


class Silhouette(NamedTuple):
    """The body's outline as the plan states it: a radius at each end of Z.

    Straight-sided is the ordinary case and is expressed as `rim_r == foot_r`,
    not as a separate shape — every reader here wants "the radius at height z"
    and a straight side is the case where the answer does not vary.
    """

    rim_r: float
    foot_r: float
    height: float

    def radius_at(self, z: float) -> float:
        """The outer radius of the wall at height *z*.

        Linear between foot and rim, which is what `revolve_profile` builds
        and what every logged vessel plan describes. Clamped at both ends: an
        attachment above the rim or below the foot is a different defect
        (`_handle_reach_findings` owns the first) and extrapolating the taper
        past the body would report a wall where there is none.
        """
        if self.height <= 0:
            return self.rim_r
        t = min(1.0, max(0.0, z / self.height))
        return self.foot_r + (self.rim_r - self.foot_r) * t

    @property
    def tapered(self) -> bool:
        return abs(self.rim_r - self.foot_r) > 1e-9


def _silhouette(plan, intent: dict, envelope) -> Silhouette | None:
    """The body's outline, or None when the plan does not pin it down.

    Two routes to the foot, and BOTH require the plan to claim a taper in
    words. That is not belt-and-braces: `_FOOT_DIA` will happily match "a Ø70
    foot ring", and a recessed foot ring under a straight body would read as
    a 7.5 mm taper that is not there — which would put a false attachment
    finding on a correct plan, the one failure this module guards hardest
    against. A plan that says "vertical sides, no taper" is taken at its word.
    """
    height = None
    if envelope:
        height = _number(envelope.get("height"))
    params = dict(_parameters(plan))
    if height is None:
        height = next((v for n, v in params.items()
                       if _BODY_HEIGHT_PARAM.search(n)), None)
    if not height or height <= 0:
        return None

    steps = _steps_text(plan)
    stance = str(intent.get("stance", "") or "")
    prose = "\n".join([stance, str(intent.get("archetype", "") or ""), steps])

    rim_d = _group_mm(_RIM_DIA.search(steps + "\n" + stance))
    if rim_d is None:
        rim_d = next((v for n, v in params.items()
                      if _BODY_DIA_PARAM.search(n)), None)
    if not rim_d or rim_d <= 0:
        return None

    foot_d = None
    if _SHAPED_SILHOUETTE.search(prose) and not _NO_TAPER.search(prose):
        foot_d = _group_mm(_FOOT_DIA.search(stance + "\n" + steps))
        if foot_d is None:
            foot_d = next((v for n, v in params.items()
                           if _FOOT_DIA_PARAM.search(n)), None)
    # A "foot" wider than the rim is a flare, which this arithmetic handles;
    # one that is absent or unusable leaves a straight side, and a straight
    # side is a silhouette like any other rather than a reason to give up.
    if not foot_d or foot_d <= 0:
        foot_d = rim_d
    return Silhouette(rim_d / 2.0, foot_d / 2.0, height)


def _cap_lean(handle: HandlePath, sil: Silhouette, z: float,
              attach: float, top: float, bottom: float) -> float | None:
    """How far one end CAP digs past its own centreline, in mm.

    Not the centreline. The swept solid ends on a DISC perpendicular to the
    path's tangent, and unless that tangent is square to the wall the disc is
    tilted, so its deepest edge sits `section/2 · tilt` further in than the
    centreline does. That term is what decides whether the join takes at all,
    and it is worth about 1 mm on an ordinary mug handle — enough to invert
    the verdict on a plan whose end sits a millimetre outside the surface.

    VERIFIED AGAINST FUSION 2704.1.53, which is the only reason this is
    arithmetic and not a guess. A Ø11 bar swept onto a Ø85 cylinder, ends at
    z=20 and z=80, bulging to x=80, one scratch document per sample:

        centreline at r  43.0   43.4   43.5  |  43.6   43.8   44.0
        this function     +1.14  +0.08  +0.07|  -0.05  -0.28  -0.51
        Fusion bodies         1      1      1|      2      2      2

    The sign of this number and the fuse/no-fuse boundary agree to 0.05 mm.
    Above the table it stays right for 6.5 mm of embedding; below it, Fusion
    leaves the handle as a SECOND BODY rather than fusing it.

    None when the plan does not state enough to fit the arc.
    """
    if handle.standoff is None or handle.section_dia <= 0:
        return None
    mid_z = handle.mid_span if handle.mid_span is not None else (top + bottom) / 2
    (x0, z0), (xm, zm), (x1, z1) = ((handle.attach_lo, bottom),
                                    (handle.standoff, mid_z),
                                    (handle.attach_hi, top))
    det = 2.0 * (x0 * (zm - z1) + xm * (z1 - z0) + x1 * (z0 - zm))
    if abs(det) < 1e-9:
        return None                      # collinear: no arc to measure
    s0, sm, s1 = (x0 * x0 + z0 * z0, xm * xm + zm * zm, x1 * x1 + z1 * z1)
    cx = (s0 * (zm - z1) + sm * (z1 - z0) + s1 * (z0 - zm)) / det
    cz = (s0 * (x1 - xm) + sm * (x0 - x1) + s1 * (xm - x0)) / det
    radius = math.hypot(x0 - cx, z0 - cz)
    if radius <= 0:
        return None
    slope = (sil.rim_r - sil.foot_r) / sil.height if sil.height else 0.0
    secant = math.hypot(1.0, slope)
    n_x, n_z = 1.0 / secant, -slope / secant     # the wall's outward normal
    t_x, t_z = -(z - cz) / radius, (attach - cx) / radius
    dot = abs(n_x * t_x + n_z * t_z)             # 1 when the cap meets it square
    tilt = math.sqrt(max(0.0, 1.0 - dot * dot))
    return (handle.section_dia / 2.0) * tilt


def _cap_bite(handle: HandlePath, sil: Silhouette, z: float,
              attach: float, top: float, bottom: float) -> float | None:
    """How far the deepest point of one end reaches inside the wall, in mm."""
    lean = _cap_lean(handle, sil, z, attach, top, bottom)
    if lean is None:
        return None
    return (sil.radius_at(z) - attach) + lean


#: What fraction of the wall the deepest point of an attachment may take
#: before it is called a breach, and what fraction the CENTRELINE must still
#: bury for the join to be a joint rather than a crease. Both are
#: `design_knowledge.ATTACHMENT`'s own numbers, and `fusion_actions`'
#: `sweep_handle` solves against exactly the same two, so a plan that passes
#: here is one the action can build without backing anything off.
ATTACH_CAP_BUDGET = 0.75
ATTACH_WANTED_EMBED = 0.4


def _reachable_embed(handle: HandlePath, sil: Silhouette, z: float,
                     attach: float, top: float, bottom: float,
                     wall: float) -> float | None:
    """The deepest the CENTRELINE can go at this end without breaching.

    The end cap is a disc perpendicular to the path's tangent, so it digs
    `section/2 · tilt` past the centreline. That term is set by the arc's
    SHAPE and nothing else, and on an arc far from a semicircle it eats the
    whole budget: what is left for the overlap is
    `0.75 · wall − lean`, and when that falls under `0.4 · wall` the join is a
    crease whatever radius the ends are stated at.

    This is the same arithmetic `sweep_handle` runs before it draws, so the
    gate and the builder agree on one number rather than each having its own.
    """
    lean = _cap_lean(handle, sil, z, attach, top, bottom)
    if lean is None:
        return None
    start = min(handle.section_dia / 2.0, wall / 2.0)
    return min(start, max(0.0, ATTACH_CAP_BUDGET * wall - lean))


def _attachment_findings(plan, intent: dict, envelope,
                         handle: HandlePath) -> list[Finding]:
    """Where the handle's two ends land against the wall that is actually there.

    THE GENERAL RULE, of which a mug handle is one instance: a second form
    landing on a first has to OVERLAP it. Two solids that do not share a
    volume are two solids — Fusion's sweep-with-join leaves the handle as a
    SECOND BODY (measured, below) rather than fusing it, and a plan that puts
    an end past the inner surface leaves a lump inside the part instead. And
    the surface being landed on has an ANGLE: a tapered, waisted or flared
    body has a different radius at every height, so an attachment spanning two
    heights meets two different radii and one stated number cannot serve both.

    Both halves of the reported failure — "the handle does not meet the body,
    or the handle goes through" — are that single mistake, and on most of these
    plans they are the SAME plan: the low end never reaches the wall while the
    high end comes through it.

    MEASURED OVER THE WHOLE RECORD, with the arithmetic checked against a
    running Fusion first (see `_cap_bite`). Across the 25 logged plans that
    state a handle path — 50 attachment ends:

        29 ends never reach the wall at all      (D5, blocking)
        10 ends reach PAST the inner surface     (D4, blocking)
         1 end  bites less than half a millimetre (advisory)
        10 ends are sound

    Every one of the 25 plans has at least one bad end, and seven have one of
    each. That is the defect rate of the plans, not the error rate of the
    check: nothing in the knowledge, the cheatsheet, the catalog or the worked
    example had ever said how an attachment lands, and
    `designPlannerAgent.EXAMPLE_PLAN` carried the defect itself, which is why
    six logged plans transcribed it.

    Blocking in both directions, because neither is a matter of degree.
    """
    if handle.attach_lo is None or handle.span_axis != _Z_AXIS:
        return []
    sil = _silhouette(plan, intent, envelope)
    if sil is None:
        return []
    top = handle.span_top
    bottom = top - (handle.clear_span + handle.section_dia)
    if bottom < 0 or top > sil.height * _REACH_PARSE_LIMIT:
        return []          # not a parse that describes this body
    wall = next((v for n, v in _parameters(plan) if _WALL_PARAM.search(n)), None)
    wall = wall if wall and wall > 0 else None

    ends = []
    for name, z, attach in (("lower", bottom, handle.attach_lo),
                            ("upper", top, handle.attach_hi)):
        bite = _cap_bite(handle, sil, z, attach, top, bottom)
        if bite is None:
            return []      # the arc is not stated well enough to measure
        ends.append((name, z, sil.radius_at(z), attach, bite))
    same = abs(handle.attach_lo - handle.attach_hi) < 1e-9

    # Why the plan came out this way, when the answer is the taper. Only said
    # when the plan really did state one radius for two different walls.
    cause = ""
    if same and sil.tapered:
        cause = (f" This body runs Ø{sil.rim_r * 2:g} at the rim to "
                 f"Ø{sil.foot_r * 2:g} at the foot over {sil.height:g}, so its "
                 f"wall stands at r={ends[0][2]:.1f} at z={bottom:g} and "
                 f"r={ends[1][2]:.1f} at z={top:g} — "
                 f"{abs(ends[1][2] - ends[0][2]):.1f} mm apart. Both ends are "
                 f"stated at r={handle.attach_lo:g}, and one number cannot land "
                 f"in two different walls.")
    fix = (f" Give each end the radius of ITS OWN height, sunk far enough in "
           f"that the end CAP — a disc tilted off the wall, not a point — "
           f"still bites {ATTACH_MIN_BITE_MM:g}–{(wall or 4.0) * 0.6:.1f} mm "
           f"of material. The two ends of the path are then at DIFFERENT "
           f"distances from the axis, which is correct and is what a tapered "
           f"body needs. Or run both ends deliberately deep and re-cut the "
           f"interior afterwards, which takes the overshoot back out and needs "
           f"no taper arithmetic at all.")

    findings: list[Finding] = []

    # ── the arc's own SHAPE, which decides the join before its radius does ──
    # A swept end does not stop at a point: it stops on a disc perpendicular
    # to the path's tangent, and the further the arc is from a semicircle the
    # harder that disc leans. The lean is what digs past the centreline, so it
    # comes out of the same wall budget the overlap needs — and on a closed
    # arc it takes all of it. `20260825_231559` stated both ends 0.5 x wall
    # inside the surface, exactly as the knowledge asks, and still built a
    # crease: its 62 mm span over a 35 mm depth on a Ø12 bar leans 1.89 mm,
    # leaving 1.11 of the 1.60 an overlap wants.
    #
    # A HANDLE'S SPAN AND DEPTH ARE NOT INDEPENDENT. Sagitta equals half-chord
    # at a semicircle, where the lean vanishes, so the span that squares the
    # caps up is 2 x (depth + section/2) — and that is a bigger opening than
    # the ergonomic floor, never a smaller one, so nothing is traded away.
    shape = [e for e in ends
             if (_reachable_embed(handle, sil, e[1], e[3], top, bottom, wall)
                 or 0.0) < ATTACH_WANTED_EMBED * wall] if wall else []
    if shape:
        reach = handle.standoff - sil.radius_at((top + bottom) / 2.0)
        square = 2.0 * (reach + ATTACH_WANTED_EMBED * wall)
        lean = _cap_lean(handle, sil, shape[0][1], shape[0][3], top, bottom)
        best = _reachable_embed(handle, sil, shape[0][1], shape[0][3],
                                top, bottom, wall) or 0.0
        findings.append(Finding(
            "D5",
            f"This handle's arc is too closed for the wall it lands in, and "
            f"that is decided by its SHAPE, not by where the ends are put. A "
            f"{handle.clear_span + handle.section_dia:g} mm span over a "
            f"{reach:.0f} mm reach on a Ø{handle.section_dia:g} bar ends on a "
            f"disc that "
            f"leans {lean:.2f} mm past its own centreline, and that comes out "
            f"of the same {wall:g} mm of wall the overlap needs: at best "
            f"{best:.2f} mm is left where {ATTACH_WANTED_EMBED * wall:.2f} mm "
            f"(0.4 x wall) makes a joint. The handle meets the body along a "
            f"crease instead of growing out of it, and no choice of "
            f"attachment radius changes that. Three ways out, and the last "
            f"always works: widen the span to about {square:.0f} mm, which "
            f"squares the caps up and makes the OPENING bigger rather than "
            f"smaller; or take the reach down toward the two-finger "
            f"{MIN_OPENING:g} mm, which shortens the span a semicircle needs "
            f"to about "
            f"{2.0 * (MIN_OPENING + handle.section_dia / 2.0 + ATTACH_WANTED_EMBED * wall):.0f} "
            f"mm; or run the ends deliberately through the wall and re-cut the "
            f"interior afterwards, which has no lean term in it at all.",
            blocking=True))

    loose = [e for e in ends if e[4] <= 0.0]
    if loose:
        named = ", ".join(
            f"{name} (z={z:g}: path at r={a:g}, wall at r={r:.1f}, its end cap "
            f"stops {-bite:.2f} mm SHORT of the material)"
            for name, z, r, a, bite in loose)
        findings.append(Finding(
            "D5",
            f"The handle's {named}. Two solids that do not share a volume are "
            f"two solids: measured on Fusion 2704.1.53, a sweep-with-join in "
            f"this position leaves the handle as a SECOND BODY and the mug's "
            f"own volume does not move at all. Contact is not connection, and "
            f"a surface has no thickness to hit." + cause + fix,
            blocking=True))
    if wall:
        deep = [e for e in ends if e[4] >= wall]
        if deep:
            named = ", ".join(
                f"{name} (z={z:g}: path at r={a:g}, wall at r={r:.1f}, cap "
                f"reaching {bite:.2f} mm in)"
                for name, z, r, a, bite in deep)
            findings.append(Finding(
                "D4",
                f"The handle's {named} is at or past the INNER surface of a "
                f"{wall:g} mm wall, so the bar breaks through and leaves a lump "
                f"inside the part — invisible to every measurement of the "
                f"outside." + cause + fix,
                blocking=True))
        sliver = [e for e in ends
                  if 0.0 < e[4] < min(ATTACH_MIN_BITE_MM, wall)]
        if sliver and not loose:
            named = ", ".join(f"{name} (z={z:g}: {bite:.2f} mm)"
                              for name, z, _r, _a, bite in sliver)
            findings.append(Finding(
                "D5",
                f"The handle's {named} bites less than "
                f"{ATTACH_MIN_BITE_MM:g} mm of material. It does fuse — the "
                f"boundary is measured at zero — but a joint that thin is a "
                f"tenth of a millimetre from not existing, and it is the first "
                f"thing to break." + fix,
                blocking=False))
    return findings


def _envelope_findings(envelope: dict, fam_name, fam, pinned: bool,
                       intent: dict, authority: str = "") -> list[Finding]:
    findings: list[Finding] = []
    width, depth, height = envelope["width"], envelope["depth"], envelope["height"]
    # A handle, spout or lug widens ONE axis, so the smaller of width/depth is
    # the body's own across-dimension — the diameter, for anything revolved.
    across = min(width, depth)

    # Only for something that has to stand up. A pen or a shaft is legitimately
    # far past the floor and is not tip-prone, because nothing balances it.
    if _meant_to_stand(fam, intent):
        stability = across / height
        if stability < TIP_PRONE:
            findings.append(Finding(
                "D6",
                f"Envelope {width:g}x{depth:g}x{height:g} mm gives a base-to-height "
                f"ratio of {stability:.2f}, below the {TIP_PRONE} the knowledge "
                f"calls tip-prone outright. Widen the foot or lower the part.",
                blocking=True))

    if fam is not None:
        band = fam.ratio_band()
        ratio = height / across
        if band is not None:
            low, high = band[0] * (1 - RATIO_MARGIN), band[1] * (1 + RATIO_MARGIN)
            if not low <= ratio <= high:
                findings.append(Finding(
                    "D9",
                    f"Envelope gives H/Ø = {ratio:.2f} ({height:g} tall over "
                    f"{across:g} across). The {fam_name} entry allows "
                    f"{band[0]:.2f}–{band[1]:.2f}"
                    + (f", and {authority}."
                       if pinned else
                       ". Nothing in the brief asks for that, so it is D9."),
                    blocking=not pinned))
        if fam.height and not fam.height[0] <= height <= fam.height[1]:
            findings.append(Finding(
                "D9",
                f"Height {height:g} mm is outside the {fam_name} range of "
                f"{fam.height[0]:g}–{fam.height[1]:g} mm.",
                blocking=False))
        if fam.dia and not fam.dia[0] <= across <= fam.dia[1]:
            findings.append(Finding(
                "D9",
                f"Across-dimension {across:g} mm is outside the {fam_name} range "
                f"of {fam.dia[0]:g}–{fam.dia[1]:g} mm.",
                blocking=False))
        # A family that states RANGES has endorsed a shape and the cube rule
        # must yield to it. One that states none has endorsed nothing — the
        # feature-only entries (a hook, a bracket, a lid) exist to say what the
        # object cannot be without and deliberately claim no dimension — so
        # falling through here is what stops adding such an entry silently
        # switching a check off for that object.
        if band is not None or fam.height or fam.dia:
            return findings

    # PROPORTION's accidental-cube rule, applied only to an object whose family
    # entry endorses no shape. A mug at Ø95 x H90 is three dimensions within
    # 10% AND a legal Coffee mug entry, so the rule has to yield to the table
    # exactly as the stability and wall rules already do.
    if not pinned:
        dims = sorted((width, depth, height))
        if dims[2] > 0 and (dims[2] - dims[0]) / dims[2] <= 0.10:
            findings.append(Finding(
                "D2",
                f"Envelope {width:g}x{depth:g}x{height:g} mm is within 10% of a "
                f"cube and the brief did not ask for one — the form has no "
                f"dominant axis.",
                blocking=False))
    return findings


#: Catalog collections that put material on or take it off. An assembly action
#: whose template touches none of them moves no material.
_MATERIAL_FEATURES = ("extrudeFeatures", "revolveFeatures", "sweepFeatures",
                      "loftFeatures", "combineFeatures", "shellFeatures",
                      "filletFeatures", "chamferFeatures", "holeFeatures",
                      "PatternFeatures", "patternFeatures")


def _moves_no_material() -> set[str]:
    """Assembly actions that file, joint or bound parts and build nothing.

    DERIVED FROM THE CATALOG, the rule `_root_scoped_actions` follows: the
    `assembly` tag alone is not enough, because `pin_socket` carries it and
    extrudes a pin and bores a socket — finishing has to follow that one.
    """
    return {a.id for a in fusion_actions.ACTIONS
            if "assembly" in a.tags and a.expand is None
            and not any(m in a.template for m in _MATERIAL_FEATURES)}


#: The same steps written in PROSE: filing a part, stating a joint, bounding
#: it. Read only on TRAILING lines after the last finishing step, and only to
#: make the "not the last step" note QUIETER — so a word too many costs a note
#: that would have told a correct plan to do the wrong thing, and a word too few
#: leaves that note in place. `join` and `pin` are deliberately not read as
#: geometry here: a joint step routinely says "about the pin axis".
_ASSEMBLY_PROSE = re.compile(
    r"\bmake[_ ]component\b|\bcomponent\b|\bjoint[_ ]limit\b"
    r"|\b(?:revolute|slider|rigid|cylindrical|ball|hinge)\s+joint\b", re.I)
_GEOMETRY_PROSE = re.compile(
    r"\b(?:extrude|revolve|sweep|loft|shell|cut|hole|pocket|bore|combine|"
    r"pattern|boss|groove|emboss)\w*", re.I)


def _assembly_only(line: str) -> bool:
    """A step that files, joints or bounds parts and puts no material down."""
    # WHAT THE STEP PERFORMS. Reading every mention made 20260911_152344's
    # trailing "[joint] ... (as generated by the [hinge] action)" look like a
    # step that puts material down, so the D1 note below stopped skipping it.
    performs = fusion_actions.step_action(line)
    if performs is not None:
        return performs in _moves_no_material()
    return bool(_ASSEMBLY_PROSE.search(line)) and not _GEOMETRY_PROSE.search(line)


def _step_findings(steps: str, fam_name, fam) -> list[Finding]:
    findings: list[Finding] = []
    if not steps.strip():
        return findings

    # FINISHING IS LAST ON THE GEOMETRY, NOT LAST IN THE PLAN. Filing a part
    # with make_component moves its bodies out of the root, where every fillet
    # and chamfer action looks for them, so an assembly plan has to break its
    # edges BEFORE it files, joints and bounds its parts. Reading the literal
    # last line told exactly that plan to move its finishing after the filing —
    # into a step that cannot run — and 20260910_130331's first hinged-box plan
    # was written in that order. Trailing steps that move no material are
    # skipped; one that does (a hole, a pin_socket) still has to come first.
    #
    # [HINGE] IS THE ONE GEOMETRY STEP THAT BELONGS AFTER THE FINISHING PASS.
    # 20260911_143823, the first pipeline run to build a hinge, filleted the
    # base before it and the lid after it: the base's fillet held and the hinge
    # still built on it, while the lid's — now carrying two knuckles and a
    # bounding box that included them — failed four ways and stalled the
    # build. Its knuckles are cylinders round a bore and want no fillet, so a
    # trailing [hinge] is skipped like a filing step.
    lines = steps.strip().splitlines()
    while len(lines) > 1 and (_assembly_only(lines[-1])
                              or fusion_actions.step_action(lines[-1])
                              == "hinge"):
        lines.pop()

    # [GEAR_TRAIN] IS ITS OWN FINISHING PASS: it rounds the plate it builds,
    # and an involute tooth is already its finished form. Blocking a plan for
    # having no fillet step made 20260923_180344's planner add one — after the
    # step that files the parts, where no fillet can reach them.
    trained = any(fusion_actions.step_action(ln) == "gear_train"
                  for ln in steps.splitlines())
    # [ENCLOSURE] ROUNDS ITS OWN CORNERS (corner_r_mm, 3 by default), and
    # `plan_repair._rounded_by_enclosure` removes a fillet of them. Asking for
    # one anyway made a loop: 20261012_124230's planner added "fillet the
    # outer vertical edges", the repair removed it, this blocked, and the
    # planner added it again — two planner calls for nothing.
    boxed = any(fusion_actions.step_action(ln) == "enclosure"
                and not re.search(r"corner_r(?:_mm)?\s*[=:]\s*0(?:\.0*)?\b", ln)
                for ln in steps.splitlines())
    # [FITTED_CASE] ROUNDS ITS OWN CORNERS INTO ITS OUTLINE AND BREAKS ITS
    # TOP AND BOTTOM EDGES as part of the step, so a separate pass over the
    # same edges is not wanted, and none is a plan with no finishing.
    fitted = any(fusion_actions.step_action(ln) == "fitted_case"
                 for ln in steps.splitlines())
    if not _FINISHING.search(steps) and not trained and not boxed and not fitted:
        findings.append(Finding(
            "D1",
            "No step in this plan breaks any edge. The planner's own rule is "
            "that a plan with no finishing pass is incomplete, and an "
            "all-sharp model is the loudest signal a part was machine-"
            "generated. Add a fillet/chamfer step naming edges and radii.",
            blocking=True))
    elif _FINISHING.search(steps) and not fitted and not (
            _FINISHING.search(lines[-1])
            or fusion_actions.step_action(lines[-1]) == "gear_train"):
        findings.append(Finding(
            "D1",
            "The plan breaks edges, but not in its last GEOMETRY step. "
            "Finishing runs after every additive and subtractive feature or it "
            "is consumed by the ones that follow it. (A [hinge], filing parts, "
            "joints and joint limits come AFTER it — a fillet after the hinge "
            "has to run round its knuckles, and one written after a part is "
            "filed cannot find its body.)",
            blocking=False))

    # A step whose ACTION hollows counts whatever words it is written in:
    # `[enclosure] 93.5 x 65 x 30, closure screws` shells its base and says
    # none of `_HOLLOW`'s words, and a correct box plan must not be told it
    # is a lump.
    hollowing = {a.id for a in fusion_actions.ACTIONS if "hollow" in a.tags}
    if (fam is not None and fam.vessel and not _HOLLOW.search(steps)
            and not any(fusion_actions.step_action(line) in hollowing
                        for line in lines)):
        findings.append(Finding(
            "D4",
            f"No step hollows the part, and a {fam_name} is a vessel. Shell it "
            f"(top face removed) or cut an inner pocket — a solid one is a lump, "
            f"not a {fam_name}.",
            blocking=True))
    return findings


#: mm a plan parameter may differ from the spec dimension of the SAME name
#: before it is a contradiction rather than rounding.
SPEC_SLACK_MM = 0.5


def _dim_name(name) -> str:
    """A dimension name reduced for comparison: case and separators only."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _spec_dims(requirements) -> dict[str, float]:
    """Every size the spec pinned, by normalised name."""
    out: dict[str, float] = {}
    if not isinstance(requirements, dict):
        return out
    for key in _DIM_KEYS:
        block = requirements.get(key)
        if not isinstance(block, dict):
            continue
        for name, raw in block.items():
            value = _number(raw)
            if value is not None:
                out[_dim_name(name)] = value
    return out


#: How far the plan's `article_mm` may sit from the spec's `article.size_mm`
#: on any one size before it counts as a different article. Rounding, not
#: redesign: 44 for a 45 mm remote is the planner shrinking the article to fit.
ARTICLE_SPEC_TOLERANCE_MM = 0.3


def _article_shortest(requirements) -> float | None:
    """The shortest a real article comes in along its long side, if known."""
    art = (requirements or {}).get("article") if isinstance(
        requirements, dict) else None
    v = _number(art.get("shortest_mm")) if isinstance(art, dict) else None
    return v if v and v > 0 else None


def article_into_plan(plan: dict | None, requirements) -> str:
    """Copy the spec's article into a plan's function that states none.

    20261012_155437_2's SD holder plan held "a full-size SD card" and gave
    `function.article_mm` nothing; the gate spent a round asking for "[32,
    24, 2.1]", the number the spec already held. A missing article is
    filled from the spec; one the plan states differently is still the
    gate's to refuse (`_article_spec_findings`), because that is a plan
    contradicting a stated fact rather than leaving it out.
    """
    art = (requirements or {}).get("article") if isinstance(requirements, dict) else None
    size = _three_dims(art.get("size_mm")) if isinstance(art, dict) else None
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if size is None or not isinstance(fn, dict) or _three_dims(fn.get("article_mm")):
        return ""
    fn["article_mm"] = list(size)
    return (f"set design_intent.function.article_mm to {list(size)} — the "
            f"spec's {art.get('what') or 'article'}, which the plan left out")


def _article_spec_findings(intent: dict, requirements) -> list[Finding]:
    """The plan's article has to be the SPEC's article, at the spec's size.

    THE ARTICLE HAD NOWHERE TO LIVE BEFORE THE PLAN. A 2026-10-10 run was a
    wall holder for "a TV remote control, about 45 mm wide, 20 mm thick and
    170 mm long". The spec has no field for the thing being held, so those
    numbers went into `dimensions_mm` as the HOLDER's size; the planner, told
    the spec is authoritative, then declared the remote as 44 x 168 x 14 so it
    would fit — an article nobody stated, smaller than the user's — and a
    pocket the remote's own width with no clearance. FUNCTIONAL_FIT says in
    capitals that a plan does not get to invent the article's size, and
    nothing measured it.

    `requirementsAgent` now records the article in `spec.article`, and this
    holds the plan to it: `function.article_mm` must state it, at its size.
    Blocking, because both failures are the plan contradicting a stated fact.
    Silent when the spec names no sized article — a liquid, a hand, an
    unsized thing — which is every spec written before the field existed.

    And ADVISORY when the spec's own `dimensions_mm` is the article's size: a
    part that holds something is larger than it, so a spec whose part and
    article are the same size has put the article's numbers in the wrong
    field. The planner is told to derive the envelope from the article.
    """
    article = (requirements or {}).get("article") if isinstance(
        requirements, dict) else None
    if not isinstance(article, dict):
        return []
    size = _three_dims(article.get("size_mm"))
    if size is None:
        return []
    what = str(article.get("what") or "the article").strip() or "the article"
    mm = lambda v: " x ".join(f"{d:g}" for d in v)         # noqa: E731
    findings: list[Finding] = []
    fn = intent.get("function")
    stated = _three_dims(fn.get("article_mm")) if isinstance(fn, dict) else None
    encloses = isinstance(fn, dict) and str(
        fn.get("mode") or "").strip().lower() == "encloses"
    if stated is None and encloses:
        findings.append(Finding(
            "D3",
            f"The spec gives the article this part is built around — {what}, "
            f"{mm(size)} mm — and design_intent.function.article_mm does not "
            f"state it. Copy it there exactly, [{', '.join(f'{d:g}' for d in size)}], "
            f"and size the cavity and the part from it: the article's size is "
            f"what the part is sized from, and the fit is checked against it.",
            blocking=True))
    elif stated is not None and any(
            abs(a - b) > ARTICLE_SPEC_TOLERANCE_MM
            for a, b in zip(sorted(stated), sorted(size))):
        findings.append(Finding(
            "D3",
            f"design_intent.function.article_mm is {mm(stated)} mm, and the "
            f"spec gives {what} as {mm(size)} mm"
            + (f" (from {article.get('source')})" if article.get("source") else "")
            + ". The article is a real thing whose size was stated; it is not "
              "yours to change to make it fit. Declare it at the spec's size "
              "and make the cavity and the part larger instead.",
            blocking=True))
    dims = (requirements or {}).get("dimensions_mm")
    part = sorted(_number(v) for v in dims.values()
                  if _number(v)) if isinstance(dims, dict) else []
    if len(part) == 3 and all(abs(a - b) <= ARTICLE_SPEC_TOLERANCE_MM
                              for a, b in zip(part, sorted(size))):
        findings.append(Finding(
            "D3",
            f"The spec's dimensions_mm ({mm(part)} mm) are the size of "
            f"{what} itself. A part that holds something is larger than it: "
            f"treat those numbers as the article's, and derive the envelope "
            f"from it — the article plus its clearance plus a wall on every "
            f"side but the opening.",
            blocking=False))
    return findings
#: A position stated in a step: "(84, 10)" or "at (7, 27, 5.5)".
_XY_POINT = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)"
                    r"(?:\s*,\s*-?\d+(?:\.\d+)?)?\s*\)")
#: A step that says where its body sits rather than taking the centred default.
_PLACED = re.compile(r"cent(?:er|re)_?[xy]|cent(?:er|re)d? (?:at|on) \(|"
                     r"corner|from \(0|origin at|x\s*=?\s*0\s*(?:\.\.|to)",
                     re.I)
#: Slack before a position counts as off the centred footprint.
FRAME_SLACK_MM = 1.0


def _frame_findings(plan: dict, intent: dict) -> list[Finding]:
    """Positions measured from a CORNER on a body built round the ORIGIN.

    `[enclosure]` and `[extrude_rectangle]` build centred on the origin unless
    told otherwise, while a device's drawing — and most people — measure from
    a corner. A live 2026-10-10 Pi 5 case built its box at x -45..45 and put
    its bosses at (10, 10) ... (84, 51), straight off the board's drawing: the
    bosses at x = 84 stood outside the box and would not join, and the build
    stalled. A six-cell AA stand earlier the same day did the same, and the
    builder happened to translate it.

    Fires only when the FIRST body step is one of those two, says nothing
    about where it sits, and at least two positions stated in later steps lie
    off its centred footprint while every position fits the corner-origin one
    — a plan in one frame throughout is silent either way. Read off the steps'
    own "(x, y)" text; a position given by parameter name is not judged.
    """
    raw = (plan or {}).get("steps")
    steps = [str(s) for s in raw] if isinstance(raw, list) else []
    first = next((i for i, st in enumerate(steps)
                  if re.search(r"\[(enclosure|extrude_rectangle)\]", st)), None)
    if first is None or _PLACED.search(steps[first]):
        return []
    env = intent.get("envelope_mm") if isinstance(intent, dict) else None
    if not isinstance(env, dict):
        return []
    w, d = _number(env.get("width")), _number(env.get("depth"))
    if not w or not d:
        return []
    points = [(float(x), float(y)) for st in steps[first + 1:]
              for x, y in _XY_POINT.findall(st)]
    if not points:
        return []
    off = [(x, y) for x, y in points
           if abs(x) > w / 2 + FRAME_SLACK_MM or abs(y) > d / 2 + FRAME_SLACK_MM]
    corner = all(-FRAME_SLACK_MM <= x <= w + FRAME_SLACK_MM
                 and -FRAME_SLACK_MM <= y <= d + FRAME_SLACK_MM
                 for x, y in points)
    if len(off) < 2 or not corner:
        return []
    shown = ", ".join(f"({x:g}, {y:g})" for x, y in off[:4])
    return [Finding(
        "D9",
        f"Step {first + 1} builds the body CENTRED on the origin, so its "
        f"footprint runs x {-w / 2:g}..{w / 2:g}, y {-d / 2:g}..{d / 2:g} — and "
        f"later steps place features at {shown}, which are measured from a "
        f"CORNER and land outside it. Use one frame: either give step "
        f"{first + 1} center_x_mm={w / 2:g} and center_y_mm={d / 2:g} so the "
        f"body runs 0..{w:g} x 0..{d:g}, or subtract ({w / 2:g}, {d / 2:g}) "
        f"from every position.",
        blocking=True)]


_LID = re.compile(r"\blid\b", re.I)
_BOX_WORDS = re.compile(r"\b(?:base|box|case|enclosure|container|housing|tray)\b",
                        re.I)
_HOLLOWED = re.compile(r"\[(?:shell_body|clear_void|cut_pocket|face_pocket)\]|"
                       r"\bshell|\bhollow|\bcavity\b", re.I)


def _enclosure_findings(plan: dict) -> list[Finding]:
    """A box and its lid composed from primitives, when one action builds both.

    `[enclosure]` exists because 21 of 49 ledgered runs were boxes with lids
    and the gate found the same faults in them a different way each time. Its
    planner note says to use it for any case, box or enclosure with a lid, and
    since it landed 7 of the 9 lidded plans on record composed the box anyway:
    a live 2026-10-10 Pi 5 case hung its screw bosses from the lid plane where
    they touched nothing and would not join, and sized its lid larger than the
    opening it sat in. `[enclosure]` puts a boss with a pilot hole in each
    inside corner and the lid on the rim, from four numbers.

    Blocking, and narrow: a plan that names a lid, builds a box or base round
    a cavity, and uses no `[enclosure]`. A plan whose part IS only a lid, and
    any plan already using the action, are silent.
    """
    raw = (plan or {}).get("steps")
    text = "\n".join(map(str, raw)) if isinstance(raw, list) else str(raw or "")
    if "[enclosure]" in text or not _LID.search(text):
        return []
    # A REVOLVED vessel with a cap — a bottle, a jar — is not a box: the
    # sweep's one non-box hit was "Design a usable water bottle".
    if re.search(r"\[revolve_|\brevolve (?:the|a|its) (?:profile|body)|\bbottle\b|\bjar\b", text, re.I):
        return []
    if not (_BOX_WORDS.search(text) and _HOLLOWED.search(text)):
        return []
    closure = ("screws" if re.search(r"\bscrew|\bM\d\b|\bboss", text, re.I)
               else "lip" if re.search(r"\blip\b|press|snap", text, re.I)
               else "plain")
    return [Finding(
        "D3",
        f"This plan composes a box and its lid from separate steps. "
        f"[enclosure] builds both in ONE step — the base hollowed open at the "
        f"top and the lid standing on its rim — with closure `{closure}`"
        + (" putting a boss with a pilot hole in each inside corner and a "
           "clearance hole through the lid above it" if closure == "screws"
           else "")
        + ", and every piece keeps the outcome guard it was proved with. "
          "Composed by hand, the bosses, the lid's size and the hole positions "
          "are each a place to go wrong, and they have: replace the box and "
          "lid steps with one [enclosure] (length, width, CLOSED height, wall, "
          "lid), then the port cut-outs as [face_pocket] through=yes on the "
          "base's sides, edge breaks, any [hinge], and [make_component] for "
          "the base (grounded) and the lid.",
        blocking=True)]


#: `name=value` in a step's text, the way plans state an action's slots.
_SLOT_TEXT = re.compile(r"\b([a-z_]+)\s*=\s*(-?\d+(?:\.\d+)?|[A-Za-z][\w.]*)")
_SLOT_SPELLINGS = {"length": "length_mm", "width": "width_mm",
                   "height": "height_mm", "wall": "wall_mm", "lid": "lid_mm",
                   "wall_thickness": "wall_mm", "lid_thickness": "lid_mm"}


def _enclosure_slots(step: str) -> dict | None:
    """The `[enclosure]` slots a step states as name=value, or None."""
    import fusion_actions                      # the catalog, read lazily
    action = fusion_actions.get("enclosure")
    names = {sl.name for sl in action.slots}
    args: dict = {}
    for name, value in _SLOT_TEXT.findall(step):
        name = _SLOT_SPELLINGS.get(name, name)
        if name in names:
            num = _number(value)
            args[name] = num if num is not None else value
    if not {"length_mm", "width_mm", "height_mm"} <= set(args):
        return None
    full = fusion_actions.normalise_args(action, args)
    for sl in action.slots:
        full.setdefault(sl.name, sl.default)
    return full


_HAND_BOSS = re.compile(r"\bboss|\[rod\]|\bpilot\b|\bstandoff", re.I)


def _enclosure_hand_screws_findings(plan: dict, brief) -> list[Finding]:
    """An `[enclosure]` NOT closed with screws, then screwed shut by hand.

    The live Pi 5 case that finally completed on 2026-10-10 used `[enclosure]`
    with closure `plain`, then hung four rods from the rim as bosses and
    drilled the lid above them: bosses with NO pilot hole for a screw to bite,
    six millimetres of them under the lid, and a lid held by nothing. Closure
    `screws` builds each of those pieces, sized from the screw, in one step.

    Blocking when the plan uses `[enclosure]` whose step does not ask for
    screws, the plan or the brief is about screws, and a later step builds a
    boss, a standoff or a pilot, or drills the lid.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    at = next((i for i, st in enumerate(steps) if "[enclosure]" in st), None)
    if at is None or re.search(r"\bscrews\b", steps[at]):
        return []
    text = "\n".join(steps)
    if not re.search(r"\bscrew|\bM\d\b", text + " " + str(brief or ""), re.I):
        return []
    # A board's posts and their pilots hold the BOARD, not the lid: the case
    # `plan_repair` lays out for a known board has both, closure or none.
    later = [i for i, st in enumerate(steps[at + 1:], at + 2)
             if (_HAND_BOSS.search(st) and not re.search(r"\bboard\b", st, re.I))
             or (re.search(r"\[(?:hole|counterbore)\]", st)
                 and re.search(r"\blid", st, re.I))]
    if not later:
        return []
    return [Finding(
        "D3",
        f"Step {at + 1}'s [enclosure] is not closed with screws, and steps "
        f"{', '.join(map(str, later))} screw the lid on by hand — bosses, "
        f"pilots or lid holes built one by one. Give step {at + 1} closure "
        f"screws (and the screw size) and drop those steps: it puts a boss "
        f"with a pilot hole in each inside corner and a clearance hole through "
        f"the lid above it, sized from the screw. Hand-built, the bosses on "
        f"record had no pilot for the screw to bite.",
        blocking=True)]


def _enclosure_redrill_findings(plan: dict) -> list[Finding]:
    """Lid holes drilled again after `[enclosure] closure=screws` drilled them.

    A live 2026-10-10 Pi 5 case used `[enclosure]` with screws — a boss in each
    inside corner and a clearance hole through the lid above it — and then
    drilled four more lid holes at its own guess of the corners, (5, 5) to
    (85, 56). They landed off the bosses, "0 new hole(s)", and the builder
    spent much of a 28-minute build failing at them. The positions are
    `enclosure_layout`'s, computed here from the step's own numbers.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    at = next((i for i, st in enumerate(steps)
               if "[enclosure]" in st and re.search(r"\bscrews\b", st)), None)
    if at is None:
        return []
    redrill = [i for i, st in enumerate(steps[at + 1:], at + 2)
               if (re.search(r"\[(?:hole|counterbore)\]", st)
                   or (re.search(r"\[face_pocket\]", st)
                       and re.search(r"counterbore|screw", st, re.I)))
               and re.search(r"\blid", st, re.I)]
    if not redrill:
        return []
    where = ""
    slots = _enclosure_slots(steps[at])
    if slots is not None:
        import fusion_actions
        try:
            bosses = fusion_actions.enclosure_layout(slots)["bosses"]
            where = (" — at " + ", ".join(f"({x:g}, {y:g})" for x, y in bosses))
        except Exception:                                   # noqa: BLE001
            where = ""
    # THE SLOT, NOT THE POSITIONS. This used to say "centre it on exactly
    # those positions", and 20261012_231545 did: the kernel then refused every
    # centred counterbore because it made no NEW hole, and the builder, never
    # shown the positions, moved it four times and gave the step up.
    return [Finding(
        "D9",
        f"Step {at + 1}'s [enclosure] with closure screws already drills a "
        f"clearance hole through the lid above each corner boss{where}. "
        f"Step{'s' if len(redrill) > 1 else ''} "
        f"{', '.join(map(str, redrill))} drill{'' if len(redrill) > 1 else 's'} "
        f"the lid again: drop {'them' if len(redrill) > 1 else 'it'}. For the "
        f"screw heads sunk flush, give step {at + 1} screw_head counterbore "
        f"instead — it recesses those same holes, and the lid must be the "
        f"head's depth plus 1 mm thick (4 mm for M3).",
        blocking=True)]


def _enclosure_head_findings(plan: dict) -> list[Finding]:
    """`[enclosure] screw_head=counterbore` on a lid too thin to sink the head.

    The action refuses it (`fusion_actions.enclosure_head_problem`), and a
    refusal found only by the builder costs a build; the arithmetic is the
    plan's own numbers, so it is said here, with the thickness to use.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    out: list[Finding] = []
    for i, st in enumerate(steps):
        if "[enclosure]" not in st:
            continue
        box = _enclosure_box(st, params)
        problem = ((box or {}).get("slots") or {}).get("head_problem")
        if problem:
            out.append(Finding("D3", f"Step {i + 1}'s [enclosure]: {problem}.",
                               blocking=True))
    return out

#: The thinnest strip of wall worth leaving between two openings in one face.
OPENING_WEB_MM = 1.5

_OPENING_FACE = re.compile(r"(?<![\w(,])([+-][XY])\s+face\b|\bface\s*[=:]?\s*[\x22\x27`]?([+-][XY]|front|"
                        r"back|left|right)\b|\b(front|back|left|right)\s+face\b", re.I)
_THROUGH = re.compile(r"\bthrough\b", re.I)
_SIZE_EXPR = r"\b{word}\s*(?:_mm)?\s*[=:]?\s*([\w.+\-*/ ()]+?)(?=\s*(?:,|;|$)|\s+(?:{stop})\b)"
_STOPS = "width|height|depth|length|through|on|centre|center|at|operation"
_CENTRE_TUPLE = re.compile(r"\bcent(?:re|er)(?:d)?\s*(?:at)?\s*[=:]?\s*"
                           r"\(((?:[^()]|\([^()]*\))*)\)", re.I)


_NAMED_COORD = re.compile(r"\b([XYZ])\s*=\s*([^,;]+?)(?=\s*,\s*[XYZ]\s*=|\s*(?:,|;|$)|\s+(?:operation|through|depth|width|height|length)\b)",
                          re.I)


def _centre_parts(step: str) -> list[str] | None:
    """An opening's centre as three coordinate expressions, however written.

    "centre at (x, y, z)" and "center X = +44 mm, Y = +34.9 mm, Z = 22.6 mm +
    (7/2) = 26.1 mm" (20261011_095845, where every opening was written the
    second way and every check reading a centre skipped it). For a named
    coordinate the LAST "= value" is the value: the planner shows its sum.
    """
    tup = _CENTRE_TUPLE.search(step)
    if tup:
        # "(x=-30, y=+outer_width/2, z=10)" names each axis inside the brackets
        # (20261011_123828), and "x=-30" is not a number.
        return [re.sub(r"^\s*[xyzXYZ]\s*=\s*", "", part)
                for part in _top_level_split(tup.group(1))]
    at = re.search(r"\bcent(?:re|er)(?:d)?\b", step, re.I)
    if not at:
        return None
    named = {m.group(1).upper(): m.group(2).split("=")[-1].strip()
             for m in _NAMED_COORD.finditer(step[at.end():])}
    if not {"X", "Y", "Z"} <= set(named):
        return None
    return [named["X"], named["Y"], named["Z"]]


def _size_expr(step: str, word: str) -> str | None:
    hit = re.search(_SIZE_EXPR.format(word=word, stop=_STOPS), step, re.I)
    return hit.group(1) if hit else None


def _opening_sizes(step: str, params: dict) -> tuple[float | None, float | None]:
    """An opening's size ALONG its face and UP it, however the step words them.

    Plans say "width 13, height 8", and plans that copy `face_pocket`'s own
    slots say "length=12.5, width=7" — where the action's `length` runs along
    the face and its `width` up it (`_axes` in the template: front is x then
    z). 20261011_055920 wrote every opening the second way, so reading
    `width` as the size along the face took a 7 mm height for the span and
    found no height at all: two openings with no wall between them passed.
    """
    width = _plan_value(_size_expr(step, "width") or "", params)
    height = _plan_value(_size_expr(step, "height") or "", params)
    if height is None:
        length = _plan_value(_size_expr(step, "length") or "", params)
        if length is not None and width is not None:
            return length, width
    return width, height


_OPENING_MARK = re.compile(r"\[(?:face_pocket|slot_cut)\]|\bface_pocket\b|\bslot_cut\b")
_SUB_ITEM = re.compile(r"\n\s*[a-z][.)]\s+")


def _opening_items(steps: list[str]) -> list[tuple[int, str, str]]:
    """Every opening a plan cuts: (step number, its own text, the whole step).

    One step is usually one opening. 20261011_142659 wrote five in one —
    "4. Add the port cutouts ... a. RJ45 ... b. USB-A ... c. USB-C ..." — with
    `face_pocket` unbracketed, so every check reading openings saw at most
    the first. A step is split at its lettered items, each an opening.
    """
    out: list[tuple[int, str, str]] = []
    for n, st in enumerate(steps, 1):
        if not _OPENING_MARK.search(st):
            continue
        parts = _SUB_ITEM.split(st)
        items = [p for p in parts[1:] if _OPENING_MARK.search(p)
                 or _OPENING_FACE.search(p)] if len(parts) > 1 else []
        out += [(n, item, st) for item in (items or [st])]
    return out


def _top_level_split(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return parts + [cur]


def _plan_value(expr: str, params: dict) -> float | None:
    """A step's number: a literal, a parameter, or arithmetic over them."""
    text = re.sub(r"(?<=[\d.)])\s*mm\b", "", str(expr or "")).strip()
    if not text:
        return None
    for name in sorted(params, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b", f"({params[name]:g})", text)
    num = _number(text)
    if num is not None:
        return num
    import ast
    try:
        node = ast.parse(text, mode="eval")
    except SyntaxError:
        return None
    if not all(isinstance(n, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                              ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub,
                              ast.UAdd))
               for n in ast.walk(node)):
        return None
    try:
        return float(eval(compile(node, "<plan>", "eval"), {"__builtins__": {}}))
    except (ZeroDivisionError, TypeError, ValueError):
        return None


def _overlapping_opening_findings(plan: dict) -> list[Finding]:
    """Openings cut through one face that overlap, or leave no wall between.

    A live 2026-10-10 Pi 5 case planned eight port slots along one long wall
    — at x 6.75-13.25, 15.5-28.5, 27.5-40.5, 39.5-52.5, ... — each overlapping
    or touching the next. Each cut after the first found part of its space
    already gone: "removed 0 of 260", "opened no passage", and the builder spent
    its steps on them. Two openings that overlap are one opening, and the
    numbers to make it are in the plan.

    Read off `[face_pocket]`/`[slot_cut]` steps that state a face, a width and a
    centre, resolved through the plan's own parameters; grouped by face and
    compared along the face. Blocking: the arithmetic is certain.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    by_face: dict[str, list[tuple[float, float, float, float, int]]] = {}
    last_z: dict[int, float] = {}
    for n, st, whole in _opening_items(steps):
        if not _THROUGH.search(whole):
            continue
        face = _OPENING_FACE.search(st)
        coords = _centre_parts(st)
        if not (face and coords) or len(coords) != 3:
            continue
        key = next(g for g in face.groups() if g).lower()
        along = 1 if key in ("+x", "-x", "left", "right") else 0
        w, h = _opening_sizes(st, params)
        c = _plan_value(coords[along], params)
        z = _plan_value(coords[2], params)
        if z is None and re.search(r"\bsame\b", coords[2], re.I):
            z = last_z.get(n)          # "Z = same as above"
        if z is not None:
            last_z[n] = z
        if None in (w, h, c, z) or w <= 0 or h <= 0:
            continue
        by_face.setdefault(key, []).append((c - w / 2, c + w / 2, z - h / 2, z + h / 2, n))
    findings: list[Finding] = []
    for key, spans in by_face.items():
        spans.sort()
        clash = [(a, b) for i, a in enumerate(spans) for b in spans[i + 1:]
                 if b[0] - a[1] < OPENING_WEB_MM
                 and min(a[3], b[3]) - max(a[2], b[2]) > -OPENING_WEB_MM]
        if not clash:
            continue
        pairs = "; ".join(f"steps {a[4]} and {b[4]} ({a[0]:g}-{a[1]:g} and "
                          f"{b[0]:g}-{b[1]:g})" for a, b in clash[:4])
        lo = min(a[0] for a, _ in clash)
        hi = max(b[1] for _, b in clash)
        findings.append(Finding(
            "D9",
            f"Openings cut through the {key} face overlap or leave less than "
            f"{OPENING_WEB_MM:g} mm of wall between them: {pairs}. Each cut "
            f"after the first finds part of its space already gone. Merge them "
            f"into one opening spanning {lo:g} to {hi:g} along the face, or "
            f"move them at least {OPENING_WEB_MM:g} mm apart.",
            blocking=True))
    return findings


#: Each connector's name as plans and briefs write it, most specific first:
#: "micro-HDMI" must not be read as HDMI, nor "USB-C" as USB-A.
_CONNECTOR_NAMES: tuple[tuple[str, re.Pattern], ...] = tuple(
    (name, re.compile(rx, re.I)) for name, rx in (
        ("micro-HDMI", r"\bmicro[- ]?hdmi\b|\bhdmi[- ]?(?:type[- ]?)?d\b"),
        ("mini-HDMI", r"\bmini[- ]?hdmi\b"),
        ("HDMI", r"\bhdmi\b"),
        ("USB-C", r"\busb[- ]?c\b|\btype[- ]?c\b"),
        ("micro-USB", r"\bmicro[- ]?usb\b"),
        ("USB-A stacked pair", r"\b(?:stacked|dual|double)\s+usb\b|\busb[- ]?a?\s+stack"),
        ("USB-A", r"\busb[- ]?a\b|\btype[- ]?a\b"),
        ("RJ45 Ethernet", r"\bethernet\b|\brj[- ]?45\b"),
        ("3.5 mm audio jack", r"\baudio\b|\bheadphone\b|\b3\.5\s*mm\s+jack\b"),
        ("DC barrel jack", r"\bbarrel\b|\bdc[- ](?:jack|in)\b"),
        ("pin header", r"\bgpio\b|\bpin header\b|\bheader\b"),
    ))
_PORT_WORDS = re.compile(r"\bports?\b|\bplugs?\b|\bconnectors?\b|\bsockets?\b",
                         re.I)
_ON_LID = re.compile(r"\blid(?:_body)?\b|\+z\s*face|\btop\s+face\b", re.I)
_ON_WALL = re.compile(r"\b(?:side\s+)?walls?\b|\bsides?\b|(?<![\w(,])[+-][XY]\b|"
                      r"\b(?:front|back|left|right)\b", re.I)
_OPENING_STEP = re.compile(r"\[(?:face_pocket|slot_cut|hole)\]")
#: What a device is: a thing with a board in it, which connectors stand on —
#: never a card or a cable, which are articles in their own right.
_DEVICE_WORDS = re.compile(r"\b(?:board|pcb|raspberry|arduino|esp32|module|"
                           r"controller|computer|router|pi\s*\d|device)\b", re.I)


def _connectors_named(text: str) -> list[str]:
    """Every connector the text names, each once, most specific reading."""
    found, rest = [], str(text or "")
    for name, rx in _CONNECTOR_NAMES:
        if rx.search(rest):
            found.append(name)
            rest = rx.sub(" ", rest)
    return found


def _opening_size(step: str, params: dict) -> tuple[float, ...] | None:
    """The opening's two sizes, or its diameter, resolved through the plan."""
    dia = _plan_value(_size_expr(step, r"(?:diameter|dia)") or "", params)
    if dia:
        return (dia,)
    pair = []
    for word in ("width", "height", "length"):
        val = _plan_value(_size_expr(step, word) or "", params)
        if val:
            pair.append(val)
    return tuple(pair[:2]) if len(pair) >= 2 else None


def _connector_findings(plan: dict | None, requirements,
                        brief) -> list[Finding]:
    """A case's port openings, against the standard connectors they are for.

    A live 2026-10-11 Pi 5 run (20261011_033724) — brief: "it needs all the
    plugs accessible" — cut seven openings, every one through the LID, at
    sizes the spec had guessed: 14 x 6 for an RJ45 jack that is 16 x 13.5,
    12 x 3 for a USB-A plug whose shell alone is 12 x 4.5. And it sized the
    device 10 mm tall: the Ethernet jack alone stands 13.5. Plug sizes are
    published standards, `CONNECTORS` holds them, and every one of these is
    arithmetic over the plan:

    * an opening that names an EDGE connector and is cut through the lid —
      that plug goes in sideways, through the wall the connector faces;
    * an opening that names one connector and is smaller than its plug;
    * a case whose brief is about ports, with two or more openings cut
      through it, none of them in a side wall;
    * a device whose stated height is under its tallest named connector plus
      the board it stands on.

    All blocking. Anything the plan does not name, or sizes it cannot
    resolve, are left alone.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = dict(_parameters(plan or {}))
    req = requirements if isinstance(requirements, dict) else {}
    context = " ".join([str(brief or ""), json.dumps(req, default=str)])
    findings: list[Finding] = []

    # Each lettered item of a step is its own opening (`_opening_items`);
    # a [hole] step is one.
    openings = [(n, st) for n, st, whole in _opening_items(steps)
                if re.search(r"\bthrough\b|\bcut\b", whole, re.I)]
    openings += [(n, st) for n, st in enumerate(steps, 1)
                 if "[hole]" in st and not _OPENING_MARK.search(st)
                 and re.search(r"\bthrough\b|\bcut\b", st, re.I)]
    for n, st in openings:
        named = _connectors_named(st)
        if len(named) != 1:
            continue
        con = CONNECTORS[named[0]]
        if con.entry == "edge" and _ON_LID.search(st) and not _ON_WALL.search(
                _ON_LID.sub(" ", st)):
            findings.append(Finding(
                "D3",
                f"Step {n} cuts the {con.name} opening through the lid. A "
                f"{con.name} plug goes in sideways, from the board's edge, so "
                f"its opening goes through the SIDE WALL that edge faces, "
                f"{_fmt_size(con.size_mm, con.round)} and centred on the "
                f"connector's height above the floor.",
                blocking=True))
            continue
        size = _opening_size(st, params)
        if size is None or not con.min_mm[0]:
            continue
        need = sorted(con.min_mm)
        have = sorted(size) if len(size) == 2 else [size[0], size[0]]
        if con.round and len(size) == 1:
            short = size[0] < con.min_mm[0]
        else:
            short = have[0] < need[0] or have[1] < need[1]
        if short:
            findings.append(Finding(
                "D3",
                f"Step {n} cuts the {con.name} opening "
                f"{' x '.join(f'{v:g}' for v in size)}, and {_article(con.name)} {con.name} "
                f"plug's shell does not pass anything under "
                f"{_fmt_size(con.min_mm, con.round)}. Cut it "
                f"{_fmt_size(con.size_mm, con.round)}, which also clears a "
                f"moulded plug body.",
                blocking=True))

    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    fn = fn if isinstance(fn, dict) else {}
    encloses = str(fn.get("mode") or "").lower() == "encloses"
    is_case = encloses or any("[enclosure]" in st for st in steps)
    asks_ports = bool(_PORT_WORDS.search(context) or _connectors_named(context))
    through = [(n, st) for n, st in openings if re.search(r"\bthrough\b", st, re.I)]
    if is_case and asks_ports and len(through) >= 2:
        on_lid = [n for n, st in through if _ON_LID.search(st)]
        on_wall = [n for n, st in through
                   if _ON_WALL.search(_ON_LID.sub(" ", st))]
        if len(on_lid) == len(through) and not on_wall:
            findings.append(Finding(
                "D3",
                f"Every opening in this case (steps "
                f"{', '.join(map(str, on_lid))}) goes through the lid, and a "
                f"device's ports sit on the EDGES of its board: a plug goes "
                f"in sideways, through the side wall the connector faces. "
                f"Only pins pointing up (a header) are reached through the "
                f"lid. Cut each port's opening in its wall — [face_pocket] "
                f"through=yes on the base's side — naming the connector, at "
                f"the size CONNECTORS gives.",
                blocking=True))

    article = _three_dims(fn.get("article_mm"))
    floor = device_height_floor(str(fn.get("holds") or ""),
                                context + " " + " ".join(steps))
    if article is not None and encloses and floor:
        need_h, tallest = floor
        if min(article) < need_h - 0.5:
            findings.append(Finding(
                "D3",
                f"The device is planned {min(article):g} mm tall, and it "
                f"has {_article(tallest)} {tallest} on it, which stands "
                f"{CONNECTORS[tallest].above_board_mm:g} above its "
                f"{BOARD_THICKNESS_MM:g} board: the device is at least "
                f"{need_h:g}, before whatever it stands on. Size "
                f"article_mm and the cavity from that height, and the "
                f"openings from the connectors' heights in it.",
                blocking=True))
    return findings


def _article(word: str) -> str:
    return "an" if word[:1].upper() in "AEIOU" or word.startswith(("RJ", "HDMI", "SD")) else "a"


def device_height_floor(holds: str, context: str) -> tuple[float, str] | None:
    """How tall a held DEVICE is at the least, and the connector that says so.

    None unless `holds` is a device (a board, not a card or a cable) and the
    context names a connector on it other than the article itself. The floor
    is the tallest named connector plus the board it is soldered to.
    """
    if not _DEVICE_WORDS.search(holds or ""):
        return None
    held = set(_connectors_named(holds))
    named = [nm for nm in _connectors_named(context) if nm not in held]
    if not named:
        return None
    tallest = max(named, key=lambda nm: CONNECTORS[nm].above_board_mm)
    return CONNECTORS[tallest].above_board_mm + BOARD_THICKNESS_MM, tallest


def article_from_board(requirements: dict | None,
                       brief: str | None = None) -> tuple[dict, str] | None:
    """The spec with the board it is built round recorded as its article.

    20261012_120658, a Pi 4 case: the spec recorded no `article` and sized the
    case from the bare board — 90 x 61 x 7 mm — so `raise_device_height`, which
    raises a held device to its tallest connector, had nothing to raise, and
    the design reviewer stopped the run to ask how tall the case should be.
    For a board `BOARDS` holds the article is not a guess: its footprint is the
    table's, and its height is the board plus its tallest connector (a Pi's
    stacked USB-A pair, 16 mm). A case height shorter than that is dropped for
    the planner to derive, as `raise_device_height` does, unless the user gave
    a size.
    """
    spec = requirements or {}
    if isinstance(spec.get("article"), dict):
        return None
    board = board_named(str(spec.get("part") or ""), brief or "")
    if board is None:
        return None
    names = ["USB-A stacked pair" if p == "USB-A" and "stacked" in board.edges
             else p for p, *_ in (board.ports or ())]
    tall = [(CONNECTORS[n].above_board_mm, n) for n in names if n in CONNECTORS]
    above, tallest = max(tall) if tall else (0.0, "")
    need = round(above + BOARD_THICKNESS_MM, 1)
    fixed = dict(spec, article={"what": board.name,
                                "size_mm": [board.size_mm[0], board.size_mm[1], need],
                                "count": 1, "source": "table"})
    note = (f"the {board.name} recorded as the article by the harness, from the "
            f"board table: {board.size_mm[0]:g} x {board.size_mm[1]:g} mm, "
            f"{need:g} mm tall with its {tallest or 'board'}")
    dims = spec.get("dimensions_mm")
    if isinstance(dims, dict) and not _BRIEF_MEASUREMENT.search(brief or ""):
        short = [k for k, v in dims.items()
                 if re.search(r"height|^h$|^z$", str(k), re.I)
                 and _number(v) is not None and _number(v) < need]
        if short:
            fixed["dimensions_mm"] = {k: v for k, v in dims.items()
                                      if k not in short}
            note += (f"; the case height ({', '.join(f'{dims[k]:g}' for k in short)} "
                     f"mm) was shorter than the board and is left for the "
                     f"planner to derive")
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


#: What the spec says a known board's case is built with; also the marker
#: that says it has been said.
BOARD_CASE_ASSUMPTION = (
    "This case is built as ONE [enclosure] step (base and lid, closure as "
    "asked) with no posts or port openings of its own: the harness lays the "
    "board's posts, every port and the header out from the {board}'s "
    "published drawing")


def board_case_note(requirements: dict | None,
                    brief: str | None = None) -> tuple[dict, str] | None:
    """The spec told, as an assumption, that a board's case is [enclosure].

    Four of four Pi 4 case runs (20261012) planned their own box first —
    extrude, shell, a stepped-lip lid, posts and ports of their own — and the
    gate (`_board_case_box_findings`) sent each one back: a gate round and a
    replan, minutes apiece. The catalog note saying so (#298) did not change
    the first plan. The planner is told the spec is authoritative, so the
    spec says it.
    """
    spec = requirements or {}
    board = board_named(str(spec.get("part") or ""),
                        json.dumps(spec.get("article") or ""), brief or "")
    if board is None:
        return None
    if not _CASE_WORDS.search(" ".join([str(brief or ""),
                                        str(spec.get("part") or "")])):
        return None
    note = BOARD_CASE_ASSUMPTION.format(board=board.name)
    if note in (spec.get("assumptions") or []):
        return None
    fixed = dict(spec)
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


def raise_device_height(requirements: dict | None,
                        brief: str | None = None) -> tuple[dict, str] | None:
    """The spec with its held device as tall as its connectors, and a note.

    20261011_041913: the spec named every port of a Pi 5 with its standard
    size and face — an RJ45 opening 16.5 x 14 among them — and declared the
    device it was for `size_mm: [85, 56, 2]`, the bare board. The gate then
    held the plan to that article exactly, and to the connectors' height, and
    no plan could satisfy both; the run built the one the gate had rejected.
    The floor is certain — the jack stands on the board — so the harness
    raises the article's height to it rather than spending a round asking.
    Like `widen_frame`, never over a size the user gave.
    """
    spec = requirements or {}
    if _BRIEF_MEASUREMENT.search(brief or ""):
        return None
    art = spec.get("article")
    if not isinstance(art, dict):
        return None
    dims = _three_dims(art.get("size_mm"))
    if dims is None:
        return None
    context = " ".join([str(brief or ""), json.dumps(spec, default=str)])
    floor = device_height_floor(str(art.get("what") or ""), context)
    if floor is None:
        return None
    need, tallest = floor
    low = min(range(3), key=lambda i: dims[i])
    if dims[low] >= need - 0.5:
        return None
    fixed_dims = list(dims)
    fixed_dims[low] = need
    note = (f"the {art.get('what') or 'device'} raised from {dims[low]:g} to "
            f"{need:g} mm tall by the harness: its {tallest} stands "
            f"{CONNECTORS[tallest].above_board_mm:g} above a "
            f"{BOARD_THICKNESS_MM:g} board, and a case is sized by the device, "
            f"never by its bare board")
    fixed = dict(spec)
    fixed["article"] = dict(art, size_mm=fixed_dims)
    # THE CASE'S OWN HEIGHT WAS SIZED FROM THE BOARD TOO. Raising the device
    # and leaving `dimensions_mm` at 11 handed the planner a 15.1 mm Pi in an
    # 11 mm box; it stopped to ask which was meant (20261011_093121). A case
    # height under the device is not a height the case can have, so it is
    # dropped and the planner derives it from the device, as the spec
    # instructions already allow ("leave the overall size out").
    dims_mm = spec.get("dimensions_mm")
    if isinstance(dims_mm, dict):
        tall = [k for k, v in dims_mm.items()
                if re.search(r"height|^h$|^z$", str(k), re.I)
                and _number(v) is not None and _number(v) < need]
        if tall:
            fixed["dimensions_mm"] = {k: v for k, v in dims_mm.items()
                                      if k not in tall}
            note += (f"; the case height ({', '.join(f'{dims_mm[k]:g}' for k in tall)} "
                     f"mm) was shorter than the device and is left for the "
                     f"planner to derive")
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


#: A spec feature that is a blind cavity cut into the part.
_SPEC_CAVITY = re.compile(r"pocket|hole|cavity|recess|bore|socket|well", re.I)
#: A brief for a part that holds things a hand takes in and out.
_HOLDER_BRIEF = re.compile(
    r"\b(holders?|holds?|holding|racks?|organi[sz]ers?|caddy|caddies|docks?|"
    r"cradles?)\b", re.I)
#: Shortest article a shallower pocket still holds by more than half.
SINK_LESS_MIN_ARTICLE_MM = 2.0 * RELEASE_MIN_PROUD_MM


def _spec_cavities(spec: dict) -> list[dict]:
    """The spec's blind cavity features that state a depth, drilled from +Z."""
    feats = spec.get("features")
    out = []
    for f in feats if isinstance(feats, list) else []:
        if not isinstance(f, dict) or _number(f.get("depth_mm")) is None:
            continue
        if not _SPEC_CAVITY.search(str(f.get("type") or "")):
            continue
        if re.search(r"through|yes|true", str(f.get("through") or ""), re.I):
            continue
        face = str(f.get("face") or "+Z")
        if not re.search(r"\+?z|top", face, re.I):
            continue
        out.append(f)
    return out


def _spec_height(spec: dict) -> float | None:
    dims = spec.get("dimensions_mm")
    if not isinstance(dims, dict):
        return None
    for k, v in dims.items():
        if re.search(r"height|^h$|^z$", str(k), re.I) and _number(v):
            return _number(v)
    return None


def _holds_upright(f: dict, art: list[float]) -> bool:
    """Whether cavity *f* is sized for the article standing on its end."""
    short = sorted(art)[:2]
    d = _number(f.get("diameter_mm"))
    if d is not None:
        return short[1] - 0.01 <= d < max(art)
    sides = sorted(v for v in (_number(f.get("length_mm")),
                               _number(f.get("width_mm"))) if v)
    return (len(sides) == 2 and sides[0] >= short[0] - 0.01
            and sides[1] >= short[1] - 0.01 and sides[1] < max(art))


def needs_article(requirements: dict | None, brief: str | None) -> bool:
    """A holder's spec that lists a pocket and records nothing it holds."""
    spec = requirements or {}
    return bool(_HOLDER_BRIEF.search(brief or "") and _spec_cavities(spec)
                and not isinstance(spec.get("article"), dict))


#: Which of an article's sizes a researched field names.
_FACT_ROLE = (("dia", re.compile(r"diam|\bdia\b|\bø", re.I)),
              ("thick", re.compile(r"thick|depth|deep", re.I)),
              ("width", re.compile(r"width|wide|breadth", re.I)),
              ("length", re.compile(r"length|long|height|tall", re.I)))
_FACT_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:–|—|-|to)\s*(\d+(?:\.\d+)?)")
_COUNT_WORD = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}


def article_from_research(requirements: dict | None, facts, subject: str,
                          brief: str | None = None,
                          device: str = "") -> tuple[dict, str] | None:
    """The spec with the article it holds recorded from VERIFIED research.

    20261012_105938 (five USB drives) wrote a spec with five pockets and no
    `article`; sent back once for it by `spec_findings`, it answered again
    without one, as `widen_frame` records a single bounce doing before. The
    research it was given had verified the sizes (at most 3 in long, 1 in
    wide, under 0.5 in thick), so the harness records them. Each size is the
    largest the facts give — a range's upper end, a "maximum" — because a
    pocket has to take any real one. Only when the facts give all three
    sizes, or a diameter and a length; never a guess.
    """
    spec = requirements or {}
    # A CASE ROUND A NAMED DEVICE HOLDS THAT DEVICE. Both live iPhone 16
    # cases of 20261013 wrote `article: null`, so the carried article, its
    # retainer and its lip — all read from `article` — never applied, while
    # research had the phone's three sizes. *device* is the one research
    # found the brief built round (`research.Targets.device`).
    cased = bool(device) and not isinstance(spec.get("article"), dict)
    if cased:
        subject = device
    elif not needs_article(spec, brief) or not subject:
        return None
    best: dict[str, float] = {}
    shortest: float | None = None
    for fact in facts or []:
        if str(getattr(fact, "status", "VERIFIED")) != "VERIFIED":
            continue                   # a recalled number is not a size
        mm = _number(getattr(fact, "value_mm", None))
        if mm is None or mm <= 0:
            continue
        value = str(getattr(fact, "value", ""))
        hit = _FACT_RANGE.search(value)
        low = None
        if hit and mm > 0:
            lo, hi = sorted((float(hit.group(1)), float(hit.group(2))))
            # value_mm is the range's low end in mm, whatever unit the page
            # wrote: "1.5 to 3 inches" carries 38.1.
            unit = next((k for k in (1.0, 10.0, 25.4, 1000.0)
                         if lo > 0 and abs(mm - lo * k) / (lo * k) < 0.02), None)
            if unit is not None:
                low, mm = mm, hi * unit        # its upper end, in mm
        field = str(getattr(fact, "field", ""))
        role = next((r for r, pat in _FACT_ROLE if pat.search(field)), None)
        if role == "length" and low is not None:
            shortest = round(low if shortest is None else min(shortest, low), 1)
        if role is not None:
            best[role] = max(best.get(role, 0.0), round(mm, 1))
    if "dia" in best and "length" in best:
        size = [best["dia"], best["dia"], best["length"]]
    elif all(k in best for k in ("length", "width", "thick")):
        size = sorted([best["length"], best["width"], best["thick"]],
                      reverse=True)
    else:
        return None
    article = {"what": subject, "size_mm": size, "source": "research"}
    if cased:
        article["carried"] = bool(_CARRIED_CASE.search(brief or ""))
    if shortest is not None and shortest < max(size):
        article["shortest_mm"] = shortest
    count = None if cased else re.search(
        r"\b(\d+|" + "|".join(_COUNT_WORD) + r")\b",
        (brief or "").split("own words:")[-1], re.I)
    if count:
        word = count.group(1).lower()
        article["count"] = int(word) if word.isdigit() else _COUNT_WORD[word]
    fixed = dict(spec, article=article)
    note = (f"the article recorded by the harness from verified research: "
            f"{subject}, {' x '.join(f'{v:g}' for v in size)} mm — the "
            f"largest each size comes in, so every pocket takes any real one"
            + (f"; the shortest is {shortest:g} mm long, and a pocket's depth "
               f"lets that one stand proud" if "shortest_mm" in article else ""))
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


#: A part that goes everywhere with the device in it.
_CARRIED_CASE = re.compile(r"\b(?:case|sleeve|cover|bumper|holster|skin|pouch|"
                           r"shell)\b", re.I)
#: A device used THROUGH its face: a case for one leaves the face open.
_SCREEN_DEVICE = re.compile(r"\b(?:i?phone|smartphone|pixel|galaxy|ipad|tablet|"
                            r"kindle|e-?reader|watch|switch|steam\s+deck|"
                            r"game\s*boy|console)\b", re.I)
#: A feature on a device's back: named so, a flash, or a camera or lens not
#: called front (a phone's "camera" with no qualifier is its main one).
_REAR = re.compile(r"\b(?:rear|back|flash)\b|^(?!.*\bfront\b).*\b(?:camera|lens)", re.I)
#: How far a case's lip reaches over a screened device's face, each side.
SCREEN_LIP_MM = 1.5


def screen_opening(requirements: dict | None, device: str,
                   brief: str | None = None) -> tuple[dict, str] | None:
    """The spec with its device's screen left open, when it covers it.

    BOTH LIVE iPHONE 16 CASES OF 20261013 SHUT THE SCREEN IN. Their specs
    listed the camera, the ports and the buttons, an earpiece hole on +Z,
    and nothing for the screen, so each plan built a closed box round the
    phone with a 5 mm hole over its display. A case for a device used
    through its face (a phone, a tablet, a watch, a handheld console) leaves
    that face open: in the case's frame the device lies on its back, so its
    face looks +Z, and the opening is the device's footprint less
    `SCREEN_LIP_MM` a side — the lip that keeps it in. Openings the spec
    put on +Z inside that one (an earpiece, a front camera) go: the window
    already opens them, and a pocket over a window cuts nothing.

    Only for a CASE (`_CARRIED_CASE` in the brief) round a screened device
    whose spec records it as the `article`, and only when no opening already
    takes half the device's face.
    """
    spec = requirements or {}
    art = spec.get("article")
    if not (device and _SCREEN_DEVICE.search(device)
            and _CARRIED_CASE.search(brief or "") and isinstance(art, dict)):
        return None
    size = _three_dims(art.get("size_mm"))
    if not size:
        return None
    long_, wide, _thin = sorted(size, reverse=True)
    feats = [f for f in spec.get("features") or [] if isinstance(f, dict)]
    x, y, _z = _spec_extents(spec)
    along_x = not (x and y and y > x)        # the device's length runs along X
    w = round((long_ if along_x else wide) - 2 * SCREEN_LIP_MM, 2)
    h = round((wide if along_x else long_) - 2 * SCREEN_LIP_MM, 2)
    # A SCREEN OPENING AS BIG AS THE DEVICE HOLDS NOTHING IN. 20261013_185334
    # listed the display at the phone's own 71.63 x 147.64 — no lip, so the
    # phone falls out of the front — and turned across the case's length.
    # One on +Z that leaves no lip, or runs the wrong way, is made the
    # lipped one; one that already has its lip stands.
    resized = ""
    for i, f in enumerate(feats):
        place = spec_opening_place(f)
        if not place or place["w"] * place["h"] < 0.5 * long_ * wide:
            continue
        if place["face"] != "+Z" or (place["w"] <= w + 0.01 and place["h"] <= h + 0.01
                                     and abs(place["along"]) < 1e-6
                                     and abs(place["level"]) < 1e-6):
            return None
        resized = (f"{place['w']:g} x {place['h']:g} mm, which "
                   + ("leaves no lip" if place["w"] * place["h"] >= w * h
                      else "runs across the case's length"))
        feats = feats[:i] + feats[i + 1:]
        break
    covered = [i for i, f in enumerate(feats)
               if (p := spec_opening_place(f)) and p["face"] == "+Z"
               and abs(p["along"]) + p["w"] / 2 <= w / 2
               and abs(p["level"]) + p["h"] / 2 <= h / 2]
    # A REAR camera on the screen side is on the wrong face, not inside the
    # screen: it goes to the back, where the window cannot swallow it
    # (20261013_203643 put its rear camera, flash and mic on +Z).
    rear = [i for i in covered if _REAR.search(_opening_name(feats[i]))]
    moved = [dict(feats[i], face="-Z") for i in rear]
    covered = [i for i in covered if i not in rear]
    inside = [feats[i] for i in covered]
    kept = [f for i, f in enumerate(feats) if i not in covered and i not in rear] + moved
    screen = {"type": "opening", "for": "screen", "face": "+Z", "along_mm": 0,
              "across_mm": 0, "width_mm": w, "height_mm": h, "source": "harness"}
    note = (f"the {device}'s screen left open: a {w:g} x {h:g} mm opening on "
            f"+Z, its footprint less a {SCREEN_LIP_MM:g} mm lip each side"
            + (f" (the spec's was {resized})" if resized else "")
            + (", which already opens the "
               + ", ".join(_opening_name(f) for f in inside)
               if inside else "")
            + ("; the " + ", ".join(_opening_name(f) for f in moved)
               + " moved from +Z, the screen side, to -Z, the back"
               if moved else ""))
    fixed = dict(spec, features=kept + [screen])
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


def sink_less(requirements: dict | None,
              brief: str | None = None) -> tuple[dict, str] | None:
    """The spec with its article-holding pockets shallow enough to grip.

    20261012_093056 (six AA cells, upright) specified a 48 mm block with
    every pocket 48 mm deep, "to leave 2 mm of battery protruding for grip",
    against the prompt's own rule of 6 mm. The gate held the plan to the
    rule and the build cut 44 mm; the inspector then held the BUILD to the
    spec's 48, the critic proposed it, and the builder cut through the
    floor twice and stopped twice to ask. The spec is what every stage
    after the gate still reads, so it is corrected where it is written.
    Only for a pocket sized for the article stood on end, with the article
    long enough to be held by most of its length; a short or flat article
    needs a finger notch instead, which is the gate's to ask for. Never
    over a size the user gave, an installed article, a closed mouth, or a
    finger feature the spec already lists.
    """
    spec = requirements or {}
    if _BRIEF_MEASUREMENT.search(brief or ""):
        return None
    art = spec.get("article")
    if not isinstance(art, dict):
        return None
    dims = _three_dims(art.get("size_mm"))
    if dims is None or max(dims) < SINK_LESS_MIN_ARTICLE_MM:
        return None
    feats_text = json.dumps(spec.get("features"), default=str)
    if (_INSTALLED_ARTICLE.search(str(art.get("what") or ""))
            or spec_closures(spec) or _RELEASE_WORDS.search(feats_text)):
        return None
    length = max(dims)
    short = _number(art.get("shortest_mm"))
    if short and SINK_LESS_MIN_ARTICLE_MM <= short < length:
        length = short          # the shortest real one has to stand proud too
    grip = round(length - RELEASE_MIN_PROUD_MM, 1)
    cavities = _spec_cavities(spec)

    def sunk(f) -> bool:
        return (isinstance(f, dict) and f in cavities and _holds_upright(f, dims)
                and _number(f["depth_mm"]) > grip + 0.05)

    feats = spec.get("features") if isinstance(spec.get("features"), list) else []
    was = sorted({_number(f["depth_mm"]) for f in feats if sunk(f)})
    if not was:
        return None
    fixed = dict(spec)
    fixed["features"] = [dict(f, depth_mm=grip) if sunk(f) else f
                         for f in feats]
    # THE PART IS AS TALL AS ITS POCKET AND ITS FLOOR. 20261012_102504 had its
    # 51 mm pockets made 44.5 and kept the 54 mm block sized round them: a
    # 9.5 mm floor where the spec had chosen 3. The spec's own floor is kept.
    height, key = _spec_height(spec), None
    dims_mm = spec.get("dimensions_mm")
    if isinstance(dims_mm, dict):
        key = next((k for k in dims_mm if re.search(r"height|^h$|^z$", str(k),
                                                    re.I)), None)
    deepest = max(was)
    shorter = ""
    if height and key is not None and deepest < height:
        floor = height - deepest
        fixed["dimensions_mm"] = dict(dims_mm, **{key: round(grip + floor, 1)})
        shorter = (f", and the part {grip + floor:g} mm tall (was {height:g}) "
                   f"so its {floor:g} mm floor stays what the spec chose")
    note = (f"the {art.get('what') or 'article'} pockets made {grip:g} mm deep "
            f"(were {', '.join(f'{w:g}' for w in was)}) by the harness: a "
            f"{length:g} mm article must stand {RELEASE_MIN_PROUD_MM:g} mm "
            f"proud of its pocket to be pulled out by hand. This depth is "
            f"the spec's; build and inspect to it{shorter}")
    fixed["assumptions"] = [a for a in (spec.get("assumptions") or [])
                            if not re.search(r"depth", str(a), re.I)] + [note]
    return fixed, note


#: Words in what the user said that make a lid theirs to want: a lid named,
#: something closed, or a thing that is closed by nature (a case, a box).
_ASKS_FOR_A_LID = re.compile(
    r"\b(lids?|covers?|covered|caps?|clos\w*|seal\w*|screws?|snap\w*|"
    r"latch\w*|hinge\w*|cases?|enclos\w*|box\w*|housings?|containers?|"
    r"tins?|dust\w*|protect\w*|lock\w*|shut)\b", re.I)


def spec_closures(requirements: dict | None) -> list[dict]:
    """The spec's `closure` features: how its lid is held, if it has one."""
    feats = (requirements or {}).get("features")
    return [f for f in feats if isinstance(f, dict)
            and str(f.get("type") or "").strip().lower() == "closure"
            ] if isinstance(feats, list) else []


def drop_unasked_closure(requirements: dict | None,
                         words: str | None) -> tuple[dict, str] | None:
    """The spec without a lid nobody asked for, and a note; None if kept.

    20261012_073018 asked for "a holder for 6 AA batteries standing upright".
    The spec added `{"type": "closure", "by": "snap fit"}` to "prevent
    the batteries moving vertically", and the planner then spent every
    replan on the lid: a revolve and a pattern, then six pockets and a lid
    plate, then an [enclosure] with its lid on screws, across three gate
    rounds, for a part that holds by its pockets. A lid is the user's to
    ask for. *words* is everything the user said (the brief, its answers,
    a change they asked for), and a closure stays the moment any of it
    names one or names a thing that is closed by nature.
    """
    spec = requirements or {}
    closures = spec_closures(spec)
    if not closures or _ASKS_FOR_A_LID.search(words or ""):
        return None
    how = ", ".join(str(f.get("by") or "a lid") for f in closures)
    note = (f"the closure ({how}) dropped by the harness: nothing the user "
            f"said asks for a lid, so the part is open and holds by its own "
            f"shape. Build no lid, no lid plate and no [enclosure]")
    fixed = dict(spec)
    fixed["features"] = [f for f in spec["features"]
                         if not (isinstance(f, dict)
                                 and str(f.get("type") or "").strip().lower()
                                 == "closure")]
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


#: A step that holds a board in place: standoffs or posts at its mounting
#: holes, a ledge or rails it rests on, or screws through it.
_BOARD_MOUNT = re.compile(
    r"stand[- ]?offs?|spacers?|pillars?|\bledges?\b|\brails?\b|"
    r"\bmounting[ -]?(?:holes?|posts?|bosses?|pattern|points?)|"
    r"\b(?:board|pcb)[ -]?(?:mounts?|supports?|posts?|bosses?|holes?|screws?)\b|"
    r"\bmount(?:s|ed|ing)?\s+(?:the\s+)?(?:board|pcb|device)\b|\bm2(?:\.5)?\b",
    re.I)


def _device_mount_findings(plan: dict | None) -> list[Finding]:
    """A case for a board that nothing in it holds.

    Of the 38 logged plans for a case around a circuit board, one mounted the
    board: 20261011_024959's four M2.5 holes. Every other one built walls, a
    lid, its screws and its openings, and left the board to slide about on
    the floor. A Pi 5 case run (20261011_051812) completed and passed every
    check with nothing to hold the Pi, and with its Ethernet opening cut down
    into the floor, where a board lying flat would put the jack. The word
    "boss" is no evidence by itself: every one of those plans had four,
    for the lid's screws.

    Blocking when the plan encloses a device (`_DEVICE_WORDS` in what it
    holds) and no step but the box itself stands the board on anything.
    """
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict) or str(fn.get("mode") or "").lower() != "encloses":
        return []
    holds = str(fn.get("holds") or "")
    if not _DEVICE_WORDS.search(holds) or _connectors_named(holds) and not \
            re.search(r"\b(?:board|pcb|raspberry|arduino|esp32|pi\s*\d|computer|"
                      r"router|controller|module)\b", holds, re.I):
        return []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    if any(_BOARD_MOUNT.search(st) for st in steps
           if fusion_actions.step_action(st) != "enclosure"):
        return []
    return [Finding(
        "D3",
        f"Nothing in this plan holds {holds or 'the device'}: it would lie "
        f"loose on the floor of its case, and slide whenever a plug goes in. "
        f"A board stands on STANDOFFS at its own mounting holes (look the "
        f"pattern up — it is a fact about the board): a [rod] along z, about "
        f"Ø6, 3 to 5 mm tall from the floor, joined to the base, with a [hole] "
        f"pilot for the board's screw in each. Then every port opening is "
        f"centred at floor + standoff + board + half the connector's height, "
        f"never cut down into the floor.",
        blocking=True)]


_POST_WORDS = re.compile(r"stand[- ]?offs?|\bposts?\b|spacers?|pillars?|"
                         r"\bmounting\b|\bboard\s+(?:screws?|holes?)", re.I)
_NOT_A_POST = re.compile(r"\[(?:face_pocket|slot_cut)\]|\bface_pocket\b|\bopenings?\b|"
                         r"\bcut-?outs?\b|\bports?\b", re.I)
_TUPLE = re.compile(r"\(((?:[^()]|\([^()]*\))*)\)")
_BOX_CENTRE = r"\bcent(?:er|re)_{axis}(?:_mm)?\s*[=:]?\s*([\w.+\-*/()]+)"
#: How far a post may sit from the hole it is under.
BOARD_HOLE_SLACK_MM = 1.5


def _post_points(steps: list[str], params: dict) -> list[tuple[float, float]]:
    """Where the plan stands the board's posts: every x, y it gives them."""
    points: list[tuple[float, float]] = []
    for st in steps:
        if "[enclosure]" in st or not _POST_WORDS.search(st):
            continue
        # An opening whose height is worked out from the standoffs mentions
        # them too (20261011_142659: "Z = wall + standoff_h + board ..."),
        # and its centre is not a post.
        if _NOT_A_POST.search(st):
            continue
        for tup in _TUPLE.finditer(st):
            parts = [re.sub(r"^\s*[xyzXYZ]\s*=\s*", "", p)
                     for p in _top_level_split(tup.group(1))]
            if len(parts) not in (2, 3):
                continue
            options = []
            for part in parts[:2]:
                part = part.strip()
                if part.startswith(("±", "+-", "+/-")):
                    bare = re.sub(r"^(?:±|\+/?-)\s*", "", part)
                    value = _plan_value(bare, params)
                    options.append([value, -value] if value is not None else [None])
                else:
                    options.append([_plan_value(part, params)])
            for x in options[0]:
                for y in options[1]:
                    if x is not None and y is not None:
                        points.append((round(x, 2), round(y, 2)))
    return sorted(set(points))


def _board_fits(board, posts: list[tuple[float, float]],
                box: tuple[float, float, float, float] | None = None
                ) -> list[tuple[bool, int, int, float, float]]:
    """Every way the board can lie that puts a hole under each post.

    A fit is (swap, sx, sy, tx, ty): the board's X runs along the box's Y
    when `swap`, each axis is flipped by its sign, and its centre stands at
    (tx, ty). Only TURNS count — a board cannot be laid as its own mirror
    image — so the signs are equal without a swap and opposite with one.
    Posts alone often fit a board turned end for end — two X values fit
    either way round — so given the box (x0, x1, y0, y1), a fit whose board
    would stand out through a wall is dropped.
    """
    half_l, half_w = board.size_mm[0] / 2.0, board.size_mm[1] / 2.0
    holes = [(x - half_l, y - half_w) for x, y in board.holes_mm]
    fits = []
    for swap in (False, True):
        for sx in (1, -1):
            sy = -sx if swap else sx
            laid = [((y if swap else x) * sx, (x if swap else y) * sy)
                    for x, y in holes]
            hx_, hy_ = (half_w, half_l) if swap else (half_l, half_w)
            for hx, hy in laid:
                tx, ty = posts[0][0] - hx, posts[0][1] - hy
                worst = max(min(math.hypot(px - (lx + tx), py - (ly + ty))
                                for lx, ly in laid) for px, py in posts)
                if worst > BOARD_HOLE_SLACK_MM:
                    continue
                if box is not None and not (
                        tx - hx_ >= box[0] - BOARD_HOLE_SLACK_MM
                        and tx + hx_ <= box[1] + BOARD_HOLE_SLACK_MM
                        and ty - hy_ >= box[2] - BOARD_HOLE_SLACK_MM
                        and ty + hy_ <= box[3] + BOARD_HOLE_SLACK_MM):
                    continue
                fits.append((swap, sx, sy, tx, ty))
    return fits


def _board_poses(board, posts: list[tuple[float, float]],
                 box: tuple[float, float, float, float] | None = None
                 ) -> list[tuple[bool, int, int]]:
    """The turns `_board_fits` allows, without where the board stands."""
    return sorted({fit[:3] for fit in _board_fits(board, posts, box)})


def _unsized_box_findings(plan: dict) -> list[Finding]:
    """An `[enclosure]` step that never says how big the box is.

    20261012_144610's approved Pi 4 plan built its box from "hollowed open at
    the top with wall_thickness ... closure screws" and nothing else: no
    length, no width, no height. Every check that reads the box went quiet,
    the board was never laid out, and the gate approved a case with no port
    opening at all; it was built 93 x 64 with none. Blocking: a box nothing
    can measure is a box nothing has checked.
    """
    raw = plan.get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    if box_size(plan) is not None:
        return []
    out = []
    for i, st in enumerate(steps):
        if fusion_actions.step_action(st) != "enclosure":
            continue
        if re.search(r"length|width|height|[\w.]+\s*[×xX]\s*[\w.]+\s*[×xX]", st, re.I):
            continue
        out.append(Finding(
            "D3",
            f"Step {i + 1} builds the box with [enclosure] and never says how "
            f"big it is. Write its length_mm, width_mm and height_mm in that "
            f"step, as numbers or the parameter names that hold them: without "
            f"them nothing can check the box, fit what it holds, or lay out "
            f"its openings.", blocking=True))
    return out


#: A part that closes round what it holds, as opposed to a mount or a plate.
_CASE_WORDS = re.compile(r"\b(cases?|enclosures?|box|housing|shell)\b", re.I)


def _board_case_box_findings(plan: dict | None, requirements,
                             brief) -> list[Finding]:
    """A case for a known board builds its box with [enclosure].

    20261012_114328, a Pi 4 case: the plan built its own box (extrude, shell),
    four revolved standoffs and eleven openings of its own — USB-C beside the
    USB-A stack, both micro-HDMI on the far end — and none of the board
    machinery saw it: `plan_repair._board_case_layout` and the port checks
    read the `[enclosure]` step, and there was none. With one, the harness
    lays the posts, every port and the header out from the board's drawing
    (the Pi 5 case built that way passed 83 of 83 checks against it).
    Blocking; silent for a mount or a plate, which is not a box.
    """
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    holds = str(fn.get("holds") or "") if isinstance(fn, dict) else ""
    req = requirements if isinstance(requirements, dict) else {}
    board = board_named(holds, req.get("part"), json.dumps(req.get("article") or ""),
                        brief)
    if board is None:
        return []
    if not _CASE_WORDS.search(" ".join([str(brief or ""), str(req.get("part") or ""),
                                        str((intent or {}).get("archetype") or "")
                                        if isinstance(intent, dict) else ""])):
        return []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    if not steps or any("[enclosure]" in st for st in steps):
        return []
    return [Finding(
        "D3",
        f"This is a case for the {board.name}, and no step builds it with "
        f"[enclosure]. Build the base and lid as ONE [enclosure] step (length, "
        f"width, height, wall, lid, closure) and leave out your own standoffs "
        f"and port openings: with [enclosure] the harness lays the board's "
        f"posts, every port at its drawing's place and the header slot out "
        f"from the {board.name}'s published drawing. Keep any other feature "
        f"(vents, fillets) as its own step after it.", blocking=True)]


def _fitted_case_findings(plan: dict | None, requirements,
                          brief) -> list[Finding]:
    """A case that wraps one carried article builds it with [fitted_case].

    Every logged phone case composed its case from square blocks — an outer
    block, an inner one cut from it, two more for the lip and a join — and
    every one came out a sharp brick: rounding the outside of a box round a
    square cavity thins the wall at the corner to nothing, so no plan rounded
    it, and the R0.5 finishing pass on 20261013_212729 read as sharp. With
    [fitted_case] the case is drawn round the article's own rounded outline,
    with the wall the same all the way round and its edges broken.

    Blocking, for a spec whose one article is CARRIED in a case, sleeve or
    cover the brief asks for, on a plan that builds it with neither
    [fitted_case] nor [enclosure] (a box with a lid). And, as a note, a
    [fitted_case] given a different corner radius than the spec's article.
    """
    req = requirements if isinstance(requirements, dict) else {}
    art = req.get("article") if isinstance(req.get("article"), dict) else {}
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    if not steps or not art or art.get("carried") is not True:
        return []
    if _number(art.get("count")) not in (None, 1.0):
        return []
    words = " ".join([str(brief or ""), str(req.get("part") or "")])
    if not _CARRIED_CASE.search(words):
        return []
    acts = {fusion_actions.step_action(st) for st in steps}
    what = str(art.get("what") or "article")
    if "fitted_case" not in acts:
        if acts & {"enclosure", "hinge"}:
            return []
        return [Finding(
            "D3",
            f"This is a case that wraps the {what}, and no step builds it with "
            f"[fitted_case]. Build the case as ONE [fitted_case] step, first, "
            f"given the {what}'s own length, width, thickness and corner "
            f"radius: it draws the cavity round the article's outline, the "
            f"outside one wall further out with concentric corners, the lip "
            f"over the open face, and rounds the outside edges. Leave out "
            f"your own blocks, cavity cuts, lip and finishing; keep the "
            f"openings as [face_pocket] steps after it.", blocking=True)]
    want = _coord(art.get("corner_r_mm"))
    if not want:
        return []
    out = []
    for case in fitted_cases(plan):
        got = float(case["slots"].get("article_corner_r_mm") or 0.0)
        if abs(got - want) > 0.5:
            out.append(Finding(
                "D3",
                f"The [fitted_case] is given article_corner_r_mm {got:g}, and "
                f"the {what}'s corners are R{want:g} (the spec's article): "
                f"the cavity's corners follow that radius, so give it "
                f"article_corner_r_mm={want:g}.", blocking=False))
    return out


#: EDGE_TREATMENT's floor for an outside corner: "never below R2".
CORNER_R_FLOOR_MM = 2.0
#: Below this shorter side a part is small enough that a smaller radius is
#: still a visible round, and the floor is only advised.
CORNER_R_FLOOR_PART_MM = 40.0
_CORNER_R_SAID = re.compile(r"\bcorner[_ ]r(?:adius)?(?:_mm)?\s*(?:[=:]|of|is)?\s*"
                            r"[\x22\x27`]?([A-Za-z_]\w*|\d+(?:\.\d+)?)", re.I)
_FILLET_R_SAID = re.compile(r"\bradius(?:_mm)?\s*(?:[=:]|of|is)?\s*[\x22\x27`]?"
                            r"([A-Za-z_]\w*|\d+(?:\.\d+)?)|\bR\s?(\d+(?:\.\d+)?)\b")
#: A fillet step that reaches the upright outside corners.
_CORNER_EDGES = re.compile(r"vertical|corner|\ball\b|every|outer|outside|"
                           r"perimeter", re.I)


def _corner_radius_findings(plan: dict | None) -> list[Finding]:
    """A rectangular part whose outside corners are rounded too little to see.

    20261013_212729's case was 152 x 76 mm with every corner square in its
    block (`corner_r_mm` 0) and a finishing pass of R0.5 on the vertical
    edges — the analysis passed it as "filleted", and on a part that size it
    reads as sharp. EDGE_TREATMENT's rule is R = 0.05-0.12 x the shorter side
    and never below R2, and nothing measured it: the finishing check asks
    only whether there IS a fillet. Read off the plan: the largest radius any
    block step draws into its corners (`corner_r_mm`) or any fillet step
    reaching the corners puts on them, for a part whose first body is an
    `[extrude_rectangle]` (a revolved part has no corners). Silent when no
    radius can be read, and when a case action rounds the part itself.
    Blocking under the R2 floor on a part at least
    `CORNER_R_FLOOR_PART_MM` across; a note when it is over the floor and
    under 0.05 x the shorter side.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    acts = [fusion_actions.step_action(st) for st in steps]
    makers = _body_making_actions()
    first = next((a for a in acts if a in makers), None)
    if first != "extrude_rectangle":
        return []
    intent = (plan or {}).get("design_intent")
    env = _envelope(intent) if isinstance(intent, dict) else None
    if not env:
        return []
    short = min(env["width"], env["depth"])
    params = _plan_params(plan or {})
    radii: list[float] = []
    for st, act in zip(steps, acts):
        if act == "extrude_rectangle" and not re.search(
                r"operation\s*[=:]?\s*[\x22\x27`]?cut", st, re.I):
            for m in _CORNER_R_SAID.finditer(st):
                v = _plan_value(m.group(1), params)
                if v is not None:
                    radii.append(v)
        elif act == "fillet_edges" and _CORNER_EDGES.search(st):
            for m in _FILLET_R_SAID.finditer(st):
                v = _plan_value(m.group(1) or m.group(2), params)
                if v is not None and v > 0:
                    radii.append(v)
    if not radii:
        return []
    r = max(radii)
    lo, hi = 0.05 * short, 0.12 * short
    advice = (f"EDGE_TREATMENT asks for R {max(lo, CORNER_R_FLOOR_MM):.1f}-"
              f"{max(hi, CORNER_R_FLOOR_MM):.1f} here (0.05-0.12 x the "
              f"{short:g} mm shorter side, never below "
              f"R{CORNER_R_FLOOR_MM:g}). Draw it into the block that makes "
              f"the outside as its corner_r_mm, and give a cavity cut inside "
              f"it the radius MINUS the wall, so the wall stays the same "
              f"thickness round the corner")
    if r < CORNER_R_FLOOR_MM and short >= CORNER_R_FLOOR_PART_MM:
        return [Finding(
            "D1",
            f"The outside corners are rounded at R{r:g} at most, on a part "
            f"{short:g} mm across: on a part this size that reads as sharp. "
            + advice + ".", blocking=True)]
    if r < lo:
        return [Finding(
            "D1",
            f"The outside corners are rounded at R{r:g} at most, small for a "
            f"part {short:g} mm across. " + advice + ".", blocking=False)]
    return []


def _board_hole_findings(plan: dict | None, requirements,
                         brief) -> list[Finding]:
    """A known board's standoffs, against the holes the board actually has.

    Four live Pi 5 cases guessed where the board's standoffs go — research
    could not read the mounting pattern — and one put them at the corners of
    the box, inside the lid's screw bosses (20261011_123828). For a board in
    `design_knowledge.BOARDS` the pattern is published, so the posts the plan
    gives are compared with it: under some flip or quarter turn of the
    board, and some shift (the board need not be centred), every post must
    sit within `BOARD_HOLE_SLACK_MM` of a hole. Blocking, with the positions
    for the board centred in the box.
    """
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    holds = str(fn.get("holds") or "") if isinstance(fn, dict) else ""
    req = requirements if isinstance(requirements, dict) else {}
    board = board_named(holds, req.get("part"), json.dumps(req.get("article") or ""),
                        brief)
    if board is None:
        return []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    posts = _post_points(steps, params)
    if len(posts) < 2:
        return []
    if _board_poses(board, posts):
        return []
    half_l, half_w = board.size_mm[0] / 2.0, board.size_mm[1] / 2.0
    holes = [(x - half_l, y - half_w) for x, y in board.holes_mm]
    box = next((st for st in steps if "[enclosure]" in st), "")
    cx, cy = (_plan_value(m.group(1), params) if (m := re.search(
        _BOX_CENTRE.format(axis=a), box, re.I)) else 0.0 for a in "xy")
    cx, cy = cx or 0.0, cy or 0.0
    want = ", ".join(f"({x + cx:g}, {y + cy:g})" for x, y in holes)
    xs = sorted({p[0] for p in posts})
    ys = sorted({p[1] for p in posts})
    spread = f"{xs[-1] - xs[0]:g} x {ys[-1] - ys[0]:g}"
    pattern = (f"{max(h[0] for h in board.holes_mm) - min(h[0] for h in board.holes_mm):g}"
               f" x {max(h[1] for h in board.holes_mm) - min(h[1] for h in board.holes_mm):g}")
    return [Finding(
        "D3",
        f"The board's posts stand at {', '.join(f'({x:g}, {y:g})' for x, y in posts[:6])} "
        f"— {spread} apart — and a {board.name} board's {board.screw} "
        f"holes are {pattern} apart, at {', '.join(f'({x:g}, {y:g})' for x, y in board.holes_mm)} "
        f"from its corner. A post that is not under a hole holds nothing. "
        f"With the board centred in the box they go at {want} (mirror them "
        f"if the board's X = 0 edge faces the other way), each with a pilot "
        f"for an {board.screw} screw.",
        blocking=True)]


#: The box face a plan names, as an axis and a sign.
_FACE_AXIS = {"front": "-y", "back": "+y", "left": "-x", "right": "+x"}
_BOX_SIDE = r"\b{name}(?:_mm)?\s*[=:]?\s*[\x22\x27`]?([\w.+\-*/()]+)"


def _edge_faces(edge: str, pose: tuple[bool, int, int]) -> str:
    """The box face a board edge looks out of, with the board laid in *pose*."""
    swap, sx, sy = pose
    sign = 1 if edge[0] == "+" else -1
    if edge[1] == "x":
        return (("+" if sign * sy > 0 else "-") + "y") if swap else \
               (("+" if sign * sx > 0 else "-") + "x")
    return (("+" if sign * sx > 0 else "-") + "x") if swap else \
           (("+" if sign * sy > 0 else "-") + "y")


def _port_edge_findings(plan: dict | None, requirements,
                        brief) -> list[Finding]:
    """A known board's port openings, against the edges its ports are on.

    20261011_211124 stood a Pi 5 on posts exactly under its 58 x 49 holes,
    and then cut its USB-A and Ethernet openings in the long -Y wall, and two
    more USB-A in the +Y wall: the board has them on its short X = 85 edge,
    which in that box faces +X. Every opening was a hole in a wall with no
    port behind it, and the ports themselves were walled in. Where the ports
    are is published (`Board.ports`), so it is checked:

    * when the posts fix how the board lies (`_board_poses`), each opening
      naming a connector the board has must be in the face that connector's
      edge looks out of, under one of the poses the posts allow;
    * when they do not, the board lies along the box's longer side, and an
      opening for a connector on the board's SHORT edge must be in one of
      the two short faces, and one on a long edge in a long face.

    Blocking. Openings naming no connector, or one the board lacks, and a
    box near square with no posts to go by, are left alone.
    """
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    holds = str(fn.get("holds") or "") if isinstance(fn, dict) else ""
    req = requirements if isinstance(requirements, dict) else {}
    board = board_named(holds, req.get("part"), json.dumps(req.get("article") or ""),
                        brief)
    if board is None or not board.ports:
        return []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    posts = _post_points(steps, params)
    box = next((st for st in steps if "[enclosure]" in st), "")
    sides = [_plan_value(m.group(1), params) if (m := re.search(
        _BOX_SIDE.format(name=name), box, re.I)) else None
        for name in ("length", "width")]
    bounds = None
    if None not in sides:
        cx, cy = (_plan_value(m.group(1), params) if (m := re.search(
            _BOX_CENTRE.format(axis=a), box, re.I)) else 0.0 for a in "xy")
        cx, cy = cx or 0.0, cy or 0.0
        bounds = (cx - sides[0] / 2, cx + sides[0] / 2,
                  cy - sides[1] / 2, cy + sides[1] / 2)
    fits = _board_fits(board, posts, bounds) if len(posts) >= 2 else []
    poses = sorted({fit[:3] for fit in fits})
    if not poses:
        if None in sides or abs(sides[0] - sides[1]) < 10:
            return []
        # The board along the box's longer side; either way round.
        swap = sides[1] > sides[0]
        poses = [(swap, sx, -sx if swap else sx) for sx in (1, -1)]
        how = "with the board along the box's longer side"
    else:
        how = "with the board on the posts this plan stands it on"

    def same(port: str, name: str) -> bool:
        return (port == name or port.endswith(name) or name.endswith(port)
                or port.startswith(name) or name.startswith(port))

    def port_for(name: str) -> tuple[str, str] | None:
        for port, edge, _along in board.ports:
            if same(port, name):
                return port, edge
        return None

    def centre_of(edge: str, along: float, fit) -> tuple[float, float]:
        """Where a port on *edge* at *along* stands in the box, under *fit*."""
        swap, sx, sy, tx, ty = fit
        half_l, half_w = board.size_mm[0] / 2.0, board.size_mm[1] / 2.0
        x, y = {"+x": (half_l, along - half_w), "-x": (-half_l, along - half_w),
                "+y": (along - half_l, half_w),
                "-y": (along - half_l, -half_w)}[edge]
        return ((y if swap else x) * sx + tx, (x if swap else y) * sy + ty)

    wrong: list[str] = []
    want: dict[str, str] = {}
    off: list[str] = []
    for n, st, whole in _opening_items(steps):
        if not _THROUGH.search(whole):
            continue
        face_hit = _OPENING_FACE.search(st)
        named = _connectors_named(st)
        if not face_hit or len(named) != 1:
            continue
        face = next(g for g in face_hit.groups() if g).lower()
        face = _FACE_AXIS.get(face, face)
        found = port_for(named[0])
        if found is None:
            continue
        port, edge = found
        allowed = sorted({_edge_faces(edge, pose) for pose in poses})
        if face in allowed:
            # The right wall; now the right place along it, where the posts
            # fix the board and the drawing gives the port.
            coords = _centre_parts(st)
            if not fits or not coords or len(coords) != 3:
                continue
            axis = 1 if face[1] == "x" else 0
            c = _plan_value(coords[axis], params)
            w = _opening_sizes(st, params)[0]
            spots = [centre_of(e, along, fit)[axis]
                     for p_, e, along in board.ports
                     if along is not None and same(p_, named[0])
                     for fit in fits if _edge_faces(e, fit[:3]) == face]
            if c is None or not w or not spots:
                continue
            con = CONNECTORS[named[0]]
            tol = max(PORT_ALONG_SLACK_MM, (w - con.min_mm[0]) / 2.0)
            near = min(spots, key=lambda v: abs(v - c))
            if abs(near - c) > tol:
                where = " or ".join(f"{v:g}" for v in sorted(set(round(v, 2)
                                                                for v in spots)))
                off.append(f"step {n} centres the {named[0]} opening at "
                           f"{'xy'[axis]} {c:g}, and the {port} "
                           f"{'stands' if len(set(spots)) == 1 else 'stand'} at "
                           f"{'xy'[axis]} {where}")
            continue
        side = (f"X = {board.size_mm[0]:g} short edge" if edge == "+x" else
                "X = 0 short edge" if edge == "-x" else
                "Y = 0 long edge" if edge == "-y" else
                f"Y = {board.size_mm[1]:g} long edge")
        wrong.append(f"step {n} cuts the {named[0]} opening in {face.upper()}")
        want[port] = (f"the {port} is on its {side}, which faces "
                      f"{' or '.join(a.upper() for a in allowed)}")
    findings: list[Finding] = []
    if wrong:
        findings.append(Finding(
            "D3",
            f"S{'; '.join(wrong)[1:]}. On a {board.name} board "
            f"{'; '.join(want.values())} — {how}. An opening with no port "
            f"behind it is a hole, and the port it was for is walled in. Cut "
            f"each in the face its edge looks out of, centred on where the "
            f"port sits along that edge ({board.edges}).",
            blocking=True))
    if off:
        findings.append(Finding(
            "D3",
            f"S{'; '.join(off)[1:]} — with the {board.name} on the posts this "
            f"plan stands it on, from its published drawing ({board.edges}). "
            f"An opening beside its port leaves the plug striking the wall: "
            f"centre each on its port.",
            blocking=True))
    return findings


#: How far an opening's centre may sit from its port's, along the wall, when
#: the opening is no wider than the plug needs.
PORT_ALONG_SLACK_MM = 1.5
#: How far an opening may stop short of the connector it is for, top or bottom.
PORT_HEIGHT_SLACK_MM = 1.0
_STANDOFF_HEIGHT = re.compile(r"stand[_-]?off.*(?:height|_h$|len)", re.I)


def _post_top(steps: list[str], params: dict, floor: float) -> float | None:
    """The height the board's posts stand to: where a board on them sits."""
    for st in steps:
        if "[enclosure]" in st or not _POST_WORDS.search(st) or _NOT_A_POST.search(st):
            continue
        for tup in _TUPLE.finditer(st):
            parts = [re.sub(r"^\s*[xyzXYZ]\s*=\s*", "", p)
                     for p in _top_level_split(tup.group(1))]
            if len(parts) != 3:
                continue
            z0 = _plan_value(parts[2], params)
            tall = next((v for w in ("length", "height") if (v := _plan_value(
                _size_expr(st, w) or "", params)) is not None), None)
            if z0 is not None and tall:
                return z0 + tall
    tall = next((v for k, v in params.items() if _STANDOFF_HEIGHT.search(k)), None)
    return floor + tall if tall else None


def _port_height_findings(plan: dict | None) -> list[Finding]:
    """A port opening, against the height its connector actually stands at.

    20261011_214700 stood a Pi on 3 mm posts on a 2 mm floor and centred
    every port opening at z = 1.6 — the board's thickness, read as a height
    — so each one ran down through the floor and stopped before the
    connector it was for began: a 16 mm USB stack standing from 6.6 to 22.6
    behind an opening from -6.9 to 10.1. On posts, the board sits at their
    top, and every connector stands its `above_board_mm` over the board
    (`CONNECTORS`). An edge connector's opening has to cover that, within
    `PORT_HEIGHT_SLACK_MM`. Blocking; the finding gives the centre.

    Only for a box `[enclosure]` builds (it stands on z = 0, its floor the
    wall), with posts whose height the plan states, and openings naming one
    connector with a centre and a height that resolve.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    box = next((st for st in steps if "[enclosure]" in st), None)
    if box is None:
        return []
    params = _plan_params(plan or {})
    hit = re.search(_BOX_SIDE.format(name="wall"), box, re.I)
    floor = (_plan_value(hit.group(1), params) if hit else None) or 2.0
    top = _post_top(steps, params, floor)
    if top is None or top <= floor:
        return []
    board = top + BOARD_THICKNESS_MM
    wrong = []
    for n, st, whole in _opening_items(steps):
        named = _connectors_named(st)
        if len(named) != 1 or not _OPENING_FACE.search(st):
            continue
        con = CONNECTORS[named[0]]
        coords = _centre_parts(st)
        if con.entry != "edge" or not coords or len(coords) != 3:
            continue
        z = _plan_value(coords[2], params)
        up = _opening_sizes(st, params)[1]
        if z is None or not up:
            continue
        lo, hi = z - up / 2.0, z + up / 2.0
        need_lo, need_hi = board, board + con.above_board_mm
        if lo <= need_lo + PORT_HEIGHT_SLACK_MM and hi >= need_hi - PORT_HEIGHT_SLACK_MM:
            continue
        wrong.append(f"step {n}'s {con.name} opening runs z {lo:g} to {hi:g}, "
                     f"and the {con.name} stands from {need_lo:g} to "
                     f"{need_hi:g}: centre it at z {(need_lo + need_hi) / 2:g}")
    if not wrong:
        return []
    return [Finding(
        "D3",
        f"The board stands on posts {top - floor:g} tall on a {floor:g} mm "
        f"floor, so it sits at z {top:g} to {board:g}, and each connector "
        f"stands its own height above that. S{'; '.join(wrong)[1:]}. "
        f"An opening that does not cover its connector leaves the plug "
        f"striking the wall.",
        blocking=True)]


def _fmt_size(size: tuple[float, float], round_: bool) -> str:
    return f"Ø{size[0]:g}" if round_ else f"{size[0]:g} x {size[1]:g}"


#: Space left between an opening and the boss behind its wall.
BOSS_CLEARANCE_MM = 0.5
_CLOSURE_WORD = re.compile(r"\bclosure\b", re.I)
_ENCLOSURE_SLOT = r"\b{name}(?:_mm)?\s*[=:]?\s*[\x22\x27`]?([\w.+\-*/()]+)"


def _enclosure_box(step: str, params: dict) -> dict | None:
    """The numbers an `[enclosure]` step builds, through `enclosure_layout`."""
    import fusion_actions
    act = fusion_actions.get("enclosure")
    slots = {sl.name: sl.default for sl in act.slots if not sl.required}
    keys = [sl.name[:-3] if sl.name.endswith("_mm") else sl.name for sl in act.slots]
    for sl in act.slots:
        key = sl.name[:-3] if sl.name.endswith("_mm") else sl.name
        # "lid_thickness_mm 1" names the lid; "base and lid: length 90" does
        # not, and read as the lid it made the lid 90 mm thick and the box
        # unbuildable, so every check on it went quiet (20261011_182839). A
        # value that is itself another slot's name is prose, not a value.
        hit = None
        for pattern in (_ENCLOSURE_SLOT.format(name=re.escape(key)),
                        _ENCLOSURE_SLOT.format(name=re.escape(key) + "_thickness")):
            for found in re.finditer(pattern, step, re.I):
                word = found.group(1).lower()
                if word.startswith("_"):
                    continue    # "lid_thickness_mm": a longer name, read below
                if sl.kind == "enum" and sl.choices and _enum_choice(
                        word, sl.choices) is None:
                    # "screw closure: base external footprint ..." is not a
                    # closure called "base". Taking it as one refused the
                    # whole box, and every check that measures the box went
                    # quiet on 20261012_231545's Pi 5 case. Keep looking.
                    continue
                if sl.kind in ("mm", "coord") and _plan_value(
                        found.group(1), params) is None:
                    # The same for a size: "lid with ..." and "lid thickness
                    # lid_thickness" are not a lid "with" mm thick. Taking the
                    # first such word read that case's 3 mm lid as the 2 mm
                    # default, and never reached the parameter named below.
                    continue
                if sl.kind in ("mm", "coord") and any(
                        word.startswith(k.lower()) for k in keys if k != key):
                    continue
                hit = found
                break
            if hit:
                break
        if not hit:
            # A PARAMETER NAMED AS THE SLOT IS ITS VALUE. A Pi 4 replan wrote
            # "length_mm, width_mm, height_mm, wall_mm, lid_thickness_mm" with
            # parameters of exactly those names; read as prose, the box was
            # nothing, and the board layout and every box check went quiet
            # (20261012_142145).
            if sl.kind in ("mm", "coord"):
                named = next((n for n in (sl.name, key + "_thickness_mm",
                                          key + "_thickness")
                              if n in params and re.search(
                                  rf"(?<![\w]){re.escape(n)}(?![\w])", step)), None)
                if named is not None:
                    slots[sl.name] = params[named]
            continue
        if sl.kind == "enum":
            # "closure=screws." ends its sentence; the full stop is not the value
            word = hit.group(1).strip("'\"`.,;)(")
            slots[sl.name] = (_enum_choice(word, sl.choices) or word
                              if sl.choices else word)
        elif sl.kind in ("mm", "coord"):
            val = _plan_value(hit.group(1), params)
            if val is not None:
                slots[sl.name] = val
    # "length×width×height", "base external dimensions 90×61×12 mm": the
    # three sizes as one triple, in that order, where no slot names them.
    if not all(k in slots for k in ("length_mm", "width_mm", "height_mm")):
        trip = re.search(r"([\w.]+)\s*(?:mm)?\s*[×xX\*]\s*([\w.]+)\s*(?:mm)?\s*"
                         r"[×xX\*]\s*([\w.]+)", step)
        vals = [_plan_value(g, params) for g in trip.groups()] if trip else []
        if len(vals) == 3 and all(v is not None and v > 0 for v in vals):
            for k, v in zip(("length_mm", "width_mm", "height_mm"), vals):
                slots.setdefault(k, v)
    if "closure" not in slots:
        said = closure_said(step)
        if said:
            slots["closure"] = said
    if not all(k in slots for k in ("length_mm", "width_mm", "height_mm",
                                    "closure")):
        return None
    if str(slots["closure"]).lower() not in ("plain", "lip", "screws"):
        return None
    slots["closure"] = str(slots["closure"]).lower()
    if slots.get("screw") not in fusion_actions.ENCLOSURE_SCREWS:
        slots["screw"] = "M3"
    if str(slots.get("screw_head") or "").lower() not in ("plain", "counterbore"):
        slots["screw_head"] = "plain"
    slots["screw_head"] = str(slots["screw_head"]).lower()
    # A lid too thin for the sunk head is ONE finding of its own
    # (`_enclosure_head_findings`), not a box that cannot be read: refused
    # here, every check that measures the box would go quiet on it.
    head = fusion_actions.enclosure_head_problem(slots)
    if head:
        slots["head_problem"] = head
    try:
        return dict(fusion_actions.enclosure_layout(
            dict(slots, screw_head="plain") if head else slots), slots=slots)
    except (fusion_actions.ActionError, KeyError, TypeError, ValueError):
        return None


_FITTED_SLOT = r"\b{name}\s*[=:]\s*[\x22\x27`]?([\w.+\-*/()]+)"


def fitted_case_of(step: str, params: dict) -> dict | None:
    """The numbers a `[fitted_case]` step builds, through `fitted_case_layout`.

    Each slot is read as `name=value` (or `name: value`), a value being a
    number, a parameter or arithmetic over them; a parameter named exactly as
    the slot is its value too. None when the step is not one, or does not
    state the article's three sizes.
    """
    import fusion_actions
    if fusion_actions.step_action(step) != "fitted_case":
        return None
    act = fusion_actions.get("fitted_case") or next(
        a for a in fusion_actions.ACTIONS if a.id == "fitted_case")
    slots = {sl.name: sl.default for sl in act.slots if not sl.required}
    for sl in act.slots:
        if sl.kind not in ("mm", "coord"):
            continue
        val = None
        for found in re.finditer(_FITTED_SLOT.format(name=re.escape(sl.name)),
                                 step, re.I):
            val = _plan_value(found.group(1).rstrip(".,;"), params)
            if val is not None:
                break
        if val is None and sl.name in params and re.search(
                rf"(?<![\w]){re.escape(sl.name)}(?![\w])", step):
            val = params[sl.name]
        if val is not None:
            slots[sl.name] = val
    if not all(slots.get(k) for k in ("article_length_mm", "article_width_mm",
                                      "article_thickness_mm")):
        return None
    try:
        return dict(fusion_actions.fitted_case_layout(slots), slots=slots)
    except (fusion_actions.ActionError, KeyError, TypeError, ValueError):
        return None


def fitted_cases(plan: dict | None) -> list[dict]:
    """Every `[fitted_case]` a plan builds that can be read, in step order."""
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    return [c for c in (fitted_case_of(st, params) for st in steps
                        if "[fitted_case]" in st) if c]


def box_size(plan: dict | None) -> dict | None:
    """The length, width and height a plan's `[enclosure]` step builds."""
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box = next((b for b in (_enclosure_box(st, params) for st in steps
                            if "[enclosure]" in st) if b), None)
    if box is None:
        return None
    return {"length": box["slots"]["length_mm"], "width": box["slots"]["width_mm"],
            "height": box["slots"]["height_mm"]}


_FACE_SIGN = {"right": "+X", "left": "-X", "front": "-Y", "back": "+Y",
              "top": "+Z", "bottom": "-Z"}


def spec_openings_from_layout(requirements: dict | None,
                              plan: dict | None) -> tuple[dict, str] | None:
    """The spec's openings made the ones the board layout placed, and a note.

    20261012_155437's Pi 5 case was laid out from the board's drawing and
    passed 83 of 83 checks against it as built. Its spec still listed every
    opening at z 3.6 and the 40-pin header on the +Y wall, where the drawing
    puts the pins UP, under a slot in the lid — and the inspector reads the
    spec. The harness owns these openings once it has laid them out, so the
    spec is told where they are: connector, face, place along the wall,
    height of its centre above the floor, and size.
    """
    spec = requirements or {}
    acts = [a for a in ((plan or {}).get("harness_actions") or [])
            if isinstance(a, dict) and a.get("action") == "face_pocket"]
    feats = spec.get("features")
    if not acts or not isinstance(feats, list):
        return None
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    laid = []
    for a in acts:
        args = a.get("args") or {}
        face = _FACE_SIGN.get(str(args.get("face")))
        i = a.get("plan_step")
        text = steps[i - 1] if isinstance(i, int) and 0 < i <= len(steps) else ""
        name = re.sub(r"^\s*\d+[.)]\s*\[face_pocket\]\s*", "", text)
        name = re.split(r"\s+(?:opening|slot)\b", name, maxsplit=1)[0].strip() or "port"
        if face is None:
            continue
        along = args.get("center_y_mm") if face in ("+X", "-X") else args.get("center_x_mm")
        feat = {"type": "opening", "for": name, "face": face,
                "along_mm": along, "width_mm": args.get("length_mm"),
                "height_mm": args.get("width_mm"), "source": "board drawing"}
        if face != "+Z":
            # Above the box's OUTSIDE bottom, which `[enclosure]` stands at
            # z 0 — the frame the spec states every opening in.
            feat["z_mm"] = round(float(args.get("center_z_mm", 0)), 2)
        laid.append(feat)
    if not laid:
        return None
    fixed = dict(spec, features=[f for f in feats if not (
        isinstance(f, dict) and str(f.get("type") or "").lower() == "opening")] + laid)
    note = (f"the case's {len(laid)} openings made the ones the harness laid out "
            f"from the board's drawing (the header, pins up, through the lid)"
            if any(f["face"] == "+Z" for f in laid) else
            f"the case's {len(laid)} openings made the ones the harness laid out "
            f"from the board's drawing")
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


def spec_from_box(requirements: dict | None, plan: dict | None,
                  brief: str | None = None) -> tuple[dict, str] | None:
    """The spec's size made the approved [enclosure] box's, and a note.

    20261012_135202's Pi 4 case passed 92 of 92 checks against the board's
    drawing; the inspector failed it for "built 101x69 mm, spec requires
    93x64". The harness had grown the box itself (`plan_repair` clears the
    screw bosses and lays the board out), the gate approved it, and the spec
    still held the size the requirements stage guessed first. The approved
    box is the size; the spec is told so. Never over a size the user gave.
    """
    spec = requirements or {}
    dims = spec.get("dimensions_mm")
    if not isinstance(dims, dict) or _BRIEF_MEASUREMENT.search(brief or ""):
        return None
    built = box_size(plan)
    if built is None:
        return None
    changed = {}
    for k, v in dims.items():
        axis = next((a for a in built if re.search(rf"^{a}$|{a}", str(k), re.I)),
                    None)
        if axis and _number(v) is not None and abs(_number(v) - built[axis]) > 0.5:
            changed[k] = (v, built[axis])
    if not changed:
        return None
    fixed = dict(spec, dimensions_mm={**dims, **{k: n for k, (_, n) in changed.items()}})
    note = ("the case's size made the approved box's by the harness: "
            + ", ".join(f"{k} {n:g} (was {o:g})" for k, (o, n) in changed.items())
            + " — the plan grew it to fit what it holds, and the gate approved it")
    fixed["assumptions"] = list(spec.get("assumptions") or []) + [note]
    return fixed, note


def _boss_clearance_findings(plan: dict) -> list[Finding]:
    """A wall opening cut where `[enclosure]` stands a screw boss behind it.

    20261011_041913 planned an RJ45 opening 16.5 wide centred 35 along the -Y
    wall of a 90 mm box closed with screws. The opening ran to 43.25. The
    M3 boss in that corner stands behind the wall from 37.8, so every cut
    went 2 mm through the wall and into the boss: "opened no passage", four
    times over, each one rolling its batch back. The action's own note says
    to keep mounted parts clear of the corners. Nothing checked it, and the
    numbers to check it with are `enclosure_layout`'s own.

    Blocking, with the span the face can take and where to move the opening.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box = next((b for b in (_enclosure_box(st, params) for st in steps
                            if "[enclosure]" in st) if b), None)
    if not box or box.get("closure") != "screws":
        return []
    sl = box["slots"]
    findings: list[Finding] = []
    for n, st, whole in _opening_items(steps):
        if not _THROUGH.search(whole):
            continue
        face = _OPENING_FACE.search(st)
        coords = _centre_parts(st)
        if not (face and coords):
            continue
        key = next(g for g in face.groups() if g).lower()
        along = 1 if key in ("+x", "-x", "left", "right") else 0
        width, _ = _opening_sizes(st, params)
        if len(coords) < 2 or not width:
            continue
        c = _plan_value(coords[along], params)
        if c is None:
            continue
        mid = sl["center_y_mm"] if along else sl["center_x_mm"]
        half = (sl["width_mm"] if along else sl["length_mm"]) / 2.0
        reach = half - box["inset"] - box["boss_dia"] / 2.0 - BOSS_CLEARANCE_MM
        lo, hi = c - width / 2.0, c + width / 2.0
        if lo >= mid - reach and hi <= mid + reach:
            continue
        axis = "y" if along else "x"
        if lo < mid - half or hi > mid + half:
            # OFF THE END OF THE WALL. 20261011_095845 centred a USB-C opening
            # at y 34.9 on a wall that ends at 30.5; the builder clamped it to
            # the corner and cut into the boss there. The gate passed it.
            findings.append(Finding(
                "D9",
                f"Step {n} cuts a {width:g} wide opening through the {key} "
                f"wall at {axis} {lo:g} to {hi:g}, and that wall runs only "
                f"from {axis} {mid - half:g} to {mid + half:g}: the opening "
                f"hangs off its end. If the position was measured from a "
                f"corner, the box is centred at {axis} {mid:g}. An opening "
                f"on this wall fits between {axis} {mid - reach:g} and "
                f"{mid + reach:g}, clear of the corner bosses.",
                blocking=True))
            continue
        edge = round(half - box["inset"] + box["boss_dia"] / 2.0, 2)
        inner = round(half - box["inset"] - box["boss_dia"] / 2.0, 2)
        if width > 2 * reach:
            fix = f"narrow it to {2 * reach:g} or less"
        else:
            room = reach - width / 2.0
            fix = f"centre it between {mid - room:g} and {mid + room:g}"
        findings.append(Finding(
            "D9",
            f"Step {n} cuts a {width:g} wide opening through the {key} wall "
            f"at {axis} {lo:g} to {hi:g}, and the box's {sl['screw']} screw "
            f"bosses (Ø{box['boss_dia']:g}, one in each inside corner) "
            f"stand behind that wall at {axis} {mid - edge:g} to "
            f"{mid - inner:g} and {mid + inner:g} to {mid + edge:g}: the cut "
            f"runs into a boss, carving away what a lid screw bites, and "
            f"where it meets the boss square on it opens no passage at all. "
            f"An opening on this wall fits between {axis} "
            f"{mid - reach:g} and {mid + reach:g}; {fix}.",
            blocking=True))
    return findings


#: The face each word names, the way `face_pocket` turns it into a direction.
_FACE_WORD_AXIS = {"front": "-y", "back": "+y", "left": "-x", "right": "+x",
                   "top": "+z", "bottom": "-z"}
_WORD_THEN_AXIS = re.compile(r"\b(front|back|left|right)\s+(?:face|wall|side)?\s*"
                             r"\(\s*([+-][XY])\s*\)", re.I)
_AXIS_THEN_WORD = re.compile(r"(?<![\w(,])([+-][XY])\s*(?:face|wall|side)?\s*"
                             r"\(\s*(front|back|left|right)\s*\)", re.I)
_AXIS_FACE = re.compile(r"(?<![\w(,])([+-][XY])\s+(?:face|wall|side)\b|\bface\s*[=:]?"
                        r"\s*[\x22\x27`]?([+-][XY])\b|\(\s*([+-][XY])\s*\)", re.I)
_WORD_FACE = re.compile(r"\b(front|back|left|right)\s+(?:face|wall|side)\b|\bface\s*"
                        r"[=:]?\s*[\x22\x27`]?(front|back|left|right)\b", re.I)
#: How far off its wall's outside plane an opening's centre may sit — the wall
#: itself, and a little: a centre on the inside face or mid-wall is fine.
FACE_PLANE_SLACK_MM = 1.5


def _face_position_findings(plan: dict | None) -> list[Finding]:
    """An opening named for one wall of a box and centred on another.

    20261011_055920 put a Pi 5's USB-C "on back face (-Y)" — back is +Y in
    `face_pocket`, so the builder cut the wrong wall — and its Ethernet "on
    right face (+X) ... center at (-15.0, 32.0, 14.0)": the right wall of a
    93 x 64 box is at x 46.5, and y 32 is the BACK wall. `face_pocket` cuts
    the face it is told at the point it is given; with the two disagreeing it
    opens nothing ("no material under (46.50, 32.00, 14.00)") and the builder
    spent the run on it. 13 of the 42 logged steps that wrote both a face word
    and an axis contradicted themselves.

    Blocking, for an `[enclosure]` plan's side-wall openings: a face word and
    an axis that disagree; and a centre whose coordinate across the named
    wall is not on that wall, naming the wall it IS on when it is on one.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box_step = next((st for st in steps if "[enclosure]" in st), None)
    if box_step is None:
        return []
    with_closure = box_step if _CLOSURE_WORD.search(box_step) else box_step + ", closure=plain"
    box = _enclosure_box(with_closure, params)
    if not box:
        return []
    sl = box["slots"]
    planes = {"-x": sl["center_x_mm"] - sl["length_mm"] / 2.0,
              "+x": sl["center_x_mm"] + sl["length_mm"] / 2.0,
              "-y": sl["center_y_mm"] - sl["width_mm"] / 2.0,
              "+y": sl["center_y_mm"] + sl["width_mm"] / 2.0}
    slack = float(sl["wall_mm"]) + FACE_PLANE_SLACK_MM
    findings: list[Finding] = []
    for n, st, _whole in _opening_items(steps):
        clash = _WORD_THEN_AXIS.search(st) or _AXIS_THEN_WORD.search(st)
        if clash:
            a, b = clash.groups()
            word, axis = (a, b) if a.lower() in _FACE_WORD_AXIS else (b, a)
            if _FACE_WORD_AXIS[word.lower()] != axis.lower():
                right_word = next(w for w, ax in _FACE_WORD_AXIS.items()
                                  if ax == axis.lower())
                findings.append(Finding(
                    "D9",
                    f"Step {n} calls one wall two things: \"{clash.group(0)}\". "
                    f"In this system {word.lower()} is "
                    f"{_FACE_WORD_AXIS[word.lower()].upper()} — front -Y, back "
                    f"+Y, left -X, right +X — so the builder cuts the other "
                    f"wall. If {axis.upper()} is meant, write \"{right_word} "
                    f"({axis.upper()})\".",
                    blocking=True))
                continue
        hit = _AXIS_FACE.search(st)
        axis = next((g for g in hit.groups() if g), "").lower() if hit else ""
        if not axis:
            word = _WORD_FACE.search(st)
            axis = _FACE_WORD_AXIS[next(g for g in word.groups() if g).lower()] if word else ""
        coords = _centre_parts(st)
        if axis not in planes or not coords or len(coords) != 3:
            continue
        across = 0 if axis[1] == "x" else 1
        value = _plan_value(coords[across], params)
        if value is None or abs(value - planes[axis]) <= slack:
            continue
        on = next((k for k, v in planes.items()
                   if k[1] == axis[1] and abs(value - v) <= slack), None)
        if on is None:
            other = 1 - across
            other_value = _plan_value(coords[other], params)
            on = next((k for k, v in planes.items() if k[1] != axis[1]
                       and other_value is not None
                       and abs(other_value - v) <= slack), None)
        name = "xy"[across]
        where = (f" — that point is on the {on.upper()} wall" if on else "")
        findings.append(Finding(
            "D9",
            f"Step {n} cuts through the {axis.upper()} wall, which stands at "
            f"{name} = {planes[axis]:g}, and centres the opening at "
            f"{name} = {value:g}{where}. face_pocket cuts the face it is told "
            f"at the point it is given, so with the two disagreeing it opens "
            f"nothing or opens the wrong wall. Name the wall the connector "
            f"faces and put the centre on it ({name} = {planes[axis]:g}).",
            blocking=True))
    return findings


_START_TUPLE = re.compile(r"\b(?:start(?:ing)?\s*(?:at|point)?|at)\s*[=:]?\s*"
                          r"\(((?:[^()]|\([^()]*\))*)\)", re.I)


def _standoff_boss_findings(plan: dict) -> list[Finding]:
    """A standoff for the board put where the lid's screw boss already stands.

    20261011_123828 planned four standoffs at (+-40, +-25.5) in a 90 x 61 box
    closed with M3 screws. `enclosure_layout` stands the lid's bosses at
    (+-41.06, +-26.56), Ø6.6, so each standoff was swallowed by a boss: the
    finished case had four corner columns and nothing at the board's own
    holes. A board's mounting pattern is a fact about the board; the corners
    of the box are where its lid screws go.

    Blocking, for a vertical `[rod]` step that starts inside a screws box and
    whose axis comes within the two radii of a boss.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box = next((b for b in (_enclosure_box(st, params) for st in steps
                            if "[enclosure]" in st) if b), None)
    if not box or box.get("closure") != "screws":
        return []
    findings: list[Finding] = []
    for n, st in enumerate(steps, 1):
        if "[rod]" not in st or not re.search(r"\b(?:axis\s*=?\s*z|along\s+z)\b", st, re.I):
            continue
        start = _START_TUPLE.search(st)
        if not start:
            continue
        coords = [re.sub(r"^\s*[xyzXYZ]\s*=\s*", "", c)
                  for c in _top_level_split(start.group(1))]
        if len(coords) < 2:
            continue
        x, y = (_plan_value(c, params) for c in coords[:2])
        dia = _plan_value(_size_expr(st, r"(?:diameter|dia)") or "", params) or 0.0
        if x is None or y is None:
            continue
        for bx, by in box["bosses"]:
            gap = math.hypot(x - bx, y - by)
            if gap < (box["boss_dia"] + dia) / 2.0:
                findings.append(Finding(
                    "D3",
                    f"Step {n} stands a post at ({x:g}, {y:g}), inside the "
                    f"lid's {box['slots']['screw']} screw boss at ({bx:g}, "
                    f"{by:g}) (Ø{box['boss_dia']:g}): it merges into the boss "
                    f"and holds nothing. A board's standoffs go under ITS OWN "
                    f"mounting holes — a fact about the board to look up — "
                    f"and the box's corners are where the lid screws go.",
                    blocking=True))
                break
    return findings


#: Space to leave between the device and a boss, and the share of the base's
#: height above which an opening that reaches the rim is a notch, not a port.
DEVICE_BOSS_CLEARANCE_MM = 0.5
RIM_NOTCH_SHARE = 0.5


def device_boss_clash(plan: dict | None) -> dict | None:
    """A screwed `[enclosure]`'s corner bosses against the device it holds.

    The device (`design_intent.function.article_mm`, its two largest sizes
    laid along the box) is centred in the box and tested against each boss
    circle widened by `DEVICE_BOSS_CLEARANCE_MM`. Returns the box's slots,
    the device's footprint, the bosses it runs into, and the length and the
    width that each, on its own, would clear them; None when there is no
    screwed box or no sized device. `_device_fit_findings` reports it and
    `plan_repair` mends it, from the same arithmetic.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box_step = next((st for st in steps if "[enclosure]" in st), None)
    box = _enclosure_box(box_step, params) if box_step is not None else None
    if not box or box.get("closure") != "screws":
        return None
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    article = _three_dims(fn.get("article_mm")) if isinstance(fn, dict) else None
    if article is None:
        return None
    sl = box["slots"]
    foot = sorted(article, reverse=True)[:2]
    along_x = sl["length_mm"] >= sl["width_mm"]
    half_a = (foot[0] if along_x else foot[1]) / 2.0
    half_b = (foot[1] if along_x else foot[0]) / 2.0
    r = box["boss_dia"] / 2.0 + DEVICE_BOSS_CLEARANCE_MM
    hit = []
    for bx, by in box["bosses"]:
        dx = max(abs(bx - sl["center_x_mm"]) - half_a, 0.0)
        dy = max(abs(by - sl["center_y_mm"]) - half_b, 0.0)
        if math.hypot(dx, dy) < r:
            hit.append((bx, by))
    need_l = 2 * (half_a + r + box["inset"]) if along_x else 2 * (half_b + r + box["inset"])
    need_w = 2 * (half_b + r + box["inset"]) if along_x else 2 * (half_a + r + box["inset"])
    return {"slots": sl, "foot": foot, "hit": hit,
            "need_length": need_l, "need_width": need_w}


def _device_fit_findings(plan: dict) -> list[Finding]:
    """The device a screwed box holds, against the bosses it closes with; and
    openings that cut the rim away.

    20261011_182839 built an 85 x 56 Pi into a 90 x 61 box closed with M3
    screws. `enclosure_layout` stands a Ø6.6 boss in each inside corner,
    centred 3.94 in from the walls, so each boss sat on a corner of the
    board: the board could not go in, and its standoffs were swallowed by the
    bosses. The same plan cut two 45 x 25 mm port windows in a 26 mm base,
    from the floor up through the rim, leaving the walls as two prongs and
    the lid nothing to sit on along them.

    Both blocking. The first is the device (`design_intent.function.
    article_mm`, laid along the box) centred in the box against each boss
    circle; the finding gives the box that clears them. The second is a
    side-wall opening taller than `RIM_NOTCH_SHARE` of the base that runs up
    to its rim, so a small cable notch at the rim is left alone.
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    params = _plan_params(plan or {})
    box_step = next((st for st in steps if "[enclosure]" in st), None)
    if box_step is None:
        return []
    box = _enclosure_box(box_step, params)
    if not box:
        return []
    sl = box["slots"]
    findings: list[Finding] = []
    intent = (plan or {}).get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    clash = device_boss_clash(plan)
    if clash is not None:
        foot, hit, need_l, need_w = (clash["foot"], clash["hit"],
                                     clash["need_length"], clash["need_width"])
        if hit:
            findings.append(Finding(
                "D3",
                f"The {fn.get('holds') or 'device'} ({foot[0]:g} x {foot[1]:g}) does "
                f"not fit between the lid's {sl['screw']} screw bosses: centred "
                f"in this {sl['length_mm']:g} x {sl['width_mm']:g} box, its corners "
                f"run into the Ø{box['boss_dia']:g} bosses at "
                f"{', '.join(f'({x:g}, {y:g})' for x, y in hit[:4])}. Make the box "
                f"at least {math.ceil(need_l):g} long, or at least "
                f"{math.ceil(need_w):g} wide — then the corners and the board's "
                f"own holes sit clear of the bosses.",
                blocking=True))
    base_h, floor = box["base_h"], float(sl["wall_mm"])
    for n, st, whole in _opening_items(steps):
        if not _THROUGH.search(whole) or not _OPENING_FACE.search(st):
            continue
        coords = _centre_parts(st)
        _w, h = _opening_sizes(st, params)
        z = _plan_value(coords[2], params) if coords and len(coords) == 3 else None
        if h is None or z is None:
            continue
        top = z + h / 2.0
        if top >= base_h - 0.5 and h > RIM_NOTCH_SHARE * (base_h - floor):
            findings.append(Finding(
                "D3",
                f"Step {n} cuts a {h:g} mm tall opening up to z {top:g}, through "
                f"the rim of a {base_h:g} mm base: it leaves the wall as two "
                f"prongs and the lid nothing to sit on there. Size it to the "
                f"connectors behind it and keep it at least a wall below the "
                f"rim (top under z {base_h - floor:g}).",
                blocking=True))
    return findings


def _spec_position_findings(plan, requirements) -> list[Finding]:
    """The spec's openings stated off the part, copied into the plan.

    `spec_findings` sends a spec like that back to requirementsAgent once; when
    that does not fix it the planner is handed the same numbers as the thing to
    build, and 20261013's did exactly that: the spec's `z_mm: 74` for the
    screen on a 12 mm case became the plan's `screen_opening_z = 74`, a Y
    offset, and the opening ran 72 mm past its face. The plan is what is built,
    so the plan is told to place those openings itself — from the part's centre
    — rather than carry the spec's numbers over.
    """
    problems = spec_opening_problems(requirements)
    if not problems:
        return []
    # BLOCKING ONLY WHEN THE PLAN COPIES THEM. The planner cannot change the
    # spec, so a finding read off the spec alone failed every plan the gate
    # was shown: 20261013_200602's spec kept one opening at z_mm 129.7 after
    # its re-ask, and no plan could pass whatever it did with it. What the
    # planner CAN do is not build the impossible number — so the finding
    # blocks a plan that states one, and is a note on a plan that does not.
    spec = requirements if isinstance(requirements, dict) else {}
    bad: set[float] = set()
    for f in spec.get("features") or []:
        if isinstance(f, dict) and spec_opening_problems(dict(spec, features=[f])):
            bad |= {abs(v) for v in (_coord(f.get(k)) for k in
                                     ("along_mm", "z_mm", "across_mm"))
                    if v is not None and abs(v) > 0.5}
    _words, used = _plan_vocabulary(plan or {})
    copied = sorted(v for v in bad if any(abs(abs(u) - v) < 1e-6 for u in used))
    return [Finding(
        "D9",
        "The spec places openings where they cannot be on the part: "
        + "; ".join(problems[:4]) + ". Do not copy those numbers into this "
        "plan" + (f" (this one states {', '.join(f'{v:g}' for v in copied)})"
                  if copied else "")
        + ". Work each position out on the part itself — an offset from its "
        "centre along the wall (or across the face) and a height above its "
        "floor — and state the result in the parameters and the step that "
        "cuts it.", blocking=bool(copied))]


def _spec_frame_findings(plan, requirements) -> list[Finding]:
    """A plan that builds the spec's part turned onto other axes.

    Every opening a spec places is placed in ITS axes — X along the part's
    length, Y across it, Z up through it — and the harness cuts each one in
    those axes (`plan_repair._spec_opening_layout`). 20261013_185334's spec
    was 150.64 x 74.63 x 10.81 and its plan's envelope 74.63 x 10.81 x
    150.64: the same box, stood on its end, so every wall the spec named was
    a different wall of the plan's part. Blocking, and only when the plan's
    three sizes are the spec's three in another order, on a spec that places
    at least one opening — the one case where which axis is which decides
    whether the part works.
    """
    spec = requirements if isinstance(requirements, dict) else {}
    if not any(spec_opening_place(f) for f in spec.get("features") or []):
        return []
    want = _spec_extents(spec)
    intent = (plan or {}).get("design_intent")
    env = _envelope(intent) if isinstance(intent, dict) else None
    if None in want or env is None:
        return []
    have = (env["width"], env["depth"], env["height"])
    close = lambda a, b: abs(a - b) <= max(1.0, 0.03 * max(a, b))  # noqa: E731
    if all(close(a, b) for a, b in zip(have, want)):
        return []
    if not all(close(a, b) for a, b in zip(sorted(have), sorted(want))):
        return []
    return [Finding(
        "D9",
        f"The plan builds the spec's part on other axes: the spec's part is "
        f"{want[0]:g} along X, {want[1]:g} along Y and {want[2]:g} along Z, and "
        f"the envelope is width (X) {have[0]:g}, depth (Y) {have[1]:g}, height "
        f"(Z) {have[2]:g}. Every opening the spec lists is placed in the spec's "
        f"axes and is cut in them, so on this part each lands on the wrong "
        f"wall. Build it as the spec states: X {want[0]:g}, Y {want[1]:g}, Z "
        f"{want[2]:g}, and declare that envelope.", blocking=True)]


def _spec_conflict_findings(plan, requirements) -> list[Finding]:
    """A plan parameter contradicting the SPEC dimension of the same name.

    Every other check in this file measures the plan against the design
    KNOWLEDGE. None of them ever compared it against the spec, so a dimension
    `requirementsAgent` pinned could be silently replaced and no stage would
    notice — `_envelope_findings` reads the spec only to decide whether to
    soften a family-range finding, never to compare a number against it.

    ADVISORY, and unlike almost everything else here it is a gap rather than a
    regression: **no logged run has ever contained one.** Driving this function
    over all 19 (spec, plan) pairs in `self_correction_logs/` returns nothing.
    It is written because `_brief_block` tells every stage the spec decides WHAT
    to build and nothing enforced that, not because a plan was caught breaking
    it — so it reports and does not block. The blocking tier is for defects with
    a run behind them; a blocking finding with no observed case is a replan
    spent on a hypothesis.

    (An earlier draft of this claimed the L-bracket runs as its evidence. They
    do not show it: `20260729_122847`'s spec pinned `leg_length: 60` and its
    plan used 60, while `20260729_124821`'s spec pinned `length: 40` and its
    plan used 40. Those are two runs, and the contradiction was in reading them
    together. The real L-bracket defect was downstream and is not this shape:
    the plan's step 1 said "fold a 40x40 mm rectangle at a 90-degree angle",
    which is not a Fusion operation, and the builder answered it with a diagonal
    chord and extruded an arbitrary profile into a 20x20x2 triangle.)

    Matched on the EXACT name once case and separators are stripped, and on
    nothing else. The obvious loosening was tried and rejected: spec and plan
    names really do differ in the logs (`body_diameter` vs `body_dia`,
    `wall_thickness` vs `wall`), so token-subset matching is the natural repair
    — but it also matches a spec's `diameter` against a plan's `hole_diameter`,
    which would report the Ø67.5 vase of `20260726_230418` as contradicting its
    own Ø4 holes. That is a fault reported in a correct plan, the one failure
    this file must not have. Same reasoning as `_intent_findings`: catch the
    observed shape exactly, stay silent everywhere else.
    """
    findings: list[Finding] = []
    pinned = _spec_dims(requirements)
    if not pinned:
        return findings
    for name, value in _parameters(plan):
        want = pinned.get(_dim_name(name))
        if want is None or abs(want - value) <= SPEC_SLACK_MM:
            continue
        findings.append(Finding(
            "D9",
            f"Parameter '{name}' is {value:g} mm, but the requirements spec "
            f"pins the same dimension at {want:g} mm. The spec decides WHAT to "
            f"build — every stage is told so — and nothing else in this plan "
            f"mentions the difference, so the part would be built to a number "
            f"no stage agreed. Use {want:g}, or state in the plan why the spec "
            f"is wrong.",
            blocking=False))
    return findings


#: Words a requirement uses to STATE itself rather than to name what it asks
#: for — modals, and the bookkeeping vocabulary of a spec entry.
#:
#: A SEPARATE LIST, not additions to `_SIGNATURE_STOP`. That one is measured —
#: 148 field/plan pairs across the whole record, 0 fired — and CLAUDE.md's rule
#: for it is that every word struck off is a chance to go quiet on a plan that
#: dropped something. Adding to it here would re-tune a check nobody asked to
#: re-tune, so the signature screen is left exactly as it was.
_REQUIREMENT_STOP = _SIGNATURE_STOP | frozenset("""
must shall should will would can could may might need needs needed
require requires required requirement requirements ensure ensures
has have had having include includes included containing contains
support supports supported user users spec specification specified stated
type types kind position positions located location value values per
""".split())


#: A step's own ordinal — "1. ", "2) " — which is bookkeeping and not a
#: dimension of anything.
#:
#: Load-bearing rather than tidy. `_dropped_requirement_findings` goes silent
#: whenever a requirement's number appears anywhere in the plan, and a plan of
#: nine steps states 1 through 9 before it has said anything at all. A spec
#: entry carrying a count ("2 drainage holes") therefore matched EVERY plan
#: with a second step, which is every plan — the check was silent on the first
#: defect it was pointed at, and only because of its own line numbering.
_STEP_ORDINAL = re.compile(r"^\s*\d+\s*[.):]\s*")


#: Spec keys whose value counts something rather than measuring it.
_COUNT_KEYS = frozenset(
    "count quantity qty number num n how_many howmany instances".split())


def _requirement_signals(entry) -> tuple[set[str], set[float]]:
    """One spec entry, as the words it names and the numbers it commits to.

    A spec entry is a string or an object — `requirementsAgent`'s own worked
    example emits ``{"type": "hole", "diameter_mm": 4, "positions_mm": [[15,
    0], [-15, 0]]}`` — so both shapes are read, and nested lists with them.

    WORDS COME FROM THE STRING VALUES ONLY; numbers come from everywhere.
    `diameter_mm` and `positions_mm` are this system's own schema rather than
    anything a plan would ever write, so matching a plan against a key name is
    matching it against `agents/requirementsAgent.py` — the plan would have to
    have adopted the spec's field names to score, which is not what is being
    asked. `type` and `position` are in the stoplist above for the same reason,
    since a string entry can spell them out.
    """
    strings: list[str] = []
    numbers: set[float] = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                # A COUNT IS NOT A DIMENSION. "2 drainage holes" states a 2,
                # and so does every plan of two or more steps once the rim is
                # filleted R2 — so a quantity read as a size makes the number
                # signal match on nothing at all and the whole entry go quiet.
                # The first defect this check was pointed at escaped exactly
                # that way.
                if str(key).strip().lower() in _COUNT_KEYS:
                    continue
                walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value)
        elif isinstance(node, bool):
            pass
        elif isinstance(node, str):
            strings.append(node)
            numbers.update(_numbers(node))
        elif isinstance(node, (int, float)):
            numbers.add(float(node))

    walk(entry)
    words = set()
    for text in strings:
        words |= {w for w in _content_words(text)
                  if w not in _REQUIREMENT_STOP}
    return words, numbers


def _plan_vocabulary(plan) -> tuple[set[str], set[float]]:
    """Everything the plan actually COMMITS TO BUILDING — steps and parameters.

    The four prose fields of `design_intent` are deliberately excluded, and
    that exclusion is the whole check. A promise written in the intent that no
    step builds is the failure this file records three times over: three vessel
    plans said "the taper runs unbroken from rim to foot" and every one built a
    straight cylinder, because the sentence was in the intent and the number
    was in nobody's step. `_signature_findings` reads the steps for the same
    reason, and this is that rule applied to what the USER asked for rather
    than to what the planner offered.

    Parameters count alongside the steps because a parameter is a commitment in
    its own right: a plan that declares `handle_span` has decided there is a
    handle, whatever its prose says, and the steps that consume it are written
    against that name.
    """
    parts = [_STEP_ORDINAL.sub("", line)
             for line in _steps_text(plan).splitlines()]
    raw = (plan or {}).get("parameters")
    if isinstance(raw, list):
        for param in raw:
            if isinstance(param, dict):
                parts.append(str(param.get("name") or ""))
                parts.append(str(param.get("description") or ""))
    joined = " ".join(parts)
    numbers = _numbers(joined)
    for _name, value in _parameters(plan):
        numbers.add(value)
    return _content_words(joined), numbers


def _requirement_list(requirements, key) -> list:
    """The spec's *key* as a list, whatever shape it arrived in."""
    if not isinstance(requirements, dict):
        return []
    raw = requirements.get(key)
    if isinstance(raw, (list, tuple)):
        return list(raw)
    if isinstance(raw, dict):
        return [{k: v} for k, v in raw.items()]
    if isinstance(raw, str) and raw.strip():
        return [raw]
    return []


def _dropped_requirement_findings(plan, requirements) -> list[Finding]:
    """A feature the SPEC asked for that the plan never builds.

    `design_checks.py` reads exactly two fields of the requirements spec:
    `part`, to resolve the family, and `dimensions_mm`, in
    `_spec_conflict_findings`. `features` and `constraints` — the two fields
    that carry what the user actually asked for beyond its size — were read by
    NOTHING. So `requirementsAgent` would resolve "a mug with a drainage hole
    in the base" into a structured entry, the planner could drop the hole, and
    every measured check in this file would pass the result: it is hollow, it
    stands, it is in proportion, its handle joins, its edges are broken. The
    only thing between that and a delivered part was `designReviewAgent`, which
    CLAUDE.md records as having approved 12 of 12 logged plans.

    `_brief_block` already tells every stage that the spec is authoritative for
    WHAT to build. This is the first thing that checks it.

    ONLY AN ENTRY THAT NAMES SOMETHING AND SIZES IT IS JUDGED, and that bar is
    where the safety comes from rather than being a convenience. A constraint
    like "symmetric about the long axis" carries no number, and a plan can obey
    it perfectly without ever writing the word — reporting that is a fault
    found in correct work, which is the failure this file guards hardest
    against. It is also exactly what the spec's own contract asks for: "each
    hole, slot, pocket, boss, fillet, chamfer, wall — WITH ITS SIZE AND
    POSITION in mm". An entry that states neither is a spec problem, not a plan
    problem, and this is not the check for it.

    TWO INDEPENDENT SIGNALS, AND BOTH HAVE TO BE ABSENT — the rule
    `_signature_findings` already uses, for its reason. Either alone fires on
    ordinary coincidence in the other direction: every plan states sizes, so
    a shared 4 or 30 means nothing on its own, and a plan that says "hole"
    about a different hole is not building this one. A plan that mentions
    neither the words nor the numbers of a requirement has dropped it.

    `constraints` WAS TRIED AND IS NOT READ, and the reason is a false positive
    this method cannot avoid rather than a gap left for later. A constraint is
    a freeform sentence and most of the useful ones are COMPARATIVE: the very
    first spec this was driven against said "must hold at least 350 ml", and
    `EXAMPLE_PLAN` — the artifact this file holds up as correct, and whose step
    2 states 368 ml — was reported for dropping it, because 368 is not 350 and
    the plan never writes the word "hold". The same shape breaks the
    non-comparative ones: a constraint naming a 20 mm shaft is satisfied by a
    Ø20.4 bore, since `ASSEMBLY_FIT` puts 0.2 of clearance per side on it, so
    the number that satisfies the constraint is deliberately NOT the number the
    constraint states. Number equality cannot decide either case, and a check
    that reports a fault in correct work is the failure this file guards
    hardest against. `features` has none of that: `requirementsAgent`'s own
    contract makes each entry a THING with a size, which is exactly what this
    can match. Write the constraints half when something can read an
    inequality, not before.

    ADVISORY, and the tier is set by what is measured rather than by what is
    certain. The RULE is instruction-following, not judgement — the spec is
    stated to be authoritative, and the planner is now told outright that every
    listed feature must appear in its steps — which is the same argument that
    lets `_signature_findings` block a field with no runs behind it. What is
    missing is the other half of that argument: that check was driven over 148
    field/plan pairs from the real record and fired on none, and no equivalent
    measurement could be made here, because `self_correction_logs/` is
    gitignored and absent from this checkout. So the DETECTOR's false-positive
    rate is unknown, and a blocking finding on an unmeasured detector is the
    replan-spent-on-a-hypothesis this file refuses everywhere else. Replay it
    over a real record and promote it if it comes back silent.
    """
    findings: list[Finding] = []
    plan_words, plan_numbers = _plan_vocabulary(plan)

    for entry in _requirement_list(requirements, "features"):
        words, numbers = _requirement_signals(entry)
        # Judged only when it both names something and sizes it. See above.
        if not words or not numbers:
            continue
        if _shares_a_word(words, plan_words) or (numbers & plan_numbers):
            continue
        quoted = json.dumps(entry, default=str)
        if len(quoted) > 160:
            quoted = quoted[:157] + "..."
        findings.append(Finding(
            "D2",
            f"The requirements spec lists this feature and no step or "
            f"parameter in this plan mentions it: {quoted}. Nothing in the "
            f"plan shares a word with it ({', '.join(sorted(words))}) and "
            f"nothing in the plan states any of its numbers "
            f"({', '.join(f'{n:g}' for n in sorted(numbers))}), so the part as "
            f"planned does not have it. The spec decides WHAT to build — every "
            f"stage is told so. Add the step that builds it, or state in the "
            f"plan why it is not buildable and what replaces it.",
            blocking=False))
    return findings


def _negated(word: str, text: str) -> bool:
    """Did the brief or the spec ask for this feature to be ABSENT?

    "A handleless mug" and "a mug, no handle" are both perfectly good briefs,
    and reporting either as a mug missing its handle is a fault found in
    correct work. Three forms, because those are the three a person writes:
    the suffix, the bare negative, and the preposition.
    """
    escaped = re.escape(word)
    return bool(re.search(
        rf"\b{escaped}s?[- ]?(?:less|free)\b"
        rf"|\b(?:no|without|not?)\s+(?:a\s+|an\s+|any\s+)?(?:\w+\s+){{0,2}}"
        rf"{escaped}s?\b",
        text, re.I))


#: A comparative constraint, as the spec actually writes them: a direction, a
#: number, a unit. `at least 350 ml`, `no more than 200 mm tall`, `under 90 mm`.
#: The direction words are listed rather than inferred because "over" and
#: "under" are also prepositions of place — "a hook that sits under a shelf"
#: is not a bound on anything — so each one only counts immediately before a
#: number.
_MIN_WORDS = ("at least", "no less than", "not less than", "minimum of",
              "minimum", "min", "greater than", "more than", "over",
              "at minimum")
_MAX_WORDS = ("at most", "no more than", "not more than", "no greater than",
              "maximum of", "maximum", "max", "less than", "under",
              "within", "at maximum")

#: Unit -> multiplier into millilitres. LENGTH UNITS ARE DELIBERATELY ABSENT;
#: see `_constraint_findings` for why the length half of this cannot be made
#: safe. A capacity has no such ambiguity: `ml` and `litre` describe the
#: volume a vessel holds and nothing else, and there is no process parameter,
#: no clearance and no feature that is measured in them.
_CONSTRAINT_UNITS = {
    "ml": 1.0, "millilitre": 1.0, "millilitres": 1.0,
    "milliliter": 1.0, "milliliters": 1.0, "cc": 1.0, "cm3": 1.0,
    "l": 1000.0, "litre": 1000.0, "litres": 1000.0,
    "liter": 1000.0, "liters": 1000.0,
}

#: A word that makes the number about something OTHER than the whole part.
#: Cheap insurance on a unit that is already unambiguous — a recess or a bore
#: quoted in ml is not the vessel's capacity.
_NOT_THE_PART = (
    "recess", "bore", "hole", "socket", "insert", "lid", "spout", "channel",
    "groove", "pocket", "slot", "void", "reservoir",
)

_COMPARATIVE = re.compile(
    r"\b(?P<dir>" + "|".join(sorted(
        (re.escape(w) for w in _MIN_WORDS + _MAX_WORDS), key=len, reverse=True))
    + r")\s+(?:about\s+|roughly\s+|approximately\s+)?"
      r"(?P<value>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
      r"(?P<unit>[A-Za-z]+3?)\b",
    re.I)


#: How far past a stated bound a plan has to be before this speaks. A plan
#: states its own figures to the nearest millimetre, and `_capacity_ml` is an
#: upper bound on any interior that tapers, so a near miss is the arithmetic's
#: own slack rather than a design that misses the constraint.
CONSTRAINT_SLACK = 0.02


def _constraint_bounds(requirements) -> list[tuple]:
    """Every comparative CAPACITY bound the spec's `constraints` states.

    Returned as (direction, millilitres, the sentence it came from). A
    constraint carrying no inequality yields nothing, and so does one whose
    unit is not a volume — which between them is most of them, and is the
    whole reason this can exist at all. See `_constraint_findings`.
    """
    out: list[tuple] = []
    for entry in _requirement_list(requirements, "constraints"):
        text = entry if isinstance(entry, str) else " ".join(
            f"{k} {v}" for k, v in entry.items()) if isinstance(entry, dict) \
            else str(entry)
        for m in _COMPARATIVE.finditer(text):
            factor = _CONSTRAINT_UNITS.get(m.group("unit").lower())
            if factor is None:
                continue
            # A volume quoted about a recess or a bore is not the vessel's.
            # Only what comes BEFORE the number is read: "at least 900 ml
            # without a lid" is a whole-part floor, and scanning after it
            # silenced ordinary vessel prose.
            if any(re.search(rf"\b{w}\w*\b", text[:m.start()][-40:], re.I)
                   for w in _NOT_THE_PART):
                continue
            direction = "min" if m.group("dir").lower() in _MIN_WORDS else "max"
            out.append((direction,
                        float(m.group("value").replace(",", "")) * factor,
                        text.strip()))
    return out


def _constraint_findings(plan, requirements, envelope, fam) -> list[Finding]:
    """A stated CAPACITY floor the plan's own interior cannot reach.

    `constraints` IS THE LAST FIELD OF THE SPEC NOTHING READ. `part` resolves
    the family and `dimensions_mm` feeds `_spec_conflict_findings`; `features`
    got `_dropped_requirement_findings`. This one was tried at the same time
    and deliberately left, and that decision shapes everything below: matching
    a constraint the way a FEATURE is matched — its words and its numbers
    against the plan's — reported `EXAMPLE_PLAN`, the artifact this file holds
    up as correct, for dropping "must hold at least 350 ml", because its step
    2 states 368, 368 is not 350, and the plan never writes the word "hold".
    The note left behind says exactly what would make it possible: WRITE THE
    CONSTRAINTS HALF WHEN SOMETHING CAN READ AN INEQUALITY, NOT BEFORE.

    So this reads the inequality and compares it against what the plan's own
    numbers DERIVE, never against the numbers it states. 368 >= 350 passes.

    IT IS SCOPED TO CAPACITY, AND THAT SCOPE IS THE WORK. A first version read
    lengths too, and every false positive it produced came from there — eight
    of them, each a plan that SATISFIES its constraint being reported:

      "maximum 0.3 mm layer height"        the printer's layer, not the part
      "at most 0.4 mm nozzle width"        the nozzle
      "no more than 2 mm of warp"          a defect budget
      "at least 120 mm wide and 90 mm tall"  two bounds, one axis borrowed
      "body no more than 100 mm across"    the body, not the handle's envelope
      "the lid must cover 150 mm wide"     `over` inside `cover`
      "the drainage hole no more than 6 mm across"   a FEATURE's bound
      "at most 3 mm of clearance; ... 60 mm wide"    a clause boundary

    Each was answered with another rule — a stoplist, a nearest-axis
    tiebreak, a word boundary — and the next review found more. That is this
    file's own standing verdict arriving again: NO STOPLIST OF COMMON NOUNS IS
    EVER FINISHED. A millimetre in freeform prose can be the part, a feature,
    a process parameter, a clearance or a defect budget, and the sentence does
    not reliably say which.

    A VOLUME HAS NONE OF THAT AMBIGUITY. `ml` and `litre` describe what a
    vessel holds; there is no layer capacity, no nozzle capacity and no
    clearance quoted in millilitres. So the half that is decidable ships and
    the half that is not stays out, which is the same judgement that kept the
    whole field out until now — made once more, one level finer.

    TWO MORE THINGS KEEP IT QUIET:

    A CONSTRAINT WITH NO INEQUALITY IN IT IS SKIPPED, NOT JUDGED. That is the
    other half of the original objection and it is the rule rather than a
    limitation worked around. "Must fit a 20 mm shaft" states a number the
    correct answer deliberately misses — `ASSEMBLY_FIT` puts 0.2 mm of
    clearance per side on it, so a Ø20.4 bore satisfies the constraint and a
    Ø20 bore does not. Nothing here can decide that, so nothing here looks.

    ONLY THE DIRECTION AN UPPER BOUND CAN SETTLE. `_capacity_ml` is brim-full
    for a straight interior, so any taper or neck takes the real figure below
    it — the example's own step 2 says 368 where the straight interior
    computes 437. A stated MINIMUM the brim-full figure already misses is a
    fact no shape can rescue. A stated MAXIMUM is not decidable from it at
    all: a necked vessel that satisfies one computes the same 437, and
    reporting that is the false positive this file guards hardest against.
    `CONSTRAINT_SLACK` is the rounding allowance on top.

    ADVISORY, and for the reason the tier is always set here: the RULE is
    instruction-following — the spec is stated to be authoritative for WHAT to
    build, and `_brief_block` tells every stage so — which is the argument
    that lets `_signature_findings` block a field with no runs behind it. What
    is missing is the other half of it: no false-positive rate for this
    DETECTOR could be measured, because `self_correction_logs/` is gitignored
    and absent from a fresh checkout. Replay it over a real record and promote
    it if it comes back silent.
    """
    findings: list[Finding] = []
    # The same scoping `_cavity_findings` uses, and for a sharper reason here:
    # `_capacity_ml` is pi/4 x d^2 x h, a ROUND interior. A bin or an
    # enclosure is rectangular and holds about 4/pi more than that, so the
    # figure is not an upper bound on it at all and the whole argument below
    # collapses. Both are `vessel=True` and both state no height, which is
    # exactly the line this family table already draws.
    if fam is None or not fam.vessel or not fam.height:
        return findings
    bounds = _constraint_bounds(requirements)
    if not bounds:
        return findings

    inside = _interior(plan, envelope)
    got = _capacity_ml(inside["inner_dia"], inside["depth"])
    if got is None:
        return findings

    for direction, value, text in bounds:
        # Only the direction the upper bound can settle. See above.
        if direction != "min" or got >= value * (1 - CONSTRAINT_SLACK):
            continue
        findings.append(Finding(
            "D9",
            f"The spec constrains this part to hold at least {value:g} ml "
            f"(\"{text}\"), and the plan's own interior — Ø{inside['inner_dia']:g} "
            f"x {inside['depth']:g} deep — holds {got:.0f} ml BRIM FULL, which "
            f"is the most any shape with those numbers can hold. Either the "
            f"plan's numbers or the constraint is wrong; the spec is "
            f"authoritative for what to build, so change the plan unless the "
            f"constraint is one the user has since revised.",
            blocking=False))
    return findings


#: Parts a user names that a plan can quietly leave out, and the words a plan
#: building one would use. Deliberately few, and each one a separate PIECE or a
#: mechanism, never a quality: "a lid" is checkable; "sturdy" is not.
NAMED_PARTS = {
    "lid": ("lid", "lids", "cover", "cap", "enclosure", "hinge"),
    "hinge": ("hinge", "hinged", "knuckle", "pivot"),
    "handle": ("handle", "grip", "loop"),
    "drawer": ("drawer", "drawers"),
    "door": ("door", "doors", "flap"),
}

#: A brief that wants a device's connectors reachable, and the words a plan
#: cutting openings for them would use. A live 2026-10-10 Pi 5 run ("it needs
#: all the plugs accessible") was approved with no opening at all: the lid,
#: the bosses and the screw holes were all there, the ports were not.
_WANTS_ACCESS = re.compile(r"\b(?:ports?|plugs?|connectors?|sockets?)\b", re.I)
_CUTTING = re.compile(r"\bcut|pocket|slot_cut|\bslot|operation[ =:]*cut", re.I)
_EXPOSING = re.compile(r"\bports?\b|\bplugs?\b|connector|\busb|\bhdmi|ethernet|"
                       r"\bjack|socket|expose|access|opening|cut-?outs?|window|"
                       r"aperture|\bslots?\b", re.I)


def _named_part_findings(plan, brief) -> list[Finding]:
    """A part the USER named, that no step of the plan builds.

    A live 2026-10-10 Pi 5 case brief said "a screw on lid on the top for m3
    screws"; the approved plan built an open box — no lid, no step that so much
    as said the word — and every check passed it, because they measure what a
    plan builds against the knowledge and nothing compared it with what the
    user asked for by name. `_dropped_requirement_findings` reads the spec's
    `features`, and a lid lives in its `constraints`, where the plan is free.

    Blocking, and narrow on purpose: only the parts in `NAMED_PARTS`, only when
    the brief's own words name one (an explicit "no lid" / "lidless" silences
    it, see `_negated`), and only when the plan uses none of the words a plan
    building one would use. Silent when no brief is supplied.
    """
    if not brief:
        return []
    text = str(brief)
    plan_words, _ = _plan_vocabulary(plan)
    findings: list[Finding] = []
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else [str(raw or "")]
    # An opening is a step that CUTS and says what it lets through. Judged
    # step by step: "cut a pocket ... to expose the HDMI/USB/Ethernet
    # connectors", "cut the port cutouts", "cut port slots" all count, and a
    # lid-recess pocket or a screw hole does not.
    opens = any(_CUTTING.search(st) and _EXPOSING.search(st) for st in steps)
    if (_WANTS_ACCESS.search(text) and not _negated("port", text)
            and not opens):
        findings.append(Finding(
            "D9",
            f"The brief wants the device's connectors reachable "
            f"(\"{_brief_quote(text, _WANTS_ACCESS.search(text).group(0))}\") "
            f"and no step cuts an opening for them. Cut them through the "
            f"walls they face — [face_pocket] through=yes on the base's sides — "
            f"sized generously where a connector's exact position is not "
            f"established.",
            blocking=True))
    for part, words in NAMED_PARTS.items():
        if not re.search(rf"\b{part}s?\b", text, re.I) or _negated(part, text):
            continue
        if _shares_a_word(set(words), plan_words):
            continue
        findings.append(Finding(
            "D9",
            f"The brief asks for a {part} (\"{_brief_quote(text, part)}\") and no "
            f"step or parameter in this plan builds one — nothing in it says "
            f"{', '.join(words[:3])}. The user named it, so the part is not "
            f"finished without it: add the steps that make it"
            + (" ([enclosure] builds a box and its lid together, closure "
               "`screws` for a screwed lid)" if part == "lid" else "")
            + ".",
            blocking=True))
    return findings


def _brief_quote(text: str, word: str, span: int = 50) -> str:
    """The stretch of the brief around *word*, for a finding to quote."""
    found = re.search(rf"\b{word}s?\b", text, re.I)
    if not found:
        return ""
    start = max(0, found.start() - span // 2)
    return " ".join(text[start:found.end() + span // 2].split())
#: How tall a device with plugs on it is, at the least. A bare circuit board
#: is 1.6 mm; the lowest board-edge connector a user plugs into (USB-C) adds
#: about 3.2 on top, and a USB-A or Ethernet jack 7 to 13.
DEVICE_MIN_HEIGHT_MM = 4.5
_CONNECTORS = re.compile(r"\b(?:ports?|plugs?|connectors?|usb|hdmi|ethernet|"
                         r"jack|sockets?|headers?|gpio)\b", re.I)
_BOARD = re.compile(r"\b(?:board|pcb|raspberry|arduino|esp32|module|"
                    r"controller|pi \d)\b", re.I)


def _device_height_findings(intent: dict, plan: dict, requirements,
                            brief) -> list[Finding]:
    """A case for a device, sized for its bare circuit board.

    "A CASE IS SIZED BY THE DEVICE, AND A DEVICE IS NOT ITS CIRCUIT BOARD" is in
    FUNCTIONAL_FIT in capitals, and nothing measured it. A live 2026-10-10 Pi 5
    run — the brief: "it needs all the plugs accessible" — recorded the board as
    85 x 56 x 1.6 ("typical PCB thickness", assumed), and planned a case 6 mm
    tall over a 2 mm cavity: a Pi 5 with its USB and Ethernet stack stands
    about 17.

    Blocking when the part encloses an article that is a board, the brief or
    spec talks about its connectors, and the article's smallest size is under
    `DEVICE_MIN_HEIGHT_MM` — less than a board with the lowest connector on it.
    """
    fn = intent.get("function")
    if not isinstance(fn, dict) or str(fn.get("mode") or "").lower() != "encloses":
        return []
    article = _three_dims(fn.get("article_mm"))
    holds = str(fn.get("holds") or "")
    if article is None or min(article) >= DEVICE_MIN_HEIGHT_MM:
        return []
    context = " ".join([str(brief or ""), holds,
                        json.dumps(requirements or {}, default=str)])
    if not (_BOARD.search(holds) and _CONNECTORS.search(context)):
        return []
    return [Finding(
        "D3",
        f"The part is a case for a device with connectors, and it is sized "
        f"for {holds or 'the device'} at {min(article):g} mm — the bare "
        f"circuit board. A device stands as tall as its TALLEST CONNECTOR "
        f"(a USB-A or Ethernet jack is 7-13 mm above the board) plus whatever "
        f"it stands on, so a cavity built round the board alone leaves no room "
        f"for the plugs it exists to expose. Use the device's height with its "
        f"connectors — look it up — and size the cavity and the openings from "
        f"that.",
        blocking=True)]


def _family_feature_findings(plan, requirements, fam_name,
                             fam) -> list[Finding]:
    """A feature without which the object is not that object.

    `PROPORTION_LIBRARY` states this outright — "Each family has features
    without which the object is not that object: a mug has a handle and a flat
    base ... If the brief names the object, those features are required even
    when the brief never lists them" — and for as long as it said so, nothing
    read it. That is this file's own standing verdict on any rule that lives
    only in a prompt. A mug plan that never mentions a handle is a hollow,
    upright, correctly-proportioned, correctly-walled, correctly-filleted
    cylinder, and every check here passes it.

    IT IS THE FAMILY'S FEATURE, NOT AN INVENTED ONE. `Family.features` carries
    only what the prose already states, and `test_knowledge_consistency` holds
    each entry to a word the prose uses for that family — so this cannot become
    the general rule inferred over the family table that has lost every one of
    the seven times it has been tried here.

    AN EXPLICIT NEGATION SILENCES IT, and that is the one false positive with a
    plausible brief behind it: "a handleless mug" is a real object and a real
    request. `_negated` reads the whole spec, since that is where a brief's own
    words survive — the part line, the constraints and the assumptions.

    ADVISORY, for `_dropped_requirement_findings`' reason and not a weaker one:
    the rule is as certain as anything in this file, and the false-positive
    rate of the DETECTOR is what has not been measured, because the record is
    gitignored and absent here. The synonym lists are what would have to be
    checked, and they are deliberately wide — a plan that says "grip" or "loop"
    anywhere is taken to have a handle — because going quiet is the direction
    that costs a finding and firing wrongly is the direction that costs a
    correct plan a round.
    """
    if fam is None or not getattr(fam, "features", ()):
        return []
    spec_text = json.dumps(requirements or {}, default=str)
    plan_words, _numbers_unused = _plan_vocabulary(plan)
    findings: list[Finding] = []
    for names in fam.features:
        if _shares_a_word(set(names), plan_words):
            continue
        if any(_negated(name, spec_text) for name in names):
            continue
        findings.append(Finding(
            "D2",
            f"This plan is a {fam_name} and no step or parameter in it "
            f"mentions a {names[0]} — nothing in the plan shares a word with "
            f"any of {', '.join(names)}. The design knowledge names it as a "
            f"feature the object is not that object without, so a part built "
            f"from this plan would measure correctly and not be a "
            f"{fam_name.lower()}. Add the step that builds it, or state in the "
            f"spec that this one is deliberately without one.",
            blocking=False))
    return findings


def _parameter_findings(plan, fam_name, fam) -> list[Finding]:
    findings: list[Finding] = []
    for name, value in _parameters(plan):
        if (_OPENING_PARAM.search(name) and not _NOT_A_HAND_GAP.search(name)
                and value < MIN_OPENING):
            findings.append(Finding(
                "D3",
                f"Parameter '{name}' is {value:g} mm. {MIN_OPENING:g} mm is the "
                f"floor on either reading of an opening — one finger needs 25 mm "
                f"of span, and fingers need 25 mm of depth to reach through — so "
                f"nothing passes through this one.",
                blocking=True))
        if _WALL_PARAM.search(name):
            if value < MIN_WALL:
                findings.append(Finding(
                    "D8",
                    f"Parameter '{name}' is {value:g} mm, under the {MIN_WALL:g} mm "
                    f"minimum wall any process here can make.",
                    blocking=True))
            elif fam is not None and fam.wall and not fam.wall[0] <= value <= fam.wall[1]:
                findings.append(Finding(
                    "D8",
                    f"Parameter '{name}' is {value:g} mm; the {fam_name} entry "
                    f"says {fam.wall[0]:g}–{fam.wall[1]:g} mm.",
                    blocking=False))
    return findings


# ═══════════════════════════════════════════════════════════════════════════
# Is there enough SOLID? — every check above this line measures a space
# ═══════════════════════════════════════════════════════════════════════════
#
# `_parameter_findings` measures the wall and the opening, `_cavity_findings`
# the interior, `_envelope_findings` the outside. All of them size a void or
# the skin around one. The material that carries the load had no floor at all,
# so a plan could specify a Ø3 rod to hold a full mug and come back clean —
# which is what 20260825_180936 did, and it was reported as "the handle is
# really skinny". Nothing downstream could have caught it either: a wire
# handle has the right envelope, the right genus, the right footprint and the
# right capacity, and it joins to the body exactly as a good one does.
#
# WHY THE PARAMETER TABLE AND NOT THE STEPS. `_handle_geometry` already parses
# a swept member out of the prose, and on the very plan that motivated this it
# returns None — that plan states its arc as `(handle_x_low,0,handle_z_low)`,
# and `_POINT` needs numerals, so every handle check went silent on it. The
# parameter table is structured data the plan always emits, and a section
# named there is checkable whatever the steps happen to read like.


#: Nouns that name a piece of solid carrying a load. Tokens, never substrings:
#: `post` is inside `position` and `rod` inside `product`, and this reads
#: parameter names written by a model rather than a fixed vocabulary.
#:
#: `grip` is deliberately ABSENT, for the reason CLAUDE.md records at length —
#: it was 22 of the 43 blocking D3 findings in the record and wrong every
#: time, because the bare word names a place the hand goes (a knurl, a band, a
#: waist) at least as often as a loop of solid. A grip band's `grip_thickness`
#: is a surface feature and reporting it as a starved member would be the same
#: mistake in a new place. Every other noun here names a member or nothing.
_MEMBER_NOUNS = frozenset("""
handle hook pull lug arm leg stem spoke prong strut post rod bar spout
""".split())

#: Tokens that mean "this parameter is a cross-section" rather than a length,
#: a position or a gap. `span`, `depth` and `width` are excluded on purpose:
#: on the motivating plan `handle_span` and `handle_depth` are the two
#: dimensions of the OPENING, which HUMAN_FACTORS sizes by a completely
#: different rule and which `_parameter_findings` already checks.
_SECTION_WORDS = frozenset("section dia diameter thickness thick radius".split())

#: A stiffener is sized by the opposite rule — 40–60% of the wall it braces,
#: because a rib as thick as its wall sinks the surface. Reporting one as a
#: starved member would report a fault in correct work.
_STIFFENER_NOUNS = frozenset("rib fin gusset web".split())

_TOKEN = re.compile(r"[a-z]+")


def _member_section(name: str) -> str | None:
    """The member a parameter names the cross-section of, or None.

    Returns the noun so the finding can say what it is talking about. A
    parameter is a member section when it carries a cross-section word AND
    either names a member or says `section` outright — that second arm is
    what reads `section_dia` / `section_radius`, which the record contains
    with no member noun anywhere in the name.
    """
    tokens = set(_TOKEN.findall((name or "").lower()))
    if not tokens & _SECTION_WORDS or tokens & _STIFFENER_NOUNS:
        return None
    noun = tokens & _MEMBER_NOUNS
    if noun:
        return sorted(noun)[0]
    return "member" if "section" in tokens else None


def _as_diameter(name: str, value: float) -> float:
    """A section stated as a RADIUS is half the number that has to clear the
    floor. The record carries `section_radius = 6.0` on a 4 mm wall: read as a
    diameter that is 1.5 x wall and reportable, read correctly it is a Ø12 rod
    at 3 x wall and perfectly sound. Nothing here may turn that into a defect.
    """
    tokens = set(_TOKEN.findall((name or "").lower()))
    if "radius" in tokens and not tokens & {"dia", "diameter"}:
        return value * 2
    return value


def _member_findings(plan) -> list[Finding]:
    """A member too thin to carry what hangs off it.

    Two independent floors and the LARGER wins, the shape `FLOOR_WALL_MULTIPLE`
    and `FLOOR_HEIGHT_FRACTION` already use: an absolute one because a member
    under the process's structural minimum cannot take a load at any size, and
    a relative one because a member is derived from the wall it grows out of
    and a part with a thick wall is carrying proportionally more.

    The finding names the EMBED as the lever, and that sentence is the reason
    this check exists rather than being a nicety. The run that produced the
    defect produced it because its design gate reasoned that a Ø9 handle would
    intrude into the cavity and prescribed "reduce handle diameter to <= wall
    thickness (e.g. Ø3 mm)" — which the next plan copied down to the
    parenthetical. The premise was already false: `fusion_actions.sweep_handle`
    solves the embed against the end cap's tilt and bounds it at wall/2, so a
    thick member cannot reach the cavity however thick it is. A finding that
    said only "this is too thin" would send the planner straight back into the
    same trade.
    """
    findings: list[Finding] = []
    params = list(_parameters(plan))
    wall = next((v for n, v in params if _WALL_PARAM.search(n) and v > 0), None)

    floor = MEMBER_MIN_MM
    why = (f"{MEMBER_MIN_MM:g} mm is the structural minimum — PROCESS_RULES "
           f"puts 0.8 as what will merely print and 3 as what will take a load")
    if wall is not None:
        relative = wall * MEMBER_WALL_MULTIPLE
        if relative > floor:
            floor = relative
            why = (f"the wall beside it is {wall:g} mm, and a member is derived "
                   f"from the wall it grows out of at 3 x — this floor is half "
                   f"that, so it reports a part that breaks rather than one "
                   f"that is merely thin")

    for name, value in params:
        if value <= 0:
            continue
        noun = _member_section(name)
        if noun is None:
            continue
        dia = _as_diameter(name, value)
        if dia >= floor:
            continue
        findings.append(Finding(
            "D8",
            f"Parameter '{name}' makes the {noun} Ø{dia:g} mm, under the "
            f"{floor:g} mm this part's own numbers call for — {why}. At that "
            f"section it is wire: it snaps under the load it is there to "
            f"carry, and anywhere fingers wrap it they are cut into rather "
            f"than supported. If the worry was the member reaching through "
            f"into a cavity, that is the EMBED and not the section — the "
            f"overlap is 0.4–0.6 of the wall whatever the piece measures, and "
            f"the sweep action already bounds it at half the wall, so thinning "
            f"the member buys nothing and costs the part.",
            blocking=True))
    return findings


# ═══════════════════════════════════════════════════════════════════════════
# Is the INSIDE of the vessel usable? — the one dimension nothing measured
# ═══════════════════════════════════════════════════════════════════════════
#
# Every check above measures the outside of the part: the envelope against the
# family band, the wall against the process, the opening against a hand. A
# vessel is not its outside, and an observed mug proved it — right diameter,
# right height, right handle, and a cavity too shallow to drink from. It looks
# correct from every angle that does not look into it.
#
# Nothing could catch that, and the reason is upstream of the checks: no logged
# plan has ever STATED how deep its cavity goes. "Shell it" leaves the depth to
# whatever the build produces, so there was no number to check. FUNCTIONAL_FIT
# and designPlannerAgent now require the cavity to be stated; these are the
# arithmetic on it.
#
# One check blocks and it is the unambiguous one: how much solid the plan's own
# numbers leave underneath. A capacity claim is corroboration only, because the
# volume formula is an upper bound rather than an equality — see the constants.


def _cavity_depth_from_steps(plan) -> float | None:
    """The cavity depth a hollowing step states, if one does.

    Degrades to silence like every other extractor here. All three conditions
    are required: a foot ring is also "a Ø60 pocket 1.5 deep" and a bead is
    also "a 5 mm deep groove around the rim", and reading either as the cavity
    would report a fault in a correct plan.
    """
    for step in (plan or {}).get("steps") or []:
        text = step if isinstance(step, str) else json.dumps(step)
        if not (_HOLLOW.search(text) and _INTERIOR_MARKER.search(text)):
            continue
        if _UNDERSIDE_MARKER.search(text):
            continue
        depth = _group_mm(_DEPTH_MM.search(text))
        if depth is not None:
            return depth
    return None


def _interior(plan, envelope) -> dict:
    """The vessel's inside, as far as the plan's own numbers describe it.

    Every key may be None; a check that needs a missing one does not run. The
    envelope is a fallback for the OUTSIDE only — it is measured against the
    built part, so it is the one dimension the plan is already obliged to get
    right — and `across` is its smaller horizontal axis for the same reason
    `_envelope_findings` uses that: a handle widens one axis and not the body.
    """
    params = list(_parameters(plan))

    def first(pattern):
        for name, value in params:
            if pattern.search(name):
                return value
        return None

    height = first(_BODY_HEIGHT_PARAM)
    dia = first(_BODY_DIA_PARAM)
    wall = first(_WALL_PARAM)
    if envelope:
        height = height if height is not None else envelope["height"]
        dia = dia if dia is not None else min(envelope["width"], envelope["depth"])
    inner_dia = first(_CAVITY_DIA_PARAM)
    if inner_dia is None and dia is not None and wall is not None and dia > 2 * wall:
        inner_dia = dia - 2 * wall
    depth = first(_CAVITY_DEPTH_PARAM)
    if depth is None:
        depth = _cavity_depth_from_steps(plan)
    return {"height": height, "dia": dia, "wall": wall,
            "floor": first(_FLOOR_PARAM), "depth": depth, "inner_dia": inner_dia}


def _capacity_ml(inner_dia, depth) -> float | None:
    """Brim-full volume of a straight interior, in ml. An UPPER bound: any
    taper, neck or rounded base takes the real figure below it."""
    if not inner_dia or not depth or inner_dia <= 0 or depth <= 0:
        return None
    return math.pi / 4 * inner_dia ** 2 * depth / 1000.0


def _cavity_findings(plan, fam_name, fam, envelope, intent: dict) -> list[Finding]:
    # Scoped to the vessels whose SIZE the table pins, which is the same set
    # whose whole function is the volume they hold. An enclosure states a wall
    # and no height, because its interior is set by what goes inside it — a
    # lid with a 5 mm recess in a 10 mm shell is a correct part and would trip
    # any floor ratio, so the family that cannot be reasoned about this way is
    # left out rather than given a threshold invented for it.
    if fam is None or not fam.vessel or not fam.height:
        return []
    inside = _interior(plan, envelope)
    height, depth, wall = inside["height"], inside["depth"], inside["wall"]
    findings: list[Finding] = []

    if height and depth:
        if depth > height + 0.5:
            findings.append(Finding(
                "D9",
                f"The cavity is {depth:g} mm deep in a body {height:g} mm tall, "
                f"which cannot be built — the inside would come out through the "
                f"base. One of the two numbers is wrong.",
                blocking=False))
        else:
            floor = height - depth
            allowed = max(FLOOR_HEIGHT_FRACTION * height,
                          FLOOR_WALL_MULTIPLE * wall if wall else 0.0)
            if floor > allowed:
                built = _capacity_ml(inside["inner_dia"], depth)
                full = _capacity_ml(inside["inner_dia"],
                                    height - (wall if wall else 0.0))
                holds = (f" That holds about {built:.0f} ml where the same body "
                         f"hollowed to within a wall of its base holds "
                         f"{full:.0f}."
                         if built and full else "")
                findings.append(Finding(
                    "D4",
                    f"The cavity is {depth:g} mm deep in a body {height:g} mm "
                    f"tall, leaving {floor:g} mm of solid under it — "
                    f"{floor / height:.0%} of the part.{holds} A vessel's floor "
                    f"is ONE wall thickness"
                    + (f" ({wall:g} mm)" if wall else "") +
                    f" unless the plan says why it is more; a heavy base is "
                    f"still under a fifth of the height, and nothing is said "
                    f"here until it passes {allowed:g} mm. As planned this is a "
                    f"shallow dish sunk into a lump — it meets every dimension "
                    f"in the table and cannot be used for what it is. Take the "
                    f"cavity down to {height - (wall if wall else 0.0):g}.",
                    blocking=True))

    # The claim against the geometry. Advisory, and one-sided: `_capacity_ml`
    # is an upper bound, so coming out ABOVE a stated capacity is ordinary (a
    # fill line, a tapered interior — the worked example's own taper takes 437
    # to 368), while coming out far below it is a claim no shape delivers.
    claimed = _group_mm(_CAPACITY_ML.search(
        " ".join([_steps_text(plan), json.dumps(intent or {}, default=str)])))
    usable = depth
    if usable is None and height:
        under = inside["floor"] if inside["floor"] is not None else wall
        if under is not None and _HOLLOW.search(_steps_text(plan)):
            usable = height - under
    built = _capacity_ml(inside["inner_dia"], usable)
    if claimed and built and built < CAPACITY_SHORTFALL * claimed:
        findings.append(Finding(
            "D4",
            f"This plan says {claimed:g} ml, but its own numbers build an "
            f"interior of Ø{inside['inner_dia']:g} x {usable:g} deep, which is "
            f"{built:.0f} ml brim-full — and that is the straight-sided upper "
            f"bound, so a taper makes it less. The capacity is what the object "
            f"is for; size the inside from it and derive the outside, rather "
            f"than quoting a figure the geometry does not reach.",
            blocking=False))
    return findings


# ═══════════════════════════════════════════════════════════════════════════
# check_geometry — after the build, on what Fusion reports
# ═══════════════════════════════════════════════════════════════════════════

def check_geometry(plan: dict | None, state: dict | None,
                   requirements: dict | None = None) -> list[Finding]:
    """Measure the built part. Silent until there is something to measure.

    These are the four defects the coverage scorecard has been claiming as
    MEASURED while nothing computed them: the state carried the numbers and an
    LLM was asked to notice. Noticing an ABSENCE — no fillet in a 24-entry
    timeline — is the least reliable thing a language model does, and it is
    exactly what D1 required.
    """
    findings: list[Finding] = []
    bodies = [b for b in ((state or {}).get("bodies") or []) if isinstance(b, dict)]
    if not bodies:
        return findings          # nothing built yet — not a defect

    intent = (plan or {}).get("design_intent")
    intent = intent if isinstance(intent, dict) else {}
    hit = resolve_family(intent.get("archetype"), _spec_part(requirements))
    fam_name, fam = hit if hit else (None, None)

    findings += _finishing_findings(state, plan)
    findings += _body_count_findings(bodies, plan, requirements)
    findings += _consumed_gear_findings(state)
    findings += _hollow_findings(bodies, fam_name, fam)
    findings += _cavity_volume_findings(bodies, plan, fam, intent, state)
    findings += _stance_findings(bodies, fam, intent)
    findings += _neck_orientation_findings(bodies, plan, intent, fam)
    findings += _form_findings(bodies, plan, intent)
    findings += _articulation_findings(bodies, intent, state or {})
    findings += _continuity_findings(bodies, plan, intent)
    findings += _connected_findings(bodies)
    findings += _loop_findings(bodies, plan, intent)
    findings += _overhang_findings(bodies, plan, requirements)
    findings += _fillet_findings(plan, intent, state)
    findings += _assembly_findings(plan, state or {})
    findings += _sketch_debris_findings(state or {})
    findings += _unmeasurable_findings(bodies, fam, intent)
    return findings


def _assembly_findings(plan: dict | None, state: dict) -> list[Finding]:
    """A plan that says it builds several parts, against what it built.

    THE DEFECT HAS NO OTHER WITNESS, which is the whole argument for it. Two
    parts hinged together and one solid lump with a line modelled on it are
    not distinguishable by any measurement in this file: the bounding box, the
    volume, the fill ratio, the genus, the footprint and the envelope are all
    computed per body and all read exactly the same. A lid that cannot open is
    a correct part by every other check here.

    SCOPED TO PLANS THAT NAME THE ACTIONS, the discipline `_action_findings`
    already follows and for its reason. Every plan in the logged record
    predates assemblies entirely, so a check triggered on prose — "hinge",
    "lid", "two parts" — would be reading intent out of vocabulary that
    hundreds of single-part plans use innocently, with no way to measure the
    false-positive rate because the record contains no assembly to measure
    against. A `[make_component]` marker is a plan stating outright that it
    intends a part; if the state then holds none, the two disagree, and that
    is a fact rather than an inference.

    ADVISORY, for `_articulation_findings`' reason: no logged run has ever
    built one of these, so there is no observed case behind it, and the
    blocking tier is for defects with a run behind them.

    Silent on a state from an add-in that predates the assembly export —
    `components` absent entirely is not the same claim as `components: []`,
    and reading "could not tell" as "there are none" is what turns a check
    into a false alarm on a working build. D0 exists for that difference.
    """
    if "components" not in state:
        return []                       # older add-in — cannot speak

    wanted = set()
    steps = (plan or {}).get("steps")
    lines = ([steps] if isinstance(steps, str)
             else [s for s in steps if isinstance(s, str)]
             if isinstance(steps, list) else [])
    for line in lines:
        # WHAT EACH STEP PERFORMS: a plan that merely cites [make_component]
        # while filing nothing has not declared an assembly, and reading the
        # mention as a declaration reports a single-piece part as an
        # undivided lump.
        wanted.add(fusion_actions.step_action(line))
    if not ({"make_component", "joint"} & wanted):
        return []

    findings: list[Finding] = []
    components = [c for c in (state.get("components") or []) if isinstance(c, dict)]
    joints = [j for j in (state.get("joints") or []) if isinstance(j, dict)]

    if "make_component" in wanted and not components:
        findings.append(Finding(
            "D9",
            "the plan builds this as an assembly — its steps name "
            "[make_component] — and the design holds no parts at all, so "
            "whatever was built is one undivided lump. Every other "
            "measurement passes it, because each body is exactly the shape it "
            "was asked to be; what is missing is that they are separate "
            "pieces. Check the make_component steps actually ran.",
            blocking=False))
    elif components:
        # NAMED BY THE OCCURRENCE, matching the state text. This read the
        # component name while `format_state_for_prompt` prints the
        # occurrence, so a finding said "LidUnit" about a line reading
        # "LidUnit:1" — and where a component is instanced twice, only one
        # of the two is empty and the component name cannot say which.
        empty = [c.get("name") or c.get("component_name") or "?"
                 for c in components if c.get("body_count") == 0]
        if empty:
            findings.append(Finding(
                "D9",
                f"{', '.join(empty)} exist as parts and hold no geometry. A "
                f"part with nothing in it is not a part — the bodies it was "
                f"meant to contain are still loose, or went somewhere else.",
                blocking=False))
        # A part that cannot be located is a part the assembly does not
        # actually constrain. Said only once there is more than one, since a
        # single part has nothing to be grounded against.
        if len(components) > 1 and not any(c.get("is_grounded")
                                           for c in components):
            findings.append(Finding(
                "D9",
                f"none of the {len(components)} parts is grounded, so the "
                f"whole assembly floats: nothing fixes where any of it sits, "
                f"and adding a joint moves whichever half Fusion picks. "
                f"Ground the base — the part the others move relative to.",
                blocking=False))

    if "joint" in wanted and not joints:
        findings.append(Finding(
            "D9",
            "the plan states a [joint] and the design holds none, so nothing "
            "says how these parts move relative to each other. Two parts that "
            "merely touch are two parts that touch — the motion is the one "
            "thing no measurement of the geometry can recover.",
            blocking=False))
    elif "joint" in wanted and joints:
        # A SUPPRESSED JOINT COUNTS AS A JOINT to every test above, and a
        # design whose only joint is switched off is a mechanism that does
        # not move while reporting that it does. The add-in has exported
        # `is_suppressed` since assemblies landed and nothing read it — the
        # `top_opening_mm2` shape, on the one field that decides whether an
        # assembly is an assembly.
        #
        # Certain rather than heuristic: Fusion states it outright, so there
        # is no threshold and no inference. What keeps it ADVISORY is the
        # record, not the confidence — no logged run has built an assembly at
        # all, which is this file's own tiering rule.
        #
        # Named ONLY when every joint is suppressed. A mechanism may
        # legitimately carry one switched-off joint beside working ones
        # (an alternate constraint, a joint kept for a variant), and
        # reporting that would be a fault found in a working assembly.
        live = [j for j in joints if not j.get("is_suppressed")]
        if not live:
            which = ", ".join(j.get("name") or "?" for j in joints)
            findings.append(Finding(
                "D9",
                f"every joint in this design is SUPPRESSED ({which}), so the "
                f"assembly is frozen: the parts are filed, the joint exists, "
                f"and nothing may actually move. The plan asked for motion "
                f"with [joint], and a suppressed joint holds no degrees of "
                f"freedom — every other measurement here passes it, because "
                f"the bodies are exactly the shapes they were asked to be. "
                f"Unsuppress it, or remake the joint.",
                blocking=False))
    return findings


#: A radius the plan writes into its finishing spec: "R2 on the rim",
#: "R1.5 where the handle meets the body", "fillet R0.5".
_DECLARED_R = re.compile(r"\bR\s*([\d.]+)", re.I)

#: Ratio by which a built radius may exceed the largest the plan declared
#: before it is reported. Deliberately generous and one-sided — see below.
RADIUS_OVERSHOOT = 2.0


def _fillet_findings(plan, intent: dict, state: dict) -> list[Finding]:
    """The built fillet radii against the ones the plan declared.

    D7 in the rubric is "a scatter of unrelated radii", and nothing could see
    a single radius until the bridge started exporting them: the timeline said
    a FilletFeature was PRESENT and never how big it was, so all of edge
    treatment past "is there any fillet at all" was judged by eye.

    NOTHING HERE BLOCKS, AND THAT IS A FINDING ABOUT THE KNOWLEDGE, NOT A
    PREFERENCE. The obvious blocking check — the plan declared R2 and the part
    has R1.5, so the approved finishing was not built — is a fault reported in
    work the system itself asked for. Both builder prompts say, in the same
    words the design knowledge uses: "if a fillet fails on a specific edge,
    reduce the radius or select fewer edges — do not drop the finishing pass."
    A radius smaller than declared is therefore the documented correct response
    to a fillet that would not take, and a check that failed a build for it
    would be the seventh time here that a general rule overruled the specific
    case. So a shortfall is evidence for the reviewer and no more.

    The one asymmetry: nothing endorses a radius GROWING. A part filleted far
    larger than it was designed for reads as a different object — the rubric's
    own note that past ~0.25 x a face "the rectangle stops reading as a
    rectangle and becomes a pill". That is still advisory, because the
    threshold is a judgement rather than a floor the knowledge states.
    """
    built = (state or {}).get("fillet_radii_mm")
    if built is None:
        # Absent or unreadable. Silence here would look exactly like a part
        # with coherent edges, which is the confusion `_unmeasurable_findings`
        # exists to prevent — so say so, but only once there is a fillet in the
        # timeline whose radius we should have been able to read.
        timeline = (state or {}).get("timeline")
        if isinstance(timeline, list) and any(
                isinstance(e, dict) and _applied(e) and _FINISHING.search(
                    f"{e.get('entity_type', '')} {e.get('name', '')}")
                for e in timeline):
            return [Finding(
                "D0",
                "The timeline has a fillet but the bridge reported no "
                "`fillet_radii_mm`, so nothing could compare the built edge "
                "treatment with the one the plan declared (D7). That is an "
                "out-of-date add-in, not a clean result — "
                "`python install_action_runner_addin.py`, then stop and re-run "
                "the add-in in Fusion. Until then judge the radii by eye.",
                blocking=False)]
        return []
    if not isinstance(built, list) or not built:
        return []              # [] = none built, which is D1's job to report
    built = sorted({r for r in (_number(v) for v in built) if r is not None})
    if not built:
        return []

    findings: list[Finding] = []
    declared = sorted({r for r in (_group_mm(m) for m in _DECLARED_R.findall(
        " ".join([str(intent.get("finishing", "") or ""), _steps_text(plan)])))
        if r is not None})

    if declared:
        missing = [d for d in declared
                   if not any(abs(d - b) <= 0.05 for b in built)]
        if missing:
            findings.append(Finding(
                "D7",
                f"The plan's finishing declares "
                f"{', '.join(f'R{d:g}' for d in declared)}; the part carries "
                f"{', '.join(f'R{b:g}' for b in built)}. "
                f"{', '.join(f'R{d:g}' for d in missing)} was never built at "
                f"that size. Reducing a radius is the right answer to a fillet "
                f"that will not take, so this is not necessarily wrong — but "
                f"the edge treatment that was approved is not the one on the "
                f"part, and if the reduction was not deliberate it is a scatter.",
                blocking=False))
        biggest = max(declared)
        overshot = [b for b in built if b > biggest * RADIUS_OVERSHOOT]
        if overshot:
            findings.append(Finding(
                "D7",
                f"{', '.join(f'R{b:g}' for b in overshot)} on a part whose "
                f"largest declared radius is R{biggest:g}. Nothing endorses a "
                f"radius growing — past roughly a quarter of a face a fillet "
                f"stops breaking an edge and becomes the form, so this reads "
                f"as a different object from the one that was approved.",
                blocking=False))
    elif len(built) >= 4:
        # No declared radii to compare against: the only thing left to say is
        # whether the set relates to itself. Four distinct values is where a
        # deliberate family (R, 2R, 3R) stops being the likelier reading.
        base = built[0]
        stray = [b for b in built[1:]
                 if abs(b / base - round(b / base)) > 0.1 or b / base > 6]
        if stray:
            findings.append(Finding(
                "D7",
                f"{len(built)} distinct fillet radii "
                f"({', '.join(f'R{b:g}' for b in built)}) and no finishing "
                f"spec to justify them. {', '.join(f'R{b:g}' for b in stray)} "
                f"are not multiples of R{base:g}, so these read as a scatter "
                f"rather than one family of edge treatments.",
                blocking=False))
    return findings


#: Body field -> (what goes unchecked without it, when the check applies at all).
#: Scoped, because an unmeasurable field only matters where its check would
#: have run: telling anyone that a coaster's top opening could not be measured
#: is noise, and noise is how a real warning gets ignored.
_REQUIRED_FIELDS = {
    "bbox_fill": ("D4 — whether a vessel was ever hollowed", "vessel"),
    "base_footprint_mm2": ("D6 — whether the part has a flat face to stand on",
                           "stands"),
    "top_opening_mm2": ("D4 — whether a vessel's cavity is OPEN or sealed shut",
                        "vessel"),
    "disjoint_lumps": ("D5 — whether the part is ONE connected piece or a "
                       "join that fused nothing", "any"),
    # `base_span_mm` is deliberately NOT here. Every field above turns a check
    # inert by its absence; that one only sharpens the reading of a check that
    # still runs, so listing it would raise a D0 on every part built through an
    # add-in nobody has reinstalled yet — a warning about nothing, and noise is
    # how a real warning gets ignored. It degrades to a state line without the
    # span, which is exactly what this file printed before it existed.
}


#: How many abandoned sketches it takes before the harness says anything. ONE
#: is the sketch the builder may be part way through — `check_geometry` runs
#: mid-build as well as after it, and reporting the step in hand would be a
#: fault found in work that is going fine, which is the failure this file
#: guards hardest against. Two is the smallest number that means "again",
#: `lessons.MIN_RUNS`' number and its reasoning.
SKETCH_DEBRIS_MIN = 2


def _sketch_debris_findings(state: dict) -> list[Finding]:
    """Sketches left open in the document, with no profile and loose ends.

    D0, not a D1-D9 code, and the choice is deliberate rather than a shrug.
    Every rubric code is a verdict on the PART's form — its edges, its cavity,
    its stance, its proportions — and an abandoned sketch is a fact about the
    DOCUMENT: the part it sits beside may be perfect. D0 is this file's own
    code for a finding that is not a verdict on the shape, `design_coverage`
    does not score it, and putting this under D1 or D9 would file it as a
    defect of the geometry it is not about.

    What it is worth: the state has carried `sketches` since the export was
    written and nothing has ever read them, so a build whose profile attempts
    are piling up open said nothing anywhere. The builder reads these findings
    mid-build, and "your last two profiles are still sitting there unclosed"
    is the one it can act on immediately — and it is the same fact `open_ends`
    now prints per sketch, gathered into a statement about the build rather
    than a line the reader has to add up.

    ADVISORY, and it has to be: no logged run has ever been measured for this
    (the record is gitignored and absent from this checkout), so there is no
    observed false-positive rate, and the blocking tier is for defects with a
    run behind them — the rule `_spec_conflict_findings` and
    `_articulation_findings` already follow.

    SILENT WITHOUT `open_ends`, and STRUCTURALLY rather than by a guard. An
    add-in predating the field reports the key on no sketch at all, and the
    filter below wants it ABOVE ZERO — so an older bridge yields nothing to
    report without anything having to test for it. An explicit early return
    was written here first and then removed: it could not change the answer on
    any input, and a branch no test can fail on is worse than no branch, which
    is the rule this file already applies to `_arc_reach`'s chord check and
    the `0 <= span_top` floor.

    SKETCH CHURN WAS CONSIDERED AND NOT BUILT, and the reasoning is worth
    keeping so nobody adds it on a hunch. Every ratio that suggests itself has
    a correct build sitting inside it: sketches per body flags a mug at 5:1,
    which is ordinary; repeated identical profile areas flags two Ø6 holes,
    which is ordinary; sketches per timeline entry cannot separate a build that
    reworked a profile from one that simply has several features. A threshold
    nobody has measured stops good runs on a hypothesis, which is this file's
    own standing objection to `STALL_NO_PROGRESS_SCRIPTS`. Write it when a run
    is observed failing this way.
    """
    sketches = [s for s in ((state or {}).get("sketches") or [])
                if isinstance(s, dict)]
    stray = [s.get("name", "?") for s in sketches
             if not s.get("profile_count") and (s.get("open_ends") or 0) > 0]
    if len(stray) < SKETCH_DEBRIS_MIN:
        return []
    return [Finding(
        "D0",
        f"{len(stray)} sketches are sitting in the document with no profile "
        f"and loose ends: {', '.join(stray)}. Each one is a loop that never "
        f"closed, so whatever it was drawn for was not built from it. This is "
        f"not a fault in the part beside them — it is the record of attempts "
        f"that did not take, and the next `profile_of` on the wrong one of "
        f"these is a step spent on an error already made. Correct the "
        f"endpoints, or draw the loop with poly()/arc_poly(), which cannot "
        f"leave one open.",
        blocking=False)]


def _unmeasurable_findings(bodies, fam, intent) -> list[Finding]:
    """Say when a check could not run, instead of returning a quiet pass.

    Every check here degrades to silence on a field the bridge did not report,
    which is right — an older add-in should not fail every part. But silence
    from a check that ran and silence from a check that never ran are the same
    thing to whoever reads the result, and the coverage scorecard keeps
    claiming those defects are MEASURED either way.

    An observed run (20260727_125220) was built through an add-in predating
    `_is_planar`, so it reported neither field: D4 and D6 were inert for the
    whole build and nothing said so. Advisory, never blocking — a missing
    measurement is not evidence of a defect, only of a defect that could have
    gone unseen.
    """
    applies = {"vessel": bool(fam is not None and fam.vessel),
               "stands": _meant_to_stand(fam, intent),
               # Every part is one part, so this one is never out of scope —
               # unlike a cavity or a foot, which only some families have.
               "any": True}
    # TWO DIFFERENT SILENCES, and they want different responses. A field that
    # is not in the state at all is a bridge too old to send it. A field that
    # is there and reads None on every body was asked for and could not be
    # answered on this geometry: a box whose hinge knuckles stand above its
    # rim has no flat top face, so there is no top opening to measure. Told
    # that this was an out-of-date add-in, a user reinstalls a bridge that is
    # fine, and on Athena's own kernel there is no add-in to reinstall.
    unanswered = [(field, what)
                  for field, (what, scope) in _REQUIRED_FIELDS.items()
                  if applies[scope] and all(b.get(field) is None for b in bodies)]
    absent = [(field, what) for field, what in unanswered
              if all(field not in b for b in bodies)]
    unreadable = [pair for pair in unanswered if pair not in absent]
    findings = []
    if absent:
        findings.append(Finding(
            "D0",
            "The Fusion bridge did not report "
            + ", ".join(f"`{field}`" for field, _ in absent)
            + " for any body, so these checks could not run at all:\n"
            + "\n".join(f"  - {what}" for _, what in absent)
            + "\nThat is an out-of-date add-in, not a clean result — "
              "`python install_action_runner_addin.py`, then stop and re-run "
              "the add-in in Fusion. Until then judge these by eye; their "
              "silence above means nothing.",
            blocking=False))
    if unreadable:
        findings.append(Finding(
            "D0",
            ", ".join(f"`{field}`" for field, _ in unreadable)
            + " could not be measured on any body, so these checks could not "
              "run:\n"
            + "\n".join(f"  - {what}" for _, what in unreadable)
            + "\nThe bridge asked and the geometry gave no answer — a body "
              "with no flat top face has no top opening to measure, and a "
              "hinge's knuckles standing above a box's rim do exactly that. "
              "It is not a fault in the part and not a stale bridge. Judge "
              "these by eye; their silence above means nothing.",
            blocking=False))
    return findings


def _applied(entry: dict) -> bool:
    """Is this timeline feature actually ON the part?

    ROLLED BACK IS NOT BUILT. Fusion applies a feature only while the timeline
    marker sits past it; an entry behind the marker is listed and has no
    effect on any body. Every timeline reader here asks "is there a fillet
    anywhere in this timeline" and took the entry as proof the part was
    finished — so a rolled-back fillet made the blocking D1 go quiet on a part
    that is genuinely sharp on every edge. A false NEGATIVE on a blocking
    check, which is the quiet direction rather than the loud one, and still
    a check reading its evidence wrongly.

    Only an explicit True counts. An add-in too old to export the flag sends
    it absent, and reading absent as rolled back would report every part built
    through an older bridge as unfinished — the D0 distinction, and the
    direction that actually costs a correct build. Nothing in this system
    moves the marker, so this is silent on every run it drives itself.
    """
    return entry.get("is_rolled_back") is not True


def _finishing_ran(state: dict) -> bool | None:
    """Has the finishing pass happened? None when the bridge cannot say.

    Three answers, not two, because two of them look identical to every caller
    that only asks "is there a fillet". An add-in too old to export a timeline
    reports nothing, and reading that as "no fillet" fails every part built
    through an older bridge — the degradation rule the whole file follows.
    """
    timeline = state.get("timeline")
    if not isinstance(timeline, list):
        return None
    return any(
        _FINISHING.search(f"{e.get('entity_type', '')} {e.get('name', '')}")
        for e in timeline if isinstance(e, dict) and _applied(e))


def _rounded_by_construction(state: dict, plan) -> bool:
    """Are the outside edges rounded by the body's own shape, not a fillet?

    `[enclosure]` draws its base and lid with rounded vertical corners (R3
    unless told `corner_r_mm` 0), so a case built with it is rounded where a
    hand meets it and has no fillet FEATURE to show for it. A live 2026-10-10
    Pi 5 case was failed D1 — "sharp on every edge" — twice for that, and a
    second fillet on the same corners cannot form, so the rebuild could not
    satisfy it. Both sides are asked: the plan builds with `[enclosure]` and
    does not zero its radius, AND a built body really has smooth (tangent)
    edges — so a plan that merely names the action proves nothing.
    """
    raw = (plan or {}).get("steps") if isinstance(plan, dict) else None
    text = "\n".join(map(str, raw)) if isinstance(raw, list) else str(raw or "")
    if "[enclosure]" not in text or re.search(r"corner_r(?:_mm)?\s*[=:]?\s*0\b",
                                               text):
        return False
    return any(isinstance(b, dict) and (b.get("tangent_edges") or 0) >= 4
               for b in state.get("bodies") or [])


def _finishing_findings(state: dict, plan=None) -> list[Finding]:
    ran = _finishing_ran(state)
    if ran is not False or _rounded_by_construction(state, plan):
        return []
    timeline = state.get("timeline")
    return [Finding(
        "D1",
        f"No fillet or chamfer feature anywhere in the {len(timeline)}-entry "
        f"timeline — the part is sharp on every edge. The finishing pass was "
        f"either skipped or it failed and was abandoned.",
        blocking=True)]


def _consumed_gear_findings(state: dict | None) -> list[Finding]:
    """A gear that was built and no longer exists as a body of its own.

    `spur_gear` names each gear's sketch "<body> gear outline", so a sketch
    of that name in the design proves the gear WAS built; a state with no
    body of that name anywhere — root or filed part — means a later step
    joined it into something else. 20260923_155029's builder combined Gear1
    into its plate "per review note", and a gear fused to its frame cannot
    turn. Nothing else sees it: the plate's volume simply grows.

    MEASURED from the state alone, so it cannot be wrong about the fact; a
    gear deliberately joined into another GEAR (a compound gear on one hub)
    leaves no body of its old name either, and is reported too — BLOCKING
    anyway, because `combine` refuses every other join of a gear and a
    compound gear this system has never been asked for.
    """
    state = state or {}
    names = {str(b.get("name")) for b in state.get("bodies") or []}
    built = []
    for sk in state.get("sketches") or []:
        name = str(sk.get("name") or "")
        if name.endswith(" gear outline"):
            built.append(name[: -len(" gear outline")])
    gone = [g for g in built if g not in names]
    if not gone:
        return []
    return [Finding(
        "D5",
        f"gear(s) {gone} were built (their outline sketches are in the "
        f"design) and no body of that name remains — a later step joined "
        f"them into another body, and a gear fused to anything cannot turn. "
        f"A gear turns on the axle axle_into stood in the frame: rebuild it "
        f"as its own body, file it as its own part and joint it revolute.",
        blocking=True)]


def _body_count_findings(bodies, plan, requirements) -> list[Finding]:
    if len(bodies) <= 1:
        return []
    context = " ".join([_steps_text(plan), json.dumps((plan or {}).get("design_intent") or {}),
                        json.dumps(requirements or {}, default=str)])
    names = ", ".join(str(b.get("name", "?")) for b in bodies)
    if _MULTI_BODY.search(context):
        # A lid, an insert or an assembly is meant to be several — UNLESS the
        # plan's own step says it unions them into one. The word exempted the
        # plan whatever its steps did: 20260910_130331 wrote "combine 'Base',
        # 'Lid', and 'Hinge' into one body 'Box'", the union fused nothing, and
        # "lid" silenced the one check that counts bodies. Replayed over the
        # record, 5 of the 15 multi-body plan-states were exempted by the word;
        # the 2 whose steps union into one body are both real defects (that run
        # and 20260905_205055), the 3 water bottles keep a lid apart and stay
        # silent. ADVISORY, because a mechanism whose parts are each built by
        # joining sub-pieces "into one body" would read the same and be right.
        union = next((ln.strip() for ln in _steps_text(plan).splitlines()
                      if _UNION_INTO_ONE.search(ln)), None)
        if union is None:
            return []
        return [Finding(
            "D5",
            f"{len(bodies)} separate bodies ({names}), and this plan's own step "
            f"unions them into one — {union[:140]!r}. A lid or a separate part "
            f"is a reason for two bodies only where the plan keeps them apart. "
            f"Here it joined them and the join did not fuse: the pieces share no "
            f"volume. Check the combine actually ran on the bodies it names and "
            f"that they overlap.",
            blocking=False)]
    # A JOIN THAT WAS ASKED FOR AND DID NOT HAPPEN NEEDS DIFFERENT ADVICE, and
    # the generic wording here was actively wrong for it. "Combine them
    # afterwards" is the fix when a feature was built with NewBody by mistake;
    # it is a dead end when the operation already said Join. Measured on Fusion
    # 2704.1.53: a swept handle whose ends stop short of the wall is left as a
    # SECOND BODY by JoinFeatureOperation, and a `combine` join of two solids
    # that do not touch ALSO leaves two bodies. So the builder is told the
    # cause — no shared volume — rather than sent to repeat the operation.
    joined = _JOINED_STEP.search(_steps_text(plan))
    cause = (" These steps already ask for a JOIN, so this is not a missing "
             "combine: the two solids share no volume, and a boolean cannot "
             "fuse what does not overlap — combining them will leave two "
             "bodies again. Something was aimed at a SURFACE instead of INTO "
             "the material. On a body that tapers or curves the wall is at a "
             "different radius at every height, so an attachment spanning two "
             "heights needs its own radius at EACH end; and the swept solid "
             "ends on a tilted disc, which reaches less far in than its "
             "centreline does. Move the ends inside the wall at the height "
             "each one lands, or run them deliberately deep and re-cut the "
             "interior afterwards."
             if joined else
             " Features that should be one object were left unjoined — join "
             "the extrude onto the body it touches, or combine them "
             "afterwards.")
    return [Finding(
        "D5",
        f"{len(bodies)} separate bodies ({names}) for a part nothing describes "
        f"as multi-part." + cause,
        blocking=True)]


def _largest(bodies):
    return max(bodies, key=lambda b: _number(b.get("volume_cm3")) or 0.0)


def _hollow_findings(bodies, fam_name, fam) -> list[Finding]:
    if fam is None or not fam.vessel:
        return []
    body = _largest(bodies)
    findings: list[Finding] = []

    fill = _number(body.get("bbox_fill"))
    if fill is not None and fill >= VESSEL_SOLID_FILL:
        findings.append(Finding(
            "D4",
            f"'{body.get('name', '?')}' fills {fill:.1%} of its own bounding box. A "
            f"shelled {fam_name} sits far below the solid of the same envelope, so "
            f"at {fill:.0%} this was never hollowed — it is a solid lump.",
            blocking=True))

    findings += _opening_findings(body, fam_name)
    return findings


def _hollowed(body, state) -> bool:
    """Has the hollowing step actually run yet?

    Everything below is meaningless before it — a base body is SUPPOSED to be
    solid at step 2 — and the builder reads these findings mid-build, so
    reporting a full-weight solid as a shallow cavity would send it after a
    step it has not reached.
    """
    opening = body.get("top_opening_mm2")
    if (isinstance(opening, (int, float)) and not isinstance(opening, bool)
            and opening > 0):
        return True
    timeline = (state or {}).get("timeline")
    return isinstance(timeline, list) and any(
        isinstance(e, dict) and _applied(e)
        and _HOLLOW.search(f"{e.get('entity_type', '')} {e.get('name', '')}")
        for e in timeline)


def _cavity_volume_findings(bodies, plan, fam, intent: dict,
                            state) -> list[Finding]:
    """Does the built vessel weigh what its own plan says a hollow one weighs?

    `bbox_fill` answers "was this ever hollowed" against a fixed constant, and
    a half-depth cavity clears it comfortably: a Ø85 x 95 mug hollowed only
    30 deep fills 0.44 of its box, against the 0.55 that blocks a solid. So the
    defect that started all of this — a cavity too shallow to drink from —
    passes every measured check the build side has.

    This one compares the part against the PLAN instead of against a constant,
    which is what makes a partial cavity visible. Advisory, deliberately: the
    expected figure treats the vessel as a straight tube, so a solid foot, a
    handle and the fillets all sit inside its margin, and a necked or rounded
    form makes it an overestimate — which errs toward silence, since only an
    excess is ever reported.
    """
    if fam is None or not fam.vessel:
        return []
    body = _largest(bodies)
    measured = _number(body.get("volume_cm3"))
    if measured is None or not _hollowed(body, state):
        return []

    inside = _interior(plan, _envelope(intent))
    height, dia, inner = inside["height"], inside["dia"], inside["inner_dia"]
    depth = inside["depth"]
    if depth is None and height is not None:
        under = inside["floor"] if inside["floor"] is not None else inside["wall"]
        depth = height - under if under is not None else None
    if None in (height, dia, inner, depth) or depth <= 0:
        return []

    solid = math.pi / 4 * dia ** 2 * height / 1000.0
    expected = solid - (_capacity_ml(inner, depth) or 0.0)
    if expected <= 0 or measured <= CAVITY_VOLUME_FACTOR * expected:
        return []
    return [Finding(
        "D4",
        f"'{body.get('name', '?')}' is {measured:.0f} cm³. The plan describes "
        f"Ø{dia:g} x {height:g} outside and Ø{inner:g} x {depth:g} inside, "
        f"which is about {expected:.0f} cm³ of material — the part carries "
        f"{measured / expected:.1f}x that. The hollowing ran, so the likeliest "
        f"reading is a cavity that never reached its planned depth: it would "
        f"still look right from outside and still hold a fraction of "
        f"{_capacity_ml(inner, depth):.0f} ml. Check the shell's thickness and "
        f"that the cavity runs to within a wall of the base. (A solid foot, a "
        f"heavy handle or a rounded underside also add material — this is "
        f"evidence, not a verdict.)",
        blocking=False)]


def _opening_findings(body, fam_name) -> list[Finding]:
    """A cavity nothing can reach is not a vessel.

    `bbox_fill` proves a cavity EXISTS, not that it is OPEN, and the two are
    indistinguishable by volume: shelling a mug without removing the top face
    gives 0.17 against a correct mug's 0.15, so both sail past the 0.55 that
    blocks a solid. An observed part was exactly that — a sealed canister with
    the handle floating beside it — and every measured check passed it.

    A sealed vessel is worse than a solid one. It cannot hold anything, and it
    cannot be made: powder, resin and support material have no way out.

    Silent unless the bridge actually reported a number, so an add-in too old
    to measure it degrades rather than failing every vessel. `_unmeasurable_
    findings` says so separately, which is what keeps that silence honest.
    """
    opening = body.get("top_opening_mm2")
    if not isinstance(opening, (int, float)) or isinstance(opening, bool):
        return []
    if opening > 0:
        return []
    return [Finding(
        "D4",
        f"'{body.get('name', '?')}' has no opening in its top face — the "
        f"cavity is SEALED. A {fam_name} shelled without removing the top face "
        f"looks correct by volume and is not a {fam_name} at all: nothing can "
        f"go in, and nothing can come out when it is made. Shell it again with "
        f"the top face in the removed-faces collection, or cut the opening.",
        blocking=True)]


def _form_findings(bodies, plan, intent) -> list[Finding]:
    """Was the form the plan committed to actually BUILT?

    Until this check, exactly one number from the plan was ever compared
    against the part: `envelope_mm`, against the bounding box. A bounding box
    cannot see a silhouette, so everything the design apparatus exists to
    decide — the taper, the foot, the shaped rim — reached the builder and was
    dropped with nothing noticing.

    That is not hypothetical. Every logged vessel build sketched the same
    straight rectangle, `poly(s, [(0,0), (43.5,0), (43.5,-97), (0,-97)])`,
    lifted from the cheatsheet's own REVOLVE example, while the plan it was
    building said "Ø87.5 at the rim tapering to Ø73 at the base" and its
    key_move said "the taper runs unbroken from rim to foot". Fusion returned
    `bbox_fill 0.785` — π/4, a right cylinder to three decimals — and every
    measured check passed it. The plan was designed, reviewed, approved, and
    then not built.

    WHY VOLUME IS ENOUGH TO SEE THIS
    A solid of revolution's fill ratio is fixed by its silhouette alone: π/4
    for a straight side, and strictly less for any taper (a frustum of ratio
    k fills (π/12)(1 + k + k²)). So a solid landing ON the constant did not
    taper. No silhouette export is needed for this one case; it is the general
    case — "does this read as designed" — that still needs one.

    WHY THE WINDOW IS THE SOLID BASE BODY, AND WHY THAT IS THE RIGHT WINDOW
    Once the part is shelled the fill ratio is dominated by the wall thickness
    and no longer describes the outline, and once the handle joins, the
    bounding box grows to cover it. So this can only speak while the base body
    is still a bare solid. That is not a gap in the wrong place: PROCESS_RULES
    requires the taper to be drawn INTO the base feature's profile rather than
    added as a later draft operation, so the base solid is both the only moment
    the silhouette is measurable and the only moment it is supposed to appear.
    The check and the rule have the same window, which is also the second step
    of the build — the earliest and cheapest point at which this is fixable.

    Gated on the plan's own words, so it is arithmetic rather than taste: a
    part nothing declared a taper for is not judged here at all, and a request
    for a plain cylinder is built and passed as a plain cylinder.
    """
    declared = " ".join([_steps_text(plan), json.dumps(intent or {}, default=str)])
    if not _SHAPED_SILHOUETTE.search(declared):
        return []

    body = _largest(bodies)
    fill = _number(body.get("bbox_fill"))
    faces = body.get("face_count")
    # Absent means an add-in too old to report it; stay silent rather than
    # failing every part built through an older bridge.
    if fill is None or not isinstance(faces, int) or isinstance(faces, bool):
        return []
    if faces > PRIMITIVE_FACES:
        return []

    for shape, exact in PRIMITIVE_FILL.items():
        if abs(fill - exact) > PRIMITIVE_TOL:
            continue
        return [Finding(
            "D2",
            f"'{body.get('name', '?')}' fills {fill:.1%} of its bounding box "
            f"across {faces} faces. That is {shape} — {exact:.2%} exactly — "
            f"and this plan declares a shaped silhouette. The taper was not "
            f"built: the half-profile is a straight rectangle, so the part is "
            f"the primitive the design was supposed to move away from.\n"
            f"  This one does NOT clear itself in a later step. The draft rule "
            f"is that a taper is drawn into the base feature's profile, never "
            f"added afterwards, so it has to go into the sketch that made this "
            f"body. Move the base corner in — poly(s, [(0,0), (foot_r,0), "
            f"(rim_r,-h), (0,-h)]) with foot_r < rim_r — and rebuild this step "
            f"before shelling or joining anything onto it.",
            blocking=True)]
    return []


def _connected_findings(bodies) -> list[Finding]:
    """A body in disconnected pieces — the join that reported success and fused
    nothing.

    A count rather than a measurement, so there is nothing to tune: a part in
    two pieces is two parts, and it falls apart the moment it is made.

    IT HAS NEVER BEEN SEEN TO FIRE, and the honest version of why is worth
    more than the check. This was written believing that a join between two
    solids which do not overlap returns ONE body holding two lumps — which
    would make the body count blind to a handle that missed its wall.
    Measured against Fusion 2704.1.53, that is false: such a sweep leaves a
    SECOND BODY, and `combine` on two disjoint solids leaves two bodies as
    well. `_body_count_findings` is therefore what catches the reported
    failure, and it now says so in its own wording rather than advising a
    combine that cannot work.

    Kept regardless, for the reason `llm._literal_in_typed_slot` is kept: the
    claim is certain rather than heuristic, the false-positive rate is zero by
    construction, and a check that never fires costs nothing. If a lump count
    above one ever does appear, it is a real defect and nothing else in the
    system would see it.

    Silent when the bridge does not report the field, which is an add-in older
    than this check rather than a connected part; `_unmeasurable_findings`
    says so separately.
    """
    findings = []
    for body in bodies:
        lumps = body.get("disjoint_lumps")
        if not isinstance(lumps, int) or isinstance(lumps, bool) or lumps <= 1:
            continue
        findings.append(Finding(
            "D5",
            f"'{body.get('name', '?')}' is a single body in {lumps} "
            f"DISCONNECTED pieces — they share no material and nothing holds "
            f"them together, so the part comes apart when it is made. "
            f"Something was attached to a surface instead of INTO it. Move the "
            f"attaching feature's ends inside the wall at the height each one "
            f"lands — on a tapered or curved body that is a different radius "
            f"for each end — or re-run it deliberately deep and re-cut the "
            f"interior afterwards to take the overshoot back out.",
            blocking=True))
    return findings


def _continuity_findings(bodies, plan, intent: dict) -> list[Finding]:
    """The plan promised a form that FLOWS. Does anything on it blend?

    Every other number this system exports is blind to the difference. A
    shoulder that flows into a neck and a shoulder that meets it in a hard ring
    have the same face count, the same edge count, the same bounding box, the
    same `bbox_fill` and the same genus — so a plan that stated a blend and got
    a sharp step passed every measured check there was, and the only reader who
    could have caught it was a vision review this project has reached twice in
    its whole logged history.

    Fusion states tangency outright, per edge, so `tangent_edges` is a fact
    rather than an inference from surface normals: a part with NONE of them has
    a crease at every junction on it. That is what a form assembled out of
    stacked pieces is, and it is what `revolve_outline`'s corner radii exist to
    prevent.

    WHY THE VOCABULARY IS THIS NARROW, AND WHY "UNBROKEN" IS NOT IN IT
    `_SHAPED_SILHOUETTE` is the wrong trigger here and would make this fire on
    correct work. A tapered mug promises a taper, not a tangent rim, and a
    straight frustum has no tangent edge anywhere on it and is exactly right.
    The logged phrase is worse than that: three vessel plans said "the taper
    runs unbroken from rim to foot", which means the taper is not INTERRUPTED —
    nothing at all about the rim being tangent to the top face. Reading it as a
    promise of tangency would report a fault in every one of them. So the words
    here are only the ones that can be about a junction: a blend, a tangency, a
    radius named for the corner it softens, one form flowing into another.

    WHY A FACE COUNT GATES IT
    A bare primitive has nothing to blend — `PRIMITIVE_FACES` is the same line
    `_articulation_findings` draws — so a base solid at step 2 is skipped and
    the check cannot report a blend that a later step has not reached yet. That
    is the mid-build false positive this would otherwise have, and it is the
    one that matters: a builder reads these while the part is half made.

    ADVISORY, and by this file's own tiering rule it has to be. No logged run
    has ever built a blended silhouette, because until `revolve_outline` grew
    corner radii nothing could; the blocking tier is for defects with a run
    behind them. Silent when `tangent_edges` is absent or None, the D0 rule —
    an add-in that could not read the flag must not report a part as having no
    blends anywhere.
    """
    declared = " ".join([_steps_text(plan),
                         json.dumps(intent or {}, default=str)])
    if not _BLENDED_FORM.search(declared):
        return []

    body = _largest(bodies)
    if not body:
        return []
    tangent = body.get("tangent_edges")
    if not isinstance(tangent, int) or isinstance(tangent, bool) or tangent > 0:
        return []
    faces = body.get("face_count")
    if not isinstance(faces, int) or isinstance(faces, bool) \
            or faces <= PRIMITIVE_FACES:
        return []
    return [Finding(
        "D2",
        f"The plan states a blended form and '{body.get('name')}' has no "
        f"tangent edges at all — every one of its {faces} faces meets its "
        f"neighbour in a hard crease. A blend is drawn INTO the profile: give "
        f"revolve_outline a corner_r_mm, or state the run's bulge so it "
        f"arrives at the next station along the same direction. A shoulder "
        f"added as a separate stacked piece cannot blend into anything.",
        blocking=False)]


def _articulation_findings(bodies, intent: dict, state: dict) -> list[Finding]:
    """The plan promised a considered detail. Did the part get one?

    `_signature_findings` checks that the STEPS claim to build the signature.
    This is the other end: the steps can say anything, and the record is full
    of builds where they said one thing and the geometry came out another —
    three vessel plans whose step 2 read "Ø87.5 tapering to Ø73" and whose
    builder sketched the cheatsheet's straight rectangle, thirteen
    `shell_body` calls that reported success and removed the wrong face.

    WHAT IS MEASURED, AND WHY IT IS ONLY THIS. Face count, against the count a
    bare primitive has. A signature is by definition a FEATURE — a recess, a
    ring, a notch, flutes, a rest, a lip — and every feature of that kind adds
    faces. So a finished part sitting at or under `PRIMITIVE_FACES` did not
    get one, and that much is certain rather than estimated: you cannot put a
    foot ring on a three-face cylinder.

    Nothing here tries to identify WHICH feature, or to measure whether the
    part is well designed. Both were considered and neither is reachable from
    the numbers the bridge exports; guessing at them is how a check starts
    reporting faults in correct work.

    ADVISORY, and that is the standard this file sets rather than a hedge.
    `_spec_conflict_findings` is advisory for the same reason: no logged run
    has ever produced this defect, because until now no plan carried a
    signature at all, and the blocking tier is for defects with a run behind
    them. There is also one shape it would be wrong about — a signature that
    is purely a SILHOUETTE move ("the waist narrows to Ø68 at mid-height")
    adds no face, and a shelled vessel that has one lands here legitimately.
    `_form_findings` is what measures that shape, blockingly, from the fill
    ratio. Tighten this once runs exist to set it against.

    WHAT THE RECORD DOES SAY — not a false-positive rate, and worth knowing
    anyway: of the 80 logged states whose timeline already carries a fillet or
    a chamfer, **41 sit at or under `PRIMITIVE_FACES`**. Those are finished
    parts that never got past the primitive they were revolved or extruded
    from, one run holding at 4 faces for eleven consecutive steps. Every one of
    them passed every other check in this file, which is the whole argument for
    the field this measures.

    Gated on the finishing pass having RUN, because a builder reads these
    mid-build and a base solid is supposed to be three faces at step 2.
    """
    text = str((intent or {}).get("signature") or "").strip()
    if not text or _ABDICATION.match(text):
        return []
    if _finishing_ran(state or {}) is not True:
        return []

    body = _largest(bodies)
    faces = body.get("face_count")
    # Absent means an add-in too old to report it — silence, not a defect.
    if not isinstance(faces, int) or isinstance(faces, bool):
        return []
    if faces > PRIMITIVE_FACES:
        return []

    return [Finding(
        "D2",
        f"'{body.get('name', '?')}' carries {faces} faces with the finishing "
        f"pass already run, and the plan's signature is {text!r}. A bare "
        f"cylinder is 3 faces and a bare block is 6, so at {faces} this part "
        f"has no feature on it beyond the primitive it started as — whatever "
        f"the steps said, the considered detail is not in the geometry. Check "
        f"the step that was supposed to make it: the most likely readings are "
        f"that it ran and cut nothing, or that it was skipped after failing. "
        f"(If the signature is purely a silhouette move — a waist, a taper — "
        f"it adds no face and this finding cannot see it; ignore it then.)",
        blocking=False)]


#: A plan describing something you put fingers or a cord THROUGH. Each of
#: these is only a loop if it has a hole in it, which is the whole point.
#:
#: BARE "grip" IS NOT ONE, and it used to be — copied from geometryAgent's own
#: sentence, "a handle/grip is a loop you can get fingers through, not a flat
#: plate". That sentence means a grip OF THE LOOP KIND; the word alone means a
#: place the hand goes, which is usually a recess, a knurl, a waist or a band —
#: none of which has a hole in it, all of which are correct. Replayed over the
#: whole logged record the word was wrong every single time it spoke: 11 plans
#: matched on it (a basketball's moulded grip texture, four water-bottle grip
#: zones, a tape dispenser's concave thumb recess) and not one described a
#: loop, while `handle` matched 26 plans and was right on all 26. On built
#: geometry that was **22 of the 43 blocking D3 findings in the record** —
#: more than half — every one of them telling a builder and a reviewer that a
#: part had no hole through it when no hole was ever meant to be there. On the
#: two bottles it is worse than noise: it sends the builder hunting for a
#: handle the plan never asked for.
#:
#: So a grip word only counts when a loop noun is attached to it. That trades
#: a false positive for a possible false negative — a jug whose only word for
#: its loop is "grip" is now missed — and that is the right way round for a
#: BLOCKING finding, the same bargain `_properties_called` makes by leaving
#: `count` and `index` out rather than rejecting a valid script.
_LOOP_FEATURE = re.compile(
    r"\bhandle\b|\bhandhold\b|\blanyard\b|\bkeyring\b|\bhanging hole\b"
    r"|\bthrough[- ]hole\b|\bfinger hole\b|\bfinger loop\b"
    r"|\bgrip (?:hole|loop|opening)\b", re.I)

#: PROCESS_RULES: "Overhangs beyond 45 deg from vertical need support."
MAX_OVERHANG_DEG = 45.0

#: Wording that says the part is actually going to be printed. The overhang
#: rule is FDM's; holding a machined or moulded part to it would be noise.
_PRINTED = re.compile(r"\bfdm\b|\bprint|\b3d[- ]print|\bsla\b|\bsls\b|\bresin\b",
                      re.I)


def _loop_findings(bodies, plan, intent: dict) -> list[Finding]:
    """A handle has to be a loop. A slab stuck on the side is not one.

    "A handle/grip is a loop you can get fingers through, not a flat plate" is
    stated in the builder's own instructions and nothing could check it: a
    swept loop and a flat tab are both one joined body with a sensible
    bounding box and a sensible volume, so every measured check passes either.
    The difference is topology, and `through_holes` is the count of it — a mug
    with a handle is the textbook genus-1 solid.

    This blocks, because it is the one D3 failure with no size judgement in
    it: not "is the opening big enough" but "is there an opening at all", on a
    part whose own plan says there should be. A part nothing describes as
    having a loop is never judged here — and what counts as describing one is
    deliberately narrow; see `_LOOP_FEATURE` for the eleven plans that said
    "grip" and meant a recess.
    """
    said = _LOOP_FEATURE.search(" ".join(
        [_steps_text(plan), json.dumps(intent or {}, default=str)]))
    if not said:
        return []
    # Sum across bodies: before the join the handle is its own body and the
    # count is legitimately 0 on both, which D5 already reports. Only a single
    # finished body can be judged for having swallowed its own hole.
    if len(bodies) != 1:
        return []
    holes = bodies[0].get("through_holes")
    if not isinstance(holes, int) or isinstance(holes, bool) or holes < 0:
        return []              # unreadable topology — say nothing
    if holes > 0:
        return []
    return [Finding(
        "D3",
        f"'{bodies[0].get('name', '?')}' has no hole through it, and this plan "
        f"describes a {said.group(0).lower()}. A closed loop makes the solid "
        f"genus 1; this is genus 0, so what got built is a slab against the "
        f"side, not something fingers pass through — which is the difference "
        f"between a handle and a lump shaped like one. Check that both ends of "
        f"the loop reach the body and that the join closed against it.",
        blocking=True)]


def _overhang_findings(bodies, plan, requirements) -> list[Finding]:
    """Down-facing planar surfaces steeper than the process allows.

    Advisory, and it has to be: PROCESS_RULES says an overhang past 45° "needs
    support", not that it is a defect. Support is a printing decision, the
    part may be oriented differently on the plate, and it may not be printed
    at all — so this is evidence about manufacturability, never a verdict.
    Scoped to plans that actually say the part is printed, for the same
    reason: a machined or moulded part has no business being held to it.
    """
    context = " ".join([_steps_text(plan), json.dumps(requirements or {},
                                                      default=str)])
    if not _PRINTED.search(context):
        return []
    worst, where = None, None
    for body in bodies:
        angle = _number(body.get("max_overhang_deg"))
        if angle is not None and (worst is None or angle > worst):
            worst, where = angle, body.get("name", "?")
    if worst is None or worst <= MAX_OVERHANG_DEG:
        return []
    return [Finding(
        "D8",
        f"'{where}' has a down-facing surface {worst:g}° from vertical, past "
        f"the {MAX_OVERHANG_DEG:g}° an unsupported print holds. It will need "
        f"support there, or the edge wants a {MAX_OVERHANG_DEG:g}° chamfer "
        f"instead of whatever is under it now — a bottom fillet prints badly "
        f"where a chamfer does not. Not a fault if the part is oriented "
        f"differently on the plate or supports are expected.",
        blocking=False)]


def _stance_findings(bodies, fam, intent) -> list[Finding]:
    """Blocks a part with NO contact at all — never one with a small contact.

    The near-zero floor is the whole check and it must stay near zero. The
    tempting tightening is a ratio — footprint against the part's own
    cross-section — and it would report the best mugs this system builds. A
    RECESSED FOOT RING rests on a rim: a 4 mm ring on a Ø85 mug touches
    1018 mm² where a flat disc touches 5675, so any ratio test that catches a
    spike also catches 18% of a flat base. And the ring is not an accident the
    check would be right to flag — `design_knowledge` asks for it by name (the
    Coffee mug row's recessed base, the Bowl row's foot ring) and
    SIGNATURE_MOVES uses one as its worked example of a good signature. A
    reported run built exactly that and had it called a base too small to
    stand on.

    What a ratio would be reaching for is the SPAN, which the bridge now
    reports separately as `base_span_mm` — a cone's apex spans ~0 while a foot
    ring spans the full width of the part. Nothing blocks on it here: no
    logged run has produced a part that is small in span and not already
    caught by the floor below, and the blocking tier is for defects with a run
    behind them. `format_state_for_prompt` prints the span and names the rim
    case, which is where the misreading actually happened.
    """
    if not _meant_to_stand(fam, intent):
        return []
    # None means "could not be measured" and is deliberately not zero, so only
    # bodies that reported a number are counted.
    measured = [b.get("base_footprint_mm2") for b in bodies]
    measured = [f for f in measured
                if isinstance(f, (int, float)) and not isinstance(f, bool)]
    if not measured or sum(measured) >= 1.0:
        return []
    return [Finding(
        "D6",
        "No body has any flat area on its lowest face, so the part balances on "
        "a point or an edge and cannot stand on a surface. A revolved profile "
        "taken to x=0 at the base does this — it makes a cone, not a taper.",
        blocking=True)]


def _body_and_neck_dia(plan: dict) -> tuple[float | None, float | None]:
    """The declared body and neck diameter, or (None, None).

    Deliberately scoped to parameters NAMED body/neck rather than "any two
    declared diameters" — a mug commonly declares a rim/foot pair AND a
    handle section diameter, and the handle is legitimately far narrower
    than the body while the part is built correctly (a mug tapers rim-to-
    foot, so its OWN footprint is normally the smaller of the two areas).
    Widening this to every `*dia` parameter fires on that healthy mug: the
    default fixture in test_design_checks.py (footprint 2827.4, opening
    4778.4 — a real, CORRECT taper) trips it the moment a params list adds
    an 11 mm handle section diameter alongside an 85 mm rim. Naming the two
    ends `body_dia` / `neck_dia` is exactly the vocabulary this bug's own
    run used and the REVOLVE cheatsheet now teaches, so it catches the
    documented case without guessing at unrelated diameters.
    """
    params = dict(_parameters(plan))
    body = next((v for n, v in params.items()
                 if "body" in n.lower() and "dia" in n.lower()), None)
    neck = next((v for n, v in params.items()
                 if "neck" in n.lower() and "dia" in n.lower()), None)
    if body is None or neck is None:
        return None, None
    return (body, neck) if body >= neck else (neck, body)


def _neck_orientation_findings(bodies, plan, intent, fam) -> list[Finding]:
    """The base and the opening, read against each other instead of alone.

    `_stance_findings` catches a footprint near zero; `_hollow_findings`
    catches a body that was never opened at all. Neither catches a body that
    stands on a real, non-trivial face AND opens through a real, non-trivial
    hole — just the WRONG ones. `20260818_183101` built a water bottle with
    exactly that: a wide 60 mm body and a narrow 28 mm neck, stacked with the
    neck's sketch-y sign backwards (see `fusion_actions.revolve_profile` and
    the REVOLVE cheatsheet recipe). The shell opened the body's own cap — a
    2463 mm^2 hole, close to the 60 mm body's own bore — while the neck ended
    up a closed nub at the base, footprint 530.9 mm^2, close to the 28 mm
    neck's bore and nowhere near the body's. Every other measured check
    passed it: the envelope matched (both ends are still inside the same
    declared box), and the footprint was well above `_stance_findings`'
    near-zero floor. Nothing here explains WHY — this only compares the two
    numbers a correctly-oriented build and an inverted one land on opposite
    sides of.

    Scoped to a `meant to stand` part that declares two meaningfully
    different diameters (a real body/neck split, not two incidental holes),
    and blocking only when the measured opening reads close to the WIDE
    diameter and the measured footprint reads close to the NARROW one — the
    same wide-margin, name-driven test `_stance_findings` uses, so a part
    that is merely imprecise is not reported as inverted.
    """
    if not _meant_to_stand(fam, intent):
        return []
    wide, narrow = _body_and_neck_dia(plan)
    if wide is None or narrow is None or wide < narrow * 1.3:
        return []
    expect_wide = math.pi / 4.0 * wide * wide
    expect_narrow = math.pi / 4.0 * narrow * narrow
    midpoint = (expect_wide + expect_narrow) / 2.0
    findings: list[Finding] = []
    for body in bodies:
        opening = _number(body.get("top_opening_mm2"))
        footprint = _number(body.get("base_footprint_mm2"))
        if opening is None or footprint is None:
            continue
        if opening <= midpoint or footprint >= midpoint or opening <= footprint * 1.5:
            continue
        findings.append(Finding(
            "D6",
            f"'{body.get('name', '?')}' opens at {opening:.0f} mm² — close to "
            f"the {wide:g} mm body, not the {narrow:g} mm neck — and stands on "
            f"only {footprint:.0f} mm² — close to the neck, not the body. The "
            f"wide and narrow ends read swapped: this looks like the neck got "
            f"stacked BELOW the body instead of above it. Check the sketch-y "
            f"sign on each revolve (base at y=0, a piece stacked ABOVE an "
            f"earlier one needs MORE negative y, not less) rather than "
            f"re-running the finishing steps.",
            blocking=True))
    return findings


# ═══════════════════════════════════════════════════════════════════════════
# Rendering findings into a prompt block
# ═══════════════════════════════════════════════════════════════════════════

#: What to do about a FAIL, per audience. The same measured fact reaches a
#: reviewer, who records verdicts, a builder, which writes scripts, and a
#: planner, which rewrites the plan — and only the first of the three can
#: "report an issue" or "pass". A real run showed why this matters: the builder
#: spent nineteen steps chasing a fillet while carrying a FAIL D5 whose closing
#: instruction was "do not pass while they stand", an action it has no tool for.
#: An instruction the reader cannot perform is not a weaker instruction, it is
#: noise sitting where the strongest signal should be.
_BLOCKING_ACTION = {
    "reviewer": (
        "Every FAIL above was measured by the harness, not judged by eye, and "
        "this review is ALREADY failed because of them. Report each one as an "
        "issue in your own words; do not argue them away, and do not pass "
        "while they stand."
    ),
    # A builder reads this MID-BUILD, where several of these are the expected
    # state of a correct part: there is no fillet until the finishing pass, no
    # cavity until the shell step, and a swept handle is its own body until the
    # join. Telling it to stop and fix them would report a fault in correct
    # work — the failure mode this project has hit six times by trusting a
    # general rule over the specific case. So the builder is told what the
    # measurement means at ITS position in the plan, not what a reviewer would
    # conclude from it at the end.
    "builder": (
        "Every FAIL above was measured on the part AS IT STANDS RIGHT NOW, "
        "part-way through your build — not judged by eye. If the step that "
        "resolves it is still ahead of you in the plan (the shell, the join "
        "onto the body, the finishing pass), that is the expected state: carry "
        "on and it clears itself. If you have ALREADY run that step, then it "
        "did not take, and re-running the steps after it will not help — fix "
        "that step before adding anything else. Either way this cannot be left "
        "standing at the end: the review fails automatically on a FAIL, so "
        "calling done with one live sends the build straight back to you."
    ),
    # THE PLANNER WAS THE ONE AGENT THAT NEVER SAW ANY OF THIS, and it is the
    # only one that can act on a finding about a PLAN. The reviewer read the
    # findings and paraphrased them into its issue list, and that paraphrase is
    # what reached the planner — a paraphrase drops the arithmetic. Run
    # 20260729_154924 was handed "Inconsistent taper in design intent and
    # parameters" where the finding itself said "at 4° the foot would be Ø71.0",
    # so it changed 4 deg to 3.5 deg on a body whose real taper was 7.1°, and
    # was rejected again.
    "planner": (
        "Every FAIL above was measured by the harness on YOUR plan, not judged "
        "by eye, and this plan cannot be approved while one stands. Each names "
        "the number it measured and what it should be — change the plan so the "
        "measurement comes out different, and do not re-emit the same plan with "
        "the wording adjusted."
    ),
}

#: What a NOTE means, per audience — the same split, for the same reason. A
#: reviewer WEIGHS a note against everything else it can see; a planner can
#: simply fix it, and telling it to "weigh" one invites the shrug that fourteen
#: unfixed self-consistency notes across the logged plans are the record of.
_NOTE_ACTION = {
    "reviewer": ("NOTE lines are evidence, not verdicts — weigh them with "
                 "everything else you can see."),
    "builder": ("NOTE lines are evidence, not verdicts — weigh them with "
                "everything else you can see."),
    # This used to say every NOTE was "a number in your own plan that disagrees
    # with another number in it", which was true of the self-consistency
    # findings it was written for and of nothing else. `_spec_conflict_findings`
    # already compared the plan against the SPEC rather than against itself, and
    # `_dropped_requirement_findings` reports something the plan does not
    # contain at all — a claim about the harness that is not true is exactly
    # what `test_contracts` exists to catch, one prompt over.
    "planner": ("NOTE lines are not blocking, and each is something in your "
                "own plan that disagrees with something else you have been "
                "given — another number in the plan, a dimension the spec "
                "pins, or a feature it asked for that no step builds. Fixing "
                "one costs a word; leaving it means the built part and the "
                "plan describe different objects."),
}


def render(findings: list[Finding], clean_note: str,
           audience: str = "reviewer") -> str:
    """Format findings for a prompt. The caller supplies the section header.

    FAIL lines are facts the harness has already acted on — saying so matters,
    because a reviewer told to weigh a finding will sometimes weigh it away,
    which is the failure the design gate's approve-with-issues rule exists for.

    *audience* selects what the reader is told to DO about a FAIL and about a
    NOTE; the measured facts themselves are identical for all three. See
    `_BLOCKING_ACTION` and `_NOTE_ACTION`. Both tables are consulted, so an
    audience added to one and forgotten in the other raises here rather than
    reaching a prompt half-worded for somebody else.
    """
    if audience not in _BLOCKING_ACTION or audience not in _NOTE_ACTION:
        raise ValueError(f"unknown audience {audience!r}")
    if not findings:
        return clean_note
    lines = []
    for finding in findings:
        marker = "FAIL" if finding.blocking else "NOTE"
        lines.append(f"{marker}  {finding.code}  {finding.text}")
    body = "\n".join(lines)
    if any(f.blocking for f in findings):
        body += "\n\n" + _BLOCKING_ACTION[audience]
    if any(not f.blocking for f in findings):
        body += "\n\n" + _NOTE_ACTION[audience]
    return body


#: An objection that, in its own words, finds nothing wrong.
_SELF_CLEARED = re.compile(
    r"\b(?:is|are|was)\s+not\s+(?:a\s+)?(?:failure|violated|defect)\b|"
    r"\bnot a failure\b|\bD\d\b[^.]*\bis satisfied\b", re.I)
#: An objection that reads surface detail, or its absence, off the OUTLINE.
_OUTLINE_CITED = re.compile(r"\boutline\b|silhouette", re.I)
_OUTLINE_MISREAD = re.compile(
    r"black rectangle|solid black|no openings?|openings?|\bports?\b|\bholes?\b|"
    r"fillets?|sharp|\bedges?\b|surface detail|could not be read|"
    r"(?:outline|silhouette)(?: view)? (?:is |was )?(?:missing|absent)|"
    r"absence of (?:a |the )?(?:visible )?silhouette", re.I)
#: An objection that the base and the lid are apart.
_LID_APART = re.compile(r"\bjoint|disjoint|separate bod|not attached|"
                        r"disconnected|fall(?:s)? apart", re.I)
#: An objection about the box's upright OUTSIDE corners — not an opening's edges.
_OUTER_CORNERS = re.compile(
    r"\b(?:outer|outside|exterior|external)\s+(?:vertical|upright)\s+"
    r"(?:edges?|corners?)|\b(?:vertical|upright)\s+(?:outer|outside)\s+"
    r"(?:edges?|corners?)", re.I)
#: ...saying they are unfinished.
_CORNERS_BARE = re.compile(r"\bsharp|\black|\bmissing|\bno\s+(?:R|fillet|round)|"
                           r"\bwithout\b|\bonly\s+R|\babsent", re.I)
_RADIUS_SAID = re.compile(r"\bR\s*(\d+(?:\.\d+)?)\b|(\d+(?:\.\d+)?)\s*mm\s+"
                          r"(?:fillet|radius|round)", re.I)


def _box_corner_radius(steps: list[str], plan: dict) -> float | None:
    """The radius an `[enclosure]` step draws its upright corners at, if any.

    Read from the step's own words when the whole box cannot be: a step
    sizing the box by parameter names ("external_length × external_width")
    is unreadable to `_enclosure_box`, and 20261012_231545's was one. An
    unstated radius is the action's default, which is not zero.
    """
    params = _plan_params(plan)
    for st in steps:
        if fusion_actions.step_action(st) != "enclosure":
            continue
        box = _enclosure_box(st, params)
        if box is not None:
            raw = box["slots"].get("corner_r_mm")
        else:
            said = re.search(r"\bcorner_r(?:_mm)?\s*[=:]?\s*([\w.]+)", st, re.I)
            raw = (_plan_value(said.group(1), params) if said
                   else _enclosure_default("corner_r_mm"))
        try:
            radius = float(raw or 0)
        except (TypeError, ValueError):
            continue
        if radius > 0:
            return radius
    return None


def _enclosure_default(slot: str):
    return next((sl.default for sl in fusion_actions.get("enclosure").slots
                 if sl.name == slot), None)


def _box_closure(step: str, params: dict) -> str | None:
    """How an `[enclosure]` step closes its lid, read loosely if need be."""
    box = _enclosure_box(step, params)
    if box is not None:
        return box["slots"].get("closure")
    return closure_said(step)


def _enum_choice(word: str, choices) -> str | None:
    """*word* as one of *choices*, spelled as the catalog spells it."""
    word = str(word).strip("'\"`.,;)(").lower()
    return next((c for c in choices if str(c).lower() == word), None)


#: Every way a plan has written an `[enclosure]` closure, slot form first.
_CLOSURE_SAID = (
    # closure=screws, closure: lip, closure set to screws, closure is plain
    re.compile(r"\bclosure\s*(?:[=:]|\b(?:set\s+to|is|of|as)\b)?\s*"
               r"[\x22\x27`]?(plain|lip|screws?)\b", re.I),
    # screw closure, a lip closure
    re.compile(r"\b(plain|lip|screws?)[\s-]+closure\b", re.I),
)


def closure_said(step: str) -> str | None:
    """The closure an `[enclosure]` step states, in any of the ways plans say it.

    ONE READER FOR EVERY CHECK. There were three: `_enclosure_box` took the
    first word after "closure" whatever it was, `_box_closure` accepted
    `closure=X` and "screw closure", and the asked-for-screws check accepted
    `closure=X` alone. The same Pi 5 step ("Build base and lid with screw
    closure: ... closure set to screws, screw=M3") read as an unreadable box,
    as screws and as unstated, and the third one blocked the plan.

    A screw size and no closure is a screwed box (20261011_142659: "screw=M3
    base_body=BaseBody").
    """
    text = str(step or "")
    for pattern in _CLOSURE_SAID:
        hit = pattern.search(text)
        if hit:
            word = hit.group(1).lower()
            return "screws" if word.startswith("screw") else word
    if re.search(r"\bscrew\s*[=:]?\s*[\x22\x27`]?M\d", text, re.I):
        return "screws"
    return None


def refuted_issues(issues: list[str], plan: dict | None) -> list[tuple[str, str]]:
    """The inspector's objections the plan itself answers, each with why.

    Two kinds, both certain, and the cost of not dropping them is measured:
    20261012_124230's Pi 4 case passed 92 of 92 checks against the board's
    drawing, was failed on three objections — one a "D6 ... is not violated",
    one "the base and lid are two separate bodies with no joint" — and the
    rebuild the critique asked for left it passing 20. Across the logged
    inspections, 16 of 245 objections called a box's base and lid disjoint.

      * an objection that says, in its own words, there is no failure;
      * an objection reading surface detail — an opening, a hole, an edge
        break — or "a black rectangle" off the OUTLINE cell, which by its
        definition carries none (5 of 245; pi4c's rebuild began with one);
      * "the base and lid are apart" on a plan whose `[enclosure]` builds
        them as two parts on purpose, unless the plan also has a `[hinge]`
        (then a missing hinge is a real claim) or the objection names one;
      * "the outer vertical edges lack the R3 fillet" on a plan whose
        `[enclosure]` draws those corners at R3 itself. They are in the
        footprint, not in the fillet radii the state lists, and
        20261012_231545's inspector read that absence as a defect and started
        a rebuild of a correct case. An objection naming a different radius
        stands.

    THE DESIGN GATE USES IT TOO, and these are the claims its reviewer made
    about fields the plan in front of it had (`_plan_field_refutation`):

      * "closed_by is missing +Z" where `closed_by` lists +Z — or where +Z is
        the access, which this harness never lets `closed_by` list: the
        repair strips it and `_function_findings` blocks it. 20261012_231545
        asked for it twice; obeyed, it is a loop with no exit;
      * "cavity_mm" / "article_mm" missing from a function that states it;
      * "[enclosure] does not set closure=screws / screw=M3" on a box whose
        closure reads as screws, at that screw (M3 is the slot's default).
        Both 2026-10-12 Pi 5 runs were rejected on it.

    And one about ORDER: "move the fillet after the [hinge]" on a plan with a
    hinge. `plan_repair._finish_before_hinge` moves it straight back, so the
    replan it buys changes nothing; 6 of the 20 logged objections about
    finishing and a hinge asked for it, the other 7 that named an order
    asked for the opposite — twice in the same run (20260912_142100,
    20261002_071405).
    """
    raw = (plan or {}).get("steps")
    steps = [str(st) for st in raw] if isinstance(raw, list) else []
    boxed = any(fusion_actions.step_action(st) == "enclosure" for st in steps)
    hinged = any(fusion_actions.step_action(st) == "hinge" for st in steps)
    corner = _box_corner_radius(steps, plan or {}) if boxed else None
    out = []
    for issue in issues:
        text = str(issue)
        field = _plan_field_refutation(text, plan or {}, steps)
        if field:
            out.append((text, field))
        elif (hinged and _FINISH_AFTER_HINGE.search(text)
              and not _FINISH_BEFORE_HINGE.search(text)):
            out.append((text, "[hinge] breaks both parts' edges FIRST: a fillet "
                              "after it has to run round the knuckles, which "
                              "is where live hinge builds failed, and the "
                              "repair moves it back before the hinge"))
        elif _SELF_CLEARED.search(text):
            out.append((text, "it says itself that nothing fails"))
        elif _OUTLINE_CITED.search(text) and _OUTLINE_MISREAD.search(text):
            out.append((text, "the OUTLINE is a silhouette and carries no "
                              "surface detail: openings, holes and edge breaks "
                              "never show in it, and a box's is a filled "
                              "rectangle"))
        elif (boxed and not hinged and re.search(r"\blid\b", text, re.I)
              and _LID_APART.search(text) and not re.search(r"hinge", text, re.I)):
            out.append((text, "[enclosure] builds the base and the lid as two "
                              "parts on purpose: the lid lifts off"))
        elif (corner is not None and _OUTER_CORNERS.search(text)
              and _CORNERS_BARE.search(text)
              and _corner_radius_agrees(text, corner)):
            out.append((text, f"[enclosure] draws its upright outside corners "
                              f"at R{corner:g} into the footprint; they are "
                              f"rounded, and are not fillets, so they are not "
                              f"listed under the fillet radii"))
    return out


#: An objection telling the plan to finish edges after its [hinge] ...
_FINISH_AFTER_HINGE = re.compile(
    r"\b(?:move|put|perform|apply|add|do|place)\b[^.;]*?\b(?:fillet|chamfer|"
    r"finish)\w*[^.;]*?\bafter\s+(?:the\s+)?\[?hinge|"
    r"\b(?:move|put|perform|apply|add|do|place)\b[^.;]*?\bafter\s+(?:the\s+)?"
    r"\[?hinge\b[^.;]*?\b(?:fillet|chamfer|finish)|"
    r"\b(?:fillet|chamfer|finish)\w*[^.;]*?\bto\s+(?:occur\s+)?after\s+(?:the\s+)?"
    r"\[?hinge|\bhinge\s+first\b[^.;]*\bthen\s+(?:fillet|chamfer)|"
    r"\bre-?\s?fillet\s+after\s+(?:the\s+)?\[?hinge", re.I)
#: ... and one telling it to finish them before, which the repair agrees with.
_FINISH_BEFORE_HINGE = re.compile(
    r"\b(?:move|put|perform|apply|do|place)\b[^.;]*?\bbefore\s+(?:the\s+)?"
    r"\[?hinge", re.I)

#: An objection whose premise is that the plan leaves something out.
_SAYS_MISSING = re.compile(
    r"\b(?:missing|lacks?|lacking|omits?|omitted|absent|without)\b|"
    r"\b(?:does|do|did)\s*n[o']t\s+(?:explicitly\s+)?(?:state|include|list|"
    r"define|give|specify|set|have|contain|mention)\b|"
    r"\bis\s+not\s+(?:stated|defined|set|given|listed|specified)\b", re.I)
_CLOSED_BY = re.compile(r"\bclosed_by\b", re.I)
_FIELD_NAMED = re.compile(r"\b(cavity_mm|article_mm)\b")
_ASKS_SCREWS = re.compile(r"\bclosure\s*=\s*[\x22\x27`]?screws\b|"
                          r"\bscrew\s*=\s*[\x22\x27`]?(M\d+(?:\.\d+)?)\b", re.I)


def _plan_field_refutation(text: str, plan: dict, steps: list[str]) -> str:
    """Why *text*'s claim that the plan omits a field is false, or "".

    Every branch needs the objection to SAY something is missing and the plan
    to plainly hold it. An objection about a value — a cavity too small, the
    access in the wrong place — names no absence, and stands.
    """
    if not _SAYS_MISSING.search(text):
        return ""
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    fn = fn if isinstance(fn, dict) else {}
    closed = fn.get("closed_by")
    if _CLOSED_BY.search(text) and isinstance(closed, dict):
        named = _directions(text)
        listed = set()
        for key in closed:
            listed |= _directions(key, lateral=True)
        access = _directions(fn.get("access"))
        if named and named <= listed:
            return f"closed_by already lists {', '.join(sorted(named))}"
        if named and named <= listed | access and len(access) == 1:
            way = next(iter(access))
            return (f"{way} is the access, the way the article goes in; "
                    f"closed_by never lists it, and a plan that does is blocked")
        return ""
    field = _FIELD_NAMED.search(text)
    if field:
        val = fn.get(field.group(1))
        if (isinstance(val, list) and len(val) == 3
                and all(isinstance(v, (int, float)) and v > 0 for v in val)):
            return (f"design_intent.function.{field.group(1)} is "
                    f"[{', '.join(f'{v:g}' for v in val)}]")
        return ""
    asks = list(_ASKS_SCREWS.finditer(text))
    if asks and re.search(r"enclosure", text, re.I):
        params = _plan_params(plan)
        box = next((st for st in steps
                    if fusion_actions.step_action(st) == "enclosure"), None)
        if box is None or _box_closure(box, params) != "screws":
            return ""
        read = _enclosure_box(box, params)
        screw = (read["slots"]["screw"] if read else None) or (
            "M" + m.group(1) if (m := _SCREW_SLOT.search(box)) else "M3")
        wanted = {a.group(1).upper() for a in asks if a.group(1)}
        if wanted and wanted != {screw.upper()}:
            return ""
        return (f"the [enclosure] step is closed with screws, at {screw}"
                + (" (the slot's default)" if not _SCREW_SLOT.search(box) else ""))
    return ""


def _corner_radius_agrees(text: str, corner: float) -> bool:
    """No radius named, or the box's own among those named.

    An objection asking for a DIFFERENT radius than the box drew is a real
    claim about the part and stands; one asking for the radius the box
    already has is the false one 20261012_231545 rebuilt for.
    """
    said = [float(a or b) for a, b in _RADIUS_SAID.findall(text)]
    return not said or any(abs(r - corner) <= 0.05 for r in said)


def blocking_texts(findings: list[Finding]) -> list[str]:
    """The findings the harness enforces, as review issues."""
    return [f"{f.code}: {f.text}" for f in findings if f.blocking]
