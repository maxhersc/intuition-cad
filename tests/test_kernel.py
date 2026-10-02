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
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-test-"))
K = kernel_client.Kernel(autosave=TMP / "autosave.FCStd",
                         log_path=TMP / "kernel.log")
INFO = K.start()


def run(script, **extra):
    return K.request("execute_script", script=script, timeout=120, **extra)


def ok(script, **extra):
    reply = run(script, **extra)
    if reply["status"] != "success":
        print("   unexpected failure:", reply["error"])
    return reply


def refused(script):
    """The last line of the error when *script* is refused, else ''."""
    reply = run(script)
    if reply["status"] == "success":
        return ""
    return (reply["error"] or "?").splitlines()[-1]


def fresh():
    return K.request("new_document")["state"]


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def names(state):
    return [b["name"] for b in state["bodies"]]


# ═════════════════════════════════════════════════════════════════════════════
section("The kernel starts, headless, and says what it is")

check("it reports ready", INFO.get("ready") is True, INFO)
check("it names the protocol version", INFO.get("protocol") == 1, INFO)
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
STUB = ("_real = (ops._shell_direct, ops._shell_by_offset)\n"
        "try:\n"
        "    ops._shell_direct = ops._shell_by_offset = {fake}\n"
        "    ops.shell_body(body_name='Stub', wall_mm=2.0, open_face='top')\n"
        "finally:\n"
        "    ops._shell_direct, ops._shell_by_offset = _real")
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
why = refused("ops.fillet_edges(body_name='Box', radius_mm=1.0, "
              "where='outer_vertical')")
check("base loop first, then corners, is refused with the order to use",
      "vertical corners have to be done FIRST" in why, why)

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
check("a diameter wider than the body is refused before anything is swept",
      "never wider than" in refused(
          "ops.sweep_handle(body_name='Mug', attach_dia_mm=120.0, "
          "wall_mm=3.5, top_z_mm=85.0, bottom_z_mm=18.0, "
          "clear_depth_mm=30.0, section_dia_mm=11.0)"))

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

raise SystemExit(report(min_checks=135))
