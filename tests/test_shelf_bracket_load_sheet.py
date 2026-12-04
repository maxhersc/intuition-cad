"""The shelf-bracket-load acceptance sheet, and the scorer's beam arithmetic.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/shelf-bracket-load.json`
the sheet (NOT `shelf-bracket.json`, baseline brief 5's gusseted L bracket).
Three things are pinned, and each check was broken on purpose (the mutation is
named in the commit that added it):

* the sheet loads through the REAL scorer, names its brief, asks for its nine
  items in order, and every number in it is the brief's (the load, the
  material the BRIEF states, the limits) and says so;
* the pure arithmetic (the section's moments, a section with a hole, a
  cantilever's tip and stress) needs no FreeCAD and is checked first against
  textbook closed forms;
* with FreeCAD (SKIPS otherwise): two bars whose beam numbers are worked by
  hand are measured to a percent (`calib_bar`, `calib_tube`), a hand-made
  bracket (`_shelf_bracket_load_fixture.py`) passes all nine items, and each of
  11 variants, built to break one thing, fails the item that names it and no
  other (two inherent cascades are named below).
"""
import copy
import os
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

from benchmark import briefs, measure, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "shelf-bracket-load.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["shelf-bracket-load"]
check("the brief is named shelf-bracket-load, like the sheet's file and the brief's key",
      sheet["brief"] == "shelf-bracket-load" == SHEET_PATH.stem
      and "shelf-bracket-load" in briefs.BRIEFS)
check("it does not touch baseline brief 5: shelf-bracket.json is still its own sheet",
      scorer.load_sheet(ROOT / "benchmark" / "sheets" / "shelf-bracket.json")["brief"]
      == "shelf-bracket" and "shelf-bracket" not in briefs.BRIEFS)
check("eight items, up to 16 allowed, the note and sources written down",
      len(items) == 8 and sheet["max_items"] == 16 and sheet["note"]
      and set(sheet["sources"]) >= {"material", "load", "limits"}, len(items))
check("the eight items, in the brief's order (the wall the brief no longer states "
      "went on 2026-12-04, BENCHMARK_SPECS.md)",
      IDS == ["one-piece", "reach", "flat-back", "screws", "screw-heads",
              "deflection", "stress", "print-bed"], IDS)
check("each is scored as the plan says",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/bodies", "size/depth", "size/wall_contact", "count/holes",
          "clearance/edge_distance", "size/cantilever", "size/cantilever",
          "size/envelope"])
check("the sheet is as built (the brief states the frame); nothing is blocked or visual",
      "frame" not in sheet and all("blocked" not in i and i["kind"] != "visual"
                                   for i in items))

section("Every number is the brief's, and the brief states its own material")
for k in ("deflection", "stress"):
    c = ITEM[k]
    check(f"{k}: 49.05 N (5 kg x 9.81) at 200 mm, PETG as E = 2 GPa and 40 MPa yield",
          c["load_n"] == 49.05 == round(5 * 9.81, 2) and c["load_at_mm"] == 200
          and c["e_gpa"] == 2 and c["yield_mpa"] == 40 and c["wall_at_mm"] == 0
          and (c["axis"], c["up"]) == ("X", "Z"))
check("the brief says them: 5 kg, 200 mm deep, 2 mm, E = 2 GPa, 40 MPa, half of it",
      all(w in BRIEF for w in ("5 kg", "200 mm", "2 mm", "E = 2 GPa", "40 MPa",
                               "half of")), BRIEF)
check("deflection is at most 2 mm; stress at most half of yield (20 MPa)",
      ITEM["deflection"]["max_mm"] == 2 and ITEM["stress"]["max_fraction_of_yield"] == 0.5
      and ITEM["deflection"]["check"] == "deflection" and ITEM["stress"]["check"] == "stress")
