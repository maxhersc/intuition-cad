"""The dynamics engine against answers known in closed form
(`kernel/athena_kernel/dyn_engine.py`, SIMULATION_DYNAMICS.md section 8).

No kernel: each model is an export written here by hand (parts with a mass,
a centre and an inertia, joints, links), so what is tested is the engine
alone. The kernel's own export is tested in `test_kernel_dyn_export`, and the
two together in `test_kernel_motion`.

Every expected number is worked here from the stated inputs, NOT read off the
answer. The tolerances are the measured series (`docs/sim/dynamics.md` lists
them), with room of about an order of magnitude, never a number chosen first:

    pendulum      a 100 g mass, its centre 100 mm from a pivot about +y, its
                  own inertia 10 g*mm^2: I = 10 + 100 x 100^2 g*mm^2,
                  T0 = 2 pi sqrt(I / (m g L)) = 0.634478 s;
                  at amplitude A the exact period is (2 / pi) K(sin(A/2)) T0,
                  K the complete elliptic integral of the first kind
    held          the same pendulum held level: m g L = 0.0980665 N*m
    gear          two wheels, J_A = J_B = 1000 g*mm^2 about their axles, linked
                  driven = r x driver; a torque tau on A turns it at
                  tau / (J_A + r^2 J_B), and B turns r times as far
    tipping       a 40 x 40 x 80 block standing on the table, in a frame
                  accelerating along x: it tips when a / g passes
                  (half-width) / (height of its centre) = 20 / 40 = 0.5

SKIPS when mujoco is not installed.
"""
import json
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

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "athena_dyn_engine", Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel" / "dyn_engine.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

G = 9.80665
TMP = Path(tempfile.mkdtemp(prefix="athena-dyn-engine-"))
os.chdir(TMP)        # MuJoCo writes MUJOCO_LOG.TXT where it runs


def ellipk(k):
    """K(k) by the arithmetic-geometric mean: pi / (2 AGM(1, sqrt(1 - k^2)))."""
    a, b = 1.0, math.sqrt(1 - k * k)
    for _ in range(60):
        a, b = (a + b) / 2, math.sqrt(a * b)
    return math.pi / (2 * a)


def part(name, mass=0.0, com=None, inertia=None, base=False, bodies=(), on_table=False):
    return {"name": name, "bodies": list(bodies), "mass_g": mass, "com_mm": com,
            "inertia_g_mm2": inertia, "base": base, "on_table": on_table}


def joint(name, moving, fixed, axis="y", origin=(0, 0, 0), motion="revolute"):
    return {"name": name, "motion": motion, "moving": moving, "fixed": fixed,
            "axis": axis, "origin_mm": list(origin), "min": None, "max": None}


def model(parts, joints, links=(), bodies=None):
    return {"folder": str(TMP), "bodies": bodies or {}, "loose": [], "links": list(links),
            "parts": parts, "joints": joints}


def crossings(series, name):
    """Upward zero crossings of a joint's value about its centre of swing."""
    q, t = series["joints"][name]["value"], series["t_s"]
    mid = (max(q) + min(q)) / 2
    return [t[i - 1] + (t[i] - t[i - 1]) * (mid - q[i - 1]) / (q[i] - q[i - 1])
            for i in range(1, len(q)) if q[i - 1] < mid <= q[i]]


def period(answer, name):
    c = crossings(answer["series"], name)
    return (c[-1] - c[0]) / (len(c) - 1) if len(c) > 1 else None


M, L, IC = 100.0, 100.0, 10.0
I_P = IC + M * L * L                               # g*mm^2
T0 = 2 * math.pi * math.sqrt(I_P * 1e-9 / (M * 1e-3 * G * L * 1e-3))
PENDULUM = model([part("Frame", base=True),
                  part("Bob", M, [L, 0, 0], [[IC, 0, 0], [0, IC, 0], [0, 0, IC]])],
                 [joint("Pivot", "Bob", "Frame")])
# A positive turn about +y takes +x toward -z: the bob hangs at +90 deg.


DT = 0.0002      # motion.DT_S, the default step


def swing(amplitude, periods, dt=DT):
    run = {"dt_s": dt, "duration_s": periods * T0 * 1.2 if amplitude > 60 else periods * T0,
           "collisions": False, "start": {"Pivot": 90.0 - amplitude}}
    if amplitude > 60:
        run["duration_s"] = periods * T0 * (2 / math.pi) * ellipk(
            math.sin(math.radians(amplitude) / 2)) + 0.2
    return E.simulate(PENDULUM, run)


