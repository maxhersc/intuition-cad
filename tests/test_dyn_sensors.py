"""The sensors a robot's code reads (`controller_sensors.py`), each against exact motion.

No kernel; SKIPS without mujoco. Worked here:

    at rest      an accelerometer reads +g upward, in the part's own axes (tilted 30 deg: g cos 30
                 and g sin 30), a gyro 0
    a drop       free fall reads 0, and a distance sensor looking down h - g t^2 / 2
    turning      a wheel at a steady w: at radius r an accelerometer reads w^2 r toward the axle;
                 speeding up at a, a r along the rim. A gyro reads w about the axle
    contact      a block at rest on the table presses m g; the switch opens when it leaves
    delay        J w' = -K w(t - n dt), the torque set at every step from a reading n steps old, is
                 w[k+1] = w[k] - c w[k-n], c = K dt / J. Its characteristic roots reach the unit
                 circle at c = 2 cos(n pi / (2 n + 1)) (put z = e^(i a) in z^(n+1) - z^n + c = 0: the
                 imaginary part gives a = pi / (2 n + 1), the real part c); near pi / (2 n) for a
                 long delay, the textbook K tau / J = pi / 2
"""
import math
import shutil
import statistics

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

import json  # noqa: E402

from _robot_fixture import (C, Inputs, J, PENDULUM, TMP, WHEEL, joint, machine, part, run, value,  # noqa: E402
                            write)

G = 9.80665
write("look.py", "RATE_HZ = 1000\ndef step(t, s, state):\n    pass\n")


def read(sensors, on, duration, actuators=None, file="look.py", **more):
    """{sensor: its reading at every control step (1 ms)}, and the whole answer."""
    ctl = {"file": file, "sensors": sensors, "actuators": actuators or {}}
    ctl.update(more.pop("controller", {}))
    got = run(ctl, duration, on, 0.001, **more)
    if got["cut_short"]:
        print("   ", got["cut_short"])
    return got["series"]["controller"]["sensors"], got


def near(got, want, by):
    return all(abs(a - b) <= by for a, b in zip(got, want)) if isinstance(want, (list, tuple)) else abs(got - want) <= by


section("an accelerometer and a gyro at rest")
IMU = {"acc": {"kind": "accelerometer", "part": "Bob", "at": [100, 0, 0]}, "gyro": {"kind": "gyro", "part": "Bob"},
       "enc": {"kind": "encoder", "joint": "Pivot"}}
HELD = {"Pivot": {"kind": "hold"}}
for angle in (0.0, 30.0):
    s, _ = read(IMU, PENDULUM, 0.2, drives=HELD, start={"Pivot": angle})
    # +y right-handed turns x toward -z: "up" in the part's axes is [-sin, 0, cos]. The angle is the
    # joint's own: a hold is a soft constraint, and gives 0.04 deg under the weight
    angle = s["enc"][-1]
    want = [-G * math.sin(math.radians(angle)), 0.0, G * math.cos(math.radians(angle))]
    print(f"   held at {angle:g} deg: {s['acc'][-1]} against {[round(v, 5) for v in want]}")
    check(f"held at {angle:g} deg it reads g upward in the part's own axes (to 1e-4 m/s2)",
          near(s["acc"][-1], want, 1e-4) and near(s["gyro"][-1], [0, 0, 0], 1e-3), str((s["acc"][-1], s["gyro"][-1])))

section("a turning arm")
R = 80.0
TURN = {"acc": {"kind": "accelerometer", "part": "Bob", "at": [R, 0, 0]}, "gyro": {"kind": "gyro", "part": "Bob"},
        "tach": {"kind": "tachometer", "joint": "Axle"}}
