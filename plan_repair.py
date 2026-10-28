"""Fix, without a model call, the plan defects whose fix is certain.

THE GATE CAUGHT THESE AND THEN PAID A ROUND FOR EACH. Across the 75 logged
runs that reached the design gate, 54 rejected the first plan and 29 spent all
three rounds without a pass; the gate is 30% of all model time, at a measured
113 s per planner call and 90 s per review. A large share of what those rounds
asked for was not a design decision at all but a step in the wrong place:

  * a part filed with [make_component] and then filleted or cut — about 25
    reviewer objections and 9 measured ones, and the latest Pi-case run wrote
    it in two plans running;
  * a fillet after [hinge], which the reviewer asked for in one round and
    against in the next (20261002_071405 did both);
  * the access direction also listed under `closed_by`, because the lid
    "closes" it;
  * a parameters step left unmarked in an otherwise marked plan.

`design_checks` already names each one exactly, so each costs a planner call
and a review to be told what the harness could simply do. This module does
it, in `pipeline.stage_plan`, on every plan the planner returns — so the
reviewer reads a plan without them and the planner's next round starts from
the repaired one.

WHAT IS CERTAIN IS NARROW, and every repair here refuses rather than guesses.
Moving a step changes nothing the step builds; it changes only whether it
CAN run. A repair that would need a judgement — which part a quoted word is,
whether a second fillet is redundant, which direction the article really goes
in — is left to the gate, which still checks the repaired plan in full. It
removes no step.

No model and no Fusion, like `design_checks` whose parsing it shares: a step
PERFORMS its first marker (`fusion_actions.step_action`), and the root-scoped
and material-free action sets are the ones the checks derive from the catalog.
"""

from __future__ import annotations

import copy
import re

import design_checks
import fusion_actions

#: The assembly steps that file, joint or bound parts and build nothing, in the
#: only order they can run: a joint connects COMPONENTS, a limit bounds a joint
#: that exists, a link ties two joints. `unfile_component` is not here — a plan
#: that unfiles is choosing its own order, and this module leaves it alone.
_ASSEMBLY_RANK = {"make_component": 0, "joint": 1, "joint_limit": 2,
                  "motion_link": 3}

#: Actions that file parts themselves. A plan using one has its own finishing
#: rules (`_filing_order_findings` deletes rather than moves after a train), so
#: the filing repair stands aside.
_FILES_ITSELF = {"gear_train", "assemble_gears", "unfile_component"}

_FINISHING = {"fillet_edges", "chamfer_edges"}

#: A word naming the part that shuts an opening rather than a wall that stands
#: across it — the one case where "the access is also closed" has an obvious
#: reading: the article goes in where the lid comes off.
_LID_WORDS = re.compile(r"\b(lid|cover|cap|door|hatch|top plate)\b", re.I)

#: An entry that says the direction is NOT closed: "+Z": "none — the opening
#: faces straight up". The planner listing its own access as open, inside the
#: list of what is closed. A 2026-10-10 baseline (a six-cell AA holder) wrote
#: exactly that, and the gate spent its first two rounds asking for it back.
_OPEN_WORDS = re.compile(r"^\W*(none|nothing|open|n/?a|not closed|left open)\b",
                         re.I)

#: An entry describing the way IN, not a wall across it: "+Z": "the opening
#: for phone insertion; retained by the internal lip" (20261013_191526, two
#: gate rounds). What holds the article there is the retainer, not a closure.
_ACCESS_ENTRY = re.compile(r"\b(?:opening|insert(?:ion|ed|s)?|access|goes\s+in|"
                           r"slides?\s+in|put\s+in|retain(?:ed|s|er)?|lip)\b", re.I)
_WALL_ENTRY = re.compile(r"\b(?:wall|floor|plate|panel|base|face\s+wall)\b", re.I)

#: A step that only declares parameters: it says so, and names nothing it makes.
_PARAMETER_STEP = re.compile(r"\bparameters?\b", re.I)
_BUILDS_SOMETHING = re.compile(
    r"\b(extrude|revolve|sketch|sweep|shell|cut|fillet|chamfer|loft|hole|"
    r"pocket|combine|solid|body|pattern|mirror|join)", re.I)

_NUMBER_PREFIX = re.compile(r"^\s*(\d+)\s*[.)]\s*")

