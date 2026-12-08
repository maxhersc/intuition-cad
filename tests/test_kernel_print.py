"""`print`, the print check, against solids whose answers are worked by hand, on the REAL
kernel (PRINT_CHECK.md step 2; `kernel/athena_kernel/print_check.py`, `print_slice.py`).

Sliced at 0.2 mm layers with a 0.45 mm line, 2 perimeters and a 45 degree overhang,
each stated with a source (`brief`):

  a 0.3 x 10 x 5 mm rib on a plate would not print: 15 mm3, 0.3 mm wide, z 2 to 7
  a 1.2 mm wall takes fewer than 2 perimeters (2 x 2 x 0.45 = 1.8 mm): 360 mm3
  a face 60 degrees from vertical, 10 mm tall and 20 mm long: 49 layers each hang
      0.2 x (tan 60 - tan 45) = 0.14641 mm over, 49 x 20 x 0.14641 = 143.48 mm2;
      at 30 degrees nothing hangs; cones at 44 and 60 degrees likewise
  a 5 mm square floating 3 mm above its base is one island of 25 mm2 starting at z 5
  a 10 mm slot under a deck is one bridge spanning 10 mm, its unsupported area
      (10 - 2 x 0.2) x 10 = 96 mm2; a 10 x 6 mm pocket's ceiling spans 6 mm
  a deck 15 mm past its pillar is overhang (14.8 x 10 = 148 mm2) and no bridge
  a rounded plate with square and round holes has nothing narrow: corners are not
      counted
  a 0.3 mm tube wall would not print: pi (5^2 - 4.7^2) x 10 = 91.4 mm3

and that a missing setting leaves exactly what needs it NOT MEASURED, a bought part is
named and not sliced, a time limit says what it cut, a body sliced to the end is kept,
the design is not changed, six orientations are reported side by side with none
chosen, and `project.toml`'s `[print]` table reaches the kernel through `llm.measure`.
SKIPS when no kernel is installed.
"""
import math
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"  # the test marks a body bought directly

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

import acceptance  # noqa: E402
import kernel_client  # noqa: E402
import llm  # noqa: E402
import runtime  # noqa: E402

SRC = "brief: the test's printer"
SET = dict(layer_mm=0.2, line_width_mm=0.45, perimeters=2, overhang_deg=45, source=SRC)


def ask(**args):
    reply = K.request("measure", query="print", args=args, timeout=300)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def one(name, **args):
    m = ask(body=name, **{**SET, **args})
    if "bodies" not in m:
        print("   ", m)
        return m, {}
    return m, m["bodies"][0]


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def near(value, want, tol):
    return value is not None and abs(value - want) <= tol


def wedge(deg, x0, name):
    dx = 10 * math.tan(math.radians(deg))
    ok(f'''pts=[V({x0},0,0),V({x0}+10,0,0),V({x0}+10+{dx},0,10),V({x0},0,10),V({x0},0,0)]
add_body("{name}", Part.Face(Part.makePolygon(pts)).extrude(V(0,20,0)))''')


fresh()
ok('add_body("Rib", Part.makeBox(20,20,2).fuse(Part.makeBox(0.3,10,5,V(10,5,2))).removeSplitter())')
ok('add_body("Wall", Part.makeBox(30,1.2,10,V(0,40,0)))')
wedge(60, 100, "Sixty")
wedge(30, 150, "Thirty")
ok('add_body("Air", Part.makeBox(10,10,2,V(200,0,0)).fuse(Part.makeBox(5,5,2,V(202,2,5))))')
ok('add_body("Slot", Part.makeBox(20,10,10,V(300,0,0)).cut(Part.makeBox(10,10,8,V(305,0,0))))')
ok('add_body("Pocket", Part.makeBox(20,20,10,V(400,0,0)).cut(Part.makeBox(10,6,5,V(405,7,2))))')
ok('add_body("Arm", Part.makeBox(5,10,10,V(500,0,0)).fuse(Part.makeBox(20,10,2,V(500,0,10)))'
   '.removeSplitter())')
