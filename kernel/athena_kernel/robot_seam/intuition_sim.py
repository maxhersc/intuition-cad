"""The simulated machine's hardware, for a Python program: `import intuition_sim` works in a
simulation and nowhere else, so on the machine itself the import fails and the program uses its
real drivers.

    read(sensor) -> number, or [x, y, z]        write(actuator, torque=0.2) / write(output, 1)
    readings() -> {sensor: value}               log(name, number)     a trace in the series file
    now() -> simulated seconds                  sleep(seconds)        wait_until(t)
    info() -> what there is to read and write, its units, the seed

`time.sleep`, `time.monotonic`, threads, queues and sockets need nothing from here: in a run whose
clock is held they keep the simulation's time as they are (`_intuition_clock.py`). In one whose
clock is the wall's they are the computer's, and `now()` and `sleep()` here are the simulation's.

Python 3.9 or later, the standard library only: it runs in the project's own Python.
"""
import json
import os
import socket
import sys
from urllib.parse import quote, unquote


class Ended(Exception):
    """The run is over."""


def out_of_the_way(fd):
    """*fd* at a high number. After a fork macOS leaves a kqueue's number free, and a program that
    then closes its kqueue would close whatever had taken it."""
    try:
        import fcntl
        high = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 100)
    except (ImportError, OSError):
        return fd
    os.close(fd)
    return high


class Link:
    """One connection to the simulation. One request at a time."""

    def __init__(self, name=None):
        host, _, port = os.environ["INTUITION_SIM"].rpartition(":")
        # the C socket: `_intuition_clock` holds socket.socket to the clock, never this one
        import _socket
        self.sock = _socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock = _socket.socket(socket.AF_INET, socket.SOCK_STREAM, 0, out_of_the_way(self.sock.detach()))
        self.sock.connect((host, int(port)))
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf, self.t, self.dt, self.held, self.greeted = b"", 0.0, 0.0, True, False
        name = quote(name) if name else os.environ.get("INTUITION_SIM_PROGRAM", "main")
        version = ".".join(map(str, sys.version_info[:3]))
        self.send(f"hello {os.environ['INTUITION_SIM_KEY']} {name} {os.getpid()} python{version} "
                  f"{os.getppid()}")

    def fileno(self):
        return self.sock.fileno()

    def send(self, text):
        try:
            self.sock.sendall((text + "\n").encode())
        except OSError:
            raise Ended from None

    def line(self):
        """The next line, without its end."""
        while b"\n" not in self.buf:
            try:
                got = self.sock.recv(1 << 16)
            except OSError:
                got = b""
            if not got:
                raise Ended
            self.buf += got
        line, self.buf = self.buf.split(b"\n", 1)
        line = line.decode()
        if line == "end":
            raise Ended
        return line

    def greet(self):
        """Wait for the answer to `hello`: this program's turn to begin."""
        if not self.greeted:
            self.greeted = True
            _, t, dt, how = self.line().split()
            self.t, self.dt, self.held = float(t), float(dt), how == "held"

    def ask(self, text):
        self.greet()
        self.send(text)
        line = self.line()
        while line == "?":                  # asked of an earlier wait, already answered
            line = self.line()
        if line[:2] != "ok":
            raise ValueError(line[3:])
        return line[3:]


_link = None
_lock = None


def _ask(text):
    global _link, _lock
    clock = sys.modules.get("_intuition_clock")
    if clock is not None and clock.CLOCK is not None:
        return clock.CLOCK.ask(text)
    if _lock is None:
        import threading
        _lock = threading.Lock()
    with _lock:
        if _link is None or _link.pid != os.getpid():
            _link = Link()
            _link.pid = os.getpid()
        try:
            return _link.ask(text)
        except Ended:
            raise KeyboardInterrupt("the simulated run is over") from None


def _values(text):
    got = [float(x) for x in text.split()]
    return got[0] if len(got) == 1 else got


def read(sensor):
    return _values(_ask("read " + quote(str(sensor))))


def readings():
    return json.loads(_ask("readings"))


def write(name, value=None, **command):
    """`write("arm", torque=0.2)`, `write("wheel", duty=0.5)`, `write("grip", target_deg=30)`; an
    output of `coupled` as `write("fan", 1)`. It is held until the next."""
    if value is not None:
        command["value"] = value
    if len(command) != 1:
        raise ValueError("give one command, such as torque=0.2 or duty=0.5")
    (field, v), = command.items()
    _ask(f"write {quote(str(name))} {quote(field)} {float(v)!r}")


def log(name, value):
    _ask(f"log {quote(str(name))} {float(value)!r}")


def info():
    return json.loads(_ask("info"))


def now():
    clock = sys.modules.get("_intuition_clock")
    if clock is not None and clock.CLOCK is not None:
        return clock.CLOCK.read_clock()
    return float(_ask("time"))


def sleep(seconds):
    import time
    time.sleep(max(0.0, seconds))


def wait_until(t):
    left = t - now()
    if left > 0:
        clock = sys.modules.get("_intuition_clock")
        if clock is not None and clock.CLOCK is not None:
            clock.CLOCK.sleep_until(t)
        else:
            sleep(left)


__all__ = ["read", "readings", "write", "log", "info", "now", "sleep", "wait_until", "unquote"]