section("a pendulum: its period at small and large swings")
small = swing(2.0, 20)
t_small = period(small, "Pivot")
exact_2 = (2 / math.pi) * ellipk(math.sin(math.radians(2.0) / 2)) * T0
print(f"   T0 = {T0:.6f} s; 2 deg: measured {t_small:.6f}, exact {exact_2:.6f}")
check("at 2 deg the period is the exact one to 2e-5", t_small and
      abs(t_small - exact_2) / exact_2 < 2e-5, f"{t_small} vs {exact_2}")
check("  ...and the small-angle 2 pi sqrt(I / m g L) to 1e-4 (2 deg is not zero)",
      t_small and abs(t_small - T0) / T0 < 1e-4, f"{t_small} vs {T0}")
for amp in (90.0, 170.0):
    big = swing(amp, 4)
    tb = period(big, "Pivot")
    exact = (2 / math.pi) * ellipk(math.sin(math.radians(amp) / 2)) * T0
    print(f"   {amp:g} deg: measured {tb:.6f}, exact {exact:.6f}")
    check(f"at {amp:g} deg the period is the elliptic integral's to 2e-5",
          tb and abs(tb - exact) / exact < 2e-5, f"{tb} vs {exact}")
    # measured at 0.2 ms: within 2.6e-5 deg (90) and 5e-6 deg (170)
    check(f"  ...and it swings to {90 + amp:g} deg and back to {90 - amp:g} (within 1e-3 deg)",
          abs(big["joints"]["Pivot"][0]["max"] - (90 + amp)) < 1e-3
          and abs(big["joints"]["Pivot"][0]["min"] - (90 - amp)) < 1e-3,
          str(big["joints"]["Pivot"][0]))

section("energy over 100 periods at the default step")
long = E.simulate(PENDULUM, {"dt_s": DT, "duration_s": 100 * T0, "collisions": False,
                             "start": {"Pivot": 60.0}, "time_limit_s": 100})
drift = long["energy"]["drift_fraction"]
print(f"   100 periods, 30 deg, dt 0.2 ms: drift {drift:.3e} of the peak kinetic energy, "
      f"{long['wall_s']} s")
check("the energy drifts under 0.1 % over 100 periods (semi-implicit Euler, 0.2 ms)",
      long["ok"] and drift is not None and drift < 1e-3, str(long["energy"]))
check("  ...no work is done on a free pendulum", abs(long["energy"]["work_j"]) < 1e-9,
      str(long["energy"]["work_j"]))
check("  ...and the run is not cut short", long["steps"] == long["steps_wanted"])

section("a held pendulum takes m g L")
held = E.simulate(PENDULUM, {"dt_s": DT, "duration_s": 0.5, "collisions": False,
                             "drives": {"Pivot": {"kind": "hold"}}})
row = held["joints"]["Pivot"][0]
mgl = M * 1e-3 * G * L * 1e-3
print(f"   held level: load {row['load_end']:.9f} N*m (m g L = {mgl:.9f}), "
      f"drive {row['drive_end']:.9f}")
check("held level, the joint holds m g L (statics' sign: the load on it)",
      abs(row["load_end"] - mgl) / mgl < 1e-4, f"{row['load_end']} vs {mgl}")
check("  ...and the hold supplies it, opposite", abs(row["drive_end"] + mgl) / mgl < 1e-4,
      str(row.get("drive_end")))
check("  ...and it barely moves (a soft constraint sags, by under 0.01 deg)",
      abs(row["end"]) < 0.01 and abs(row["min"]) < 0.01, str(row))
check("  ...and its pin carries the weight across the axis",
      abs(row["carried_end"]["force_across_n"] - M * 1e-3 * G) < 1e-4 * M * 1e-3 * G,
      str(row["carried_end"]))

section("a gear link: reflected inertia, and a 9:1 train turns nine to one")
J = 1000.0
WHEEL = [[J / 2, 0, 0], [0, J / 2, 0], [0, 0, J]]


def gear(ratio, tau=1e-3, t=1.0):
    ex = model([part("Frame", base=True), part("A", 50, [0, 0, 0], WHEEL),
                part("B", 50, [50, 0, 0], WHEEL)],
               [joint("JA", "A", "Frame", "z"), joint("JB", "B", "Frame", "z", (50, 0, 0))],
               [{"name": "mesh", "driver": "JA", "driven": "JB", "ratio": ratio}])
    return E.simulate(ex, {"dt_s": DT, "duration_s": t, "collisions": False,
                           "drives": {"JA": {"kind": "torque", "points": [[0, tau], [t, tau]]}}})


