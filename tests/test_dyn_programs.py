"""A robot's own programs driving the simulated machine (`controller_programs.py` and
`robot_seam/`, docs/sim/robot_code.md): the same law as one file, a package, C, threads, asyncio and
several processes gives the same motion; tasks at two rates against the recursion worked here; a run
repeats exactly; what goes wrong is said with its file and line.

No kernel. SKIPS without mujoco; the C program is skipped without a C compiler.

    the law       torque = -0.1 q - 0.01 q' (deg), read and set every 2 ms on the pendulum
    two rates     on the free wheel, dt 1 ms: a fast task every 4 ms sets torque = 2e-5 (want - w),
                  a slow one every 20 ms sets want = 5 (90 - q); at an instant of both the slow
                  goes first. In between the torque is held: w += torque / J dt, q += w dt.
"""
import os
import shutil
import subprocess
import sys
import time

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

from _robot_fixture import J, TMP, WHEEL, apart, run, value, write  # noqa: E402

import math  # noqa: E402

SENSORS = {"enc": {"kind": "encoder", "joint": "Pivot"}, "tach": {"kind": "tachometer", "joint": "Pivot"}}
ACTS = {"m": {"kind": "torque", "joint": "Pivot"}}


def drive(programs, duration=0.5, **more):
    return run({"programs": programs, "sensors": SENSORS, "actuators": ACTS, **more}, duration)


section("one law, however the program is written")
write("controllers/pd.py", """RATE_HZ = 500

def step(t, s, state):
    return {"m": {"torque": -0.1 * s["enc"] - 0.01 * s["tach"]}}
""")
one = run({"file": "controllers/pd.py", "sensors": SENSORS, "actuators": ACTS})
want = value(one)
check("the law as one step() moves the pendulum", max(map(abs, want)) > 0.5, str(max(map(abs, want))))

write("src/robot/__init__.py", "")
write("src/robot/law.py", "def torque(q, w):\n    return -0.1 * q - 0.01 * w\n")
write("src/robot/hardware.py", """try:
    import intuition_sim as sim
except ImportError:
    raise SystemExit("on the machine: open the encoder and the driver here")

def angle(): return sim.read("enc")
def speed(): return sim.read("tach")
def command(torque): sim.write("m", torque=torque)
""")
write("src/robot/main.py", """import time
from robot import hardware, law

def main():
    nxt = time.monotonic()
    while True:
        hardware.command(law.torque(hardware.angle(), hardware.speed()))
        nxt += 0.002
        time.sleep(max(0.0, nxt - time.monotonic()))

if __name__ == "__main__":
    main()
""")


def same(name, got, limit=0.0):
    worst = apart(value(got), want)
    c = got["controller"]
    check(name, worst <= limit and not got["cut_short"] and not c["not_held"],
          f"apart {worst:.3g} deg; {got['cut_short']}; {c['not_held']}; {c['printed'][-300:]}")


package = drive({"main": {"run": "python -m robot.main", "folder": "src"}})
same("a package with its own loop, clock and sleeps: the same motion at every sample", package)
check("  ...the answer names the program, its Python and its turns",
      "program main (python -m robot.main): 250 turns" in package["words"] and "python3." in package["words"],
      package["words"])
check("  ...and which Python was used and why", "no .venv" in package["assumed"], package["assumed"])
same("the step() file run as a program", drive({"main": {"file": "controllers/pd.py"}}))

write("threads.py", """import queue, threading, time
import intuition_sim as sim

readings, stop, lock = queue.Queue(), threading.Event(), threading.Lock()
seen = 0

def sense():
    global seen
    while not stop.wait(0.002 if seen else 0):
        with lock:
            seen += 1
        readings.put((sim.read("enc"), sim.read("tach")))

def telemetry():
    while True:
        time.sleep(0.05)
        with lock:
            sim.log("seen", seen)

threading.Thread(target=sense).start()
threading.Thread(target=telemetry, daemon=True).start()
while True:
    q, w = readings.get(timeout=1)
    sim.write("m", torque=-0.1 * q - 0.01 * w)
""")
threads = drive({"main": "python threads.py"})
same("threads that share a queue, a lock and an event", threads)
check("  ...each on simulated time: the third logged the count at 50, 100, ... ms",
      threads["series"]["controller"]["logs"]["seen"][:3] == [[0.05, 25.0], [0.1, 50.0], [0.15, 75.0]]
      or threads["series"]["controller"]["logs"]["seen"][:3] == [[0.05, 26.0], [0.1, 51.0], [0.15, 76.0]],
      str(threads["series"]["controller"]["logs"]["seen"][:3]))