#: "step 4", "steps 8-11", "steps 2, 3 and 5", "step 4a". Each number in the
#: run is remapped on its own, so a range of geometry steps stays a range.
_STEP_REFS = re.compile(
    r"\b([Ss]teps?)(\s+)(\d+(?:[a-z]\b)?(?:\s*(?:-|–|—|to|,|and|&)\s*\d+(?:[a-z]\b)?)*)")


def repair(plan: dict | None,
           requirements: dict | None = None) -> tuple[dict | None, list[str]]:
    """Return *plan* with its certain defects fixed, and one note per fix.

    *requirements* is the spec. No repair reads it now (the ones that did were
    `[fitted_case]`'s, removed with it); it stays so the callers need not
    change. Never mutates *plan*. Returns it unchanged, with no notes, when it
    is not a plan this module can read — a malformed plan is the gate's to report.
    """
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        return plan, []
    if not all(isinstance(s, str) for s in plan["steps"]):
        return plan, []
    fixed = copy.deepcopy(plan)
    notes: list[str] = []
    note = _ascii_minus(fixed)
    if note:
        notes.append(note)
    note = _parameters_from_strings(fixed)
    if note:
        notes.append(note)

    current = list(fixed["steps"])         # the texts, in their current order
    order = list(range(len(current)))      # where each one started
    for reorder in (_finish_before_hinge, _file_last):
        moved, note, rewrites = reorder(current)
        if note:
            for i, text in rewrites.items():
                current[i] = text
            current = [current[i] for i in moved]
            order = [order[i] for i in moved]
            notes.append(note)
    if order != list(range(len(current))):
        _renumber(fixed, order, current)

    for index, line in enumerate(fixed["steps"]):
        marked = _mark_parameters(index, fixed["steps"])
        if marked != line:
            fixed["steps"][index] = marked
            notes.append(f"marked step {index + 1} [user_parameters] — it "
                         f"declares parameters and builds nothing, and every "
                         f"other step in the plan is marked")

    note = _access_not_closed(fixed)
    if note:
        notes.append(note)
    note = _block_at_its_corner(fixed)
    if note:
        notes.append(note)
    return fixed, notes


# ─── Step order ──────────────────────────────────────────────────────────────

def _finish_before_hinge(steps: list[str]) -> tuple[list[int], str, dict]:
    """Move a fillet or chamfer that follows [hinge] to just before it.

    `hinge`'s note says BREAK BOTH PARTS' EDGES FIRST: once the knuckles are on,
    an all-edges fillet has to run round them, which is where the first live
    hinge's lid fillet failed four ways. `_finish_after_hinge_findings` reports
    the order; it stays advisory, so a reviewer could and did ask for it back.

    Moved only when everything between the hinge and the finishing step is
    other finishing or assembly that builds nothing — then the edges it breaks
    are exactly the ones it would have broken, minus the knuckles. Geometry in
    between (a notch cut after the hinge) would leave its edges sharp, and a
    plan that already finishes before its hinge may be finishing twice; both
    are left to the gate.
    """
    actions = [fusion_actions.step_action(s) for s in steps]
    hinge = next((i for i, a in enumerate(actions) if a == "hinge"), None)
    if hinge is None or any(a in _FINISHING for a in actions[:hinge]):
        return list(range(len(steps))), "", {}
    trailing = []
    for i in range(hinge + 1, len(steps)):
        if actions[i] in _FINISHING:
            trailing.append(i)
        elif actions[i] not in _ASSEMBLY_RANK:
            break
    if not trailing:
        return list(range(len(steps))), "", {}
    rest = [i for i in range(len(steps)) if i not in trailing]
    at = rest.index(hinge)
    order = rest[:at] + trailing + rest[at:]
    return order, (
        f"moved the edge finishing ({_numbers(trailing)}) before the [hinge] "
        f"(step {hinge + 1}) — once the knuckles are on, the fillet has to run "
        f"round them, and that is where live hinge builds failed"), {}