ok('''plate = Part.makeBox(40,30,4,V(600,0,0))
plate = plate.makeFillet(3, [e for e in plate.Edges if abs(e.BoundBox.ZLength - 4) < 1e-6])
for cut in (Part.makeBox(6,6,10,V(608,8,-1)), Part.makeCylinder(3,10,V(628,15,-1))):
    plate = plate.cut(cut)
add_body("Plate", plate)''')
ok('add_body("Tube", Part.makeCylinder(5,10,V(700,0,0)).cut(Part.makeCylinder(4.7,10,V(700,0,0))))')
ok(f'add_body("Cone44", Part.makeCone(5, 5+10*{math.tan(math.radians(44))}, 10, V(800,0,0)))')
ok(f'add_body("Cone60", Part.makeCone(5, 5+10*{math.tan(math.radians(60))}, 10, V(900,0,0)))')
ok('add_body("Servo", Part.makeBox(10,10,10,V(1000,0,0)))\n'
   'from athena_kernel import kinds\nkinds.set_kind(model.get_body("Servo"), "bought")')
before = fingerprint()

# ── known answers ───────────────────────────────────────────────────────────

section("What would not print, and where fewer perimeters fit")
m, row = one("Rib")
check("the 0.3 mm rib is 15 mm3 that would not print", near(row.get("unprinted", {}).get("volume_mm3"), 15, 0.05), row.get("unprinted"))
top = (row.get("unprinted", {}).get("places") or [{}])[0]
check("  ...one place, z 2 to 7, 0.3 mm wide, at the rib", row.get("unprinted", {}).get("places_count") == 1
      and top.get("z_mm") == [2.0, 7.0] and near(top.get("widest_mm"), 0.3, 0.01)
      and near(top.get("at_mm", [0])[0], 10.15, 0.01), top)
check("35 layers of 0.2 mm, all read, and the constant slabs sliced once", row.get("layers") == 35
      and row.get("layers_read") == 35 and row.get("complete") and row.get("sections_made") <= 3, row.get("sections_made"))
check("the first layer's contact is the 400 mm2 plate", near(row.get("bed", {}).get("area_mm2"), 400, 0.01)
      and row["bed"]["regions"] == 1, row.get("bed"))
check("the exact volume is 815 mm3", near(row.get("volume_mm3"), 815, 0.01), row.get("volume_mm3"))
check("the summary says it with the place", "15 mm3" in m["summary"] and "0.3 mm wide" in m["summary"]
      and "under one line" in m["summary"], m["summary"])
m, row = one("Wall")
few = row.get("perimeters", {})
check("a 1.2 mm wall takes fewer than 2 perimeters: all 360 mm3, narrower than 1.8 mm",
      near(few.get("volume_mm3"), 360, 0.5) and near(few.get("narrower_than_mm"), 1.8, 1e-9)
      and few["places"][0]["lines_across"] == 2 and near(few["places"][0]["widest_mm"], 1.2, 0.01), few)
check("  ...and prints (nothing narrower than a line)", row["unprinted"]["volume_mm3"] == 0, row["unprinted"])
ok('add_body("Exact", Part.makeBox(30,1.8,4,V(0,60,0)))')
ok('add_body("OneLine", Part.makeBox(30,0.45,4,V(0,70,0)))')
m, row = one("Exact")
check("a wall of exactly 1.8 mm holds its 2 perimeters", row["perimeters"]["volume_mm3"] == 0, row["perimeters"])
m, row = one("OneLine")
check("a wall of exactly one line prints", row["unprinted"]["volume_mm3"] == 0, row["unprinted"])
before = fingerprint()
m, row = one("Wall", perimeters=1)
check("  ...with 1 perimeter asked it has them", row["perimeters"]["volume_mm3"] == 0, row["perimeters"])
m, row = one("Wall", line_width_mm=0.65, perimeters=1)
check("a wider line changes it: 1.2 mm is short of 1 perimeter at 0.65 mm",
      near(row["perimeters"]["volume_mm3"], 360, 0.5) and row["unprinted"]["volume_mm3"] == 0, row["perimeters"])
m, row = one("Plate")
check("corners, fillets and round holes are not narrow features", row["unprinted"]["volume_mm3"] == 0
      and row["perimeters"]["volume_mm3"] == 0, (row["unprinted"], row["perimeters"]))
m, row = one("Tube")
check("a 0.3 mm tube wall would not print: 91.4 mm3", near(row["unprinted"]["volume_mm3"], math.pi * (25 - 4.7 ** 2) * 10, 0.5), row["unprinted"])

