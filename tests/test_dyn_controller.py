"""A person's controller in the loop of the dynamics engine (CONTROLLER_SIM.md
steps 1 to 3: `kernel/athena_kernel/dyn_control.py`, `controller_host.py` and the
loop in `dyn_engine.py`).

No kernel: each model is an export written here by hand, as in
`test_dyn_engine`, and each controller is a file written here into a
`controllers/` folder of a temporary project. What is tested is the engine and
the controller's process together.

Every expected number is worked here from the stated inputs:

    pendulum   a 100 g mass, its centre 100 mm from a pivot about +y, its own
               inertia 10 g*mm^2; level at 0 deg, so gravity's torque about
               the pivot at q is m g L cos q (m g L = 0.0980665 N*m)
    PD         torque = kp (0 - q) - kd q', kp 0.1 N*m/deg, kd 0.01 N*m*s/deg:
               the existing `servo` drive with the same gains. At a control rate
               of 1 / dt the controller reads the state the servo's actuator
               reads, so the two runs are the SAME to round-off; it sags to
               kp e = m g L cos e, e = 0.98052 deg (solved here)
    held       the commands are held between control steps (zero-order hold)

SKIPS when mujoco is not installed.
"""
import math
import os
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "athena_dyn_engine", Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel" / "dyn_engine.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

G = 9.80665
TMP = Path(tempfile.mkdtemp(prefix="athena-dyn-controller-"))
CONTROLLERS = TMP / "controllers"
CONTROLLERS.mkdir()
os.chdir(TMP)        # MuJoCo writes MUJOCO_LOG.TXT where it runs
DT = 0.0002


def part(name, mass=0.0, com=None, inertia=None, base=False):
    return {"name": name, "bodies": [], "mass_g": mass, "com_mm": com,
            "inertia_g_mm2": inertia, "base": base, "on_table": False}


M, L, IC = 100.0, 100.0, 10.0
PENDULUM = {"folder": str(TMP), "bodies": {}, "loose": [], "links": [],
            "parts": [part("Frame", base=True),
                      part("Bob", M, [L, 0, 0], [[IC, 0, 0], [0, IC, 0], [0, 0, IC]])],
            "joints": [{"name": "Pivot", "motion": "revolute", "moving": "Bob",
                        "fixed": "Frame", "axis": "y", "origin_mm": [0, 0, 0],
                        "min": None, "max": None}]}
MGL = M * 1e-3 * G * L * 1e-3
KP, KD = 0.1, 0.01

SENSORS = {"enc": {"kind": "encoder", "joint": "Pivot"},
           "tach": {"kind": "tachometer", "joint": "Pivot"}}


def write(name, text):
    path = CONTROLLERS / f"{name}.py"
    path.write_text(text)
    return str(path)


def run(path, duration=1.0, sensors=None, actuators=None, **ctl):
    spec = {"path": path, "file": f"controllers/{Path(path).name}", "seed": 0,
            "sensors": SENSORS if sensors is None else sensors,
            "actuators": actuators or {"m": {"kind": "torque", "joint": "Pivot"}}}
    spec.update(ctl)
    return E.simulate(PENDULUM, {"dt_s": DT, "duration_s": duration, "collisions": False,
                                 "controller": spec})


PD = write("pd", f'''RATE_HZ = 5000
KP, KD = {KP}, {KD}

def setup(io):
    print("setup saw", sorted(io["sensors"]), sorted(io["actuators"]))
    return {{"n": 0}}

def step(t, sensors, state):
    state["n"] += 1
    err = 0.0 - sensors["enc"]
    log("err", err)
    return {{"m": {{"torque": KP * err - KD * sensors["tach"]}}}}
''')

section("a PD controller against the servo drive with the same gains")
servo = E.simulate(PENDULUM, {"dt_s": DT, "duration_s": 1.0, "collisions": False,
                              "drives": {"Pivot": {"kind": "servo", "target": 0.0,
                                                   "kp": KP, "kd": KD}}})
pd = run(PD)
a = servo["series"]["joints"]["Pivot"]["value"]
b = pd["series"]["joints"]["Pivot"]["value"]
worst = max(abs(x - y) for x, y in zip(a, b))
print(f"   1 s, 5001 samples: worst difference {worst:.3g} deg; ends "
      f"{servo['joints']['Pivot'][0]['end']} and {pd['joints']['Pivot'][0]['end']}")