write("aio.py", """import asyncio
import intuition_sim as sim

async def control(box):
    while True:
        q, w = await box.get()
        sim.write("m", torque=-0.1 * q - 0.01 * w)

async def main():
    box, loop = asyncio.Queue(), asyncio.get_running_loop()
    task = asyncio.create_task(control(box))
    nxt = loop.time()
    while True:
        # the reading in a thread of the pool, as a blocking driver's would be
        got = await asyncio.to_thread(lambda: (sim.read("enc"), sim.read("tach")))
        await box.put(got)
        nxt += 0.002
        await asyncio.sleep(nxt - loop.time())

asyncio.run(main())
""")
same("asyncio, with a blocking call in its thread pool", drive({"main": "python aio.py"}))

section("several processes")
write("sensor_node.py", """import socket, struct, time
import intuition_sim as sim
out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
nxt = time.time()
while True:
    out.sendto(struct.pack("dd", sim.read("enc"), sim.read("tach")), ("127.0.0.1", PORT))
    nxt += 0.002
    time.sleep(max(0, nxt - time.time()))
""".replace("PORT", str(20000 + os.getpid() % 20000)))
write("drive_node.py", """import socket, struct
import intuition_sim as sim
box = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
box.bind(("127.0.0.1", PORT))
while True:
    q, w = struct.unpack("dd", box.recv(64))
    sim.write("m", torque=-0.1 * q - 0.01 * w)
""".replace("PORT", str(20000 + os.getpid() % 20000)))
nodes = {"drive": "python drive_node.py", "sense": "python sensor_node.py"}
two = drive(nodes)
same("two programs over UDP, one blocked in recv(): the message arrives at the instant it was sent", two)

write("spawned.py", """import multiprocessing as mp, sys
import intuition_sim as sim

def sense(out):
    import time
    nxt = time.monotonic()
    while True:
        out.put((sim.read("enc"), sim.read("tach")))
        nxt += 0.002
        time.sleep(max(0, nxt - time.monotonic()))

if __name__ == "__main__":
    ctx = mp.get_context(sys.argv[1])
    box = ctx.Queue()
    ctx.Process(target=sense, args=(box,), daemon=True).start()
    while True:
        q, w = box.get()
        sim.write("m", torque=-0.1 * q - 0.01 * w)
""")
for how in ("spawn", "fork", "forkserver"):
    if os.name != "nt":
        same(f"multiprocessing ({how}) and its Queue", drive({"main": ["python", "spawned.py", how]}))
write("parent.py", """import subprocess, sys
import intuition_sim as sim
print(subprocess.run(["echo", "a tool of its own"], capture_output=True, text=True).stdout, end="")
assert sim.now() == 0, sim.now()
child = subprocess.Popen([sys.executable, "-c", '''
import time, intuition_sim as sim
nxt = time.monotonic()
while True:
    print(sim.read("enc"), sim.read("tach"), flush=True)
    nxt += 0.002
    time.sleep(max(0, nxt - time.monotonic()))
'''], stdout=subprocess.PIPE, text=True)
for line in child.stdout:
    q, w = map(float, line.split())
    sim.write("m", torque=-0.1 * q - 0.01 * w)
""")
piped = drive({"main": "python parent.py"})
same("a child process read line by line through its pipe", piped)
check("  ...and an ordinary tool run on the way took no simulated time",
      "a tool of its own" in piped["controller"]["printed"], piped["controller"]["printed"])

