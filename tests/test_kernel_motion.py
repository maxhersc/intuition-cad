"""Motion sweeps and reach on the real kernel (not `test_kernel_sweep`, which tests the sweep OPERATION) (SIMULATION_MACHINES.md, tool 3).

Answers known without the kernel:

* `GATE` (`_arm_fixture.py`): a bar swinging about +z into a fixed post first
  touches it at 12.0071 degrees, by trigonometry; the other way it never does.
  The post's corner (70, 20) is 15 mm from the bar's +y edge at rest, and
  closes on it as R sin(15.9454 - theta) - 5, which is 3.805 mm at 9 degrees.
* the two-link arm: touching at rest is not an overlap, and any turn that digs
  one link into its neighbour is a collision from the first degree; the reach
  of Link2 from the shoulder over a chained sweep is the farthest of its eight
  corners, found here with rotation matrices written for the test, not read off
  the answer.

What the tests exist to keep true:

* A COLLISION BEYOND THE START IS A COLLISION; ONE THAT WAS ALREADY THERE IS
  SAID, NOT RAISED. A pin through the bar overlaps it at 0 degrees: reported as
  already overlapping and not flagged as it turns away.
* A CUT-SHORT SWEEP NEVER SAYS CLEAR. `ok` is None and the summary says so.
* A COARSE SWEEP MISSES A THIN OBSTACLE AND SAYS ITS STEP (90 degrees) when
  the caller loosens `travel_mm`; BY DEFAULT IT CANNOT BE COARSE: no surface
  moves more than 1 mm between two samples, so the same request finds the
  post, and a step that is a whole tooth pitch (a 12-blade rotor at 30 deg,
  how a jammed exp5 gear train passed) is refined until the blade is seen.
* THEY READ AND NEVER WRITE.

Every check was broken on purpose; the list is in the commit.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _arm_fixture import ARM, GATE, GATE_ONSET_DEG  # noqa: E402
from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def fingerprint():
    reply = run("import json\nprint(json.dumps({k: str(v) for k, v in "
                "model.fingerprint().items()}, sort_keys=True))")
    return reply["stdout"]


def first(answer):
    cols = answer["sequences"][0]["collisions"] if answer else []
    return cols[0] if cols else None


# ═════════════════════════════════════════════════════════════════════════════
section("A bar into a post: the first contact, by trigonometry")

fresh()
ok(GATE)
got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30)
c = first(got)
check("the sweep finds the post and says it is not ok", got and got["ok"] is False and c, got or err)
check("the pair is the bar's part and the frame's",
      c and {c["a"], c["b"]} == {"BarPart", "FramePart"}, c)
check("the first step that hit is 15 degrees (step 5), the last clear one 12",
      c and c["step"] == 5 and near(c["pose"]["Swing"], 15, 1e-6)
      and near(c["last_clear_pose"]["Swing"], 12, 1e-6), c)
check("the onset is bisected to 12.007 degrees (the trigonometry), within the volume threshold",
      c and GATE_ONSET_DEG - 0.01 <= c["onset"]["Swing"] <= GATE_ONSET_DEG + 0.3, c)
check("the shared volume at the first hit is positive and in mm3",
      c and c["overlap_mm3"] > 0, c)
check("the summary names the parts, the angle and the volume",
      "COLLISION" in got["summary"] and "BarPart" in got["summary"]
      and "FramePart" in got["summary"] and "mm3" in got["summary"], got["summary"])
check("the step size is listed, so a thin obstacle's risk is visible",
      got["sequences"][0]["step"] == {"Swing": 3.0}
      and any("between two steps" in a for a in got["assumptions"]), got["sequences"][0])
check("the bar is the moving part, the frame is not",
      got["sequences"][0]["moving_parts"] == ["BarPart"], got["sequences"][0])

got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": -90}], steps=30)
check("turning the other way the bar never meets the post: ok, with the step in the summary",
      got and got["ok"] is True and got["complete"] and "no collision" in got["summary"]
      and "step -3" in got["summary"], got or err)
check("that was 31 poses and one pair", got and got["poses_tested"] == 31 and got["pairs_tested"] == 1, got)

got, err = ask("sweep", joints=["Swing"], steps=60)
check("the default range is the joint's limits: -90 to 90 finds the post at positive angles",
      got and got["sequences"][0]["range"] == {"Swing": [-90.0, 90.0]}
      and first(got) and first(got)["pose"]["Swing"] > 0, got or err)

got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=1)
check("a COARSE sweep (two poses, 90 degrees apart) misses the post, and says its step is 90",
      got and got["ok"] is True and got["sequences"][0]["step"] == {"Swing": 90.0}, got or err)

got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30,
               collisions=False, reach={"body": "Bar"})
check("with collisions off the post in the way is not looked for: ok is None, nothing listed, said so",
      got and got["ok"] is None and got["pairs_tested"] == 0 and not first(got)
      and "collisions were not tested" in got["summary"] and got["reach"]["max_mm"] > 100, got or err)

# ═════════════════════════════════════════════════════════════════════════════
section("A pair that is meant to touch")

got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30,
               ignore=[["FramePart", "BarPart", "the bar is meant to touch the post"]])
check("an ignored pair is not tested, and is echoed back with its reason",
      got and got["ok"] is True and got["pairs_tested"] == 0
      and got["ignored"][0]["why"] == "the bar is meant to touch the post", got or err)
_, err = ask("sweep", joints=["Swing"], ignore=[["FramePart", "BarPart", "ok"]])
check("an ignore with no real reason is refused", "needs a reason" in err, err)
_, err = ask("sweep", joints=["Swing"], ignore=[["Ghost", "BarPart", "a long enough reason"]])
check("an ignore naming no part is refused and lists the parts", "not a part" in err and "BarPart" in err, err)
_, err = ask("sweep", joints=["Swing"], ignore=[["FramePart", "BarPart"]])
check("an ignore of two names is refused", "[part, part, reason]" in err, err)

ok("add_body('Pin', Part.makeBox(10, 4, 20, V(40, -2, -10)))\nops.set_material('steel')\n"
   "assembly.get_part('FramePart').addObject(get_body('Pin'))")
got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": -30}], steps=10)
check("a pin through the bar overlaps it before the sweep by 10 x 4 x 10 = 400 mm3: said so",
      got and len(got["preexisting"]) == 1 and near(got["preexisting"][0]["overlap_mm3"], 400, 0.01)
      and "already overlapping" in got["summary"], got or err)
check("and as it turns away the overlap only shrinks, so it is not a collision",
      got and got["ok"] is True, got)
fresh()
ok(GATE)

# A pair already overlapping is listed ONCE, though each sequence of an `each` sweep sees it:
# the Wheel rides on the Bar and overlaps the Pin, so BOTH sequences test Wheel against Frame.
ok("add_body('Pin', Part.makeBox(10, 4, 20, V(40, -2, -10)))\nops.set_material('steel')\n"
   "assembly.get_part('FramePart').addObject(get_body('Pin'))\n"
   "add_body('Wheel', Part.makeBox(10, 4, 4, V(42, -1, -2)))\nops.set_material('steel')\n"
   "ops.make_component(component_name='WheelPart', body_names='Wheel')\n"
   "ops.joint(joint_name='Spin', component_one='WheelPart', component_two='BarPart', "
   "motion='revolute', origin_x_mm=47, origin_y_mm=0, origin_z_mm=0, axis='z')\n"
   "ops.joint_limit(joint_name='Spin', min_angle_deg=-90, max_angle_deg=90)")
got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": -30},
                                {"joint": "Spin", "from": 0, "to": 30}], steps=10, mode="each")
pairs = [frozenset((p["a"], p["b"])) for p in (got or {}).get("preexisting", [])]
check("an `each` sweep of two joints lists an overlapping pair once, not once per sequence",
      got and len(got["sequences"]) == 2 and frozenset(("WheelPart", "FramePart")) in pairs
      and len(pairs) == len(set(pairs))
      and got["summary"].count("WheelPart and FramePart") + got["summary"].count("FramePart and WheelPart") == 1,
      got or err)
fresh()
ok(GATE)

# ═════════════════════════════════════════════════════════════════════════════
section("A gap that closes")

got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": 12}], steps=12, min_gap_mm=5)
c = first(got)
# R sin(15.9454 - 9) - 5 = 3.805 mm at 9 degrees; at 8 degrees it is 5.07, still clear.
check("with min_gap 5 mm the first hit is at 9 degrees, a GAP hit of 3.805 mm",
      c and c["kind"] == "gap" and c["step"] == 9 and near(c["gap_mm"], 3.805, 0.01), got or err)
check("the summary says gap, not overlap", got and "within 5 mm" in got["summary"], got and got["summary"])
got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": 8}], steps=8, min_gap_mm=5)
check("to 8 degrees the gap is still over 5 mm: ok", got and got["ok"] is True, got or err)
# The gap at the start is 15 mm. With min_gap 20 the pair STARTS inside the
# limit: only a gap that closes below where it began counts.
got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": -30}], steps=10, min_gap_mm=20)
check("a pair that starts closer than min_gap and moves AWAY is not a hit", got and got["ok"] is True, got or err)
got, err = ask("sweep", travel_mm=1000, joints=[{"joint": "Swing", "from": 0, "to": 12}], steps=12, min_gap_mm=20)
check("one that starts inside it and CLOSES further is, at the first step",
      first(got) and first(got)["kind"] == "gap" and first(got)["step"] == 1, got or err)

# ═════════════════════════════════════════════════════════════════════════════
section("Cut short: never clear")

got, err = ask("sweep", joints=["Swing"], steps=60, time_limit_s=1e-9)
check("a sweep cut by the time limit is not ok and is not a collision: ok is None",
      got and got["ok"] is None and got["complete"] is False, got or err)
check("the summary says CUT SHORT and that it does not say the range is clear",
      got and "CUT SHORT" in got["summary"] and "does not say the range is clear" in got["summary"],
      got and got["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("The arm: touching is not overlapping, and a turn that digs in is")

fresh()
ok(ARM)
got, err = ask("sweep", joints=[{"joint": "Elbow", "from": 0, "to": 30}], steps=10)
c = first(got)
check("the links touch at the elbow with no gap, so turning it digs Link2 into Link1: a collision",
      got and not got["preexisting"] and c and {c["a"], c["b"]} == {"Link1Part", "Link2Part"}, got or err)
check("from the first degree: the onset is under half a degree",
      c and c["onset"]["Elbow"] < 0.5, c)
got, err = ask("sweep", joints=[{"joint": "Elbow", "from": 0, "to": 30}], steps=10,
               ignore=[["Link1Part", "Link2Part", "the elbow is a hinge with no gap in this model"]])
check("ignoring that pair, the elbow sweep is clear", got and got["ok"] is True, got or err)
got, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": 20}], steps=10)
c = first(got)
check("the shoulder turning DOWN digs Link1 into the base: a collision",
      c and {c["a"], c["b"]} == {"Link1Part", "BasePart"}, got or err)
got, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": -80}], steps=16)
check("turning UP the shoulder is clear (the elbow's links move with it)",
      got and got["ok"] is True and sorted(got["sequences"][0]["moving_parts"]) == ["Link1Part", "Link2Part"],
      got or err)
check("both links count as moving when the shoulder turns", got and got["pairs_tested"] == 3, got)

_, err = ask("sweep", joints=["Shoulder"])
check("a joint with no limits and no range given is refused, naming it",
      "no limit to sweep to" in err and "Shoulder" in err, err)
ok("ops.joint_limit(joint_name='Shoulder', min_angle_deg=-90, max_angle_deg=20)")
_, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": 45}])
check("a range beyond the limits is refused with the limits", "outside its limits" in err, err)
_, err = ask("sweep", joints=["Wrist"])
check("an unknown joint is refused", "no joint named" in err, err)
_, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 5, "to": 5}])
check("a range of one value is refused", "to itself" in err, err)
_, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": -80}], steps=500)
check("more poses than one call may test is refused", "more than the 200" in err, err)
_, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": -80}], mode="both")
check("an unknown mode is refused", "`mode`" in err, err)
_, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": -80, "colour": 1}])
check("a stray field is refused", "no field" in err, err)

fresh()
ok("add_body('Lone', Part.makeBox(10, 10, 10))")
_, err = ask("sweep")
check("a design with no joints says so", "no joints" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("Reach: the farthest point of a body over the sweep")


def rot_y(p, pivot, deg):
    """p turned right-handed about +y through pivot (x' = x cos + z sin)."""
    a = math.radians(deg)
    x, y, z = (p[0] - pivot[0], p[1], p[2] - pivot[2])
    return (pivot[0] + x * math.cos(a) + z * math.sin(a), y,
            pivot[2] - x * math.sin(a) + z * math.cos(a))


LINK2 = [(x, y, z) for x in (100, 180) for y in (-5, 5) for z in (20, 30)]


def link2_corners(shoulder, elbow):
    out = []
    for c in LINK2:
        c = rot_y(c, (100, 0, 25), elbow)
        out.append(rot_y(c, (0, 0, 25), shoulder))
    return out


fresh()
ok(ARM)
# Together: Shoulder 0 -> -60 while Elbow 0 -> 90 in lockstep, 30 steps.
got, err = ask("sweep", joints=[{"joint": "Shoulder", "from": 0, "to": -60},
                                {"joint": "Elbow", "from": 0, "to": 90}],
               steps=30, mode="together", reach={"body": "Link2", "from_point": [0, 0, 25]},
               travel_mm=1000,
               ignore=[["Link1Part", "Link2Part", "the elbow is a hinge with no gap here"]])
best = max(((math.dist(c, (0, 0, 25)), k, c) for k in range(31)
            for c in link2_corners(-60 * k / 30, 90 * k / 30)))
r = got["reach"] if got else None
check("together mode is ONE sweep of 31 poses over both joints",
      got and len(got["sequences"]) == 1 and got["poses_tested"] == 31
      and got["sequences"][0]["joints"] == ["Shoulder", "Elbow"], got or err)
check("the reach of Link2 from the shoulder is the farthest corner over the chain, by rotation matrices",
      r and near(r["max_mm"], best[0], 2e-3), (r, best))
# (Not where the arm is straight: a corner swings out a little as the shoulder
# rises and the elbow bends, 180.223 at step 1 against 180.139 straight out.)
check("it is at the step the brute force finds (step 1: Shoulder -2, Elbow 3), not at the straight arm",
      r and best[1] == 1 and near(r["pose"]["Shoulder"], -2, 1e-6) and near(r["pose"]["Elbow"], 3, 1e-6)
      and r["max_mm"] > math.sqrt(180**2 + 50), (r, best))
check("the reach says it reads short by at most the tessellation, never long",
      r and "never long" in r["note"], r)
check("the box the body swept through is listed",
      r and r["box_mm"]["max"][0] > 179.9 and r["box_mm"]["min"][2] < 25, r)
# (The two top end corners tie, +y and -y: either is the farthest.)
check("the point is one of the corners the rotation matrices put there",
      r and any(all(near(a, b, 2e-3) for a, b in zip(r["point_mm"], c))
                for c in link2_corners(-2, 3)), (r, best))

got, err = ask("sweep", joints=[{"joint": "Elbow", "from": -60, "to": 60}], steps=120,
               reach={"body": "Link2"},
               ignore=[["Link1Part", "Link2Part", "the elbow is a hinge with no gap here"]])
check("the default origin is the swept joint's: Link2's corner is always sqrt(80^2 + 5^2 + 5^2) from the elbow",
      got and near(got["reach"]["max_mm"], math.sqrt(80**2 + 50), 2e-3)
      and near(got["reach"]["from_mm"][0], 100, 1e-6), got or err)
_, err = ask("sweep", joints=[{"joint": "Elbow", "from": 0, "to": 10}], reach={"body": "Ghost"})
check("a reach on a body that does not exist is refused", "`reach` needs `body`" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("By default a sweep cannot be coarse: no surface moves more than 1 mm")

fresh()
ok(GATE)
got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=1)
s0 = got["sequences"][0] if got else {}
check("the coarse request (one step of 90 degrees) is refined and FINDS the post",
      got and got["ok"] is False and first(got) and first(got)["b"] == "FramePart", got or err)
check("its onset is the trigonometric one (12.0071 degrees)",
      first(got) and near(first(got)["onset"]["Swing"], GATE_ONSET_DEG, 0.06), first(got))
check("no surface moved more than 1 mm between two samples, and the sequence says so",
      s0 and 0 < s0["travel_mm"] <= 1.0, s0)
check("the bound is the bar's far corner: 90 degrees at R = 100.12 mm needs about 158 steps",
      s0 and 150 <= s0["poses"] - 1 <= 170, s0.get("poses"))
check("the assumptions say what the mesh pre-filter can miss",
      got and any("tessellated" in a for a in got["assumptions"]), got)
got, err = ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=1, travel_mm=0)
check("a travel of 0 is refused", "travel_mm" in err, err)