check("at 1 / dt (5 kHz) the PD controller's run IS the servo drive's (every sample to 1e-9 deg)",
      len(a) == len(b) == 5001 and worst < 1e-9, f"{len(a)} {len(b)} {worst}")
e = 0.0
for _ in range(50):
    e = MGL * math.cos(math.radians(e)) / KP
check("  ...and both sag to kp e = m g L cos e (to 1e-3 deg)",
      abs(pd["joints"]["Pivot"][0]["end"] - e) < 1e-3, f"{pd['joints']['Pivot'][0]['end']} vs {e}")
check("  ...and the actuator's torque is the servo's, as the joint's drive (to 1e-9 N*m)",
      abs(pd["joints"]["Pivot"][0]["drive_end"] - servo["joints"]["Pivot"][0]["drive_end"]) < 1e-9,
      str((pd["joints"]["Pivot"][0].get("drive_end"), servo["joints"]["Pivot"][0]["drive_end"])))
c = pd["controller"]
check("step() was called once a step for the whole run (5000 calls)",
      c["steps"] == 5000 and c["period_steps"] == 1 and c["rate_hz"] == 5000,
      str((c["steps"], c["period_steps"], c["rate_hz"])))
check("  ...the rate came from the file's RATE_HZ, and says so",
      c["rate_hz_from"] == "the file's RATE_HZ", c["rate_hz_from"])
check("  ...the host timing is given with the sentence that it says nothing about a microcontroller",
      c["host_step_us"]["mean"] > 0 and "microcontroller" in c["timing_note"], str(c["host_step_us"]))
act = c["actuators"]["m"]
check("the actuator's report: peak torque, mean, never saturated (no max stated)",
      abs(act["torque_end"] - servo["joints"]["Pivot"][0]["drive_end"]) < 1e-9
      and act["saturated_fraction"] == 0 and act["saturated_first_t_s"] is None
      and "no max" in act["saturated_means"], str(act))
check("log() traces are in the series file, one per control step, beside the physics",
      c["logs"] == ["err"] and len(pd["series"]["controller"]["logs"]["err"]) == 5000
      and abs(pd["series"]["controller"]["logs"]["err"][-1][1] + b[-2]) < 1e-3,
      str(c["logs"]))
check("the sensors' readings and the commands held are in the series file",
      len(pd["series"]["controller"]["sensors"]["enc"]) == 5000
      and len(pd["series"]["controller"]["commands"]["m"]) == 5000
      and len(pd["series"]["actuators"]["m"]["torque"]) == 5001)
check("what the controller printed is kept (stdout belongs to the protocol)",
      "setup saw ['enc', 'tach'] ['m']" in c["printed"], repr(c["printed"]))

slow = run(PD, rate_hz=1000)
s1 = slow["series"]["joints"]["Pivot"]["value"]
worst1 = max(abs(x - y) for x, y in zip(a, s1))
print(f"   at 1 kHz (the call's rate_hz): worst difference from the servo {worst1:.4f} deg, "
      f"ends {slow['joints']['Pivot'][0]['end']}")
check("the call's rate_hz wins over the file's: 1000 Hz, every 5 steps, 1000 calls",
      slow["controller"]["rate_hz"] == 1000 and slow["controller"]["period_steps"] == 5
      and slow["controller"]["steps"] == 1000
      and slow["controller"]["rate_hz_from"] == "the call's rate_hz",
      str((slow["controller"]["rate_hz"], slow["controller"]["steps"])))
# measured: 0.0037 deg worst over the swing (a 1 ms hold of a 2.6 ms-period loop)
check("  ...held between calls, it differs from the continuous servo only in the swing "
      "(under 0.05 deg) and settles to the same sag (1e-3 deg)",
      0 < worst1 < 0.05 and abs(slow["joints"]["Pivot"][0]["end"] - e) < 1e-3,
      f"{worst1} {slow['joints']['Pivot'][0]['end']}")
