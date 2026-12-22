"""`baseline_run.py`: the runner for condition A (MAX-38), with a fake `claude`.

NOTHING HERE HAS TOUCHED A LIVE FUSION OR A REAL `claude -p`. The owner has not
yet enabled Autodesk's MCP, and the nested `claude` in the session that wrote
this had an expired sign-in. So the stream the fake prints is written from the
documented `stream-json` shape (an `assistant` event per content block, with
`message.id` and `message.usage`; a `user` event carrying `tool_result`s; one
final `result` event with `usage`, `num_turns`, `duration_ms`), and the first
real run may show it differs. What these checks cover is everything the runner
does around that stream: argument handling, the config it writes, the command
it builds, the environment it hands the child, the caps, the ledger row, the
run folder, and the MCP probe against a fake server.

Each check was broken on purpose (the mutation is named beside it) and seen to
fail; a runner whose caps cannot fail is the one that lets a run go on for
six hours.
"""

import json
import os
import socket
import stat
import sys
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from _harness import ROOT, check, report, section

if os.name == "nt":
    print("SKIP  the stand-in `claude` here is a script Windows cannot start as a program")
    raise SystemExit(0)

import baseline_run as br
import ledger

TMP = Path(tempfile.mkdtemp(prefix="baseline-run-test-"))

# ── a fake `claude` ─────────────────────────────────────────────────────────

FAKE = r'''#!{python}
import json, os, re, sys, time
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.241 (Claude Code)")
    sys.exit(0)
brief = sys.stdin.read()
rec = {{"argv": args, "stdin": brief, "cwd": os.getcwd(),
        "keys": [k for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
                 if k in os.environ]}}
open(os.environ["FAKE_RECORD"], "w").write(json.dumps(rec))
mode = os.environ.get("FAKE_MODE", "ok")
system = args[args.index("--system-prompt") + 1]
step = re.search(r"to (\S+)\.$", system).group(1)
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def emit(o):
    print(json.dumps(o), flush=True)


def assistant(mid, blocks, usage=None):
    emit({{"type": "assistant", "message": {{"id": mid, "role": "assistant",
          "content": blocks, "usage": usage or {{"input_tokens": 1,
          "output_tokens": 1}}}}}})


emit({{"type": "system", "subtype": "init", "model": args[args.index("--model") + 1]}})
if mode == "many":
    for i in range(200):
        assistant(f"msg_{{i}}", [{{"type": "text", "text": "x"}}])
    time.sleep(60)
elif mode == "hang":
    time.sleep(60)
elif mode == "noresult":
    assistant("msg_a", [{{"type": "text", "text": "x"}}])
    sys.exit(1)
else:
    if mode == "badline":
        print("this is not json", flush=True)
    assistant("msg_1", [{{"type": "text", "text": "plan"}}], {{"input_tokens": 100,
              "output_tokens": 20, "cache_creation_input_tokens": 5,
              "cache_read_input_tokens": 500}})
    assistant("msg_1", [{{"type": "tool_use", "id": "t1",
              "name": "mcp__autodesk-fusion__execute", "input": {{}}}}],
              {{"input_tokens": 100, "output_tokens": 20,
               "cache_creation_input_tokens": 5, "cache_read_input_tokens": 500}})
    emit({{"type": "user", "message": {{"role": "user", "content": [
        {{"type": "tool_result", "tool_use_id": "t1", "content": [
            {{"type": "text", "text": "ok"}},
            {{"type": "image", "source": {{"type": "base64",
              "media_type": "image/png", "data": PNG}}}}]}}]}}}})
    assistant("msg_2", [{{"type": "tool_use", "id": "t2",
              "name": "mcp__autodesk-fusion__export", "input": {{}}}}],
              {{"input_tokens": 20, "output_tokens": 40,
               "cache_creation_input_tokens": 5, "cache_read_input_tokens": 500}})
    if mode != "nostep":
        open(step, "w").write("ISO-10303-21;\nEND-ISO-10303-21;\n")
    sub = "error_during_execution" if mode == "error" else "success"
    emit({{"type": "result", "subtype": sub, "is_error": mode == "error",
          "duration_ms": 4200, "duration_api_ms": 3900, "num_turns": 2,
          "result": "done", "session_id": "s1", "total_cost_usd": 0.12,
          "usage": {{"input_tokens": 120, "output_tokens": 60,
                    "cache_creation_input_tokens": 10,
                    "cache_read_input_tokens": 1000}}}})
'''