def _file_last(steps: list[str]) -> tuple[list[int], str, dict]:
    """Move the filing, joint and limit steps after the last geometry step.

    FILING IS A ONE-WAY DOOR for every geometry action: they find their body in
    the root, and [make_component] moves it out. A plan that files and then
    fillets has written a step that cannot run, and `_filing_order_findings`
    blocks it. Moving the assembly block to the end changes nothing any step
    builds — geometry needs the root, filing only moves bodies already made —
    so the fix is certain wherever the steps say what they do.

    Stands aside when a step filed past is unmarked (prose may itself be
    filing), and for plans with [gear_train], [assemble_gears] or
    [unfile_component], which order their own filing.
    """
    actions = [fusion_actions.step_action(s) for s in steps]
    if _FILES_ITSELF & set(actions):
        return list(range(len(steps))), "", {}
    filing = [i for i, a in enumerate(actions) if a == "make_component"]
    if not filing:
        return list(range(len(steps))), "", {}
    geometry = (design_checks._root_scoped_actions()
                - design_checks._moves_no_material())
    after = [i for i in range(filing[0] + 1, len(steps))
             if actions[i] not in _ASSEMBLY_RANK]
    if not any(actions[i] in geometry for i in after):
        return list(range(len(steps))), "", {}
    if any(actions[i] is None for i in after):
        return list(range(len(steps))), "", {}
    assembly = [i for i, a in enumerate(actions) if a in _ASSEMBLY_RANK]
    rest = [i for i in range(len(steps)) if i not in assembly]
    ordered = sorted(assembly, key=lambda i: (_ASSEMBLY_RANK[actions[i]], i))
    stranded = [i for i in after if actions[i] in geometry]
    rewrites = _bodies_for_parts(steps, actions, stranded)
    return rest + ordered, (
        f"moved the filing and joint steps ({_numbers(assembly)}) after the "
        f"last geometry step — [make_component] takes a body out of the root, "
        f"so step{'s' if len(stranded) > 1 else ''} {_numbers(stranded)} "
        f"could not have reached {'their' if len(stranded) > 1 else 'its'} "
        f"body"), rewrites


#: The part a [make_component] step names: "as component 'P'", "a component
#: named 'P'", "component 'P' from body B". Every logged wording puts it there.
_PART_NAME = re.compile(
    r"\b(?:component|named)\s+(?:named\s+)?['\"`]([A-Za-z_][\w.\-]*)['\"`]")
# A quoted body name starts with a capital. (This pattern was defined twice, and
# the second definition, further down, was always the one in force.)
_QUOTED = re.compile(r"['\"`]([A-Z][\w.\-]*)['\"`]")
_BODY_WORD = re.compile(r"\bbody\s+['\"`]?([A-Za-z_][\w.\-]*)")


def _bodies_for_parts(steps: list[str], actions: list[str | None],
                      stranded: list[int]) -> dict[int, str]:
    """Rewrite a part's name to its body's in the steps moved ahead of filing.

    A plan that fillets after filing usually names what it fillets by the PART
    ("Fillet the outer vertical edges of 'Base'"), and once the step runs
    before the filing that name is not yet anything. Rewritten only when the
    filing step names exactly one body for the part, and only when the part's
    name is quoted nowhere outside the stranded and assembly steps — so a part
    named after its own body ('Lid' filed as 'Lid') is left alone, and so is
    any name some other step already uses for a body.
    """
    body_of: dict[str, str] = {}
    for line, action in zip(steps, actions):
        if action != "make_component":
            continue
        part = _PART_NAME.search(line)
        if not part:
            continue
        bodies = ({w for w in _QUOTED.findall(line) if w != part.group(1)}
                  | set(_BODY_WORD.findall(line)))
        if len(bodies) == 1:
            body_of[part.group(1)] = bodies.pop()
    elsewhere = set()
    for i, (line, action) in enumerate(zip(steps, actions)):
        if i not in stranded and action not in _ASSEMBLY_RANK:
            elsewhere |= set(_QUOTED.findall(line))
    rename = {p: b for p, b in body_of.items() if p != b and p not in elsewhere}
    rewrites = {}
    for i in stranded:
        text = _QUOTED.sub(
            lambda m: m.group(0).replace(m.group(1), rename[m.group(1)])
            if m.group(1) in rename else m.group(0), steps[i])
        if text != steps[i]:
            rewrites[i] = text
    return rewrites


def _numbers(indices: list[int]) -> str:
    return ", ".join(str(i + 1) for i in indices)


