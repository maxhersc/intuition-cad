"""The add-in's begin_full_speed() / end_full_speed(), without Fusion.

With its window on another Space, Fusion runs at scheduling priority 4 and
every operation costs about six times the CPU. Measured on Fusion 2704.1.53:
the same 812-edge fillet script took 87.2 s and 91.0 s throttled, 14.1 s
unthrottled, and 14.2 s throttled but holding an NSProcessInfo activity. That
is what ended two of the last three live runs on the 90 s bridge timeout. The
add-in now holds an activity for the length of every request.

What can be checked here, and is:

  * off macOS it does nothing and says nothing;
  * a runtime that cannot be reached costs one log line, once, and never a
    request, because the add-in must keep working without it;
  * the activity it begins is retained, and the one it ends is that same
    activity, released;
  * on a Mac, the SHIPPED ctypes calls really do create an activity: this
    process holds one while begun, visible in `pmset -g assertions`, and it is
    gone after it is ended. That is the same code Fusion runs, against the real
    Objective-C runtime;
  * the request handler releases the activity in a `finally`, so a request
    that raises cannot leave Fusion pinned at full speed.
"""

import ast
import io
import os
import re
import subprocess
import sys
import types

from _harness import ROOT, check, report, section

SRC = (ROOT / "fusion_addin" / "ai_CAD_action_runner"
       / "ai_CAD_action_runner.py").read_text()

BLOCK = re.search(r"(FULL_SPEED_OPTIONS = .*?)(?=\n# ═+\n# New-protocol Custom Event Handler)",
                  SRC, re.S).group(1)


def load(platform="darwin"):
    """A fresh copy of the helpers, logging into a list."""
    lines = []
    ns = {"sys": types.SimpleNamespace(platform=platform),
          "log": lines.append}
    exec(BLOCK, ns)
    return ns, lines


section("the options are the pair that was measured")
ns, _ = load()
check("NSActivityUserInitiated is set", ns["FULL_SPEED_OPTIONS"] & 0x00FFFFFF == 0x00FFFFFF)
check("NSActivityLatencyCritical is set",
      ns["FULL_SPEED_OPTIONS"] & 0xFF00000000 == 0xFF00000000)

section("off macOS: nothing to hold, nothing said")
ns, lines = load("win32")
check("begin returns None", ns["begin_full_speed"]("x") is None)
ns["end_full_speed"](None)
check("end(None) is a no-op", True)
check("no log line on a platform that simply has no App Nap", lines == [])

section("an unreachable runtime is one log line, once, and never a failure")
ns, lines = load("darwin")
# Imported for real first, so the restore below puts back the real modules
# rather than None, which Python reads as "this import is forbidden".
import ctypes.util  # noqa: E402,F401
real_ctypes = sys.modules["ctypes"]
real_util = sys.modules["ctypes.util"]
broken = types.ModuleType("ctypes")


class _Loader:
    @staticmethod
    def LoadLibrary(path):
        raise OSError("no such library")


broken.cdll = _Loader()
broken_util = types.ModuleType("ctypes.util")
broken_util.find_library = lambda name: None
broken.util = broken_util
sys.modules["ctypes"], sys.modules["ctypes.util"] = broken, broken_util
try:
    first = ns["begin_full_speed"]("x")
    second = ns["begin_full_speed"]("x")
finally:
    sys.modules["ctypes"], sys.modules["ctypes.util"] = real_ctypes, real_util
check("begin returns None when the runtime cannot be loaded", first is None and second is None)
check("exactly one log line for it", len(lines) == 1, lines)
check("the line says requests may run throttled",
      bool(lines) and "throttled" in lines[0], lines)

