"""Run one baseline brief through condition A: Claude Code, headless, on
Autodesk's own local Fusion MCP server, and nothing of Intuition CAD's.

    python3 baseline_run.py BRIEF MODEL RUN [--dry-run] [--log-dir DIR]

    BRIEF  vase | iphone16-case | pi5-case | hinged-box | shelf-bracket
    MODEL  haiku | sonnet | opus (or the id: claude-haiku-5-5 ...)
    RUN    1, 2, 3 ... (the repeat number; part of the folder's name)

`BASELINE_BRIEFS.md` is the design note: what condition A is, why the client is
`claude -p`, and every choice made here (section 7). This file only carries it
out, and writes down what it did.

WHAT IT DOES, in order: checks that `claude` is installed and that the Fusion
MCP answers (an `initialize` and a `tools/list`, kept in the run folder, since
the tool list is discovered at connection time and "may evolve between
releases"); writes an `--mcp-config` file pointing at the endpoint; launches
`claude -p` with the one generic system line and the brief on stdin; reads its
`stream-json` output as it arrives, saving the transcript and any image a tool
returned; stops it at the turn cap or the wall-clock cap, and scores neither a
cap nor a failure as anything but what it was; appends ONE ledger row
(condition `A`); and prints how to score the part.

NO API KEY. The child runs on the owner's Claude login. `ANTHROPIC_API_KEY`
and `ANTHROPIC_AUTH_TOKEN` are removed from its environment, because a key in
the environment would make Claude Code bill the API instead of the login
without anything saying so, and `--bare` is not used because it accepts only
a key.

THE ENDPOINT is read from `AI_CAD_FUSION_MCP_URL` and defaults to the one
Autodesk documents, `http://127.0.0.1:27182/mcp` (help.autodesk.com, guid
ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html, read
2026-10-28: "The default port is 27182. If you change the port in Fusion
preferences, update the URL"). The transport is Streamable HTTP, with no
authentication. Claude Code is NOT among the clients that page names (Claude
Desktop, Cursor, VS Code); `type: http` in `--mcp-config` is Claude Code's own
spelling for the same transport and has not been confirmed against the live
server.

WHAT HAS NEVER HAPPENED: a run against a live Fusion. See the PR.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import ledger

ROOT = Path(__file__).resolve().parent

#: What the owner decided (`BASELINE_BRIEFS.md` section 7): one generic line,
#: identical in every condition. `{path}` is where the STEP file goes.
SYSTEM_LINE = ("You design parts in Fusion 360 using the available tools. "
               "Units are millimetres. When finished, export the part as a "
               "STEP file to {path}.")

#: Per run: 60 minutes of wall clock and 150 turns. A run that hits either is
#: scored as it stands.
MAX_SECONDS = 3600
MAX_TURNS = 150

DEFAULT_URL = "http://127.0.0.1:27182/mcp"
SERVER_NAME = "autodesk-fusion"

MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5",
          "opus": "claude-opus-5-5"}

#: The five briefs, word for word as in `BASELINE_BRIEFS.md`; `test_baseline_run`
#: pins that the two agree, because a brief edited in one place only would be a
#: different experiment from the one the owner signed off.
BRIEFS = {
    "vase": (
        "A flower vase about 200 mm tall that bulges out in the middle and "
        "narrows towards the neck, with 12 vertical ribs on the outside "
        "running most of its height. It must hold water. 3D printed in PLA."),
    "iphone16-case": (
        "A snap-on protective case for an iPhone 16 (not the Pro), 3D printed "
        "in TPU. It needs openings for the camera, the USB-C port and the "
        "speakers, and access to the side buttons, including the Camera "
        "Control."),
    "pi5-case": (
        "A two-part case for a Raspberry Pi 5: a base with the board on four "
        "standoffs for M2.5 screws, and a lid that screws or snaps on. "
        "Openings for every port on the board's edges, and ventilation over "
        "the processor. 3D printed in PLA."),
    "hinged-box": (
        "A small hinged box for earrings and jewellery, 80 mm long × 60 mm "
        "wide × 45 mm tall outside, with 2 mm walls and a pin hinge along the "
        "back edge. 3D printed in PETG."),
    "shelf-bracket": (
        "An L-shaped wall bracket for a shelf: a 120 mm vertical arm against "
        "the wall and a 150 mm horizontal arm under the shelf, 40 mm wide and "
        "5 mm thick, with a triangular gusset joining the two arms. Two "
        "countersunk holes for 4 mm wood screws in each arm. 3D printed in "
        "PETG."),
}

#: Removed from the child's environment: see the module docstring.
SCRUBBED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


class RunnerError(Exception):
    """A refusal before anything started, with the reason in words."""


# ── configuration ───────────────────────────────────────────────────────────

def endpoint() -> str:
    """The Fusion MCP's URL: the environment's, else Autodesk's documented one."""
    return os.environ.get("AI_CAD_FUSION_MCP_URL", "").strip() or DEFAULT_URL


