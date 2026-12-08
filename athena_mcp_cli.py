"""The command line of `athena_mcp.py`: `doctor`, `install` and `swarm`.

The server's start folder IS the project (Claude Code starts it in the folder it
was opened in), and it needs NO API KEY: the client's own model is the
intelligence. `doctor` says whether this machine can serve and what the project
folder has; `install` registers the server with a client.

Kept out of `athena_mcp.py` because that file's stdout belongs to the protocol
(`test_athena_mcp` pins that nothing in it prints), and these commands exist to
print. `serve` is the one that speaks MCP and prints nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import workspace
from mcp_stdio import main_stdio

ROOT = Path(__file__).resolve().parent


def _solver(name: str, exe) -> str | None:
    """Where `simulate("stress")` would find *name* (`gmsh`, `ccx`): the variable that names it,
    beside the kernel's program, else on PATH. Informational: a missing one only makes `stress`
    answer NOT MEASURED."""
    named = os.environ.get({"gmsh": "AI_CAD_GMSH", "ccx": "AI_CAD_CCX"}[name], "").strip()
    if named:
        return named if os.path.isfile(named) and os.access(named, os.X_OK) else None
    if exe:
        beside = Path(os.path.realpath(str(exe))).parent / name
        if beside.is_file() and os.access(beside, os.X_OK):
            return str(beside)
    return shutil.which(name)


def doctor(project: str | None = None) -> int:
    """Say, in one line each, whether this machine can serve and what the project folder
    has. Exit 0 if it can; `note` lines are information and never a failure."""
    bad = 0

    def line(ok: bool, text: str, fix: str = "") -> None:
        nonlocal bad
        bad += not ok
        print(("ok    " if ok else "FAIL  ") + text + (f"\n      -> {fix}" if fix and not ok else ""))

    line(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}",
         "Python 3.10 or newer")
    for module in ("anthropic", "openai", "dotenv", "rich"):
        try:
            __import__(module)
            line(True, f"package {module}")
        except ImportError:
            line(False, f"package {module}",
                 f"{sys.executable} -m pip install -r {ROOT / 'requirements.txt'}")
    import kernel_client
    exe = kernel_client.find_kernel()
    line(exe is not None, f"CAD kernel {exe}" if exe else "CAD kernel",
         kernel_client.install_hint())
    if exe is not None:
        try:
            import llm
            llm.ensure_fusion_ready()
            reply = llm.get_fusion_state(timeout=60)
            line(bool(reply.get("state") is not None),
                 "kernel starts and answers")
        except Exception as exc:   # noqa: BLE001 — say it, do not raise
            line(False, f"kernel starts and answers ({exc})",
                 "see the kernel log named above")
    for tool in ("gmsh", "ccx"):
        found = _solver(tool, exe)
        print(("ok    " if found else "note  ")
              + (f"{tool} at {found} (`simulate stress`)" if found else
                 f"{tool} not found beside the kernel or on PATH: `simulate stress` will answer "
                 f"NOT MEASURED; everything else works"))
    folder = Path(project or os.getcwd()).expanduser().resolve()
    has_parts = (folder / "parts").is_dir()
    print(("ok    " if has_parts else "note  ")
          + (f"project folder {folder} has parts/" if has_parts else
             f"project folder {folder} has no parts/ yet: the server started there treats it as "
             f"the project; the `init` tool lays it out"))
    for name, what in (("assemblies", "assemblies/"), ("interfaces.json", "the contract"),
                       ("electrical.json", "the electrical record"), ("project.toml", "project.toml")):
        if (folder / name).exists():
            print(f"ok    {folder.name}/{what} present")
    print("note  no API key is needed: the client's own model is the intelligence and no tool "
          "calls a model")
    claude = shutil.which("claude")
    print(("ok    " if claude else "note  ")
          + (f"Claude Code at {claude}" if claude else
             "Claude Code (`claude`) not on PATH: `install --client print` "
             "gives the config for any other client"))
    if not bad:
        print("\nRegister it:\n"
              "  Claude Code     claude mcp add -s user athena -- "
              f"{sys.executable} {ROOT / 'athena_mcp.py'} serve   (or: python3 athena_mcp.py install)\n"
              "  Claude Desktop  python3 athena_mcp.py install --client claude-desktop\n"
              "  any other       python3 athena_mcp.py install --client print\n"
              "Open the client in the PROJECT folder: the server's start folder is the project.")
    print("\n" + ("Ready." if not bad else f"{bad} problem(s) above."))
    return 1 if bad else 0


def _entry(workspace_dir: str | None, dev: bool) -> dict:
    args = [str(ROOT / "athena_mcp.py"), "serve"]
    if workspace_dir:
        args += ["--workspace", str(Path(workspace_dir).expanduser().resolve())]
    if dev:
        args.append("--dev")
    return {"command": sys.executable, "args": args}


def install(client: str, workspace_dir: str | None, dev: bool,
            name: str = "athena") -> int:
    entry = _entry(workspace_dir, dev)
    config = {"mcpServers": {name: entry}}
    if client == "print":
        print(json.dumps(config, indent=2))
        return 0
    if client == "claude-code":
        claude = shutil.which("claude")
        if not claude:
            print("Claude Code (`claude`) is not on PATH. The config for any "
                  "client:\n" + json.dumps(config, indent=2))
            return 1
        subprocess.run([claude, "mcp", "remove", name, "-s", "user"],
                       capture_output=True)
        done = subprocess.run([claude, "mcp", "add", "-s", "user", name, "--",
                               entry["command"], *entry["args"]])
        if done.returncode == 0:
            print(f"Added `{name}` to Claude Code (user scope). Open Claude Code in your "
                  "PROJECT folder (the server's start folder is the project; no API key "
                  "is needed), restart it, then try: \"use athena: init this project, then "
                  "write parts/cube.py, a 40 mm cube, and build it\". By hand: "
                  f"claude mcp add -s user {name} -- {entry['command']} "
                  + " ".join(entry["args"]))
        return done.returncode
    if client == "claude-desktop":
        target = desktop_config()
        try:
            current = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
        except ValueError:
            print(f"{target} is not valid JSON; fix or move it first.")
            return 1
        if target.exists():
            shutil.copy2(target, target.with_name(target.name + ".bak"))
        current.setdefault("mcpServers", {})[name] = entry
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote `{name}` into {target} (a .bak copy beside it). Restart Claude "
              "Desktop. Whichever folder Claude Desktop starts the server in becomes the "
              "project (not verified here which that is); Claude Code starts it in the "
              "folder you opened, which is the better fit.")
        if sys.platform != "darwin":
            print("Off macOS this is ~/.config/Claude, where an Electron app named Claude "
                  "keeps its settings (not verified: no Claude Desktop on this system has been seen to "
                  "read it, docs/LINUX.md). If yours reads another file, use "
                  "--client print and paste the entry there.")
        return 0
    print(f"Unknown client {client!r}.")
    return 2


def desktop_config() -> Path:
    """Claude Desktop's config file: macOS's own place, else `~/.config/Claude`
    (Electron's settings folder off macOS; not verified, docs/LINUX.md)."""
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "Claude"
                / "claude_desktop_config.json")
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def swarm(root: str, count: int, out: str | None, dev: bool) -> int:
    try:
        config = workspace.swarm_config(root, count, python=sys.executable,
                                        script=ROOT / "athena_mcp.py", dev=dev)
    except ValueError as exc:
        print(exc)
        return 2
    for name, entry in config["mcpServers"].items():
        single = {"mcpServers": {name: entry}}
        target = Path(root).expanduser().resolve() / f"{name[len('athena-'):]}.mcp.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(single, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {count} config(s) (<worker>.mcp.json) in "
          f"{Path(root).expanduser().resolve()}. Give each agent its own, e.g.\n"
          f"  claude -p --mcp-config {Path(root).expanduser().resolve()}/w1.mcp.json "
          "--strict-mcp-config \"...\"")
    if out:
        Path(out).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # A client launching `python3 athena_mcp.py` with no words means `serve`.
    if not argv or argv[0].startswith("-"):
        argv = ["serve"] + argv
    parser = argparse.ArgumentParser(prog="athena_mcp.py", description="Intuition CAD as an MCP server.")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="speak MCP on stdin/stdout")
    serve.add_argument("--workspace", help="this worker's own folder")
    serve.add_argument("--dev", action="store_true", help="add the research tools")
    serve.add_argument("--run-dir", help="write the finished part and joints here "
                                         "(for a benchmark runner; no tool exposes it)")
    doc = sub.add_parser("doctor", help="check this machine can serve and what the project has")
    doc.add_argument("--project", help="the project folder to look at (default: the current one)")
    inst = sub.add_parser("install", help="register the server with a client")
    inst.add_argument("--client", default="claude-code",
                      choices=["claude-code", "claude-desktop", "print"])
    inst.add_argument("--workspace")
    inst.add_argument("--dev", action="store_true")
    sw = sub.add_parser("swarm", help="one config per worker, each its own workspace")
    sw.add_argument("--root", required=True)
    sw.add_argument("--count", type=int, required=True)
    sw.add_argument("--out", help="also write all of them as one file")
    sw.add_argument("--no-dev", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "serve":
        import athena_mcp
        return main_stdio(athena_mcp.AthenaServer(dev=args.dev))
    if args.command == "doctor":
        return doctor(args.project)
    if args.command == "install":
        return install(args.client, args.workspace, args.dev)
    return swarm(args.root, args.count, args.out, not args.no_dev)

