"""An ordinary Python program held to the simulation's clock (docs/sim/robot_code.md).

`sitecustomize` calls `install()` before any of the program's own code is imported. From then on the
program's sleeps, clocks, locks, queues, events, sockets and pipes are the standard library's in every
way but one: they pass SIMULATED time. Nothing in the program is changed.

HOW. One thread of the process runs at a time. Whatever makes a thread wait (`sleep`, a lock another
holds, a timed `Event.wait`, `recv` with nothing there) puts it down here with what it waits for, and
the next thread that can go on does, in order. When none can, the process tells the simulation the
earliest instant any of them waits for and is quiet until then. So time passes only while everything
waits, however long the computer takes, and the threads take turns the same way at every run.

What a thread waits for is an instant, another thread, a file descriptor (a message from another
program) or a test (a child process that ends). The last two come from outside the process, so the
simulation asks (`?`) before it moves time on.

NOT HELD: a wait inside a library's own C code, which this cannot see. Such a program holds time still
until the wait ends, or, if it ends only as time passes, until the simulation goes on without it and
says so (`controller_programs.py`). Threads a C library starts are not held either.

Python 3.9 or later, the standard library only."""
import _thread
import importlib.machinery          # both before `Finder` is asked for them
import importlib.util
import os
import sys
import time
from collections import deque
from types import SimpleNamespace
from urllib.parse import quote

import _intuition_where as own

#: What `time.time()` says at the start of every run, 2026-01-01 00:00 UTC, and `time.monotonic()`.
EPOCH, UPTIME = 1767225600.0, 1000.0
#: A thread that reads the clock, or calls the machine, this many times at one instant is a loop
#: that never sleeps: it goes on one physics step later.
SPIN = 900
#: A process that serves others and joins the clock only when it forks one (multiprocessing's).
LATER = "INTUITION_SIM_LATER"
#: An instant this share of a physics step away is this one (`controller_programs` has the same):
#: `time.time()` is good to 2.4e-7 s, which a loop that adds up its own instants collects.
NEAR = 0.05

CLOCK = None
R = SimpleNamespace(allocate=_thread.allocate_lock, ident=_thread.get_ident, sleep=time.sleep,
                    start_new=_thread.start_new_thread)
ROOT = os.environ.get("INTUITION_SIM_ROOT", "")


class Task:
    """One thread and what it waits for."""
    __slots__ = ("gate", "wake", "fds", "test", "why", "main", "done", "joiners", "n", "at", "calls")
    count = 0

    def __init__(self, main=False):
        self.gate = R.allocate()
        self.gate.acquire()
        self.wake, self.fds, self.test, self.why = None, (), None, None
        self.main, self.done, self.joiners = main, False, []
        self.at, self.calls = None, 0
        Task.count += 1
        self.n = Task.count


