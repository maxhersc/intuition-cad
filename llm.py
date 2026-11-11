"""
Athena — agentic parametric CAD pipeline.

Usage:
    python llm.py

Prompts:
    /design <request>   — run the agentic Fusion design loop
    <anything else>     — normal chat with the LLM
    /exit | /quit       — exit

The agentic design loop gives the LLM three tools it can call iteratively:
  • run_script  — execute Fusion API Python code; receive stdout + updated state
  • get_state   — read current geometry/parameters without running code
  • done        — declare the design complete

Each LLM response is a JSON object describing one tool call.  The loop
injects the current Fusion design state into every prompt so the LLM always
knows what geometry exists.
"""

import ast
import base64
import builtins
import collections
import concurrent.futures
import difflib
import json
import math
import os
import re
import shutil
import textwrap
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import anthropic_client
import backend
import fusion_api_surface
import kernel_client
import providers
from dotenv import load_dotenv
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from instructions import INSTRUCTIONS

load_dotenv(Path(__file__).with_name(".env"))

# ─── Rich console + theme ─────────────────────────────────────────────────────
console = Console()

STYLE_ACCENT  = "bold cyan"
STYLE_DIM     = "dim"
STYLE_SUCCESS = "bold green"
STYLE_FAILURE = "bold red"
STYLE_WARNING = "yellow"

TOOL_COLORS = {
    "run_script": "cyan",
    "get_state":  "blue",
    "done":       "green",
}

SCRIPT_DISPLAY_CHARS = 1200   # max chars shown in the script panel
_active_status_printer = None
_client = None

# ─── File paths ───────────────────────────────────────────────────────────────
REQUEST_PATH  = Path(__file__).with_name("fusion_request.json")
RESPONSE_PATH = Path(__file__).with_name("fusion_response.json")
#: The add-in's receipt for a request: written when its watcher picks a
#: request up and again when Fusion's main thread starts it. Read only on a
#: timeout, to say which of two faults it was (see _bridge_timeout_message).
#: An add-in too old to write it leaves it absent, and absent means "cannot
#: tell" — never "was not picked up". Keep in sync with the add-in's ACK_PATH.
ACK_PATH      = Path(__file__).with_name("fusion_ack.json")
RENDER_PATH   = Path(__file__).with_name("latest_render.png")
REFERENCE_PATH = Path(__file__).with_name("reference_photo.png")
#: A product photo the research stage fetched off a page. Kept separate from
#: REFERENCE_PATH so a fetched picture can never overwrite the one the user
#: attached — the two mean different things (see pipeline.PipelineContext).
RESEARCH_PHOTO_PATH = Path(__file__).with_name("research_photo.png")
#: Where per-run logs go. `AI_CAD_LOG_DIR` relocates them, which is a small
#: convenience for a developer and a real one for the TEST SUITE: several
#: modules exercise code that writes a run directory, and without this they
#: wrote into the repository's own log tree — the one `lessons.py` mines for
#: standing instructions and `ledger.py` groups into configuration rows. The
#: leak was latent rather than live (those fixtures write no step directories,
#: so nothing was ever taught), which is exactly the kind of accident worth
#: closing before a test that logs steps makes it real: a lesson mined from a
#: fixture would enter EVERY future run's prompt with two fake runs behind it.
LOG_DIR       = Path(os.environ.get("AI_CAD_LOG_DIR")
                     or Path(__file__).with_name("self_correction_logs"))

# Orthographic companions to RENDER_PATH, written by the same save_render() in
# the add-in. Order is the reading order of the contact sheet built from them.
RENDER_VIEW_PATHS = {
    "FRONT": Path(__file__).with_name("latest_render_front.png"),
    "RIGHT": Path(__file__).with_name("latest_render_right.png"),
    "TOP":   Path(__file__).with_name("latest_render_top.png"),
}
REVIEW_SHEET_PATH = Path(__file__).with_name("latest_review_sheet.png")

# ─── Constants ────────────────────────────────────────────────────────────────
# NVIDIA build.nvidia.com hosted endpoint is OpenAI-compatible.
NVIDIA_BASE_URL          = os.environ.get("NVIDIA_BASE_URL",
                                          "https://integrate.api.nvidia.com/v1")
# THIS IS THE SETTING THAT DECIDES WHETHER A RUN FINISHES, and the default is
# now set from the ledger rather than from a bench. `meta/llama-3.3-70b-instruct`
# was the default for the whole of this project's logged history and completed
# NOTHING: 5 runs, all stopping at `geometry`, a 60 m median (35-89 m), and
# `analysisAgent` reached once in 58 runs. The same table records 2 runs on this
# model with NVIDIA_NO_THINK on reaching `materials`, one of them all the way to
# `finished`, at an 11 m median (9-13 m).
#
# That is the comparison `ledger.py` exists to make, and it is the "judge it
# from a real run" condition this project set for changing the default -- not
# `model_bench.py`, which proves only the mechanical contract. Re-check it the
# same way after any change: `python ledger.py`.
#
# It is a REASONING model, and it REASONS ON EVERY CALL WHATEVER NO_THINK SAYS.
# (Everything from here to the end of this comment was measured on its
# predecessor, `nvidia/nemotron-3-super-120b-a12b`, which began answering 404
# "Not found for account" on 2026-10-23 and was replaced by this one; the same
# was measured to hold for this one that day -- 15,287 of 17,015 completion
# tokens on a planner call WITH the turn, and `enable_thinking: False` is what
# switches it off.)
# This comment used to say it needed the `/no_think` system turn to put its
# answer in `content`; measured on 2026-10-08 that is false on both counts. With
# the turn it still spent 173-309 reasoning tokens on a small call, and 10,487
# of 11,875 completion tokens on a real planner call; without it the answer
# still arrived in `content`. The switch this endpoint honours for it is
# `chat_template_kwargs={"enable_thinking": False}`, which nothing here sends
# yet. So every ledger row labelled `+no_think` on this model is a run that
# reasoned — the comparison above is between MODELS, not between thinking and
# not. See "The no-think turn never switched reasoning off" in
# docs/notes/budgets-and-measurement.md.
MODEL                    = os.environ.get("NVIDIA_MODEL",
                                          "nvidia/nemotron-3.5-super-vl-120b-a12b")
# Code-specialized model for the agents that write Fusion API Python
# (geometryAgent). A general chat model makes far more API
# mistakes here — but NVIDIA's hosted "flagship coder" models have proven
# unreliable as a hardcoded default (two retired outright within months, a
# third returned "Function ... Not found for account", i.e. not enabled for
# every account despite being publicly documented). Defaulting to the same
# general model as NVIDIA_MODEL instead, since it's known to work; override
# with NVIDIA_CODE_MODEL to point at a coder model your account can actually
# reach (check https://build.nvidia.com for what's enabled for you).
CODE_MODEL               = os.environ.get("NVIDIA_CODE_MODEL", MODEL)
# The model the REVIEWERS see the render with. This default was the one entry
# in this file no measurement had ever touched, and it cost half a run:
# `meta/llama-3.2-90b-vision-instruct` does not fail fast, it spends the whole
# client retry budget (4 x 300 s) and only then degrades to a text-only review,
# so 20260813_233134 paid 1646.8 s and 1553.3 s for two calls that returned
# nothing — 51% of its model time, in a run that blew a 90-minute budget at 117.
#
# `python model_bench.py --vision --candidates` on 2026-08-14, with a real
# 473 KB four-view review sheet attached, measured that model at 1513.3 s
# (timeout) and nvidia/nemotron-nano-12b-v2-vl at 3.8 s meeting the same JSON
# contract. Two other candidates also passed then (llama-3.1-nemotron-nano-
# vl-8b-v1 at 4.6 s, llama-3.2-11b-vision-instruct at 5.4 s), so there is
# somewhere to go if a candidate is not enabled for a given account — which is
# the caveat that matters, since three of the eight probed returned 404 for
# exactly that reason.
#
# nvidia/nemotron-3-nano-omni-30b-a3b-reasoning has NOT been run through that
# bench on this account — being documented on build.nvidia.com is not being
# enabled for every account, and this project has been burned by that twice
# (see NVIDIA_CODE_MODEL above). It is also a reasoning model, so it may need
# NVIDIA_NO_THINK's treatment or answer slower than the nano-12b-v2-vl figure
# above. Run `python model_bench.py --vision --candidates` on this account
# before trusting it in a real run.
VISION_MODEL             = os.environ.get("NVIDIA_VISION_MODEL",
                                          "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
# The model that JUDGES, for the reviewers (designReviewAgent, analysisAgent,
# critiqueAgent). Defaults to MODEL, so nothing changes unless it is set.
#
# It exists because the design gate reviews on the same model that wrote the
# plan, and shares that model's blind spots by construction: 12 of 12 logged
# verdicts passed, 11 with zero issues and near-identical wording ("The plan
# appears to be well-structured and follows the design intent"). That is the
# reason every claim about the gate having teeth has to name a design_checks
# finding rather than the reviewer — the arithmetic does not share the bias and
# the reviewer does.
#
# Pointing this at a DIFFERENT model is the cheapest available test of whether
# that reviewer can be made to bite, and it was previously unreachable: the
# routing existed for the builders (NVIDIA_CODE_MODEL) and for vision, and the
# one role with measured evidence of a problem had no switch at all.
#
# Two limits worth knowing before reading anything into a run. It only reaches
# a TEXT call, so analysisAgent and critiqueAgent use it only when they have no
# render to look at — with an image attached, call_vision_model uses
# VISION_MODEL and ignores this entirely. The stage it really governs is
# therefore designReviewAgent, which is text-only by design and is also the one
# the 12/12 record is about. And like every other model choice here it settles
# nothing on its own: this makes the experiment possible, it does not report a
# result.
REVIEW_MODEL             = os.environ.get("NVIDIA_REVIEW_MODEL", MODEL)

#: The system turn NVIDIA's reasoning models accept to skip thinking. Shared
#: with model_bench.py rather than duplicated: the bench measures a model with
#: this turn and the pipeline then has to send the SAME string, or the bench's
#: verdict is about a call the pipeline never makes.
NO_THINK_TURN = "/no_think"

#: Whether to send it. ON by default, and ON DOES NOTHING TO THE DEFAULT MODEL:
#: `nemotron-3.5-super-vl-120b-a12b` ignores the turn and reasons anyway, and
#: answers in `content` either way (measured 2026-10-23, and 2026-10-08 on its
#: predecessor `nemotron-3-super-120b-a12b`; see MODEL above). The
#: default is kept because it is what every ledger row on this model ran with,
#: and because the turn is still what some OTHER reasoning models on this
#: endpoint need — `message_text` below names it for the model that answers
#: only in `reasoning_content`. Whether a call actually reasoned is no longer
#: inferred from this flag: `note_usage` records the API's own reasoning-token
#: count per agent.
#:
#: `NVIDIA_NO_THINK=0` turns it off, which is what a NON-reasoning model wants
#: -- it costs that model nothing but a stray system turn, and a model that
#: passes `model_bench.py --candidates` without `--no-think` does not need it.
#:
#: This exists because the advice was unfollowable. `message_text` below tells
#: the user to "send a /no_think system turn", `.env.example` says reasoning
#: models "usually need" one, and `model_bench.py --no-think` measures them
#: that way — while call_text_model sent a single user message and nothing in
#: the pipeline could send a system turn at all. So the one path from the
#: measured problem (52-212 s per call on the default, against 2.2 s on
#: nvidia/llama-3.3-nemotron-super-49b-v1.5) to a fix ended at an error message
#: naming a switch that did not exist: configure that model and every agent
#: reads an empty `content` and the run dies.
NO_THINK                 = os.environ.get("NVIDIA_NO_THINK", "1").strip().lower() \
                           in {"1", "true", "yes", "on"}

# ─── Which provider is serving the models ─────────────────────────────────────
# The four names above and NO_THINK are one configuration, not five settings,
# and `providers.py` is where that is enforced. CLOUD snapshots what this
# process started with — the defaults above as resolved through `.env`, so it
# carries the user's own configuration and not the shipped one.
#
# These stay plain module globals, rebound by `use_provider`, because every
# reader in the codebase already reaches them as `llm.MODEL` (ledger.config_now,
# model_bench, fusion_selftest, the tests). A property or an accessor would
# have meant touching all of them; what must NOT happen is a module COPYING one
# at import time, which is the drift `pipeline.model_for` already exists to
# prevent and which `test_contracts` now pins.
CLOUD = providers.Provider(
    name="cloud",
    host="NVIDIA",
    base_url=NVIDIA_BASE_URL,
    model=MODEL,
    code_model=CODE_MODEL,
    review_model=REVIEW_MODEL,
    vision_model=VISION_MODEL,
    no_think=NO_THINK,
    # A healthy call answers in seconds to a few minutes (planner calls are
    # measured at 138-700 s, so the per-attempt wait stays above the common
    # case). It used to be 4 retries x 300 s: one dead call cost 25 minutes,
    # and 20260813_233134 paid that twice. 2 retries at the same 300 s cap it at 15 minutes.
    # AI_CAD_MODEL_TIMEOUT / AI_CAD_MODEL_RETRIES move them.
    max_retries=int(os.getenv("AI_CAD_MODEL_RETRIES", "2")),
    timeout=float(os.getenv("AI_CAD_MODEL_TIMEOUT", "300")),
    # ...and when those are spent on a gateway that is overloaded rather than
    # gone, wait tens of seconds and try again. See `call_with_gateway_retry`.
    gateway_retry_waits=providers.gateway_retry_waits(),
    key_env=("NVIDIA_API_KEY", "NVIDIA_API_TOKEN"),
    key_hint=("NVIDIA API key not set.\n"
              "  Get a free key at https://build.nvidia.com (format: nvapi-...).\n"
              "  Export NVIDIA_API_KEY or create a .env file — see .env.example"),
)

#: The provider in force. Read it, never assign it — `use_provider` also has to
#: drop the cached client, and a bare assignment would leave the next call going
#: to the old base URL with the new model's name on it. Claude is the default
#: (`providers.anthropic_wanted`); it is put in force just below `use_provider`.
ACTIVE = CLOUD


def use_provider(provider: providers.Provider) -> providers.Provider:
    """Switch every model role, the system turn and the client. Returns it.

    One function and one object, because a half-applied switch is the failure
    `providers.py` is built to prevent: a model left with the wrong NO_THINK
    gets a stray `/no_think` system turn on every call of the run, and a
    rebound MODEL with a stale `_client` sends the new model's name to the old
    host.
    Dropping `_client` is what makes the base URL, the key and the retry budget
    move with the names.
    """
    global ACTIVE, MODEL, CODE_MODEL, REVIEW_MODEL, VISION_MODEL, NO_THINK, _client
    ACTIVE = provider
    MODEL = provider.model
    CODE_MODEL = provider.code_model
    REVIEW_MODEL = provider.review_model
    # None is carried through as None rather than coerced to a string: it is the
    # value `pipeline.call_vision_model` reads to skip a call that cannot work.
    VISION_MODEL = provider.vision_model
    NO_THINK = provider.no_think
    _client = None
    return provider


# Claude for every agent unless `AI_CAD_PROVIDER=nvidia` (providers.py). The
# NVIDIA names above still build `CLOUD`, the opt-in, so nothing that reads
# them breaks.
if providers.anthropic_wanted():
    use_provider(providers.anthropic_provider())
MAX_TOOL_CALLS           = 100       # max LLM tool invocations per /design
RESPONSE_TIMEOUT_SECONDS = 90       # max wait for Fusion to respond
#: Extra wait for each piece of a MACRO script (`── action i/N` lines). One
#: request that builds a whole mechanism is long by construction: a train of
#: six double gears is 12 gear levels, 7 parts, 6 joints and 5 motion links,
#: each driven through its collision checks, and took 103.9 s on 2705.1.15 —
#: past the 90 s every stall in the record is measured against, so the builder
#: of 20260924_133808 died on a script that was working. An ordinary script
#: announces no pieces and still waits exactly RESPONSE_TIMEOUT_SECONDS, so a
#: stuck run still dies fast.
MACRO_PIECE_SECONDS = 8
MAX_CHAT_HISTORY         = 8        # chat turns kept in memory
SCRIPT_PREVIEW_CHARS     = 450      # how much of a script to echo in history
STDOUT_PREVIEW_CHARS     = 300      # how much of stdout to echo in history
ERROR_PREVIEW_CHARS      = 600      # how much of a condensed error to echo

CHAT_SYSTEM_PROMPT = """
You are Athena, an assistant for an AI-to-Autodesk-Fusion CAD pipeline.

You can chat normally, answer questions about the project, and help the user
use the tool.

Important behaviour:
- Only create Fusion geometry when the user uses /design.
- For normal chat without /design, do not output CAD code unless explicitly asked.
- Tell the user to use /design when they want geometry generated.
- Be concise, practical, and friendly.

Project context:
- /design prompts run an agentic loop that generates Fusion API Python scripts.
- The add-in executes those scripts and returns design state + a render.
- The LLM can iterate, calling run_script / get_state / done tools.
""".strip()

NON_CAD_PROMPTS = {"hi", "hello", "hey", "yo", "sup", "thanks", "thank you"}
CAD_HINT_WORDS  = {
    "box", "block", "cad", "chamfer", "circle", "cylinder", "design",
    "extrude", "fillet", "hole", "line", "mm", "part", "plate",
    "rectangle", "sketch", "sphere", "square", "vase", "bracket",
}


# ═══════════════════════════════════════════════════════════════════════════
# Exceptions
# ═══════════════════════════════════════════════════════════════════════════

class PipelineError(ValueError):
    """Raised for recoverable pipeline errors shown to the user."""


class PipelineCancelled(Exception):
    """Raised when the user stops an in-progress run (the GUI's Stop button)."""


# ─── Cancellation ─────────────────────────────────────────────────────────────
# A single in-process flag: only one run is ever active at a time (gui_server
# rejects a second /api/message with 409 while busy), so a module-level Event
# is enough — no per-run token needed.
_cancel_flag = threading.Event()
# Runs blocking calls (LLM requests) off-thread purely so we can stop *waiting*
# on one without needing to kill it — see call_interruptibly().
_cancel_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=4, thread_name_prefix="ai_cad-call"
)


def request_cancel() -> None:
    """Ask the current run to stop at its next checkpoint (`/stop`, ctrl-c)."""
    _cancel_flag.set()


def reset_cancel() -> None:
    """Clear any previous stop or pause request. Call this before starting a new run.

    Clears `_pause_flag` too: a hold left set from the run before this one
    would block the very first checkpoint of a fresh run, with nothing on
    screen to say why it was not moving.
    """
    _cancel_flag.clear()
    _pause_flag.clear()


# ─── Pause ──────────────────────────────────────────────────────────────────
# A second cooperative flag, checked at the exact same checkpoints as
# cancellation rather than a second set of call sites — `raise_if_cancelled`
# is already "call at loop/stage boundaries" throughout pipeline.py, and a
# hold needs precisely those boundaries too. `/stop` still wins over `/pause`:
# a stop requested while paused ends the run rather than waiting for someone
# to resume it first, the same way `call_interruptibly` keeps polling for a
# stop instead of trusting the call it is waiting on to finish.
_pause_flag = threading.Event()
#: callable(seconds: float) -> None, registered by pipeline.py so the run's
#: wall-clock budget can credit back time spent held — the same trade
#: `budget.Spend.paused()` already makes for `ask_user`: a run on hold at the
#: user's own request is engaged, not the runaway run the budget exists to
#: catch, and `/pause` must not become the reason a resumed run gets stopped
#: for spending it.
_pause_credit_hook = None


def request_pause() -> None:
    """Ask the current run to hold at its next checkpoint (`/pause`)."""
    _pause_flag.set()


def resume() -> None:
    """Release a hold requested by `request_pause` (`/pause` again)."""
    _pause_flag.clear()


def pause_requested() -> bool:
    return _pause_flag.is_set()


def set_pause_credit_hook(fn) -> None:
    """Register the callback `raise_if_cancelled` reports paused seconds to."""
    global _pause_credit_hook
    _pause_credit_hook = fn


def raise_if_cancelled() -> None:
    """Call at loop/stage boundaries; raises PipelineCancelled if stopped.

    Blocks here first while `/pause` is in effect, so a hold takes effect at
    exactly the checkpoints a stop already does rather than needing its own.
    The wait polls the cancel flag too, so `/stop` still ends a paused run
    immediately instead of waiting on a `/pause` that may never be lifted.
    """
    if _pause_flag.is_set() and not _cancel_flag.is_set():
        started = time.monotonic()
        while _pause_flag.is_set() and not _cancel_flag.is_set():
            time.sleep(0.1)
        if _pause_credit_hook is not None:
            try:
                _pause_credit_hook(time.monotonic() - started)
            except Exception:  # noqa: BLE001 — harness plumbing must never break the run
                pass
    if _cancel_flag.is_set():
        raise PipelineCancelled("Stopped by user.")


def call_interruptibly(fn, *args, **kwargs):
    """
    Run a blocking call (an LLM request) in a worker thread and return its
    result as soon as it completes, or raise PipelineCancelled as soon as a
    stop is requested — whichever happens first.

    Python has no safe way to kill a thread, so a cancelled call keeps running
    to completion in the background and its result is simply discarded. This
    only stops *waiting* on it — which is what actually matters: Stop feels
    immediate even during a long or hung request, instead of only taking
    effect once that request eventually finishes or times out.
    """
    future = _cancel_executor.submit(fn, *args, **kwargs)
    while True:
        try:
            return future.result(timeout=0.25)
        except concurrent.futures.TimeoutError:
            raise_if_cancelled()


# ═══════════════════════════════════════════════════════════════════════════
# Presentation helpers
# ═══════════════════════════════════════════════════════════════════════════

def _set_status(message: str):
    """Update the active design-loop spinner text, if any."""
    if _active_status_printer is not None:
        _active_status_printer.set_message(message)


def _print_step_header(tool_call_num: int, tool: str, thought: str):
    tool_color = TOOL_COLORS.get(tool, "white")
    console.print(
        f"  [{tool_call_num}/{MAX_TOOL_CALLS}] "
        f"[{tool_color} bold]{tool}[/]"
    )
    if thought:
        console.print(f"  [{STYLE_DIM} italic]{thought}[/]")


def _print_script_panel(script: str):
    display = script
    if len(script) > SCRIPT_DISPLAY_CHARS:
        display = script[:SCRIPT_DISPLAY_CHARS] + "\n...(truncated)"
    syntax = Syntax(display, "python", theme="monokai", line_numbers=False)
    console.print(Panel(syntax, border_style=STYLE_DIM, padding=(0, 1)))


def _print_script_result(success: bool, preview: str):
    if success:
        console.print(f"[{STYLE_SUCCESS}]✓[/] [green]script succeeded[/]")
        if preview:
            console.print(f"  [green]{preview}[/]")
    else:
        console.print(f"[{STYLE_FAILURE}]✗[/] [red]script failed[/]")
        if preview:
            console.print(f"  [red]{preview}[/]")


def _print_banner():
    console.print()
    console.print(f"[{STYLE_ACCENT}]Athena[/]")
    console.print(f"[{STYLE_DIM}]Local AI-powered parametric CAD for Fusion 360[/]")
    console.print(
        f"[{STYLE_DIM}]/design <request>[/]  generate geometry  ·  "
        f"[{STYLE_DIM}]/exit[/]  quit"
    )
    console.print(f"[{STYLE_DIM}]Model:[/] [{STYLE_ACCENT}]{ACTIVE.summary()}[/]")
    console.print()


# ═══════════════════════════════════════════════════════════════════════════
# Status printer (shown while design loop is running)
# ═══════════════════════════════════════════════════════════════════════════

class DesignStatusPrinter:
    def __init__(self, message: str = "designing..."):
        self._message = message
        self._status = None

    def set_message(self, message: str):
        self._message = message
        if self._status is not None:
            self._status.update(f"[{STYLE_ACCENT}]{message}[/]")

    def __enter__(self):
        global _active_status_printer
        _active_status_printer = self
        self._status = console.status(
            f"[{STYLE_ACCENT}]{self._message}[/]",
            spinner="dots",
        )
        self._status.__enter__()
        return self

    def __exit__(self, *args):
        global _active_status_printer
        _active_status_printer = None
        if self._status is not None:
            self._status.__exit__(*args)
            self._status = None


# ═══════════════════════════════════════════════════════════════════════════
# Fusion IPC helpers
# ═══════════════════════════════════════════════════════════════════════════

#: The design (the front end's session id) the next kernel request is for.
#: The kernel holds several designs open and a request that names none acts on
#: whichever was used last, which is how switching designs in the Mac app's
#: sidebar used to leave the kernel on the wrong part. Set by whoever begins a
#: turn for a session (`use_design`); a request can still name another with
#: `design=`. Fusion has one document per design already and ignores it.
_active_design: str | None = None


_design_local = threading.local()


def use_design(design: str | None) -> None:
    """Direct kernel requests at *design* from here on. None undirects them.

    Inside `scoped_design` it changes only this thread's design, so a replay
    on another kernel (a past version drawn for the Project page) never moves
    the design a run on another thread is building."""
    if getattr(_design_local, "scoped", False):
        _design_local.design = str(design) if design else None
        return
    global _active_design
    _active_design = str(design) if design else None


def active_design() -> str | None:
    if getattr(_design_local, "scoped", False):
        return _design_local.design
    return _active_design


class scoped_design:
    """`with llm.scoped_design():` — this thread's `use_design` is its own."""

    def __enter__(self):
        self._before = (getattr(_design_local, "scoped", False),
                        getattr(_design_local, "design", None))
        _design_local.scoped, _design_local.design = True, None
        return self

    def __exit__(self, *exc):
        _design_local.scoped, _design_local.design = self._before
        return False


def send_request_to_fusion(request_type: str, script: str | None = None,
                           *, timeout: float | None = None, **extra) -> dict:
    """
    Write a request to fusion_request.json, then block until Fusion writes a
    matching response to fusion_response.json.

    Args:
        request_type: "execute_script", "get_state", or "revert"
        script:       Python source string (required for execute_script)
        timeout:      seconds to wait, instead of `response_timeout(script)`.
                      A caller that must not hold a user up passes a short one.
        **extra:      additional request fields (e.g. revert's timeline_marker)

    Returns the full response dict.
    """
    if backend.is_kernel():
        return _kernel_request(request_type, script, timeout=timeout, **extra)
    extra.pop("design", None)

    request_id = str(uuid.uuid4())
    request: dict = {"request_id": request_id, "type": request_type, **extra}
    if script is not None:
        request["script"] = script

    tmp = REQUEST_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(request, indent=2), encoding="utf-8")
    tmp.replace(REQUEST_PATH)

    return _wait_for_response(
        request_id, response_timeout(script) if timeout is None else timeout)


def _kernel_request(request_type: str, script: str | None = None,
                    *, timeout: float | None = None, **extra) -> dict:
    """The same request, sent to Athena's own kernel instead of to Fusion.

    Everything above this function is unchanged by which CAD is underneath:
    the request types, the response's keys and the state inside it are the
    contract both backends keep. What differs is what cannot go wrong. There
    is no installed copy to be stale, no window for a dialog to block or for
    macOS to throttle, and a kernel that dies is restarted with the design at
    its last good step.

    A script that succeeds is rendered to the same four files the add-in
    wrote, so the review sheet is built exactly as before.
    """
    fields = dict(extra)
    if script is not None:
        fields["script"] = script
    design = fields.pop("design", None) or active_design()
    if design:
        fields["design"] = design
    if request_type == "execute_script":
        # `render=False` is `no_render`'s request; the kernel's own word for
        # "no render" is an empty set of paths.
        fields["render"] = ({} if extra.get("render") is False else
                            {"iso": str(RENDER_PATH),
                             **{label.lower(): str(path)
                                for label, path in RENDER_VIEW_PATHS.items()}})
    wait = response_timeout(script) if timeout is None else timeout
    try:
        return kernel_client.active().request(
            request_type, timeout=wait, poll=raise_if_cancelled, **fields)
    except kernel_client.KernelTimeout:
        raise PipelineError(
            f"Timed out after {wait:g}s waiting for the CAD kernel. It is "
            f"still working on that operation; one this slow is usually a "
            f"boolean over hundreds of faces, so build it in smaller pieces."
        ) from None
    except kernel_client.KernelError as exc:
        raise PipelineError(str(exc)) from None


