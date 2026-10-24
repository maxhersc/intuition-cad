"""The CAD kernel, driven for real.

Everything here runs the actual kernel process (a headless FreeCAD) through
`kernel_client`, sends it the same requests the pipeline sends, and asserts on
what comes back. Nothing is stubbed. This is the check `CLAUDE.md` says in
eight places could not be made against Fusion: every operation in the catalog
that has been ported is EXECUTED on every run of the suite.

Literal numbers are asserted, never the constants that produce them. The
state numbers (a cylinder's base at 2827.43 mm², a cone on its apex at 0.0, a
bored block with one hole) are the ones the Fusion self-test asserted, so the
two backends are held to the same measurements.

SKIPS when no kernel is installed. That is a result, not a failure: a fresh
clone has none, and `run_tests.py` reports the skip as such.
"""
import json
import math
import os
import re
from pathlib import Path

from _harness import check, report, section

import kernel_client

from _kernel_harness import (INFO, K, SLOW, TMP, body, fresh,  # noqa: E402
                             names, ok, refused, run)

# ═════════════════════════════════════════════════════════════════════════════
section("The kernel starts, headless, and says what it is")

check("it reports ready", INFO.get("ready") is True, INFO)
check("it names the protocol version", INFO.get("protocol") == 1, INFO)
check("it keeps its settings in its OWN folder, not a FreeCAD the user has",
      str(INFO.get("settings", "")).startswith(str((TMP / "home").resolve()))
      or str(INFO.get("settings", "")).startswith(str(TMP / "home")), INFO)
check("it names its own Python, which is not Athena's",
      str(INFO.get("python", "")).startswith("3.") and INFO.get("pid"), INFO)
described = K.request("describe")
check("it lists the operations it has",
      {"revolve_profile", "shell_body", "fillet_edges", "sweep_handle",
       "combine", "delete_bodies"} <= set(described.get("ops", [])),
      described.get("ops"))
check("a fresh design is empty",
      fresh()["bodies"] == [] and fresh()["timeline"] == [])

# ═════════════════════════════════════════════════════════════════════════════
section("The state: the same numbers the Fusion self-test asserted")

fresh()
state = ok("add_body('Cyl', Part.makeCylinder(30, 100))\n"
           "add_body('Cone', Part.makeCone(0, 30, 100, V(200, 0, 0)))\n"
           "add_body('Block', Part.makeBox(40, 40, 20, V(-20, 380, 0)))\n"
           "bored = Part.makeBox(40, 40, 20, V(-20, 580, 0)).cut("
           "Part.makeCylinder(5, 40, V(0, 600, -10)))\n"
           "add_body('Bored', bored)")["state"]
cyl, cone = body(state, "Cyl"), body(state, "Cone")
check("a cylinder stands on a real base: 2827.43 mm2",
      cyl["base_footprint_mm2"] == 2827.43, cyl)
check("a cylinder fills 0.785 of its box", cyl["bbox_fill"] == 0.785, cyl)
check("a cylinder has no hole through it", cyl["through_holes"] == 0, cyl)
check("a cylinder is one lump and a solid",
      cyl["disjoint_lumps"] == 1 and cyl["is_solid"] is True, cyl)
check("a cylinder's base spans its full 60 mm", cyl["base_span_mm"] == 60.0, cyl)
check("a cylinder's top is sealed: 0.0, not None",
      cyl["top_opening_mm2"] == 0.0, cyl)
check("a cylinder's volume is in cm3", cyl["volume_cm3"] == 282.7433, cyl)
check("a cylinder has no blend on it: its seam is not a tangent edge",
      cyl["tangent_edges"] == 0, cyl)
split = ok("add_body('Split', Part.makeBox(10, 10, 10, V(300, 0, 0)).fuse("
           "Part.makeBox(10, 10, 10, V(310, 0, 0))))")["state"]
check("two flat faces meeting flat are one face, not a blend: a block "
      "fused from two halves has no tangent edge",
      body(split, "Split")["tangent_edges"] == 0
      and body(split, "Split")["face_count"] > 6, body(split, "Split"))
check("a cone on its apex has no base: 0.0",
      cone["base_footprint_mm2"] == 0.0 and cone["base_span_mm"] == 0.0, cone)
check("a cone's apex does not count as half a hole",
      cone["through_holes"] == 0, cone)
check("a block fills its box and has no hole",
      body(state, "Block")["bbox_fill"] == 1.0
      and body(state, "Block")["through_holes"] == 0)
check("a block bored through has exactly one hole",
      body(state, "Bored")["through_holes"] == 1, body(state, "Bored"))
check("the box says WHERE a body is, not only how big",
      body(state, "Block")["bounding_box_mm"] == {
          "min": [-20.0, 380.0, 0.0], "max": [20.0, 420.0, 20.0]},
      body(state, "Block")["bounding_box_mm"])
check("a body built by a script still lands in the log",
      len(state["timeline"]) == 1
      and "Cut" in state["timeline"][0]["entity_type"], state["timeline"])
check("every key the checks read is present",
      {"name", "volume_cm3", "is_solid", "face_count", "edge_count",
       "bbox_fill", "base_footprint_mm2", "base_span_mm", "tangent_edges",
       "top_opening_mm2", "through_holes", "disjoint_lumps",
       "max_overhang_deg", "bounding_box_mm", "component"} <= set(cyl), cyl)
check("the state has every collection the Fusion export had",
      {"design_name", "bodies", "components", "joints", "motion_links",
       "sketches", "parameters", "timeline", "fillet_radii_mm"} <= set(state),
      sorted(state))

fresh()
state = ok("add_body('Roof', Part.makeBox(40, 40, 10, V(-20, -20, 30)).fuse("
           "Part.makeBox(10, 10, 30, V(-5, -5, 0))))")["state"]
check("a flat ceiling over a post is a 90 degree overhang",
      body(state, "Roof")["max_overhang_deg"] == 90.0, body(state, "Roof"))

# ═════════════════════════════════════════════════════════════════════════════
section("Parameters")

fresh()
reply = ok("ops.user_parameters(names='body_dia,height,wall', "
           "values_mm='85,95,3.5')")
params = {p["name"]: p["value_mm"] for p in reply["state"]["parameters"]}
check("the values land in millimetres, as written",
      params == {"body_dia": 85.0, "height": 95.0, "wall": 3.5}, params)
check("each one is read back in the output",
      "wall = 3.5 mm (reads back 3.5)" in reply["stdout"], reply["stdout"])
check("parameters alone are not a build step: the log stays empty",
      reply["state"]["timeline"] == [], reply["state"]["timeline"])
check("writing one again updates it instead of failing",
      {p["name"]: p["value_mm"] for p in ok(
          "ops.user_parameters(names='wall', values_mm='4')"
      )["state"]["parameters"]}["wall"] == 4.0)
check("three names and two values is refused",
      "3 names but 2 values" in refused(
          "ops.user_parameters(names='a,b,c', values_mm='1,2')"))
reply = ok("add_body('Tube', Part.makeCylinder(param('body_dia') / 2, "
           "param('height')))")
check("a script reads a parameter by name, in the millimetres it was set in",
      body(reply["state"], "Tube")["bounding_box_mm"]["max"]
      == [42.5, 42.5, 95.0], body(reply["state"], "Tube"))
why = refused("print(param('hieght'))")
check("a parameter that does not exist is refused, naming the ones that do",
      "no parameter named 'hieght'" in why and "'body_dia', 'height', 'wall'"
      in why, why)
asked = K.request("lookup", query="shell_body")
check("an action looked up by its bare name is the operation of that name",
      "ops.shell_body(body_name, wall_mm, open_face" in asked["answer"],
      asked["answer"][:200])
asked = K.request("lookup", query="nonsense_name")
check("a name that is nothing at all is still reported as such",
      "is not a name a script has here" in asked["answer"],
      asked["answer"][:200])

# ═════════════════════════════════════════════════════════════════════════════
section("Body makers")

fresh()
reply = ok("ops.revolve_profile(body_name='Mug', rim_dia_mm=85.0, "
           "foot_dia_mm=72.0, height_mm=95.0)")
mug = body(reply["state"], "Mug")
check("a tapered revolve weighs its frustum: 460.83 cm3",
      mug["volume_cm3"] == 460.8337, mug["volume_cm3"])
check("it stands the right way up, on z=0",
      mug["bounding_box_mm"]["min"][2] == 0.0
      and mug["bounding_box_mm"]["max"][2] == 95.0, mug["bounding_box_mm"])
check("its fill is BELOW a straight cylinder's 0.785: the taper was built",
      mug["bbox_fill"] == 0.671, mug["bbox_fill"])
check("it stands on its foot, not its rim",
      mug["base_footprint_mm2"] == 4071.5, mug["base_footprint_mm2"])
check("the action says where it landed",
      "z 0.0..95.0 mm" in reply["stdout"], reply["stdout"])
check("a hand-written script cannot make a second 'Mug' either",
      "already exists" in refused("add_body('Mug', Part.makeBox(1, 1, 1))"))
check("a second body under the same name is REFUSED, never renamed",
      "already exists" in refused(
          "ops.revolve_profile(body_name='Mug', rim_dia_mm=60.0, "
          "foot_dia_mm=60.0, height_mm=20.0)"))
state = ok("ops.revolve_profile(body_name='Neck', rim_dia_mm=28.0, "
           "foot_dia_mm=28.0, height_mm=20.0, base_z_mm=91.0)")["state"]
check("a second piece stands at the height it was given",
      body(state, "Neck")["bounding_box_mm"]["min"][2] == 91.0
      and body(state, "Neck")["bounding_box_mm"]["max"][2] == 111.0,
      body(state, "Neck")["bounding_box_mm"])

fresh()
reply = ok("ops.extrude_rectangle(body_name='Lid', length_mm=79.0, "
           "width_mm=59.5, height_mm=2.0, base_z_mm=43.0, center_y_mm=0.25)")
lid = body(reply["state"], "Lid")
check("an off-centre block lands where it was asked: flush at y=30",
      lid["bounding_box_mm"] == {"min": [-39.5, -29.5, 43.0],
                                 "max": [39.5, 30.0, 45.0]},
      lid["bounding_box_mm"])
check("it weighs length x width x height",
      lid["volume_cm3"] == 9.401, lid["volume_cm3"])
state = ok("ops.extrude_rectangle(body_name='Pad', length_mm=40.0, "
           "width_mm=30.0, height_mm=10.0, corner_r_mm=5.0)")["state"]
check("rounded corners take (4 - pi) r2 off the footprint",
      body(state, "Pad")["volume_cm3"] == 11.7854, body(state, "Pad"))
check("a rounded block has 4 tangent corner joins and more",
      body(state, "Pad")["tangent_edges"] == 8, body(state, "Pad"))
check("a corner radius of half the short side is refused",
      "does not fit" in refused(
          "ops.extrude_rectangle(body_name='Bad', length_mm=40.0, "
          "width_mm=30.0, height_mm=10.0, corner_r_mm=15.0)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Shell: a vessel is hollow AND open")

fresh()
ok("ops.revolve_profile(body_name='Mug', rim_dia_mm=85.0, foot_dia_mm=72.0, "
   "height_mm=95.0)")
reply = ok("ops.shell_body(body_name='Mug', wall_mm=3.5, open_face='top')")
mug = body(reply["state"], "Mug")
check("the shell removes the inside: 460.8 -> 90.2 cm3",
      mug["volume_cm3"] == 90.2121, mug["volume_cm3"])
check("it stays ONE lump", mug["disjoint_lumps"] == 1, mug)
check("the top is OPEN, measured", mug["top_opening_mm2"] == 4776.36,
      mug["top_opening_mm2"])
check("the outside is unchanged",
      mug["bounding_box_mm"]["max"] == [42.5, 42.5, 95.0],
      mug["bounding_box_mm"])
check("the output says before and after",
      "volume 460833.7 -> 90212.1 mm3" in reply["stdout"], reply["stdout"])
check("the log names it a shell",
      reply["state"]["timeline"][-1]["entity_type"] == "ShellFeature",
      reply["state"]["timeline"])

fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=60.0, width_mm=60.0, "
   "height_mm=2.0, base_z_mm=38.0)")
check("a wall as thick as the plate is refused before the kernel is asked",
      "leaves no cavity" in refused(
          "ops.shell_body(body_name='Plate', wall_mm=2.0, open_face='bottom')"))
ok("ops.extrude_rectangle(body_name='Deep', length_mm=60.0, width_mm=60.0, "
   "height_mm=6.0, base_z_mm=38.0, center_x_mm=100.0)")
state = ok("ops.shell_body(body_name='Deep', wall_mm=2.0, "
           "open_face='bottom')")["state"]
check("a lid plate shells from BELOW: the bottom face is found",
      body(state, "Deep")["volume_cm3"] == 9.056, body(state, "Deep"))
check("opened at the bottom, the TOP stays sealed",
      body(state, "Deep")["top_opening_mm2"] == 0.0, body(state, "Deep"))
why = refused("ops.cut_pocket(body_name='Deep', center_x_mm=100.0, "
              "center_y_mm=0.0, length_mm=20.0, width_mm=20.0, depth_mm=3.0)")
check("a pocket that breaks into the cavity below is refused: it is a hole",
      "opened 1 new hole" in why, why)

# The kernel returns the solid UNCHANGED for a wall it cannot make, and says
# nothing (measured). The size guard above normally stops that before it is
# asked, so the outcome checks are driven here against a kernel that behaves
# that way, with both shell routes replaced for the length of one script.
STUB = ("_real = (ops._shell_direct, ops._shell_resolved, ops._shell_by_offset)\n"
        "try:\n"
        "    ops._shell_direct = ops._shell_resolved = ops._shell_by_offset = {fake}\n"
        "    ops.shell_body(body_name='Stub', wall_mm=2.0, open_face='top')\n"
        "finally:\n"
        "    (ops._shell_direct, ops._shell_resolved,\n"
        "     ops._shell_by_offset) = _real")
ok("ops.extrude_rectangle(body_name='Stub', length_mm=30.0, width_mm=30.0, "
   "height_mm=30.0, center_x_mm=-100.0)")
why = refused(STUB.format(fake="lambda shape, face, wall, up: shape"))
check("a shell that hands the solid back unchanged is refused",
      "removed no material" in why, why)
why = refused(STUB.format(
    fake="lambda shape, face, wall, up: shape.cut(Part.makeBox("
         "30, 2, 30, V(-115, -1, 0)))"))
check("a shell that leaves two pieces is refused",
      "split 'Stub' into 2 pieces" in why, why)
why = refused(STUB.format(
    fake="lambda shape, face, wall, up: shape.cut(Part.makeBox("
         "30, 30, 10, V(-115, -15, 20)))"))
check("a shell that changes the outside is refused",
      "changed the OUTSIDE" in why, why)
check("and after all three the body is untouched and still solid",
      body(K.request("get_state")["state"], "Stub")["volume_cm3"] == 27.0)
ok("add_body('Ball', Part.makeSphere(20))")
check("a body with no flat cap cannot be opened, and says so",
      "no flat top face" in refused(
          "ops.shell_body(body_name='Ball', wall_mm=2.0, open_face='top')"))
check("a body that does not exist is named, with what does exist",
      "no body named 'Nope'" in refused(
          "ops.shell_body(body_name='Nope', wall_mm=2.0, open_face='top')"))

# ═════════════════════════════════════════════════════════════════════════════
# 20261012_204700: a builder re-ran a finished shell three times on a hollow
# vase and was told, each time, to build the cavity as a separate solid.
fresh()
ok("ops.revolve_curved_profile(body_name='Vase', rim_dia_mm=38, "
   "foot_dia_mm=46, height_mm=200, bulge_mm=18, profile_kind='arc')")
ok("ops.shell_body(body_name='Vase', wall_mm=4, open_face='top')")
why = refused("ops.shell_body(body_name='Vase', wall_mm=4, open_face='top')")
check("a second shell of a hollow body says it is ALREADY HOLLOW, and not to "
      "repeat the step", "already hollow" in why and "Do not repeat" in why,
      why)
check("...and does not send the builder to build the cavity as its own solid",
      "its own solid" not in why, why)
fresh()
ok("ops.revolve_curved_profile(body_name='Solid', rim_dia_mm=38, "
   "foot_dia_mm=46, height_mm=200, bulge_mm=18, profile_kind='arc')")
check("a SOLID body's cap is not taken for a rim (the check cannot fire on a "
      "shell that works)",
      refused("_s = model.shape_of(model.get_body('Solid'))\n"
              "_f = helpers.cap_face(_s, 'top')\n"
              "assert not helpers.open_cavity_at_cap(_s, _f, 1.0)") == "",
      "")

section("Fillet and chamfer: which edges, and what the kernel refuses")


def shelled_box():
    fresh()
    ok("ops.extrude_rectangle(body_name='Box', length_mm=80.0, width_mm=60.0, "
       "height_mm=43.0)")
    return ok("ops.shell_body(body_name='Box', wall_mm=3.0, open_face='top')")


shelled_box()
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=2.0, "
           "where='outer_vertical')")
check("outer_vertical takes the 4 outer corners and leaves the cavity's 4",
      "4 of 8 vertical, at r=50.0 mm" in reply["stdout"], reply["stdout"])
check("a fillet adds faces: 11 -> 15",
      "faces 11 -> 15" in reply["stdout"], reply["stdout"])
check("the radius is on record", reply["state"]["fillet_radii_mm"] == [2.0],
      reply["state"]["fillet_radii_mm"])
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='bottom')")
check("corners first, then the base loop, builds",
      reply["status"] == "success" and "base plane" in reply["stdout"],
      reply["stdout"])
check("both radii are reported, sorted",
      reply["state"]["fillet_radii_mm"] == [1.0, 2.0])
check("the part is still its full height",
      body(reply["state"], "Box")["bounding_box_mm"]["max"][2] == 43.0)

shelled_box()
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='bottom')")
check("bottom means the base PLANE: 4 edges, none of them vertical",
      "(4 of 24 edges)" in reply["stdout"], reply["stdout"])
# THE KERNEL ROUNDS A CORNER BEFORE THE LOOP IT ENDS ON AND NEVER AFTER. A
# plan asks for them in either order, and the refusal used to tell the builder
# to rebuild the body: 20261002_145745 deleted and rebuilt its whole part four
# times over it and ended with an empty document. The action now does the
# reordering itself, from the solid it remembers from before the first pass.
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, "
           "where='outer_vertical')")
check("base loop first, then corners, now BUILDS: the corners are done first",
      reply["status"] == "success" and "Done FIRST" in reply["stdout"],
      reply["stdout"] or reply["error"])
late = body(reply["state"], "Box")
shelled_box()
ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='outer_vertical')")
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='bottom')")
right = body(reply["state"], "Box")
check("  ...and the solid is the one the right order makes",
      late["face_count"] == right["face_count"]
      and abs(late["volume_cm3"] - right["volume_cm3"]) < 1e-4
      and late.get("tangent_edges") == right.get("tangent_edges"),
      (late["face_count"], right["face_count"], late["volume_cm3"],
       right["volume_cm3"]))

shelled_box()
ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='bottom')")
ok("ops.hole(body_name='Box', center_x_mm=0, center_y_mm=0, dia_mm=5)")
why = refused("ops.fillet_edges(body_name='Box', radius_mm=1.0, "
              "where='outer_vertical')")
check("a body CHANGED since its loop was rounded is not silently rewound",
      "has changed since" in why and "cannot succeed" in why, why)
state = K.request("get_state")["state"]
check("  ...and the hole cut in between is still there",
      body(state, "Box")["through_holes"] == 1, body(state, "Box"))

# A `where` selects by position, so "top" on a lid with a shallow label recess
# is the lid's rim AND the recess's. The recess cannot take the radius, and
# the whole pass used to fail for it.
fresh()
ok("ops.extrude_rectangle(body_name='Lid', length_mm=90, width_mm=60, "
   "height_mm=2, base_z_mm=13)")
ok("ops.face_pocket(body_name='Lid', face='top', center_x_mm=0, center_y_mm=0, "
   "center_z_mm=15, length_mm=20, width_mm=10, depth_mm=0.3)")
reply = ok("ops.fillet_edges(body_name='Lid', radius_mm=0.5, where='top')")
check("a loop that cannot take the radius is skipped, and the rest is rounded",
      reply["status"] == "success" and "filleted 4 edges" in reply["stdout"],
      reply["stdout"] or reply["error"])
check("  ...and the action SAYS which loop it left sharp",
      "LEFT SHARP: 4 of the 8 edges" in reply["stdout"]
      and "x -10.0..10.0 y -5.0..5.0" in reply["stdout"], reply["stdout"])
reply = ok("ops.fillet_edges(body_name='Lid', radius_mm=0.5, "
           "where='outer_vertical')")
check("  and the corners can still be rounded after it",
      reply["status"] == "success" and "Done FIRST" in reply["stdout"],
      reply["stdout"] or reply["error"])

shelled_box()
why = refused("ops.fillet_edges(body_name='Box', radius_mm=2.0, where='all')")
check("R2 on both sides of a 3 mm wall is REFUSED, not built",
      "could not fillet" in why and "cannot succeed" in why, why)
state = K.request("get_state")["state"]
check("and the box is untouched: still 43 mm tall, no fillet in the log",
      body(state, "Box")["bounding_box_mm"]["max"][2] == 43.0
      and len(state["timeline"]) == 2, state["timeline"])
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, where='all')")
check("R1 on every edge of the same box builds",
      "filleted 24 edges" in reply["stdout"], reply["stdout"])

fresh()
ok("ops.extrude_rectangle(body_name='Solid', length_mm=80.0, width_mm=60.0, "
   "height_mm=43.0)")
