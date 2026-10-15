#!/usr/bin/env python3
"""Check that the installed add-in actually works — run this after installing it.

    python fusion_selftest.py

The repo's tests cover everything that can be checked without Fusion. They
cannot check the part that matters most: whether the add-in's calls behave as
expected *inside* Fusion. Those depend on the Fusion build's own API surface,
and no amount of source analysis reaches them.

So this drives the real bridge and asserts what the prompts promise:

  * the configured NVIDIA models still exist — they get retired, and a 410
    mid-run looks like a broken pipeline rather than a dead model;
  * a run starts from a clean sheet — an empty document is left alone, and one
    holding a previous run's work is moved out of without anything being
    deleted. Building on the leftovers is the largest error class in the logs;
  * the helpers the agents are told they have are actually injected;
  * EVERY action in the catalog actually builds — each template is rendered and
    executed in a scratch document and reported by name. Until this existed the
    templates were only ever syntax-checked, which is the standard sweep_handle
    met while carrying two real geometry defects;
  * poly() closes a profile, and profile_of() explains an empty one;
  * a cylinder reports a real base_footprint_mm2 and a cone reports ~0 —
    the check that distinguishes a mug from the cone this system once built;
  * bbox_fill separates a solid from a shelled vessel;
  * the orthographic renders that make up the review contact sheet get written;
  * the generated API surface, if there is one, still describes THIS Fusion —
    a table read from an older build can reject a member a newer one added,
    and that arrives looking like the agent's mistake.

Test geometry is built in a NEW scratch document that is closed without saving,
so your open design is never touched. The orientation assertion is the important
one: it catches a half-profile built the wrong way up, which every other signal
reports as healthy because the footprint then measures the rim.

Exit code is 0 if everything passed.
"""

import argparse
import os
import re
import sys
import time

import fusion_actions
import fusion_api_surface
import llm

PASS, FAIL, INFO = "PASS", "FAIL", "····"
_results: list[tuple[str, str, str]] = []

#: Sent to Fusion to list which injected names are missing. A module constant so
#: the test suite can EXECUTE it, rather than only asserting on its text: the
#: mocked bridge matches this script by substring and returns canned output, so
#: it never runs the logic. That blind spot hid a real bug — `dir()` was called
#: inside the comprehension, which has its own scope in Python 3, so it returned
#: the comprehension's locals and reported every name missing, including `adsk`
#: and `root`. It told the user a perfectly fresh add-in was out of date.
#: `present` must therefore be captured OUTSIDE the comprehension.
HELPER_PROBE = (
    "present = set(globals()) | set(dir())\n"
    "missing = [n for n in %r if n not in present]\n"
    "print('MISSING:' + ','.join(missing))"
)

#: Drives llm.FRESH_DOCUMENT_SCRIPT — interpolated at `%s`, so this checks the
#: SHIPPED script rather than a copy of it — against both branches it has:
#: an empty document (must be left alone) and one holding a previous run's
#: work (must be moved out of, without deleting anything).
#:
#: `design` and `root` are rebound to the scratch document because the add-in
#: injects them for the document that was active when the request arrived. Both
#: scratch documents are closed in the `finally`; the add-in's own handle points
#: at the user's document the whole time and is never the one closed.
FRESH_DOCUMENT_PROBE = """\
kind = getattr(adsk.core.DocumentTypes, "FusionDesignDocumentType", 0)
dirty = app.documents.add(kind)
# Neither `is` NOR `.name` compares two live Fusion documents reliably, both
# found live against a real Fusion build, in that order:
#   - `is` fails because Fusion's SWIG bindings hand back a fresh Python
#     wrapper on every property read, so two references to the SAME document
#     compare unequal — `doc.isActive` read True and `doc.name` matched
#     `app.activeDocument.name` while `app.activeDocument is doc` stayed
#     False before AND after an explicit `doc.activate()`.
#   - `.name` looked like the fix and was ALSO wrong: two DIFFERENT new
#     documents, created back to back, both read back as the literal string
#     "Untitled" — Fusion does not auto-number them the way file-manager
#     naming does. A same-name check between two GENUINELY different
#     documents reads as "no change" even when activation worked correctly,
#     which is a false alarm indistinguishable from a real one without
#     driving it against a live Fusion — this exact probe is what caught it.
#
# `doc.isActive` needs no second reference at all — it is a property Fusion
# computes ON the object in hand, so neither failure mode above can reach it.
moved = False
fresh = None
try:
    design = adsk.fusion.Design.cast(app.activeProduct)
    root = design.rootComponent

    # Branch 1: nothing here yet, so nothing should happen.
{script}
    if not dirty.isActive:
        # Two causes, indistinguishable from here and equally bad: an EMPTY
        # document was moved out of, or documents.add() did not bring the new
        # document forward. Either way the build lands in the wrong document
        # while the run reports a clean sheet.
        raise RuntimeError('the active document is not the one just created '
                           '— a build would land in the WRONG DOCUMENT')

    # Branch 2: put a previous run's leftovers in it. A parameter alone is
    # enough, and is the exact collision that fails 74 times in the logs.
    design.userParameters.add('ai_cad_selftest_leftover', val_mm(10), 'mm', '')
    before = app.documents.count

{script}
    # `dirty` is no longer active only if the documents.add() INSIDE the
    # script above genuinely switched Fusion's active document — this is
    # what actually moved, not a comparison against a second reference.
    moved = not dirty.isActive
    if moved:
        fresh = app.activeDocument
    left = adsk.fusion.Design.cast(
        dirty.products.itemByProductType('DesignProductType'))
    made = adsk.fusion.Design.cast(app.activeProduct)
    print('MOVED_IS_ACTIVE ' + str(moved and app.documents.count == before + 1))
    print('MOVED_IS_EMPTY ' + str(made.userParameters.count == 0
                                  and made.timeline.count == 0
                                  and made.rootComponent.bRepBodies.count == 0))
    print('LEFT_INTACT ' + str(left.userParameters.itemByName(
        'ai_cad_selftest_leftover') is not None))
finally:
    if moved and fresh is not None:
        fresh.close(False)
    dirty.close(False)
    print('SCRATCH CLOSED active=' + app.activeDocument.name)
"""


def _indent(text, prefix):
    return "".join(prefix + ln if ln.strip() else ln
                   for ln in text.splitlines(keepends=True))


# ── the action catalog, EXECUTED ─────────────────────────────────────────────
#
# `fusion_actions`' own docstring has always said this file "can EXECUTE each
# one against real Fusion, which is a stronger guarantee than the cheatsheet has
# ever had" — and until now this file did not import fusion_actions at all. So
# thirteen templates shipped having only ever been syntax-checked, which is the
# exact standard `sweep_handle` met while carrying two real geometry defects
# (a path built below the origin, a section on a plane that was not across it).
# Neither was findable without running it.
#
# THREE SCRIPTS, NOT ONE, and the split is geometric rather than tidy. A
# cut-extrude in Fusion consumes every body it passes through, and
# `extrude_rectangle` centres every block on the origin — so a hole drilled for
# the plate would also drill anything else standing there. Each group therefore
# gets its own scratch document with only the bodies that group needs.
#
# Order inside a group is dependency order, and the finishing passes come BEFORE
# the cuts on purpose: filleting every edge of a plate that already carries a
# hole, a pocket and a counterbore is a hard ask of Fusion, and a failure there
# would be my fixture's fault rather than the template's. A false alarm on
# correct work is the failure this project guards hardest against.
#
# EACH GROUP DECLARES HOW MANY BODIES IT SHOULD LEAVE, and that is not tidiness
# — it is the one assertion that would have caught the shell bug. `shell_body`
# ran thirteen times in 20260813_233134 printing a cheerful success line while
# splitting the mug into two discs, and every bar this file set was cleared: it
# was valid Python, it raised nothing, and it printed its result. "The action
# did not raise" is exactly the standard the defect met. A body count is
# CERTAIN rather than estimated — a join leaves one, a 2x1 pattern leaves two —
# so it can be asserted without a measurement anybody has to trust.
#: The gear train both the catalog group and `check_gear_train` build: a
#: 20-tooth driver, a 30-tooth gear meshing on +X and a 15-tooth gear meshing
#: with THAT one at 60 deg — a ratio of 20:30 and then 30:15, so the third gear
#: turns 4/3 as far as the first, the same way. Module 2, a 5.7 bore for a
#: Ø5 axle at 0.35 per side, on a 4 mm plate that carries all three axles.
#: The gears are STATED flush on the plate (base_z 4) — the way a plan says
#: "on the plate" — so the group also proves the action lifts each one to
#: its running clearance instead of printing it welded to the frame.
GEAR_TRAIN_STEPS = [
    ("extrude_rectangle", {"body_name": "Plate", "length_mm": 150,
                           "width_mm": 130, "height_mm": 4,
                           "center_y_mm": 15}),
    ("spur_gear", {"body_name": "G1", "module_mm": 2, "teeth": 20,
                   "thickness_mm": 6, "base_z_mm": 4, "bore_dia_mm": 5.7,
                   "center_x_mm": -40, "center_y_mm": 0,
                   "axle_into": "Plate"}),
    ("spur_gear", {"body_name": "G2", "module_mm": 2, "teeth": 30,
                   "thickness_mm": 6, "base_z_mm": 4, "bore_dia_mm": 5.7,
                   "mesh_with": "G1", "mesh_angle_deg": 0,
                   "axle_into": "Plate"}),
    ("spur_gear", {"body_name": "G3", "module_mm": 2, "teeth": 15,
                   "thickness_mm": 6, "base_z_mm": 4, "bore_dia_mm": 5.7,
                   "mesh_with": "G2", "mesh_angle_deg": 60,
                   "axle_into": "Plate"}),
    ("make_component", {"component_name": "Frame", "body_names": "Plate",
                        "grounded": "yes"}),
    ("make_component", {"component_name": "Gear1", "body_names": "G1"}),
    ("make_component", {"component_name": "Gear2", "body_names": "G2"}),
    ("make_component", {"component_name": "Gear3", "body_names": "G3"}),
    ("joint", {"joint_name": "J1", "component_one": "Gear1",
               "component_two": "Frame", "motion": "revolute",
               "at_gear": "G1"}),
    ("joint", {"joint_name": "J2", "component_one": "Gear2",
               "component_two": "Frame", "motion": "revolute",
               "at_gear": "G2"}),
    ("joint", {"joint_name": "J3", "component_one": "Gear3",
               "component_two": "Frame", "motion": "revolute",
               "at_gear": "G3"}),
    ("motion_link", {"link_name": "Mesh12", "joint_one": "J1",
                     "joint_two": "J2"}),
    ("motion_link", {"link_name": "Mesh23", "joint_one": "J2",
                     "joint_two": "J3"}),
]

#: THE SHAPE THAT MOVED THE WHOLE BASE: the same train with its GEARS filed
#: before the frame and the frame left ungrounded — run 9 filed Gear1 first,
#: and 20260923_140617 left its plate at `grounded` no. Fusion pins the first
#: part made in a design to the root, so the first gear was pinned and the
#: plate free. `make_component` now frees what it is not asked to ground, and
#: the first gear's joint grounds the frame.
GEAR_TRAIN_GEARS_FIRST = (
    [s for s in GEAR_TRAIN_STEPS if s[0] not in ("make_component",
                                                 "joint", "motion_link")]
    + [s for s in GEAR_TRAIN_STEPS if s[0] == "make_component"
       and s[1]["component_name"] != "Frame"]
    + [("make_component", {"component_name": "Frame", "body_names": "Plate"})]
    + [s for s in GEAR_TRAIN_STEPS if s[0] in ("joint", "motion_link")])

#: Turns the FIRST gear and reads the other two back, then flips one link and
#: requires a collision. Runs inside the catalog script's try, before the
#: scratch document is closed.
#:
#: THE FLIP IS THE POINT. A tooth-overlap measurement that reads zero at every
#: angle is exactly what a broken measurement reads too — a copy that ignored
#: the occurrence transform, a boolean that never ran — so the check is only
#: evidence once it has been seen to say "collide" for a train driven the wrong
#: way. At a quarter pitch the reversed train measured 100.6 mm3 live
#: (2705.1.15, 2026-09-23); at a HALF pitch it measured 0, because turning both
#: gears half a pitch the wrong way lines a tooth up with a gap again. So the
#: flip is judged at a quarter pitch.
GEAR_DRIVE_TAIL = """    import math as _math
    _tbm = adsk.fusion.TemporaryBRepManager.get()

    def _jt(_n):
        for _j in root.joints:
            if _j.name == _n:
                return _j
        return None

    def _body(_n):
        for _o in root.allOccurrences:
            for _b in _o.bRepBodies:
                if _b.name == _n:
                    return _b
        return None

    def _ov(_a, _b):
        _x = _tbm.copy(_body(_a))
        _y = _tbm.copy(_body(_b))
        _tbm.booleanOperation(_x, _y,
                              adsk.fusion.BooleanTypes.IntersectionBooleanType)
        return _x.volume * 1000.0

    _j1, _j2, _j3 = _jt('@J1@'), _jt('@J2@'), _jt('@J3@')
    _err = 0.0
    _worst = 0.0
    for _d in (4.5, 9.0, 13.5, 27.0, 90.0, 200.0):
        _j1.jointMotion.rotationValue = _math.radians(_d)
        _r2 = _math.degrees(_j2.jointMotion.rotationValue)
        _r3 = _math.degrees(_j3.jointMotion.rotationValue)
        _err = max(_err, abs(_r2 + _d * 20.0 / 30.0), abs(_r3 - _d * 20.0 / 15.0))
        _worst = max(_worst, _ov('@G1@', '@G2@'), _ov('@G2@', '@G3@'))
    print('GEAR_RATIO_ERR %.6f' % _err)
    # THE TOLERANCE A MOVING PART NEEDS, measured by Fusion rather than by
    # the action that made it: the smallest distance from each gear to the
    # frame (its plate, and the axle through its bore) at the last angle.
    _gap = min(app.measureManager.measureMinimumDistance(
        _body(_g), _body('@FRAME@')).value * 10.0
        for _g in ('@G1@', '@G2@', '@G3@'))
    print('GEAR_MIN_GAP %.4f' % _gap)
    print('GEAR_OVERLAP %.4f' % _worst)
    # WHAT HOLDS THE TRAIN STILL. An assembly with nothing grounded floats,
    # and a gear Fusion pinned to the root (the first part made in a design
    # is) cannot turn — with the frame free as well, dragging that gear
    # swings the whole base round it, which is what was reported.
    _frame_occ = [_o for _o in root.allOccurrences
                  if any(_b.name == '@FRAME@' for _b in _o.bRepBodies)]
    print('GEAR_FRAME_GROUNDED %d' % int(bool(_frame_occ)
                                         and bool(_frame_occ[0].isGrounded)))
    print('GEAR_PINNED %d' % sum(
        1 for _o in root.allOccurrences
        if any(_b.name in ('@G1@', '@G2@', '@G3@') for _b in _o.bRepBodies)
        and (_o.isGroundToParent or _o.isGrounded)))
    _l = root.motionLinks.itemByName('@L12@')
    _l.isReversed = not _l.isReversed
    _j1.jointMotion.rotationValue = _math.radians(4.5)
    print('GEAR_FLIPPED_OVERLAP %.4f' % _ov('@G1@', '@G2@'))
    _l.isReversed = not _l.isReversed
    _j1.jointMotion.rotationValue = 0.0
"""


