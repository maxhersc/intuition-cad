"""`install --client cursor | vscode | windsurf | codex | auto` and `uninstall`
(`mcp_clients.py`, `athena_mcp_cli.py`).

Runs the real commands in a subprocess with a throwaway HOME and a PATH that
holds only a fake `claude` (it logs its arguments), so no file of the person's
is touched and no real client is asked. What is pinned:

  * each client's file is the one its docs name (mcp_clients' docstring), with
    the key and the entry shape it reads (VS Code's carries "type": "stdio");
  * every edit MERGES: other servers and settings are kept, a .bak is left, a
    second run does not duplicate, and a file that does not parse is refused
    and left byte for byte;
  * Codex's TOML keeps the person's comments and other tables, and a server
    written as an inline table is refused, never rewritten;
  * `auto` (and no flag) registers with exactly the clients found and says
    which; with none it prints the entry and exits 1;
  * `--scope project` writes the project's own file where a client has one and
    says so where it has none;
  * `uninstall` takes the entry out of every file and keeps everything else;
  * `install` ends by suggesting `try`.
"""
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from _harness import ROOT, check, report, section

TMP = Path(tempfile.mkdtemp(prefix="athena-clients-test-"))
if os.name == "nt":
    TMP = TMP.resolve()       # TEMP can be a short (8.3) name, which a program started there does not see


def fresh_home(name: str) -> tuple[Path, dict]:
    home = TMP / name
    (home / "bin").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("AI_CAD_KERNEL", "CODEX_HOME", "COPILOT_HOME")}
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
               PATH=str(home / "bin"))
    return home, env


def fake_claude(home: Path) -> Path:
    exe = home / "bin" / "claude"
    exe.write_text(f"#!/bin/sh\necho \"$PWD|$@\" >> {home / 'claude.log'}\n"
                   "[ \"$2\" = get ] && exit 1\nexit 0\n")
    exe.chmod(0o755)
    if os.name == "nt":
        (home / "bin" / "claude.py").write_text(
            "import os, sys\na = sys.argv[1:]\n"
            f"open({str(home / 'claude.log')!r}, 'a').write(os.getcwd() + '|' + ' '.join(a) + '\\n')\n"
            "sys.exit(1 if a[1:2] == ['get'] else 0)\n")
        (home / "bin" / "claude.cmd").write_text(
            f'@"{sys.executable}" "{home / "bin" / "claude.py"}" %*\n')
    return home / "claude.log"


def cli(env, *args, cwd=None):
    done = subprocess.run([sys.executable, str(ROOT / "athena_mcp.py"), *args],
                          capture_output=True, text=True, env=env, cwd=cwd, timeout=120)
    return done.returncode, done.stdout + done.stderr


SERVER = str(ROOT / "athena_mcp.py")

section("each client by name: the file its docs name, merged")
home, env = fresh_home("named")
cursor = home / ".cursor" / "mcp.json"
cursor.parent.mkdir(parents=True)
cursor.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}))
code, out = cli(env, "install", "--client", "cursor")
data = json.loads(cursor.read_text())
check("cursor: ~/.cursor/mcp.json gets athena under mcpServers, command and args",
      code == 0 and data["mcpServers"]["athena"] == {"command": sys.executable,
                                                    "args": [SERVER, "serve"]}, (code, out, data))
check("  ...the other server and the other key are kept, and a .bak holds the old file",
      data["mcpServers"]["other"] == {"command": "x"} and data["keep"] == 1
      and (cursor.parent / "mcp.json.bak").exists()
      and "athena" not in json.loads((cursor.parent / "mcp.json.bak").read_text())["mcpServers"])
check("  ...and it says where it wrote and suggests `try`",
      str(cursor) in out and "athena_mcp.py try" in out, out)
code, out = cli(env, "install", "--client", "cursor")
check("a second run replaces, never duplicates",
      code == 0 and "Replaced" in out and list(json.loads(cursor.read_text())["mcpServers"])
      == ["other", "athena"], out)