check("150 mm of reach, a 40 x 40 mm flat back, the 220 x 220 bed and 250 mm; no wall "
      "item and no wall in the brief",
      ITEM["reach"]["min_mm"] == 150 and ITEM["flat-back"]["min_area_mm2"] == 40 * 40
      and "wall" not in ITEM and "thinner" not in BRIEF
      and ITEM["print-bed"]["bed_mm"] == [220, 220]
      and ITEM["print-bed"]["max_height_mm"] == 250
      and all(w in BRIEF for w in ("150 mm", "40 mm", "220 × 220 mm", "250 mm")))
check("two 4 mm screws with 8 mm heads: holes 4.2 to 7 mm, rims 4 mm (the head's radius) from an edge",
      ITEM["screws"]["min"] == 2 and ITEM["screws"]["diameter_mm"] == [4.2, 7.0]
      and ITEM["screws"]["through"] is True and ITEM["screw-heads"]["min_mm"] == 4
      and "4 mm" in BRIEF and "8 mm" in BRIEF)
check("the brief is one paragraph of plain words",
      "\n" not in BRIEF and BRIEF.startswith("A wall shelf bracket")
      and BRIEF.endswith("and be at most 250 mm tall."), BRIEF)

# ═════════════════════════════════════════════════════════════════════════════
section("The validator refuses a malformed beam item")


def broken(item_id, **change):
    s = copy.deepcopy(sheet)
    next(i for i in s["items"] if i["id"] == item_id).update(change)
    return scorer.validate(s)


def without(item_id, *keys):
    s = copy.deepcopy(sheet)
    item = next(i for i in s["items"] if i["id"] == item_id)
    for k in keys:
        del item[k]
    return scorer.validate(s)


check("the sheet itself validates", scorer.validate(sheet) == [])
check("a cantilever needs its load, its material and which check it is",
      all(any(k in p for p in without("deflection", k))
          for k in ("load_n", "e_gpa", "yield_mpa", "check", "load_at_mm", "wall_at_mm")))
check("...the check is deflection or stress, and the numbers are above zero",
      any("check" in p for p in broken("stress", check="strength"))
      and any("e_gpa" in p for p in broken("stress", e_gpa=0))
      and any("max_fraction_of_yield" in p for p in broken("stress", max_fraction_of_yield=1.5)))
check("the beam axis and the up axis are letters; a flat back is a face",
      any("axis" in p for p in broken("deflection", axis="W"))
      and any("face" in p for p in broken("flat-back", face="X"))
      and any("min_area_mm2" in p for p in without("flat-back", "min_area_mm2")))
check("a depth item needs its axis, origin and minimum",
      any("from_mm" in p for p in without("reach", "from_mm"))
      and any("unknown fields" in p for p in broken("reach", ceiling_mm=5)))

# ═════════════════════════════════════════════════════════════════════════════
section("The beam arithmetic (no FreeCAD)")


def rect(u0, v0, u1, v1):
    return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]


sec = measure.section_properties([rect(-10, 0, 10, 30)])
check("a 20 x 30 rectangle: area 600, centroid 15, I = b h^3 / 12 = 45000",
      abs(sec["area"] - 600) < 1e-9 and abs(sec["centroid_v"] - 15) < 1e-9
      and abs(sec["i"] - 45000) < 1e-6 and sec["vmin"] == 0 and sec["vmax"] == 30, sec)
rev = measure.section_properties([list(reversed(rect(-10, 0, 10, 30)))])
check("...the same wound the other way", abs(rev["i"] - 45000) < 1e-6)
tube = measure.section_properties([rect(-10, 0, 10, 30), rect(-5, 7, 5, 23)])
check("a hole inside is subtracted: (20 x 30^3 - 10 x 16^3) / 12 = 41586.7, and the "
      "extreme fibres stay the outer ones",
      abs(tube["i"] - (20 * 27000 - 10 * 4096) / 12) < 1e-6 and tube["vmax"] == 30
      and abs(tube["area"] - (600 - 160)) < 1e-9, tube)
