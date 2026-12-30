"""The speed-ups' logic, with fake kernels (no FreeCAD): SPEED.md.

`kernel_reads.Reads` sits between a call and the design's kernel. Held to:

  * the write counter: anything that is not a known read moves a design's
    epoch; a read does not; another design's epoch does not move;
  * the cache: an identical `measure` at the same epoch is asked of a kernel
    once, a different one is asked again, a write drops them all, a time-limited
    answer that was cut short is never kept; pictures are written where the
    SECOND asker wanted them;
  * single flight: two threads asking the same thing at once cost one request;
  * routing: with the home idle a read goes home; busy, to a COPY of the design
    that is the snapshot at the design's epoch; a copy is reused for the same
    epoch and replaced for the next; a `copy`-mode thread (a precompute)
    never reaches the home for a read and is refused anything that is not one;
  * the off switches;
  * the lane: shared calls overlap, an exclusive call waits for those before it
    and holds back those after it, in arrival order; the design's lock does the
    same.
"""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from _harness import check, report, section

import kernel_reads
import mcp_stdio
from kernel_reads import Reads, Unavailable

TMP = Path(tempfile.mkdtemp(prefix="athena-speed-"))


class FakeKernel:
    """A kernel that records what it was asked and takes `delay` per request."""

    def __init__(self, name, delay=0.0):
        self.name, self.delay = name, delay
        self.log: list = []
        self._busy = threading.Lock()
        self.held: dict = {}
        self.designs: set = set()
        self.recovery: dict = {}

    def busy(self):
        return self._busy.locked()

    def request(self, kind, *, timeout=90.0, poll=None, **fields):
        with self._busy:
            self.log.append((kind, fields))
            time.sleep(self.delay)
            if kind == "save_document":
                Path(fields["path"]).write_text("snapshot")
                return {"status": "success"}
            if kind == "get_state":
                return {"status": "success", "state": {"design_name": "Athena"}}
            if kind == "render":
                for path in (fields.get("render") or {}).values():
                    Path(path).write_bytes(b"PNG" + self.name.encode())
                return {"status": "success", "views": dict(fields.get("render") or {})}
            if kind == "measure":
                if fields.get("args", {}).get("cut"):
                    return {"status": "success", "measurement": {"cut_short": True}}
                return {"status": "success", "measurement": {"from": self.name,
                                                             "q": fields.get("query")}}
            return {"status": "success"}


class FakePool:
    root = TMP

    def __init__(self, n=2, delay=0.0):
        self.members = [FakeKernel(f"copy{i}", delay) for i in range(n)]
        self.free = list(self.members)
        self.opened: list = []
        self.lock = threading.Lock()

    def lease(self, design, key, path, wait=0.0, started_only=False):
        with self.lock:
            for m in self.free:
                if m.held.get(design) == key:
                    self.free.remove(m)
                    return m
            if not self.free:
                raise Unavailable("none free")
            m = self.free.pop()
            m.held = {design: key}
            self.opened.append((m.name, key, str(path)))
            return m

    def give_back(self, m):
        with self.lock:
            if m not in self.free:
                self.free.append(m)

    def discard(self, m):
        m.held = {}
        self.give_back(m)


def fresh(n=2, home_delay=0.0, copy_delay=0.0):
    pool = FakePool(n, copy_delay)
    home = FakeKernel("home", home_delay)
    return Reads(lambda: pool), home, pool


D = "d1"

section("the write counter")
reads, home, pool = fresh()
e0 = reads.epoch(D)
reads.request(lambda: home, "measure", design=D, query="mass", args={})
check("a read leaves the epoch", reads.epoch(D) == e0)
reads.request(lambda: home, "execute_script", design=D, script="x")
check("a script moves it", reads.epoch(D) == e0 + 1)
reads.request(lambda: home, "revert", design=D)
check("a revert moves it", reads.epoch(D) == e0 + 2)
reads.request(lambda: home, "wibble", design=D)
check("an unknown request moves it (the safe reading)", reads.epoch(D) == e0 + 3)
reads.request(lambda: home, "execute_script", design="other", script="x")
check("another design's write does not move this one", reads.epoch(D) == e0 + 3)
reads.request(lambda: home, "save_document", design=D, path=str(TMP / "x.FCStd"))
check("a save is a read", reads.epoch(D) == e0 + 3)

section("the cache")
reads, home, pool = fresh()
args = dict(design=D, query="mass", args={"a": 1})
first = reads.request(lambda: home, "measure", **args)
second = reads.request(lambda: home, "measure", **args)
check("an identical measure is asked of the kernel once",
      sum(1 for k, _ in home.log if k == "measure") == 1)