for r in (1 / 9, -9.0):
    got = gear(r)
    qa = got["joints"]["JA"][0]["end"]
    qb = got["joints"]["JB"][0]["end"]
    alpha = 1e-3 / ((J + r * r * J) * 1e-9)        # rad/s2
    want = math.degrees(0.5 * alpha * 1.0 ** 2)
    print(f"   ratio {r:g}: A turned {qa:.6f} deg (expected {want:.6f}), B {qb:.6f}; "
          f"energy drift {got['energy']['drift_fraction']:.2e}")
    # measured at 0.2 ms (semi-implicit Euler, a soft coupling): 2.0e-4 at 1/9 and
    # at -9 (RK4 gave 7.5e-8 and 6.1e-6, but is wrong with constraints in motion)
    check(f"ratio {r:g}: A accelerates at tau / (J_A + r^2 J_B), to 1e-3",
          abs(qa - want) / want < 1e-3, f"{qa} vs {want}")
    check(f"  ...and B turns {r:g} times as far, to 1e-4", abs(qb - r * qa) / abs(r * qa) < 1e-4,
          f"{qb} vs {r * qa}")
    check("  ...and the work of the torque went into motion (drift under 1e-3)",
          got["energy"]["drift_fraction"] < 1e-3, str(got["energy"]))

section("loads in motion: an arm raised along a path, against the closed form")
# Link1: 50 g at 50 mm from the shoulder (0, 0, 0), about +y; Link2: 100 g at
# 180 mm, its own inertia 10 g*mm^2, on an elbow at 100 mm, HELD. The shoulder
# follows a minimum-jerk path 0 -> -60 deg in 0.5 s (a negative turn raises).
# With the elbow held, Link2 turns rigidly about the shoulder: raised by phi
# with angular acceleration alpha (both from the path), the elbow holds
#     m2 (d2 - 0.1) (g cos phi + alpha d2) + I2 alpha
# (the centripetal force runs along the arm and has no lever about the elbow).
# Until 2026-12-04 the default integrator was RK4, which with soft constraints
# gave 2.4x this at 1 ms and 8.8x at 0.2 ms: the check is at three steps.
ARM2 = model([part("Frame", base=True),
              part("L1", 50, [50, 0, 0], [[10, 0, 0], [0, 10, 0], [0, 0, 10]]),
              part("L2", 100, [180, 0, 0], [[10, 0, 0], [0, 10, 0], [0, 0, 10]])],
             [joint("Shoulder", "L1", "Frame"), joint("Elbow", "L2", "L1", origin=(100, 0, 0))])
PATH = [[0, 0], [0.5, -60]]


def elbow_closed(t):
    q, _, qdd = E._min_jerk(PATH, t)
    phi, alpha = math.radians(-q), math.radians(-qdd)
    return 0.1 * (0.18 - 0.1) * (G * math.cos(phi) + alpha * 0.18) + 10e-9 * alpha


for dt in (0.0005, 0.0002, 0.0001):
    got = E.simulate(ARM2, {"dt_s": dt, "duration_s": 0.6, "collisions": False,
                            "drives": {"Shoulder": {"kind": "path", "points": PATH},
                                       "Elbow": {"kind": "hold"}}})
    s = got["series"]
    errs = []
    for t_want in (0.05, 0.106, 0.25, 0.4):
        k = min(range(len(s["t_s"])), key=lambda i: abs(s["t_s"][i] - t_want))
        want = elbow_closed(s["t_s"][k])
        errs.append(abs(s["joints"]["Elbow"]["load"][k] - want))
    peak = got["joints"]["Elbow"][0]["load_peak"]
    print(f"   dt {dt:g}: worst error {max(errs):.2e} N*m over 4 instants; peak "
          f"{peak:.6f} (closed form {elbow_closed(0.1057):.6f} at peak acceleration)")
    check(f"dt {dt:g}: the elbow's load in motion is the closed form's to 2e-3 N*m "
          f"(1.8 % of its 0.113 peak)", max(errs) < 2e-3, str(errs))

section("a servo: its sag, its torque limit, and a gain too stiff for the step")
# The level pendulum held by a servo at 0 with kp = 0.1 N*m/deg: it sags until
# kp e = m g L cos(e), e = 0.98052 deg (solved here); limited to 0.05 N*m,
# under the 0.0981 it needs, it cannot hold and falls to hang at 90 deg.
e = 0.0
for _ in range(50):
    e = mgl * math.cos(math.radians(e)) / 0.1
sv = E.simulate(PENDULUM, {"dt_s": DT, "duration_s": 3.0, "collisions": False,
                           "drives": {"Pivot": {"kind": "servo", "target": 0.0,
                                                "kp": 0.1, "kd": 0.01}}})