cmds = slow["series"]["controller"]["commands"]["m"]
tq = slow["series"]["actuators"]["m"]["torque"]
check("  ...and the torque is constant within each control period (zero-order hold)",
      all(tq[k] == tq[k - k % 5] for k in range(1, 1000)) and tq[0] == cmds[0] and tq[5] == cmds[1],
      str(tq[:12]))
odd = run(PD, rate_hz=3000, duration=0.1)
check("a rate that is not a whole number of steps is called at the nearest one, and said",
      odd["controller"]["period_steps"] == 2 and odd["controller"]["rate_hz"] == 2500
      and "3000 Hz is not a whole number" in odd["controller"].get("rate_note", ""),
      str(odd["controller"].get("rate_note")))

section("a controller that raises: the run up to that instant, with the line")
RAISES = write("raises", '''RATE_HZ = 200

def step(t, sensors, state):
    if t >= 0.3:
        return {"m": {"torque": 1 / 0}}
    return {"m": {"torque": 0.0}}
''')
r = run(RAISES)
st = r["controller"].get("stopped") or {}
print(f"   {r['cut_short']}")
check("the run is cut at the raise: 0.3 s of 1, not ok, the reason said",
      r["ok"] is False and abs(r["duration_s"] - 0.3) < 1e-9
      and "raised ZeroDivisionError" in (r["cut_short"] or ""), str((r["duration_s"], r["cut_short"])))
check("  ...with the line and its code, the stage and the simulated time",
      st.get("line") == 5 and "1 / 0" in st.get("code", "") and st.get("stage") == "step"
      and abs(st.get("t_s", -1) - 0.3) < 1e-9 and "raises.py:5" in st.get("where", ""), str(st))
check("  ...and everything before it is there: 60 control steps at 200 Hz, the physics to 0.3 s",
      r["controller"]["steps"] == 60 and len(r["series"]["t_s"]) == 1501,
      str((r["controller"]["steps"], len(r["series"]["t_s"]))))
check("  ...and the pendulum fell freely meanwhile (no torque commanded): it swung down",
      r["joints"]["Pivot"][0]["max"] > 30, str(r["joints"]["Pivot"][0]["max"]))

BAD_IMPORT = write("bad_import", "RATE_HZ = 100\n\ndef step(t, s, state)\n    return {}\n")
bi = run(BAD_IMPORT, duration=0.2)
check("a controller that does not import stops the run at t = 0 with its line",
      bi["ok"] is False and bi["duration_s"] == 0
      and bi["controller"]["stopped"].get("stage") == "import"
      and bi["controller"]["stopped"].get("line") == 3
      and "SyntaxError" in bi["controller"]["stopped"]["error"], str(bi["controller"].get("stopped")))
SETUP_RAISES = write("setup_raises", "RATE_HZ = 100\n\ndef setup(io):\n    "
                     "return io['nope']\n\ndef step(t, s, state):\n    return {}\n")
sr = run(SETUP_RAISES, duration=0.2)
check("one whose setup() raises: likewise, with stage setup and line 4",
      sr["controller"]["stopped"].get("stage") == "setup"
      and sr["controller"]["stopped"].get("line") == 4 and sr["duration_s"] == 0,
      str(sr["controller"].get("stopped")))
NO_RATE = write("no_rate", "def step(t, s, state):\n    return {}\n")
nr = run(NO_RATE, duration=0.2)
check("one with no RATE_HZ and no rate_hz in the call is stopped at once, saying so",
      nr["ok"] is False and "no RATE_HZ" in nr["controller"]["stopped"]["why"],
      str(nr["controller"].get("stopped")))
DIES = write("dies", "import os\nRATE_HZ = 100\n\ndef step(t, s, state):\n"
             "    if t > 0.05:\n        os._exit(3)\n    return {}\n")
dd = run(DIES, duration=0.2)
check("one whose process dies is said, with its exit code, and the run kept up to then",
      dd["ok"] is False and "exit code 3" in dd["controller"]["stopped"]["why"]
      and abs(dd["duration_s"] - 0.06) < 1e-9, str((dd["duration_s"], dd["controller"].get("stopped"))))

