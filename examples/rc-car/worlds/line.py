"""A light floor with a closed line of black tape on it, and the car's five
reflectance sensors reading it. Does `controllers/line.py` get the car round?"""
import math

import mujoco
import numpy as np
from common import CENTRES, tyres

DESIGN = "parts/car.py"
MOTION = {
    "duration_s": 14, "dt_s": 0.001, "time_limit_s": 120,
    # hollow, but nothing reaches inside them: one convex hull each is enough
    "convex": ["RearAxle", "WheelRL", "WheelRR", "WheelFL", "WheelFR", "WheelRLScrew", "WheelRRScrew",
               "WheelFLScrew", "WheelFRScrew", "KnuckleL", "KnuckleR", "KingpinL", "KingpinR", "KingNutL",
               "KingNutR"],
    "controller": {
        "file": "controllers/line.py",
        "actuators": {
            "motor": {"kind": "dc", "joint": "drive",
                      "motor": {"stall_torque_nm": 0.02, "no_load_speed_rpm": 15000, "voltage_v": 7.4,
                                "stall_current_a": 5, "source": "guess: a 180-size brushed motor on 2S"},
                      "transmission": {"reduction": 14, "efficiency": 0.8, "source": "guess: two spur stages"}},
            "steering": {"kind": "servo", "joint": "steerL",
                         "motor": {"stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1, "voltage_v": 4.8,
                                   "source": "guess: what sellers list for an SG90"}}}},
    "masses": {"KingNutL": {"mass_g": 0.36, "source": "calculated: 46 mm3 of steel"},
               "KingNutR": {"mass_g": 0.36, "source": "calculated: 46 mm3 of steel"}},
    "friction": {"drive": {"value": 0.003, "source": "guess: plain bores"}},
}
ACROSS = (24, 12, 0, -12, -24)          # mm, + is left; the bar's own spacing
BAR = (127.0, 9.8)                       # the sensors: x and z as built, mm
TAPE = 19.0                              # mm wide


def course(n=240):
    """The middle of the tape, m: a closed curve with bends both ways."""
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    r = 1.05 + 0.16 * np.cos(3 * a)
    return np.stack([r * np.cos(a), r * np.sin(a)], axis=1)


def build(w):
    spec, floor = w.spec, w.spec.worldbody
    table = spec.geom("table")
    table.rgba = [0.86, 0.85, 0.82, 1]
    w.line = course()
    # a strip of thin flat boxes: seen by the sensors, touched by nothing
    for i, (p, q) in enumerate(zip(w.line, np.roll(w.line, -1, axis=0))):
        d = q - p
        floor.add_geom(name=f"tape{i}", type=mujoco.mjtGeom.mjGEOM_BOX, contype=0, conaffinity=0,
                       size=[np.linalg.norm(d) / 2 + 0.002, TAPE * 0.5e-3, 0.0001],
                       pos=[*(p + q) / 2, 0.0001], rgba=[0.05, 0.05, 0.06, 1],
                       quat=[math.cos(math.atan2(d[1], d[0]) / 2), 0, 0, math.sin(math.atan2(d[1], d[0]) / 2)])
    tyres(w, CENTRES, grip=w.arg("grip", 0.8))

    # on the line, pointing along it, a little off to one side
    p, ahead = w.line[0], w.line[1] - w.line[-1]
    yaw = math.atan2(ahead[1], ahead[0])
    off = w.arg("start_off_mm", 8.0) * 1e-3
    w.place((1e3 * (p[0] - off * math.sin(yaw)), 1e3 * (p[1] + off * math.cos(yaw)), 0), math.degrees(yaw))

    noise, glare = w.arg("noise", 12.0), w.arg("glare", 0.0)
    gain = 1 + 0.06 * w.rng.standard_normal(5)          # no two sensors are alike

    def reflectance():
        """What a 10-bit converter gives for five phototransistors, each seeing a 5 mm spot."""
        out = []
        for k, y in enumerate(ACROSS):
            spot = []
            eye = w.at("Car", (BAR[0], y, BAR[1]))
            for dx in (-2.5, 0, 2.5):
                for dy in (-2.5, 0, 2.5):
                    hit = w.ray(eye, w.way("Car", (dx, dy, -BAR[1])), reach=0.06)
                    spot.append(hit.brightness if hit else 0.0)
            v = 1023 * (np.mean(spot) * gain[k] + glare) + noise * w.rng.standard_normal()
            out.append(int(min(1023, max(0, v))))
        return out
    w.sensor("line", reflectance, rate_hz=100, delay_s=0.005, unit="of 1023",
             about="five reflectance sensors: the floor's flat colour over a 5 mm spot, a fixed 6 % spread "
                   "between sensors, noise and 10 bits; no ambient light unless `glare`, and brightness "
                   "does not fall with height")
    w.shove = w.input("shove", low=0, high=1, keys={" ": 1}, script=w.arg("shove", 0.0),
                      unit="a push sideways")
    w.note("the gears and the tie rod are not drawn or modelled as parts: a ratio and an efficiency stand "
           "for the gears, and both front wheels turn by the same angle")
    w.round, w.worst, w.last, w.off_at = 0.0, 0.0, None, None


def where(w):
    """(how far the bar's middle is off the line, mm; the place along it, 0 to 1): the truth, which
    the controller is never sent."""
    bar = w.at("Car", (BAR[0], 0, 0))[:2]
    d = np.linalg.norm(w.line - bar, axis=1)
    i = int(d.argmin())
    a, b = w.line[i - 1], w.line[(i + 1) % len(w.line)]
    n = (b - a) / np.linalg.norm(b - a)
    return 1e3 * float(n[0] * (bar - w.line[i])[1] - n[1] * (bar - w.line[i])[0]), i / len(w.line)


def step(w):
    if w.shove():
        w.push("Car", w.way("Car", (0, 3.0 * w.shove(), 0)))
    if round(w.t / w.dt) % 10:
        return
    off, at = where(w)
    if w.last is not None:
        w.round += (at - w.last + 0.5) % 1 - 0.5
    w.last = at
    w.worst = max(w.worst, abs(off))
    w.log("off the line (mm)", off)
    w.log("speed (m/s)", float(np.linalg.norm(w.velocity("Car")[0])))
    if abs(off) > 120 and not w.live:
        x, y = w.at("Car")[:2]
        w.check("stays on the line", False, f"the bar was {off:.0f} mm off it after {w.round:.2f} of a lap, "
                                            f"with the car at ({x:.2f}, {y:.2f}) m")
        w.stop("the car lost the line")
    elif w.round >= 1 and not w.live:
        w.stop("one lap done")


def finish(w):
    w.check("stays on the line", w.worst <= 120, f"the bar was at most {w.worst:.0f} mm off its middle")
    w.check("gets round", w.round >= 1, f"{w.round:.2f} of a lap in {w.t:.2f} s")
    return {"laps": round(w.round, 3), "seconds": round(w.t, 3), "worst_off_mm": round(w.worst, 1)}
