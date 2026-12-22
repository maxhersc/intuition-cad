"""`cnc`, the CNC check, against solids whose answers are worked by hand, on the REAL
kernel (CNC_SIM.md). Every figure is within the grid's error.

  a plain block: from +z and -z nothing is left anywhere
  a 40 x 30 pocket, 10 deep, square corners, 6 mm flat cutter: each corner keeps
      r^2 (1 - pi/4) = 1.931 mm2, 77.25 mm3 over the four
  a side slot in a block: from +z it is an undercut of 10 x 4 x 30 = 1200 mm3, and
      from +-y it opens
  a 4 mm slot, 20 deep: a 6 mm cutter leaves all 1600 mm3; a 3 mm cutter gets in,
      is stopped by its holder at a 10 mm stickout (half stays) and runs past 8 mm
      flutes on the lower 12 of the 20 mm
  a 6 mm bore is left by a 8 mm cutter and drilled clean by a 6 mm drill

and a missing figure leaves its own questions NOT MEASURED, a bought part is named and
not milled, the design is not changed, and `orientations` chooses nothing.
SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: the test's mill"


def mill(d, kind="flat", **more):
    return {"type": kind, "diameter_mm": d, **more}


def ask(**args):
    args.setdefault("source", SRC)
    reply = K.request("measure", query="cnc", args=args, timeout=300)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def one(name, **args):
    m = ask(body=name, **args)
    if not m.get("bodies"):
        print("   ", m)
        return m, {}
    return m, m["bodies"][0]


def near(value, want, tol):
    return value is not None and abs(value - want) <= tol


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('add_body("Block", Part.makeBox(30,20,10))')
ok('add_body("Pocket", Part.makeBox(50,40,15,V(100,0,0)).cut(Part.makeBox(40,30,10,V(105,5,5))))')
ok('add_body("Under", Part.makeBox(30,30,20,V(200,0,0)).cut(Part.makeBox(10,30,4,V(220,0,8))))')
ok('add_body("Slot", Part.makeBox(20,20,25,V(300,0,0)).cut(Part.makeBox(4,20,20,V(308,0,5))))')
ok('add_body("Bore", Part.makeBox(20,20,10,V(400,0,0)).cut(Part.makeCylinder(3,8,V(410,10,2))))')
ok('add_body("Groove", Part.makeBox(40,20,15,V(500,0,0)).cut(Part.makeBox(40,8,10,V(500,6,5))))')
ok('add_body("Servo", Part.makeBox(10,10,10,V(1000,0,0)))\n'
   'from athena_kernel import kinds\nkinds.set_kind(model.get_body("Servo"), "bought")')
before = fingerprint()

section("A plain block leaves nothing")
m, row = one("Block", setups=["+z", "-z"], tools=[mill(6)], stock_margin_mm=1,
             tolerance_mm=0.05)
check("nothing unreached, nothing left", row.get("unreached_mm3") == 0
      and row.get("leftover_mm3") == 0, row)
check("the margin is removed: 32x22x12 - 30x20x10 = 2448 mm3",
      near(row.get("removed_mm3", 0) + row.get("stock_left_outside_box_mm3", 0), 2448, 250),
      (row.get("removed_mm3"), row.get("stock_left_outside_box_mm3")))

section("Square inside corners keep what the cutter's radius cannot take")
want = 4 * 3 * 3 * (1 - math.pi / 4) * 10
m, row = one("Pocket", setups=["+z"], tools=[mill(6)])
check(f"four corners keep {want:.1f} mm3", near(row.get("cutter_mm3"), want, 0.25 * want),
      row.get("cutter_mm3"))
check("no undercut, and no holder was checked", row.get("unreached_mm3") == 0
      and row.get("holder_mm3") == 0 and row.get("holder_not_checked"), row)
places = row.get("places", {}).get("cutter", [])
corners = sorted((round(p["at_mm"][0]), round(p["at_mm"][1])) for p in places)
check("four places, one in each corner, each with a face",
      len(places) == 4 and all(p["face"] for p in places)
      and all(min(abs(x - 105), abs(x - 145)) <= 1 and min(abs(y - 5), abs(y - 35)) <= 1
              for x, y in corners), corners)
m2, smaller = one("Pocket", setups=["+z"], tools=[mill(3)])
check("half the cutter keeps about a quarter",
      near(smaller.get("cutter_mm3"), want / 4, 0.3 * want / 4), smaller.get("cutter_mm3"))
m, row = one("Pocket", setups=["+z"], tools=[mill(6, "ball")])
check("a ball also leaves the floor's edge, more than the flat",
      row.get("cutter_mm3", 0) > want * 1.5, row.get("cutter_mm3"))

want = 2 * 9 * (1 - math.pi / 4) * 40
m, row = one("Groove", setups=["+z"], tools=[mill(6, "ball")])
check(f"a ball in an open groove keeps r^2 (1 - pi/4) along both floor edges: {want:.0f} mm3",
      near(row.get("cutter_mm3"), want, 0.25 * want), row.get("cutter_mm3"))

section("An undercut is what no setup sees")
m, row = one("Under", setups=["+z", "-z"], tools=[mill(3)])
check("from +-z the side slot is 1200 mm3 of undercut",
      near(row.get("unreached_mm3"), 1200, 40), row.get("unreached_mm3"))
m, row = one("Under", setups=["+x"], tools=[mill(3)])
check("from +x it opens: no undercut in the slot", row.get("unreached_mm3") == 0, row)
m, row = one("Under", orientations=True)
table = {e["setup"]: e["unreached_mm3"] for e in row.get("orientations", [])}
sets = row.get("smallest_setups", {}).get("unreached", {})
check("orientations needs no setups and gives all six", len(table) == 6, table)
check("  ...the fewest sides that see everything are listed, one side each, none chosen",
      sets.get("left_mm3") == 0 and sets.get("setups") == [["+x"], ["+y"], ["-y"]]
      and "none is chosen" in m["summary"],
      sets)
check("  ...+z alone does not", table.get("+z", 0) > 1000, table)

section("A narrow deep slot: cutter, holder and flutes")
# the cutter still nibbles each open end of the slot: a 4 mm chord of its circle
nibble = (9 * math.asin(2 / 3) - 2 * math.sqrt(5)) * 20
m, row = one("Slot", setups=["+z"], tools=[mill(6)])
check(f"a 6 mm cutter leaves the 4 mm slot but its ends: {1600 - 2 * nibble:.0f} mm3",
      near(row.get("cutter_mm3"), 1600 - 2 * nibble, 50), row.get("cutter_mm3"))
m, row = one("Slot", setups=["+z"], tools=[mill(3, stickout_mm=10, flute_mm=8,
                                                holder_dia_mm=20)])
check("a 3 mm cutter gets in, its holder stops it half way",
      near(row.get("holder_mm3"), 800, 80), row.get("holder_mm3"))
check("  ...and nothing is the cutter's fault", row.get("cutter_mm3", 99) < 20, row)
m, row = one("Slot", setups=["+z"], tools=[mill(3, stickout_mm=30, flute_mm=8,
                                                holder_dia_mm=20)])
check("long enough, nothing is left", row.get("leftover_mm3", 99) < 20, row)
check("  ...only the walls' skin needs the shank past the flutes",
      0 < row.get("past_flute_mm3", 0) < 200, row.get("past_flute_mm3"))
m, row = one("Slot", setups=["+z"], tools=[mill(4, stickout_mm=30, flute_mm=8)])
check("a cutter as wide as the slot rubs both walls: 12 of the 20 mm, 960 mm3",
      near(row.get("past_flute_mm3"), 960, 100), row.get("past_flute_mm3"))

section("What is finer than the grid is not claimed")
reply = run("""
import numpy as np
from athena_kernel import cnc_map
mask = np.zeros((12, 12, 12), bool)
mask[1:4, 1:4, 1:4] = True      # a 27-cell corner
mask[8, :, :] = True            # a sheet one cell thick: 144 cells
labels, n, thin = cnc_map.regions(mask)
print(n, int((labels > 0).sum()), thin)
""")
check("a one-cell sheet is counted apart, not claimed", reply.get("stdout", "").split()
      == ["1", "27", "144"], reply.get("stdout") or reply.get("error"))

section("A drill plunges on its own bore only")
m, row = one("Bore", setups=["+z"], tools=[mill(8)])
check("an 8 mm cutter leaves the 6 mm bore: 226 mm3",
      near(row.get("cutter_mm3"), math.pi * 9 * 8, 20), row.get("cutter_mm3"))
m, row = one("Bore", setups=["+z"], tools=[mill(6, "drill")])
check("a 6 mm drill takes it", row.get("cutter_mm3", 99) < 12, row.get("cutter_mm3"))
m, row = one("Bore", setups=["+z"], tools=[mill(5, "drill")])
check("a 5 mm drill has no bore to plunge", row.get("cutter_mm3", 0) > 200, row)

section("Stated, not stated")
m = ask(body="Block", tools=[mill(6)])
check("no setups: NOT MEASURED, saying which", m.get("measured") is False
      and "`setups`" in m.get("summary", ""), m)
m, row = one("Under", setups=["+z"])
check("no tools: undercuts still measured, the rest not",
      near(row.get("unreached_mm3"), 1200, 40) and "leftover_mm3" not in row
      and m["answers"]["leftover"]["measured"] is False, m.get("answers"))
run('add_body("Blank", Part.makeBox(32,22,11,V(-1,-1,0)))')
m, row = one("Block", setups=["+z"], tools=[mill(6)], stock_body="Blank")
check("a stock body is the stock: 32x22x11 - 30x20x10 = 1744 mm3",
      near(row.get("removed_mm3", 0) + row.get("stock_left_outside_box_mm3", 0), 1744, 200),
      (row.get("removed_mm3"), row.get("stock_left_outside_box_mm3")))
m = ask(setups=["+z"], tools=[mill(6)], stock_body="Blank")
check("  ...and is not milled itself", all(r["body"] != "Blank" for r in m["bodies"]))
run('ops.delete_bodies(bodies=["Blank"])')
before = fingerprint()      # the blank above changed it; the rest must not
m, row = one("Block", setups=["+z"], tools=[mill(6)])
check("no stock: the volume removed is not measured",
      m["answers"]["removed"]["measured"] is False, m["answers"]["removed"])
m, row = one("Block", setups=["+z"], tools=[{"type": "flat", "diameter_mm": 6}], source=None)
check("an unsourced figure gives a result and is named a guess",
      row.get("leftover_mm3") == 0 and "diameter_mm" in " ".join(m["warnings"]), m["warnings"])
m = ask(setups=["+z"], tools=[mill(6)])
check("a bought body is named and not milled",
      {"body": "Servo", "kind": "bought"} in m.get("skipped_kind", [])
      and all(r["body"] != "Servo" for r in m["bodies"]), m.get("skipped_kind"))
m = ask(setups=["+z"], tools=[mill(6)], time_limit_s=1e-6)
# (the kernel's Python counts in 15 ms steps on Windows: a limit this short never passes)
check("a time limit says what it did not read", os.name == "nt" or m.get("complete") is False and m.get("not_read")
      and m["answers"]["leftover"]["complete"] is False, m.get("not_read"))
again = ask(body="Pocket", setups=["+z"], tools=[mill(6)])
check("an unchanged body at the same settings is not computed twice",
      again["bodies"][0].get("kept") is True, again["bodies"][0].get("seconds"))
check("the design was not changed", fingerprint() == before)

raise SystemExit(report(min_checks=33))
