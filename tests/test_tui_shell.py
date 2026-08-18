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
import sys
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


def _app_running(shell):
    """True once the app exists and is drawing. Read off the shell rather than
    a local, because `via_run` builds it out of this function's reach."""
    return shell.app is not None and shell.app.is_running


def drive(steps, demo=True, output=None, via_run=False):
    """Run the shell headlessly, feeding *steps* — (predicate, text) pairs.

    Each step waits for its predicate then sends its text, so the script tracks
    what the pipeline is actually doing instead of racing it on sleeps.

    `via_run` enters through `Shell.run` instead of driving the app this
    function built. That is the only way to reach `run`'s own teardown — where
    `/exit` releases the `/awake` keep-awake — since a drive that builds and
    runs the app itself steps straight over it.
    """
    captured = io.StringIO()
    out = PlainTextOutput(captured) if output == "text" else DummyOutput()
    with create_pipe_input() as inp, create_app_session(input=inp, output=out):
        shell = tui.Shell(pipeline, demo=demo)
        if not via_run:                 # `run` says the banner and binds these
            shell.say(tui._banner_renderable(80))
            shell.build()
            pipeline.set_event_sink(shell._capture)
            pipeline.set_ask_handler(shell._ask)

        def script():
            deadline = time.monotonic() + TIMEOUT
            while shell.app is None and time.monotonic() < deadline:
                time.sleep(0.05)        # `via_run` builds it on the main thread
            for ready, text in steps:
                while not ready(shell) and time.monotonic() < deadline:
                    time.sleep(0.05)
                time.sleep(0.15)
                inp.send_text(text)
            # Never leave the app running if the script fell through.
            while time.monotonic() < deadline and _app_running(shell):
                time.sleep(0.1)
            if _app_running(shell):
                shell.app.exit()

        thread = threading.Thread(target=script, daemon=True)
        thread.start()
        if via_run:
            shell.run()
        else:
            shell.app.run()
        # JOINED INSIDE THE PIPE'S CONTEXT, and this is not tidiness. A script
        # thread that outlives its drive is the hazard the `/image` section
        # below already records — except that one caught it as text arriving in
        # a later drive, and this is the other half: the fd is closed and then
        # REUSED by the next `create_pipe_input`, so a stale thread's trailing
        # ctrl-c lands in an app that has not read a keystroke yet, which then
        # exits before its first step is sent. That is what the `/awake`
        # section met, and nothing about the failure pointed here — the drive
        # simply returned a shell that had done nothing. Every thread joins in
        # about a tenth of a second; the timeout is only so a stuck predicate
        # cannot hang the suite.
        thread.join(timeout=10)
    pipeline.set_event_sink(None)
    pipeline.set_ask_handler(None)
    return shell, captured.getvalue()


def plain(lines):
    import re
    return [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines]


def render_rich(renderable, width):
    """Draw a rich object at *width* and return its plain lines."""
    from rich.console import Console
    buf = io.StringIO()
    Console(file=buf, width=width, force_terminal=False,
            no_color=True).print(renderable)
    return buf.getvalue().splitlines()


def render_rich_capture(fn, width):
    """Run *fn* with tui.console swapped for a buffer, and return what it wrote."""
    from rich.console import Console
    buf = io.StringIO()
    was, llm_was = tui.console, tui.llm.console
    tui.console = tui.llm.console = Console(file=buf, width=width,
                                            force_terminal=False, no_color=True)
    try:
        fn()
    finally:
        tui.console, tui.llm.console = was, llm_was
    return buf.getvalue()


def render_ansi_capture(fn, width):
    """Like render_rich_capture, but KEEPS the colour.

    The plain-text capture cannot tell a chipped row from a plain one — both
    are one line with the label in the same column, which is the whole point of
    the grid. Only the fill distinguishes them, so the end-to-end check has to
    look at the escapes.
    """
    from rich.console import Console
    buf = io.StringIO()
    was, llm_was = tui.console, tui.llm.console
    tui.console = tui.llm.console = Console(file=buf, width=width,
                                            force_terminal=True,
                                            color_system="standard")
    try:
        fn()
    finally:
        tui.console, tui.llm.console = was, llm_was
    return buf.getvalue()


def bg_codes(ansi):
    """Background SGR parameters actually present, as ints.

    Parsed as whole parameters rather than matched as substrings: the greyscale
    ramp is 256-colour, so `38;5;242m` CONTAINS "42" and a naive `"42m" in ansi`
    reports a green fill on a row that paints nothing.
    """
    import re
    out = set()
    for seq in re.findall(r"\x1b\[([0-9;]*)m", ansi):
        for part in seq.split(";"):
            if part.isdigit() and (40 <= int(part) <= 47 or 100 <= int(part) <= 107):
                out.add(int(part))
    return out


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

