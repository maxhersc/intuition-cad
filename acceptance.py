"""
acceptance.py — the acceptance list: what "done" has to mean (FRONTIER.md 6.2, MAX-44).

A run used to end "completed" whenever the agent said `done`. The vase of
`20261012_204700` delivered no ribs and ended `completed`, because nothing the
agent said was ever compared with what it had built. This is the comparison.

The agent turns the brief into a short list of items, each one a number a
measurement can settle ("the part is 90-110 mm tall", "two bodies", "the lid
clears the base by at least 0.3 mm"), and declares it with the `accept` tool.
The harness then checks every item against the part, with arithmetic over the
state the kernel exports and, for the three questions that need geometry, the
read-only measurements (`llm.measure`). `done` is refused while an item that
was measured fails, naming the item and its number, unless the agent names the
item it is giving up and why. A run that gives an item up ends `not done`, in
`summary.txt`, the ledger and the UI, and its summary carries every item's
result as the HARNESS measured it, whatever the agent wrote.

MACHINES (SIMULATION_MACHINES.md): six kinds are answered by the kernel's
machine tests (`mechanics.py`, reached as `simulate` by the agent): `motion` (a
sweep of joints with no new collision), `reach`, `mass`, `balance`,
`joint_torque` (the load a joint holds at a pose, against a limit) and
`structure` (a beam's deflection or stress, a column's buckling factor). Each
item carries the SAME arguments as the query, so what the agent tested while
building is what the harness re-measures at `done`. An item is judged on the
numbers whatever their sources (SOURCES_INFORM.md, 2026-12-08): a figure that is
the caller's own estimate (`guess`, or no source) is used, and the verdict names
it, so a person can see when a pass leans on one (`AGENT_FIGURES_PASS`). An item
built on a number that is MISSING (a mass nobody gave, a cut-short sweep) is NOT
MEASURED, never passed; one the harness can show failing already (a total mass
over its limit, a reach past its bound) FAILS even then.

THE KINDS ARE ABOUT NO KIND OF PART. A body, a size, a volume, a gap, a wall:
nothing here knows what a case, a vase or a gear is, so a new kind of part
needs nothing added.

TWO HONESTIES. An item that could not be measured (a `stated` item, which is
a judgement, or a measurement the backend does not have) is reported as NOT
MEASURED and never as passed; it does not block `done`, because a check that
could not run is not a check that failed (the project's own D0 rule). And the
list cannot be softened in silence: an item re-declared with different numbers
is reported as REVISED, with what it said before.

No model and no CAD here, like `ledger.py`: the state is an argument and the
measurement a callable the caller passes in, so every case runs in a test.
"""

from __future__ import annotations

import copy
import json
import re

import ranges


#: The item the harness adds itself: no BLOCKING finding from `check`. It is
#: the one measured item the agent did not write, so it cannot be left out.
CHECK_ID = "check"

#: The item the harness adds when the agent declared none of kind `held`:
#: every body held in its part and every joint holding its two sides together
#: (the kernel's `held`). The exp3 arms all passed their sheets with servos
#: that lift out and links that only touch (REPORT, 2026-11-28).
HELD_ID = "held"

#: What `held` counts as holding and how to state what it cannot see, said once
#: when `done` is refused for a piece. How to hold it is the designer's.
HELD_COUNTS = ("a library fastener (`library_part(id, length_mm=...)` given to "
               "`add_body`, or `place_part`) is counted as held by its thread. "
               "What the kernel cannot see (glue, a press fit) goes in an item "
               "of kind `held` with `bonded` [[body, body, why]], a clip that "
               "flexes with `snap` [[body, body, why]], both reported as "
               "stated. How the pieces are held is yours")

#: A reason shorter than this is not a reason.
MIN_WHY_CHARS = 12

#: The tags a stated number's source must start with (`structural.SOURCE_TAGS`
#: in the kernel, which cannot be imported from here).
SOURCE_TAGS = ("datasheet", "brief", "measured", "calculated", "guess")

#: SOURCES_INFORM.md section 2.4 (the owner's open question of 2026-12-08, answered
#: here with the note's recommendation). True: an item whose figures include the
#: caller's own estimate (a `guess` source, or none) is judged PASS or FAIL on its
#: numbers, and the verdict names those figures. False: such an item reads NOT
#: MEASURED where it did before 2026-12-08 (it can still FAIL where it could then).
AGENT_FIGURES_PASS = True

#: How a limit stated with no source, or an untagged one, is kept.
NO_LIMIT_SOURCE = "guess: no source was stated for the limit"


def _limit_source(raw) -> str:
    """The limit's source as kept: a tagged one as written, else recorded as a guess
    (a missing source is the caller's own estimate, never a reason to refuse)."""
    text = " ".join(str(raw or "").split())
    tag = text.split(":", 1)[0].strip().lower()
    if tag in SOURCE_TAGS:
        return text
    return f"guess: {text!r} has no source tag" if text else NO_LIMIT_SOURCE


def _estimated(out, status, text, names):
    """The verdict of an item whose figures *names* are the caller's own estimate:
    *status* on the numbers, the figures named (AGENT_FIGURES_PASS); NOT MEASURED when
    the switch is off."""
    if not names:
        return out(status, text)
    text += f"; resting on the caller's own estimate of {', '.join(names)}"
    return out(status if AGENT_FIGURES_PASS else UNMEASURED, text)


def _limit_guessed(item) -> list[str]:
    return (["the limit"] if str(item.get("limit_source", "")).lower().startswith("guess")
            else [])

PASS, FAIL, GIVEN_UP, UNMEASURED, UNCHECKED = (
    "pass", "fail", "given_up", "unmeasured", "unchecked")

#: Slack on a compared number, by what it is: the state rounds a size to 0.001
#: mm and a volume to 0.0001 cm3 (0.1 mm3), and a measurement to 0.0001.
_EPS = {"mm": 1.5e-3, "mm3": 0.11, "count": 0.0}

AXES = ("x", "y", "z", "longest", "middle", "shortest")

#: kind -> (what it measures, the fields it takes). `body` is always optional:
#: left out it means the whole part. The text is what the `accept` tool shows.
KINDS: dict[str, str] = {
    "bodies": "how many bodies there are. Fields: count, or min and/or max; "
              "min_volume_mm3 (optional) ignores slivers smaller than that.",
    "size": "one extent of the part's bounding box. Fields: axis (x, y, z, or "
            "longest, middle, shortest), body (optional), then mm with tol_mm "
            "(default 0.5), or min_mm and/or max_mm.",
    "volume": "a body's volume in mm3. Fields: body (optional), min_mm3 "
              "and/or max_mm3.",
    "faces": "how many faces a body has (a feature added shows here). Fields: "
             "body (optional), min and/or max.",
    "through_holes": "how many through-holes the body has. Fields: body "
                     "(optional), count, or min and/or max.",
    "clearance": "the gap between two bodies, measured. Fields: a, b, min_mm "
                 "(and max_mm, optional).",
    "interference": "the volume two bodies share, measured. Fields: a, b, "
                    "max_mm3 (default 0).",
    "wall": "the thinnest wall, sampled by the kernel. Fields: body "
            "(optional), min_mm.",
    "fit": "a part placed with `place_part`, measured against the design: no "
           "overlap with anything. Fields: body (the placed part), "
           "min_engagement_mm (a screw's depth in its hole) and/or "
           "min_clearance_mm (optional).",
    "motion": "joints swept through a range with no NEW collision, measured. "
              "Fields: joints (names, or {joint, from, to}; default range = "
              "the joint's limits), steps, mode (each | together), at (the "
              "other joints' values), ignore ([[part, part, reason]] for what "
              "is meant to touch), max_overlap_mm3, min_gap_mm.",
    "reach": "how far a body gets from a point over a sweep, measured. "
             "Fields: body, from_point (default the first joint's origin), "
             "joints, steps, mode, at, then min_mm and/or max_mm on the "
             "farthest distance.",
    "mass": "mass in grams, from volume x the kernel's density table, "
            "measured. Fields: body (optional), pose, masses ({body: "
            "{mass_g, source}} for what has no material), extra ([{name, "
            "mass_g, source, body, at}]), then min_g and/or max_g. A source "
            "is datasheet | brief | measured | calculated | guess (your own "
            "estimate, used and named).",
    "balance": "the centre of mass over the support, measured. Fields: pose, "
               "masses, extra, footprint (optional polygon), min_margin_mm "
               "(default 0: inside the support).",
    "joint_torque": "the load a joint holds at a pose, measured: N*m for a "
                    "turning joint, N for a slider. Fields: joint, pose, "
                    "payload ({mass_g, source, body, at}), force, masses, "
                    "extra, then max_load and limit_source (a source tag, for "
                    "where the LIMIT came from; no rating is looked up). An unweighed body "
                    "outboard of the joint reads NOT MEASURED.",
    "structure": "a beam or column checked in closed form. Fields: for a beam "
                 "case, section, length_mm, E_gpa, source, load_n or "
                 "load_n_per_mm (and yield_mpa, self_weight, material), then "
                 "max_deflection_mm, max_stress_mpa and/or min_safety_factor; "
                 "for a column (no case) section, length_mm, end, E_gpa, "
                 "yield_mpa, source, load_n, then min_buckling_factor. E and "
                 "yield are YOURS: none is looked up.",
    "fem_stress": "von Mises stress of one body from a finite-element solve: `simulate "
                  "stress`'s own args (body, fixed, loads, E_gpa + E_source, ...), then "
                  "max_stress_mpa with limit_source and/or min_safety_factor (needs "
                  "yield_mpa), and region (away, the default: one body depth from every "
                  "fixed or loaded face; or peak). A peak at a constraint edge reads NOT "
                  "MEASURED; so does a missing value or no solver.",
    "fem_displacement": "the largest displacement of one body under stated loads, from "
                        "the same finite-element solve. Fields: as `fem_stress`, then "
                        "max_displacement_mm with limit_source. NOT MEASURED as for "
                        "`fem_stress`.",
    "held": "the parts hold together, measured: each body slid 1.5 mm along "
            "each axis inside its part, and each joint's moving side against "
            "the rest, must meet something; and with the fasteners out it "
            "must come apart, one piece at a time along an axis. Always "
            "checked; declare it only to add "
            "`bonded` ([[body, body, why]] for glue or a press fit), `snap` "
            "([[body, body, why]] for a clip that flexes; both reported as "
            "stated) or `move_mm`.",
    **{k: "see GROUPED" for k in (
        "print_unprinted", "print_overhang", "print_islands", "cnc_unreached",
        "cnc_leftover", "cnc_past_flute", "make_undercut", "make_draft", "make_unreachable",
        "make_sharp_inside", "thermal_max", "flow_max", "coupled", "run", "airfoil","wing", "propeller")},
    "stated": "a judgement no measurement settles ('looks like a vase'). It "
              "is reported as NOT MEASURED, never as passed. Fields: none.",
}

#: Kinds declared together share one line of the `accept` description, which has a
#: length a client will show: (their names, what they measure and take).
GROUPED = (
    ("thermal_max, flow_max (max_temp_c, of: a body)",
     "`thermal`, `flow`."),
    ("print_unprinted (max_mm3), print_overhang (max_mm2), print_islands (max, 0)", "`print`."),
    ("cnc_unreached, cnc_leftover, cnc_past_flute (max_mm3)",
     "`cnc`."),
    ("make_undercut, make_draft, make_unreachable (max_mm2), make_sharp_inside (max, 0)", "`make`."),
    ("coupled, airfoil, wing, propeller", "`limits` [{of: a number answered, min | max}]."),
    ("run", "ANY query or file of yours, as `run_code` takes it: its checks (`checks`: some) "
            "and `limits`."),
)
#: What every line of `GROUPED` has in common, said once above them.
GROUPED_HEAD = "- With the args of the `simulate` query named, and limit_source:"

#: Kinds answered by the kernel's measurements, not by the state.
DEEP = ("clearance", "interference", "wall", "fit", "motion", "reach", "mass",
        "balance", "joint_torque", "structure", "held", "fem_stress", "fem_displacement",
        "thermal_max", "flow_max", "coupled", "run", "print_unprinted", "print_overhang", "print_islands",
        "make_undercut", "make_draft",
        "make_unreachable", "make_sharp_inside", "cnc_unreached", "cnc_leftover",
        "cnc_past_flute", "airfoil", "wing", "propeller")