#: The same train in ONE step. Its names are the macro's own: Gear1..3 on
#: GearFrame, joints "<gear> axle", links "<a>-<b> mesh".
GEAR_TRAIN_MACRO = [
    ("gear_train", {"teeth": "20,30,15", "module_mm": 2, "angles_deg": "0,60"}),
]

#: What the drive tail reads in each build.
GEAR_NAMES_COMPOSED = {"@J1@": "J1", "@J2@": "J2", "@J3@": "J3",
                       "@G1@": "G1", "@G2@": "G2", "@G3@": "G3",
                       "@FRAME@": "Plate", "@L12@": "Mesh12"}
GEAR_NAMES_MACRO = {"@J1@": "Gear1 axle", "@J2@": "Gear2 axle",
                    "@J3@": "Gear3 axle", "@G1@": "Gear1", "@G2@": "Gear2",
                    "@G3@": "Gear3", "@FRAME@": "GearFrame",
                    "@L12@": "Gear1-Gear2 mesh"}


def gear_drive_tail(names):
    out = GEAR_DRIVE_TAIL
    for key, value in names.items():
        out = out.replace(key, value)
    return out


CATALOG_GROUPS = [
    # THE TWO CAPABILITY GAPS THAT STOPPED THE LAST TWO FINISHED RUNS, each
    # built the way the plan that stalled on it asked. 20260912_133121 step 5
    # wanted "the four exterior vertical edges of 'Base'" on a shelled box and
    # `where` could not say it; 20260915_172014 step 4 wanted a lid inset by a
    # clearance on three sides and flush at the back, and every block this
    # catalog made was centred on the origin. Both were hand-written instead
    # and both died on API guesses.
    #
    # ONE BODY, and on this group that count is not the whole of the proof: at
    # R2 on a 3 mm wall the outer and inner rounds of a corner MEET, so a pick
    # that took the cavity's four verticals as well would either collapse the
    # wall — which the consumed-part guard refuses — or fail in Fusion. A group
    # that passes has therefore taken the outside four and only those.
    ("a shelled box: only the OUTER vertical corners rounded", 1, [
        ("extrude_rectangle", {"body_name": "Base", "length_mm": 80,
                               "width_mm": 60, "height_mm": 43}),
        ("shell_body", {"body_name": "Base", "wall_mm": 3,
                        "open_face": "top"}),
        ("fillet_edges", {"body_name": "Base", "radius_mm": 2,
                          "where": "outer_vertical"}),
    ]),
    # ONE BODY, and the group exists for a SEQUENCE rather than for a shape.
    # 20260916_220103's builder answered the collapse guard with `where=bottom`
    # and then `where=outer_vertical` on the same body -- a sensible finishing
    # pair -- and the second came back FILLET_NO_EDGE_FOUND, because `bottom`
    # tested the edge's LOW end and a vertical edge's low end is the body's own
    # low water mark, so the first call had already rounded all four corners.
    # `bottom` is the base PLANE now, so the two picks are disjoint and both
    # find work. Run this against the old picker and the second step raises.
    ("a finishing pair: the base plane, then the outer corners", 1, [
        ("extrude_rectangle", {"body_name": "Case", "length_mm": 80,
                               "width_mm": 60, "height_mm": 43}),
        ("shell_body", {"body_name": "Case", "wall_mm": 3,
                        "open_face": "top"}),
        ("fillet_edges", {"body_name": "Case", "radius_mm": 1,
                          "where": "bottom"}),
        ("fillet_edges", {"body_name": "Case", "radius_mm": 1,
                          "where": "outer_vertical"}),
    ]),
    # TWO BODIES: a base and a lid standing on it, the lid inset 0.5 on three
    # sides and flush at the back where a hinge would go. The lid's own
    # placement check is what makes this worth running against real Fusion at
    # all — it is the only thing that can see whether the offset construction
    # plane's axes are the world's, which a CENTRED rectangle can never reveal
    # because it draws the same loop either way.
    ("a lid placed off-centre: inset three sides, flush at the back", 2, [
        ("extrude_rectangle", {"body_name": "Box", "length_mm": 80,
                               "width_mm": 60, "height_mm": 43}),
        ("extrude_rectangle", {"body_name": "Lid", "length_mm": 79,
                               "width_mm": 59.5, "height_mm": 2,
                               "base_z_mm": 43, "center_y_mm": 0.25}),
        ("fillet_edges", {"body_name": "Lid", "radius_mm": 1,
                          "where": "outer_vertical"}),
    ]),
    ("a plate: parameters, finishing, then the three cuts", 2, [
        ("user_parameters", {"names": "plate_len, plate_wid, wall",
                             "values_mm": "100, 80, 3.5"}),
        ("extrude_rectangle", {"body_name": "Plate", "length_mm": 100,
                               "width_mm": 80, "height_mm": 12}),
        ("chamfer_edges", {"body_name": "Plate", "distance_mm": 1.5,
                           "where": "bottom"}),
        ("fillet_edges", {"body_name": "Plate", "radius_mm": 2,
                          "where": "top"}),
        ("hole", {"body_name": "Plate", "center_x_mm": -30, "center_y_mm": 0,
                  "dia_mm": 6}),
        ("cut_pocket", {"body_name": "Plate", "center_x_mm": 20,
                        "center_y_mm": 0, "length_mm": 30, "width_mm": 20,
                        "depth_mm": 5}),
        ("counterbore", {"body_name": "Plate", "center_x_mm": 30,
                         "center_y_mm": 25, "clearance_dia_mm": 4.5,
                         "head_dia_mm": 8, "head_depth_mm": 4}),
        ("pattern_rectangular", {"body_name": "Plate", "count_x": 2,
                                 "spacing_x_mm": 140, "count_y": 1,
                                 "spacing_y_mm": 1}),
    ]),
    # ONE. A revolve makes a body, a correct shell hollows that same body, and
    # the handle sweeps with JoinFeatureOperation. Two means the shell removed
    # a side instead of a cap and the body came apart — the exact signature.
    ("a vessel: revolve, shell, swept handle", 1, [
        ("revolve_profile", {"body_name": "MugBody", "rim_dia_mm": 85,
                             "foot_dia_mm": 72, "height_mm": 95}),
        ("shell_body", {"body_name": "MugBody", "wall_mm": 3.5,
                        "open_face": "top"}),
        # The opening the plan states, not the bulge: 30 deep x 61 tall clears
        # both HUMAN_FACTORS floors. `wall_mm` MATCHES THE SHELL ABOVE, which
        # is the whole point of the slot — an earlier fixture had no wall to
        # check against and buried the ends 5.5 mm into a 3.5 mm one, so this
        # group built a handle inside the mug and passed on its body count.
        #
        # THE TWO ATTACHMENT DIAMETERS ARE THE BODY'S OWN, AT THE TWO HEIGHTS
        # THE HANDLE LANDS. This revolve runs Ø85 at z=95 to Ø72 at z=0, so
        # r(z) = 36 + 6.5 z / 95: Ø73.6 at z=12 and Ø83.5 at z=84. The fixture
        # used to state ONE diameter (80) for both, which is neither — it is
        # 3.2 mm inside the wall at the top and 3.2 mm outside it at the
        # bottom, so the lower end fused nothing. That fixture passed, because
        # a join that fuses nothing still leaves one BODY; what it leaves is
        # one body in two LUMPS, which is what the count below now reads.
        ("sweep_handle", {"body_name": "MugBody", "attach_dia_mm": 83.49,
                          "attach_dia_bottom_mm": 73.64,
                          "wall_mm": 3.5, "top_z_mm": 84, "bottom_z_mm": 12,
                          "clear_depth_mm": 30, "section_dia_mm": 11}),
        # And the other half of the same idea: re-cut the space that had to
        # stay clear, so anything the handle pushed into the cup comes back
        # out. On a handle that landed correctly this removes NOTHING, which
        # is exactly why a plan can commit to it in advance — and it is the
        # only step in this file whose success includes "changed nothing".
        # The void tapers with the body, and the offset is along the surface
        # NORMAL rather than radial: a shell of thickness t leaves the
        # interior at r(z) - t/cos(a), not r(z) - t. On this mug that is
        # 3.5082 rather than 3.5, and the 0.008 mm difference is not academic
        # — measured against Fusion, cutting at the naive r - t shaved
        # 168.77 mm3 off the WALL and reported it as an intrusion, while
        # r - t/cos(a) found nothing to cut, which is the correct answer for
        # a handle that landed properly.
        ("clear_void", {"body_name": "MugBody", "inner_dia_mm": 78.12,
                        "inner_dia_bottom_mm": 65.46, "from_z_mm": 3.5,
                        "to_z_mm": 96}),
    ]),
    # Two bodies in, one out: that is what `join` means, and a count of 2 says
    # the combine silently did nothing.
    ("a loft, and a boolean over two real bodies", 1, [
        ("loft", {"body_name": "Neck", "bottom_dia_mm": 60, "top_dia_mm": 30,
                  "height_mm": 40}),
        ("extrude_rectangle", {"body_name": "Base", "length_mm": 70,
                               "width_mm": 70, "height_mm": 8}),
        ("combine", {"target_body": "Base", "tool_body": "Neck",
                     "operation": "join"}),
    ]),
    # ONE, and the count is the whole point of this group. A turned ring is
    # local: it recesses or raises the surface and must never divide the solid.
    # TWO means the cut went deeper than the material and severed the body into
    # loose rings — which the volume drop alone reads as a healthy cut, the
    # shell bug's signature arriving through a different action. The raise runs
    # AFTER the cut deliberately: r_surface comes off the bounding box, so a
    # band raised first would move the radius the cut then measures against.
    ("a turned ring: revolve, a groove cut in, a band raised out", 1, [
        ("revolve_profile", {"body_name": "Tumbler", "rim_dia_mm": 70,
                             "foot_dia_mm": 62, "height_mm": 120}),
        # THE DIAMETER AT THE RING'S OWN HEIGHT, not the widest section. This
        # tumbler runs Ø70 at z=120 to Ø62 at z=0, so r(z) = 31 + 4 z / 120:
        # Ø66 at z=60 and Ø62.8 at z=12. The fixture stated neither and the
        # action read the bounding box — r=35, the RIM's — which put the
        # raised band 2.6 mm clear of the material at z=12 and left it
        # floating. Measured against real Fusion: bodies 1 -> 2, caught by the
        # body-count guard, which is the same defect as a handle attached at
        # one radius to a wall that has two.
        ("groove", {"body_name": "Tumbler", "center_z_mm": 60,
                    "width_mm": 6, "depth_mm": 2, "operation": "cut",
                    "surface_dia_mm": 66.0}),
        ("groove", {"body_name": "Tumbler", "center_z_mm": 12,
                    "width_mm": 4, "depth_mm": 1.5, "operation": "raise",
                    "surface_dia_mm": 62.8}),
    ]),
    # ONE, and the count is the whole assertion. A band of flutes fails in the
    # two ways nothing downstream can see: cut past the wall it severs the body
    # or opens the cavity, and raised clear of the surface it leaves N loose
    # ribs — and the VOLUME reads healthy for all of them, since a cut is
    # supposed to remove material and a raise to add it. The body count and the
    # genus are what actually decide, so this group exists to put them in front
    # of real Fusion.
    #
    # A straight-sided cylinder deliberately, unlike the tumbler above: the
    # radius is then the same at every height in the band, so a failure here is
    # the action's arithmetic and never the fixture's own taper. The raise runs
    # last for the ring group's reason — a band standing proud moves the
    # bounding box the next call would measure against.
    ("a fluted band: 10 flutes cut in, then 8 ribs raised out", 1, [
        ("revolve_profile", {"body_name": "Fluted", "rim_dia_mm": 70,
                             "foot_dia_mm": 70, "height_mm": 120}),
        # Ø6 cutters 1.5 deep on a Ø70 body put each axis at r=36.5, so the
        # inner edge reaches 33.5 — exactly 1.5 inside the surface. Ten of them
        # sit 22.9 mm apart, well clear of merging into fewer profiles.
        ("flute_band", {"body_name": "Fluted", "count": 10, "flute_dia_mm": 6,
                        "depth_mm": 1.5, "from_z_mm": 40, "to_z_mm": 80,
                        "surface_dia_mm": 70}),
        # And the other direction: Ø5 ribs standing 1.5 proud put the axis at
        # r=36, outer edge 38.5 and inner edge 33.5 — still buried in the body,
        # which is what keeps them one body rather than eight.
        ("flute_band", {"body_name": "Fluted", "count": 8, "flute_dia_mm": 5,
                        "depth_mm": 1.5, "from_z_mm": 95, "to_z_mm": 110,
                        "operation": "raise", "surface_dia_mm": 70}),
    ]),
    # ONE, and this group is `20260818_183101` rebuilt through the catalog.
    # That run needed a neck on a body, `revolve_profile` could only ever stand
    # a piece on z=0, so the builder hand-wrote the second revolve — counting
    # the plan's numbers UP, which is how they read, while sketch-Y on xZ runs
    # DOWN. The neck landed on the wrong side of the body's rim and the bottle
    # came out a uniform cylinder with a sealed nub at one end and its mouth at
    # the other. `base_z_mm` is what makes the second piece expressible, and
    # the template's own z-range check is what makes the sign impossible to get
    # wrong silently.
    #
    # The neck starts at 195 on a body that ends at 199.3, so the two OVERLAP
    # by 4.3 mm rather than merely touching. That is `ATTACHMENT`'s own rule —
    # two solids that do not share a volume are two solids — and a join across
    # a single coincident face is exactly the case that leaves 2 bodies and
    # reports success.
    # TWO, and the second is the point. A hinge is the one thing a lid needs
    # that no other action could lie on its side to make (20260910_130331):
    # a knuckle joined along the block's top back edge, a bore cut through it,
    # and a pin standing free in the bore with 0.35 per side of clearance —
    # so the pin must come out its OWN body, not fused to the knuckle it sits
    # in. The block spans y -10..10, so a knuckle centred on y=10 overlaps it.
    ("a hinge: a knuckle along an edge, a bore through it, a pin in it", 2, [
        ("extrude_rectangle", {"body_name": "Leaf", "length_mm": 40,
                               "width_mm": 20, "height_mm": 10}),
        ("rod", {"body_name": "Leaf", "axis": "x", "start_x_mm": -20,
                 "start_y_mm": 10, "start_z_mm": 10, "length_mm": 40,
                 "dia_mm": 8, "operation": "join"}),
        ("rod", {"body_name": "Leaf", "axis": "x", "start_x_mm": -21,
                 "start_y_mm": 10, "start_z_mm": 10, "length_mm": 42,
                 "dia_mm": 3.7, "operation": "cut"}),
        ("rod", {"body_name": "HingePin", "axis": "x", "start_x_mm": -21,
                 "start_y_mm": 10, "start_z_mm": 10, "length_mm": 42,
                 "dia_mm": 3, "operation": "new"}),
    ]),
    # ONE. 20260910_151335 extruded its lid plate from an offset plane
    # (base_z 38) and shell_body answered that it had no flat bottom face,
    # three times, until the build stalled. Probed live on 2704.1.53, an
    # extruded plate's bottom face reports its PLANE's normal as +Z with
    # isParamReversed set — on xY and on an offset plane alike — so this is
    # the case the raw-normal pick could never meet.
    ("a lid plate, extruded off the ground and shelled from below", 1, [
        ("extrude_rectangle", {"body_name": "LidPlate", "length_mm": 60,
                               "width_mm": 60, "height_mm": 6,
                               "base_z_mm": 38}),
        ("shell_body", {"body_name": "LidPlate", "wall_mm": 2,
                        "open_face": "bottom"}),
    ]),
    ("a stacked vessel: a body, a neck standing on it, joined", 1, [
        ("revolve_profile", {"body_name": "Bottle", "rim_dia_mm": 60,
                             "foot_dia_mm": 60, "height_mm": 199.3}),
        ("revolve_profile", {"body_name": "Neck", "rim_dia_mm": 28,
                             "foot_dia_mm": 28, "height_mm": 25,
                             "base_z_mm": 195}),
        # NAMED AS THE RESULT, then worked on under that name — the shape 13
        # of the 21 logged [combine] steps are written in ("join 'Neck' into
        # 'Bottle' as 'Vessel'"). The shell is the point: a rename that only
        # PRINTED success would leave the next action answering `no body
        # named 'Vessel'`, so the group ends on the operation that needs the
        # renamed body to be genuinely reachable.
        ("combine", {"target_body": "Bottle", "tool_body": "Neck",
                     "operation": "join", "result_name": "Vessel"}),
        ("shell_body", {"body_name": "Vessel", "wall_mm": 2.5,
                        "open_face": "top"}),
    ]),
    # TWO, because these are two independent revolves and neither joins the
    # other. Both branches run here on purpose: the arc is the verified path,
    # the spline is the one nothing has executed, and a self-test that skipped
    # it would leave the untested branch untested for exactly as long as it
    # took someone to reach for it in a real build. A NEGATIVE bulge is used
    # for the waist so the sign actually travels through the slot system.
    ("a curved silhouette: an arc swell, and a spline waist", 2, [
        ("revolve_curved_profile", {"body_name": "Belly", "rim_dia_mm": 70,
                                    "foot_dia_mm": 62, "height_mm": 120,
                                    "bulge_mm": 12, "profile_kind": "arc"}),
        ("revolve_curved_profile", {"body_name": "Waist", "rim_dia_mm": 64,
                                    "foot_dia_mm": 64, "height_mm": 120,
                                    "bulge_mm": -8, "profile_kind": "spline"}),
    ]),
    # TWO bodies, because neither of these joins the other, and the group
    # exists to put the two new PROFILE shapes in front of real Fusion. Both
    # are checked against their own analytic area inside the template, so what
    # this group adds is whether Fusion builds the profile the template
    # describes at all — the half no arithmetic here can prove.
    #
    # The bracket stands at z=40, clear of the knob, so the slot's cut extrude
    # is nowhere near it. That is belt AND braces: `slot_cut` names its
    # participant body, so an unscoped cut would be caught by the count below
    # rather than by the fixture happening to keep them apart.
    ("a faceted knob, and an obround slot through a bracket", 2, [
        # A hexagon stated ACROSS FLATS — 40 across flats is Ø46.19 across
        # corners, and reading one figure as the other is a part 15% out that
        # builds cleanly and passes every downstream check.
        ("extrude_polygon", {"body_name": "Knob", "sides": 6, "across_mm": 40,
                             "height_mm": 12, "measured_across": "flats"}),
        ("extrude_rectangle", {"body_name": "Bracket", "length_mm": 80,
                               "width_mm": 40, "height_mm": 6,
                               "base_z_mm": 40}),
        # Through, off-centre and turned 30 degrees, so a template that
        # hardcoded the origin or ran the slot along X fails here rather than
        # rendering something that merely looks right.
        ("slot_cut", {"body_name": "Bracket", "center_x_mm": -12,
                      "center_y_mm": 6, "length_mm": 30, "width_mm": 8,
                      "through": "yes", "rotate_deg": 30}),
    ]),
    # THE ASSEMBLY GROUP, and its counts are the point of it.
    #
    # ZERO root bodies is what a finished assembly looks like — every body has
    # been filed into a part — and on its own that number is also what a group
    # that built nothing at all reports. So the assertion is the FOUR counts
    # together: 0 loose bodies, 2 parts, 2 bodies inside those parts, 1 joint.
    # Drop any one of them and a real failure walks through: 0/0/0/0 is a group
    # that never built, 0/2/0/1 is two empty parts hinged to each other, and
    # 2/0/0/0 is `make_component` reporting success while moving nothing —
    # which is exactly the shape `shell_body` was in for thirteen consecutive
    # calls while printing a cheerful result line.
    #
    # It is also the first group here where the pieces have to MISS each other
    # deliberately. The pin stands in the space the socket is bored out of, so
    # if either extrude is unscoped the two parts fuse into one body and the
    # root count reads 1 instead of 2 — a two-piece assembly welded shut,
    # reported as a successful join.
    ("an assembly: two parts, pinned together and hinged", 0, [
        ("extrude_rectangle", {"body_name": "Base", "length_mm": 60,
                               "width_mm": 40, "height_mm": 10}),
        # Standing ON the base rather than through it: z 10..16 against the
        # base's 0..10. This is what `base_z_mm` was added for — before it,
        # both blocks extruded from the origin and occupied each other, and a
        # two-part assembly of rectangular parts could not be expressed.
        ("extrude_rectangle", {"body_name": "Cap", "length_mm": 60,
                               "width_mm": 40, "height_mm": 6,
                               "base_z_mm": 10}),
        # Ø5 pin 5 long out of the base's top face, into a Ø5.4 socket bored
        # 5.5 deep into the cap's underside — inside the cap's own 6 mm, which
        # the template checks, and clear of breaking through the top.
        ("pin_socket", {"pin_body": "Base", "socket_body": "Cap",
                        "center_x_mm": 20, "center_y_mm": 0, "base_z_mm": 10,
                        "pin_dia_mm": 5, "pin_length_mm": 5,
                        "clearance_mm": 0.2}),
        # The base is grounded: an assembly with nothing fixed floats, and the
        # joint below would then be free to move either half.
        ("make_component", {"component_name": "BaseUnit",
                            "body_names": "Base", "grounded": "yes"}),
        ("make_component", {"component_name": "CapUnit",
                            "body_names": "Cap"}),
        # A hinge along the base's back edge, about Y. The origin is stated in
        # the coordinates the parts were built in, which is what the template
        # converts into each component's own space — and it then checks that
        # NEITHER part moved when the joint landed, because a joint whose two
        # points did not coincide drags one part onto the other and leaves a
        # perfectly valid assembly with a part in the wrong place.
        ("joint", {"joint_name": "CapHinge", "component_one": "BaseUnit",
                   "component_two": "CapUnit", "motion": "revolute",
                   "origin_x_mm": -30, "origin_y_mm": 0, "origin_z_mm": 10,
                   "axis": "y"}),
        # Bounded so the lid stops at 100 degrees instead of spinning a full
        # circle — the gap `joint_limit` exists to close. This is the group's
        # own outcome check reading it BACK afterwards, not merely trusting
        # the write: a limit that silently did not take is the same shape as
        # `shell_body`'s thirteen identical "successes".
        ("joint_limit", {"joint_name": "CapHinge", "min_angle_deg": 0,
                         "max_angle_deg": 100}),
    ], {"components": 2, "joints": 1, "component_bodies": 2}),
    # ONE loose body — the pin — and two parts. Fifteen hinge plans composed
    # this from rods, holes and combines and none came out right, so [hinge]
    # builds knuckles, bore and pin in one step off the two finished bodies.
    # Box 80 x 60 spans y -30..30; a Ø4 pin at 0.35 per side is a Ø4.7 bore and
    # a knuckle of radius 4.7, standing 0.4 off the min_y face, so the axis the
    # action prints — and the joint states — is (0, -35.1, 45) along X. The
    # joint then checks neither part moved, so a hinge whose axis is not where
    # it says fails here rather than printing a plausible line.
    # THE CAPABILITY THAT TOOK A RUN DOWN BY ITS ABSENCE. 20260916_205543 step
    # 42 hand-wrote a teardown — four `while collection.count > 0:
    # item(0).deleteMe()` loops — because nothing in the catalog removed
    # anything. `deleteMe()` returns a Boolean, one of them came back False,
    # the count never moved, and Fusion sat at 170% CPU until the 90 s bridge
    # timeout ended the run with all three bodies and 51 features still there.
    #
    # ONE BODY, and the count is not the whole proof: the FILLET at the end is.
    # A delete that reported success while leaving the bodies would pass a
    # count taken before it, and a delete that took the wrong body with it
    # would leave nothing for the fillet to find — so the group ends on the
    # operation that needs the survivor to be intact and reachable, the device
    # the `unfile_component` group already uses.
    ("a teardown: two scratch bodies deleted, the keeper untouched", 1, [
        ("extrude_rectangle", {"body_name": "Keep", "length_mm": 40,
                               "width_mm": 40, "height_mm": 10}),
        ("extrude_rectangle", {"body_name": "Scrap1", "length_mm": 20,
                               "width_mm": 20, "height_mm": 10,
                               "center_x_mm": 60}),
        ("extrude_rectangle", {"body_name": "Scrap2", "length_mm": 20,
                               "width_mm": 20, "height_mm": 10,
                               "center_x_mm": -60}),
        ("delete_bodies", {"body_names": ["Scrap1", "Scrap2"]}),
        ("fillet_edges", {"body_name": "Keep", "radius_mm": 2,
                          "where": "outer_vertical"}),
    ]),
    # ZERO BODIES, which is the teardown the hanging script was actually
    # trying to perform: empty the root and rebuild. A separate group because
    # deleting every body is the case where a `while count > 0` loop looks
    # most reasonable and where the collection empties underneath the caller.
    ("an emptied root: every body deleted by name", 0, [
        ("extrude_rectangle", {"body_name": "First", "length_mm": 30,
                               "width_mm": 30, "height_mm": 10}),
        ("extrude_rectangle", {"body_name": "Second", "length_mm": 30,
                               "width_mm": 30, "height_mm": 10,
                               "center_x_mm": 50}),
        ("delete_bodies", {"body_names": ["First", "Second"]}),
    ]),
    ("a hinged box: a lid on a shelled base, knuckles, bore and pin, jointed",
     1, [
        ("extrude_rectangle", {"body_name": "Box", "length_mm": 80,
                               "width_mm": 60, "height_mm": 45}),
        ("shell_body", {"body_name": "Box", "wall_mm": 2, "open_face": "top"}),
        ("extrude_rectangle", {"body_name": "Lid", "length_mm": 80,
                               "width_mm": 60, "height_mm": 2,
                               "base_z_mm": 45}),
        ("hinge", {"base_body": "Box", "lid_body": "Lid", "edge": "min_y",
                   "pin_dia_mm": 4}),
        ("make_component", {"component_name": "BoxUnit", "body_names": "Box",
                            "grounded": "yes"}),
        ("make_component", {"component_name": "LidUnit", "body_names": "Lid"}),
        ("joint", {"joint_name": "LidHinge", "component_one": "BoxUnit",
                   "component_two": "LidUnit", "motion": "revolute",
                   "origin_x_mm": 0, "origin_y_mm": -35.1, "origin_z_mm": 45,
                   "axis": "x"}),
        ("joint_limit", {"joint_name": "LidHinge", "min_angle_deg": 0,
                         "max_angle_deg": 110}),
    ], {"components": 2, "joints": 1, "component_bodies": 2}),
    # THE ENCLOSURE MACRO, both ways it is used. Screws is the closure with
    # the most pieces — a shelled base, a lid on its rim, four bosses fused
    # into the corners, four pilots and four lid holes — so a piece that
    # fused nothing or split a body shows here as a count other than two.
    ("an enclosure: a base, a lid on its rim, corner bosses and lid holes", 2, [
        ("enclosure", {"length_mm": 93.5, "width_mm": 65, "height_mm": 30,
                       "closure": "screws", "corner_r_mm": 5}),
    ]),
    # A CASE ROUND AN ARTICLE: a rounded block, the mouth and the wider
    # cavity under the lip cut out of it, then its bottom and top loops
    # broken. A cut that split the body or a fillet that took the rim shows
    # as a body count other than one.
    ("a fitted case round a phone: concentric corners, a lip, broken edges", 1, [
        ("fitted_case", {"article_length_mm": 147.6, "article_width_mm": 71.6,
                         "article_thickness_mm": 7.8,
                         "article_corner_r_mm": 10}),
    ]),
    # PLAIN, then the [hinge] it exists for: the hinge refuses a lid that is
    # not standing on its base and flush on the hinge side, so this is the
    # proof that the enclosure leaves both parts where a hinge can find them.
    ("an enclosure with a hinged lid: plain closure, then knuckles and pin", 3, [
        ("enclosure", {"length_mm": 80, "width_mm": 60, "height_mm": 40,
                       "closure": "plain", "base_body": "Box"}),
        ("hinge", {"base_body": "Box", "lid_body": "Lid", "edge": "max_y",
                   "pin_dia_mm": 4}),
    ]),
    # A SECOND joint kind, because `joint_limit` reads a different Fusion
    # object for a slider than for a revolute (`slideLimits` vs
    # `rotationLimits`) and converts a different unit (mm vs degrees) — the
    # group above proves neither of those for this motion. Rail is grounded,
    # Block sits on top of it and travels along X, bounded to +/-30 mm of
    # its own origin so a drawer stops before it runs off the rail.
    ("a slider joint, bounded to a travel range", 0, [
        ("extrude_rectangle", {"body_name": "Rail", "length_mm": 100,
                               "width_mm": 20, "height_mm": 10}),
        ("extrude_rectangle", {"body_name": "Block", "length_mm": 20,
                               "width_mm": 20, "height_mm": 8,
                               "base_z_mm": 10}),
        ("make_component", {"component_name": "RailUnit",
                            "body_names": "Rail", "grounded": "yes"}),
        ("make_component", {"component_name": "BlockUnit",
                            "body_names": "Block"}),
        ("joint", {"joint_name": "BlockSlide", "component_one": "RailUnit",
                   "component_two": "BlockUnit", "motion": "slider",
                   "origin_x_mm": 0, "origin_y_mm": 0, "origin_z_mm": 10,
                   "axis": "x"}),
        ("joint_limit", {"joint_name": "BlockSlide", "min_travel_mm": -30,
                         "max_travel_mm": 30}),
    ], {"components": 2, "joints": 1, "component_bodies": 2}),
    # A GEAR TRAIN: three meshing spur gears on a grounded plate, each on its
    # own revolute joint, the two MESHING pairs tied by motion links. Zero
    # loose bodies, four parts, three joints, two links. The second and third
    # gears are placed and phased by `mesh_with`, so the group is also the
    # proof that a derived centre and phase put the teeth between each other:
    # `spur_gear` refuses a mesh whose teeth overlap, and `motion_link` turns
    # each pair through fractions of a pitch and refuses a direction in which
    # they collide. `check_gear_train` below then DRIVES the whole train.
    ("a gear train: three meshing gears, jointed, linked", 0,
     GEAR_TRAIN_STEPS, {"components": 4, "joints": 3, "component_bodies": 4,
                        "motion_links": 2}),
    # THE SAME TRAIN IN ONE STEP: `gear_train` expands into the actions the
    # group above composes by hand, in one bridge request, and sizes its own
    # plate under the gears. The same five counts, from one catalog call.
    ("a gear train in one step: gear_train", 0,
     GEAR_TRAIN_MACRO, {"components": 4, "joints": 3, "component_bodies": 4,
                        "motion_links": 2}),
    # A DOUBLE GEAR: a 15-tooth pinion stacked on a 40-tooth wheel on ONE
    # axle, joined by a hub. TWO loose bodies — the plate and the gear — and
    # not three: a level that did not fuse into its gear is a second body.
    # The axle is carried up through the new level, so a group that passes
    # has a gear whose both levels clear the one axle.
    ("a double gear: a pinion stacked on a wheel, on one axle", 2, [
        ("extrude_rectangle", {"body_name": "Plate", "length_mm": 70,
                               "width_mm": 70, "height_mm": 4}),
        ("spur_gear", {"body_name": "Wheel", "module_mm": 2, "teeth": 40,
                       "thickness_mm": 6, "base_z_mm": 4.5,
                       "bore_dia_mm": 5.7, "center_x_mm": 0,
                       "center_y_mm": 0, "axle_into": "Plate"}),
        ("stack_gear", {"onto": "Wheel", "teeth": 15, "thickness_mm": 6,
                        "base_z_mm": 12.0, "axle_into": "Plate"}),
    ]),
    # A COMPOUND TRAIN IN TWO-WIDE ZIG-ZAG, the shape the user asked for:
    # doubles lower/upper, each driving the next one level UP. Five parts,
    # four joints, three links; every link driven and checked for collision.
    ("a double-gear train: 15, 40/15, 40/15, 40 in a zig-zag", 0, [
        ("gear_train", {"teeth": "15, 40/15, 40/15, 40", "module_mm": 2,
                        "angles_deg": "60,-60,60"}),
    ], {"components": 5, "joints": 4, "component_bodies": 5,
        "motion_links": 3}),
    # A FULL DESIGN WITH A GEAR TRAIN IN IT: a housing, a train on its floor
    # built with `assemble no`, a crank joined INTO the input gear, a lid
    # hinged to the housing — and only then `assemble_gears`. The point is
    # the ORDER: every one of those steps edits a body the train would have
    # filed. ONE loose body (the lid, left for the plan to file and joint);
    # four parts, three joints, two links, and five filed bodies — the
    # housing, the hinge pin filed with it, and the three gears.
    ("a gearbox: a train in a housing, a crank, a hinged lid, then assembled",
     1, [
         ("extrude_rectangle", {"body_name": "Housing", "length_mm": 195,
                                "width_mm": 100, "height_mm": 40,
                                "center_x_mm": 67.5}),
         ("shell_body", {"body_name": "Housing", "wall_mm": 3,
                         "open_face": "top"}),
         ("gear_train", {"teeth": "20, 40/15, 40", "module_mm": 2,
                         "angles_deg": "0,0", "frame_body": "Housing",
                         "base_z_mm": 3, "assemble": "no"}),
         ("rod", {"body_name": "Crank", "axis": "z", "start_x_mm": 10,
                  "start_y_mm": 0, "start_z_mm": 8.5, "length_mm": 21,
                  "dia_mm": 5, "operation": "new"}),
         ("combine", {"target_body": "Gear1", "tool_body": "Crank",
                      "operation": "join"}),
         ("extrude_rectangle", {"body_name": "Lid", "length_mm": 195,
                                "width_mm": 100, "height_mm": 3,
                                "base_z_mm": 40, "center_x_mm": 67.5}),
         ("hinge", {"base_body": "Housing", "lid_body": "Lid",
                    "edge": "max_y", "pin_dia_mm": 4}),
         ("assemble_gears", {"frame_body": "Housing",
                             "gears": "Gear1,Gear2,Gear3",
                             "fixed_bodies": "HingePin"}),
     ], {"components": 4, "joints": 3, "component_bodies": 5,
         "motion_links": 2}),
    # ONE loose body and NO parts, which is the whole assertion: this group
    # files a part and then takes it apart again, so a correct run ends with
    # the geometry back where every other action can reach it.
    #
    # It exists because filing is a ONE-WAY DOOR for the other 15 actions —
    # they all find their body in `root.bRepBodies`, and `make_component`
    # moves it out. That matters most on a REBUILD: `build_and_review` runs
    # analysis, then critique, then builds again on the same document, so a
    # design that has filed its parts meets this every time a reviewer asks
    # for a change.
    #
    # THE FOURTH STEP IS THE POINT. Unfiling that "worked" while leaving the
    # bodies inside the component reports success and sends the next step
    # back to `no body named X`; the fillet afterwards is what proves the body
    # is genuinely reachable again rather than merely reported as such.
    ("an assembly taken apart again: file a part, unfile it, then edit it", 1, [
        ("extrude_rectangle", {"body_name": "Panel", "length_mm": 50,
                               "width_mm": 30, "height_mm": 8}),
        ("make_component", {"component_name": "PanelUnit",
                            "body_names": "Panel"}),
        ("unfile_component", {"component_name": "PanelUnit"}),
        ("fillet_edges", {"body_name": "Panel", "radius_mm": 2}),
    ]),
    # ONE. An arbitrary outline is the shape nothing in this catalog could
    # build — a rectangle, a regular N-gon, a circle and an obround slot were
    # the whole vocabulary — and it is also the one whose failure is silent:
    # the extrude is exactly the outline's area times the height, so a profile
    # drawn at the wrong scale or mirrored builds cleanly, reports success and
    # is caught only by that comparison. TWO would mean the loop closed into
    # more than one region, which is what `profile_of` refuses.
    ("an arbitrary outline: a tab with an arced flank, then a rounded plate",
     2, [
         ("extrude_outline", {"body_name": "Tab",
                              "outline_mm": "0,0; 40,0; 40,30; 20,45,-10; 0,30",
                              "height_mm": 6}),
         # Rounded through round_poly rather than by chasing addFillet, and
         # standing on the tab so a second body is genuinely a second body
         # rather than two solids occupying each other.
         ("extrude_outline", {"body_name": "Cap",
                              "outline_mm": "-30,-20; 30,-20; 30,20; -30,20",
                              "height_mm": 5, "corner_r_mm": 6,
                              "base_z_mm": 6}),
     ]),
    # ONE, and the volume is exact: a revolved straight segment is a conical
    # frustum with a closed-form volume, so the whole stepped silhouette's is
    # too. A bottle with a shoulder and a neck is precisely what
    # revolve_profile (one frustum) and revolve_curved_profile (one curve)
    # cannot state.
    ("a stepped silhouette: foot, body, shoulder, neck", 1, [
        ("revolve_outline", {"body_name": "Bottle",
                             "stations_mm": "30,0; 30,120; 14,150; 14,180"}),
    ]),
    # ONE, and this is the group that puts the CONTOUR BOTTLE in front of real
    # Fusion — a silhouette that is both stepped AND curved, which neither
    # revolve_profile (one frustum) nor revolve_curved_profile (one curve from
    # foot to rim) can state and which this action refused outright until the
    # station list grew a bulge.
    #
    # Three of its six runs curve: the heel swells out, the belly waists in,
    # the shoulder swells again into a straight neck. The template asserts its
    # own volume against the closed form for a loop of lines and arcs, so what
    # this group is really asking Fusion is whether the arcs it drew are the
    # arcs the arithmetic measured. A curve that came out as its own CHORD is
    # the failure to watch for: it builds cleanly, stands the right height and
    # has a perfectly plausible bounding box — the shape this file keeps
    # meeting — and only the volume tells the two apart.
    ("a contour bottle: a silhouette that is stepped AND curved", 1, [
        ("revolve_outline", {"body_name": "Contour",
                             "stations_mm": "27,0; 31,18,2.5; 30,60,-3.5; "
                                            "32,120,4; 13,168; 13,193"}),
    ]),
    # ONE. A fluted band on a body whose diameter CHANGES across it, which is
    # every contour vessel and was until now built with a cylindrical cutter at
    # one radius: at the stated depth in exactly one place, fading off the
    # surface at one end and reaching through the wall at the other, with the
    # volume moving either way so nothing downstream could see it. The cutter
    # is a loft per flute here rather than one straight extrude, so this group
    # is asking Fusion whether an oblique cylinder cuts what the arithmetic
    # says it does. TWO would mean a flute severed the body or a rib came away.
    ("a fluted band following a taper", 1, [
        ("revolve_outline", {"body_name": "Waisted",
                             "stations_mm": "28,0; 28,20; 31.5,80; 31.5,100"}),
        ("flute_band", {"body_name": "Waisted", "count": 10,
                        "flute_dia_mm": 6, "depth_mm": 1.5,
                        "from_z_mm": 20, "to_z_mm": 80,
                        "surface_dia_bottom_mm": 56,
                        "surface_dia_top_mm": 63}),
    ]),
    # ONE. A ring on a SLOPE, where one diameter is wrong at both of its own
    # edges: the trapezoid profile is what makes the cut follow the surface.
    ("a groove turned on a sloping shoulder", 1, [
        ("revolve_outline", {"body_name": "Shoulder",
                             "stations_mm": "30,0; 30,40; 18,70; 18,90"}),
        # The two diameters are the SILHOUETTE'S OWN, at the ring's own edges:
        # the taper runs r=30 at z=40 to r=18 at z=70, so r(52) = 25.2 and
        # r(58) = 22.8. They were 55.2 and 50.4 here — the diameters at z=46
        # and z=52, one ring-width low — and the whole cutter then stood clear
        # of the material, which Fusion rejects outright rather than reporting
        # as a groove that removed nothing.
        ("groove", {"body_name": "Shoulder", "center_z_mm": 55,
                    "width_mm": 6, "depth_mm": 1.5,
                    "surface_dia_bottom_mm": 50.4,
                    "surface_dia_top_mm": 45.6}),
    ]),
    # ONE. The other half of a silhouette that flows: corners rounded INTO the
    # profile rather than chased with a finishing fillet afterwards. The two
    # corners on the AXIS must come back square — a single shared radius could
    # not leave them alone, and an arc at r=0 revolves into a solid that passes
    # through itself, so this group is what proves the per-corner form reaches
    # Fusion the way the template intends.
    ("a rounded silhouette: corners drawn into a revolve", 1, [
        ("revolve_outline", {"body_name": "Rounded",
                             "stations_mm": "30,0; 30,100; 12,120; 12,150",
                             "corner_r_mm": 6}),
    ]),
    # ONE. An ellipse is three points and only one order of them is right:
    # putting the third at the major's distance builds a CIRCLE, which has a
    # sensible bounding box and passes every measured check downstream. pi/4 x
    # major x minor x height is what tells the two apart, and this group is
    # what puts sketchEllipses — zero occurrences in this repo until now — in
    # front of real Fusion.
    ("an oval: a turned ellipse extruded", 1, [
        ("extrude_ellipse", {"body_name": "Grip", "center_x_mm": 0,
                             "center_y_mm": 0, "major_dia_mm": 40,
                             "minor_dia_mm": 24, "height_mm": 15,
                             "rotate_deg": 30}),
    ]),
    # ONE, and the count matters for the reason every cut group's does: a
    # pocket that came out of the far side or severed the block reads as a
    # perfectly healthy volume drop. What is new here is WHERE the cut lands —
    # every other cut in the catalog is sketched square to Z and driven down,
    # so a recess in the SIDE of a part was not expressible. The three faces
    # are deliberately different directions: a front pocket, a right-hand
    # round hole and an underside recess exercise all three axis pairs and
    # both signs, which is where a face picked by an extreme coordinate rather
    # than by which way it LOOKS goes wrong.
    ("cuts into three different faces of one block", 1, [
        ("extrude_rectangle", {"body_name": "Case", "length_mm": 100,
                               "width_mm": 60, "height_mm": 40}),
        ("face_pocket", {"body_name": "Case", "face": "front",
                         "center_x_mm": 0, "center_y_mm": -30,
                         "center_z_mm": 20, "length_mm": 30, "width_mm": 16,
                         "depth_mm": 5}),
        ("face_pocket", {"body_name": "Case", "face": "right",
                         "center_x_mm": 50, "center_y_mm": 0,
                         "center_z_mm": 20, "shape": "round",
                         "length_mm": 12, "depth_mm": 6}),
        ("face_pocket", {"body_name": "Case", "face": "bottom",
                         "center_x_mm": 0, "center_y_mm": 0,
                         "center_z_mm": 0, "length_mm": 60, "width_mm": 30,
                         "depth_mm": 4, "corner_r_mm": 5}),
    ]),
    # ONE. A label engraved into a face removes material and leaves the part
    # one body; a raised one adds material and, if it landed clear of the
    # surface, leaves N loose letters — which the volume gain reads as
    # healthy. The sketchTexts API is the most version-sensitive surface in
    # this catalog and this group is the only thing that can settle it.
    ("a label: engraved into a plate, then one raised on it", 1, [
        ("extrude_rectangle", {"body_name": "Badge", "length_mm": 80,
                               "width_mm": 40, "height_mm": 6}),
        ("emboss_text", {"body_name": "Badge", "text": "350 ml",
                         "center_x_mm": 0, "center_y_mm": 10,
                         "base_z_mm": 6, "cap_height_mm": 6,
                         "depth_mm": 0.5}),
        ("emboss_text", {"body_name": "Badge", "text": "M4", "mode": "raise",
                         "center_x_mm": 0, "center_y_mm": -10,
                         "base_z_mm": 6, "cap_height_mm": 6,
                         "depth_mm": 0.6}),
    ]),
    # THREE — one original and two copies, which is the whole assertion. This
    # installation's RECTANGULAR pattern returns 6 elements for a 2x1 request,
    # reproduced with no project code in the way, so the circular one is not
    # assumed to behave: `after > before` reads a ring of nine as the ring of
    # three that was planned, and only the exact count does not.
    ("a ring of three feet about the Z axis", 3, [
        ("extrude_ellipse", {"body_name": "Foot", "center_x_mm": 40,
                             "center_y_mm": 0, "major_dia_mm": 24,
                             "minor_dia_mm": 14, "height_mm": 8}),
        ("pattern_circular", {"body_name": "Foot", "count": 3, "axis": "z",
                              "angle_deg": 360}),
    ]),
    # ONE, and this group is the only thing that can settle whether a hole can
    # be put in a round side at all. `hole` and `face_pocket` both sketch on a
    # FLAT face, and a solid of revolution has none on its side, so this is
    # the first action in the catalog to drill along a direction that is
    # neither an origin axis nor the normal of some plane a sketch could sit
    # on. It gets there by sweeping ONE cutter in the xZ meridian and
    # patterning the rest round — a composition of `sweep_handle`'s path idiom
    # with `pattern_circular`'s, neither of which has been run TOGETHER.
    #
    # TWO is what a cutter that missed the body leaves: the combine consumes
    # only the tools that met the target, and a cutter aimed into open air
    # stays behind as a loose solid. That is the same silent-success shape
    # `groove` left as a floating ring.
    #
    # The bowl runs Ø60 at z=0 to Ø90 at z=50, so r(z) = 30 + 0.3 z: Ø66 at
    # z=10 and Ø84 at z=40, which is what the band states. Those are the
    # body's OWN diameters at the two heights the holes land, not the widest
    # section — the mistake that put `groove`'s raised band 2.6 mm clear of
    # the material and left it floating.
    #
    # The wall is 3 and the holes run 5 mm in ALONG THE NORMAL, which on this
    # 16.7 deg slope crosses 3.13 mm of wall — so every one of the 16 must
    # break through, and the template's genus count is what says they did.
    ("a perforated bowl: holes drilled through a round side", 1, [
        ("revolve_profile", {"body_name": "Bowl", "rim_dia_mm": 90,
                             "foot_dia_mm": 60, "height_mm": 50}),
        ("shell_body", {"body_name": "Bowl", "wall_mm": 3,
                        "open_face": "top"}),
        ("perforate_surface", {"body_name": "Bowl", "hole_dia_mm": 4,
                               "count": 8, "from_z_mm": 10, "to_z_mm": 40,
                               "surface_dia_bottom_mm": 66,
                               "surface_dia_top_mm": 84, "depth_mm": 5,
                               "rings": 2, "through": "yes"}),
    ]),
    # ONE, and both directions in the same group. `flute_band` already runs
    # flutes of CONSTANT section across a band; what this action adds is a rib
    # whose height is stated at EACH END, so 0 at one of them makes it fade
    # into the surface — the converging rib nothing could build.
    #
    # TWO is what a rib that never met the body leaves. Its feet are buried
    # 1 mm into the material precisely so the join fuses, and `ATTACHMENT`'s
    # own rule is why: two solids that merely touch along a face are still two
    # solids, and the join reports success either way. The volume still rises,
    # because the ribs that DID land raised it.
    #
    # The boss runs Ø60 at z=0 to Ø30 at z=60, so r(z) = 30 - z/4: Ø40 at
    # z=40, Ø37.5 at z=45 and Ø31 at z=58. Those are the body's OWN diameters
    # at the heights each band lands, not the widest section.
    ("a ribbed boss: fins that fade out, then a band of grooves", 1, [
        ("revolve_profile", {"body_name": "Boss", "rim_dia_mm": 30,
                             "foot_dia_mm": 60, "height_mm": 60}),
        # Standing 10 mm proud at the foot and NOTHING at the top: the rib
        # runs out into the surface rather than stopping in a step, which is
        # the whole point of stating a height at each end.
        ("radial_ribs", {"body_name": "Boss", "count": 6, "from_z_mm": 0,
                         "to_z_mm": 40, "surface_dia_bottom_mm": 60,
                         "surface_dia_top_mm": 40, "thickness_mm": 4,
                         "height_bottom_mm": 10, "height_top_mm": 0,
                         "operation": "raise"}),
        # And the same action the other way up, on the plain shoulder above
        # the ribs. A groove 2 mm deep into a SOLID boss opens no passage, so
        # the template's genus check must stay quiet — a groove band that cut
        # through a wall would read as a perfectly healthy volume drop.
        ("radial_ribs", {"body_name": "Boss", "count": 8, "from_z_mm": 45,
                         "to_z_mm": 58, "surface_dia_bottom_mm": 37.5,
                         "surface_dia_top_mm": 31, "thickness_mm": 3,
                         "height_bottom_mm": 2, "height_top_mm": 2,
                         "operation": "cut"}),
    ]),
    # ONE, and both tilts on the same block. CLAUDE.md's own audit of
    # SIGNATURE_MOVES found this inexpressible — "no action cuts on a slant,
    # and the only construction plane either cheatsheet teaches is
    # setByOffset" — so a slanted top or a wedged foot was reachable by
    # neither an action nor a taught recipe.
    #
    # TWO is a plane that cut the block into pieces rather than trimming it,
    # which is what a wedge narrower than the body does at one end.
    #
    # The two cuts do not meet: the block runs z 0..80, the first takes the
    # top off above z 63.6..76.4 and the second the foot off below z 14.6..25.4.
    # They tilt about DIFFERENT axes, so a template that sketched both on the
    # same plane builds the second one across the block instead of along it.
    ("a block trimmed on a slant: a leaning top, then a wedged foot", 1, [
        ("extrude_rectangle", {"body_name": "Block", "length_mm": 60,
                               "width_mm": 40, "height_mm": 80}),
        ("angled_cut", {"body_name": "Block", "center_z_mm": 70,
                        "angle_deg": 12, "tilt_about": "y",
                        "keep": "below"}),
        # Keeping the side ABOVE is what makes a wedged foot rather than a
        # slanted top, and it is the branch that puts the cutter underneath
        # the part instead of over it.
        ("angled_cut", {"body_name": "Block", "center_z_mm": 20,
                        "angle_deg": 15, "tilt_about": "x",
                        "keep": "above"}),
    ]),
]


