"""`simulate("motion", controller=...)`'s argument, read and checked
(CONTROLLER_SIM.md sections 3 to 6), and the controller's part of the answer.

No FreeCAD, on purpose: `motion.py` calls it with the design's joints and its
own source reader, and `tests/test_controller_inputs.py` with plain dicts.

    controller = {"file": "controllers/arm.py",     the person's controller
                  "path": "/abs/.../arm.py",        set by the harness from the
                                                    project folder (`controller_settings`)
                  "rate_hz": 200,                   wins over the file's RATE_HZ
                  "seed": 1,                        random's (and numpy's) seed
                  "step_limit_s": 1,                wall seconds one step() may take
                  "sensors":   {name: {kind, joint, counts_per_rev | counts_per_mm, source}},
                  "actuators": {name: {kind, joint, ...}}}

    actuators:  {"kind": "torque", "joint", "max", "source"}
                {"kind": "dc" | "servo", "joint", "motor": {figures with
                 sources} | a component of electrical.json (resolved by the
                 harness, `motor_settings.for_call`), "transmission":
                 {reduction, efficiency, source}}

A servo's position gains are published nowhere: unless the motor states
`kp_nm_per_rad` (and `kd_nm_s_per_rad`) they are `motors.py`'s guess (full stall
torque at `motors.GUESS_ERROR_DEG` of error, no velocity gain beyond the motor's
own), USED and named as a guess in the answer.

A motor whose figures cannot drive the joint (no stall torque or no-load speed,
a component that could not be resolved) is not a refusal: the run is NOT
MEASURED, naming what to state (`read`'s `problems`), as `simulate("drive")`
says it.

THE HARNESS INFORMS: a figure with no source is kept as a `guess`, used and
named. Only a name that is not there (a file, a joint), a kind or field this
build does not have, or a wrong shape is refused, in a sentence naming what
there is.
"""
import os

try:
    from . import motors
except ImportError:                       # loaded by path (tests)
    import importlib.util
    import sys
    from pathlib import Path
    if "athena_kernel_motors" not in sys.modules:
        _spec = importlib.util.spec_from_file_location(
            "athena_kernel_motors", Path(__file__).with_name("motors.py"))
        sys.modules["athena_kernel_motors"] = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(sys.modules["athena_kernel_motors"])
    motors = sys.modules["athena_kernel_motors"]

JOINT_SENSORS = ("encoder", "tachometer")
SENSOR_KINDS = JOINT_SENSORS + ("accelerometer", "gyro", "distance", "switch", "force", "current",
                                "signal", "temperature")
#: The design note's kinds and fields (its step 4) that go by another name here, and which.
LATER_SENSORS = {"imu": "an accelerometer and a gyro, two sensors with errors of their own"}
LATER_SENSOR_FIELDS = {"noise": "`noise_rms`, the standard deviation of its error",
                       "latency_s": "`delay_s`",
                       "pin": "nothing: pins are not modelled"}
#: What any sensor may state of itself (`controller_sensors.py`).
ERRORS = ("rate_hz", "delay_s", "bias", "noise_rms", "resolution", "range")
#: A distance sensor's reach when none is stated.
REACH_MM = 10000.0
#: Units of what is not a joint's value.
UNITS = {"accelerometer": "m/s2", "gyro": "deg/s", "distance": "mm", "switch": "0 or 1",
         "force": "N", "current": "A", "temperature": "C"}
ACTUATOR_KINDS = ("torque", "dc", "servo")
#: Actuators with a motor model (`motors.py`).
MOTOR_KINDS = ("dc", "servo")
#: Wall seconds one call of step() may take unless `step_limit_s` says
#: (`dyn_control.STEP_LIMIT_S`).
STEP_LIMIT_S = 1.0
#: The same for a program between two waits (`controller_programs.STEP_LIMIT_S`).
PROGRAM_LIMIT_S = 10.0
#: The joints an actuator or a sensor can be on.
MOVING = ("revolute", "slider", "cylindrical")

TIMING = ("how long step() took is measured on this computer's Python; it says "
          "nothing about how long the same logic takes on a microcontroller")


def _number(raw, what, positive=False):
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{what} must be a number")
    value = float(raw)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{what} must be a finite number")
    if positive and value <= 0:
        raise ValueError(f"{what} must be above 0")
    return value


def _controllers_beside(path):
    folder = os.path.dirname(path)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".py"))
    except OSError:
        return f"{folder} cannot be read"
    return (f"the controllers in {folder} are {', '.join(names)}" if names
            else f"{folder} holds no .py file")


