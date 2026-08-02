"""
Nurbs — the terminal UI.

THIS IS THE ONLY PLACE THAT DECIDES WHAT A USER SEES. Presentation used to be
written twice: `pipeline.py` carried a `console.print` for the terminal and an
`emit()` for the web GUI side by side, so "what does the user see" was answered
in fifty-two scattered places. The GUI is gone; `emit()` stayed, because one
structured stream with one renderer over it is what makes restraint
enforceable. Adding a `console.print` back into `pipeline.py` re-opens the
split — emit an event and handle it here instead.

## Monochrome, on purpose

No colour. Weight and dimming carry every distinction the old view used hue
for, which means the UI reads the same in any terminal theme, over SSH, and in
a pasted screenshot. The ink blue in `README.md`'s brand section is for the
mark and the add-in icons; it deliberately does not apply here.

## The default view is quiet

A run makes tens of sequential agent calls, each measured at 50–1000 s
(CLAUDE.md), so the user watches this screen for a long time with nothing to
do. They get: which agent is working, how long it has been, one line of
summary per stage that finished, the net feature change, and what it has cost
in tokens. Everything else — thoughts, scripts, Fusion errors, pre-flight
objections — is behind `-v`.

The rule for adding output: **if a user could not act on it, it belongs behind
verbose.**
"""

from __future__ import annotations

import itertools
import textwrap
import time

from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

import llm

console: Console = llm.console

# Monochrome ramp. Rich resolves these against the terminal's own palette, so
# they stay legible on light and dark backgrounds alike.
BRIGHT = "bold bright_white"
NORM = "white"
DIM = "grey62"
FAINT = "grey42"

#: Braille spinner, advanced by the refresh loop rather than by events —
#: events arrive minutes apart, and a spinner driven by them would sit still
#: for exactly as long as the user needs reassurance that anything is alive.
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# ── the wordmark ────────────────────────────────────────────────────────────
# Unicode banner text: full blocks for the face, box-drawing for the bevel, so
# the letters read as extruded rather than as a flat bitmap. Six rows, and the
# glyphs are ragged-width on purpose — proportional spacing is what stops it
# looking like a monospaced grid.
_BANNER_ROWS = 6
_GLYPHS = {
    "P": ("██████╗ ",
          "██╔══██╗",
          "██████╔╝",
          "██╔═══╝ ",
          "██║     ",
          "╚═╝     "),
    "R": ("██████╗ ",
          "██╔══██╗",
          "██████╔╝",
          "██╔══██╗",
          "██║  ██║",
          "╚═╝  ╚═╝"),
    "O": (" ██████╗ ",
          "██╔═══██╗",
          "██║   ██║",
          "██║   ██║",
          "╚██████╔╝",
          " ╚═════╝ "),
    "J": ("     ██╗",
          "     ██║",
          "     ██║",
          "██   ██║",
          "╚█████╔╝",
          " ╚════╝ "),
    "E": ("███████╗",
          "██╔════╝",
          "█████╗  ",
          "██╔══╝  ",
          "███████╗",
          "╚══════╝"),
    "C": (" ██████╗",
          "██╔════╝",
          "██║     ",
          "██║     ",
          "╚██████╗",
          " ╚═════╝"),
    "T": ("████████╗",
          "╚══██╔══╝",
          "   ██║   ",
          "   ██║   ",
          "   ██║   ",
          "   ╚═╝   "),
    "N": ("███╗   ██╗",
          "████╗  ██║",
          "██╔██╗ ██║",
          "██║╚██╗██║",
          "██║ ╚████║",
          "╚═╝  ╚═══╝"),
    "U": ("██╗   ██╗",
          "██║   ██║",
          "██║   ██║",
          "██║   ██║",
          "╚██████╔╝",
          " ╚═════╝ "),
    "B": ("██████╗ ",
          "██╔══██╗",
          "██████╔╝",
          "██╔══██╗",
          "██████╔╝",
          "╚═════╝ "),
    "S": ("███████╗",
          "██╔════╝",
          "███████╗",
          "╚════██║",
          "███████║",
          "╚══════╝"),
    " ": ("   ",) * _BANNER_ROWS,
}

WORDMARK = "PROJECT NURBS"


def _render_word(word: str) -> list[str]:
    """One word as banner rows. Unknown characters are skipped, not guessed."""
    rows = []
    for r in range(_BANNER_ROWS):
        rows.append("".join(_GLYPHS[ch][r] for ch in word if ch in _GLYPHS))
    return rows


def wordmark(text: str = WORDMARK, width: int | None = None) -> list[str]:
    """The banner, stacked onto two lines when one would not fit.

    `PROJECT NURBS` is ~105 cells set on a single line, so on the 80-column
    terminal most people still run it would wrap into unreadable rubble. It
    stacks by default and only goes wide when the terminal can actually hold
    it — measured against the real glyph widths rather than a guess, so a
    change to any letter cannot silently reintroduce the wrap.
    """
    width = _width() if width is None else width
    single = _render_word(text)
    if single and len(single[0]) + _INDENT <= width:
        return single
    lines = []
    for word in text.split():
        lines.extend(_render_word(word))
    return lines


def _check_glyphs() -> None:
    """Every row of a glyph must be the same width, or the banner comes out
    ragged in a way that is hard to see in source and obvious on screen."""
    for ch, rows in _GLYPHS.items():
        assert len(rows) == _BANNER_ROWS, f"{ch!r} has {len(rows)} rows"
        assert len({len(r) for r in rows}) == 1, f"{ch!r} rows differ in width"


_check_glyphs()