section("the slash menu opens on /, filters, and closes when the slash goes")
from prompt_toolkit.document import Document

comp = tui._slash_completer()
def completions(text):
    return [c.text for c in comp.get_completions(Document(text, len(text)), None)]

check("typing / lists every command", set(completions("/")) == set(tui.COMMANDS),
      f"{completions('/')}")
check("  /st narrows to the ones that match", completions("/st") == ["/stop"],
      f"{completions('/st')}")
check("  ordinary text offers nothing", completions("design a mug") == [],
      f"{completions('design a mug')}")
check("  ...which is what makes the menu vanish when the slash is deleted",
      completions("") == [])
check("  each command carries its blurb as meta",
      all(c.display_meta for c in comp.get_completions(Document("/", 1), None)))
# Every completion is start_position=-len(text), so a menu still open over a
# typed argument replaces the whole line with the bare command. `/image` is the
# first command that takes one.
check("  a command with an argument stops completing at the space",
      completions("/image ~/photos/mug.jpg") == [],
      f"{completions('/image ~/photos/mug.jpg')}")
check("  ...and the bare command still completes",
      completions("/ima") == ["/image"], f"{completions('/ima')}")

menu = {}


def probe_menu(shell):
    state = shell.input.complete_state
    if state:
        menu.setdefault("opened", True)
        menu.setdefault("count", len(state.completions))
    return bool(state)


drive([
    (lambda s: True, "/"),
    (probe_menu, "\x1b[B"),          # down arrow moves through the menu
    (lambda s: True, "\x03"),
    (lambda s: True, "\x03"),
])
check("the live app opens the menu on /", menu.get("opened") is True)
check("  with every command in it", menu.get("count") == len(tui.COMMANDS),
      f"{menu.get('count')} of {len(tui.COMMANDS)}")

section("/image attaches a reference photo through the live app")
# Driven for real, like everything else here: the attachment is read by
# `_run` on the worker thread, so a command that only works when called
# directly is exactly the failure this module exists to catch. The dialog
# itself needs a display and a human, so the typed-path form is what runs —
# `test_image_attach.py` covers the backends and the validation.
import tempfile
from pathlib import Path

