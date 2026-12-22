"""Constrained sketches in a design program (`kernel/athena_kernel/sketch.py`), on the
real kernel: solids with areas and volumes worked by hand, drawn roughly on purpose.

SKIPS when no kernel is installed.
"""
import math
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed - " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-sketch-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL


def run(code):
    with llm.no_render():
        got = llm.run_script_in_fusion(pr.script(code))
    bodies = {b["name"]: b for b in (got.get("state") or {}).get("bodies") or []}
    return got, bodies, str(got.get("stdout") or "") + str(got.get("error") or "")


def volume(bodies, name="A"):
    return 1000 * bodies[name]["volume_cm3"] if name in bodies else None


def near(got, want, tol=0.05):
    return got is not None and abs(got - want) <= max(tol, 2e-5 * want)


RECT = '''P = {"w": 40, "h": 20, "d": 6}
s = sketch("xy")
a, b, c, d = s.outline([(0, 0), (38, 2), (41, 19), (1, 21)])
s.horizontal(a, c); s.vertical(b, d)
s.length(a, P["w"]); s.length(b, P["h"])
s.at(a.start, 5, 5)
hole = s.circle((20, 10), 2)
s.diameter(hole, P["d"]); s.distance(hole.center, a, 8); s.distance(hole.center, d, 12)
add_body("A", s.extrude(5))
'''

section("a rough drawing settles on what was said")
got, bodies, text = run(RECT)
box = bodies.get("A", {}).get("bounding_box_mm")
check("a 40 x 20 plate with a 6 mm hole", near(volume(bodies), 5 * (800 - 9 * math.pi)),
      (volume(bodies), text[-600:]))
check("  ...where it was held", box and max(abs(x - y) for x, y in zip(
    box["min"] + box["max"], [5, 5, 0, 45, 25, 5])) < 1e-3, box)
check("  ...fully constrained, so nothing is said", "can still move" not in text
      and "passed over" not in text, text)
got, bodies, text = run(RECT.replace('"w": 40', '"w": 55'))
check("one number changed, and the rest follows",
      near(volume(bodies), 5 * (55 * 20 - 9 * math.pi)), volume(bodies))
got, bodies, text = run(RECT + 'c0 = [e.Curve.Center for e in body("A").Edges '
                        'if hasattr(e.Curve, "Radius")][0]\nprint("AT", round(c0.x, 4), round(c0.y, 4))\n')
check("the hole is 12 from one side and 8 from the other", "AT 17.0 13.0" in text, text[-300:])

section("round shapes, tangent and symmetric")
got, bodies, text = run('''s = sketch("xz")
low = s.line((-10, -5), (11, -4)); right = s.arc(low.end, (17, 1), (9, 6))
top = s.line(right.end, (-11, 5)); left = s.arc(top.end, (-16, 0), low.start)
s.horizontal(low, top)
for line, arc in ((low, right), (top, right), (top, left), (low, left)):
    s.tangent(line, arc)
s.radius(right, 5); s.distance(left.center, right.center, 24)
s.symmetric(left.center, right.center, s.origin)
add_body("A", s.extrude(3))
''')
check("a slot drawn as two lines and two arcs: 24 between centres, 5 round",
      near(volume(bodies), 3 * (24 * 10 + 25 * math.pi)), (volume(bodies), text[-900:]))
box = bodies.get("A", {}).get("bounding_box_mm")
check("  ...on xz, centred, extruded along -Y", box and max(abs(x - y) for x, y in zip(
    box["min"] + box["max"], [-17, -3, -5, 17, 0, 5])) < 1e-3, box)
got, bodies, text = run('''s = sketch("xy")
a, b, c = s.outline([(0, 0), (28, 1), (12, 22)])
s.equal(a, b); s.equal(b, c); s.length(a, 30); s.horizontal(a); s.at(a.start, 0, 0)
add_body("A", s.extrude(2))
''')
check("an equilateral triangle of 30", near(volume(bodies), 2 * math.sqrt(3) / 4 * 900),
      (volume(bodies), text[-300:]))
