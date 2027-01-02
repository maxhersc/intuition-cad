"""`simulate("motion", ...)`: the design run forward in time under gravity,
the drives the caller states and a payload (SIMULATION_DYNAMICS.md 3.4).

The kernel's part of it. Read-only, like every query in `mechanics.py`:

1. the arguments are read, each physical number with its source (`datasheet |
   brief | measured | calculated | guess`); a number with no source is KEPT and
   tagged `guess` (the caller's own estimate), USED like any other and listed in
   the answer (`guessed`, the summary), never a reason to withhold a result
   (SOURCES_INFORM.md);
2. the design is exported (`dyn_export.export`), as built, into a folder kept
   by the design state;
3. the ENGINE (`dyn_engine.py`, MuJoCo) runs in A PROCESS OF ITS OWN with the
   harness's Python (`ATHENA_ENGINE_PYTHON`, set by kernel_client), on two
   files, so a crash or a long run never touches the design;
4. every contact the engine saw between two parts (on convex collision shapes,
   which can be bigger than the part) is checked again on the EXACT solids at
   that pose (`mechanics._pair_state`) before it is called a collision;
5. the answer: each joint's value and load against time with the peak and when
   it happens, what each joint's shaft carries, each base's reaction and
   whether it leaves the table, contacts, the energy balance, and the full
   series in a file.

THE HARNESS INFORMS AND NEVER REFUSES on a result: no engine, a crash, a run
cut by its time limit, an incomplete mass, an energy drift over 1 % are each
said, and an answer that rests on one is not `measured` cleanly (an acceptance
item reading it would say NOT MEASURED). A figure that is the caller's own
estimate is not one of them: it is used and named. Only an argument that
names nothing there (a joint, a body) or is the wrong shape is refused, in a
sentence naming what exists.

THE DRIVE INTERFACE, for a motor model to sit behind (`motors.py` is another
session's): per joint, one of

    "hold" | {"hold": true}            held where it starts
    {"path": [[t_s, value], ...]}      made to follow it (minimum-jerk between
                                       points: rest to rest)
    {"torque": v | [[t_s, v], ...], "source": ...}   a stated torque (N*m, or N
                                       on a slider), straight between points
    {"servo": {"target": v | [[t_s, v], ...], "kp": {value, source} (N*m per
               deg), "kd": {value, source} (N*m*s per deg),
               "max_torque": {value, source} (N*m)}}   a position loop
    "free" (or not named)              swings free

A hold and a path report the torque they took (`drive_*`): what a motor would
have to give. Servo gains are published nowhere, so a servo's tracking rests on
them and the answer names them when they are the caller's own estimate.

SPRINGS (`springs`, `springs.py`): a spring, damper and stops at a joint, in
mm, N/mm and N*s/mm on a slider, deg, N*m/deg and N*m*s/deg on a hinge.

A CONTROLLER (`controller`, CONTROLLER_SIM.md) puts the person's own
`controllers/<name>.py` in charge of named actuators, reading named sensors, at
its own rate, in a process of its own (`controller_inputs.py` reads the
argument, `dyn_control.py` runs it in the engine). The harness finds the file in
the project (`controller_settings.py`); the kernel never reads the project.
"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import time

import FreeCAD as App

from . import assembly, controller_inputs, dyn_export, dyn_fleet, dyn_world, files_read, kept_results, model, springs as sprung, structural
from .model import KernelError

ENGINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dyn_engine.py")
#: The step when the caller states none. MuJoCo's semi-implicit Euler
#: (`dyn_engine.INTEGRATOR`) loses energy in proportion to the step: a 100 mm
#: pendulum swinging 30 deg for 100 periods drifts 0.49 % at 1 ms, 0.097 % at
#: 0.2 ms and 0.049 % at 0.1 ms (`test_dyn_engine`); the energy balance of every
#: answer says whether it was fine enough for the design.
DT_S = 0.0002
#: The longest a run may take unless the call says (`time_limit_s`). Seconds of wall time.
TIME_LIMIT_S = 30.0
#: Most steps one run may ask for.
MAX_STEPS = 2_000_000
#: An energy residual over this fraction of the run's energy scale says the
#: step was too coarse.
DRIFT_WARN = 0.01
#: A shared volume under this is a touch, not a collision (as `sweep`). mm3.
HIT_MM3 = 1e-3

NOT_MEASURED = "NOT MEASURED"


def _r(v, places=6):
    return None if v is None else round(float(v), places) + 0.0


def engine_python():
    """The Python that runs the engine: `AI_CAD_DYN_PYTHON`, else the
    harness's (`ATHENA_ENGINE_PYTHON`), else None."""
    for var in ("AI_CAD_DYN_PYTHON", "ATHENA_ENGINE_PYTHON"):
        named = os.environ.get(var, "").strip()
        if named:
            return named
    return None


# ── reading the arguments ───────────────────────────────────────────────────

class _Inputs:
    def __init__(self):
        self.guessed, self.notes = [], []

    def sourced(self, raw, what, positive=False, nonneg=False, vector=False):
        """A stated number (or [x, y, z]) and its source: `v`, or
        {value, source}. A missing or untagged source is kept as a guess."""
        source = None
        if isinstance(raw, dict):
            stray = set(raw) - {"value", "source"}
            if stray:
                raise ValueError(f"{what} has no field {sorted(stray)[0]!r}: it is "
                                 f"{{value, source}}")
            source, raw = raw.get("source"), raw.get("value")
        value = (structural.point(raw, what) if vector else
                 structural.number(raw, what, positive=positive, nonneg=nonneg))
        return value, self.tag(source, what)

    def tag(self, source, what):
        text = " ".join(str(source or "").split())
        head = text.split(":", 1)[0].strip().lower()
        if head not in structural.SOURCE_TAGS:
            self.guessed.append(what)
            self.notes.append(f"{what} has {'no source' if not text else f'the source {text!r}, which starts with no tag'}, "
                              f"so it is kept as a guess")
            return "guess: " + (text or "no source given")
        if head == "guess":
            self.guessed.append(what)
        return text


def _points(raw, what, positive_time=True):
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return [[0.0, float(raw)]]
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{what} is a number or a list of [t_s, value] points")
    out, last = [], -math.inf
    for k, p in enumerate(raw):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ValueError(f"{what}[{k}] must be [t_s, value]")
        t = structural.number(p[0], f"{what}[{k}][0]", nonneg=True)
        if t < last:
            raise ValueError(f"{what}: the times must not go backwards (point {k})")
        last = t
        out.append([t, structural.number(p[1], f"{what}[{k}][1]")])
    return out


