"""The motor and servo model (SIMULATION_DYNAMICS.md 4.1), with no kernel.

`kernel/athena_kernel/motors.py` is loaded by path. Every figure below is a
TEST INPUT (a servo of the SG90 class, a small DC motor), tagged as such, and
every expectation is worked out here by hand, not read off the answer.

    SG90-class servo at 4.8 V: stall 0.18 N*m, 0.1 s per 60 degrees,
    stall current 0.7 A, running current 0.1 A (at the output shaft):
        w0 = (pi / 3) / 0.1            = 10.471976 rad/s
        slope = Ts / w0                = 0.017189 N*m*s/rad
        Kt = 0.18 / (0.7 - 0.1)        = 0.3 N*m/A
        R  = 4.8 / 0.7                 = 6.857143 ohm
        Ke = (4.8 - R 0.1) / w0        = 0.392885 V*s/rad
        holding 0.121 N*m              : 0.121 / 0.3 + 0.1 = 0.503333 A

    DC motor at 6 V built from Kt = Ke = 0.01, R = 2 ohm, i0 = 0.15 A:
        Is = 3 A, Ts = 0.01 x 2.85 = 0.0285 N*m, w0 = (6 - 0.3) / 0.01 = 570 rad/s
        with J = 2e-6 kg*m2: tau = J R / (Kt Ke) = 0.04 s

What the tests exist to keep true: a number with no source is KEPT as a guess;
holding does not depend on the gains; an unstated gain is a named guess; a
train's load is carried back by virtual work; the push range is exact.
"""
import importlib.util
import math
import sys

from _harness import ROOT, check, report, section

_spec = importlib.util.spec_from_file_location(
    "athena_motors", ROOT / "kernel" / "athena_kernel" / "motors.py")
M = importlib.util.module_from_spec(_spec)
sys.modules["athena_motors"] = M
_spec.loader.exec_module(M)


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


SG90 = {"type": "servo", "stall_torque_nm": 0.18, "sec_per_60deg": 0.1, "voltage_v": 4.8,
        "stall_current_a": 0.7, "no_load_current_a": 0.1, "source": "brief: test input"}
W0 = (math.pi / 3) / 0.1

# ═════════════════════════════════════════════════════════════════════════════
section("A servo: a stall torque and a speed give the line")

s = M.motor(SG90)
check("the no-load speed from seconds per 60 degrees", near(s.no_load_speed, W0), s)
check("the slope of the line is Ts / w0 = 0.017189", near(s.damping, 0.0171887, 1e-6), s.damping)
check("Kt = Ts / (Is - i0) = 0.3", near(s.kt, 0.3), s.kt)
check("R = V / Is", near(s.resistance, 4.8 / 0.7))
check("Ke = (V - R i0) / w0 = 0.392885", near(s.ke, (4.8 - 4.8 / 7) / W0) and near(s.ke, 0.392885, 1e-5), s.ke)
check("Kt Ke / R is the slope, whatever the four figures", near(s.kt * s.ke / s.resistance, s.damping, 1e-12))
check("holding 0.121 N*m draws 0.50333 A", near(s.current_for_torque(0.121), 0.121 / 0.3 + 0.1))
check("at stall torque the current is the stall current", near(s.current_for_torque(0.18), 0.7))
check("torque at standstill is stall, at no-load speed zero",
      near(s.torque_at_speed(0), 0.18) and near(s.torque_at_speed(W0), 0.0))
check("half speed, half torque", near(s.torque_at_speed(W0 / 2), 0.09))
check("lifting 0.09 N*m runs at half speed", near(s.speed_at_torque(0.09), W0 / 2))
check("a load over stall drives it backwards", s.speed_at_torque(0.2) < 0)
check("the envelope at standstill is plus and minus stall",
      s.torque_envelope(0) == (-0.18, 0.18))
check("current at no-load speed is the running current", near(s.current_at_speed(W0), 0.1))
check("nothing was guessed and nothing complained", not s.notes and not s.guessed(*M.FIELDS), s.notes)

kg = M.motor({"type": "servo", "stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1,
              "source": "datasheet"})
