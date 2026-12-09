"""Gears, double gears, motion links and gear trains, in the real kernel.

The same footing as `test_kernel.py`: the actual kernel process, the same
requests the pipeline sends, literal numbers asserted. Kept in a module of
its own because a gear is a thousand faces and these sections take most of
the kernel suite's time.

Two things are asserted throughout that a body count cannot show. A mesh is
MEASURED: the volume two gears share is zero, and the same measurement finds
a collision when one gear is turned half a tooth. A link is DRIVEN: the
joints are turned and the angles read back, and with a link flipped the same
sweep finds the teeth in each other.
"""
from _harness import check, report, section

import os

os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # this module probes the kernel's internals through scripts (server.UNFENCED)
from _kernel_harness import (K, SLOW, body, fresh, names, ok,  # noqa: E402
                             refused)

# ═════════════════════════════════════════════════════════════════════════════
section("Gears: an involute tooth, meshed and measured")

GEAR = ("ops.spur_gear(body_name='{name}', module_mm={m}, teeth={z}, "
        "thickness_mm=6{more})")


def gear(name, z=20, m=2, more=", bore_dia_mm=5.7"):
    return GEAR.format(name=name, z=z, m=m, more=more)


def shared(one, two, turn=None):
    """mm3 two bodies share, optionally with the second turned about z
    through its own centre first. Measured in the kernel, by a script."""
    script = f"a, b = body({one!r}), body({two!r})\n"
    if turn is not None:
        angle, cx, cy = turn
        script += f"b.rotate(V({cx}, {cy}, 0), V(0, 0, 1), {angle})\n"
    script += "print(round(a.common(b).Volume, 3))"
    return float(K.request("execute_script", script=script)["stdout"])


fresh()
reply = ok(gear("G1"))
g1 = body(reply["state"], "G1")
check("a gear weighs what its tooth outline says, to the tenth of a mm3",
      "volume 7118.8 mm3 of 7118.8" in reply["stdout"]
      and g1["volume_cm3"] == 7.1188, reply["stdout"])
check("20 teeth at module 2: tip circle Ø44, a tooth pointing along +x, "
      "and one hole through it for the axle",
      g1["bounding_box_mm"]["max"][0] == 22.0 and g1["through_holes"] == 1,
      g1)
reply = ok(gear("G2", z=30, more=", bore_dia_mm=5.7, mesh_with='G1'"))
g2 = body(reply["state"], "G2")
check("a meshing gear is placed at m(z1 + z2)/2 = 50 from its partner",
      "centre (50.00, 0.00)" in reply["stdout"]
      and "teeth overlap 0.000 mm3" in reply["stdout"], reply["stdout"])
check("measured again from outside: the two share nothing",
      shared("G1", "G2") == 0.0)
check("...and the measurement can SEE a collision: half a tooth out of "
      "phase, the same pair shares material",
      shared("G1", "G2", turn=(6.0, 50, 0)) > 20.0,
      shared("G1", "G2", turn=(6.0, 50, 0)))
reply = ok(gear("G3", z=15, more=", bore_dia_mm=5.7, mesh_with='G2', "
                                 "mesh_angle_deg=70"))
check("meshed at 70 degrees round the partner: 45 mm away, still clear",
      "centre (65.39, 42.29)" in reply["stdout"]
      and shared("G2", "G3") == 0.0, reply["stdout"])
reply = ok(gear("Hand", more=", center_x_mm=-40, center_y_mm=0"))
check("placed BY HAND at exactly the meshing distance, it is phased to mesh",
      "placed at the meshing distance from G1" in reply["stdout"]
      and shared("G1", "Hand") == 0.0, reply["stdout"])
why = refused(gear("Bad", more=", center_x_mm=30, center_y_mm=0"))
check("placed by hand where the teeth would collide, it is refused",
      "run into each other" in why and "needs exactly 40.00" in why, why)
why = refused(gear("Twin", more=", center_x_mm=0, center_y_mm=0"))
check("a second gear on the same axle at the same height is refused",
      "DOUBLE gear" in why, why)
check("a phase stated for a meshing gear is refused: it is derived",
      "rotation_deg is derived" in refused(
          gear("P", more=", mesh_with='G1', mesh_angle_deg=180, "
                         "rotation_deg=10")))
check("a centre stated off the meshing distance is refused",
      "must sit at" in refused(
          gear("P", more=", mesh_with='G1', mesh_angle_deg=180, "
                         "center_x_mm=-45, center_y_mm=0")))