def catalog_script(steps) -> str:
    """One bridge script running *steps* in a scratch document, reporting each.

    Every action gets its own try/except so a failure names the action instead
    of taking the whole group with it, and the scratch document is closed in a
    `finally` either way — a selftest that leaves a document open has broken its
    own promise that the user's design is never touched.

    `design` and `root` are REBOUND after the scratch document is created. The
    add-in injects them from the design it captured before the script ran, so a
    template using them would otherwise build into the user's own document —
    the same handle-staleness CLAUDE.md records for the fresh-document script.
    """
    blocks = []
    for action_id, args in steps:
        code = fusion_actions.render(fusion_actions.get(action_id), args)
        blocks.append(
            "    try:\n"
            + _indent(code, "        ")
            + f"        print('ACTION OK {action_id}')\n"
            "    except Exception as exc:\n"
            f"        print('ACTION FAIL {action_id} ' + str(exc)[:160])\n")
    # Printed INSIDE the try, after every action, so a group that raised part
    # way through reports no count at all rather than a misleading one.
    #
    # FOUR COUNTS, NOT ONE, BECAUSE ROOT BODIES STOPPED BEING THE WHOLE STORY.
    # `make_component` moves bodies OUT of the root, so a root count is the one
    # number an assembly group is expected to drive to zero — and on its own it
    # cannot tell "both parts were filed correctly" from "nothing was ever
    # built". COMPBODIES is what closes that: the geometry has to still exist
    # somewhere. COMPONENTS and JOINTS are the assembly itself, and they are
    # the only witnesses to it — two parts hinged together and two parts merely
    # sitting next to each other are the same bodies in the same places.
    #
    # Every group reports all four whether or not it declares them, and the
    # undeclared ones are asserted to be ZERO. That direction matters: a
    # template that quietly created a component would otherwise be invisible.
    blocks.append(
        "    print('BODIES ' + str(root.bRepBodies.count))\n"
        "    try:\n"
        "        _occs = list(root.allOccurrences)\n"
        "    except Exception:\n"
        "        _occs = []\n"
        "    print('COMPONENTS ' + str(len(_occs)))\n"
        "    _cb = 0\n"
        "    for _o in _occs:\n"
        "        try:\n"
        "            _cb += _o.bRepBodies.count\n"
        "        except Exception:\n"
        "            pass\n"
        "    print('COMPBODIES ' + str(_cb))\n"
        "    try:\n"
        "        print('JOINTS ' + str(root.joints.count))\n"
        "    except Exception:\n"
        "        print('JOINTS ?')\n"
        # A FIFTH COUNT, for the relationship between JOINTS. Two gears jointed
        # to a frame and two gears whose joints are linked are the same bodies,
        # parts and joints; only the link says the teeth drive each other.
        "    try:\n"
        "        print('LINKS ' + str(root.motionLinks.count))\n"
        "    except Exception:\n"
        "        print('LINKS ?')\n")
    return (
        "nd = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)\n"
        "try:\n"
        "    design = adsk.fusion.Design.cast(app.activeProduct)\n"
        "    root = design.rootComponent\n"
        + "".join(blocks)
        + "finally:\n"
        "    nd.close(False)\n"
        "    print('SCRATCH CLOSED active=' + app.activeDocument.name)\n")


