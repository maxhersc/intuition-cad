"""The controller argument of `simulate("motion")`, read and checked
(`kernel/athena_kernel/controller_inputs.py`), and the project side that finds
the file (`controller_settings.py`). CONTROLLER_SIM.md sections 3 to 6.

No kernel and no mujoco: the design's joints are plain dicts, and the source
reader is a stand-in that keeps an untagged figure as a guess, as
`motion._Inputs` does (that one is exercised in `test_kernel_controller`).

What the tests exist to keep true: a name that is not there, or a kind or field
this build does not have, is refused in a sentence naming what there is; a
figure with no source is USED and named as a guess; a joint has one driver.
"""
import importlib.util
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

_spec = importlib.util.spec_from_file_location(
    "athena_controller_inputs", ROOT / "kernel" / "athena_kernel" / "controller_inputs.py")
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)

import controller_settings  # noqa: E402

TAGS = ("datasheet", "brief", "measured", "calculated", "guess")


class Inputs:
    """`motion._Inputs`' contract: (value, source text), an untagged source a guess."""

    def __init__(self):
        self.guessed, self.notes = [], []

    def sourced(self, raw, what, positive=False, **_):
        source, value = raw.get("source"), raw.get("value")
        if positive and not value > 0:
            raise ValueError(f"{what} must be above 0")
        head = str(source or "").split(":")[0].strip().lower()
        if head not in TAGS or head == "guess":
            self.guessed.append(what)
            return float(value), "guess: " + str(source or "no source given")
        return float(value), source


JOINTS = {"Shoulder": {"motion": "revolute"}, "Lift": {"motion": "slider"},
          "Mount": {"motion": "rigid"}}
TMP = Path(tempfile.mkdtemp(prefix="athena-controller-inputs-"))
(TMP / "controllers").mkdir()
ARM = TMP / "controllers" / "arm.py"
ARM.write_text("RATE_HZ = 100\n\ndef step(t, s, state):\n    return {}\n")
(TMP / "controllers" / "other.py").write_text("")


def refusal(raw, drives=None):
    try:
        C.read(raw, JOINTS, drives or {}, Inputs())
    except ValueError as exc:
        return str(exc)
    return ""


def ctl(**more):
    base = {"file": "controllers/arm.py", "path": str(ARM)}
    base.update(more)
    return base


section("a good controller argument")
inputs = Inputs()
spec, words, sensor_words = C.read(
    ctl(rate_hz=200, seed=3,
        sensors={"enc": {"kind": "encoder", "joint": "Shoulder", "counts_per_rev": 4096,
                         "source": "datasheet: AS5600 p.1"},
                 "pos": {"kind": "encoder", "joint": "Lift", "counts_per_mm": 100},
                 "tach": {"kind": "tachometer", "joint": "Shoulder"}},
        actuators={"m": {"kind": "torque", "joint": "Shoulder",
                         "max": {"value": 0.2, "source": "brief: the owner's limit"}},
                   "lift": {"kind": "torque", "joint": "Lift", "max": 5}}),
    JOINTS, {}, inputs)
check("the engine's spec: the absolute path, the rate, the seed, the default step limit",
      spec["path"] == str(ARM) and spec["rate_hz"] == 200 and spec["seed"] == 3
      and spec["step_limit_s"] == C.STEP_LIMIT_S, str(spec))
check("a 4096-count encoder becomes a resolution of 360/4096 deg",
      abs(spec["sensors"]["enc"]["resolution"] - 360 / 4096) < 1e-12
      and spec["sensors"]["enc"]["unit"] == "deg", str(spec["sensors"]["enc"]))
check("  ...a slider's counts_per_mm one of 1/100 mm, read in mm",
      abs(spec["sensors"]["pos"]["resolution"] - 0.01) < 1e-12
      and spec["sensors"]["pos"]["unit"] == "mm", str(spec["sensors"]["pos"]))
check("  ...a tachometer with no count is exact, in deg/s",
      "resolution" not in spec["sensors"]["tach"] and spec["sensors"]["tach"]["unit"] == "deg/s")
check("the torque limits are taken, N*m on a revolute joint and N on a slider",
      spec["actuators"]["m"]["max"] == 0.2 and spec["actuators"]["lift"]["max"] == 5
      and "N*m" in words["Shoulder"] and "in N," in words["Lift"], str(words))
