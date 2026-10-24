"""The action catalog — does every template actually work, and can a slot lie?

The builder's whole reliability argument is that it stops writing Fusion API
Python and fills slots instead. That only holds if two things are true, and
this module exists to hold them:

  * **every template renders to code that survives the preflight.** A template
    is copied into every build that uses it, so a mistake in one is a mistake
    in all of them — the same reasoning `test_cheatsheet` applies to the
    snippets the builders used to copy by hand, except a template is executed
    verbatim rather than imitated, so the standard is higher.
  * **no slot value can become code.** The engine exists to take free-form
    Python away from the agent; a name spliced into a template unescaped would
    hand it straight back.

The gate half is judged the way `test_design_checks` judges everything: a plan
naming a real action must come back SILENT, because a check that blocks correct
plans is worse than no check.
"""

from _harness import ROOT, check, report, section

import ast
import math
import re
import types as _types
import types

import design_checks
import fusion_actions
import llm

# One valid argument set per action. Kept complete on purpose: the loop below
# renders EVERY action, so a new action with no sample here fails loudly rather
# than being skipped — the vacuity failure this suite has hit before.
SAMPLE = {
    "user_parameters": {"names": "body_dia, wall", "values_mm": "85, 3.5"},
    "revolve_profile": {"body_name": "MugBody", "rim_dia_mm": 85,
                        "foot_dia_mm": 72, "height_mm": 95},
    # A real swell, and rim != foot: with bulge 0 the action refuses outright,
    # and with rim == foot a template that dropped one diameter would render
    # identically to one that reads both.
    "revolve_curved_profile": {"body_name": "Vase", "rim_dia_mm": 70,
                               "foot_dia_mm": 62, "height_mm": 200,
                               "bulge_mm": 14, "profile_kind": "arc"},
    "extrude_rectangle": {"body_name": "Plate", "length_mm": 100,
                          "width_mm": 100, "height_mm": 10},
    "shell_body": {"body_name": "MugBody", "wall_mm": 3.5, "open_face": "top"},
    # A CORRECT TWO-FINGER MUG HANDLE, which the action refused until now: the
    # opening is 30 deep x 61 tall, over both HUMAN_FACTORS floors (>= 25 and
    # >= 45). `wall_mm` is what the mug is actually shelled to, and the slot is
    # the OPENING rather than the bulge — the previous fixture stated a bulge
    # and its own comment then got the conversion wrong (it called 36 - 11 a
    # 25 mm opening; the path is a centreline, so it is 36 - 5.5 = 30.5).
    "sweep_handle": {"body_name": "MugBody", "attach_dia_mm": 85,
                     "wall_mm": 3.5, "top_z_mm": 84, "bottom_z_mm": 12,
                     "clear_depth_mm": 30, "section_dia_mm": 11},
    "fillet_edges": {"body_name": "MugBody", "radius_mm": 2},
    "chamfer_edges": {"body_name": "Plate", "distance_mm": 1},
    # A negative X on purpose: a coordinate is the one length that may be
    # signed, and the sample is what the render loop above actually exercises.
    "hole": {"body_name": "Plate", "center_x_mm": -15, "center_y_mm": 0,
             "dia_mm": 4.5},
    # Deliberately OFF-CENTRE and asymmetric. With (0, 0) here, a template that
    # ignored its coordinate slots and hardcoded the origin renders identically
    # to one that reads them — the mutation "pocket ignores its centre slots"
    # was MISSED for exactly that reason. A fixture that cannot distinguish the
    # bug from the fix is the vacuity this suite keeps finding.
    "cut_pocket": {"body_name": "Plate", "center_x_mm": -10, "center_y_mm": 7.5,
                   "length_mm": 40, "width_mm": 30, "depth_mm": 5},
    # A ring at a NON-ZERO height, for cut_pocket's reason one axis over: with
    # center_z_mm = 0 a template that ignored the slot and turned the ring at
    # the origin would render identically to one that reads it.
    "groove": {"body_name": "MugBody", "center_z_mm": 60, "width_mm": 6,
               "depth_mm": 2, "operation": "cut"},
    # The grip band `SIGNATURE_MOVES` describes, at its own numbers: 10 flutes
    # about 1.5 deep round the middle of a Ø85 mug. Ø6 cutters at that radius
    # sit ~27 mm apart, so they are nowhere near merging.
    "flute_band": {"body_name": "MugBody", "count": 10, "flute_dia_mm": 6,
                   "depth_mm": 1.5, "from_z_mm": 30, "to_z_mm": 70,
                   "surface_dia_mm": 85},
    # A vessel's own cavity, re-cut: Ø85 body with a 3.5 wall leaves Ø78
    # inside, one wall of floor under it, and a top set ABOVE the rim so the
    # cut certainly breaks the surface.
    "clear_void": {"body_name": "MugBody", "inner_dia_mm": 78,
                   "from_z_mm": 3.5, "to_z_mm": 96},
    "counterbore": {"body_name": "Plate", "center_x_mm": -15, "center_y_mm": 8,
                    "clearance_dia_mm": 4.5, "head_dia_mm": 8,
                    "head_depth_mm": 4},
    "combine": {"target_body": "MugBody", "tool_body": "Handle",
                "operation": "join"},
    "rod": {"body_name": "HingePin", "axis": "x", "start_x_mm": -21,
            "start_y_mm": 10, "start_z_mm": 10, "length_mm": 42,
            "dia_mm": 3, "operation": "new"},
    # Off the default on every optional slot it can be, and along X rather
    # than Y, so a template that ignored a slot renders differently.
    # The MESHING form, off the default on every slot it can be: a second
    # gear placed and phased from its partner, above the origin, bored.
    "assemble_gears": {"frame_body": "Plate", "gears": "Gear1,Gear2",
                       "fixed_bodies": "Pin"},
    "stack_gear": {"onto": "Gear2", "teeth": 12, "thickness_mm": 5,
                   "base_z_mm": 12, "axle_into": "Plate"},
    "spur_gear": {"body_name": "Gear2", "module_mm": 1.5, "teeth": 24,
                  "thickness_mm": 6, "bore_dia_mm": 5.7, "base_z_mm": 5,
                  "mesh_with": "Gear1", "mesh_angle_deg": 30},
    # Turned and off the default on every slot a sample can reach, so a
    # template that ignored the angles or the prefix renders differently.
    "gear_train": {"teeth": "20,30,15", "module_mm": 1.5, "thickness_mm": 5,
                   "angles_deg": "0,60", "name_prefix": "Cog",
                   "center_x_mm": 10},
    # Between two gears the values are DERIVED, so the sample leaves them out.
    "motion_link": {"link_name": "Mesh12", "joint_one": "J1",
                    "joint_two": "J2"},
    # Off the default on every slot a sample can reach, screws so every
    # piece renders, and an off-centre box so the bosses follow the centre.
    "enclosure": {"length_mm": 93.5, "width_mm": 65, "height_mm": 30,
                  "closure": "screws", "wall_mm": 2.4, "lid_mm": 2.5,
                  "corner_r_mm": 5, "center_x_mm": 10, "center_y_mm": -4,
                  "screw": "M2.5", "base_body": "Case", "lid_body": "Cover"},
    # Off the default on every slot: a sharp-cornered article would leave
    # the cavity square, so give it a radius the concentric arithmetic uses.
    "fitted_case": {"article_length_mm": 170, "article_width_mm": 48,
                    "article_thickness_mm": 21, "article_corner_r_mm": 6,
                    "wall_mm": 2.4, "clearance_mm": 0.3, "lip_mm": 2,
                    "edge_r_mm": 1.5, "center_x_mm": 5, "center_y_mm": -3,
                    "body_name": "Sleeve"},
    "hinge": {"base_body": "Box", "lid_body": "Lid", "edge": "max_x",
              "pin_dia_mm": 4, "knuckles": 3, "span_mm": 40,
              "clearance_mm": 0.3, "gap_mm": 0.5, "wall_mm": 2.4,
              "pin_name": "Axle"},
    "pattern_rectangular": {"body_name": "Boss", "count_x": 3,
                            "spacing_x_mm": 20, "count_y": 2,
                            "spacing_y_mm": 15},
    "loft": {"body_name": "Neck", "bottom_dia_mm": 60, "top_dia_mm": 30,
             "height_mm": 40},
    # A hexagon stated ACROSS FLATS, which is how hex stock and nuts are
    # specified and 15% smaller than the same figure read as a circumdiameter.
    # `sides` is even so "flats" is legal, and `rotate_deg` is NON-ZERO for
    # cut_pocket's reason: at 0 a template that ignored the slot would render
    # identically to one that reads it.
    "extrude_polygon": {"body_name": "Knob", "sides": 6, "across_mm": 40,
                        "height_mm": 12, "measured_across": "flats",
                        "rotate_deg": 15},
    # Off-centre AND turned, so a template hardcoding the origin or the X axis
    # renders differently from one that reads its slots. Length is comfortably
    # over width, which the action requires.
    "slot_cut": {"body_name": "Plate", "center_x_mm": -12, "center_y_mm": 6,
                 "length_mm": 30, "width_mm": 8, "through": "yes",
                 "rotate_deg": 30},
    # Two bodies in one part — a part may be several — and a THREE-WAY
    # asymmetric offset, so a template that swapped two axes or dropped one
    # cannot render the same as a correct one.
    "make_component": {"component_name": "Lid", "body_names": "LidPlate, Boss",
                       "offset_x_mm": 12, "offset_y_mm": -7, "offset_z_mm": 20,
                       "grounded": "no"},
    # A hinge, about X rather than the default Z and at a point that is not
    # the origin on any axis.
    "joint": {"joint_name": "LidHinge", "component_one": "Box",
              "component_two": "Lid", "motion": "revolute",
              "origin_x_mm": -30, "origin_y_mm": 12, "origin_z_mm": 40,
              "axis": "x"},
    # A SLIDER limit, deliberately not a revolute one — `joint` above already
    # exercises degrees, so this exercises the mm branch (a different Fusion
    # object, `slideLimits`, and a different unit conversion, `mm()` rather
    # than `math.radians()`). Asymmetric bounds so a template that swapped
    # min and max, or hardcoded one of them, renders differently.
    "joint_limit": {"joint_name": "DrawerSlide", "min_travel_mm": -12,
                    "max_travel_mm": 35},
    # The way back out of a part. One slot, and the action is the inverse of
    # make_component above.
    "unfile_component": {"component_name": "LidUnit"},
    # A locating pin with a NON-DEFAULT clearance, so a template that ignored
    # the slot and hardcoded 0.2 renders differently.
    "pin_socket": {"pin_body": "Base", "socket_body": "Cap",
                   "center_x_mm": 18, "center_y_mm": -9, "base_z_mm": 10,
                   "pin_dia_mm": 5, "pin_length_mm": 8, "clearance_mm": 0.25},
    # A tab with a rounded nose: five corners, one of them ARCED. A bulge on
    # exactly one edge is what distinguishes a template that reads the third
    # number from one that drops it, and the nose is what no other body-maker
    # in the catalog can express at all.
    "extrude_outline": {"body_name": "Tab",
                        "outline_mm": "0,0; 40,0; 40,30; 20,45,-10; 0,30",
                        "height_mm": 6},
    # A stepped silhouette — foot, body, shoulder, neck — which is exactly what
    # revolve_profile (one frustum) and revolve_curved_profile (one curve)
    # cannot do. Non-zero foot radius, and a horizontal step at the shoulder.
    "revolve_outline": {"body_name": "Bottle",
                        "stations_mm": "30,0; 30,120; 14,150; 14,180"},
    # Genuinely oval and genuinely TURNED: with major == minor a template that
    # built a circle renders the same volume, and with rotate 0 one that
    # ignored the slot renders the same points.
    "extrude_ellipse": {"body_name": "Grip", "center_x_mm": 5,
                        "center_y_mm": -8, "major_dia_mm": 40,
                        "minor_dia_mm": 24, "height_mm": 15,
                        "rotate_deg": 30},
    # A cut-out in the SIDE, which is the whole reason this action exists — a
    # `top` sample would be indistinguishable from cut_pocket and would leave
    # the face-picking and the world-to-sketch conversion unexercised.
    "face_pocket": {"body_name": "Case", "face": "front",
                    "center_x_mm": 10, "center_y_mm": -25, "center_z_mm": 18,
                    "length_mm": 20, "width_mm": 12, "depth_mm": 4},
    "emboss_text": {"body_name": "Plate", "text": "350 ml",
                    "center_x_mm": 0, "center_y_mm": -20, "base_z_mm": 12,
                    "cap_height_mm": 5, "depth_mm": 0.5},
    # Three, not two: with count 2 the expected body delta is 1 and a template
    # that patterned once whatever it was asked renders the same result.
    "pattern_circular": {"body_name": "Foot", "count": 3, "axis": "z",
                         "angle_deg": 360},
    # A TAPERED band, and more than one ring. On a straight side the surface
    # normal is radial and a template that drilled radially renders exactly
    # the same two points, so a cylindrical sample would leave the one piece
    # of arithmetic this action exists for unexercised. rings=2 does the same
    # for a template that ignored the slot.
    "perforate_surface": {"body_name": "Dome", "hole_dia_mm": 4, "count": 8,
                          "from_z_mm": 20, "to_z_mm": 60,
                          "surface_dia_bottom_mm": 80,
                          "surface_dia_top_mm": 60, "depth_mm": 5,
                          "rings": 2, "through": "yes"},
    # A TAPERED boss, and a rib that fades out at ONE end. On a straight side
    # the normal is radial and a template that stood the rib radially renders
    # the same outline; with both heights equal, one that ignored the
    # converging half renders it too.
    "radial_ribs": {"body_name": "Boss", "count": 6, "from_z_mm": 0,
                    "to_z_mm": 40, "surface_dia_bottom_mm": 50,
                    "surface_dia_top_mm": 30, "thickness_mm": 3,
                    "height_bottom_mm": 8, "height_top_mm": 0,
                    "operation": "raise"},
    # A body that is NOT square in plan (60 x 40), so a template that measured
    # the wedge's width off the wrong axis renders a different number, and a
    # real angle through a height inside the body.
    "angled_cut": {"body_name": "Cup", "center_z_mm": 70, "angle_deg": 12,
                   "tilt_about": "y", "keep": "below"},
    "delete_bodies": {"body_names": ["Scrap1", "Scrap2"]},
}


def _safe_render(action_id: str) -> str:
    """The action's code, or "" plus a FAIL — never a raised exception.

    A bare `render()` at module level ABORTS the module when it raises, which
    silently stops every check below it AND reports zero failures: two mutations
    written against the slot kinds did exactly that, and only the process exit
    code gave them away. CLAUDE.md records the same trap in `test_contracts`'
    two-candidate check. Catch and report, so a broken slot kind is one visible
    FAIL with the rest of the module still running.
    """
    # KeyError as well as ActionError: a NEW action with no SAMPLE entry used to
    # abort this module outright — "? assertions" in the runner, every check
    # below skipped — which is the same failure the ActionError catch exists to
    # stop, arriving through the fixture instead of through the code. The
    # "every action has a sample" check above is what should report it.
    try:
        return fusion_actions.render(fusion_actions.get(action_id),
                                     SAMPLE[action_id])
    except KeyError:
        check(f"{action_id} has a SAMPLE to render", False,
              "add one — the render loop cannot check an action without it")
        return ""
    except fusion_actions.ActionError as exc:
        check(f"{action_id} renders with its own sample", False, str(exc)[:200])
        return ""


# ── every template must be runnable code ────────────────────────────────────

section("every template renders and survives check_script")

check("every action has a sample to render",
      set(SAMPLE) == set(fusion_actions.ids()),
      f"missing: {sorted(set(fusion_actions.ids()) - set(SAMPLE))}; "
      f"stale: {sorted(set(SAMPLE) - set(fusion_actions.ids()))}")

for action in fusion_actions.ACTIONS:
    code = _safe_render(action.id)
    if not code:
        continue
    verdict = llm.check_script(code)
    check(f"{action.id} renders to code the preflight accepts",
          verdict is None, (verdict or "").strip()[:300])
    # The unit helpers must appear where the action takes a length: the whole
    # point of moving this into a template is that the conversion happens once,
    # in code nobody is rewriting.
    if any(s.kind == "mm" for s in action.slots):
        check(f"  {action.id} converts units through the helpers",
              any(h in code for h in ("mm(", "val_mm(", "val_deg(")),
              "a raw number in a length sink is the 10x error class")
    check(f"  {action.id} leaves no unfilled placeholder",
          "{" not in code.replace("{{", "").replace("}}", "")
          or "f\"" in code or "f'" in code)


# ── the templates must obey the geometry conventions the cheatsheet documents ─

section("a template is executed verbatim, so its conventions must be right")
# revolve_profile put the RIM at POSITIVE sketch-y, which — on the very same
# xZ-runs-downward convention the SWEEP check below pins — hangs every body
# it builds BELOW the origin (z runs -height..0, not 0..height). Invisible on
# a plain cylinder (both caps read the same), and confirmed live: TWO logged
# runs report bounding_box_mm z: [-100, 0] and [-219.3, 0] straight off this
# template. The second one stacked a second revolve on top by hand, following
# the same (wrong) sign, and built a water bottle with its neck attached BELOW
# the body: a wide opening where the spout should be, standing on a closed,
# unstable nub. design_checks._neck_orientation_findings catches the built
# SYMPTOM of this; this pins the template CAUSE.
revolve = _safe_render("revolve_profile")
revolve_tree = ast.parse(revolve)
_poly_call = next(n for n in ast.walk(revolve_tree)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "poly")
_poly_ys = [elt.elts[1] for elt in _poly_call.args[1].elts]
check("revolve_profile sketches the rim at NEGATIVE sketch-y, as the "
      "cheatsheet says",
      all(isinstance(y, ast.UnaryOp) and isinstance(y.op, ast.USub)
          or (isinstance(y, ast.Constant) and y.value == 0)
          for y in _poly_ys),
      f"poly() y-values: {[ast.dump(y) for y in _poly_ys]} — positive "
      f"height hangs the body below the origin")

# Neither of these can be run from here — that needs a live Fusion, which is
# what fusion_selftest.py is for. What CAN be checked is that the shipped
# template agrees with the convention the cheatsheet documents and the logged
# builds confirm, because the two disagreeing is how both of these got in.
# sweep_handle had never been executed once when they were found: no geometry
# build on record post-dates the catalog landing.
sweep = _safe_render("sweep_handle")

# ON xZ, SKETCH-Y RUNS DOWNWARD. geometryAgent's REVOLVE recipe says so in
# capitals and every logged vessel confirms it — poly() with negative y built a
# body running z=0..97. The template used POSITIVE values, which puts the
# handle below the origin, under the body it is meant to join.
arc_pts = re.findall(r"p3d\(([^)]*)\)", sweep)
ys = [p.split(",")[1].strip() for p in arc_pts if "," in p]
check("sweep_handle sketches its path DOWNWARD on xZ, as the cheatsheet says",
      bool(ys) and all(y.startswith("-") for y in ys),
      f"sketch-Y values: {ys} — positive puts the handle below the origin")

# THE SECTION MUST SIT ON THE PATH AND ACROSS IT. The template sketched it on
# xYConstructionPlane, which is neither — the "floating hook" the cheatsheet's
# own SWEEP recipe uses setByDistanceOnPath to avoid.
check("  ...and builds the section plane from the path, not a standard plane",
      "setByDistanceOnPath" in sweep)
check("  ...so the section is not sketched on a standard plane",
      "xYConstructionPlane" not in sweep and "yZConstructionPlane" not in sweep,
      "a circle on a standard plane is not across the path — the floating hook")

# The two arithmetic properties the template exists to get right, since both
# are mistakes the record is full of when a builder does it by hand.
check("  ...halves the section diameter for addByCenterRadius",
      re.search(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)", sweep)
      is not None,
      "6 of 7 logged hand-written sweeps passed the diameter in as the radius")
# Read off the AST rather than the text: the middle point's sketch-Y must be
# the MEAN of the two ends' rather than any other expression over them, and a
# substring test cannot tell "(top + bottom) / 2.0" from "(top - bottom) / 2.0".
_sweep_tree = ast.parse(sweep)
_mid = next((n for n in ast.walk(_sweep_tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "addByThreePoints"), None)
# The middle point's height is now carried by a name (the ends move when the
# embed is solved, so the arc is built from variables) — so the property is
# asserted where it is DEFINED. Evaluating the p3d argument itself stopped
# being possible and, more to the point, stopped being the claim: what must be
# true is that z_mid is the MEAN of the two ends, and a substring test cannot
# tell "(top + bottom) / 2.0" from "(top - bottom) / 2.0".
_zmid = next((n.value for n in ast.walk(_sweep_tree)
              if isinstance(n, ast.Assign) and len(n.targets) == 1
              and getattr(n.targets[0], "id", "") == "z_mid"), None)
_want_mid = (SAMPLE["sweep_handle"]["top_z_mm"]
             + SAMPLE["sweep_handle"]["bottom_z_mm"]) / 2.0
check("  ...and places the middle point at the ends' mid-height",
      _zmid is not None
      and abs(eval(ast.unparse(_zmid)) - _want_mid) < 1e-9,     # noqa: S307
      f"an asymmetric arc's furthest point is not the reach it states: "
      f"{ast.unparse(_zmid) if _zmid else 'no z_mid assignment'}")
check("  ...and the middle point is the one that carries it",
      _mid is not None and ast.unparse(_mid.args[1]) == "p3d(x_mid, -z_mid)",
      ast.unparse(_mid.args[1]) if _mid else "no addByThreePoints call")

# ── shell_body picked the SIDE of every vessel it was ever asked to hollow ───
# Run 20260813_233134 called this action THIRTEEN times and was told
# "shelled 'MugBody' wall 4.0 mm, volume now 25446.9 mm3" every time — the same
# number, because the shell was doing the same wrong thing each time and
# nothing compared it with anything.
#
# The cause is a tie. `max(body.faces, key=maxPoint.z)` reads the lateral face
# of a revolved body and the top cap as equal — the side runs the full height —
# so it returns whichever Fusion iterates first. Executed against Fusion
# 2704.1.36 on a Ø90 x 100 cylinder: it returns the Cylinder, the shell splits
# the body into TWO 25446.9 mm3 discs, and the script reports success.
# The fixed template on the same body: 636172.5 -> 129194.9 mm3, one body, and
# a top face with 2 loops (an open rim, not a lid).
shell = _safe_render("shell_body")
# READ THE CODE, NOT THE SOURCE TEXT. The template now carries a comment
# explaining the wrong pick, so `"max(body.faces" not in shell` is satisfied by
# the explanation and passes with the bug put straight back — the same trap
# CLAUDE.md records for the PNG-prefix check, caught here the same way.
shell_tree = ast.parse(shell)


def _shell_calls(name):
    return [n for n in ast.walk(shell_tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == name]


_extremes = _shell_calls("max") + _shell_calls("min")
check("shell_body still picks an extreme face — the not-found branch stays gone",
      bool(_extremes),
      "min/max over a filtered list keeps the property that made this safe")
check("  ...but never over EVERY face, which is the pick that split the mug",
      not any(a.args and isinstance(a.args[0], ast.Attribute)
              and a.args[0].attr == "faces" for a in _extremes),
      "a bounding-box tie returns the cylindrical side on every vessel")
check("  ...it filters on PLANARITY first",
      any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
          and n.func.id == "isinstance"
          and "Plane" in ast.dump(n) for n in ast.walk(shell_tree)),
      "a revolved body's side is a Cylinder and ties on maxPoint.z")
# The direction is read through `_looks(f)[2]` — the OUTWARD z, the plane's
# normal flipped where `isParamReversed` is set — since 20260910_151335 found
# that the raw `geometry.normal.z` gives an extruded plate no bottom at all.
check("  ...and on which way the face LOOKS",
      any(isinstance(n, ast.Subscript) and isinstance(n.value, ast.Call)
          and isinstance(n.value.func, ast.Name) and n.value.func.id == "_looks"
          and isinstance(n.slice, ast.Constant) and n.slice.value == 2
          for n in ast.walk(shell_tree)),
      "planarity alone still admits a vertical flat on a prism")
check("  ...where the way it looks honours isParamReversed",
      "isParamReversed" in shell and "geometry.normal" in shell,
      "the plane's own normal points UP on an extrude's bottom face")

# A filter CAN be empty where min/max cannot, and answering that by falling
# back to the unfiltered pick would restore the bug behind a guard.
_raises = [n for n in ast.walk(shell_tree) if isinstance(n, ast.Raise)]
check("  ...and RAISES rather than falling back when nothing faces that way",
      len(_raises) >= 3 and "has no flat" in shell,
      f"{len(_raises)} raise(s) — the empty filter, and the two guards below")

# The volume guard `hole` and `cut_pocket` already carry, and the one this
# action most needed: 13 identical successes is what a missing one looks like.
_compares = [ast.dump(n) for n in ast.walk(shell_tree)
             if isinstance(n, ast.Compare)]
check("shell_body RAISES when the shell removed no material",
      any("'after'" in c and "'before'" in c and "GtE" in c for c in _compares)
      and "removed no material" in shell,
      "a shell that hollowed nothing must not report success")
check("  ...and when the body came apart into pieces",
      any("bodies_before" in c and "Gt" in c for c in _compares),
      "two thin discs was the observed outcome, reported as success")
check("  ...and reports the volume it started from, not only the one it ended at",
      "before:.1f" in shell and "after:.1f" in shell,
      "'volume now N' cannot be read as progress by anyone, agent or human")

# ── chamfer / hole / cut_pocket, the three CLAUDE.md named as the minimum ────
# "Mandatory markers stay available, behind one condition: the catalog has to be
# able to express a whole plan first. Chamfer is the minimum; hole and cut are
# the next two by frequency." A chamfer is 32 steps in the logged record against
# 29 for a fillet, and PROCESS_RULES asks for a chamfer rather than a fillet on
# the underside of a printed part NOBODY handles by that edge — a bracket foot,
# an enclosure's mounting edge. (It no longer asks for one on a handheld part,
# and EXAMPLE_PLAN's finishing step no longer chamfers its mug's base; that is
# pinned in test_knowledge_consistency, not here.)
# None of these can be executed from here either, so what is pinned is the same
# thing sweep_handle's section pins: the template agrees with the convention the
# cheatsheet and the knowledge document, since the two disagreeing is how both
# of sweep_handle's defects got in.
# Exact names out of the tree, never substrings of the source. Two reasons, and
# both bit this section while it was being written: a comment naming the OLD
# mistake satisfies a substring test (`"200" not in hole` failed on the comment
# explaining why a fixed 200 was wrong), and a substring cannot tell
# `setToEqualDistance` from `setToEqualDistance2` — renaming the call to the
# latter left every assertion here passing.
def _attrs(code: str) -> set[str]:
    """Every attribute name appearing anywhere in *code*."""
    return {n.attr for n in ast.walk(ast.parse(code))
            if isinstance(n, ast.Attribute)} if code else set()


def _funcs(code: str) -> set[str]:
    """Every function/method name *called* in *code*, exactly."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(code)) if code else ():
        if isinstance(node, ast.Call):
            out.add(node.func.attr if isinstance(node.func, ast.Attribute)
                    else getattr(node.func, "id", ""))
    return out - {""}


def _guards_no_op(code: str) -> bool:
    """Does *code* raise when the volume did not move?

    The silent no-op is this project's most expensive shape — a script that
    "succeeded" having done nothing — so a cut that removes no material must
    raise rather than print and pass.
    """
    for node in ast.walk(ast.parse(code)) if code else ():
        if not isinstance(node, ast.If):
            continue
        names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
        if {"after", "before"} <= names and any(
                isinstance(x, ast.Raise) for x in ast.walk(node)):
            return True
    return False


chamfer = _safe_render("chamfer_edges")
hole = _safe_render("hole")
pocket = _safe_render("cut_pocket")

check("chamfer_edges uses the chamfer feature, not the fillet one",
      "chamferFeatures" in _attrs(chamfer)
      and "filletFeatures" not in _attrs(chamfer))
check("  ...sized with setToEqualDistance, the 45° case the rules ask for",
      "setToEqualDistance" in _funcs(chamfer),
      f"chamfer calls: {sorted(_funcs(chamfer))}")
check("  ...and never addConstantRadiusEdgeSet — a chamfer has no radius",
      "addConstantRadiusEdgeSet" not in _funcs(chamfer))
# PROCESS_RULES: "CHAMFER the bottom edge instead of filleting it; a bottom
# fillet prints badly, a 45 degree chamfer prints clean. Fillet the top and side
# edges freely." A default of "all" would chamfer a mug's RIM, where the same
# rules ask for a fillet, on every plan that left the slot out.
_where = fusion_actions.get("chamfer_edges").slot("where")
check("  ...and defaults to the BOTTOM edge, which is why it exists",
      _where is not None and not _where.required and _where.default == "bottom",
      f"{_where}")
check("  ...while fillet_edges still defaults to all edges",
      fusion_actions.get("fillet_edges").slot("where").default == "all")

check("hole cuts rather than joins or makes a new body",
      "CutFeatureOperation" in _attrs(hole)
      and "NewBodyFeatureOperation" not in _attrs(hole)
      and "JoinFeatureOperation" not in _attrs(hole))
check("  ...halves the diameter for addByCenterRadius",
      re.search(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)", hole)
      is not None,
      "the diameter passed straight in builds a hole twice as wide")
# The cheatsheet's own HOLE recipe cuts a fixed 200 mm from xY. That is through
# for a plate at z=0 and NOT through for a body that starts below it, and it is
# 200 mm of cut on a 10 mm part either way. Reading the span off the body makes
# it through for any size and any position.
#
# Asserted through the AST, not as a substring. `"200" not in hole` FAILED on
# this template — satisfied by the comment explaining why the fixed 200 was
# wrong, which is the same comment-vs-code trap CLAUDE.md records for the
# hardcoded PNG prefix, arriving from the other direction: there a broken
# implementation passed, here a correct one failed. Either way the source text
# is not the thing under test, so read the literals and names out of the tree.
def _names_in_call(code: str, func: str) -> set[str]:
    """Identifiers inside the arguments of `func(...)` or `.func(...)`.

    Both call shapes, because the unit helpers are BARE names (`val_mm(...)`)
    while the API is attribute calls (`.setDistanceExtent(...)`) — matching only
    attributes silently returns the empty set for a helper, which reads as "the
    name is absent" and fails a correct template.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(code)):
        if not isinstance(node, ast.Call):
            continue
        name = (node.func.attr if isinstance(node.func, ast.Attribute)
                else getattr(node.func, "id", None))
        if name == func:
            for arg in node.args:
                found |= {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
    return found


def _assigned_from(code: str, target: str) -> str:
    """The source of whatever `target` is assigned from, or "" if never set."""
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == target for t in node.targets):
            return ast.unparse(node.value)
    return ""


check("  ...reads its cut depth off the body rather than a fixed 200 mm",
      "span_mm" in _names_in_call(hole, "setDistanceExtent"),
      f"names in the extrude distance: "
      f"{sorted(_names_in_call(hole, 'setDistanceExtent'))}")
check("  ...and that span is MEASURED off the body, not assumed",
      "bb." in _assigned_from(hole, "span_mm")
      and "boundingBox" in _assigned_from(hole, "bb"),
      f"span_mm = {_assigned_from(hole, 'span_mm') or '(never assigned)'}; "
      f"bb = {_assigned_from(hole, 'bb') or '(never assigned)'}")
# STARTED below the body by `_lift` rather than sketched on an offset plane
# since 2026-10-09: one feature fewer per hole, probed live.
check("  ...and starts the cut BELOW the body, so it is through either way",
      "_lift" in _funcs(hole)
      and "lo_mm" in _names_in_call(hole, "_lift")
      and "minPoint" in _assigned_from(hole, "lo_mm"),
      f"offset args: {sorted(_names_in_call(hole, '_lift'))}; "
      f"lo_mm = {_assigned_from(hole, 'lo_mm') or '(never assigned)'}")
check("  ...then proves material actually left, not just that it ran",
      _guards_no_op(hole),
      "a cut that removes nothing is the silent no-op class, not an error")

# A pocket is measured DOWN from the top face and an extrude on a standard plane
# runs UP. Extruding a negative distance is the other way to write this and is
# exactly the direction ambiguity that put three logged sweeps on the wrong
# plane, so the plane carries the depth and the extrude only ever goes up.
check("cut_pocket sets its depth with the sketch PLANE, not a negative extrude",
      "setByOffset" in _funcs(pocket) and "maxPoint" in _attrs(pocket)
      and "val_mm(-" not in pocket)
check("  ...offsetting to (top - depth), so the pocket opens at the top",
      re.search(r"setByOffset\([^)]*val_mm\(top_mm - [\d.]+\)", pocket)
      is not None,
      "offsetting anywhere else puts the pocket inside or under the part")
check("  ...cuts past the top so the surface certainly breaks",
      re.search(r"setDistanceExtent\(False, val_mm\([\d.]+ \+ 1\.0\)\)", pocket)
      is not None)
check("  ...cuts rather than adding material",
      "CutFeatureOperation" in _attrs(pocket)
      and "NewBodyFeatureOperation" not in _attrs(pocket))
check("  ...closes its rectangle through poly(), which cannot leave it open",
      "poly" in _funcs(pocket))
check("  ...reports the body count, since a pocket must not split the body",
      "bRepBodies" in _attrs(pocket) and "count" in _attrs(pocket))
check("  ...and proves material actually left", _guards_no_op(pocket))

# Both positional actions place their feature from the slot values rather than
# hardcoding a spot. Checked because a template that ignored the coordinates
# would render, pass the preflight, and quietly drill every hole in one place.
# ── the four that complete a whole plan ─────────────────────────────────────
# CLAUDE.md's condition for making markers mandatory was that the catalog be
# able to express a whole plan; chamfer/hole/cut closed the first half and
# these four close the rest. Same standard as above: the conventions the
# cheatsheet and the logged failures document, read out of the AST.
cbore = _safe_render("counterbore")
comb = _safe_render("combine")
pat = _safe_render("pattern_rectangular")
loft = _safe_render("loft")

# The cheatsheet's own counterbore cuts the head recess a fixed depth up from
# xY, which puts it in the BOTTOM of a part standing on z=0. The recess has to
# be measured down from the top, the same way cut_pocket does it.
check("counterbore sinks the head recess from the TOP face",
      "maxPoint" in _attrs(cbore)
      and re.search(r"setByOffset\([^)]*val_mm\(top_mm - [\d.]+\)", cbore)
      is not None,
      "a recess cut up from xY lands in the underside of the part")
check("  ...and takes the shank all the way through, from below",
      "lo_mm" in _names_in_call(cbore, "setByOffset")
      and "minPoint" in _assigned_from(cbore, "lo_mm"))
check("  ...halves both diameters for addByCenterRadius",
      len(re.findall(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)",
                     cbore)) == 2,
      "a diameter passed straight in builds the hole twice as wide")
check("  ...refuses a head no wider than the shank, which cuts nothing",
      "head_dia_mm" not in cbore or "<=" in cbore)
check("  ...and proves material actually left", _guards_no_op(cbore))

# THERE IS NOTHING LEFT TO COMBINE AFTER A JOIN. One logged run spent five
# steps combining a body with itself, then with a collection holding only
# itself, then with its own edges — Fusion answering "Bad index parameter",
# a SWIG dump, and finally InternalValidationError.
check("combine looks bodies up BY NAME, never by index",
      "itemByName" in _funcs(comb) and "item" not in _funcs(comb),
      f"calls: {sorted(_funcs(comb))}")
# EXECUTED, not grepped for a pattern. The guard used to be `if target is
# tool:`, which reads correctly and never once fires: Fusion's SWIG bindings
# hand back a fresh Python wrapper on every itemByName() call, so two lookups
# of the SAME name compare unequal under `is` — found live, against a real
# Fusion build, where `app.activeDocument is doc` was False for a document
# `doc.isActive` reported True on. A source-pattern check would have kept
# passing while the guard silently did nothing; only running it proves
# anything. It is now a NAME comparison, checked before either body is ever
# looked up — so a same-name call raises before touching `root` at all, which
# this proves by executing with no `root`/`adsk` in scope.
same = fusion_actions.render(
    fusion_actions.get("combine"),
    {"target_body": "MugBody", "tool_body": "MugBody", "operation": "join"})
try:
    exec(compile(same, "<combine-same-name>", "exec"), {})
    check("combine refuses to combine a body with itself", False,
          "the script ran to completion instead of raising — the guard did "
          "not fire")
except ValueError as exc:
    check("combine refuses to combine a body with itself",
          "same body name" in str(exc), str(exc))
except Exception as exc:                                        # noqa: BLE001
    check("combine refuses to combine a body with itself", False,
          f"raised the WRONG exception: {type(exc).__name__}: {exc}")

different = fusion_actions.render(
    fusion_actions.get("combine"),
    {"target_body": "MugBody", "tool_body": "Handle", "operation": "join"})
try:
    exec(compile(different, "<combine-different-names>", "exec"), {})
    check("  ...and does NOT refuse two genuinely different names", False,
          "ran to completion with no Fusion in scope — the script should "
          "have failed reaching `root`, which means it never got that far")
except NameError as exc:
    # Control flow reached the first live Fusion reference (root), which is
    # only possible if the self-combine guard did NOT fire — the correct
    # behaviour for two different names.
    check("  ...and does NOT refuse two genuinely different names",
          "root" in str(exc), str(exc))
except ValueError as exc:
    check("  ...and does NOT refuse two genuinely different names", False,
          f"raised the self-combine guard on DIFFERENT names: {exc}")

check("  ...says so when there are not two bodies to combine",
      "nothing left to combine" in comb)
check("  ...passes the tools as an ObjectCollection, not a bare body",
      "ObjectCollection" in _attrs(comb) and "add" in _funcs(comb))
check("  ...and reports the resulting body count",
      "bRepBodies" in _attrs(comb) and "count" in _attrs(comb))

# createByReal is CORRECT for a unitless count and WRONG for a length — it
# takes Fusion's internal centimetres, which is the silent 10x that built a
# 20 mm cube 200 mm tall. A pattern is the one action needing both.
check("pattern uses createByReal for the COUNT",
      "createByReal" in _funcs(pat))
check("  ...and val_mm for the SPACING, which is a length",
      "spacing" in str(_names_in_call(pat, "val_mm")).lower()
      or re.search(r"val_mm\([\d.]+\)", pat) is not None,
      "createByReal on a spacing is the 10x error that reports success")
check("  ...refuses a pattern of one, which would build nothing",
      "build nothing" in pat)
check("  ...and proves bodies were actually added",
      "after <= before" in pat)
# Confirmed live against Fusion 2704.1.36: quantityOne=2 on a clean single
# body produced 6 pattern elements, not 2 — reproduced at 3 (9) and 4 (12), a
# consistent 3x regardless of entity type, direction reference, or
# patternComputeOption. "after <= before" alone reads that as SUCCESS, since
# 6 is not <= 1. Only a check against the EXACT expected count catches it.
check("  ...and proves the EXACT count, not just that SOME bodies appeared",
      "after != expected" in pat and "expected = before" in pat,
      "a 3x-too-many pattern reads as success under 'after <= before' alone")

check("loft puts each section on its OWN plane",
      len(re.findall(r"root\.sketches\.add", loft)) == 2
      and len(re.findall(r"setByOffset", loft)) == 2,
      "two circles on one plane loft to nothing")
check("  ...halves both diameters",
      len(re.findall(r"addByCenterRadius\([\s\S]{0,160}?mm\([\d.]+ / 2\.0\)",
                     loft)) == 2)
check("  ...takes its profiles through profile_of, which explains a dead sketch",
      _funcs(loft) >= {"profile_of"})
check("  ...and makes a solid, not a surface", "isSolid" in _attrs(loft))

check("hole places the centre from its own slots",
      "centres = [(-15.0, 0.0)]" in hole, hole[hole.find("centres ="):][:80])
check("cut_pocket centres the rectangle on its own slots",
      f"cx, cy = {float(SAMPLE['cut_pocket']['center_x_mm'])}, "
      f"{float(SAMPLE['cut_pocket']['center_y_mm'])}" in pocket,
      pocket[pocket.find("cx, cy"):][:40])


# ── slots must validate, and must never become code ─────────────────────────

section("slot validation")


def _refuses(label: str, action_id: str, args: dict, expect: str = "") -> None:
    action = fusion_actions.get(action_id)
    try:
        fusion_actions.render(action, args)
    except fusion_actions.ActionError as exc:
        check(label, expect in str(exc) if expect else True, str(exc)[:160])
    else:
        check(label, False, "rendered instead of refusing")


_refuses("a missing required slot is refused", "shell_body",
         {"body_name": "MugBody", "wall_mm": 3.5}, "missing")
_refuses("a slot that belongs to another action names it", "flute_band",
         {"body_name": "V", "thickness_mm": 1, "height_bottom_mm": 1},
         "`radial_ribs`")
_refuses("...and says it is not this action's", "flute_band",
         {"body_name": "V", "thickness_mm": 1}, "not of `flute_band`")
_refuses("a misspelt slot is given the nearest real one", "flute_band",
         {"body_name": "V", "countt": 8}, "did you mean `count`?")
_refuses("a slot no action has is told to be dropped", "flute_band",
         {"body_name": "V", "zzzqq": 1}, "not a slot of any action")
_refuses("the list of real slots is still there", "flute_band",
         {"body_name": "V", "zzzqq": 1}, "Its slots are:")
_refuses("an unknown slot is refused", "shell_body",
         {**SAMPLE["shell_body"], "wobble": 1}, "no slot")
_refuses("a non-numeric length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": "thick"}, "must be a number")
_refuses("a negative length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": -3}, "positive")
_refuses("a zero length is refused", "shell_body",
         {**SAMPLE["shell_body"], "wall_mm": 0}, "positive")
_refuses("an enum outside its choices is refused", "shell_body",
         {**SAMPLE["shell_body"], "open_face": "sideways"}, "must be one of")
_refuses("a non-numeric value in a numlist is refused", "user_parameters",
         {"names": "a, b", "values_mm": "85, thick"}, "NUMBERS")
_refuses("an empty list is refused", "user_parameters",
         {"names": "", "values_mm": "85"}, "empty")
_refuses("args that are not an object are refused", "shell_body",
         [], "must be an object")

# A LIST SLOT TAKES A JSON ARRAY AS WELL AS A COMMA-SEPARATED STRING, and both
# render the SAME script. `user_parameters` is step 1 of nearly every plan and
# its slots are genuinely plural, so the array is the natural thing for an
# agent emitting JSON to send — and until this it was the only shape refused:
# `str(["a", "b"]).split(",")` yields `"['a'"`, which is not an identifier, so
# the step failed on the first element with a message about quoting rather than
# about shape. 23 logged steps died that way (21 on `names`, 2 on `values_mm`),
# every one of them a build's opening action. `points` had taken both shapes
# since it landed; this is that precedent applied to the kinds that predate it.
_as_array = fusion_actions.render(
    fusion_actions.get("user_parameters"),
    {"names": ["base_dia", "wall"], "values_mm": [85, 3.5]})
_as_string = fusion_actions.render(
    fusion_actions.get("user_parameters"),
    {"names": "base_dia,wall", "values_mm": "85,3.5"})
check("a list slot takes a JSON array", "base_dia" in _as_array
      and "3.5" in _as_array, _as_array[:90])
check("  ...and renders byte for byte what the string form renders",
      _as_array == _as_string,
      "the two shapes must not build different scripts")
# Accepting the array must not weaken the guard: every element is still
# validated one at a time, which is what keeps the list kinds no weaker than
# the scalar ones.
_refuses("a name carrying code inside an ARRAY is still refused",
         "user_parameters",
         {"names": ["ok", "bad'; import os"], "values_mm": [1, 2]}, "NAMES")
_refuses("a non-number inside an ARRAY is still refused", "user_parameters",
         {"names": ["a", "b"], "values_mm": [85, "thick"]}, "NUMBERS")
_refuses("an empty array is refused", "user_parameters",
         {"names": [], "values_mm": [85]}, "empty")
# And the builder is TOLD the shape, which nothing used to say — the reason
# there was no way to get it right except by being corrected afterwards.
check("the builder's view states the shape of a list slot",
      '["a", "b"]' in "\n".join(
          fusion_actions._slot_lines(fusion_actions.get("user_parameters"))))

# The engine exists to take free-form Python AWAY from the agent. A name that
# closes the literal and appends a statement would hand it straight back, so
# this is the one validation that is a security property and not a nicety.
for hostile in ["Mug'; import os; os.system('x')",
                'Mug"\nroot.bRepBodies.item(0).deleteMe()',
                "Mug\\', __import__('os')"]:
    _refuses(f"a name carrying code is refused: {hostile[:22]!r}",
             "shell_body", {**SAMPLE["shell_body"], "body_name": hostile},
             "plain name")

# ...and a legitimate name with a space or a digit still works, because
# refusing those would push the builder back to free-form code.
for benign in ["MugBody", "Mug Body", "Body-2", "handle.sweep", "Body_1"]:
    code = fusion_actions.render(
        fusion_actions.get("shell_body"),
        {**SAMPLE["shell_body"], "body_name": benign})
    check(f"a legitimate name is accepted: {benign!r}",
          repr(benign) in code and llm.check_script(code) is None)

# An optional slot may be omitted; that is what `where` on fillet_edges is for.
code = fusion_actions.render(fusion_actions.get("fillet_edges"),
                             {"body_name": "MugBody", "radius_mm": 2})
check("an optional slot falls back to its default",
      "'all'" in code, code[:120])

# A `coord` is the one length that may be signed, and it is a separate kind for
# exactly that: `mm` refuses `<= 0`, which is right for a wall thickness and
# wrong for a position. Both halves are asserted, because a coord that silently
# behaved like `mm` would reject a hole on the axis, and an `mm` that silently
# behaved like a coord would let a 0 mm wall through — the floor `_cavity_
# findings` exists to catch.
for value in (-15, 0, 0.5, 42.25):
    args = {**SAMPLE["hole"], "center_x_mm": value}
    try:
        rendered = fusion_actions.render(fusion_actions.get("hole"), args)
    except fusion_actions.ActionError as exc:
        # Reported, never raised: a raise here aborts the module and reports
        # zero failures, which is how "coord rejects 0 and negatives" hid.
        check(f"a coordinate may be {value}", False, str(exc)[:160])
        continue
    check(f"a coordinate may be {value}",
          f"centres = [({float(value)}," in rendered
          and llm.check_script(rendered) is None,
          rendered[rendered.find("centres ="):][:40])

_refuses("a coordinate must still be a number", "hole",
         {**SAMPLE["hole"], "center_x_mm": "left"}, "must be a number")
_refuses("  ...and still finite", "hole",
         {**SAMPLE["hole"], "center_x_mm": float("inf")}, "finite")
_refuses("a DIAMETER beside it is still refused at zero", "hole",
         {**SAMPLE["hole"], "dia_mm": 0}, "positive")
check("the two kinds really are different",
      fusion_actions.get("hole").slot("center_x_mm").kind == "coord"
      and fusion_actions.get("hole").slot("dia_mm").kind == "mm")
# The builder has to be told a coordinate is in millimetres, or it will guess.
check("the builder view states mm for a coord slot too",
      "hole centre X from the origin mm" in fusion_actions.builder_view())

# A catalog-wide invariant rather than a check on one slot. Downgrading
# cut_pocket's `center_y_mm` from `coord` to `num` was MISSED by the per-slot
# assertions above: `num` renders identically, so nothing breaks at render
# time — it only stops the builder being told the value is in millimetres, and
# starts accepting a count where a position belongs. Every future positional
# action is covered by this without anyone remembering to add a check.
# `numlist` is legitimately plural lengths (user_parameters.values_mm), and
# builder_view prints no unit for it — so the requirement is that the builder is
# told the unit ONE way or the other: by the kind, or by the slot's own prose.
# Stated that way rather than by widening the kind set, which would let a
# `num`-typed length through on the strength of a sibling's exemption.
_UNITED = {"mm", "coord"}
for action in fusion_actions.ACTIONS:
    for slot in action.slots:
        if slot.name.endswith("_mm"):
            check(f"{action.id}.{slot.name} tells the builder it is in mm",
                  slot.kind in _UNITED or "mm" in slot.describe.lower(),
                  f"kind={slot.kind!r}, describe={slot.describe!r} — neither "
                  f"states a unit, so the builder has to guess")
        if slot.kind == "num":
            check(f"{action.id}.{slot.name} is a genuine unitless count",
                  "_mm" not in slot.name, f"kind={slot.kind!r}")


# ── naming an action in a plan step ─────────────────────────────────────────

section("plan steps naming actions")

check("a marker is extracted",
      fusion_actions.actions_named("2. [shell_body] Shell it, wall 3.5")
      == ["shell_body"])
check("several markers are extracted in order",
      fusion_actions.actions_named("[fillet_edges] then [shell_body]")
      == ["fillet_edges", "shell_body"])
check("prose with no marker yields nothing",
      fusion_actions.actions_named("2. Shell the body, wall 3.5 mm") == [])
check("a near-miss id gets a suggestion",
      fusion_actions.suggest("shell_bodies") == ["shell_body"],
      str(fusion_actions.suggest("shell_bodies")))


# ── the gate: blocks the unbuildable, and NOTHING else ───────────────────────

section("the design gate checks the plan against the catalog")


def _codes(plan):
    return [f.code for f in design_checks._action_findings(plan)]


check("an action that does not exist is blocked",
      _codes({"steps": ["1. [carve_runes] engrave the rim"]}) == ["D9"])

blocked = design_checks._action_findings(
    {"steps": ["1. [shell_bodies] hollow it"]})
check("  ...and the finding suggests the real action",
      blocked and "[shell_body]" in blocked[0].text, blocked[0].text[:140])
check("  ...and lists what does exist",
      blocked and "[revolve_profile]" in blocked[0].text)
check("  ...and it blocks", blocked and blocked[0].blocking)

check("a real action is silent",
      _codes({"steps": ["1. [revolve_profile] Ø85 to Ø72 over 95"]}) == [])
check("every catalog action is accepted by the gate",
      all(_codes({"steps": [f"1. [{i}] do it"]}) == []
          for i in fusion_actions.ids()))

# The false-positive half, and the reason this check is scoped the way it is:
# every plan in the logged history predates the catalog. Blocking those would
# stop the system dead on its own record.
check("a plan with NO markers is not judged",
      _codes({"steps": ["1. Create parameters", "2. Shell it, wall 3.5"]}) == [])
check("a half-adopted plan still gets its named actions checked",
      _codes({"steps": ["1. Create parameters",
                        "2. [carve_runes] engrave"]}) == ["D9"])
check("the same bad action is reported once, not per step",
      _codes({"steps": ["1. [carve_runes] a", "2. [carve_runes] b"]}) == ["D9"])


# ── partial marker adoption — advisory, not the mandatory gate ──────────────
# CLAUDE.md states two conditions before a missing marker may BLOCK: every
# action's OUTCOME proven against real Fusion (done) and a second marked run
# (not yet — only 20260813_233134 has ever produced one). So this stays
# advisory; it is not the check that would make markers mandatory, it is the
# infrastructure ready for the day the evidence exists.

def _coverage_codes(plan):
    return [f.code for f in design_checks._marker_coverage_findings(plan)]


check("a plan with no markers anywhere is untouched",
      _coverage_codes({"steps": ["1. Create parameters", "2. Shell it"]})
      == [])
check("a plan that never adopted markers is untouched even via check_plan",
      "no `[action_id]` marker" not in
      "".join(f.text for f in design_checks.check_plan(
          {"design_intent": {}, "parameters": [],
           "steps": ["1. Create parameters", "2. Shell it, wall 3.5"]})))

_partial = design_checks._marker_coverage_findings(
    {"steps": ["1. [user_parameters] wall 3.5",
               "2. Shell it, wall 3.5"]})
check("a step left unmarked beside a real marker is reported",
      _partial and _partial[0].code == "D9")
check("  ...and it is advisory, not blocking",
      _partial and not _partial[0].blocking)
check("  ...naming the manual escape hatch",
      _partial and f"[{fusion_actions.MANUAL_MARKER}]" in _partial[0].text)

check("the `[manual]` escape hatch clears the finding",
      _coverage_codes({"steps": ["1. [user_parameters] wall 3.5",
                                 "2. [manual] cut the flute pattern"]})
      == [])
check("  ...and `[manual]` is never read as an invented action",
      _codes({"steps": ["1. [manual] cut the flute pattern"]}) == [])
check("a fully-marked plan is silent",
      _coverage_codes({"steps": ["1. [user_parameters] wall 3.5",
                                 "2. [shell_body] hollow it"]}) == [])
check("a step naming two markers counts as marked",
      _coverage_codes({"steps": ["1. [user_parameters] wall 3.5",
                                 "2. [shell_body] then [fillet_edges] R2"]})
      == [])
check("malformed steps degrade to silence", _codes({"steps": 42}) == [])
check("a missing steps field degrades to silence", _codes({}) == [])
check("steps as one prose block is still read",
      _codes({"steps": "1. [carve_runes] engrave the rim"}) == ["D9"])

# Driven through check_plan, not just _action_findings: the wiring INTO
# check_plan is what the design gate actually calls, and a test that only
# exercises the helper passes with the call site deleted.
via_check_plan = [f for f in design_checks.check_plan(
    {"design_intent": "x", "steps": ["1. [carve_runes] engrave"]})
    if "build action" in f.text]
check("check_plan reports an unbuildable action", len(via_check_plan) == 1,
      str([f.text[:60] for f in via_check_plan]))
check("  ...and it blocks", via_check_plan and via_check_plan[0].blocking)

# check_plan as a whole must not have regressed: the example plan is the most
# copied artifact in the system and carries no markers yet.
from agents.designPlannerAgent import EXAMPLE_PLAN  # noqa: E402
example_actions = [f for f in design_checks.check_plan(EXAMPLE_PLAN)
                   if "build action" in f.text]
check("EXAMPLE_PLAN raises no action finding", example_actions == [],
      str(example_actions)[:160])


# ── the two views ───────────────────────────────────────────────────────────

section("planner and builder views")

planner = fusion_actions.planner_view()
builder = fusion_actions.builder_view()

for action in fusion_actions.ACTIONS:
    check(f"{action.id} is offered to the planner", f"[{action.id}]" in planner)
    check(f"{action.id} is offered to the builder", f"[{action.id}]" in builder)

# The label used to read "the planner is told markers are mandatory" — which
# was never what the body asserted, and stopped being TRUE the moment anyone
# checked: `_action_findings` only ever examines steps that already carry a
# marker, and a plain-prose plan is explicitly not defective. A check whose
# name claims more than its body tests is how a false claim survives review.
check("the planner is told how to write a marker",
      "square brackets" in planner)

# THE PLANNER IS SHOWN NO SLOTS, so `base_z_mm` — the one slot that decides
# where a solid stands — was invisible to it, and every hinge plan on record
# built its lid at z=0 inside the base. Asserted per action against the view's
# own block for it, both ways: under every body-maker that takes a start
# height, and under nothing else.
_blocks = {}
for _line in planner.splitlines():
    _m = re.match(r"  \[(\w+)\] ", _line)
    if _m:
        _cur = _m.group(1)
        _blocks[_cur] = ""
    elif _line.startswith("      ") and _blocks:
        _blocks[_cur] += _line
_stands = {a.id for a in fusion_actions.ACTIONS if "body" in a.tags
           and any(s.name == "base_z_mm" for s in a.slots)}
check("the start-height line is under every body-maker that takes one",
      {"extrude_rectangle", "revolve_profile"} <= _stands
      and all(fusion_actions.STANDS_AT_LINE in _blocks.get(a, "")
              for a in _stands), sorted(_stands))
check("  ...and under nothing else",
      not any(fusion_actions.STANDS_AT_LINE in b for a, b in _blocks.items()
              if a not in _stands))
import agents.designPlannerAgent as _dpa  # noqa: E402
check("  ...and it reaches the planner's actual prompt, once per such action",
      _dpa.INSTRUCTIONS.count(fusion_actions.STANDS_AT_LINE) == len(_stands))
check("the planner is told nothing moves a body, and how to say where it goes",
      "NOTHING HERE MOVES A BODY" in _dpa.INSTRUCTIONS
      and "standing from z=" in _dpa.INSTRUCTIONS)
# groove turns a ring about Z. Its note offered "the lip-and-groove joint that
# makes a lid self-locate" with no word about the body being round, and
# 20260911_101623's first two plans cut it into the front face of a box.
check("groove's note says it is for ROUND bodies and names what a box needs",
      "ROUND body" in _blocks.get("groove", "")
      and "RECTANGULAR box" in _blocks.get("groove", "")
      and "[extrude_rectangle] lip" in _blocks.get("groove", ""))
# cut_pocket's note never said a pocket is blind, and 20260911_131053's plans
# asked it for a rim by cutting clean through a plate.
# The THROUGH route is one feature now — an [extrude_rectangle] with operation
# `cut` — not a separate tool body and a [combine] (2026-10-09).
check("cut_pocket's note says it is blind and how to cut THROUGH instead",
      "BLIND" in _blocks.get("cut_pocket", "")
      and "operation `cut`" in _blocks.get("cut_pocket", ""))
# ...and that it reaches only the TOP, as a rectangle. The note used to offer
# "a lid rebate", which is on a lid's underside, and 23 of the record's 35
# [cut_pocket] steps asked for a face or a shape the template cannot make.
check("  ...and that it cuts only into the TOP face, routing the rest away",
      "TOP FACE" in _blocks.get("cut_pocket", "")
      and "[face_pocket]" in _blocks.get("cut_pocket", "")
      and "lid rebate" not in _blocks.get("cut_pocket", ""))
check("face_pocket's note says it is blind too, and how to cut through",
      "BLIND unless the step says THROUGH" in _blocks.get("face_pocket", "")
      and "WINDOW THROUGH A WALL" in _blocks.get("face_pocket", ""))
# 20261002_145745 asked [slot_cut] for an opening in a case's SIDE wall. The
# note never said which way the action cuts, and nothing in the catalog could
# open a wall at all: the builder met three refusals and then bounced.
check("slot_cut's note says it cuts DOWN, and names what opens a side wall",
      "ALONG Z" in _blocks.get("slot_cut", "")
      and "[face_pocket]" in _blocks.get("slot_cut", ""))
check("  ...and that is what its template does: one sketch plane, square to Z",
      "xYConstructionPlane" in fusion_actions.get("slot_cut").template
      and "xZConstructionPlane" not in fusion_actions.get("slot_cut").template)
check("face_pocket has a `through` slot, off unless asked for",
      fusion_actions.get("face_pocket").slot("through") is not None
      and fusion_actions.get("face_pocket").slot("through").default == "no")
# 20260911_143823 built the hinge and then stalled on a lid fillet that had to
# run round the knuckles; the note used to say to call [hinge] BEFORE the
# finishing pass. It now says finish first, and the planner's MODELING ORDER
# puts [hinge] at the head of the assembly steps, after finishing.
check("hinge's note says to break the edges FIRST, then hinge, then file",
      "BREAK BOTH PARTS' EDGES FIRST" in _blocks.get("hinge", "")
      and "before the finishing" not in _blocks.get("hinge", ""))
check("  ...and the planner's MODELING ORDER agrees",
      "a pin hinge's [hinge]\n   step first, then file" in _dpa.INSTRUCTIONS)
check("  ...but never that markers are mandatory",
      "MUST name" not in planner and "must name one of these" not in planner,
      "the gate does not require one, and the builder takes prose")
# The builder is actions-only now, so the old claim ("can still be built")
# would send the planner after steps nothing can run.
check("  ...and is told an unlisted operation cannot be built",
      "cannot be built" in planner and "can still be built" not in planner,
      "the builder writes no Fusion code, so an uncovered step bounces")
check("  ...and is given the reason marking PAYS",
      "slot detail" in planner or "full slot" in planner,
      "a marker now shrinks the builder's prompt; that is the incentive")
check("the planner view carries NO slots — it decides form, not API",
      "rim_dia_mm" not in planner,
      "slot detail in the planner prompt is the bloat this project measured "
      "as a cause of runs failing to finish")
check("the builder view DOES carry slots", "rim_dia_mm" in builder)
check("the builder view states units for every mm slot",
      builder.count(" mm") >= sum(1 for a in fusion_actions.ACTIONS
                                  for s in a.slots if s.kind == "mm"))

# ── the builder is shown an index, and slots only for what its plan uses ────

section("focused catalog + recipe trim")
import pipeline  # noqa: E402  (after the catalog checks, same as design_checks)
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

ALL_IDS = set(fusion_actions.ids())

full_view = fusion_actions.builder_view(None)
focused = fusion_actions.builder_view({"shell_body"})

check("with no focus every action is rendered in full",
      all(s.name in full_view for a in fusion_actions.ACTIONS for s in a.slots))
check("focused, the chosen action keeps its slots",
      all(s.name in focused
          for s in fusion_actions.get("shell_body").slots))
check("  ...and an unfocused action loses them",
      "rim_dia_mm" not in focused,
      "revolve_profile's slots should be gone")
check("  ...but is still LISTED, or the builder cannot know it exists",
      all(f"[{i}]" in focused for i in ALL_IDS),
      "an action it cannot see would be bounced as unknown_action")
check("  ...and is told how to reach the ones without slots",
      "still call one" in focused)
check("focusing actually shrinks the catalog",
      len(focused) < len(full_view),
      f"{len(focused)} vs {len(full_view)}")
check("an unknown id in the focus is ignored, not rendered",
      "[nonesuch]" not in fusion_actions.builder_view({"nonesuch"}))

check("focus_from_plan reads the markers",
      fusion_actions.focus_from_plan(
          {"steps": ["1. [shell_body] x", "2. [hole] y"]}) == {"shell_body", "hole"})
check("  ...ignores an action that does not exist",
      fusion_actions.focus_from_plan({"steps": ["1. [nonesuch] x"]}) == set())
check("  ...and a plan with no markers focuses nothing",
      fusion_actions.focus_from_plan({"steps": ["1. Revolve the body"]}) == set())
# The malformed shapes design_checks already normalises: a prose `steps`, a
# non-list, a missing field. None may raise here — this runs on every builder
# call, so an exception is a dead run rather than a wasted step.
for bad in ({"steps": 42}, {"steps": None}, {}, None, {"steps": ["1. [hole] x", 7]}):
    try:
        fusion_actions.focus_from_plan(bad)
        ok = True
    except Exception as exc:                                  # noqa: BLE001
        ok = False
        detail = f"{type(exc).__name__}: {exc}"
    check(f"a malformed plan degrades instead of raising: {str(bad)[:28]}",
          ok, "" if ok else detail)


def _prompt_for(plan):
    ctx = pipeline.PipelineContext(brief="x")
    ctx.plan = plan
    return pipeline._builder_instructions("geometryAgent", ctx)


PROSE = _prompt_for({"steps": ["1. Revolve the body", "2. Shell it"]})
MARKED = _prompt_for({"steps": [f"{i}. [{a}] x"
                                for i, a in enumerate(fusion_actions.ids())]})
PARTIAL = _prompt_for({"steps": ["1. [revolve_profile] body",
                                 "2. Sweep the handle by hand"]})

# The sentinels are prompt-source bookkeeping and must never reach the model.
for label, text in (("prose", PROSE), ("marked", MARKED), ("partial", PARTIAL)):
    check(f"no sentinel survives into the {label} prompt",
          "<<recipe" not in text and "<</recipe>>" not in text
          and fusion_actions.CATALOG_MARK not in text)

# THE BUILDER IS ACTIONS-ONLY. geometryAgent no longer has `run_script` or
# `lookup_api`, so the script-writing cheatsheet and the recipe/topic trim that
# cut it down for a marked plan are gone: there is nothing left to trim. What
# still varies with the plan is the catalog's FOCUS — slot detail only for the
# actions the plan names — and that half is asserted on the assembled prompt.
check("the builder is not offered run_script or lookup_api",
      all("run_script" not in t and "lookup_api" not in t
          for t in (PROSE, MARKED, PARTIAL)),
      "a tool the builder no longer has must not be taught to it")
check("  ...and is not taught to write scripts",
      all("CLOSED PROFILES" not in t and "poly(" not in t
          for t in (PROSE, MARKED, PARTIAL)))
check("  ...but IS told how to use the actions", "USING THE ACTIONS WELL" in PROSE)
check("  ...and what to do when no action covers a step",
      "unknown_action" in PROSE)

# The FOCUS half, asserted on the assembled prompt rather than on
# `builder_view` in isolation — passing `None` at the call site (so every
# action keeps its slots) was MISSED by every check written against the
# function directly. The slot lines carry builder_view's own six-space indent.
check("an unfocused action's slots are absent from the real prompt",
      "      wall_mm:" not in PARTIAL,
      "shell_body is not in this plan, so its slots should be gone")
check("  ...while the focused one's slots are present",
      "      rim_dia_mm:" in PARTIAL)
check("a prose plan gets every action's slots",
      "      wall_mm:" in PROSE and "      rim_dia_mm:" in PROSE)

# The whole builder prompt used to be 56,000+ characters for a marked mug and
# 103,000 for a prose plan, resent on every builder call. Now the slot detail
# for every action is the bulk of it (about 43,500). Bounded so the
# script-writing material cannot quietly come back.
check("the builder prompt stays small for any plan",
      max(len(PROSE), len(MARKED)) < 50_000 and len(PARTIAL) < 20_000,
      f"prose {len(PROSE):,}, marked {len(MARKED):,}, partial {len(PARTIAL):,}")

# materialsAgent has no catalog in its prompt; the substitution must no-op
# rather than mangle it.
mat_ctx = pipeline.PipelineContext(brief="x")
mat_ctx.plan = {"steps": ["1. [shell_body] x"]}
check("an agent with no catalog marker is returned unchanged",
      pipeline._builder_instructions("scriptBuilderAgent", mat_ctx)
      == pipeline._instructions("scriptBuilderAgent"))

# ── the CALL SITE, which every check above passes without ───────────────────
# Reverting `run_builder` to plain `_instructions(agent_name)` leaves every
# assertion above green: they call `_builder_instructions` directly. That is
# the exact miss CLAUDE.md records for the settled-row chip at `_settle` and
# `format_history` at `run_builder`, so this drives the REAL builder loop and
# asserts on the prompt that actually goes out. `call_vision_model` is the
# mock point, the same one `test_context_economy` uses.
import dataclasses  # noqa: E402
import json  # noqa: E402

SENT: list[str] = []
_STATE = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [],
          "timeline": [{"index": 0, "name": "S1", "entity_type": "Sketch"}]}
_STEPS = [{"thought": "t", "tool": "run_action", "action": "user_parameters",
           "args": {"names": "w", "values_mm": "10"}},
          {"thought": "done", "tool": "done", "summary": "built"}]
_at = {"i": 0}


def _fake_vision(prompt, image_path=None, text_model=None):
    SENT.append(prompt)
    i = min(_at["i"], len(_STEPS) - 1)
    _at["i"] += 1
    return json.dumps(_STEPS[i])


def _fake_script(script):
    _STATE["timeline"] = _STATE["timeline"] + [
        {"index": len(_STATE["timeline"]), "name": "F",
         "entity_type": "ExtrudeFeature"}]
    return {"status": "success", "stdout": "ok", "state": _STATE,
            "render_updated": False}


pipeline.call_vision_model = _fake_vision
pipeline.run_script_in_fusion = _fake_script
pipeline.get_fusion_state = lambda: {"state": _STATE, "render_updated": False}

e2e = pipeline.PipelineContext(brief="a mug")
e2e.requirements = {"part": "mug", "process": "3d_print"}
e2e.plan = {"parameters": [],
            "steps": [f"{i}. [{a}] x" for i, a in enumerate(fusion_actions.ids())],
            "design_intent": {"archetype": "Mug"}}
e2e.refresh_state()
_out = pipeline.run_builder("geometryAgent", e2e, "geometry", None,
                            lambda *a, **k: None, max_steps=4)

check("the fake build ran, or every check below is vacuous",
      _out.ended == "done" and SENT, f"ended={_out.ended}, {len(SENT)} prompt(s)")
check("the prompt that ACTUALLY goes out has the catalog spliced in",
      SENT and fusion_actions.CATALOG_MARK not in SENT[0]
      and "[shell_body]" in SENT[0],
      "the marker reached the model — run_builder is not substituting")
check("  ...and the prompt that goes out teaches no script writing",
      SENT and "run_script" not in SENT[0] and "CLOSED PROFILES" not in SENT[0],
      "run_builder is sending a script-writing sheet")
check("  ...while the action guidance still reached it",
      SENT and "USING THE ACTIONS WELL" in SENT[0])

# ── run_actions: several catalog actions per MODEL call ─────────────────────
section("run_actions batches the plan's marked steps into one model call")

# `run_builder` made exactly one model call per Fusion operation, and that is
# what ends these runs: 40 of the 48 calls in `20260813_233134` were the
# builder at a measured 50.8 s each, against a clock affording ~106 for the
# whole run. A bridge round trip is under 2% of a model call. These drive the
# REAL builder loop — the call-site trap this file already records twice — and
# assert on the scripts that actually reached Fusion.

_A1 = {"action": "fillet_edges", "args": {"body_name": "Cup", "radius_mm": 2}}
_A2 = {"action": "chamfer_edges", "args": {"body_name": "Cup",
                                           "distance_mm": 1.5}}
_A3 = {"action": "hole", "args": {"body_name": "Cup", "center_x_mm": 10,
                                  "center_y_mm": 0, "dia_mm": 6}}
_DONE = {"thought": "t", "tool": "done", "summary": "built"}


LOGGED: list[tuple] = []
#: Whether each script `_drive` sent was asked to render, in order.
RENDERED: list[bool] = []
#: Every revert `_drive`'s fake bridge was asked for: (marker, param names).
REVERTS: list[tuple] = []
#: The fake design as `_drive` left it, and the context it built.
LAST_STATE: dict = {}
LAST_CTX = None


def _drive(decisions, max_steps=8, fail_marker=None, params=None,
           agent="geometryAgent", bodies=None, scope=None):
    """Run the real builder over a scripted list of tool calls.

    Returns (outcome, scripts actually sent to Fusion, model prompts). Every
    run-log write lands in LOGGED, which is how the log's own fidelity is
    checked below.
    """
    LOGGED.clear()
    RENDERED.clear()
    REVERTS.clear()
    prompts, scripts = [], []
    state = {"design_name": "T", "bodies": list(bodies or []), "sketches": [],
             "parameters": [],
             "timeline": [{"index": 0, "name": "S1", "entity_type": "Sketch"}]}
    at = {"i": 0}

    def vision(prompt, image_path=None, text_model=None):
        prompts.append(prompt)
        i = min(at["i"], len(decisions) - 1)
        at["i"] += 1
        return json.dumps({"thought": "t", **decisions[i]})

    def run(script):
        scripts.append(script)
        RENDERED.append(llm.rendering())
        if fail_marker and fail_marker in script:
            return {"status": "failure", "error": "boom", "stdout": "",
                    "state": state, "render_updated": False}
        state["timeline"] = state["timeline"] + [
            {"index": len(state["timeline"]), "name": "F",
             "entity_type": "ExtrudeFeature"}]
        return {"status": "success", "stdout": "ok", "state": state,
                "render_updated": False}

    def revert(marker, params, design_name=""):
        REVERTS.append((marker, list(params)))
        state["timeline"] = state["timeline"][:marker]
        return {"status": "success", "stdout": "", "error": None,
                "state": state, "render_updated": False}

    old_v, old_s, old_g, old_r = (pipeline.call_vision_model,
                                  pipeline.run_script_in_fusion,
                                  pipeline.get_fusion_state,
                                  pipeline.revert_design_to)
    pipeline.call_vision_model = vision
    pipeline.run_script_in_fusion = run
    pipeline.revert_design_to = revert
    pipeline.get_fusion_state = lambda: {"state": state, "render_updated": False}
    try:
        ctx = pipeline.PipelineContext(brief="a mug")
        ctx.requirements = {"part": "mug", "process": "3d_print"}
        ctx.plan = {"parameters": params or [],
                    "design_intent": {"archetype": "Mug"},
                    "steps": ["1. [fillet_edges] x", "2. [chamfer_edges] y",
                              "3. [hole] z"]}
        ctx.materials_plan = {"material": "PLA Plastic",
                              "process": "3d_print", "rationale": "printed"}
        ctx.build_scope = scope
        ctx.refresh_state()
        phase = "materials" if agent == "scriptBuilderAgent" else "geometry"
        out = pipeline.run_builder(
            agent, ctx, phase, None,
            lambda *a: LOGGED.append(a), max_steps=max_steps)
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state, pipeline.revert_design_to) = (
            old_v, old_s, old_g, old_r)
    LAST_STATE.clear()
    LAST_STATE.update(state)
    global LAST_CTX
    LAST_CTX = ctx
    return out, scripts, prompts


_batched, _bs, _bp = _drive([{"tool": "run_actions",
                              "actions": [_A1, _A2, _A3]}, _DONE])
check("a three-action batch really ran three scripts",
      _batched.ended == "done" and len(_bs) == 3,
      f"ended={_batched.ended}, {len(_bs)} script(s)")
check("  ...in ORDER", len(_bs) == 3 and "filletFeatures" in _bs[0]
      and "chamferFeatures" in _bs[1])
# THE RENDER WAS MOST OF EVERY FUSION STEP: four camera moves and ~7 s after
# each successful script (20261008_181909's add-in log), and every render but
# the last in a batch was overwritten before anything read it.
check("  ...and only the LAST of them asked Fusion for a render",
      RENDERED == [False, False, True], f"{RENDERED}")
check("  ...and rendering is back on once the batch is over", llm.rendering())

_one, _os, _op = _drive([{"tool": "run_action", **_A1},
                         {"tool": "run_action", **_A2},
                         {"tool": "run_action", **_A3}, _DONE])
check("one at a time sends the same three scripts",
      _one.ended == "done" and len(_os) == 3, f"{len(_os)} script(s)")
check("  ...and a single action is always rendered",
      RENDERED == [True, True, True], f"{RENDERED}")
check("  ...and THAT is the saving: fewer model calls for the same work",
      len(_bp) < len(_op), f"batched {len(_bp)} calls vs {len(_op)}")

# THE BUDGET. Counting turns instead of scripts silently multiplies
# MAX_PHASE_BUILDER_STEPS by MAX_ACTIONS_PER_TURN — a batching builder would
# get five times the Fusion work the phase was ever allowed.
_cap, _cs, _cp = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                         {"tool": "run_actions", "actions": [_A1]}, _DONE],
                        max_steps=3)
check("a batch spends the phase budget per SCRIPT, not per turn",
      len(_cs) == 3 and _cap.ended == "cap",
      f"{len(_cs)} script(s), ended={_cap.ended}")
check("  ...so the batching builder gets no more Fusion work than before",
      len(_cp) == 1, f"{len(_cp)} model call(s) — the cap should end the loop")

# Stopping. Every template checks its own outcome and raises, so the batch has
# an honest place to stop; what must not happen is the rest running anyway.
_fail, _fs, _fp = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                          _DONE], fail_marker="chamferFeatures")
check("a batch stops at the first action that failed",
      len(_fs) == 2, f"{len(_fs)} script(s) — the third must not run")
# A BATCH IS ALL OR NOTHING. It used to keep the work before the failure, and
# the builder's next turn cleaned it up with delete_bodies and resent the
# batch: four times in 20261008_181909, each leaving dead features behind.
check("  ...and rolls back the action that succeeded before it",
      REVERTS == [(1, [])], f"{REVERTS}")
check("  ...to exactly where the design stood before the batch",
      len(LAST_STATE.get("timeline") or []) == 1, LAST_STATE.get("timeline"))
_next = _fp[1] if len(_fp) > 1 else ""
check("  ...and the next prompt says the earlier action is NOT in the design",
      "Result:  UNDONE" in _next and "It is NOT in the design" in _next,
      _next[-1500:])
check("  ...and the failed step reports the design AFTER the undo",
      "Batch:   the 1 action(s)" in _next
      and "1 timeline feature(s)" in _next.split("[action 2 of 3")[-1],
      _next[-1500:])
check("  ...and to resend the whole batch",
      "Resend the WHOLE batch" in _next, _next[-1500:])
check("  ...and an undone action does not tick its plan step as built",
      pipeline._claimed_plan_steps([{"tool": "run_script", "plan_step": 1,
                                     "status": "undone"}]) == {1: False})
check("  ...nor separate two failures: nothing was built between them",
      pipeline._stall_reason([
          {"tool": "run_script", "status": "failure", "error": f"e{i}"}
          if i % 2 else {"tool": "run_script", "status": "undone"}
          for i in range(2 * pipeline.STALL_CONSECUTIVE_FAILURES)]) != "")

# ── a slip whose meaning is certain is repaired, not refused ───────────────
# Every one of these was a refusal in the record, and each refusal is a model
# call spent being told a spelling.
_n = fusion_actions.normalise_args
_rod = {"body_name": "P", "axis": "X", "diameter_mm": 4, "start_x_mm": 0,
        "start_y_mm": 0, "start_z_mm": 0, "length_mm": 5, "operation": "Cut"}
check("`diameter_mm` is `dia_mm`, and an enum in the wrong case is folded",
      _n(fusion_actions.get("rod"), _rod) == {
          **{k: v for k, v in _rod.items() if k != "diameter_mm"},
          "dia_mm": 4, "axis": "x", "operation": "cut"},
      _n(fusion_actions.get("rod"), _rod))
check("`body_name` on delete_bodies is a list of one `body_names`",
      _n(fusion_actions.get("delete_bodies"), {"body_name": "A"})
      == {"body_names": ["A"]})
check("a yes/no slot takes a boolean or its spelling",
      _n(fusion_actions.get("face_pocket"), {"through": "False"})["through"]
      == "no" and _n(fusion_actions.get("face_pocket"),
                     {"through": True})["through"] == "yes")
check("`center_z_mm` on a block is the base that centre implies",
      _n(fusion_actions.get("extrude_rectangle"),
         {"height_mm": 4, "center_z_mm": 12}) == {"height_mm": 4,
                                                  "base_z_mm": 10.0})
check("`radius_mm` on a polygon is its across-CORNERS size",
      _n(fusion_actions.get("extrude_polygon"),
         {"radius_mm": 3, "side_count": 6})
      == {"across_mm": 6.0, "measured_across": "corners", "sides": 6})
# 20261011_041913: the plan, the intent and the spec all said face='-Y', and
# face_pocket refused it for not being one of top/bottom/front/back/left/right.
_fp = fusion_actions.get("face_pocket")
for _axis, _word in (("-Y", "front"), ("+Y", "back"), ("+X", "right"),
                     ("-x", "left"), ("+Z", "top"), ("-Z face", "bottom"),
                     ("Y-", "front")):
    check(f"a face named by its axis, {_axis!r}, is the face {_word!r}",
          _n(_fp, {"face": _axis})["face"] == _word)
check("a face word that is neither a face nor an axis is left to refuse",
      _n(_fp, {"face": "sideways"})["face"] == "sideways"
      and _n(_fp, {"face": "y"})["face"] == "y")
# The mapping must be the one the action turns a word back into, on both
# backends: front looks along -Y in the template and in the kernel's ops.
import pathlib as _pathlib  # noqa: E402
import re as _re_axes  # noqa: E402
for _where, _src in (("the Fusion template", _fp.template),
                     ("the kernel", (_pathlib.Path(__file__).resolve().parents[1]
                                     / "kernel/athena_kernel/ops.py").read_text())):
    for _axis, _word in fusion_actions.FACE_BY_AXIS.items():
        _vec = _re_axes.search(rf'"{_word}":\s*\(([^)]*)\)', _src)
        _comp = [float(v) for v in _vec.group(1).split(",")] if _vec else []
        _i = "xyz".index(_axis[1])
        check(f"{_axis} is {_word} in {_where}",
              len(_comp) == 3 and _comp[_i] == (1.0 if _axis[0] == "+" else -1.0),
              _comp)
check("a slot given TWICE, once by alias, is left for render to refuse",
      "diameter_mm" in _n(fusion_actions.get("rod"),
                          {"diameter_mm": 4, "dia_mm": 5}))
check("a centre given as a NAME is not guessed at",
      "center_z_mm" in _n(fusion_actions.get("extrude_rectangle"),
                          {"height_mm": 4, "center_z_mm": "h"}))
check("`combine` given the names other actions use is read as its own",
      _n(fusion_actions.get("combine"), {"body_name": "Base",
                                         "tool_body_name": "Lip",
                                         "operation": "join"})
      == {"target_body": "Base", "tool_body": "Lip", "operation": "join"})
check("  ...while every action that HAS `body_name` keeps it",
      _n(fusion_actions.get("hole"), {"body_name": "B", "dia_mm": 3})
      == {"body_name": "B", "dia_mm": 3})
check("`base_mm` is `base_z_mm`",
      _n(fusion_actions.get("extrude_rectangle"), {"base_mm": 3})
      == {"base_z_mm": 3})
check("a ZERO corner radius on an action with no corners to round is dropped",
      _n(fusion_actions.get("slot_cut"), {"body_name": "L", "corner_r_mm": 0})
      == {"body_name": "L"})
check("  ...a real one is left for render to refuse — it asked for something",
      "corner_r_mm" in _n(fusion_actions.get("slot_cut"),
                          {"body_name": "L", "corner_r_mm": 2}))
check("  ...and an action that HAS the slot keeps its zero",
      _n(fusion_actions.get("extrude_rectangle"), {"corner_r_mm": 0})
      == {"corner_r_mm": 0})
check("a Z centre on a hole that goes straight through along Z is dropped",
      _n(fusion_actions.get("hole"), {"body_name": "Lid", "center_x_mm": 5,
                                      "center_y_mm": 5, "center_z_mm": 21,
                                      "dia_mm": 3.2})
      == {"body_name": "Lid", "center_x_mm": 5, "center_y_mm": 5, "dia_mm": 3.2})
check("every alias lands on a slot some action really has",
      all(any(new in {sl.name for sl in fusion_actions.get(i).slots}
              for i in fusion_actions.ids())
          for new in fusion_actions.SLOT_ALIASES.values()))
_sp, _ss, _spr = _drive([{"tool": "run_action", "action": "hole",
                          "args": {"body": "Cup", "center_x_mm": 0,
                                   "center_y_mm": 0, "diameter_mm": 6}},
                         _DONE])
check("through the real builder, a misspelt call reaches Fusion first time",
      len(_ss) == 1 and "mm(6.0 / 2.0)" in _ss[0], f"{len(_ss)} script(s)")

# ── a pocket that removed nothing says what is under it ──────────────────────
# The kernel's half (`ops._pocket_miss`) is executed in test_kernel; this half
# runs only inside Fusion, where it was verified live on 2026-10-09 against
# the 20261008_181909 rim (same sentence, same 1.70 mm). What is pinned here is
# what that live run found: Fusion's measureMinimumDistance measures a flat
# face as its unbounded PLANE and answered 0 mm from a point over the cavity,
# so the nearest point is found on the face's edges instead.
_fp_src = fusion_actions.render(fusion_actions.get("face_pocket"), {
    "body_name": "Base", "face": "top", "center_x_mm": 41.75,
    "center_y_mm": 25.65, "center_z_mm": 22.9, "length_mm": 3.2,
    "depth_mm": 4, "shape": "round", "through": "no"})
check("face_pocket's 'removed nothing' is diagnosed, not a bare sentence",
      "raise ValueError(_pocket_miss())" in _fp_src
      and "no position on " in _fp_src and "fits centred at" in _fp_src)
check("  ...and finds the nearest material on the face's EDGES, not its plane",
      not any("measureMinimumDistance" in line.split("#")[0]
              for line in _fp_src.splitlines())
      and "face_obj.edges" in _fp_src)
check("  ...and the rendered template still parses and passes preflight",
      llm.check_script(_fp_src) is None)

# ── rewind: go back to before a plan step instead of deleting and rebuilding ─
# 20261008_091621 fixed an early mistake by deleting every body and rebuilding
# on top, five times: 78 timeline features and 23 sketches for a two-body
# part. A rewind DELETES the features from that step on.
_rw, _rws, _rwp = _drive([{"tool": "run_actions", "actions": [
    {**_A1, "plan_step": 1}, {**_A2, "plan_step": 2}, {**_A3, "plan_step": 3}]},
    {"tool": "rewind", "plan_step": 2}, {"tool": "get_state"}, _DONE])
check("a rewind reverts to where the design stood before that plan step",
      REVERTS == [(2, [])], f"{REVERTS}")
check("  ...so the step and everything after it are gone from the timeline",
      len(LAST_STATE.get("timeline") or []) == 2, LAST_STATE.get("timeline"))
_after_rw = _rwp[2] if len(_rwp) > 2 else ""
check("  ...and the builder is told so",
      "Rewound to just before plan step 2" in _after_rw, _after_rw[-1200:])
check("  ...and the rewound actions are marked undone, not built",
      _after_rw.count("Result:  UNDONE") == 2, _after_rw[-2500:])
check("  ...and the state it is shown is stamped as after the rewind",
      "AFTER your step 4 rewind" in _after_rw, _after_rw[-2500:])

_rn, _rns, _rnp = _drive([{"tool": "rewind", "plan_step": 2}, _DONE])
check("a rewind to a step nothing has built is refused, with no revert",
      REVERTS == [] and len(_rnp) > 1
      and "no record of plan step 2" in _rnp[1]
      and "none yet" in _rnp[1], f"{REVERTS} {_rnp[1][-600:] if len(_rnp) > 1 else ''}")
check("rewind is a tool the geometry builder has",
      pipeline.AGENT_TOOL_SPECS["geometryAgent"].get("rewind") == {"plan_step": int})

# A REWIND THAT EMPTIES THE DESIGN IS REFUSED ONCE. 2026-10-10: a builder
# rewound to before plan step 1 to move two screw holes, deleted every body,
# and stalled with nothing left.
_UP = {"action": "user_parameters", "args": {"names": "h", "values_mm": "5"}}
_three = {"tool": "run_actions", "actions": [
    {**_UP, "plan_step": 1}, {**_A1, "plan_step": 2}, {**_A2, "plan_step": 3}]}
_w, _ws, _wp = _drive([_three, {"tool": "rewind", "plan_step": 1}, _DONE],
                      bodies=[{"name": "Cup"}])
check("a rewind that would leave no body is refused the first time",
      REVERTS == [] and len(_wp) > 2 and "REFUSED ONCE" in _wp[2]
      and "deletes EVERY body" in _wp[2], (REVERTS, _wp[2][-800:] if len(_wp) > 2 else ""))
_w2, _ws2, _wp2 = _drive([_three, {"tool": "rewind", "plan_step": 1},
                          {"tool": "rewind", "plan_step": 1}, _DONE],
                         bodies=[{"name": "Cup"}])
check("  ...and honoured when the builder asks again",
      len(REVERTS) == 1, REVERTS)
_w3, _ws3, _wp3 = _drive([_three, {"tool": "rewind", "plan_step": 3}, _DONE],
                         bodies=[{"name": "Cup"}])
check("a rewind that keeps geometry behind it runs at once",
      len(REVERTS) == 1 and "REFUSED" not in (_wp3[2] if len(_wp3) > 2 else ""),
      REVERTS)
_w4, _ws4, _wp4 = _drive([_three, {"tool": "rewind", "plan_step": 2}, _DONE],
                         bodies=[{"name": "Cup"}])
check("  ...but going back past the first GEOMETRY, leaving only parameters, "
      "is a wipe too",
      REVERTS == [] and "REFUSED ONCE" in (_wp4[2] if len(_wp4) > 2 else ""))

_ctx_rw = pipeline.PipelineContext(brief="x")
_ctx_rw.rewind_points = {1: (0, [], 0), 2: (0, ["h"], 1), 3: (5, ["h"], 2)}
_ctx_rw.recipe = [{"seq": 0, "action": "user_parameters"},
                  {"seq": 1, "action": "extrude_rectangle"},
                  {"seq": 2, "action": "shell_body"}]
pipeline._forget_from(_ctx_rw, 1)
# BY SEQUENCE, NOT TIMELINE POSITION: [user_parameters] adds no feature, so it
# shares position 0 with the block after it, and forgetting by position
# dropped the parameters step along with the batch that followed it.
check("a revert forgets every action recorded from that point on",
      _ctx_rw.rewind_points == {1: (0, [], 0)}
      and [e["seq"] for e in _ctx_rw.recipe] == [0], (_ctx_rw.rewind_points,
                                                     _ctx_rw.recipe))

# THE RECIPE keeps what the builder WROTE, names and all: it is replayed with
# the parameters re-read, so a slot resolved to its number here would rebuild
# the old size on every replay.
_rc, _rcs, _rcp = _drive([{"tool": "run_actions", "actions": [
    {"action": "fillet_edges", "plan_step": 1,
     "args": {"body_name": "Cup", "radius_mm": "fillet_r"}},
    {**_A2, "plan_step": 2}]}, _DONE],
    params=[{"name": "fillet_r", "value_mm": 2.0}])
check("every action that stuck is in the recipe, in order",
      [e["action"] for e in LAST_CTX.recipe] == ["fillet_edges", "chamfer_edges"],
      LAST_CTX.recipe)
check("  ...with the slot as the builder wrote it, not its value",
      LAST_CTX.recipe and LAST_CTX.recipe[0]["args"]["radius_mm"] == "fillet_r",
      LAST_CTX.recipe[:1])
check("  ...and where the timeline stood before it",
      [e["timeline_before"] for e in LAST_CTX.recipe] == [1, 2],
      [e["timeline_before"] for e in LAST_CTX.recipe])
# CHANGES.md: an amendment keeps the entries of the steps it does not touch
# and replays them, so each entry has to say which plan step it built.
check("  ...and which plan step each one built",
      [e["plan_step"] for e in LAST_CTX.recipe] == [1, 2],
      [e.get("plan_step") for e in LAST_CTX.recipe])
# AN AMENDMENT'S BUILD (CHANGES.md) makes only its own steps. The others are
# the part as built or the harness's to replay, and building one again would
# put a second copy of it on the part.
_sc, _scs, _scp = _drive([{"tool": "run_action", **_A2, "plan_step": 1},
                          {"tool": "run_action", **_A2, "plan_step": 2},
                          _DONE], scope={2})
check("an amendment's builder labelling a step outside the change is refused, "
      "and nothing runs", len(_scs) == 1 and "not part of this change" in _scp[1],
      (len(_scs), _scp[1][-1500:] if len(_scp) > 1 else ""))
check("  ...the build ends by itself once the change's step is built: no `done` call",
      len(_scp) == 2 and _sc.ended == "done", (len(_scp), _sc.ended))
check("  ...the builder is shown the other steps as kept, [=]",
      "[=] 1." in _scp[0] and "[=] 3." in _scp[0] and "[ ] 2." in _scp[0]
      and "THIS BUILD IS A CHANGE" in _scp[0], _scp[0][-2500:])
_su, _sus, _sup = _drive([{"tool": "run_action", **_A3}, _DONE], scope={2})
check("  ...an unlabelled action in a one-step change is credited to that step",
      [e["plan_step"] for e in LAST_CTX.recipe] == [2] and _su.ended == "done",
      [e.get("plan_step") for e in LAST_CTX.recipe])
check("  ...and an ordinary build still resets the recipe and ignores scope",
      _drive([{"tool": "run_action", **_A2, "plan_step": 1}, _DONE])[0].ended == "done")

_rf, _rfs, _rfp = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                          _DONE], fail_marker="chamferFeatures")
check("a batch that was rolled back leaves nothing in the recipe",
      LAST_CTX.recipe == [], LAST_CTX.recipe)

_first, _f1s, _f1p = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                             _DONE], fail_marker="filletFeatures")
check("a batch whose FIRST action failed needs no revert: nothing else ran",
      len(_f1s) == 1 and REVERTS == [], f"{len(_f1s)} script(s), {REVERTS}")

# Rendering is pure templating over the slots, so it cannot depend on an
# earlier action having run — which means a bad slot can be caught before
# Fusion is touched at all. Recording "action 3 was wrong" AFTER 1 and 2 had
# executed would also put the steps in an order that reads backwards.
_bad, _ds, _dp = _drive([{"tool": "run_actions", "actions": [
    _A1, {"action": "fillet_edges", "args": {"body_name": "Cup",
                                             "radius_mm": -5}}]}, _DONE])
check("one un-renderable action runs NOTHING in the batch",
      len(_ds) == 0, f"{len(_ds)} script(s) reached Fusion")

_ghost, _gs, _gp = _drive([{"tool": "run_actions", "actions": [
    _A1, {"action": "nosuchaction", "args": {}}]}, _DONE])
check("  ...and so does an action id that does not exist", len(_gs) == 0)

for _label, _actions in (
        ("an empty list", []),
        ("an entry that is not an object", [_A1, "fillet_edges"]),
        ("an entry naming no action", [{"args": {}}]),
        ("args that are not an object", [{"action": "fillet_edges",
                                          "args": [1, 2]}])):
    _o, _s, _p = _drive([{"tool": "run_actions", "actions": _actions}, _DONE])
    check(f"a batch with {_label} is refused before Fusion", len(_s) == 0,
          f"{len(_s)} script(s) reached Fusion")

# TOO MANY IS RUN AS FAR AS THE CAP, AND SAID SO. It used to be refused whole,
# and 20261002_145745 spent three model calls, minutes each, being told to
# send the first five — which is what it then sent.
# Two past whatever the cap is, so this holds when the cap moves.
_CAP = pipeline.MAX_ACTIONS_PER_TURN
_many = ([_A1, _A2, _A3] * (_CAP // 3 + 2))[:_CAP + 2]
_unsent = ", ".join(a["action"] for a in _many[_CAP:])
_ov, _ovs, _ovp = _drive([{"tool": "run_actions", "actions": _many},
                          {"tool": "get_state"}, _DONE], max_steps=_CAP + 7)
check("a batch longer than the cap runs its first MAX_ACTIONS_PER_TURN",
      len(_ovs) == pipeline.MAX_ACTIONS_PER_TURN, f"{len(_ovs)} script(s)")
check("  ...and the next prompt NAMES the ones that were not run",
      len(_ovp) > 1 and "NOT RUN" in _ovp[1]
      and f"{_unsent}; send those next" in _ovp[1],
      _ovp[1][-900:] if len(_ovp) > 1 else "")
check("  ...and each of them still spent one of the phase's steps",
      _ov.scripts_run == pipeline.MAX_ACTIONS_PER_TURN)

# "you are told exactly which one failed" is a PROMISE the geometryAgent prompt
# makes about this tool, and without a position on each step it is not kept:
# every element records an ordinary `run_script` step carrying the TURN's
# thought, so a batch that stopped at element 2 of 3 reads in the history
# exactly like one that ran all three and had the last one fail.
# Read off the prompt the NEXT call actually receives, which is the only place
# it has to be true — the step dicts alone would pass with the history renderer
# never showing a thought at all.
_pos, _ps, _pp = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                         {"tool": "get_state"}, _DONE],
                        fail_marker="chamferFeatures")
check("a batch that stopped really stopped", len(_ps) == 2, f"{len(_ps)}")
_next_prompt = _pp[1] if len(_pp) > 1 else ""
check("  ...and the next prompt names each element's position in the batch",
      "[action 1 of 3: fillet_edges]" in _next_prompt
      and "[action 2 of 3: chamfer_edges]" in _next_prompt,
      "the builder cannot tell a stopped batch from a completed one")
check("  ...and never mentions the element that was not attempted",
      "[action 3 of 3" not in _next_prompt,
      "element 3 never ran, so claiming it did would be worse than silence")

# ADOPTION is counted off the steps, and it is what the ledger reads: how much
# of a build went through the catalog rather than through hand-written Fusion
# code, and whether the builder batched at all. Both savings this system has
# arrive only with marked plans, so the record has to be able to say whether
# that happened — and `_record_outcome` is the only place that can count it.
_adopt, _as, _ap = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                           {"tool": "run_action", **_A1},
                           _DONE])
check("every executed action is counted, batched or not",
      _adopt.actions_run == 4, f"{_adopt.actions_run} of 4")
check("  ...and every script sent was one of those actions",
      _adopt.scripts_run == 4, f"{_adopt.scripts_run} scripts for 4 actions")
check("  ...and a batch counts as ONE turn, not one per element",
      _adopt.batched_turns == 1, f"{_adopt.batched_turns}")

# THE RUN LOG IS THIS PROJECT'S PRIMARY DEBUGGING TOOL, and a slot failure is
# diagnosed from exactly two things: what the agent was trying to do and what
# it actually sent. Lifting the render out of the loop dropped both — the
# single-action path used to log its whole decision and the helper logged only
# the id — so a rejected batch left a log entry naming an action and nothing
# about the arguments that were wrong.
_bad2, _bs2, _bp2 = _drive([{"tool": "run_actions", "actions": [
    {"action": "fillet_edges",
     "args": {"body_name": "Cup", "radius_mm": -5}}]}, _DONE])
_render_log = [entry for entry in LOGGED
               if isinstance(entry[1], dict)
               and entry[1].get("action") == "fillet_edges"]
check("a rejected action is logged with the ARGS that were rejected",
      bool(_render_log) and _render_log[0][1].get("args") == {
          "body_name": "Cup", "radius_mm": -5},
      f"{[e[1] for e in _render_log][:1]}")
check("  ...and with the thought that asked for it",
      bool(_render_log) and _render_log[0][1].get("thought") == "t",
      "the log entry cannot say what the agent was trying to do")

# REFUSED RATHER THAN TRUNCATED. Running the first two of a three-action batch
# and saying nothing builds a part the agent never asked for, which is the
# silent-wrong-success shape this codebase keeps paying for.
_short, _ss, _sp = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]},
                           _DONE], max_steps=2)
check("a batch longer than the remaining budget is refused, not truncated",
      len(_ss) == 0, f"{len(_ss)} script(s) — a partial batch is a wrong part")

section("a script whose only fault is how the text was WRAPPED")
# `llm.normalise_script` is unit-tested in test_preflight; every one of those
# checks passes with the CALL deleted from `run_builder`, which is the trap
# this file already records for the settled-row chip at `_settle` and for
# `format_history`. So this drives the REAL builder and asserts on the text
# that actually reached Fusion. Driven through materialsAgent, which still
# writes scripts — the geometry builder is actions-only.
#
# 20260905_205055 step 27 sent a whole correct script whose newlines were
# still the two characters `\n`; step 18 sent one indented from its second
# line on. Both were rejected outright, at the 50-1000 s a call this endpoint
# measures, for how the text was wrapped rather than for what it said.
_ESCAPED_STEP = {
    "tool": "run_script",
    "script": ("\\nbody = root.bRepBodies.itemByName('Cup')"
               "\\nprint(body.name)"),
}
_esc_out, _esc_scripts, _ = _drive([_ESCAPED_STEP, _DONE],
                                  agent="scriptBuilderAgent")
check("the builder's escaped script reaches Fusion repaired, not rejected",
      _esc_out.ended == "done" and len(_esc_scripts) == 1,
      f"ended={_esc_out.ended}, {len(_esc_scripts)} script(s) sent")
check("  ...and what Fusion ran is real newlines, not the characters \\n",
      bool(_esc_scripts) and "\n" in _esc_scripts[0]
      and "\\n" not in _esc_scripts[0],
      repr(_esc_scripts[0][:60]) if _esc_scripts else "(nothing sent)")

_INDENTED_STEP = {
    "tool": "run_script",
    "script": ("body = root.bRepBodies.itemByName('Cup')\n"
               "  print(body.name)\n"),
}
_ind_out, _ind_scripts, _ = _drive([_INDENTED_STEP, _DONE],
                                  agent="scriptBuilderAgent")
check("so does one indented from its second line on",
      _ind_out.ended == "done" and len(_ind_scripts) == 1,
      f"ended={_ind_out.ended}, {len(_ind_scripts)} script(s) sent")

# THE GUARD, driven through the same call site: a script that is genuinely
# wrong must still be rejected precisely rather than guessed at, or this has
# become the silent rewrite it is careful not to be.
_BROKEN_STEP = {"tool": "run_script", "script": "if True\n    print(1)\n"}
_brk_out, _brk_scripts, _ = _drive([_BROKEN_STEP, _DONE],
                                  agent="scriptBuilderAgent")
check("a genuinely broken script is still never sent",
      len(_brk_scripts) == 0, f"{len(_brk_scripts)} script(s) sent")


section("groove turns a RING, and must never divide the body")

_groove_cut = _safe_render("groove")
_groove_raise = fusion_actions.render(
    fusion_actions.get("groove"),
    {**SAMPLE["groove"], "operation": "raise"})
_gtree = ast.parse(_groove_cut)

# center_z_mm is `coord`, not `mm`. A collar ring sits at the foot, so z=0 is an
# ordinary height — and kind `mm` refuses anything <= 0, which would make the
# commonest ring in the catalog unexpressible. Behavioural, not a source grep:
# this fails the moment the slot kind is changed back.
try:
    fusion_actions.render(fusion_actions.get("groove"),
                          {**SAMPLE["groove"], "center_z_mm": 0})
    _zero_ok = True
except Exception as exc:          # noqa: BLE001 - the failure IS the result
    _zero_ok = f"refused z=0: {exc}"
check("a ring at z=0 renders — center_z_mm is a signed coordinate",
      _zero_ok is True, "" if _zero_ok is True else str(_zero_ok))

# Same assertion the REVOLVE recipe carries, one action over: on xZ sketch-Y
# runs DOWNWARD, so every y is negative-or-zero. A positive y hangs the ring
# below the origin, which is invisible on a plain cylinder and destructive the
# moment anything stacks on it.
_gpoly = next(n for n in ast.walk(_gtree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "poly")
_gys = [e.elts[1] for e in _gpoly.args[1].elts]
check("every poly() y is negative or zero — sketch-Y runs downward",
      all(isinstance(y, ast.UnaryOp) and isinstance(y.op, ast.USub)
          or (isinstance(y, ast.Constant) and y.value == 0) for y in _gys),
      f"y-values: {[ast.dump(y) for y in _gys]}")

# The load-bearing guard. A groove deeper than the wall SEVERS a shelled vessel
# into two loose rings, and the volume drop that comes with it looks entirely
# healthy — `after < before` passes it. That is the shell bug's own signature
# arriving through a different action, so the count is what must be checked.
_count_ifs = [n for n in ast.walk(_gtree)
              if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
              and {"bodies_after", "bodies_before"} <=
              {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}]
check("the body COUNT is compared, not just the volume",
      len(_count_ifs) == 1, f"{len(_count_ifs)} body-count guard(s)")
check("  ...and it raises rather than printing a warning",
      bool(_count_ifs) and any(isinstance(n, ast.Raise)
                               for n in ast.walk(_count_ifs[0])))

# Ordering is not cosmetic: once the body is severed, `body` names one of the
# fragments, so physicalProperties no longer describes the thing that was
# measured before the cut. Read it after the count guard has already raised.
_after_reads = [n.lineno for n in ast.walk(_gtree)
                if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "after"
                        for t in n.targets)]
check("  ...and it is checked BEFORE the post-cut volume is read",
      bool(_count_ifs) and bool(_after_reads)
      and _count_ifs[0].lineno < min(_after_reads),
      f"count guard line {_count_ifs[0].lineno if _count_ifs else '?'}, "
      f"volume read line {min(_after_reads) if _after_reads else '?'}")

# The operation slot has to actually reach the code. Rendering both and finding
# them identical is what catches a template that hardcoded one branch.
check("cut and raise render different code — the operation slot is read",
      _groove_cut != _groove_raise)
check("a raised band asserts the volume went UP, not merely that it moved",
      "op == \"raise\" and after <= before" in _groove_raise
      or "op == 'raise' and after <= before" in _groove_raise,
      "a raise that added nothing must not report success")

section("revolve_curved_profile builds a CURVE, and proves it is not straight")

_curved = _safe_render("revolve_curved_profile")
_ctree = ast.parse(_curved)


def _render_curved(**kw):
    args = {**SAMPLE["revolve_curved_profile"], **kw}
    return fusion_actions.render(
        fusion_actions.get("revolve_curved_profile"), args)


def _run_headless(**kw):
    """Exec the rendered code with NO root/adsk/p3d in scope.

    A guard that fires must raise before it can touch Fusion; a guard that does
    not fire falls through to the first live reference and dies on NameError.
    That difference is what tells a working guard from a decorative one, and it
    needs no Fusion at all — the same technique CLAUDE.md records for the
    `combine` same-name check, which read correctly and could never fire.
    """
    try:
        exec(compile(_render_curved(**kw), "<curved>", "exec"), {})
    except ValueError as exc:
        return ("guard", str(exc))
    except NameError:
        return ("reached-fusion", "")
    except Exception as exc:                     # noqa: BLE001
        return (type(exc).__name__, str(exc))
    return ("no-raise", "")

# bulge_mm is `coord`, not `mm`. A waist IS a negative bulge, so under kind
# `mm` — which refuses anything <= 0 — half the shapes this action exists for
# could not be asked for at all. Behavioural: this fails if the kind reverts.
try:
    _render_curved(bulge_mm=-9)
    _neg_ok = True
except Exception as exc:                         # noqa: BLE001
    _neg_ok = f"refused a negative bulge: {exc}"
check("a NEGATIVE bulge renders — a waist is expressible",
      _neg_ok is True, "" if _neg_ok is True else str(_neg_ok))

# poly() chains straight LINES. If it could draw this there would be no reason
# for the action to exist, so the arc call is the thing to assert on.
_calls = {n.func.attr for n in ast.walk(_ctree)
          if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
check("the silhouette is an ARC, not a poly() chain",
      "addByThreePoints" in _calls and not any(
          isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
          and n.func.id == "poly" for n in ast.walk(_ctree)),
      f"calls: {sorted(_calls)[:6]}")

# Same rule the REVOLVE recipe states in capitals: on xZ sketch-Y runs DOWNWARD,
# so every sketch y is negative or zero. A positive y hangs the body below the
# origin — invisible on a plain cylinder, destructive once anything stacks on it.
_ys = [n.args[1] for n in ast.walk(_ctree)
       if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
       and n.func.id == "p3d" and len(n.args) == 2]
check("every p3d() y is negative or zero — the body stands up from z=0",
      len(_ys) >= 4 and all(
          isinstance(y, ast.UnaryOp) and isinstance(y.op, ast.USub)
          or (isinstance(y, ast.Constant) and y.value == 0)
          or (isinstance(y, ast.BinOp) and isinstance(y.left, ast.UnaryOp))
          for y in _ys),
      f"{len(_ys)} p3d y-values: {[ast.dump(y)[:40] for y in _ys]}")

# A degenerate bulge is three collinear points. Fusion either refuses it or
# quietly builds the straight frustum revolve_profile already builds — and a
# straight body from the CURVED action is the failure nothing downstream sees.
_kind, _msg = _run_headless(bulge_mm=0.05)
check("a bulge too small to curve anything is refused before Fusion",
      _kind == "guard" and "collinear" in _msg, f"{_kind}: {_msg[:70]}")
_kind, _msg = _run_headless(bulge_mm=-40, rim_dia_mm=66, foot_dia_mm=62)
check("a waist that crosses the axis is refused before Fusion",
      _kind == "guard" and "axis" in _msg, f"{_kind}: {_msg[:70]}")
check("  ...while a real bulge is NOT refused — the guards are not blanket",
      _run_headless(bulge_mm=14)[0] == "reached-fusion")

# The outcome assertion. A curve that came out straight builds cleanly, has the
# right bounding box, and lands bbox_fill on the frustum value — every measured
# check downstream passes it. Comparing against the analytic frustum is the only
# thing that can see it, and the SIGN is what catches a mirrored profile.
# Structural, NOT a name lookup. Asserting merely that `delta` and `frustum`
# appear somewhere passed with this guard disabled outright — the names survive
# in the assignments and the print. What has to exist is a branch that TESTS
# them and RAISES.
_straight_guard = [
    n for n in ast.walk(_ctree)
    if isinstance(n, ast.If)
    and {"delta", "frustum"} <= {d.id for d in ast.walk(n.test)
                                 if isinstance(d, ast.Name)}
    and any(isinstance(r, ast.Raise) for r in ast.walk(n))]
check("a silhouette that came out STRAIGHT is caught against the frustum",
      len(_straight_guard) == 1,
      f"{len(_straight_guard)} guard(s) testing delta against frustum")
check("  ...and the sign of the difference must match the sign of the bulge",
      any(isinstance(n, ast.Compare)
          and "delta" in {d.id for d in ast.walk(n) if isinstance(d, ast.Name)}
          and "bulge" in {d.id for d in ast.walk(n) if isinstance(d, ast.Name)}
          for n in ast.walk(_ctree)),
      "an outward bulge that removed volume means a mirrored profile")
check("arc and spline render different code — profile_kind is read",
      _render_curved(profile_kind="arc") != _render_curved(profile_kind="spline"))


section("the three actions that reported success while building the wrong part")

# Every case here is from run 20260820_183022, a mug whose handle hung off the
# side, whose rim carried four notches, and whose corners were square. All three
# steps reported SUCCESS. The run's own step 14 printed "Handle edges: 0".


class _HandleRun:
    """One execution of the rendered sweep_handle template, and what came out.

    The template opens by looking the body up, so exec-ing with an empty
    namespace dies on `root` before any arithmetic runs and cannot tell a
    firing guard from a missing one. This fake goes ALL the way through — the
    arc, the sweep, the body count, the lumps, the volumes — so the assertions
    below are about the geometry the action actually produces rather than
    about the shape of its source. That distinction is the one this suite
    keeps paying for: a check against the source text of a template passes
    with the bug put straight back, and only running it proves anything.
    """

    def __init__(self, arc, printed, error):
        self.arc, self.printed, self.error = arc, printed, error

    @property
    def ok(self):
        return self.error is None

    def end_radius(self, which):
        """How far from the axis an END of the path sits, in mm.

        `which` is "lower" or "upper". The arc is sketched on xZ where
        sketch-Y runs downward, so the lower end is the one whose sketch-Y is
        least negative.
        """
        if len(self.arc) != 3:
            return None
        low, _mid, high = sorted(self.arc, key=lambda p: -p[1])
        return (low if which == "lower" else high)[0]


class _Stub:
    """Answers any attribute or call with another stub. Fusion, minus Fusion."""

    def __getattr__(self, name):
        made = _Stub()
        setattr(self, name, made)
        return made

    def __call__(self, *a, **k):
        return _Stub()


def _run_handle(r_actual_mm=42.5, lumps=1, bodies=(1, 1), gain_mm3=800.0,
                **over):
    args = {**SAMPLE["sweep_handle"], **over}
    arc, printed = [], []

    class Arcs:
        def addByThreePoints(self, a, b, c):
            arc.extend([a, b, c])
            return _Stub()

    sketch = _Stub()
    sketch.sketchCurves.sketchArcs = Arcs()

    class Point:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    class Box:
        def __init__(self, r_cm):
            self.minPoint = Point(-r_cm, -r_cm, 0.0)
            self.maxPoint = Point(r_cm, r_cm, 9.5)

    volumes = iter([100000.0, 100000.0 + gain_mm3] + [100000.0] * 8)

    class Body:
        name = args["body_name"]
        boundingBox = Box(r_actual_mm / 10.0)
        lumps = _Stub()

        @property
        def physicalProperties(self):
            props = _Stub()
            props.volume = next(volumes) / 1000.0     # cm3, as Fusion reports
            return props

    body = Body()
    body.lumps.count = lumps
    counts = iter(list(bodies) + [bodies[-1]] * 8)

    class Bodies:
        def __iter__(self):
            return iter([body])

        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return body

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches.add = lambda _plane: sketch
    env = {"root": root, "adsk": _Stub(), "math": math,
           "mm": lambda v: v / 10.0,
           "p3d": lambda x, y: (x, y),
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("sweep_handle"), args)
    try:
        exec(compile(code, "<handle>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return _HandleRun(arc, printed, exc)
    return _HandleRun(arc, printed, None)


def _drive_handle(**over):
    """The older, coarser reading of the same run: did a guard fire?"""
    run = _run_handle(**over)
    if run.error is None:
        return ("accepted", "")
    if isinstance(run.error, ValueError):
        return ("guard", str(run.error))
    return (type(run.error).__name__, str(run.error))


# ── the handle that went INTO the mug ───────────────────────────────────────
# Run 20260821_010418 step 12: a Ø85 body shelled to wall 4, a Ø12 bar, and
# `embed = section_dia_mm / 2` = 6 mm. The end plane landed at r=36.5 against an
# inner wall at 38.5 and the tilted cap disc reached 5 mm into the drinking
# cavity — two lumps inside the mug. The step printed three cheerful lines and
# every downstream check passed it, because half a section is ALWAYS more than a
# mug wall and nothing in the action knew what the wall was.
# A Ø14 bar reaching 40 mm out over a 25 mm span is an arc so far from a
# semicircle that its end caps lean 6.09 mm — more than the whole 3.5 mm wall
# on their own — so no embed makes it sound and the action says so before it
# draws anything.
_kind, _msg = _drive_handle(wall_mm=3.5, top_z_mm=45, bottom_z_mm=20,
                            clear_depth_mm=40, section_dia_mm=14)
check("a handle whose ends cannot bury in the wall is refused",
      _kind == "guard" and "CREASE" in _msg, f"{_kind}: {_msg[:110]}")
check("  ...naming what it can bury and what a joint needs",
      _kind == "guard" and "0.4 x wall" in _msg and "3.5 mm of" in _msg,
      _msg[:160])
check("  ...and the way out that KEEPS the opening the plan asked for",
      _kind == "guard" and "widen the span" in _msg and "BIGGER" in _msg,
      _msg[-260:])
check("  ...and the one that always works, whatever the arc looks like",
      _kind == "guard" and "overlap_trim" in _msg and "clear_void" in _msg)

# THE EMBED IS SOLVED, NOT FIXED, and that is the difference between an action
# that refuses correct work and one that builds it. Fixing the embed at wall/2
# and adding the cap tilt on top computes 3.48 mm into a 3.5 mm wall for an
# ORDINARY Ø85 mug with a Ø11 bar — so the previous version raised on the
# handle HUMAN_FACTORS asks for. What is asserted is the outcome: the deepest
# point stays inside the wall AND the centreline still overlaps it.
_ok = _run_handle()
check("a correct two-finger handle is accepted — it never was before",
      _ok.ok, f"{type(_ok.error).__name__ if _ok.error else ''}: {_ok.error}")
check("  ...and so is the deeper whole-hand opening",
      _run_handle(clear_depth_mm=35, top_z_mm=90, bottom_z_mm=6).ok)
_depths = [float(re.search(r"cap edge ([\d.]+) mm", line).group(1))
           for line in _ok.printed if "cap edge" in line]
check("  ...with the deepest point of the cap still INSIDE the wall",
      len(_depths) == 2 and all(0 < d < SAMPLE["sweep_handle"]["wall_mm"]
                                for d in _depths),
      f"cap depths {_depths} against a "
      f"{SAMPLE['sweep_handle']['wall_mm']} mm wall")
_buried = [float(re.search(r"buried ([\d.]+) mm", line).group(1))
           for line in _ok.printed if "buried" in line]
check("  ...and the centreline still genuinely OVERLAPPING it",
      len(_buried) == 2 and all(d > 0.05 for d in _buried),
      f"centreline embeds {_buried} — an end that only grazes fuses nothing")

# ── THE ONE THIS SECTION IS FOR: the wall is at a different radius at each
#    attachment height, and the action had ONE. ───────────────────────────────
# Every logged mug tapers, because the design gate blocks a straight-sided
# revolve. On a Ø85-rim / Ø72-foot body the wall stands at r=37.4 at z=20 and
# r=41.5 at z=81 — 4.2 mm apart, against a 3.5 mm wall — so a single stated
# radius buries one end through the wall and into the cup while the other
# floats clear of the body and fuses nothing. That is the whole of "the handle
# misses, or the handle goes through", and it is one defect, not two.
_TAPER = {"attach_dia_mm": 83.5, "attach_dia_bottom_mm": 74.7,
          "top_z_mm": 81, "bottom_z_mm": 20, "wall_mm": 3.5}
_tapered = _run_handle(**_TAPER)
check("a tapered body's two attachment diameters are both read",
      _tapered.ok,
      f"{type(_tapered.error).__name__ if _tapered.error else ''}: "
      f"{_tapered.error}")
_lo = _tapered.end_radius("lower")
_hi = _tapered.end_radius("upper")
check("  ...so the path's two ends land at DIFFERENT radii",
      _lo is not None and _hi is not None and abs(_hi - _lo) > 3.0,
      f"lower end r={_lo}, upper end r={_hi} — one radius for both is the bug")
check("  ...each just inside the wall AT ITS OWN HEIGHT",
      _lo is not None and 0 < (74.7 / 2 - _lo) < 3.5
      and 0 < (83.5 / 2 - _hi) < 3.5,
      f"lower {74.7 / 2 - (_lo or 0):.2f} mm in, upper "
      f"{83.5 / 2 - (_hi or 0):.2f} mm in")
# AND IT IS BURIED PERPENDICULAR TO THE WALL, not along X. A leaning wall
# means moving straight in by `embed` buries LESS than `embed` — dx must be
# embed / cos(alpha). On a mug's 4-degree taper that correction is 0.2% and no
# test could see it, so this drives a STEEP cone where cos(alpha) is 0.894 and
# the difference is 12%: the x-offset must exceed the reported perpendicular
# embed by exactly 1 / cos(alpha).
_STEEP = {"attach_dia_mm": 90.0, "attach_dia_bottom_mm": 30.0,
          "top_z_mm": 80, "bottom_z_mm": 20, "wall_mm": 3.5,
          "clear_depth_mm": 30, "section_dia_mm": 11}
_steep = _run_handle(r_actual_mm=45.0, **_STEEP)
_slope = (45.0 - 15.0) / 60.0
_sec = math.sqrt(1.0 + _slope * _slope)
_steep_buried = [float(re.search(r"buried ([\d.]+) mm", line).group(1))
                 for line in _steep.printed if "buried" in line]
check("the embed is measured PERPENDICULAR to a leaning wall, not along X",
      _steep.ok and len(_steep_buried) == 2
      and abs((15.0 - _steep.end_radius("lower"))
              - _steep_buried[0] * _sec) < 5e-3,
      f"x-offset {15.0 - (_steep.end_radius('lower') or 0):.4f} against "
      f"a perpendicular embed of {_steep_buried[0] if _steep_buried else 0} "
      f"x sec(alpha) {_sec:.4f}")

# THE EMBED IS SOLVED AGAINST THE CAP TILT, NOT FIXED. The further an arc is
# from a semicircle the more its end caps lean, and a leaning cap digs deeper
# than the centreline — so a FIXED embed of wall/2 plus that lean refuses
# handles that are perfectly buildable. A Ø11 bar reaching 30 mm out over a
# 60 mm span leans 1.17 mm: fixed at wall/2 it bites 2.92 mm of a 3.5 mm wall,
# solved it buries 1.45 mm and bites 2.62 — inside the wall, and still past
# the 1.40 mm (0.4 x wall) an overlap wants. It must BUILD, with an embed
# below the wall/2 a fixed rule would have used.
_tight = _run_handle(top_z_mm=80, bottom_z_mm=20, clear_depth_mm=30)
_tight_buried = [float(re.search(r"buried ([\d.]+) mm", line).group(1))
                 for line in _tight.printed if "buried" in line]
check("the embed is SOLVED against the cap tilt, not fixed at half the wall",
      _tight.ok and _tight_buried
      and _tight_buried[0] < SAMPLE["sweep_handle"]["wall_mm"] / 2.0 - 0.1,
      f"{_tight.error}: buried {_tight_buried}")
check("  ...and still buries what a joint needs",
      _tight_buried
      and _tight_buried[0] >= 0.4 * SAMPLE["sweep_handle"]["wall_mm"],
      f"buried {_tight_buried} against 0.4 x wall = "
      f"{0.4 * SAMPLE['sweep_handle']['wall_mm']}")

# THE INVARIANT THAT REPLACED THE BREACH GUARD. `land` gives the cap at most
# 0.75 x wall and refuses anything leaving the centreline under 0.4 x wall,
# and those two together make a breach arithmetically impossible — driven over
# every (wall, section, lean) combination the worst surviving cap edge is
# exactly 0.75 of the wall. The guard that used to sit in the template could
# no longer fire, so it is gone; this is what keeps that honest if either
# constant moves.
def _worst_cap_fraction():
    worst = 0.0
    for w in [x / 4 for x in range(4, 41)]:
        for r in [x / 4 for x in range(2, 61)]:
            lean = 0.0
            while lean <= r:
                allow, floor, start = 0.75 * w, max(0.3, 0.15 * w), min(r, w / 2)
                embed = min(start, max(floor, allow - lean))
                if embed >= 0.4 * w:
                    worst = max(worst, (embed + lean) / w)
                lean += r / 40 if r else 1.0
    return worst


check("a cap edge can never reach the wall in `land` mode",
      _worst_cap_fraction() < 1.0, f"worst {_worst_cap_fraction():.4f} x wall")
check("  ...so the template carries no breach branch that cannot fire",
      "breaks through into the cavity" not in _safe_render("sweep_handle"))

# ── strategy B, as something the ACTION can do ─────────────────────────────
# Without it the only answers to an arc too closed to land were "build a
# crease" or "refuse", and the first is what shipped three times running.
_trim = _run_handle(r_actual_mm=45.0, body_name="MugBody", attach_dia_mm=90,
                    wall_mm=4, top_z_mm=75, bottom_z_mm=25,
                    clear_depth_mm=35, section_dia_mm=12,
                    attach_mode="overlap_trim")
check("`overlap_trim` builds the arc that `land` refuses", _trim.ok,
      str(_trim.error))
_trim_ends = [_trim.end_radius("lower"), _trim.end_radius("upper")]
check("  ...by driving the ends a whole wall THROUGH the surface",
      all(45.0 - e >= 4.0 - 1e-6 for e in _trim_ends),
      f"ends at {_trim_ends} against a wall at r=45.0")
check("  ...and says the interior is breached ON PURPOSE",
      any("BREACHED BY DESIGN" in ln for ln in _trim.printed),
      [ln for ln in _trim.printed if "OVERLAP" in ln][:1])
check("  ...naming the action that puts the interior back",
      any("clear_void" in ln for ln in _trim.printed))
check("  ...while `land` on the same numbers refuses",
      _drive_handle(r_actual_mm=45.0, body_name="MugBody", attach_dia_mm=90,
                    wall_mm=4, top_z_mm=75, bottom_z_mm=25,
                    clear_depth_mm=35, section_dia_mm=12)[0] == "guard")

# The mutation that matters: with the bottom diameter ignored, both ends land
# on the TOP one, which is what the action did for two months. That must not
# be what a stated taper produces.
_straight = _run_handle(attach_dia_mm=83.5, top_z_mm=81, bottom_z_mm=20,
                        wall_mm=3.5)
check("  ...and omitting it still gives the straight-sided behaviour exactly",
      _straight.ok
      and abs(_straight.end_radius("lower")
              - _straight.end_radius("upper")) < 1e-9,
      "an omitted bottom diameter means a genuinely straight side")

# A stated diameter the body was never as wide as puts BOTH ends in mid-air,
# whatever the embed does. 20260821_010418's plan stated r=48.5 on a body whose
# surface is at 42.5.
_kind, _msg = _drive_handle(attach_dia_mm=97, r_actual_mm=42.5)
check("a diameter wider than the body itself is refused",
      _kind == "guard" and "never wider than" in _msg, f"{_kind}: {_msg[:120]}")

# AND THE BACKSTOP, which needs no arithmetic at all. Fusion does not FAIL a
# join between two solids that never overlap: it returns ONE body holding two
# lumps that do not touch. The body count reads 1, the bounding box is the size
# the handle makes it, the volume went up by the whole tube — every check
# written before this one passes it. A run's own step 14 printed
# "Handle edges: 0" while the step reported success.
_kind, _msg = _drive_handle(lumps=2)
check("a join that fused NOTHING is caught by the lump count",
      _kind == "guard" and "DISCONNECTED" in _msg, f"{_kind}: {_msg[:130]}")
check("  ...and a single connected piece is not",
      _drive_handle(lumps=1)[0] == "accepted")

# Asserting merely that A guard fired is too weak here and was MISSED by the
# mutation: with the span check disabled, an inverted span makes span negative,
# and the arc arithmetic then raises on its own. The message has to name the
# actual fault.
_kind, _msg = _drive_handle(top_z_mm=12, bottom_z_mm=84)
check("a span stated upside down is refused as such",
      _kind == "guard" and "must be above" in _msg, f"{_kind}: {_msg[:90]}")

# The slot IS the opening now. An observed builder read "how far the handle
# bulges outward" as something to derive and turned a plan's 35 mm opening into
# a 12 mm bulge on a 12 mm bar — a 6 mm gap, which no finger fits. The sum that
# went wrong is in the template, so what the plan states is what gets built —
# and it is measured off the wall at MID-height, where the gap is tightest.
_handle_src = _safe_render("sweep_handle")
_htree = ast.parse(_handle_src)
_xmid = next((ast.unparse(n.value) for n in ast.walk(_htree)
              if isinstance(n, ast.Assign)
              and getattr(n.targets[0], "id", "") == "x_mid"), "")
check("the opening the plan states reaches the arc as the opening",
      _xmid == f"r_mid + {float(SAMPLE['sweep_handle']['clear_depth_mm'])!r} + _r",
      f"x_mid = {_xmid} — the centreline bulge is derived here, not by the "
      f"builder, and off the wall rather than off a stated diameter")

# The embed is bounded BY THE WALL, not merely by some smaller number: the
# version this replaced sank the ends `section_dia_mm / 2` — 5.5 mm of a Ø11
# bar into 3.5 mm of wall. Both the bound and its use are asserted, since a
# mutation swapping the bound for a constant passes any "less than half a
# section" test.
_start_src = next(
    (ast.unparse(n.value) for n in ast.walk(_htree)
     if isinstance(n, ast.Assign)
     and getattr(n.targets[0], "id", "") == "_start"), "")
check("the ends are buried by the WALL's measure, never the bar's alone",
      "min(" in _start_src
      and str(float(SAMPLE["sweep_handle"]["wall_mm"])) in _start_src,
      f"_start = {_start_src} — half a Ø12 bar is 6 mm and a mug wall is 3-4")

_arc = next((n for n in ast.walk(_htree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "addByThreePoints"), None)
check("the swept path is an arc through three points", _arc is not None)
# Even a PERFECT semicircle only touches the wall if both ends sit on it: the
# end cap is perpendicular to the tangent, which at a semicircle is horizontal,
# so the tube occupies the far side of the plane x = x0 and shares no volume
# with the body. Asserted by EXECUTION, because the ends are now built from
# solved variables and no source pattern can say where they landed.
check("  ...whose two ENDS are embedded, not parked on the surface",
      _ok.ok and _ok.end_radius("lower") < 42.5 - 0.05
      and _ok.end_radius("upper") < 42.5 - 0.05,
      f"ends at r={_ok.end_radius('lower')}, {_ok.end_radius('upper')} "
      f"against a wall at r=42.5")
check("  ...while the middle still bulges outward past both of them",
      _ok.arc and _ok.arc[1][0] > max(_ok.end_radius("lower"),
                                      _ok.end_radius("upper")))

# A graze leaves one body and adds volume, so neither obvious check sees it.
# What separates a joined handle from a touching one is how much volume the
# union gained against the tube's own.
check("the join is proved by shared volume, not by the body count alone",
      "0.99 * _tube" in _handle_src and "_tube" in _handle_src,
      "a tube that only touches gains its whole volume")
check("  ...and a handle that gained the WHOLE tube is refused",
      _drive_handle(gain_mm3=10 ** 7)[0] == "guard")


# ── groove had the identical defect, and running it is what found it ────────
# It read `r_surface` off the BOUNDING BOX — the body's WIDEST section — and
# its own comment claimed the error was in the safe direction. That is true of
# a cut and false of a raise. Measured against Fusion 2704.1.53 on a Ø70-rim /
# Ø62-foot tumbler: the box reads r=35 while the surface at z=12 is at r=31.4,
# so the raised band was built from 34.0 outward and landed 2.6 mm clear of the
# material — a floating ring, bodies 1 -> 2, caught by its own body-count
# guard. The same concept as an attachment stated at one radius on a wall that
# has two, found in a third place.
_ring_plain = _safe_render("groove")
_ring_at_height = fusion_actions.render(
    fusion_actions.get("groove"),
    {**SAMPLE["groove"], "surface_dia_mm": 66.0})
# From the PROFILE it draws, not the source: `r_surface` survives in the
# rendering when the slot is ignored, so a substring test passes with the
# taper deleted — the same trap as clear_void's below.
_plain_tree, _height_tree = ast.parse(_ring_plain), ast.parse(_ring_at_height)


def _surface_expr(tree):
    """Every assignment that decides where the ring's surface is.

    Read off the ASSIGNMENTS rather than the source, because the stated
    diameter also appears in this template's own error messages — so a
    substring test over the rendering passes with the slot ignored entirely.
    Both targets are collected: the two edges are assigned as a tuple when the
    pair is given and as a chain when one diameter is.
    """
    wanted = {"r_lo_surface", "r_hi_surface", "_edge_lo", "_edge_hi"}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        names = set()
        for target in node.targets:
            if isinstance(target, ast.Name):
                names.add(target.id)
            elif isinstance(target, ast.Tuple):
                names |= {e.id for e in target.elts if isinstance(e, ast.Name)}
        if names & wanted:
            out.append(ast.unparse(node.value))
    return " ; ".join(out)


check("groove takes the body's diameter AT THE RING'S OWN HEIGHT",
      "66.0" in _surface_expr(_height_tree)
      and "66.0" not in _surface_expr(_plain_tree),
      f"stated: {_surface_expr(_height_tree)!r}, "
      f"omitted: {_surface_expr(_plain_tree)!r}")
check("  ...and falls back to the widest section when it is not stated",
      "r_widest" in _surface_expr(_plain_tree),
      "a straight side must behave exactly as it always did")
check("  ...refusing a diameter the body was never as wide as",
      "never wider than" in _ring_at_height)

def _safe_render_args(action_id, args):
    return fusion_actions.render(fusion_actions.get(action_id), args)


class _Bodies(list):
    """`root.bRepBodies` — iterable, counted, and lookup-by-name."""

    @property
    def count(self):
        return len(self)

    def itemByName(self, name):
        return next((b for b in self if b.name == name), None)


def _groove_root(r_widest_mm=42.5, z_lo_mm=0.0, z_hi_mm=95.0,
                 volumes=(100000.0, 98000.0), revolve_refuses=False):
    class P:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    vols = iter(list(volumes) + [volumes[-1]] * 4)

    class Body:
        name = SAMPLE["groove"]["body_name"]

        @property
        def physicalProperties(self):
            prop = _Stub()
            prop.volume = next(vols) / 1000.0
            return prop

    body = Body()
    body.boundingBox = _Stub()
    body.boundingBox.minPoint = P(-r_widest_mm / 10.0, -r_widest_mm / 10.0,
                                  z_lo_mm / 10.0)
    body.boundingBox.maxPoint = P(r_widest_mm / 10.0, r_widest_mm / 10.0,
                                  z_hi_mm / 10.0)
    root = _Stub()
    root.bRepBodies = _Bodies([body])
    if revolve_refuses:
        # WHAT FUSION ACTUALLY SAYS when the ring turns air from end to end.
        # It refuses the feature outright, so the volume guard at the bottom
        # of the template — the one written for exactly this case — never
        # runs, and what reaches the builder names neither the ring nor the
        # height nor the diameter. Measured on 2704.1.53.
        def _refuse(_inp):
            raise RuntimeError("3 : failed to execute the request: "
                               "No target body found to cut or intersect!")

        root.features.revolveFeatures.add = _refuse
    return root


def _run_groove(args, **root_over):
    """Execute a groove; return (the profile it drew, what stopped it).

    Driven rather than grepped, and the PROFILE rather than the source: every
    source check here passes with a guard turned off, and reading variable
    NAMES out of the rendering is worse still — a template that computed both
    edges and then collapsed them to their mean renders identical names and
    draws a rectangle, which is exactly the mutation that got through first
    time. A refusal asserted only as "something was raised" is the same
    vacuity one level down, so each caller names the message.
    """
    rendered = _safe_render_args("groove", args)
    drawn = []
    env = {"root": _groove_root(**root_over), "adsk": _Stub(), "math": math,
           "poly": lambda _sk, pts, **k: drawn.extend(tuple(p) for p in pts),
           "profile_of": lambda *a: _Stub(),
           "val_deg": lambda v: v, "val_mm": lambda v: v,
           "mm": lambda v: v / 10.0, "p3d": lambda *a: _Stub(),
           "print": lambda *a, **k: None}
    try:
        exec(compile(rendered, "<groove>", "exec"), env)         # noqa: S102
    except Exception as exc:                                     # noqa: BLE001
        return drawn, exc
    return drawn, None


def _run_groove_guard(args):
    return _run_groove(args)[1]


# FUSION REFUSES BEFORE THE ACTION'S OWN GUARDS CAN SPEAK, and the self-test's
# tapered-shoulder group is how that was found: given the shoulder's diameters
# read at the wrong two heights the whole cutter stood clear of the material,
# and what came back was "No target body found to cut or intersect!" — a
# message naming neither the ring, nor the height, nor the diameter that was
# wrong. The volume guard at the bottom of the template, written for this
# exact case, never ran.
_refused = _run_groove(
    SAMPLE["groove"], revolve_refuses=True)[1]
check("a ring Fusion refuses outright is answered in the action's own words",
      _refused is not None and "never met" in str(_refused), f"{_refused}")
check("  ...naming the heights the ring spans",
      _refused is not None and "z 57.0..63.0 mm" in str(_refused),
      f"{_refused}")
check("  ...and the surface radius it was built off",
      _refused is not None and "lower edge" in str(_refused)
      and "read the diameter off the state" in str(_refused), f"{_refused}")


# ── A RING IS NARROW BUT NOT FLAT ───────────────────────────────────────────
# One diameter is one diameter, and on a shoulder sloping at 45 degrees a 6 mm
# ring crosses 6 mm of radius: a 2 mm cut bites 5 mm at one edge and misses at
# the other, cleanly, with the volume moving either way so nothing downstream
# sees it. The two-edge form makes the cutter follow the surface.
_sloped_pts, _sloped_err = _run_groove(
    {**SAMPLE["groove"], "surface_dia_mm": None,
     "surface_dia_bottom_mm": 56, "surface_dia_top_mm": 62})
# Ø56 at the lower edge and Ø62 at the upper, cut 2 mm deep: the profile's
# inner corners sit at 28-2 and 31-2 and its outer ones 1 mm proud of each
# surface. THE NUMBERS, because a template that computed both edges and then
# collapsed them to their mean draws a rectangle out of identically named
# variables — which is the mutation that got through a source-level check.
def _by_height(points):
    """The profile's x values grouped by the height they sit at."""
    out = {}
    for x, y in points:
        out.setdefault(round(y, 4), set()).add(round(x, 4))
    return {y: sorted(xs) for y, xs in out.items()}


# The ring runs z 57..63, so its two edges are at sketch-y -57 and -63.
_sloped_by_z = _by_height(_sloped_pts)
check("stating both EDGES puts two different radii into the profile",
      _sloped_err is None and _sloped_by_z.get(-57.0) == [26.0, 29.0],
      f"lower edge at {_sloped_by_z.get(-57.0)}, wanted [26.0, 29.0] — "
      f"Ø56 cut 2 mm deep, 1 mm proud")
check("  ...and the ring's own profile is a TRAPEZOID, not a rectangle",
      _sloped_err is None and _sloped_by_z.get(-63.0) == [29.0, 32.0],
      f"upper edge at {_sloped_by_z.get(-63.0)}, wanted [29.0, 32.0] — "
      f"Ø62 cut 2 mm deep. Collapsing the two edges to their mean draws the "
      f"same corners at both heights out of identically named variables")
# One diameter must still draw the rectangle it always drew: two distinct
# radii, one inner and one outer, at both heights.
_flat_pts, _flat_err = _run_groove({**SAMPLE["groove"],
                                    "surface_dia_mm": 66.0})
_flat_by_z = _by_height(_flat_pts)
check("  ...and with one diameter its four corners are the old rectangle",
      _flat_err is None and _flat_by_z.get(-57.0) == [31.0, 34.0]
      and _flat_by_z.get(-63.0) == [31.0, 34.0],
      f"{_flat_by_z} — wanted the same two corners at both heights, from Ø66 "
      f"cut 2 mm deep")
# The widest-section guard has to cover BOTH edges, or a plan can state a
# diameter the body was never as wide as at one of them and be believed.
for _edge, _over in (("lower", {"surface_dia_bottom_mm": 200,
                                "surface_dia_top_mm": 62}),
                     ("upper", {"surface_dia_bottom_mm": 56,
                                "surface_dia_top_mm": 200})):
    _err = _run_groove_guard({**SAMPLE["groove"], "surface_dia_mm": None,
                              **_over})
    check(f"a diameter the body was never as wide as is refused at the "
          f"{_edge} edge",
          _err is not None and f"{_edge} edge" in str(_err)
          and "never wider" in str(_err), f"{_err}")
for _name, _over, _want in (
        ("only the bottom edge", {"surface_dia_bottom_mm": 56},
         "only mean anything together"),
        ("only the top edge", {"surface_dia_top_mm": 62},
         "only mean anything together"),
        # BOTH FORMS AT ONCE is a plan contradicting itself: one says the
        # surface does not change across the ring and the other says it does.
        # Picking either silently would build the ring the plan did not mean.
        ("both edges AND a centre diameter",
         {"surface_dia_bottom_mm": 56, "surface_dia_top_mm": 62,
          "surface_dia_mm": 60},
         "State one or the other")):
    _err = _run_groove_guard({**SAMPLE["groove"], **_over})
    check(f"a ring given {_name} is refused",
          _err is not None and _want in str(_err), f"{_err}")


# ── the shape that reads as a gap, and the one that does not ───────────────
# 20260825_231559, reported as "the handle doesn't fully meet the body" for the
# third time. The action had printed the shortfall AND the fix, in those words,
# twice, and the builder went straight on to the next step — so this is now a
# refusal rather than a report. Measured on Fusion 2704.1.53, contact per end
# on a Ø90 mug with a Ø12 bar: span 50 gives 110 mm3, span 76 gives 216 mm3.
_SHALLOW = {"body_name": "MugBody", "attach_dia_mm": 90, "wall_mm": 4,
            "top_z_mm": 75, "bottom_z_mm": 25, "clear_depth_mm": 35,
            "section_dia_mm": 12}
_kind, _msg = _drive_handle(r_actual_mm=45.0, **_SHALLOW)
check("an arc too closed to bury its ends is REFUSED, not reported",
      _kind == "guard" and "CREASE" in _msg, f"{_kind}: {_msg[:140]}")
check("  ...measured against the 0.4 x wall the knowledge asks for",
      _kind == "guard" and "1.60 mm (0.4 x wall" in _msg, _msg[:200])
check("  ...naming the span that squares the caps up",
      _kind == "guard" and "widen the span to about 85 mm" in _msg,
      _msg[-240:])
check("  ...and saying the ARC is what decides it, not the end radius",
      _kind == "guard" and "ARC'S SHAPE" in _msg)
# Taking the advice must actually work — verified against real Fusion, where
# span 76 doubles the shared volume (235.6 -> 432.7 mm3 over both ends).
_widened = _run_handle(r_actual_mm=45.0,
                       **{**_SHALLOW, "top_z_mm": 88, "bottom_z_mm": 12})
check("  ...and the widened span builds, with the full embed available",
      _widened.ok, str(_widened.error))
_wide_embed = [float(re.search(r"buried ([\d.]+) mm", ln).group(1))
               for ln in _widened.printed if "buried" in ln]
check("  ...well past the 0.4 x wall a crease falls short of",
      _wide_embed and _wide_embed[0] >= 0.4 * _SHALLOW["wall_mm"],
      f"embed {_wide_embed} against {0.4 * _SHALLOW['wall_mm']}")


section("clear_void — overlap deliberately, then take the overshoot back out")

# The other half of the same concept, and the one that needs no arithmetic at
# all: rather than deriving where a feature must stop, run it deliberately deep
# and RE-CUT the space that had to stay clear. On geometry that landed
# correctly the cut removes nothing, which is what makes it something a plan
# can commit to in advance.
_void = _safe_render("clear_void")
_vtree = ast.parse(_void)
check("clear_void revolves a profile that starts AT THE AXIS",
      any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "poly"
          and "0.0" in ast.unparse(n)
          for n in ast.walk(_vtree)),
      "a void runs from the axis out to its radius — a profile that starts "
      "at the radius is a groove, not a void")
check("  ...as a CUT, not a join",
      "CutFeatureOperation" in _void and "JoinFeatureOperation" not in _void)
check("  ...on xZ, with sketch-Y running downward",
      "xZConstructionPlane" in _void
      and f"-{float(SAMPLE['clear_void']['from_z_mm'])!r}" in _void)
# The void of a tapered vessel tapers with it — the SAME mistake this action
# exists to clean up after, one level down. A single diameter cut into a
# tapered mug is wider than the wall low down and severs it.
# Asserted from the PROFILE IT DRAWS, not from the source text: `r_bot` stays
# in the rendering when the slot is ignored, so a substring test passes with
# the taper deleted.
# REMOVING NOTHING IS A PASS, and it is the outcome on a part that was built
# correctly. An action that raised there could not be put in a plan in advance,
# which is the whole point of it.
check("  ...while a cut that SEVERS the part is refused",
      "changed the body count" in _void)


# A body whose counts make the shipped `_genus_of` return exactly *g*.
# Euler-Poincare on a cube (V=8, E=12, F=6): V - E + 2F - L = 2(S - G), so
# L = 6 + 2G with one shell.
def _brep_for(g):
    holder = _Stub()
    holder.vertices.count, holder.edges.count = 8, 12
    holder.shells.count = 1

    class _F:
        def __init__(self, loops):
            self.loops = _Stub()
            self.loops.count = loops

    class _Fs(list):
        @property
        def count(self):
            return len(self)

    if g is None:
        holder.vertices.count = 7            # leaves an odd number -> None
        holder.faces = _Fs([_F(1)] * 6)
    else:
        holder.faces = _Fs([_F(6 + 2 * g - 5)] + [_F(1)] * 5)
    return holder


def _run_void(r_actual_mm=42.5, removed_mm3=0.0, bodies=(1, 1),
              genus=(0, 0), **over):
    """Execute clear_void far enough to reach its guards and its report."""
    printed = []

    class Point:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    class Box:
        def __init__(self, r_cm):
            self.minPoint = Point(-r_cm, -r_cm, 0.0)
            self.maxPoint = Point(r_cm, r_cm, 9.6)

    volumes = iter([100000.0, 100000.0 - removed_mm3] + [0.0] * 8)

    # THE REAL `_genus_of` IS THE ONE UNDER TEST, so the counts are synthesised
    # to land on the wanted genus rather than the function being stubbed out —
    # the template defines it at the top and would shadow any injection
    # anyway, which is how the first version of this fake quietly measured
    # nothing. Euler-Poincare on a cube (V=8, E=12, F=6) gives
    # V - E + 2F - L = 2(S - G), so L = 6 + 2G with one shell.

    class _Face:
        def __init__(self, loops):
            self.loops = _Stub()
            self.loops.count = loops

    class _Faces(list):
        @property
        def count(self):
            return len(self)

    _brep = _brep_for

    class Body:
        """The body as it is BEFORE the cut; `itemByName` hands back AFTER."""

        name = SAMPLE["clear_void"]["body_name"]
        boundingBox = Box(r_actual_mm / 10.0)

        def __init__(self, which=0):
            brep = _brep(genus[which])
            for attr in ("vertices", "edges", "faces", "shells"):
                setattr(self, attr, getattr(brep, attr))

        @property
        def physicalProperties(self):
            props = _Stub()
            props.volume = next(volumes) / 1000.0
            return props

    counts = iter(list(bodies) + [bodies[-1]] * 8)

    class Bodies:
        def __iter__(self):
            return iter([Body(0)])

        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return Body(1)

    root = _Stub()
    root.bRepBodies = Bodies()
    drawn = []
    env = {"root": root, "adsk": _Stub(),
           "poly": lambda _sk, pts: drawn.extend(pts),
           "profile_of": lambda *a: _Stub(), "val_deg": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("clear_void"),
                                 {**SAMPLE["clear_void"], **over})
    try:
        exec(compile(code, "<void>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    printed.append(f"profile {drawn}")
    return printed, None


# REMOVING NOTHING IS A PASS, and it is the outcome on a part that was built
# correctly. An action that raised there could not be put into a plan in
# advance, which is the whole point of it.
_lines, _err = _run_void(removed_mm3=0.0)
check("  ...and removing NOTHING is a PASS, reported as the good news it is",
      _err is None and any("already empty" in ln for ln in _lines),
      f"{_err}: {_lines}")
_lines, _err = _run_void(removed_mm3=430.0)
check("  ...while material that HAD intruded is removed and quantified",
      _err is None and any("430" in ln for ln in _lines), f"{_err}: {_lines}")
_lines, _err = _run_void(bodies=(1, 2))
check("  ...and a cut that split the part into two is caught",
      isinstance(_err, ValueError) and "body count" in str(_err), str(_err))
# A void as wide as the body is not a void, it is the body.
_lines, _err = _run_void(inner_dia_mm=200)
check("  ...and a void wider than the body is refused before it cuts",
      isinstance(_err, ValueError) and "not narrower than" in str(_err),
      str(_err)[:120])


section("a cut has to leave something behind")

# Every cut in this catalog asserted that it removed SOMETHING; only
# `counterbore` ever asserted anything about what SURVIVED. That gap is silent
# by construction, because the two obvious witnesses both read healthy on a cut
# that ate the part: the BODY COUNT does not change (a mug whose floor is gone
# is still one body — it is a tube) and the VOLUME is supposed to drop, which
# is the whole point of a cut. Both cases below were run against Fusion
# 2704.1.53 and neither raised anything before this.
_cut_src = {i: _safe_render(i) for i in ("clear_void", "cut_pocket", "hole")}

check("every cut counts the holes through the part, before and after",
      all("_genus_of" in s and "genus_before" in s and "genus_after" in s
          for s in _cut_src.values()),
      {i: ("_genus_of" in s) for i, s in _cut_src.items()})
# The arithmetic has to be the add-in's own, or the two disagree about what a
# hole is. Compared as an AST so a reformat does not break it and a changed
# FORMULA does.
_addin = (ROOT / "fusion_addin" / "ai_CAD_action_runner"
          / "ai_CAD_action_runner.py").read_text()


def _extract_addin(pattern, dedent=4):
    """One nested helper lifted out of the add-in source, ready to exec.

    The add-in cannot be imported outside Fusion, so its helpers are read as
    text — the idiom `tests/test_addin_helpers.py` already uses. Reading the
    REAL one matters here: a template that asserts a volume against a fake
    rounding proves nothing about the rounding that ships.
    """
    body = re.search(pattern, _addin, re.S).group(1)
    return "\n".join(line[dedent:] if line.startswith(" " * dedent) else line
                      for line in body.splitlines())

_addin_genus = next(n for n in ast.walk(ast.parse(_addin))
                    if isinstance(n, ast.FunctionDef) and n.name == "_genus")
_tmpl_genus = next(n for n in ast.walk(ast.parse(fusion_actions.GENUS_FN))
                   if isinstance(n, ast.FunctionDef))


def _euler(fn):
    """The one line that decides the genus, with names normalised away."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp):
            text = ast.unparse(node.value)
            if "2 *" in text and "-" in text:
                return re.sub(r"[A-Za-z_][A-Za-z0-9_]*", "x", text)
    return None


check("  ...by the add-in's own Euler-Poincare arithmetic, not a second copy",
      _euler(_tmpl_genus) is not None
      and _euler(_tmpl_genus) == _euler(_addin_genus),
      f"template {_euler(_tmpl_genus)!r} vs add-in {_euler(_addin_genus)!r}")

# ...AND THE CHECK ABOVE READS ONE CONSTANT, WHILE THE CATALOG SHIPPED FOUR
# COPIES OF IT. `GENUS_FN` was spliced by four templates and hand-pasted,
# byte-identical, into three more — `hole`, `cut_pocket` and `clear_void`,
# which are precisely the three the section above is ABOUT. So the arithmetic
# this file cross-checks against the add-in was not the arithmetic those three
# shipped: correcting the formula in `GENUS_FN` and in the add-in would have
# left all three on the old one with the whole suite green, and the sibling
# check right above only ever asserted the NAME `_genus_of` appeared in their
# source. Presence, not arithmetic — the vacuity CLAUDE.md keeps recording.
#
# Two checks close it, and they are deliberately different in kind. The first
# is about the SOURCE and stops a fourth copy being pasted back; the second is
# about every RENDERED template and would still hold if the constant were
# spliced some other way.
_actions_src = (ROOT / "fusion_actions.py").read_text()
check("the genus helper is defined exactly ONCE in the catalog",
      _actions_src.count("def _genus_of") == 1,
      f"{_actions_src.count('def _genus_of')} definitions — a pasted copy "
      f"does not move when GENUS_FN does, and nothing downstream would say so")

# Every template that carries the helper at all, checked by ARITHMETIC rather
# than by the name being present. Rendered, because a template is a string and
# a splice is only correct once it has been rendered.
_genus_rendered = {i: s for i, s in
                   ((i, _safe_render(i)) for i in fusion_actions.ids())
                   if "def _genus_of" in s}
check("  ...and every template carrying it renders that same arithmetic",
      len(_genus_rendered) >= 7
      and all(_euler(next(n for n in ast.walk(ast.parse(s))
                          if isinstance(n, ast.FunctionDef)
                          and n.name == "_genus_of")) == _euler(_addin_genus)
              for s in _genus_rendered.values()),
      sorted(_genus_rendered))


def _run_cut(action, args, genus=(0, 0), volumes=(96000.0, 90000.0),
             z_span_mm=12.0, bodies=(1, 1), z_lo_mm=0.0):
    """Execute a cut template far enough to reach its guards.

    Asserting that the template CONTAINS a genus call is the vacuity this
    suite keeps finding: all three source checks above pass with every guard
    turned off. These drive the shipped `_genus_of` on synthesised counts.
    """
    printed = []

    class Point:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    class Box:
        def __init__(self):
            self.minPoint = Point(-5.0, -4.0, z_lo_mm / 10.0)
            self.maxPoint = Point(5.0, 4.0, (z_lo_mm + z_span_mm) / 10.0)

    vols = iter(list(volumes) + [volumes[-1]] * 8)

    # `cut_pocket` and `hole` read the genus off the SAME body object before
    # and after the cut, which is right — in Fusion the counts on a live body
    # update when a feature is added. So the fake advances a phase once each
    # full genus read completes. `_genus_of` touches `shells` last, which is
    # what marks the end of one read.
    phase = [0]

    class Body:
        name = args["body_name"]
        boundingBox = Box()

        def _brep(self):
            return _brep_for(genus[min(phase[0], len(genus) - 1)])

        @property
        def vertices(self):
            return self._brep().vertices

        @property
        def edges(self):
            return self._brep().edges

        @property
        def faces(self):
            return self._brep().faces

        @property
        def shells(self):
            out = self._brep().shells
            phase[0] += 1
            return out

        @property
        def physicalProperties(self):
            props = _Stub()
            props.volume = next(vols) / 1000.0
            return props

    counts = iter(list(bodies) + [bodies[-1]] * 8)

    class Bodies:
        def __iter__(self):
            return iter([Body()])

        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return Body()

    root = _Stub()
    root.bRepBodies = Bodies()
    env = {"root": root, "adsk": _Stub(), "poly": lambda *a: None,
           "profile_of": lambda *a: _Stub(), "val_mm": lambda v: v / 10.0,
           "val_deg": lambda v: v, "mm": lambda v: v / 10.0,
           "p3d": lambda *a: (0, 0),
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(fusion_actions.render(fusion_actions.get(action), args),
                     f"<{action}>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    return printed, None


POCKET = dict(SAMPLE["cut_pocket"])
_lines, _err = _run_cut("cut_pocket", {**POCKET, "depth_mm": 13.0})
check("a pocket as deep as the part is refused before it cuts",
      isinstance(_err, ValueError) and "as deep as" in str(_err),
      str(_err)[:150])
check("  ...saying a pocket is blind by definition",
      isinstance(_err, ValueError) and "blind by definition" in str(_err))
_lines, _err = _run_cut("cut_pocket", {**POCKET, "depth_mm": 5.0})
check("  ...while one that stops inside the part builds",
      _err is None, str(_err))
# The general form, for a pocket that fits the height and still breaks out.
_lines, _err = _run_cut("cut_pocket", {**POCKET, "depth_mm": 5.0},
                        genus=(0, 1))
check("a pocket that opened a hole through the part is refused",
      isinstance(_err, ValueError) and "new hole" in str(_err), str(_err)[:150])
check("  ...and one that changed nothing is not",
      _run_cut("cut_pocket", {**POCKET, "depth_mm": 5.0}, genus=(0, 0))[1]
      is None)
# 20260911_131053: a 2 mm pocket in a 2 mm 'LipBlank' standing at z 28..30.
# Read back through floating point the plate is (3.0 - 2.8) * 10 =
# 2.0000000000000018 mm tall, so a bare `depth >= span` let it past, it cut
# through, and the genus guard refused it three times with advice naming only
# a round hole. The stub's plate sits at exactly that height so the float is
# the real one, not a constructed one.
_lines, _err = _run_cut("cut_pocket", {**POCKET, "depth_mm": 2.0},
                        z_lo_mm=28.0, z_span_mm=2.0)
check("a pocket as deep as a plate that reads a hair TALLER is still refused",
      isinstance(_err, ValueError) and "as deep as" in str(_err),
      str(_err)[:150])
check("  ...and the refusal routes a rectangular through-opening to an "
      "extrude_rectangle cut, not only to a round hole",
      isinstance(_err, ValueError) and "`extrude_rectangle`" in str(_err)
      and "operation `cut`" in str(_err) and "cannot succeed" in str(_err))
_lines, _err = _run_cut("cut_pocket", {**POCKET, "depth_mm": 5.0},
                        genus=(0, 1))
check("the genus refusal routes the same way",
      isinstance(_err, ValueError) and "`extrude_rectangle`" in str(_err)
      and "operation `cut`" in str(_err), str(_err)[:150])

# The MIRROR of the rule: a cut that is meant to go through must prove it did.
HOLE = dict(SAMPLE["hole"])
_lines, _err = _run_cut("hole", HOLE, genus=(0, 1))
check("a hole that went through builds", _err is None, str(_err))
_lines, _err = _run_cut("hole", HOLE, genus=(0, 0))
check("  ...and one that removed material without going through is refused",
      isinstance(_err, ValueError) and "did not go THROUGH" in str(_err),
      str(_err)[:150])
check("  ...naming what it did instead",
      isinstance(_err, ValueError) and "notch" in str(_err))
check("  ...while an uncountable genus is not read as a failure",
      _run_cut("hole", HOLE, genus=(None, None))[1] is None)


# ── the reported failure: a void stated from the bottom of the part ────────
# 20260826_161310 passed from_z_mm=0 on a shelled Ø85 x 95 mug. The action cut
# from the very bottom, the 4 mm floor came away with the handle's overshoot,
# and it printed "19882.7 mm3 was sticking into it" — the floor, described as
# an intrusion. base_footprint fell 5674 -> 1018 mm2 and the genus went 1 -> 2.
_lines, _err = _run_void(from_z_mm=0.0)
check("a void stated from the bottom of the part is refused",
      isinstance(_err, ValueError) and "at or below the bottom" in str(_err),
      str(_err)[:150])
check("  ...saying a cavity starts at the TOP of its floor",
      isinstance(_err, ValueError) and "TOP of its floor" in str(_err))
check("  ...and naming the action for a bore that really goes through",
      isinstance(_err, ValueError) and "`hole`" in str(_err))
_lines, _err = _run_void()
check("  ...while a void above the floor reports what it left under it",
      _err is None and any("floor left under the void" in ln for ln in _lines),
      f"{_err}: {_lines}")

# ── the general form: a blind cut must not change the topology ─────────────
_lines, _err = _run_void(genus=(1, 2))
check("a void that opened a new hole through the part is refused",
      isinstance(_err, ValueError) and "new hole" in str(_err), str(_err)[:150])
check("  ...and one that changed nothing is not",
      _run_void(genus=(1, 1))[1] is None)
# `None` is could-not-tell, and must not read as a change in either direction.
check("  ...while an uncountable genus is not read as a breach",
      _run_void(genus=(None, None))[1] is None)


# THE VOID OF A TAPERED VESSEL TAPERS WITH IT — the same mistake this action
# exists to clean up after, one level down. A single diameter cut into a
# tapered mug is wider than the wall low down and severs it. Read off the
# PROFILE the action draws, not its source: `r_bot` survives in the rendering
# when the slot is ignored, so a substring test passes with the taper deleted.
_lines, _err = _run_void(inner_dia_bottom_mm=65.5)
_profile = next((ln for ln in _lines if ln.startswith("profile ")), "")
_radii = sorted({float(v) for v in re.findall(r"\(([\d.]+),", _profile)
                 if float(v) > 0})
check("  ...and the void's own two ends can differ, because it tapers too",
      _err is None and len(_radii) == 2
      and abs(_radii[0] - 65.5 / 2) < 1e-9
      and abs(_radii[1] - SAMPLE["clear_void"]["inner_dia_mm"] / 2) < 1e-9,
      f"profile radii {_radii} — a void with one radius severs a tapered wall")
_lines, _err = _run_void()
_profile = next((ln for ln in _lines if ln.startswith("profile ")), "")
check("  ...while omitting it gives parallel sides, exactly as before",
      _err is None
      and len({float(v) for v in re.findall(r"\(([\d.]+),", _profile)
               if float(v) > 0}) == 1, _profile)


# fillet_edges printed a count and asserted nothing whatever, which is why a
# reported mug came back square. Volume cannot be the test (a fillet removes
# material on a convex edge and adds it on a concave one); faces can.
_fillet = _safe_render("fillet_edges")
_ftree = ast.parse(_fillet)
check("fillet_edges refuses an empty edge selection",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and "picked" in {d.id for d in ast.walk(n.test)
                           if isinstance(d, ast.Name)}
          for n in ast.walk(_ftree)),
      "picking nothing and filleting it is a never-true guard")
check("  ...and asserts the fillet actually rounded something",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and {"faces_after", "faces_before"} <=
          {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(_ftree)),
      "a fillet that took always widens the face count")

# ── a finishing pass that CONSUMED the part, executed rather than grepped ─────
section("a fillet or chamfer that consumes a thin wall is refused, not reported")
# 20260912_142100 step 82: `fillet_edges` where=all R2 on a box shelled to a 2 mm
# wall. The two rounds on the wall's faces met and removed it, Fusion kept the
# floor, faces went 11 -> 34 so the face guard above passed, and the step printed
# success with the box at 3.303 mm tall against 33. 20260910_130331 met the same
# collapse by hand, to the same 3.303 mm. EXECUTED against a stub, because an AST
# check that finds a comparison is satisfied by a guard that can never fire.


class _BBP:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class _BB:
    def __init__(self, ext_mm):
        self.minPoint = _BBP(0.0, 0.0, 0.0)
        self.maxPoint = _BBP(*(v / 10.0 for v in ext_mm))


class _Count(list):
    @property
    def count(self):
        return len(self)


def _finish_run(aid, amount_key, amount, before_mm, after_mm):
    """Execute a rendered fillet/chamfer template; the feature call swaps the
    body's bounding box and adds faces, the way a real Fusion call would."""
    body = types.SimpleNamespace(name="Box")
    body.boundingBox = _BB(before_mm)
    edge = types.SimpleNamespace(boundingBox=_BB((1.0, 1.0, 1.0)))
    body.edges = _Count([edge])
    body.faces = _Count([object()] * 11)

    def _add(_inp):
        body.boundingBox = _BB(after_mm)
        body.faces = _Count([object()] * 34)

    feats = types.SimpleNamespace(
        createInput=lambda *a, **k: types.SimpleNamespace(
            addConstantRadiusEdgeSet=lambda *a, **k: None,
            setToEqualDistance=lambda *a, **k: None),
        add=_add)
    root = types.SimpleNamespace(
        bRepBodies=_Count([body]),
        features=types.SimpleNamespace(filletFeatures=feats,
                                       chamferFeatures=feats))
    adsk_ = types.SimpleNamespace(core=types.SimpleNamespace(
        ObjectCollection=types.SimpleNamespace(
            createWithArray=lambda xs: xs)))
    code = fusion_actions.render(fusion_actions.get(aid),
                                 {"body_name": "Box", amount_key: amount,
                                  "where": "all"})
    g = {"root": root, "adsk": adsk_, "val_mm": lambda v: v, "mm": lambda v: v / 10.0,
         "print": lambda *a, **k: None}
    try:
        exec(code, g)
        return None
    except ValueError as exc:
        return str(exc)


for _aid, _key in (("fillet_edges", "radius_mm"), ("chamfer_edges", "distance_mm")):
    _err = _finish_run(_aid, _key, 2, (70, 50, 33), (70, 50, 3.303))
    check(f"{_aid}: the logged collapse (33 -> 3.303 mm) is refused",
          _err is not None and "CONSUMED" in _err and "3.3" in _err, str(_err))
    check(f"  ...{_aid} says it cannot be fixed by resending",
          _err is not None and "resending this cannot succeed" in _err, str(_err))
    check(f"{_aid}: a sound pass that holds every extent is silent",
          _finish_run(_aid, _key, 2, (70, 50, 33), (70, 50, 33)) is None)
    # A knife-edge extreme may legitimately pull in by a few radii: the bound is
    # 4x the size AND a quarter of the axis, and only exceeding BOTH speaks.
    check(f"{_aid}: a knife-edge pull-in of 6 mm at R2 is not a collapse",
          _finish_run(_aid, _key, 2, (70, 50, 33), (70, 50, 27)) is None)
    check(f"{_aid}: past 4x the size but under a quarter of the axis is silent",
          _finish_run(_aid, _key, 2, (70, 50, 200), (70, 50, 180)) is None)
    check(f"{_aid}: past a quarter of a SMALL axis but under 4x the size is silent",
          _finish_run(_aid, _key, 2, (70, 50, 4), (70, 50, 1)) is None)


# ── which edges a finishing pass takes, EXECUTED rather than grepped ─────────
section("fillet_edges / chamfer_edges can ask for the vertical edges")
# "Fillet the four exterior vertical edges of 'Base'" is what both stalled
# plans asked for -- 20260912_133121 step 5 and 20260911_143823's last step --
# and `where` was ('all', 'top', 'bottom'), so neither could be expressed. Both
# were hand-written instead and both failed on API guesses. EXECUTED against a
# stub carrying real edge geometry, because an AST check that finds a
# comparison is satisfied by a selection that picks the wrong edges.


class _EBB:
    """An edge or body bounding box, stated in mm and held in Fusion's cm."""

    def __init__(self, lo, hi):
        self.minPoint = _BBP(*(v / 10.0 for v in lo))
        self.maxPoint = _BBP(*(v / 10.0 for v in hi))


def _edge(lo, hi):
    return types.SimpleNamespace(boundingBox=_EBB(lo, hi))


def _box_edges(hx, hy, z0, z1):
    """The 12 edges of one axis-aligned box: 8 horizontal, 4 vertical."""
    out = []
    for z in (z0, z1):
        out.append(_edge((-hx, -hy, z), (hx, -hy, z)))
        out.append(_edge((-hx, hy, z), (hx, hy, z)))
        out.append(_edge((-hx, -hy, z), (-hx, hy, z)))
        out.append(_edge((hx, -hy, z), (hx, hy, z)))
    for sx in (-1, 1):
        for sy in (-1, 1):
            out.append(_edge((sx * hx, sy * hy, z0), (sx * hx, sy * hy, z1)))
    return out


def _box_edges_at(cx, cy, hx, hy, z0, z1):
    """The same twelve edges, about a centre that is not the origin."""
    return [_edge((lo[0] + cx, lo[1] + cy, lo[2]),
                  (hi[0] + cx, hi[1] + cy, hi[2]))
            for lo, hi in [((e.boundingBox.minPoint.x * 10.0,
                             e.boundingBox.minPoint.y * 10.0,
                             e.boundingBox.minPoint.z * 10.0),
                            (e.boundingBox.maxPoint.x * 10.0,
                             e.boundingBox.maxPoint.y * 10.0,
                             e.boundingBox.maxPoint.z * 10.0))
                           for e in _box_edges(hx, hy, z0, z1)]]


def _pick_run(aid, where, edges, lo=(-40, -30, 0), hi=(40, 30, 43), amount=2):
    """Run the real template and report WHICH edges it selected."""
    body = types.SimpleNamespace(name="Box")
    body.boundingBox = _EBB(lo, hi)
    body.edges = _Count(edges)
    body.faces = _Count([object()] * 11)

    def _add(_inp):
        body.faces = _Count([object()] * 34)      # a fillet that took

    feats = types.SimpleNamespace(
        createInput=lambda *a, **k: types.SimpleNamespace(
            addConstantRadiusEdgeSet=lambda *a, **k: None,
            setToEqualDistance=lambda *a, **k: None),
        add=_add)
    root = types.SimpleNamespace(
        bRepBodies=_Count([body]),
        features=types.SimpleNamespace(filletFeatures=feats,
                                       chamferFeatures=feats))
    adsk_ = types.SimpleNamespace(core=types.SimpleNamespace(
        ObjectCollection=types.SimpleNamespace(createWithArray=lambda xs: xs)))
    key = "radius_mm" if aid == "fillet_edges" else "distance_mm"
    printed = []
    code = fusion_actions.render(
        fusion_actions.get(aid),
        {"body_name": "Box", key: amount, "where": where})
    g = {"root": root, "adsk": adsk_, "val_mm": lambda v: v,
         "mm": lambda v: v / 10.0,
         "print": lambda *a, **k: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(code, g)
    except ValueError as exc:
        return None, None, printed, str(exc)
    return g.get("picked"), g.get("_desc"), printed, None


def _xy(e):
    """An edge's centre in the plan, in mm, for identifying which one it is."""
    b = e.boundingBox
    return (round((b.minPoint.x + b.maxPoint.x) * 5.0, 3),
            round((b.minPoint.y + b.maxPoint.y) * 5.0, 3))


def _runs_in_z(e):
    b = e.boundingBox
    return (b.maxPoint.z - b.minPoint.z > 1e-9
            and abs(b.maxPoint.x - b.minPoint.x) < 1e-9
            and abs(b.maxPoint.y - b.minPoint.y) < 1e-9)


_PLAIN = _box_edges(40, 30, 0, 43)
# A SHELLED box: the cavity carries four more vertical corners, nearer the
# axis. This is the shape both stalled plans were working on and the shape the
# split exists for -- rounding the inner and outer corner of a thin wall at the
# same radius makes the two rounds meet and consume it.
_SHELLED = _PLAIN + _box_edges(37, 27, 3, 43)

for _aid in ("fillet_edges", "chamfer_edges"):
    _picked, _desc, _out, _err = _pick_run(_aid, "vertical", _PLAIN)
    check(f"{_aid}: `vertical` takes the four verticals of a plain box",
          _err is None and _picked is not None and len(_picked) == 4
          and sorted(_xy(e) for e in _picked)
          == [(-40.0, -30.0), (-40.0, 30.0), (40.0, -30.0), (40.0, 30.0)],
          f"{_err or (_picked and [_xy(e) for e in _picked])}")
    check(f"  ...{_aid}: and every one of them really runs along Z",
          _picked is not None and all(_runs_in_z(e) for e in _picked))

    _picked, _desc, _out, _err = _pick_run(_aid, "vertical", _SHELLED)
    check(f"{_aid}: `vertical` on a SHELLED box takes the cavity's four too",
          _err is None and _picked is not None and len(_picked) == 8,
          f"{_err or (_picked and len(_picked))}")

    _picked, _desc, _out, _err = _pick_run(_aid, "outer_vertical", _SHELLED)
    check(f"{_aid}: `outer_vertical` takes ONLY the outside four",
          _err is None and _picked is not None and len(_picked) == 4
          and sorted(_xy(e) for e in _picked)
          == [(-40.0, -30.0), (-40.0, 30.0), (40.0, -30.0), (40.0, 30.0)],
          f"{_err or (_picked and sorted(_xy(e) for e in _picked))}")
    check(f"  ...{_aid}: and says how many of how many it took",
          _desc is not None and "4 of 8 vertical" in _desc, str(_desc))
    check(f"  ...{_aid}: and the printed line carries that description",
          any("4 of 8 vertical" in ln for ln in _out), str(_out))

    # THE NEW VALUES NEVER TAKE A HORIZONTAL. That is the failure with a run
    # behind it -- 20260912_133121's hand-written version hunted corner edges
    # and found zero -- and it is the one an AST check cannot see.
    for _w in ("vertical", "outer_vertical"):
        _picked, _, _, _err = _pick_run(_aid, _w, _SHELLED)
        check(f"  ...{_aid}: `{_w}` takes no horizontal edge",
              _err is None and _picked is not None
              and all(_runs_in_z(e) for e in _picked))

    # A body with no vertical edge at all -- a revolve -- must REFUSE rather
    # than fillet nothing and report success, the guard this pair already has.
    _picked, _, _, _err = _pick_run(_aid, "vertical", _box_edges(40, 30, 0, 0))
    check(f"{_aid}: `vertical` on a body with none is refused, not silent",
          _err is not None and "no edges matched" in _err, str(_err))
    # ASSERT ON WHAT ONLY _desc CAN PRODUCE. Written as `"vertical" in _err`
    # this passed with the description dropped from the message outright,
    # because the refusal interpolates `where=vertical` anyway -- the vacuity
    # this file keeps recording, caught by mutating rather than by reading.
    check(f"  ...{_aid}: and the refusal says how many of how many it found",
          _err is not None and "0 of 12 edges" in _err, str(_err))

    # `all` AND `top` ARE UNCHANGED, byte for byte. `top` never had `bottom`'s
    # bug: it tests minPoint.z against max(minPoint.z), and a vertical edge's
    # minPoint sits at the BOTTOM, so it has never matched one.
    _picked, _, _, _err = _pick_run(_aid, "all", _PLAIN)
    check(f"{_aid}: `all` still takes every edge", _err is None
          and _picked is not None and len(_picked) == 12, str(_err))
    _picked, _, _, _err = _pick_run(_aid, "top", _PLAIN)
    check(f"{_aid}: `top` still takes the four top edges", _err is None
          and _picked is not None and len(_picked) == 4
          and not any(_runs_in_z(e) for e in _picked), str(_err))

    # `bottom` IS THE BASE PLANE, and until this round it was not: a vertical
    # edge's minPoint.z is the body's own low water mark, so testing the low
    # end took all four verticals with the base -- 8 edges on a plain box,
    # measured live at 8 on a shelled one too.
    _picked, _desc, _, _err = _pick_run(_aid, "bottom", _PLAIN)
    check(f"{_aid}: `bottom` takes the base plane and NOT the verticals",
          _err is None and _picked is not None and len(_picked) == 4
          and not any(_runs_in_z(e) for e in _picked),
          f"{_err or (_picked and len(_picked))}")
    check(f"  ...{_aid}: and every one of them lies AT the base",
          _picked is not None
          and all(abs(e.boundingBox.maxPoint.z) < 1e-9 for e in _picked))
    check(f"  ...{_aid}: and says how many of how many it took",
          _desc is not None and "4 of 12 edges" in _desc, str(_desc))

    # A SHELLED body's cavity floor is NOT the base plane -- it stands a wall
    # above it -- so the count stays four out of twenty-four rather than
    # collecting the inner rectangle as well.
    _picked, _, _, _err = _pick_run(_aid, "bottom", _SHELLED)
    check(f"{_aid}: `bottom` on a shelled box is still only the outer base",
          _err is None and _picked is not None and len(_picked) == 4
          and not any(_runs_in_z(e) for e in _picked),
          f"{_err or (_picked and len(_picked))}")

    # THE PAIRING RUN 20260916_220103 COULD NOT MAKE. Its builder answered the
    # collapse guard with `where=bottom` and then `where=outer_vertical` on the
    # same body, which is a sensible finishing sequence, and the second came
    # back FILLET_NO_EDGE_FOUND -- the first had already rounded the verticals.
    # Nothing about a body changes between two picks, so the test is that the
    # two selections are DISJOINT and neither is empty.
    _first, _, _, _e1 = _pick_run(_aid, "bottom", _SHELLED)
    _second, _, _, _e2 = _pick_run(_aid, "outer_vertical", _SHELLED)
    check(f"{_aid}: `bottom` then `outer_vertical` leaves the second work",
          _e1 is None and _e2 is None and _first and _second
          and not ({id(e) for e in _first} & {id(e) for e in _second}),
          f"{_e1 or _e2 or (len(_first or []), len(_second or []))}")

    # A BODY WITH NO FLAT BASE -- four verticals and a top, the shape a cone on
    # its apex leaves -- used to chamfer whatever hung down to the low water
    # mark. It reaches the empty-selection guard now, which names what it
    # looked for instead of quietly finishing the wrong edges.
    _no_base = [e for e in _box_edges(40, 30, 0, 43)
                if e.boundingBox.maxPoint.z > 1e-9]
    _picked, _, _, _err = _pick_run(_aid, "bottom", _no_base)
    check(f"{_aid}: `bottom` on a body with no flat base is refused",
          _err is not None and "no edges matched" in _err
          and "0 of 8 edges" in _err, str(_err))

# A BODY THAT IS NOT CENTRED ON THE ORIGIN, which is the case every fixture
# above is blind to: on a centred box the origin IS the body's axis, so
# measuring the radius from either gives the same answer and "measure from the
# origin" passed everything. It is also no longer hypothetical -- center_x_mm
# and center_y_mm are what put a block here in the first place.
_OFFSET = (_box_edges_at(100, 50, 40, 30, 0, 43)
           + _box_edges_at(100, 50, 37, 27, 3, 43))
for _aid in ("fillet_edges", "chamfer_edges"):
    _picked, _desc, _, _err = _pick_run(_aid, "outer_vertical", _OFFSET,
                                        lo=(60, 20, 0), hi=(140, 80, 43))
    check(f"{_aid}: `outer_vertical` works on a block placed off the origin",
          _err is None and _picked is not None and len(_picked) == 4
          and sorted(_xy(e) for e in _picked)
          == [(60.0, 20.0), (60.0, 80.0), (140.0, 20.0), (140.0, 80.0)],
          f"{_err or (_picked and sorted(_xy(e) for e in _picked))}")


# ONE PICKER, NOT TWO COPIES. The pair has drifted before -- chamfer_edges
# shipped without the empty-selection guard its sibling had -- so the rule they
# both state is one constant, and this asserts they really do share it rather
# than that each happens to say the same thing today.
_fil_t = ast.parse(_safe_render("fillet_edges"))
_cha_t = ast.parse(_safe_render("chamfer_edges"))


def _picker_src(tree):
    return [ast.dump(n) for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == "_pick_edges"]


check("fillet_edges and chamfer_edges share ONE edge picker",
      _picker_src(_fil_t) and _picker_src(_fil_t) == _picker_src(_cha_t),
      "the pair has drifted before")

# The collapse message has been telling builders to "narrow `where` to the
# outer edges" since PR #179, naming a value that did not exist -- the
# note-promises-what-the-template-cannot-build defect, in an error string.
check("the collapse message now names a `where` value that EXISTS",
      all(w in fusion_actions.get(a).slot("where").choices
          for a in ("fillet_edges", "chamfer_edges")
          for w in ("vertical", "outer_vertical")))


# ── EVERY action must check its own outcome, which is what run_actions rests on
section("no action reports success without reading something back")

# `run_actions` stops a batch at the first action that "did not do what it
# said", and that guarantee is worth exactly as much as the templates' own
# guards. Auditing them found FOUR with nothing after the feature was created:
#
#   chamfer_edges    no empty-selection guard and no outcome guard, while its
#                    sibling fillet_edges has both — added because a reported
#                    mug came back with square corners. The fix never reached
#                    the MORE requested of the pair (32 chamfer steps in the
#                    logged record against 29 fillets).
#   combine          printed `bodies now N` and compared it with nothing. A
#                    join between two solids that do not share a volume leaves
#                    BOTH bodies and the target's volume unmoved — the defect
#                    reported three times as "the handle doesn't meet the body".
#   loft             the only template in the catalog that printed a number and
#                    asserted none, while its own first comment warns that two
#                    sections on one plane loft to nothing.
#   user_parameters  printed `name = value mm` whether the write took or not.
#                    `20260728_224517` is the run where the plan's numbers never
#                    landed and every reviewer downstream read the previous
#                    design's table.
#
# A LINE-ORDER heuristic, and stated as one: a raise below the last mutating
# call is a guard that can only have run after Fusion did the work. It cannot
# tell a good guard from a weak one — the four checks below do that for the
# four just written — but it does catch the shape that has now cost this
# project four separate silent successes, and it catches it for an action
# added next year without anyone remembering to look.
# Deliberately WIDE. A narrow set is how this check would quietly tune itself
# to pass: any real mutation it does not know about moves the "last work" line
# earlier, and a guard sitting above the real work then counts as sitting
# below it. Widening it from four names to these ten is what surfaced the one
# exemption below, which a narrow set had hidden by accident rather than by
# decision.
_MUTATORS = {"add", "addSimple", "addByCenterRadius", "addByTwoPoints",
             "addByThreePoints", "addFillet", "addNewComponent",
             "moveToComponent", "copyToComponent", "deleteMe"}

#: Actions whose LAST mutating call is deliberately unguarded, by id and with
#: the reason. `unfile_component` does check its outcome — it raises when the
#: bodies did not come back to the root — and then removes the empty part as a
#: tidy-up, whose failure is reported as a NOTE on purpose: by then the bodies
#: are already where the caller needed them, so raising would turn a completed
#: repair into a dead build. Adding to this needs the same kind of argument.
_UNGUARDED_TAIL_OK = {"unfile_component"}


def _guards_after_work(code: str) -> bool:
    tree = ast.parse(code)
    last = max((n.lineno for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in _MUTATORS), default=0)
    return any(n.lineno > last for n in ast.walk(tree)
               if isinstance(n, ast.Raise))


check("the scanner would SEE a guardless template",
      not _guards_after_work("body = root.bRepBodies.item(0)\n"
                             "if body is None:\n    raise ValueError('x')\n"
                             "root.features.filletFeatures.add(inp)\n"
                             "print('done')\n"),
      "a check that cannot find the defect it exists for is worth nothing")
check("  ...and would pass one that reads back",
      _guards_after_work("root.features.filletFeatures.add(inp)\n"
                         "if body.faces.count <= before:\n"
                         "    raise ValueError('nothing rounded')\n"))

_unguarded = sorted(a for a in fusion_actions.ids()
                    if a not in _UNGUARDED_TAIL_OK
                    and not _guards_after_work(_safe_render(a)))
check(f"all {len(fusion_actions.ids())} actions raise after doing the work",
      not _unguarded,
      f"{_unguarded} report success without reading anything back — which is "
      f"the one thing `run_actions` assumes when it stops a batch")

# The exemption must stay an exemption for the stated reason, not a habit: the
# one action on it still has to check that its real work landed, just not that
# its tidy-up did.
_unfile = _safe_render("unfile_component")
check("the exempted action still raises on the work that MATTERS",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and {"after", "before"} <= {d.id for d in ast.walk(n.test)
                                      if isinstance(d, ast.Name)}
          for n in ast.walk(ast.parse(_unfile))),
      "unfile_component is exempt for its TIDY-UP, not for its outcome")
check("  ...and only its tidy-up is allowed to be a note",
      "NOTE:" in _unfile.split("occ.deleteMe()")[1],
      "the delete is reported, never raised — the bodies are already back")

# ── and the four just written, each asserted on what it actually compares ───

_cham = ast.parse(_safe_render("chamfer_edges"))
check("chamfer_edges refuses an empty edge selection",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and "picked" in {d.id for d in ast.walk(n.test)
                           if isinstance(d, ast.Name)}
          for n in ast.walk(_cham)),
      "`where` defaults to bottom here, so picking nothing is the LIKELY case")
check("  ...and asserts the chamfer actually cut something",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and {"faces_after", "faces_before"} <=
          {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(_cham)),
      "the same guard fillet_edges carries, on the more-requested action")

_comb = _safe_render("combine")
_ctree2 = ast.parse(_comb)
check("combine compares the body count against what it was BEFORE",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and {"bodies_after", "bodies_before"} <=
          {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(_ctree2)),
      "a join that fused nothing leaves both bodies and the same count")
check("  ...and names the cause a boolean cannot fix by retrying",
      "do not SHARE A VOLUME" in _comb and "will not help" in _comb)
check("  ...and re-looks the target up by NAME after a cut",
      "itemByName" in _comb.split("comb.add(inp)")[1],
      "a cut can sever the target, and the old handle stops naming it")


# ── combine can NAME its result, and the name is read back ───────────────────
# 13 of the 21 [combine] steps in the logged record write "join 'Base' and
# 'Cup' into one body 'BaseCup'" and 9 of those names are used by a later step,
# while the template left the survivor called 'Base'. 20260905_205055 died on
# `no body named 'BaseCup'` and spent its next step hand-writing a rename.
# EXECUTED against a stub that disambiguates a taken name the way Fusion does
# ('MugBody' -> 'MugBody (1)'), because a rename that merely printed success is
# the shape this catalog keeps paying for.
def _run_combine(args, names=("Base", "Cup"), disambiguate=False):
    class _Props:
        def __init__(self, v):
            self.volume = v

    class _Body:
        def __init__(self, bodies, name, vol):
            self._bodies, self._name = bodies, name
            self.physicalProperties = _Props(vol)

        @property
        def name(self):
            return self._name

        @name.setter
        def name(self, new):
            taken = any(b is not self and b._name == new
                        for b in self._bodies._items)
            self._name = new + " (1)" if (taken or disambiguate) else new

    class _Bodies:
        def __init__(self):
            self._items = []

        def itemByName(self, n):
            return next((b for b in self._items if b._name == n), None)

        @property
        def count(self):
            return len(self._items)

        def __iter__(self):
            return iter(list(self._items))

    class _Coll:
        def __init__(self):
            self._items = []

        def add(self, x):
            self._items.append(x)

    class _Input:
        def __init__(self, target, tools):
            self.target, self.tools = target, tools
            self.operation = None
            self.isKeepToolBodies = True

    class _Combines:
        def createInput(self, target, tools):
            return _Input(target, tools)

        def add(self, inp):
            for t in inp.tools._items:
                bodies._items.remove(t)
                inp.target.physicalProperties.volume += (
                    t.physicalProperties.volume
                    if inp.operation == "join" else -1.0)

    class _NS:
        pass

    bodies = _Bodies()
    for n in names:
        bodies._items.append(_Body(bodies, n, 10.0))
    root = _NS()
    root.bRepBodies = bodies
    root.features = _NS()
    root.features.combineFeatures = _Combines()
    adsk = _NS()
    adsk.core = _NS()
    adsk.core.ObjectCollection = _NS()
    adsk.core.ObjectCollection.create = staticmethod(_Coll)
    adsk.fusion = _NS()
    adsk.fusion.FeatureOperations = _NS()
    for op in ("Join", "Cut", "Intersect"):
        setattr(adsk.fusion.FeatureOperations, f"{op}FeatureOperation",
                op.lower())
    script = fusion_actions.render(fusion_actions.get("combine"), args)
    printed = []
    env = {"root": root, "adsk": adsk,
           "print": lambda *a, **k: printed.append(" ".join(map(str, a)))}
    try:
        exec(compile(script, "<combine>", "exec"), env)
    except Exception as exc:                                    # noqa: BLE001
        return [b._name for b in bodies], printed, exc
    return [b._name for b in bodies], printed, None


_JOIN = {"target_body": "Base", "tool_body": "Cup", "operation": "join"}
_names, _out, _exc = _run_combine({**_JOIN, "result_name": "BaseCup"})
check("combine with result_name leaves ONE body carrying the new name",
      _exc is None and _names == ["BaseCup"], f"{_names} {_exc}")
_names, _out, _exc = _run_combine(dict(_JOIN))
check("  ...and without one, the survivor keeps the TARGET's name as before",
      _exc is None and _names == ["Base"], f"{_names} {_exc}")
_names, _out, _exc = _run_combine({**_JOIN, "result_name": "Lid"},
                                  names=("Base", "Cup", "Lid"))
check("  ...refuses a result name another body already holds",
      isinstance(_exc, ValueError) and "already has that name" in str(_exc)
      and "Base" in _names, f"{_names} {_exc}")
_names, _out, _exc = _run_combine({**_JOIN, "result_name": "BaseCup"},
                                  disambiguate=True)
check("  ...and catches a rename Fusion disambiguated instead of trusting it",
      isinstance(_exc, ValueError) and "disambiguated" in str(_exc),
      f"{_names} {_exc}")
_names, _out, _exc = _run_combine({**_JOIN, "result_name": "Base"})
check("  ...and naming the result what it is already called is a no-op",
      _exc is None and _names == ["Base"], f"{_names} {_exc}")
check("  ...and the planner is told the result keeps the TARGET's name "
      "unless the step gives it a new one",
      "keeps the TARGET" in fusion_actions.get("combine").planner_note)

_loft = _safe_render("loft")
check("loft asserts the closed-form frustum volume",
      "expected" in _loft and "math.pi" in _loft
      and any(isinstance(n, ast.Raise) for n in ast.walk(ast.parse(_loft))),
      "two circles on parallel planes ARE a frustum — the volume is exact")
check("  ...and names the two sections landing on one plane",
      "SAME plane" in _loft,
      "the template's own first comment warns about it and nothing checked")

_params = _safe_render("user_parameters")
check("user_parameters reads every value back after writing it",
      "landed" in _params and "itemByName" in _params.split("existing.expression")[1],
      "assigning rather than adding fixed half of 20260728_224517; nothing "
      "checked that the assignment took")
check("  ...and compares it with what the plan asked for",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and "got" in {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(ast.parse(_params))))

# cut_pocket checked only that it removed SOMETHING. A 60x60 rectangle on a
# 85 mm rim reaches 42.4 mm at its corners and 30 mm at its edges, so it missed
# the rim everywhere except four corners and bit four notches out of it.
_pocket = _safe_render("cut_pocket")
_ptree = ast.parse(_pocket)
check("cut_pocket measures what it removed against the pocket it describes",
      any(isinstance(n, ast.Assign)
          and any(isinstance(t, ast.Name) and t.id == "expected"
                  for t in n.targets) for n in ast.walk(_ptree)),
      "removing *something* is not removing the pocket")
check("  ...and raises when most of it cut air",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and {"removed", "expected"} <=
          {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(_ptree)))

# The arithmetic behind the notches, pinned so the explanation cannot drift.
check("a 60x60 pocket really does reach past a 85 mm rim's inner wall",
      abs(((60 ** 2 + 60 ** 2) ** 0.5) / 2.0 - 42.426) < 0.01
      and 42.426 > (85 / 2.0 - 3.0),
      "corners at 42.43 mm, rim annulus 39.5-42.5 mm: four notches")


section("curves are DRAWN into sketches, not filleted on afterwards")

_rect0 = fusion_actions.render(fusion_actions.get("extrude_rectangle"),
                               {**SAMPLE["extrude_rectangle"],
                                "corner_r_mm": 0})
_rect8 = fusion_actions.render(fusion_actions.get("extrude_rectangle"),
                               {**SAMPLE["extrude_rectangle"],
                                "corner_r_mm": 8})
check("a square footprint and a rounded one render differently",
      _rect0 != _rect8, "the corner_r_mm slot must reach the template")
check("  ...and both survive the real preflight",
      llm.check_script(_rect0) is None and llm.check_script(_rect8) is None,
      str(llm.check_script(_rect8))[:120])

# `coord`, not `mm`: 0 is the legal "leave them square" value and kind `mm`
# refuses anything <= 0, which would make a plain box unbuildable.
check("corner_r_mm accepts 0 — a square box is still expressible",
      fusion_actions.get("extrude_rectangle").slot("corner_r_mm").kind == "coord")

_rtree = ast.parse(_rect8)
# addFillet's radius is a RAW FLOAT IN INTERNAL CENTIMETRES, like createByReal.
# Passing the millimetre figure builds a corner ten times too big and Fusion
# reports success — the silent-10x family this codebase calls its worst bug.
_ff = [n for n in ast.walk(_rtree)
       if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
       and n.func.attr == "addFillet"]
check("the sketch fillet is called once, on the arcs collection", len(_ff) == 1)
check("  ...and its radius goes through mm(), never a bare millimetre figure",
      bool(_ff) and isinstance(_ff[0].args[-1], ast.Call)
      and getattr(_ff[0].args[-1].func, "id", "") == "mm",
      "a raw number here is R60 for an intended R6")
check("  ...and the corner count is asserted, not assumed",
      any(isinstance(n, ast.If) and any(isinstance(r, ast.Raise)
                                        for r in ast.walk(n))
          and "arcs" in {d.id for d in ast.walk(n.test) if isinstance(d, ast.Name)}
          for n in ast.walk(_rtree)),
      "four corners asked for must be four arcs drawn")

# addFillet TRIMS the two lines it joins, so a list captured before the first
# corner goes stale. The loop has to re-read the collection each time.
check("the line collection is re-read between corners",
      _rect8.count("sk.sketchCurves.sketchLines") >= 1
      and "for _ in range(4)" in _rect8,
      "a stale line list silently rounds only the first corner")


def _drive_rect(**over):
    args = {**SAMPLE["extrude_rectangle"], **over}
    code = fusion_actions.render(fusion_actions.get("extrude_rectangle"), args)
    try:
        exec(compile(code, "<rect>", "exec"), {})
    except ValueError as exc:
        return ("guard", str(exc))
    except NameError:
        return ("accepted", "")
    except Exception as exc:                     # noqa: BLE001
        return (type(exc).__name__, str(exc))
    return ("no-raise", "")


check("a negative corner radius is refused before Fusion",
      _drive_rect(corner_r_mm=-3)[0] == "guard")
_kind, _msg = _drive_rect(corner_r_mm=60, length_mm=100, width_mm=80)
check("a radius that cannot fit the rectangle is refused",
      _kind == "guard" and "half the shorter side" in _msg, f"{_kind}: {_msg[:90]}")
check("  ...and the message names the range EDGE_TREATMENT asks for",
      _kind == "guard" and "0.05" not in _msg and "mm here" in _msg,
      "it should give the computed millimetre range, not the fraction")

section("an inside corner is matched to its outside one")

from agents.design_knowledge import EDGE_TREATMENT  # noqa: E402

check("the knowledge states the concentric-corner rule",
      "inside radius is the outside radius MINUS the wall" in EDGE_TREATMENT)
check("  ...and forbids the two being equal",
      "must never be equal" in EDGE_TREATMENT)
check("  ...and says what to do when the outside radius is under the wall",
      "square, and that is correct" in EDGE_TREATMENT,
      "no inner radius to give is not the same as forgetting one")
check("the knowledge tells the planner to draw curvature in, not add it after",
      "DRAW THE CURVE, DO NOT ADD IT LATER" in EDGE_TREATMENT)

# The rule has to reach the agents that act on it, not just live in the module.
from agents.design_knowledge import (  # noqa: E402
    DESIGN_KNOWLEDGE as _DK, DESIGN_REVIEW_RUBRIC as _RR)
check("the planner is told the rule", "MINUS the wall" in _DK)
check("  ...and so are the reviewers that judge the result",
      "MINUS the wall" in _RR)


# ═══════════════════════════════════════════════════════════════════════════
section("flute_band — the signature move nothing could build")
# ═══════════════════════════════════════════════════════════════════════════
# `SIGNATURE_MOVES` asks four families for a band of flutes, a knurl or a rib
# ring, and every one of them is N copies around an axis. Only a RECTANGULAR
# pattern existed, so the one move the knowledge names as its worked example of
# a good signature was unbuildable through the catalog.
#
# The arithmetic is executed rather than read. Every circle the template draws
# is captured, so where the cutter axis lands is asserted against the number
# the geometry actually requires, not against the comment claiming it.

import math as _math  # noqa: E402


def _run_flutes(bodies=(1, 1), volumes=(120000.0, 118000.0), genus=(0, 0),
                r_actual_mm=42.5, profiles=None, **over):
    """Execute the rendered template against a stub Fusion. Returns the circles."""
    args = {**SAMPLE["flute_band"], **over}
    circles, printed = [], []
    sections, lofted, extruded = [], [], []
    _how = {"sections": sections, "lofted": lofted, "extruded": extruded}
    _run_flutes.last = _how
    n_wanted = int(args["count"]) if profiles is None else profiles

    class Box:
        minPoint = _Stub()
        maxPoint = _Stub()

    box = Box()
    box.minPoint.x = box.minPoint.y = -r_actual_mm / 10.0
    box.maxPoint.x = box.maxPoint.y = r_actual_mm / 10.0
    box.minPoint.z, box.maxPoint.z = 0.0, 9.5

    class Faces:
        """Iterable AND countable — `_genus_of` needs both off the same object."""

        def __init__(self, loops, how_many):
            face = _Stub()
            face.loops.count = loops
            self._items = [face]
            self.count = how_many

        def __iter__(self):
            return iter(self._items)

    def _brep(g):
        # Euler-Poincare read BACKWARDS, so `_genus_of` in the template
        # computes the genus rather than being handed it. The template solves
        #     2G = 2S - (V - E + 2F - L)
        # so the loop count that produces a wanted G is
        #     L = 2G - 2S + V - E + 2F
        # A first draft rearranged this wrongly, produced a NEGATIVE loop count
        # and made `_genus_of` return None — at which point the guard under
        # test cannot fire for a reason that has nothing to do with the guard.
        v, e, f, s = 8, 12, 6, 1
        b = _Stub()
        b.vertices.count, b.edges.count = v, e
        b.shells.count = s
        b.faces = Faces(2 * g - 2 * s + v - e + 2 * f, f)
        return b

    vols = iter(list(volumes) + [volumes[-1]] * 4)

    class Body:
        name = args["body_name"]
        boundingBox = box

        def __init__(self, which=0):
            src = _brep(genus[which])
            self.vertices, self.edges = src.vertices, src.edges
            self.faces, self.shells = src.faces, src.shells

        @property
        def physicalProperties(self):
            p = _Stub()
            p.volume = next(vols) / 1000.0
            return p

    counts = iter(list(bodies) + [bodies[-1]] * 8)

    class Bodies:
        def __iter__(self):
            return iter([Body(0)])

        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return Body(1)

    class Circles:
        def addByCenterRadius(self, centre, radius):
            circles.append((centre, radius))

    class Profiles:
        """Iterable AND countable, which is what the template asks of it."""

        def __init__(self, how_many):
            self._items = [_Stub() for _ in range(how_many)]
            self.count = how_many

        def __iter__(self):
            return iter(self._items)

    class Sketch:
        def __init__(self):
            self.sketchCurves = _Stub()
            self.sketchCurves.sketchCircles = Circles()
            self.profiles = Profiles(n_wanted)

    class Sketches:
        def add(self, _plane):
            return Sketch()

    class LoftInput:
        def __init__(self):
            self.loftSections = _Stub()
            self.loftSections.add = lambda p: sections.append(p)

    class Lofts:
        def createInput(self, _op):
            return LoftInput()

        def add(self, _inp):
            lofted.append(len(sections))
            return _Stub()

    class Extrudes:
        def createInput(self, _profiles, _op):
            return _Stub()

        def add(self, _inp):
            extruded.append(True)
            return _Stub()

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches = Sketches()
    root.features.loftFeatures = Lofts()
    root.features.extrudeFeatures = Extrudes()
    env = {
        "root": root, "adsk": _Stub(),
        "p3d": lambda x, y: (x, y),
        "mm": lambda v: v / 10.0,
        "val_mm": lambda v: v,
        "profile_of": lambda sk, *a: sk,
        "print": lambda *a: printed.append(" ".join(str(x) for x in a)),
    }
    code = fusion_actions.render(fusion_actions.get("flute_band"), args)
    try:
        exec(compile(code, "<flutes>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return circles, printed, exc
    return circles, printed, None


# — the cut arithmetic. A Ø85 body fluted 1.5 deep with Ø6 cutters puts each
#   axis at 42.5 - 1.5 + 3 = 44.0, so the cutter's INNER edge reaches
#   42.5 - 1.5 = 41.0. That inner edge is the depth; the axis is not.
_circles, _lines, _err = _run_flutes()
check("the cut band builds without raising", _err is None, f"{_err}")
check("...one circle per flute", len(_circles) == 10, f"{len(_circles)}")
_radii = [_math.hypot(c[0][0], c[0][1]) for c in _circles]
# `all()` over an empty list is True, so each of these states the count it
# expects as well as the property — the vacuity CLAUDE.md keeps recording, and
# it was live here on the first draft: two of these passed on zero circles.
check("...every flute sits on one circle of radius r_surface - depth + r_flute",
      len(_radii) == 10 and all(abs(r - 44.0) < 1e-6 for r in _radii),
      f"{sorted(set(_radii))[:3]}")
check("...so the cutter's INNER edge is exactly `depth` inside the surface",
      abs((44.0 - 3.0) - (42.5 - 1.5)) < 1e-9)
_angles = sorted(round(_math.degrees(_math.atan2(c[0][1], c[0][0])) % 360, 6)
                 for c in _circles)
check("...and they are evenly spaced round the full turn",
      len(_angles) == 10 and all(abs((_angles[i + 1] - _angles[i]) - 36.0) < 1e-6
                                 for i in range(len(_angles) - 1)), f"{_angles}")
check("...the radius goes through mm() exactly once, as a RADIUS",
      len(_circles) == 10 and all(abs(c[1] - 0.3) < 1e-9 for c in _circles),
      f"{_circles[:1]}")

# — the raise arithmetic runs the other way: the rib's OUTER edge is what
#   stands `depth` proud, so the axis moves out rather than in.
_circles, _lines, _err = _run_flutes(volumes=(120000.0, 121500.0),
                                     operation="raise", flute_dia_mm=6,
                                     depth_mm=2)
check("the raised band builds", _err is None, f"{_err}")
check("...with the axis at r_surface + depth - r_flute",
      len(_circles) == 10
      and all(abs(_math.hypot(c[0][0], c[0][1]) - 41.5) < 1e-6 for c in _circles),
      f"{len(_circles)} circles")

# — a rib cannot stand further proud than its own diameter without leaving the
#   surface behind. `groove` learned this against real Fusion as a floating
#   band and a body count of 2; here it is refused before the solve.
_c, _l, _err = _run_flutes(operation="raise", flute_dia_mm=3, depth_mm=3)
check("a rib as deep as it is wide is REFUSED, not built loose",
      _err is not None and "loose bodies" in str(_err), f"{_err}")

# — the guards that separate a band from something else entirely.
# Both of these assert the MESSAGE, not merely that something raised. On the
# first draft the stub itself was broken, and "an exception happened" passed
# them while every real check in the section failed.
_c, _l, _err = _run_flutes(count=2)
check("two flutes is a pocket, not a band",
      _err is not None and "3 to 64" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(count=200)
check("200 flutes is refused rather than solved one by one",
      _err is not None and "3 to 64" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(from_z_mm=70, to_z_mm=30)
check("a band with its top below its bottom is refused",
      _err is not None and "no height" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(from_z_mm=300, to_z_mm=340)
check("a band clear of the body is refused rather than cutting air",
      _err is not None and "lies outside" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(surface_dia_mm=200)
check("a stated diameter wider than the body is refused",
      _err is not None and "never wider" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(depth_mm=50)
check("flutes deeper than the radius would meet at the axis, and are refused",
      _err is not None and "nothing left in the middle" in str(_err), f"{_err}")

# — OVERLAPPING FLUTES MERGE, and nothing downstream can see it: the volume
#   still moves and the body count still holds, so the part comes out with
#   fewer flutes than were asked for and every measured check passes it.
_c, _l, _err = _run_flutes(profiles=6)
check("flutes that merged into fewer profiles are caught before the cut",
      _err is not None and "overlap" in str(_err), f"{_err}")

# — the two silent-wrong-build guards, in the directions the volume cannot see.
_c, _l, _err = _run_flutes(bodies=(1, 2))
check("a band that severed the body is caught on the COUNT, before the volume",
      _err is not None and "body count" in str(_err), f"{_err}")
_c, _l, _err = _run_flutes(genus=(0, 1))
check("a flute that broke through the wall is caught on the GENUS",
      _err is not None and "went THROUGH" in str(_err), f"{_err}")
check("...which the volume moves the WRONG way for",
      _run_flutes(genus=(0, 1))[2] is not None
      and _run_flutes(volumes=(120000.0, 120000.0))[2] is not None,
      "a deeper breach removes MORE material, so a volume bound cannot see it")

# — and it deliberately does not touch Fusion's pattern API. That is not
#   incidental: `pattern_rectangular` records this installation returning 6
#   elements for a 2x1 request, with no project code in the way.
_src = fusion_actions.render(fusion_actions.get("flute_band"),
                             SAMPLE["flute_band"])
check("the band places its own flutes instead of asking Fusion to pattern them",
      "PatternFeatures" not in _src and "patternElements" not in _src)

# — the planner has to be able to find it, or it may as well not exist.
check("the planner view names the move the knowledge asks for",
      "flute" in fusion_actions.planner_view().lower())
from agents.design_knowledge import SIGNATURE_MOVES as _SM  # noqa: E402
check("...and the knowledge that asks for it is still asking",
      "flute" in _SM.lower())

# ── THE SURFACE MOVES ACROSS THE BAND ───────────────────────────────────────
# A band is long. `groove`'s ring is a few mm tall and one diameter is nearly
# right for it; a grip band or a run of vertical flutes crosses a real change
# of diameter, and a cylinder cut at one radius is at the stated depth in
# exactly one place along it — fading off the surface at one end and reaching
# through the wall at the other, with the volume moving either way so nothing
# downstream can see it. On a Coca-Cola style contour bottle the radius moves
# by more than twice a 1.5 mm flute's depth over the fluted height.
_c, _l, _err = _run_flutes(surface_dia_mm=None, surface_dia_bottom_mm=56,
                           surface_dia_top_mm=63, r_actual_mm=42.5)
_how = _run_flutes.last
check("a band whose two ends differ builds", _err is None, f"{_err}")
check("  ...as one loft per flute, never one straight extrude",
      _err is None and len(_how["lofted"]) == 10 and not _how["extruded"],
      f"{len(_how['lofted'])} loft(s), {len(_how['extruded'])} extrude(s)")
check("  ...each pairing exactly two sections",
      _err is None and len(_how["sections"]) == 20,
      f"{len(_how['sections'])} section(s) across {len(_how['lofted'])} loft(s)")
# THE DEPTH IS THE POINT. A loft that placed both ends at the same radius
# would build cleanly, report success and leave the flutes fading out — so
# the two circles must sit at the two radii the ends of the band actually
# have, each one depth in from its own surface.
_radii = sorted({round(math.hypot(*c[0]), 4) for c in _c})
check("  ...and the two ends sit at the radius THEIR OWN end of the band has",
      _err is None and _radii == [round(28.0 - 1.5 + 3.0, 4),
                                  round(31.5 - 1.5 + 3.0, 4)],
      f"{_radii} — wanted the cutter axis one depth in from Ø56 and from Ø63")
check("  ...so every flute is the stated depth at BOTH ends",
      _err is None
      and abs((min(_radii) - 3.0) - (28.0 - 1.5)) < 1e-9
      and abs((max(_radii) - 3.0) - (31.5 - 1.5)) < 1e-9,
      f"inner edges at {[round(r - 3.0, 4) for r in _radii]}, "
      f"surfaces at {[28.0, 31.5]}")
# A RAISED BAND FOLLOWS THE SURFACE THE OTHER WAY, and getting the sign wrong
# here sinks the ribs into the body at one end instead of standing them proud.
_c, _l, _err = _run_flutes(volumes=(120000.0, 121500.0), operation="raise",
                           surface_dia_mm=None, surface_dia_bottom_mm=56,
                           surface_dia_top_mm=63, flute_dia_mm=6, depth_mm=1.5)
_rr = sorted({round(math.hypot(*c[0]), 4) for c in _c})
check("a raised band on a taper stands proud of BOTH ends",
      _err is None and _rr == [round(28.0 + 1.5 - 3.0, 4),
                               round(31.5 + 1.5 - 3.0, 4)], f"{_rr}")

# The straight path must be untouched: it is the one that has a chance of
# having executed, and rerouting it for the benefit of a taper it does not
# have is the change `extrude_rectangle`'s base_z_mm was careful not to make.
_c, _l, _err = _run_flutes()
_how = _run_flutes.last
check("a band with one diameter still goes through ONE straight extrude",
      _err is None and len(_how["extruded"]) == 1 and not _how["lofted"],
      f"{len(_how['extruded'])} extrude(s), {len(_how['lofted'])} loft(s)")
check("  ...drawing its flutes once, not once per end",
      _err is None and len(_c) == 10, f"{len(_c)} circles")

# OVERLAP IS ANSWERED BY ARITHMETIC ON THE TAPERED PATH, because with one
# circle per sketch every profile count is 1 and Fusion has nothing to say
# about whether two flutes meet. Exact rather than heuristic: n equal circles
# centred on a circle of radius r are 2*r*sin(pi/n) apart along the chord and
# the nearest pair is always adjacent.
_c, _l, _err = _run_flutes(surface_dia_mm=None, surface_dia_bottom_mm=56,
                           surface_dia_top_mm=63, count=24, flute_dia_mm=9)
check("flutes that would overlap on a taper are refused before anything builds",
      _err is not None and "overlap each other on a taper" in str(_err),
      f"{_err}")
check("  ...naming the spacing there actually is",
      _err is not None and "centre-to-centre spacing" in str(_err), f"{_err}")

for _name, _over, _want in (
        ("only the bottom end", {"surface_dia_bottom_mm": 56},
         "only mean anything together"),
        ("only the top end", {"surface_dia_top_mm": 63},
         "only mean anything together"),
        ("both ends AND one diameter",
         {"surface_dia_bottom_mm": 56, "surface_dia_top_mm": 63,
          "surface_dia_mm": 60}, "State one or the other")):
    _c, _l, _err = _run_flutes(**_over)
    check(f"a band given {_name} is refused",
          _err is not None and _want in str(_err), f"{_err}")
# The widest-section guard has to cover BOTH ends, or a plan can state a
# diameter the body was never as wide as at one of them and be believed.
_c, _l, _err = _run_flutes(surface_dia_mm=None, surface_dia_bottom_mm=56,
                           surface_dia_top_mm=200)
check("a diameter the body was never as wide as is refused at either end",
      _err is not None and "to_z_mm" in str(_err) and "never wider" in str(_err),
      f"{_err}")



# ═══════════════════════════════════════════════════════════════════════════
section("revolve_profile can stack a second piece, and checks where it landed")
# ═══════════════════════════════════════════════════════════════════════════
# `20260818_183101` needed a neck on a body and this action could only stand a
# piece on z=0, so the builder hand-wrote the second revolve — and hand-writing
# it is where the sign convention gets lost. It counted the plan's numbers UP,
# which is how they read, while sketch-Y on xZ runs DOWN. The neck landed on
# the wrong side of the body's rim and the bottle came out a uniform cylinder
# with a sealed nub at one end and its mouth at the other.


def _run_revolve(landed=None, **over):
    """Execute the template; `landed` forces the (lo, hi) Fusion reports back."""
    args = {**SAMPLE["revolve_profile"], **over}
    pts, printed = [], []
    base = float(args.get("base_z_mm", 0.0))
    lo, hi = landed if landed else (base, base + args["height_mm"])

    body = _Stub()
    body.name = ""
    body.boundingBox.minPoint.z = lo / 10.0
    body.boundingBox.maxPoint.z = hi / 10.0
    body.physicalProperties.volume = 100.0
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    root = _Stub()
    root.features.revolveFeatures.add = lambda _inp: feat
    env = {"root": root, "adsk": _Stub(),
           "poly": lambda _sk, p: pts.extend(p),
           "profile_of": lambda *a: _Stub(), "val_deg": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("revolve_profile"), args)
    try:
        exec(compile(code, "<revolve>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return pts, printed, exc
    return pts, printed, None


# — the default is byte-for-byte the behaviour every existing plan relies on.
_pts, _l, _err = _run_revolve()
check("a piece with no base stated still stands on z=0",
      _err is None and len(_pts) == 4
      and [y for _x, y in _pts] == [0.0, 0.0, -95.0, -95.0],
      f"{_pts}")

# — and a stacked piece sketches BOTH its ends at negative sketch-y, offset by
#   the base. The bottle's own numbers: a 20 tall neck on a 199.3 body.
_pts, _l, _err = _run_revolve(base_z_mm=199.3, height_mm=20)
check("a stacked piece is offset by its base, still at NEGATIVE sketch-y",
      _err is None and [y for _x, y in _pts] == [-199.3, -199.3, -219.3, -219.3],
      f"{_pts}")
check("...so it stands ON the piece below rather than through the origin",
      _err is None and any("199.3..219.3" in ln for ln in _l), f"{_l}")

# — THE GUARD, and it is the half that matters. Printing the bounding box was
#   already the cheatsheet's advice and is not enforcement: the run that built
#   the bottle inside out printed one the whole way and nothing compared it
#   with anything. A revolve is exact, so a piece that came back mirrored about
#   z=0 is the sketch-Y sign being wrong — the one mistake here that builds
#   cleanly, reports success, and is invisible on any single untapered piece.
_pts, _l, _err = _run_revolve(base_z_mm=199.3, height_mm=20,
                              landed=(-219.3, -199.3))
check("a piece that came back MIRRORED about z=0 is refused, not reported",
      _err is not None and "sketch-Y sign is wrong" in str(_err), f"{_err}")
_pts, _l, _err = _run_revolve(base_z_mm=199.3, height_mm=20, landed=(0.0, 20.0))
check("...and so is one that ignored the base and stood on the origin",
      _err is not None and "asked to stand" in str(_err), f"{_err}")
check("a piece that landed where it was asked to raises nothing",
      _run_revolve(base_z_mm=50, height_mm=30)[2] is None)


# ═════════════════════════════════════════════════════════════════════════════
section("extrude_polygon converts across-flats before it draws anything")
# A hexagon is 15% wider across the corners than across the flats, and a part
# built from one figure read as the other is silently the wrong size: it
# builds cleanly, reports success, and no downstream check measures a facet.


def _run_polygon(volume=None, landed_z=None, **over):
    """Execute the template; `volume` forces what Fusion reports back, and
    `landed_z` the (low, high) mm it says the body stands at."""
    args = {**SAMPLE["extrude_polygon"], **over}
    pts, printed = [], []
    n, across = int(args["sides"]), args["across_mm"]
    R = ((across / 2.0) / math.cos(math.pi / n)
         if args.get("measured_across", "flats") == "flats" else across / 2.0)
    true_vol = (n / 2.0) * R * R * math.sin(2.0 * math.pi / n) * args["height_mm"]

    body = _Stub()
    body.name = ""
    body.physicalProperties.volume = (true_vol if volume is None
                                      else volume) / 1000.0
    # A box that follows the arguments, in cm as Fusion reports it. The template
    # reads it back to confirm the body landed where it was asked to stand.
    _cx, _cy = args.get("center_x_mm", 0.0), args.get("center_y_mm", 0.0)
    _lo, _hi = landed_z or (args.get("base_z_mm", 0.0),
                            args.get("base_z_mm", 0.0) + args["height_mm"])
    _ns = types.SimpleNamespace
    body.boundingBox = _ns(
        minPoint=_ns(x=(_cx - R) / 10.0, y=(_cy - R) / 10.0, z=_lo / 10.0),
        maxPoint=_ns(x=(_cx + R) / 10.0, y=(_cy + R) / 10.0, z=_hi / 10.0))
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    root = _Stub()
    root.features.extrudeFeatures.add = lambda _inp: feat
    env = {"root": root, "adsk": _Stub(),
           "poly": lambda _sk, p: pts.extend(p),
           "profile_of": lambda *a: _Stub(), "val_mm": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("extrude_polygon"), args)
    try:
        exec(compile(code, "<polygon>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return pts, printed, exc
    return pts, printed, None


_pts, _l, _err = _run_polygon(sides=6, across_mm=40, measured_across="flats",
                              rotate_deg=0)
_reach = max(math.hypot(x, y) for x, y in _pts)
check("across FLATS becomes the circumradius, not the radius",
      _err is None and abs(_reach - 40 / 2 / math.cos(math.pi / 6)) < 1e-9,
      f"corner reach {_reach:.4f}, wanted {40 / 2 / math.cos(math.pi / 6):.4f}")
check("  ...so a Ø40-across-flats hex reaches 23.09 mm at its corners",
      _err is None and abs(_reach - 23.0940) < 1e-3, f"{_reach:.4f}")
check("  ...and the flat-to-flat distance really is what was asked for",
      _err is None and abs(2 * _reach * math.cos(math.pi / 6) - 40) < 1e-9)
_pts, _l, _err = _run_polygon(sides=6, across_mm=40, measured_across="corners",
                              rotate_deg=0)
check("across CORNERS is taken as the circumdiameter unchanged",
      _err is None and abs(max(math.hypot(x, y) for x, y in _pts) - 20) < 1e-9)
check("  ...which is a materially different part — the slot is load-bearing",
      abs(23.0940 - 20.0) > 3.0)
check("the polygon really has the number of sides it was asked for",
      len(_run_polygon(sides=8, measured_across="corners")[0]) == 8)
check("rotate_deg turns it — a template ignoring the slot fails here",
      abs(_run_polygon(sides=6, rotate_deg=0)[0][0][1]
          - _run_polygon(sides=6, rotate_deg=15)[0][0][1]) > 1e-6)
# ACROSS FLATS IS NOT A DISTANCE ON AN ODD POLYGON — a vertex sits opposite
# every face — and silently treating it as the circumdiameter builds a
# pentagon 24% small.
_e = _run_polygon(sides=5, measured_across="flats")[2]
check("an odd polygon measured across FLATS is refused, not guessed at",
      _e is not None and "VERTEX opposite every flat" in str(_e), f"{_e}")
check("  ...and the same polygon across CORNERS builds",
      _run_polygon(sides=5, measured_across="corners")[2] is None)
for _n, _why in ((2, "too few"), (25, "too many")):
    check(f"a {_n}-sided 'polygon' is refused ({_why})",
          _run_polygon(sides=_n, measured_across="corners")[2] is not None)
# The equality guard. A prism's volume is exact, so this is the check that
# catches a profile that is not the polygon that was asked for.
_e = _run_polygon(volume=1000.0)[2]
check("a body whose volume is not the polygon's own area x height is refused",
      _e is not None and "not the polygon that was asked for" in str(_e),
      f"{_e}")
check("  ...while the correct volume passes silently",
      _run_polygon()[2] is None)
# PLACEMENT. A plan puts an octagonal boss at (38, 23.5), z=2.5; the action had
# no slot for any of that, so the builder sent the names anyway, was refused
# twice, and built a square block instead (20261008_144235).
_pts, _l, _err = _run_polygon(sides=8, across_mm=5, measured_across="corners",
                              center_x_mm=38, center_y_mm=23.5, base_z_mm=2.5,
                              height_mm=5)
check("a polygon is drawn around the centre it was given",
      _err is None and abs(sum(x for x, _ in _pts) / 8 - 38) < 1e-9
      and abs(sum(y for _, y in _pts) / 8 - 23.5) < 1e-9, f"{_err}")
check("  ...at the radius it was asked for, whatever the centre",
      all(abs(math.hypot(x - 38, y - 23.5) - 2.5) < 1e-9 for x, y in _pts))
check("  ...and with no centre given it is drawn at the origin, as before",
      abs(sum(x for x, _ in _run_polygon(sides=6)[0])) < 1e-6)
check("  ...a base height is a slot with a default of zero",
      fusion_actions.get("extrude_polygon").slot("base_z_mm").default == 0.0
      and not fusion_actions.get("extrude_polygon").slot("base_z_mm").required)
_e = _run_polygon(sides=8, across_mm=5, measured_across="corners",
                  base_z_mm=2.5, height_mm=5, landed_z=(0.0, 5.0))[2]
check("a body that landed at the wrong height is refused",
      _e is not None and "was asked to stand z 2.5" in str(_e), f"{_e}")


# ═════════════════════════════════════════════════════════════════════════════
section("the multi-body actions scope their extrudes to ONE body")
# A cut or join extrude consumes EVERY body it passes through unless the
# participants are named. That never mattered while a design was one evolving
# solid; it is destructive the moment it is an assembly. `pin_socket` is the
# sharpest case — the pin stands in exactly the space the socket is bored out
# of, so an unscoped join fuses the two halves of a two-piece assembly into one
# body and reports a healthy volume gain.
#
# READ OFF THE AST, never grepped: both templates carry COMMENTS explaining
# why the scoping matters, and a substring test is satisfied by the
# explanation — the trap this project records for the PNG-prefix check and for
# `max(body.faces`.


def _assigns_participants(action_id):
    """Every `X.participantBodies = ...` target in the rendered template."""
    code = fusion_actions.render(fusion_actions.get(action_id),
                                 SAMPLE[action_id])
    found = []
    for node in ast.walk(ast.parse(code)):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Attribute) \
                    and target.attr == "participantBodies":
                found.append(ast.unparse(node.value))
    return found


check("pin_socket scopes BOTH of its extrudes",
      len(_assigns_participants("pin_socket")) == 2,
      str(_assigns_participants("pin_socket")))
check("  ...the join to the pin's part and the cut to the socket's",
      _assigns_participants("pin_socket") == ["[pin_body]", "[socket_body]"],
      str(_assigns_participants("pin_socket")))
check("slot_cut scopes its cut to the body it names",
      _assigns_participants("slot_cut") == ["[body]"],
      str(_assigns_participants("slot_cut")))


# ═════════════════════════════════════════════════════════════════════════════
section("pin_socket refuses a clearance that is not a fit")
# The clearance is the whole point of the action, and both ends are real
# failures on a printed part that no measurement of the finished geometry can
# see: too little and the pieces weld, too much and the pin locates nothing.


def _pin_clearance(value):
    args = {**SAMPLE["pin_socket"], "clearance_mm": value}
    try:
        code = fusion_actions.render(fusion_actions.get("pin_socket"), args)
    except fusion_actions.ActionError as exc:
        # The slot engine refuses it before the template is even rendered.
        # Both are refusals and the caller only cares that it was stopped.
        return exc
    root = _Stub()
    env = {"root": root, "adsk": _Stub(), "p3d": lambda *a: _Stub(),
           "mm": lambda v: v / 10.0, "val_mm": lambda v: v,
           "profile_of": lambda *a: _Stub(), "print": lambda *a: None}
    try:
        exec(compile(code, "<pin>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return exc
    return None


check("a clearance below what the process resolves is refused",
      "does not assemble" in str(_pin_clearance(0.02)), str(_pin_clearance(0.02)))
# A ZERO IS STOPPED ONE LAYER EARLIER, by the slot kind rather than by the
# template: `clearance_mm` is kind `mm`, which refuses anything <= 0 before
# the template is rendered at all. Two refusals with different wording, and
# the property that matters is that neither ever builds — a nominal-fit pin
# and socket weld together, and no measurement of either finished part can
# see it.
check("  ...and a zero one never renders in the first place",
      isinstance(_pin_clearance(0.0), fusion_actions.ActionError)
      and "must be positive" in str(_pin_clearance(0.0)),
      str(_pin_clearance(0.0)))
check("a clearance loose enough to locate nothing is refused",
      "locates nothing" in str(_pin_clearance(2.0)), str(_pin_clearance(2.0)))
check("  ...and the refusal quotes the ladder the knowledge states",
      "0.2 slip" in str(_pin_clearance(0.02)), str(_pin_clearance(0.02)))
# A real slip fit must get PAST the clearance gate — it fails later on the
# stub, which has no geometry, and that is a different error.
check("a real slip fit is not refused for its clearance",
      "assemble" not in str(_pin_clearance(0.2))
      and "locates nothing" not in str(_pin_clearance(0.2)),
      str(_pin_clearance(0.2)))
from agents.design_knowledge import ASSEMBLY_FIT as _AF
check("the knowledge the refusal cites actually carries those numbers",
      "0.10 mm   press fit" in _AF and "0.20 mm   slip fit" in _AF
      and "0.35 mm   free fit" in _AF)


# ═════════════════════════════════════════════════════════════════════════════
section("make_component checks the move instead of trusting it")
# `moveToComponent` returns a Boolean nothing reads. A call that quietly did
# nothing leaves the bodies in the root, the component empty, and every later
# joint referring to a part with no geometry in it — an assembly that looks
# built and is not, which is `shell_body`'s thirteen cheerful successes
# arriving through a different action.


def _run_make_component(before=2, after=None, inside=None, present=None,
                        **over):
    args = {**SAMPLE["make_component"], **over}
    wanted = [n.strip() for n in args["body_names"].split(",") if n.strip()]
    # What the ROOT actually holds, which is not the same as what was asked
    # for — the fake answered `itemByName` from the request itself, so a body
    # that does not exist could never be reported missing and the check was
    # unfalsifiable.
    present = wanted if present is None else present
    counts = iter([before, before if after is None else after])
    printed = []

    class Bodies:
        count = before

        def itemByName(self, name):
            return _Stub() if name in present else None

        def __iter__(self):
            return iter([])

    bodies = Bodies()
    root = _Stub()
    root.bRepBodies = bodies
    occ = _Stub()
    occ.bRepBodies.count = (len(wanted) if inside is None else inside)
    root.occurrences.addNewComponent = lambda _m: occ

    def _next_count():
        try:
            bodies.count = next(counts)
        except StopIteration:
            pass

    env = {"root": root, "adsk": _Stub(), "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("make_component"), args)
    # `after` is what the root reports once the moves have run.
    code = code.replace("after = root.bRepBodies.count",
                        "after = %r" % (before - len(wanted) if after is None
                                        else after))
    try:
        exec(compile(code, "<mkcomp>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    return printed, None


_p, _e = _run_make_component(before=2, body_names="LidPlate", offset_x_mm=0,
                             offset_y_mm=0, offset_z_mm=0)
check("a move that took reports and does not raise", _e is None, f"{_e}")
_p, _e = _run_make_component(before=2, after=2, body_names="LidPlate",
                             offset_x_mm=0, offset_y_mm=0, offset_z_mm=0)
check("a move that changed nothing in the root is REFUSED",
      _e is not None and "the move did not take" in str(_e), f"{_e}")
check("  ...and says why it matters, not just that it failed",
      _e is not None and "component with no geometry" in str(_e))
_p, _e = _run_make_component(before=2, inside=0, body_names="LidPlate",
                             offset_x_mm=0, offset_y_mm=0, offset_z_mm=0)
check("a component that ended up holding no bodies is REFUSED",
      _e is not None and "empty part" in str(_e), f"{_e}")
_p, _e = _run_make_component(before=1, body_names="NotThere",
                             present=["Base"])
check("bodies that are not loose in the root are named before anything is made",
      _e is not None and "NotThere" in str(_e), f"{_e}")
# The offset is verified against the GEOMETRY rather than assumed from the
# call not raising — the lesson `documents.add()` taught, where the call
# returned happily and the document had not activated.
_code = fusion_actions.render(fusion_actions.get("make_component"),
                              SAMPLE["make_component"])
check("the offset is checked against where the bodies actually ended up",
      "_where()" in _code and "did not move" in _code)
check("  ...and the no-offset path never touches the transform at all",
      "if dx or dy or dz:" in _code,
      "setting an occurrence transform is the one call Fusion's parametric "
      "mode can refuse, so the ordinary path must not make it")


# ═════════════════════════════════════════════════════════════════════════════
section("joint states the assembly rather than rearranging it")
# A construction point added to a component is in the COMPONENT's coordinates,
# and a joint ALIGNS the two points it is given. Stated in world coordinates
# and added naively, a joint silently drags half the assembly onto the other
# half — leaving a complete, valid, jointed design with a part in the wrong
# place, which every measurement of the bodies still reads as healthy.
_joint_code = fusion_actions.render(fusion_actions.get("joint"),
                                    SAMPLE["joint"])
check("the joint's origin is converted into each part's own space",
      "- t.x" in _joint_code and "- t.y" in _joint_code and "- t.z" in _joint_code,
      "without subtracting the occurrence translation the two points do not "
      "coincide, and Fusion moves a part to make them")

# A JOINT BUILDS NO MATERIAL, and the note has to say so. It read "a revolute
# joint is a hinge", and 20260910_130331's first hinged-box plan took it at its
# word: a box, a flat lid, a revolute joint, and no knuckle, pin or socket —
# rejected by the design gate for having no hinge geometry at all. Pinned
# against the TEMPLATE, the way loft's note is pinned against its own frustum
# formula: while the template adds no body, the note must not claim one.
from agents import design_knowledge  # noqa: E402
_JOINT_MAKERS = ("extrudeFeatures", "revolveFeatures", "sweepFeatures",
                 "loftFeatures", "combineFeatures", "patternFeatures")
check("joint's template adds no body — construction points and a joint only",
      not any(m in _joint_code for m in _JOINT_MAKERS),
      "if it ever builds geometry, the note below may be relaxed")
_jnote = fusion_actions.get("joint").planner_note
check("  ...so its note says it BUILDS NO MATERIAL",
      "BUILDS NO MATERIAL" in _jnote, _jnote[:120])
check("  ...and no longer calls a revolute joint the hinge itself",
      "revolute joint is a hinge" not in _jnote)
check("  ...and ASSEMBLY_FIT, which planner and gate both read, says the same",
      "A JOINT MAKES NOTHING YOU CAN PRINT" in design_knowledge.ASSEMBLY_FIT
      and design_knowledge.ASSEMBLY_FIT in design_knowledge.DESIGN_KNOWLEDGE
      and design_knowledge.ASSEMBLY_FIT in design_knowledge.DESIGN_REVIEW_RUBRIC)

_JOINT_PRINTED = []


def _run_joint(shift_mm=0.0, joints_after=1, grounded=(), gears=(),
               all_occurrences=True, pinned=(), **over):
    """Execute the template; `shift_mm` moves a part while the joint lands.

    `grounded` names the parts Fusion considers fixed. Both facts this fake
    reproduces were measured live on 2704.1.53 and neither could be reasoned
    out from here: a construction point is REFUSED in a parametric design, and
    a joint whose FIRST geometry belongs to a grounded part is refused too.
    """
    args = {**SAMPLE["joint"], **over}
    names = [args["component_one"], args["component_two"]]
    state = {"added": False, "order": []}

    class Translation:
        def __init__(self, occ):
            self.occ = occ

        def __getattr__(self, axis):
            # Keyed on the joint actually being ADDED, never on a read
            # counter: the template reads each part's translation once more
            # while converting the origin into component space, so a counter
            # threshold is a guess about call order that quietly stops
            # matching the moment the template is edited.
            if axis not in ("x", "y", "z"):
                raise AttributeError(axis)
            moved = state["added"] and self.occ is occs[1]
            return (shift_mm / 10.0) if (moved and axis == "x") else 0.0

    def _no_construction_point(_input):
        # WHAT REAL FUSION DOES, and what took every joint this action ever
        # rendered down on its first call: `ConstructionPointInput.setByPoint`
        # takes a raw Point3D and a PARAMETRIC design refuses the add — in the
        # root component as well as in a sub-component, and activating the
        # occurrence first does not help.
        raise RuntimeError("3 : Environment is not supported")

    class Occ:
        def __init__(self, name):
            self.component = _Stub()
            self.component.name = name
            self.name = name
            self.isGrounded = name in grounded
            self.isGroundToParent = name in pinned
            # A part holding a [spur_gear] body carries the gear's stamp; the
            # frame holds a body with none.
            body = _Stub()
            body.name = name
            _stamp = _Stub()
            _stamp.value = "1.0"
            body.attributes.itemByName = (
                lambda _g, _k, _n=name: _stamp if _n in gears else None)
            self.bRepBodies = [body]
            self.component.constructionPoints.add = _no_construction_point
            sketch = _Stub()
            # The point carries the part it belongs to, so the geometry order
            # handed to joints.createInput can be read back below.
            sketch.sketchPoints.add = lambda _p, _n=name: ("point", _n)
            self.component.sketches.add = lambda _plane, _s=sketch: _s

        @property
        def transform(self):
            t = _Stub()
            t.translation = Translation(self)
            return t

    occs = [Occ(n) for n in names]
    joints = _Stub()
    joints.count = 0

    def _add(_inp):
        # Fusion moves the FIRST geometry to meet the second, and refuses
        # outright when that part cannot move.
        first = state["order"][0]
        if isinstance(first, tuple) and next(
                o for o in occs if o.name == first[1]).isGrounded:
            raise RuntimeError(
                "3 : First component to move is grounded, it can not move.")
        joints.count = joints_after
        state["added"] = True
        return _Stub()

    def _create_input(a, b):
        state["order"] = [a, b]
        return _Stub()

    joints.add = _add
    joints.createInput = _create_input
    root = _Stub()
    root.occurrences = occs
    if all_occurrences:
        root.allOccurrences = occs
    root.joints = joints
    state["occs"] = occs

    adsk = _Stub()
    adsk.fusion.JointGeometry.createByPoint = lambda point: point
    adsk.fusion.JointDirections.XAxisJointDirection = 0
    adsk.fusion.JointDirections.YAxisJointDirection = 1
    adsk.fusion.JointDirections.ZAxisJointDirection = 2
    _JOINT_PRINTED.clear()
    _JOINT_PRINTED.append(occs)
    env = {"root": root, "adsk": adsk, "mm": lambda v: v / 10.0,
           "print": lambda *a: _JOINT_PRINTED.append(" ".join(map(str, a)))}
    code = fusion_actions.render(fusion_actions.get("joint"), args)
    try:
        exec(compile(code, "<joint>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return exc
    return None


# EXECUTED, not grepped. The first version of this check read the template's
# SOURCE for the words "moved" and "did not coincide" — and both live in the
# comment that explains the check, so replacing the condition with `if False:`
# left the test passing. That is the trap this project records for the
# PNG-prefix check and for `max(body.faces`, met again.
check("  ...and a joint that DRAGGED a part is refused",
      "did not coincide" in str(_run_joint(shift_mm=4.0)),
      str(_run_joint(shift_mm=4.0)))
check("  ...naming how far it moved, so the origin can be fixed",
      "4.00 mm" in str(_run_joint(shift_mm=4.0)), str(_run_joint(shift_mm=4.0)))
check("  ...while a joint that moved nothing is silent",
      _run_joint(shift_mm=0.0) is None, str(_run_joint(shift_mm=0.0)))
check("  ...and sub-tolerance float noise is not a move",
      _run_joint(shift_mm=0.004) is None, str(_run_joint(shift_mm=0.004)))
check("a joint that never landed is refused",
      "was not added" in str(_run_joint(joints_after=0)),
      str(_run_joint(joints_after=0)))
# THE POINT COMES FROM A SKETCH, and it has to: a construction point is
# refused in a parametric design, which is every design this system builds, so
# the version that used one could never add a joint at all. The fake raises
# exactly what Fusion raises, so a template that goes back to
# constructionPoints fails here rather than only on a machine with Fusion.
check("the joint's point is sketched, not constructed",
      _run_joint() is None, str(_run_joint()))
# EXACTLY ONE PART OF AN ASSEMBLY IS GROUNDED BY DESIGN — that is what
# make_component's `grounded` slot is for — so naming the grounded part first
# is the ORDINARY case, and Fusion refuses to move it. The swap is what makes
# a hinge between a fixed base and a lid expressible at all.
check("a joint naming the GROUNDED part first still lands",
      _run_joint(grounded=("Box",)) is None,
      str(_run_joint(grounded=("Box",))))
check("  ...and one naming it second is unaffected",
      _run_joint(grounded=("Lid",)) is None,
      str(_run_joint(grounded=("Lid",))))
check("two grounded parts are refused, in the action's own words",
      "both" in str(_run_joint(grounded=("Box", "Lid")))
      and "grounded" in str(_run_joint(grounded=("Box", "Lid"))),
      str(_run_joint(grounded=("Box", "Lid"))))

# AN UNGROUNDED GEAR TRAIN TURNS ITS PLATE. 20260923_140617 filed its plate
# with `grounded` left at its default and gave its axle joints explicit
# origins; nothing held the plate, so driving the gears swung the whole base.
# Where exactly one of the two parts holds a gear, the other is the frame, and
# with nothing grounded anywhere it is grounded by the joint.
def _grounded_after():
    return {o.name: o.isGrounded for o in _JOINT_PRINTED[0]}


def _said():
    return " ".join(x for x in _JOINT_PRINTED[1:] if isinstance(x, str))


_e = _run_joint(component_one="Gear1", component_two="Plate",
                gears=("Gear1",))
check("a gear jointed to an ungrounded frame GROUNDS the frame",
      _e is None and _grounded_after() == {"Gear1": False, "Plate": True},
      f"{_e} {_grounded_after()}")
check("  ...and says so", "'Plate' is now GROUNDED" in _said(), _said())
check("  ...and the gear, named first, is still the part that turns",
      "drives Gear1" in _said(), _said())
_e = _run_joint(component_one="Plate", component_two="Gear1",
                gears=("Gear1",))
check("the frame named FIRST is grounded all the same, and the gear turns",
      _e is None and _grounded_after() == {"Plate": True, "Gear1": False}
      and "drives Gear1" in _said(), f"{_e} {_grounded_after()} {_said()}")
_e = _run_joint(component_one="Gear1", component_two="Plate",
                gears=("Gear1",), grounded=("Plate",))
check("a frame already grounded is left as it is, with nothing announced",
      _e is None and "now GROUNDED" not in _said(), f"{_e} {_said()}")
_e = _run_joint(component_one="Gear1", component_two="Gear2",
                gears=("Gear1", "Gear2"))
check("two gears jointed to each other ground neither — no frame is known",
      _e is None and not any(_grounded_after().values()),
      f"{_e} {_grounded_after()}")
_e = _run_joint(component_one="Lid", component_two="Box")
check("a joint with no gear in it grounds nothing — the base is the plan's call",
      _e is None and not any(_grounded_after().values()),
      f"{_e} {_grounded_after()}")
check("  ...but says the assembly floats", "NOTHING IS GROUNDED" in _said(),
      _said())
# A GEAR PINNED TO THE ROOT CANNOT TURN — run 9's Gear1, filed first and
# pinned by Fusion, read 0.0 whatever it was driven to. The joint frees the
# GEAR, never a pinned base (that is the plan's call).
_e = _run_joint(component_one="Gear1", component_two="Plate",
                gears=("Gear1",), grounded=("Plate",), pinned=("Gear1",))
check("a gear pinned to the root is FREED by its joint",
      _e is None and not _JOINT_PRINTED[0][0].isGroundToParent
      and "'Gear1' was pinned" in _said(), f"{_e} {_said()}")
_e = _run_joint(component_one="Lid", component_two="Box", pinned=("Box",))
check("  ...but a pinned part holding no gear is left pinned",
      _e is None and _JOINT_PRINTED[0][1].isGroundToParent, f"{_e}")
_e = _run_joint(component_one="Gear1", component_two="Plate",
                gears=("Gear1",), all_occurrences=False)
check("a design whose grounding cannot be read is left alone",
      _e is None and not any(_grounded_after().values()),
      f"{_e} {_grounded_after()}")

for _motion in ("rigid", "revolute", "slider", "cylindrical", "ball"):
    check(f"  ...and `{_motion}` executes end to end",
          _run_joint(motion=_motion) is None, str(_run_joint(motion=_motion)))
check("an axis this Fusion does not have is refused, not assumed",
      "cannot be set" in str(_run_joint(axis="z", motion="revolute",
                                        joints_after=1))
      or _run_joint(axis="z") is None)


# ═════════════════════════════════════════════════════════════════════════════
section("joint_limit bounds an existing joint, and reads the write back")
# `JointLimits` exposes plain settable floats rather than a ValueInput, unlike
# every other dimension in this catalog — so this is the one action whose unit
# conversion the render-time slot check cannot see, and the one place a write
# that silently did not take would otherwise report success having done
# nothing, the `shell_body` shape one level up.

#: A self-contained default, deliberately NOT `SAMPLE["joint_limit"]` — that
#: sample is slider-shaped (mm, motion type 2), chosen for the render sweep to
#: exercise the branch `joint`'s own sample does not. Here the default has to
#: agree with `motion_type`'s own default (1, revolute) or the "correct
#: revolute limit" case below would be asking degrees of a fake built as a
#: slider — the args and the fixture drifting apart is exactly the shape this
#: harness exists to catch in the template, not commit inside its own fixture.
_JL_DEFAULTS = {"joint_name": "DrawerSlide", "min_angle_deg": 0.0,
                "max_angle_deg": 100.0, "min_travel_mm": None,
                "max_travel_mm": None}


def _run_joint_limit(motion_type=1, has_limits=True, accept=True, **over):
    """Execute the template against a fake joint already in `root.joints`.

    *motion_type* is the add-in's own `_JOINT_TYPE_NAMES` ordinal (1
    revolute, 2 slider) — never guessed here, matched against it. *has_limits*
    fakes a Fusion build whose motion object carries no limits property at
    all. *accept=False* fakes a property write that silently does not take,
    which is what the read-back guard exists to catch — nothing upstream of
    it can tell that shape from a genuine success.

    The FIXTURE's joint is always named "DrawerSlide", independently of
    whatever `joint_name` the call under test asks to bound — so overriding
    `joint_name` genuinely exercises "no joint by that name" rather than
    renaming the fixture to match.
    """
    args = {**_JL_DEFAULTS, **over}

    class Limits:
        def __init__(self):
            self.isMinimumValueEnabled = False
            self.isMaximumValueEnabled = False
            self.minimumValue = 0.0
            self.maximumValue = 0.0

        def __setattr__(self, name, value):
            if (not accept and name in ("minimumValue", "maximumValue")
                    and getattr(self, name, None) is not None):
                return  # the value asked for never actually lands
            object.__setattr__(self, name, value)

    limits = Limits() if has_limits else None

    class Motion:
        jointType = motion_type
        rotationLimits = limits
        slideLimits = limits

    joint = _Stub()
    joint.name = _JL_DEFAULTS["joint_name"]
    joint.jointMotion = Motion()

    class Joints:
        def __iter__(self):
            return iter([joint])

    root = _Stub()
    root.joints = Joints()

    env = {"root": root, "mm": lambda v: v / 10.0, "print": lambda *a: None}
    code = fusion_actions.render(fusion_actions.get("joint_limit"), args)
    # Stashed regardless of outcome so a caller can inspect what actually
    # landed on the limits object — the numeric checks below need the VALUE
    # written, not only whether the call raised, or a unit conversion mixed
    # up between degrees and millimetres would pass unnoticed: the read-back
    # guard only proves the write matches what the template itself computed,
    # never that the template computed the right number.
    _run_joint_limit.last_limits = limits
    try:
        exec(compile(code, "<joint_limit>", "exec"), env)         # noqa: S102
    except Exception as exc:                                      # noqa: BLE001
        return exc
    return None


check("a joint that does not exist is named, alongside what does",
      "no joint named" in str(_run_joint_limit(joint_name="Ghost"))
      and "DrawerSlide" in str(_run_joint_limit(joint_name="Ghost")),
      str(_run_joint_limit(joint_name="Ghost")))
check("degrees and millimetres together are refused — one motion, not two",
      "never both" in str(_run_joint_limit(min_angle_deg=10, max_angle_deg=None,
                                           min_travel_mm=-5,
                                           max_travel_mm=None)),
      str(_run_joint_limit(min_angle_deg=10, max_angle_deg=None,
                           min_travel_mm=-5, max_travel_mm=None)))
check("neither bound given is refused rather than a silent no-op",
      "nothing to bound" in str(_run_joint_limit(
          min_angle_deg=None, max_angle_deg=None,
          min_travel_mm=None, max_travel_mm=None)))
check("degrees on a joint that is not revolute name the mismatch",
      "not a revolute joint" in str(_run_joint_limit(motion_type=2))
      and "motion type 2" in str(_run_joint_limit(motion_type=2)),
      str(_run_joint_limit(motion_type=2)))
check("millimetres on a joint that is not slider name the mismatch",
      "not a slider joint" in str(_run_joint_limit(
          motion_type=1, min_angle_deg=None, max_angle_deg=None,
          min_travel_mm=-5, max_travel_mm=20))
      and "motion type 1" in str(_run_joint_limit(
          motion_type=1, min_angle_deg=None, max_angle_deg=None,
          min_travel_mm=-5, max_travel_mm=20)))
check("a lower bound that is not below the upper is refused",
      "not below the upper" in str(_run_joint_limit(min_angle_deg=90,
                                                     max_angle_deg=90)),
      str(_run_joint_limit(min_angle_deg=90, max_angle_deg=90)))
check("a Fusion build with no limits object on this motion is reported",
      "no limits object" in str(_run_joint_limit(has_limits=False)),
      str(_run_joint_limit(has_limits=False)))
# EXECUTED, not grepped — the same trap this file already records for the
# joint's own drag check: a source-text test would pass on the comment
# explaining the read-back rather than on the read-back itself.
check("a write that silently did not take is caught, not trusted",
      "read it back different" in str(_run_joint_limit(accept=False)),
      str(_run_joint_limit(accept=False)))
check("a correct revolute limit executes end to end",
      _run_joint_limit() is None, str(_run_joint_limit()))
check("  ...and so does a correct slider limit",
      _run_joint_limit(motion_type=2, min_angle_deg=None, max_angle_deg=None,
                       min_travel_mm=-12, max_travel_mm=35) is None,
      str(_run_joint_limit(motion_type=2, min_angle_deg=None,
                           max_angle_deg=None, min_travel_mm=-12,
                           max_travel_mm=35)))
check("a ONE-SIDED limit — a stop with nothing before it — is legitimate",
      _run_joint_limit(min_angle_deg=None) is None,
      str(_run_joint_limit(min_angle_deg=None)))

# THE READ-BACK GUARD ABOVE PROVES THE WRITE MATCHES WHAT THE TEMPLATE
# COMPUTED, NEVER THAT THE TEMPLATE COMPUTED THE RIGHT NUMBER — a template
# that swapped `math.radians` and `mm()` between the two branches would still
# pass every check above, because the stub simply stores back whatever it was
# handed. These check the actual value landed, in the unit `JointLimits`
# itself uses (radians for a rotation, the internal cm length for travel).
import math as _math  # noqa: E402

check("a revolute limit lands in RADIANS, not degrees",
      _run_joint_limit(min_angle_deg=0.0, max_angle_deg=100.0) is None
      and abs(_run_joint_limit.last_limits.minimumValue - 0.0) < 1e-9
      and abs(_run_joint_limit.last_limits.maximumValue
              - _math.radians(100.0)) < 1e-9,
      f"minimumValue={_run_joint_limit.last_limits.minimumValue}, "
      f"maximumValue={_run_joint_limit.last_limits.maximumValue}, expected "
      f"0.0 and {_math.radians(100.0)}")
check("a slider limit lands in the internal LENGTH unit, not raw mm",
      _run_joint_limit(motion_type=2, min_angle_deg=None, max_angle_deg=None,
                       min_travel_mm=-12, max_travel_mm=35) is None
      and abs(_run_joint_limit.last_limits.minimumValue - (-1.2)) < 1e-9
      and abs(_run_joint_limit.last_limits.maximumValue - 3.5) < 1e-9,
      f"minimumValue={_run_joint_limit.last_limits.minimumValue}, "
      f"maximumValue={_run_joint_limit.last_limits.maximumValue}, expected "
      f"-1.2 and 3.5")


# ═════════════════════════════════════════════════════════════════════════════
section("extrude_rectangle can stand a block on another block")
# Until `base_z_mm` existed a rectangular part could only ever extrude from
# z=0, so two rectangular parts of one assembly both started at the origin and
# occupied each other. This is `revolve_profile`'s stacking slot on the other
# body-maker, and it carries the same landed-where-it-was-asked check for the
# same reason: a block that landed somewhere else builds cleanly and reports
# success, and on a single part nothing downstream can see it.


def _run_rect(landed=None, landed_xy=None, **over):
    """Execute the template. Where the block LANDS is derived from the plane
    the template actually sketched on and from the loop it actually DREW, not
    from the arguments — a fake that reads the landing off the args cannot
    tell a template that honours `base_z_mm` from one that ignores it, and
    that mutation was MISSED until this simulated Fusion instead of assuming
    it. `center_x_mm`/`center_y_mm` get the same treatment for the same
    reason: the footprint's placement comes from the points handed to `poly`.

    `landed_xy` overrides that to stand in for the thing only real Fusion can
    do wrong — a sketch plane whose axes are not the world's, so a correctly
    drawn loop still lands somewhere else.
    """
    args = {**SAMPLE["extrude_rectangle"], **over}
    planes, printed, drawn = [], [], []
    offset = {"z": 0.0}          # what plane the sketch was actually made on

    def _drawn(i):
        vals = [pt[i] for pt in drawn]
        return (min(vals), max(vals)) if vals else (0.0, 0.0)

    body = _Stub()
    body.name = ""
    body.physicalProperties.volume = 100.0

    class Z:
        """Read LAZILY, AFTER the template has chosen its sketch plane.

        Binding the z-range up front from the ARGUMENTS is what made the
        "ignores base_z_mm entirely" mutation undetectable: the fake reported
        the block where it was asked to be regardless of where the template
        actually put it, so the template's own landed-check could never fire.
        """

        def __init__(self, pick):
            self.pick = pick

        def __getattr__(self, axis):
            if axis == "z":
                lo, hi = (landed if landed
                          else (offset["z"], offset["z"] + args["height_mm"]))
            elif axis == "x":
                lo, hi = landed_xy[0] if landed_xy else _drawn(0)
            else:
                lo, hi = landed_xy[1] if landed_xy else _drawn(1)
            return (lo if self.pick == "min" else hi) / 10.0

    body.boundingBox.minPoint = Z("min")
    body.boundingBox.maxPoint = Z("max")
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    root = _Stub()
    root.features.extrudeFeatures.add = lambda _inp: feat

    # THE ROUNDED-CORNER LOOP HAD NEVER BEEN EXECUTED HERE. `_Stub` answers
    # `arcs.count` with another stub, which is never 4, so every call with
    # corner_r_mm set raised "produced N arcs, not 4" and the whole branch was
    # unreachable. It matters now: a tangent arc stays inside its corner and
    # moves no extent, which is the premise that lets the placement check below
    # be an identity rather than a tolerance. If that premise were wrong the
    # new x/y guard would fire on every rounded block.
    class _Geo:
        def __init__(self, xy):
            self.xy = xy

        def distanceTo(self, other):
            return ((self.xy[0] - other.xy[0]) ** 2
                    + (self.xy[1] - other.xy[1]) ** 2) ** 0.5

    class _Line:
        def __init__(self, a, b):
            self.startSketchPoint = types.SimpleNamespace(geometry=_Geo(a))
            self.endSketchPoint = types.SimpleNamespace(geometry=_Geo(b))

    class _Arcs:
        def __init__(self):
            self.n = 0

        @property
        def count(self):
            return self.n

        def addFillet(self, *_a):
            self.n += 1
            return object()

    sketch = _Stub()
    sketch.sketchCurves.sketchArcs = _Arcs()
    root.sketches.add = lambda plane: (planes.append(plane), sketch)[1]

    def _poly(_sk, pts):
        drawn.extend(pts)
        _sk.sketchCurves.sketchLines = [
            _Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]

    class Planes:
        def createInput(self):
            pin = _Stub()
            pin.setByOffset = lambda _plane, value: offset.__setitem__("z", value)
            return pin

        def add(self, _pin):
            return _Stub()

    root.constructionPlanes = Planes()
    # A RAISED BLOCK STARTS ITS EXTRUDE at base_z_mm (`_lift`); the sketch is
    # on XY either way. So the landing height comes from the offset START the
    # template actually set — the same "read what it did, not what it was
    # asked" rule as the plane used to be read by.
    adsk = _Stub()
    adsk.fusion.OffsetStartDefinition.create = (
        lambda value: offset.__setitem__("z", value) or _Stub())
    env = {"root": root, "adsk": adsk, "poly": _poly,
           "profile_of": lambda *a: _Stub(), "val_mm": lambda v: v,
           "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("extrude_rectangle"), args)
    try:
        exec(compile(code, "<rect>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return planes, printed, exc
    return planes, printed, None


# AT z=0 THE PLANE IS THE ORIGIN PLANE ITSELF, byte for byte the path this
# template has always executed against real Fusion. A version that routed
# every call through a construction plane for the benefit of a slot it does
# not use would put verified code back in question to save a branch.
_pl, _l, _err = _run_rect(base_z_mm=0)
check("a block with no base stated still sits on the origin plane",
      _err is None and _pl and _pl[0] is not None
      and "constructionPlanes" not in repr(type(_pl[0])), f"{_err}")
_pl, _l, _err = _run_rect(base_z_mm=10)
check("a stacked block STARTS its extrude at its base, sketched on XY",
      _err is None and len(_pl) == 1
      and "constructionPlanes" not in repr(type(_pl[0])), f"{_err} {_pl}")
check("  ...and makes no construction plane: one feature fewer per raised body",
      "constructionPlanes.add" not in fusion_actions.render(
          fusion_actions.get("extrude_rectangle"),
          {**SAMPLE["extrude_rectangle"], "base_z_mm": 10}))
check("  ...and reports the z range it occupies",
      any("10.0..20.0" in ln for ln in _l), f"{_l}")
_pl, _l, _err = _run_rect(base_z_mm=10, landed=(0.0, 10.0))
check("a block that ignored its base and stood on the origin is REFUSED",
      _err is not None and "asked to stand" in str(_err), f"{_err}")
_pl, _l, _err = _run_rect(base_z_mm=10, landed=(-20.0, -10.0))
check("  ...and so is one that landed below the origin entirely",
      _err is not None and "asked to stand" in str(_err), f"{_err}")
check("a block that landed where it was asked to raises nothing",
      _run_rect(base_z_mm=25)[2] is None)


# ── a rectangle that is not centred on the origin ────────────────────────────
section("extrude_rectangle can place its block off-centre")
# 20260915_172014 stalled on plan step 4, the lid: inset by a clearance on
# three sides and flush at the back, which is the ordinary hinged-box shape
# because the hinge needs the back flush. `extrude_rectangle` centred every
# block on the origin, so it was hand-written on the invented `setStartExtent`
# three times and the build ended there.

_pl, _l, _err = _run_rect(length_mm=79, width_mm=59.5, center_y_mm=0.25,
                          base_z_mm=43, height_mm=2)
check("a lid inset on three sides and flush at the back builds", _err is None,
      f"{_err}")
check("  ...and reports where it actually landed in x and y",
      any("-39.5..39.5" in ln and "-29.5..30.0" in ln for ln in _l), f"{_l}")

# AT (0, 0) THE LOOP IS BYTE FOR BYTE THE CENTRED ONE, so every existing call
# keeps the exact arithmetic that has executed against real Fusion.
_pl_a, _l_a, _e_a = _run_rect(length_mm=60, width_mm=40)
_pl_b, _l_b, _e_b = _run_rect(length_mm=60, width_mm=40,
                              center_x_mm=0.0, center_y_mm=0.0)
check("stating a centre of 0,0 is identical to not stating one",
      _e_a is None and _e_b is None and _l_a == _l_b, f"{_e_a} {_e_b}")

# THE GUARD IS THE ONLY THING THAT CAN SEE A SKETCH PLANE'S ORIENTATION. A
# centred rectangle is symmetric about both axes, so a plane whose axes were
# swapped or reversed drew the identical loop and nothing could tell --
# `sweep_handle` and `revolve_profile` each shipped exactly that defect on a
# plane that had "worked" for a symmetric case.
_pl, _l, _err = _run_rect(length_mm=79, width_mm=59.5, center_y_mm=0.25,
                          landed_xy=((-29.75, 29.75), (-39.5, 39.5)))
check("a block whose plane SWAPPED its axes is refused", _err is not None
      and "the sketch plane's axes are not the world's" in str(_err), f"{_err}")
_pl, _l, _err = _run_rect(length_mm=79, width_mm=59.5, center_y_mm=0.25,
                          landed_xy=((-39.5, 39.5), (-30.0, 29.5)))
check("  ...and so is one whose sketch-y ran the other way", _err is not None
      and "wrong place" in str(_err), f"{_err}")
check("a block that landed where it was asked to raises nothing in x/y",
      _run_rect(length_mm=79, width_mm=59.5, center_x_mm=-3,
                center_y_mm=0.25)[2] is None)

# A ROUNDED CORNER MOVES NO EXTENT -- the arc is tangent to both sides, so it
# stays inside the corner. That is what makes the placement check an identity
# rather than a tolerance, and it has to hold with corner_r_mm set.
check("  ...and a rounded footprint still lands on its stated extents",
      _run_rect(length_mm=79, width_mm=59.5, center_y_mm=0.25,
                corner_r_mm=4)[2] is None)




# ═════════════════════════════════════════════════════════════════════════════
section("slot_cut closes one loop, and the genus decides whether it worked")
# A cut is SUPPOSED to remove material, so "it removed some" says nothing about
# whether it removed the right thing. A blind slot that broke out of the far
# side and a through slot that stopped short both look perfectly healthy as a
# volume drop and as a body count; the genus is a COUNT, so there is no
# threshold to argue over.


def _slot_body(genus, volumes, bodies_count):
    """A body whose reported genus and volume are scripted.

    `_genus_of` is Euler-Poincare over the BRep counts: with V=8, E=12, F=6
    and S=1 the loop total alone sets the genus (L=6 is 0, L=8 is 1), so the
    fake varies loops and leaves the rest of a plain block alone.
    """
    seq = iter(volumes)
    state = {"g": iter(genus)}

    class Faces:
        def __init__(self, total):
            self.total = total

        def __iter__(self):
            face = _Stub()
            face.loops.count = self.total
            return iter([face])

        count = 6

    class Body:
        name = "Plate"

        def __init__(self):
            self.vertices = _Stub()
            self.vertices.count = 8
            self.edges = _Stub()
            self.edges.count = 12
            self.shells = _Stub()
            self.shells.count = 1
            self._loops = 6

        @property
        def faces(self):
            return Faces(self._loops)

        @property
        def physicalProperties(self):
            p = _Stub()
            p.volume = next(seq) / 1000.0
            return p

        @property
        def boundingBox(self):
            bb = _Stub()
            bb.minPoint.z, bb.maxPoint.z = 0.0, 1.2      # 12 mm tall
            return bb

    body = Body()
    original = body._loops

    def _step():
        try:
            body._loops = 6 + 2 * next(state["g"])
        except StopIteration:
            pass

    _step()
    return body, _step, original


def _run_slot(genus=(0, 1), volumes=None, profiles=1, bodies=(1, 1), **over):
    args = {**SAMPLE["slot_cut"], **over}
    area = (math.pi * (args["width_mm"] / 2) ** 2
            + (args["length_mm"] - args["width_mm"]) * args["width_mm"])
    depth = 14.0 if args.get("through", "yes") == "yes" else args["depth_mm"]
    if volumes is None:
        removed = area * min(depth, 12.0)
        volumes = [100000.0, 100000.0 - removed, 100000.0 - removed]
    body, advance, _ = _slot_body(genus, volumes, bodies)
    printed = []

    class Root:
        class bRepBodies:
            count = bodies[0]

            def __iter__(self):
                return iter([body])

        def __getattr__(self, name):
            return _Stub()

    root = Root()
    root.bRepBodies = Root.bRepBodies()
    sketch = _Stub()
    sketch.profiles.count = profiles
    root.sketches = _Stub()
    root.sketches.add = lambda _p: sketch
    ext = _Stub()

    def _add(_inp):
        advance()                       # the cut lands: genus and volume move
        root.bRepBodies.count = bodies[1]
        return _Stub()

    ext.add = _add
    ext.createInput = lambda *a: _Stub()
    features = _Stub()
    features.extrudeFeatures = ext
    root.features = features
    env = {"root": root, "adsk": _Stub(), "p3d": lambda *a: (a[0], a[1]),
           "mm": lambda v: v / 10.0, "val_mm": lambda v: v,
           "profile_of": lambda *a: _Stub(),
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("slot_cut"), args)
    try:
        exec(compile(code, "<slot>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    return printed, None


check("a through slot that opened a hole is accepted",
      _run_slot(genus=(0, 1))[1] is None, str(_run_slot(genus=(0, 1))[1]))
# The two failures the volume cannot see, one in each direction.
_p, _e = _run_slot(genus=(0, 0))
check("a THROUGH slot that opened no hole is refused",
      _e is not None and "no hole" in str(_e), f"{_e}")
_p, _e = _run_slot(genus=(0, 1), through="no", depth_mm=5)
check("a BLIND slot that broke through is refused",
      _e is not None and "new hole" in str(_e), f"{_e}")
check("  ...while a blind slot that stopped inside is accepted",
      _run_slot(genus=(0, 0), through="no", depth_mm=5)[1] is None)
# ONE closed loop, never a rectangle overlapping two circles: Fusion computes
# several sub-profiles for overlapping shapes and `profile_of` takes the
# first, so the cut would come out as a single round hole and the volume would
# still drop.
_p, _e = _run_slot(profiles=3)
check("an outline that closed into several profiles is refused",
      _e is not None and "not 1" in str(_e), f"{_e}")
_p, _e = _run_slot(length_mm=8, width_mm=8)
check("a slot no longer than it is wide is refused — that is a hole",
      _e is not None and "must exceed its width" in str(_e), f"{_e}")
_p, _e = _run_slot(length_mm=6, width_mm=8)
check("  ...and so are the two numbers the wrong way round",
      _e is not None and "must exceed its width" in str(_e), f"{_e}")
_p, _e = _run_slot(through="no", depth_mm=20)
check("a blind slot deeper than the part is refused before it cuts",
      _e is not None and "as deep as" in str(_e), f"{_e}")
_p, _e = _run_slot(bodies=(1, 2))
check("a slot that split the body into pieces is refused",
      _e is not None and "into pieces" in str(_e), f"{_e}")
_p, _e = _run_slot(volumes=[100000.0, 99999.0, 99999.0])
check("a slot mostly cutting air is refused",
      _e is not None and "cutting air" in str(_e), f"{_e}")
# The slot is turned, so a template that ran it along X regardless would place
# its ends somewhere else entirely.
_pts_0 = _run_slot(rotate_deg=0)[0]
check("the slot executes at a rotation as well as on axis",
      _run_slot(rotate_deg=30)[1] is None and _pts_0 is not None)


# ═════════════════════════════════════════════════════════════════════════════
section("make_component reports a grounding it could not apply")
# An assembly whose base is not actually fixed drifts the moment a joint is
# added, and it looks exactly like a joint placed wrongly. Swallowing the
# failure would leave the run chasing the wrong thing.
def _run_grounding(fails, grounded="yes", pinned=False, pin_sticks=False):
    args = {**SAMPLE["make_component"], "body_names": "LidPlate",
            "grounded": grounded, "offset_x_mm": 0, "offset_y_mm": 0,
            "offset_z_mm": 0}
    _GROUNDING_MADE.clear()
    made = _GROUNDING_MADE
    printed = []

    class Bodies:
        count = 2

        def itemByName(self, name):
            return _Stub() if name == "LidPlate" else None

    class Occ:
        def __init__(self):
            self.bRepBodies = _Stub()
            self.bRepBodies.count = 1
            self.component = _Stub()
            # Fusion pins the FIRST part made in a design to the root.
            object.__setattr__(self, "isGroundToParent", pinned)
            made.append(self)

        def __setattr__(self, name, value):
            if name == "isGrounded" and fails:
                raise RuntimeError("3 : cannot ground in this design state")
            if name == "isGroundToParent" and pin_sticks:
                return
            object.__setattr__(self, name, value)

    root = _Stub()
    root.bRepBodies = Bodies()
    root.occurrences.addNewComponent = lambda _m: Occ()
    env = {"root": root, "adsk": _Stub(), "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("make_component"), args)
    code = code.replace("after = root.bRepBodies.count", "after = 1")
    try:
        exec(compile(code, "<ground>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    return printed, None


_GROUNDING_MADE = []


_p, _e = _run_grounding(fails=False)
check("a part that grounded says so", _e is None and any("GROUNDED" in ln
                                                         for ln in _p), f"{_p}")
_p, _e = _run_grounding(fails=True)
check("a grounding that FAILED is raised, never swallowed",
      _e is not None and "could not be grounded" in str(_e), f"{_e}")
check("  ...and says what goes wrong next if it is ignored",
      _e is not None and "floats" in str(_e), f"{_e}")

# FUSION PINS THE FIRST PART MADE IN A DESIGN (`isGroundToParent`), measured
# live on 2705.1.15. Run 9 filed Gear1 before its plate; that gear was pinned
# and its joint read 0.0 whatever it was driven to. With the plate ungrounded
# too, dragging the pinned gear swung the whole base round it.
_p, _e = _run_grounding(fails=False, grounded="no", pinned=True)
check("a part not asked to be grounded is FREED from Fusion's first-part pin",
      _e is None and _GROUNDING_MADE[0].isGroundToParent is False,
      f"{_e} {_p}")
check("  ...and says so", any("freed" in ln for ln in _p), f"{_p}")
_p, _e = _run_grounding(fails=False, grounded="no", pinned=False)
check("  ...while a part that was never pinned is left alone, silently",
      _e is None and not any("freed" in ln for ln in _p), f"{_e} {_p}")
_p, _e = _run_grounding(fails=False, grounded="yes", pinned=True)
check("  ...and a GROUNDED part keeps its pin",
      _e is None and _GROUNDING_MADE[0].isGroundToParent is True, f"{_e}")
_p, _e = _run_grounding(fails=False, grounded="no", pinned=True,
                        pin_sticks=True)
check("a pin that will not clear is RAISED, never left to lock a joint",
      _e is not None and "pinned to the root" in str(_e), f"{_e}")


# ═════════════════════════════════════════════════════════════════════════════
section("unfile_component counts the bodies back rather than trusting the call")
# Filing is a ONE-WAY DOOR for the other 15 actions — they all find their body
# in `root.bRepBodies`. This is the way back, and it matters most on a REBUILD:
# build_and_review runs analysis, then critique, then builds again on the same
# document, so a design that has filed its parts meets it every time a
# reviewer asks for a change.
#
# THE API FOR IT IS NOT KNOWN HERE. `moveToComponent` is documented as taking
# an Occurrence and the root is a Component, so the obvious spelling may
# simply be refused; the template tries both plausible routes. What the test
# pins is not which one works — that needs real Fusion — but that a move which
# did NOT happen is reported rather than assumed.


class _UnfiledBody:
    """A body that can actually be moved into, renamed in and removed from a
    root the test can then read back. The old fake counted moves and never
    held a name, which made the whole reconciliation below unwritable."""

    def __init__(self, name, in_root, moves, undeletable=False):
        self.name = name
        self._root = in_root
        self._moves = moves
        self._undeletable = undeletable

    def moveToComponent(self, _target):
        if not self._moves:
            raise RuntimeError("3 : cannot move a body to the root")
        self._root.append(_UnfiledBody(self.name, self._root, self._moves,
                                       self._undeletable))

    def copyToComponent(self, _target):
        if not self._moves:
            raise RuntimeError("3 : copy refused as well")
        copy = _UnfiledBody(self.name, self._root, self._moves,
                            self._undeletable)
        self._root.append(copy)
        return copy

    def deleteMe(self):
        if self._undeletable:
            raise RuntimeError("3 : the body is referenced by a feature")
        if self in self._root:
            self._root.remove(self)
        return True


def _run_unfile(bodies=("Panel",), moves=True, root_before=0,
                delete_fails=False, resurrect=False, copy_undeletable=False):
    """Drive the template against a root whose bodies are real, named objects.

    `resurrect` is the behaviour measured live on 2704.1.53: deleting the
    now-empty occurrence deletes the TIMELINE FEATURE that filed the bodies,
    so the originals come back beside the copies just moved out and the root
    ends up holding two of everything. Both builds are driven, because the
    template has to end with the same root either way.
    """
    printed = []
    in_root = []
    in_root.extend(_UnfiledBody("Spare%d" % i, in_root, moves)
                   for i in range(root_before))

    class Occ:
        name = "PanelUnit"

        def __init__(self):
            self.component = _Stub()
            self.component.name = "PanelUnit"
            self.bRepBodies = [
                _UnfiledBody(n, in_root, moves, copy_undeletable)
                for n in bodies]

        def deleteMe(self):
            if delete_fails:
                raise RuntimeError("3 : the occurrence is referenced")
            root.occurrences = []
            if resurrect:
                in_root.extend(_UnfiledBody(n, in_root, moves)
                               for n in bodies)
            return True

    class RootBodies:
        @property
        def count(self):
            return len(in_root)

        def __iter__(self):
            return iter(list(in_root))

        def itemByName(self, name):
            return next((b for b in in_root if b.name == name), None)

    root = _Stub()
    root.occurrences = [Occ()]
    root.bRepBodies = RootBodies()
    env = {"root": root, "adsk": _Stub(),
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    code = fusion_actions.render(fusion_actions.get("unfile_component"),
                                 {"component_name": "PanelUnit"})
    try:
        exec(compile(code, "<unfile>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc, [b.name for b in in_root]
    return printed, None, [b.name for b in in_root]


_p, _e, _r = _run_unfile(bodies=("Panel",))
check("a part whose bodies came back is accepted", _e is None, f"{_e}")
check("  ...and the part itself is removed, not left behind empty",
      any("is gone" in ln for ln in _p), f"{_p}")
check("  ...and the root holds it once, under its own name", _r == ["Panel"],
      f"{_r}")
_p, _e, _r = _run_unfile(bodies=("Panel", "Boss"))
check("every body of a multi-body part comes back", _e is None, f"{_e}")
check("  ...each exactly once", sorted(_r) == ["Boss", "Panel"], f"{_r}")
# THE FAILURE THIS SECTION WAS BLIND TO UNTIL IT RAN AGAINST REAL FUSION.
# Removing the empty part deletes the TIMELINE FEATURE that filed the bodies,
# so the ORIGINALS come back beside the copies just moved out and the root
# ends up holding two of everything — measured on 2704.1.53, root
# ['Panel'] -> ['Panel', 'Panel']. Every guard in the template had already
# passed, because all of them run before the part is removed.
_p, _e, _r = _run_unfile(bodies=("Panel",), resurrect=True)
check("a part whose removal brings the originals back leaves ONE of each",
      _e is None and _r == ["Panel"], f"{_e} {_r}")
_p, _e, _r = _run_unfile(bodies=("Panel", "Boss"), resurrect=True)
check("  ...for every body of a multi-body part",
      _e is None and sorted(_r) == ["Boss", "Panel"], f"{_e} {_r}")
# ...and where the surplus copy will not delete, the root is left holding two
# of the same part and the action says so in those terms rather than passing
# on whatever Fusion raised about one body.
_p, _e, _r = _run_unfile(bodies=("Panel",), resurrect=True,
                         copy_undeletable=True)
check("a reconciliation that could not finish is reported, not shrugged off",
      _e is not None and "where 1 were expected" in str(_e), f"{_e} {_r}")
check("  ...naming what to do instead of editing the part in place",
      _e is not None and "as NEW bodies in the root" in str(_e), f"{_e}")
# ...and a body already loose in the root is not touched by any of it.
_p, _e, _r = _run_unfile(bodies=("Panel",), root_before=2, resurrect=True)
check("  ...without disturbing bodies that were already loose",
      _e is None and sorted(_r) == ["Panel", "Spare0", "Spare1"], f"{_e} {_r}")
# THE CASE THE WHOLE TEMPLATE EXISTS FOR. Both calls can return without
# raising and without having moved anything, and a part reported as dissolved
# whose bodies are still inside it sends the next step straight back to the
# `no body named X` that started all this.
_p, _e, _r = _run_unfile(moves=False)
check("a move that did NOT happen is refused, not reported as done",
      _e is not None and "refused both ways" in str(_e), f"{_e}")
check("  ...and names what to do instead of editing in place",
      _e is not None and "as a new part" in str(_e), f"{_e}")
_p, _e, _r = _run_unfile(bodies=())
check("a part with no bodies in it is refused",
      _e is not None and "nothing to bring back" in str(_e), f"{_e}")
# A part that could not be deleted is a NOTE, not a failure: the bodies are
# back in the root, which is the thing the caller actually needed.
_p, _e, _r = _run_unfile(delete_fails=True)
check("a part that could not be removed still reports the bodies as back",
      _e is None and any("could not be removed" in ln for ln in _p), f"{_p}")
_code = fusion_actions.render(fusion_actions.get("unfile_component"),
                              {"component_name": "Nope"})
check("a part that does not exist names what the design does hold",
      "the design holds" in _code)
check("the joint count is compared before and after",
      "count_before" in _joint_code and "root.joints.count" in _joint_code)
# adsk enum members are resolved by name with an explicit failure, never
# referenced directly: this add-in's log carries 41 failures of a documented
# VisualStyles member that was simply absent on that build.
check("axis directions are probed before they are used",
      "hasattr(adsk.fusion.JointDirections" in _joint_code)
check("a part jointed to itself is refused",
      "same part" in _joint_code)
check("  ...compared as NAMES, never by object identity",
      "{component_one} == {component_two}".format(
          component_one=repr(SAMPLE["joint"]["component_one"]),
          component_two=repr(SAMPLE["joint"]["component_two"])) in _joint_code,
      "Fusion hands back a fresh SWIG wrapper on every read, so `is` between "
      "two occurrence lookups can never be True")
_motions = fusion_actions.get("joint").slot("motion").choices
check("every motion the knowledge names is expressible",
      set(_motions) == {"rigid", "revolute", "slider", "cylindrical", "ball"},
      str(_motions))
for _m in _motions:
    check(f"  ...and `{_m}` reaches a setAs* call",
          f'"{_m}"' in _joint_code or f"'{_m}'" in _joint_code
          or _m == "revolute",
          f"{_m} is named in the enum and never used")

# ═════════════════════════════════════════════════════════════════════════════
section("extrude_outline computes the area it is going to demand")
# The catalog could build a rectangle, a regular N-gon, a circle and an obround
# slot, and NOTHING ELSE — so a bracket with a waisted arm, a D-handle, a
# teardrop base or a tab with a rounded nose had no action at all. What makes
# this one safe rather than merely capable is that an extrude is exact: the
# outline's own area times the height, to the last decimal. A profile drawn at
# a tenth scale, a mirrored outline, a height in centimetres all build cleanly
# and report success, and every one of them fails that comparison.


def _run_outline(volume=None, scale=1.0, landed=None, **over):
    """Execute the template.

    `volume` forces the mm3 Fusion reports back; `scale` multiplies the honest
    figure, which is how a near-miss is expressed without copying a number out
    of a previous run and into the test.
    """
    args = {**SAMPLE["extrude_outline"], **over}
    drawn, printed = {"arc": [], "round": []}, []
    rendered = fusion_actions.render(fusion_actions.get("extrude_outline"), args)

    body = _Stub()
    body.name = ""
    base = float(args.get("base_z_mm", 0.0))
    lo, hi = landed if landed else (base, base + args["height_mm"])
    body.boundingBox.minPoint.x = body.boundingBox.minPoint.y = 0.0
    body.boundingBox.maxPoint.x = body.boundingBox.maxPoint.y = 4.0
    body.boundingBox.minPoint.z, body.boundingBox.maxPoint.z = lo / 10.0, hi / 10.0
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    root = _Stub()
    root.features.extrudeFeatures.add = lambda _inp: feat

    def _area_of(pts):
        """The same arithmetic the template does, computed independently."""
        flat = [(p[0], p[1]) for p in pts]
        shoe = sum(flat[i][0] * flat[(i + 1) % len(flat)][1]
                   - flat[(i + 1) % len(flat)][0] * flat[i][1]
                   for i in range(len(flat))) / 2.0
        segs = 0.0
        for i, p in enumerate(pts):
            b = p[2] if len(p) > 2 else 0.0
            if not b:
                continue
            a2, b2 = flat[i], flat[(i + 1) % len(flat)]
            h = math.hypot(b2[0] - a2[0], b2[1] - a2[1]) / 2.0
            rad = (b * b + h * h) / (2.0 * abs(b))
            ang = 2.0 * math.atan2(h, rad - abs(b))
            segs += math.copysign(rad * rad / 2.0 * (ang - math.sin(ang)), b)
        return abs(shoe - segs)

    def _arc_poly(_sk, pts):
        drawn["arc"].append([tuple(p) for p in pts])

    def _round_poly(_sk, pts, r):
        drawn["round"].append(([tuple(p) for p in pts], r))

    env = {"root": root, "adsk": _Stub(), "math": math,
           "arc_poly": _arc_poly, "round_poly": _round_poly,
           "poly": lambda _sk, p: drawn["arc"].append([tuple(x) for x in p]),
           "profile_of": lambda *a: _Stub(),
           "val_mm": lambda v: v, "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    # Fusion answers with what the outline really is unless the caller forces
    # something else, so the happy path exercises the comparison rather than
    # side-stepping it.
    honest = _area_of([tuple(p) for p in args["outline_mm"]]
                      if not isinstance(args["outline_mm"], str)
                      else [tuple(float(n) for n in g.split(","))
                            for g in args["outline_mm"].split(";")])
    body.physicalProperties.volume = (
        (volume if volume is not None
         else honest * args["height_mm"] * scale) / 1000.0)
    try:
        exec(compile(rendered, "<outline>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return drawn, printed, exc
    return drawn, printed, None


_d, _l, _err = _run_outline()
check("an outline with an arc in it builds", _err is None, f"{_err}")
check("  ...and the bulge reaches the loop helper, not just the slot",
      _err is None and len(_d["arc"]) == 1 and len(_d["arc"][0]) == 5
      and _d["arc"][0][3] == (20.0, 45.0, -10.0), f"{_d['arc']}")
# The five corners enclose 1500 mm2 by the shoelace, and the -10 bulge on the
# flank leaving (20,45) bows OUTWARD of a counter-clockwise outline, so its
# circular segment ADDS 186.5 — which is the half a polygon-only area would
# get wrong, in the direction that under-states the part.
check("  ...and the area it reports is the outline's own, arc included",
      _err is None
      and abs(float(re.search(r"a ([\d.]+) mm2", " ".join(_l)).group(1))
              - 1686.4) < 0.5,
      " ".join(_l))
check("  ...which is NOT the polygon area — the arc is really counted",
      _err is None
      and abs(float(re.search(r"a ([\d.]+) mm2", " ".join(_l)).group(1))
              - 1500.0) > 100.0,
      " ".join(_l))

# THE COMPARISON IS THE ACTION. Every one of these builds cleanly in Fusion.
_d, _l, _err = _run_outline(scale=0.01)     # the outline drawn at a tenth scale
check("a body a hundredth the size the outline describes is REFUSED",
      _err is not None and "not the outline that was asked for" in str(_err),
      f"{_err}")
check("  ...naming both figures so the mistake is visible",
      _err is not None and "1%" in str(_err) and "mm3" in str(_err), f"{_err}")
_d, _l, _err = _run_outline(scale=1.005)
check("half a percent of solver noise is not a defect", _err is None, f"{_err}")
_d, _l, _err = _run_outline(scale=1.02)
check("  ...and two percent is", _err is not None, f"{_err}")
_d, _l, _err = _run_outline(landed=(-6.0, 0.0))
check("a body that landed below the origin is refused",
      _err is not None and "asked to stand" in str(_err), f"{_err}")
check("a stacked outline stands on its own base",
      _run_outline(base_z_mm=12)[2] is None)

# ROUNDING TAKES A DIFFERENT PATH AND A DIFFERENT ASSERTION, because the exact
# area is no longer available — but "less than square, and actually less" is,
# and it is the assertion that matters: extrude_rectangle's addFillet loop can
# come up short and leave a part-rounded outline reporting success.
_d, _l, _err = _run_outline(outline_mm="0,0; 40,0; 40,30; 0,30",
                            corner_r_mm=5, volume=1200 * 6 * 0.95)
check("a rounded outline goes through round_poly, not arc_poly",
      _err is None and len(_d["round"]) == 1 and _d["round"][0][1] == 5.0
      and not _d["arc"], f"{_d}")
_d, _l, _err = _run_outline(outline_mm="0,0; 40,0; 40,30; 0,30",
                            corner_r_mm=5, volume=1200 * 6)
check("rounding that removed NOTHING is refused",
      _err is not None and "did not take" in str(_err), f"{_err}")
_d, _l, _err = _run_outline(outline_mm="0,0; 40,0; 40,30; 0,30",
                            corner_r_mm=5, volume=1200 * 6 * 0.2)
check("  ...and so is a radius that ate the shape",
      _err is not None and "eating the shape" in str(_err), f"{_err}")
_d, _l, _err = _run_outline(corner_r_mm=5)
check("one radius for every corner and a per-edge bulge are refused together",
      _err is not None and "State one or the other" in str(_err), f"{_err}")
_d, _l, _err = _run_outline(outline_mm="0,0; 40,0; 80,0")
check("a collinear outline enclosing no area is refused before Fusion",
      _err is not None and "encloses no area" in str(_err), f"{_err}")
try:
    fusion_actions.render(fusion_actions.get("extrude_outline"),
                          {**SAMPLE["extrude_outline"], "outline_mm": "0,0; 40,0"})
    check("an outline of two points is refused by the slot itself", False)
except fusion_actions.ActionError as exc:
    check("an outline of two points is refused by the slot itself",
          "at least 3" in str(exc), str(exc))
try:
    fusion_actions.render(fusion_actions.get("extrude_outline"),
                          {**SAMPLE["extrude_outline"],
                           "outline_mm": "0,0; 40,0; 40,30,1,2"})
    check("a point carrying four numbers is refused by the slot itself", False)
except fusion_actions.ActionError as exc:
    check("a point carrying four numbers is refused by the slot itself",
          "every point is" in str(exc), str(exc))


# ═════════════════════════════════════════════════════════════════════════════
section("revolve_outline turns a silhouette nothing else could state")
# revolve_profile is ONE frustum and revolve_curved_profile is ONE curve from
# foot to rim, so a silhouette that is BOTH stepped AND curved — a contour
# bottle's heel, belly, waist, shoulder, neck and lip — was not expressible at
# all. The station list now carries a per-run bulge, and the reason it could
# not before was never Fusion: it was that a frustum sum says nothing about an
# arc, so a curved silhouette could not be CHECKED, and this catalog does not
# ship a body-maker that cannot assert its own outcome.

# ── the closed form, executed rather than read ──────────────────────────────
# Green's theorem gives V = pi * |contour of x^2 dy| over the drawn loop. These
# are the textbook solids: the sphere exercises an arc through a half turn and
# the torus is the one that checks the arc term ON ITS OWN, since Pappus gives
# its volume without any of this arithmetic.
_vol_ns = {"math": math}
exec(fusion_actions.REVOLVE_VOLUME_FN, _vol_ns)                  # noqa: S102
_revolved_volume = _vol_ns["_revolved_volume"]
_loop_min_x = _vol_ns["_loop_min_x"]
for _name, _loop, _want in (
        ("cylinder R20 H50", [(0, 0), (20.0, 0), (20.0, 50.0), (0, 50.0)],
         math.pi * 400 * 50),
        ("cone R20 H50", [(0, 0), (20.0, 0), (0, 50.0)],
         math.pi * 400 * 50 / 3),
        ("frustum R20->R10", [(0, 0), (20.0, 0), (10.0, 50.0), (0, 50.0)],
         math.pi * 50 / 3 * (400 + 200 + 100)),
        ("sphere R15 (one arc, half a turn)",
         [(0.0, 0.0), (0.0, 30.0, 15.0)], 4.0 / 3.0 * math.pi * 15 ** 3),
        ("torus r5 about R30 (Pappus, independent of all of this)",
         [(30.0, -5.0, 5.0), (30.0, 5.0, 5.0)],
         2 * math.pi * 30 * math.pi * 25)):
    _got = _revolved_volume(_loop)
    check(f"the shipped closed form is exact for a {_name}",
          abs(_got - _want) < 1e-6 * _want, f"{_got:.6f} vs {_want:.6f}")

# The arc arithmetic has to be the ADD-IN'S OWN, or the template asserts
# against a shape nobody drew — the drift `GENUS_FN` is compared for.
_addin_arc = next(n for n in ast.walk(ast.parse(_addin))
                  if isinstance(n, ast.FunctionDef) and n.name == "_arc_geometry")
_tmpl_arc = next(n for n in ast.walk(ast.parse(fusion_actions.ARC_GEOMETRY_FN))
                 if isinstance(n, ast.FunctionDef) and n.name == "_arc_geometry")


def _no_docstring(fn):
    """The function's statements with a leading docstring dropped."""
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) \
            and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return "\n".join(ast.unparse(stmt) for stmt in body)


check("  ...and its arc geometry is the add-in's, not a second copy of it",
      _no_docstring(_tmpl_arc) == _no_docstring(_addin_arc),
      f"template:\n{_no_docstring(_tmpl_arc)}\n\nadd-in:\n{_no_docstring(_addin_arc)}")

# A bulge that swings the silhouette across the axis revolves into a solid
# passing through itself. Every STATION can be on or outside the axis and the
# arc between two of them still dip past it, which is why this is measured on
# the loop rather than on the numbers the plan stated.
check("an arc dipping past the axis between two good stations is found",
      _loop_min_x([(0, 0), (10.0, 0), (10.0, 40.0, -14.0), (0, 40.0)])[0] < -1e-6,
      f"{_loop_min_x([(0, 0), (10.0, 0), (10.0, 40.0, -14.0), (0, 40.0)])}")
check("  ...and a waist that stays clear of it is not",
      _loop_min_x([(0, 0), (10.0, 0), (10.0, 40.0, -4.0), (0, 40.0)])[0] >= -1e-9,
      f"{_loop_min_x([(0, 0), (10.0, 0), (10.0, 40.0, -4.0), (0, 40.0)])}")

# ── the real loop helpers, so the volume is measured on the real rounding ───
_helper_ns = {"math": math}
exec(_extract_addin(r"(    _ARC_MIN_BULGE_MM = .*?)(?=\n    def _round_poly)"),
     _helper_ns)                                                 # noqa: S102
exec(_extract_addin(r"(    def _round_poly\(.*?)(?=\n    def _mirror_poly)"),
     _helper_ns)                                                 # noqa: S102
exec(_extract_addin(r"(    def _loop_points_problem\(.*?)(?=\n    def _profile_of)"),
     _helper_ns)                                                 # noqa: S102
_round_loop = _helper_ns["_round_loop"]


def _numeric_loop_volume(loop, per_arc=4000):
    """The same volume by a route that shares no arithmetic with the shipped
    one: sample every edge into a dense polyline and integrate pi x^2 dy.

    A second, independent statement of the same fact — the idiom
    `test_knowledge_consistency` uses on the family table. If the two disagree
    it says one of them is wrong without saying which, and the textbook solids
    above are what settle it.

    It reads the loop the template actually DREW rather than the stations it
    was given, which is what lets it check the rounded case too: a corner
    radius changes the solid, and a stub feeding back the volume of the
    unrounded stations would fail a correct rounding and pass a broken one.
    """
    pts = [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0)
           for p in loop]
    dense = []
    for i in range(len(pts)):
        a3, b3 = pts[i], pts[(i + 1) % len(pts)]
        bulge = a3[2]
        if not bulge:
            dense.append((a3[0], a3[1]))
            continue
        a, b = (a3[0], a3[1]), (b3[0], b3[1])
        dx, dy = b[0] - a[0], b[1] - a[1]
        chord = math.hypot(dx, dy)
        ux, uy = dx / chord, dy / chord
        nx, ny = -uy, ux
        half = chord / 2.0
        radius = (bulge * bulge + half * half) / (2.0 * abs(bulge))
        offset = (bulge * bulge - half * half) / (2.0 * bulge)
        cx = (a[0] + b[0]) / 2.0 + nx * offset
        cy = (a[1] + b[1]) / 2.0 + ny * offset
        mid = ((a[0] + b[0]) / 2.0 + nx * bulge, (a[1] + b[1]) / 2.0 + ny * bulge)

        def _ang(p, _cx=cx, _cy=cy):
            return math.atan2(p[1] - _cy, p[0] - _cx)

        def _wrap(t):
            return (t + math.pi) % (2.0 * math.pi) - math.pi

        start = _ang(a)
        to_end = _wrap(_ang(b) - start)
        to_mid = _wrap(_ang(mid) - start)
        if to_end == 0.0 or (to_mid > 0.0) != (to_end > 0.0) \
                or abs(to_mid) > abs(to_end):
            to_end -= math.copysign(2.0 * math.pi, to_end or 1.0)
        for k in range(per_arc):
            t = start + to_end * k / per_arc
            dense.append((cx + radius * math.cos(t), cy + radius * math.sin(t)))
    dense.append(dense[0])
    return abs(sum(
        math.pi / 3.0 * (dense[i + 1][1] - dense[i][1])
        * (dense[i][0] ** 2 + dense[i][0] * dense[i + 1][0] + dense[i + 1][0] ** 2)
        for i in range(len(dense) - 1)))


def _run_revolve_outline(volume=None, landed=None, **over):
    args = {**SAMPLE["revolve_outline"], **over}
    loop, printed = [], []
    rendered = fusion_actions.render(fusion_actions.get("revolve_outline"), args)
    stations = (args["stations_mm"] if not isinstance(args["stations_mm"], str)
                else [tuple(float(n) for n in g.split(","))
                      for g in args["stations_mm"].split(";")])
    zs = [s[1] for s in stations]
    lo, hi = landed if landed else (min(zs), max(zs))

    body = _Stub()
    body.name = ""
    body.boundingBox.minPoint.z, body.boundingBox.maxPoint.z = lo / 10.0, hi / 10.0
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    root = _Stub()
    root.features.revolveFeatures.add = lambda _inp: feat

    def _drew(_sk, points, **_kw):
        # The body Fusion "built" is the loop that was actually drawn, measured
        # by the independent integrator. A stub that answered with the
        # template's own `expected` would make the volume assertion circular.
        loop.extend(tuple(x) for x in points)
        body.physicalProperties.volume = (
            (volume if volume is not None else _numeric_loop_volume(loop))
            / 1000.0)

    env = {"root": root, "adsk": _Stub(), "math": math,
           "arc_poly": _drew,
           "round_loop": _round_loop,
           "profile_of": lambda *a: _Stub(), "val_deg": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(rendered, "<revolve_outline>", "exec"), env)  # noqa: S102
    except Exception as exc:                                     # noqa: BLE001
        return loop, printed, exc
    return loop, printed, None


_pts, _l, _err = _run_revolve_outline()
check("a four-station bottle silhouette builds", _err is None, f"{_err}")
# ON xZ SKETCH-Y RUNS DOWNWARD, so a height above the table is a NEGATIVE
# sketch-Y. This is the sign that hung every revolve_profile body below the
# origin for months and built a water bottle with its neck at the bottom.
check("  ...with every stated height sketched at NEGATIVE sketch-y",
      _err is None and [p[1] for p in _pts][:4] == [0.0, -120.0, -150.0, -180.0],
      f"{_pts}")
check("  ...and the axis return closing the loop at r=0",
      _err is None and [tuple(p) for p in _pts[-2:]] == [(0.0, -180.0), (0.0, 0.0)],
      f"{_pts[-2:]}")
check("  ...reporting the exact volume the stations describe",
      _err is None and any("of an expected" in ln for ln in _l), f"{_l}")
_d, _l, _err = _run_revolve_outline(volume=100.0)
check("a body that is not the solid the stations describe is refused",
      _err is not None and "is not the one stated" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(landed=(-180.0, 0.0))
check("a body that came back mirrored about z=0 is refused",
      _err is not None and "NEGATIVE sketch-Y" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="30,0; 30,120; 14,60")
check("stations that run back DOWN the part are refused",
      _err is not None and "from the foot upward" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="30,0; 30,120; -4,150")
check("a NEGATIVE radius — the profile written across the axis — is refused",
      _err is not None and "wrong side of the axis" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="0,0; 0,120; 0,180")
check("a silhouette lying entirely on the axis is refused",
      _err is not None and "nothing to turn" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="30,50; 24,50; 10,50")
check("a silhouette with no height is refused",
      _err is not None and "no thickness" in str(_err), f"{_err}")
# A profile that closes ON the axis must not be refused for repeating a point:
# poly() rejects a zero-length segment, correctly, and a cone's apex sits at
# exactly the corner the axis return would add.
_pts, _l, _err = _run_revolve_outline(stations_mm="30,0; 20,60; 0,90")
check("a silhouette that closes at r=0 does not repeat the axis point",
      _err is None and len({tuple(p) for p in _pts}) == len(_pts), f"{_pts}")

# ── THE CONTOUR BOTTLE, which is the whole reason any of this changed ───────
# Heel, swelling belly, waist, shoulder, neck, lip: three curved runs and three
# straight ones in one silhouette. Neither of the other two revolve actions can
# state it, and before the bulge landed this action REFUSED it outright.
_COKE = "27,0; 31,18,2.5; 30,60,-3.5; 32,120,4; 13,168; 13,193"
_pts, _l, _err = _run_revolve_outline(stations_mm=_COKE)
check("a silhouette that is BOTH stepped and curved builds", _err is None,
      f"{_err}")
check("  ...drawing one arc per bulged run and lines for the rest",
      _err is None and sum(1 for p in _pts if len(p) > 2 and p[2]) == 3,
      f"{[p for p in _pts if len(p) > 2 and p[2]]}")
# The volume the template computed had to survive being compared against a
# dense numerical integration that shares none of its arithmetic — a frustum
# sum would be out by the whole of the curve.
_stations = [tuple(float(n) for n in g.split(",")) for g in _COKE.split(";")]
_numeric = _numeric_loop_volume(_pts)
_frustum = abs(sum(
    math.pi / 3.0 * (_stations[i + 1][1] - _stations[i][1])
    * (_stations[i][0] ** 2 + _stations[i][0] * _stations[i + 1][0]
       + _stations[i + 1][0] ** 2)
    for i in range(len(_stations) - 1)))
check("  ...and it is checked against a volume that includes the curves",
      _err is None and abs(_numeric - _frustum) > 0.005 * _numeric,
      f"curved {_numeric:.1f} vs chord-only {_frustum:.1f} — if these agreed, "
      f"the old frustum sum would have been check enough and the tolerance "
      f"would be doing the work instead of the arithmetic")
# THE SIGN IS THE WHOLE THING, exactly as it is for revolve_curved_profile.
# arc_poly's bulge is signed to the LEFT of travel and this template mirrors
# the height axis, so a template that "corrected" for the mirror would bow
# every curve the wrong way — building a waist where a belly was asked for,
# cleanly, with a plausible bounding box.
_belly = _run_revolve_outline(stations_mm="20,0; 20,100,6; 20,200")[1]
_waist = _run_revolve_outline(stations_mm="20,0; 20,100,-6; 20,200")[1]
_straight = math.pi * 20.0 ** 2 * 200.0
check("a POSITIVE bulge swells the body outward, a negative one waists it in",
      float(_belly[0].split()[2]) > _straight > float(_waist[0].split()[2]),
      f"belly {_belly[0]} / straight {_straight:.1f} / waist {_waist[0]}")

_d, _l, _err = _run_revolve_outline(stations_mm="20,0,3; 30,0; 30,50")
check("a bulge on a horizontal STEP is refused — there is no outward there",
      _err is not None and "flat ring" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="20,0; 25,20; 30,50,3")
check("a bulge on the LAST station is refused — no run leaves it",
      _err is not None and "nothing leaves it" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="10,0; 10,40,-14; 10,80")
check("a bulge swinging the silhouette across the axis is refused",
      _err is not None and "PAST the axis" in str(_err), f"{_err}")

# ── corner radii, which is the other half of a silhouette that flows ────────
_sharp = _run_revolve_outline(stations_mm="30,0; 30,100; 12,120; 12,150")
_round = _run_revolve_outline(stations_mm="30,0; 30,100; 12,120; 12,150",
                              corner_r_mm=6)
check("corner_r_mm rounds the silhouette's corners into the profile",
      _round[2] is None
      and sum(1 for p in _round[0] if len(p) > 2 and p[2]) == 4,
      f"{_round[2] or _round[0]}")
# THE AXIS CORNERS MUST STAY SQUARE. They are the loop's return path rather
# than any part of the silhouette; rounding them draws a shape the plan never
# asked for, and at r=0 the arc crosses the axis and revolves into a solid that
# passes through itself. A single shared radius could not have left them alone,
# which is why round_loop grew a per-corner form.
_axis_pts = [p for p in _round[0] if abs(p[0]) < 1e-9]
check("  ...and leaves every corner ON THE AXIS square",
      _round[2] is None and len(_axis_pts) == 2
      and all(len(p) == 2 or not p[2] for p in _axis_pts), f"{_axis_pts}")
check("  ...taking real material off, and not much of it",
      _round[2] is None and _sharp[2] is None
      and 0 < (float(_sharp[1][0].split()[2]) - float(_round[1][0].split()[2]))
      < 0.05 * float(_sharp[1][0].split()[2]),
      f"sharp {_sharp[1][0]} / rounded {_round[1][0]}")
_d, _l, _err = _run_revolve_outline(stations_mm="20,0; 25,40,3; 25,80",
                                    corner_r_mm=4)
check("a corner radius and per-run bulges together are refused",
      _err is not None and "State one or the other" in str(_err), f"{_err}")
_d, _l, _err = _run_revolve_outline(stations_mm="20,0; 22,20; 20,40",
                                    corner_r_mm=-2)
check("a negative corner radius is refused",
      _err is not None and "cannot be negative" in str(_err), f"{_err}")


# ═════════════════════════════════════════════════════════════════════════════
section("extrude_ellipse is an oval, and pi/4 is what proves it")
# sketchEllipses had ZERO occurrences in this repo. An ellipse is defined by
# three points and only one order of them is right: passing the minor point at
# the major's distance builds a CIRCLE, which is a clean body with a sensible
# bounding box that every downstream check passes.


def _run_ellipse(volume=None, landed=None, **over):
    args = {**SAMPLE["extrude_ellipse"], **over}
    made, printed = [], []
    rendered = fusion_actions.render(fusion_actions.get("extrude_ellipse"), args)
    honest = (math.pi / 4.0 * args["major_dia_mm"] * args["minor_dia_mm"]
              * args["height_mm"])
    base = float(args.get("base_z_mm", 0.0))
    lo, hi = landed if landed else (base, base + args["height_mm"])

    body = _Stub()
    body.name = ""
    body.boundingBox.minPoint.z, body.boundingBox.maxPoint.z = lo / 10.0, hi / 10.0
    body.physicalProperties.volume = (
        (volume if volume is not None else honest) / 1000.0)
    feat = _Stub()
    feat.bodies.item = lambda _i: body
    sketch = _Stub()

    class Ellipses:
        def add(self, centre, major, minor):
            made.append((centre, major, minor))
            return _Stub()

    sketch.sketchCurves.sketchEllipses = Ellipses()
    root = _Stub()
    root.sketches.add = lambda _plane: sketch
    root.features.extrudeFeatures.add = lambda _inp: feat
    env = {"root": root, "adsk": _Stub(), "math": math,
           "p3d": lambda x, y: (x, y),
           "profile_of": lambda *a: _Stub(), "val_mm": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(rendered, "<ellipse>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return made, printed, exc
    return made, printed, None


_made, _l, _err = _run_ellipse()
check("an oval builds", _err is None, f"{_err}")
check("  ...from three points: the centre, the major END, a point on the curve",
      _err is None and len(_made) == 1 and len(_made[0]) == 3, f"{_made}")
_c, _maj, _min = _made[0] if _made else ((0, 0), (0, 0), (0, 0))
check("  ...with the major point a HALF-major out, turned by rotate_deg",
      abs(math.hypot(_maj[0] - _c[0], _maj[1] - _c[1]) - 20.0) < 1e-6
      and abs(math.degrees(math.atan2(_maj[1] - _c[1], _maj[0] - _c[0])) - 30.0)
      < 1e-6, f"{_c} -> {_maj}")
# THE HALF THAT SILENTLY BUILDS A CIRCLE. The third point must be a half-MINOR
# out, perpendicular; at a half-major it is the same ellipse turned 90 degrees,
# i.e. a circle when the two match.
check("  ...and the third point a half-MINOR out, square to the major",
      abs(math.hypot(_min[0] - _c[0], _min[1] - _c[1]) - 12.0) < 1e-6
      and abs((_maj[0] - _c[0]) * (_min[0] - _c[0])
              + (_maj[1] - _c[1]) * (_min[1] - _c[1])) < 1e-6,
      f"{_c} -> {_min}")
_made, _l, _err = _run_ellipse(volume=math.pi / 4.0 * 40 * 40 * 15)
check("a body that came out CIRCULAR is refused, not reported",
      _err is not None and "not the oval that was asked for" in str(_err),
      f"{_err}")
_made, _l, _err = _run_ellipse(minor_dia_mm=50)
check("a minor diameter larger than the major is refused",
      _err is not None and "MAJOR one is the long diameter" in str(_err),
      f"{_err}")
check("a stacked oval stands on its own base",
      _run_ellipse(base_z_mm=20)[2] is None)
_made, _l, _err = _run_ellipse(base_z_mm=20, landed=(0.0, 15.0))
check("  ...and one that ignored its base is refused",
      _err is not None and "asked to stand" in str(_err), f"{_err}")


# ═════════════════════════════════════════════════════════════════════════════
section("face_pocket cuts into a SIDE, which nothing could do")
# Every other cut in the catalog is sketched square to Z and driven down, so a
# recess in the side of a part — a cable exit, a switch cut-out, a finger
# scallop — was not expressible at all. Two things make it safe: the face is
# picked by which way it LOOKS (never by an extreme coordinate, which ties on a
# revolved body and shelled thirteen mugs down their side), and which way is
# INTO the body is MEASURED through the sketch rather than assumed.


class _FaceList(list):
    """A face collection: iterable AND carrying `.count`, as Fusion's is."""

    @property
    def count(self):
        return len(self)


def _run_face_pocket(volumes=(96000.0, 95000.0), genus=(0, 0), bodies=(1, 1),
                     looks=("front", "top", "right"), flip_sketch=False,
                     projected=4, projected_deletable=True, void=False, **over):
    """Execute the template against a body whose faces look known ways.

    `void` leaves a SEALED cavity once the cut has run: one more shell, with
    the genus unchanged — the live signature of a pocket cut into the wrong
    face, which the volume, the genus and the body count all read as healthy.
    """
    _cut = {"done": False}
    args = {**SAMPLE["face_pocket"], **over}
    drawn = {"poly": [], "round": [], "circle": [], "reach": []}
    printed = []
    rendered = fusion_actions.render(fusion_actions.get("face_pocket"), args)
    dirs = {"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0),
            "front": (0.0, -1.0, 0.0), "back": (0.0, 1.0, 0.0),
            "left": (-1.0, 0.0, 0.0), "right": (1.0, 0.0, 0.0)}
    axes = {"top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            "bottom": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            "back": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            "left": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0))}

    class Plane:
        """Stands in for adsk.core.Plane, which the template isinstance()s."""

        def __init__(self, normal):
            self.normal = normal

    class Cylinder:
        """A round side — a real face, and NOT one a sketch can sit on."""

        def __init__(self, normal):
            self.normal = normal

    class Face:
        def __init__(self, look, planar=True, out=5.0):
            self.look = look
            n = dirs[look]
            geom = Plane if planar else Cylinder
            # A face named in _FP_REVERSED reports its PLANE's normal the other
            # way round with isParamReversed set — the way Fusion reports an
            # extrude's bottom face, which lies on its sketch plane and points
            # UP. It still LOOKS along `n`, so its box sits where it did.
            reversed_ = look in globals().get("_FP_REVERSED", ())
            gn = tuple(-c for c in n) if reversed_ else n
            self.isParamReversed = reversed_
            self.geometry = geom(types.SimpleNamespace(x=gn[0], y=gn[1], z=gn[2]))
            centre = tuple(c * out for c in n)
            # A real face has extent ALONG ITS OWN AXES; the default of none
            # is what every test written before the on-face rule assumed, and
            # it reads as "the pocket is not inside this face" — the old,
            # strict behaviour. `_FP_FACE_HALF_CM` gives it a size (cm, as
            # Fusion reports it).
            half = globals().get("_FP_FACE_HALF_CM", 0.0)
            u, v = axes[look]
            lo = tuple(centre[i] - half * (abs(u[i]) + abs(v[i])) for i in range(3))
            hi = tuple(centre[i] + half * (abs(u[i]) + abs(v[i])) for i in range(3))
            self.boundingBox = types.SimpleNamespace(
                minPoint=types.SimpleNamespace(x=lo[0], y=lo[1], z=lo[2]),
                maxPoint=types.SimpleNamespace(x=hi[0], y=hi[1], z=hi[2]))
            self.loops = types.SimpleNamespace(count=1)

    faces = _FaceList(Face(look) for look in looks)
    vols = iter(list(volumes) + [volumes[-1]] * 8)
    counts = iter(list(bodies) + [bodies[-1]] * 8)
    genera = iter(list(genus) + [genus[-1]] * 8)

    class Body:
        name = args["body_name"]

        @property
        def physicalProperties(self):
            return types.SimpleNamespace(volume=next(vols) / 1000.0)

        @property
        def vertices(self):
            # GENUS_FN reads vertices first, so the sequence is pulled here and
            # the vertex count solved backwards from the genus wanted:
            # 2s - (v - e + 2f - l) = 2g with s=1, l=f gives v = e + 2 - 2g - f.
            # Solved with the LIVE shell count, so a void changes the shells
            # and not the genus — or the genus guard would catch it first and
            # the shell guard would be tested by nothing.
            want = next(genera)
            return types.SimpleNamespace(
                count=12 + 2 * self.shells.count - 2 * want - len(faces))

        edges = types.SimpleNamespace(count=12)

        @property
        def shells(self):
            return types.SimpleNamespace(count=2 if (void and _cut["done"]) else 1)

    # Set on the instance rather than in the class body: a class body does not
    # see the enclosing function's locals, so `faces = faces` there is a
    # NameError rather than the capture it looks like.
    Body.faces = faces
    body = Body()

    class Bodies:
        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return body

        def __iter__(self):
            return iter([body])

    class Projected:
        """One curve of the face's own boundary, auto-projected into a sketch
        created ON that face. Measured live on 2704.1.53: `sketches.add(face)`
        comes back with four of these, all isReference, and the sketch already
        closes into one profile before the pocket is drawn — so drawing the
        pocket inside makes TWO and profile_of() refuses to guess between the
        pocket and the ring of face around it. That is not an edge case: it is
        every face of every body, and this action could not cut any of them."""

        def __init__(self, owner):
            self.owner = owner

        def deleteMe(self):
            if not projected_deletable:
                raise RuntimeError("3 : the projected edge is referenced")
            self.owner.items.remove(self)
            return True

    class Curves:
        def __init__(self, sketch):
            self.sketchCircles = sketch
            self.items = []
            self.items.extend(Projected(self) for _ in range(projected))

        @property
        def count(self):
            return len(self.items)

        def __iter__(self):
            return iter(list(self.items))

    class Sketch:
        profiles = types.SimpleNamespace(count=1)

        def __init__(self):
            self.sketchCurves = Curves(self)

        def addByCenterRadius(self, centre, radius):
            drawn["circle"].append((centre, radius))

        def modelToSketchSpace(self, point):
            # A sketch on a planar face is square to it: the two world axes
            # spanning the face become the sketch's own x and y, and the axis
            # the face LOOKS along becomes its z. `flip_sketch` is Fusion
            # orienting that z the other way, which this action must not
            # assume it will not do.
            n = dirs[args["face"]]
            u, v = axes[args["face"]]
            dot = lambda a: sum(point[i] * a[i] for i in range(3))  # noqa: E731
            along = dot(n)
            return types.SimpleNamespace(
                x=dot(u) / 10.0, y=dot(v) / 10.0,
                z=(-along if flip_sketch else along) / 10.0)

    sketch = Sketch()

    class ExtrudeInput:
        participantBodies = ()

        def setDistanceExtent(self, _symmetric, distance):
            drawn["reach"].append(distance)

    class Extrudes:
        def createInput(self, _prof, _op):
            return ExtrudeInput()

        def add(self, _inp):
            _cut["done"] = True
            return _Stub()

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches.add = lambda _f: sketch
    root.features.extrudeFeatures = Extrudes()
    env = {"root": root, "math": math,
           "adsk": types.SimpleNamespace(
               core=types.SimpleNamespace(Plane=Plane),
               fusion=types.SimpleNamespace(FeatureOperations=_Stub())),
           "poly": lambda _sk, p: drawn["poly"].append([tuple(x) for x in p]),
           "round_poly": lambda _sk, p, r: drawn["round"].append(
               ([tuple(x) for x in p], r)),
           "profile_of": lambda *a: _Stub(),
           "p3d": lambda x, y, z=0.0: (x, y, z),
           "val_mm": lambda v: v, "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(rendered, "<face_pocket>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return drawn, printed, exc
    return drawn, printed, None


# The sample cuts a 20 x 12 x 4 pocket into the FRONT face — 960 mm3.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0))
check("a pocket in the front face builds", _err is None, f"{_err}")
check("  ...drawn as a closed loop through poly(), never a chain of lines",
      _err is None and len(_d["poly"]) == 1 and len(_d["poly"][0]) == 4,
      f"{_d['poly']}")
check("  ...and reports what it removed against what it describes",
      _err is None and any("pocket in" in ln and "100%" in ln for ln in _l),
      f"{_l}")

# THE FACE IS PICKED BY WHICH WAY IT LOOKS. On a body whose only flat face
# points the other way there is nothing to cut, and saying so beats falling
# through to a face pointing anywhere at all — the tie that shelled thirteen
# mugs down their own side and reported success every time.
_d, _l, _err = _run_face_pocket(looks=("top", "bottom"))
check("a body with no face looking that way is refused, not cut anyway",
      _err is not None and "no flat" in str(_err)
      and "face to cut into" in str(_err), f"{_err}")
check("  ...saying why a round side cannot carry the sketch",
      _err is not None and "cylinder, not a plane" in str(_err), f"{_err}")

# THE FACE'S OWN BOUNDARY COMES WITH THE SKETCH, and until this action was
# executed against real Fusion nothing here knew that. `sketches.add(face)`
# auto-projects the face outline, so the pocket is never the only region and
# profile_of() refuses — correctly — leaving the action unable to cut ANY face
# of ANY body. Driven from four projected curves, which is what a rectangular
# face actually returns.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                projected=4)
check("a sketch that arrived with the face's own outline in it still builds",
      _err is None, f"{_err}")
check("  ...because the projected edges are cleared before the pocket is drawn",
      len(_d["poly"]) == 1, f"{_d['poly']}")
# ...and if they cannot be cleared the action says so instead of handing
# profile_of() a sketch it will refuse with a message about self-intersecting
# segments, which is about the pocket and not about the face.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                projected=4, projected_deletable=False)
check("projected edges that cannot be cleared are reported as what they are",
      _err is not None and "projected edge" in str(_err), f"{_err}")
check("  ...naming the face and the way round it",
      _err is not None and "cut_pocket" in str(_err), f"{_err}")

# WHICH WAY IS INTO THE BODY IS MEASURED, NOT ASSUMED. Fusion chooses the
# sketch's own axes on a face, and a guessed sign cuts outward into air —
# which removes nothing and reports success. The ASSERTION has to be on the
# distance the extrude was actually given: a template that hardcoded +depth
# passes every "it built" check here, because the fake cuts wherever it is
# told. That mutation was MISSED until this compared the two orientations.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0))
_normal_reach = list(_d["reach"])
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                flip_sketch=True)
_flipped_reach = list(_d["reach"])
check("the cut direction follows the sketch Fusion actually made",
      _err is None, f"{_err}")
check("  ...so a sketch oriented the other way is cut the other way",
      len(_normal_reach) == 1 and len(_flipped_reach) == 1
      and _normal_reach[0] == -_flipped_reach[0]
      and abs(abs(_normal_reach[0]) - 4.0) < 1e-9,
      f"{_normal_reach} vs {_flipped_reach}")
check("  ...and the cut is SCOPED to the body it was asked to cut",
      "participantBodies" in fusion_actions.render(
          fusion_actions.get("face_pocket"), SAMPLE["face_pocket"]),
      "an unscoped cut consumes every body it passes through")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0))
check("a pocket that removed nothing is refused",
      _err is not None and "removed nothing" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 100.0))
check("  ...and one cutting mostly air off the edge of the face",
      _err is not None and "cutting air" in str(_err), f"{_err}")
# A COUNTERBORE OVER A HOLE removes only the ring the hole left — 36% of the
# cylinder it describes for a 3.5 mm pocket over a 2.8 mm hole — and was
# refused as "cutting air" (20261008_144235), which also threw away the rest of
# its batch. Whether a pocket hangs off the face is where it STANDS.
_FP_FACE_HALF_CM = 4.0                       # a face 80 mm each way
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 100.0))
check("a pocket wholly ON the face that removed little (a hole was there) is accepted",
      _err is None, f"{_err}")
check("  ...and the log says the shortfall is not a fault",
      "already empty" in "\n".join(map(str, _l)) or "already empty" in str(_d),
      f"{_l}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 100.0),
                                center_x_mm=35)
check("  ...but the same shortfall with the pocket past the face's edge is refused",
      _err is not None and "cutting air" in str(_err), f"{_err}")
del _FP_FACE_HALF_CM
# The volume drop of a pocket that broke out of the far side looks exactly like
# the volume drop of one that stopped. The genus is the only witness.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                genus=(0, 1))
check("a pocket that came out of the far side is refused",
      _err is not None and "came out of" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                bodies=(1, 2))
check("  ...and one that severed the body into pieces",
      _err is not None and "severed" in str(_err), f"{_err}")

_round_vol = math.pi / 4.0 * 20 * 20 * 4
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - _round_vol),
                                shape="round", width_mm=None, length_mm=20)
check("a ROUND pocket is a circle, not a four-cornered one",
      _err is None and len(_d["circle"]) == 1 and not _d["poly"],
      f"{_err or _d}")
_d, _l, _err = _run_face_pocket(shape="round")
check("a round pocket carrying a width is refused",
      _err is not None and "one diameter" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(shape="rect", width_mm=None)
check("a rect pocket with no width is refused",
      _err is not None and "needs width_mm" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 900.0),
                                corner_r_mm=3)
check("a rounded pocket goes through round_poly",
      _err is None and len(_d["round"]) == 1 and _d["round"][0][1] == 3.0,
      f"{_d}")

# THE CORNERS ARE PLACED ON THE FACE'S OWN TWO AXES, in world coordinates, so
# the rectangle's orientation is a fact about the face rather than about
# whatever axes Fusion chose for the sketch. On the FRONT face those axes are
# world X and world Z.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0))
_corners = _d["poly"][0] if _d["poly"] else []
# On the FRONT face those axes are world X and world Z, so a 20 x 12 pocket
# centred at (10, -25, 18) spans x 0..20 and z 12..24. Reading the second axis
# as world Y instead collapses the rectangle to a line — which is what a
# template that assumed the sketch's axes rather than measuring them does.
check("the rectangle spans the face's own two world axes",
      len(_corners) == 4
      and sorted({round(c[0], 3) for c in _corners}) == [0.0, 20.0]
      and sorted({round(c[1], 3) for c in _corners}) == [12.0, 24.0],
      f"{_corners}")


# ═════════════════════════════════════════════════════════════════════════════
section("pattern_circular asserts the EXACT count")
# This installation's RECTANGULAR pattern returns 6 elements for a 2x1 request,
# reproduced with no project code in the way and every input property reading
# back exactly as asked. The weaker `more than before` guard reads 6 as a
# success, so whatever Fusion does here the step must not report a ring of six
# as the ring of three that was planned.


def _run_circular(bodies=(4, 6), **over):
    args = {**SAMPLE["pattern_circular"], **over}
    printed, built = [], []
    rendered = fusion_actions.render(fusion_actions.get("pattern_circular"), args)
    counts = iter(list(bodies) + [bodies[-1]] * 8)

    body = _Stub()
    body.name = args["body_name"]
    body.physicalProperties.volume = 1.0

    class Bodies:
        @property
        def count(self):
            return next(counts)

        def itemByName(self, _name):
            return body

        def __iter__(self):
            return iter([body])

    root = _Stub()
    root.bRepBodies = Bodies()
    root.features.circularPatternFeatures.add = lambda inp: built.append(inp)
    env = {"root": root, "adsk": _Stub(), "val_deg": lambda v: v,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(rendered, "<circular>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc
    return printed, None


_l, _err = _run_circular(bodies=(4, 6))
check("three feet about Z: the body count moves by exactly two",
      _err is None, f"{_err}")
check("  ...and says so", _err is None and any("4 -> 6" in ln for ln in _l),
      f"{_l}")
_l, _err = _run_circular(bodies=(4, 10))
check("a pattern that made three times what was asked is REFUSED",
      _err is not None and "moved by" in str(_err), f"{_err}")
check("  ...and is told NOT to compensate by asking for a different number",
      _err is not None and "Do NOT" in str(_err) and "copyToComponent" in str(_err),
      f"{_err}")
_l, _err = _run_circular(count=1)
check("a pattern of one is refused", _err is not None and "no copies" in str(_err),
      f"{_err}")
_l, _err = _run_circular(angle_deg=0.0)
check("a total angle of zero is refused",
      _err is not None and "must be over 0" in str(_err), f"{_err}")
for _axis in ("x", "y", "z"):
    _l, _err = _run_circular(axis=_axis)
    check(f"  ...and `{_axis}` reaches a construction axis", _err is None,
          f"{_err}")


# ═════════════════════════════════════════════════════════════════════════════
section("emboss_text puts a label on a part, or refuses to pretend it did")
# EXECUTED against real Fusion 2704.1.53, and it settled the one thing that
# could not be reasoned out: a SketchText makes NO PROFILES AT ALL. After
# texts.add the sketch reports profiles=0 and four curves — the boundary box
# of the multi-line placement, not the letters — so collecting sk.profiles
# came back empty for every label ever passed and the action refused a string
# that renders perfectly well. The SketchText object ITSELF is what
# extrudeFeatures.createInput takes, and that is what these checks pin. The
# rest of the surface is still the most version-sensitive in the catalog, so
# the two enum lookups and the input factory stay probed rather than assumed.


class _Collection:
    """adsk.core.ObjectCollection: add() and count, nothing else."""

    def __init__(self):
        self.items = []

    def add(self, item):
        self.items.append(item)

    @property
    def count(self):
        return len(self.items)


def _run_text(volumes=(96000.0, 95900.0), makes_text=True, has_make=True,
              has_align=True, **over):
    args = {**SAMPLE["emboss_text"], **over}
    printed, made = [], []
    rendered = fusion_actions.render(fusion_actions.get("emboss_text"), args)
    vols = iter(list(volumes) + [volumes[-1]] * 8)

    body = _Stub()
    body.name = args["body_name"]

    class Body:
        name = args["body_name"]

        @property
        def physicalProperties(self):
            return types.SimpleNamespace(volume=next(vols) / 1000.0)

    body = Body()

    class Texts:
        def add(self, tin):
            made.append(tin)
            # A SketchText, which is the thing the extrude has to be given.
            return None if not makes_text else types.SimpleNamespace(
                objectType="adsk::fusion::SketchText")

    texts = Texts()
    if has_make:
        texts.createInput2 = lambda text, height: _Stub()

    sketch = _Stub()
    sketch.sketchTexts = texts
    # ZERO, the way real Fusion reports it after texts.add. A fake that handed
    # back a profile list would let the old profile-collecting template pass
    # while it could not build a label on any real machine.
    sketch.profiles = _FaceList([])
    extruded = []

    class ExtrudeInput:
        participantBodies = ()

        def setDistanceExtent(self, _symmetric, _distance):
            return None

    class Extrudes:
        def createInput(self, prof, _op):
            extruded.append(prof)
            return ExtrudeInput()

        def add(self, _inp):
            return _Stub()

    root = _Stub()
    root.bRepBodies.itemByName = lambda _n: body
    root.sketches.add = lambda _p: sketch
    root.features.extrudeFeatures = Extrudes()
    align = (types.SimpleNamespace(CenterHorizontalAlignment="c"),
             types.SimpleNamespace(MiddleVerticalAlignment="m")) if has_align \
        else (types.SimpleNamespace(), types.SimpleNamespace())
    env = {"root": root, "math": math,
           "adsk": types.SimpleNamespace(
               core=types.SimpleNamespace(
                   HorizontalAlignments=align[0], VerticalAlignments=align[1],
                   ObjectCollection=types.SimpleNamespace(
                       create=lambda: _Collection())),
               fusion=types.SimpleNamespace(FeatureOperations=_Stub())),
           "p3d": lambda x, y, z=0.0: (x, y, z),
           "val_mm": lambda v: v, "mm": lambda v: v / 10.0,
           "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    try:
        exec(compile(rendered, "<text>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return printed, exc, extruded
    return printed, None, extruded


_l, _err, _x = _run_text()
check("an engraved label builds", _err is None, f"{_err}")
# THE LOAD-BEARING ONE. The sketch reports no profiles, exactly as real Fusion
# does, so a template that collects sk.profiles gets an empty collection and
# cannot build anything — this asserts the SketchText itself reached the
# extrude.
check("  ...from the SketchText itself, never a collection of profiles",
      len(_x) == 1
      and getattr(_x[0], "objectType", "") == "adsk::fusion::SketchText",
      f"{_x}")
# THE DIRECTION IS THE WHOLE FAILURE: a label extruded the wrong way cuts
# nothing and joins nothing, the feature builds, and the part comes out blank.
_l, _err, _x = _run_text(volumes=(96000.0, 96000.0))
check("engraving that removed no material is refused",
      _err is not None and "removed no material" in str(_err), f"{_err}")
_l, _err, _x = _run_text(volumes=(96000.0, 96000.0), mode="raise")
check("raising that added no material is refused",
      _err is not None and "added no material" in str(_err), f"{_err}")
_l, _err, _x = _run_text(volumes=(96000.0, 96100.0), mode="raise")
check("  ...and a raised label that did add material builds", _err is None,
      f"{_err}")
_l, _err, _x = _run_text(makes_text=False)
check("a Fusion that made no sketch text at all is refused",
      _err is not None and "did not create a sketch text" in str(_err),
      f"{_err}")
# An empty label never reaches the template: the `text` slot itself refuses
# it at render time, which is why there is no guard for it in the script.
try:
    fusion_actions.render(fusion_actions.get("emboss_text"),
                          {**SAMPLE["emboss_text"], "text": "   "})
    _blank = None
except Exception as exc:                                         # noqa: BLE001
    _blank = exc
check("an empty label is refused before a script is even rendered",
      _blank is not None and "is empty" in str(_blank), f"{_blank}")
_l, _err, _x = _run_text(has_make=False)
check("a Fusion with no SketchTexts input factory says so",
      _err is not None and "createInput2" in str(_err), f"{_err}")
_l, _err, _x = _run_text(has_align=False)
check("  ...and one missing the alignment enums refuses to place by guesswork",
      _err is not None and "guesswork" in str(_err), f"{_err}")
try:
    fusion_actions.render(fusion_actions.get("emboss_text"),
                          {**SAMPLE["emboss_text"], "text": "line\nbreak"})
    check("a label carrying a newline is refused by the slot", False)
except fusion_actions.ActionError as exc:
    check("a label carrying a newline is refused by the slot",
          "control character" in str(exc), str(exc))
try:
    fusion_actions.render(fusion_actions.get("emboss_text"),
                          {**SAMPLE["emboss_text"], "text": "x" * 100})
    check("a paragraph is refused by the slot", False)
except fusion_actions.ActionError as exc:
    check("a paragraph is refused by the slot", "64 at most" in str(exc),
          str(exc))
# The label is a LITERAL, never spliced: a quote in it must not terminate the
# string and become code.
_quoted = fusion_actions.render(
    fusion_actions.get("emboss_text"),
    {**SAMPLE["emboss_text"], "text": "it's 350 ml"})
check("a label containing a quote still parses as Python",
      llm.check_script(_quoted) is None, str(llm.check_script(_quoted))[:200])
check("  ...and reaches the script as a STRING LITERAL, never as code",
      any(isinstance(n, ast.Constant) and n.value == "it's 350 ml"
          for n in ast.walk(ast.parse(_quoted))),
      "an apostrophe that terminated the literal would be a way to get "
      "free-form code back in through the side door")

# GENERIC OVER THE CATALOG, not scoped to the one action that has a text slot
# today. `text` is the first kind whose value may legally contain a quote, and
# the trap is not the literal — repr handles that — it is a message that quotes
# the value BACK into an f-string, where repr's own choice of delimiter
# terminates the string early. The next action with a label will meet it, and
# the check that catches it has to exist before that action does.
_HOSTILE = """it's a "35 ml" mark"""
for _action in fusion_actions.ACTIONS:
    for _slot in _action.slots:
        if _slot.kind != "text":
            continue
        _args = {**SAMPLE[_action.id], _slot.name: _HOSTILE}
        try:
            _code = fusion_actions.render(_action, _args)
        except fusion_actions.ActionError as exc:
            check(f"{_action.id}.{_slot.name} accepts ordinary punctuation",
                  False, str(exc))
            continue
        check(f"{_action.id}.{_slot.name} survives quotes in the value",
              llm.check_script(_code) is None,
              str(llm.check_script(_code))[:200])
        check(f"  ...and {_action.id} carries it as one literal",
              any(isinstance(n, ast.Constant) and n.value == _HOSTILE
                  for n in ast.walk(ast.parse(_code))),
              "the value must reach the script as data, never as code")


# ═════════════════════════════════════════════════════════════════════════════
section("the builder is told what the finished build contains")
# ═════════════════════════════════════════════════════════════════════════════
# THE BUILDER HAS NEVER BEEN GIVEN AN INVENTORY. It gets the intent, the
# parameters and a flat list of steps — plenty for a mug, where one solid
# evolves from step 1 to the end, and not nearly enough for a plan that takes a
# hard form apart: five or six named solids, thirty steps, and no statement
# anywhere of what should exist when it is finished. A piece silently never
# built is the one failure nothing downstream can catch, because an object that
# was never taken apart measures exactly like one that was — same bodies, same
# fill, same footprint, same envelope.

_PIECE_PLAN = {
    "parameters": [], "design_intent": {"archetype": "Bracket"},
    "steps": [
        "1. [extrude_rectangle] Extrude an 80 x 40 plate 12 tall -> body 'Block'.",
        "2. [extrude_polygon] Extrude the wedge 30 tall -> body 'Wedge'.",
        "3. [combine] cut 'Wedge' from 'Block' to leave the inclined face.",
        "4. [sweep_handle] Sweep a Ø10 section onto 'Block' -> body 'Arm'.",
    ],
}
_MUG_PLAN = {
    "parameters": [], "design_intent": {"archetype": "Mug"},
    "steps": ["1. [revolve_profile] Revolve the half-profile -> body 'MugBody'.",
              "2. [shell_body] Shell 'MugBody', top face removed, wall 3.5."],
}


def _piece_prompt(plan, bodies):
    """The prompt the REAL builder receives for this plan, first call only."""
    seen: list[str] = []
    state = {"design_name": "T",
             "bodies": [{"name": n, "volume_cm3": 10.0} for n in bodies],
             "sketches": [], "parameters": [],
             "timeline": [{"index": 0, "name": "S1", "entity_type": "Sketch"}]}

    def vision(prompt, image_path=None, text_model=None):
        seen.append(prompt)
        return json.dumps({"thought": "t", "tool": "done", "summary": "s"})

    old = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
           pipeline.get_fusion_state)
    pipeline.call_vision_model = vision
    pipeline.get_fusion_state = lambda: {"state": state, "render_updated": False}
    try:
        ctx = pipeline.PipelineContext(brief="a bracket")
        ctx.requirements = {"part": "bracket", "process": "3d_print"}
        ctx.plan = plan
        ctx.refresh_state()
        pipeline.run_builder("geometryAgent", ctx, "geometry", None,
                             lambda *a: LOGGED.append(a), max_steps=2)
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state) = old
    return seen[0] if seen else ""


# ── the extraction, which the gate check reads the same convention out of ────
check("the pieces are read off the plan's own marked maker steps",
      design_checks.plan_bodies(_PIECE_PLAN) == ["Block", "Wedge", "Arm"],
      design_checks.plan_bodies(_PIECE_PLAN))
check("  ...in BUILD ORDER, not as a set",
      design_checks.plan_bodies(_PIECE_PLAN)[0] == "Block")
check("  ...and a plan with no markers yields nothing",
      design_checks.plan_bodies(
          {"steps": ["1. Revolve the half-profile -> body 'MugBody'."]}) == [])

# ── and it reaches the prompt that actually goes out ─────────────────────────
# The trap this suite records repeatedly: every check above passes with the
# `_pieces_block` call deleted from `_plan_block`.
_multi = _piece_prompt(_PIECE_PLAN, ["Block"])
check("the REAL builder prompt carries the inventory",
      "PIECES THIS PLAN MAKES" in _multi,
      "reverting the call site in _plan_block passes every check above")
check("  ...saying how many solids the plan makes", "3 separate solids" in _multi)
check("  ...which of them the document holds now",
      "IN THE DOCUMENT  'Block'" in _multi, _multi[-1200:])
check("  ...and which it does not",
      "NOT THERE NOW    'Wedge'" in _multi, _multi[-1200:])
# Read MID-BUILD, where a piece whose step is still ahead is the correct state
# of a correct build. Getting this wording wrong reports a fault in work that
# is going fine, which is the failure this project guards hardest against.
check("  ...framed as an inventory rather than a fault list",
      "INVENTORY, not a fault list" in _multi)
# A wedge subtracted to leave an inclined face is SUPPOSED to disappear.
# Naming only the not-yet-built reading teaches the builder to rebuild a piece
# it correctly used up.
check("  ...naming BOTH innocent reasons a piece is absent",
      "still ahead of you" in _multi and "consumed it" in _multi)
check("  ...and asking for a landing rather than a different approach",
      'named in your summary' in _multi)

# ── and a single-solid plan pays nothing for it ──────────────────────────────
# Every logged plan in this project's history makes exactly one solid, so this
# would otherwise be noise on all of them — on a prompt resent up to
# MAX_PHASE_BUILDER_STEPS times, whose growth this project measures as one of
# the two causes of runs failing to finish.
_single = _piece_prompt(_MUG_PLAN, ["MugBody"])
check("a one-solid plan does not carry the inventory at all",
      "PIECES THIS PLAN MAKES" not in _single,
      "every plan in the logged record makes exactly one solid")
check("  ...and the single-solid prompt is otherwise a real builder prompt",
      "APPROVED BUILD PLAN" in _single,
      "otherwise the check above is silent for the wrong reason")


# ═══════════════════════════════════════════════════════════════════════════
section("perforate_surface — the holes nothing could put in a round side")
# ═══════════════════════════════════════════════════════════════════════════
# `hole` and `face_pocket` both need a FLAT face to sketch on, and a solid of
# revolution has none on its side — CLAUDE.md states that limit outright. So a
# colander, a shaker top, a watering-can rose and a vented dome were all
# equally out of reach, and the gap is a whole class of object rather than one
# design.
#
# The arithmetic is EXECUTED rather than read. Every path line the template
# draws is captured, so where each hole is aimed is asserted against the number
# the geometry actually requires — not against the comment claiming it.


class _NoShells:
    """A body whose shell count cannot be read.

    `GENUS_FN` guards this same access and falls back to 1, because a member
    documented on one Fusion build is missing on another. The template's own
    read has to degrade too, and this is what proves it does.
    """

    @property
    def count(self):
        raise RuntimeError("3 : property not supported on this build")


def _run_perf(args_over=None, *, r_actual_mm=42.5, z_range=(0.0, 95.0),
              volumes=(120000.0, 110000.0), genus=(0, 16), shells=(1, 1),
              bodies=(1, 1), pattern_yield=None, shells_readable=True):
    """Execute the rendered template against a stub Fusion.

    Returns (path lines, section circles, printed lines, per-cut tool counts,
    error) — the drilling direction is read off the LINES, which is the one
    thing that separates a hole along the surface normal from a radial one.
    """
    args = {**SAMPLE["perforate_surface"], **(args_over or {})}
    lines, circles, printed, combined = [], [], [], []
    made = {"n": 0}

    class Box:
        minPoint = _Stub()
        maxPoint = _Stub()

    box = Box()
    box.minPoint.x = box.minPoint.y = -r_actual_mm / 10.0
    box.maxPoint.x = box.maxPoint.y = r_actual_mm / 10.0
    box.minPoint.z, box.maxPoint.z = z_range[0] / 10.0, z_range[1] / 10.0

    class Faces:
        """Iterable AND countable — `_genus_of` needs both off one object."""

        def __init__(self, loops, how_many):
            face = _Stub()
            face.loops.count = loops
            self._items = [face]
            self.count = how_many

        def __iter__(self):
            return iter(self._items)

    def _brep(g, s):
        # Euler-Poincare read BACKWARDS, so `_genus_of` in the template
        # computes the genus rather than being handed it: it solves
        # 2G = 2S - (V - E + 2F - L), so L = 2G - 2S + V - E + 2F.
        v, e, f = 8, 12, 6
        b = _Stub()
        b.vertices.count, b.edges.count = v, e
        b.shells.count = s
        b.faces = Faces(2 * g - 2 * s + v - e + 2 * f, f)
        return b

    vols = iter(list(volumes) + [volumes[-1]] * 8)

    class Body:
        def __init__(self, which=0, name=None):
            self.name = name if name is not None else args["body_name"]
            self.boundingBox = box
            src = _brep(genus[which], shells[which])
            self.vertices, self.edges = src.vertices, src.edges
            self.faces = src.faces
            self.shells = src.shells if shells_readable else _NoShells()

        @property
        def physicalProperties(self):
            p = _Stub()
            p.volume = next(vols) / 1000.0
            return p

    counts = iter(list(bodies) + [bodies[-1]] * 8)
    looked = {"n": 0}
    loose = []

    class Bodies:
        def __iter__(self):
            return iter([Body(0)] + list(loose))

        @property
        def count(self):
            return next(counts)

        def itemByName(self, name):
            # The FIRST lookup is the body as it was; every later one is the
            # body after a cut, which is what the guards read.
            looked["n"] += 1
            return Body(1 if looked["n"] > 1 else 0, name)

    class Lines:
        def addByTwoPoints(self, a, b):
            lines.append((a, b))
            point = _Stub()
            point.worldGeometry = a
            drawn = _Stub()
            drawn.startSketchPoint = point
            return drawn

    class Circles:
        def addByCenterRadius(self, centre, radius):
            circles.append((centre, radius))

    class Sketch:
        def __init__(self):
            self.sketchCurves = _Stub()
            self.sketchCurves.sketchLines = Lines()
            self.sketchCurves.sketchCircles = Circles()
            self.profiles = _Stub()

        def modelToSketchSpace(self, point):
            return point

    class Sketches:
        def add(self, _plane):
            return Sketch()

    class Sweeps:
        def createInput(self, _prof, _path, _op):
            return _Stub()

        def add(self, _inp):
            made["n"] += 1
            body = Body(0, f"Cutter{made['n']}")
            loose.append(body)
            feature = _Stub()
            feature.bodies.item = lambda _i: body
            return feature

    class Patterns:
        def createInput(self, _ents, _axis):
            return _Stub()

        def add(self, _inp):
            copies = (pattern_yield if pattern_yield is not None
                      else int(args["count"]))
            for _ in range(copies - 1):
                made["n"] += 1
                loose.append(Body(0, f"Copy{made['n']}"))
            return _Stub()

    class Combines:
        def createInput(self, _target, tools):
            inp = _Stub()
            inp._tools = tools
            return inp

        def add(self, inp):
            combined.append(len(inp._tools._items))
            loose.clear()
            return _Stub()

    class Collection:
        def __init__(self):
            self._items = []

        def add(self, item):
            self._items.append(item)

    adsk = _Stub()
    adsk.core.ObjectCollection.create = Collection
    adsk.core.ValueInput.createByReal = lambda v: ("real", v)

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches = Sketches()
    root.features.createPath = lambda curve, *a: ("path", curve)
    root.features.sweepFeatures = Sweeps()
    root.features.circularPatternFeatures = Patterns()
    root.features.combineFeatures = Combines()

    env = {
        "root": root, "adsk": adsk,
        "p3d": lambda x, y: (x, y),
        "mm": lambda v: v / 10.0,
        "val_mm": lambda v: v,
        "val_deg": lambda v: v,
        "profile_of": lambda sk, *a: sk,
        "print": lambda *a: printed.append(" ".join(str(x) for x in a)),
    }
    code = fusion_actions.render(fusion_actions.get("perforate_surface"), args)
    try:
        exec(compile(code, "<perforate>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return lines, circles, printed, combined, exc
    return lines, circles, printed, combined, None


# — THE DRILLING DIRECTION, which is the whole of this action's arithmetic.
#   The sample band runs Ø80 at z=20 to Ø60 at z=60, so the silhouette is
#   (dr, dz) = (-10, 40) and the OUTWARD normal is (40, 10)/sqrt(1700) —
#   tilted UP, because a surface that narrows going up leans its normal
#   upward. A radial hole would leave z alone, which is what the second
#   assertion below separates.
_SLANT = _math.hypot(-10.0, 40.0)
_NR, _NZ = 40.0 / _SLANT, 10.0 / _SLANT
_lines, _circles, _printed, _cuts, _err = _run_perf()
check("the tapered through-field builds without raising", _err is None,
      f"{_err}")
check("...one path line per ring, not per hole — the rest are patterned",
      len(_lines) == 2, f"{len(_lines)}")
check("...and one cut per ring, each consuming every cutter in it",
      _cuts == [8, 8], f"{_cuts}")

# The rings sit at the interior thirds of the band, so neither lands on an
# edge where the stated surface runs out.
_ring_r = [40.0 - 10.0 / 3.0, 40.0 - 20.0 / 3.0]
_ring_z = [20.0 + 40.0 / 3.0, 20.0 + 80.0 / 3.0]
_want_start = [(r + _NR, -(z + _NZ)) for r, z in zip(_ring_r, _ring_z)]
_want_end = [(r - 5.0 * _NR, -(z - 5.0 * _NZ))
             for r, z in zip(_ring_r, _ring_z)]
check("...each hole is AIMED ALONG THE SURFACE NORMAL, not radially",
      len(_lines) == 2
      and all(abs(_lines[i][0][0] - _want_start[i][0]) < 1e-9
              and abs(_lines[i][1][0] - _want_end[i][0]) < 1e-9
              for i in range(2)), f"{_lines}")
check("...which MOVES IN Z along the hole — a radial drill would not",
      len(_lines) == 2
      and all(abs(_lines[i][0][1] - _want_start[i][1]) < 1e-9
              and abs(_lines[i][1][1] - _want_end[i][1]) < 1e-9
              for i in range(2))
      and all(abs(_lines[i][0][1] - _lines[i][1][1]) > 1.0 for i in range(2)),
      f"{_lines}")
# ON xZ, SKETCH-Y RUNS DOWNWARD, so a hole in a band at z=33..47 is sketched
# at NEGATIVE y. Positive values build the cutters under the body — the defect
# `revolve_profile` and `sweep_handle` each shipped with.
check("...and the xZ sketch runs Y downward, as the convention requires",
      len(_lines) == 2
      and all(pt[1] < 0 for line in _lines for pt in line), f"{_lines}")
check("...the section circle takes the hole's RADIUS through mm() once",
      len(_circles) == 2 and all(abs(c[1] - 0.2) < 1e-12 for c in _circles),
      f"{_circles}")
check("...and it is centred on the path's own start point",
      len(_circles) == 2
      and all(_circles[i][0] == _lines[i][0] for i in range(2)),
      f"{_circles[:1]}")

# — THE GENUS IS THE PER-HOLE CHECK. A field where one hole stopped inside the
#   wall still removes material, still leaves one body and still prints a
#   healthy volume drop. Nothing else in this system can see it.
_, _, _, _, _err = _run_perf(genus=(0, 15))
check("a through field one hole short is REFUSED",
      _err is not None and "moved by 15" in str(_err), f"{_err}")
check("  ...and the message names the depth as the lever",
      _err is not None and "depth_mm" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf(genus=(0, 17))
check("  ...and so is a field that opened MORE passages than it drilled",
      _err is not None and "running into each other" in str(_err), f"{_err}")
# The one hole that first opens a sealed cavity merges two shells rather than
# adding a handle, so the shell drop is subtracted. Without that, every vented
# sealed box would be reported one hole short.
_, _, _, _, _err = _run_perf(genus=(0, 15), shells=(2, 1))
check("  ...but a sealed cavity's first hole is a shell merge, not a miss",
      _err is None, f"{_err}")

# — A BODY WHOSE SHELL COUNT CANNOT BE READ still gets a check, just a weaker
#   one. `GENUS_FN` guards the same access and falls back to 1 rather than
#   raising, and a bare read here would kill the action at the point where
#   every other check in it degrades to silence. What cannot be stated without
#   it is the EXACT delta, since a field opening a sealed cavity spends its
#   first hole merging shells rather than adding a handle — so demanding
#   `delta == holes` there would fail every vented sealed box.
_, _, _, _, _err = _run_perf(genus=(0, 16), shells_readable=False)
check("a body whose shell count cannot be read does not kill the action",
      _err is None, f"{_err}")
_, _, _, _, _err = _run_perf(genus=(0, 15), shells_readable=False)
check("  ...and the exact count is not demanded, since it cannot be stated",
      _err is None, f"{_err}")
_, _, _, _, _err = _run_perf(genus=(0, 0), shells_readable=False)
check("  ...but a field that opened NO passage at all is still REFUSED",
      _err is not None and "did not move" in str(_err), f"{_err}")
check("  ...naming the depth, which is the only lever that fixes it",
      _err is not None and "depth_mm" in str(_err), f"{_err}")

# — THE PATTERN'S EXACT COUNT, checked BEFORE the cut. This installation's
#   RECTANGULAR pattern returns 6 elements for a 2x1 request, so a ring of six
#   drilled where eight were planned is a real outcome here.
_, _, _, _cuts, _err = _run_perf(pattern_yield=6)
check("a pattern that returned the wrong number of cutters is REFUSED",
      _err is not None and "left 6" in str(_err), f"{_err}")
check("  ...before anything is cut, while the part is still untouched",
      _cuts == [], f"{_cuts}")
check("  ...and it says NOT to compensate by asking for another number",
      _err is not None and "Do NOT compensate" in str(_err), f"{_err}")

# — a blind dimple must change no topology, and is checked on VOLUME instead,
#   since the genus cannot see a blind hole that grazed the surface.
_, _, _, _, _err = _run_perf({"through": "no"}, genus=(0, 0),
                             volumes=(120000.0, 118000.0))
check("a blind field that changed no topology is accepted",
      _err is None, f"{_err}")
_, _, _, _, _err = _run_perf({"through": "no"}, genus=(0, 16))
check("  ...and one that came out of the far side is REFUSED",
      _err is not None and "came out of the far side" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf({"through": "no"}, genus=(0, 0),
                             volumes=(120000.0, 119900.0))
check("  ...as is one that removed a fraction of what it describes",
      _err is not None and "cutting air" in str(_err), f"{_err}")

# — the two spacing refusals, at the exact radius and slant the sample gives.
#   Both are exact arithmetic rather than thresholds: n circles on a circle of
#   radius r sit 2*r*sin(pi/n) apart, and that is `flute_band`'s own formula.
_, _circles, _, _, _err = _run_perf({"count": 48})
check("holes that would run into each other around the ring are REFUSED",
      _err is not None and "run into each other" in str(_err), f"{_err}")
check("  ...before a single cutter is built",
      _circles == [], f"{len(_circles)} drawn")
_, _, _, _, _err = _run_perf({"count": 47}, genus=(0, 94))
check("  ...and the count one below the arithmetic bound still builds",
      _err is None, f"{_err}")
_, _circles, _, _, _err = _run_perf({"rings": 10}, genus=(0, 80))
check("rings closer together than one hole is wide are REFUSED",
      _err is not None and "run into each other" in str(_err), f"{_err}")
check("  ...also before anything is built", _circles == [], f"{_circles}")
_, _, _, _, _err = _run_perf({"rings": 9}, genus=(0, 72))
check("  ...and the ring count one below the bound still builds",
      _err is None, f"{_err}")

# — the refusals that keep a field on the material at all.
_, _, _, _, _err = _run_perf({"from_z_mm": 200, "to_z_mm": 240})
check("a band off the end of the body is REFUSED",
      _err is not None and "lies outside" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf({"surface_dia_bottom_mm": 200})
check("a stated diameter wider than the body ever is, is REFUSED",
      _err is not None and "never wider than" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf({"depth_mm": 60})
check("a depth that reaches the axis is REFUSED",
      _err is not None and "reaches the axis" in str(_err), f"{_err}")
check("  ...naming depth as measured from the SURFACE inward",
      _err is not None and "from the surface INWARD" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf({"to_z_mm": 10})
check("a band with no height is REFUSED",
      _err is not None and "no height at all" in str(_err), f"{_err}")

# — the two ceilings. Each hole is its own solid and its own solve, so a plan
#   asking for hundreds spends the build's remaining clock inside one script.
_, _, _, _, _err = _run_perf({"count": 0})
check("a ring of no holes is REFUSED", _err is not None, f"{_err}")
_, _, _, _, _err = _run_perf({"rings": 13})
check("more than twelve rings is REFUSED",
      _err is not None and "rings is 1 to 12" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf({"count": 64, "rings": 3, "hole_dia_mm": 0.5})
check("more than 128 holes in one call is REFUSED",
      _err is not None and "128 is the ceiling" in str(_err), f"{_err}")

# — a single hole needs no pattern at all, which is the case `hole` and
#   `face_pocket` could not reach on a round side either.
_lines, _, _, _cuts, _err = _run_perf({"count": 1, "rings": 1}, genus=(0, 1))
check("one hole on a curved face builds with no pattern",
      _err is None and _cuts == [1], f"{_err} {_cuts}")
check("  ...and a single ring lands at the middle of the stated band",
      len(_lines) == 1
      and abs(-_lines[0][0][1] - (40.0 + _NZ)) < 1e-9, f"{_lines}")

# — a STRAIGHT side is the other half of the class, and the normal there is
#   radial: z must not move along the hole. This is the case a template that
#   hardcoded a tilt would get wrong.
_lines, _, _, _, _err = _run_perf(
    {"surface_dia_bottom_mm": 80, "surface_dia_top_mm": 80, "rings": 1},
    genus=(0, 8))
check("a straight side drills radially — z does not move along the hole",
      _err is None and len(_lines) == 1
      and abs(_lines[0][0][1] - _lines[0][1][1]) < 1e-12, f"{_err} {_lines}")

# — the two guards that read the design AFTER the cut.
_, _, _, _, _err = _run_perf(volumes=(120000.0, 120000.0))
check("a field that removed nothing at all is REFUSED",
      _err is not None and "removed no material" in str(_err), f"{_err}")
_, _, _, _, _err = _run_perf(bodies=(1, 2))
check("a cutter still loose in the design afterwards is REFUSED",
      _err is not None and "still loose" in str(_err), f"{_err}")


# ═══════════════════════════════════════════════════════════════════════════
section("radial_ribs — the fin that fades to nothing at one end")
# ═══════════════════════════════════════════════════════════════════════════
# `flute_band` runs N flutes of CONSTANT section across a band, so ribs that
# narrow toward one end — heat-sink fins, a gusset on a tapered boss, spikes
# converging on an apex — were not expressible: a constant-section flute run
# to an apex has to overlap its neighbours before it gets there.
#
# A rib here is a fin standing in the MERIDIAN plane whose height is stated at
# each end, and 0 at one end is what "radiating from the apex" actually is.
# The outline is captured and asserted against the geometry, not read.


def _run_ribs(args_over=None, *, r_actual_mm=25.0, z_range=(0.0, 40.0),
              volumes=(50000.0, 56000.0), genus=(0, 0), bodies=(1, 1),
              pattern_yield=None, rib_thickness=None):
    """Execute the rendered template against a stub Fusion.

    Returns (outlines, plane offsets, printed, tools combined, error). The
    OUTLINE is what separates a rib stood along the surface normal from one
    stood radially, and a converging rib from a parallel-sided one.
    """
    args = {**SAMPLE["radial_ribs"], **(args_over or {})}
    outlines, offsets, printed, combined = [], [], [], []
    made = {"n": 0}

    class Box:
        def __init__(self, x=0.0, y=0.0, z=0.0):
            self.minPoint, self.maxPoint = _Stub(), _Stub()
            self.minPoint.x = self.minPoint.y = -x
            self.maxPoint.x = self.maxPoint.y = x
            self.minPoint.z, self.maxPoint.z = 0.0, z

    box = Box(r_actual_mm / 10.0, 0.0, z_range[1] / 10.0)
    box.minPoint.z = z_range[0] / 10.0

    class Faces:
        def __init__(self, loops, how_many):
            face = _Stub()
            face.loops.count = loops
            self._items = [face]
            self.count = how_many

        def __iter__(self):
            return iter(self._items)

    def _brep(g):
        # Euler-Poincare read BACKWARDS, so `_genus_of` computes the genus
        # rather than being handed it: L = 2G - 2S + V - E + 2F.
        v, e, f, s = 8, 12, 6, 1
        b = _Stub()
        b.vertices.count, b.edges.count = v, e
        b.shells.count = s
        b.faces = Faces(2 * g - 2 * s + v - e + 2 * f, f)
        return b

    vols = iter(list(volumes) + [volumes[-1]] * 8)

    class Body:
        def __init__(self, which=0, name=None):
            self.name = name if name is not None else args["body_name"]
            self.boundingBox = box
            src = _brep(genus[which])
            self.vertices, self.edges = src.vertices, src.edges
            self.faces, self.shells = src.faces, src.shells

        @property
        def physicalProperties(self):
            p = _Stub()
            p.volume = next(vols) / 1000.0
            return p

    counts = iter(list(bodies) + [bodies[-1]] * 8)
    looked = {"n": 0}
    loose = []

    class Bodies:
        def __iter__(self):
            return iter([Body(0)] + list(loose))

        @property
        def count(self):
            return next(counts)

        def itemByName(self, name):
            looked["n"] += 1
            return Body(1 if looked["n"] > 1 else 0, name)

    class Sketch:
        def __init__(self, offset):
            self.offset = offset
            self.profiles = _Stub()

        def modelToSketchSpace(self, point):
            # The identity, in cm: the template hands world millimetres in
            # through p3d and multiplies by 10 on the way out, so a sketch
            # that simply passes the point through returns the outline in the
            # meridian's own (x, z) — which is what the assertions read.
            q = _Stub()
            q.x, q.y = point[0] / 10.0, point[2] / 10.0
            return q

    class Planes:
        def createInput(self):
            inp = _Stub()
            inp.setByOffset = lambda _plane, value: offsets.append(value)
            return inp

        def add(self, _inp):
            return ("plane", offsets[-1])

    class Sketches:
        def add(self, plane):
            return Sketch(plane[1] if isinstance(plane, tuple) else None)

    class Lofts:
        def createInput(self, _op):
            inp = _Stub()
            inp.loftSections = _Stub()
            inp.loftSections.add = lambda p: None
            return inp

        def add(self, _inp):
            made["n"] += 1
            rib = Body(0, f"Rib{made['n']}")
            thick = (rib_thickness if rib_thickness is not None
                     else float(args["thickness_mm"]))
            rib.boundingBox = _Stub()
            rib.boundingBox.minPoint.y = -thick / 20.0
            rib.boundingBox.maxPoint.y = thick / 20.0
            loose.append(rib)
            feature = _Stub()
            feature.bodies.item = lambda _i: rib
            return feature

    class Patterns:
        def createInput(self, _ents, _axis):
            return _Stub()

        def add(self, _inp):
            copies = (pattern_yield if pattern_yield is not None
                      else int(args["count"]))
            for _ in range(copies - 1):
                made["n"] += 1
                loose.append(Body(0, f"Copy{made['n']}"))
            return _Stub()

    class Combines:
        def createInput(self, _target, tools):
            inp = _Stub()
            inp._tools = tools
            return inp

        def add(self, inp):
            combined.append(len(inp._tools._items))
            loose.clear()
            return _Stub()

    class Collection:
        def __init__(self):
            self._items = []

        def add(self, item):
            self._items.append(item)

    adsk = _Stub()
    adsk.core.ObjectCollection.create = Collection
    adsk.core.ValueInput.createByReal = lambda v: ("real", v)

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches = Sketches()
    root.constructionPlanes = Planes()
    root.features.loftFeatures = Lofts()
    root.features.circularPatternFeatures = Patterns()
    root.features.combineFeatures = Combines()

    env = {
        "root": root, "adsk": adsk,
        "p3d": lambda x, y, z=None: (x, y, z),
        "mm": lambda v: v / 10.0,
        "val_mm": lambda v: v,
        "val_deg": lambda v: v,
        "poly": lambda sk, pts: outlines.append(list(pts)),
        "profile_of": lambda sk, *a: sk,
        "print": lambda *a: printed.append(" ".join(str(x) for x in a)),
    }
    code = fusion_actions.render(fusion_actions.get("radial_ribs"), args)
    try:
        exec(compile(code, "<ribs>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return outlines, offsets, printed, combined, exc
    return outlines, offsets, printed, combined, None


# — THE OUTLINE. The sample boss runs Ø50 at z=0 to Ø30 at z=40, so the
#   silhouette is (dr, dz) = (-10, 40) and the OUTWARD normal is
#   (40, 10)/sqrt(1700) — tilted UP, because a surface narrowing as it rises
#   leans its normal upward. A rib stood RADIALLY would leave z alone.
_S = _math.hypot(-10.0, 40.0)
_NR, _NZ = 40.0 / _S, 10.0 / _S
_outlines, _offsets, _printed, _cuts, _err = _run_ribs()
check("the converging rib ring builds without raising", _err is None, f"{_err}")
check("...one outline per SIDE of the rib, lofted between them",
      len(_outlines) == 2, f"{len(_outlines)}")
check("...and the two sides sit half a thickness either side of xZ",
      sorted(_offsets) == [-1.5, 1.5], f"{_offsets}")
check("...one combine, consuming every rib in the ring", _cuts == [6], f"{_cuts}")

# feet buried 1 mm INTO the material, tips standing the stated height proud.
_want = [(25.0 - _NR, 0.0 - _NZ), (15.0 - _NR, 40.0 - _NZ),
         (15.0 + 0.0 * _NR, 40.0 + 0.0 * _NZ), (25.0 + 8.0 * _NR, 0.0 + 8.0 * _NZ)]
check("...the rib stands ALONG THE SURFACE NORMAL, not radially",
      len(_outlines) == 2
      and all(abs(_outlines[0][i][0] - _want[i][0]) < 1e-9 for i in range(4)),
      f"{_outlines[:1]}")
check("...which moves the outline in Z — a radial fin would not",
      len(_outlines) == 2
      and all(abs(_outlines[0][i][1] - _want[i][1]) < 1e-9 for i in range(4)),
      f"{_outlines[:1]}")
check("...both sides carry the SAME outline, so the loft is a prism",
      len(_outlines) == 2
      and all(abs(_outlines[0][i][j] - _outlines[1][i][j]) < 1e-12
              for i in range(4) for j in range(2)), f"{_outlines}")
# THE CONVERGING END. height_top_mm is 0, so the tip lands exactly ON the
# stated surface at z=40 — the rib fades into the body there rather than
# stopping in a step. That is the whole capability `flute_band` lacks.
check("...a 0 mm end puts the tip exactly on the surface — it FADES OUT",
      len(_outlines) == 2 and abs(_outlines[0][2][0] - 15.0) < 1e-9
      and abs(_outlines[0][2][1] - 40.0) < 1e-9, f"{_outlines[0][2]}")
check("...while the other end stands its full height proud",
      len(_outlines) == 2
      and abs(_math.hypot(_outlines[0][3][0] - 25.0,
                          _outlines[0][3][1] - 0.0) - 8.0) < 1e-9,
      f"{_outlines[0][3]}")
# THE FEET ARE BURIED, which is `ATTACHMENT`'s rule: two solids that do not
# share a volume are two solids, and a join between them leaves both and
# reports success. A foot placed exactly ON the surface is that case.
check("...and the feet are buried INSIDE the surface so the join can fuse",
      len(_outlines) == 2
      and abs(_math.hypot(_outlines[0][0][0] - 25.0,
                          _outlines[0][0][1] - 0.0) - 1.0) < 1e-9,
      f"{_outlines[0][0]}")

# — A CUT RUNS THE OTHER WAY, and it is the same four points with the normal
#   reversed: the feet stand clear of the surface so the cutter certainly
#   breaks it, and the tips reach the stated depth inside.
_outlines, _, _, _, _err = _run_ribs({"operation": "cut"},
                                     volumes=(50000.0, 46000.0))
check("a cut ring of grooves builds", _err is None, f"{_err}")
check("...with the feet standing OUTSIDE the surface, not buried in it",
      len(_outlines) == 2
      and abs(_math.hypot(_outlines[0][0][0] - 25.0,
                          _outlines[0][0][1] - 0.0) - 1.0) < 1e-9
      and _outlines[0][0][0] > 25.0, f"{_outlines[0][0]}")
check("...and the deep end reaching INTO the material",
      len(_outlines) == 2 and _outlines[0][3][0] < 25.0, f"{_outlines[0][3]}")

# — THE THICKNESS IS READ BACK OFF THE RIB. A plane offset the wrong way, or a
#   loft that matched the two outlines across a twist, both build cleanly.
_, _, _, _, _err = _run_ribs(rib_thickness=1.5)
check("a rib that came out half as thick as asked is REFUSED",
      _err is not None and "1.50 mm thick" in str(_err), f"{_err}")
check("  ...and the message points at the loft, not at the arithmetic",
      _err is not None and "not the arithmetic" in str(_err), f"{_err}")

# — the pattern's exact count, checked BEFORE the combine.
_, _, _, _cuts, _err = _run_ribs(pattern_yield=18)
check("a pattern that returned the wrong number of ribs is REFUSED",
      _err is not None and "left 18" in str(_err), f"{_err}")
check("  ...before anything is combined", _cuts == [], f"{_cuts}")

# — the guards that read the design afterwards.
_, _, _, _, _err = _run_ribs(bodies=(1, 4))
check("ribs still loose after the join are REFUSED",
      _err is not None and "SHARE A VOLUME" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"operation": "cut"}, bodies=(1, 4),
                             volumes=(50000.0, 46000.0))
check("  ...and the same count on a CUT reads as severing the part instead",
      _err is not None and "cut" in str(_err) and "into pieces" in str(_err),
      f"{_err}")
_, _, _, _, _err = _run_ribs(volumes=(50000.0, 50000.0))
check("a raise that added no material is REFUSED",
      _err is not None and "added no material" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"operation": "cut"}, volumes=(50000.0, 50000.0))
check("a cut that removed no material is REFUSED",
      _err is not None and "removed no material" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"operation": "cut"}, volumes=(50000.0, 46000.0),
                             genus=(0, 6))
check("a groove cut clean through a hollow wall is REFUSED",
      _err is not None and "opens a passage" in str(_err), f"{_err}")

# — the refusals, every one of them before a single sketch is drawn.
_outlines, _, _, _, _err = _run_ribs({"count": 40})
check("ribs that would run into each other are REFUSED",
      _err is not None and "run into each other" in str(_err), f"{_err}")
check("  ...before anything is built", _outlines == [], f"{_outlines}")
check("  ...and it names the narrow end as where they meet",
      _err is not None and "converging rib is" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"height_bottom_mm": 0, "height_top_mm": 0})
check("a rib standing 0 mm at BOTH ends is REFUSED",
      _err is not None and "there is no rib" in str(_err), f"{_err}")
check("  ...while saying that zero at ONE end is the point",
      _err is not None and "Zero at ONE end" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"height_top_mm": -4})
check("a negative height is REFUSED",
      _err is not None and "neither can be negative" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"operation": "cut", "height_bottom_mm": 40})
check("a groove deep enough to reach the axis is REFUSED",
      _err is not None and "reaches the axis" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"from_z_mm": 200, "to_z_mm": 240})
check("ribs off the end of the body are REFUSED",
      _err is not None and "lie outside" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"surface_dia_bottom_mm": 400})
check("a stated diameter wider than the body ever is, is REFUSED",
      _err is not None and "never wider than" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"to_z_mm": -5})
check("ribs with no length are REFUSED",
      _err is not None and "no length at all" in str(_err), f"{_err}")
_, _, _, _, _err = _run_ribs({"count": 0})
check("a ring of no ribs is REFUSED",
      _err is not None and "1 to 64" in str(_err), f"{_err}")

# — a single fin needs no pattern, which is what a lone gusset is.
_outlines, _, _, _cuts, _err = _run_ribs({"count": 1})
check("one rib builds as a single fin, with no pattern",
      _err is None and _cuts == [1], f"{_err} {_cuts}")

# — a STRAIGHT side stands the rib radially, and z must not move.
_outlines, _, _, _, _err = _run_ribs(
    {"surface_dia_bottom_mm": 50, "surface_dia_top_mm": 50})
check("on a straight side the rib stands radially — z does not move",
      _err is None and len(_outlines) == 2
      and abs(_outlines[0][0][1] - 0.0) < 1e-12
      and abs(_outlines[0][3][1] - 0.0) < 1e-12, f"{_err} {_outlines[:1]}")


# ═══════════════════════════════════════════════════════════════════════════
section("angled_cut — the slanted face nothing could reach")
# ═══════════════════════════════════════════════════════════════════════════
# CLAUDE.md's own audit of SIGNATURE_MOVES found this inexpressible: asked for
# "a top face angled 10 deg", "no action cuts on a slant, and the only
# construction plane either cheatsheet teaches is `setByOffset`". A chamfer
# breaks an edge; this removes a whole corner of the part.
#
# The wedge outline is captured and asserted against the plane the caller
# asked for, and the guard that reads the built face's own normal is driven
# both ways.


def _run_angled(args_over=None, *, box=(-30.0, 30.0, -20.0, 20.0, 0.0, 80.0),
                volumes=(96000.0, 70000.0), bodies=(1, 1), face_off_deg=0.0,
                planar=True, wedge_bodies=1, reversed_face=False):
    """Execute the rendered template against a stub Fusion.

    Returns (outlines, plane offsets, printed, error). The OUTLINE is what
    says whether the cut plane really landed at the stated angle, and
    `face_off_deg` tilts the built face to drive the read-back guard.
    """
    args = {**SAMPLE["angled_cut"], **(args_over or {})}
    outlines, offsets, printed = [], [], []
    made = {"n": 0}
    x_lo, x_hi, y_lo, y_hi, z_lo, z_hi = box

    class Plane:
        """Stands in for adsk.core.Plane, which the template isinstance()s."""

        def __init__(self, normal):
            self.normal = normal

    ang = math.radians(float(args["angle_deg"]) + face_off_deg)
    if args.get("tilt_about", "y") == "y":
        n = (-math.sin(ang), 0.0, math.cos(ang))
    else:
        n = (0.0, -math.sin(ang), math.cos(ang))
    if args.get("keep", "below") == "above":
        n = (-n[0], -n[1], -n[2])

    class Face:
        def __init__(self):
            # reversed_face: the plane's normal the other way round, with
            # isParamReversed set — the face still LOOKS along n.
            g = tuple(-c for c in n) if reversed_face else n
            self.isParamReversed = reversed_face
            self.geometry = (Plane(types.SimpleNamespace(x=g[0], y=g[1], z=g[2]))
                             if planar else _Stub())

    class Body:
        def __init__(self, which=0, name=None):
            self.name = name if name is not None else args["body_name"]
            bbox = _Stub()
            bbox.minPoint.x, bbox.maxPoint.x = x_lo / 10.0, x_hi / 10.0
            bbox.minPoint.y, bbox.maxPoint.y = y_lo / 10.0, y_hi / 10.0
            bbox.minPoint.z, bbox.maxPoint.z = z_lo / 10.0, z_hi / 10.0
            self.boundingBox = bbox
            self.faces = [Face()]
            self._which = which

        @property
        def physicalProperties(self):
            p = _Stub()
            p.volume = (volumes[0] if self._which == 0 else volumes[1]) / 1000.0
            return p

    counts = iter(list(bodies) + [bodies[-1]] * 8)
    looked = {"n": 0}
    loose = []

    class Bodies:
        def __iter__(self):
            return iter([Body(0)] + list(loose))

        @property
        def count(self):
            return next(counts)

        def itemByName(self, name):
            looked["n"] += 1
            return Body(1 if looked["n"] > 1 else 0, name)

    class Sketch:
        def __init__(self):
            self.profiles = _Stub()

        def modelToSketchSpace(self, point):
            # The identity, in cm: the template hands world millimetres in
            # through p3d and multiplies by 10 on the way out, so the outline
            # comes back in the world (u, z) the assertions read. Which world
            # axis is `u` depends on tilt_about, so both are passed through.
            q = _Stub()
            q.x = (point[0] if args.get("tilt_about", "y") == "y"
                   else point[1]) / 10.0
            q.y = point[2] / 10.0
            return q

    class Planes:
        def createInput(self):
            inp = _Stub()
            # BOTH halves recorded. Capturing only the distance made the
            # choice of base plane invisible, and the mutation that always
            # sketched on xZ was MISSED — the vacuity CLAUDE.md keeps
            # recording, caught here by mutating rather than by reading.
            inp.setByOffset = lambda plane, value: offsets.append((plane, value))
            return inp

        def add(self, _inp):
            return _Stub()

    class Sketches:
        def add(self, _plane):
            return Sketch()

    class Lofts:
        def createInput(self, _op):
            inp = _Stub()
            inp.loftSections = _Stub()
            inp.loftSections.add = lambda p: None
            return inp

        def add(self, _inp):
            for _ in range(wedge_bodies):
                made["n"] += 1
                loose.append(Body(0, f"Wedge{made['n']}"))
            return _Stub()

    class Combines:
        def createInput(self, _target, _tools):
            return _Stub()

        def add(self, _inp):
            loose.clear()
            return _Stub()

    class Collection:
        def __init__(self):
            self._items = []

        def add(self, item):
            self._items.append(item)

    adsk = _Stub()
    adsk.core.ObjectCollection.create = Collection
    adsk.core.Plane = Plane

    root = _Stub()
    root.bRepBodies = Bodies()
    root.sketches = Sketches()
    root.constructionPlanes = Planes()
    root.features.loftFeatures = Lofts()
    root.features.combineFeatures = Combines()

    env = {
        "root": root, "adsk": adsk,
        "p3d": lambda x, y, z=None: (x, y, z),
        "mm": lambda v: v / 10.0,
        "val_mm": lambda v: v,
        "poly": lambda sk, pts: outlines.append(list(pts)),
        "profile_of": lambda sk, *a: sk,
        "print": lambda *a: printed.append(" ".join(str(x) for x in a)),
    }
    _run_angled.root = root
    code = fusion_actions.render(fusion_actions.get("angled_cut"), args)
    try:
        exec(compile(code, "<angled>", "exec"), env)
    except Exception as exc:                                     # noqa: BLE001
        return outlines, offsets, printed, exc
    return outlines, offsets, printed, None


# — THE CUT PLANE. The sample trims a body spanning x -30..30 at 12 deg
#   through z=70 on the axis, so with the 10 mm pad the outline's cut edge
#   runs from (-40, 70 - 40 tan12) to (40, 70 + 40 tan12).
_U = 40.0
_RISE = _U * _math.tan(_math.radians(12.0))
_outlines, _offsets, _printed, _err = _run_angled()
check("the angled trim builds without raising", _err is None, f"{_err}")
check("...one outline per side of the wedge, lofted between them",
      len(_outlines) == 2, f"{len(_outlines)}")
check("...the two sides straddle the origin, so the offset's SIGN is moot",
      sorted(v for _, v in _offsets) == [-30.0, 30.0], f"{_offsets}")
check("...measured off the xZ plane, which is the one the face tilts in",
      len(_offsets) == 2
      and all(pl is _run_angled.root.xZConstructionPlane for pl, _ in _offsets),
      "a template that always sketches on xZ builds the wrong wedge for a "
      "tilt about x, and nothing else here can see it")
check("...and the cut edge really is at the stated angle",
      len(_outlines) == 2
      and abs(_outlines[0][0][1] - (70.0 - _RISE)) < 1e-9
      and abs(_outlines[0][1][1] - (70.0 + _RISE)) < 1e-9,
      f"{_outlines[:1]}")
check("...passing through center_z_mm exactly on the axis",
      len(_outlines) == 2
      and abs((_outlines[0][0][1] + _outlines[0][1][1]) / 2.0 - 70.0) < 1e-9,
      f"{_outlines[:1]}")
# Keeping the side BELOW means the cutter is the half-space ABOVE, so its far
# edge has to clear the top of the body AND both ends of the cut line.
check("...and the wedge closes ABOVE the whole body when `below` survives",
      len(_outlines) == 2
      and _outlines[0][2][1] > max(80.0, 70.0 + _RISE)
      and abs(_outlines[0][2][1] - _outlines[0][3][1]) < 1e-12,
      f"{_outlines[:1]}")
check("...spanning the body in u, with room either side",
      len(_outlines) == 2 and abs(_outlines[0][0][0] + 40.0) < 1e-9
      and abs(_outlines[0][1][0] - 40.0) < 1e-9, f"{_outlines[:1]}")
check("...and both sides carry the SAME outline, so the loft is a prism",
      len(_outlines) == 2
      and all(abs(_outlines[0][i][j] - _outlines[1][i][j]) < 1e-12
              for i in range(4) for j in range(2)), f"{_outlines}")

# — keeping the side ABOVE puts the wedge underneath instead.
_outlines, _, _, _err = _run_angled({"keep": "above"})
check("keeping the side ABOVE closes the wedge below the body",
      _err is None and len(_outlines) == 2
      and _outlines[0][2][1] < min(0.0, 70.0 - _RISE), f"{_err}")

# — tilting about X measures u along the body's Y instead, and the wedge is
#   thick along X. The sample body is 60 wide and 40 deep, so the two swap.
_outlines, _offsets, _, _err = _run_angled({"tilt_about": "x"})
check("tilting about X runs the face along Y instead",
      _err is None and len(_outlines) == 2
      and abs(_outlines[0][1][0] - 30.0) < 1e-9, f"{_err} {_outlines[:1]}")
check("  ...and the wedge is then thick along X",
      sorted(v for _, v in _offsets) == [-40.0, 40.0], f"{_offsets}")
check("  ...sketched on yZ, the plane a face tilting about X actually lies in",
      len(_offsets) == 2
      and all(pl is _run_angled.root.yZConstructionPlane for pl, _ in _offsets),
      f"{_offsets}")

# — THE ANGLE IS READ BACK OFF THE BUILT FACE. A plane offset the wrong way, a
#   loft paired across a twist and a cutter that reached only part of the body
#   all leave a part that lost material and is still one body.
_, _, _printed, _err = _run_angled(face_off_deg=3.0)
check("a face that landed 3 deg off what was asked is REFUSED",
      _err is not None and "away from a face cut at" in str(_err), f"{_err}")
check("  ...and the message says the material came off the wrong plane",
      _err is not None and "not along the plane that was asked for" in str(_err),
      f"{_err}")
_, _, _, _err = _run_angled(face_off_deg=0.4)
check("  ...while a face inside half a degree is accepted",
      _err is None, f"{_err}")
_, _, _, _err = _run_angled(planar=False)
check("a part left with no flat face at all is REFUSED",
      _err is not None and "no flat face at all" in str(_err), f"{_err}")

# — the guards that read the design after the boolean.
_, _, _, _err = _run_angled(volumes=(96000.0, 96000.0))
check("a trim that removed nothing is REFUSED",
      _err is not None and "removed nothing" in str(_err), f"{_err}")
_, _, _, _err = _run_angled(bodies=(1, 2))
check("a plane that cut the part into pieces is REFUSED",
      _err is not None and "into separate pieces" in str(_err), f"{_err}")
_, _, _, _err = _run_angled(wedge_bodies=2)
check("a wedge that lofted into two solids is REFUSED",
      _err is not None and "not 1" in str(_err), f"{_err}")

# — the refusals, all of them before a single sketch is drawn.
_outlines, _, _, _err = _run_angled({"angle_deg": 0})
check("a 0 deg 'angled' cut is REFUSED, because the guard could not see it",
      _err is not None and "flat trim" in str(_err), f"{_err}")
check("  ...before anything is built", _outlines == [], f"{_outlines}")
check("  ...and it names the actions that DO cut square",
      _err is not None and "cut_pocket" in str(_err), f"{_err}")
_, _, _, _err = _run_angled({"angle_deg": 85})
check("a cut past 80 deg is REFUSED",
      _err is not None and "past vertical" in str(_err), f"{_err}")
_, _, _, _err = _run_angled({"center_z_mm": 200})
check("a plane that misses the body entirely is REFUSED",
      _err is not None and "misses the part" in str(_err), f"{_err}")
_, _, _, _err = _run_angled({"angle_deg": -12})
check("a NEGATIVE angle tilts the other way and is legal",
      _err is None, f"{_err}")


# ═══════════════════════════════════════════════════════════════════════════
section("the note promises exactly what the template builds — one bow, mid-height")
# ═══════════════════════════════════════════════════════════════════════════
# The note used to read "reach for this whenever the side is not a straight
# line: ... a shoulder that swells before the neck, a belly" — two bows and a
# low one, none of which this action can place. A vase planner read it, reached
# for this action, and got the one symmetric arc it can build: `20260906_014421`
# came out a lens on a stem and passed every measured check downstream.
#
# So the note now states the limitation, and the limitation is a FACT ABOUT THE
# TEMPLATE rather than a matter of taste: the arc's middle point is at h/2.
# Asserted against the rendered source, so the note and the code cannot drift
# the way `EXAMPLE_PLAN` and its checker are deliberately kept from drifting.
_note = fusion_actions.get("revolve_curved_profile").planner_note
check("the note says the widest point is at mid-height",
      "MID-HEIGHT" in _note.upper())
check("  ...and routes anything else to revolve_outline",
      "revolve_outline" in _note and "revolve_outline" in fusion_actions.ids())
check("  ...naming the two shapes it cannot place: a second bow, and a low one",
      "two bows" in _note and "belly that sits low" in _note)
check("  ...and saying it does not FAIL, it quietly builds the arc it can",
      "quietly builds" in _note,
      "a silent wrong success is the shape this project keeps paying for")

# The template's own arithmetic, which is what makes that claim true. The arc
# is three points and the middle one is at half the height; a template that
# stopped doing this would leave the note asserting something false.
_mid = [n for n in ast.walk(ast.parse(_safe_render("revolve_curved_profile")))
        if isinstance(n, ast.Call)
        and getattr(n.func, "attr", "") == "addByThreePoints"]
check("the arc really is built from THREE points", len(_mid) == 1, f"{len(_mid)}")
_src_mid = ast.unparse(_mid[0].args[1]) if _mid else ""
check("  ...and the middle one sits at half the height",
      "h / 2" in _src_mid.replace("/ 2.0", "/ 2"), _src_mid)


# ═══════════════════════════════════════════════════════════════════════════
section("loft is a straight frustum, and its note used to deny it")
# ═══════════════════════════════════════════════════════════════════════════
# It read "use when a revolve cannot describe it and a straight taper is not
# enough" — the one thing a two-circle loft cannot do. The template settles it
# without needing Fusion: it asserts its own volume against the conical frustum
# those three numbers describe and RAISES when the body is not that shape, so
# the side is ruled by the action's own contract.
_loft_note = fusion_actions.get("loft").planner_note
_loft_src = _safe_render("loft")
check("the loft template weighs itself against a FRUSTUM",
      "math.pi / 3.0" in _loft_src and "frustum" in _loft_src.lower())
check("  ...and raises when the body is not that shape",
      "raise" in _loft_src and "not the shape those numbers describe" in _loft_src)
check("the note says outright that the side is straight",
      "STRAIGHT-SIDED CONE FRUSTUM" in _loft_note)
check("  ...and no longer claims it is for when a straight taper is not enough",
      "taper is not enough" not in _loft_note
      or "used to say" in _loft_note)
check("  ...naming what it has that revolve_profile does not",
      "base_z_mm" in _loft_note
      and "base_z_mm" in {s.name for s in fusion_actions.get("loft").slots})
check("  ...and routing a non-straight side to the actions that can build one",
      "revolve_curved_profile" in _loft_note and "revolve_outline" in _loft_note)
check("  ...and warning that a piece which merely touches leaves two bodies",
      "two bodies" in _loft_note,
      "ATTACHMENT's rule, at the action that most often stacks a piece")


# ═══════════════════════════════════════════════════════════════════════════
section("the plan is a tick list, not a paragraph — plan_step")
# ═══════════════════════════════════════════════════════════════════════════
# The approved plan IS the decomposition of the job, and it was rendered back
# to the builder as one flat list every turn. A builder forty steps into a
# thirty-step plan had to work out where it was from its own history — whose
# older entries have had their scripts elided to keep the prompt small (see
# `format_history`) — and nothing anywhere could say a step had been skipped.
# That matters most at the END of a plan, because the last steps are the
# finishing pass and the one considered detail, and a part missing them
# measures perfectly correct.
# `user_parameters` is not a marker of any step in `_drive`'s plan, so it
# cannot tick a step by inference — only its label can. (These used to be
# hand-written scripts; the geometry builder is actions-only now.)
def _param_call(tag, **extra):
    return {"tool": "run_action", "action": "user_parameters",
            "args": {"names": tag, "values_mm": "1"}, **extra}


_S1 = _param_call("pa", plan_step=1)
_S2 = _param_call("pb", plan_step=2)
_UNLABELLED = _param_call("pc")

_o, _s, _pr = _drive([_S1, _S2, _DONE])
check("a labelled script ticks its step in the NEXT prompt",
      "[x] 1." in _pr[1], "asserted on the prompt that actually goes out")
check("  ...and leaves the ones nothing reached unticked",
      "[ ] 2." in _pr[1] and "[ ] 3." in _pr[1])
check("  ...and ticks the second one too once it lands",
      "[x] 1." in _pr[2] and "[x] 2." in _pr[2] and "[ ] 3." in _pr[2])
check("  ...and explains the marks, once there are any",
      "[x] built, [!] tried and still failing" in _pr[1])

# A step TRIED and still failing is a different thing from one nothing has
# reached, and the flat list could show neither.
_of, _sf, _pf = _drive([_S1, _DONE], fail_marker="'pa'")
check("a step whose every attempt failed shows as tried, not as unreached",
      "[!] 1." in _pf[1], _pf[1][:0])
check("  ...and is still counted as reached, so it is not double-reported",
      _of.unreached == [2, 3], f"{_of.unreached}")

# THE SILENCE IS HONEST. With no labels there is no evidence either way, and
# reading that as "it built none of them" would report every build in this
# project's history as having skipped its entire plan.
_ou, _su, _pu = _drive([_UNLABELLED, _DONE])
check("a build that labels nothing reports nothing unreached",
      _ou.unreached == [], f"{_ou.unreached}")
check("  ...and its plan renders with no ticks and no legend",
      "[x]" not in _pu[1] and "[x] built," not in _pu[1])
check("  ...and the plan's steps are still all there",
      "1. [fillet_edges] x" in _pu[1] and "3. [hole] z" in _pu[1])

# EVERY WAY A SCRIPT CAN BE SENT CARRIES THE LABEL. Driving only `run_script`
# missed the other two call sites entirely — both mutations passed the suite
# until these two cases existed, which is the "assert the call site" trap this
# file keeps recording, met three times over in one mechanism.
_oa, _sa, _pa = _drive([{"tool": "run_action", **_A1, "plan_step": 1}, _DONE])
check("a labelled run_action ticks its step too",
      "[x] 1." in _pa[1], "the run_action call site")
check("  ...and is counted", _oa.unreached == [2, 3], f"{_oa.unreached}")

_ob, _sb, _pb = _drive([{"tool": "run_actions", "actions": [_A1, _A2],
                         "plan_step": 2}, _DONE])
check("a labelled run_actions batch ticks the step its label names",
      "[x] 2." in _pb[1], "the batch call site")
# ONE LABEL IS ONE STEP. It used to be stamped on every action of the call,
# so a batch labelled 5 that built steps 5 to 8 ticked 5 four times and the
# rest never: 20261002_145745's builder then read steps 6-14 as unreached,
# built its lid three times over, and bounced a finished build to the planner.
check("  ...and the batch's OTHER action ticks the step whose marker it is",
      "[x] 1." in _pb[1] and _ob.unreached == [3] and _ob.unlabelled == [],
      f"{_ob.unreached} {_ob.unlabelled}")

_oe, _se, _pe = _drive([{"tool": "run_actions", "actions": [
    {**_A3, "plan_step": 3}, {**_A1, "plan_step": 1}]}, _DONE])
check("each action of a batch may carry its own plan_step",
      "[x] 1." in _pe[1] and "[ ] 2." in _pe[1] and "[x] 3." in _pe[1])

_oi, _si, _pi = _drive([{"tool": "run_actions", "actions": [_A1, _A2, _A3]}, _DONE])
check("an unlabelled batch of the plan's own marked actions ticks them all",
      all(f"[x] {n}." in _pi[1] for n in (1, 2, 3)) and _oi.unreached == [],
      _pi[1][_pi[1].find("Steps:"):][:300])
_oj, _sj, _pj = _drive([{"tool": "run_action", **_A2}, _DONE])
check("  ...and so does a single unlabelled run_action", "[x] 2." in _pj[1])
_ok, _sk, _pk = _drive([{"tool": "run_action", **_A1}, {"tool": "run_action", **_A1},
                        _DONE])
check("  a second action of the same kind does not tick a step it is not",
      "[x] 1." in _pk[2] and "[ ] 2." in _pk[2] and "[ ] 3." in _pk[2])


def _named_plan_ticks(body):
    """Whether an unlabelled extrude_rectangle making *body* ticks the lid step."""
    ctx = pipeline.PipelineContext(brief="x")
    ctx.plan = {"steps": ["1. [extrude_rectangle] Create the lid -> solid 'Lid'."]}
    return pipeline._infer_plan_step(ctx, "extrude_rectangle",
                                     {"body_name": body}, set())


check("an inferred tick needs the step's own body: a scratch cutter is not the lid",
      _named_plan_ticks("Lid") == 1 and _named_plan_ticks("SlotTool") is None)

_ox, _sx, _px = _drive([{**_S1, "plan_step": 25}, _DONE])
check("a plan_step past the end of the plan ticks nothing",
      "[x]" not in _px[1] and _ox.labelled_scripts == 0)
check("  ...and the builder is told what the number means",
      "`plan_step` 25 is not a step of this plan, which has 3" in _px[1])

_ow, _sw, _pw = _drive([{"tool": "run_action", "action": "fillet_edges",
                         "args": {"body_name": "Cup", "radius_mm": 2,
                                  "plan_step": 1}}, _DONE])
check("a plan_step written into the slots is read as the label, not refused",
      len(_sw) == 1 and "[x] 1." in _pw[1], f"{len(_sw)} script(s)")

# ── a number slot given a parameter's NAME ──────────────────────────────────
# The plan writes its steps in its parameters' names and the builder copies
# them: 20261002_145745 sent "length_mm": "external_length" three times, each
# a refusal and a model call.
_PARAMS = [{"name": "rim_r", "value_mm": 2.0}, {"name": "hole_dia", "value_mm": 6.0}]
_on, _sn, _pn = _drive(
    [{"tool": "run_action", "action": "fillet_edges",
      "args": {"body_name": "Cup", "radius_mm": "rim_r"}},
     {"tool": "run_action", "action": "hole",
      "args": {"body_name": "Cup", "center_x_mm": "hole_dia * 2 - 2",
               "center_y_mm": 0, "dia_mm": "hole_dia"}}, _DONE], params=_PARAMS)
check("a parameter's name in a number slot is read off the parameter table",
      len(_sn) == 2 and "2.0" in _sn[0], f"{len(_sn)} script(s) reached Fusion")
check("  ...and so is simple arithmetic over names",
      len(_sn) == 2 and "10.0" in _sn[1] and "6.0" in _sn[1])
_om, _sm, _pm = _drive(
    [{"tool": "run_action", "action": "fillet_edges",
      "args": {"body_name": "Cup", "radius_mm": "no_such_param"}}, _DONE],
    params=_PARAMS)
check("  a name nobody declared is still refused, with the slot named",
      len(_sm) == 0 and "`radius_mm` must be a number" in _pm[1])
check("  and a NAME slot is never resolved: 'rim_r' may be a body's name",
      pipeline._resolve_slot_names(
          fusion_actions.get("fillet_edges"),
          {"body_name": "rim_r", "radius_mm": 1},
          _types.SimpleNamespace(plan={"parameters": _PARAMS}, state={})
      )["body_name"] == "rim_r")

# A coordinate parameter can be zero or negative. 20261011_080957's builder
# sent `center_y_mm: "usb_c_y"` with usb_c_y = 0 and was refused for it:
# the name lookup only passed a POSITIVE size.
_signed = pipeline._resolve_slot_names(
    fusion_actions.get("face_pocket"),
    {"center_x_mm": "-body_length/2", "center_y_mm": "usb_c_y",
     "center_z_mm": "usb_c_z", "length_mm": 12.5},
    _types.SimpleNamespace(plan={"parameters": [
        {"name": "body_length", "value_mm": 90}, {"name": "usb_c_y", "value_mm": 0.0},
        {"name": "usb_c_z", "value_mm": -1.5}]}, state={}))
check("a coordinate parameter of zero, or below it, is read as its value",
      _signed["center_y_mm"] == 0.0 and _signed["center_z_mm"] == -1.5
      and _signed["center_x_mm"] == -45.0, _signed)

# ── unknown_action on a build that has already built things ─────────────────
# 20261002_145745's builder cut its GPIO opening another way at step 8, built
# the rest of the plan, and at step 30 sent the plan back to the planner over
# `slot_cut` — which exists. The replan, the gate and the second build that
# followed cost 57 minutes and ended with an empty document.
_UA = {"tool": "unknown_action", "action": "hole",
       "why": "step 3 asks for a hole in a side wall"}
_ou1, _su1, _pu1 = _drive([{"tool": "run_action", **_A1}, _UA, _DONE])
check("the first unknown_action on a build with work in it does NOT end it",
      _ou1.ended == "done", f"ended={_ou1.ended}")
check("  the builder is told what a bounce costs and what to do instead",
      "NOT SENT BACK YET" in _pu1[2] and "throws away this build's 1" in _pu1[2]
      and "it is DONE" in _pu1[2])
check("  the whole of it fits the error preview, which cuts from the FRONT",
      len(pipeline._unknown_action_refusal(
          [{"tool": "run_script", "status": "success"}] * 88,
          "perforate_surface", "x")) < llm.ERROR_PREVIEW_CHARS)
check("  and that the action it named EXISTS",
      "`hole` EXISTS in the catalog" in _pu1[2])
_ou2, _su2, _pu2 = _drive([{"tool": "run_action", **_A1}, _UA, _UA, _DONE])
check("a SECOND unknown_action is honoured",
      _ou2.ended == "unknown_action" and _ou2.missing_action == "hole")
_ou3, _su3, _pu3 = _drive([_UA, _DONE])
check("on a build that has built nothing it is honoured at once",
      _ou3.ended == "unknown_action" and len(_pu3) == 1)
_ou4, _su4, _pu4 = _drive([{"tool": "run_action", **_A1},
                           {**_UA, "action": "emboss_hologram"}, _DONE])
check("an action that is NOT in the catalog is said to be missing, not to exist",
      "`emboss_hologram` is not in the catalog" in _pu4[2])
check("the refusal is not a failed script: no stall counter moves on it",
      _ou1.failures == 0 and _ou1.scripts_run == 1)

check("the legend no longer tells the builder an unticked step is unreached",
      "is NOT evidence a step is unbuilt" in _pr[1]
      and "shows as unreached whatever you built" not in _pr[1])

# 20260923_190310: the builder filed four parts in one batch labelled step 4,
# so steps 6, 8 and 10 of a 15-step plan carried no label while 11-15 did.
# Reported as "never reached", that became the inspector's "the build stopped
# after script 13" about a finished, working gear train — and a rebuild.
_o9, _s9, _p9 = _drive([{**_S1, "plan_step": 1}, {**_S1, "plan_step": 3}, _DONE])
check("a step the build went PAST is unlabelled, never 'never reached'",
      _o9.unreached == [] and _o9.unlabelled == [2],
      f"{_o9.unreached} {_o9.unlabelled}")
_ctx9 = _types.SimpleNamespace(build_outcome=_o9, attempts=[_o9])
check("  ...and a done build with only such a gap says nothing to the reviewer",
      pipeline._build_outcome_block(_ctx9, "reviewer", "geometry") == "")
_o9s = dataclasses.replace(_o9, ended="stalled", stall_reason="x")
_blk9 = pipeline._build_outcome_block(
    _types.SimpleNamespace(build_outcome=_o9s, attempts=[_o9s]), "reviewer",
    "geometry")
check("  ...and when the block does speak, the gap is named as unlabelled",
      "Plan step(s) 2 carried no label" in _blk9 and "were never reached" not in _blk9,
      _blk9)

# ── what it is FOR: the reviewers, and the next build attempt ──────────────
check("a done that reached only step 1 reports the other two",
      _drive([_S1, _DONE])[0].unreached == [2, 3])
_partial = _drive([_S1, _DONE])[0]
_ctx_r = _types.SimpleNamespace(build_outcome=_partial, attempts=[_partial])
for _aud in ("reviewer", "builder"):
    _blk = pipeline._build_outcome_block(_ctx_r, _aud, "geometry")
    check(f"the {_aud} is told which plan steps were never reached",
          "Plan step(s) 2, 3 were never reached" in _blk, _blk[:0])
check("the builder is also told those steps are still its job",
      "still yours to build" in
      pipeline._build_outcome_block(_ctx_r, "builder", "geometry"))
check("  ...and the reviewer is NOT given that instruction",
      "still yours to build" not in
      pipeline._build_outcome_block(_ctx_r, "reviewer", "geometry"))

# ── adoption is recorded, because nothing has run with this yet ────────────
check("labelled scripts are counted against scripts run",
      (_partial.labelled_scripts, _partial.scripts_run) == (1, 1),
      f"{_partial.labelled_scripts}/{_partial.scripts_run}")
check("  ...and a build that labels nothing counts none",
      _ou.labelled_scripts == 0, f"{_ou.labelled_scripts}")

# ── the label is read from what the BUILDER said, never inferred ───────────
check("a plan_step of the wrong type is ignored rather than recorded",
      pipeline._plan_step_of({"plan_step": True}) == {}
      and pipeline._plan_step_of({"plan_step": "2"}) == {}
      and pipeline._plan_step_of({"plan_step": 0}) == {}
      and pipeline._plan_step_of({}) == {},
      "True is not step 1, and a plan step is 1-based")
check("  ...and a usable one is",
      pipeline._plan_step_of({"plan_step": 3}) == {"plan_step": 3})

# ── malformed plans degrade instead of raising ─────────────────────────────
for _bad in (None, {}, {"steps": "one block of prose"}, {"steps": None},
             {"steps": []}):
    check("a malformed plan yields no unreached steps rather than raising",
          pipeline._unbuilt_plan_steps(
              _types.SimpleNamespace(plan=_bad),
              [{"tool": "run_script", "status": "success", "plan_step": 1}]) == [])


section("rod — the one body-maker that can lie on its side")
# 20260910_130331 is a hinged box, and a hinge is knuckles along an edge and a
# pin through them: cylinders whose axis runs along X or Y. Every other
# body-maker sketches on xY and runs up Z or revolves about Z, so no plan could
# name one. EXECUTED against a stub that models the three things this template
# refuses to assume: which way an offset plane's normal points (`flip` puts
# the plane on the wrong side AND turns the extrude round, which is what one
# normal pointing the other way does to both), which way Fusion then extrudes
# (`backwards`, for a build that ignores the sign it was handed), and how thick
# the section it builds actually is (`section`).
_ROD_PLANES = {  # base plane -> (u, v, n) in world, sketch-Y on xZ runs DOWN
    "yZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
    "xZ": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
    "xY": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
}


def _run_rod(over=None, flip=False, backwards=False, section=1.0,
             joined=0.75, sever=False, bodies=("Leaf",), disambiguate=False,
             skew=0.0, stretch=1.0):
    args = {**SAMPLE["rod"], **(over or {})}
    record = {"deleted": 0, "participants": None, "planes": [], "op": None}
    dot = lambda a, b: sum(a[i] * b[i] for i in range(3))  # noqa: E731

    class Props:
        def __init__(self, v):
            self.volume = v

    class Body:
        def __init__(self, name, vol, box=None):
            self._name, self.physicalProperties = name, Props(vol)
            self.boundingBox = box

        @property
        def name(self):
            return self._name

        @name.setter
        def name(self, new):
            self._name = new + " (1)" if disambiguate else new

    items = [Body(n, 10.0) for n in bodies]

    class Bodies:
        @property
        def count(self):
            return len(items)

        def itemByName(self, n):
            return next((b for b in items if b._name == n), None)

        def __iter__(self):
            return iter(list(items))

    class Plane:
        def __init__(self, base, offset_cm):
            u, v, n = _ROD_PLANES[base]
            if flip:
                v, n = tuple(-x for x in v), tuple(-x for x in n)
            self.u, self.v, self.n = u, v, n
            self.o = tuple(n[i] * (offset_cm + skew) for i in range(3))

    class PlaneInput:
        def setByOffset(self, base, dist_mm):
            self.base, self.dist = base, dist_mm

    class Planes:
        def createInput(self):
            return PlaneInput()

        def add(self, ci):
            record["planes"].append(ci.dist)
            return Plane(ci.base.key, ci.dist / 10.0)

    class Sketch:
        def __init__(self, plane):
            self.p = plane
            self.circle = None
            self.sketchCurves = types.SimpleNamespace(
                sketchCircles=types.SimpleNamespace(
                    addByCenterRadius=self._circle))

        def _circle(self, centre, r_cm):
            self.circle = (centre, r_cm)

        def modelToSketchSpace(self, pt):
            rel = tuple(pt[i] - self.p.o[i] for i in range(3))
            return types.SimpleNamespace(x=dot(rel, self.p.u),
                                         y=dot(rel, self.p.v),
                                         z=dot(rel, self.p.n) * stretch)

        def deleteMe(self):
            record["deleted"] += 1

    def _add_sketch(plane):
        return Sketch(plane if isinstance(plane, Plane) else Plane(plane.key, 0))

    class Input:
        def __init__(self, op):
            self.op, self.dist, self.participantBodies = op, None, None

        def setDistanceExtent(self, _sym, dist_mm):
            self.dist = dist_mm

    class Extrudes:
        def __init__(self):
            self.sk = None

        def createInput(self, prof, op):
            self.sk = prof
            return Input(op)

        def add(self, inp):
            record["op"], record["participants"] = inp.op, inp.participantBodies
            sk = self.sk
            (c, r) = sk.circle
            p = sk.p
            world = tuple(p.o[i] + p.u[i] * c.x + p.v[i] * c.y + p.n[i] * c.z
                          for i in range(3))
            reach = inp.dist / 10.0 * (-1 if backwards else 1)
            end = tuple(world[i] + p.n[i] * reach for i in range(3))
            r = r * section
            vol = math.pi * r * r * abs(reach)
            if inp.op == "new":
                lo = [min(world[i], end[i]) - (0 if p.n[i] else r) for i in range(3)]
                hi = [max(world[i], end[i]) + (0 if p.n[i] else r) for i in range(3)]
                box = types.SimpleNamespace(
                    minPoint=types.SimpleNamespace(x=lo[0], y=lo[1], z=lo[2]),
                    maxPoint=types.SimpleNamespace(x=hi[0], y=hi[1], z=hi[2]))
                items.append(Body(f"Body{len(items) + 1}", vol, box))
                return
            target = inp.participantBodies[0]
            sign = 1 if inp.op == "join" else -1
            target.physicalProperties.volume += sign * joined * vol
            if sever:
                items.append(Body("Sliver", 0.1))

    base = {k: types.SimpleNamespace(key=k) for k in _ROD_PLANES}
    extrudes = Extrudes()
    root = types.SimpleNamespace(
        bRepBodies=Bodies(),
        yZConstructionPlane=base["yZ"], xZConstructionPlane=base["xZ"],
        xYConstructionPlane=base["xY"], constructionPlanes=Planes(),
        sketches=types.SimpleNamespace(add=_add_sketch),
        features=types.SimpleNamespace(extrudeFeatures=extrudes))
    ops = types.SimpleNamespace(NewBodyFeatureOperation="new",
                                JoinFeatureOperation="join",
                                CutFeatureOperation="cut")
    printed = []
    env = {"root": root,
           "adsk": types.SimpleNamespace(
               fusion=types.SimpleNamespace(FeatureOperations=ops)),
           "p3d": lambda x, y, z=0.0: (x / 10.0, y / 10.0, z / 10.0),
           "mm": lambda v: v / 10.0, "val_mm": lambda v: v,
           "profile_of": lambda sk: sk,
           "print": lambda *a: printed.append(" ".join(map(str, a)))}
    script = fusion_actions.render(fusion_actions.get("rod"), args)
    try:
        exec(compile(script, "<rod>", "exec"), env)
    except Exception as exc:                                    # noqa: BLE001
        return items, record, printed, exc
    return items, record, printed, None


_items, _rec, _out, _exc = _run_rod()
check("a new rod along X builds, named, as one more body",
      _exc is None and [b.name for b in _items] == ["Leaf", "HingePin"],
      f"{[b.name for b in _items]} {_exc}")
check("  ...and reports where it runs and what it weighs",
      any("rod 'HingePin' along x: -21.00 -> 21.00 mm" in ln for ln in _out),
      f"{_out}")
for _axis, _st in (("x", {"start_x_mm": -21}), ("y", {"start_y_mm": -21}),
                   ("z", {"start_z_mm": 5})):
    _items, _rec, _out, _exc = _run_rod({"axis": _axis, **_st}, flip=True)
    check(f"along {_axis}, with the plane's normal pointing the other way, it "
          f"still lands and runs +{_axis}",
          _exc is None and "HingePin" in [b.name for b in _items], f"{_exc}")
_items, _rec, _out, _exc = _run_rod(flip=True)
check("  ...by rebuilding the plane on the side that holds the start point",
      _rec["deleted"] == 1 and _rec["planes"] == [-21, 21], f"{_rec}")
_items, _rec, _out, _exc = _run_rod({"start_x_mm": 0})
check("a start on the base plane itself uses it, with no offset plane",
      _exc is None and _rec["planes"] == [], f"{_rec} {_exc}")
_items, _rec, _out, _exc = _run_rod(skew=0.5)
check("a start point no plane can be put through is refused, not drawn off it",
      isinstance(_exc, ValueError) and "could not put a sketch" in str(_exc)
      and _rec["op"] is None, f"{_exc}")
_items, _rec, _out, _exc = _run_rod(stretch=0.9)
check("a sketch plane not square to the axis is refused before extruding",
      isinstance(_exc, ValueError) and "not square" in str(_exc)
      and _rec["op"] is None, f"{_exc}")
_items, _rec, _out, _exc = _run_rod(backwards=True)
check("a rod Fusion built the wrong way along its axis is refused",
      isinstance(_exc, ValueError) and "wrong direction" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_rod(section=0.5)
check("a rod thinner than the diameter asked for is refused",
      isinstance(_exc, ValueError) and "not the diameter" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_rod(bodies=("Leaf", "HingePin"))
check("a NEW rod may not take a name another body holds",
      isinstance(_exc, ValueError) and "already exists" in str(_exc)
      and _rec["op"] is None, f"{_exc}")
_items, _rec, _out, _exc = _run_rod(disambiguate=True)
check("  ...and a name Fusion disambiguated is caught, not trusted",
      isinstance(_exc, ValueError) and "disambiguated" in str(_exc), f"{_exc}")
_JOIN = {"body_name": "Leaf", "operation": "join", "dia_mm": 8}
_items, _rec, _out, _exc = _run_rod(_JOIN)
check("a knuckle JOINED onto a body builds and leaves the count alone",
      _exc is None and len(_items) == 1, f"{_exc}")
check("  ...scoped to that body, so a bore cannot also bore the pin in it",
      _rec["participants"] is not None
      and [b.name for b in _rec["participants"]] == ["Leaf"], f"{_rec}")
_items, _rec, _out, _exc = _run_rod(_JOIN, joined=0.0)
check("  ...and a join that fused nothing is refused",
      isinstance(_exc, ValueError) and "nothing fused" in str(_exc), f"{_exc}")
_CUT = {"body_name": "Leaf", "operation": "cut", "dia_mm": 3.7}
_items, _rec, _out, _exc = _run_rod(_CUT)
check("a bore CUT into a body builds", _exc is None, f"{_exc}")
_items, _rec, _out, _exc = _run_rod(_CUT, joined=0.0)
check("  ...a cut that removed nothing is refused",
      isinstance(_exc, ValueError) and "does not pass through" in str(_exc),
      f"{_exc}")
_items, _rec, _out, _exc = _run_rod(_CUT, sever=True)
check("  ...and a cut that severed the body is refused",
      isinstance(_exc, ValueError) and "count went" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_rod({"body_name": "Nope", "operation": "cut"})
check("a join or cut onto a body that does not exist says so",
      isinstance(_exc, ValueError) and "no body named" in str(_exc), f"{_exc}")

section("hinge — the knuckles, the bore and the pin in one step")
# Fifteen hinge plans across five live runs (20260910_130331, _151335, _181603,
# _192750, _195431) composed a hinge from rods, holes, bosses and combines, and
# not one came out right — each wrong on a different set of six facts. This
# drives the template against a stub whose GEOMETRY is its own: the cross
# section of every knuckle is measured by sampling a grid, the part is taken as
# solid across its bounding box, and a bore adds a hole through a part only
# where it actually pierces a knuckle of that part. So the checks below are
# statements about where material lands, not about what the template printed.
def _run_hinge(over=None, *, flip=False, lid_box=None, base_box=None,
               loose=0, gain_scale=1.0, bore_shift_mm=0.0, pin_fuses=False,
               present=("Box", "Lid"), disambiguate=False, sever=False):
    args = {"base_body": "Box", "lid_body": "Lid", "edge": "min_y",
            "pin_dia_mm": 4, **(over or {})}
    record = {"joins": [], "cuts": [], "news": []}
    dot = lambda a, b: sum(a[i] * b[i] for i in range(3))  # noqa: E731

    def _ns(lo, hi):
        return types.SimpleNamespace(
            minPoint=types.SimpleNamespace(x=lo[0] / 10, y=lo[1] / 10,
                                           z=lo[2] / 10),
            maxPoint=types.SimpleNamespace(x=hi[0] / 10, y=hi[1] / 10,
                                           z=hi[2] / 10))

    class Body:
        def __init__(self, name, vol_mm3, lo, hi):
            self._name, self.lo, self.hi = name, lo, hi
            self.physicalProperties = types.SimpleNamespace(
                volume=vol_mm3 / 1000.0)
            self.boundingBox = _ns(lo, hi)
            self.genus = 0

        @property
        def name(self):
            return self._name

        @name.setter
        def name(self, new):
            self._name = new + " (1)" if disambiguate else new

        # GENUS_FN reads counts: one face, one loop, one shell, and a vertex
        # count chosen so that 2S - (V - E + 2F - L) = 2g.
        @property
        def vertices(self):
            return types.SimpleNamespace(count=1 - 2 * self.genus)

        # A COLLECTION with a count, the shape Fusion hands back. A plain list
        # here made `.count` a bound method, GENUS_FN's arithmetic raised
        # inside its own try, it answered None, and the template's hole-count
        # guard skipped itself — every genus check below passed vacuously.
        class _Faces:
            count = 1

            def __iter__(self):
                return iter([types.SimpleNamespace(
                    loops=types.SimpleNamespace(count=1))])

        edges = types.SimpleNamespace(count=0)
        faces = _Faces()
        shells = types.SimpleNamespace(count=1)

    boxes = {"Box": base_box or ((-40, -30, 0), (40, 30, 45)),
             "Lid": lid_box or ((-40, -30, 45), (40, 30, 47))}
    items = [Body(n, 50000.0, *boxes[n]) for n in present if n in boxes]

    class Bodies:
        @property
        def count(self):
            return len(items)

        def itemByName(self, n):
            return next((b for b in items if b._name == n), None)

        def __iter__(self):
            return iter(list(items))

    class Plane:
        def __init__(self, base, offset_cm):
            u, v, n = _ROD_PLANES[base]
            if flip:
                v, n = tuple(-x for x in v), tuple(-x for x in n)
            self.u, self.v, self.n = u, v, n
            self.o = tuple(n[i] * offset_cm for i in range(3))

    class PlaneInput:
        def setByOffset(self, base, dist_mm):
            self.base, self.dist = base, dist_mm

    class Sketch:
        def __init__(self, plane):
            self.p, self.circles, self.rects = plane, [], []
            self.sketchCurves = types.SimpleNamespace(
                sketchCircles=types.SimpleNamespace(
                    addByCenterRadius=lambda c, r: self.circles.append((c, r))),
                sketchLines=types.SimpleNamespace(
                    addTwoPointRectangle=lambda a, b: self.rects.append((a, b))))
            self.profiles = [self]

        def modelToSketchSpace(self, pt):
            rel = tuple(pt[i] - self.p.o[i] for i in range(3))
            return types.SimpleNamespace(x=dot(rel, self.p.u),
                                         y=dot(rel, self.p.v),
                                         z=dot(rel, self.p.n))

        def world(self, q):  # sketch point -> world mm
            return tuple((self.p.o[i] + self.p.u[i] * q.x + self.p.v[i] * q.y
                          + self.p.n[i] * q.z) * 10 for i in range(3))

        def deleteMe(self):
            pass

    class Coll:
        def __init__(self):
            self.items = []

        def add(self, x):
            self.items.append(x)

        @property
        def count(self):
            return len(self.items)

    class Input:
        def __init__(self, prof, op):
            self.sk, self.op = prof.items[0], op
            self.dist, self.participantBodies = None, None

        def setDistanceExtent(self, _sym, dist_mm):
            self.dist = dist_mm

    class Extrudes:
        def createInput(self, prof, op):
            return Input(prof, op)

        def add(self, inp):
            sk, p = inp.sk, inp.sk.p
            ax = [i for i in range(3) if p.n[i]][0]     # the extrude axis
            side = [i for i in range(2) if i != ax][0]  # the other horizontal
            a0 = sk.world(sk.circles[0][0])[ax]
            a1 = a0 + p.n[ax] * inp.dist
            span = (min(a0, a1), max(a0, a1))
            circ = [(sk.world(c), r * 10) for c, r in sk.circles]
            rect = [(sk.world(q1), sk.world(q2)) for q1, q2 in sk.rects]
            names = [b.name for b in (inp.participantBodies or [])]
            if inp.op == "join":
                owner = inp.participantBodies[0]
                (cw, r), = circ
                (q1, q2), = rect
                ylo, yhi = sorted((q1[side], q2[side]))
                zlo, zhi = sorted((q1[2], q2[2]))
                # the knuckle's cross section, SAMPLED: area of circle U leaf
                # lying outside the part (the part is solid across its box)
                y0, y1 = min(cw[side] - r, ylo), max(cw[side] + r, yhi)
                z0, z1 = min(cw[2] - r, zlo), max(cw[2] + r, zhi)
                steps, area = 240, 0.0
                cell = (y1 - y0) / steps * (z1 - z0) / steps
                for iy in range(steps):
                    yy = y0 + (iy + 0.5) * (y1 - y0) / steps
                    for iz in range(steps):
                        zz = z0 + (iz + 0.5) * (z1 - z0) / steps
                        inside = ((yy - cw[side]) ** 2 + (zz - cw[2]) ** 2 <= r * r
                                  or (ylo <= yy <= yhi and zlo <= zz <= zhi))
                        solid = (owner.lo[side] <= yy <= owner.hi[side]
                                 and owner.lo[2] <= zz <= owner.hi[2])
                        area += cell if inside and not solid else 0.0
                owner.physicalProperties.volume += (
                    area * (span[1] - span[0]) * gain_scale / 1000.0)
                record["joins"].append({"owner": owner.name, "span": span,
                                        "centre": (cw[side], cw[2]), "r": r,
                                        "rect": ((ylo, zlo), (yhi, zhi)),
                                        "participants": names})
                if len(record["joins"]) <= loose:
                    items.append(Body(f"Loose{len(items)}", 1.0,
                                      (0, 0, 0), (1, 1, 1)))
            elif inp.op == "cut":
                (cw, r), = circ
                c = (cw[side] + bore_shift_mm, cw[2])
                record["cuts"].append({"span": span, "centre": c, "r": r,
                                       "participants": names})
                for part in inp.participantBodies:
                    part.genus += sum(
                        1 for j in record["joins"]
                        if j["owner"] == part.name
                        and span[0] <= j["span"][0] and j["span"][1] <= span[1]
                        and math.dist(j["centre"], c) + r < j["r"])
                if sever:
                    items.append(Body("Sliver", 0.1, (0, 0, 0), (1, 1, 1)))
            else:
                (cw, r), = circ
                record["news"].append({"span": span, "centre": (cw[side],
                                                                cw[2]),
                                       "r": r})
                if not pin_fuses:
                    lo = [0.0, 0.0, cw[2] - r]
                    hi = [0.0, 0.0, cw[2] + r]
                    lo[ax], hi[ax] = span
                    lo[side], hi[side] = cw[side] - r, cw[side] + r
                    items.append(Body(f"Body{len(items) + 1}",
                                      math.pi * r * r * (span[1] - span[0]),
                                      lo, hi))

    planes_seen = []

    class Planes:
        def createInput(self):
            return PlaneInput()

        def add(self, ci):
            planes_seen.append(ci.base.key)
            return Plane(ci.base.key, ci.dist / 10.0)

    def _add_sketch(plane):
        return Sketch(plane if isinstance(plane, Plane)
                      else Plane(plane.key, 0))

    base = {k: types.SimpleNamespace(key=k) for k in _ROD_PLANES}
    root = types.SimpleNamespace(
        bRepBodies=Bodies(),
        yZConstructionPlane=base["yZ"], xZConstructionPlane=base["xZ"],
        xYConstructionPlane=base["xY"], constructionPlanes=Planes(),
        sketches=types.SimpleNamespace(add=_add_sketch),
        features=types.SimpleNamespace(extrudeFeatures=Extrudes()))
    ops = types.SimpleNamespace(NewBodyFeatureOperation="new",
                                JoinFeatureOperation="join",
                                CutFeatureOperation="cut")
    printed = []
    env = {"root": root,
           "adsk": types.SimpleNamespace(
               fusion=types.SimpleNamespace(FeatureOperations=ops),
               core=types.SimpleNamespace(
                   ObjectCollection=types.SimpleNamespace(create=Coll))),
           "p3d": lambda x, y, z=0.0: (x / 10.0, y / 10.0, z / 10.0),
           "mm": lambda v: v / 10.0, "val_mm": lambda v: v,
           "print": lambda *a: printed.append(" ".join(map(str, a)))}
    script = fusion_actions.render(fusion_actions.get("hinge"), args)
    record["planes"] = planes_seen
    try:
        exec(compile(script, "<hinge>", "exec"), env)
    except Exception as exc:                                    # noqa: BLE001
        return items, record, printed, exc
    return items, record, printed, None


_items, _rec, _out, _exc = _run_hinge()
_names = sorted(b.name for b in _items)
check("a hinge between a box and the lid standing on it builds",
      _exc is None, f"{_exc}")
check("  ...adding ONE body, the pin, beside the two parts",
      _names == ["Box", "HingePin", "Lid"], f"{_names}")
_owners = [j["owner"] for j in _rec["joins"]]
check("  ...five knuckles alternating, the base holding both ends (3 : 2)",
      _owners == ["Box", "Lid", "Box", "Lid", "Box"], f"{_owners}")
# The first error the record shows, and the most frequent: a knuckle drawn at
# the BORE's diameter (151335) or the PIN's (192750). Ø4 pin + 0.35 per side
# is a Ø4.7 bore, and the boss rule makes the knuckle twice that.
_bore = _rec["cuts"][0]["r"] * 2 if _rec["cuts"] else None
check("  ...the bore is the pin plus the free fit on each side: Ø4.7",
      _bore is not None and abs(_bore - 4.7) < 1e-6, f"{_bore}")
check("  ...and every knuckle is a boss at TWICE its bore (the boss rule)",
      _bore and all(abs(j["r"] * 2 - 2 * _bore) < 1e-6 for j in _rec["joins"]),
      f"{[j['r'] * 2 for j in _rec['joins']]}")
# 151335's second plan: body knuckles at +-L/4, lid knuckles at -L/3, 0, +L/3,
# 10 long — two of them overlapping by 5 mm.
_spans = sorted(j["span"] for j in _rec["joins"])
check("  ...the knuckles never overlap along the axis, a running gap between",
      all(b[0] - a[1] >= 0.4 - 1e-6 for a, b in zip(_spans, _spans[1:])),
      f"{_spans}")
# 151335 buried the axis in the back face; 181603 and 195431 put it at
# mid-height. It belongs OUTSIDE the face by a knuckle radius and the gap, at
# the base's top edge.
check("  ...the axis stands OUTSIDE the min_y face, at the lid line",
      all(abs(j["centre"][0] - (-30 - 4.7 - 0.4)) < 1e-6
          and abs(j["centre"][1] - 45) < 1e-6 for j in _rec["joins"]),
      f"{[j['centre'] for j in _rec['joins']]}")
check("  ...each knuckle is joined to its own part and nothing else",
      all(j["participants"] == [j["owner"]] for j in _rec["joins"]))
check("  ...one bore through every knuckle, cutting only the two parts",
      len(_rec["cuts"]) == 1
      and sorted(_rec["cuts"][0]["participants"]) == ["Box", "Lid"]
      and _rec["cuts"][0]["span"][0] < _spans[0][0]
      and _rec["cuts"][0]["span"][1] > _spans[-1][1],
      f"{_rec['cuts']}")
check("  ...leaving one hole through each part per knuckle it holds",
      {b.name: b.genus for b in _items} == {"Box": 3, "Lid": 2, "HingePin": 0},
      f"{ {b.name: b.genus for b in _items} }")
_pin = _rec["news"][0] if _rec["news"] else None
check("  ...and the pin is Ø4 on the same axis, spanning the knuckles",
      _pin is not None and abs(_pin["r"] * 2 - 4) < 1e-6
      and _pin["centre"] == _rec["joins"][0]["centre"]
      and abs(_pin["span"][0] - _spans[0][0]) < 1e-6
      and abs(_pin["span"][1] - _spans[-1][1]) < 1e-6, f"{_pin}")
check("  ...and it prints the axis the [joint] should state",
      any("HINGE AXIS along x through (0.00, -35.10, 45.00)" in ln
          for ln in _out), f"{_out}")

_i2, _rec2, _o2, _e2 = _run_hinge(flip=True)
check("a plane whose normal points the other way builds the SAME hinge",
      _e2 is None and _rec2["joins"] == _rec["joins"]
      and _rec2["cuts"] == _rec["cuts"], f"{_e2}")

_items, _rec, _out, _exc = _run_hinge({"edge": "max_x", "knuckles": 3})
check("a hinge on the max_x side runs along Y, sketched square to it",
      _exc is None and set(_rec["planes"]) <= {"xZ"}
      and all(abs(j["centre"][0] - (40 + 4.7 + 0.4)) < 1e-6
              for j in _rec["joins"])
      and any("HINGE AXIS along y" in ln for ln in _out), f"{_exc} {_out}")
check("  ...and three knuckles are two on the base and one on the lid",
      [j["owner"] for j in _rec["joins"]] == ["Box", "Lid", "Box"])

# WHICH WAY OPENS, per side. Every logged plan bounded its hinge 0..90 by habit,
# and on two of the four sides that swings the lid INTO the box.
#
# MEASURED LIVE 2026-09-19 BY DRIVING THE JOINT, all four sides in BOTH part
# orders, scored on the volume the lid and base actually SHARE (temporary
# B-Rep booleans) rather than on a bounding-box height: opening is 0.0 mm3
# shared, and the wrong sign buries 3202-3914 mm3 of lid inside the base with
# its underside below the base's own floor. WITH THE LID NAMED FIRST this
# table is right 4 of 4; with the BASE first every row inverts.
#
# The note this comment used to carry — "measured live on Fusion 2026-09-10
# with the base as the joint's first part" — was the stale claim PR #183
# corrected in the template and left here.
for _edge, _sign, _bound in (("min_y", "POSITIVE", "0 to 110"),
                             ("max_x", "POSITIVE", "0 to 110"),
                             ("max_y", "NEGATIVE", "-110 to 0"),
                             ("min_x", "NEGATIVE", "-110 to 0")):
    _items, _rec, _out, _exc = _run_hinge({"edge": _edge})
    check(f"a hinge on the {_edge} side says the lid opens at {_sign} angles",
          _exc is None and any(f"THE LID OPENS at {_sign}" in ln
                               and f"[joint_limit] {_bound} degrees" in ln
                               for ln in _out), f"{_exc} {_out[-1:]}")

# THE NOTE AND THE TEMPLATE MUST NAME THE SAME PART FIRST, and nothing pinned
# that until a live run walked straight into the gap. PR #183 changed the
# template's printed line from "joint base first, lid second" to "the LID's
# component FIRST" and never touched `hinge`'s planner_note, which went on
# telling the PLANNER "base first" for another eight days. The planner writes
# the [joint] step, so the planner's copy is the one that decides the build:
# run 20260918_192916 read that note and named the base first, at which point
# `hinge_opens_positive` — true only of a lid-first joint — inverts, and
# `_joint_limit_sign_findings` tells the plan to flip a limit that was right.
#
# Asserted on the INSTRUCTION each one gives, never on the substring "base
# first": the corrected note still contains those words, as the warning about
# what naming them the other way round costs.
_hinge_note = fusion_actions.get("hinge").planner_note
_note_order = re.search(r"state the \[joint\][^.]*?\b(lid|base)\b[^.]{0,80}?"
                        r"\bfirst\b", _hinge_note, re.I | re.S)
_items, _rec, _out, _exc = _run_hinge({"edge": "min_y"})
_tmpl_line = next((ln for ln in _out if "THE LID OPENS at" in ln), "")
_tmpl_order = re.search(r"\b(lid|base)\b[^.]{0,40}?\bFIRST\b", _tmpl_line, re.I)
check("`hinge`'s planner_note tells the planner which part to name first",
      _note_order is not None, _hinge_note[-260:])
check("  ...and the template tells the builder the same thing",
      _tmpl_order is not None, _tmpl_line)
check("  ...and the two name the SAME part — the LID, which is what makes "
      "`hinge_opens_positive` true (measured 4 of 4 both ways, 2026-09-19)",
      _note_order is not None and _tmpl_order is not None
      and _note_order.group(1).lower() == _tmpl_order.group(1).lower() == "lid",
      f"note={_note_order and _note_order.group(1)!r} "
      f"template={_tmpl_order and _tmpl_order.group(1)!r}")

# 192750 extruded its lid from z=0, INSIDE the box it was meant to close.
_items, _rec, _out, _exc = _run_hinge(lid_box=((-40, -30, 0), (40, 30, 2)))
check("a lid that does not stand ON the base is refused, saying where it is",
      isinstance(_exc, ValueError) and "does not stand ON" in str(_exc),
      f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(lid_box=((-40, -20, 45), (40, 30, 47)))
check("parts that are not flush on the hinge side are refused",
      isinstance(_exc, ValueError) and "not flush" in str(_exc), f"{_exc}")
for _bad in (4, 1, 2.5):
    _items, _rec, _out, _exc = _run_hinge({"knuckles": _bad})
    check(f"  ...and {_bad} knuckles is refused — odd and at least 3",
          isinstance(_exc, ValueError) and "ODD" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_hinge({"span_mm": 90})
check("a span longer than the shared edge is refused",
      isinstance(_exc, ValueError) and "does not fit" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_hinge({"knuckles": 21})
check("knuckles shorter than the pin is thick are refused",
      isinstance(_exc, ValueError) and "shorter than the pin" in str(_exc),
      f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(loose=1)
check("a knuckle that did not fuse to its part is refused",
      isinstance(_exc, ValueError) and "did not fuse" in str(_exc), f"{_exc}")
for _scale in (0.5, 1.6):
    _items, _rec, _out, _exc = _run_hinge(gain_scale=_scale)
    check(f"a knuckle that added {_scale}x its own volume is refused",
          isinstance(_exc, ValueError) and "did not land" in str(_exc),
          f"{_exc}")
# A bore off the axis leaves the knuckles SOLID pegs — 192750's hinge exactly.
_items, _rec, _out, _exc = _run_hinge(bore_shift_mm=3.0)
check("a bore that missed the knuckles is refused by the hole count",
      isinstance(_exc, ValueError) and "gained 0 hole" in str(_exc),
      f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(sever=True)
check("a bore that severed a knuckle is refused",
      isinstance(_exc, ValueError) and "severed" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(pin_fuses=True)
check("a pin that fused to something is refused — it must be its own body",
      isinstance(_exc, ValueError) and "ONE new body" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(disambiguate=True)
check("a pin Fusion renamed is refused",
      isinstance(_exc, ValueError) and "came out named" in str(_exc),
      f"{_exc}")
_items, _rec, _out, _exc = _run_hinge(present=("Box",))
check("a lid already filed into a part is named as out of reach",
      isinstance(_exc, ValueError) and "BEFORE filing" in str(_exc), f"{_exc}")
_items, _rec, _out, _exc = _run_hinge({"lid_body": "Box"})
check("a hinge between a body and itself is refused",
      isinstance(_exc, ValueError) and "TWO parts" in str(_exc), f"{_exc}")

# The note may only promise what the template does. Pinned the way loft's note
# is pinned against its frustum formula and joint's against its lack of one.
_hinge = fusion_actions.get("hinge")
check("hinge's template derives the bore as pin + 2 x clearance",
      "bore = pin_d + 2.0 * c" in _hinge.template)
check("  ...and the knuckle radius as the bore's diameter (OD = 2 x bore)",
      re.search(r"^r = bore$", _hinge.template, re.M) is not None)
check("  ...its clearance defaults to ASSEMBLY_FIT's free fit for a hinge pin",
      _hinge.slot("clearance_mm").default == 0.35
      and re.search(r"0\.35 mm\s+free fit — moves under load: a hinge pin",
                    design_knowledge.ASSEMBLY_FIT) is not None)
check("  ...so its note may say twice the bore and 0.35 per side",
      "twice its bore" in _hinge.planner_note
      and "0.35 per side" in _hinge.planner_note)
check("PROCESS_RULES, rod, joint and ASSEMBLY_FIT all route a hinge to [hinge]",
      "[hinge]" in design_knowledge.PROCESS_RULES
      and "[hinge]" in fusion_actions.get("rod").planner_note
      and "[hinge]" in fusion_actions.get("joint").planner_note
      and "[hinge]" in design_knowledge.ASSEMBLY_FIT)
# ASSEMBLY_FIT is the one of those the GATE reads. 192750's reviewer told the
# planner to "model five cylinders of diameter hinge_pin_diameter_mm" and the
# next plan did; its rubric had no word about how a hinge is made.
check("  ...and the gate's rubric carries the routing, since the reviewer "
      "prescribed pin-sized pegs",
      design_knowledge.ASSEMBLY_FIT in design_knowledge.DESIGN_REVIEW_RUBRIC
      and "never pegs at the pin's own size" in design_knowledge.ASSEMBLY_FIT)

section("hole drills down Z, and its note has to say so")
# 20260910_151335's third plan bored its X-axis hinge knuckles with [hole]
# "through the axis of 'Knuckle1_Body'" — five steps of it — while the template
# sketches on xY and so drills along Z, across a knuckle lying on its side
# rather than along it. The note said nothing about direction. Pinned against
# the TEMPLATE, the way loft's and joint's notes are: while the template only
# sketches on xY, the note must say the hole runs vertically and route a bore
# along X or Y to the one action that can make it.
_hole_action = fusion_actions.get("hole")
check("hole's template sketches on xY only, so it drills along Z",
      set(re.findall(r"(xY|xZ|yZ)ConstructionPlane", _hole_action.template))
      == {"xY"})
check("  ...so its note says it drills VERTICALLY",
      "drills VERTICALLY" in _hole_action.planner_note)
check("  ...and sends a bore along X or Y to [rod] cut",
      "[rod] with operation `cut`" in _hole_action.planner_note)

section("a face is picked by the way it LOOKS — a plane's own normal is not that")
# 20260910_151335: shell_body was asked for 'LidBlock''s bottom face — a
# 60 x 60 x 2 plate — and answered that it had none, three times over, until
# the build stalled. An extrude's bottom face lies on its sketch plane, whose
# normal points UP, with isParamReversed set; the add-in's own state export
# already flips it (`_overhang`) and the three face-picking templates read the
# plane's normal raw. Executed with faces reported the way Fusion reports them.
def _run_shell(open_face, reversed_bottom=True, thick_mm=6.0):
    removed, printed = [], []
    lo = 4.0 - thick_mm / 10.0          # the plate's underside, in cm

    class Plane:
        def __init__(self, z):
            self.normal = types.SimpleNamespace(x=0.0, y=0.0, z=z)

    class Face:
        def __init__(self, name, z, nz, rev=False, planar=True):
            self.name = name
            self.isParamReversed = rev
            self.geometry = Plane(nz) if planar else _Stub()
            self.boundingBox = types.SimpleNamespace(
                minPoint=types.SimpleNamespace(z=z[0]),
                maxPoint=types.SimpleNamespace(z=z[1]))

    faces = [Face("top", (4.0, 4.0), 1.0),
             Face("bottom", (lo, lo), 1.0 if reversed_bottom else -1.0,
                  rev=reversed_bottom),
             Face("side", (lo, 4.0), 0.0, planar=False)]
    vols = iter([21.6, 9.0])

    class Body:
        name = "LidBlock"

        @property
        def physicalProperties(self):
            return types.SimpleNamespace(volume=next(vols))

    Body.faces = faces
    # 60 x 60 x `thick_mm`: 6 mm by default, which a 2 mm wall can shell.
    Body.boundingBox = types.SimpleNamespace(
        minPoint=types.SimpleNamespace(x=0.0, y=0.0, z=lo),
        maxPoint=types.SimpleNamespace(x=6.0, y=6.0, z=4.0))
    body = Body()

    class Bodies:
        count = 1

        def __iter__(self):
            return iter([body])

    class Shells:
        def createInput(self, coll, _tangent):
            removed.extend(f.name for f in coll)
            return types.SimpleNamespace(insideThickness=None)

        def add(self, _inp):
            return _Stub()

    root = types.SimpleNamespace(
        bRepBodies=Bodies(),
        features=types.SimpleNamespace(shellFeatures=Shells()))
    adsk = types.SimpleNamespace(core=types.SimpleNamespace(
        Plane=Plane,
        ObjectCollection=types.SimpleNamespace(createWithArray=list)))
    script = fusion_actions.render(fusion_actions.get("shell_body"),
                                   {"body_name": "LidBlock", "wall_mm": 2.0,
                                    "open_face": open_face})
    env = {"root": root, "adsk": adsk, "val_mm": lambda v: v,
           "print": lambda *a: printed.append(" ".join(map(str, a)))}
    try:
        exec(compile(script, "<shell_body>", "exec"), env)
    except Exception as exc:                                    # noqa: BLE001
        return removed, printed, exc
    return removed, printed, None


_rm, _out, _exc = _run_shell("bottom")
check("an extruded plate's bottom face — plane normal UP, reversed — is found",
      _exc is None and _rm == ["bottom"], f"{_rm} {_exc}")
_rm, _out, _exc = _run_shell("top")
check("  ...and the top face still is, on the same plate",
      _exc is None and _rm == ["top"], f"{_rm} {_exc}")
_rm, _out, _exc = _run_shell("bottom", reversed_bottom=False)
check("  ...and a bottom that reports its own normal down is found as before",
      _exc is None and _rm == ["bottom"], f"{_rm} {_exc}")
# A WALL AS THICK AS THE BODY LEAVES NO CAVITY. 20260910_181603 shelled a 2 mm
# lid plate with a 2 mm wall; Fusion answered "Shell2 / Compute Failed //
# ASM_RBI_INTERNAL", and the builder re-sent it twice. Refused before Fusion
# is asked, naming the numbers.
_rm, _out, _exc = _run_shell("bottom", thick_mm=2.0)
check("a 2 mm plate shelled with a 2 mm wall is refused before Fusion is asked",
      isinstance(_exc, ValueError) and "leaves no cavity" in str(_exc)
      and _rm == [], f"{_rm} {_exc}")
check("  ...naming the body's size and saying resending cannot help",
      _exc is not None and "2.0 mm" in str(_exc) and "cannot succeed" in str(_exc),
      f"{_exc}")
_FP_REVERSED = {SAMPLE["face_pocket"]["face"]}
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0))
_FP_REVERSED = set()
check("face_pocket finds its face when Fusion reports it reversed",
      _err is None, f"{_err}")
_o, _off, _p, _err = _run_angled(reversed_face=True)
check("angled_cut reads a reversed built face as the face it is",
      _err is None, f"{_err}")

# ...and a pocket cut into the WRONG face leaves a sealed void, which nothing
# else here sees. Probed live on 2704.1.53: the raw-normal pick sent the
# self-test's 'bottom' pocket into the front pocket's lower wall and cut a
# 60 x 30 cavity inside the block — 99% of the volume, holes 0 -> 0, one body,
# and the real underside untouched.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0), void=True)
check("a pocket that leaves a SEALED void inside the part is refused",
      isinstance(_err, ValueError) and "SEALED void" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0))
check("  ...and an ordinary pocket, same volume, still builds", _err is None,
      f"{_err}")

# A WINDOW THROUGH A WALL — the same template with `through` set. The genus
# guard runs the other way: a window must open exactly one passage. Stubs
# only: this branch has not been executed against a live Fusion.
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                genus=(0, 1), through="yes")
check("a through pocket that opened one passage builds", _err is None, f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                genus=(0, 1))
check("  the same cut WITHOUT through is still refused as a blind pocket",
      isinstance(_err, ValueError) and "through 'yes'" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                genus=(0, 0), through="yes")
check("a through pocket that opened nothing is refused",
      isinstance(_err, ValueError) and "opened no passage" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 960.0),
                                genus=(1, 3), through="yes")
check("  and one that went through two walls",
      isinstance(_err, ValueError) and "2 walls" in str(_err), f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 300.0),
                                genus=(0, 1), through="yes")
check("a window's volume is bounded by the wall: under 60% of area x depth is fine",
      _err is None, f"{_err}")
_d, _l, _err = _run_face_pocket(volumes=(96000.0, 96000.0 - 300.0), genus=(0, 0))
check("  while a BLIND pocket cutting mostly air is still refused",
      isinstance(_err, ValueError) and "cutting air" in str(_err), f"{_err}")
import os as _os_fp
_was_backend = _os_fp.environ.get("AI_CAD_BACKEND")
_os_fp.environ["AI_CAD_BACKEND"] = "kernel"
try:
    _kernel_call = fusion_actions.render(
        fusion_actions.get("face_pocket"),
        {**SAMPLE["face_pocket"], "through": "yes"})
finally:
    if _was_backend is None:
        _os_fp.environ.pop("AI_CAD_BACKEND", None)
    else:
        _os_fp.environ["AI_CAD_BACKEND"] = _was_backend
check("on the kernel the slot reaches the operation as a keyword",
      _kernel_call.startswith("ops.face_pocket(") and "through='yes'" in _kernel_call,
      _kernel_call)

section("reviewer_view — what the design gate is shown")
_RV = fusion_actions.reviewer_view()
# DERIVED, so a new action is covered the day it lands. The builder's INDEX is
# held to the same rule for the same reason: an action the reader cannot see
# is one it either invents around or refuses to credit.
check("every action is in it",
      all(f"[{a.id}]" in _RV for a in fusion_actions.ACTIONS),
      str([a.id for a in fusion_actions.ACTIONS if f"[{a.id}]" not in _RV]))
check("  ...each with a scope tag",
      all(f"[{a.id}] ({fusion_actions.action_scope(a)})" in _RV
          for a in fusion_actions.ACTIONS))
# THE THREE SCOPES THE RECORD SHOWS A REVIEWER GETTING WRONG. All three of
# 20260911_152344's verdicts turned on one of them.
for _id, _want in (("joint", "part"), ("joint_limit", "joint"),
                   ("make_component", "door"), ("unfile_component", "door"),
                   ("fillet_edges", "root"),
                   # `root`, like [rod], since it can join onto or cut out of
                   # a body in the root (2026-10-09): it must run before filing.
                   ("extrude_rectangle", "root")):
    check(f"[{_id}] is scoped ({_want})",
          fusion_actions.action_scope(fusion_actions.get(_id)) == _want,
          fusion_actions.action_scope(fusion_actions.get(_id)))
check("the order rule says a (root) action runs before the filing",
      "must run BEFORE" in _RV and "must run AFTER" in _RV)
# WHAT AN ACTION ALREADY DOES. `hinge`'s clearance_mm defaults to 0.35, and
# all three verdicts in that run told the planner to "add 0.35 mm clearance
# per side" to a plan that already had it.
check("[hinge] states the clearance it applies for itself",
      "clearance_mm=0.35" in _RV)
check("a default of ZERO is left out — it means the action does nothing",
      "base_z_mm=0.0" not in _RV and "corner_r_mm=0.0" not in _RV)
check("it forbids asking for an action that is not on the list",
      "DO NOT ASK FOR AN ACTION THAT IS NOT ON THIS LIST" in _RV)
# The NAMES as well as the rule: a bare prohibition is abstract, and these are
# the four a reviewer has actually asked for. Asserting only the names passed
# with the instruction above gutted — that mutation was MISSED.
check("  ...and names the four reviews have invented",
      all(w in _RV for w in ("[translate]", "[cylinder]",
                             "[extrude_cylinder]", "[join]")))
check("  ...and says the plan must reach the form with the listed actions",
      "reach that form with the ones listed" in _RV
      and "NOT a defect" not in _RV)
# THE LIMITS, which is what every wrong verdict in the record turned on. A
# purpose line says what an action is FOR; what it CANNOT do is in the note,
# and several notes were rewritten specifically to LEAD with the limitation.
# Both of 20260912_002353's wrong verdicts needed one — [cut_pocket] on a
# front face, and filleting after [hinge] — and the second fact appears in no
# purpose line at all.
check("[cut_pocket] carries its top-face-only limit",
      "and nowhere else" in _RV)
check("[hinge] carries the order that stalled the first live hinge",
      "BREAK BOTH PARTS' EDGES FIRST" in _RV)
check("  ...and every action with a note has it",
      all((a.planner_note or "") in _RV for a in fusion_actions.ACTIONS))
# THE BOUND, the convention the builder sheet sets at 55,000. This view is
# sent ONCE or twice a run, against that sheet's up-to-MAX_PHASE_BUILDER_STEPS
# times, so the notes are affordable here in a way slot detail is not. Raised
# from 8,000 to 26,000 on 2026-09-12 for the notes, deliberately and with two
# live verdicts behind it — not to fit prose. Raised to 27,000 on 2026-09-23
# for two new ACTIONS (spur_gear, motion_link) rather than longer notes: the
# view is unscoped, so every action added lands here, and the gate has to see
# them to stop inventing actions for gears.
# 28,000 on the same day for the third, gear_train, which is the action a
# reviewer must know exists before it can stop prescribing gears piecemeal.
# 29,000 on 2026-09-24 for the fourth, stack_gear: a double gear is something
# a reviewer would otherwise tell the planner to fake with two [spur_gear]
# steps at one centre, which the gear-placement check refuses.
# 30,000 the same day for the fifth, assemble_gears: without it a reviewer
# has no way to say "build the housing and the crank, then make it move", and
# would send a full design back to gear_train, which files everything at once.
# 31,500 on 2026-10-08 for the sixth, enclosure: a box with a lid was 21 of
# the 49 ledgered runs, and a reviewer that cannot see the action will keep
# prescribing the lid, the lip and the screw bosses piecemeal.
# 32,000 on 2026-10-09 for `operation` on [extrude_rectangle] and
# [extrude_polygon]: the gate has to know a block can cut or join in one step,
# or it keeps prescribing a tool body and a [combine].
# 32,200 on 2026-10-13 for [enclosure]'s screw_head: 20261012_231545's gate
# told the planner to centre a lid counterbore on the enclosure's own holes,
# which the builder was never shown, and the step was given up. The gate has
# to know the box sinks its own heads, or it keeps prescribing a [counterbore].
# 33,000 on 2026-10-14 for the seventh, fitted_case: every logged phone case
# composed its case from square blocks, and a reviewer that cannot see the
# action keeps prescribing the blocks, the cavity cut and the lip piecemeal.
# 20261012: three of three Pi 4 case plans built their own box, so the board
# layout (which read [enclosure]) never ran. The layout is gone (OBJECT_TOOLS.md
# step 1), so the note no longer makes a board's case [enclosure]'s ALWAYS.
check("the box action no longer tells the planner a board's case is ALWAYS it",
      "for a board's case" not in fusion_actions.get("enclosure").planner_note
      and "lays those out" not in fusion_actions.get("enclosure").planner_note)
check("  ...and it stays within the gate's budget", len(_RV) < 33_000,
      f"{len(_RV):,}")

section("delete_bodies — the removal that took a run down by its absence")
# 20260916_205543 step 42 is the whole argument. Nothing in the catalog
# removed anything, so the builder hand-wrote a teardown out of four
# `while collection.count > 0: item(0).deleteMe()` loops. `deleteMe()` returns
# a BOOLEAN; one of them came back False, the count never moved, `item(0)`
# stayed the same object, and Fusion sat at 170% CPU until the 90 s bridge
# timeout ended the run — with all three bodies and 51 features still in
# place, so the loop made no progress whatever during the whole hang.
#
# The template's answer is not a bigger cap on that loop. It is that there is
# NO loop over a mutating collection: it walks a FIXED list the caller stated,
# looks each name up fresh, and reports a refusal instead of retrying it.
# Every check below EXECUTES the rendered template — an AST scan that finds a
# comparison is satisfied by a guard that never fires.


class _DelBody:
    """A body that can actually leave the root the test reads back."""

    def __init__(self, name, root, refuses=False, survives=False):
        self.name = name
        self._root = root
        self._refuses = refuses
        self._survives = survives

    def _remove(self):
        if self._refuses:
            return False
        if not self._survives:
            self._root._bodies.remove(self)
        return True

    def deleteMe(self):
        # deleteMe() deletes the FEATURE that made the body, so in a history
        # every later feature that joined into it recomputes without it —
        # which is what renamed a gear train's axles 'Body4'/'Body5' live.
        self._root.calls.append("deleteMe")
        ok = self._remove()
        if ok and self._root.recompute:
            for i, other in enumerate(self._root._bodies):
                other.name = f"Body{i + 4}"
        return ok


class _DelRemoveFeatures:
    def __init__(self, root):
        self._root = root

    def add(self, body):
        self._root.calls.append("remove")
        return object() if body._remove() else None


class _DelBodies:
    def __init__(self, root):
        self._root = root

    @property
    def count(self):
        return len(self._root._bodies)

    def itemByName(self, name):
        return next((b for b in self._root._bodies if b.name == name), None)

    def __iter__(self):
        return iter(self._root._bodies)


class _DelRoot:
    def __init__(self, names, refuses=(), survives=(), occurrences=(),
                 recompute=False):
        self._bodies = []
        self.calls = []
        self.recompute = recompute
        self.bRepBodies = _DelBodies(self)
        self.features = types.SimpleNamespace(
            removeFeatures=_DelRemoveFeatures(self))
        for n in names:
            self._bodies.append(
                _DelBody(n, self, n in refuses, n in survives))
        self.allOccurrences = list(occurrences)

    @property
    def names(self):
        return sorted(b.name for b in self._bodies)


class _DelOcc:
    def __init__(self, name, body_names):
        self.name = name
        self.bRepBodies = [_DelBody(n, None) for n in body_names]


_DEL_ADSK = types.SimpleNamespace(fusion=types.SimpleNamespace(
    DesignTypes=types.SimpleNamespace(ParametricDesignType=1,
                                      DirectDesignType=0)))


def _run_delete(root, body_names, parametric=True):
    """Execute the REAL rendered template; return what it printed."""
    src = fusion_actions.render(fusion_actions.get("delete_bodies"),
                                {"body_names": body_names})
    printed = []
    scope = {"root": root, "adsk": _DEL_ADSK,
             "design": types.SimpleNamespace(designType=1 if parametric else 0),
             "print": lambda *a: printed.append(" ".join(str(x) for x in a))}
    exec(compile(src, "<delete_bodies>", "exec"), scope)
    return printed


def _delete_refusal(root, body_names, parametric=True):
    try:
        _run_delete(root, body_names, parametric)
    except ValueError as exc:
        return str(exc)
    return ""


# THE ORDINARY CASE, and the survivor is checked as well as the count.
_root = _DelRoot(["Keep", "Scrap1", "Scrap2"])
_out = _run_delete(_root, ["Scrap1", "Scrap2"])
check("deletes exactly the bodies it was given", _root.names == ["Keep"],
      f"left {_root.names}")
check("  ...and says what it removed and what the root now holds",
      _out and "Scrap1" in _out[-1] and "3 -> 1" in _out[-1],
      str(_out))

# A REFUSAL IS REPORTED, NEVER RETRIED. This is the hang, reduced to the one
# call that caused it: `deleteMe()` returning False.
_msg = _delete_refusal(_DelRoot(["A", "B"], refuses={"A"}), ["A"])
check("REPORTS a deleteMe() that returned False", "refused to delete" in _msg.lower(),
      _msg)
check("  ...and says resending cannot succeed", "cannot succeed" in _msg, _msg)

# ...AND THE COLLECTION IS THE FACT, not the Boolean. A Fusion that answers
# True and leaves the body there would otherwise be reported as a clean
# teardown, which is the silent-wrong-success shape this catalog keeps paying
# for.
_msg = _delete_refusal(_DelRoot(["A", "B"], survives={"A"}), ["A"])
check("REPORTS a body that survives a True return", "still in the root" in _msg,
      _msg)

# BOUNDED. The list is finite by construction, so the cap is the second line
# rather than the first — what it catches is a caller that has lost track.
_many = [f"B{i}" for i in range(fusion_actions.MAX_DELETE_BODIES + 1)]
_msg = _delete_refusal(_DelRoot(_many), _many)
check("refuses a list past MAX_DELETE_BODIES", "ceiling" in _msg, _msg)
check("  ...and the cap in the template IS the module constant",
      f"> {fusion_actions.MAX_DELETE_BODIES}:" in fusion_actions.render(
          fusion_actions.get("delete_bodies"), {"body_names": ["A"]}),
      "the template's literal and MAX_DELETE_BODIES have drifted apart")
_at_cap = [f"B{i}" for i in range(fusion_actions.MAX_DELETE_BODIES)]
_root = _DelRoot(_at_cap)
_run_delete(_root, _at_cap)
check("  ...and a list exactly AT the cap is allowed", _root.names == [],
      f"left {len(_root.names)}")

# NOTHING IS DELETED UNTIL EVERY NAME RESOLVES — the preflight bargain
# `run_actions` already makes for a batch. A step naming one body that is not
# there must not half-empty the design.
_root = _DelRoot(["A", "B"])
_msg = _delete_refusal(_root, ["A", "Zed"])
check("a name the root lacks deletes NOTHING", _root.names == ["A", "B"],
      f"left {_root.names}")
check("  ...and the refusal names what the root DOES hold",
      "Zed" in _msg and "'A'" in _msg, _msg)

# A FILED BODY IS NOT A MISSING ONE, the one-way door this codebase already
# makes `explain_fusion_error` tell the truth about.
_msg = _delete_refusal(
    _DelRoot(["A"], occurrences=[_DelOcc("LidPart", ["Lid"])]), ["Lid"])
check("names the component a FILED body went into", "LidPart" in _msg, _msg)
check("  ...and the way back", "unfile_component" in _msg, _msg)

# A REPEATED NAME is a step that does not know what it is removing, and it
# would also make the count check below it wrong.
_msg = _delete_refusal(_DelRoot(["A"]), ["A", "A"])
check("refuses a duplicated name", "named twice" in _msg, _msg)

# THE COUNT IS CHECKED TOO, so a delete that takes something else with it is
# caught even when every named body did go.
class _GreedyRoot(_DelRoot):
    def __init__(self):
        super().__init__(["A", "B", "C"])

    class _Greedy(_DelBody):
        pass


_root = _DelRoot(["A", "B", "C"])


def _greedy():
    _root._bodies.clear()          # takes B and C with it
    return True


_root._bodies[0]._remove = _greedy
_msg = _delete_refusal(_root, ["A"])
check("REPORTS a delete that took other bodies with it",
      "something other than the named bodies changed" in _msg, _msg)

# IN A PARAMETRIC DESIGN THE BODY GOES BY A REMOVE FEATURE, NEVER deleteMe().
# Measured live on Fusion 2705.1.15: deleteMe() on a gear-train plate deleted
# the feature that made it, and the two axles that had been JOINED into it
# recomputed as loose bodies named 'Body4' and 'Body5' — in either delete
# order. A Remove feature leaves the history, and every name, alone.
_root = _DelRoot(["Plate", "Gear1", "Gear2", "Keep"], recompute=True)
_msg = _delete_refusal(_root, ["Plate", "Gear1", "Gear2"])
check("a parametric delete goes by removeFeatures, never deleteMe()",
      _root.calls == ["remove"] * 3 and not _msg, f"{_root.calls} {_msg}")
check("  ...so the body left behind keeps its own name",
      _root.names == ["Keep"], f"left {_root.names}")
_root = _DelRoot(["A", "B"])
_run_delete(_root, ["A"], parametric=False)
check("a DIRECT design (no history to recompute) still uses deleteMe()",
      _root.calls == ["deleteMe"] and _root.names == ["B"],
      f"{_root.calls} {_root.names}")

# A SURVIVOR RENAMED BY THE DELETE IS REPORTED, count or no count — the live
# failure left the count right for one delete and the names all wrong.
_root = _DelRoot(["A", "B", "C"], recompute=True)
_msg = _delete_refusal(_root, ["A"], parametric=False)
check("REPORTS a delete that renamed the bodies it left",
      "something other than the named bodies changed" in _msg
      and "Body" in _msg, _msg)

# THE SHAPE THE AGENT ACTUALLY SENDS. A JSON array is what a model emits for a
# plural field, and 23 logged steps died on the comma-string-only reading.
_root = _DelRoot(["A", "B"])
_run_delete(_root, "A, B")
check("takes a comma-separated string as well as an array", _root.names == [],
      f"left {_root.names}")

# NO `while` OVER A COLLECTION, which is the defect itself rather than a
# symptom of it. Asserted on the SOURCE because it is a statement about the
# shape of the code, and the executed checks above cannot see a loop that
# happens never to spin on this fixture.
_rendered = fusion_actions.render(fusion_actions.get("delete_bodies"),
                                  {"body_names": ["A", "B"]})
check("the template contains no `while` loop at all",
      not [n for n in ast.walk(ast.parse(_rendered))
           if isinstance(n, ast.While)],
      "a loop over a collection being emptied is the hang this exists to stop")
# On the AST, not on the text: the first version of this check searched the
# source for "while " and matched its OWN comment explaining the hang, so it
# failed on a template that has no loop in it. A comment is not code.
check("  ...and the scanner would SEE one",
      [n for n in ast.walk(ast.parse("while c.count > 0:\n    c.item(0).x()\n"))
       if isinstance(n, ast.While)])


section("spur_gear — the tooth geometry, executed without Fusion")
# The outline and the mesh phase are plain arithmetic inlined into the
# template, so they are EXECUTED here — the same text the template carries —
# rather than re-derived. What Fusion adds is only the extrude, and the
# template asserts the extrude against this outline's own area.
_gns: dict = {"math": math}
exec(fusion_actions.GEAR_OUTLINE_FN + fusion_actions.GEAR_PHASE_FN, _gns)
_outline, _shoelace, _mesh_phase = (_gns["_gear_outline"], _gns["_shoelace"],
                                    _gns["_mesh_phase"])


def _simple(pts):
    """True when no two non-adjacent edges of the closed polygon cross."""
    n = len(pts)
    edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]

    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return 0 if abs(v) < 1e-12 else (1 if v > 0 else -1)
    for i in range(n):
        # only nearby edges can cross on a star-shaped gear, but check a
        # window wide enough to span a whole tooth either side
        for j in range(i + 2, min(n, i + 60)):
            if i == 0 and j == n - 1:
                continue
            (p1, p2), (p3, p4) = edges[i], edges[j]
            if (orient(p1, p2, p3) != orient(p1, p2, p4)
                    and orient(p3, p4, p1) != orient(p3, p4, p2)):
                return False
    return True


def _inside(pt, poly):
    x, y = pt
    inside = False
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


for _z in (10, 12, 15, 20, 30, 45, 80):
    _pts, (_rp, _rb, _ra, _rf) = _outline(2.0, _z, 20.0, 0.15, 7.0, 3.0, -4.0)
    check(f"a {_z}-tooth outline is one simple loop", _pts is not None
          and _simple(_pts), f"{len(_pts or [])} points")
    _radii = [math.hypot(x - 3.0, y + 4.0) for x, y in (_pts or [(0, 0)])]
    check("  ...reaching exactly the tip and root radii",
          abs(max(_radii) - _ra) < 1e-9 and abs(min(_radii) - _rf) < 1e-9,
          f"{min(_radii):.4f}..{max(_radii):.4f} vs {_rf}..{_ra}")
    check("  ...with an area between the root and tip circles",
          math.pi * _rf ** 2 < _shoelace(_pts) < math.pi * _ra ** 2)
check("teeth that would come to a point are refused, not built",
      _outline(2.0, 10, 20.0, 1.9, 0.0, 0.0, 0.0)[0] is None)


def _meshes(z1, z2, theta, turn1, phase1=5.0, flip=False, shift=0.0):
    """Do two gears built as `spur_gear` builds them share any area?

    Point-in-polygon both ways over every vertex: a collision puts some tooth
    vertex inside the other outline. The second gear is turned OPPOSITE to the
    first by the tooth ratio — or the SAME way when *flip* — which is the
    physics the motion link must reproduce.
    """
    m, a = 2.0, 2.0 * (z1 + z2) / 2.0
    c2 = (a * math.cos(math.radians(theta)), a * math.sin(math.radians(theta)))
    ph2 = _mesh_phase(theta, phase1, z1, z2) + shift
    turn2 = (1 if flip else -1) * turn1 * z1 / z2
    g1 = _outline(m, z1, 20.0, 0.15, phase1 + turn1, 0.0, 0.0)[0]
    g2 = _outline(m, z2, 20.0, 0.15, ph2 + turn2, c2[0], c2[1])[0]
    return not (any(_inside(p, g2) for p in g1)
                or any(_inside(p, g1) for p in g2))


_turns = (0.0, 2.0, 4.5, 7.0, 9.0, 13.0, 31.0)
for _z1, _z2, _th in ((20, 30, 0.0), (30, 15, 60.0), (17, 23, 137.0),
                      (12, 40, -80.0)):
    check(f"{_z1}:{_z2} at {_th} deg meshes clear through a turn",
          all(_meshes(_z1, _z2, _th, t) for t in _turns),
          [t for t in _turns if not _meshes(_z1, _z2, _th, t)])
    # THE DISCRIMINATING HALF: the same pair half a tooth out of phase, and the
    # same pair turned the wrong way, must collide — or `_meshes` is blind and
    # the passes above say nothing.
    check("  ...and collides half a tooth out of phase",
          not _meshes(_z1, _z2, _th, 0.0, shift=180.0 / _z2))
    check("  ...and collides turned the SAME way",
          not all(_meshes(_z1, _z2, _th, t, flip=True) for t in _turns))

section("spur_gear refuses what cannot be a gear before touching Fusion")


def _gear_refusal(**extra):
    args = {"body_name": "G", "module_mm": 2, "teeth": 20, "thickness_mm": 6}
    args.update(extra)
    try:
        exec(fusion_actions.render(fusion_actions.get("spur_gear"), args),
             {"math": math, "root": None})
    except ValueError as exc:
        return str(exc)
    except Exception as exc:          # reached Fusion: nothing was refused
        return f"REACHED FUSION: {type(exc).__name__}"
    return "NO REFUSAL"


check("a fractional tooth count is refused",
      "whole number" in _gear_refusal(teeth=20.5))
check("  ...and too few teeth", "10 to 200" in _gear_refusal(teeth=8))
check("a pressure angle nobody meshes with is refused",
      "14.5-25" in _gear_refusal(pressure_angle_deg=30))
check("backlash past a quarter module is refused",
      "quarter of the module" in _gear_refusal(backlash_mm=0.8))
check("  ...and a sound gear gets as far as Fusion",
      _gear_refusal().startswith("REACHED FUSION"))

section("the gear train's gate check")
_train = ["1. [extrude_rectangle] 'Plate' 150 x 130 x 4",
          "2. [spur_gear] 'G1' 20 teeth, axle_into 'Plate'",
          "3. [spur_gear] 'G2' 30 teeth, mesh_with 'G1'",
          "4. [spur_gear] 'G3' 15 teeth, mesh_with 'G2'",
          "5. [make_component] 'Frame' grounded",
          "6. [make_component] 'Gear1'", "7. [make_component] 'Gear2'",
          "8. [make_component] 'Gear3'",
          "9. [joint] 'J1' revolute at_gear 'G1'",
          "10. [joint] 'J2' revolute at_gear 'G2'",
          "11. [joint] 'J3' revolute at_gear 'G3'",
          "12. [motion_link] 'Mesh12' J1 to J2",
          "13. [motion_link] 'Mesh23' J2 to J3"]
check("a complete COMPOSED train carries only the [gear_train] pointer", [
    f.text[:38] for f in design_checks._gear_train_findings({"steps": _train})]
    == ["steps 2-4 compose a gear train by hand"],
    [f.text[:60] for f in design_checks._gear_train_findings({"steps": _train})])

# 20260923_185027: fifteen composed gear plans on record, each with a
# different piece wrong, and the counts below taught each planner to compose
# MORE. A train on one frame is ONE [gear_train] step.
_ct = design_checks._gear_train_findings({"steps": _train})
check("a train composed on one frame is BLOCKED toward [gear_train]",
      _ct and _ct[0].blocking and "ONE [gear_train] step" in _ct[0].text
      and "'Plate'" in _ct[0].text, [f.text[:80] for f in _ct])
check("  ...and so is one whose gears are linked but not mesh_with'd", any(
    "compose a gear train" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace("mesh_with", "at") for ln in _train]})))
check("  ...'axle_into the plate' names the plate, not 'the'", any(
    "axled into 'plate'" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace("axle_into 'Plate'", "axle_into the plate")
                   for ln in _train]})))
check("  ...and 'axle fused into' is read as axle_into — 20260923_190310", any(
    "axled into 'BasePlate'" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace("axle_into 'Plate'", "axle fused into 'BasePlate'")
                   for ln in _train]})))
check("  ...a gear_train note never says frame_body is only for a fixed plate",
      "only for a plate whose size the brief fixes"
      not in fusion_actions.get("gear_train").planner_note
      and "never a reason to compose" in fusion_actions.get("gear_train").planner_note)
check("  ...but gears axled into two different frames are silent", not any(
    "compose a gear train" in f.text for f in design_checks._gear_train_findings(
        {"steps": _train[:1] + [
            "2. [spur_gear] 'G1' 20 teeth, axle_into 'Plate'",
            "3. [spur_gear] 'G2' 30 teeth, mesh_with 'G1', axle_into 'Arm'"]})))
check("  ...and so are gears that neither mesh nor link", not any(
    "compose a gear train" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace("mesh_with", "at") for ln in _train[:5]]})))
check("  ...and a plan with the [gear_train] step itself", not any(
    "compose a gear train" in f.text for f in design_checks._gear_train_findings(
        {"steps": _train + ["14. [gear_train] teeth 20,30,15"]})))
check("  ...and it reaches check_plan as a blocking finding", any(
    f.blocking and "compose a gear train" in f.text
    for f in design_checks.check_plan({"steps": _train})))
check("  ...and is not taken for a lid with nothing to turn on",
      not design_checks._pivot_findings({"steps": _train}),
      "a gear turns on the axle spur_gear builds")
check("a missing link is reported", any(
    "ties 1 [motion_link]" in f.text
    for f in design_checks._gear_train_findings({"steps": _train[:12]})))
check("  ...and a step that only CITES one does not count as one", any(
    "ties 1 [motion_link]" in f.text for f in
    design_checks._gear_train_findings({"steps": _train[:12] + [
        "13. [joint_limit] 'J1' (no [motion_link] needed here)"]})))
check("a gear with no joint is reported", any(
    "states 2 [joint]" in f.text for f in design_checks._gear_train_findings(
        {"steps": _train[:10] + _train[11:]})))
check("a link before its joints is reported", any(
    "before two [joint]" in f.text for f in design_checks._gear_train_findings(
        {"steps": _train[:9] + [_train[11]] + _train[9:11] + [_train[12]]})))
_hand = [ln.replace("mesh_with 'G1'", "at (50, 0)") for ln in _train]
check("a linked gear placed by hand is BLOCKED", any(
    f.blocking and "without mesh_with" in f.text
    for f in design_checks._gear_train_findings({"steps": _hand})))
check("  ...but not when nothing links the gears",
      not any("without mesh_with" in f.text
              for f in design_checks._gear_train_findings(
                  {"steps": [ln for ln in _hand if "motion_link" not in ln]})))
check("a train whose frame is not grounded is noted", any(
    "grounds a part" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace(" grounded", "") for ln in _train]})))
check("one gear alone is silent", not design_checks._gear_train_findings(
    {"steps": _train[:2]}))
check("a gear train's loose gears are not blocked mid-build", not [
    f for f in design_checks._body_count_findings(
        [{"name": n} for n in ("Plate", "G1", "G2", "G3")],
        {"steps": [ln.replace("'Frame'", "Frame") for ln in _train]}, {})
    if f.blocking], "the gears are filed as parts after they are all built")
check("the check is WIRED into check_plan", any(
    "motion_link" in f.text for f in design_checks.check_plan(
        {"steps": _train[:12]})))


section("a spec that lists gears gets [spur_gear] steps — 20260923_135157")
# The first live gear train: the spec listed three gears, the plan revolved
# three plain cylinders and JOINED them into the plate, and the gate passed it.
_gear_spec = {"features": [{"type": "gear", "teeth": 20, "module_mm": 1.5},
                           {"type": "gear", "teeth": 20, "module_mm": 1.5},
                           {"type": "gear", "teeth": 20, "module_mm": 1.5},
                           {"type": "hole", "diameter_mm": 4.2}]}
_disc_plan = {"steps": [
    "1. [extrude_rectangle] Plate 110 x 40 x 5 -> 'Plate'",
    "2. [revolve_profile] a gear of radius 15 at x -30 -> 'Gear1'",
    "3. [combine] Join 'Gear1' into 'Plate'",
    "4. [hole] axle clearance holes, clearance 0.35 per side"]}
_found = design_checks._gear_feature_findings(_disc_plan, _gear_spec)
check("gears built as discs are BLOCKED", _found and _found[0].blocking
      and "lists 3 gear(s) and the plan builds 0" in _found[0].text,
      [f.text[:80] for f in _found])
check("  ...and so is a plan one gear short", design_checks._gear_feature_findings(
    {"steps": _train[:3]}, _gear_spec))
check("  ...while three [spur_gear] steps are silent",
      not design_checks._gear_feature_findings({"steps": _train}, _gear_spec))
check("  ...and a spec with no gear feature is silent",
      not design_checks._gear_feature_findings(
          _disc_plan, {"features": [{"type": "hole"}, {"type": "gearbox mount"}]}))
check("  ...and a step that only CITES [spur_gear] is not one", design_checks.
      _gear_feature_findings({"steps": [
          "1. [revolve_profile] a disc, not a [spur_gear]"] * 3}, _gear_spec))
check("the gear count is WIRED into check_plan", any(
    "[spur_gear]" in f.text and f.blocking
    for f in design_checks.check_plan(_disc_plan, _gear_spec)))


section("the spec is checked against the brief — 20260923_182347")
# The brief said three meshing spur gears; requirementsAgent listed FOUR gear
# features and a 148 x 12 mm plate under gears up to 63 mm across. The gate then
# BLOCKED the planner for building the three the user asked for, and the
# reviewer told it to shrink its correctly sized plate to 12 mm.
_BRIEF7 = ("Design a gear train of three meshing spur gears on a base plate, "
           "so that turning the first gear turns the other two.")
check("the brief's own count is read", design_checks.brief_gear_count(_BRIEF7) == 3)
check("  ...and a digit count", design_checks.brief_gear_count("make 4 gears") == 4)
check("  ...but a tooth count is not a gear count",
      design_checks.brief_gear_count("a 20 teeth gear on a 2 mm module gear") is None)
check("  ...and two different counts are no count",
      design_checks.brief_gear_count("two gears and three gears") is None)
check("  ...even with no 'and' between them to stop the adjectives",
      design_checks.brief_gear_count("two gears driving four gears") is None)
_spec7 = {"part": "Base plate with three meshing spur gears in a line",
          "dimensions_mm": {"length": 148, "width": 12, "thickness": 4},
          "features": [{"type": "gear", "teeth": t, "module_mm": 1.5}
                       for t in (20, 30, 30, 40)]}
_sf = design_checks.spec_findings(_spec7, _BRIEF7)
check("run 7's spec is refused on both counts, blocking",
      len(_sf) == 2 and all(f.blocking for f in _sf)
      and "asks for 3 gear(s)" in _sf[0].text and "12 mm across" in _sf[1].text,
      [f.text[:70] for f in _sf])
check("  ...the plate finding names the tip circle it must span",
      "63 mm" in _sf[1].text)
_good7 = {"part": "Gear train on a base plate",
          "dimensions_mm": {"length": 160, "width": 75, "thickness": 4},
          "features": [{"type": "gear", "teeth": t, "module_mm": 1.5}
                       for t in (20, 30, 40)]}
check("  ...a spec that agrees with the brief and spans its gears is silent",
      not design_checks.spec_findings(_good7, _BRIEF7))
check("  ...a plate just wider than the biggest tip circle is silent",
      not design_checks.spec_findings(
          dict(_good7, dimensions_mm={"length": 160, "width": 63.5}), _BRIEF7))
check("  ...a gear spec with no frame word is silent on the plate",
      not design_checks.spec_findings(
          {"part": "a spur gear", "dimensions_mm": {"length": 5, "width": 5},
           "features": [{"type": "gear", "teeth": 40, "module_mm": 2}]}, "a gear"))
check("  ...and a spec with no gears says nothing",
      not design_checks.spec_findings(
          {"part": "a plate", "dimensions_mm": {"length": 5, "width": 5},
           "features": []}, "three holes in a plate"))
_w8 = {"part": "Base plate with three meshing spur gears",
       "dimensions_mm": {"length": 134, "width": 20, "thickness": 4},
       "features": [{"type": "gear", "teeth": t, "module_mm": 2} for t in (15, 30, 15)],
       "assumptions": ["plate width (Y dimension) assumed 20 mm to accommodate "
                       "gear face width and clearance"]}
_wf = design_checks.widen_frame(_w8, _BRIEF7)
check("20260923_185027's respec (20 mm under a 64 mm gear) is widened, not refused",
      _wf and _wf[0]["dimensions_mm"] == {"length": 134, "width": 74.0, "thickness": 4},
      _wf and _wf[0]["dimensions_mm"])
check("  ...the correction is written into the spec's assumptions",
      _wf and "raised to 74 mm" in _wf[0]["assumptions"][-1] and _wf[1] in _wf[0]["assumptions"])
check("  ...the original spec is not mutated", _w8["dimensions_mm"]["width"] == 20)
check("  ...and the widened spec passes the check it failed",
      not design_checks.spec_findings(_wf[0], _BRIEF7))
check("  ...but a size the USER gave is theirs, and is left alone",
      design_checks.widen_frame(_w8, "three gears on a 134 x 20 mm plate") is None)
check("  ...and a frame already wide enough is left alone",
      design_checks.widen_frame(_good7, _BRIEF7) is None)
check("  ...and so is a gear spec with no frame",
      design_checks.widen_frame(dict(_w8, part="three gears"), "three gears") is None)
_three = [s for s in _train if "[spur_gear]" in s]
check("the gate takes the USER's count over the spec's list",
      not design_checks._gear_feature_findings(
          {"steps": _train}, _spec7, "three meshing spur gears"),
      "the planner built what the user asked for and was blocked for it")
check("  ...and still blocks a plan short of the user's count",
      design_checks._gear_feature_findings(
          {"steps": _train[:3]}, _spec7, "three meshing spur gears"))
check("  ...and check_plan passes the brief through", not any(
    "gear(s)" in f.text for f in design_checks.check_plan(
        {"steps": _train}, _spec7, brief=_BRIEF7)))

import json as _json7                                    # noqa: E402
import pipeline as _pl7                                  # noqa: E402
_bad_spec = {"thought": "s", "tool": "requirements", "spec": _spec7}
_good_spec = {"thought": "s", "tool": "requirements", "spec": _good7}


def _req_script(replies):
    seen = []

    def _decide(agent, prompt, image_path=None, status=""):
        seen.append(prompt)
        reply = replies[min(len(seen) - 1, len(replies) - 1)]
        return _pl7.parse_agent_output(_json7.dumps(reply), agent)
    return _decide, seen


_saved_gad = _pl7.get_agent_decision
try:
    _pl7.get_agent_decision, _seen7 = _req_script([_bad_spec, _good_spec])
    _ctx7 = _pl7.PipelineContext(brief=_BRIEF7)
    _pl7.stage_requirements(_ctx7)
    check("the REAL requirements stage hands a provably wrong spec back once",
          len(_seen7) == 2 and _ctx7.requirements == _good7, len(_seen7))
    check("  ...and the second prompt carries the findings",
          "THE HARNESS CHECKED YOUR LAST SPEC" in _seen7[1]
          and "asks for 3 gear(s)" in _seen7[1]
          and "THE HARNESS CHECKED" not in _seen7[0])
    _pl7.get_agent_decision, _seen7 = _req_script([_bad_spec])
    _ctx7 = _pl7.PipelineContext(brief=_BRIEF7)
    _pl7.stage_requirements(_ctx7)
    check("  ...once: a second miss goes on to the gate rather than looping",
          len(_seen7) == 1 + _pl7.MAX_SPEC_REVISIONS, len(_seen7))
    check("  ...and the plate it could not get fixed is widened by the harness",
          _ctx7.requirements["dimensions_mm"]["width"] == 73.0
          and "raised to 73 mm by the harness" in _ctx7.requirements["assumptions"][-1],
          _ctx7.requirements["dimensions_mm"])
    _pl7.get_agent_decision, _seen7 = _req_script([_good_spec])
    _pl7.stage_requirements(_pl7.PipelineContext(brief=_BRIEF7))
    check("  ...and a good spec costs no extra call", len(_seen7) == 1)
finally:
    _pl7.get_agent_decision = _saved_gad

import pipeline as _pl                                  # noqa: E402
check("a plan whose steps arrive as objects gets its markers back",
      _pl._step_strings([{"text": "2. Extrude a plate", "tool": "extrude_rectangle"},
                         "3. [hole] x"])
      == ["2. [extrude_rectangle] Extrude a plate", "3. [hole] x"])
check("  ...and a marker the text already carries is not doubled",
      _pl._step_strings([{"text": "4. [combine] y", "tool": "combine"}])
      == ["4. [combine] y"])
check("  ...and stage_plan runs every plan through it",
      "_step_strings(decision[\"steps\"])" in (ROOT / "pipeline.py").read_text())
check("a size spelled out with its unit is a number",
      design_checks._HAS_NUMBER.search("Ten\u202fmm end margins"))
check("  ...and a counting word without one is not",
      not design_checks._HAS_NUMBER.search("one considered detail"))


section("the state the inspector reads about an assembly — 20260923_140617")
_pt = llm.format_state_for_prompt({"sketches": [
    {"name": "J1 point", "plane": "XY", "profile_count": 0, "curve_count": 0,
     "open_ends": 0}]})
check("a joint's point-only sketch is not called broken",
      "enclose nothing" not in _pt, _pt)
check("  ...while a sketch of closed CURVES with no profile still is",
      "enclose nothing" in llm.format_state_for_prompt({"sketches": [
          {"name": "S", "plane": "XY", "profile_count": 0, "curve_count": 4,
           "open_ends": 0}]}))
_float = llm.format_state_for_prompt({"components": [
    {"name": "Frame:1", "body_count": 1, "is_grounded": False},
    {"name": "Gear1:1", "body_count": 1, "is_grounded": False}]})
check("an assembly with nothing grounded says it floats",
      "NO PART IS GROUNDED" in _float, _float)
check("  ...but not when one part is grounded",
      "NO PART IS GROUNDED" not in llm.format_state_for_prompt(
          {"components": [{"name": "Frame:1", "is_grounded": True},
                          {"name": "Gear1:1", "is_grounded": False}]}))
check("  ...nor when the bridge cannot say",
      "NO PART IS GROUNDED" not in llm.format_state_for_prompt(
          {"components": [{"name": "Frame:1"}, {"name": "Gear1:1"}]}))
check("a motion link states its values with their unit, not in radians",
      'createByString(f"{_v1:.10g} {k1[2]}")' in _safe_render("motion_link"))


section("motion_link: a stuck JOINT is not a broken LINK — 20260923_190310")
# Its rebuild jointed a gear that would not turn at all: set to 0.1745 the
# joint read back 0.0, with or without a link. The drive check then said
# "the link does not carry the motion", and the builder resent the link four
# times. The template is EXECUTED here, on explicit values so no gear stub is
# needed: joints whose value a link carries (or not), and one that ignores
# being driven.


class _MLMotion:
    jointType = 1

    def __init__(self, root, name, stuck):
        self._root, self._name, self._stuck, self._v = root, name, stuck, 0.0

    @property
    def rotationValue(self):
        return self._v

    @rotationValue.setter
    def rotationValue(self, v):
        if self._stuck:
            return
        self._v = v
        for ln in self._root._links:
            if ln.j1 is self and ln.carries:
                ln.j2._v = v * ln.ratio * (-1 if ln.isReversed else 1)


class _MLGearBody:
    """A gear body carrying one stamp group per level, as spur_gear and
    stack_gear write them."""

    def __init__(self, name, levels):
        self.name = name
        groups = {}
        for i, lv in enumerate(levels):
            grp = "athena_gear" if i == 0 else f"athena_gear_{i + 1}"
            for key, val in lv.items():
                groups[(grp, key)] = types.SimpleNamespace(value=repr(val))
        self.attributes = types.SimpleNamespace(
            itemByName=lambda g, k: groups.get((g, k)))


def _ml_level(teeth, cx, z_lo, module=2.0):
    return {"module": module, "teeth": teeth, "cx": cx, "cy": 0.0,
            "phase_deg": 0.0, "pressure_angle_deg": 20.0, "z_lo": z_lo,
            "z_hi": z_lo + 6.0}


class _MLJoint:
    def __init__(self, root, name, stuck=False, gear=None):
        self.name = name
        self.jointMotion = _MLMotion(root, name, stuck)
        self.occurrenceOne = self.occurrenceTwo = None
        if gear is not None:
            self.occurrenceOne = types.SimpleNamespace(bRepBodies=[gear])
            self.occurrenceTwo = types.SimpleNamespace(bRepBodies=[])


class _MLLinks:
    def __init__(self, root):
        self._root = root

    @property
    def count(self):
        return len(self._root._links)

    def itemByName(self, n):
        return None

    def createInput(self, j1, j2):
        return types.SimpleNamespace(j1=j1.jointMotion, j2=j2.jointMotion)

    def add(self, inp):
        v1 = float(inp.valueOne.split()[0])
        v2 = float(inp.valueTwo.split()[0])
        ln = types.SimpleNamespace(j1=inp.j1, j2=inp.j2, ratio=v2 / v1,
                                   isReversed=inp.isReversed, name="",
                                   carries=self._root._carries)
        self._root._links.append(ln)
        return ln


def _ml_run(stuck=False, carries=True, gears=None, values=True):
    root = types.SimpleNamespace(_links=[], _carries=carries)
    g1, g2 = gears if gears else (None, None)
    root.joints = [_MLJoint(root, "J1", stuck, g1), _MLJoint(root, "J2", False, g2)]
    root.motionLinks = _MLLinks(root)
    root.allOccurrences = []
    root.bRepBodies = []
    adsk_ = types.SimpleNamespace(
        fusion=types.SimpleNamespace(
            JointMotionTypes=types.SimpleNamespace(
                RevoluteJointRotateMotionType=1, SliderJointSlideMotionType=2),
            TemporaryBRepManager=types.SimpleNamespace(get=lambda: adsk_tbm),
            BooleanTypes=types.SimpleNamespace(IntersectionBooleanType=1)),
        core=types.SimpleNamespace(ValueInput=types.SimpleNamespace(
            createByString=lambda s: s)))
    args = {"link_name": "L", "joint_one": "J1", "joint_two": "J2"}
    if values:
        args.update(value_one=360, value_two=180)
    src = fusion_actions.render(fusion_actions.get("motion_link"), args)
    _tmp = types.SimpleNamespace(volume=0.0)
    adsk_tbm = types.SimpleNamespace(
        copy=lambda b: types.SimpleNamespace(volume=0.0),
        booleanOperation=lambda a, b, op: None)
    out = []
    try:
        exec(compile(src, "<motion_link>", "exec"),
             {"root": root, "adsk": adsk_, "math": math,
              "print": lambda *a: out.append(" ".join(map(str, a)))})
    except ValueError as exc:
        return "RAISED " + str(exc)
    return " ".join(out)


_ok = _ml_run()
check("a link that carries the motion is added and passes its drive check",
      "motion link 'L'" in _ok, _ok)
_stuck = _ml_run(stuck=True)
check("a joint that ignores being driven is reported as a STUCK JOINT",
      "did not turn when driven" in _stuck and "JOINT is stuck" in _stuck,
      _stuck)
check("  ...never as a link that does not carry the motion",
      "does not carry the motion" not in _stuck, _stuck)
# A DOUBLE GEAR MESHES ON ONE LEVEL. The link reads every level on each joint
# and ties the pair that shares a height at m(z1 + z2)/2 — here the 15-tooth
# pinion on J1 and the double's LOWER 40-tooth wheel, 55 mm apart — so the
# ratio is 15/40, not the upper level's 15/15.
_dbl_ok = _ml_run(values=False, gears=(
    _MLGearBody("P", [_ml_level(15, 0.0, 4.5)]),
    _MLGearBody("D", [_ml_level(40, 55.0, 4.5), _ml_level(15, 55.0, 12.0)])))
check("a link to a double gear ties the level at the pinion's height",
      "'J2' 135 deg" in _dbl_ok, _dbl_ok)
_dbl_up = _ml_run(values=False, gears=(
    _MLGearBody("P", [_ml_level(15, 0.0, 12.0)]),
    _MLGearBody("D", [_ml_level(40, 30.0, 4.5), _ml_level(15, 30.0, 12.0)])))
check("  ...and the UPPER level when that is where the pinion sits",
      "'J2' 360 deg" in _dbl_up, _dbl_up)
_dbl_miss = _ml_run(values=False, gears=(
    _MLGearBody("P", [_ml_level(15, 0.0, 20.0)]),
    _MLGearBody("D", [_ml_level(40, 55.0, 4.5), _ml_level(15, 55.0, 12.0)])))
check("  ...and refuses a pinion at the right distance but no level's height",
      "do not mesh" in _dbl_miss, _dbl_miss)
_dbl_far = _ml_run(values=False, gears=(
    _MLGearBody("P", [_ml_level(15, 0.0, 4.5)]),
    _MLGearBody("D", [_ml_level(40, 70.0, 4.5), _ml_level(15, 70.0, 12.0)])))
check("  ...and a level at the right height but not the meshing distance",
      "do not mesh" in _dbl_far, _dbl_far)
_dbl_two = _ml_run(values=False, gears=(
    _MLGearBody("A", [_ml_level(40, 0.0, 4.5), _ml_level(15, 0.0, 12.0)]),
    _MLGearBody("B", [_ml_level(15, 55.0, 4.5), _ml_level(40, 55.0, 12.0)])))
check("two doubles meshing on BOTH levels are refused as locked",
      "mesh on 2 levels" in _dbl_two, _dbl_two)


def _placed(other_levels, **gear):
    """Run spur_gear's PLACEMENT check — which runs before any Fusion geometry
    is made — against one stamped gear already built; return what it said."""
    other = _MLGearBody("Wheel", other_levels)
    bodies = [other]
    root = types.SimpleNamespace(bRepBodies=_PlacedBodies(bodies),
                                 allOccurrences=[])
    src = fusion_actions.render(fusion_actions.get("spur_gear"), {
        "body_name": "Pinion", "module_mm": 2, "thickness_mm": 6, **gear})
    try:
        exec(compile(src, "<spur_gear>", "exec"),
             {"root": root, "math": math, "print": lambda *a: None})
    except ValueError as exc:
        return str(exc)
    except Exception as exc:                                  # noqa: BLE001
        return f"REACHED FUSION {type(exc).__name__}"
    return "NO REFUSAL"


class _PlacedBodies(list):
    def itemByName(self, n):
        return next((b for b in self if b.name == n), None)


# A GEAR ON ANOTHER GEAR'S AXLE AT THE SAME HEIGHT is a double gear written the
# wrong way — 20260924_144340's builder did it and was told to use mesh_with.
_same_axle = _placed([_ml_level(40, 0.0, 4.5)], teeth=15, center_x_mm=0.0,
                     center_y_mm=0.0, base_z_mm=4.5)
check("a gear on another's axle at its height is pointed at stack_gear",
      "stack_gear" in _same_axle and "mesh_with" not in _same_axle,
      _same_axle)
_beside = _placed([_ml_level(40, 0.0, 4.5)], teeth=15, center_x_mm=40.0,
                  center_y_mm=0.0, base_z_mm=4.5)
check("  ...while one merely too close still gets the mesh_with advice",
      "mesh_with" in _beside and "stack_gear" not in _beside, _beside)
_above = _placed([_ml_level(40, 0.0, 4.5)], teeth=15, center_x_mm=0.0,
                 center_y_mm=0.0, base_z_mm=12.0)
check("  ...and one on the same axle at ANOTHER height is not refused here",
      "stack_gear" not in _above and "run into" not in _above, _above)

_slip = _ml_run(carries=False)
check("a joint that turns while the link carries nothing is still the link",
      "does not carry the motion" in _slip, _slip)


section("the reviewers are told the mechanism first — 20260923_140617")
# Its inspector reported "the motion links are missing" and "the gear bodies
# were never created" about a complete train whose state listed all of them.
_mech_state = {
    "components": [{"name": "Frame:1", "is_grounded": True},
                   {"name": "Gear1:1", "is_grounded": False},
                   {"name": "Gear2:1", "is_grounded": False}],
    "joints": [{"name": "J1", "motion": "revolute",
                "occurrence_one": "Gear1:1", "occurrence_two": "Frame:1"},
               {"name": "J2", "motion": "revolute",
                "occurrence_one": "Gear2:1", "occurrence_two": "Frame:1"}],
    "motion_links": [{"name": "Mesh12", "joint_one": "J1", "joint_two": "J2",
                      "value_one": "360 deg", "value_two": "240 deg",
                      "is_reversed": True}]}
_mb = _pl._mechanism_block(_mech_state)
check("the block names every part, joint and link",
      all(t in _mb for t in ("Gear2:1", "J2", "Mesh12", "240 deg",
                             "grounded: Frame:1")), _mb)
check("  ...calls each link a MEASURED mesh", "MEASURED working mesh" in _mb)
check("  ...and says when nothing is grounded", "NONE grounded" in
      _pl._mechanism_block({**_mech_state, "components": [
          {**c, "is_grounded": False} for c in _mech_state["components"]]}))
check("a design with no joint gets no block at all",
      _pl._mechanism_block({"bodies": [{"name": "Mug"}]}) == "")


def _review_prompts(state):
    """The prompts the REAL stage_analysis and stage_critique send."""
    seen = {}
    saved = (_pl.run_stage_with_pause, _pl.review_image)

    def fake(agent, build, **kw):
        seen[agent] = build([])
        return {"pass": True, "issues": [], "fixes": []}
    _pl.run_stage_with_pause, _pl.review_image = fake, (lambda *a, **k: None)
    try:
        ctx = _pl.PipelineContext(brief="a gear train")
        ctx.state, ctx.state_text = state, "STATE"
        ctx.refresh_state = lambda: None
        ctx.plan = {"steps": [], "parameters": [], "design_intent": {}}
        _pl.stage_analysis(ctx, "geometry", lambda *a, **k: None)
        try:
            _pl.stage_critique(ctx, "geometry", ["x"], lambda *a, **k: None)
        except Exception:
            pass
    finally:
        _pl.run_stage_with_pause, _pl.review_image = saved
    return seen


_rp = _review_prompts(_mech_state)
for _agent in ("analysisAgent", "critiqueAgent"):
    _text = _rp.get(_agent, "")
    check(f"{_agent} is handed the mechanism, ahead of the state",
          "THE MECHANISM, AS MEASURED" in _text
          and _text.index("THE MECHANISM") < _text.index("CURRENT FUSION"),
          "the call site, not just the function")


# 20261011_070636: a 90 x 61 x 22 box built to plan, the base 20 tall under a
# 2 mm lid. The inspector failed it for "20.0 mm instead of the required 22.0",
# and the rebuild made the box 24. Nothing told it what the WHOLE measured.
_two = {"bodies": [
    {"name": "Base", "bounding_box_mm": {"min": [-45, -30.5, 0], "max": [45, 30.5, 20]}},
    {"name": "Lid", "bounding_box_mm": {"min": [-45, -30.5, 20], "max": [45, 30.5, 22]}}]}
_ctx_as = _pl.PipelineContext(brief="a pi case")
_ctx_as.state = _two
_ctx_as.plan = {"design_intent": {"envelope_mm": {"width": 90, "depth": 61, "height": 22}}}
_asb = _pl._assembled_size_block(_ctx_as)
check("the whole part's size is measured and set against the envelope",
      "span 90 x 61 x 22 mm" in _asb and "it MATCHES" in _asb
      and "Base 90 x 61 x 20" in _asb and "Lid 90 x 61 x 2" in _asb, _asb)
_ctx_as.plan = {"design_intent": {"envelope_mm": {"width": 90, "depth": 61, "height": 24}}}
check("  ...and says so when it does not match",
      "does not match" in _pl._assembled_size_block(_ctx_as))
_ctx_as.state = {"bodies": _two["bodies"][:1]}
check("  ...and is not said of a one-body part",
      _pl._assembled_size_block(_ctx_as) == "")

def _review_prompts_with(state, plan):
    seen = {}
    saved = (_pl.run_stage_with_pause, _pl.review_image)

    def fake(agent, build, **kw):
        seen[agent] = build([])
        return {"pass": True, "issues": [], "fixes": []}
    _pl.run_stage_with_pause, _pl.review_image = fake, (lambda *a, **k: None)
    try:
        ctx = _pl.PipelineContext(brief="a pi case")
        ctx.state, ctx.state_text = state, "STATE"
        ctx.refresh_state = lambda: None
        ctx.plan = plan
        _pl.stage_analysis(ctx, "geometry", lambda *a, **k: None)
        try:
            _pl.stage_critique(ctx, "geometry", ["x"], lambda *a, **k: None)
        except Exception:
            pass
    finally:
        _pl.run_stage_with_pause, _pl.review_image = saved
    return seen


_rp2 = _review_prompts_with(_two, {"steps": [], "parameters": [], "design_intent": {
    "envelope_mm": {"width": 90, "depth": 61, "height": 22}}})
for _agent in ("analysisAgent", "critiqueAgent"):
    check(f"{_agent} is handed the assembled size, ahead of the state",
          "ASSEMBLED SIZE" in _rp2.get(_agent, "")
          and _rp2[_agent].index("ASSEMBLED SIZE") < _rp2[_agent].index("CURRENT FUSION"))


section("a lid and a pin are not the box with no base — 20261002_071405")
# Its inspector failed a hinged box on D6, "no flat base (base 0 mm2)", about
# a state where the box measured 4578.56 mm2 and only the lid and the pin
# read 0 — neither of which is meant to stand.
def _bb(z0, z1):
    return {"min": [0, 0, z0], "max": [80, 60, z1]}


_stance_state = {"bodies": [
    {"name": "Box", "base_footprint_mm2": 4578.56, "bounding_box_mm": _bb(0, 43)},
    {"name": "Lid", "base_footprint_mm2": 0.0, "bounding_box_mm": _bb(38, 47)},
    {"name": "HingePin", "base_footprint_mm2": 0.0,
     "bounding_box_mm": _bb(41, 45)}]}
_sl = _pl._stance_lines(_stance_state)
check("a box beside a lid and a pin names the box as what stands",
      _sl and "Stands on its base: Box (4579 mm2)" in _sl[0], _sl)
check("  ...and names the lid and the pin as not judged for standing",
      len(_sl) == 2 and "Lid, HingePin" in _sl[1], _sl)
check("a lone body with no base is left to the D6 check",
      _pl._stance_lines({"bodies": [_stance_state["bodies"][1]]}) == [])
check("bodies that all stand need no stance lines",
      _pl._stance_lines({"bodies": [_stance_state["bodies"][0],
                                    {**_stance_state["bodies"][0],
                                     "name": "Box2"}]}) == [])
check("a footprint that could not be read is not counted as zero",
      _pl._stance_lines({"bodies": [_stance_state["bodies"][0],
                                    {"name": "Lid"}]}) == [])
_smb = _pl._mechanism_block(_stance_state)
check("with no joint, the block still says what stands",
      "WHAT STANDS, AS MEASURED" in _smb and "Stands on its base: Box" in _smb,
      _smb)
_hinged = {**_stance_state,
           "components": [{"name": "BoxPart:1", "is_grounded": True},
                          {"name": "LidPart:1", "is_grounded": False}],
           "joints": [{"name": "Hinge", "motion": "revolute",
                       "occurrence_one": "LidPart:1",
                       "occurrence_two": "BoxPart:1"}]}
_hmb = _pl._mechanism_block(_hinged)
check("a filed assembly is named as one, so a mug's band is not applied",
      "ASSEMBLY of 2 parts" in _hmb and "does not apply" in _hmb, _hmb)
check("  ...and still says what stands",
      "Stands on its base: Box" in _hmb, _hmb)
check("one part jointed to nothing else is not called an assembly",
      "ASSEMBLY of" not in _pl._mechanism_block(
          {**_hinged, "components": _hinged["components"][:1]}))
_srp = _review_prompts(_stance_state)
for _agent in ("analysisAgent", "critiqueAgent"):
    _text = _srp.get(_agent, "")
    check(f"{_agent} is told what stands, ahead of the state",
          "WHAT STANDS" in _text
          and _text.index("WHAT STANDS") < _text.index("CURRENT FUSION"),
          "the call site, not just the function")

# The state text keeps saying NO FLAT BASE with nothing grounded, on purpose:
# a cone beside a mug must still be flagged (test_design_gate,
# test_defect_evidence). The correction for a lid or a pin lives in the
# reviewer's own block above, which names what stands.
_fs = llm.format_state_for_prompt(_stance_state)
check("the state itself is unchanged: an ungrounded lid still reads NO FLAT BASE",
      "NO FLAT BASE" in _fs, _fs)


section("a gear stays a gear — 20260923_155029")
# The reviewer asked to fuse the axle; the builder combined Gear1 INTO the
# plate, and a gear fused to its frame cannot turn.
_sk = [{"name": "Gear1 gear outline"}, {"name": "Gear2 gear outline"}]
_eaten = design_checks._consumed_gear_findings(
    {"bodies": [{"name": "BasePlate"}, {"name": "Gear2"}], "sketches": _sk})
check("a built gear joined into another body is BLOCKED",
      _eaten and _eaten[0].blocking and "['Gear1']" in _eaten[0].text,
      [f.text[:80] for f in _eaten])
check("  ...silent while every gear is still its own body",
      not design_checks._consumed_gear_findings(
          {"bodies": [{"name": "Gear1"}, {"name": "Gear2"}], "sketches": _sk}))
check("  ...silent with no gear built at all",
      not design_checks._consumed_gear_findings(
          {"bodies": [], "sketches": [{"name": "Sketch1"}]}))
check("  ...and WIRED into check_geometry", any(
    "fused to anything cannot turn" in f.text for f in design_checks.
    check_geometry({"steps": []}, {"bodies": [{"name": "BasePlate"}],
                                   "sketches": _sk})))
check("spur_gear names its sketch the way the check reads it",
      '" gear outline"' in _safe_render("spur_gear"))

_drill = ["1. [extrude_rectangle] 'Plate'",
          "2. [hole] Cut a clearance hole for gear1 axle through the plate",
          "3. [spur_gear] 'G1' axle_into 'Plate'",
          "4. [spur_gear] 'G2' mesh_with 'G1', axle_into 'Plate'"]
check("an axle hole under a gear that builds its own axle is BLOCKED", any(
    f.blocking and "axle holes" in f.text
    for f in design_checks._gear_train_findings({"steps": _drill})))
check("  ...but a mounting hole is not", not any(
    "axle holes" in f.text for f in design_checks._gear_train_findings(
        {"steps": [_drill[0], "2. [hole] M4 mounting holes in the corners"]
         + _drill[2:]})))
check("  ...nor an axle hole when the gears do not use axle_into", not any(
    "axle holes" in f.text for f in design_checks._gear_train_findings(
        {"steps": [ln.replace("axle_into 'Plate'", "bore 5") for ln in _drill]})))


class _GAttr:
    def __init__(self, v):
        self.value = v


class _GAttrs:
    def __init__(self, gear):
        self.gear = gear

    def itemByName(self, group, key):
        return _GAttr("1.0") if self.gear else None


class _GBody:
    def __init__(self, name, gear):
        self.name, self.attributes, self.nativeObject = name, _GAttrs(gear), None


class _GBodies:
    def __init__(self, bodies):
        self.bodies = {b.name: b for b in bodies}

    def itemByName(self, n):
        return self.bodies.get(n)


def _combine(target_gear, tool_gear):
    root = types.SimpleNamespace(bRepBodies=_GBodies(
        [_GBody("T", target_gear), _GBody("K", tool_gear)]))
    code = fusion_actions.render(fusion_actions.get("combine"), {
        "target_body": "T", "tool_body": "K", "operation": "join"})
    try:
        exec(code, {"root": root, "adsk": None, "math": math})
    except ValueError as exc:
        return str(exc)
    except Exception as exc:
        return f"REACHED FUSION {type(exc).__name__}"
    return "NO REFUSAL"


check("combine refuses to join a gear into a plate",
      "never turn" in _combine(False, True))
check("  ...but joins a plate's boss (or a crank) into a gear",
      _combine(True, False).startswith("REACHED FUSION"))
# A gear into a gear was allowed while it was the only way to make a compound
# gear. [stack_gear] makes one now with both levels stamped, and a join keeps
# only the target's stamps — 20260924_140329's plan joined a whole train.
check("  ...and refuses a gear into a gear, pointing at stack_gear",
      "stack_gear" in _combine(True, True))


section("a moving gear keeps a running clearance to its frame")
# The user's report on the first live train: the plate's top touched the
# gears' undersides. The measurement and the lift run in Fusion (proved by
# fusion_selftest's gear train, stated flush and required to run clear);
# what is pinned here is that the template carries both halves.
_sg = fusion_actions.get("spur_gear")
check("the running clearance defaults to a free-running gap",
      _sg.slot("running_clearance_mm").default == 0.5)
_sg_code = _safe_render("spur_gear")
check("  ...the frame is measured under the whole tip circle",
      "createCylinderOrCone" in _sg_code and "IntersectionBooleanType" in _sg_code)
check("  ...a flush gear is lifted, a buried one refused",
      "LIFTED" in _sg_code and "buried in its frame" in _sg_code)
check("  ...and the gap is proved by shifting a copy down and touching nothing",
      "_tb.transform(_low, _shift)" in _sg_code)


section("gear_train — the whole mechanism in one step")
_gt = fusion_actions._expand_gear_train({
    "teeth": "20,30,15", "module_mm": 2.0, "thickness_mm": 6.0,
    "angles_deg": "0,60", "bore_dia_mm": 5.7, "center_x_mm": 10.0,
    "center_y_mm": -5.0, "frame_body": None, "frame_thickness_mm": 4.0,
    "base_z_mm": None, "running_clearance_mm": 0.5, "name_prefix": "Cog"})
_ids = [a for a, _ in _gt]
check("it expands to plate, gears, parts, joints and links, in that order",
      _ids == ["extrude_rectangle"] + ["spur_gear"] * 3
      + ["make_component"] * 4 + ["joint"] * 3 + ["motion_link"] * 2, _ids)
_plate = _gt[0][1]
_x0 = _plate["center_x_mm"] - _plate["length_mm"] / 2
_x1 = _plate["center_x_mm"] + _plate["length_mm"] / 2
_y0 = _plate["center_y_mm"] - _plate["width_mm"] / 2
_y1 = _plate["center_y_mm"] + _plate["width_mm"] / 2
# centres the macro implies: 10,-5 then +50 along 0 deg, then +45 at 60 deg
_cs = [(10.0, -5.0), (60.0, -5.0),
       (60.0 + 45 * math.cos(math.radians(60)),
        -5.0 + 45 * math.sin(math.radians(60)))]
_tips = [22.0, 32.0, 17.0]
check("the plate covers every gear's tip circle", all(
    _x0 <= cx - r and cx + r <= _x1 and _y0 <= cy - r and cy + r <= _y1
    for (cx, cy), r in zip(_cs, _tips)), (_x0, _x1, _y0, _y1))
check("  ...the gears stand their running clearance above its top",
      all(a["base_z_mm"] == 4.5 for i, a in _gt if i == "spur_gear"))
check("every later gear meshes with the one before, at the stated angle",
      [(a.get("mesh_with"), a.get("mesh_angle_deg")) for i, a in _gt
       if i == "spur_gear"][1:] == [("Cog1", 0.0), ("Cog2", 60.0)])
check("the plate is grounded and each gear is jointed at_gear",
      _gt[4][1]["grounded"] == "yes" and all(
          a["at_gear"] == a["component_one"] and a["motion"] == "revolute"
          for i, a in _gt if i == "joint"))
check("each meshing pair is linked, joint to joint",
      [(a["joint_one"], a["joint_two"]) for i, a in _gt if i == "motion_link"]
      == [("Cog1 axle", "Cog2 axle"), ("Cog2 axle", "Cog3 axle")])


def _gt_refusal(**over):
    args = {"teeth": "20,30,20", "module_mm": 2}
    args.update(over)
    try:
        fusion_actions.render(fusion_actions.get("gear_train"), args)
    except fusion_actions.ActionError as exc:
        return str(exc)
    return "RENDERED"


check("a train that folds back onto itself is refused before Fusion",
      "fold back" in _gt_refusal(angles_deg="0,180"))
check("  ...and so is a wrong count of angles",
      "take 2 angles" in _gt_refusal(angles_deg="0"))
check("  ...and a fractional or tiny tooth count",
      "whole numbers" in _gt_refusal(teeth="20,7"))
check("  ...while a sound train renders", _gt_refusal() == "RENDERED")
check("an existing frame needs its top stated",
      "base_z_mm" in _gt_refusal(frame_body="Plate"))
check("the rendered script is every piece's own template, in one request",
      _safe_render("gear_train").count("── gear_train") == 13)
check("a plan with a [gear_train] step has built the spec's gears",
      not design_checks._gear_feature_findings(
          {"steps": ["1. [gear_train] teeth 20,30,40, module 2"]}, _gear_spec))
check("  ...and needs no joint or link steps of its own",
      not design_checks._gear_train_findings(
          {"steps": ["1. [gear_train] teeth 20,30,40, module 2"]}))


section("double gears: a compound train that climbs a level per double")
# Two gears fixed on one axle, written lower/upper. With only TWO levels a
# chain of doubles puts each pair's OTHER gears at their own meshing distance
# — 40/15 then 40/15 is 55 mm apart on both levels — so the pair meshes twice
# and locks. So a double is driven through its lower gear and drives the next
# one level UP, and neighbours share exactly one level. Built and driven live
# on 2705.1.15: 15, 40/15, 40/15, 40/15, 40 zig-zagged 60/-60, every shaft at
# the exact compound ratio to 200 deg, no two parts touching.
_dbl = fusion_actions._expand_gear_train({
    "teeth": "15, 40/15, 40/15, 40", "module_mm": 2.0, "thickness_mm": 6.0,
    "angles_deg": "60,-60,60", "bore_dia_mm": 5.7, "center_x_mm": 0.0,
    "center_y_mm": 0.0, "frame_body": None, "frame_thickness_mm": 4.0,
    "base_z_mm": None, "running_clearance_mm": 0.5, "name_prefix": "Gear",
    "level_gap_mm": 1.5})
_gears = [(i, a.get("body_name") or a.get("onto"), a["teeth"], a["base_z_mm"])
          for i, a in _dbl if i in ("spur_gear", "stack_gear")]
check("each double is a [spur_gear] level plus a [stack_gear] level",
      [i for i, *_ in _gears] == ["spur_gear", "spur_gear", "stack_gear",
                                  "spur_gear", "stack_gear", "spur_gear"],
      _gears)
check("  ...driven on its lower level, driving the next one level UP",
      [(n, t, z) for _, n, t, z in _gears] == [
          ("Gear1", 15, 4.5), ("Gear2", 40, 4.5), ("Gear2", 15, 12.0),
          ("Gear3", 40, 12.0), ("Gear3", 15, 19.5), ("Gear4", 40, 19.5)],
      _gears)
check("  ...and every level carries the axle up through it",
      all(a["axle_into"] == "GearFrame" for i, a in _dbl if i == "stack_gear"))
check("  ...one part, one joint per shaft, one link per meshing pair",
      [i for i, _ in _dbl].count("joint") == 4
      and [i for i, _ in _dbl].count("motion_link") == 3)
check("  ...so neighbours share exactly the one level they mesh on",
      {z for _, n, _t, z in _gears if n == "Gear2"}
      & {z for _, n, _t, z in _gears if n == "Gear3"} == {12.0}, _gears)
check("a gear that would hit another shaft's axle is refused",
      "axle" in _gt_refusal(teeth="10, 40/15, 10", angles_deg="0,180"),
      _gt_refusal(teeth="10, 40/15, 10", angles_deg="0,180"))
check("a double's tooth counts must be whole numbers too",
      "whole numbers" in _gt_refusal(teeth="20, 40/7"))
check("the builder is told the lower/upper shape of the teeth slot",
      '"40/15"' in fusion_actions.builder_view({"gear_train"}))
check("a double train renders to code the preflight accepts",
      llm.check_script(fusion_actions.render(
          fusion_actions.get("gear_train"),
          {"teeth": "15, 40/15, 40", "module_mm": 2,
           "angles_deg": "60,-60"})) is None)
check("stack_gear's sketches are never named 'gear outline' — that marks a "
      "consumed gear",
      not [ln for ln in _safe_render("stack_gear").splitlines()
           if ".name =" in ln and "gear outline" in ln])


section("double gears in the spec and at the gate — 20260924_132329 / _133808")
_dbl_brief = ("Design a chain of connected vertical double gears in a "
              "two-wide line. Six double gears in the chain, module 2.")
_dbl_spec12 = {"part": "plate", "dimensions_mm": {"length": 300, "width": 100},
               "features": [{"type": "gear", "teeth": 40, "module_mm": 2}] * 6
               + [{"type": "gear", "teeth": 15, "module_mm": 2}] * 6}
_dbl_spec6 = {"part": "plate", "dimensions_mm": {"length": 300, "width": 100},
              "features": [{"type": "double gear", "teeth": [40, 15],
                            "module_mm": 2}] * 6}
check("six double gears listed as twelve levels agree with the user",
      not design_checks.spec_findings(_dbl_spec12, _dbl_brief))
check("  ...and so do six 'double gear' features",
      not design_checks.spec_findings(_dbl_spec6, _dbl_brief))
check("  ...but twelve gears for six PLAIN gears still disagree",
      design_checks.spec_findings(_dbl_spec12, "six meshing spur gears"))
check("  ...and a double's list of teeth still sizes the plate",
      design_checks.spec_findings(
          {**_dbl_spec6, "dimensions_mm": {"length": 300, "width": 20}},
          _dbl_brief))
check("a train that builds no double when doubles were asked for is BLOCKED",
      any(f.blocking and "DOUBLE" in f.text
          for f in design_checks._gear_feature_findings(
              {"steps": ["2. [gear_train] tooth counts [40,15,40,15,40,15], "
                         "module 2"]}, _dbl_spec6, _dbl_brief)))
check("  ...but a train written lower/upper is not",
      not design_checks._gear_feature_findings(
          {"steps": ["2. [gear_train] teeth 40/15, 40/15, 40/15, module 2"]},
          _dbl_spec6, _dbl_brief))
check("  ...nor a plain train for a plain brief",
      not design_checks._gear_feature_findings(
          {"steps": ["1. [gear_train] teeth 20,30,40, module 2"]},
          {"features": [{"type": "gear"}] * 3}, "three meshing spur gears"))
check("  ...nor one whose doubles are written as parameter names",
      not design_checks._gear_feature_findings(
          {"steps": ["2. [gear_train] teeth lower_teeth/upper_teeth, "
                     "lower_teeth/upper_teeth, module_mm, assemble no",
                     "3. [assemble_gears] frame_body GearFrame, gears "
                     "Gear1,Gear2"]}, _dbl_spec6, _dbl_brief))
check("a train built with assemble no and never assembled is BLOCKED",
      any(f.blocking and "nothing ever turns" in f.text
          for f in design_checks._gear_feature_findings(
              {"steps": ["2. [gear_train] teeth 20,30, module 2, assemble no",
                         "3. [make_component] 'GearChain'"]},
              {"features": [{"type": "gear"}] * 2}, "two meshing gears")))
check("  ...but not when an [assemble_gears] step follows it",
      not design_checks._gear_feature_findings(
          {"steps": ["2. [gear_train] teeth 20,30, module 2, assemble no",
                     "3. [assemble_gears] frame_body GearFrame, gears "
                     "Gear1,Gear2"]},
          {"features": [{"type": "gear"}] * 2}, "two meshing gears"))
check("combine refuses to join one gear into another — stack_gear makes a "
      "double",
      "stack_gear" in fusion_actions.render(
          fusion_actions.get("combine"),
          {"target_body": "A", "tool_body": "B", "operation": "join"}))
check("a full design finished by [assemble_gears] is not a composed train",
      not design_checks._gear_train_findings({"steps": [
          "1. [spur_gear] 'G1' axle_into Plate", "2. [spur_gear] 'G2' "
          "mesh_with G1 axle_into Plate", "3. [assemble_gears] frame_body "
          "Plate, gears G1,G2"]}))


section("gear_train owns its plate — 20260923_174445")
# That plan built its own 200 mm plate centred on the origin, handed it over
# as frame_body with the train starting at the origin, and filleted it after
# gear_train had filed it.
_built = fusion_actions._expand_gear_train({
    "teeth": "20,30,40", "module_mm": 2.0, "thickness_mm": 6.0,
    "angles_deg": None, "bore_dia_mm": 5.7, "center_x_mm": 0.0,
    "center_y_mm": 0.0, "frame_body": None, "frame_thickness_mm": 4.0,
    "frame_corner_r_mm": None, "base_z_mm": None,
    "running_clearance_mm": 0.5, "name_prefix": "Gear"})
check("the plate it builds has rounded corners, since nothing later can",
      _built[0][1]["corner_r_mm"] > 0, _built[0][1])
_given = {
    "teeth": "20,30,40", "module_mm": 2.0, "thickness_mm": 6.0,
    "angles_deg": None, "bore_dia_mm": 5.7, "center_x_mm": 0.0,
    "center_y_mm": 0.0, "frame_body": "BasePlate", "frame_thickness_mm": 4.0,
    "frame_corner_r_mm": None, "base_z_mm": 6.0,
    "running_clearance_mm": 0.5, "name_prefix": "Gear"}
_guard = [a for i, a in fusion_actions._expand_gear_train(_given)
          if i == "__check__"]
check("an existing plate is checked for coverage FIRST", len(_guard) == 1
      and fusion_actions._expand_gear_train(_given)[0][0] == "__check__")


def _frame_check(x0, x1, y0, y1):
    pt = types.SimpleNamespace
    body = pt(boundingBox=pt(minPoint=pt(x=x0 / 10, y=y0 / 10),
                             maxPoint=pt(x=x1 / 10, y=y1 / 10)))
    root = pt(bRepBodies=pt(itemByName=lambda n: body))
    try:
        exec(_guard[0], {"root": root})
    except ValueError as exc:
        return str(exc)
    return "ACCEPTED"


_off = _frame_check(-100, 100, -55, 55)
check("a plate the train runs past is refused, naming the centre that fits",
      "run past BasePlate" in _off and "center_x_mm=-70.00" in _off, _off)
check("  ...a plate too small at all says to leave frame_body out",
      "too small" in _frame_check(-50, 50, -55, 55))
check("  ...and a plate that covers the train is accepted",
      _frame_check(-30, 170, -50, 50) == "ACCEPTED")
check("the whole macro still passes preflight with the guard in it",
      llm.check_script(fusion_actions.render(fusion_actions.get("gear_train"), {
          "teeth": "20,30,40", "module_mm": 2, "frame_body": "BasePlate",
          "base_z_mm": 6})) is None)
_after = ["1. [extrude_rectangle] -> solid 'BasePlate'",
          "2. [gear_train] teeth 20,30,40, frame_body BasePlate, base_z_mm 6",
          "3. [fillet_edges] R2 on outer_vertical edges of 'BasePlate'."]
check("a fillet on the plate after [gear_train] filed it is BLOCKED", any(
    f.blocking and "DELETE IT" in f.text
    for f in design_checks._filing_order_findings({"steps": _after})))
# 20260923_190310: "fillet the outside vertical edges of the plate", unquoted.
# The generic note said to break the edges BEFORE filing; the reviewer made
# that "build and fillet the plate, then frame_body", and the next reviewer
# rejected frame_body. The answer is to delete the step.
_after9 = ["1. [user_parameters] plate_length, plate_width",
           "2. [gear_train] three 20-tooth gears, module 2, on a 134 x 54 plate",
           "3. [fillet_edges] Fillet the outside vertical edges of the plate at R3 mm."]
_f9 = design_checks._filing_order_findings({"steps": _after9})
check("  ...and so is one that names the plate only in words",
      len(_f9) == 1 and _f9[0].blocking and "DELETE IT" in _f9[0].text
      and "rounded" in _f9[0].text, [f.text[:60] for f in _f9])
check("  ...but a fillet on a body the train did not file is left alone", not any(
    "DELETE IT" in f.text for f in design_checks._filing_order_findings(
        {"steps": _after9[:2] + ["3. [extrude_rectangle] -> solid 'Knob'",
                                 "4. [fillet_edges] R1 on 'Knob'"]})))
check("  ...and an unfile after the train clears it", not any(
    "DELETE IT" in f.text for f in design_checks._filing_order_findings(
        {"steps": _after9[:2] + ["3. [unfile_component] GearFrame"] + _after9[2:]})))
check("  ...and the plan without it is silent",
      not design_checks._filing_order_findings({"steps": _after[:2]}))


section("a plan that is a [gear_train] reads as one — 20260923_180344")
check("steps sent as {description: ...} keep their words and markers",
      _pl._step_strings([{"description": "2. [gear_train] teeth 20,30,40"},
                         {"description": "3. drill", "tool": "hole"}])
      == ["2. [gear_train] teeth 20,30,40", "3. [hole] drill"])
check("  ...and so does any object with ONE sentence in it",
      _pl._step_strings([{"what": "4. [joint] the gear to the plate"}])
      == ["4. [joint] the gear to the plate"])
_trained = {"steps": ["1. [user_parameters] module 2",
                      "2. [gear_train] teeth 20,30,40, module 2"],
            "parameters": [], "design_intent": {}}
check("a [gear_train] is its own finishing pass, so D1 is silent",
      not [f for f in design_checks.check_plan(_trained) if f.code == "D1"])
check("  ...while a plan with neither still blocks on D1", any(
    f.code == "D1" and f.blocking for f in design_checks.check_plan(
        {"steps": ["1. [extrude_rectangle] a plate"], "parameters": [],
         "design_intent": {}})))
check("the note tells the planner to write no fillet after it",
      "write no fillet step" in fusion_actions.get("gear_train").planner_note)

# ═══════════════════════════════════════════════════════════════════════════
section("[enclosure]: the box and its lid, every number derived once")

_enc = fusion_actions.get("enclosure")
_enc_defaults = {sl.name: sl.default for sl in _enc.slots}


def _enc_layout(**args):
    return fusion_actions.enclosure_layout({**_enc_defaults, **args})


def _enc_refused(**args) -> str:
    try:
        fusion_actions.enclosure_layout({**_enc_defaults, **args})
    except fusion_actions.ActionError as exc:
        return str(exc)
    return ""


# 20261008_181909's case: a Pi 5, 85 x 56 x 17, in 93.5 x 65 x 30.
_pi = dict(length_mm=93.5, width_mm=65, height_mm=30, corner_r_mm=5)
_k = _enc_layout(closure="screws", **_pi)
check("height is the CLOSED box: the base stops a lid below it",
      _k["base_h"] == 28.0 and _k["height"] == 30.0, _k)
check("the cavity is length/width less two walls, depth less lid and floor",
      _k["cavity"] == (89.5, 61.0, 26.0), _k["cavity"])
check("an M3 is a Ø2.5 pilot under a Ø3.4 clearance hole",
      (_k["pilot"], _k["clearance"]) == (2.5, 3.4), _k)
check("four bosses, one per corner, symmetric about the centre",
      len(_k["bosses"]) == 4
      and sorted(abs(x) for x, _ in _k["bosses"]) == [42.22] * 4
      and sorted(abs(y) for _, y in _k["bosses"]) == [27.97] * 4,
      _k["bosses"])
# The fault the Pi case was rejected for: holes over open cavity. Each boss
# reaches into both walls, and the pilot stays inside the boss.
for _x, _y in _k["bosses"]:
    _wall_x = 89.5 / 2 - abs(_x)          # boss centre to the inner X wall
    _wall_y = 61.0 / 2 - abs(_y)
    check(f"the boss at ({_x}, {_y}) bites both walls",
          _wall_x < _k["boss_dia"] / 2 and _wall_y < _k["boss_dia"] / 2,
          (_wall_x, _wall_y, _k["boss_dia"]))
check("the pilot leaves boss round it on every side",
      _k["boss_dia"] - _k["pilot"] >= 2 * 2.0, _k)
_big = _enc_layout(closure="screws", **{**_pi, "corner_r_mm": 12})
check("a big corner radius moves the boss along the diagonal, out of the "
      "wall and into the cavity's own rounded corner",
      _big["inset"] > _k["inset"], (_big["inset"], _k["inset"]))
check("the bosses follow the box's centre",
      _enc_layout(closure="screws", center_x_mm=10, **_pi)["bosses"][0][0]
      == round(10 - 42.22, 2))

_lip = _enc_layout(closure="lip", **_pi)["lip"]
check("the lip sits inside the walls by the clearance on each side",
      _lip["outer"] == (93.5 - 2 * 2.2, 65 - 2 * 2.2), _lip)
check("...and is a ring a wall thick", _lip["inner"] == (85.1, 56.6), _lip)

check("a box with no room for a cavity is refused",
      "no cavity" in _enc_refused(closure="plain", length_mm=50, width_mm=40,
                                  height_mm=4), _enc_refused(
          closure="plain", length_mm=50, width_mm=40, height_mm=4))
check("a lip deeper than the box is refused",
      "does not fit" in _enc_refused(closure="lip", lip_mm=30, **_pi))
check("bosses that would collide are refused",
      "do not fit" in _enc_refused(closure="screws", length_mm=16,
                                   width_mm=16, height_mm=20, screw="M4",
                                   corner_r_mm=0))
check("a base and lid of one name are refused",
      "TWO parts" in _enc_refused(closure="plain", lid_body="Base", **_pi))


def _pieces(closure, **more):
    return [sid for sid, _ in fusion_actions._expand_enclosure(
        {**_enc_defaults, "closure": closure, **_pi, **more})]


check("plain is the base, its shell and the lid",
      _pieces("plain") == ["extrude_rectangle", "shell_body",
                           "extrude_rectangle"], _pieces("plain"))
check("lip adds a ring cut from a block and joined to the lid",
      _pieces("lip")[3:] == ["extrude_rectangle", "extrude_rectangle",
                             "combine", "combine"], _pieces("lip"))
check("screws add four bosses, four pilots and four lid holes",
      _pieces("screws")[3:] == ["rod"] * 8 + ["hole"] * 4, _pieces("screws"))
check("every piece is one the macro declares it uses",
      {p for c in ("plain", "lip", "screws") for p in _pieces(c)}
      | set(_pieces("screws", screw_head="counterbore", lid_mm=4))
      == set(_enc.uses))

# 20261012_231545: the lid's own holes were drilled by the enclosure, and a
# later [counterbore] step at the builder's guess of the corners never landed
# on them. The screw heads are the enclosure's to sink, at its own bosses.
_sunk = fusion_actions._expand_enclosure(
    {**_enc_defaults, "closure": "screws", "screw_head": "counterbore",
     "lid_mm": 4, **_pi})
check("screw_head counterbore sinks the heads in the lid holes, not beside them",
      [sid for sid, _ in _sunk][3:] == ["rod"] * 8 + ["counterbore"] * 4
      and [(a["center_x_mm"], a["center_y_mm"]) for sid, a in _sunk
           if sid == "counterbore"]
      == _enc_layout(closure="screws", **_pi)["bosses"]
      and all(a["body_name"] == "Lid" and a["clearance_dia_mm"] == 3.4
              and (a["head_dia_mm"], a["head_depth_mm"]) == (6.0, 3.0)
              for sid, a in _sunk if sid == "counterbore"), _sunk)
check("plain screw heads are still clearance holes",
      _pieces("screws", screw_head="plain")[-4:] == ["hole"] * 4)
_thin = _enc_refused(closure="screws", screw_head="counterbore", lid_mm=3,
                     **_pi)
check("a lid too thin to sink an M3 head flush is refused with the thickness "
      "to use", "at least 4 mm thick" in _thin and "lid_mm is 3" in _thin,
      _thin)
check("...and the same lid with plain heads is fine",
      _enc_refused(closure="screws", lid_mm=3, **_pi) == "")
check("an M4 head wants a 5 mm lid",
      "at least 5 mm" in _enc_refused(closure="screws", screw="M4",
                                      screw_head="counterbore", lid_mm=4.5,
                                      **_pi))
check("the planner is told the slot exists and what lid it needs",
      "screw_head `counterbore`" in _enc.planner_note
      and "lid 4 for M3" in _enc.planner_note
      and "screw_head counterbore" in fusion_actions.get(
          "counterbore").planner_note)
_lid = fusion_actions._expand_enclosure(
    {**_enc_defaults, "closure": "plain", **_pi})[2][1]
check("the lid stands ON the base's rim — never extruded from z=0",
      _lid["base_z_mm"] == 28.0, _lid)
check("the planner is told height includes the lid, and not to list the lid "
      "as closing the access",
      "lid included" in _enc.planner_note
      and "NOT listed under closed_by" in _enc.planner_note)

# 1560 -> 1520: the recipe and topic trimming checks were removed with the
# machinery (the builder is actions-only, so there is no script sheet to trim).


raise SystemExit(report(min_checks=1541))
