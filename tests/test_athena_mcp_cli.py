"""`athena_mcp.py install | swarm | doctor`: the easy install (`MCP.md` §7).

The server is only easy to install if the one command works the first time and
says what is wrong when it cannot, so this runs the real commands in a
subprocess with a throwaway HOME (no config of the person's is touched). No
kernel is needed: `doctor` is pointed at a kernel that is not there, which is
the case it exists for.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

TMP = Path(tempfile.mkdtemp(prefix="athena-cli-test-"))
HOME = TMP / "home"
HOME.mkdir()
ENV = {**os.environ, "HOME": str(HOME), "USERPROFILE": str(HOME),
       "APPDATA": str(HOME / "AppData" / "Roaming")}
ENV.pop("AI_CAD_KERNEL", None)


def cli(*args, env=None, stdin=""):
    done = subprocess.run([sys.executable, str(ROOT / "athena_mcp.py"), *args],
                          capture_output=True, text=True, env=env or ENV,
                          input=stdin, timeout=120)
    return done.returncode, done.stdout, done.stderr


section("install --client print: the config for any client")
code, out, _ = cli("install", "--client", "print", "--workspace", str(TMP / "ws"), "--dev")
config = json.loads(out)
entry = config["mcpServers"]["athena"]
check("it is valid JSON naming this Python and this checkout's server",
      code == 0 and entry["command"] == sys.executable
      and entry["args"][0] == str(ROOT / "athena_mcp.py") and entry["args"][1] == "serve", entry)
check("the workspace and --dev are carried", "--dev" in entry["args"]
      and str(TMP / "ws") in " ".join(entry["args"])
      or str((TMP / "ws").resolve()) in " ".join(entry["args"]), entry)
code, out, _ = cli("install", "--client", "print")
check("without them it is the plain server", "--dev" not in out and "--workspace" not in out)

section("install --client claude-desktop: not supported, said, nothing written")
# The owner, 2026-12-14: coding harnesses only (they write the design files).
target = (HOME / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
          if sys.platform == "darwin"
          else HOME / ".config" / "Claude" / "claude_desktop_config.json")
if os.name == "nt":
    target = HOME / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
target.parent.mkdir(parents=True)
before = json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"})
target.write_text(before)
code, out, _ = cli("install", "--client", "claude-desktop")
check("it says Claude Desktop is not supported and names the coding harnesses, exit 2",
      code == 2 and "not supported" in out and "Cursor" in out and "--client print" in out, out)
check("its config is left exactly as it was", target.read_text() == before)
code, out, _ = cli("install")
check("auto never registers it, even with its settings folder present",
      "Claude Desktop" not in out and target.read_text() == before, out)
target.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}, "athena": {"command": "y"}}}))
code, out, _ = cli("uninstall")
check("uninstall still takes out an entry an earlier version wrote, and keeps the rest",
      json.loads(target.read_text())["mcpServers"] == {"other": {"command": "x"}}, out)

section("swarm: one config per worker")
root = TMP / "swarm"
code, out, _ = cli("swarm", "--root", str(root), "--count", "3")
files = sorted(p.name for p in root.glob("*.mcp.json"))
check("three configs, w1..w3", code == 0 and files == ["w1.mcp.json", "w2.mcp.json", "w3.mcp.json"], files)
w = {n: json.loads((root / f"{n}.mcp.json").read_text())["mcpServers"] for n in ("w1", "w2")}
check("each names its own server and workspace",
      list(w["w1"]) == ["athena-w1"] and list(w["w2"]) == ["athena-w2"]
      and w["w1"]["athena-w1"]["args"] != w["w2"]["athena-w2"]["args"])
check("the command it prints is one a swarm can copy", "--strict-mcp-config" in out, out)
for bad in ("0", "65"):
    code, out, _ = cli("swarm", "--root", str(root), "--count", bad)
    check(f"--count {bad} is refused", code == 2, out)

section("doctor says what is wrong, in a line, and exits 1")
env = {**ENV, "AI_CAD_KERNEL": str(TMP / "no-such-kernel")}
code, out, _ = cli("doctor", env=env)
check("no kernel: a FAIL line with the fix, and a non-zero exit",
      code == 1 and "FAIL  CAD kernel" in out and "AI_CAD_KERNEL" in out, out)
check("  ...and the packages and Python are reported ok",
      "ok    package rich" in out and "ok    Python" in out, out)

section("doctor also says what the project folder has, and whether stress can run (information only)")
proj = TMP / "proj"
proj.mkdir()
env2 = {**env, "AI_CAD_GMSH": str(TMP / "no-gmsh"), "AI_CAD_CCX": str(TMP / "no-ccx")}
code, out, _ = cli("doctor", "--project", str(proj), env=env2)
check("a folder with no parts/ is a note, not a failure, and says where designs go",
      "note  project folder" in out and "has no parts/ yet" in out and "parts/<name>.py" in out, out)
check("gmsh and ccx missing are notes that say stress reads NOT MEASURED and the rest works (not FAIL)",
      "note  gmsh not found" in out and "note  ccx not found" in out and "NOT MEASURED" in out
      and "FAIL  gmsh" not in out and "FAIL  ccx" not in out, out)
check("it says no API key is needed", "no API key is needed" in out, out)
(proj / "parts").mkdir()
(proj / "interfaces.json").write_text("{}")
(proj / "electrical.json").write_text("{}")
code, out, _ = cli("doctor", "--project", str(proj), env=env2)
check("with parts/ it says so, and lists the contract and the electrical record when present",
      "ok    project folder" in out and "has parts/" in out and "interfaces.json" not in out.split("project folder")[0]
      and "the contract present" in out and "the electrical record present" in out, out)
check("doctor offers no Claude Desktop registration (coding harnesses only)",
      "Claude Desktop" not in out and "claude-desktop" not in out, out)
code, out, _ = cli("install", "--client", "print")
check("install's print config is the one `claude mcp add` takes", json.loads(out)["mcpServers"]["athena"]["args"][1] == "serve")

section("no arguments means serve (how every existing config launches it)")
code, out, err = cli(stdin="")
check("with stdin closed it exits cleanly and prints nothing to stdout",
      code == 0 and out == "", (code, out[:100], err[-200:]))
code, out, _ = cli(stdin=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
check("  ...and it answers the protocol", json.loads(out)["result"] == {}, out)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=22))
