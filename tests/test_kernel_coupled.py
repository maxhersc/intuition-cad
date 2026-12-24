"""`simulate("coupled")` on the real kernel (docs/sim/coupled.md): each link against something
worked out by hand, or against the single query it must agree with.

    a lone block in still air of a stated h: T = air + P/hA (1 - exp(-t hA / mc))
    a joint turned by a constant load from outside: q = load t^2 / 2 I
    ...by one that opposes its speed: w = w0 exp(-c t / I)
    a board in a `flow`: settled, it is as hot as `flow` alone finds it
    a stress on `heat.field`: `stress`'s own steady thermal answer

SKIPS without a kernel; its dynamics half also without mujoco."""
import math
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: test input"


def ask(query="coupled", **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def end(m, name, which="end"):
    return ((m.get("signals") or {}).get(name) or {}).get(which, float("nan"))


BLOCK = """
add_body('Block', Part.makeBox(20, 20, 20))
add_body('Other', Part.makeBox(20, 20, 20, V(50, 0, 0)))
"""
K_CP = {"k_w_mk": 400, "cp_j_kgk": 385, "density_g_cm3": 8.96, "source": SRC}
AREA, MC = 2.4e-3, 8e-6 * 8960 * 385            # m2, J/K

section("a block, watts and a film, by hand")
fresh()
ok(BLOCK)
m = ask(duration_s=600, step_s=6, heat={**K_CP, "bodies": ["Block"], "start_c": 20, "mesh_mm": 10,
        "heat": [{"body": "Block", "heat_w": "=power"}],
        "convection": [{"faces": "faces()", "h_w_m2k": "=20 + 0*t", "ambient_c": 20}]},
        signals={"power": "=3"})
tau = MC / (20 * AREA)
want = 20 + 3 / (20 * AREA) * (1 - math.exp(-600 / tau))
check("the exponential, to 0.1 %", abs(end(m, "heat.Block") - want) < 1e-3 * (want - 20),
      (end(m, "heat.Block"), want, m["summary"]))
check("the heat balances, and half the step agrees", m.get("heat_balance", {}).get("closes") is True
      and m["step_check"]["ran"] and m["step_check"]["close"], m.get("step_check"))
check("a figure with no source is named an estimate, one with a source is not",
      "heat.k_w_mk" not in m["estimates"], m["estimates"])

section("states: a battery that empties as fast as it is asked to")
m = ask(duration_s=10, step_s=0.05, states={"charge": {"start": 1, "rate": "=-0.5*charge", "min": 0}},
        limits=[{"of": "charge", "min": 0.5}])
check("exp(-t/2), to the first order of the step", abs(end(m, "charge") - math.exp(-5)) < 2e-3,
      end(m, "charge"))
check("the limit is broken at 2 ln 2 s", m["ok"] is False
      and abs(m["limits"][0]["passed_at_s"] - 2 * math.log(2)) < 0.06, m["limits"])
m = ask(duration_s=10, step_s=5, states={"charge": {"start": 1, "rate": "=-0.5*charge"}})
check("too coarse a step says so", any("TOO COARSE" in w for w in m["warnings"]), m["warnings"])

section("feedback: heat turns itself down as it warms, and a thermostat")
m = ask(duration_s=4000, step_s=10, heat={**K_CP, "bodies": ["Block"], "start_c": 20, "mesh_mm": 10,
        "heat": [{"body": "Block", "heat_w": "=max(0, 0.1*(80 - heat.Block.mean))"}],
        "convection": [{"faces": "faces()", "h_w_m2k": 20, "h_source": SRC, "ambient_c": 20}]})
want = (0.1 * 80 + 20 * AREA * 20) / (0.1 + 20 * AREA)
check("it settles where 0.1 (80 - T) = hA (T - 20)", abs(end(m, "heat.Block") - want) < 0.05,
      (end(m, "heat.Block"), want))
m = ask(duration_s=6000, step_s=10, heat={**K_CP, "bodies": ["Block"], "start_c": 20, "mesh_mm": 10,
        "heat": [{"body": "Block", "heat_w": 5}],
        "convection": [{"faces": "faces()", "h_w_m2k": "=20 + 100*fan", "ambient_c": 20}]},
        signals={"fan": "=hyst(heat.Block, 70, 50)"})
late = [v for t, v in m["signals"]["heat.Block"]["history"] if t > 3000]
check("a thermostat keeps it between its two temperatures", 48 < min(late) and max(late) < 72
      and end(m, "fan", "max") == 1 and end(m, "fan", "min") == 0, late)

section("what cannot be: said")
for words, args in (
        ("last(", {"signals": {"a": "=b", "b": "=a"}, "states": {"s": {"start": 0, "rate": 1}}}),
        ("names are", {"states": {"s": {"start": 0, "rate": "=nothing"}}}),
        ("nothing here changes", {"signals": {"a": "=1"}}),
        ("is not a joint", {"joints": {"Elbow": 1}}),
        ("a word of the formulas", {"signals": {"heat": "=1"}, "states": {"s": {"start": 0, "rate": 1}}}),
        ("runs.x.query is one of", {"runs": {"x": {"query": "motion"}},
                                    "states": {"s": {"start": 0, "rate": 1}}}),
        ("no 'nope' in its answer", {"runs": {"x": {"query": "mass"}},
                                     "states": {"s": {"start": 0, "rate": "=x.nope"}}})):
    m = ask(duration_s=1, **args)
    check(f"{words!r}", m["measured"] is False and words in m["summary"], m["summary"][:300])

FLAP = """
add_body('Board', Part.makeBox(40, 40, 6, V(60, -20, 0)))
add_body('Second', Part.makeBox(40, 40, 6, V(120, -20, 0)))
add_body('Flap', Part.makeBox(30, 40, 3, V(0, -20, 30)))
ops.set_material('aluminum')
ops.make_component(component_name='BoardPart', body_names='Board,Second', grounded='yes')
ops.make_component(component_name='FlapPart', body_names='Flap')
ops.joint(joint_name='Hinge', component_one='FlapPart', component_two='BoardPart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=31.5, axis='y')
ops.joint_limit(joint_name='Hinge', min_angle_deg=0, max_angle_deg=90)
"""


def air(angle, flow):
    return {"bodies": ["Board", "Second", "Flap"], "inlet_c": 25, "k_w_mk": 200, "source": SRC,
            "domain": {"box": [[-30, -20, 0], [190, 20, 34]]}, "pose": {"Hinge": angle},
            "sides": {"min y": "symmetry", "max y": "symmetry"}, "openings": [{"side": "max x"}],
            "fans": [{"side": "min x", "flow_m3_h": flow}], "cell_mm": [4, 20, 2]}


section("a flap in a duct: the air, the boards behind it, and what turns the hinge")
fresh()
ok(FLAP)
alone = {}
for angle in (0, 60):
    alone[angle] = ask("flow", **air(angle, 10), heat=[{"body": "Board", "heat_w": 4},
                                                       {"body": "Second", "heat_w": 4}])
HEAT = {"bodies": ["Board", "Second"], "k_w_mk": 200, "cp_j_kgk": 900, "density_g_cm3": 2.7, "source": SRC,
        "heat": [{"body": "Board", "heat_w": 4}, {"body": "Second", "heat_w": 4}],
        "air": [{"run": "air"}], "start_c": 25, "mesh_mm": 8}
for angle in (60, 0):
    m = ask(duration_s=9000, step_s=90, joints={"Hinge": angle}, heat=HEAT, check=False,
            runs={"air": {"query": "flow", "args": air("=joint.Hinge", 10)}})
    for body in ("Board", "Second"):
        got = next(r for r in alone[angle].get("bodies", []) if r["body"] == body)["max_temp_c"]
        check(f"at {angle} deg, settled, {body} is as hot as `flow` alone has it, to 4 % of its rise",
              abs(end(m, f"heat.{body}") - got) < 0.04 * (got - 25), (end(m, f"heat.{body}"), got))
check("the second board stands in the first one's warm air",
      end(m, "heat.Second") > end(m, "heat.Board") + 1, (end(m, "heat.Second"), end(m, "heat.Board")))
turn = alone[60]["joints"][0]
force = next(r for r in alone[60]["bodies"] if r["body"] == "Flap")["force_n"]
check("the wind pushes the hanging flap along and swings it up", force[0] > 0 and turn["load"] < 0
      and 0.005 < -turn["load"] / force[0] < 0.02, (force, turn))

m = ask(duration_s=900, step_s=15, heat=HEAT, joints={"Hinge": {
    "target": "=60 - 60*hyst(heat.Second, 60, 45)", "speed": 0.5, "speed_source": SRC}},
    runs={"air": {"query": "flow", "args": air("=joint.Hinge", 10), "grid": {"pose.Hinge": [0, 60]}}},
    signals={"hinge": "=air.joints.Hinge.load"}, limits=[{"of": "heat.Second", "max": 300}])
row = m.get("runs", {}).get("air", {})
check("the servo opens the flap once the board is hot, at its own speed", end(m, "joint.Hinge", "start") == 60
      and end(m, "joint.Hinge", "min") == 0, m["summary"])
check("what the air does to the hinge follows it", abs(end(m, "hinge", "min") - turn["load"])
      < 1e-3 * abs(turn["load"]) and abs(end(m, "hinge", "max")) < 0.2 * abs(turn["load"]), m["signals"].get("hinge"))
check("the grid is solved at its nodes, checked between them, and its error said",
      row.get("solved") == 3 and row["between_nodes"]["worst"] > 0, row.get("between_nodes"))

section("the heat as it stands, into the stress")
args = {"body": "Board", "fixed": ['faces(at="min x")'], "E_gpa": 70, "poisson": 0.33, "source": SRC,
        "mesh_mm": 8}
cold = {"temperatures": [{"faces": 'faces(at="max x")', "temp_c": 30}]}
m = ask(duration_s=300, step_s=3, check=False, heat={**{k: HEAT[k] for k in (
    "k_w_mk", "cp_j_kgk", "density_g_cm3", "source", "mesh_mm")}, "bodies": ["Board"], "start_c": 30, **cold,
    "heat": [{"faces": 'faces(at="min x")', "heat_w": 100}]},
    runs={"s": {"query": "stress", "at": [3, "end"], "report": "max_displacement_mm", "args": {
        **args, "thermal": {"k_w_mk": 200, "expansion_per_k": 23e-6, "reference_c": 30, "source": SRC,
                            "field": "=heat.field"}}}})
own = ask("stress", **args, thermal={"k_w_mk": 200, "expansion_per_k": 23e-6, "reference_c": 30, "source": SRC,
                                     **cold, "heat": [{"faces": 'faces(at="min x")', "heat_w": 100}]})
rows = m.get("runs", {}).get("s", {}).get("at", [])
check("settled, it is `stress`'s own thermal answer, to 0.5 %", len(rows) == 2 and abs(
    rows[1]["report"]["max_displacement_mm"] / own["max_displacement_mm"] - 1) < 5e-3,
    (rows, own.get("max_displacement_mm")))
check("3 s in, less", len(rows) == 2 and rows[0]["report"]["max_displacement_mm"]
      < 0.8 * rows[1]["report"]["max_displacement_mm"], rows)

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed: the dynamics half")
    report()

WHEEL = """
add_body('Base', Part.makeBox(40, 40, 10, V(-20, -20, -20)))
add_body('Arm', Part.makeBox(100, 10, 10, V(-50, -5, 0)))
ops.set_material('steel')
ops.make_component(component_name='BasePart', body_names='Base', grounded='yes')
ops.make_component(component_name='ArmPart', body_names='Arm')
ops.joint(joint_name='Spin', component_one='ArmPart', component_two='BasePart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='z')
"""
INERTIA = 0.0785 * (0.1 ** 2 + 0.01 ** 2) / 12          # kg m2 about its middle

section("the dynamics engine in step: loads from outside")
fresh()
ok(WHEEL)
m = ask(duration_s=0.5, step_s=0.01, motion={"base": "fixed", "loads": {"Spin": 1e-3}})
want = math.degrees(1e-3 * 0.25 / 2 / INERTIA)
check("a constant one: load t^2 / 2 I, to 0.5 %", abs(end(m, "joint.Spin") / want - 1) < 5e-3,
      (end(m, "joint.Spin"), want, m["summary"][:400]))
check("its work is in the energy balance", (m.get("motion", {}).get("energy") or {}).get("drift_fraction", 1)
      < 0.01, m.get("motion", {}).get("energy"))
c = 2e-4
m = ask(duration_s=1, step_s=0.002, watch=["joint.Spin.speed"], motion={
    "base": "fixed", "drive": {"Spin": {"torque": "=0.01 if t < 0.0999 else 0", "source": SRC}},
    "loads": {"Spin": f"=-{c}*joint.Spin.speed*pi/180"}})
w0 = 0.01 / c * (1 - math.exp(-c * 0.1 / INERTIA))
want = math.degrees(w0 * math.exp(-c * 0.9 / INERTIA))
check("one that opposes its speed: the exponential, to 1 %", abs(end(m, "joint.Spin.speed") / want - 1) < 0.01,
      (end(m, "joint.Spin.speed"), want))

section("the person's controller reads a temperature, drives a motor and a fan")
folder = Path(tempfile.mkdtemp(prefix="athena-coupled-"))
(folder / "c.py").write_text('''RATE_HZ = 100
def step(t, sensors, state):
    return {"motor": {"duty": 0.5}, "fan": {"value": 1.0 if sensors["hot"] > 20.5 else 0.0}}
''')
MOTOR = {"stall_torque_nm": 0.05, "no_load_speed_rpm": 300, "voltage_v": 12, "stall_current_a": 2,
         "no_load_current_a": 0, "source": SRC}
m = ask(duration_s=2, step_s=0.02, motion={"base": "fixed", "controller": {
    "file": "c.py", "path": str(folder / "c.py"),
    "sensors": {"hot": {"kind": "signal", "of": "=heat.Base"}},
    "actuators": {"motor": {"kind": "dc", "joint": "Spin", "motor": MOTOR}}, "outputs": {"fan": 0}}},
    heat={"bodies": ["Base"], "k_w_mk": 50, "cp_j_kgk": 1, "density_g_cm3": 7.85, "source": SRC,
          "start_c": 20, "mesh_mm": 10, "heat": [{"body": "Base", "heat_w": "=motion.motor.heat_w"}],
          "convection": [{"faces": "faces()", "h_w_m2k": "=500*output.fan", "ambient_c": 20}]},
    watch=["motion.motor.heat_w", "output.fan"])
heat = (m.get("signals", {}).get("motion.motor.heat_w") or {})
late = INERTIA * 10 * math.pi / 0.05                   # s, how fast it runs up
want = 6 * late / 0.04 * (1 - math.exp(-0.04 / late))
check("the motor's I^2 R, 6 W at its half-duty stall, over the first step as it runs up: to 3 %",
      abs((heat.get("max") or 0) / want - 1) < 0.03 and heat["end"] < 0.1 * heat["max"], (heat.get("max"), want, heat.get("end"), m["summary"][:500]))
check("it warms the base, and the controller turns the fan on at 20.5 C", end(m, "heat.Base", "max") > 20.5
      and end(m, "output.fan", "max") == 1 and end(m, "output.fan", "start") == 0,
      (end(m, "heat.Base", "max"), end(m, "output.fan", "max")))
import llm  # noqa: E402
got = llm._project_args("coupled", {"motion": {"controller": {"file": str(folder / "c.py")}},
                                    "runs": {"d": {"query": "drive", "args": {"motors": {"Spin": "electrical:M9"}}}}})
check("what each query takes from the project alone, it takes inside `coupled`",
      got["motion"]["controller"]["path"] == str((folder / "c.py").resolve())
      and got["runs"]["d"]["args"]["motors"]["Spin"] != "electrical:M9", got)
m = ask("motion", duration_s=0.1, controller={"file": "c.py", "path": str(folder / "c.py"),
                                               "sensors": {"hot": {"kind": "signal"}}})
check("on its own, `motion` says a signal is for `coupled`", "coupled" in str(m.get("summary")), m)

report()
