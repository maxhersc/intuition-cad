"""`/awake` — caffeinate for the length of a run, and the release that follows.

A keep-awake is only as good as its release. A `caffeinate` still holding after
the run it was protecting has finished is worse than never having started one:
the machine simply stops sleeping, there is nothing left on screen to say why,
and the user is left to find a stray process by hand. So most of this module is
about the letting go — at the end of the run, on `/awake off`, on the way out,
and on the two endings a run is *not* supposed to have (stopped, failed).

The process half is driven for real, against a stand-in command rather than
`caffeinate` itself: this suite runs on machines that have never had one, and a
Keeper asserted about rather than started is the exact failure `test_tui_shell`
exists to prevent one level up.

The release is checked AT ITS CALL SITE — `tui.Shell._run`'s `finally` and the
line-based REPL, both driven with a fake pipeline — and not only against
`release_awake`. CLAUDE.md records three bugs (the settled-row chip, the script
panel, the builder's history) that were reverted at the call site while every
unit check written against the helper carried on passing.
"""

import atexit
import io
import os
import re
import shutil
import sys
import time
import types

from _harness import check, report, section

import keepawake
import pipeline
import tui

#: A stand-in for caffeinate. It does nothing and keeps doing it until it is
#: terminated, which is the only property of caffeinate this module needs.
FAKE = [sys.executable, "-c", "import time; time.sleep(120)"]
#: One that is gone the moment it starts, for the case where the process dies
#: without this object being told.
DIES = [sys.executable, "-c", ""]


def settle(keeper, want, timeout=5.0):
    """Wait for *keeper* to reach *want*, so no check races a fork."""
    deadline = time.monotonic() + timeout
    while keeper.active() != want and time.monotonic() < deadline:
        time.sleep(0.02)
    return keeper.active()


def plain(lines):
    return "\n".join(re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines)


def captured(fn):
    """Run *fn* with tui.console swapped for a buffer, and return what it wrote."""
    from rich.console import Console
    buf = io.StringIO()
    was, llm_was = tui.console, tui.llm.console
    tui.console = tui.llm.console = Console(file=buf, width=80,
                                            force_terminal=False, no_color=True)
    try:
        fn()
    finally:
        tui.console, tui.llm.console = was, llm_was
    return buf.getvalue()


section("the command holds the SYSTEM awake, and lets go even on a SIGKILL")
line = keepawake.argv()
check("it is caffeinate", line[0] == "caffeinate", " ".join(line))
check("  -i so the system does not idle to sleep — a run is idle for its whole "
      "length", "-i" in line, " ".join(line))
check("  -m so the disk stays up — the Fusion bridge is a file both sides poll",
      "-m" in line, " ".join(line))
check("  -s so it holds on AC too", "-s" in line, " ".join(line))
# Nothing in a run needs a lit screen, and an hour of backlight is exactly the
# battery this exists to spend on the run instead.
check("  and NOT -d, so the display is still free to sleep",
      "-d" not in line, " ".join(line))
# atexit does not run on SIGKILL. Without this, an orphaned caffeinate holds the
# machine awake indefinitely with nothing left on screen to explain it.
check("  it waits on THIS pid, so a killed shell still releases the machine",
      "-w" in line and line[line.index("-w") + 1] == str(os.getpid()),
      " ".join(line))

section("a machine with no caffeinate says so, and changes nothing")
check("available() answers from PATH, not from a platform guess",
      (keepawake.available() is None) == (shutil.which("caffeinate") is None))
was_command = keepawake.COMMAND
keepawake.COMMAND = "caffeinate-not-installed-here"
try:
    absent = keepawake.Keeper().start()
    reason = keepawake.unavailable_reason()
finally:
    keepawake.COMMAND = was_command
check("  a start with nothing to run reports rather than raising",
      absent.active is False and absent.changed is False, absent.message)
check("  ...and the message names the command that is missing",
      "caffeinate-not-installed-here" in absent.message, absent.message)
check("  ...which is the reason, so the two cannot drift apart",
      absent.message == reason, f"{absent.message!r} vs {reason!r}")

section("the keeper holds ONE process, and stopping it is idempotent")
k = keepawake.Keeper(FAKE)
check("nothing is held before /awake", k.active() is False)
first = k.start()
check("  start reports that it is holding", first.active and first.changed,
      first.message)
check("  ...and a process is really running", settle(k, True) is True)
proc, pid = k._proc, k._proc.pid
again = k.start()
check("  a second /awake does not start a second process",
      k._proc.pid == pid and again.changed is False, again.message)
check("  ...and says it is already awake", again.message == keepawake.ALREADY,
      again.message)
stopped = k.stop()
check("  stop releases it", stopped.changed is True and stopped.active is False,
      stopped.message)
check("  ...and the process is really gone",
      settle(k, False) is False and proc.poll() is not None, f"{proc.poll()}")
idle = k.stop()
check("  stopping twice is a no-op that says so",
      idle.changed is False and idle.message == keepawake.IDLE, idle.message)

section("a process that died on its own is not reported as held")
# In the line-based shell a ctrl-c signals the whole foreground process group,
# so caffeinate can go without this object being told. Reporting it as held
# would be a claim the user has no way to check and every reason to believe.
d = keepawake.Keeper(DIES)
d.start()
check("the keeper polls rather than remembers", settle(d, False) is False)
check("  ...and a fresh /awake starts another", d.start().changed is True)
d.stop()

section("the way out is covered even when nothing calls stop()")
before = atexit._ncallbacks()
a = keepawake.Keeper(FAKE)
a.start()
after = atexit._ncallbacks()
check("starting registers an atexit release", after > before, f"{before} → {after}")
a.start()
a.stop()
a.start()
check("  ...exactly once, however often it is started and stopped",
      atexit._ncallbacks() == after, f"{after} → {atexit._ncallbacks()}")