def check_catalog() -> None:
    """Execute every catalog template against real Fusion.

    Action ids are printed BARE, never as `[hole]`. `record` prints through
    rich, which parses square brackets as markup — a label reading
    "[chamfer_edges] built" renders as " built" with the one word that
    identifies the action silently removed. Found by a test asserting the name
    was in the output; the report looked fine until then.
    """
    llm.console.print("\n[bold]Action catalog[/]")
    attempted = set()
    for group in CATALOG_GROUPS:
        # A 4th element is the ASSEMBLY expectation and is optional, so every
        # group written before components existed is unchanged and still means
        # what it said. What it does not mean is "unchecked": an absent key
        # defaults to 0 below, so a group that never mentions components is
        # asserting that it makes none.
        label, expect_bodies, steps = group[0], group[1], group[2]
        expect_asm = group[3] if len(group) > 3 else {}
        script = catalog_script(steps)
        ok, response = run(script, label)
        out = response.get("stdout", "")
        if ok:
            record(PASS if "SCRATCH CLOSED" in out else FAIL,
                   f"  the scratch document was closed again ({label[:22]}…)",
                   "the user's own design is never touched")
        for action_id, _ in steps:
            attempted.add(action_id)
            if not ok:
                record(FAIL, f"  {action_id} never ran",
                       "the group script failed before reaching it")
                continue
            fail = next((ln for ln in out.splitlines()
                         if ln.startswith(f"ACTION FAIL {action_id} ")), None)
            if fail:
                record(FAIL, f"  {action_id} raised in Fusion",
                       fail[len(f"ACTION FAIL {action_id} "):][:140])
            else:
                record(PASS if f"ACTION OK {action_id}" in out else FAIL,
                       f"  {action_id} built",
                       "" if f"ACTION OK {action_id}" in out
                       else "no result line — the script stopped earlier")

        # The OUTCOME, as against "nothing raised". Reported once per group
        # rather than per action because the count is a property of what the
        # group built together, and a template that quietly split a body shows
        # up here and nowhere else.
        if ok:
            counted = next((ln.split()[1] for ln in out.splitlines()
                            if ln.startswith("BODIES ")), None)
            if counted is None:
                record(FAIL, f"  {label[:24]}… left no body count",
                       "the group raised before it could be read")
            elif counted != str(expect_bodies):
                record(FAIL, f"  {label[:24]}… left {counted} bodies, "
                             f"expected {expect_bodies}",
                       "every action reported success, so something built the "
                       "WRONG THING quietly — a shell that removed a side "
                       "rather than a cap, or a join that did nothing")
            else:
                record(PASS, f"  {label[:24]}… left {expect_bodies} "
                             f"bod{'y' if expect_bodies == 1 else 'ies'}")

            # The assembly, by the same rule and for the same reason. Each of
            # these is a COUNT — certain rather than estimated, needing no
            # measurement anybody has to trust — which is what let the body
            # count catch the shell bug where "the action did not raise" could
            # not. `make_component` reporting success while the move silently
            # did nothing looks identical from inside the script.
            for key, marker, blurb in (
                    ("components", "COMPONENTS", "parts in the assembly"),
                    ("joints", "JOINTS", "stated relationships between parts"),
                    ("motion_links", "LINKS",
                     "motion links tying one joint to another"),
                    ("component_bodies", "COMPBODIES",
                     "geometry that ended up inside those parts")):
                want = expect_asm.get(key, 0)
                got = next((ln.split()[1] for ln in out.splitlines()
                            if ln.startswith(marker + " ")), None)
                if got is None:
                    record(FAIL, f"  {label[:24]}… reported no {marker}",
                           "the group raised before it could be read, or the "
                           "add-in predates the assembly export")
                elif got != str(want):
                    record(FAIL, f"  {label[:24]}… has {got} {blurb}, "
                                 f"expected {want}",
                           "every action reported success, so the assembly was "
                           "built WRONG quietly — a move that did nothing, or "
                           "a joint that never landed")
                else:
                    record(PASS, f"  {label[:24]}… has {want} {blurb}")

    # The same discipline `test_actions` applies to SAMPLE: an action nobody
    # wrote a fixture for is silently unverified, which is how seven templates
    # reached `main` having never been executed.
    missing = sorted(set(fusion_actions.ids()) - attempted)
    record(PASS if not missing else FAIL,
           "every catalog action is exercised here",
           f"never executed: {', '.join(missing)}" if missing else "")


