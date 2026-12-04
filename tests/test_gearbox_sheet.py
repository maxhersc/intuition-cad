"""The gearbox acceptance sheet, and the scorer's gear measurements.

`benchmark/briefs.py` holds the brief, `benchmark/sheets/gearbox.json` the
sheet. Three things are pinned, and each check was broken on purpose (the
mutation is named in the commit that added it):

* the sheet loads through the REAL scorer, names its brief, asks for its seven
  items in order, and every number in it is the brief's or says it is the
  sheet's own; since 2026-12-04 (`BENCHMARK_SPECS.md`) neither the brief nor
  the sheet asks for two stages or a housing wall (the gear count and the wall
  measurements stay in the scorer and are tested here as items of their own),
  and the material is a figure;
* the pure arithmetic (a tooth count from a section's outline, a pitch radius,
  which gears mesh, the train and its ratio) needs no FreeCAD and is checked
  first on outlines built here;
* with FreeCAD (SKIPS otherwise): a hand-made two-stage box
  (`_gearbox_fixture.py`, involute teeth cut from the textbook formulas)
  passes all seven items, and each of 9 variants, built to break one thing,
  fails the item that names it and the items that follow from it (the
  cascades are named below); a 1.5 mm floor passes.
"""
import copy
import math
import os
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from _harness import ROOT, check, report, section

from benchmark import briefs, measure, scorer

SHEET_PATH = ROOT / "benchmark" / "sheets" / "gearbox.json"

# ═════════════════════════════════════════════════════════════════════════════
section("The sheet loads through the real scorer")

sheet = scorer.load_sheet(SHEET_PATH)
items = sheet["items"]
IDS = [i["id"] for i in items]
ITEM = {i["id"]: i for i in items}
BRIEF = briefs.BRIEFS["gearbox"]
check("the brief is named gearbox, like the sheet's file and the brief's key",
      sheet["brief"] == "gearbox" == SHEET_PATH.stem and "gearbox" in briefs.BRIEFS)
check("seven items, up to 16 allowed, the note and sources written down",
      len(items) == 7 and sheet["max_items"] == 16 and sheet["note"]
      and set(sheet["sources"]) >= {"numbers", "tolerances"}, len(items))
check("the seven items, in the brief's order",
      IDS == ["revolute-joints", "gear-joints", "meshing", "ratio",
              "shafts-out", "no-collision", "print-bed"], IDS)
check("each is scored as the plan says",
      [f"{i['kind']}/{i['of']}" for i in items]
      == ["count/joints", "position/gear_joints", "position/gear_mesh",
          "size/gear_ratio", "size/shaft_ends", "motion/gear_turn",
          "size/envelope"])
check("nothing on the sheet asks HOW the box is built: no gear count (stages), no wall",
      "gears" not in IDS and "wall" not in {i["kind"] for i in items}
      and "two stages" not in BRIEF and "thinner" not in BRIEF)
check("one figure, the material, measured for itself and judged by no limit",
      [f["name"] for f in sheet["figures"]] == ["material_mm3"]
      and sheet["figures"][0]["measure"] == {"kind": "size", "of": "volume"})
check("nothing is in a named frame, blocked or visual (the brief gives every number)",
      "frame" not in sheet and "bodies" not in sheet and "refs" not in sheet
      and all("blocked" not in i and i["kind"] != "visual" for i in items))

section("Every number is the brief's, and the sheet says which are its own")
check("nine to one within 5 %: ratio 9, tolerance 0.05",
      ITEM["ratio"]["ratio"] == 9 and ITEM["ratio"]["tol_rel"] == 0.05
      and "nine to one" in BRIEF and "5 %" in BRIEF)
check("shafts out by 10 mm, half a turn, a 180 x 180 mm bed and 100 mm",
      ITEM["shafts-out"]["min_mm"] == 10 and ITEM["no-collision"]["turn_deg"] == 180
      and ITEM["print-bed"]["bed_mm"] == [180, 180] and ITEM["print-bed"]["max_height_mm"] == 100
      and all(w in BRIEF for w in ("at least 10 mm", "half a turn",
                                   "180 × 180 mm", "100 mm tall")))