a.stop()

section("/awake, /awake off, and an argument that means neither")
k2 = keepawake.Keeper(FAKE)
on = tui.run_awake("", k2).plain
check("bare /awake holds the machine", k2.active() is True, on)
check("  and says when it comes off — the whole contract of the command",
      "released when the run ends" in on, on)
for word in sorted(tui.AWAKE_OFF_WORDS):
    if not k2.active():
        k2.start()
    said = tui.run_awake(f"  {word.upper()} ", k2).plain
    check(f"  /awake {word} releases it, whatever the case and spacing",
          k2.active() is False and keepawake.RELEASED in said, said)
# Refused rather than read as bare `/awake`: taking `/awake 20m` as "hold it
# indefinitely" answers a request for a timeout by silently doing something
# else, and when it lets go is the only thing this command is about.
k3 = keepawake.Keeper(FAKE)
bad = tui.run_awake("20m", k3).plain
check("an argument that is neither is refused, and starts nothing",
      k3.active() is False and "unknown argument" in bad, bad)

section("the release reports itself only when there was something to release")
k4 = keepawake.Keeper(FAKE)
check("a run nobody armed says nothing at all", tui.release_awake(k4) is None)
k4.start()
note = tui.release_awake(k4)
check("  and one that was armed says the machine can sleep again",
      note is not None and keepawake.RELEASED in note.plain,
      note.plain if note else "None")
check("  ...having actually released it", k4.active() is False)

section("the release fires at the END OF THE RUN, at its real call site")


class FakePipeline:
    """Enough pipeline for `Shell._run`. The exception types are the REAL ones,
    so a rename in `pipeline.py` breaks this rather than quietly passing."""

    PipelineCancelled = pipeline.PipelineCancelled
    PipelineError = pipeline.PipelineError

    def __init__(self, outcome=""):
        self.outcome = outcome

    def set_event_sink(self, sink):
        pass

    def set_ask_handler(self, handler):
        pass

    def handle_input(self, text, history, reference_image=None):
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


# Every ending a run can have, because "until the design is finished or
# cancelled" is ONE condition: a run that died on a PipelineError must not
# leave the machine awake as its legacy.
ENDINGS = [
    ("finishes", "Built the bracket."),
    ("is stopped", pipeline.PipelineCancelled()),
    ("fails", pipeline.PipelineError("Fusion is not running")),
]
for label, outcome in ENDINGS:
    shell = tui.Shell(FakePipeline(outcome))
    shell.awake = keepawake.Keeper(FAKE)
    tui.run_awake("", shell.awake)
    held = shell.awake.active()
    shell._run("design a bracket")
    body = plain(shell.lines)
    check(f"a run that {label} was holding the machine while it ran", held is True)
    check("  ...and has let go by the time it ends", shell.awake.active() is False)
    check("  ...and said so in the transcript", keepawake.RELEASED in body,
          body[-200:])

quiet = tui.Shell(FakePipeline("Built it."))
quiet.awake = keepawake.Keeper(FAKE)
quiet._run("design a bracket")
check("a run nobody asked to stay awake for prints nothing about caffeinate",
      "keep-awake" not in plain(quiet.lines)
      and "caffeinate" not in plain(quiet.lines), plain(quiet.lines)[-200:])

section("the line-based shell holds and releases at the same three points")


def drive_plain(script, outcome="Built it."):
    """Run the real REPL over scripted input, with the input box stubbed.

    `message_box` is the only thing between `_plain_main` and a terminal, and
    stubbing it is what lets the REPL itself — every `break`, every `finally` —
    be the code under test rather than a copy of it.
    """
    fed = iter(script)
    seen = []
    made = []
    was_box, was_keeper = tui.message_box, keepawake.Keeper

    def box(renderer=None):
        text = next(fed, None)
        seen.append((text, made[0].active() if made else None))
        return text

    def keeper_factory(*args, **kwargs):
        made.append(was_keeper(FAKE))
        return made[-1]

    tui.message_box, keepawake.Keeper = box, keeper_factory
    try:
        out = captured(lambda: tui._plain_main(
            FakePipeline(outcome),
            types.SimpleNamespace(demo=False, verbose=False)))
    finally:
        tui.message_box, keepawake.Keeper = was_box, was_keeper
    return made[0], seen, out


keeper, seen, out = drive_plain(["/awake", "design a bracket", "/exit"])
check("it was holding the machine when the brief was submitted",
      dict(seen).get("design a bracket") is True, f"{seen}")
check("  and released at the end of that run", keeper.active() is False)
check("  ...saying so in the transcript", keepawake.RELEASED in out, out[-200:])

# The route none of the per-run releases cover: armed, then quit without ever
# running anything. `_plain_main`'s own finally is the only thing holding this.
keeper2, seen2, _ = drive_plain(["/awake", "/exit"])
check("/exit releases it with no run in flight at all",
      dict(seen2).get("/exit") is True and keeper2.active() is False, f"{seen2}")

section("the command is offered, not merely handled")
# `/help` was handled, and documented in the README, and absent from COMMANDS —
# so the completer never offered it and `show_help` never listed it.
check("/awake is in the table both front ends read",
      "/awake" in tui.COMMANDS, f"{list(tui.COMMANDS)}")
check("  with a blurb that says when it stops",
      "run ends" in tui.COMMANDS["/awake"], tui.COMMANDS["/awake"])
check("  and it fits the column /help lays out",
      len("/awake") <= 8, "/awake")

raise SystemExit(report(min_checks=38))
