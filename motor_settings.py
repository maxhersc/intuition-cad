"""Motor figures from the project's `electrical.json`, handed to `simulate("drive")`.

A motor is a bought body, so its numbers live on its component's record
(`components.<id>.ratings`, each `{value, source}`), where `electrical.py`
already keeps sourced ratings. The kernel never sees the project: this turns

    motors: {"elbow": "elbow_servo"}                     a component id, or the
    motors: {"elbow": {"body": "Servo3"}}                body it IS
    motors: {"elbow": {"component": "elbow_servo",
                       "transmission": {...}, "count": 2}}

into that component's figures. A controller's actuators (`simulate("motion",
controller=...)`) name theirs the same way, or as "electrical:<id>". A figure the call states wins and keeps the
call's source; every other keeps the rating's own. Nothing is looked up from a
table, nothing is written, and nothing refuses: what cannot be resolved travels
to the answer as a sentence. No kernel, no model, no network.

Rating names read: the motor fields of `kernel/athena_kernel/motors.py`
(`FIELDS`). A component's kind `servo` reads as a servo, `motor` as a DC motor.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import electrical

ORIGIN = electrical.FILE
#: The motor fields that state one quantity: a call that states one of a group
#: takes over from every rating of that group.
GROUPS = (("stall_torque_nm", "stall_torque_kgf_cm"),
          ("no_load_speed_rad_s", "no_load_speed_rpm", "sec_per_60deg"))
#: Component kinds that are motors.
MOTOR_KINDS = ("servo", "motor")
#: How a controller's actuator may name a component: "electrical:M1".
PREFIX = "electrical:"


def _motors():
    """The kernel's FreeCAD-free motor model, loaded from beside this file."""
    name = "athena_kernel_motors"
    if name not in sys.modules:
        path = Path(__file__).resolve().parent / "kernel" / "athena_kernel" / "motors.py"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


motors = _motors()


def project_folder():
    """The project the current turn or call belongs to (`runtime.use_project`)."""
    import runtime      # at call time: runtime imports llm, which asks this
    return getattr(runtime, "_project_folder", None)


def _find(record, name):
    """(component id, '') for a component id or the body a component IS, else
    ('', why)."""
    if name in record.components:
        return name, ""
    found = [cid for cid, c in record.components.items() if c.get("body") == name]
    if len(found) == 1:
        return found[0], ""
    if found:
        return "", (f"{name!r} is the body of several components of {ORIGIN} "
                    f"({', '.join(found)}): name the one meant")
    have = ", ".join(record.components) or "none"
    return "", f"{ORIGIN} has no component, and no component's body, called {name!r} (components: {have})"


def _resolve(joint, entry, record, problem, notes):
    """One joint's motor spec with its component's figures under it."""
    if isinstance(entry, str):
        entry = {"component": entry}
    if not isinstance(entry, dict) or not (entry.get("component") or entry.get("body")):
        return entry, None
    spec = dict(entry)
    asked = str(spec.get("component") or spec.get("body"))
    if problem:
        cid, why = "", problem
    elif record is None:
        cid, why = "", f"there is no project folder, so no {ORIGIN} was read for {asked!r}"
    else:
        cid, why = _find(record, asked)
    if not cid:
        spec["component"] = asked
        spec.pop("body", None)
        spec["unresolved"] = why
        return spec, None
    component = record.components[cid]
    spec["component"] = cid
    if component.get("body"):
        spec["body"] = component["body"]
    else:
        spec.pop("body", None)
    kind = component.get("kind")
    if not spec.get("type"):
        if kind in MOTOR_KINDS:
            spec["type"] = "servo" if kind == "servo" else "dc"
        else:
            notes.append(f"{joint}: component {cid} is of kind {kind or 'none'}, not servo or motor")
    taken = {k for k in motors.FIELDS if spec.get(k) is not None}
    for group in GROUPS:
        if taken & set(group):
            taken |= set(group)
    used = []
    for name, q in (component.get("ratings") or {}).items():
        if name not in motors.FIELDS or name in taken or q is None or q.get("value") is None:
            continue
        tag = q.get("source")
        ref = "; ".join(x for x in (q.get("ref"), f"{ORIGIN} {cid}") if x)
        source = f"{tag}: {ref}" if tag else f"guess: no source named in {ORIGIN} {cid}"
        spec[name] = {"value": q["value"], "source": source}
        used.append(name)
    if not used and not taken:
        notes.append(f"{joint}: component {cid} states no motor rating (the names read are "
                     f"{', '.join(motors.FIELDS)})")
    return spec, cid


def for_call(args, folder=None) -> dict:
    """A drive query's arguments with every named component's figures filled in,
    and what could not be used named in `settings_notes`."""
    args = dict(args or {})
    folder = folder if folder is not None else project_folder()
    record, problem = None, ""
    if folder:
        record, problem = electrical.load(folder, library=False)
    notes: list[str] = []
    asked = args.get("motors")
    used = set()
    if isinstance(asked, dict):
        resolved = {}
        for joint, entry in asked.items():
            resolved[joint], cid = _resolve(joint, entry, record, problem, notes)
            if cid:
                used.add(cid)
        args["motors"] = resolved
    ctl = args.get("controller")
    if isinstance(ctl, dict) and isinstance(ctl.get("actuators"), dict):
        # the motors of a controller's actuators (`simulate("motion")`,
        # CONTROLLER_SIM.md): "electrical:M1", a component id, {component}, {body}
        actuators = {}
        for name, entry in ctl["actuators"].items():
            if isinstance(entry, dict) and entry.get("motor") is not None:
                entry = dict(entry)
                motor = entry["motor"]
                if isinstance(motor, str) and motor.startswith(PREFIX):
                    motor = motor[len(PREFIX):]
                entry["motor"], cid = _resolve(f"actuator {name}", motor, record, problem,
                                               notes)
                if cid:
                    used.add(cid)
            actuators[name] = entry
        args["controller"] = dict(ctl, actuators=actuators)
    if problem:
        notes.append(problem)
    elif record is not None:
        spare = [f"{cid}" + (f" (body {c['body']})" if c.get("body") else "")
                 for cid, c in record.components.items()
                 if c.get("kind") in MOTOR_KINDS and cid not in used]
        if spare:
            how = ("an actuator's `motor`" if isinstance(ctl, dict)
                   else "`motors` {joint: component}")
            notes.append(f"{ORIGIN} also records {', '.join(spare)}, assigned to no joint in "
                         f"this call ({how})")
    if notes:
        args["settings_notes"] = list(args.get("settings_notes") or []) + notes
    return args