def _drives(drive, joints, inputs):
    if drive in (None, {}):
        return {}, {}
    if not isinstance(drive, dict):
        raise ValueError("`drive` is {joint: \"hold\" | {path} | {torque, source} | "
                         "{servo} | \"free\"}")
    out, said = {}, {}
    for name, spec in drive.items():
        if name not in joints:
            raise ValueError(f"`drive` names {name!r}, which is not a joint. The "
                             f"joints are {sorted(joints) or 'none'}")
        motion = joints[name]["motion"]
        if motion in ("rigid", "ball"):
            raise ValueError(f"`drive[{name}]`: a {motion} joint cannot be driven")
        if spec in ("free", None):
            continue
        if spec == "hold" or spec == {"hold": True}:
            out[name], said[name] = {"kind": "hold"}, "held where it starts"
            continue
        if not isinstance(spec, dict) or len(set(spec) - {"source"}) != 1:
            raise ValueError(f"`drive[{name}]` is one of \"hold\", {{\"path\": ...}}, "
                             f"{{\"torque\": ..., \"source\": ...}}, {{\"servo\": ...}}, "
                             f"\"free\"")
        unit = "N" if motion == "slider" else "N*m"
        if "path" in spec:
            out[name] = {"kind": "path", "points": _points(spec["path"], f"drive[{name}].path")}
            said[name] = "made to follow a path (minimum-jerk between its points)"
        elif "torque" in spec:
            pts = _points(spec["torque"], f"drive[{name}].torque")
            src = inputs.tag(spec.get("source"), f"the torque on {name}")
            out[name] = {"kind": "torque", "points": pts}
            said[name] = f"a stated torque in {unit} ({src})"
        elif "servo" in spec:
            sv = spec["servo"]
            if not isinstance(sv, dict) or "target" not in sv:
                raise ValueError(f"`drive[{name}].servo` is {{target, kp, kd, max_torque}}")
            stray = set(sv) - {"target", "kp", "kd", "max_torque"}
            if stray:
                raise ValueError(f"`drive[{name}].servo` has no field {sorted(stray)[0]!r}")
            tgt = sv["target"]
            target = _points(tgt, f"drive[{name}].servo.target") if isinstance(tgt, list) \
                else structural.number(tgt, f"drive[{name}].servo.target")
            kp, kps = inputs.sourced(sv.get("kp"), f"the servo gain kp of {name}", positive=True)
            kd, kds = inputs.sourced(sv.get("kd", {"value": 0, "source": kps}),
                                     f"the servo gain kd of {name}", nonneg=True)
            item = {"kind": "servo", "target": target, "kp": kp, "kd": kd}
            words = f"a servo loop, kp {kp:g} {unit}/{'mm' if motion == 'slider' else 'deg'} ({kps})"
            if sv.get("max_torque") is not None:
                mx, mxs = inputs.sourced(sv["max_torque"], f"the servo torque limit of {name}",
                                         positive=True)
                item["max"] = mx
                words += f", limited to {mx:g} {unit} ({mxs})"
            out[name], said[name] = item, words
        else:
            raise ValueError(f"`drive[{name}]` has no field {sorted(spec)[0]!r}")
    return out, said


def _per_joint(raw, what, joints, inputs):
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"`{what}` is {{joint: {{value, source}}}}")
    out = {}
    for name, v in raw.items():
        if name not in joints:
            raise ValueError(f"`{what}` names {name!r}, which is not a joint. The joints "
                             f"are {sorted(joints)}")
        out[name] = inputs.sourced(v, f"the {what} of {name}", nonneg=True)[0]
    return out


def _payloads(payload, bodies, inputs):
    if payload in (None, [], {}):
        return []
    items = payload if isinstance(payload, list) else [payload]
    out = []
    for n, p in enumerate(items):
        label = "payload" if len(items) == 1 else f"payload[{n}]"
        if not isinstance(p, dict):
            raise ValueError(f"`{label}` is {{body, mass_g, source, at}}")
        stray = set(p) - {"body", "mass_g", "source", "at", "name"}
        if stray:
            raise ValueError(f"`{label}` has no field {sorted(stray)[0]!r}")
        if p.get("body") not in bodies:
            raise ValueError(f"`{label}` needs `body`, the body that carries it (one of "
                             f"{sorted(bodies)})")
        source = inputs.tag(p.get("source"), f"the {label}'s mass")
        entry = {"name": p.get("name") or label, "mass_g": p.get("mass_g"),
                 "source": source, "body": p["body"]}
        if p.get("at") is not None:
            entry["at"] = p["at"]
        out.append(entry)
    return out


# ── the exact re-check ──────────────────────────────────────────────────────

def _members(scene):
    out = {}
    for o in scene.bodies:
        label = scene.part[o.Label]
        out.setdefault(label if label else f"loose:{o.Label}", []).append(o.Label)
    return out


def _values_for_pose(joints_at, scene):
    values = {}
    for dof, v in joints_at.items():
        name = dof.split(":")[0]
        if name in scene.joints and (":" not in dof or dof.endswith(":turn")
                                     or scene.joints[name]["motion"] == "slider"):
            values.setdefault(name, v)
    return values


def _recheck(contacts, export, scene):
    """Each contact the engine reported, judged on the exact solids."""
    from . import mechanics
    members = _members(scene)
    subtree = {p["name"]: set(p.get("subtree") or []) for p in export["parts"] if p["base"]}
    out = []
    for c in contacts:
        a, b = c["parts"]
        if any(x != "table" and x not in members for x in (a, b)):
            continue                        # another design's: the exact solids here are this one's
        row = {"parts": [a, b], "t_s": c["t_s"], "hull_depth_mm": c["depth_mm"],
               "hull_deepest_mm": c.get("deepest_mm")}
        try:
            pose = scene.at(_values_for_pose(c["joints"], scene), limits=False)
            shapes = pose.shapes()
            if "table" in (a, b):
                other = b if a == "table" else a
                place = App.Placement()
                for base, state in (c.get("base") or {}).items():
                    if other in subtree.get(base, ()):
                        q = state["quat"]           # MuJoCo: w, x, y, z
                        place = App.Placement(App.Vector(*state["pos_mm"]),
                                              App.Rotation(q[1], q[2], q[3], q[0]))
                low = min(model.bbox(shapes[x].transformed(place.toMatrix())).ZMin
                          for x in members.get(other, []))
                row["exact_lowest_mm"] = _r(low, 4)
                if low < -0.01:
                    row["verdict"] = "collision"
                    row["words"] = (f"{other} reaches {-low:.3f} mm below the table at "
                                    f"t = {c['t_s']:g} s (exact solids)")
                else:
                    row["verdict"] = "hull only"
                    row["words"] = (f"{other}'s collision shape touched the table at "
                                    f"t = {c['t_s']:g} s, but its exact solid stays "
                                    f"{low:.3f} mm above it: not a collision")
            else:
                overlap, gap = mechanics._pair_state(
                    shapes, members.get(a, []), members.get(b, []), True, 0.5)
                row["exact_overlap_mm3"] = _r(overlap, 4)
                row["exact_gap_mm"] = None if gap is None or gap == math.inf else _r(gap, 4)
                if overlap > HIT_MM3:
                    row["verdict"] = "collision"
                    row["words"] = (f"{a} and {b} collide at t = {c['t_s']:g} s: their "
                                    f"exact solids share {overlap:.3f} mm3")
                elif gap is not None and gap <= 0.01:
                    row["verdict"] = "touch"
                    row["words"] = f"{a} and {b} touch at t = {c['t_s']:g} s (exact solids)"
                else:
                    row["verdict"] = "hull only"
                    row["words"] = (f"{a} and {b} met only on their collision shapes at "
                                    f"t = {c['t_s']:g} s; their exact solids are "
                                    f"{gap:.3f} mm apart: not a collision")
        except Exception as exc:            # a pose the kernel cannot make
            row["verdict"] = NOT_MEASURED
            row["words"] = (f"{a} and {b} met on their collision shapes at t = "
                            f"{c['t_s']:g} s; the exact solids could not be checked "
                            f"({exc})")
        out.append(row)
    return out


