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
in — is left to the gate, which still checks the repaired plan in full. The
one step this module REMOVES is a fillet of corners `[enclosure]` has already
rounded: there is nothing there to fillet, so the step cannot do anything but
fail, and its radius is kept on the box (`_rounded_by_enclosure`).

No model and no Fusion, like `design_checks` whose parsing it shares: a step
PERFORMS its first marker (`fusion_actions.step_action`), and the root-scoped
and material-free action sets are the ones the checks derive from the catalog.
"""

from __future__ import annotations

import copy
import math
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

    *requirements* is the spec, for the one repair that reads it: the
    openings it places are handed to the harness (`_spec_opening_layout`).
    Never mutates *plan*. Returns it unchanged, with no notes, when it is not
    a plan this module can read — a malformed plan is the gate's to report.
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

    note = _box_size_from_parameters(fixed)
    if note:
        notes.append(note)
    note = _cavity_from_pockets(fixed)
    if note:
        notes.append(note)
    note = _lid_is_on_top(fixed)
    if note:
        notes.append(note)
    note = _access_not_closed(fixed)
    if note:
        notes.append(note)
    note = _enclosure_closes_the_rest(fixed)
    if note:
        notes.append(note)
    note = _rounded_by_enclosure(fixed)
    if note:
        notes.append(note)
    note = _box_at_its_corner(fixed)
    if note:
        notes.append(note)
    note = _block_at_its_corner(fixed)
    if note:
        notes.append(note)
    note = _corner_over_wall(fixed)
    if note:
        notes.append(note)
    note = _bodies_named_as_slots(fixed)
    if note:
        notes.append(note)
    note = _closure_from_screw(fixed)
    if note:
        notes.append(note)
    note = _box_round_device(fixed)
    if note:
        notes.append(note)
    note = _board_case_layout(fixed)
    if note:
        notes.append(note)
    note = _fitted_case_from_article(fixed, requirements)
    if note:
        notes.append(note)
    note = _mouth_of_fitted_case(fixed, requirements)
    if note:
        notes.append(note)
    note = _lip_is_the_retainer(fixed)
    if note:
        notes.append(note)
    note = _finished_by_fitted_case(fixed)
    if note:
        notes.append(note)
    note = _spec_opening_layout(fixed, requirements)
    if note:
        notes.append(note)
    _box_rounding_said(fixed)       # last: other repairs append slots to the box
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
_UNMARKED_CUT = re.compile(r"\b(?:cut|pocket|opening|window|cut-?out|hole)\b", re.I)
_QUOTED = re.compile(r"['\"`]([A-Za-z_][\w.\-]*)['\"`]")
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


def _lid_is_on_top(plan: dict) -> str:
    """Point the access of an `[enclosure]` plan at its lid: +Z.

    `[enclosure]` stands the lid on the base's rim, so the article goes in
    from above. 20261012_0xxx's planner wrote access "-Z (lid removal)" and
    then listed -Z as closed by the floor: the gate blocked it, as it should,
    for a direction both open and shut, and a replan was spent on a word.
    When the access names the lid and points anywhere but up, it is +Z.
    """
    if not any(fusion_actions.step_action(st) == "enclosure" for st in plan["steps"]):
        return ""
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict) or not isinstance(fn.get("access"), str):
        return ""
    access = fn["access"]
    if not _LID_WORDS.search(access) or design_checks._directions(access) == {"+Z"}:
        return ""
    was = access
    fn["access"] = re.sub(r"[+-]\s*[XYZ]\b", "+Z", access, count=1, flags=re.I) \
        if re.search(r"[+-]\s*[XYZ]\b", access, re.I) else f"+Z ({access})"
    return (f"set design_intent.function.access to {fn['access']!r} (was {was!r}): "
            f"[enclosure] stands the lid on the rim, so the way in is up")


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


# ─── What [enclosure] already built ──────────────────────────────────────────

_VERTICAL = re.compile(r"\bvertical\b|outer_vertical", re.I)
_OUTSIDE = re.compile(r"\b(?:outer|outside|external|exterior)\b|outer_vertical", re.I)
_OTHER_EDGES = re.compile(r"\b(?:inner|inside|internal|interior|top|bottom|rim|"
                          r"horizontal|all edges|every edge|lip|opening|slot|"
                          r"hole|port|pocket|notch)\b|where\s*=(?!\s*[\x22\x27`]?outer_vertical)",
                          re.I)
_RADIUS = re.compile(r"\b(?:radius|r)\s*[=:]?\s*(\d+(?:\.\d+)?|[A-Za-z_]\w*)", re.I)
_NAMED = re.compile(r"['\"`]([A-Za-z_][\w.\-]*)['\"`]|\b([A-Za-z]+_body)\b")
_WALL_SLOT = re.compile(r"\bwall(?:_mm|\s+thickness)?\s*[=:]?\s*['\"`]?([\w.]+)", re.I)
_CORNER_SLOT = re.compile(r"\bcorner_r(?:_mm)?\s*[=:]?\s*['\"`]?([\w.]+)", re.I)


def _rounded_by_enclosure(plan: dict) -> str:
    """Drop a fillet of the box's outer vertical edges; [enclosure] made them.

    `[enclosure]` builds the base and the lid on ONE rounded footprint, its
    four vertical outside corners at `corner_r_mm` (default 3). Every one of
    the 21 logged plans that used it then filleted "all outer vertical edges
    of the base and lid" anyway. There is nothing left there to fillet: the
    kernel answers "There are no suitable edges for chamfer or fillet", and
    20261011_041913 spent nine builder turns stepping the radius down to
    0.1 mm before giving up on it. The corners the step asks for are already
    there, so the step is removed and its radius goes to `corner_r_mm` when
    the box did not state one. That changes how round the corners are
    — to what the plan asked for — and nothing else.

    Narrow on purpose. Only a fillet step whose every word is about the box's
    own outer vertical edges: one that also names a top, a bottom, an inner
    edge, a rim, an opening or any body the box did not make is left alone,
    and so is one before the box exists. The one exception is a step that
    lists its edges as clauses each with its own radius: the corner clause
    comes out and the rest of the step stays (`_without_box_corners`).
    """
    steps = plan["steps"]
    box = next((i for i, s in enumerate(steps)
                if fusion_actions.step_action(s) == "enclosure"), None)
    if box is None:
        return ""
    names = {"base", "lid", "base_body", "lid_body"}
    for slot in ("base_body", "lid_body"):
        hit = re.search(rf"\b{slot}\s*[=:]\s*['\"`]?([\w.\-]+)", steps[box], re.I)
        if hit:
            names.add(hit.group(1).lower())
    drop: list[int] = []
    trimmed: dict[int, str] = {}
    radius: str | None = None
    for i, step in enumerate(steps):
        if i <= box or fusion_actions.step_action(step) != "fillet_edges":
            continue
        body = _NUMBER_PREFIX.sub("", step, count=1).replace("[fillet_edges]", " ")
        if _box_corners_only(body, names):
            drop.append(i)
            corner = body
        else:
            kept, corner = _without_box_corners(body, names)
            if not kept:
                continue
            lead = step[:len(step) - len(step.lstrip())]
            prefix = re.match(r"\s*(?:\d+[.)]\s*)?(?:\[fillet_edges\]\s*)?",
                              step[len(lead):]).group(0)
            trimmed[i] = lead + prefix + kept
        hit = _RADIUS.search(corner)
        if hit and radius is None:
            radius = hit.group(1)
    if not drop and not trimmed:
        return ""
    stated = _CORNER_SLOT.search(steps[box])
    set_radius = ""
    sharp = bool(stated) and re.fullmatch(r"0+(?:\.0*)?", stated.group(1)) is not None
    # THE RADIUS GOES ON THE BOX ONLY WHERE THE BOX CAN TAKE IT. A rounded box
    # is shelled by its wall, and a corner radius over 0 and no more than the
    # wall leaves the hollow nothing to round: the kernel cannot build it
    # (`enclosure_layout` refuses it). 20261011_135349 was handed corner_r
    # 0.8 on a 0.8 wall by this repair and its box never got built.
    table = {design_checks._dim_name(str(p.get("name"))): p.get("value_mm")
             for p in (plan.get("parameters") or []) if isinstance(p, dict)
             and p.get("name") is not None}
    wall_hit = _WALL_SLOT.search(steps[box])
    # "shell it with wall_thick" (20261011_191256): the word is the start of
    # a parameter's name, and the name is the value.
    wall_name = wall_hit and ("wall" + wall_hit.group(1)
                              if wall_hit.group(1).startswith("_")
                              else wall_hit.group(1))
    wall = (design_checks._eval_coord(wall_name, table)
            if wall_hit else None) or 2.0
    value = design_checks._eval_coord(radius, table) if radius else None
    fits = value is not None and value > wall
    if sharp and not fits:
        return ""          # the corners are square, and this fillet is real
    if radius and fits and (not stated or sharp):
        line = steps[box]
        if stated:
            line = line[:stated.start(1)] + radius + line[stated.end(1):]
        else:
            end = line.rstrip().rstrip(";,")
            tail = "." if end.endswith(".") else ""
            line = (end[:-1] if tail else end) + f", corner_r_mm={radius}" + tail
        steps[box] = line
        set_radius = f" and set corner_r_mm={radius} on it"
    for i, line in trimmed.items():
        steps[i] = line
    what = []
    if drop:
        what.append(f"removed step{'s' if len(drop) > 1 else ''} {_numbers(drop)}")
    if trimmed:
        what.append(f"took the outer vertical edges out of step"
                    f"{'s' if len(trimmed) > 1 else ''} {_numbers(sorted(trimmed))}")
    kept = [i for i in range(len(steps)) if i not in drop]
    _renumber(plan, kept, [steps[i] for i in kept],
              alias={i: box for i in drop})
    return (f"{' and '.join(what)} — "
            f"[enclosure] (step {box + 1}) already rounds the box's four "
            f"vertical outside corners at corner_r_mm, so there is no edge left "
            f"there to fillet{set_radius}")


_ROUNDING_SAID = "the plan's finish for its four upright outside corners"


def _box_rounding_said(plan: dict) -> str:
    """Say in a rounded box's step, and in the intent, that it rounds its corners.

    A gate reviewer asked for "R2 fillets on all outer vertical corners" on
    plan after plan whose `[enclosure]` already rounds them — 9 of 32 logged
    finishing objections. When the repair removed such a fillet it said so
    (20261012_155437); when the planner never wrote one, as 20261012_151808
    and _155437 did not, nothing told the reviewer, and it asked anyway. So
    every box that rounds its corners says it, at the radius it builds, and
    a box stated square (corner_r 0) says nothing.
    """
    steps = plan["steps"]
    box = next((i for i, st in enumerate(steps)
                if fusion_actions.step_action(st) == "enclosure"), None)
    if box is None or _ROUNDING_SAID in steps[box]:
        return ""
    now = _CORNER_SLOT.search(steps[box])
    # "corner_r_mm=3." ends its sentence, and "corner_r_mm=corner_r_mm" names
    # a parameter: written as read, the reviewer was told of "3. mm" and
    # "corner_r_mm. mm" corners (20261012_212825, _231545). The number.
    said = now.group(1).rstrip(".") if now else "3"
    value = design_checks._plan_value(said, design_checks._plan_params(plan))
    built_r = f"{value:g}" if value is not None else said
    if re.fullmatch(r"0+(?:\.0*)?", built_r):
        return ""
    steps[box] = (steps[box].rstrip() + f" The box's own {built_r} mm rounded "
                  f"corners are {_ROUNDING_SAID}.")
    intent = plan.get("design_intent")
    if isinstance(intent, dict) and isinstance(intent.get("finishing"), str) \
            and "rounds its own upright corners" not in intent["finishing"]:
        intent["finishing"] = (intent["finishing"].rstrip().rstrip(".")
                               + f". The box step rounds its own upright corners "
                               f"at {built_r} mm.")
    return ""


def _enclosure_closes_the_rest(plan: dict) -> str:
    """List as closed every direction an `[enclosure]` box closes and the plan left out.

    20261012_155437's Pi 5 case listed -Z, +X, -Y and +Y under closed_by and
    left -X out, and the gate spent a round on "the Raspberry Pi 5 can leave
    by -X". `[enclosure]` builds a floor and four walls whatever the plan
    lists; a port opening in one does not let the article out. So for an
    enclosing plan built on one, a direction other than the access (and a
    through axis) that closed_by does not cover is closed by the box.
    """
    steps = plan["steps"]
    box = next((i for i, st in enumerate(steps)
                if fusion_actions.step_action(st) == "enclosure"), None)
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if box is None or not isinstance(fn, dict):
        return ""
    if str(fn.get("mode") or "").strip().lower() != "encloses":
        return ""
    closed_by = fn.get("closed_by")
    if not isinstance(closed_by, dict):
        return ""
    access = design_checks._directions(fn.get("access"))
    if len(access) != 1:
        return ""
    closed = set()
    for key, what in closed_by.items():
        closed |= design_checks._directions(key, lateral=True) | design_checks._directions(what)
    axis = design_checks._through_axis(fn.get("through"))
    exempt = {f"+{axis}", f"-{axis}"} if axis else set()
    missing = [d for d in design_checks._ALL_DIRECTIONS
               if d not in closed and d not in access and d not in exempt]
    if not missing:
        return ""
    for d in missing:
        closed_by[d] = (f"the [enclosure] box's {'floor' if d == '-Z' else 'wall'} "
                        f"(step {box + 1})")
    return (f"listed {', '.join(missing)} under design_intent.function.closed_by — "
            f"the [enclosure] box (step {box + 1}) closes {'it' if len(missing) == 1 else 'them'}, "
            f"and the plan left {'it' if len(missing) == 1 else 'them'} out")


def _corner_over_wall(plan: dict) -> str:
    """Raise a box's corner radius that its wall leaves no room for.

    `enclosure_layout` refuses a corner radius over 0 and no more than the
    wall: the shell leaves the hollow's inside corners nothing to round, and
    the kernel cannot build it. 20261011_214700 wrote "wall=wall_thickness
    (2) ... corner_r=2", so its box could not be made at all — and every
    check that reads the box through `enclosure_layout` went quiet on it.
    The radius goes to just over the wall: one millimetre more, the action's
    own default for its default wall.
    """
    steps = plan["steps"]
    box = next((i for i, s in enumerate(steps)
                if fusion_actions.step_action(s) == "enclosure"), None)
    if box is None:
        return ""
    stated = _CORNER_SLOT.search(steps[box])
    if not stated:
        return ""
    table = {design_checks._dim_name(str(p.get("name"))): p.get("value_mm")
             for p in (plan.get("parameters") or []) if isinstance(p, dict)
             and p.get("name") is not None}
    radius = design_checks._eval_coord(stated.group(1).rstrip(".,;"), table)
    wall_hit = _WALL_SLOT.search(steps[box])
    wall_name = wall_hit and ("wall" + wall_hit.group(1)
                              if wall_hit.group(1).startswith("_")
                              else wall_hit.group(1))
    wall = (design_checks._eval_coord(wall_name, table)
            if wall_hit else None) or 2.0
    if radius is None or not 0 < radius <= wall:
        return ""
    new = f"{wall + 1:g}"
    end = stated.start(1) + len(stated.group(1).rstrip(".,;"))
    steps[box] = steps[box][:stated.start(1)] + new + steps[box][end:]
    return (f"set corner_r_mm={new} on step {box + 1}: a corner radius of "
            f"{radius:g} is no more than the {wall:g} mm wall, which leaves the "
            f"hollow's inside corners nothing to round, and the box cannot be "
            f"built")


def _box_corners_only(text: str, names: set[str]) -> bool:
    """Whether every word of a fillet is about the box's outer vertical edges."""
    if not (_VERTICAL.search(text) and _OUTSIDE.search(text)):
        return False
    if _OTHER_EDGES.search(text):
        return False
    # A quoted slot value ("where='outer_vertical'") is not a body.
    unslotted = re.sub(r"\bwhere\s*=\s*[\x22\x27`]?\w+[\x22\x27`]?", " ", text)
    named = {(a or b).lower() for a, b in _NAMED.findall(unslotted)}
    return not named - names


