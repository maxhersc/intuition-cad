"""Springs, dampers and stops in the dynamics engine against closed forms
(`kernel/athena_kernel/springs.py`, `dyn_engine.py`; docs/sim/dynamics.md, "Springs").

No kernel: each model is an export written here by hand, as `test_dyn_engine` does. Every expected
number is worked here from the stated inputs. Step 0.2 ms (the default).

    mass on a spring   m on a vertical slider: sag m g / k, period 2 pi sqrt(m / k)
    damped             log decrement 2 pi z / sqrt(1 - z^2)
    torsion            period 2 pi sqrt(I / k) on a hinge
    preload            rests at free_at + preload / k
    stops              free fall h to an elastic stop K: 1/2 K d^2 = m g (h + d); a rigid one holds
    each way           each half cycle decays by exp(-pi z / sqrt(1 - z^2)) of ITS direction
    in series          equal m and k: w^2 = k/m (3 - sqrt 5)/2 with relative shape (1, 0.618)

SKIPS when mujoco is not installed."""
import importlib.util
import math
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

HERE = Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


E, S = load("dyn_engine"), load("springs")
G, DT = 9.80665, 0.0002
TMP = Path(tempfile.mkdtemp(prefix="athena-dyn-springs-"))
os.chdir(TMP)        # MuJoCo writes MUJOCO_LOG.TXT where it runs
M, I = 100.0, 10000.0                                  # g, g*mm^2


def part(name, mass=M, base=False, com=(0, 0, 0)):
    return {"name": name, "bodies": [], "mass_g": 0 if base else mass, "com_mm": None if base else list(com),
            "inertia_g_mm2": None if base else [[I, 0, 0], [0, I, 0], [0, 0, I]], "base": base,
            "on_table": False}


def joint(name, moving, fixed, motion="slider", axis="z"):
    return {"name": name, "motion": motion, "moving": moving, "fixed": fixed, "axis": axis,
            "origin_mm": [0, 0, 0], "min": None, "max": None}


def model(parts, joints):
    return {"folder": str(TMP), "bodies": {}, "loose": [], "links": [], "parts": parts, "joints": joints}


SLIDE = model([part("Frame", base=True), part("Bob")], [joint("S", "Bob", "Frame")])
HINGE = model([part("Frame", base=True), part("Wheel")], [joint("H", "Wheel", "Frame", "revolute")])


def run(export, springs, duration, gravity=True, start=None, **more):
    on = S.read(springs, {j["name"]: j for j in export["joints"]}, lambda s, w: None)
    got = E.simulate(export, {"duration_s": duration, "dt_s": DT, "base": "fixed", "drives": {},
                              "springs": on, "gravity": gravity, "collisions": False,
                              "start": start or {}, "time_limit_s": 60, **more})
    return got


def extrema(t, q):
    """[(t, value)] of every turning point, through the three samples about it."""
    out = []
    for i in range(1, len(q) - 1):
        a, b, c = q[i - 1], q[i], q[i + 1]
        if (b - a) * (c - b) < 0 or (b != a and c == b):
            bend = a - 2 * b + c
            u = 0.5 * (a - c) / bend if bend else 0.0
            out.append((t[i] + u * DT, b - 0.25 * (a - c) * u))
    return out


def upward(t, q, level):
    return [t[i - 1] + (t[i] - t[i - 1]) * (level - q[i - 1]) / (q[i] - q[i - 1])
            for i in range(1, len(q)) if q[i - 1] < level <= q[i]]


def period(got, name, level):
    c = upward(got["series"]["t_s"], got["series"]["joints"][name]["value"], level)
    return (c[-1] - c[0]) / (len(c) - 1)


def rel(a, b):
    return abs(a / b - 1)


def near(label, got, want, tol):
    print(f"   {label}: {got:.9g}, closed form {want:.9g}, off {rel(got, want):.2e}")
    check(label, rel(got, want) < tol, (got, want))


section("a mass on a spring")
m, k = M * 1e-3, 100.0                                  # kg, N/m
got = run(SLIDE, {"S": {"stiffness": k / 1000}}, 2.0)
sag = m * G / k * 1000
q = got["series"]["joints"]["S"]["value"]
near("period", period(got, "S", -sag), 2 * math.pi * math.sqrt(m / k), 1e-4)
near("lowest point is twice the static sag", -min(q), 2 * sag, 2e-3)
row = got["springs"][0]
near("the spring's peak force is k x travel", row["force_peak"], k * 2 * sag / 1000, 2e-3)
check("  ...travel used, units, no stop", rel(row["travel_used"], 2 * sag) < 4e-3 and row["units"]["stiffness"] == "N/mm"
      and row["reached_stop"] == {"low": None, "high": None}, row)