# ── the query ───────────────────────────────────────────────────────────────

def _not_measured(reasons, extra=None):
    out = {"measured": False, "status": NOT_MEASURED, "ok": None, "reasons": reasons,
           "summary": "NOT MEASURED: " + "; ".join(reasons)}
    out.update(extra or {})
    return out


@files_read.said
def motion(drive=None, payload=None, duration_s=1.0, dt_s=None, start=None,
           friction=None, damping=None, table_friction=None, base="auto",
           masses=None, extra=None, tip=None, collisions=True,
           frame_acceleration=None, gravity=True, samples=21,
           time_limit_s=TIME_LIMIT_S, load_case=None, controller=None,
           settings_notes=None, springs=None, world=None, convex=None, controllers=None):
    """The design run forward in time (SIMULATION_DYNAMICS.md 3.4): gravity,
    the stated drives and payload; each joint's motion and load against time
    with its peak, each base's reaction and lift-off, collisions checked on
    the exact solids, the energy balance. `load_case` {joint, side, instant,
    faces, body, fixed} (or a list) also gives `simulate("stress")`'s
    arguments for the worst instant at that joint (`dyn_loads.py`).
    `controller` {file, rate_hz, seed, sensors, actuators} runs the person's
    controller in the loop (`controller_inputs.py`). `springs` {joint:
    {stiffness, free_at, preload, damping, stop_low, ...}} (`springs.py`). `world` is the
    project's own file of what is around the design and what it senses (`dyn_world.py`).
    `controllers` {name: the same} are more of them, each in a process of its own.
    `convex`: the bodies (or true for all) that collide as one convex hull however
    hollow they are, which spares splitting them into pieces (seconds each, kept)."""
    return _motion(None, drive, payload, duration_s, dt_s, start, friction, damping,
                   table_friction, base, masses, extra, tip, collisions, frame_acceleration,
                   gravity, samples, time_limit_s, load_case, controller, settings_notes, springs, world, convex,
                   controllers)