section("a controller that hangs is cut by its step limit")
HANGS = write("hangs", '''RATE_HZ = 100

def step(t, sensors, state):
    while t >= 0.2:
        pass
    return {"m": {"torque": 0.0}}
''')
started = time.monotonic()
h = run(HANGS, step_limit_s=0.5)
took = time.monotonic() - started
hs = h["controller"].get("stopped") or {}
print(f"   {h['cut_short']} ({took:.2f} s of wall time)")
check("the run is cut at the call that never returned: t = 0.2 s, not ok",
      h["ok"] is False and abs(h["duration_s"] - 0.2) < 1e-9 and hs.get("hung") is True,
      str((h["duration_s"], hs)))
check("  ...and the answer says it was stopped after its 0.5 s limit",
      "no answer within 0.5 s" in (h["cut_short"] or ""), h["cut_short"])
check("  ...within a few seconds of wall time (the hung process is killed)", took < 5, str(took))

section("commands it cannot take are clipped or ignored, said with their first time")
MESSY = write("messy", '''RATE_HZ = 100

def step(t, sensors, state):
    out = {"m": {"torque": 5.0 if t >= 0.1 else 0.0}}
    if t >= 0.05:
        out["nope"] = {"torque": 1}
    if 0.2 <= t < 0.3:
        out["m"] = {"duty": 0.5}
    if 0.3 <= t < 0.35:
        out["m"] = {"torque": float("nan")}
    if t >= 0.4:
        return [1, 2]
    return out
''')
ms = run(MESSY, duration=0.5, actuators={"m": {"kind": "torque", "joint": "Pivot", "max": 0.05}})
ev = {(x["kind"], x["actuator"], x["what"].split(" ")[0]): x
      for x in ms["controller"]["clipped"] + ms["controller"]["ignored"]}
for x in ms["controller"]["clipped"] + ms["controller"]["ignored"]:
    print(f"   {x['kind']} {x['actuator']}: {x['what']} (first {x['first_t_s']}, {x['count']}x)")
clip = ev.get(("clipped", "m", "torque"))
check("a torque past its max is clipped, said first at 0.1 s, at every call that asked "
      "for it (0.1 to 0.2 s and 0.35 to 0.4 s: 15)",
      clip and clip["first_t_s"] == 0.1 and clip["count"] == 15 and "max 0.05" in clip["what"],
      str(clip))
nope = ev.get(("ignored", "nope", "'nope'"))
check("a name that is not an actuator is ignored, first at 0.05 s, naming the actuators",
      nope and nope["first_t_s"] == 0.05 and nope["count"] == 35 and "actuators are m" in nope["what"], str(nope))
duty = ev.get(("ignored", "m", "'duty'"))
check("a field a torque actuator does not take is ignored, first at 0.2 s",
      duty and duty["first_t_s"] == 0.2 and duty["count"] == 10, str(duty))
nan = ev.get(("ignored", "m", "torque"))
check("a value that is not a finite number is ignored, first at 0.3 s",
      nan and nan["first_t_s"] == 0.3 and nan["count"] == 5 and "not a finite number" in nan["what"], str(nan))
lst = ev.get(("ignored", "(all)", "step()"))
check("a step() that returns a list is ignored, first at 0.4 s",
      lst and lst["first_t_s"] == 0.4 and lst["count"] == 10 and "list" in lst["what"], str(lst))
sat = ms["controller"]["actuators"]["m"]
print(f"   saturated {sat['saturated_fraction']} of the run, first at {sat['saturated_first_t_s']}")
check("the run goes on, and the ignored commands left the last one held: the actuator is "
      "at its max from 0.1 s to the end (2001 of 2501 samples), first at 0.1",
      ms["ok"] and abs(sat["saturated_fraction"] - 2001 / 2501) < 1e-6
      and sat["saturated_first_t_s"] == 0.1 and abs(abs(sat["torque_peak"]) - 0.05) < 1e-12,
      str(sat))

section("sensors: exact, or quantised by a stated count")
QUANT = write("quant", '''RATE_HZ = 500

def step(t, sensors, state):
    return {}
''')
q = run(QUANT, duration=0.3,
        sensors={"enc": {"kind": "encoder", "joint": "Pivot", "resolution": 360 / 4096},
                 "tach": {"kind": "tachometer", "joint": "Pivot", "resolution": 360 / 4096},
                 "exact": {"kind": "encoder", "joint": "Pivot"}},
        actuators={})
