"""
one_agent.py — the one agent's TOOLS, as the MCP server offers them.

One model (since 2026-12-08 always the MCP client's, MCP_ONLY.md) has the
tools that already exist and chooses its own order:

    state       the part as measured, now
    program     the design as one FreeCAD program (the default authoring mode)
    <action>    each catalog action, a typed tool (slots from `fusion_actions`)
    check       the part's measured facts and the acceptance list
    rewind      a change as numbers on the recipe, replayed with no model
    done        end the run

The tool specs are `tools()` and the handlers `_Run`; `athena_mcp.py` opens a
run with `begin_turn`, `_metered_run` and `start_stage`, hands each call to
`_Run.dispatch`, and closes it with `conclude`. The model loop that ran these
tools on an API key for the Mac app and the terminal (`turn`), and what only it
offered (the `delegate` workers, the agent tree, the app's reviewer), were
removed with them (MCP_ONLY.md).

What the HARNESS keeps, and the agent does not decide: a transaction per call
(an action is one bridge request; a failure rolls the document back), the run
log, the ledger row, cancellation, and the session — the design is saved at
the end of the run, so a later run and `rewind` work on what this built. It
does not decide ORDER: there is no plan stage, no gate, no review loop.

THE PLAN IS DERIVED, NOT WRITTEN. `rewind_edit` and `amend_refusal` need a plan
whose steps the recipe's entries point at. The agent writes none, so each
action it runs adds one step (`[action] why`) and the entry carries that step's
number. The recipe is the record; the plan is its index.

`pipeline` is passed in (`_Run(pl, ...)`), never imported: it is the
re-export of `runtime` and `recipe_runs` whose names the tests reassign.

THE CONTRACT FOR "DONE" (FRONTIER.md 6.2, MAX-44, `acceptance.py`). Before it
builds, the agent declares the acceptance list with `accept`: checkable items
with the numbers from the brief. Every build step and `check` report how many
pass. Over MCP `done` only REPORTS what fails (`client_decides`); a research
arm's `done` is REFUSED while a measured item fails, naming the item and its
number, unless the agent gives that item up by name with a reason. A run that
gave an item up (or built and never said `done`) ends `not done` in
`summary.txt` and the ledger, not `completed`.

THE GUARDED SCRIPT (FRONTIER.md 6.1, MAX-45, `guarded_script.py`). When no
action fits, `script` runs kernel Python as one step, with the change it makes
DECLARED (`expect`: the direction the volume moves, the body count, extents,
pieces, openings). The kernel checks the declaration inside the script's own
transaction (`kernel/athena_kernel/guard.py`), so a miss rolls the script back
and the refusal carries the numbers. A script that holds is a recipe entry
(action `script`), replayed, with its postconditions, by `rewind`, `undo` and a
reopened design file; its shape is logged so a recurring one becomes a candidate
catalog action.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import acceptance
import agent_tools
import design_checks
import faults
import files_read
import fusion_actions
import guarded_script
import llm
import cnc_settings
import controller_settings
import print_settings
import program_recipe
import parts_library
import ranges
import rewind_edit
import recipe_runs
import runtime
import script_run
import generate
import study
import timing

AGENT = "oneAgent"

#: The limit a caller with one clips a tool result to (`fit`; over MCP a
#: handler answers whole, FULL_ANSWERS.md §1). Clipped from the front: a
#: traceback is long and its end is the part that matters
#: (`llm._condense_error` keeps the end for the same reason).
RESULT_CHARS = 1800

#: The sides `look` draws the part from (the kernel's render views).
LOOK_VIEWS = ("iso", "front", "right", "top")
#: A render of a large assembly is the slow one; a box draws in under a second.
LOOK_SECONDS = 120

SYSTEM = """\
You are Intuition CAD's design agent: you build parametric CAD parts in millimetres, in
a CAD kernel you drive through tools. One person is talking to you; they want a
real part, correct to the numbers they gave.

HOW YOU WORK
- Read before you build: `state` returns the part as measured (bodies, sizes,
  volumes, faces, parameters). Numbers come from it, never from a picture.
- Build with the action tools. Each one is a single guarded operation: it either
  happens or it is refused and the part is unchanged, and a refusal says why.
  Copy body names exactly. Every length is mm. Give `why` (one short line) so the
  recipe reads as a plan.
- `measure` answers what a number settles and a picture does not: the distance
  or clearance between two bodies, faces or points, the volume two bodies share,
  the thinnest wall, a cross-section, how a placed part fits. It reads and never
  changes anything. `simulate` TESTS A MACHINE the way a picture cannot (below).
  `look` shows you the part (iso, front, right or top) for
  what only an eye judges: proportion, whether it reads as the object asked for.
- `simulate` answers whether a design with joints works: `sweep` drives joints
  through a range and reports the first collision (which parts, at what angle,
  how much overlap) and how far a body reaches; `mass` and `balance` weigh it and
  say whether its centre of mass is over its base; `statics` gives the torque
  each joint must hold at a pose, with a payload; `beam` and `buckle` check a
  thin member in closed form. Each answer is a number with its assumptions: read
  them. Give the figures you believe are right (a mass, a rating, a modulus, a
  yield) and say where each came from: `part`, a datasheet, the person, a
  measurement, a calculation, or your own estimate (`source: "guess"`); they are
  used and listed in the answer, and a figure you are unsure of can be a range. A
  body with no material has no mass until you state one (`masses`); a joint's
  rating is never looked up, you supply it.
- For any design with joints, declare `motion` items; with a payload, a
  `joint_torque` item per joint that matters; with a weight limit or a base,
  `mass` or `balance`; with a slender member, `structure`. These are measured by
  the harness, so `done` is refused while one fails. An item is judged on the
  figures you gave; its verdict names the ones that are your own estimate: say
  so in your summary, do not hide it. An item with a figure missing reads NOT
  MEASURED.
- A screw, nut, washer or hole size is read with `part`, which gives sourced
  numbers; never write such a dimension from memory. If `part` finds nothing,
  ask the person for the figure or say that yours is an assumption.
- `check` and `done` also measure whether the design HOLDS TOGETHER (`held`):
  every body is slid 1.5 mm along each axis inside its part, and every joint's
  moving side against the rest; then, with the fasteners out, bodies are taken
  out one at a time, each slid clear along an axis, and those with no way out
  are SEALED IN, so it could not be put together. `done` is refused while it
  fails. A library screw or nut (built with `library_part(id, length_mm=)` and
  given straight to `add_body`, or placed with `place_part`) is counted as held
  by its thread; one you draw yourself is a body like any other. Glue, a press
  fit or a clip that flexes cannot be seen: state it in an item of kind `held`
  with `bonded` or `snap`. How you hold the parts is yours. `part` finds real
  parts in the library, with their interfaces.
- Before you build, call `accept` with the ACCEPTANCE LIST: the items that
  turn the request into numbers the harness can measure (a size, a volume, a body
  count, a gap, a wall). Use the person's numbers; where they gave none, choose
  one and say so. A judgement no number settles ("looks like a vase") may be an
  item of kind `stated`; it is reported as not measured, never as passed.
- After a feature that matters, call `check`: it measures the part against the
  acceptance list item by item, with the numbers. Every build step also reports how many items pass.
- When NO action fits (a feature the catalog does not have), `script` runs
  kernel Python as one step. Declare the change it makes in `expect`, at least
  which way the volume moves: the kernel checks it, and a script that misses is
  rolled back with the numbers. Prefer an action when one fits; their guards
  are tuned to their operation.
- To change a part that already exists, use `rewind` (numbers on the recipe, then
  a replay) rather than building a second copy.
- Ask the person (`ask_user`) only when a size you cannot choose is missing. A
  size they did not give is yours to choose; say what you chose. When the answer
  is one of a few, pass them as `options`.
- Call `done` when the part is finished, with a plain summary. `done` is REFUSED
  while a measured item fails: fix the part. Do not
  re-declare an item to make it pass; a rewritten item is reported as revised.
  If an item truly cannot be met, name it in `give_up` with the reason: the run
  then ends as NOT DONE, and the report says which item and why.
- Answer a question that needs no tool in plain text, with no tool call.
- Your words are drawn as markdown: short paragraphs, `-` lists, `**bold**`, and
  fenced code for anything the person will copy (a command, a file, a list of
  numbers). To compare sizes, put a small chart in a fenced block tagged `chart`:
  {"type": "bar", "title": "Wall thickness", "unit": "mm", "data": [{"label":
  "side", "value": 3.2, "target": 3}]} (`type` is `bar` or `line`; `target` is
  optional; at most 12 points). Use one only when the numbers say more than a
  sentence would.
"""


#: How the one agent builds (2026-11-27, benchmark/research/REPORT.md): `program`, one
#: FreeCAD `Part` program that IS the design (the default), or `actions`, the
#: typed catalog and `script` as before. `AI_CAD_AUTHORING` picks it.
AUTHORING_ENV = "AI_CAD_AUTHORING"
AUTHORING = ("program", "actions")


def authoring() -> str:
    value = os.environ.get("AI_CAD_AUTHORING", "").strip().lower()
    return value if value in AUTHORING else "program"


def design_review() -> bool:
    """`AI_CAD_DESIGN_REVIEW=1`: the agent states what a real one has before
    building (`intent`), and `done` waits for a `critique` made after looking at
    the latest build (2026-11-27). Off by default until exp3 measures it."""
    return os.environ.get("AI_CAD_DESIGN_REVIEW", "").strip() == "1"


def held_gate() -> bool:
    """Whether `check` and `done` ask the kernel's `held`: every body held in
    its part and every joint holding its two sides together. Every exp3 arm
    passed its sheet with servos in open cradles and links that only touched
    (2026-11-28). `AI_CAD_HELD=1` or `0` decides; unset, it is on for the
    product and off in a research arm (`ATHENA_ARM`), which stays what it was
    measured as."""
    value = os.environ.get("AI_CAD_HELD", "").strip()
    if value in ("0", "1"):
        return value == "1"
    return not os.environ.get("ATHENA_ARM", "").strip()


INTENT_TOOL = {
    "name": "intent",
    "description": (
        "Before building, list what a REAL version of this object has, the way a "
        "mechanical designer would see it: its mounting and fastening, how parts "
        "join and move, proportions, printable details, finish. 3 to 12 features, "
        "each with why. These are "
        "what your `critique` is checked against. Call again to revise the list."),
    "input_schema": {"type": "object", "properties": {
        "features": {"type": "array", "items": {"type": "object", "properties": {
            "feature": {"type": "string"}, "why": {"type": "string"}},
            "required": ["feature", "why"]}}},
        "required": ["features"]}}

CRITIQUE_TOOL = {
    "name": "critique",
    "description": (
        "After LOOKING at the latest build (`look`, or `render`), judge it as a "
        "mechanical designer would: does it read as the object, are its proportions "
        "believable, does it have each feature from `intent`? List each issue you "
        "see and whether you fixed it (fix it, then look and critique again), or "
        "why it stays. `done` waits for a critique of the design as it stands."),
    "input_schema": {"type": "object", "properties": {
        "features": {"type": "array", "description": "Every `intent` feature: present or not, and if not, why",
                     "items": {"type": "object", "properties": {
                         "feature": {"type": "string"}, "present": {"type": "boolean"},
                         "why": {"type": "string"}}, "required": ["feature", "present"]}},
        "issues": {"type": "array", "description": "What still looks wrong; empty when nothing does",
                   "items": {"type": "object", "properties": {
                       "issue": {"type": "string"}, "why_it_stays": {"type": "string"}},
                       "required": ["issue", "why_it_stays"]}}},
        "required": ["features", "issues"]}}

_REVIEW_NOTE = """
DESIGN REVIEW
- Before the first build, call `intent`: what a real one of these has.
- After each build that matters, `look` at it and call `critique`: every intent
  feature present or not, and every issue you still see. Fix what you can and
  look again. `done` is refused until the latest build has been looked at and
  critiqued.
"""


_BUILD_ACTIONS = """- Build with the action tools. Each one is a single guarded operation: it either
  happens or it is refused and the part is unchanged, and a refusal says why.
  Copy body names exactly. Every length is mm. Give `why` (one short line) so the
  recipe reads as a plan.
"""

_BUILD_PROGRAM = """- Build with `program`: ONE FreeCAD `Part` program that makes the WHOLE design
  every time (every body, every part, every joint). Each call replaces the design
  with what the program builds, so to change anything, change the program and run
  it again. A program that raises (an assert, a fillet that does not fit) leaves
  the design as it was, and the error says why. Put the numbers a person might
  change in one top-level dict, `P = {"wall": 2.0, ...}`, and use `P[...]`
  everywhere: those are the design's parameters. Give `why` in one line.
- Build what a real one has, not the minimum that passes.
"""

_NO_ACTION = """- When NO action fits (a feature the catalog does not have), `script` runs
  kernel Python as one step. Declare the change it makes in `expect`, at least
  which way the volume moves: the kernel checks it, and a script that misses is
  rolled back with the numbers. Prefer an action when one fits; their guards
  are tuned to their operation.
"""


def system_text(mode: str | None = None) -> str:
    """The system prompt for the authoring mode in force."""
    mode = mode or authoring()
    note = _REVIEW_NOTE if design_review() else ""
    if mode == "actions":
        return SYSTEM + note
    return _program_system() + note


def _program_system() -> str:
    return (SYSTEM.replace(_BUILD_ACTIONS, _BUILD_PROGRAM).replace(_NO_ACTION, "")
            .replace("- To change a part that already exists, use `rewind` (numbers on the recipe, then\n"
                     "  a replay) rather than building a second copy.\n",
                     "- To change a part, run the changed program again; `rewind` changes a\n"
                     "  number in `P` with no model call.\n"))


# ─── the tools the model is shown ───────────────────────────────────────────

_NUMERIC = ("mm", "coord", "deg", "num")
_LISTS = ("namelist", "numlist", "toothlist")


def _slot_schema(slot) -> dict:
    """A JSON schema for one slot. Loose where the harness accepts more than one
    shape: a number slot takes a parameter's NAME as well as a number (the
    recipe keeps names so a replay re-reads them), and a list slot takes an
    array or a comma-separated string."""
    kind = slot.kind
    if kind in _NUMERIC:
        schema: dict = {"type": ["number", "string"]}
    elif kind in _LISTS or kind == "points":
        schema = {"type": ["array", "string"]}
    elif kind == "enum" and slot.choices:
        schema = {"type": "string", "enum": list(slot.choices)}
    else:
        schema = {"type": "string"}
    unit = {"mm": " (mm)", "coord": " (mm, any sign)", "deg": " (degrees)"}.get(kind, "")
    note = slot.describe + unit
    if not slot.required and slot.default is not None:
        note += f" [default {slot.default}]"
    schema["description"] = note
    return schema


def action_tools() -> list[dict]:
    """One tool per catalog action, in the catalog's own (stable) order."""
    tools = []
    for action in fusion_actions.available():
        props = {s.name: _slot_schema(s) for s in action.slots}
        props["why"] = {"type": "string",
                        "description": "One short line: what this step is for."}
        text = action.purpose + (f" AFTERWARDS: {action.expect}" if action.expect else "")
        tools.append({"name": action.id, "description": text,
                      "input_schema": {
                          "type": "object", "properties": props,
                          "required": [s.name for s in action.slots if s.required]}})
    return tools


def _object(**props) -> dict:
    return {"type": "object", "properties": props}


#: The machine tests `simulate` answers (`kernel/athena_kernel/mechanics.py`).
SIMULATE_QUERIES = ("sweep", "mass", "balance", "statics", "beam", "buckle", "stress",
                    "print", "motion", "drive", "modal", "buckling", "thrust", "drag",
                    "topology", "make", "cnc", "thermal", "cooling", "flow",
                    "coupled", "airfoil", "wing", "propeller", "bolts")