#: A gear train on the kernel is ONE call with no pieces to count, so its
#: size is read off the call: the tooth counts it names, or the gears it
#: assembles.
_KERNEL_TRAIN = re.compile(r"ops\.gear_train\(\s*teeth='([^']*)'")
_KERNEL_ASSEMBLE = re.compile(r"ops\.assemble_gears\([^)]*?gears='([^']*)'")


def response_timeout(script: str | None) -> float:
    """How long to wait for this request: RESPONSE_TIMEOUT_SECONDS, plus
    MACRO_PIECE_SECONDS for every piece a macro script announces.

    On the kernel a train is a single call, so the pieces are counted from
    its arguments: each gear level is built, filed and jointed, and linked,
    and a train with double gears measured 5 to 17 seconds for three or four
    shafts. A script with no train in it still waits exactly the base time.
    """
    script = script or ""
    pieces = script.count("print('── ")
    for teeth in _KERNEL_TRAIN.findall(script):
        pieces += 3 * len(re.findall(r"\d+", teeth))
    for gears in _KERNEL_ASSEMBLE.findall(script):
        pieces += 2 * len([g for g in gears.split(",") if g.strip()])
    return RESPONSE_TIMEOUT_SECONDS + MACRO_PIECE_SECONDS * pieces


def _wait_for_response(request_id: str, timeout: float | None = None) -> dict:
    """
    Poll fusion_response.json until its request_id matches *request_id*.
    Raises PipelineError on timeout, PipelineCancelled if the user hits Stop.
    """
    timeout = RESPONSE_TIMEOUT_SECONDS if timeout is None else timeout
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        raise_if_cancelled()
        if RESPONSE_PATH.exists():
            try:
                text = RESPONSE_PATH.read_text(encoding="utf-8")
                response = json.loads(text)
                if response.get("request_id") == request_id:
                    return response
            except (json.JSONDecodeError, OSError):
                pass
        time.sleep(0.4)

    raise PipelineError(_bridge_timeout_message(request_id, timeout))


