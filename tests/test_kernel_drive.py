"""`simulate("drive", ...)` on the real kernel (SIMULATION_DYNAMICS.md 4.1, 4.3).

Motors compared with what `statics` says each joint must hold, and the force a
tip can push with. Every motor figure is a TEST INPUT; every expectation is
worked out here by hand, with g = 9.80665.

The two-link steel arm of `_arm_fixture.py`, straight out:

    shoulder gravity load  g (0.0785 x 0.050 + 0.0628 x 0.140)  = 0.124711 N*m
    elbow gravity load     g  0.0628 x 0.040                    = 0.024634 N*m

    motors: shoulder 0.5 N*m stall, elbow 0.2 N*m. Tip at (180, 0, 25), 180 mm
    from the shoulder and 80 mm from the elbow:
        pushing DOWN: each may carry |g_load - F r| <= stall, so
            shoulder (g + 0.5) / 0.18 = 3.471 N, elbow (g + 0.2) / 0.08 = 2.808 N
        pushing UP:   (stall - g) / r: shoulder 2.085 N, elbow 2.192 N
    elbow at 90 (the forearm hanging, tip at (100, 0, -55)), pushing along +x:
        levers 80 mm both; the elbow holds nothing: elbow 0.2 / 0.08 = 2.5 N,
        shoulder (0.5 - g 0.010205) / 0.08 = 4.999 N

and the robot arm of `_robot_arm_fixture.py` with its 75 g at the tip, whose
shoulder holds 0.1212 N*m in the scorer (g = 9.81), so 0.12118 here.

What the tests exist to keep true: demand IS `statics`' load; holding does not
depend on gains; a stated figure gives a verdict whatever its source, and a guess
or an efficiency taken as 1 is NAMED (SOURCES_INFORM.md); a missing mass never
reads as holding; a bound may say it cannot; it reads and never writes.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import ROOT, check, report, section

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

G = 9.80665
SH = G * (0.0785 * 0.050 + 0.0628 * 0.140)
EL = G * 0.0628 * 0.040


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-4):
    return a is not None and abs(a - b) <= tol


def row(answer, joint):
    return next((m for m in answer["motors"] if m["joint"] == joint), None) if answer else None


def fingerprint():
    reply = run("import json\nprint(json.dumps({k: str(v) for k, v in "
                "model.fingerprint().items()}, sort_keys=True))")
    return reply["stdout"]


def motor(stall, source="brief: test input", **more):
    return dict({"type": "servo", "stall_torque_nm": stall, "sec_per_60deg": 0.1,
                 "stall_current_a": 2.0, "no_load_current_a": 0.1, "source": source}, **more)


BOTH = {"Shoulder": motor(0.5), "Elbow": motor(0.2)}

# ═════════════════════════════════════════════════════════════════════════════
section("The two-link arm: demand, margin and current")

fresh()
ok(ARM)
before = fingerprint()
got, err = ask("drive", motors=BOTH)
sh, el = row(got, "Shoulder"), row(got, "Elbow")
statics, _ = ask("statics")
check("the shoulder's demand is g (m1 r1 + m2 r2) = 0.12471 N.m",
      sh and near(sh["demand_joint"], SH, 2e-6), got or err)
check("and it is statics' own load, to the digit",
      sh["demand_joint"] == next(j for j in statics["joints"] if j["joint"] == "Shoulder")["load_abs"])
check("the elbow holds only what is outboard of it", near(el["demand_joint"], EL, 2e-6), el)
check("the motor must supply the opposite of the load",
      sh["motor_supplies_at_joint"] < 0 and near(-sh["motor_supplies_at_joint"], SH, 2e-6), sh)
check("direct drive: the share of stall and the margin",
      near(sh["of_stall"], SH / 0.5) and near(sh["margin_motor_nm"], 0.5 - SH) , sh)
check("both hold, and the answer says so",
      got["holds"] is True and sh["verdict"] == el["verdict"] == "holds" and not got["unpowered"],
      got["summary"])
amps = SH / (0.5 / (2.0 - 0.1)) + 0.1
check("holding current = torque / Kt + the running current",
      near(sh["current_a"], amps) and sh["current_status"] == "measured", (sh, amps))
track = sh["tracking"]
check("the sag rests on guessed gains (the code's own estimate) and names them: 5 degrees x the share of stall",
      near(track["holding_error"], 5 * SH / 0.5, 1e-3) and "GUESSED GAINS" in track["says"]
      and "kp_nm_per_rad" in track["says"]
      and track["guessed"] == ["kp_nm_per_rad", "kd_nm_s_per_rad"], track)
check("reading changed nothing", fingerprint() == before)

stiff, _ = ask("drive", motors={"Shoulder": motor(0.5, kp_nm_per_rad=10, kd_nm_s_per_rad=0),
                                "Elbow": motor(0.2)})
s2 = row(stiff, "Shoulder")
check("stated gains move the sag and not the verdict",
      s2["verdict"] == "holds" and s2["of_stall"] == sh["of_stall"]
      and near(s2["tracking"]["holding_error"], math.degrees(SH / 10), 1e-3)
      and s2["tracking"]["guessed"] == [], s2["tracking"])

weak, _ = ask("drive", motors={"Shoulder": motor(0.1), "Elbow": motor(0.2)})
w = row(weak, "Shoulder")
check("a motor under its load cannot hold it",
      weak["holds"] is False and w["verdict"] == "cannot_hold" and near(w["of_stall"], SH / 0.1)
      and w["margin_motor_nm"] < 0, w)
check("it draws no more than its stall current, and says it is over",
      near(w["current_a"], 2.0) and "stall current" in w["current_why"]
      and w["tracking"]["holding_error"] is None, w)
guess, _ = ask("drive", motors={"Shoulder": motor(0.5, "guess"), "Elbow": motor(0.2)})
g = row(guess, "Shoulder")
check("a guessed stall torque gives the verdict on its number (HOLDS), and is named as the caller's estimate",
      guess["holds"] is True and g["verdict"] == "holds" and g["would"] is None
      and "own estimate: Shoulder motor stall_torque_nm" in g["says"], g)
guess, _ = ask("drive", motors={"Shoulder": {"type": "servo", "stall_torque_nm": 0.1},
                                "Elbow": motor(0.2)})
g = row(guess, "Shoulder")
check("a number with no source is a guess: it fails firmly on its number, and is named",
      g["verdict"] == "cannot_hold" and g["would"] is None and guess["holds"] is False
      and "own estimate" in g["says"], g)
check("with no stall current the current is NOT MEASURED and says what to state",
      g["current_a"] is None and g["current_status"] == "not_measured"
      and "stall_current_a" in g["current_why"], g)
none, _ = ask("drive", motors={"Shoulder": {"type": "servo", "source": "brief"},
                               "Elbow": motor(0.2)})
check("no stall torque is NOT MEASURED",
      row(none, "Shoulder")["verdict"] == "not_measured" and none["holds"] is None
      and "stall_torque_nm" in row(none, "Shoulder")["says"], none["summary"])
alone, _ = ask("drive", motors={"Shoulder": motor(0.5)})
check("a loaded joint with no motor stops the whole answer reading as holding",
      alone["holds"] is None and [u["joint"] for u in alone["unpowered"]] == ["Elbow"]
      and near(alone["unpowered"][0]["load"], EL, 2e-6), alone)
comp, _ = ask("drive", motors={"Shoulder": "some_servo", "Elbow": motor(0.2)})
check("a component the kernel was handed unresolved is NOT MEASURED in words",
      "electrical.json" in row(comp, "Shoulder")["says"], comp["summary"])
loaded, _ = ask("drive", motors=BOTH, payload={"mass_g": 100, "source": "brief", "body": "Link2",
                                               "at": [180, 0, 25]})
check("a payload is carried: 0.30123 N.m at the shoulder",
      near(row(loaded, "Shoulder")["demand_joint"], SH + G * 0.1 * 0.18, 2e-6)
      and near(row(loaded, "Elbow")["demand_joint"], EL + G * 0.1 * 0.08, 2e-6)
      and loaded["holds"] is True, loaded["summary"])
two, _ = ask("drive", motors={"Shoulder": motor(0.07, count=2), "Elbow": motor(0.2)})
t = row(two, "Shoulder")
check("two motors on one joint share it",
      t["verdict"] == "holds" and near(t["demand_motor_nm"], SH / 2, 2e-6)
      and near(t["available_joint"], 0.14) and near(t["current_total_a"], 2 * t["current_a"]), t)

# ═════════════════════════════════════════════════════════════════════════════
section("A transmission stated beside the motor")

geared, _ = ask("drive", motors={"Shoulder": motor(0.1, transmission={
    "reduction": 3, "efficiency": 0.5, "source": "datasheet"}), "Elbow": motor(0.2)})
r = row(geared, "Shoulder")
check("3:1 at 0.5: the motor needs load / 1.5",
      near(r["demand_motor_nm"], SH / 1.5, 2e-6) and near(r["available_joint"], 0.15)
      and r["verdict"] == "holds", r)
check("the sag at the joint is the motor's over the reduction",
      near(r["tracking"]["holding_error"], 5 * (SH / 1.5) / 0.1 / 3, 1e-3), r["tracking"])
bare, _ = ask("drive", motors={"Shoulder": motor(0.1, transmission={"reduction": 3, "source": "brief"}),
                               "Elbow": motor(0.2)})
r = row(bare, "Shoulder")
check("with no efficiency it is taken as 1, said, and judged on that number (HOLDS)",
      r["verdict"] == "holds" and r["would"] is None and near(r["demand_motor_nm"], SH / 3, 2e-6)
      and "taken as 1" in r["says"] and f"at least {SH / 0.3:.2f}" in r["says"], r["says"])
short, _ = ask("drive", motors={"Shoulder": motor(0.03, transmission={"reduction": 3, "source": "brief"}),
                                "Elbow": motor(0.2)})
check("over stall even at efficiency 1: a bound that can fail",
      row(short, "Shoulder")["verdict"] == "cannot_hold", short["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("A sweep finds the worst pose")

part, _ = ask("drive", motors=BOTH, sweep=[{"joint": "Shoulder", "from": 30, "to": 90}], steps=6)
r = row(part, "Shoulder")
check("a sweep tests its own samples only: 30 to 90 in six steps, the worst at 30",
      part["poses_tested"] == 7 and row(part, "Shoulder")["worst_pose"] == {"Shoulder": 30.0},
      part["summary"])
part, _ = ask("drive", motors=BOTH, pose={"Shoulder": 60},
              sweep=[{"joint": "Shoulder", "from": 30, "to": 90}], steps=6)
r = row(part, "Shoulder")
check("its pose and margin",
      near(r["demand_joint"], SH * math.cos(math.radians(30)), 2e-5)
      and r["worst_pose"] == {"Shoulder": 30.0}
      and near(r["margin_joint"], 0.5 - r["demand_joint"]), r)
grid, _ = ask("drive", motors=BOTH, mode="grid", steps=4,
              sweep=[{"joint": "Shoulder", "from": -90, "to": 90},
                     {"joint": "Elbow", "from": 0, "to": 180}])
check("a grid tests every combination, and the shoulder's worst is the arm straight out",
      grid["poses_tested"] == 25 and near(row(grid, "Shoulder")["demand_joint"], SH, 2e-6)
      and grid["holds"] is True, grid["summary"])
cut, _ = ask("drive", motors=BOTH, sweep=[{"joint": "Shoulder", "from": -90, "to": 90}],
             time_limit_s=1e-6)
# (the kernel's Python counts in 15 ms steps on Windows: a limit this short never passes)
check("a sweep cut short proves nothing holds",
      os.name == "nt" or cut["cut_short"] and cut["holds"] is None and cut["poses_tested"] == 1
      and row(cut, "Shoulder")["verdict"] == "incomplete", cut["summary"])
_, err = ask("drive", motors=BOTH, sweep=True)
check("a sweep of joints with no limits says what to give", "from" in err and "to" in err, err)
_, err = ask("drive", motors={"Wrist": motor(1)})
check("an unknown joint is named with the ones there are", "Shoulder" in err and "Wrist" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("The force the tip can push with")

TIP = {"body": "Link2", "at": [180, 0, 25]}


def push(answer, d):
    return next(p for p in answer["tip"]["pushes"] if p["direction"] == [float(c) for c in d])


out, err = ask("drive", motors=BOTH, tip=TIP)
down, up, along = push(out, (0, 0, -1)), push(out, (0, 0, 1)), push(out, (1, 0, 0))
check("down: (g + stall) / r, the elbow limits at 2.808 N",
      near(down["force_n"], (EL + 0.2) / 0.08) and down["limited_by"] == "Elbow"
      and down["status"] == "measured", down)
check("up: (stall - g) / r, the shoulder limits at 2.085 N",
      near(up["force_n"], (0.5 - SH) / 0.18) and up["limited_by"] == "Shoulder", up)
check("along the outstretched arm no motor limits it",
      along["force_n"] is None and along["limited_by"] is None and "structure" in along["says"], along)
check("all six axis directions when none is given, and the chain named",
      len(out["tip"]["pushes"]) == 6 and out["tip"]["chain"] == ["Elbow", "Shoulder"], out["tip"])
bent, _ = ask("drive", motors=BOTH, pose={"Elbow": 90}, tip=dict(TIP, direction=[2, 0, 0]))
p = bent["tip"]["pushes"][0]
check("elbow at 90 the tip has moved to (100, 0, -55)",
      all(near(a, b, 1e-3) for a, b in zip(bent["tip"]["at_mm"], (100, 0, -55))), bent["tip"])
check("and pushing +x the elbow limits at 0.2 / 0.08 = 2.5 N",
      near(p["force_n"], 2.5) and p["limited_by"] == "Elbow", p)
unp, _ = ask("drive", motors={"Shoulder": motor(0.5)}, tip=dict(TIP, direction=[0, 0, -1]))
check("a joint on the way with no motor makes the force NOT MEASURED",
      unp["tip"]["pushes"][0]["status"] == "not_measured"
      and "Elbow" in unp["tip"]["pushes"][0]["says"], unp["tip"])
frail, _ = ask("drive", motors={"Shoulder": motor(0.1), "Elbow": motor(0.2)},
               tip=dict(TIP, direction=[0, 0, -1]))
p = frail["tip"]["pushes"][0]
check("too weak to hold itself up: it can only push down hard enough to rest on",
      p["least_n"] > 0 and near(p["least_n"], (SH - 0.1) / 0.18) and "against a surface" in p["says"], p)
p = ask("drive", motors={"Shoulder": motor(0.1), "Elbow": motor(0.2)},
        tip=dict(TIP, direction=[0, 0, 1]))[0]["tip"]["pushes"][0]
check("and cannot push up at all", p["force_n"] == 0.0 and "Shoulder" in p["limited_by"], p)
p = ask("drive", motors={"Shoulder": motor(0.5, "guess"), "Elbow": motor(0.2)},
        tip=dict(TIP, direction=[0, 0, 1]))[0]["tip"]["pushes"][0]
check("a force resting on a guess is measured and names the estimate",
      p["status"] == "measured" and p["force_n"] is not None and "own estimate" in p["says"], p)
_, err = ask("drive", motors=BOTH, tip={"body": "Base", "at": [0, 0, 0]})
check("a tip no motor moves is said", "no joint lies between" in err, err)

# ═════════════════════════════════════════════════════════════════════════════
section("A missing mass proves neither verdict")

ok("add_body('Lamp', Part.makeBox(10, 10, 10, V(150, 20, 20)))\n"
   "ops.make_component(component_name='LampPart', body_names='Lamp')\n"
   "ops.joint(joint_name='LampFix', component_one='LampPart', component_two='Link2Part', "
   "motion='rigid', origin_x_mm=150, origin_y_mm=20, origin_z_mm=25)")
lamp, err = ask("drive", motors={"Shoulder": motor(0.01), "Elbow": motor(0.2)}, tip=TIP)
r = row(lamp, "Shoulder")
check("an unweighed body outboard: INCOMPLETE, not cannot_hold",
      r and r["verdict"] == "incomplete" and r["would"] is None and "Lamp" in r["says"]
      and lamp["holds"] is None, r or err)
check("and the tip's force is INCOMPLETE",
      push(lamp, (0, 0, -1))["status"] == "incomplete", lamp["tip"])

# ═════════════════════════════════════════════════════════════════════════════
section("Through a gear link")

fresh()
ok("""
add_body('Base', Part.makeBox(40, 40, 10, V(-20, -20, -40)))
add_body('Pinion', Part.makeCylinder(4, 5, V(-30, 8, 25), V(0, 1, 0)))
add_body('Bar', Part.makeBox(100, 10, 10, V(0, -5, 20)))
ops.set_material('steel')
ops.make_component(component_name='BasePart', body_names='Base', grounded='yes')
ops.make_component(component_name='PinionPart', body_names='Pinion')
ops.make_component(component_name='BarPart', body_names='Bar')
ops.joint(joint_name='Input', component_one='PinionPart', component_two='BasePart',
          motion='revolute', origin_x_mm=-30, origin_y_mm=0, origin_z_mm=25, axis='y')
