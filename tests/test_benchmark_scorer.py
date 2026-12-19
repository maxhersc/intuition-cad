"""The scorer, measuring real parts: every kind passes one part and fails another.

The parts are built by `_benchmark_fixtures.py` inside FreeCAD from plain
`Part` solids, the way any CAD would make them, and each failing part fails
for a reason written beside it there. Every case below scores a part built to
pass and a part built to fail, and checks both verdicts. A check that cannot
fail on its own subject is worse than none (`CLAUDE.md`), so each one was
also broken on purpose and seen to fail here; the PR lists how.

The pure helpers (span merging, rib peaks, the hole registration, the frame)
are checked first and need no FreeCAD. The rest SKIPS when no FreeCAD is
installed, which is a result and not a failure: a fresh clone has none.
"""
import copy
import json
import os
import subprocess
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section
from _score_parallel import score_many

from benchmark import measure, scorer

# ═════════════════════════════════════════════════════════════════════════════
section("Pure helpers")

check("touching spans merge, separate ones do not",
      measure.merge_spans([(3, 4), (0, 1), (1, 2)]) == [(0, 2), (3, 4)])
check("an open range bound means no bound",
      measure.in_range(5, [None, 6]) and not measure.in_range(7, [None, 6]))
grid = [[True, True, False], [False, False, False], [False, True, True]]
regions = measure.components(grid, lambda r: True)
check("connected cells form regions", sorted(len(r) for r in regions) == [2, 2])

# A body of radius 50 with six 2 mm ribs, 3° wide, every 60°.
radii = [50.0 + (2.0 if (k * 0.5) % 60 < 3 else 0.0) for k in range(720)]
body, ribs = measure.ribs_in_profile(radii, 0.5, 10.0, 0.5)
check("six ribs are found in a profile", len(ribs) == 6, ribs)
check("each rib is 2 mm above the body", all(abs(h - 2.0) < 1e-9 for _, h in ribs))
check("the body radius excludes the ribs", max(body) == 50.0)
check("no ribs are found on a plain circle",
      measure.ribs_in_profile([50.0] * 720, 0.5, 10.0, 0.5)[1] == [])

(tx, ty), res = measure.solve_translation(
    [(0, 0), (58, 0), (0, 49), (58, 49)],
    [(10, 5), (68, 5), (10, 54), (68, 54.6), (40, 40)])
check("registration finds the offset of a hole pattern",
      abs(tx - 10) < 1e-9 and abs(ty - 5.15) < 1e-9, (tx, ty))
check("...and the moved hole's residual", abs(max(res) - 0.45) < 1e-9, res)
perm, signs = measure.frame_permutation([20, 100, 50],
                                        ["longest", "middle", "shortest"])
check("the frame turns the longest extent onto X", perm == [1, 2, 0], perm)
check("an even permutation needs no flip", signs == [1, 1, 1], signs)
perm, signs = measure.frame_permutation([100, 20, 50],
                                        ["longest", "middle", "shortest"])
check("an odd permutation flips X, so the part is turned, never mirrored",
      perm == [0, 2, 1] and signs == [-1, 1, 1], (perm, signs))
perm, signs = measure.frame_permutation([96.4, 97.3, 200],
                                        ["middle", "shortest", "longest"])
check("...and never Z, so a vase whose X and Y swap stays the right way up",
      perm == [1, 0, 2] and signs[2] == 1, (perm, signs))

# ═════════════════════════════════════════════════════════════════════════════
import kernel_client  # noqa: E402

FREECAD = kernel_client.find_kernel()
if FREECAD is None:
    print("SKIP  no FreeCAD to measure with — " + kernel_client.install_hint())
    raise SystemExit(report(min_checks=13))