two = measure.section_properties([rect(-5, 0, 5, 10), rect(-5, 30, 5, 40)])
check("two separate pieces are one section: parallel axes, 2 x (10 x 10^3/12 + 100 x 15^2) "
      "= 46666.7 about the middle",
      abs(two["i"] - 2 * (10 * 1000 / 12 + 100 * 225)) < 1e-6 and abs(two["centroid_v"] - 20) < 1e-9)
nested = measure.section_properties([rect(-20, 0, 20, 40), rect(-15, 5, 15, 35),
                                     rect(-5, 15, 5, 25)])
check("an island inside a hole is material again (even and odd depth)",
      abs(nested["area"] - (1600 - 900 + 100)) < 1e-9, nested)
check("a section with no area is None, not a division by zero",
      measure.section_properties([rect(0, 0, 10, 10), rect(0, 0, 10, 10)]) is None)

E = 2000.0
h, n = 200.0 / 200, 200
stations = [((k + 0.5) * h, h, 45000.0, 15.0) for k in range(n)]
tip, (stress, at) = measure.cantilever_numbers(stations, 49.05, 200.0, E)
check("a uniform bar: tip = F L^3 / (3 E I) = 1.4533 mm and stress F L c / I = 3.27 MPa "
      "(at the first station)",
      abs(tip - 49.05 * 200 ** 3 / (3 * E * 45000)) < 2e-4 and abs(tip - 1.4533) < 1e-3
      and abs(stress - 49.05 * 199.5 * 15 / 45000) < 1e-9 and at == 0.5, (tip, stress, at))
taper = [((k + 0.5) * h, h, 45000.0 * (1 - 0.5 * (k + 0.5) / n), 15.0) for k in range(n)]
tip2, _ = measure.cantilever_numbers(taper, 49.05, 200.0, E)
check("a section that shrinks away from the wall is MORE flexible than its root "
      "(the root's closed form reads it too stiff, which is why the sheet integrates)",
      tip2 > tip * 1.1, (tip, tip2))
short = [((k + 0.5) * 0.5, 0.5, 45000.0, 15.0) for k in range(100)]
tip3, _ = measure.cantilever_numbers(short, 49.05, 200.0, E)
check("a part that ends at 50 mm under a load at 200 mm reads the rigid shelf beyond: "
      "unit load y = F ((L)^3 - (L - 50)^3) / (3 E I)",
      abs(tip3 - 49.05 * (200 ** 3 - 150 ** 3) / (3 * E * 45000)) < 1e-3, tip3)

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with: " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=36))