ops.joint(joint_name='Out', component_one='BarPart', component_two='BasePart',
          motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=25, axis='y')
ops.motion_link(link_name='mesh', joint_one='Input', joint_two='Out', value_one=3,
                value_two=1, reversed='yes')
""")
BAR = G * 0.0785 * 0.050
geo, err = ask("drive", motors={"Input": motor(0.02)})
r = row(geo, "Input")
check("a motor on the pinion holds a third of the bar's torque",
      r and near(r["demand_joint"], BAR / 3, 2e-6) and [u for u in geo["unpowered"]] == [], r or err)
check("the link with no efficiency is taken as 1, said, and judged on that number",
      r["verdict"] == "holds" and r["would"] is None and "link mesh" in r["says"]
      and "taken as 1" in r["says"] and r["train"]["Out"]["links"] == ["mesh"], r["says"])
check("a demand over stall at efficiency 1 cannot hold",
      row(ask("drive", motors={"Input": motor(0.012)})[0], "Input")["verdict"] == "cannot_hold")
direct = row(ask("drive", motors={"Out": motor(0.05)})[0], "Out")
check("a motor on the output holds the whole of it, and the pinion is covered",
      near(direct["demand_joint"], BAR, 2e-6), direct)
ok("m = model.meta()\nm['links'][0]['efficiency'] = 0.8\n"
   "m['links'][0]['efficiency_source'] = 'datasheet: test'\nmodel.set_meta(m)")
geo, _ = ask("drive", motors={"Input": motor(0.02)}, tip={"body": "Bar", "at": [100, 0, 25],
                                                          "direction": [0, 0, 1]})
r = row(geo, "Input")
check("with the link's efficiency the pinion needs load / 3 / 0.8, and it holds",
      near(r["demand_joint"], BAR / 3 / 0.8, 2e-6) and r["verdict"] == "holds" and geo["holds"] is True, r)
p = geo["tip"]["pushes"][0]
# at the pinion: stall 0.02, held -BAR/2.4 ... pushing up adds to nothing the bar's weight takes
want = (0.02 * 3 * 0.8 - BAR) / 0.1
check("pushing up at the end of the bar: (stall x 3 x 0.8 - bar's torque) / 0.1 m",
      near(p["force_n"], want, 1e-4) and p["limited_by"] == "Input" and p["status"] == "measured",
      (p, want))
# The link record's shape is `transmission.py`'s: a number and its own source.
ok("m = model.meta()\nm['links'][0]['efficiency'] = 0.8\n"
   "m['links'][0]['efficiency_source'] = 'guess: test'\nmodel.set_meta(m)")
r = row(ask("drive", motors={"Input": motor(0.02)})[0], "Input")
check("a guessed link efficiency is named and judged on its number",
      r["verdict"] == "holds" and "own estimate: link mesh efficiency" in r["says"], r["says"])

# ═════════════════════════════════════════════════════════════════════════════
section("A slider")

fresh()
ok("""
add_body('Base', Part.makeBox(60, 60, 10, V(-30, -30, -10)))
add_body('Carriage', Part.makeBox(20, 20, 20, V(-10, -10, 0)))
ops.set_material('steel')
ops.make_component(component_name='BasePart', body_names='Base', grounded='yes')
ops.make_component(component_name='CarriagePart', body_names='Carriage')
ops.joint(joint_name='Lift', component_one='CarriagePart', component_two='BasePart',
          motion='slider', origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='z')