ss = q["series"]["controller"]["sensors"]
res = 360 / 4096
check("a 4096-count encoder reads whole counts of 360/4096 deg",
      all(abs(v / res - round(v / res)) < 1e-6 for v in ss["enc"]) and len(set(ss["enc"])) > 10,
      str(ss["enc"][:5]))
check("  ...within half a count of the exact angle",
      all(abs(x - y) <= res / 2 + 1e-9 for x, y in zip(ss["enc"], ss["exact"])))
check("  ...and its tachometer reads the change of counts over one control period (2 ms)",
      ss["tach"][0] == 0 and all(abs(ss["tach"][k] - (ss["enc"][k] - ss["enc"][k - 1]) * 500) < 1e-6
                                 for k in range(1, len(ss["tach"]))), str(ss["tach"][:5]))
check("a controller with no actuators still runs and reads (a logger)",
      q["ok"] and q["controller"]["steps"] == 150, str(q["controller"]["steps"]))

section("a seeded controller repeats exactly")
NOISY = write("noisy", '''import random
RATE_HZ = 1000

def step(t, sensors, state):
    return {"m": {"torque": 0.05 * random.gauss(0, 1)}}
''')
n1, n2, n3 = (run(NOISY, duration=0.2, seed=s) for s in (7, 7, 8))
v1, v2, v3 = (x["series"]["joints"]["Pivot"]["value"] for x in (n1, n2, n3))
check("the same seed gives the same run, sample for sample", v1 == v2)
check("  ...another seed another run", v1 != v3)
check("  ...and the seed is in the answer", n1["controller"]["seed"] == 7)

section("step 2: a dc motor on a free wheel, and held stalled")
# A wheel about a vertical axis (gravity does no work on it): J = 1000 g*mm^2
# = 1e-6 kg*m^2. The motor (test inputs, not a datasheet): stall 0.01 N*m and
# 1 A, no-load 100 rad/s and 0.05 A, at 6 V. Then R = 6 ohm, Kt = 0.01/0.95,
# Ke = (6 - 6 x 0.05)/100, and Kt Ke / R = Ts / w0 = 1e-4 N*m*s/rad, so the
# time constant J R / (Kt Ke) = J w0 / Ts = 0.01 s (50 steps of 0.2 ms).
# At full duty from rest w(t) = w0 (1 - exp(-t / tau)) in continuous time;
# MuJoCo's semi-implicit Euler with the torque taken at the step's start speed
# gives w_n = w0 (1 - (1 - dt / tau)^n) exactly, 0.37 % of w0 under the
# continuous curve at t = tau.
JW = 1000.0
MOTOR = {"stall_torque_nm": 0.01, "stall_current_a": 1.0, "no_load_speed_rad_s": 100.0,
         "no_load_current_a": 0.05, "voltage_v": 6.0, "source": "brief: test inputs"}


def wheel(lo=None, hi=None):
    return {"folder": str(TMP), "bodies": {}, "loose": [], "links": [],
            "parts": [part("Frame", base=True),
                      part("Wheel", 50.0, [0, 0, 0], [[JW / 2, 0, 0], [0, JW / 2, 0], [0, 0, JW]])],
            "joints": [{"name": "Axle", "motion": "revolute", "moving": "Wheel",
                        "fixed": "Frame", "axis": "z", "origin_mm": [0, 0, 0],
                        "min": lo, "max": hi}]}


FULL = write("full", "RATE_HZ = 1000\n\ndef step(t, s, state):\n    return {'m': {'duty': 1.0}}\n")
HALF = write("half_volts", "RATE_HZ = 1000\n\ndef step(t, s, state):\n"
             "    return {'m': {'volts': 3.0 if t < 0.15 else 9.0}}\n")


def spin(path, export=None, duration=0.1, **actuator):
    a = {"kind": "dc", "joint": "Axle", "motor": MOTOR, "reduction": 1.0, "efficiency": 1.0}
    a.update(actuator)
    return E.simulate(export or wheel(), {"dt_s": DT, "duration_s": duration, "collisions": False,
                                          "controller": {"path": path, "seed": 0, "sensors": {},
                                                         "actuators": {"m": a}}})