check("at least two revolute joints (the input and the output: one stage or more)",
      ITEM["revolute-joints"]["min"] == 2
      and ITEM["revolute-joints"]["motion"] == "revolute")
check("the sheet's own tolerances are written as such: 0.6 mm mesh, 0.5 mm joint, 7.5 deg, 1 mm3",
      ITEM["meshing"]["tol_mm"] == 0.6 and ITEM["gear-joints"]["tol_mm"] == 0.5
      and ITEM["no-collision"]["step_deg"] == 7.5 and ITEM["no-collision"]["max_mm3"] == 1
      and "0.6 mm" in sheet["sources"]["tolerances"] and "7.5 degree" in sheet["sources"]["tolerances"])
check("the brief is one paragraph of plain words: no coordinate, no tooth count, no module",
      "\n" not in BRIEF and BRIEF.startswith("A 3D-printed spur gearbox")
      and BRIEF.endswith("and be at most 100 mm tall.")
      and not any(w in BRIEF.lower() for w in ("module", "teeth", "pitch", "x =", "coordinate")),
      BRIEF)
check("the brief asks for separate parts and revolute joints, as the robot arm's does",
      "separate parts" in BRIEF and "revolute joint" in BRIEF)

# ═════════════════════════════════════════════════════════════════════════════
section("The validator refuses a malformed gear item")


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
#: The items the sheet no longer asks for (2026-12-04): their measurements stay
#: in the scorer, for a brief that states them, and are tested here alone.
DROPPED = {
    "gears": {"id": "gears", "says": "at least four gears", "kind": "count", "of": "gears", "min": 4},
    "wall": {"id": "wall", "says": "no housing wall thinner than 2.5 mm",
             "kind": "wall", "of": "min", "min_mm": 2.5, "part": "grounded"},
}


def with_dropped(item_id, drop=(), **change):
    s = copy.deepcopy(sheet)
    item = dict(DROPPED[item_id], **change)
    for k in drop:
        del item[k]
    s["items"].append(item)
    return scorer.validate(s)


check("a gear count says equals, min or max",
      not with_dropped("gears")
      and any("equals, min or max" in p for p in with_dropped("gears", drop=("min",))))
check("a ratio needs the ratio, above zero; its tolerance is a fraction",
      any("ratio" in p for p in without("ratio", "ratio"))
      and any("ratio" in p for p in broken("ratio", ratio=0))
      and any("tol_rel" in p for p in broken("ratio", tol_rel=2)))
check("a turn needs its angle and its step; a wall's part is only 'grounded'",
      any("turn_deg" in p for p in without("no-collision", "turn_deg"))
      and any("step_deg" in p for p in without("no-collision", "step_deg"))
      and any("part" in p for p in with_dropped("wall", part="housing")))
check("a shaft item needs its minimum; an unknown field is refused",
      any("min_mm" in p for p in without("shafts-out", "min_mm"))
      and any("unknown fields" in p for p in broken("meshing", module=2)))

# ═════════════════════════════════════════════════════════════════════════════
section("The tooth arithmetic (no FreeCAD)")


def wheel(n, tip, root, rotate=0.0, comb=False, centre=(5.0, -3.0)):
    """A star-shaped toothed outline: *n* trapezoid teeth between *root* and *tip*."""
    pts = []
    for k in range(n):
        c = rotate + 2 * math.pi * k / n
        w = 2 * math.pi / n
        for f, r in ((-0.5, root), (-0.2, tip), (0.2, tip), (0.5, root)):
            a = c + f * w
            pts.append((centre[0] + r * math.cos(a), centre[1] + r * math.sin(a)))
    return pts


outline = wheel(12, 14.0, 9.5)
ctr, area = measure.polygon_centroid(outline)
check("the centroid of a 12-tooth outline is its centre, and a clockwise one has a negative area",
      abs(ctr[0] - 5.0) < 1e-6 and abs(ctr[1] + 3.0) < 1e-6 and area > 0
      and measure.polygon_centroid(list(reversed(outline)))[1] < 0)
radii = measure.polar_radii(outline, ctr)
tooth = measure.count_teeth(radii)
check("12 teeth, a tip of 14 and a root of 9.5 are read back from the outline's radii",
      tooth[0] == 12 and abs(tooth[2] - 14.0) < 0.05 and abs(tooth[3] - 9.5) < 0.05, tooth)
