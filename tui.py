"""
Athena — the terminal UI.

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

import io
import itertools
import queue
import textwrap
import threading
import time
from pathlib import Path

from rich.box import ROUNDED
from rich.console import Console, Group
from rich.panel import Panel
from rich.live import Live
from rich.text import Text

import backend
import design_store
import edit_record
import exports
import filepicker
import keepawake
import llm

console: Console = llm.console

# Monochrome ramp. Rich resolves these against the terminal's own palette, so
# they stay legible on light and dark backgrounds alike.
BRIGHT = "bold bright_white"
NORM = "white"
DIM = "grey62"
FAINT = "grey42"
# The ONE place colour is allowed, and it is carrying information the greyscale
# ramp cannot: whether a stage grew the model or rolled part of it back. Every
# other distinction is still weight and dimming, so this stays readable as the
# only hue on screen.
GREEN = "green"
RED = "red"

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
    "A": (" █████╗ ",
          "██╔══██╗",
          "███████║",
          "██╔══██║",
          "██║  ██║",
          "╚═╝  ╚═╝"),
    "H": ("██╗  ██╗",
          "██║  ██║",
          "███████║",
          "██╔══██║",
          "██║  ██║",
          "╚═╝  ╚═╝"),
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

WORDMARK = "PROJECT ATHENA"


def _render_word(word: str) -> list[str]:
    """One word as banner rows. Unknown characters are skipped, not guessed."""
    rows = []
    for r in range(_BANNER_ROWS):
        rows.append("".join(_GLYPHS[ch][r] for ch in word if ch in _GLYPHS))
    return rows


def wordmark(text: str = WORDMARK, width: int | None = None) -> list[str]:
    """The banner, stacked onto two lines when one would not fit.

    ONE FACE, on purpose. A compact four-row face was added to force the title
    onto a single line at 80 columns, and was rejected: the six-row face IS the
    wordmark, and setting the same words in a lighter face to save two rows
    changes the brand to fit the window. `PROJECT ATHENA` needs 112 cells; a
    terminal at least that wide gets it on one line, and anything narrower
    stacks rather than restyling.

    Measured against the real summed glyph widths rather than a guessed
    character count, so editing a letter cannot silently reintroduce a wrap.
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
    "Research": "Research",
    # A later stage asking for one fact by name, rather than the brief-driven
    # pass above. Named apart because the two mean different things on screen:
    # the first is the run starting by looking the object up, the second is a
    # stage that has stopped, mid-plan, because it will not invent a number.
    "Research (requested)": "Look up",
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
    # The parametric fast path. Not an agent stage at all — one parameter
    # assignment and a Fusion recompute, with no model call anywhere in it.
    "Editing parameter": "Edit",
    # An amendment to a built design (CHANGES.md): the planner's edits, then a
    # build that keeps every step the edits did not touch.
    "Amending the plan": "Amend",
    # A change to a built part as changes to its recipe, replayed with no
    # model (REWIND.md).
    "Changing the part": "Rewind",
    "Undoing the last change": "Undo",
}

_INDENT = 2      # left margin, in spaces
#: Wide enough for `materialsPlanningAgent` (22), the longest name the
#: pipeline can put on the live row. At 15 it truncated four of the nine.
_LABEL_W = 22    # stage/agent column
_TIME_W = 7      # right-aligned elapsed column


#: Below this the stage-label column is shortened. A wrapped line is worse than
#: a truncated one: it breaks the column alignment for every row above it too.
NARROW = 52

#: The result column must keep at least this much or it says nothing useful,
#: and the elapsed column is dropped to protect it.
_MIN_RESULT = 20

#: What the chip costs a row beyond the plain grid: one trailing pad cell. The
#: LEADING pad takes the second of the two spaces after the mark, so the label
#: and the result both land in exactly the same columns as on a plain row —
#: a chipped row that shifted would make the settled list zigzag wherever a
#: stage happened to touch geometry.
_CHIP_W = 1

#: The chip's ink, per hue rather than one for both. ANSI green sits light in
#: essentially every theme and ANSI red sits dark, so a single foreground is
#: illegible on one of them: against the values those two slots usually carry,
#: white on green computes to 2.2:1 and black on red to 1.9:1 — both far under
#: any usable contrast, while the pairing below measures 9.7:1 and 10.8:1.
_CHIP_INK = {"green": "black", "red": "bright_white"}

#: Below this not even the stacked block face fits, so the wordmark falls back
#: to plain letterspaced text. The stacked form is 58 cells plus the margins.
TINY = 60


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


def _label_w(width: int) -> int:
    return _LABEL_W if width >= NARROW else max(8, _LABEL_W - 5)


def _row(mark: str, mark_style: str, label: str, body: str,
         body_style: str, right: str, label_style: str | None = None) -> Text:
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
    label_w = _label_w(width)
    chrome = _INDENT + 3 + label_w + 1
    timed = width - chrome - _TIME_W >= _MIN_RESULT
    room = max(6, width - chrome - (_TIME_W if timed else 0))
    text = _trim(body, room)
    line = Text(" " * _INDENT, no_wrap=True, overflow="crop")
    line.append(mark, style=mark_style)
    line.append("  ")
    line.append(_trim(label, label_w).ljust(label_w), style=label_style or NORM)
    line.append(text, style=body_style)
    if timed:
        line.append(" " * max(1, room - len(text) + 1))
        line.append(right.rjust(_TIME_W - 1), style=FAINT)
    return line


def fits_chip(width: int) -> bool:
    """Whether the box can be afforded without starving the result column.

    Dropped by *fitting*, exactly like the elapsed column, and it is the right
    thing to drop first: the tinted text underneath says the same thing, so a
    terminal too narrow for the box loses emphasis rather than information.
    """
    return width - (_INDENT + 3 + _label_w(width) + 1) - _CHIP_W >= _MIN_RESULT


