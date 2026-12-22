"""Score a built part against its acceptance sheet.

    python -m benchmark.scorer SHEET.json PART.step [--before START.step] [--json]
    python -m benchmark.scorer SHEET.json --run RUN_DIR [--json]
    python -m benchmark.scorer SHEET.json PART.step --joints J.json --state S.json

The part is a STEP file, the one artefact every condition shares (condition A
builds in Fusion, K, B and B2 on the kernel). This file reads and validates
the sheet; `measure.py` does the measuring, in a fresh one-shot `freecadcmd`
with its own settings folder, using FreeCAD's `Part` API and nothing of
Intuition CAD's. See `BENCHMARK.md`.

WHY IT SHARES NOTHING WITH `design_checks`: if Intuition CAD's parts were scored by
Intuition CAD's checks, Intuition CAD would win by grading its own homework
(`FRONTIER.md` §4.4). So the only thing imported from Intuition CAD is
`kernel_client.find_kernel`, to locate the FreeCAD binary, and every
reference number (a board's holes, a phone's size, a connector's opening)
comes from the sheet. `test_contracts` pins both.

A BLOCKED ITEM is one whose reference value is blank or disputed
(`BASELINE_BRIEFS.md` section 12): it carries `"blocked": "<why>"`, is never
sent to the measurer, and is reported `could_not_measure` with that reason, so
a sheet with one cannot pass and nothing is ever guessed to fill it.

A RESULT IS ONE OF THREE WORDS: `pass`, `fail`, or `could_not_measure`. The
third is never folded into the second (the D0 rule: a check that could not
run is reported as such). A sheet passes only when every measured item
passes and none could not be measured. `visual` items are `for_a_person`:
carried for the blind scorer, never counted either way.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEASURE = HERE / "measure.py"
SHEETS = HERE / "sheets"

SCHEMA = 1
MIN_ITEMS, MAX_ITEMS = 4, 8
#: A sheet may ask for more, up to this, by saying so (`max_items`). Only a
#: large brief does (`TREE_BRIEFS.md`); the baseline sheets keep 8.
CEILING_ITEMS = 16

#: The draft briefs' own nine kinds (`BENCHMARK.md` §2).
KINDS = ("size", "count", "position", "clearance", "wall", "interference",
         "motion", "present", "visual", "edit")

FACES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
#: A face name, or an axis letter meaning either side of it.
FACE_OR_EITHER = FACES + ("X", "Y", "Z")
AXIS_NAMES = ("X", "Y", "Z")
FRAME_WORDS = ("longest", "middle", "shortest")
SELECTOR_BY = ("volume", "zmax", "zmin")

RESULTS = ("pass", "fail", "could_not_measure", "for_a_person")

#: A joint's motion, as `joints.json` names it.
MOTIONS = ("revolute", "slider", "cylindrical", "ball", "rigid")

#: Every `kind/of` the scorer measures: (required fields, optional fields),
#: each field mapped to the type `_check_value` knows. `measure.MEASURES` has
#: one function per key, and `test_benchmark_sheets` pins that the two agree.
SPEC: dict[str, tuple[dict, dict]] = {
    "size/extent": ({"mm": "nums3", "tol_mm": "tol3"},
                    {"body": "body", "by": ("bbox", "faces")}),
    "size/profile": ({"widest_in": "fraction_range", "over_ends_min": "num"},
                     {"body": "body", "levels": "int",
                      "body_window_deg": "num"}),
    "size/angle": ({"between": "axis_pair", "deg": "num", "tol_deg": "num"},
                   {"body": "body"}),
    "size/hole": ({"diameter_mm": "ranges"},
                  {"body": "body", "axis": "axis", "ref": "ref",
                   "at_mm": "points2", "tol_mm": "num"}),
    "count/bodies": ({}, {"equals": "int", "min": "int", "max": "int",
                          "min_volume_mm3": "num"}),
    "count/holes": ({}, {"equals": "int", "min": "int", "max": "int",
                         "body": "body", "diameter_mm": "range",
                         "axis": "axis", "through": "bool"}),
    "count/openings": ({"face": "face_or_either"},
                       {"equals": "int", "min": "int", "max": "int",
                        "body": "body", "min_mm": "nums2",
                        "depth_mm": "num", "grid_mm": "num",
                        "clear_of": ("all",)}),
    "count/ribs": ({"equals": "int"},
                   {"body": "body", "spacing_tol_deg": "num",
                    "min_height_mm": "num", "min_coverage": "num",
                    "height_variation_max_mm": "num", "levels": "int",
                    "body_window_deg": "num"}),
    "position/hole": ({"ref": "ref", "at_mm": "points2", "tol_mm": "num"},
                      {"diameter_mm": "range"}),
    "position/opening": ({"ref": "ref", "ports": "ports", "tol_mm": "num"},
                         {"depth_mm": "num", "grid_mm": "num"}),
    "position/opening_or_bump": ({"ref": "ref", "ports": "ports",
                                  "tol_mm": "num"},
                                 {"depth_mm": "num", "grid_mm": "num",
                                  "bump_mm": "num"}),
    "position/open_area": ({"ref": "ref", "body": "body", "side": "face",
                            "region_mm": "rect", "min_area_mm2": "num"},
                           {"depth_mm": "num", "grid_mm": "num"}),
    "position/axis": ({"body": "body", "parallel_to": "axis"},
                      {"near_edge_mm": "num", "of_body": "body"}),
    "clearance/ref": ({"ref": "ref"},
                      {"gap_mm": "gaps", "against": "body",
                       "retains": "retains"}),
    "clearance/edge_distance": ({"min_mm": "num"},
                                {"body": "body",
                                 "diameter_mm": "range"}),
    "wall/min": ({"min_mm": "num"},
                 {"body": "body", "axes": "axes", "grid_mm": "num",
                  "part": ("grounded",)}),
    "wall/faces": ({"faces": "faces", "range_mm": "range"},
                   {"body": "body", "grid_mm": "num", "depth_mm": "num"}),
    "interference/overlap": ({"a": "body", "b": "body"},
                             {"max_mm3": "num", "max_gap_mm": "num"}),
    "interference/fit": ({"shaft": "body", "bores": "bodies",
                          "diametral_mm": "range"}, {}),
    "motion/turn": ({"moving": "body", "fixed": "bodies",
                     "axis_from": "body", "min_deg": "num"},
                    {"step_deg": "num", "max_mm3": "num"}),
    "present/vessel": ({}, {"body": "body", "rim_margin_mm": "num",
                            "angle_step_deg": "num",
                            "height_step_mm": "num"}),
    "present/countersink": ({"diameter_mm": "range", "deg": "num",
                             "tol_deg": "num"},
                            {"body": "body", "on": "end",
                             "holes_diameter_mm": "range"}),
    "present/corner_web": ({"min_leg_fraction": "num"},
                           {"body": "body", "grid_mm": "num"}),
    "present/region": ({"region_mm": "box", "filled": "bool"},
                       {"body": "body", "min_fraction": "num",
                        "grid_mm": "num"}),
    "count/hole_patterns": ({"pattern_mm": "points2", "diameter_mm": "range",
                             "tol_mm": "num"},
                            {"equals": "int", "min": "int", "max": "int",
                             "body": "body", "axis": "axis",
                             "rotations_deg": "nums", "in_bodies_min": "int"}),
    "interference/pairwise": ({}, {"max_mm3": "num"}),
    "size/volume": ({"max_mm3": "num"}, {"body": "body", "min_mm3": "num"}),
    "clearance/props_apart": ({"pattern_mm": "points2", "diameter_mm": "range",
                               "tol_mm": "num", "prop_diameter_mm": "num",
                               "min_gap_mm": "num", "motors": "int"},
                              {"body": "body", "axis": "axis",
                               "rotations_deg": "nums"}),
    "clearance/props_frame": ({"pattern_mm": "points2", "diameter_mm": "range",
                               "tol_mm": "num", "prop_diameter_mm": "num",
                               "plane_mm": "range", "margin_mm": "num",
                               "motors": "int"},
                              {"body": "body", "axis": "axis",
                               "rotations_deg": "nums", "max_mm3": "num"}),
    "edit/unchanged": ({"tol_mm3": "num", "size_tol_mm": "num"},
                       {"except": "boxes"}),
    # A machine: read from `joints.json` (and `state.json`, to find each body
    # among the STEP's solids). Joints are numbered from 1 in chain order.
    "interference/held": ({}, {"move_mm": "num", "across_axis": "bool"}),
    "interference/apart": ({}, {}),
    "count/joints": ({}, {"equals": "int", "min": "int", "max": "int",
                          "motion": MOTIONS, "chained": "bool"}),
    "position/joint_axis": ({"joint": "jindex", "axis": "axis",
                             "through_mm": "nums2", "tol_mm": "num"}, {}),
    "position/joint_axes_alike": ({"joints": "jindexes"}, {"horizontal": "bool"}),
    "size/reach": ({"from_joint": "jindex", "to_joint": "jindex",
                    "min_mm": "num"},
                   {"towards": "nums2", "tol_deg": "num"}),
    "count/servos": ({"box_mm": "nums3", "tol_mm": "num", "volume_mm3": "num"},
                     {"volume_tol": "num", "equals": "int", "min": "int",
                      "max": "int"}),
    "position/servo_axes": ({"box_mm": "nums3", "tol_mm": "num",
                             "volume_mm3": "num", "shaft_mm": "num",
                             "shaft_tol_mm": "num", "axis_tol_mm": "num"},
                            {"volume_tol": "num"}),
    "motion/sweep": ({"sweeps": "sweeps"},
                     {"combined": "turns", "step_deg": "num", "max_mm3": "num"}),
    "size/envelope": ({"bed_mm": "nums2", "max_height_mm": "num"},
                      {"body": "body"}),
    "size/footprint": ({"max_mm": "nums2"}, {}),
    # Written for the briefs a person would ask (BENCHMARK.md 3.3): a hinged
    # box and an arm that holds a weight.
    "size/outside": ({"mm": "nums3", "tol_mm": "num"}, {}),
    "position/joint_orientation": ({"joint": "jindex",
                                    "axis": ("Z", "horizontal")}, {}),
    "position/joint_at_edge": ({"joint": "jindex", "within_fraction": "fraction"},
                               {}),
    "interference/hinge_fit": ({"joint": "jindex", "diametral_mm": "range"},
                               {"axis_tol_mm": "num"}),
    "interference/joint_closed": ({"joint": "jindex", "max_gap_mm": "num"},
                                  {"max_mm3": "num"}),
    "size/reach_distance": ({"from_joint": "jindex", "to_joint": "jindex",
                             "min_mm": "num"}, {"max_mm": "num"}),
    "position/arm_level": ({"base_joint": "jindex", "shoulder_joint": "jindex",
                            "to_joint": "jindex", "max_deg": "num"}, {}),
    "position/servo_on_axis": ({"box_mm": "nums3", "tol_mm": "num",
                                "volume_mm3": "num", "axis_tol_mm": "num"},
                               {"volume_tol": "num"}),
    "motion/static_torque": ({"base_joint": "jindex", "payload_g": "num",
                              "density_g_cm3": "num", "servo_g": "num",
                              "rating_nm": "num", "box_mm": "nums3",
                              "tol_mm": "num", "volume_mm3": "num"},
                             {"volume_tol": "num", "joints": "jindexes"}),
    "position/balance": ({"base_joint": "jindex", "payload_g": "num",
                          "density_g_cm3": "num", "servo_g": "num",
                          "box_mm": "nums3", "tol_mm": "num",
                          "volume_mm3": "num"},
                         {"volume_tol": "num", "foot_band_mm": "num",
                          "min_margin_mm": "num"}),
    # A cantilever read off the part's own sections (BENCHMARK.md 3.4): the
    # load, the material the BRIEF states, and the one limit this item checks.
    "size/cantilever": ({"axis": "axis", "up": "axis", "wall_at_mm": "num",
                         "load_at_mm": "pos", "load_n": "pos", "e_gpa": "pos",
                         "yield_mpa": "pos", "check": ("deflection", "stress")},
                        {"max_mm": "pos", "max_fraction_of_yield": "fraction"}),
    "size/wall_contact": ({"face": "face", "at_mm": "num", "tol_mm": "num",
                           "min_area_mm2": "num"}, {}),
    "size/depth": ({"axis": "axis", "from_mm": "num", "min_mm": "num"},
                   {"max_mm": "num"}),
    # A gearbox, read off the teeth of the solids (BENCHMARK.md 3.5). `tol_mm`
    # is how far a centre distance may be from the sum of the pitch radii.
    "count/gears": ({}, {"equals": "int", "min": "int", "max": "int"}),
    "position/gear_joints": ({}, {"tol_mm": "num"}),
    "position/gear_mesh": ({}, {"tol_mm": "num"}),
    "size/gear_ratio": ({"ratio": "pos"}, {"tol_rel": "fraction", "tol_mm": "num"}),
    "size/shaft_ends": ({"min_mm": "num"}, {"tol_mm": "num"}),
    "motion/gear_turn": ({"turn_deg": "pos", "step_deg": "pos"},
                         {"max_mm3": "num", "tol_mm": "num"}),
}

#: Fields every item may carry whatever its kind.
COMMON = {"id", "says", "kind", "of", "note", "blocked"}


class SheetError(ValueError):
    """A sheet the scorer refuses to score, with every reason at once."""


# ── validation ──────────────────────────────────────────────────────────────

def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _nums(v, n) -> bool:
    return isinstance(v, list) and len(v) == n and all(_is_num(x) for x in v)


def _range(v, *, open_ends=False) -> bool:
    if not isinstance(v, list) or len(v) != 2:
        return False
    lo, hi = v
    ok_lo = _is_num(lo) or (open_ends and lo is None)
    ok_hi = _is_num(hi) or (open_ends and hi is None)
    return ok_lo and ok_hi and (lo is None or hi is None or lo <= hi)


def _check_value(kind: str | tuple, value, sheet: dict) -> str:
    """Why *value* is not a *kind*, or ""."""
    bodies = set((sheet.get("bodies") or {})) | {"all"}
    refs = set(sheet.get("refs") or {})
    if isinstance(kind, tuple):
        return "" if value in kind else f"must be one of {list(kind)}"
    if kind == "num":
        return "" if _is_num(value) else "must be a number"
    if kind == "int":
        return ("" if isinstance(value, int) and not isinstance(value, bool)
                and value >= 0 else "must be a whole number")
    if kind == "fraction":
        return ("" if _is_num(value) and 0 < value <= 1
                else "must be a fraction above 0 and at most 1")
    if kind == "bool":
        return "" if isinstance(value, bool) else "must be true or false"
    if kind == "pos":
        return "" if _is_num(value) and value > 0 else "must be a number above 0"
    if kind == "fraction":
        return ("" if _is_num(value) and 0 < value <= 1
                else "must be a fraction above 0, at most 1")
    if kind == "nums3":
        return "" if _nums(value, 3) else "must be three numbers"
    if kind == "nums2":
        return "" if _nums(value, 2) else "must be two numbers"
    if kind == "tol3":
        return ("" if _is_num(value) or _nums(value, 3)
                else "must be a number or three numbers")
    if kind == "range":
        return "" if _range(value) else "must be [low, high] with low <= high"
    if kind == "fraction_range":
        return ("" if _range(value) and 0 <= value[0] and value[1] <= 1
                else "must be [low, high] fractions of the height")
    if kind == "ranges":
        return ("" if isinstance(value, list) and value
                and all(_range(r) for r in value)
                else "must be a list of [low, high] ranges")
    if kind == "axis":
        return "" if value in AXIS_NAMES else f"must be one of {AXIS_NAMES}"
    if kind == "axes":
        return ("" if isinstance(value, list) and value
                and all(a in AXIS_NAMES for a in value)
                else f"must be a list of {AXIS_NAMES}")
    if kind == "axis_pair":
        return ("" if isinstance(value, list) and len(value) == 2
                and all(a in AXIS_NAMES for a in value)
                and value[0] != value[1] else "must be two different axes")
    if kind == "face":
        return "" if value in FACES else f"must be one of {FACES}"
    if kind == "face_or_either":
        return ("" if value in FACE_OR_EITHER
                else f"must be one of {FACE_OR_EITHER}")
    if kind == "faces":
        return ("" if isinstance(value, list) and value
                and all(f in FACE_OR_EITHER for f in value)
                else f"must be a list of {FACE_OR_EITHER}")
    if kind == "body":
        return ("" if value in bodies
                else f"names no body: the sheet has {sorted(bodies)}")
    if kind == "bodies":
        return ("" if isinstance(value, list) and value
                and all(b in bodies for b in value)
                else f"must be a list of bodies from {sorted(bodies)}")
    if kind == "ref":
        return ("" if value in refs
                else f"names no reference: the sheet has {sorted(refs)}")
    if kind == "points2":
        return ("" if isinstance(value, list) and value
                and all(_nums(p, 2) for p in value)
                else "must be a list of [x, y] points")
    if kind == "nums":
        return ("" if isinstance(value, list) and value
                and all(_is_num(x) for x in value)
                else "must be a list of numbers")
    if kind == "rect":
        return ("" if _nums(value, 4) and value[0] < value[2]
                and value[1] < value[3] else "must be [x0, y0, x1, y1]")
    if kind == "box":
        return ("" if _nums(value, 6) and value[0] < value[3]
                and value[1] < value[4] and value[2] < value[5]
                else "must be [x0, y0, z0, x1, y1, z1]")
    if kind == "boxes":
        return ("" if isinstance(value, list)
                and all(_check_value("box", b, sheet) == "" for b in value)
                else "must be a list of [x0, y0, z0, x1, y1, z1] boxes")
    if kind == "end":
        return ("" if value == "outer" or value in FACES
                else f"must be 'outer' or one of {FACES}")
    if kind == "gaps":
        return ("" if isinstance(value, dict) and value
                and all(k in FACES and _range(r, open_ends=True)
                        for k, r in value.items())
                else "must map faces like '+X' to [low, high] gaps "
                     "(null for no bound)")
    if kind == "retains":
        ok = (isinstance(value, dict) and value.get("side") in FACES
              and _is_num(value.get("inset_mm"))
              and _is_num(value.get("min_fraction")))
        return "" if ok else "must be {side, inset_mm, min_fraction}"
    if kind == "jindex":
        return ("" if isinstance(value, int) and not isinstance(value, bool)
                and value >= 1 else "must be a joint number from 1")
    if kind == "jindexes":
        return ("" if isinstance(value, list) and len(value) >= 2
                and all(isinstance(n, int) and not isinstance(n, bool) and n >= 1
                        for n in value) else "must be two or more joint numbers")
    if kind == "sweeps":
        ok = isinstance(value, list) and bool(value)
        for sw in value if ok else []:
            ways = {"both_ways_deg", "either_way_deg"} & set(sw or {})
            ok = (ok and isinstance(sw, dict) and set(sw) <= {"joint", *ways}
                  and len(ways) == 1
                  and _check_value("jindex", sw.get("joint"), sheet) == ""
                  and all(_is_num(sw[w]) and sw[w] > 0 for w in ways))
        return "" if ok else ("must be a list of {joint, both_ways_deg} or "
                              "{joint, either_way_deg}, the angle above 0")
    if kind == "turns":
        ok = isinstance(value, list) and bool(value)
        for t in value if ok else []:
            ok = (ok and isinstance(t, dict) and set(t) == {"joint", "deg"}
                  and _check_value("jindex", t["joint"], sheet) == ""
                  and _is_num(t["deg"]) and t["deg"] > 0)
        return "" if ok else "must be a list of {joint, deg}, deg above 0"
    if kind == "ports":
        if not isinstance(value, list) or not value:
            return "must be a list of ports"
        for port in value:
            if not (isinstance(port, dict) and isinstance(port.get("name"), str)
                    and port.get("side") in FACES
                    and _nums(port.get("at_mm"), 3)):
                return "each port needs a name, a side and at_mm [x, y, z]"
            if "admits_mm" in port and not _nums(port["admits_mm"], 2):
                return f"port {port.get('name')!r}: admits_mm must be [w, h]"
        return ""
    raise ValueError(f"unknown field type {kind!r}")


def _check_selector(name: str, sel) -> str:
    if sel == "all":
        return ""
    if not isinstance(sel, dict) or sel.get("by") not in SELECTOR_BY:
        return (f"body {name!r} must be 'all' or "
                f"{{'by': one of {SELECTOR_BY}, 'rank': n}}")
    rank = sel.get("rank", 1)
    if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
        return f"body {name!r}: rank must be a whole number from 1"
    return ""


def _check_ref(name: str, ref, bodies: set) -> list[str]:
    problems = []
    if not isinstance(ref, dict):
        return [f"reference {name!r} must be an object"]
    if not (_nums(ref.get("box_mm"), 3) and all(x > 0 for x in ref["box_mm"])):
        problems.append(f"reference {name!r}: box_mm must be three sizes")
    if ref.get("in", "all") not in bodies:
        problems.append(f"reference {name!r}: 'in' names no body")
    if "corner_radius_mm" in ref and not _is_num(ref["corner_radius_mm"]):
        problems.append(f"reference {name!r}: corner_radius_mm must be a number")
    reg = ref.get("register")
    if reg is not None:
        if not (isinstance(reg, dict)
                and isinstance(reg.get("holes_at_mm"), list)
                and len(reg["holes_at_mm"]) >= 2
                and all(_nums(p, 2) for p in reg["holes_at_mm"])
                and _range(reg.get("diameter_mm"))):
            problems.append(
                f"reference {name!r}: register needs holes_at_mm (two or "
                f"more [x, y]) and diameter_mm [low, high]")
    if "flip" in ref and not isinstance(ref["flip"], bool):
        problems.append(f"reference {name!r}: flip must be true or false")
    return problems


def _check_frame(frame) -> str:
    if frame in (None, "as_built"):
        return ""
    if (isinstance(frame, list) and sorted(frame) == sorted(FRAME_WORDS)):
        return ""
    return ("frame must be 'as_built' or an order of "
            "['longest', 'middle', 'shortest'] for X, Y and Z")


FIGURE_FIELDS = {"name", "item", "measure", "key", "reduce", "better", "says"}
#: A figure that carries its own measurement is scored as a hidden item with
#: this id, never counted; only its number is read.
FIGURE_PREFIX = "figure:"
#: Limits a hidden figure item is given where its kind requires one, so it
#: judges nothing (the result is never counted).
_FIGURE_OPEN = {"size/volume": {"max_mm3": 1e12}}


def figure_items(sheet: dict) -> list[dict]:
    """The hidden items of the figures that measure for themselves."""
    out = []
    for f in sheet.get("figures") or []:
        m = f.get("measure") if isinstance(f, dict) else None
        if isinstance(m, dict):
            kind = f"{m.get('kind')}/{m.get('of')}"
            out.append({**_FIGURE_OPEN.get(kind, {}), **m, "id": FIGURE_PREFIX + str(f.get("name")),
                        "says": str(f.get("says") or "a figure")})
    return out


def _check_figures(figs, items) -> list[str]:
    """A sheet's optional `figures`: [{name, item | measure, key, better, says,
    reduce?}]. `item` reads an item of the sheet; `measure` is an item's own
    fields (kind, of, ...), scored hidden and never counted."""
    if figs is None:
        return []
    if not isinstance(figs, list):
        return ["figures must be a list"]
    ids = {i.get("id") for i in items if isinstance(i, dict)}
    problems, names = [], set()
    for n, f in enumerate(figs, 1):
        where = f"figure {n}"
        if not isinstance(f, dict):
            problems.append(f"{where} must be an object")
            continue
        if extra := set(f) - FIGURE_FIELDS:
            problems.append(f"{where} has unknown fields {sorted(extra)}")
        name = f.get("name")
        if not isinstance(name, str) or not name or name in names:
            problems.append(f"{where} needs a name of its own")
        names.add(name)
        if ("item" in f) == ("measure" in f):
            problems.append(f"{where} names an item or a measure, one of the two")
        elif "item" in f and f["item"] not in ids:
            problems.append(f"{where} reads item {f.get('item')!r}, which the sheet lacks")
        elif "measure" in f and not isinstance(f["measure"], dict):
            problems.append(f"{where} measure is an item's fields: kind, of, ...")
        if not isinstance(f.get("key"), str) or not f["key"]:
            problems.append(f"{where} needs a key (a dotted path into the item's measured)")
        if f.get("reduce", "min") not in ("min", "max"):
            problems.append(f"{where} reduce must be min or max")
        if f.get("better") not in ("lower", "higher"):
            problems.append(f"{where} better must be lower or higher")
        if not isinstance(f.get("says"), str) or not f["says"]:
            problems.append(f"{where} says what it is")
    return problems


def validate(sheet, *, strict: bool = True) -> list[str]:
    """Every reason *sheet* cannot be scored, or [] for a good one.

    *strict* applies the 4–8 item rule from `FRONTIER.md` §4.4. The tests
    score single items with it off; a benchmark sheet never does.
    """
    if not isinstance(sheet, dict):
        return ["a sheet is a JSON object"]
    problems = []
    if sheet.get("schema") != SCHEMA:
        problems.append(f"schema must be {SCHEMA}")
    if not isinstance(sheet.get("brief"), str) or not sheet["brief"].strip():
        problems.append("brief must name the brief")
    if sheet.get("kind", "new") not in ("new", "edit", "standing"):
        problems.append("kind must be 'new', 'edit' or 'standing' (a check scored "
                        "beside any brief's own sheet, `held.json`)")
    if sheet.get("kind") == "edit" and not isinstance(
            sheet.get("base_sheet"), str):
        problems.append("an edit sheet names its base_sheet")
    if why := _check_frame(sheet.get("frame")):
        problems.append(why)
    bodies = sheet.get("bodies") or {}
    if not isinstance(bodies, dict):
        problems.append("bodies must map names to selectors")
        bodies = {}
    if "all" in bodies:
        problems.append("'all' is built in and cannot be redefined")
    for name, sel in bodies.items():
        if why := _check_selector(name, sel):
            problems.append(why)
    body_names = set(bodies) | {"all"}
    refs = sheet.get("refs") or {}
    if not isinstance(refs, dict):
        problems.append("refs must map names to references")
        refs = {}
    for name, ref in refs.items():
        problems += _check_ref(name, ref, body_names)

    items = sheet.get("items")
    if not isinstance(items, list):
        return problems + ["items must be a list"]
    problems += _check_figures(sheet.get("figures"), items)
    hidden = figure_items(sheet)
    if hidden:
        problems += ["figures: " + why for why in validate(
            {"schema": SCHEMA, "brief": sheet.get("brief") or "figures", "items": hidden},
            strict=False)]
    limit = sheet.get("max_items", MAX_ITEMS)
    if not (isinstance(limit, int) and not isinstance(limit, bool)
            and MAX_ITEMS <= limit <= CEILING_ITEMS):
        problems.append(f"max_items must be a whole number from {MAX_ITEMS} "
                        f"to {CEILING_ITEMS}")
        limit = MAX_ITEMS
    if sheet.get("kind") == "standing":
        if not 1 <= len(items) <= MIN_ITEMS:
            problems.append(f"a standing sheet has 1-{MIN_ITEMS} items")
    elif strict and not MIN_ITEMS <= len(items) <= limit:
        problems.append(f"a sheet has {MIN_ITEMS}-{limit} items, "
                        f"this one has {len(items)}")
    seen = set()
    for n, item in enumerate(items, 1):
        where = f"item {n}"
        if not isinstance(item, dict):
            problems.append(f"{where} must be an object")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            problems.append(f"{where} needs an id")
        elif item_id in seen:
            problems.append(f"{where}: id {item_id!r} is used twice")
        else:
            seen.add(item_id)
            where = f"item {item_id!r}"
        if not isinstance(item.get("says"), str) or not item["says"].strip():
            problems.append(f"{where} needs 'says', the line a person reads")
        kind = item.get("kind")
        if kind not in KINDS:
            problems.append(f"{where}: kind must be one of {list(KINDS)}")
            continue
        if kind == "visual":
            if "blocked" in item:
                problems.append(f"{where}: a visual item is not scored here, "
                                f"so it cannot be blocked")
            continue
        if kind == "edit" and sheet.get("kind") != "edit":
            problems.append(f"{where}: an edit item belongs on an edit sheet")
        key = f"{kind}/{item.get('of')}"
        if key not in SPEC:
            ofs = sorted(k.split("/")[1] for k in SPEC if k.startswith(kind + "/"))
            problems.append(f"{where}: a {kind} item's 'of' is one of {ofs}")
            continue
        required, optional = SPEC[key]
        blocked = "blocked" in item
        if blocked and not (isinstance(item["blocked"], str)
                            and item["blocked"].strip()):
            problems.append(f"{where}: blocked must say why, in words")
        for field, ftype in required.items():
            if field not in item:
                # A blocked item is missing its blank value on purpose.
                if not blocked:
                    problems.append(f"{where} ({key}) needs {field!r}")
            elif why := _check_value(ftype, item[field], sheet):
                problems.append(f"{where}: {field} {why}")
        for field, ftype in optional.items():
            if field in item and (why := _check_value(ftype, item[field], sheet)):
                problems.append(f"{where}: {field} {why}")
        unknown = set(item) - COMMON - set(required) - set(optional)
        if unknown:
            problems.append(f"{where} ({key}) has unknown fields "
                            f"{sorted(unknown)}")
        if key == "size/hole" and "at_mm" in item and "ref" not in item:
            problems.append(f"{where}: at_mm is read in a reference's frame, "
                            f"so it needs 'ref'")
        if key.startswith("count/") and key != "count/ribs" and not blocked \
                and not ({"equals", "min", "max"} & set(item)):
            problems.append(f"{where} ({key}) needs equals, min or max")
    return problems


def load_sheet(path) -> dict:
    """The sheet at *path*, validated. Raises SheetError with every reason."""
    path = Path(path)
    try:
        sheet = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SheetError(f"{path}: {exc}") from exc
    problems = validate(sheet)
    if problems:
        raise SheetError(f"{path}:\n  " + "\n  ".join(problems))
    return sheet


def _base_sheet(sheet: dict, sheets_dir: Path) -> dict:
    """An edit sheet's starting-part sheet, looked up beside it."""
    name = sheet["base_sheet"]
    for candidate in (sheets_dir / f"{name}.json",
                      sheets_dir / "examples" / f"{name}.json"):
        if candidate.exists():
            return load_sheet(candidate)
    raise SheetError(f"base sheet {name!r} not found in {sheets_dir}")