print("   energy drift fraction", got["energy"]["drift_fraction"])
check("energy: the spring's is stored", got["energy"]["drift_fraction"] < 0.02, got["energy"])

section("damped: the decrement, and the sag it comes to rest at")
z = 0.1
c = 2 * z * math.sqrt(k * m) / 1000                     # N*s/mm
got = run(SLIDE, {"S": {"stiffness": k / 1000, "damping": c}}, 4.0)
ex = extrema(got["series"]["t_s"], got["series"]["joints"]["S"]["value"])
peaks = [v + sag for _, v in ex if v > -sag][:4]
near("logarithmic decrement", math.log(peaks[0] / peaks[2]) / 2 if len(peaks) > 2 else 1,
     2 * math.pi * z / math.sqrt(1 - z * z), 5e-3)
near("comes to rest at m g / k", -got["joints"]["S"][0]["end"], sag, 1e-4)
print("   energy drift fraction", got["energy"]["drift_fraction"])
check("energy: the damper's work is lost and accounted", got["energy"]["drift_fraction"] < 0.02
      and got["energy"]["work_j"] < -0.8 * m * G * sag / 1000 / 2, got["energy"])

section("a torsion spring on a hinge")
kt = 0.001                                              # N*m/deg
got = run(HINGE, {"H": {"stiffness": kt, "free_at": 5}}, 1.0, gravity=False, start={"H": 15})
near("period", period(got, "H", 5), 2 * math.pi * math.sqrt(I * 1e-9 / (kt * 180 / math.pi)), 1e-4)
near("peak torque", abs(got["springs"][0]["force_peak"]), kt * 10, 1e-4)

section("a preload")
got = run(SLIDE, {"S": {"stiffness": 0.1, "free_at": 2, "preload": 1.5, "damping": 0.008}}, 1.0, gravity=False)
near("rests at free_at + preload / k", got["joints"]["S"][0]["end"], 2 + 1.5 / 0.1, 1e-6)
check("  ...pushing nothing there, and preload + k x 2 at the start",
      abs(got["springs"][0]["force_end"]) < 1e-5 and rel(got["springs"][0]["force_start"], 1.7) < 1e-9,
      got["springs"][0])
got = run(SLIDE, {"S": {"preload": 0.2}}, 0.1, gravity=False)
near("a preload alone is a constant force: F t^2 / 2 m", got["joints"]["S"][0]["end"], 0.2 / m * 0.1 ** 2 / 2 * 1000, 3e-3)

section("stops")
h, K = 10.0, 2.0                                        # mm, N/mm
got = run(SLIDE, {"S": {"stop_low": -h, "stop_stiffness": K}}, 0.15)
w = m * G
deep = (w + math.sqrt(w * w + 2 * K * w * h)) / K        # mm, from 1/2 K d^2 = w (h + d)
row = got["springs"][0]
near("elastic: how far in", -got["joints"]["S"][0]["min"] - h, deep, 5e-3)
near("elastic: the peak stop force", row["stop_force_peak"], K * deep, 5e-3)
near("  ...reached at sqrt(2 h / g)", row["reached_stop"]["low"], math.sqrt(2 * h / 1000 / G), 6e-3)
check("  ...and it bounces back", got["series"]["joints"]["S"]["value"][-1] > -h, got["joints"]["S"])
check("  ...its energy stored", got["energy"]["drift_fraction"] < 0.05, got["energy"])
got = run(SLIDE, {"S": {"stop_low": -h}}, 0.4)
row = got["springs"][0]
q = got["joints"]["S"][0]
print(f"   rigid stop: min {q['min']}, end {q['end']}, stop peak {row['stop_force_peak']} N, "
      f"reached {row['reached_stop']}")
near("rigid: rests on it", -q["end"], h, 2e-3)
near("rigid: reached at sqrt(2 h / g)", row["reached_stop"]["low"], math.sqrt(2 * h / 1000 / G), 6e-3)
print("   rigid stop: energy drift fraction", got["energy"]["drift_fraction"])
check("rigid: the impact's loss is accounted for", got["energy"]["drift_fraction"] < 0.02, got["energy"])
check("rigid: the impact's force is reported, upward, above the weight", row["stop_force_peak"] > 2 * w
      and row["rigid_stop"], row)
got = run(SLIDE, {"S": {"stiffness": 0.1, "stop_high": 3, "preload": 2}}, 0.2, gravity=False)
check("a high stop is reached and said, the low one not", got["springs"][0]["reached_stop"]["high"]
      and got["springs"][0]["reached_stop"]["low"] is None and got["springs"][0]["stop_force_peak"] < 0,
      got["springs"][0])