section("a program that is not Python")
cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
write("firmware/main.c", r"""/* the control loop: knows nothing of a simulation */
#include "hal.h"
int main(void) {
    hal_start();
    for (;;) {
        double q = hal_read("enc"), w = hal_read("tach");
        hal_write("m", "torque", -0.1 * q - 0.01 * w);
        hal_sleep(0.002);
    }
}
""")
write("firmware/hal.h", """void hal_start(void);
double hal_read(const char *sensor);
void hal_write(const char *actuator, const char *field, double value);
void hal_sleep(double seconds);
""")
write("firmware/hal_sim.c", r"""#include "hal.h"
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
static FILE *in; static int fd; static char line[256];
static const char *ask(const char *text) {
    write(fd, text, strlen(text));
    if (!fgets(line, sizeof line, in) || !strncmp(line, "end", 3)) exit(0);
    if (strncmp(line, "ok", 2)) { fputs(line, stderr); exit(1); }
    return line + 2;
}
void hal_start(void) {
    char host[64], text[256]; int port, on = 1;
    sscanf(getenv("INTUITION_SIM"), "%63[^:]:%d", host, &port);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(port)};
    inet_pton(AF_INET, host, &to.sin_addr);
    fd = socket(AF_INET, SOCK_STREAM, 0);
    if (connect(fd, (struct sockaddr *)&to, sizeof to)) { perror("connect"); exit(1); }
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    in = fdopen(fd, "r");
    snprintf(text, sizeof text, "hello %s %s %d\n", getenv("INTUITION_SIM_KEY"),
             getenv("INTUITION_SIM_PROGRAM"), (int)getpid());
    ask(text);
}
double hal_read(const char *s) { char t[128]; snprintf(t, sizeof t, "read %s\n", s); return atof(ask(t)); }
void hal_write(const char *a, const char *f, double v) {
    char t[160]; snprintf(t, sizeof t, "write %s %s %.17g\n", a, f, v); ask(t);
}
void hal_sleep(double s) { char t[64]; snprintf(t, sizeof t, "sleep %.17g\n", s); ask(t); }
""")
if cc:
    made = subprocess.run([cc, "-O1", "-o", str(TMP / "firmware/robot"), str(TMP / "firmware/main.c"),
                           str(TMP / "firmware/hal_sim.c")], capture_output=True, text=True)
    check("the C program compiles", made.returncode == 0, made.stderr[-800:])
    same("a C program over the seam, no library of ours in it", drive({"main": ["firmware/robot"]}))
    mixed = drive({"arm": ["firmware/robot"], "watch": "python watch.py"}) if write("watch.py", """import time
import intuition_sim as sim
while True:
    sim.log("angle", sim.read("enc"))
    time.sleep(0.1)
""") else None
    same("  ...beside a Python one that watches", mixed)
else:
    print("SKIP  no C compiler: the C program")

section("two rates against the recursion")
SPIN = {"q": {"kind": "encoder", "joint": "Axle"}, "w": {"kind": "tachometer", "joint": "Axle"}}
AXLE = {"m": {"kind": "torque", "joint": "Axle"}}
q = w = torque = aim = 0.0
hand = [0.0]
for k in range(1000):
    if k % 20 == 0:
        aim = 5 * (90 - q)
    if k % 4 == 0:
        torque = 2e-5 * (aim - w)
    w += math.degrees(torque / J) * 1e-3
    q += w * 1e-3
    hand.append(q)
write("two_rates.py", """import threading, time
import intuition_sim as sim
want = 0.0
def every(period, work):
    nxt = time.monotonic()
    while True:
        work()
        nxt += period
        time.sleep(max(0, nxt - time.monotonic()))
def slow():
    global want
    want = 5 * (90 - sim.read("q"))
def fast():
    sim.write("m", torque=2e-5 * (want - sim.read("w")))
threading.Thread(target=every, args=(0.02, slow)).start()
every(0.004, fast)
""")
write("outer.py", """import socket
RATE_HZ = 50
out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
def step(t, s, state):
    out.sendto(repr(5 * (90 - s["q"])).encode(), ("127.0.0.1", PORT))
""".replace("PORT", str(40000 + os.getpid() % 20000)))
write("inner.py", """import socket
RATE_HZ = 250
box = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
box.bind(("127.0.0.1", PORT))
box.setblocking(False)
want = 450.0        # the first message is sent before this program has opened its socket
def step(t, s, state):
    global want
    try:
        want = float(box.recv(64))
    except BlockingIOError:
        pass
    return {"m": {"torque": 2e-5 * (want - s["w"])}}
""".replace("PORT", str(40000 + os.getpid() % 20000)))


def spin(programs, **more):
    return run({"programs": programs, "sensors": SPIN, "actuators": AXLE, **more}, 1.0, WHEEL, 0.001)


both = spin({"main": "python two_rates.py"})
worst = apart(value(both), hand)
print(f"   ends {hand[-1]:.4f} deg by hand; two threads apart {worst:.3g} deg")
check("a 50 Hz and a 250 Hz thread: every sample is the recursion's (its rounding, 2e-6 deg)", worst < 2e-6,
      f"{worst} {both['controller']['printed'][-300:]} {both['cut_short']}")