#: The pipeline's stage labels name the engineering phase; these name it to a
#: user. Unmapped labels fall through unchanged, so a new stage degrades to its
#: raw name rather than vanishing — but it will also overflow the column, which
#: is why `test_contracts` pins every label the pipeline can raise to an entry
#: here. That check has already caught one: "Re-building geometry" is
#: hyphenated in pipeline.py and shipped as "Re-building ge…" without it.
_STAGE_NAMES = {
    "Requirements": "Requirements",
    "Planning": "Design",
    "Re-planning": "Redesign",
    "Design review": "Design check",
    "Building geometry": "Build",
    "Re-building geometry": "Rebuild",
    "Building materials": "Finish",
    "Re-building materials": "Refinish",
    "Reviewing geometry": "Inspect",
    "Reviewing materials": "Inspect finish",
    "Critiquing geometry": "Critique",
    "Critiquing materials": "Critique finish",
    "Material planning": "Material",
}

_INDENT = 2      # left margin, in spaces
_LABEL_W = 15    # stage/agent column
_TIME_W = 7      # right-aligned elapsed column


#: Below this the stage-label column is shortened. A wrapped line is worse than
#: a truncated one: it breaks the column alignment for every row above it too.
NARROW = 52

#: The result column must keep at least this much or it says nothing useful,
#: and the elapsed column is dropped to protect it.
_MIN_RESULT = 20

#: Below this even the stacked banner cannot fit, so the wordmark falls back to
#: plain letterspaced text. `NURBS` is 43 cells wide plus the margins.
TINY = 48


def _width() -> int:
    """The terminal's real width, read fresh on every draw.

    Deliberately uncapped in both directions. It used to be
    `max(60, min(console.width, 96))`, which broke at both ends: an 80-column
    layout was forced onto a 40-column terminal, where every line wrapped into
    rubble, and a 200-column terminal was held at 96 so the box never filled
    the window. The cap also lied to `wordmark()`, which asks whether the
    single-line banner fits — at 96 the answer was always no, so a terminal
    wide enough to hold it still got the stacked version.

    Anything drawn after a resize picks the new width up here. Lines already in
    the scrollback keep the width they were drawn at; no terminal program
    reflows its own history, and trying would mean redrawing the whole session.
    """
    return max(20, console.width or 80)


def _clock(seconds: float) -> str:
    """m:ss, or h:mm:ss once past the hour. Runs do pass the hour."""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _plural(n: int, word: str) -> str:
    """`1 issue`, `2 issues`, `2 fixes`. "1 issue(s)" is the tell of a UI
    nobody read, and a bare +s gives "2 fixs" — the same tell."""
    if n == 1:
        return f"1 {word}"
    return f"{n} {word}{'es' if word.endswith(('s', 'x', 'z', 'ch', 'sh')) else 's'}"


def _flat(text: str) -> str:
    return " ".join(str(text or "").split())


def _trim(text: str, limit: int) -> str:
    text = _flat(text)
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def _row(mark: str, mark_style: str, label: str, body: str,
         body_style: str, right: str) -> Text:
    """One line on a fixed grid: mark, label, body, right-aligned time.

    Padded by hand rather than built as a Rich table because this same shape
    redraws several times a second inside a Live region, and a table reflows on
    every refresh — the columns visibly twitch.
    """
    width = _width()
    # Both decisions are measured, not thresholded. A blanket "narrow means no
    # clock" dropped the elapsed column at 70 cells, where it fits with room to
    # spare. The rule instead: keep the clock only while doing so still leaves
    # the result column enough to say something, since the result is what
    # actually happened and the clock is context.
    label_w = _LABEL_W if width >= NARROW else max(8, _LABEL_W - 5)
    chrome = _INDENT + 3 + label_w + 1
    timed = width - chrome - _TIME_W >= _MIN_RESULT
    room = max(6, width - chrome - (_TIME_W if timed else 0))
    text = _trim(body, room)
    line = Text(" " * _INDENT, no_wrap=True, overflow="crop")
    line.append(mark, style=mark_style)
    line.append("  ")
    line.append(_trim(label, label_w).ljust(label_w), style=NORM)
    line.append(text, style=body_style)
    if timed:
        line.append(" " * max(1, room - len(text) + 1))
        line.append(right.rjust(_TIME_W - 1), style=FAINT)
    return line


