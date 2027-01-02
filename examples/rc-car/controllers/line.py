"""Follow a dark line with a bar of five reflectance sensors. It is given five
numbers, 0 (dark) to 1023 (bright), and nothing about where the car or the line is."""
RATE_HZ = 100
ACROSS = (24, 12, 0, -12, -24)       # where each sensor sits across the bar, mm, + is left
CRUISE, SLOW = 0.42, 0.26            # motor duty on the line, and when it is nearly lost
KP, KD = 1.15, 0.10                  # degrees of steering per mm, and per mm/s


def setup(io):
    return {"seen": 0.0, "last": 0.0, "rate": 0.0}


def step(t, sensors, state):
    floor = max(sensors["line"])     # the brightest of the five is floor, in any light
    dark = [max(0.0, 0.7 * floor - v) for v in sensors["line"]]
    if sum(dark) > 0.1 * floor:
        seen = sum(d * y for d, y in zip(dark, ACROSS)) / sum(dark)
        lost = False
    else:                            # no sensor sees it: steer hard to the side it left by
        seen, lost = (30.0 if state["last"] > 0 else -30.0), True
    state["rate"] += 0.3 * ((seen - state["last"]) * RATE_HZ - state["rate"])
    state["last"] = seen
    steer = KP * seen + KD * state["rate"]
    log("line seen at (mm)", seen)
    log("lost", lost)
    return {"motor": {"duty": SLOW if lost or abs(seen) > 15 else CRUISE},
            "steering": {"target_deg": max(-28.0, min(28.0, steer))}}