def resolve_model(name: str) -> tuple[str, str]:
    """(alias, id) for `haiku` or `claude-haiku-5-5`; refuses anything else.

    A model name passed through unchecked would let a typo run a baseline on
    something nobody chose, and the row would say so only afterwards.
    """
    key = (name or "").strip().lower()
    if key in MODELS:
        return key, MODELS[key]
    for alias, model in MODELS.items():
        if key == model:
            return alias, model
    raise RunnerError(f"unknown model {name!r}: choose one of "
                      f"{', '.join(MODELS)} or {', '.join(MODELS.values())}")


def mcp_config(url: str) -> dict:
    """The `--mcp-config` file's content: the one server, over HTTP."""
    return {"mcpServers": {SERVER_NAME: {"type": "http", "url": url}}}


def system_prompt(step_path: Path | str) -> str:
    return SYSTEM_LINE.format(path=step_path)


def build_command(claude: str, model_id: str, config_path: Path,
                  system: str, max_turns: int = MAX_TURNS,
                  server_name: str = SERVER_NAME) -> list[str]:
    """The `claude -p` command line. The brief is NOT on it: it goes on stdin.

    Three of the options below take a list (`--mcp-config <configs...>`,
    `--allowedTools`, `--tools`), and a positional prompt after one of them is
    read as another element of it. Stdin is not.

    What is deliberately absent: `--effort` (the client's default, the same in
    every condition), `--bare` (it accepts only an API key), `--max-budget-usd`
    (a login has no dollar budget to spend).
    """
    return [
        claude, "-p",
        "--model", model_id,
        "--mcp-config", str(config_path), "--strict-mcp-config",
        # Only the Autodesk server's tools: no shell, no editor, no search,
        # so the model has Fusion and what it already knows, which is what a
        # user with this MCP and nothing else has.
        "--tools", "",
        "--allowedTools", f"mcp__{server_name}",
        "--permission-mode", "dontAsk",
        "--system-prompt", system,
        "--setting-sources", "project",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--output-format", "stream-json", "--verbose",
        # Accepted by the 2.1.241 parser but absent from `--help`; whether it
        # stops a run has not been seen. `run_claude` counts turns itself and
        # does not rely on it.
        "--max-turns", str(max_turns),
    ]


# ── the MCP probe ───────────────────────────────────────────────────────────

class ProbeError(RunnerError):
    pass


def _post(url: str, body: dict, session: str = "", timeout: float = 15.0):
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["Mcp-Session-Id"] = session
    request = urllib.request.Request(url, json.dumps(body).encode(), headers)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return (reply.headers.get("Mcp-Session-Id", ""),
                reply.headers.get("Content-Type", ""),
                reply.read().decode("utf-8", "replace"))


def _message(content_type: str, text: str) -> dict:
    """The JSON-RPC message in a reply, which Streamable HTTP sends either as
    plain JSON or as a server-sent event."""
    if "event-stream" in content_type:
        for line in text.splitlines():
            if line.startswith("data:") and line[5:].strip():
                return json.loads(line[5:].strip())
        raise ValueError("an event stream with no data line")
    return json.loads(text)