cw = measure.count_teeth(measure.polar_radii(list(reversed(outline)), ctr))
check("...whichever way the outline is wound", cw[0] == 12, cw)
check("a wheel of 36 teeth, started anywhere, is 36",
      measure.count_teeth(measure.polar_radii(wheel(36, 38.0, 33.5, rotate=0.37),
                                              (5.0, -3.0)))[0] == 36)
check("a plain disc has no teeth (no relief); a 4-tooth cross and a rectangle are not gears (fewer than 8)",
      measure.count_teeth([10.0] * 2880) is None
      and measure.count_teeth(measure.polar_radii(wheel(4, 14.0, 9.5), (5.0, -3.0))) is None
      and measure.count_teeth(measure.polar_radii(
          [(-20, -10), (20, -10), (20, 10), (-20, 10)], (0.0, 0.0))) is None)
uneven = [r for r in radii]
for k in range(0, 700):
    uneven[k] = 9.5
check("teeth that are not evenly spaced are not a gear",
      measure.count_teeth(uneven) is None)
comb = [12.0 + 1.5 * math.cos(2 * math.pi * 20 * k / 2880) for k in range(2880)]
for k in range(2880):
    comb[k] += 6.0 * (1 + math.cos(2 * math.pi * k / 2880 * 2)) / 2
check("a section across a row of teeth (a ripple on a lump) is not a gear: its peaks "
      "do not all reach the tip circle", measure.count_teeth(comb) is None)
check("an outline that does not go once round its centre has no radii",
      measure.polar_radii(outline, (500.0, 500.0)) is None)

G = {"axis": 2, "lo": 6.0, "hi": 12.0, "centre_uv": (0.0, 0.0), "teeth": 12,
     "pitch_r": 12.0, "median_r": 11.8, "tip_r": 14.0, "root_r": 9.5,
     "module": 2.0, "solid": 0}


def gear(solid, teeth, x, lo=6.0, hi=12.0, axis=2, m=2.0):
    return dict(G, solid=solid, teeth=teeth, centre_uv=(x, 0.0), lo=lo, hi=hi,
                axis=axis, pitch_r=m * teeth / 2.0, module=m,
                tip_r=m * teeth / 2.0 + m, root_r=m * teeth / 2.0 - 1.25 * m)


train = [gear(0, 12, 0.0), gear(1, 36, 48.0), gear(1, 12, 48.0, 14, 20), gear(2, 36, 96.0, 14, 20)]
mesh = measure.gear_meshes(train, 0.6)
check("12 and 36 teeth 48 mm apart mesh, and so do the next stage's; the two on one shaft do not",
      [(i, j) for i, j, _, _ in mesh] == [(0, 1), (2, 3)], mesh)
check("a centre distance 0.5 mm over the pitch radii's sum still meshes (printed gears run loose), "
      "and 0.7 mm over does not",
      len(measure.gear_meshes([gear(0, 12, 0.0), gear(1, 36, 48.5)], 0.6)) == 1
      and len(measure.gear_meshes([gear(0, 12, 0.0), gear(1, 36, 48.7)], 0.6)) == 0)
check("gears of different module do not mesh, nor ones on different layers, nor on different axes",
      len(measure.gear_meshes([gear(0, 12, 0.0), gear(1, 36, 48.0, m=1.5)], 0.6)) == 0
      and len(measure.gear_meshes([gear(0, 12, 0.0), gear(1, 36, 48.0, 20, 26)], 0.6)) == 0
      and len(measure.gear_meshes([gear(0, 12, 0.0), gear(1, 36, 48.0, axis=0)], 0.6)) == 0)
near = measure.best_partner([gear(0, 12, 0.0), gear(1, 36, 51.0)], 0)
check("a gear that meshes with nothing says how far its nearest partner is: +3.0 mm",
      near[0] == 1 and abs(near[1] - 3.0) < 1e-9, near)


def fake(gears):
    return SimpleNamespace(cache={"gears": gears}, machine=None, joints=None, state=None,
                           model=SimpleNamespace(solids=[]))


