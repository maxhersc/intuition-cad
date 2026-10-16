"""Which action of the recipe made a picked face (face_origin.py, CANVAS.md).

The descriptors below are the kernel's own, copied from a real run of the part
`tests/test_kernel_faces.py` builds (an 80 x 40 x 10 block with R4 corners, two
Ø8 holes in ONE `hole` action, a pocket, a cut opening), so a matcher that only
works on numbers someone typed in by hand cannot pass. The real kernel is driven
in test_kernel_faces.py; this module needs none.

The cases that can fail:
  * the two holes agree on everything but position, and are ONE action;
  * a face a later action has changed is claimed by nothing, never by a guess;
  * two actions that could have made a face are reported as such;
  * a slot written as an expression of the plan's parameters is still read.
"""
from _harness import check, report, section

import face_origin as fo

BODY = "P"
RECIPE = [
    {"action": "extrude_rectangle", "plan_step": 1,
     "args": {"body_name": BODY, "length_mm": 80, "width_mm": 40, "height_mm": 10,
              "corner_r_mm": 4}},
    {"action": "hole", "plan_step": 2,
     "args": {"body_name": BODY, "center_x_mm": -25, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}},
    {"action": "cut_pocket", "plan_step": 3,
     "args": {"body_name": BODY, "center_x_mm": 0, "center_y_mm": 10, "length_mm": 20,
              "width_mm": 10, "depth_mm": 4}},
    {"action": "extrude_rectangle", "plan_step": 4,
     "args": {"body_name": BODY, "length_mm": 10, "width_mm": 6, "height_mm": 20,
              "center_y_mm": -10, "operation": "cut", "base_z_mm": -5}},
]


def face(kind, bbox, **kw):
    return {"body": BODY, "index": 0, "kind": kind, "bbox_mm": bbox, **kw}


HOLE_L = face("cylinder", [-29, -4, 0, -21, 4, 10], radius_mm=4.0, concave=True,
              axis=[0, 0, 1], axis_point_mm=[-25, 0, -1], centroid_mm=[-25, 0, 5])
HOLE_R = face("cylinder", [21, -4, 0, 29, 4, 10], radius_mm=4.0, concave=True,
              axis=[0, 0, 1], axis_point_mm=[25, 0, -1], centroid_mm=[25, 0, 5])
TOP = face("plane", [-40, -20, 10, 40, 20, 10], normal=[0, 0, 1])
BOTTOM = face("plane", [-40, -20, 0, 40, 20, 0], normal=[0, 0, -1])
SIDE_X = face("plane", [40, -16, 0, 40, 16, 10], normal=[1, 0, 0])
CORNER = face("cylinder", [36, 16, 0, 40, 20, 10], radius_mm=4.0, concave=False,
              axis=[0, 0, 1], axis_point_mm=[36, 16, 0])
FLOOR = face("plane", [-10, 5, 6, 10, 15, 6], normal=[0, 0, 1])
WALL = face("plane", [-10, 5, 6, -10, 15, 10], normal=[1, 0, 0])
CUT_WALL = face("plane", [-5, -13, 0, 5, -13, 10], normal=[0, 1, 0])


def who(f, recipe=RECIPE, params=None):
    return [(o.entry, o.action) for o in fo.origins(recipe, f, params)]


section("each face of a part is claimed by the action that made it")
check("the left hole is action 2", who(HOLE_L) == [(2, "hole")], who(HOLE_L))
check("the right hole is action 2 as well", who(HOLE_R) == [(2, "hole")])
check("the block's top, bottom and a side are action 1",
      who(TOP) == who(BOTTOM) == who(SIDE_X) == [(1, "extrude_rectangle")])
check("a rounded corner is action 1", who(CORNER) == [(1, "extrude_rectangle")])
check("a pocket's floor and wall are action 3", who(FLOOR) == who(WALL) == [(3, "cut_pocket")])
check("the wall of an opening cut with a block is action 4",
      who(CUT_WALL) == [(4, "extrude_rectangle")], who(CUT_WALL))

section("THE SYMMETRIC CASE: two holes, one action")
left, right = fo.made_by(RECIPE, HOLE_L), fo.made_by(RECIPE, HOLE_R)
check("both holes are made by the same entry", left.entry == right.entry == 2)
check("they are told apart by which centre each is",
      (left.nth, right.nth) == (1, 2) and left.of == right.of == 2)
check("each says what the OTHER is, so the lead knows the action made two",
      "(25, 0)" in left.others[0] and "(-25, 0)" in right.others[0], (left.others, right.others))
check("a hole of several centres can be split; a block cannot",
      left.splittable and not fo.made_by(RECIPE, TOP).splittable)
check("the sentence for the lead says one action made both",
      "made 2 like it" in left.line() and "split" in left.line(), left.line())
one_hole = [dict(RECIPE[1], args={k: v for k, v in RECIPE[1]["args"].items()
                                  if k != "more_centers_mm"})]
alone = fo.made_by(one_hole, HOLE_L)
check("a hole with one centre says nothing about others",
      alone.of == 1 and "like it" not in alone.line() and not alone.splittable, alone.line())
check("a hole at a centre the action does not have is not claimed",
      who(dict(HOLE_L, axis_point_mm=[-15, 0, -1])) == [])