check("1.8 kgf*cm is 0.17652 N*m", near(kg.stall_torque, 1.8 * 9.80665 * 0.01), kg.stall_torque)
check("no stall current: no Kt and no current, and the line still stands",
      kg.kt is None and kg.current_for_torque(0.1) is None and kg.damping is not None)
check("nor anything asked of a supply", kg.electrical_input(0.1, 0.0) is None)

e = s.electrical_input(0.121, 0.0)
amps = 0.121 / 0.3 + 0.1
check("holding still, the supply gives i2 R / V under PWM, less than the winding current",
      near(e["current_a"], amps) and near(e["volts"], amps * 4.8 / 0.7)
      and near(e["supply_current_a"], amps ** 2 * (4.8 / 0.7) / 4.8)
      and e["supply_current_a"] < e["current_a"], e)
check("at stall the two are the same", near(s.electrical_input(0.18, 0.0)["supply_current_a"], 0.7))
e = s.electrical_input(-0.05, 0.0)
check("holding the other way draws too", e["power_w"] > 0 and e["supply_current_a"] > 0, e)
e = s.electrical_input(0.18, W0)
check("more voltage than there is has no supply current", e["supply_current_a"] is None
      and e["volts"] > 4.8, e)
check("a load driving it gives nothing back", s.electrical_input(-0.05, W0)["supply_current_a"] == 0.0
      and s.electrical_input(-0.05, W0)["power_w"] < 0)

# ═════════════════════════════════════════════════════════════════════════════
section("A small DC motor, and its first-order step")

DC = {"type": "dc", "stall_torque_nm": 0.0285, "stall_current_a": 3.0, "no_load_current_a": 0.15,
      "no_load_speed_rpm": 570 * 30 / math.pi, "voltage_v": 6.0, "source": "calculated"}
d = M.motor(DC)
check("rpm is read", near(d.no_load_speed, 570.0))
check("Kt = 0.01, Ke = 0.01, R = 2", near(d.kt, 0.01) and near(d.ke, 0.01) and near(d.resistance, 2.0), d.describe())
J = 2e-6
check("time constant J R / (Kt Ke) = 0.04 s", near(d.time_constant(J), 0.04, 1e-12)
      and near(d.time_constant(J), J * d.resistance / (d.kt * d.ke), 1e-12))
w, a = d.step_response(0.04, J)
check("after one time constant the speed is 63.212 % of no-load",
      near(w, 570 * (1 - math.exp(-1)), 1e-9), w)
check("and the angle is w0 (t - tau (1 - 1/e)) = w0 tau / e",
      near(a, 570 * 0.04 * math.exp(-1), 1e-9), a)
w, a = d.step_response(10.0, J)
check("long after, it turns at no-load speed", near(w, 570, 1e-9) and near(a, 570 * (10 - 0.04), 1e-6))
w, _ = d.step_response(10.0, J, load=0.01425)
check("a load of half stall halves the final speed", near(w, 285, 1e-9), w)
w, _ = d.step_response(10.0, J, drive=0.5)
check("half drive, half the final speed", near(w, 285, 1e-9), w)
check("at t = 0 it is at rest", d.step_response(0.0, J) == (0.0, 0.0))
# the ODE J dw/dt = Kt i - Kt i0 with i = (V - Ke w)/R, integrated, agrees
w_n, t = 0.0, 0.0
dt = 1e-6
while t < 0.04 - dt / 2:
    w_n += dt * d.kt * (d.current_at_speed(w_n) - d.i0) / J
    t += dt
check("integrating the motor's own equations gives the same speed",
      near(w_n, d.step_response(0.04, J)[0], 0.02), w_n)

# ═════════════════════════════════════════════════════════════════════════════
section("The position loop is a guess unless stated")

g = s.gains()
check("the guessed kp is stall torque at 5 degrees", near(g["kp_nm_per_rad"], 0.18 / math.radians(5)), g)
check("both gains are named as guesses",
      g["guessed"] == ["kp_nm_per_rad", "kd_nm_s_per_rad"]
      and all(v.startswith("guess") for v in g["sources"].values()), g)