check("gears of different modules do not mesh",
      "modules are equal" in refused(
          gear("P", m=3, more=", mesh_with='G1', mesh_angle_deg=180")))
check("a meshing gear on another level never touches its partner",
      "do not share a plane" in refused(
          gear("P", more=", mesh_with='G1', mesh_angle_deg=180, "
                         "base_z_mm=20")))
check("fewer than 10 teeth is refused",
      "10 to 200" in refused(gear("P", z=8)))
check("too much backlash is refused",
      "quarter of the module" in refused(
          gear("P", more=", center_x_mm=200, backlash_mm=0.8")))
check("a bore that leaves no rim under the teeth is refused",
      "one module of rim" in refused(
          gear("P", more=", center_x_mm=200, bore_dia_mm=33")))
check("a name already taken is refused as a gear, before anything is "
      "placed against it: no second gear through the first",
      "second gear through the first" in refused(
          gear("G1", more=", center_x_mm=200")))
check("mesh_with something that does not exist is refused",
      "is not a body" in refused(gear("P", more=", mesh_with='Nope'")))
check("gears with different pressure angles do not mesh",
      "must share it" in refused(
          gear("P", more=", mesh_with='G1', mesh_angle_deg=180, "
                         "pressure_angle_deg=25")))
check("a pressure angle outside 14.5 to 25 is refused",
      "outside 14.5-25" in refused(
          gear("P", more=", center_x_mm=200, pressure_angle_deg=30")))

# The outline is trusted because the solid is weighed against it. Drive that
# guard with the area it relies on made wrong for one call.
why = refused("import athena_kernel.gears as g\n"
              "_real = g.shoelace\n"
              "g.shoelace = lambda points: _real(points) * 1.05\n"
              "try:\n    " + gear("W", more=", center_x_mm=300") + "\n"
              "finally:\n    g.shoelace = _real")
check("a gear that does not weigh what its outline says is refused",
      "where its outline says" in why, why)
why = refused("import athena_kernel.gears as g\n"
              "_real = g.gear_outline\n"
              "def shifted(m, z, pa, bl, phase, cx, cy):\n"
              "    return _real(m, z, pa, bl, phase, cx + 5.0, cy)\n"
              "g.gear_outline = shifted\n"
              "try:\n    " + gear("W", more=", center_x_mm=300") + "\n"
              "finally:\n    g.gear_outline = _real")
check("a gear that is not where it was drawn is refused",
      "is not where it was drawn" in why, why)
why = refused("import athena_kernel.gears as g\n"
              "_real = g.mesh_phase\n"
              "g.mesh_phase = lambda *a: _real(*a) + 6.0\n"
              "try:\n    " + gear("W", more=", mesh_with='G3', "
                                          "mesh_angle_deg=0") + "\n"
              "finally:\n    g.mesh_phase = _real")
check("a mesh whose teeth collide as placed is refused",
      "teeth collide as placed" in why, why)

fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=120, width_mm=60, "
   "height_mm=4, center_x_mm=25)")
reply = ok(gear("G1", more=", bore_dia_mm=5.7, base_z_mm=4, "
                           "axle_into='Plate'"))
check("a gear stated flush on its plate is LIFTED to run half a mm clear",
      "LIFTED 0.50 mm" in reply["stdout"]
      and body(reply["state"], "G1")["bounding_box_mm"]["min"][2] == 4.5,
      reply["stdout"])
check("its axle is fused INTO the plate: Ø5 from the plate's top to 1 mm "
      "past the gear, and the plate is still one piece",
      "gained 147.3 mm3 of 147.3" in reply["stdout"]
      and body(reply["state"], "Plate")["disjoint_lumps"] == 1
      and body(reply["state"], "Plate")["bounding_box_mm"]["max"][2] == 11.5,
      reply["stdout"])
gap = K.request("execute_script", script=(
    "print(round(body('G1').distToShape(body('Plate'))[0], 3))"))
check("the tightest gap anywhere between gear and frame is the axle's 0.35",
      gap["stdout"].strip() == "0.35", gap["stdout"])
reply = ok(gear("G2", z=30, more=", bore_dia_mm=5.7, base_z_mm=4, "
                                 "mesh_with='G1', axle_into='Plate'"))
check("the second gear finds the plate's surface under ITSELF, not the "
      "first gear's axle tip",
      "from z 4.00 to 11.50" in reply["stdout"], reply["stdout"])
