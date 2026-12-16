"""A failed fillet or chamfer says what was measured, on the real kernel.

KERNEL_FAILURES.md (2026-12-15): the four failed `round_edges` calls of the
benchmark, rebuilt on FreeCAD 1.1.4, were edges that cannot take the size
alone, pairs that take it alone and not together, and a solid invalid BEFORE
the fillet; every refusal said the same unmeasured "under half the thinnest
wall". `fillet_check.diagnose` now tries the asked size on copies and says
which edges and pairs fail and a size that takes them all, and applies none
of it (a smaller radius is a different part). The shapes here are small
stand-ins for those cases, each with its answer worked out by hand:

- a slot 1.5 mm wide: its two inner corners cannot take a 2 mm round alone
  (the end face is 1.5 mm wide), the outer corners can;
- a wall end 4 mm thick: each corner takes 2 mm alone, the two corners of
  the end, 4 mm apart, do not take it together;
- a solid with one face turned inside out: invalid before any fillet;
- a disc: no edge is `outside`, its rims are `top` and `bottom`;
- `makeFillet(r, [])`, FreeCAD's bare "Null input shape".

Run against a copy of main before this change, 20 of these 29 checks failed
(every one that reads a new phrase); the 9 that passed check what was already
true: that the calls fail and the invalid body is kept.
"""
from _harness import check, report, section

import _kernel_harness as kh
import program_recipe as pr


def program(code):
    kh.fresh()
    return kh.run(pr.script(code))


def error(reply):
    return reply.get("error") or ""


SLOT = '''
s = Part.makeBox(60, 40, 20).cut(Part.makeBox(1.5, 10, 22, V(29.25, -1, -1)))
s = {op}(s, 2, "vertical")
add_body("B", s)
'''

WALL_END = '''
s = Part.makeBox(60, 40, 26).cut(Part.makeBox(51, 32, 30, V(10, 4, 4)))
s = {op}(s, {r}, "vertical")
add_body("B", s)
'''

# a box whose first face is turned inside out: a solid OCCT reads as invalid
INSIDE_OUT = '''
b = Part.makeBox(30, 20, 10)
faces = [f.reversed() if i == 0 else f for i, f in enumerate(b.Faces)]
s = Part.Solid(Part.Shell(faces))
{rest}
'''


section("edges that cannot take the size even alone are named")
slot = program(SLOT.format(op="round_edges"))
why = error(slot)
check("the slot's fillet fails, and the design is unchanged",
      slot["status"] != "success", slot.get("status"))
check("  it says which edges fail ALONE, and how many",
      "2 of the" in why and "even ALONE" in why, why[-900:])
check("  it names where they are (the slot's inner end, y 9)",
      "(29.2, 9.0, 10.0)" in why or "(30.8, 9.0, 10.0)" in why
      or "29.2" in why, why[-900:])
check("  it says the other edges DO take 2 mm together",
      "DO take it together" in why, why[-900:])
check("  it names a smaller radius that takes them all",
      "DOES take all" in why, why[-900:])
check("  it says nothing was applied",
      "Nothing was applied" in why, why[-400:])
check("  the old unmeasured cause is gone",
      "half the thinnest wall" not in why, why[-900:])
check("  OCC's own words are kept",
      "OCC:" in why and "BRep_API" in why, why[:300])

slot_c = program(SLOT.format(op="chamfer_edges"))
why = error(slot_c)
check("a chamfer is measured the same way",
      slot_c["status"] != "success" and "even ALONE" in why
      and "Nothing was applied" in why, why[-900:])


section("pairs that take the size alone and not together are named")
wall = program(WALL_END.format(op="round_edges", r=2))
why = error(wall)
check("the wall end's fillet at 2 mm fails",
      wall["status"] != "success", wall.get("status"))
check("  it says every edge takes 2 mm alone",
      "Every edge takes 2 mm ALONE" in why, why[-900:])
check("  it names a pair 4 mm apart that does not take it together",
      "4.00 mm apart" in why, why[-900:])
check("  and the size that does: 1.6 mm (0.8 x 2) takes every edge",
      "1.6 mm DOES take all" in why, why[-900:])
ok = program(WALL_END.format(op="round_edges", r=1.6))
check("  ...and 1.6 mm, resent, builds",
      ok["status"] == "success", error(ok)[-300:])


section("the typed fillet_edges says the same measured facts")
program(WALL_END.format(op="(lambda s, *a: s)", r=2))
typed = kh.run("ops.fillet_edges(body_name='B', radius_mm=2, where='vertical')")
why = error(typed)
check("fillet_edges at 2 mm on the wall end is refused",
      typed["status"] != "success", typed.get("status"))
check("  it names the failing pair instead of asserting a thin wall",
      "mm apart" in why and "two sides meet" not in why, why[-900:])
check("  it still names the radius that fits, and resending cannot succeed",
      "DOES take all" in why and "cannot succeed" in why, why[-900:])


section("a solid that was invalid before the fillet is said to be")
bad = program(INSIDE_OUT.format(rest='s = round_edges(s, 1, "vertical")\nadd_body("B", s)'))
why = error(bad)
check("a fillet on an inside-out solid says the solid is NOT VALID before it",
      bad["status"] != "success" and "NOT VALID before it" in why, why[-900:])
check("  and whether a mended copy is valid",
      "shape.fix(1e-7, 1e-7, 1e-7)" in why, why[-900:])

kept = program(INSIDE_OUT.format(rest='add_body("B", s)'))
notes = " ".join(kept.get("notes") or [])
check("add_body of an invalid solid is KEPT, not refused",
      kept["status"] == "success", error(kept)[-300:])
check("  and said after the program, with the body's name",
      "'B' was added as an INVALID solid" in notes, notes[-400:])
good = program('add_body("B", Part.makeBox(10, 10, 10))')
check("  a valid body gets no such note",
      good["status"] == "success"
      and "INVALID" not in " ".join(good.get("notes") or []),
      good.get("notes"))


section("'no edge is outside' says what each other selection picks")
disc = program('add_body("D", round_edges(Part.makeCylinder(20, 5), 1.5, "outside"))')
why = error(disc)
check("a disc has no outside edge, and that is still refused (never widened)",
      disc["status"] != "success" and "no edge is 'outside'" in why, why[-700:])
check("  it says what 'outside' means and why a round part has none",
      "bounding box on two axes" in why, why[-700:])
check("  it says 'top' picks 1 edge that takes 1.5 mm",
      "'top' 1 (takes 1.5 mm)" in why, why[-700:])
check("  and 'bottom' the same",
      "'bottom' 1 (takes 1.5 mm)" in why, why[-700:])
check("  and 'vertical' only the side's seam, which does not take it",
      "'vertical' 1 (does not take 1.5 mm)" in why, why[-700:])


section("FreeCAD's bare 'Null input shape' is explained")
null = program('s = Part.makeBox(5, 5, 5).makeFillet(1, [])\nadd_body("B", s)')
why = error(null)
check("an empty edge list still fails with FreeCAD's own words",
      null["status"] != "success" and "Null input shape" in why, why[-500:])
check("  and says it means the list matched no edge",
      "matched no edge" in why, why[-500:])


if kh.SLOW:
    print("slow scripts:", kh.SLOW)
raise SystemExit(report(min_checks=28))
