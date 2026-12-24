"""The person's own PROGRAMS driving a dynamics run: any number of processes in any language, each
with its own loop, sleeps and threads, held to the simulation's clock. Why the seam is made this
way: docs/sim/robot_code.md.

RUNS INSIDE THE ENGINE'S PROCESS (`dyn_control.make` loads it), beside `dyn_control.Loop`, whose
actuators, sensors and report it shares. No FreeCAD.

THE SEAM is a TCP socket on this computer and lines of text. The program is told where in its
environment (INTUITION_SIM = host:port, INTUITION_SIM_KEY, INTUITION_SIM_PROGRAM), sends one
request a line and reads one reply a line, `ok ...` or `no <why>`:

    hello <key> <name> <pid>      ok <t> <dt> <held|wall>
    read <sensor>                 ok <value> [<value> <value>]
    write <actuator> <field> <v>  ok
    sleep <s> | wait <t>          ok <t>, when the simulation has got there
    time                          ok <t>
    log <name> <v>                ok           a trace in the series file
    info | readings               ok <json>
    note <words>                  ok           said in the answer

A space in a name is written %20. `end` in place of any reply means the run is over.

HELD TIME. The physics takes a step only when every program is waiting for a later instant, so
however long a program computes, no simulated time passes. Programs whose instant has come go one
at a time, in the order the call lists them, so what they do to each other repeats too.

A program that waits for something else as well (a message from another program) says so: `wait <t>
ext` (t may be `inf`). It may then say `busy` at any time and is answered `ok <t>` when it is its
turn; and before time moves on it is asked `?`, to which it says `idle` or `busy`. `wait ... quiet`
adds that it has sent nothing over the network since its last wait, which saves a pause of
NET_PAUSE_S for a message on its way (loopback delivers late on macOS: up to 0.07 ms measured).

WHAT CANNOT BE HELD is left to run and said (`not_held`): a program that neither waits nor computes
for `step_limit_s` is taken to be waiting for something the clock cannot see. One that computes
that long ends the run, as a controller that hangs does.
"""
import json
import math
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote

SEAM = str(Path(__file__).with_name("robot_seam"))
#: Wall seconds before a program must first have waited (its imports and its set-up).
START_LIMIT_S = 60.0
#: Wall seconds a program may go without waiting before the run says why.
STEP_LIMIT_S = 10.0
#: Wall seconds a process that a program started has to join the clock; time stands still meanwhile.
JOIN_LIMIT_S = 3.0
#: Wall seconds the programs have to finish once the run is over (`finally`, closing their files).
END_LIMIT_S = 1.0
#: Another program's turn starts beside one that has said nothing for this long (it may be waiting
#: for that other), or for this long while it is still importing.
OVERLAP_S, OVERLAP_START_S = 0.1, 2.0
#: Wall seconds the first programs to connect wait for the others.
TOGETHER_S = 5.0
#: A program waits for the physics step at or after its instant; one this share of a step late is
#: that step (`robot_seam/_intuition_clock.NEAR`).
NEAR = 0.05
#: The pause for a message on its way between two programs over the network.
NET_PAUSE_S = 0.001
#: Requests at one instant after which a program that never sleeps is moved on one physics step,
#: and how many `time` in a row do the same (a loop that waits by reading the clock).
SPIN, SPIN_TIME = 1000, 20
PRINTED_CHARS = 2000

#: Kills every program's process group if the engine itself is killed: it reads their numbers from
#: a pipe that closes with the engine.
WATCH = ("import os,signal,sys\n"
         "groups=[]\n"
         "for line in sys.stdin:\n"
         "    if line.strip()=='done': raise SystemExit\n"
         "    groups.append(int(line))\n"
         "for g in groups:\n"
         "    try: os.killpg(g, signal.SIGKILL)\n"
         "    except OSError: pass\n")