write("push.py", "RATE_HZ = 1000\ndef step(t, s, state):\n    return {'m': {'torque': 0.002 if t < 0.5 else 0.0}}\n")
s, _ = read(TURN, WHEEL, 1.0, {"m": {"kind": "torque", "joint": "Axle"}}, "push.py")
alpha = 0.002 / J                                    # 20 rad/s2 for 0.5 s: 10 rad/s
w = math.radians(s["tach"][250])
got, want = s["acc"][250], [-w * w * R * 1e-3, alpha * R * 1e-3, G]
print(f"   speeding up, w = {w:.4f} rad/s: {got} against {[round(v, 5) for v in want]}")
check("speeding up: w^2 r toward the axle and a r along the rim (to 1e-3 m/s2)", near(got, want, 1e-3), str(got))
got, want = s["acc"][-1], [-(10.0 ** 2) * R * 1e-3, 0.0, G]
print(f"   steady at 10 rad/s: {got} against {want}; gyro {s['gyro'][-1]} against {math.degrees(10):.4f}")
check("at a steady 10 rad/s: 8 m/s2 toward the axle and nothing along the rim", near(got, want, 1e-3), str(got))
check("  ...and the gyro reads 572.958 deg/s about the axle", near(s["gyro"][-1], [0, 0, math.degrees(10)], 1e-3),
      str(s["gyro"][-1]))

section("a drop, and standing on the table")
SIDE, MASS = 20.0, 50.0