#: The full arguments of the queries added with SIMULATION_DYNAMICS.md, answered
#: by `simulate` with `args: {"help": true}`: the tool description holds one line
#: each, inside its 5,200 characters. Their own notes are `docs/sim/*.md`.
SIMULATE_DETAIL = {
    "bolts": (
        "bolts: does a bolted joint slip, open or overload its bolts, in closed form "
        "(read-only; docs/sim/bolts.md). The bolts, one of: screws ([library screw body "
        "names]: axis, position and nominal diameter read off them), positions ([[x, y, z]] "
        "where each crosses the joint face, with axis) or count. axis [x, y, z]: the way the "
        "LOADED part moves to open the joint (for screws, default toward their heads). "
        "interface_at: a point on the face that would slip (needed with screws, or bolts at "
        "different heights, when a force lies along that face). Preload per bolt: preload_n, "
        "or torque_nm + nut_factor (+ d_mm without screws): F = T / (K d). mu, interfaces "
        "(how many faces slip, 1). Load: force_n [x, y, z] with at [x, y, z], and/or "
        "moment_nmm [x, y, z] (N*mm, about any point), in the design's frame. Optional: "
        "proof_n, or proof_mpa / yield_mpa with stress_area_mm2; C (0 to 1, the bolt's "
        "share of an external tension; without it margins run between C = 0 and 1); clamped "
        "([bodies]: a plastic one is said to creep). Each number with its source: "
        "preload_source, mu_source, force_source, ... or one `source`; none is looked up. "
        "Answers per bolt shear, external tension (overturning about the bolts' centroid, "
        "no prying), clamp left, bolt load, and margins (capacity / demand) for slip, "
        "separation and overload, naming what governs; what lacks a figure is NOT "
        "MEASURED. Not modelled: prying, preload loss, fatigue, thread stripping"),
    "cnc": (
        "cnc: what a 3-axis mill would leave of each made body (or `body`), from height "
        "maps of the exact solid (read-only; CNC_SIM.md). Args: setups ([\"+z\", \"-z\"]: "
        "the side the tool comes from), tools ([{name, type: flat | ball | drill, "
        "diameter_mm, flute_mm, stickout_mm, holder_dia_mm, source}]), stock_margin_mm (a "
        "number or {x, y, z, +z, ...}) or stock_body, stock_source, tolerance_mm, source, "
        "grid_mm, orientations (true: each of the six sides alone and the fewest that reach "
        "everything; none is chosen), time_limit_s (default 45); each may come from "
        "`[cnc]` in project.toml. Answers, each with places and faces: unreached (no setup "
        "sees it: undercuts), cutter (inside corners, narrow slots), holder (stickout or "
        "holder stops short), past_flute, volume removed. Lengths are good to the grid step "
        "(stated in the answer). No figure is stored: without tools only undercuts are "
        "measured, without setups only `orientations`. No fixtures, feeds, forces or "
        "toolpaths; G-code is not simulated. A drill plunges only on a bore of its "
        "diameter. Acceptance kinds cnc_unreached, cnc_leftover, cnc_past_flute (max_mm3)"),
    "make": (
        "make: whether each made body can be made as stated (read-only). A body's process "
        "is add_body(..., process=printed | machined | cast | molded), or this call's "
        "`process`; a body with none is named, not judged. Args: body, process, pull (x, "
        "y, z, -z, ... or a vector; not stated: x, y and z each tried, the least undercut "
        "first), min_draft_deg + draft_source, tool_axes (the side each tool comes from, +z from above; default "
        "all six, a 3-axis machine with the part turned), tool_radius_mm + tool_source, time_limit_s (45) - molded and cast: the "
        "UNDERCUT area (a point whose line along the pull meets the body again) and the "
        "area under the draft stated (or in bands under 0.5, 1, 2, 3 deg), with places; "
        "machined: the area no tool axis reaches, sharp inside corners along a tool axis "
        "a round tool cannot cut (count, length, places), inside radii under the tool's. "
        "Printed: `print` slices it. Sampled: a feature narrower than the spacing (given) "
        "can be missed. Acceptance kinds make_undercut (max_mm2), make_draft (max_mm2 "
        "under min_draft_deg), make_unreachable (max_mm2), make_sharp_inside (max)"),
    "topology": (
        "topology: topology optimization (SIMP on a voxel grid; numbers only, no body; the "
        "same arguments to `topology(...)` in a program return the shape as a solid for "
        "add_body, and the run is kept, so it costs nothing again). Args: space (the "
        "region material may fill: a body's name; in a program also a Part solid), fixed "
        "(regions held: body names or \"Body:faces(...)\"), loads ([{at: region, force_n: "
        "[fx, fy, fz]}], the total force; or {at, heat_w} in every one: the shape that carries "
        "that heat best to `fixed`, held at one temperature; k_w_mk + k_source say how hot), keep (regions that stay solid: bosses, bolt "
        "faces, seats), avoid (regions that stay empty: clearances, mating parts), volume "
        "(fraction of the space to fill, default 0.3), min_feature_mm, cell_mm (default "
        "about 24,000 cells), E_gpa + E_source (only scale the compliance; the shape does "
        "not depend on them), poisson (0.3), process (printed | machined | cast | molded "
        "| any: recorded; no manufacturing constraint shapes the result), max_iterations "
        "(120), time_limit_s (default 240) - iterations, why it stopped, the fill "
        "reached, the stiffness against the whole space solid, the fraction left grey, the "
        "grid, and its limits: stiffest for these loads only, stiffness not strength (run "
        "stress on the result). The cells at held and loaded regions stay solid; a load on "
        "no material is NOT MEASURED"),
    "motion": (
        "motion: time-stepped dynamics in MuJoCo (its own process) of the parts as "
        "rigid bodies: mass and centre from `mass`, inertia from each exact solid. "
        "Args: drive {joint: \"hold\" | {path: [[t_s, value], ...]} (minimum jerk "
        "between points) | {torque: v or [[t_s, v]], source} | {servo: {target, kp, "
        "kd, max_torque}} | \"free\"}, payload {body, mass_g, source, at}, duration_s "
        "(1), dt_s (0.0002), start {joint: value}, friction / damping {joint: {value, "
        "source}}, table_friction, base (auto | fixed | table), masses, extra, tip "
        "{body, at}, collisions, frame_acceleration, gravity (true | false | m/s2 down | [x, y, z]), samples, time_limit_s "
        "(default 30), load_case {joint, side, instant, faces, body, fixed}. "
        "springs {joint (a cylindrical one: \"J:turn\" | \"J:slide\"): {stiffness, free_at, "
        "preload, damping, damping_compression / damping_extension (while the value rises / "
        "falls), stop_low, stop_high, stop_stiffness (without it the stop is rigid), curve "
        "[[travel from free_at, force resisting], ...] in place of stiffness, source}}: slider "
        "mm, N/mm, N*s/mm, N; hinge deg, N*m/deg, N*m*s/deg, N*m. Spring push toward +axis = "
        "preload - stiffness x (value - free_at). Acts between the joint's two parts. "
        "{any name: {between: [{body, at: [x, y, z]}, {at} (no body: the ground)], the same "
        "fields}}: a spring and damper in a straight line between two points (as built); "
        "travel = length - free_at (default: the length as built), mm, N, N/mm; push + apart; "
        "damping_compression acts while it shortens; stops are lengths (a rigid one is a strap "
        "or a solid height). In either kind, force: \"=formula\" of travel, speed, t, u, length "
        "replaces stiffness and curve (the push it adds to preload); u a number. Answers "
        "per spring its peak force, travel used, whether and when it reached a stop, and for "
        "one between points the force on each end in world and body axes (at_peak, at_end; "
        "for `stress`: {faces of the mount, point_loads: [{at_mm: at, force_n: force_body_n}]}, which "
        "load_case leaves out); "
        "`statics` with the same springs says where they settle (a `start`). "
        "Answers per joint start, end, range, peak speed, the load it must hold "
        "(statics' sign, gravity and inertia) with its peak and time, what its "
        "shaft carries, the drive's torque; each base's reaction and whether it "
        "lifts off; contacts re-judged on the exact solids; the energy balance; "
        "the full series as a file. status is measured only with a complete "
        "mass, not cut short and energy closing within 1 %; else INCOMPLETE, CUT "
        "SHORT or COARSE STEP. A figure that is your own estimate is used and "
        "named. Gear links are couplings, not teeth in contact.\n"
        "controller {file: \"controllers/<name>.py\" (RATE_HZ, setup(io), "
        "step(t, sensors, state) -> {actuator: command}; log(name, value) is in "
        "scope), rate_hz (wins over RATE_HZ), seed, step_limit_s (default 1), "
        "sensors {name: {kind: encoder | tachometer, joint, counts_per_rev | "
        "counts_per_mm, source}}, actuators {name: {kind: torque, joint, max} | "
        "{kind: dc, joint, motor, transmission {reduction, efficiency, source}} | "
        "{kind: servo, joint, motor}}}: your code runs in a process of its own at "
        "its rate, its commands held between calls: {torque}, {duty: -1..1} or "
        "{volts}, {target_deg}. A motor is drive's figures or \"electrical:<id>\". "
        "A joint has a drive or one actuator. Answers per actuator its torque, the "
        "fraction of the run saturated and when it began, peak and mean current; "
        "every clipped or ignored command with its first time; the step count and "
        "step()'s time on this computer (not a microcontroller's); what was ideal. "
        "A controller that raises or hangs ends the run there, with the line or "
        "the limit; the sensors, commands and log() traces are in the series file.\n"
        "world: \"worlds/<name>.py\" | {file, args, inputs, seed, limits}: YOUR OWN FILE of what is around "
        "the design (ground, things, gravity, wind, water, sky, whatever you write), what it senses and "
        "what counts as working, run unfenced in the engine on the real MuJoCo model (so through "
        "`run_code`), and driven by a person on the design page. args {\"help\": \"world\"} says all of it, "
        "with a worked file."),
    "drive": (
        "drive: whether each joint's motor holds and lifts its load, static (no "
        "time). motors {joint: {type: servo | dc, stall_torque_nm | "
        "stall_torque_kgf_cm, sec_per_60deg | no_load_speed_rpm, voltage_v, "
        "supply_v, stall_current_a, no_load_current_a, kp_nm_per_rad, "
        "kd_nm_s_per_rad, count, transmission {reduction | travel_mm_per_rev, "
        "efficiency}, source} | an electrical.json component id | {body}}; and "
        "statics' pose, payload, force, masses, extra, or sweep (true), steps, "
        "mode to test every pose over the limits; tip {body, at, direction}. "
        "Answers each joint's demanded torque against the motor's stall torque "
        "through its transmission, the worst pose and its margin, the current "
        "to hold, and the force the tip can push with. Tracking needs the loop "
        "gains, which nobody publishes: built-in gains are named as a guess; your "
        "own figures are used and listed with their sources."),
    "modal": (
        "modal: natural frequencies and mode shapes, finite elements (*FREQUENCY). "
        "body, fixed and/or supports [{faces, directions}], bodies (bonded where "
        "they touch), materials {body: ...}, print_frame, modes (6, at most 30), "
        "E_gpa, poisson, density_g_cm3 (each sourced, or one source), mesh_mm, "
        "converge. Each mode's Hz and where it moves most; rigid-body modes of a "
        "free body listed apart. Each figure is used as stated; its source is "
        "listed."),
    "thermal": (
        "thermal: heat conduction, finite elements, in one body or several "
        "bonded ones, settled or over time. body, bodies, k_w_mk (W/(m K)) + k_source, "
        "materials {body: {k_w_mk, k_source}}, temperatures [{faces, temp_c}] (deg C), heat "
        "[{faces, heat_w (total) | flux_w_m2} or {body, heat_w} (made evenly inside it)], "
        "convection [{faces, h_w_m2k, h_source, ambient_c}] (faces() is every face; where "
        "entries overlap the first counts), probes [{point}], mesh_mm, converge. Hottest and "
        "coldest point with the face, each body's, the heat in and out per entry. A face not "
        "named is insulated. h is your figure: `cooling` or `flow` finds it. With nothing "
        "that takes heat away there is no steady state: NOT MEASURED. "
        "k_w_mk may be [kx, ky, kz] (world axes) or {table: [[deg C, k], ...]}. "
        "radiation [{faces, emissivity, emissivity_source, ambient_c}]. contacts [{bodies: [a, "
        "b], r_m2k_w | k_w_mk + thickness_mm (paste, pad), source}]. streams [{faces, h_w_m2k, "
        "h_source, inlet_c, flow_m3_h, flow_source, fluid, direction (\"+x\")}]: air or coolant "
        "that warms as it passes. infill {percent, wall_mm} (a printed body). transient "
        "{duration_s, step_s, start_c (number | \"steady\"), heat_schedule [[s, factor], ...], "
        "repeat_s, limit_c}, with density_g_cm3 and cp_j_kgk (+ _source; or per body in "
        "materials): temperatures over time, the peak and when limit_c is passed. "
        "Thermal stress is `stress` with thermal {these but body, bodies, mesh and "
        "probes, plus expansion_per_k (1/K) + expansion_source, reference_c (the stress-free "
        "temperature), softening [[deg C, share of E, share of yield], ...]; no contacts or "
        "transient}, alone or with loads. Acceptance kind thermal_max"),
    "cooling": (
        "cooling: how well a heat sink, cold plate or bare wall is cooled, from published "
        "correlations, in under a second and with no body drawn. shape: fins | fins_natural "
        "(length_mm along the flow, width_mm, fin_height_mm, fin_mm, gap_mm or count, "
        "base_mm), channels (length_mm, width_mm, channel_width_mm, channel_height_mm, "
        "wall_mm or count, base_mm), plate | plate_natural (length_mm, width_mm); heat_w, "
        "inlet_c, k_w_mk + k_source; fluid (\"air\", \"water\" or a coolant's own figures); "
        "flow_m3_h + flow_source, or curve {points: [[m3/h, Pa], ...], parallel, series, "
        "efficiency, source} with system {pressure_pa, at_flow_m3_h} (what the rest of the "
        "path resists). vary {size: [values]} tries every combination; rank_by (base_c, "
        "resistance_c_w, fluid_power_w, pressure_pa, mass_g with density_g_cm3), "
        "max_base_c, max_pressure_pa, top. Answers base temperature, h, pressure drop, where "
        "the fan settles, and `convection` and `stream` ready for `thermal`. With a stated "
        "flow the tightest fins always win: give the fan's `curve` to size fins"),
    "flow": (
        "flow: air or coolant round the design's own bodies, solved in three dimensions with "
        "its heat (box cells; read-only). bodies (default all), domain {box: [[x, y, z], [x, "
        "y, z]]} | {body: one that fills the fluid's space} | {margin_mm}, inlet_c, fluid, "
        "heat [{body | box, heat_w}], k_w_mk + k_source or materials {body: {k_w_mk}}; fans "
        "[{name, side (\"min x\" ...) + blows (in | out), or box + direction inside, "
        "flow_m3_h | curve {points: [[m3/h, Pa], ...], source}, temp_c}], openings [{side, "
        "box}], sides {\"max y\": wall | open | symmetry | {temp_c}} (default insulated "
        "wall), resistances [{box, pressure_pa, at_speed_m_s, source}] (filters, fin banks "
        "too fine to draw), contacts (as `thermal`), buoyancy (default: when no fan), "
        "turbulence (auto | laminar), cell_mm (number or [x, y, z]; default about 30,000 "
        "cells), probes, planes [{axis, at_mm}] (flow each way: recirculation), converge, "
        "time_limit_s (default 90), max_cells (default 200,000; more runs while memory allows, "
        "about 4.5 kB a cell and 0.5 to 1.3 us a cell a step, heat up to 0.3 ms a cell more at the end, said in `cost`), max_iterations "
        "(solver steps). Answers each body's hottest point, heat and mean h, "
        "each fan's flow and pressure, the outlet's temperature, and the heat balance. Fins "
        "need 4 cells or more a gap: solve one pitch between symmetry sides. Rough where "
        "turbulent (10 to 25 % on channels). pose {joint: deg | mm}: solved there. Each body's "
        "force_n (pressure + friction) and `joints`: what the fluid turns each joint with. "
        "exchange (true, with fans): W/K each body gives the air and the bodies downstream. "
        "detail [{body | box | faces (\"wing:faces(...)\"), cell_mm | level (coarse | normal | fine), "
        "wake (true | mm), why}]: small cells there, cell_mm elsewhere; turns converge on, and "
        "`convergence.bodies` gives each body's force and heat its own error and verdict. moving "
        "[{side | body | faces, velocity_m_s | rpm + axis + at}]: a road, belt or wheel; one not "
        "round about its axis is only roughly right. Box cells make a staircase of a slanted or round "
        "skin: a wing section's lift came out 28 % low and its drag 5 times too high at 200 cells a "
        "chord. Acceptance kind flow_max"),
    "coupled": (
        "coupled: several simulations over one clock, each driving the others (read-only). YOU "
        "pick which, and join them with formulas: a text starting with = where a number would "
        "go. duration_s, step_s (default a hundredth). Any of: "
        "heat {bodies, start_c, k_w_mk, cp_j_kgk, density_g_cm3, heat [{body | faces, heat_w}], "
        "convection [{faces, h_w_m2k, ambient_c}], air [{run, bodies}] (cooled by that `flow` in "
        "runs, one body in another's warm air), radiation, contacts, materials, mesh_mm}; "
        "joints {joint: formula | {target, speed (its top, deg/s), start}}; "
        "or motion {`motion`'s args} (MuJoCo in step; formulas in a drive's torque, a servo's "
        "target, loads {joint: N*m from outside}; a controller also takes sensors {name: {kind: "
        "signal, of: formula}} and outputs {fan: 0} it sets with {\"fan\": {\"value\": 1}}); "
        "states {name: {start, rate (per s), min, max}} (a battery's charge); "
        "signals {name: formula}; "
        "a sprung joint of motion's `springs` reads as motion.<joint>.spring (its push toward "
        "+axis, stops in, damper not), .spring_travel and .spring_speed; one `between` two points "
        "as motion.<its name>.spring (push apart), .spring_length, .spring_travel, .spring_speed, "
        "and its `u` may be a formula, held for the step; "
        "runs {name: {query, args, grid {\"pose.Flap\": [0, 30, 60]}}}: ANY other query, formulas "
        "anywhere in its args, solved again as they change, or once at each grid node and read "
        "between (a query with no grid is solved again at every new input, so a slow one such as "
        "`flow`, `stress` or `thermal` usually wants a grid); or with at (\"end\", seconds, "
        "{max_of: formula}) and report [numbers in its answer]: asked there once the clock stops. "
        "Names in formulas: t, joint.X (.speed), heat.X (hottest; .mean .min .spread), a state, a "
        "signal, <run>.<path in its answer> (air.joints.Flap.load, air.bodies.Fin.force_n[0]), "
        "motion.<joint>.torque_rms, motion.<motor>.current .heat_w, motion.<base>.speed, "
        "output.fan; heat[\"My body\"] with a space. Functions: min max abs sqrt exp log sin cos "
        "(deg) floor clip(x, low, high) table(x, [[x, y], ...]) hyst(x, on, off) last(name, first) "
        "(one step ago: breaks a ring) lag(x, seconds) (first-order lag from x's first value: a "
        "sensor's or actuator's delay, or lift building up on a fast surface, seconds = a "
        "constant x chord / speed), and a if b else c. stress's thermal {field: "
        "\"=heat.field\", expansion_per_k, reference_c, k_w_mk}: the heat at that instant. "
        "limits [{of: formula, max | min}], watch [names], check (true: again at half the step), "
        "time_limit_s (default 120). Defaults a call raises: max_steps (4000), history (25 points a "
        "signal), max_formula_chars (2000); `cost` says what a raised one took. A doubt is cut off "
        "at step_tolerance (0.05 of a signal's range at half the step) and grid_tolerance (0.2 "
        "between grid nodes); a changed one is said in the verdict. code {name: {file: "
        "\"links/x.py\", function (\"link\"), values {key: number | \"=formula\"}, state {start "
        "values}, step_limit_s (5), seed}} is a link where a formula is too small: the project "
        "file's `def link(t, values, state)` returns {name: number}, read as name.key, once an "
        "instant, in a process of its own (not fenced, as controllers). `state` is its memory; it "
        "starts again for the half-step run, so what grows per call should be scaled by the t "
        "passed. Example, a flap that opens when a board is hot: joints "
        "{Flap: {target: \"=60*hyst(heat.Board, 60, 50)\", speed: 90}}, heat {bodies: [Board], air: "
        "[{run: air}], ...}, runs {air: {query: flow, args: {pose: {Flap: \"=joint.Flap\"}, ...}, grid: "
        "{\"pose.Flap\": [0, 20, 40, 60]}}}. Air is steady at each instant: a moving part does not "
        "drag it, so give its speed as wind (a fan's flow_m3_h: \"=...\"): at 0 the air does nothing "
        "to it. `doubts` names what makes an answer unreliable, and each limit's row lists those "
        "that bear on it. Acceptance kind coupled"),
    "print": (
        "print: a layer-by-layer slice of each made body (or `body`) at the stated "
        "printer: layer_mm, line_width_mm, perimeters, overhang_deg (from vertical), "
        "bridge_mm, nozzle_mm, each with `layer_source`, `line_width_source`, ... or one "
        "`source`; one left out comes from `[print]` in project.toml, and what a missing "
        "one decides is NOT MEASURED. bed_z, orientations (true: each of six axes up, "
        "side by side), time_limit_s (default 45) - with places: what is narrower "
        "than a line, short of the perimeters, overhang, bridges and their span, "
        "islands, bed contact, volume. slicer: true adds time, filament, support. "
        "Acceptance kinds print_unprinted, print_overhang, print_islands: a cut slice "
        "can fail one, never pass it"),
    "airfoil": (
        "airfoil: lift, drag and moment of one section, angle by angle to its stall both ways "
        "(a panel method with its boundary layers; read-only). section (\"naca2412\", {points: [[x, y], "
        "...]} from the trailing edge over the top and back, {file: \"x.dat\"} of the project) or body + at "
        "(the section of a wing or blade body at that station, mm along the span, or a blade's RADIUS; "
        "pose, flow, up as `wing`); "
        "reynolds, or chord_mm (a body gives its own) and speed_m_s; alpha_deg (the figures there, and with speed "
        "the loads a mm of span), mach, fluid (air | water | figures, as `cooling`), at_c, ncrit (9: how "
        "quiet the stream is), trip (share of chord where the layer is made turbulent, or [upper, "
        "lower]); pressure_pa or depth_m in a liquid: does it boil. Answers polar rows, cl_max and "
        "alpha_stall_deg (UPPER BOUNDS: measured sections stall sooner), lift slope, zero lift, best "
        "lift over drag, least drag. A new section takes seconds to a minute, then is kept"),
    "wing": (
        "wing: what lifting surfaces do in a stream: wings, tails, foils, fins, rudders, spoilers, sails (a vortex "
        "lattice with each section's own drag and stall; read-only). bodies (default every one made by "
        "`wing(...)`; another solid is sliced; {body, span: \"+Z\"} for an upright one), or surfaces "
        "[{stations [{y_mm, x_le_mm, z_mm, chord_mm, twist_deg, section}], symmetric, controls}] with "
        "no body; speed_m_s; one of alpha_deg (number, or a list for `points`), cl, lift_n. flow "
        "(\"+X\", the way the stream goes at 0 deg), up (\"+Z\"), beta_deg, rates {roll, pitch, yaw: deg/s}, "
        "ground_mm; pose {hinge joint: deg}: a control body turned there is turned in the flow; "
        "controls {name: deg} the same with no joint; trim (a control turned until the pitching "
        "moment is nought) and cg_mm; fluid, at_c, pressure_pa or depth_m (does a liquid boil), "
        "ncrit, trip as `airfoil`; friction (false: seconds, but no profile drag and no stall), "
        "chordwise (8), spanwise (20), reference {area_mm2, chord_mm, span_mm} for the coefficients, detail (every strip). Answers lift, drag, CL, CD, "
        "moments, derivatives, static margin, trim, each surface's force, the angle where a "
        "section first stalls and where along the span (an UPPER BOUND), the turning moment on each control's hinge, "
        "`joints` (what the fluid turns each joint with, as `flow`), and `loads`, one row a body, "
        "ready as `stress`'s loads. `holds` false with `not_held`: stalled, not "
        "converged or read outside its sections. Bodies that are not lifting surfaces are not in it "
        "(`flow`, `drag`). Acceptance kind wing: limits [{of: \"lift_n\", min | max}], any number of the answer by "
        "its dotted path"),
    "propeller": (
        "propeller: a rotor from its blade's own shape: propellers, fans, marine screws, wind and "
        "water turbines (blade element momentum theory with each section's own lift and drag; "
        "read-only). body (default the one made by `blade(...)`; another solid is sliced, with "
        "axis, centre, count), or blade {stations [{r_mm, chord_mm, pitch_deg}], section, hub_mm, tip_mm, count}: "
        "hub_mm and tip_mm are RADII; rpm and speed_m_s (the stream along the shaft, 0 for "
        "hover), numbers or lists (`points`); mode (propeller | turbine). In place of rpm, drive "
        "{kv_rpm_per_v, resistance_ohm, voltage_v, no_load_current_a, source} | a motor as `drive` "
        "takes it | {curve: [[rpm, N*m], ...]} and ratio: the speed where the motor (or a "
        "turbine's load) and the rotor agree, with current. In place of a body, design "
        "{thrust_n | power_w, tip_mm, hub_mm, count, section, cl}: the blade of least induced loss, as "
        "stations for blade(...). fluid, at_c, pressure_pa or depth_m (does a liquid boil), ncrit, "
        "trip as `airfoil`; detail (every ring). Answers thrust, torque, power, efficiency or figure "
        "of merit, tip speed, `joints`, and `loads` ready for `stress` (the fluid's only, not the "
        "spin's own pull). `holds` false with `not_held`: more than 5 % of the thrust stalled or "
        "read outside its sections, or not converged; a STALLED rotor reads far too high. No duct, "
        "no stream across the shaft, no neighbour's wake; a maker's measured table is `thrust`. "
        "Acceptance kind propeller: limits [{of: \"efficiency\", min | max}], any number of the "
        "answer. pose {joint: deg | mm}: solved there. A new blade takes a "
        "minute or more for its sections, then seconds"),
    "buckling": (
        "buckling: linear buckling load factors (*BUCKLE): body, fixed, loads (as "
        "stress), supports, bodies, materials, print_frame, modes (4), E_gpa, "
        "poisson (sourced). The lowest factor and critical load, each mode's "
        "shape; an UPPER BOUND (perfect shape, elastic only)."),
    "thrust": (
        "thrust: propellers from a static thrust table YOU state with its source: "
        "table {rows: [{throttle | rpm, thrust_g | thrust_n, current_a}], source, "
        "voltage_v, disc_diameter_mm}, motors [{name, body, at, axis (the way it "
        "pushes), faces, table}], setting, pose, masses, extra, "
        "air_density_kg_m3 + source. Thrust-to-weight, hover setting and current "
        "(interpolated, never extrapolated: outside the table is NOT MEASURED), "
        "each motor's force as a ready `stress` load; momentum theory's ideal "
        "hover power is a lower bound."),
    "drag": (
        "drag: 1/2 rho v^2 Cd A with A the MEASURED silhouette of the bodies "
        "along `direction` (the way the air moves). cd + cd_source, speed_m_s + "
        "speed_source, air_density_kg_m3 + source, bodies, pose. Without cd, "
        "speed or density: the area and NOT MEASURED."),
}

