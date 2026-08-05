"""tui.py — the layout adapts to the terminal and never overflows it.

Every case here is a real regression. The first build capped the width at
`max(60, min(console.width, 96))`, which broke at both ends and in the middle:

  * on a 40-column terminal an 80-column layout was drawn anyway, so every
    line wrapped and the wrap destroyed the column alignment of every row
    above it — the reported symptom was "things aren't in the right place";
  * on a 200-column terminal it stopped at 96, so the box never filled the
    window — "it doesn't adapt to the size of the window fully";
  * and the cap lied to `wordmark()`, which asks whether the single-line
    banner fits. At 96 the answer was always no, so a terminal wide enough to
    hold `PROJECT NURBS` on one line still got the stacked version.

The overflow check is the load-bearing one, and it is asserted on the RENDERED
line rather than on the arithmetic that produced it: the bug was never in the
intent, it was in a column being added after the width had been budgeted.
"""

import io

from _harness import check, report, section

from rich.console import Console

import llm
import tui


def render(width: int, fn) -> list[str]:
    """Draw through a real Console at *width* and return the printed lines."""
    original = tui.console
    tui.console = llm.console = Console(width=width, force_terminal=False,
                                        file=io.StringIO(), no_color=True)
    try:
        fn()
        return tui.console.file.getvalue().splitlines()
    finally:
        tui.console = llm.console = original


def a_renderer(added=14, removed=2, tokens=4821) -> tui.Renderer:
    r = tui.Renderer()
    r.reset()
    r._added, r._removed = added, removed
    llm._tokens_used = tokens
    return r


# The realistic span: a split pane, a phone-sized ssh session, the 80-column
# default, and a maximised window on a wide monitor.
WIDTHS = (30, 36, 44, 52, 60, 72, 80, 100, 120, 160, 220)

section("a one-line element renders as ONE line at every width")
# THIS is the check that catches the reported bug, and the obvious version —
# "no rendered line is longer than the terminal" — does not. Rich wraps rather
# than overflowing, so a row budgeted for 80 cells on a 40-cell terminal comes
# back as two lines of 40, each passing a length test while the layout is
# visibly destroyed: the second line has no columns, and every row below it
# sits one line lower than the one above. Count lines, not characters.
for w in WIDTHS:
    row = render(w, lambda: tui.console.print(
        tui._row("⠹", tui.BRIGHT, "geometryAgent",
                 "revolving the tapered body", tui.DIM, "4:12")))
    check(f"  width {w:>3}: a stage row is 1 line", len(row) == 1,
          f"wrapped into {len(row)}: {row}")

for w in WIDTHS:
    foot = render(w, lambda: tui.console.print(tui.footer(a_renderer(),
                                                          running=True)))
    check(f"  width {w:>3}: the footer is 1 line", len(foot) == 1,
          f"wrapped into {len(foot)}: {foot}")

section("no drawn line exceeds the terminal width")
for w in WIDTHS:
    def draw(w=w):
        r = a_renderer()
        tui.banner()
        tui.console.print(tui._row("✓", tui.NORM, "Requirements",
                                   "Standard coffee mug · 85 × 95 mm · FDM print",
                                   tui.DIM, "12:04"))
        tui.console.print(tui.footer(r, running=False))
        r._note("the stated 4 deg taper does not match Ø85 to Ø60 over H100, "
                "which is 7.1 deg", "·")
    lines = render(w, draw)
    worst = max((len(ln) for ln in lines), default=0)
    check(f"  width {w:>3}: widest drawn line is {worst}", worst <= w,
          f"{worst} > {w}")

section("the banner fits the window it is drawn in")
for w in WIDTHS:
    lines = render(w, tui.banner)
    worst = max((len(ln) for ln in lines), default=0)
    check(f"  width {w:>3}: banner fits", worst <= w, f"{worst} > {w}")

section("the layout uses the window rather than a fixed maximum")
narrow = render(80, lambda: tui.console.print(
    tui.footer(a_renderer(), running=False)))
wide = render(200, lambda: tui.console.print(
    tui.footer(a_renderer(), running=False)))
check("a 200-column footer is wider than an 80-column one",
      len(wide[0].rstrip()) > len(narrow[0].rstrip()),
      f"{len(wide[0].rstrip())} vs {len(narrow[0].rstrip())}")
check("  ...and it actually reaches near the edge",
      len(wide[0]) >= 200 - tui._INDENT * 2 - 2, f"{len(wide[0])}")

section("the banner sets on one line only when one line fits")
single_w = len(tui._render_word(tui.WORDMARK)[0])
check("the single-line banner is measured, not guessed", single_w > 96, f"{single_w}")
check("  and sets on one line at exactly its own width",
      len(tui.wordmark(width=single_w + tui._INDENT)) == tui._BANNER_ROWS)
# ONE FACE. A compact four-row face was tried, to force one line at 80, and
# rejected — restyling the wordmark to fit the window is not the same thing as
# fitting it. Below the big face's width it stacks; it does not change face.
check("  one cell below that it stacks rather than restyling",
      len(tui.wordmark(width=single_w + tui._INDENT - 1)) == tui._BANNER_ROWS * 2)