class Clock:
    def __init__(self):
        self.tasks, self.blocked, self.ready = {}, {}, deque()
        self.link = None
        self.now, self.ended, self.told, self.sent = 0.0, False, False, False
        self.last = {}
        self.bell = None

    def join(self):
        """This thread is the process's only one: connect, and hold it from here."""
        import intuition_sim
        self.__init__()
        self.Ended = intuition_sim.Ended
        self.link = intuition_sim.Link()
        self.bell = [intuition_sim.out_of_the_way(end) for end in os.pipe()]
        self.tasks[R.ident()] = Task(main=True)
        self.greet()            # its turn, before any of its own code: what programs do to each
        # other while they start is in the same order at every run

    def me(self):
        """This thread's Task; None for one the clock does not hold (a C library's), and before the
        process has joined."""
        return self.tasks.get(R.ident())

    def greet(self):
        if not self.link.greeted:
            try:
                self.link.greet()
                self.now = self.link.t
            except self.Ended:
                self.end()

    # the simulation

    def ask(self, text):
        me = self.me()
        if me is None:
            raise RuntimeError("the simulated machine was called from a thread that a C library started, "
                               "which the simulation's clock does not hold")
        self.greet()
        self.count(me)
        if not self.ended:
            try:
                got = self.last[text] = self.link.ask(text)
                return got
            except self.Ended:
                self.end()
                self.interrupt(me)
        return self.last.get(text, "0")

    def tell(self, text):
        """`ask` for the seam's own words, whose answer nobody needs."""
        try:
            self.greet()
            if not self.ended:
                self.link.ask(text)
        except (self.Ended, ValueError):
            pass

    def end(self):
        self.ended = True
        for task in list(self.blocked):
            if task.main:
                self.rouse(task, first=True)

    def interrupt(self, me):
        """The run is over: the program is told as Ctrl-C tells it, so that it can finish."""
        if me.main and not self.told:
            self.told = True
            raise KeyboardInterrupt
        if not me.main:
            raise SystemExit

    # the clock

    def read_clock(self):
        me = self.me()
        if me is not None:
            self.greet()
            self.count(me)
        return self.now

    def count(self, me):
        if me.at != self.now:
            me.at, me.calls = self.now, 0
        me.calls += 1
        if me.calls > SPIN:
            me.calls = 0
            if not self.ended:
                self.tell("spun")
            self.block(me, wake=self.now + self.link.dt)

    def sleep_until(self, t):
        me = self.me()
        self.greet()
        self.count(me)
        self.block(me, wake=t)

    # the threads

    def rouse(self, task, why="event", first=False):
        """*task* can go on. False if it was not waiting."""
        if self.blocked.pop(task, None) is None:
            return False
        task.why = why
        (self.ready.appendleft if first else self.ready.append)(task)
        if self.me() is None:
            os.write(self.bell[1], b"x")            # said by a thread not held: whoever waits looks up
        return True

    def block(self, me, wake=None, fds=(), test=None):
        """Put this thread down until *wake*, a descriptor of *fds* [(fd, 0 to read | 1 to write)] is
        ready, *test* is true, or another thread rouses it. Says which: "time" or "event"."""
        me.wake, me.fds, me.test, me.why = wake, fds, test, None
        self.blocked[me] = True
        self.hand_on(me)
        if self.ended:
            self.interrupt_main(me)
        return me.why

    def interrupt_main(self, me):
        if me.main and not self.told:
            self.told = True
            raise KeyboardInterrupt

    def hand_on(self, me):
        nxt = self.pick()
        if nxt is not me:
            nxt.gate.release()
            me.gate.acquire()

    def pick(self):
        while not self.ready:
            self.pump()
        return self.ready.popleft()

    def finish(self, me):
        me.done = True
        self.tasks.pop(R.ident(), None)
        for task in me.joiners:
            self.rouse(task)
        self.pick().gate.release()

    def outside(self):
        """Rouse those whose descriptor or test is ready now."""
        for task in list(self.blocked):
            if task.fds and self.any_ready(task.fds) or task.test and task.test():
                self.rouse(task)

    @staticmethod
    def any_ready(fds):
        try:
            return any(R.select([f for f, w in fds if not w], [f for f, w in fds if w], [], 0)[:2])
        except (OSError, ValueError):
            return True                             # closed: its owner finds out for itself

    def due(self):
        for task in sorted((t for t in self.blocked if t.wake is not None and t.wake <= self.now + NEAR * self.link.dt),
                           key=lambda t: (t.wake, t.n)):
            self.rouse(task, "time")

    def pump(self):
        """No thread can go on: wait, outside the process, until one can."""
        self.greet()
        self.due()
        self.outside()
        if self.ready:
            return
        wakes = [t.wake for t in self.blocked if t.wake is not None]
        fds = [f for t in self.blocked for f in t.fds]
        ext = bool(fds) or any(t.test for t in self.blocked)
        if self.ended:
            # nothing holds the clock any more: it runs as fast as the program does
            if wakes:
                self.now = max(self.now, min(wakes))
            else:
                R.sleep(0.005)
            return
        words = f"wait {min(wakes) if wakes else float('inf')!r}" + " ext" * ext
        if not self.sent and "zmq" not in sys.modules and "grpc" not in sys.modules:
            words += " quiet"
        self.sent = False
        try:
            self.link.send(words)
            called = False
            while True:
                if b"\n" not in self.link.buf:
                    reads = [self.link, self.bell[0], *(f for f, w in fds if not w)]
                    try:
                        got = R.select(reads if not called else [self.link], [f for f, w in fds if w]
                                       if not called else [], [])
                    except (OSError, ValueError):
                        got = [[None], [], []]
                    if self.link not in got[0]:
                        if self.bell[0] in got[0]:
                            os.read(self.bell[0], 4096)
                        called = True
                        self.link.send("busy")
                        continue
                line = self.link.line()
                if line == "?":
                    if not called:
                        called = any(t.fds and self.any_ready(t.fds) or t.test and t.test()
                                     for t in list(self.blocked)) or bool(self.ready)
                        self.link.send("busy" if called else "idle")
                    continue
                self.now = float(line.split()[1])
                break
        except self.Ended:
            self.end()
        self.due()
        self.outside()

    # what the standard library waits on

    def wait_fd(self, fd, write=False, timeout=None):
        """Wait until *fd* is ready; False if *timeout* s pass first. True at once for a thread that
        is not held (the real call then waits)."""
        me = self.me()
        if me is None or self.any_ready([(fd, write)]):
            return True
        self.greet()
        return self.block(me, None if timeout is None else self.now + timeout, [(fd, write)]) != "time" \
            or self.any_ready([(fd, write)])

    def until(self, me, test):
        """What *test* gives once it is not None."""
        box = {}

        def look():
            try:
                box["got"] = test()
            except BaseException as exc:
                box["raised"] = exc
                return True
            return box["got"] is not None
        if not look():
            while box.get("got") is None and "raised" not in box:
                self.block(me, test=look)
        if "raised" in box:
            raise box["raised"]
        return box["got"]