def _named(raw, what):
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"`controller.{what}` is {{name: {{kind, joint, ...}}}}")
    for name in raw:
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"`controller.{what}`: a name must be a non-empty string")
        if not isinstance(raw[name], dict):
            raise ValueError(f"`controller.{what}.{name}` is an object {{kind, joint, ...}}")
    return raw


def _joint(spec, what, joints):
    name = spec.get("joint")
    if name not in joints:
        raise ValueError(f"`{what}` needs `joint`, one of the design's joints: "
                         f"{', '.join(sorted(joints)) or 'none'}")
    motion = joints[name]["motion"]
    if motion not in MOVING:
        raise ValueError(f"`{what}`: {name!r} is a {motion} joint, which does not move "
                         f"on its own (a sensor or actuator is on a revolute, slider or "
                         f"cylindrical joint)")
    return name, motion


def _stray(s, what, *takes):
    stray = sorted(set(s) - {"kind", "source", *ERRORS, *takes})
    if stray:
        raise ValueError(f"`{what}` has no field {stray[0]!r} (it takes kind, {', '.join(takes)}, "
                         f"source, and of its errors {', '.join(ERRORS)})")


def _point(raw, what):
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ValueError(f"`{what}` is [x, y, z]")
    return [_number(v, f"`{what}`") for v in raw]


def _errors(name, s, what, inputs):
    """({field: value}, words) of what the sensor states of its errors."""
    out, said = {}, []

    def figure(field, positive=False, like=""):
        raw = s[field] if isinstance(s[field], dict) else {"value": s[field], "source": s.get("source")}
        value, source = inputs.sourced(raw, f"the {field} of sensor {name}", positive=positive)
        out[field] = value
        said.append(f"{field} {value:g}{like} ({source})")
    for field, like in (("rate_hz", ""), ("delay_s", " s"), ("noise_rms", ""), ("resolution", "")):
        if s.get(field):
            figure(field, True, like)
    if s.get("bias"):
        if isinstance(s["bias"], list):
            out["bias"] = _point(s["bias"], f"{what}.bias")
            said.append(f"bias {out['bias']}")
        else:
            figure("bias")
    if s.get("range") is not None:
        span = s["range"]
        if not isinstance(span, (list, tuple)) or len(span) != 2 or not (
                _number(span[0], f"`{what}.range`") < _number(span[1], f"`{what}.range`")):
            raise ValueError(f"`{what}.range` is [the least, the most] it can read")
        out["range"] = [float(v) for v in span]
        said.append(f"reads {span[0]:g} to {span[1]:g}")
    return out, said


def _on_part(s, what, parts):
    """The part a sensor is fixed to, from the `part` or a `body` of it."""
    name = s.get("part") or s.get("body")
    if parts is None or name in set(parts.values()) - {None}:
        if name:
            return name
    if name not in (parts or {}):
        raise ValueError(f"`{what}` needs `body` (or `part`), what it is fixed to: one of "
                         f"{', '.join(sorted(parts or {})) or 'the design has none'}")
    if parts[name] is None:
        raise ValueError(f"`{what}`: {name!r} is in no part, so it is fixed with the table")
    return parts[name]