SIMULATE_HELP = (
    "Test a machine, from the exact solids and the joint records; reads and "
    "changes nothing (a pose is computed, never applied). Every answer is a "
    "number with its assumptions in words. A pose is {joint: degrees or mm}; "
    "joints not named are at 0 (as built); a pose past a joint's limits is "
    "refused. Give the figures you believe are right and say where each came "
    "from in `source`: brief | datasheet | measured | calculated | guess (your "
    "own estimate), then text; they are used and listed in the answer. A figure "
    "you are unsure of can be a range. Queries and their args:\n"
    "- sweep: joints (names or {joint, from, to}; default range the joint's "
    "limits), steps (default 24), mode (each | together), at, ignore "
    "([[part, part, reason]] for what is meant to touch), min_gap_mm, reach "
    "({body, from_point}) - the FIRST COLLISION per pair of parts (step, onset "
    "angle bisected to 0.05, shared volume), and a body's farthest point. A pair "
    "already overlapping at the start is said so; only growth is a collision. "
    "Tested at the steps: a thin obstacle can be missed\n"
    "- mass: pose, masses ({body: {mass_g, source}} for a body with no "
    "material), extra ([{name, mass_g, source, body, at}]) - mass and centre of "
    "mass per body, part and assembly; a body with no mass is MISSING and the "
    "total INCOMPLETE. A bought body weighs what its maker says (`mass_g` with a "
    "source on `add_body`, or `masses`), never a density times its stand-in's "
    "volume\n"
    "- balance: pose, masses, extra, footprint - whether the centre of mass is "
    "over the grounded base (or a stated footprint) and the margin in mm\n"
    "- statics: pose, payload ({mass_g, source, body, at}: `at` is where it "
    "sits in the as-built pose and it moves with `body`), force, joints, masses, "
    "extra, ratings ({joint: {value, source}}), springs - the torque (N*m) or force (N) "
    "each joint must hold, every term with its lever, and what its shaft, "
    "bearing or guide carries besides (force across and along it, moment across "
    "it). Static only; INCOMPLETE if a body outboard has no mass\n"
    "- beam: case (cantilever_tip, cantilever_udl, supported_center, "
    "supported_udl, fixed_center, fixed_udl), section ({rect: [b, h]}, "
    "{circle: d}, {tube: [D, d]} or {body, axis, at, load_along} read from a "
    "body), length_mm, E_gpa, source, load_n or load_n_per_mm, yield_mpa, "
    "self_weight - deflection and nominal bending stress\n"
    "- buckle: section, length_mm, E_gpa, source, yield_mpa, end (pinned, "
    "fixed_free, fixed_pinned, fixed_fixed), load_n - Euler's critical load and "
    "whether it holds\n"
    "- stress: a real linear-static finite-element solve of ONE body (gmsh and ccx "
    "on a copy of the solid; seconds for a small part). body, fixed (face selectors "
    "held in place, e.g. faces(at=\"min x\"): a support or a bolt), loads ([{faces, "
    "force_n: [fx, fy, fz]} (the total, spread over the faces) or {faces, "
    "pressure_mpa} (positive pushes in)]) and/or gravity, E_gpa + E_source, poisson "
    "+ poisson_source, yield_mpa + yield_source (or one `source` for all), mesh_mm "
    "(default by size), converge (again at half the size) - peak von Mises and where, max displacement, "
    "safety factor, the reaction against the load. A peak at a "
    "fixed or loaded face's edge depends on the mesh and is NOT a yield "
    "prediction: judge `peak_away_from_constraints`. Isotropic, linear, no contact but what `contact` states. "
    "Also {faces, point_loads: [{at_mm, force_n, moment_nmm}]}, as `wing` and `propeller` answer: "
    "spread smoothly over those faces with each force and moment kept, and holding nothing "
    "stiff. A bare moment or a missing value is NOT MEASURED, with why\n"
    "No modulus, yield, mass or torque rating is stored anywhere: give yours. "
    "Any number may be {\"range\": [low, high]}: the "
    "query runs at the ends (every combination, at most 4 ranges) and answers "
    "each end's numbers and, for statics ratings, sweep and balance, whether "
    "that holds at every end or depends on the value.\n"
    "Also: motion (drives or controllers/*.py in the loop, "
    "springs, payload, lift-off, contacts, loads), drive (do motors hold and lift it; tip force), modal (natural "
    "frequencies), buckling (load factors), thermal (heat), cooling (heat sinks), flow (fluids), "
    "airfoil (a section's lift and drag), wing (lifting surfaces, tails, foils, rudders: lift, "
    "drag, stall, hinge moments), propeller (propellers, fans, turbines: thrust, torque, matched "
    "to a motor, or designed), coupled (any of these together, each driving the others), thrust "
    "(stated table), drag (area), topology (best shape; topology() builds it), make (draft, "
    "undercut), cnc (milling), print (layer slice at your printer's settings), bolts (does a joint "
    "slip or open). stress also takes bodies (bonded), supports, infill, thermal, point_loads "
    "(forces at points, spread over a face). beam, buckle, stress, modal and buckling take print_frame "
    "(layers weaker across) and orientations; the last three pose and joints ({name: free | held}; "
    "unsaid, bodies that touch are welded). For these, args {\"help\": true} gives the full "
    "arguments. A `motion` with a controller or a `world` (your own surroundings, sensors and checks) and a `coupled` with code run the project's own "
    "Python files, so they go through `run_code` with the same query and args.")