#: The kinds the machine tests answer, and for each the arguments an item may
#: carry (the query's own) and the limits it is checked against. An argument or
#: limit not listed here makes the item NOT MEASURED, naming it (`merge`): a
#: typo that silently dropped a pose would test a different machine from the
#: one the agent meant.
#: What a finite-element item carries to `simulate stress`, the query's own arguments.
FEM_ARGS = ("body", "fixed", "loads", "gravity", "E_gpa", "E_source", "poisson",
            "poisson_source", "yield_mpa", "yield_source", "source", "density_g_cm3",
            "density_source", "mesh_mm", "converge", "away_mm", "time_limit_s", "supports",
            "bodies", "materials", "thermal", "pose", "joints", "contact")

#: What a temperature item carries to `simulate thermal`, the query's own arguments.
THERMAL_ARGS = ("body", "k_w_mk", "k_source", "temperatures", "heat", "convection", "source",
                "bodies", "materials", "mesh_mm", "converge", "time_limit_s", "radiation",
                "contacts", "streams", "transient", "infill", "density_g_cm3", "density_source",
                "cp_j_kgk", "cp_source")
#: A `run`: what `run_code` takes, and what to judge of the answer. It knows no query by name.
RUN_ARGS = ("query", "file", "command", "python", "args", "seed", "time_limit_s", "checks", "limits", "despite")
#: The same for `simulate coupled`; what it is judged on are its own `limits`.
COUPLED_ARGS = ("duration_s", "step_s", "joints", "motion", "heat", "runs", "states", "signals",
                "limits", "source", "time_limit_s", "code", "max_steps", "max_formula_chars",
                "step_tolerance", "grid_tolerance", "check", "world")
#: The same for `simulate flow`.
FLOW_ARGS = ("bodies", "heat", "fans", "openings", "sides", "domain", "fluid", "inlet_c", "k_w_mk",
             "k_source", "materials", "contacts", "resistances", "buoyancy", "turbulence", "cell_mm",
             "converge", "source", "time_limit_s", "pose", "max_cells", "max_iterations", "detail",
             "moving")

#: What a lifting surface's or a rotor's item carries to its query (docs/sim/aerodynamics.md),
#: with the `limits` it is judged on. `test_simulate_queries` keeps these the queries' own.
_STREAM = ("speed_m_s", "fluid", "at_c", "pressure_pa", "depth_m", "pose", "ncrit", "trip", "source",
           "time_limit_s", "limits")
LIFTING_ARGS = {
    "airfoil": ("section", "body", "at", "reynolds", "chord_mm", "alpha_deg", "mach", "flow", "up",
                "span", *_STREAM),
    "wing": ("bodies", "surfaces", "alpha_deg", "cl", "lift_n", "beta_deg", "rates", "flow", "up",
             "controls", "trim", "cg_mm", "ground_mm", "friction", "reference", "chordwise", "spanwise",
             *_STREAM),
    "propeller": ("body", "blade", "rpm", "mode", "drive", "ratio", "design", "axis", "centre", "count",
                  "hub_mm", "n", *_STREAM),
}

#: What a print item carries to `simulate print`, the query's own arguments (a setting
#: left out comes from `[print]` in the project's `project.toml`).
PRINT_ARGS = ("body", "nozzle_mm", "nozzle_source", "layer_mm", "layer_source",
              "line_width_mm", "line_width_source", "perimeters", "perimeters_source",
              "overhang_deg", "overhang_source", "bridge_mm", "bridge_source", "source",
              "bed_z", "time_limit_s")
#: kind -> (the print answer it reads, its figure, its limit field, how it is said)
PRINT_KINDS = {
    "print_unprinted": ("unprinted", "volume_mm3", "max_mm3", "mm3 would not print"),
    "print_overhang": ("overhang", "unsupported_mm2", "max_mm2", "mm2 of unsupported overhang"),
    "print_islands": ("islands", "count", "max", "island(s)"),
}

#: What a CNC item carries to `simulate cnc`, the query's own arguments (a figure left
#: out comes from `[cnc]` in the project's `project.toml`).
CNC_ARGS = ("body", "setups", "tools", "stock_margin_mm", "stock_body", "stock_source",
            "tolerance_mm", "tolerance_source", "source", "grid_mm", "time_limit_s")
#: kind -> (the cnc answer it reads, how it is said)
CNC_KINDS = {
    "cnc_unreached": ("unreached", "mm3 no setup reaches"),
    "cnc_leftover": ("leftover", "mm3 left on the part"),
    "cnc_past_flute": ("past_flute", "mm3 cut past the flutes"),
}

#: What a make item carries to `simulate make`, the query's own arguments.
MAKE_ARGS = ("body", "process", "pull", "min_draft_deg", "draft_source", "tool_axes",
             "tool_radius_mm", "tool_source", "time_limit_s")
#: kind -> (the figure on each body's row, its limit field, how it is said)
MAKE_KINDS = {
    "make_undercut": ("undercut_mm2", "max_mm2", "mm2 of undercut"),
    "make_draft": ("under_min_draft_mm2", "max_mm2", "mm2 under the draft"),
    "make_unreachable": ("unreachable_mm2", "max_mm2", "mm2 no tool axis reaches"),
    "make_sharp_inside": ("sharp_inside_corners", "max", "sharp inside corner(s)"),
}

MACHINE_ARGS = {
    "motion": ("joints", "steps", "mode", "at", "ignore", "max_overlap_mm3",
               "min_gap_mm", "time_limit_s"),
    "reach": ("body", "from_point", "joints", "steps", "mode", "at",
              "time_limit_s"),
    "mass": ("body", "pose", "masses", "extra"),
    "balance": ("pose", "masses", "extra", "footprint", "contact_mm"),
    "joint_torque": ("joint", "pose", "payload", "force", "masses", "extra"),
    "structure": ("case", "section", "length_mm", "E_gpa", "source", "load_n",
                  "load_n_per_mm", "yield_mpa", "self_weight", "material",
                  "density_g_cm3", "end", "k"),
    "held": ("bonded", "snap", "move_mm"),
    "fem_stress": FEM_ARGS,
    "fem_displacement": FEM_ARGS,
    "thermal_max": THERMAL_ARGS,
    "flow_max": FLOW_ARGS,
    "coupled": COUPLED_ARGS,
    "run": RUN_ARGS,
    **LIFTING_ARGS,
    "print_unprinted": PRINT_ARGS,
    "print_overhang": PRINT_ARGS,
    "print_islands": PRINT_ARGS,
    **{k: MAKE_ARGS for k in MAKE_KINDS},
    **{k: CNC_ARGS for k in CNC_KINDS},
}
MACHINE_LIMITS = {
    "motion": (), "reach": ("min_mm", "max_mm"), "mass": ("min_g", "max_g"),
    "balance": ("min_margin_mm",),
    "joint_torque": ("max_load", "limit_source"),
    "structure": ("max_deflection_mm", "max_stress_mpa", "min_safety_factor",
                  "min_buckling_factor"),
    "held": (),
    "fem_stress": ("max_stress_mpa", "min_safety_factor", "limit_source", "region"),
    "fem_displacement": ("max_displacement_mm", "limit_source"),
    "thermal_max": ("max_temp_c", "of", "limit_source"),
    "flow_max": ("max_temp_c", "of", "limit_source"),
    "coupled": ("limit_source",),
    "run": ("limit_source",),
    **{k: ("limit_source",) for k in LIFTING_ARGS},
    "print_unprinted": ("max_mm3", "limit_source"),
    "print_overhang": ("max_mm2", "limit_source"),
    "print_islands": ("max", "limit_source"),
    **{k: (v[1], "limit_source") for k, v in MAKE_KINDS.items()},
    **{k: ("max_mm3", "limit_source") for k in CNC_KINDS},
}
MACHINE = tuple(MACHINE_ARGS)


_LINES = tuple(k for names, _ in GROUPED for k in re.findall(r"[a-z_]+", names)
               if k in KINDS)


def kinds_text() -> str:
    """The kinds as the `accept` description lists them."""
    lines = [f"- {k}: {v}" for k, v in KINDS.items() if k != "stated" and k not in _LINES]
    lines += [GROUPED_HEAD, *(f"- {names}: {what}" for names, what in GROUPED)]
    return "\n".join(lines + [f"- stated: {KINDS['stated']}"])


class Unavailable(Exception):
    """The measurement cannot be made here at all (no kernel). The
    item is reported NOT MEASURED, not failed."""


class Result:
    """One item's outcome. `measured` is the number, in words, for the person."""

    __slots__ = ("id", "says", "kind", "status", "measured", "why")

    def __init__(self, id, says, kind, status, measured="", why=""):
        self.id, self.says, self.kind = id, says, kind
        self.status, self.measured, self.why = status, measured, why

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}


# ─── declaring ──────────────────────────────────────────────────────────────