TMP = Path(tempfile.mkdtemp(prefix="athena-scorer-test-"))
FIX = TMP / "fixtures"
FIX.mkdir()
env = dict(os.environ, ATHENA_FIXTURES=str(FIX), FREECAD_USER_HOME=str(TMP / "home"))
subprocess.run([str(FREECAD), str(ROOT / "tests" / "_benchmark_fixtures.py")],
               env=env, capture_output=True, timeout=600, cwd=str(TMP))
STEP = {p.stem: str(p) for p in FIX.glob("*.step")}

section("The fixtures were built")
check("every fixture part exists", len(STEP) >= 21, sorted(STEP))

PI = json.loads((ROOT / "benchmark" / "sheets" / "examples"
                 / "pi5-case.json").read_text())
PI_ITEM = {i["id"]: i for i in PI["items"]}


def sheet(items, **extra):
    base = {"schema": 1, "brief": "test", "frame": ["longest", "middle", "shortest"],
            "items": items}
    base.update(extra)
    return base


def pi(*items):
    return sheet(list(items), bodies=PI["bodies"], refs=PI["refs"])


HINGE = {"base": {"by": "volume", "rank": 1}, "lid": {"by": "volume", "rank": 2},
         "pin": {"by": "volume", "rank": 3}}
PHONE_REF = {"phone": {"box_mm": [147.6, 71.6, 7.8], "corner_radius_mm": 8.0,
                       "in": "all"}}
VASE_FRAME = ["middle", "shortest", "longest"]


def item(kind, of, **numbers):
    return dict({"id": f"{kind}-{of}", "says": f"{kind} {of}", "kind": kind,
                 "of": of}, **numbers)