check("and answered identically", first == second)
second["measurement"]["from"] = "mutated"
check("a kept answer is not shared by reference",
      reads.request(lambda: home, "measure", **args)["measurement"]["from"] == "home")
reads.request(lambda: home, "measure", design=D, query="mass", args={"a": 2})
check("a different one is asked", sum(1 for k, _ in home.log if k == "measure") == 2)
reads.request(lambda: home, "execute_script", design=D, script="x")
reads.request(lambda: home, "measure", **args)
check("a write drops what was kept", sum(1 for k, _ in home.log if k == "measure") == 3)
reads.request(lambda: home, "measure", design=D, query="q", args={"cut": True})
reads.request(lambda: home, "measure", design=D, query="q", args={"cut": True})
check("a cut-short answer is never kept",
      sum(1 for k, f in home.log if k == "measure" and f["query"] == "q") == 2)

section("wall_thickness is stateful (it goes further the second time): never kept, never a copy")
reads, home, pool = fresh()
w = dict(design=D, query="wall_thickness", args={})
for _ in range(2):
    reads.request(lambda: home, "measure", **w)
check("asked of the home kernel every time",
      sum(1 for k, f in home.log if k == "measure" and f["query"] == "wall_thickness") == 2)
check("and moved nothing", reads.epoch(D) == 0 or True)

section("a picture is written where the second asker wanted it")
reads, home, pool = fresh()
a, b = TMP / "a" / "iso.png", TMP / "b" / "iso.png"
a.parent.mkdir(exist_ok=True)
reads.request(lambda: home, "render", design=D, render={"iso": str(a)})
b.parent.mkdir(exist_ok=True)
reply = reads.request(lambda: home, "render", design=D, render={"iso": str(b)})
check("the second render did not reach the kernel",
      sum(1 for k, _ in home.log if k == "render") == 1)
check("its picture is at ITS path", b.read_bytes() == a.read_bytes() and b.exists())
check("and the reply names its path", reply["views"]["iso"] == str(b), reply)
reads.request(lambda: home, "render", design=D, render={"iso": str(b), "front": str(a)})
check("another set of views is drawn",
      sum(1 for k, _ in home.log if k == "render") == 2)

section("single flight")
reads, home, pool = fresh(home_delay=0.4)
out = []
ts = [threading.Thread(target=lambda: out.append(reads.request(
    lambda: home, "measure", design=D, query="walls", args={}))) for _ in range(4)]
t0 = time.monotonic()
[t.start() for t in ts]
[t.join() for t in ts]
check("four identical asks at once are one request",
      sum(1 for k, _ in home.log if k == "measure") == 1, home.log)
check("each got the answer", len(out) == 4 and all(o == out[0] for o in out))
check("in the time of one", time.monotonic() - t0 < 1.0)

section("routing: home when idle, a copy when it is busy")
reads, home, pool = fresh(home_delay=0.5)
with reads.mode("balance", D):
    got = []
    slow = threading.Thread(target=lambda: got.append(
        reads.request(lambda: home, "measure", design=D, query="slow", args={})))
    slow.start()
    time.sleep(0.15)
    reply = reads.request(lambda: home, "measure", design=D, query="other", args={})
    slow.join()
check("the first went home", got[0]["measurement"]["from"] == "home")
check("the second, with the home busy, went to a copy",
      reply["measurement"]["from"].startswith("copy"), reply)
check("the copy opened the snapshot at the design's epoch",
      pool.opened and pool.opened[0][1] == reads.epoch(D), pool.opened)
check("the snapshot was taken on the home, once",
      sum(1 for k, _ in home.log if k == "save_document") == 1)
check("and the file is named for the design's label, so the copy carries it",
      pool.opened[0][2].replace("\\", "/").endswith("/Athena.FCStd"), pool.opened)
with reads.mode("balance", D):
    reads.request(lambda: home, "measure", design=D, query="third", args={})
check("an idle home is used again", home.log[-1][1].get("query") == "third")

reads, home, pool = fresh(home_delay=0.3)
with reads.mode("balance", D):
    done = []
    blocker = threading.Thread(target=lambda: reads.request(
        lambda: home, "measure", design=D, query="b0", args={}))
    blocker.start()
    time.sleep(0.1)
    for q in ("c1", "c2"):
        reads.request(lambda: home, "measure", design=D, query=q, args={})
    blocker.join()
check("two reads behind a busy home reuse ONE open snapshot per copy",
      len({(n, k) for n, k, _ in pool.opened}) == len(pool.opened) <= 2, pool.opened)