# ── running the measurement ─────────────────────────────────────────────────

def _freecad() -> Path:
    import kernel_client  # the binary's location, nothing more
    exe = kernel_client.find_kernel()
    if exe is None:
        raise RuntimeError("no FreeCAD to measure with: "
                           + kernel_client.install_hint())
    return Path(exe)


def measure(jobs: list[dict], *, timeout: float = 900.0) -> list[dict]:
    """Run *jobs* (each {sheet, step, before}) in one `freecadcmd`.

    Returns one list of item results per job, in order. The process gets its
    own settings folder, so it neither reads nor writes a FreeCAD the user
    has, and its output comes back through a file: `freecadcmd` prints its
    banner to stdout.
    """
    exe = _freecad()
    with tempfile.TemporaryDirectory(prefix="athena-score-") as tmp:
        tmp = Path(tmp)
        job_path, out_path = tmp / "job.json", tmp / "out.json"
        job_path.write_text(json.dumps({"jobs": jobs, "out": str(out_path)}),
                            encoding="utf-8")
        env = dict(os.environ)
        env["ATHENA_MEASURE_JOB"] = str(job_path)
        env["FREECAD_USER_HOME"] = str(tmp / "home")
        proc = subprocess.run([str(exe), str(MEASURE)], env=env,
                              capture_output=True, timeout=timeout,
                              # never the caller's: over MCP that is the protocol
                              stdin=subprocess.DEVNULL, cwd=str(tmp))
        if not out_path.exists():
            tail = (proc.stderr or b"").decode("utf-8", "replace")[-2000:]
            raise RuntimeError(f"the measuring process wrote nothing "
                               f"(exit {proc.returncode}):\n{tail}")
        data = json.loads(out_path.read_text(encoding="utf-8"))
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data["results"]


