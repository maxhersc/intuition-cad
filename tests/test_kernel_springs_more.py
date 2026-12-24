"""Springs where `test_kernel_springs` does not have them, on the real kernel and engine, each against a
hand calculation (docs/sim/dynamics.md, "Springs"): under a base standing free on the table, between
points of two moving bodies, with a controller's actuator on the same joint, on both ways a
cylindrical joint moves, and on a closed loop of links; and `statics` under several stated forces.

SKIPS without a kernel or mujoco."""
import math
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"

from _harness import check, report, section  # noqa: E402

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

from _kernel_harness import K, fresh, ok  # noqa: E402

import controller_settings  # noqa: E402

G, SRC = 9.80665, "brief: test input"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        print("   the kernel said:", (reply["error"] or "?")[-400:])
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(label, got, want, tol):
    off = abs((got if got is not None else math.nan) / want - 1)
    print(f"   {label}: {got}, by hand {want:.9g}, off {off:.2e}")
    check(label, off < tol, (got, want))


def end(answer, joint):
    return next((j["end"] for j in answer.get("joints", []) if j["joint"] == joint), None)


def grams(**bodies):
    return {k: {"mass_g": v, "source": SRC} for k, v in bodies.items()}


def solve(f, a, b):
    for _ in range(100):
        c = (a + b) / 2
        a, b = (c, b) if f(a) * f(c) > 0 else (a, c)
    return a


section("a hull on four sprung legs, standing free on the table")
# each leg stands on the table, so only the hull is carried: it sinks M g / 4 k, and each leg
# moves up that far in the hull
fresh()
LEGS = [(i, x, y) for i, (x, y) in enumerate(((60, 40), (60, -40), (-60, 40), (-60, -40)))]
ok("add_body('Hull', Part.makeBox(80, 60, 20, V(-40, -30, 40)))\n"
   + "".join(f"add_body('Leg{i}', Part.makeCylinder(6, 15, V({x}, {y}, 0)))\n" for i, x, y in LEGS)
   + "ops.set_material('steel')\nops.make_component(component_name='HullPart', body_names='Hull', grounded='yes')\n"
   + "".join(f"ops.make_component(component_name='LegPart{i}', body_names='Leg{i}')\n"
             f"ops.joint(joint_name='S{i}', component_one='LegPart{i}', component_two='HullPart', motion='slider', "
             f"origin_x_mm={x}, origin_y_mm={y}, origin_z_mm=0, axis='z')\n" for i, x, y in LEGS))
MASS = grams(Hull=200, **{f"Leg{i}": 20 for i, _, _ in LEGS})
sag = 0.2 * G / (4 * 0.1)                                                     # mm
RUN = {"base": "table", "duration_s": 1.5, "collisions": False, "masses": MASS}
m = ask("motion", springs={f"S{i}": {"stiffness": 0.1, "damping": 0.002, "source": SRC} for i, _, _ in LEGS}, **RUN)
print("  ", str(m.get("summary"))[:300])
base = (m.get("bases") or {}).get("HullPart") or {}
near("the table holds up the whole machine at rest, legs and hull", (base.get("reaction_end_n") or [0, 0, None])[2], 0.28 * G, 1e-2)
check("...and it stays on it", base.get("lifts_off") is False and base.get("stands_on") == 4, base)
again = ask("motion", springs={f"S{i}": {"stiffness": 0.1, "damping": 0.002, "source": SRC} for i, _, _ in LEGS}, **{**RUN, "collisions": True})
near("with collisions tested it is the same", end(again, "S0"), end(m, "S0") or 1, 1e-3)
check("...and standing is not a collision", not [c for c in again.get("contacts") or [] if c.get("verdict") == "collision"], again.get("contacts"))
for i, _, _ in LEGS:
    near(f"leg {i}'s spring rests at M g / 4 k", end(m, f"S{i}"), sag, 1e-2)
m = ask("motion", springs={f"P{i}": {"between": [{"body": "Hull", "at": [x, y, 45]}, {"body": f"Leg{i}", "at": [x, y, 5]}],
                                     "stiffness": 0.1, "damping": 0.002, "source": SRC} for i, x, y in LEGS}, **RUN)
for i, _, _ in LEGS[:2]:
    near(f"the same with a spring between a point of the hull and one of leg {i}, both free to move", end(m, f"S{i}"), sag, 1e-2)
row = (m.get("springs") or [{}])[0]
near("...each pushing a quarter of the hull's weight", (row.get("at_end") or {}).get("total_n"), 0.2 * G / 4, 1e-2)

section("a controller's torque on a joint that is also sprung")
fresh()
ok("""
add_body('Frame', Part.makeBox(20, 20, 20, V(-30, -10, -10)))
add_body('Arm', Part.makeBox(100, 10, 10, V(0, -5, -5)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='ArmPart', body_names='Arm')
ops.joint(joint_name='Hinge', component_one='ArmPart', component_two='FramePart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='y')
""")
PROJECT = Path(tempfile.mkdtemp(prefix="sprung-controller-"))
(PROJECT / "controllers").mkdir()
(PROJECT / "controllers" / "push.py").write_text(
    "RATE_HZ = 500\ndef step(t, sensors, state):\n    return {'push': {'torque': -0.02}}\n")