files = spin({"outer": {"file": "outer.py"}, "inner": {"file": "inner.py", "rate_hz": 250}})
check("the same as two step() files, each a program at its own rate, that poll a socket",
      apart(value(files), hand) < 2e-6, f"{apart(value(files), hand)} {files['cut_short']}")

section("a run repeats exactly")
write("random_walk.py", """import random, threading, time
import intuition_sim as sim
def push(name):
    while True:
        time.sleep(random.uniform(0.001, 0.01))
        sim.write("m", torque=random.gauss(0, 0.02) + 1e-3 * sim.read("noisy"))
for n in range(4):
    threading.Thread(target=push, args=(n,)).start()
""")


def walk(seed):
    got = run({"programs": {"main": "python random_walk.py"}, "seed": seed, "actuators": AXLE,
               "sensors": {"noisy": {"kind": "encoder", "joint": "Axle", "noise_rms": 0.5}}}, 0.5, WHEEL, 0.001)
    return value(got), got


first, again, other = walk(7), walk(7), walk(8)
check("four threads with random sleeps and a noisy sensor: the same seed, the same run",
      first[0] == again[0] and max(map(abs, first[0])) > 1, f"{apart(first[0], again[0])} {first[1]['cut_short']}")
check("  ...and another seed another run", apart(first[0], other[0]) > 0.1)

section("programs that never sleep, and clocks of other kinds")
write("busy.py", """import time, datetime
import intuition_sim as sim
began, day = time.perf_counter(), datetime.datetime.now()
while True:
    sim.write("m", torque=-0.1 * sim.read("enc") - 0.01 * sim.read("tach"))
    nxt = time.perf_counter() + 0.002
    while time.perf_counter() < nxt - 1e-9:
        pass
    sim.log("day", (datetime.datetime.now() - day).total_seconds() - (time.perf_counter() - began))
""")
busy = drive({"main": "python busy.py"}, 0.1)
check("a loop that waits by reading the clock is moved on, a physics step at a time, to the same instants",
      apart(value(busy), want[:201]) == 0 and "never slept" in busy["words"], busy["words"])
check("  ...and datetime.now() is on the same clock (to its microsecond)",
      max(abs(v) for _, v in busy["series"]["controller"]["logs"]["day"]) < 2e-6)
write("free.py", """import intuition_sim as sim
while True:
    sim.write("m", torque=-0.1 * sim.read("enc") - 0.01 * sim.read("tach"))
""")
check("a loop with no wait at all runs, a few hundred turns a physics step",
      not drive({"main": "python free.py"}, 0.02)["cut_short"])

section("the end of the run, files, and modules exchanged")
write("tidy.py", """import time
import RPi.GPIO as GPIO
import intuition_sim as sim
seen = []
try:
    while True:
        seen.append(sim.now())
        GPIO.output(17, len(seen) % 2)
        time.sleep(0.1)
finally:
    time.sleep(0.5)
    sim.write("m", torque=0)
    open("log/seen.txt", "w").write(repr(seen))
""")
write("log/.keep", "")
write("sim/gpio.py", """import intuition_sim as sim
def output(pin, on): sim.log(f"pin {pin}", on)
""")
tidy = drive({"main": "python tidy.py"}, 0.35, replace={"RPi.GPIO": "sim/gpio.py"})
check("the program is told the run is over as Ctrl-C tells it, and finishes its file",
      (TMP / "log/seen.txt").read_text() == "[0.0, 0.1, 0.2, 0.3]", (TMP / "log/seen.txt").read_text())
check("a driver this computer does not have (RPi.GPIO) is a file of the project's in the simulation",
      [v for _, v in tidy["series"]["controller"]["logs"]["pin 17"]] == [1, 0, 1, 0], tidy["words"])

section("what goes wrong is said, with its file and line")
write("src/robot/deep.py", "def ratio(a, b):\n    return a / b\n")
write("fails.py", """import sys, time
sys.path.insert(0, "src")
from robot import deep
time.sleep(0.05)
deep.ratio(1, 0)
""")
fails = drive({"main": "python fails.py"})
st = fails["controller"]["stopped"]
check("an error in a module of the package ends the run there, naming that module's line",
      st["where"] == os.path.join("src", "robot", "deep.py") + ":2" and "a / b" in st["code"]
      and abs(st["t_s"] - 0.05) < 1e-9 and "ZeroDivisionError" in st["why"], str(st))