def _walk(value, parts: list[str]) -> list:
    """Every number at the dotted path *parts* under *value*; a part ending in
    `[]` goes into each element of a list."""
    if not parts:
        return [value] if isinstance(value, (int, float)) and not isinstance(value, bool) else []
    head, rest = parts[0], parts[1:]
    many = head.endswith("[]")
    key = head[:-2] if many else head
    if not isinstance(value, dict) or key not in value:
        return []
    inner = value[key]
    if many:
        if not isinstance(inner, list):
            return []
        return [v for e in inner for v in _walk(e, rest)]
    return _walk(inner, rest)


def figures(sheet: dict, results: list[dict]) -> dict:
    """The sheet's FIGURES: numbers read off what its items measured (a
    machine's mass, its smallest torque margin, how far inside its footprint
    its centre of mass is), to compare designs by, never judged pass or fail.
    None where the item measured nothing (`could_not_measure`)."""
    by_id = {r["id"]: r for r in results}
    out = {}
    for f in sheet.get("figures") or []:
        source = f["item"] if "item" in f else FIGURE_PREFIX + f["name"]
        got = _walk((by_id.get(source) or {}).get("measured") or {}, f["key"].split("."))
        if not got:
            out[f["name"]] = None
        elif len(got) == 1 and "reduce" not in f:
            out[f["name"]] = got[0]
        else:
            out[f["name"]] = (min if f.get("reduce", "min") == "min" else max)(got)
    return out