class Client:
    """One connection: a program, or a process or thread of one."""

    def __init__(self, sock):
        self.sock, self.buf = sock, b""
        self.name, self.order, self.pid, self.python = None, (1 << 30, 0), None, None
        #: new (its hello not yet answered), run, wait, loose (not waited for), gone
        self.state = "hello"
        self.due, self.ext, self.wants = None, False, False
        self.asked, self.quiet, self.first = False, False, True
        self.heard = time.monotonic()
        self.calls = self.times = 0
        self.loosened, self.looked = False, 0.0


def _cpu_seconds(pid):
    """The processor time *pid* has used, or None where `ps` cannot say."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as fh:
            user, system = fh.read().rpartition(")")[2].split()[11:13]
        return (int(user) + int(system)) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError):
        pass                                    # macOS has no /proc
    try:
        text = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True,
                              text=True, timeout=5).stdout.strip()
        total = 0.0
        for part in text.replace("-", ":").split(":"):
            total = total * 60 + float(part)
        return total if text else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def programs_class(control):
    """`Programs`, on `dyn_control`'s own `Loop` (the module is loaded by path)."""
    Stop = control.Stop

    class Programs(control.Loop):
        def __init__(self, spec, dt, jinfo, workdir=".", model=None):
            super().__init__(spec, dt, jinfo, workdir, model)
            self.programs = spec["programs"]
            self.held = spec.get("clock", "held") != "wall"
            self.limit = float(spec.get("step_limit_s") or STEP_LIMIT_S)
            self.start_limit = float(spec.get("start_limit_s") or START_LIMIT_S)
            self.period, self.rate = 1, None
            self.procs, self.exits, self.pythons = {}, {}, {}
            self.clients, self.children, self.joined = [], {}, set()
            self.k, self.t, self.d = 0, 0.0, None
            self.dirty, self.loud, self.over = True, False, False
            self.not_held, self.notes, self.raised = [], [], []
            self.overlaps, self.spun = 0, {}
            self.turns, self.turn_us = {}, {}
            self.latest, self.active = {}, False
            self.began = self.wall0 = None
            self.behind, self.behind_t = 0.0, 0.0
            self.watch = self.listener = None

        # the processes

        def start(self, python=None):
            self.listener = socket.socket()
            self.listener.bind(("127.0.0.1", 0))
            self.listener.listen(64)
            self.key = os.urandom(12).hex()
            self.stacks = os.path.join(os.path.abspath(self.workdir), "stacks")
            os.makedirs(self.stacks, exist_ok=True)
            if os.name != "nt":
                self.watch = subprocess.Popen([sys.executable, "-I", "-S", "-c", WATCH],
                                              stdin=subprocess.PIPE, start_new_session=True)
            for n, (name, p) in enumerate(self.programs.items()):
                self._launch(n, name, p, python)
            self.began = time.monotonic()

        def _environment(self, name, p, python):
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("PYTHON", "DYLD_", "ATHENA_", "AI_CAD_", "FREECAD"))}
            if self.spec.get("python"):
                # the project's own environment, as its `activate` would set it
                bin_ = os.path.dirname(python)
                env["PATH"] = bin_ + os.pathsep + env.get("PATH", "")
                if os.path.isfile(os.path.join(os.path.dirname(bin_), "pyvenv.cfg")):
                    env["VIRTUAL_ENV"] = os.path.dirname(bin_)
            env.update(p.get("env") or {})
            env["PYTHONPATH"] = os.pathsep.join([SEAM] + [x for x in (env.get("PYTHONPATH"),) if x])
            env.update(PYTHONUNBUFFERED="1", PYTHONHASHSEED=str(self.spec.get("seed", 0) % (1 << 32)),
                       INTUITION_SIM=f"127.0.0.1:{self.listener.getsockname()[1]}",
                       INTUITION_SIM_KEY=self.key, INTUITION_SIM_PROGRAM=quote(name),
                       INTUITION_SIM_CLOCK="held" if self.held else "wall",
                       INTUITION_SIM_SEED=str(self.spec.get("seed", 0)),
                       INTUITION_SIM_STACKS=self.stacks,
                       INTUITION_SIM_ROOT=self.spec.get("root") or "",
                       INTUITION_SIM_REPLACE=json.dumps(self.spec.get("replace") or {}))
            if p.get("connections") == 0:
                env.pop("INTUITION_SIM")
            return env

        def _launch(self, n, name, p, python):
            python = python or sys.executable
            env = self._environment(name, p, python)
            if p.get("file"):
                argv = [python, os.path.join(SEAM, "_intuition_step.py"), p["path"],
                        p.get("function") or "step", repr(p.get("rate_hz") or 0), *p.get("roots", ())]
            else:
                argv = list(p["run"])
                word = os.path.basename(argv[0])
                if argv[0] == word and (word in ("python", "python3", "python.exe")
                                        or word.startswith("python3.")):
                    argv[0] = python
                elif argv[0] != word:
                    argv[0] = os.path.join(p["cwd"], argv[0])
                else:
                    argv[0] = shutil.which(word, path=env.get("PATH")) or word
            out = open(self._out(n), "wb")
            try:
                self.procs[name] = subprocess.Popen(
                    argv, cwd=p["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=out,
                    stderr=subprocess.STDOUT,
                    **({"creationflags": 0x08000000} if os.name == "nt" else
                       {"start_new_session": True}))
            except OSError as exc:
                raise Stop(f"the program {name} could not be started ({' '.join(argv)}: {exc})",
                           {"stage": "start", "program": name}) from None
            finally:
                out.close()
            if self.watch:
                self.watch.stdin.write(f"{self.procs[name].pid}\n".encode())
                self.watch.stdin.flush()

        def _out(self, n):
            return os.path.join(self.workdir, f"program_{n}.txt")

        def _tail(self, name):
            try:
                with open(self._out(list(self.programs).index(name)), "rb") as fh:
                    fh.seek(0, 2)
                    fh.seek(max(0, fh.tell() - 4 * PRINTED_CHARS))
                    return fh.read().decode("utf-8", "replace")[-PRINTED_CHARS:]
            except OSError:
                return ""

        def printed(self):
            tails = {n: self._tail(n) for n in self.programs}
            if len(tails) == 1:
                return next(iter(tails.values()))
            return "\n".join(f"[{n}]\n{text}" for n, text in tails.items() if text.strip())

        # the socket

        def _poll(self, wait):
            """Take in every message there is, waiting up to *wait* s for the first. True if any."""
            socks = {c.sock: c for c in self.clients}
            ready, _, _ = select.select([self.listener, *socks], [], [], max(0.0, wait))
            for s in ready:
                if s is self.listener:
                    sock, _ = s.accept()
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.clients.append(Client(sock))
                    continue
                c = socks[s]
                try:
                    chunk = s.recv(1 << 16)
                except OSError:
                    chunk = b""
                c.heard = time.monotonic()
                if not chunk:
                    self._left(c)
                    continue
                c.buf += chunk
                while b"\n" in c.buf and c.state != "gone":
                    line, c.buf = c.buf.split(b"\n", 1)
                    self._line(c, line.decode("utf-8", "replace").strip())
            return bool(ready)

        def _say(self, c, text):
            try:
                c.sock.sendall((text + "\n").encode())
            except OSError:
                self._left(c)

        def _left(self, c):
            if c.state == "gone":
                return
            c.state = "gone"
            self.clients.remove(c)
            c.sock.close()
            self.dirty = True
            if c.name is None or self.over:
                return
            proc = self.procs.get(c.name)
            if proc is not None and c.pid == proc.pid:
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    return
                self._exited(c.name)
            else:
                time.sleep(0.02)            # its parent can now see that it ended

        def _exited(self, name):
            """The declared program *name* has ended: raise Stop for a failure."""
            code = self.procs[name].returncode
            if name in self.exits:
                return
            self.exits[name] = {"exit_code": code, "t_s": round(self.t, 6)}
            if not code or self.programs[name].get("on_exit") == "go on":
                return
            error = next((e for e in reversed(self.raised) if e.get("program") == name
                          and e.get("fatal")), None)
            if error:
                at = f" at {error['where']} ({error.get('code')})" if error.get("where") else ""
                raise Stop(f"the program {name} raised {error['error']}{at} and ended with exit code "
                           f"{code}", error)
            last = (self._tail(name).strip().splitlines() or ["it printed nothing"])[-1]
            raise Stop(f"the program {name} ended with exit code {code}; the last it printed: "
                       f"{last[:300]}", {"stage": "run", "program": name, "exit_code": code})

        def _line(self, c, line):
            word, _, rest = line.partition(" ")
            if c.state == "hello":
                bits = rest.split()
                if word != "hello" or len(bits) < 3 or bits[0] != self.key:
                    self._say(c, "no hello <INTUITION_SIM_KEY> <a name> <process id> comes first")
                    c.state = "gone"
                    self.clients.remove(c)
                    c.sock.close()
                    return
                c.name = unquote(bits[1])
                c.pid = int(bits[2]) if bits[2].isdigit() else None
                c.python = bits[3] if len(bits) > 3 else None
                names = list(self.programs)
                rank = names.index(c.name) if c.name in names else len(names)
                c.order = (rank, len(self.joined))
                self.joined.add((c.name, len(self.joined)))
                if c.python:
                    self.pythons.setdefault(c.name, c.python)
                self.children.pop(c.pid, None)
                if len(bits) > 4:           # or the shell its parent started it with
                    self.children.pop(int(bits[4]), None)
                c.state = "new"
                return
            if word == "busy":
                if c.state == "wait" or c.asked:
                    c.wants, c.asked = True, False
                return
            if word == "idle":
                c.asked = False
                return
            if c.state == "wait":
                return self._say(c, "no it is waiting: one request at a time, each reply read")
            c.calls += 1
            c.times = c.times + 1 if word == "time" else 0
            if self.held and not c.python and (c.calls >= SPIN or c.times >= SPIN_TIME) \
                    and word in ("time", "read", "readings", "write", "sleep", "wait"):
                # a loop that never sleeps: its reply comes a physics step later (a Python
                # program counts for itself, `_intuition_clock.Clock.count`)
                self.spun[c.name] = self.spun.get(c.name, 0) + 1
                c.state, c.due, c.ext, c.pending = "wait", self.k + 1, False, (word, rest)
                return
            self._answer(c, word, rest)

        def _answer(self, c, word, rest):
            bits = [unquote(b) for b in rest.split()]
            try:
                if word in ("wait", "sleep"):
                    target = float(bits[0]) + (self.t if word == "sleep" else 0.0)
                    if target != target:
                        raise ValueError("a time is a number")
                    c.ext, c.quiet = "ext" in bits[1:], "quiet" in bits[1:]
                    c.due = None if target == math.inf else max(
                        self.k, math.ceil(target / self.dt - NEAR))
                    if c.state == "run" and not c.quiet:
                        self.loud = True
                    if c.due is not None and c.due <= self.k and not c.ext:
                        return self._say(c, f"ok {self.t!r}")
                    c.state, c.wants, c.pending = "wait", False, None
                    c.first = False
                    if c.name in self.turns:
                        self.turn_us.setdefault(c.name, []).append(
                            (time.perf_counter() - self.turns.pop(c.name)) * 1e6)
                    return
                self._say(c, "ok" + self._do(c, word, bits, rest))
            except Stop:
                raise
            except (ValueError, IndexError, KeyError) as exc:
                self._say(c, "no " + " ".join(str(exc).strip("'\"").split()))

        def _do(self, c, word, bits, rest):
            if word == "time":
                return f" {self.t!r}"
            if word == "read":
                if bits[0] not in self.sensors:
                    raise ValueError(f"{bits[0]!r} is not a sensor (the sensors are "
                                     f"{', '.join(self.sensors) or 'none'})")
                v = self._take(bits[0])
                return " " + (" ".join(map(repr, v)) if isinstance(v, list) else repr(v))
            if word == "readings":
                return " " + json.dumps({n: self._take(n) for n in sorted(self.sensors)})
            if word == "write":
                self.active = True
                name, (field, value) = bits[0], bits[1:3]
                self._command(name, {field: float(value)}, self.t)
                if name not in self.actuators and name not in self.outputs:
                    raise ValueError(f"{name!r} is not an actuator (the actuators are "
                                     f"{', '.join([*self.actuators, *self.outputs]) or 'none'})")
                return ""
            if word == "log":
                self.logs.setdefault(bits[0], []).append([self.t, float(bits[1])])
                return ""
            if word == "info":
                return " " + json.dumps(self._io())
            if word == "note":
                words = f"{c.name}: {unquote(rest)}"
                if words not in self.not_held:
                    self.not_held.append(words)
                return ""
            if word == "error":
                got = {**json.loads(unquote(rest)), "program": c.name, "t_s": round(self.t, 6)}
                proc = self.procs.get(c.name)
                got["fatal"] = bool(got.get("fatal")) and proc is not None and proc.pid == c.pid
                self.raised.append(got)
                return ""
            if word == "child":
                pid = int(bits[0])
                if not any(x.pid == pid for x in self.clients):
                    self.children[pid] = (time.monotonic(), c.name, " ".join(bits[1:]))
                return ""
            if word == "spun":
                self.spun[c.name] = self.spun.get(c.name, 0) + 1
                return ""
            if word == "childgone":
                self.children.pop(int(bits[0]), None)
                return ""
            raise ValueError(f"{word!r} is not a request (hello, read, readings, write, sleep, wait, "
                             f"time, log, info, note)")

        def _take(self, name):
            self.active = True
            v = self.latest[name] = self.senses.read(name, self.k, self.d)
            return v

        # one physics step

        def control(self, t, d):
            self.t, self.d = t, d
            self.k = int(round(t / self.dt))
            self.active = False
            for c in self.clients:
                c.calls = c.times = 0
            if self.held:
                self._everyone_waits()
            else:
                self._pace()
            if self.active:
                self.calls += 1
                self.times.append(t)
                for name in self.sensors:
                    self.readings.setdefault(name, []).append(self.latest.get(name))
                for name, a in self.actuators.items():
                    self.commands.setdefault(name, []).append(a.commanded())

        def _next(self):
            """The program whose turn it is, or None."""
            ready = [c for c in self.clients if c.state == "new" or c.state == "wait"
                     and (c.wants or c.due is not None and c.due <= self.k)]
            return min(ready, key=lambda c: c.order) if ready else None

        def _go(self, c):
            c.heard = time.monotonic()
            self.dirty = True
            if c.state == "new":
                c.state = "run"
                self.turns[c.name] = time.perf_counter()
                return self._say(c, f"ok {self.t!r} {self.dt!r} {'held' if self.held else 'wall'}")
            c.state, c.wants, c.due, c.ext, c.asked = "run", False, None, False, False
            pending, c.pending = getattr(c, "pending", None), None
            self.turns[c.name] = time.perf_counter()
            if pending:
                return self._answer(c, *pending)
            self._say(c, f"ok {self.t!r}")

        def _probe(self):
            """Ask each program that waits for a message too whether one has come."""
            asked = [c for c in self.clients if c.state == "wait" and c.ext and not c.wants]
            for c in asked:
                c.asked = True
                self._say(c, "?")
            until = time.monotonic() + self.limit
            while any(c.asked and c.state == "wait" for c in asked):
                if not self._poll(0.5) and time.monotonic() > until:
                    for c in asked:
                        if c.asked and c.state == "wait":
                            c.asked = c.ext = False
                            self.not_held.append(f"{c.name}: it said it waits for something else too, and did "
                                                 f"not answer `?`; it is no longer asked (from t = {self.t:g} s)")

        def _expected(self):
            """Whether time stands still for a process still to connect."""
            now = time.monotonic()
            for name, p in self.programs.items():
                wanted = p.get("connections", 1)
                if name in self.exits or sum(1 for n, _ in self.joined if n == name) >= wanted:
                    continue
                if self.procs[name].poll() is not None:
                    self._exited(name)
                    self.notes.append(f"the program {name} ended (exit code 0) and never spoke to the simulation")
                    continue
                if now - self.began < self.start_limit:
                    return True
                self.exits[name] = {"exit_code": None, "t_s": round(self.t, 6)}
                self.not_held.append(f"{name}: it did not connect within {self.start_limit:g} s "
                                     f"(`start_limit_s`), so time does not wait for it")
            for pid, (since, name, what) in list(self.children.items()):
                if now - since < JOIN_LIMIT_S:
                    return True
                del self.children[pid]
                self.not_held.append(f"{name}: the process it started ({what or pid}) never connected, so time "
                                     f"does not wait for it")
            return False

        def _everyone_waits(self):
            """Let the programs run at this instant until each waits for a later one."""
            while True:
                running = [c for c in self.clients if c.state in ("run", "hello")]
                if not running:
                    if self.loud and len(self.clients) > 1:
                        time.sleep(NET_PAUSE_S)
                    self.loud = False
                    if self.dirty:
                        self.dirty = False
                        if any(c.ext and c.state == "wait" for c in self.clients):
                            self._probe()
                            continue
                    nxt = self._next()
                    # none starts before all are there, so the order is the call's; unless one is long
                    # in coming, which may be waiting for another to start
                    if nxt and not (nxt.state == "new" and time.monotonic() - self.began < TOGETHER_S
                                    and self._expected()):
                        self._go(nxt)
                    elif self._expected():
                        if not self._poll(0.002):
                            self.dirty = True       # one may be waiting for a process to end
                    elif not self._poll(0):
                        return
                    continue
                if self._poll(OVERLAP_S / 2):
                    continue
                silent = time.monotonic() - max(c.heard for c in running)
                nxt = self._next()
                if nxt and silent > (OVERLAP_START_S if any(c.first for c in running) else OVERLAP_S):
                    self.overlaps += 1
                    self._go(nxt)
                    continue
                for c in running:
                    quiet = time.monotonic() - c.heard
                    if quiet > max(0.05 if c.loosened else self.limit, c.looked + self.limit - c.heard):
                        self._stuck(c, quiet)

        def _stack(self, c):
            """Where a Python program is, in its own words (`faulthandler`), or ""."""
            if not (c.python and c.pid) or os.name == "nt":
                return ""
            path = os.path.join(self.stacks, f"{c.pid}.txt")
            try:
                size = os.path.getsize(path)
                os.kill(c.pid, signal.SIGUSR1)
                time.sleep(0.1)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    fh.seek(size)
                    lines = fh.read().splitlines()
            except OSError:
                return ""
            root = self.spec.get("root") or "\0"
            mine = [x.strip() for x in lines if root in x and "site-packages" not in x]
            return (mine or [x.strip() for x in lines if x.strip().startswith("File")] or [""])[0]

        def _stuck(self, c, quiet):
            before = _cpu_seconds(c.pid) if c.pid else None
            time.sleep(0.05 if c.loosened else 0.3)
            after = _cpu_seconds(c.pid) if c.pid else None
            if self._poll(0):
                return
            where = "" if c.loosened else self._stack(c)
            at = f" ({where})" if where else ""
            if before is not None and after is not None and after - before < (0.02 if c.loosened else 0.1):
                if not c.loosened:
                    self.not_held.append(
                        f"{c.name}: at t = {self.t:g} s it waited {quiet:.3g} s for something that is not the "
                        f"simulation's clock{at}, so time went on without it: from there the run need not repeat")
                c.state, c.loosened = "loose", True
                return
            if c.first and quiet < self.start_limit:
                c.looked = time.monotonic()         # still importing, or setting up
                return
            raise Stop(f"the program {c.name} ran for {quiet:.3g} s of wall time at t = {self.t:g} s without "
                       f"waiting{at}: it was stopped there. A loop that never sleeps or reads the clock does "
                       f"this; for a long computation raise `step_limit_s` (`start_limit_s` before its first "
                       f"wait)",
                       {"stage": "run", "program": c.name, "hung": True, "where": where or None})

        def _pace(self):
            """The wall's clock: this step is due at its own time on it, and requests are answered
            as they come."""
            if self.wall0 is None:
                while self._expected() or any(c.state == "hello" for c in self.clients):
                    self._poll(0.05)
                self.wall0 = time.monotonic() - self.t
            while True:
                late = time.monotonic() - self.wall0 - self.t
                nxt = self._next()
                while nxt:
                    self._go(nxt)
                    nxt = self._next()
                if not self._poll(max(0.0, -late)) and late >= 0:
                    break
            if late > self.behind:
                self.behind, self.behind_t = late, self.t
            if self.k % 200 == 0:
                for name, proc in self.procs.items():
                    if name not in self.exits and proc.poll() is not None:
                        self._exited(name)

        # the end

        def _group(self, proc, sig):
            try:
                if os.name == "nt":
                    proc.kill()
                else:
                    os.killpg(proc.pid, sig)
            except OSError:
                pass

        def close(self, kill=False):
            if self.over:
                return
            self.over = True
            for c in list(self.clients):
                self._say(c, "end")
            until = time.monotonic() + (0.0 if kill else END_LIMIT_S)
            waited = [p for n, p in self.procs.items() if self.programs[n].get("connections", 1)]
            while time.monotonic() < until and any(p.poll() is None for p in waited):
                if self.clients:
                    self._poll(0.02)            # what it still asks is not answered: the run is over
                else:
                    time.sleep(0.02)
            for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
                left = [p for p in self.procs.values() if p.poll() is None]
                for p in self.procs.values():   # its children too, when it has gone itself
                    self._group(p, sig)
                until = time.monotonic() + 0.5
                while left and time.monotonic() < until and any(p.poll() is None for p in left):
                    time.sleep(0.01)
            for p in self.procs.values():
                p.wait()
            for c in self.clients:
                c.sock.close()
            self.clients = []
            if self.listener:
                self.listener.close()
            if self.watch:
                try:
                    self.watch.stdin.write(b"done\n")
                    self.watch.stdin.close()
                except OSError:
                    pass
                self.watch.wait()

        def report(self, times, tau, sat, cur, n):
            out = super().report(times, tau, sat, cur, n)
            rows = {}
            for name, p in self.programs.items():
                us = self.turn_us.get(name) or []
                rows[name] = {"run": p.get("run") or f"{p['file']}:{p.get('function') or 'step'}",
                              "folder": p["cwd"], "turns": len(us),
                              "turn_us_mean": round(sum(us) / len(us), 1) if us else None,
                              "turn_us_max": round(max(us), 1) if us else None,
                              **({"python": self.pythons[name]} if name in self.pythons else {}),
                              **({"ended": self.exits[name]} if name in self.exits else {}),
                              "printed": self._tail(name)}
            notes = list(self.notes)
            for name, count in sorted(self.spun.items()):
                notes.append(f"{name} never slept at {count} instants: a program that asks {SPIN} times at one "
                             f"instant, or the time {SPIN_TIME} times in a row, is moved on one physics step")
            if self.overlaps:
                notes.append(f"{self.overlaps} times one program was let run beside another that said nothing for "
                             f"{OVERLAP_S:g} s: there the order of what they did is the computer's")
            for name, e in self.exits.items():
                if e["exit_code"] is not None:
                    notes.append(f"the program {name} ended by itself at t = {e['t_s']:g} s (exit code "
                                 f"{e['exit_code']}); what it last commanded stayed")
            for key in ("rate_hz", "rate_hz_asked", "rate_hz_from", "period_steps", "host_step_us",
                        "round_trip_us", "timing_note"):
                out.pop(key)            # of one step() called at a rate; a program has its turns
            out.update(programs=rows, clock="held" if self.held else "wall", not_held=self.not_held,
                       program_notes=notes, raised=self.raised)
            if not self.held:
                out["behind_s_max"] = round(self.behind, 4)
                out["behind_at_t_s"] = round(self.behind_t, 4)
            return out

    return Programs