_CLAUSE_BREAK = re.compile(r"\s*(?:;|,)\s*(?:and\s+)?")


def _without_box_corners(text: str, names: set[str]) -> tuple[str, str]:
    """A fillet that ALSO asks for the box's corners, without them.

    20261011_191256: "Fillet the outer vertical edges of Base and Lid with
    radius fillet_R2, and the lid's top outer edges with radius fillet_R1".
    The whole step is not about the corners, so it was left alone, and the
    builder kept failing the corner half and with it the lid's top edges.
    Split only where every clause carries its own radius, so "the outer
    vertical and top edges at R2" — one radius over both — is never split.
    Returns the step's text without the corner clauses and the corner clauses
    themselves, or ("", "") when it cannot be split that way.
    """
    clauses = [c.strip().rstrip(".") for c in _CLAUSE_BREAK.split(text.strip())]
    clauses = [c for c in clauses if c]
    if len(clauses) < 2 or not all(_RADIUS.search(c) for c in clauses):
        return "", ""
    corner = [c for c in clauses if _box_corners_only(c, names)]
    rest = [c for c in clauses if c not in corner]
    if not corner or not rest:
        return "", ""
    rest[0] = re.sub(r"^(?:also\s+)?fillet\s+", "", rest[0], flags=re.I)
    return "Fillet " + ", and ".join(rest) + ".", "; ".join(corner)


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
# ─── Where the box stands ────────────────────────────────────────────────────

_CORNER_AT_ORIGIN = re.compile(r"corner\s+at\s+(?:the\s+)?origin|corner\s+at\s+\(\s*0\s*,\s*0",
                               re.I)