check("  it stacks at 80", len(tui.wordmark(width=80)) == tui._BANNER_ROWS * 2)
check("  the stacked form fits an 80-column terminal",
      max(len(r) for r in tui.wordmark(width=80)) + tui._INDENT <= 80)
check("  and TINY is above the stacked width, so nothing overflows below it",
      max(len(r) for r in tui.wordmark(width=80)) + tui._INDENT <= tui.TINY)

section("every glyph is rectangular")
# A ragged glyph is nearly invisible in source and unmissable on screen.
for ch, rows in tui._GLYPHS.items():
    check(f"  {ch!r} rows are equal width", len({len(r) for r in rows}) == 1)
check("every letter of the wordmark has a glyph",
      all(c in tui._GLYPHS for c in tui.WORDMARK),
      f"missing: {[c for c in tui.WORDMARK if c not in tui._GLYPHS]}")

section("the elapsed column is dropped to protect the result, not by threshold")
# The first fix used one NARROW constant for both, which dropped the clock at
# 70 cells where it fits with room to spare.
def row_at(w):
    return render(w, lambda: tui.console.print(
        tui._row("⠹", tui.BRIGHT, "geometryAgent", "revolving the body",
                 tui.DIM, "4:12")))[0]
check("a 70-column row keeps the clock", "4:12" in row_at(70))
check("a 60-column row keeps the clock", "4:12" in row_at(60))
check("a 30-column row drops it rather than wrapping", "4:12" not in row_at(30))
check("  and still says what is happening", "revolv" in row_at(30))

section("the chip draws its box without overflowing or breaking the grid")
# The box is three lines and costs two columns, so it can overflow the row the
# same way the old width cap did. It gets the same load-bearing check the plain
# row gets — a fixed-height element renders at exactly that height — plus the
# one specific to it: the RESULT column has to land where the plain rows above
# and below put it, or the settled list stops reading as a list.
# The body is deliberately LONGER than any of these terminals: the box is
# sized from the TRIMMED result, so a short body never reaches the width
# budget and a broken chrome calculation goes undetected. Verified — with a
# 20-character body the un-budgeted version passes every width here.
LONG = ("revolving the tapered body, shelling it to 3.5 mm and sweeping "
        "the handle arc onto the rim")


def chipped(w, tint=tui.GREEN, body=LONG):
    return render(w, lambda: tui.console.print(
        tui._chip("✓", "Build", body, "2:41", tint)))


afforded = [w for w in WIDTHS if tui.fits_chip(w)]
check("the box is affordable at some widths and not others, so both branches "
      "are actually exercised",
      0 < len(afforded) < len(WIDTHS), f"{afforded} of {list(WIDTHS)}")
# A row budgeted two cells too narrow does NOT wrap here — `_row` and the box
# rows are drawn `no_wrap=True, overflow="crop"` — so the "one line renders as
# one line" check that catches every other layout bug passes while the box is
# visibly broken. What it loses instead is whatever sits at the right-hand end:
# the CLOSING CORNER and the last digit of the clock. Those are the assertions
# that catch it, and they were reached only at width 100 at first, where the
# error happens to still fit.
for w in afforded:
    lines = chipped(w)
    check(f"  width {w:>3}: the box is exactly 3 lines", len(lines) == 3,
          f"rendered {len(lines)}: {lines}")
    check(f"  width {w:>3}: and every line fits the terminal",
          max(len(ln) for ln in lines) <= w,
          f"{max(len(ln) for ln in lines)} > {w}")
    if len(lines) != 3:
        continue
    t, m, b = lines
    check(f"  width {w:>3}: the box is CLOSED — a mis-budgeted row is cropped, "
          "not wrapped, so the far corner is what goes missing",
          t.rstrip().endswith("╮") and b.rstrip().endswith("╯"),
          f"{t.rstrip()[-1]!r} / {b.rstrip()[-1]!r}")
    check(f"  width {w:>3}: and the clock is not clipped either",
          "2:41" in m or "2:4" not in m, m)

plain_row = render(100, lambda: tui.console.print(
    tui._row("✓", tui.NORM, "Build", LONG, tui.DIM, "2:41")))[0]
top, middle, bottom = chipped(100)
def col(line, fragment, last=False):
    """Where *fragment* starts, or -1. `.index` RAISES when a mis-budgeted row
    has cropped the thing away, and a traceback here buries every check below
    it — the failure has to report as one FAIL line like any other."""
    return (line.rfind(fragment) if last else line.find(fragment))


check("the result column lands exactly where a plain row puts it",
      col(middle, "revolving") == col(plain_row, "revolving") != -1,
      f"{col(middle, 'revolving')} vs {col(plain_row, 'revolving')}")
check("  and the clock keeps the same right edge",
      col(middle, "2:41", last=True) == col(plain_row, "2:41", last=True) != -1,
      f"{col(middle, '2:41', True)} vs {col(plain_row, '2:41', True)}")
check("the top edge is a ROUNDED corner at each end",
      top.strip()[0] == "╭" and top.strip()[-1] == "╮", top)