def _motion(together, drive=None, payload=None, duration_s=1.0, dt_s=None, start=None,
            friction=None, damping=None, table_friction=None, base="auto", masses=None,
            extra=None, tip=None, collisions=True, frame_acceleration=None, gravity=True,
            samples=21, time_limit_s=TIME_LIMIT_S, load_case=None, controller=None,
            settings_notes=None, springs=None, world=None, convex=None, controllers=None):
    """`motion`; *together* (a `Together`) runs the engine in step with other simulations."""
    from . import dyn_loads
    from . import mechanics
    inputs = _Inputs()
    scene = mechanics.Scene()
    if not scene.bodies:
        raise KernelError("there is no body to move")
    joints = scene.joints
    bodies = {o.Label for o in scene.bodies}
    duration = structural.number(duration_s, "duration_s", positive=True)
    dt = DT_S if dt_s is None else structural.number(dt_s, "dt_s", positive=True)
    limit = structural.number(time_limit_s, "time_limit_s", positive=True)
    if duration / dt > MAX_STEPS:
        raise ValueError(f"{duration:g} s at {dt:g} s is {duration / dt:.0f} steps; at "
                         f"most {MAX_STEPS} may be asked for: a shorter run or a "
                         f"longer step")
    if base not in ("auto", "fixed", "table"):
        raise ValueError("`base` is \"auto\" (free on the table when it stands on it), "
                         "\"fixed\" or \"table\"")
    drives, drive_words = _drives(drive, joints, inputs)
    problems = []
    ctl, ctl_words, sensor_words = controller_inputs.read(controller, joints, drives, inputs,
                                                          problems, together is not None)
    drive_words.update(ctl_words)
    more = {}
    if controllers not in (None, {}):
        if not isinstance(controllers, dict) or not all(isinstance(n, str) and n and "/" not in n for n in controllers):
            raise ValueError("`controllers` is {name: {file | command, rate_hz, seed, sensors, actuators}}")
        driven = {a["joint"]: "controller" for a in (ctl or {}).get("actuators", {}).values()}
        for who, spec in controllers.items():
            more[who], said, _ = controller_inputs.read(spec, joints, drives, inputs, problems, together is not None)
            if more[who] is None:
                raise ValueError(f"`controllers.{who}` states no file or command")
            for a in more[who]["actuators"].values():
                if driven.setdefault(a["joint"], who) != who:
                    raise ValueError(f"the joint {a['joint']} is driven by {driven[a['joint']]} and by {who}")
            drive_words.update(said)
    fr = _per_joint(friction, "friction", joints, inputs)
    dm = _per_joint(damping, "damping", joints, inputs)
    on = sprung.read(springs, joints, inputs.tag, bodies)
    for key, s in on.items():
        if s.get("between"):
            continue
        record = joints[s["joint"]]
        if not s["stop_stiffness"] and not (key.endswith(":turn")):
            low, high = record.get("min"), record.get("max")
            if (s["stop_low"] is not None and high is not None and s["stop_low"] >= high) or \
                    (s["stop_high"] is not None and low is not None and s["stop_high"] <= low):
                raise ValueError(f"`springs[{key}]`: its stop is outside the joint's own limits "
                                 f"({low} to {high}), so the joint could be nowhere")
    mu = None
    if table_friction is not None:
        mu = inputs.sourced(table_friction, "the table's friction coefficient",
                            nonneg=True)[0]
    acc = None
    if frame_acceleration is not None:
        acc = inputs.sourced(frame_acceleration, "the frame's acceleration (m/s2)",
                             vector=True)[0]
    starts = {}
    if start not in (None, {}):
        if not isinstance(start, dict):
            raise ValueError("`start` is {joint: degrees or mm}")
        for name, v in start.items():
            if name not in joints:
                raise ValueError(f"`start` names {name!r}, which is not a joint. The "
                                 f"joints are {sorted(joints)}")
            starts[name] = structural.number(v, f"start[{name}]")
        starts = assembly.linked_values(starts)
    tip_spec = None
    if tip is not None:
        if not isinstance(tip, dict) or tip.get("body") not in bodies:
            raise ValueError(f"`tip` is {{body, at}}: a body (one of {sorted(bodies)}) "
                             f"and a point on it [x, y, z] as built")
        part = scene.part[tip["body"]]
        if part is None:
            raise ValueError(f"`tip`: {tip['body']!r} is in no part, so it does not move")
        tip_spec = {"part": part, "at_mm": list(structural.point(tip.get("at"), "tip.at"))}
    pays = _payloads(payload, bodies, inputs)
    cases = [] if load_case in (None, [], {}) else (
        load_case if isinstance(load_case, list) else [load_case])
    for n, c in enumerate(cases):
        if not isinstance(c, dict) or c.get("joint") not in joints:
            raise ValueError(f"`load_case` is {{joint, side, instant, faces, body, fixed, moment}} "
                             f"naming a joint (one of {sorted(joints)})")
        stray = set(c) - {"joint", "side", "instant", "faces", "body", "fixed", "moment"}
        if stray:
            raise ValueError(f"`load_case` has no field {sorted(stray)[0]!r}")
    extras = list(extra or [])
    if not isinstance(extras, list):
        raise ValueError("`extra` is a list of {name, mass_g, source, body, at}")

    around = _world(world)
    if convex not in (None, True, False) and not (isinstance(convex, list) and set(map(str, convex)) <= bodies):
        raise ValueError(f"`convex` is true or a list of bodies; the bodies are {sorted(bodies)}")
    if problems:
        # a motor that cannot run: what to state, never a guess at it
        return _not_measured(problems + [str(n) for n in (settings_notes or [])])
    python = (around or {}).get("python") or engine_python()
    if not python:
        return _not_measured(["no Python for the dynamics engine is known to the "
                              "kernel (ATHENA_ENGINE_PYTHON is set by kernel_client; "
                              "AI_CAD_DYN_PYTHON names one)"])
    try:
        export = dyn_export.export(masses=masses, extra=extras + pays)
    except ValueError as exc:
        raise KernelError(str(exc)) from None
    run = {"duration_s": duration, "dt_s": dt, "time_limit_s": limit,
           "drives": drives, "friction": fr, "damping": dm,
           "table_friction": mu or 0.0, "base": base, "start": starts,
           "collisions": bool(collisions), "gravity": _gravity(gravity),
           "samples": int(structural.number(samples, "samples", positive=True))}
    if on:
        run["springs"] = on
    if convex:
        run["convex"] = convex
    if acc is not None:
        run["frame_acceleration_mps2"] = list(acc)
    if tip_spec:
        run["tip"] = tip_spec
    if ctl:
        run["controller"] = ctl
    if more:
        run["controllers"] = more
    if together:
        run["exchange_steps"] = together.every
    if around:
        beside = around.pop("designs", None)
        if beside:
            whole, run = dyn_fleet.together(export, run, beside)
            joints = {**joints, **{j["name"]: dyn_fleet.record(j) for j in whole["joints"] if j["name"] not in joints}}
            for name, one in beside.items():
                inputs.guessed += [f"{name}: {g}" for g in one["request"].get("guessed", [])]
                drive_words.update({f"{name}/{j}": d["kind"] for j, d in one["request"]["run"]["drives"].items()})
            export = whole
        run["world"], run["wired"] = around, True
        if around.pop("prepare", False):        # for another world, or a script's own simulation
            return {"measured": True, "python": python, "engine": ENGINE,
                    "request": {"export": export, "run": run},
                    "guessed": sorted(set(inputs.guessed) | set(export.get("guessed", []))),
                    "complete": export["complete"], "missing": export["missing"],
                    "summary": "the design's dynamics, nothing run", "notes": inputs.notes}
    inputs.notes += [str(n) for n in (settings_notes or [])]
    work = tempfile.mkdtemp(prefix="athena-dyn-")
    started = time.monotonic()
    try:
        for c in dyn_fleet.controllers_of(run).values():
            for path in c.pop("read", None) or ():
                files_read.say(path)
        for path in (around or {}).pop("read", None) or ():
            files_read.say(path)
        req, ans = os.path.join(work, "request.json"), os.path.join(work, "answer.json")
        with open(req, "w", encoding="utf-8") as fh:
            json.dump({"export": export, "run": run}, fh)
        try:
            # a controller may take up to its step limit per call before it is
            # cut, beside the run's own limit
            every = list(dyn_fleet.controllers_of(run).values())
            grace = 180 + max([max(60, 2 * c["step_limit_s"]) for c in every] or [0]) + (
                10 * around["limits"]["build_s"] if around else 0)
            done = (together.engine if together else _engine)(
                [python, "-I", ENGINE, req, ans], work, *([] if together else [_asked, limit + grace]))
        except subprocess.TimeoutExpired:
            return _not_measured([f"the engine did not finish within {limit + 180:g} s"])
        except OSError as exc:
            return _not_measured([f"the engine's Python {python!r} could not be started "
                                  f"({exc})"])
        if not os.path.exists(ans):
            tail = (done.stderr or "").strip().splitlines()[-3:]
            reason = " ".join(tail)
            if "No module named 'mujoco'" in (done.stderr or ""):
                reason = f"mujoco is not installed in {python} (pip install mujoco)"
            return _not_measured([f"the engine wrote no answer: {reason or 'no output'}"])
        with open(ans, encoding="utf-8") as fh:
            got = json.load(fh)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if got.get("world_error"):
        where = got["world_error"]
        return _not_measured([got["error"]], {"world": {"file": dyn_world.called(around), "error": where}})
    if got.get("error"):
        reason = got["error"]
        if "mujoco" in reason and "No module" in reason:
            reason = f"mujoco is not installed in {python} (pip install mujoco)"
        return _not_measured([f"the engine failed: {reason}"])

    # the full series, kept beside the export by the run's own arguments
    runs = os.path.join(export["folder"], "runs")
    os.makedirs(runs, exist_ok=True)
    key = hashlib.sha256(json.dumps(run, sort_keys=True).encode()).hexdigest()[:16]
    series_path = os.path.join(runs, f"{key}.json")
    with open(series_path, "w", encoding="utf-8") as fh:
        series = got.pop("series")
        json.dump(series, fh)
    here = {p["name"] for p in export["parts"]} - set(run.get("design_of") or {}) | {
        n for n, d in (run.get("design_of") or {}).items() if not d}
    kept_results.keep("motion", bodies, t_s=series["t_s"],
                      bases={b: v for b, v in (series.get("bases") or {}).items() if b in here},
                      subtree={p["name"]: list(p.get("subtree") or []) for p in export["parts"]
                               if p["base"] and p["name"] in here},
                      joints={n: j["value"] for n, j in series["joints"].items() if n.split(":")[0] in scene.joints}, world=bool(around))
    if around:
        kept_results.keep("world", bodies, name=dyn_world.called(around), view=dyn_world.for_page(series["world"]),
                          checks=got["world"]["checks"])
    # the run at half the step is only compared, so its contacts are not looked at again
    contacts = [] if together and together.first else _recheck(got.get("contacts", []), export, scene)
    out = _answer(got, export, run, inputs, drive_words, contacts, series_path,
                  joints, time.monotonic() - started, sensor_words)
    kept_results.add("motion", status=out["status"],
                     slides=bool(series.get("bases")) and not run["table_friction"])
    felt = (got.get("world") or {}).get("gravity_mps2") or {}
    if isinstance(run["gravity"], list) or felt.get("start") != felt.get("end") or \
            any(abs(a - b) > 1e-4 for a, b in zip(felt.get("start") or (), (0, 0, -9.80665))):
        out["gravity_mps2"] = felt or run["gravity"]
    if cases:
        out["load_cases"] = [dyn_loads.load_case(out, **c) for c in cases]
        out["summary"] += "".join("\nload case: " + c["summary"] for c in out["load_cases"])
    return out