check("  ...or not, when the call says to go on", not drive(
    {"main": {"run": "python fails.py", "on_exit": "go on"}}, 0.1)["cut_short"])
write("bad.py", "import time\ntime.sleep(0.01)\nfrom robot import broken\n")
write("src/robot/broken.py", "def f():\n    return (1\n")
bad = drive({"main": {"run": "python bad.py", "env": {"PYTHONPATH": str(TMP / "src")}}})
check("a syntax error in an imported module: its file and line", bad["controller"]["stopped"].get("where")
      == os.path.join("src", "robot", "broken.py") + ":2", str(bad["controller"]["stopped"]))
write("controllers/helped.py", "RATE_HZ = 100\nfrom robot import deep\n\ndef step(t, s, state):\n"
                               "    deep.ratio(1, 0 if t >= 0.1 else 1)\n")
helped = run({"file": "controllers/helped.py", "sensors": SENSORS, "actuators": ACTS})
check("the one-file form imports from the project's src/ and names the helper's line too",
      helped["controller"]["stopped"].get("where") == os.path.join("src", "robot", "deep.py") + ":2"
      and os.path.join("src", "robot", "deep.py") + ":2" in helped["controller"]["stopped"]["why"],
      str(helped["controller"]["stopped"]))
write("src/robot/deep.py", "def ratio(a, b):\n    return 7 + 0\n")
stamp = os.stat(TMP / "src/robot/deep.py")
write("reads.py", "import sys\nsys.path.insert(0, 'src')\nimport intuition_sim as sim\nfrom robot import deep\n"
                  "sim.log('got', deep.ratio(1, 1))\n")
subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'src'); from robot import deep"], cwd=TMP)
write("src/robot/deep.py", "def ratio(a, b):\n    return 8 + 0\n")
os.utime(TMP / "src/robot/deep.py", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
fresh = drive({"main": "python reads.py"}, 0.01)
check("an edit of the same length in the same second is picked up (Python's own cache misses it)",
      fresh["series"]["controller"]["logs"]["got"] == [[0.0, 8.0]], str(fresh["series"]["controller"]["logs"]))
check("  ...and a program that ends by itself is said, its last command held", "ended by itself" in fresh["words"])
write("wrong.py", "import intuition_sim as sim\nsim.read('nope')\n")
check("a sensor that is not there names those that are",
      "the sensors are enc, tach" in drive({"main": "python wrong.py"})["controller"]["stopped"]["why"])
gone = drive({"main": ["no-such-program"]})
check("a program that is not there is said", "could not be started" in gone["controller"]["stopped"]["why"])

section("what cannot be held to the clock is said, and the rest runs")
write("blocked.py", """import ctypes
import intuition_sim as sim
sim.write("m", torque=0.01)
def outside():
    ctypes.CDLL(None).sleep(600)
outside()
""")
started = time.monotonic()
blocked = drive({"main": "python blocked.py", "other": "python watch.py"}, 0.3, step_limit_s=0.7)
said = " ".join(blocked["controller"]["not_held"])
check("a wait inside a C library: time goes on without that program, and the answer names the line",
      not blocked["cut_short"] and "main" in said and "blocked.py" in said and "line 5" in said, said)
check("  ...the other program ran on", len(blocked["series"]["controller"]["logs"]["angle"]) == 3
      and time.monotonic() - started < 20)
write("spins.py", "import intuition_sim as sim\nsim.now()\nflag = False\nwhile not flag:\n    pass\n")
spins = drive({"main": "python spins.py"}, 0.1, step_limit_s=0.7, start_limit_s=1)
check("a loop that computes for ever ends the run, naming its line",
      "without waiting" in (spins["cut_short"] or "") and "spins.py" in spins["cut_short"], str(spins["cut_short"]))
alarm = drive({"main": "python alarm.py"}, 0.05) if write("alarm.py", """import signal, time
import intuition_sim as sim
signal.signal(signal.SIGALRM, lambda *a: None)
signal.setitimer(signal.ITIMER_REAL, 5)
time.sleep(1)
""") else None
check("a signal timer is said to run on this computer's clock", "setitimer" in alarm["words"], alarm["words"])

section("the project's own Python")
subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(TMP / ".venv")], check=True)
site = next((TMP / ".venv").glob("lib/python3*/site-packages"), TMP / ".venv" / "Lib" / "site-packages")
(site / "only_here.py").write_text("VALUE = 42.0\n")
write("uses_env.py", "import only_here, intuition_sim as sim\nsim.log('v', only_here.VALUE)\n")
env = drive({"main": "python uses_env.py"}, 0.01)
check("a project with a .venv runs in it, and the answer says so",
      env["series"]["controller"]["logs"].get("v") == [[0.0, 42.0]] and "the project's .venv" in env["assumed"],
      f"{env['cut_short']} {env['assumed']}")