def _other_sensor(name, kind, s, what, joints, parts, actuators, inputs, together):
    """(entry, words) of a sensor that is not an encoder or a tachometer."""
    entry = {"kind": kind, "unit": s.get("unit") or UNITS.get(kind)}
    if kind in ("signal", "temperature"):
        if not together:
            raise ValueError(f"`{what}`: a \"{kind}\" reads another simulation, so it is for "
                             f"`simulate(\"coupled\")`")
        _stray(s, what, "of", "unit")
        return entry, f"the signal {s.get('of')}, as of the last exchange"
    if kind == "current":
        _stray(s, what, "actuator")
        on = s.get("actuator")
        spec = (actuators or {}).get(on)
        if not isinstance(spec, dict) or spec.get("kind") not in MOTOR_KINDS:
            have = sorted(n for n, a in (actuators or {}).items()
                          if isinstance(a, dict) and a.get("kind") in MOTOR_KINDS)
            raise ValueError(f"`{what}` needs `actuator`, one with a motor: {', '.join(have) or 'none has'}")
        return {**entry, "actuator": on}, f"the winding current of {on}'s motor, over the last physics step"
    if kind in ("switch", "force") and s.get("joint"):
        joint, motion = _joint(s, what, joints)
        entry["joint"] = joint
        if kind == "force":
            _stray(s, what, "joint")
            entry["unit"] = "N" if motion == "slider" else "N*m"
            return entry, f"what {joint} holds about or along its axis (the answer's `load`)"
        _stray(s, what, "joint", "above", "below")
        for way in ("above", "below"):
            if s.get(way) is not None:
                entry[way] = _number(s[way], f"`{what}.{way}`")
        if not {"above", "below"} & set(entry):
            raise ValueError(f"`{what}` needs `above` or `below`, the value of {joint} it closes at")
        return entry, "1 while " + joint + " is " + " or ".join(
            f"at or {way} {entry[way]:g}" for way in ("above", "below") if way in entry)
    entry["part"] = _on_part(s, what, parts)
    if kind in ("switch", "force"):
        _stray(s, what, "body", "part", "against", "min_force_n")
        if s.get("against"):
            entry["against"] = ("table" if s["against"] == "table" else
                                _on_part({"part": s["against"]}, what + ".against", parts))
        if s.get("min_force_n") is not None:
            entry["min_force_n"] = _number(s["min_force_n"], f"`{what}.min_force_n`")
        return entry, (("1 while something presses on " if kind == "switch" else "the contact force on ")
                       + entry["part"] + (f" from {entry['against']}" if "against" in entry else "")
                       + ", between the collision shapes")
    if kind == "gyro":
        _stray(s, what, "body", "part", "at")
        return entry, f"the turning rate of {entry['part']}, in its own axes"
    entry["at"] = _point(s.get("at"), f"{what}.at")
    if kind == "accelerometer":
        _stray(s, what, "body", "part", "at")
        return entry, (f"the acceleration of the point {entry['at']} of {entry['part']} less gravity's, "
                       f"in its own axes (9.81 upward at rest)")
    _stray(s, what, "body", "part", "at", "along", "max_mm")
    entry["along"] = _point(s.get("along"), f"{what}.along")
    if not any(entry["along"]):
        raise ValueError(f"`{what}.along` is a direction, not [0, 0, 0]")
    entry["max_mm"] = REACH_MM if s.get("max_mm") is None else _number(s["max_mm"], f"`{what}.max_mm`", True)
    return entry, (f"mm from {entry['at']} of {entry['part']} along {entry['along']} to the first collision "
                   f"shape (convex) or the table; {entry['max_mm']:g} with nothing nearer"
                   + ("" if s.get("max_mm") else ", a reach nobody stated"))


def _sensors(raw, joints, inputs, together=False, parts=None, actuators=None):
    out, words = {}, {}
    for name, s in sorted(_named(raw, "sensors").items()):
        what = f"controller.sensors.{name}"
        kind = s.get("kind")
        if kind in LATER_SENSORS:
            raise ValueError(f"`{what}`: a {kind} sensor is not built yet as one kind "
                             f"(CONTROLLER_SIM.md step 4): give {LATER_SENSORS[kind]}; this build "
                             f"reads {' and '.join(JOINT_SENSORS)}, "
                             f"{', '.join(SENSOR_KINDS[len(JOINT_SENSORS):])}")
        if kind not in SENSOR_KINDS:
            raise ValueError(f"`{what}.kind` is one of {', '.join(SENSOR_KINDS)}")
        later = sorted(set(s) & set(LATER_SENSOR_FIELDS))
        if later:
            raise ValueError(f"`{what}`: {later[0]!r} is not built yet under that name "
                             f"(CONTROLLER_SIM.md step 4): give {LATER_SENSOR_FIELDS[later[0]]}")
        errors, errors_said = _errors(name, s, what, inputs)
        if kind == "switch" and set(errors) - {"rate_hz", "delay_s"}:
            raise ValueError(f"`{what}`: a switch is 0 or 1; of its errors it takes rate_hz and delay_s")
        if kind not in JOINT_SENSORS:
            entry, said = _other_sensor(name, kind, s, what, joints, parts, actuators, inputs, together)
            out[name] = {**entry, **errors}
            words[name] = "; ".join([f"{kind}: {said}", *errors_said] if errors_said else
                                    [f"{kind}: {said}, exact"])
            continue
        joint, motion = _joint(s, what, joints)
        count_field = "counts_per_mm" if motion == "slider" else "counts_per_rev"
        stray = sorted(set(s) - {"kind", "joint", "source", count_field, *ERRORS})
        if stray:
            raise ValueError(f"`{what}` has no field {stray[0]!r} (it takes kind, joint, "
                             f"{count_field}, source, and of its errors {', '.join(ERRORS)})")
        entry = {"kind": kind, "joint": joint, **errors}
        if errors:
            entry["as_read"] = True
        unit = "mm" if motion == "slider" else "deg"
        said = "; ".join([f"{kind} on {joint}", *errors_said])
        if s.get(count_field) is not None:
            count = s[count_field]
            if not isinstance(count, dict):
                count = {"value": count, "source": s.get("source")}
            value, source = inputs.sourced(count, f"the {count_field} of sensor {name}",
                                           positive=True)
            entry["resolution"] = (1.0 if motion == "slider" else 360.0) / value
            entry[count_field] = value
            said += f", {value:g} {count_field.replace('_', ' ')} ({source})"
        elif not errors:
            said += ", exact"
        entry["unit"] = unit if kind == "encoder" else unit + "/s"
        out[name], words[name] = entry, said
    return out, words