TAU, W0 = JW * 1e-9 * 100.0 / 0.01, 100.0
fw = spin(FULL)
t = fw["series"]["t_s"]
w = [x * math.pi / 180 for x in fw["series"]["joints"]["Axle"]["speed"]]
cont = max(abs(w[k] - W0 * (1 - math.exp(-t[k] / TAU))) for k in range(len(t)))
disc = max(abs(w[k] - W0 * (1 - (1 - DT / TAU) ** k)) for k in range(len(t)))
k63 = next(k for k in range(len(t)) if w[k] >= W0 * (1 - math.exp(-1)))
print(f"   free wheel: tau {TAU} s; reaches 63.2 % at {t[k63]:.4f} s; worst against the "
      f"continuous curve {cont:.4f} rad/s, against Euler's own recursion {disc:.2e}")
check("at full duty the wheel follows w0 (1 - exp(-t/tau)), tau = J R / (Kt Ke) = 0.01 s, "
      "to 0.5 % of w0 (Euler's step)", cont < 0.005 * W0, str(cont))
check("  ...and is exactly Euler's recursion w0 (1 - (1 - dt/tau)^n) of that model (1e-6 rad/s)",
      disc < 1e-6, str(disc))
check("  ...it reaches 63.2 % of w0 at tau, within 2 steps", abs(t[k63] - TAU) <= 2 * DT, str(t[k63]))
check("  ...and ends at the no-load speed (10 tau: to 1e-4 of w0)",
      abs(w[-1] - W0) < 1e-4 * W0 + W0 * math.exp(-10), str(w[-1]))
fa = fw["controller"]["actuators"]["m"]
print(f"   current: peak {fa['current_peak_a']} A at {fa['current_peak_t_s']} s, "
      f"end {fw['series']['actuators']['m']['current_a'][-1]} A, mean {fa['current_mean_a']} A")
check("its current starts at the stall current (1 A) and falls to the no-load current (0.05 A)",
      abs(fa["current_peak_a"] - 1.0) < 1e-9 and fa["current_peak_t_s"] == 0
      and abs(fw["series"]["actuators"]["m"]["current_a"][-1] - 0.05) < 1e-4, str(fa))
check("  ...and the mean current is the curve's: i0 + (Is - i0) tau (1 - e^-10) / T "
      "(to 1 % of it)",
      abs(fa["current_mean_a"] - (0.05 + 0.95 * TAU * (1 - math.exp(-10)) / 0.1))
      < 0.01 * fa["current_mean_a"], str(fa["current_mean_a"]))
check("a duty held at 1 the whole run is saturated the whole run, from t = 0",
      fa["saturated_fraction"] == 1 and fa["saturated_first_t_s"] == 0, str(fa))
check("  ...and the answer gives the motor's constants and their sources",
      abs(fa["motor"]["kt_nm_per_a"] - 0.01 / 0.95) < 1e-6
      and "brief: test inputs" in fa["motor"]["sources"]["stall_torque_nm"], str(fa["motor"]))

stall = spin(FULL, export=wheel(0, 1e-3), duration=0.2)
sa = stall["controller"]["actuators"]["m"]
print(f"   held stalled at its limit: torque {sa['torque_end']} N*m, current "
      f"{stall['series']['actuators']['m']['current_a'][-1]} A")
check("held stalled against a joint limit it gives the stall torque (to 1e-6 N*m)",
      abs(sa["torque_end"] - 0.01) < 1e-6, str(sa["torque_end"]))
check("  ...and draws the stall current (to 1e-4 A)",
      abs(stall["series"]["actuators"]["m"]["current_a"][-1] - 1.0) < 1e-4)

hv = spin(HALF, duration=0.3)
hw = [x * math.pi / 180 for x in hv["series"]["joints"]["Axle"]["speed"]]
ev = hv["controller"]["clipped"]
print(f"   3 V: {hw[750]:.4f} rad/s at 0.15 s; 9 V clipped: {hw[-1]:.4f}; {ev}")
check("{volts: 3} on a 6 V motor is half duty: it settles at w0 / 2 (to 1e-4 of w0)",
      abs(hw[750] - W0 / 2) < 1e-4 * W0, str(hw[750]))