why = refused("ops.fillet_edges(body_name='Solid', radius_mm=25.0, where='all')")
check("an oversize radius returns an INVALID solid, and that is refused",
      "invalid solid" in why or "could not fillet" in why, why)
reply = ok("ops.chamfer_edges(body_name='Solid', distance_mm=0.5)")
check("a chamfer defaults to the base plane",
      "chamfered 4 edges at 0.5 mm" in reply["stdout"]
      and "base plane (4 of 12 edges)" in reply["stdout"], reply["stdout"])
check("a chamfer is on the log as a chamfer",
      reply["state"]["timeline"][-1]["entity_type"] == "ChamferFeature")
check("top takes the four top edges",
      "filleted 4 edges" in ok(
          "ops.fillet_edges(body_name='Solid', radius_mm=1.0, where='top')"
      )["stdout"])
ok("add_body('Tube', Part.makeCylinder(10, 20, V(100, 0, 0)))")
check("a `where` that matches nothing is refused, naming the count",
      "no edges matched where='vertical'" in refused(
          "ops.fillet_edges(body_name='Tube', radius_mm=1.0, "
          "where='vertical')"))

# ═════════════════════════════════════════════════════════════════════════════
section("Cuts leave something behind")

fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=60.0, width_mm=40.0, "
   "height_mm=12.0)")
reply = ok("ops.hole(body_name='Plate', center_x_mm=-15.0, center_y_mm=0.0, "
           "dia_mm=6.0)")
check("a hole goes through: 0 -> 1",
      "holes through the part: 0 -> 1" in reply["stdout"], reply["stdout"])
check("it removes a cylinder's worth",
      body(reply["state"], "Plate")["volume_cm3"] == 28.4607,
      body(reply["state"], "Plate")["volume_cm3"])
check("a hole centred off the part is refused",
      "removed no material" in refused(
          "ops.hole(body_name='Plate', center_x_mm=200.0, center_y_mm=0.0, "
          "dia_mm=6.0)"))
check("a hole that only clips the edge is refused: a notch is not a bore",
      "did not go THROUGH" in refused(
          "ops.hole(body_name='Plate', center_x_mm=30.0, center_y_mm=0.0, "
          "dia_mm=6.0)"))
reply = ok("ops.cut_pocket(body_name='Plate', center_x_mm=10.0, "
           "center_y_mm=0.0, length_mm=20.0, width_mm=20.0, depth_mm=5.0)")
check("a pocket is blind: the hole count does not move",
      "holes through the part: 1 -> 1" in reply["stdout"], reply["stdout"])
check("it removes all of what it describes",
      "(100% of the pocket)" in reply["stdout"], reply["stdout"])
check("a pocket as deep as the plate is refused before it cuts",
      "as deep as 'Plate' is tall" in refused(
          "ops.cut_pocket(body_name='Plate', center_x_mm=10.0, "
          "center_y_mm=0.0, length_mm=20.0, width_mm=20.0, depth_mm=12.0)"))