""")
W = G * 0.0628
lift, err = ask("drive", motors={"Lift": motor(0.01)})
check("a rotary motor on a slider with no lead is NOT MEASURED",
      row(lift, "Lift")["verdict"] == "not_measured" and "travel_mm_per_rev" in lift["summary"], err or lift)
screw = motor(0.01, transmission={"travel_mm_per_rev": 8, "efficiency": 0.4, "source": "datasheet"})
lift, err = ask("drive", motors={"Lift": screw}, tip={"body": "Carriage", "at": [0, 0, 20],
                                                     "direction": [0, 0, 1]})
r = row(lift, "Lift")
check("through an 8 mm lead at 0.4: F x 0.008 / 2 pi / 0.4",
      r and near(r["demand_motor_nm"], W * 0.008 / (2 * math.pi) / 0.4, 2e-7) and r["unit"] == "N"
      and r["verdict"] == "holds", r or err)
want = 0.01 * 0.4 * 2 * math.pi / 0.008 - W
check("and it pushes up with the screw's thrust less the weight",
      near(lift["tip"]["pushes"][0]["force_n"], want, 1e-3), (lift["tip"], want))
check("its sag is in mm", r["tracking"]["unit"] == "mm", r["tracking"])

# ═════════════════════════════════════════════════════════════════════════════
section("The robot arm with 75 g: the shoulder demands 0.121 N*m")

source = (ROOT / "tests" / "_robot_arm_fixture.py").read_text()
geometry = source[source.index("CLEAR = 0.3"):source.index("# A variant is a name")]
fresh()
built = ok("V = App.Vector\n" + geometry + """
bodies, joints = arm()
parts = {}
for name, shape, part in bodies:
    add_body(name, shape)
    parts.setdefault(part, []).append(name)
