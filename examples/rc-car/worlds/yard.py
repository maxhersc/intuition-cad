"""A yard to drive the car in: tarmac with a kerb round it, a ramp, a wet patch,
cones and a heavy ball, in a breeze. Drive it on the design page (W A S D or a game
controller); in any other run it drives the script below."""
import math

import mujoco
import numpy as np
from common import CENTRES, tyres

DESIGN = "parts/car.py"
MOTION = {
    "duration_s": 12, "dt_s": 0.001, "time_limit_s": 120,
    # hollow, but nothing reaches inside them: one convex hull each is enough
    "convex": ["RearAxle", "WheelRL", "WheelRR", "WheelFL", "WheelFR", "WheelRLScrew", "WheelRRScrew",
               "WheelFLScrew", "WheelFRScrew", "KnuckleL", "KnuckleR", "KingpinL", "KingpinR", "KingNutL",
               "KingNutR"],
    "controller": {
        "file": "controllers/rc.py",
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
HALF = 5.0                               # the yard is 10 m square
BOX, CYL, BALL = (mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_SPHERE)
CONES = [(1.2, 0.35), (1.8, -0.35), (2.4, 0.35), (-1.0, 1.6), (-1.6, 1.6), (-1.0, 2.2)]


def afternoon(way):
    """The sky's colour in each direction; a photograph of a real yard would do as well:
    w.sky = np.asarray(Image.open(w.file("yard.jpg")))."""
    up, near = np.clip(way[:, 2:], 0, 1), np.exp(90 * (way @ [.6, .64, .48] - 1))[:, None]
    hedge = .05 + .012 * np.sin(23 * np.arctan2(way[:, 1:2], way[:, :1])) ** 2
    sky = [.80, .87, .93] + (np.array([.25, .48, .78]) - [.80, .87, .93]) * up ** .6
    return np.clip(np.where(way[:, 2:] < hedge, [.20, .30, .18], sky + near), 0, 1)


def build(w):
    w.sky = afternoon
    ground = w.spec.worldbody
    w.spec.geom("table").rgba = [0.33, 0.34, 0.36, 1]
    for k, (x, y, a, b) in enumerate(((0, HALF, HALF, .04), (0, -HALF, HALF, .04),
                                      (HALF, 0, .04, HALF), (-HALF, 0, .04, HALF))):
        ground.add_geom(name=f"kerb{k}", type=BOX, pos=[x, y, .03], size=[a, b, .03],
                        rgba=[.8, .8, .78, 1], friction=[.7, .005, .0001])
    slope = math.radians(w.arg("ramp_deg", 12.0))
    run = 0.45                           # half the length of the ramp's face
    ground.add_geom(name="ramp", type=BOX, size=[run, .35, .01],
                    pos=[0.2, -1.8, run * math.sin(slope) - .01 * math.cos(slope)],
                    quat=[math.cos(slope / 2), 0, -math.sin(slope / 2), 0], rgba=[.72, .5, .3, 1])
    # standing water: what it does to the grip, not the water itself
    ground.add_geom(name="wet", type=BOX, pos=[-1.5, -1.0, .0004], size=[.7, .6, .0004], rgba=[.24, .36, .5, 1])
    dry = w.arg("grip", 0.9)
    tyres(w, CENTRES, grip=dry, ground=("table", "ramp"))
    for wheel in CENTRES:
        w.grip(wheel, "wet", w.arg("wet_grip", 0.35))
    for k, (x, y) in enumerate(CONES):
        cone = w.spec.worldbody.add_body(name=f"cone{k}", pos=[x, y, .002])
        cone.add_freejoint()
        for r, z, h in ((.045, .004, .004), (.028, .03, .022), (.014, .07, .02)):
            cone.add_geom(type=CYL, pos=[0, 0, z], size=[r, h, 0], density=180, rgba=[.95, .42, .1, 1],
                          friction=[.6, .005, .0001])
    ball = ground.add_body(name="ball", pos=[-2.2, .3, .08])
    ball.add_freejoint()
    ball.add_geom(name="ball", type=BALL, size=[.08, 0, 0], mass=.25, rgba=[.85, .2, .25, 1],
                  condim=6, friction=[.6, .005, .002])

    # the person's stick, as the car's receiver hears it: 50 frames a second, 25 ms late
    throttle = w.input("throttle", keys={"w": .6, "ArrowUp": .6, "s": -.5, "ArrowDown": -.5}, pad="-axis1",
                       script=[[0, 0], [.5, .5], [4, .35], [9, 0], [9.5, -.4], [11, 0]])
    steer = w.input("steer", keys={"a": 1, "ArrowLeft": 1, "d": -1, "ArrowRight": -1}, pad="-axis2",
                    script=[[0, 0], [1.6, .8], [3, 0], [4, .9], [8, 0]])
    w.sensor("throttle", throttle, rate_hz=50, delay_s=.025, about="a radio link: 50 frames a second, 25 ms "
                                                                   "late, none lost")
    w.sensor("steer", steer, rate_hz=50, delay_s=.025, about="the same radio link")
    w.breeze = w.arg("breeze_mps", 2.0)
    w.note("the breeze is a drag force on the body, from a guessed 0.012 m2 times a drag coefficient of 1; the "
           "car's own air drag is in it")
    w.note("the gears and the tie rod are not drawn or modelled as parts: a ratio and an efficiency stand "
           "for the gears, and both front wheels turn by the same angle")
    w.fastest, w.upright = 0.0, True


def step(w):
    speed, _ = w.velocity("Car")
    gust = w.breeze * (1 + .5 * math.sin(1.7 * w.t) * math.sin(.6 * w.t))
    past = np.array([0, gust, 0]) - speed
    w.push("Car", .5 * 1.2 * .012 * np.linalg.norm(past) * past)
    if round(w.t / w.dt) % 20 == 0:
        v = float(np.linalg.norm(speed[:2]))
        w.fastest = max(w.fastest, v)
        w.log("speed (m/s)", v)
        # how much faster the tyres go than the car: the rear wheels spinning
        ahead = float(speed @ w.way("Car", (1, 0, 0)))
        w.log("rear slip (m/s)", float(w.velocity("Rear")[1] @ w.way("Car", (0, 1, 0))) * .03 - ahead)
        if w.way("Car", (0, 0, 1))[2] < .3:
            w.check("stays on its wheels", False, "it rolled over")


def finish(w):
    w.check("stays on its wheels", True)
    w.check("moves off", w.fastest > .5, f"{w.fastest:.2f} m/s at most")
    return {"fastest_mps": round(w.fastest, 3)}
