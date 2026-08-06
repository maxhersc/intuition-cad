"""Hold the machine awake for the length of a run — the OS half of `/awake`.

A run here is measured in tens of minutes, not seconds: CLAUDE.md's own record
has a 9-step build at 36 minutes, a 10-step build at 61, and single agent calls
measured at 138–700 s on the free tier. That is comfortably longer than any
default sleep timer, and a laptop that sleeps mid-run takes the run with it —
the Fusion bridge stops being polled, the model call in flight dies, and what
comes back is indistinguishable from the gateway being down, which is the one
failure this project's notes already say not to treat as a bug by default.
`/awake` is the one-word answer: `caffeinate` runs for as long as the design
does.

Three rules shape everything here.

**IT RELEASES ITSELF, ALWAYS.** A keep-awake that outlives the thing it was
protecting is worse than not having one: the machine simply stops sleeping,
with nothing on screen to say why, and the user is left to find a stray process
by hand. So it comes down at the end of the run, on `/awake off`, on `/exit`
and ctrl-c (`atexit`) — and on a `SIGKILL`, which none of those cover, because
the process is started with `-w <our pid>` and caffeinate exits when the
process it was told to wait on does.

**IT IS AN ENHANCEMENT, NEVER A DEPENDENCY** — the bargain `filepicker`,
`prompt_toolkit` and Pillow already make in this project. `caffeinate` is
macOS's; on a machine without it the command says so and changes nothing, and
no part of a run depends on it having worked.

**IT KEEPS THE SYSTEM AWAKE, NOT THE SCREEN.** `-i -m -s`, and deliberately not
`-d`: what has to survive is the polling of `fusion_response.json` and a
blocking HTTPS call, neither of which needs a lit display — and an hour of
backlight is exactly the battery this exists to spend on the run instead.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass

#: macOS's own keep-awake. Named once so the argv that starts it and the
#: message that reports its absence cannot drift apart.
COMMAND = "caffeinate"

#: -i  no idle system sleep — the one that matters, since a run is idle at the
#:     keyboard for its whole length while it waits on the gateway.
#: -m  no disk idle sleep — the bridge is a file both sides poll.
#: -s  no system sleep while on AC power.
#: NOT -d: the screen is free to sleep. See the module docstring.
FLAGS = ("-i", "-m", "-s")

#: How long to wait for the process to go after asking it politely.
STOP_TIMEOUT = 5.0

# The lines the user actually reads. They live here rather than in `tui.py` for
# the same reason `filepicker.Attached.error` does: this module is the only
# thing that knows what the OS did. `tui.py` still decides how they are drawn.
STARTED = f"{COMMAND} is running — the machine will stay awake"
ALREADY = f"already awake — {COMMAND} is holding the machine"
RELEASED = "keep-awake released — the machine can sleep again"
IDLE = "nothing is holding the machine awake"


def argv() -> list[str]:
    """The command `/awake` runs.

    `-w <our pid>` is the backstop the other three exits cannot be. `atexit`
    does not run on `SIGKILL`, and an orphaned `caffeinate` keeps the machine
    awake indefinitely with nothing left on screen to explain it. Waiting on
    this process makes the OS end it whatever happens here.
    """
    return [COMMAND, *FLAGS, "-w", str(os.getpid())]


def available() -> str | None:
    """The path to `caffeinate`, or None when there is none to run."""
    return shutil.which(COMMAND)


def unavailable_reason() -> str:
    """Why there is no keep-awake on this machine, in the user's terms.

    Split by platform because the two absences mean different things: off macOS
    the command does not exist and never will, while on macOS it ships with the
    OS, so a missing one says something about the PATH rather than about the
    feature.
    """
    if sys.platform == "darwin":
        return f"{COMMAND} is not on PATH"
    return f"no {COMMAND} on this machine — it is macOS only"


@dataclass
class Awake:
    """The state after a start or a stop, and the one line that reports it."""

    #: Is the machine being held awake now that this call has returned?
    active: bool = False
    #: Did this call actually start or stop a process? The difference is what
    #: separates the two callers: `/awake off` answers either way, while the
    #: release at the end of a run must stay silent when it was never holding
    #: anything — an epitaph for a process that never existed reads as the run
    #: having done something it did not.
    changed: bool = False
    message: str = ""


class Keeper:
    """One `caffeinate` process, and whether it should be running.

    Driven from more than one thread — `/awake` arrives on the UI thread and
    the release fires from the pipeline worker's `finally` — so the state sits
    behind a lock. Without it, an `/awake off` racing a run that is finishing
    either terminates twice or, worse, loses the handle and leaves the process
    behind, which is the one outcome this module exists to prevent.
    """

    def __init__(self, command_argv: list[str] | None = None) -> None:
        #: Set by the tests, which run on machines with no `caffeinate` to
        #: start. `None` means "resolve the real one at start time".
        self._argv = command_argv
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._registered = False

    # ── state ────────────────────────────────────────────────────────────

    def active(self) -> bool:
        """Is a keep-awake actually running right now?

        Polled rather than remembered. In the line-based shell a ctrl-c signals
        the whole foreground process group, so `caffeinate` can die without
        this object being told; reporting it as held would be a claim the user
        has no way to check and every reason to believe.
        """
        with self._lock:
            return self._alive()

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # ── holding it ───────────────────────────────────────────────────────

    def start(self) -> Awake:
        """Begin holding the machine awake. Never raises."""
        with self._lock:
            if self._alive():
                return Awake(active=True, message=ALREADY)
            self._proc = None           # a dead one was already reaped by poll()
            cmd = self._argv
            if cmd is None:
                if available() is None:
                    return Awake(message=unavailable_reason())
                cmd = argv()
            try:
                # Every stream is closed: `caffeinate` says nothing in normal
                # use, and a child sharing this terminal would print into a
                # full-screen layout that owns the whole screen.
                self._proc = subprocess.Popen(
                    cmd, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, ValueError) as exc:
                self._proc = None
                return Awake(message=f"could not start {COMMAND} ({exc})")
            if not self._registered:
                # `/exit` and ctrl-c both come back through here, and so does a
                # crash — a run that died on a PipelineError must not leave the
                # machine awake as its legacy.
                atexit.register(self._at_exit)
                self._registered = True
            return Awake(active=True, changed=True, message=STARTED)

    def stop(self) -> Awake:
        """Release it. Idempotent, and never raises.

        One method for both callers — the explicit `/awake off` and the release
        at the end of a run — because they want the identical thing done and
        differ only in what they say about it. `changed` is how they tell.
        """
        with self._lock:
            proc, self._proc = self._proc, None
            if proc is None or proc.poll() is not None:
                return Awake(message=IDLE)
            try:
                proc.terminate()
                proc.wait(timeout=STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                # `-w` means it would go on its own when this process does, so
                # this is belt and braces rather than the only way out.
                try:
                    proc.kill()
                    proc.wait(timeout=STOP_TIMEOUT)
                except Exception:       # noqa: BLE001 — teardown never raises
                    pass
            except (OSError, ValueError):
                pass                    # already gone; the handle was stale
            return Awake(active=False, changed=True, message=RELEASED)

    def _at_exit(self) -> None:
        """`atexit` hook. Swallows everything: an interpreter already shutting
        down must not be given a second traceback on its way out."""
        try:
            self.stop()
        except Exception:               # noqa: BLE001 — nothing left to report to
            pass