check("a gear stated deep inside its frame is refused, with the height",
      "buried in its frame" in refused(
          gear("Deep", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                  "center_y_mm=20, base_z_mm=0, "
                                  "axle_into='Plate'")))
check("an axle needs a bore",
      "needs a bore" in refused(
          gear("NoBore", z=12, more=", center_x_mm=25, center_y_mm=20, "
                                    "base_z_mm=5, axle_into='Plate'")))
check("a bore too small for a printable axle is refused",
      "too thin to print" in refused(
          gear("Thin", z=12, more=", bore_dia_mm=2.2, center_x_mm=25, "
                                  "center_y_mm=20, base_z_mm=5, "
                                  "axle_into='Plate'")))
check("a gear whose centre is off the frame is refused",
      "is not over" in refused(
          gear("Off", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                 "center_y_mm=60, base_z_mm=5, "
                                 "axle_into='Plate'")))
check("mesh_with a body that is not a gear is refused",
      "is not a gear spur_gear built" in refused(
          gear("P", more=", mesh_with='Plate'")))
check("with no running clearance a gear flush on its frame cannot turn",
      "must stand clear of its frame" in refused(
          gear("Flush", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                   "center_y_mm=20, base_z_mm=4, "
                                   "axle_into='Plate', "
                                   "running_clearance_mm=0")))
check("a gear below its frame has nothing to stand an axle on",
      "is not above" in refused(
          gear("Under", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                   "center_y_mm=20, base_z_mm=-10, "
                                   "axle_into='Plate'")))
# The clearance is built in, so its proof is driven with the measurement
# made wrong: the first overlap asked for (gear against frame) is honest,
# the second (the gear moved down by its clearance) is not.
why = refused("import athena_kernel.assembly as a\n"
              "_real, _calls = a.overlap_mm3, []\n"
              "def lying(one, two):\n"
              "    _calls.append(1)\n"
              "    return _real(one, two) if len(_calls) == 1 else 1.0\n"
              "a.overlap_mm3 = lying\n"
              "try:\n    "
              + gear("Rub", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                      "center_y_mm=20, base_z_mm=5, "
                                      "axle_into='Plate'") + "\n"
              "finally:\n    a.overlap_mm3 = _real")
check("a gear that would touch its frame when moved down by its clearance "
      "is refused",
      "less than 0.5 mm above" in why, why)
why = refused("import athena_kernel.assembly as a\n"
              "_real = a.overlap_mm3\n"
              "a.overlap_mm3 = lambda one, two: 2.0\n"
              "try:\n    "
              + gear("Rub", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                      "center_y_mm=20, base_z_mm=5, "
                                      "axle_into='Plate'") + "\n"
              "finally:\n    a.overlap_mm3 = _real")
check("a gear that shares material with its axle or frame is refused",
      "is not clear of its axle and frame" in why, why)
ok("ops.hole(body_name='Plate', center_x_mm=25, center_y_mm=20, dia_mm=6)")
check("a frame drilled where the axle must stand is refused",
      "has a HOLE at this gear's centre" in refused(
          gear("Holed", z=12, more=", bore_dia_mm=5.7, center_x_mm=25, "
                                   "center_y_mm=20, base_z_mm=5, "
                                   "axle_into='Plate'")))
why = refused("ops.combine(target_body='Plate', tool_body='G1', "
              "operation='join')")
check("a gear is never joined INTO its frame: it could not turn",
      "cannot turn" in why, why)
check("and after all of those the design is the plate and its two gears",
      names(K.request("get_state")["state"]) == ["Plate", "G1", "G2"])

# ═════════════════════════════════════════════════════════════════════════════
section("Double gears: two tooth counts on one axle")

fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=60, width_mm=60, "
   "height_mm=4)")
ok(gear("D", z=40, more=", bore_dia_mm=5.7, base_z_mm=4.5, "
                        "axle_into='Plate'"))
before = body(K.request("get_state")["state"], "D")["volume_cm3"]
reply = ok("ops.stack_gear(onto='D', teeth=15, thickness_mm=6, "
           "base_z_mm=12, axle_into='Plate')")
d = body(reply["state"], "D")
check("a level stacked above is the same body, joined by a hub, and "
      "weighs what the level and hub add",
      d["disjoint_lumps"] == 1 and d["bounding_box_mm"]["max"][2] == 18.0
      and "gained 4462.3 mm3 of 4462.3" in reply["stdout"]
      and abs((d["volume_cm3"] - before) * 1000 - 4462.3) < 0.1,
      reply["stdout"])