def _answer(got, export, run, inputs, drive_words, contacts, series_path, joints, took,
            sensor_words=None):
    every = dyn_fleet.controllers_of(run)
    ctl = run.get("controller") or next(iter(every.values()), None)
    controlled = {a["joint"]: f"{who}/{n}" if who else n for who, c in every.items() for n, a in c["actuators"].items()}
    free = [j for j in joints if j not in run["drives"] and j not in controlled
            and joints[j]["motion"] not in ("rigid",)]
    rows, lines, warnings = [], [], []
    for name, dof_rows in got["joints"].items():
        for r in dof_rows:
            unit, lu = r["unit"], r["load_unit"]
            row = {"joint": name, "dof": r["dof"], "unit": unit, "load_unit": lu,
                   "moving": joints[name]["part_one"], "fixed": joints[name]["part_two"],
                   "drive": drive_words.get(name, "free"),
                   "start": r["start"], "end": r["end"], "min": r["min"], "max": r["max"],
                   "speed_peak": r["speed_peak"],
                   "load_start": r["load_start"], "load_end": r["load_end"],
                   "load_peak": r["load_peak"], "load_peak_t_s": r["load_peak_t_s"],
                   "carried_peak": r["carried_peak"], "carried_end": r["carried_end"],
                   "at_peak": r["at_peak"]}
            for k in ("drive_start", "drive_end", "drive_peak", "drive_peak_t_s",
                      "tracking_error_peak", "worst"):
                if k in r:
                    row[k] = r[k]
            rows.append(row)
            words = (f"{r['dof']}: {r['start']:g} to {r['end']:g} {unit} (range "
                     f"{r['min']:g}..{r['max']:g}); peak load {abs(r['load_peak']):.4g} {lu} "
                     f"at t = {r['load_peak_t_s']:g} s")
            if "drive_peak" in r:
                noun = (f"actuator {controlled[name]}" if name in controlled else
                        {"hold": "hold", "path": "path", "torque": "stated torque",
                         "servo": "servo"}[run["drives"][name]["kind"]])
                words += f"; the {noun} gave up to {abs(r['drive_peak']):.4g} {lu}"
            if "tracking_error_peak" in r:
                words += f"; it lagged its path by up to {r['tracking_error_peak']:.3g} {unit}"
            lines.append(words)
    bases = got.get("bases", {})
    for b, e in bases.items():
        if e["mode"] == "table":
            if run.get("world"):
                lines.append(f"{b} went {e['path_mm']:.4g} mm and ended {[round(x, 1) for x in e['moved_mm']]} mm "
                             f"from where it started; it leaned at most {e['tilt_peak_deg']:.3g} deg")
            elif e.get("lifts_off"):
                lines.append(f"{b} LEAVES THE TABLE at t = {e['lifts_off_t_s']:g} s (a "
                             f"support point rose over {0.1:g} mm; tilt up to "
                             f"{e['tilt_peak_deg']:.3g} deg)")
            else:
                lines.append(f"{b} stays on the table (tilt at most "
                             f"{e['tilt_peak_deg']:.3g} deg); the table pushes "
                             f"{e['vertical_min_n']:.4g}..{e['vertical_max_n']:.4g} N up")
        else:
            lines.append(f"{b} is fixed in space; its fixing carries up to "
                         f"{e['reaction_peak_n']:.4g} N")
    hits = [c for c in contacts if c["verdict"] in ("collision", "touch", NOT_MEASURED)]
    for c in contacts:
        lines.append(c["words"])
    if not contacts and run["collisions"]:
        lines.append("no parts met that are not meant to touch")
    for r in got.get("springs", []):
        u = r["units"]
        words = (f"spring {r['joint']}: {r['force_peak']:.4g} {u['force']} at most (at t = "
                 f"{r['force_peak_t_s']:g} s), travel {r['travel_min']:g} to {r['travel_max']:g} "
                 f"{u['travel']} from free_at")
        if r.get("between"):
            words += (f"; {r['length_start']:g} to {r['length_end']:g} mm long, {r['at_peak']['total_n']:+.4g} N "
                      f"apart on its ends at most (+ pushes them apart; where on each body: `springs`)")
        if r["damper_peak"]:
            words += f"; the damper up to {abs(r['damper_peak']):.4g} {u['force']}"
        ends = [f"REACHED its {e} stop at t = {t:g} s" for e, t in r["reached_stop"].items() if t is not None]
        if ends:
            words += "; " + ", ".join(ends) + f" (stop up to {abs(r['stop_force_peak']):.4g} {u['force']})"
        lines.append(words)
    warnings += got.get("spring_notes", [])
    energy = got["energy"]
    drift = energy.get("drift_fraction")
    if drift is not None and drift > DRIFT_WARN:
        warnings.append(f"the energy balance is off by {drift * 100:.2g} % of the run's "
                        f"energy scale: the step {run['dt_s']:g} s is too coarse for this "
                        f"design (or a contact dissipates it); try a smaller dt_s")
    if not export["complete"]:
        warnings.append(f"INCOMPLETE: no mass for {', '.join(export['missing'])}, so "
                        f"every load is that of the known masses only and can be wrong "
                        f"either way")
    guessed = sorted(set(inputs.guessed) | set(export.get("guessed", [])))
    if guessed:
        lines.append("resting on the caller's own estimate of: " + "; ".join(guessed))
    if any(d.get("kind") == "servo" for d in run["drives"].values()):
        warnings.append("a servo's tracking (lag, overshoot, settling) rests on its "
                        "gains kp and kd; whether it can hold the load at all rests "
                        "only on the torque it took against its limit")
    if got.get("cut_short"):
        warnings.append(f"CUT SHORT at t = {got['duration_s']:g} s of "
                        f"{got['duration_wanted_s']:g}: {got['cut_short']}; nothing after "
                        f"it is known")
    clean = (got["ok"] and export["complete"]
             and (drift is None or drift <= DRIFT_WARN))
    status = ("measured" if clean else
              "CUT SHORT" if got.get("cut_short") else
              "INCOMPLETE" if not export["complete"] else "COARSE STEP")
    assumptions = [
        _gravity_words(run["gravity"], (got.get("world") or {}).get("gravity_mps2")),
        "each part is one rigid body: mass, centre and inertia from the exact solids "
        "(mass as `simulate('mass')` counts it; a stated mass spread uniformly over "
        "its solid); no part bends",
        f"{got.get('integrator', 'Euler')} (MuJoCo's semi-implicit) at {run['dt_s']:g} s "
        f"for {run['duration_s']:g} s, from rest at the as-built pose"
        + (f" with {', '.join(f'{k} = {v:g}' for k, v in run['start'].items() if v)}"
           if any(run["start"].values()) else ""),
        "a positive value turns the moving part right-handed about the joint's axis, "
        "or slides it toward +axis; a LOAD is in statics' sign: the torque (N*m) or "
        "force (N) the joint must hold against everything outboard of it, gravity and "
        "inertia together, read about the joint's origin; a DRIVE is what the hold, "
        "path, torque or servo gave, opposite at rest",
        "gear links turn their joints together at the ratio and lose nothing: no "
        "efficiency is modelled; whether the teeth mesh is the sweep's question",
        "holds and contacts are MuJoCo's soft constraints (time constant "
        f"{got.get('contact_time_constant_s', 0):g} s): a hold sags a little under load",
        f"friction at the joints: {', '.join(f'{k} {v:g}' for k, v in run['friction'].items()) or 'none stated, so 0'}; "
        f"the table's: {run['table_friction']:g}"
        + ("" if run["table_friction"] else " (none stated, so a base can slide freely"
           + (", but for what the world grips)" if run.get("world") else ")")),
        "collision shapes are convex hulls (or convex pieces of a concave body); a "
        "contact on them is checked again on the exact solids before it is called a "
        "collision; parts joined by a joint or a link, and parts whose shapes touch at "
        "the start, are not tested (listed in `excluded`)",
        f"joints not driven swing free: {', '.join(sorted(free))}" if free
        else "every joint is driven"]
    if run.get("springs"):
        assumptions.append(
            "springs: " + "; ".join(r["stated"] for r in got.get("springs", [])) + ". A force is "
            "the push toward +axis on the moving part (spring: preload - stiffness x (value - "
            "free_at)); `damping_compression` acts while the value rises, `_extension` while it "
            "falls. One on a joint acts between the joint's two parts along its axis: the pulls "
            "of a real spring's mounts are then not in `carried` or a load case (state it `between` "
            "two points for those)")
        if any(r.get("between") for r in got.get("springs", [])):
            assumptions.append(
                "a spring `between` two points is a massless straight line: its force pushes (+) or "
                "pulls (-) its two ends along it, on the bodies, so a joint's `load` and `carried` are "
                "what the joint still has to supply with it there; a ground end pulls on the ground, "
                "not on a base's fixing. A load case does not add the end forces to a body's own "
                "faces: give them to `stress` from `springs[].at_peak.ends[].force_body_n`")
        if any(r["rigid_stop"] and any(r["reached_stop"].values()) for r in got.get("springs", [])):
            assumptions.append("a stop with no stop_stiffness is a soft constraint of 10 steps: it "
                               "keeps none of the impact's energy, and its peak force depends on "
                               "dt_s; give the bump stop's stiffness for a force to design to")
    if export.get("floating"):
        assumptions.append(f"a stated mass on no body does not move with anything: "
                           f"{', '.join(export['floating'])}")
    if export.get("loose"):
        assumptions.append("bodies in no part are held fixed with the table: "
                           + ", ".join(x["name"] for x in export["loose"]))
    if run.get("world"):
        assumptions += _world_assumptions(run, got["world"])
    block = None
    if ctl:
        whole = dict(got.get("controller") or {})
        others = whole.pop("others", None) or {}
        for who, c in every.items():
            one = whole if not who or not (run.get("controller") or others) else others.get(who) or {}
            one = dict(one)
            one["file"] = c["file"]
            one["sensors"] = {n: {**s, **({} if who else {"reads": (sensor_words or {}).get(n)})}
                              for n, s in c["sensors"].items()}
            one["ideal"] = controller_inputs.ideal(c)
            said = controller_inputs.lines(c, one)
            if one.get("printed"):
                said.append("the controller printed (the end is in controller.printed)")
            assumptions += [a for a in controller_inputs.assumptions(c, one) if a not in assumptions]
            lines += [f"{who}: {w}" if who else w for w in said]
            if not who:
                block = one
            else:
                others[who] = one
        if block is None:
            block = {k: whole[k] for k in ("stopped",) if k in whole}
            block["ideal"] = []
        if others:
            block["others"] = others
    out = {"measured": True, "status": status, "ok": None if got.get("cut_short") else True,
           "complete": export["complete"], "missing": export["missing"],
           "guessed": guessed, "joints": rows, "bases": bases,
           "contacts": contacts, "collisions": [c for c in hits if c["verdict"] == "collision"],
           "excluded": got.get("excluded", []), "energy": energy,
           "tip": got.get("tip"), "samples": got.get("table_samples"),
           "series_path": series_path, "export_folder": export["folder"],
           "collision_shapes": got.get("hulls", {}),
           "steps": got["steps"], "dt_s": run["dt_s"], "duration_s": got["duration_s"],
           "engine_wall_s": got.get("wall_s"), "seconds": _r(took, 3),
           "engine": f"MuJoCo {got.get('mujoco')} in a process of its own",
           "warnings": warnings + inputs.notes, "assumptions": assumptions}
    if got.get("springs"):
        out["springs"] = got["springs"]
    if run.get("world"):
        out["world"] = {"file": dyn_world.called(run["world"]), **got["world"]}
        lines = _world_lines(out["world"]) + lines
    if block is not None:
        out["controller"] = block
        out["ideal"] = block["ideal"]
    if got.get("tip"):
        lines.append(f"the tip moves at up to {got['tip']['speed_peak_mm_s']:.4g} mm/s "
                     f"(t = {got['tip']['t_s']:g} s)")
    head = f"{status}: {got['duration_s']:g} s of motion"
    if got.get("cut_short"):
        head = f"CUT SHORT after {got['duration_s']:g} s of {run['duration_s']:g}"
    out["summary"] = "\n".join([head] + lines + warnings)
    return out