#: Every query this description states in a line of its own answers that line to
#: `args: {"help": true}` too, so a shorter description (the MCP server's core
#: set, `athena_mcp.CORE_DESCRIPTIONS`) can state a query in one line and point
#: there without losing an argument.
for _line in SIMULATE_HELP.split("\n- ")[1:]:
    _query = _line.split(":", 1)[0]
    if _query in SIMULATE_QUERIES:
        SIMULATE_DETAIL.setdefault(_query, _line.split("\n", 1)[0])
SIMULATE_DETAIL["print"] += (
    ". bed_z is the bed's height, by default the body's lowest point. slicer: true also runs a slicer already on this computer (PrusaSlicer, OrcaSlicer "
    "or BambuStudio, found in Applications or on PATH, or AI_CAD_SLICER) on each body "
    "alone, as it stands: estimated print TIME, FILAMENT length and grams, and the "
    "SUPPORT material in it. Also takes infill_pct + infill_source, supports (true or "
    "false) + supports_source, density_g_cm3 (the filament's, for grams) + "
    "density_source, filament_mm (its diameter) + filament_source, slicer_time_limit_s "
    "(default 120); each may come from `[print]` too. What is not stated is the "
    "slicer's own default and is listed as that, as are its speeds and machine. No "
    "slicer, a slicer that fails or times out, no layer_mm, grams with no density and "
    "support with `supports` not stated are NOT MEASURED")
SIMULATE_DETAIL["stress"] += (
    ". mesh_mm defaults from the body's size and is stated; converge says how far each "
    "answer moved; away_mm (how far from the constraints `peak_away_from_constraints` is "
    "read), probes ([{point}]: the stress at the nearest node), and the mesh's size and "
    "count are in the answer. infill {percent, wall_mm (or perimeters and line_width_mm), E_gpa + E_source and "
    "yield_mpa + yield_source of the infill if known, pattern}: a printed body's points "
    "within wall_mm of its surface are solid, deeper ones the infill; the infill's modulus "
    "and strength not stated are ESTIMATED (Gibson-Ashby E x rho^2, 0.3 x yield x "
    "rho^1.5) and named so; the answer gives the wall's and the core's peak stress apart "
    "and the core's safety factor. One body; with print_frame the walls are layered and the "
    "core softer by one factor. thermal {...}: the "
    "stress from temperatures, alone or with loads; its fields are in `thermal`'s own help")
SIMULATE_DETAIL["statics"] += (
    ". springs {joint: {stiffness, free_at, preload, stop_low, stop_high, stop_stiffness, curve, "
    "source}} (as `motion` takes it; slider N/mm, hinge N*m/deg): each sprung row also says its "
    "spring's push at the pose and what is left, and `settles` gives where the sprung joints "
    "(and what gear links tie to them) rest under gravity and the stated loads, stops included, "
    "or that they do not; joints no spring acts on are held at the pose, the grounded part is "
    "fixed; for the ride of a base standing free on its supports, run `motion` until it rests. "
    "force: one {n: [x, y, z], source, body, at} or a list of them. {name: {between: [two {body, at} or {at}], ...}} (a spring between two points, as "
    "`motion` takes it) also settles the joints that move its ends apart, and gives "
    "springs_between: length, force and the force on each end")
#: `pose` and `joints`, the same on all three (docs/sim/fem-joints.md).
for _query in ("stress", "modal", "buckling"):
    SIMULATE_DETAIL[_query] = SIMULATE_DETAIL[_query].rstrip(". ") + (
        ". pose {joint: deg or mm}: the bodies where that pose has them. Loads, supports, "
        "gravity and the answer's positions are in WORLD axes at the pose; face selectors, "
        "probe points and print_frame.build_axis name the body AS BUILT and go with it "
        "(faces(at=\"min x\") is the face at min x as built). joints {name: \"free\" (a pin: "
        "it turns or slides freely) | \"held\" (its motor or lock holds it) | \"welded\" | {as, "
        "faces, stiffness_nm_per_rad or stiffness_n_per_mm + source}}: a joint record between "
        "two of the analysed bodies as what it is; their parts are then not bonded to each "
        "other, and the answer gives the force and moment it carries (stress). The faces that "
        "carry it are read off the solids (a shaft in its bore on the axis; a slide's facing "
        "faces) or named: faces [\"Body:faces(...)\", ...] for each side. A joint not named is "
        "WELDED where the bodies touch, and the summary says so. With a free joint "
        "that nothing else stops there is no resting shape: the answer names it (modal sets "
        "its motion at zero apart)")
#: `contact`, on `stress` alone (docs/sim/fem-contact.md).
SIMULATE_DETAIL["stress"] += (
    ". contact [{between: [\"A:faces(...)\", \"B:faces(...)\"], friction + friction_source, "
    "gap_mm or interference_mm + fit_source, mesh_mm}]: those faces press on each other and may "
    "part or slide, instead of being bonded. friction not stated: frictionless. gap_mm and "
    "interference_mm are along the normal (half a difference of diameters), on top of how the "
    "faces are drawn. mesh_mm: a finer mesh where they touch, needed for a peak pressure. Gives "
    "each contact's force, friction and how much of it is used, area, mean and peak pressure. A "
    "body the contact does not hold (it comes away, slides, turns) is NOT MEASURED naming it. The "
    "time goes with the mesh triangles that touch: small faces, or a larger mesh_mm. Static "
    "only; not with thermal, print_frame, infill or a joint modelled as free or held. No bolt "
    "preload. Needs CalculiX 2.24 or newer: with an older one it is NOT MEASURED, saying so")
#: The layers of a printed part, the same argument in the five queries that take it.
LAYERS_DETAIL = (
    ". print_frame {up (+x, -z, ... or [x, y, z]: the body's own direction that points up on "
    "the bed, so the way its layers stack; build_axis is the same), E_across_gpa + "
    "E_across_source, interlayer_mpa + interlayer_source (tension that parts the layers), "
    "interlayer_shear_mpa + interlayer_shear_source, G_across_gpa + G_across_source, layer_mm "
    "+ layer_source}: E_gpa and yield_mpa are then the figures within a layer. `up` left out "
    "comes from `up` in `[print]` of project.toml (one direction, or [print.up] by body), else "
    "+z; the answer says which, and what `export` format print would put up when that differs. "
    "`print` in the answer: stiffness and strength along and across, the weakest direction, "
    "which strength governs, and the angle of the stress there to the build direction. "
    "orientations: true: the same with each of six axes up, side by side, and which would "
    "change what governs")
for _query, _more in (
        ("stress", ", and the layer that crosses the critical point (needs layer_mm)"),
        ("buckling", "; yield_mpa + yield_source says whether it yields or parts before it buckles"),
        ("modal", "; a frequency has no stress, so only the stiffness counts"),
        ("beam", ". A section given by sizes runs along x with the load along z, and needs `up`. "
                 "poisson: only for layers at an angle to the member"),
        ("buckle", ". A section given by sizes runs along x and needs `up`. poisson: only for "
                   "layers at an angle to the column")):
    SIMULATE_DETAIL[_query] = SIMULATE_DETAIL[_query].rstrip(".") + LAYERS_DETAIL + _more
del _line, _query, _more

#: What `simulate` answers to motion, `args: {"help": "world"}`, with `world_example.py` after it.
WORLD_DETAIL = (
    "motion's world: \"worlds/<name>.py\" | {file | command, args {name: value}, inputs, seed, limits, designs, "
    "values, python}, run through `run_code` {query: \"motion\" | \"coupled\", args: {world: ...}}.\n"
    "THE FILE is Python run in the engine's process, on the model MuJoCo steps. At its top: DESIGN = "
    "\"parts/arm.py\" (or a list; none: any design), MOTION = {motion's args, and world {args, inputs, seed, "
    "limits, designs, values}} and COUPLED = {coupled's args}, so that the file is a whole test; the call's win. It "
    "defines any of build(w) before the model is made, start(w), step(w) before every physics step, finish(w) -> "
    "results. It imports what it likes, from its folder or from `python` (\".venv/bin/python\", an interpreter with "
    "mujoco in it and whatever else: a machine-learning library, its model's weights found with w.file). Or a "
    "folder (worlds/yard/world.py), a scene (.xml, .urdf), or `command` [\"node\", \"yard.js\"], a "
    "program in any language that has the same w over its stdin and stdout (docs/sim/world.md).\n"
    "OTHER DESIGNS of the project in it: designs {name: \"parts/dock.py\" | {design, at_mm, yaw_deg, turn, motion "
    "{its own motion args: controller, drive, springs, base ...}}}. Each has its own masses, joints and motors; "
    "its parts are \"name/part\", its bodies \"name/body\", its joints \"name/joint\", everywhere below. One may be there many "
    "times. w.place(..., design=name) moves one. `controllers` {name: a controller} gives one design several.\n"
    "THINGS: w.add(source, name, at, yaw_deg, turn, scale, up, moves, solid, mass, density, colour) puts in a file "
    "(.glb, .gltf, .obj, .stl, .ply with its pictures; a MuJoCo .xml, a .urdf, or XML as text) or arrays {v, f, uv, "
    "picture, colour}: made by you, by any library, or downloaded into the project. It collides as the pieces it is made of. moves: "
    "True, it falls and is pushed; \"by hand\", w.move(name, at, yaw_deg, turn) puts it where you say each step.\n"
    "CAMERAS: eye = w.camera(name, on, at_mm, forward, up, fov_deg, width, height) in build; eye() -> uint8 "
    "[height, width, 3] lit, shadowed and textured; eye.distances(), eye.things() with eye.names, eye.pixel(point); its "
    "aim and lens can change as it runs. w.sensor(\"eye\", eye, rate_hz=30) gives a controller the picture as a numpy "
    "array. Blur, grain and lens faults are yours to add. What it saw is played on the page.\n"
    "THE OTHER SIMULATIONS: run as `coupled`, with values {name: \"=heat.Motor\"}, w.value(name, default) is that "
    "number now, and world.<name> in any formula is the last w.log(name, number): so heat, flow, wing, stress, states and "
    "code drive the world and it drives them. w.ask(query, **args) asks any of them outright, in build or later, the run waiting.\n"
    "MUJOCO'S OWN: w.spec (an MjSpec holding the design; its parts are bodies by name, the floor is the geom "
    "\"table\"), then w.model and w.data. Whatever they can hold can be there: geoms, height fields, meshes, "
    "textures, a skybox, joints, tendons, flexes, actuators, sensors, fluid density, fields. What is below saves "
    "typing and does nothing they cannot. SI units and world axes, but for arguments in _mm, which are the "
    "design's as-built coordinates.\n"
    "PLACE: w.place(at_mm, yaw_deg, turn), w.body(part), w.geoms(part), w.grip(a, b, mu, ...), w.gravity (read or "
    "set at any time, number or vector).\n"
    "READ: w.t, w.dt, w.parts, w.at(part, point_mm), w.way(part, direction), w.velocity(part, point_mm) -> "
    "(linear, angular), w.touching(part, thing) (a part may be another design's), w.read(a MuJoCo sensor), w.surface(thing, size_m, exact) -> "
    "points, normals, areas, velocities of its skin now.\n"
    "ACT, for this step: w.push(part, force, point_mm | at, torque); arrays [n, 3] of force and at put a pressure "
    "on a surface.\n"
    "SEE: w.ray(origin, direction, reach, design, but) -> {distance, point, normal, name, colour, brightness} or "
    "None; w.rays(origins, directions) -> arrays; w.look(origin, forward, up, fov_deg, width, height) -> (colours, "
    "distances): rays see pictures on things and the sky, not light or shadow (a camera does). w.sky = an array of a 360 x 180 degree picture, a colour, or a function of "
    "directions.\n"
    "SENSE: w.sensor(name, read, rate_hz, delay_s, unit, about, every, to): `read()` is your function, with the "
    "noise, bias, range and failure you give it from w.rng. The controller's step gets it as sensors[name], at that "
    "rate and that late (delay_s may be a function), and never the true state; every=True gives it all that "
    "arrived since its last step; returning w.nothing loses a sample. about says what the reading leaves out, "
    "and is quoted in the answer; to names another controller than the call's own (a design's goes by its design). "
    "What a controller returns under a name that is no actuator's is w.command(name, default, of): a lamp, a "
    "valve, a motor model of yours, a message to another design.\n"
    "A controller is {file}, with `python` if it needs another interpreter, or {command: [...], rate_hz}: any program "
    "that reads a JSON line and writes one (docs/sim/controller.md).\n"
    "A PERSON: w.input(name, rest, low, high, keys {\"w\": 1}, pad \"-axis1\" | \"button0\", script [[t, value], "
    "...]) -> callable. A run uses `inputs` {name: value or [[t, value], ...]} or the script; on the design page "
    "(`page`, Try it) they are the person's keys, sliders or game controller, and the drive is kept in "
    "build/page/<design>.drive.json: that path as `inputs` runs it again.\n"
    "JUDGE: w.check(name, ok, says) (a FAIL stays; a PASS in a run cut short is NOT MEASURED), w.log(name, value), "
    "w.note(what is approximated), w.stop(why), w.arg(name, default), w.file(name) (a path in the project). An "
    "error says the line, the hook and the time.\n"
    "limits are defaults to raise or lower: call_s 20 (one call into the file), build_s 120, drive_s 300, "
    "film_hz 10, film 600 and film_px 320 (a camera's pictures kept), frames_hz 30 and frames 1800 (kept for the page), trace_numbers 200000 (of each log and sensor; past it one "
    "in 2, 4, ...), shape_numbers 1000000, picture_px 2048. What was thinned or not drawn is said.\n"
    "convex: [bodies] | true (an arg of motion) collides them as one hull each, sparing the seconds it takes to "
    "split a hollow body.\n"
    "As a requirement: acceptance kind `run`, {query: \"motion\", args: {world: ...}}. When rigid bodies in MuJoCo "
    "are the wrong model, a script of your own (`run_code` {file}) computes anything and `show` plays it.")


def world_help():
    """`WORLD_DETAIL` and a file that works (`world_example.py`)."""
    return (WORLD_DETAIL + "\n\nA WORKED FILE:\n\n"
            + (Path(__file__).parent / "world_example.py").read_text(encoding="utf-8"))


#: A tool of its own and not a `simulate` query, since it is not read-only: it runs a program.
RUN_CODE = "run_code"
RUN_CODE_HELP = (
    "RUNS A PYTHON FILE OF THE PROJECT ON THIS COMPUTER, WITH NO FENCE: it can read, write and "
    "delete files, use the network and start programs, as any program you start yourself can. So "
    "read a file you did not write before you run it.\n"
    "(1) {query, args}: a `simulate` query, with the same args, that runs the project's code: "
    "`motion` with a controller, or with a `world`: YOUR file of whatever is around the design, "
    "what disturbs it, what its controller senses, and the checks, on the real "
    "MuJoCo model; a person drives the same file on the design page (simulate motion {\"help\": \"world\"} "
    "says how); `coupled` with `code` or a controller.\n"
    "(2) {file, args}: your own script, for a coupling, a search, or a test or simulation that no query "
    "does. In scope: query(name, **args) -> the whole answer as data, with `measured` false and why "
    "when it is NOT MEASURED (the script goes on); variant({P name: value}).query(...) -> the same on a copy "
    "of the design rebuilt with those numbers, the design itself untouched; design() -> its parts, "
    "masses, joints, meshes and a MuJoCo model of it to build on; show(frames, ...) -> what you worked out, "
    "played on the design page; log(name, value), kept even if the script stops; `args` and `seed`; set "
    "`result`. A process of its own (numpy if this Python has it; the file's folder is "
    "importable), stopped with everything it started after time_limit_s (default 300; no most). "
    "args {\"help\": true} with neither says each in full, with an example.\n"
    "The answer: status DONE | STOPPED | ERROR (with the line), result, log, calls, and the "
    "estimates, warnings, doubts and not_measured of the queries it called; `measured` is true "
    "only when it is DONE. What the script computes itself is not checked.")

