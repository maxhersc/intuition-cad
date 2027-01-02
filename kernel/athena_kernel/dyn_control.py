"""The person's controller in the loop of a dynamics run (CONTROLLER_SIM.md
steps 1 to 3): its process, its sensors and its actuators, on the engine's side.

RUNS INSIDE THE ENGINE'S PROCESS (`dyn_engine.py`, which loads it by path),
never in the kernel: no FreeCAD. The controller itself runs in a process of
ITS OWN (`controller_host.py`, started with `python -I`), one pipe round trip
per control step, so a controller that raises, hangs or crashes ends the run
at that instant and never takes the engine with it.

THE LOOP. Every `period` physics steps (the control rate, `rate_hz`, as a whole
number of steps) the sensors are read at the state as it is, sent, and the
commands that come back are HELD until the next control step (zero-order hold,
as on a microcontroller). Between control steps the actuator's own model runs
at the physics step: a DC motor's torque falls with its speed, a servo's loop
closes on its own, a stated torque is constant.

    torque  {"torque": v}            N*m (N on a slider), clipped to a stated max
    dc      {"duty": -1..1} or       motors.py's DC motor at the joint's speed:
            {"volts": V}             torque = duty Ts - (Ts / w0) w at the motor,
                                     through the transmission (reduction N,
                                     efficiency eta): N eta torque at the joint;
                                     its winding current |torque| / Kt + i0
    servo   {"target_deg": x}        motors.py's hobby servo: its loop sets the
                                     motor's duty to (kp (target - q) - kd q') /
                                     Ts within -1..1, so it gives kp e at rest,
                                     stays on its torque-speed line and is damped
                                     by the motor's own slope; gains stated, else
                                     the guess (full stall at
                                     motors.GUESS_ERROR_DEG of error), named;
                                     current as dc's when a stall current is stated

Sensors (this build): `encoder` (the joint's angle, deg, or travel, mm) and
`tachometer` (its speed per second), exact, or quantised by a stated
`counts_per_rev` (`counts_per_mm` on a slider); a quantised tachometer reads
the change of the quantised angle over one control period, as a counter does.

A COMMAND THAT CANNOT BE TAKEN is clipped (a duty over 1, a torque over its
max, volts over the supply) or ignored (an actuator that does not exist, a
field it does not take, a value that is not a finite number), and every such
event is listed with the first simulated time it happened and how often; the
run goes on.
"""
import importlib.util
import json
import math
import os
import select
import subprocess
import sys
import time
from pathlib import Path

HOST = str(Path(__file__).with_name("controller_host.py"))
#: Wall seconds the controller's import and `setup()` may take together.
START_LIMIT_S = 20.0
#: Wall seconds one call of `step()` may take before the run is cut there.
STEP_LIMIT_S = 1.0
#: The end of what the controller printed (it goes to stderr), kept for the answer.
PRINTED_CHARS = 2000
#: The most points one `log()` trace keeps in the series file.
LOG_POINTS = 20000

#: command field per actuator kind
COMMANDS = {"torque": ("torque",), "dc": ("duty", "volts"), "servo": ("target_deg",)}