def _read_ack() -> dict | None:
    """The add-in's last receipt, or None when there is none to read."""
    try:
        ack = json.loads(ACK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ack if isinstance(ack, dict) and ack.get("request_id") else None


def _pid_alive(pid) -> bool | None:
    """Whether a process still exists; None when that cannot be asked safely.

    Never on Windows: there, signal 0 is CTRL_C_EVENT, so the question would
    interrupt the process it is asking about.
    """
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if os.name == "nt":
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def _installed_addin_targets() -> list[str]:
    """The checkouts the installed add-in copies point at, read off disk.

    Best-effort and read-only: the installer's own lookup, never its install.
    What Fusion is RUNNING can still differ — the add-in reads project_path.txt
    at import — so this is evidence, not proof.
    """
    try:
        import install_action_runner_addin as installer
        destinations, _found = installer.addin_destinations()
        targets = [installer._current_target(d) for d in destinations if d.exists()]
    except Exception:
        return []
    return [t for t in dict.fromkeys(targets) if t]


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds}s" if seconds < 120 else f"{seconds // 60} min"


def _bridge_timeout_message(request_id: str,
                            timeout: float | None = None) -> str:
    """Say WHICH of the two faults that end in a timeout this one was.

    The add-in never saw the request (stopped, or watching another checkout —
    20260918_094710 was diagnosed only by reading the add-in's own log), or
    Fusion took it and has not finished (a dialog nobody can see, or macOS
    throttling a Fusion on another Space). The add-in's receipt separates them.
    With no receipt at all the add-in predates it, and the message says only
    what it always said: an enhancement, never a dependency.
    """
    waited = RESPONSE_TIMEOUT_SECONDS if timeout is None else timeout
    head = f"Timed out after {waited:g}s waiting for Fusion to respond. "
    ack = _read_ack()
    if ack is None:
        # Two different faults end here and the message has to name both,
        # because nothing on this side can tell them apart. The second is the
        # one the record is full of, and the old message sent the user to
        # check an add-in that was running fine.
        return head + (
            "Either the Athena Action Runner add-in is not running (or no design is "
            "open), or Fusion is still busy with the script, or waiting on a dialog. "
            "Bring Fusion to the front to see which."
        )

    now = time.time()
    picked = ack.get("picked_up_at")
    if ack.get("request_id") == request_id:
        since = f" {_ago(now - picked)} ago" if isinstance(picked, (int, float)) else ""
        if ack.get("stage") == "started":
            return head + (
                f"The add-in picked this request up{since} and Fusion started running "
                "it, but has not finished: it is busy with a slow operation, throttled "
                "by macOS, or waiting on a dialog nobody can see. Bring Fusion to the "
                "front to see which."
            )
        return head + (
            f"The add-in picked this request up{since}, but Fusion's main thread never "
            "started it: a dialog, or an earlier script, is holding Fusion. Bring "
            "Fusion to the front to see which."
        )

    root = str(ACK_PATH.parent.resolve())
    parts = [head + (
        "The Athena Action Runner add-in never picked this request up, so Fusion "
        "was never asked to run it. The add-in is stopped, or it is watching a "
        f"different checkout than this one ({root})."
    )]
    elsewhere = [t for t in _installed_addin_targets()
                 if str(Path(t).expanduser().resolve()) != root]
    if elsewhere:
        parts.append("The installed add-in points at: " + ", ".join(elsewhere)
                     + " — run install_action_runner_addin.py from this checkout.")
    acked_root = ack.get("project_root")
    if (isinstance(acked_root, str) and acked_root
            and str(Path(acked_root).expanduser().resolve()) != root):
        parts.append(f"Its last receipt here named {acked_root}.")
    if isinstance(picked, (int, float)):
        last = f"The last request it did pick up here was {_ago(now - picked)} ago"
        alive = _pid_alive(ack.get("pid"))
        if alive is False:
            last += ", by a Fusion process that is no longer running"
        parts.append(last + ".")
    parts.append("Stop and Run it in Fusion (Utilities > Add-Ins > Athena Action "
                 "Runner); an add-in reads its checkout only when it starts.")
    return " ".join(parts)


def get_fusion_state(timeout: float | None = None) -> dict:
    """Ask Fusion for the current design state. Returns the full response dict.

    *timeout* shortens the wait for a read that is only a convenience — the
    lead's pre-turn sync — so a stopped add-in costs a chat turn seconds rather
    than the full `RESPONSE_TIMEOUT_SECONDS`. A request abandoned that way is
    harmless: responses are matched by request id, and the next request
    replaces the file.
    """
    return send_request_to_fusion("get_state", timeout=timeout)


def addin_gone() -> bool:
    """True only when the add-in's last receipt names a Fusion process that no
    longer exists. Anything that cannot be told — no receipt, no pid, a
    platform where the question cannot be asked — is False, so a caller skips
    a read only on positive evidence that nothing would answer it."""
    if backend.is_kernel():
        return False                 # the kernel is restarted on demand
    ack = _read_ack()
    return bool(ack) and _pid_alive(ack.get("pid")) is False


def run_script_in_fusion(script: str) -> dict:
    """Execute *script* in Fusion. Returns the full response dict.

    Inside a `no_render` block the response carries no new render: see there.
    """
    if rendering():
        return send_request_to_fusion("execute_script", script=script)
    return send_request_to_fusion("execute_script", script=script, render=False)


#: Said on Fusion, where there is nothing to call: a guarded script's
#: postconditions are checked inside the kernel's transaction.
SCRIPT_NEEDS_KERNEL = (
    "A guarded script needs Athena's own CAD: its postconditions are checked "
    "inside the kernel's transaction. Switch to it (/cad athena in the "
    "terminal, Design > Build In in the app) and build the part there.")


def run_script_guarded(script: str, expect: dict) -> dict:
    """Execute *script* in the kernel with its declared postconditions
    (`kernel/athena_kernel/guard.py`). The reply is `run_script_in_fusion`'s,
    plus `postconditions`; a violated one comes back as a failure whose
    transaction was aborted, so the design is as it was.

    Raises `PipelineError` on Fusion, which has no such operation (frozen,
    CAD_BACKEND.md section 11).
    """
    if not backend.is_kernel():
        raise PipelineError(SCRIPT_NEEDS_KERNEL)
    if rendering():
        return send_request_to_fusion("execute_script", script=script, expect=expect)
    return send_request_to_fusion("execute_script", script=script, expect=expect,
                                  render=False)


#: Said on Fusion, where there is nothing to call: the measurements read the
#: kernel's own solids (CAD_BACKEND.md, section 11), so Fusion gets none.
MEASURE_NEEDS_KERNEL = (
    "Measuring needs Athena's own CAD. Switch to it (/cad athena in the "
    "terminal, Design > Build In in the app) and build the part there.")


def measure(query: str, design: str | None = None, **args) -> dict:
    """Ask the kernel one measurement of the part as it stands, and return the
    answer (`distance`, `clearance`, `interference`, `wall_thickness`,
    `section`; see `kernel/athena_kernel/measure.py` for each one's arguments).

    Reads the design and changes nothing. Raises `PipelineError` with the
    kernel's sentence when it refuses (an unknown body, a plane that is not
    one), and on Fusion, which has no such operation.
    """
    if not backend.is_kernel():
        raise PipelineError(MEASURE_NEEDS_KERNEL)
    fields = {"design": design} if design else {}
    reply = send_request_to_fusion("measure", query=query, args=args,
                                   timeout=MEASURE_TIMEOUT_SECONDS, **fields)
    if reply.get("status") != "success":
        error = str(reply.get("error") or "the CAD kernel gave no answer")
        error = error.strip().splitlines()[-1] if error.strip() else error
        raise PipelineError(re.sub(r"^\w+Error: ", "", error))
    return reply["measurement"]


#: A wall measurement stops itself at 20 s, and the other four are quicker.
MEASURE_TIMEOUT_SECONDS = 60.0

#: The formats `export_part` writes, by the extension it is asked for: STEP
#: for other CAD, STL and 3MF for printing. The kernel's `handle_export`
#: also writes OBJ; nobody has asked for it.
EXPORT_SUFFIXES = (".step", ".stp", ".stl", ".3mf")

#: Said on Fusion, where there is nothing to call: Fusion is frozen (see
#: CAD_BACKEND.md, section 11), so it gets no export template.
EXPORT_NEEDS_KERNEL = (
    "Exporting needs Athena's own CAD. Switch to it (/cad athena in the "
    "terminal, Design > Build In in the app), build the part there, then "
    "export it.")

#: A STEP of a large assembly is the slowest of the three; a mug writes in
#: well under a second.
EXPORT_TIMEOUT_SECONDS = 120.0


def export_part(path: str | Path, bodies: list[str] | None = None,
                design: str | None = None) -> dict:
    """Write the part as it stands to *path*, in the format its extension names.

    Returns the kernel's response with `path` (absolute) and `bytes` set.
    Raises `PipelineError` with a sentence a user can read: on Fusion, for a
    format it does not write, for a folder that is not there, or for anything
    the kernel refused ("there is nothing to export").

    The kernel writes into a hidden folder beside *path* and the file is moved
    into place whole, so a slicer or a Finder preview watching the folder never
    reads half a file, and a failed export leaves an earlier one untouched. The
    folder, not a scratch name, because a STEP file records its own file name
    in its header.
    """
    if not backend.is_kernel():
        raise PipelineError(EXPORT_NEEDS_KERNEL)
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() not in EXPORT_SUFFIXES:
        raise PipelineError(f"Cannot export to {path.suffix or path.name!r}: "
                            "use .step, .stl or .3mf.")
    if not path.parent.is_dir():
        raise PipelineError(f"The folder {path.parent} does not exist.")
    import tempfile
    scratch = Path(tempfile.mkdtemp(prefix=".athena-export-", dir=path.parent))
    written = scratch / path.name
    fields = {"bodies": list(bodies)} if bodies else {}
    if design:
        fields["design"] = design
    try:
        reply = send_request_to_fusion("export", path=str(written),
                                       timeout=EXPORT_TIMEOUT_SECONDS, **fields)
        if reply.get("status") != "success" or not written.is_file():
            error = str(reply.get("error") or "the CAD kernel wrote no file")
            # The kernel names the exception ("KernelError: ..."); the
            # sentence after it is the part a user can act on.
            error = error.strip().splitlines()[-1] if error.strip() else error
            raise PipelineError("The part could not be exported: "
                                + re.sub(r"^\w+Error: ", "", error))
        os.replace(written, path)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return {**reply, "path": str(path), "bytes": path.stat().st_size}


_render_tls = threading.local()


class no_render:
    """Within the block, a script that succeeds is NOT followed by a render.

    THE RENDER WAS MOST OF EVERY FUSION STEP. After each successful script the
    add-in turns the camera to front, right, top and iso, fits and saves each,
    and the add-in's own log times it: a script that succeeds takes 7 s even
    when it deletes nothing, and one that fails — which renders nothing —
    answers inside the same second (20261008_181909). In a five-action batch
    four of those five renders are overwritten before anything reads them, and
    the user watches the camera swing four times per action for it. So every
    action of a batch but the last runs inside this block.

    A context rather than an argument because `run_script_in_fusion` is the
    one seam every test of the build loop replaces, with a one-argument fake;
    the request is the only thing that has to know, and it reads this. An add-in
    older than the `render` field ignores it and renders as before, which is
    the old behaviour and never a wrong one.
    """

    __slots__ = ("_previous",)

    def __enter__(self):
        self._previous = rendering()
        _render_tls.on = False
        return self

    def __exit__(self, *exc):
        _render_tls.on = self._previous
        return False


def rendering() -> bool:
    """False inside a `no_render` block."""
    return getattr(_render_tls, "on", True)


#: Moves the session into an empty design when the open one is not empty.
#:
#: Nothing in this system ever cleared the document between runs, and the cost
#: of that is the single largest error class in the whole logged history: 74 of
#: 217 Fusion failures are `RuntimeError: 3 : param name is not valid`, which is
#: what Fusion says when `userParameters.add(name, ...)` is handed a name that
#: is ALREADY TAKEN. The message names neither the parameter nor the cause, so
#: one logged run retried it 31 times in a row. The rest of the damage is worse
#: for being silent: run 20260728_224517 opened onto a previous run's mug, so
#: `b.name = 'MugBody'` was silently disambiguated to `MugBody (1)`, the next
#: step's `itemByName('MugBody')` shelled the PREVIOUS run's body, and every
#: measured check downstream — bbox_fill, base_footprint, the envelope, genus —
#: was then computed over a chimera of two runs' geometry.
#:
#: A NEW document rather than a cleared one, deliberately: Fusion's only way to
#: empty a design is to delete its timeline, and this system does not get to
#: destroy whatever the user had open. The old document stays open, untouched,
#: in its own tab.
FRESH_DOCUMENT_SCRIPT = '''\
leftovers = []


def _note(count, label):
    if count:
        leftovers.append(str(count) + " " + label + ("s" if count != 1 else ""))


try:
    _note(design.timeline.count, "timeline feature")
except Exception:
    pass
try:
    _note(design.userParameters.count, "user parameter")
except Exception:
    pass
try:
    _note(root.bRepBodies.count, "body")
except Exception:
    pass

if leftovers:
    # adsk enum member names are not stable across Fusion builds and this
    # add-in's own log carries 99 failures of documented members, so resolve
    # it the way save_render() does. 0 is FusionDesignDocumentType's value.
    kind = getattr(adsk.core.DocumentTypes, "FusionDesignDocumentType", 0)
    _new_doc = app.documents.add(kind)
    # documents.add() does NOT always bring the new document forward
    # synchronously. Found live: the IDENTICAL call, same machine, same
    # script, activated immediately on some runs and not on others seconds
    # apart. Verified with a bounded retry rather than trusted outright,
    # because the failure this guards is silent -- a build that inherits the
    # old document while believing it holds a clean one.
    _activated = _new_doc.isActive
    if not _activated:
        for _ in range(20):
            if hasattr(adsk, "doEvents"):
                adsk.doEvents()
            if _new_doc.isActive:
                _activated = True
                break
    if _activated:
        print("MOVED TO A NEW DOCUMENT — left behind: " + ", ".join(leftovers))
    else:
        # Reported, not swallowed: a silent failure here looks EXACTLY like a
        # clean sheet, which is the confusion this whole function exists to
        # remove. start_in_clean_document reads this line and says so to the
        # user instead of claiming a clean start it does not have.
        print("COULD NOT ACTIVATE THE NEW DOCUMENT — left behind: "
             + ", ".join(leftovers))
else:
    print("ALREADY EMPTY")
'''

#: Switch a Part-intent design to Hybrid. Its own constant because it has to run
#: in BOTH places a run can end up building: the fresh document
#: FRESH_DOCUMENT_SCRIPT creates, and the already-empty document
#: `start_in_clean_document` otherwise leaves alone -- which is exactly where
#: 20260915_162934 and 20260915_164001 built, since Fusion's STARTUP document
#: was empty and Part intent.
HYBRID_INTENT_SCRIPT = '''\
# A PART DESIGN CANNOT HOLD A SECOND COMPONENT. Fusion 2705 gave every design an
# intent -- Part, Assembly or Hybrid -- and the blank document it opens at STARTUP
# is Part, while one made by documents.add() is Hybrid. So a run that found the
# startup document empty built into it, and 20260915_164001's make_component
# failed with "Part Design documents can only contain one component": every
# hinge, every filed part, every joint. HYBRID, never Assembly -- measured live:
# an Assembly design refuses to hold bodies in a component ("Cannot copy a body
# into this component"), and every body-maker here builds bodies and files them.
# Part -> Hybrid is a documented, supported change. An enhancement, never a
# dependency: an older Fusion has no designIntent at all, and that is silent.
try:
    _dit = getattr(adsk.fusion, "DesignIntentTypes", None)
    _des = adsk.fusion.Design.cast(app.activeProduct)
    if _dit is not None and _des is not None and hasattr(_des, "designIntent"):
        if _des.designIntent == _dit.PartDesignIntentType:
            _des.designIntent = _dit.HybridDesignIntentType
            if _des.designIntent == _dit.HybridDesignIntentType:
                print("DESIGN INTENT: Part -> Hybrid, so parts can be filed")
            else:
                print("DESIGN INTENT STILL PART -- this document cannot hold "
                      "a second component")
except Exception as _exc:
    print("DESIGN INTENT NOT CHANGED -- " + str(_exc)[:160])
'''

# Appended rather than inlined, so the two can never disagree about the rule.
FRESH_DOCUMENT_SCRIPT = FRESH_DOCUMENT_SCRIPT + HYBRID_INTENT_SCRIPT



def document_leftovers(state: dict | None) -> list[str]:
    """What an open document already holds that a fresh run would collide with.

    Read from the state the pipeline already has rather than from Fusion, so
    the decision to move documents costs no extra round-trip and the note the
    user sees names the real contents.
    """
    if not state:
        return []
    out = []
    for key, label in (("bodies", "body"), ("timeline", "timeline feature"),
                       ("parameters", "user parameter")):
        n = len(state.get(key) or [])
        if n:
            out.append(f"{n} {label}" + ("s" if n != 1 else ""))
    return out


def revert_design_to(timeline_marker: int, param_names: list[str],
                     design_name: str = "") -> dict:
    """
    Roll the design back to a baseline recorded at the start of a design run:
    delete timeline features past *timeline_marker* and any user parameter not
    in *param_names*. Used when the user edits an earlier message, discarding
    the run that produced the geometry. Returns the full response dict.

    *design_name* is the document the baseline was recorded in. The add-in
    refuses to revert a different one: the marker is only an index, so applied
    to another design it would delete whatever happened to sit past it — which
    could be work this system never created.
    """
    return send_request_to_fusion("revert",
                                  timeline_marker=int(timeline_marker),
                                  param_names=list(param_names),
                                  design_name=str(design_name))


def ensure_fusion_ready():
    """
    Check that the Fusion add-in has been started at least once (i.e.,
    fusion_response.json exists).  Raises PipelineError with helpful
    instructions if not.

    On the kernel backend this STARTS the kernel instead: there is nothing for
    the user to open, so "ready" is something Athena does rather than checks.
    """
    if backend.is_kernel():
        try:
            kernel_client.active().start()
        except kernel_client.KernelError as exc:
            raise PipelineError(str(exc)) from None
        return
    if not RESPONSE_PATH.exists():
        raise PipelineError(
            "Fusion has not started the Athena Action Runner add-in yet.\n"
            "  1. Open Autodesk Fusion and open or create a design.\n"
            "  2. Go to Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins.\n"
            "  3. Select 'Athena Action Runner', enable 'Run on Startup', click Run.\n"
            "  4. The add-in will create fusion_response.json when it starts."
        )


# ═══════════════════════════════════════════════════════════════════════════
# Review imagery (ISO render → multi-view contact sheet)
# ═══════════════════════════════════════════════════════════════════════════

# Ortho views older than this relative to the ISO render are treated as
# leftovers from an earlier run rather than companions of the current one.
_VIEW_SYNC_TOLERANCE_S = 120

#: 2x2 layout the reviewers are told to expect. Keep in sync with the
#: "WHAT YOU RECEIVE" section of agents/analysisAgent.py.
_SHEET_CELL = (640, 360)

#: Timeline entries shown in the state text before the middle is elided. Must
#: comfortably exceed a typical part's feature count so nothing is hidden on
#: ordinary work; the elision keeps both the base construction and the
#: finishing pass visible on long ones.
TIMELINE_SHOWN = 24


def _fresh_views() -> dict[str, Path]:
    """Ortho renders written alongside the current ISO render, if any."""
    if not RENDER_PATH.exists():
        return {}
    iso_mtime = RENDER_PATH.stat().st_mtime
    fresh = {}
    for label, path in RENDER_VIEW_PATHS.items():
        if path.exists() and abs(path.stat().st_mtime - iso_mtime) <= _VIEW_SYNC_TOLERANCE_S:
            fresh[label] = path
    return fresh


#: How wide a strip at each side of a render is taken to be background. Fusion
#: fits the part to the viewport with a margin, so the outermost columns are
#: sky on every healthy render; wider than this and a part that sits low in the
#: frame starts contaminating its own background estimate.
_SILHOUETTE_BORDER = 8

#: How far a pixel must be from its row's background, summed over R+G+B, to
#: count as part. Deliberately generous: what this has to separate is a shaded
#: grey solid from a pale sky, which is tens of levels apart, and a tight
#: threshold would eat the part's own darkest shading.
_SILHOUETTE_TOLERANCE = 28

#: The band of frame coverage a silhouette has to land in to be shown at all.
#: Outside it the extraction did not work — nothing found means the part is off
#: frame or the same colour as the sky, and almost everything found means the
#: background model failed and the cell is a black rectangle. A black rectangle
#: presented to a reviewer as the part's outline is worse than no cell, so the
#: cell is DROPPED rather than shown, which is the D0 rule ("a check that could
#: not run is reported, never passed off as one that did") applied to a
#: picture. Wide on purpose: a fitted render lands between about a tenth and
#: two thirds, so this only ever rejects the plainly broken.
_SILHOUETTE_COVERAGE = (0.005, 0.80)


def _silhouette(path: Path, size: tuple[int, int]):
    """The part as a black shape on white, or None if that could not be read.

    WHY A SHEET OF SHADED RENDERS NEEDS THIS. Every cell of the review sheet is
    a shaded viewport capture, and shading is exactly what hides an outline: a
    grey cylinder against a grey sky, lit from one side, reads as a soft blob,
    and the judgement this project cannot make — is the silhouette the one the
    plan committed to — is a judgement about that outline. A vision model given
    a flat black shape on white is being asked a far easier question than one
    given the same shape shaded.

    THE BACKGROUND IS MODELLED PER ROW, which is what makes Fusion's default
    gradient sky come out as background rather than as part of the object. A
    single sampled colour works on a flat background and turns the bottom half
    of a graduated one into solid black. The estimate is the mean of the two
    border strips on that row, computed by squashing each strip to one column
    and stretching it back — Pillow's own resampling, rather than a per-pixel
    loop over a quarter of a million pixels.

    Its limit, stated rather than hidden: a part that runs off the side of the
    frame contaminates its own background estimate on those rows. Fusion fits
    the view with a margin so that is rare, and when it does happen the
    coverage guard is what catches it.
    """
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return None
    try:
        with Image.open(path) as opened:
            img = opened.convert("RGB").resize(size, Image.LANCZOS)
        width, height = img.size
        strip = min(_SILHOUETTE_BORDER, max(1, width // 8))
        left = img.crop((0, 0, strip, height)).resize((1, height), Image.BOX)
        right = img.crop((width - strip, 0, width, height)).resize((1, height),
                                                                   Image.BOX)
        row_bg = ImageChops.blend(left, right, 0.5).resize((width, height),
                                                           Image.NEAREST)
        diff = ImageChops.difference(img, row_bg).convert("L")
        # convert("L") is a luminance-weighted mix, so a difference that sits
        # in the blue channel alone is under-counted; the tolerance is scaled
        # to what that mix actually produces rather than to a raw R+G+B sum.
        mask = diff.point(lambda v: 255 if v * 3 > _SILHOUETTE_TOLERANCE else 0)
        filled = sum(mask.histogram()[255:])
        coverage = filled / float(width * height)
        low, high = _SILHOUETTE_COVERAGE
        if not low <= coverage <= high:
            return None
        # PURE black on pure white, not a dark grey: the whole value of this
        # cell is maximum contrast at the outline, and a near-black ink also
        # reads as "shaded" to anything measuring whether the extraction
        # worked.
        out = Image.new("RGB", (width, height), (255, 255, 255))
        out.paste((0, 0, 0), (0, 0), mask)
        return out
    except Exception:  # noqa: BLE001 — a review image is never worth aborting for
        return None


def _sheet_cells(views: dict, reference: Path | None = None) -> list:
    """The review sheet's cells in order, as (label, path-or-image) pairs.

    Split out from the compositing so a test can read the LABELS rather than
    infer them from the sheet's pixel height. That inference is what the
    reference-photo check used to rest on — "the sheet grew a row, so the cell
    must be in it" — which stops being true the moment the row happens to have
    space, and said nothing about which cell had been added either way.
    """
    cells: list = [("ISO", RENDER_PATH)]
    cells += [(k, views[k]) for k in RENDER_VIEW_PATHS if k in views]
    # THE OUTLINE, WHICH IS THE ONE CELL THE OTHERS CANNOT BE. Every view above
    # is a shaded capture, and shading is what hides an outline — a grey solid
    # on a grey sky reads as a soft blob. The judgement this project keeps
    # failing to make is about the SILHOUETTE, so it gets a cell in which the
    # silhouette is the only thing there is. Taken off the FRONT view when
    # there is one, since that is the profile, and off the ISO otherwise, which
    # is worth less and is still an outline. Silent when it cannot be read:
    # `_silhouette` returns None and the sheet is the sheet it always was.
    outline = _silhouette(views.get("FRONT", RENDER_PATH), _SHEET_CELL)
    if outline is not None:
        cells.append(("OUTLINE", outline))
    if reference is not None and Path(reference).exists():
        cells.append(("WANTED", Path(reference)))
    return cells


def build_review_sheet(reference: Path | None = None) -> Path | None:
    """Composite the renders — and the user's reference photo — into one image.

    A single ISO screenshot hides exactly what a design review needs to see —
    true proportions, stance, symmetry, and whether edges are broken. Fusion
    can only save one viewport at a time, and the vision endpoint takes one
    image per call, so the views are stitched here.

    *reference*, when given, is added as a final labelled cell. Without it the
    photo a user attached reaches only the requirements stage, where it is
    compressed into a text spec and then discarded — so on a "make me this"
    request nothing ever compares the built part to the picture, which is the
    single judgement that request is asking for.

    Returns the sheet, or None when it cannot be built — a missing Pillow, an
    add-in too old to write the ortho views, or any compositing failure. Every
    caller falls back to RENDER_PATH, so this is always an enhancement and
    never a dependency.
    """
    views = _fresh_views()
    if not views:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None

    try:
        cells = _sheet_cells(views, reference)
        cw, ch = _SHEET_CELL
        gutter = 4
        rows = (len(cells) + 1) // 2
        sheet = Image.new("RGB", (cw * 2 + gutter, ch * rows + gutter * (rows - 1)),
                          (32, 34, 38))

        try:
            font = ImageFont.load_default(size=26)
        except TypeError:      # Pillow < 10.1 — no scalable default font
            font = ImageFont.load_default()

        for i, (label, source) in enumerate(cells):
            if isinstance(source, Image.Image):
                tile = source.convert("RGB").resize((cw, ch), Image.LANCZOS)
            else:
                with Image.open(source) as img:
                    tile = img.convert("RGB").resize((cw, ch), Image.LANCZOS)
            draw = ImageDraw.Draw(tile)
            try:
                text_w = draw.textlength(label, font=font)
            except (AttributeError, TypeError):   # very old Pillow
                text_w = 13 * len(label)
            draw.rectangle((0, 0, text_w + 20, 34), fill=(20, 22, 26))
            draw.text((10, 5), label, fill=(255, 255, 255), font=font)
            # The OUTLINE cell is white to its edges, so it needs a border or
            # it bleeds into the sheet's own light gutter and stops reading as
            # a cell at all.
            if label == "OUTLINE":
                draw.rectangle((0, 0, cw - 1, ch - 1), outline=(90, 94, 102))
            sheet.paste(tile, ((i % 2) * (cw + gutter), (i // 2) * (ch + gutter)))

        sheet.save(REVIEW_SHEET_PATH)
        return REVIEW_SHEET_PATH
    except Exception:  # noqa: BLE001 — a review image is never worth aborting for
        return None


def review_image(reference: Path | None = None) -> Path | None:
    """The best image available for a design review: sheet > ISO > nothing."""
    return (build_review_sheet(reference)
            or (RENDER_PATH if RENDER_PATH.exists() else None))


#: Magic bytes → media type, for the image formats a vision endpoint takes.
#: A suffix is a claim about a file; these are the file saying it itself, which
#: matters because the two disagree routinely — a phone photo saved as
#: `photo.png` is still a JPEG, and the wrong label is sent to the model.
_IMAGE_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff",      "image/jpeg"),
    (b"GIF87a",            "image/gif"),
    (b"GIF89a",            "image/gif"),
    (b"BM",                "image/bmp"),
)


def image_mime(data: bytes) -> str | None:
    """The media type *data* actually is, or None when it is not an image."""
    for magic, mime in _IMAGE_MAGIC:
        if data.startswith(magic):
            return mime
    # WEBP is the one that needs two reads: "RIFF", four bytes of length, then
    # the form type. Matching "RIFF" alone would accept a WAV file.
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_data_url(path: Path | str) -> str | None:
    """*path* as a `data:` URL a vision endpoint can read, or None.

    The media type is READ OFF THE BYTES rather than assumed. `call_vision_model`
    hardcoded `data:image/png;base64,` and was correct only by accident: every
    image reaching it was written by the add-in or re-encoded by Pillow, and
    both produce PNG. The first photo a user picks off their own disk is the
    first one that is not.
    """
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    mime = image_mime(raw[:32])
    if mime is None:
        return None
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


# ═══════════════════════════════════════════════════════════════════════════
# State formatting (state dict → readable text for the LLM)
# ═══════════════════════════════════════════════════════════════════════════

def format_state_for_prompt(state: dict | None) -> str:
    """Convert a Fusion design state dict to concise human-readable text."""
    if not state:
        return "(no state — Fusion design may be empty or add-in not running)"

    lines = [f"Design: \"{state.get('design_name', 'Untitled')}\""]

    bodies = state.get("bodies", [])
    # The parts that are fixed in place. When there is one, it is the part
    # that stands, and a body anywhere else is not judged for standing.
    grounded = {str(c.get("name")) for c in (state.get("components") or [])
                if isinstance(c, dict) and c.get("is_grounded") is True
                and c.get("name")}
    if bodies:
        lines.append(f"Bodies ({len(bodies)}):")
        for b in bodies:
            # `or {}` rather than a default, because the add-in can send the
            # key with a NULL value where the read failed — and `.get(k, {})`
            # returns that None, which then raises on `.get("min")`. The same
            # normalisation `check_geometry` already uses for a malformed
            # `design_intent`, and the D0 rule applied to the formatter: a
            # could-not-measure must not take the whole prompt down with it.
            bb    = b.get("bounding_box_mm") or {}
            lo    = bb.get("min", [0, 0, 0])
            hi    = bb.get("max", [0, 0, 0])
            dims  = [f"{hi[i] - lo[i]:.1f}" for i in range(3)]
            # WHERE THE BODY IS, not only how big it is. The add-in exports the
            # bounding box as {min, max} and this rendered only the SIZE, which
            # threw the position away — so nothing in the whole state said where
            # a body actually sits. `extrude_rectangle` centres its block on the
            # origin, and 20260912_133121's builder read "length base_length,
            # width base_width" off the plan, hunted for corner edges at
            # (0,0)..(80,60), and found ZERO twice in a row; they are at
            # (±40,±30). The same shape cost 20260825_231559 a fillet step,
            # which searched a mug for edges near points it had placed wrongly
            # and reported "No edges found near attachment points".
            #
            # Every hand-written script that has to find an edge, a face or a
            # position needs this, and `run_script` is the ordinary path. It is
            # the `top_opening_mm2` failure in its worst form: not a field the
            # formatter forgot, but half of a field it prints.
            # NOT `span` — that name is taken by base_span_mm a few lines down,
            # and the first version of this shadowed it and rendered "80.0".
            extents = "  ".join(
                f"{ax} {lo[i]:.1f}..{hi[i]:.1f}"
                for i, ax in enumerate("xyz"))
            solid = "solid" if b.get("is_solid") else "surface"
            # bbox_fill and base_footprint are what make "is it the right
            # shape?" and "can it stand?" answerable from state alone — a
            # bounding box cannot tell a mug from a cone.
            extra = ""
            fill = b.get("bbox_fill")
            if fill is not None:
                # One decimal, not zero: a right cylinder is π/4 = 78.5% and a
                # 1° draft is 75.5%, so whole percents are enough for "is this
                # hollow" but not for "did the taper get built" — and the
                # builder is told to read this number for exactly that. At 0dp
                # both 78.0% and 78.5% render as "78%".
                extra += f"  fills {fill:.1%} of its box"
            # STANCE IS THE SPAN, NOT THE AREA. A recessed foot ring — which
            # design_knowledge asks for by name, and SIGNATURE_MOVES uses as
            # its worked example of a good signature — touches the table only
            # on a rim: 1018 mm² on a Ø85 mug against a flat disc's 5675, 18%
            # of the area and a better base, since a rim cannot rock. Printed
            # as an area alone that reads exactly like a spike, and a reported
            # run had a deliberate foot ring called a base too small to stand
            # on. The span is what separates them — a cone's apex spans ~0,
            # a foot ring spans the full width of the part.
            foot = b.get("base_footprint_mm2")
            span = b.get("base_span_mm")
            if foot is not None:
                extra += f"  base {foot:.0f} mm²"
                if foot < 1.0 and grounded and b.get("component") not in grounded:
                    # A hinge pin lies on its side and a lid's lowest point
                    # is a knuckle: neither stands on anything, and neither
                    # is meant to. Shouted as a fault, this was read by the
                    # inspector as the BOX having no base, in two live runs
                    # (20261002_071405, 20261002_095255) whose box measured
                    # 4578.56 and 4796.57 mm2.
                    extra += (" (not a fault: this body does not stand on its "
                              f"own; {' / '.join(sorted(grounded))} is the "
                              "part that stands)")
                elif foot < 1.0:
                    # Nothing touches at all, so the span says nothing extra.
                    extra += " (NO FLAT BASE — cannot stand)"
                elif isinstance(span, (int, float)) and not isinstance(span, bool) \
                        and span > 0:
                    extra += f" spanning {span:.0f} mm"
                    width = max(hi[0] - lo[0], hi[1] - lo[1])
                    # A solid base of that span would cover about π/4·span²
                    # (less for a round one, more for a square — so the ratio
                    # errs toward NOT calling a solid face a rim). Any real
                    # foot ring lands far under: a rim wide enough to reach
                    # 0.6 would be ~11% of the part's diameter, which is most
                    # of the base rather than a rim. The gap is wide on both
                    # sides, which is why one threshold can sit in it.
                    solid_equivalent = 0.7854 * span * span
                    if (width > 0 and span >= 0.9 * width
                            and foot < 0.6 * solid_equivalent):
                        extra += (" — the part's FULL width, so it stands on a"
                                  " rim or on feet rather than on a full face."
                                  " A small contact area at full span is a"
                                  " deliberate foot ring, NOT an unstable base")
            # Is the cavity OPEN? bbox_fill proves one exists and cannot prove
            # it is reachable: a mug shelled without removing the top face
            # weighs 0.173 against a correct one's 0.148, so both clear the
            # 0.55 that blocks a solid, and an observed part was exactly that
            # sealed canister. This is the only number that separates them, and
            # it was measured by the bridge, read by design_checks, and printed
            # to nobody — so the builder that had just sealed a vessel got the
            # state back with no sign of it, and the inspector judging by eye
            # had none either. `None` stays silent: could-not-measure is not
            # measured-and-sealed, and D0 reports that difference separately.
            opening = b.get("top_opening_mm2")
            if isinstance(opening, (int, float)) and not isinstance(opening, bool):
                if opening > 0:
                    extra += f"  top opening {opening:.0f} mm²"
                else:
                    extra += ("  TOP SEALED (no opening — shelled with the top "
                              "face left on)")
            # DOES THE FORM FLOW, OR IS IT STACKED PIECES? A crease and a
            # blend are the same edge to every other number on this line —
            # same face count, same edge count, same box, same fill, same
            # genus — so a plan that asked for a shoulder radius and got a
            # sharp step reads here exactly like one that got the radius.
            # Fusion states tangency outright per edge, so this is the one
            # number that can tell them apart. `None` stays silent: an add-in
            # that could not read the flag must not report a part as having no
            # blends anywhere, which is the D0 rule the base and the opening
            # already follow.
            # What it is made of. Only the kernel reports this: Fusion's
            # state never carried a material, which is why a correct materials
            # build read as five scripts that changed nothing.
            material = b.get("material")
            if isinstance(material, str) and material:
                mass = b.get("mass_g")
                extra += (f"  material {material}"
                          + (f" ({mass:g} g)" if isinstance(mass, (int, float))
                             and not isinstance(mass, bool) else ""))
            tangent = b.get("tangent_edges")
            if isinstance(tangent, int) and not isinstance(tangent, bool):
                if tangent > 0:
                    extra += f"  {tangent} tangent edge(s)"
                else:
                    extra += ("  NO TANGENT EDGES (every junction on it is a "
                              "hard crease — nothing blends into anything)")
            # Topology and manufacturability. A field the reviewers are told to
            # read and the state never prints is a measurement that reaches
            # nobody — which is what happened here to `bbox_fill`'s precision,
            # so both of these are rendered the moment they exist.
            holes = b.get("through_holes")
            if isinstance(holes, int) and not isinstance(holes, bool):
                extra += f"  {holes} hole(s) through it"
                if holes == 0:
                    extra += " (a handle here would be a SLAB, not a loop)"
            # IS IT ONE PIECE? More than one lump means the body is in
            # pieces that share no material. Measured against Fusion
            # 2704.1.53 this does NOT happen when a join fails to overlap —
            # that leaves a second BODY, which the body list above already
            # shows — so this has never been seen to fire. Printed anyway,
            # because a part in pieces is unmakeable and the line costs
            # nothing on every part that is fine.
            lumps = b.get("disjoint_lumps")
            if isinstance(lumps, int) and not isinstance(lumps, bool) and lumps > 1:
                extra += (f"  IN {lumps} DISCONNECTED PIECES (a join that "
                          f"never happened — these do not touch)")
            overhang = b.get("max_overhang_deg")
            if isinstance(overhang, (int, float)) and not isinstance(overhang, bool):
                extra += f"  worst overhang {overhang:g}° from vertical"
                if overhang > 45:
                    extra += " (needs support to print)"
            # WHICH PART THIS BODY BELONGS TO. Absent, or None, means it is
            # loose in the root — which is every body in every run before
            # assemblies existed, so a single-part build's state reads exactly
            # as it always did.
            part = b.get("component")
            where = f"  [part: {part}]" if part else ""
            lines.append(
                f"  • {b.get('name', '?')} ({solid}): "
                f"{b.get('volume_cm3', 0):.2f} cm³  "
                f"BB {dims[0]}×{dims[1]}×{dims[2]} mm at {extents}  "
                f"{b.get('face_count', 0)} faces / {b.get('edge_count', 0)} edges"
                f"{extra}{where}"
            )
    else:
        lines.append("Bodies: none")

    # ── the assembly ────────────────────────────────────────────────────────
    #
    # Printed the moment it exists, and silent otherwise. Two parts hinged
    # together and two parts merely sitting next to each other are the same
    # bodies in the same places, so this is the ONLY part of the state that
    # says a design is a mechanism — and a field the agents are told to read
    # while the state never prints it is a measurement that reaches nobody,
    # which is the exact failure `top_opening_mm2` had for months.
    components = state.get("components") or []
    joints = state.get("joints") or []
    if components:
        lines.append(f"Parts ({len(components)}):")
        for c in components:
            bits = [f"{c.get('body_count', '?')} bodies"]
            origin = c.get("origin_mm")
            if isinstance(origin, list) and len(origin) == 3 and any(origin):
                bits.append("at ({:g}, {:g}, {:g}) mm".format(*origin))
            if c.get("is_grounded"):
                bits.append("GROUNDED")
            if c.get("body_count") == 0:
                bits.append("— EMPTY, no geometry in this part")
            # LABELLED BY THE OCCURRENCE, never by the component. A joint
            # states its ends as occurrence names (`LidUnit:1`), and this
            # list printed component names (`LidUnit`) — two adjacent lists
            # naming the same part differently, so a reader cannot match a
            # joint's end to the part it moves. Worse for the case the
            # export is explicit about: a component instanced twice is two
            # physical parts and printed the SAME label twice, while the
            # joints told them apart. The occurrence name is the identifier
            # everything else in this section already uses.
            label = c.get("name") or c.get("component_name") or "?"
            lines.append(f"  • {label}: " + ", ".join(bits))
        # AN ASSEMBLY WITH NOTHING GROUNDED FLOATS. Said only when every part
        # could be asked and none answered yes — an older bridge that cannot
        # report `is_grounded` must not read as a floating assembly.
        if len(components) > 1 and all(
                c.get("is_grounded") is False for c in components):
            lines.append(
                "  NO PART IS GROUNDED — the whole assembly floats; ground the "
                "frame the others move on (make_component grounded yes)")
        if not joints:
            # The case worth naming: parts exist and nothing says how they
            # relate, which is an assembly that has been modelled and not
            # designed. Said only when there is more than one part, since a
            # single part has nothing to be jointed to.
            if len(components) > 1:
                lines.append(
                    "Joints: none — the parts have no stated relationship, so "
                    "nothing says which of them moves or how")

    # OUTSIDE the parts block. This used to be nested under it, so a state
    # carrying joints and no components dropped every one of them in
    # silence — and the joints are the half of an assembly no measurement of
    # the bodies can recover, which is the whole argument for exporting them.
    if joints:
        lines.append(f"Joints ({len(joints)}):")
        for j in joints:
            motion = j.get("motion") or "?"
            lines.append(
                f"  • {j.get('name', '?')}: {j.get('occurrence_one', '?')} "
                f"<-{motion}-> {j.get('occurrence_two', '?')}"
                + ("  (SUPPRESSED — this joint holds no degrees of freedom, "
                   "so these parts do not actually move)"
                   if j.get("is_suppressed") else ""))

    # Motion links: which joints move TOGETHER, and at what ratio. A gear
    # train whose joints carry no links is a set of gears spinning
    # independently with their teeth passing through each other.
    links = state.get("motion_links") or []
    if links:
        lines.append(f"Motion links ({len(links)}):")
        for ln in links:
            lines.append(
                f"  • {ln.get('name', '?')}: {ln.get('joint_one', '?')} "
                f"{ln.get('value_one') or '?'} <-> {ln.get('joint_two', '?')} "
                f"{ln.get('value_two') or '?'}"
                + (", reversed" if ln.get("is_reversed") else "")
                + ("  (SUPPRESSED — these joints no longer move together)"
                   if ln.get("is_suppressed") else ""))
    elif len(joints) > 1 and sum(
            1 for j in joints if j.get("motion") in ("revolute", "slider")) > 1:
        lines.append(
            "Motion links: none — every moving joint turns on its own. Gears "
            "that mesh need a [motion_link] per meshing pair")

    sketches = state.get("sketches", [])
    if sketches:
        lines.append(f"Sketches ({len(sketches)}):")
        for s in sketches:
            vis = "" if s.get("is_visible") else " (hidden)"
            where = f" in {s['component']}" if s.get("component") else ""
            # The curve BREAKDOWN, not just a total: "8 curves" is the same
            # number for a closed octagon and for eight loose lines, and the
            # kinds are what say which shapes the sketch can possibly make.
            kinds = s.get("curves") or {}
            detail = (" [" + ", ".join(f"{n} {k}" for k, n in kinds.items())
                      + "]") if kinds else ""
            # OPEN ENDS IS THE FIELD THE OLD EXPORT COULD NOT SAY. A profile
            # count is downstream of closure and answers a different question:
            # a sketch with a gap AND a stray circle still reports a profile.
            # None means could-not-tell and stays SILENT — the rule
            # base_footprint_mm2 already follows, since reading it as 0 would
            # report a broken sketch as a closed one.
            ends = s.get("open_ends")
            if ends:
                detail += (f"  {ends} LOOSE END(S) — its curves do not all "
                           f"meet, so this sketch is short of a closed loop")
            elif ends == 0 and not s.get("profile_count") \
                    and s.get("curve_count"):
                # ONLY WITH CURVES IN IT. A sketch holding nothing but a
                # point — which is what every [joint] leaves in each part it
                # connects — has no curve to close, and saying its "loops are
                # closed but enclose nothing" told the inspector of the first
                # live gear train that six sketches were broken.
                detail += ("  every curve meets another, and still no profile "
                           "— the loops are closed but enclose nothing")
            areas = s.get("profile_areas_mm2")
            if areas:
                shown = ", ".join(f"{a:g}" for a in areas)
                more = ("+" if s.get("profile_count", 0) > len(areas) else "")
                detail += f"  areas {shown}{more} mm²"
            lines.append(
                f"  • {s.get('name', '?')}{where}: {s.get('plane', '?')} plane  "
                f"{s.get('profile_count', 0)} profiles / "
                f"{s.get('curve_count', 0)} curves{vis}{detail}"
            )
    else:
        lines.append("Sketches: none")

    params = state.get("parameters", [])
    if params:
        param_strs = [
            f"{p.get('name', '?')}={p.get('expression', str(p.get('value_mm', 0)) + 'mm')}"
            for p in params
        ]
        lines.append(f"Parameters: {', '.join(param_strs)}")
    else:
        lines.append("Parameters: none")

    # Edge treatment as numbers. The timeline below says a fillet EXISTS; this
    # says how big, which is the whole of "do these radii form one family"
    # (D7). Absent means the bridge could not read them, not that there are
    # none — the timeline answers that — so the two say different things.
    radii = state.get("fillet_radii_mm")
    if isinstance(radii, list) and radii:
        shown = ", ".join(f"R{r:g}" for r in sorted(
            {r for r in radii if isinstance(r, (int, float))
             and not isinstance(r, bool)}))
        lines.append(f"Fillet radii: {shown or 'unreadable'}")

    timeline = state.get("timeline", [])
    if timeline:
        def _entry(t):
            # ROLLED BACK IS NOT BUILT. Fusion applies a feature only when the
            # timeline marker is past it, so an entry behind the marker is
            # listed and has no effect on any body — and printing it like the
            # rest tells the reader the part was filleted when it is sharp on
            # every edge. The add-in has exported this since the timeline did
            # and the state never said it, which is the `top_opening_mm2`
            # shape. Nothing here moves the marker, so this is silent on
            # every run the system drives itself; it speaks for a document
            # the user had rolled back, which AI_CAD_FRESH_DOCUMENT=0 allows.
            mark = ", ROLLED BACK — not applied to any body" \
                if t.get("is_rolled_back") is True else ""
            return f"{t.get('name', '?')}({t.get('entity_type', '?')}{mark})"

        # Elide the MIDDLE, never the end. Truncating the tail — which is what
        # timeline[:12] did — systematically hid the finishing features, because
        # fillets and chamfers are built last by design. The inspector is asked
        # to confirm the part was finished and the builder to confirm the fillet
        # is in the timeline, so cutting the tail removed exactly the evidence
        # both were told to look for, on precisely the parts complex enough to
        # need checking.
        if len(timeline) <= TIMELINE_SHOWN:
            shown = [_entry(t) for t in timeline]
        else:
            half = TIMELINE_SHOWN // 2
            shown = ([_entry(t) for t in timeline[:half]]
                     + [f"… {len(timeline) - 2 * half} more …"]
                     + [_entry(t) for t in timeline[-half:]])
        lines.append(f"Timeline ({len(timeline)}): " + "  →  ".join(shown))

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
# Prompt builders
# ═══════════════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════════════
# Pre-flight script validation
# ═══════════════════════════════════════════════════════════════════════════

#: Names the add-in pre-injects into every script's namespace. Keep in sync
#: with execute_user_script() in fusion_addin/ai_CAD_action_runner/.
FUSION_SCRIPT_GLOBALS = frozenset({
    "adsk", "app", "ui", "design", "root",
    "mm", "p3d", "val_mm", "val_deg",
    "poly", "arc_poly", "round_poly", "round_loop", "mirror_poly",
    "profile_of",
})

#: What a script running in Athena's own kernel can use without importing
#: anything. The kernel's own answer (`describe`) is the truth; this copy is
#: what lets a script be checked with no kernel running, and
#: `tests/test_kernel.py` holds the two equal.
KERNEL_SCRIPT_GLOBALS = frozenset({
    "App", "Part", "math", "V", "ops", "model", "helpers", "assembly",
    "measure", "pick", "KernelError",
    "doc", "body", "get_body", "add_body", "set_body", "remove_body",
    "rename_body", "body_names", "bbox", "param", "genus", "log", "face_xy",
    "face_xz", "round_loop", "cap_face", "flat_faces", "pick_edges",
    "one_solid",
})


def script_globals() -> frozenset:
    """The names the active backend injects into a script."""
    return KERNEL_SCRIPT_GLOBALS if backend.is_kernel() else FUSION_SCRIPT_GLOBALS


#: Helpers that are bare names, never attributes. Reaching for
#: `adsk.core.val_deg` (or the non-existent `adsk.core.degrees`) is a mistake
#: that cost three round-trips in a single observed run.
_BARE_HELPERS = frozenset({"mm", "p3d", "val_mm", "val_deg", "poly",
                           "arc_poly", "round_poly", "round_loop",
                           "mirror_poly", "profile_of"})
_ANGLE_TYPOS = {"degrees": "val_deg", "radians": "val_deg",
                "createByRealAngle": "val_deg"}

#: The injected helpers that draw a whole closed loop. A sketch one of these
#: touched has had its closure guaranteed already, so the topology check below
#: must not also judge whatever segments were drawn beside it.
_LOOP_HELPERS = frozenset({"poly", "arc_poly", "round_poly", "mirror_poly"})

#: API members whose ValueInput argument is a LENGTH, and the attributes a
#: length ValueInput gets assigned to. Everything the builder cheatsheets teach.
#: Scoped deliberately: `createByReal` is CORRECT for a unitless count, and
#: instructions.py uses it for pattern quantity, so a blanket ban would reject
#: the cheatsheet's own working code.
_DISTANCE_SINKS = frozenset({
    "setDistanceExtent", "setSymmetricExtent", "setTwoSidesExtent",
    "setOneSideToExtent", "addConstantRadiusEdgeSet", "setToEqualDistance",
    "setByOffset", "setThicknessExtent",
})
_DISTANCE_ATTRS = frozenset({
    "insideThickness", "outsideThickness", "thickness", "distance", "offset",
})
#: Same, for angles. createByReal takes RADIANS here — createByReal(360) is 57
#: revolutions — which both cheatsheets already warn about in prose.
_ANGLE_SINKS = frozenset({"setAngleExtent", "setAngleValue"})

#: The two Fusion members that take a `ValueInput` AND a `units: str` beside it.
#: Read out of a real surface table (Fusion 2704.1.53, 23,268 members): a scan
#: for a signature carrying both returns EXACTLY these two, and nothing else in
#: the whole API. The int is where the ValueInput sits; the units string is the
#: argument after it.
#:
#:   fusion.UserParameters.add(name, value: ValueInput, units: str, comment: str)
#:   fusion.CustomFeatureInput.addCustomParameter(
#:       id, label, value: ValueInput, units: str, isVisible: bool = True)
#:
#: Hand-written rather than read from the table at import, the choice
#: `_DISTANCE_SINKS` already makes: the generated table is gitignored, so it is
#: ABSENT on a fresh clone, and a check that goes quiet without it would be
#: silent in the ordinary case. `test_preflight` asserts this list against the
#: table WHEN one is present, so the two statements of the fact cannot drift.
_UNIT_DECLARING_VALUE_SLOTS = {"add": 1, "addCustomParameter": 2}

#: How many parameters one objection names before it says "and N more". Bounded
#: for the same reason the objection is grouped at all: the whole message has to
#: survive `_condense_error`'s front-truncation at `ERROR_PREVIEW_CHARS`.
_UNIT_OBJECTION_NAMES = 4

#: How many of the DECLARED unit there are in one INTERNAL unit. Fusion's
#: internal length is the centimetre and its internal angle the radian, so a
#: `createByReal` literal is already correct for `cm` and for `rad` and for a
#: unitless parameter — those are silent. Anything not listed is silent too: a
#: unit string this does not recognise could be mass, time or temperature, and
#: guessing at a factor would be worse than saying nothing.
_UNITS_PER_INTERNAL: dict[str, tuple[str, float]] = {
    # length, per centimetre
    "mm": ("length", 10.0), "millimeter": ("length", 10.0),
    "millimeters": ("length", 10.0), "millimetre": ("length", 10.0),
    "millimetres": ("length", 10.0),
    "cm": ("length", 1.0), "centimeter": ("length", 1.0),
    "centimeters": ("length", 1.0), "centimetre": ("length", 1.0),
    "centimetres": ("length", 1.0),
    "m": ("length", 0.01), "meter": ("length", 0.01),
    "meters": ("length", 0.01), "metre": ("length", 0.01),
    "metres": ("length", 0.01),
    "in": ("length", 1.0 / 2.54), "inch": ("length", 1.0 / 2.54),
    "inches": ("length", 1.0 / 2.54),
    "ft": ("length", 1.0 / 30.48), "foot": ("length", 1.0 / 30.48),
    "feet": ("length", 1.0 / 30.48),
    # angle, per radian
    "deg": ("angle", 180.0 / math.pi), "degree": ("angle", 180.0 / math.pi),
    "degrees": ("angle", 180.0 / math.pi),
    "rad": ("angle", 1.0), "radian": ("angle", 1.0),
    "radians": ("angle", 1.0),
}

#: Fusion API members that are PROPERTIES, not methods. Calling one raises
#: `TypeError: '<X>' object is not callable`, which names the type the property
#: returned and never the member that produced it — so the agent is told
#: nothing about what to change. Run 20260728_224517 lost steps 17 AND 18 to
#: `e.pointOnEdge(0.5)`, re-sending the identical call after being told only
#: "'Point3D' object is not callable".
#:
#: Every name here is checked against Python's own builtins as well: `count`
#: and `index` are properties in Fusion and REAL METHODS on str/list, so they
#: are deliberately absent — flagging `"abc".count("a")` would reject a valid
#: script, which is the one failure mode this file must not have.
#:
#: This list is HAND-WRITTEN and stays that way. `fusion_api_surface` derives
#: the same thing mechanically from a probe of the user's own Fusion, and the
#: two are UNIONED rather than swapped: a generated table can only ever add
#: catches, so a machine without one behaves exactly as this file always has.
_FUSION_PROPERTIES = frozenset({
    # geometry read off an entity
    "pointOnEdge", "boundingBox", "geometry", "worldGeometry", "evaluator",
    "minPoint", "maxPoint", "startPoint", "endPoint", "centroid", "origin",
    "startSketchPoint", "endSketchPoint", "normal", "area", "volume",
    "physicalProperties",
    # collections reached through the document
    "faces", "edges", "vertices", "bRepBodies", "sketches", "profiles",
    "userParameters", "rootComponent", "timeline", "features",
})

#: Helpers that CONSUME a millimetre (or degree) figure. Every one of them
#: converts exactly once, so a value handed to any of them must still be in mm.
_MM_CONSUMERS = frozenset({"mm", "p3d", "val_mm", "val_deg", "poly"})
#: Helpers that PRODUCE something already converted out of millimetres.
#: `poly` and `profile_of` return a sketch, so nesting them is not this bug.
_MM_PRODUCERS = frozenset({"mm", "p3d", "val_mm", "val_deg"})


class _BoundNames(ast.NodeVisitor):
    """Every name the script binds anywhere — deliberately scope-insensitive.

    Over-approximating what is defined means a name used before assignment
    slips through; under-approximating would reject working scripts. False
    negatives are cheap here (Fusion still reports them), false positives are
    not — they would block a correct build.
    """

    def __init__(self):
        self.names: set[str] = set()
        # How MANY times each name is bound, for the checks that need a name
        # with a single value (`_binding_counts`). Counted here rather than in
        # a second walker so both readings rest on one set of binding forms.
        self.counts: collections.Counter = collections.Counter()

    def _bind(self, name: str) -> None:
        self.names.add(name)
        self.counts[name] += 1

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self._bind(node.id)
        self.generic_visit(node)

    def visit_arg(self, node):
        self._bind(node.arg)
        self.generic_visit(node)

    def _visit_def(self, node):
        self._bind(node.name)
        self.generic_visit(node)

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _visit_def

    def visit_alias(self, node):
        self._bind((node.asname or node.name).split(".")[0])
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        if node.name:
            self._bind(node.name)
        self.generic_visit(node)

    def _visit_scope_decl(self, node):
        for name in node.names:
            self._bind(name)
        self.generic_visit(node)

    visit_Global = visit_Nonlocal = _visit_scope_decl

    # A `match` statement binds names WITHOUT a Name node anywhere: the
    # identifier lives on the pattern itself, so every capture read as an
    # undefined name and a valid script was rejected before Fusion — with a
    # hint invented off the builtins ("`got` is not defined. Did you mean
    # `oct`?"), which would send the agent after a typo it did not make.
    #
    # These three are the whole of it. Of the eight pattern nodes only
    # MatchAs (`case n:`, `case [x] as pair:`), MatchStar (`case [a, *rest]:`)
    # and MatchMapping's `rest` (`case {**rest}:`) introduce an identifier;
    # MatchClass's kwd_attrs are attribute names being READ, and any name it
    # binds is a MatchAs underneath. Each is optional in the grammar —
    # `case _:` is a MatchAs with no name — hence the guards.
    def _visit_pattern_binding(self, node):
        name = getattr(node, "name", None) or getattr(node, "rest", None)
        if name:
            self._bind(name)
        self.generic_visit(node)

    visit_MatchAs = visit_MatchStar = visit_MatchMapping = _visit_pattern_binding


def _called_name(node: ast.AST) -> str | None:
    """The bare function name of a Call, or None if it is not a plain call."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id
    return None


#: What each injected helper actually RETURNS. Read off the add-in's own
#: definitions (`_mm` returns `float(v)/10.0`, `_val_mm` returns
#: `ValueInput.createByString`), not guessed — and `test_contracts` already
#: pins that this list and the add-in's injected globals cannot drift apart.
_HELPER_RETURNS = {
    "mm": "float", "p3d": "Point3D",
    "val_mm": "ValueInput", "val_deg": "ValueInput",
}

#: Annotations that mean "a plain number in internal centimetres".
_NUMERIC_TYPES = {"float", "int", "double", "short"}


def _helper_type_mismatch(tree: ast.AST) -> list[str]:
    """A helper whose RETURN TYPE cannot fit the slot it was passed into.

    THE LARGEST ERROR CLASS STILL REACHING FUSION. Replaying every failed
    script in the logged record through the rest of `check_script` leaves 97
    that still get through, and 18 of them — the single biggest group — are one
    line, sent unchanged three times in a row by one run:

        s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), val_mm(30))

    `val_mm` returns a `ValueInput`, which is what a FEATURE input wants; the
    sketch API wants a plain float in internal centimetres, which is `mm`. The
    two helpers are one character apart in the cheatsheet and Fusion answers
    with `TypeError: in method 'SketchCircles_addByCenterRadius', argument 3 of
    type 'double'` — a SWIG message that names an argument index the script
    does not have (it counts `self`) and never names the helper.

    Sound WITHOUT knowing the receiver's type, which is what makes it usable at
    all: see `Surface.param_type` for why unanimity per position survives the
    union-over-all-classes objection that killed the arity idea. The claim here
    is only ever "every class in this Fusion that defines this member annotates
    this slot `float`, and you passed something that is provably not one".

    Silent whenever anything is unknown — no table, an undecidable position, a
    keyword argument, a helper that has been shadowed. A false positive here
    blocks a valid build, which is the failure this file guards hardest
    against.
    """
    # A script that defines its own `mm` is talking about something else.
    shadowed = {node.name for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    shadowed |= {t.id for node in ast.walk(tree)
                 if isinstance(node, ast.Assign) for t in node.targets
                 if isinstance(t, ast.Name)}

    problems: list[str] = []
    for member, index, argument, wanted, _name in _typed_slots(tree):
        if not (isinstance(argument, ast.Call)
                and isinstance(argument.func, ast.Name)):
            continue
        helper = argument.func.id
        returns = _HELPER_RETURNS.get(helper)
        if returns is None or helper in shadowed:
            continue
        if wanted in _NUMERIC_TYPES and returns != "float":
            problems.append(
                f"`{member}(...)` argument {index + 1} is a {wanted} — a "
                f"plain number in internal centimetres — and `{helper}()` "
                f"returns a {returns}. Use `mm(N)` here. "
                f"(`{helper}` is for a FEATURE input: an extent, a "
                f"thickness, a parameter value.)"
            )
        elif wanted == "ValueInput" and returns != "ValueInput":
            unit = "val_deg" if "ngle" in member else "val_mm"
            problems.append(
                f"`{member}(...)` argument {index + 1} is a ValueInput and "
                f"`{helper}()` returns a {returns}. Use `{unit}(N)` here. "
                f"(`mm()` is for SKETCH geometry, which takes plain "
                f"numbers.)"
            )
    return problems


#: A parameter whose NAME means a length in millimetres. Scoped by name and not
#: by type because `float` covers a radius, a ratio and a tolerance alike: a
#: bare number is a silent unit error in the first and perfectly ordinary in the
#: others. 25 of this Fusion's 133 decidable numeric slots are named this way.
_LENGTH_PARAM = re.compile(
    r"(?i)(radius|diameter|distance|length|thickness|height|width|depth"
    r"|offset|spacing)$")


def _typed_slots(tree: ast.AST):
    """Yield `(call, index, argument, wanted_type, wanted_name)` per argument.

    Only where the table can decide the slot. Shared by the two checks below
    so they agree about what a position is; see `Surface.param_type` for why
    unanimity is what makes any of this sound without the receiver's type.
    """
    surface = fusion_api_surface.load()
    if (surface is None
            or surface.class_count < fusion_api_surface.MIN_CLASSES_FOR_VOCABULARY):
        return
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)):
            continue
        member = node.func.attr
        for index, argument in enumerate(node.args):
            wanted = surface.param_type(member, index)
            if wanted is not None:
                yield (member, index, argument, wanted,
                       surface.param_name(member, index) or "")


def _literal_in_typed_slot(tree: ast.AST) -> list[str]:
    """A bare number where the table says a number cannot go.

    Two shapes, and the second is the dangerous one.

    A literal in a `ValueInput` slot is a hard TypeError and needs no
    judgement — `20` is not a ValueInput under any reading.

    A literal in a slot the API itself calls a RADIUS or a DISTANCE is the
    silent 10x error this file calls the most expensive bug in the system,
    arriving by a route `_raw_dimension_values` does not cover: that one is
    scoped to `createByReal` and the named unit sinks, so
    `addByCenterRadius(p3d(0,0), 30)` sails through and builds a **600 mm**
    circle, because the sketch API is in internal centimetres. Fusion reports
    success. The cheatsheet's rule is already absolute — pass millimetres
    through `mm()` and never pre-divide — so a literal here contradicts the
    documented form whatever its value.

    Literals ONLY. A computed value or a variable might legitimately already
    be in centimetres, and rejecting those would block valid scripts.
    """
    problems: list[str] = []
    for member, index, argument, wanted, name in _typed_slots(tree):
        if not (isinstance(argument, ast.Constant)
                and isinstance(argument.value, (int, float))
                and not isinstance(argument.value, bool)):
            continue
        if wanted == "ValueInput":
            unit = "val_deg" if "ngle" in (name or member) else "val_mm"
            problems.append(
                f"`{member}(...)` argument {index + 1} (`{name or 'it'}`) is a "
                f"ValueInput, and `{argument.value}` is a plain number. Use "
                f"`{unit}({argument.value})`.")
        elif wanted in _NUMERIC_TYPES and _LENGTH_PARAM.search(name or ""):
            problems.append(
                f"`{member}(...)` argument {index + 1} is `{name}`, a length in "
                f"Fusion's INTERNAL CENTIMETRES — `{argument.value}` there is "
                f"{argument.value * 10:g} mm, not {argument.value:g} mm. Write "
                f"`mm({argument.value})`. Fusion builds the wrong size and "
                f"reports success, so nothing downstream will catch this.")
    return problems


def _double_conversions(tree: ast.AST) -> list[str]:
    """Find a unit helper nested inside another — always a 10x error.

    THE ONLY UNIT MISTAKE HERE THAT DOES NOT RAISE. Every other one in the
    cheatsheet is a loud TypeError; this one succeeds and silently builds the
    part at a tenth of its size, so nothing downstream is looking at the object
    that was designed. An observed run wrote

        poly(s, [(0, 0), (mm(87/2), 0), (mm(87/2), -mm(97)), (0, -mm(97))])

    for a Ø87 x 97 mug. `mm()` returns internal cm and `poly()` divides by ten
    itself, so Fusion built a body 8.7 x 9.7 mm and reported success. A 3.5 mm
    shell then swallowed the 8.7 mm body, and the run spent its last nineteen
    steps failing to put an R2 fillet on a part smaller than the fillet — never
    reaching the inspector, the materials stage or the user.

    The helpers convert exactly once, so a converted value handed back to one
    of them is wrong on every combination: mm(mm(x)) is x/100, p3d(mm(x)) and
    val_mm(mm(x)) are x/10, and mm(val_mm(x)) is a TypeError. There is no
    reading of a nested helper that is correct, which is what lets this sit in
    a check whose whole rule is to flag only what is certainly wrong.
    """
    # Deduped by (outer, inner): one profile line can nest the same pair four
    # times, and four identical paragraphs bury the other problems under it.
    pairs: dict[tuple[str, str], None] = {}
    for node in ast.walk(tree):
        outer = _called_name(node)
        if outer not in _MM_CONSUMERS:
            continue
        # Walk the ARGUMENTS only. Scanning the whole Call would re-find the
        # outer call itself and report every nesting twice.
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            for inner_node in ast.walk(arg):
                inner = _called_name(inner_node)
                if inner in _MM_PRODUCERS:
                    pairs[(outer, inner)] = None
    return [_double_conversion_text(outer, inner) for outer, inner in pairs]


#: Collections whose items are Fusion PARAMETERS. A `.value` read off one of
#: these is in Fusion's internal CENTIMETRES; `.expression` is the string the
#: user sees. Written out rather than inferred because `.value` is an ordinary
#: word — an `Attribute` or a `ValueInput` has one too, and this check may only
#: speak where the unit is certain.
_PARAMETER_COLLECTIONS = frozenset({
    "userParameters", "modelParameters", "allParameters", "parameters",
})

#: What turns a centimetre reading back into the millimetres the helpers take.
#: Only the two spellings a script would actually write; anything else leaves
#: the value tainted, which errs toward silence.
_CM_TO_MM = (10, 10.0)


def _centimetre_names(tree: ast.AST) -> set[str]:
    """Names bound to a Fusion parameter's `.value`, i.e. to internal cm.

    Tainted only by a BARE read: `x = p.value` is centimetres, while
    `x = p.value * 10` is the correct conversion and binds millimetres. That
    asymmetry is the whole false-positive guard — the corrected form is the
    one shape that must never be reported.
    """
    tainted: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not (isinstance(target, ast.Name) and _reads_parameter_value(node.value)):
            continue
        tainted.add(target.id)
    return tainted


def _reads_parameter_value(node: ast.AST) -> bool:
    """True for `<...>.userParameters<...>.value` and nothing else."""
    if not (isinstance(node, ast.Attribute) and node.attr == "value"):
        return False
    return any(isinstance(inner, ast.Attribute)
               and inner.attr in _PARAMETER_COLLECTIONS
               for inner in ast.walk(node.value))


def _converts_to_mm(node: ast.AST) -> bool:
    """True when this expression multiplies something by ten somewhere."""
    for inner in ast.walk(node):
        if not (isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Mult)):
            continue
        for side in (inner.left, inner.right):
            if isinstance(side, ast.Constant) and side.value in _CM_TO_MM:
                return True
    return False


def _parameter_value_into_helper(tree: ast.AST) -> list[str]:
    """A parameter's `.value` handed to a helper that takes MILLIMETRES.

    THE FOURTH ROUTE INTO THE SILENT 10x ERROR, and the only one whose value
    is not a literal anywhere. `_double_conversions` sees a helper nested in a
    helper, `_raw_dimension_values` sees a literal in `createByReal`, and
    `_literal_in_typed_slot` sees a literal in a slot the API calls a radius.
    None of them can see this, because the figure arrives through a VARIABLE
    and the call it lands in — `mm(handle_dia / 2)` — is exactly the call the
    cheatsheet teaches:

        handle_dia = design.userParameters.itemByName('handle_dia').value
        circles.addByCenterRadius(centre, mm(handle_dia / 2))
        ei.setDistanceExtent(False, val_mm(handle_length))

    `.value` is Fusion's INTERNAL CENTIMETRES, so a 30 mm parameter reads back
    3.0 and `mm()` divides by ten again. `20260905_205055` built exactly that
    and printed `Handle created: length 8.0 mm, diameter 3.0 mm` for a plan
    asking 80 and 30 — SUCCESS, every measured check downstream passing a part
    a tenth of its designed size. The builder then spent steps 22-27 deleting
    and rebuilding the handle without ever finding the cause, because nothing
    told it what `.value` returns. 45 scripts across 13 logged runs do this.

    The claim is certain rather than heuristic, which is what lets it block:
    the helpers take millimetres, `.value` is centimetres, and there is no
    reading under which passing one to the other is right. The corrected form
    — `p.value * 10` — is excluded at BOTH ends, at the assignment and at the
    call, so the one shape a correct script writes is never reported.
    """
    tainted = _centimetre_names(tree)
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if _called_name(node) not in _MM_CONSUMERS:
            continue
        helper = _called_name(node)
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            if _converts_to_mm(arg):
                continue
            for inner in ast.walk(arg):
                name = None
                if isinstance(inner, ast.Name) and inner.id in tainted:
                    name = inner.id
                elif _reads_parameter_value(inner):
                    name = "that parameter"
                if name is None:
                    continue
                problems[
                    f"`{helper}(... {name} ...)` converts twice — a Fusion "
                    f"parameter's `.value` is already in INTERNAL "
                    f"CENTIMETRES, and {helper}() takes plain millimetres and "
                    f"converts them itself. The part comes out at a TENTH of "
                    f"its size and Fusion reports SUCCESS, so nothing "
                    f"downstream catches it. Multiply on the way out of the "
                    f"parameter — `x = p.value * 10` is millimetres — or read "
                    f"`p.expression` instead."
                ] = None
                break
    return list(problems)


#: The raw constructors that take Fusion's INTERNAL CENTIMETRES as plain
#: numbers, as (class, member). `Vector3D` is deliberately absent: a vector is
#: as often a DIRECTION as a translation, and a direction has no scale for a
#: millimetre figure to get wrong.
_RAW_CM_SINKS = frozenset({
    ("Point3D", "create"), ("Point2D", "create"), ("ValueInput", "createByReal"),
})

#: Helpers whose numeric inputs are, by definition, MILLIMETRES. `val_deg` is
#: absent because its input is degrees; the loop helpers take a POINT LIST,
#: which is read separately so a sketch or an axis name is never mistaken for
#: a length.
_MM_INPUT_HELPERS = frozenset({"mm", "p3d", "val_mm"})


def _binding_counts(tree: ast.AST) -> collections.Counter:
    """How many times each name is bound anywhere in the script.

    Scope-insensitive like `_BoundNames`, and for the opposite reason: there a
    name bound anywhere must count as defined, here a name bound more than once
    — a reassignment, a loop target, a function parameter shadowing it — has no
    single value to reason about, and every check reading this goes silent on
    it. Every binding form `_BoundNames` knows is counted, by that visitor.
    """
    bound = _BoundNames()
    bound.visit(tree)
    return bound.counts


def _is_number(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool))


def _unit_factor(value: float) -> bool:
    """True for a factor that could be a unit conversion: 10, 20, 0.1, 0.05...

    Multiplying or dividing by one of these ENDS what can be said about a
    value, because `dia / 20` is a diameter in millimetres turned into a radius
    in centimetres — correct, and one division away from the raw figure. Zero
    ends it too. What passes through is the plain geometry: a half, a third,
    twice.
    """
    if value == 0:
        return True
    tens = value / 10
    per_tenth = 1 / (value * 10)
    return (abs(tens - round(tens)) < 1e-9
            or abs(per_tenth - round(per_tenth)) < 1e-9)


def _scale_free(node: ast.AST) -> bool:
    """A factor that leaves a length a length in the same unit."""
    if _is_number(node):
        return not _unit_factor(node.value)
    if isinstance(node, ast.Call):
        func = node.func
        name = (func.attr if isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name) and func.value.id == "math"
                else func.id if isinstance(func, ast.Name) else None)
        return name in ("cos", "sin")
    return False


class _Millimetres:
    """Which expressions in a script are PROVABLY millimetres, and why.

    Two sources, and they are not equally strong. A parameter's `.value * 10`
    is millimetres by arithmetic — `.value` is centimetres, and the cheatsheets
    teach the multiplication as the conversion. A name the script hands to
    `p3d()`, `mm()` or `val_mm()` is millimetres by the script's own statement,
    and so a second use of it as centimetres means ONE of the two uses is
    wrong without saying which; `ambiguous` holds the reasons of that kind, so
    the message can say exactly that and no more. Those are deliberately not
    propagated through further assignments, so a message never claims a
    derived name was itself handed to a helper.

    Only a name bound EXACTLY ONCE is followed, and a value reaches a use only
    through arithmetic that cannot change its unit — a sum, a sign, a half, a
    cosine. Anything else, including any call and any factor of ten, ends the
    trail in silence.
    """

    def __init__(self, tree: ast.AST):
        self.counts = _binding_counts(tree)
        self.names: dict[str, str] = {}
        self.funcs: dict[str, str] = {}
        self.ambiguous: set[str] = set()   # reasons, not names
        self.assigns = {
            node.targets[0].id: node.value for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and self.counts[node.targets[0].id] == 1}
        self.cm = {name for name, value in self.assigns.items()
                   if _reads_parameter_value(value)}
        self.defs = [node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef)
                     and self.counts[node.name] == 1]
        self._propagate()
        self._helper_inputs(tree)

    def reason(self, node: ast.AST) -> str | None:
        """Why this expression is millimetres, or None if that is not certain."""
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self.funcs.get(node.func.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return self.reason(node.operand)
        if not isinstance(node, ast.BinOp):
            return None
        if isinstance(node.op, (ast.Add, ast.Sub)):
            # A sum with one millimetre term is wrong in a centimetre slot
            # whatever the other term is: millimetres too, or a mixed sum.
            return self.reason(node.left) or self.reason(node.right)
        pairs = ((node.left, node.right), (node.right, node.left))
        if isinstance(node.op, ast.Mult):
            for value, factor in pairs:
                if (_is_number(factor) and factor.value in _CM_TO_MM
                        and (_reads_parameter_value(value)
                             or isinstance(value, ast.Name) and value.id in self.cm)):
                    return "a parameter's `.value * 10`, which is millimetres"
            for value, factor in pairs:
                if _scale_free(factor) and self.reason(value):
                    return self.reason(value)
        if isinstance(node.op, ast.Div) and _scale_free(node.right):
            return self.reason(node.left)
        return None

    def _propagate(self) -> None:
        changed = True
        while changed:
            changed = False
            for name, value in self.assigns.items():
                if name not in self.names and (why := self.reason(value)):
                    self.names[name] = why
                    changed = True
            for fn in self.defs:
                if fn.name in self.funcs:
                    continue
                returned = _returned_values(fn)
                reasons = [self.reason(v) if v is not None else None
                           for v in returned]
                if returned and all(reasons):
                    self.funcs[fn.name] = (f"what `{fn.name}()` returns: "
                                           + reasons[0])
                    changed = True

    def _leaves(self, node: ast.AST) -> list[str]:
        """The names whose value reaches this expression unchanged in unit."""
        if isinstance(node, ast.Name):
            return [node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return self._leaves(node.operand)
        if isinstance(node, (ast.Tuple, ast.List)):
            return [name for elt in node.elts for name in self._leaves(elt)]
        if not isinstance(node, ast.BinOp):
            return []
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return self._leaves(node.left) + self._leaves(node.right)
        if isinstance(node.op, ast.Mult):
            return [name for value, factor in ((node.left, node.right),
                                               (node.right, node.left))
                    if _scale_free(factor) for name in self._leaves(value)]
        if isinstance(node.op, ast.Div) and _scale_free(node.right):
            return self._leaves(node.left)
        return []

    def _helper_inputs(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            helper = _called_name(node)
            if helper in _MM_INPUT_HELPERS:
                inputs = list(node.args) + [kw.value for kw in node.keywords]
            elif helper in _LOOP_HELPERS and len(node.args) > 1:
                inputs = [node.args[1]]
            else:
                continue
            for arg in inputs:
                for name in self._leaves(arg):
                    value = self.assigns.get(name)
                    # A centimetre reading handed to a helper is
                    # `_parameter_value_into_helper`'s to report, and a zero is
                    # the same length in every unit.
                    if (value is None or name in self.names or name in self.cm
                            or _is_number(value) and value.value == 0):
                        continue
                    why = (f"`{name}` goes into `{helper}()` elsewhere in this "
                           f"script, which takes MILLIMETRES")
                    self.names[name] = why
                    self.ambiguous.add(why)


def _returned_values(fn: ast.FunctionDef) -> list[ast.AST | None]:
    """Every `return` value inside this function.

    Nested functions' returns are included rather than skipped: the caller
    needs EVERY value to be millimetres, so an extra one can only make it
    quieter, which is the direction to be wrong in.
    """
    return [node.value for node in ast.walk(fn) if isinstance(node, ast.Return)]


def _raw_sink_classes(tree: ast.AST, counts: collections.Counter) -> dict[str, str]:
    """Names that stand for a Fusion class: `P = adsk.core.Point3D`, imports."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Attribute)
                and counts[node.targets[0].id] == 1):
            aliases[node.targets[0].id] = node.value.attr
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if counts[alias.asname or alias.name] == 1:
                    aliases[alias.asname or alias.name] = alias.name
    return aliases


def _sink_class(receiver: ast.AST, aliases: dict[str, str],
                counts: collections.Counter) -> str | None:
    """The class a `<receiver>.create(...)` is called on, if it can be named.

    `adsk.core.Point3D` names itself; an alias or an import resolves through
    `aliases`; a bare `Point3D` the script never binds is the class. A bare
    name the script binds to anything else is not, and says nothing.
    """
    if isinstance(receiver, ast.Attribute):
        return receiver.attr
    if isinstance(receiver, ast.Name):
        if receiver.id in aliases:
            return aliases[receiver.id]
        return receiver.id if counts[receiver.id] == 0 else None
    return None


def _millimetres_into_raw_sink(tree: ast.AST) -> list[str]:
    """A value that is provably MILLIMETRES handed to a constructor taking CM.

    THE FIFTH ROUTE INTO THE SILENT 10x ERROR, and the mirror image of the
    fourth. `_parameter_value_into_helper` catches a centimetre reading handed
    to a helper that takes millimetres; this catches the builder that got that
    conversion RIGHT and then handed the millimetres to Fusion raw.
    `20260911_101623` step 12 wrote

        def pmm(name):
            return design.userParameters.itemByName(name).value * 10.0
        length = pmm('length'); width = pmm('width')
        p1 = adsk.core.Point3D.create(length, 0, 0)

    and Fusion built an 80 x 60 lid 800 x 600 mm, while the script printed
    `LidBlank created: 80.0 x 60.0 x 2.0 mm` and reported SUCCESS. Step 11 of
    the same run did it with the wall and the cavity. `20260825_231559` did it
    with a handle's attachment points and then searched a mug for edges ten
    times further out than the mug reaches, which is how it found none.

    Sinks are `adsk.core.Point3D.create`, `Point2D.create` and
    `ValueInput.createByReal` however the class is reached (`adsk.core.X`, an
    alias, an import), and — where the API table can decide it — any numeric
    slot the API itself names a length. Only a value `_Millimetres` can PROVE
    is millimetres is reported, so the corrected forms — `p3d(length, 0)`,
    `Point3D.create(length / 10, 0, 0)`, `Point3D.create(mm(length), 0, 0)`,
    or a raw `.value`, which is already centimetres — are never touched.
    """
    mm = _Millimetres(tree)
    aliases = _raw_sink_classes(tree, mm.counts)
    # One paragraph per sink and cause, naming every argument it reached.
    # `Point3D.create(length, width, 0)` is one mistake, and a paragraph per
    # argument buries whatever else is wrong with the script under it.
    found: dict[tuple[str, str, str], list[str]] = {}

    def report(where: str, arg: ast.AST, fix: str) -> None:
        why = mm.reason(arg)
        if why is not None:
            shown = found.setdefault((where, why, fix), [])
            if ast.unparse(arg) not in shown:
                shown.append(ast.unparse(arg))

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        cls = _sink_class(node.func.value, aliases, mm.counts)
        if (cls, node.func.attr) not in _RAW_CM_SINKS:
            continue
        where = f"{cls}.{node.func.attr}"
        fix = ("use `val_mm(...)`, which takes millimetres and converts."
               if node.func.attr == "createByReal" else
               "use `p3d(...)`, which takes millimetres and converts, or "
               "divide by ten on the way in (`x / 10`).")
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            report(where, arg, fix)
    for member, _index, argument, wanted, name in _typed_slots(tree):
        if wanted in _NUMERIC_TYPES and _LENGTH_PARAM.search(name or ""):
            report(f"{member}", argument,
                   f"wrap it in `mm(...)`, which converts — `{name}` is a "
                   f"length in internal centimetres.")

    problems = []
    for (where, why, fix), shown in found.items():
        names = ", ".join(f"`{text}`" for text in shown)
        if why in mm.ambiguous:
            problems.append(
                f"{why}, and here {names} goes raw into `{where}`, which "
                f"takes Fusion's INTERNAL CENTIMETRES. One of the two uses "
                f"builds at the wrong size — ten times too big here, or a "
                f"tenth there — and Fusion reports SUCCESS for both. If it is "
                f"millimetres, {fix}")
        else:
            problems.append(
                f"`{where}` is handed MILLIMETRES — {names} "
                f"{'comes' if len(shown) == 1 else 'come'} from {why} — and it takes "
                f"Fusion's INTERNAL CENTIMETRES, so this builds TEN TIMES too "
                f"big and Fusion reports SUCCESS; nothing downstream catches "
                f"it. {fix[0].upper()}{fix[1:]}")
    return problems


def _list_for_object_collection(tree: ast.AST) -> list[str]:
    """A Python list where a Fusion createInput wants an ObjectCollection.

    No `createInput` in the Fusion API accepts a Python list, so a list or
    tuple LITERAL in one is wrong in every case — which is what lets it sit in
    a check whose rule is to flag only what is certainly wrong. The scope is
    deliberately `createInput` and literals only: `ObjectCollection`'s own
    `createWithArray` *does* take a list, and a bare name might be anything.

    Both logged mug builds hit this on their first shell, from two different
    directions — `createInput([body], False)` and
    `createInput([body.faces.item(0)], False)` — and Fusion answers with a SWIG
    overload dump that names two C++ prototypes and not the mistake. At the
    60-1000 s per call this endpoint actually delivers, each of those cost the
    run about eight minutes to learn something the cheatsheet already showed.
    """
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        # A METHOD call — `_called_name` only sees bare names, and every
        # createInput here is reached as root.features.<x>Features.createInput.
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "createInput"):
            continue
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            if isinstance(arg, (ast.List, ast.Tuple)):
                problems[
                    "A Python list was passed to createInput(). No Fusion "
                    "createInput takes a list — the collection arguments want "
                    "an ObjectCollection, and the SWIG binding rejects "
                    "anything else. Build one first:  "
                    "coll = adsk.core.ObjectCollection.create(); coll.add(x)  "
                    "and pass `coll`."
                ] = None
    return list(problems)


def _raw_fillet_radius(tree: ast.AST) -> list[str]:
    """`sketchArcs.addFillet(..., 6)` — a millimetre figure in a centimetre slot.

    addFillet takes its radius as a RAW FLOAT IN INTERNAL CENTIMETRES, like
    `createByReal` and unlike `val_mm`, so passing the millimetre number builds
    a corner TEN TIMES too big — and Fusion reports success, which is the whole
    error class this preflight exists for. Both cheatsheets carry the
    WRONG/RIGHT pair and `extrude_rectangle`'s template uses `mm(r)`.

    The claim is the one `_raw_dimension_values` already makes for
    `createByReal`, and it has the same shape: a numeric LITERAL in a slot
    whose correct form is a helper call. A caller who really did mean 0.6 cm
    is asked to write `mm(6)` instead, which is the form every worked example
    in this system uses; a caller who wrote `mm(6)` is untouched.
    """
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "addFillet"):
            continue
        # THE RADIUS ONLY — the LAST of the five positional arguments. The
        # first four are two lines and two points, and a script naming a line
        # by index (`lines[0]`) legitimately carries a number there; flagging
        # every argument reported four defects for one call and would have
        # rejected `addFillet(l1, p1, l2, p2, mm(6))`, which is the RIGHT form.
        radius = None
        if len(node.args) == 5:
            radius = node.args[4]
        for keyword in node.keywords:
            if keyword.arg == "radius":
                radius = keyword.value
        for arg in ([radius] if radius is not None else []):
            value = _literal_number(arg)
            if value is None:
                continue
            problems[
                f"`addFillet(..., {value:g})` passes the radius as a raw "
                f"number, and addFillet reads it in Fusion's INTERNAL "
                f"CENTIMETRES — so that is R{value * 10:g} mm, ten times what "
                f"it looks like, and Fusion builds it and reports success. "
                f"Write mm({value:g}) for R{value:g} mm. round_poly() draws "
                f"rounded corners without this call at all."
            ] = None
    return list(problems)