#: What `run_code` answers to `args: {"help": true}` with neither a file nor a query.
SCRIPT_DETAIL = (
    "A script of the project (`file`) runs top to bottom with these in its scope:\n"
    "query(name, **args): any `simulate` or `measure` query; its whole answer.\n"
    "variant({P name: value}).query(name, **args): the same on a copy rebuilt with those numbers.\n"
    "log(name, value); args; seed; result (set it); file(name), the path of a file of the project.\n"
    "check(name, ok, says, despite): a verdict of your own, ok true, false or None. A PASS that leans on a query "
    "that was cut short, incomplete or not measured reads NOT MEASURED, unless `despite` says why it holds.\n"
    "As a requirement (kind `run`, {query: \"run_code\", file, args}): it is measured again when the script, or "
    "any file it read, has changed.\n"
    "Or `command` [\"node\", \"sim.js\"] in place of `file`: a program in any language, started in the project. It "
    "reads one JSON line {args, seed, project}, then writes lines: {\"call\": \"query\", query, args, values}, answered with "
    "{answer} or {raise}; {log: [name, value]}; {check: {name, ok, says}}; {show: ...}; {done: result}. `python` runs the "
    "file with another interpreter (\".venv/bin/python\").\n"
    "design(**motion args, designs={name: as motion's world}): the design for a simulation of your own. .parts {name: {bodies, mass_g, "
    "com_mm, inertia_g_mm2, base}}, .bodies {name: {mesh: a file of {v, f} in mm, ...}}, .joints {name: {motion, "
    "moving, fixed, axis, origin_mm, min, max}}, .links; .spec() a mujoco.MjSpec of it (SI, Z up, the table at "
    "z = 0) to add to and .compile(); .poses(model, data) {part: pose} for a frame. Any other engine or "
    "arithmetic of yours does as well: these are its numbers.\n"
    "show(frames, things=(), checks=(), follow=None, title=\"\"): a picture of YOUR numbers on the design "
    "page (`page`, Run). frames [{t (s, rising), parts {part or body: [x, y, z (mm), w, x, y, z]}, things {name: "
    "pose}, values {name: number}, colours {part, body or thing: [r, g, b]}, scales {thing: k or [x, y, "
    "z]}}], each optional: heat, wear, growth or level as well as motion. A pose is where the as-built origin went and how it turned; things "
    "[{name, shape: plane | box | sphere | cylinder | capsule | ellipsoid (size in mm, half-lengths and "
    "radii) | mesh (v, f), colour [r, g, b, a], at: pose}]; checks [{name, ok: true | false | None, says}]; "
    "follow: the part the eye goes with.\n"
    "Example, the thinnest bar that bends 1 mm:\n"
    "  low, high = 1.0, 8.0\n  for i in range(12):\n      t = (low + high) / 2\n      "
    "a = variant({'t': t}).query('beam', case='cantilever_tip', section={'body': 'Bar', "
    "'axis': 'x', 'load_along': 'z'}, load_n=10, E_gpa=200, source='brief: steel')\n      low, "
    "high = (t, high) if a['deflection_mm'] > 1 else (low, t)\n  result = high\n"
    "Example, a drop:\n"
    "  import mujoco\n  d = design(base='table'); m = d.spec().compile(); data = mujoco.MjData(m)\n"
    "  frames = []\n  for k in range(500):\n      mujoco.mj_step(m, data)\n      if k % 16 == 0:\n"
    "          frames.append({'t': data.time, 'parts': d.poses(m, data)})\n  show(frames)")

GENERATE_HELP = (
    "Generative design: make the part from what it must do. Build the design with only what "
    "is GIVEN, as bodies (pads and bosses it bolts or mounts by, a ring round each bore, "
    "regions to stay out of); no shape of the part is needed. Then name `keep` (the bodies "
    "it grows around), `fixed` (held), `loads` (total force in N on a region), `avoid`. "
    "Holes through kept bodies are kept clear along their axis and nothing grows past a "
    "flat held face (`clear_holes: false` stops both); put an `avoid` body wherever else "
    "something must go. Keep "
    "what is given small: a ring round each bolt hole, not a whole plate, since a kept body is "
    "weight the shape cannot lose. Loads that never act together get different `case` names; "
    "each then acts alone and the worst counts. For each yield_mpa in materials [{name, E_gpa, "
    "density_g_cm3, yield_mpa, source, process}] one part is sized to be as light as the strength "
    "allows (`limits.min_safety_factor`, else 2), and one stiffer part is grown per value of "
    "`volumes` (share of the free room filled, default 0.07, 0.12) and of `margins_mm` (room "
    "beyond the connections; or give `space`). Each is measured: mass in g, largest "
    "displacement in mm, the stress in MPa that 99.9 % of it is under, the local peak, "
    "safety factor, and for a machined, cast or molded one what `simulate make` measures. "
    "`limits` marks who fails. The answer is one ranked table, a picture and a design file "
    "per alternative under build/generate/; copy the chosen one into parts/ and `build` it. "
    "The design is not changed and no model is called. Buckling and fatigue are "
    "not in it. A figure that cannot be measured is "
    "NOT MEASURED. Takes minutes."
)

STUDY_HELP = (
    "Try values of the design's numbers and compare the test results. `vary` "
    "names numbers the program states in `P`, each with the values to "
    "try (several names give every combination; the design as it is gets a row of its "
    "own). Each variant is the design rebuilt with that value in a CAD kernel of "
    "its own: the design, its file and its history are not changed and no model "
    "is called. `tests`: objects with an `id` and either `kind` (an acceptance "
    "item with `accept`'s fields: PASS, FAIL or NOT MEASURED) or `query` (a "
    "`measure` or `simulate` query) with its `args`; a query's cell shows its "
    "headline numbers, or the ones at the dotted paths in `read` (e.g. "
    "\"total_mass_g\"). With no `tests`: the acceptance list, with `held` where "
    "`check` adds it. A number in a test may be {\"range\": [low, high]}. The "
    "answer is one table (value, volume in mm3, each test, seconds), the values "
    "at which every judging test passed, and the total time. "
    "Variants not reached inside `time_limit_s` (default 300, no most) are listed "
    "as not run. It measures what is asked and searches for "
    "nothing. Reads the design; for a design with a program.")


def core_tools() -> list[dict]:
    return [
        {"name": "state",
         "description": "Read the part as measured right now: bodies with sizes "
                        "and volumes, faces, parameters, the timeline.",
         "input_schema": _object()},
        {"name": "part",
         "description": "Look a real part up in the parts library: a screw, nut, "
                        "washer or hole size, by name and size (\"M3 socket head "
                        "cap screw\", \"M4 hex nut\", \"M3 clearance hole\"). "
                        "Returns its dimensions as numbers with tolerances, where "
                        "each was read, and whether two kinds of source agree. "
                        "Several matches come back as a list to choose from; no "
                        "match says so. Read-only.",
         "input_schema": {"type": "object", "properties": {
             "query": {"type": "string",
                       "description": "a part, a standard, a size"}},
             "required": ["query"]}},
        {"name": "measure",
         "description": "Measure the part as it stands, from its exact solids; "
                        "reads and changes nothing. A target is a body name, a "
                        "point [x, y, z], or a face: {\"body\": \"Case\", "
                        "\"face\": \"+z\"} (the flat face reaching furthest "
                        "that way; top/bottom too) or its index. Queries and "
                        "their args:\n"
                        "- distance: a, b (two targets) - the gap and the "
                        "nearest points\n"
                        "- clearance: a, b (bodies; b optional = every other "
                        "body), required_mm - the gap with a verdict\n"
                        "- interference: a, b (bodies, both optional) - the "
                        "volume they share\n"
                        "- wall_thickness: body, min_mm, region - the thinnest "
                        "wall and where (sampled: it can read a wall thicker "
                        "than it is, never thinner)\n"
                        "- section: plane ({\"z\": 10} or {\"point\": [...], "
                        "\"normal\": [...]}), bodies - area and outline\n"
                        "- fit: body (a placed library part), "
                        "min_engagement_mm, min_clearance_mm",
         "input_schema": {"type": "object", "properties": {
             "query": {"type": "string", "enum": [
                 "distance", "clearance", "interference", "wall_thickness",
                 "section", "fit"]},
             "args": {"type": "object",
                      "description": "the query's arguments, as listed"}},
             "required": ["query"]}},
        {"name": "simulate",
         "description": SIMULATE_HELP,
         "input_schema": {"type": "object", "properties": {
             "query": {"type": "string", "enum": list(SIMULATE_QUERIES)},
             "args": {"type": "object",
                      "description": "the query's arguments, as listed"}},
             "required": ["query"]}},
        {"name": RUN_CODE,
         "description": RUN_CODE_HELP,
         "input_schema": {"type": "object", "properties": {
             "file": {"type": "string", "description": "a .py file of the project, e.g. scripts/x.py"},
             "command": {"type": "array", "items": {"type": "string"},
                         "description": "in place of file: a program of yours in any language"},
             "python": {"type": "string", "description": "the interpreter for file, e.g. .venv/bin/python"},
             "query": {"type": "string", "description": "motion or coupled, in place of `file`"},
             "args": {"description": "the query's arguments; for a script anything, its `args`"},
             "time_limit_s": {"type": "number"},
             "seed": {"type": "integer"}}}},
        {"name": "generate",
         "description": GENERATE_HELP,
         "input_schema": {"type": "object", "properties": {
             "keep": {"type": "array", "items": {"type": "string"},
                      "description": "bodies the part is grown around"},
             "fixed": {"type": "array", "items": {"type": "string"},
                       "description": "where it is held: a body or \"Body:faces(...)\""},
             "loads": {"type": "array", "items": {"type": "object", "properties": {
                 "at": {"type": "string"},
                 "force_n": {"type": "array", "items": {"type": "number"}},
                 "case": {"type": "string", "description": "loads of one case act together"}},
                 "required": ["at", "force_n"]}},
             "avoid": {"type": "array", "items": {"type": "string"},
                       "description": "space it must stay out of"},
             "space": {"type": "string", "description": "optional: the only room it may fill"},
             "volumes": {"type": "array", "items": {"type": "number"}},
             "margins_mm": {"type": "array", "items": {"type": "number"}},
             "materials": {"type": "array", "items": {"type": "object", "properties": {
                 "name": {"type": "string"}, "E_gpa": {"type": "number"},
                 "poisson": {"type": "number"}, "density_g_cm3": {"type": "number"},
                 "yield_mpa": {"type": "number"}, "source": {"type": "string"},
                 "process": {"type": "string", "enum": list(generate.PROCESSES)},
                 "min_feature_mm": {"type": "number"}}}},
             "limits": {"type": "object", "properties": {
                 k: {"type": "number"} for k in generate.LIMIT_FIELDS}},
             "min_feature_mm": {"type": "number"},
             "cell_mm": {"type": "number"},
             "check": {"type": "boolean"},
             "clear_holes": {"type": "boolean"},
             "mesh_mm": {"type": "number"},
             "cells": {"type": "integer"},
             "stress_limit_s": {"type": "number"},
             "solve_limit_s": {"type": "number"},
             "time_limit_s": {"type": "number", "description": "no new shape is started after "
                              "this (default 2400); one under way is finished"}},
             "required": ["keep", "fixed", "loads"]}},
        {"name": "study",
         "description": STUDY_HELP,
         "input_schema": {"type": "object", "properties": {
             "vary": {"type": "object",
                      "description": "{name in P: [values]}"},
             "tests": {"type": "array", "items": {
                 "type": "object",
                 "properties": {"id": {"type": "string"},
                                "kind": {"type": "string",
                                         "enum": list(acceptance.KINDS)},
                                "query": {"type": "string"},
                                "args": {"type": "object"},
                                "read": {"type": "array", "items": {"type": "string"}}},
                 "required": ["id"]}},
             "time_limit_s": {"type": "number"}},
             "required": ["vary"]}},
        {"name": "look",
         "description": "A shaded picture of the part as it stands, from one "
                        "side. For what only an eye judges; read numbers from "
                        "`state` and `measure`.",
         "input_schema": {"type": "object", "properties": {
             "view": {"type": "string", "enum": ["iso", "front", "right", "top"],
                      "description": "default iso"}}}},
        {"name": "accept",
         "description": "Declare the ACCEPTANCE LIST: what the part must be, as "
                        "items the harness measures. Call it before building, "
                        "and again to add an item; an item with an id you "
                        "already used replaces it (and is reported as revised). "
                        "Items are never removed: an item that cannot be met is "
                        "given up at `done`. A number may be {\"range\": [low, "
                        "high]} (its source where that number's source goes): the "
                        "item passes only if it passes at every end. A `guess` is used and "
                        "named. Kinds:\n"
                        + acceptance.kinds_text(),
         "input_schema": {"type": "object", "properties": {
             "items": {"type": "array", "items": {
                 "type": "object",
                 "properties": {
                     "id": {"type": "string",
                            "description": "short name: lower-case, digits, - _"},
                     "says": {"type": "string",
                              "description": "what it asks for, one sentence, "
                                             "in the person's words"},
                     "kind": {"type": "string", "enum": list(acceptance.KINDS)}},
                 "required": ["id", "says", "kind"]}}},
             "required": ["items"]}},
        {"name": "script",
         "description": "Escape hatch: run kernel Python as ONE guarded step when "
                        "no action fits. It runs in a transaction; afterwards "
                        "the kernel checks what you declared in `expect`, and "
                        "a miss rolls the whole script back with the numbers.\n"
                        + guarded_script.EXPECT_HELP,
         "input_schema": {"type": "object", "properties": {
             "code": {"type": "string", "description": "Python, millimetres."},
             "expect": {"type": "object",
                        "description": "The change this script makes; see above. "
                                       "`volume` is required."},
             "why": {"type": "string",
                     "description": "One short line: what this step is for."}},
             "required": ["code", "expect"]}},
        {"name": "check",
         "description": "Measure the part as it stands and list the findings "
                        "with numbers, then the acceptance list item by item, "
                        "then what it measured unasked: bodies that share volume "
                        "as built and each made body's thinnest wall, with where.",
         "input_schema": _object()},
        {"name": "rewind",
         "description": "Change the part built so far by changing its recipe "
                        "(the numbered actions), then replay it with no model "
                        "call. All or nothing: a change that does not build "
                        "leaves the part as it was.\n" + rewind_edit.REWIND_PROTOCOL,
         "input_schema": {"type": "object", "properties": {
             "changes": {"type": "array", "items": {"type": "object"},
                         "description": "At most 6 changes; see the protocol."}},
             "required": ["changes"]}},
        {"name": "ask_user",
         "description": "Ask the person one question and wait for the answer. "
                        "When the answer is one of a few, pass them as `options` "
                        "(2 to 6 short choices): the person taps one, or types "
                        "something else.",
         "input_schema": {"type": "object", "properties": {
             "question": {"type": "string"},
             "options": {"type": "array", "items": {"type": "string"}}},
             "required": ["question"]}},
        {"name": "done",
         "description": "End the run. Refused while a measured acceptance item "
                        "fails. State plainly "
                        "what was built and anything that is not as asked; the "
                        "harness adds each item's measured result.",
         "input_schema": {"type": "object", "properties": {
             "summary": {"type": "string"},
             "give_up": {"type": "array", "description":
                         "Items you could not meet, each with the reason. The "
                         "run then ends as not done.",
                         "items": {"type": "object", "properties": {
                             "id": {"type": "string"},
                             "why": {"type": "string"}},
                             "required": ["id", "why"]}}},
             "required": ["summary"]}},
    ]


