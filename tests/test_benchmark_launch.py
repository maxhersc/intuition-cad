"""`benchmark_launch.launch`: one fair run of Claude Code on Intuition CAD's tools.

The experiment is fair only if the agent can do nothing but build the part with
the tools under test. A model with a shell reads the scoring sheets or writes
CadQuery, and a flag that quietly stops working would let it, so this drives the
launcher with a FAKE `claude` that records how it was called and emits whatever
stream a test asks for, and pins: the command (every restricting flag), the
config (this server, its own workspace, NO `--dev`, the run folder), the
environment (no API key), the refusal (a tool that is not Intuition CAD's, a server
that is not connected, a later call outside it — each stops the child before it
spends a turn), what is recorded for the runner, and the folders it will not use
(not empty; under project context). No model, no kernel, no login.
"""
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

if os.name == "nt":
    print("SKIP  the stand-in `claude` here is a script Windows cannot start as a program")
    raise SystemExit(0)

import baseline_run
import benchmark_launch as bl

TMP = Path(tempfile.mkdtemp(prefix="athena-launch-test-"))
FAKE = TMP / "bin" / "claude"
FAKE.parent.mkdir()
FAKE.write_text(f'''#!{sys.executable}
import json, os, sys, time
if "--version" in sys.argv:
    print("fake-claude 0.0"); raise SystemExit(0)
mode = os.environ.get("FAKE_MODE", "good")
brief = sys.stdin.read()
json.dump({{"argv": sys.argv[1:], "brief": brief, "cwd": os.getcwd(),
           "key_present": "ANTHROPIC_API_KEY" in os.environ or "ANTHROPIC_AUTH_TOKEN" in os.environ}},
          open("argv.json", "w"))
def emit(o):
    print(json.dumps(o), flush=True)
mine = ["mcp__athena__state", "mcp__athena__done", "mcp__athena__extrude_rectangle"]
tools = mine + (["Bash", "Read"] if mode == "bash" else [])
status = "failed" if mode == "disconnected" else "connected"
emit({{"type": "system", "subtype": "init", "model": "claude-fake-9", "tools": tools,
      "mcp_servers": [{{"name": "athena", "status": status}}]}})
if mode in ("bash", "disconnected"):
    time.sleep(30)          # a refused run must not wait for this
if mode == "later_bash":
    emit({{"type": "assistant", "message": {{"id": "m1", "usage": {{"input_tokens": 1, "output_tokens": 1}},
         "content": [{{"type": "tool_use", "id": "t", "name": "Bash", "input": {{}}}}]}}}})
    time.sleep(1)
for i, name in enumerate(["mcp__athena__state", "mcp__athena__done"]):
    emit({{"type": "assistant", "message": {{"id": f"m{{i}}", "usage": {{"input_tokens": 100, "output_tokens": 10,
         "cache_read_input_tokens": 50}}, "content": [{{"type": "tool_use", "id": f"t{{i}}", "name": name, "input": {{}}}}]}}}})
emit({{"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "duration_ms": 1234,
      "total_cost_usd": 0.5, "result": "built it",
      "usage": {{"input_tokens": 200, "output_tokens": 20, "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 0}}}})
''')
FAKE.chmod(FAKE.stat().st_mode | stat.S_IEXEC)


def go(name, mode="good", **kw):
    os.environ["FAKE_MODE"] = mode
    return bl.launch("a plate with four holes", "sonnet", TMP / "runs" / name,
                     claude=str(FAKE), **kw)


section("the command that restricts the agent to Intuition CAD's tools")
os.environ["ANTHROPIC_API_KEY"] = "sk-test"
res = go("good")
called = json.loads((res.run_dir / "cwd" / "argv.json").read_text())
argv = called["argv"]