#: (label, sheet, part built to pass, part built to fail, words in the fail).
CASES = [
    ("count/bodies", pi(PI_ITEM["two-parts"]), "case_good", "case_bad", "3, not 2"),
    ("position/hole", pi(PI_ITEM["standoffs"]), "case_good", "case_bad", "0.75 mm"),
    ("size/hole at points", pi(PI_ITEM["screw-holes"]), "case_good", "case_bad",
     "2.60 mm"),
    ("clearance/ref gaps", pi(PI_ITEM["board-fits"]), "case_good", "case_bad",
     "+Y: 0.20"),
    ("position/opening", pi(PI_ITEM["edge-ports"]), "case_good", "case_bad",
     "1.25 mm off"),
    ("wall/min", pi(PI_ITEM["wall"]), "case_good", "case_bad", "1.00 mm thick"),
    ("interference/overlap", pi(PI_ITEM["lid-seats"]), "case_good", "case_bad",
     "share"),
    ("interference/overlap rim gap", pi(PI_ITEM["lid-seats"]), "case_good",
     "case_lid_high", "1.00 mm gap"),
    ("position/open_area", pi(item("position", "open_area", ref="board", body="lid",
                                   side="+Z", region_mm=[20, 15, 50, 40],
                                   min_area_mm2=100)),
     "case_good", "case_bad", "mm² open"),
    ("count/openings", pi(item("count", "openings", body="case", face="Y",
                               equals=3, min_mm=[3, 3])),
     "case_good", "case_bad", "opening(s)"),
    ("wall/faces", pi(item("wall", "faces", body="case", faces=["X"],
                           range_mm=[1.8, 2.2])),
     "case_good", "case_bad", "+X 1.00"),
    ("size/extent by bbox", pi(item("size", "extent", mm=[92, 62, 28], tol_mm=0.5)),
     "case_good", "case_bad", "Y 60.40"),
    ("size/extent by faces", sheet([item("size", "extent", mm=[80, 60, 43],
                                         tol_mm=0.5, by="faces")]),
     "hinge_good", "rod_y", "Z 45.00"),
    ("size/hole, every hole", sheet([item("size", "hole", diameter_mm=[
        [4.4, 4.6], [2.9, 3.1], [1.9, 2.1]])]),
     "plate_holes", "plate_holes_bad", "out of range"),
    ("count/holes", sheet([item("count", "holes", equals=2, through=True,
                                diameter_mm=[4.4, 4.6])]),
     "plate_holes", "plate_holes_bad", "1, not 2"),
    ("position/axis", sheet([item("position", "axis", body="pin",
                                  parallel_to="X", near_edge_mm=5)],
                            bodies={"pin": {"by": "volume", "rank": 3}}),
     "hinge_good", "rod_y", "not along X"),
    ("interference/fit", sheet([item("interference", "fit", shaft="pin",
                                     bores=["base", "lid"],
                                     diametral_mm=[0.2, 0.5])], bodies=HINGE),
     "hinge_good", "hinge_bad", "out of range"),
    ("motion/turn", sheet([item("motion", "turn", moving="lid", fixed=["base"],
                                axis_from="pin", min_deg=90)], bodies=HINGE),
     "hinge_good", "hinge_bad", "collides"),
    ("clearance/ref fit and lip", sheet([item(
        "clearance", "ref", ref="phone",
        gap_mm={f: [0.1, 0.8] for f in ("+X", "-X", "+Y", "-Y")},
        retains={"side": "+Z", "inset_mm": 0.8, "min_fraction": 0.9})],
        refs=PHONE_REF),
     "phone_good", "phone_bad", "retains"),
    ("position/opening_or_bump", sheet([item(
        "position", "opening_or_bump", ref="phone", tol_mm=1.0, ports=[
            {"name": "USB-C", "side": "-X", "at_mm": [0, 35.8, 3.9],
             "admits_mm": [12.5, 6.5]},
            {"name": "button", "side": "+Y", "at_mm": [40, 71.6, 3.9]}])],
        refs=PHONE_REF),
     "phone_good", "phone_bad", "button"),
    ("size/profile", sheet([item("size", "profile", widest_in=[0.33, 0.67],
                                 over_ends_min=1.15)], frame=VASE_FRAME),
     "vase_good", "vase_bad", "the base"),
    ("count/ribs count", sheet([item("count", "ribs", equals=12,
                                     spacing_tol_deg=2)], frame=VASE_FRAME),
     "vase_good", "vase_bad", "11 ribs"),
    ("count/ribs coverage", sheet([item("count", "ribs", equals=12,
                                        min_coverage=0.7)], frame=VASE_FRAME),
     "vase_good", "vase_short", "covers only"),
    ("count/ribs height along the curve", sheet([item(
        "count", "ribs", equals=12, height_variation_max_mm=1.0)],
        frame=VASE_FRAME),
     "vase_good", "vase_short", "varies by"),
    ("present/vessel", sheet([item("present", "vessel")], frame=VASE_FRAME),
     "vase_good", "vase_bad", "escaped"),
    ("present/countersink", sheet([item("present", "countersink",
                                        diameter_mm=[8, 9], deg=90, tol_deg=5)]),
     "bracket_good", "bracket_bad", "no countersink"),
    ("clearance/edge_distance", sheet([item("clearance", "edge_distance",
                                            min_mm=6)]),
     "bracket_good", "bracket_bad", "from an edge"),
    ("present/corner_web", sheet([item("present", "corner_web",
                                       min_leg_fraction=0.5)]),
     "bracket_good", "bracket_bad", "web leg"),
    ("size/angle", sheet([item("size", "angle", between=["X", "Y"], deg=90,
                               tol_deg=0.5)]),
     "bracket_good", "bracket_bad", "wanted 90"),
    ("present/region", sheet([item("present", "region",
                                   region_mm=[40, 8, 18, 50, 12, 22],
                                   filled=True)]),
     "bracket_good", "bracket_bad", "solid"),
    # Each of these isolates one part of a measurement that the cases above
    # cannot reach, found by breaking that part and seeing nothing fail.
    ("position/opening, a port too small for its plug",
     pi(PI_ITEM["edge-ports"]), "case_good", "case_small_port", "blocked"),
    ("interference/overlap, a tilted lid", pi(PI_ITEM["lid-seats"]),
     "case_good", "case_lid_tilted", "gap at the rim"),
    ("present/countersink, on the wrong side",
     sheet([item("present", "countersink", diameter_mm=[8, 9], deg=90,
                 tol_deg=5)]),
     "bracket_good", "bracket_inside", "no countersink on that side"),
    ("wall/min, round corners and fillets",
     sheet([item("wall", "min", min_mm=1.4)]), "phone_good", "phone_bad",
     "thick"),
    ("count/openings beside round corners",
     sheet([item("count", "openings", face="-X", equals=1)]),
     "phone_good", "phone_bad", "opening(s)"),
]