def _list_for_collection_add(tree: ast.AST) -> list[str]:
    """A Python list where a sketch collection's `add` wants an ObjectCollection.

    `sketchFittedSplines.add` is the one curve constructor in the whole sketch
    API that takes a collection rather than points, and it is answered with the
    same SWIG overload dump `createInput` gives — two C++ prototypes and not
    the mistake. `_list_for_object_collection` makes exactly this argument for
    `createInput` and is scoped to that name, so this is its sibling rather
    than a widening: the scope is still one member, and still LITERALS only,
    because a bare name might be a collection already.
    """
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "sketchFittedSplines"):
            continue
        for arg in node.args:
            if isinstance(arg, (ast.List, ast.Tuple)):
                problems[
                    "A Python list was passed to sketchFittedSplines.add(). "
                    "It wants an ObjectCollection of Point3D, and the SWIG "
                    "binding answers a list with an overload dump that names "
                    "two C++ prototypes and not the mistake. Build one:  "
                    "pts = adsk.core.ObjectCollection.create(); "
                    "pts.add(p3d(x, y))  and pass `pts`."
                ] = None
    return list(problems)


def _literal_number(node: ast.AST) -> float | None:
    """The value of a numeric literal, negation included, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _literal_number(node.operand)
        return None if inner is None else -inner
    return None


def _base_name(node: ast.AST) -> str | None:
    """The Name at the root of an attribute chain: `s.a.b` -> `s`."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _open_sketch_loop(tree: ast.AST) -> list[str]:
    """A hand-drawn chain of segments that does not close, on a sketch whose
    PROFILE the same script then asks for.

    `poly()` cannot produce an open loop and `arc_poly()` cannot either, which
    is why they exist — but `run_script` is the ordinary path and a builder
    writing `addByTwoPoints` calls by hand matches every endpoint itself. One
    coordinate off and `sketch.profiles` stays empty; Fusion answers
    "RuntimeError: 3 : Bad index parameter", which names neither the sketch nor
    the gap, and the step is gone at 60-1000 s.

    THE SCOPE IS WHAT MAKES THIS SAFE, because an open chain is not by itself a
    mistake: a sweep PATH is deliberately open, and the cheatsheet's own SWEEP
    recipe draws one. So a sketch is only judged when the script ASKS IT FOR A
    PROFILE — `profile_of(s)` or `s.profiles` — because an open loop then
    yields nothing and the feature certainly fails. Four more ways it stays
    quiet, each of them a case where the answer is genuinely not decidable from
    the source:

      * any coordinate that is not a literal `p3d(...)`;
      * any other curve on that sketch (a circle, an ellipse, a spline, text),
        which legitimately closes a region the segments do not;
      * a `poly()`/`arc_poly()`/`round_poly()`/`mirror_poly()` call on it,
        which closes its own loop;
      * a point of ODD degree is what is reported, never a count of loops — two
        separate closed loops are a washer, not a defect.
    """
    curves: dict[str, list[tuple]] = {}
    other: set[str] = set()
    wanted: set[str] = set()
    alias: dict[str, str] = {}

    # `lines = s.sketchCurves.sketchLines` is how every worked example reaches
    # them, so the segments have to be traced back through that name.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            base = _base_name(node.value)
            if base is not None and base != node.targets[0].id:
                alias[node.targets[0].id] = base

    def _sketch(expr: ast.AST) -> str | None:
        base = _base_name(expr)
        seen = 0
        while base in alias and seen < 8:
            base, seen = alias[base], seen + 1
        return base

    def _point(expr: ast.AST) -> tuple | None:
        if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id == "p3d"):
            return None
        coords = [_literal_number(a) for a in expr.args]
        if not 2 <= len(coords) <= 3 or any(c is None for c in coords):
            return None
        return tuple(round(c, 6) for c in coords) + (0.0,) * (3 - len(coords))

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)):
            continue
        member = node.func.attr
        target = _sketch(node.func.value)
        if target is None:
            continue
        if member == "addByTwoPoints" and len(node.args) == 2:
            ends = [_point(a) for a in node.args]
        elif member == "addByThreePoints" and len(node.args) == 3:
            ends = [_point(node.args[0]), _point(node.args[2])]
        elif member.startswith("add"):
            other.add(target)
            continue
        else:
            continue
        if any(e is None for e in ends):
            other.add(target)
        else:
            curves.setdefault(target, []).append(tuple(ends))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in _LOOP_HELPERS and node.args:
            base = _sketch(node.args[0])
            if base is not None:
                other.add(base)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "profile_of" and node.args:
            base = _sketch(node.args[0])
            if base is not None:
                wanted.add(base)
        if isinstance(node, ast.Attribute) and node.attr == "profiles":
            base = _sketch(node.value)
            if base is not None:
                wanted.add(base)

    problems: list[str] = []
    for target, segments in sorted(curves.items()):
        if target in other or target not in wanted or len(segments) < 2:
            continue
        degree: dict[tuple, int] = {}
        for a, b in segments:
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        loose = sorted(p for p, n in degree.items() if n % 2)
        if not loose:
            continue
        shown = ", ".join(f"({p[0]:g}, {p[1]:g})" for p in loose[:4])
        problems.append(
            f"The curves drawn on `{target}` do not close: "
            f"{len(loose)} point(s) are the end of an odd number of them — "
            f"{shown}. `{target}.profiles` will be 0 and the feature fails "
            f"with \"Bad index parameter\", which names neither the sketch "
            f"nor the gap. Correct the endpoint so each curve ENDS exactly "
            f"where the next BEGINS — do NOT add a line across the shape "
            f"until something closes, which makes a different, wrong profile. "
            f"poly() and arc_poly() close the loop for you and cannot leave "
            f"this gap at all."
        )
    return problems


