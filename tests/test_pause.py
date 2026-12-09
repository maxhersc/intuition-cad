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
* a stop wins over a pause and does not wait for a resume.

The `/pause` command and the two shells that dispatched it were removed with
the terminal UI and the Mac app (MCP_ONLY.md); the flag and its checkpoint stay
in `llm.py`.
"""

import threading
import time

from _harness import check, report, section

import llm
import pipeline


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

# The `/pause` command and both shells that dispatched it went with the
# terminal UI and the Mac app (MCP_ONLY.md): 30 check() calls, 33 assertions
# with the loop; the floor drops from 45 to 12.
raise SystemExit(report(min_checks=12))