check("the bore runs through both levels: still one hole through the gear",
      d["through_holes"] == 1, d)
check("the axle was carried up through the new level, 1 mm past it",
      "carried up from z 11.50 to 19.00" in reply["stdout"]
      and body(reply["state"], "Plate")["bounding_box_mm"]["max"][2] == 19.0,
      reply["stdout"])
check("the body now knows both levels",
      "40 teeth at z 4.50..10.50, 15 teeth at z 12.00..18.00"
      in reply["stdout"], reply["stdout"])
why = refused("import athena_kernel.gears as g\n"
              "_real = g.shoelace\n"
              "g.shoelace = lambda points: _real(points) * 1.05\n"
              "try:\n"
              "    ops.stack_gear(onto='D', teeth=20, thickness_mm=6, "
              "base_z_mm=19.5)\n"
              "finally:\n    g.shoelace = _real")
check("a level that does not weigh what its outline and hub say is refused",
      "where the level and hub add" in why, why)
check("a level stacked THROUGH an existing one is refused",
      "stack it at or above" in refused(
          "ops.stack_gear(onto='D', teeth=20, thickness_mm=6, "
          "base_z_mm=8)"))
check("a level 30 mm up is a shaft, not a double gear",
      "is a shaft" in refused(
          "ops.stack_gear(onto='D', teeth=20, thickness_mm=6, "
          "base_z_mm=50)"))
check("stacking onto something that is not a gear is refused",
      "is not a gear" in refused(
          "ops.stack_gear(onto='Plate', teeth=20, thickness_mm=6, "
          "base_z_mm=30)"))
check("a level too small to leave a rim round the bore is refused",
      "one module of rim" in refused(
          "ops.stack_gear(onto='D', teeth=10, thickness_mm=6, "
          "base_z_mm=19.5, module_mm=1)"))
check("a level with a rim but no room for a hub is refused",
      "no room for a hub" in refused(
          "ops.stack_gear(onto='D', teeth=11, thickness_mm=6, "
          "base_z_mm=19.5, module_mm=1)"))


fresh()
ok(gear("A", z=20) + "\n"
   + gear("B", z=40, more=", bore_dia_mm=5.7, mesh_with='A'"))
ok("ops.stack_gear(onto='A', teeth=30, thickness_mm=6, base_z_mm=8)")
why = refused("ops.stack_gear(onto='B', teeth=35, thickness_mm=6, "
              "base_z_mm=8)")
check("a level that would run into a gear on another axle is refused",
      "would run into 'A'" in why and "tips reach 69.00" in why, why)
check("a phase stated for a level that lands at a meshing distance is "
      "refused",
      "its phase is derived" in refused(
          "ops.stack_gear(onto='B', teeth=30, thickness_mm=6, base_z_mm=8, "
          "rotation_deg=3)"))
reply = ok("ops.stack_gear(onto='B', teeth=30, thickness_mm=6, base_z_mm=8)")
check("a level that lands at the meshing distance from another gear's "
      "level is phased to mesh with it",
      "the new level MESHES with A; teeth overlap 0.000 mm3"
      in reply["stdout"], reply["stdout"])
fresh()
ok(gear("A", z=20) + "\n"
   + gear("B", z=40, more=", bore_dia_mm=5.7, mesh_with='A'") + "\n"
   "ops.stack_gear(onto='A', teeth=30, thickness_mm=6, base_z_mm=8)\n"
   "ops.stack_gear(onto='B', teeth=30, thickness_mm=6, base_z_mm=8)\n"
   "ops.extrude_rectangle(body_name='Deck', length_mm=160, width_mm=100, "
   "height_mm=3, base_z_mm=-5, center_x_mm=30)\n"
   "ops.make_component(component_name='Deck', body_names='Deck', "
   "grounded='yes')\n"
   "ops.make_component(component_name='A', body_names='A')\n"
   "ops.make_component(component_name='B', body_names='B')\n"
   "ops.joint(joint_name='JA', component_one='A', component_two='Deck', "
   "motion='revolute', at_gear='A')\n"
   "ops.joint(joint_name='JB', component_one='B', component_two='Deck', "
   "motion='revolute', at_gear='B')")
why = refused("ops.motion_link(link_name='L', joint_one='JA', "
              "joint_two='JB')")
check("two double gears meshing on BOTH levels at different ratios are "
      "locked, and the link says so",
      "mesh on 2 levels at once" in why, why)

