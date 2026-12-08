"""Statics on the real kernel: the load each joint must hold (SIMULATION_MACHINES.md, tool 2).

The arm of `_arm_fixture.py` (steel: Link1 78.5 g with its centre 50 mm from the
shoulder, Link2 62.8 g with its centre 140 mm from the shoulder and 40 mm from
the elbow) with a 100 g payload at its tip, 180 mm from the shoulder and 80 mm
from the elbow. Every expectation below is `m g r`, worked out here from those
numbers with g = 9.80665 and NOT read off the answer:

    shoulder, arm straight out:  g (0.0785 x 0.050 + 0.0628 x 0.140 + 0.100 x 0.180)
                                 = 0.301233 N*m
    elbow, arm straight out:     g (0.0628 x 0.040 + 0.100 x 0.080) = 0.103088 N*m
    raised 45 degrees:           the shoulder's load times cos 45
    Shoulder 90 (hanging):       every lever is zero, so the load is zero
    Elbow 90, Shoulder 0:        the shoulder's lever for Link2 and the payload is
                                 100 mm (they hang from x = 100): g (0.0785 x 0.05
                                 + 0.0628 x 0.1 + 0.1 x 0.1) = 0.198145 N*m; the
                                 elbow's is zero (they hang straight down from it)

and a slider: a 20 x 20 x 20 steel carriage (62.8 g) with 100 g on it holds
0.1628 kg x g = 1.59658 N along its axis.

What the tests exist to keep true:

* ONLY WHAT IS OUTBOARD LOADS A JOINT: the elbow does not hold Link1, and
  the shoulder holds all of it.
* A MASS NOBODY GAVE MAKES THE LOAD INCOMPLETE, never a number that looks whole,
  and an INCOMPLETE load is not compared with a rating.
* A RATING IS THE CALLER'S, with its source; nothing is looked up.
* A PAYLOAD IS CARRIED BY A BODY: it moves with the arm as the pose changes.
* READS AND NEVER WRITES, as `mass` does.

Every check was broken on purpose; the list is in the commit.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

G = 9.80665
PAYLOAD = {"mass_g": 100, "source": "brief: 100 g at the tip", "body": "Link2",
           "at": [180, 0, 25]}


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-5):
    return a is not None and abs(a - b) <= tol


def joint(answer, name):
    return next((j for j in answer["joints"] if j["joint"] == name), None) \
        if answer else None


def fingerprint():
    reply = run("import json\nprint(json.dumps({k: str(v) for k, v in "
                "model.fingerprint().items()}, sort_keys=True))")
    return reply["stdout"]


SHOULDER_OUT = G * (0.0785 * 0.050 + 0.0628 * 0.140 + 0.100 * 0.180)
ELBOW_OUT = G * (0.0628 * 0.040 + 0.100 * 0.080)

# ═════════════════════════════════════════════════════════════════════════════
section("The two-link arm straight out: m g r, by hand")

fresh()
ok(ARM)
got, err = ask("statics", payload=PAYLOAD)
sh, el = joint(got, "Shoulder"), joint(got, "Elbow")
check("the shoulder holds g (m1 r1 + m2 r2 + m_p r_p) = 0.301233 N.m",
      sh and near(sh["load_abs"], SHOULDER_OUT, 2e-6), got or err)
check("the elbow holds only what is outboard of it: 0.103088 N.m",
      el and near(el["load_abs"], ELBOW_OUT, 2e-6), el)
check("the load is signed: the weights turn a +y axis the positive way",
      sh and sh["load"] > 0 and el["load"] > 0)
check("the elbow's outboard parts are Link2 only, the shoulder's both",
      el["outboard_parts"] == ["Link2Part"]
      and sh["outboard_parts"] == ["Link1Part", "Link2Part"], (sh, el))
check("outboard mass: 62.8 + 100 at the elbow, 78.5 + 62.8 + 100 at the shoulder",
      near(el["outboard_mass_g"], 162.8, 1e-3) and near(sh["outboard_mass_g"], 241.3, 1e-3))
terms = {t["name"]: t for t in sh["terms"]}
check("each term is listed with its lever, so it can be checked by hand",
      near(terms["Link1"]["lever_mm"], 50, 1e-3) and near(terms["Link2"]["lever_mm"], 140, 1e-3)
      and near(terms["payload"]["lever_mm"], 180, 1e-3)
      and near(terms["Link1"]["load"], G * 0.0785 * 0.05, 2e-6), terms)
check("and the base, which is inboard of both joints, is in neither",
      all(t["name"] != "Base" for t in sh["terms"] + el["terms"]))
check("the answer is complete and says static and joint-side",
      sh["complete"] and any("static only" in a for a in got["assumptions"])
      and any("JOINT-SIDE" in a for a in got["assumptions"]), got["assumptions"])
check("a horizontal axis with every centre on its plane carries the weight across "
      "the axis (0.2413 kg x g) and no bending moment",
      near(sh["carried"]["force_across_n"], G * 0.2413, 2e-5)
      and near(sh["carried"]["moment_across_nm"], 0, 1e-6), sh.get("carried"))

got, err = ask("statics")
check("with no payload the shoulder holds only the links: g (0.0785 x 0.05 + 0.0628 x 0.14)",
      near(joint(got, "Shoulder")["load_abs"], G * (0.0785 * 0.05 + 0.0628 * 0.14), 2e-6), got or err)

got, err = ask("statics", joints=["Elbow"], payload=PAYLOAD)
check("one joint can be asked for", got and [j["joint"] for j in got["joints"]] == ["Elbow"], got or err)

# ═════════════════════════════════════════════════════════════════════════════
section("The pose changes the lever")

got, err = ask("statics", payload=PAYLOAD, pose={"Shoulder": -45})
check("raised 45 degrees the shoulder's load is cos 45 of the straight-out load",
      joint(got, "Shoulder") and near(joint(got, "Shoulder")["load_abs"],
                                      SHOULDER_OUT * math.cos(math.radians(45)), 2e-6), got or err)
check("and the elbow's, still in line with the first link, the same fraction",
      near(joint(got, "Elbow")["load_abs"], ELBOW_OUT * math.cos(math.radians(45)), 2e-6))
got, err = ask("statics", payload=PAYLOAD, pose={"Shoulder": 90})
check("hanging straight down every lever is zero: no load on either joint",
      got and near(joint(got, "Shoulder")["load_abs"], 0, 1e-6)
      and near(joint(got, "Elbow")["load_abs"], 0, 1e-6), got or err)
got, err = ask("statics", payload=PAYLOAD, pose={"Elbow": 90})
check("Elbow 90: the shoulder's lever for Link2 and the payload is 100 mm: 0.198145 N.m",
      joint(got, "Shoulder") and near(joint(got, "Shoulder")["load_abs"],
                                      G * (0.0785 * 0.05 + 0.0628 * 0.1 + 0.1 * 0.1), 2e-6), got or err)
check("and the elbow, with Link2 and the payload hanging straight down from it, holds nothing",
      near(joint(got, "Elbow")["load_abs"], 0, 1e-6))
terms = {t["name"]: t for t in joint(got, "Shoulder")["terms"]}
check("the payload moved with the arm: it is at (100, 0, -55)",
      near(terms["payload"]["at_mm"][0], 100, 1e-3) and near(terms["payload"]["at_mm"][2], -55, 1e-3),
      terms["payload"])
got, err = ask("statics", payload=PAYLOAD, pose={"Shoulder": 30, "Elbow": -60})
# Link1 at 30 deg down, Link2 at -30 (up 30 from horizontal): levers by trigonometry.
expected = G * (0.0785 * 50 * math.cos(math.radians(30))
                + 0.0628 * (100 * math.cos(math.radians(30)) + 40 * math.cos(math.radians(-30)))
                + 0.100 * (100 * math.cos(math.radians(30)) + 80 * math.cos(math.radians(-30)))) / 1000
check("a CHAINED pose, Shoulder 30 and Elbow -60, matches the trigonometry",
      joint(got, "Shoulder") and near(joint(got, "Shoulder")["load_abs"], expected, 2e-6),
      (got or err, expected))

# ═════════════════════════════════════════════════════════════════════════════
section("A joint's axis turns with the joints below it")

# A yaw shoulder (axis z) then a pitch elbow (axis y in Link1's frame). At
# Shoulder 90 the arm points along +y and the elbow's axis points along -x.
# Link2's 62.8 g sits 40 mm along from the elbow: the elbow holds g x 0.0628 x
# 0.040. About the VERTICAL shoulder axis gravity has no torque at all. A load
# computed about the elbow's axis as drawn (+y), not as turned, would read zero.
fresh()
ok(ARM.replace("component_two='BasePart', motion='revolute', origin_x_mm=0,\n          origin_y_mm=0, origin_z_mm=25, axis='y')",
               "component_two='BasePart', motion='revolute', origin_x_mm=0,\n          origin_y_mm=0, origin_z_mm=25, axis='z')"))
got, err = ask("statics", pose={"Shoulder": 90})
el, sh = joint(got, "Elbow"), joint(got, "Shoulder")
check("the elbow's axis, turned by the shoulder's yaw, points along -x",
      el and near(el["axis_world"][0], -1, 1e-5) and near(el["axis_world"][1], 0, 1e-5), got or err)
check("and it holds g x 0.0628 x 0.040, which a fixed +y axis would read as zero",
      near(el["load_abs"], G * 0.0628 * 0.040, 2e-6), el)
check("a vertical axis feels no torque from gravity at all", near(sh["load_abs"], 0, 1e-6), sh)
check("the elbow's origin moved with the yaw: it is at (0, 100, 25)",
      near(el["origin_world_mm"][0], 0, 1e-3) and near(el["origin_world_mm"][1], 100, 1e-3), el)
# What the yaw joint's shaft or bearing carries instead (2026-12-04): no drive
# torque, but the whole arm's weight along its axis and the arm's overturning
# moment across it, g (m1 r1 + m2 r2) about the origin (the centres are at the
# origin's height, so the levers are 50 and 140 mm).
carried = sh and sh.get("carried")
check("a vertical axis still CARRIES the arm: its weight along the axis, g x 0.1413 kg",
      carried and near(abs(carried["force_along_n"]), G * 0.1413, 2e-5)
      and near(carried["force_across_n"], 0, 1e-6), carried)
check("  ...and the overturning moment across the axis, g (0.0785 x 0.05 + 0.0628 x 0.14) N.m",
      carried and near(carried["moment_across_nm"], G * (0.0785 * 0.05 + 0.0628 * 0.14), 2e-6),
      carried)
check("  ...said in the summary with no verdict",
      "across the axis" in sh["summary"] and "carries" in sh["summary"], sh["summary"])
fresh()
ok(ARM)

# ═════════════════════════════════════════════════════════════════════════════
section("A joint's rating is the caller's, with its source")

got, err = ask("statics", payload=PAYLOAD,
               ratings={"Shoulder": {"value": 0.5, "source": "datasheet: example servo"}})
sh = joint(got, "Shoulder")
check("under a rating: the ratio is 0.60 and it is within",
      sh and sh["within_rating"] is True and near(sh["ratio"], SHOULDER_OUT / 0.5, 1e-3), sh or err)
check("the summary says the rating and where it came from",
      "example servo" in sh["summary"] and "60%" in sh["summary"], sh["summary"])
got, err = ask("statics", payload=PAYLOAD,
               ratings={"Shoulder": {"value": 0.25, "source": "datasheet: x"}})
check("over a rating it is not within", joint(got, "Shoulder")["within_rating"] is False, got or err)
check("a joint with no rating says nothing of one",
      "rating" not in joint(got, "Elbow") and "within_rating" not in joint(got, "Elbow"))
got, err = ask("statics", payload=PAYLOAD, ratings={"Shoulder": {"value": 0.5, "source": "guess"}})
check("a guessed rating is flagged as a guess", joint(got, "Shoulder")["rating"]["guess"] is True, got or err)
_, err = ask("statics", ratings={"Shoulder": {"value": 0.5}})
check("a rating with no source is refused", "needs a `source`" in err, err)
_, err = ask("statics", ratings={"Wrist": {"value": 0.5, "source": "guess"}})
check("a rating for a joint that is not being tested is refused", "not one of the joints" in err, err)
_, err = ask("statics", ratings={"Shoulder": {"value": 0, "source": "guess"}})
check("a rating of zero is refused", "above 0" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("A mass nobody gave makes the load INCOMPLETE")

fresh()
ok(ARM)
ok("""
add_body('Servo', Part.makeBox(10, 10, 10, V(150, -5, 30)))
ops.make_component(component_name='ServoPart', body_names='Servo')
ops.joint(joint_name='ServoMount', component_one='ServoPart', component_two='Link2Part',
          motion='rigid', origin_x_mm=150, origin_y_mm=0, origin_z_mm=30)