section("Overhangs, islands and bridges")
m, row = one("Sixty")
hang = row.get("overhang", {})
want = 49 * 20 * 0.2 * (math.tan(math.radians(60)) - 1.0)
check(f"60 degrees: {want:.2f} mm2 hangs beyond 45", near(hang.get("area_mm2"), want, 0.2), hang.get("area_mm2"))
face = (hang.get("places") or [{}])[0].get("face") or {}
check("  ...on the face 60 degrees from vertical", near(face.get("deg_from_vertical"), 60, 0.2), hang.get("places"))
check("  ...and no bridge and no island", row["bridges"]["count"] == 0 and row["islands"]["count"] == 0, row["bridges"])
m, row = one("Thirty")
check("30 degrees: nothing hangs", row["overhang"]["area_mm2"] == 0, row["overhang"])
m, row = one("Thirty", overhang_deg=20)
want20 = 49 * 20 * 0.2 * (math.tan(math.radians(30)) - math.tan(math.radians(20)))
check(f"  ...beyond a stated 20 degrees it does: {want20:.2f} mm2", near(row["overhang"]["area_mm2"], want20, 0.2), row["overhang"]["area_mm2"])
m, row = one("Cone44")
check("a cone at 44 degrees: nothing hangs (polygon noise is not counted)", row["overhang"]["area_mm2"] == 0, row["overhang"]["area_mm2"])
m, row = one("Cone60")
d = 0.2 * math.tan(math.radians(45))
r = lambda i: 5 + (i + 0.5) * 0.2 * math.tan(math.radians(60))  # noqa: E731
cone = sum(math.pi * (r(i) ** 2 - (r(i - 1) + d) ** 2) for i in range(1, 50))
check(f"a cone at 60 degrees: {cone:.0f} mm2", near(row["overhang"]["area_mm2"], cone, cone * 0.01), row["overhang"]["area_mm2"])
m, row = one("Air")
air = row["islands"]
check("the floating square is one island of 25 mm2 starting at z 5", air["count"] == 1
      and near(air["area_mm2"], 25, 0.01) and air["places"][0]["starts_z_mm"] == 5.0, air)
check("  ...and no bridge: nothing holds it", row["bridges"]["count"] == 0, row["bridges"])
m, row = one("Slot")
check("the slot's ceiling is one bridge spanning 10 mm", row["bridges"]["count"] == 1
      and near(row["bridges"]["longest_span_mm"], 10, 0.05), row["bridges"])
check("  ...with 96 mm2 unsupported (no bridge length stated)", near(row["overhang"]["area_mm2"], 96, 0.05)
      and near(row["overhang"]["unsupported_mm2"], 96, 0.05) and "over_bridge_mm" not in row["bridges"], row["overhang"])
m, row = one("Slot", bridge_mm=12)
check("a stated 12 mm bridge covers it: nothing unsupported, 96 mm2 within the bridge",
      row["overhang"]["unsupported_mm2"] == 0 and near(row["overhang"]["within_bridge_mm2"], 96, 0.05)
      and row["bridges"]["over_bridge_mm"] == 0 and row["overhang"]["places_count"] == 0, row["overhang"])
m, row = one("Slot", bridge_mm=8)
check("a stated 8 mm does not", near(row["overhang"]["unsupported_mm2"], 96, 0.05) and row["bridges"]["over_bridge_mm"] == 1, row["bridges"])
m, row = one("Pocket")
check("a 10 x 6 pocket's ceiling spans its short side, 6 mm", row["bridges"]["count"] == 1
      and near(row["bridges"]["longest_span_mm"], 6, 0.05) and near(row["overhang"]["area_mm2"], 9.6 * 5.6, 0.05), row["bridges"])
m, row = one("Arm")
check("a deck past its pillar is overhang (148 mm2) and no bridge", near(row["overhang"]["area_mm2"], 148, 0.1)
      and row["bridges"]["count"] == 0, (row["overhang"], row["bridges"]))
check("the bed is the pillar's 50 mm2", near(row["bed"]["area_mm2"], 50, 0.01), row["bed"])
m, row = one("Arm", bed_z=-1)
check("a stated bed 1 mm below the part: it starts in mid-air", row["islands"]["count"] >= 1
      and row["islands"]["places"][0]["starts_z_mm"] == 0.0 and row["bed"]["area_mm2"] == 0, (row["islands"], row["bed"]))

# ── what is missing ─────────────────────────────────────────────────────────

section("A setting not stated answers only what does not need it")
m = ask(body="Rib", layer_mm=0.2, source=SRC)
a = m.get("answers", {})
check("with a layer height alone: islands and bed measured, the rest NOT MEASURED naming why",
      m.get("measured") and a["islands"]["measured"] and a["bed"]["measured"]
      and not a["unprinted"]["measured"] and "line_width_mm" in a["unprinted"]["why"]
      and not a["overhang"]["measured"] and "overhang_deg" in a["overhang"]["why"]
      and "unprinted" not in m["bodies"][0] and "overhang" not in m["bodies"][0], a)