def _transmission(raw, what, inputs, notes):
    """(reduction, efficiency, words) of a stated transmission."""
    if raw is None:
        return 1.0, 1.0, ""
    if not isinstance(raw, dict):
        raise ValueError(f"`{what}.transmission` is {{reduction, efficiency, source}}")
    stray = sorted(set(raw) - {"reduction", "efficiency", "source", "reduction_source",
                               "efficiency_source"})
    if stray:
        raise ValueError(f"`{what}.transmission` has no field {stray[0]!r} (it takes "
                         f"reduction, efficiency, source)")
    got, said = {}, []
    for key in ("reduction", "efficiency"):
        if raw.get(key) is None:
            continue
        value = raw[key]
        if not isinstance(value, dict):
            value = {"value": value,
                     "source": raw.get(f"{key}_source") or raw.get("source")}
        got[key], source = inputs.sourced(value, f"the {key} of {what}", positive=True)
        said.append(f"{key} {got[key]:g} ({source})")
    eta = got.get("efficiency", 1.0)
    if eta > 1:
        raise ValueError(f"`{what}.transmission.efficiency` is a fraction of 1 or less")
    if "efficiency" not in got:
        notes.append(f"{what}: the transmission states no efficiency, so it is taken "
                     f"as 1 (lossless)")
        said.append("efficiency not stated, taken as 1")
    return got.get("reduction", 1.0), eta, ", ".join(said)


def _motor(name, a, what, inputs, notes, problems):
    """The engine's motor fields and words for a dc actuator."""
    spec = a.get("motor")
    if spec is None:
        raise ValueError(f"`{what}` needs `motor`: its figures with sources (stall_torque_nm, "
                         f"no_load_speed_rpm, voltage_v, stall_current_a, ...) or a "
                         f"component of electrical.json")
    if isinstance(spec, str):
        problems.append(f"{what}: the motor {spec!r} names a component, and no "
                        f"electrical.json was read for this call: state its figures")
        return None, ""
    if not isinstance(spec, dict):
        raise ValueError(f"`{what}.motor` is an object of its figures, or a component id")
    spec = dict(spec)
    component = spec.pop("component", None)
    spec.pop("body", None)
    unresolved = spec.pop("unresolved", None)
    if unresolved:
        problems.append(f"{what}: {unresolved}")
        return None, ""
    stated_type = spec.pop("type", None)
    if stated_type and stated_type != a["kind"]:
        notes.append(f"{what}: its motor says type {stated_type!r}; a {a['kind']} actuator "
                     f"runs it as {a['kind']}")
    m = motors.motor(dict(spec, type=a["kind"]), f"the motor of actuator {name}")
    notes += m.notes
    need = []
    if m.stall_torque is None:
        need.append("a stall torque (stall_torque_nm or stall_torque_kgf_cm)")
    if m.no_load_speed is None:
        need.append("a no-load speed (no_load_speed_rpm, no_load_speed_rad_s or "
                    "sec_per_60deg)")
    if a["kind"] == "dc" and m.voltage is None:
        need.append("the voltage its figures are stated at (voltage_v)")
    if need:
        problems.append(f"{what}: its motor needs {' and '.join(need)}, each with its "
                        f"source")
        return None, ""
    for field in m.guessed(*m.stated):
        inputs.guessed.append(f"the {field} of actuator {name}'s motor")
    gains = ""
    if a["kind"] == "servo":
        g = m.gains()
        for field in g["guessed"]:
            if field not in m.stated:
                inputs.guessed.append(f"the servo gain {field} of actuator {name} "
                                      f"({g['sources'][field]})")
        gains = (f"; position loop kp {g['kp_nm_per_rad']:.4g} N*m/rad, kd "
                 f"{g['kd_nm_s_per_rad']:.4g} N*m*s/rad"
                 + (" (" + ", ".join(g["guessed"]) + " GUESSED)" if g["guessed"] else ""))
    words = (f"stall {m.stall_torque:.4g} N*m, no-load {m.no_load_speed:.4g} rad/s"
             + (f" at {m.voltage:g} V" if m.voltage else "")
             + (f", from {component}" if component else "") + gains)
    return {"motor": dict(spec), "component": component}, words


