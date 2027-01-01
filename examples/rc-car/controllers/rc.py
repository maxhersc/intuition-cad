"""The code on the car when a person drives: receiver in, motor and servo out.
What reaches it is what the receiver decoded, never where the car is."""
RATE_HZ = 100
FULL = 0.9          # the most duty it gives the motor
SLEW = 6.0          # how fast the duty may change, per second
STEER_DEG = 26


def setup(io):
    return {"duty": 0.0}


def step(t, sensors, state):
    want = FULL * sensors["throttle"]
    most = SLEW / RATE_HZ
    state["duty"] += max(-most, min(most, want - state["duty"]))
    return {"motor": {"duty": state["duty"]},
            "steering": {"target_deg": STEER_DEG * sensors["steer"]}}