def make_fake() -> str:
    path = TMP / "fake_claude"
    path.write_text(FAKE.format(python=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


FAKE_CLAUDE = make_fake()
RECORD = TMP / "record.json"
os.environ["FAKE_RECORD"] = str(RECORD)


def go(brief="pi5-case", model="sonnet", number=1, mode="ok", **kw):
    """One run against the fake; (status, lines, log_dir, folder)."""
    os.environ["FAKE_MODE"] = mode
    log_dir = Path(tempfile.mkdtemp(dir=TMP))
    lines: list[str] = []
    kw.setdefault("do_probe", False)
    status = br.execute(brief, model, number, log_dir=log_dir,
                        claude=FAKE_CLAUDE, out=lines.append,
                        now=datetime(2026, 11, 2, 9, 30, 0), **kw)
    folders = list((log_dir / "baseline").glob("*"))
    return status, lines, log_dir, (folders[0] if folders else None)


# ═════════════════════════════════════════════════════════════════════════════
section("the briefs are the ones in BASELINE_BRIEFS.md, word for word")

NOTE = (ROOT / "docs" / "design" / "BASELINE_BRIEFS.md").read_text()


def quoted_blocks(text: str) -> list[str]:
    """Every `> ...` block, its lines joined with single spaces."""
    blocks, current = [], []
    for line in text.splitlines():
        if line.startswith(">"):
            current.append(line[1:].strip())
        elif current:
            blocks.append(" ".join(current))
            current = []
    if current:
        blocks.append(" ".join(current))
    return blocks


BLOCKS = quoted_blocks(NOTE)
check("the note carries five quoted briefs", len(BLOCKS) >= 5, len(BLOCKS))
check("there are five briefs in the runner", len(br.BRIEFS) == 5)
for brief_id, text in br.BRIEFS.items():
    # mutation: change one word of a brief in baseline_run.py
    check(f"{brief_id}: the runner's text is in the note", text in BLOCKS,
          text[:60])

# ═════════════════════════════════════════════════════════════════════════════
section("arguments")

check("an alias resolves", br.resolve_model("sonnet")
      == ("sonnet", "claude-sonnet-5-5"))
check("an id resolves", br.resolve_model("claude-haiku-5-5")
      == ("haiku", "claude-haiku-5-5"))
check("case does not matter", br.resolve_model("OPUS")[1] == "claude-opus-5-5")


def refuses(call) -> str:
    try:
        call()
    except br.RunnerError as exc:
        return str(exc)
    return ""


check("an unknown model is refused, not passed through",
      "unknown model" in refuses(lambda: br.resolve_model("gpt-5")))
check("the other ids are not accepted by prefix",
      bool(refuses(lambda: br.resolve_model("claude-sonnet"))))
check("an unknown brief is refused",
      "unknown brief" in refuses(lambda: go("teapot")))
check("run 0 is refused", "starts at 1" in refuses(lambda: go(number=0)))
check("a claude that is not there is refused",
      "not installed" in refuses(lambda: br.execute(
          "vase", "haiku", 1, log_dir=TMP / "x", claude="/nonexistent/claude",
          do_probe=False)))
check("main returns 2, not a traceback, on a refusal",
      br.main(["teapot", "haiku", "1", "--log-dir", str(TMP / "m")]) == 2)
check("main --dry-run returns 0 and creates nothing",
      br.main(["vase", "haiku", "1", "--dry-run", "--log-dir",
               str(TMP / "dry")]) == 0 and not (TMP / "dry").exists())

# ═════════════════════════════════════════════════════════════════════════════
section("the endpoint and the config file")

saved = os.environ.pop("AI_CAD_FUSION_MCP_URL", None)
check("the default is the URL Autodesk documents",
      br.endpoint() == "http://127.0.0.1:27182/mcp")
os.environ["AI_CAD_FUSION_MCP_URL"] = "http://127.0.0.1:9999/mcp"
check("the environment overrides it", br.endpoint() == "http://127.0.0.1:9999/mcp")
os.environ["AI_CAD_FUSION_MCP_URL"] = "  "
check("a blank value falls back to the default", br.endpoint() == br.DEFAULT_URL)
if saved is None:
    os.environ.pop("AI_CAD_FUSION_MCP_URL")
else:
    os.environ["AI_CAD_FUSION_MCP_URL"] = saved
cfg = br.mcp_config("http://127.0.0.1:1/mcp")
check("one server, over http, at that URL",
      cfg == {"mcpServers": {"autodesk-fusion": {
          "type": "http", "url": "http://127.0.0.1:1/mcp"}}}, cfg)

status, lines, log_dir, folder = go(url="http://127.0.0.1:4321/mcp")
written = json.loads((folder / "mcp.json").read_text())
check("the file written into the run folder carries the URL given",
      written["mcpServers"]["autodesk-fusion"]["url"] == "http://127.0.0.1:4321/mcp")

# ═════════════════════════════════════════════════════════════════════════════
section("the command, the stdin and the environment")

rec = json.loads(RECORD.read_text())
argv = rec["argv"]


def after(flag):
    return argv[argv.index(flag) + 1]


check("headless", argv[0] == "-p")
check("the model is the id", after("--model") == "claude-sonnet-5-5")
check("the brief is on stdin, not on the command line",
      rec["stdin"] == br.BRIEFS["pi5-case"]
      and br.BRIEFS["pi5-case"] not in argv)
check("the system prompt is the one generic line with the STEP path",
      after("--system-prompt") == br.SYSTEM_LINE.format(path=folder / "part.step"))
check("the line is the owner's, word for word",
      br.SYSTEM_LINE == "You design parts in Fusion 360 using the available "
      "tools. Units are millimetres. When finished, export the part as a STEP "
      "file to {path}.")
check("the mcp config is the folder's own", after("--mcp-config")
      == str(folder / "mcp.json"))
check("only that server", "--strict-mcp-config" in argv)
check("no built-in tools", after("--tools") == "")
check("the server's tools are pre-approved", after("--allowedTools")
      == "mcp__autodesk-fusion")
check("stream-json with --verbose, which -p needs for it",
      after("--output-format") == "stream-json" and "--verbose" in argv)
check("the turn cap is passed", after("--max-turns") == "150")
check("the client's default effort is left alone", "--effort" not in argv)
check("--bare is never used (it accepts only an API key)", "--bare" not in argv)
check("it runs in the run folder, where no CLAUDE.md is", rec["cwd"]
      == str(folder.resolve()) or rec["cwd"] == str(folder))

os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["ANTHROPIC_AUTH_TOKEN"] = "tok"
go()
# mutation: stop scrubbing SCRUBBED_ENV in `execute`
check("no API key reaches the child",
      json.loads(RECORD.read_text())["keys"] == [])
del os.environ["ANTHROPIC_API_KEY"]
del os.environ["ANTHROPIC_AUTH_TOKEN"]

# ═════════════════════════════════════════════════════════════════════════════
section("a run that ends on its own")

status, lines, log_dir, folder = go()
check("status 0", status == 0)
check("the folder is named for the condition, brief, model, run and time",
      folder.name == "A-pi5-case-sonnet-r1-20261102_093000", folder.name)
check("the transcript is kept, every line of it",
      len((folder / "transcript.jsonl").read_text().splitlines()) == 6)
check("a tool's image is saved as a render",
      (folder / "renders" / "001.png").read_bytes()[:4] == b"\x89PNG")
check("the STEP the model exported is found",
      (folder / "part.step").is_file())
meta = json.loads((folder / "run.json").read_text())
check("run.json names the condition, brief, model and endpoint",
      (meta["condition"], meta["brief_id"], meta["model"], meta["endpoint"])
      == ("A", "pi5-case", "claude-sonnet-5-5", br.endpoint()))
check("run.json keeps the command and the system prompt",
      meta["command"][0] == FAKE_CLAUDE and meta["system_prompt"])
check("the claude version is recorded", meta["claude_version"].startswith("2.1"))
# mutation: count every assistant EVENT instead of every distinct message id
check("turns counted from the stream are distinct messages, not events",
      meta["turns_counted"] == 2, meta["turns_counted"])
check("tool calls are counted by name", meta["tool_calls"]
      == {"mcp__autodesk-fusion__execute": 1, "mcp__autodesk-fusion__export": 1},
      meta["tool_calls"])
check("the scoring command is printed", any(
    "benchmark.scorer benchmark/sheets/pi5-case.json" in l and "part.step" in l
    for l in lines), lines)

rows = ledger.read(log_dir)
check("exactly one ledger row", len(rows) == 1, len(rows))
row = rows[0]
check("condition A", ledger.condition_of(row.config) == "A")
check("the model is recorded", row.config["model"] == "claude-sonnet-5-5")
check("the CAD is Fusion", row.config["cad"] == "fusion")
# mutation: drop one of USAGE_KEYS
check("tokens are all four counts the result reported", row.tokens == 1190,
      row.tokens)
check("turns are as the result reported them", row.calls == 2, row.calls)
check("time is as the result reported it", row.seconds == 4.2, row.seconds)
check("MCP tool calls are the row's scripts", row.scripts == 2)
check("it ended 'completed'", row.ended == "completed", row.ended)
check("the brief is recognisable and bounded",
      row.brief.startswith("pi5-case: A two-part case")
      and len(row.brief) <= ledger.MAX_BRIEF_CHARS)
check("the commit column is filled by the ledger's own function",
      row.commit == ledger.commit_now())
check("the config has the keys the ledger writes for every other run",
      set(row.config) == set(ledger.config_now()),
      set(row.config) ^ set(ledger.config_now()))
check("the grouped table can read the row", "A" in ledger.describe(row.config))

# ═════════════════════════════════════════════════════════════════════════════
section("what is not a clean run is recorded as what it was")

status, lines, log_dir, folder = go(mode="nostep")
check("no STEP: completed, and it says so",
      ledger.read(log_dir)[0].ended == "completed (no STEP exported)")
check("and tells the operator where the fallback export goes",
      any("operator_export.step" in l for l in lines))
status, lines, log_dir, folder = go(mode="error")
check("an error result is a failed run, still a row, still status 0",
      status == 0 and ledger.read(log_dir)[0].ended.startswith("failed (error_")
      , ledger.read(log_dir)[0].ended)
status, lines, log_dir, folder = go(mode="noresult")
check("no result event is a failed run that says so",
      ledger.read(log_dir)[0].ended.startswith("failed (no result event; exit 1"),
      ledger.read(log_dir)[0].ended)
check("its turns are counted from the stream", ledger.read(log_dir)[0].calls == 1)
check("its tokens are summed from the messages", ledger.read(log_dir)[0].tokens == 2)
status, lines, log_dir, folder = go(mode="badline")
meta = json.loads((folder / "run.json").read_text())
check("a line that is not JSON is kept, counted, and does not stop the run",
      meta["unparsed_lines"] == 1 and ledger.read(log_dir)[0].ended == "completed")

# ═════════════════════════════════════════════════════════════════════════════
section("the caps")

# mutation: raise max_turns in `run_claude`'s comparison (> to >=, or off)
status, lines, log_dir, folder = go(mode="many", max_turns=150, max_seconds=60)
row = ledger.read(log_dir)[0]
check("the turn cap stops a runaway at the 151st message",
      row.ended == "cap (turns: stopped after 151)", row.ended)
check("and the row's turns are the ones counted", row.calls == 151, row.calls)
check("and it was stopped, not waited for", row.seconds < 30, row.seconds)
meta = json.loads((folder / "run.json").read_text())
check("run.json says what stopped it", meta["stopped"] == "turns")

# mutation: remove the deadline test in the read loop
status, lines, log_dir, folder = go(mode="hang", max_seconds=2)
row = ledger.read(log_dir)[0]
check("the wall-clock cap stops a child that prints nothing",
      row.ended.startswith("cap (wall clock"), row.ended)
check("in about the time given", 1.5 < row.seconds < 15, row.seconds)
check("the capped run's tokens are zero, not invented", row.tokens == 0)

status, lines, log_dir, folder = go(mode="ok", max_turns=1)
check("a cap lower than the run's turns stops it, even though the child "
      "would have finished on its own",
      ledger.read(log_dir)[0].ended == "cap (turns: stopped after 2)",
      ledger.read(log_dir)[0].ended)

os.environ["AI_CAD_LEDGER"] = "0"
status, lines, log_dir, folder = go()
del os.environ["AI_CAD_LEDGER"]
check("AI_CAD_LEDGER=0 keeps the run out of the record, and says so",
      ledger.read(log_dir) == [] and any("NOT written" in l for l in lines))
check("the run folder is still written", (folder / "run.json").is_file())

status, lines, log_dir, folder = go(brief="vase")
try:
    br.execute("vase", "sonnet", 1, log_dir=log_dir, claude=FAKE_CLAUDE,
               do_probe=False, out=lambda s: None,
               now=datetime(2026, 11, 2, 9, 30, 0))
    again = ""
except br.RunnerError as exc:
    again = str(exc)
check("a folder that exists is never overwritten", "already exists" in again,
      again)

# ═════════════════════════════════════════════════════════════════════════════
section("--dry-run")

lines = []
br.execute("hinged-box", "opus", 3, log_dir=TMP / "dry2", claude="claude",
           dry_run=True, out=lines.append)
text = "\n".join(lines)
check("it prints the command, the system line, the brief and the caps",
      "claude-opus-5-5" in text and "STEP file to" in text
      and br.BRIEFS["hinged-box"] in text and "150 turns, 60 minutes" in text)
check("and creates nothing", not (TMP / "dry2").exists())

# ═════════════════════════════════════════════════════════════════════════════
section("the MCP probe, against a fake Fusion MCP server")

STATE = {"mode": "sse"}


class Fusion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        STATE.setdefault("seen", []).append(
            (body.get("method"), self.headers.get("Mcp-Session-Id")))
        method = body.get("method")
        if method == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
            return
        if STATE["mode"] == "refuse":
            reply = {"jsonrpc": "2.0", "id": body["id"],
                     "error": {"code": -32000, "message": "no document"}}
        elif method == "initialize":
            reply = {"jsonrpc": "2.0", "id": body["id"], "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": {"name": "Fusion", "version": "2603.1.5"}}}
        else:
            reply = {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                {"name": "fusion_execute", "inputSchema": {}},
                {"name": "fusion_screenshot", "inputSchema": {}}]}}
        data = json.dumps(reply)
        sse = STATE["mode"] == "sse" and method == "tools/list"
        if sse:
            data = f"event: message\ndata: {data}\n\n"
        self.send_response(200)
        self.send_header("Content-Type",
                         "text/event-stream" if sse else "application/json")
        if method == "initialize":
            self.send_header("Mcp-Session-Id", "S1")
        self.end_headers()
        self.wfile.write(data.encode())