""")
got, err = ask("statics", payload=PAYLOAD)
sh, el = joint(got, "Shoulder"), joint(got, "Elbow")
check("the servo has no material, so both joints are INCOMPLETE and name it",
      sh and not sh["complete"] and sh["missing"] == ["Servo"] and not el["complete"]
      and "INCOMPLETE" in sh["summary"] and "Servo" in sh["summary"], got or err)
check("the number is only the known masses', unchanged: 0.301233 N.m",
      near(sh["load_abs"], SHOULDER_OUT, 2e-6), sh)
got, err = ask("statics", payload=PAYLOAD,
               ratings={"Shoulder": {"value": 0.5, "source": "datasheet: x"}})
check("an INCOMPLETE load is not compared with a rating: neither within nor over",
      joint(got, "Shoulder")["within_rating"] is None, got or err)
got, err = ask("statics", payload=PAYLOAD,
               masses={"Servo": {"mass_g": 9, "source": "datasheet: SG90 page"}})
sh = joint(got, "Shoulder")
check("a stated mass completes it: the servo's 9 g sits at x = 155, adding g x 0.009 x 0.155",
      sh and sh["complete"] and near(sh["load_abs"], SHOULDER_OUT + G * 0.009 * 0.155, 2e-6), got or err)
got, err = ask("statics", payload=PAYLOAD,
               masses={"Servo": {"mass_g": 9, "source": "guess"}})
check("a guessed mass is named in the joint's summary",
      joint(got, "Shoulder")["guessed"] == ["Servo"] and "own estimate" in joint(got, "Shoulder")["summary"],
      got or err)
check("a rigid joint is skipped with a reason, not loaded",
      got and any("ServoMount" in s for s in got["skipped"]), got)

# ═════════════════════════════════════════════════════════════════════════════
section("A slider holds a force along its axis")

fresh()
ok("""
add_body('Post', Part.makeBox(40, 40, 10, V(-20, -20, 0)))
add_body('Carriage', Part.makeBox(20, 20, 20, V(-10, -10, 10)))
ops.set_material('steel')
ops.make_component(component_name='PostPart', body_names='Post', grounded='yes')
ops.make_component(component_name='CarriagePart', body_names='Carriage')
ops.joint(joint_name='Lift', component_one='CarriagePart', component_two='PostPart',
          motion='slider', origin_x_mm=0, origin_y_mm=0, origin_z_mm=10, axis='z')