TMP = Path(tempfile.mkdtemp(prefix="athena-bracket-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_shelf_bracket_load_fixture.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}

section("The fixtures were built")
check("a good bracket, 10 variants and 2 calibration bars, each a STEP",
      len(RUNS) == 13 and "bracket_good" in RUNS and "calib_bar" in RUNS, sorted(RUNS))

section("The beam numbers agree with the textbook, on bars worked by hand")
CAL = dict(ITEM["deflection"], id="cal-defl", max_mm=2)
CAL_S = dict(ITEM["stress"], id="cal-stress")
alone = {k: v for k, v in sheet.items() if k not in ("items", "figures")}
cal = scorer.score_many([(dict(alone, items=[CAL, CAL_S]), RUNS[n] / "part.step", None)
                         for n in ("calib_bar", "calib_tube")])
bar, hollow = (c["items"][0] for c in cal)
check("a 20 x 30 bar 200 mm long: tip 1.4533 mm (to 0.5 %), stress 3.27 MPa, and it "
      "passes a 2 mm limit",
      bar["result"] == "pass" and abs(bar["measured"]["tip_mm"] - 1.4533) < 0.0073
      and abs(bar["measured"]["max_stress_mpa"] - 3.27) < 0.04, bar["measured"])
check("...its root section is the bar's own: I = 45000, c = 15, and the closed form on it "
      "is the same tip",
      abs(bar["measured"]["root_section"]["i_mm4"] - 45000) < 1
      and abs(bar["measured"]["root_section"]["uniform_tip_mm"] - 1.4533) < 0.001)
check("a bar with a 10 x 16 hole along it: I = 41586.7, tip 1.5726 mm: the hole is left out",
      abs(hollow["measured"]["root_section"]["i_mm4"] - 41586.7) < 5
      and abs(hollow["measured"]["tip_mm"] - 1.5726) < 0.008, hollow["measured"])
check("the result carries the formula and every assumption, in words",
      "sum F (L - s)^2 h / (E I(s))" in bar["measured"]["formula"]
      and len(bar["measured"]["assumptions"]) == 5
      and any("E = 2 GPa" in a and "brief" in a for a in bar["measured"]["assumptions"]))
TIGHT = dict(ITEM["deflection"], id="tight", max_mm=1.0)
tight = scorer.score(dict(alone, items=[TIGHT]), RUNS["calib_bar"] / "part.step")["items"][0]
check("the same bar under a 1 mm limit fails, and says by how much",
      tight["result"] == "fail" and "1.45 mm" in tight["why"] and "over 1" in tight["why"],
      tight["why"])

section("The hand-made bracket passes all eight items")
good = scorer.score(sheet, RUNS["bracket_good"] / "part.step")
got = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 8 == good["measured_items"],
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})
check("one piece that reaches 180 mm, with a 5900 mm2 flat back and four 5 mm holes",
      got["one-piece"]["measured"]["count"] == 1
      and got["reach"]["measured"]["depth_mm"] == 180.0
      and abs(got["flat-back"]["measured"]["area_mm2"] - 5921.5) < 1
      and got["screws"]["measured"]["diameters_mm"] == [5.0] * 4)
check("every screw rim is 5.5 mm or more from an edge",
      got["screw-heads"]["measured"]["min_mm"] >= 5.4, got["screw-heads"]["measured"])
check("under 49.05 N the tip sinks 0.95 mm and the stress is 6.1 MPa at 163 mm from the wall, "
      "both with margin; the root's own closed form is 0.013 mm (the plate: why the "
      "sheet integrates)",
      abs(got["deflection"]["measured"]["tip_mm"] - 0.947) < 0.03
      and abs(got["stress"]["measured"]["max_stress_mpa"] - 6.13) < 0.2
      and got["deflection"]["measured"]["root_section"]["uniform_tip_mm"] < 0.02,
      got["deflection"]["measured"])
check("the bracket is 180 x 60 x 100 mm",
      got["print-bed"]["measured"]["extents_mm"] == [[180.0, 60.0, 100.0]])
check("the figures are its volume and the deflection and stress items' own numbers, "
      "compared and not judged",
      set(good["figures"]) == {"material_mm3", "sag_mm", "stress_mpa"}
      and good["figures"]["sag_mm"] == got["deflection"]["measured"]["tip_mm"]
      and good["figures"]["stress_mpa"] == got["stress"]["measured"]["max_stress_mpa"]
      and good["figures"]["material_mm3"] > 0, good["figures"])

section("Each variant fails the item that names what was broken")
#: variant -> the items it must fail, and no others. The two inherent cascades:
#: with no gusset the same arm fails stiffness and strength together.
BROKEN = {
    "bracket_plain_arm": ["deflection", "stress"],
    "bracket_short": ["reach"],
    "bracket_one_screw": ["screws"],
    "bracket_small_holes": ["screws"],
    "bracket_blind_holes": ["screws"],
    "bracket_edge_holes": ["screw-heads"],
    "bracket_long": ["print-bed"],
    "bracket_off_wall": ["flat-back"],
    "bracket_two_pieces": ["one-piece"],
}
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None) for v in BROKEN])
SCORED = dict(zip(BROKEN, scored))
for variant, ids in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    failed = sorted(k for k, v in res.items() if v == "fail")
    check(f"{variant}: fails {ids} and nothing else, and nothing is unmeasured",
          failed == sorted(ids) and "could_not_measure" not in res.values(), res)
    check(f"{variant}: the sheet is not a pass", SCORED[variant]["pass"] is False)


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