check("a pocket hanging mostly off the part is refused as cutting air",
      "cutting air" in refused(
          "ops.cut_pocket(body_name='Plate', center_x_mm=38.0, "
          "center_y_mm=0.0, length_mm=20.0, width_mm=20.0, depth_mm=5.0)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Combine and delete")

fresh()
ok("ops.extrude_rectangle(body_name='A', length_mm=40.0, width_mm=40.0, "
   "height_mm=10.0)")
ok("ops.extrude_rectangle(body_name='B', length_mm=10.0, width_mm=10.0, "
   "height_mm=30.0, base_z_mm=5.0)")
ok("ops.extrude_rectangle(body_name='Far', length_mm=10.0, width_mm=10.0, "
   "height_mm=10.0, center_x_mm=200.0)")
why = refused("ops.combine(target_body='A', tool_body='Far', operation='join')")
check("joining two solids that do not touch is refused",
      "did not fuse anything" in why, why)
check("and BOTH bodies are still there afterwards",
      names(K.request("get_state")["state"]) == ["A", "B", "Far"])
reply = ok("ops.combine(target_body='A', tool_body='B', operation='join', "
           "result_name='Post')")
check("a real join leaves one fewer body, under the name asked for",
      names(reply["state"]) == ["Post", "Far"], names(reply["state"]))
check("and one lump", body(reply["state"], "Post")["disjoint_lumps"] == 1)
check("the join is on the log",
      reply["state"]["timeline"][-1]["entity_type"] == "JoinFeature")
check("a cut that overlaps nothing is refused",
      "removed nothing" in refused(
          "ops.combine(target_body='Post', tool_body='Far', operation='cut')"))
check("a body combined with itself is refused by NAME",
      "same body name" in refused(
          "ops.combine(target_body='Post', tool_body='Post', "
          "operation='join')"))
check("deleting a name that does not exist deletes NOTHING",
      "Nothing was deleted" in refused(
          "ops.delete_bodies(body_names='Far,Ghost')")
      and names(K.request("get_state")["state"]) == ["Post", "Far"])
check("a name given twice is refused",
      "named twice" in refused("ops.delete_bodies(body_names='Far,Far')"))
reply = ok("ops.delete_bodies(body_names='Far')")
check("a named body is deleted and the other is untouched",
      names(reply["state"]) == ["Post"], names(reply["state"]))

# ═════════════════════════════════════════════════════════════════════════════
section("The handle: it meets the body, and it is a loop")

MUG = ("ops.revolve_profile(body_name='Mug', rim_dia_mm=85.0, "
       "foot_dia_mm=72.0, height_mm=95.0)\n"
       "ops.shell_body(body_name='Mug', wall_mm=3.5, open_face='top')")
fresh()
ok(MUG)
reply = ok("ops.sweep_handle(body_name='Mug', attach_dia_mm=83.6, "
           "wall_mm=3.5, top_z_mm=85.0, bottom_z_mm=18.0, "
           "clear_depth_mm=30.0, section_dia_mm=11.0, "
           "attach_dia_bottom_mm=74.5)")
mug = body(reply["state"], "Mug")
check("the handle fuses: still one body, one lump",
      names(reply["state"]) == ["Mug"] and mug["disjoint_lumps"] == 1, mug)
check("a handle is a LOOP: one hole through the part",
      mug["through_holes"] == 1, mug)
check("it shares volume with the wall rather than touching it",
      "less means it is embedded" in reply["stdout"]
      and mug["volume_cm3"] > 90.2121, reply["stdout"])
check("the cavity is still open and the same size",
      mug["top_opening_mm2"] == 4776.36, mug["top_opening_mm2"])
check("it says how deep each end is buried",
      "lower end: centreline buried" in reply["stdout"], reply["stdout"])

fresh()
ok(MUG)
why = refused("ops.sweep_handle(body_name='Mug', attach_dia_mm=82.3, "
              "wall_mm=3.5, top_z_mm=75.0, bottom_z_mm=25.0, "
              "clear_depth_mm=35.0, section_dia_mm=12.0, "
              "attach_dia_bottom_mm=75.4)")
check("an arc too closed to bury its ends is REFUSED, with the three ways out",
      "CREASE" in why and "overlap_trim" in why, why)
reply = ok("ops.sweep_handle(body_name='Mug', attach_dia_mm=82.3, "
           "wall_mm=3.5, top_z_mm=75.0, bottom_z_mm=25.0, "
           "clear_depth_mm=35.0, section_dia_mm=12.0, "
           "attach_dia_bottom_mm=75.4, attach_mode='overlap_trim')")
check("overlap_trim drives the ends through and says the cavity is breached",
      "OVERLAP-AND-TRIM" in reply["stdout"], reply["stdout"])
breached = body(reply["state"], "Mug")["volume_cm3"]
# The void is stated a hair INSIDE the true cavity (Ø78.12 at the rim,
# Ø65.46 at the floor), so it cannot shave the wall: whatever it removes is
# handle. That matters — stated a hundredth too wide it shaved 10 mm3 of wall
# and this check passed with the ends never driven through at all.
reply = ok("ops.clear_void(body_name='Mug', inner_dia_mm=78.0, "
           "from_z_mm=3.5, to_z_mm=96.0, inner_dia_bottom_mm=65.4)")
removed = round((breached - body(reply["state"], "Mug")["volume_cm3"]) * 1000)
check("clear_void takes back the handle ends that reached into the cavity",
      "was sticking into it" in reply["stdout"] and removed > 100,
      (removed, reply["stdout"]))
check("and the handle is still a loop on one lump",
      body(reply["state"], "Mug")["through_holes"] == 1
      and body(reply["state"], "Mug")["disjoint_lumps"] == 1)
reply = ok("ops.clear_void(body_name='Mug', inner_dia_mm=78.0, "
           "from_z_mm=3.5, to_z_mm=96.0, inner_dia_bottom_mm=65.4)")
check("run again on a clear cavity it removes nothing and PASSES",
      "nothing had intruded" in reply["stdout"], reply["stdout"])
check("a void starting at the floor's underside is refused: it takes the floor",
      "takes the floor with it" in refused(
          "ops.clear_void(body_name='Mug', inner_dia_mm=78.0, from_z_mm=0.0, "
          "to_z_mm=96.0)"))
fresh()
ok(MUG)
# The live run that first met this: a mug with a 1.5 mm foot recess under a
# 3 mm floor, and a void stated from z=1.5. That is above the body's lowest
# point, so the bottom check cannot see it; the hole count does.
ok("ops.revolve_profile(body_name='Plug', rim_dia_mm=55, foot_dia_mm=55, "
   "height_mm=1.5)\n"
   "ops.combine(target_body='Mug', tool_body='Plug', operation='cut')")
why = refused("ops.clear_void(body_name='Mug', inner_dia_mm=60.0, "
              "from_z_mm=1.5, to_z_mm=96.0)")
check("a void started inside the floor is refused, and told where the floor is",
      "opened 1 new hole" in why and "solid up to z=3.50 on the axis" in why
      and "start it at from_z_mm=3.50" in why, why)
check("a diameter wider than the body is refused before anything is swept",
      "never wider than" in refused(
          "ops.sweep_handle(body_name='Mug', attach_dia_mm=120.0, "
          "wall_mm=3.5, top_z_mm=85.0, bottom_z_mm=18.0, "
          "clear_depth_mm=30.0, section_dia_mm=11.0)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Curved and stepped revolves weigh what their outline says")

fresh()
# A sphere, as two quarter-circle runs. Its volume is 4/3 pi R3 by a formula
# that shares nothing with the Green's-theorem sum the operation checks
# itself against, so this is the independent test of the ARC term.
reply = ok("ops.revolve_outline(body_name='Ball', stations_mm="
           "[(0, 0, 5.857864), (20, 20, 5.857864), (0, 40)])")
ball = body(reply["state"], "Ball")
check("a sphere stated as two arcs weighs 4/3 pi R3: 33.5103 cm3",
      ball["volume_cm3"] == 33.5103, ball["volume_cm3"])
check("and is exactly 40 across: a positive bulge bows OUTWARD",
      ball["bounding_box_mm"]["max"][:2] == [20.0, 20.0], ball["bounding_box_mm"])
reply = ok("ops.revolve_outline(body_name='Shaft', "
           "stations_mm='10,0; 10,20; 5,20; 5,50')")
check("a stepped shaft is the sum of its cylinders: 8.6394 cm3",
      body(reply["state"], "Shaft")["volume_cm3"] == 8.6394)
check("with no blend anywhere on it",
      body(reply["state"], "Shaft")["tangent_edges"] == 0)
reply = ok("ops.revolve_outline(body_name='Soft', "
           "stations_mm='10,0; 10,20; 5,20; 5,50', corner_r_mm=2.0)")
soft = body(reply["state"], "Soft")
check("rounding its corners changes the volume and adds tangent edges",
      soft["volume_cm3"] == 8.5411 and soft["tangent_edges"] == 8, soft)
check("the output says how many runs are curved",
      "(4 curved)" in reply["stdout"], reply["stdout"])
reply = ok("ops.revolve_outline(body_name='Cone', "
           "stations_mm='30,0; 15,40')")
check("a slanted straight run is a frustum: 65.9734 cm3",
      body(reply["state"], "Cone")["volume_cm3"] == 65.9734,
      body(reply["state"], "Cone")["volume_cm3"])
# The volume identity is a comparison between what the kernel built and what
# the outline must weigh. The kernel builds these exactly, so the guard is
# driven here with the expected figure made wrong for one call: it has to
# refuse rather than accept whatever came out.
why = refused("_real = helpers.revolved_volume\n"
              "helpers.revolved_volume = lambda loop: _real(loop) * 1.5\n"
              "try:\n"
              "    ops.revolve_outline(body_name='Liar', "
              "stations_mm='10,0; 10,20')\n"
              "finally:\n"
              "    helpers.revolved_volume = _real")
check("a revolve that does not weigh what its outline says is refused",
      "is not the one stated" in why, why)
why = refused("ops.revolve_outline(body_name='X', "
              "stations_mm=[(10, 0), (10, 20, -40), (12, 40)])")
check("a bulge that swings past the axis is refused",
      "PAST the axis" in why, why)
check("a station below the one before it is refused",
      "BELOW station 1" in refused(
          "ops.revolve_outline(body_name='X', "
          "stations_mm=[(10, 0), (10, 20), (5, 10)])"))
check("corner radii and bulges together are refused",
      "State one or the other" in refused(
          "ops.revolve_outline(body_name='X', "
          "stations_mm=[(10, 0, 2), (10, 20), (5, 30)], corner_r_mm=1.0)"))
check("a bulge on the last station is refused: nothing leaves it",
      "nothing leaves it" in refused(
          "ops.revolve_outline(body_name='X', "
          "stations_mm=[(10, 0), (10, 20, 3)])"))
check("a negative radius is refused",
      "wrong side of the axis" in refused(
          "ops.revolve_outline(body_name='X', "
          "stations_mm=[(10, 0), (-5, 20)])"))

fresh()
reply = ok("ops.revolve_curved_profile(body_name='Vase', rim_dia_mm=60, "
           "foot_dia_mm=60, height_mm=100, bulge_mm=10)")
vase = body(reply["state"], "Vase")
check("a positive bulge swells: wider than its rim, heavier than a cylinder",
      vase["bounding_box_mm"]["max"][0] == 40.0 and vase["volume_cm3"] == 426.3521,
      vase)
reply = ok("ops.revolve_curved_profile(body_name='Waist', rim_dia_mm=60, "
           "foot_dia_mm=60, height_mm=100, bulge_mm=-10, profile_kind='spline')")
waist = body(reply["state"], "Waist")
check("a negative bulge waists: no wider than its rim, lighter than a cylinder",
      waist["bounding_box_mm"]["max"][0] == 30.0 and waist["volume_cm3"] < 282.7,
      waist)
check("a bulge too small to curve anything is refused",
      "too small to curve" in refused(
          "ops.revolve_curved_profile(body_name='X', rim_dia_mm=60, "
          "foot_dia_mm=60, height_mm=100, bulge_mm=0.01)"))
check("a waist that crosses the axis is refused",
      "crosses the axis" in refused(
          "ops.revolve_curved_profile(body_name='X', rim_dia_mm=20, "
          "foot_dia_mm=20, height_mm=100, bulge_mm=-12)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Outlines, polygons, ovals and lofts")

fresh()
reply = ok("ops.extrude_outline(body_name='L', "
           "outline_mm='0,0; 40,0; 40,10; 10,10; 10,30; 0,30', height_mm=5)")
check("an L-shaped outline is its area times its height: 3.0 cm3",
      body(reply["state"], "L")["volume_cm3"] == 3.0)
reply = ok("ops.extrude_outline(body_name='D', outline_mm="
           "[(100, 0, -10), (120, 0), (120, 20), (100, 20)], height_mm=10)")
d = body(reply["state"], "D")
check("an edge bulged OUT adds its half-disc: 5.5708 cm3",
      d["volume_cm3"] == 5.5708, d["volume_cm3"])
check("and the body reaches 10 mm past the edge it bulges from",
      d["bounding_box_mm"]["min"][1] == -10.0, d["bounding_box_mm"])
reply = ok("ops.extrude_outline(body_name='R', outline_mm="
           "'200,0; 240,0; 240,10; 210,10; 210,30; 200,30', height_mm=5, "
           "corner_r_mm=2, base_z_mm=10)")
r = body(reply["state"], "R")
check("rounded corners change the volume, add blends, and it stands at z=10",
      r["volume_cm3"] == 2.9828 and r["tangent_edges"] == 12
      and r["bounding_box_mm"]["min"][2] == 10.0, r)
why = refused("_real = helpers.exact_area\n"
              "helpers.exact_area = lambda pts: _real(pts) * 1.5\n"
              "try:\n"
              "    ops.extrude_outline(body_name='Liar', "
              "outline_mm='0,0; 10,0; 10,10; 0,10', height_mm=5)\n"
              "finally:\n"
              "    helpers.exact_area = _real")
check("an extrude that does not weigh area x height is refused",
      "not the outline that was asked for" in why, why)
check("an outline that crosses itself is refused",
      "crosses itself" in refused(
          "ops.extrude_outline(body_name='X', "
          "outline_mm='0,0; 10,10; 10,0; 0,10', height_mm=5)"))
check("a corner radius too big for a side is refused with the one that fits",
      "largest radius that fits" in refused(
          "ops.extrude_outline(body_name='X', "
          "outline_mm='0,0; 10,0; 10,10; 0,10', height_mm=5, corner_r_mm=6)"))
reply = ok("ops.extrude_polygon(body_name='Hex', sides=6, across_mm=20, "
           "height_mm=10)")
hexa = body(reply["state"], "Hex")
check("a hexagon 20 across FLATS is 20 across flats and 23.094 across corners",
      hexa["bounding_box_mm"]["max"][:2] == [11.547, 10.0]
      and hexa["volume_cm3"] == 3.4641, hexa)
check("an odd polygon has no across-flats size, and says so",
      "VERTEX opposite every flat" in refused(
          "ops.extrude_polygon(body_name='X', sides=5, across_mm=20, "
          "height_mm=10)"))
check("two sides is not a polygon",
      "3 to 24 sides" in refused(
          "ops.extrude_polygon(body_name='X', sides=2, across_mm=20, "
          "height_mm=10)"))
reply = ok("ops.extrude_ellipse(body_name='Oval', center_x_mm=0, "
           "center_y_mm=100, major_dia_mm=40, minor_dia_mm=20, height_mm=10, "
           "rotate_deg=90)")
oval = body(reply["state"], "Oval")
check("an oval turned 90 degrees has its long axis along Y",
      oval["bounding_box_mm"] == {"min": [-10.0, 80.0, 0.0],
                                  "max": [10.0, 120.0, 10.0]}
      and oval["volume_cm3"] == 6.2832, oval)
check("a minor diameter bigger than the major is refused",
      "MAJOR one is the long diameter" in refused(
          "ops.extrude_ellipse(body_name='X', center_x_mm=0, center_y_mm=0, "
          "major_dia_mm=10, minor_dia_mm=20, height_mm=5)"))
reply = ok("ops.loft(body_name='Neck', bottom_dia_mm=60, top_dia_mm=30, "
           "height_mm=40, base_z_mm=50)")
neck = body(reply["state"], "Neck")
check("a loft is the frustum between its two circles, at its own height",
      neck["volume_cm3"] == 65.9734
      and neck["bounding_box_mm"]["min"][2] == 50.0
      and neck["bounding_box_mm"]["max"][2] == 90.0, neck)

# ═════════════════════════════════════════════════════════════════════════════
section("Cuts into a side, an underside, and along an axis")


def block():
    fresh()
    return ok("ops.extrude_rectangle(body_name='Blk', length_mm=60, "
              "width_mm=40, height_mm=20)")


block()
reply = ok("ops.face_pocket(body_name='Blk', face='front', center_x_mm=0, "
           "center_y_mm=-20, center_z_mm=10, length_mm=20, width_mm=10, "
           "depth_mm=5)")
blk = body(reply["state"], "Blk")
check("a pocket in the FRONT face removes length x width x depth",
      blk["volume_cm3"] == 47.0 and "(100%)" in reply["stdout"], reply["stdout"])
check("it is blind: no hole through the part", blk["through_holes"] == 0)
reply = ok("ops.face_pocket(body_name='Blk', face='bottom', center_x_mm=0, "
           "center_y_mm=0, center_z_mm=0, length_mm=20, depth_mm=4, "
           "shape='round')")
blk = body(reply["state"], "Blk")
check("a round recess in the UNDERSIDE takes its disc off the base",
      blk["base_footprint_mm2"] == 2085.84, blk["base_footprint_mm2"])
check("and the box is unchanged: the recess is inside the part",
      blk["bounding_box_mm"]["min"][2] == 0.0)
check("a pocket deeper than the part is refused: it would be a hole",
      "came out of the far side" in refused(
          "ops.face_pocket(body_name='Blk', face='right', center_x_mm=30, "
          "center_y_mm=0, center_z_mm=10, length_mm=10, width_mm=5, "
          "depth_mm=70)"))
check("a pocket hanging off the face is refused as cutting air",
      "cutting air" in refused(
          "ops.face_pocket(body_name='Blk', face='top', center_x_mm=34, "
          "center_y_mm=0, center_z_mm=20, length_mm=20, width_mm=20, "
          "depth_mm=3)"))
# A BLOCK CUT OR JOINED IN ONE STEP. A cavity used to be a second block and a
# [combine]: four features and a tool body left lying about when the combine
# failed, which is how 20261008_181909's box reached 52 timeline features.
fresh()
ok("ops.extrude_rectangle(body_name='Box', length_mm=60, width_mm=40, "
   "height_mm=20)")
reply = ok("ops.extrude_rectangle(body_name='Box', length_mm=56, width_mm=36, "
           "height_mm=20, base_z_mm=2, operation='cut')")
box = body(reply["state"], "Box")
check("operation='cut' takes the block out of the body named, in one step",
      box["volume_cm3"] == 11.712 and len(reply["state"]["bodies"]) == 1, box)
check("  ...and it is ONE operation on the log, a cut",
      [e["entity_type"] for e in reply["state"]["timeline"]]
      == ["ExtrudeFeature", "CutFeature"], reply["state"]["timeline"])
reply = ok("ops.extrude_rectangle(body_name='Box', length_mm=2, width_mm=36, "
           "height_mm=10, center_x_mm=26, base_z_mm=1, operation='join')")
# 2 x 36 x 10 is 0.72 cm3, less the 1 mm of floor it stands in (0.072).
check("operation='join' adds a block onto it",
      abs(body(reply["state"], "Box")["volume_cm3"] - 12.36) < 1e-3,
      body(reply["state"], "Box"))
miss = refused("ops.extrude_rectangle(body_name='Box', length_mm=5, "
               "width_mm=5, height_mm=5, center_x_mm=80, operation='cut')")
check("a cut that misses the body is refused, saying where the body is",
      "the cut removed nothing" in miss and "spans x -30.0..30.0" in miss, miss)
touch = refused("ops.extrude_rectangle(body_name='Box', length_mm=5, "
                "width_mm=5, height_mm=5, center_x_mm=32.5, operation='join')")
check("a join that only touches is refused",
      "only touches" in touch, touch)
reply = ok("ops.extrude_polygon(body_name='Box', sides=6, across_mm=6, "
           "height_mm=8, center_x_mm=-20, center_y_mm=10, base_z_mm=1, "
           "operation='join')")
check("a hex boss joins onto the floor it stands in, as one operation",
      len(reply["state"]["bodies"]) == 1
      and reply["state"]["timeline"][-1]["entity_type"] == "JoinFeature",
      reply["state"]["timeline"][-1])
check("a join or cut onto a body that does not exist is refused",
      "no body named 'Nope'" in refused(
          "ops.extrude_rectangle(body_name='Nope', length_mm=5, width_mm=5, "
          "height_mm=5, operation='cut')"))

# FOUR SCREW HOLES ARE ONE CUT. 20261008_144235 drilled four corner holes as
# four actions; more_centers_mm makes it one.
fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=60, width_mm=40, "
   "height_mm=5)")
reply = ok("ops.hole(body_name='Plate', center_x_mm=25, center_y_mm=15, "
           "dia_mm=3.2, more_centers_mm='-25,15,25,-15,-25,-15')")
plate = body(reply["state"], "Plate")
check("one hole step drills all four corners",
      plate["through_holes"] == 4 and len(reply["state"]["timeline"]) == 2,
      (plate["through_holes"], reply["state"]["timeline"]))
off = refused("ops.hole(body_name='Plate', center_x_mm=0, center_y_mm=0, "
              "dia_mm=3.2, more_centers_mm='80,0')")
check("a centre off the part fails the whole step, saying which were asked",
      "2 holes were asked for" in off and "(80.0, 0.0)" in off, off)
check("an odd count of coordinates is refused",
      "x,y PAIRS" in refused("ops.hole(body_name='Plate', center_x_mm=0, "
                             "center_y_mm=0, dia_mm=3, more_centers_mm='5')"))

# A POCKET THAT REMOVES NOTHING SAYS WHY, AND WHERE. 20261008_181909 put four
# M3 holes at (41.75, 25.65) on a box whose top was a 1.7 mm rim, was told
# only "not on the top face, or off the edge of it", and spent eight attempts
# changing Z. The same box, here:
fresh()
ok("ops.extrude_rectangle(body_name='Base', length_mm=93.5, width_mm=61.3, "
   "height_mm=24.6)")
ok("ops.shell_body(body_name='Base', wall_mm=1.7, open_face='top')")
rim = refused("ops.face_pocket(body_name='Base', face='top', "
              "center_x_mm=41.75, center_y_mm=25.65, center_z_mm=22.9, "
              "length_mm=3.2, depth_mm=4, shape='round', through='no')")
check("a hole over the cavity is told there is no material under it",
      "no material under (41.75, 25.65" in rim, rim)
check("  ...and how wide the rim it could have used is",
      "runs 1.7" in rim, rim)
check("  ...and that NO position on that rim takes a Ø3.2 hole",
      "no position on that face can take it" in rim
      and "plan change" in rim, rim)
check("  ...in a message the builder is shown whole",
      len(rim) <= 600, len(rim))     # llm.ERROR_PREVIEW_CHARS
fresh()
ok("ops.extrude_rectangle(body_name='Thick', length_mm=60, width_mm=40, "
   "height_mm=20)")
ok("ops.shell_body(body_name='Thick', wall_mm=8, open_face='top')")
thick = refused("ops.face_pocket(body_name='Thick', face='top', "
                "center_x_mm=20, center_y_mm=0, center_z_mm=20, "
                "length_mm=3.2, depth_mm=4, shape='round')")
check("on a rim wide enough, it names a centre that fits",
      "fits centred at (26.00, 0.00" in thick, thick)
off = refused("ops.face_pocket(body_name='Thick', face='top', "
              "center_x_mm=45, center_y_mm=0, center_z_mm=20, "
              "length_mm=3.2, depth_mm=4, shape='round')")
check("a point off the part entirely is measured the same way",
      "no material under (45.00" in off and "fits centred at" in off, off)
block()                      # the checks below cut into the plain block
check("a rect pocket with no width is refused",
      "needs width_mm" in refused(
          "ops.face_pocket(body_name='Blk', face='top', center_x_mm=0, "
          "center_y_mm=0, center_z_mm=20, length_mm=20, depth_mm=3)"))
check("a round pocket with a width is refused",
      "is one diameter" in refused(
          "ops.face_pocket(body_name='Blk', face='top', center_x_mm=0, "
          "center_y_mm=0, center_z_mm=20, length_mm=20, width_mm=5, "
          "depth_mm=3, shape='round')"))
# A FINGER NOTCH THROUGH AN OPEN RIM IS A U-CUT: it adds no hole, and four of
# them on 20261012's SD-card holder were refused as "opened no passage".
fresh()
ok("ops.extrude_rectangle(body_name='Card', length_mm=40, width_mm=28.4, "
   "height_mm=4.3)")
ok("ops.cut_pocket(body_name='Card', center_x_mm=0, center_y_mm=0, "
   "length_mm=32.4, width_mm=24.4, depth_mm=2.3)")
reply = ok("ops.face_pocket(body_name='Card', face='front', center_x_mm=0, "
           "center_y_mm=-14.2, center_z_mm=3.15, length_mm=12, width_mm=4.3, "
           "depth_mm=2, through='yes')")
check("a notch through an open pocket's rim is a window, though it adds no hole",
      reply["status"] == "success" and "breaks through the wall" in reply["stdout"],
      reply["stdout"] or reply["error"])
fresh()
ok("ops.extrude_rectangle(body_name='Card', length_mm=40, width_mm=28.4, "
   "height_mm=4.3)")
ok("ops.cut_pocket(body_name='Card', center_x_mm=0, center_y_mm=0, "
   "length_mm=32.4, width_mm=24.4, depth_mm=2.3)")
why = refused("ops.face_pocket(body_name='Card', face='front', center_x_mm=0, "
              "center_y_mm=-14.2, center_z_mm=3.15, length_mm=12, width_mm=4.3, "
              "depth_mm=1, through='yes')")
check("  ...while one that stops short of the rim's far side is still refused",
      "opened no passage" in why, why)
# A WINDOW THROUGH A WALL. Nothing in the catalog could open a side wall:
# 20261002_145745 asked `slot_cut` (which cuts down, along Z) and then a blind
# `face_pocket` (refused for coming out the far side) for a GPIO opening,
# three refusals in all, before cutting it as a block and a boolean.
shelled_box()
window = ("ops.face_pocket(body_name='Box', face='front', center_x_mm=0, "
          "center_y_mm=-30, center_z_mm=20, length_mm=40, width_mm=6, "
          "depth_mm={depth}{extra})")
why = refused(window.format(depth=3, extra=""))
check("a blind pocket as deep as the wall is still refused",
      "opened 1 new hole" in why, why)
check("  ...and now says how to ask for a window", "through='yes'" in why, why)
reply = ok(window.format(depth=3, extra=", through='yes'"))
check("the same call with through='yes' opens the wall",
      reply["status"] == "success"
      and body(reply["state"], "Box")["through_holes"] == 1,
      reply["stdout"] or reply["error"])
check("  ...and the box is still one body with its top open",
      len(reply["state"]["bodies"]) == 1
      and body(reply["state"], "Box")["top_opening_mm2"] > 0)
# A window cut across one already there JOINS it: one passage, made wider.
# The hole count does not move, and this was refused as "opened no passage"
# at every depth a Pi 5 case's builder tried for a USB-A opening beside its
# Ethernet opening (20261011_080957, 20261011_070636, 20261011_024959).
joined = ("ops.face_pocket(body_name='Box', face='front', center_x_mm={x}, "
          "center_y_mm=-30, center_z_mm=20, length_mm=20, width_mm=6, "
          "depth_mm={depth}, through='yes')")
why = refused(joined.format(x=-15, depth=1))
check("a window over an opening that stops short of the wall is still refused",
      "opened no passage" in why, why)
reply = ok(joined.format(x=15, depth=3))
check("a window that joins an opening already there is one wider opening",
      reply["status"] == "success"
      and body(reply["state"], "Box")["through_holes"] == 1
      and "joins an opening already there" in reply["stdout"],
      reply["stdout"] or reply["error"])
why = refused("ops.face_pocket(body_name='Box', face='back', center_x_mm=0, "
              "center_y_mm=30, center_z_mm=20, length_mm=20, width_mm=6, "
              "depth_mm=1, through='yes')")
check("a through cut shallower than the wall is refused: it opened nothing",
      "opened no passage" in why and "at least the wall" in why, why)
why = refused("ops.face_pocket(body_name='Box', face='left', center_x_mm=-40, "
              "center_y_mm=0, center_z_mm=20, length_mm=20, width_mm=6, "
              "depth_mm=85, through='yes')")
check("  and one that carries on through the wall opposite is refused too",
      "through 2 walls" in why, why)
reply = ok("ops.face_pocket(body_name='Box', face='right', center_x_mm=40, "
           "center_y_mm=0, center_z_mm=20, length_mm=20, width_mm=6, "
           "depth_mm=6, through='yes')")
check("  a depth past the wall and short of the far side is one window",
      reply["status"] == "success"
      and body(reply["state"], "Box")["through_holes"] == 2,
      reply["stdout"] or reply["error"])

# A WINDOW THAT HANGS OFF ITS FACE. 20261013's iPhone case cut a 72 x 148 mm
# screen opening centred 74 mm up a face that runs -75.8..75.8 (the position
# was measured from the phone's bottom edge, not the case's centre). The blind
# pocket was refused for cutting air; a through window was not, so the kernel
# said "removed 51%" and succeeded, and half the front stayed shut.
fresh()
ok("ops.extrude_rectangle(body_name='Outer', length_mm=75.6, width_mm=151.6, "
   "height_mm=12, base_z_mm=-6, center_x_mm=0, center_y_mm=0)")
ok("ops.extrude_rectangle(body_name='Inner', length_mm=72, width_mm=148, "
   "height_mm=8.4, base_z_mm=-4.2, center_x_mm=0, center_y_mm=0)")
ok("ops.combine(target_body='Outer', tool_body='Inner', operation='cut', "
   "result_name='Case')")
screen = ("ops.face_pocket(body_name='Case', face='top', center_x_mm=0, "
          "center_y_mm={y}, center_z_mm=6, length_mm=72, width_mm=148, "
          "depth_mm=1.8, through='yes')")
why = refused(screen.format(y=74))
check("a through window hanging 72 mm off its face is refused",
      "hangs off the top face" in why, why)
check("  ...saying how much of it is off and how far it reaches",
      "% of its area past the edge" in why and "beyond it" in why, why)
check("  ...and the centre that fits it, and the face's own, measured on it",
      "nearest centre that lies on the face is (0.00, 1.80," in why
      and "face's own centre is (0.00, 0.00, 6.00)" in why, why)
check("  ...and nothing was cut",
      body(K.request("get_state")["state"], "Case")["volume_cm3"] == 48.0211)
reply = ok(screen.format(y=0))
check("the same window centred on the face is cut, and the front is open",
      reply["status"] == "success"
      and body(reply["state"], "Case")["top_opening_mm2"] > 10000,
      reply["stdout"] or reply["error"])
# A slot that overshoots the edge by a millimetre or two is a notch, not a
# wrong frame, and stays allowed.
fresh()
ok("ops.extrude_rectangle(body_name='Box2', length_mm=60, width_mm=40, "
   "height_mm=20)")
reply = ok("ops.face_pocket(body_name='Box2', face='right', center_x_mm=0, "
           "center_y_mm=0, center_z_mm=10, length_mm=12, width_mm=24, "
           "depth_mm=3, through='no')")
check("a pocket wholly on its face is untouched by the hang-off guard",
      reply["status"] == "success", reply["stdout"] or reply["error"])
fresh()
ok("ops.extrude_rectangle(body_name='Case', length_mm=75.6, width_mm=151.6, "
   "height_mm=12, base_z_mm=-6, center_x_mm=0, center_y_mm=0)")
ok("ops.extrude_rectangle(body_name='In', length_mm=72, width_mm=148, "
   "height_mm=8.4, base_z_mm=-4.2, center_x_mm=0, center_y_mm=0)")
ok("ops.combine(target_body='Case', tool_body='In', operation='cut', "
   "result_name='Shell')")
reply = ok("ops.face_pocket(body_name='Shell', face='left', center_x_mm=-37.8, "
           "center_y_mm=75.0, center_z_mm=0, length_mm=3, width_mm=6, "
           "depth_mm=1.8, through='yes')")
check("a notch that runs a little past the face's edge is still cut",
      reply["status"] == "success", reply["stdout"] or reply["error"])
why = refused("ops.face_pocket(body_name='Shell', face='left', "
              "center_x_mm=-37.8, center_y_mm=84, center_z_mm=0, length_mm=3, "
              "width_mm=6, depth_mm=1.8, through='yes')")
check("a small window wholly off the face is refused, naming the face's extent",
      "hangs off the left face" in why or "removed nothing" in why, why)

block()
ok("add_body('Drum', Part.makeCylinder(20, 30, V(100, 0, 0)))")
check("a round side has no flat face to pocket",
      "no flat front face" in refused(
          "ops.face_pocket(body_name='Drum', face='front', center_x_mm=100, "
          "center_y_mm=-20, center_z_mm=15, length_mm=5, width_mm=5, "
          "depth_mm=2)"))

block()
reply = ok("ops.counterbore(body_name='Blk', center_x_mm=-20, center_y_mm=10, "
           "clearance_dia_mm=5, head_dia_mm=10, head_depth_mm=4)")
check("a counterbore is a through hole with a wider recess: 47.3717 cm3",
      body(reply["state"], "Blk")["volume_cm3"] == 47.3717
      and body(reply["state"], "Blk")["through_holes"] == 1,
      body(reply["state"], "Blk"))
check("a head no wider than its shank is refused",
      "must be WIDER" in refused(
          "ops.counterbore(body_name='Blk', center_x_mm=0, center_y_mm=0, "
          "clearance_dia_mm=6, head_dia_mm=6, head_depth_mm=3)"))
check("a recess as deep as the part is refused",
      "as deep as the whole part" in refused(
          "ops.counterbore(body_name='Blk', center_x_mm=0, center_y_mm=0, "
          "clearance_dia_mm=4, head_dia_mm=8, head_depth_mm=20)"))
reply = ok("ops.slot_cut(body_name='Blk', center_x_mm=10, center_y_mm=-8, "
           "length_mm=20, width_mm=6)")
check("a through slot removes its obround and adds a hole",
      "holes 1 -> 2" in reply["stdout"]
      and "removed 2245.5 of an expected 2245.5" in reply["stdout"],
      reply["stdout"])
reply = ok("ops.slot_cut(body_name='Blk', center_x_mm=10, center_y_mm=10, "
           "length_mm=20, width_mm=6, depth_mm=3, through='no', "
           "rotate_deg=0)")
check("a blind slot stops inside: the hole count does not move",
      "holes 2 -> 2" in reply["stdout"], reply["stdout"])
check("a slot no longer than it is wide is refused",
      "must exceed its width" in refused(
          "ops.slot_cut(body_name='Blk', center_x_mm=0, center_y_mm=0, "
          "length_mm=6, width_mm=6)"))
check("a blind slot as deep as the part is refused",
      "as deep as 'Blk' is tall" in refused(
          "ops.slot_cut(body_name='Blk', center_x_mm=-20, center_y_mm=-10, "
          "length_mm=12, width_mm=4, depth_mm=20, through='no')"))
check("a through slot running off the edge is refused: a notch is not a slot",
      "clipped an edge" in refused(
          "ops.slot_cut(body_name='Blk', center_x_mm=34, center_y_mm=-15, "
          "length_mm=20, width_mm=4, rotate_deg=0)"))
check("a blind slot running off the edge is refused as cutting air",
      "cutting air" in refused(
          "ops.slot_cut(body_name='Blk', center_x_mm=38, center_y_mm=-15, "
          "length_mm=20, width_mm=4, depth_mm=3, through='no')"))

block()
reply = ok("ops.rod(body_name='Pin', axis='x', start_x_mm=-10, start_y_mm=60, "
           "start_z_mm=5, length_mm=20, dia_mm=6, operation='new')")
pin = body(reply["state"], "Pin")
check("a new rod along X runs from its start, the length asked for",
      pin["bounding_box_mm"] == {"min": [-10.0, 57.0, 2.0],
                                 "max": [10.0, 63.0, 8.0]}, pin["bounding_box_mm"])
reply = ok("ops.rod(body_name='Blk', axis='y', start_x_mm=-25, "
           "start_y_mm=-25, start_z_mm=10, length_mm=50, dia_mm=4, "
           "operation='cut')")
check("a rod cut along Y bores the part through its side",
      body(reply["state"], "Blk")["through_holes"] == 1
      and body(reply["state"], "Blk")["volume_cm3"] == 47.4973,
      body(reply["state"], "Blk"))
reply = ok("ops.rod(body_name='Blk', axis='z', start_x_mm=25, start_y_mm=15, "
           "start_z_mm=18, length_mm=12, dia_mm=6, operation='join')")
check("a rod joined from INSIDE the part stands 10 proud of it",
      body(reply["state"], "Blk")["bounding_box_mm"]["max"][2] == 30.0)
check("a rod that only touches the surface is refused",
      "only touches" in refused(
          "ops.rod(body_name='Blk', axis='z', start_x_mm=25, start_y_mm=-15, "
          "start_z_mm=20, length_mm=12, dia_mm=6, operation='join')"))
check("a rod joined nowhere near the part is refused",
      "pieces" in refused(
          "ops.rod(body_name='Blk', axis='z', start_x_mm=125, start_y_mm=0, "
          "start_z_mm=30, length_mm=12, dia_mm=6, operation='join')"))
check("a rod cut that misses is refused",
      "does not pass through" in refused(
          "ops.rod(body_name='Blk', axis='y', start_x_mm=200, start_y_mm=-25, "
          "start_z_mm=10, length_mm=50, dia_mm=4, operation='cut')"))
check("a new rod cannot take a name that exists, and is pointed at join/cut",
      "needs a name of its own" in refused(
          "ops.rod(body_name='Pin', axis='z', start_x_mm=0, start_y_mm=0, "
          "start_z_mm=0, length_mm=5, dia_mm=2, operation='new')"))

# ═════════════════════════════════════════════════════════════════════════════
section("Rings turned about the axis, and a shell that follows them")

# These features stand on the surface the body HAS, read off it (MAX-47).
# The stated surface diameters are accepted and not used, so a stated value
# that is wrong is no longer a way to make one miss; the checks that used to
# do that now assert it lands on the real surface instead.


def integral(f, lo, hi, n=400):
    """Simpson's rule. Independent of anything the kernel computes."""
    h = (hi - lo) / n
    return h / 3 * sum((1 if i in (0, n) else 4 if i % 2 else 2)
                       * f(lo + i * h) for i in range(n + 1))


def tum_r(z):
    """The tumbler's radius: Ø62 at the foot to Ø70 at z=100."""
    return 31.0 + 0.04 * z


fresh()
ok("add_body('Cyl', Part.makeCylinder(30, 100))")
reply = ok("ops.groove(body_name='Cyl', center_z_mm=50, width_mm=6, "
           "depth_mm=2)")
check("a groove cut removes its ring: pi (30^2 - 28^2) 6",
      body(reply["state"], "Cyl")["volume_cm3"] == 280.5568,
      body(reply["state"], "Cyl")["volume_cm3"])
reply = ok("ops.groove(body_name='Cyl', center_z_mm=20, width_mm=6, "
           "depth_mm=2, operation='raise')")
check("a raised band adds its ring and widens the body to 64",
      body(reply["state"], "Cyl")["volume_cm3"] == 282.8941
      and body(reply["state"], "Cyl")["bounding_box_mm"]["max"][0] == 32.0,
      body(reply["state"], "Cyl"))
check("a ring outside the body's height is refused",
      "lies outside" in refused(
          "ops.groove(body_name='Cyl', center_z_mm=150, width_mm=6, "
          "depth_mm=2)"))
reply = ok("ops.groove(body_name='Cyl', center_z_mm=80, width_mm=6, "
           "depth_mm=2, surface_dia_bottom_mm=70)")
check("on a round body the stated diameters are not used: a lone edge "
      "diameter, wider than the body, is cut 2 mm into the Ø60 there",
      reply["status"] == "success"
      and abs(282.8941 - body(reply["state"], "Cyl")["volume_cm3"]
              - math.pi * (900 - 784) * 6 / 1000) < 0.0005
      and "(not used)" in reply["stdout"], reply.get("error") or reply["stdout"])

fresh()
state = ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [31, 0], [35, 100], [0, 100]])")["state"]
before = body(state, "Tum")["volume_cm3"] * 1000
reply = ok("ops.groove(body_name='Tum', center_z_mm=12, width_mm=4, "
           "depth_mm=1.5, operation='raise')")
