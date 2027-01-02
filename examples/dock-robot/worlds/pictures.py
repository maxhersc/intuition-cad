"""What the rover's camera could see: some thousands of pictures of the room from everywhere, each with
where the dock was in it, for `training/train.py` to learn from. Writes training/pictures.npz."""
import math
import os

import numpy as np
from room import STOOLS, furnish, person

DESIGN = "parts/dock.py"
MOTION = {"duration_s": 0.01, "dt_s": 0.001, "base": "fixed", "time_limit_s": 900,
          "world": {"designs": STOOLS, "limits": {"call_s": 800}}}


def build(w):
    furnish(w)
    w.add(person(), name="person", moves="by hand", solid=False)
    w.eye = w.camera("eye", fov_deg=70, width=64, height=48, film=False)


def start(w):
    lever, pictures, truth = w.model.joint("lever").qposadr[0], [], []
    import mujoco
    for _ in range(w.arg("pictures", 5000)):
        away, side = 0.1 + 2.6 * w.rng.random() ** 1.3, w.rng.normal(0, 0.4)
        x, y = max(0.13, away), side * (0.15 + away)
        y = float(np.clip(y, -1.5, 1.5))
        yaw = math.atan2(-y, -x) + w.rng.normal(0, 0.45)
        if w.rng.random() < 0.3:
            yaw = w.rng.uniform(-math.pi, math.pi)
        w.data.qpos[lever] = math.radians(w.rng.uniform(-75, 5))
        w.move("person", at=(w.rng.uniform(0.6, 3), w.rng.uniform(-1.6, 1.6), 0), yaw_deg=w.rng.uniform(0, 360))
        mujoco.mj_forward(w.model, w.data)
        w.eye.at_mm, w.eye.forward = (1e3 * x, 1e3 * y, 55), (math.cos(yaw), math.sin(yaw), 0)
        bearing = (math.atan2(-y, -x) - yaw + math.pi) % (2 * math.pi) - math.pi
        skew = math.atan2(y, x)                       # where round the dock it stands, 0 straight in front
        pictures.append(w.eye())
        truth.append([abs(bearing) < 0.62 and abs(skew) < 1.2, bearing, math.hypot(x, y), skew])
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "training", "pictures.npz")
    np.savez_compressed(out, pictures=np.array(pictures), truth=np.array(truth, float))
    w.log("pictures", len(pictures))