def _summarise(sheet: dict, results: list[dict], hidden: list[dict] = ()) -> dict:
    counted = [r for r in results if r["result"] != "for_a_person"]
    passed = sum(r["result"] == "pass" for r in counted)
    unmeasured = sum(r["result"] == "could_not_measure" for r in counted)
    out = {"brief": sheet["brief"], "items": results,
           "passed": passed, "measured_items": len(counted),
           "could_not_measure": unmeasured,
           "pass": bool(counted) and passed == len(counted)}
    if sheet.get("figures"):
        out["figures"] = figures(sheet, list(results) + list(hidden))
    return out


def _visual(item: dict) -> dict:
    return {"id": item["id"], "kind": "visual", "of": None,
            "says": item["says"], "result": "for_a_person", "measured": {},
            "why": "scored by a person blind to condition, not here"}


def _blocked(item: dict) -> dict:
    return {"id": item["id"], "kind": item["kind"], "of": item.get("of"),
            "says": item["says"], "result": "could_not_measure",
            "measured": {},
            "why": "blocked, not measured: " + item["blocked"]}


def _in_order(part: dict, measured: list[dict], prefix: str = "") -> list[dict]:
    """One result per item of *part*, in the sheet's order."""
    by_id = {r["id"]: r for r in measured}
    out = []
    for i in part["items"]:
        if i.get("kind") == "visual":
            r = _visual(i)
        elif "blocked" in i:
            r = _blocked(i)
        else:
            r = by_id[i["id"]]
        out.append(dict(r, id=prefix + r["id"]) if prefix else r)
    return out


