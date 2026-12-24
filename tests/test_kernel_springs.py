"""Springs on the real kernel: `simulate("motion")`, `statics`' `settles` and `coupled`, against
closed forms (docs/sim/dynamics.md, "Springs"). The engine's own closed forms are `test_dyn_springs`.

    two blocks of stated mass m on vertical sliders in series: q_A = -2 m g / k, q_B = -m g / k
    an arm on a hinge with a torsion spring: k (th - free) = m g L cos th
    a spring on a joint geared r to the arm's: k_B r (r th) joins the arm's balance
    a sprung slider under a formula load in `coupled`: the undamped forced oscillator

SKIPS without a kernel; the engine's half also without mujoco."""
import json
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

G, SRC = 9.80665, "brief: test input"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(label, got, want, tol):
    off = abs((got if got is not None else math.nan) / want - 1)
    print(f"   {label}: {got}, closed form {want:.9g}, off {off:.2e}")
    check(label, off < tol, (got, want))


def rest(answer, joint):
    return ((answer.get("settles") or {}).get("pose") or {}).get(joint)


def solve(f, a, b):
    for _ in range(100):
        c = (a + b) / 2
        a, b = (c, b) if f(a) * f(c) > 0 else (a, c)
    return a


section("two sprung sliders in series: where they settle")
fresh()
ok("""
add_body('Frame', Part.makeBox(40, 40, 10, V(-20, -20, 0)))
add_body('A', Part.makeBox(20, 20, 10, V(-10, -10, 40)))
add_body('B', Part.makeBox(20, 20, 10, V(-10, -10, 80)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='APart', body_names='A')
ops.make_component(component_name='BPart', body_names='B')
ops.joint(joint_name='SA', component_one='APart', component_two='FramePart', motion='slider',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=40, axis='z')
ops.joint(joint_name='SB', component_one='BPart', component_two='APart', motion='slider',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=80, axis='z')
""")
MASS = {"A": {"mass_g": 100, "source": SRC}, "B": {"mass_g": 100, "source": SRC}}
SPRINGS = {"SA": {"stiffness": 0.1, "source": SRC}, "SB": {"stiffness": 0.1, "source": SRC}}
sag = 0.1 * G / 0.1                                             # mm for one block on one spring
plain = ask("statics", masses=MASS)
m = ask("statics", masses=MASS, springs=SPRINGS)
near("the lower joint carries both", rest(m, "SA"), -2 * sag, 1e-6)
near("the upper one, its own", rest(m, "SB"), -sag, 1e-6)
check("...and it is stable", m.get("settles", {}).get("stable") is True, m.get("settles"))
check("without springs `statics` answers as before, with them the loads are unchanged", "settles" not in plain
      and [r["load"] for r in plain["joints"]] == [r["load"] for r in m["joints"]], (plain, m))
row = next(r for r in m["joints"] if r["joint"] == "SA")
check("each row says what its spring pushes at the pose and what is left", row["spring"]["force"] == 0
      and row["spring"]["load_left"] == row["load"], row.get("spring"))
m = ask("statics", masses=MASS, springs={"SA": SPRINGS["SA"], "SB": {"stiffness": 0.1, "stop_low": -4,
                                                                    "stop_stiffness": 0.4}})
near("an elastic stop takes its share: (mg - 0.1 x 4) / 0.5 past... ", rest(m, "SB"),
     -(0.1 * G + 0.4 * 4) / 0.5, 1e-6)
check("...it is said to be on it, and the stiffness with no source is the caller's estimate",
      next(r for r in m["settles"]["joints"] if r["joint"] == "SB")["stop"] == "low"
      and any("spring on SB" in g for g in m["guessed"]) and not any("on SA" in g for g in m["guessed"]), m)
m = ask("statics", masses=MASS, springs={"SA": SPRINGS["SA"], "SB": {"stiffness": 0.1, "stop_low": -4}})
near("a rigid stop holds it", rest(m, "SB"), -4, 1e-9)
m = ask("statics", masses=MASS, springs={"SA": {"preload": 0.5}, "SB": SPRINGS["SB"]})
check("a preload too weak with no stiffness: it does not settle, and says so",
      m["settles"]["found"] is False and m["settles"]["pose"] is None and "DOES NOT SETTLE" in m["summary"],
      m.get("settles"))

ARM = """
add_body('Frame', Part.makeBox(20, 20, 20, V(-30, -10, -10)))
add_body('Arm', Part.makeBox(100, 10, 10, V(0, -5, -5)))
add_body('Wheel', Part.makeCylinder(8, 5, V(-20, 30, 0), V(0, 1, 0)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='ArmPart', body_names='Arm')
ops.make_component(component_name='WheelPart', body_names='Wheel')
ops.joint(joint_name='Hinge', component_one='ArmPart', component_two='FramePart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='y')
ops.joint(joint_name='Geared', component_one='WheelPart', component_two='FramePart', motion='revolute',
          origin_x_mm=-20, origin_y_mm=0, origin_z_mm=0, axis='y')
"""
weight = 100 * 10 * 10 * 7.85e-3 * 1e-3 * G                     # N
tau, KT = weight * 0.05, 0.004                                  # N*m, N*m/deg