def probe(url: str, timeout: float = 15.0) -> dict:
    """Ask the server who it is and what it offers: `initialize`, then
    `tools/list`. Recorded in every run, because the tool list is discovered
    at connection time and can change between Fusion releases. Raises
    `ProbeError` with a reason a person can act on."""
    try:
        session, ctype, text = _post(url, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "athena-baseline-run",
                                      "version": "1"}}}, timeout=timeout)
        first = _message(ctype, text)
        if "error" in first:
            raise ProbeError(f"the server refused initialize: {first['error']}")
        result = first.get("result") or {}
        try:
            _post(url, {"jsonrpc": "2.0",
                        "method": "notifications/initialized"},
                  session, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code >= 400:     # a 202 is the answer; anything else is not
                raise
        _s, ctype, text = _post(url, {"jsonrpc": "2.0", "id": 2,
                                      "method": "tools/list"}, session, timeout)
        listed = _message(ctype, text)
        if "error" in listed:
            raise ProbeError(f"tools/list failed: {listed['error']}")
        tools = (listed.get("result") or {}).get("tools") or []
    except ProbeError:
        raise
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        raise ProbeError(
            f"the Fusion MCP did not answer at {url} ({exc}). Fusion must be "
            "running with Preferences > General > API > 'Fusion MCP Server "
            "(runs locally on this device)' checked, and a document open."
        ) from exc
    return {"url": url, "server_info": result.get("serverInfo") or {},
            "protocol": result.get("protocolVersion", ""),
            "tools": [t.get("name", "") for t in tools if isinstance(t, dict)],
            "tools_full": tools}


# ── running claude ──────────────────────────────────────────────────────────

@dataclass
class RunResult:
    """What a launch produced, as read from the stream."""
    stopped: str = ""               # "" | "turns" | "wall_clock"
    returncode: int | None = None
    turns: int = 0                  # distinct assistant messages seen
    elapsed: float = 0.0
    result: dict | None = None      # the `result` event, when one arrived
    usage: dict = field(default_factory=dict)
    tool_calls: dict = field(default_factory=dict)
    images: int = 0
    lines: int = 0
    bad_lines: int = 0
    stderr: str = ""


def _blocks(event: dict) -> list:
    content = (event.get("message") or {}).get("content")
    return content if isinstance(content, list) else []


def _save_images(blocks: list, folder: Path, start: int) -> int:
    """Write every image a tool returned; the count saved."""
    saved = 0
    for block in blocks:
        if not (isinstance(block, dict) and block.get("type") == "tool_result"):
            continue
        content = block.get("content")
        for part in content if isinstance(content, list) else []:
            source = part.get("source") if isinstance(part, dict) else None
            if not (isinstance(part, dict) and part.get("type") == "image"
                    and isinstance(source, dict)
                    and source.get("type") == "base64"):
                continue
            kind = str(source.get("media_type", "image/png"))
            ext = "jpg" if "jpeg" in kind else "png"
            try:
                data = base64.b64decode(source.get("data", ""), validate=False)
            except ValueError:
                continue
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{start + saved + 1:03d}.{ext}").write_bytes(data)
            saved += 1
    return saved


def _stop(proc: subprocess.Popen) -> None:
    """End the process and anything it started."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            proc.kill()
        proc.wait()


def run_claude(cmd: list[str], *, brief: str, cwd: Path, transcript: Path,
               renders: Path, env: dict, max_seconds: float = MAX_SECONDS,
               max_turns: int = MAX_TURNS, on_event=None) -> RunResult:
    """Launch, read the stream, enforce both caps. Never raises on the child.

    The turn cap is counted here, from the stream, as the distinct assistant
    messages, because the CLI's own `--max-turns` is not documented and its
    behaviour has not been observed. The wall-clock cap is the deadline of the
    read loop, so a child that prints nothing is still stopped.

    `on_event(event)` sees every parsed stream event; a non-empty string it
    returns stops the child and becomes `stopped` (`benchmark_launch.py` uses
    it to refuse a run whose client has a tool it must not have).
    """
    out = RunResult()
    stderr_path = transcript.with_name("stderr.txt")
    started = time.monotonic()
    with open(stderr_path, "w", encoding="utf-8") as err:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, start_new_session=True)
        feed = queue.Queue()

        def _read():
            for line in proc.stdout:
                feed.put(line)
            feed.put(None)

        threading.Thread(target=_read, daemon=True).start()
        try:
            proc.stdin.write(brief)
            proc.stdin.close()
        except OSError:
            pass                    # it exited first; the stream says why
        per_message: dict[str, dict] = {}
        seen_ids: list[str] = []
        with open(transcript, "w", encoding="utf-8") as sink:
            while True:
                left = max_seconds - (time.monotonic() - started)
                if left <= 0:
                    out.stopped = "wall_clock"
                    break
                try:
                    line = feed.get(timeout=min(left, 1.0))
                except queue.Empty:
                    continue
                if line is None:
                    break
                sink.write(line if line.endswith("\n") else line + "\n")
                sink.flush()
                out.lines += 1
                try:
                    event = json.loads(line)
                except ValueError:
                    out.bad_lines += 1
                    continue
                if not isinstance(event, dict):
                    out.bad_lines += 1
                    continue
                if on_event is not None:
                    verdict = on_event(event)
                    if verdict:
                        out.stopped = str(verdict)
                        break
                kind = event.get("type")
                if kind == "assistant":
                    message = event.get("message") or {}
                    mid = str(message.get("id") or f"anon-{len(seen_ids)}")
                    if mid not in per_message:
                        seen_ids.append(mid)
                    if isinstance(message.get("usage"), dict):
                        per_message[mid] = message["usage"]
                    else:
                        per_message.setdefault(mid, {})
                    for block in _blocks(event):
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            name = str(block.get("name", "?"))
                            out.tool_calls[name] = out.tool_calls.get(name, 0) + 1
                    out.turns = len(seen_ids)
                    if out.turns > max_turns:
                        out.stopped = "turns"
                        break
                elif kind == "user":
                    out.images += _save_images(_blocks(event), renders,
                                               out.images)
                elif kind == "result":
                    out.result = event
        if out.stopped:
            _stop(proc)
        else:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                _stop(proc)
        out.returncode = proc.returncode
    out.elapsed = time.monotonic() - started
    try:
        out.stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        out.stderr = ""
    summed: dict = {}
    for usage in per_message.values():
        for key, value in usage.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                summed[key] = summed.get(key, 0) + value
    reported = (out.result or {}).get("usage")
    out.usage = dict(reported) if isinstance(reported, dict) and reported else summed
    return out


# ── the ledger row ──────────────────────────────────────────────────────────

USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens",
              "cache_read_input_tokens")


def total_tokens(usage: dict) -> int:
    """Every token the model processed: input, output and both cache kinds.

    The pipeline's `tokens` is prompt plus completion with the whole context
    sent every call; a cached prefix is that context, so leaving the cache
    counts out would make condition A look cheaper than it is. The split is in
    `run.json`.
    """
    return int(sum(usage.get(k, 0) or 0 for k in USAGE_KEYS))


def ended_text(run: RunResult, has_step: bool) -> str:
    """The row's `ended`, in words that name what stopped it."""
    if run.stopped == "turns":
        return f"cap (turns: stopped after {run.turns})"
    if run.stopped == "wall_clock":
        return f"cap (wall clock: {run.elapsed / 60:.1f} min)"
    result = run.result
    if result is None:
        return f"failed (no result event; exit {run.returncode})"
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        return f"failed ({result.get('subtype') or 'error'})"
    return "completed" if has_step else "completed (no STEP exported)"


def config_for(model_id: str) -> dict:
    """The row's `config`, with the keys `ledger.config_now` writes, so the
    grouped table can set condition A beside K and the pipeline."""
    return {"provider": "claude-code", "model": model_id,
            "code_model": model_id, "review_model": model_id,
            "vision_model": model_id, "no_think": "0", "cad": "fusion",
            "condition": "A"}


def build_row(*, name: str, brief_id: str, brief: str, model_id: str,
              run: RunResult, has_step: bool) -> ledger.Row:
    reported = run.result or {}
    seconds = (reported.get("duration_ms") / 1000.0
               if run.stopped == "" and isinstance(reported.get("duration_ms"),
                                                   (int, float))
               else run.elapsed)
    turns = (reported.get("num_turns")
             if run.stopped == "" and isinstance(reported.get("num_turns"), int)
             else run.turns)
    return ledger.Row(
        run=name, at=datetime.now().isoformat(timespec="seconds"),
        brief=f"{brief_id}: {brief}"[:ledger.MAX_BRIEF_CHARS],
        ended=ended_text(run, has_step),
        scripts=sum(run.tool_calls.values()), calls=int(turns or 0),
        seconds=round(float(seconds), 1), tokens=total_tokens(run.usage),
        commit=ledger.commit_now(), config=config_for(model_id))


# ── one run ─────────────────────────────────────────────────────────────────

def run_name(brief_id: str, alias: str, number: int, now: datetime) -> str:
    return f"A-{brief_id}-{alias}-r{number}-{now:%Y%m%d_%H%M%S}"


def claude_version(claude: str) -> str:
    try:
        done = subprocess.run([claude, "--version"], capture_output=True,
                              text=True, timeout=20)
        return done.stdout.strip() or done.stderr.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def scoring_hint(brief_id: str, step: Path | None, folder: Path) -> str:
    if step is None:
        return (f"No STEP file was exported. Export it by hand from Fusion to "
                f"{folder / 'operator_export.step'} (the recorded fallback), "
                f"then score that.")
    return (f"Score it:  python3 -m benchmark.scorer "
            f"benchmark/sheets/{brief_id}.json {step}\n"
            f"(an item marked blocked in the sheet is reported N/M until the "
            f"owner decides it, BASELINE_BRIEFS.md section 12.3; the blind "
            f"visual items use {folder / 'renders'} and a render of the STEP)")


def execute(brief_id: str, model: str, number: int, *, log_dir: Path,
            claude: str = "claude", url: str | None = None,
            do_probe: bool = True, dry_run: bool = False,
            max_seconds: float = MAX_SECONDS, max_turns: int = MAX_TURNS,
            now: datetime | None = None, out=print) -> int:
    """Run one brief. Returns the process exit status: 0 when a row was written
    for a run that ended on its own or at a cap (a failed run is still data),
    2 when nothing could start."""
    if brief_id not in BRIEFS:
        raise RunnerError(f"unknown brief {brief_id!r}: choose one of "
                          f"{', '.join(BRIEFS)}")
    if number < 1:
        raise RunnerError("the run number starts at 1")
    alias, model_id = resolve_model(model)
    url = url or endpoint()
    now = now or datetime.now()
    name = run_name(brief_id, alias, number, now)
    folder = Path(log_dir) / "baseline" / name
    step_path = folder / "part.step"
    system = system_prompt(step_path)
    config_path = folder / "mcp.json"
    cmd = build_command(claude, model_id, config_path, system, max_turns)

    if dry_run:
        out(f"run folder : {folder}")
        out(f"endpoint   : {url}")
        out(f"system     : {system}")
        out(f"command    : {' '.join(_quote(a) for a in cmd)}")
        out(f"stdin      : {BRIEFS[brief_id]}")
        out(f"caps       : {max_turns} turns, {max_seconds / 60:.0f} minutes")
        return 0
    exe = shutil.which(claude) if os.sep not in claude else claude
    if not exe or not os.access(exe, os.X_OK):
        raise RunnerError(f"{claude!r} is not installed or not on PATH")
    found = None
    if do_probe:
        found = probe(url)
    if folder.exists():
        raise RunnerError(f"{folder} already exists")
    folder.mkdir(parents=True)
    config_path.write_text(json.dumps(mcp_config(url), indent=2))
    if found is not None:
        (folder / "mcp_tools.json").write_text(json.dumps(found, indent=2))
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV}

    out(f"{name}: launching {model_id} on {url}")
    run = run_claude(cmd, brief=BRIEFS[brief_id], cwd=folder,
                     transcript=folder / "transcript.jsonl",
                     renders=folder / "renders", env=env,
                     max_seconds=max_seconds, max_turns=max_turns)
    step = step_path if step_path.is_file() and step_path.stat().st_size else None
    operator = folder / "operator_export.step"
    row = build_row(name=name, brief_id=brief_id, brief=BRIEFS[brief_id],
                    model_id=model_id, run=run, has_step=step is not None)
    written = ledger.record(row, Path(log_dir))
    (folder / "run.json").write_text(json.dumps({
        "run": name, "condition": "A", "brief_id": brief_id,
        "brief": BRIEFS[brief_id], "model": model_id, "run_number": number,
        "system_prompt": system, "command": cmd, "endpoint": url,
        "claude_version": claude_version(exe),
        "mcp": ({k: v for k, v in found.items() if k != "tools_full"}
                if found else None),
        "caps": {"max_turns": max_turns, "max_seconds": max_seconds},
        "stopped": run.stopped, "returncode": run.returncode,
        "turns_counted": run.turns, "elapsed_seconds": round(run.elapsed, 1),
        "result": run.result, "usage": run.usage,
        "tool_calls": run.tool_calls, "renders_saved": run.images,
        "stream_lines": run.lines, "unparsed_lines": run.bad_lines,
        "step": str(step) if step else None,
        "operator_export_present": operator.is_file(),
        "ledger_row": json.loads(row.to_json()), "ledger_written": written,
    }, indent=2, default=str))
    out(f"ended      : {row.ended}")
    out(f"turns      : {row.calls}    tool calls: {row.scripts}    "
        f"tokens: {row.tokens}    time: {row.seconds:.0f} s")
    out(f"ledger     : {'row appended' if written else 'NOT written'}")
    out(f"run folder : {folder}")
    out(scoring_hint(brief_id, step, folder))
    return 0