_HAS_CENTRE = re.compile(r"\bcent(?:er|re)_?[xy]", re.I)
_BOX_SIDES = (
    re.compile(r"\brectangle\s+([\w.]+)\s+(?:by|x|×)\s+([\w.]+)", re.I),
    re.compile(r"\blength(?:_mm)?\s*[=:]?\s*([\w.]+).*?\bwidth(?:_mm)?\s*[=:]?\s*([\w.]+)",
               re.I | re.S),
)


def _box_at_its_corner(plan: dict) -> str:
    """Give `[enclosure]` the centre that puts its corner where the plan says.

    `[enclosure]` stands the box centred on `center_x_mm`, `center_y_mm`
    (default 0, 0). 20261011_191256 wrote "extrude a rectangle outer_length_x
    by outer_width_y ... with one corner at origin (0,0,0)" and gave every
    later position from that corner: standoffs at (9.1, 9.1), openings at
    x = outer_length_x. The box was built centred, so the standoffs landed
    half outside it as loose bodies and an opening went on the wrong wall.
    The plan states its frame, so the centre follows: half the box's length
    and width, written in the plan's own parameter names.
    """
    steps = plan["steps"]
    for i, step in enumerate(steps):
        if fusion_actions.step_action(step) != "enclosure":
            continue
        if not _CORNER_AT_ORIGIN.search(step) or _HAS_CENTRE.search(step):
            return ""
        sides = next((m for m in (rx.search(step) for rx in _BOX_SIDES) if m), None)
        if not sides:
            return ""
        length, width = sides.group(1), sides.group(2)
        end = step.rstrip()
        tail = "." if end.endswith(".") else ""
        steps[i] = ((end[:-1] if tail else end)
                    + f", center_x_mm={length}/2, center_y_mm={width}/2" + tail)
        return (f"set center_x_mm={length}/2, center_y_mm={width}/2 on step "
                f"{i + 1}: it puts the box's corner at the origin, and "
                f"[enclosure] otherwise builds the box centred there")
    return ""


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
    off the block. `_box_at_its_corner` does this for `[enclosure]` when the
    plan SAYS its corner is at the origin; here the plan's own numbers say
    it: every feature centre lies on the block measured from the corner, and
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
    if any(fusion_actions.step_action(st) == "enclosure" for st in steps):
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


# ─── Room for the device ─────────────────────────────────────────────────────

def _bodies_named_as_slots(plan: dict) -> str:
    """Name the box's bodies what the plan calls them, when it calls them by
    their SLOT names.

    20261012's AA-cell holder wrote "[enclosure] ... -> base_body, lid_body"
    and then "Cut 'LidInner' from 'lid_body'": the box was built as 'Base'
    and 'Lid' (the slots' defaults), and every step naming 'lid_body' or
    'base_body' was refused — "combine needs two EXISTING bodies". A quoted
    slot name in a later step of an `[enclosure]` plan can only mean the
    box's own body, so the box step is given those names.
    """
    steps = plan["steps"]
    box = next((i for i, st in enumerate(steps)
                if fusion_actions.step_action(st) == "enclosure"), None)
    if box is None:
        return ""
    later = " ".join(steps[box + 1:])
    named = []
    for slot in ("base_body", "lid_body"):
        if re.search(rf"\b{slot}\s*[=:]", steps[box], re.I):
            continue                          # the step names it already
        if re.search(rf"['\"`]{slot}['\"`]", later):
            named.append(slot)
    if not named:
        return ""
    end = steps[box].rstrip()
    tail = "." if end.endswith(".") else ""
    steps[box] = ((end[:-1] if tail else end)
                  + "".join(f", {slot}='{slot}'" for slot in named) + tail)
    return (f"set {', '.join(f'{n}={n!r}' for n in named)} on step {box + 1}: "
            f"later steps call the box's bodies by those names, and the box "
            f"would otherwise build them as 'Base' and 'Lid'")


def _closure_from_screw(plan: dict) -> str:
    """Write a box step's closure as the slot, when it says it some other way.

    20261012_0xxx wrote "[enclosure] ... screw=M3 base_body=BaseBody" and no
    closure: the gate blocked it ("closure unstated, and the user asked for
    the lid to be screwed down"), when the step itself already said which
    screw. A screw size means screws.

    Both 2026-10-12 Pi 5 runs (212825, 231545) said it in words instead —
    "Build base and lid with screw closure ... closure set to screws" — and
    their reviewers asked, round after round, for the closure=screws the
    step already meant. `design_checks.closure_said` reads every way a plan
    has written it; the slot written here is what the builder is handed.
    """
    steps = plan["steps"]
    box = next((i for i, st in enumerate(steps)
                if fusion_actions.step_action(st) == "enclosure"), None)
    if box is None or _CLOSURE_AS_SLOT.search(steps[box]):
        return ""
    closure = design_checks.closure_said(steps[box])
    if closure is None:
        return ""
    end = steps[box].rstrip()
    tail = "." if end.endswith(".") else ""
    steps[box] = (end[:-1] if tail else end) + f", closure={closure}" + tail
    if not re.search(r"\bclosure\b", end, re.I):
        return (f"set closure=screws on step {box + 1}: it names the screw the "
                f"lid is held by, and states no closure")
    return (f"set closure={closure} on step {box + 1}: the step says so in "
            f"words, and the builder is handed the slot")


#: A closure already written as the slot: closure=screws, closure: lip.
_CLOSURE_AS_SLOT = re.compile(
    r"\bclosure\s*[=:]\s*[\x22\x27`]?(?:plain|lip|screws)\b", re.I)


#: A parameter that is plainly the box's outer size along one axis.
_OUTER_SIZE = r"^(?:external|outer|overall|case|box|enclosure|total)_{axis}(?:_mm)?$"


def _box_size_from_parameters(plan: dict) -> str:
    """Name in an `[enclosure]` step the size parameters it never names.

    20261012_150254, a Pi 4 case: the first plan followed the spec — one
    `[enclosure]` step, no posts or ports of its own — and declared
    external_length, external_width and external_height, but its box step
    said only "hollowed open at the top with wall_thickness ... closure
    screws". With no size in it the box read as nothing, so the board was
    never laid out and no box check ran. Only when the step names no size
    slot at all and exactly one parameter per axis is plainly the box's outer
    size; kept only if the box then reads.
    """
    steps = plan["steps"]
    box = next((i for i, st in enumerate(steps)
                if fusion_actions.step_action(st) == "enclosure"), None)
    if box is None:
        return ""
    params = design_checks._plan_params(plan)
    if design_checks._enclosure_box(steps[box], params) is not None:
        return ""
    if re.search(r"\b(?:length|width|height)(?:_mm)?\s*[=:]", steps[box], re.I):
        return ""
    names = {}
    for key in ("length", "width", "height"):
        hits = [n for n in params if re.match(_OUTER_SIZE.format(axis=key), n, re.I)]
        if len(hits) != 1:
            return ""
        names[key] = hits[0]
    marker = steps[box].find("[enclosure]") + len("[enclosure]")
    trial = (steps[box][:marker]
             + f" length_mm={names['length']}, width_mm={names['width']}, "
               f"height_mm={names['height']};" + steps[box][marker:])
    if design_checks._enclosure_box(trial, params) is None:
        return ""
    steps[box] = trial
    return (f"named the box's size in step {box + 1}: length_mm={names['length']}, "
            f"width_mm={names['width']}, height_mm={names['height']} — the plan "
            f"declared them and the [enclosure] step never said which they were")


def _cavity_from_pockets(plan: dict) -> str:
    """State the cavity a plan's own identical pockets cut, when it gives none.

    20261013's SD-card holder cut four pockets, each "length pocket_length,
    width pocket_width, depth pocket_depth", and gave `function.cavity_mm`
    nothing: the gate spent a round asking for "the space it sits in". The
    pockets say it — length along X, width along Y, depth down Z, the part's
    own axes — so when every `[cut_pocket]` states the same three, they are
    the cavity.
    """
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict) or design_checks._three_dims(fn.get("cavity_mm")):
        return ""
    if not (fn.get("article_mm") or fn.get("holds")):
        return ""
    # A box's cavity is its inside, not a pocket in its floor: a Pi 5 case's
    # 0.8 mm board recess is not where the board's 17.6 mm goes.
    if any(fusion_actions.step_action(st) in ("enclosure", "shell_body")
           for st in plan["steps"]):
        return ""
    params = design_checks._plan_params(plan)
    sizes = set()
    for st in plan["steps"]:
        if fusion_actions.step_action(st) != "cut_pocket":
            continue
        got = []
        for key in ("length", "width", "depth"):
            m = re.search(rf"\b{key}(?:_mm)?\s*[=:]?\s*([\w.]+)", st, re.I)
            val = design_checks._plan_value(m.group(1), params) if m else None
            if not val:
                return ""
            got.append(round(val, 3))
        sizes.add(tuple(got))
    if len(sizes) != 1:
        return ""
    cav = list(sizes.pop())
    art = design_checks._three_dims(fn.get("article_mm"))
    if art and any(c < a - 0.01 for c, a in zip(sorted(cav)[:2], sorted(art)[:2])):
        return ""        # a pocket the article cannot sit in is not its cavity
    fn["cavity_mm"] = cav
    return (f"set design_intent.function.cavity_mm to {cav} — every pocket the "
            f"plan cuts is {cav[0]:g} x {cav[1]:g} x {cav[2]:g} mm, and the "
            f"function stated no cavity")