class Renderer:
    """Turns the pipeline's event stream into the view.

    Registered with `pipeline.set_event_sink`. Handlers read payloads
    defensively: `pipeline.emit` swallows what this raises, so a bug here
    degrades the display silently rather than killing the run — but it would
    still cost the user the rest of their output.
    """

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self._live: Live | None = None
        self._label = ""          # stage currently running (settled lines)
        self._agent = ""          # agent currently working (live line)
        self._detail = ""
        self._started = 0.0
        self._run_started = 0.0
        self._frames = itertools.cycle(_SPINNER)
        self._render_path: str | None = None
        # Net feature change for this run, read off the Fusion timeline length.
        self._added = 0
        self._removed = 0
        self._timeline = None     # None until the first state event lands
        self.running = False

    # ── counters ─────────────────────────────────────────────────────────

    def reset(self) -> None:
        """New prompt, new totals. The counters are per-run by design."""
        llm.reset_tokens()
        self._added = self._removed = 0
        self._timeline = None
        self._render_path = None
        self._run_started = time.monotonic()

    def delta_text(self) -> str:
        """`+14 −2` — features added and removed since this prompt started.

        Both are shown when both happened rather than collapsing to a net
        figure: a run that added fourteen features and rolled back two did
        different work from one that added twelve, and the rollbacks are the
        interesting half.
        """
        bits = []
        if self._added:
            bits.append(f"+{self._added}")
        if self._removed:
            bits.append(f"−{self._removed}")
        return " ".join(bits)

    def tokens_text(self) -> str:
        return f"~{llm.tokens_used():,} tokens"

    # ── live region ──────────────────────────────────────────────────────

    def _live_group(self) -> Group:
        rows = []
        if self._label or self._agent:
            rows.append(_row(next(self._frames), BRIGHT,
                             self._agent or self._label, self._detail, DIM,
                             _clock(time.monotonic() - self._started)))
        rows.append(footer(self, running=True))
        return Group(*rows)

    def _start_live(self) -> None:
        if self._live is None:
            self._live = Live(console=console, refresh_per_second=8,
                              transient=True, get_renderable=self._live_group)
            self._live.start()

    def _stop_live(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None

    def _settle(self, mark: str, style: str, result: str = "") -> None:
        if not self._label:
            return
        console.print(_row(mark, style, self._label, result, DIM,
                           _clock(time.monotonic() - self._started)))
        self._label = self._agent = self._detail = ""

    def _note(self, text: str, mark: str = "·") -> None:
        """A note under the current stage, wrapped with a hanging indent.

        Rich's own wrapping returns the overflow to column zero, which reads as
        a new top-level line rather than a continuation.
        """
        prefix = " " * (_INDENT + 3) + mark + " "
        for i, chunk in enumerate(textwrap.wrap(_flat(text),
                                                max(24, _width() - len(prefix))) or [""]):
            console.print(Text((prefix if i == 0 else " " * len(prefix)) + chunk,
                               style=DIM))

    def _v(self, text: str) -> None:
        if self.verbose:
            console.print(Text(" " * (_INDENT + 5) + _flat(text), style=FAINT))

    # ── the sink ─────────────────────────────────────────────────────────

    def handle(self, ev: dict) -> None:
        getattr(self, f"_on_{ev.get('kind', '')}", self._on_unknown)(ev)

    def _on_unknown(self, ev: dict) -> None:
        # test_contracts pins every emitted kind to a handler, so reaching here
        # means a kind was added without it. Surfacing it beats vanishing.
        self._v(f"(unhandled event: {ev.get('kind')!r})")

    # run lifecycle -------------------------------------------------------

    def _on_pipeline_start(self, ev: dict) -> None:
        self.running = True
        console.print()

    def _on_stage(self, ev: dict) -> None:
        self._settle("✓", NORM)
        raw = str(ev.get("label", "Working"))
        self._label = _STAGE_NAMES.get(raw, raw)
        self._agent = str(ev.get("agent", "")) or self._label
        self._detail = ""
        self._started = time.monotonic()
        self._start_live()
        self._v(f"agent: {ev.get('agent', '?')}")

    def _on_pipeline_done(self, ev: dict) -> None:
        self._settle("✓", NORM)
        self._stop_live()
        self.running = False
        summary = _flat(ev.get("summary", ""))
        console.print()
        if summary:
            for chunk in textwrap.wrap(summary, max(24, _width() - _INDENT - 2)):
                console.print(Text(" " * (_INDENT + 2) + chunk, style=NORM))
        console.print()

    # stage results -------------------------------------------------------

    def _on_requirements(self, ev: dict) -> None:
        spec = ev.get("spec") or {}
        dims = spec.get("dimensions_mm") or {}
        bits = [_flat(spec.get("part", ""))]
        if isinstance(dims, dict) and dims:
            bits.append(" × ".join(str(v) for v in list(dims.values())[:3]) + " mm")
        if spec.get("process"):
            bits.append(_flat(spec["process"]))
        self._settle("✓", NORM, " · ".join(b for b in bits if b))

    def _on_plan(self, ev: dict) -> None:
        self._settle("✓", NORM,
                     f"{_plural(len(ev.get('steps') or []), 'step')} · "
                     f"{_plural(len(ev.get('parameters') or []), 'parameter')}")

    def _on_design_verdict(self, ev: dict) -> None:
        issues = ev.get("issues") or []
        if ev.get("passed"):
            self._settle("✓", NORM, "approved")
        else:
            self._settle("✗", BRIGHT, f"{_plural(len(issues), 'issue')} — redesigning")
        for issue in issues[:3]:
            self._note(issue, "·")

    def _on_verdict(self, ev: dict) -> None:
        issues = ev.get("issues") or []
        if ev.get("passed"):
            self._settle("✓", NORM, "passed")
        else:
            self._settle("✗", BRIGHT, f"{_plural(len(issues), 'issue')} — revising")
        for issue in issues[:3]:
            self._note(issue, "·")

    def _on_materials_plan(self, ev: dict) -> None:
        self._settle("✓", NORM, _flat(ev.get("material", "")))
        self._v(str(ev.get("rationale", "")))

    def _on_proposals(self, ev: dict) -> None:
        items = ev.get("items") or []
        self._settle("✓", NORM, _plural(len(items), "fix") + " proposed")
        for item in items[:5]:
            self._v(f"→ {item}")

    # the build -----------------------------------------------------------

    def _on_build_done(self, ev: dict) -> None:
        self._settle("✓", NORM, str(ev.get("summary") or "built"))

    def _on_build_capped(self, ev: dict) -> None:
        self._settle("!", BRIGHT, f"ran out of steps at {ev.get('steps', '?')}")

    def _on_build_stalled(self, ev: dict) -> None:
        # Distinct from capped on purpose (CLAUDE.md): a capped build was still
        # working when the budget ran out, a stalled one had stopped getting
        # anywhere. Deciding whether to retry needs to know which.
        self._settle("✗", BRIGHT, "stopped — going in circles")
        if ev.get("reason"):
            self._note(str(ev["reason"]), "·")

    def _on_tool(self, ev: dict) -> None:
        step = ev.get("step")
        self._detail = f"step {step}" if step else ""
        self._v(f"[{step}] {ev.get('tool', '')}")

    def _on_script(self, ev: dict) -> None:
        code = str(ev.get("code", "") or "")
        self._v(code.splitlines()[0] if code else "")

    def _on_script_result(self, ev: dict) -> None:
        if ev.get("ok"):
            self._v("ok")
            return
        error = str(ev.get("error", "") or "").strip().splitlines()
        self._v(f"failed: {error[-1] if error else 'no error text'}")

    def _on_state(self, ev: dict) -> None:
        state = ev.get("state") or {}
        # The +/- counter. Fusion's timeline length is the feature count, so a
        # rise is features added and a fall is the add-in rolling a failed
        # script back. Both are worth showing; a net figure hides the rollbacks.
        timeline = state.get("timeline")
        if isinstance(timeline, list):
            if self._timeline is not None:
                change = len(timeline) - self._timeline
                if change > 0:
                    self._added += change
                elif change < 0:
                    self._removed += -change
            self._timeline = len(timeline)
        bodies = state.get("bodies") or []
        if bodies and not self._detail.startswith("step"):
            volume = sum(float(b.get("volume_cm3") or 0) for b in bodies)
            self._detail = f"{_plural(len(bodies), 'body')} · {volume:.0f} cm³"

    def _on_render(self, ev: dict) -> None:
        # A terminal cannot show a PNG portably, so the path is the deliverable.
        self._render_path = llm.RENDER_PATH.name

    # things the user must read -------------------------------------------

    def _on_note(self, ev: dict) -> None:
        # `detail=True` marks a note the pipeline wants recorded but that a
        # user cannot act on — an output repair, a pre-flight objection. Those
        # were the bulk of the old default view.
        if ev.get("detail"):
            self._v(str(ev.get("text", "")))
            return
        self._note(str(ev.get("text", "")), "·")

    def _on_escalation(self, ev: dict) -> None:
        self._settle("!", BRIGHT, "needs your call")
        self._stop_live()
        if ev.get("reason"):
            self._note(str(ev["reason"]), "!")

    def _on_thought(self, ev: dict) -> None:
        self._v(str(ev.get("text", "")))

    # pauses --------------------------------------------------------------

    def _on_pause(self, ev: dict) -> None:
        # The live region owns the bottom line; leaving it running draws the
        # spinner straight over the prompt the user is typing into.
        self._stop_live()
        console.print()
        self._note(_flat(ev.get("question", "")), "?")

    def _on_pause_answered(self, ev: dict) -> None:
        if self._label:
            self._start_live()

    # ── endings ──────────────────────────────────────────────────────────

    def fail(self, message: str, mark: str = "✗") -> None:
        self._settle(mark, BRIGHT, "failed")
        self._stop_live()
        self.running = False
        console.print()
        self._note(str(message), mark)
        console.print()

    def close(self) -> None:
        self._stop_live()
        self.running = False


# ═══════════════════════════════════════════════════════════════════════════
# Chrome
# ═══════════════════════════════════════════════════════════════════════════

SUBTITLE = "N A T U R A L - L A N G U A G E   P A R A M E T R I C   C A D"
SUBTITLE_TINY = "P A R A M E T R I C   C A D"


def clear_screen() -> None:
    """Wipe the visible screen AND the terminal's scrollback buffer.

    `console.clear()` only erases what is on screen, so everything from before
    the app started stayed one scroll-wheel away — you could scroll up out of
    the UI and into the shell session that launched it.

    `ESC[3J` is the piece that clears the saved scrollback; `ESC[2J` clears the
    screen and `ESC[H` homes the cursor. Deliberately NOT the alternate screen
    buffer, which would also stop you scrolling back through the run's own
    output — long builds print a line per stage and that history is worth
    keeping. This removes what is above the app, not what the app writes.

    Only emitted to a real terminal: written into a pipe these are just stray
    control bytes in the captured output.
    """
    if console.is_terminal:
        console.file.write("\033[3J\033[2J\033[H")
        console.file.flush()
    else:
        console.clear()


def banner() -> None:
    console.print()
    width = _width()
    if width < TINY:
        # Even the stacked banner needs 45 cells. Below that the wordmark
        # becomes plain text rather than a wall of broken box-drawing.
        console.print(Text(" " * _INDENT + "P R O J E C T   N U R B S", style=BRIGHT))
    else:
        for row in wordmark(width=width):
            console.print(Text(" " * _INDENT + row, style=BRIGHT))
    console.print()
    subtitle = SUBTITLE if width >= len(SUBTITLE) + _INDENT * 2 else SUBTITLE_TINY
    if width >= len(subtitle) + _INDENT * 2:
        console.print(Text(" " * _INDENT + subtitle, style=FAINT))
        console.print()


def _footer_parts(renderer: Renderer | None, running: bool) -> tuple[str, str, str]:
    hint = "ctrl-c to stop" if running else "/ for commands"
    delta = renderer.delta_text() if renderer else ""
    tokens = renderer.tokens_text() if renderer else ""
    return hint, delta, tokens


def _layout_footer(hint: str, delta: str, tokens: str, width: int
                   ) -> tuple[str, str, str]:
    """Drop pieces, worst-first, until the three fit on one line.

    Priority is tokens, then the +/- delta, then the hint: the two counters are
    live state a user is watching, while the hint is a fixed string they have
    already read. Dropping nothing and letting the line wrap was the old
    behaviour, and a wrapped footer pushes the input box up the screen every
    time a number gets one digit wider.
    """
    for h, d, t in ((hint, delta, tokens), ("", delta, tokens),
                    ("", "", tokens), ("", "", "")):
        if len(h) + len(d) + len(t) + 4 <= width:
            return h, d, t
    return "", "", ""


def footer(renderer: Renderer | None = None, running: bool = False) -> Text:
    """Hint left, feature delta centred, tokens right — for the live region."""
    width = _width() - _INDENT * 2
    hint, delta, tokens = _layout_footer(*_footer_parts(renderer, running), width)
    line = Text(" " * _INDENT, no_wrap=True, overflow="crop")
    line.append(hint, style=FAINT)
    gap = max(2, width - len(hint) - len(delta) - len(tokens))
    left = max(1, gap // 2)
    line.append(" " * left)
    line.append(delta, style=DIM)
    line.append(" " * max(1, gap - left))
    line.append(tokens, style=FAINT)
    return line


# ── the input box ───────────────────────────────────────────────────────────
#
# Built on prompt_toolkit rather than `console.input`, and the reason is the
# one thing Rich cannot do: keep the chrome PINNED. With line-based input the
# box top is printed, the user types, and only then can the bottom border and
# the hint be drawn — so the hint a user is meant to read while deciding what
# to type appears after they have already typed it, and every redraw lands in
# the scrollback where it scrolls away and never reflows.
#
# prompt_toolkit re-renders its prompt and toolbar on every keystroke AND on
# every resize, so the box tracks the window and stays at the bottom. The
# toolbar carries two lines — the closing border and the hint/counter row —
# which is what puts the hint UNDER the box the way it was asked for.
#
# `patch_stdout` matters just as much: it lets the pipeline print above a live
# prompt without tearing it.

_session = None


def _pt_style():
    from prompt_toolkit.styles import Style as PTStyle
    return PTStyle.from_dict({
        "box": "#6c6c6c",
        "caret": "bold #ffffff",
        "hint": "#6c6c6c",
        "delta": "#9e9e9e",
        "tokens": "#6c6c6c",
        # The default toolbar is reverse-video, which reads as a solid bar and
        # fights the monochrome ramp everything else uses.
        "bottom-toolbar": "noreverse bg:default #6c6c6c",
    })


def _pt_width(default: int = 80) -> int:
    try:
        from prompt_toolkit.application.current import get_app
        return get_app().output.get_size().columns
    except Exception:              # noqa: BLE001 — no app yet, or not a tty
        return console.width or default


_warned_no_pt = False


def _prompt_toolkit():
    """The prompt_toolkit module, or None when it is not installed.

    It is an ENHANCEMENT, never a dependency. It used to be imported
    unconditionally inside `message_box`, so a checkout whose requirements had
    not been reinstalled died on `ModuleNotFoundError` at the first prompt —
    after the banner had already drawn, which makes it look like the app
    itself is broken rather than one package being absent. Pillow has been
    treated this way here all along (missing Pillow costs the contact sheet,
    not the run) and the input box gets the same contract: without it you get
    the plain box, with it you get the pinned one.
    """
    try:
        import prompt_toolkit
        return prompt_toolkit
    except ImportError:
        return None


def _plain_box(renderer: Renderer | None) -> str | None:
    """The unpinned fallback box, drawn with rich.

    The closing border and the footer can only be printed once the line has
    been submitted, so the hint arrives after the typing rather than before —
    which is the whole reason prompt_toolkit is preferred. It still adapts to
    the terminal width, and it still reads back what was typed.
    """
    global _warned_no_pt
    if not _warned_no_pt:
        _warned_no_pt = True
        console.print(Text(" " * _INDENT + "· pip install -r requirements.txt "
                           "for the pinned input box", style=FAINT))
    inner = max(8, _width() - _INDENT * 2 - 2)
    pad = " " * _INDENT
    console.print(Text(pad + "╭" + "─" * inner + "╮", style=FAINT))
    try:
        text = console.input(f"{pad}[{FAINT}]│[/] [{BRIGHT}]›[/] ").strip()
    except (EOFError, KeyboardInterrupt):
        text = None
    console.print(Text(pad + "╰" + "─" * inner + "╯", style=FAINT))
    console.print(footer(renderer, running=False))
    return text


def message_box(renderer: Renderer | None = None) -> str | None:
    """The pinned input box. None means the user wants out.

    Degrades twice over, and neither degradation is fatal: to a plain rich box
    when prompt_toolkit is absent, and to a bare `input()` when stdin is not a
    terminal — piping a script in is how `--demo` gets verified, and
    prompt_toolkit's renderer needs a real tty to address.
    """
    import sys
    if not sys.stdin.isatty():
        try:
            return input("  > ").strip()
        except (EOFError, KeyboardInterrupt):
            return None

    if _prompt_toolkit() is None:
        return _plain_box(renderer)

    global _session
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import FormattedText

    def prompt_fragments():
        inner = max(8, _pt_width() - _INDENT * 2 - 2)
        pad = " " * _INDENT
        return FormattedText([
            ("class:box", f"{pad}╭{'─' * inner}╮\n{pad}│ "),
            ("class:caret", "› "),
        ])

    def toolbar_fragments():
        width = _pt_width()
        inner = max(8, width - _INDENT * 2 - 2)
        pad = " " * _INDENT
        hint, delta, tokens = _layout_footer(
            *_footer_parts(renderer, running=False), width - _INDENT * 2)
        gap = max(2, (width - _INDENT * 2) - len(hint) - len(delta) - len(tokens))
        left = max(1, gap // 2)
        return FormattedText([
            ("class:box", f"{pad}╰{'─' * inner}╯\n{pad}"),
            ("class:hint", hint),
            ("", " " * left),
            ("class:delta", delta),
            ("", " " * max(1, gap - left)),
            ("class:tokens", tokens),
        ])

    if _session is None:
        _session = PromptSession(style=_pt_style())
    try:
        # erase_when_done leaves NOTHING behind: prompt_toolkit's default is to
        # re-render the finished prompt into the scrollback, so every turn
        # deposited another box and the screen filled with dead input boxes
        # while the live one sat at the bottom. There is exactly one box now,
        # and it only exists while it is waiting for you.
        text = _session.prompt(prompt_fragments,
                               bottom_toolbar=toolbar_fragments,
                               erase_when_done=True).strip()
    except (EOFError, KeyboardInterrupt):
        return None
    # Erasing takes the typed line with it, so the turn is echoed back into the
    # transcript. Without this the box clears and the request that started the
    # run is nowhere on screen.
    if text:
        console.print(Text(" " * _INDENT, style=BRIGHT).append("› ", style=BRIGHT)
                      .append(text, style=NORM))
    return text


# ═══════════════════════════════════════════════════════════════════════════
# Demo mode
# ═══════════════════════════════════════════════════════════════════════════
#
# Ported from the deleted gui_server.py with the SSE broadcast swapped for the
# renderer. CLAUDE.md documents this as THE way to verify UI changes without an
# NVIDIA key or Fusion, and two things in the sequence reach surfaces nothing
# else can: it pauses for a real answer through `pipeline.ask_user`, and its
# first build stalls after five consecutive failures —
# `pipeline.STALL_CONSECUTIVE_FAILURES`, not a number picked for the demo.
# Retune that threshold and this has to move with it, or the demo teaches a
# wrong one.

def run_demo(text: str, sink, pipeline) -> None:
    def step(delay, event):
        time.sleep(delay)
        if llm.cancel_requested():
            raise pipeline.PipelineCancelled("Stopped by user.")
        sink(event)

    state1 = {"design_name": "Nurbs Demo", "bodies": [], "sketches": [],
              "parameters": [], "timeline": []}
    state2 = {
        "design_name": "Nurbs Demo",
        "bodies": [{"name": "Bracket", "volume_cm3": 12.4, "is_solid": True,
                    "face_count": 14, "edge_count": 24,
                    "bounding_box_mm": {"min": [0, 0, 0], "max": [40, 20, 5]}}],
        "sketches": [{"name": "Base", "plane": "XY", "profile_count": 1,
                      "curve_count": 4, "is_visible": True}],
        "parameters": [{"name": "length", "value_mm": 40, "expression": "40 mm"},
                       {"name": "width", "value_mm": 20, "expression": "20 mm"},
                       {"name": "thick", "value_mm": 5, "expression": "5 mm"}],
        "timeline": [{"name": "Base", "entity_type": "Sketch"},
                     {"name": "Extrude1", "entity_type": "ExtrudeFeature"}],
    }

    step(0.2, {"kind": "pipeline_start", "brief": text})
    step(0.3, {"kind": "state", "state": state1, "state_text": ""})

    step(0.6, {"kind": "stage", "label": "Requirements", "agent": "requirementsAgent"})
    step(0.5, {"kind": "thought", "text": "The brief is under-specified — I'll ask for the mounting spec."})

    # Exercise the pause flow for real. It drives setPauseUI(), the composer
    # and the a11y announcement, and was the one significant UI surface
    # --demo could not reach — so a regression there was invisible to the
    # documented way of verifying the GUI. Going through pipeline.ask_user
    # rather than faking the events means the demo covers the whole path:
    # the "pause" emit, the blocking handler, and the "pause_answered" emit.
    answer = pipeline.ask_user("What bolt pattern do the mounting holes need "
                               "to match? (any answer continues the demo)")
    if llm.cancel_requested():
        raise pipeline.PipelineCancelled("Stopped by user.")
    step(0.3, {"kind": "thought", "text": f"Noted: {answer}"})

    step(0.4, {"kind": "requirements", "spec": {
        "part": "L-bracket", "process": "3d_print",
        "dimensions_mm": {"length": 40, "width": 20, "thickness": 5},
        "features": [{"type": "hole", "diameter_mm": 4,
                      "positions_mm": [[15, 0], [-15, 0]]}],
        "assumptions": ["thickness assumed 5 mm"]}})

    intent = {
        "archetype": "L-bracket: a stiff right-angle plate that bolts a shelf to a wall.",
        "stance": "Stands on XY, 40 long x 20 wide x 5 thick (L/t = 8).",
        "key_move": "One constant 5 mm plate thickness carried through both legs.",
        "finishing": "R2 on the four vertical corners, 0.5x45 chamfer on the hole entries.",
    }
    plan_steps = ["1. Create parameters length, width, thick.",
                  "2. Sketch 40x20 rectangle on XY; extrude 5 mm -> Bracket.",
                  "3. Cut two Ø4 holes at (15,0) and (-15,0).",
                  "4. Fillet the four vertical edges at 2 mm."]

    step(0.6, {"kind": "stage", "label": "Planning", "agent": "designPlannerAgent"})
    step(0.5, {"kind": "plan", "design_intent": intent,
               "parameters": [{"name": "length", "value_mm": 40},
                              {"name": "width", "value_mm": 20},
                              {"name": "thick", "value_mm": 5}],
               "steps": plan_steps[:3]})

    step(0.6, {"kind": "stage", "label": "Design review", "agent": "designReviewAgent"})
    step(0.6, {"kind": "design_verdict", "passed": False, "revision": 0,
               "issues": ["D1: no finishing step. Add a final pass — R2 on the "
                          "four vertical corners, 0.5x45 on the hole entries."]})

    step(0.5, {"kind": "stage", "label": "Re-planning", "agent": "designPlannerAgent"})
    step(0.5, {"kind": "plan", "design_intent": intent,
               "parameters": [{"name": "length", "value_mm": 40},
                              {"name": "width", "value_mm": 20},
                              {"name": "thick", "value_mm": 5}],
               "steps": plan_steps})

    step(0.5, {"kind": "stage", "label": "Design review", "agent": "designReviewAgent"})
    step(0.5, {"kind": "design_verdict", "passed": True, "revision": 1, "issues": []})

    step(0.6, {"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"})
    step(0.4, {"kind": "tool", "agent": "geometryAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "thought", "text": "Sketch the base rectangle and extrude it."})
    step(0.3, {"kind": "script", "agent": "geometryAgent",
               "code": "sk = root.sketches.add(root.xYConstructionPlane)\n"
                       "sk.sketchCurves.sketchLines.addTwoPointRectangle(p3d(0,0), p3d(40,20))\n"
                       "prof = sk.profiles.item(0)\n"
                       "ext = root.features.extrudeFeatures\n"
                       "ei = ext.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
                       "ei.setDistanceExtent(False, val_mm(5))\n"
                       "ext.add(ei).bodies.item(0).name = 'Bracket'"})
    step(0.8, {"kind": "script_result", "ok": True, "stdout": "Extruded: Bracket", "error": None})
    step(0.2, {"kind": "state", "state": state2, "state_text": ""})
    step(0.2, {"kind": "render"})

    # The builder then guesses at the hole cut and gets nowhere, until the
    # harness stops it. This is the other UI surface --demo could not reach,
    # and it is why the inspector below finds only one hole — before it, the
    # demo asserted a missing feature with nothing on screen to explain it.
    # Five in a row is not a round number chosen for the demo: it is
    # pipeline.STALL_CONSECUTIVE_FAILURES, measured off the run logs.
    hole_errors = [
        "RuntimeError: 3 : Bad index parameter",
        "AttributeError: 'BRepFace' object has no attribute 'normal'",
        "TypeError: in method 'ExtrudeFeatures_createInput', argument 2 of "
        "type 'adsk::fusion::FeatureOperations'",
        "RuntimeError: 2 : InternalValidationError : xlTool",
        "RuntimeError: 3 : Some input argument is invalid.",
    ]
    for i, err in enumerate(hole_errors, start=2):
        step(0.25, {"kind": "tool", "agent": "geometryAgent",
                    "tool": "run_script", "step": i})
        step(0.15, {"kind": "script", "agent": "geometryAgent",
                    "code": "hs = root.sketches.add(root.xYConstructionPlane)\n"
                            "hs.sketchCurves.sketchCircles.addByCenterRadius("
                            f"p3d(15,0), mm(2))   # attempt {i - 1}\n"
                            "ci = ext.createInput(hs.profiles.item(1), "
                            "adsk.fusion.FeatureOperations.CutFeatureOperation)"})
        step(0.3, {"kind": "script_result", "ok": False, "stdout": "",
                   "error": f'  File "<fusion_script>", line 3\n{err}'})
    step(0.4, {"kind": "build_stalled", "agent": "geometryAgent",
               "phase": "geometry", "steps": len(hole_errors) + 1,
               "reason": "5 scripts in a row failed with nothing built "
                         "between them"})

    step(0.6, {"kind": "stage", "label": "Reviewing geometry", "agent": "analysisAgent"})
    step(0.6, {"kind": "verdict", "phase": "geometry", "passed": False,
               "issues": ["Only 1 mounting hole present; spec requires 2 at (15,0) and (-15,0)."]})

    step(0.5, {"kind": "stage", "label": "Critiquing geometry", "agent": "critiqueAgent"})
    step(0.5, {"kind": "proposals", "phase": "geometry",
               "items": ["Add the missing Ø4 mm hole at (-15,0) as a cut-extrude through the base."]})

    step(0.6, {"kind": "stage", "label": "Re-building geometry", "agent": "geometryAgent"})
    step(0.4, {"kind": "tool", "agent": "geometryAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "script", "agent": "geometryAgent",
               "code": "hs = root.sketches.add(root.xYConstructionPlane)\n"
                       "hs.sketchCurves.sketchCircles.addByCenterRadius(p3d(-15,0), mm(2))\n"
                       "ci = ext.createInput(hs.profiles.item(0), adsk.fusion.FeatureOperations.CutFeatureOperation)\n"
                       "ci.setDistanceExtent(False, val_mm(200)); ext.add(ci)"})
    step(0.7, {"kind": "script_result", "ok": True, "stdout": "Second hole cut.", "error": None})
    step(0.3, {"kind": "render"})
    step(0.3, {"kind": "build_done", "agent": "geometryAgent", "phase": "geometry",
               "summary": "Added the second mounting hole."})
    step(0.5, {"kind": "stage", "label": "Reviewing geometry", "agent": "analysisAgent"})
    step(0.6, {"kind": "verdict", "phase": "geometry", "passed": True, "issues": []})

    step(0.6, {"kind": "stage", "label": "Material planning", "agent": "materialsPlanningAgent"})
    step(0.5, {"kind": "materials_plan", "material": "PLA Plastic", "process": "3d_print",
               "rationale": "Light non-structural bracket; PLA prints cleanly at 5 mm walls."})

    step(0.6, {"kind": "stage", "label": "Building materials", "agent": "materialsAgent"})
    step(0.4, {"kind": "tool", "agent": "materialsAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "script", "agent": "materialsAgent",
               "code": "lib = app.materialLibraries.itemByName('Fusion 360 Material Library')\n"
                       "mat = lib.materials.itemByName('ABS Plastic')\n"
                       "for b in root.bRepBodies: b.material = mat"})
    step(0.6, {"kind": "script_result", "ok": True, "stdout": "Applied PLA Plastic to Bracket", "error": None})
    step(0.3, {"kind": "render"})
    step(0.3, {"kind": "build_done", "agent": "materialsAgent", "phase": "materials",
               "summary": "Material applied."})
    step(0.5, {"kind": "stage", "label": "Reviewing materials", "agent": "analysisAgent"})
    step(0.5, {"kind": "verdict", "phase": "materials", "passed": True, "issues": []})

    step(0.5, {"kind": "pipeline_done",
               "summary": "Built L-bracket in PLA Plastic. 1 body in the design."})


# ═══════════════════════════════════════════════════════════════════════════
# Slash commands
# ═══════════════════════════════════════════════════════════════════════════
#
# `/stop` is the old GUI's Stop button. It cancels COOPERATIVELY through
# `llm.request_cancel()` — the same flag `pipeline.raise_if_cancelled()` checks
# at stage boundaries and `llm.call_interruptibly()` checks during a blocking
# model call — so a run ends cleanly at the next checkpoint rather than dying
# mid-write with a half-built body in Fusion.
#
# WORTH KNOWING: the pipeline runs synchronously on this thread, so there is no
# prompt to type at while a run is in flight. Ctrl-C is therefore the stop that
# actually fires mid-run, and it is routed to the SAME cancel rather than
# raising KeyboardInterrupt. `/stop` is kept and documented because it is the
# name the user reaches for, and because it becomes typeable the moment the
# pipeline moves onto a worker thread.

COMMANDS: dict[str, str] = {
    "/stop":  "stop the current run (or press ctrl-c)",
    "/help":  "show this list",
    "/clear": "clear the screen",
    "/exit":  "quit",
}


def show_help() -> None:
    console.print()
    for name, blurb in COMMANDS.items():
        console.print(Text(" " * (_INDENT + 2))
                      .append(name.ljust(8), style=BRIGHT)
                      .append(blurb, style=DIM))
    console.print()


def run_command(name: str, renderer: Renderer) -> bool:
    """Handle a slash command. Returns False when the user wants to quit."""
    name = name.split()[0].lower()
    if name in {"/exit", "/quit"}:
        return False
    if name == "/help":
        show_help()
    elif name == "/clear":
        clear_screen()
        banner()
    elif name == "/stop":
        if renderer.running:
            llm.request_cancel()
        else:
            console.print(Text(" " * (_INDENT + 2) + "nothing is running.", style=FAINT))
    else:
        console.print(Text(" " * (_INDENT + 2) + f"unknown command {name} — "
                           f"/help for the list", style=FAINT))
    return True


# ═══════════════════════════════════════════════════════════════════════════
# The shell
# ═══════════════════════════════════════════════════════════════════════════

def main(pipeline=None) -> None:
    """The single entry point for the terminal UI.

    `pipeline` is passed in rather than imported: `python pipeline.py` makes
    that module `__main__`, so importing it by name here would build a SECOND
    instance, and `set_event_sink` on one leaves the other — the one actually
    running — with no renderer attached. The symptom is a run that prints
    nothing at all.
    """
    import argparse
    import signal
    if pipeline is None:                      # `python tui.py`
        import pipeline as pipeline_module
        pipeline = pipeline_module

    parser = argparse.ArgumentParser(description="Nurbs — natural-language CAD")
    parser.add_argument("--demo", action="store_true",
                        help="scripted run — no NVIDIA key or Fusion needed")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="show agent names, thoughts, scripts and errors")
    args = parser.parse_args()

    renderer = Renderer(verbose=args.verbose)
    pipeline.set_event_sink(renderer.handle)

    def on_sigint(_sig, _frame):
        # Mid-run, Ctrl-C is the Stop button: flip the cooperative cancel flag
        # instead of raising, so the run unwinds at its next checkpoint with
        # the Fusion document in a known state. Outside a run there is nothing
        # to cancel, so let the default KeyboardInterrupt reach the prompt.
        if renderer.running:
            llm.request_cancel()
        else:
            raise KeyboardInterrupt
    signal.signal(signal.SIGINT, on_sigint)

    clear_screen()
    banner()
    history: list[dict] = []
    while True:
        # No footer print here: the box's own toolbar carries it, pinned to the
        # bottom of the terminal, so it neither scrolls away nor gets reprinted
        # once per turn into the history.
        text = message_box(renderer)
        if text is None:
            break
        if not text:
            continue
        if text.startswith("/"):
            if not run_command(text, renderer):
                break
            continue

        renderer.reset()
        llm.reset_cancel()
        try:
            if args.demo:
                renderer.running = True
                run_demo(text, renderer.handle, pipeline)
            else:
                reply = pipeline.handle_input(text, history)
                if reply:
                    console.print()
                    for chunk in textwrap.wrap(_flat(reply), max(24, _width() - _INDENT - 2)):
                        console.print(Text(" " * (_INDENT + 2) + chunk, style=NORM))
                    console.print()
        except pipeline.PipelineCancelled:
            renderer.fail("Stopped.", mark="■")
        except pipeline.PipelineError as exc:
            renderer.fail(exc)
        except KeyboardInterrupt:
            renderer.fail("Stopped.", mark="■")
        except Exception as exc:  # noqa: BLE001 — top-level REPL guard
            renderer.fail(exc)
        finally:
            renderer.close()


if __name__ == "__main__":
    main()
