"""What a robot's code can read in a dynamics run: each sensor's exact value from the simulated
state, then what the stated sensor makes of it.

RUNS INSIDE THE ENGINE'S PROCESS (`dyn_control.py` loads it by path); no FreeCAD.

    encoder, tachometer    a joint's value and speed (deg, mm, and per second)
    accelerometer          [x, y, z] m/s2 of a point of a part, in the part's own axes: what a
                           real one reads, so +g upward at rest and 0 in free fall
    gyro                   [x, y, z] deg/s, in the part's own axes
    distance               mm from a point of a part along a direction of the part to the nearest
                           collision shape of another part, or the table; `max_mm` when nothing is
                           nearer
    switch                 1 or 0: a joint at or past a value, or a part touching another
    force                  N, the sum of the normal contact forces on a part; or what a joint
                           holds about or along its axis (N*m, N), the answer's `load`
    current                A, an actuator's winding current over the last physics step
    signal, temperature    another simulation's value (`coupled`)

"The part's own axes" are the design's axes as built, which turn with the part.

Every kind takes, when stated: `rate_hz` (it samples at its own instants and holds in between),
`delay_s` (a reading is what it sampled that long ago), `bias`, `noise_rms` (the standard
deviation of a normal error, new at each sample, from the run's seed and the sensor's name alone,
so one sensor's noise does not move when another is added), `resolution` (rounded to it) and
`range` [low, high] (it reads the end it is past). One that states none of them is exact at the
instant it is read.
"""
import math
import random
from collections import deque


def _steps(seconds, dt):
    return max(1, int(round(seconds / dt)))