def _set_box_slot(plan: dict, key: str, value: float) -> str | None:
    """Set the `[enclosure]` step's *key* (length, width, height) to *value*.

    Through the parameter the step names, or the number it writes; None when
    it is an expression this cannot rewrite. Returns what it did.
    """
    steps = plan["steps"]
    box = next(i for i, st in enumerate(steps)
               if fusion_actions.step_action(st) == "enclosure")
    hit = next((m for m in re.finditer(
        rf"\b{key}(?:_mm)?\s*[=:]?\s*[\x22\x27`]?([\w.]+)", steps[box], re.I)
        if not m.group(1).startswith("_")), None)
    if hit is None:
        # "length_mm, width_mm, height_mm" naming parameters called exactly
        # that (20261012_142145): the parameter is the slot's value.
        word = next((n for n in (f"{key}_mm", key)
                     if any(isinstance(p, dict) and str(p.get("name")) == n
                            for p in plan.get("parameters") or [])
                     and re.search(rf"(?<![\w]){n}(?![\w])", steps[box])), None)
        if word is None:
            return None
    else:
        word = hit.group(1)
    named = [p for p in plan.get("parameters") or []
             if isinstance(p, dict) and str(p.get("name")) == word]
    if named:
        named[0]["value_mm"] = value
        return f"set {word} to {value:g}"
    if re.fullmatch(r"\d+(?:\.\d+)?", word):
        steps[box] = steps[box][:hit.start(1)] + f"{value:g}" + steps[box][hit.end(1):]
        return f"set the box's {key} to {value:g}"
    return None


def _box_round_device(plan: dict) -> str:
    """Grow a screwed box whose corner bosses the device it holds runs into.

    `[enclosure]` with closure screws stands a boss in each inside corner. A
    box sized as "the device plus the walls" — how every Pi 5 spec has sized
    it — leaves the device's corners inside those bosses, and it cannot go
    in. The gate said so, with the size that clears ("Make the box at least
    101 long"), and 20261012_003449's planner kept its 93 x 61 box through
    two replans: the spec had given it the number. The size is arithmetic
    (`design_checks.device_boss_clash`), so the box grows to it — along the
    side that needs less — through the parameter the box step names, or the
    number it writes; anything else is left to the gate.
    """
    clash = design_checks.device_boss_clash(plan)
    if not clash or not clash["hit"]:
        return ""
    sl = clash["slots"]
    grow = [("length", clash["need_length"] - sl["length_mm"], clash["need_length"]),
            ("width", clash["need_width"] - sl["width_mm"], clash["need_width"])]
    key, _more, need = min((g for g in grow if g[1] > 0), key=lambda g: g[1],
                           default=(None, 0, 0))
    if key is None:
        return ""
    value = math.ceil(need)
    trial = copy.deepcopy(plan)
    how = _set_box_slot(trial, key, value)
    if how is None:
        return ""
    after = design_checks.device_boss_clash(trial)
    if after is None or after["hit"]:
        return ""
    _follow_walls(trial["steps"], sl, after["slots"], float(sl.get("wall_mm") or 2.0))
    plan.clear()
    plan.update(trial)
    return (f"{how} (was {sl[key + '_mm']:g}): the {clash['foot'][0]:g} x "
            f"{clash['foot'][1]:g} device ran into the screw bosses in the "
            f"box's corners, and could not have gone in")


def _follow_walls(steps: list[str], old: dict, new: dict, wall: float,
                  skip: set[int] = frozenset()) -> None:
    """Move each side opening that stood on a wall the box's growth moved.

    An opening the plan centres on the old wall plane (within a wall) and
    gives as a plain number is moved to the new plane; anything else is left
    to the gate's own face check.
    """
    for i, st in enumerate(steps):
        if i in skip or fusion_actions.step_action(st) not in ("face_pocket", "slot_cut"):
            continue
        face = design_checks._OPENING_FACE.search(st)
        tup = design_checks._CENTRE_TUPLE.search(st)
        if not face or not tup:
            continue
        word = next(g for g in face.groups() if g).lower()
        key = design_checks._FACE_AXIS.get(word, word)
        parts = design_checks._top_level_split(tup.group(1))
        axis = 0 if key[1] == "x" else 1
        if len(parts) != 3 or not re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", parts[axis]):
            continue
        sign = 1 if key[0] == "+" else -1
        span = ("length_mm", "width_mm")[axis]
        centre = ("center_x_mm", "center_y_mm")[axis]
        was = float(old[centre]) + sign * float(old[span]) / 2.0
        now = float(new[centre]) + sign * float(new[span]) / 2.0
        if abs(float(parts[axis]) - was) <= wall and abs(now - was) > 1e-6:
            parts[axis] = f" {now:g}" if axis else f"{now:g}"
            steps[i] = st[:tup.start(1)] + ",".join(parts) + st[tup.end(1):]


# ─── A known board's case, laid out from its drawing ─────────────────────────

#: Said on each laid-out step: the builder need not build it.
HARNESS_BUILT = " (The harness builds this step once the box exists.)"
#: The board's posts: how tall and how thick, unless the plan says.
BOARD_POST_MM = 3.0
BOARD_POST_DIA_MM = 6.0
#: Room left round a laid-out port opening and the box's corner bosses.
_PORT_CLEARANCE_MM = 0.5
#: An opening for something on the board: replaced by the laid-out ones.
_BOARD_PORT = re.compile(r"usb|hdmi|ethernet|rj-?45|\blan\b|power|header|gpio|"
                         r"\bports?\b|connector|\bjack\b|micro-?sd|\bsd\b", re.I)
#: What holds the board: replaced by the laid-out posts.
_MOUNT_WORDS = re.compile(r"stand[- ]?offs?|\bposts?\b|\bmount(?:ing)?\s+holes?\b|"
                          r"\bpilot\b|standoffrod", re.I)