section("the token: retained when begun, the same one ended and released")
ns, lines = load("darwin")
calls = []
ns["_objc"] = {
    "sel": lambda name: name,
    "pinfo": "PINFO",
    "nsstring": "NSString",
    "string": lambda cls, sel, text: calls.append(("string", text)) or "REASON",
    "begin": lambda p, sel, opts, reason: calls.append(("begin", p, opts, reason)) or 0xBEEF,
    "retain": lambda tok, sel: calls.append((sel.decode(), tok)) or tok,
    "end": lambda p, sel, tok: calls.append((sel.decode(), p, tok)),
    "release": lambda tok, sel: calls.append((sel.decode(), tok)),
}
tok = ns["begin_full_speed"]("Athena is running a request")
check("begin returns the activity", tok == 0xBEEF)
check("the reason reaches the activity",
      ("string", b"Athena is running a request") in calls
      and ("begin", "PINFO", ns["FULL_SPEED_OPTIONS"], "REASON") in calls, calls)
check("it is retained, or the main loop's pool frees it mid-request",
      ("retain", 0xBEEF) in calls, calls)
calls.clear()
ns["end_full_speed"](tok)
check("end ends THAT activity and releases it",
      calls == [("endActivity:", "PINFO", 0xBEEF), ("release", 0xBEEF)], calls)

ns["_objc"]["begin"] = lambda *a: 0
calls.clear()
check("a nil activity is None, and nothing is retained",
      ns["begin_full_speed"]("x") is None and not any(c[0] == "retain" for c in calls))


def boom(*a):
    raise OSError("objc exploded")


ns["_objc"]["begin"] = boom
lines.clear()
check("a raising begin returns None instead of taking the request down",
      ns["begin_full_speed"]("x") is None)
check("...and says so", len(lines) == 1 and "beginActivity" in lines[0], lines)
ns["_objc"]["end"] = boom
lines.clear()
ns["end_full_speed"](0xBEEF)
check("a raising end never raises either", len(lines) == 1 and "endActivity" in lines[0], lines)

section("on a Mac, the shipped ctypes calls create a real activity")
if sys.platform == "darwin" and os.path.exists("/usr/bin/pmset"):
    ns, lines = load("darwin")
    reason = f"athena full-speed test {os.getpid()}"

    def held():
        out = subprocess.run(["pmset", "-g", "assertions"], capture_output=True,
                             text=True).stdout
        return reason in out

    before = held()
    tok = ns["begin_full_speed"](reason)
    during = held()
    ns["end_full_speed"](tok)
    after = held()
    check("the runtime resolves with nothing logged", ns["_objc"] and lines == [], lines)
    check("begin returns a real activity", bool(tok))
    check("this process holds it while begun (pmset lists it)", not before and during,
          f"before={before} during={during}")
    check("and does not once it is ended", not after)
else:
    print("  (skipped: not macOS)")

section("the request handler releases the activity whatever happens")
tree = ast.parse(SRC)
notify = next(n for n in ast.walk(tree)
              if isinstance(n, ast.ClassDef) and n.name == "HandleRequestEventHandler")
notify = next(n for n in notify.body if isinstance(n, ast.FunctionDef) and n.name == "notify")


def calls_to(node, name):
    return [c for c in ast.walk(node) if isinstance(c, ast.Call)
            and isinstance(c.func, ast.Name) and c.func.id == name]


tries = [s for s in notify.body if isinstance(s, ast.Try)]
check("notify has one try around the request", len(tries) == 1)
begin_at = [i for i, s in enumerate(notify.body) if calls_to(s, "begin_full_speed")]
try_at = [i for i, s in enumerate(notify.body) if isinstance(s, ast.Try)]
check("begin_full_speed is called before that try, not inside it",
      begin_at and try_at and begin_at[0] < try_at[0], (begin_at, try_at))
check("end_full_speed is in its finally",
      bool(tries) and any(calls_to(s, "end_full_speed") for s in tries[0].finalbody))
check("and nowhere else, so it is released exactly once",
      len(calls_to(notify, "end_full_speed")) == 1)
early = [s for s in notify.body[:begin_at[0] if begin_at else 0] if isinstance(s, ast.If)]
check("the no-request early return comes BEFORE begin, so nothing is held for it",
      any(isinstance(b, ast.Return) for s in early for b in s.body))