grew = body(reply["state"], "Tum")["volume_cm3"] * 1000 - before
want = integral(lambda z: math.pi * ((tum_r(z) + 1.5) ** 2 - tum_r(z) ** 2),
                10, 14)
check("a band raised on a taper with no diameter stated stands on the "
      "surface at its own height, not off the widest one",
      "pieces 1" in reply["stdout"] and abs(grew - want) < 1, (grew, want))
reply = ok("ops.groove(body_name='Tum', center_z_mm=80, width_mm=4, "
           "depth_mm=1.5, operation='raise', surface_dia_mm=62.96)")
check("a stated diameter the surface does not have there is shown, not "
      "used: the band fuses all the same",
      "pieces 1" in reply["stdout"] and "(not used)" in reply["stdout"],
      reply["stdout"])
reply = ok("ops.shell_body(body_name='Tum', wall_mm=2, open_face='top')")
check("the banded tumbler still shells",
      reply["status"] == "success"
      and body(reply["state"], "Tum")["top_opening_mm2"] > 3000,
      reply.get("error") or reply["stdout"])
why = refused("ops.groove(body_name='Tum', center_z_mm=50, width_mm=4, "
              "depth_mm=3)")
check("a groove deeper than the wall is refused before it severs the "
      "vessel, saying how thick the wall is and by how much",
      "the wall is 2.0 mm thick" in why and "1.0 mm too deep" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("Flutes, ribs and holes on a round side")


def lens(big, small, apart):
    """Area two circles share. Independent of anything the kernel computes."""
    a = small * small * math.acos(
        (apart * apart + small * small - big * big) / (2 * apart * small))
    b = big * big * math.acos(
        (apart * apart + big * big - small * small) / (2 * apart * big))
    c = 0.5 * math.sqrt((-apart + small + big) * (apart + small - big)
                        * (apart - small + big) * (apart + small + big))
    return a + b - c


FLUTE = ("ops.flute_band(body_name='{body}', count={n}, flute_dia_mm={d}, "
         "depth_mm={depth}, from_z_mm={lo}, to_z_mm={hi}{more})")


def flute(body="Cyl", n=8, d=6, depth=1.5, lo=20, hi=60, more=""):
    return FLUTE.format(body=body, n=n, d=d, depth=depth, lo=lo, hi=hi,
                        more=more)


HOLES = ("ops.perforate_surface(body_name='{body}', hole_dia_mm={d}, "
         "count={n}, from_z_mm={lo}, to_z_mm={hi}, surface_dia_bottom_mm="
         "{dlo}, surface_dia_top_mm={dhi}, depth_mm={depth}{more})")


def pierce(body="Pot", d=4, n=8, lo=20, hi=50, dlo=60, dhi=60, depth=5,
           more=""):
    return HOLES.format(body=body, d=d, n=n, lo=lo, hi=hi, dlo=dlo, dhi=dhi,
                        depth=depth, more=more)


def volume(reply, name):
    return body(reply["state"], name)["volume_cm3"] * 1000


fresh()
ok("add_body('Cyl', Part.makeCylinder(30, 100))")
reply = ok(flute())
took = 282743.3388 - body(reply["state"], "Cyl")["volume_cm3"] * 1000
check("eight flutes each remove the lens a Ø6 cutter shares with the body",
      abs(took - 8 * lens(30, 3, 31.5) * 40) < 1.0,
      (took, 8 * lens(30, 3, 31.5) * 40))
check("a flute that stays in the wall opens no hole",
      body(reply["state"], "Cyl")["through_holes"] == 0)
before = body(reply["state"], "Cyl")["volume_cm3"] * 1000
reply = ok(flute(n=6, depth=2, lo=70, hi=90, more=", operation='raise'"))
grew = body(reply["state"], "Cyl")["volume_cm3"] * 1000 - before
check("raised, each adds its circle less the same kind of lens",
      abs(grew - 6 * (math.pi * 9 - lens(30, 3, 29)) * 20) < 1.0,
      (grew, 6 * (math.pi * 9 - lens(30, 3, 29)) * 20))
check("...and the body is one piece 2 mm wider each side",
      body(reply["state"], "Cyl")["bounding_box_mm"]["max"][0] == 32.0
      and body(reply["state"], "Cyl")["disjoint_lumps"] == 1,
      body(reply["state"], "Cyl"))
why = refused(flute(n=40))
# Read at azimuth 0, the side is the floor of the flute already cut there,
# r 28.5, so a new cutter's axis sits at 28.5 - 1.5 + 3 = 30.
check("flutes that would merge into each other are refused, by arithmetic "
      "on the surface as it now is",
      "overlap each other" in why
      and f"{2 * 30 * math.sin(math.pi / 40):.1f} mm" in why, why)
before = volume(reply, "Cyl")
reply = ok(flute(n=32, lo=5, hi=15))
check("under a raised band the surface is still Ø60: 32 Ø6 flutes at "
      "r=31.5, 6.17 mm apart, build and take their lens",
      abs(before - volume(reply, "Cyl") - 32 * lens(30, 3, 31.5) * 10) < 1.0,
      (before - volume(reply, "Cyl"), 32 * lens(30, 3, 31.5) * 10))
before = volume(reply, "Cyl")
reply = ok(flute(depth=2, lo=62, hi=68,
                 more=", operation='raise', surface_dia_mm=40"))
check("raised flutes stated on a Ø40 the body does not have stand on the "
      "Ø60 it does",
      abs(volume(reply, "Cyl") - before
          - 8 * (math.pi * 9 - lens(30, 3, 29)) * 6) < 1.0,
      (volume(reply, "Cyl") - before, 8 * (math.pi * 9 - lens(30, 3, 29)) * 6))
check("fewer than three is not a band",
      "3 to 64" in refused(flute(n=2)))
check("a raised flute thinner than it stands proud would float",
      "cannot stand" in refused(flute(d=2, depth=3,
                                      more=", operation='raise'")))
check("a band above the body is refused",
      "lies outside" in refused(flute(lo=120, hi=140)))
reply = ok(flute(lo=92, hi=98, more=", surface_dia_top_mm=70"))
check("a lone end diameter, wider than the body ever is, is shown and not "
      "used, so not refused",
      reply["status"] == "success" and "(not used)" in reply["stdout"],
      reply.get("error") or reply["stdout"])

fresh()
state = ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [31, 0], [35, 100], [0, 100]])")["state"]
before = body(state, "Tum")["volume_cm3"] * 1000
reply = ok(flute(body="Tum", n=10))
want = 10 * integral(lambda z: lens(tum_r(z), 3, tum_r(z) + 1.5), 20, 60)
check("on a taper the flutes follow the surface with nothing stated: the "
      "same bite at every height",
      abs(before - volume(reply, "Tum") - want) < 0.005 * want,
      (before - volume(reply, "Tum"), want))
reply = ok(flute(body="Tum", n=10, depth=5, lo=70, hi=90,
                 more=", operation='raise'"))
# Asked of a slice, not of the volume: measured on FreeCAD 1.1.4, `Volume`
# of a cone fused with these oblique (B-spline) flutes reads 2% light, while
# its slices integrate to the formula to 0.001%.
sliced = K.request("execute_script", script=(
    "s = body('Tum')\n"
    "print(sum(Part.Face(w).Area for w in s.slice(V(0, 0, 1), 80.0)))"))
added = float(sliced["stdout"].split()[-1]) - math.pi * tum_r(80) ** 2
want = 10 * (math.pi * 9 - lens(tum_r(80), 3, tum_r(80) + 2))
check("...and raised, they stand on it rather than floating off the widest "
      "diameter: at z=80 each adds its circle less the lens it sinks in by",
      body(reply["state"], "Tum")["disjoint_lumps"] == 1
      and abs(added - want) < 0.001 * want, (added, want))
before = volume(reply, "Tum")
reply = ok(pierce(body="Tum", n=6, lo=92, hi=98, dlo=70, dhi=70, depth=2,
                  more=", through='no'"))
check("blind dimples stated a millimetre outside the surface land on it",
      reply["status"] == "success"
      and before - volume(reply, "Tum") > 0.6 * 6 * math.pi * 4 * 2,
      reply.get("error") or reply["stdout"])
fresh()
ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [31, 0], [35, 100], [0, 100]])")
ok("ops.shell_body(body_name='Tum', wall_mm=2, open_face='top')")
why = refused(flute(body="Tum", n=10, depth=3, lo=70, hi=90,
                    more=", surface_dia_bottom_mm=67.6, "
                         "surface_dia_top_mm=69.2"))
check("flutes deeper than the wall are refused before they open the "
      "cavity, with the wall and the excess",
      "the wall is 2.0 mm thick" in why and "1.0 mm too deep" in why, why)

fresh()
ok("add_body('Pot', Part.makeCylinder(30, 60))")
ok("ops.shell_body(body_name='Pot', wall_mm=3, open_face='top')")
why = refused(pierce(depth=2))
check("holes stated THROUGH that stop inside the wall are refused, saying "
      "by how much",
      "stopped inside the wall" in why and "stops 1.0 mm short" in why, why)
reply = ok(pierce(depth=2, more=", through='no'"))
check("the same holes stated blind are dimples: no passage opened",
      body(reply["state"], "Pot")["through_holes"] == 0
      and body(reply["state"], "Pot")["volume_cm3"] < 39.1034)
why = refused(pierce(depth=5, lo=2, hi=18, more=", through='no'"))
check("blind holes that come out of the far side are refused, saying by how "
      "much",
      "stated blind" in why and "goes 2.0 mm past it" in why, why)
reply = ok(pierce(n=6, lo=5, hi=50, more=", rings=2"))
check("two rings of six through holes are twelve passages, at z 20 and 35",
      body(reply["state"], "Pot")["through_holes"] == 12
      and "at z 20.0, 35.0" in reply["stdout"], reply["stdout"])
around = K.request("execute_script", script=(
    "s = body('Pot')\n"
    "for deg in (0, 20, 60, 120, 180, 240, 300):\n"
    "    a = math.radians(deg)\n"
    "    print(deg, s.isInside(V(28.5 * math.cos(a), 28.5 * math.sin(a), 35), "
    "1e-6, True))"))
check("the six are spread round the WHOLE turn: the wall is open every 60 "
      "degrees and solid between",
      around["stdout"].split() == ["0", "False", "20", "True", "60", "False",
                                   "120", "False", "180", "False", "240",
                                   "False", "300", "False"],
      around["stdout"])
fresh()
ok("add_body('Pot', Part.makeCylinder(30, 60))")
ok("ops.shell_body(body_name='Pot', wall_mm=3, open_face='top')")
check("holes that would run into each other are refused",
      "run into each other" in refused(pierce(n=60)))
check("rings that would run into each other are refused",
      "between them" in refused(pierce(lo=20, hi=30, more=", rings=3")))
check("a depth that reaches the axis is refused",
      "reaches the axis" in refused(pierce(depth=40)))
check("a field past the ceiling is refused",
      "128 is the ceiling" in refused(pierce(d=1, n=20, more=", rings=7")))

fresh()
ok("add_body('Sealed', Part.makeCylinder(30, 60).cut("
   "Part.makeCylinder(27, 54, V(0, 0, 3))))")
reply = ok(pierce(body="Sealed", n=4, lo=20, hi=40))
check("the first hole into a SEALED cavity merges two shells instead of "
      "adding a passage: four holes read three, and that is accepted",
      body(reply["state"], "Sealed")["through_holes"] == 3
      and "shells 2 -> 1" in reply["stdout"], reply["stdout"])

fresh()
ok("ops.revolve_outline(body_name='Cone', stations_mm="
   "[[0, 0], [40, 0], [15, 40], [0, 40]])")
ok("ops.shell_body(body_name='Cone', wall_mm=3, open_face='bottom')")
reply = ok(pierce(body="Cone", d=5, lo=10, hi=30, dlo=67.5, dhi=42.5,
                  depth=3.4))
check("on a steep cone the holes run along the surface normal and all "
      "eight break through",
      body(reply["state"], "Cone")["through_holes"] == 8, reply["stdout"])

fresh()
ok("ops.revolve_outline(body_name='Dish', stations_mm="
   "[[0, 0], [45, 0], [5, 15], [0, 15]])")
ok("ops.shell_body(body_name='Dish', wall_mm=3, open_face='bottom')")
reply = ok(pierce(body="Dish", d=1.5, n=8, lo=4, hi=10, dlo=68.667,
                  dhi=36.667, depth=4))
check("on a shallow dish a hole drilled RADIALLY would run along the wall; "
      "drilled along the normal, 4 mm clears a 3 mm wall",
      body(reply["state"], "Dish")["through_holes"] == 8, reply["stdout"])

fresh()
ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [31, 0], [35, 100], [0, 100]])")
why = refused("from athena_kernel import surface as _s\n"
              "_real_outer, _real_genus = _s._Meridian.outer, model.genus\n"
              "_s._Meridian.outer = lambda self, z: (\n"
              "    None if _real_outer(self, z) is None\n"
              "    else _real_outer(self, z) + 5)\n"
              "model.genus = lambda shape: None\n"
              "try:\n    " + pierce(body="Tum", n=6, lo=10, hi=20, dlo=70,
                                      dhi=70, depth=2,
                                      more=", through='no'") + "\n"
              "finally:\n"
              "    _s._Meridian.outer, model.genus = _real_outer, _real_genus")
check("if the surface were misread 5 mm out and the passages could not be "
      "counted, holes that cut air are still refused by what they removed",
      "removed no material" in why, why)

RIBS = ("ops.radial_ribs(body_name='{body}', count={n}, from_z_mm={lo}, "
        "to_z_mm={hi}, surface_dia_bottom_mm={dlo}, surface_dia_top_mm={dhi}"
        ", thickness_mm={t}, height_bottom_mm={hlo}, height_top_mm={hhi}"
        "{more})")


def ribs(body="Boss", n=6, lo=10, hi=40, dlo=40, dhi=40, t=3, hlo=5, hhi=0,
         more=""):
    return RIBS.format(body=body, n=n, lo=lo, hi=hi, dlo=dlo, dhi=dhi, t=t,
                       hlo=hlo, hhi=hhi, more=more)


fresh()
ok("add_body('Boss', Part.makeCylinder(20, 50))")
reply = ok(ribs())
grew = body(reply["state"], "Boss")["volume_cm3"] * 1000 - 62831.853
check("six ribs fading to nothing: each a 5 x 30 triangle, 3 thick",
      6 * 225 < grew < 6 * 228, grew)
check("...standing 5 mm out at the bottom and fused into one piece",
      body(reply["state"], "Boss")["bounding_box_mm"]["max"][0] == 25.0
      and body(reply["state"], "Boss")["disjoint_lumps"] == 1,
      body(reply["state"], "Boss"))
before = body(reply["state"], "Boss")["volume_cm3"]
reply = ok(ribs(n=8, lo=42, hi=48, t=2, hlo=1.5, hhi=1.5,
                more=", operation='cut'"))
check("cut, they are grooves: material comes off and no passage opens",
      body(reply["state"], "Boss")["volume_cm3"] < before
      and body(reply["state"], "Boss")["through_holes"] == 0)
check("no height at either end is no rib",
      "there is no rib" in refused(ribs(hlo=0, hhi=0)))
check("a negative height is refused",
      "neither can be negative" in refused(ribs(hlo=-2, hhi=3)))
check("ribs thicker than the gap between them are refused",
      "run into each other" in refused(ribs(n=60, hlo=2, hhi=2)))
fresh()
ok("add_body('Boss', Part.makeCylinder(20, 50))")
reply = ok(ribs(dlo=20, dhi=20, hlo=3, hhi=3))
grew = body(reply["state"], "Boss")["volume_cm3"] * 1000 - 62831.853
check("ribs stated on a Ø20 the body does not have stand on its Ø40: 6 x "
      "3 x 3 x 30",
      abs(grew - 6 * 3 * 3 * 30) < 0.01 * 6 * 3 * 3 * 30, grew)

# A straight cone: a rib is the parallelogram it always was.
fresh()
state = ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [25, 0], [35, 100], [0, 100]])")["state"]
before = body(state, "Tum")["volume_cm3"] * 1000
slant = math.hypot(30, 3)
reply = ok(ribs(body="Tum", dlo=70, dhi=70, hlo=3, hhi=3,
                more=", operation='cut'"))
check(f"grooves stated outside a straight taper are cut into it: 6 x 3 x 3 "
      f"x the {slant:.2f} mm slant",
      abs(before - volume(reply, "Tum") - 6 * 3 * 3 * slant) < 0.01 * 162 * slant,
      (before - volume(reply, "Tum"), 6 * 3 * 3 * slant))
before = volume(reply, "Tum")
reply = ok(ribs(body="Tum", lo=50, hi=80, dlo=70, dhi=70, hlo=3, hhi=3))
check("ribs stated off its widest diameter stand on it: the same 6 x 3 x 3 "
      "x slant, in one piece",
      body(reply["state"], "Tum")["disjoint_lumps"] == 1
      and abs(volume(reply, "Tum") - before - 6 * 3 * 3 * slant)
      < 0.01 * 162 * slant,
      (volume(reply, "Tum") - before, 6 * 3 * 3 * slant))
fresh()
ok("ops.revolve_outline(body_name='Tum', stations_mm="
   "[[0, 0], [25, 0], [35, 100], [0, 100]])")
ok("ops.shell_body(body_name='Tum', wall_mm=2, open_face='top')")
why = refused(ribs(body="Tum", dlo=52, dhi=58, hlo=3, hhi=3,
                   more=", operation='cut'"))
check("grooves deeper than the wall are refused before they open the "
      "cavity, with the wall and the excess",
      "the wall is 2.0 mm thick" in why and "1.0 mm too deep" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("On the surface the body has, not a cone through two diameters")

# MAX-47, run 20261012_204700: "a curved vase with vertical ribs". The vase
# bulges, and the ribs were drawn up a straight cone through the Ø46 and Ø38
# the plan stated, so they ran up through the cavity and were refused eight
# times. Every body here is a `revolve_outline` turned and then shelled, so
# nothing depends on which action made the surface: the bulge is the same arc
# the run's `revolve_curved_profile` made, through (23, 0), (39, 100) and
# (19, 200), and a `revolve_outline` bulge is the sagitta at the chord's
# midpoint. Each body's radius at any height is known here by arithmetic,
# without asking the kernel anything.


def _circle(p0, p1, p2):
    (x1, y1), (x2, y2), (x3, y3) = p0, p1, p2
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1)
          + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3)
          + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    return ux, uy, math.hypot(x1 - ux, y1 - uy)


VASE_CX, VASE_CZ, VASE_R = _circle((23, 0), (39, 100), (19, 200))
WAIST_CX, WAIST_CZ, WAIST_R = _circle((30, 0), (20, 50), (30, 100))


def vase_r(z):
    """Ø46 at the foot, Ø78 at the belly, Ø38 at the rim."""
    return VASE_CX + math.sqrt(VASE_R ** 2 - (z - VASE_CZ) ** 2)


def waist_r(z):
    """Ø60 at both ends, waisted to Ø40 at z=50: the surface bows in."""
    return WAIST_CX - math.sqrt(WAIST_R ** 2 - (z - WAIST_CZ) ** 2)


def vase():
    fresh()
    ok("ops.revolve_outline(body_name='Vase', stations_mm="
       "[[0, 0], [23, 0, 18], [19, 200], [0, 200]])")
    state = ok("ops.shell_body(body_name='Vase', wall_mm=4, "
               "open_face='top')")["state"]
    return body(state, "Vase")["volume_cm3"] * 1000


def waist():
    fresh()
    ok("ops.revolve_outline(body_name='Waist', stations_mm="
       "[[0, 0], [30, 0, -10], [30, 100], [0, 100]])")
    state = ok("ops.shell_body(body_name='Waist', wall_mm=2, "
               "open_face='top')")["state"]
    return body(state, "Waist")["volume_cm3"] * 1000


def inside(name, points):
    """Whether each (r, deg, z) is inside *name*, by the kernel's own point
    test. Nothing here reads the surface the operations read."""
    script = f"s = body({name!r})\n" + "\n".join(
        f"a = math.radians({deg})\n"
        f"print(s.isInside(V({r} * math.cos(a), {r} * math.sin(a), {z}), "
        f"1e-6, True))" for r, deg, z in points)
    return K.request("execute_script", script=script)["stdout"].split()


def grown(reply, name, before):
    return body(reply["state"], name)["volume_cm3"] * 1000 - before


# ── the run itself ──
# This one case builds the vase with `revolve_curved_profile`, as run
# 20261012_204700 did, and sends the builder's own call. It goes with that
# action: when the action is removed, delete this case; the ones below build
# the same arc with `revolve_outline`.
fresh()
ok("ops.revolve_curved_profile(body_name='VaseShellOuter', rim_dia_mm=38, "
   "foot_dia_mm=46, height_mm=200, bulge_mm=18, profile_kind='arc')")
ok("ops.shell_body(body_name='VaseShellOuter', wall_mm=4, open_face='top')")
reply = ok("ops.radial_ribs(body_name='VaseShellOuter', count=8.0, "
           "from_z_mm=4.0, to_z_mm=196.0, surface_dia_bottom_mm=46.0, "
           "surface_dia_top_mm=38.0, thickness_mm=1.0, height_bottom_mm=1.0, "
           "height_top_mm=1.0, operation='raise')")
