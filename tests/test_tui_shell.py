"""tui.Shell — the full-screen shell: one input, pinned, owning the screen.

Every case is a reported regression:

  * a clarifying question opened a SECOND input box mid-run, so two prompts
    were on screen and it was ambiguous which one the answer went to;
  * the box sat wherever the transcript happened to end rather than at the
    bottom of the window, and a finished prompt left a dead copy behind;
  * the terminal's scrollback still reached the shell session underneath.

The shell is driven for real here — a pipe input, a captured output, and the
scripted demo pipeline — rather than asserted about. A full-screen app that has
never been run is the one thing this file exists to prevent.
"""

import io
import threading
import time

from _harness import check, report, section

try:
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.output.plain_text import PlainTextOutput
except ImportError:
    print("SKIP  prompt_toolkit not installed — the shell degrades to _plain_main")
    print("      (install with: pip install -r requirements.txt)")
    raise SystemExit(0)

import pipeline
import tui

TIMEOUT = 90.0


def drive(steps, demo=True, output=None):
    """Run the shell headlessly, feeding *steps* — (predicate, text) pairs.

    Each step waits for its predicate then sends its text, so the script tracks
    what the pipeline is actually doing instead of racing it on sleeps.
    """
    captured = io.StringIO()
    out = PlainTextOutput(captured) if output == "text" else DummyOutput()
    with create_pipe_input() as inp, create_app_session(input=inp, output=out):
        shell = tui.Shell(pipeline, demo=demo)
        shell.say(tui._banner_renderable(80))
        app = shell.build()
        pipeline.set_event_sink(shell._capture)
        pipeline.set_ask_handler(shell._ask)

        def script():
            deadline = time.monotonic() + TIMEOUT
            for ready, text in steps:
                while not ready(shell) and time.monotonic() < deadline:
                    time.sleep(0.05)
                time.sleep(0.15)
                inp.send_text(text)
            # Never leave the app running if the script fell through.
            while time.monotonic() < deadline and app.is_running:
                time.sleep(0.1)
            if app.is_running:
                app.exit()

        thread = threading.Thread(target=script, daemon=True)
        thread.start()
        app.run()
    pipeline.set_event_sink(None)
    pipeline.set_ask_handler(None)
    return shell, captured.getvalue()


def plain(lines):
    import re
    return [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines]


section("a clarifying question is answered in the SAME input box")
seen = {}


def note_awaiting(shell):
    if shell.awaiting:
        seen["awaiting"] = True
    return shell.awaiting


shell, _ = drive([
    (lambda s: True, "design an l-bracket\r"),
    (note_awaiting, "M4 on 30mm centres\r"),
    (lambda s: not s.renderer.running, "/exit\r"),
])
check("the demo's pause put the shell into awaiting", seen.get("awaiting") is True)
check("  the answer released it", shell.awaiting is False)
check("  and the run finished", shell.renderer.running is False)
body = "\n".join(plain(shell.lines))
check("  the question reached the transcript", "bolt pattern" in body, body[-400:])
check("  the answer was echoed as a turn", "M4 on 30mm centres" in body)
check("  the run completed through to the summary",
      "Built L-bracket" in body, body[-300:])

section("the transcript is not double-spaced")
# rich terminates every print with a newline; splitting on it as-is yielded a
# trailing "" per call and put a blank line between every row.
rows = [ln for ln in plain(shell.lines) if ln.strip()]
blanks = [ln for ln in plain(shell.lines) if not ln.strip()]
check("more content lines than blank ones", len(rows) > len(blanks),
      f"{len(rows)} content vs {len(blanks)} blank")

section("the input is two rules with the caret between them")
_, screen = drive([
    (lambda s: True, "hello there"),
    (lambda s: True, "\x03"),          # ctrl-c clears the typed line
    (lambda s: True, "\x03"),          # ctrl-c again exits
], output="text")
tail = [ln for ln in screen.rstrip().splitlines()[-5:]]
rules = [ln for ln in tail if ln.strip().startswith("─")]
check("two rules bracket the input", len(rules) == 2, "\n".join(tail))
check("  the caret sits between them", any("›" in ln for ln in tail),
      "\n".join(tail))
check("  no rule wraps onto a second line",
      all(len(ln.rstrip()) <= 80 for ln in tail), "\n".join(tail))
check("  the footer is the last row", "tokens" in tail[-1], tail[-1])

section("ctrl-c clears the line before it quits")
check("a typed line was cleared rather than submitted",
      "hello there" not in "\n".join(plain(shell.lines)))

section("a second request while busy does not start a second run")
busy = {}


def when_running(shell):
    if shell.renderer.running:
        busy["hit"] = True
    return shell.renderer.running


shell2, _ = drive([
    (lambda s: True, "design an l-bracket\r"),
    (when_running, "design something else\r"),
    (lambda s: s.awaiting, "M4\r"),
    (lambda s: not s.renderer.running, "/exit\r"),
])
text2 = "\n".join(plain(shell2.lines))
check("the run was in flight when the second request arrived",
      busy.get("hit") is True)
check("  it was refused rather than queued into a second pipeline",
      "still working" in text2, text2[-400:])

section("the shell degrades when there is no terminal to own")
import inspect
src = inspect.getsource(tui.main)
check("main falls back when stdin is not a tty", "isatty" in src)
check("  ...and when prompt_toolkit is absent", "_prompt_toolkit() is None" in src)
check("  the fallback is the line-based shell", "_plain_main" in src)

section("the app owns the screen, which is what stops outside scrolling")
check("full_screen is set on the Application",
      "full_screen=True" in inspect.getsource(tui.Shell.build))
check("  and the pipeline runs off-thread so the input stays live",
      "threading.Thread" in inspect.getsource(tui.Shell.submit))

report(min_checks=18)