def _properties_called(tree: ast.AST) -> list[str]:
    """Find a Fusion PROPERTY being called as though it were a method.

    See _FUSION_PROPERTIES for why this is worth a check of its own. The
    signature Fusion returns names the value the property already handed back
    and never the member, so the agent gets no purchase on it: the observed run
    re-sent the same line, then rewrote it into a temporary variable — which is
    the same call — and burned two steps at roughly eight minutes each.
    """
    # Union, never replacement — see _FUSION_PROPERTIES. The generated half is
    # empty on any machine that has not run the probe, so this reduces to the
    # hand-written list rather than going quiet.
    known = _FUSION_PROPERTIES | fusion_api_surface.property_only_members()
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in known):
            continue
        member = node.func.attr
        problems[
            f"`.{member}(...)` calls a PROPERTY. `{member}` is read, not "
            f"called — the parentheses try to call whatever it returned, and "
            f"Fusion answers with \"object is not callable\", which names the "
            f"returned type and not the mistake. Write `.{member}` with no "
            f"parentheses (e.g. `edge.pointOnEdge.z`, `body.faces.item(0)`)."
        ] = None
    return list(problems)


def _adsk_class_path(node: ast.Attribute) -> tuple[str, str] | None:
    """`(namespace.Class, member)` when *node* is exactly `adsk.ns.Class.member`.

    Only this shape, because only this shape names its receiver in the source.
    `face.normal` cannot be resolved without inferring what `face` is, and a
    guess there would reject valid scripts; `adsk.core.VisualStyles.X` needs no
    inference at all.

    Deliberately NOT extended to `adsk.ns.Name` (three identifiers). That is
    the class position, and a namespace legitimately holds module-level
    functions and constants that this table — which records classes — knows
    nothing about, so checking it would report every one of them missing.
    """
    cls_node = node.value
    if not isinstance(cls_node, ast.Attribute):
        return None
    ns_node = cls_node.value
    if not (isinstance(ns_node, ast.Attribute) and isinstance(ns_node.value, ast.Name)
            and ns_node.value.id == "adsk"):
        return None
    return f"{ns_node.attr}.{cls_node.attr}", node.attr


def _unknown_adsk_members(tree: ast.AST) -> list[str]:
    """A member that the running Fusion's own API says does not exist.

    Silent without a generated surface, and silent for any class the table does
    not carry — `members_of` returning None means "cannot speak about this",
    which is not the same as "has no such member" and must not be reported as
    one.

    The failure this catches is expensive precisely because Fusion's message is
    accurate and useless: `VisualStyles has no attribute
    'ShadedWithEdgesVisualStyle'` appears 41 times in this add-in's own log, and
    `has no attribute 'deleteMe'` 58 times, because nothing on the writing side
    could tell a real member from a plausible one. The near-miss suggestion is
    the whole value — the correct name in that first case is
    `ShadedWithVisibleEdgesOnlyVisualStyle`, which no amount of retrying finds.
    """
    surface = fusion_api_surface.load()
    if surface is None:
        return []

    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        resolved = _adsk_class_path(node)
        if resolved is None:
            continue
        qualname, member = resolved
        members = surface.members_of(qualname)
        if members is None or member in members:
            continue
        close = difflib.get_close_matches(member, sorted(members), n=1, cutoff=0.6)
        if close:
            hint = f" Did you mean `{close[0]}`?"
        else:
            # No near miss means the agent is not one letter out, it is in the
            # wrong place entirely — so the real members are the useful reply.
            # Fewer than a lookup would show, and NAMES ONLY: several of these
            # can land in one message and this is a rejection the agent has to
            # read in full, so the full signature block belongs on the pull
            # path, which was asked for and cost a step. With signatures on
            # this one objection measured 1,431 characters.
            listed = fusion_api_surface.describe_class(qualname, shown=16,
                                                       signatures=False)
            hint = f" {listed}" if listed else ""
        problems[
            f"`adsk.{qualname}.{member}` does not exist — this Fusion's "
            f"`{qualname}` has no member `{member}`.{hint}"
        ] = None
    return list(problems)


#: A Java/C#-style accessor the agent invented — `setWallThickness`,
#: `getBody`. Only used to decide whether the "these are properties" sentence
#: belongs on a rejection, never to decide the rejection itself: the API has
#: 195 real members beginning `set`, so the shape of the name proves nothing.
_ACCESSOR_NAME = re.compile(r"(?:set|get)[A-Z]")


def _script_vocabulary(tree: ast.AST) -> tuple[set[str], set[str], bool]:
    """`(names the script defines, names it imports, does it declare a class)`.

    Everything `_unknown_member_names` has to stay out of the way of. A script
    may `import math` and reach `math.floor`, or define its own helper, and
    neither is in Fusion's API — so both are collected and skipped rather than
    reported.
    """
    defined: set[str] = set()
    imported: set[str] = set()
    declares_class = False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(node.name)
        elif isinstance(node, ast.ClassDef):
            defined.add(node.name)
            declares_class = True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            # `obj.thing = 1` invents a member; reading it back is legitimate.
            defined.add(node.attr)
    return defined, imported, declares_class