def _gravity(raw):
    """`gravity`: true (9.80665 m/s2 down), false (none), a number (m/s2, down) or [x, y, z]."""
    if raw is None or isinstance(raw, bool):
        return raw is not False
    try:
        if isinstance(raw, (int, float)):
            out = [0.0, 0.0, 0.0 - float(raw)]
        else:
            out = [float(x) for x in raw]
        if len(out) == 3 and all(map(math.isfinite, out)):
            return out
    except (TypeError, ValueError):
        pass
    raise ValueError("`gravity` is true (9.80665 m/s2, down), false (none), a number (m/s2, down) or "
                     "[x, y, z] in m/s2, Z up")


def _gravity_words(asked, felt):
    """What gravity the run had, as its first assumption says it."""
    def one(g):
        if not any(g):
            return "no gravity"
        if g[0] == g[1] == 0 and g[2] < 0:
            return f"gravity acts along -Z (Z is up); g = {-g[2]:.6g} m/s2"
        return f"gravity is [{', '.join(f'{x:.6g}' for x in g)}] m/s2 (Z is up)"
    if felt and felt["start"] != felt["end"]:
        return f"{one(felt['start'])} at the start, and the world changed it: {one(felt['end'])} at the end"
    if felt:
        return one(felt["start"])
    return one(asked if isinstance(asked, list) else [0.0, 0.0, -9.80665 if asked else 0.0])


