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

SENSOR_KINDS = ("encoder", "tachometer")
#: Sensor kinds of the design note that are not built yet (its step 4).
LATER_SENSORS = ("imu", "switch", "distance", "force", "current")
#: Sensor fields of the design note that are not built yet (its step 4).
LATER_SENSOR_FIELDS = ("noise", "latency_s", "bias", "rate_hz", "pin")
ACTUATOR_KINDS = ("torque", "dc", "servo")
#: Actuators with a motor model (`motors.py`).
MOTOR_KINDS = ("dc", "servo")
#: Wall seconds one call of step() may take unless `step_limit_s` says
#: (`dyn_control.STEP_LIMIT_S`).
STEP_LIMIT_S = 1.0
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


def _sensors(raw, joints, inputs, together=False):
    out, words = {}, {}
    for name, s in sorted(_named(raw, "sensors").items()):
        what = f"controller.sensors.{name}"
        kind = s.get("kind")
        if kind == "signal":
            if not together:
                raise ValueError(f"`{what}`: a \"signal\" reads another simulation, so it is for "
                                 f"`simulate(\"coupled\")`")
            out[name] = {"kind": "signal", "unit": s.get("unit")}
            words[name] = f"the signal {s.get('of')}, exact, as of the last exchange"
            continue
        if kind in LATER_SENSORS:
            raise ValueError(f"`{what}`: a {kind} sensor is not built in here, where the kinds are "
                             f"{' and '.join(SENSOR_KINDS)}: a `world` file gives the controller any "
                             f"sensor it can work out, with `w.sensor(name, read, rate_hz=, delay_s=)`")
        if kind not in SENSOR_KINDS:
            raise ValueError(f"`{what}.kind` is one of {', '.join(SENSOR_KINDS)}")
        later = sorted(set(s) & set(LATER_SENSOR_FIELDS))
        if later:
            raise ValueError(f"`{what}`: {later[0]!r} is not built in here: these two sensors are "
                             f"ideal, quantised only by a stated count. A `world` file's "
                             f"`w.sensor(...)` has a rate, a delay and whatever noise it is written with")
        joint, motion = _joint(s, what, joints)
        count_field = "counts_per_mm" if motion == "slider" else "counts_per_rev"
        stray = sorted(set(s) - {"kind", "joint", "source", count_field})
        if stray:
            raise ValueError(f"`{what}` has no field {stray[0]!r} (it takes kind, joint, "
                             f"{count_field}, source)")
        entry = {"kind": kind, "joint": joint}
        unit = "mm" if motion == "slider" else "deg"
        said = f"{kind} on {joint}"
        if s.get(count_field) is not None:
            count = s[count_field]
            if not isinstance(count, dict):
                count = {"value": count, "source": s.get("source")}
            value, source = inputs.sourced(count, f"the {count_field} of sensor {name}",
                                           positive=True)
            entry["resolution"] = (1.0 if motion == "slider" else 360.0) / value
            entry[count_field] = value
            said += f", {value:g} {count_field.replace('_', ' ')} ({source})"
        else:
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


