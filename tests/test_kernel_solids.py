"""primitive, scale_body and helix on the real kernel (2026-11-11).

Three general operations the catalog lacked: a sphere, cone or torus could
only be drawn as a revolve by hand, a part could not be made bigger or smaller
at all, and a thread or spring was something the knowledge told the planner
it CANNOT BUILD. Each is driven here the way the builder reaches it: the
catalog renders the call (`fusion_actions.render`), the real kernel runs it,
and the numbers that come back are checked against arithmetic.
"""
import math

from _harness import check, report, section

import fusion_actions
from _kernel_harness import K, body, fresh, refused, run


def call(action, **args):
    """The catalog's rendering of *action*, run on the kernel."""
    return run(fusion_actions.render(fusion_actions.get(action), args))


def volume(name):
    found = body(K.request("get_state")["state"], name)
    return None if found is None else found["volume_cm3"] * 1000.0


def box(name):
    found = body(K.request("get_state")["state"], name)
    return None if found is None else found["bounding_box_mm"]


def near(a, b, rel=0.005):
    return a is not None and abs(a - b) <= rel * abs(b) + 1e-6


section("the three are in the catalog, as kernel operations")
for action in ("primitive", "scale_body", "helix"):
    check(f"[{action}] is a catalog action the kernel has",
          action in fusion_actions.ids()
          and action in fusion_actions.KERNEL_PORTED)
    check("  ...and renders as ONE call into ops",
          fusion_actions.render(fusion_actions.get(action), {
              "primitive": {"body_name": "B", "shape": "sphere", "dia_mm": 1},
              "scale_body": {"body_name": "B", "factor": 2},
              "helix": {"body_name": "B", "radius_mm": 5, "pitch_mm": 2,
                        "turns": 1, "profile_size_mm": 1},
          }[action]).startswith(f"ops.{action}("))

section("primitive: a sphere, a cone and a torus weigh their arithmetic")
fresh()
check("a sphere is built", call("primitive", body_name="Ball", shape="sphere",
                                dia_mm=20)["status"] == "success")
check("  ...4/3 pi r^3", near(volume("Ball"), 4 / 3 * math.pi * 10 ** 3))
check("a cone to a point is built",
      call("primitive", body_name="Cone", shape="cone", dia_mm=20,
           height_mm=30, center_x_mm=50)["status"] == "success")
check("  ...pi r^2 h / 3, standing on its base",
      near(volume("Cone"), math.pi * 100 * 30 / 3)
      and box("Cone")["min"][2] == 0.0 and box("Cone")["max"][2] == 30.0,
      box("Cone"))
check("a frustum is built along x",
      call("primitive", body_name="Frust", shape="cone", dia_mm=20,
           top_dia_mm=10, height_mm=10, axis="x", center_y_mm=60)["status"]
      == "success")
check("  ...pi h (R^2 + Rr + r^2) / 3, along x",
      near(volume("Frust"), math.pi * 10 / 3 * (100 + 50 + 25))
      and box("Frust")["max"][0] - box("Frust")["min"][0] == 10.0,
      box("Frust"))
check("a torus is built",
      call("primitive", body_name="Ring", shape="torus", dia_mm=40,
           tube_dia_mm=6, center_x_mm=-60)["status"] == "success")
check("  ...2 pi^2 R r^2", near(volume("Ring"), 2 * math.pi ** 2 * 20 * 9))
before = volume("Ball")
check("a sphere CUT from a body takes a dome out of it",
      call("primitive", body_name="Ball", shape="sphere", dia_mm=10,
           center_z_mm=10, operation="cut")["status"] == "success"
      and volume("Ball") < before)
check("a torus whose tube is wider than its ring is refused, in words",
      "tube" in refused(fusion_actions.render(
          fusion_actions.get("primitive"),
          {"body_name": "T", "shape": "torus", "dia_mm": 10,
           "tube_dia_mm": 12})))
check("a cone with no height is refused",
      "height_mm" in refused("ops.primitive(body_name='C', shape='cone', "
                             "dia_mm=10)"))
check("a cone the same at both ends is refused as a cylinder",
      "cylinder" in refused("ops.primitive(body_name='C', shape='cone', "
                            "dia_mm=10, top_dia_mm=10, height_mm=5)"))

section("scale_body: one factor, a factor per axis, and a copy")
fresh()
run("ops.primitive(body_name='Ball', shape='sphere', dia_mm=20)")
check("a body is scaled in place",
      call("scale_body", body_name="Ball", factor=2)["status"] == "success")
check("  ...its volume times the factor cubed, about its own middle",
      near(volume("Ball"), 4 / 3 * math.pi * 20 ** 3)
      and box("Ball")["min"] == [-20.0, -20.0, -20.0], box("Ball"))
