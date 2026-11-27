"""The motion family of the parts library (PARTS_LIBRARY.md, step 4): NEMA 17 and
NEMA 23 mounting faces, the GT2 belt and a 20 tooth pulley, the LM8UU, and six
parts known only by name.

No kernel, no model, no network. Held: the whole library loads with no problem;
the family is exactly these ids; each entry's numbers agree with arithmetic and
with each other; a few values are pinned as read by hand from the sources; the
representative queries find their entry; a neighbouring part that was NOT entered
(a NEMA 14, an LM12UU) answers none, and a part known only by name carries no
numbers.
"""
import math

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
MOTION = {i: e for i, e in LIB.entries.items() if e.get("category") == "motion"}
ACTIVE = {"nema17-42-frame", "nema23-57-frame", "gt2-belt-6mm", "gt2-pulley-20t-5mm", "lm8uu"}
PROPOSED = {"lm10uu", "gt2-pulley-16t-5mm", "t8-lead-screw", "t8-brass-nut-flange",
            "kfl08-pillow-block", "kp08-pillow-block"}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


def holes(eid):
    return [i for i in LIB.entries[eid]["interfaces"] if i["kind"] == "hole"]


section("the whole library loads clean and the family is exactly these entries")
check("the library has no problem", not LIB.problems, LIB.problems)
# Other families (bearings, components) also file entries under `motion`, so
# this family's ids are checked by name, not as the whole category.
check("this family's entries are all there, filed under motion",
      (ACTIVE | PROPOSED) <= set(MOTION), sorted((ACTIVE | PROPOSED) - set(MOTION)))
check("the active ones are active and the others proposed",
      all(MOTION[i]["status"] == "active" for i in ACTIVE) and all(MOTION[i]["status"] == "proposed" for i in PROPOSED))
check("a proposed entry carries no number, interface or body",
      all(not (MOTION[i].get("params") or MOTION[i].get("interfaces") or MOTION[i].get("body")) for i in PROPOSED))
check("every source of the family is recorded as facts and retrieved on an ISO date",
      all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07"
          for i in ACTIVE for s in MOTION[i]["sources"].values()))

section("NEMA frames: numbers against themselves")
for eid in ("nema17-42-frame", "nema23-57-frame"):
    sq, sp, pil = v(eid, "body_square"), v(eid, "hole_spacing"), v(eid, "pilot_dia")
    check(f"{eid}: hole spacing is inside the body square, the pilot inside it too",
          sp < sq and pil < sq, (sq, sp, pil))
    check(f"{eid}: hole_half and hole_minus_half are plus and minus half the spacing",
          math.isclose(v(eid, "hole_half"), sp / 2) and math.isclose(v(eid, "hole_minus_half"), -sp / 2))
    signs = sorted((i["frame"]["origin"][0] == "hole_minus_half", i["frame"]["origin"][1] == "hole_minus_half")
                   for i in holes(eid))
    check(f"{eid}: four holes at (+-half, +-half), each pointing into the motor",
          signs == [(False, False), (False, True), (True, False), (True, True)]
          and all(i["frame"]["axis"] == [0, 0, -1] for i in holes(eid)), signs)
check("NEMA 17: the shaft is smaller than the pilot, the thread smaller than the spacing",
      v("nema17-42-frame", "shaft_dia") < v("nema17-42-frame", "pilot_dia")
      and v("nema17-42-frame", "thread_dia") < v("nema17-42-frame", "hole_spacing"))
check("NEMA 23: a 5 mm hole stays wholly on the flange (half spacing + 2.5 < half square)",
      v("nema23-57-frame", "hole_half") + v("nema23-57-frame", "mount_hole_dia") / 2
      < v("nema23-57-frame", "body_square") / 2)
check("NEMA 23 enters no shaft (the sources give 6.35 or 8)", "shaft_dia" not in LIB.entries["nema23-57-frame"]["params"])
check("NEMA 17's shaft length is Bondtech 13003's own 20 and single-source (22 and 24 mm were seen)",
      v("nema17-42-frame", "shaft_length") == 20
      and LIB.entries["nema17-42-frame"]["params"]["shaft_length"]["status"] == "single-source")

