"""`/pause` — hold a run at its next checkpoint, without ending it.

`/stop` already had a cooperative flag (`llm._cancel_flag`) checked at every
loop/stage boundary in `pipeline.py` via `llm.raise_if_cancelled`. `/pause` is
the same idea one notch softer: a second flag, checked at the exact same
checkpoints — `raise_if_cancelled` blocks on it before it ever reaches the
cancel check — rather than a second set of call sites threaded through the
pipeline by hand. That reuse is the whole design, and it is also the thing
most likely to have been reverted at some call site while a unit check on the
helper alone kept passing (CLAUDE.md records this exact miss for the
settled-row chip, `format_history` and the keep-awake release), so this module
drives the REAL checkpoint and the REAL command dispatch, not a description of
either.

Two things are checked end to end rather than only unit-level:

* the pause credits its own wait back to the run's wall-clock budget, through
  the real hook `pipeline._credit_pause` registers with
  `llm.set_pause_credit_hook` — not a stand-in hook — the same trade
  `budget.Spend.paused()` already makes for `ask_user`.
* a worker thread genuinely blocked inside `llm.raise_if_cancelled()` is
  released by `/pause` issued through `tui.Shell._command`, and `/stop`
  issued while paused still ends the run rather than waiting on a resume that
  may never come.
"""

import threading
import time

from _harness import check, report, section

import llm
import pipeline
import tui


def _settle():
    """Leave both flags clear, whatever a failed check above left behind."""
    llm.reset_cancel()


section("the flag: request / resume / pause_requested")
_settle()
check("nothing is paused at rest", llm.pause_requested() is False)
llm.request_pause()
check("request_pause sets it", llm.pause_requested() is True)
llm.resume()
check("resume clears it", llm.pause_requested() is False)

section("raise_if_cancelled blocks on a pause and releases on resume")
_settle()
llm.request_pause()
returned = threading.Event()
errors = []


def _call():
    try:
        llm.raise_if_cancelled()
    except Exception as exc:  # noqa: BLE001 — recorded, not raised, in this thread
        errors.append(exc)
    returned.set()


t = threading.Thread(target=_call, daemon=True)
t.start()
check("it has not returned while paused", not returned.wait(0.3))
llm.resume()
check("...and returns once resumed", returned.wait(2.0))
t.join(2.0)
check("...raising nothing — a resume is not a cancel", errors == [], str(errors))

section("a stop wins over a pause, and does not wait for a resume")
_settle()
llm.request_pause()
returned2 = threading.Event()
errors2 = []


def _call2():
    try:
        llm.raise_if_cancelled()
    except llm.PipelineCancelled as exc:
        errors2.append(exc)
    returned2.set()


t2 = threading.Thread(target=_call2, daemon=True)
t2.start()
check("it is holding on the pause", not returned2.wait(0.3))
llm.request_cancel()
check("/stop ends it without anyone resuming first", returned2.wait(2.0))
t2.join(2.0)
check("...and it is PipelineCancelled, same as an unpaused stop",
      len(errors2) == 1 and isinstance(errors2[0], llm.PipelineCancelled),
      str(errors2))
_settle()

section("reset_cancel clears a leftover pause before a new run")
llm.request_pause()
llm.reset_cancel()
check("a hold from the run before this one does not carry into the next",
      llm.pause_requested() is False)

section("the wait is credited back to the run's wall-clock budget")
_settle()
spend = pipeline.start_budget()
try:
    before = spend.credited
    llm.request_pause()
    held = threading.Event()

    def _call3():
        llm.raise_if_cancelled()
        held.set()

    t3 = threading.Thread(target=_call3, daemon=True)
    t3.start()
    time.sleep(0.3)
    llm.resume()
    check("the checkpoint released", held.wait(2.0))
    t3.join(2.0)
    credited = spend.credited - before
    check("~0.3s of holding was credited back, not spent",
          0.2 <= credited <= 2.0, f"credited {credited:.3f}s")
finally:
    pipeline.clear_budget()
_settle()

section("tui.run_pause: bare /pause toggles, off-words resume, junk refuses")
on = tui.run_pause("", True).plain
check("bare /pause holds", llm.pause_requested() is True, on)
check("  and says the whole contract in one line",
      "next checkpoint" in on and "resume" in on, on)
again = tui.run_pause("", True).plain
check("  /pause again resumes", llm.pause_requested() is False, again)
check("  ...and says so plainly", again.strip().endswith("resumed."), again)

for word in sorted(tui.PAUSE_OFF_WORDS):
    tui.run_pause("", True)  # hold it
    said = tui.run_pause(f"  {word.upper()} ", True).plain
    check(f"/pause {word} resumes, whatever the case and spacing",
          llm.pause_requested() is False and said.strip().endswith("resumed."),
          said)

not_held = tui.run_pause("off", True).plain
check("/pause off with nothing held says so and starts nothing",
      llm.pause_requested() is False and "not paused" in not_held, not_held)