class Lock:
    """`threading.Lock`, waited for in simulated time."""
    __slots__ = ("_l", "_waiters", "__weakref__")

    def __init__(self):
        self._l, self._waiters = R.allocate(), deque()

    def acquire(self, blocking=True, timeout=-1):
        if self._l.acquire(False):
            return True
        if not blocking:
            if timeout != -1:
                raise ValueError("can't specify a timeout for a non-blocking call")
            return False
        me = CLOCK.me()
        if me is None:
            until = None if timeout < 0 else R.monotonic() + timeout
            while not self._l.acquire(False):
                if until is not None and R.monotonic() >= until:
                    return False
                R.sleep(0.0005)
            return True
        CLOCK.greet()
        wake = None if timeout < 0 else CLOCK.now + timeout
        while True:
            self._waiters.append(me)
            try:
                if self._l.acquire(False):
                    return True
                late = CLOCK.block(me, wake) == "time"
            finally:
                if me in self._waiters:
                    self._waiters.remove(me)
            if self._l.acquire(False):
                return True
            if late:
                return False

    def release(self):
        self._l.release()
        while self._waiters:
            if CLOCK.rouse(self._waiters.popleft()):
                break

    def locked(self):
        return self._l.locked()

    def _at_fork_reinit(self):
        self._l = R.allocate()
        self._waiters.clear()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()

    def __repr__(self):
        return f"<{'locked' if self.locked() else 'unlocked'} lock on the simulation's clock>"


# ── the standard library, a module at a time ────────────────────────────────

