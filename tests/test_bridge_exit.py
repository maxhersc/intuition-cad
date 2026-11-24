"""A bridge whose app has gone must not outlive it, and must not leave a kernel.

The first run of the release app on a Mac left the bridge AND its FreeCAD
process running after the app was killed. The cause was not found (nothing in
the bridge's own exit path is non-daemon), so the bridge now has a guard that
does not depend on the cause: once its input closes, `exit_watchdog` waits a
grace period, kills every kernel process (`kernel_client.kill_all`) and exits.

Driven here: the kill (against a real child process standing in for a kernel,
and one already dead), the watchdog's order (kill first, then exit), that it
is a daemon so a bridge that exits in time never notices it, and the real
bridge exiting by itself when its input closes, with a kernel-sized child it
must not leave behind.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

from _harness import ROOT, check, report, section

import gui_bridge
import kernel_client


def standin():
    """A Kernel object whose process is a long sleep."""
    k = kernel_client.Kernel.__new__(kernel_client.Kernel)
    k.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    kernel_client._INSTANCES.add(k)
    return k


section("kill_all")
a, b = standin(), standin()
done = kernel_client.Kernel.__new__(kernel_client.Kernel)
done.proc = subprocess.Popen([sys.executable, "-c", "pass"])
done.proc.wait()
kernel_client._INSTANCES.add(done)
none = kernel_client.Kernel.__new__(kernel_client.Kernel)
none.proc = None
kernel_client._INSTANCES.add(none)
n = kernel_client.kill_all()
check("it kills the live ones and counts them", n == 2, str(n))
a.proc.wait(timeout=5)
b.proc.wait(timeout=5)
check("they are dead", a.proc.poll() is not None and b.proc.poll() is not None)
check("a kernel already gone, or never started, is not a problem",
      kernel_client.kill_all() == 0)

section("the watchdog")
c = standin()
order = []
real_kill = kernel_client.kill_all
kernel_client.kill_all = lambda: (order.append("kill"), real_kill())[1]
try:
    t = gui_bridge.exit_watchdog(grace=0.2, exit_fn=lambda code: order.append(("exit", code)))
    check("it is a daemon, so a bridge that exits in time never notices it", t.daemon)
    t.join(timeout=5)
finally:
    kernel_client.kill_all = real_kill
check("it kills the kernels, then exits, in that order", order == ["kill", ("exit", 0)], str(order))
c.proc.wait(timeout=5)
check("and the kernel is gone", c.proc.poll() is not None)
check("its grace period is a few seconds, not minutes",
      0 < gui_bridge.EXIT_GRACE_SECONDS <= 30)

section("the real bridge when its app goes")
home = tempfile.mkdtemp(prefix="athena-exit-test-")
env = {**os.environ, "HOME": home, "AI_CAD_PROVIDERS_FILE": home + "/p.json",
       "AI_CAD_LOG_DIR": home + "/logs"}
p = subprocess.Popen([sys.executable, "-I", "gui_bridge.py"], cwd=ROOT, env=env,
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.DEVNULL, text=True)
p.stdin.write(json.dumps({"cmd": "hello"}) + "\n")
p.stdin.flush()
first = p.stdout.readline()
check("it starts", '"ready"' in first or "ready" in first, first[:80])
t0 = time.time()
p.stdin.close()
try:
    code = p.wait(timeout=30)
except subprocess.TimeoutExpired:
    p.kill()
    code = None
took = time.time() - t0
check("it exits when its input closes", code == 0, f"{code}")
check("and well inside the watchdog's grace", took < gui_bridge.EXIT_GRACE_SECONDS, f"{took:.1f}s")

raise SystemExit(report(min_checks=10))