ROTOR = """
hub = Part.makeCylinder(10, 10, V(0, 0, 0))
for k in range(12):
    blade = Part.makeBox(20, 4, 10, V(10, -2, 0))
    blade.rotate(V(0, 0, 0), V(0, 0, 1), 30 * k)
    hub = hub.fuse(blade)
add_body('Rotor', hub.removeSplitter())
post = Part.makeBox(3, 3, 10, V(20.5, -1.5, 0))
post.rotate(V(0, 0, 0), V(0, 0, 1), 15)
add_body('Post', post)
add_body('Base', Part.makeBox(80, 80, 5, V(-40, -40, -10)))
ops.make_component(component_name='Frame', body_names='Base,Post', grounded='yes')
ops.make_component(component_name='Spinner', body_names='Rotor')
ops.joint(joint_name='Spin', component_one='Spinner', component_two='Frame',
          motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='z')
ops.joint_limit(joint_name='Spin', min_angle_deg=-360, max_angle_deg=360)
"""
fresh()
ok(ROTOR)
got, err = ask("sweep", joints=[{"joint": "Spin", "from": 0, "to": 360}], steps=12, travel_mm=1000)
check("ALIASED: 12 steps of 30 degrees, one blade pitch, see nothing",
      got and got["ok"] is True, got or err)
