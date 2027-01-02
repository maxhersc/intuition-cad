"""The rover comes home: low on charge, somewhere in a furnished room that somebody is walking through, it
finds the dock with its camera, drives in, and the dock lowers its contacts on to it and charges it. Two
designs, each with its own code; the charge is the other simulation's (COUPLED) and both see it."""
import numpy as np
from room import STOOLS, furnish, person

DESIGN = "parts/rover.py"
TT = {"stall_torque_nm": 0.08, "no_load_speed_rpm": 200, "voltage_v": 5, "stall_current_a": 0.8,
      "source": "guess: a yellow TT gear motor, its gears included"}
MOTION = {
    "duration_s": 30, "dt_s": 0.001, "base": "table", "time_limit_s": 600,
    "controller": {"file": "controllers/rover.py",
                   "actuators": {n: {"kind": "dc", "joint": n, "motor": TT} for n in ("left", "right")},
                   "sensors": {**{n: {"kind": "encoder", "joint": n, "counts_per_rev": 960} for n in ("left", "right")},
                               **{n + "_speed": {"kind": "tachometer", "joint": n} for n in ("left", "right")}}},
    "convex": ["WheelL", "WheelR", "Caster", "Lid", "Tub", "PlateL", "PlateR"],
    "world": {
        "values": {"volts": "=volts"},
        "designs": {**STOOLS, "dock": {"design": "parts/dock.py", "motion": {
            "base": "fixed",
            "controller": {"file": "controllers/dock.py", "actuators": {"lever": {
                "kind": "servo", "joint": "lever",
                "motor": {"stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1, "voltage_v": 4.8,
                          "source": "guess: what sellers list for an SG90"}}}}}}}},
}
# (below 2.7 V its computer stops: a guess)
# 10 F of capacitors: a charger of 4 A through the contacts, the motors' current and 0.15 A for the rest
COUPLED = {
    "step_s": 0.05, "check": False,
    "states": {"volts": {"start": 3.6, "min": 0, "max": 5.0,
                         "rate": "=(4*world.charging - 0.15 - abs(motion.left.current) - abs(motion.right.current))/10"}},
    "limits": [{"of": "=volts", "min": 2.7}],
}


def build(w):
    furnish(w)
    w.add(person(), name="person", moves="by hand", solid="hull")
    w.grip("Left", "table", 0.9)
    w.grip("Right", "table", 0.9)
    w.grip("Rover", "table", 0.1)                        # the ball rolls: what it drags is a guess
    x, y, yaw = w.arg("from", [1900, 450, 120])
    w.place((x, y, 0), yaw)
    eye = w.camera("eye", on="Rover", at_mm=(91, 0, 55), fov_deg=70, width=64, height=48)
    w.room = w.camera("room", at_mm=(2700, -1500, 1500), forward=(-1, 0.75, -0.7), fov_deg=65, width=480, height=320)
    grain = w.arg("grain", 4.0)

    def picture():
        p = eye() + grain * w.rng.standard_normal((48, 64, 3))
        return np.clip(p, 0, 255).astype(np.uint8)
    w.sensor("eye", picture, rate_hz=10, delay_s=0.06, unit="a 64 x 48 picture",
             about="a camera with a perfect lens, and grain; no blur and no exposure of its own")
    w.sensor("ahead", lambda: _ahead(w), rate_hz=20, delay_s=0.03, unit="m",
             about="a time-of-flight sensor: the nearest of nine rays in 20 degrees, 2 m at most")
    w.sensor("volts", lambda: {"volts": w.value("volts", 3.6), "charging": bool(w.charging)}, rate_hz=10)
    w.sensor("bay", lambda: w.ray((0.018, 0.1, 0.05), (0, -1, 0), 0.2, design=True, but="dock/Base") is not None,
             rate_hz=20, to="dock", about="a light beam across the bay")
    w.note("it charges while the arm rests on the rover with each contact over a plate of its own; the resistance "
           "between them is not in it")
    w.charging, w.met = False, False


def _ahead(w):
    a = np.radians(np.linspace(-10, 10, 9))
    way = np.stack([np.cos(a), np.sin(a), np.full(9, 0.02)], axis=1) @ np.array([w.way("Rover", e) for e in np.eye(3)])
    return float(min(2.0, w.rays(w.at("Rover", (93, 0, 62)), way, 2.0)["distance"].min()))


def _on_plates(w):
    """Whether the two contacts stand over the two plates in the lid (parts/rover.py: 60 x 48 mm each)."""
    axes, at = np.array([w.way("Rover", e) for e in np.eye(3)]), np.asarray(w.at("Rover"))
    tips = [1e3 * axes @ (np.asarray(w.at("dock/Lever", (71, y, 80))) - at) for y in (31, -31)]
    return all(8 < x < 68 and 7 < abs(y) < 55 for x, y, _ in tips) and tips[0][1] * tips[1][1] < 0


def step(w):
    s = np.clip((w.t - w.arg("person_at", 2.2)) / 6.0, 0, 1)            # across the room and out of the way
    w.move("person", at=(0.8, -1.5 + 3.0 * s, 0), yaw_deg=90)
    w.charging = w.touching("dock/Lever", "Rover") and _on_plates(w)
    w.met = w.met or w.touching("Rover", "person")
    if round(w.t / w.dt) % 100:
        return
    if not w.live:
        w.room()
    w.log("charging", float(w.charging))
    w.log("volts", w.value("volts", 3.6))
    if w.charging and w.value("volts", 3.6) > 4.9:
        w.stop("home, and charged")


def finish(w):
    w.check("gets home and charges", w.charging and w.value("volts", 0) > 3.6,
            f"{'on' if w.charging else 'not on'} its contacts at {w.t:.1f} s, at {1e3 * w.at('Rover')[0]:.0f}, "
            f"{1e3 * w.at('Rover')[1]:.0f} mm, {w.value('volts', 3.6):.2f} V")
    w.check("touches nobody", not w.met)