stated = M.motor(dict(SG90, kp_nm_per_rad={"value": 1.5, "source": "measured: bench"},
                      kd_nm_s_per_rad={"value": 0.0, "source": "measured"}))
check("stated gains are used and nothing is guessed",
      stated.gains()["kp_nm_per_rad"] == 1.5 and stated.gains()["guessed"] == [], stated.gains())
check("gains do not touch what it can hold",
      stated.stall_torque == s.stall_torque and stated.kt == s.kt)
check("a plain DC motor has no loop", d.gains() is None)
check("far from target it gives stall torque", near(stated.servo_torque(1.0, 0.0, 0.0), 0.18))
check("near it, kp times the error", near(stated.servo_torque(0.1, 0.0, 0.0), 0.15))
check("at speed the line holds it", near(stated.servo_torque(1.0, 0.0, W0 / 2), 0.09))

# ═════════════════════════════════════════════════════════════════════════════
section("Sources and bad figures")

bare = M.motor({"type": "servo", "stall_torque_nm": 0.18, "sec_per_60deg": 0.1})
check("a number with no source is KEPT as a guess",
      bare.stall_torque == 0.18 and bare.guessed("stall_torque_nm") == ["stall_torque_nm"])
check("an untagged source is a guess and says so",
      "no source tag" in M.motor({"type": "dc", "stall_torque_nm": 1, "source": "I think"})
      .stated["stall_torque_nm"].text)
per = M.motor({"type": "servo", "stall_torque_nm": {"value": 0.18, "source": "datasheet"},
               "sec_per_60deg": 0.1, "source": "guess"})
check("a figure's own source beats the blanket one",
      per.guessed("stall_torque_nm", "sec_per_60deg") == ["sec_per_60deg"])
bad = M.motor({"type": "dc", "stall_torque_nm": -1, "torque": 3, "source": "brief"})
check("a figure that cannot be one is not used, and a stray one is named",
      bad.stall_torque is None and any("torque" in n and "not read" in n for n in bad.notes)
      and any("not used" in n for n in bad.notes), bad.notes)
check("a motor with no figures never raises", M.motor(None).stall_torque is None
      and M.motor({}).damping is None)
try:
    M.motor({}).time_constant(1e-6)
    said = ""
except ValueError as exc:
    said = str(exc)
check("a time constant with no line is a sentence", "torque-speed line" in said, said)
twice = M.motor(dict(SG90, no_load_speed_rad_s=20.0))
check("two disagreeing speeds are said, the first used",
      twice.no_load_speed == 20.0 and any("disagree" in n for n in twice.notes), twice.notes)
low = M.motor(dict(SG90, stall_current_a=0.05))
check("a stall current under the running current gives no current",
      low.kt is None and any("not above" in n for n in low.notes))

# ═════════════════════════════════════════════════════════════════════════════
section("At another voltage")

v6 = M.motor(dict(SG90, supply_v=6.0))
r = 4.8 / 0.7
check("R stays, the stall current rises", near(v6.resistance, r) and near(v6.stall_current, 6 / r))
check("stall torque is Kt (V/R - i0)", near(v6.stall_torque, 0.3 * (6 / r - 0.1)), v6.stall_torque)
check("no-load speed is (V - R i0) / Ke", near(v6.no_load_speed, (6 - r * 0.1) / s.ke))
check("Kt and Ke do not move", near(v6.kt, 0.3) and near(v6.ke, s.ke))
check("it says the figures were moved", any("moved from 4.8 V to 6 V" in n for n in v6.notes))
plain = M.motor({"type": "servo", "stall_torque_nm": 0.18, "sec_per_60deg": 0.1, "voltage_v": 4.8,
                 "supply_v": 6.0, "source": "datasheet"})
check("with no current figures, torque and speed scale with the voltage",
      near(plain.stall_torque, 0.225) and near(plain.no_load_speed, W0 * 1.25))
check("a guessed supply voltage is part of what the torque rests on",
      "supply_v" in M.motor(dict(SG90, supply_v={"value": 6, "source": "guess"})).torque_fields())
dead = M.motor(dict(SG90, supply_v=0.5))
check("under its own running current it gives no torque, and does not divide by zero",
      dead.stall_torque == 0.0 and dead.damping is None and dead.gains() is None)