# ═══════════════════════════════════════════════════════════════════════════
# A modal dialog nobody can see
# ═══════════════════════════════════════════════════════════════════════════
#
# `ui.messageBox` stops Fusion's main thread until somebody clicks it, and
# during a run nobody is looking at Fusion. 63 calls in the logged scripts,
# almost all `except: ui.messageBox(traceback.format_exc())` from Fusion's own
# sample template. The add-in replaces the class attribute for the length of
# each script, so the message lands in stdout instead.

GUARD = re.search(r"(MESSAGE_BOX_NOTE = .*?)(?=\ndef execute_user_script)", SRC, re.S).group(1)


class ModalUI:
    """Stands in for adsk.core.UserInterface. Its messageBox is the real one:
    reaching it in a test is reaching a dialog that would block Fusion."""

    reached = []

    def messageBox(self, text, *args):
        ModalUI.reached.append(text)
        return "REAL"


REAL_BOX = ModalUI.__dict__["messageBox"]


def guard_ns(core):
    lines = []
    ns = {"adsk": types.SimpleNamespace(core=core), "log": lines.append}
    exec(GUARD, ns)
    return ns, lines


section("messageBox prints instead of blocking, for one script")
core = types.SimpleNamespace(UserInterface=ModalUI,
                             DialogResults=types.SimpleNamespace(DialogOK=7))
ns, lines = guard_ns(core)
out = io.StringIO()
saved = ns["_suppress_message_box"](out)
result = ModalUI().messageBox("Failed in step 8:\nTraceback ...", "Error")
check("the real dialog is never reached", ModalUI.reached == [], ModalUI.reached)
check("the call returns at once, with OK", result == 7, result)
check("the message lands in the script's stdout",
      "Failed in step 8" in out.getvalue(), out.getvalue())
check("marked as a dialog that was not shown", ns["MESSAGE_BOX_NOTE"] in out.getvalue())
check("every instance sees it, however the script reached `ui`",
      ModalUI().messageBox.__func__ is ModalUI.__dict__["messageBox"]
      and ModalUI.__dict__["messageBox"] is not REAL_BOX)
ns["_restore_message_box"](saved)
check("restored afterwards: the next thing in Fusion gets the real one",
      ModalUI.__dict__["messageBox"] is REAL_BOX)
check("nothing logged on the ordinary path", lines == [], lines)


class NoBox:
    pass


ns, lines = guard_ns(types.SimpleNamespace(UserInterface=NoBox))
check("a build with no messageBox: nothing replaced, nothing said",
      ns["_suppress_message_box"](io.StringIO()) is None and lines == []
      and "messageBox" not in NoBox.__dict__)
ns["_restore_message_box"](None)
ns, lines = guard_ns(types.SimpleNamespace())
check("no UserInterface at all: None, and one log line rather than an exception",
      ns["_suppress_message_box"](io.StringIO()) is None and len(lines) == 1, lines)
ns, _ = guard_ns(types.SimpleNamespace(UserInterface=ModalUI))
saved = ns["_suppress_message_box"](io.StringIO())
check("with no DialogResults the answer is still OK (0)", ModalUI().messageBox("x") == 0)
ns["_restore_message_box"](saved)

section("execute_user_script restores it whatever the script does")
run = next(n for n in ast.walk(tree)
           if isinstance(n, ast.FunctionDef) and n.name == "execute_user_script")
top = run.body
guard_at = [i for i, s in enumerate(top) if calls_to(s, "_suppress_message_box")]
script_try = [i for i, s in enumerate(top) if isinstance(s, ast.Try)
              and any(isinstance(c.func, ast.Name) and c.func.id == "exec"
                      for c in ast.walk(s) if isinstance(c, ast.Call))]
check("installed before the try that runs the script",
      guard_at and script_try and guard_at[0] < script_try[0], (guard_at, script_try))
check("restored in that try's finally, so a raising script cannot leave it patched",
      bool(script_try) and any(calls_to(s, "_restore_message_box")
                               for s in top[script_try[0]].finalbody))


