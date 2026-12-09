"""`simulate("motion", controller=...)` on the real kernel and the real engine
(CONTROLLER_SIM.md steps 1 to 3; `kernel/athena_kernel/motion.py`,
`controller_inputs.py`, `dyn_control.py`, and the project side
`controller_settings.py`).

The two-link steel arm of `_arm_fixture.py` (Shoulder and Elbow about +y), with
the controller written into `controllers/` of a temporary project:

    step 2   a dc motor named by its component in the project's
             `electrical.json` ("electrical:M1", through `motor_settings`),
             lifting the Shoulder at full duty: its figures travel with their
             sources, its current is reported, a typo is NOT MEASURED

    step 3   a servo (an electrical.json component of kind servo, its gains not
             stated: the guess, named) holding the Elbow through a controller
             that only sets the target: it sags to where the forearm's gravity
             load m g d cos q (62.8 g, d = 40 mm: 0.024634 N*m level) equals its
             0.02 N*m stall torque, q = acos(0.02 / 0.024634) = 35.72 deg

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
import motor_settings  # noqa: E402

PROJECT = Path(tempfile.mkdtemp(prefix="athena-controller-project-"))
(PROJECT / "controllers").mkdir()
KP, KD = 0.05, 0.005          # N*m per deg, N*m*s per deg: test inputs
(PROJECT / "controllers" / "shoulder_pd.py").write_text(f'''RATE_HZ = 5000

def step(t, sensors, state):
    log("err", -sensors["enc"])
    return {{"shoulder": {{"torque": {KP} * (0.0 - sensors["enc"]) - {KD} * sensors["tach"]}}}}
''')


def ask(query, **args):
    """What `llm.measure` does on the harness's side, then the kernel."""
    args = controller_settings.for_call(args, folder=PROJECT)
    if any(isinstance(a, dict) and a.get("motor") is not None
           for a in ((args.get("controller") or {}).get("actuators") or {}).values()):
        args = motor_settings.for_call(args, folder=PROJECT)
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

section("step 2: a dc motor from electrical.json lifts the arm")
(PROJECT / "electrical.json").write_text(json.dumps({"components": {"M1": {
    "kind": "motor", "ratings": {
        "stall_torque_nm": {"value": 0.02, "source": "datasheet", "ref": "p.2"},
        "no_load_speed_rpm": {"value": 300, "source": "datasheet", "ref": "p.2"},
        "voltage_v": {"value": 6, "source": "datasheet"},
        "stall_current_a": {"value": 1.5, "source": "datasheet"},
        "no_load_current_a": 0.1}}}}))
(PROJECT / "controllers" / "lift.py").write_text(
    "RATE_HZ = 100\n\ndef step(t, sensors, state):\n    return {'m': {'duty': -1.0}}\n")
LIFT = {"file": "controllers/lift.py",
        "actuators": {"m": {"kind": "dc", "joint": "Shoulder", "motor": "electrical:M1",
                            "transmission": {"reduction": 20, "efficiency": 0.7,
                                             "source": "datasheet: gearbox"}}}}
lift, err = ask("motion", drive={"Elbow": "hold"}, controller=LIFT, duration_s=0.5,
                base="fixed", collisions=False)
print("  ", (lift or {}).get("summary", err).splitlines()[:6])
la = ((lift or {}).get("controller") or {}).get("actuators", {}).get("m", {})
check("the run answers, the motor's figures read from the component with their sources",
      lift is not None and "electrical.json M1" in la["motor"]["sources"]["stall_torque_nm"]
      and la["motor"]["stall_torque_nm"] == 0.02, str(la.get("motor")))
check("  ...a rating with no source is used and named as the caller's own estimate",
      "the no_load_current_a of actuator m's motor" in lift["guessed"], str(lift["guessed"]))
check("  ...its stall torque through 20:1 at 70 % lifts the arm (0.28 N*m > the 0.125 it holds): "
      "the Shoulder ends raised (negative pitches it up)",
      row(lift, "Shoulder")["end"] < -5 and abs(abs(la["torque_peak"]) - 0.02 * 20 * 0.7) < 1e-9,
      str((row(lift, "Shoulder")["end"], la.get("torque_peak"))))
check("  ...saturated the whole run (duty held at -1), and its current reported",
      la["saturated_fraction"] == 1 and 0.1 < la["current_mean_a"] <= la["current_peak_a"] <= 1.5 + 1e-9,
      str(la))
check("  ...in the summary: the current, and SATURATED with its first time",
      "current up to" in lift["summary"] and "SATURATED 100 % of the run, first at t = 0 s"
      in lift["summary"], lift["summary"])
nm, _ = ask("motion", controller=dict(LIFT, actuators={"m": dict(LIFT["actuators"]["m"],
                                                                 motor="electrical:M2")}),
            duration_s=0.1, base="fixed")
check("a component the record lacks is NOT MEASURED, naming the components there",
      nm and nm["status"] == "NOT MEASURED" and "M2" in nm["summary"] and "M1" in nm["summary"],
      str(nm and nm["summary"]))

section("step 3: a servo from electrical.json holds the forearm, through a target only")
rec = json.loads((PROJECT / "electrical.json").read_text())
rec["components"]["S1"] = {"kind": "servo", "body": "Link2", "ratings": {
    "stall_torque_nm": {"value": 0.02, "source": "brief", "ref": "test input"},
    "sec_per_60deg": {"value": 0.1, "source": "brief", "ref": "test input"},
    "stall_current_a": {"value": 0.7, "source": "brief"}}}
(PROJECT / "electrical.json").write_text(json.dumps(rec))
(PROJECT / "controllers" / "level.py").write_text(
    "RATE_HZ = 50\n\ndef step(t, sensors, state):\n    return {'elbow': {'target_deg': 0}}\n")
held, err = ask("motion", drive={"Shoulder": "hold"}, duration_s=2.0, base="fixed",
                collisions=False,
                controller={"file": "controllers/level.py", "actuators": {
                    "elbow": {"kind": "servo", "joint": "Elbow", "motor": {"body": "Link2"}}}})
import math  # noqa: E402
q_lim = math.degrees(math.acos(0.02 / (9.80665 * 0.0628 * 0.040)))
ea = ((held or {}).get("controller") or {}).get("actuators", {}).get("elbow", {})
print(f"   the Elbow settles at {row(held, 'Elbow') and row(held, 'Elbow')['end']} deg "
      f"(acos(0.02 / 0.024634) = {q_lim:.3f}); torque at the end {ea.get('torque_end')}")
check(f"it sags to where m g d cos q = its stall torque, q = {q_lim:.2f} deg (to 0.05 deg)",
      held and abs(row(held, "Elbow")["end"] - q_lim) < 0.05, err or str(row(held, "Elbow")))
check("  ...giving its stall torque there (to 1e-4 N*m) and its stall current (to 1e-3 A)",
      abs(abs(ea["torque_end"]) - 0.02) < 1e-4
      and abs(ea["current_end_a"] - 0.7) < 1e-3, str(ea))
check("  ...the component found by the body it is, and its unstated gains named as a guess",
      "electrical.json S1" in ea["motor"]["sources"]["stall_torque_nm"]
      and any("kp_nm_per_rad" in g for g in held["guessed"]), str(held["guessed"]))
check("  ...SATURATED in the summary, and the servo's assumption in the answer",
      "SATURATED" in held["summary"] and any("rests on its gains" in x for x in held["assumptions"]),
      held["summary"])

raise SystemExit(report(min_checks=25))