""")
got, err = ask("statics", payload={"mass_g": 100, "source": "brief: 100 g", "body": "Carriage",
                                   "at": [0, 0, 30]})
lift = joint(got, "Lift")
check("the carriage (62.8 g) and 100 g hold 0.1628 kg x g = 1.59658 N along -z",
      lift and lift["unit"] == "N" and near(lift["load"], -0.1628 * G, 1e-5)
      and near(lift["load_abs"], 1.59658, 1e-4), got or err)
got, err = ask("statics", pose={"Lift": 25})
check("a slider's weight load does not depend on its travel",
      joint(got, "Lift") and near(joint(got, "Lift")["load_abs"], 0.0628 * G, 1e-5), got or err)

# ═════════════════════════════════════════════════════════════════════════════
section("Refusals say what to send")

fresh()
ok(ARM)
_, err = ask("statics", payload={"mass_g": 100, "source": "guess", "at": [180, 0, 25]})
check("a payload with no carrying body is refused", "needs `body`" in err, err)
_, err = ask("statics", payload={"mass_g": 100, "body": "Link2", "at": [180, 0, 25]})
check("a payload with no source is refused", "needs a `source`" in err, err)
_, err = ask("statics", payload={"mass_g": 100, "source": "guess", "body": "Ghost", "at": [0, 0, 0]})
check("a payload on a body that does not exist is refused", "not a body" in err, err)
_, err = ask("statics", extra=[{"name": "ballast", "mass_g": 10, "source": "guess", "at": [0, 0, 0]}])
check("a mass that no body carries is refused: it loads no joint", "needs `body`" in err, err)
_, err = ask("statics", joints=["Wrist"])
check("an unknown joint is refused and the joints are listed", "no joint named" in err and "Elbow" in err, err)
fresh()
ok("add_body('Lone', Part.makeBox(10, 10, 10))\nops.set_material('steel')")
_, err = ask("statics")
check("a design with no joints says so", "no joints" in err, err)
fresh()
ok(ARM)
got, err = ask("statics", payload={"mass_g": 100, "source": "datasheet: x", "body": "Link2",
                                   "at": [180, 0, 25]},
               force={"n": [0, 0, -2.0], "source": "brief: a 2 N push down", "body": "Link2",
                      "at": [180, 0, 25]})
check("a stated force at the tip adds its own term: 2 N x 0.180 m on the shoulder",
      joint(got, "Shoulder") and near(joint(got, "Shoulder")["load_abs"], SHOULDER_OUT + 2.0 * 0.18, 2e-6),
      got or err)

# ═════════════════════════════════════════════════════════════════════════════
section("They read and never write")

fresh()
ok(ARM)
ok("assembly.pose({'Shoulder': 20})")
before = fingerprint()
timeline = K.request("get_state")["state"]["timeline"]
for pose in ({"Shoulder": 90, "Elbow": 45}, {}, {"Elbow": -30}):
    ask("statics", pose=pose, payload=PAYLOAD)
check("the design's fingerprint is the same after the queries", fingerprint() == before)
check("the timeline has not moved", K.request("get_state")["state"]["timeline"] == timeline)
reply = ok("print([(j['name'], j['value']) for j in model.meta()['joints']])")
check("the joint values are where the design left them", "('Shoulder', 20.0)" in reply["stdout"],
      reply["stdout"])

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=44))