check("the run's own call, refused there because the ribs went 0 -> 8 "
      "holes, builds and opens none",
      reply["status"] == "success"
      and body(reply["state"], "VaseShellOuter")["through_holes"] == 0,
      reply.get("error") or reply["stdout"])

# ── the vase: ribs ──
before = vase()
reply = ok(ribs(body="Vase", n=8, lo=4, hi=196, dlo=46, dhi=38, t=1, hlo=1,
                hhi=1))
v = body(reply["state"], "Vase") if reply["status"] == "success" else {}
check("the same ribs on the same arc turned by revolve_outline: eight "
      "ribs and no passage opened into the cavity",
      v.get("through_holes") == 0 and v.get("disjoint_lumps") == 1,
      reply.get("error") or v)
arc = VASE_R * (math.asin((196 - VASE_CZ) / VASE_R)
                - math.asin((4 - VASE_CZ) / VASE_R))
grew = grown(reply, "Vase", before) if v else 0
check(f"each stands 1 mm proud all the way up the bulge: 8 x 1 x 1 x the "
      f"{arc:.1f} mm of arc it runs along",
      abs(grew - 8 * arc) < 0.01 * 8 * arc, (grew, 8 * arc))
check(f"...so at the widest, r {VASE_CX + VASE_R:.2f}, the part reaches "
      f"1 mm further",
      v and abs(v["bounding_box_mm"]["max"][0] - (VASE_CX + VASE_R + 1))
      < 0.01,
      v and v["bounding_box_mm"])
probe = [(39.5, 0, 100), (39.5, 22.5, 100),
         (vase_r(20) + 0.5, 45, 20), (vase_r(20) + 0.5, 67.5, 20),
         (vase_r(190) + 0.5, 90, 190), (vase_r(190) + 0.5, 112.5, 190)]
check("on the surface at the foot, the belly and the neck, and bare between "
      "them",
      inside("Vase", probe) == ["True", "False"] * 3, inside("Vase", probe))
check("the stated Ø46/Ø38 are printed against what the body measures, and "
      "not used",
      "(not used)" in reply["stdout"]
      and f"Ø{2 * vase_r(4):.1f} at z=4.0" in reply["stdout"],
      reply["stdout"])
why = refused(ribs(body="Vase", n=8, lo=150, hi=210, dlo=40, dhi=40, t=1,
                   hlo=1, hhi=1))
check("ribs run past the rim are refused, saying by how much",
      "overruns its top by 10.0 mm" in why
      and "to_z_mm down to 200.0" in why, why)
why = refused(ribs(body="Vase", n=8, lo=-10, hi=50, dlo=40, dhi=40, t=1,
                   hlo=1, hhi=1))
check("ribs started below the foot are refused, saying by how much",
      "10.0 mm below it" in why and "from_z_mm up to 0.0" in why, why)
vase()
why = refused(ribs(body="Vase", n=8, lo=40, hi=160, dlo=40, dhi=40, t=1,
                   hlo=5, hhi=5, more=", operation='cut'"))
check("grooves deeper than the wall are refused before anything is cut, "
      "with the wall and the excess",
      "the wall is 4.0 mm thick" in why and "1.0 mm too deep" in why, why)
reply = ok(ribs(body="Vase", n=8, lo=40, hi=160, dlo=40, dhi=40, t=1,
                hlo=2, hhi=2, more=", operation='cut'"))
check("grooves sunk 2 mm stay in the 4 mm wall and open nothing",
      reply["status"] == "success"
      and body(reply["state"], "Vase")["through_holes"] == 0,
      reply.get("error") or reply["stdout"])

vase()
reply = ok(ribs(body="Vase", n=8, lo=0, hi=200, dlo=46, dhi=38, t=1, hlo=2,
                hhi=2))
v = body(reply["state"], "Vase") if reply["status"] == "success" else {}
check("ribs run from the very foot to the rim stay inside the band: they "
      "stand on the surface's normal, which is tilted at the steep foot, "
      "and are cut square at z=0 and z=200 so the part is no taller or "
      "lower than it was",
      v and abs(v["bounding_box_mm"]["min"][2]) < 0.001
      and abs(v["bounding_box_mm"]["max"][2] - 200) < 0.001,
      reply.get("error") or v)
check("...and still stands on a flat foot: the base is the Ø46 disc plus "
      "the ribs' own feet (it read 0 mm2 when the ribs dipped under it)",
      v and v["base_footprint_mm2"] >= math.pi * 23 ** 2 - 1,
      v and v["base_footprint_mm2"])

# ── the vase: flutes ──
before = vase()
reply = ok(flute(body="Vase", n=8, d=4, depth=1, lo=20, hi=180,
                 more=", surface_dia_bottom_mm=46, surface_dia_top_mm=38"))
took = -grown(reply, "Vase", before)
want = 8 * integral(lambda z: lens(vase_r(z), 2, vase_r(z) + 1), 20, 180)
check("eight flutes follow the bulge: each takes, at every height, the lens "
      "a Ø4 cutter 1 mm deep shares with the side THERE",
      abs(took - want) < 0.01 * want, (took, want))
check("...and none reaches the cavity",
      body(reply["state"], "Vase")["through_holes"] == 0)
check("on the run's vase a flute band used to 'succeed' inside the floor "
      "and neck; this one is on the outside, at the belly",
      inside("Vase", [(38.5, 0, 100), (38.5, 22.5, 100)]) == ["False",
                                                              "True"])
vase()
why = refused(flute(body="Vase", n=8, d=8, depth=5, lo=60, hi=140))
check("flutes deeper than the wall are refused before anything is cut, "
      "with the wall and the excess",
      "the wall is 4.0 mm thick" in why and "1.0 mm too deep" in why, why)

# ── the vase: holes ──
vase()
why = refused(pierce(body="Vase", n=8, lo=60, hi=140, dlo=46, dhi=38,
                     depth=3))
check("through holes too short for the wall at the belly are refused, "
      "saying by how much",
      "stops 1.0 mm short" in why and "4.0 mm thick" in why, why)
why = refused(pierce(body="Vase", n=8, lo=60, hi=140, dlo=46, dhi=38,
                     depth=5, more=", through='no'"))
check("blind holes deeper than the wall are refused, saying by how much",
      "goes 1.0 mm past it" in why, why)
reply = ok(pierce(body="Vase", n=8, lo=60, hi=140, dlo=46, dhi=38, depth=6))
check("eight holes through the belly, where the stated Ø46 cone was 16 mm "
      "inside it",
      body(reply["state"], "Vase")["through_holes"] == 8, reply["stdout"])
why = refused(ribs(body="Vase", n=8, lo=60, hi=140, dlo=40, dhi=40, t=1,
                   hlo=1, hhi=1))
check("ribs up the same azimuths would bridge the holes, and are refused "
      "naming the opening",
      "an opening in the side" in why and "read at 0 deg" in why, why)

# ── the vase: a groove ──
before = vase()
reply = ok("ops.groove(body_name='Vase', center_z_mm=100, width_mm=4, "
           "depth_mm=1, surface_dia_mm=46)")
took = -grown(reply, "Vase", before)
want = integral(lambda z: math.pi * (vase_r(z) ** 2 - (vase_r(z) - 1) ** 2),
                98, 102)
check("a groove at the belly, stated at Ø46, is cut 1 mm into the Ø78 that "
      "is there",
      abs(took - want) < 0.005 * want, (took, want))
why = refused("ops.groove(body_name='Vase', center_z_mm=60, width_mm=4, "
              "depth_mm=4.5)")
check("a groove deeper than the wall is refused before it severs the vase",
      "the wall is 4.0 mm thick" in why and "0.5 mm too deep" in why, why)

# ── a waisted profile: the surface bows INWARD ──
before = waist()
reply = ok(ribs(body="Waist", n=6, lo=10, hi=90, dlo=60, dhi=60, t=2, hlo=2,
                hhi=2))
check("ribs follow a waist in: at its narrowest, r 20, they stand to r 22 "
      "and the side between them is bare",
      inside("Waist", [(21, 0, 50), (21, 30, 50), (waist_r(25) + 1, 60, 25),
                       (waist_r(25) + 1, 90, 25)])
      == ["True", "False", "True", "False"],
      reply.get("error") or reply["stdout"])
check("...and open no passage",
      reply["status"] == "success"
      and body(reply["state"], "Waist")["through_holes"] == 0)
before = waist()
reply = ok(flute(body="Waist", n=6, d=4, depth=1, lo=20, hi=80))
took = -grown(reply, "Waist", before)
want = 6 * integral(lambda z: lens(waist_r(z), 2, waist_r(z) + 1), 20, 80)
check("flutes follow it in: the same lens at every height",
      abs(took - want) < 0.02 * want, (took, want))
before = waist()
reply = ok(pierce(body="Waist", n=6, lo=40, hi=60, dlo=60, dhi=60, depth=3))
check("six holes through the waist, where the stated Ø60 is 10 mm off it",
      body(reply["state"], "Waist")["through_holes"] == 6, reply["stdout"])
before = waist()
reply = ok("ops.groove(body_name='Waist', center_z_mm=50, width_mm=4, "
           "depth_mm=1)")
took = -grown(reply, "Waist", before)
want = integral(lambda z: math.pi * (waist_r(z) ** 2 - (waist_r(z) - 1) ** 2),
                48, 52)
check("a groove in the waist is cut 1 mm into the Ø40 there, not the Ø60 "
      "the box says",
      abs(took - want) < 0.01 * want, (took, want))

# ── a profile with corners ──
fresh()
ok("ops.revolve_outline(body_name='Step', stations_mm=[[0, 0], [30, 0], "
   "[30, 40], [20, 50], [20, 100], [0, 100]])")
reply = ok(ribs(body="Step", n=4, lo=10, hi=90, dlo=60, dhi=40, t=2, hlo=2,
                hhi=2))
check("ribs over a chamfer turn its corners rather than curving round "
      "them: nowhere further out than 30 + 2",
      reply["status"] == "success"
      and abs(body(reply["state"], "Step")["bounding_box_mm"]["max"][0]
              - 32.0) < 0.01,
      reply.get("error") or body(reply["state"], "Step"))
check("...and stand their full 2 mm right up to a corner: just under the "
      "chamfer the edge is still at r 32, where a plain bisector would have "
      "pulled it in",
      inside("Step", [(31.97, 0, 40.5), (31.97, 90, 40.5)])
      == ["True", "True"])

# ── a body that is not round: each rib on the side at its own azimuth ──
fresh()
ok("add_body('Post', Part.makeBox(40, 40, 50, V(-20, -20, 0)))")
reply = ok(ribs(body="Post", n=8, lo=10, hi=40, dlo=40, dhi=40, t=1, hlo=2,
                hhi=2))
check("on a square post, ribs at the flats stand 2 mm off r 20 and the ones "
      "at the corners 2 mm off r 28.3",
      inside("Post", [(21.5, 0, 25), (21.5, 90, 25), (29.8, 45, 25),
                      (29.8, 135, 25), (30.5, 45, 25)])
      == ["True", "True", "True", "True", "False"],
      reply.get("error") or reply["stdout"])

# ── a body that is not round: the groove keeps the stated diameter ──
fresh()
ok("add_body('Cyl', Part.makeCylinder(30, 100))")
ok(flute(n=8, lo=10, hi=90))
reply = ok("ops.groove(body_name='Cyl', center_z_mm=50, width_mm=6, "
           "depth_mm=2, surface_dia_mm=60)")
check("across flutes a turned ring has no one surface to follow, so it "
      "says so and uses the stated diameter",
      "not round across the ring" in reply["stdout"]
      and reply["status"] == "success", reply["stdout"])
check("...and there the stated pair is still held to its own rules",
      "only mean anything together" in refused(
          "ops.groove(body_name='Cyl', center_z_mm=30, width_mm=6, "
          "depth_mm=2, surface_dia_bottom_mm=60)"))
check("...and a ring cut deeper than the stated radius is refused before "
      "it crosses the axis",
      "would cross the axis" in refused(
          "ops.groove(body_name='Cyl', center_z_mm=30, width_mm=6, "
          "depth_mm=31, surface_dia_mm=60)"))

# ── a ring hanging off a rim ──
fresh()
state = ok("add_body('Cyl', Part.makeCylinder(30, 100))")["state"]
reply = ok("ops.groove(body_name='Cyl', center_z_mm=100, width_mm=6, "
           "depth_mm=2)")
check("a ring centred on the rim cuts the half that is on the body: "
      "pi (30^2 - 28^2) 3",
      reply["status"] == "success"
      and abs(282743.3388 - volume(reply, "Cyl") - math.pi * 116 * 3) < 0.5,
      reply.get("error") or volume(reply, "Cyl"))

# ── the run's own vase: a shell whose inner wall has a sliver at the belly ──
# Run 20261023_200458 built this body with revolve_outline and shell_body,
# and flute_band refused it three times: the shelled solid's inner wall has
# a 0.14 mm stretch around z=100 that a section cannot trace, so one crossing
# is missing there. The reader bridges it from the heights either side.
fresh()
ok("ops.revolve_outline(body_name='Run', stations_mm="
   "'20,0,2;27,20,4;40,100,4;27,180,2;20,200')")
ok("ops.shell_body(body_name='Run', wall_mm=2, open_face='top')")
why = refused(flute(body="Run", n=8, d=4, depth=2, lo=20, hi=180,
                    more=", operation='raise'"))
check("a raised Ø4 flute standing 2 mm proud sinks 2 mm into a 2 mm wall, "
      "right up to the cavity: refused, saying so, not left to make an "
      "invalid solid",
      "flutes' feet" in why and "the wall is 2.0 mm thick" in why
      and "right up to the far side" in why and "closer to depth_mm" in why,
      why)
reply = ok(flute(body="Run", n=8, d=4, depth=3, lo=20, hi=180,
                 more=", operation='raise'"))
r = body(reply["state"], "Run") if reply["status"] == "success" else {}
check("raised 3 mm proud (1 mm of foot) across the belly of the run's "
      "shelled vase it builds, bridging the sliver in its inner wall",
      r and r["disjoint_lumps"] == 1 and r["through_holes"] == 0
      and 42.99 < r["bounding_box_mm"]["max"][0] < 43.2,
      reply.get("error") or r)
fresh()
ok("ops.revolve_outline(body_name='Run', stations_mm="
   "'20,0,2;27,20,4;40,100,4;27,180,2;20,200')")
ok("ops.shell_body(body_name='Run', wall_mm=2, open_face='top')")
why = refused(ribs(body="Run", n=8, lo=20, hi=180, dlo=54, dhi=54, t=3,
                   hlo=3, hhi=3, more=", operation='cut'"))
check("grooves 3 mm deep down the same belly are refused against its 2 mm "
      "wall at the readings either side of the sliver",
      "the wall is 2.0 mm thick" in why and "1.0 mm too deep" in why, why)
fresh()
ok("add_body('Thin', Part.makeCylinder(30, 60).cut(Part.makeCylinder(29.5, "
   "60, V(0, 0, 2))))")
why = refused(ribs(body="Thin", n=6, lo=10, hi=40, dlo=60, dhi=60, t=2,
                   hlo=3, hhi=3))
check("a rib whose 1 mm foot would go through a 0.5 mm wall is refused",
      "ribs' feet" in why and "the wall is 0.5 mm thick" in why, why)

# ── a foot exactly as deep as the wall ──
fresh()
ok("add_body('Pipe', Part.makeCylinder(30, 60).cut(Part.makeCylinder(28, 60, "
   "V(0, 0, 2))))")
why = refused(flute(body="Pipe", n=8, d=4, depth=2, lo=10, hi=50,
                    more=", operation='raise'"))
check("a raised flute whose foot goes exactly as deep as a 2.0 mm wall is "
      "refused, not only one that goes deeper",
      "right up to the far side" in why and "the wall is 2.0 mm thick" in why,
      why)

# ── a bridge only across a gap, never across a change in the outline ──
fresh()
ok("add_body('Cyl', Part.makeCylinder(30, 100))")
why = refused("from athena_kernel import surface as _s\n"
              "_real = _s._Meridian._crossings\n"
              "def _fake(self, at):\n"
              "    if abs(at - 50.0) < 1e-3:\n"
              "        return [10.0, 20.0, 30.0]\n"
              "    return [10.0, 20.0] if at < 50.0 else [10.0, 20.0, 30.0, 40.0]\n"
              "_s._Meridian._crossings = _fake\n"
              "try:\n"
              "    _s._Meridian(body('Cyl'), 0.0).spans(50.0)\n"
              "finally:\n"
              "    _s._Meridian._crossings = _real")
check("a gap is not bridged when the heights either side disagree about how "
      "many stretches of material there are",
      "could not be read" in why, why)

# ── a section the reader cannot pair ──
fresh()
ok("add_body('Cyl', Part.makeCylinder(30, 100))")
why = refused("from athena_kernel import surface as _s\n"
              "_init = _s._Meridian.__init__\n"
              "def _no_axis(self, shape, deg):\n"
              "    _init(self, shape, deg)\n"
              "    self.segs = [g for g in self.segs\n"
              "                 if abs(g[0][0]) > 1e-9 or abs(g[1][0]) > 1e-9]\n"
              "_s._Meridian.__init__ = _no_axis\n"
              "try:\n    " + flute() + "\n"
              "finally:\n    _s._Meridian.__init__ = _init")
