"""
Nurbs — the terminal UI.

THIS IS THE ONLY PLACE THAT DECIDES WHAT A USER SEES. That is the whole point
of the module. Presentation used to be written twice: `pipeline.py` carried a
`console.print` for the terminal and an `emit()` for the web GUI side by side
in twelve functions, so "what does the user see" was answered in fifty-two
scattered places and two of them could disagree. The GUI is gone; `emit()`
stayed, because a single structured event stream with one renderer over it is
what makes restraint enforceable. Adding a `console.print` back into
`pipeline.py` re-opens the split — emit an event and handle it here instead.

## The default view is deliberately quiet

A run makes tens of sequential agent calls, each measured at 50–1000 s
(CLAUDE.md), so the user is looking at this screen for a long time with nothing
to do. What they need is: which phase, is it alive, how long, and what came
out. What they do not need is the agent's name, its internal monologue, every
build step, the script it sent, or the pre-flight objection it got back — all
of which the old terminal printed by default.

So each stage is ONE line that updates in place and settles into a result, and
everything else is `--verbose`. The rule for adding output: if a user could not
act on it, it belongs behind verbose.

## Elapsed time is not decoration

It is the single most useful thing on the screen for this particular product.
The free NVIDIA tier queues for minutes and a run that is working looks exactly
like a run that has hung. The timer is the difference.
"""

from __future__ import annotations

import itertools
import textwrap
import time

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

import llm

console: Console = llm.console

ACCENT = llm.STYLE_ACCENT
DIM = llm.STYLE_DIM
OK = llm.STYLE_SUCCESS
BAD = llm.STYLE_FAILURE
WARN = llm.STYLE_WARNING

#: Braille spinner. Frames are advanced by the refresh loop rather than by
#: events, because events arrive minutes apart — a spinner driven by them
#: would sit still for exactly as long as the user needs reassurance.
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

#: The pipeline's stage labels name the engineering phase; these name it to a
#: user. "Reviewing geometry (analysisAgent)" is what the old view printed and
#: it is two pieces of vocabulary the user did not ask to learn. Unmapped
#: labels fall through unchanged, so a new stage degrades to its raw name
#: rather than vanishing.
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

_INDENT = 4      # left margin, in spaces
_LABEL_W = 15    # widest short name is "Critique finish" (15)
_TIME_W = 8      # right-aligned elapsed column


def _clock(seconds: float) -> str:
    """m:ss, or h:mm:ss once a stage passes the hour. Runs do pass the hour."""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _plural(n: int, word: str) -> str:
    """`1 issue`, `2 issues`, `2 fixes`. "1 issue(s)" is the tell of a UI
    nobody read, and a bare +s gives "2 fixs" — which is the same tell."""
    if n == 1:
        return f"1 {word}"
    suffix = "es" if word.endswith(("s", "x", "z", "ch", "sh")) else "s"
    return f"{n} {word}{suffix}"


def _flat(text: str) -> str:
    """Collapse to a single line. A result that wraps stops being a column."""
    return " ".join(str(text or "").split())


def _trim(text: str, limit: int) -> str:
    text = _flat(text)
    return text if len(text) <= limit else text[: max(1, limit - 1)].rstrip() + "…"


def _result_width() -> int:
    """Space left for the result text after the fixed columns."""
    width = min(console.width or 80, 100)
    return max(12, width - _INDENT - 3 - _LABEL_W - _TIME_W - 1)


def _row(mark: str, mark_style: str, label: str, result: str,
         result_style: str, elapsed: str) -> Text:
    """One stage line on a fixed grid: mark, label, result, right-aligned time.

    Built by padding rather than by a Rich table because the same shape has to
    render inside a Live region that redraws eight times a second; a table
    reflows on every refresh and the columns visibly twitch.
    """
    line = Text(" " * _INDENT, no_wrap=True, overflow="crop")
    line.append(mark, style=mark_style)
    line.append("  ")
    line.append(_trim(label, _LABEL_W).ljust(_LABEL_W))
    body = _trim(result, _result_width())
    line.append(body, style=result_style)
    line.append(" " * max(1, _result_width() - len(body) + 1))
    line.append(elapsed.rjust(_TIME_W - 1), style=DIM)
    return line