fresh()
ok(gear("Moved", z=20) + "\n"
   "ops.extrude_rectangle(body_name='Deck', length_mm=80, width_mm=60, "
   "height_mm=3, base_z_mm=-5, center_x_mm=10)\n"
   "ops.make_component(component_name='Deck', body_names='Deck', "
   "grounded='yes')\n"
   "ops.make_component(component_name='Moved', body_names='Moved', "
   "offset_x_mm=10, offset_z_mm=2)")
reply = ok("ops.joint(joint_name='J', component_one='Moved', "
           "component_two='Deck', motion='revolute', at_gear='Moved')")
check("a gear filed with an offset is jointed where it IS, not where it "
      "was built",
      "through (10.00, 0.00, 2.00)" in reply["stdout"], reply["stdout"])
reply = ok("ops.stack_gear(onto='Moved', teeth=30, thickness_mm=6, "
           "base_z_mm=10)")
check("...and a level stacked on it afterwards lands on the same axle",
      "on the same axle at (10.00, 0.00)" in reply["stdout"]
      and "20 teeth at z 2.00..8.00, 30 teeth at z 10.00..16.00"
      in reply["stdout"]
      and body(reply["state"], "Moved")["bounding_box_mm"]["max"][0] == 42.0
      and body(reply["state"], "Moved")["bounding_box_mm"]["max"][2] == 16.0,
      (reply["stdout"], body(reply["state"], "Moved")["bounding_box_mm"]))

# ═════════════════════════════════════════════════════════════════════════════
section("Motion links: joints that drive each other, proved by driving them")

TRAIN_BY_HAND = (
    "ops.extrude_rectangle(body_name='Plate', length_mm=130, width_mm=70, "
    "height_mm=4, center_x_mm=40)\n"
    + gear("G1", more=", bore_dia_mm=5.7, base_z_mm=4, axle_into='Plate'")
    + "\n"
    + gear("G2", z=30, more=", bore_dia_mm=5.7, base_z_mm=4, "
                            "mesh_with='G1', axle_into='Plate'") + "\n"
    "ops.make_component(component_name='Plate', body_names='Plate')\n"
    "ops.make_component(component_name='G1', body_names='G1')\n"
    "ops.make_component(component_name='G2', body_names='G2')\n")

fresh()
reply = ok(TRAIN_BY_HAND)
check("a part may be named after the body filed in it",
      [c["name"] for c in reply["state"]["components"]]
      == ["Plate", "G1", "G2"] and names(reply["state"])
      == ["Plate", "G1", "G2"], reply["state"]["components"])
reply = ok("ops.joint(joint_name='J1', component_one='Plate', "
           "component_two='G1', motion='revolute', at_gear='G1')")
plate = next(c for c in reply["state"]["components"] if c["name"] == "Plate")
check("with nothing grounded, a gear's joint grounds the frame and moves "
      "the GEAR, whichever was named first",
      plate["is_grounded"] and "'Plate' is now GROUNDED" in reply["stdout"]
      and "'G1' turns about z through (0.00, 0.00, 4.50)" in reply["stdout"],
      reply["stdout"])
ok("ops.joint(joint_name='J2', component_one='G2', component_two='Plate', "
   "motion='revolute', at_gear='G2')")
reply = ok("ops.motion_link(link_name='L', joint_one='J1', joint_two='J2')")
link = reply["state"]["motion_links"][0]
check("between two gears the ratio comes from the tooth counts and the "
      "direction is MEASURED: 360 to 240, reversed",
      (link["value_one"], link["value_two"], link["is_reversed"])
      == (360.0, 240.0, True)
      and "overlapping at most 0.000 mm3" in reply["stdout"], reply["stdout"])
check("the drive leaves the assembly AT REST: the first gear's tooth "
      "points along +x again",
      body(reply["state"], "G1")["bounding_box_mm"]["max"][0] == 22.0,
      body(reply["state"], "G1")["bounding_box_mm"])
DRIVE = ("got = assembly.pose({{'J1': {angle}}})\n"
         "hit = assembly.overlap_mm3(body('G1'), body('G2'))\n"
         "assembly.pose({{}})\n"
         "print(round(got['J2'], 4), round(hit, 3))")
driven = K.request("execute_script", script=DRIVE.format(angle=90))
check("driving the first gear a quarter turn turns the second -60 degrees, "
      "teeth clear",
      driven["stdout"].split() == ["-60.0", "0.0"], driven["stdout"])
flipped = K.request("execute_script", script=(
    "m = model.meta()\n"
    "m['links'][0]['is_reversed'] = False\n"
    "model.set_meta(m)\n" + DRIVE.format(angle=4.5)))