def record(status, label, detail=""):
    _results.append((status, label, detail))
    colour = {PASS: llm.STYLE_SUCCESS, FAIL: llm.STYLE_FAILURE}.get(status, llm.STYLE_DIM)
    llm.console.print(f"  [{colour}]{status}[/]  {label}"
                      + (f"  [{llm.STYLE_DIM}]{detail}[/]" if detail else ""))
    return status == PASS


def run(script, label):
    """Send *script* through the real bridge. Returns (ok, response)."""
    response = llm.run_script_in_fusion(script)
    if response.get("status") != "success":
        error = (response.get("error") or "").strip().splitlines()
        record(FAIL, label, error[-1][:140] if error else "failed with no error text")
        return False, response
    return True, response


def _parse_measurements(stdout: str) -> dict:
    """Pull the `MEASURED <name> zmin=.. zmax=.. fill=.. foot=..` lines.

    The measuring happens inside the script because the bodies live in a scratch
    document that is closed before the response is written — so the state in the
    response describes the user's document, not the test geometry.
    """
    out = {}
    for match in re.finditer(
            r"MEASURED (\w+) zmin=(-?[\d.]+) zmax=(-?[\d.]+) "
            r"fill=(-?[\d.]+) foot=(-?[\d.]+)", stdout):
        name, zmin, zmax, fill, foot = match.groups()
        out[name] = {"zmin": float(zmin), "zmax": float(zmax),
                     "fill": float(fill), "foot": float(foot)}
    return out