def _board_case_layout(plan: dict) -> str:
    """Lay out the posts and port openings of a case for a board in the table.

    Nine live Pi 5 cases on record, one problem in every one of them: the
    planner had to turn a published drawing into coordinates in its own box,
    and never managed all of it in one plan — posts off the holes, ports in
    the wrong wall, beside their connectors, below them, through the rim,
    into the corner bosses, or measured from a corner of a box built round
    its centre. Every number is in `design_knowledge.BOARDS` and
    `CONNECTORS`, and `enclosure_layout` gives the box, so the harness lays
    the case out itself, around the planner's own `[enclosure]`:

    * the box grows, where it must, to clear the corner bosses from the
      board's corners and from every opening, and to be tall enough for the
      tallest connector below the rim;
    * the board lies centred, along the box's length, on posts under its own
      holes, each with a pilot for its screw;
    * every edge connector gets an opening through its wall, at the drawing's
      place along it and centred on the connector's height, sized from
      `CONNECTORS`; a header gets its slot through the lid.

    The planner's own posts, mounting holes and port openings are replaced;
    everything else it planned stays. Only for a board whose drawing gives
    its ports' places (`Board.ports` with an `along`), a screwed or plain
    `[enclosure]` along X, and a box `enclosure_layout` can build.
    """
    from agents.design_knowledge import BOARD_THICKNESS_MM, CONNECTORS, board_named
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict):
        return ""
    board = board_named(str(fn.get("holds") or ""), str(intent.get("archetype") or ""))
    if board is None or not board.ports or any(a is None for _p, _e, a in board.ports):
        return ""
    steps = plan["steps"]
    box_i = next((i for i, st in enumerate(steps)
                  if fusion_actions.step_action(st) == "enclosure"), None)
    if box_i is None:
        return ""
    params = design_checks._plan_params(plan)
    box = design_checks._enclosure_box(steps[box_i], params)
    if not box or box["slots"]["length_mm"] < box["slots"]["width_mm"]:
        return ""
    sl = box["slots"]
    wall, lid = float(sl["wall_mm"]), float(sl["lid_mm"])
    half_l, half_w = board.size_mm[0] / 2.0, board.size_mm[1] / 2.0
    # Which way round: the planner's own USB/Ethernet wall, if it named one.
    flip = any(fusion_actions.step_action(st) in ("face_pocket", "slot_cut")
               and re.search(r"\bface\s*[=:]?\s*[\x22\x27`]?-X\b|\b-X\s+(?:face|wall)",
                             st, re.I)
               and re.search(r"usb-?a|rj45|ethernet", st, re.I) for st in steps)
    sgn = -1.0 if flip else 1.0

    def con_for(port: str):
        name = "USB-A stacked pair" if port == "USB-A" and "stacked" in board.edges else port
        return CONNECTORS.get(name), name

    # The openings, in the board's frame: (connector, edge, along, w, h, above).
    ports = []
    for port, edge, along in board.ports:
        con, name = con_for(port)
        if con is None:
            return ""
        ports.append((name, edge, along, con.size_mm[0], con.size_mm[1],
                      con.above_board_mm))
    # The plan's own post height where it is one a board can stand on (a
    # live plan gave 0.4 mm); the table's otherwise.
    post_h = next((v for k, v in params.items()
                   if re.search(r"stand[_-]?off.*(?:height|_h$)", k, re.I)
                   and 2.0 <= v <= 8.0), BOARD_POST_MM)
    board_top = wall + post_h + BOARD_THICKNESS_MM
    tallest = max(board_top + above / 2.0 + (h + _PORT_CLEARANCE_MM) / 2.0
                  for *_r, h, above in ports)

    # The box that clears: boss circles off the board's corners and every
    # opening, a rim above the tallest opening.
    screwed = "boss_dia" in box
    r = (box["boss_dia"] / 2.0 + design_checks.DEVICE_BOSS_CLEARANCE_MM
         if screwed else 0.0)
    inset = box.get("inset", 0.0)
    cut = _PORT_CLEARANCE_MM / 2.0       # each opening is cut this much wider a side
    span_x = max([half_l] + [abs(along - half_l) + w / 2.0 + cut
                             for _n, e, along, w, _h, _a in ports if e[1] == "y"])
    span_y = max([abs(along - half_w) + w / 2.0 + cut
                  for _n, e, along, w, _h, _a in ports if e[1] == "x"] or [0.0])
    need = {"length": math.ceil(2 * (span_x + r + inset)),
            "width": math.ceil(2 * max(span_y + r + inset, half_w + wall + 0.2)),
            "height": math.ceil(tallest + wall + lid)}
    trial = copy.deepcopy(plan)
    grown = []
    for key in ("length", "width", "height"):
        if need[key] > sl[key + "_mm"] + 1e-6:
            how = _set_box_slot(trial, key, need[key])
            if how is None:
                return ""
            grown.append(f"{how} (was {sl[key + '_mm']:g})")
    tsteps = trial["steps"]
    old_sl = sl
    box = design_checks._enclosure_box(tsteps[box_i], design_checks._plan_params(trial))
    if not box:
        return ""
    sl = box["slots"]
    cx, cy = float(sl["center_x_mm"]), float(sl["center_y_mm"])
    L, W, H = float(sl["length_mm"]), float(sl["width_mm"]), float(box["height"])
    # The bodies the box step names: `_enclosure_box` reads its numbers, not
    # its names, and a plan that calls them 'BaseBody' has no 'Base'.
    base, top = (next((m.group(1).rstrip(".") for m in re.finditer(
        rf"\b{slot}\s*[=:]\s*[\x22\x27`]?([A-Za-z_][\w.\-]*)", tsteps[box_i], re.I)),
        default) for slot, default in (("base_body", sl["base_body"]),
                                        ("lid_body", sl["lid_body"])))
    # THE NAMES THE LAID-OUT STEPS USE ARE WRITTEN IN THE BOX STEP. A box that
    # leaves them to the action's defaults builds 'Base' and 'Lid', but the
    # plan never says so, and a Pi 4 gate's reviewer rejected the header slot
    # "on 'Lid', which is undefined" (20261012_151808).
    missing = [f"{slot}='{name}'" for slot, name in (("base_body", base),
                                                     ("lid_body", top))
               if not re.search(rf"\b{slot}\s*[=:]", tsteps[box_i], re.I)]
    if missing:
        tsteps[box_i] = tsteps[box_i].rstrip().rstrip(".") + ", " + ", ".join(missing) + "."
    at = lambda bx, by: (round(cx + sgn * (bx - half_l), 2),   # noqa: E731
                         round(cy + sgn * (by - half_w), 2))
    pilot = fusion_actions.ENCLOSURE_SCREWS.get(board.screw, (2.0, 2.9))[0]
    made: list[str] = []
    calls: list[tuple[str, dict]] = []      # the action each made step is
    for k, (hx, hy) in enumerate(board.holes_mm, 1):
        x, y = at(hx, hy)
        # Started a millimetre down in the floor: a join that only touches
        # is refused ("Start it INSIDE the body"). Its top is still the
        # floor plus the post, where the board sits.
        made.append(f"[rod] Board post {k} under the {board.name}'s mounting hole "
                    f"{k}: body_name='{base}', axis=z, start at ({x:g}, {y:g}, "
                    f"{wall - 1:g}), length_mm={post_h + 1:g}, "
                    f"dia_mm={BOARD_POST_DIA_MM:g}, operation=join.")
        calls.append(("rod", {"body_name": base, "axis": "z", "start_x_mm": x,
                              "start_y_mm": y, "start_z_mm": wall - 1,
                              "length_mm": post_h + 1, "dia_mm": BOARD_POST_DIA_MM,
                              "operation": "join"}))
        made.append(f"[hole] Pilot for the board's {board.screw} screw in post "
                    f"{k}: body_name='{base}', centre at ({x:g}, {y:g}), "
                    f"dia_mm={pilot:g}.")
        calls.append(("hole", {"body_name": base, "center_x_mm": x,
                               "center_y_mm": y, "dia_mm": pilot}))
    for name, edge, along, w, h, above in ports:
        z = round(board_top + above / 2.0, 2)
        if edge[1] == "x":
            sign = (1 if edge[0] == "+" else -1) * sgn
            face = "+X" if sign > 0 else "-X"
            x, y = round(cx + sign * L / 2.0, 2), at(0, along)[1]
        else:
            sign = (1 if edge[0] == "+" else -1) * sgn
            face = "+Y" if sign > 0 else "-Y"
            x, y = at(along, 0)[0], round(cy + sign * W / 2.0, 2)
        word = {"+X": "right", "-X": "left", "+Y": "back", "-Y": "front"}[face]
        made.append(f"[face_pocket] {name} opening for the {board.name}: "
                    f"body_name='{base}', face={word} ({face}), centre at ({x:g}, {y:g}, "
                    f"{z:g}), length_mm={w + _PORT_CLEARANCE_MM:g}, "
                    f"width_mm={h + _PORT_CLEARANCE_MM:g}, depth_mm={wall:g}, "
                    f"through=yes — the drawing's {along:g} along its "
                    f"{'X' if edge[1] == 'x' else 'Y'} = "
                    f"{board.size_mm[0] if edge == '+x' else 0:g} edge.")
        calls.append(("face_pocket", {"body_name": base, "face": word,
                                      "center_x_mm": x, "center_y_mm": y,
                                      "center_z_mm": z,
                                      "length_mm": w + _PORT_CLEARANCE_MM,
                                      "width_mm": h + _PORT_CLEARANCE_MM,
                                      "depth_mm": wall, "through": "yes",
                                      "shape": "rect"}))
    head = re.search(r"(\d+)-pin[^;]*?centred x ([\d.]+), y ([\d.]+)", board.edges)
    if head:
        pins, hx, hy = int(head.group(1)), float(head.group(2)), float(head.group(3))
        x, y = at(hx, hy)
        span = pins // 2 * 2.54 + 1.0
        made.append(f"[face_pocket] {pins}-pin GPIO header slot through the lid: "
                    f"body_name='{top}', face=top (+Z), centre at ({x:g}, {y:g}, {H:g}), "
                    f"length_mm={span:g}, width_mm=6, depth_mm={lid:g}, through=yes.")
        calls.append(("face_pocket", {"body_name": top, "face": "top",
                                      "center_x_mm": x, "center_y_mm": y,
                                      "center_z_mm": H, "length_mm": span,
                                      "width_mm": 6.0, "depth_mm": lid,
                                      "through": "yes", "shape": "rect"}))

    # Replace the planner's own posts, mounting holes and port openings.
    # The bosses `[enclosure]` builds, which a hand-built boss or lid hole
    # at the same place only repeats.
    bosses = box.get("bosses") or []
    drop = []
    for i, st in enumerate(tsteps):
        act = fusion_actions.step_action(st)
        if i == box_i or act in ("user_parameters", "enclosure", "make_component"):
            continue
        if act in ("face_pocket", "slot_cut") and _BOARD_PORT.search(st):
            drop.append(i)
        elif _MOUNT_WORDS.search(st):
            drop.append(i)
        elif (screwed and act == "hole" and re.search(r"\blid", st, re.I)
              and re.search(r"clearance|\bscrews?\b|\bM\d", st, re.I)):
            drop.append(i)       # the lid's screw holes: [enclosure] drills them
        elif act in ("hole", "rod") and bosses and any(
                any(abs(float(x) - bx) <= 1.5 and abs(float(y) - by) <= 1.5
                    for bx, by in bosses)
                for x, y in re.findall(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*"
                                       r"(-?\d+(?:\.\d+)?)", st)):
            drop.append(i)
    _follow_walls(tsteps, old_sl, sl, wall, skip=set(drop))
    kept = [i for i in range(len(tsteps)) if i not in drop]
    order = kept[:kept.index(box_i) + 1] + [None] * len(made) + kept[kept.index(box_i) + 1:]
    new_steps, it = [], iter(made)
    for i in order:
        new_steps.append(next(it) if i is None else tsteps[i])
    # Renumber: the made steps take numbers after the box; citations of a
    # dropped step point at the box.
    out = []
    for n, st in enumerate(new_steps, 1):
        body = _NUMBER_PREFIX.sub("", st, count=1)
        out.append(f"{n}. {body}")
    first = order.index(None) + 1           # 1-based number of the first made step
    for k in range(len(made)):
        out[first - 1 + k] = out[first - 1 + k].rstrip() + HARNESS_BUILT
    trial["steps"] = out
    # The harness builds these itself once the box step has (see
    # `pipeline.run_builder`): every number in them is from the drawing, and
    # a builder that took the posts for the box's own screw bosses skipped
    # all eight of them (20261012_030029).
    trial["harness_actions"] = [
        {"plan_step": first + k, "action": action, "args": args}
        for k, (action, args) in enumerate(calls)]
    trial["harness_after_step"] = kept.index(box_i) + 1
    cav = [L - 2 * wall, W - 2 * wall, float(box["base_h"]) - wall]
    fn2 = trial["design_intent"]["function"]
    fn2["cavity_mm"] = [round(v, 2) for v in cav]
    # The device is the board with its connectors on it, not the bare board.
    tall = round(BOARD_THICKNESS_MM + max(a for *_r, a in ports), 2)
    # NEVER SHRINK A STATED BOARD. 20261013's Pi 5 spec gave the board as
    # 85 x 56 x 18, the plan copied it, and the layout wrote the table's 17.6
    # over it; the gate then refused the plan for not declaring the spec's
    # size. The plan's own height stands when it is the same footprint and
    # taller.
    had = design_checks._three_dims(fn2.get("article_mm"))
    if had:
        lo, mid, hi = sorted(had)
        if (abs(hi - board.size_mm[0]) <= 1.0 and abs(mid - board.size_mm[1]) <= 1.0
                and lo > tall):
            tall = round(lo, 2)
    fn2["article_mm"] = [board.size_mm[0], board.size_mm[1], tall]
    fn2["holds"] = (f"{board.name}, {board.size_mm[0]:g} x {board.size_mm[1]:g} x "
                    f"{tall:g} mm with its connectors")
    trial["design_intent"]["envelope_mm"] = {"width": L, "depth": W, "height": H}
    trial.setdefault("parameters", [])
    have = {str(p.get("name")): p for p in trial["parameters"] if isinstance(p, dict)}
    for name, v in zip(("cavity_length", "cavity_width", "cavity_height"), cav):
        if name in have:
            have[name]["value_mm"] = round(v, 2)
        else:
            trial["parameters"].append({"name": name, "value_mm": round(v, 2),
                                        "description": f"inside of the {board.name} case"})
    plan.clear()
    plan.update(trial)
    first = box_i + 2
    return (f"laid out the {board.name}'s case from its drawing: "
            f"{'; '.join(grown) + '; ' if grown else ''}"
            f"{len(board.holes_mm)} posts and their pilots, {len(ports)} port "
            f"openings{' and the header slot' if head else ''} as steps "
            f"{first}-{first + len(made) - 1}, replacing "
            f"{len(drop)} step{'s' if len(drop) != 1 else ''} of the plan's own")