section("a torsion spring holding an arm up")
fresh()
ok(ARM)
want = solve(lambda th: KT * (th + 10) - tau * math.cos(math.radians(th)), -20, 80)
m = ask("statics", springs={"Hinge": {"stiffness": KT, "free_at": -10, "source": SRC}})
near("where k (th - free) = m g L cos th", rest(m, "Hinge"), want, 5e-5)
check("...the gear-free wheel is not moved", set(m["settles"]["pose"]) == {"Hinge"}, m["settles"])
m = ask("motion", duration_s=1.5, base="fixed", collisions=False,
        springs={"Hinge": {"stiffness": KT, "free_at": -10, "damping": 0.0001, "source": SRC}})
r = (m.get("springs") or [{}])[0]
near("`motion` comes to rest where `statics` says", next(
    (j["end"] for j in m.get("joints", []) if j["joint"] == "Hinge"), None), want, 1e-3)
check("measured, with the spring's peak, travel and units, and words for it", m.get("status") == "measured"
      and r.get("units", {}).get("stiffness") == "N*m/deg" and r.get("travel_used", 0) > want
      and r.get("reached_stop") == {"low": None, "high": None} and "spring Hinge:" in m["summary"]
      and any("push toward +axis" in a for a in m["assumptions"]), (m.get("status"), r, m.get("summary")))
check("the full series holds it", len(json.load(open(m["series_path"]))["springs"]["Hinge"]["force"]) > 100)
m = ask("motion", duration_s=0.3, base="fixed", collisions=False,
        springs={"Hinge": {"stop_high": 20}})
r = (m.get("springs") or [{}])[0]
check("a stop alone: the arm falls onto it, and the answer says when", r.get("reached_stop", {}).get("high")
      and "REACHED its high stop" in m["summary"] and abs(m["joints"][0]["end"] - 20) < 0.1, (r, m.get("summary")))
check("...its own estimate is named", any("spring on Hinge" in g for g in m["guessed"]), m["guessed"])

section("a spring on a joint geared to the arm")
ok("ops.motion_link(link_name='pair', joint_one='Hinge', joint_two='Geared', value_one=1, value_two=2)")
kg = 0.001
want = solve(lambda th: kg * 2 * (2 * th) - tau * math.cos(math.radians(th)), 0, 89)
m = ask("statics", springs={"Geared": {"stiffness": kg, "source": SRC}})
near("the arm settles where the geared spring's k r (r th) balances it", rest(m, "Hinge"), want, 1e-4)
near("...and the geared joint at twice that", rest(m, "Geared"), 2 * want, 1e-4)

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed: the coupled half")
    raise SystemExit(report())

section("a sprung slider under a formula load in `coupled`, against the forced oscillator")
fresh()
ok("""
add_body('Frame', Part.makeBox(40, 40, 10, V(-20, -20, 0)))
add_body('A', Part.makeBox(20, 20, 10, V(-10, -10, 40)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='APart', body_names='A')
ops.joint(joint_name='S', component_one='APart', component_two='FramePart', motion='slider',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=40, axis='x')
""")
mass, k, F0, W = 0.1, 100.0, 0.5, 2 * math.pi * 3            # kg, N/m, N, rad/s (3 Hz)
w = math.sqrt(k / mass)
exact = lambda t: F0 / (mass * (w * w - W * W)) * (math.sin(W * t) - W / w * math.sin(w * t)) * 1000  # noqa: E731
FINE = {}
for step in (0.002, 0.001):
    m = ask("coupled", duration_s=0.5, step_s=step, check=False, watch=["motion.S.spring", "motion.S.spring_travel"],
        limits=[{"of": "motion.S.spring", "max": 100}],
            motion={"base": "fixed", "masses": {"A": MASS["A"]},
                    "springs": {"S": {"stiffness": k / 1000, "source": SRC}},
                    "loads": {"S": f"={F0}*sin({360 * 3}*t)"}})
    hist = ((m.get("signals") or {}).get("joint.S") or {}).get("history") or [[0, math.nan]]
    top = max(abs(exact(t / 1000)) for t in range(501))
    FINE[step] = max(abs(v - exact(t)) for t, v in hist) / top
    print(f"   forced oscillator, {1000 * step:g} ms exchange: worst error {FINE[step]:.2e} of the largest travel")