def _num(value):
    """A finite number from a JSON value, else None (a bool is not one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        out = float(value)
    except ValueError:
        return None
    return out if out == out and abs(out) != float("inf") else None


def _bounds(raw: dict, lo_key: str, hi_key: str, problems: list, label: str,
            allow_exact: str | None = None):
    """(lo, hi) from min/max keys, or from an exact key. At least one bound."""
    lo, hi = _num(raw.get(lo_key)), _num(raw.get(hi_key))
    for key in (lo_key, hi_key):
        if raw.get(key) is not None and _num(raw.get(key)) is None:
            problems.append(f"{label}: `{key}` must be a number")
    if allow_exact and raw.get(allow_exact) is not None:
        exact = _num(raw.get(allow_exact))
        if exact is None:
            problems.append(f"{label}: `{allow_exact}` must be a number")
        else:
            tol = _num(raw.get("tol_mm")) if raw.get("tol_mm") is not None else 0.5
            if tol is None or tol < 0:
                problems.append(f"{label}: `tol_mm` must be a number, 0 or more")
                tol = 0.5
            lo, hi = exact - tol, exact + tol
    if lo is not None and hi is not None and lo > hi:
        problems.append(f"{label}: the minimum {lo:g} is above the maximum {hi:g}")
    return lo, hi


def normalise_item(raw) -> tuple[dict | None, list[str]]:
    """One declared item as the harness stores it, and what is wrong with it.

    Stored in the form it is checked in (`lo`/`hi` numbers), so the declared
    list and the checked list cannot drift apart.
    """
    if not isinstance(raw, dict):
        return None, ["an item must be an object"]
    if ranges.has(raw):
        return _normalise_ranged(raw)
    problems: list[str] = []
    ident = str(raw.get("id") or "").strip().lower()
    label = f"item `{ident or '?'}`"
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", ident):
        problems.append("every item needs an `id`: lower-case letters, digits, "
                        "- or _, at most 40 characters")
    if ident == CHECK_ID:
        problems.append(f"`{CHECK_ID}` is the harness's own item; pick another id")
    if ident == HELD_ID and str(raw.get("kind") or "").strip().lower() != "held":
        problems.append(f"`{HELD_ID}` is the harness's own item for whether the parts "
                        f"hold together; give it kind `held` or pick another id")
    if ":" in ident:
        problems.append("an item's `id` has no `:` (it marks one piece of `held`)")
    says = " ".join(str(raw.get("says") or "").split())
    if not says:
        problems.append(f"{label}: say in a sentence what it asks for (`says`)")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in KINDS:
        problems.append(f"{label}: `kind` must be one of {', '.join(KINDS)}")
        return None, problems
    item: dict = {"id": ident, "says": says, "kind": kind}
    body = raw.get("body")
    if body is not None and not isinstance(body, str):
        problems.append(f"{label}: `body` is a body's name")
    if isinstance(body, str) and body.strip():
        item["body"] = body.strip()

    if kind == "bodies":
        lo, hi = _bounds(raw, "min", "max", problems, label, allow_exact="count")
        if raw.get("count") is not None and _num(raw.get("count")) is not None:
            lo = hi = _num(raw.get("count"))     # a count has no tolerance
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
        sliver = _num(raw.get("min_volume_mm3"))
        if sliver:
            item["min_volume_mm3"] = sliver
    elif kind == "size":
        axis = str(raw.get("axis") or "").strip().lower()
        if axis not in AXES:
            problems.append(f"{label}: `axis` must be one of {', '.join(AXES)}")
        lo, hi = _bounds(raw, "min_mm", "max_mm", problems, label, allow_exact="mm")
        _need_bound(lo, hi, problems, label)
        item.update(axis=axis, lo=lo, hi=hi)
    elif kind == "volume":
        lo, hi = _bounds(raw, "min_mm3", "max_mm3", problems, label)
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
    elif kind in ("faces", "through_holes"):
        lo, hi = _bounds(raw, "min", "max", problems, label)
        if raw.get("count") is not None and _num(raw.get("count")) is not None:
            lo = hi = _num(raw.get("count"))
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
    elif kind in ("clearance", "interference"):
        for key in ("a", "b"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                problems.append(f"{label}: `{key}` is a body's name")
            else:
                item[key] = raw[key].strip()
        if kind == "clearance":
            lo, hi = _bounds(raw, "min_mm", "max_mm", problems, label)
            if lo is None:
                problems.append(f"{label}: a clearance needs `min_mm`")
            item.update(lo=lo, hi=hi)
        else:
            top = _num(raw.get("max_mm3")) if raw.get("max_mm3") is not None else 0.0
            if top is None or top < 0:
                problems.append(f"{label}: `max_mm3` is a volume, 0 or more")
                top = 0.0
            item.update(lo=None, hi=top)
    elif kind == "fit":
        if "body" not in item:
            problems.append(f"{label}: a fit is about a placed part: give its `body`")
        for key in ("min_engagement_mm", "min_clearance_mm"):
            if raw.get(key) is not None:
                if _num(raw.get(key)) is None or _num(raw.get(key)) <= 0:
                    problems.append(f"{label}: `{key}` is a length above 0")
                else:
                    item[key] = _num(raw.get(key))
        item.update(lo=None, hi=None)
    elif kind in MACHINE:
        problems += _machine_item(kind, raw, item, label)
    elif kind == "wall":
        lo = _num(raw.get("min_mm"))
        if lo is None or lo <= 0:
            problems.append(f"{label}: a wall needs `min_mm`, above 0")
        item.update(lo=lo, hi=None)
    return (None if problems else item), problems


def _normalise_ranged(raw) -> tuple[dict | None, list[str]]:
    """An item with numbers given as ranges (`ranges.py`): it must be well formed
    at every end. Stored as the item at its first end plus `ranged`, the item
    as declared, which is what is checked."""
    label = f"item `{str(raw.get('id') or '?').strip().lower()}`"
    kind = str(raw.get("kind") or "").strip().lower()
    if kind in ("held", "stated"):
        return None, [f"{label}: a `{kind}` item takes no range"]
    try:
        found = ranges.checked(raw)
    except ValueError as exc:
        return None, [f"{label}: {exc}"]
    item = None
    for end in ranges.ends(found):
        got, problems = normalise_item(ranges.at(raw, end))
        if problems:
            return None, [f"{p} (with {ranges.label(end)})" for p in problems]
        item = item or got
    if "limit_source" in item and isinstance(raw.get("limit_source"), str):
        item["limit_source"] = " ".join(raw["limit_source"].split())
    item["ranged"] = copy.deepcopy(raw)
    return item, []


def _limit_rows(rows, label) -> list[str]:
    if isinstance(rows, list) and all(
            isinstance(r, dict) and isinstance(r.get("of"), str) and not set(r) - {"of", "min", "max"}
            and (_num(r.get("min")) is not None or _num(r.get("max")) is not None) for r in rows):
        return []
    return [f"{label}: needs `limits` [{{of: a number in the answer, min and/or max}}]"]


def _machine_item(kind, raw, item, label) -> list[str]:
    """Fill *item* for a machine-test kind; return what is wrong with it."""
    problems: list[str] = []
    allowed = {"id", "says", "kind"} | set(MACHINE_ARGS[kind]) \
        | set(MACHINE_LIMITS[kind])
    stray = sorted(set(raw) - allowed)
    if stray:
        return [f"{label}: a `{kind}` item has no field {stray[0]!r}. Its "
                f"fields are {', '.join(sorted(allowed - {'id', 'says', 'kind'}))}"]
    sim = {k: raw[k] for k in MACHINE_ARGS[kind] if raw.get(k) is not None}
    try:
        json.dumps(sim)
    except (TypeError, ValueError):
        return [f"{label}: its fields must be plain JSON"]
    for key in ("joints", "ignore", "extra", "footprint", "bonded", "snap", "setups", "tools"):
        if key in sim and not isinstance(sim[key], list):
            problems.append(f"{label}: `{key}` must be a list")
    for key in ("pose", "masses", "at", "payload", "force", "section", "thermal", "materials"):
        if key in sim and not isinstance(sim[key], dict) and not (kind == "airfoil" and key != "pose"):
            problems.append(f"{label}: `{key}` must be an object")
    for key in ("body", "joint", "case", "mode", "material", "end"):
        if key in sim and (not isinstance(sim[key], str) or not sim[key].strip()):
            problems.append(f"{label}: `{key}` must be a name")
    item["sim"] = sim
    limits = {k: raw[k] for k in MACHINE_LIMITS[kind] if raw.get(k) is not None}
    for key, value in limits.items():
        if key not in ("limit_source", "region", "of") and _num(value) is None:
            problems.append(f"{label}: `{key}` must be a number")
    lo = hi = None
    if kind in ("motion", "held"):
        pass
    elif kind == "reach":
        for key in ("body",):
            if key not in sim:
                problems.append(f"{label}: a reach needs the `body` whose reach it is")
        lo, hi = _num(limits.get("min_mm")), _num(limits.get("max_mm"))
        _need_bound(lo, hi, problems, label)
    elif kind == "mass":
        lo, hi = _num(limits.get("min_g")), _num(limits.get("max_g"))
        _need_bound(lo, hi, problems, label)
    elif kind == "balance":
        lo = _num(limits.get("min_margin_mm")) \
            if "min_margin_mm" in limits else 0.0
    elif kind == "joint_torque":
        if "joint" not in sim:
            problems.append(f"{label}: a joint torque needs the `joint`")
        hi = _num(limits.get("max_load"))
        if hi is None or hi <= 0:
            problems.append(f"{label}: needs `max_load`, above 0 (N*m for a "
                            f"turning joint, N for a slider)")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind in ("fem_stress", "fem_displacement"):
        for key in ("body", "fixed"):
            if key not in sim:
                problems.append(f"{label}: a finite-element item needs `{key}`"
                                + (" (the body to solve)" if key == "body"
                                   else " (face selectors held in place)"))
        if "loads" not in sim and not sim.get("gravity") and "thermal" not in sim:
            problems.append(f"{label}: give `loads` (forces or pressures on faces), "
                            f"`gravity: true` or `thermal`")
        wanted = (("max_stress_mpa", "min_safety_factor") if kind == "fem_stress"
                  else ("max_displacement_mm",))
        if not any(k in limits for k in wanted):
            problems.append(f"{label}: give a limit: {', '.join(wanted)}")
        for key in ("max_stress_mpa", "max_displacement_mm"):
            if key in limits and (_num(limits[key]) or 0) <= 0:
                problems.append(f"{label}: `{key}` must be above 0")
        if "max_stress_mpa" in limits or "max_displacement_mm" in limits:
            item["limit_source"] = _limit_source(limits.get("limit_source"))
        if "min_safety_factor" in limits and "yield_mpa" not in sim:
            problems.append(f"{label}: a safety factor needs `yield_mpa` (with its source)")
        region = str(limits.get("region") or "away").strip().lower()
        if region not in ("away", "peak"):
            problems.append(f"{label}: `region` is `away` (the default) or `peak`")
        item["region"] = region if kind == "fem_stress" else None
        hi = _num(limits.get("max_stress_mpa", limits.get("max_displacement_mm")))
    elif kind in ("thermal_max", "flow_max"):
        if kind == "flow_max" and "inlet_c" not in sim:
            problems.append(f"{label}: needs `inlet_c` (deg C the fluid comes in at)")
        if kind == "thermal_max" and "body" not in sim:
            problems.append(f"{label}: needs `body` (the body to solve)")
        if kind == "thermal_max" and not {"temperatures", "convection", "radiation", "streams",
                                          "transient"} & set(sim):
            problems.append(f"{label}: give `temperatures` or `convection` (or `radiation`, `streams`, "
                            f"`transient`): with none, nothing takes heat away and there is no steady "
                            f"state")
        hi = _num(limits.get("max_temp_c"))
        if hi is None:
            problems.append(f"{label}: needs `max_temp_c` (deg C)")
        if "of" in limits and not isinstance(limits["of"], str):
            problems.append(f"{label}: `of` is one analysed body's name")
        item["of"] = limits.get("of")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind == "run":
        if sim.get("query") == "run_code" and ("file" in sim or "command" in sim):
            del sim["query"]                    # the tool's name, and not a query: what it runs is beside it
        named = [k for k in ("query", "file", "command") if k in sim]
        if len(named) != 1 or not isinstance(sim[named[0]], (str, list)):
            problems.append(f"{label}: needs `query` (any `simulate` or `measure` query), `file` (a script of "
                            f"the project) or `command` (a program), one of them, with its `args`")
        if not isinstance(sim.get("args", {}), dict) and "query" in sim:
            problems.append(f"{label}: `args` is the query's own arguments")
        if not isinstance(sim.get("checks", []), list):
            problems.append(f"{label}: `checks` is the names of those of its checks to judge")
        problems += _limit_rows(sim.get("limits", []), label)
        if sim.get("limits"):
            item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind == "coupled":
        if "duration_s" not in sim or not isinstance(sim.get("limits"), list) or not sim["limits"]:
            problems.append(f"{label}: needs `duration_s`, and `limits` [{{of, max | min}}]")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind in LIFTING_ARGS:
        problems += _limit_rows(sim.get("limits") or None, label)
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind in MAKE_KINDS:
        field = MAKE_KINDS[kind][1]
        hi = (_num(limits[field]) if field in limits
              else (0.0 if kind == "make_sharp_inside" else None))
        if hi is None or hi < 0:
            problems.append(f"{label}: needs `{field}`, 0 or more")
        if kind == "make_draft" and "min_draft_deg" not in sim:
            problems.append(f"{label}: needs `min_draft_deg` (with `draft_source`), the "
                            f"draft the process needs")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind in PRINT_KINDS:
        field = PRINT_KINDS[kind][2]
        hi = _num(limits[field]) if field in limits else (0.0 if kind == "print_islands" else None)
        if hi is None or hi < 0:
            problems.append(f"{label}: needs `{field}`, 0 or more")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind in CNC_KINDS:
        hi = _num(limits.get("max_mm3"))
        if hi is None or hi < 0:
            problems.append(f"{label}: needs `max_mm3`, 0 or more")
        item["limit_source"] = _limit_source(limits.get("limit_source"))
    elif kind == "structure":
        beam = "case" in sim
        wanted = (("max_deflection_mm", "max_stress_mpa", "min_safety_factor")
                  if beam else ("min_buckling_factor",))
        have = [k for k in wanted if k in limits]
        wrong = [k for k in limits if k not in wanted]
        if wrong:
            problems.append(f"{label}: {wrong[0]} does not apply to a "
                            f"{'beam' if beam else 'column'}")
        if not have:
            problems.append(f"{label}: give a limit: {', '.join(wanted)}")
        for key in ("section", "E_gpa", "source", "length_mm") if not beam else (
                "section", "E_gpa", "source"):
            if key not in sim and not (key == "length_mm"
                                       and isinstance(sim.get("section"), dict)
                                       and "body" in sim["section"]):
                problems.append(f"{label}: needs `{key}`")
        if not beam and "load_n" not in sim:
            problems.append(f"{label}: a buckling factor needs the `load_n`")
    item["limits"] = {k: _num(v) for k, v in limits.items()
                      if k not in ("limit_source", "region", "of")}
    item.update(lo=lo, hi=hi)
    return problems


def _need_bound(lo, hi, problems, label) -> None:
    if lo is None and hi is None:
        problems.append(f"{label}: give a number it can be checked against")


def _kept_as_is(raw, problems: list[str]) -> dict | None:
    """An item the harness cannot measure, kept as written so the model can see
    why and re-declare it (2026-11-28: refusing the whole call cost a turn in 12
    of 20 exp6-7 runs). None when it has no id to keep it under."""
    if not isinstance(raw, dict):
        return None
    ident = str(raw.get("id") or "").strip().lower()
    if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", ident) or ":" in ident
            or ident in (CHECK_ID, HELD_ID)):
        return None
    says = " ".join(str(raw.get("says") or "").split()) or ident
    return {"id": ident, "says": says, "kind": "stated",
            "asked_kind": str(raw.get("kind") or "")[:40],
            "problem": "; ".join(problems)}


def merge(current: list[dict], declared) -> tuple[list[dict] | None, list[str], list[str]]:
    """The list after a declaration: items added, items re-declared by `id`.

    Returns (list, problems, notes). NOTHING IS REFUSED: an item the harness
    cannot measure (a missing number, an unknown kind) is kept under its id and
    reads NOT MEASURED with what is missing, and one with no usable id is named
    in the notes; *problems* is always empty and is kept for the callers. An
    item is never removed here: the only way out of an item is to give it up at
    `done`, where it is reported. A re-declared item whose numbers or meaning
    changed keeps `was` (what it first said) and a `revised` count, and the
    report prints both; mending an item that could not be measured is not a
    revision.
    """
    notes: list[str] = []
    out = [dict(i) for i in current]
    if not isinstance(declared, list) or not declared:
        notes.append("nothing was declared: `items` is a list of items")
        return out, [], notes
    fresh: dict[str, dict] = {}
    for raw in declared:
        item, bad = normalise_item(raw)
        if bad:
            kept = _kept_as_is(raw, bad)
            if kept is None:
                notes.append("not kept (no usable `id`): " + "; ".join(bad))
                continue
            item = kept
            notes.append(f"`{item['id']}` is kept but cannot be measured as "
                         f"written: {item['problem']}")
        if item["id"] in fresh:
            notes.append(f"`{item['id']}` was declared twice; the last one is kept")
        fresh[item["id"]] = item
    by_id = {i["id"]: n for n, i in enumerate(out)}
    for item in fresh.values():
        at = by_id.get(item["id"])
        if at is None:
            out.append(item)
            by_id[item["id"]] = len(out) - 1
            continue
        old = out[at]
        if old.get("problem"):
            pass                         # a mend, not a revision
        elif _signature(old) != _signature(item):
            item["was"] = old.get("was") or describe(old)
            item["revised"] = int(old.get("revised") or 0) + 1
            notes.append(f"`{item['id']}` revised: was {describe(old)}")
        else:
            for key in ("was", "revised"):
                if key in old:
                    item[key] = old[key]
        out[at] = item
    return out, [], notes


def _signature(item: dict) -> tuple:
    return tuple(item.get(k) for k in (
        "kind", "body", "axis", "a", "b", "lo", "hi", "min_volume_mm3",
        "min_engagement_mm", "min_clearance_mm", "limit_source", "of")
        ) + tuple(json.dumps(item.get(k), sort_keys=True, default=str)
                  for k in ("sim", "limits", "ranged"))


def _fmt(value) -> str:
    return "-" if value is None else f"{value:g}"


def describe(item: dict) -> str:
    """The item's rule as a short phrase with its numbers."""
    if item.get("ranged"):
        first = describe({k: v for k, v in item.items() if k != "ranged"})
        return f"{first}, over ranges: {ranges.words(item['ranged'])}"
    kind, lo, hi = item.get("kind"), item.get("lo"), item.get("hi")
    span = (f"{_fmt(lo)}" if lo is not None and lo == hi else
            f"{_fmt(lo)} to {_fmt(hi)}" if lo is not None and hi is not None else
            f"at least {_fmt(lo)}" if lo is not None else f"at most {_fmt(hi)}")
    on = f" of {item['body']}" if item.get("body") else ""
    if kind == "size":
        return f"{item.get('axis')} extent{on}: {span} mm"
    if kind == "volume":
        return f"volume{on}: {span} mm3"
    if kind == "bodies":
        return f"body count: {span}"
    if kind == "faces":
        return f"face count{on}: {span}"
    if kind == "through_holes":
        return f"through-holes{on}: {span}"
    if kind == "clearance":
        return f"clearance {item.get('a')} to {item.get('b')}: {span} mm"
    if kind == "interference":
        return f"overlap {item.get('a')} with {item.get('b')}: {span} mm3"
    if kind == "wall":
        return f"thinnest wall{on}: {span} mm"
    if kind in MACHINE:
        return _describe_machine(item, span)
    if kind == "fit":
        return (f"fit{on or ' of the placed part'}: no overlap"
                + (f", {item['min_engagement_mm']:g} mm in its hole"
                   if item.get("min_engagement_mm") else "")
                + (f", {item['min_clearance_mm']:g} mm clear"
                   if item.get("min_clearance_mm") else ""))
    return "a judgement"


