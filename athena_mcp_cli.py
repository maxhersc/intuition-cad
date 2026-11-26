"""The command line of `athena_mcp.py`: `doctor`, `install` and `swarm`.

Kept out of `athena_mcp.py` because that file's stdout belongs to the protocol
(`test_athena_mcp` pins that nothing in it prints), and these commands exist to
print. `serve` is the one that speaks MCP and prints nothing.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import workspace
from mcp_stdio import main_stdio

ROOT = Path(__file__).resolve().parent


def doctor() -> int:
    """Say, in one line each, whether this machine can serve. Exit 0 if so."""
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
    claude = shutil.which("claude")
    print(("ok    " if claude else "note  ")
          + (f"Claude Code at {claude}" if claude else
             "Claude Code (`claude`) not on PATH: `install --client print` "
             "gives the config for any other client"))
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
            print(f"Added `{name}` to Claude Code (user scope). Restart "
                  "Claude Code, then try: \"use athena to build a 40 mm cube\".")
        return done.returncode
    if client == "claude-desktop":
        target = (Path.home() / "Library" / "Application Support" / "Claude"
                  / "claude_desktop_config.json")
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
        print(f"Wrote `{name}` into {target} (a .bak copy beside it). "
              "Restart Claude Desktop.")
        return 0
    print(f"Unknown client {client!r}.")
    return 2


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
    sub.add_parser("doctor", help="check this machine can serve")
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
        return doctor()
    if args.command == "install":
        return install(args.client, args.workspace, args.dev)
    return swarm(args.root, args.count, args.out, not args.no_dev)

