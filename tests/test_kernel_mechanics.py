"""Mass and balance on the real kernel (SIMULATION_MACHINES.md, tool 1).

Answers that are known without the kernel:

* a 10 x 20 x 30 mm steel block is 6 cm3 x 7.85 = 47.1 g, centred on its box;
* an L of two boxes has its centre of mass at (11, 5, 11), where the middle of
  its bounding box (15, 5, 15) is wrong, so a result read from the box fails;
* the two-link arm of `_arm_fixture.py`: 251.2 + 78.5 + 62.8 = 392.5 g with
  its centre at x = 32.4, outside the 40 mm base by 12.4 mm; raised straight up
  (Shoulder -90) the centre is over the middle of the base, 20 mm from every
  edge; and the centres of the links at Shoulder 90 and at Shoulder 90 with
  Elbow 90 are worked out by hand in the comments below.

What the tests exist to keep true:

* A POSE IS COMPUTED, NEVER APPLIED. The design's fingerprint, parts' placements
  and joint values are the same after a battery of queries as before, and the
  computed pose equals the one `assembly.pose` really applies.
* A MASS NOBODY GAVE IS NAMED, NEVER ZERO. A body with no material makes the
  total INCOMPLETE and a balance verdict unproven in both directions.
* A STATED NUMBER CARRIES ITS SOURCE, and a guess is printed as a guess.

Every check was broken on purpose; the list is in the commit.

SKIPS when no kernel is installed.
"""
import json
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _arm_fixture import ARM, C_BASE, C_LINK1, C_LINK2, M_BASE, M_LINK1, M_LINK2  # noqa: E402
from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402


def ask(query, **args):
    """The answer, or the refusal's last line when there is none."""
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def near_pt(p, q, tol=1e-3):
    return p is not None and all(abs(x - y) <= tol for x, y in zip(p, q))


def row(answer, name):
    return next((b for b in answer["bodies"] if b["name"] == name), None)


def fingerprint():
    reply = run("import json\nprint(json.dumps({k: str(v) for k, v in "
                "model.fingerprint().items()}, sort_keys=True))")
    return reply["stdout"]


# ═════════════════════════════════════════════════════════════════════════════
section("Mass: volume x density, at the exact solid's centre")

fresh()
ok("add_body('Block', Part.makeBox(10, 20, 30))\nops.set_material('steel')")
got, err = ask("mass")
blk = row(got, "Block") if got else None
check("a 10 x 20 x 30 steel block is 47.1 g", blk and near(blk["mass_g"], 47.1), got or err)
check("and its volume is 6000 mm3", blk and near(blk["volume_mm3"], 6000, 1e-3), blk)
check("its centre is the middle of the box", blk and near_pt(blk["com_mm"], (5, 10, 15)), blk)
check("the assembly is that block", got and near(got["total_mass_g"], 47.1)
      and near_pt(got["com_mm"], (5, 10, 15)), got)
check("nothing is missing and the answer says it is complete",
      got and got["complete"] and not got["missing"] and not got["lower_bound"])
check("the answer says where the density came from",
      got and any("material table" in a for a in got["assumptions"]), got)

fresh()
ok("""
_a = Part.makeBox(30, 10, 10)                          # 3000 mm3, centre (15, 5, 5)
_b = Part.makeBox(10, 10, 20, V(0, 0, 10))             # 2000 mm3, centre (5, 5, 20)
add_body('L', _a.fuse(_b).removeSplitter())
ops.set_material('aluminium')
""")
got, err = ask("mass")
blk = row(got, "L") if got else None
check("an L of two boxes: 5 cm3 of aluminium is 13.5 g",
      blk and near(blk["mass_g"], 13.5), got or err)
check("its centre of mass is (11, 5, 11), not the middle of its box (15, 5, 15)",
      blk and near_pt(blk["com_mm"], (11, 5, 11)), blk)

# ═════════════════════════════════════════════════════════════════════════════
section("Mass: a body nobody gave a mass is named, never zero")

fresh()
ok("add_body('Steel', Part.makeBox(10, 10, 10))\nops.set_material('steel')\n"
   "add_body('Servo', Part.makeBox(10, 10, 10, V(20, 0, 0)))")
got, err = ask("mass")
check("the total counts only what has a mass: 7.85 g",
      got and near(got["total_mass_g"], 7.85), got or err)
check("the body with no material is listed as missing",
      got and got["missing"] == ["Servo"] and row(got, "Servo")["mass_g"] is None, got)
check("so the total is a lower bound and the summary says INCOMPLETE",
      got and got["lower_bound"] and not got["complete"]
      and "INCOMPLETE" in got["summary"] and "Servo" in got["summary"], got)
check("the centre is only that of what has a mass",
      got and near_pt(got["com_mm"], (5, 5, 5)), got)
got, err = ask("mass", masses={"Servo": {"mass_g": 9.0, "source": "datasheet: SG90"}})
check("a stated mass completes it: 16.85 g, centre between the two",
      got and got["complete"] and near(got["total_mass_g"], 16.85)
      and near(got["com_mm"][0], (7.85 * 5 + 9.0 * 25) / 16.85), got or err)