shell = drive({"main": ["sh", "-c", "python uses_env.py; true"]}, 0.01)
check("  ...so does a python that a shell script starts",
      shell["series"]["controller"]["logs"].get("v") == [[0.0, 42.0]], f"{shell['cut_short']} {shell['words']}")
check("  ...and `python: \"engine\"` is the simulation's own", "only_here" in str(
    drive({"main": "python uses_env.py"}, 0.01, python="engine")["cut_short"]))
shutil.rmtree(TMP / ".venv")

section("the wall's clock")
# A softer law than the rest's: that one's damping, 0.573 N*m*s/rad on 1e-3 kg*m2, is unstable called
# less often than every 2 J / kd = 3.5 ms, and a real sleep(0.002) comes back every 3.3 ms, or later on
# a busy computer. This one's limit is 35 ms.
write("controllers/soft.py", "RATE_HZ = 500\ndef step(t, s, state):\n"
      "    return {'m': {'torque': -0.02 * s['enc'] - 0.001 * s['tach']}}\n")
write("wall.py", """import time
import intuition_sim as sim
began, t0 = time.time(), sim.now()
while True:
    sim.write("m", torque=-0.02 * sim.read("enc") - 0.001 * sim.read("tach"))
    sim.log("apart", (time.time() - began) - (sim.now() - t0))
    time.sleep(0.002)
""")
started = time.monotonic()
wall = drive({"main": "python wall.py"}, 0.6, clock="wall")
took = time.monotonic() - started
slip = max(abs(v) for _, v in wall["series"]["controller"]["logs"]["apart"])
end = apart(value(wall)[-1:], [run({"file": "controllers/soft.py", "sensors": SENSORS, "actuators": ACTS}, 0.6)
                               ["joints"]["Pivot"][0]["end"]])
print(f"   0.6 s in {took:.2f} s; behind at most {wall['controller']['behind_s_max']} s; clocks apart {slip:.4f} s")
check("a program on the real clock and the physics keep pace, and the most it was behind is said",
      took >= 0.6 and slip < 0.05 and "does not repeat exactly" in wall["assumed"], f"{took} {slip}")
check("  ...and the pendulum settles as it does in held time (0.02 deg)", end < 0.02, str(end))

section("nothing a run started outlives it")


def lives(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def pid_in(name, seconds=20):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        text = (TMP / name).read_text() if (TMP / name).exists() else ""
        if text.endswith("\n"):
            return int(text)
        time.sleep(0.02)
    return 0


if os.name != "nt":
    write("leaves.py", """import subprocess, time
child = subprocess.Popen(["sleep", "600"])
open("child.txt", "w").write(f"{child.pid}\\n")
while True:
    time.sleep(0.01)
""")
    drive({"main": "python leaves.py"}, 0.02)
    child = pid_in("child.txt")
    time.sleep(0.2)
    check("a process that a program left running is stopped with the run", child and not lives(child), str(child))
    write("killed.py", f"""import sys
sys.path[:0] = [{str(os.path.dirname(os.path.abspath(__file__)))!r}]
import _harness, _robot_fixture as F, os, shutil
made, F.TMP = F.TMP, F.Path({str(TMP)!r})
os.chdir(F.TMP)
shutil.rmtree(made)
F.run({{"programs": {{"main": {{"run": ["sh", "-c", "echo $$ > shell.txt; sleep 600"]}}}}}}, 1.0)
""")
    engine = subprocess.Popen([sys.executable, str(TMP / "killed.py")], stdout=subprocess.DEVNULL)
    shell = pid_in("shell.txt")
    alive = lives(shell)
    engine.kill()               # as the kernel does past the run's limit: it cannot clean up
    engine.wait()
    time.sleep(0.5)
    check("  ...and so is every program when the engine itself is killed", shell and alive and not lives(shell),
          f"{shell} {alive}")

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=40))
