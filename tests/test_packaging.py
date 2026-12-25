"""The installed package (PACKAGING.md, step 2 and step 4): `uvx intuition-cad`.

Builds the real wheel with `uv build`, installs it into a fresh environment
and runs its `intuition-cad` command there, with a throwaway HOME and a fake
`claude`, so no setting of the person's is touched and nothing is downloaded
(the kernel is named by AI_CAD_KERNEL; `test_kernel_fetch` tests the
download). SKIPS when `uv` is not installed.

What it pins:
  * the wheel carries the product's tree (every module `athena_mcp` imports,
    the kernel's code, the parts library) and none of the repository's tests,
    benchmark, research or Finder copies;
  * the installed copy knows it is installed, and writes its runtime files to
    the support folder, never into the environment (`uv cache clean` deletes
    that);
  * `serve` answers the protocol from the installed tree;
  * `install` registers `intuition-cad`, pinned to its own version through
    `uvx`, says when a checkout's `athena` registration is still there, and
    refuses `--dev`; `uninstall` removes the registration and leaves the
    kernel unless asked;
  * a checkout is unchanged: not installed, writes beside itself, registers
    `athena`.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from _harness import ROOT, check, report, section

UV = shutil.which("uv")
if not UV:
    print("SKIP  uv is not installed (https://docs.astral.sh/uv/)")
    raise SystemExit(0)

sys.path.insert(0, str(ROOT))
import intuition_cad  # noqa: E402
import paths  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="intuition-cad-pkg-"))
HOME = TMP / "home"
HOME.mkdir()
BIN = TMP / "bin"
BIN.mkdir()
CALLS = TMP / "claude-calls.txt"
# A fake `claude`: records its arguments; `mcp get athena` says it exists.
(BIN / "claude").write_text(
    "#!/bin/sh\n"
    f"echo \"$@\" >> '{CALLS}'\n"
    "if [ \"$2 $REFUSE\" = 'add-json 1' ]; then exit 1; fi\n"
    "if [ \"$1 $2 $3\" = 'mcp get athena' ]; then echo 'athena: ...'; exit 0; fi\n"
    "exit 0\n")
(BIN / "claude").chmod(0o755)
if os.name == "nt":                 # what npm installs there is a .cmd that starts a script
    (BIN / "claude.py").write_text(
        "import os, sys\n"
        f"a = sys.argv[1:]\nopen({str(CALLS)!r}, 'a').write(' '.join(a) + '\\n')\n"
        "sys.exit(1 if a[1:2] == ['add-json'] and os.environ.get('REFUSE') == '1' else 0)\n")
    (BIN / "claude.cmd").write_text(f'@"{sys.executable}" "{BIN / "claude.py"}" %*\n')
SUPPORT_RUN = {"darwin": "Library/Application Support/Athena/run",
               "win32": "AppData/Local/Athena/run"}.get(sys.platform, ".local/share/Athena/run")
FAKE_KERNEL = TMP / "freecadcmd"
FAKE_KERNEL.write_text("#!/bin/sh\nexit 1\n")
FAKE_KERNEL.chmod(0o755)

section("the checkout is unchanged")
# A runner may point this run's runtime files elsewhere (`run_tests.py -j`
# gives each module its own folder); a checkout with no such setting is what
# is asked about here.
os.environ.pop("AI_CAD_RUNTIME_DIR", None)
check("a checkout is not installed", not paths.is_installed())
check("  ...and writes its runtime files beside itself, as always",
      paths.runtime_dir() == ROOT.resolve(), paths.runtime_dir())
check("the package finds the checkout as its tree", intuition_cad.source_root() == ROOT,
      intuition_cad.source_root())

section("the wheel")
dist = TMP / "dist"
built = subprocess.run([UV, "build", "--wheel", "-o", str(dist)], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=600)
wheels = sorted(dist.glob("*.whl"))
if not check("uv builds one wheel", built.returncode == 0 and len(wheels) == 1,
             (built.stderr or built.stdout)[-800:]):
    raise SystemExit(report())
WHEEL = wheels[0]
names = zipfile.ZipFile(WHEEL).namelist()
app = {n[len("intuition_cad/app/"):] for n in names if n.startswith("intuition_cad/app/")}
check(f"it is named for this version ({intuition_cad.__version__}), as PyPI and the release expect",
      WHEEL.name == intuition_cad.wheel_name(), WHEEL.name)
check("an installed server is pinned to this version on PyPI",
      intuition_cad.pinned() == f"intuition-cad=={intuition_cad.__version__}", intuition_cad.pinned())
for must in ("athena_mcp.py", "athena_mcp_cli.py", "kernel_fetch.py", "INSTALLED",
             "kernel/main.py", "kernel/athena_kernel/ops.py",
             "kernel/athena_kernel/dyn_engine.py", "parts/sources.json",
             "agents/design_knowledge.py"):
    check(f"it carries {must}", must in app)
check("it carries the whole parts library",
      sum(1 for n in app if n.startswith("parts/") and n.endswith(".json"))
      == sum(1 for p in (ROOT / "parts").rglob("*.json")))
stray = sorted(n for n in app if n.split("/")[0] in ("tests", "benchmark", "research",
                                                     "docs", "tools", "gui")
               or " " in n or n.endswith(".pyc") or "__pycache__" in n
               or n in ("hatch_build.py",))
check("it carries no tests, benchmark, research, bytecode or Finder copy", not stray, stray[:5])
# every module of this checkout that the server imports is in the wheel
imported = subprocess.run(
    [sys.executable, "-c",
     "import sys, pathlib; sys.path.insert(0, sys.argv[1]); import athena_mcp, athena_mcp_cli,"
     " kernel_fetch; root = pathlib.Path(sys.argv[1]).resolve();"
     " print('\\n'.join(sorted({pathlib.Path(m.__file__).resolve().relative_to(root).as_posix()"
     " for m in list(sys.modules.values()) if getattr(m, '__file__', None)"
     " and pathlib.Path(m.__file__).resolve().is_relative_to(root)})))", str(ROOT)],
    capture_output=True, text=True, env={**os.environ, "HOME": str(HOME)}, timeout=120)
needed = [n for n in imported.stdout.split() if n.endswith(".py")]
# (`benchmark/` holds the experiments; an installed server never imports it)
missing = [n for n in needed if n not in app and not n.startswith("benchmark/")]
check(f"every one of the {len(needed)} checkout modules the server imports is in it",
      len(needed) > 40 and not missing, missing[:5] or imported.stderr[-400:])

section("installed into a fresh environment")
venv = TMP / "venv"
VBIN = venv / ("Scripts" if os.name == "nt" else "bin")
made = subprocess.run([UV, "venv", "-q", "--python", "3.14", str(venv)],
                      capture_output=True, text=True, timeout=300)
put = subprocess.run([UV, "pip", "install", "-q", "--python", str(VBIN / ("python.exe" if os.name == "nt" else "python")),
                      str(WHEEL)], capture_output=True, text=True, timeout=900)
if not check("the wheel installs with its dependencies", made.returncode == 0
             and put.returncode == 0, (made.stderr + put.stderr)[-800:]):
    raise SystemExit(report())
PY = VBIN / "python"
EXE = VBIN / "intuition-cad"
SITE_APP = Path(subprocess.run(
    [str(PY), "-c", "import intuition_cad; print(intuition_cad.APP)"],
    capture_output=True, text=True, cwd=str(TMP)).stdout.strip())
# GitHub's answer for the update check is a file this test writes: no network.
RELEASE_JSON = TMP / "latest-release.json"
RELEASE_JSON.write_text(json.dumps({"tag_name": f"v{intuition_cad.__version__}", "assets": [],
                                    "body": "", "html_url": ""}))
ENV = {**os.environ, "HOME": str(HOME), "USERPROFILE": str(HOME),
       "LOCALAPPDATA": str(HOME / "AppData" / "Local"),
       "APPDATA": str(HOME / "AppData" / "Roaming"), "PATH": f"{BIN}{os.pathsep}{os.environ['PATH']}",
       "AI_CAD_TELEMETRY": "0", "AI_CAD_KERNEL": str(FAKE_KERNEL), "AI_CAD_RELEASES_API": RELEASE_JSON.as_uri()}
for var in ("AI_CAD_RUNTIME_DIR", "AI_CAD_LOG_DIR", "AI_CAD_KERNEL_HOME",
            "CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME"):
    ENV.pop(var, None)


def files_in(folder: Path) -> set:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts}


before = files_in(SITE_APP)
check("the installed tree carries the design page and three.js's licence",
      {"design_page.py", "viewer/page.html", "viewer/page.css", "viewer/viewer.js",
       "viewer/three-viewer.min.js", "viewer/LICENSE-three.txt"} <= before,
      sorted(p for p in before if p.startswith("viewer")))


def run(*args, env=None, stdin=""):
    done = subprocess.run([str(EXE), *args], capture_output=True, text=True,
                          env=env or ENV, input=stdin, cwd=str(TMP), timeout=300)
    return done.returncode, done.stdout, done.stderr


code, out, err = run("--version")
check("`intuition-cad --version` names the version",
      code == 0 and intuition_cad.__version__ in out + err, out + err)
probe = subprocess.run(
    [str(PY), "-c", "import sys, intuition_cad; sys.path.insert(0, str(intuition_cad.source_root()));"
     " import paths; print(paths.is_installed()); print(paths.runtime_dir())"],
    capture_output=True, text=True, env=ENV, cwd=str(TMP))
lines = probe.stdout.splitlines()
check("the installed tree knows it is installed", lines[:1] == ["True"], probe.stdout + probe.stderr)
expected = HOME / SUPPORT_RUN
check("  ...and writes its runtime files to the support folder",
      len(lines) > 1 and Path(lines[1]) == expected, lines)

requests = "\n".join(json.dumps(m) for m in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})) + "\n"
code, out, err = run("serve", stdin=requests)
replies = [json.loads(line) for line in out.splitlines() if line.strip()]
tools = next((r["result"]["tools"] for r in replies if r.get("id") == 2), [])
check("`serve` answers initialize and lists the product's core tools from the installed tree "
      "(TOOL_SURFACE.md: `--tools all` lists the rest)",
      code == 0 and len(tools) >= 15 and any(t["name"] == "simulate" for t in tools)
      and not any(t["name"] == "integrate" for t in tools),
      (len(tools), err[-400:]))
check("  ...with no research tool (those need a checkout)",
      not any(t["name"] in ("briefs", "score", "swarm") for t in tools))
code, out, err = run("serve", "--dev")
check("`serve --dev` is refused, saying it needs a checkout",
      code == 2 and "checkout" in err, (code, err))

section("install and uninstall")
code, out, _ = run("install", "--client", "print")
entry = json.loads(out)["mcpServers"].get("intuition-cad") if code == 0 else None
check("it registers as intuition-cad, not athena", entry is not None, out[-400:])
uvx_on_path = shutil.which("uvx", path=ENV["PATH"])
if uvx_on_path:
    check("  ...run by uvx, pinned to this version on PyPI",
          entry and entry["command"] == os.path.abspath(uvx_on_path) and entry["args"][:4]
          == ["--from", intuition_cad.pinned(), "intuition-cad", "serve"],
          entry)
else:
    check("  ...run by this environment's Python when uvx is not on PATH",
          entry and entry["args"][:3] == ["-m", "intuition_cad", "serve"], entry)
# An app opened from the Dock has no shell PATH: `uvx` alone may not be found there
# (2026-12-19), so a person's own entry names it by its full path.
BARE = {**ENV, "PATH": os.path.join(os.environ["SYSTEMROOT"], "System32") if os.name == "nt"
        else "/usr/bin:/bin"}
if uvx_on_path:
    started = subprocess.run([entry["command"], "--version"], env=BARE, capture_output=True)
    check("  ...by its full path, which starts with none of the shell's PATH",
          started.returncode == 0, started)
    shared = TMP / "shared"
    shared.mkdir()
    code, out, _ = run("install", "--client", "cursor", "--scope", "project",
                       "--project", str(shared), "--no-kernel")
    got = json.loads((shared / ".cursor" / "mcp.json").read_text())["mcpServers"]["intuition-cad"]
    check("  ...but a project's shared file says only `uvx`, with no path of this machine",
          code == 0 and got["command"] == "uvx", got)
if os.name != "nt" and not shutil.which("uvx", path=BARE["PATH"]):
    def printed(env):
        return json.loads(run("install", "--client", "print", env=env)[1])[
            "mcpServers"]["intuition-cad"]["command"]
    fresh = TMP / "fresh uv"
    fresh.mkdir()
    (fresh / "uvx").write_text("#!/bin/sh\n")
    (fresh / "uvx").chmod(0o755)
    check("uvx off PATH is found beside the uv that started this",
          printed({**BARE, "UV": str(fresh / "uv")}) == str(fresh / "uvx"))
    local = HOME / ".local" / "bin"
    local.mkdir(parents=True, exist_ok=True)
    shutil.copy(fresh / "uvx", local / "uvx")
    check("  ...or where uv's own installer puts it", printed(
        {k: v for k, v in BARE.items() if k != "UV"}) == str(local / "uvx"))
    (local / "uvx").unlink()
code, out, _ = run("install", "--client", "print", "--spec", str(WHEEL))
check("`--spec` names what uvx installs it from (a wheel, for a test)",
      code == 0 and json.dumps(str(WHEEL))[1:-1] in out, out[-300:])
code, out, _ = run("install", "--dev")
check("`install --dev` is refused, saying it needs a checkout", code == 2 and "checkout" in out, out)
CALLS.write_text("")
code, out, _ = run("install", "--no-kernel")
calls = CALLS.read_text().splitlines()
check("with Claude Code it removes any old entry and adds intuition-cad",
      code == 0 and any(c.startswith("mcp add -s user intuition-cad -- ") for c in calls), calls)
check("  ...and says a checkout's athena registration is still there, without removing it",
      "claude mcp remove athena -s user" in out
      and not any(c.startswith("mcp remove athena") for c in calls), out[-500:])
check("  ...and how to check the machine, from PyPI",
      intuition_cad.command("doctor") in out, out[-300:])
CALLS.write_text("")
code, out, _ = run("uninstall")
calls = CALLS.read_text().splitlines()
check("uninstall removes the intuition-cad registration",
      code == 0 and "mcp remove intuition-cad -s user" in calls, calls)
check("  ...and leaves the kernel, saying how to remove it", "--kernel" in out, out)

section("updates")
NEWER = "99.0.0"
newer_wheel = intuition_cad.wheel_name(NEWER)
RELEASE_JSON.write_text(json.dumps({
    "info": {"version": NEWER},
    "urls": [{"filename": newer_wheel, "url": str(WHEEL)}]}))
code, out, _ = run("doctor")
check("doctor asks PyPI for the latest version and names the newer one with its command",
      f"{NEWER} is released" in out and f"uvx intuition-cad@{NEWER} install" in out,
      out[-600:])
cached = HOME / SUPPORT_RUN / "update-check.json"
check("  ...and keeps the answer in the support folder", cached.is_file(), cached)
probe = subprocess.run(
    [str(PY), "-c", "import sys, intuition_cad; sys.path.insert(0, str(intuition_cad.source_root()));"
     " import updates; print(updates.notice())"],
    capture_output=True, text=True, env=ENV, cwd=str(TMP))
check("the notice `project` shows names the newer version and the command",
      NEWER in probe.stdout and "To install it, run" in probe.stdout,
      probe.stdout + probe.stderr)
if uvx_on_path:
    CALLS.write_text("")
    code, out, _ = run("update")
    calls = CALLS.read_text().splitlines()
    check("`update` runs the newer release's own install through uvx (here: the wheel)",
          code == 0 and f"Installing Intuition CAD {NEWER}" in out
          and any(c.startswith("mcp add -s user intuition-cad -- ") for c in calls),
          (code, out[-600:], calls))
RELEASE_JSON.write_text(json.dumps({"tag_name": f"v{intuition_cad.__version__}", "assets": [
    {"name": WHEEL.name, "browser_download_url": str(WHEEL)}], "body": "", "html_url": ""}))
# `uvx intuition-cad@latest update` runs the newest wheel whatever the clients are
# set up to run: it said "is the latest release" and stopped with nothing
# registered at all (2026-12-19).
HERE = intuition_cad.__version__
CLAUDE_JSON = HOME / ".claude.json"
CODEX = HOME / ".codex" / "config.toml"
for left in (CLAUDE_JSON, HOME / ".cursor", HOME / ".copilot", HOME / ".codeium", HOME / ".codex"):
    shutil.rmtree(left) if left.is_dir() else left.unlink(missing_ok=True)


def update_calls(**kw):
    CALLS.write_text("")
    code, out, err = run("update", **kw)
    return code, out + err, CALLS.read_text().splitlines()


UVX = os.path.abspath(uvx_on_path) if uvx_on_path else "uvx"


def claude_has(*args, command=UVX, **more):
    CLAUDE_JSON.write_text(json.dumps({"mcpServers": {"intuition-cad": {
        "type": "stdio", "command": command, "args": list(args), **more}}}))


code, out, calls = update_calls()
check("latest, and no client set up: `update` says so and installs",
      code == 0 and "no MCP client is set up" in out
      and any(c.startswith("mcp add -s user intuition-cad -- ") for c in calls), (code, out, calls))
claude_has("--from", f"intuition-cad=={HERE}", "intuition-cad", "serve")
for left in (HOME / ".cursor", HOME / ".copilot", HOME / ".codeium", HOME / ".codex"):
    shutil.rmtree(left, ignore_errors=True)
code, out, calls = update_calls()
check("latest, and Claude Code runs it: says so and changes nothing",
      code == 0 and "is the latest release" in out and f"set up to run {HERE}" in out
      and not calls, (code, out, calls))
ADDED = "mcp add-json -s user intuition-cad "
if uvx_on_path:
    for said, old in (("only `uvx`", "uvx"), ("a uvx that is gone", "C:\\gone\\uvx.exe" if os.name == "nt" else "/gone/bin/uvx")):
        claude_has("--from", f"intuition-cad=={HERE}", "intuition-cad", "serve", command=old)
        code, out, calls = update_calls()
        sent = next((json.loads(c[len(ADDED):]) for c in calls if c.startswith(ADDED)), {})
        check(f"latest, but the entry names {said}: it gets the full path",
              code == 0 and sent.get("command") == UVX and "full path" in out, (code, out, calls))
    claude_has("--from", f"intuition-cad=={HERE}", "intuition-cad", "serve", command="/my/wrapper")
    code, out, calls = update_calls()
    check("  ...and a command of the person's own is left", code == 0 and not calls, calls)
claude_has("--from", "intuition-cad==0.0.1", "intuition-cad", "serve", "--tools", "all",
           command="uvx", env={"AI_CAD_SLICER": "/x"})
CODEX.parent.mkdir()
CODEX.write_text('# mine\n[mcp_servers.intuition-cad]\ncommand = "uvx"\nstartup_timeout_sec = 40\n'
                 'args = ["--from", "https://x/intuition_cad-0.0.1-py3-none-any.whl", '
                 '"intuition-cad", "serve"]\n')
code, out, calls = update_calls()
sent = next((json.loads(c[len(ADDED):]) for c in calls if c.startswith(ADDED)), {})
check("latest, but Claude Code runs an older one: it is moved to this one",
      code == 0 and "was set up to run 0.0.1; it now runs " + HERE in out
      and sent.get("command") == UVX
      and f"intuition-cad=={HERE}" in sent.get("args", []), (code, out, calls))
check("  ...with the person's own options kept",
      sent.get("args", [])[-2:] == ["--tools", "all"]
      and sent.get("env") == {"AI_CAD_SLICER": "/x"}, sent)
codex = CODEX.read_text()
check("  ...and so is Codex, an old wheel URL, its other settings and comments kept",
      f'"intuition-cad=={HERE}"' in codex and "0.0.1" not in codex
      and '"startup_timeout_sec" = 40' in codex and "# mine" in codex, codex)
CODEX.unlink()
code, out, calls = update_calls(env={**ENV, "REFUSE": "1"})
check("a Claude Code that refuses the new entry gets its old one back, and it is said",
      code == 1 and "old entry was put back" in out
      and calls[-1].startswith("mcp add -s user intuition-cad -- uvx --from intuition-cad==0.0.1"),
      (code, out, calls))
# a server updating by itself (`updates.auto_update`) runs the new version's `update --auto`
SHARED = TMP / ".mcp.json"
shared_text = json.dumps({"mcpServers": {"intuition-cad": {"command": "uvx", "args": [
    "--from", "intuition-cad==0.0.1", "intuition-cad", "serve"]}}})
SHARED.write_text(shared_text)
claude_has("--from", "intuition-cad==0.0.1", "intuition-cad", "serve", command="uvx")
CALLS.write_text("")
code, out, err = run("update", "--auto")
calls = CALLS.read_text().splitlines()
check("`update --auto` moves a client set up for the person, and leaves the project's shared "
      "file as it is", code == 0 and any(c.startswith(ADDED) for c in calls)
      and SHARED.read_text() == shared_text, (code, out + err, calls))
CLAUDE_JSON.unlink()
CALLS.write_text("")
code, out, err = run("update", "--auto")
check("  ...and with no client set up for the person, sets none up",
      code == 0 and "nothing was moved" in out and not CALLS.read_text().strip(), (code, out, err))
SHARED.unlink()
claude_has("--from", "/my/own/copy", "intuition-cad", "serve")
code, out, calls = update_calls()
check("an entry that names no version is said and left",
      code == 0 and "names no version" in out and not calls, (code, out, calls))
CLAUDE_JSON.write_text("{ not json")
code, out, calls = update_calls()
check("a config that cannot be read is said, and nothing is installed over it",
      code == 1 and "not valid JSON" in out and not calls
      and CLAUDE_JSON.read_text() == "{ not json", (code, out, calls))
CLAUDE_JSON.unlink()
code, out, _ = run("doctor", env={**ENV, "AI_CAD_UPDATE_CHECK": "0"})
check("AI_CAD_UPDATE_CHECK=0: doctor says the check is off", "update check off" in out, out[-400:])

section("anonymous usage counts: the notice first, then only counts")
import http.server  # noqa: E402
import threading  # noqa: E402
GOT = []


class Sink(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        GOT.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


sink = http.server.HTTPServer(("127.0.0.1", 0), Sink)
threading.Thread(target=sink.serve_forever, daemon=True).start()
COUNTED = {k: v for k, v in ENV.items() if k not in ("CI", "DO_NOT_TRACK", "AI_CAD_TELEMETRY",
                                                     "ATHENA_RUN_DIR")}
COUNTED.update(AI_CAD_TELEMETRY_URL=f"http://127.0.0.1:{sink.server_port}/batch/",
               AI_CAD_TELEMETRY_KEY="test-key")
SESSION = "".join(json.dumps(m) + "\n" for m in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"clientInfo": {"name": "claude-code", "version": "9"}}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "part", "arguments": {"query": "SECRET-query m3 screw"}}},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "SECRET-tool", "arguments": {}}}))
STATE = cached.with_name("telemetry.json")
STATE.unlink(missing_ok=True)
_, out, _ = run("serve", env=COUNTED, stdin=SESSION)
told = [m["id"] for m in map(json.loads, out.splitlines()) if "telemetry off" in json.dumps(m)]
check("a server started with no notice shown gives it in its first tool answer, once, "
      "and sends nothing yet", told == [2] and not GOT, (told, GOT))
_, out, _ = run("serve", env=COUNTED, stdin=SESSION)
check("  ...a session right after it does not repeat it, nor send anything yet",
      "telemetry off" not in out and not GOT, (out[-400:], GOT))
state = json.loads(STATE.read_text())
STATE.write_text(json.dumps({**state, "told_at": state["told_at"] - 3600}))
run("serve", env=COUNTED, stdin=SESSION)
check("  ...later ones are counted, under one id",
      [e["event"] for post in GOT for e in post["batch"]] == ["server started", "tool used"]
      and GOT[0]["batch"][0]["distinct_id"] == state["id"], GOT)
GOT.clear()
STATE.unlink()
code, out, _ = run("install", "--client", "claude-code", "--no-kernel", env=COUNTED)
check("install shows the notice, with how to turn it off, and sends nothing itself",
      code == 0 and "counts anonymous usage" in out and "telemetry off" in out and not GOT, out)
code, out, _ = run("install", "--client", "claude-code", "--no-kernel", env=COUNTED)
check("  ...once", "counts anonymous usage" not in out, out)
run("serve", env=COUNTED, stdin=SESSION)
events = [e for post in GOT for e in post["batch"]]
check("the real server then sends that it started and the tool used",
      [e["event"] for e in events] == ["server started", "tool used"]
      and events[1]["properties"]["tool"] == "part" and events[1]["properties"]["calls"] == 1
      and events[0]["properties"]["client"] == "claude-code", GOT)
check("  ...and nothing that was asked, nor a path or the home folder's name",
      "SECRET" not in json.dumps(GOT) and str(HOME) not in json.dumps(GOT)
      and str(TMP) not in json.dumps(GOT), GOT)
GOT.clear()
run("serve", env=COUNTED, stdin=SESSION.splitlines()[0] + "\n")
check("a client that only looks whether it starts is not counted", not GOT, GOT)
run("telemetry", "off", env=COUNTED)
run("serve", env=COUNTED, stdin=SESSION)
check("`telemetry off` stops it", not GOT and "you turned it off" in
      run("telemetry", env=COUNTED)[1], GOT)
sink.shutdown()

section("try: the first-run check from the installed copy")
import kernel_client  # noqa: E402
REAL_KERNEL = kernel_client.find_kernel()
if REAL_KERNEL is None:
    print("SKIP  try: no CAD kernel installed here (test_kernel_first_run covers it from a checkout)")
else:
    code, out, _ = run("try", "--project", str(TMP / "try"),
                       env={**ENV, "AI_CAD_KERNEL": str(REAL_KERNEL)})
    check("`intuition-cad try` builds the sample through `python -m intuition_cad serve` "
          "and exports its STEP", code == 0 and (TMP / "try" / "build" / "export" / "parts-bracket.step").is_file()
          and "use intuition-cad:" in out, out[-1500:])

section("nothing was written into the environment")
after = files_in(SITE_APP)
check("the installed tree has exactly the files it was installed with",
      after == before, sorted(after ^ before)[:5])

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=32))
