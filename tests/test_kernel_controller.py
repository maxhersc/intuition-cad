"""`simulate("motion", controller=...)` on the real kernel and the real engine
(CONTROLLER_SIM.md steps 1 to 3; `kernel/athena_kernel/motion.py`,
`controller_inputs.py`, `dyn_control.py`, and the project side
`controller_settings.py`).

The two-link steel arm of `_arm_fixture.py` (Shoulder and Elbow about +y), with
the controller written into `controllers/` of a temporary project:

    step 1   a PD controller on the Shoulder at 1 / dt, the Elbow held: the
             same run as the existing `servo` drive with the same gains, because
             at that rate the controller reads the state the servo's actuator
             reads. On the hand-made pendulum (`test_dyn_engine`'s, no
             constraint) the two are equal to the last bit. Here the Elbow is
             HELD, by an equality MuJoCo's solver meets only to its tolerance,
             so the same torque computed in another order of arithmetic leaves
             the runs apart in the 6th digit: measured 1e-6 deg (one unit of the
             series' rounding), 2.5e-7 N*m of 0.125 in the shoulder's torque and
             5.7e-8 N*m in the elbow's load over 0.4 s. The tolerances below are
             those, with room of about ten

The engine alone (hand-made exports: raises, hangs, clipping, quantised
sensors) is `test_dyn_controller`; the argument alone is
`test_controller_inputs`.

SKIPS when no kernel is installed or mujoco is missing.
"""
import os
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
from _kernel_harness import K, fresh, ok, run  # noqa: E402

import controller_settings  # noqa: E402

PROJECT = Path(tempfile.mkdtemp(prefix="athena-controller-project-"))
(PROJECT / "controllers").mkdir()
KP, KD = 0.05, 0.005          # N*m per deg, N*m*s per deg: test inputs
(PROJECT / "controllers" / "shoulder_pd.py").write_text(f'''RATE_HZ = 5000

def step(t, sensors, state):
    log("err", -sensors["enc"])
    return {{"shoulder": {{"torque": {KP} * (0.0 - sensors["enc"]) - {KD} * sensors["tach"]}}}}
''')


def ask(query, **args):
    args = controller_settings.for_call(args, folder=PROJECT)
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def row(answer, name):
    return next((r for r in (answer or {}).get("joints", []) if r["joint"] == name), None)


PD = {"file": "controllers/shoulder_pd.py",
      "sensors": {"enc": {"kind": "encoder", "joint": "Shoulder"},
                  "tach": {"kind": "tachometer", "joint": "Shoulder"}},
      "actuators": {"shoulder": {"kind": "torque", "joint": "Shoulder"}}}

section("step 1: a PD controller is the servo drive with the same gains")
fresh()
ok(ARM)
before = fingerprint()
servo, err = ask("motion", drive={"Shoulder": {"servo": {
    "target": 0, "kp": {"value": KP, "source": "brief: test input"},
    "kd": {"value": KD, "source": "brief: test input"}}}, "Elbow": "hold"},
    duration_s=0.4, base="fixed", collisions=False)
pd, err2 = ask("motion", drive={"Elbow": "hold"}, controller=PD, duration_s=0.4,
               base="fixed", collisions=False)
check("both runs answer", servo is not None and pd is not None, err or err2)
import json  # noqa: E402
with open(servo["series_path"]) as fh:
    s_series = json.load(fh)
with open(pd["series_path"]) as fh:
    p_series = json.load(fh)
a = s_series["joints"]["Shoulder"]["value"]
b = p_series["joints"]["Shoulder"]["value"]
worst = max(abs(x - y) for x, y in zip(a, b))
print(f"   Shoulder over 0.4 s: worst difference {worst:.3g} deg; ends {row(servo, 'Shoulder')['end']} "
      f"and {row(pd, 'Shoulder')['end']}")
check("every sample of the Shoulder is the servo drive's (to 1e-5 deg: the held elbow's solver)",
      len(a) == len(b) == 2001 and worst < 1e-5, f"{len(a)} {len(b)} {worst}")
el = abs(row(servo, "Elbow")["load_end"] - row(pd, "Elbow")["load_end"])
sh = abs(row(servo, "Shoulder")["drive_end"] - row(pd, "Shoulder")["drive_end"])
print(f"   the Elbow's load differs by {el:.3g} N*m, the Shoulder's torque by {sh:.3g} N*m")
check("  ...and so is the Elbow's held load (to 1e-6 N*m)", el < 1e-6, str(el))
check("  ...and the actuator's torque is the servo's drive (to 3e-6 N*m of 0.125)", sh < 3e-6,
      str((row(servo, "Shoulder").get("drive_end"), row(pd, "Shoulder").get("drive_end"))))
check("the joint's drive says the actuator drives it",
      "actuator shoulder" in row(pd, "Shoulder")["drive"], row(pd, "Shoulder")["drive"])
c = pd.get("controller") or {}
check("the answer has the controller: the file, 2000 steps at 5000 Hz, the host timing",
      c.get("file") == "controllers/shoulder_pd.py" and c.get("steps") == 2000
      and c.get("rate_hz") == 5000 and c["host_step_us"]["mean"] > 0, str(c.get("steps")))
check("  ...the sensors as read, and the actuator's peak and mean torque",
      c["sensors"]["enc"]["reads"] == "encoder on Shoulder, exact"
      and c["actuators"]["shoulder"]["torque_mean_abs"] > 0, str(c.get("sensors")))
check("  ...and the ideal list, also at the top level",
      pd.get("ideal") == c.get("ideal") and any("sensor enc" in x for x in pd["ideal"]))
check("the summary leads with the status and has the controller's lines",
      pd["summary"].startswith("measured: 0.4 s of motion")
      and "the controller ran 2000 steps at 5000 Hz" in pd["summary"]
      and "microcontroller" in pd["summary"], pd["summary"])
check("the assumptions say the controller runs unfenced in its own process, held between calls",
      any("unfenced" in x and "zero-order hold" in x for x in pd["assumptions"]))
check("the full series file holds the controller's sensors, commands and log traces",
      len(p_series["controller"]["sensors"]["enc"]) == 2000
      and len(p_series["controller"]["logs"]["err"]) == 2000
      and len(p_series["actuators"]["shoulder"]["torque"]) == 2001)
check("READ-ONLY: the design's fingerprint is unchanged by a controlled run",
      fingerprint() == before)

section("step 1: what the kernel refuses, in a sentence")
_, why = ask("motion", controller=dict(PD, actuators={"x": {"kind": "torque",
                                                             "joint": "Wrist"}}))
check("an actuator on a joint that does not exist names the joints",
      "Elbow, Shoulder" in why, why)
_, why = ask("motion", drive={"Shoulder": "hold"}, controller=PD)
check("a joint with a drive and an actuator is refused", "also has a `drive`" in why, why)
try:
    ask("motion", controller=dict(PD, file="controllers/missing.py"))
    why = ""
except ValueError as exc:
    why = str(exc)
check("a controller file not in the project is refused by the harness, naming those there",
      "controllers/shoulder_pd.py" in why, why)

raise SystemExit(report(min_checks=15))