def _actuators(raw, joints, drives, inputs, notes, problems):
    out, words, taken = {}, {}, {}
    for name, a in sorted(_named(raw, "actuators").items()):
        what = f"controller.actuators.{name}"
        kind = a.get("kind")
        if kind not in ACTUATOR_KINDS:
            raise ValueError(f"`{what}.kind` is one of {', '.join(ACTUATOR_KINDS)}")
        joint, motion = _joint(a, what, joints)
        if joint in drives:
            raise ValueError(f"`{what}`: {joint!r} also has a `drive`; a joint is driven "
                             f"by its drive or by one actuator, not both")
        if joint in taken:
            raise ValueError(f"`{what}`: {joint!r} is already driven by actuator "
                             f"{taken[joint]!r}; one actuator per joint")
        taken[joint] = name
        unit = "N" if motion == "slider" else "N*m"
        entry = {"kind": kind, "joint": joint}
        if kind in MOTOR_KINDS:
            if motion != "revolute":
                raise ValueError(f"`{what}`: a {kind} actuator turns a revolute joint in "
                                 f"this build; {joint!r} is a {motion} joint (a torque "
                                 f"actuator drives any)")
            stray = sorted(set(a) - {"kind", "joint", "motor", "transmission"})
            if stray:
                raise ValueError(f"`{what}` has no field {stray[0]!r} (a {kind} actuator "
                                 f"takes kind, joint, motor, transmission)")
            got, motor_words = _motor(name, a, what, inputs, notes, problems)
            n, eta, tw = _transmission(a.get("transmission"), what, inputs, notes)
            entry.update(reduction=n, efficiency=eta)
            said = f"actuator {name}: a {kind} motor ({motor_words})"
            if tw:
                said += f" through a transmission ({tw})"
            if got:
                entry.update(got)
                rotor = motors.motor(dict(got["motor"], type=kind)).rotor_inertia
                if rotor:
                    entry["armature_kgm2"] = n * n * rotor
                    said += f"; its rotor adds {n * n * rotor:.4g} kg*m2 at the joint"
            out[name], words[joint] = entry, said
            continue
        stray = sorted(set(a) - {"kind", "joint", "max", "source"})
        if stray:
            raise ValueError(f"`{what}` has no field {stray[0]!r} (a torque actuator takes "
                             f"kind, joint, max, source)")
        said = f"actuator {name}: a commanded torque in {unit}"
        if a.get("max") is not None:
            mx = a["max"]
            if not isinstance(mx, dict):
                mx = {"value": mx, "source": a.get("source")}
            value, source = inputs.sourced(mx, f"the max torque of actuator {name}",
                                           positive=True)
            entry["max"] = value
            said += f", clipped at {value:g} {unit} ({source})"
        else:
            said += ", no max stated (never clipped)"
        out[name], words[joint] = entry, said
    return out, words


def _outputs(raw, together):
    """{name: its value until the controller sets it}: what the controller commands besides
    joints (a fan, a heater), read by the other simulations of `coupled`."""
    if raw in (None, {}):
        return {}
    if not together:
        raise ValueError("`controller.outputs` drive other simulations, so they are for "
                         "`simulate(\"coupled\")`")
    if not isinstance(raw, dict):
        raise ValueError("`controller.outputs` is {name: its value at the start}")
    return {str(n): _number(v, f"`controller.outputs.{n}`") for n, v in raw.items()}


#: How a program that is not Python talks to the simulated machine, in the words the tool's help
#: and a wrong call can give (the whole of it: `controller_programs.py`, docs/sim/robot_code.md).
PROTOCOL = (
    "a program in any language connects to the TCP address in its environment's INTUITION_SIM "
    "(host:port) and sends lines, reading one reply line to each (`ok ...`, `no <why>`, or `end` "
    "when the run is over): `hello <INTUITION_SIM_KEY> <INTUITION_SIM_PROGRAM> <process id>` -> "
    "`ok <t> <dt> held`; `read <sensor>` -> `ok <value>` (three for an accelerometer or a gyro); "
    "`write <actuator> torque|duty|volts|target_deg <value>`; `sleep <seconds>` or `wait <t>` -> "
    "`ok <t>` once the simulation is there; `time`; `log <name> <value>`")