got, err = ask("sweep", joints=["Spin"])
check("by default the same sweep finds the blade meeting the post",
      got and got["ok"] is False and first(got) and {first(got)["a"], first(got)["b"]} == {"Spinner", "Frame"},
      got or err)
start = got["sequences"][0]["range"]["Spin"][0] if got else 0
check("and where: a blade edge first reaches the post 4 to 8 degrees from the start (rest)",
      first(got) and 4.0 <= abs(first(got)["onset"]["Spin"] - start) <= 8.0, first(got))
check("a lone revolute joint is swept over one turn, not two, and says so",
      got and got["one_turn"] == ["Spin"] and "one full turn" in got["summary"]
      and abs(got["sequences"][0]["range"]["Spin"][1] - got["sequences"][0]["range"]["Spin"][0]) == 360,
      got)

# ═════════════════════════════════════════════════════════════════════════════
section("They read and never write")

fresh()
ok(GATE)
ok("assembly.pose({'Swing': 20})")
before = fingerprint()
timeline = K.request("get_state")["state"]["timeline"]
ask("sweep", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30, reach={"body": "Bar"})
ask("sweep", joints=["Swing"], steps=10, min_gap_mm=3)
check("the design's fingerprint is the same after the sweeps", fingerprint() == before)
check("the timeline has not moved", K.request("get_state")["state"]["timeline"] == timeline)
reply = ok("print([(j['name'], j['value']) for j in model.meta()['joints']])")
check("the joint is still at 20 degrees where the design left it", "('Swing', 20.0)" in reply["stdout"],
      reply["stdout"])

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=58))
