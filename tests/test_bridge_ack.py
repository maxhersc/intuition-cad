"""A bridge timeout says which fault it was.

Eight of the twenty logged runs that ended `failed (PipelineError)` ended on
"Timed out after 90s waiting for Fusion to respond", and two different faults
end there: the add-in never picked the request up (stopped, or watching a
different checkout — 20260918_094710 was diagnosed only by reading the add-in's
own log), or Fusion took it and is busy, throttled or stuck behind a dialog.
The add-in now writes `fusion_ack.json` when it picks a request up and again
when Fusion's main thread starts it, and `llm._wait_for_response` reads that
receipt on a timeout.

The add-in cannot be imported outside Fusion, so its half is exec'd out of the
source against fakes, the way test_addin_helpers does — and EXECUTED, not
grepped: the watcher loop and the event handler really run, and the checks
read what was on disk at the moment each one handed the request on.

Three things are load-bearing:

  * NO RECEIPT AT ALL IS "CANNOT TELL", never "was not picked up". An add-in
    too old to write one must leave today's message exactly as it was — this
    is an enhancement, never a dependency.
  * The receipt is keyed on the REQUEST ID. A receipt for an earlier request
    is evidence the add-in did not see this one, not that it did.
  * The receipt is written BEFORE the request is handed on, in both places, so
    a Fusion that freezes the instant it gets the request still leaves one.
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

from _harness import ROOT, check, report, section

import llm

ADDIN = (ROOT / "fusion_addin" / "ai_CAD_action_runner"
         / "ai_CAD_action_runner.py")
SRC = ADDIN.read_text()
TREE = ast.parse(SRC)


def source_of(name: str) -> str:
    """The exact source of a top-level function or class in the add-in."""
    for node in TREE.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == name:
            return ast.get_source_segment(SRC, node)
    raise AssertionError(f"could not find {name!r} in the add-in source")


def assigned(name: str) -> str:
    """The source of a top-level `NAME = ...` assignment."""
    for node in TREE.body:
        if (isinstance(node, ast.Assign)
                and any(getattr(t, "id", None) == name for t in node.targets)):
            return ast.get_source_segment(SRC, node.value)
    raise AssertionError(f"could not find {name} = ... in the add-in source")


def addin_namespace(project_root: str) -> dict:
    """write_ack and the two I/O helpers it rests on, over a temp checkout."""
    logged: list[str] = []
    ns = {"os": os, "json": json, "time": time,
          "PROJECT_ROOT": project_root, "log": logged.append, "_logged": logged}
    exec(source_of("write_json_atomic"), ns)
    exec(source_of("read_json_safe"), ns)
    ns["ACK_PATH"] = eval(assigned("ACK_PATH"), ns)
    ns["ACK_TMP_PATH"] = eval(assigned("ACK_TMP_PATH"), ns)
    exec(source_of("write_ack"), ns)
    return ns


def read(path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ═══════════════════════════════════════════════════════════════════════════
section("the two sides agree on the file, and it is not committed")
check("the add-in and llm.py name the same file",
      Path(eval(assigned("ACK_PATH"), {"os": os, "PROJECT_ROOT": "/x"})).name
      == llm.ACK_PATH.name == "fusion_ack.json", llm.ACK_PATH.name)
gitignore = (ROOT / ".gitignore").read_text().splitlines()
check("fusion_ack.json is gitignored beside the request and response",
      "fusion_ack.json" in gitignore and "fusion_request.json" in gitignore,
      [g for g in gitignore if g.startswith("fusion_")])
check("...and so is its temp file", "fusion_ack.json.tmp" in gitignore)
check("the timeout stays 90 s — a longer wait only makes a stuck run die later",
      llm.RESPONSE_TIMEOUT_SECONDS == 90, llm.RESPONSE_TIMEOUT_SECONDS)


# ═══════════════════════════════════════════════════════════════════════════
section("write_ack: a receipt per request, carried from pickup to start")
root = tempfile.mkdtemp(prefix="ack-root-")
ns = addin_namespace(root)
ack_path = Path(ns["ACK_PATH"])
check("the receipt lives in the checkout the add-in watches",
      ack_path.parent == Path(root), ack_path)

before = time.time()
ns["write_ack"]("req-1", "picked_up")
first = read(ack_path) or {}
check("it names the request", first.get("request_id") == "req-1", first)
check("and the stage", first.get("stage") == "picked_up", first)
check("and when it was picked up",
      isinstance(first.get("picked_up_at"), float)
      and before <= first["picked_up_at"] <= time.time() + 1, first)
check("and the process that holds it", first.get("pid") == os.getpid(), first)
check("and the checkout it watches", first.get("project_root") == root, first)
check("a picked-up receipt has not started", "started_at" not in first, first)
check("atomically — no temp file is left behind",
      not Path(ns["ACK_TMP_PATH"]).exists())

time.sleep(0.02)
ns["write_ack"]("req-1", "started")
second = read(ack_path) or {}
check("starting the same request moves its stage", second.get("stage") == "started",
      second)
check("...keeps the time it was FIRST picked up",
      second.get("picked_up_at") == first.get("picked_up_at"), second)
check("...and adds when it started",
      isinstance(second.get("started_at"), float)
      and second["started_at"] > second["picked_up_at"], second)

ns["write_ack"]("req-2", "picked_up")
third = read(ack_path) or {}
check("a new request gets its own pickup time, not the last one's",
      third.get("request_id") == "req-2"
      and third.get("picked_up_at") != first.get("picked_up_at")
      and "started_at" not in third, third)

broken = addin_namespace(os.path.join(root, "no", "such", "dir"))
try:
    broken["write_ack"]("req-3", "picked_up")
    raised = None
except Exception as exc:          # noqa: BLE001 — the result under test
    raised = exc
check("a receipt that cannot be written never fails the request",
      raised is None, repr(raised))
check("...and it is logged instead",
      any("ack: could not write" in m for m in broken["_logged"]),
      broken["_logged"])


# ═══════════════════════════════════════════════════════════════════════════
section("the watcher writes the receipt BEFORE it hands the request on")
wroot = tempfile.mkdtemp(prefix="ack-watch-")
wns = addin_namespace(wroot)
wns.update({
    "threading": threading,
    "POLL_SECONDS": 0.0,
    "REQUEST_PATH": os.path.join(wroot, "fusion_request.json"),
    "REQUEST_TMP_PATH": os.path.join(wroot, "fusion_request.json.tmp"),
    "ACTIONS_PATH": os.path.join(wroot, "latest_actions.json"),
    "ACTIONS_TMP_PATH": os.path.join(wroot, "latest_actions.json.tmp"),
    "EVENT_REQUEST": "req", "EVENT_ACTIONS": "act",
    "_last_seen_request_id": None, "_last_actions_mtime": None,
    "_pending_request": None, "_pending_request_lock": threading.Lock(),
})
exec(source_of("watcher"), wns)
Path(wns["REQUEST_PATH"]).write_text(json.dumps({"request_id": "w-1",
                                                 "type": "get_state"}))
fired: list = []


class _Stop:
    """Lets the loop run twice: once to pick the request up, once to see it again."""
    def __init__(self):
        self.turns = 0

    def is_set(self):
        self.turns += 1
        return self.turns > 2

    def wait(self, _s):
        pass


wns["stop_event"] = _Stop()
wns["app"] = types.SimpleNamespace(
    fireCustomEvent=lambda ev, _a: fired.append(
        (ev, read(wns["ACK_PATH"]))))
wns["watcher"]()
check("the watcher handed the request on exactly once",
      [f[0] for f in fired] == ["req"], fired)
check("...and the receipt was on disk when it did",
      bool(fired) and (fired[0][1] or {}).get("request_id") == "w-1"
      and fired[0][1].get("stage") == "picked_up", fired)


# ═══════════════════════════════════════════════════════════════════════════
section("the handler marks it started BEFORE it does any work")
hns = addin_namespace(wroot)
events: list = []
hns.update({
    "adsk": types.SimpleNamespace(
        core=types.SimpleNamespace(CustomEventHandler=object),
        fusion=types.SimpleNamespace(
            Design=types.SimpleNamespace(cast=lambda _p: None))),
    "traceback": types.SimpleNamespace(format_exc=lambda: ""),
    "_pending_request": {"request_id": "w-1", "type": "get_state"},
    "_pending_request_lock": threading.Lock(),
    "app": types.SimpleNamespace(activeProduct=None),
    "begin_full_speed": lambda _r: events.append(("begin", read(hns["ACK_PATH"]))),
    "end_full_speed": lambda _a: events.append(("end", None)),
    "write_response": lambda *a, **k: events.append(("response", a[:2])),
})
exec(source_of("HandleRequestEventHandler"), hns)
hns["HandleRequestEventHandler"]().notify(None)
started = next((e[1] for e in events if e[0] == "begin"), None) or {}
check("the receipt said started before the work began",
      started.get("request_id") == "w-1" and started.get("stage") == "started",
      events)
check("...keeping the pickup time the watcher wrote",
      started.get("picked_up_at") == (fired[0][1] or {}).get("picked_up_at"),
      (started, fired))
check("and the request was still answered", ("response", ("w-1", "failure"))
      in events, events)

startup = source_of("run")
check("a request found at startup is receipted too",
      'write_ack(existing["request_id"], "picked_up")' in startup)
check("...before its event is fired",
      startup.find('write_ack(existing["request_id"]')
      < startup.find("app.fireCustomEvent(EVENT_REQUEST", startup.find(
          'write_ack(existing["request_id"]')))


# ═══════════════════════════════════════════════════════════════════════════
section("llm reads the receipt on a timeout and says which fault it was")
bridge = Path(tempfile.mkdtemp(prefix="ack-bridge-"))
_saved = (llm.RESPONSE_TIMEOUT_SECONDS, llm.RESPONSE_PATH, llm.ACK_PATH,
          llm._installed_addin_targets)
llm.RESPONSE_TIMEOUT_SECONDS = 0
llm.RESPONSE_PATH = bridge / "fusion_response.json"
llm.ACK_PATH = bridge / "fusion_ack.json"
_installed: list[str] = []
llm._installed_addin_targets = lambda: list(_installed)


def timeout_for(request_id: str, ack=None, raw: str | None = None) -> str:
    if raw is not None:
        llm.ACK_PATH.write_text(raw, encoding="utf-8")
    elif ack is None:
        llm.ACK_PATH.unlink(missing_ok=True)
    else:
        llm.ACK_PATH.write_text(json.dumps(ack), encoding="utf-8")
    try:
        llm._wait_for_response(request_id)
    except llm.PipelineError as exc:
        return str(exc)
    return ""


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


try:
    legacy = timeout_for("r-now")
    check("NO receipt at all: today's message, unchanged",
          "Either the Athena Action Runner add-in is not running" in legacy
          and "Bring Fusion to the front to see which." in legacy, legacy)
    check("...and it claims neither fault", "never picked" not in legacy
          and "picked this request up" not in legacy, legacy)
    check("a corrupt receipt reads as no receipt",
          timeout_for("r-now", raw="{not json") == legacy)
    check("so does one with no request id",
          timeout_for("r-now", ack={"stage": "picked_up"}) == legacy)

    now = time.time()
    root_s = str(bridge.resolve())
    stale = {"request_id": "r-old", "stage": "started", "picked_up_at": now - 600,
             "pid": os.getpid(), "project_root": root_s}
    never = timeout_for("r-now", ack=stale)
    check("a receipt for ANOTHER request: this one was never picked up",
          "never picked this request up" in never, never)
    check("...names both causes", "is stopped" in never
          and "different checkout" in never, never)
    check("...names this checkout", root_s in never, never)
    check("...says what to do", "Stop and Run it in Fusion" in never, never)
    check("...and never says Fusion is busy with it", "busy" not in never, never)
    check("...says when it last picked one up", "10 min ago" in never, never)
    check("a live Fusion process is not reported as gone",
          "no longer running" not in never, never)
    check("...and a checkout matching this one is not named as another",
          "Its last receipt here named" not in never
          and "installed add-in points at" not in never, never)

    gone = timeout_for("r-now", ack=dict(stale, pid=dead_pid()))
    check("a receipt from a Fusion process that has exited says so",
          "no longer running" in gone, gone)

    _installed[:] = ["/Users/someone/other-checkout", root_s]
    moved = timeout_for("r-now", ack=stale)
    check("the installed add-in pointing elsewhere is named",
          "points at: /Users/someone/other-checkout" in moved, moved)
    check("...and this checkout is not listed as elsewhere",
          f"points at: /Users/someone/other-checkout, {root_s}" not in moved, moved)
    _installed[:] = []

    elsewhere = timeout_for("r-now", ack=dict(stale, project_root="/somewhere/else"))
    check("a receipt naming another root is reported",
          "Its last receipt here named /somewhere/else" in elsewhere, elsewhere)

    queued = timeout_for("r-now", ack={"request_id": "r-now", "stage": "picked_up",
                                       "picked_up_at": now - 42, "pid": os.getpid(),
                                       "project_root": root_s})
    check("a receipt for THIS request, not started: the main thread is held",
          "main thread never started it" in queued, queued)
    check("...says how long ago it was picked up", "42s ago" in queued
          or "43s ago" in queued, queued)
    check("...and never says the add-in missed it", "never picked" not in queued,
          queued)

    busy = timeout_for("r-now", ack={"request_id": "r-now", "stage": "started",
                                     "picked_up_at": now - 30, "started_at": now - 29,
                                     "pid": os.getpid(), "project_root": root_s})
    check("started: Fusion has it and has not finished",
          "Fusion started running it, but has not finished" in busy, busy)
    check("...names the causes that fit", "throttled" in busy and "dialog" in busy,
          busy)
    check("...says what to do", "Bring Fusion to the front" in busy, busy)
    check("...and never tells the user to restart a working add-in",
          "Stop and Run" not in busy and "never picked" not in busy, busy)

    # The strongest contract: what the add-in's own writer produces, llm reads.
    rt = addin_namespace(str(bridge))
    rt["write_ack"]("r-rt", "picked_up")
    round_trip = timeout_for("r-rt", raw=llm.ACK_PATH.read_text())
    check("a receipt written by the add-in's own write_ack is understood",
          "main thread never started it" in round_trip, round_trip)
    rt["write_ack"]("r-rt", "started")
    round_trip = timeout_for("r-rt", raw=llm.ACK_PATH.read_text())
    check("...in both stages", "Fusion started running it" in round_trip,
          round_trip)
    round_trip = timeout_for("r-other", raw=llm.ACK_PATH.read_text())
    check("...and its receipt for one request says nothing about another",
          "never picked this request up" in round_trip, round_trip)
finally:
    (llm.RESPONSE_TIMEOUT_SECONDS, llm.RESPONSE_PATH, llm.ACK_PATH,
     llm._installed_addin_targets) = _saved


section("_pid_alive only answers what it can ask safely")
check("this process is alive", llm._pid_alive(os.getpid()) is True)
check("an exited one is not", llm._pid_alive(dead_pid()) is False)
check("no pid, a bool or a non-positive one: cannot tell",
      llm._pid_alive(None) is None and llm._pid_alive(True) is None
      and llm._pid_alive(0) is None and llm._pid_alive(-5) is None)

# A MACRO IS LONG BY CONSTRUCTION. A train of six double gears took 103.9 s
# in one request on 2705.1.15 and 20260924_133808's builder died on the 90 s
# wait while Fusion was still building it. The wait grows with the pieces the
# script announces, and an ordinary script keeps exactly the old ceiling.
import fusion_actions  # noqa: E402
_six = fusion_actions.render(fusion_actions.get("gear_train"), {
    "teeth": "40/15,40/15,40/15,40/15,40/15,40/15", "module_mm": 2,
    "thickness_mm": 5, "angles_deg": "0,90,180,90,0"})
check("an ordinary script waits exactly RESPONSE_TIMEOUT_SECONDS",
      llm.response_timeout("print(1)") == llm.RESPONSE_TIMEOUT_SECONDS
      and llm.response_timeout(None) == llm.RESPONSE_TIMEOUT_SECONDS)
check("a six-double train waits well past its measured 103.9 s",
      llm.response_timeout(_six) > 2 * 103.9, llm.response_timeout(_six))
check("  ...by MACRO_PIECE_SECONDS for each piece it announces",
      llm.response_timeout(_six) == llm.RESPONSE_TIMEOUT_SECONDS
      + llm.MACRO_PIECE_SECONDS * _six.count("print('── "))
# DRIVEN, not grepped: the real send, with the wait replaced by a recorder.
_seen = []
_orig_wait, _orig_req = llm._wait_for_response, llm.REQUEST_PATH
llm.REQUEST_PATH = __import__("pathlib").Path(tempfile.mkdtemp()) / "req.json"
llm._wait_for_response = lambda rid, timeout=None: _seen.append(timeout) or {}
try:
    llm.run_script_in_fusion(_six)
    llm.run_script_in_fusion("print(1)")
finally:
    llm._wait_for_response, llm.REQUEST_PATH = _orig_wait, _orig_req
check("  ...and the request actually waits that long",
      _seen == [llm.response_timeout(_six), llm.RESPONSE_TIMEOUT_SECONDS], _seen)

raise SystemExit(report(min_checks=56))