def _attribute_root(node: ast.AST) -> str | None:
    """The leftmost plain name of an attribute chain, or None."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _unknown_member_names(tree: ast.AST) -> list[str]:
    """A member spelled a way NO class in this Fusion's API spells it.

    The sibling of `_unknown_adsk_members`, and deliberately a weaker claim.
    That one resolves the receiver — `adsk.core.VisualStyles.X` names its own
    class — and can therefore say the member is wrong *on that class*. This
    one never types the receiver at all. It says only that the name appears
    nowhere in the API's whole 5513-name vocabulary, is not an attribute of any
    builtin type, and is not something the script itself made. `face.normal`
    is untouched by it, correctly: `normal` is a real Fusion name in the wrong
    place, and separating those needs the receiver's type.

    The failure it exists for is the invented Java-style setter.
    `20260813_233134` spent its last eleven steps on `shellInput.
    setWallThickness(...)` and `shell_input.setRemoveFaces(...)`; the API has
    195 members beginning `set`, so nothing shorter than an exact check
    separates those two from `setDistanceExtent`, which is real.

    Measured against 130 known-good scripts before shipping — every script
    Fusion ran successfully in the whole logged record, every catalog
    template, every code block in both cheatsheets, and the shipped probe
    scripts — with ZERO rejections. Silent without a generated surface, which
    is the ordinary case on a fresh checkout.
    """
    surface = fusion_api_surface.load()
    if surface is None:
        return []
    vocabulary = surface.every_name
    if not vocabulary:
        # A table too small to be the whole API. Empty means "cannot speak",
        # exactly as `members_of` returning None does — and here it matters
        # more, because this check's claim is about EVERYTHING the table does
        # not carry.
        return []

    defined, imported, declares_class = _script_vocabulary(tree)
    if declares_class:
        # A script that declares a class can give it any member it likes, and
        # nothing here can tell that apart from a call on a Fusion object.
        return []

    # Names the script has actually bound. An attribute reached through a name
    # that is ITSELF undefined is already reported by the undefined-name scan,
    # and the receiver is the actionable half — adding "and its member does
    # not exist either" buries the objection that can be fixed.
    bound = _BoundNames()
    bound.visit(tree)
    in_scope = bound.names | FUSION_SCRIPT_GLOBALS | set(dir(builtins))

    known = vocabulary | fusion_api_surface.BUILTIN_MEMBERS
    problems: dict[str, None] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        member = node.attr
        if member.startswith("_") or member in known or member in defined:
            continue
        root = _attribute_root(node)
        if root is None or root not in in_scope or root in imported:
            continue
        # `adsk.x` and `adsk.fusion.x` are MODULE attributes, not members of
        # any class — a namespace legitimately holds SWIG's flattened
        # `Class_member` functions and `adsk` itself holds `doEvents`, which
        # `FRESH_DOCUMENT_SCRIPT` calls. `_adsk_class_path` owns that shape.
        base = node.value
        if isinstance(base, ast.Name) and base.id == "adsk":
            continue
        if (isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name)
                and base.value.id == "adsk"):
            continue
        close = difflib.get_close_matches(member, sorted(surface.every_member),
                                          n=1, cutoff=0.7)
        hint = f" The closest real member is `{close[0]}`." if close else ""
        # Only say "it is a property" when the name actually looks like an
        # invented accessor. On an enum member read — `ShellFeatureTypes.
        # InsideShellType`, the third of this run's four guesses — that advice
        # is simply about a different mistake, and a precise message is the
        # whole reason this rejection is worth more than Fusion's own.
        if _ACCESSOR_NAME.match(member):
            hint += (" Fusion's Python bindings expose values as PROPERTIES "
                     "you assign (`inp.insideThickness = val_mm(4)`), never "
                     "as setX()/getX() methods.")
        problems[
            f"`.{member}` is not a member of ANYTHING in this Fusion's API — "
            f"no class has a member of that name.{hint}"
        ] = None
    return list(problems)


def _double_conversion_text(outer: str, inner: str) -> str:
    unit = "degrees" if outer == "val_deg" else "MILLIMETRES"
    # Only ever a tenth when exactly one extra conversion happened; mm(mm(x))
    # is a hundredth. Naming the wrong factor in an error the agent is meant to
    # reason from is the kind of small wrongness that costs a step.
    scale = ("a HUNDREDTH of its size" if outer == inner == "mm"
             else "a TENTH of its size")
    return (
        f"`{outer}(... {inner}(...) ...)` converts twice — the part comes out at "
        f"{scale} and Fusion reports SUCCESS, so nothing downstream catches it. "
        f"{inner}() already returns Fusion's internal centimetres; {outer}() "
        f"takes plain {unit} and converts them itself. Pass the figure straight "
        f"in: {outer}(87), never {outer}({inner}(87))."
    )


def _raw_value_input(node: ast.AST) -> float | None:
    """The literal in `ValueInput.createByReal(<number>)`, or None.

    Only a bare numeric literal counts. `createByReal(mm(20))` is CORRECT —
    mm() has already converted to the internal centimetres createByReal wants —
    and a variable cannot be judged from the source at all.
    """
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "createByReal" and node.args):
        return None
    arg = node.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)) \
            and not isinstance(arg.value, bool):
        return float(arg.value)
    return None


def _raw_dimension_values(tree: ast.AST) -> list[str]:
    """Find `createByReal(<literal>)` used where a LENGTH or ANGLE is wanted.

    THE SECOND SILENT 10x ERROR. `createByReal` takes Fusion's INTERNAL
    CENTIMETRES, so `setDistanceExtent(False, createByReal(20))` extrudes
    200 mm, not 20 — and Fusion reports success. An observed run
    (20260727_125220, "Design a cube with dimensions 20mm x 20mm x 20mm")
    built its base 20 x 20 correctly with p3d() and then extruded it 200 mm
    tall on exactly this line.

    Both cheatsheets already warn that createByReal takes RADIANS for an angle.
    The length case is the same mistake and was never stated.
    """
    problems = []
    for node in ast.walk(tree):
        checks: list[tuple[ast.AST, str, str]] = []
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in _DISTANCE_SINKS:
                checks = [(a, node.func.attr, "length") for a in node.args]
            elif node.func.attr in _ANGLE_SINKS:
                checks = [(a, node.func.attr, "angle") for a in node.args]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Attribute) and t.attr in _DISTANCE_ATTRS
                   for t in targets) and node.value is not None:
                name = next(t.attr for t in targets
                            if isinstance(t, ast.Attribute) and t.attr in _DISTANCE_ATTRS)
                checks = [(node.value, name, "length")]

        for arg, where, kind in checks:
            value = _raw_value_input(arg)
            if value is None:
                continue
            if kind == "length":
                problems.append(
                    f"`{where}(... createByReal({value:g}) ...)` is "
                    f"{value * 10:g} mm, not {value:g} mm. createByReal takes "
                    f"Fusion's INTERNAL CENTIMETRES, so this builds the feature "
                    f"TEN TIMES too big and Fusion reports success — nothing "
                    f"downstream catches it. Use val_mm({value:g}) for a length "
                    f"in millimetres."
                )
            else:
                problems.append(
                    f"`{where}(... createByReal({value:g}) ...)` is "
                    f"{value:g} RADIANS. Use val_deg({value:g}) for an angle in "
                    f"degrees — createByReal(360) is 57 revolutions, not one."
                )
    return problems


def _unit_declared_raw_value(tree: ast.AST) -> list[str]:
    """`createByReal(<literal>)` in a parameter whose `units` argument says mm.

    THE SIXTH SILENT 10x ERROR, and the most expensive shape of it yet, because
    what it gets wrong is not one feature but the PARAMETER TABLE every later
    step reads.

    `20260912_013504` step 54 wrote nine of these:

        params.add('body_length', adsk.core.ValueInput.createByReal(60),
                   'mm', 'Outer length of the box body along X')

    `createByReal` takes Fusion's INTERNAL CENTIMETRES and the `'mm'` argument
    only sets how the parameter is DISPLAYED — it converts nothing. So the
    parameter came out 60 cm, Fusion reported success, and the state then
    printed it back as `600.00 mm`, which is a faithful report of the wrong
    number. `body_height` became 300, `hinge_pin_dia` became 40.

    Every check that already exists was blind to it, and each for its own
    reason. `_raw_dimension_values` is scoped to the distance and angle SINKS
    and `add` is not one of them. `_literal_in_typed_slot` wants a bare number
    in a slot the API names a length, and this slot is named `value` and holds
    a real `ValueInput`. `_millimetres_into_raw_sink` does treat `createByReal`
    as a sink, but only fires on a value PROVABLY millimetres — a parameter's
    own `.value * 10`, or a name the script hands to a helper — and a bare
    literal is neither.

    It is also the one route whose damage outlives its own step. The body was
    built by a catalog action from literal slot values and came out correctly
    60 x 40 x 30; the lid was built by a hand-written script that read
    `body_height` and correctly multiplied by ten, and landed at z=300. So the
    run ended with a right-sized box under a ten-times lid, and the script that
    built the lid contains no mistake at all.

    THE CLAIM IS CERTAIN RATHER THAN HEURISTIC. The units argument states, in
    the author's own hand, which unit they believe they are writing; Fusion
    honours it for display and not for the value. A literal paired with a
    declared unit that is not the internal one is therefore provably not the
    number that was meant, and the factor is exact. Silent for `cm`, for `rad`
    and for a unitless parameter, since `createByReal` is already right there —
    which is the unitless-count case `_raw_dimension_values` is careful about,
    met again one member over.

    LITERALS ONLY, the bargain `_literal_in_typed_slot` makes: a variable or a
    computed value may legitimately already be in centimetres.
    """
    # ONE OBJECTION PER (member, unit), naming every parameter it reached —
    # the rule `_double_conversions` already follows, and here it is load
    # bearing rather than tidy. A parameter table is written in one call, so
    # this fires nine times on the observed script; nine near-identical bullets
    # run past `ERROR_PREVIEW_CHARS`, and `_condense_error` truncates from the
    # FRONT (a Fusion traceback carries its meaning at the end, and a harness
    # message carries it at the start). The builder would be handed the tail of
    # the last bullet and none of the diagnosis — which is exactly what growing
    # the catalog did to the unknown-action message.
    grouped: dict[tuple[str, str, str, float], list[tuple[str, float]]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        idx = _UNIT_DECLARING_VALUE_SLOTS.get(node.func.attr)
        if idx is None or len(node.args) <= idx + 1:
            continue
        value = _raw_value_input(node.args[idx])
        if value is None:
            continue
        unit_node = node.args[idx + 1]
        if not (isinstance(unit_node, ast.Constant)
                and isinstance(unit_node.value, str)):
            continue
        declared = unit_node.value.strip()
        kind_factor = _UNITS_PER_INTERNAL.get(declared.lower())
        if kind_factor is None:
            continue
        kind, per_internal = kind_factor
        if abs(per_internal - 1.0) < 1e-12:
            continue                      # cm, or rad — createByReal is right
        # Name the parameter when the call says what it is: the objection is
        # about entries in a table, and "which ones" is most of the fix.
        name = ""
        if node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            name = node.args[0].value
        grouped.setdefault(
            (node.func.attr, declared, kind, per_internal), []).append((name, value))

    problems = []
    for (member, declared, kind, per_internal), found in grouped.items():
        internal = "CENTIMETRES" if kind == "length" else "RADIANS"
        helper = "val_mm" if kind == "length" else "val_deg"
        shown = found[:_UNIT_OBJECTION_NAMES]
        listed = ", ".join(
            f"{n or '?'} {v:g}->{v * per_internal:g}" for n, v in shown)
        if len(found) > len(shown):
            listed += f", and {len(found) - len(shown)} more"
        first, value = found[0]
        problems.append(
            f"`{member}(... createByReal(N), '{declared}' ...)` stores "
            f"{per_internal:g}x what was written — createByReal takes Fusion's "
            f"INTERNAL {internal}, and the '{declared}' argument only sets how "
            f"the parameter is DISPLAYED, converting nothing. "
            f"{len(found)} parameter(s) in {declared}: {listed}. "
            f"Write {helper}({value:g}) for {value:g} {declared}. Fusion "
            f"reports success, so nothing downstream catches it."
        )
    return problems


def _unescape_newlines(script: str) -> str:
    """A script that arrived with its newlines still written as `\\n`."""
    return (script.replace("\\r\\n", "\n")
                  .replace("\\n", "\n")
                  .replace("\\t", "\t"))


def _dedent_after_first(script: str) -> str:
    """Strip the indent shared by every line BUT the first.

    `textwrap.dedent` cannot help here: the first line follows the opening
    quote and carries no indent at all, so the common prefix over all lines is
    empty and dedent is a no-op. That exact shape — line 1 flush, lines 2-n
    indented two spaces — is what a model writing a script inside an indented
    JSON block emits.

    Deliberately UNGUARDED beyond the empty cases: an earlier version also
    refused when the first line was itself indented, and when the shared
    indent came out zero, and neither branch could be made to fail — the
    caller only reaches this at all for a script that does not parse, and it
    throws away any result that does not parse either, so both were decided
    twice. A branch no test can fail on is worse than no branch.
    """
    lines = script.split("\n")
    # "The first" is the first line with anything on it. A script that arrived
    # escaped opens with a blank line where its leading `\\n` was, and counting
    # that as the first puts the flush opening statement into the set whose
    # shared indent is measured — which comes out zero, so the repair silently
    # does nothing on the one shape that arrives both escaped and indented.
    head = next((i for i, line in enumerate(lines) if line.strip()), None)
    if head is None:
        return script
    rest = [line for line in lines[head + 1:] if line.strip()]
    if not rest:
        return script
    shared = min(len(line) - len(line.lstrip()) for line in rest)
    return "\n".join(
        lines[:head + 1] + [line[shared:] if line.strip() else line
                            for line in lines[head + 1:]])


#: The repairs, in the order they are applied, with the words that describe
#: each. Every one is a pure re-FORMATTING — not one changes a token — so the
#: worst a wrong guess can do is fail to parse, and the guard below throws it
#: away. Unescaping runs first and on its own, because a script can arrive
#: both escaped and indented; the two dedents are alternatives to each other.
_UNESCAPE = ("its newlines were still written as the two characters \\n",
             _unescape_newlines)
_DEDENTS = (
    ("every line was indented", textwrap.dedent),
    ("every line after the first was indented", _dedent_after_first),
)


def normalise_script(script: str) -> tuple[str, str | None]:
    """A script whose only fault is how it was FORMATTED, put back together.

    Returns the script to run and, when something was repaired, one line
    naming what — for the run log and the transcript, because a script that is
    quietly rewritten is a script nobody can debug from the record.

    THE GUARD IS THE WHOLE DESIGN: a repair is attempted only when the script
    as sent does not parse, and kept only when the repaired text does. So a
    script that runs today is not touched — the transformations are never even
    computed for it — and the alternative in every case this does fire is a
    certain rejection, at the 50-1000 s a call this endpoint measures.

    Two shapes, both from the record and both pure formatting. `20260905_205055`
    step 27 sent a whole correct script whose newlines were still the two
    characters `\\n`, and preflight answered "unexpected character after line
    continuation character" — a message about the artifact rather than about
    the script, so the next turn had nothing to act on. Step 18 of the same run
    sent one whose first line was flush and every line after it indented two
    spaces, which is what a model writing into an indented JSON block emits.
    Across the record that is 7 and 3 rejections, ten whole agent calls spent
    on how the text was wrapped rather than on what it said.

    Deliberately NOT a general repair: nothing here fixes a missing colon, an
    unbalanced bracket or an unterminated string. Those are the script being
    wrong, `check_script` says so precisely, and guessing at them would be the
    silent rewrite this docstring's own guard exists to rule out.
    """
    if not script or not script.strip():
        return script, None
    try:
        ast.parse(script)
        return script, None
    except SyntaxError:
        pass

    def note(parts: list[str]) -> str:
        return "script re-formatted before running — " + " and ".join(parts)

    done: list[str] = []
    working = script
    unescaped = _UNESCAPE[1](working)
    if unescaped != working:
        working, _ = unescaped, done.append(_UNESCAPE[0])
        try:
            ast.parse(working)
            return working, note(done)
        except SyntaxError:
            pass
    for label, repair in _DEDENTS:
        candidate = repair(working)
        try:
            ast.parse(candidate)
        except SyntaxError:
            continue
        return candidate, note(done + [label])
    return script, None


def _breaks_out(loop: ast.While) -> bool:
    """Does *loop* contain a `break` or `return` of its OWN?

    A break inside a nested `for`/`while` belongs to that one and leaves this
    loop spinning, so the walk stops at a nested loop rather than using
    `ast.walk`.
    """
    stack = list(loop.body) + list(loop.orelse)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Break, ast.Return)):
            return True
        if isinstance(node, (ast.For, ast.While, ast.AsyncFor,
                             ast.FunctionDef, ast.AsyncFunctionDef)):
            continue                      # its own `break` is not ours
        stack.extend(ast.iter_child_nodes(node))
    return False


def _unbounded_delete_loop(tree: ast.AST) -> list[str]:
    """`while <collection>.count > 0: <collection>.item(0).deleteMe()`.

    THE ONE PREFLIGHT OBJECTION THAT STOPS A HANG RATHER THAN A WRONG RESULT.
    `20260916_205543` step 42 wrote four of these — occurrences, bodies,
    sketches and user parameters — to clear the document before rebuilding.
    `deleteMe()` returns a BOOLEAN. Something declined, the count never moved,
    `item(0)` kept handing back the same object, and Fusion sat at 170% CPU
    until the 90 s bridge timeout ended the run with all three bodies and 51
    features still in place: no progress at all for the whole hang. A second
    run, `20260912_013504`, wrote `while fillets.count > 0` twice.

    Every other check here saves a Fusion round trip. This one is the only
    place the defect can be caught AT ALL: once the script is running there is
    no error to report and nothing to retry, only the timeout — so the loop
    has to be refused before it is sent.

    THE CLAIM IS CERTAIN RATHER THAN HEURISTIC, which is what lets it speak.
    The loop's only exit is the collection emptying, the only thing that
    empties it is a `deleteMe()` that Fusion may refuse, and the refusal is a
    return value the loop discards. Whether Fusion happens to refuse on this
    document is not the point: a loop whose termination depends on an
    unchecked Boolean is one this project has already watched hang.

    SCOPED to a `while` whose test reads a `.count` and whose body deletes,
    with no index moving. A loop that walks an index down (`i = n - 1` ...
    `i -= 1`) terminates whatever Fusion answers and is left alone — that is
    the fifth loop in the same logged script, and it is not this defect.
    """
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.While):
            continue
        # the TEST has to be about how many are left
        counts = [n for n in ast.walk(node.test)
                  if isinstance(n, ast.Attribute) and n.attr == "count"]
        if not counts:
            continue
        # ...the BODY has to delete...
        deletes = [n for n in ast.walk(node)
                   if isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Attribute)
                   and n.func.attr == "deleteMe"]
        if not deletes:
            continue
        # ...and NOTHING may advance an index, which is the other way out.
        if any(isinstance(n, ast.AugAssign) for n in ast.walk(node)):
            continue
        # A `break` is a second exit, so the loop is bounded whatever Fusion
        # answers. Found by a walk that does NOT descend into a nested loop,
        # because a break in one of those exits the inner loop and leaves this
        # one spinning. Caught as a false positive on
        # `while c.count > 0: ... if keep: break; b.deleteMe()`, which is an
        # ordinary "delete until" idiom.
        if _breaks_out(node):
            continue
        # The Boolean IS read when the loop tests it — `if not x.deleteMe():`
        # inside is a script that already handles the refusal.
        guarded = any(isinstance(n, ast.If) and any(
            isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            and c.func.attr == "deleteMe" for c in ast.walk(n.test))
            for n in ast.walk(node))
        if guarded:
            continue
        problems.append(node.lineno)
    if not problems:
        return []
    # ONE OBJECTION FOR ONE MISTAKE MADE N TIMES. The script that motivated
    # this wrote FOUR of these loops, and four copies of the paragraph below
    # come to 2,114 characters against an `ERROR_PREVIEW_CHARS` of 600 —
    # which `_condense_error` truncates from the FRONT, because a Fusion
    # traceback carries its meaning at the end. The builder would have been
    # handed the tail of the last bullet and none of the diagnosis, which is
    # what growing the catalog once did to the unknown-action message.
    where = (f"line {problems[0]}" if len(problems) == 1
             else f"lines {', '.join(str(n) for n in problems)}")
    return [
        f"`while ... .count > 0:` around a `deleteMe()` ({where}) is an "
        f"UNBOUNDED loop. deleteMe() returns a Boolean; when Fusion declines "
        f"the count never moves and it spins for ever — this exact shape hung "
        f"Fusion until the 90 s bridge timeout killed the run, having deleted "
        f"nothing. Use the `delete_bodies` action: it walks a FIXED list and "
        f"reports a refusal. By hand, snapshot first — "
        f"`for b in list(coll): b.deleteMe()`."]


def check_script(script: str) -> str | None:
    """Reject a script that cannot possibly run, before Fusion is involved.

    A round-trip to Fusion is the slowest step in the loop, and spending one
    to discover a typo is pure waste — an observed run lost a step to `_s`
    where `s` was meant, and three more to `adsk.core.degrees` /
    `adsk.core.val_deg`. Catching these here turns a wasted step into an
    immediate, precise correction.

    Returns an error string to hand back to the agent, or None if the script
    looks runnable. Only flags what is certainly wrong.
    """
    if not script or not script.strip():
        return "The script is empty — send the code you want Fusion to run."

    if backend.is_kernel():
        return _check_kernel_script(script)

    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        where = f" at line {exc.lineno}" if exc.lineno else ""
        return (f"SyntaxError{where}: {exc.msg}. The script was NOT sent to "
                f"Fusion — fix the syntax and resend.")

    problems: list[str] = []

    # adsk.core.val_deg(...) and friends — a helper reached for as an attribute
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        base = node.value
        if not (isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name)
                and base.value.id == "adsk"):
            continue
        if node.attr in _BARE_HELPERS:
            problems.append(
                f"`adsk.{base.attr}.{node.attr}` does not exist — {node.attr}() is "
                f"a bare helper already in your namespace. Write {node.attr}(...)."
            )
        elif node.attr in _ANGLE_TYPOS:
            problems.append(
                f"`adsk.{base.attr}.{node.attr}` does not exist. Use "
                f"{_ANGLE_TYPOS[node.attr]}() for angles, e.g. val_deg(360)."
            )

    problems += _double_conversions(tree)
    problems += _parameter_value_into_helper(tree)
    problems += _millimetres_into_raw_sink(tree)
    problems += _raw_dimension_values(tree)
    problems += _unit_declared_raw_value(tree)
    problems += _list_for_object_collection(tree)
    problems += _properties_called(tree)
    problems += _unknown_adsk_members(tree)
    problems += _unknown_member_names(tree)
    problems += _helper_type_mismatch(tree)
    problems += _literal_in_typed_slot(tree)
    problems += _raw_fillet_radius(tree)
    problems += _list_for_collection_add(tree)
    problems += _unbounded_delete_loop(tree)
    problems += _open_sketch_loop(tree)

    bound = _BoundNames()
    bound.visit(tree)
    known = bound.names | FUSION_SCRIPT_GLOBALS | set(dir(builtins))
    undefined = sorted({
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        and n.id not in known
    })
    for name in undefined:
        hint = ""
        # 0.6 rather than a stricter ratio so a leading-underscore slip still
        # matches: `_s` vs `s` scores 0.67, and that exact typo cost a whole
        # Fusion round-trip. A wrong suggestion is only ever a hint.
        close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.6)
        if close:
            hint = f" Did you mean `{close[0]}`?"
        problems.append(f"`{name}` is not defined.{hint}")

    if not problems:
        return None
    return (
        "The script was NOT sent to Fusion — it would have failed immediately:\n"
        + "\n".join(f"{PREFLIGHT_BULLET}{p}" for p in problems)
        + "\nFix these and resend. Nothing in the design has changed."
    )


#: Calls that change the design. A failure of one of these must be allowed to
#: raise.
_KERNEL_MUTATORS = frozenset({"set_body", "add_body", "remove_body",
                              "rename_body"})


def _swallowed_failures(tree: ast.AST) -> list[str]:
    """A `try` round an operation whose `except` does not re-raise.

    From the first live run on the kernel (20261001_223224, step 27): the
    builder wrapped three fillets in `try: ... except Exception as e:
    print(...)`. Two of them failed, the script printed that they had, and it
    was recorded as a SUCCESS — the shape CLAUDE.md already records for
    Fusion, where "Failed: ..." printed from an `except` read as a clean step
    and a delete-and-rebuild loop became invisible to every stall guard.

    On the kernel the cost is specific. A script that raises changes nothing
    at all: the transaction is aborted and the builder is told why. A script
    that swallows the failure keeps whatever ran before it, reports success,
    and tells nobody which operation did not happen.

    Scoped to a `try` whose body CHANGES the design. A probe that reads
    something and falls back is left alone.
    """
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        changes = False
        for inner in node.body:
            for call in ast.walk(inner):
                if not isinstance(call, ast.Call):
                    continue
                func = call.func
                if (isinstance(func, ast.Attribute)
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "ops"):
                    changes = True
                if isinstance(func, ast.Name) and func.id in _KERNEL_MUTATORS:
                    changes = True
        if not changes:
            continue
        for handler in node.handlers:
            if not any(isinstance(n, ast.Raise) for n in ast.walk(handler)):
                problems.append(
                    f"line {handler.lineno}: this `except` swallows a failed "
                    f"operation, so the script would report success with that "
                    f"step not done, and keep whatever ran before it. Remove "
                    f"the try/except and let the operation raise: a script "
                    f"that raises changes nothing at all and you are told "
                    f"exactly why. Run operations that may each fail as "
                    f"separate calls.")
    return problems


def _check_kernel_script(script: str) -> str | None:
    """`check_script` for a script bound for Athena's own kernel.

    Far shorter than the Fusion one, and that is the point of the move rather
    than a gap in it. Nine of the Fusion checks exist because that API works
    in centimetres behind helpers that take millimetres, and the kernel works
    in millimetres throughout; the rest police an API surface (properties
    called as methods, members that do not exist on this build, lists where a
    collection is wanted) the kernel does not have.

    What is left is what is certainly wrong whatever the CAD: a syntax error,
    a name nothing defines, Fusion's API reached for out of habit, and an
    operation the kernel does not have.
    """
    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        where = f" at line {exc.lineno}" if exc.lineno else ""
        return (f"SyntaxError{where}: {exc.msg}. The script was NOT sent — "
                f"fix the syntax and resend.")

    problems: list[str] = []
    import fusion_actions
    known_ops = fusion_actions.KERNEL_PORTED | {"set_material"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            module = (node.module if isinstance(node, ast.ImportFrom)
                      else node.names[0].name) or ""
            if module.split(".")[0] == "adsk":
                problems.append(
                    "`adsk` is Fusion's API and there is no Fusion here: this "
                    "design is built in Athena's own kernel. Use `ops.<action>"
                    "(...)` or the `Part` module, in millimetres.")
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "ops" and not node.attr.startswith("_")
                and node.attr not in known_ops):
            close = difflib.get_close_matches(node.attr, sorted(known_ops),
                                              n=1, cutoff=0.6)
            hint = f" Did you mean `ops.{close[0]}`?" if close else ""
            problems.append(
                f"`ops.{node.attr}` does not exist.{hint} The operations are: "
                + ", ".join(sorted(known_ops)) + ".")
    problems += _swallowed_failures(tree)

    bound = _BoundNames()
    bound.visit(tree)
    known = bound.names | KERNEL_SCRIPT_GLOBALS | set(dir(builtins))
    undefined = sorted({
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        and n.id not in known
    })
    for name in undefined:
        if name in FUSION_SCRIPT_GLOBALS:
            problems.append(
                f"`{name}` is Fusion's and does not exist here. Lengths are "
                f"plain millimetres; a body is `body('Name')`, a point is "
                f"`V(x, y, z)`.")
            continue
        # Suggest from what the SCRIPT and the kernel define, never from the
        # builtins: `shpe` is one letter off `shape` and four off `super`.
        close = difflib.get_close_matches(
            name, sorted(bound.names | KERNEL_SCRIPT_GLOBALS), n=1, cutoff=0.6)
        hint = f" Did you mean `{close[0]}`?" if close else ""
        problems.append(f"`{name}` is not defined.{hint}")

    if not problems:
        return None
    return (
        "The script was NOT sent — it would have failed immediately:\n"
        + "\n".join(f"{PREFLIGHT_BULLET}{p}" for p in dict.fromkeys(problems))
        + "\nFix these and resend. Nothing in the design has changed."
    )


#: How each problem is marked in a check_script() message, so the objections
#: can be read back out of one. Kept beside the renderer deliberately: a parser
#: that lives somewhere else silently returns nothing the moment the format
#: moves, and this one decides whether a build is allowed to reach Fusion.
PREFLIGHT_BULLET = "  • "


def preflight_objections(message: str | None) -> list[str]:
    """The individual objections inside a check_script() message.

    The rendered message is the only form the harness keeps — it is what the
    agent was shown and what the step records — so the override that stops this
    heuristic blocking a build forever has to read the objections back out of
    it. Keying that override on the SCRIPT TEXT instead does not work, because
    the message the agent receives tells it to "fix these and resend": varying
    the script is the instructed response, so an identical-script counter is
    keyed on the one thing the prompt discourages. Measured on a builder that
    reworded its script every step around a single objection: the override
    never fired once and not one script reached Fusion.

    The syntax-error and empty-script branches return a single sentence with no
    bullets; that is one objection, not none.
    """
    if not message:
        return []
    found = [line[len(PREFLIGHT_BULLET):].strip()
             for line in message.splitlines()
             if line.startswith(PREFLIGHT_BULLET)]
    return found or [message.strip()]


#: `NameError: name 'x' is not defined` out of a Fusion script.
_NAME_ERROR = re.compile(r"NameError: name '([A-Za-z_]\w*)' is not defined")


def missing_injected_helper(error: str) -> str | None:
    """The injected helper the INSTALLED add-in turned out not to have.

    `FUSION_SCRIPT_GLOBALS` is this checkout's claim about what the bridge
    injects, and `check_script` passes any script using those names. So Fusion
    answering with a NameError for one of them is not the agent's mistake — it
    is proof that the add-in Fusion is RUNNING is older than this checkout,
    which is invisible otherwise and is the single easiest thing to forget
    (see the reload gotcha in fusion_addin/CLAUDE.md).

    Two observed runs burned steps on exactly this: `poly` in 20260726_125623
    and `profile_of` in 20260727_125220. The same old bridge also carried the
    old rollback, so every failed script left its sketch behind — the empty
    sketches piling up and the wrong-sized body surviving a failure were one
    root cause, not three bugs.

    RUNNING, not installed, and the distinction cost a wrong diagnosis here.
    In 20260727_125220 all three installed copies were byte-identical to the
    repo and seventeen hours OLDER than the failure: the files were correct and
    Fusion was still holding the module it had loaded before them. A NameError
    cannot distinguish the two, so `stale_addin_note` covers both and leads
    with the reload.
    """
    if backend.is_kernel():
        return None      # the kernel runs this checkout's own code: no stale copy
    match = _NAME_ERROR.search(error or "")
    if match and match.group(1) in FUSION_SCRIPT_GLOBALS:
        return match.group(1)
    return None


#: The probe that asks the RUNNING bridge which injected names it really has.
#: One statement per line and `present` captured OUTSIDE the comprehension:
#: `dir()` inside one returns the comprehension's own scope in Python 3, which
#: reported every name missing — including `adsk` and `root` — and told the user
#: a perfectly fresh add-in was out of date. That bug shipped once because the
#: only test drove a mocked bridge that matched the script by substring and
#: never ran it.
HELPER_PROBE_SCRIPT = (
    "present = set(globals()) | set(dir())\n"
    "missing = [n for n in %r if n not in present]\n"
    "print('MISSING:' + ','.join(missing))"
)


def missing_bridge_helpers(stdout: str) -> list[str] | None:
    """The helpers the running add-in did not inject, or None if it cannot say.

    None and an empty list are DIFFERENT answers and the caller must not
    conflate them: `[]` is "asked and everything is there", `None` is "the
    probe did not report", which happens whenever the bridge errored or an
    older add-in printed nothing recognisable. Reading None as `[]` would let
    exactly the configuration this exists to catch report a clean bill.
    """
    for line in (stdout or "").splitlines():
        if line.startswith("MISSING:"):
            return [n for n in line[len("MISSING:"):].split(",") if n]
    return None


def stale_addin_note(helper: str) -> str:
    """What to tell the user when the bridge is behind this checkout.

    LEADS WITH THE RELOAD, NOT THE REINSTALL. Both produce this symptom and
    they are indistinguishable from a NameError, but the reload is far more
    likely and the reinstall alone does not fix it. The run that prompted this
    (20260727_125220) had all three installed copies byte-identical to the
    repo and seventeen hours older than the failure — the files were fine and
    Fusion was still holding the module it had loaded before them, exactly the
    gotcha in fusion_addin/CLAUDE.md. Recommending a reinstall first would have
    sent the user to rewrite files that were already correct.
    """
    return (
        f"The Fusion add-in that is RUNNING does not provide `{helper}()`, "
        f"which this version of Athena expects it to inject.\n\n"
        f"Most likely Fusion still has an OLD COPY LOADED: it keeps the module "
        f"in memory until the add-in is stopped and re-run, so a correct file "
        f"on disk changes nothing by itself. Do this first:\n"
        f"    In Fusion: Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins "
        f"tab, select 'Athena Action Runner', press Stop, then Run.\n"
        f"    (Restarting Fusion does the same thing.)\n\n"
        f"Only if it still fails after that are the installed FILES behind this "
        f"checkout. Then run, from your main checkout and not a worktree:\n"
        f"    python install_action_runner_addin.py\n"
        f"and stop/re-run the add-in again.\n\n"
        f"A bridge this old also predates the rollback fix, so a failed script "
        f"leaves its sketch and any geometry it made behind."
    )


def _condense_error(error: str) -> str:
    """Reduce a Fusion traceback to the part the agent can actually act on.

    A Python traceback puts the exception message LAST, and every frame above
    it here belongs to the add-in itself, behind a ~110-character absolute
    path. Keeping the first 300 characters — which is what history used to do —
    therefore fed back nothing but that boilerplate and reliably cut the
    message off, so a failing step got retried verbatim.

    Keep the frames pointing at the agent's own script (<fusion_script>) plus
    the final exception line, and truncate from the FRONT if it's still long,
    since the end is the informative part.
    """
    if not error:
        return ""
    text = str(error).rstrip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""

    if lines[0].lstrip().startswith("Traceback"):
        script_frames = [ln.strip() for ln in lines if "<fusion_script>" in ln]
        parts = script_frames[-2:] + [lines[-1].strip()]
        out = " | ".join(dict.fromkeys(parts))   # dedupe, keep order
    else:
        out = text.strip()                       # not a traceback — keep as-is

    if len(out) > ERROR_PREVIEW_CHARS:
        out = "...(truncated) " + out[-ERROR_PREVIEW_CHARS:]
    return out


def failing_script_line(error: str, script: str) -> tuple[int, str] | None:
    """The line of the agent's OWN script a traceback died on, if it says.

    Every frame in these tracebacks belongs to the add-in except the one
    labelled `<fusion_script>`, and that one carries a line number but no
    source — Fusion has no file to read it back from. The agent therefore gets
    told a line number for a script it has to count through itself, and in
    practice it does not: run 20260728_224517 sent `e.pointOnEdge(0.5)` at
    step 17, was told "line 4", and re-sent the same call at step 18.
    """
    if not error or not script:
        return None
    hits = re.findall(r'File "<fusion_script>", line (\d+)', str(error))
    if not hits:
        return None
    number = int(hits[-1])
    lines = script.splitlines()
    if not (1 <= number <= len(lines)):
        return None
    return number, lines[number - 1].strip()


def explain_fusion_error(error: str, script: str = "",
                         state: dict | None = None) -> str:
    """Say what a cryptic Fusion error actually MEANS, or "" if it is plain.

    Fusion's own wording is the reason several of these errors were retried
    verbatim instead of fixed. The worst is `param name is not valid`, which
    is what `userParameters.add()` says when the name is ALREADY TAKEN — it
    names neither the parameter nor the collision, and it is the single most
    common failure in this project's history (74 of 217). One logged run met
    it 31 times in a row without ever changing the call.
    """
    if not error:
        return ""
    text = str(error)
    notes: list[str] = []

    where = failing_script_line(text, script)
    if where:
        notes.append(f"The failing line is line {where[0]} of your script: {where[1]}")

    if "param name is not valid" in text:
        taken = ", ".join(
            p.get("name", "?") for p in ((state or {}).get("parameters") or [])
        )
        notes.append(
            "Fusion says this when userParameters.add() is given a name that "
            "ALREADY EXISTS — the name is fine, it is taken. "
            + (f"Already defined in this design: {taken}. " if taken else "")
            + "Do not add it again: fetch it with "
            "design.userParameters.itemByName('name') and ASSIGN "
            "param.expression = '80 mm' to change its value."
        )

    if "BRepBodies_item" in text and "Bad index parameter" in text:
        bodies = (state or {}).get("bodies") or []
        names = ", ".join(b.get("name", "?") for b in bodies)
        notes.append(
            f"There is no body at that index. The design holds "
            f"{len(bodies)} body(ies)"
            + (f": {names}. " if names else ". ")
            + "A Join/Cut sweep or extrude MERGES into an existing body rather "
            "than making a new one, so the second body you are reaching for "
            "may never have existed. Capture the body you create in the same "
            "script (body = feat.add(inp).bodies.item(0)) instead of looking "
            "it up by index afterwards."
        )

    # "no body named 'Lid'" IS A LIE ONCE ASSEMBLIES EXIST, and it is the most
    # expensive kind of lie this project keeps meeting: a message that names
    # neither the real cause nor anything to act on.
    #
    # 15 of the 22 catalog actions find their body with `root.bRepBodies`, and
    # every one of them says "no body named X" when it is not there. After
    # `make_component` files a part, the body is very much still in the design
    # — it is inside a component — so the message is false, and the obvious
    # response to it is the destructive one: build the body again, which
    # leaves a duplicate beside the original.
    #
    # It bites hardest exactly where it costs most. `build_and_review` runs
    # analysis, then critique, then REBUILD, on the same document — so every
    # rebuild of a design that has filed its parts meets this, and the review
    # loop is the mechanism the whole budget architecture exists to protect.
    #
    # Answered from the state rather than by parsing the message, which makes
    # it general: any action that names a body in its error gets the truth,
    # including ones not written yet. The answer is already on disk when the
    # error arrives, so this costs no agent call — the same push-knowledge
    # bargain `param name is not valid` above already makes.
    filed = [b for b in ((state or {}).get("bodies") or [])
             if isinstance(b, dict) and b.get("component")]
    named = [b for b in filed if str(b.get("name") or "\x00") in text]
    if named and re.search(r"no body named|EXISTING bodies|loose in the root",
                           text):
        where_filed = ", ".join(
            f"'{b.get('name')}' is inside the part '{b.get('component')}'"
            for b in named)
        loose = [b.get("name", "?") for b in ((state or {}).get("bodies") or [])
                 if isinstance(b, dict) and not b.get("component")]
        notes.append(
            f"THE BODY EXISTS — it is filed into a part, not missing. "
            f"{where_filed}. Actions reach bodies that are LOOSE IN THE ROOT, "
            f"and `make_component` moved this one out, so it can no longer be "
            f"cut, filleted or shelled where it is. Do NOT build it again: a "
            f"second body of the same name is a duplicate, not a fix. Either "
            f"`run_action unfile_component` to bring the part's bodies back "
            f"to the root, change them, and file the part again — or, if this "
            f"change belongs in the first build, make it BEFORE the "
            f"make_component step. "
            + (f"Loose in the root right now: {', '.join(loose)}."
               if loose else "Nothing is loose in the root right now."))

    # A PROFILE LOOKUP THAT FOUND NOTHING is the sketch failure this record
    # names, and Fusion's word for it is the same "Bad index parameter" a body
    # lookup gets: an index, no sketch, and nothing about the gap. The state
    # now carries `open_ends` per sketch, so the answer is on disk BEFORE the
    # error arrives — the push bargain `param name is not valid` already makes,
    # and the reason this costs no agent call.
    #
    # SCOPED TO A PROFILE LOOKUP, the lesson the filed-body diagnosis records:
    # plenty of failures happen on a design that also holds an empty sketch,
    # and answering all of them with "your sketch does not close" tells a
    # builder whose problem is something else to go and fix a sketch that is
    # fine. Either the SWIG method names it or the script does.
    if "Profiles_item" in text or ("Bad index parameter" in text
                                   and ".profiles.item(" in script):
        sketches = [s for s in ((state or {}).get("sketches") or [])
                    if isinstance(s, dict)]
        empty = [s for s in sketches if not s.get("profile_count")]
        loose_ends = [s for s in empty if (s.get("open_ends") or 0) > 0]
        if loose_ends:
            named = ", ".join(
                f"'{s.get('name', '?')}' has {s.get('open_ends')} loose end(s)"
                for s in loose_ends)
            notes.append(
                f"THE SKETCH HAS NO PROFILE BECAUSE ITS CURVES DO NOT CLOSE, "
                f"and that is what the index error is really saying. {named}. "
                f"A profile exists only when the curves form ONE closed loop: "
                f"every curve must END exactly where the next BEGINS. Correct "
                f"the endpoint — do NOT add a line across the shape until "
                f"something closes, which makes a different, wrong profile and "
                f"is how a mug half-profile becomes a triangle. `poly()` and "
                f"`arc_poly()` draw a loop that cannot be open, and "
                f"`profile_of(sketch)` says which of these went wrong instead "
                f"of raising an index error.")
        elif empty:
            named = ", ".join(f"'{s.get('name', '?')}'" for s in empty)
            notes.append(
                f"There is no profile at that index: {named} closed into NONE. "
                f"Its curves do meet each other, so the loop is not open — it "
                f"encloses no area, which is what a zero-width shape or a "
                f"figure drawn twice over itself does. Check the coordinates "
                f"are the ones you meant, and use `profile_of(sketch)`, which "
                f"says which of these happened rather than raising an index "
                f"error.")
        else:
            notes.append(
                "There is no profile at that index. Read "
                "`sketch.profiles.count` before indexing it, or use "
                "`profile_of(sketch)`, which refuses rather than guess when a "
                "sketch closed into more than one region and explains the "
                "failure when it closed into none.")

    not_callable = re.search(r"'(\w+)' object is not callable", text)
    if not_callable:
        member = ""
        if where:
            call = re.search(r"\.(\w+)\s*\(", where[1])
            if call:
                member = call.group(1)
        notes.append(
            (f"`{member}` is a PROPERTY, not a method — " if member
             else "You called a PROPERTY as if it were a method — ")
            + f"reading it already gave you the {not_callable.group(1)}, and "
            "the parentheses then tried to CALL that object. Drop the "
            + (f"parentheses: `.{member}`, not `.{member}(...)`."
               if member else "parentheses and any arguments.")
        )

    # `X has no attribute 'y'` is accurate and gives the agent nothing to act
    # on: it repeats the name that failed and never offers the one that works.
    # This add-in's log carries 41 failures of
    # `VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'` and 58 of
    # `deleteMe`, and no amount of retrying finds
    # `ShadedWithVisibleEdgesOnlyVisualStyle`. With a generated surface the
    # answer is already on disk when the error arrives, so supplying it here
    # costs NO agent call — which is what makes this worth more than a lookup
    # tool the agent has to know to reach for. Silent without a table.
    missing_attr = _MISSING_ATTRIBUTE.search(text)
    if missing_attr:
        holder, wanted = missing_attr.group(1), missing_attr.group(2)
        note = fusion_api_surface.members_note(holder, wanted)
        if note:
            notes.append(note)

    # A call with the WRONG NUMBER of arguments. Python names the member and
    # the two counts and never the signature, so the only way forward from the
    # message alone is to guess another arity — which is what the last eleven
    # steps of `20260813_233134` were: `createInput()`, then a two-argument
    # form with an invented enum, then a four-argument one. `check_script`
    # cannot reject these (a `createInput` somewhere in this API takes 0 args,
    # another takes 4, and six take `*args`, so no arity is impossible without
    # knowing the receiver's type, which the source does not name), so the
    # answer has to arrive with the error. It costs no agent call.
    arity = _WRONG_ARITY.search(text)
    if arity:
        note = fusion_api_surface.signature_note(arity.group(1),
                                                 arity.group(2))
        if note:
            notes.append(note)

    return "\n".join(notes)


def timeline_len(state: dict | None) -> int | None:
    """How many features the design held, or None if the state cannot say.

    The distinction is the whole value of this function. `len(x or [])` folds a
    state that never arrived, a state whose export failed, and a genuinely
    empty document into the same 0 — and the one caller that matters
    (`pipeline._no_progress_scripts`) has to tell "this script built nothing"
    apart from "nothing measured this script", because the first stops a build
    and the second must not. Same reason `top_opening_mm2` reports None rather
    than 0.0 for could-not-measure.
    """
    if not state:
        return None
    timeline = state.get("timeline")
    return len(timeline) if isinstance(timeline, list) else None

#: `X has no attribute 'y'`, in the three shapes Python and SWIG produce it:
#: a bare class name (Fusion's own), `'X' object has no attribute`, and
#: `type object 'X' has no attribute`.
_MISSING_ATTRIBUTE = re.compile(
    r"(?:type object )?'?(\w+)'?(?: object)? has no attribute '(\w+)'")

#: `Class.member() takes ...` / `Class.member() missing N required ...` — the
#: two ways CPython reports a wrong argument count. Both name the receiver's
#: CLASS, which is the piece the source itself does not carry: the call is
#: written on a local (`shell_feats.createInput(...)`), so this error message
#: is the only place the type is stated and the only moment the signature can
#: be looked up.
_WRONG_ARITY = re.compile(
    r"(\w+)\.(\w+)\(\) (?:takes|missing) ")


def api_lookup(query: str) -> str:
    """Answer a builder's `lookup_api` call against the generated surface.

    A thin seam on purpose: the pipeline calls this rather than reaching into
    `fusion_api_surface`, so the tool has one place to be mocked and one place
    to change if the table is ever sourced differently.

    This is the PULL half, and it is the weaker one. It only helps a builder
    that knows it is unsure, and the logged failures are the opposite —
    20260728_224517 re-sent an identical `pointOnEdge(0.5)` four times without
    ever doubting it. The push half (`explain_fusion_error`, `check_script`)
    reaches that builder and costs no step; this reaches the one that hesitates
    before writing, which is the cheaper problem but a real one.
    """
    if backend.is_kernel():
        # The kernel answers from its own live objects: what a name is, how
        # it is called and what it says about itself. No generated table.
        try:
            reply = send_request_to_fusion("lookup", query=query, timeout=20)
        except PipelineError as exc:
            return f"Could not look that up: {exc}"
        return str(reply.get("answer") or reply.get("error")
                   or "Nothing is known about that name.")
    return fusion_api_surface.lookup(query)


def state_digest(state: dict | None) -> str:
    """One line saying what the design held after a step — for HISTORY only.

    The full state text belongs in exactly one place, the CURRENT FUSION STATE
    section, and both prompt builders already put it there. History was
    repeating it in full after EVERY step: at step 19 of run 20260728_224517
    that was 13 151 of the history's 22 944 characters — 57% of it — spent on
    nineteen near-identical copies of a block the model was also being shown
    live. The cost is not only tokens. That build's per-call latency went from
    about a minute at step 5 to twelve minutes at step 19, and the run was
    abandoned there, so the inspector and everything downstream of it never
    ran. What history actually has to carry is what CHANGED, which is a count
    and a body list.
    """
    if not state:
        return "(no state)"
    bodies = state.get("bodies") or []
    if bodies:
        listed = ", ".join(
            f"{b.get('name', '?')} {b.get('volume_cm3', 0):.1f} cm³" for b in bodies[:4]
        )
        if len(bodies) > 4:
            listed += f", +{len(bodies) - 4} more"
        head = f"{len(bodies)} body(ies): {listed}"
    else:
        head = "no bodies"
    return (f"{head} · {len(state.get('timeline') or [])} timeline feature(s) · "
            f"{len(state.get('sketches') or [])} sketch(es) · "
            f"{len(state.get('parameters') or [])} parameter(s)")


def _format_step_for_history(index: int, step: dict, compact: bool = False) -> str:
    """Format one conversation step for the history section of the prompt.

    *compact* drops the script SOURCE of a step that already succeeded, keeping
    its thought, its result and its state digest. See `format_history`.
    """
    parts = [f"Step {index}:"]
    tool = step.get("tool", "?")
    parts.append(f"  Thought: {step.get('thought', '')}")
    parts.append(f"  Tool:    {tool}")

    if tool == "run_script" and step.get("script"):
        if compact:
            # splitlines, not count("\n") + 1: a script ending in a newline —
            # which most of them do — would otherwise be reported one line
            # longer than it is, and the only job this number has is to be true.
            lines = len(step["script"].splitlines())
            parts.append(f"  Script:  {lines} line(s), elided — this one worked and "
                         f"later steps are built on top of it. Its effect is the "
                         f"state below.")
        else:
            preview = step["script"]
            if len(preview) > SCRIPT_PREVIEW_CHARS:
                preview = preview[:SCRIPT_PREVIEW_CHARS] + "\n  ...(truncated)"
            parts.append("  Script:\n    " + preview.replace("\n", "\n    "))

    status = step.get("status", "?")
    parts.append(f"  Result:  {status.upper()}")

    stdout = step.get("stdout", "")
    if stdout:
        preview = stdout[:STDOUT_PREVIEW_CHARS]
        if len(stdout) > STDOUT_PREVIEW_CHARS:
            preview += " ...(truncated)"
        parts.append(f"  Output:  {preview}")

    if status == "undone":
        parts.append("  Undone:  it ran, and was rolled back because a later "
                     "action in the same batch failed. It is NOT in the design.")

    error = step.get("error")
    if error:
        parts.append(f"  Error:   {_condense_error(error)}")
    if step.get("batch_undone"):
        parts.append(
            f"  Batch:   the {step['batch_undone']} action(s) before this one in "
            f"the batch were rolled back with it, so the design is exactly as "
            f"it was before the batch. Resend the WHOLE batch with this action "
            f"fixed — not just this action.")
    elif step.get("batch_kept"):
        parts.append(
            f"  Batch:   the {step['batch_kept']} action(s) before this one in "
            f"the batch could not be rolled back and ARE in the design. Do not "
            f"build them again.")

    rollback = step.get("rollback")
    if rollback and rollback.get("attempted"):
        if rollback.get("complete"):
            parts.append(
                "  Rollback: complete — safe to retry the failed operation"
            )
        else:
            remaining = ", ".join(rollback.get("remaining", []))
            parts.append(
                "  Rollback: partial — these items remain: "
                f"{remaining}. Do NOT recreate them; write only the remaining delta."
            )

    # A read that returned what the agent had already been shown says so
    # instead of repeating it. A-RAG's context tracker does exactly this for a
    # chunk the agent re-reads — it answers "this chunk has been read before"
    # at zero token cost, and the paper's reason is not only the tokens: a tool
    # that silently re-serves what you have encourages you to keep asking.
    # `get_state` here is that same call. `run_script` already returns the full
    # post-script state, so a `get_state` straight after one re-reads a state
    # the agent is being shown live in CURRENT FUSION STATE — and the log has a
    # build that spent its whole 40-step cap doing it, at 60-1000 s a call.
    # Saying so is the half `_idle_block` cannot do: that warns after the
    # second idle step, this reports the first one truthfully.
    if step.get("unchanged"):
        parts.append("  State after: UNCHANGED — this read returned exactly the "
                     "state you had already been shown. Reading it again cannot "
                     "return anything new; only a run_script can move it.")
        return "\n".join(parts)

    # A digest, not the whole state — see state_digest(). Steps recorded before
    # digests existed, and the pause step (whose "state_text" is the user's
    # answer, not a state at all), still render their text in full.
    digest = step.get("state_digest")
    if digest:
        parts.append(f"  State after: {digest}")
    else:
        state_text = step.get("state_text", "")
        if state_text:
            parts.append("  State after:")
            for line in state_text.splitlines():
                parts.append(f"    {line}")

    return "\n".join(parts)


#: How many of the most recent steps keep their script source in the history.
#: Set from what reads it: `_retry_block` escalates on STUCK_AFTER_FAILURES (3)
#: consecutive failures and `_stall_reason` stops at 5, so the window a builder
#: is ever asked to reason across is a handful of steps — this is comfortably
#: past both, and failures keep their source at any age regardless.
HISTORY_FULL_STEPS = 8


def format_history(steps: list[dict]) -> str:
    """The builder's step history, with long-superseded script source elided.

    History is the half of the builder prompt that grows. `state_digest` already
    cut the state copies that made it 57% of itself; what is left is one 450-char
    script preview per step, and at the 40-step cap that is ~18 000 characters,
    about half the prompt — on a loop whose per-call latency this project has
    already measured climbing from a minute to twelve as the prompt grew.

    So it is compacted the way AgenticRAG compacts a long agent conversation:
    keep the evidence that is still being cited, drop the rest. Its harness
    scans tool messages at a token threshold and removes everything not tied to
    a reference the model asked to preserve. The equivalent here is exact
    rather than heuristic, because the harness knows which steps are still
    live:

      * a FAILED step keeps its script at any age — that source is what
        `_retry_block`, `explain_fusion_error` and the agent's own repeat
        detection all read, and a build's dead ends are the thing a rebuild
        must not re-learn;
      * the last HISTORY_FULL_STEPS keep theirs whatever the status, because
        that is the window the agent is actively working in;
      * an older step that SUCCEEDED keeps its thought, result, output and
        state digest, and loses only the source. What a superseded success
        still has to carry is that it happened and what it left behind, and
        the digest is exactly that.

    This is also the elide-the-middle rule `TIMELINE_SHOWN` already follows for
    the timeline, and for the second reason that one has: the reranking
    literature's "lost in the middle" result is why ListT5 avoids burying
    candidates mid-list, and a 40-step history buries the recent failures —
    the steps `_retry_block` is trying to get acted on — under thirty stale
    scripts. Compacting moves them back into view.
    """
    if not steps:
        return ""
    cutoff = len(steps) - HISTORY_FULL_STEPS
    rendered = [
        _format_step_for_history(
            i, s,
            compact=(i <= cutoff and s.get("status") in ("success", "undone")),
        )
        for i, s in enumerate(steps, 1)
    ]
    return "\n".join(rendered)


def build_planning_prompt(user_request: str, current_state_text: str) -> str:
    """Build a prompt asking the LLM to output a step-by-step plan."""
    parts = [INSTRUCTIONS]
    
    parts.append("\n\n" + "═" * 60)
    parts.append("USER REQUEST")
    parts.append("═" * 60)
    parts.append(user_request)

    parts.append("\n" + "═" * 60)
    parts.append("CURRENT FUSION DESIGN STATE")
    parts.append("═" * 60)
    parts.append(current_state_text)
    
    parts.append("\n" + "═" * 60)
    parts.append("YOUR TASK: CREATE A PLAN")
    parts.append("═" * 60)
    parts.append(
        "Before writing any code, analyze the request and the current state.\n"
        "Output a clear, step-by-step numbered plan of the Fusion API actions you intend to take.\n"
        "Do NOT output JSON. Just output the text plan."
    )
    
    return "\n".join(parts)


def build_design_prompt(
    user_request: str,
    steps: list[dict],
    current_state_text: str,
    tool_call_number: int,
    plan: str = None,
) -> str:
    """
    Build the full prompt for one LLM tool-call turn.

    Args:
        user_request:       The original /design prompt text
        steps:              List of completed step dicts (tool calls + results)
        current_state_text: Formatted Fusion state string
        tool_call_number:   Which tool call this is (1-indexed)
        plan:               The approved step-by-step plan to follow
    """
    parts = [INSTRUCTIONS]

    parts.append("\n\n" + "═" * 60)
    parts.append("USER REQUEST")
    parts.append("═" * 60)
    parts.append(user_request)

    if plan:
        parts.append("\n" + "═" * 60)
        parts.append("APPROVED DESIGN PLAN")
        parts.append("═" * 60)
        parts.append(plan)

    parts.append("\n" + "═" * 60)
    parts.append("CURRENT FUSION DESIGN STATE")
    parts.append("═" * 60)
    parts.append(current_state_text)

    if steps:
        parts.append("\n" + "═" * 60)
        parts.append(f"STEPS SO FAR ({len(steps)} of max {MAX_TOOL_CALLS})")
        parts.append("═" * 60)
        for i, step in enumerate(steps, 1):
            parts.append(_format_step_for_history(i, step))

    parts.append("\n" + "═" * 60)
    parts.append(
        f"YOUR NEXT TOOL CALL (step {tool_call_number} of max {MAX_TOOL_CALLS})"
    )
    parts.append("═" * 60)
    parts.append(
        'Produce exactly one JSON object.  No markdown fences, no prose outside the JSON.'
    )

    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════════════
# LLM call + tool-call parsing
# ═══════════════════════════════════════════════════════════════════════════

def _get_client() -> OpenAI:
    """A lazily built OpenAI-compatible client for whichever provider is ACTIVE.

    Every field it needs — base URL, key, retry budget, timeout — comes off the
    provider rather than from module constants, which is what lets a second
    host be a new `Provider` and not a second code path: the SDK is the same
    against any OpenAI-compatible `/v1`. See `providers.py` for why the retry
    budget in particular has to travel with the host.

    The key rule is the provider's too: the variables it reads, and the hint
    it prints when none is set.
    """
    global _client
    if _client is None and ACTIVE.kind == "anthropic":
        # The native SDK, not an OpenAI-compatible client: see anthropic_client.
        # Typed as OpenAI above for the callers that predate it; the ones that
        # reach an Anthropic client are `call_anthropic_text` and `one_agent`.
        try:
            _client = anthropic_client.build_client(ACTIVE)
        except anthropic_client.AnthropicUnavailable as exc:
            raise PipelineError(str(exc)) from exc
    if _client is None:
        api_key = ACTIVE.api_key()
        if api_key is None:
            raise PipelineError(ACTIVE.key_hint or
                                f"no API key for {ACTIVE.host} — set "
                                f"{' or '.join(ACTIVE.key_env)}")
        _client = OpenAI(base_url=ACTIVE.base_url, api_key=api_key,
                         max_retries=ACTIVE.max_retries, timeout=ACTIVE.timeout)
    return _client


#: Fields a reasoning model puts its answer in when it leaves `content` empty.
_REASONING_FIELDS = ("reasoning", "reasoning_content")


#: Cumulative tokens for the current run, for the UI's footer. A module global
#: rather than an event because it changes inside `llm`, which cannot import
#: `pipeline` — and the renderer redraws several times a second anyway, so
#: polling it costs nothing and needs no new event kind.
_tokens_used = 0


#: Per-agent cost for the current run: {agent: {"calls", "tokens", "seconds"}}.
#: The run total above answers "how much did this cost"; this answers "on
#: WHAT", which is the question the record cannot currently settle. CLAUDE.md
#: names the model choice as the open decision and says only a real run can
#: settle it — and a real run logs the total and nothing else, so "the planner
#: costs 138-700 s a call while the whole design gate is one call" and "the
#: builder spent forty calls" are indistinguishable in the log afterwards.
#: Every agentic-RAG result in the sources is reported this way for the same
#: reason: AgenticRAG's Tables 4-5 put tokens-per-query and tool-calls-per-query
#: beside the quality number, which is what lets it say a 2.6x token overhead
#: bought a 5.9x recall gain rather than just that it was expensive.
_usage_by_agent: dict[str, dict[str, float]] = {}

#: How many tokens each agent's MOST RECENT call used, prompt and answer
#: together — what its context window held at the end of that call. Only
#: the API's own `usage.total_tokens` is recorded here, never an estimate: a
#: caller that wants a number anyway estimates from its own prompt and says
#: so (see `pipeline._lead_context`), because the Mac app draws this as a
#: gauge and a guess drawn as a measurement is the failure to avoid.
_last_call_tokens: dict[str, int] = {}

#: How many tokens the model's context window holds, for the gauge's other
#: half. 128k is the conservative figure for the models this runs on; set
#: `NVIDIA_CONTEXT_TOKENS` when the model in use holds more or less.
CONTEXT_WINDOW_TOKENS = int(os.environ.get("NVIDIA_CONTEXT_TOKENS") or 128_000)

#: Who the next `note_usage` belongs to, and which `static_prefix` is in
#: force. THREAD-LOCAL, because the pipeline now runs some agent calls on a
#: background thread (research beside requirements, the materials plan beside
#: the geometry review): a module global would file one thread's tokens under
#: the other thread's agent and send one agent's standing instructions as the
#: other's system turn. `usage_scope` restores the previous value on exit so a
#: nested call (the repair pass) attributes to the agent whose output it is
#: repairing rather than to whatever ran last.
_tls = threading.local()

#: Guards the shared cost table and the run total. Two agents can now finish a
#: call at the same moment, and `_bucket`'s setdefault racing `usage_by_agent`'s
#: iteration raises "dictionary changed size during iteration" inside the
#: budget check. Re-entrant because `usage_scope.__exit__` takes it around
#: `_bucket`.
_usage_lock = threading.RLock()


def current_usage_agent() -> str:
    """The agent the next `note_usage` on THIS thread is filed under, or ""."""
    return getattr(_tls, "usage_agent", "")

#: What an unattributed call is filed under — a direct `call_text_model` from
#: `llm.py`'s own single-agent loop, or from `model_bench`. Named rather than
#: dropped: a table that silently omits calls understates the run's cost, which
#: is the failure this whole block exists to prevent.
UNATTRIBUTED = "(unattributed)"


def reset_tokens() -> None:
    """Zero the counters. The UI calls this at the start of each prompt."""
    global _tokens_used
    with _usage_lock:
        _tokens_used = 0
        _usage_by_agent.clear()
        _last_call_tokens.clear()


def last_call_tokens(agent: str) -> int | None:
    """What *agent*'s latest call used in total, or None when the API did not say."""
    return _last_call_tokens.get(agent)