def _programs(raw, given):
    """{name: what the engine starts}: `programs` checked, its folders already the harness's."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError("`controller.programs` is {name: {run: \"python -m robot\" or a list, folder, env} "
                         "or {file, function, rate_hz}}; " + PROTOCOL)
    out = {}
    for name, p in raw.items():
        what = f"controller.programs.{name}"
        if isinstance(p, (str, list)):
            p = {"run": p}
        if not isinstance(p, dict) or bool(p.get("run")) == bool(p.get("file")):
            raise ValueError(f"`{what}` has `run`, what a terminal would be given (\"python -m robot\", "
                             f"[\"build/firmware\"]), or `file`, a file with step(t, sensors, state)")
        takes = {"folder", "cwd", "env", "connections", "on_exit"} | (
            {"run"} if p.get("run") else {"file", "path", "function", "rate_hz"})
        stray = sorted(set(p) - takes)
        if stray:
            raise ValueError(f"`{what}` has no field {stray[0]!r} (it takes "
                             f"{', '.join(sorted(takes - {'cwd', 'path'}))})")
        entry = {"cwd": p.get("cwd") or given.get("root") or os.getcwd(),
                 "env": {str(k): str(v) for k, v in (p.get("env") or {}).items()},
                 "connections": p.get("connections", 1), "on_exit": p.get("on_exit", "stop")}
        if not os.path.isdir(entry["cwd"]):
            raise ValueError(f"`{what}.folder` is not a folder ({entry['cwd']})")
        if isinstance(entry["connections"], bool) or not isinstance(entry["connections"], int) \
                or entry["connections"] < 0:
            raise ValueError(f"`{what}.connections` is how many of its processes speak to the simulation: "
                             f"1 unless stated, 0 for one that never does and is not waited for")
        if entry["on_exit"] not in ("stop", "go on"):
            raise ValueError(f"`{what}.on_exit` is \"stop\" (the run ends if it fails) or \"go on\"")
        if p.get("run"):
            run = p["run"]
            if isinstance(run, str):
                import shlex
                run = shlex.split(run)
            if not isinstance(run, list) or not run or not all(isinstance(w, (str, int, float)) for w in run):
                raise ValueError(f"`{what}.run` is a text or a list of words")
            entry["run"] = [str(w) for w in run]
        else:
            path = p.get("path") or p["file"]
            if not os.path.isfile(path):
                raise ValueError(f"`{what}.file` {p['file']!r} is not a file ({path})")
            entry.update(file=p["file"], path=os.path.abspath(path), function=p.get("function") or "step",
                         roots=list(given.get("roots") or ()))
            if p.get("rate_hz") is not None:
                entry["rate_hz"] = _number(p["rate_hz"], f"`{what}.rate_hz`", positive=True)
        out[str(name)] = entry
    return out


def _runs(raw, spec):
    """The fields of *spec* for `programs`."""
    if raw.get("file") or raw.get("rate_hz") is not None:
        raise ValueError("`controller` takes `file` (one step() called at a rate) or `programs`, not both; a "
                         "program may itself be {file, rate_hz}")
    spec["programs"] = _programs(raw["programs"], raw)
    spec["file"] = "programs " + ", ".join(spec["programs"])
    spec["clock"] = raw.get("clock") or "held"
    if spec["clock"] not in ("held", "wall"):
        raise ValueError("`controller.clock` is \"held\" (the programs' time is the simulation's, and a run "
                         "repeats) or \"wall\" (the simulation keeps pace with this computer's clock)")
    for key in ("step_limit_s", "start_limit_s"):
        if raw.get(key) is not None:
            spec[key] = _number(raw[key], f"`controller.{key}`", positive=True)
    spec.setdefault("step_limit_s", PROGRAM_LIMIT_S)
    replace = raw.get("replace") or {}
    if not isinstance(replace, dict):
        raise ValueError("`controller.replace` is {a Python module's name: the file used in its place}")
    for module, path in replace.items():
        if not os.path.exists(path):
            raise ValueError(f"`controller.replace.{module}` is not a file ({path})")
    spec["replace"] = dict(replace)


def read(raw, joints, drives, inputs, problems=None, together=False, parts=None):
    """(the engine's controller spec, {joint: words}, {sensor: words}) or
    (None, {}, {}) when there is no controller. Raises ValueError with a
    sentence for a name that is not there or a wrong shape. A motor that cannot
    run is appended to *problems* (the run is then NOT MEASURED); notes on the
    figures go to `inputs.notes` when it has one."""
    if raw in (None, {}):
        return None, {}, {}
    problems = [] if problems is None else problems
    notes = getattr(inputs, "notes", None)
    notes = [] if notes is None else notes
    if not isinstance(raw, dict):
        raise ValueError("`controller` is {file, rate_hz, seed, sensors, actuators}")
    stray = sorted(set(raw) - {"file", "path", "rate_hz", "seed", "step_limit_s",
                               "sensors", "actuators", "outputs", "python", "programs",
                               "clock", "replace", "start_limit_s", "root", "roots",
                               "python_from"})
    if stray:
        raise ValueError(f"`controller` has no field {stray[0]!r} (it takes file, rate_hz, "
                         f"seed, step_limit_s, sensors, actuators, outputs, python; or programs, "
                         f"clock, replace, start_limit_s)")
    spec = {}
    if raw.get("programs") is not None:
        _runs(raw, spec)
    else:
        for key in ("clock", "replace", "start_limit_s"):
            if raw.get(key) is not None:
                raise ValueError(f"`controller.{key}` goes with `programs`")
        file = raw.get("file")
        if not isinstance(file, str) or not file.strip():
            raise ValueError("`controller.file` names the controller, e.g. "
                             "\"controllers/arm.py\" in the project (or give `programs`)")
        path = raw.get("path") or (file if os.path.isabs(file) else None)
        if not path:
            raise ValueError(f"`controller.file` {file!r} is found in the project's folder by "
                             f"the harness; called on the kernel directly, give an absolute "
                             f"path")
        if not os.path.isfile(path):
            raise ValueError(f"`controller.file` {file!r} is not a file ({path}); "
                             f"{_controllers_beside(path)}")
        spec = {"path": os.path.abspath(path), "file": file, "roots": list(raw.get("roots") or ())}
        if raw.get("rate_hz") is not None:
            spec["rate_hz"] = _number(raw["rate_hz"], "`controller.rate_hz`", positive=True)
    for key in ("root", "python_from"):
        if raw.get(key):
            spec[key] = str(raw[key])
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("`controller.seed` is a whole number")
    spec["seed"] = seed
    if "programs" not in spec:
        limit = raw.get("step_limit_s")
        spec["step_limit_s"] = STEP_LIMIT_S if limit is None else _number(
            limit, "`controller.step_limit_s`", positive=True)
    if raw.get("python"):
        spec["python"] = str(raw["python"])
    spec["sensors"], sensor_words = _sensors(raw.get("sensors"), joints, inputs, together, parts,
                                             raw.get("actuators"))
    spec["outputs"] = _outputs(raw.get("outputs"), together)
    spec["actuators"], words = _actuators(raw.get("actuators"), joints, drives, inputs,
                                          notes, problems)
    for n, s in spec["sensors"].items():
        motor = (spec["actuators"].get(s.get("actuator")) or {}).get("motor")
        if s["kind"] == "current" and motor and motors.motor(
                dict(motor, type=spec["actuators"][s["actuator"]]["kind"])).kt is None:
            problems.append(f"controller.sensors.{n}: the motor of {s['actuator']} states no stall "
                            f"current (`stall_current_a`), so its current is not known")
    both = sorted(set(spec["outputs"]) & set(spec["actuators"]))
    if both:
        raise ValueError(f"`controller`: {both[0]!r} is both an actuator and an output")
    return spec, words, sensor_words


# ── the answer ──────────────────────────────────────────────────────────────

def ideal(spec):
    """What the run takes as ideal (CONTROLLER_SIM.md 7)."""
    out = []
    for name, s in sorted(spec["sensors"].items()):
        held = ("another simulation's value, held between exchanges; "
                if s["kind"] in ("signal", "temperature") else "")
        on = s.get("joint") or s.get("part") or s.get("actuator")
        none = [words for key, words in (("noise_rms", "noise"), ("delay_s", "delay"), ("bias", "bias"))
                if not s.get(key)]
        said = held + ("no " + (", ".join(none[:-1]) + " or " if none[1:] else "") + none[-1] if none
                       else "its noise, delay and bias as stated")
        if not s.get("rate_hz"):
            said += ", read at the instant it is asked"
        if "resolution" not in s and s["kind"] != "switch":
            said += ", and not quantised"
        out.append(f"sensor {name} ({s['kind']}" + (f" on {on}" if on else "") + f"): {said}")
    out += ["the commands are held exactly between control steps and act at once: "
            "no driver delay, dead band or PWM ripple",
            "no backlash, dead band or friction at rest in any joint unless stated "
            "(`friction`, `damping`)",
            "gear links are couplings at their ratio, not teeth in contact",
            "contacts are MuJoCo's soft contacts",
            "the controller's timing is this computer's: " + TIMING]
    return out


def assumptions(spec, block):
    rate = block.get("rate_hz")
    if spec.get("programs"):
        held = spec["clock"] == "held"
        out = [f"the {spec['file']} are the person's own code, unfenced: they can read and write files, use "
               f"the network and start programs; what they command is held until they command again "
               f"(zero-order hold)",
               ("their clock is the simulation's: time moves only while every one of them waits, so "
                "computing takes no simulated time however slow or fast this computer is, and a real "
                "processor's delay is not in the run unless the code sleeps for it" if held else
                f"the simulation keeps pace with this computer's clock, so their computing takes time "
                f"and a run does not repeat exactly; the physics was at most "
                f"{block.get('behind_s_max', 0):g} s behind (t = {block.get('behind_at_t_s', 0):g} s)")]
    else:
        out = [f"the controller {spec['file']} runs in a process of its own (`python -I`), "
               f"unfenced, as the person's own code; step() is called "
               + (f"at {rate:g} Hz of simulated time (every {block['period_steps']} steps, "
                  f"from {block['rate_hz_from']})" if rate else "at no rate (it never started)")
               + "; its commands are held between calls (zero-order hold)"]
    if spec.get("python_from"):
        out.append(f"the Python used is {spec.get('python') or 'the simulation engine' + chr(39) + 's own'}"
                   f" ({spec['python_from']})")
    out += ["an actuator never commanded gives no torque; one not named in a step keeps "
           "its last command",
           f"random is seeded with {spec['seed']} (numpy's global generator too, when "
           f"numpy is there), so a run repeats"]
    kinds = {a["kind"] for a in spec["actuators"].values()}
    if kinds & set(MOTOR_KINDS):
        out += [motors.NO_INDUCTANCE,
                "a motor's torque is computed at the joint's speed at every physics step "
                "(its torque-speed line through the transmission: N eta times the motor's "
                "torque, its speed N times the joint's); the efficiency is applied the same "
                "way whether the motor lifts the load or is driven by it",
                "a motor's current is its winding current, |torque| / Kt plus the no-load "
                "current; what a PWM driver draws from its supply can be less",
                "a rotor's inertia counts only when stated (`rotor_inertia_kgm2`, at the "
                "motor's shaft, reflected as N^2 J)"]
    if "servo" in kinds:
        out.append("a servo's own loop runs at every physics step and sets its motor's "
                   "duty to (kp e - kd w) / stall torque within -1..1, so at rest it gives "
                   "kp e and its motor's own torque-speed slope always damps it; any "
                   "tracking, overshoot or settling figure rests on its gains, which are "
                   "a guess unless stated; whether it can hold rests only on its stall "
                   "torque. No dead band, no current limit and no travel limit of the "
                   "servo itself are modelled")
    return out


def lines(spec, block):
    """The controller's lines of the summary."""
    out = []
    if not block:
        return out
    stopped = block.get("stopped")
    if stopped:
        out.append(f"the controller stopped the run at t = {stopped['t_s']:g} s: "
                   f"{stopped['why']}")
    host = block.get("host_step_us") or {}
    for name, p in (block.get("programs") or {}).items():
        run = p["run"] if isinstance(p["run"], str) else " ".join(p["run"])
        words = f"program {name} ({run}): {p['turns']} turns"
        if p.get("turn_us_mean") is not None:
            words += f", {p['turn_us_mean']:.3g} µs each on this computer"
        if p.get("python"):
            words += f", {p['python']}"
        out.append(words)
    out += [f"NOT HELD TO THE CLOCK: {w}" for w in block.get("not_held") or []]
    out += [f"{e['program']} raised {e['error']}" + (f" at {e['where']}" if e.get("where") else "")
            + f" (t = {e['t_s']:g} s)" for e in (block.get("raised") or []) if not e.get("fatal")]
    out += list(block.get("program_notes") or []) + list(block.get("sensor_notes") or [])
    if block.get("rate_hz"):
        out.append(f"the controller ran {block['steps']} steps at {block['rate_hz']:g} Hz; "
                   f"step() took {host.get('mean', 0):.3g} µs on average, "
                   f"{host.get('max', 0):.3g} µs at most, on this computer ({TIMING})")
    for name, a in block.get("actuators", {}).items():
        unit = a["torque_unit"]
        words = (f"actuator {name} ({a['kind']} on {a['joint']}): torque up to "
                 f"{abs(a['torque_peak'] or 0):.4g} {unit} (t = {a['torque_peak_t_s']:g} s), "
                 f"{a['torque_end']:.4g} at the end" if a.get("torque_peak") is not None
                 else f"actuator {name}: never acted")
        frac = a.get("saturated_fraction")
        if frac:
            words += (f"; SATURATED {frac * 100:.3g} % of the run, first at t = "
                      f"{a['saturated_first_t_s']:g} s ({a['saturated_means']})")
        elif frac is not None and (a["kind"] != "torque" or a.get("max") is not None):
            words += "; never saturated"
        if a.get("current_peak_a") is not None:
            words += (f"; current up to {a['current_peak_a']:.4g} A, mean "
                      f"{a['current_mean_a']:.4g} A")
        elif "current_why" in a:
            words += "; current " + a["current_why"]
        out.append(words)
    for e in block.get("clipped", []) + block.get("ignored", []):
        out.append(f"command {e['kind'].upper()} ({e['actuator']}): {e['what']}; first at "
                   f"t = {e['first_t_s']:g} s, {e['count']} time"
                   f"{'' if e['count'] == 1 else 's'}")
    if block.get("rate_note"):
        out.append(block["rate_note"])
    return out