t = measure.gear_train(fake(train), 0.6)
check("two 3:1 stages are one path, 9:1, the input being the faster end",
      t["problems"] == [] and abs(t["ratio"] - 9.0) < 1e-9
      and {t["input"], t["output"]} == {"body 0", "body 2"} and t["input"] == "body 0"
      and len(t["steps"]) == 2, t)
backwards = [gear(0, 36, 0.0), gear(1, 12, 48.0)]
t2 = measure.gear_train(fake(backwards), 0.6)
check("a 36 driving a 12 is a step-up of 3: the faster end is the input, whichever it is listed first",
      abs(t2["ratio"] - 3.0) < 1e-9 and t2["input"] == "body 1", t2)
idle = [gear(0, 12, 0.0), gear(1, 18, 30.0), gear(2, 36, 84.0)]
t3 = measure.gear_train(fake(idle), 0.6)
check("an idler between them changes nothing but the direction: 12 to 36 is 3:1",
      abs(t3["ratio"] - 3.0) < 1e-9 and t3["problems"] == [], t3)
two_trains = train[:2] + [gear(5, 20, 300.0), gear(6, 20, 340.0)]
check("two separate trains are not one; a loose gear is named",
      any("separate trains" in p for p in measure.gear_train(fake(two_trains), 0.6)["problems"])
      and any("meshes with nothing" in p for p in
              measure.gear_train(fake(train[:2] + [gear(7, 20, 500.0)]), 0.6)["problems"]))
fork = [gear(0, 12, 0.0), gear(1, 36, 48.0), gear(2, 36, -48.0),
        dict(gear(3, 36, 0.0), centre_uv=(0.0, 48.0))]
check("a shaft meshing three others is a branch, not a path",
      any("drives two others" in p for p in measure.gear_train(fake(fork), 0.6)["problems"]))
check("no gears is a problem in words",
      measure.gear_train(fake([]), 0.6)["problems"] == ["the part has no gears"])
box = measure.Box([0, 0, 0], [10, 10, 10])
sw = measure._swept_box(box, "z", (5.0, 5.0, 0.0))
check("a box turned about a vertical line through its middle sweeps a box 7.07 mm round it",
      abs(sw.lo[0] - (5 - 5 * math.sqrt(2))) < 1e-9 and sw.lo[2] == 0 and sw.hi[2] == 10)

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with: " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=33))

TMP = Path(tempfile.mkdtemp(prefix="athena-gearbox-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_gearbox_fixture.py")],
               env=env, capture_output=True, timeout=900, cwd=str(TMP))
RUNS = {p.name: p for p in FIX.iterdir() if (p / "part.step").is_file()}

section("The fixtures were built")
check("a good box and 11 variants, each a run folder",
      len(RUNS) == 12 and "gb_good" in RUNS
      and all((p / "joints.json").is_file() and (p / "state.json").is_file()
              for p in RUNS.values()), sorted(RUNS))


def machine(name):
    return {"joints": RUNS[name] / "joints.json", "state": RUNS[name] / "state.json"}


section("The hand-made box passes all seven items")
good = scorer.score_run(sheet, RUNS["gb_good"])
got = {r["id"]: r for r in good["items"]}
check("every item passes and the sheet is a pass",
      good["pass"] and good["passed"] == 7 == good["measured_items"],
      {k: (v["result"], v.get("why")) for k, v in got.items() if v["result"] != "pass"})
alone = {k: v for k, v in sheet.items() if k not in ("items", "figures")}


def dropped(variant, item_id):
    return scorer.score(dict(alone, items=[DROPPED[item_id]]), RUNS[variant] / "part.step",
                        **machine(variant))["items"][0]


found = dropped("gb_good", "gears")["measured"]["gears"]
check("four gears are found: 12, 36, 12 and 36 teeth, with tip 14 and 38 and root 9.5 and 33.5",
      [g["label"].split("-")[0] for g in found] == ["12", "36", "12", "36"]
      and [g["tip_root_mm"] for g in found] == [[14.0, 9.48], [38.0, 33.5],
                                               [14.0, 9.48], [38.0, 33.5]]
      and all(abs(g["pitch_radius_mm"] - 2.0 * int(g["label"].split("-")[0]) / 2) < 0.02
              for g in found), found)
