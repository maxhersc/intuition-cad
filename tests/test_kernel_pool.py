"""The kernel pool and fork (MAX-30), on the real kernel.

`kernel_pool.KernelPool` starts more kernel processes, each its own folder, and
`fork(design)` copies a design's current state into one of them. What has to
hold: a fork is a COPY (work on it never reaches the original or another
fork), a fork that fails changes nothing, a fork whose kernel dies does not
touch anyone else, a pool that was never used starts no process, and shutdown
leaves none behind. The default path (`kernel_client.shared()`) is never
touched: this module never calls it.

It also MEASURES two builds in parallel threads against the same two in series
and prints both; it asserts correctness, not a speed-up, because the box may
have few cores and a timing assertion would be a flaky one.

SKIPS when no kernel is installed.
"""
import os
import threading
import time
from pathlib import Path

from _harness import check, report, section

os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # this module probes the kernel's internals through scripts (server.UNFENCED)
from _kernel_harness import K, TMP, names  # noqa: E402 — SKIPs without a kernel

import kernel_client  # noqa: E402
import kernel_pool  # noqa: E402


def alive(pid):
    # os.kill(pid, 0) ends the process on Windows
    import portable
    return portable.pid_alive(pid) is not False


def build(kernel, design, script, **extra):
    return kernel.request("execute_script", design=design, script=script,
                          timeout=180, **extra)


def state_of(kernel, design):
    return kernel.request("get_state", design=design, timeout=60)["state"]


def cube(name, size, offset=0.0):
    return (f"ops.extrude_rectangle(body_name={name!r}, length_mm={size}, "
            f"width_mm={size}, height_mm={size}, center_x_mm={offset})")


def holes(name, n):
    """A plate with *n* holes cut one boolean at a time: a few seconds of work."""
    return (f"s = Part.makeBox(120, 120, 10)\n"
            f"for i in range({n}):\n"
            f"    x, y = 6 + (i % 10) * 11, 6 + (i // 10) * 11\n"
            f"    s = s.cut(Part.makeCylinder(3, 10, V(x, y, 0)))\n"
            f"add_body({name!r}, s)\n")


def volume(state, name):
    found = next((b for b in state["bodies"] if b["name"] == name), None)
    return found["volume_cm3"] if found else None


# ═════════════════════════════════════════════════════════════════════════════
section("A pool nobody uses starts nothing, and the default path is untouched")

check("this module never made the shared kernel", kernel_client._shared is None)
saved_env = os.environ.pop(kernel_pool.SIZE_ENV, None)
check("the cap defaults to 3", kernel_pool.pool_size() == 3)
os.environ[kernel_pool.SIZE_ENV] = "5"
check("AI_CAD_KERNEL_POOL sets the cap", kernel_pool.pool_size() == 5)
os.environ[kernel_pool.SIZE_ENV] = "nonsense"
check("a cap that is not a number falls back to the default",
      kernel_pool.pool_size() == 3)
os.environ[kernel_pool.SIZE_ENV] = "0"
check("a cap is never below one", kernel_pool.pool_size() == 1)
if saved_env is None:
    os.environ.pop(kernel_pool.SIZE_ENV)
else:
    os.environ[kernel_pool.SIZE_ENV] = saved_env

pool = kernel_pool.KernelPool(size=3, root=TMP / "pool", source=K)
check("a new pool has no member and no process",
      pool.members() == [] and pool.pids() == [], pool.pids())
check("and the shared kernel is still not made", kernel_client._shared is None)

# ═════════════════════════════════════════════════════════════════════════════
section("A fork is a copy in its own process")

build(K, "orig", cube("Base", 20))
build(K, "orig", cube("Peg", 5, offset=40.0))
orig_before = state_of(K, "orig")
K.request("new_document", design="other", label="other")
build(K, "other", cube("Elsewhere", 7))
active_before = K.request("designs")["active"]

fa = pool.fork("orig")
fb = pool.fork("orig")
check("two forks are two different processes, neither the source",
      len({fa.pid(), fb.pid(), K.proc.pid}) == 3,
      (fa.pid(), fb.pid(), K.proc.pid))
check("each has its own settings folder, autosave and render files",
      fa.home != fb.home and fa.autosave != fb.autosave
      and set(fa.render_paths().values()).isdisjoint(fb.render_paths().values())
      and fa.home != K.home and fa.autosave != K.autosave,
      (fa.home, fb.home))