# ─── Any part's openings, placed from the spec ───────────────────────────────

#: Said on each opening the harness places: the builder need not build it.
HARNESS_PLACED = (" (The harness places and cuts this opening from the spec "
                  "once the part before it is built.)")
#: Words in an opening's name that say WHAT it is, not WHICH one.
_OPENING_FILLER = {"opening", "openings", "cutout", "cutouts", "cut", "out",
                   "window", "port", "ports", "hole", "holes", "slot", "access",
                   "for", "the", "a", "an", "of", "on", "to", "and", "with"}
#: A step that cuts several openings at once: not one spec feature.
_SEVERAL = re.compile(r"\b(both|each|every|all|pair\s+of|two|three|four|"
                      r"pattern|array|row\s+of)\b", re.I)
_STEP_FACE = re.compile(
    r"(?:\b(?:face|wall|side)\s*[=:]?\s*[\x22\x27`(]?\s*([+-]\s*[XYZ])\b)"
    r"|(?:([+-][XYZ])\s*(?:face|wall|side)\b)"
    r"|(?:\bface\s*[=:]?\s*[\x22\x27`]?(top|bottom|front|back|left|right)\b)",
    re.I)
_QUOTED = re.compile(r"['\"`]([A-Z][\w.\-]*)['\"`]")
_STEP_DEPTH = re.compile(r"\bdepth(?:_mm)?\s*(?:[=:]|of|is)?\s*"
                         r"([A-Za-z_]\w*|\d+(?:\.\d+)?)", re.I)


def _wall_for(face: str, params: dict) -> float | None:
    """The plan's wall thickness for a face: `wall_z` / a floor or back for
    ±Z, `wall_xy` / a side for a side wall, else the thinnest wall named."""
    walls = {k: v for k, v in params.items() if re.search(r"wall", k, re.I) and v > 0}
    if not walls:
        return None
    if face[1] == "Z":
        hit = [v for k, v in walls.items() if re.search(r"(?:^|_)z\b|floor|back|front|top|bottom", k, re.I)]
    else:
        hit = [v for k, v in walls.items() if re.search(r"xy|side|_x\b|_y\b", k, re.I)]
    return min(hit) if hit else min(walls.values())


def _said_name(place: dict) -> str:
    """'USB-C opening', or for a spec opening with no name, 'the -X opening'."""
    name = str(place.get("name") or "").strip()
    if not name or name.lower() in ("opening", "cutout", "hole", "window"):
        return f"the {place['face']} opening"
    return f"{name} opening"


def _states_place(step: str, place: dict) -> bool:
    """Whether *step* states *place*'s two numbers: by name (`along_mm=`,
    `z_mm=`, `across_mm=`) where it names them, else anywhere in it."""
    body = re.sub(r"^\s*\d+[.)]\s*", "", step)
    named = {k.lower(): float(v) for k, v in re.findall(
        r"\b(along|z|across)_mm\s*[=:]\s*([+-]?\d+(?:\.\d+)?)", body, re.I)}
    level_key = "z" if place["face"][1] in "XY" else "across"
    if "along" in named or level_key in named:
        return (abs(named.get("along", math.inf) - place["along"]) < 1e-6
                and abs(named.get(level_key, math.inf) - place["level"]) < 1e-6)
    numbers = [float(v) for v in re.findall(r"(?<![\w.])[+-]?\d+(?:\.\d+)?", body)]
    return (any(abs(v - place["along"]) < 1e-6 for v in numbers)
            and any(abs(v - place["level"]) < 1e-6 for v in numbers))


def _name_tokens(text: str, drop: set[str]) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w
            for w in words if w not in _OPENING_FILLER and w not in drop}


def _fitted_case_from_article(plan: dict, requirements) -> str:
    """Give a `[fitted_case]` the spec's article where the step leaves it out.

    The article's sizes and corner radius are the spec's facts, and the case
    is derived from nothing else: a step that does not state one would build
    from the slot's default — a square-cornered cavity round a phone whose
    corners are R10 leaves the wall at each corner as thick as it is anywhere
    else, but the phone rattles in four empty corners. A slot the plan sizes
    by a parameter it only names in prose is written as that parameter. Only
    a slot the step does not state at all is written; one it states is the
    planner's choice.
    """
    spec = requirements if isinstance(requirements, dict) else {}
    art = spec.get("article") if isinstance(spec.get("article"), dict) else {}
    size = design_checks._three_dims(art.get("size_mm"))
    radius = design_checks._coord(art.get("corner_r_mm"))
    steps = plan["steps"]
    params = design_checks._plan_params(plan)
    added: list[str] = []
    for i, step in enumerate(steps):
        if fusion_actions.step_action(step) != "fitted_case":
            continue
        want = {}
        if size:
            length, width, thick = sorted(size, reverse=True)
            want.update(article_length_mm=length, article_width_mm=width,
                        article_thickness_mm=thick)
        if radius and radius > 0:
            want["article_corner_r_mm"] = radius
        # A SLOT THE PLAN SIZES BY A PARAMETER IT NAMES ONLY IN PROSE. The
        # live 2026-10-14 replan said "using the phone dimensions, corner
        # radius, clearance, wall thickness, and lip" with parameters
        # `clearance` 0.25, `wall`, `lip`: the builder fills the slots from
        # them, and the gate, reading the step, took the 0.2 default and
        # blocked a cavity_mm that was right. The one parameter whose name
        # carries the slot's word is written in as the slot's value.
        for slot, word in (("wall_mm", "wall"), ("clearance_mm", "clearance"),
                           ("lip_mm", "lip"), ("edge_r_mm", "edge"),
                           ("article_corner_r_mm", "corner")):
            named = [n for n in params if re.search(rf"(?:^|_){word}(?:_|$)",
                                                    n, re.I)]
            if len(named) == 1 and (slot not in want or slot == "article_corner_r_mm"
                                    and not radius):
                want[slot] = named[0]
        missing = {k: v for k, v in want.items()
                   if not re.search(rf"\b{k}\s*[=:]", step, re.I)
                   and not (k in params and re.search(rf"(?<![\w]){k}(?![\w])", step))}
        if not missing:
            continue
        end = step.rstrip()
        tail = "." if end.endswith(".") else ""
        body = end[:-1] if tail else end
        said = [f"{k}={v:g}" if isinstance(v, (int, float)) else f"{k}={v}"
                for k, v in missing.items()]
        steps[i] = body + "".join(f", {w}" for w in said) + tail
        added += said
        break
    if not added:
        return ""
    return (f"stated on the [fitted_case] what it is built from: "
            f"{', '.join(added)} — the spec's article and the plan's own "
            f"parameters, so the builder and the gate read the same case")