def _time():
    names = ("time", "monotonic", "perf_counter", "localtime", "gmtime", "ctime", "strftime", "asctime",
             "clock_gettime", "clock_gettime_ns")
    for name in names:
        setattr(R, name, getattr(time, name, None))
    R.time_ns, R.monotonic_ns, R.perf_counter_ns = time.time_ns, time.monotonic_ns, time.perf_counter_ns

    def held(offset, real):
        return lambda: real() if CLOCK.me() is None else offset + CLOCK.read_clock()

    def held_ns(offset, real):
        return lambda: real() if CLOCK.me() is None else int(offset) * 10 ** 9 + round(CLOCK.read_clock() * 1e9)

    time.time, time.time_ns = held(EPOCH, R.time), held_ns(EPOCH, R.time_ns)
    time.monotonic, time.monotonic_ns = held(UPTIME, R.monotonic), held_ns(UPTIME, R.monotonic_ns)
    time.perf_counter, time.perf_counter_ns = held(UPTIME, R.perf_counter), held_ns(UPTIME, R.perf_counter_ns)

    def sleep(seconds):
        me = CLOCK.me()
        if me is None:
            return R.sleep(seconds)
        if seconds < 0:
            raise ValueError("sleep length must be non-negative")
        CLOCK.sleep_until(CLOCK.read_clock() + seconds)
    time.sleep = sleep
    time.localtime = lambda s=None: R.localtime(time.time() if s is None else s)
    time.gmtime = lambda s=None: R.gmtime(time.time() if s is None else s)
    time.ctime = lambda s=None: R.ctime(time.time() if s is None else s)
    time.asctime = lambda t=None: R.asctime(time.localtime() if t is None else t)
    time.strftime = lambda form, t=None: R.strftime(form, time.localtime() if t is None else t)
    if R.clock_gettime:
        wall = {time.CLOCK_REALTIME: EPOCH, time.CLOCK_MONOTONIC: UPTIME}
        for n in ("CLOCK_MONOTONIC_RAW", "CLOCK_BOOTTIME", "CLOCK_UPTIME_RAW"):
            if hasattr(time, n):
                wall[getattr(time, n)] = UPTIME
        time.clock_gettime = lambda c: R.clock_gettime(c) if c not in wall or CLOCK.me() is None \
            else wall[c] + CLOCK.read_clock()
        time.clock_gettime_ns = lambda c: R.clock_gettime_ns(c) if c not in wall or CLOCK.me() is None \
            else int(wall[c]) * 10 ** 9 + round(CLOCK.read_clock() * 1e9)


def _threads():
    _thread.allocate_lock = _thread.allocate = Lock

    def start_new_thread(function, args, kwargs={}):
        if CLOCK.me() is None:
            return R.start_new(function, args, kwargs)
        task = Task()

        def run():
            _enter(task)
            try:
                function(*args, **kwargs)
            finally:
                CLOCK.finish(task)
        CLOCK.ready.append(task)
        return R.start_new(run, ())
    _thread.start_new_thread = _thread.start_new = start_new_thread

    import threading
    if hasattr(threading, "_start_new_thread"):
        threading._start_new_thread = R.start_new
    threading._allocate_lock = threading.Lock = Lock
    threading._CRLock = None                        # its Python twin, on the lock above
    threading._time = time.monotonic
    T = threading.Thread
    R.start, R.bootstrap, R.join, R.alive, R.shutdown = (
        T.start, T._bootstrap, T.join, T.is_alive, threading._shutdown)

    def start(self):
        if CLOCK.me() is not None and not self._started.is_set():
            self._sim_task = task = Task()
            CLOCK.ready.append(task)
            try:
                return R.start(self)
            except BaseException:
                if task in CLOCK.ready:
                    CLOCK.ready.remove(task)
                raise
        return R.start(self)

    def bootstrap(self):
        task = getattr(self, "_sim_task", None)
        if task is None:
            return R.bootstrap(self)
        _enter(task)
        try:
            R.bootstrap(self)
        finally:
            CLOCK.finish(task)

    def join(self, timeout=None):
        me, task = CLOCK.me(), getattr(self, "_sim_task", None)
        if me is not None and task is not None and task is not me and not task.done:
            CLOCK.greet()
            wake = None if timeout is None else CLOCK.now + max(timeout, 0)
            while not task.done:
                task.joiners.append(me)
                if CLOCK.block(me, wake) == "time":
                    break
            if not task.done:
                return None
        return R.join(self, timeout if task is None or task is me else None)

    def is_alive(self):
        task = getattr(self, "_sim_task", None)
        if task is not None and task.done:
            R.join(self)                            # it is on its way out: a moment
        return R.alive(self)

    def shutdown():
        """The main thread has finished: the others that are not daemons go on until they have."""
        if CLOCK.me() is not None:
            last = getattr(threading, "_threading_atexits", [])
            while last:
                last.pop()()
            for th in list(threading.enumerate()):
                if not th.daemon and th is not threading.current_thread():
                    th.join()
        R.shutdown()
    T.start, T._bootstrap, T.join, T.is_alive, threading._shutdown = start, bootstrap, join, is_alive, shutdown