check("nor is a hole of another size", who(dict(HOLE_L, radius_mm=5.0)) == [])
check("nor a hole on another body", who(dict(HOLE_L, body="Other")) == [])
check("a convex cylinder of the right size at a hole's centre is not a hole",
      who(dict(HOLE_L, concave=False)) == [])

section("nothing is guessed")
check("a face no action predicts gets no origin", who(face("plane", [0, 0, 5, 1, 1, 5],
                                                            normal=[0, 0, 1])) == [])
check("a top face shrunk by a later fillet is claimed by nothing",
      who(dict(TOP, bbox_mm=[-39.5, -19.5, 10, 39.5, 19.5, 10])) == [])
check("a face with no box is claimed by nothing", who({"body": BODY, "kind": "plane",
                                                       "normal": [0, 0, 1]}) == [])
check("an empty recipe, or no face, is no answer",
      fo.origins([], TOP) == [] and fo.origins(None, TOP) == [] and fo.origins(RECIPE, None) == [])
check("a slot that cannot be read makes the action claim nothing",
      who(HOLE_L, [dict(RECIPE[1], args=dict(RECIPE[1]["args"], dia_mm="wide"))]) == [])
check("a wall as tall as a deeper pocket is not this pocket's wall",
      who(dict(WALL, bbox_mm=[-10, 5, 2, -10, 15, 10])) == [])
check("a malformed more_centers_mm claims nothing rather than reading a prefix",
      who(HOLE_R, [dict(RECIPE[1], args=dict(RECIPE[1]["args"], more_centers_mm="25"))]) == [])
two_blocks = [RECIPE[0], dict(RECIPE[0], action="extrude_rectangle")]
check("two actions that fit one face are both reported, and neither is 'the' maker",
      who(TOP, two_blocks) == [(1, "extrude_rectangle"), (2, "extrude_rectangle")]
      and fo.made_by(two_blocks, TOP) is None)

section("the plan's parameters are read")
param_recipe = [dict(RECIPE[1], args={"body_name": BODY, "center_x_mm": "-hole_x",
                                      "center_y_mm": 0, "dia_mm": "hole_d + 0",
                                      "more_centers_mm": "25,0"})]
table = fo.parameter_table({"parameters": [{"name": "hole_x", "value_mm": 25},
                                           {"name": "hole_d", "value_mm": 8}]})
check("a hole stated in parameters is found", who(HOLE_L, param_recipe, table) == [(1, "hole")])
check("  ...and not without them", who(HOLE_L, param_recipe, {}) == [])

section("a body consumed by a combine keeps its faces")
combined = [dict(RECIPE[0], args=dict(RECIPE[0]["args"], body_name="Tool")),
            {"action": "combine", "plan_step": 2,
             "args": {"target_body": "Base", "tool_body": "Tool", "operation": "join"}}]
check("the tool's faces are on the target afterwards",
      who(dict(TOP, body="Base"), combined) == [(1, "extrude_rectangle")]
      and who(dict(TOP, body="Tool"), combined) == [])
renamed = combined[:1] + [dict(combined[1], args=dict(combined[1]["args"], result_name="Final"))]
check("  ...under the result's name when it is renamed",
      who(dict(TOP, body="Final"), renamed) == [(1, "extrude_rectangle")])

section("fillets and chamfers")
finish = [RECIPE[0], {"action": "fillet_edges", "plan_step": 2,
                      "args": {"body_name": BODY, "radius_mm": 1.5, "where": "top"}},
          {"action": "chamfer_edges", "plan_step": 3,
           "args": {"body_name": BODY, "distance_mm": 0.5, "where": "bottom"}}]
rounded = face("cylinder", [-40, -16, 8.5, -40, 16, 10], radius_mm=1.5, concave=False,
               axis=[0, 1, 0], axis_point_mm=[-38.5, 0, 8.5])
chamfer = face("plane", [-40, -16, 0, -39.5, 16, 0.5], normal=[-0.7071, 0, -0.7071])
check("an edge round of that radius, on a horizontal edge, is the fillet",
      who(rounded, finish) == [(2, "fillet_edges")], who(rounded, finish))
check("a vertical round of the same radius is not a 'top' fillet",
      who(dict(rounded, axis=[0, 0, 1]), finish) == [])
check("a 45 degree flat 0.5 mm wide is the chamfer", who(chamfer, finish) == [(3, "chamfer_edges")])
check("  ...but not at another width",
      who(dict(chamfer, bbox_mm=[-40, -16, 0, -38, 16, 2]), finish) == [])

section("the lines handed to the lead, face by face")
got = fo.lines(RECIPE, [HOLE_R, HOLE_L, TOP, face("plane", [0, 0, 5, 1, 1, 5], normal=[0, 0, 1])])
check("one line per face, in order", len(got) == 4)
check("the two holes are told they share an action",
      "action 2 [hole]" in got[0] and "so are picked face 2" in got[0]
      and "so are picked face 1" in got[1], got[:2])
check("a lone face is not said to share", "so are" not in got[2], got[2])
check("an unclaimed face has an empty line, not a doubtful one", got[3] == "")
many = fo.lines(two_blocks, [TOP])
check("a face two actions fit says so and names neither as its maker",
      "could be made by action 1 or 2" in many[0] and "made this face" not in many[0], many)

raise SystemExit(report(min_checks=37))