check("a figure with no source is USED and named as a guess, never refused",
      "the max torque of actuator lift" in inputs.guessed
      and "the counts_per_mm of sensor pos" in inputs.guessed
      and "the counts_per_rev of sensor enc" not in inputs.guessed, str(inputs.guessed))
check("each sensor is described in words for the answer",
      "4096 counts per rev (datasheet: AS5600 p.1)" in sensor_words["enc"]
      and "exact" in sensor_words["tach"], str(sensor_words))
check("no controller is nothing", C.read(None, JOINTS, {}, Inputs()) == (None, {}, {}))
ideal = C.ideal(spec)
check("the ideal list names each sensor, the hold, backlash and the host timing",
      any("sensor tach" in x and "not quantised" in x for x in ideal)
      and any("sensor enc" in x and "not quantised" not in x for x in ideal)
      and any("backlash" in x for x in ideal) and any("microcontroller" in x for x in ideal),
      str(ideal))

section("what is refused, in a sentence naming what there is")
r = refusal(ctl(file="controllers/nope.py", path=str(TMP / "controllers" / "nope.py")))
check("a file that is not there names the controllers beside it",
      "is not a file" in r and "arm.py, other.py" in r, r)
r = refusal({"file": "controllers/arm.py"})
check("a relative file with no path (the kernel called directly) says to give an absolute one",
      "absolute path" in r, r)
r = refusal(ctl(sensors={"s": {"kind": "encoder", "joint": "Elbow"}}))
check("a joint that does not exist names the joints", "Lift, Mount, Shoulder" in r, r)
r = refusal(ctl(actuators={"a": {"kind": "torque", "joint": "Mount"}}))
check("a rigid joint cannot carry an actuator", "rigid joint" in r, r)
r = refusal(ctl(sensors={"s": {"kind": "imu", "joint": "Shoulder"}}))
check("a sensor kind that is not built in says so, and that a world gives the controller any",
      "not built in here" in r and "w.sensor(" in r and "encoder and tachometer" in r, r)
r = refusal(ctl(sensors={"s": {"kind": "radar", "joint": "Shoulder"}}))
check("an unknown sensor kind names the kinds", "encoder, tachometer" in r, r)
r = refusal(ctl(sensors={"s": {"kind": "encoder", "joint": "Shoulder",
                               "noise": {"value": 0.1, "source": "guess"}}}))
check("noise on a built-in sensor is refused, not silently dropped, and says where it is had",
      "'noise' is not built in here" in r and "w.sensor(" in r, r)
r = refusal(ctl(sensors={"s": {"kind": "encoder", "joint": "Lift", "counts_per_rev": 10}}))
check("a slider's encoder takes counts_per_mm, and says so", "counts_per_mm" in r, r)
r = refusal(ctl(actuators={"a": {"kind": "rocket", "joint": "Shoulder"}}))
check("an unknown actuator kind names the kinds", "is one of torque, dc, servo" in r, r)
r = refusal(ctl(actuators={"a": {"kind": "torque", "joint": "Shoulder"}}),
            drives={"Shoulder": {"kind": "hold"}})
check("a joint with a drive cannot also have an actuator", "also has a `drive`" in r, r)
r = refusal(ctl(actuators={"a": {"kind": "torque", "joint": "Shoulder"},
                           "b": {"kind": "torque", "joint": "Shoulder"}}))
check("two actuators on one joint are refused, naming the first", "actuator 'a'" in r, r)
r = refusal(ctl(actuators={"a": {"kind": "torque", "joint": "Shoulder", "gain": 2}}))
check("a stray field is refused, naming the fields", "no field 'gain'" in r, r)
r = refusal(ctl(rate_hz=0))
check("a rate of 0 is refused", "above 0" in r, r)
r = refusal(ctl(seed=1.5))
check("a seed that is not whole is refused", "whole number" in r, r)
r = refusal(ctl(colour="red"))
check("a field the controller argument does not have is refused", "no field 'colour'" in r, r)
spec2, _, _ = C.read(ctl(step_limit_s=500), JOINTS, {}, Inputs())
check("a step limit is the caller's, however long", spec2["step_limit_s"] == 500)

section("the project side: the file found in the project")
got = controller_settings.for_call({"controller": {"file": "controllers/arm.py"}}, folder=TMP)
check("a relative file is found in the project folder, as an absolute path",
      got["controller"]["path"] == str(ARM.resolve()), str(got))