def _enter(task):
    task.gate.acquire()
    CLOCK.tasks[R.ident()] = task


def _select():
    import select
    R.select = select.select

    def fd(x):
        return x if isinstance(x, int) else x.fileno()

    def held(r, w, x, timeout=None):
        me = CLOCK.me()
        if me is None:
            return R.select(r, w, x, timeout)
        r, w, x = list(r), list(w), list(x)
        got = R.select(r, w, x, 0)
        if any(got):
            return got
        now = CLOCK.read_clock()
        if timeout is not None and timeout <= 0:
            return got
        CLOCK.block(me, None if timeout is None else now + timeout,
                    [(fd(f), False) for f in r] + [(fd(f), True) for f in w])
        return R.select(r, w, x, 0)
    select.select = held
    if not hasattr(select, "poll"):
        return
    R.poll = select.poll

    class Poll:
        """`select.poll()`, waited for in simulated time."""

        def __init__(self):
            self._p, self._on = R.poll(), {}

        def register(self, f, events=select.POLLIN | select.POLLPRI | select.POLLOUT):
            self._p.register(f, events)
            self._on[fd(f)] = events

        def modify(self, f, events):
            self._p.modify(f, events)
            self._on[fd(f)] = events

        def unregister(self, f):
            self._p.unregister(f)
            self._on.pop(fd(f), None)

        def poll(self, ms=None):
            me = CLOCK.me()
            if me is None:
                return self._p.poll(ms)
            got = self._p.poll(0)
            if got or ms is not None and 0 <= ms <= 0:
                return got
            CLOCK.block(me, None if ms is None or ms < 0 else CLOCK.read_clock() + ms / 1e3,
                        [(f, bool(e & select.POLLOUT)) for f, e in self._on.items()])
            return self._p.poll(0)
    select.poll = Poll


def _selectors(m):
    def hold(cls):
        real = cls.select

        def select(self, timeout=None):
            me = CLOCK.me()
            if me is None:
                return real(self, timeout)
            got = real(self, 0)
            now = CLOCK.read_clock()
            if got or timeout is not None and timeout <= 0:
                return got
            fds = [(k.fd, w) for k in self.get_map().values()
                   for w, bit in ((False, m.EVENT_READ), (True, m.EVENT_WRITE)) if k.events & bit]
            CLOCK.block(me, None if timeout is None else now + timeout, fds)
            return real(self, 0)
        cls.select = select
    for name in ("SelectSelector", "PollSelector", "EpollSelector", "DevpollSelector", "KqueueSelector"):
        if hasattr(m, name):
            hold(getattr(m, name))