check("  ...and the missing settings are named", set(m["missing"]) == {"nozzle_mm", "line_width_mm", "perimeters", "overhang_deg", "bridge_mm"}, m["missing"])
check("  ...in the summary too", "NOT MEASURED" in m["summary"] and "line_width_mm" in m["summary"], m["summary"])
m = ask(body="Rib", line_width_mm=0.45, source=SRC)
check("without a layer height nothing is measured: no figure, the exact volume only",
      m.get("measured") is False and m["status"] == "NOT MEASURED" and "layer_mm" in m["summary"]
      and "unprinted" not in m["bodies"][0] and near(m["bodies"][0]["volume_mm3"], 815, 0.01), m)
m = ask(body="Rib", layer_mm=0.2, line_width_mm=0.45)
check("an unsourced setting is a guess, and said", m["settings"]["layer_mm"]["source"].startswith("guess")
      and m["answers"]["unprinted"]["guessed"] == ["layer_mm", "line_width_mm"]
      and any("own estimate" in w and "layer_mm" in w for w in m["warnings"]),
      (m.get("settings"), m.get("warnings")))
m = ask(body="Rib", layer_mm=0, source=SRC)
check("a layer of 0 is not used and is said", m.get("measured") is False and "above 0" in m["summary"], m.get("summary"))

# ── which bodies, time, cache, writes ───────────────────────────────────────

section("Which bodies are sliced")
m = ask(**SET)
names = [b["body"] for b in m.get("bodies", [])]
check("every made body is sliced", {"Rib", "Wall", "Sixty", "Tube"} <= set(names) and "Servo" not in names, names)
check("  ...the bought one is named with its kind", m.get("skipped_kind") == [{"body": "Servo", "kind": "bought"}]
      and "Servo (bought)" in m["summary"], m.get("skipped_kind"))
check("  ...and the totals add up the bodies", near(m["answers"]["unprinted"]["volume_mm3"],
      sum(b["unprinted"]["volume_mm3"] for b in m["bodies"]), 0.01), m["answers"]["unprinted"])
m, row = one("Servo")
check("named, it is sliced and said to be not made here", row.get("layers") == 50 and m["not_made"] == {"Servo": "bought"}
      and "not made here" in m["summary"], m.get("not_made"))
m = ask(body="NoSuch", **SET)
check("an unknown body is the kernel's sentence", "no body named" in m.get("error", ""), m)

section("A time limit, and what is kept")
ok('add_body("Torus", Part.makeTorus(30, 8, V(1100,0,0)))')
before = fingerprint()
m, row = one("Torus", time_limit_s=0.0001)
check("a tiny time limit cuts it short, says where, and calls the figures lower bounds",
      row.get("cut_short") and not row["complete"] and m["cut_short"] == ["Torus"] and m["complete"] is False
      and m["answers"]["unprinted"]["complete"] is False and any("lower bounds" in w for w in m["warnings"])
      and "CUT SHORT" in m["summary"], (row.get("cut_short"), m.get("warnings")))
m, row = one("Torus")
check("  ...a cut answer is not kept: the next one reads it all", row["complete"] and not row.get("kept"), row.get("kept"))
m, again = one("Torus")
check("a body sliced to the end is kept", again.get("kept") is True and again["overhang"] == row["overhang"], again.get("kept"))
m, other = one("Torus", layer_mm=0.4)
check("  ...but not for other settings", not other.get("kept") and other["layers"] == 40, other.get("layers"))

section("Six orientations side by side, none chosen")
m = ask(body="Arm", orientations=True, **SET)
table = {r["up"]: r for r in m.get("orientations", [])}
check("six, in a fixed order", [r["up"] for r in m.get("orientations", [])] == ["+z", "-z", "+x", "-x", "+y", "-y"], list(table))
check("  ...upright it hangs 148 mm2; turned over, the deck on the bed, nothing hangs",
      near(table["+z"]["overhang_mm2"], 148, 0.1) and table["-z"]["overhang_mm2"] == 0
      and near(table["-z"]["bed_mm2"], 200, 0.1), (table.get("+z"), table.get("-z")))
check("  ...and on its side (+y up) the L lies flat: nothing hangs", table["+y"]["overhang_mm2"] == 0, table.get("+y"))
check("  ...and said side by side in one line with its columns named", "unsupported overhang mm2" in m["summary"]
      and "+z " in m["summary"] and "-y " in m["summary"], m["summary"])