section("NEMA frames: values pinned as read by hand")
n17 = LIB.entries["nema17-42-frame"]["params"]
check("NEMA 17: 42.3 square, 31 +-0.1 holes, M3, pilot 22 high 2, shaft 5",
      (n17["body_square"]["value"], n17["hole_spacing"]["value"], n17["thread_dia"]["value"],
       n17["pilot_dia"]["value"], n17["pilot_height"]["value"], n17["shaft_dia"]["value"])
      == (42.3, 31.0, 3.0, 22.0, 2.0, 5.0) and n17["hole_spacing"]["tol"] == [-0.1, 0.1])
n23 = LIB.entries["nema23-57-frame"]["params"]
check("NEMA 23: 56.4 square, 47.1 +-0.2 holes of 5, pilot 38.1 high 1.6",
      (n23["body_square"]["value"], n23["hole_spacing"]["value"], n23["mount_hole_dia"]["value"],
       n23["pilot_dia"]["value"], n23["pilot_height"]["value"]) == (56.4, 47.1, 5.0, 38.1, 1.6)
      and n23["hole_spacing"]["tol"] == [-0.2, 0.2])
check("a pilot two kinds of source agree on is verified; a pilot height from one drawing is single-source",
      n17["pilot_dia"]["status"] == "verified" and n17["pilot_height"]["status"] == "single-source")

section("belt, pulley and bearing: numbers against arithmetic")
pitch = v("gt2-belt-6mm", "pitch")
pd = v("gt2-pulley-20t-5mm", "tooth_count") * pitch / math.pi
check(f"a 20 tooth 2 mm pulley has a {pd:.2f} mm pitch circle; the sourced tooth-tip diameter is a little under it",
      pd - 1.0 < v("gt2-pulley-20t-5mm", "tooth_section_dia") < pd, pd)
check("the pulley's flange is wider than its teeth, whose root is wider than the bore",
      v("gt2-pulley-20t-5mm", "flange_dia") > v("gt2-pulley-20t-5mm", "tooth_section_dia")
      > v("gt2-pulley-20t-5mm", "bore_dia"))
check("belt: 2 mm pitch, 6 mm wide, a tooth shorter than the belt is thick",
      (pitch, v("gt2-belt-6mm", "width")) == (2.0, 6.0)
      and v("gt2-belt-6mm", "tooth_height") < v("gt2-belt-6mm", "belt_height"))
check("LM8UU: bore 8, outer 15, length 24",
      (v("lm8uu", "bore_dia"), v("lm8uu", "outer_dia"), v("lm8uu", "overall_length")) == (8.0, 15.0, 24.0))
check("LM8UU's body is the outer cylinder less the bore, over its length", LIB.entries["lm8uu"]["body"] == [
    {"op": "add", "shape": "cylinder", "dia": "outer_dia", "z0": 0, "z1": "overall_length"},
    {"op": "cut", "shape": "cylinder", "dia": "bore_dia", "z0": 0, "z1": "overall_length"}])
check("the pulley has no body (its teeth and flanges are not one cylinder)", "body" not in LIB.entries["gt2-pulley-20t-5mm"])

section("queries")
for q, want in [("NEMA 17 stepper motor", "nema17-42-frame"), ("NEMA 23 stepper motor", "nema23-57-frame"),
                ("GT2 20 tooth pulley 5 mm bore", "gt2-pulley-20t-5mm"), ("GT2 timing belt 6 mm", "gt2-belt-6mm"),
                ("LM8UU linear bearing", "lm8uu"), ("LM10UU linear bearing", "lm10uu"),
                ("KFL08 pillow block bearing", "kfl08-pillow-block"), ("KP08 pillow block bearing", "kp08-pillow-block"),
                ("T8 lead screw", "t8-lead-screw"), ("GT2 16 tooth pulley 5 mm bore", "gt2-pulley-16t-5mm")]:
    r = pl.search(LIB, q)
    check(f"'{q}' finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("NEMA 14 stepper motor", "NEMA 34 stepper motor", "LM12UU linear bearing", "GT2 40 tooth pulley"):
    r = pl.search(LIB, q)
    check(f"'{q}' was not entered and answers none", r["status"] == "none", r)
text = pl.render(LIB, pl.search(LIB, "LM10UU linear bearing"))
check("a part known only by name says it has no numbers", "NO numbers" in text, text)

raise SystemExit(report(min_checks=39))