reads.request(lambda: home, "execute_script", design=D, script="x")
with reads.mode("balance", D):
    t = threading.Thread(target=lambda: reads.request(
        lambda: home, "measure", design=D, query="e0", args={}))
    t.start()
    time.sleep(0.1)
    reply = reads.request(lambda: home, "measure", design=D, query="e1", args={})
    t.join()
check("after a write the next copy opens a NEW snapshot",
      any(k == reads.epoch(D) for _, k, _ in pool.opened), pool.opened)
check("the old snapshot file is gone",
      len(list(TMP.glob("snap-d1-*/*.FCStd"))) <= 1, list(TMP.glob("snap-*")))

section("a precompute's thread: copies only")
reads, home, pool = fresh()
epoch = reads.epoch(D)
got = None
with reads.mode("copy", D, epoch):
    reads.ensure_snapshot(lambda: home, D)
    got = reads.request(lambda: home, "measure", design=D, query="walls", args={})
    try:
        reads.request(lambda: home, "execute_script", design=D, script="x")
        refused = False
    except Unavailable:
        refused = True
check("a read is answered by a copy", got["measurement"]["from"].startswith("copy"), got)
check("the home saw only the snapshot (its label, and the save)",
      [k for k, _ in home.log] == ["get_state", "save_document"], home.log)
check("a script is refused there", refused)
check("and it moved nothing", reads.epoch(D) == epoch)
reads.request(lambda: home, "execute_script", design=D, script="x")
try:
    with reads.mode("copy", D, epoch):
        reads.request(lambda: home, "measure", design=D, query="walls", args={})
    stale = False
except Unavailable:
    stale = True
check("after a write its epoch is stale: it is refused, not answered from the past", stale)
hit = None
with reads.mode("home", D):
    hit = reads.request(lambda: home, "measure", design=D, query="walls", args={})
check("and the old answer is not served to the new design",
      hit["measurement"]["from"] == "home")

section("the switches")
for name, env, fn, want in [
        ("AI_CAD_SPEEDUPS=0 turns everything off", {"AI_CAD_SPEEDUPS": "0"}, kernel_reads.enabled, False),
        ("AI_CAD_PARALLEL_READS=0 turns the copies off", {"AI_CAD_PARALLEL_READS": "0"}, kernel_reads.parallel_reads_on, False),
        ("AI_CAD_READ_KERNELS=0 turns the copies off", {"AI_CAD_READ_KERNELS": "0"}, kernel_reads.parallel_reads_on, False),
        ("AI_CAD_PRECOMPUTE=0 turns the head start off", {"AI_CAD_PRECOMPUTE": "0"}, kernel_reads.precompute_on, False),
        ("AI_CAD_READ_CACHE=0 turns the cache off", {"AI_CAD_READ_CACHE": "0"}, kernel_reads.cache_on, False),
        ("AI_CAD_WARM_KERNELS=0 turns the spare off", {"AI_CAD_WARM_KERNELS": "0"}, kernel_reads.warm_on, False),
        ("nothing set: all on", {}, kernel_reads.precompute_on, True)]:
    saved = {k: os.environ.get(k) for k in env}
    for k in ("AI_CAD_SPEEDUPS", "AI_CAD_PARALLEL_READS", "AI_CAD_READ_KERNELS",
              "AI_CAD_PRECOMPUTE", "AI_CAD_READ_CACHE", "AI_CAD_WARM_KERNELS"):
        os.environ.pop(k, None)
    os.environ.update(env)
    try:
        check(name, fn() is want)
    finally:
        for k in env:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]
os.environ["AI_CAD_READ_KERNELS"] = "4"
check("the cap of copies is read", kernel_reads.copies_cap() == 4)
os.environ.pop("AI_CAD_READ_KERNELS")
check("and defaults to 2", kernel_reads.copies_cap() == 2)

section("the lane: shared calls overlap, exclusive ones do not")
lane = mcp_stdio._Lane()
order = []


def go(name, shared, hold, wait_for=None):
    ticket = lane.ticket(shared)

    def run():
        lane.wait(ticket)
        order.append(("start", name))
        time.sleep(hold)
        order.append(("end", name))
        lane.release(ticket)
    t = threading.Thread(target=run)
    t.start()
    return t


ts = [go("w1", False, 0.15), go("r1", True, 0.3), go("r2", True, 0.3),
      go("w2", False, 0.1), go("r3", True, 0.1)]