def _describe_machine(item: dict, span: str) -> str:
    kind, sim, limits = item["kind"], item.get("sim") or {}, item.get("limits") or {}
    pose = sim.get("pose")
    at = (" at " + ", ".join(f"{k} {v:g}" for k, v in pose.items())
          if isinstance(pose, dict) and pose else "")
    if kind == "motion":
        names = [j if isinstance(j, str) else j.get("joint", "?")
                 for j in sim.get("joints") or []] or ["every limited joint"]
        return (f"no new collision sweeping {', '.join(names)}"
                + (f" (a gap under {sim['min_gap_mm']:g} mm counts)"
                   if sim.get("min_gap_mm") else ""))
    if kind == "reach":
        return f"reach of {sim.get('body')}: {span} mm"
    if kind == "mass":
        return f"mass{' of ' + sim['body'] if sim.get('body') else ''}{at}: {span} g"
    if kind == "balance":
        return f"centre of mass at least {item['lo']:g} mm inside the support{at}"
    if kind == "held":
        return ("every body held in its part, every joint together, and it "
                "comes apart with the fasteners out"
                + (f", {len(sim['bonded'])} bond(s) stated" if sim.get("bonded") else "")
                + (f", {len(sim['snap'])} snap(s) stated" if sim.get("snap") else ""))
    if kind in MAKE_KINDS:
        on_body = f" of {sim['body']}" if sim.get("body") else ""
        return (f"make{on_body}: at most {item['hi']:g} {MAKE_KINDS[kind][2]} "
                f"[limit: {item.get('limit_source', '?')}]")
    if kind in CNC_KINDS:
        on_body = f" of {sim['body']}" if sim.get("body") else ""
        return (f"cnc{on_body}: at most {item['hi']:g} {CNC_KINDS[kind][1]} "
                f"[limit: {item.get('limit_source', '?')}]")
    if kind in PRINT_KINDS:
        on_body = f" of {sim['body']}" if sim.get("body") else ""
        return (f"print{on_body}: at most {item['hi']:g} {PRINT_KINDS[kind][3]} "
                f"[limit: {item.get('limit_source', '?')}]")
    if kind in ("fem_stress", "fem_displacement"):
        what = ("von Mises stress" + (" away from the supports" if item.get("region") != "peak"
                                      else " (peak)")) if kind == "fem_stress" \
            else "largest displacement"
        bits = [f"{k.replace('_', ' ')} {'<=' if k.startswith('max') else '>='} {v:g}"
                for k, v in limits.items()]
        return (f"{what} of {sim.get('body')} under its loads: " + ", ".join(bits)
                + (f" [limit: {item['limit_source']}]" if item.get("limit_source") else ""))
    if kind in ("thermal_max", "flow_max"):
        return (f"hottest point of {item.get('of') or sim.get('body') or 'any body'} under its "
                f"heat{', the flow solved' if kind == 'flow_max' else ''}: at most "
                f"{item['hi']:g} C [limit: {item.get('limit_source', '?')}]")
    if kind == "run":
        said = json.dumps(sim.get("args") or {}, default=str)
        judged = ([", ".join(map(str, sim["checks"]))] if sim.get("checks") else
                  [] if sim.get("limits") else ["every check it makes"])
        judged += [f"{r['of']} {' and '.join(f'at {w} {r[k]:g}' for k, w in (('min', 'least'), ('max', 'most')) if k in r)}"
                   for r in sim.get("limits") or []]
        return (f"{sim.get('file') or sim.get('query')}" + (f" with {said[:200]}{'...' if len(said) > 200 else ''}"
                                                            if said != "{}" else "") + ": " + ", ".join(judged))
    if kind == "coupled":
        return (f"over {sim['duration_s']:g} s together: " + ", ".join(
            f"{r.get('of')} {'<=' if 'max' in r else '>='} {r.get('max', r.get('min'))}"
            for r in sim["limits"] if isinstance(r, dict)) + f" [limit: {item.get('limit_source', '?')}]")
    if kind in LIFTING_ARGS:
        return (f"{kind}: " + ", ".join(
            f"{r['of']} {'>=' if k == 'min' else '<='} {r[k]:g}" for r in sim["limits"]
            for k in ("min", "max") if _num(r.get(k)) is not None)
            + f" [limit: {item.get('limit_source', '?')}]")
    if kind == "joint_torque":
        return (f"{sim.get('joint')} holds at most {item['hi']:g}{at} "
                f"[limit: {item.get('limit_source', '?')}]")
    bits = [f"{k.replace('_', ' ')} {'<=' if k.startswith('max') else '>='} {v:g}"
            for k, v in limits.items()]
    return (("beam " + str(sim.get("case")) if "case" in sim else "column")
            + ": " + ", ".join(bits))


# ─── checking ───────────────────────────────────────────────────────────────

def _within(value, lo, hi, eps) -> bool:
    return ((lo is None or value >= lo - eps)
            and (hi is None or value <= hi + eps))


def _bodies(state, name):
    """(bodies, problem): the named body, or every measured body."""
    every = [b for b in ((state or {}).get("bodies") or [])
             if isinstance(b, dict) and not b.get("error")]
    if not name:
        return every, ""
    hit = [b for b in every if b.get("name") == name]
    if not hit:
        known = ", ".join(b.get("name", "?") for b in every) or "none"
        return [], f"there is no body named {name!r} (bodies: {known})"
    return hit, ""


def _extents(bodies):
    lows, highs = [], []
    for b in bodies:
        box = b.get("bounding_box_mm") or {}
        if box.get("min") and box.get("max"):
            lows.append(box["min"])
            highs.append(box["max"])
    if not lows:
        return None
    return [max(h[i] for h in highs) - min(lo[i] for lo in lows) for i in range(3)]


def _state_item(item, state) -> Result:
    kind, lo, hi = item["kind"], item.get("lo"), item.get("hi")
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    bodies, problem = _bodies(state, item.get("body"))
    if problem:
        return out(FAIL, problem)
    if kind == "bodies":
        n = len([b for b in bodies
                 if (b.get("volume_cm3") or 0) * 1000 >= item.get("min_volume_mm3", 0)])
        return out(PASS if _within(n, lo, hi, 0) else FAIL, f"{n} bod{'y' if n == 1 else 'ies'}")
    if not bodies:
        return out(FAIL, "nothing is built yet")
    if kind == "size":
        ext = _extents(bodies)
        if ext is None:
            return out(UNMEASURED, "no bounding box in the state")
        axis = item["axis"]
        value = (ext["xyz".index(axis)] if axis in "xyz" else
                 sorted(ext, reverse=True)["longest middle shortest".split().index(axis)])
        return out(PASS if _within(value, lo, hi, _EPS["mm"]) else FAIL,
                   f"{value:.3f} mm")
    if kind == "volume":
        value = sum((b.get("volume_cm3") or 0) for b in bodies) * 1000
        return out(PASS if _within(value, lo, hi, _EPS["mm3"]) else FAIL,
                   f"{value:.1f} mm3")
    if kind == "faces":
        n = sum(int(b.get("face_count") or 0) for b in bodies)
        return out(PASS if _within(n, lo, hi, 0) else FAIL, f"{n} faces")
    if kind == "through_holes":
        known = [b.get("through_holes") for b in bodies]
        if any(not isinstance(k, int) for k in known):
            return out(UNMEASURED, "the state does not count holes here")
        n = sum(known)
        return out(PASS if _within(n, lo, hi, 0) else FAIL,
                   f"{n} through-hole{'' if n == 1 else 's'}")
    return out(UNMEASURED, "")