def _socket(m):
    S = m.socket
    now_or_not = getattr(m, "MSG_DONTWAIT", 0)

    def near(s):
        """Is the other end on this computer? Time stands still for an answer from anywhere else."""
        if s.family not in (m.AF_INET, m.AF_INET6):
            return True
        try:
            host = s.getpeername()[0]
        except OSError:
            return True
        return host.startswith(("127.", "::ffff:127.")) or host == "::1"

    def ready(s, write=False):
        limit = s.gettimeout()
        if limit == 0:
            if not write:
                CLOCK.read_clock()                  # asked over and over, it is a loop that waits
            return
        if near(s) and not CLOCK.wait_fd(s.fileno(), write, limit):
            raise TimeoutError("timed out")

    def reading(name):
        real = getattr(S, name)

        def call(self, *a, **k):
            if CLOCK.me() is not None:
                ready(self)
            return real(self, *a, **k)
        call.__name__ = name
        setattr(S, name, call)
    for name in ("recv", "recv_into", "recvfrom", "recvfrom_into", "recvmsg", "recvmsg_into", "_accept"):
        if hasattr(S, name):
            reading(name)

    def loud(s):
        if s.family in (m.AF_INET, m.AF_INET6):
            CLOCK.sent = True
    send_ = S.send

    def send(self, data, flags=0):
        if CLOCK.me() is None or self.gettimeout() == 0:
            loud(self)
            return send_(self, data, flags)
        loud(self)
        while True:
            ready(self, True)
            try:
                return send_(self, data, flags | now_or_not)
            except BlockingIOError:
                R.sleep(0.0002)

    def sendall(self, data, flags=0):
        if CLOCK.me() is None or self.gettimeout() == 0:
            loud(self)
            return sendall_(self, data, flags)
        with memoryview(data) as view, view.cast("B") as left:
            at = 0
            while at < len(left):
                at += send(self, left[at:], flags)
    sendall_ = S.sendall
    S.send, S.sendall = send, sendall
    for name in ("sendto", "sendmsg", "connect", "connect_ex"):
        def talking(self, *a, _real=getattr(S, name), **k):
            loud(self)
            return _real(self, *a, **k)
        setattr(S, name, talking)


def _files():
    """Pipes read through `os.read`, and children waited for."""
    import stat
    R.read, R.waitpid = os.read, os.waitpid

    def read(fd, n):
        if CLOCK.me() is not None:
            mode = os.fstat(fd).st_mode
            if (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode) or stat.S_ISCHR(mode)) and os.get_blocking(fd):
                CLOCK.wait_fd(fd)
        return R.read(fd, n)

    def waitpid(pid, options):
        me = CLOCK.me()
        if me is None:
            return R.waitpid(pid, options)

        def ended():
            got = R.waitpid(pid, options | os.WNOHANG)
            return got if got[0] or options & os.WNOHANG else None
        got = CLOCK.until(me, ended)
        if got[0]:
            CLOCK.tell(f"childgone {got[0]}")
        return got
    os.read = read
    if os.name != "nt":
        os.waitpid = waitpid
    if hasattr(os, "fork"):
        R.fork = os.fork

        def fork():
            pid = R.fork()
            if pid and CLOCK.me() is not None:
                CLOCK.tell(f"child {pid} fork")
            return pid
        os.fork = fork
        os.register_at_fork(after_in_child=_in_child)


def _in_child():
    if CLOCK.link is not None:
        CLOCK.link.sock.close()
        for end in CLOCK.bell:
            os.close(end)
    os.environ.pop(LATER, None)
    CLOCK.join()


def _still(real):
    """*real* with simulated time standing still: what it waits for is not another of the threads."""
    def call(*a, **k):
        me = CLOCK.tasks.pop(R.ident(), None)
        try:
            return real(*a, **k)
        finally:
            if me is not None:
                CLOCK.tasks[R.ident()] = me
    return call


def _pipe_reader():
    import io

    class Pipe(io.FileIO):
        """A pipe's reading end, waited for in simulated time."""

        def readinto(self, b):
            if CLOCK.me() is not None:
                CLOCK.wait_fd(self.fileno())
            return super().readinto(b)

        def read(self, n=-1):
            if n is None or n < 0:
                return self.readall()
            b = bytearray(n)
            got = self.readinto(b)
            return None if got is None else bytes(b[:got])

        def readall(self):
            out = bytearray()
            while True:
                chunk = self.read(1 << 16)
                if not chunk:
                    return bytes(out)
                out += chunk
    return io, Pipe