bad = tui.run_pause("whenever", True).plain
check("an argument that is neither is refused",
      "unknown argument" in bad, bad)
check("  ...and touches nothing — still whatever it was before",
      llm.pause_requested() is False, bad)
_settle()

section("/pause refuses when nothing is running")
idle = tui.run_pause("", False).plain
check("nothing to hold means nothing is running", "nothing is running" in idle,
      idle)
check("  ...and the flag is untouched", llm.pause_requested() is False)

section("the command is dispatched for real, by BOTH front ends")


class FakePipeline:
    """Enough pipeline for `Shell._run` — the real exception types, so a
    rename in pipeline.py breaks this rather than quietly passing, the same
    discipline test_keepawake.py uses for the same class of bug."""

    PipelineCancelled = pipeline.PipelineCancelled
    PipelineError = pipeline.PipelineError

    def set_event_sink(self, sink):
        pass

    def set_ask_handler(self, handler):
        pass

    def handle_input(self, text, history, reference_image=None):
        return "done"


renderer = tui.Renderer(live=False)
renderer.running = True
check("run_command dispatches /pause rather than reporting it unknown",
      tui.run_command("/pause", renderer) is True)
check("  ...and the flag actually moved", llm.pause_requested() is True)
tui.run_command("/pause", renderer)
check("  ...and /pause again resumes it through the same dispatcher",
      llm.pause_requested() is False)

shell = tui.Shell(FakePipeline())
shell.renderer.running = True
shell._command("/pause")
check("Shell._command dispatches /pause too", llm.pause_requested() is True)
body = "\n".join(shell.lines)
check("  ...and prints the confirmation into the transcript",
      "next checkpoint" in body, body)
shell._command("/pause")
check("  ...and resumes through the SAME call site", llm.pause_requested() is False)
_settle()

section("a live worker thread: paused, it holds; resumed, it finishes; "
        "stopped, it does not wait")


class HoldingPipeline:
    """A pipeline whose one call site is a stand-in build loop: a run of real
    checkpoints spaced out in time, the way a multi-step build actually calls
    `raise_if_cancelled` between steps rather than once. Spacing them is what
    makes the pause land regardless of exactly when `/pause` is issued after
    the run starts, instead of racing a single checkpoint."""

    PipelineCancelled = pipeline.PipelineCancelled
    PipelineError = pipeline.PipelineError

    def __init__(self):
        self.reached = threading.Event()
        self.finished = False

    def set_event_sink(self, sink):
        pass

    def set_ask_handler(self, handler):
        pass

    def handle_input(self, text, history, reference_image=None):
        for _ in range(60):
            self.reached.set()
            time.sleep(0.02)
            llm.raise_if_cancelled()
        self.finished = True
        return "Built it."


hp = HoldingPipeline()
shell2 = tui.Shell(hp)
shell2.renderer.running = True
worker = threading.Thread(target=shell2._run, args=("design a bracket",),
                          daemon=True)
worker.start()
check("the run reaches its first checkpoint", hp.reached.wait(2.0))
shell2._command("/pause")
check("  /pause holds it — this is the SAME dispatch path a user types into",
      llm.pause_requested() is True)
time.sleep(0.4)
check("  ...and it is genuinely still blocked, not merely slow",
      worker.is_alive() and not hp.finished)
shell2._command("/pause")
worker.join(3.0)
check("  /pause again lets it run to completion", not worker.is_alive())
check("  ...having actually finished the loop", hp.finished is True)
check("  ...and the run ended, the same as any other finish",
      shell2.renderer.running is False)

hp2 = HoldingPipeline()
shell3 = tui.Shell(hp2)
shell3.renderer.running = True
worker2 = threading.Thread(target=shell3._run, args=("design a bracket",),
                           daemon=True)
worker2.start()
check("a second run reaches its checkpoint too", hp2.reached.wait(2.0))
shell3._command("/pause")
time.sleep(0.2)
check("  it is held", worker2.is_alive() and not hp2.finished)
shell3._command("/stop")
worker2.join(3.0)
check("  /stop ends a PAUSED run rather than waiting for a resume",
      not worker2.is_alive())
check("  ...never reaching the end of the loop", hp2.finished is False)
check("  ...and reports the stop, not a finish",
      "Stopped." in "\n".join(shell3.lines), "\n".join(shell3.lines)[-200:])
_settle()

section("the command is offered, not merely handled")
check("/pause is in the table both front ends read",
      "/pause" in tui.COMMANDS, f"{list(tui.COMMANDS)}")
check("  with a blurb that says it can be undone",
      "resume" in tui.COMMANDS["/pause"], tui.COMMANDS["/pause"])
check("  and it fits the column the command list lays out",
      len("/pause") <= 8, "/pause")

raise SystemExit(report(min_checks=45))