def _deep_item(item, state, measure) -> Result:
    kind = item["kind"]
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    if measure is None:
        return out(UNCHECKED, "measured when you call `check` or `done`")
    if kind in MACHINE:
        return _machine_result(item, state, measure)
    names = [n for n in (item.get("a"), item.get("b"), item.get("body")) if n]
    for name in names:
        _, problem = _bodies(state, name)
        if problem:
            return out(FAIL, problem)
    try:
        if kind == "clearance":
            got = measure("clearance", a=item["a"], b=item["b"])
            if got.get("verdict") != "clear":
                gap = 0.0
                text = f"{item['a']} and {item['b']} {got.get('verdict', 'touch')}"
            else:
                gap = float(got["gap_mm"])
                text = f"gap {gap:.3f} mm"
            return out(PASS if _within(gap, item.get("lo"), item.get("hi"),
                                       _EPS["mm"]) else FAIL, text)
        if kind == "interference":
            got = measure("interference", a=item["a"], b=item["b"])
            vol = float(got.get("total_volume_mm3", got.get("volume_mm3", 0.0)) or 0.0)
            return out(PASS if vol <= item["hi"] + _EPS["mm3"] else FAIL,
                       f"{vol:.3f} mm3 shared")
        if kind == "fit":
            got = measure("fit", body=item["body"],
                          **{k: item[k] for k in ("min_engagement_mm", "min_clearance_mm")
                             if item.get(k)})
            return out(PASS if got.get("fits") else FAIL, str(got.get("summary", "")))
        args = {"body": item["body"]} if item.get("body") else {}
        got = measure("wall_thickness", **args)
        thin = got.get("min_mm")
        if thin is None:
            left = [f"{s['body']} ({s['kind']})" for s in got.get("skipped_kind") or []]
            said = f"; not made here, so left out: {', '.join(left)}" if left else ""
            return out(UNMEASURED, f"the kernel found no wall to measure{said}")
        cut = not got.get("complete", True)
        note = " (cut short by its time limit)" if cut else ""
        if cut and got.get("cut_short"):
            note = f" (the time limit cut short {', '.join(got['cut_short'])})"
        if thin is not None and got.get("body") and len(got.get("bodies") or []) > 1:
            # WHICH body, and each one's, so the model can tell a housing
            # wall from a gear's tooth or a screw's head in one reading.
            each = [f"{w.get('body')} {w['min_mm']:.3f}" if w.get("min_mm") is not None
                    else f"{w.get('body')} " + ("not reached" if not w.get("complete", True)
                                                 else "no wall")
                    for w in got["bodies"]][:12]
            note = f" on {got['body']}{note}; each body: {', '.join(each)}"
            if got.get("skipped_library"):
                note += f"; library parts left out: {', '.join(got['skipped_library'])}"
        others = [f"{s['body']} ({s['kind']})" for s in got.get("skipped_kind") or []
                  if s["body"] not in (got.get("skipped_library") or [])]
        if others:
            note += f"; not made here, so left out: {', '.join(others)}"
        if thin < item["lo"] - _EPS["mm"]:
            return out(FAIL, f"thinnest wall {float(thin):.3f} mm{note}")
        # A sample reads a wall thicker than it is, never thinner, so a cut
        # short sample can FAIL an item but never pass one: what it did not
        # reach may be thinner.
        if cut:
            return out(UNMEASURED, f"thinnest wall {float(thin):.3f} mm so far"
                       f"{note}: what it did not reach may be thinner; name "
                       f"the body")
        named = got.get("not_made") or {}
        said = ""
        if others:
            said += f"; not made here, so left out: {', '.join(others)}"
        if named:
            said += ("; " + ", ".join(f"{n} is {k}" for n, k in named.items())
                     + ": its walls are the maker's, not the design's")
        return out(PASS, f"thinnest wall {float(thin):.3f} mm{said}")
    except Unavailable as exc:
        return out(UNMEASURED, str(exc) or "cannot be measured here")
    except Exception as exc:    # noqa: BLE001 — the kernel's refusal is the result
        return out(FAIL, f"could not be measured: {exc}")


def _machine_result(item, state, measure) -> Result:
    """One machine-test item, measured by the kernel's query of the same name.

    PASS needs a COMPLETE answer. A figure that is a bound (a missing mass, a
    cut-short sweep) can still FAIL an item it already breaks, and otherwise reads
    NOT MEASURED. One built on the caller's own estimate (`guess`) is judged on its
    numbers and names the estimate (`_estimated`, `AGENT_FIGURES_PASS`).
    """
    kind, sim, limits = item["kind"], dict(item.get("sim") or {}), item.get("limits") or {}
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    if measure is None:
        return out(UNCHECKED, "measured when you call `check` or `done`")
    if sim.get("body"):
        _, problem = _bodies(state, sim["body"])
        if problem:
            return out(FAIL, problem)
    lo, hi = item.get("lo"), item.get("hi")
    try:
        if kind == "motion":
            got = measure("sweep", **sim)
            # Every line the kernel wrote, on the item's one line: the overlap
            # that was there before the sweep, COARSE and CUT SHORT come after
            # the first line, and keeping only the first showed a clean PASS
            # over a shaft sunk 143.8 mm3 into its boss (exp7 gearbox r4).
            lines = [ln.strip() for ln in str(got.get("summary", "")).splitlines()
                     if ln.strip()]
            first = "; ".join(lines) if lines else ""
            if got.get("ok") is True:
                return out(PASS, first)
            if got.get("ok") is False:
                return out(FAIL, first)
            return out(UNMEASURED, first + " (not a pass: the sweep did not "
                                   "finish)")
        if kind == "reach":
            args = {k: v for k, v in sim.items() if k not in ("body", "from_point")}
            reach = {"body": sim["body"]}
            if sim.get("from_point") is not None:
                reach["from_point"] = sim["from_point"]
            got = measure("sweep", reach=reach, collisions=False, **args)
            value = (got.get("reach") or {}).get("max_mm")
            if value is None:
                return out(UNMEASURED, "the sweep gave no reach")
            text = f"{value:.2f} mm"
            if hi is not None and value > hi + _EPS["mm"]:
                return out(FAIL, text)          # more poses can only reach further
            if not got.get("complete", True):
                return out(UNMEASURED, text + " (the sweep was cut short: a "
                                              "lower bound)")
            return out(PASS if _within(value, lo, hi, _EPS["mm"]) else FAIL, text)
        if kind == "mass":
            got = measure("mass", **{k: v for k, v in sim.items() if k != "body"})
            if sim.get("body"):
                row = next((b for b in got["bodies"] if b["name"] == sim["body"]), None)
                value = row.get("mass_g") if row else None
                whole, guessed = value is not None, [sim["body"]] \
                    if sim["body"] in got.get("guessed", []) else []
            else:
                value, whole = got.get("total_mass_g"), got.get("complete", False)
                guessed = got.get("guessed") or []
            if value is None:
                return out(UNMEASURED, "that body has no mass: it has no "
                                       "material and none was stated")
            text = f"{value:.2f} g" + ("" if whole else " (a lower bound: no mass "
                                       f"for {', '.join(got['missing'])})")
            if hi is not None and value > hi + 1e-6:
                return out(FAIL, text)          # more mass can only add
            if not whole:
                if lo is not None and hi is None and value >= lo:
                    return out(PASS, text)
                return out(UNMEASURED, text)
            return _estimated(out, PASS if _within(value, lo, hi, 1e-6) else FAIL, text,
                              [f"the mass of {g}" for g in guessed])
        if kind == "balance":
            got = measure("balance", **sim)
            text = got.get("summary", "")
            if not got.get("complete", True):
                return out(UNMEASURED, text)
            return _estimated(out, PASS if got["margin_mm"] >= lo - _EPS["mm"] else FAIL,
                              f"{got['margin_mm']:.2f} mm inside the support"
                              if got["margin_mm"] >= 0 else
                              f"{-got['margin_mm']:.2f} mm OUTSIDE the support",
                              [f"the mass of {g}" for g in got.get("guessed") or []])
        if kind == "joint_torque":
            args = {("joints" if k == "joint" else k): ([v] if k == "joint" else v)
                    for k, v in sim.items()}
            got = measure("statics", **args)
            row = (got.get("joints") or [None])[0]
            if row is None:
                return out(UNMEASURED, "; ".join(got.get("skipped") or ["no load"]))
            unit = row["unit"]
            text = (f"{row['load_abs']:.4f} {unit} against a limit of {hi:g} {unit} "
                    f"[{item['limit_source']}]")
            if not row["complete"]:
                return out(UNMEASURED, f"{row['load_abs']:.4f} {unit}, INCOMPLETE: "
                                       f"no mass for {', '.join(row['missing'])}")
            return _estimated(out, PASS if row["load_abs"] <= hi + 1e-9 else FAIL, text,
                              list(row.get("guessed") or []) + _limit_guessed(item))
        if kind in ("fem_stress", "fem_displacement"):
            return _fem_result(item, sim, limits, measure, out)
        if kind == "thermal_max":
            return _thermal_result(item, sim, measure, out)
        if kind == "flow_max":
            return _flow_result(item, sim, measure, out)
        if kind == "run":
            return _run_result(item, sim, measure, out)
        if kind == "coupled":
            return _coupled_result(item, sim, measure, out)
        if kind in LIFTING_ARGS:
            return _lifting_result(item, sim, measure, out)
        if kind in PRINT_KINDS:
            return _print_result(item, sim, measure, out)
        if kind in CNC_KINDS:
            return _cnc_result(item, sim, measure, out)
        if kind in MAKE_KINDS:
            return _make_result(item, sim, measure, out)
        return _structure_result(item, sim, limits, measure, out)
    except Unavailable as exc:
        return out(UNMEASURED, str(exc) or "cannot be measured here")
    except Exception as exc:    # noqa: BLE001 — the kernel's refusal is the result
        return out(FAIL, f"could not be measured: {exc}")