def _renumber(plan: dict, order: list[int], steps: list[str],
              alias: dict[int, int] | None = None) -> None:
    """Install *steps* (already in *order*), renumbered, every "step N" following.

    A plan cites its own steps everywhere — `closed_by` names the step that
    builds each wall, a parameter says which step it sizes — and checks read
    those citations, so a step moved without them would leave the plan
    pointing at the wrong one.
    """
    # None in *order* is a step that is new here (`plan_diff` inserts them):
    # it has no old number to be cited by.
    new_of = {old + 1: new + 1 for new, old in enumerate(order)
              if old is not None}
    # A step that was REMOVED is cited as the step that now does its job.
    for gone, kept in (alias or {}).items():
        new_of[gone + 1] = new_of[kept + 1]

    def remap(text: str) -> str:
        def one(match: re.Match) -> str:
            numbers = re.sub(r"\d+", lambda n: str(new_of.get(int(n.group()),
                                                               n.group())),
                             match.group(3))
            return match.group(1) + match.group(2) + numbers
        return _STEP_REFS.sub(one, text)

    renumbered = []
    for position, line in enumerate(steps, start=1):
        prefix = _NUMBER_PREFIX.match(line)
        body = line[prefix.end():] if prefix else line
        head = (line[:prefix.end()].replace(prefix.group(1), str(position), 1)
                if prefix else "")
        renumbered.append(head + remap(body))
    plan["steps"] = renumbered
    plan["design_intent"] = _map_strings(plan.get("design_intent"), remap)
    plan["parameters"] = _map_strings(plan.get("parameters"), remap)


def _map_strings(value, fn):
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]
    return value


# ─── Markers and the function block ──────────────────────────────────────────

def _mark_parameters(index: int, steps: list[str]) -> str:
    """Mark a parameters-only step in a plan that marks every other step.

    The reviewer raised the missing marker in four logged rounds, and
    `_marker_coverage_findings` notes it. Only a step that declares parameters
    and names nothing it builds: the example plan's step 1 also revolves the
    body, and marking that one [user_parameters] would drop the revolve.
    """
    line = steps[index]
    if fusion_actions.step_action(line) is not None:
        return line
    if not _PARAMETER_STEP.search(line) or _BUILDS_SOMETHING.search(line):
        return line
    others = steps[:index] + steps[index + 1:]
    if not others or not all(fusion_actions.step_action(s) for s in others):
        return line
    prefix = _NUMBER_PREFIX.match(line)
    at = prefix.end() if prefix else len(line) - len(line.lstrip())
    return line[:at] + "[user_parameters] " + line[at:]


def _access_not_closed(plan: dict) -> str:
    """Drop the access direction from `closed_by` when a lid is what closes it,
    or when the entry itself says nothing does.

    `_function_findings` blocks a plan whose access is also listed as closed,
    and in every logged case the entry was the lid: "+Z": "the lid (a separate
    part)". That is the article's way in, described as shut — the access is
    right and the entry is the contradiction. Only that shape is repaired: the
    key must be the access direction alone, its text must name a lid, and the
    removal must actually clear the finding. An entry naming a wall ("+Y": "the
    base wall with the slot") may mean the access itself is wrong, which is a
    design question the gate keeps.
    """
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict) or fn.get("mode") != "encloses":
        return ""
    closed_by = fn.get("closed_by")
    access = design_checks._directions(fn.get("access"))
    if not isinstance(closed_by, dict) or len(access) != 1:
        return ""
    keys = [k for k, what in closed_by.items()
            if design_checks._directions(k, lateral=True) == access
            and isinstance(what, str)
            and (_LID_WORDS.search(what) or _OPEN_WORDS.search(what)
                 or (_ACCESS_ENTRY.search(what) and not _WALL_ENTRY.search(what)))]
    if len(keys) != 1:
        return ""
    remaining = {k: v for k, v in closed_by.items() if k != keys[0]}
    still = set()
    for key, what in remaining.items():
        still |= (design_checks._directions(key, lateral=True)
                  | design_checks._directions(what))
    if access & still:
        return ""
    fn["closed_by"] = remaining
    direction = next(iter(access))
    if _LID_WORDS.search(closed_by[keys[0]]):
        return (f"removed {direction} from design_intent.function.closed_by — it "
                f"is the access, where the article goes in once the lid is off, "
                f"and cannot also be listed as closed")
    return (f"removed {direction} from design_intent.function.closed_by — it is "
            f"the access, the way the article goes in, and what holds it there "
            f"is the retainer, not a closure")


# ─── Parameters written as text ──────────────────────────────────────────────

_PARAM_TEXT = re.compile(r"^\s*([A-Za-z_]\w*)\s*[=:]\s*(-?\d+(?:\.\d+)?)\s*(?:mm)?\s*"
                         r"(?:[-—–(,;]\s*(.*?)\)?)?\s*$", re.S)


