"""The code in the dock: when something has been in the bay for a moment the arm comes down, and when it
goes, the arm goes up. It is told nothing by the rover."""
RATE_HZ = 20


def setup(io):
    return {"since": None}


def step(t, sensors, s):
    there = sensors["bay"]
    s["since"] = (t if s["since"] is None else s["since"]) if there else None
    down = there and t - s["since"] > 0.4
    return {"lever": {"target_deg": 4 if down else -70}}