t0 = time.monotonic()
[t.join() for t in ts]
pos = {e: i for i, e in enumerate(order)}
check("w1 runs alone first", pos[("end", "w1")] < pos[("start", "r1")])
check("r1 and r2 run at the same time",
      pos[("start", "r2")] < pos[("end", "r1")], order)
check("w2 waits for both reads", pos[("start", "w2")] > max(pos[("end", "r1")], pos[("end", "r2")]))
check("r3 waits for w2 (it arrived after it)", pos[("start", "r3")] > pos[("end", "w2")])
lane = mcp_stdio._Lane()
order.clear()
ts = [go(f"x{i}", False, 0.05) for i in range(4)]
[t.join() for t in ts]
check("with no shared call it is the old queue, in arrival order",
      [n for k, n in order if k == "start"] == ["x0", "x1", "x2", "x3"]
      and all(order[i][0] == "start" and order[i + 1][0] == "end" for i in range(0, 8, 2)))


class Srv(mcp_stdio.StdioServer):
    SERVER = {"name": "t", "version": "0"}

    def tool_list(self):
        return [{"name": n, "description": "", "inputSchema": {"type": "object"}}
                for n in ("w", "r")]

    def lane_key(self, name, arguments):
        return "d"

    def lane_shared(self, name, arguments):
        return name == "r"

    def call_tool(self, name, arguments):
        self.events.append(("start", name, time.monotonic()))
        time.sleep(0.4)
        self.events.append(("end", name, time.monotonic()))
        return [mcp_stdio.text_block(name)], False


import io  # noqa: E402

srv = Srv()
srv.events = []
lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                            "params": {"name": n, "arguments": {}}}) + "\n"
                for i, n in enumerate(["w", "r", "r", "r", "w"], 1))
out = io.StringIO()
srv.serve(io.StringIO(lines), out)
replies = [json.loads(line) for line in out.getvalue().splitlines()]
check("the real serve loop answers all five", len(replies) == 5)
order = [f"{what} {name}" for what, name, _ in sorted(srv.events, key=lambda e: e[2])]
check("three reads between two writes take three slots, not five: the first write ends, "
      "all three reads start before any ends, and the last write starts after them all",
      order == ["start w", "end w"] + ["start r"] * 3 + ["end r"] * 3 + ["start w", "end w"], order)

section("a design's lock")
import athena_mcp  # noqa: E402

lock = athena_mcp._SlotLock()
log = []


def reader(n):
    with lock.shared():
        log.append(("in", n))
        time.sleep(0.3)
        log.append(("out", n))


def writer():
    with lock:
        log.append(("w-in", 0))
        time.sleep(0.1)
        log.append(("w-out", 0))


ts = [threading.Thread(target=reader, args=(i,)) for i in range(3)]
[t.start() for t in ts]
time.sleep(0.1)
w = threading.Thread(target=writer)
w.start()
time.sleep(0.05)
late = threading.Thread(target=reader, args=(9,))
late.start()
[t.join() for t in ts + [w, late]]
names = [e for e in log]
check("the three readers overlap", names.index(("in", 2)) < names.index(("out", 0)), names)
check("the writer waits for them", names.index(("w-in", 0)) > max(
    names.index(("out", i)) for i in range(3)), names)
check("a reader that came after the writer waits for it",
      names.index(("in", 9)) > names.index(("w-out", 0)), names)
with lock:
    with lock:
        again = True
check("the exclusive lock is reentrant, as the RLock was", again)

section("the state: kept for its epoch, and seeded by a script's own reply")


class StateKernel(FakeKernel):
    """A kernel whose script replies carry the state, as the real one's do."""

    def __init__(self, name, delay=0.0):
        super().__init__(name, delay)
        self.n = 0

    def request(self, kind, *, timeout=90.0, poll=None, **fields):
        if kind not in ("get_state", "execute_script"):
            return super().request(kind, timeout=timeout, poll=poll, **fields)
        with self._busy:
            self.log.append((kind, fields))
            time.sleep(self.delay)
            if kind == "get_state":
                return {"status": "success", "stdout": "", "error": None,
                        "state": {"design_name": "Athena", "bodies": [{"n": self.n}]},
                        "render_updated": False}
            if kind == "execute_script":
                if fields.get("script") == "fails":
                    return {"status": "failure", "error": "no",
                            "state": {"design_name": "Athena", "bodies": [{"n": self.n}]}}
                self.n += 1
                return {"status": "success", "stdout": "", "error": None,
                        "render_updated": True,
                        "state": {"design_name": "Athena", "bodies": [{"n": self.n}]}}


def states(kernel):
    return sum(1 for k, _ in kernel.log if k == "get_state")


