"""Launch ONE benchmark run: Claude Code, headless, with Intuition CAD's tools and
nothing else (condition `B-mcp`).

    from benchmark_launch import launch
    result = launch(brief_text, "sonnet", "/somewhere/outside/any/project/run-001")

A benchmark that scores finished parts is a fair experiment only if the agent
cannot do anything but build the part with the tools under test. A model with a
shell can read `benchmark/sheets/*.json` and the scorer and pass its own test,
or skip these tools and write CadQuery. So this launches `claude -p` with

  * `--tools ""` (no built-in tool: no Bash, Read, Write, Edit, WebFetch...),
  * `--allowedTools mcp__athena` and `--strict-mcp-config` (this server only),
  * `--permission-mode dontAsk` (nothing it is not allowed to do can be asked),
  * `--system-prompt` (one generic line, in place of Claude Code's default),
  * `--setting-sources project`, `--disable-slash-commands`,
    `--no-session-persistence`, a working folder with nothing in it,
  * the server started WITHOUT `--dev`, so the agent has none of the research
    tools (`briefs`, `score`, `runs` ... would hand it the sheets' items).

and it REFUSES the run, before a turn is spent, if the stream's `init` event
lists any tool that is not this server's, or this server is not connected. The
check reads what Claude Code actually offered the model, not what the command
line asked for, because a flag that stopped working would otherwise pass in
silence.

WHAT THE CONDITION IS, since it is part of the result. Claude Code's own
harness stays: `--system-prompt` replaces the default prompt text, but the
tool schemas, the MCP server's `instructions` (Intuition CAD's one-agent prompt,
the same text the in-app agent is given), the turn handling, context
management and the model's own behaviour under Claude Code are Claude Code's.
So this is "Claude Code + Intuition CAD's tools", not a bare model and not the
in-app agent (condition `B`). The runner's one system line also differs from
condition A's: there is no export tool here, the part is read from the run
folder by the runner afterwards.

WHAT IT WRITES, all under *run_dir* (the join key, also on the ledger row):

    mcp.json            the config it launched with
    transcript.jsonl    the client's whole stream
    claude_run.json     the model Claude Code reported using (`model_seen`),
                        the model asked for, turns, tokens, stop reason,
                        elapsed time, tool-call counts, whether it was refused
    part.step, state.json, joints.json, run_output.json
                        written by the SERVER when the run ends (`--run-dir`)
    workspace/          the server's own kernel settings, logs and ledger
                        (the row: workspace/run/self_correction_logs/runs.jsonl)
    stderr.txt, renders/

The ledger row is written by the server, which cannot know what the client
used (the stream exists after the server is gone), so it carries condition
`B-mcp`, the REQUESTED model and `run_dir`; `claude_run.json` has the rest.

NO API KEY. The child runs on the owner's Claude login; `ANTHROPIC_API_KEY` and
`ANTHROPIC_AUTH_TOKEN` are removed from its environment (a key would make it
bill the API without saying so). It must be started where `claude` is logged in:
from inside the desktop app a nested run failed with "OAuth session expired".
`tests/test_benchmark_launch.py` drives all of this with a fake `claude`.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import baseline_run
from baseline_run import RunnerError

ROOT = Path(__file__).resolve().parent

SERVER_NAME = "athena"
TOOL_PREFIX = f"mcp__{SERVER_NAME}__"

#: The one line the agent is given in place of Claude Code's default prompt.
#: Everything else it knows about the tools is the server's own `instructions`.
SYSTEM_LINE = ("You design parts with the tools of a CAD kernel. Units are "
               "millimetres. Build the part the user describes with the "
               "tools, and call `done` when it is finished.")

#: Files that make Claude Code read project context from a folder or any parent
#: of it (`--setting-sources project`). A run folder under one of these would
#: carry that context into the experiment.
CONTEXT_MARKERS = ("CLAUDE.md", "CLAUDE.local.md", ".claude", ".mcp.json")


@dataclass
class Launch:
    run_dir: Path
    refused: str = ""             # why the run was refused or stopped by the check
    stopped: str = ""             # "", "turns", "wall_clock" or "refused: ..."
    returncode: int | None = None
    model_seen: str = ""          # what Claude Code reported at init
    tools_seen: list = field(default_factory=list)
    turns: int = 0
    elapsed: float = 0.0
    usage: dict = field(default_factory=dict)
    record: dict = field(default_factory=dict)   # what claude_run.json holds


def ancestor_context(folder: Path) -> list[Path]:
    """Context files in *folder* or any parent: what would leak into the run."""
    found = []
    for parent in [folder.resolve(), *folder.resolve().parents]:
        for name in CONTEXT_MARKERS:
            if (parent / name).exists():
                found.append(parent / name)
    return found


def mcp_config(run_dir: Path, *, model_id: str, python: str | None = None,
               extra_env: dict | None = None) -> dict:
    """The `--mcp-config` content: this server, in its own workspace, writing
    its output to *run_dir*, and WITHOUT `--dev`. *extra_env* is for a
    research runner (`ATHENA_ARM`, `ATHENA_SCRIPT_SANDBOX`, CAD_RESEARCH.md)."""
    env = {"AI_CAD_CONDITION": "B-mcp", "ATHENA_CLIENT_MODEL": model_id}
    env.update(extra_env or {})
    return {"mcpServers": {SERVER_NAME: {
        "command": python or sys.executable,
        "args": [str(ROOT / "athena_mcp.py"), "serve",
                 "--workspace", str(run_dir / "workspace"),
                 "--run-dir", str(run_dir)],
        "env": env}}}


def check_event(event: dict, seen: dict) -> str:
    """The run's gatekeeper: a non-empty string stops it.

    `init` must show only this server's tools and this server connected; any
    later tool call must be one of them as well (a belt for the braces).
    """
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        tools = [str(t) for t in event.get("tools") or []]
        seen["tools"] = tools
        seen["model"] = str(event.get("model") or "")
        servers = {str(s.get("name")): str(s.get("status"))
                   for s in event.get("mcp_servers") or [] if isinstance(s, dict)}
        outside = [t for t in tools if not t.startswith(TOOL_PREFIX)]
        if outside:
            return ("refused: the client offers tools that are not Intuition "
                    f"CAD's: {', '.join(outside[:8])}")
        if servers.get(SERVER_NAME) != "connected":
            return (f"refused: the {SERVER_NAME} server is "
                    f"{servers.get(SERVER_NAME, 'absent')}, not connected")
        if not tools:
            return "refused: the client offers no tools at all"
    elif kind == "assistant":
        for block in (event.get("message") or {}).get("content") or []:
            if (isinstance(block, dict) and block.get("type") == "tool_use"
                    and not str(block.get("name", "")).startswith(TOOL_PREFIX)):
                name = str(block.get("name", ""))
                # A call to a tool the client OFFERED and is not ours stops
                # the run. A name that was never offered (a model writing
                # `execute` for `mcp__x__execute`) runs nothing: the client
                # answers "no such tool". It is counted, not fatal; a pilot
                # run was killed on its first turn for exactly that.
                if name in seen.get("tools", []):
                    return f"refused: a tool call outside the server: {name}"
                seen["phantom_calls"] = seen.get("phantom_calls", 0) + 1
    return ""


def launch(brief: str, model: str, run_dir: str | Path, *,
           max_turns: int = baseline_run.MAX_TURNS,
           max_seconds: float = baseline_run.MAX_SECONDS,
           claude: str | None = None, python: str | None = None,
           extra_env: dict | None = None, system: str | None = None) -> Launch:
    """Run one brief. Raises `RunnerError` before anything starts if it cannot
    be a fair run; afterwards it never raises on the child (the outcome is in
    the returned `Launch` and `claude_run.json`)."""
    if not (brief or "").strip():
        raise RunnerError("the brief is empty")
    alias, model_id = baseline_run.resolve_model(model)
    folder = Path(run_dir).expanduser().resolve()
    if folder.exists() and any(folder.iterdir()):
        raise RunnerError(f"{folder} is not empty: a run folder is never reused "
                          "(it would mix two runs' parts and records)")
    leaks = ancestor_context(folder)
    if leaks:
        raise RunnerError(
            "the run folder sits under project context Claude Code would read "
            f"({', '.join(str(p) for p in leaks[:3])}): put it somewhere with "
            "none, e.g. ~/athena-bench/run-001")
    claude = claude or shutil.which("claude")
    if not claude:
        raise RunnerError("`claude` is not on PATH")
    folder.mkdir(parents=True, exist_ok=True)
    cwd = folder / "cwd"
    cwd.mkdir()
    config_path = folder / "mcp.json"
    config_path.write_text(json.dumps(mcp_config(folder, model_id=model_id, python=python,
                                                 extra_env=extra_env),
                                      indent=2) + "\n", encoding="utf-8")
    # Claude Code cuts an MCP server's `instructions` at about 2,000
    # characters (seen 2026-11-26: the model quoted "… [truncated]" in the
    # middle of the acceptance paragraph), so a runner that needs the whole
    # prompt to arrive passes it here, as the system prompt.
    system = system or SYSTEM_LINE
    command = baseline_run.build_command(claude, model_id, config_path, system,
                                         max_turns, server_name=SERVER_NAME)
    env = {k: v for k, v in os.environ.items() if k not in baseline_run.SCRUBBED_ENV}
    seen: dict = {}
    started = datetime.now().isoformat(timespec="seconds")

    def gate(event):
        return check_event(event, seen)

    run = baseline_run.run_claude(
        command, brief=brief, cwd=cwd, transcript=folder / "transcript.jsonl",
        renders=folder / "renders", env=env, max_seconds=max_seconds,
        max_turns=max_turns, on_event=gate)
    reported = run.result or {}
    refused = run.stopped if run.stopped.startswith("refused") else ""
    record = {
        "schema": 1, "run_dir": str(folder), "started": started,
        "route": "B-mcp", "requested_model": model_id, "alias": alias,
        "model_seen": seen.get("model", ""),
        "claude_version": baseline_run.claude_version(claude),
        "brief": brief, "system_line": system,
        "tools_seen": seen.get("tools", []),
        "refused": refused, "stopped": run.stopped,
        "returncode": run.returncode, "turns": run.turns,
        "num_turns_reported": reported.get("num_turns"),
        "elapsed_s": round(run.elapsed, 1),
        "duration_ms_reported": reported.get("duration_ms"),
        "usage": run.usage, "tokens_total": baseline_run.total_tokens(run.usage),
        "total_cost_usd_reported": reported.get("total_cost_usd"),
        "is_error": reported.get("is_error"), "subtype": reported.get("subtype"),
        "result_text": str(reported.get("result") or "")[:2000],
        "tool_calls": run.tool_calls,
        "phantom_calls": seen.get("phantom_calls", 0),
        "max_turns": max_turns, "max_seconds": max_seconds,
    }
    (folder / "claude_run.json").write_text(json.dumps(record, indent=2, default=str) + "\n",
                                            encoding="utf-8")
    return Launch(run_dir=folder, refused=refused, stopped=run.stopped,
                  returncode=run.returncode, model_seen=record["model_seen"],
                  tools_seen=record["tools_seen"], turns=run.turns,
                  elapsed=run.elapsed, usage=run.usage, record=record)


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("brief", help="a held brief's name (vase...) or the request text")
    parser.add_argument("model", help="haiku | sonnet | opus")
    parser.add_argument("run_dir")
    parser.add_argument("--max-turns", type=int, default=baseline_run.MAX_TURNS)
    parser.add_argument("--max-seconds", type=float, default=baseline_run.MAX_SECONDS)
    args = parser.parse_args(argv)
    text = baseline_run.BRIEFS.get(args.brief, args.brief)
    try:
        result = launch(text, args.model, args.run_dir, max_turns=args.max_turns,
                        max_seconds=args.max_seconds)
    except RunnerError as exc:
        print(f"refused: {exc}")
        return 2
    print(f"{result.run_dir}: stopped={result.stopped or 'ended'} turns={result.turns} "
          f"model={result.model_seen or '?'} exit={result.returncode}")
    if result.refused:
        print(result.refused)
        return 3
    return 0 if result.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