got, bodies, text = run('''s = sketch("xy")
a, b, c, d = s.outline([(0, 0), (30, 0), (36, 10), (5, 11)])
s.horizontal(a); s.parallel(a, c); s.parallel(b, d); s.angle(a, b, 60)
s.length(a, 30); s.length(b, 10); s.at(a.start, 0, 0)
add_body("A", s.extrude(1))
''')
check("a parallelogram at 60 degrees", near(volume(bodies), 300 * math.sin(math.radians(60))),
      (volume(bodies), text[-300:]))

section("turned, and drawn on a face")
got, bodies, text = run('''s = sketch("xz")
a, b, c, d = s.outline([(9, 0), (16, 1), (15, 19), (11, 20)])
s.horizontal(a, c); s.vertical(b, d)
s.along_u(s.origin, a.start, 10); s.along_u(s.origin, b.start, 15)
s.on(a.start, s.u_axis); s.along_v(b.start, b.end, 20)
add_body("A", s.revolve(s.v_axis))
''')
check("a tube turned about v: 10 to 15 round, 20 high",
      near(volume(bodies), math.pi * 125 * 20), (volume(bodies), text[-400:]))
got, bodies, text = run('''base = Part.makeBox(30, 30, 10)
top = max(base.Faces, key=lambda f: f.CenterOfMass.z)
s = sketch(on=top)
c = s.circle((14, 14), 4); s.radius(c, 5); s.at(c.center, 15, 15)
add_body("A", base.fuse(s.extrude(7)).cut(sketch_hole := s.extrude(-3)))
''')
check("on a face: out of it and into it", near(volume(bodies), 9000 + 25 * math.pi * 4),
      (volume(bodies), text[-400:]))

section("what cannot be, and what is left open")
got, bodies, text = run(RECT.replace('s.at(a', 's.length(c, 50); s.at(a'))
check("a contradiction names the constraints, and changes nothing", got["status"] != "success"
      and "cannot all hold" in text and "length(line3, 50)" in text and "length(line1, 40)" in text
      and "horizontal(line1)" in text, text[-600:])
got, bodies, text = run(RECT.replace('s.at(a', 's.parallel(a, c); s.at(a'))
check("one already implied is passed over and said", near(volume(bodies), 5 * (800 - 9 * math.pi))
      and "already implied, passed over" in text and "parallel(line1, line3)" in text, text[-500:])
got, bodies, text = run(RECT.replace('s.length(b, P["h"])', 'pass'))
check("a height left open is built, and says what can move", volume(bodies) is not None
      and "not fully constrained" in text and "line3" in text and "line1" not in text, text[-500:])
got, bodies, text = run('''s = sketch("xy")
c = s.circle((0, 0), 4); s.at(c.center, 0, 0)
add_body("A", s.extrude(1))
''')
check("so is a circle with no size", "circle1's size can still move" in text, text[-300:])
got, bodies, text = run('''s = sketch("xy")
s.outline([(0, 0), (10, 0), (10, 10)], closed=False)
add_body("A", s.extrude(1))
''')
check("an open outline says where it is open", got["status"] != "success"
      and "does not close" in text and "10.000" in text, text[-300:])
got, bodies, text = run('''s = sketch("xy")
a, b, c, d = s.outline([(-5, 0), (5, 0), (5, 5), (-5, 5)])
add_body("A", s.revolve(s.v_axis))
''')
check("a profile across its axis is refused in words", "crosses v_axis" in text, text[-300:])
got, bodies, text = run('''s = sketch("xy"); t = sketch("xy")
a = s.line((0, 0), (10, 0)); t.horizontal(a)
''')
check("a curve of another sketch is refused in words", "another sketch" in text, text[-300:])
KERNEL.stop()

raise SystemExit(report(min_checks=17))