def _quote(arg: str) -> str:
    return arg if re.fullmatch(r"[\w./:=@+-]+", arg) else json.dumps(arg)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one baseline brief through condition A.")
    parser.add_argument("brief", help=" | ".join(BRIEFS))
    parser.add_argument("model", help=" | ".join(MODELS))
    parser.add_argument("run", type=int, help="the repeat number, from 1")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be launched; touch nothing")
    parser.add_argument("--log-dir", default=None,
                        help="where run folders and the ledger go "
                             "(default: the project's log directory)")
    parser.add_argument("--claude", default="claude",
                        help="the claude executable (default: on PATH)")
    parser.add_argument("--endpoint", default=None,
                        help="the Fusion MCP URL (default: "
                             "AI_CAD_FUSION_MCP_URL, else Autodesk's "
                             f"documented {DEFAULT_URL})")
    parser.add_argument("--no-probe", action="store_true",
                        help="do not ask the server for its tool list first")
    parser.add_argument("--max-seconds", type=float, default=MAX_SECONDS)
    parser.add_argument("--max-turns", type=int, default=MAX_TURNS)
    args = parser.parse_args(argv)
    if args.log_dir is None:
        import llm
        args.log_dir = str(llm.LOG_DIR)
    try:
        return execute(args.brief, args.model, args.run,
                       log_dir=Path(args.log_dir), claude=args.claude,
                       url=args.endpoint, do_probe=not args.no_probe,
                       dry_run=args.dry_run, max_seconds=args.max_seconds,
                       max_turns=args.max_turns)
    except RunnerError as exc:
        print(f"baseline_run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