PROGRAM_HELP = (
    "Build the WHOLE design as one FreeCAD Part program; it replaces the design "
    "every call (a program that raises changes nothing); to change a few lines of "
    "it, `program_edit`. Millimetres, Z up. Names: "
    "`App`, `Part`, `V(x, y, z)`, `math`; it may import `numpy`, `scipy`, `re`, "
    "`random` (seed it: an unseeded draw is said, since the design would differ "
    "each build), `statistics`, `fractions`, `decimal`, `itertools`, `functools`, "
    "`collections`, `heapq`, `bisect`, `operator`, `copy`, `string`, `dataclasses`, "
    "`enum`, `typing`, `json`, and nothing that reads or writes a file, runs a "
    "program or reaches the network (numpy's and scipy's file functions are "
    "refused). `add_body(name, shape)` puts a solid in "
    "the design, `body(name)` reads one back. COLOUR it: "
    "`paint([bodies], \"orange\" or \"#rrggbb\", finish=)`; finish: plastic, matte, "
    "gloss, metal, brushed, rubber. Parts and joints, nothing defaulted: "
    "`make_part(name, [bodies], grounded=)`, `joint(name, moving=, fixed=, kind=, "
    "origin=, axis=, range=(lo, hi))` (positive turns `moving` right-handed about "
    "`axis`; exactly one grounded part); `link(name, driver, driven, ratio)` ties "
    "joints that turn together (meshed gears: link each pair, ratio negative for "
    "an outside pair, -12/36 for a 12-tooth pinion on a 36-tooth gear; unlinked, "
    "a meshed gear turned alone hits its neighbour); `frame(name, origin, x=, z=)`, "
    "`direction('+X')`. Read-only measurements by body name: `bbox volume overlap "
    "clearance diametral(shaft, bore) farthest(name) angle_from(point, toward) wall "
    "sweep(joint, lo, hi)`, for `assert`s. Finishing, each returns a new shape: "
    "`round_edges(shape, r, which)` and `chamfer_edges(shape, d, which)` (which: "
    "outside, vertical, top, bottom, all), `boss(at, d, h, hole_d=None, axis='+Z')`, "
    "`rib(start_xy, end_xy, h, t, base_z)`, `hole(shape, at, d, depth=None, "
    "axis='-Z')`, `counterbore(shape, at, d, cb_d, cb_depth, depth=None, "
    "axis='-Z')`. A profile easier to constrain than to compute: `s = sketch('xy')` "
    "(or `on=face`), curves `s.outline(points)`, `s.line`, `s.arc(start, through, end)`, "
    "`s.circle(center, r)` drawn roughly, then `s.horizontal vertical parallel "
    "perpendicular tangent equal symmetric coincident on at length distance radius "
    "diameter angle along_u along_v`; `s.extrude(mm)` or `s.revolve(line)` solves it and "
    "returns the solid, and says which points were left free. State the numbers a person might change in a top-level "
    "`P = {\"name\": number, ...}`: they become the design's parameters. "
    "SAY WHAT EACH BODY IS: `add_body(name, shape, kind=)`: `made` (the default: you "
    "design it and it is manufactured), `bought` (a servo, motor, board, bearing: one "
    "purchased unit; its walls are the maker's, its mass the maker's number), `hardware` "
    "(a standard screw, nut, washer), `stock` or `reference`. A stand-in for a library "
    "part says what it stands for, `add_body(name, shape, kind=\"bought\", library=id, "
    "mass_g=, mass_source=\"datasheet: ...\")`, and is told how far its size is from "
    "the part; a bought mass with no `mass_g` is MISSING, never a density guess. "
    "`mount(body, on=, by=[screws])` says what carries a bought body and what holds it: "
    "it is its own part (an assembly's `use` gives it back in `.mounted`), moves with "
    "its carrier, and `held` reads the screws, so a joint a mounted body drives names "
    "that body's part. `library_part(id)` is a real part from the library (find its "
    "id with `part`): `.shape` in its own frame, `.interfaces` (such as shaft or seat: "
    "origin, axis), `.at(origin, x='+X', z='+Z')` the solid placed there, "
    "`.point(name, ...)` / `.axis(name, ...)` an interface after the same move. Screws "
    "and nuts too: `library_part(\"iso-4762-m2\", length_mm=8).at(...)` given straight to "
    "`add_body` is a library fastener, which `held` takes as held by its thread "
    "(a copy, fuse or cut of it is not). The kernel's ready-made operations "
    "(involute gears that mesh, gear trains, hinges, threads, shells, patterns, "
    "text; `catalog` lists them and their slots) are `ops.<id>(slot=value, ...)` "
    "on bodies by name, and `ops.set_material(material, [bodies])` gives bodies "
    "a material. `import_step(\"imports/motor.step\", name=, kind=, at=, rotate=, "
    "part=)` brings in a STEP (or an STL / 3MF mesh) another CAD wrote, from the "
    "project's folder, as bodies (one per solid, named after the file's parts) and "
    "returns their names. `wing()`, `blade()`, `airfoil()`: lifting surfaces, rotors, their "
    "sections (arguments: `catalog`). No "
    "imports beyond math; no other files.")


def program_tool() -> dict:
    return {"name": program_recipe.ACTION,
            "description": PROGRAM_HELP,
            "input_schema": {"type": "object", "properties": {
                "code": {"type": "string",
                         "description": "The whole program, millimetres."},
                "why": {"type": "string",
                        "description": "One short line: what this version changes."}},
                "required": ["code"]}}


PROGRAM_EDIT = "program_edit"


def program_edit_tool() -> dict:
    return {"name": PROGRAM_EDIT,
            "description": (
                "Change part of the program `program` last built, instead of sending it "
                "all again: each edit replaces `old` (copied exactly from the program, "
                "and found exactly once) with `new`, in order, and the whole edited "
                "program then runs as `program` does (a program that raises changes "
                "nothing). Use `program` for a rewrite."),
            "input_schema": {"type": "object", "properties": {
                "edits": {"type": "array", "minItems": 1, "items": {
                    "type": "object", "properties": {
                        "old": {"type": "string",
                                "description": "Text in the program, exactly, occurring once."},
                        "new": {"type": "string", "description": "What replaces it."}},
                    "required": ["old", "new"]}},
                "why": {"type": "string",
                        "description": "One short line: what this version changes."}},
                "required": ["edits"]}}


def apply_edits(code: str, edits) -> tuple[str | None, str]:
    """(the edited program, '') or (None, why not). Each edit's `old` must
    occur exactly once in the program as the earlier edits left it."""
    if not isinstance(edits, list) or not edits:
        return None, "`edits` is a list of {old, new}"
    for n, e in enumerate(edits, 1):
        if not isinstance(e, dict) or not isinstance(e.get("old"), str) \
                or not isinstance(e.get("new"), str):
            return None, f"edit {n} needs `old` and `new`, both text"
        old = e["old"]
        if not old:
            return None, f"edit {n}: `old` is empty"
        count = code.count(old)
        if count != 1:
            head = " ".join(old.split())[:60]
            return None, (f"edit {n}: `old` ({head!r}) occurs {count} times in the "
                          f"program; it must occur exactly once"
                          + (" (copy it exactly, spaces and line breaks included)"
                             if count == 0 else " (include more of the lines round it)"))
        code = code.replace(old, e["new"], 1)
    return code, ""


def tools(mode: str | None = None) -> list[dict]:
    """The whole tool list. Deterministic, so the cached prefix is stable.

    `program` (the default authoring mode): the core tools without `script`,
    plus `program`. `actions`: the core tools plus one tool per catalog action,
    as before 2026-11-27."""
    mode = mode or authoring()
    review = [INTENT_TOOL, CRITIQUE_TOOL] if design_review() else []
    ported = list(agent_tools.SPECS)
    if mode == "actions":
        return core_tools() + review + ported + action_tools()
    return ([t for t in core_tools() if t["name"] != "script"] + review + ported
            + [program_tool(), program_edit_tool()])


# ─── the run ────────────────────────────────────────────────────────────────

def _clip(text, n: int = RESULT_CHARS) -> str:
    text = str(text or "")
    return text if len(text) <= n else "…" + text[-(n - 1):]


class Sized(str):
    """A tool's WHOLE answer that can also say itself in fewer characters
    (FULL_ANSWERS.md §1). A handler returns its whole text; only the caller
    sizes a reply: over MCP `athena_mcp._fit` (20,000 characters, then a file),
    and a caller with a limit through `fit`, which asks `shorter(n)` for the form the
    answer had when its handler cut it itself (the summary kept, the numbers
    cut). Any string operation on it gives a plain `str`, the whole text."""

    def __new__(cls, text, shorter):
        made = super().__new__(cls, str(text))
        made.shorter = shorter
        return made


def fit(text, n: int, shorter_n: int | None = None) -> str:
    """*text* sized to *n* characters for a caller with a limit (the app's
    loop and its workers until 2026-12-08; now the tests' scripted loop,
    `tests/_tool_driver.py`): whole when it fits, else its own shorter form if it has
    one (`Sized`, asked for *shorter_n* characters, else *n*), clipped from
    the front at *n* as every result is."""
    if isinstance(text, Sized) and len(text) > n:
        return _clip(text.shorter(shorter_n or n), n)
    return _clip(text, n)


def _failed(head: str, error) -> Sized:
    """A failed operation's answer: the whole error; its shorter form is the
    one the app's loop had (the error's END, where a traceback says what)."""
    error = str(error or "")
    return Sized(head + error, lambda n: head + _clip(error))


def _ok(stdout, tail: str, notes=()) -> Sized:
    """A built operation's answer: everything the program printed, whole, then
    what the kernel said of it (*notes*, never cut), then *tail*; its shorter
    form keeps the last 600 characters printed, as before."""
    out = str(stdout or "ok")
    said = "".join(f"\n{n}" for n in notes or ())
    return Sized(f"OK. {out}{said}{tail}", lambda n: f"OK. {_clip(out, 600)}{said}{tail}")


def _pairs(args: dict) -> list[tuple[str, float]]:
    """(name, value_mm) from a `user_parameters` call's slots."""
    def items(v):
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return list(v) if isinstance(v, (list, tuple)) else []
    out = []
    for name, value in zip(items(args.get("names")), items(args.get("values_mm"))):
        try:
            out.append((str(name), float(value)))
        except (TypeError, ValueError):
            continue
    return out


def part_answer(args) -> tuple[str, bool]:
    """`part`'s answer. It needs no run, so the MCP server answers it without
    opening one (and so without the kernel)."""
    text = parts_library.part(args.get("query"), runtime._project_folder,
                              research=False)
    if text.startswith("No part in the library"):
        known = agent_tools.board_or_connector(str(args.get("query") or ""))
        if known:
            return known, False
    return text, False


def measure_answer(args) -> tuple[str, bool]:
    """`measure`'s answer. It needs no run: the design reviewer asks it too."""
    query = str(args.get("query") or "").strip()
    given = args.get("args") or {}
    if not isinstance(given, dict):
        return "`args` is an object of the query's arguments.", True
    try:
        answer = llm.measure(query, **given)
    except llm.PipelineCancelled:
        raise
    except llm.PipelineError as exc:
        faults.note(exc)
        return f"Could not measure: {exc}", True
    return json.dumps(answer, default=str), False


def simulate_answer(args, ran=None) -> tuple[str, bool]:
    """`simulate`'s answer, likewise."""
    query = str(args.get("query") or "").strip()
    if query == "script":
        return f"A script is run by a tool of its own, `{RUN_CODE}` (file, args, time_limit_s, seed).", True
    if query not in SIMULATE_QUERIES:
        return f"`query` is one of {', '.join(SIMULATE_QUERIES)}.", True
    given = args.get("args") or {}
    if not isinstance(given, dict):
        return "`args` is an object of the query's arguments.", True
    if query == "motion" and given.get("help") == "world":
        return world_help(), False
    if given.get("help") is True:
        return SIMULATE_DETAIL.get(
            query, f"{query}: its arguments are in this tool's description."), False
    llm.note_progress(f"simulate {query}: running in the CAD kernel")
    try:
        answer = llm.measure(query, **given)
    except llm.PipelineCancelled:
        raise
    except llm.PipelineError as exc:
        faults.note(exc)
        return f"Could not simulate: {exc}", True
    if ran is not None and query == "sweep" and answer.get("sequences"):
        ran.swept = [{"joints": q["joints"], "range": q["range"]} for q in answer["sequences"]]
    return Sized(simulate_text(answer), lambda n: simulate_text(answer, n)), False