check("a fork starts as the design was: same bodies, same volumes",
      names(state_of(fa, "orig")) == ["Base", "Peg"]
      and volume(state_of(fa, "orig"), "Base") == volume(orig_before, "Base")
      and names(state_of(fb, "orig")) == ["Base", "Peg"],
      names(state_of(fa, "orig")))
check("it keeps the operation log, so the checks still read it",
      len(state_of(fa, "orig")["timeline"]) == len(orig_before["timeline"]),
      len(state_of(fa, "orig")["timeline"]))
check("forking left the source's active design where it was",
      K.request("designs")["active"] == active_before, K.request("designs"))
check("the pool is at two members", len(pool.members()) == 2)

# ═════════════════════════════════════════════════════════════════════════════
section("Two forks built in parallel end different; the original is untouched")

results = {}


def worker(key, kernel, script):
    results[key] = build(kernel, "orig", script, render=kernel.render_paths())


threads = [
    threading.Thread(target=worker, args=("a", fa, cube("OnlyInA", 11, 80.0))),
    threading.Thread(target=worker, args=("b", fb, holes("OnlyInB", 20))),
]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("both builds succeeded",
      all(r["status"] == "success" for r in results.values()),
      [r.get("error") for r in results.values()])
sa, sb = state_of(fa, "orig"), state_of(fb, "orig")
check("fork A has its own new body and not B's",
      names(sa) == ["Base", "Peg", "OnlyInA"], names(sa))
check("fork B has its own new body and not A's",
      names(sb) == ["Base", "Peg", "OnlyInB"], names(sb))
check("the two ended with different volumes",
      volume(sa, "OnlyInA") != volume(sb, "OnlyInB"),
      (volume(sa, "OnlyInA"), volume(sb, "OnlyInB")))
orig_after = state_of(K, "orig")
check("the original has the bodies it had", names(orig_after) == ["Base", "Peg"],
      names(orig_after))
check("and the same operation log and volumes",
      orig_after["timeline"] == orig_before["timeline"]
      and volume(orig_after, "Base") == volume(orig_before, "Base"))
check("a render went to each fork's own file, not the source's",
      Path(fa.render_paths()["iso"]).exists()
      and Path(fb.render_paths()["iso"]).exists())
check("the source's other design was not disturbed",
      names(state_of(K, "other")) == ["Elsewhere"])
build(K, "orig", cube("OnlyInSource", 3, 120.0))
check("and work on the original does not reach a fork",
      "OnlyInSource" not in names(state_of(fa, "orig"))
      and "OnlyInSource" not in names(state_of(fb, "orig")))

# ═════════════════════════════════════════════════════════════════════════════
section("A fork whose kernel dies affects nobody else")

before_pid = fa.pid()
reply = build(fa, "orig", "import os\nos._exit(7)")
check("the crash is reported as one", reply.get("crashed") is True
      and reply["status"] == "failure", reply.get("error"))
check("the fork came back in a new process",
      fa.pid() is not None and fa.pid() != before_pid, (before_pid, fa.pid()))
check("holding what it had at its last good step, OnlyInA included",
      names(state_of(fa, "orig")) == ["Base", "Peg", "OnlyInA"],
      names(state_of(fa, "orig")))
check("the other fork is as it was", names(state_of(fb, "orig"))
      == ["Base", "Peg", "OnlyInB"], names(state_of(fb, "orig")))
check("and so is the original",
      names(state_of(K, "orig")) == ["Base", "Peg", "OnlyInSource"],
      names(state_of(K, "orig")))

fc = pool.fork("orig")
reply = build(fc, "orig", "import os\nos._exit(7)")
check("a fork that dies before it ever built anything comes back holding the "
      "copy, not an empty design",
      reply.get("crashed") is True
      and names(state_of(fc, "orig")) == ["Base", "Peg", "OnlyInSource"],
      names(state_of(fc, "orig")))
pool.release(fc)

# ═════════════════════════════════════════════════════════════════════════════
section("A fork that fails changes nothing")

designs_before = K.request("designs")
try:
    pool.fork("never-built")
    forked = True
except kernel_client.KernelError:
    forked = False
check("a design the source does not hold is refused, not made up", not forked)
check("and the source did not create it",
      "never-built" not in K.request("designs")["open"])