check("the stated mass carries its source in the answer",
      got and "datasheet: SG90" in json.dumps(row(got, "Servo")), got)
got, err = ask("mass", masses={"Servo": {"mass_g": 9.0, "source": "guess"}})
check("a guessed mass is named as a guess in the summary and the list",
      got and got["guessed"] == ["Servo"] and "own estimate" in got["summary"], got or err)
_, err = ask("mass", masses={"Servo": {"mass_g": 9.0}})
check("a stated mass with no source is refused", "needs a `source`" in err, err)
_, err = ask("mass", masses={"Servo": {"mass_g": 9.0, "source": "about right"}})
check("a source that is not tagged is refused", "must start with one of" in err, err)
_, err = ask("mass", masses={"Ghost": {"mass_g": 9.0, "source": "guess"}})
check("a mass for a body that does not exist is refused and lists the bodies",
      "not a body" in err and "Servo" in err, err)
_, err = ask("mass", masses={"Servo": {"mass_g": -1, "source": "guess"}})
check("a negative mass is refused", "above 0" in err, err)
_, err = ask("mass", masses={"Servo": {"mass_g": 5, "source": "guess", "colour": 1}})
check("a stray field is refused", "no field" in err, err)
got, err = ask("mass", extra=[{"name": "Payload", "mass_g": 100, "source": "brief: 100 g",
                               "at": [50, 0, 0]}])
check("an extra point mass is added where it is put",
      got and near(got["total_mass_g"], 107.85)
      and near(got["com_mm"][0], (7.85 * 5 + 100 * 50) / 107.85), got or err)
_, err = ask("mass", extra=[{"name": "Payload", "mass_g": 100, "source": "guess"}])
check("an extra mass with no place is refused", "needs `at`" in err, err)
_, err = ask("mass", extra=[{"mass_g": 100, "source": "guess", "at": [0, 0, 0]}])
check("an extra mass with no name is refused", "needs a `name`" in err, err)