try:
    controller_settings.for_call({"controller": {"file": "controllers/gone.py"}}, folder=TMP)
    why = ""
except ValueError as exc:
    why = str(exc)
check("one that is not there is refused, naming the project's controllers",
      "controllers/arm.py, controllers/other.py" in why, why)
empty = Path(tempfile.mkdtemp(prefix="athena-no-controllers-"))
try:
    controller_settings.for_call({"controller": {"file": "controllers/arm.py"}}, folder=empty)
    why = ""
except ValueError as exc:
    why = str(exc)
check("  ...and in a project with no controllers/ folder says that", "no controllers/" in why, why)
check("no controller, or a shape the kernel will refuse, passes through untouched",
      controller_settings.for_call({"drive": {}}, folder=TMP) == {"drive": {}}
      and controller_settings.for_call({"controller": 3}, folder=TMP) == {"controller": 3})
check("the project's controllers are listed", controller_settings.available(TMP)
      == ["controllers/arm.py", "controllers/other.py"])

section("the summary lines")
block = {"rate_hz": 200.0, "period_steps": 25, "steps": 400, "rate_hz_from": "the file's RATE_HZ",
         "host_step_us": {"mean": 3.1, "max": 40.0},
         "actuators": {"m": {"kind": "torque", "joint": "Shoulder", "torque_unit": "N*m",
                             "torque_peak": -0.2, "torque_peak_t_s": 0.01, "torque_end": 0.1,
                             "saturated_fraction": 0.25, "saturated_first_t_s": 0.01,
                             "saturated_means": "the command at its stated max", "max": 0.2}},
         "clipped": [{"kind": "clipped", "actuator": "m", "what": "torque 5 is past its max 0.2: "
                      "clipped", "first_t_s": 0.01, "count": 100}], "ignored": []}
text = "\n".join(C.lines(spec, block))
check("the summary gives the steps and the host timing with its sentence",
      "400 steps at 200 Hz" in text and "microcontroller" in text, text)
check("  ...the saturation as a fraction and its first time",
      "SATURATED 25 % of the run, first at t = 0.01 s" in text, text)
check("  ...and each clipped command with its first time and count",
      "CLIPPED (m): torque 5 is past its max 0.2" in text and "100 times" in text, text)
check("the assumptions say the controller is unfenced and its commands held",
      any("unfenced" in x and "zero-order hold" in x for x in C.assumptions(spec, block)))

section("step 2: a dc actuator and its motor")
MOTOR = {"stall_torque_nm": 0.01, "stall_current_a": 1.0, "no_load_speed_rad_s": 100.0,
         "no_load_current_a": 0.05, "voltage_v": 6.0, "source": "brief: test inputs"}


def dc(**more):
    a = {"kind": "dc", "joint": "Shoulder", "motor": MOTOR}
    a.update(more)
    return a


inputs = Inputs()
problems = []
spec, words, _ = C.read(ctl(actuators={"m": dc(
    motor=dict(MOTOR, rotor_inertia_kgm2=4e-7, component="M1"),
    transmission={"reduction": 10, "source": "datasheet: gearbox p.2"})}),
    JOINTS, {}, inputs, problems)
m = spec["actuators"]["m"]
check("a dc actuator carries its motor's figures with their sources to the engine",
      m["motor"]["stall_torque_nm"] == 0.01 and m["motor"]["source"] == "brief: test inputs"
      and m["component"] == "M1" and not problems, str(m))
check("  ...its transmission's reduction, and an efficiency not stated taken as 1 and SAID",
      m["reduction"] == 10 and m["efficiency"] == 1
      and any("no efficiency" in n for n in inputs.notes), str(inputs.notes))
check("  ...and its rotor reflected through the reduction: N^2 Jr = 4e-5 kg*m2 at the joint",
      abs(m["armature_kgm2"] - 4e-5) < 1e-15 and "4e-05 kg*m2" in words["Shoulder"], words["Shoulder"])
check("  ...in words: the motor's stall torque and no-load speed and where it came from",
      "stall 0.01 N*m, no-load 100 rad/s at 6 V, from M1" in words["Shoulder"], words["Shoulder"])