def block(z, falls):
    """The cube with its foot at *z*: free on the table, or on a slider it falls along (a base free
    on the table is let down onto it before the run starts)."""
    path = write(f"block_{z:g}.json", json.dumps({
        "v": [c for x in (-10, 10) for y in (-10, 10) for dz in (0, SIDE) for c in (x, y, z + dz)],
        "f": [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                      [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]}))
    i = MASS * SIDE ** 2 / 6
    p = part("Block", MASS, [0, 0, z + 10], [[i, 0, 0], [0, i, 0], [0, 0, i]], base=not falls)
    p.update(bodies=["Cube"], on_table=not falls)
    return machine(*([joint("Rail", "z", "Block", motion="slider")] if falls else []),
                   parts=[part("Frame", base=True), p] if falls else [p], bodies={"Cube": {"mesh": str(path), "volume_mm3": SIDE ** 3}})


DOWN = {"acc": {"kind": "accelerometer", "part": "Block", "at": [0, 0, 0]},
        "far": {"kind": "distance", "part": "Block", "at": [0, 0, 300], "along": [0, 0, -1], "max_mm": 400},
        "near": {"kind": "distance", "part": "Block", "at": [0, 0, 300], "along": [0, 0, -1], "max_mm": 250},
        "up": {"kind": "distance", "part": "Block", "at": [0, 0, 320], "along": [0, 0, 1], "max_mm": 500},
        "foot": {"kind": "switch", "part": "Block", "against": "table"},
        "weight": {"kind": "force", "part": "Block"}}
s, got = read(DOWN, block(300.0, True), 0.2, collisions=True)
t, h = 0.15, s["far"][150]
fall = 0.5 * G * t * t * 1e3
print(f"   0.15 s into a fall: {h} mm against {300 - fall:.4f}; accelerometer {s['acc'][150]}")
check("falling, the accelerometer reads 0", near(s["acc"][150], [0, 0, 0], 1e-9), str(s["acc"][150]))
check("  ...the distance to the table is h - g t^2 / 2 (to the integrator's g t dt / 2, 0.75 mm)",
      abs(h - (300 - fall)) < 0.75, f"{h} {300 - fall}")
check("  ...one that reaches 250 mm reads 250 until the table is nearer, one looking up its most",
      s["near"][0] == 250 and s["near"][150] == h and s["up"][150] == 500, str((s["near"][0], s["near"][150])))
check("  ...and the foot switch and the contact force read 0", s["foot"][150] == 0 and s["weight"][150] == 0)
s, got = read(DOWN, block(0.0, False), 0.4, base="table", collisions=True)
print(f"   standing: {s['weight'][-1]} N against {MASS * 1e-3 * G:.5f}; accelerometer {s['acc'][-1]}")
check("standing, the contact force is its weight (to 1 %) and the switch is closed",
      abs(s["weight"][-1] / (MASS * 1e-3 * G) - 1) < 0.01 and s["foot"][-1] == 1, str(s["weight"][-1]))
check("  ...and the accelerometer reads g upward (to 1 %)", near(s["acc"][-1], [0, 0, G], 0.1), str(s["acc"][-1]))

section("a joint's own switch and load, and a motor's current")
LIMIT = {"home": {"kind": "switch", "joint": "Pivot", "above": 45}, "load": {"kind": "force", "joint": "Pivot"},
         "enc": {"kind": "encoder", "joint": "Pivot"}}
s, _ = read(LIMIT, PENDULUM, 0.2)
closed = s["home"].index(1.0)
check("a limit switch at 45 deg closes at the first sample past it",
      s["enc"][closed - 1] < 45 <= s["enc"][closed] and 0 not in s["home"][closed:], str(s["enc"][closed]))
s, got = read(LIMIT, PENDULUM, 0.2, drives=HELD)
check("the load a held joint reads is the answer's own, m g L = 0.0980665 N*m",
      abs(abs(s["load"][-1]) - 0.0980665) < 1e-5
      and abs(s["load"][-1] - got["joints"]["Pivot"][0]["load_end"]) < 1e-5,
      str((s["load"][-1], got["joints"]["Pivot"][0]["load_end"])))
MOTOR = {"stall_torque_nm": 0.01, "stall_current_a": 1.0, "no_load_speed_rad_s": 100.0,
         "no_load_current_a": 0.05, "voltage_v": 6.0, "source": "brief: test inputs"}
write("full.py", "RATE_HZ = 1000\ndef step(t, s, state):\n    return {'m': {'duty': 1.0}}\n")
s, got = read({"amps": {"kind": "current", "actuator": "m"}}, WHEEL, 0.5,
              {"m": {"kind": "dc", "joint": "Axle", "motor": MOTOR}}, "full.py")
amps = got["series"]["actuators"]["m"]["current_a"]
check("a current sensor reads the winding current of the step before",
      s["amps"][0] == 0 and near(s["amps"][1:], amps[:-1], 1e-6) and abs(s["amps"][1] - 1) < 1e-6,
      str((s["amps"][:3], amps[:3])))

section("rate, delay, resolution, range, bias and noise")
Q = {"kind": "encoder", "joint": "Pivot"}
s, got = read({"q": Q, "slow": {**Q, "rate_hz": 100}, "late": {**Q, "delay_s": 0.02},
               "both": {**Q, "rate_hz": 100, "delay_s": 0.025}, "coarse": {**Q, "resolution": 0.5},
               "short": {**Q, "range": [0, 30]}, "off": {**Q, "bias": 1.5},
               "odd": {**Q, "rate_hz": 300}}, PENDULUM, 0.2)
q = s["q"]
check("100 Hz: it holds what it read at the last whole 10 ms", s["slow"] == [q[k - k % 10] for k in range(len(q))])
check("20 ms late: it reads what was true then, and its first sample before that",
      s["late"] == [q[max(0, k - 20)] for k in range(len(q))])
check("both: the last sample taken at least 25 ms ago",
      s["both"] == [q[max(0, (k - 25) // 10 * 10)] for k in range(len(q))])
check("a resolution of 0.5 rounds to it, a range clips, a bias adds",
      s["coarse"] == [round(v * 2) / 2 for v in q] and s["short"] == [min(30.0, max(0.0, v)) for v in q]
      and all(abs(a - b - 1.5) < 2e-6 for a, b in zip(s["off"], q)))
check("a rate that is no whole number of steps is said", "300 Hz is not a whole number" in got["words"], got["words"])
s, _ = read({"q": Q, "n": {**Q, "noise_rms": 0.2}, "n2": {**Q, "noise_rms": 0.2}}, PENDULUM, 2.0)
err = [a - b for a, b in zip(s["n"], s["q"])]
err2 = [a - b for a, b in zip(s["n2"], s["q"])]
sd, mean = statistics.pstdev(err), statistics.fmean(err)
print(f"   2000 samples of noise_rms 0.2: standard deviation {sd:.4f}, mean {mean:.4f}")
check("noise_rms is its standard deviation (2000 samples: 3 sigma is 0.0095), about 0",
      abs(sd - 0.2) < 0.0095 and abs(mean) < 0.0135, f"{sd} {mean}")
check("  ...and two sensors' errors have nothing to do with each other",
      abs(statistics.correlation(err, err2)) < 0.07, str(statistics.correlation(err, err2)))
again, _ = read({"q": Q, "n": {**Q, "noise_rms": 0.2}}, PENDULUM, 0.2)
other, _ = read({"q": Q, "n": {**Q, "noise_rms": 0.2}}, PENDULUM, 0.2, controller={"seed": 5})
check("the same seed gives the same readings, with or without another sensor; another seed others",
      again["n"] == s["n"][:200] and other["n"] != again["n"])

section("a late sensor makes a loop unstable at the predicted gain")
write("damp.py", """RATE_HZ = 1000
def step(t, s, state):
    return {"m": {"torque": 0.001 if t < 0.02 else -state["k"] * s["w"]}}
def setup(io):
    import os
    return {"k": float(open("gain.txt").read())}
""")


def ring(gain, delay):
    """How much the speed's swing grows from the third quarter of the run to the last."""
    write("gain.txt", repr(gain))
    _, got = read({"w": {"kind": "tachometer", "joint": "Axle", "delay_s": delay}}, WHEEL, 3.0,
                  {"m": {"kind": "torque", "joint": "Axle"}}, "damp.py")
    v = [abs(x) for x in value(got, what="speed")]
    return max(v[2250:]) / max(v[1500:2250])


for n in (10, 40):
    edge = 2 * math.cos(n * math.pi / (2 * n + 1)) * J / 1e-3 / math.degrees(1)     # N*m per deg/s
    under, over = ring(0.98 * edge, n * 1e-3), ring(1.02 * edge, n * 1e-3)
    print(f"   {n} ms late: the edge is {edge:.4g} N*m per deg/s (pi/2 rule {math.pi / 2 * J / (n * 1e-3) / math.degrees(1):.4g}); "
          f"swing x{under:.3f} at 0.98 of it, x{over:.3f} at 1.02")
    check(f"{n} ms late: it dies out at 2 % under the predicted gain and grows at 2 % over", under < 0.99 and over > 1.01,
          f"{under} {over}")

section("what a sensor needs")


def refusal(sensor, actuators=None):
    try:
        C.read({"file": "look.py", "path": str(TMP / "look.py"), "sensors": {"s": sensor}, "actuators": actuators or {}},
               {"Pivot": {"motion": "revolute"}}, {}, Inputs(), [], False, {"Cube": "Block", "Loose": None})
    except ValueError as exc:
        return str(exc)
    return ""


check("one on a part names the bodies there are", "Cube, Loose" in refusal({"kind": "gyro", "body": "Nope"}))
check("  ...a body in no part does not move", "in no part" in refusal({"kind": "gyro", "body": "Loose"}))
check("  ...and a body stands for its part", refusal({"kind": "gyro", "body": "Cube"}) == "")
check("a stray field is refused, naming what it takes", "'gain'" in refusal({"kind": "gyro", "body": "Cube", "gain": 1}))
check("a current sensor needs an actuator with a motor",
      "one with a motor" in refusal({"kind": "current", "actuator": "x"}))
check("a temperature is another simulation's", "coupled" in refusal({"kind": "temperature", "of": "=heat.Cube"}))
check("noise on a switch is refused", "0 or 1" in refusal({"kind": "switch", "joint": "Pivot", "above": 1, "noise_rms": 1}))

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=30))