def tokens_used() -> int:
    return _tokens_used


class usage_scope:
    """Attribute every model call made inside the block to *agent*.

    Wall clock is measured here rather than in `note_usage` on purpose: a call
    that times out, 504s, or is retried by the client spends the minutes this
    project's whole latency problem is about and returns no `usage` at all, so
    timing the response would report the one number that is never the slow one.
    Tokens and call count still come from `note_usage`, because those are facts
    about a response that actually arrived.

    Re-entrant and exception-safe: the previous scope is restored on the way
    out, so a raised PipelineError still leaves the seconds it burned recorded.
    """

    __slots__ = ("agent", "_previous", "_started")

    def __init__(self, agent: str):
        self.agent = agent or UNATTRIBUTED

    def __enter__(self):
        self._previous = current_usage_agent()
        _tls.usage_agent = self.agent
        self._started = time.monotonic()
        return self

    def __exit__(self, *exc):
        _tls.usage_agent = self._previous
        with _usage_lock:
            _bucket(self.agent)["seconds"] += time.monotonic() - self._started
        return False


def _bucket(agent: str) -> dict[str, float]:
    return _usage_by_agent.setdefault(
        agent or UNATTRIBUTED, {"calls": 0, "tokens": 0, "seconds": 0.0})


def reasoning_tokens(usage) -> int | None:
    """The API's own count of reasoning tokens in one call, or None.

    None when the provider does not report one — which is NOT zero: a table
    that wrote 0 there would claim a call did not reason when nobody said.
    Read from `completion_tokens_details`, where the OpenAI-compatible APIs
    put it, because NO_THINK cannot answer the question: on the default model
    the turn is sent and the model reasons anyway.
    """
    details = getattr(usage, "completion_tokens_details", None)
    value = getattr(details, "reasoning_tokens", None)
    return int(value) if isinstance(value, (int, float)) and value >= 0 else None


def usage_by_agent() -> dict[str, dict[str, float]]:
    """A copy of the per-agent cost table, for the run summary."""
    with _usage_lock:
        return {agent: dict(row) for agent, row in _usage_by_agent.items()}


def format_usage_table(usage: dict[str, dict[str, float]] | None = None) -> list[str]:
    """The per-agent cost table as plain lines, most expensive first.

    Sorted by seconds rather than tokens because seconds are what actually
    ends these runs: the record is full of builds abandoned by the user, not
    builds that ran out of tokens.
    """
    usage = usage_by_agent() if usage is None else usage
    if not usage:
        return []
    rows = sorted(usage.items(), key=lambda kv: -kv[1].get("seconds", 0.0))
    lines = [f"  {'agent':<24} {'calls':>6} {'tokens':>10} {'reasoning':>10} "
             f"{'seconds':>9} {'s/call':>8}"]

    def thought(value) -> str:
        # "—" where no call reported it: unknown is not zero.
        return f"{int(value):>10,}" if value is not None else f"{'—':>10}"

    for agent, row in rows:
        calls = int(row.get("calls", 0))
        secs = row.get("seconds", 0.0)
        per = f"{secs / calls:8.1f}" if calls else " " * 8
        lines.append(f"  {agent:<24} {calls:>6} {int(row.get('tokens', 0)):>10,} "
                     f"{thought(row.get('reasoning'))} {secs:>9.1f} {per}")
    total_calls = sum(int(r.get("calls", 0)) for r in usage.values())
    total_tokens = sum(int(r.get("tokens", 0)) for r in usage.values())
    total_secs = sum(r.get("seconds", 0.0) for r in usage.values())
    per = f"{total_secs / total_calls:8.1f}" if total_calls else " " * 8
    lines.append(f"  {'TOTAL':<24} {total_calls:>6} {total_tokens:>10,} "
                 f"{thought(total_reasoning(usage))} {total_secs:>9.1f} {per}")
    return lines


def total_reasoning(usage: dict[str, dict[str, float]] | None = None) -> int | None:
    """Reasoning tokens across every agent, or None if no call reported any."""
    usage = usage_by_agent() if usage is None else usage
    known = [r["reasoning"] for r in usage.values() if "reasoning" in r]
    return int(sum(known)) if known else None


def note_usage(response) -> None:
    """Add one call's tokens to the run total and to the current agent's row.

    Prefers the API's own `usage.total_tokens`, which is exact. The fallback
    estimate exists because a provider that omits `usage` would otherwise make
    the footer read zero for a whole run, which is worse than approximate:
    a user watching the number decide whether to keep going needs it to move.
    """
    with _usage_lock:
        _note_usage_locked(response)