def read(raw, joints, drives, inputs, problems=None, together=False):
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
                               "sensors", "actuators", "outputs", "python", "command", "cwd",
                               "start_limit_s", "read"})
    if stray:
        raise ValueError(f"`controller` has no field {stray[0]!r} (it takes file or command, rate_hz, "
                         f"seed, step_limit_s, start_limit_s, sensors, actuators, outputs, python)")
    command = raw.get("command")
    if command is not None:
        if not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command):
            raise ValueError("`controller.command` is the program and its arguments, a list of texts, e.g. "
                             "[\"node\", \"controllers/arm.js\"]")
        if raw.get("file"):
            raise ValueError("`controller` states a `file`, or a `command`, not both")
        if raw.get("rate_hz") is None:
            raise ValueError("`controller.rate_hz` is needed with a `command`: how often it is asked")
    file = " ".join(command) if command else raw.get("file")
    if not isinstance(file, str) or not file.strip():
        raise ValueError("`controller.file` names the controller, e.g. "
                         "\"controllers/arm.py\" in the project")
    path = None if command else raw.get("path") or (file if os.path.isabs(file) else None)
    if not path and not command:
        raise ValueError(f"`controller.file` {file!r} is found in the project's folder by "
                         f"the harness; called on the kernel directly, give an absolute "
                         f"path")
    if path and not os.path.isfile(path):
        raise ValueError(f"`controller.file` {file!r} is not a file ({path}); "
                         f"{_controllers_beside(path)}")
    spec = {"command": command, "cwd": raw.get("cwd"), "file": file} if command else {
        "path": os.path.abspath(path), "file": file}
    if raw.get("read"):
        spec["read"] = list(raw["read"])
    if raw.get("start_limit_s") is not None:
        spec["start_limit_s"] = _number(raw["start_limit_s"], "`controller.start_limit_s`", positive=True)
    if raw.get("rate_hz") is not None:
        spec["rate_hz"] = _number(raw["rate_hz"], "`controller.rate_hz`", positive=True)
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("`controller.seed` is a whole number")
    spec["seed"] = seed
    limit = raw.get("step_limit_s")
    spec["step_limit_s"] = STEP_LIMIT_S if limit is None else _number(
        limit, "`controller.step_limit_s`", positive=True)
    if raw.get("python"):
        spec["python"] = str(raw["python"])
    spec["sensors"], sensor_words = _sensors(raw.get("sensors"), joints, inputs, together)
    spec["outputs"] = _outputs(raw.get("outputs"), together)
    spec["actuators"], words = _actuators(raw.get("actuators"), joints, drives, inputs,
                                          notes, problems)
    both = sorted(set(spec["outputs"]) & set(spec["actuators"]))
    if both:
        raise ValueError(f"`controller`: {both[0]!r} is both an actuator and an output")
    return spec, words, sensor_words


# ── the answer ──────────────────────────────────────────────────────────────

def ideal(spec):
    """What the run takes as ideal (CONTROLLER_SIM.md 7)."""
    out = []
    for name, s in sorted(spec["sensors"].items()):
        if s["kind"] == "signal":
            out.append(f"sensor {name}: another simulation's value, held between exchanges, with no "
                       f"noise or delay of its own")
            continue
        out.append(f"sensor {name} ({s['kind']} on {s['joint']}): no noise, delay or "
                   f"bias, read at every control step"
                   + ("" if "resolution" in s else ", and not quantised"))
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
    how = "a program of the project's own" if spec.get("command") else "`python -I`"
    out = [f"the controller {spec['file']} runs in a process of its own ({how}), "
           f"unfenced, as the person's own code; step() is called "
           + (f"at {rate:g} Hz of simulated time (every {block['period_steps']} steps, "
              f"from {block['rate_hz_from']})" if rate else "at no rate (it never started)")
           + "; its commands are held between calls (zero-order hold)",
           "an actuator never commanded gives no torque; one not named in a step keeps "
           "its last command",
           f"its program was given the seed {spec['seed']}, and whether a run repeats is its own doing"
           if spec.get("command") else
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
    if block.get("rate_hz"):
        ran = f"the controller ran {block['steps']} steps at {block['rate_hz']:g} Hz; "
        if host.get("max"):
            out.append(ran + f"step() took {host.get('mean', 0):.3g} µs on average, "
                             f"{host['max']:.3g} µs at most, on this computer ({TIMING})")
        else:                                   # a program of its own says what it commands and not how long it took
            trip = block.get("round_trip_us") or {}
            out.append(ran + f"an answer took {trip.get('mean', 0):.3g} µs on average, {trip.get('max', 0):.3g} µs at "
                             f"most, there and back on this computer (not what a microcontroller would take)")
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