KT, tau = 0.004, 0.1 * G * 0.05                                              # N m / deg, N m
SPRING = {"Hinge": {"stiffness": KT, "damping": 0.0002, "source": SRC}}
m = ask("motion", **controller_settings.for_call({
    "base": "fixed", "duration_s": 1.5, "collisions": False, "masses": grams(Arm=100), "springs": SPRING,
    "controller": {"file": "controllers/push.py", "actuators": {"push": {"kind": "torque", "joint": "Hinge"}}}}, folder=PROJECT))
near("k th = m g L cos th - 0.02", end(m, "Hinge"), solve(lambda th: KT * th - tau * math.cos(math.radians(th)) + 0.02, -10, 80), 2e-3)
near("`statics` with that torque's force at the arm's end agrees", ((ask(
    "statics", masses=grams(Arm=100), springs=SPRING, force=[{"n": [0, 0, 0.1], "source": SRC, "body": "Arm", "at": [60, 0, 0]},
                                                             {"n": [0, 0, 0.1], "source": SRC, "body": "Arm", "at": [80, 0, 0]}],
).get("settles") or {}).get("pose") or {}).get("Hinge"),
    solve(lambda th: KT * th - (tau - 0.1 * 0.06 - 0.1 * 0.08) * math.cos(math.radians(th)), -10, 80), 1e-5)
one, two = (ask("statics", masses=grams(Arm=100), force=f)["joints"][0]["load"] for f in (
    {"n": [0, 0, 0.2], "source": SRC, "body": "Arm", "at": [70, 0, 0]},
    [{"n": [0, 0, 0.1], "source": SRC, "body": "Arm", "at": [60, 0, 0]}, {"n": [0, 0, 0.1], "source": SRC, "body": "Arm", "at": [80, 0, 0]}]))
near("two stated forces load a joint as their sum does", two, one, 1e-9)

section("a cylindrical joint sprung both ways")
fresh()
ok("""
add_body('Post', Part.makeCylinder(5, 100, V(0, 0, 0)))
add_body('Ring', Part.makeCylinder(20, 10, V(0, 0, 50)).cut(Part.makeCylinder(5.2, 10, V(0, 0, 50))))
ops.set_material('steel')
ops.make_component(component_name='PostPart', body_names='Post', grounded='yes')
ops.make_component(component_name='RingPart', body_names='Ring')
ops.joint(joint_name='C', component_one='RingPart', component_two='PostPart', motion='cylindrical',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=50, axis='z')
""")
m = ask("motion", base="fixed", duration_s=2.0, collisions=False, masses=grams(Ring=100), springs={
    "C:slide": {"stiffness": 0.1, "damping": 0.004, "source": SRC},
    "C:turn": {"stiffness": 1e-4, "free_at": 25, "damping": 2e-6, "source": SRC}})
print("  ", str(m.get("summary"))[:500])
ways = {j.get("dof"): j["end"] for j in m.get("joints", [])}
near("its slide rests m g / k below", ways.get("C:slide"), -0.1 * G / 0.1, 5e-3)
near("...and it has turned to where the other spring is free", ways.get("C:turn"), 25, 5e-3)

section("a spring on a closed loop: a parallelogram of links")
# two cranks of 80 mm and an upright bar between their ends: at angle th each crank's middle is 40 cos th
# and the bar 80 cos th out, so k th = g cos th (2 m 0.04 + M 0.08)
fresh()
ok("""
add_body('Wall', Part.makeBox(10, 10, 80, V(-15, -5, 30)))
add_body('Low', Part.makeBox(80, 6, 6, V(0, -3, 47)))
add_body('High', Part.makeBox(80, 6, 6, V(0, -3, 87)))
add_body('Bar', Part.makeBox(6, 6, 40, V(77, 5, 50)))
ops.set_material('steel')
ops.make_component(component_name='WallPart', body_names='Wall', grounded='yes')
ops.make_component(component_name='LowPart', body_names='Low')
ops.make_component(component_name='HighPart', body_names='High')
ops.make_component(component_name='BarPart', body_names='Bar')
ops.joint(joint_name='A', component_one='LowPart', component_two='WallPart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=50, axis='y')
ops.joint(joint_name='B', component_one='HighPart', component_two='WallPart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=90, axis='y')
ops.joint(joint_name='P', component_one='BarPart', component_two='LowPart', motion='revolute',
          origin_x_mm=80, origin_y_mm=0, origin_z_mm=50, axis='y')
assembly.joint('Q', 'BarPart', 'HighPart', 'revolute', origin_x_mm=80, origin_y_mm=0, origin_z_mm=90, axis='y', loop=True)
""")
KL = 0.006
want = solve(lambda th: KL * th - G * math.cos(math.radians(th)) * (2 * 0.02 * 0.04 + 0.1 * 0.08), 0, 80)
m = ask("motion", base="fixed", duration_s=2.0, collisions=False, masses=grams(Low=20, High=20, Bar=100),
        springs={"A": {"stiffness": KL, "damping": 0.0003, "source": SRC}})
print("  ", str(m.get("summary"))[:300])
near("the sprung crank rests where the hand has it", end(m, "A"), want, 3e-3)
near("...and the other crank with it", end(m, "B"), want, 3e-3)

raise SystemExit(report(min_checks=18))