# ═════════════════════════════════════════════════════════════════════════════
section("Trains carry the load back by virtual work")

REV = {"in": "revolute", "mid": "revolute", "out": "revolute", "rail": "slider"}


def link(name, a, b, ratio, eta=None):
    return {"name": name, "joint_one": a, "joint_two": b, "ratio": ratio, "efficiency": eta}


chain = [link("l1", "in", "mid", -1 / 3), link("l2", "mid", "out", -1 / 3)]
t = M.train("in", REV, chain)
check("two 3:1 meshes: the output turns a ninth", near(t["out"]["gain"], 1 / 9))
check("1 N*m on the output is a ninth at the input", near(M.reflect(t, {"out": 1.0}), 1 / 9))
check("an unstated efficiency is 1 and the link is named", t["out"]["unstated"] == ["l1", "l2"])
t = M.train("in", REV, [link("l1", "in", "mid", -1 / 3, 0.8), link("l2", "mid", "out", -1 / 3, 0.5)])
check("efficiencies multiply: 1/9 / 0.4", near(M.reflect(t, {"out": 1.0}), 1 / 9 / 0.4)
      and near(M.reflect(t, {"out": 1.0}, lossless=True), 1 / 9), t)
check("the loads on every shaft add",
      near(M.reflect(t, {"in": 0.1, "mid": 0.3, "out": 0.9}), 0.1 - 0.3 / 3 / 0.8 + 0.9 / 9 / 0.4))
check("opposite shares are told apart", not M.one_signed(t, {"in": 0.1, "mid": 0.3})
      and M.one_signed(t, {"in": 0.1, "mid": -0.3}))
back = M.train("out", REV, chain)
check("from the other end the ratio inverts", near(back["in"]["gain"], 9.0))
# a leadscrew: 8 mm of travel per turn of the screw, 10 N on the carriage
screw = M.train("in", REV, [link("s", "in", "rail", 8 / 360)])
check("a slider through a link: F lead / 2 pi, in N*m",
      near(M.reflect(screw, {"rail": 10.0}), 10 * 0.008 / (2 * math.pi), 1e-12), screw)
other = M.train("rail", REV, [link("s", "in", "rail", 8 / 360)])
check("and a screw's torque read at the slider is T 2 pi / lead",
      near(M.reflect(other, {"in": 0.1}), 0.1 * 2 * math.pi / 0.008, 1e-9))

# ═════════════════════════════════════════════════════════════════════════════
section("The push a set of motors allows")

# one joint: gravity 0.2 N*m, lever 0.1 m, motor 0.5: |0.2 - 0.1 F| <= 0.5
p = M.push_range([("a", 0.2, 0.1, 0.5)])
check("gravity helps one way: (0.2 + 0.5) / 0.1 = 7 N", near(p["most"], 7.0) and p["least"] == 0, p)
p = M.push_range([("a", 0.2, -0.1, 0.5)])
check("and hinders the other: (0.5 - 0.2) / 0.1 = 3 N", near(p["most"], 3.0), p)
p = M.push_range([("a", 0.2, 0.1, 0.5), ("b", 0.0, 0.1, 0.1)])
check("the weakest joint limits it and is named", near(p["most"], 1.0) and p["most_by"] == "b", p)
p = M.push_range([("a", 0.2, 0.0, 0.5)])
check("a joint the push does not turn limits nothing", p["most"] is None and not p["blocked"])
p = M.push_range([("a", 0.6, 0.0, 0.5), ("b", 0.0, 0.1, 0.1)])
check("a joint that cannot even hold itself blocks", p["blocked"] == ["a"], p)
p = M.push_range([("a", 0.6, 0.1, 0.5)])
check("too weak to hold it free, it can against a surface: 1 to 11 N",
      near(p["least"], 1.0) and near(p["most"], 11.0) and not p["blocked"], p)
p = M.push_range([("a", -0.6, 0.1, 0.5)])
check("pushing the way gravity already beats it is impossible", p["blocked"] == ["a"], p)

raise SystemExit(report(min_checks=70))