#: Edges a `[fitted_case]` has already broken, as a fillet step names them.
_CASE_EDGES = re.compile(r"vertical|corner|outer|outside|exterior|\btop\b|"
                         r"\bbottom\b|\brim\b|mouth|screen|perimeter|"
                         r"\ball\b|every|\bedges? of the case", re.I)
#: ...and the edges it has not: an opening's, cut after it.
_OPENING_EDGES = re.compile(r"\bport\b|button|camera|usb|speaker|grille|"
                            r"micro|notch|cut-?out|\bhole", re.I)


def _finished_by_fitted_case(plan: dict) -> str:
    """Drop a finishing pass over edges a `[fitted_case]` already broke.

    The case draws its corners into its outline and fillets its top and
    bottom loops in the same step. A plan that then asks for "all exterior
    vertical edges R2" and "the inner edges of the screen opening R2" — the
    live 2026-10-14 replan did both — sends the builder after edges that
    are already round: the kernel answers that there is nothing to fillet,
    or fails on a round it cannot carry a second round across, and two
    failures set the step aside. A pass that names an opening's edges is
    the openings' own and stays.
    """
    steps = plan["steps"]
    box = next((i for i, s in enumerate(steps)
                if fusion_actions.step_action(s) == "fitted_case"), None)
    if box is None:
        return ""
    drop = [i for i, s in enumerate(steps)
            if i > box and fusion_actions.step_action(s) in ("fillet_edges",
                                                            "chamfer_edges")
            and _CASE_EDGES.search(_NUMBER_PREFIX.sub("", s, count=1))
            and not _OPENING_EDGES.search(s)]
    if not drop:
        return ""
    kept = [i for i in range(len(steps)) if i not in drop]
    _renumber(plan, kept, [steps[i] for i in kept], alias={i: box for i in drop})
    return (f"removed step{'s' if len(drop) > 1 else ''} {_numbers(drop)} — "
            f"the [fitted_case] of step {box + 1} rounds its corners into its "
            f"outline and breaks its top and bottom edges itself, so there is "
            f"no edge left there to finish")


#: Actions that build a whole case, which no opening step can stand for.
_CASE_ACTIONS = frozenset({"fitted_case", "enclosure"})


def _lip_is_the_retainer(plan: dict) -> str:
    """Name a `[fitted_case]`'s lip as the plan's retainer when it names none.

    The case is built with a rim `lip_mm` over the article's front edge, and
    that rim is what keeps a carried article in. 20261014_202310's replan
    wrote "retainer: none — the opening faces straight up ... the lip around
    the screen opening further retains the phone", was blocked for having no
    retainer, and spent a replan on it. A retainer that is missing or says
    "none" becomes the lip the step builds; a retainer it does name stands.
    """
    intent = plan.get("design_intent")
    fn = intent.get("function") if isinstance(intent, dict) else None
    if not isinstance(fn, dict):
        return ""
    said = str(fn.get("retainer") or "").strip()
    if said and not re.match(r"none\b", said, re.I):
        return ""
    params = design_checks._plan_params(plan)
    for n, step in enumerate(plan["steps"], 1):
        case = design_checks.fitted_case_of(step, params)
        if case and case["lip"] > 0:
            fn["retainer"] = (f"the {case['lip']:g} mm lip of the [fitted_case] "
                              f"rim (step {n}), over the article's front edge")
            return (f"named the [fitted_case]'s {case['lip']:g} mm lip (step "
                    f"{n}) as the retainer — the plan said "
                    f"{('none' if said else 'nothing')}, and the lip is what "
                    f"keeps the article in")
    return ""


_SIZE_PAIR = re.compile(r"([\w.]+)\s*(?:mm)?\s*[×xX\*]\s*([\w.]+)")


def _mouth_of_fitted_case(plan: dict, requirements) -> str:
    """Drop the step that cuts the opening a `[fitted_case]` mouth already is.

    A case round a device used through its face has the face as a spec
    opening (`design_checks.screen_opening`), and every plan cut it as a
    [face_pocket] on +Z. On a fitted case the mouth IS that opening, so the
    pocket lies wholly inside air: the kernel refuses a cut that removes
    nothing, and the build stalls on a step that has nothing to do. Any
    pocket on the case's open top as big as half the mouth or more — read
    from the step's own size, or the spec opening it names — goes, and the
    case's step says which opening its mouth is, so every check that looks
    for the opening finds it named.
    """
    steps = plan["steps"]
    box = next((i for i, s in enumerate(steps)
                if fusion_actions.step_action(s) == "fitted_case"), None)
    if box is None:
        return ""
    params = design_checks._plan_params(plan)
    case = design_checks.fitted_case_of(steps[box], params)
    if case is None:
        return ""
    area = case["mouth"][0] * case["mouth"][1]
    spec = requirements if isinstance(requirements, dict) else {}
    big = [p for p in (design_checks.spec_opening_place(f)
                       for f in spec.get("features") or [])
           if p and p["face"] == "+Z" and p["w"] * p["h"] >= 0.5 * area]
    drop: list[int] = []
    names: list[str] = []
    for i, step in enumerate(steps):
        act = fusion_actions.step_action(step)
        if i <= box or not (act == "face_pocket" or (
                act is None and _UNMARKED_CUT.search(step))):
            continue
        hit = _STEP_FACE.search(step)
        raw = next((g for g in hit.groups() if g), "") if hit else ""
        face = design_checks._spec_face(raw.replace(" ", ""))
        if face != "+Z":
            continue
        body = _NUMBER_PREFIX.sub("", step, count=1)
        sizes = [(design_checks._plan_value(a, params),
                  design_checks._plan_value(b, params))
                 for a, b in _SIZE_PAIR.findall(body)]
        sized = any(w and h and w * h >= 0.5 * area for w, h in sizes)
        words = _name_tokens(body, set())
        named = [p for p in big if _name_tokens(p["name"], set())
                 and _name_tokens(p["name"], set()) <= words]
        if sized or named:
            drop.append(i)
            names.append(named[0]["name"] if named else "top")
    if not drop:
        return ""
    line = steps[box].rstrip()
    said = ", ".join(dict.fromkeys(names))
    if "mouth is the" not in line:
        steps[box] = line + f" Its mouth is the {said} opening."
    kept = [i for i in range(len(steps)) if i not in drop]
    _renumber(plan, kept, [steps[i] for i in kept], alias={i: box for i in drop})
    return (f"removed step{'s' if len(drop) > 1 else ''} {_numbers(drop)} — "
            f"the [fitted_case] of step {box + 1} is open at the top through "
            f"its mouth ({case['mouth'][0]:g} x {case['mouth'][1]:g} mm), "
            f"which is the {said} opening; a pocket there cuts nothing")