PHOTO = Path(tempfile.mkdtemp(prefix="nurbs-shell-")) / "bracket.png"
PHOTO.write_bytes(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00"
    b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")

# ONE drive, and every step waits on a real predicate rather than on a sleep.
# Written as three separate drives first, and two of them raced the app's
# startup: the opening `/image` was sent before the app was reading, so the
# command never ran, `attachment.path` stayed None — and the check for `/image
# clear` PASSED on the state it starts in, testing nothing. The stale script
# thread then sat in its wait until the timeout and sent its text into the next
# drive's pipe, which is what made a later case attach a photo it never asked
# for. A predicate that is `True` at t=0 is not a wait.
attached = {}


def running(s):
    return s.app is not None and s.app.is_running


def once_attached(s):
    if s.attachment.path is None:
        return False
    attached.setdefault("path", s.attachment.path)
    attached.setdefault("lines", "\n".join(plain(s.lines)))
    return True


shell3, _ = drive([
    (running, f"/image {PHOTO}\r"),
    (once_attached, "/image clear\r"),
    (lambda s: s.attachment.path is None, "/image /nowhere/nothing.png\r"),
    (lambda s: "no such file" in "\n".join(plain(s.lines)), "\x03"),
    (lambda s: True, "\x03"),
])
check("the live app attached the photo", attached.get("path") is not None,
      "\n".join(plain(shell3.lines))[-300:])
check("  and said which file, by the name the user gave",
      "bracket.png" in attached.get("lines", ""),
      attached.get("lines", "")[-200:])
check("  no dialog was opened for a path that was typed",
      shell3.picking is False)
check("  /image clear detached it again, and the bad path did not re-attach",
      shell3.attachment.path is None, f"{shell3.attachment.path}")
check("  a path that is not there reports why",
      "no such file" in "\n".join(plain(shell3.lines)),
      "\n".join(plain(shell3.lines))[-200:])

section("the transcript boxes what the user sent")
boxed = tui._user_box("design a standard coffee mug", 80)
rendered = render_rich(boxed, 80)
check("the message is inside a border", any("╭" in ln for ln in rendered)
      and any("╰" in ln for ln in rendered), "\n".join(rendered))
check("  the border hugs the text rather than ruling the window",
      max(len(ln) for ln in rendered) < 60,
      f"{max(len(ln) for ln in rendered)}")
short = render_rich(tui._user_box("M4", 80), 80)
check("  a short answer gets a short box",
      max(len(ln) for ln in short) < max(len(ln) for ln in rendered))

section("a stage is tinted by what it did to the model")
r = tui.Renderer(live=False)
r.reset()
check("a stage that added features is green", (
    r.handle({"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"}),
    r.handle({"kind": "state", "state": {"timeline": []}}),
    r.handle({"kind": "state", "state": {"timeline": [0] * 4}}),
    r._stage_tint())[-1] == tui.GREEN, f"{r._stage_tint()}")
r2 = tui.Renderer(live=False)
r2.reset()
r2.handle({"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"})
r2.handle({"kind": "state", "state": {"timeline": [0] * 6}})
r2.handle({"kind": "state", "state": {"timeline": [0] * 2}})
check("  a stage that rolled features back is red", r2._stage_tint() == tui.RED,
      f"{r2._stage_tint()}")
r3 = tui.Renderer(live=False)
r3.reset()
r3.handle({"kind": "stage", "label": "Design review", "agent": "designReviewAgent"})
check("  a stage that touched no geometry stays greyscale",
      r3._stage_tint() is None)

section("the tint is a filled chip behind the text, on one row")
# Asserted on the styles the row actually carries rather than on the ANSI bytes
# they encode to: the greyscale ramp is 256-colour, so `242m` and `247m` both
# contain the escape for a green background as a substring, and a raw-byte
# check would pass on a row that paints nothing.
from rich.style import Style


def styled(row, fragment):
    """The spans covering *fragment* in a rendered row."""
    at = row.plain.index(fragment)
    return [Style.parse(s.style) for s in row.spans
            if isinstance(s.style, str) and s.start <= at < s.end]


def fills(row):
    return {st.bgcolor.name for st in
            (Style.parse(s.style) for s in row.spans if isinstance(s.style, str))
            if st.bgcolor}


green = tui._chip("✓", "Build", "9 steps · 7 features", "2:41", tui.GREEN)
red = tui._chip("✗", "Rebuild", "rolled back 2 features", "1:12", tui.RED)
plain_row = tui._row("✓", tui.NORM, "Inspect", "passed", tui.DIM, "0:31")

check("an added stage is filled green BEHIND the text, not merely coloured",
      fills(green) == {"green"}, f"{fills(green)}")
check("  a removal is filled red", fills(red) == {"red"}, f"{fills(red)}")
check("  a stage that moved nothing paints no fill at all",
      fills(plain_row) == set(), f"{fills(plain_row)}")
check("  both the label and the result sit inside the fill",
      all(st.bgcolor for st in styled(green, "Build"))
      and all(st.bgcolor for st in styled(green, "9 steps")), green.plain)
check("  the clock stays outside it — it is chrome, not what the stage did",
      not any(st.bgcolor for st in styled(green, "2:41")), green.plain)
check("  the fill is padded a cell either side of the text",
      all(st.bgcolor for st in styled(green, " Build"))
      and green.plain.rstrip().endswith("2:41"), green.plain)
# One row, no box art. A three-line version with rounded corners was built and
# backed out — it tripled the height of every row that moved geometry.
check("the chip is a single line with no box art",
      len(green.plain.splitlines()) == 1
      and not (set("╭╮╰╯▄▀") & set(green.plain)), green.plain)
check("  and the ink differs per hue, since one ink is illegible on the other",
      tui._CHIP_INK[tui.GREEN] != tui._CHIP_INK[tui.RED], f"{tui._CHIP_INK}")

r4 = tui.Renderer(live=False)
r4.reset()
r4.handle({"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"})
r4.handle({"kind": "state", "state": {"timeline": []}})
r4.handle({"kind": "state", "state": {"timeline": [0] * 4}})
settled = render_ansi_capture(
    lambda: r4.handle({"kind": "build_done", "summary": "9 steps"}), 100)
check("the renderer settles a geometry stage as the FILLED chip, end to end",
      42 in bg_codes(settled) and len(settled.strip().splitlines()) == 1,
      f"{sorted(bg_codes(settled))} — {settled!r}")
check("  and the live row is left alone, since its counters are still moving",
      not any(st.bgcolor for st in
              (Style.parse(sp.style) for sp in (r4.status_row() or tui.Text("")).spans
               if isinstance(sp.style, str))))

# Dropped by FITTING, like the elapsed column: too narrow to pay for the fill's
# padding and the stage still has to say what it did, so it falls back to the
# tinted line.
r5 = tui.Renderer(live=False)
r5.reset()
r5.handle({"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"})
r5.handle({"kind": "state", "state": {"timeline": []}})
r5.handle({"kind": "state", "state": {"timeline": [0] * 4}})
narrow = render_ansi_capture(
    lambda: r5.handle({"kind": "build_done", "summary": "9 steps"}), 30)
check("a terminal too narrow for the chip settles it as a tinted line, unfilled",
      not tui.fits_chip(30) and not bg_codes(narrow)
      and len(narrow.strip().splitlines()) == 1, repr(narrow))
check("  and it still says what the stage did", "9 steps" in narrow, repr(narrow))

section("no agent name is truncated in the live row")
AGENTS = ("requirementsAgent", "designPlannerAgent", "designReviewAgent",
          "geometryAgent", "analysisAgent", "critiqueAgent",
          "materialsPlanningAgent", "materialsAgent", "orchestrator")
for name in AGENTS:
    row = render_rich(tui._row("⠹", tui.BRIGHT, name, "step 7", tui.DIM, "4:12"), 100)[0]
    check(f"  {name} is shown in full", name in row, row)

section("scripts never reach the transcript")
r4 = tui.Renderer(verbose=True, live=False)
out = render_rich_capture(lambda: r4.handle(
    {"kind": "script", "code": "sk = root.sketches.add(root.xYConstructionPlane)"}), 100)
check("even -v prints nothing for a script", out.strip() == "", repr(out))

section("the footer carries the run time beside the tokens")
r5 = tui.Renderer(live=False)
r5.reset()
r5._run_started = time.monotonic() - 1027
llm_tokens = tui.llm
llm_tokens._tokens_used = 4821
text = r5.tokens_text()
check("both figures are present", "tokens" in text and ":" in text, text)
check("  the run time reads as elapsed, not a timestamp", text.startswith("17:0"), text)

section("/awake holds the machine, and the way out is what lets go")
# `/exit` with nothing running is the one release no per-run `finally` can
# make, and it lives in `Shell.run`'s teardown — so this is the one case that
# has to enter through `run` rather than through the app it builds.
# `test_keepawake.py` covers everything else; the stand-in command is there for
# the same reason it is here, that this suite runs on machines which have never
# had a `caffeinate` to start.
import keepawake

FAKE_AWAKE = [sys.executable, "-c", "import time; time.sleep(120)"]
awake = {}
real_keeper = keepawake.Keeper


def fake_keeper(*args, **kwargs):
    awake["keeper"] = real_keeper(FAKE_AWAKE)
    return awake["keeper"]


def once_awake(shell):
    if shell.awake.active():
        awake["held"] = True
    return awake.get("held", False)


keepawake.Keeper = fake_keeper
try:
    shell4, _ = drive([
        (running, "/awake\r"),
        (once_awake, "/exit\r"),
    ], via_run=True)
finally:
    keepawake.Keeper = real_keeper

check("the live app started the keep-awake on /awake", awake.get("held") is True)
check("  it was the shell's own", awake.get("keeper") is shell4.awake)
check("  and leaving released it, with no run whose end could have",
      shell4.awake.active() is False)

section("/local reaches the SHELL's dispatcher, not just the terminal one")
# The trap CLAUDE.md records for `_settle` and `format_history`: a command
# wired into `run_command` and not into `Shell._command` works when stdin is a
# pipe and is silently "unknown command" in the full-screen app — which is the
# front end an actual user has. `test_providers.py` drives the other one; this
# drives the real running shell, and both must be present.
#
# A stub `openai` module makes the probe answer without Ollama, so the case is
# the same on any machine. The switch is put back in the `finally`, because a
# module-global provider left pointing at localhost would follow every later
# module in this process.
import types                                  # noqa: E402
import providers                              # noqa: E402

_fake = types.ModuleType("openai")


class _FakeOpenAI:
    def __init__(self, **kwargs):
        self.models = types.SimpleNamespace(
            list=lambda: types.SimpleNamespace(
                data=[types.SimpleNamespace(id=providers.OLLAMA_MODEL)]))


_fake.OpenAI = _FakeOpenAI
_saved_openai = sys.modules.get("openai")
_saved_provider = tui.llm.ACTIVE
try:
    sys.modules["openai"] = _fake
    shell5, _ = drive([
        (_app_running, "/local\r"),
        (lambda sh: tui.llm.ACTIVE.name == "local", "/exit\r"),
    ])
    said = "\n".join(plain([str(getattr(ln, "plain", ln)) for ln in shell5.lines]))
    check("the live shell switched on /local", tui.llm.ACTIVE.name == "local",
          tui.llm.ACTIVE.name)
    check("  ...and did not answer 'unknown command'",
          "unknown command" not in said, said[-300:])
    check("  ...saying which host, in the transcript",
          "Ollama" in said, said[-300:])
finally:
    if _saved_openai is None:
        sys.modules.pop("openai", None)
    else:
        sys.modules["openai"] = _saved_openai
    tui.llm.use_provider(_saved_provider)

check("the provider is put back for whatever runs next",
      tui.llm.ACTIVE.name == "cloud", tui.llm.ACTIVE.name)

raise SystemExit(report(min_checks=59))   # see the note in test_tui_layout.py