bad = kernel_pool.KernelPool(size=1, root=TMP / "pool-bad", source=K)
real_save = bad._save_copy
bad._save_copy = staticmethod(lambda *a, **k: (_ for _ in ()).throw(
    kernel_client.KernelError("disk full")))
try:
    bad.fork("orig")
    failed = False
except kernel_client.KernelError as exc:
    failed = "disk full" in str(exc)
check("a failed copy raises", failed)
check("the member went back to the pool and holds no design",
      len(bad.members()) == 1 and bad.members()[0].designs == set())
bad._save_copy = real_save
again = bad.fork("orig")
check("and the next fork on that member is a clean copy",
      names(state_of(again, "orig")) == ["Base", "Peg", "OnlyInSource"],
      names(state_of(again, "orig")))
check("a failed fork left the source's designs as they were",
      "orig" in K.request("designs")["open"]
      and set(designs_before["open"]) <= set(K.request("designs")["open"]))
bad.shutdown()

# ═════════════════════════════════════════════════════════════════════════════
section("The cap, and a released member is reused clean")

p2 = kernel_pool.KernelPool(size=2, root=TMP / "pool2", source=K)
m1, m2 = p2.fork("orig"), p2.fork("orig")
try:
    p2.fork("orig")
    full = False
except kernel_pool.PoolFull:
    full = True
check("past the cap a fork is refused, not queued forever", full)
check("and the refusal started no third process", len(p2.members()) == 2
      and len(p2.pids()) == 2, p2.pids())
build(m1, "orig", cube("Scratch", 4, 200.0))
pid1 = m1.pid()
p2.release(m1)
m3 = p2.fork("orig")
check("a released member is handed out again, in the same process",
      m3 is m1 and m3.pid() == pid1)
check("and holds a fresh copy, not what the last user built",
      "Scratch" not in names(state_of(m3, "orig")), names(state_of(m3, "orig")))
waiter = {}
p2.release(m3)


def late():
    waiter["m"] = p2.fork("orig", wait=20)


t = threading.Thread(target=late)
p2.fork("orig")                  # takes the free member again; pool is full
t.start()
time.sleep(0.5)
check("a fork told to wait is still waiting while the pool is full",
      t.is_alive())
p2.release(m2)
t.join(30)
check("and gets the member that is released", waiter.get("m") is m2)
p2.shutdown()

# ═════════════════════════════════════════════════════════════════════════════
section("Two builds in parallel against the same two in series (measured)")

ROUNDS = 3
p3 = kernel_pool.KernelPool(size=2, root=TMP / "pool3", source=K)
t0 = time.monotonic()
w1 = p3.fork("orig")
first_fork = time.monotonic() - t0       # includes starting the process
w2 = p3.fork("orig")
build(w1, "orig", "pass")        # both warmed: the first script pays for imports
build(w2, "orig", "pass")
p3.release(w2)
t0 = time.monotonic()
w2 = p3.fork("orig")
later_fork = time.monotonic() - t0       # a member already running

series, parallel, ok_all = [], [], True
for n in range(ROUNDS):
    a_name, b_name = f"A{n}", f"B{n}"
    for member in (w1, w2):           # each timing starts from a fresh copy
        p3.release(member)
    w1, w2 = p3.fork("orig"), p3.fork("orig")
    t0 = time.monotonic()
    build(w1, "orig", holes("S" + a_name, 100))
    build(w1, "orig", holes("S" + b_name, 100))
    series.append(time.monotonic() - t0)
    for member in (w1, w2):
        p3.release(member)
    w1, w2 = p3.fork("orig"), p3.fork("orig")
    out = {}

    def go(kernel, script, key):
        out[key] = build(kernel, "orig", script)

    t0 = time.monotonic()
    ts = [threading.Thread(target=go, args=(w1, holes("P" + a_name, 100), "A")),
          threading.Thread(target=go, args=(w2, holes("P" + b_name, 100), "B"))]
    for x in ts:
        x.start()
    for x in ts:
        x.join()
    parallel.append(time.monotonic() - t0)
    ok_all = ok_all and all(r["status"] == "success" for r in out.values())
check("every parallel build succeeded", ok_all)
check("and each landed in its own kernel only",
      f"P{a_name}" in names(state_of(w1, "orig"))
      and f"P{b_name}" not in names(state_of(w1, "orig"))
      and f"P{b_name}" in names(state_of(w2, "orig")))