fresh()
_, err = ask("mass")
check("an empty design has nothing to weigh", "no body" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("The arm: masses and centres by hand")

fresh()
ok(ARM)
got, err = ask("mass")
check("the base, the links and the total are 251.2, 78.5, 62.8, 392.5 g",
      got and near(row(got, "Base")["mass_g"], M_BASE)
      and near(row(got, "Link1")["mass_g"], M_LINK1)
      and near(row(got, "Link2")["mass_g"], M_LINK2)
      and near(got["total_mass_g"], 392.5), got or err)
check("each body's centre is where the box is",
      got and near_pt(row(got, "Base")["com_mm"], C_BASE)
      and near_pt(row(got, "Link1")["com_mm"], C_LINK1)
      and near_pt(row(got, "Link2")["com_mm"], C_LINK2), got)
check("the assembly's centre is x = 32.4 (12717 / 392.5)",
      got and near(got["com_mm"][0], 32.4) and near(got["com_mm"][1], 0)
      and near(got["com_mm"][2], (M_BASE * 10 + (M_LINK1 + M_LINK2) * 25) / 392.5),
      got)
check("parts are listed with their own mass",
      got and {p["part"]: p["mass_g"] for p in got["parts"]}
      == {"BasePart": M_BASE, "Link1Part": M_LINK1, "Link2Part": M_LINK2}, got)

# A pose is a chain. Shoulder 90 turns Link1 about +y through (0, 0, 25), which
# takes +x to -z: Link1's centre (50, 0, 25) is 50 along the link from the
# pivot and lands at (0, 0, -25); Link2's (140, 0, 25) is 140 out: (0, 0, -115).
got, err = ask("mass", pose={"Shoulder": 90})
check("at Shoulder 90 the links hang straight down, centres worked out by hand",
      got and near_pt(row(got, "Link1")["com_mm"], (0, 0, -25))
      and near_pt(row(got, "Link2")["com_mm"], (0, 0, -115)), got or err)
check("the base has not moved", got and near_pt(row(got, "Base")["com_mm"], C_BASE), got)
check("and the answer says which pose it is", got and "Shoulder = 90" in " ".join(got["assumptions"]), got)
# Elbow 90 alone: Link2 turns about +y through (100, 0, 25); its centre is 40
# along from the elbow, and lands 40 below it: (100, 0, -15).
got, err = ask("mass", pose={"Elbow": 90})
check("Elbow 90 alone drops Link2's centre to (100, 0, -15)",
      got and near_pt(row(got, "Link2")["com_mm"], (100, 0, -15))
      and near_pt(row(got, "Link1")["com_mm"], C_LINK1), got or err)
# Both: the elbow is at (0, 0, -75) after the shoulder; Link2 is 40 along its
# own frame, turned 90 by the elbow and then 90 by the shoulder: back along
# -x, so (-40, 0, -75).
got, err = ask("mass", pose={"Shoulder": 90, "Elbow": 90})
check("a CHAIN: Shoulder 90 then Elbow 90 puts Link2's centre at (-40, 0, -75)",
      got and near_pt(row(got, "Link2")["com_mm"], (-40, 0, -75)), got or err)

# The computed pose must be the one the kernel really applies.
before = {}
for pose_values in ({"Shoulder": 37.5, "Elbow": -52.0}, {"Shoulder": -90, "Elbow": 110}):
    computed, err = ask("mass", pose=pose_values)
    reply = ok(f"assembly.pose({pose_values!r})\n"
               "import json\nprint(json.dumps({n: list(model.shape_of(n).Solids[0]"
               ".CenterOfMass) for n in ('Base', 'Link1', 'Link2')}))\n"
               "assembly.pose({})")
    real = json.loads(reply["stdout"].strip().splitlines()[-1])
    check(f"the computed pose equals the applied one at {pose_values}",
          computed and all(near_pt(row(computed, n)["com_mm"], real[n], 1e-3)
                           for n in real), (computed or err, real))

_, err = ask("mass", pose={"Wrist": 10})
check("a pose for a joint that does not exist is refused and lists the joints",
      "no joint named" in err and "Elbow" in err, err)
ok("ops.joint_limit(joint_name='Elbow', min_angle_deg=0, max_angle_deg=120)")
_, err = ask("mass", pose={"Elbow": 150})
check("a pose beyond a joint's limits is refused, with the limits",
      "outside its limits" in err and "120" in err, err)
got, err = ask("mass", pose={"Elbow": 120})
check("on the limit is allowed", got is not None, err)

# ═════════════════════════════════════════════════════════════════════════════
section("Balance: the centre of mass over the base")

fresh()
ok(ARM)
got, err = ask("balance")
check("as built the centre (x = 32.4) is OUTSIDE the 40 mm base by 12.4 mm",
      got and near(got["margin_mm"], -12.4, 1e-3) and not got["over_support"], got or err)
check("the support is the base's four bottom corners",
      got and sorted(map(tuple, got["support_hull_mm"]))
      == [(-20, -20), (-20, 20), (20, -20), (20, 20)], got)
check("the summary says it is outside, with the number",
      got and "OUTSIDE" in got["summary"] and "12.40" in got["summary"], got)
got, err = ask("balance", pose={"Shoulder": -90, "Elbow": 0})
# Raised straight up the links add nothing to x: the centre is at x = 0.
check("raised straight up the centre is over the middle: 20 mm from every edge",
      got and near_pt(got["com_mm"][:2], (0, 0)) and near(got["margin_mm"], 20)
      and got["over_support"], got or err)
got, err = ask("balance", footprint=[[-40, -40], [40, -40], [40, 40], [-40, 40]])
check("a wider footprint the caller states: 40 - 32.4 = 7.6 mm inside",
      got and near(got["margin_mm"], 7.6, 1e-3) and got["over_support"]
      and "the caller" in got["support_from"], got or err)
got, err = ask("balance", extra=[{"name": "Counterweight", "mass_g": 392.5,
                                  "source": "guess", "at": [-32.4, 0, 10]}])
check("a counterweight at x = -32.4 brings the centre to x = 0: 20 mm inside",
      got and near(got["margin_mm"], 20, 1e-3) and got["guessed"] == ["Counterweight"], got or err)
_, err = ask("balance", footprint=[[0, 0], [1, 1]])
check("a footprint of two points is refused", "polygon" in err, err)
_, err = ask("balance", footprint=[[0, 0], [10, 0], [20, 0]])
check("a footprint on a line is refused", "no area" in err, err)

ok("add_body('Plain', Part.makeBox(10, 10, 10, V(0, 100, 0)))")
got, err = ask("balance")
check("a body with no material makes the verdict INCOMPLETE and proves nothing",
      got and not got["complete"] and "INCOMPLETE" in got["summary"]
      and "neither" in got["summary"], got or err)

fresh()
ok("add_body('Lone', Part.makeBox(10, 10, 10))\nops.set_material('steel')")
_, err = ask("balance")
check("with nothing grounded and no footprint it says what to do",
      "nothing is grounded" in err and "footprint" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("They read and never write")

fresh()
ok(ARM)
ok("assembly.pose({'Shoulder': 20})")
state_before = fingerprint()
steps_before = K.request("get_state")["state"]["timeline"]
for q, a in (("mass", {"pose": {"Shoulder": 90, "Elbow": 45}}), ("mass", {}),
             ("balance", {"pose": {"Shoulder": -45}}),
             ("balance", {"footprint": [[-40, -40], [40, -40], [40, 40]]})):
    ask(q, **a)
check("the design's fingerprint is the same after the queries", fingerprint() == state_before)
check("the timeline has not moved", K.request("get_state")["state"]["timeline"] == steps_before)
reply = ok("print([(j['name'], j['value']) for j in model.meta()['joints']])")
check("the joint values are still where the design left them",
      "('Shoulder', 20.0)" in reply["stdout"], reply["stdout"])
got, err = ask("nonsense")
check("an unknown query lists the machine tests too",
      err and "mass" in err and "balance" in err and "distance" in err, err)
_, err = ask("mass", colour="red")
check("a stray argument is refused with the arguments that exist",
      "no argument" in err and "pose" in err, err)

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=50))