def list_models(key: str) -> set:
    """Model ids the endpoint offers. Separate so tests can substitute it.

    Kept out of check_provider() so the test suite never makes a real network
    call — it would be slow, flaky, and spend the user's API quota to assert
    something about our own reporting.
    """
    from openai import OpenAI
    client = OpenAI(base_url=llm.NVIDIA_BASE_URL, api_key=key)
    return {m.id for m in client.models.list().data}


#: Where a `hinge` on each side puts its axis, for the box this check builds:
#: an 80 x 60 x 43 base with a Ø4 pin, so the knuckle OD is 2 x (4 + 2 x 0.35)
#: = 9.4 and the axis stands (OD / 2 + gap) = 5.1 outside the face it runs
#: along. The origin is NOT read back out of the template's own printed line:
#: a wrong one here is caught anyway, because `joint` refuses a joint whose
#: two geometries do not coincide ("neither part may have moved").
HINGE_SIDES = {
    "min_y": ("x", (0.0, -35.1, 43.0), 70.0),
    "max_y": ("x", (0.0, 35.1, 43.0), 70.0),
    "min_x": ("y", (-45.1, 0.0, 43.0), 50.0),
    "max_x": ("y", (45.1, 0.0, 43.0), 50.0),
}

#: Drive the joint and report where the LID actually went.
#:
#: The whole point is that it MOVES something. Every earlier check of the
#: opening sign compared `hinge_opens_positive` with the identical expression
#: inside the `hinge` template and called the agreement a verification — so a
#: reversed hinge passed every test this project had, and was found by a
#: person watching a lid swing into its own box.
HINGE_DRIVE_TAIL = """    import math as _math
    _j = root.joints.item(0)
    _m = _j.jointMotion
    _lid = root.occurrences.itemByName('LidUnit:1')
    print('MOVER ' + _j.occurrenceOne.name)

    def _top():
        # Re-fetched every time. A joint moves the occurrence's TRANSFORM, and
        # a handle taken once does not necessarily report the new box.
        adsk.doEvents()
        _o = root.occurrences.itemByName('LidUnit:1')
        _b = _o.boundingBox
        return (_b.maxPoint.z * 10) if _b else 0.0

    # THE FIRST READ IS DISCARDED, and that is a measured fact rather than a
    # superstition. The first bounding-box read taken straight after the joint
    # is created comes back 0.0 on this Fusion, on all four sides (measured
    # 2026-09-18) — and scored as a height it means "the lid did not rise", so
    # every side reported the same direction and two of four good sides were
    # called reversed. That is a measurement that could not be taken being
    # read as a verdict: the D0 rule, broken by the check written to enforce
    # it. One throwaway read settles it; everything after it is real.
    _ = _top()
    _rest = _top()
    _m.rotationValue = _math.radians(45)
    _pos = _top()
    _m.rotationValue = _math.radians(-45)
    _neg = _top()
    _m.rotationValue = 0.0
    print('TOPS %.2f %.2f rest %.2f' % (_pos, _neg, _rest))
    # UNMEASURED IS ITS OWN ANSWER, never a direction. A zero or absent box,
    # or a lid that did not move at all, says the probe failed — not that the
    # hinge opens the other way.
    if _rest <= 0.0 or _pos <= 0.0 or _neg <= 0.0:
        print('HINGE_UNMEASURED a bounding box read back as zero or absent')
    elif abs(_pos - _neg) < 1.0:
        print('HINGE_UNMEASURED the lid did not move: +45 and -45 agree')
    else:
        print('OPENS_POSITIVE ' + str(_pos > _neg))
"""


def hinge_direction_steps(edge):
    """The catalog calls that build a hinged box on *edge*, LID NAMED FIRST."""
    axis, origin, span = HINGE_SIDES[edge]
    return [
        ("extrude_rectangle", {"body_name": "Box", "length_mm": 80,
                               "width_mm": 60, "height_mm": 43}),
        ("shell_body", {"body_name": "Box", "wall_mm": 3,
                        "open_face": "top"}),
        ("extrude_rectangle", {"body_name": "Lid", "length_mm": 80,
                               "width_mm": 60, "height_mm": 4,
                               "base_z_mm": 43}),
        ("hinge", {"base_body": "Box", "lid_body": "Lid", "edge": edge,
                   "pin_dia_mm": 4, "knuckles": 5, "span_mm": span,
                   "clearance_mm": 0.35, "gap_mm": 0.4, "wall_mm": 3,
                   "pin_name": "Pin"}),
        ("make_component", {"component_name": "BoxUnit", "body_names": "Box",
                            "grounded": "yes"}),
        ("make_component", {"component_name": "LidUnit", "body_names": "Lid"}),
        # THE LID IS NAMED FIRST, which is what `hinge` now prints and what
        # makes its sign true. Fusion turns a revolute joint's first part, so
        # naming the base first inverts the direction on every side — measured
        # 2026-09-18, 4 of 4 both ways.
        ("joint", {"joint_name": "LidHinge", "component_one": "LidUnit",
                   "component_two": "BoxUnit", "motion": "revolute",
                   "origin_x_mm": origin[0], "origin_y_mm": origin[1],
                   "origin_z_mm": origin[2], "axis": axis}),
    ]


def check_hinge_direction() -> None:
    """A hinge opens the way the printed sign says — DRIVEN, not asserted.

    `hinge_opens_positive(edge)` is what `_joint_limit_sign_findings` judges a
    plan's `[joint_limit]` against, and what the `hinge` template prints for
    the builder. Until this existed, nothing had ever turned one of these
    joints: the two statements of the rule were the same expression, so they
    agreed with each other whatever they said.
    """
    llm.console.print("\n[bold]A hinge opens the way the sign says[/]")
    for edge in fusion_actions.HINGE_EDGES:
        claimed = fusion_actions.hinge_opens_positive(edge)
        script = catalog_script(hinge_direction_steps(edge))
        # The driving tail runs INSIDE the same try, before the scratch
        # document is closed, so it sees the assembly the steps just built.
        script = script.replace("    print('BODIES '",
                                HINGE_DRIVE_TAIL + "    print('BODIES '")
        ok, response = run(script, f"hinge on {edge}: build and drive it")
        if not ok:
            continue
        out = response.get("stdout", "")
        failed = [ln for ln in out.splitlines() if ln.startswith("ACTION FAIL")]
        if failed:
            record(FAIL, f"{edge}: the assembly did not build", failed[0][:150])
            continue
        line = next((ln for ln in out.splitlines()
                     if ln.startswith("OPENS_POSITIVE")), "")
        tops = next((ln for ln in out.splitlines()
                     if ln.startswith("TOPS")), "")
        mover = next((ln for ln in out.splitlines()
                      if ln.startswith("MOVER")), "")
        # UNMEASURED IS REPORTED, NEVER SCORED. A probe that could not read the
        # lid back says so; treating its silence as a direction is what made
        # this check report two sides as reversed when nothing was wrong with
        # them (2026-09-18).
        unmeasured = next((ln for ln in out.splitlines()
                           if ln.startswith("HINGE_UNMEASURED")), "")
        if unmeasured:
            record(FAIL, f"{edge}: the hinge could not be measured",
                   unmeasured[len("HINGE_UNMEASURED "):]
                   + " — this says the probe failed, NOT that the hinge is "
                     "reversed")
            continue
        if not line:
            record(FAIL, f"{edge}: the joint could not be driven",
                   "no OPENS_POSITIVE line — the joint or the lid was not found")
            continue
        measured = line.split()[1] == "True"
        record(PASS if measured == claimed else FAIL,
               f"{edge}: opens at {'POSITIVE' if claimed else 'NEGATIVE'} "
               f"angles, as hinge_opens_positive says",
               f"{mover}; lid top at +45/-45 = {tops[5:]}"
               + ("" if measured == claimed else
                  "  ← DRIVEN THE OTHER WAY: the lid swings into the box"))


def check_gear_train() -> None:
    """A gear train turns together — DRIVEN, with the collision seen to fire.

    Three things, each a number read off the real assembly: the second and
    third gears move by exactly the ratio their tooth counts give (-2/3 and
    +4/3 of the first, so the link direction is right and the middle gear
    reverses it once each way); no two meshing gears share volume at any of
    six angles out to 200 deg; and with one link's direction FLIPPED the first
    pair does collide — which is what makes a zero overlap evidence rather
    than silence.
    """
    llm.console.print("\n[bold]A gear train turns together[/]")
    for label, steps, names in (
            ("composed", GEAR_TRAIN_STEPS, GEAR_NAMES_COMPOSED),
            ("gears filed first, frame ungrounded", GEAR_TRAIN_GEARS_FIRST,
             GEAR_NAMES_COMPOSED),
            ("gear_train", GEAR_TRAIN_MACRO, GEAR_NAMES_MACRO)):
        _drive_gear_train(label, steps, names)


def _drive_gear_train(label, steps, names) -> None:
    script = catalog_script(steps)
    script = script.replace("    print('BODIES '",
                            gear_drive_tail(names) + "    print('BODIES '")
    ok, response = run(script, f"gear train ({label}): build and drive it")
    if not ok:
        return
    out = response.get("stdout", "")
    failed = [ln for ln in out.splitlines() if ln.startswith("ACTION FAIL")]
    if failed:
        record(FAIL, f"{label}: the gear train did not build", failed[0][:150])
        return

    def _num(tag):
        line = next((ln for ln in out.splitlines()
                     if ln.startswith(tag + " ")), None)
        try:
            return float(line.split()[1]) if line else None
        except ValueError:
            return None

    err, ov, flipped = (_num("GEAR_RATIO_ERR"), _num("GEAR_OVERLAP"),
                        _num("GEAR_FLIPPED_OVERLAP"))
    gap = _num("GEAR_MIN_GAP")
    if err is None or ov is None or flipped is None:
        record(FAIL, f"{label}: the gear train could not be driven",
               "no GEAR_* lines — the joints or the links were not found")
        return
    record(PASS if err < 1e-3 else FAIL,
           f"{label}: driving the first gear turns the second -2/3 and the third +4/3",
           f"worst error {err:.6f} deg")
    record(PASS if ov <= 0.01 else FAIL,
           f"{label}: the teeth never touch, turned through 200 deg",
           f"worst overlap {ov:.4f} mm3")
    record(PASS if gap is not None and gap >= 0.3 else FAIL,
           f"{label}: every gear runs clear of its frame, though stated flush on it",
           f"smallest gear-to-frame distance {gap} mm (0.35 is the axle's "
           f"own fit; 0 is a gear printed welded to its plate)")
    grounded, pinned = _num("GEAR_FRAME_GROUNDED"), _num("GEAR_PINNED")
    record(PASS if grounded == 1 and pinned == 0 else FAIL,
           f"{label}: the frame is grounded and no gear is pinned, so the "
           f"base cannot move with the gears",
           f"frame grounded {grounded}, gears fixed {pinned} (an ungrounded "
           f"frame, or a gear Fusion pinned as the first part made, swings "
           f"the whole base when a gear is dragged)")
    record(PASS if flipped > 1.0 else FAIL,
           f"{label}:   ...and DO collide with a link reversed, so that is evidence",
           f"{flipped:.2f} mm3 at a quarter pitch"
           + ("" if flipped > 1.0 else "  ← the overlap measurement is blind"))


def check_provider(lister=None) -> None:
    """Confirm a key is set and the three configured models still exist."""
    lister = lister or list_models
    key = os.environ.get("NVIDIA_API_KEY") or os.environ.get("NVIDIA_API_TOKEN")
    if not record(PASS if key else FAIL, "an NVIDIA API key is configured",
                  "" if key else "set NVIDIA_API_KEY in .env — see .env.example"):
        record(INFO, "skipping the model check", "no key to check with")
        return
    wanted = {
        "NVIDIA_MODEL (reasoning agents)": llm.MODEL,
        "NVIDIA_CODE_MODEL (builders)":    llm.CODE_MODEL,
        "NVIDIA_VISION_MODEL (review)":    llm.VISION_MODEL,
    }
    try:
        available = lister(key)
    except Exception as exc:                # noqa: BLE001 — report, don't abort
        record(FAIL, "could not list models from the endpoint", str(exc)[:120])
        return
    record(PASS, "the endpoint is reachable", f"{len(available)} models listed")
    for label, model in wanted.items():
        ok = model in available
        record(PASS if ok else FAIL, f"{label} is available",
               model if ok else f"{model} is NOT in the catalogue — it may be "
                                "retired; pick a replacement at "
                                "https://build.nvidia.com")