# ═══════════════════════════════════════════════════════════════════════════
# When the bridge does fail, the script that ended the run is on record
# ═══════════════════════════════════════════════════════════════════════════
#
# Every step is logged after its response arrives, so the one script that got
# no response was the one the run log never kept. Both runs that died on the
# bridge timeout on 2026-09-10 had to be reconstructed from terminal
# scrollback. Driven through the REAL run_builder, because a check on a helper
# passes with the call site deleted. The materials builder is the one that still
# sends hand-written scripts; geometryAgent builds only with catalog actions.

import json  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import llm  # noqa: E402
import pipeline  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

_STATE = {"design_name": "T", "bodies": [], "sketches": [],
          "parameters": [], "timeline": []}
_SENT = "print('the fillet that never came back')"
_logged = []


def _vision(prompt, image_path=None, text_model=None):
    return json.dumps({"thought": "fillet every edge", "tool": "run_script",
                       "script": _SENT})


def drive(exc):
    """Run a builder whose first script meets *exc* at the bridge."""
    _logged.clear()

    def bridge(script):
        raise exc

    saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
             pipeline.get_fusion_state)
    pipeline.call_vision_model = _vision
    pipeline.run_script_in_fusion = bridge
    pipeline.get_fusion_state = lambda: {"state": _STATE, "render_updated": False}
    try:
        ctx = pipeline.PipelineContext(brief="a box")
        ctx.requirements = {"part": "box", "process": "3d_print"}
        ctx.plan = {"parameters": [], "steps": ["1. box", "2. fillet it"],
                    "design_intent": {"archetype": "Box"}}
        ctx.refresh_state()
        pipeline.run_builder("scriptBuilderAgent", ctx, "materials", None,
                             lambda *a, **k: _logged.append(a), max_steps=2)
    except BaseException as raised:        # noqa: BLE001 — the result under test
        return raised
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state) = saved
    return None


section("a bridge failure: logged first, then raised")
raised = drive(llm.PipelineError("Timed out after 90s waiting for Fusion to respond."))
bridge_rows = [a for a in _logged if a[2].get("status") == "bridge_error"]
check("the bridge error still ends the build", isinstance(raised, llm.PipelineError),
      repr(raised))
check("...and the step is logged before it does", len(bridge_rows) == 1, _logged)
check("with the script Fusion never answered",
      bool(bridge_rows) and bridge_rows[0][2].get("script") == _SENT)
check("with the error that ended the run",
      bool(bridge_rows) and "Timed out" in bridge_rows[0][2].get("error", ""))
check("under the agent that sent it, with its decision",
      bool(bridge_rows) and bridge_rows[0][0] == "scriptBuilderAgent"
      and bridge_rows[0][1].get("script") == _SENT)

section("a Stop is not a bridge failure")
raised = drive(llm.PipelineCancelled("Stopped by user."))
check("it passes straight through", isinstance(raised, llm.PipelineCancelled), repr(raised))
check("and nothing is recorded as a bridge error",
      not any(a[2].get("status") == "bridge_error" for a in _logged), _logged)

section("the timeout message names the busy case, not only a missing add-in")
# With no receipt from the add-in at all, which is what an add-in too old to
# write one leaves behind. ACK_PATH is pointed at an empty directory too: on a
# machine whose add-in watches this checkout, the real one exists.
_saved_timeout, _saved_path = llm.RESPONSE_TIMEOUT_SECONDS, llm.RESPONSE_PATH
_saved_ack = llm.ACK_PATH
llm.RESPONSE_TIMEOUT_SECONDS = 0
_empty = Path(tempfile.mkdtemp())
llm.RESPONSE_PATH = _empty / "no_response.json"
llm.ACK_PATH = _empty / "no_ack.json"
try:
    llm._wait_for_response("never-answered")
    message = ""
except llm.PipelineError as exc:
    message = str(exc)
finally:
    llm.RESPONSE_TIMEOUT_SECONDS, llm.RESPONSE_PATH = _saved_timeout, _saved_path
    llm.ACK_PATH = _saved_ack
check("it still says the add-in may not be running", "not running" in message, message)
check("and says Fusion may still be busy with the script", "still busy" in message, message)
check("or waiting on a dialog", "dialog" in message, message)
check("and says how to tell which", "Bring Fusion to the front" in message, message)

raise SystemExit(report(min_checks=46))