ops.set_material('pla')
for part, members in parts.items():
    ops.make_component(component_name=part, body_names=','.join(members),
                       grounded='yes' if part == 'Base' else 'no')
for j in joints:
    ops.joint(joint_name=j['name'], component_one=j['part_one'], component_two=j['part_two'],
              motion=j['motion'], origin_x_mm=j['origin'][0], origin_y_mm=j['origin'][1],
              origin_z_mm=j['origin'][2], axis=j['axis'])
""")
SERVOS = {n: {"mass_g": 9, "source": "brief: SG90 stand-in"}
          for n in ("ServoBase", "ServoShoulder", "ServoElbow")}
arm_motor = motor(0.15, "brief: the rating", voltage_v=4.8)
arm, err = ask("drive", motors={j: arm_motor for j in ("base", "shoulder", "elbow")},
               masses=SERVOS,
               payload={"mass_g": 75, "source": "brief", "body": "Link3Body", "at": [160, 18, 60]},
               tip={"body": "Link3Body", "at": [160, 18, 60], "direction": [0, 0, -1]})
shoulder = row(arm, "shoulder")
check("the shoulder demands 0.1212 N.m (scorer 0.12122 at g = 9.81)",
      built["status"] == "success" and shoulder
      and near(shoulder["demand_joint"], 0.12122 * G / 9.81, 5e-5), shoulder or err)
check("the elbow 0.0305", near(row(arm, "elbow")["demand_joint"], 0.03049 * G / 9.81, 5e-5),
      row(arm, "elbow"))
check("the vertical base joint holds no gravity torque",
      row(arm, "base")["demand_joint"] < 1e-9 and row(arm, "base")["verdict"] == "holds",
      row(arm, "base"))
check("all three hold a 0.15 N.m stall, the shoulder at 81 %",
      arm["holds"] is True and near(shoulder["of_stall"], 0.12122 * G / 9.81 / 0.15, 1e-3),
      arm["summary"])
check("and pushing down at the tip it has force to give",
      arm["tip"]["pushes"][0]["force_n"] > 0.7, arm["tip"])

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=55))