check("  ...9 V is past the 6 V supply: clipped to 6 V, said first at 0.15 s, and the wheel "
      "goes on to w0", len(ev) == 1 and ev[0]["first_t_s"] == 0.15 and "6 V" in ev[0]["what"]
      and abs(hw[-1] - W0) < 1e-3 * W0, str(ev))
check("  ...the commands are given as duty: 0.5, then 1",
      hv["series"]["controller"]["commands"]["m"][0] == 0.5
      and hv["series"]["controller"]["commands"]["m"][-1] == 1.0)

# Through a 10:1 reduction at 80 %, with a rotor of 4e-7 kg*m^2 at the motor's
# shaft (test inputs): the joint turns at w0 / 10 at most; the reflected inertia
# N^2 Jr = 4e-5 adds to the wheel's 1e-6, and the motor's damping reaches the
# joint as N^2 eta Ts / w0 = 8e-3 N*m*s/rad, so tau = (J + N^2 Jr) / 8e-3 =
# 5.125e-3 s (without the rotor it would be 1.25e-4 s), and Euler's recursion
# is w_n = (w0 / N)(1 - (1 - dt / tau)^n).
geared = spin(FULL, duration=0.06, motor=dict(MOTOR, rotor_inertia_kgm2=4e-7),
              reduction=10.0, efficiency=0.8, armature_kgm2=100 * 4e-7)
gw = [x * math.pi / 180 for x in geared["series"]["joints"]["Axle"]["speed"]]
gt = geared["series"]["t_s"]
tau_g = (1e-6 + 100 * 4e-7) / (100 * 0.8 * 0.01 / 100.0)
gdisc = max(abs(gw[k] - (W0 / 10) * (1 - (1 - DT / tau_g) ** k)) for k in range(len(gt)))
k63 = next(k for k in range(len(gt)) if gw[k] >= (W0 / 10) * (1 - math.exp(-1)))
print(f"   geared 10:1 at 80 %: ends {gw[-1]:.4f} rad/s (w0/10 = 10); 63.2 % at {gt[k63]:.5f} s "
      f"(tau {tau_g:.6f} s); against the recursion {gdisc:.2e}; torque at the joint from rest "
      f"{geared['controller']['actuators']['m']['torque_peak']}")
check("through 10:1 the joint ends at w0 / 10 (to 1e-4 of it)", abs(gw[-1] - W0 / 10) < 1e-3,
      str(gw[-1]))
check("  ...with tau = (J + N^2 Jr) / (N^2 eta Ts / w0): the rotor's reflected inertia counts "
      "(63.2 % within one step of tau)", abs(gt[k63] - tau_g) <= DT, f"{gt[k63]} vs {tau_g}")
check("  ...and exactly Euler's recursion of that model (1e-6 rad/s)", gdisc < 1e-6, str(gdisc))
check("  ...and gives N eta Ts = 0.08 N*m at the joint from rest",
      abs(geared["controller"]["actuators"]["m"]["torque_peak"] - 0.08) < 1e-12)

section("step 3: a hobby servo through a controller that only sets the target")
# The level pendulum again (m g L = 0.0980665 N*m), and a servo whose stall
# torque is 0.05 N*m (test inputs: 0.1 s per 60 deg, 1 A stall, 0.1 A no-load at
# 5 V). It cannot hold level: it settles where m g L cos q = 0.05, q = 59.346
# deg, as the existing servo drive's limited case. Its gains are not stated, so
# they are motors.py's guess (full stall at GUESS_ERROR_DEG of error), and the
# answer names them. The servo's loop sets its motor's duty, so the motor's own
# torque-speed slope (Ts / w0) damps it; falling, the motor is driven backwards
# and its line gives MORE than stall (motors.py: linear past both ends).
SERVO = {"stall_torque_nm": 0.05, "sec_per_60deg": 0.1, "voltage_v": 5.0,
         "stall_current_a": 1.0, "no_load_current_a": 0.1, "source": "brief: test inputs"}