def after(flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


check("no built-in tool: --tools is the empty string", after("--tools") == "", argv)
check("only this server's tools are allowed", after("--allowedTools") == "mcp__athena", argv)
check("only this server's config is read", "--strict-mcp-config" in argv)
check("nothing can be asked for: dontAsk", after("--permission-mode") == "dontAsk")
check("Claude Code's default prompt is replaced by the one line",
      after("--system-prompt") == bl.SYSTEM_LINE)
check("no skills, no session kept, project settings only",
      "--disable-slash-commands" in argv and "--no-session-persistence" in argv
      and after("--setting-sources") == "project")
check("the model is the id that was asked for", after("--model") == "claude-sonnet-5-5", after("--model"))
check("the brief goes on stdin, not on the command line",
      called["brief"] == "a plate with four holes" and "a plate with four holes" not in argv)
check("the API key is removed from the child's environment (it runs on the login)",
      called["key_present"] is False)
check("it runs in an empty folder of its own", Path(called["cwd"]).resolve() == (res.run_dir / "cwd").resolve())

section("the server it is given")
config = json.loads((res.run_dir / "mcp.json").read_text())["mcpServers"]["athena"]
check("one server, started by the same Python", list(json.loads((res.run_dir / "mcp.json").read_text())["mcpServers"]) == ["athena"]
      and config["command"] == sys.executable)
check("WITHOUT --dev: none of the research tools that would show the sheets",
      "--dev" not in config["args"] and "serve" in config["args"], config["args"])
check("in its own workspace, writing its output to the run folder",
      config["args"][config["args"].index("--workspace") + 1] == str(res.run_dir / "workspace")
      and config["args"][config["args"].index("--run-dir") + 1] == str(res.run_dir))
check("the route and the requested model reach the ledger row",
      config["env"] == {"AI_CAD_CONDITION": "B-mcp", "ATHENA_CLIENT_MODEL": "claude-sonnet-5-5"}, config["env"])

section("what is recorded for the runner")
rec = json.loads((res.run_dir / "claude_run.json").read_text())
check("the model Claude Code reported is kept apart from the one asked for",
      rec["model_seen"] == "claude-fake-9" and rec["requested_model"] == "claude-sonnet-5-5", rec)
check("route, turns and tokens (input + output + cache) from the stream",
      rec["route"] == "B-mcp" and rec["turns"] == 2 and rec["num_turns_reported"] == 2
      and rec["tokens_total"] == 320, rec)
check("stop reason, cost as reported, the result and the tools it was given",
      rec["stopped"] == "" and rec["refused"] == "" and rec["total_cost_usd_reported"] == 0.5
      and rec["result_text"] == "built it" and len(rec["tools_seen"]) == 3, rec)
check("the stream is kept whole", (res.run_dir / "transcript.jsonl").read_text().count("\n") == 4)
check("the fake client's version is recorded", rec["claude_version"] == "fake-claude 0.0")

section("a run whose client has a tool it must not have is REFUSED before a turn")
started = time.monotonic()
bad = go("bash", "bash")
check("init listing Bash and Read refuses the run and names them",
      bad.refused.startswith("refused") and "Bash" in bad.refused and "Read" in bad.refused, bad.refused)
check("  ...and stops the child at once (the fake sleeps 30 s)", time.monotonic() - started < 20)
check("  ...recorded in claude_run.json", json.loads((bad.run_dir / "claude_run.json").read_text())["refused"] == bad.refused)
gone = go("disconnected", "disconnected")
check("a server that did not connect is refused, not run with no tools",
      "not connected" in gone.refused and "failed" in gone.refused, gone.refused)
late = go("late", "later_bash")
check("a later call to a tool the client never offered is not fatal (it runs nothing)",
      not late.refused, late.refused)
check("  ...it is counted as a phantom call in claude_run.json",
      json.loads((late.run_dir / "claude_run.json").read_text()).get("phantom_calls") == 1)
seen = {"tools": ["mcp__athena__state", "Bash"]}
check("a later call to a tool that WAS offered and is not ours stops the run",
      "outside the server" in bl.check_event(
          {"type": "assistant", "message": {"content": [
              {"type": "tool_use", "name": "Bash", "input": {}}]}}, seen))
check("the event gate on its own: no tools at all is refused",
      bl.check_event({"type": "system", "subtype": "init", "tools": [],
                      "mcp_servers": [{"name": "athena", "status": "connected"}]}, {}).startswith("refused"))
check("  ...and a clean init passes",
      bl.check_event({"type": "system", "subtype": "init", "tools": ["mcp__athena__state"],
                      "mcp_servers": [{"name": "athena", "status": "connected"}]}, {}) == "")

section("folders and inputs it will not run with")


def refuses(label, *args, expect, **kw):
    try:
        bl.launch(*args, claude=str(FAKE), **kw)
        check(label, False, "no refusal")
    except baseline_run.RunnerError as exc:
        check(label, expect in str(exc), str(exc))


used = TMP / "runs" / "used"
used.mkdir(parents=True)
(used / "old.txt").write_text("x")
refuses("a folder that already holds something is never reused", "b", "sonnet", used, expect="not empty")
tainted = TMP / "project"
tainted.mkdir()
(tainted / "CLAUDE.md").write_text("instructions that would reach the agent")
refuses("a folder under a CLAUDE.md is refused (it would be read)", "b", "sonnet",
        tainted / "run", expect="project context")
refuses("a typo in the model is refused", "b", "sonet", TMP / "runs" / "typo", expect="unknown model")
refuses("an empty brief is refused", "  ", "sonnet", TMP / "runs" / "empty", expect="empty")
os.environ["PATH"] = str(TMP / "nowhere")
try:
    bl.launch("b", "sonnet", TMP / "runs" / "noclaude")
    check("without `claude` on PATH it says so", False)
except baseline_run.RunnerError as exc:
    check("without `claude` on PATH it says so", "not on PATH" in str(exc), str(exc))

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=30))