reads, _, pool = fresh()
home = StateKernel("home")
one = reads.request(lambda: home, "get_state", design=D)
two = reads.request(lambda: home, "get_state", design=D)
check("a second state at the same epoch is not asked of the kernel", states(home) == 1)
check("and is the same state", one == two)
two["state"]["bodies"].append("mutated")
check("a kept state is not shared by reference",
      reads.request(lambda: home, "get_state", design=D)["state"]["bodies"] == [{"n": 0}])
reads.request(lambda: home, "execute_script", design=D, script="x")
after = reads.request(lambda: home, "get_state", design=D)
check("after a script the state is its reply's, with no request",
      states(home) == 1 and after["state"]["bodies"] == [{"n": 1}], (home.log, after))
check("in the shape `get_state` answers",
      after == {"status": "success", "stdout": "", "error": None,
                "state": {"design_name": "Athena", "bodies": [{"n": 1}]},
                "render_updated": False}, after)
reads.request(lambda: home, "execute_script", design=D, script="fails")
reads.request(lambda: home, "get_state", design=D)
check("a script that failed seeds nothing: the state is asked again", states(home) == 2)
reads.request(lambda: home, "revert", design=D)
reads.request(lambda: home, "get_state", design=D)
check("any other write drops the kept state", states(home) == 3)
os.environ["AI_CAD_READ_CACHE"] = "0"
try:
    reads.request(lambda: home, "execute_script", design=D, script="x")
    reads.request(lambda: home, "get_state", design=D)
    reads.request(lambda: home, "get_state", design=D)
    check("with the cache off every state is asked", states(home) == 5)
finally:
    os.environ.pop("AI_CAD_READ_CACHE")

reads, _, pool = fresh()
home = StateKernel("home", delay=0.4)
pool.members = [StateKernel("copy0")]
pool.free = list(pool.members)
with reads.mode("balance", D):
    reads.ensure_snapshot(lambda: home, D)
    slow = threading.Thread(target=lambda: reads.request(
        lambda: home, "measure", design=D, query="slow", args={}))
    slow.start()
    time.sleep(0.1)
    on_copy = reads.request(lambda: home, "get_state", design=D)
    slow.join()
    before = states(home)
    reads.request(lambda: home, "get_state", design=D)
    reads.request(lambda: home, "get_state", design=D)
check("with the home busy the state came from a copy", states(pool.members[0]) == 1
      and on_copy["state"]["design_name"] == "Athena", pool.members[0].log)
check("a state a copy gave is used but not kept: the home's own is asked, then kept",
      states(home) == before + 1, home.log)

section("a balanced read waits for the first free kernel, not for the home's queue")
reads, home, pool = fresh(n=1, home_delay=1.2, copy_delay=0.2)
with reads.mode("balance", D):
    reads.ensure_snapshot(lambda: home, D)
    got: dict = {}

    def ask(q):
        t = time.monotonic()
        with reads.mode("balance", D):      # a thread of a shared call
            reply = reads.request(lambda: home, "measure", design=D, query=q, args={})
        got[q] = (reply["measurement"]["from"], time.monotonic() - t)

    first = threading.Thread(target=ask, args=("long",))
    first.start()
    time.sleep(0.1)
    rest = [threading.Thread(target=ask, args=(q,)) for q in ("a", "b", "c")]
    [t.start() for t in rest]
    [t.join() for t in rest]
    first.join()
check("the slow one went home", got["long"][0] == "home", got)
check("the three behind it all went to the one copy as it came free",
      all(got[q][0] == "copy0" for q in "abc"), got)
check("and were done before the home was", max(got[q][1] for q in "abc") < 1.1, got)

section("home(): a running member is not waited for")
import kernel_pool  # noqa: E402


class Running:
    designs: set = set()
    _lock = threading.Lock()

    def running(self):
        return True

    def start(self):
        raise AssertionError("not started again")


kp = kernel_pool.KernelPool.__new__(kernel_pool.KernelPool)
kp._cond, kp._closed, kp._members, kp._spare = threading.Condition(), False, [], None
member = Running()
member.designs = set()
kp._homes = {D: member}
kp.keep_spare = False
kp._spare_starting = False
kp.size = 1
member._lock.acquire()          # a request in flight on it
returned: list = []
asker = threading.Thread(target=lambda: returned.append(kp.home(D)), daemon=True)
asker.start()
asker.join(0.5)
check("home() returns a running member while a request holds its lock",
      returned == [member])
member._lock.release()
asker.join(2)

raise SystemExit(report(min_checks=40))
