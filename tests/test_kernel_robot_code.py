"""A robot's own programs and its sensors on the real kernel (docs/sim/robot_code.md), through the
harness as a call goes: `llm._project_args`, the kernel's `motion` and `coupled`, the engine.

    the arm     `_arm_fixture`'s: a package of the project holds the Shoulder with the law
                `controllers/pd.py` has as step(), so the two runs are the same
    coupled     the same block warmed by a motor's I^2 R as `test_kernel_coupled`'s, its fan turned
                on by a program that reads a late, coarse thermometer
    read-only   `simulate` and `study` start no program; `run_code` does

SKIPS without a kernel or mujoco."""
import json
import os
import shutil
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import controller_settings  # noqa: E402
import llm  # noqa: E402

PROJECT = Path(tempfile.mkdtemp(prefix="athena-robot-project-")).resolve()
controller_settings.project_folder = lambda: str(PROJECT)
SRC = "brief: test input"


def write(path, text):
    (PROJECT / path).parent.mkdir(parents=True, exist_ok=True)
    (PROJECT / path).write_text(text)


def ask(query, **args):
    reply = K.request("measure", query=query, args=llm._project_args(query, args), timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def series(answer):
    with open(answer["series_path"], encoding="utf-8") as fh:
        return json.load(fh)


section("a package of the project drives the arm")
write("controllers/pd.py", "RATE_HZ = 500\ndef step(t, s, state):\n"
      "    return {'shoulder': {'torque': -0.05 * s['enc'] - 0.005 * s['tach']}}\n")
write("robot/__init__.py", "")
write("robot/law.py", "def torque(q, w):\n    return -0.05 * q - 0.005 * w\n")
write("robot/__main__.py", """import time
import intuition_sim as sim
from robot.law import torque

while True:
    sim.write("shoulder", torque=torque(sim.read("enc"), sim.read("tach")))
    sim.log("up", sim.read("acc")[2])
    time.sleep(0.002)
""")
fresh()
ok(ARM)
WIRED = {"sensors": {"enc": {"kind": "encoder", "joint": "Shoulder"},
                     "tach": {"kind": "tachometer", "joint": "Shoulder"},
                     "acc": {"kind": "accelerometer", "body": "Link1", "at": [50, 0, 25]}},
         "actuators": {"shoulder": {"kind": "torque", "joint": "Shoulder"}}}
RUN = dict(drive={"Elbow": "hold"}, duration_s=0.4, base="fixed", collisions=False)
one = ask("motion", controller={"file": "controllers/pd.py", **WIRED}, **RUN)
many = ask("motion", controller={"programs": {"main": "python -m robot"}, **WIRED}, **RUN)
check("both runs answer", one["measured"] and many["measured"], one["summary"] + many["summary"])
a, b = (series(m)["joints"]["Shoulder"]["value"] for m in (one, many))
worst = max(abs(x - y) for x, y in zip(a, b))
print(f"   Shoulder over 0.4 s: worst difference {worst:.3g} deg of {max(map(abs, a)):.3g}")
check("the same motion as the step() file, at every sample", len(a) == len(b) and worst == 0, worst)
check("the summary names the program, its turns and its Python",
      "program main (python -m robot): 200 turns" in many["summary"], many["summary"])
check("the answer has each program, the clock and what was not held",
      many["controller"]["programs"]["main"]["folder"] == str(PROJECT)
      and many["controller"]["clock"] == "held" and many["controller"]["not_held"] == [], many["controller"])
check("  ...and which Python, and why", any("no .venv" in x for x in many["assumptions"]), many["assumptions"])
up = series(many)["controller"]["logs"]["up"][-1][1]
check("an accelerometer on a body of the design reads g once the arm is still (to 0.1 m/s2)",
      abs(up - 9.80665) < 0.1, up)
gone = ask("motion", controller={"programs": {"main": "python -m robot"}, **{
    **WIRED, "sensors": {"acc": {"kind": "gyro", "body": "Nope"}}}}, **RUN)
check("a sensor on a body that is not there names the bodies", "Link1" in gone["summary"], gone["summary"])
try:
    llm._project_args("motion", {"controller": {"programs": {"main": {"run": "python x.py", "folder": "nope"}}}})
    why = ""
except llm.PipelineError as exc:
    why = str(exc)
check("a folder that is not there is refused before the kernel is asked", "is not a folder" in why, why)

section("only `run_code` starts it")
for query, args in (("motion", {"controller": {"programs": {"main": "python -m robot"}}}),
                    ("coupled", {"motion": {"controller": {"programs": {"main": "python -m robot"}}}})):
    check(f"`llm.runs_code` knows a `{query}` with programs", llm.runs_code(query, args) is True)
    try:
        with llm.read_only_call():
            llm.measure(query, **args)
        why = ""
    except llm.PipelineError as exc:
        why = str(exc)
    check("  ...so a tool marked read-only refuses it and names `run_code`", "`run_code`" in why, why)

section("with other simulations: a late thermometer, a motor and a fan")
write("fan.py", """import time
import intuition_sim as sim
while True:
    sim.write("motor", duty=0.5)
    sim.write("fan", 1 if sim.read("hot") > 20.5 else 0)
    time.sleep(0.01)
""")
fresh()
ok("""
add_body('Base', Part.makeBox(40, 40, 10, V(-20, -20, -20)))
add_body('Arm', Part.makeBox(100, 10, 10, V(-50, -5, 0)))
ops.set_material('steel')
ops.make_component(component_name='BasePart', body_names='Base', grounded='yes')
ops.make_component(component_name='ArmPart', body_names='Arm')
ops.joint(joint_name='Spin', component_one='ArmPart', component_two='BasePart', motion='revolute',
          origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='z')
""")
MOTOR = {"stall_torque_nm": 0.05, "no_load_speed_rpm": 300, "voltage_v": 12, "stall_current_a": 2,
         "no_load_current_a": 0, "source": SRC}
m = ask("coupled", duration_s=2, step_s=0.02, motion={"base": "fixed", "controller": {
    "programs": {"main": "python fan.py"},
    "sensors": {"hot": {"kind": "temperature", "of": "=heat.Base", "delay_s": 0.05, "resolution": 0.1}},
    "actuators": {"motor": {"kind": "dc", "joint": "Spin", "motor": MOTOR}}, "outputs": {"fan": 0}}},
    heat={"bodies": ["Base"], "k_w_mk": 50, "cp_j_kgk": 1, "density_g_cm3": 7.85, "source": SRC,
          "start_c": 20, "mesh_mm": 10, "heat": [{"body": "Base", "heat_w": "=motion.motor.heat_w"}],
          "convection": [{"faces": "faces()", "h_w_m2k": "=500*output.fan", "ambient_c": 20}]},
    watch=["output.fan"])
fan = (m.get("signals") or {}).get("output.fan") or {}
check("a program reads the temperature and turns the fan on", fan.get("max") == 1 and fan.get("start") == 0,
      (fan, m["summary"][:800]))

section("the key an acceptance answer is kept by")
ctl = {"programs": {"main": "python -m robot"}}
before = controller_settings.code_signature(ctl, PROJECT)
check("it is the same for the same files", before == controller_settings.code_signature(ctl, PROJECT))
write("robot/law.py", "def torque(q, w):\n    return -0.06 * q - 0.005 * w\n")
check("  ...and another when any module changes", before != controller_settings.code_signature(ctl, PROJECT))

shutil.rmtree(PROJECT, ignore_errors=True)
raise SystemExit(report(min_checks=15))