code, out = cli(env, "install", "--client", "vscode")
vscode = home / ".copilot" / "mcp-config.json"
v = json.loads(vscode.read_text()) if vscode.exists() else {}
check("vscode: ~/.copilot/mcp-config.json (the native Copilot file), with type stdio",
      code == 0 and v.get("mcpServers", {}).get("athena", {}).get("type") == "stdio"
      and v["mcpServers"]["athena"]["args"] == [SERVER, "serve"], (out, v))
check("  ...and never the deprecated .vscode/mcp.json", not (home / ".vscode").exists())
env_ch = {**env, "COPILOT_HOME": str(home / "copilot-elsewhere")}
code, out = cli(env_ch, "install", "--client", "vscode")
check("  ...COPILOT_HOME moves it, as the docs say",
      code == 0 and (home / "copilot-elsewhere" / "mcp-config.json").exists(), out)

code, out = cli(env, "install", "--client", "windsurf")
ws = home / ".codeium" / "windsurf" / "mcp_config.json"
check("windsurf: ~/.codeium/windsurf/mcp_config.json under mcpServers",
      code == 0 and ws.exists() and "athena" in json.loads(ws.read_text())["mcpServers"], out)

section("codex: config.toml merged as text, comments and tables kept")
codex = home / ".codex" / "config.toml"
codex.parent.mkdir(parents=True)
ORIGINAL = ('# my settings\nmodel = "o5"\n\n[mcp_servers.other]\ncommand = "x"\n'
            'args = ["a"]\n\n[mcp_servers.athena]\ncommand = "old"\n\n'
            '[mcp_servers.athena.env]\nX = "1"\n\n[profiles.fast]\nmodel = "mini"\n')
codex.write_text(ORIGINAL)
code, out = cli(env, "install", "--client", "codex")
text = codex.read_text()
parsed = tomllib.loads(text)
check("[mcp_servers.athena] holds this server's command and args, and only that",
      code == 0 and parsed["mcp_servers"]["athena"] == {"command": sys.executable,
                                                        "args": [SERVER, "serve"]}, (out, text))
check("  ...the old athena table and its env sub-table are gone, not doubled",
      text.count("[mcp_servers.athena") == 1 and 'command = "old"' not in text, text)
check("  ...the comment, model, other server and profile are kept",
      "# my settings" in text and parsed["model"] == "o5"
      and parsed["mcp_servers"].get("other") == {"command": "x", "args": ["a"]}
      and parsed["profiles"]["fast"]["model"] == "mini", text)
check("  ...and the old file is the .bak", (codex.parent / "config.toml.bak").exists()
      and (codex.parent / "config.toml.bak").read_text() == ORIGINAL)
env_cx = {**env, "CODEX_HOME": str(home / "codex-elsewhere")}
code, out = cli(env_cx, "install", "--client", "codex")
check("CODEX_HOME moves it", code == 0 and (home / "codex-elsewhere" / "config.toml").exists(), out)
inline = home / "inline"
inline.mkdir()
INLINE = '[mcp_servers]\nathena = { command = "mine" }\n'
(inline / "config.toml").write_text(INLINE)
code, out = cli({**env, "CODEX_HOME": str(inline)}, "install", "--client", "codex")
check("a server written as an inline table is refused and the file left as it was",
      code == 1 and "inline table" in out and (inline / "config.toml").read_text() == INLINE, out)

section("a file that does not parse is refused and left byte for byte")
for client, path, junk in (("cursor", cursor, "{ not json"),
                           ("codex", codex, "model = = broken\n")):
    path.write_text(junk)
    code, out = cli(env, "install", "--client", client)
    check(f"{client}: exit 1, says it does not parse, file unchanged",
          code == 1 and "left exactly as it is" in out and path.read_text() == junk, out)