# ── the project's own world (`dyn_world.py`) ────────────────────────────────

def _world(raw):
    """The engine's `world`, checked for its shape: the harness has found the file."""
    if raw in (None, {}):
        return None
    if isinstance(raw, dict) and raw.get("prepare") and not raw.get("file"):
        return dict(raw)                        # a script's `design()`: no world, and nothing run
    if not isinstance(raw, dict) or not (raw.get("file") or raw.get("command") or raw.get("designs")):
        raise ValueError("`world` is {file | command, args, inputs, seed, limits, designs, values, python}, with a file, "
                         "a command or designs at least")
    for name, one in (raw.get("designs") or {}).items():
        if not isinstance(one, dict) or not isinstance(one.get("request"), dict):
            raise ValueError(f"`world.designs.{name}` is found and built by the harness")
    if raw.get("file") and not raw.get("path"):
        raise ValueError(f"`world.file` {raw['file']!r} is found in the project's folder by the harness")
    seed = raw.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("`world.seed` is a whole number, 0 or more")
    args, given = raw.get("args") or {}, raw.get("inputs") or {}
    if not isinstance(args, dict):
        raise ValueError("`world.args` is {name: value}, what the file reads with `w.arg(name, default)`")
    if not isinstance(given, dict):
        raise ValueError("`world.inputs` is {name: a number or [[t, value], ...]}")
    for name, v in given.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            continue
        try:
            given = {**given, name: sorted([float(t), float(x)] for t, x in v)}
        except (TypeError, ValueError):
            raise ValueError(f"`world.inputs.{name}` is a number or [[t, value], ...]") from None
    limits = raw.get("limits") or {}
    stray = sorted(set(limits) - set(dyn_world.LIMITS)) if isinstance(limits, dict) else ["it"]
    if stray:
        raise ValueError(f"`world.limits` is {{name: a number}}, and {stray[0]} is none of them: "
                         + ", ".join(f"{n} ({v:g})" for n, v in dyn_world.LIMITS.items()))
    for name, v in limits.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise ValueError(f"`world.limits.{name}` is a number above 0, not {v!r}")
    return {**raw, "seed": seed, "args": args, "inputs": given, "limits": {**dyn_world.LIMITS, **limits}}


def _world_lines(w):
    """What the world came to, first in the summary."""
    checks = w["checks"]
    count = {v: sum(c["verdict"] == v for c in checks) for v in ("PASS", "FAIL", NOT_MEASURED)}
    out = [f"in {w['file']}: " + (", ".join(f"{n} {v}" for v, n in count.items() if n) if checks
                                  else "it makes no checks")]
    for c in sorted(checks, key=lambda c: c["verdict"] != "FAIL"):
        out.append(f"{c['verdict']} {c['name']}" + (f": {c['says']}" if c["says"] else "")
                   + (f" (t = {c['t_s']:g} s)" if c["verdict"] == "FAIL" else "")
                   + (f" ({c['why']})" if c.get("why") else ""))
    if w.get("ended"):
        out.append(f"the world ended the run at t = {w['ended']['t_s']:g} s: {w['ended']['why'] or 'no reason given'}")
    if w.get("results") is not None:
        out.append("results " + json.dumps(w["results"])[:900])
    for what, words in (("args_never_read", "given in world.args and never read by the file"),
                        ("commands_never_read", "commanded by the controller, and neither an actuator nor "
                                                "read by the world")):
        if w.get(what):
            out.append(f"{', '.join(w[what])}: {words}")
    return out


def _world_assumptions(run, w):
    out = [f"{dyn_world.called(run['world'])} is the project's own code, run unfenced in the engine's process: what is "
           f"around the design, the sensors and the checks are what that file says, and nothing here "
           f"judges how like the real place they are"]
    for name, s in w["sensors"].items():
        rate = f"{s['rate_hz']:g} Hz" if s["rate_hz"] else "every control step"
        late = s["delay_s"] if isinstance(s["delay_s"], list) else [s["delay_s"]]
        out.append(f"sensor {name}: taken {rate}, delivered {' to '.join(f'{x or 0:g}' for x in late)} s later"
                   + (f" ({s['never_delivered']} samples never)" if s.get("never_delivered") else "") + "; "
                   + (s["stands_for"] or "the world does not say what it stands for or leaves out"))
    if run.get("controller") and w["sensors"]:
        out.append("the controller is a process of its own and was sent these readings and its own encoders "
                   "and tachometers, never the world's true state")
    if w.get("designs"):
        out.append(f"{', '.join(w['designs'])}: designs of the project, each with its own bodies, masses, joints and "
                   f"motors, in this one engine; contacts between two designs are on collision shapes and are in "
                   f"`world.touched`, not checked again on the exact solids")
    out.append("the design touches the world on its collision shapes (convex), by MuJoCo's soft contact with "
               "friction that does not depend on speed, load or heat: no tyre or ground deforms. Those "
               "contacts (`world.touched`) are not checked again on the exact solids")
    return out + [f"the world says: {n}" for n in w["notes"]]


def _asked(line):
    """The answer to what a world asks of the other simulations and measurements (`w.ask`)."""
    from . import measure
    try:
        return {"got": json.loads(json.dumps(measure.run(line["ask"], line.get("args") or {}), default=str))}
    except Exception as exc:                    # the world's to deal with
        return {"error": str(exc).strip() or type(exc).__name__}