check("  as is the bottom", bottom.strip()[0] == "╰"
      and bottom.strip()[-1] == "╯", bottom)
# Half-blocks rather than a box-drawing rule: the rule sits at mid-cell and
# leaves a visible gap above the filled row, which reads as an outlined box
# with a coloured bar inside it rather than as one solid box.
check("  the edges between the corners are half-blocks, which meet the filled "
      "row with no seam",
      set(top.strip()[1:-1]) == {"▄"} and set(bottom.strip()[1:-1]) == {"▀"},
      f"{top.strip()[1:-1]!r} / {bottom.strip()[1:-1]!r}")
check("  and the two edges are the same width, so the box is a rectangle",
      len(top.rstrip()) == len(bottom.rstrip()),
      f"{len(top.rstrip())} vs {len(bottom.rstrip())}")
check("  the box hugs its content rather than ruling the window",
      len(top.rstrip()) < 100 - tui._TIME_W, f"{len(top.rstrip())}")

section("the footer sheds parts worst-first instead of wrapping")
# Priority: tokens, then the +/- delta, then the hint — the counters are live
# state the user is watching, the hint is a fixed string they have read once.
wide_parts = tui._layout_footer("/ for commands", "+14 −2", "~4,821 tokens", 80)
check("all three fit at 80", all(wide_parts), f"{wide_parts}")
mid = tui._layout_footer("/ for commands", "+14 −2", "~4,821 tokens", 32)
check("the hint goes first when squeezed", mid[0] == "" and mid[2], f"{mid}")
tight = tui._layout_footer("/ for commands", "+14 −2", "~4,821 tokens", 20)
check("  the delta goes next, tokens last", tight[2] == "~4,821 tokens", f"{tight}")
for w in (12, 20, 32, 80):
    parts = tui._layout_footer("/ for commands", "+14 −2", "~4,821 tokens", w)
    check(f"  what survives at {w} fits in {w}",
          sum(len(p) for p in parts) <= w, f"{parts}")

section("a tiny terminal degrades instead of drawing broken box art")
tiny = render(30, tui.banner)
check("the block wordmark is dropped below TINY",
      not any("█" in ln for ln in tiny), "\n".join(tiny))
check("  but the product is still named", any("N U R B S" in ln for ln in tiny))

section("a missing prompt_toolkit costs the pinned box, not the app")
# Observed: a checkout whose requirements had not been reinstalled died on
# `ModuleNotFoundError: No module named 'prompt_toolkit'` at the first prompt,
# AFTER the banner had drawn — which reads as the app being broken rather than
# one package being absent. prompt_toolkit is an enhancement and gets the same
# contract Pillow has always had here: without it you lose the pinned chrome,
# not the run.
import builtins
import sys


class _TTY(io.StringIO):
    def isatty(self):
        return True


def without_prompt_toolkit(fn):
    """Run *fn* with any prompt_toolkit import raising, as on a fresh clone."""
    real_import = builtins.__import__
    cached = {m: sys.modules.pop(m) for m in list(sys.modules)
              if m.startswith("prompt_toolkit")}

    def blocked(name, *a, **k):
        if name == "prompt_toolkit" or name.startswith("prompt_toolkit."):
            raise ImportError("No module named 'prompt_toolkit'")
        return real_import(name, *a, **k)

    builtins.__import__ = blocked
    try:
        return fn()
    finally:
        builtins.__import__ = real_import
        sys.modules.update(cached)


check("the probe reports absence instead of raising",
      without_prompt_toolkit(tui._prompt_toolkit) is None)

real_stdin, real_file = sys.stdin, tui.console.file
typed, drawn, raised = None, "", None
try:
    sys.stdin = _TTY("design a coffee mug\n")
    tui.console.file = io.StringIO()
    tui._warned_no_pt = False
    try:
        typed = without_prompt_toolkit(lambda: tui.message_box(a_renderer()))
    except BaseException as exc:            # noqa: BLE001 — that IS the defect
        raised = exc
    drawn = tui.console.file.getvalue()
finally:
    sys.stdin, tui.console.file = real_stdin, real_file

# Caught rather than allowed to propagate so the failure reports as one line in
# the summary instead of a traceback that buries the rest of the module.
check("message_box does not raise when prompt_toolkit is missing",
      raised is None, f"{type(raised).__name__}: {raised}" if raised else "")
check("  and still returns what was typed", typed == "design a coffee mug",
      repr(typed))
check("  the fallback draws the same two rules as the shell",
      drawn.count("─" * 8) >= 2, drawn)
check("  and says how to get the pinned one", "pip install" in drawn)

# `raise SystemExit`, not a bare `report()`. run_tests.py drives each module as
# a subprocess and reads its RETURN CODE; a module that prints "RESULT: 2
# FAILED" and then falls off the end exits 0, and the suite summarises it as
# PASS. Both TUI modules did exactly that from the day they were added, which
# is the same vacuity `min_checks` guards against, one level up: the checks ran
# and their verdict reached nobody.
raise SystemExit(report(min_checks=118))