check("the median radius is reported but is 0.2 mm short of the pitch (backlash)",
      all(0.1 < g["pitch_radius_mm"] - g["median_radius_mm"] < 0.4 for g in found), found)
check("two meshes, each 48.0 mm between centres, 0.0 mm from the pitch radii's sum",
      [m["centre_distance_mm"] for m in got["meshing"]["measured"]["meshes"]] == [48.0, 48.0]
      and all(abs(m["error_mm"]) < 0.01 for m in got["meshing"]["measured"]["meshes"]),
      got["meshing"]["measured"])
check("the train is Input -> Mid -> Output, 9.0:1, input the fast end",
      got["ratio"]["measured"]["ratio"] == 9.0 and got["ratio"]["measured"]["input"] == "Input"
      and got["ratio"]["measured"]["output"] == "Output", got["ratio"]["measured"])
check("each gear's joint is on its axis to 0.001 mm, the compound gear's two on one joint",
      all(j["off_mm"] < 0.001 for j in got["gear-joints"]["measured"]["joints"].values())
      and {j["joint"] for j in got["gear-joints"]["measured"]["joints"].values()}
      == {"input", "mid", "output"})
check("both shafts come out 12 mm; the input turns 180 deg, mid at -1/3 and the output at +1/9",
      got["shafts-out"]["measured"]["out_mm"] == {"Input": 12.0, "Output": 12.0}
      and got["no-collision"]["measured"]["speeds"] == {"Input": 1.0, "Mid": -0.3333, "Output": 0.1111}
      and got["no-collision"]["measured"]["turned_input_deg"] == 180.0
      and got["no-collision"]["measured"]["worst_overlap_mm3"] < 0.5,
      got["no-collision"]["measured"])
check("the housing's wall is 3.0 mm (the dropped wall measurement); gears and shafts are "
      "not read for it", abs(dropped("gb_good", "wall")["measured"]["min_mm"] - 3.0) < 0.01)
check("the material is a figure: every body's volume, judged by no limit",
      good["figures"]["material_mm3"] > 0, good["figures"])

section("Each variant fails the item that names what was broken, and what follows")
FAIL, NM = "fail", "could_not_measure"
#: variant -> {item: result} for every item that is not a pass. The cascades are
#: inherent: gears that do not mesh are no train, so the ratio fails and there
#: is no input to turn or ends to measure; a part with no joint is held still
#: and jams its partner; one stage of 3:1 is the wrong ratio (the stage count
#: is not scored: one stage of 9:1 would pass).
BROKEN = {
    "gb_ratio_7p5": {"ratio": FAIL},
    "gb_far": {"meshing": FAIL, "ratio": FAIL, "shafts-out": NM, "no-collision": NM},
    "gb_rib": {"no-collision": FAIL},
    "gb_gear_in_lid": {"no-collision": FAIL},
    "gb_no_joint": {"gear-joints": FAIL, "no-collision": FAIL},
    "gb_joint_off": {"gear-joints": FAIL, "no-collision": FAIL},
    "gb_short_shaft": {"shafts-out": FAIL},
    "gb_big_housing": {"print-bed": FAIL},
    "gb_single_stage": {"ratio": FAIL},
    "gb_square_teeth": {"no-collision": FAIL},
}
ANOTHER_WAY = ["gb_thin_floor"]
scored = scorer.score_many([(sheet, RUNS[v] / "part.step", None, machine(v))
                            for v in [*BROKEN, *ANOTHER_WAY]])
SCORED = dict(zip([*BROKEN, *ANOTHER_WAY], scored))
for variant, want in BROKEN.items():
    res = {r["id"]: r["result"] for r in SCORED[variant]["items"]}
    bad = {k: v for k, v in res.items() if v != "pass"}
    check(f"{variant}: everything but {sorted(want)} passes, and those are {sorted(set(want.values()))}",
          bad == want and SCORED[variant]["pass"] is False, res)
check("a 1.5 mm floor, built another way than a wall rule would ask, passes every item",
      SCORED["gb_thin_floor"]["pass"] is True, {r["id"]: r["result"] for r in SCORED["gb_thin_floor"]["items"]})