def _subprocess(m):
    io, Pipe = _pipe_reader()

    def open_(file, mode="r", bufsize=-1, *a, **k):
        if mode != "rb" or not isinstance(file, int):
            return io.open(file, mode, bufsize, *a, **k)
        raw = Pipe(file, "rb")
        return raw if bufsize == 0 else io.BufferedReader(raw, io.DEFAULT_BUFFER_SIZE if bufsize < 2 else bufsize)
    m.io = SimpleNamespace(**{**vars(io), "open": open_})
    real = m.Popen._execute_child

    real = _still(real)             # it reads a pipe until the child has begun

    def execute(self, args, *a, **k):
        got = real(self, args, *a, **k)
        if CLOCK.me() is not None and self.pid:
            first = args if isinstance(args, (str, bytes)) else (list(args) or [""])[0]
            CLOCK.tell(f"child {self.pid} {quote(os.path.basename(os.fsdecode(first)).split(' ')[0])}")
        return got
    m.Popen._execute_child = execute


def _mp_util(m):
    if not hasattr(m, "spawnv_passfds"):
        return
    real = m.spawnv_passfds

    def spawn(path, args, passfds):
        words = b" ".join(os.fsencode(a) for a in args)
        if b"resource_tracker" in words or b"forkserver" in words:
            os.environ[LATER] = "1"
        try:
            return real(path, args, passfds)
        finally:
            os.environ.pop(LATER, None)
    m.spawnv_passfds = spawn


def _mp_process(m):
    real = m.BaseProcess.start

    def start(self):
        real(self)
        if CLOCK.me() is not None and self.pid:
            CLOCK.tell(f"child {self.pid} {quote(str(self.name))}")
    m.BaseProcess.start = start


def _mp_synchronize(m):
    real = m.SemLock._make_methods

    def make(self):
        real(self)
        now = self._semlock.acquire

        def acquire(block=True, timeout=None):
            me = CLOCK.me()
            if me is None or not block:
                return now(block, timeout)
            CLOCK.greet()
            wake = None if timeout is None else CLOCK.now + max(timeout, 0)
            while not now(False):               # by this thread: a recursive one knows its owner
                if CLOCK.block(me, wake, test=lambda: not self._semlock._is_zero()) == "time":
                    return now(False)
            return True
        self.acquire = acquire
    m.SemLock._make_methods = make
    m.SemLock.__enter__ = lambda self: self.acquire()


def _mp_forkserver(m):
    m.Popen._launch = _still(m.Popen._launch)       # until the server that forks it has answered


def _datetime(m):
    real, day = m.datetime, m.date

    class Kind(type):
        def __instancecheck__(cls, x):
            return isinstance(x, real if cls is held else day) if cls in (held, held_day) else type.__instancecheck__(cls, x)

        def __subclasscheck__(cls, c):
            return issubclass(c, real if cls is held else day) if cls in (held, held_day) else type.__subclasscheck__(cls, c)

    held = held_day = None

    class datetime(real, metaclass=Kind):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(time.time(), tz)

        @classmethod
        def utcnow(cls):
            return cls.fromtimestamp(time.time(), m.timezone.utc).replace(tzinfo=None)

        @classmethod
        def today(cls):
            return cls.fromtimestamp(time.time())

    class date(day, metaclass=Kind):
        @classmethod
        def today(cls):
            return cls.fromtimestamp(time.time())
    held, held_day = datetime, date
    for cls in (datetime, date):
        cls.__module__, cls.__qualname__ = "datetime", cls.__name__
    m.datetime, m.date = datetime, date


def _queue(m):
    m.SimpleQueue = m._PySimpleQueue


def _seeded(m):
    """`random` and `numpy.random`'s shared generator start from the run's seed, so a run repeats;
    a program that seeds its own does as it says."""
    m.seed(int(os.environ.get("INTUITION_SIM_SEED") or 0) % (1 << 32))


def _signals():
    """What can only run on this computer's clock is said when it is used."""
    import signal

    def say(name, real):
        def call(*a):
            if CLOCK.me() is not None and any(x for x in a[-2:] if isinstance(x, (int, float))):
                CLOCK.tell("note " + quote(f"signal.{name} runs on this computer's clock, not the simulation's"))
            return real(*a)
        return call
    for name in ("setitimer", "alarm"):
        if hasattr(signal, name):
            setattr(signal, name, say(name, getattr(signal, name)))


