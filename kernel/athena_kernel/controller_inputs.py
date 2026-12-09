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

THE HARNESS INFORMS: a figure with no source is kept as a `guess`, used and
named. Only a name that is not there (a file, a joint), a kind or field this
build does not have, or a wrong shape is refused, in a sentence naming what
there is.
"""
import os

SENSOR_KINDS = ("encoder", "tachometer")
#: Sensor kinds of the design note that are not built yet (its step 4).
LATER_SENSORS = ("imu", "switch", "distance", "force", "current")
#: Sensor fields of the design note that are not built yet (its step 4).
LATER_SENSOR_FIELDS = ("noise", "latency_s", "bias", "rate_hz", "pin")
ACTUATOR_KINDS = ("torque",)
#: Wall seconds one call of step() may take, by default and at most
#: (`dyn_control.STEP_LIMIT_S`, `MAX_STEP_LIMIT_S`).
STEP_LIMIT_S = 1.0
MAX_STEP_LIMIT_S = 30.0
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


def _sensors(raw, joints, inputs):
    out, words = {}, {}
    for name, s in sorted(_named(raw, "sensors").items()):
        what = f"controller.sensors.{name}"
        kind = s.get("kind")
        if kind in LATER_SENSORS:
            raise ValueError(f"`{what}`: a {kind} sensor is not built yet "
                             f"(CONTROLLER_SIM.md step 4); this build reads "
                             f"{' and '.join(SENSOR_KINDS)}")
        if kind not in SENSOR_KINDS:
            raise ValueError(f"`{what}.kind` is one of {', '.join(SENSOR_KINDS)}")
        later = sorted(set(s) & set(LATER_SENSOR_FIELDS))
        if later:
            raise ValueError(f"`{what}`: {later[0]!r} is not built yet (CONTROLLER_SIM.md "
                             f"step 4): this build's sensors are ideal, quantised only by a "
                             f"stated count")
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


def _actuators(raw, joints, drives, inputs):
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


def read(raw, joints, drives, inputs):
    """(the engine's controller spec, {joint: words}, {sensor: words}) or
    (None, {}, {}) when there is no controller. Raises ValueError with a
    sentence for a name that is not there or a wrong shape."""
    if raw in (None, {}):
        return None, {}, {}
    if not isinstance(raw, dict):
        raise ValueError("`controller` is {file, rate_hz, seed, sensors, actuators}")
    stray = sorted(set(raw) - {"file", "path", "rate_hz", "seed", "step_limit_s",
                               "sensors", "actuators", "python"})
    if stray:
        raise ValueError(f"`controller` has no field {stray[0]!r} (it takes file, rate_hz, "
                         f"seed, step_limit_s, sensors, actuators)")
    file = raw.get("file")
    if not isinstance(file, str) or not file.strip():
        raise ValueError("`controller.file` names the controller, e.g. "
                         "\"controllers/arm.py\" in the project")
    path = raw.get("path") or (file if os.path.isabs(file) else None)
    if not path:
        raise ValueError(f"`controller.file` {file!r} is found in the project's folder by "
                         f"the harness; called on the kernel directly, give an absolute "
                         f"path")
    if not os.path.isfile(path):
        raise ValueError(f"`controller.file` {file!r} is not a file ({path}); "
                         f"{_controllers_beside(path)}")
    spec = {"path": os.path.abspath(path), "file": file}
    if raw.get("rate_hz") is not None:
        spec["rate_hz"] = _number(raw["rate_hz"], "`controller.rate_hz`", positive=True)
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("`controller.seed` is a whole number")
    spec["seed"] = seed
    limit = raw.get("step_limit_s")
    spec["step_limit_s"] = STEP_LIMIT_S if limit is None else min(
        MAX_STEP_LIMIT_S, _number(limit, "`controller.step_limit_s`", positive=True))
    if raw.get("python"):
        spec["python"] = str(raw["python"])
    spec["sensors"], sensor_words = _sensors(raw.get("sensors"), joints, inputs)
    spec["actuators"], words = _actuators(raw.get("actuators"), joints, drives, inputs)
    return spec, words, sensor_words


# ── the answer ──────────────────────────────────────────────────────────────

def ideal(spec):
    """What the run takes as ideal (CONTROLLER_SIM.md 7)."""
    out = []
    for name, s in sorted(spec["sensors"].items()):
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
    out = [f"the controller {spec['file']} runs in a process of its own (`python -I`), "
           f"unfenced, as the person's own code; step() is called "
           + (f"at {rate:g} Hz of simulated time (every {block['period_steps']} steps, "
              f"from {block['rate_hz_from']})" if rate else "at no rate (it never started)")
           + "; its commands are held between calls (zero-order hold)",
           "an actuator never commanded gives no torque; one not named in a step keeps "
           "its last command",
           f"random is seeded with {spec['seed']} (numpy's global generator too, when "
           f"numpy is there), so a run repeats"]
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