def item_of(variant, item_id):
    return next(r for r in SCORED[variant]["items"] if r["id"] == item_id)


check("a 12-to-30 second stage is 7.5:1, and says so",
      item_of("gb_ratio_7p5", "ratio")["measured"]["ratio"] == 7.5
      and "7.500:1, not 9:1" in item_of("gb_ratio_7p5", "ratio")["why"])
far = item_of("gb_far", "meshing")
check("an output gear 3 mm too far meshes with nothing: the nearest partner is +3.0 mm off",
      "36-tooth gear on z at 99" in far["why"] and "+3.00 mm" in far["why"], far["why"])
check("...and then there is no single train, no input to turn and no ends to measure",
      "separate trains" in item_of("gb_far", "ratio")["why"]
      or "meshes with nothing" in item_of("gb_far", "ratio")["why"])
rib = item_of("gb_rib", "no-collision")["measured"]["first_collision"]
check("a post in the path of the output gear's teeth is first met after the exported pose, between "
      "the Housing and the Output",
      rib["input_deg"] > 0 and sorted(rib["parts"]) == ["Housing", "Output"]
      and rib["overlap_mm3"] > 1, rib)
lid = item_of("gb_gear_in_lid", "no-collision")["measured"]["first_collision"]
check("an output gear 8 mm thick runs into the lid at rest: the collision is the exported pose",
      lid["input_deg"] == 0 and sorted(lid["parts"]) == ["Housing", "Output"]
      and "(the exported pose)" in item_of("gb_gear_in_lid", "no-collision")["why"], lid)
nj = item_of("gb_no_joint", "gear-joints")["why"]
check("a middle shaft with no joint is named, and its gears are held still so the train jams",
      "Mid" in nj and "no revolute joint" in nj
      and item_of("gb_no_joint", "no-collision")["measured"]["held_still"] == ["Mid"]
      and sorted(item_of("gb_no_joint", "no-collision")["measured"]["first_collision"]["parts"])
      in (["Input", "Mid"], ["Mid", "Output"]))
jo = item_of("gb_joint_off", "gear-joints")["why"]
check("a joint 3 mm off its shaft says by how much",
      "3.00 mm off" in jo and "'mid'" in jo, jo)
check("an output shaft 4 mm out of the lid says so: 'Output comes out ... by 4.0 mm'",
      "Output comes out of the housing by 4.0 mm" in item_of("gb_short_shaft", "shafts-out")["why"])
check("a 1.5 mm floor is a 1.5 mm wall (the dropped wall measurement)",
      abs(dropped("gb_thin_floor", "wall")["measured"]["min_mm"] - 1.5) < 0.01)
check("a 190 mm housing fits no way up on a 180 mm bed: the base and the lid, and nothing else",
      item_of("gb_big_housing", "print-bed")["why"].count("fits no way up") == 2
      and "190.0 x 88.0" in item_of("gb_big_housing", "print-bed")["why"])
check("one stage is 3:1 with two gears and two joints: the ratio fails, the stage count is "
      "not asked",
      item_of("gb_single_stage", "ratio")["measured"]["ratio"] == 3.0
      and dropped("gb_single_stage", "gears")["measured"]["count"] == 2
      and item_of("gb_single_stage", "revolute-joints")["result"] == "pass")
sq = item_of("gb_square_teeth", "no-collision")["measured"]["first_collision"]
check("square teeth mesh by every measure but one: they jam in the exported pose",
      sq["input_deg"] == 0 and item_of("gb_square_teeth", "meshing")["result"] == "pass", sq)

section("Missing input is could_not_measure, never a fail")
noj = scorer.score(sheet, RUNS["gb_good"] / "part.step")
res = {r["id"]: r["result"] for r in noj["items"]}
check("without joints.json and state.json the gears, the mesh, the ratio, the bed are still "
      "scored; what needs joints is could_not_measure",
      res["meshing"] == res["print-bed"] == "pass"
      and res["revolute-joints"] == res["gear-joints"] == res["shafts-out"]
      == res["no-collision"] == NM, res)
check("...and the ratio is read from the bodies alone: 9.0 (each solid is one shaft)",
      res["ratio"] == "pass")

raise SystemExit(report(min_checks=66))