#: Changed when the program imports them, so one that does not is not slowed.
AFTER = {"selectors": _selectors, "socket": _socket, "subprocess": _subprocess, "datetime": _datetime,
         "queue": _queue, "random": _seeded, "numpy.random": _seeded, "multiprocessing.util": _mp_util, "multiprocessing.process": _mp_process,
         "multiprocessing.synchronize": _mp_synchronize,
         "multiprocessing.popen_forkserver": _mp_forkserver}


class Finder:
    """First of the import system's finders: the modules the call exchanges (`replace`), and the
    standard library's as they are imported."""

    def __init__(self, replace, after):
        self.replace, self.after, self.busy = replace, after, set()

    def find_spec(self, name, path=None, target=None):
        if name in self.replace:
            file = self.replace[name]
            folder = None
            if os.path.isdir(file):
                file, folder = os.path.join(file, "__init__.py"), [file]
            return importlib.util.spec_from_file_location(name, file, submodule_search_locations=folder)
        parent = any(r.startswith(name + ".") for r in self.replace)
        if name in self.busy or not (parent or name in self.after):
            return None
        self.busy.add(name)
        try:
            spec = next((s for s in (f.find_spec(name, path, target) for f in sys.meta_path
                                     if f is not self and hasattr(f, "find_spec")) if s), None)
        finally:
            self.busy.discard(name)
        if spec is None and parent:                 # RPi, when only RPi.GPIO is given
            spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
        change = self.after.get(name)
        if spec is not None and change and spec.loader is not None and not isinstance(spec.loader, type):
            run = spec.loader.exec_module

            def exec_module(module):
                run(module)
                change(module)
            spec.loader.exec_module = exec_module
        return spec


def _hooks():
    """An uncaught error is told to the simulation, with its line in the project."""
    import json

    def tell(kind, exc, trace, fatal):
        import traceback
        got = {"error": f"{kind.__name__}: {exc}", "stage": "run", "fatal": fatal,
               **own.where(exc, ROOT, os.path.abspath(sys.argv[0]) if getattr(sys, "argv", None) else None),
               "traceback": "".join(traceback.format_exception(kind, exc, trace))[-1500:]}
        text = "error " + quote(json.dumps(got))
        try:
            if CLOCK is not None:
                if CLOCK.me() is not None:
                    CLOCK.tell(text)
            else:
                import intuition_sim
                intuition_sim._ask(text)
        except BaseException:
            pass
    shown = sys.excepthook

    def hook(kind, exc, trace):
        if issubclass(kind, KeyboardInterrupt) and (CLOCK is None or CLOCK.ended):
            return
        tell(kind, exc, trace, True)
        shown(kind, exc, trace)
    sys.excepthook = hook
    import threading
    thread_shown = threading.excepthook

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            tell(args.exc_type, args.exc_value, args.exc_traceback, False)
        thread_shown(args)
    threading.excepthook = thread_hook


def install():
    global CLOCK
    import json
    if ROOT:
        own.fresh_sources(ROOT)
    held = os.environ.get("INTUITION_SIM_CLOCK") != "wall"
    replace = json.loads(os.environ.get("INTUITION_SIM_REPLACE") or "{}")
    folder = os.environ.get("INTUITION_SIM_STACKS")
    if folder and os.path.isdir(folder) and os.name != "nt":
        import faulthandler
        import signal
        faulthandler.register(signal.SIGUSR1, open(os.path.join(folder, f"{os.getpid()}.txt"), "w"),
                              all_threads=True)
    after = {}
    if held:
        CLOCK = Clock()
        _time()
        _threads()
        _select()
        _files()
        _signals()
        for name, change in AFTER.items():
            if name in sys.modules:
                change(sys.modules[name])
            else:
                after[name] = change
    sys.meta_path.insert(0, Finder(replace, after))
    _hooks()
    if held and not os.environ.pop(LATER, None):
        CLOCK.join()
        import stat
        if sys.stdin is not None and stat.S_ISFIFO(os.fstat(0).st_mode):
            io, Pipe = _pipe_reader()
            sys.stdin = io.TextIOWrapper(io.BufferedReader(Pipe(0, "rb", closefd=False)))