def read_machine_file(source, what: str) -> dict | None:
    """A run folder's `joints.json` or `state.json` as a dict.

    *source* is a dict (passed through), a path, or None. A file that is not
    there or not JSON is refused in words: the caller said it exists.
    """
    if source is None or isinstance(source, dict):
        return source
    try:
        data = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SheetError(f"{what} {source}: {exc}") from exc
    if not isinstance(data, dict):
        raise SheetError(f"{what} {source}: a JSON object was expected")
    return data


def score_many(pairs: list[tuple], *,
               sheets_dir: Path | None = None) -> list[dict]:
    """Score several (sheet, step, before[, machine]) in one measuring process.

    *machine* is optional: `{"joints": ..., "state": ...}`, each a dict or a
    path (see `score`). Without it, an item that reads joints is
    `could_not_measure`.

    An edit sheet is scored twice over: its own items against the result, and
    every item of its starting part's sheet again (`FRONTIER.md` §4.7: an edit
    that breaks what it was not asked to touch fails), ids prefixed `base:`.
    """
    sheets_dir = Path(sheets_dir or SHEETS)
    jobs, layout = [], []
    for pair in pairs:
        sheet, step, before = pair[:3]
        machine = pair[3] if len(pair) > 3 and pair[3] else {}
        joints = read_machine_file(machine.get("joints"), "joints")
        state = read_machine_file(machine.get("state"), "state")
        problems = validate(sheet, strict=False)
        if problems:
            raise SheetError("\n  ".join(problems))
        if sheet.get("kind") == "edit" and not before:
            raise SheetError("an edit sheet is scored with --before, the "
                             "starting part's STEP")
        parts = [sheet]
        if sheet.get("kind") == "edit":
            parts.append(_base_sheet(sheet, sheets_dir))
        layout.append((sheet, len(parts)))
        for part in parts:
            measured = dict(part)
            measured["items"] = [i for i in part["items"]
                                 if i.get("kind") != "visual"
                                 and "blocked" not in i]
            if part is sheet:
                measured["items"] += figure_items(part)
            jobs.append({"sheet": measured, "step": str(step),
                         "before": str(before) if before else None,
                         "joints": joints, "state": state})
    raw = measure(jobs) if jobs else []
    out, cursor = [], 0
    for sheet, n in layout:
        chunks = raw[cursor:cursor + n]
        cursor += n
        results = _in_order(sheet, chunks[0])
        if n > 1:
            results += [r for r in _in_order(
                _base_sheet(sheet, sheets_dir), chunks[1], "base:")
                if r["result"] != "for_a_person"]
        hidden = [r for r in chunks[0] if str(r.get("id", "")).startswith(FIGURE_PREFIX)]
        out.append(_summarise(sheet, results, hidden))
    return out