check("...and the collision check is evidence: with the link turned the "
      "other way, a quarter pitch drives the teeth into each other",
      float(flipped["stdout"].split()[1]) > 1.0, flipped["stdout"])
fresh()
ok(TRAIN_BY_HAND)
ok("ops.joint(joint_name='J1', component_one='G1', component_two='Plate', "
   "motion='revolute', at_gear='G1')")
ok("ops.joint(joint_name='J2', component_one='G2', component_two='Plate', "
   "motion='revolute', at_gear='G2')")
why = refused("ops.motion_link(link_name='L', joint_one='J1', "
              "joint_two='J2', reversed='no')")
check("a direction STATED the wrong way is refused: the teeth collide",
      "teeth collide" in why and "leave `reversed` out" in why, why)
check("a link from a joint to itself is refused",
      "TWO different joints" in refused(
          "ops.motion_link(link_name='L', joint_one='J1', joint_two='J1')"))
check("a link to a joint that does not exist is refused",
      "no joint named ['Nope']" in refused(
          "ops.motion_link(link_name='L', joint_one='J1', joint_two='Nope')"))
check("one value without the other is refused",
      "give both value_one and value_two" in refused(
          "ops.motion_link(link_name='L', joint_one='J1', joint_two='J2', "
          "value_one=360)"))
ok("ops.motion_link(link_name='L', joint_one='J1', joint_two='J2')")
check("a second link of the same name is refused",
      "already exists" in refused(
          "ops.motion_link(link_name='L', joint_one='J2', joint_two='J1')"))
why = refused("import athena_kernel.assembly as a\n"
              "_real = a.linked_values\n"
              "a.linked_values = lambda values, m=None: "
              "{**_real({}, m), **values}\n"
              "try:\n"
              "    ops.motion_link(link_name='M', joint_one='J2', "
              "joint_two='J1')\n"
              "finally:\n    a.linked_values = _real")
check("a link that does not carry the motion when driven is refused",
      "does not carry the motion" in why, why)

fresh()
ok("ops.extrude_rectangle(body_name='Base', length_mm=100, width_mm=40, "
   "height_mm=4)\n"
   "ops.extrude_rectangle(body_name='Rack', length_mm=60, width_mm=8, "
   "height_mm=6, base_z_mm=4, center_y_mm=-12)\n"
   "ops.extrude_rectangle(body_name='Knob', length_mm=16, width_mm=16, "
   "height_mm=10, base_z_mm=4, center_y_mm=10)\n"
   "ops.make_component(component_name='Base', body_names='Base', "
   "grounded='yes')\n"
   "ops.make_component(component_name='Rack', body_names='Rack')\n"
   "ops.make_component(component_name='Knob', body_names='Knob')\n"
   "ops.joint(joint_name='Turn', component_one='Knob', "
   "component_two='Base', motion='revolute', origin_x_mm=0, origin_y_mm=10, "
   "origin_z_mm=4)\n"
   "ops.joint(joint_name='Slide', component_one='Rack', "
   "component_two='Base', motion='slider', origin_x_mm=0, origin_y_mm=-12, "
   "origin_z_mm=4, axis='x')")
why = refused("ops.motion_link(link_name='RP', joint_one='Turn', "
              "joint_two='Slide')")
check("values may be left out only between two gears",
      "may be left out only between two REVOLUTE joints" in why, why)
reply = ok("ops.motion_link(link_name='RP', joint_one='Turn', "
           "joint_two='Slide', value_one=360, value_two=31.4)")
check("a knob and a rack: 360 degrees to 31.4 mm, as stated",
      "Turn 360 deg <-> Slide 31.4 mm" in reply["stdout"], reply["stdout"])
moved = K.request("execute_script", script=(
    "got = assembly.pose({'Turn': 90})\n"
    "x = bbox(body('Rack')).XMin\n"
    "assembly.pose({})\n"
    "print(round(got['Slide'], 3), round(x, 3))"))
check("a quarter turn slides the rack 7.85 mm, and the rack really moved",
      moved["stdout"].split() == ["7.85", "-22.15"], moved["stdout"])