def _spec_opening_layout(plan: dict, requirements) -> str:
    """Hand every opening the spec places to the harness to cut.

    THE BOARD CASES WORK BECAUSE NO MODEL CONVERTS THEIR COORDINATES. Pi 5
    and Pi 4 cases pass 83 of 83 and 92 of 92 since `_board_case_layout`
    took their openings out of the planner's and builder's hands. A case for
    anything else — a phone, a remote, a board with no drawing in the table —
    had no such path: the spec placed each opening on a wall of the part,
    the planner restated it in prose, and the builder turned the prose into
    a face word and a world point. 20261013_154755's iPhone 16 case did that
    conversion three times in three frames and never once got the volume
    buttons onto the part; the builder spent eight calls and twenty minutes
    on it and was stopped with four of nineteen steps standing.

    So each `[face_pocket]` step that names exactly one opening the spec
    places in full (`design_checks.spec_opening_place`) is marked for the
    harness and recorded in `harness_actions` with the spec's place, not a
    world point: `pipeline.run_builder` turns it into one against the body as
    it stands when the step's turn comes (`design_checks.opening_pocket_args`),
    so how the planner positioned the part does not matter. Its size is the
    spec's, except an opening on the access face of a part whose retainer is
    a lip, which takes the plan's `mouth_mm` — the lip IS that difference.

    Refuses rather than guesses, step by step: a step naming several
    openings, one whose name matches no spec opening or two equally, one on
    a face the spec does not give it, one with no depth to read, and an
    opening that does not fit the part the plan declares are all left to the
    builder as before. Never on a plan the board layout already laid out.
    """
    spec = requirements if isinstance(requirements, dict) else {}
    feats = spec.get("features")
    if not isinstance(feats, list):
        return ""
    have = plan.get("harness_actions")
    if isinstance(have, list) and any(isinstance(a, dict) and "opening" not in a
                                      for a in have):
        return ""
    places = [(i, p) for i, p in ((i, design_checks.spec_opening_place(f))
                                  for i, f in enumerate(feats)) if p]
    if not places:
        return ""
    intent = plan.get("design_intent") if isinstance(plan.get("design_intent"), dict) else {}
    fn = intent.get("function") if isinstance(intent.get("function"), dict) else {}
    env = design_checks._envelope(intent)
    sx, sy, sz = design_checks._spec_extents(spec)
    size = ([env["width"], env["depth"], env["height"]] if env
            else [sx, sy, sz] if sx and sy and sz else None)
    article = spec.get("article") if isinstance(spec.get("article"), dict) else {}
    drop = _name_tokens(str(article.get("what") or ""), set())
    access = design_checks._spec_face(fn.get("access"))
    mouth = fn.get("mouth_mm")
    mouth = ([float(v) for v in mouth] if isinstance(mouth, list) and len(mouth) == 2
             and all(design_checks._number(v) for v in mouth) else None)
    params = design_checks._plan_params(plan)
    wall = [v for k, v in params.items() if re.search(r"wall", k, re.I)]
    bodies = design_checks.plan_bodies(plan)
    boxed = any(fusion_actions.step_action(st) == "enclosure" for st in plan["steps"])

    taken = {item["opening"].get("spec_index") for item in have or []
             if isinstance(item, dict) and isinstance(item.get("opening"), dict)}
    items = [item for item in have or [] if isinstance(item, dict)]
    laid: list[int] = []
    owned = {item.get("plan_step") for item in items}
    for n, st in enumerate(plan["steps"], 1):
        # AN UNMARKED STEP THAT CUTS ON A NAMED FACE COUNTS. 20261013_203643's
        # last plan wrote no markers at all ("Cut the USB-C opening: on the -X
        # face ... centered at (along_mm=0.0, z_mm=4.2)"), and every opening
        # went to the builder. It still has to match a spec opening by name
        # or by place below, which is what keeps a cavity cut out of it.
        act = fusion_actions.step_action(st)
        # ...AND SO DOES A CUT MARKED WITH A BODY-MAKER. 20261013_210938 marked
        # every opening `[extrude_rectangle]` ("Cut on face -X ... centered at
        # (Y=15, Z=5.9)"), an action that makes a body and cannot cut a wall.
        # Matched to a spec opening, the harness writes it as the cut it is.
        # A CASE ACTION IS NEVER AN OPENING, whatever it says of one: the
        # live 2026-10-14 replan's [fitted_case] step described "a retaining
        # lip over the +Z face (screen opening)", was matched to the spec's
        # screen, and was rewritten as a pocket — the case itself gone.
        unmarked = ((act is None or act in design_checks._body_making_actions()
                     - _CASE_ACTIONS)
                    and bool(_UNMARKED_CUT.search(st)) and bool(_STEP_FACE.search(st)))
        if (act != "face_pocket" and not unmarked) or n in owned:
            continue
        # A STEP THAT SAYS THE HARNESS PLACES IT, WITH NOTHING TO PLACE IT.
        # A replan copies the previous plan's laid-out steps as text, and the
        # plan it returns has no `harness_actions`: 20261013_183315's last
        # plan carried five such steps, the builder cut them itself, and two
        # had had their face rewritten on the way ("rear camera ... face -Y"
        # for the spec's -Z). Matched again by name only — the face in that
        # text is the copy's, not the spec's — and written again from the
        # spec.
        copied = "placed by the harness from the spec" in st
        if copied:
            # Unmarked whatever happens next: a step nothing places must not
            # tell the builder something does.
            st = plan["steps"][n - 1] = st.replace(HARNESS_PLACED, "")
        elif _SEVERAL.search(st):
            continue
        words = _name_tokens(re.sub(r"^\s*\d+[.)]\s*\[[^\]]*\]", "", st), drop)
        hit = None if copied else _STEP_FACE.search(st)
        said = None
        if hit:
            raw = next(g for g in hit.groups() if g)
            said = design_checks._spec_face(raw.replace(" ", ""))
        fits = []
        elsewhere = []
        for i, p in places:
            need = _name_tokens(p["name"], drop)
            if i in taken or not need or not need <= words:
                continue
            if said and said != p["face"]:
                elsewhere.append((len(need), i, p))
                continue
            fits.append((len(need), i, p))
        # NAMED, ON ANOTHER FACE THAN THE SPEC'S. 20261014_202310's replan
        # put the side button on +Y and the volume and action buttons on -Y,
        # each the opposite of the spec, and the builder would have cut them
        # there. The spec decides where an opening is; a step naming exactly
        # one of its openings, by a name no other opening shares, is that
        # opening wherever the step restates it.
        if not fits and len(elsewhere) == 1 and sum(
                _name_tokens(q["name"], drop) == _name_tokens(elsewhere[0][2]["name"], drop)
                for _j, q in places) == 1:
            fits = elsewhere
        if not fits and said:
            # NAMED BY WHERE IT IS, NOT WHAT IT IS. A live plan wrote "cut a
            # rectangular opening size usb_w x usb_h, centred at (along_mm=0,
            # z_mm=5.9)" — the spec's face and exact place, and not one word
            # of its name (20261013_181818). The place is the stronger key:
            # an opening on the face the step names whose two numbers the
            # step states, and only when exactly one opening there has them.
            fits = [(0, i, p) for i, p in places
                    if i not in taken and p["face"] == said
                    and _states_place(st, p)]
            if len(fits) != 1:
                continue
        if not fits:
            continue
        best = max(k for k, _i, _p in fits)
        top = [(i, p) for k, i, p in fits if k == best]
        if len({p["name"].lower() for _i, p in top}) > 1:
            continue
        i, place = top[0]
        place = dict(place, spec_index=i)
        # Only the opening that IS the mouth — half its size or more. A
        # camera hole on the same face is a hole, not the mouth
        # (20261013_191526 put its access on the back, where the camera is).
        if (mouth and access and place["face"] == access
                and place["w"] * place["h"] >= 0.5 * mouth[0] * mouth[1]):
            place.update(w=mouth[0], h=mouth[1], round=False)
        depth_hit = _STEP_DEPTH.search(st)
        depth = (design_checks._plan_value(depth_hit.group(1), params)
                 if depth_hit else None)
        # A WINDOW THROUGH ONE WALL IS THAT WALL'S THICKNESS. 20261013_212729's
        # replan rewrote its laid-out steps with `depth_mm=11.91` — the whole
        # case, `envelope_thk` — and three openings went through both walls.
        # A depth thicker than every wall the plan declares is replaced by
        # the wall on this face's axis.
        if wall and (depth is None or depth > max(wall) + 0.01):
            depth = _wall_for(place["face"], params) or (
                wall[0] if len(wall) == 1 else depth)
        if not depth or depth <= 0:
            continue
        # A body the step names, made by an earlier step: `plan_bodies` reads
        # makers only, and the case a pocket cuts is usually a combine's result.
        earlier = set(bodies) | {q for prior in plan["steps"][:n - 1]
                                 for q in _QUOTED.findall(prior)}
        named = [b for b in _QUOTED.findall(st) if b in earlier]
        if not named and boxed:
            continue
        if size:
            box = {"min": [-size[0] / 2.0, -size[1] / 2.0, 0.0],
                   "max": [size[0] / 2.0, size[1] / 2.0, size[2]]}
            if design_checks.opening_pocket_args(place, box)[0] is None:
                continue
        face, along, level = place["face"], place["along"], place["level"]
        word = {v: k for k, v in design_checks._SPEC_FACE_WORDS.items()}[face]
        where = (f"{along:g} mm along the wall from its centre line, centre "
                 f"{level:g} mm above the part's bottom" if face[1] in "XY" else
                 f"{along:g} mm in X and {level:g} mm in Y from the face's centre")
        into = f", into '{named[0]}'" if named else ""
        prefix = re.match(r"^\s*\d+[.)]\s*", st)
        plan["steps"][n - 1] = (
            (prefix.group(0) if prefix else "")
            + f"[face_pocket] {_said_name(place)}, placed by the harness "
              f"from the spec: face {face} ({word}), {where}, "
              f"{place['w']:g} x {place['h']:g} mm, depth_mm={depth:g}, "
              f"through=yes{into}." + HARNESS_PLACED)
        items.append({"plan_step": n, "action": "face_pocket", "opening": place,
                      "args": {"body_name": named[0] if named else "",
                               "depth_mm": depth, "through": "yes"}})
        taken.add(i)
        laid.append(n)
    if not laid:
        return ""
    plan["harness_actions"] = sorted(items, key=lambda a: a.get("plan_step") or 0)
    return (f"the spec's openings at step{'s' if len(laid) > 1 else ''} "
            f"{', '.join(map(str, laid))} are placed by the harness from the "
            f"spec, against the part as built — no coordinates to convert")