TARGET = write("target", "RATE_HZ = 50\n\ndef step(t, sensors, state):\n"
               "    return {'arm': {'target_deg': 0.0}}\n")


def servo_run(motor, duration=4.0):
    return E.simulate(PENDULUM, {"dt_s": DT, "duration_s": duration, "collisions": False,
                                 "controller": {"path": TARGET, "seed": 0, "sensors": {},
                                                "actuators": {"arm": {
                                                    "kind": "servo", "joint": "Pivot",
                                                    "motor": motor, "reduction": 1.0,
                                                    "efficiency": 1.0}}}})


sg = servo_run(SERVO, 6.0)
q_lim = math.degrees(math.acos(0.05 / MGL))
sr = sg["joints"]["Pivot"][0]
sa = sg["controller"]["actuators"]["arm"]
print(f"   stall 0.05 N*m: settles at {sr['end']:.4f} deg (m g L cos q = 0.05: {q_lim:.4f}); "
      f"torque at the end {sa['torque_end']}; saturated {sa['saturated_fraction']:.4f} of the run "
      f"from {sa['saturated_first_t_s']}")
check(f"it sags to where m g L cos q = its stall torque, q = {q_lim:.3f} deg (to 1e-3 deg)",
      abs(sr["end"] - q_lim) < 1e-3, f"{sr['end']} vs {q_lim}")
check("  ...at rest there giving its stall torque (to 1e-5 N*m)",
      abs(abs(sa["torque_end"]) - 0.05) < 1e-5, str(sa["torque_end"]))
check("  ...and more while the pendulum drives it backwards, on its line Ts + (Ts / w0) |w|",
      abs(sa["torque_peak"]) > 0.05, str(sa["torque_peak"]))
# saturated once it has fallen GUESS_ERROR_DEG (5 deg) from level: from rest
# under its stall torque's shortfall (m g L - 0.05) / I, that is near 0.05 s
check("  ...saturated from when it has fallen 5 deg (the guess's band, near 0.05 s) to the end",
      0.03 < sa["saturated_first_t_s"] < 0.08 and sa["saturated_fraction"] > 0.95, str(sa))
check("  ...its gains are the guess, named: kp = stall / 5 deg",
      sa["gains"]["guessed"] == ["kp_nm_per_rad", "kd_nm_s_per_rad"]
      and abs(sa["gains"]["kp_nm_per_rad"] - 0.05 / math.radians(5)) < 1e-9
      and "guess" in sa["gains"]["sources"]["kp_nm_per_rad"], str(sa["gains"]))
check("  ...and at stall it draws its stall current (to 1e-4 A)",
      abs(sg["series"]["actuators"]["arm"]["current_a"][-1] - 1.0) < 1e-4,
      str(sg["series"]["actuators"]["arm"]["current_a"][-1]))
check("  ...the controller only sets the target: 300 calls, the command 0 deg throughout",
      sg["controller"]["steps"] == 300
      and set(sg["series"]["controller"]["commands"]["arm"]) == {0.0})

# Stated gains and a servo strong enough to hold: kp 0.1 N*m/deg (as the servo
# drive's test) on a 1 N*m servo sags to kp e = m g L cos e, e = 0.98052 deg.
strong = servo_run(dict(SERVO, stall_torque_nm=1.0,
                        kp_nm_per_rad={"value": 0.1 * 180 / math.pi, "source": "measured: bench"},
                        kd_nm_s_per_rad={"value": 0.0, "source": "measured: bench"}), 3.0)
st = strong["joints"]["Pivot"][0]
print(f"   stated kp 0.1 N*m/deg: sags to {st['end']:.5f} deg (solved {e:.5f}); gains "
      f"guessed: {strong['controller']['actuators']['arm']['gains']['guessed']}")
check("with stated gains it holds, sagging to kp e = m g L cos e (to 1e-3 deg)",
      abs(st["end"] - e) < 1e-3, f"{st['end']} vs {e}")
check("  ...never saturated, and nothing about its gains is a guess",
      strong["controller"]["actuators"]["arm"]["saturated_fraction"] == 0
      and strong["controller"]["actuators"]["arm"]["gains"]["guessed"] == [])

raise SystemExit(report(min_checks=64))