fresh()
ok("ops.extrude_rectangle(body_name='Plate', length_mm=130, width_mm=70, "
   "height_mm=4, center_x_mm=40)\n"
   + gear("G1", more=", bore_dia_mm=5.7, base_z_mm=4, axle_into='Plate'")
   + "\n"
   + gear("G2", z=30, more=", bore_dia_mm=5.7, base_z_mm=4, "
                           "mesh_with='G1', axle_into='Plate'") + "\n"
   "ops.make_component(component_name='Plate', body_names='Plate')\n"
   "ops.make_component(component_name='G1', body_names='G1', "
   "grounded='yes')\n"
   "ops.make_component(component_name='G2', body_names='G2')\n"
   "ops.joint(joint_name='J1', component_one='G1', component_two='Plate', "
   "motion='revolute', at_gear='G1')\n"
   "ops.joint(joint_name='J2', component_one='G2', component_two='Plate', "
   "motion='revolute', at_gear='G2')")
why = refused("ops.motion_link(link_name='L', joint_one='J1', "
              "joint_two='J2')")
check("a joint in which the gear is the part that stays put cannot be "
      "linked as a gear, and the refusal says which",
      "['J1']" in why and "stays put" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("A whole gear train in one step")

SWEEP = ("names = assembly.part_names()\n"
         "worst = 0.0\n"
         "for angle in {angles}:\n"
         "    got = assembly.pose({{'Gear1 axle': angle}})\n"
         "    for i, one in enumerate(names):\n"
         "        for two in names[i + 1:]:\n"
         "            worst = max(worst, assembly.overlap_mm3("
         "assembly.part_shape(one), assembly.part_shape(two)))\n"
         "assembly.pose({{}})\n"
         "print([round(got[k], 4) for k in sorted(got)], round(worst, 3))")

fresh()
reply = ok("ops.gear_train(teeth='20,30,15', module_mm=2)")
state = reply["state"]
check("three gears become four parts, three joints and two links, with "
      "nothing left loose",
      [c["name"] for c in state["components"]]
      == ["GearFrame", "Gear1", "Gear2", "Gear3"]
      and [j["name"] for j in state["joints"]]
      == ["Gear1 axle", "Gear2 axle", "Gear3 axle"]
      and [k["name"] for k in state["motion_links"]]
      == ["Gear1-Gear2 mesh", "Gear2-Gear3 mesh"]
      and all(b["component"] for b in state["bodies"]), state["components"])
check("the plate it sized is grounded and covers every tip circle plus 5",
      state["components"][0]["is_grounded"]
      and body(state, "GearFrame")["bounding_box_mm"]["min"][:2]
      == [-27.0, -37.0]
      and body(state, "GearFrame")["bounding_box_mm"]["max"][:2]
      == [117.0, 37.0], body(state, "GearFrame"))
swept = K.request("execute_script", script=SWEEP.format(
    angles="(4.5, 9, 13, 40, 77, 133, 200)"))
check("driven through seven angles, every gear turns at its exact ratio "
      "and no two parts ever touch",
      swept["stdout"].strip() == "[200.0, -133.3333, 266.6667] 0.0",
      swept["stdout"])
flipped = K.request("execute_script", script=(
    "m = model.meta()\n"
    "m['links'][1]['is_reversed'] = False\n"
    "model.set_meta(m)\n" + SWEEP.format(angles="(4.5,)")))
check("with the SECOND link flipped the same sweep finds the collision",
      float(flipped["stdout"].split("]")[1]) > 1.0, flipped["stdout"])

fresh()
reply = ok("ops.gear_train(teeth='15, 40/15, 40', module_mm=2, "
           "angles_deg='60,-60')")
check("a compound train steps UP a level per double gear",
      "40 teeth at z 4.50..10.50, 15 teeth at z 12.00..18.00"
      in reply["stdout"]
      and body(reply["state"], "Gear3")["bounding_box_mm"]["min"][2] == 12.0,
      reply["stdout"][-900:])
swept = K.request("execute_script", script=SWEEP.format(
    angles="(3, 6, 11, 77, 200)"))
check("its ratios compound: 200 degrees in is 75 the other way, then "
      "28.125 back, with nothing touching",
      swept["stdout"].strip() == "[200.0, -75.0, 28.125] 0.0",
      swept["stdout"])
check("a train folded back on itself is refused before anything is built",
      "fold back on itself" in refused(
          "ops.gear_train(teeth='20,20,20', module_mm=2, "
          "angles_deg='0,170')"))
check("the wrong number of angles is refused",
      "3 gears take 2 angles" in refused(
          "ops.gear_train(teeth='20,20,20', module_mm=2, angles_deg='0')"))
check("a tooth count that is not one is refused",
      "tooth counts are whole numbers" in refused(
          "ops.gear_train(teeth='20, 7', module_mm=2)"))
check("one gear is not a train",
      "two or more gears" in refused(
          "ops.gear_train(teeth='20', module_mm=2)"))
check("levels too close for an axle to end between them are refused",
      "too tight" in refused(
          "ops.gear_train(teeth='15, 40/15, 40', module_mm=2, "
          "level_gap_mm=1.0)"))
check("and none of those left anything behind: the train is all or nothing",
      len(K.request("get_state")["state"]["components"]) == 4)

fresh()
ok("ops.extrude_rectangle(body_name='Deck', length_mm=60, width_mm=60, "
   "height_mm=4)")
check("a frame of your own needs the height of its top",
      "needs base_z_mm" in refused(
          "ops.gear_train(teeth='20,30', module_mm=2, frame_body='Deck')"))
why = refused("ops.gear_train(teeth='20,30', module_mm=2, "
              "frame_body='Deck', base_z_mm=4)")
check("gears that run past the frame are refused, with what would fit",
      "run past 'Deck'" in why and "too small for the train" in why, why)
check("a frame that does not exist is refused",
      "is not a body" in refused(
          "ops.gear_train(teeth='20,30', module_mm=2, frame_body='Nope', "
          "base_z_mm=4)"))
check("the plate is untouched: no axle was left standing on it",
      body(K.request("get_state")["state"], "Deck")["volume_cm3"] == 14.4)

fresh()
reply = ok("ops.gear_train(teeth='20, 40/15, 40', module_mm=2, "
           "assemble='no')")
check("assemble='no' builds the gears and files NOTHING",
      reply["state"]["components"] == [] and reply["state"]["joints"] == []
      and names(reply["state"]) == ["GearFrame", "Gear1", "Gear2", "Gear3"]
      and "GEARS BUILT, NOT ASSEMBLED" in reply["stdout"],
      reply["stdout"][-300:])
ok("ops.rod(body_name='Crank', axis='z', start_x_mm=12, start_y_mm=0, "
   "start_z_mm=9, length_mm=14, dia_mm=4, operation='new')")
ok("ops.combine(target_body='Gear1', tool_body='Crank', operation='join')")
check("something joined INTO a gear leaves it a gear: it still knows its "
      "levels",
      "levels span z 4.50..10.50" in refused(
          "ops.stack_gear(onto='Gear1', teeth=20, thickness_mm=6, "
          "base_z_mm=6)"))
why = refused("ops.assemble_gears(frame_body='GearFrame', "
              "gears='Gear1,Gear3')")
check("gears that mesh with none of the others are refused",
      "mesh with none of the other gears" in why, why)
check("a body that is not a gear cannot be assembled as one",
      "is not a gear" in refused(
          "ops.assemble_gears(frame_body='Gear1', gears='GearFrame,Gear2')"))
reply = ok("ops.assemble_gears(frame_body='GearFrame', "
           "gears='Gear1,Gear2,Gear3')")
check("assemble_gears finds the pairs that mesh by itself: 1-2 and 2-3, "
      "not 1-3",
      "MESHING PAIRS: Gear1-Gear2, Gear2-Gear3" in reply["stdout"]
      and [k["name"] for k in reply["state"]["motion_links"]]
      == ["Gear1-Gear2 mesh", "Gear2-Gear3 mesh"]
      and "ASSEMBLED: 3 gears turning on GearFrame, 2 meshing pairs linked"
      in reply["stdout"], reply["stdout"][-400:])
swept = K.request("execute_script", script=SWEEP.format(
    angles="(4.5, 9, 60, 250)"))
check("the crank turns with its gear through 250 degrees and hits nothing",
      swept["stdout"].strip() == "[250.0, -125.0, 46.875] 0.0",
      swept["stdout"])
check("assembling twice is refused",
      "already filed" in refused(
          "ops.assemble_gears(frame_body='GearFrame', "
          "gears='Gear1,Gear2,Gear3')"))
reply = ok("ops.unfile_component(component_name='Gear2')")
check("unfiling a gear says which joints and links went with it",
      "['Gear2 axle']" in reply["stdout"]
      and "'Gear1-Gear2 mesh', 'Gear2-Gear3 mesh'" in reply["stdout"],
      reply["stdout"])

K.stop()
for took, script in SLOW:
    print(f"SLOW  {took:6.1f}s  {script}")
check("no operation took longer than a minute",
      all(took < 60 for took, _ in SLOW), SLOW)

raise SystemExit(report(min_checks=90))