check("a section whose crossings cannot be paired into material and air is "
      "refused, not guessed at",
      "could not be read" in why and "odd number of times" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("A face on a slant")

fresh()
ok("ops.extrude_rectangle(body_name='Blk', length_mm=40, width_mm=40, "
   "height_mm=40)")
reply = ok("ops.angled_cut(body_name='Blk', center_z_mm=30, angle_deg=20)")
blk = body(reply["state"], "Blk")
check("a 20 degree face through z=30 leaves exactly the 30 mm average",
      blk["volume_cm3"] == 48.0, blk["volume_cm3"])
check("it rises toward +x: the high edge is at 30 + 20 tan 20",
      blk["bounding_box_mm"]["max"][2] == round(30 + 20 * math.tan(
          math.radians(20)), 3), blk["bounding_box_mm"])
check("the face it made is ON the plane asked for",
      "0.00 deg off" in reply["stdout"] and "0.000 mm off" in reply["stdout"],
      reply["stdout"])
reply = ok("ops.angled_cut(body_name='Blk', center_z_mm=5, angle_deg=-10, "
           "tilt_about='x', keep='above')")
blk = body(reply["state"], "Blk")
check("tilted about x and keeping what is ABOVE: a wedged foot, 8 cm3 gone",
      blk["volume_cm3"] == 40.0 and blk["bounding_box_mm"]["min"][2]
      == round(5 - 20 * math.tan(math.radians(10)), 3), blk)
# The cut is built from the plane's own points, so its face is on the plane
# by construction. Each half of the check is driven with the measurement it
# relies on made wrong for one call.
SLANT = ("_real = {target}\n"
         "{target} = {fake}\n"
         "try:\n"
         "    ops.angled_cut(body_name='Blk', center_z_mm=20, angle_deg=15)\n"
         "finally:\n"
         "    {target} = _real")
why = refused(SLANT.format(target="model.outward",
                           fake="lambda face: (0.0, 0.0, 1.0)"))
check("a cut whose face does not point the way the plane does is refused",
      "not along the plane" in why and "15.00 deg" in why, why)
why = refused(SLANT.format(
    target="helpers.one_solid",
    fake="lambda shape: _real(shape).translated(V(0, 0, 1))"))
check("a face at the right angle that is NOT on the plane is refused",
      "not along the plane" in why and "0.00 deg and 0.97 mm" in why, why)
check("and neither changed the block",
      body(K.request("get_state")["state"], "Blk")["volume_cm3"] == 40.0)
check("a flat trim is refused: its face could not be told from the old one",
      "flat trim" in refused(
          "ops.angled_cut(body_name='Blk', center_z_mm=30, angle_deg=0.2)"))
check("a nearly vertical cut is refused",
      "nearly vertical" in refused(
          "ops.angled_cut(body_name='Blk', center_z_mm=30, angle_deg=85)"))
check("a plane that misses the part is refused",
      "misses the part" in refused(
          "ops.angled_cut(body_name='Blk', center_z_mm=90, angle_deg=20)"))

fresh()
ok("ops.extrude_rectangle(body_name='Far', length_mm=40, width_mm=40, "
   "height_mm=40, center_x_mm=100)")
check("a cut that removes nothing is refused",
      "removed nothing" in refused(
          "ops.angled_cut(body_name='Far', center_z_mm=5, angle_deg=45)"))
check("a cut that removes everything is refused",
      "entirely" in refused(
          "ops.angled_cut(body_name='Far', center_z_mm=5, angle_deg=45, "
          "keep='above')"))
check("...and the body is untouched by either",
      body(K.request("get_state")["state"], "Far")["volume_cm3"] == 64.0)

fresh()
ok("ops.extrude_rectangle(body_name='U', length_mm=60, width_mm=20, "
   "height_mm=40)")
ok("ops.cut_pocket(body_name='U', center_x_mm=0, center_y_mm=0, "
   "length_mm=30, width_mm=20, depth_mm=30)")
why = refused("ops.angled_cut(body_name='U', center_z_mm=20, angle_deg=1, "
              "keep='above')")
check("a plane that leaves two loose prongs is refused",
      "2 separate pieces" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("A label")

TEXT = ("ops.emboss_text(body_name='Plate', text={text!r}, center_x_mm={x}, "
        "center_y_mm={y}, base_z_mm={z}, cap_height_mm={cap}, "
        "depth_mm={depth}{more})")


def label(text, x=0, y=9, z=5, cap=4, depth=1, more=""):
    return TEXT.format(text=text, x=x, y=y, z=z, cap=cap, depth=depth,
                       more=more)


fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=80, width_mm=30, "
   "height_mm=5)")
reply = ok(label("ATHENA", y=0, cap=8))
plate = body(reply["state"], "Plate")
moved = re.search(r"\(([\d.]+) of the ([\d.]+) mm3", reply["stdout"])
check("an engraved label removes its letters' own area times the depth",
      moved is not None and moved.group(1) == moved.group(2)
      and abs((12.0 - plate["volume_cm3"]) * 1000 - float(moved.group(2)))
      < 0.06 and float(moved.group(2)) > 80, reply["stdout"])
check("...without cutting through, and the plate is still 5 thick",
      plate["through_holes"] == 0
      and plate["bounding_box_mm"]["max"][2] == 5.0, plate)
width = float(re.search(r"([\d.]+) mm wide", reply["stdout"]).group(1))
picture = K.request("execute_script", script=(
    "s = body('Plate')\n"
    "floor = [f for f in s.Faces if abs(bbox(f).ZMin - 4.0) < 1e-6 "
    "and abs(bbox(f).ZMax - 4.0) < 1e-6]\n"
    "box = bbox(Part.makeCompound(floor))\n"
    "print(len(floor), round(box.XMin + box.XMax, 3), "
    "round(box.YMax - box.YMin, 3), round(box.XLength, 1))"))
found = picture["stdout"].split()
check("six letters, centred on x=0, capitals exactly 8 mm tall",
      found[0] == "6" and abs(float(found[1])) < 0.01
      and abs(float(found[2]) - 8.0) < 0.2 and float(found[3]) == width,
      picture["stdout"])
before = plate["volume_cm3"]
reply = ok(label("it's 350 ml", y=-10, depth=0.6, more=", mode='raise'"))
plate = body(reply["state"], "Plate")
check("a raised label, apostrophe and all, stands 0.6 proud in one piece",
      plate["bounding_box_mm"]["max"][2] == 5.6
      and plate["disjoint_lumps"] == 1 and plate["volume_cm3"] > before,
      plate)
why = refused(label("LOW", z=3))
check("engraving from below the surface takes what is above it: refused",
      "is not the flat surface" in why, why)
check("engraving above the surface cuts air: refused",
      "moved 0.0 mm3" in refused(label("HIGH", z=8)))
why = refused(label("HIGH", z=8, more=", mode='raise'"))
check("raising above the surface leaves loose letters: refused",
      "pieces" in why and "stand clear" in why, why)
why = refused(label("EDGE", x=38))
check("letters that land off the edge are refused",
      "land off the edge" in why, why)
check("an O as deep as the plate drops its middle out: refused",
      "2 pieces" in refused(label("O", x=30, depth=5)))
why = refused(label("H", x=30, depth=5))
check("an H as deep as the plate cuts through: refused",
      "cut through" in why, why)
check("an empty label is refused",
      "empty" in refused(label("   ")))
check("a label too long to cut is refused",
      "at most 48" in refused(label("A" * 60)))
check("nothing above changed the plate after the two labels that built",
      body(K.request("get_state")["state"], "Plate")["volume_cm3"]
      == plate["volume_cm3"])

# ═════════════════════════════════════════════════════════════════════════════
section("Patterns make exactly the number asked for")

fresh()
ok("add_body('Peg', Part.makeCylinder(3, 10, V(20, 0, 0)))")
reply = ok("ops.pattern_circular(body_name='Peg', count=4)")
check("four about Z is the original and three named copies",
      names(reply["state"]) == ["Peg", "Peg_2", "Peg_3", "Peg_4"],
      names(reply["state"]))
check("each a quarter turn on: the second sits on +Y",
      body(reply["state"], "Peg_2")["bounding_box_mm"]["min"][:2] == [-3.0, 17.0])
check("naming the copies again is refused rather than doubled up",
      "'Peg_2' already exists" in refused(
          "ops.pattern_circular(body_name='Peg', count=3)")
      and names(K.request("get_state")["state"]) == ["Peg", "Peg_2", "Peg_3",
                                                     "Peg_4"])
check("a pattern of one is refused",
      "makes no copies" in refused(
          "ops.pattern_circular(body_name='Peg_4', count=1)"))
ok("add_body('Arm', Part.makeBox(10, 2, 2, V(40, -1, 0)))")
reply = ok("ops.pattern_circular(body_name='Arm', count=3, angle_deg=90)")
check("three over 90 degrees are 45 apart: the last points along +Y",
      "45.00 deg apart" in reply["stdout"]
      and body(reply["state"], "Arm_3")["bounding_box_mm"]["min"][1] == 40.0,
      reply["stdout"])
ok("add_body('Foot', Part.makeBox(4, 4, 2, V(100, 0, 0)))")
reply = ok("ops.pattern_rectangular(body_name='Foot', count_x=3, "
           "spacing_x_mm=10, count_y=2, spacing_y_mm=20)")
feet = [b for b in reply["state"]["bodies"] if b["name"].startswith("Foot")]
check("3 x 2 is SIX: the original and exactly five copies",
      len(feet) == 6, [b["name"] for b in feet])
check("the last copy is two columns and one row on",
      body(reply["state"], "Foot_6")["bounding_box_mm"]["min"][:2] == [120.0, 20.0])
check("a 1 x 1 pattern is refused",
      "would build nothing" in refused(
          "ops.pattern_rectangular(body_name='Foot_6', count_x=1, "
          "spacing_x_mm=10)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Parts: filing, and a filed body is still reachable")

BOX = ("ops.extrude_rectangle(body_name='Box', length_mm=80, width_mm=60, "
       "height_mm=43)\n"
       "ops.shell_body(body_name='Box', wall_mm=2.0, open_face='top')\n"
       "ops.extrude_rectangle(body_name='Lid', length_mm=80, width_mm=60, "
       "height_mm=2, base_z_mm=43)")
fresh()
ok(BOX)
reply = ok("ops.make_component(component_name='BasePart', body_names='Box', "
           "grounded='yes')")
check("filing a body makes a part that holds it",
      reply["state"]["components"] == [{
          "name": "BasePart", "component_name": "BasePart", "body_count": 1,
          "origin_mm": [0.0, 0.0, 0.0], "is_grounded": True}],
      reply["state"]["components"])
check("the body says which part it is in, and the other is still loose",
      body(reply["state"], "Box")["component"] == "BasePart"
      and body(reply["state"], "Lid")["component"] is None)
check("loose bodies are listed first, as the Fusion export listed them",
      names(reply["state"]) == ["Lid", "Box"], names(reply["state"]))
check("filing is on the log", reply["state"]["timeline"][-1]["entity_type"]
      == "ComponentFeature")
reply = ok("ops.fillet_edges(body_name='Box', radius_mm=1.0, "
           "where='outer_vertical')")
check("A FILED BODY CAN STILL BE FILLETED: filing is not a one-way door",
      "filleted 4 edges" in reply["stdout"]
      and body(reply["state"], "Box")["component"] == "BasePart",
      reply["stdout"])
check("a body cannot be filed twice",
      "already belong to" in refused(
          "ops.make_component(component_name='Again', body_names='Box')"))
check("a part name cannot be reused",
      "already exists" in refused(
          "ops.make_component(component_name='BasePart', body_names='Lid')"))
check("a body that does not exist cannot be filed",
      "no body named ['Ghost']" in refused(
          "ops.make_component(component_name='P', body_names='Lid,Ghost')"))
reply = ok("ops.make_component(component_name='LidPart', body_names='Lid', "
           "offset_z_mm=10)")
check("an offset moves the part's bodies by exactly that much",
      body(reply["state"], "Lid")["bounding_box_mm"]["min"][2] == 53.0
      and reply["state"]["components"][1]["origin_mm"] == [0.0, 0.0, 10.0],
      body(reply["state"], "Lid")["bounding_box_mm"])
reply = ok("ops.unfile_component(component_name='LidPart')")
check("unfiling leaves the body loose and exactly where it was",
      body(reply["state"], "Lid")["component"] is None
      and body(reply["state"], "Lid")["bounding_box_mm"]["min"][2] == 53.0
      and len(reply["state"]["components"]) == 1, reply["state"]["components"])
check("a part that does not exist cannot be unfiled",
      "no part named 'Nope'" in refused(
          "ops.unfile_component(component_name='Nope')"))

# ═════════════════════════════════════════════════════════════════════════════
section("An enclosure: base, lid on its rim, and how they are held")

import fusion_actions  # noqa: E402

_ENC = dict(length_mm=93.5, width_mm=65, height_mm=30, corner_r_mm=5)


def _refuse_enclosure():
    try:
        enclosed("screws", length_mm=16, width_mm=16, height_mm=20,
                 corner_r_mm=0, screw="M4")
    except fusion_actions.ActionError as exc:
        return str(exc)
    return ""


def enclosed(closure, **more):
    """`[enclosure]` as the kernel runs it: the catalog's own expansion,
    rendered on the kernel backend, one call per piece."""
    saved = os.environ.get("AI_CAD_BACKEND")
    os.environ["AI_CAD_BACKEND"] = "kernel"
    try:
        script = fusion_actions.render(fusion_actions.get("enclosure"),
                                       {**_ENC, "closure": closure, **more})
    finally:
        if saved is None:
            os.environ.pop("AI_CAD_BACKEND")
        else:
            os.environ["AI_CAD_BACKEND"] = saved
    fresh()
    return ok(script)


PROBE = ("b, l = body('Base'), body('Lid')\n"
         "print('overlap', round(b.common(l).Volume, 4))\n")
for closure in ("plain", "lip", "screws"):
    reply = enclosed(closure)
    state = reply["state"]
    base, lid = body(state, "Base"), body(state, "Lid")
    check(f"{closure}: it builds, as exactly a base and a lid",
          reply["status"] == "success" and names(state) == ["Base", "Lid"],
          names(state))
    check(f"{closure}: the base is 93.5 x 65 x 28, hollow and open at the top",
          base["bounding_box_mm"] == {"min": [-46.75, -32.5, 0.0],
                                      "max": [46.75, 32.5, 28.0]}
          and base["top_opening_mm2"] > 5000, base)
    check(f"{closure}: the lid's top is the closed box's 30",
          lid["bounding_box_mm"]["max"][2] == 30.0, lid["bounding_box_mm"])
    check(f"{closure}: the lid and base share no volume",
          "overlap 0.0" in run(PROBE)["stdout"])
state = enclosed("plain")["state"]
check("plain: the lid's underside is the base's rim",
      body(state, "Lid")["bounding_box_mm"]["min"][2] == 28.0)

state = enclosed("lip")["state"]
check("lip: the lid reaches 1.5 below the rim, into the box",
      body(state, "Lid")["bounding_box_mm"]["min"][2] == 26.5,
      body(state, "Lid")["bounding_box_mm"])
gap = run("lip = body('Lid').common(Part.makeBox(200, 200, 28, "
          "V(-100, -100, 0)))\n"
          "print('gap', round(lip.distToShape(body('Base'))[0], 3))")
check("lip: the lip clears the wall by the 0.2 clearance",
      "gap 0.2" in gap["stdout"], gap["stdout"])

reply = enclosed("screws")
state = reply["state"]
check("screws: the lid has four holes through it and the base none",
      body(state, "Lid")["through_holes"] == 4
      and body(state, "Base")["through_holes"] == 0, state["bodies"])
_k = fusion_actions.enclosure_layout(
    {**{sl.name: sl.default for sl in fusion_actions.get("enclosure").slots},
     **_ENC, "closure": "screws"})
probe = PROBE
for x, y in _k["bosses"]:
    probe += (
        f"core = Part.makeCylinder(0.5, 1, V({x}, {y}, 27))\n"
        f"ring = Part.makeCylinder({_k['boss_dia'] / 2 - 0.3}, 1, "
        f"V({x}, {y}, 25)).cut(Part.makeCylinder({_k['pilot'] / 2 + 0.3}, 1, "
        f"V({x}, {y}, 25)))\n"
        f"over = Part.makeCylinder(0.5, 1, V({x}, {y}, 28.5))\n"
        f"print('pilot', round(b.common(core).Volume, 4), "
        f"'boss', round(b.common(ring).Volume / ring.Volume, 3), "
        f"'lid', round(l.common(over).Volume, 4))\n")
said = run(probe)["stdout"]
check("screws: each pilot is open, ringed by solid boss, under a lid hole",
      said.count("pilot 0.0 boss 1.0 lid 0.0") == 4, said)

reply = enclosed("screws", screw_head="counterbore", lid_mm=4)
state = reply["state"]
check("screws, heads sunk: it builds, and the lid still has four holes",
      reply["status"] == "success"
      and body(state, "Lid")["through_holes"] == 4, reply.get("error") or state)
_k4 = fusion_actions.enclosure_layout(
    {**{sl.name: sl.default for sl in fusion_actions.get("enclosure").slots},
     **_ENC, "closure": "screws", "lid_mm": 4})
probe = ""
for x, y in _k4["bosses"]:
    probe += (
        f"recess = Part.makeCylinder(0.4, 0.5, V({x} + 2.3, {y}, 29))\n"
        f"under = Part.makeCylinder(0.4, 0.5, V({x} + 2.3, {y}, 26.3))\n"
        f"print('recess', round(body('Lid').common(recess).Volume, 4), "
        f"'under', round(body('Lid').common(under).Volume / under.Volume, 3))\n")
said = run(probe)["stdout"]
check("screws, heads sunk: each hole has an open Ø6 recess at the top and "
      "solid lid under it",
      said.count("recess 0.0 under 1.0") == 4, said)

reply = enclosed("plain")
hinged_box = ok("ops.hinge(base_body='Base', lid_body='Lid', edge='max_y', "
                "pin_dia_mm=4)")
check("a plain enclosure takes a [hinge] as it stands",
      hinged_box["status"] == "success"
      and "HingePin" in names(hinged_box["state"]), names(hinged_box["state"]))
check("an enclosure too small for its bosses is refused before it is sent",
      "do not fit" in _refuse_enclosure(), _refuse_enclosure())

section("A hinge: knuckles, one bore, a free pin")


def hinged(edge="max_y"):
    fresh()
    ok(BOX)
    return ok(f"ops.hinge(base_body='Box', lid_body='Lid', edge='{edge}', "
              f"pin_dia_mm=4)")


reply = hinged()
check("it adds exactly one body: the pin",
      names(reply["state"]) == ["Box", "Lid", "HingePin"], names(reply["state"]))
check("3 bored knuckles on the base, 2 on the lid: one hole through each",
      body(reply["state"], "Box")["through_holes"] == 3
      and body(reply["state"], "Lid")["through_holes"] == 2
      and body(reply["state"], "HingePin")["through_holes"] == 0,
      [(b["name"], b["through_holes"]) for b in reply["state"]["bodies"]])
check("a knuckle is a boss at twice its bore, round a pin plus 0.35 a side",
      "OD 9.40 round a Ø4.70 bore" in reply["stdout"], reply["stdout"])
check("the pin runs the hinge's length: Ø4 x 64",
      "pin HingePin Ø4 x 64.00 mm" in reply["stdout"]
      and body(reply["state"], "HingePin")["volume_cm3"] == 0.8042,
      body(reply["state"], "HingePin"))
reply2 = ok("for part in ('Box', 'Lid'):\n"
            "    print(round(body(part).distToShape(body('HingePin'))[0], 3))")
check("the pin runs free: 0.35 mm from each part all round, by measurement",
      reply2["stdout"].split() == ["0.35", "0.35"], reply2["stdout"])
reply2 = ok("print(round(body('Box').common(body('Lid')).Volume, 4), "
            "round(body('Box').distToShape(body('Lid'))[0], 3))")
check("the two parts share nothing: a lid resting on its box, knuckles clear",
      reply2["stdout"].split() == ["0.0", "0.0"], reply2["stdout"])
check("the axis stands OUTSIDE the back face by a radius and the gap",
      "HINGE AXIS along x through (0.00, 35.10, 43.00)" in reply["stdout"],
      reply["stdout"])
check("on max_y the lid opens at NEGATIVE angles",
      "THE LID OPENS at NEGATIVE angles" in reply["stdout"]
      and "-110 to 0" in reply["stdout"], reply["stdout"])
check("on min_y it opens at POSITIVE angles",
      "THE LID OPENS at POSITIVE angles" in hinged("min_y")["stdout"])
check("on max_x it opens at POSITIVE angles, about y",
      "POSITIVE" in hinged("max_x")["stdout"]
      and "HINGE AXIS along y" in hinged("max_x")["stdout"])
check("on min_x it opens at NEGATIVE angles",
      "NEGATIVE" in hinged("min_x")["stdout"])

fresh()
ok("ops.extrude_rectangle(body_name='Box', length_mm=80, width_mm=60, "
   "height_mm=43)\n"
   "ops.extrude_rectangle(body_name='Lid', length_mm=80, width_mm=60, "
   "height_mm=2)")
check("a lid built at z=0, inside its box, is refused with the fix",
      "does not stand ON 'Box'" in refused(
          "ops.hinge(base_body='Box', lid_body='Lid', edge='max_y', "
          "pin_dia_mm=4)"))
fresh()
ok(BOX)
# The outcome guards compare what was built with what the arithmetic says.
# The kernel builds a hinge exactly, so each is driven with the measurement
# it relies on made wrong for one call.
GUARD = ("_real = {target}\n"
         "{target} = {fake}\n"
         "try:\n"
         "    ops.hinge(base_body='Box', lid_body='Lid', edge='max_y', "
         "pin_dia_mm=4)\n"
         "finally:\n"
         "    {target} = _real")
why = refused(GUARD.format(target="model.genus", fake="lambda shape: 0"))
check("a bore that does not put one hole through each knuckle is refused",
      "bore missed a knuckle" in why, why)
why = refused(GUARD.format(target="assembly.overlap_mm3",
                           fake="lambda one, two: 5.0"))
check("two parts left sharing material are refused",
      "sharing" in why, why)
check("and after both refusals the bodies are untouched",
      names(K.request("get_state")["state"]) == ["Box", "Lid"]
      and body(K.request("get_state")["state"], "Box")["through_holes"] == 0)
check("an even knuckle count is refused",
      "ODD whole number" in refused(
          "ops.hinge(base_body='Box', lid_body='Lid', edge='max_y', "
          "pin_dia_mm=4, knuckles=4)"))
check("a hinge longer than the shared edge is refused",
      "does not fit" in refused(
          "ops.hinge(base_body='Box', lid_body='Lid', edge='max_y', "
          "pin_dia_mm=4, span_mm=200)"))
check("knuckles shorter than the pin is thick are refused",
      "shorter than the pin is thick" in refused(
          "ops.hinge(base_body='Box', lid_body='Lid', edge='max_y', "
          "pin_dia_mm=4, knuckles=21, span_mm=40)"))
check("a hinge between a body and itself is refused",
      "joins TWO parts" in refused(
          "ops.hinge(base_body='Box', lid_body='Box', edge='max_y', "
          "pin_dia_mm=4)"))

# ═════════════════════════════════════════════════════════════════════════════
section("Joints: the first part moves, and positive is right-handed")

ASSEMBLE = ("ops.hinge(base_body='Box', lid_body='Lid', edge='{edge}', "
            "pin_dia_mm=4)\n"
            "ops.make_component(component_name='BasePart', body_names='Box', "
            "grounded='yes')\n"
            "ops.make_component(component_name='LidPart', "
            "body_names='Lid,HingePin')\n")
SWING = (         "for angle in ({angles}):\n"
         "    assembly.pose({{'LidHinge': angle}})\n"
         "    lid = assembly.part_shape('LidPart')\n"
         "    hit = assembly.overlap_mm3(lid, assembly.part_shape('BasePart'))\n"
         "    print(angle, round(bbox(lid).ZMax, 1), round(hit, 1))\n"
         "assembly.pose({{}})")
SIDES = {"min_y": ("x", (0.0, -35.1, 43.0), True),
         "max_y": ("x", (0.0, 35.1, 43.0), False),
         "min_x": ("y", (-45.1, 0.0, 43.0), False),
         "max_x": ("y", (45.1, 0.0, 43.0), True)}
for edge, (axis, origin, opens_positive) in SIDES.items():
    fresh()
    ok(BOX)
    ok(ASSEMBLE.format(edge=edge))
    reply = ok(f"ops.joint(joint_name='LidHinge', component_one='LidPart', "
               f"component_two='BasePart', motion='revolute', "
               f"origin_x_mm={origin[0]}, origin_y_mm={origin[1]}, "
               f"origin_z_mm={origin[2]}, axis='{axis}')")
    swing = ok(SWING.format(angles="60, -60"))["stdout"].split()
    plus = (float(swing[1]), float(swing[2]))
    minus = (float(swing[4]), float(swing[5]))
    opening, closing = (plus, minus) if opens_positive else (minus, plus)
    check(f"{edge}: at the sign the hinge named, the lid RISES and hits nothing",
          opening[0] > 90.0 and opening[1] == 0.0, (plus, minus))
    check(f"{edge}: at the other sign it is driven INTO the box",
          closing[1] > 1000.0, (plus, minus))
reply3 = ok("for value, hits in assembly.swept_check('LidHinge', [60, -60]):\n"
            "    print(value, sorted(hits), round(sum(hits.values())))\n"
            "print(round(bbox(body('Lid')).ZMin, 1))")
lines = reply3["stdout"].splitlines()
check("swept_check reports what each pose runs into, and what it clears",
      lines[0].startswith("60 [] 0")
      and lines[1].startswith("-60 ['BasePart']"), reply3["stdout"])
check("and it leaves the assembly at rest, not at the last pose it tried",
      lines[2] == "38.3", reply3["stdout"])
check("the joint is in the state, with the lid as the part that moves",
      reply["state"]["joints"] == [{
          "name": "LidHinge", "motion": "revolute",
          "occurrence_one": "LidPart", "occurrence_two": "BasePart",
          "is_suppressed": False}], reply["state"]["joints"])
check("the output says which part moves and which way is positive",
      "'LidPart' turns about y" in reply["stdout"]
      and "A POSITIVE value moves 'LidPart' right-handed about +y"
      in reply["stdout"], reply["stdout"])
# 38.3 is the underside of the lid's own knuckles: a Ø9.4 barrel on an axis
# at z=43. Posed at 60 degrees the lid's lowest point is far from there.
check("after the sweep the assembly is back at rest",
      body(K.request("get_state")["state"], "Lid")["bounding_box_mm"]["min"][2]
      == 38.3,
      body(K.request("get_state")["state"], "Lid")["bounding_box_mm"])

fresh()
ok(BOX)
ok(ASSEMBLE.format(edge="max_y"))
reply = ok("ops.joint(joint_name='LidHinge', component_one='BasePart', "
           "component_two='LidPart', motion='revolute', origin_x_mm=0, "
           "origin_y_mm=35.1, origin_z_mm=43, axis='x')")
check("naming the GROUNDED part first is recorded the other way, and says so",
      reply["state"]["joints"][0]["occurrence_one"] == "LidPart"
      and "'BasePart' is grounded, so the part this joint moves is 'LidPart'"
      in reply["stdout"], reply["stdout"])
check("a second joint under the same name is refused",
      "already exists" in refused(
          "ops.joint(joint_name='LidHinge', component_one='LidPart', "
          "component_two='BasePart', motion='rigid', origin_x_mm=0, "
          "origin_y_mm=0, origin_z_mm=0)"))
check("a joint with no origin is refused",
      "needs to know WHERE" in refused(
          "ops.joint(joint_name='J2', component_one='LidPart', "
          "component_two='BasePart', motion='revolute')"))
check("a joint to a part that does not exist is refused",
      "no part named 'Ghost'" in refused(
          "ops.joint(joint_name='J2', component_one='Ghost', "
          "component_two='BasePart', motion='rigid', origin_x_mm=0, "
          "origin_y_mm=0, origin_z_mm=0)"))
check("a joint between a part and itself is refused",
      "connects TWO parts" in refused(
          "ops.joint(joint_name='J2', component_one='LidPart', "
          "component_two='LidPart', motion='rigid', origin_x_mm=0, "
          "origin_y_mm=0, origin_z_mm=0)"))

reply = ok("ops.joint_limit(joint_name='LidHinge', min_angle_deg=-110, "
           "max_angle_deg=0)")
check("a limit is recorded on the joint and reported",
      "bounded -110 .. 0 deg" in reply["stdout"], reply["stdout"])
reply = ok("got = assembly.pose({'LidHinge': 60}, clamp=True)\n"
           "print(got['LidHinge'], round(bbox(assembly.part_shape("
           "'LidPart')).ZMin, 1))\n"
           "got = assembly.pose({'LidHinge': -170}, clamp=True)\n"
           "print(got['LidHinge'])\n"
           "assembly.pose({})")
check("a pose past the limit is HELD at the limit: the lid cannot enter the box",
      reply["stdout"].split()[:2] == ["0.0", "38.3"]
      and reply["stdout"].split()[2] == "-110.0", reply["stdout"])
check("travel on a revolute joint is refused",
      "not a slider" in refused(
          "ops.joint_limit(joint_name='LidHinge', min_travel_mm=0, "
          "max_travel_mm=10)"))
check("a limit with nothing in it is refused",
      "no limit was given" in refused(
          "ops.joint_limit(joint_name='LidHinge')"))
check("a lower limit above the upper is refused",
      "above the upper limit" in refused(
          "ops.joint_limit(joint_name='LidHinge', min_angle_deg=10, "
          "max_angle_deg=-10)"))
check("a limit on a joint that does not exist is refused",
      "no joint named 'Nope'" in refused(
          "ops.joint_limit(joint_name='Nope', min_angle_deg=0, "
          "max_angle_deg=90)"))
reply = ok("ops.unfile_component(component_name='LidPart')")
check("unfiling a jointed part takes its joint with it, and SAYS so",
      reply["state"]["joints"] == []
      and "THIS REMOVED the joints ['LidHinge']" in reply["stdout"],
      reply["stdout"])

fresh()
ok("ops.extrude_rectangle(body_name='Rail', length_mm=100, width_mm=20, "
   "height_mm=10)\n"
   "ops.extrude_rectangle(body_name='Block', length_mm=20, width_mm=20, "
   "height_mm=10, base_z_mm=10)\n"
   "ops.make_component(component_name='RailPart', body_names='Rail', "
   "grounded='yes')\n"
   "ops.make_component(component_name='BlockPart', body_names='Block')\n"
   "ops.joint(joint_name='Slide', component_one='BlockPart', "
   "component_two='RailPart', motion='slider', origin_x_mm=0, "
   "origin_y_mm=0, origin_z_mm=10, axis='x')\n"
   "ops.joint_limit(joint_name='Slide', min_travel_mm=-30, max_travel_mm=30)")
reply = ok("assembly.pose({'Slide': 25})\n"
           "print(round(bbox(assembly.part_shape('BlockPart')).XMin, 1))\n"
           "got = assembly.pose({'Slide': 80}, clamp=True)\n"
           "print(got['Slide'])\n"
           "assembly.pose({})")
check("a slider moves its part along +axis by the value, and stops at its limit",
      reply["stdout"].split() == ["15.0", "30.0"], reply["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("A pin and its socket")

fresh()
ok("ops.extrude_rectangle(body_name='Lower', length_mm=40, width_mm=40, "
   "height_mm=10)\n"
   "ops.extrude_rectangle(body_name='Upper', length_mm=40, width_mm=40, "
   "height_mm=10, base_z_mm=10)")
reply = ok("ops.pin_socket(pin_body='Lower', socket_body='Upper', "
           "center_x_mm=10, center_y_mm=0, base_z_mm=10, pin_dia_mm=6, "
           "pin_length_mm=5)")
check("the pin stands 5 proud of its part",
      body(reply["state"], "Lower")["bounding_box_mm"]["max"][2] == 15.0)
check("the two are still two bodies, sharing nothing",
      names(reply["state"]) == ["Lower", "Upper"]
      and "0" == ok("print(round(body('Lower').common(body('Upper')).Volume))"
                    )["stdout"].strip())
check("the socket is 0.2 a side bigger and half a millimetre deeper",
      "socket Ø6.40 x 5.50 deep" in reply["stdout"], reply["stdout"])
check("the socket is blind", body(reply["state"], "Upper")["through_holes"] == 0)
check("a zero clearance is refused: the pieces would weld",
      "does not assemble" in refused(
          "ops.pin_socket(pin_body='Lower', socket_body='Upper', "
          "center_x_mm=-10, center_y_mm=0, base_z_mm=10, pin_dia_mm=6, "
          "pin_length_mm=5, clearance_mm=0.0)"))
check("a pin longer than the socket's body is refused",
      "bore straight through" in refused(
          "ops.pin_socket(pin_body='Lower', socket_body='Upper', "
          "center_x_mm=-10, center_y_mm=0, base_z_mm=10, pin_dia_mm=6, "
          "pin_length_mm=12)"))
check("a pin placed off its part is refused",
      "loose peg" in refused(
          "ops.pin_socket(pin_body='Lower', socket_body='Upper', "
          "center_x_mm=100, center_y_mm=0, base_z_mm=10, pin_dia_mm=6, "
          "pin_length_mm=5)"))
check("a pin and socket in the same body are refused",
      "same body" in refused(
          "ops.pin_socket(pin_body='Lower', socket_body='Lower', "
          "center_x_mm=0, center_y_mm=0, base_z_mm=10, pin_dia_mm=6, "
          "pin_length_mm=5)"))

# ═════════════════════════════════════════════════════════════════════════════
section("A script either happens or it does not")

fresh()
ok("ops.extrude_rectangle(body_name='Keep', length_mm=20.0, width_mm=20.0, "
   "height_mm=20.0)")
before = K.request("get_state")["state"]
reply = run("set_body('Keep', body('Keep').cut(Part.makeBox(500, 500, 500, "
            "V(-250, -250, 5))))\n"
            "add_body('Junk', Part.makeBox(1, 1, 1))\n"
            "ops.user_parameters(names='x', values_mm='1')\n"
            "raise RuntimeError('boom')")
check("a script that raises is a failure", reply["status"] == "failure")
check("the state it returns is EXACTLY the state before it ran",
      reply["state"] == before, (reply["state"], before))
check("the error names the script's own line",
      'File "<fusion_script>", line 4' in reply["error"]
      and reply["error"].splitlines()[-1] == "RuntimeError: boom",
      reply["error"])
reply = run("print('before the fault')\nops.hole(body_name='Keep', "
            "center_x_mm=500.0, center_y_mm=0.0, dia_mm=3.0)")
check("an operation's refusal reads as a ValueError with its own message",
      reply["error"].splitlines()[-1].startswith("ValueError: the hole "
                                                 "removed no material"),
      reply["error"])
check("the refusal names ONE line, the script's own: no kernel frames",
      reply["error"].count('File "<fusion_script>"') == 1
      and 'File "<fusion_script>", line 2' in reply["error"], reply["error"])
check("what the script printed before failing still comes back",
      "before the fault" in reply["stdout"], reply["stdout"])
reply = run("def broken(:\n    pass")
check("a syntax error is reported, not a crash",
      reply["status"] == "failure" and "SyntaxError" in reply["error"],
      reply["error"])
reply = ok("print('Ø85 → 72, 3.5 mm')")
check("output keeps its non-ASCII characters",
      reply["stdout"].strip() == "Ø85 → 72, 3.5 mm", reply["stdout"])
reply = ok("shape = body('Keep')\n"
           "set_body('Keep', shape.makeFillet(1.0, shape.Edges))")
check("a hand-written fillet is logged as a fillet",
      "FilletFeature" in reply["state"]["timeline"][-1]["entity_type"],
      reply["state"]["timeline"])
check("its radius could not be read, and that is None, not []",
      reply["state"]["fillet_radii_mm"] is None,
      reply["state"]["fillet_radii_mm"])
count = len(reply["state"]["timeline"])
check("a script that only reads leaves the log alone",
      len(ok("print(body('Keep').Volume)")["state"]["timeline"]) == count)

# ═════════════════════════════════════════════════════════════════════════════
section("Revert, and a fresh document")

fresh()
ok("ops.user_parameters(names='h', values_mm='20')")
ok("ops.extrude_rectangle(body_name='One', length_mm=20.0, width_mm=20.0, "
   "height_mm=20.0)")
baseline = K.request("get_state")["state"]
for index in range(30):
    ok(f"ops.extrude_rectangle(body_name='N{index}', length_mm=5.0, "
       f"width_mm=5.0, height_mm=5.0, center_x_mm={40 + 10 * index}.0)")
ok("ops.user_parameters(names='late', values_mm='1')")
reply = K.request("revert", timeline_marker=len(baseline["timeline"]),
                  param_names=[p["name"] for p in baseline["parameters"]],
                  design_name=baseline["design_name"])
check("a revert across 31 scripts succeeds", reply["status"] == "success",
      reply.get("error"))
check("and lands on exactly the baseline", reply["state"] == baseline,
      (names(reply["state"]), reply["state"]["parameters"]))
ok("ops.user_parameters(names='stray', values_mm='9')")
reply = K.request("revert", timeline_marker=len(baseline["timeline"]),
                  param_names=[p["name"] for p in baseline["parameters"]],
                  design_name=baseline["design_name"])
check("a parameter added since the baseline goes too, though it is no step",
      reply["status"] == "success" and reply["state"] == baseline,
      reply["state"]["parameters"])
reply = K.request("revert", timeline_marker=0, param_names=[],
                  design_name="SomeOtherDesign")
check("a revert recorded in another design is refused untouched",
      reply["status"] == "failure" and "refusing to revert" in reply["error"]
      and reply["state"] == baseline, reply.get("error"))
state = K.request("new_document", label="Second")["state"]
check("a new document is empty and carries its name",
      state["bodies"] == [] and state["parameters"] == []
      and state["design_name"] == "Second", state)

# ═════════════════════════════════════════════════════════════════════════════
section("A pocket over a hole is not cutting air; one off the edge still is")
# 20261008_144235: a Raspberry Pi 5 case drilled a 2.8 mm hole in each 5 mm
# boss and then added a 3.5 mm counterbore on top. The pocket removed 13.9 mm3
# of the 38.5 mm3 cylinder it describes (36%) — exactly the ring the hole had
# left — and the guard called it "cutting air", refused a correct part, and the
# rest of that batch (lid, port slot, fillets) never ran. The guard is for a
# pocket that hangs off the FACE; whether it does is a question about where it
# stands, not about how much it removed.
fresh()
ok("ops.extrude_rectangle(body_name='Boss', length_mm=5, width_mm=5, "
   "height_mm=5, center_x_mm=0, center_y_mm=0, base_z_mm=2.5)")
ok("ops.hole(body_name='Boss', center_x_mm=0, center_y_mm=0, dia_mm=2.8)")
reply = ok("ops.face_pocket(body_name='Boss', face='top', center_x_mm=0, "
           "center_y_mm=0, center_z_mm=7.5, length_mm=3.5, depth_mm=4, "
           "shape='round')")
check("a counterbore over an existing hole is accepted",
      reply["status"] == "success", reply.get("error"))
check("  ...and it removed the ring the hole left, not the whole cylinder",
      "removed 13.9 mm3 of an expected 38.5 mm3 (36%)" in reply["stdout"],
      reply["stdout"])
check("  ...and says why the shortfall is not a fault",
      "already empty" in reply["stdout"], reply["stdout"])
check("a rectangular pocket over a hole is accepted too", ok(
    "ops.face_pocket(body_name='Boss', face='top', center_x_mm=0, "
    "center_y_mm=0, center_z_mm=7.5, length_mm=4.4, width_mm=4.4, "
    "depth_mm=1)")["status"] == "success")
# 20261012_231545: [enclosure] with screws drilled the lid's Ø3.4 holes, and a
# counterbore centred on one added no NEW hole — so "the part must gain a
# hole" refused it as having "clipped an edge" wherever it was put. The
# builder, never told where the holes were, tried four centres and gave up.
fresh()
ok("ops.extrude_rectangle(body_name='LidPlate', length_mm=20, width_mm=20, "
   "height_mm=4, center_x_mm=0, center_y_mm=0, base_z_mm=0)")
ok("ops.hole(body_name='LidPlate', center_x_mm=0, center_y_mm=0, dia_mm=3.4)")
reply = run("ops.counterbore(body_name='LidPlate', center_x_mm=0, "
            "center_y_mm=0, clearance_dia_mm=3.4, head_dia_mm=6, "
            "head_depth_mm=3)")
check("a counterbore centred on a hole already through the part is accepted",
      reply["status"] == "success"
      and body(reply["state"], "LidPlate")["through_holes"] == 1,
      reply.get("error") or reply["state"])
check("  ...and says it is recessing the hole that was there",
      "over the Ø3.4 hole already through 'LidPlate' at (0, 0)"
      in reply["stdout"], reply["stdout"])
_ring = math.pi / 4 * (6 ** 2 - 3.4 ** 2) * 3 / 1000
check("  ...and removed the ring round it: 20x20x4 less the hole and the ring",
      abs(body(reply["state"], "LidPlate")["volume_cm3"]
          - (1.6 - math.pi / 4 * 3.4 ** 2 * 4 / 1000 - _ring)) < 1e-3,
      body(reply["state"], "LidPlate"))
check("the same recess again removes nothing, and says it is already there",
      "already has a recess this size" in refused(
          "ops.counterbore(body_name='LidPlate', center_x_mm=0, "
          "center_y_mm=0, clearance_dia_mm=3.4, head_dia_mm=6, "
          "head_depth_mm=3)"))
fresh()
ok("ops.extrude_rectangle(body_name='LidPlate', length_mm=20, width_mm=20, "
   "height_mm=4, center_x_mm=0, center_y_mm=0, base_z_mm=0)")
ok("ops.hole(body_name='LidPlate', center_x_mm=0, center_y_mm=0, dia_mm=3.4)")
_beside = refused("ops.counterbore(body_name='LidPlate', center_x_mm=0.45, "
                  "center_y_mm=0, clearance_dia_mm=3.4, head_dia_mm=6, "
                  "head_depth_mm=3)")
check("a counterbore that lands beside a hole is refused with THAT hole's "
      "centre, the number the caller is missing",
      "0.45 mm from the Ø3.4 hole" in _beside
      and "center_x_mm=0, center_y_mm=0" in _beside, _beside)
check("a counterbore clear of every hole still makes its own",
      body(ok("ops.counterbore(body_name='LidPlate', center_x_mm=-5, "
              "center_y_mm=-5, clearance_dia_mm=3.4, head_dia_mm=6, "
              "head_depth_mm=3)")["state"], "LidPlate")["through_holes"] == 2)
fresh()
ok("ops.extrude_rectangle(body_name='Boss', length_mm=5, width_mm=5, "
   "height_mm=5, center_x_mm=0, center_y_mm=0, base_z_mm=2.5)")
ok("ops.hole(body_name='Boss', center_x_mm=0, center_y_mm=0, dia_mm=2.8)")
check("a pocket hanging off the edge of a face WITH a hole is still refused",
      "cutting air" in refused(
          "ops.face_pocket(body_name='Boss', face='top', center_x_mm=2.0, "
          "center_y_mm=0, center_z_mm=7.5, length_mm=3.5, depth_mm=4, "
          "shape='round')"))
fresh()
ok("ops.extrude_rectangle(body_name='Blk2', length_mm=60, width_mm=40, "
   "height_mm=20, center_x_mm=0, center_y_mm=0, base_z_mm=0)")
check("...and so is one off the edge of a plain face",
      "cutting air" in refused(
          "ops.face_pocket(body_name='Blk2', face='top', center_x_mm=34, "
          "center_y_mm=0, center_z_mm=20, length_mm=20, width_mm=20, "
          "depth_mm=3)"))

section("A polygon is placed where the plan says")
# The same run asked `extrude_polygon` for octagonal bosses at (38, 23.5),
# z 2.5, was told the action has no centre or base slots, and fell back to
# square blocks under their own body names.
fresh()
reply = ok("ops.extrude_polygon(body_name='Oct', sides=8, across_mm=5, "
           "height_mm=5, center_x_mm=38, center_y_mm=23.5, base_z_mm=2.5)")
oct_ = body(reply["state"], "Oct")
bb = oct_["bounding_box_mm"]
check("an octagon stands at its centre", abs((bb["min"][0] + bb["max"][0]) / 2
      - 38) < 0.01 and abs((bb["min"][1] + bb["max"][1]) / 2 - 23.5) < 0.01, bb)
check("  ...from its base height", bb["min"][2] == 2.5 and bb["max"][2] == 7.5, bb)
reply = ok("ops.extrude_polygon(body_name='Hex0', sides=6, across_mm=20, "
           "height_mm=10)")
bb0 = body(reply["state"], "Hex0")["bounding_box_mm"]
check("left out, the placement is the old one: origin, z=0",
      bb0["min"][2] == 0.0 and abs(bb0["min"][0] + bb0["max"][0]) < 0.01, bb0)
fresh()

section("Pictures, meshes and files")

fresh()
ok(MUG)
views = {v: str(TMP / f"{v}.png") for v in ("iso", "front", "right", "top")}
reply = ok("ops.fillet_edges(body_name='Mug', radius_mm=1.0, where='top')",
           render=views)
check("a successful script reports its render", reply["render_updated"] is True)
check("all four views are written as PNG files",
      all(Path(p).exists() and Path(p).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
          and Path(p).stat().st_size > 3000 for p in views.values()),
      {v: Path(p).stat().st_size if Path(p).exists() else None
       for v, p in views.items()})
check("the four views differ: they are not one picture four times",
      len({Path(p).read_bytes() for p in views.values()}) == 4)
reply = run("raise RuntimeError('no')", render={"iso": str(TMP / "never.png")})
check("a failed script renders nothing",
      reply["render_updated"] is False and not (TMP / "never.png").exists())
empty = K.request("new_document")
reply = K.request("render", render={"iso": str(TMP / "empty.png")})
check("an empty design writes no image at all",
      reply["views"] == [] and not (TMP / "empty.png").exists(), reply)

ok(MUG)
reply = K.request("mesh", path=str(TMP / "mesh.json"))
scene = json.loads((TMP / "mesh.json").read_text())
part = scene["bodies"][0]
check("the mesh names the body it is of", part["name"] == "Mug", part["name"])
check("an unassigned body is drawn in the first tint, the one the review "
      "pictures use",
      part["colour"] == [172, 186, 204] and part["material"] is None, part["colour"])
check("it has triangles, and a normal for every vertex",
      len(part["triangles"]) > 300 and len(part["triangles"]) % 3 == 0
      and len(part["normals"]) == len(part["vertices"]),
      (len(part["triangles"]), len(part["vertices"]), len(part["normals"])))
check("every triangle indexes a real vertex",
      max(part["triangles"]) < len(part["vertices"]) // 3)
check("it carries the solid's edges as lines", len(part["edges"]) >= 4,
      len(part["edges"]))
xs = part["vertices"][0::3]
check("the mesh is in millimetres: an 85 mm mug is 85 wide",
      abs((max(xs) - min(xs)) - 85.0) < 0.5, max(xs) - min(xs))
for name in ("mug.step", "mug.stl", "mug.3mf"):
    reply = K.request("export", path=str(TMP / name))
    check(f"export writes {name}",
          reply["status"] == "success" and (TMP / name).stat().st_size > 500,
          reply.get("error"))
check("an export format it does not know is refused",
      K.request("export", path=str(TMP / "mug.xyz"))["status"] == "failure")
reply = K.request("save_document", path=str(TMP / "saved.FCStd"))
K.request("new_document")
reply = K.request("open_document", path=str(TMP / "saved.FCStd"))
check("a saved design opens again with its body and its log",
      names(reply["state"]) == ["Mug"] and len(reply["state"]["timeline"]) == 2,
      reply.get("error") or reply["state"]["timeline"])
ok("ops.set_material(material='brass')")
K.request("mesh", path=str(TMP / "mesh.json"))
part = json.loads((TMP / "mesh.json").read_text())["bodies"][0]
check("a body with a material carries that material's colour and name",
      part["material"] == "brass" and part["colour"] != [172, 186, 204]
      and len(part["colour"]) == 3, (part["material"], part["colour"]))

# ═════════════════════════════════════════════════════════════════════════════
section("The kernel dying does not take the design with it")

fresh()
ok("ops.extrude_rectangle(body_name='Safe', length_mm=20.0, width_mm=20.0, "
   "height_mm=20.0)")
reply = run("import os\nos._exit(7)")
check("a script that kills the kernel is reported as a crash",
      reply["status"] == "failure" and reply.get("crashed") is True
      and "KernelCrash" in reply["error"], reply)
check("the reply tells the builder not to resend it",
      "resending it unchanged will do the same" in reply["error"])
check("the design is back at the last step that succeeded",
      names(reply["state"]) == ["Safe"], reply["state"].get("bodies"))
check("the kernel is running again", K.running() and K.restarts == 1,
      K.restarts)
check("and takes the next request",
      names(ok("ops.extrude_rectangle(body_name='After', length_mm=5.0, "
               "width_mm=5.0, height_mm=5.0, center_x_mm=50.0)")["state"])
      == ["Safe", "After"])

try:
    K.request("execute_script", script="import time\ntime.sleep(2.5)",
              timeout=0.6)
    timed_out = False
except kernel_client.KernelTimeout:
    timed_out = True
check("a request that outlasts its timeout raises, it does not hang",
      timed_out)
check("the next request waits its turn and still answers",
      names(K.request("get_state", timeout=30)["state"]) == ["Safe", "After"])


class Stop(Exception):
    pass


def stop():
    raise Stop


try:
    K.request("execute_script", script="import time\ntime.sleep(1.5)",
              timeout=30, poll=stop)
    stopped = False
except Stop:
    stopped = True
check("a poll that raises abandons the wait at once (how Stop gets in)",
      stopped)
K.request("get_state", timeout=30)

# FreeCAD writes progress to file descriptor 1 WITHOUT a newline. Left on the
# protocol's channel that glues itself to the front of the next reply, which
# then is not JSON and is never matched: the request times out.
ok("import os\nos.write(1, b'chatter with no newline')")
check("output written straight to fd 1 cannot corrupt the next reply",
      names(K.request("get_state", timeout=10)["state"]) == ["Safe", "After"])
K.stop()
check("stop ends the process", not K.running())
log_text = (TMP / "kernel.log").read_text(errors="replace")
check("it went to the kernel's log instead",
      "chatter with no newline" in log_text, log_text[-200:])
check("with no kernel on the machine, the hint says what to set",
      "AI_CAD_KERNEL" in kernel_client.install_hint())
saved = os.environ.get("AI_CAD_KERNEL")
os.environ["AI_CAD_KERNEL"] = str(TMP / "nowhere")
check("a named kernel that does not exist is not found",
      kernel_client.find_kernel() is None)
if saved is None:
    os.environ.pop("AI_CAD_KERNEL")
else:
    os.environ["AI_CAD_KERNEL"] = saved

section("a Raspberry Pi 5 case laid out from the board's drawing builds")
# `plan_repair._board_case_layout` writes the posts, pilots, port openings and
# header slot of a known board's case. Each step is an existing action; this
# builds them all, in order, and probes the result against the board's
# published geometry (Raspberry Pi Ltd's mechanical drawing).
import plan_repair  # noqa: E402
_os_saved = os.environ.get("AI_CAD_BACKEND")
os.environ["AI_CAD_BACKEND"] = "kernel"
_pi = {"design_intent": {"archetype": "A Raspberry Pi 5 case",
                         "function": {"mode": "encloses", "holds": "a Raspberry Pi 5",
                                      "access": "+Z", "article_mm": [85, 56, 1.6]}},
       "parameters": [],
       "steps": ["1. [enclosure] Build base and lid: length_mm=91, width_mm=62, "
                 "height_mm=22, wall=2, lid=2, closure screws."]}
_laid, _laid_notes = plan_repair.repair(_pi)
_num = r"(-?\d+(?:\.\d+)?)"
_box = next(st for st in _laid["steps"] if "[enclosure]" in st)
_dims = {k: float(re.search(rf"{k}_mm={_num}", _box).group(1))
         for k in ("length", "width", "height")}
fresh()
_built = [ok(fusion_actions.render(fusion_actions.get("enclosure"), {
    "length_mm": _dims["length"], "width_mm": _dims["width"],
    "height_mm": _dims["height"], "closure": "screws"}))]
for _st in _laid["steps"]:
    if "Board post" in _st:
        x, y, z = map(float, re.search(rf"start at \({_num}, {_num}, {_num}\)", _st).groups())
        _args = dict(body_name="Base", axis="z", start_x_mm=x, start_y_mm=y,
                     start_z_mm=z, operation="join",
                     length_mm=float(re.search(rf"length_mm={_num}", _st).group(1)),
                     dia_mm=float(re.search(rf"dia_mm={_num}", _st).group(1)))
        _built.append(ok(fusion_actions.render(fusion_actions.get("rod"), _args)))
    elif "Pilot for the board" in _st:
        x, y = map(float, re.search(rf"centre at \({_num}, {_num}\)", _st).groups())
        _built.append(ok(fusion_actions.render(fusion_actions.get("hole"), dict(
            body_name="Base", center_x_mm=x, center_y_mm=y,
            dia_mm=float(re.search(rf"dia_mm={_num}", _st).group(1))))))
    elif "[face_pocket]" in _st:
        x, y, z = map(float, re.search(rf"centre at \({_num}, {_num}, {_num}\)", _st).groups())
        _built.append(ok(fusion_actions.render(fusion_actions.get("face_pocket"), dict(
            body_name=re.search(r"body_name='(\w+)'", _st).group(1),
            face=re.search(r"face=(\w+)", _st).group(1), shape="rect", through="yes",
            center_x_mm=x, center_y_mm=y, center_z_mm=z,
            length_mm=float(re.search(rf"length_mm={_num}", _st).group(1)),
            width_mm=float(re.search(rf"width_mm={_num}", _st).group(1)),
            depth_mm=float(re.search(rf"depth_mm={_num}", _st).group(1))))))
if _os_saved is None:
    os.environ.pop("AI_CAD_BACKEND")
else:
    os.environ["AI_CAD_BACKEND"] = _os_saved
check("every laid-out step builds: the box, 4 posts and pilots, 6 ports, the header",
      len(_built) == 16 and all(r["status"] == "success" for r in _built),
      [r.get("error") for r in _built if r["status"] != "success"])
# Board corner at the box's centre less half the board; floor 2, posts 3.
_bx, _by = -42.5, -28.0
_probe = run(
    "import Part\nfrom FreeCAD import Vector as V\n"
    "b, l = body('Base'), body('Lid')\n"
    "def open_(s, x, y, z):\n    return not s.isInside(V(x, y, z), 0.01, True)\n"
    f"bx, by = {_bx}, {_by}\n"
    "out = []\n"
    "for hx, hy in ((3.5,3.5),(61.5,3.5),(3.5,52.5),(61.5,52.5)):\n"
    "    out.append(not open_(b, bx+hx+2, by+hy, 4.7) and open_(b, bx+hx+2, by+hy, 5.3)"
    " and open_(b, bx+hx, by+hy, 4.5))\n"
    "xw, yw = b.BoundBox.XMax - 1, b.BoundBox.YMin + 1\n"
    "for along, w, h, up in ((10.2,12.5,11.5,13.5),(29.1,13,15,16),(47,13,15,16)):\n"
    "    zc = 6.6 + up/2\n"
    "    out.append(all(open_(b, xw, by+along+du, zc+dz) for du in (-w/2+0.3,0,w/2-0.3)"
    " for dz in (-h/2+0.3,0,h/2-0.3)))\n"
    "for along, w, h, up in ((11.2,9.3,3.4,3.3),(25.8,6.9,3.2,3.5),(39.2,6.9,3.2,3.5)):\n"
    "    zc = 6.6 + up/2\n"
    "    out.append(all(open_(b, bx+along+du, yw, zc+dz) for du in (-w/2+0.3,0,w/2-0.3)"
    " for dz in (-h/2+0.3,0,h/2-0.3)))\n"
    "lz = (l.BoundBox.ZMin + l.BoundBox.ZMax)/2\n"
    "out.append(all(open_(l, bx+32.5+du, by+52.5+dv, lz) for du in (-25,0,25) for dv in (-2,0,2)))\n"
    "board = Part.makeBox(84.8, 55.8, 1.6, V(bx+0.1, by+0.1, 5.05))\n"
    "out.append(board.common(b).Volume < 0.5)\n"
    "print('LAYOUT', out)\n")
_got = re.search(r"LAYOUT \[(.*)\]", _probe.get("stdout") or "")
_flags = [w.strip() == "True" for w in _got.group(1).split(",")] if _got else []
check("  ...the posts stand under the board's holes to the board, each with a pilot",
      _flags[:4] == [True] * 4, _flags)
check("  ...the Ethernet and both USB stacks are open where the drawing puts them",
      _flags[4:7] == [True] * 3, _flags)
check("  ...the USB-C and both micro-HDMI too",
      _flags[7:10] == [True] * 3, _flags)
check("  ...the header's pins are clear through the lid, and the board fits",
      _flags[10:12] == [True, True], _flags)

section("the seams of a round already there are not edges to fillet")
# Every live run that asked an [enclosure] for "the outer vertical edges" was
# refused at every radius: those edges are the seams where the box's rounded
# corners meet its sides, and FreeCAD cannot fillet a tangent seam. 38 of 80
# finishing passes over an enclosure base and lid failed; 14 do now.
_os_seam = os.environ.get("AI_CAD_BACKEND")
os.environ["AI_CAD_BACKEND"] = "kernel"
fresh()
ok(fusion_actions.render(fusion_actions.get("enclosure"), {
    "length_mm": 101, "width_mm": 69, "height_mm": 26, "closure": "screws",
    "wall_mm": 1.8, "lid_mm": 1.8}))
_before = body(K.request("get_state")["state"], "Base")
_round = run(fusion_actions.render(fusion_actions.get("fillet_edges"),
                                   dict(body_name="Base", radius_mm=2,
                                        where="outer_vertical")))
_after = body(K.request("get_state")["state"], "Base")
check("an already-round corner asked to be filleted is done, not refused",
      _round["status"] == "success" and "already round" in (_round.get("stdout") or ""),
      (_round["status"], (_round.get("stdout") or _round.get("error") or "")[-200:]))
check("  ...and nothing about the part changed",
      _before["volume_cm3"] == _after["volume_cm3"]
      and _before["face_count"] == _after["face_count"], (_before, _after))
_lid = run(fusion_actions.render(fusion_actions.get("fillet_edges"),
                                 dict(body_name="Lid", radius_mm=0.5, where="vertical")))
check("  ...the lid's rounded corners the same",
      _lid["status"] == "success" and "already round" in (_lid.get("stdout") or ""))
fresh()
ok(fusion_actions.render(fusion_actions.get("extrude_rectangle"), {
    "body_name": "Sharp", "length_mm": 40, "width_mm": 30, "height_mm": 10}))
_sharp = run(fusion_actions.render(fusion_actions.get("fillet_edges"),
                                   dict(body_name="Sharp", radius_mm=2,
                                        where="outer_vertical")))
check("a box with SHARP corners is still filleted, not skipped",
      _sharp["status"] == "success" and "filleted 4 edges" in (_sharp.get("stdout") or ""),
      (_sharp.get("stdout") or _sharp.get("error") or "")[-200:])
# The 14 that still fail are geometry: 2 mm on a 1.8 mm lid, or 1 mm on both
# faces of a 1.8 mm wall. The refusal said only "use a smaller radius", so a
# builder guessed, failed again and the step was set aside with every edge
# sharp. The kernel now finds the largest that takes, and says it.
fresh()
ok(fusion_actions.render(fusion_actions.get("enclosure"), {
    "length_mm": 101, "width_mm": 69, "height_mm": 26, "closure": "screws",
    "wall_mm": 1.8, "lid_mm": 1.8}))
_big = run(fusion_actions.render(fusion_actions.get("fillet_edges"),
                                 dict(body_name="Lid", radius_mm=2, where="top")))
_fits = re.search(r"([\d.]+) mm DOES take", _big.get("error") or "")
check("a fillet too big for a thin lid names the radius that does fit",
      _big["status"] != "success" and _fits is not None
      and float(_fits.group(1)) < 1.8,
      (_big["status"], (_big.get("error") or "")[-240:]))
_retry = run(fusion_actions.render(fusion_actions.get("fillet_edges"), dict(
    body_name="Lid", radius_mm=float(_fits.group(1)) if _fits else 2,
    where="top")))
check("  ...and resending it at that radius succeeds",
      _retry["status"] == "success",
      (_retry.get("stdout") or _retry.get("error") or "")[-200:])
if _os_seam is None:
    os.environ.pop("AI_CAD_BACKEND")
else:
    os.environ["AI_CAD_BACKEND"] = _os_seam

section("a patterned tool takes its pattern with it")
# 20261012's AA-cell holder patterned one hole tool 3 x 2, cut the ORIGINAL
# from the block, then deleted the five copies as leftovers: one hole of six,
# and every step reported success.
_os_pat = os.environ.get("AI_CAD_BACKEND")
os.environ["AI_CAD_BACKEND"] = "kernel"


def _holes_block():
    fresh()
    ok(fusion_actions.render(fusion_actions.get("extrude_rectangle"), {
        "body_name": "Block", "length_mm": 60, "width_mm": 40, "height_mm": 20}))
    ok(fusion_actions.render(fusion_actions.get("extrude_rectangle"), {
        "body_name": "Tool", "length_mm": 6, "width_mm": 6, "height_mm": 30,
        "center_x_mm": -16, "center_y_mm": -8, "base_z_mm": -5}))
    ok(fusion_actions.render(fusion_actions.get("pattern_rectangular"), {
        "body_name": "Tool", "count_x": 3, "spacing_x_mm": 16, "count_y": 2,
        "spacing_y_mm": 16}))


_holes_block()
_cut = ok(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Block", "tool_body": "Tool", "operation": "cut"}))
_st = _cut["state"]
check("cutting with a patterned tool cuts every copy of it",
      body(_st, "Block")["through_holes"] == 6 and names(_st) == ["Block"]
      and "went with it" in (_cut.get("stdout") or ""),
      (body(_st, "Block")["through_holes"], names(_st)))
_holes_block()
ok(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Block", "tool_body": "Tool", "operation": "cut"}))
_again = run(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Block", "tool_body": "Tool_2", "operation": "cut"}))
check("  ...and a builder that then cuts each copy itself is told it is done",
      _again["status"] == "success" and "already" in (_again.get("stdout") or "")
      and body(_again["state"], "Block")["through_holes"] == 6,
      (_again["status"], (_again.get("stdout") or _again.get("error") or "")[-160:]))
# The same run, after that fix: the plan named the copies "PocketTool_1 ..
# PocketTool_6", and the builder joined the original with "_1", which a
# pattern never makes. The error has to name the copies it did make.
_holes_block()
_one = run(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Tool", "tool_body": "Tool_1", "operation": "join"}))
check("  ...a copy named from 1 is answered with the names the pattern made",
      _one["status"] != "success" and "'Tool_2'" in (_one.get("error") or "")
      and "directly" in (_one.get("error") or ""),
      (_one["status"], (_one.get("error") or "")[-200:]))
# Then, with the right names, it joined Tool with Tool_2 to "make one tool"
# before the cut. Copies spaced apart cannot fuse; the join was refused as
# "move the tool INTO the target", and the batch rolled back twice.
_join = run(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Tool", "tool_body": "Tool_2", "operation": "join"}))
check("  ...joining a pattern's own copies that stand apart is a no-op, not a failure",
      _join["status"] == "success" and "need not be" in (_join.get("stdout") or "")
      and len(names(_join["state"])) == 7,
      (_join["status"], (_join.get("stdout") or _join.get("error") or "")[-200:]))
_join = run(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Tool_3", "tool_body": "Tool_4", "operation": "join"}))
check("  ...between two copies as well",
      _join["status"] == "success" and len(names(_join["state"])) == 7,
      (_join["status"], (_join.get("stdout") or _join.get("error") or "")[-200:]))
_cut = ok(fusion_actions.render(fusion_actions.get("combine"), {
    "target_body": "Block", "tool_body": "Tool", "operation": "cut"}))
check("  ...and the cut that follows still makes every hole",
      body(_cut["state"], "Block")["through_holes"] == 6
      and names(_cut["state"]) == ["Block"],
      (body(_cut["state"], "Block")["through_holes"], names(_cut["state"])))
# Then it chained a result_name through every copy: Block -> AfterCut1 ->
# AfterCut2 -> ... The "already done" answer returned before the rename, so
# the third cut found no 'AfterCut2' and the step was set aside.
_holes_block()
for _i, _tool in enumerate(["Tool", "Tool_2", "Tool_3"]):
    _chain = run(fusion_actions.render(fusion_actions.get("combine"), {
        "target_body": "Block" if _i == 0 else f"AfterCut{_i}",
        "tool_body": _tool, "operation": "cut",
        "result_name": f"AfterCut{_i + 1}"}))
check("  ...a cut chained through the copies by result_name still renames",
      _chain["status"] == "success" and names(_chain["state"]) == ["AfterCut3"]
      and body(_chain["state"], "AfterCut3")["through_holes"] == 6,
      (_chain["status"], (_chain.get("error") or "")[-160:]))
if _os_pat is None:
    os.environ.pop("AI_CAD_BACKEND")
else:
    os.environ["AI_CAD_BACKEND"] = _os_pat

section("a fitted case: round its article, an even wall, a lip, broken edges")
# Every logged iPhone 16 case was square blocks: the outside stayed square
# because rounding it round a square cavity thins the wall at the corner to
# nothing. [fitted_case] is the case drawn round the article's own outline.
import design_checks  # noqa: E402

_os_fc = os.environ.get("AI_CAD_BACKEND")
os.environ["AI_CAD_BACKEND"] = "kernel"
fresh()
_fc = ok(fusion_actions.render(fusion_actions.get("fitted_case"), {
    "article_length_mm": 147.6, "article_width_mm": 71.6,
    "article_thickness_mm": 7.8, "article_corner_r_mm": 10}))
_fs = _fc["state"]
check("a phone's fitted case builds as one body, 152 x 76 x 12, open at the top",
      _fc["status"] == "success" and names(_fs) == ["Case"]
      and body(_fs, "Case")["bounding_box_mm"] == {
          "min": [-76.0, -38.0, 0.0], "max": [76.0, 38.0, 12.0]}
      and body(_fs, "Case")["top_opening_mm2"] > 10000,
      (names(_fs), body(_fs, "Case")))
check("  ...with both of its edge breaks in the timeline",
      sum("Fillet" in str(e.get("entity_type")) for e in _fs["timeline"]) == 2,
      _fs["timeline"])
_diag = 1 / math.sqrt(2)
_probe = ""
for _label, _r, _z in (("wall", 11.2, 6), ("cavity", 9.7, 6),
                       ("outside", 12.6, 6)):
    _x, _y = 63.8 + _r * _diag, 25.8 + _r * _diag
    _probe += (f"print('{_label}', round(body('Case').common(Part.makeBox("
               f"0.2, 0.2, 0.2, V({_x - 0.1}, {_y - 0.1}, {_z}))).Volume / "
               f"0.008, 2))\n")
for _label, _x, _z in (("rim", 73.2, 11.0), ("under", 73.2, 8.0)):
    _probe += (f"print('{_label}', round(body('Case').common(Part.makeBox("
               f"0.2, 0.2, 0.2, V({_x}, -0.1, {_z}))).Volume / 0.008, 2))\n")
_said = run(_probe)["stdout"]
check("the corner is concentric: solid mid-wall, cavity a wall in, air outside",
      "wall 1.0" in _said and "cavity 0.0" in _said and "outside 0.0" in _said,
      _said)
check("the lip overhangs the article: solid rim over air under it",
      "rim 1.0" in _said and "under 0.0" in _said, _said)
_usb = design_checks.opening_pocket_args(
    design_checks.spec_opening_place({"type": "opening", "for": "USB-C",
                                      "face": "-X", "along_mm": 0, "z_mm": 6,
                                      "width_mm": 12.5, "height_mm": 7}),
    body(_fs, "Case")["bounding_box_mm"])[0]
_cut = ok(fusion_actions.render(fusion_actions.get("face_pocket"), {
    **_usb, "body_name": "Case", "depth_mm": 2, "through": "yes"}))
check("a spec opening on its end goes through the wall into the cavity",
      _cut["status"] == "success"
      and body(_cut["state"], "Case")["through_holes"] == 1,
      (_cut.get("error") or "")[-200:] or body(_cut["state"], "Case"))
if _os_fc is None:
    os.environ.pop("AI_CAD_BACKEND")
else:
    os.environ["AI_CAD_BACKEND"] = _os_fc

for took, script in SLOW:
    print(f"SLOW  {took:6.1f}s  {script}")
check("no operation took longer than a minute",
      all(took < 60 for took, _ in SLOW), SLOW)

raise SystemExit(report(min_checks=367))