def _parameters_from_strings(plan: dict) -> str:
    """Read `parameters` written as "name=value" text as the objects they are.

    `parameters` is a list of {name, value_mm}. 20261012_0xxx's planner wrote
    ['outer_length=89', 'outer_width=60', ...]: every check reading the
    plan's numbers, and the case layout for a known board, found none and
    stood aside, and the gate could only say the list could not be read.
    "name=value" (or "name: value mm", with a trailing note) has one reading.
    Anything that is not exactly that is left for the gate.
    """
    raw = plan.get("parameters")
    if not isinstance(raw, list) or not any(isinstance(p, str) for p in raw):
        return ""
    out, read = [], 0
    for item in raw:
        if isinstance(item, str):
            hit = _PARAM_TEXT.match(item)
            if not hit:
                return ""
            entry = {"name": hit.group(1), "value_mm": float(hit.group(2))}
            if hit.group(3):
                entry["description"] = hit.group(3).strip()
            out.append(entry)
            read += 1
        else:
            out.append(item)
    plan["parameters"] = out
    return (f"read {read} parameter{'s' if read != 1 else ''} written as "
            f"\"name=value\" text as {{name, value_mm}}, so every check and the "
            f"builder can use them")


# ─── Characters every reader has to agree on ─────────────────────────────────

#: Dashes that are a minus sign or a hyphen in everything but their code
#: point. The em dash is prose punctuation and stays; the en dash is a minus
#: only where it stands against a number or an axis letter.
_MINUS_LIKE = re.compile("[\u2010\u2011\u2012\u2212]")
_EN_DASH_SIGN = re.compile("\u2013(?=[0-9XYZxyz.])")
#: Spaces that are a space in everything but their code point: no-break,
#: figure, thin and narrow no-break (planners write "44\u202fmm").
_ODD_SPACE = re.compile("[\u00a0\u2007\u2009\u202f]")