server = HTTPServer(("127.0.0.1", 0), Fusion)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_port}/mcp"

found = br.probe(URL)
check("the tool names come back, whether the reply is JSON or an event stream",
      found["tools"] == ["fusion_execute", "fusion_screenshot"], found["tools"])
check("the server's own name and version come back",
      found["server_info"] == {"name": "Fusion", "version": "2603.1.5"})
check("the session id from initialize is sent on every later call",
      [s for m, s in STATE["seen"] if m != "initialize"] == ["S1", "S1"],
      STATE["seen"])
STATE["mode"] = "json"
check("plain JSON works too", br.probe(URL)["tools"][0] == "fusion_execute")
STATE["mode"] = "refuse"
check("a refusal from the server is reported, not swallowed",
      "no document" in refuses(lambda: br.probe(URL)))
STATE["mode"] = "sse"
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    dead = f"http://127.0.0.1:{s.getsockname()[1]}/mcp"
msg = refuses(lambda: br.probe(dead, timeout=3))
check("nothing listening: the reason names what to switch on in Fusion",
      "General > API" in msg and dead in msg, msg)

status, lines, log_dir, folder = go(do_probe=True, url=URL)
tools = json.loads((folder / "mcp_tools.json").read_text())
check("a run keeps the tool list it started with", tools["tools"]
      == ["fusion_execute", "fusion_screenshot"])
meta = json.loads((folder / "run.json").read_text())
check("run.json keeps the server's version", meta["mcp"]["server_info"]["version"]
      == "2603.1.5")
msg = refuses(lambda: go(do_probe=True, url=dead))
check("a run does not start when the MCP is not up", "did not answer" in msg)
server.shutdown()

# ═════════════════════════════════════════════════════════════════════════════
section("documentation the code depends on")

check("the env var is in .env.example",
      "AI_CAD_FUSION_MCP_URL=" in (ROOT / ".env.example").read_text())
check("the module says where the endpoint came from",
      "ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html"
      in (ROOT / "baseline_run.py").read_text())
check("the note records the caps the runner defaults to",
      br.MAX_TURNS == 150 and br.MAX_SECONDS == 3600
      and "150" in NOTE and "60 minutes" in NOTE)

raise SystemExit(report(min_checks=75))