def _chip(mark: str, label: str, body: str, right: str, tint: str) -> Text:
    """A settled stage drawn as one filled row in the tint colour.

    ONE line. A three-line version with rounded corners was built and backed
    out: it read as a box, but it tripled the height of every row that moved
    geometry, and a list that alternates one-line and three-line entries stops
    scanning as a list. What carries the meaning is the fill, not the corners.

    The grid is `_row`'s, so the label AND the result land in exactly the same
    columns as on the plain rows around them: the leading pad cell takes the
    second of the two spaces after the mark rather than adding a column. The
    mark and the clock stay OUTSIDE the fill — they are chrome, not what the
    stage did.
    """
    width = _width()
    label_w = _label_w(width)
    chrome = _INDENT + 3 + label_w + 1 + _CHIP_W
    timed = width - chrome - _TIME_W >= _MIN_RESULT
    room = max(6, width - chrome - (_TIME_W if timed else 0))
    text = _trim(body, room)
    ink = _CHIP_INK.get(tint, "black")
    line = Text(" " * _INDENT, no_wrap=True, overflow="crop")
    line.append(mark, style=tint)
    line.append(" ")
    line.append(" ", style=f"on {tint}")
    line.append(_trim(label, label_w).ljust(label_w),
                style=f"bold {ink} on {tint}")
    line.append(text, style=f"{ink} on {tint}")
    line.append(" ", style=f"on {tint}")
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

    def __init__(self, verbose: bool = False, live: bool = True) -> None:
        self.verbose = verbose
        # The full-screen shell draws the status row itself as part of its
        # layout, so rich's Live must stay out of the way: two things owning
        # the bottom of the screen is two things fighting over the same cells.
        self.live_enabled = live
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
        # Same counts, but scoped to the stage currently running, so the row it
        # settles into can say whether THAT action built or rolled back.
        self._stage_added = 0
        self._stage_removed = 0
        self.running = False

    # ── counters ─────────────────────────────────────────────────────────

    def reset(self) -> None:
        """New prompt, new totals. The counters are per-run by design."""
        llm.reset_tokens()
        self._added = self._removed = 0
        self._stage_added = self._stage_removed = 0
        self._timeline = None
        self._render_path = None
        self._run_started = time.monotonic()
        self._ended = 0.0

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
        """Elapsed run time beside the spend, because the two are read together.

        The clock keeps running after the run ends so the finished figure stays
        on screen — a total that reset to 0:00 the moment it finished would
        answer the question only while nobody was asking it.
        """
        tokens = f"~{llm.tokens_used():,} tokens"
        if not self._run_started:
            return tokens
        return f"{_clock(self._elapsed())}  ·  {tokens}"

    def _elapsed(self) -> float:
        if not self._run_started:
            return 0.0
        return (self._ended or time.monotonic()) - self._run_started

    # ── live region ──────────────────────────────────────────────────────

    def _live_group(self) -> Group:
        rows = []
        if self._label or self._agent:
            rows.append(_row(next(self._frames), BRIGHT,
                             self._agent or self._label, self._detail, DIM,
                             _clock(time.monotonic() - self._started)))
        rows.append(footer(self, running=True))
        return Group(*rows)

    def status_row(self) -> Text | None:
        """The spinner line, for a caller that renders it into its own layout."""
        if not (self._label or self._agent):
            return None
        return _row(next(self._frames), BRIGHT, self._agent or self._label,
                    self._detail, DIM, _clock(time.monotonic() - self._started))

    def _start_live(self) -> None:
        if not self.live_enabled:
            return
        if self._live is None:
            self._live = Live(console=console, refresh_per_second=8,
                              transient=True, get_renderable=self._live_group)
            self._live.start()

    def _stop_live(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None

    def _stage_tint(self) -> str | None:
        """Green when the stage added features, red when it removed any.

        A removal is the add-in rolling a failed script back, so it wins when
        both happened: the rollback is the part worth seeing. None means the
        stage touched no geometry and the row stays in the greyscale ramp,
        which keeps the colour meaningful rather than decorative.
        """
        if self._stage_removed:
            return RED
        if self._stage_added:
            return GREEN
        return None

    def _settle(self, mark: str, style: str, result: str = "") -> None:
        """Print the finished stage as one line, chipped if it moved geometry.

        Only settled rows are tinted. The live row is still running, so its
        counters are still moving — colouring it would have the row change
        meaning under the user while they read it.
        """
        if not self._label:
            return
        tint = self._stage_tint()
        clock = _clock(time.monotonic() - self._started)
        if tint and fits_chip(_width()):
            console.print(_chip(mark, self._label, result, clock, tint))
        else:
            console.print(_row(mark, tint or style, self._label, result,
                               tint or DIM, clock, label_style=tint))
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

    def _on_context(self, ev: dict) -> None:
        pass        # a gauge for the Mac app; the terminal has no place for it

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
        self._stage_added = self._stage_removed = 0
        self._agent = str(ev.get("agent", "")) or self._label
        self._detail = ""
        self._started = time.monotonic()
        self._start_live()
        self._v(f"agent: {ev.get('agent', '?')}")

    def _on_pipeline_done(self, ev: dict) -> None:
        self._ended = time.monotonic()
        # A run that did not meet its acceptance list is not a finished one,
        # and the row that closes it must not look like one (MAX-44).
        ended = str(ev.get("ended") or "completed")
        finished = ended == "completed"
        self._settle("✓" if finished else "✗", NORM if finished else BRIGHT,
                     "" if finished else ended)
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

    def _on_source(self, ev: dict) -> None:
        """One page the researcher read — or could not.

        Shown while the stage is still live, because fetching is the part of a
        research stage that visibly takes time and a stage row with nothing
        under it reads as a hang. The URL is the useful half: a user who linked
        a page wants to see that page go past.
        """
        url = _flat(str(ev.get("url", "")))
        if ev.get("ok"):
            self._note(f"read {url}", "·")
        else:
            self._note(f"could not read {url} — {_flat(str(ev.get('error', '')))}", "·")

    def _on_photo(self, ev: dict) -> None:
        """The product photo the researcher was shown, or why it wasn't."""
        if ev.get("ok"):
            size = f"{ev.get('width', '?')}×{ev.get('height', '?')}"
            self._note(f"photo {size} from {_flat(str(ev.get('url', '')))}", "·")
        else:
            self._note(f"no photo — {_flat(str(ev.get('error', '')))}", "·")

    def _on_research(self, ev: dict) -> None:
        verified = int(ev.get("verified") or 0)
        unverified = int(ev.get("unverified") or 0)
        if ev.get("skipped") and not (verified or unverified):
            self._settle("·", DIM, "nothing to look up")
            self._v(str(ev["skipped"]))
            return
        # Kept short so the subject beside it survives the result column: at
        # "3 facts verified, 1 unverified" the counts pushed the object's own
        # name off the row, and the name is what tells the user it found the
        # right thing at all.
        detail = (f"{verified}/{verified + unverified} verified" if unverified
                  else _plural(verified, "fact") + " verified")
        subject = _flat(str(ev.get("subject") or ""))
        self._settle("✓" if verified else "!", NORM if verified else BRIGHT,
                     f"{subject} · {detail}" if subject else detail)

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

    def _on_build_out_of_time(self, ev: dict) -> None:
        # The third way a build ends early, and it needed its own row rather
        # than riding on build_stalled: that one says "going in circles", which
        # is precisely what this build was NOT doing. It was working, and it
        # was stopped so the run would have clock left to review the part.
        # Reading it as a stall tells the user their design is impossible when
        # what actually happened is that it ran late.
        self._settle("!", BRIGHT, "stopped — saving time to review")
        if ev.get("reason"):
            self._note(str(ev["reason"]), "·")

    def _on_tool(self, ev: dict) -> None:
        step = ev.get("step")
        self._detail = f"step {step}" if step else ""
        self._v(f"[{step}] {ev.get('tool', '')}")

    def _on_script(self, ev: dict) -> None:
        # Deliberately nothing. The generated Fusion code is in
        # self_correction_logs/, which is where it is actually readable; a line
        # of it in the transcript is noise a user cannot act on, and the whole
        # script is worse. `-v` shows the ERROR when one fails, not the source.
        return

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
                    self._stage_added += change
                elif change < 0:
                    self._removed += -change
                    self._stage_removed += -change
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

    def _on_edit(self, ev: dict) -> None:
        # The diff of the change just made (`edit_record`): what the recipe
        # gained, lost and changed, and the part's size before and after. The
        # app draws Accept / Reject under it; the terminal says it, and the
        # edit stays in force until the user carries on or says "undo".
        edit = ev.get("edit") or {}
        diff = edit.get("diff") or {}
        self._note(f"edit {edit.get('id', '')}: {diff.get('summary', '')}", "Δ")
        for action in (diff.get("actions") or [])[:8]:
            self._v(str(action.get("line", "")))

    def _on_edit_history(self, ev: dict) -> None:
        # The edit list after a decision. The terminal has nothing to redraw.
        pass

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
        self._ended = time.monotonic()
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
        console.print(Text(" " * _INDENT + " ".join(WORDMARK), style=BRIGHT))
    else:
        for row in wordmark(width=width):
            console.print(Text(" " * _INDENT + row, style=BRIGHT))
    console.print()
    subtitle = SUBTITLE if width >= len(SUBTITLE) + _INDENT * 2 else SUBTITLE_TINY
    if width >= len(subtitle) + _INDENT * 2:
        console.print(Text(" " * _INDENT + subtitle, style=FAINT))
    # Which host is serving, gated on fitting exactly as above. This function
    # and `_banner_renderable` are two drawings of one banner, so a line added
    # to one and not the other is a difference between the two front ends —
    # `test_providers` asserts both carry it.
    host = llm.ACTIVE.short()
    if width >= len(host) + _INDENT * 2:
        console.print(Text(" " * _INDENT + host, style=FAINT))
    if width >= len(subtitle) + _INDENT * 2:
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
        "rule": "#3a3a3a",
        # The slash menu. Greyscale, with the selected row carried by contrast
        # rather than hue, so it matches the rest of the UI.
        "completion-menu": "bg:#1c1c1c #9e9e9e",
        "completion-menu.completion": "bg:#1c1c1c #9e9e9e",
        "completion-menu.completion.current": "bg:#4e4e4e bold #ffffff",
        "completion-menu.meta.completion": "bg:#1c1c1c #6c6c6c",
        "completion-menu.meta.completion.current": "bg:#4e4e4e #d0d0d0",
        "scrollbar.background": "bg:#1c1c1c",
        "scrollbar.button": "bg:#5f5f5f",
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
    # Two horizontal rules bracketing the caret, the same shape the full-screen
    # shell draws — the fallback should look like the same component, not a
    # different one. The closing rule can only be printed once the line is
    # submitted, which is the whole reason prompt_toolkit is preferred.
    rule = "─" * max(8, _width() - _INDENT * 2)
    pad = " " * _INDENT
    console.print(Text(pad + rule, style=FAINT))
    try:
        text = console.input(f"{pad}[{BRIGHT}]›[/] ").strip()
    except (EOFError, KeyboardInterrupt):
        text = None
    console.print(Text(pad + rule, style=FAINT))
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
        pad = " " * _INDENT
        hint, delta, tokens = _layout_footer(
            *_footer_parts(renderer, running=False), width - _INDENT * 2)
        gap = max(2, (width - _INDENT * 2) - len(hint) - len(delta) - len(tokens))
        left = max(1, gap // 2)
        return FormattedText([
            ("", pad),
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

def run_demo(text: str, sink, pipeline, session=None) -> None:
    """The scripted run. *session*, when given, is the design the demo belongs
    to: its edit is written into `session.edits` as a real one is, so the app's
    Accept and Reject on it reach `pipeline.decide_edit` (which records the
    decision and, for a demo edit, replays nothing: there is no part)."""
    def step(delay, event):
        time.sleep(delay)
        # The real checkpoint, not a hand-rolled copy of its cancel check —
        # which is what makes `/pause` reachable from --demo too: nothing
        # else in this scripted sequence goes through the pipeline at all.
        llm.raise_if_cancelled()
        sink(event)

    state1 = {"design_name": "Athena Demo", "bodies": [], "sketches": [],
              "parameters": [], "timeline": []}
    state2 = {
        "design_name": "Athena Demo",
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

    def timeline(*names):
        """state2 with a different timeline. Its LENGTH is the whole point.

        The `+N −M` counter and the colour of each settled row are both read
        off it, so a demo that never moves it can only ever draw grey rows —
        which is exactly what it did, leaving the red chip unreachable by the
        one way CLAUDE.md documents for verifying the UI.
        """
        return {**state2,
                "timeline": [{"name": n, "entity_type": "Feature"}
                             for n in names]}

    step(0.2, {"kind": "pipeline_start", "brief": text})
    step(0.3, {"kind": "state", "state": state1, "state_text": ""})

    # Research runs first, and only on a brief that names something real. The
    # demo always shows it: it is the one stage a user can watch fetch things,
    # and a page that fails to load is as ordinary as one that works, so both
    # rows have to be reachable by the documented way of checking the UI.
    step(0.5, {"kind": "stage", "label": "Research", "agent": "researchAgent"})
    step(0.4, {"kind": "thought", "text": "The brief links a product page — reading it before specifying anything."})
    step(0.5, {"kind": "source", "url": "https://example.com/parts/bracket-40",
               "title": "40 mm angle bracket", "ok": True, "chars": 4820})
    step(0.4, {"kind": "photo", "url": "https://example.com/img/bracket-40.jpg",
               "ok": True, "width": 1024, "height": 768})
    step(0.4, {"kind": "source", "url": "https://example.com/datasheet.pdf",
               "ok": False, "error": "not a text page (application/pdf)"})
    step(0.5, {"kind": "research", "subject": "40 mm steel angle bracket",
               "verified": 3, "unverified": 1, "skipped": "",
               "sources": ["https://example.com/parts/bracket-40"]})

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
    llm.raise_if_cancelled()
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

    # ONE tool call, THREE scripts — the shape `run_actions` puts on screen and
    # the one the transcript had never been asked to draw. Every other turn in
    # this demo is one tool event followed by one script and one result, so a
    # renderer that quietly assumed that pairing would look perfectly healthy
    # here and break the moment a real marked plan batched its steps. The step
    # number stays 2 across all three on purpose: it is the MODEL CALL that is
    # numbered, which is the whole point of the tool.
    step(0.4, {"kind": "tool", "agent": "geometryAgent",
               "tool": "run_actions", "step": 2})
    step(0.3, {"kind": "thought",
               "text": "The plan marks the next three steps, so run them together."})
    for _code, _out, _built in (
        ("run_action user_parameters "
         "{'names': 'length, width, thick', 'values_mm': '40, 20, 5'}",
         "length = 40 mm (reads back 40)", ("Base", "Extrude1", "Params")),
        ("run_action chamfer_edges "
         "{'body_name': 'Bracket', 'distance_mm': 1, 'where': 'bottom'}",
         "chamfered 4 edges at 1 mm; faces 14 -> 18",
         ("Base", "Extrude1", "Params", "Chamfer1")),
        ("run_action fillet_edges "
         "{'body_name': 'Bracket', 'radius_mm': 2, 'where': 'top'}",
         "filleted 4 edges at 2.0 mm; faces 18 -> 22",
         ("Base", "Extrude1", "Params", "Chamfer1", "Fillet1"))):
        step(0.15, {"kind": "script", "agent": "geometryAgent", "code": _code})
        step(0.35, {"kind": "script_result", "ok": True, "stdout": _out,
                    "error": None})
        step(0.15, {"kind": "state", "state": timeline(*_built),
                    "state_text": ""})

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
    # A failed script does not always leave the timeline where it found it:
    # attempt 1 gets its sketch in before the cut fails, and the add-in's
    # rollback on attempt 2 takes that stray sketch back out again. That fall
    # is the only thing that produces a red row, so the demo has to contain one
    # — otherwise the removal half of the UI can be broken without --demo
    # showing it.
    _built = ("Base", "Extrude1", "Params", "Chamfer1", "Fillet1")
    rolled = {3: _built + ("HoleSketch",), 4: _built}
    for i, err in enumerate(hole_errors, start=3):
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
        if i in rolled:
            step(0.15, {"kind": "state", "state": timeline(*rolled[i]),
                        "state_text": ""})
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
    step(0.2, {"kind": "state", "state": timeline(
        "Base", "Extrude1", "HoleSketch2", "Cut1"), "state_text": ""})
    step(0.3, {"kind": "render"})
    step(0.3, {"kind": "build_done", "agent": "geometryAgent", "phase": "geometry",
               "summary": "Added the second mounting hole."})
    step(0.5, {"kind": "stage", "label": "Reviewing geometry", "agent": "analysisAgent"})
    step(0.6, {"kind": "verdict", "phase": "geometry", "passed": True, "issues": []})

    step(0.6, {"kind": "stage", "label": "Material planning", "agent": "materialsPlanningAgent"})
    step(0.5, {"kind": "materials_plan", "material": "PLA Plastic", "process": "3d_print",
               "rationale": "Light non-structural bracket; PLA prints cleanly at 5 mm walls."})

    step(0.6, {"kind": "stage", "label": "Building materials", "agent": "materialsPlanningAgent"})
    step(0.3, {"kind": "script", "agent": "materialsPlanningAgent",
               "code": "target = 'PLA Plastic'\n"
                       "for i in range(app.materialLibraries.count):\n"
                       "    found = app.materialLibraries.item(i).materials.itemByName(target)\n"
                       "for b in root.bRepBodies: b.material = found"})
    step(0.6, {"kind": "script_result", "ok": True, "stdout": "Applied PLA Plastic to Bracket", "error": None})
    step(0.3, {"kind": "render"})

    # A change to the finished part, shown as the diff it is (`edit_record`):
    # a hole made wider and a fillet added, with the part measured before and
    # after. This is what the app puts Accept and Reject under, and the one
    # edit event --demo can reach without a CAD.
    demo_args = {"names": ["length", "width", "thick"], "values_mm": [40, 20, 5]}
    demo_hole = {"body_name": "Bracket", "center_x_mm": 15, "center_y_mm": 0,
                 "dia_mm": 4, "more_centers_mm": [[-15, 0]]}
    before_recipe = [
        {"action": "user_parameters", "args": demo_args, "plan_step": 1},
        {"action": "extrude_rectangle", "plan_step": 2,
         "args": {"body_name": "Bracket", "length_mm": "length",
                  "width_mm": "width", "height_mm": "thick"}},
        {"action": "hole", "args": demo_hole, "plan_step": 3}]
    after_recipe = [
        before_recipe[0], before_recipe[1],
        {"action": "hole", "args": {**demo_hole, "dia_mm": 5}, "plan_step": 3},
        {"action": "fillet_edges", "plan_step": 4,
         "args": {"body_name": "Bracket", "radius_mm": 2, "where": "top"}}]
    wider = {**state2, "bodies": [{**state2["bodies"][0], "volume_cm3": 11.9,
                                   "through_holes": 2}]}
    record = edit_record.new_record(
        n=len(getattr(session, "edits", None) or []) + 1, kind="rewind",
        request="make the mounting holes 5 mm and round the top edges",
        faces=[], before_recipe=before_recipe, before_plan=None,
        after_recipe=after_recipe, before_state=state2, after_state=wider)
    record["demo"] = True
    if session is not None:
        edit_record.begin(session.edits, record)
    step(0.4, {"kind": "edit", "edit": edit_record.public(record),
               "edits": edit_record.history(getattr(session, "edits", None)
                                            or [record])})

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
# `Shell` runs the pipeline on a worker thread, so the input stays live and
# `/stop` is genuinely typeable mid-run. Ctrl-C is bound to the same cancel
# rather than raising KeyboardInterrupt, so both routes end a run the same way.
# In the line-based fallback there is no prompt during a run and Ctrl-C is the
# only route — which is why the two are kept as equals rather than one being
# documented as the real one.

# `/image` opens the desktop's own file dialog. The parameter it fills has
# existed since the reference photo landed and nothing ever filled it: the TUI
# called `handle_input(text, history)`, which called `run_pipeline(brief)` with
# no photo, so on a "make me this" request the reviewers' WANTED cell was empty
# on every run. See filepicker.py for why the dialog is an enhancement rather
# than a dependency, and why `/image <path>` has to keep working without one.
#
# `/awake` runs `caffeinate` for the length of the run. A build measured in
# CLAUDE.md at 36–61 minutes, spent idle at the keyboard waiting on a gateway
# that queues for minutes, is longer than any default sleep timer — and a
# machine that sleeps mid-run takes the run with it. It is released when the
# run ends, on `/awake off`, and on the way out (`/exit`, ctrl-c), because a
# keep-awake still holding after the thing it was protecting has finished is
# worse than none at all: the machine just stops sleeping and nothing says why.
# See keepawake.py, which is `filepicker.py`'s bargain again — an enhancement
# that says so plainly on a machine with no `caffeinate` to run.

# `/pause` holds a run rather than ending it, the way `/stop` does. It sets
# `llm._pause_flag`, which `llm.raise_if_cancelled` — already the checkpoint
# every loop and stage boundary in `pipeline.py` calls — blocks on before it
# ever gets to the cancel check, so a hold takes effect at every checkpoint a
# stop already reaches without a second set of call sites. `/stop` still wins:
# requesting it while paused ends the run rather than waiting on a resume that
# may never come. The wait credits its own seconds back to the run's
# wall-clock budget (`pipeline._credit_pause`), the same trade `ask_user`
# already makes, so a run held for a while does not come back to a budget it
# has already spent just sitting there.

COMMANDS: dict[str, str] = {
    "/image": "attach a reference photo — opens a file picker",
    "/cad":   "build in Athena's own CAD or in Fusion — /cad athena, /cad fusion",
    "/export": "save the part as a file — /export step, /export stl, /export 3mf",
    "/save":  "save the design as a .athena file — /save, or /save <folder>",
    "/open":  "open a .athena file and rebuild it — /open Mug.athena",
    "/awake": "keep the machine awake until the run ends",
    "/pause": "hold the current run — /pause again to resume",
    "/stop":  "stop the current run",
    "/clear": "clear the screen",
    "/exit":  "quit",
}

#: `/image` arguments that DETACH rather than attach. A photo stays attached
#: across runs — a follow-up ("make it taller") is about the same object, and
#: dropping the reference there would silently change what the run is working
#: from — so there has to be a way to say "not this one any more".
CLEAR_WORDS = {"clear", "none", "off", "remove", "-"}

#: `/awake` arguments that RELEASE rather than hold. The same vocabulary as
#: `/image`, plus the word this project has already taught the user for ending
#: something: `/awake stop` is what a hand types after `/stop`.
AWAKE_OFF_WORDS = CLEAR_WORDS | {"stop"}

#: `/pause` arguments that RESUME rather than hold. Bare `/pause` toggles, but
#: an explicit word is what lets someone resume without first checking which
#: state they are in — the same reason `/awake off` exists beside bare
#: `/awake` rather than making that one a toggle too.
PAUSE_OFF_WORDS = CLEAR_WORDS | {"resume", "go"}


class Attachment:
    """The reference photo the next run will carry.

    One object rather than a bare `Path` on the Shell, because the line-based
    fallback needs the same state and `run_command` returns a quit flag. Both
    front ends hold one of these and hand `.path` to `pipeline.handle_input`.
    """

    def __init__(self) -> None:
        self.path: Path | None = None
        #: What the user picked, for saying so — `.path` may be the normalised
        #: copy at llm.REFERENCE_PATH, whose name means nothing to them.
        self.source: str = ""

    def clear(self) -> None:
        self.path = None
        self.source = ""


def _line(text: str, style: str = FAINT) -> Text:
    """One indented note, in the column every other note lands in."""
    return Text(" " * (_INDENT + 2) + text, style=style)


def attach_image(arg: str, attachment: Attachment) -> Text:
    """Apply an `/image` argument that names a path (or clears). Never opens a dialog.

    Split from the dialog on purpose: this half is instant and safe to run on
    the UI thread, while `filepicker.pick_image()` blocks for as long as the
    user browses and has to go on a worker thread in the full-screen shell.
    """
    arg = arg.strip()
    if arg.lower() in CLEAR_WORDS:
        if attachment.path is None:
            return _line("no reference photo is attached.")
        attachment.clear()
        return _line("reference photo detached.")
    return say_attached(filepicker.attach(arg, llm.REFERENCE_PATH), attachment)


def say_attached(result, attachment: Attachment) -> Text:
    """Record a validated attachment and return the line that reports it.

    The name shown is the one the USER chose, not `result.path.name` — that is
    normally the normalised copy at `llm.REFERENCE_PATH`, so reporting it would
    answer "attached what?" with `reference_photo.png` every single time.
    """
    if result.error:
        return _line(result.error)
    attachment.path = Path(result.path)
    attachment.source = result.source or Path(result.path).name
    detail = f" — {result.note}" if result.note else ""
    return (Text(" " * (_INDENT + 2))
            .append("attached ", style=DIM)
            .append(attachment.source, style=NORM)
            .append(detail, style=FAINT)
            .append("\n" + " " * (_INDENT + 2)
                    + "it goes to the next run as the reference photo "
                      "(/image clear to detach)", style=FAINT))


def no_picker_line(reason: str) -> Text:
    """Every dialog failure ends the same way: a typed path still works."""
    return (Text(" " * (_INDENT + 2))
            .append(reason + "\n", style=FAINT)
            .append(" " * (_INDENT + 2)
                    + "pass a path instead: /image ~/photo.jpg", style=FAINT))


def pick_and_attach(attachment: Attachment) -> Text:
    """Open the dialog, validate what comes back, and return the line to show.

    BLOCKS for as long as the user browses, which is why the two front ends
    call it differently — the line-based one directly, the full-screen one on a
    worker thread so the pinned layout keeps redrawing behind the dialog.

    A cancel is reported as a cancel and changes nothing. Dismissing the dialog
    is how a user says "not that one", and clearing an already-attached photo
    on the way out would make the escape key destructive.
    """
    picked = filepicker.pick_image()
    if picked.cancelled:
        return _line("cancelled — nothing attached.")
    if picked.error:
        return no_picker_line(picked.error)
    return say_attached(filepicker.attach(picked.path, llm.REFERENCE_PATH),
                        attachment)


def run_awake(arg: str, keeper: keepawake.Keeper) -> Text:
    """Apply an `/awake` argument, and return the line that reports it.

    Both front ends call this rather than each spelling out the same three
    branches, for the reason `attach_image` exists: `/image` was written twice
    and the two copies were one edit away from disagreeing about what the
    command does.

    An argument that is neither empty nor a release word is REFUSED rather than
    read as bare `/awake`. Taking `/awake 20m` as "hold it indefinitely" would
    answer a request for a timeout by silently doing something else, and this
    command's whole contract is about when it lets go.
    """
    arg = arg.strip().lower()
    if arg in AWAKE_OFF_WORDS:
        return _line(keeper.stop().message)
    if arg:
        return _line(f"unknown argument {arg!r} — /awake, or /awake off")
    result = keeper.start()
    line = _line(result.message)
    if result.active:
        line.append("\n" + " " * (_INDENT + 2)
                    + "released when the run ends (/awake off to do it now)",
                    style=FAINT)
    return line


def run_pause(arg: str, running: bool) -> Text:
    """Apply a `/pause` argument, and return the line that reports it.

    Both front ends call this rather than each spelling out the branches, the
    reason `attach_image` and `run_awake` exist: a command written twice is
    one edit away from the two copies disagreeing.

    Refused while nothing is running, the same as `/stop` — there is no run
    to hold, and `llm.request_pause()` would just set a flag the next run's
    own `reset_cancel()` clears unread. Bare `/pause` TOGGLES rather than only
    ever holding, so the same command both starts and ends a hold; an explicit
    word from `PAUSE_OFF_WORDS` resumes without the caller needing to know
    which state they are already in, the same escape hatch `/awake off` gives
    beside bare `/awake`.
    """
    if not running:
        return _line("nothing is running.")
    arg = arg.strip().lower()
    if arg and arg not in PAUSE_OFF_WORDS:
        return _line(f"unknown argument {arg!r} — /pause, or /pause off")
    if arg in PAUSE_OFF_WORDS:
        if not llm.pause_requested():
            return _line("not paused.")
        llm.resume()
        return _line("resumed.")
    if llm.pause_requested():
        llm.resume()
        return _line("resumed.")
    llm.request_pause()
    return _line("holding — will pause at the next checkpoint "
                "(/pause again, or /pause off, to resume)")


def release_awake(keeper: keepawake.Keeper) -> Text | None:
    """Let the machine sleep again now the run is over.

    Returns None when nothing was being held. Reporting a release that did not
    happen would put a line about `caffeinate` at the end of every run a user
    never asked to stay awake for, which is the kind of output this UI's own
    rule — if a user could not act on it, it belongs behind verbose — exists to
    keep out.
    """
    result = keeper.stop()
    return _line(result.message) if result.changed else None


# `/cad` is the terminal's half of the picker the Mac app has in its message
# box. One command with an argument, as often typed to ASK which of the two
# CADs is in use as to change it. Bare `/cad` answers that and changes nothing.

def run_cad(arg: str, running: bool) -> Text:
    """Apply `/cad`, and return the lines that report it.

    Both front ends call this, and the decision itself is `backend.choose`,
    which the Mac app's bridge calls too: refused mid-run, refused for a CAD
    it has never heard of, and refused for Athena's own on a machine with
    none. Only the wording is this function's.
    """
    words = arg.split()
    if not words:
        other = backend.FUSION if backend.is_kernel() else backend.KERNEL
        return (_line(f"building in {backend.title()}", NORM)
                .append("\n" + " " * (_INDENT + 2)
                        + f"/cad {backend.WORDS[other][0]} builds in "
                        f"{backend.title(other)} instead", style=FAINT))
    choice = backend.choose(words[0], running=running)
    if not choice.ok:
        return (Text(" " * (_INDENT + 2))
                .append("not switched — " + choice.message + "\n", style=FAINT)
                .append(" " * (_INDENT + 2)
                        + f"still building in {backend.title(choice.backend)}",
                        style=FAINT))
    if not choice.changed:
        return _line(f"already building in {backend.title(choice.backend)}.")
    line = _line(f"now building in {backend.title(choice.backend)}", NORM)
    # What the switch asks of the user, which is the one thing that differs:
    # one CAD needs nothing opened and the other needs Fusion and its add-in.
    line.append("\n" + " " * (_INDENT + 2)
                + ("nothing else has to be open."
                   if choice.backend == backend.KERNEL else
                   "open Fusion and run the Athena Action Runner add-in."),
                style=FAINT)
    return line


# `/export` writes the part beside where the user is: there is no project
# folder in the terminal, so that is the working directory. What a file is
# called and when one is refused is `exports.export`, which the Mac app's
# File > Export asks as well.

def run_export(arg: str, running: bool, sess=None) -> Text:
    """Apply `/export [step|stl|3mf]`, and return the lines that report it.

    *sess* is the design the terminal's conversation is about
    (`pipeline.get_session()`): its name names the file, and its snapshot is
    what says the kernel still holds its part.
    """
    words = arg.split()
    result = exports.export(words[0] if words else "", sess=sess,
                            running=running)
    if not result.ok:
        return _line("not exported — " + result.message)
    return _line(result.message, NORM)


# `/save` and `/open` are the design file (DESIGN_FILES.md). A design the
# terminal saves goes to the folder it names, else `~/Documents/Athena`: there
# is no project folder here. What a file holds, when a save is refused and what
# an open says are `design_store`, which the Mac app asks as well.

def run_save(arg: str, running: bool, sess=None) -> Text:
    """Apply `/save [folder]`, and return the lines that report it."""
    if sess is None:
        return _line("not saved — there is no design yet")
    folder = arg.strip() or None
    result = design_store.save(sess, folder=folder, running=running)
    if not result.ok:
        return _line("not saved — " + result.message)
    return _line(result.message, NORM)


def save_after_turn(pipeline_module) -> Text | None:
    """The line to show after a turn that left a part, or None.

    The design is written to its `.athena` file when a turn ends
    (DESIGN_FILES.md). Silent when nothing was written because nothing
    changed, and silent for a design with no recipe yet.
    """
    try:
        sess = pipeline_module.get_session()
        if not backend.is_kernel() or not sess.recipe:
            return None
        result = design_store.save(sess)
    except Exception as exc:        # noqa: BLE001 — a save must not end the turn
        return _line(f"not saved — {exc}")
    if result.wrote:
        return _line(result.message, NORM)
    return None if result.ok else _line("not saved — " + result.message)


def run_open(arg: str, running: bool) -> Text:
    """Apply `/open <file>`, and return the lines that report it."""
    path = arg.strip()
    if not path:
        return _line("open which file? /open Mug.athena")
    if running:
        return _line("not opened — wait for the run to finish, or /stop it")
    result = design_store.open_file(path)
    if not result.ok:
        return _line("not opened — " + result.message)
    return _line(result.message, NORM)


def _slash_completer():
    """Completions for `/`-prefixed input, and nothing otherwise.

    Returning nothing the moment the text stops starting with `/` is what makes
    the menu vanish when the slash is deleted — prompt_toolkit closes it as
    soon as a completion pass yields no candidates, so there is no dismissal to
    implement.

    It closes on the first SPACE for the same reason, and that became load-
    bearing with `/image`: it is the first command that takes an argument, and
    every completion carries `start_position=-len(text)`, so arrowing into a
    menu still open over `/image ~/photos/mug.jpg` replaces the whole line with
    `/image` and silently eats the path. Once a space has been typed the
    command is already chosen and there is nothing left to complete.
    """
    from prompt_toolkit.completion import Completer, Completion

    class _Slash(Completer):
        def get_completions(self, document, complete_event):
            text = document.text_before_cursor
            if not text.startswith("/") or " " in text:
                return
            for name, blurb in COMMANDS.items():
                if name.startswith(text.split()[0] if text.strip() else "/"):
                    yield Completion(name, start_position=-len(text),
                                     display=name, display_meta=blurb)

    return _Slash()


def run_command(name: str, renderer: Renderer,
                attachment: Attachment | None = None,
                keeper: keepawake.Keeper | None = None,
                pipeline=None) -> bool:
    """Handle a slash command. Returns False when the user wants to quit.

    *pipeline* is the running pipeline module, passed in for the reason
    `main` gives; `/export` reads the conversation's design from it.
    """
    text = name
    name = text.split()[0].lower()
    if name in {"/exit", "/quit"}:
        return False
    if name == "/image":
        attachment = attachment if attachment is not None else Attachment()
        arg = text[len(text.split()[0]):]
        if arg.strip():
            console.print(attach_image(arg, attachment))
        elif filepicker.available() is None:
            # Asked BEFORE announcing the picker: over SSH there is no display
            # to open a window on, and "opening the file picker..." followed by
            # "there is no file picker" is a worse answer than the second line
            # on its own.
            console.print(no_picker_line("no file picker on this machine"))
        else:
            # Blocking here is correct: there is no pinned layout to freeze,
            # and the dialog is modal to the user anyway.
            console.print(_line("opening the file picker..."))
            console.print(pick_and_attach(attachment))
    elif name == "/cad":
        console.print(run_cad(text[len(text.split()[0]):], renderer.running))
    elif name == "/export":
        console.print(run_export(text[len(text.split()[0]):], renderer.running,
                                 pipeline.get_session() if pipeline else None))
    elif name == "/save":
        console.print(run_save(text[len(text.split()[0]):], renderer.running,
                               pipeline.get_session() if pipeline else None))
    elif name == "/open":
        console.print(run_open(text[len(text.split()[0]):], renderer.running))
    elif name == "/awake":
        keeper = keeper if keeper is not None else keepawake.Keeper()
        console.print(run_awake(text[len(text.split()[0]):], keeper))
    elif name == "/pause":
        console.print(run_pause(text[len(text.split()[0]):], renderer.running))
    elif name == "/clear":
        clear_screen()
        banner()
    elif name == "/stop":
        if renderer.running:
            llm.request_cancel()
        else:
            console.print(Text(" " * (_INDENT + 2) + "nothing is running.", style=FAINT))
    else:
        console.print(Text(" " * (_INDENT + 2) + f"unknown command {name}",
                           style=FAINT))
    return True




# ═══════════════════════════════════════════════════════════════════════════
# The full-screen shell
# ═══════════════════════════════════════════════════════════════════════════
#
# The app owns the whole screen, which is the only way to satisfy two things
# that line-based output cannot:
#
#   * THE INPUT SITS AT THE BOTTOM OF THE WINDOW, not after whatever was last
#     printed. Printing the box each turn put it wherever the transcript
#     happened to end, and left a dead copy behind every time.
#   * YOU CANNOT SCROLL OUT OF THE UI. The alternate screen buffer has no
#     scrollback, so the wheel cannot reach the shell session underneath.
#     Clearing the scrollback with ESC[3J was the earlier attempt and it does
#     not hold: the app keeps printing, the terminal keeps saving, and by the
#     end of a run there is plenty above the banner to scroll to.
#
# The transcript follows the tail and PgUp/PgDn scroll back through it, so
# owning the screen costs nothing that the terminal's own scrollback was doing.
#
# ONE INPUT, ALWAYS. A clarifying question does not open a second prompt — the
# question is printed into the transcript and `_ask` blocks on the same box the
# user is already looking at.
#
# The pipeline runs on a worker thread so the input stays live while it works.
# That is what finally makes `/stop` typeable mid-run.

def _ansi(renderable, width: int) -> str:
    """Render a rich object to an ANSI string prompt_toolkit can display."""
    buf = io.StringIO()
    Console(file=buf, force_terminal=True, color_system="standard",
            width=max(20, width), soft_wrap=False).print(renderable)
    return buf.getvalue().rstrip("\n")


class Shell:
    """Transcript above, one input pinned below."""

    def __init__(self, pipeline, verbose: bool = False, demo: bool = False):
        self.pipeline = pipeline
        self.demo = demo
        self.history: list[dict] = []
        self.lines: list[str] = []      # transcript, one ANSI string per line
        self.scroll = 0                 # lines scrolled back from the tail
        self.answers: queue.Queue = queue.Queue()
        self.awaiting = False           # a pause is waiting on the input
        self.worker: threading.Thread | None = None
        self.app = None
        #: The reference photo `/image` attached, carried into every run until
        #: it is cleared. `run_pipeline` says so in the transcript each time.
        self.attachment = Attachment()
        #: True while the file dialog is open. A run must not start under it —
        #: see `submit`.
        self.picking = False
        #: The `caffeinate` `/awake` holds. Released in `_run`'s finally, so a
        #: run that ended any way at all — done, stopped, cancelled, failed —
        #: lets the machine sleep again.
        self.awake = keepawake.Keeper()

        # The renderer prints into a buffer this app draws, rather than to the
        # terminal — otherwise its output would land underneath the layout.
        self._buf = io.StringIO()
        # Width is re-set from the real terminal before every render (see
        # `_capture`). Fixed at 80 it ignored the window entirely, which is why
        # the UI looked narrow on a wide screen and why long agent names were
        # cut off with room to spare.
        self._console = Console(file=self._buf, force_terminal=True,
                                color_system="standard", width=80,
                                soft_wrap=False)
        self.renderer = Renderer(verbose=verbose, live=False)

    # ── transcript ───────────────────────────────────────────────────────

    def _capture(self, ev: dict) -> None:
        """Event sink: render through the buffered console, then redraw."""
        self._console.width = max(20, self._width())
        global console
        was, llm_was = console, llm.console
        console = llm.console = self._console
        try:
            self.renderer.handle(ev)
        finally:
            console, llm.console = was, llm_was
        self._drain()
        self.invalidate()

    def _drain(self) -> None:
        text = self._buf.getvalue()
        if not text:
            return
        self._buf.seek(0)
        self._buf.truncate(0)
        # rich terminates every print with a newline; splitting on it as-is
        # yields a trailing "" per call and double-spaces the whole transcript.
        if text.endswith("\n"):
            text = text[:-1]
        self.lines.extend(text.split("\n"))
        self.scroll = 0                 # new output pulls the view back to the tail

    def say(self, renderable) -> None:
        """Put something into the transcript directly."""
        self.lines.extend(_ansi(renderable, self._console.width).split("\n"))
        self.scroll = 0
        self.invalidate()

    def invalidate(self) -> None:
        if self.app is not None:
            try:
                self.app.invalidate()
            except Exception:           # noqa: BLE001 — redraw must never raise
                pass

    # ── the panes ────────────────────────────────────────────────────────

    def _visible(self, height: int) -> str:
        end = len(self.lines) - self.scroll
        return "\n".join(self.lines[max(0, end - height):end])

    def _transcript_fragments(self):
        from prompt_toolkit.formatted_text import ANSI
        from prompt_toolkit.application.current import get_app
        try:
            height = max(1, get_app().output.get_size().rows - 4)
        except Exception:               # noqa: BLE001 — before the app exists
            height = 20
        return ANSI(self._visible(height))

    def _status_fragments(self):
        from prompt_toolkit.formatted_text import ANSI
        row = self.renderer.status_row()
        if row is None:
            return ANSI("")
        return ANSI(_ansi(row, self._width()))

    def _rule_fragments(self):
        # One short of the terminal width. Filling the last column leaves the
        # cursor past the edge, and the renderer wraps a lone "─" onto the next
        # line — which pushes the input row down by one and unpins the box.
        return [("class:rule", "─" * max(1, self._width() - 1))]

    def _footer_fragments(self):
        width = self._width()
        hint, delta, tokens = _layout_footer(
            *_footer_parts(self.renderer, running=self.renderer.running),
            width - _INDENT * 2)
        gap = max(2, (width - _INDENT * 2) - len(hint) - len(delta) - len(tokens))
        left = max(1, gap // 2)
        return [("", " " * _INDENT), ("class:hint", hint), ("", " " * left),
                ("class:delta", delta), ("", " " * max(1, gap - left)),
                ("class:tokens", tokens)]

    def _width(self) -> int:
        try:
            from prompt_toolkit.application.current import get_app
            return get_app().output.get_size().columns
        except Exception:               # noqa: BLE001 — before the app exists
            return 80

    # ── running the pipeline ─────────────────────────────────────────────

    def _ask(self, question: str) -> str:
        """pipeline.ask_user, answered through the one input box.

        The question is already in the transcript — the renderer prints it off
        the `pause` event — so this only waits. Opening a second prompt here is
        what used to put a new box on the screen mid-run.
        """
        self.awaiting = True
        self.invalidate()
        try:
            return self.answers.get()
        finally:
            self.awaiting = False
            self.invalidate()

    def _fail(self, message: str, mark: str) -> None:
        global console
        was, llm_was = console, llm.console
        console = llm.console = self._console
        try:
            self.renderer.fail(message, mark=mark)
        finally:
            console, llm.console = was, llm_was
        self._drain()
        self.invalidate()

    def _run(self, text: str) -> None:
        self.renderer.reset()
        llm.reset_cancel()
        try:
            if self.demo:
                self.renderer.running = True
                run_demo(text, self._capture, self.pipeline)
            else:
                reply = self.pipeline.handle_input(
                    text, self.history,
                    reference_image=self.attachment.path)
                if reply:
                    body = Text()
                    for chunk in textwrap.wrap(_flat(reply),
                                               max(24, self._console.width - 6)):
                        body.append(" " * (_INDENT + 2) + chunk + "\n", style=NORM)
                    self.say(body)
        except self.pipeline.PipelineCancelled:
            self._fail("Stopped.", "■")
        except self.pipeline.PipelineError as exc:
            self._fail(str(exc), "✗")
        except Exception as exc:        # noqa: BLE001 — top-level worker guard
            self._fail(str(exc), "✗")
        finally:
            if not self.demo:
                saved = save_after_turn(self.pipeline)
                if saved is not None:
                    self.say(saved)
            # In the `finally`, not on the success path: "until the design is
            # finished OR cancelled" is one condition, and a run that died on a
            # PipelineError must not leave the machine awake as its legacy.
            note = release_awake(self.awake)
            if note is not None:
                self.say(note)
            self.renderer.running = False
            self.worker = None
            self.invalidate()

    def submit(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        # An answer to a pause goes to the waiting stage, never to a new run.
        if self.awaiting:
            self.say(_user_box(text, self._console.width))
            self.answers.put(text)
            return
        if text.startswith("/"):
            self._command(text)
            return
        if self.renderer.running:       # a run holds the pipeline
            self.say(Text(" " * (_INDENT + 2) + "still working — /stop to cancel",
                          style=FAINT))
            return
        # A run started under an open dialog would read `attachment.path` before
        # the user had finished choosing, and start without the photo they were
        # in the middle of attaching — silently, since nothing downstream can
        # tell a photo that was not attached from one that arrived late.
        if self.picking:
            self.say(_line("still choosing a photo — finish or cancel the "
                           "picker first"))
            return
        self.say(_user_box(text, self._console.width))
        self.worker = threading.Thread(target=self._run, args=(text,), daemon=True)
        self.worker.start()

    def _open_picker(self) -> None:
        """Run the file dialog off the UI thread, then report what it gave.

        On a worker thread because the dialog blocks for as long as the user
        browses, and this app owns the whole screen: doing it inline freezes
        the transcript, the clock and the live stage row behind a window the
        user may take a minute over, which reads as the app having hung. The
        three native backends are separate processes, so nothing about them
        needs this interpreter's main thread (see filepicker.backends).
        """
        try:
            self.say(pick_and_attach(self.attachment))
        finally:
            self.picking = False
            self.invalidate()

    def _image(self, text: str) -> None:
        arg = text[len(text.split()[0]):]
        if arg.strip():                 # a typed path needs no dialog at all
            self.say(attach_image(arg, self.attachment))
            return
        if self.picking:
            self.say(_line("the file picker is already open."))
            return
        if filepicker.available() is None:
            self.say(no_picker_line("no file picker on this machine"))
            return
        self.picking = True
        self.say(_line("opening the file picker..."))
        threading.Thread(target=self._open_picker, daemon=True).start()

    def _command(self, text: str) -> None:
        name = text.split()[0].lower()
        if name in {"/exit", "/quit"}:
            self.app.exit()
        elif name == "/image":
            self._image(text)
        elif name == "/cad":
            self.say(run_cad(text[len(text.split()[0]):], self.renderer.running))
        elif name == "/export":
            self.say(run_export(text[len(text.split()[0]):], self.renderer.running,
                                self.pipeline.get_session()))
        elif name == "/save":
            self.say(run_save(text[len(text.split()[0]):], self.renderer.running,
                              self.pipeline.get_session()))
        elif name == "/open":
            self.say(run_open(text[len(text.split()[0]):], self.renderer.running))
        elif name == "/awake":
            self.say(run_awake(text[len(text.split()[0]):], self.awake))
        elif name == "/pause":
            self.say(run_pause(text[len(text.split()[0]):], self.renderer.running))
        elif name == "/clear":
            self.lines.clear()
            self.scroll = 0
            self.say(_banner_renderable(self._width()))
        elif name == "/stop":
            if self.renderer.running:
                llm.request_cancel()
            else:
                self.say(Text(" " * (_INDENT + 2) + "nothing is running.",
                              style=FAINT))
        else:
            self.say(Text(" " * (_INDENT + 2)
                          + f"unknown command {name}",
                          style=FAINT))

    # ── assembly ─────────────────────────────────────────────────────────

    def build(self):
        from prompt_toolkit.application import Application
        from prompt_toolkit.buffer import Buffer
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.layout import (Float, FloatContainer, HSplit,
                                           Layout, Window)
        from prompt_toolkit.layout.menus import CompletionsMenu
        from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
        from prompt_toolkit.layout.processors import BeforeInput

        self.input = Buffer(multiline=False, completer=_slash_completer(),
                            complete_while_typing=True)
        keys = KeyBindings()

        @keys.add("enter")
        def _(event):
            # With the menu open, Enter takes the highlighted command rather
            # than submitting a half-typed one — the same as Claude Code.
            state = self.input.complete_state
            if state and state.current_completion:
                self.input.apply_completion(state.current_completion)
                return
            text = self.input.text
            self.input.reset()
            self.submit(text)

        @keys.add("up")
        def _(event):
            if self.input.complete_state:
                self.input.complete_previous()
            else:
                self.scroll = min(len(self.lines), self.scroll + 1)

        @keys.add("down")
        def _(event):
            if self.input.complete_state:
                self.input.complete_next()
            else:
                self.scroll = max(0, self.scroll - 1)

        @keys.add("c-c")
        def _(event):
            # Mid-run this is Stop, cooperatively: the run unwinds at its next
            # checkpoint rather than dying with a half-built body in Fusion.
            if self.renderer.running:
                llm.request_cancel()
            elif self.input.text:
                self.input.reset()
            else:
                event.app.exit()

        @keys.add("c-d")
        def _(event):
            if not self.input.text:
                event.app.exit()

        @keys.add("pageup")
        def _(event):
            self.scroll = min(len(self.lines), self.scroll + 10)

        @keys.add("pagedown")
        def _(event):
            self.scroll = max(0, self.scroll - 10)

        body = HSplit([
            Window(FormattedTextControl(self._transcript_fragments), wrap_lines=True),
            Window(FormattedTextControl(self._status_fragments), height=1,
                   wrap_lines=False),
            Window(FormattedTextControl(self._rule_fragments), height=1,
                   wrap_lines=False),
            Window(BufferControl(self.input,
                                 input_processors=[BeforeInput("  › ", "class:caret")]),
                   height=1),
            Window(FormattedTextControl(self._rule_fragments), height=1,
                   wrap_lines=False),
            Window(FormattedTextControl(self._footer_fragments), height=1,
                   wrap_lines=False),
        ])
        # The menu floats ABOVE the input rather than below it: the input is
        # pinned to the last rows of the window, so a menu hanging under it
        # would be drawn off-screen.
        layout = Layout(FloatContainer(body, floats=[
            Float(xcursor=True, ycursor=True,
                  content=CompletionsMenu(max_height=8, scroll_offset=1)),
        ]), focused_element=None)

        self.app = Application(layout=layout, key_bindings=keys,
                               style=_pt_style(), full_screen=True,
                               refresh_interval=0.12, mouse_support=False)
        return self.app

    def run(self) -> None:
        self.pipeline.set_event_sink(self._capture)
        self.pipeline.set_ask_handler(self._ask)
        self.say(_banner_renderable(80))
        try:
            self.build().run()
        finally:
            # `/exit` and ctrl-c both leave the app here. `atexit` would catch
            # this too, but only on the way out of the interpreter — releasing
            # when the UI closes is the moment the user is actually watching.
            self.awake.stop()


def _user_box(text: str, width: int):
    """The user's own turn, boxed.

    `expand=False` so the border hugs the message instead of ruling a line
    across the window: a one-word answer to a clarifying question should not
    look the same size as a paragraph-long brief.
    """
    return Panel(Text(_flat(text), style=NORM), box=ROUNDED,
                 border_style=FAINT, padding=(0, 1), expand=False,
                 width=min(max(12, len(_flat(text)) + 4), max(20, width - _INDENT * 2)))


def _banner_renderable(width: int):
    """The banner as one rich object, for the transcript."""
    body = Text()
    if width < TINY:
        body.append(" " * _INDENT + " ".join(WORDMARK) + "\n", style=BRIGHT)
    else:
        for row in wordmark(width=width):
            body.append(" " * _INDENT + row + "\n", style=BRIGHT)
    subtitle = SUBTITLE if width >= len(SUBTITLE) + _INDENT * 2 else SUBTITLE_TINY
    if width >= len(subtitle) + _INDENT * 2:
        body.append("\n" + " " * _INDENT + subtitle + "\n", style=FAINT)
    # Which host is serving the models, so "what am I running on" has an
    # answer on screen. Read fresh rather than captured, so `/clear` redraws
    # the current one.
    #
    # Dropped by FITTING, like the subtitle and like every other element here:
    # `_banner_renderable` is asserted to fit its width at 11 widths, and a
    # model id is long enough to overflow a narrow one on its own.
    host = llm.ACTIVE.short()
    if width >= len(host) + _INDENT * 2:
        body.append(" " * _INDENT + host + "\n", style=FAINT)
    # And which CAD builds the part, for the same reason: with `/cad` there
    # are two answers, and one of them needs Fusion open.
    cad = "builds in " + backend.title()
    if width >= len(cad) + _INDENT * 2:
        body.append(" " * _INDENT + cad + "\n", style=FAINT)
    return body


# ═══════════════════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════════════════

def _plain_main(pipeline, args) -> None:
    """Line-based fallback: no prompt_toolkit, or stdin is not a terminal.

    Piping a script in is how `--demo` gets verified, and a full-screen app
    needs a real tty to address. Everything the pipeline does still works; what
    is lost is the pinning.
    """
    renderer = Renderer(verbose=args.verbose)
    pipeline.set_event_sink(renderer.handle)
    banner()
    history: list[dict] = []
    attachment = Attachment()
    keeper = keepawake.Keeper()
    # The whole REPL is wrapped, not each way out of it: `/exit`, an EOF, a
    # ctrl-c out of the prompt and an exception are four exits, and a keeper
    # released at three of them is the bug this is guarding against.
    try:
        while True:
            text = message_box(renderer)
            if text is None or text.lower() in {"/exit", "/quit"}:
                break
            if not text:
                continue
            if text.startswith("/"):
                if not run_command(text, renderer, attachment, keeper, pipeline):
                    break
                continue
            renderer.reset()
            llm.reset_cancel()
            try:
                if args.demo:
                    renderer.running = True
                    run_demo(text, renderer.handle, pipeline)
                else:
                    reply = pipeline.handle_input(text, history,
                                                  reference_image=attachment.path)
                    if reply:
                        console.print()
                        for chunk in textwrap.wrap(_flat(reply),
                                                   max(24, _width() - _INDENT - 2)):
                            console.print(Text(" " * (_INDENT + 2) + chunk,
                                               style=NORM))
                        console.print()
            except pipeline.PipelineCancelled:
                renderer.fail("Stopped.", mark="■")
            except pipeline.PipelineError as exc:
                renderer.fail(exc)
            except KeyboardInterrupt:
                renderer.fail("Stopped.", mark="■")
            except Exception as exc:    # noqa: BLE001 — top-level REPL guard
                renderer.fail(exc)
            finally:
                renderer.close()
                if not args.demo:
                    saved = save_after_turn(pipeline)
                    if saved is not None:
                        console.print(saved)
                # The run is over however it ended, which is exactly the
                # condition `/awake` was armed against.
                note = release_awake(keeper)
                if note is not None:
                    console.print(note)
    finally:
        keeper.stop()


def main(pipeline=None) -> None:
    """The single entry point for the terminal UI.

    `pipeline` is passed in rather than imported: `python pipeline.py` makes
    that module `__main__`, so importing it by name here would build a SECOND
    instance, and `set_event_sink` on one leaves the other — the one actually
    running — with no renderer attached. The symptom is a run that prints
    nothing at all.
    """
    import argparse
    import sys
    if pipeline is None:                      # `python tui.py`
        import pipeline as pipeline_module
        pipeline = pipeline_module

    parser = argparse.ArgumentParser(description="Athena — natural-language CAD")
    parser.add_argument("--demo", action="store_true",
                        help="scripted run — no NVIDIA key or Fusion needed")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="show agent names, thoughts, scripts and errors")
    args = parser.parse_args()

    if _prompt_toolkit() is None or not sys.stdin.isatty():
        clear_screen()
        _plain_main(pipeline, args)
        return
    Shell(pipeline, verbose=args.verbose, demo=args.demo).run()


if __name__ == "__main__":
    main()