def _fem_result(item, sim, limits, measure, out) -> Result:
    """A finite-element item. PASS and FAIL need a solve that was MADE and that
    reads one place: a setup the solver could not take, a missing number, a solver
    that is not here, a peak at a constraint edge (mesh-dependent, not a yield
    prediction), a reaction that does not equal the load, or a mesh that was asked
    to converge and did not, is NOT MEASURED with the reason. A figure that is the
    caller's own estimate (the modulus, the yield, the density, the limit) is judged
    on and named (`_estimated`); the verdict lists the material figures it used."""
    kind = item["kind"]
    got = measure("stress", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the finite-element solve was not made"))
    estimates = [n for n in got.get("estimates") or [] if n != "poisson"] + _limit_guessed(item)
    inputs = got.get("inputs") or {}
    figures = "; ".join(f"{k} {v['value']:g} [{v['source']}]" for k, v in inputs.items()
                        if isinstance(v, dict) and k in ("E_gpa", "poisson", "density_g_cm3",
                                                         "expansion_per_k", "reference_c"))
    unbalanced = [w for w in got.get("warnings") or []
                  if w.startswith(("the reaction does not", "the heat in does not"))]
    if unbalanced:
        return out(UNMEASURED, unbalanced[0])
    conv = got.get("convergence") or {}
    sizing = f"mesh {got['mesh']['size_mm']:g} mm" + ("" if sim.get("converge") else
                                                       ", not checked for convergence")
    if got.get("poisson_guessed"):
        # Judged, never voided, whatever the switch: Poisson's ratio moves a bending
        # answer by about 1 %; it rides in the item's text.
        sizing += (f"; Poisson's ratio {got['inputs']['poisson']['value']:g} is the "
                   f"caller's own estimate")
    if figures:
        sizing += f"; {figures}"
    if kind == "fem_displacement":
        value = got["max_displacement_mm"]
        text = (f"largest displacement {value:.4g} mm against a limit of "
                f"{limits['max_displacement_mm']:g} mm [{item.get('limit_source')}] ({sizing})")
        if sim.get("converge") and conv.get("ran") and not conv.get("displacement_converged"):
            return out(UNMEASURED, text + f"; NOT CONVERGED: it moved "
                       f"{100 * conv['max_displacement_change']:+.1f}% on halving the mesh")
        return _estimated(out, PASS if value <= limits["max_displacement_mm"] else FAIL, text,
                          estimates)
    region = item.get("region") or "away"
    if region == "away":
        away = got.get("peak_away_from_constraints")
        if away is None:
            return out(UNMEASURED, "no node lies far enough from the fixed and loaded faces to "
                                   "read a stress there (give `away_mm`, or ask for region "
                                   "`peak`)")
        value, where = away["von_mises_mpa"], f"away from the supports (>= {away['min_distance_mm']:g} mm)"
        converged = conv.get("peak_away_converged")
    else:
        value, where = got["max_von_mises_mpa"], "at the peak"
        converged = conv.get("peak_converged")
        if got.get("peak_at_constraint"):
            return out(UNMEASURED, f"the peak von Mises stress {value:.1f} MPa sits at a fixed or "
                                   f"loaded face's edge: it depends on the mesh and is not a "
                                   f"yield prediction. Use region `away`")
    parts, bad = [], False
    if "max_stress_mpa" in limits:
        parts.append(f"von Mises {value:.2f} MPa {where} against a limit of "
                     f"{limits['max_stress_mpa']:g} MPa [{item.get('limit_source')}]")
        bad = bad or value > limits["max_stress_mpa"]
    if "min_safety_factor" in limits:
        yld = (got.get("inputs") or {}).get("yield_mpa")
        if yld is None:
            return out(UNMEASURED, "no safety factor: `yield_mpa` was not given")
        factor = yld["value"] / value if value > 0 else float("inf")
        parts.append(f"safety factor {factor:.3g} {where} against {limits['min_safety_factor']:g} "
                     f"[yield: {yld['source']}]")
        bad = bad or factor < limits["min_safety_factor"]
    text = "; ".join(parts) + f" ({sizing})"
    if sim.get("converge") and conv.get("ran") and converged is False:
        return out(UNMEASURED, text + "; NOT CONVERGED on halving the mesh")
    if "min_safety_factor" not in limits:
        estimates = [n for n in estimates if n != "yield_mpa"]
    return _estimated(out, FAIL if bad else PASS, text, estimates)


def _thermal_result(item, sim, measure, out) -> Result:
    """A temperature item: the hottest point of everything solved, or of the body `of`.
    A solve that was not made, a heat balance that does not close, or a mesh that was
    asked to converge and did not is NOT MEASURED; a figure that is the caller's own
    estimate is judged and named (`_estimated`)."""
    got = measure("thermal", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the heat solve was not made"))
    value, of = got["max_temp_c"], item.get("of")
    if of:
        rows = got.get("bodies") or [{"body": got.get("body"), "max_temp_c": value}]
        value = next((r.get("max_temp_c") for r in rows if r.get("body") == of), None)
        if value is None:
            return out(UNMEASURED, f"`of` names {of!r}, which is not one of the bodies solved: "
                                   f"{', '.join(str(r.get('body')) for r in rows)}")
    march = got.get("transient")
    if march:
        # over time each body has a peak of its own, not all at the hottest one's moment
        value = next((r["peak_c"] for r in march["bodies"] if r["body"] == of), march["peak_c"])
        if march["still_rising"] and value <= item["hi"]:
            return out(UNMEASURED, f"{value:.2f} C and still rising when the {march['duration_s']:g} s "
                                   f"ran out: give a longer `transient.duration_s`")
    if not (got.get("heat_balance") or {}).get("closes", True):
        return out(UNMEASURED, next((w for w in got.get("warnings") or []
                                     if w.startswith("the heat in does not")),
                                    "the heat balance does not close"))
    figures = "; ".join(f"{k} {v['value']:g} [{v['source']}]"
                        for k, v in (got.get("inputs") or {}).items())
    conv = got.get("convergence") or {}
    text = (f"hottest {value:.2f} C{' in ' + of if of else ''} against a limit of "
            f"{item['hi']:g} C [{item.get('limit_source')}] (mesh {got['mesh']['size_mm']:g} mm"
            + ("" if conv.get("ran") else ", not checked for convergence")
            + (f"; {figures}" if figures else "") + ")")
    if conv.get("ran") and not conv.get("converged"):
        return out(UNMEASURED, text + "; NOT CONVERGED on halving the mesh")
    return _estimated(out, PASS if value <= item["hi"] else FAIL, text,
                      list(got.get("estimates") or []) + _limit_guessed(item))


def _flow_result(item, sim, measure, out) -> Result:
    """`_thermal_result` for `simulate flow`: a flow that had not settled, that lost heat or
    fluid, or that was asked to converge and did not is NOT MEASURED."""
    got = measure("flow", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the flow was not solved"))
    value, of = got.get("max_temp_c"), item.get("of")
    if of:
        value = next((r.get("max_temp_c") for r in got["bodies"] if r.get("body") == of), None)
    if value is None:
        return out(UNMEASURED, f"no temperature for {of or 'any body'}: the bodies solved are "
                               f"{', '.join(r['body'] for r in got['bodies']) or 'none'}")
    doubt = next((w for w in got.get("warnings") or [] if "do not trust the" in w), None)
    if doubt:
        return out(UNMEASURED, doubt)
    conv = got.get("convergence") or {}
    text = (f"hottest {value:.2f} C{' in ' + of if of else ''} against a limit of {item['hi']:g} C "
            f"[{item.get('limit_source')}] ({got['summary']}"
            + ("" if conv.get("ran") else "; not checked for convergence") + ")")
    if conv.get("ran") and not conv.get("converged"):
        return out(UNMEASURED, text + "; NOT CONVERGED between two grids")
    return _estimated(out, PASS if value <= item["hi"] else FAIL, text,
                      list(got.get("estimates") or []) + _limit_guessed(item))


#: Statuses of an answer that no pass rests on.
UNSOUND = ("CUT SHORT", "INCOMPLETE", "COARSE STEP")


def said_of_itself(answer) -> dict:
    """What an answer of any query says against itself: {estimates, warnings, doubts, not_measured},
    each a list of words. One place, so nothing that reads answers in general reads past one."""
    out = {"estimates": [], "warnings": [], "doubts": [], "not_measured": []}
    if not isinstance(answer, dict):
        return out
    for name, into in (("estimates", "estimates"), ("guessed", "estimates"), ("warnings", "warnings"),
                       ("doubts", "doubts"), ("not_held", "doubts"), ("set_aside", "doubts")):
        said = answer.get(name)
        out[into] += [str(one) for one in said] if isinstance(said, list) else []
    if answer.get("guessed") is True:               # one figure, its source the answer's
        out["estimates"].append(str(answer.get("source") or "a figure it names a guess"))
    if answer.get("measured") is False:
        why = answer.get("summary") or "; ".join(map(str, answer.get("reasons") or [])) or "no reason"
        out["not_measured"].append(str(why)[:600])
    status = str(answer.get("status") or "")
    if status in UNSOUND:
        out["doubts"].append(f"status {status}")
    for name, words in (("settled", "had not settled"), ("complete", "INCOMPLETE")):
        if answer.get(name) is False:
            out["doubts"].append(words)
    if answer.get("cut_short"):
        out["doubts"].append("it was cut short")
    grids = answer.get("convergence")
    if isinstance(grids, dict) and grids.get("converged") is False and grids.get("ran"):
        out["doubts"].append("NOT CONVERGED between two grids")
    return out


def keep_check(rows: dict, row: dict) -> None:
    """One more check *row* {name, ok, ...} among *rows*: said more than once, one False decides it,
    and the first time it was is the one kept."""
    last, ok = rows.get(row["name"]), row["ok"]
    if last is None or (last["ok"] is not False and (not ok or last["ok"] is True)):
        rows[row["name"]] = row


def verdict_row(row: dict) -> dict:
    return dict(row, verdict={True: "PASS", False: "FAIL", None: "NOT MEASURED"}[row["ok"]])


def check_words(c: dict) -> str:
    return (f"{c['verdict']} {c['name']}" + (f": {c['says']}" if c.get("says") else "")
            + (f" ({c['why']})" if c.get("why") else "")
            + (f" (despite the doubts: {c['despite']})" if c.get("despite") else ""))


def checks_in(answer) -> list[dict]:
    """The checks the project's own code made, wherever in an answer they are."""
    out = []
    for at in (answer, answer.get("world"), (answer.get("motion") or {}).get("world")
               if isinstance(answer.get("motion"), dict) else None):
        rows = at.get("checks") if isinstance(at, dict) else None
        out += [c for c in rows if isinstance(c, dict) and "verdict" in c] if isinstance(rows, list) else []
    return out


def _run_result(item, sim, measure, out) -> Result:
    """Anything `run_code`, `simulate` or `measure` can answer, judged on the checks the project's
    code made in it, on `limits` of any number in it, or with neither on the query's own verdict.
    What the answer says against itself keeps a limit, or the query's own verdict, from being told, and a
    run that is UNSOUND keeps a check from passing, unless the item says `despite` why. A script's own
    checks have weighed its queries already (`script_run.DOUBTED`)."""
    asked = dict(sim.get("args") or {}) if "query" in sim else {
        k: sim[k] for k in ("file", "command", "python", "args", "seed", "time_limit_s") if k in sim}
    try:
        got = measure(sim["query"] if "query" in sim else "run_code", **asked)
    except ValueError as exc:                     # refused in words (`llm.PipelineError` is one): nothing was run
        return out(UNMEASURED, f"could not be measured: {exc}")
    if not isinstance(got, dict):
        return out(UNMEASURED, "it gave no answer to judge")
    said, named = said_of_itself(got), [str(n) for n in sim.get("checks") or []]
    limits, every = sim.get("limits") or [], checks_in(got)
    where = (got.get("world") or {}).get("error") if isinstance(got.get("world"), dict) else None
    if isinstance(where, dict) and not every and not limits:
        return out(UNMEASURED, f"the world raised {where.get('error')} in {where.get('stage')}"
                   + (f", line {where['line']} ({where.get('code')})" if where.get("line") else ""))
    if got.get("measured") is False and not every:
        return out(UNMEASURED, str(got.get("summary") or "it was not run")
                   + (f" ({where['stage']}, line {where['line']})" if isinstance(where, dict) and where.get("line") else ""))
    rows = {c["name"]: c for c in every}
    judged = ([rows.get(n) or {"name": n, "verdict": "NOT MEASURED", "says": "no such check was made"} for n in named]
              or ([] if limits else every))
    words = [check_words(c) for c in judged]
    verdicts = [c["verdict"] for c in judged]
    if not sim.get("despite") and str(got.get("status")) in UNSOUND:
        verdicts = ["NOT MEASURED" if v == "PASS" else v for v in verdicts]
    against = [] if sim.get("despite") else said["doubts"] + said["not_measured"]
    for r in limits:
        try:
            value = _num(ranges.dig(got, r["of"].strip()))
        except KeyError:
            value = None
        if value is None:
            words.append(f"`{r['of']}` is not a number in the answer, which has {', '.join(sorted(map(str, got)))}")
            verdicts.append("NOT MEASURED")
            continue
        bound = any(r["of"] == b or r["of"].startswith(b + ".") for b in got.get("upper_bounds") or [])
        for which in ("min", "max"):
            limit = _num(r.get(which))
            if limit is None:
                continue
            kept = value >= limit if which == "min" else value <= limit
            words.append(f"{r['of']} {value:.5g} against at {'least' if which == 'min' else 'most'} {limit:g}")
            if bound and kept == (which == "min"):
                words[-1] += " (an upper bound, which cannot show that)"
                verdicts.append("NOT MEASURED")
            else:
                verdicts.append("NOT MEASURED" if against else "PASS" if kept else "FAIL")
    if not judged and not limits:
        own = ranges.verdict_of(str(sim.get("query") or ""), got)
        if own is None:
            return out(UNMEASURED, "nothing in it was judged: it makes no checks (`w.check` in a world, `check` in a "
                                   "script), and the item states no `limits`")
        words.append(str(got.get("summary") or "").splitlines()[0][:400])
        verdicts.append("NOT MEASURED" if against else "PASS" if own else "FAIL")
    text = "; ".join(words) + (f" [{item['limit_source']}]" if limits else "")
    if said["doubts"] + said["not_measured"]:
        text += ("; set aside, as the item says (" + str(sim["despite"]) + "): " if sim.get("despite") else
                 "; in doubt: ") + " | ".join((said["doubts"] + said["not_measured"])[:4])
    if "FAIL" in verdicts:
        return _estimated(out, FAIL, text, said["estimates"] + (_limit_guessed(item) if limits else []))
    if "NOT MEASURED" in verdicts or (got.get("measured") is False and not sim.get("despite")):
        return out(UNMEASURED, text)
    return _estimated(out, PASS, text, said["estimates"] + (_limit_guessed(item) if limits else []))


def _coupled_result(item, sim, measure, out) -> Result:
    """Every limit of a `simulate coupled`. One it broke FAILS; one it kept while the run was cut
    short, too coarse, or rests on a flow that had not settled is NOT MEASURED. A doubt counts
    against the limits it bears on (each row's `doubts`); one that bears on none of them is
    listed in the verdict, and so is one set aside by a tolerance the item states."""
    got = measure("coupled", **sim)
    rows = got.get("limits") or []
    if not got.get("measured") or not rows:
        return out(UNMEASURED, str(got.get("summary") or "the simulations were not run together"))
    text = "; ".join(f"{r['of']} worst {r['worst']:g} at {r['at_s']:g} s against "
                     f"{'at most' if 'max' in r else 'at least'} {r.get('max', r.get('min')):g}"
                     if r.get("worst") is not None else f"{r['of']}: {r.get('why')}" for r in rows)
    text += f" [{item.get('limit_source')}]"
    every = list(got.get("doubts") or [])
    # a limit broken before the run was cut short stays broken, whatever came after
    against = [[d for d in (r["doubts"] if "doubts" in r else every)
                if not (r["ok"] is False and d.startswith("CUT SHORT"))] for r in rows]
    broken = any(r["ok"] is False and not d for r, d in zip(rows, against))
    doubts = list(dict.fromkeys(d for row in against for d in row))
    if doubts:
        text += f"; {doubts[0]}"
    elif every and any("doubts" not in r or r["doubts"] for r in rows):
        text += f"; {every[0]}"                 # the cut after a limit was already broken
    apart = [d for d in every if "doubts" in rows[0] and not any(d in r.get("doubts", []) for r in rows)]
    if apart:
        text += "; doubts that do not bear on these limits: " + " | ".join(apart)
    if got.get("tolerances"):
        text += "; judged with " + ", ".join(f"{k} {v:g}" for k, v in got["tolerances"].items()) \
            + ", not the default"
    if got.get("set_aside"):
        text += "; set aside: " + " | ".join(got["set_aside"])
    if not (got.get("step_check") or {}).get("ran"):
        text += "; the step was not checked against half of it"
    if not broken and (doubts or any(r["ok"] is None for r in rows)):
        return out(UNMEASURED, text)
    return _estimated(out, FAIL if broken else PASS, text,
                      list(got.get("estimates") or []) + _limit_guessed(item))


def _lifting_result(item, sim, measure, out) -> Result:
    """Every limit of an `airfoil`, `wing` or `propeller`. An answer that does not hold (stalled,
    not converged, read outside its solved sections, boiling) is NOT MEASURED. So is a limit an
    upper bound (a stall angle) meets only because it is one: under the bound is not over it."""
    sim = dict(sim)
    rows = sim.pop("limits")
    got = measure(item["kind"], **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "it was not solved"))
    said, broken, unsure = [], False, []
    for r in rows:
        of = r["of"].strip()
        try:
            value = _num(ranges.dig(got, of))
        except KeyError:
            value = None
        if value is None:
            said.append(of)
            unsure.append(f"`{of}` is not a number in the answer, which has {', '.join(sorted(got))}")
            continue
        row = got
        if of.startswith("points."):
            row = ranges.dig(got, ".".join(of.split(".")[:2]))
        unsure += [w for w in row.get("not_held") or [] if w not in unsure]
        bound = any(of == b or of.startswith(b + ".") for b in got.get("upper_bounds") or [])
        for which in ("min", "max"):
            limit = _num(r.get(which))
            if limit is None:
                continue
            kept = value >= limit if which == "min" else value <= limit
            said.append(f"{of} {value:.5g} against at {'least' if which == 'min' else 'most'} {limit:g}")
            if bound and kept == (which == "min"):
                unsure.append(f"{of} is an upper bound, so it cannot show this limit is "
                              f"{'met' if kept else 'broken'}")
            else:
                broken = broken or not kept
    text = "; ".join(said) + f" [{item.get('limit_source')}]"
    if unsure:
        return out(UNMEASURED, text + "; " + "; ".join(unsure))
    return _estimated(out, FAIL if broken else PASS, text,
                      list(got.get("estimates") or []) + _limit_guessed(item))


def _make_result(item, sim, measure, out) -> Result:
    """A make item: the figure summed over the bodies `simulate make` measured for it.
    No body measured (no process stated, the wrong process, the time limit) is NOT
    MEASURED; a guessed draft or limit is judged and named."""
    key, _, words = MAKE_KINDS[item["kind"]]
    got = measure("make", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the make check was not made"))
    rows = [r for r in got.get("bodies") or []
            if r.get("measured") and isinstance(r.get(key), (int, float))]
    if not rows:
        why = str(got.get("summary") or "")
        return out(UNMEASURED, f"no body was measured for this ({why})")
    value = float(sum(r[key] for r in rows))
    hi = item["hi"]
    text = (f"{value:g} {words} against at most {hi:g} [{item.get('limit_source')}] on "
            f"{', '.join(r['body'] for r in rows)}")
    places = []
    for r in rows:
        for p in (r.get("pulls") or [{}])[0].get("undercut_places", [])[:2] \
                if key == "undercut_mm2" else r.get("unreachable_places", [])[:2] \
                if key == "unreachable_mm2" else r.get("sharp_inside_places", [])[:2] \
                if key == "sharp_inside_corners" else []:
            places.append(f"{r['body']} at {p.get('at_mm')}")
    if places:
        text += f"; largest at {'; '.join(places)}"
    guessed = _limit_guessed(item)
    if sim.get("min_draft_deg") is not None and str(sim.get("draft_source", "guess")).lower() \
            .startswith("guess"):
        guessed.append("min_draft_deg")
    return _estimated(out, PASS if value <= hi + 1e-6 else FAIL, text, guessed)


def _cnc_result(item, sim, measure, out) -> Result:
    """A CNC item. Tool runs the time limit cut leave `leftover` an UPPER BOUND, which
    can pass an item it already meets and never fail one, and `past_flute` no bound at
    all; `unreached` needs no tool, so they do not touch it. A body not read leaves a
    lower bound, which can only fail. A figure that was not stated is NOT MEASURED."""
    question, words = CNC_KINDS[item["kind"]]
    got = measure("cnc", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the CNC check was not made"))
    answer = got["answers"][question]
    if not answer.get("measured"):
        return out(UNMEASURED, str(answer.get("why") or "not measured"))
    value, hi = answer["volume_mm3"], item["hi"]
    text = f"{value:g} {words} against at most {hi:g} [{item.get('limit_source')}]"
    where = [(p["volume_mm3"], row["body"], p["at_mm"])
             for row in got.get("bodies") or []
             for key, places in (row.get("places") or {}).items()
             if question in (key, "leftover") and (question != "leftover" or key != "past_flute")
             for p in places]
    if where and value > 0:
        _, body, (x, y, z) = max(where, key=lambda w: w[0])
        text += f"; largest on {body} at [{x:g}, {y:g}, {z:g}]"
    left = [f"{s['body']} ({s['kind']})" for s in got.get("skipped_kind") or []]
    left += [f"{n} (not a solid)" for n in got.get("skipped_not_solid") or []]
    if left:
        text += f"; not milled: {', '.join(left)}"
    guessed = list(answer.get("guessed") or []) + _limit_guessed(item)
    unread = got.get("not_read") or []
    cut = question != "unreached" and any(
        not row.get("complete", False) for row in got.get("bodies") or [])
    if cut and (question == "past_flute" or value > hi + 1e-6):
        return out(UNMEASURED, text + ": the time limit cut the check short, so this is "
                   + ("no bound either way" if question == "past_flute" else "an upper bound")
                   + "; name the body or raise `time_limit_s`")
    if value > hi + 1e-6:
        if guessed:
            text += f"; resting on the caller's own estimate of {', '.join(guessed)}"
        return out(FAIL, text)
    if unread:
        return out(UNMEASURED, text + f" so far: {', '.join(unread)} not read (time limit)")
    return _estimated(out, PASS, text, guessed)


def _print_result(item, sim, measure, out) -> Result:
    """A print item. Every figure only grows with what is read, so a slice cut short
    can FAIL an item it already breaks; PASS needs every layer read. A setting or a
    limit that is the caller's own estimate is judged both ways on the numbers and named
    in the verdict (SOURCES_INFORM.md). A setting that was not stated is NOT MEASURED."""
    question, key, _, words = PRINT_KINDS[item["kind"]]
    got = measure("print", **sim)
    if not got.get("measured"):
        return out(UNMEASURED, str(got.get("summary") or "the print check was not made"))
    answer = got["answers"][question]
    if not answer.get("measured"):
        return out(UNMEASURED, str(answer.get("why") or "not measured"))
    value, hi = answer[key], item["hi"]
    text = f"{value:g} {words} against at most {hi:g} [{item.get('limit_source')}]"
    # with no bridge length stated every bridge counts as unsupported, so a figure
    # over its limit only by what bridges is a question about that missing setting
    bridged = 0.0
    if question == "overhang" and "bridge_mm" in (got.get("missing") or []):
        bridged = sum((row.get("bridges") or {}).get("area_mm2", 0.0)
                      for row in got.get("bodies") or [])
        if bridged > 0:
            text += f", {bridged:g} of it bridges (no `bridge_mm` stated)"
    where = _print_where(got, question, key)
    if where:
        text += f"; largest {where}"
    left = [f"{s['body']} ({s['kind']})" for s in got.get("skipped_kind") or []]
    left += [f"{n} (not a solid)" for n in got.get("skipped_not_solid") or []]
    if left:
        text += f"; not sliced: {', '.join(left)}"
    guessed = list(answer.get("guessed") or []) + _limit_guessed(item)
    cut = not answer.get("complete", False)
    if value > hi + 1e-6:
        if value - bridged <= hi + 1e-6:
            return out(UNMEASURED, text + "; it is over only counting the bridges: state "
                                          "`bridge_mm` to settle it")
        if guessed:
            text += f"; resting on the caller's own estimate of {', '.join(guessed)}"
        if cut:
            text += "; not every layer was read, so it is at least this"
        return out(FAIL, text)
    if cut:
        names = got.get("incomplete") or []
        return out(UNMEASURED, text + f" so far: not every layer of {', '.join(names)} was "
                   f"read (the time limit, or a section that could not be read), so this is "
                   f"a lower bound; name the body or raise `time_limit_s`")
    return _estimated(out, PASS, text, guessed)


def _print_where(got, question, key):
    """The body and place of the largest finding of *question*, in a phrase."""
    size = "volume_mm3" if question == "unprinted" else "area_mm2"
    found = [(place[size], row["body"], place)
             for row in got.get("bodies") or []
             for place in (row.get(question) or {}).get("places") or []]
    if not found:
        return ""
    _, body, place = max(found, key=lambda f: f[0])
    x, y, z = place["at_mm"]
    return f"on {body} at [{x:g}, {y:g}, {z:g}]"


def _structure_result(item, sim, limits, measure, out) -> Result:
    if "case" in sim:
        got = measure("beam", **sim)
        if not got.get("reliable", True):
            return out(UNMEASURED, got["summary"])
        checks = []
        for key, value, bad in (
                ("max_deflection_mm", got["deflection_mm"], lambda v, lim: v > lim),
                ("max_stress_mpa", got["max_bending_stress_mpa"], lambda v, lim: v > lim),
                ("min_safety_factor", got.get("safety_factor"), lambda v, lim: v < lim)):
            if key not in limits:
                continue
            if value is None:
                return out(UNMEASURED, "no yield stress was given, so there is "
                                       "no safety factor")
            checks.append((key, value, bad(value, limits[key]), limits[key]))
        words = "; ".join(f"{k.replace('_', ' ')} {v:.4g} against {lim:g}"
                          for k, v, _, lim in checks)
        return _estimated(out, FAIL if any(b for _, _, b, _ in checks) else PASS,
                          words + f" [{got['source']}]",
                          ["the material values"] if got.get("guessed") else [])
    got = measure("buckle", **sim)
    need = limits["min_buckling_factor"]
    load = sim["load_n"]
    factor = got.get("factor")
    if factor is None:
        up = got.get("yield_load_n")
        if up is not None and up < need * load:
            return out(FAIL, f"even the yield load {up:.5g} N is under "
                             f"{need:g} x {load:g} N")
        return out(UNMEASURED, got["summary"])
    return _estimated(out, PASS if factor >= need else FAIL,
                      f"buckling factor {factor:.3g} against {need:g} "
                      f"(critical {got['critical_load_n']:.5g} N) [{got['source']}]",
                      ["the material values"] if got.get("guessed") else [])


def _ranged_item(item, state, measure) -> Result:
    """One item checked at every end of its ranges. PASS when it passes at all of
    them, FAIL when it fails at all of them; anything else is NOT MEASURED, and
    says at which ends it passes, fails or could not be judged."""
    raw, kind = item["ranged"], item["kind"]
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    if measure is None and kind in DEEP:
        return out(UNCHECKED, "measured when you call `check` or `done`")
    found = ranges.find(raw)
    rows = []
    for end in ranges.ends(found):
        sub, problems = normalise_item(ranges.at(raw, end))
        if problems:
            rows.append((ranges.label(end), None, "; ".join(problems)))
            continue
        got = _deep_item(sub, state, measure) if kind in DEEP else _state_item(sub, state)
        if got.status == UNCHECKED:
            return out(UNCHECKED, got.measured)
        judged = {PASS: True, FAIL: False}.get(got.status)
        if got.measured.startswith("could not be measured"):
            judged = None               # the kernel refused: that end proves nothing
        rows.append((ranges.label(end), judged, got.measured))
    word, said = ranges.combine(rows)
    status = {"holds": PASS, "fails": FAIL}.get(word, UNMEASURED)
    return out(status, f"{said} {ranges.footer(raw, found)}")


def _held_results(item, measure) -> list[Result]:
    """The `held` item as one result, or one FAIL per loose piece, so each
    can be given up by name (`held:servo_base`)."""
    says = item["says"]
    one = lambda status, measured: [Result(  # noqa: E731
        item["id"], says, "held", status, measured)]
    if measure is None:
        return one(UNCHECKED, "measured when you call `check` or `done`")
    try:
        got = measure("held", **dict(item.get("sim") or {}))
    except Unavailable as exc:
        return one(UNMEASURED, str(exc) or "cannot be measured here")
    except Exception as exc:    # noqa: BLE001 — a check that could not run is not a fail
        return one(UNMEASURED, f"could not be measured: {exc}")
    # A take-apart cut short by its time limit proves nothing: NOT MEASURED,
    # never passed with the rest. Nor does a slide test the limit left out:
    # what was found loose fails, and what was not tested is named.
    apart = got.get("apart") or {}
    unfinished = [Result(f"{item['id']}:apart", "it comes apart with the fasteners "
                         "out, so it can be put together", "held", UNMEASURED,
                         str(apart.get("text") or "not finished"))] \
        if apart.get("ok", True) is None else []
    missed = [str(x.get("text") or x.get("id")) for x in got.get("not_measured") or []
              if x.get("what") != "apart"]
    # Nothing found loose: `ok` True, or None when the limit left something out.
    clean = not got.get("loose") and got.get("ok") is not False
    untested = [str(n) for n in got.get("untested") or []]
    if clean and missed:
        return one(UNMEASURED, f"{'; '.join(missed)}. {got.get('summary', '')}") + unfinished
    if clean and untested:
        # Several bodies, none filed in a part: the slide test had nothing it
        # was asked to hold together, so it says nothing either way.
        return one(UNMEASURED, f"{', '.join(untested)} are in no part, so none was "
                               f"tested for holding together: {got.get('summary', '')}. "
                               f"File the bodies that must stay together in one part "
                               f"(`make_part`) and they are slid against each other") \
            + unfinished
    if clean:
        return one(PASS, str(got.get("summary", ""))) + unfinished
    out = []
    for piece in got.get("loose") or []:
        out.append(Result(f"{item['id']}:{str(piece['id']).lower()}",
                          {"body": f"{piece['id']} is held",
                           "invalid": f"{piece['id']} is a valid solid",
                           "apart": "it comes apart with the fasteners out, so "
                                    "it can be put together"}.get(
                              piece.get("what"), f"joint {piece['id']} holds together"),
                          "held", FAIL, piece.get("text", "")))
    if missed:
        out.append(Result(f"{item['id']}:not_measured", "the rest is held", "held",
                          UNMEASURED, "; ".join(missed)))
    return (out or one(FAIL, str(got.get("summary", "")))) + unfinished


def evaluate(items: list[dict], state, *, measure=None,
             blocking: list[str] | None = None, held: bool = False) -> list[Result]:
    """Every item against the part as it stands. Never raises.

    *measure* is `llm.measure`-shaped (`measure(query, **args)`); without it
    the three geometric kinds read UNCHECKED, which is the cheap pass run after
    every operation. *blocking* is the text of each BLOCKING finding `check`
    has now (None leaves the harness's own item out). *held* adds the
    harness's `held` item when the list has none of that kind.
    """
    results: list[Result] = []
    if blocking is not None:
        results.append(Result(
            CHECK_ID, "no blocking finding from `check`", "check",
            FAIL if blocking else PASS,
            f"{len(blocking)} blocking: " + "; ".join(blocking)
            if blocking else "none"))
    if held and not any(i["kind"] == "held" for i in items):
        items = [{"id": HELD_ID, "kind": "held", "sim": {},
                  "says": "every body is held in its part and every joint "
                          "holds its parts together"}] + list(items)
    for item in items:
        if item["kind"] == "held":
            results += _held_results(item, measure)
        elif item["kind"] == "stated" and item.get("problem"):
            results.append(Result(item["id"], item["says"],
                                  item.get("asked_kind") or "stated", UNMEASURED,
                                  f"cannot be measured as written: {item['problem']}"
                                  f" (declare it again with the same id)"))
        elif item["kind"] == "stated":
            results.append(Result(item["id"], item["says"], "stated", UNMEASURED,
                                  "a judgement; nothing measured it"))
        elif item.get("ranged"):
            results.append(_ranged_item(item, state, measure))
        elif item["kind"] in DEEP:
            results.append(_deep_item(item, state, measure))
        else:
            results.append(_state_item(item, state))
    return results


# ─── gating and reporting ───────────────────────────────────────────────────

def parse_give_up(raw) -> tuple[list[dict], list[str]]:
    """`done`'s give_up as [{id, why}], and what is wrong with it."""
    if raw in (None, [], ""):
        return [], []
    if not isinstance(raw, list):
        return [], ["`give_up` is a list of {id, why}"]
    out, problems = [], []
    for entry in raw:
        ident = str((entry or {}).get("id") or "").strip().lower() \
            if isinstance(entry, dict) else ""
        why = " ".join(str((entry or {}).get("why") or "").split()) \
            if isinstance(entry, dict) else ""
        if not ident:
            problems.append("a give_up entry needs the item's `id`")
        elif len(why) < MIN_WHY_CHARS:
            problems.append(f"giving up `{ident}` needs a reason (`why`), in a "
                            f"sentence the person can read")
        else:
            out.append({"id": ident, "why": why})
    return out, problems


def settle(results: list[Result], give_up: list[dict]) -> list[Result]:
    """The results with a failing item that was given up marked GIVEN_UP."""
    why = {g["id"]: g["why"] for g in give_up}
    out = []
    for r in results:
        said = why.get(r.id) or why.get(r.id.split(":", 1)[0])
        if r.status == FAIL and said:
            r = Result(r.id, r.says, r.kind, GIVEN_UP, r.measured, said)
        out.append(r)
    return out


def refusal(results: list[Result], give_up: list[dict]) -> str:
    """Why `done` is refused, or '' when it may end the run."""
    known = {r.id for r in results} | {r.id.split(":", 1)[0] for r in results}
    lines = [f"`{g['id']}` is not an item on the list" for g in give_up
             if g["id"] not in known]
    gone = {g["id"] for g in give_up}
    failing = [r for r in results if r.status == FAIL and r.id not in gone
               and r.id.split(":", 1)[0] not in gone]
    if not lines and not failing:
        return ""
    head = "`done` REFUSED. "
    if failing:
        head += (f"{len(failing)} measured item(s) fail:\n"
                 + "\n".join(f"  FAIL {r.id}: {r.says} - measured {r.measured}"
                             for r in failing)
                 + "\nFix the part and call `done` again. If an item cannot be "
                   "met, name it in `give_up` with the reason; the run then "
                   "ends as not done and says so.")
        if any(r.kind == "held" for r in failing):
            head += "\nWhat `held` counts: " + HELD_COUNTS + "."
    if lines:
        head += ("\n" if failing else "") + "; ".join(lines) + "."
    return head


def tally(results: list[Result]) -> dict:
    count = lambda s: sum(1 for r in results if r.status == s)  # noqa: E731
    return {"items": len(results), "passed": count(PASS), "failed": count(FAIL),
            "given_up": count(GIVEN_UP), "unmeasured": count(UNMEASURED)}


def ended_word(results: list[Result], *, finished: bool, built: bool) -> str:
    """How the run ended, for `summary.txt`, the ledger and the UI."""
    t = tally(results)
    if built and not finished:
        return "not done (stopped without `done`)"
    if t["given_up"] or t["failed"]:
        n = t["given_up"] + t["failed"]
        return f"not done ({n} acceptance item{'' if n == 1 else 's'} not met)"
    return "completed"


_MARK = {PASS: "PASS", FAIL: "FAIL", GIVEN_UP: "GIVEN UP", UNMEASURED: "NOT MEASURED",
         UNCHECKED: "NOT CHECKED"}


def report(items: list[dict], results: list[Result]) -> str:
    """The block appended to a run's summary: each item, as the harness found it."""
    if not results or (not items and all(
            r.id == CHECK_ID and r.status == PASS for r in results)):
        return ""            # nothing was declared and nothing is open
    t = tally(results)
    bits = [f"{t['passed']} passed"]
    for key, word in (("failed", "failed"), ("given_up", "given up"),
                      ("unmeasured", "not measured")):
        if t[key]:
            bits.append(f"{t[key]} {word}")
    by_id = {i["id"]: i for i in items}
    # Markdown: a client draws the summary as a list (the Mac app did), and a
    # model reads one just as well as it read the indented lines.
    lines = [f"**ACCEPTANCE** ({t['items']} item{'' if t['items'] == 1 else 's'}): "
             + ", ".join(bits), ""]
    for r in results:
        line = f"- {_MARK[r.status]} {r.id}: {r.says}"
        if r.measured:
            line += f" - {r.measured}"
        if r.status == GIVEN_UP:
            line += f" - given up: {r.why}"
        item = by_id.get(r.id) or {}
        if item.get("revised"):
            line += (f" [REVISED {item['revised']}x; first asked: "
                     f"{item.get('was', '?')}]")
        lines.append(line)
    return "\n".join(lines)


def digest(results: list[Result]) -> str:
    """One line after every operation: how many pass and which do not."""
    if not results:
        return ""
    t = tally(results)
    line = f"Acceptance: {t['passed']}/{t['items']} pass"
    bad = [r for r in results if r.status == FAIL]
    if bad:
        line += "; failing: " + ", ".join(f"{r.id} ({r.measured})" for r in bad[:4])
    other = [r.id for r in results if r.status in (UNCHECKED, UNMEASURED)]
    if other:
        line += "; not measured yet: " + ", ".join(other[:6])
    return line
