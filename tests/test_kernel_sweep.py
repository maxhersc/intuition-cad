"""The general sweep on the real kernel (FRONTIER.md 6.7; MAX-26).

A profile carried along a path, checked against volumes the arithmetic gives
without the kernel: a straight Ø10 x 50 bar (pi 25 x 50), a quarter circle of
radius 30 (Pappus: pi 25 x 47.124), an L of two 30 mm legs (the mitred joint
keeps area x length), a rectangle's own bounding box (which way width and
height run), a triangle off the path on a straight run.

What the tests keep true:

* THE VOLUME IS THE PROFILE'S AREA TIMES THE PATH'S LENGTH. The kernel's pipe
  shell returns a wrong solid without raising on two settings (a polyline with
  its default corner mode weighs half; a spline with Frenet framing 2.5%
  less), which is why the operation checks it.
* A SWEEP THAT JOINS NOTHING IS REFUSED: one that only touches the body, or
  misses it, and one that cuts nothing.
* A SECTION THAT DOES NOT FIT THE BEND IS REFUSED, not built self-crossing.
* Nothing here is a kind of part: bars, arcs, an L, a block.

Every guard was broken on purpose; the list is in the PR.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before fusion_actions is imported

from _harness import check, report, section

import fusion_actions

from _kernel_harness import SLOW, fresh, ok, refused, run  # noqa: E402


def vol(reply, name):
    b = next((b for b in reply["state"]["bodies"] if b["name"] == name), None)
    return b["volume_cm3"] * 1000.0 if b else None


def box_of(reply, name):
    return next(b for b in reply["state"]["bodies"]
                if b["name"] == name)["bounding_box_mm"]


def near(a, b, tol=0.5):
    return a is not None and abs(a - b) <= tol


def swp(name, pts, **kw):
    args = "".join(f", {k}={v!r}" for k, v in kw.items())
    return f"ops.sweep({name!r}, {pts!r}{args})"


# ═════════════════════════════════════════════════════════════════════════════
section("Volumes with a known answer")
fresh()
r = ok(swp("Bar", [(0, 0, 0), (0, 0, 50)], profile_dia_mm=10))
check("a straight Ø10 x 50 bar: pi x 25 x 50 = 3927 mm3",
      near(vol(r, "Bar"), math.pi * 25 * 50), vol(r, "Bar"))
bb = box_of(r, "Bar")
check("...standing z 0..50, 10 across",
      near(bb["min"][2], 0, .01) and near(bb["max"][2], 50, .01)
      and near(bb["max"][0] - bb["min"][0], 10, .01), bb)

fresh()
quarter = [(0, 0, 0), (30 - 30 * math.cos(math.pi / 4), 0, 30 * math.sin(math.pi / 4)),
           (30, 0, 30)]
r = ok(swp("Arc", quarter, profile_dia_mm=10, path_style="arc"))
check("a quarter circle of radius 30, Ø10: pi x 25 x 47.124 = 3701 mm3",
      near(vol(r, "Arc"), math.pi * 25 * math.pi / 2 * 30), vol(r, "Arc"))

fresh()
r = ok(swp("L", [(0, 0, 0), (30, 0, 0), (30, 30, 0)], profile_dia_mm=4,
           path_style="polyline"))
check("an L of two 30 mm legs, Ø4: the mitred corner keeps pi x 4 x 60 = 754",
      near(vol(r, "L"), math.pi * 4 * 60), vol(r, "L"))

fresh()
r = ok(swp("Rail", [(0, 0, 0), (40, 0, 0)], profile="rect",
           profile_width_mm=6, profile_height_mm=4, path_style="polyline"))
bb = box_of(r, "Rail")
check("a 6 x 4 rectangle along +X: 960 mm3",
      near(vol(r, "Rail"), 960), vol(r, "Rail"))
check("...width runs to the right of travel (Y, 6) and height up (Z, 4)",
      near(bb["max"][1] - bb["min"][1], 6, .01)
      and near(bb["max"][2] - bb["min"][2], 4, .01), bb)

fresh()
r = ok(swp("Tri", [(0, 0, 0), (0, 40, 0)], profile="outline",
           profile_outline_mm="0,0; 6,0; 0,6", path_style="polyline"))
check("a triangle OFF the path on a straight run: area 18 x 40 = 720",
      near(vol(r, "Tri"), 720), vol(r, "Tri"))

fresh()
s = [(0, 0, 0), (10, 5, 5), (20, 0, 10), (30, -5, 15)]
r = ok(swp("S", s, profile_dia_mm=4, path_style="spline") + """
w = body("S")
print("LEN", Part.BSplineCurve().__class__ is not None)
""")
sp = run("""
c = Part.BSplineCurve(); c.interpolate([V(*p) for p in %r])
print("LEN", c.toShape().Length)
""" % (s,))
length = float(next(l for l in sp["stdout"].splitlines() if l.startswith("LEN")).split()[1])
check("a spline through four points, Ø4: pi x 4 x its length (within 1%)",
      abs(vol(r, "S") - math.pi * 4 * length) < 0.01 * math.pi * 4 * length,
      (vol(r, "S"), math.pi * 4 * length))

fresh()
r = ok(swp("Up", [(0, 0, 0), (0, 0, 30)], profile="rect",
           profile_width_mm=6, profile_height_mm=4, path_style="polyline"))
bb = box_of(r, "Up")
check("a path starting along Z takes X as 'up': height 4 runs along X",
      near(bb["max"][0] - bb["min"][0], 4, .01), bb)

# ═════════════════════════════════════════════════════════════════════════════
section("Join and cut")
fresh()
ok('add_body("Cup", Part.makeCylinder(20, 60))')
before = 3.141592653589793 * 400 * 60
r = ok(swp("Cup", [(15, 0, 45), (40, 0, 45), (40, 0, 20), (15, 0, 20)],
           profile_dia_mm=6, path_style="polyline", operation="join"))
check("a loop sunk into a cylinder joins: one body, still one piece",
      r["state"]["bodies"][0]["disjoint_lumps"] == 1
      and vol(r, "Cup") > before, vol(r, "Cup"))
check("...and the loop made a handle: genus 1",
      run('print("G", genus(body("Cup")))')["stdout"].count("G 1") == 1)

fresh()
ok('add_body("Cup", Part.makeCylinder(20, 60))')
why = refused(swp("Cup", [(40, 0, 10), (40, 0, 50)], profile_dia_mm=6,
                  operation="join"))
check("a bar beside the body, touching nothing, joins nothing: refused",
      "pieces" in why, why)
why = refused(swp("Cup", [(23, 0, 10), (23, 0, 50)], profile_dia_mm=6,
                  path_style="polyline", operation="join"))
check("a bar that only touches the surface along a line joins nothing: "
      "refused", "surface only" in why or "pieces" in why, why)

fresh()
ok('add_body("Blk", Part.makeBox(40, 40, 10))')
why = refused(swp("Blk", [(5, 5, 12), (30, 5, 12)], profile="rect",
                  profile_width_mm=4, profile_height_mm=4,
                  path_style="polyline", operation="join"))
check("a bar lying ON a face shares a face and no volume: refused, not joined",
      "surface only" in why, why)

fresh()
ok('add_body("Blk", Part.makeBox(40, 40, 10))')
r = ok(swp("Blk", [(20, 20, -5), (20, 20, 15)], profile_dia_mm=8,
           path_style="polyline", operation="cut"))
check("a Ø8 bar through a 10 mm block cuts pi x 16 x 10 = 503 mm3",
      near(vol(r, "Blk"), 16000 - math.pi * 16 * 10), vol(r, "Blk"))
why = refused(swp("Blk", [(100, 100, -5), (100, 100, 15)], profile_dia_mm=8,
                  path_style="polyline", operation="cut"))
check("a cut that passes through nothing is refused", "does not pass through" in why, why)
before_state = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
refused(swp("Blk", [(100, 100, -5), (100, 100, 15)], profile_dia_mm=8,
            path_style="polyline", operation="cut"))
check("...and the block is as it was",
      before_state == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("Refusals")
fresh()
bar = [(0, 0, 0), (0, 0, 50)]
cases = [
    ("a section wider than the bend radius", swp("A", [(0, 0, 0), (3, 0, 3), (6, 0, 0)],
        profile_dia_mm=20, path_style="arc"), "cross"),
    ("an arc of four points", swp("A", quarter + [(40, 0, 40)], profile_dia_mm=4,
        path_style="arc"), "exactly three"),
    ("an arc through collinear points", swp("A", [(0, 0, 0), (0, 0, 5), (0, 0, 10)],
        profile_dia_mm=4, path_style="arc"), "straight line"),
    ("two coincident points", swp("A", [(0, 0, 0), (0, 0, 0), (0, 0, 9)],
        profile_dia_mm=4), "coincide"),
    ("a circle with no diameter", swp("A", bar), "profile_dia_mm"),
    ("a rect with only a width", swp("A", bar, profile="rect",
        profile_width_mm=4), "profile_height_mm"),
    ("a circle given a width too", swp("A", bar, profile_dia_mm=4,
        profile_width_mm=2), "leave out"),
    ("an unknown profile", swp("A", bar, profile="star"), "circle, rect or outline"),
    ("an unknown path style", swp("A", bar, profile_dia_mm=4, path_style="wavy"),
        "spline, polyline or arc"),
    ("a corner that leaves no room", swp("A", [(0, 0, 0), (5, 0, 0), (5, 5, 0)],
        profile_dia_mm=12, path_style="polyline"), "segment"),
    ("a join into a body that does not exist", swp("Nope", bar, profile_dia_mm=4,
        operation="join"), "no body named"),
    ("an unknown operation", swp("A", bar, profile_dia_mm=4, operation="weld"),
        "new, join or cut"),
]
for label, script, word in cases:
    why = refused(script)
    check(f"{label}: refused", word in why, why)
ok(swp("Taken", bar, profile_dia_mm=4))
why = refused(swp("Taken", bar, profile_dia_mm=4))
check("a new sweep under a taken name is refused", "already exists" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("The catalog")
act = fusion_actions.get("sweep")
check("sweep is a kernel-only action in the kernel's catalog",
      act is not None and act.kernel_only and not act.template
      and "sweep" in fusion_actions.KERNEL_PORTED)
call = fusion_actions.render(act, {"body_name": "H",
                                   "path_points_mm": "0,0,0; 10,0,10; 20,0,0",
                                   "profile_dia_mm": 4, "path_style": "arc"})
check("it renders as one call with the path as a list of triples",
      call.startswith("ops.sweep(body_name='H', path_points_mm=[(0.0, 0.0, 0.0), "), call)
for bad, word in (("0,0,0", "at least 2"), ("0,0; 1,1", "x,y,z"), ("a,b,c; 1,2,3", "number")):
    try:
        fusion_actions.render(act, {"body_name": "H", "path_points_mm": bad,
                                    "profile_dia_mm": 4})
        got = "rendered"
    except fusion_actions.ActionError as exc:
        got = str(exc)
    check(f"a path of {bad!r} is refused at the catalog", word in got, got)
reply = ok(call)
check("the rendered call runs and logs a SweepFeature",
      any(t["entity_type"] == "SweepFeature" for t in reply["state"]["timeline"]))

os.environ["AI_CAD_BACKEND"] = "fusion"
try:
    check("Fusion does not list it", fusion_actions.get("sweep") is None
          and "sweep" not in fusion_actions.ids())
finally:
    os.environ["AI_CAD_BACKEND"] = "kernel"

check("nothing in this module ran slowly", not SLOW, SLOW)
raise SystemExit(report(min_checks=37))