def score(sheet, step, *, before=None, sheets_dir=None, joints=None,
          state=None) -> dict:
    """Score the part in *step* against *sheet* (a dict or a path).

    *joints* and *state* are a machine's `joints.json` and `state.json` (a dict
    or a path each), written by `run_output.py` beside `part.step`. The joints
    name the bodies that move; the state is what finds those bodies among the
    STEP's solids. Without them every item that reads a joint is
    `could_not_measure`, and the rest is scored as before.
    """
    if not isinstance(sheet, dict):
        sheet = load_sheet(sheet)
    return score_many([(sheet, step, before, {"joints": joints, "state": state})],
                      sheets_dir=sheets_dir)[0]


def _machine_files(run_dir: Path) -> dict:
    return {k: (run_dir / f"{k}.json" if (run_dir / f"{k}.json").is_file() else None)
            for k in ("joints", "state")}


def score_run(sheet, run_dir, *, sheets_dir=None) -> dict:
    """Score a run folder: its `part.step`, with its `joints.json` and
    `state.json` when they are there."""
    run_dir = Path(run_dir)
    step = run_dir / "part.step"
    if not step.is_file():
        raise SheetError(f"{run_dir} has no part.step")
    return score(sheet, step, sheets_dir=sheets_dir, **_machine_files(run_dir))