check("the forced sprung mass follows its exact solution", FINE[0.002] < 0.03, FINE)
check("...first order in the step: half the step, half the error", 0.35 < FINE[0.001] / FINE[0.002] < 0.65, FINE)
m = ask("coupled", duration_s=0.5, step_s=0.002, watch=["motion.S.spring", "motion.S.spring_travel"],
        limits=[{"of": "motion.S.spring", "max": 100}],
        motion={"base": "fixed", "masses": {"A": MASS["A"]}, "springs": {"S": {"stiffness": k / 1000, "source": SRC}},
                "loads": {"S": f"={F0}*sin({360 * 3}*t)"}})
x = (m.get("signals") or {}).get("joint.S") or {}
travel = (m.get("signals") or {}).get("motion.S.spring_travel") or {}
force = (m.get("signals") or {}).get("motion.S.spring") or {}
check("`motion.S.spring_travel` is the travel and `.spring` is -k x it", abs(travel.get("end", 9) - x.get("end", 0)) < 1e-9
      and abs(force.get("end", 9) + k / 1000 * x.get("end", 0)) < 1e-6, (x.get("end"), travel.get("end"), force.get("end")))
check("the run at half the step agrees, and the answer keeps the spring's own row",
      m.get("step_check", {}).get("close") is True and m["motion"]["springs"][0]["joint"] == "S",
      (m.get("step_check"), list(m.get("motion", {}))))

section("a spring between a point on a swinging arm and one on the ground")
# the arm's far end (R = 100 along x) to a point h = 80 above it: at angle th about +y
# L^2 = 2 R^2 (1 - cos th) + h^2 + 2 R h sin th
fresh()
ok(ARM)
R, H, KS, FREE = 100.0, 80.0, 0.02, 80.0
MG = weight                                                     # N, at 50 mm along the arm
long = lambda th: math.sqrt(2 * R * R * (1 - math.cos(th)) + H * H + 2 * R * H * math.sin(th))  # noqa: E731
slope = lambda th: (R * R * math.sin(th) + R * H * math.cos(th)) / long(th)   # mm per rad  # noqa: E731
turn = lambda th: KS * (long(th) - FREE) * slope(th) * 1e-3 - MG * 0.05 * math.cos(th)      # N*m  # noqa: E731
th0 = solve(turn, -0.3, 1.2)
curve = (turn(th0 + 1e-5) - turn(th0 - 1e-5)) / 2e-5            # N*m/rad
inertia = MG / G * ((0.1 ** 2 + 0.01 ** 2) / 12 + 0.05 ** 2)   # kg m2
period = 2 * math.pi * math.sqrt(inertia / curve)
ENDS = [{"body": "Arm", "at": [R, 0, 0]}, {"at": [R, 0, H]}]
STRUT = {"Strut": {"between": ENDS, "stiffness": KS, "source": SRC}}
m = ask("statics", springs=STRUT)
near("`statics` settles at the hand's angle", rest(m, "Hinge"), math.degrees(th0), 1e-5)
at_rest = (m["settles"].get("springs_between") or [{}])[0]
near("...with the length there", at_rest.get("length_mm"), long(th0), 1e-5)
near("...and the pull, on the arm toward the ground point", abs(at_rest.get("force_n", 0)),
     KS * (long(th0) - FREE), 1e-4)
check("at the pose as built it is at its free length and pushes nothing; the wheel stays",
      m["springs_between"][0]["force_n"] == 0 and m["springs_between"][0]["length_mm"] == H
      and set(m["settles"]["pose"]) == {"Hinge"}, (m.get("springs_between"), m["settles"]))
start = math.degrees(th0) + 1.0
m = ask("motion", duration_s=8 * period, dt_s=0.0001, base="fixed", collisions=False, springs=STRUT,
        start={"Hinge": start})
series = json.load(open(m["series_path"]))
angle = [v - math.degrees(th0) for v in series["joints"]["Hinge"]["value"]]
crossings = [t0 + (t1 - t0) * a / (a - b) for t0, t1, a, b in
             zip(series["t_s"], series["t_s"][1:], angle, angle[1:]) if a > 0 >= b]
near("its small swing's period, about that angle",
     (crossings[-1] - crossings[0]) / (len(crossings) - 1) if len(crossings) > 2 else None, period, 2e-3)
check("...measured, the energy closing", m.get("status") == "measured", (m.get("status"), m.get("energy"),
                                                                        m.get("warnings")))
m = ask("motion", duration_s=2.5, base="fixed", collisions=False, start={"Hinge": math.degrees(th0)},
        springs={"Strut": {**STRUT["Strut"], "damping": 0.002}})