class _Run:
    """What one turn holds: the pipeline module, the context and the counters."""

    # Defaults for a run built without `__init__` (a test does): no head start,
    # nothing measured ahead. `spawn` None means `_now`.
    spawn = None
    precomputed: dict = {}
    pending: dict = {}
    _taken = None

    def __init__(self, pl, ctx, run, sess):
        self.pl, self.ctx, self.run, self.sess = pl, ctx, run, sess
        self.calls = self.actions = self.failures = 0
        # what the last program printed and what the kernel said of it
        # (`notes`: an unseeded random draw, an operation caught), for
        # `build` over MCP, which answers in a shape of its own
        self.printed, self.notes = "", []
        self.summary = ""
        self.finished = False
        self.refusals = 0
        self.picture = None
        # The design review (`design_review()`): how many builds have
        # succeeded, which one was last looked at and last critiqued.
        self.intent: list[dict] | None = None
        self.builds = self.looked_at = self.critiqued_at = 0
        self.critique_record: dict | None = None
        self.settled: list = []
        #: Each acceptance item's deep result, kept by the design it was
        #: measured on and the item (`results`); the last call's counts.
        self._kept: dict = {}
        #: The files each of those was measured with besides the design, and the last check's together.
        self._read: dict = {}
        self.read: dict = {}
        #: Answers measured ahead, on copies, while the model thought
        #: (`precompute.py`), by the same keys as `_kept`; taken, never counted
        #: as reused.
        self.precomputed: dict = {}
        #: key -> an Event, set when the head start measuring it is done: a
        #: call that needs the same thing waits for it rather than measure it
        #: a second time beside it.
        self.pending: dict = {}
        #: `spawn(fn)` starts *fn* and returns a function that gives its value.
        #: The MCP server sets it to run a check's independent measurements at
        #: once; unset, it runs *fn* now, in order, as it always did.
        self.spawn = _now
        self._taken = None
        self.reused_items = self.measured_items = 0
        #: The acceptance list, the same list object the context and the
        #: session hold, so what is declared is what is saved.
        self.items = ctx.acceptance
        if ctx.plan is None:
            ctx.plan = {"parameters": [], "steps": [], "design_intent": {}}
        ctx.plan.setdefault("parameters", [])
        ctx.plan.setdefault("steps", [])
        #: The ported tools' state (`agent_tools.py`): pages fetched this run
        #: for the quote check, facts checked, chats started; `client_asks` is
        #: set by the MCP server, whose client asks the person itself.
        self.sources: list = []
        self.facts: list = []
        self.chats_started = 0
        self.client_asks = False
        #: Set by the MCP server (owner, 2026-11-29: "only report and let
        #: Claude Code decide"): `done` reports what is failing, unmeasured
        #: or given up and ENDS the run; it never refuses and never keeps
        #: the run open. A research arm leaves it False.
        self.client_decides = False
        #: The design's file, when the MCP server named one (`project_files.py`,
        #: ENGINEERING_MCP.md section 4): the program is the FILE's text, and
        #: `program`, `program_edit`, `undo` and `rewind` write it back. None
        #: for a scratch design and in a research arm.
        self.file = None
        self.history: list = []

    # each handler returns (text, is_error)

    def state(self, _args):
        self.ctx.refresh_state()
        return self.ctx.state_text, False

    def measure(self, args):
        return measure_answer(args)

    def simulate(self, args):
        query = str(args.get("query") or "").strip()
        given = args.get("args")
        if query in SIMULATE_QUERIES and isinstance(given, dict) and ranges.has(given):
            return self._simulate_ranged(query, given)
        return simulate_answer(args, self)

    def _simulate_ranged(self, query, given):
        """`simulate` at every end of the ranges in its arguments (`ranges.py`)."""
        try:
            found = ranges.checked(given)
        except ValueError as exc:
            return str(exc), True
        rows, warnings = [], []
        for end in ranges.ends(found):
            at = ranges.label(end)
            llm.note_progress(f"simulate {query} at {at}")
            try:
                answer = llm.measure(query, **ranges.at(given, end))
            except llm.PipelineCancelled:
                raise
            except llm.PipelineError as exc:
                rows.append((at, None, f"could not simulate: {exc}"))
                continue
            rows.append((at, ranges.verdict_of(query, answer),
                         ranges.headline(query, answer)))
            warnings += [w for w in (answer.get("warnings") or []) if w not in warnings]
        return Sized(ranges.report(query, rows, warnings, given),
                     lambda n: ranges.report(query, rows, warnings, given, n)), False

    def run_code(self, args):
        """What runs the project's own Python: a file asking queries of the design
        (`script_run.py`), or one `simulate` query with a controller or code links."""
        if not args.get("file") and not args.get("command") and not args.get("query") and (args.get("args") or {}) == {"help": True}:
            return SCRIPT_DETAIL, False
        if args.get("query"):
            if args.get("file"):
                return "Give `file` (a script) or `query` (one simulation), not both.", True
            return self.simulate({"query": args["query"], "args": args.get("args")})
        return script_run.handle(self, args, text=lambda out: Sized(
            simulate_text(out), lambda n: simulate_text(out, n)))

    def generate(self, args):
        """Candidate parts grown from connections and loads (`generate.py`)."""
        return generate.handle(self, args, measure=_measure)

    def study(self, args):
        """Values of `P` against test results, on copies (`study.py`)."""
        return study.handle(self, args, measure=_measure, held=held_gate())

    def look(self, args):
        view = str(args.get("view") or "iso").strip().lower()
        if view not in LOOK_VIEWS:
            return f"view is one of {', '.join(LOOK_VIEWS)}.", True
        if not (self.ctx.state or {}).get("bodies"):
            return "There is nothing to look at yet: the design has no body.", True
        path = llm.LOG_DIR / f"look-{self.calls}-{view}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        try:
            reply = llm.send_request_to_fusion("render", render={view: str(path)},
                                               timeout=LOOK_SECONDS)
        except llm.PipelineCancelled:
            raise
        except llm.PipelineError as exc:
            return f"No picture: {exc}", True
        if not path.exists():
            return f"No picture: {reply.get('error') or 'the CAD drew none'}", True
        self.picture = path
        self.saw_picture()
        return f"The part from the {view}, as it stands.", False

    def saw_picture(self):
        """The latest build has been looked at (`look`, or the MCP `render`)."""
        self.looked_at = self.builds

    def built(self):
        self.builds += 1

    def intent_(self, args):
        features = args.get("features")
        if not isinstance(features, list) or not 3 <= len(features) <= 12 or not all(
                isinstance(f, dict) and str(f.get("feature") or "").strip()
                and str(f.get("why") or "").strip() for f in features):
            return ("`intent` takes 3 to 12 features, each {feature, why}: what a real "
                    "one of these has."), True
        self.intent = [{"feature": " ".join(str(f["feature"]).split()),
                        "why": " ".join(str(f["why"]).split())} for f in features]
        self.run.log(AGENT, {"tool": "intent"}, {"features": self.intent})
        return ("Intent noted: " + "; ".join(f["feature"] for f in self.intent)
                + ". Build it, look at it, and critique it against this list."), False

    def critique(self, args):
        if not self.builds:
            return "There is nothing built to critique yet.", True
        if self.looked_at != self.builds:
            return ("Look at the design as it stands first (`look`): the critique is "
                    "of what you see, after your last build."), True
        features, issues = args.get("features"), args.get("issues")
        if not isinstance(features, list) or not isinstance(issues, list):
            return "`critique` takes `features` and `issues` (lists).", True
        said = {" ".join(str(f.get("feature") or "").split()).lower(): f
                for f in features if isinstance(f, dict)}
        missing = [f["feature"] for f in (self.intent or [])
                   if f["feature"].lower() not in said]
        if missing:
            return ("Say for every intent feature whether it is present: missing "
                    + "; ".join(missing) + "."), True
        absent = [k for k, f in said.items() if f.get("present") is False
                  and not str(f.get("why") or "").strip()]
        if absent:
            return ("A feature that is not present needs `why`: " + "; ".join(absent)
                    + ". Or build it and look again."), True
        if any(not isinstance(i, dict) or not str(i.get("issue") or "").strip()
               or not str(i.get("why_it_stays") or "").strip() for i in issues):
            return "Each issue needs `issue` and `why_it_stays`.", True
        self.critiqued_at = self.builds
        self.critique_record = {"features": features, "issues": issues, "build": self.builds}
        self.run.log(AGENT, {"tool": "critique"}, self.critique_record)
        present = sum(1 for f in features if isinstance(f, dict) and f.get("present"))
        return (f"Critique noted: {present}/{len(features)} intent features present, "
                f"{len(issues)} issue(s) left. Fix what you can; `done` accepts this "
                f"critique until the next build."), False

    def take_picture(self):
        """The picture `look` just drew, once: it goes into that tool result."""
        picture, self.picture = self.picture, None
        return picture

    def part(self, args):
        return part_answer(args)

    def findings(self):
        return design_checks.physical_findings(self.ctx.state)

    def results(self, deep: bool, found=None):
        """The acceptance list against the part as it stands. *deep* also asks
        the kernel the geometric questions (a gap, an overlap, a wall), which
        take a moment; the cheap pass is arithmetic over the state."""
        if not deep:
            return acceptance.evaluate(self.items, self.ctx.state, measure=None,
                                       held=False)
        # Each item's measurement is kept against the design it was made on:
        # the same design and the same item give the same answer. A `done`
        # straight after a `check` (every exp5 run), a second `check` with
        # nothing built between, and a `check` after an `accept` that changed
        # one item (exp6) measured everything again: 41% of exp5's kernel
        # time in check and done measured a design that had not changed.
        out: list = []
        design = design_hash(self.ctx.state)
        units = list(self.items)
        if held_gate() and not any(i["kind"] == "held" for i in units):
            units.insert(0, None)            # the harness's own `held` item
        reused = 0
        plan, started = [], {}
        for n, unit in enumerate(units, 1):
            llm.note_progress(
                f"check: item {n} of {len(units)} "
                f"({'held and take-apart' if unit is None else unit.get('id', '?')})",
                n - 1, len(units))
            key = unit_key(design, unit)
            if key in self._kept and files_read.changed(self._read.get(key)):
                del self._kept[key]              # a file it was measured with is not as it was
            if key in self._kept:
                reused += 1
                plan.append((key, self._kept[key], None))
            elif self._take_precomputed(key) is not None:
                # measured while the model was thinking (`precompute.py`): the
                # same measurement, counted as measured now, as it was
                plan.append((key, self._taken, None))
            elif key in started:
                reused += 1                  # the same item twice: measured once
                plan.append((key, None, started[key]))
            else:
                state = self.ctx.state
                asked = Measure(self)
                self._read[key] = asked.read
                started[key] = (self.spawn or _now)(
                    lambda unit=unit, state=state, asked=asked: acceptance.evaluate(
                        [] if unit is None else [unit], state, measure=asked,
                        held=unit is None))
                plan.append((key, None, started[key]))
        for key, got, join in plan:
            if join is not None:
                got = join()
            if key not in self._kept:
                if len(self._kept) > 512:
                    self._kept.clear()
                    self._read = {k: self._read[k] for k, _, _ in plan if k in self._read}
                self._kept[key] = got
            out += got
        self.reused_items, self.measured_items = reused, len(units) - reused
        self.read = {k: v for key, _, _ in plan for k, v in self._read.get(key, {}).items()}
        return out

    def _take_precomputed(self, key):
        """A measurement a head start made (or is making: wait for it); the
        value is left in `_taken` and returned, None when there is none."""
        wait = self.pending.get(key)
        with timing.waiting("precompute"):
            while wait is not None and not wait.wait(0.25):
                llm.raise_if_cancelled()
        self._taken = self.precomputed.pop(key, None)
        if self._taken is not None:
            timing.note("precomputed")
        return self._taken

    def acceptance_line(self) -> str:
        """One line after an operation, once there is a list to report on."""
        if not self.items:
            return ""
        return "\n" + acceptance.digest(self.results(deep=False))

    def check(self, _args):
        self.ctx.refresh_state()
        # With a `spawn` (the MCP server's), the unasked facts are measured
        # beside the acceptance items, not after them; the answer is the same.
        ahead = (self.spawn(self.unasked_facts) if self.spawn not in (None, _now) else None)
        found = self.findings()
        lines = [f"note {f.code}: {f.text}" for f in found]
        out = llm.state_digest(self.ctx.state) + ("\n" + "\n".join(lines) if lines else "")
        if self.items:
            out += "\n" + acceptance.report(self.items, self.results(deep=True))
            if self.reused_items and not self.measured_items:
                out += ("\n(Nothing has changed since the last check, so these "
                        "are its measurements.)")
            elif self.reused_items:
                out += (f"\n({self.reused_items} item(s) were measured before on "
                        f"this same design and are reused; {self.measured_items} "
                        f"measured now.)")
        else:
            out += ("\nThere is no acceptance list yet: declare it with "
                    "`accept` before `done`.")
        facts = ahead() if ahead is not None else self.unasked_facts()
        if facts:
            out += ("\nMEASURED WITHOUT BEING ASKED (facts, no verdict):\n"
                    + "\n".join(f"- {line}" for line in facts))
        return out, False

    def unasked_facts(self) -> list[str]:
        """`design_checks.measured_facts` for the design as it stands, kept
        against that design so a second `check` with nothing built between
        measures nothing again (`AI_CAD_FACTS`, `design_checks.facts_on`)."""
        if not design_checks.facts_on() or not (self.ctx.state or {}).get("bodies"):
            return []
        design = design_hash(self.ctx.state)
        key = (design, "unasked facts")
        if key not in self._kept:
            llm.note_progress("check: shared volume and the thinnest walls", 0, 1)
            if self._take_precomputed(key) is not None:
                self._kept[key] = self._taken
            else:
                self._kept[key] = design_checks.measured_facts(self.ctx.state, _measure)
        return self._kept[key]

    def accept(self, args):
        merged, _, notes = acceptance.merge(self.items, args.get("items"))
        self.items[:] = merged
        self.ctx.refresh_state()
        out = (f"The acceptance list holds {len(self.items)} item(s)."
               + ("".join(f"\n{n}" for n in notes)))
        if self.items and all(i["kind"] == "stated" for i in self.items):
            out += ("\nNo item has a number the harness can measure, so "
                    "nothing will be checked at `done`.")
        return out + "\n" + acceptance.digest(self.results(deep=False)), False

    def ask_user(self, args):
        question = str(args.get("question") or "").strip()
        if not question:
            return "ask_user needs a `question`.", True
        options = runtime.clean_options(args.get("options"))
        return (runtime.ask_user(question, options) if options
                else runtime.ask_user(question)), False

    def done(self, args):
        said = str(args.get("summary") or "").strip() or "Done."
        give_up, bad = acceptance.parse_give_up(args.get("give_up"))
        notes: list[str] = []
        if bad:
            if not self.client_decides:
                return "`done` REFUSED: " + "; ".join(bad) + ".", True
            notes.append("Not used (`give_up`): " + "; ".join(bad) + ".")
        if (design_review() and self.builds and self.critiqued_at != self.builds
                and not self.client_decides):
            self.refusals += 1
            return ("`done` REFUSED: the design as it stands has not been critiqued. "
                    "`look` at it, then `critique` it against your `intent` list."
                    if self.intent else
                    "`done` REFUSED: state what a real one has with `intent`, then "
                    "`look` at the design and `critique` it."), True
        if self.actions and not self.items:
            if not self.client_decides:
                return ("`done` REFUSED: this turn built the part and declared no "
                        "acceptance list. Call `accept` with the numbers the "
                        "request asked for, check the part against them, then call "
                        "`done` again."), True
            notes.append("No acceptance list was declared, so nothing was measured "
                         "against the request.")
        self.ctx.refresh_state()
        results = self.results(deep=True)
        why = acceptance.refusal(results, give_up)
        if why:
            if not self.client_decides:
                self.refusals += 1
                return why, True
            known = {r.id for r in results} | {r.id.split(":", 1)[0] for r in results}
            gone = {g["id"] for g in give_up}
            failing = [r.id for r in results if r.status == acceptance.FAIL
                       and r.id not in gone and r.id.split(":", 1)[0] not in gone]
            if failing:
                notes.append(f"{len(failing)} measured item(s) fail: "
                             + ", ".join(failing) + ". The run ends as not done and "
                             "records that; nothing was held back.")
            strays = [g["id"] for g in give_up if g["id"] not in known]
            if strays:
                notes.append("Not on the list (ignored): " + ", ".join(strays) + ".")
        settled = acceptance.settle(results, give_up)
        self.settled = settled
        if not self.ctx.recipe:
            said += " (Nothing was built.)"
        block = acceptance.report(self.items, settled)
        unmeasured = [r.id for r in settled if r.status == acceptance.UNMEASURED]
        if unmeasured and self.client_decides:
            notes.append("Not measured (no verdict either way): "
                         + ", ".join(unmeasured) + ".")
        self.summary = said + ("\n\n" + block if block else "")
        self.finished = True
        return "Run ended." + "".join("\n" + n for n in notes), False

    def rewind(self, args):
        ctx = self.ctx
        changes = args.get("changes")
        if not ctx.recipe:
            return "There is nothing built to rewind: build with the actions.", True
        rewound = rewind_edit.apply(ctx.recipe, ctx.plan, changes)
        if isinstance(rewound, str):
            return (f"REFUSED: {rewound} Keep every change that was right and "
                    f"fix only what this names."), True
        base_plan = json.loads(json.dumps(ctx.plan))
        base_recipe = [dict(e) for e in ctx.recipe]
        ok, why = recipe_runs.build_rewind(ctx, base_plan, base_recipe, rewound)
        if not ok:
            return f"DID NOT BUILD: {why}", True
        self.actions += len(rewound.changed)
        self.built()
        wrote = ""
        if self.file is not None:
            program = next((e["args"].get("code") for e in ctx.recipe
                            if e.get("action") == program_recipe.ACTION), None)
            wrote = self.write_file(program) if program else ""
        return ("Changed the part: " + "; ".join(rewound.lines[:6])
                + ". " + llm.state_digest(ctx.state)
                + (f"\n{wrote}" if wrote else "") + self.acceptance_line()), False

    def action(self, action_id, args):
        pl, ctx = self.pl, self.ctx
        action = fusion_actions.get(action_id)
        slots = {k: v for k, v in args.items() if k != "why"}
        why = " ".join(str(args.get("why") or "").split())
        args = recipe_runs._resolve_slot_names(
            action, fusion_actions.normalise_args(action, dict(slots)), ctx)
        try:
            script = fusion_actions.render(action, args)
        except fusion_actions.ActionError as exc:
            return f"REFUSED: {exc}", True
        script, _ = llm.normalise_script(script)
        problem = llm.check_script(script)
        if problem:
            return f"REFUSED before the CAD: {problem}", True
        runtime.emit("tool", agent="geometryAgent", tool="run_action", step=self.calls)
        runtime.emit("script", agent="geometryAgent", code=script)
        before_len = llm.timeline_len(ctx.state)
        before_params = recipe_runs._param_names(ctx.state)
        response = pl.run_script_in_fusion(script)
        status = response.get("status", "failure")
        ctx.state = response.get("state") or ctx.state
        ctx.state_text = llm.format_state_for_prompt(ctx.state)
        error = response.get("error")
        runtime.emit("script_result", ok=status == "success",
                stdout=response.get("stdout", ""), error=error)
        runtime.emit("state", state=ctx.state, state_text=ctx.state_text)
        if response.get("render_updated"):
            runtime.emit("render")
        self.run.log(AGENT, {"tool": "action", "action": action_id,
                             "args": slots, "why": why},
                     {**response, "script": script})
        if status != "success":
            self.failures += 1
            return _failed("FAILED, and the part is unchanged: ", error), True
        self.actions += 1
        self.built()
        steps = ctx.plan["steps"]
        steps.append(f"[{action_id}] {why or action.purpose}")
        number = len(steps)
        seq = ctx.build_seq
        ctx.build_seq += 1
        ctx.recipe.append({"seq": seq, "action": action_id,
                           "args": recipe_runs._recipe_args(action_id, slots),
                           "timeline_before": before_len,
                           "params_before": before_params, "plan_step": number})
        if before_len is not None:
            ctx.rewind_points[number] = (before_len, before_params, seq)
        if action_id == "user_parameters":
            known = {p.get("name"): p for p in ctx.plan["parameters"]}
            for name, value in _pairs(slots):
                if name in known:
                    known[name]["value_mm"] = value
                else:
                    ctx.plan["parameters"].append(
                        {"name": name, "value_mm": value, "description": ""})
        tail = f"\n{llm.state_digest(ctx.state)}" + self.acceptance_line()
        return _ok(response.get("stdout"), tail, response.get("notes")), False

    def script(self, args):
        """A free-form kernel script, guarded by what it declares (MAX-45)."""
        pl, ctx = self.pl, self.ctx
        code, expect = str(args.get("code") or ""), args.get("expect")
        why = " ".join(str(args.get("why") or "").split())
        problem = guarded_script.check_declaration(expect)
        if problem:
            return f"REFUSED: {problem}", True
        code, _ = llm.normalise_script(code)
        problem = llm.check_script(code)
        if problem:
            return f"REFUSED before the CAD: {problem}", True
        runtime.emit("tool", agent="geometryAgent", tool="run_script", step=self.calls)
        runtime.emit("script", agent="geometryAgent", code=code)
        before_len = llm.timeline_len(ctx.state)
        before_params = recipe_runs._param_names(ctx.state)
        response = pl.run_script_guarded(code, expect)
        ok = response.get("status") == "success"
        ctx.state = response.get("state") or ctx.state
        ctx.state_text = llm.format_state_for_prompt(ctx.state)
        runtime.emit("script_result", ok=ok, stdout=response.get("stdout", ""),
                error=response.get("error"))
        runtime.emit("state", state=ctx.state, state_text=ctx.state_text)
        if response.get("render_updated"):
            runtime.emit("render")
        post = response.get("postconditions") or {}
        self.run.log(AGENT, {"tool": "script", "why": why, "expect": expect,
                             "shape": guarded_script.shape(code)},
                     {**response, "script": code})
        guarded_script.log(llm.LOG_DIR, run=self.run.run_dir.name, code=code,
                           expect=expect, violated=post.get("violated"),
                           outcome=("ok" if ok else "rolled_back" if post.get("violated")
                                    else "error"))
        text, bad = guarded_script.result_text(response, clip=lambda s, n=0: str(s or ""))
        text = Sized(text, lambda n, r=response: guarded_script.result_text(r)[0])
        if not ok:
            self.failures += 1
            return text, True
        self.actions += 1
        self.built()
        steps = ctx.plan["steps"]
        steps.append(f"[{guarded_script.ACTION}] {why or 'a guarded script'}")
        number = len(steps)
        seq = ctx.build_seq
        ctx.build_seq += 1
        ctx.recipe.append({"seq": seq, "action": guarded_script.ACTION,
                           "args": {"code": code, "expect": expect},
                           "timeline_before": before_len,
                           "params_before": before_params, "plan_step": number})
        if before_len is not None:
            ctx.rewind_points[number] = (before_len, before_params, seq)
        tail = ("".join(f"\n{n}" for n in response.get("notes") or ())
                + f"\n{llm.state_digest(ctx.state)}" + self.acceptance_line())
        return Sized(text + tail, lambda n, s=text.shorter: s(n) + tail), False

    def program(self, args, keep_history=True):
        """The whole design as one FreeCAD Part program (`program_recipe.py`).
        *keep_history*: the program it replaces is kept for `undo`."""
        pl, ctx = self.pl, self.ctx
        code = str(args.get("code") or "")
        why = " ".join(str(args.get("why") or "").split())
        if not code.strip():
            return "`program` needs the whole program as `code`.", True
        if design_review() and self.intent is None:
            return ("REFUSED: first say what a real one of these has with `intent`; "
                    "then build it."), True
        try:
            stated = program_recipe.params(code)
            program_recipe.library_calls(code)          # it parses
        except program_recipe.ProgramError as exc:
            faults.note(faults.of(exc, "parse"))
            return f"REFUSED: {exc}", True
        runtime.emit("tool", agent="geometryAgent", tool="run_program", step=self.calls)
        runtime.emit("script", agent="geometryAgent", code=code)
        before_len = llm.timeline_len(ctx.state)
        before_params = recipe_runs._param_names(ctx.state)
        try:
            response = program_recipe.run(code, pl.run_script_in_fusion)
        except program_recipe.ProgramError as exc:
            faults.note(faults.of(exc, "resolve"))
            return f"REFUSED: {exc}", True
        ok = response.get("status") == "success"
        ctx.state = response.get("state") or ctx.state
        ctx.state_text = llm.format_state_for_prompt(ctx.state)
        error = response.get("error")
        runtime.emit("script_result", ok=ok, stdout=response.get("stdout", ""), error=error)
        runtime.emit("state", state=ctx.state, state_text=ctx.state_text)
        if response.get("render_updated"):
            runtime.emit("render")
        self.run.log(AGENT, {"tool": "program", "why": why, "params": stated},
                     {**response, "script": code})
        if not ok:
            self.failures += 1
            return _failed("FAILED, and the design is as it was: ",
                           str(error or "").replace("<fusion_script>", "<harness>")), True
        self.actions += 1
        self.built()
        st = ctx.state or {}
        parts = [c.get("name") for c in st.get("components") or []]
        joints = [j.get("name") for j in st.get("joints") or []]
        line = f"[{program_recipe.ACTION}] {why or 'the whole design'}"
        if parts:
            line += (f" (an assembly of separate parts: {', '.join(map(str, parts))}"
                     + (f"; joints: {', '.join(map(str, joints))})" if joints else ")"))
        steps = ctx.plan["steps"]
        steps.append(line)
        number = len(steps)
        seq = ctx.build_seq
        ctx.build_seq += 1
        # The program replaces the design, so it is the whole recipe: the
        # entries before it built nothing that is still there.
        replaced = next((e["args"].get("code") for e in ctx.recipe
                         if e.get("action") == program_recipe.ACTION), None)
        if keep_history and replaced:
            agent_tools.remember_program(self.sess, replaced)
        ctx.recipe[:] = [{"seq": seq, "action": program_recipe.ACTION,
                          "args": {"code": code},
                          "timeline_before": before_len,
                          "params_before": before_params, "plan_step": number}]
        ctx.plan["parameters"] = [{"name": k, "value_mm": v, "description": "P"}
                                  for k, v in stated.items()]
        if before_len is not None:
            ctx.rewind_points = {number: (before_len, before_params, seq)}
        wrote = self.write_file(code)
        tail = (f"\n{llm.state_digest(ctx.state)}"
                + (f"\n{wrote}" if wrote else "") + self.acceptance_line())
        self.printed = str(response.get("stdout") or "")
        self.notes = [str(n) for n in response.get("notes") or ()]
        return _ok(response.get("stdout"), tail, self.notes), False

    def write_file(self, code: str) -> str:
        """Make the design's file hold *code* (it just built). A sentence for
        the answer, or '' when there is no file or it already says this."""
        if self.file is None:
            return ""
        return self.file.save(code)

    def program_edit(self, args):
        """Part of the program changed: exact replacements on the program the
        recipe holds, then the whole program runs as `program` does. The agent
        sent the whole program for every change before (3.3k characters a
        call in exp5, 2026-11-28)."""
        base = None
        if self.file is not None:
            # The FILE is the program: the person or the client may have edited
            # it since the last build, and the edits are made on what it says.
            base, why_file = self.file.text()
            if base is None and not (self.ctx.recipe or []):
                return why_file, True
        if base is None:
            last = next((e for e in reversed(self.ctx.recipe or [])
                         if e.get("action") == program_recipe.ACTION), None)
            if last is None:
                return ("There is no program yet to edit: build the design with "
                        "`program` first."), True
            base = str(last["args"].get("code") or "")
        code, why_not = apply_edits(base, args.get("edits"))
        if code is None:
            return (f"REFUSED, and nothing ran: {why_not}. The program is the one "
                    f"`program` last built; `program` with the whole code also "
                    f"works."), True
        text, bad = self.program({"code": code, "why": args.get("why")})
        n = len(args.get("edits") or [])
        return (f"Edited {n} place(s). " + text), bad

    def dispatch(self, call):
        handler = {"state": self.state, "part": self.part, "check": self.check, "accept": self.accept,
                   "measure": self.measure, "simulate": self.simulate,
                   "study": self.study, "generate": self.generate, RUN_CODE: self.run_code,
                   "look": self.look,
                   "script": self.script, "program": self.program,
                   PROGRAM_EDIT: self.program_edit,
                   "intent": self.intent_, "critique": self.critique,
                   "rewind": self.rewind, "ask_user": self.ask_user,
                   "done": self.done}.get(call.name)
        try:
            if handler is not None:
                return handler(call.input)
            if call.name in agent_tools.HANDLERS:
                return agent_tools.HANDLERS[call.name](self, call.input)
            if fusion_actions.get(call.name) is not None:
                return self.action(call.name, call.input)
        except (llm.PipelineCancelled, llm.PipelineError):
            raise
        except Exception as exc:    # noqa: BLE001 — a tool's bug is the model's result
            faults.note(faults.of(exc, "tool"))
            return f"{call.name} failed: {type(exc).__name__}: {exc}", True
        return f"There is no tool `{call.name}`.", True