inputs = Inputs()
spec, _, _ = C.read(ctl(actuators={"m": dc(motor=dict(MOTOR, source="",
                                                      stall_torque_nm={"value": 0.01,
                                                                       "source": "datasheet: p.3"}))}),
                    JOINTS, {}, inputs, [])
check("a motor figure with no source is USED and named as a guess; a sourced one is not",
      "the no_load_speed_rad_s of actuator m's motor" in inputs.guessed
      and "the stall_torque_nm of actuator m's motor" not in inputs.guessed, str(inputs.guessed))
for label, motor, want in (
        ("no stall torque", {k: v for k, v in MOTOR.items() if k != "stall_torque_nm"},
         "a stall torque"),
        ("no no-load speed", {k: v for k, v in MOTOR.items() if k != "no_load_speed_rad_s"},
         "a no-load speed"),
        ("no voltage", {k: v for k, v in MOTOR.items() if k != "voltage_v"}, "voltage_v"),
        ("an unresolved component", {"component": "M9", "unresolved": "electrical.json has no M9"},
         "electrical.json has no M9"),
        ("a bare component id with no record read", "M1", "no electrical.json was read")):
    problems = []
    C.read(ctl(actuators={"m": dc(motor=motor)}), JOINTS, {}, Inputs(), problems)
    check(f"a motor with {label} is NOT a refusal: the run reads NOT MEASURED, saying what to state",
          len(problems) == 1 and want in problems[0], str(problems))
r = refusal(ctl(actuators={"m": {"kind": "dc", "joint": "Shoulder"}}))
check("a dc actuator with no motor at all is the wrong shape, and says what it takes",
      "needs `motor`" in r, r)
r = refusal(ctl(actuators={"m": dc(joint="Lift")}))
check("a dc actuator on a slider is refused in this build, saying a torque actuator drives one",
      "revolute joint in this build" in r and "torque actuator" in r, r)
r = refusal(ctl(actuators={"m": dc(transmission={"reduction": 2, "efficiency": 1.2})}))
check("an efficiency over 1 is refused", "fraction of 1" in r, r)
r = refusal(ctl(actuators={"m": dc(max=3)}))
check("a field a dc actuator does not take is refused, naming its fields",
      "no field 'max'" in r and "motor, transmission" in r, r)

section("step 3: a servo actuator")
inputs = Inputs()
problems = []
SERVO = {"stall_torque_kgf_cm": 1.8, "sec_per_60deg": 0.1, "source": "datasheet: SG90 p.1"}
spec, words, _ = C.read(ctl(actuators={"s": {"kind": "servo", "joint": "Shoulder",
                                            "motor": SERVO}}), JOINTS, {}, inputs, problems)
check("a servo needs no voltage or current: its stall torque and speed are enough to run",
      not problems and spec["actuators"]["s"]["kind"] == "servo", str(problems))
check("  ...its unstated gains are USED and named as a guess, saying what the guess is",
      any("kp_nm_per_rad" in g and "5 degrees" in g for g in inputs.guessed)
      and any("kd_nm_s_per_rad" in g for g in inputs.guessed), str(inputs.guessed))
check("  ...and in words, marked GUESSED", "GUESSED" in words["Shoulder"], words["Shoulder"])
inputs = Inputs()
C.read(ctl(actuators={"s": {"kind": "servo", "joint": "Shoulder", "motor": dict(
    SERVO, kp_nm_per_rad={"value": 2.0, "source": "measured: bench"},
    kd_nm_s_per_rad={"value": 0.01, "source": "measured: bench"})}}), JOINTS, {}, inputs, [])
check("stated gains with a source are not a guess", not inputs.guessed, str(inputs.guessed))
check("the assumptions say the servo's gains carry any tracking figure, not whether it holds",
      any("rests on its gains" in x and "stall" in x for x in C.assumptions(spec, {})))
r = refusal(ctl(actuators={"s": {"kind": "servo", "joint": "Lift", "motor": SERVO}}))
check("a servo on a slider is refused in this build", "revolute joint in this build" in r, r)
problems = []
C.read(ctl(actuators={"s": {"kind": "servo", "joint": "Shoulder",
                            "motor": {"stall_torque_nm": 0.1, "source": "brief"}}}),
       JOINTS, {}, Inputs(), problems)
check("a servo with no speed is NOT MEASURED, saying to state sec_per_60deg",
      problems and "sec_per_60deg" in problems[0], str(problems))

raise SystemExit(report(min_checks=55))