def format_result(result: dict) -> str:
    """A scored sheet as plain lines for a person."""
    mark = {"pass": "PASS", "fail": "FAIL", "could_not_measure": "N/M ",
            "for_a_person": "EYE "}
    lines = [f"{result['brief']}: {result['passed']}/"
             f"{result['measured_items']} measured items pass"
             + (f", {result['could_not_measure']} could not be measured"
                if result["could_not_measure"] else "")
             + ("  -> PASS" if result["pass"] else "  -> not a pass")]
    for r in result["items"]:
        lines.append(f"  {mark[r['result']]}  {r['id']}: {r['says']}")
        if r.get("why"):
            lines.append(f"        {r['why']}")
    if result.get("figures"):
        lines.append("  figures (compared, not judged):")
        for name, value in result["figures"].items():
            lines.append(f"        {name}: {'not measured' if value is None else value}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmark.scorer",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("sheet")
    parser.add_argument("step", nargs="?",
                        help="the part's STEP (or give --run)")
    parser.add_argument("--before", help="the starting part, for an edit sheet")
    parser.add_argument("--run", help="a run folder: part.step, and its "
                        "joints.json and state.json when present")
    parser.add_argument("--joints", help="joints.json, for a machine's joints")
    parser.add_argument("--state", help="state.json, which finds the bodies "
                        "joints.json names among the STEP's solids")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.step) == bool(args.run):
        parser.error("give the STEP, or --run DIR, and not both")
    try:
        files = _machine_files(Path(args.run)) if args.run else {}
        step = Path(args.run) / "part.step" if args.run else args.step
        if not Path(step).is_file():
            raise SheetError(f"{step}: no such file")
        result = score(args.sheet, step, before=args.before,
                       sheets_dir=Path(args.sheet).resolve().parent,
                       joints=args.joints or files.get("joints"),
                       state=args.state or files.get("state"))
    except SheetError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else format_result(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
