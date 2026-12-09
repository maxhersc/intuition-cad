"""A motion link's efficiency on the real kernel: statics at the motor's own shaft.

THE TRAIN, by hand. A steel frame below; an input disc on joint `Motor` and an
output disc on joint `Out`, both turning about +y, centred at (0, 0, 50) and
(24, 0, 50), linked -1/3 (an outside pair, 3:1). Each disc's centre of mass is on
its own axle, so it loads nothing. 100 g stated on the output at (124, 0, 50),
100 mm out:

    Out holds    0.1 kg x 9.80665 x 0.1 m              = 0.0980665 N*m
    Motor holds  -1/3 x 0.0980665 / 0.8                 = -0.0408610 N*m

THE SCREW. A steel nut (10 mm cube, 7.85 g) with 100 g on it slides along +z on
joint `Nut`; joint `Screw` turns about +z with lead 8 mm. The nut's guide holds
F = 0.10785 x 9.80665 = 1.057647 N, downward; the screw holds
F x 0.008 / (2 pi) / 0.4.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, SLOW, fresh  # noqa: E402

import program_recipe as pr  # noqa: E402

G = 9.80665
OUT = 0.1 * G * 0.1
FORCE = 0.10785 * G

TRAIN = '''
add_body("Frame", Part.makeBox(60, 20, 5, V(-15, -10, 0)))
add_body("In", Part.makeCylinder(6, 5, V(0, 0, 50), V(0, 1, 0)))
add_body("Wheel", Part.makeCylinder(18, 5, V(24, 0, 50), V(0, 1, 0)))
ops.set_material("steel")
make_part("FramePart", ["Frame"], grounded=True)
make_part("InPart", ["In"])
make_part("WheelPart", ["Wheel"])
joint("Motor", moving="InPart", fixed="FramePart", kind="revolute", origin=(0, 0, 50), axis="+Y")
joint("Out", moving="WheelPart", fixed="FramePart", kind="revolute", origin=(24, 0, 50), axis="+Y")
LINK
'''

SCREW = '''
add_body("Frame", Part.makeBox(60, 20, 5, V(-15, -10, 0)))
add_body("Rod", Part.makeCylinder(3, 50, V(0, 0, 10)))
add_body("Nut", Part.makeBox(10, 10, 10, V(15, -5, 20)))
ops.set_material("steel")
make_part("FramePart", ["Frame"], grounded=True)
make_part("RodPart", ["Rod"])
make_part("NutPart", ["Nut"])
joint("Screw", moving="RodPart", fixed="FramePart", kind="revolute", origin=(0, 0, 0), axis="+Z")
joint("Nut", moving="NutPart", fixed="FramePart", kind="slider", origin=(20, 0, 25), axis="+Z")
link("thread", "Screw", "Nut", lead_mm=8, efficiency=0.4, efficiency_source="datasheet: screw page")
'''

PAYLOAD = {"mass_g": 100, "source": "brief: 100 g on the output", "body": "Wheel",
           "at": [124, 0, 50]}


def build(code):
    fresh()
    reply = K.request("execute_script", script=pr.script(code), timeout=120)
    if reply["status"] != "success":
        print("   build failed:", reply["error"])
    return reply


def train(link):
    return build(TRAIN.replace("LINK", link))


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def joint(answer, name):
    return next((j for j in answer["joints"] if j["joint"] == name), None) if answer else None


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


try:
    section("3:1 at 80 %, judged at the motor's shaft")
    r = train('link("pair", "Motor", "Out", -1 / 3, efficiency=0.8, '
              'efficiency_source="datasheet: gear page")')
    check("it builds", r["status"] == "success", (r.get("error") or "")[-300:])
    links = (r.get("state") or {}).get("motion_links") or []
    check("the state carries the efficiency and its source",
          links and links[0].get("efficiency") == 0.8
          and links[0].get("efficiency_source") == "datasheet: gear page", links)
    records, _ = ask("joint_records")
    check("joint_records carries it under `efficiency`",
          records["links"][0].get("efficiency") == 0.8, records["links"])
    got, why = ask("statics", payload=PAYLOAD,
                   ratings={"Motor": {"value": 0.05, "source": "datasheet: motor page"}})
    motor, out = joint(got, "Motor"), joint(got, "Out")
    check("it answers", got is not None, why)
    check("the output holds m g r", near(out["load"], OUT), out and out["load"])
    check("the motor holds a third of it, over 0.8", near(motor["load"], -OUT / 3 / 0.8),
          motor and motor["load"])
    check("the rating is judged at the motor's shaft",
          motor["within_rating"] is True and near(motor["ratio"], OUT / 3 / 0.8 / 0.05, 1e-4))
    row = motor["through_links"][0]
    check("the path is listed", row["link"] == "pair" and row["driven"] == "Out"
          and near(row["driven_load"], OUT) and row["efficiency"] == 0.8, row)
    check("the output says who drives it", out["driven_by"] == [{"link": "pair", "joint": "Motor"}])
    check("the words give the efficiency", "efficiency 0.8" in motor["summary"], motor["summary"])
    check("nothing is guessed and nothing unstated",
          motor["guessed"] == [] and "efficiency_not_stated" not in motor)
    check("the assumptions say how it is carried",
          any("DRIVING direction" in a for a in got["assumptions"]))
    only, _ = ask("statics", payload=PAYLOAD, joints=["Motor"])
    check("asked for the motor alone it is still carried",
          [j["joint"] for j in only["joints"]] == ["Motor"]
          and near(only["joints"][0]["load"], -OUT / 3 / 0.8))

    section("none stated is 1, and said; a guess is named")
    train('link("pair", "Motor", "Out", -1 / 3)')
    got, _ = ask("statics", payload=PAYLOAD)
    motor = joint(got, "Motor")
    check("lossless", near(motor["load"], -OUT / 3), motor["load"])
    check("and said", motor.get("efficiency_not_stated") == ["pair"]
          and "taken as 1" in motor["summary"], motor["summary"])
    r = train('link("pair", "Motor", "Out", -1 / 3, efficiency=0.7)')
    check("an unsourced one is kept as a guess, said when built",
          "guess" in (r.get("stdout") or ""), r.get("stdout"))
    got, _ = ask("statics", payload=PAYLOAD)
    motor, out = joint(got, "Motor"), joint(got, "Out")
    check("it is used", near(motor["load"], -OUT / 3 / 0.7))
    check("and the motor's answer names the guess",
          motor["guessed"] == ["the efficiency of link pair"], motor["guessed"])
    check("the output's does not depend on it", out["guessed"] == [])
    r = train('link("pair", "Motor", "Out", -1 / 3, efficiency=80, '
              'efficiency_source="datasheet: x")')
    check("80 is not an efficiency: the link is made and it is said",
          r["status"] == "success" and "NOT USED" in (r.get("stdout") or ""), r.get("error"))
    got, _ = ask("statics", payload=PAYLOAD)
    check("and statics says so", "NOT USED" in joint(got, "Motor")["summary"]
          and near(joint(got, "Motor")["load"], -OUT / 3))

    section("a missing mass downstream makes the motor INCOMPLETE")
    build(TRAIN.replace('ops.set_material("steel")\n', 'ops.set_material("steel")\n'
                        'add_body("Blob", Part.makeBox(5, 5, 5, V(100, 0, 48)))\n')
          .replace('["Wheel"])', '["Wheel", "Blob"])')
          .replace("LINK", 'link("pair", "Motor", "Out", -1 / 3)'))
    got, _ = ask("statics", payload=PAYLOAD,
                 ratings={"Motor": {"value": 1, "source": "datasheet: x"}})
    motor = joint(got, "Motor")
    check("incomplete, naming it, and not compared",
          motor["complete"] is False and motor["missing"] == ["Blob"]
          and motor["within_rating"] is None, motor)

    section("a leadscrew")
    r = build(SCREW)
    check("it builds", r["status"] == "success", (r.get("error") or "")[-300:])
    moved, why = ask("mass", pose={"Screw": 360})
    nut = next((b for b in moved["bodies"] if b["name"] == "Nut"), None) if moved else None
    check("one turn moves the nut one lead", nut and near(nut["com_mm"][2], 33.0, 1e-4),
          nut or why)
    got, why = ask("statics", extra=[{"name": "load", "mass_g": 100, "source": "brief",
                                      "body": "Nut"}])
    screw, slide = joint(got, "Screw"), joint(got, "Nut")
    check("the guide holds the weight", slide and near(slide["load"], -FORCE), slide or why)
    want = -FORCE * 0.008 / (2 * math.pi) / 0.4
    check("the screw holds F lead / 2 pi / efficiency", screw and near(screw["load"], want),
          screw and (screw["load"], want))
    r = build(SCREW.replace('"Screw", "Nut", lead_mm=8', '"Nut", "Screw", lead_mm=8'))
    check("lead_mm the wrong way round says what it ties",
          r["status"] != "success" and "revolute driver" in (r.get("error") or ""), r.get("error"))
finally:
    for took, script in SLOW:
        print(f"   slow: {took}s {script}")
    K.close() if hasattr(K, "close") else K.stop()

raise SystemExit(report(min_checks=22))