#: A simulate answer is clipped from the FRONT by the result limit (the end of
#: a tool result is what usually matters), so its own text puts the summary and
#: the assumptions first and holds the whole under it.
SIMULATE_CHARS = 1700
#: A print check speaks of every made body of a design with places, so it has more.
PRINT_CHARS = 3600


def simulate_text(answer, limit: int | None = None) -> str:
    """A machine-test answer for the model: the summary, the assumptions, then
    every number. With no *limit* (the handler's answer) it is WHOLE; a caller
    with a limit (`fit`: SIMULATE_CHARS, PRINT_CHARS) gets the summary
    and assumptions whole and the numbers cut to fit, so nothing is clipped off
    the top."""
    if not isinstance(answer, dict):
        text = json.dumps(answer, default=str)
        return text if limit is None else text[:limit]
    if limit is None:
        limit = float("inf")
    head = [str(answer.get("summary") or "")]
    keep = ["summary", "assumptions"]
    if "measured" in answer and answer.get("warnings"):
        # a finite-element answer: what it cannot be trusted for goes in the head,
        # where the front-clipping cannot take it
        head.append("Warnings: " + "; ".join(answer["warnings"]))
        keep.append("warnings")
    if answer.get("assumptions"):
        head.append("Assumptions: " + "; ".join(answer["assumptions"]))
    probes = answer.get("probes") if isinstance(answer.get("probes"), list) else None
    if probes:
        keep.append("probes")   # read back below the cut numbers, in full
    detail = {k: v for k, v in answer.items() if k not in keep}
    if detail.get("files_read"):                 # (what each held is for `check`, which keeps results)
        folder = str(controller_settings.project_folder() or "")
        detail["files_read"] = sorted(os.path.relpath(f, folder) if folder and f.startswith(
            os.path.join(os.path.realpath(folder), "")) else f for f in detail["files_read"])
    body = json.dumps(detail, default=str, separators=(",", ":"))
    text = "\n".join(h for h in head if h)
    room = limit - len(text) - 20
    if room < 200:
        text = text[:limit - 220].rstrip() + "..."
        room = 180
    if len(body) > room:
        body = body[:room] + "...(numbers cut)"
    out = f"{text}\nNumbers: {body}"
    if probes:
        out += "\n" + _probe_lines(probes)
    return out


def _probe_lines(probes) -> str:
    """The readings a stress query was asked for (`probes`), one line each, so the
    cut that bounds the numbers never takes them: a model that asks for the stress
    at a point has no other way to read it."""
    lines = ["Probes (nearest node; von Mises and tensor in MPa, displacement in mm):"]
    for n, p in enumerate(probes):
        if not isinstance(p, dict):
            lines.append(f"  {n}: {p}")
            continue
        tensor = " ".join(f"{k[2:4]}={p[k]}" for k in ("s_xx_mpa", "s_yy_mpa", "s_zz_mpa",
                                                      "s_xy_mpa", "s_yz_mpa", "s_zx_mpa") if k in p)
        far = "" if p.get("near", True) else f" (nearest node {p.get('node_distance_mm')} mm away)"
        lines.append(f"  {p.get('label') or n} at {p.get('point_mm')}: von Mises "
                     f"{p.get('von_mises_mpa')}, {tensor}, displacement "
                     f"{p.get('displacement_mm')}{far}")
    return "\n".join(lines)


def _now(fn):
    """The default `spawn`: run *fn* here and now."""
    value = fn()
    return lambda: list(value) if isinstance(value, list) else value


def design_hash(state) -> str:
    """The key a measurement is kept by: the design's state."""
    return hashlib.sha256(json.dumps(state, sort_keys=True,
                                     default=str).encode()).hexdigest()


def unit_key(design: str, unit) -> tuple:
    """What an acceptance item's measurement is kept against: the design, the
    item, and for a print item the printer settings it was read with. The files a
    measurement read are kept beside it (`_Run._read`), being known only once it was made."""
    key = (design, json.dumps(unit, sort_keys=True, default=str))
    if unit is not None and unit.get("kind") in acceptance.PRINT_KINDS:
        key += (print_settings.signature(),)
    if unit is not None and unit.get("kind") in acceptance.CNC_KINDS:
        key += (cnc_settings.signature(),)
    return key


class Measure:
    """`llm.measure` for the acceptance list, and `run_code`'s scripts by that name. `read` is what
    the answers came from besides the design: {file: what it held}, so that a result kept from them
    is not used once one has changed (`files_read.py`)."""

    def __init__(self, run=None):
        self.run, self.read = run, {}

    def __call__(self, query: str, **args):
        if query == "run_code":
            if getattr(llm._call_hooks, "read_only", False):
                raise llm.PipelineError("this item runs a script of the project, which can change files, and "
                                        "this tool only reads: `check` and `run_code` measure it")
            got = script_run.answer(self.run, args)
        else:
            got = _measure(query, **args)
        if isinstance(got, dict) and got.get("files_read"):
            self.read.update(got["files_read"])
            folder = controller_settings.project_folder()
            if folder:                            # what the harness adds to a call from the project
                self.read.update(files_read.now(
                    Path(folder) / n for n in ("project.toml", "electrical.json")))
        return got


def _measure(query: str, **args):
    """One measurement for the acceptance list, a script of the project among them."""
    return Measure()(query, **args) if query == "run_code" else llm.measure(query, **args)


def runs_code(unit) -> bool:
    """Does measuring this acceptance item run the project's own Python?"""
    kind, sim = (unit or {}).get("kind"), (unit or {}).get("sim") or unit or {}
    if kind == "run":
        return "file" in sim or "command" in sim or llm.runs_code(str(sim.get("query")), sim.get("args") or {})
    return kind == "coupled" and llm.runs_code("coupled", sim)


def begin_turn(pl, user_input: str, sess, reference_image=None):
    """The context for a turn, before the run opens: `(ctx, new_design)`.

    Shared with the MCP server (`athena_mcp.py`), which opens the same run
    around tool calls that arrive from a client instead of from this loop.
    """
    before = (sess.sync, sess.plan)
    runtime.sync_session(sess)
    if (sess.sync, sess.plan) != before:
        runtime._save_between_runs(sess)
    recipe_runs._heal_recipe_labels(sess)

    new_design = not sess.recipe
    if new_design:
        kind = sess.image_kind
        sess.start_new_design(user_input)
        ctx = runtime.PipelineContext(brief=user_input, reference_image=reference_image,
                                 image_kind=kind, notes=sess.pending_notes())
    else:
        ctx = runtime._context_from_session(sess, sess.brief or user_input,
                                       reference_image)
    ctx.entry, ctx.instruction = "geometry", "" if new_design else user_input
    return ctx, new_design


def start_stage(pl, ctx) -> None:
    ctx.stage = runtime.STAGES[4]
    runtime.emit("stage", label="Working on the part", agent="geometryAgent")


def conclude(pl, state, ctx) -> None:
    """What a turn records once its tools are done: how it ended, the outcome."""
    _end_word(state, ctx)
    ctx.stage = runtime.STAGES[7]
    ctx.attempts.append(runtime.BuildOutcome(
        phase="geometry", ended="done" if state.finished else "cap",
        summary=state.summary, steps_used=state.calls,
        scripts_run=state.actions + state.failures,
        failures=state.failures, actions_run=state.actions))
    ctx.build_outcome = ctx.attempts[-1]
    ctx.refresh_state()


def _end_word(state, ctx) -> None:
    """Decide how the run ends, from the acceptance results.

    `done` accepted: the settled results (an item given up reads as given up).
    No `done` after building: the results as they stand, and the summary says
    so, with every item's number, instead of "completed".
    """
    built = bool(state.actions)
    if state.finished:
        results = state.settled
    elif built:
        try:
            ctx.refresh_state()
            results = state.results(deep=True)
        except (llm.PipelineCancelled, llm.PipelineError):
            raise
        except Exception:    # noqa: BLE001 — an epitaph never costs the run
            results = []
        block = acceptance.report(state.items, results)
        if block:
            state.summary += "\n\n" + block
    else:
        results = []
    ctx.acceptance_tally = acceptance.tally(results) if results else {}
    word = acceptance.ended_word(results, finished=state.finished, built=built)
    ctx.ended_word = "" if word == "completed" else word