def _note_usage_locked(response) -> None:
    global _tokens_used
    agent = current_usage_agent()
    row = _bucket(agent)
    row["calls"] += 1
    usage = getattr(response, "usage", None)
    thought = reasoning_tokens(usage)
    if thought is not None:
        # Present only once some call REPORTED it, so the table can tell
        # "reasoned 0" from "the provider never said".
        row["reasoning"] = row.get("reasoning", 0) + thought
    total = getattr(usage, "total_tokens", None)
    if not isinstance(total, (int, float)):
        # Anthropic reports the parts, never the sum: input, output, and the
        # two cache counts (cache reads are billed at a tenth, but they are
        # still context the model held, which is what this gauge measures).
        parts = [getattr(usage, name, None) for name in (
            "input_tokens", "output_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens")]
        if any(isinstance(p, (int, float)) for p in parts[:2]):
            total = sum(p for p in parts if isinstance(p, (int, float)))
    if isinstance(total, (int, float)) and total > 0:
        _tokens_used += int(total)
        row["tokens"] += int(total)
        _last_call_tokens[agent or UNATTRIBUTED] = int(total)
        return
    try:                       # ~4 chars per token is the usual rough ratio
        text = response.choices[0].message.content or ""
        estimate = max(1, len(text) // 4)
        _tokens_used += estimate
        row["tokens"] += estimate
    except Exception:          # noqa: BLE001 — accounting must never break a run
        pass


class EmptyReply(PipelineError):
    """A reply with nothing in `content`. Worth ONE more sample: see
    `call_text_model`."""


def message_text(response, model: str) -> str:
    """The assistant's text, or a PipelineError that says what went wrong.

    "NVIDIA API returned an empty response" was true and useless. The reason it
    is empty is almost always that the configured model is a REASONING model:
    it answers in `reasoning_content` and leaves `content` None, so every agent
    in the pipeline reads nothing and the run dies with no clue why. That is a
    live trap — `nvidia/llama-3.3-nemotron-super-49b-v1.5` is one of the
    fastest models this account can reach, roughly a hundred times quicker per
    call than the current default, and swapping to it naively breaks every
    stage. Name the cause and the fix instead.
    """
    # Before the empty-content checks below: a call that came back useless
    # still spent its tokens, and a footer that only counts successes
    # understates a run that is failing and retrying — the exact run whose
    # cost the user most wants to see.
    note_usage(response)

    message = response.choices[0].message
    raw = getattr(message, "content", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()

    extra = getattr(message, "model_extra", None) or {}
    thought = next((str(extra[k]) for k in _REASONING_FIELDS
                    if str(extra.get(k) or "").strip()), "")
    if thought:
        raise EmptyReply(
            f"`{model}` returned an empty `content` and put its answer in "
            f"`reasoning_content` — it is a REASONING model, and every agent "
            f"here reads `content`. Some reasoning models answer in `content` "
            f"when sent a '{NO_THINK_TURN}' system turn (NVIDIA_NO_THINK=1) — "
            f"not every one honours it — or configure a non-reasoning "
            f"model. Run `python model_bench.py --candidates` to see which ones "
            f"satisfy this pipeline's contract and how fast they are. "
            f"(It began: {thought.strip()[:120]!r})"
        )
    raise EmptyReply(
        f"`{model}` returned an empty response with no reasoning trace. If this "
        f"repeats, check the model with `python model_bench.py {model}`."
    )


#: The standing instructions of the agent whose call is being made, set by
#: `static_prefix` around one agent call lives on `_tls` (thread-local) for
#: `usage_scope`'s reason. Read by `chat_messages` on the CALLING thread,
#: before the request is handed to `call_interruptibly`'s worker, so that
#: worker never needs to see it.


class static_prefix:
    """Within the block, a prompt that STARTS with *text* sends *text* as a
    system message and only the rest as the user message.

    This is how an agent call becomes cache-friendly without changing the
    signature of anything between `get_agent_decision` and the client: the
    stages still build one prompt string (and the tests that fake
    `call_vision_model` still read the whole of it), and the split happens at
    the last moment, in `chat_messages`. A prompt that does not start with the
    prefix — the repair pass, a bench probe — is sent exactly as before.
    """

    __slots__ = ("text", "_previous")

    def __init__(self, text: str):
        self.text = text or ""

    def __enter__(self):
        self._previous = current_static_prefix()
        _tls.static_prefix = self.text
        return self

    def __exit__(self, *exc):
        _tls.static_prefix = self._previous
        return False


def current_static_prefix() -> str:
    """The `static_prefix` in force, or "" outside one."""
    return getattr(_tls, "static_prefix", "")


def _split_static(content, prefix: str):
    """(system, rest) when *content* opens with *prefix*, else (None, content)."""
    if not prefix:
        return None, content
    if isinstance(content, str):
        if content.startswith(prefix) and len(content) > len(prefix):
            return prefix, content[len(prefix):].lstrip("\n")
        return None, content
    if (isinstance(content, list) and content
            and isinstance(content[0], dict) and content[0].get("type") == "text"):
        head, rest = _split_static(content[0].get("text", ""), prefix)
        if head is not None:
            return head, [{**content[0], "text": rest}] + list(content[1:])
    return None, content


def chat_messages(content, system: str | None = None) -> list[dict]:
    """The message list for one agent turn, honouring NVIDIA_NO_THINK.

    *content* is either a prompt string or an OpenAI content-parts list (the
    vision path builds one to attach the render). Both call sites go through
    here so the two cannot disagree about whether the system turn was sent —
    a reviewer silently thinking while the builders do not would make the two
    halves of a run behave differently for no visible reason.

    *system* is the agent's STANDING instructions, sent as a system message
    ahead of the user turn so an OpenAI-compatible endpoint's prefix
    cache can reuse the identical prefix across that agent's calls. When it is
    not given, the `static_prefix` in force is split off *content* if *content*
    opens with it. The order is fixed: the NO_THINK turn, then the
    instructions, then the user message — every byte before the user turn is
    identical from one call of an agent to the next, which is the whole point.
    """
    if system is None:
        system, content = _split_static(content, current_static_prefix())
    messages = []
    if NO_THINK:
        messages.append({"role": "system", "content": NO_THINK_TURN})
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content})
    return messages


# ─── A transient gateway failure does not kill a run ───────────────────────
# The `openai` client already retries (`ACTIVE.max_retries`) with a backoff of
# seconds, which is right for a blip and wrong for the free tier's actual
# failure: a gateway that is OVERLOADED for a minute or two. `20260917_204626`
# died 26 minutes in on `503 - Service temporarily overloaded`, and
# `20260821_121808` on `Connection error.` — both after the SDK had already
# retried, both taking every minute of work before them down with them. This
# is one bounded layer on top: wait tens of seconds (the provider's
# `gateway_retry_waits`, 30 s then 90 s on the cloud), and try again.
#
# What it retries is a WHITELIST, for the reason `lessons.py`'s status test is
# one: a status nobody thought about must not start being retried silently.
#
#   * 429, 502, 503, 504 — the gateway saying "not now". Retrying is the fix.
#   * `APIConnectionError` — the request never got an answer at all.
#
# What it does NOT retry, each on purpose:
#
#   * 400/401/403/404/410/422 and everything else — a problem with the request,
#     the key or the MODEL. A 410 is a retired model and a 404 a model this
#     account cannot reach (CLAUDE.md, "LLM provider"); waiting two minutes to
#     be told the same thing again is two minutes of nothing.
#   * `APITimeoutError` — a subclass of `APIConnectionError`, which is why it is
#     tested FIRST. A timed-out call has already cost up to `timeout` x
#     (`max_retries` + 1) — 15 minutes on the cloud now, and 25 when it was
#     4 x 300 s, the ceiling `20260813_233134` paid twice. Retrying it buys
#     that again, which is the
#     budget spent on the one outcome least likely to change.
_TRANSIENT_STATUS = frozenset({429, 502, 503, 504})

#: How finely a retry wait polls for `/stop`. The same quarter-second
#: `call_interruptibly` uses, so a stop during a 90-second wait is as immediate
#: as a stop during the call itself.
_RETRY_POLL_SECONDS = 0.25

#: The sleep the wait is made of. A module global so a test can replace it
#: rather than waiting two real minutes.
_retry_sleep = time.sleep

#: callable(text) -> bool | None, registered by pipeline.py to put a retry
#: notice in front of the user as a `note` event. Unset, or returning False, it
#: prints — the single-agent
#: loop and `model_bench` have no event sink and should still say why they
#: went quiet for a minute and a half.
_retry_note_hook = None
#: callable() -> float | None: the run's remaining wall-clock seconds, None when
#: unbounded or unmetered. Registered by pipeline.py, which owns the budget;
#: `llm` cannot import `pipeline`.
_retry_remaining_hook = None


def set_gateway_retry_hooks(note=None, remaining=None) -> None:
    """Register how a retry is announced and how much clock the run has left."""
    global _retry_note_hook, _retry_remaining_hook
    _retry_note_hook = note
    _retry_remaining_hook = remaining


def is_transient_gateway_error(exc: BaseException) -> bool:
    """True for a failure the SAME request may well not meet a minute later."""
    if isinstance(exc, APITimeoutError):
        return False
    if isinstance(exc, APIStatusError):
        return getattr(exc, "status_code", None) in _TRANSIENT_STATUS
    if isinstance(exc, APIConnectionError):
        return True
    # The `anthropic` SDK has its own exception classes with the same names and
    # the same `status_code`. Matched by shape so this module does not import
    # it: a timeout is still not retried, for the reason above.
    if type(exc).__module__.split(".")[0] == "anthropic":
        if isinstance(getattr(exc, "status_code", None), int):
            return exc.status_code in _TRANSIENT_STATUS
        return type(exc).__name__ == "APIConnectionError"
    return False


def _retry_note(text: str) -> None:
    if _retry_note_hook is not None:
        try:
            # A hook returning exactly False delivered nothing (no front end
            # listening) — print instead. None counts as delivered.
            if _retry_note_hook(text) is not False:
                return
        except Exception:  # noqa: BLE001 — a notice must never break the run
            pass
    console.print(f"[{STYLE_WARNING}]{text}[/]")


def _retry_remaining() -> float | None:
    if _retry_remaining_hook is None:
        return None
    try:
        return _retry_remaining_hook()
    except Exception:  # noqa: BLE001 — unknown clock means "hold nothing back"
        return None


def _wait_cancellably(seconds: float) -> None:
    """Sleep *seconds*, checking for `/stop` (and honouring `/pause`) throughout.

    Counted down by the slices actually slept rather than against a deadline,
    so a replaced `_retry_sleep` that does not advance the clock still ends.
    """
    left = float(seconds)
    while left > 0:
        raise_if_cancelled()
        step = min(_RETRY_POLL_SECONDS, left)
        _retry_sleep(step)
        left -= step
    raise_if_cancelled()


def call_with_gateway_retry(fn, *, what: str = "model call"):
    """`call_interruptibly(fn)`, retried after a pause on a TRANSIENT failure.

    Four things are load-bearing:

    * **The provider decides.** An empty `ACTIVE.gateway_retry_waits` — the
      local provider's — is exactly `call_interruptibly(fn)`: on localhost a
      refused socket is a daemon that is not running, not a queue.
    * **Budget-aware, before the wait rather than after.** A retry the run's
      remaining wall clock cannot cover is not started, and the ORIGINAL error
      is raised instead: the budget's own rule (check before the call, never
      after) applied to the wait. The wait itself is counted as spent — the run
      is working, on the gateway's schedule rather than on a person's, which is
      what `budget.Spend.paused()` exists to tell apart — and it lands inside
      the caller's `usage_scope`, so a retried call is still ONE agent call's
      seconds in the cost table, and one call (only a response that arrived is
      counted).
    * **Cancellable throughout.** `/stop` during a 90-second wait stops at the
      next quarter-second, not after it.
    * **Exhausted means the original error**, re-raised as the exception the
      caller would have seen with no retry layer at all, so every handler
      downstream — `call_vision_model`'s degrade, `run_pipeline`'s outcome —
      behaves as before.
    """
    waits = tuple(getattr(ACTIVE, "gateway_retry_waits", ()) or ())
    attempt = 0
    while True:
        try:
            return call_interruptibly(fn)
        except (PipelineError, PipelineCancelled):
            raise
        except Exception as exc:
            if attempt >= len(waits) or not is_transient_gateway_error(exc):
                raise
            wait = waits[attempt]
            left = _retry_remaining()
            if left is not None and left <= wait:
                _retry_note(f"{ACTIVE.host} {what} failed ({_short_error(exc)}); "
                            f"not retrying — {left:.0f} s of run budget left, "
                            f"and the wait alone is {wait:.0f} s")
                raise
            attempt += 1
            _retry_note(f"{ACTIVE.host} {what} failed ({_short_error(exc)}) — "
                        f"waiting {wait:.0f} s, then retry {attempt} of "
                        f"{len(waits)}")
            _wait_cancellably(wait)


def _short_error(exc: BaseException) -> str:
    """One line naming the failure, for a notice rather than a traceback."""
    status = getattr(exc, "status_code", None)
    text = " ".join(str(exc).split())
    if len(text) > 120:
        text = text[:117] + "..."
    return f"HTTP {status}: {text}" if status else text or type(exc).__name__


def call_text_model(prompt: str, model: str | None = None,
                    system: str | None = None) -> str:
    """Call an NVIDIA text model and return the stripped response string.

    *system* is passed to `chat_messages`; the list is built here, on the
    calling thread, because the request itself may run on a worker.
    """
    if ACTIVE.kind == "anthropic":
        return call_anthropic_text(prompt, model=model, system=system)
    messages = chat_messages(prompt, system)

    def _do_call():
        return _get_client().chat.completions.create(
            model=model or MODEL,
            messages=messages,
        )
    # ONE EMPTY REPLY IS A SAMPLE, NOT A MODEL. The default reasoning model
    # answers in `content` on nearly every call and, now and then, leaves it
    # empty with the whole answer in `reasoning_content`: 20261011_055920's
    # builder did that once, at its 31st call, and the PipelineError ended a
    # run that was building. A model that ALWAYS does it (the trap
    # `message_text` diagnoses) fails the second sample the same way and is
    # reported exactly as before; one that did it once gets its answer.
    for attempt in (1, 2):
        try:
            response = call_with_gateway_retry(_do_call)
        except (PipelineError, PipelineCancelled):
            raise
        except Exception as exc:
            raise PipelineError(f"NVIDIA API request failed: {exc}") from exc
        try:
            return message_text(response, model or MODEL)
        except EmptyReply as exc:
            if attempt == 2:
                raise
            _retry_note(f"{model or MODEL} came back with nothing in its "
                        f"answer ({str(exc)[:60]}...) — asking once more")
    raise AssertionError("unreachable")


def call_anthropic_text(prompt: str, model: str | None = None,
                        system: str | None = None,
                        image_path: Path | str | None = None) -> str:
    """One Anthropic call returning text: the same job `call_text_model` does
    on the other provider, with the render attached as an image block when
    *image_path* is given and readable.

    The standing instructions in force (`static_prefix`) become the system
    prompt, as `chat_messages` makes them the system turn, so the cacheable
    prefix is the same bytes from one call of an agent to the next.
    """
    if system is None:
        system, prompt = _split_static(prompt, current_static_prefix())
    content: list = []
    block = anthropic_client.image_block(image_path) if image_path else None
    if block is not None:
        content.append(block)
    content.append({"type": "text", "text": prompt})
    messages = [{"role": "user", "content": content}]
    use = model or MODEL
    client = _get_client()
    try:
        message = call_with_gateway_retry(
            lambda: anthropic_client.create(client, use, system, None, messages,
                                            max_tokens=16_000))
    except (PipelineError, PipelineCancelled):
        raise
    except Exception as exc:
        raise PipelineError(f"{ACTIVE.host} API request failed: {exc}") from exc
    note_usage(message)
    turn = anthropic_client.read(message)
    if turn.stop_reason == "refusal":
        raise PipelineError(f"`{use}` declined the request (stop_reason: refusal)")
    if not turn.text:
        raise EmptyReply(f"`{use}` returned no text (stop_reason: "
                         f"{turn.stop_reason or 'none'})")
    return turn.text


def strip_json_fence(text: str) -> str:
    """Remove optional leading/trailing ``` markdown fences."""
    text = text.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def parse_tool_call(raw_output: str) -> dict:
    """
    Parse and validate a tool-call JSON from the LLM.

    Returns a dict with at minimum {"tool": ..., "thought": ...}.
    Raises PipelineError on any validation failure.
    """
    text = strip_json_fence(raw_output)

    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PipelineError(f"Tool call was not valid JSON: {exc}") from exc

    if not isinstance(obj, dict):
        raise PipelineError("Tool call must be a JSON object (got a non-object).")

    tool = obj.get("tool")
    if tool not in {"run_script", "get_state", "done"}:
        raise PipelineError(
            f'Tool call has invalid "tool" value: {tool!r}. '
            'Must be one of: "run_script", "get_state", "done".'
        )

    if tool == "run_script":
        script = obj.get("script")
        if not isinstance(script, str) or not script.strip():
            raise PipelineError(
                '"run_script" tool call must include a non-empty "script" string.'
            )

    if tool == "done" and "summary" not in obj:
        obj["summary"] = "Design complete."

    if "thought" not in obj:
        obj["thought"] = ""

    return obj


def repair_tool_call(raw_output: str, error: Exception) -> str:
    """Ask the model to repair an invalid tool-call output."""
    repair_prompt = (
        "The output below was supposed to be a tool-call JSON object for the "
        "Athena Fusion 360 pipeline, but it failed validation.\n\n"
        f"Validation error:\n{error}\n\n"
        f"Bad output:\n{raw_output}\n\n"
        "Return ONLY a corrected JSON object.  No markdown, no explanation.\n"
        "Required fields:\n"
        '  "thought": short explanation of your reasoning (string)\n'
        '  "tool":    one of "run_script", "get_state", or "done"\n'
        '  "script":  Python code string (required when tool is "run_script")\n'
        '  "summary": completion summary (required when tool is "done")\n'
    )
    return call_text_model(repair_prompt)


def get_valid_tool_call(prompt: str) -> dict:
    """
    Call the LLM and return a validated tool-call dict.
    Makes one repair attempt if the first response is invalid.
    """
    raw = call_text_model(prompt)

    try:
        return parse_tool_call(raw)
    except PipelineError as first_error:
        console.print(f"[{STYLE_WARNING}]repairing tool call...[/]")
        repaired = repair_tool_call(raw, first_error)
        try:
            return parse_tool_call(repaired)
        except PipelineError as second_error:
            raise PipelineError(
                f"LLM failed to produce a valid tool call after repair attempt.\n"
                f"  Original error: {first_error}\n"
                f"  Repair error:   {second_error}"
            ) from second_error


# ═══════════════════════════════════════════════════════════════════════════
# Step logging
# ═══════════════════════════════════════════════════════════════════════════

def create_run_log_dir(user_prompt: str) -> Path:
    """A fresh directory for this run's log. Never collides, never overwrites.

    The id is a timestamp to the second, which was safe for as long as the
    only thing that made one was a pipeline run — those take 36-61 minutes, so
    two in the same second was not a scenario. The parametric fast path is a
    second end to end, and a bare `mkdir()` then raises FileExistsError on the
    second edit and takes the edit down with it.

    Suffixed rather than reused: a run's log is a record of one run, and two
    of them writing `summary.txt` into the same directory would leave a file
    describing neither.
    """
    LOG_DIR.mkdir(exist_ok=True)
    run_id  = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = LOG_DIR / run_id
    suffix = 2
    while run_dir.exists():
        run_dir = LOG_DIR / f"{run_id}_{suffix}"
        suffix += 1
    run_dir.mkdir()
    (run_dir / "request.txt").write_text(user_prompt + "\n", encoding="utf-8")
    return run_dir


def log_step(run_dir: Path, step_number: int, tool_call: dict, response: dict):
    """Write one tool-call step to the run log directory."""
    step_dir = run_dir / f"step_{step_number:02d}"
    step_dir.mkdir(exist_ok=True)

    (step_dir / "tool_call.json").write_text(
        json.dumps(tool_call, indent=2), encoding="utf-8"
    )
    (step_dir / "response.json").write_text(
        json.dumps(response, indent=2, default=str), encoding="utf-8"
    )

    # Copy the render if one was produced
    if response.get("render_updated") and RENDER_PATH.exists():
        shutil.copy2(RENDER_PATH, step_dir / "render.png")


# ═══════════════════════════════════════════════════════════════════════════
# Agentic design loop
# ═══════════════════════════════════════════════════════════════════════════

def agentic_design_loop(user_prompt: str) -> str:
    """
    Run the agentic Fusion design loop for *user_prompt*.

    Returns the completion summary string.
    Raises PipelineError on unrecoverable failures.
    """
    ensure_fusion_ready()
    run_dir = create_run_log_dir(user_prompt)

    # ── Get initial Fusion state ──────────────────────────────────────────
    _set_status("reading Fusion state...")
    init_response   = get_fusion_state()
    current_state   = init_response.get("state", {})
    state_text      = format_state_for_prompt(current_state)

    # ── Planning Phase ────────────────────────────────────────────────────
    _set_status("planning...")
    planning_prompt = build_planning_prompt(user_prompt, state_text)
    plan_text = call_text_model(planning_prompt)
    console.print()
    console.print(Panel(plan_text, title="Plan", border_style=STYLE_DIM))
    console.print()

    steps: list[dict] = []   # completed tool-call records

    for tool_call_num in range(1, MAX_TOOL_CALLS + 1):
        # ── Build prompt ──────────────────────────────────────────────────
        prompt = build_design_prompt(user_prompt, steps, state_text, tool_call_num, plan_text)

        # ── Ask LLM ──────────────────────────────────────────────────────
        _set_status(f"step {tool_call_num}/{MAX_TOOL_CALLS} — thinking...")
        tool_call = get_valid_tool_call(prompt)
        tool      = tool_call["tool"]
        thought   = tool_call.get("thought", "")

        _print_step_header(tool_call_num, tool, thought)

        # ── Dispatch ──────────────────────────────────────────────────────

        if tool == "done":
            summary = tool_call.get("summary", "Design complete.")
            log_step(run_dir, tool_call_num, tool_call,
                     {"status": "done", "summary": summary})
            return summary

        elif tool == "get_state":
            _set_status("reading Fusion state...")
            response = get_fusion_state()
            current_state = response.get("state", {})
            state_text    = format_state_for_prompt(current_state)

            step = {
                "tool":       "get_state",
                "thought":    thought,
                "status":     "success",
                "state_text": state_text,
                "state_digest": state_digest(current_state),
            }
            steps.append(step)
            log_step(run_dir, tool_call_num, tool_call, response)

        elif tool == "run_script":
            script, repaired = normalise_script(tool_call["script"])
            if repaired:
                console.print(f"[dim]{repaired}[/dim]")
            _print_script_panel(script)

            # Cheapest possible failure: reject a script that cannot run
            # before spending a Fusion round-trip on it. State is untouched,
            # so it is carried forward rather than re-read.
            preflight = check_script(script)
            if preflight:
                _print_script_result(False, preflight.splitlines()[1].strip()
                                     if len(preflight.splitlines()) > 1 else preflight)
                step = {
                    "tool": "run_script", "thought": thought, "script": script,
                    "status": "failure", "stdout": "", "error": preflight,
                    "state_text": state_text,
                    "state_digest": state_digest(current_state),
                }
                steps.append(step)
                log_step(run_dir, tool_call_num, tool_call,
                         {"status": "preflight_rejected", "error": preflight})
                continue

            _set_status("executing script in Fusion...")

            response      = run_script_in_fusion(script)
            status        = response.get("status", "failure")
            stdout_text   = response.get("stdout", "")
            error_text    = response.get("error")
            current_state = response.get("state", {})
            state_text    = format_state_for_prompt(current_state)

            if status == "success":
                preview = stdout_text[:200].rstrip() if stdout_text.strip() else ""
                _print_script_result(True, preview)
            else:
                preview = error_text.splitlines()[-1][:120] if error_text else ""
                _print_script_result(False, preview)

            step = {
                "tool":       "run_script",
                "thought":    thought,
                "script":     script,
                "status":     status,
                "stdout":     stdout_text,
                "error":      error_text,
                "state_text": state_text,
                "state_digest": state_digest(current_state),
                "rollback":   response.get("rollback"),
            }
            steps.append(step)
            log_step(run_dir, tool_call_num, tool_call, response)

    raise PipelineError(
        f"Agentic design loop did not produce a 'done' call within "
        f"{MAX_TOOL_CALLS} tool calls.  The design log is in {run_dir}."
    )


# ═══════════════════════════════════════════════════════════════════════════
# Normal chat
# ═══════════════════════════════════════════════════════════════════════════

def build_chat_prompt(history: list[dict], user_prompt: str) -> str:
    lines = [CHAT_SYSTEM_PROMPT, ""]

    if history:
        lines.append("Conversation so far:")
        for turn in history[-MAX_CHAT_HISTORY:]:
            lines.append(f"User: {turn['user']}")
            lines.append(f"Assistant: {turn['assistant']}")
        lines.append("")

    lines.append(f"User: {user_prompt}")
    lines.append("Assistant:")
    return "\n".join(lines)


def chat_response(history: list[dict], user_prompt: str) -> str:
    reply = call_text_model(build_chat_prompt(history, user_prompt))
    _remember_chat_turn(history, user_prompt, reply)
    return reply


def _remember_chat_turn(history: list[dict], user: str, assistant: str):
    history.append({"user": user, "assistant": assistant})
    if len(history) > MAX_CHAT_HISTORY:
        del history[:-MAX_CHAT_HISTORY]


def _remember_pipeline_event(history: list[dict], user_prompt: str, summary: str):
    _remember_chat_turn(history, f"/design {user_prompt}",
                        f"[Pipeline] {summary}")


def is_probably_cad_request(text: str) -> bool:
    normalized = text.lower().strip()
    if normalized in NON_CAD_PROMPTS:
        return False
    return (any(w in normalized for w in CAD_HINT_WORDS)
            or any(c.isdigit() for c in normalized))


# ═══════════════════════════════════════════════════════════════════════════
# Top-level prompt handler (called from main loop)
# ═══════════════════════════════════════════════════════════════════════════

def handle_prompt(user_prompt: str, chat_history: list[dict]):
    """
    Route the user's input to either the agentic design loop or normal chat.
    """
    if not user_prompt:
        raise PipelineError("Prompt cannot be empty.")

    if user_prompt.startswith("/") and not user_prompt.startswith("/design"):
        raise PipelineError(
            "Unknown command.  Use /design <CAD request>, /exit, or /quit."
        )

    if not user_prompt.startswith("/design"):
        if is_probably_cad_request(user_prompt):
            console.print(
                f"[{STYLE_WARNING}]Use /design before CAD requests "
                "so I generate Fusion actions.[/]"
            )
            return
        console.print(chat_response(chat_history, user_prompt))
        return

    # ── /design path ─────────────────────────────────────────────────────
    design_request = user_prompt[len("/design"):].strip()
    if not design_request:
        raise PipelineError("Design request cannot be empty.")

    try:
        with DesignStatusPrinter():
            summary = agentic_design_loop(design_request)
    except PipelineError as exc:
        _remember_pipeline_event(chat_history, design_request,
                                 f"Design failed: {exc}")
        raise

    _remember_pipeline_event(chat_history, design_request,
                             f"Design completed: {summary}")
    console.print(Panel(summary, title="Done", border_style="green", style="green"))


# ═══════════════════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════════════════

def main():
    _print_banner()
    chat_history: list[dict] = []

    while True:
        try:
            user_input = console.input(f"[{STYLE_ACCENT}]❯[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break

        if not user_input:
            continue

        if user_input.lower() in {"/exit", "/quit"}:
            break

        try:
            handle_prompt(user_input, chat_history)
        except PipelineError as exc:
            console.print(Panel(str(exc), title="Error", border_style="red", style="red"))
        except Exception as exc:
            console.print(
                Panel(str(exc), title="Unexpected Error", border_style="red", style="red")
            )


if __name__ == "__main__":
    main()