section("--scope project: the project's own file, where the client has one")
proj = TMP / "proj"
proj.mkdir()
code, out = cli(env, "install", "--client", "cursor", "--scope", "project", "--project", str(proj))
check("cursor: <project>/.cursor/mcp.json",
      code == 0 and "athena" in json.loads((proj / ".cursor" / "mcp.json").read_text())["mcpServers"], out)
code, out = cli(env, "install", "--client", "vscode", "--scope", "project", cwd=str(proj))
check("vscode: <project>/.mcp.json at the workspace root (the current folder by default)",
      code == 0 and json.loads((proj / ".mcp.json").read_text())["mcpServers"]["athena"].get("type") == "stdio", out)
for client in ("windsurf", "codex"):
    code, out = cli(env, "install", "--client", client, "--scope", "project", "--project", str(proj))
    check(f"{client}: no project file, said, exit 2", code == 2 and "no project-level file" in out, out)
code, out = cli(env, "install", "--client", "claude-desktop", "--scope", "project", "--project", str(proj))
check("claude-desktop: not supported at any scope, said, exit 2",
      code == 2 and "not supported" in out, out)
log = fake_claude(home)
code, out = cli(env, "install", "--client", "claude-code", "--scope", "project", "--project", str(proj))
check("claude-code: `claude mcp add -s project`, run in the project folder",
      code == 0 and f"{proj}|mcp add -s project athena" in log.read_text(), log.read_text())

section("uninstall takes it out of every file and keeps the rest")
cursor.write_text(json.dumps({"mcpServers": {"other": {"command": "x"},
                                             "athena": {"command": "y"}}}))
codex.write_text(ORIGINAL)
code, out = cli(env, "uninstall")
check("cursor, vscode, windsurf and codex each say it was removed",
      code == 0 and all(str(p) in out for p in (cursor, vscode, ws, codex)), out)
check("  ...the other server is still in Cursor's file",
      json.loads(cursor.read_text())["mcpServers"] == {"other": {"command": "x"}})
after = tomllib.loads(codex.read_text())
check("  ...Codex keeps its other server, profile and comment, without athena",
      "athena" not in after["mcp_servers"] and after["profiles"]["fast"]["model"] == "mini"
      and "# my settings" in codex.read_text(), codex.read_text())
check("  ...and Claude Code was asked to remove it", "mcp remove athena -s user" in log.read_text())
code, out = cli(env, "uninstall")
check("a second uninstall finds nothing to remove and says nothing false",
      code == 0 and "Removed `athena` from /" not in out, out)

section("auto: registers with exactly the clients found, and says which")
home, env = fresh_home("auto")
(home / ".cursor").mkdir()
(home / ".codex").mkdir()
log = fake_claude(home)
code, out = cli(env, "install")
check("no flag means auto: Claude Code, Cursor and Codex found and registered",
      code == 0 and "Registered `athena` with: Claude Code, Cursor, Codex CLI." in out, out)
check("  ...their files are written, and the absent clients' are not",
      (home / ".cursor" / "mcp.json").exists() and (home / ".codex" / "config.toml").exists()
      and not (home / ".copilot").exists() and not (home / ".codeium").exists(), out)
check("  ...Claude Code got `claude mcp add -s user`", "mcp add -s user athena" in log.read_text())
check("  ...and it ends by suggesting `try`", "athena_mcp.py try" in out.rstrip().splitlines()[-1], out)
home, env = fresh_home("none")
code, out = cli(env, "install", "--client", "auto")
check("no client found: says so, names what it looked for, prints the entry, exits 1",
      code == 1 and "No MCP client was found" in out and "Cursor" in out
      and '"mcpServers"' in out and "try" not in out.split("No MCP")[0], out)
(home / ".cursor").mkdir()
(home / ".cursor" / "mcp.json").write_text("{ broken")
code, out = cli(env, "install")
check("a found client whose file is broken is named as NOT registered, exit 1",
      code == 1 and "NOT registered with: Cursor" in out
      and (home / ".cursor" / "mcp.json").read_text() == "{ broken", out)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=33))