r = sv["joints"]["Pivot"][0]
print(f"   servo kp 0.1: sags to {r['end']:.5f} deg (solved {e:.5f}), gives {r['drive_end']:.6f} N*m")
check("a servo holding the level pendulum sags to kp e = m g L cos e (to 1e-3 deg)",
      abs(r["end"] - e) < 1e-3, f"{r['end']} vs {e}")
check("  ...and gives m g L cos e (the drive's sign is opposite to the load's)",
      abs(abs(r["drive_end"]) - mgl * math.cos(math.radians(e))) < 1e-5,
      str(r.get("drive_end")))
weak = E.simulate(PENDULUM, {"dt_s": DT, "duration_s": 6.0, "collisions": False,
                             "damping": {"Pivot": 2e-4},
                             "drives": {"Pivot": {"kind": "servo", "target": 0.0, "kp": 0.1,
                                                  "kd": 0.01, "max": 0.05}}})
w = weak["joints"]["Pivot"][0]
print(f"   limited to 0.05 N*m: ends at {w['end']:.3f} deg, gave at most {abs(w['drive_peak']):.6f}")
q_lim = math.degrees(math.acos(0.05 / mgl))
check(f"limited to 0.05 N*m it cannot hold level: it settles where m g L cos q = 0.05, "
      f"q = {q_lim:.3f} deg (to 0.05 deg)",
      abs(w["end"] - q_lim) < 0.05 and abs(w["drive_peak"]) <= 0.05 + 1e-9, f"{w['end']} vs {q_lim}")
# A gain of 1e3 N*m/deg on this light arm at 5 ms is far too stiff: MuJoCo
# finds an acceleration that is not finite, resets the model and carries on.
# The engine reads MuJoCo's own warning and stops there.
bad = E.simulate(ARM2, {"dt_s": 0.005, "duration_s": 1.0, "collisions": False,
                        "drives": {"Shoulder": {"kind": "servo", "target": -60,
                                                "kp": 1e3, "kd": 0}}})
print(f"   kp 1e3 at 5 ms: ok {bad['ok']}: {bad['cut_short']}")
check("an unstable run is cut short with the reason, and not ok",
      bad["ok"] is False and "unstable" in (bad["cut_short"] or "")
      and bad["duration_s"] < 1.0, str((bad["ok"], bad["cut_short"], bad["duration_s"])))

section("a block in an accelerating frame tips at a / g = half-width / height")


def box_mesh(path, x0, y0, z0, x1, y1, z1):
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    flat = [c for p in v for c in p]
    faces = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1,
             2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    path.write_text(json.dumps({"v": flat, "f": faces}))
    return str(path)


W, H, Dp = 40.0, 80.0, 40.0
m_b = W * Dp * H * 1.24e-3
I_b = [[m_b * (Dp ** 2 + H ** 2) / 12, 0, 0], [0, m_b * (W ** 2 + H ** 2) / 12, 0],
       [0, 0, m_b * (W ** 2 + Dp ** 2) / 12]]
mesh = box_mesh(TMP / "block.json", -W / 2, -Dp / 2, 0, W / 2, Dp / 2, H)
BLOCK = model([part("Block", m_b, [0, 0, H / 2], I_b, base=True, bodies=["B"], on_table=True)],
              [], bodies={"B": {"part": "Block", "mesh": mesh, "volume_mm3": W * Dp * H}})


def tips(a_over_g):
    got = E.simulate(BLOCK, {"dt_s": 0.0005, "duration_s": 1.0, "table_friction": 1.5,
                             "frame_acceleration_mps2": [a_over_g * G, 0, 0]})
    return got["bases"]["Block"], got


rest, got0 = tips(0.0)
check("at rest the block stays on the table", rest["lifts_off"] is False
      and rest["tilt_peak_deg"] < 0.01, str(rest))
check("  ...on four support points", rest["support_points"] == 4, str(rest))
check("  ...and the table carries its weight",
      abs(rest["vertical_max_n"] - m_b * 1e-3 * G) / (m_b * 1e-3 * G) < 0.05, str(rest))
lo, hi = 0.40, 0.60
check("at a / g = 0.40 it does not tip", tips(lo)[0]["lifts_off"] is False)
check("at a / g = 0.60 it tips", tips(hi)[0]["lifts_off"] is True)
for _ in range(7):
    mid = (lo + hi) / 2
    if tips(mid)[0]["lifts_off"]:
        hi = mid
    else:
        lo = mid
print(f"   tips between a / g = {lo:.4f} and {hi:.4f} (half-width / height 0.5)")
check("it tips within 0.01 of a / g = 0.5 (a step load, so a little early)",
      0.49 <= lo and hi <= 0.51, f"{lo}..{hi}")

raise SystemExit(report(min_checks=30))