plain = item_of("bracket_plain_arm", "deflection")["measured"]
check("an 8 mm arm with no gusset sinks 46 mm (the hand figure for a uniform 30 x 8 arm "
      "is 51 mm from the wall; here the plate stiffens the first 6 mm) and reaches "
      "29 MPa where 20 is the limit",
      abs(plain["tip_mm"] - 46.04) < 0.5
      and abs(item_of("bracket_plain_arm", "stress")["measured"]["max_stress_mpa"] - 29.4) < 0.5,
      plain)
check("the stress of the plain arm is at the root of the arm, 8 mm from the wall",
      item_of("bracket_plain_arm", "stress")["measured"]["stress_at_mm_from_wall"] < 10)
check("a 120 mm arm says it reaches 120, under 150, and is still stiff enough",
      "120.0 mm" in item_of("bracket_short", "reach")["why"]
      and item_of("bracket_short", "deflection")["result"] == "pass")
check("an arm that ends before the load is read as a rigid shelf from there, and says so",
      "rigid" in item_of("bracket_short", "deflection")["measured"].get("note", ""))
check("one screw hole is a count of 1; 3 mm holes and blind holes are a count of 0 (the "
      "diameter and the through test each remove them)",
      item_of("bracket_one_screw", "screws")["why"] == "1, fewer than 2"
      and item_of("bracket_small_holes", "screws")["why"] == "0, fewer than 2"
      and item_of("bracket_blind_holes", "screws")["why"] == "0, fewer than 2")
check("holes 3.6 mm from the edge say so",
      "3.60 mm" in item_of("bracket_edge_holes", "screw-heads")["why"])
thin = scorer.score(sheet, RUNS["bracket_thin"] / "part.step")
check("a 2 mm lip passes every item now that the brief states no wall",
      thin["pass"], {x["id"]: x["result"] for x in thin["items"]})
WALL = {"id": "wall", "kind": "wall", "of": "min", "min_mm": 3,
        "says": "the dropped item, kept as a measurement of the scorer"}
lip = scorer.score(dict(alone, items=[WALL]), RUNS["bracket_thin"] / "part.step")["items"][0]
check("the wall measurement stays in the scorer: the lip still reads 2.00 mm",
      "2.00 mm" in lip["why"], lip["why"])
check("a bracket 10 mm off the wall has no flat face there and says how far it is",
      "10.0 mm off" in item_of("bracket_off_wall", "flat-back")["why"])
check("a gusset left a separate solid is 2 bodies, and the beam is read across both",
      item_of("bracket_two_pieces", "one-piece")["why"] == "2, not 1"
      and item_of("bracket_two_pieces", "deflection")["result"] == "pass")

section("Each limit can fail alone, on the good bracket")
STRESS_TIGHT = dict(ITEM["stress"], max_fraction_of_yield=0.1)      # 4 MPa
DEFL_TIGHT = dict(ITEM["deflection"], max_mm=0.5)
a = scorer.score(dict(alone, items=[STRESS_TIGHT]), RUNS["bracket_good"] / "part.step")["items"][0]
b = scorer.score(dict(alone, items=[DEFL_TIGHT]), RUNS["bracket_good"] / "part.step")["items"][0]
check("a tighter stress limit (4 MPa) and a tighter tip limit (0.5 mm) each fail the good bracket on its own",
      a["result"] == "fail" and "over 4" in a["why"] and b["result"] == "fail"
      and "over 0.5" in b["why"], (a["why"], b["why"]))

raise SystemExit(report(min_checks=65))
