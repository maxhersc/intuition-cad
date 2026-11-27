"""The SG90 servo, its horn set and the NEMA 17 solid, as data (no kernel, no model).

Held: the library loads clean; each value is pinned as read by hand from the drawing
it cites (TowerPro letters A-F, SparkFun ROB-09065, Luxorparts 87897, Bondtech 13003);
the derived places (tab ends, hole centres, heights above the tab) equal arithmetic over
the values they come from; the body steps validate and name only entry parameters; the
solid's overall box is what TowerPro's own letters say (32.3 x 12.2 x 30.3), which is
a cross-check between sources, not a copy; what is NOT in any source stays out
(horn hub diameter, hole pitch, NEMA chamfer); every value that is scaled rather than
printed says so in its note.
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
SG = LIB.entries["towerpro-sg90"]
HORN = LIB.entries["sg90-horn-set"]
N17 = LIB.entries["nema17-42-frame"]


def v(e, name):
    return e["params"][name]["value"]


def near(a, b, tol=1e-6):
    return abs(a - b) <= tol


section("the library")
check("loads with no problem", not LIB.problems, LIB.problems)
check("the SG90 and the NEMA 17 are active with a body; the horn set is numbers only",
      SG["status"] == N17["status"] == HORN["status"] == "active" and SG["body"] and N17["body"]
      and not HORN.get("body") and not HORN.get("interfaces"))

section("SG90: values as read by hand")
check("TowerPro letters: B 22.7, D 12.2, E 32.3, F 17, C 27, A 30.3",
      (v(SG, "body_length"), v(SG, "listed_width"), v(SG, "tab_span"), v(SG, "bottom_to_tab"),
       v(SG, "boss_top_from_bottom"), v(SG, "shaft_top_from_bottom")) == (22.7, 12.2, 32.3, 17, 27, 30.3))
check("SparkFun: tab 1.524, spline 4.668, hole 2.032, tab underside 15.037, total 29.007",
      (v(SG, "tab_thickness"), v(SG, "spline_dia"), v(SG, "mount_hole_dia"), v(SG, "sf_tab_underside"),
       v(SG, "sf_total_height")) == (1.524, 4.668, 2.032, 15.037, 29.007))
check("the shaft is 5.8 mm from one case end (scaled, two drawings), the hole inset 1.5",
      v(SG, "shaft_from_end") == 5.8 and v(SG, "hole_inset") == 1.5)
check("the case top is 29.007 - 3.988 - 2.972 - 15.037 = 7.010 above the tab underside",
      near(v(SG, "body_top_above_tab"), 29.007 - 3.988 - 2.972 - 15.037))
check("the scaled values SAY they are scaled",
      all("NOT A PRINTED DIMENSION" in SG["params"][n]["note"] for n in ("shaft_from_end", "hole_inset")))
check("the boss assumption is stated as one", "ASSUMPTION" in SG["params"]["boss_dia"]["note"])
check("no value of the SG90 beyond the three listed ones is called verified except half the width",
      all(p["status"] == "single-source" for n, p in SG["params"].items()
          if not n.startswith("listed_") and "width" not in n))

section("SG90: the derived places")
c = 5.8 - 22.7 / 2
check("tab ends are centred on the case: -21.7 and 10.6 with the shaft at 0",
      near(v(SG, "tab_x_min"), c - 32.3 / 2) and near(v(SG, "tab_x_max"), c + 32.3 / 2)
      and near(v(SG, "tab_x_min"), -21.7) and near(v(SG, "tab_x_max"), 10.6))
check("the case runs from -16.9 to the shaft end 5.8", near(v(SG, "body_x_min"), -16.9))
check("tab holes are 1.5 in from the tab ends, 29.3 apart",
      near(v(SG, "hole_x_min"), -20.2) and near(v(SG, "hole_x_max"), 9.1) and near(v(SG, "hole_spacing"), 29.3))
check("boss top and spline top above the tab are 10 and 13.3",
      near(v(SG, "boss_top_above_tab"), 10) and near(v(SG, "shaft_top_above_tab"), 13.3))

section("SG90: the solid and the interfaces")
steps = pl.solid_spec("towerpro-sg90", SG["revision"])["steps"]
xs = [s for s in steps if s["op"] == "add"]
lo_x = min(s["x0"] if s["shape"] == "box" else s.get("cx", 0) - s["dia"] / 2 for s in xs)
hi_x = max(s["x1"] if s["shape"] == "box" else s.get("cx", 0) + s["dia"] / 2 for s in xs)
lo_z, hi_z = min(s["z0"] for s in xs), max(s["z1"] for s in xs)
check("the solid spans 32.3 along the tabs, as TowerPro's E says", near(hi_x - lo_x, 32.3), hi_x - lo_x)
check("it is 30.3 tall, as TowerPro's A says (a check between sources)", near(hi_z - lo_z, 30.3), hi_z - lo_z)
check("it has six steps: case, tabs, boss, spline and two hole cuts",
      [s["op"] for s in steps] == ["add"] * 4 + ["cut"] * 2 and len(steps) == 6)
ifc = {i["name"]: i for i in pl.solid_spec("towerpro-sg90", SG["revision"])["interfaces"]}
check("the case is the box x -16.9 to 5.8 (shaft end), y +-6.1, z -17 to 7.01",
      (steps[0]["x0"], steps[0]["x1"], steps[0]["y0"], steps[0]["y1"], steps[0]["z0"]) == (-16.9, 5.8, -6.1, 6.1, -17)
      and near(steps[0]["z1"], 7.01), steps[0])
check("the tabs are the box x -21.7 to 10.6, z 0 to 1.524", (steps[1]["x0"], steps[1]["x1"], steps[1]["z0"], steps[1]["z1"])
      == (-21.7, 10.6, 0, 1.524), steps[1])
check("interfaces: shaft, seat, two holes", sorted(ifc) == ["mount_hole_1", "mount_hole_2", "seat", "shaft"])
check("the shaft axis is +Z through the origin, on the boss top (z 10)",
      ifc["shaft"]["axis"] == [0, 0, 1] and ifc["shaft"]["origin"][:2] == [0, 0] and near(ifc["shaft"]["origin"][2], 10))
check("the seat is the tab underside z 0, pointing out of the servo (-Z)",
      ifc["seat"]["origin"] == [0, 0, 0] and ifc["seat"]["axis"] == [0, 0, -1])
check("the two holes are at x -20.2 and 9.1 on the tab's top", near(ifc["mount_hole_1"]["origin"][0], -20.2)
      and near(ifc["mount_hole_2"]["origin"][0], 9.1) and near(ifc["mount_hole_1"]["origin"][2], 1.524))
check("a body step with a made-up key is refused",
      pl._check_body("x", [{"op": "add", "shape": "box", "x0": 0, "x1": 1, "y0": 0, "y1": 1, "z0": 0, "z1": 1, "q": 2}], {}))
check("a box with x1 below x0 is refused",
      pl._check_body("x", [{"op": "add", "shape": "box", "x0": 2, "x1": 1, "y0": 0, "y1": 1, "z0": 0, "z1": 1}], {}))

section("the horn set: only what is dimensioned")
check("SparkFun's lengths: single 17.78, double 28.804, cross 19.355, circle R 9.792",
      (v(HORN, "single_arm_length"), v(HORN, "double_arm_length"), v(HORN, "cross_span"), v(HORN, "circle_radius"))
      == (17.78, 28.804, 19.355, 9.792))
check("no hub diameter, pitch or hole size is entered (no drawing read gives one)",
      not [n for n in HORN["params"] if any(w in n for w in ("hub", "pitch", "hole"))])
check("the note says what was not found", "hub diameter" in HORN["notes"] and "hole pitch" in HORN["notes"])

section("NEMA 17: the solid")
check("body length 25 and shaft length 20, Bondtech's own, single-source",
      v(N17, "body_length") == 25 and v(N17, "shaft_length") == 20
      and N17["params"]["body_length"]["status"] == N17["params"]["shaft_length"]["status"] == "single-source")
check("the face values are as before: 42.3, 31, 22, 5", (v(N17, "body_square"), v(N17, "hole_spacing"), v(N17, "pilot_dia"),
                                                        v(N17, "shaft_dia")) == (42.3, 31.0, 22.0, 5.0))
nsteps = pl.solid_spec("nema17-42-frame", N17["revision"])["steps"]
check("body: a 42.3 square from z -25 to 0, a pilot 22 x 2, a shaft 5 x 20, four M3 holes 4.5 deep",
      nsteps[0]["x1"] - nsteps[0]["x0"] == 42.3 and (nsteps[0]["z0"], nsteps[0]["z1"]) == (-25, 0)
      and (nsteps[1]["dia"], nsteps[1]["z1"]) == (22.0, 2.0) and (nsteps[2]["dia"], nsteps[2]["z1"]) == (5.0, 20)
      and [s["op"] for s in nsteps[3:]] == ["cut"] * 4 and all(s["z0"] == -4.5 for s in nsteps[3:]))
check("the cut holes are at +-15.5 each way", sorted((s["cx"], s["cy"]) for s in nsteps[3:])
      == [(-15.5, -15.5), (-15.5, 15.5), (15.5, -15.5), (15.5, 15.5)])
check("the chamfer is NOT entered and the notes say why", "chamfer" in N17["notes"] and "no size" in N17["notes"])
check("a mounting-face seat points +Z, toward the plate",
      next(i for i in N17["interfaces"] if i["name"] == "mounting_face")["frame"]["axis"] == [0, 0, 1])
check("the four hole interfaces and the pilot and shaft are kept",
      [i["name"] for i in N17["interfaces"]] == ["mounting_face", "pilot", "shaft"] + [f"mount_hole_{k}" for k in (1, 2, 3, 4)])

raise SystemExit(report(min_checks=32))