#: Parts that must pass, read in ways no failing part can show.
EXTRA = [
    ("a filleted notch, a hollow boss's outside and a solid pin are not "
     "holes: four holes",
     sheet([item("count", "holes", equals=4)]), "plate_holes"),
    ("a vase lying on its side is stood up and holds water",
     sheet([item("present", "vessel")], frame=VASE_FRAME), "vase_lying"),
    ("...and bulges", sheet([item("size", "profile", widest_in=[0.33, 0.67],
                                  over_ends_min=1.15)], frame=VASE_FRAME),
     "vase_lying"),
]

# The edit case needs its base sheet on disk beside it.
SHEETS = TMP / "sheets"
SHEETS.mkdir()
base_sheet = copy.deepcopy(PI)
base_sheet["brief"] = "edit-base"
base_sheet["items"] = [PI_ITEM[k] for k in ("two-parts", "standoffs", "wall",
                                             "lid-seats")]
(SHEETS / "edit-base.json").write_text(json.dumps(base_sheet))
EDIT = {"schema": 1, "brief": "edit", "kind": "edit", "base_sheet": "edit-base",
        "frame": PI["frame"], "bodies": PI["bodies"], "refs": PI["refs"],
        "items": [item("edit", "unchanged", tol_mm3=10, size_tol_mm=0.2,
                       **{"except": [[30, 20, 20, 62, 42, 30]]})]}

pairs = []
for label, sh, good, bad, _ in CASES:
    pairs += [(sh, STEP[good], None), (sh, STEP[bad], None)]
pairs += [(sh, STEP[part], None) for _, sh, part in EXTRA]
pairs += [(EDIT, STEP["edit_after_ok"], STEP["case_good"]),
          (EDIT, STEP["edit_after_bad"], STEP["case_good"])]
results = score_many(pairs, sheets_dir=SHEETS)
extra_results = results[2 * len(CASES):2 * len(CASES) + len(EXTRA)]


def first(result):
    return result["items"][0]


section("Every kind passes the part built to pass it, and fails the other")
for k, (label, sh, good, bad, words) in enumerate(CASES):
    g, b = first(results[2 * k]), first(results[2 * k + 1])
    check(f"{label}: {good} passes", g["result"] == "pass",
          f"{g['result']}: {g['why']} {json.dumps(g['measured'])[:300]}")
    check(f"{label}: {bad} fails", b["result"] == "fail",
          f"{b['result']}: {b['why']} {json.dumps(b['measured'])[:300]}")
    check(f"{label}: ...for its own reason ({words!r})", words in b["why"],
          b["why"])

ok_edit, bad_edit = results[-2], results[-1]
check("edit/unchanged: a change inside the edited region passes",
      first(ok_edit)["result"] == "pass", first(ok_edit))
check("edit/unchanged: a change outside it fails",
      first(bad_edit)["result"] == "fail" and "outside the edited region"
      in first(bad_edit)["why"], first(bad_edit))
check("an edit sheet scores the starting part's items again, as base:",
      [r["id"] for r in ok_edit["items"][1:]]
      == ["base:two-parts", "base:standoffs", "base:wall", "base:lid-seats"],
      [r["id"] for r in ok_edit["items"]])