def _motors():
    name = "athena_dyn_motors"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("motors.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _f(x, places=6):
    return None if x is None else round(float(x), places) + 0.0


class Stop(Exception):
    """The controller ended the run: `why` in words, `error` the record."""

    def __init__(self, why, error=None):
        super().__init__(why)
        self.why, self.error = why, error or {}


def packed(a):
    """A large array (a picture, a point cloud) as one text: {"array": base64 of its little-endian bytes,
    row by row, "dtype", "shape"}. `controller_host.unpacked` is its other half."""
    import base64
    if not hasattr(a, "tobytes"):
        raise TypeError(f"a {type(a).__name__} cannot be sent")
    a = a.astype(a.dtype.newbyteorder("<"))
    return {"array": base64.b64encode(a.tobytes()).decode("ascii"), "dtype": a.dtype.name, "shape": list(a.shape)}


# ── the pipe ────────────────────────────────────────────────────────────────

class _Pipe:
    """One JSON line each way with the controller's process. Waiting for a line
    with a limit is `select` on POSIX; Windows' `select` takes sockets only, so
    there a thread reads the pipe into a queue and the wait is on the queue
    (`threaded`, docs/WINDOWS.md; the repository's `portable.py` holds the rest
    of what differs on Windows)."""

    def __init__(self, proc, threaded: bool | None = None, loose=False):
        self.proc, self.fd, self.buf = proc, proc.stdout.fileno(), b""
        self.loose = loose                  # a line that is no JSON object is something it printed
        self.threaded = (os.name == "nt") if threaded is None else threaded
        self.chunks = None
        if self.threaded:
            import queue
            import threading
            self.chunks = queue.Queue()

            def pump(fd=self.fd, chunks=self.chunks):
                try:
                    while True:
                        chunk = os.read(fd, 1 << 16)
                        chunks.put(chunk)
                        if not chunk:
                            return
                except OSError:
                    chunks.put(b"")

            threading.Thread(target=pump, daemon=True).start()

    def _read(self, left):
        """The next bytes the controller wrote (b"" at its end), or TimeoutError."""
        if self.threaded:
            import queue
            try:
                return self.chunks.get(timeout=left)
            except queue.Empty:
                raise TimeoutError from None
        ready, _, _ = select.select([self.fd], [], [], left)
        if not ready:
            raise TimeoutError
        return os.read(self.fd, 1 << 16)

    def send(self, obj):
        try:
            self.proc.stdin.write((json.dumps(obj, default=packed) + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            raise EOFError from None

    def recv(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            chunk = self._read(left)
            if not chunk:
                raise EOFError
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        if self.loose:
            try:
                got = json.loads(line)
            except ValueError:
                got = None
            if isinstance(got, dict):
                return got
            if callable(self.loose):
                self.loose(line.decode("utf-8", "replace") + "\n")
            return self.recv(deadline - time.monotonic())
        return json.loads(line)


# ── one actuator ────────────────────────────────────────────────────────────

class Actuator:
    """One named actuator on one joint (the engine's dof `jinfo` row)."""

    def __init__(self, name, spec, j):
        self.name, self.kind, self.joint = name, spec["kind"], spec["joint"]
        self.scale, self.unit = j["scale"], j["unit"]
        self.slider = j["kind"] == "slide"
        self.max = spec.get("max")
        self.motor = None
        self.reduction = float(spec.get("reduction") or 1.0)
        self.eta = float(spec.get("efficiency") or 1.0)
        self.held = {}                 # the last command taken, field -> value
        if self.kind in ("dc", "servo"):
            self.motor = _motors().motor(dict(spec["motor"], type=self.kind),
                                         f"the motor of {name}")
            self.gains = self.motor.gains() if self.kind == "servo" else None

    # the command

    def take(self, cmd, said, t):
        """Hold *cmd* (an object of one field), clipped as needed; what cannot be
        taken is said and the last command stays."""
        if not isinstance(cmd, dict):
            said("ignored", self.name, f"a command for {self.name} is an object such as "
                 f"{{{COMMANDS[self.kind][0]!r}: value}}, not {type(cmd).__name__}", t)
            return
        fields = COMMANDS[self.kind]
        stray = [k for k in cmd if k not in fields]
        if stray:
            said("ignored", self.name, f"{stray[0]!r} is not a command of a {self.kind} "
                 f"actuator (it takes {' or '.join(fields)})", t)
            return
        if len(cmd) != 1:
            said("ignored", self.name, f"give one of {', '.join(fields)} at a time", t)
            return
        (field, value), = cmd.items()
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value)):
            said("ignored", self.name, f"{field} {value!r} is not a finite number", t)
            return
        value = float(value)
        if field == "duty" and abs(value) > 1:
            said("clipped", self.name, f"duty {value:g} is past -1..1: clipped to "
                 f"{math.copysign(1, value):g}", t)
            value = math.copysign(1.0, value)
        elif field == "volts" and abs(value) > self.motor.voltage:
            said("clipped", self.name, f"{value:g} V is past the supply's "
                 f"{self.motor.voltage:g} V: clipped", t)
            value = math.copysign(self.motor.voltage, value)
        elif field == "torque" and self.max is not None and abs(value) > self.max:
            said("clipped", self.name, f"torque {value:g} is past its max {self.max:g}: "
                 f"clipped", t)
            value = math.copysign(self.max, value)
        self.held = {field: value}

    def commanded(self):
        """The held command as one number (a torque, or a duty: volts are
        given as their fraction of the supply), or None."""
        if not self.held:
            return None
        field, value = next(iter(self.held.items()))
        if field == "volts":
            return value / self.motor.voltage
        return value

    # the physics

    def force(self, q, qd):
        """(joint torque in SI, saturated, winding current A or None) at the
        joint's value *q* and speed *qd* (SI: rad, rad/s, or m, m/s)."""
        if not self.held:
            # never commanded: a driver with no signal gives nothing and draws nothing
            return 0.0, False, (0.0 if self.motor is not None and self.motor.kt else None)
        if self.kind == "torque":
            tau = self.held["torque"]
            return tau, self.max is not None and abs(tau) >= self.max * (1 - 1e-12), None
        m, n = self.motor, self.reduction
        speed = n * qd                   # the motor's, rad/s
        if self.kind == "dc":
            duty = self.commanded()
            tm = m.torque_at_speed(speed, duty)
            return n * self.eta * tm, abs(duty) >= 1 - 1e-12, m.current_for_torque(tm)
        # the servo's own loop, on the motor's angle (N times the joint's), sets
        # its motor's VOLTAGE: duty = (kp e - kd w) / Ts within -1..1, so the
        # torque is duty Ts - (Ts / w0) w and the motor's own slope always damps
        # it ("no velocity gain beyond the motor's own torque-speed slope",
        # motors.Motor.gains). At rest it is kp e, as `motors.servo_torque`.
        target = self.held["target_deg"] * self.scale
        g = self.gains
        want = (g["kp_nm_per_rad"] * n * (target - q) - g["kd_nm_s_per_rad"] * speed) \
            / m.stall_torque
        duty = max(-1.0, min(1.0, want))
        tm = m.torque_at_speed(speed, duty)
        return n * self.eta * tm, abs(want) > 1, m.current_for_torque(tm)


# ── the controller ──────────────────────────────────────────────────────────

class Loop:
    """The controller process and the actuators and sensors it is wired to."""

    def __init__(self, spec, dt, jinfo, workdir=".", world=None):
        self.spec, self.dt = spec, dt
        self.who = spec.get("who", "")     # which of the run's controllers it is: "" is the call's own
        self.world = world                 # its sensors, and who takes commands that are no actuator's
        self.by_joint = {}
        for j in jinfo:
            self.by_joint.setdefault(j["joint"], j)        # the first dof of each joint
        self.actuators = {n: Actuator(n, a, self.by_joint[a["joint"]])
                          for n, a in sorted(spec.get("actuators", {}).items())}
        self.sensors = spec.get("sensors", {})
        self.outputs = dict(spec.get("outputs") or {})  # what other simulations read (`coupled`)
        self.signals = {}                               # what they give the sensors
        self.workdir = workdir
        self.proc = self.pipe = None
        self.events = {}
        self.host_us, self.trip_us = [], []
        self.logs = {}
        self.times, self.commands, self.readings = [], {}, {}
        self.calls = 0
        self.rate_asked = spec.get("rate_hz")
        self.rate = self.period = None
        self.limit = float(spec.get("step_limit_s") or STEP_LIMIT_S)
        self.error = None
        self.stderr_path = os.path.join(workdir, "controller_stderr.txt")
        self._last_quantised = {}
        self.own = bool(spec.get("command"))            # a program, not a file `controller_host` runs

    # events

    def said(self, kind, actuator, words, t):
        key = (kind, actuator, words.split(":")[0] if kind == "clipped" else words)
        e = self.events.get(key)
        if e is None:
            self.events[key] = {"kind": kind, "actuator": actuator, "what": words,
                                "first_t_s": _f(t, 6), "count": 1}
        else:
            e["count"] += 1

    # the process

    def start(self):
        """Start the controller and run `setup()`. Raises Stop."""
        path, command = self.spec.get("path"), self.spec.get("command")
        wait = float(self.spec.get("start_limit_s") or START_LIMIT_S)
        err = open(self.stderr_path, "w+b")
        try:
            self.proc = subprocess.Popen(
                command or [self.spec.get("python") or sys.executable, "-I", HOST, path], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=err,
                cwd=self.spec.get("cwd") if command else os.path.dirname(path) or None,
                # no console window on Windows (portable.py)
                **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        except OSError as exc:
            raise Stop(f"the controller's {'program' if command else 'Python'} could not be started ({exc})") from None
        finally:
            err.close()
        self.pipe = _Pipe(self.proc, loose=self.own)
        # (a program of its own says nothing until it is spoken to)
        hello = {} if self.own else self._recv(wait, "its import")
        file_rate = hello.get("rate_hz")
        rate = self.rate_asked if self.rate_asked is not None else file_rate
        if rate is None or not rate > 0:
            self.close()
            raise Stop("the controller states no RATE_HZ (a number above 0) and the "
                       "call no `rate_hz`", {"stage": "setup"})
        self.file_rate = file_rate
        self.period = max(1, int(round(1.0 / (float(rate) * self.dt))))
        self.rate = 1.0 / (self.period * self.dt)
        self.rate_wanted = float(rate)
        io = {"sensors": {n: {"kind": s["kind"], "joint": s.get("joint"),
                              "unit": self._unit(s)} for n, s in sorted(self.sensors.items())}
              | {n: {"kind": "world", "joint": None, "unit": s.unit}
                 for n, s in (self.world.sensors_of(self.who).items() if self.world else ())},
              "actuators": {n: {"kind": a.kind, "joint": a.joint,
                                "command": list(COMMANDS[a.kind])}
                            for n, a in self.actuators.items()},
              "outputs": {n: {"command": ["value"]} for n in self.outputs},
              "rate_hz": self.rate, "dt_s": self.dt, "seed": self.spec.get("seed", 0)}
        self._send({"setup": io})
        got = self._recv(wait, "setup()")
        self._logs(got.get("log"))

    def _unit(self, s):
        if s["kind"] == "signal":
            return s.get("unit")
        j = self.by_joint[s["joint"]]
        return j["unit"] if s["kind"] == "encoder" else j["unit"] + "/s"

    def _send(self, obj):
        try:
            self.pipe.send(obj)
        except EOFError:
            self._died()

    def _recv(self, limit, what):
        try:
            got = self.pipe.recv(limit)
        except TimeoutError:
            self.close(kill=True)
            raise Stop(f"the controller's {what} gave no answer within {limit:g} s of wall "
                       f"time: it was stopped there (a loop that never returns, or a wait)",
                       {"stage": what, "hung": True}) from None
        except EOFError:
            self._died()
        except ValueError as exc:
            self.close()
            raise Stop(f"the controller's process answered something that is not the "
                       f"protocol ({exc}); does it write to sys.__stdout__?") from None
        if "error" in got:
            self.error = got
            self.close()
            where = f" at line {got['line']} ({got.get('code')})" if got.get("line") else ""
            raise Stop(f"the controller raised {got['error']}{where} in "
                       f"{got.get('stage', what)}", got)
        return got

    def _died(self):
        code = None
        if self.proc:
            # the pipe closes a moment before the process is reaped (seen on
            # macOS: poll() still None), so wait briefly for its exit code
            try:
                code = self.proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                code = None
        self.close()
        raise Stop(f"the controller's process ended with no answer (exit code {code}); "
                   f"the end of what it printed is in `printed`", {"exit_code": code})

    def close(self, kill=False):
        if self.proc is None:
            return
        if kill:                         # a hung controller is not asked twice
            self.proc.kill()
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc = None

    def printed(self):
        try:
            with open(self.stderr_path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            return ""
        return text[-PRINTED_CHARS:]

    # one control step

    def read_sensors(self, d):
        out = {}
        for name, s in sorted(self.sensors.items()):
            if s["kind"] == "signal":
                out[name] = self.signals.get(name, 0.0)
                continue
            j = self.by_joint[s["joint"]]
            q = float(d.qpos[j["qadr"]]) / j["scale"]
            qd = float(d.qvel[j["vadr"]]) / j["scale"]
            res = s.get("resolution")
            if s["kind"] == "encoder":
                out[name] = q if res is None else round(q / res) * res
            elif res is None:
                out[name] = qd
            else:
                now = round(q / res) * res
                last = self._last_quantised.get(name)
                self._last_quantised[name] = now
                out[name] = 0.0 if last is None else (now - last) / (self.period * self.dt)
        if self.world:
            out.update(self.world.readings(self.who))
        return out

    def due(self, k, t, d):
        """`control` at physics step *k*, if its rate says so."""
        if k % self.period == 0:
            self.control(t, d)

    def control(self, t, d):
        """Read the sensors, call `step()`, hold what it commands. Raises Stop."""
        readings = self.read_sensors(d)
        started = time.perf_counter()
        self._send({"t": t, "sensors" if self.own else "s": readings})
        got = self._recv(self.limit, f"step() at t = {t:g} s")
        self.trip_us.append((time.perf_counter() - started) * 1e6)
        self.calls += 1
        self.host_us.append(float(got.get("us") or 0.0))
        if self.own:                        # {name: command}, or {commands, log} when it logs
            got = got if "commands" in got else {"commands": got}
            got = {"c": got["commands"], "log": [[n, t, v] for n, v in (got.get("log") or {}).items()]}
        self._logs(got.get("log"))
        if got.get("bad"):
            self.said("ignored", "(all)", got["bad"], t)
        commands = got.get("c")
        if commands is not None and not isinstance(commands, dict):
            self.said("ignored", "(all)", f"step() returned a {type(commands).__name__}, "
                      f"not {{actuator: command}}", t)
        elif commands:
            for name, cmd in commands.items():
                a = self.actuators.get(name)
                if a is None and name in self.outputs:
                    v = cmd.get("value") if isinstance(cmd, dict) and len(cmd) == 1 else None
                    if isinstance(v, (int, float)) and math.isfinite(v):
                        self.outputs[name] = float(v)
                    else:
                        self.said("ignored", name, f"a command for the output {name} is "
                                  f"{{'value': a number}}", t)
                elif a is None and self.world:
                    self.world.take(f"{self.who}/{name}" if self.who else name, cmd)
                elif a is None:
                    self.said("ignored", name, f"{name!r} is not an actuator (the actuators "
                              f"are {', '.join(self.actuators) or 'none'})", t)
                else:
                    a.take(cmd, self.said, t)
        self.times.append(t)
        for name, v in readings.items():
            if name in self.sensors:            # (the world keeps its own)
                self.readings.setdefault(name, []).append(v)
        for name, a in self.actuators.items():
            self.commands.setdefault(name, []).append(a.commanded())

    def _logs(self, entries):
        for name, t, value in entries or []:
            self.logs.setdefault(name, []).append([t, value])

    def apply(self, d, act_ids):
        """The actuators' torques at the state as it is, put on `d.ctrl`.
        Returns {name: (torque SI, saturated, current)}."""
        out = {}
        for name, a in self.actuators.items():
            j = self.by_joint[a.joint]
            got = a.force(float(d.qpos[j["qadr"]]), float(d.qvel[j["vadr"]]))
            d.ctrl[act_ids[name]] = got[0]
            out[name] = got
        return out

    # the answer

    def report(self, times, tau, sat, cur, n):
        """The controller's block of the answer. *tau*, *sat*, *cur*: arrays
        [step, actuator] over the *n* steps run, in `self.actuators` order."""
        import numpy as np
        acts = {}
        for c, (name, a) in enumerate(self.actuators.items()):
            tq = tau[:n, c]
            k = int(np.argmax(np.abs(tq))) if n else 0
            s = sat[:n, c]
            first = np.nonzero(s)[0]
            row = {"kind": a.kind, "joint": a.joint,
                   "command": list(COMMANDS[a.kind]),
                   "torque_unit": "N" if a.slider else "N*m",
                   "torque_peak": _f(tq[k], 9) if n else None,
                   "torque_peak_t_s": _f(times[k], 6) if n else None,
                   "torque_mean_abs": _f(np.mean(np.abs(tq)), 9) if n else None,
                   "torque_end": _f(tq[n - 1], 9) if n else None,
                   "saturated_fraction": _f(float(np.mean(s)), 6) if n else None,
                   "saturated_first_t_s": _f(times[first[0]], 6) if len(first) else None,
                   "saturated_means": {"torque": "the command at its stated max",
                                       "dc": "the duty at -1 or 1",
                                       "servo": "the servo's loop asking for more than "
                                                "full duty (more torque than its torque-"
                                                "speed line gives)"}[a.kind]}
            if a.kind == "torque":
                row["max"] = a.max
                if a.max is None:
                    row["saturated_means"] = "no max was stated, so it never saturates"
            if a.motor is not None:
                ci = cur[:n, c]
                if np.all(np.isfinite(ci)) and n:
                    kc = int(np.argmax(ci))
                    row.update(current_peak_a=_f(ci[kc], 6), current_peak_t_s=_f(times[kc], 6),
                               current_mean_a=_f(np.mean(ci), 6), current_end_a=_f(ci[n - 1], 6))
                else:
                    row.update(current_peak_a=None, current_mean_a=None,
                               current_why="NOT MEASURED: the motor states no stall current "
                                           "(`stall_current_a`), so Kt is not known")
                row["motor"] = a.motor.describe()
                row["motor_notes"] = list(a.motor.notes)
                if a.reduction != 1.0 or a.eta != 1.0:
                    row["transmission"] = {"reduction": a.reduction, "efficiency": a.eta}
                if a.kind == "servo":
                    row["gains"] = {k: (_f(v, 9) if isinstance(v, float) else v)
                                    for k, v in a.gains.items()}
            acts[name] = row
        host = np.array(self.host_us or [0.0])
        trip = np.array(self.trip_us or [0.0])
        out = {"rate_hz": _f(self.rate, 6) if self.rate else None,
               "rate_hz_asked": self.rate_wanted if self.rate else None,
               "rate_hz_from": ("the call's rate_hz" if self.rate_asked is not None
                                else "the file's RATE_HZ") if self.rate else None,
               "period_steps": self.period, "steps": self.calls,
               "seed": self.spec.get("seed", 0),
               "host_step_us": {"mean": _f(host.mean(), 2), "median": _f(np.median(host), 2),
                                "max": _f(host.max(), 2)},
               "round_trip_us": {"mean": _f(trip.mean(), 2), "max": _f(trip.max(), 2)},
               "timing_note": ("how long step() took is measured on this computer's "
                               "Python; it says nothing about how long the same logic "
                               "takes on a microcontroller"),
               "clipped": [e for e in self.events.values() if e["kind"] == "clipped"],
               "ignored": [e for e in self.events.values() if e["kind"] == "ignored"],
               "logs": sorted(self.logs), "printed": self.printed(),
               "actuators": acts}
        if self.rate and abs(self.rate - self.rate_wanted) > 1e-9 * self.rate_wanted:
            out["rate_note"] = (f"{self.rate_wanted:g} Hz is not a whole number of "
                                f"{self.dt:g} s steps: step() was called every "
                                f"{self.period} steps, {self.rate:.6g} Hz")
        return out

    def series(self, step):
        """The controller's series: at each control step the time, the sensors
        read and the commands held; every `log()` trace."""
        def thin(xs):
            k = max(1, len(xs) // 20000)
            return xs[::k]
        logs = {}
        for name, pts in self.logs.items():
            k = max(1, len(pts) // LOG_POINTS)
            logs[name] = [[_f(t, 6), (_f(v, 9) if isinstance(v, (int, float))
                                      and not isinstance(v, bool) and math.isfinite(v)
                                      else v)] for t, v in pts[::k]]
        return {"t_s": [_f(t, 6) for t in thin(self.times)],
                "sensors": {n: [_f(v, 9) for v in thin(vs)] for n, vs in self.readings.items()},
                "commands": {n: [_f(v, 9) for v in thin(vs)]
                             for n, vs in self.commands.items()},
                "logs": logs}


class Loops:
    """Several controllers in one run (`dyn_fleet.controllers_of`), each a process of its own at a rate
    of its own, which knows only its own sensors, actuators and commands. To the engine it is one
    `Loop`: an actuator of the controller `dock` is `dock/<its name>` here."""

    def __init__(self, specs, dt, jinfo, workdir=".", world=None):
        self.loops = {}
        for n, (who, spec) in enumerate(specs.items()):
            one = Loop({**spec, "who": who}, dt, jinfo, workdir, world)
            one.stderr_path = os.path.join(workdir, f"controller_{n}_stderr.txt")
            self.loops[who] = one
        self.actuators, self.columns = {}, {}
        for who, one in sorted(self.loops.items()):
            for name, a in one.actuators.items():
                self.columns.setdefault(who, []).append(len(self.actuators))
                self.actuators[f"{who}/{name}" if who else name] = a

    def start(self):
        for who, one in self.loops.items():
            try:
                one.start()
            except Stop as exc:
                self.close()
                raise self._whose(who, exc) from None

    @staticmethod
    def _whose(who, exc):
        return Stop(f"{exc.why} [the controller {who!r}]" if who else exc.why, {**exc.error, "controller": who})

    def due(self, k, t, d):
        for who, one in self.loops.items():
            try:
                one.due(k, t, d)
            except Stop as exc:
                raise self._whose(who, exc) from None

    @property
    def outputs(self):
        return {f"{who}/{n}" if who else n: v for who, one in self.loops.items() for n, v in one.outputs.items()}

    @property
    def signals(self):
        return self.loops[""].signals if "" in self.loops else {}

    @signals.setter
    def signals(self, given):
        for who, one in self.loops.items():
            one.signals = ({n[len(who) + 1:]: v for n, v in given.items() if n.startswith(who + "/")} if who
                           else given)

    def apply(self, d, act_ids):
        got = {}
        for who, one in self.loops.items():
            ids = {n: act_ids[f"{who}/{n}" if who else n] for n in one.actuators}
            got.update({f"{who}/{n}" if who else n: v for n, v in one.apply(d, ids).items()})
        return {n: got[n] for n in self.actuators}

    def close(self, kill=False):
        for one in self.loops.values():
            one.close(kill)

    def report(self, times, tau, sat, cur, n):
        out = {}
        for who, one in self.loops.items():
            at = self.columns.get(who, [])
            out[who] = one.report(times, tau[:, at], sat[:, at], cur[:, at], n)
        return {**out.pop("", {}), "others": out}

    def series(self, step):
        out = {who: one.series(step) for who, one in self.loops.items()}
        return {**out.pop("", {}), "others": out}