run("ops.extrude_rectangle(body_name='Plate', length_mm=40, width_mm=20, "
    "height_mm=4, center_x_mm=100)")
check("one axis is stretched, into a copy, and the original is kept",
      call("scale_body", body_name="Plate", factor_z=2.5,
           copy_as="Thick")["status"] == "success"
      and near(volume("Plate"), 40 * 20 * 4) and near(volume("Thick"),
                                                       40 * 20 * 10, 0.02))
check("  ...about a point that is given",
      call("scale_body", body_name="Plate", factor_x=0.5, about_x_mm=80,
           about_y_mm=0, about_z_mm=0)["status"] == "success"
      and box("Plate")["min"][0] == 80.0 and box("Plate")["max"][0] == 100.0,
      box("Plate"))
check("a factor of 1 everywhere is refused: it changes nothing",
      "changes nothing" in refused("ops.scale_body(body_name='Plate', "
                                   "factor=1)"))
check("both forms at once are refused",
      "not both" in refused("ops.scale_body(body_name='Plate', factor=2, "
                            "factor_x=1)"))
check("a negative factor is refused, and mirror is named",
      "mirror" in refused("ops.scale_body(body_name='Plate', factor_x=-1)"))

section("helix: a spring, an external thread and an internal one")
fresh()
check("a round-wire spring is built",
      call("helix", body_name="Spring", radius_mm=10, pitch_mm=5, turns=6,
           profile_size_mm=2)["status"] == "success")
check("  ...its wire's area times the length its centre travels",
      near(volume("Spring"), math.pi * 1 * 2 * math.pi * 10 * 6, 0.03),
      volume("Spring"))
check("  ...6 turns of 5 mm rise 30 mm, plus the wire",
      box("Spring")["min"][2] == -1.0 and box("Spring")["max"][2] == 31.0,
      box("Spring"))
run("ops.rod(body_name='Bolt', axis='z', start_x_mm=40, start_y_mm=0, "
    "start_z_mm=0, length_mm=20, dia_mm=8.4, operation='new')")
rod = volume("Bolt")
check("an external thread is a triangle helix JOINED onto a rod",
      call("helix", body_name="Bolt", radius_mm=4.2 + 0.3 * 1.2,
           pitch_mm=1.25, turns=12, profile="triangle", profile_size_mm=1.2,
           start_x_mm=40, start_z_mm=2, operation="join")["status"]
      == "success")
base_on_surface = refused(fusion_actions.render(fusion_actions.get("helix"), {
    "body_name": "Bolt", "radius_mm": 4.2 + 0.433 * 1.2, "pitch_mm": 1.25,
    "turns": 4, "profile": "triangle", "profile_size_mm": 1.2,
    "start_x_mm": 40, "start_z_mm": 2, "operation": "join"}))
check("  ...a thread whose base only TOUCHES the rod is refused, not left loose",
      bool(base_on_surface), base_on_surface)
check("  ...it adds material and the bolt is one solid, wider than the rod",
      volume("Bolt") > rod and box("Bolt")["max"][0] - 40 > 4.2,
      (volume("Bolt"), box("Bolt")))
run("ops.extrude_rectangle(body_name='Nut', length_mm=16, width_mm=16, "
    "height_mm=8, center_x_mm=-40)")
run("ops.hole(body_name='Nut', center_x_mm=-40, center_y_mm=0, dia_mm=8.4)")
nut = volume("Nut")
check("an internal thread is a triangle helix CUT into a hole's wall",
      call("helix", body_name="Nut", radius_mm=4.2 + 0.3 * 1.2,
           pitch_mm=1.25, turns=5, profile="triangle", profile_size_mm=1.2,
           start_x_mm=-40, start_z_mm=0.5, operation="cut")["status"]
      == "success")
check("  ...it removes material and leaves the nut in one piece",
      volume("Nut") < nut, (volume("Nut"), nut))
check("a coil along x, left-handed, is built",
      call("helix", body_name="Coil", radius_mm=6, pitch_mm=4, turns=3,
           profile="square", profile_size_mm=2, axis="x", hand="left",
           start_y_mm=60)["status"] == "success"
      and box("Coil")["max"][0] - box("Coil")["min"][0] == 14.0, box("Coil"))
check("a section wider than the pitch is refused: the turns would collide",
      "pitch" in refused("ops.helix(body_name='X', radius_mm=10, pitch_mm=2, "
                         "turns=3, profile_size_mm=3)"))
check("a section that reaches past the axis is refused",
      "axis" in refused("ops.helix(body_name='X', radius_mm=1, pitch_mm=5, "
                        "turns=3, profile_size_mm=4)"))

K.stop()
raise SystemExit(report(min_checks=32))