section("different damping each way")
zc, ze = 0.05, 0.2
cc, ce = (2 * zz * math.sqrt(k * m) / 1000 for zz in (zc, ze))
got = run(SLIDE, {"S": {"stiffness": k / 1000, "damping_compression": cc, "damping_extension": ce}}, 0.8,
          gravity=False, start={"S": 10})
turns = [v for _, v in extrema(got["series"]["t_s"], got["series"]["joints"]["S"]["value"])]
amps = [10.0] + [abs(v) for v in turns]
for n, (way, zz) in enumerate((("falling (extension)", ze), ("rising (compression)", zc),
                               ("falling again", ze), ("rising again", zc))):
    near(f"half cycle {way}", amps[n + 1] / amps[n], math.exp(-math.pi * zz / math.sqrt(1 - zz * zz)), 6e-3)

section("two sprung joints in series")
two = model([part("Frame", base=True), part("A"), part("B")], [joint("A", "A", "Frame"), joint("B", "B", "A")])
both = {"A": {"stiffness": k / 1000}, "B": {"stiffness": k / 1000}}
q1, q2 = -2 * sag, -sag
got = run(two, both, 0.3, start={"A": q1, "B": q2})
check("started at (-2mg/k, -mg/k) it stays there", all(
    abs(got["joints"][j][0][end] - want) < 1e-3 for j, want in (("A", q1), ("B", q2))
    for end in ("min", "max")), got["joints"])
shape = (math.sqrt(5) - 1) / 2
got = run(two, both, 3.0, start={"A": q1 + 2, "B": q2 + 2 * shape})
slow = 2 * math.pi / math.sqrt(k / m * (3 - math.sqrt(5)) / 2)
near("the lower mode's period, at A", period(got, "A", q1), slow, 2e-4)
near("  ...and at B", period(got, "B", q2), slow, 2e-4)

section("a curve in place of a stiffness")
line = run(SLIDE, {"S": {"stiffness": k / 1000}}, 0.5)
same = run(SLIDE, {"S": {"curve": [[-40, -4.0], [40, 4.0]]}}, 0.5)
check("a straight curve is the linear spring", abs(line["joints"]["S"][0]["end"] - same["joints"]["S"][0]["end"])
      < 2e-3 * sag, (line["joints"]["S"][0]["end"], same["joints"]["S"][0]["end"]))
got = run(SLIDE, {"S": {"curve": [[-20, -3.0], [-5, -0.5], [0, 0]], "damping": 0.008}}, 1.0)
near("bilinear: rests where the curve carries the weight", -got["joints"]["S"][0]["end"],
     5 + 15 * (w - 0.5) / 2.5, 1e-6)
check("  ...and leaving the curve is said", any("outside its curve" in n for n in run(
    SLIDE, {"S": {"curve": [[-5, -0.5], [0, 0]]}}, 0.1)["spring_notes"]))

section("where it settles, without the engine")
got = S.settle(lambda x: (50 * x[0] ** 2 + x[0], [100 * x[0] + 1]), [3.0], [(None, None)])
check("a bowl", got["found"] and got["stable"] and abs(got["x"][0] + 0.01) < 1e-9, got)
got = S.settle(lambda x: (-math.cos(x[0]), [math.sin(x[0])]), [math.pi], [(None, None)])
check("started on a crest it goes down", got["found"] and abs(math.cos(got["x"][0]) - 1) < 1e-9, got)
got = S.settle(lambda x: (x[0], [1.0]), [0.0], [(None, None)])
check("nothing holds it: said", not got["found"] and "runs away" in got["why"], got)
got = S.settle(lambda x: (x[0], [1.0]), [0.0], [(-5.0, None)])
check("  ...with a stop it rests on it", got["found"] and got["x"][0] == -5.0, got)

section("what is not a spring")
joints = {"S": joint("S", "Bob", "Frame"), "C": joint("C", "x", "y", "cylindrical"),
          "R": joint("R", "x", "y", "rigid")}
for raw, words in (({"Q": {"stiffness": 1}}, "not a joint"), ({"C": {"stiffness": 1}}, "C:turn"),
                   ({"R": {"stiffness": 1}}, "rigid"), ({"S": {"spring": 1}}, "no field"),
                   ({"S": {"free_at": 1}}, "no spring"), ({"S": {"stiffness": -1}}, "0 or more"),
                   ({"S": {"stiffness": 1, "curve": [[0, 0], [1, 1]]}}, "not both"),
                   ({"S": {"stop_low": 2, "stop_high": 1}}, "below"),
                   ({"S": {"curve": [[1, 0], [0, 1]]}}, "rise")):
    try:
        said = str(S.read(raw, joints, lambda s, w: None))
    except ValueError as exc:
        said = str(exc)
    check(f"refused in words: {words}", words in said, said)

raise SystemExit(report(min_checks=46))