def _ascii_minus(plan: dict) -> str:
    """Write every minus sign and hyphen the plan types as '-'.

    23 of the 219 logged plans write a minus or a hyphen as U+2011 (the
    non-breaking hyphen) or U+2212 (the minus sign): "Cut the opening on the
    \u2011Y face ... centre at (\u201120, 0)" (20261011_051812). To every
    regex in `design_checks` that step names no face and has no centre, so
    each check reading it is silently skipped, and the builder copies a
    "\u201120" that is not a number. Nothing about the plan's meaning changes;
    every reader starts agreeing what it says. The planner's own worked
    example taught it: `EXAMPLE_PLAN` wrote "body_height \u2212 one wall", and
    so did two formulas in `FUNCTIONAL_FIT`; all three are '-' now.
    """
    count = 0

    def fix(text: str) -> str:
        nonlocal count
        out, n1 = _MINUS_LIKE.subn("-", text)
        out, n2 = _EN_DASH_SIGN.subn("-", out)
        out, n3 = _ODD_SPACE.subn(" ", out)
        count += n1 + n2 + n3
        return out

    def walk(value):
        if isinstance(value, str):
            return fix(value)
        if isinstance(value, dict):          # `closed_by` is keyed "-Y"
            return {walk(k) if isinstance(k, str) else k: walk(v)
                    for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    for key in ("steps", "parameters", "design_intent"):
        if key in plan:
            plan[key] = walk(plan[key])
    if not count:
        return ""
    return (f"wrote {count} minus sign{'s' if count > 1 else ''}, "
            f"hyphen{'s' if count > 1 else ''} and space{'s' if count > 1 else ''} "
            f"typed as other characters as plain ones, so every check and the "
            f"builder read the same text")

# ─── Where a block stands ────────────────────────────────────────────────────

_CORNER_AT_ORIGIN = re.compile(r"corner\s+at\s+(?:the\s+)?origin|corner\s+at\s+\(\s*0\s*,\s*0",
                               re.I)
_HAS_CENTRE = re.compile(r"\bcent(?:er|re)_?[xy]", re.I)
#: The face a step works on, as a signed axis.
_FACE_OF = {f: re.compile(rf"{re.escape(f)}(?:\s*face)?\b|face\s*[=:]?\s*['\"`]?{re.escape(f)}\b")
            for f in ("-Y", "+Y", "-X", "+X")}
_FEATURE_CENTRE = re.compile(
    r"(?:cent(?:er|re)[ds]?\s*(?:at|=|:)?|\bat)\s*\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*[,)]", re.I)


def _block_at_its_corner(plan: dict) -> str:
    """Centre a base block on its half sizes when its features say its corner
    is at the origin.

    20261012_155437's SD-card holder made a 139.6 x 28.4 block with
    [extrude_rectangle] — which builds it CENTRED on the origin — and cut its
    four pockets "in the top face" at x 18.2, 52.6, 87.0, 121.4 and y 14.2,
    and its finger notches at y 0. Measured from a corner, every one of them
    is on the block; measured from the centre, three pockets are off it and
    every notch is in the wrong place. The four notches failed until the
    build set them aside, and the holder came out with its pockets cut half
    off the block. Here the plan's own numbers say it: every feature centre lies on the block measured from the corner, and
    at least one cannot lie on it measured from the centre.
    """
    steps = plan["steps"]
    params = design_checks._plan_params(plan)
    base = next((i for i, st in enumerate(steps)
                 if fusion_actions.step_action(st) == "extrude_rectangle"
                 and not re.search(r"operation\s*[=:]?\s*['\"`]?(?:cut|join)", st, re.I)),
                None)
    if base is None or _HAS_CENTRE.search(steps[base]):
        return ""
    stated = bool(_CORNER_AT_ORIGIN.search(steps[base]))
    sizes = {}
    # "size holder_width X, holder_depth Y": the axis named after the value.
    axed = re.search(r"([\w.]+)\s*(?:mm\s*)?(?:along\s+|in\s+)?X\b[^Y]*?"
                     r"([\w.]+)\s*(?:mm\s*)?(?:along\s+|in\s+)?Y\b", steps[base])
    for key, k in (("length", 1), ("width", 2)):
        m = re.search(rf"\b{key}(?:_mm)?\s*[=:]?\s*([\w.]+)", steps[base], re.I)
        word = m.group(1) if m else (axed.group(k) if axed else None)
        val = design_checks._plan_value(word, params) if word else None
        if not val:
            return ""
        sizes[key] = (word, val)
    size = {"x": sizes["length"][1], "y": sizes["width"][1]}
    corner = {"x": False, "y": False}
    centre = {"x": False, "y": False}
    eps = 1e-6
    seen = False
    for st in steps[base + 1:]:
        # Only a side-face cut names a face whose coordinate says anything:
        # "the front-face pocket" of a wall plate is its top (20261010_131533).
        face = (next((f for f, pat in _FACE_OF.items() if pat.search(st)), None)
                if fusion_actions.step_action(st) == "face_pocket" else None)
        for m in _FEATURE_CENTRE.finditer(st):
            vals = {"x": design_checks._plan_value(m.group(1), params),
                    "y": design_checks._plan_value(m.group(2), params)}
            if None in vals.values():
                return ""
            seen = True
            for ax, v in vals.items():
                half, full = size[ax] / 2.0, size[ax]
                if v < -eps or v > full + eps:
                    centre[ax] = True        # off the corner-framed block
                    continue
                if face and face[1].lower() == ax:      # a feature ON this axis's face
                    if face[0] == "-" and abs(v) <= eps:
                        corner[ax] = True     # the -face of a cornered block is 0
                    elif face[0] == "+" and abs(v - full) <= eps:
                        corner[ax] = True     # ...its +face is the full size
                    elif abs(abs(v) - half) <= eps:
                        centre[ax] = True     # ...a centred block's are +-half
                elif v > half + eps:
                    corner[ax] = True         # past the centred block's edge
    if not seen and not stated:
        return ""
    # A block that SAYS its corner is at the origin (20261012's upright SD
    # holder: "with one corner at the origin (0,0,0)") is measured from it on
    # both axes, unless a position contradicts it.
    shift = [ax for ax in ("x", "y")
             if (corner[ax] or stated) and not centre[ax]]
    if not shift:
        return ""
    names = {"x": sizes["length"][0], "y": sizes["width"][0]}
    put = ", ".join(f"center_{ax}_mm={names[ax]}/2" for ax in shift)
    end = steps[base].rstrip()
    tail = "." if end.endswith(".") else ""
    steps[base] = (end[:-1] if tail else end) + f", {put}" + tail
    return (f"set {put} on step {base + 1}: the later positions along "
            f"{' and '.join(shift)} are measured from the block's corner, and "
            f"[extrude_rectangle] otherwise builds the block centred on the origin")
