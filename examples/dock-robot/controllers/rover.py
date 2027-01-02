"""The code on the rover: a picture, a distance, its own voltage and two wheel encoders in; two motors out.
Where the dock is it works out with the network in training/dock_net.npz, and it is told nothing else."""
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent / "training"
sys.path.append(str(HERE))
from train import look  # noqa: E402 — what the network is given is made the same way

RATE_HZ = 50
APART, WHEEL = 0.150, 0.035          # the wheels, m
TURN_VOLTS = 0.19                    # volts for each rad/s of a wheel, and what it takes to start one
START_VOLTS = 0.15


def setup(io):
    got = np.load(HERE / "dock_net.npz")
    n = len(got.files) // 2
    return {"net": [(got[f"w{i}"].astype(np.float32), got[f"b{i}"].astype(np.float32)) for i in range(n)],
            "seen": None, "picture": None, "was": None, "last": -9.0,
            "waits": None, "blind": 0.0, "stuck": 0.0, "back": 0.0}


def think(net, picture):
    a = look(picture[None])
    for i, (w, b) in enumerate(net):
        a = a @ w + b
        if i < len(net) - 1:
            a = np.tanh(a)
    there, bearing, away, skew = map(float, a[0])
    return there, bearing, math.exp(away), skew


def step(t, sensors, s):
    # how it moved since the last step, by its wheels
    left, right = (math.radians(sensors[n]) * WHEEL for n in ("left", "right"))
    dl, dr = (left - s["was"][0], right - s["was"][1]) if s["was"] else (0.0, 0.0)
    s["was"] = (left, right)
    if s["seen"]:                    # the dock in its own axes, carried along between pictures
        x, y, yaw = s["seen"]
        turned, went = (dr - dl) / APART, (dl + dr) / 2
        x, c, k = x - went, math.cos(-turned), math.sin(-turned)
        s["seen"] = (c * x - k * y, k * x + c * y, yaw - turned)
    picture = sensors["eye"]
    if picture is not None and (s["picture"] is None or not np.array_equal(picture, s["picture"])):
        s["picture"] = picture
        there, bearing, away, skew = think(s["net"], picture)
        log("dock seen", there)
        if there > 0.5 and t > s["blind"]:
            log("dock away (m)", away)
            # which way the dock's own axis points, from which side of it this is
            new = (away * math.cos(bearing), away * math.sin(bearing), bearing - skew)
            old, a = s["seen"], 0.35
            s["seen"] = new if old is None or t - s["last"] > 2 else tuple(p + a * (q - p) for p, q in zip(old, new))
            s["last"] = t

    charging = sensors["volts"]["charging"]
    near = sensors["ahead"]
    v = spin = 0.0
    if charging:
        pass                                             # it is where it wants to be
    elif s["seen"] is None or t - s["last"] > 2.5:
        s["seen"], spin = None, 0.9                      # look round for it
    else:
        x, y, axis = s["seen"]
        log("dock at (m, m, deg)", [x, y, math.degrees(axis)])
        away = math.hypot(x, y)
        # aim at a point on the line straight out of the dock, which closes in as it does
        out = max(0.0, 0.6 * (away - 0.22))
        tx, ty = x - out * math.cos(axis), y - out * math.sin(axis)
        if math.hypot(tx, ty) < 0.12 or away < 0.25:
            turn = axis
        else:
            turn = math.atan2(ty, tx)
        spin = max(-1.5, min(1.5, 2.5 * turn))
        v = 0.28 * max(0.0, math.cos(turn)) ** 3 * min(1.0, 0.25 + away)
        if near < 0.45 and away > near + 0.35:            # something that is not the dock is in the way
            v = 0.0
            spin = spin if abs(turn) > 0.35 else 0.0     # (it may still turn away from it)
            s["waits"] = t if s["waits"] is None else s["waits"]
            if t - s["waits"] > 5.0:                     # nothing moves: perhaps that is not the dock at all
                s.update(seen=None, waits=None, blind=t + 1.5)
        else:
            s["waits"] = None
        log("waits", s["waits"] is not None)
    # its wheels stand though it drives: it is caught on a wing, so it backs out and comes again
    slow = abs(sensors["left_speed"]) + abs(sensors["right_speed"]) < 30
    s["stuck"] = s["stuck"] + 1 / RATE_HZ if v > 0.02 and slow and t > 0.5 else 0.0
    if s["stuck"] > 1.2:
        s["back"], s["stuck"] = t + 1.8, 0.0
    if t < s["back"] and not charging:
        v, spin = -0.16, 0.0
    log("backs out", t < s["back"])
    want = (v - spin * APART / 2) / WHEEL, (v + spin * APART / 2) / WHEEL
    out = {}
    for name, w in zip(("left", "right"), want):
        u = 0.0 if w == 0 else TURN_VOLTS * w + math.copysign(START_VOLTS, w)
        u += 0.12 * (w - math.radians(sensors[name + "_speed"])) if not charging else 0.0
        most = sensors["volts"]["volts"]
        out[name] = {"volts": max(-most, min(most, u))}
    return out