def coverage_report() -> str:
    """What running this WOULD check, without needing Fusion at all.

    Every claim in CLAUDE.md about which actions have been executed against
    real Fusion is written by hand, and a hand-written list of what the
    catalog holds has already gone stale twice. This is the half of that
    question the code can answer on its own: which actions a group covers,
    and what each group asserts about the result. The other half — whether
    anyone has actually RUN it — is history and stays prose.

    Deliberately reachable without `ensure_fusion_ready()`, because the person
    deciding whether it is worth opening Fusion is exactly the person who
    cannot run it yet.
    """
    by_action: dict[str, list[str]] = {}
    lines = ["Fusion self-test coverage — what a real run would check", ""]
    for group in CATALOG_GROUPS:
        label, expect_bodies, steps = group[0], group[1], group[2]
        expect_asm = group[3] if len(group) > 3 else {}
        ids = [step[0] for step in steps]
        for action_id in ids:
            by_action.setdefault(action_id, []).append(label)
        extra = f", {expect_asm}" if expect_asm else ""
        lines.append(f"  {label}")
        lines.append(f"      expects {expect_bodies} loose body/bodies{extra}")
        lines.append(f"      {' -> '.join(ids)}")
    missing = sorted(set(fusion_actions.ids()) - set(by_action))
    lines += ["", f"{len(by_action)} of {len(fusion_actions.ids())} catalog "
                  f"actions are covered by a group."]
    if missing:
        lines.append(f"  NOT COVERED, so a real run would say nothing about "
                     f"them: {missing}")
    lines += ["",
              "Coverage is not verification. Whether any of this has been RUN "
              "against real",
              "Fusion is history, not code — see CLAUDE.md. Open Fusion and "
              "run this without",
              "--coverage to find out."]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", action="store_true",
                        help="print what a real run would check, and exit — "
                             "needs no Fusion")
    args = parser.parse_args()
    if args.coverage:
        print(coverage_report())
        return 0

    llm.console.print("\n[bold]Athena Fusion self-test[/]")
    llm.console.print(f"[{llm.STYLE_DIM}]Test geometry is built in a scratch "
                      f"document and closed without saving — your open design is "
                      f"never touched.[/]\n")
    try:
        llm.ensure_fusion_ready()
    except llm.PipelineError as exc:
        llm.console.print(f"[{llm.STYLE_FAILURE}]{exc}[/]")
        return 1

    # ── 0. the provider, because a retired model looks like a broken pipeline ──
    # NVIDIA retires models outright (410 Gone with an EOL date), and this
    # project has already lost three coder models in succession that way. Left
    # unchecked, that failure surfaces mid-run as an opaque error and sends you
    # debugging the pipeline instead of the config, so it is checked first.
    llm.console.print("[bold]Provider[/]")
    check_provider()

    # ── 1. the injected namespace the agents are promised ────────────────
    llm.console.print("\n[bold]Injected helpers[/]")
    names = sorted(llm.FUSION_SCRIPT_GLOBALS)
    ok, response = run(HELPER_PROBE % (names,),
                       "helpers are available to scripts")
    if ok:
        line = next((ln for ln in response.get("stdout", "").splitlines()
                     if ln.startswith("MISSING:")), "MISSING:")
        missing = [n for n in line[len("MISSING:"):].split(",") if n]
        record(PASS if not missing else FAIL,
               "every name in llm.FUSION_SCRIPT_GLOBALS is injected",
               f"missing: {missing}" if missing else ", ".join(names))
        if missing:
            # "RUNNING", never "installed", and Stop/Run before the reinstall —
            # see the footer of main() for the run that made the distinction
            # concrete for the second time.
            record(INFO, "→ the add-in Fusion is RUNNING is behind this "
                         "checkout",
                   "stop and re-run 'Athena Action Runner' in Fusion first; "
                   "reinstall only if that does not fix it")

    # ── 1a. every catalog template, EXECUTED ─────────────────────────────
    # Directly after the helper check, because every template calls mm(), p3d(),
    # poly(), profile_of() or val_mm() — so a missing helper explains a catalog
    # failure and reading them the other way round wastes the diagnosis.
    check_catalog()

    # ── 1a-ii. and the hinge opens the way its printed sign says ─────────
    # Immediately after the catalog, because it reuses the same scratch-document
    # machinery and a broken `hinge` explains a failure here. This is the only
    # check in the suite that DRIVES a joint rather than counting what a script
    # built — see its docstring for the reversed hinge that made it necessary.
    check_hinge_direction()

    # ── 1a-iii. and a gear train turns as one mechanism ──────────────────
    # The only check that drives MORE than one joint: two motion links carry
    # the first gear's rotation through the train, and the teeth are measured
    # for collisions at every angle.
    check_gear_train()

    # ── 1b. a run starts from a clean sheet ──────────────────────────────
    # Building on the previous run's leftovers is the largest error class in
    # this project's logs (see CLAUDE.md), and llm.FRESH_DOCUMENT_SCRIPT is
    # what stops it. Everything it does is Fusion-side, so this is the only
    # place it can be checked. Driven against the SHIPPED constant rather than
    # a copy, so the two cannot drift.
    #
    # Both scratch documents are held in local variables and closed in the
    # finally, and the add-in's own design handle points at the user's document
    # throughout — it is never the one being closed.
    llm.console.print("\n[bold]A run starts from a clean sheet[/]")
    probe = FRESH_DOCUMENT_PROBE.format(
        script=_indent(llm.FRESH_DOCUMENT_SCRIPT, "    "))
    ok, response = run(probe, "the fresh-document script runs in Fusion")
    if ok:
        out = response.get("stdout", "")
        record(PASS if "ALREADY EMPTY" in out else FAIL,
               "an empty document is left alone",
               "otherwise every run costs the user a new tab for nothing")
        record(PASS if "MOVED TO A NEW DOCUMENT" in out else FAIL,
               "a document holding a previous run's work is moved out of",
               next((ln for ln in out.splitlines()
                     if ln.startswith("MOVED")), "no MOVED line"))
        record(PASS if "MOVED_IS_ACTIVE True" in out else FAIL,
               "the new document is the ACTIVE one",
               "every later bridge request re-casts from app.activeProduct, so "
               "the build lands in the wrong document if this is False")
        record(PASS if "MOVED_IS_EMPTY True" in out else FAIL,
               "...and it is empty — no parameters, no timeline, no bodies")
        record(PASS if "LEFT_INTACT True" in out else FAIL,
               "the document it left still holds everything it had",
               "a design tool does not get to delete what the user had open")
        record(PASS if "SCRATCH CLOSED" in out else FAIL,
               "both scratch documents were closed again",
               "the user's own design was never touched")

    # ── 2. poly() closes a profile; profile_of() explains an open one ────
    llm.console.print("\n[bold]Sketch helpers[/]")
    ok, response = run(
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "s.name = 'SelfTestClosed'\n"
        "poly(s, [(0, 0), (30, 0), (30, 100), (0, 100)])\n"
        "print('PROFILES:%d' % s.profiles.count)",
        "poly() draws a closed loop")
    if ok:
        count = next((ln.split(":")[1] for ln in response.get("stdout", "").splitlines()
                      if ln.startswith("PROFILES:")), "0")
        record(PASS if int(count) > 0 else FAIL,
               "poly() produces a usable profile", f"profiles = {count}")

    response = llm.run_script_in_fusion(
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "s.name = 'SelfTestOpen'\n"
        "s.sketchCurves.sketchLines.addByTwoPoints(p3d(0, 0), p3d(30, 0))\n"
        "profile_of(s)")
    error = (response.get("error") or "")
    record(PASS if "closed loop" in error else FAIL,
           "profile_of() explains an open loop rather than an index error",
           error.strip().splitlines()[-1][:100] if error else "no error raised")

    # ── 2a. the loop helpers that can draw a CURVE ───────────────────────
    # arc_poly / round_poly / mirror_poly are plane geometry and are proved
    # against a fake in tests/test_addin_helpers.py — what only a live Fusion
    # can settle is whether the curves they draw actually CLOSE into the one
    # profile they promise. All three in one scratch document, closed again.
    ok, response = run(
        "orig = app.activeDocument\n"
        "nd = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)\n"
        "try:\n"
        "    d = adsk.fusion.Design.cast(app.activeProduct)\n"
        "    r = d.rootComponent\n"
        "    def made(name, draw):\n"
        "        s = r.sketches.add(r.xYConstructionPlane)\n"
        "        s.name = name\n"
        "        draw(s)\n"
        "        ends = 0\n"
        "        seen = {}\n"
        "        for c in s.sketchCurves:\n"
        "            try:\n"
        "                a, b = c.startSketchPoint, c.endSketchPoint\n"
        "            except Exception:\n"
        "                continue\n"
        "            if a is None or b is None:\n"
        "                continue\n"
        "            for pt in (a.geometry, b.geometry):\n"
        "                k = (round(pt.x, 6), round(pt.y, 6))\n"
        "                seen[k] = seen.get(k, 0) + 1\n"
        "        ends = sum(1 for n in seen.values() if n % 2)\n"
        "        area = 0.0\n"
        "        if s.profiles.count:\n"
        "            area = s.profiles.item(0).areaProperties().area * 100.0\n"
        "        print('LOOP %s profiles=%d curves=%d open=%d area=%.1f'\n"
        "              % (name, s.profiles.count, s.sketchCurves.count,\n"
        "                 ends, area))\n"
        "    # A 60 x 25 outline with a domed top: three lines and one arc, and\n"
        "    # the arc's own circular segment is what makes the area 1995.0\n"
        "    # rather than the 1500 the four corners alone enclose.\n"
        "    made('ArcLoop', lambda s: arc_poly(\n"
        "        s, [(0, 0), (60, 0), (60, 25, -12), (0, 25)]))\n"
        "    # Four tangent corner arcs and four shortened lines: 8 curves.\n"
        "    made('RoundLoop', lambda s: round_poly(\n"
        "        s, [(-40, -30), (40, -30), (40, 30), (-40, 30)], 6))\n"
        "    # Half an outline, drawn whole: 4 lines and 2 mirrored arcs.\n"
        "    made('MirrorLoop', lambda s: mirror_poly(\n"
        "        s, [(0, 60), (25, 20, -6), (18, 0), (0, -10)]))\n"
        "    # TWO separate circles in one sketch: a deliberately multi-profile\n"
        "    # sketch, which profile_of() must REFUSE rather than pick from.\n"
        "    ms = r.sketches.add(r.xYConstructionPlane)\n"
        "    ms.name = 'TwoRegions'\n"
        "    ms.sketchCurves.sketchCircles.addByCenterRadius(p3d(-20, 0), mm(5))\n"
        "    ms.sketchCurves.sketchCircles.addByCenterRadius(p3d(20, 0), mm(5))\n"
        "    try:\n"
        "        profile_of(ms)\n"
        "        print('MULTI picked one anyway')\n"
        "    except Exception as exc:\n"
        "        print('MULTI refused: %s' % str(exc)[:70])\n"
        "    print('MULTI indexed ok: %s'\n"
        "          % (profile_of(ms, 1) is not None))\n"
        "finally:\n"
        "    nd.close(False)\n"
        "    print('SCRATCH CLOSED')\n",
        "the loop helpers draw closed profiles")
    if ok:
        out = response.get("stdout", "")
        loops = {}
        for line in out.splitlines():
            if line.startswith("LOOP "):
                bits = line.split()
                loops[bits[1]] = dict(
                    (k, float(v)) for k, v in
                    (b.split("=") for b in bits[2:]))
        # ONE profile each and NO loose ends is the whole assertion: a helper
        # that drew the curves and left a gap builds a sketch with the right
        # curve count and no profile at all, which is the failure poly() was
        # written to make impossible and these three inherit.
        for name, curves in (("ArcLoop", 4), ("RoundLoop", 8),
                             ("MirrorLoop", 6)):
            got = loops.get(name)
            record(PASS if got and got["profiles"] == 1 and got["open"] == 0
                   else FAIL,
                   f"{name} closes into exactly one profile",
                   f"{got}" if got else "no LOOP line — the helper raised")
            record(PASS if got and got["curves"] == curves else FAIL,
                   f"  ...from {curves} curves",
                   f"{got.get('curves') if got else '?'} — a different count "
                   f"means the helper drew a different shape")
        # The arc really bows: 1500 mm2 is the four corners alone, and the
        # -12 bulge adds its circular segment on top. A helper that dropped
        # the bulge and drew a straight line closes just as cleanly.
        arc = loops.get("ArcLoop")
        record(PASS if arc and abs(arc["area"] - 1995.0) < 2.0 else FAIL,
               "  ...and ArcLoop's arc really bows out of its chord",
               f"area {arc['area'] if arc else '?'} mm2, against 1500 for the "
               f"corners alone and 1995.0 with the arc's own segment")
        record(PASS if "MULTI refused" in out else FAIL,
               "profile_of() refuses to guess among several profiles",
               next((ln for ln in out.splitlines()
                     if ln.startswith("MULTI")), "no MULTI line"))
        record(PASS if "MULTI indexed ok: True" in out else FAIL,
               "  ...and still picks a deliberate one by index")
        record(PASS if "SCRATCH CLOSED" in out else FAIL,
               "the scratch document was closed again",
               "the user's own design is never touched")

    # ── 3. the state fields the reviewers rely on ────────────────────────
    llm.console.print("\n[bold]State: can it stand, and is it the right shape?[/]")
    # Built in a SCRATCH DOCUMENT, closed without saving, so the user's open
    # design is never touched — earlier versions built in the active document
    # and deleted afterwards, which is a worse bargain for no benefit.
    # Heights are NEGATIVE sketch-Y: on xZ, sketch-Y runs downward in the model.
    # Getting that wrong builds the part hanging below the origin with its rim at
    # the bottom, and base_footprint_mm2 then reads the rim as a healthy base —
    # so the orientation assertion below is the one that catches it.
    ok, response = run(
        "orig = app.activeDocument\n"
        "nd = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)\n"
        "try:\n"
        "    d = adsk.fusion.Design.cast(app.activeProduct)\n"
        "    r = d.rootComponent\n"
        "    rev = r.features.revolveFeatures\n"
        "    def spin(name, pts):\n"
        "        s = r.sketches.add(r.xZConstructionPlane)\n"
        "        s.name = name + 'Profile'\n"
        "        poly(s, pts)\n"
        "        ri = rev.createInput(profile_of(s), r.zConstructionAxis,\n"
        "                             adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "        ri.setAngleExtent(False, val_deg(360))\n"
        "        b = rev.add(ri).bodies.item(0)\n"
        "        b.name = name\n"
        "        bb = b.boundingBox\n"
        "        vol = ((bb.maxPoint.x-bb.minPoint.x)*(bb.maxPoint.y-bb.minPoint.y)\n"
        "               *(bb.maxPoint.z-bb.minPoint.z))\n"
        "        fill = round(b.volume/vol, 3) if vol > 1e-9 else -1\n"
        "        z = bb.minPoint.z; tol = 0.01; area = 0.0; planar = 0\n"
        "        for f in b.faces:\n"
        "            if f.geometry.surfaceType != adsk.core.SurfaceTypes.PlaneSurfaceType:\n"
        "                continue\n"
        "            planar += 1\n"
        "            fb = f.boundingBox\n"
        "            if abs(fb.maxPoint.z-z) <= tol and abs(fb.minPoint.z-z) <= tol:\n"
        "                area += f.area\n"
        "        foot = -1 if (planar == 0 and b.faces.count > 4) else round(area*100, 1)\n"
        "        print('MEASURED %s zmin=%.2f zmax=%.2f fill=%s foot=%s'\n"
        "              % (name, bb.minPoint.z*10, bb.maxPoint.z*10, fill, foot))\n"
        "    spin('Cylinder', [(0, 0), (30, 0), (30, -100), (0, -100)])\n"
        "    spin('Cone',     [(0, 0), (30, -100), (0, -100)])\n"
        "finally:\n"
        "    nd.close(False)\n"
        "    print('SCRATCH CLOSED active=' + app.activeDocument.name)",
        "revolve builds a cylinder and an apex-down cone in a scratch document")

    if ok:
        measured = _parse_measurements(response.get("stdout", ""))
        record(PASS if "SCRATCH CLOSED" in response.get("stdout", "") else FAIL,
               "the scratch document was closed again",
               "the user's own design was never touched")

        if record(PASS if {"Cylinder", "Cone"} <= set(measured) else FAIL,
                  "both test bodies were measured", f"{sorted(measured)}"):
            cyl, cone = measured["Cylinder"], measured["Cone"]

            # THE ORIENTATION CHECK. This is the one that catches the bug every
            # other signal missed: a part built from a positive-Y half-profile
            # hangs below the origin with its rim at the bottom, and the
            # footprint then reads the RIM as a healthy base.
            record(PASS if abs(cyl["zmin"]) < 0.5 else FAIL,
                   "the revolved body sits ON the origin plane, not below it",
                   f"z {cyl['zmin']:.0f}..{cyl['zmax']:.0f} mm — negative z means "
                   f"the half-profile was mirrored and the part is upside down")

            # A negative footprint means "could not tell", not "no base". Report
            # it as unmeasurable for BOTH bodies rather than as a wrong value —
            # claiming a cylinder has no flat base would send the reader hunting
            # a geometry bug when the real problem is planarity detection.
            if cyl["foot"] < 0 or cone["foot"] < 0:
                record(FAIL, "base_footprint_mm2 could not be measured",
                       "planarity detection is not working in this Fusion build; "
                       "reviewers will fall back to the render for stance")
            else:
                record(PASS if cyl["foot"] > 1000 else FAIL,
                       "a cylinder reports a real flat base",
                       f"{cyl['foot']} mm² (expect ~2827)")
                record(PASS if cone["foot"] < 1.0 else FAIL,
                       "an apex-down cone reports no flat base",
                       f"{cone['foot']} mm² (expect ~0)")

            record(PASS if 0.6 < cyl["fill"] < 0.9 else FAIL,
                   "cylinder bbox_fill is cylinder-shaped",
                   f"{cyl['fill']} (expect ~0.79)")
            record(PASS if 0.15 < cone["fill"] < 0.4 else FAIL,
                   "cone bbox_fill is cone-shaped",
                   f"{cone['fill']} (expect ~0.26)")
            record(PASS if cone["fill"] < cyl["fill"] else FAIL,
                   "the two are distinguishable by fill alone")

    # ── 3b. the fillet radii D7 is judged on ─────────────────────────────
    # `_fillet_radii_mm` is the only add-in helper whose API shape could not be
    # settled from the repo — `FilletFeature.edgeSets` and the `.radius` on an
    # edge set are documented, but this project's own log carries 99 failures
    # of adsk members that were also documented. So it reads through the same
    # layered accessors as `_is_planar`, and this is where the layering is
    # actually put to a live Fusion build. Run against a known R3 fillet: if
    # the readback is anything but 3.0, the export degrades to None and D7 goes
    # back to being judged by eye — which the D0 finding then says out loud.
    llm.console.print("\n[bold]Edge treatment: are the radii readable?[/]")
    ok, response = run(
        "orig = app.activeDocument\n"
        "nd = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)\n"
        "try:\n"
        "    d = adsk.fusion.Design.cast(app.activeProduct)\n"
        "    r = d.rootComponent\n"
        "    s = r.sketches.add(r.xYConstructionPlane)\n"
        "    poly(s, [(0, 0), (40, 0), (40, 40), (0, 40)])\n"
        "    ei = r.features.extrudeFeatures.createInput(\n"
        "        profile_of(s), adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "    ei.setDistanceExtent(False, val_mm(20))\n"
        "    body = r.features.extrudeFeatures.add(ei).bodies.item(0)\n"
        "    ec = adsk.core.ObjectCollection.create()\n"
        "    for e in body.edges: ec.add(e)\n"
        "    fi = r.features.filletFeatures.createInput()\n"
        "    fi.addConstantRadiusEdgeSet(ec, val_mm(3), True)\n"
        "    r.features.filletFeatures.add(fi)\n"
        "    def euler(b):\n"
        "        try:\n"
        "            sh = b.shells.count or 1\n"
        "        except Exception:\n"
        "            sh = 1\n"
        "        loops = sum(f.loops.count for f in b.faces)\n"
        "        d = 2*sh - (b.vertices.count - b.edges.count\n"
        "                    + 2*b.faces.count - loops)\n"
        "        return 'odd' if (d % 2 or d < 0) else str(d // 2)\n"
        "    print('GENUS_SOLID:' + euler(body))\n"
        "    hs = r.sketches.add(r.xYConstructionPlane)\n"
        "    hs.sketchCurves.sketchCircles.addByCenterRadius(p3d(20, 20), mm(6))\n"
        "    hi = r.features.extrudeFeatures.createInput(\n"
        "        profile_of(hs), adsk.fusion.FeatureOperations.CutFeatureOperation)\n"
        "    hi.setDistanceExtent(False, val_mm(30))\n"
        "    r.features.extrudeFeatures.add(hi)\n"
        "    print('GENUS_HOLED:' + euler(r.bRepBodies.item(0)))\n"
        "    out = []\n"
        "    for feat in r.features.filletFeatures:\n"
        "        sets = None\n"
        "        for attr in ('edgeSets', 'filletEdgeSets'):\n"
        "            try:\n"
        "                sets = getattr(feat, attr); break\n"
        "            except Exception:\n"
        "                continue\n"
        "        for es in (sets or []):\n"
        "            for a in ('radius', 'startRadius', 'endRadius'):\n"
        "                try:\n"
        "                    f = getattr(es, a)\n"
        "                except Exception:\n"
        "                    continue\n"
        "                if f is None:\n"
        "                    continue\n"
        "                for read in (lambda v: v.value, lambda v: float(v)):\n"
        "                    try:\n"
        "                        val = read(f)\n"
        "                    except Exception:\n"
        "                        continue\n"
        "                    if isinstance(val, (int, float)) and val > 0:\n"
        "                        out.append(round(val * 10, 3)); break\n"
        "                else:\n"
        "                    continue\n"
        "                break\n"
        "    print('RADII:' + ','.join(str(v) for v in sorted(out)))\n"
        "finally:\n"
        "    nd.close(False)",
        "an R3 fillet on a 40x40x20 block, in a scratch document")
    if ok:
        # The genus arithmetic is exact only if Fusion's representation is the
        # one Euler-Poincare assumes — a periodic face carrying its seam edge
        # and vertices. Nothing in the repo can confirm that, so it is pinned
        # here against two solids whose answer is not in doubt: a block is 0,
        # and the same block with a hole bored through it is 1.
        out = response.get("stdout", "")
        for label, want, why in [
            ("GENUS_SOLID", "0", "a plain block has no hole through it"),
            ("GENUS_HOLED", "1", "the same block, bored through, has one"),
        ]:
            got = next((ln.split(":", 1)[1] for ln in out.splitlines()
                        if ln.startswith(label + ":")), "")
            record(PASS if got == want else FAIL,
                   f"{why} — genus reads {got or '(nothing)'}",
                   "" if got == want else
                   "Euler-Poincare does not hold in this Fusion build's BRep, "
                   "so `through_holes` exports None and the handle-is-a-loop "
                   "check (D3) stays silent rather than guessing")

        line = next((ln for ln in response.get("stdout", "").splitlines()
                     if ln.startswith("RADII:")), "")
        values = [v for v in line[len("RADII:"):].split(",") if v]
        if not values:
            record(FAIL, "fillet radii could not be read at all",
                   "`fillet_radii_mm` will export None and D7 stays judged by "
                   "eye — the edgeSets/radius API differs in this Fusion build")
        else:
            record(PASS if all(abs(float(v) - 3.0) < 0.01 for v in values) else FAIL,
                   "a known R3 fillet reads back as R3",
                   f"read {', '.join(values)} mm (expect 3.0) — a wrong number "
                   f"here is a unit error, not a missing member")

    # ── 3c. the generated API surface, and whether it still fits ─────────
    # The table `fusion_api_probe.py` writes is what lets check_script reject a
    # member this Fusion does not have. It is generated from ONE build, so the
    # thing worth reporting is not that it exists but whether it still
    # describes the Fusion now running: a table from an older build can reject
    # a member a newer one added, and that reads as the agent's mistake.
    #
    # An INFO either way, never a FAIL. Nothing here is required — with no
    # table both checks stay silent and the preflight is what it always was —
    # and PREFLIGHT_OVERRIDE_AFTER means even a stale one cannot block a build
    # for good. Telling the user to re-run it is the whole job.
    llm.console.print("\n[bold]Fusion API surface[/]")
    surface = fusion_api_surface.load()
    if surface is None:
        record(INFO, "no API surface table",
               "run: python fusion_api_probe.py — check_script will then also "
               "reject members this Fusion does not have")
    else:
        ok, response = run("print('VERSION:' + str(app.version))",
                           "the running Fusion reports its version")
        running = ""
        if ok:
            line = next((ln for ln in response.get("stdout", "").splitlines()
                         if ln.startswith("VERSION:")), "")
            running = line[len("VERSION:"):].strip()
        recorded = surface.fusion_version
        fresh = bool(running) and running == recorded
        record(INFO if fresh else FAIL,
               fusion_api_surface.describe(),
               "" if fresh else
               f"table was read from {recorded or 'an unknown build'} but "
               f"Fusion is {running or 'not saying'} — re-run "
               f"`python fusion_api_probe.py` so the preflight is not "
               f"judging this build against another one's API")

    # ── 4. the renders behind the review contact sheet ───────────────────
    llm.console.print("\n[bold]Review imagery[/]")
    time.sleep(0.5)                       # renders are written just after the response
    record(PASS if llm.RENDER_PATH.exists() else FAIL,
           "the ISO render was written", llm.RENDER_PATH.name)
    for label, path in llm.RENDER_VIEW_PATHS.items():
        record(PASS if path.exists() else FAIL,
               f"the {label} view was written", path.name)
    sheet = llm.build_review_sheet()
    if sheet is not None:
        record(PASS, "the four-view contact sheet assembled", sheet.name)
    else:
        try:
            import PIL  # noqa: F401
        except ImportError:
            record(INFO, "contact sheet skipped — Pillow not installed",
                   "reviewers will use the single ISO render")
        else:
            # Don't guess at the cause: build_review_sheet returns None for
            # missing/stale views AND for any compositing failure, so ask which.
            fresh = llm._fresh_views()
            if not fresh:
                record(FAIL, "the contact sheet did not assemble",
                       "no ortho view is fresh alongside the ISO render — the "
                       "add-in did not write them, or wrote them long before it")
            else:
                record(FAIL, "the contact sheet did not assemble",
                       f"{len(fresh)} fresh view(s) present but compositing "
                       "failed — the render files are likely unreadable")

    # No cleanup step: the test geometry lived in a scratch document that
    # was closed without saving, so nothing was ever added to the user's
    # design. --keep is kept as a no-op for anyone scripting the old flag.

    failed = [r for r in _results if r[0] == FAIL]
    llm.console.print(f"\n{'─' * 60}")
    if failed:
        llm.console.print(f"[{llm.STYLE_FAILURE}]{len(failed)} check(s) failed:[/]")
        for _, label, detail in failed:
            llm.console.print(f"  • {label}" + (f" — {detail}" if detail else ""))
        # LEADS WITH THE RELOAD, the order `llm.stale_addin_note` already
        # argues for and this footer contradicted. Both a stale FILE and a
        # stale LOADED MODULE produce a missing helper and nothing here can
        # tell them apart, but the reload is the likelier of the two and the
        # reinstall alone does not fix it — measured again on 2026-09-03, when
        # all three installed copies were byte-identical to the checkout (sha
        # verified) and Fusion was still holding a module without the loop
        # helpers in it. Reinstalling would have rewritten correct files and
        # changed nothing; run from a worktree it would also have repointed
        # Fusion at that worktree, which is the hazard CLAUDE.md warns about.
        llm.console.print(
            f"\n[{llm.STYLE_DIM}]If helpers or state fields are missing, the "
            f"add-in Fusion is RUNNING is behind this checkout. Fusion keeps "
            f"the module it loaded, so a correct file on disk changes nothing "
            f"by itself — do this first:\n"
            f"  In Fusion: Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins,"
            f" select 'Athena Action Runner', press Stop, then Run.\n"
            f"Only if it still fails are the installed FILES behind. Then run, "
            f"from your main checkout and not a worktree:\n"
            f"  python install_action_runner_addin.py\n"
            f"and stop/re-run the add-in again.[/]")
        return 1
    llm.console.print(f"[{llm.STYLE_SUCCESS}]All checks passed — the add-in is "
                      f"working as the agents are told it does.[/]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