check("no word chooses one", not any(w in m["summary"].lower() for w in ("best", "recommend", "should")), m["summary"])

section("It reads and never writes")
check("the design's fingerprint is unchanged by every question above", fingerprint() == before)

section("The project's [print] table reaches the kernel through llm.measure")
project = Path(tempfile.mkdtemp(prefix="athena-print-project-"))
(project / "project.toml").write_text('[print]\nsource = "measured: a cube"\nlayer_mm = 0.2\n'
                                      'line_width_mm = 0.45\n', encoding="utf-8")
runtime.use_project(str(project))
try:
    with kernel_client.using(K):
        got = llm.measure("print", body="Rib")
        wider = llm.measure("print", body="Rib", line_width_mm=0.25)
finally:
    runtime.use_project(None)
check("the table's printer is used, with its source and where it came from",
      near(got["answers"]["unprinted"]["volume_mm3"], 15, 0.05)
      and "project.toml [print]" in got["settings"]["line_width_mm"]["source"], got.get("settings"))
check("the call's own line width wins, and the 0.3 mm rib then prints; with no source it is a guess",
      wider["answers"]["unprinted"]["volume_mm3"] == 0
      and wider["settings"]["line_width_mm"]["source"].startswith("guess"), wider.get("settings"))
with kernel_client.using(K):
    bare = llm.measure("print", body="Rib")
check("with no project there is no printer: NOT MEASURED", bare["measured"] is False, bare.get("summary"))

section("The acceptance kinds on the kernel's real answers")


def judged(**fields):
    it, problems = acceptance.normalise_item(dict(id="p", says="s", limit_source="brief: x",
                                                  **fields))
    assert it is not None, problems
    state = {"bodies": [{"name": n, "volume_cm3": 1.0}
                        for n in ("Rib", "Torus", "Arm", "Slot")]}
    runtime.use_project(str(project))
    try:
        with kernel_client.using(K):
            return acceptance.evaluate([it], state, measure=llm.measure)[0]
    finally:
        runtime.use_project(None)


got = judged(kind="print_unprinted", body="Rib", max_mm3=1)
check("the rib fails a limit of 1 mm3 with the kernel's 15, its place, on the project's printer",
      got.status == acceptance.FAIL and "15 mm3 would not print" in got.measured
      and "on Rib at [" in got.measured, got.as_dict())
got = judged(kind="print_unprinted", body="Rib", max_mm3=20)
check("  ...and passes one of 20", got.status == acceptance.PASS, got.as_dict())
got = judged(kind="print_unprinted", body="Rib", max_mm3=20, line_width_mm=0.45)
check("  ...and a line width the item states with no source is a guess: judged (PASS), named",
      got.status == acceptance.PASS and "own estimate of line_width_mm" in got.measured,
      got.as_dict())
got = judged(kind="print_overhang", body="Rib", max_mm2=0)
check("an overhang item on a printer with no angle is NOT MEASURED, naming it",
      got.status == acceptance.UNMEASURED and "overhang_deg" in got.measured, got.as_dict())
got = judged(kind="print_islands", body="Rib")
check("  ...while its islands are judged: none", got.status == acceptance.PASS, got.as_dict())
got = judged(kind="print_unprinted", body="Rib", max_mm3=20, time_limit_s=0.0001)
check("a body already kept is not cut by a tiny time limit", got.status == acceptance.PASS,
      got.as_dict())
got = judged(kind="print_unprinted", body="Torus", max_mm3=1e9, time_limit_s=0.0001,
             layer_mm=0.3, layer_source="brief: x")
check("a cut slice under its limit does not pass", got.status == acceptance.UNMEASURED
      and "not every layer of Torus" in got.measured, got.as_dict())
got = judged(kind="print_overhang", body="Arm", max_mm2=100, overhang_deg=45,
             overhang_source="brief: x")
check("the real cantilever's 148 mm2 is over 100, and no bridge excuses it",
      got.status == acceptance.FAIL and "148" in got.measured
      and "bridges" not in got.measured, got.as_dict())
got = judged(kind="print_overhang", body="Slot", max_mm2=10, overhang_deg=45,
             overhang_source="brief: x")
check("a slot's ceiling is over 10 only as a bridge, with no bridge length: NOT MEASURED",
      got.status == acceptance.UNMEASURED and "state `bridge_mm`" in got.measured,
      got.as_dict())

raise SystemExit(report(min_checks=54))