def _engine(command, work, answer, limit_s):
    """Run the engine's process in *work* (MuJoCo writes its log where it runs), giving *answer*(line) to
    each thing it asks; raises subprocess.TimeoutExpired past *limit_s*."""
    import threading
    late = []
    with open(os.path.join(work, "stderr.txt"), "w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                text=True, encoding="utf-8", errors="replace", cwd=work,
                                # no console window on Windows (portable.py)
                                **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        timer = threading.Timer(limit_s, lambda: (late.append(1), proc.kill()))
        timer.daemon = True
        timer.start()
        try:
            for line in proc.stdout:
                try:
                    got = json.loads(line)
                except ValueError:              # something a library printed
                    continue
                if isinstance(got, dict) and ("ask" in got or "k" in got):
                    proc.stdin.write(json.dumps(_asked(got) if "ask" in got else answer(got)) + "\n")
                    proc.stdin.flush()
            proc.wait()
        except (BrokenPipeError, OSError):
            proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            try:
                proc.stdin.close()
            except OSError:
                pass
        if late and answer is _asked:
            raise subprocess.TimeoutExpired(command, limit_s)
        err.seek(0)
        return subprocess.CompletedProcess(command, proc.returncode, "", err.read())


# ── in step with other simulations (`coupled.py`) ───────────────────────────

class Together:
    """`coupled`'s `motion`: this query's own arguments, in which a torque, a servo's target, a
    controller's `signal` sensor and `loads` {joint: N*m or N from outside} are formulas."""

    OWN = ("duration_s", "time_limit_s", "load_case")

    def __init__(self, spec, world):
        import inspect
        from . import coupled_expr as ce
        self.ended = None
        if not isinstance(spec, dict):
            raise ValueError("`motion` is `simulate(\"motion\")`'s arguments")
        known = [k for k in inspect.signature(motion).parameters if k not in self.OWN]
        stray = sorted(set(spec) - set(known) - {"loads"})
        if stray:
            raise ValueError(f"`motion` here has no field {stray[0]!r}; its fields are loads, "
                             f"{', '.join(known)}")
        self.args = {k: v for k, v in spec.items() if k != "loads"}
        self.formulas = {"loads": {}, "targets": {}, "torques": {}, "signals": {}, "springs": {}, "values": {}}
        self.every, self.first, self.deadline = 1, None, None
        for joint, v in (spec.get("loads") or {}).items():
            if joint not in world.records:
                raise ValueError(f"`motion.loads` names {joint!r}, which is not a joint. The joints are "
                                 f"{sorted(world.records)}")
            self.formulas["loads"][joint] = world._f(v, f"motion.loads.{joint}")
        put = {}
        for joint, d in (self.args.get("drive") or {}).items():
            if not isinstance(d, dict):
                continue
            if ce.is_formula(d.get("torque")):
                self.formulas["torques"][joint] = world._f(d["torque"], f"motion.drive.{joint}.torque")
                put["drive", joint, "torque"] = 0.0
            if isinstance(d.get("servo"), dict) and ce.is_formula(d["servo"].get("target")):
                self.formulas["targets"][joint] = world._f(d["servo"]["target"],
                                                           f"motion.drive.{joint}.servo.target")
                put["drive", joint, "servo", "target"] = (self.args.get("start") or {}).get(joint, 0.0)
        every = {(): self.args.get("controller"), **{(n,): c for n, c in (self.args.get("controllers") or {}).items()}}
        beside = (self.args.get("world") or {}).get("designs") or {}
        for who, c in every.items():
            for name, s in ((c or {}).get("sensors") or {}).items():
                if isinstance(s, dict) and s.get("kind") == "signal":
                    at = ("controllers", *who) if who else ("controller",)
                    key = "/".join((*who, name))
                    self.formulas["signals"][key] = world._f(s.get("of"), f"motion.{'.'.join(at)}.sensors.{name}.of")
                    put[(*at, "sensors", name, "of")] = self.formulas["signals"][key].text
        for name, v in ((self.args.get("world") or {}).get("values") or {}).items():
            self.formulas["values"][name] = world._f(v, f"motion.world.values.{name}")
            put["world", "values", name] = 0.0
        held = self.args.get("world")
        if beside:                              # (what was made ready elsewhere holds no formula of this clock)
            self.args["world"] = {k: v for k, v in held.items() if k != "designs"}
        for key, s in (self.args.get("springs") or {}).items():
            if isinstance(s, dict) and ce.is_formula(s.get("u")):
                self.formulas["springs"][key] = world._f(s["u"], f"motion.springs.{key}.u")
                put["springs", key, "u"] = 0.0
        self.args = ce.put(self.args, put)
        # a spring's own `force` law stays a text: the engine reads it at each of its steps
        left = [w for w in ce.find(self.args) if not (w[0][:1] == ("springs",) and w[0][-1:] == ("force",))
                and not (w[0][:1] == ("world",) and w[0][1:2] in (("command",), ("args",)))
                and w[0][-2:-1] != ("command",)]
        if beside:
            self.args["world"]["designs"] = beside
        if left:
            raise ValueError(f"motion.{ce.said(left[0][0])}: a formula is not taken there. It is in "
                             f"`loads`, a drive's `torque`, a servo's `target`, a spring's `u` and "
                             f"`force`, a `signal` sensor's `of`, and `world.values`")

    def order(self, world):
        return {kind: {n: world.formula(f) for n, f in fs.items()} for kind, fs in self.formulas.items()}

    def run(self, step, count, tick, deadline):
        fine = structural.number(self.args.get("dt_s") or DT_S, "motion.dt_s", positive=True)
        if self.first:                  # the second pass checks the engine's own step too
            fine /= 2
        self.every = max(1, math.ceil(step / fine - 1e-9))
        self.tick, self.deadline = tick, deadline
        args = {**self.args, "dt_s": step / self.every, "duration_s": step * count,
                "time_limit_s": max(1.0, deadline - time.monotonic())}
        got = _motion(self, **args)
        self.first = self.first or got
        if not got["measured"]:
            from .stress_inputs import NotMeasured
            raise NotMeasured(f"motion: {got['summary']}")
        if got["status"] == "CUT SHORT":
            from .stress_inputs import NotMeasured
            raise NotMeasured("motion: " + next((w for w in got["warnings"] if "CUT SHORT" in w),
                                                "it was cut short"))
        ended = (got.get("world") or {}).get("ended")
        self.ended = ended["t_s"] if ended else None    # (the clock stops there, for all of it)

    def engine(self, command, work):
        """Run the engine's process, answering each of its exchanges."""
        return _engine(command, work, lambda got: self.tick(round(got["k"] / self.every), self._names(got)),
                       max(1.0, self.deadline - time.monotonic()) + 5)

    @staticmethod
    def _names(got):
        """The engine's state as the names formulas read."""
        names = {("output", n): v for n, v in got["outputs"].items()}
        for joint, row in got["joints"].items():
            names.update({("motion", joint, k): row[k] for k in ("torque", "torque_rms", "load")})
        for key, row in (got.get("springs") or {}).items():
            names.update({("motion", key, k): v for k, v in row.items()})
        for row in got["actuators"]:
            names.update({("motion", row["name"], k): v for k, v in row.items() if k != "name"})
        names.update({("world", n): v for n, v in (got.get("world") or {}).items()})
        for base, row in got["bases"].items():
            names.update({("motion", base, k): v for k, v in row.items()})
        return {"names": names, "joints": {n: r["value"] for n, r in got["joints"].items()},
                "speeds": {n: r["speed"] for n, r in got["joints"].items()}}

    def answer(self):
        keep = ("status", "joints", "bases", "contacts", "collisions", "controller", "energy", "guessed",
                "series_path", "summary", "warnings", "assumptions", "dt_s", "springs", "world")
        return {"warnings": [], **{k: self.first[k] for k in keep if k in (self.first or {})}}