# ═════════════════════════════════════════════════════════════════════════════
section("Every kind reads a part's B-spline twin as it reads the part")
# `transformGeometry` turns every plane and circle into a B-spline; a scorer
# that tests the surface's type name finds no flat face on the twin at all
# (2026-11-26, the agents' mirrored parts). Each case's good AND bad part is
# scored again as its twin, and must get the same result.
twins = [(sh, STEP[part + "__nurbs"], None)
         for _, sh, good, bad, _ in CASES for part in (good, bad)]
twin_results = score_many(twins, sheets_dir=SHEETS)
for k, (label, sh, good, bad, _w) in enumerate(CASES):
    for j, part in enumerate((good, bad)):
        want = first(results[2 * k + j])["result"]
        got = first(twin_results[2 * k + j])
        check(f"{label}: {part}'s B-spline twin is a {want} too", got["result"] == want,
              f"{got['result']}: {got['why']} {json.dumps(got['measured'])[:300]}")

# ═════════════════════════════════════════════════════════════════════════════
section("What the measurements read, beyond pass and fail")

by_label = {label: k for k, (label, *_rest) in enumerate(CASES)}
for (label, _, part), res in zip(EXTRA, extra_results):
    check(f"{label} ({part})", first(res)["result"] == "pass",
          f"{first(res)['why']} {json.dumps(first(res)['measured'])[:300]}")
ports = first(results[2 * by_label["position/opening"]])["measured"]["ports"]
check("an opening's centre is placed past the 1 mm raster, to 0.05 mm",
      all(p["off_mm"] <= 0.05 for p in ports), [p["off_mm"] for p in ports])
fit = first(results[2 * by_label["clearance/ref gaps"]])["measured"]
check("the board is registered on its holes and rests on the standoffs",
      fit["placed"]["centre_mm"][2] == 5.8, fit["placed"])
check("its gaps are read to the wall: 1.5 mm in X, 1.0 in Y",
      fit["gaps_mm"] == {"+X": 1.5, "-X": 1.5, "+Y": 1.0, "-Y": 1.0},
      fit["gaps_mm"])
phone = first(results[2 * by_label["clearance/ref fit and lip"]])["measured"]
check("a phone under a lip is centred, not left resting on the lip",
      all(abs(g - 0.2) < 0.02 for g in phone["gaps_mm"].values()), phone)
turn = first(results[2 * by_label["motion/turn"] + 1])["measured"]
check("the hinge with a stop opens partway, and only one way",
      0 < max(turn["reached_deg"].values()) < 90
      and min(turn["reached_deg"].values()) == 0, turn)
wall = first(results[2 * by_label["wall/min"]])["measured"]
check("the thinnest wall is the 1.9 mm web between the two USB openings, "
      "read exactly", abs(wall["min_mm"] - 1.9) < 0.005, wall)

section("A visual item, an unmeasurable item, and the sheet verdict")
mixed = scorer.score(pi(PI_ITEM["two-parts"], PI_ITEM["looks-right"],
                        item("count", "holes", body="third", equals=1)) | {
    "bodies": dict(PI["bodies"], third={"by": "volume", "rank": 3})},
    STEP["case_good"])
kinds = {r["id"]: r["result"] for r in mixed["items"]}
check("a visual item is for a person, never scored",
      kinds["looks-right"] == "for_a_person", kinds)
check("an item naming a body the part lacks could not be measured, not failed",
      kinds["count-holes"] == "could_not_measure", kinds)
check("...and it stops the sheet passing", mixed["pass"] is False
      and mixed["could_not_measure"] == 1, mixed)
check("the visual item is not counted", mixed["measured_items"] == 2, mixed)
check("a STEP that is not a part could not be measured",
      first(scorer.score(pi(PI_ITEM["two-parts"]),
                         str(TMP / "missing.step")))["result"]
      == "could_not_measure")

raise SystemExit(report(min_checks=130))