row = (m.get("springs") or [{}])[0]
end = (row.get("at_end") or {}).get("ends") or [{}, {}]
pull = KS * (long(th0) - FREE)
toward = [(R - R * math.cos(th0)) / long(th0), 0.0, (H + R * math.sin(th0)) / long(th0)]
check("the answer gives the force on each end and where, equal and opposite, along the line",
      abs(end[0].get("force_n", [0, 0, 0])[0] - pull * toward[0]) < 1e-3
      and abs(end[0]["force_n"][2] - pull * toward[2]) < 1e-3
      and abs(end[1]["force_n"][2] + end[0]["force_n"][2]) < 1e-9
      and abs(end[0]["point_mm"][2] + R * math.sin(th0)) < 1e-2 and end[0]["body"] == "Arm", (end, pull, toward))
own = end[0].get("force_body_n") or [0, 0, 0]
near("...and in the arm's own as-built axes, for `stress`", own[2],
     pull * (toward[0] * math.sin(th0) + toward[2] * math.cos(th0)), 1e-3)
hinge = next(j for j in m["joints"] if j["joint"] == "Hinge")
check("the hinge holds no torque there, and carries the weight less the spring's pull",
      abs(hinge["load_end"]) < 1e-4 and abs(math.hypot(hinge["carried_end"]["force_across_n"],
                                                       hinge["carried_end"]["force_along_n"])
      - math.hypot(pull * toward[0], pull * toward[2] - MG)) < 2e-3,
      (hinge["load_end"], hinge["carried_end"], math.hypot(pull * toward[0], pull * toward[2] - MG)))
check("said in words", "spring Strut:" in m["summary"] and any("between" in a for a in m["assumptions"])
      and row["units"]["force"] == "N", m["summary"])

stop = solve(lambda th: long(th) - 90.0, 0, 1.2)
m = ask("motion", duration_s=1.0, base="fixed", collisions=False,
        springs={"Strap": {"between": ENDS, "stop_high": 90, "source": SRC}})
row = (m.get("springs") or [{}])[0]
near("a strap alone, a rigid stop at 90 mm long: the arm hangs where it is 90", next(
    j["end"] for j in m["joints"] if j["joint"] == "Hinge"), math.degrees(stop), 3e-3)
near("...pulling what holds the weight there", -((row.get("at_end") or {}).get("total_n") or 0),
     MG * 0.05 * math.cos(stop) / (slope(stop) * 1e-3), 3e-3)
hinge = next(j for j in m["joints"] if j["joint"] == "Hinge")
check("...and the hinge's own torque is none: the strap's force is on the arm", abs(hinge["load_end"]) < 1e-3
      and row.get("reached_stop", {}).get("high"), (hinge["load_end"], row.get("reached_stop")))

m = ask("motion", duration_s=2.0, base="fixed", collisions=False, springs={
    "Strut": {"between": ENDS, "force": f"=-{KS}*travel - 0.002*speed", "source": SRC}})
near("the same spring written as a law settles at the same angle", next(
    j["end"] for j in m["joints"] if j["joint"] == "Hinge"), math.degrees(th0), 1e-3)
check("...measured, its work in the energy balance", m.get("status") == "measured", m.get("energy"))
m = ask("statics", springs={"Strut": {"between": ENDS, "force": f"=-{KS}*travel", "source": SRC}})
near("...and `statics` settles it there too", rest(m, "Hinge"), math.degrees(th0), 1e-5)
m = ask("coupled", duration_s=2.0, step_s=0.01, signals={"gain": f"={KS}"}, watch=["motion.Strut.spring_length"],
        limits=[{"of": "motion.Strut.spring_length", "max": 200}],
        motion={"base": "fixed", "springs": {"Strut": {"between": ENDS, "force": "=-u*travel - 0.002*speed",
                                                       "u": "=gain", "source": SRC}}})
x = (m.get("signals") or {}).get("motion.Strut.spring_length") or {}
near("in `coupled`, its gain a signal held step by step as `u`", x.get("end"), long(th0), 1e-3)
m = ask("motion", duration_s=0.1, springs={"Strut": {"between": ENDS, "force": "=-heat"}})
check("a law that reads a name it has not is refused with the names it has",
      m.get("measured") is False and "travel, speed, t, u, length" in m.get("summary", ""), m.get("summary"))

section("lag of a signal, the whole run repeated at half the step")
for step in (0.5, 0.05):
    m = ask("coupled", duration_s=5, step_s=step, states={"clock": {"start": 0, "rate": 1}},
            signals={"input": "=1 if t > 0.999 else 0", "late": "=lag(input, 0.8)"},
            limits=[{"of": "lag(input, 0.8)", "max": 0.5}])
    near(f"1 - exp(-t/T) at step {step}", m["signals"]["late"]["end"], 1 - math.exp(-4 / 0.8), 1e-5)
    near("...a lag written only in a limit is the same", m["limits"][0]["worst"], 1 - math.exp(-4 / 0.8), 1e-5)

raise SystemExit(report(min_checks=26))