cores = os.cpu_count()
print(f"   MEASURED  two 100-hole plates, {ROUNDS} rounds, {cores} cores:\n"
      f"             in series on one kernel  {[round(x, 2) for x in series]} s\n"
      f"             in parallel on two       {[round(x, 2) for x in parallel]} s\n"
      f"             speed-up (mean)          "
      f"{sum(series) / sum(parallel):.2f}x\n"
      f"             a fork: {first_fork:.2f} s with a process to start, "
      f"{later_fork:.2f} s into one already running")
check("the timings are numbers (the figures are the result, not a threshold)",
      min(series) > 0 and min(parallel) > 0)

# ═════════════════════════════════════════════════════════════════════════════
section("`home`: a kernel per design for the MCP server (ENGINEERING_MCP.md section 6)")

hp = kernel_pool.KernelPool(size=2, root=TMP / "home-pool")
m_a = hp.home("design-a")
m_b = hp.home("design-b")
check("two designs get two kernel processes, both started",
      m_a is not m_b and m_a.running() and m_b.running() and m_a.pid() != m_b.pid())
check("a design keeps its kernel on every later call", hp.home("design-a") is m_a)
m_c = hp.home("design-c")
check("past the cap a new design SHARES the least loaded kernel (here a's or b's)",
      m_c in (m_a, m_b) and len(hp.members()) == 2)
check("  ...and the shared homes say who lives where",
      sorted(d for ds in hp.shared_homes().values() for d in ds) == ["design-a", "design-b", "design-c"])
results = {}


def timed(name, member, design, size):
    t = time.monotonic()
    build(member, design, cube(name, size))
    results[design] = (t, time.monotonic())


ta = threading.Thread(target=timed, args=("A", m_a, "design-a", 10))
tb = threading.Thread(target=timed, args=("B", m_b, "design-b", 20))
ta.start(), tb.start(), ta.join(), tb.join()
check("each design's work is its own in its own kernel",
      names(state_of(m_a, "design-a")) == ["A"] and names(state_of(m_b, "design-b")) == ["B"])
shared = m_c
build(shared, "design-c", cube("C", 5))
check("a design sharing a kernel does not see or disturb the other's part",
      names(state_of(shared, "design-c")) == ["C"]
      and names(state_of(m_a, "design-a")) == ["A"])
check("`home` leaves the pool's fork machinery alone (no member was ever free)", hp._free == [])
check("the MCP server's pool is bigger than a fork tree's, and the env var moves it",
      kernel_pool.SERVER_SIZE > kernel_pool.DEFAULT_SIZE and kernel_pool.server_pool_size() >= 1)
hp.shutdown()

# ═════════════════════════════════════════════════════════════════════════════
section("Shutdown leaves no kernel process behind")

pids = pool.pids() + p3.pids()
check("there were members to shut down", len(pids) >= 3 and all(alive(p) for p in pids),
      pids)
pool.shutdown()
p3.shutdown()
time.sleep(0.5)
check("every pool process is gone", not any(alive(p) for p in pids),
      [p for p in pids if alive(p)])
check("the source kernel is still running", K.running())
try:
    pool.fork("orig")
    refused = False
except kernel_client.KernelError:
    refused = True
check("a shut-down pool refuses a fork", refused)
for started in (True, False):
    sp = kernel_pool.KernelPool(size=2, root=TMP / f"spare-{started}")
    sp.keep_spare = True
    sp.home("one")                       # starts a spare in the background
    until = time.monotonic() + 60
    while started and sp._spare is None and time.monotonic() < until:
        time.sleep(0.05)
    while not started and (sp._spare_member is None or sp._spare_member.pid() is None) \
            and sp._spare is None and time.monotonic() < until:
        time.sleep(0.002)
    spare = sp._spare or sp._spare_member
    pid = spare.pid()
    sp.shutdown()
    check(f"a spare that {'is ready' if started else 'is still starting'} is stopped with the pool "
          f"(Windows keeps the folder of one left running)", pid and not alive(pid), pid)
check("shutting down twice is harmless", pool.shutdown() is None)
check("the shared kernel was never made", kernel_client._shared is None)

raise SystemExit(report(min_checks=59))