class Sensors:
    def __init__(self, specs, by_joint, dt, seed, model=None, current=None, signals=None):
        self.specs, self.by_joint, self.dt, self.m = specs, by_joint, dt, model
        self.current, self.signals = current, signals
        self.rng = {n: random.Random(f"{seed}:{n}") for n in specs}
        self.kept = {n: deque() for n in specs}         # (step, value) sampled, oldest first
        self.counts = {}                                 # a counting tachometer's last (step, angle)
        self.now = {}                                    # one with no rate or delay: (step, value)
        self.every, self.delay = {}, {}
        for n, s in specs.items():
            if s.get("rate_hz") or s.get("delay_s"):
                self.every[n] = _steps(1.0 / s["rate_hz"], dt) if s.get("rate_hz") else 1
                self.delay[n] = int(round(float(s.get("delay_s") or 0.0) / dt))
        self.ids = {}
        for n, s in specs.items():
            for key in ("part", "against"):
                if s.get(key) and model is not None:
                    self.ids[n, key] = self._body(s[key])

    def _body(self, part):
        import mujoco
        if part == "table":
            return 0
        found = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, part)
        if found < 0:
            raise ValueError(f"a sensor is on the part {part!r}, which is not in the run")
        return found

    def rate_note(self, name):
        """The rate a sensor ran at when it is not the one asked, or None."""
        asked = self.specs[name].get("rate_hz")
        if not asked:
            return None
        got = 1.0 / (self.every[name] * self.dt)
        return None if abs(got - asked) < 1e-9 * asked else (
            f"sensor {name}: {asked:g} Hz is not a whole number of {self.dt:g} s steps, so it "
            f"sampled at {got:.6g} Hz")

    # sampling

    def sample(self, k, d):
        """At every physics step *k*, before the code runs: those with their own instants."""
        for n, every in self.every.items():
            if k % every == 0:
                kept = self.kept[n]
                kept.append((k, self._measure(n, k, d)))
                while len(kept) > 1 and kept[1][0] <= k - self.delay[n]:
                    kept.popleft()

    def read(self, name, k, d):
        if name in self.every:
            kept, at = self.kept[name], k - self.delay[name]
            got = kept[0][1] if kept else 0.0
            for step, value in kept:
                if step > at:
                    break
                got = value
            return got
        last = self.now.get(name)
        if last is None or last[0] != k:
            last = self.now[name] = (k, self._measure(name, k, d))
        return last[1]

    def _measure(self, name, k, d):
        s = self.specs[name]
        exact = self._exact(name, s, k, d)
        if isinstance(exact, list):
            return [self._as_read(name, s, v, i) for i, v in enumerate(exact)]
        return self._as_read(name, s, exact, 0)

    def _as_read(self, name, s, v, axis):
        bias = s.get("bias")
        if bias:
            v += bias[axis] if isinstance(bias, list) else bias
        if s.get("noise_rms"):
            v += self.rng[name].gauss(0.0, s["noise_rms"])
        step = s.get("resolution")
        if step and s["kind"] != "tachometer":           # a tachometer's is counted (`_exact`)
            v = round(v / step) * step
        if s.get("range"):
            v = min(max(v, s["range"][0]), s["range"][1])
        return v

    # the exact values

    def _exact(self, name, s, k, d):
        kind = s["kind"]
        if kind in ("signal", "temperature"):
            return float(self.signals().get(name, 0.0))
        if kind == "encoder":
            return self._q(s, d)
        if kind == "tachometer":
            step = s.get("resolution")
            if not step:
                j = self.by_joint[s["joint"]]
                return float(d.qvel[j["vadr"]]) / j["scale"]
            angle = round(self._q(s, d) / step) * step
            last, self.counts[name] = self.counts.get(name), (k, angle)
            return 0.0 if last is None or last[0] == k else (angle - last[1]) / ((k - last[0]) * self.dt)
        if kind == "current":
            amps = self.current(s["actuator"])
            return 0.0 if amps is None else abs(float(amps))
        if kind == "switch" and s.get("joint"):
            q = self._q(s, d)
            return 1.0 if ("above" in s and q >= s["above"]) or ("below" in s and q <= s["below"]) else 0.0
        if kind == "switch":
            return 1.0 if self._touch(name, d) > s.get("min_force_n", 0.0) else 0.0
        if kind == "force":
            return self._joint_load(s, d) if s.get("joint") else self._touch(name, d)
        return getattr(self, "_" + kind)(name, s, d)

    def _q(self, s, d):
        j = self.by_joint[s["joint"]]
        return float(d.qpos[j["qadr"]]) / j["scale"]

    def _point(self, b, s, d):
        return d.xpos[b] + d.xmat[b].reshape(3, 3) @ [x * 1e-3 for x in s["at"]]

    def _gyro(self, name, s, d):
        import mujoco
        import numpy as np
        v = np.zeros(6)
        mujoco.mj_objectVelocity(self.m, d, mujoco.mjtObj.mjOBJ_XBODY, self.ids[name, "part"], v, 1)
        return [math.degrees(x) for x in v[:3]]

    def _accelerometer(self, name, s, d):
        # MuJoCo's acceleration of a body's frame counts gravity as the floor's push does, so it
        # is the proper acceleration an accelerometer reads; carried from the frame to the point
        import mujoco
        import numpy as np
        b = self.ids[name, "part"]
        a, v = np.zeros(6), np.zeros(6)
        mujoco.mj_objectAcceleration(self.m, d, mujoco.mjtObj.mjOBJ_XBODY, b, a, 1)
        mujoco.mj_objectVelocity(self.m, d, mujoco.mjtObj.mjOBJ_XBODY, b, v, 1)
        r = np.array(s["at"]) * 1e-3
        return (a[3:] + np.cross(a[:3], r) + np.cross(v[:3], np.cross(v[:3], r))).tolist()

    def _distance(self, name, s, d):
        import mujoco
        import numpy as np
        b = self.ids[name, "part"]
        way = d.xmat[b].reshape(3, 3) @ np.array(s["along"], float)
        hit = np.zeros(1, np.int32)
        far = mujoco.mj_ray(self.m, d, self._point(b, s, d), way / np.linalg.norm(way), None, 1, b, hit)
        return s["max_mm"] if far < 0 else min(float(far) * 1e3, s["max_mm"])

    def _touch(self, name, d):
        import mujoco
        import numpy as np
        b, other = self.ids[name, "part"], self.ids.get((name, "against"))
        total, f = 0.0, np.zeros(6)
        for i in range(d.ncon):
            g1, g2 = d.contact[i].geom
            pair = (int(self.m.geom_bodyid[g1]), int(self.m.geom_bodyid[g2]))
            if b in pair and (other is None or other in pair) and pair[0] != pair[1]:
                mujoco.mj_contactForce(self.m, d, i, f)
                total += abs(float(f[0]))
        return total

    def _joint_load(self, s, d):
        # as `dyn_engine`'s record: what the joint holds about (along) its axis, the axis' way
        import numpy as np
        j = self.by_joint[s["joint"]]
        b, ax = j["body"], d.xaxis[j["jid"]]
        cf = d.cfrc_int[b]
        if j["kind"] != "hinge":
            return -float(ax @ cf[3:])
        arm = d.subtree_com[self.m.body_rootid[b]] - d.xanchor[j["jid"]]
        return -float(ax @ (cf[:3] + np.cross(arm, cf[3:])))