class Renderer:
    """Turns the pipeline's event stream into the terminal view.

    Registered with `pipeline.set_event_sink`. Every method must tolerate a
    malformed or unexpected event: `pipeline.emit` swallows what this raises,
    so a bug here degrades the display silently rather than killing the run —
    but it would still cost the user the rest of their output, so the handlers
    read defensively rather than trusting payload shapes.
    """

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self._live: Live | None = None
        self._label = ""          # stage currently running
        self._detail = ""         # live sub-status, e.g. "step 7"
        self._started = 0.0       # this stage's start
        self._run_started = 0.0
        self._frames = itertools.cycle(_SPINNER)
        self._render_path: str | None = None
        self._failed = False

    # ── live region ──────────────────────────────────────────────────────

    def _active_line(self) -> Text:
        return _row(next(self._frames), ACCENT, self._label, self._detail, DIM,
                    _clock(time.monotonic() - self._started))

    def _start_live(self) -> None:
        if self._live is None:
            self._live = Live(Group(), console=console, refresh_per_second=8,
                              transient=True, get_renderable=self._active_line)
            self._live.start()

    def _stop_live(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None

    def _settle(self, mark: str, style: str, result: str = "") -> None:
        """Freeze the running stage into a finished line above the live region."""
        if not self._label:
            return
        console.print(_row(mark, style, self._label, result,
                           DIM if mark == "✓" else style,
                           _clock(time.monotonic() - self._started)))
        self._label = ""
        self._detail = ""

    def _note(self, text: str, style: str = DIM, mark: str = " ") -> None:
        """A note under the current stage, for things a user can act on.

        Wrapped with a hanging indent so a long finding stays inside the same
        visual block as its bullet. Rich's own wrapping returns the overflow to
        column zero, which reads as a new top-level line.
        """
        prefix = " " * (_INDENT + 3) + mark + " "
        width = max(24, min(console.width or 80, 100) - len(prefix))
        for i, chunk in enumerate(textwrap.wrap(_flat(text), width) or [""]):
            pad = prefix if i == 0 else " " * len(prefix)
            console.print(Text(pad + chunk, style=style))

    def _v(self, text: str) -> None:
        """Verbose-only detail. Everything the old default view printed."""
        if self.verbose:
            console.print(Text("       ").append(str(text), style=DIM))

    # ── the sink ─────────────────────────────────────────────────────────

    def handle(self, ev: dict) -> None:
        kind = ev.get("kind", "")
        getattr(self, f"_on_{kind}", self._on_unknown)(ev)

    def _on_unknown(self, ev: dict) -> None:
        # test_contracts asserts every emitted kind has a handler, so reaching
        # here means the contract test was skipped or a kind was added without
        # it. Surfacing it in verbose beats vanishing, which is what the GUI
        # did with unhandled kinds for as long as it existed.
        self._v(f"(unhandled event: {ev.get('kind')!r})")

    # run lifecycle -------------------------------------------------------

    def _on_pipeline_start(self, ev: dict) -> None:
        self._run_started = time.monotonic()
        self._failed = False
        self._render_path = None
        console.print()

    def _on_stage(self, ev: dict) -> None:
        # A new stage means the previous one finished without announcing a
        # result of its own (a review that passed silently, say). Settle it.
        self._settle("✓", OK)
        raw = str(ev.get("label", "Working"))
        self._label = _STAGE_NAMES.get(raw, raw)
        self._detail = ""
        self._started = time.monotonic()
        self._start_live()
        if self.verbose:
            self._v(f"agent: {ev.get('agent', '?')}")

    def _on_pipeline_done(self, ev: dict) -> None:
        self._settle("✓", OK)
        self._stop_live()
        summary = str(ev.get("summary", "")).strip()
        console.print()
        if summary:
            width = max(24, min(console.width or 80, 100) - _INDENT)
            for chunk in textwrap.wrap(_flat(summary), width):
                console.print(Text(" " * _INDENT + chunk))
            console.print()
        total = _clock(time.monotonic() - self._run_started)
        tail = Text("    ")
        if self._render_path:
            tail.append("render  ", style=DIM)
            tail.append(self._render_path)
            tail.append("     ")
        tail.append("total  ", style=DIM)
        tail.append(total)
        console.print(tail)
        console.print()

    # stage results -------------------------------------------------------

    def _on_requirements(self, ev: dict) -> None:
        spec = ev.get("spec") or {}
        dims = spec.get("dimensions_mm") or {}
        bits = [str(spec.get("part", "")).strip()]
        if isinstance(dims, dict) and dims:
            bits.append(" × ".join(f"{v}" for v in list(dims.values())[:3]) + " mm")
        if spec.get("process"):
            bits.append(str(spec["process"]))
        self._settle("✓", OK, " · ".join(b for b in bits if b))

    def _on_plan(self, ev: dict) -> None:
        steps = ev.get("steps") or []
        params = ev.get("parameters") or []
        self._settle("✓", OK, f"{_plural(len(steps), 'step')} · {_plural(len(params), 'parameter')}")

    def _on_design_verdict(self, ev: dict) -> None:
        issues = ev.get("issues") or []
        if ev.get("passed"):
            self._settle("✓", OK, "approved")
        else:
            self._settle("✗", WARN, f"{_plural(len(issues), 'issue')} — redesigning")
        for issue in issues[:3]:
            self._note(issue, WARN, "•")

    def _on_verdict(self, ev: dict) -> None:
        issues = ev.get("issues") or []
        if ev.get("passed"):
            self._settle("✓", OK, "passed review")
        else:
            self._settle("✗", WARN, f"{_plural(len(issues), 'issue')} — revising")
        for issue in issues[:3]:
            self._note(issue, WARN, "•")

    def _on_materials_plan(self, ev: dict) -> None:
        material = str(ev.get("material", "")).strip()
        self._settle("✓", OK, material)
        if ev.get("rationale"):
            self._v(str(ev["rationale"]))

    # the build -----------------------------------------------------------

    def _on_build_done(self, ev: dict) -> None:
        self._settle("✓", OK, str(ev.get("summary") or "built"))

    def _on_build_capped(self, ev: dict) -> None:
        self._settle("!", WARN, f"ran out of steps at {ev.get('steps', '?')}")

    def _on_build_stalled(self, ev: dict) -> None:
        # Distinct from capped on purpose (see CLAUDE.md): a capped build was
        # still working, a stalled one had stopped getting anywhere. A user
        # deciding whether to retry needs to know which.
        self._settle("✗", BAD, "stopped — going in circles")
        if ev.get("reason"):
            self._note(str(ev["reason"]), BAD, "•")

    def _on_tool(self, ev: dict) -> None:
        # The live sub-status. This is the only thing that moves during the
        # long middle of a run, so it stays in the default view — but as an
        # in-place update, not a new line per step.
        step = ev.get("step")
        self._detail = f"step {step}" if step else ""
        self._v(f"[{step}] {ev.get('tool', '')}")

    def _on_script(self, ev: dict) -> None:
        if self.verbose:
            console.print(Text("       ").append(
                _trim(str(ev.get("code", "")).splitlines()[0] if ev.get("code") else "", 90),
                style=DIM))

    def _on_script_result(self, ev: dict) -> None:
        if ev.get("ok"):
            self._v("ok")
            return
        error = _trim(str(ev.get("error", "")).strip().splitlines()[-1]
                      if ev.get("error") else "failed", 90)
        # A failed script is normal mid-build and the builder retries it, so
        # this is not an error the user must act on — but it is the one thing
        # that explains a stage taking twenty minutes, so it shows.
        self._detail = f"{self._detail} · retrying".strip(" ·")
        self._v(f"failed: {error}")

    def _on_state(self, ev: dict) -> None:
        state = ev.get("state") or {}
        bodies = state.get("bodies") or []
        if bodies:
            volume = sum(float(b.get("volume_cm3") or 0) for b in bodies)
            self._detail = f"{len(bodies)} body · {volume:.0f} cm³" if len(bodies) == 1 \
                else f"{len(bodies)} bodies · {volume:.0f} cm³"

    def _on_render(self, ev: dict) -> None:
        # A terminal cannot show a PNG portably, so the path is the deliverable.
        self._render_path = str(llm.RENDER_PATH.name if hasattr(llm, "RENDER_PATH")
                                else "latest_render.png")

    # things the user must read -------------------------------------------

    def _on_note(self, ev: dict) -> None:
        # `detail=True` marks a note the pipeline wants on the record but that
        # a user cannot act on — an output repair, a pre-flight objection, a
        # skipped rebuild. Those were the bulk of the old default view.
        if ev.get("detail") and not self.verbose:
            return
        self._note(str(ev.get("text", "")), DIM, "·")

    def _on_escalation(self, ev: dict) -> None:
        self._settle("!", WARN, "needs your call")
        self._stop_live()
        reason = str(ev.get("reason", "")).strip()
        if reason:
            console.print()
            console.print(Panel(reason, title="Needs your decision",
                                border_style="yellow", style="yellow"))

    def _on_thought(self, ev: dict) -> None:
        self._v(str(ev.get("text", "")))

    def _on_proposals(self, ev: dict) -> None:
        items = ev.get("items") or []
        self._settle("✓", OK, _plural(len(items), "fix") + " proposed")
        for item in items[:5]:
            self._v(f"→ {item}")

    # pauses --------------------------------------------------------------

    def _on_pause(self, ev: dict) -> None:
        # The live region owns the cursor line; leaving it running would draw
        # the spinner straight over the prompt the user is typing into.
        self._stop_live()
        question = _flat(ev.get("question", ""))
        console.print()
        console.print(Panel(question, title="Nurbs needs your input",
                            border_style=WARN, style=WARN))

    def _on_pause_answered(self, ev: dict) -> None:
        console.print()
        if self._label:
            self._started = self._started or time.monotonic()
            self._start_live()

    # ── failure ──────────────────────────────────────────────────────────

    def fail(self, message: str, title: str = "Error") -> None:
        """Report a run that ended on an exception. Called by the shell."""
        self._settle("✗", BAD, "failed")
        self._stop_live()
        self._failed = True
        console.print()
        console.print(Panel(str(message), title=title,
                            border_style="red", style="red"))
        console.print()

    def close(self) -> None:
        self._stop_live()


def banner(demo: bool = False) -> None:
    line = Text("    ◆ ", style=ACCENT).append("Nurbs", style="bold")
    line.append("    ")
    line.append("demo" if demo else str(llm.MODEL), style=DIM)
    console.print()
    console.print(line)
    console.print(Text("      describe a part, or /exit", style=DIM))
    console.print()


# ═══════════════════════════════════════════════════════════════════════════
# Demo mode
# ═══════════════════════════════════════════════════════════════════════════
#
# Ported verbatim from the deleted gui_server.py, with the SSE broadcast
# swapped for the renderer. CLAUDE.md documents this as THE way to verify UI
# changes without an NVIDIA key or Fusion, and two things in the sequence are
# there to reach surfaces nothing else could: it pauses for a real answer
# through `pipeline.ask_user`, and its first build stalls after five
# consecutive failures — `pipeline.STALL_CONSECUTIVE_FAILURES`, not a number
# picked for the demo. Retune that threshold and this has to move with it or
# the demo teaches a wrong one.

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
# The shell
# ═══════════════════════════════════════════════════════════════════════════

def _read(prompt: str = "❯") -> str | None:
    """One line from the user. None means they want out."""
    try:
        return console.input(f"    [{ACCENT}]{prompt}[/] ").strip()
    except (EOFError, KeyboardInterrupt):
        console.print()
        return None


def main(pipeline=None) -> None:
    """The single entry point for the terminal UI.

    `pipeline` is passed in rather than imported. Running `python pipeline.py`
    makes that module `__main__`, so importing it here by name would create a
    SECOND instance — and `set_event_sink` on one instance leaves the other
    one, the one actually running the pipeline, with no renderer attached. The
    symptom would be a run that produces no output at all.
    """
    import argparse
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

    banner(demo=args.demo)
    history: list[dict] = []
    while True:
        user_input = _read()
        if user_input is None or user_input.lower() in {"/exit", "/quit"}:
            break
        if not user_input:
            continue
        try:
            if args.demo:
                run_demo(user_input, renderer.handle, pipeline)
            else:
                reply = pipeline.handle_input(user_input, history)
                if reply:
                    console.print()
                    for chunk in textwrap.wrap(_flat(reply),
                                               max(24, min(console.width or 80, 100) - _INDENT)):
                        console.print(Text(" " * _INDENT + chunk))
                    console.print()
        except pipeline.PipelineCancelled:
            renderer.fail("Stopped.", title="Cancelled")
        except pipeline.PipelineError as exc:
            renderer.fail(exc)
        except Exception as exc:  # noqa: BLE001 — top-level REPL guard
            renderer.fail(exc, title="Unexpected error")
        finally:
            renderer.close()


if __name__ == "__main__":
    main()
