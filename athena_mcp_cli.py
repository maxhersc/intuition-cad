"""The command line of `athena_mcp.py`: `doctor`, `install` and `swarm`, and of
the installed `intuition-cad` command (PACKAGING.md), which adds `kernel`,
`update` and `uninstall` and registers itself as `intuition-cad` rather than `athena`.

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

import paths
import portable
import workspace
from mcp_stdio import main_stdio

ROOT = Path(__file__).resolve().parent
#: Run from an installed wheel (`uvx --from <wheel> intuition-cad`), not from a checkout.
INSTALLED = paths.is_installed(ROOT)
#: The name each registers under: a checkout keeps the name existing setups use.
NAME = "intuition-cad" if INSTALLED else "athena"
#: `--tools` (TOOL_SURFACE.md; `athena_mcp.TOOL_TIER`). Spelled here too: this
#: file must not import `athena_mcp` before `serve` (its import starts the work).
TOOL_SETS = ("core", "all")
TOOLS_HELP = ("which tools the server lists: core (the default for a person's server) or all "
              "(also the contract, the electrical record, studies, rewind/undo and web "
              "research; --dev and --run-dir list all unless this says otherwise; "
              "AI_CAD_TOOLS sets it too)")
DEV_NEEDS_CHECKOUT = ("--dev (the research tools) needs a checkout of the repository: "
                      "they read its benchmark and tests, which the installed package "
                      "does not carry.")


def _solver(name: str, exe) -> str | None:
    """Where `simulate("stress")` would find *name* (`gmsh`, `ccx`): the variable that names it,
    beside the kernel's program, else on PATH. Informational: a missing one only makes `stress`
    answer NOT MEASURED."""
    named = os.environ.get({"gmsh": "AI_CAD_GMSH", "ccx": "AI_CAD_CCX"}[name], "").strip()
    if named:
        return named if os.path.isfile(named) and os.access(named, os.X_OK) else None
    if exe:
        beside = Path(os.path.realpath(str(exe))).parent / portable.exe(name)
        if portable.runnable(beside):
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
    for module in ("dotenv", "rich"):
        try:
            __import__(module)
            line(True, f"package {module}")
        except ImportError:
            line(False, f"package {module}",
                 "reinstall: run the install command from the website again" if INSTALLED else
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
    try:
        import mujoco  # noqa: F401
        print("ok    package mujoco (`simulate motion` and the controller)")
    except ImportError:
        print("note  package mujoco not installed: `simulate motion` and the controller "
              "answer NOT MEASURED; everything else works"
              + (" (it has no wheel for this Python on an Intel Mac)"
                 if sys.platform == "darwin" and os.uname().machine == "x86_64" else ""))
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
    if INSTALLED:
        import intuition_cad
        import updates
        info = updates.latest(force=True) if updates.enabled() else None
        if info is None:
            print(f"note  Intuition CAD {intuition_cad.__version__} (update check off: "
                  "AI_CAD_UPDATE_CHECK=0)")
        elif info.get("error") and not info.get("version"):
            print(f"note  Intuition CAD {intuition_cad.__version__}; could not check for a "
                  f"newer release ({info['error']})")
        elif updates.newer(info, intuition_cad.__version__):
            print(f"note  Intuition CAD {intuition_cad.__version__}; {info['version']} is "
                  f"released: {updates.install_command(info)}")
        else:
            print(f"ok    Intuition CAD {intuition_cad.__version__}, the latest release")
    claude = shutil.which("claude")
    print(("ok    " if claude else "note  ")
          + (f"Claude Code at {claude}" if claude else
             "Claude Code (`claude`) not on PATH: `install --client print` "
             "gives the config for any other client"))
    if not bad and INSTALLED:
        print(f"\nRegister it with Claude Code: {_command('install')}\n"
              "Open Claude Code in the PROJECT folder: the server's start folder is the project.")
    elif not bad:
        # Windows' Python is `python` (or `py`); there is no `python3` there.
        py = "python" if portable.windows() else "python3"
        print("\nRegister it:\n"
              "  Claude Code     claude mcp add -s user athena -- "
              f"{sys.executable} {ROOT / 'athena_mcp.py'} serve   (or: {py} athena_mcp.py install)\n"
              f"  Claude Desktop  {py} athena_mcp.py install --client claude-desktop\n"
              f"  any other       {py} athena_mcp.py install --client print\n"
              "Open the client in the PROJECT folder: the server's start folder is the project.")
    print("\n" + ("Ready." if not bad else f"{bad} problem(s) above."))
    return 1 if bad else 0


def _entry(workspace_dir: str | None, dev: bool, spec: str | None = None,
           tools: str | None = None) -> dict:
    """The command a client runs. A checkout: this Python on this checkout's
    `athena_mcp.py`. An installed copy: `uvx --from <spec> intuition-cad serve`,
    pinned to this version's wheel on its GitHub release unless `spec` says
    otherwise (a wheel's path, for a test), so the server never changes under a
    project unasked; without `uvx`
    on PATH, this environment's Python with `-m intuition_cad`. *tools* (`core`
    or `all`, TOOL_SURFACE.md) is passed on as `--tools` when given; left out,
    the server lists the core set."""
    tools_args = ["--tools", tools] if tools else []
    if INSTALLED:
        import intuition_cad
        uvx = shutil.which("uvx")
        if uvx:
            args = ["--from", spec or intuition_cad.wheel_url(),
                    "intuition-cad", "serve"]
            command = "uvx"
        else:
            args = ["-m", "intuition_cad", "serve"]
            command = sys.executable
        if workspace_dir:
            args += ["--workspace", str(Path(workspace_dir).expanduser().resolve())]
        return {"command": command, "args": args + tools_args}
    args = [str(ROOT / "athena_mcp.py"), "serve"]
    if workspace_dir:
        args += ["--workspace", str(Path(workspace_dir).expanduser().resolve())]
    if dev:
        args.append("--dev")
    return {"command": sys.executable, "args": args + tools_args}


def _kernel_first(no_kernel: bool) -> int:
    """An installed copy fetches the kernel when this machine has none."""
    import kernel_client
    if kernel_client.find_kernel() is not None or no_kernel:
        return 0
    import kernel_fetch
    try:
        kernel_fetch.fetch()
    except kernel_fetch.FetchError as exc:
        print(f"The CAD kernel could not be installed: {exc}")
        return 1
    return 0


def _athena_notice(claude: str) -> None:
    """Say, never act, when a checkout's `athena` registration is still there."""
    got = subprocess.run([claude, "mcp", "get", "athena"], capture_output=True, text=True)
    if got.returncode == 0:
        print("Note: Claude Code also has a server named `athena` (an install from a "
              "checkout). Both would be offered in every project. To remove it:\n"
              "  claude mcp remove athena -s user")


def install(client: str, workspace_dir: str | None, dev: bool,
            name: str = NAME, spec: str | None = None, no_kernel: bool = False,
            tools: str | None = None) -> int:
    if INSTALLED:
        if dev:
            print(DEV_NEEDS_CHECKOUT)
            return 2
        if client != "print" and _kernel_first(no_kernel):
            return 1
    entry = _entry(workspace_dir, dev, spec, tools)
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
        if done.returncode == 0 and INSTALLED:
            _athena_notice(claude)
        if done.returncode == 0:
            print(f"Added `{name}` to Claude Code (user scope). Open Claude Code in your "
                  "PROJECT folder (the server's start folder is the project; no API key "
                  f"is needed), restart it, then try: \"use {name}: init this project, then "
                  "write parts/cube.py, a 40 mm cube, and build it\". By hand: "
                  f"claude mcp add -s user {name} -- {entry['command']} "
                  + " ".join(entry["args"]))
            if not tools and not dev:
                print("It lists the core tools; install again with --tools all for the "
                      "contract, electrical, study, rewind/undo and web research tools too.")
            if INSTALLED:
                print(f"Check this machine any time: {_command('doctor')}")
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
        if portable.system() == "linux":
            print("Off macOS this is ~/.config/Claude, where an Electron app named Claude "
                  "keeps its settings (not verified: no Claude Desktop on this system has been seen to "
                  "read it, docs/LINUX.md). If yours reads another file, use "
                  "--client print and paste the entry there.")
        return 0
    print(f"Unknown client {client!r}.")
    return 2


def uninstall(remove_kernel: bool) -> int:
    """Take the registration out of Claude Code, and the kernel only when asked.
    Designs and project folders are never touched."""
    claude = shutil.which("claude")
    code = 0
    if claude:
        done = subprocess.run([claude, "mcp", "remove", NAME, "-s", "user"],
                              capture_output=True, text=True)
        print(f"Removed `{NAME}` from Claude Code." if done.returncode == 0 else
              f"Claude Code has no server named `{NAME}` (user scope).")
    else:
        print("Claude Code (`claude`) is not on PATH; nothing was unregistered.")
        code = 1
    import kernel_fetch
    if remove_kernel:
        if not kernel_fetch.remove():
            print(f"No kernel this command installed was found in {kernel_fetch.kernel_home()}.")
    else:
        print(f"The CAD kernel was left in {kernel_fetch.kernel_home()}; "
              f"`{_command('uninstall --kernel')}` removes it. Designs and project "
              "folders are never touched.")
    return code


def _command(sub: str) -> str:
    import intuition_cad
    return intuition_cad.command(sub)


def update() -> int:
    """Ask for the latest release now and, when it is newer, run ITS install
    through uvx, so the new version registers itself and does whatever else
    its install needs. Says when this is already the latest."""
    if not INSTALLED:
        print("This is a checkout: update it with git.")
        return 2
    import intuition_cad
    import updates
    info = updates.latest(force=True)
    if info is None or (info.get("error") and not info.get("version")):
        print(f"Could not ask GitHub for the latest release: "
              f"{(info or {}).get('error', 'the check is off (AI_CAD_UPDATE_CHECK=0)')}")
        return 1
    if not updates.newer(info, intuition_cad.__version__):
        print(f"Intuition CAD {intuition_cad.__version__} is the latest release.")
        return 0
    uvx = shutil.which("uvx")
    if not uvx:
        print(f"Intuition CAD {info['version']} is released. uvx is not on PATH; run:\n  "
              + updates.install_command(info))
        return 1
    print(f"Installing Intuition CAD {info['version']} (this is {intuition_cad.__version__})"
          + (f": {info['notes'][0]}" if info.get("notes") else ""))
    return subprocess.run([uvx, "--from", info["url"], "intuition-cad", "install"]).returncode


def kernel(replace: bool) -> int:
    import kernel_fetch
    try:
        kernel_fetch.fetch(replace=replace)
    except kernel_fetch.FetchError as exc:
        print(exc)
        return 1
    return 0


def desktop_config() -> Path:
    """Claude Desktop's config file: macOS's own place; on Windows
    `%APPDATA%\\Claude\\claude_desktop_config.json` (the place MCP's own
    documentation names; not verified on a Windows machine, docs/WINDOWS.md);
    else `~/.config/Claude` (Electron's settings folder; not verified,
    docs/LINUX.md)."""
    plat = portable.system()
    if plat == "darwin":
        return (Path.home() / "Library" / "Application Support" / "Claude"
                / "claude_desktop_config.json")
    if plat == "win32":
        roaming = os.environ.get("APPDATA", "").strip()
        base = Path(roaming) if roaming else Path.home() / "AppData" / "Roaming"
        return base / "Claude" / "claude_desktop_config.json"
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


def main(argv: list[str] | None = None, prog: str = "athena_mcp.py",
         version: str | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # A client launching `python3 athena_mcp.py` with no words means `serve`.
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        argv = ["serve"] + argv
    parser = argparse.ArgumentParser(prog=prog, description="Intuition CAD as an MCP server.")
    if version:
        parser.add_argument("--version", action="version", version=f"{prog} {version}")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="speak MCP on stdin/stdout")
    serve.add_argument("--workspace", help="this worker's own folder")
    serve.add_argument("--dev", action="store_true", help="add the research tools")
    serve.add_argument("--run-dir", help="write the finished part and joints here "
                                         "(for a benchmark runner; no tool exposes it)")
    serve.add_argument("--tools", choices=TOOL_SETS, help=TOOLS_HELP)
    doc = sub.add_parser("doctor", help="check this machine can serve and what the project has")
    doc.add_argument("--project", help="the project folder to look at (default: the current one)")
    inst = sub.add_parser("install", help="register the server with a client")
    inst.add_argument("--client", default="claude-code",
                      choices=["claude-code", "claude-desktop", "print"])
    inst.add_argument("--workspace")
    inst.add_argument("--dev", action="store_true")
    inst.add_argument("--tools", choices=TOOL_SETS, help=TOOLS_HELP)
    if INSTALLED:
        inst.add_argument("--spec", help="what `uvx --from` installs the server from "
                                         "(default: this version's wheel on its GitHub release)")
        inst.add_argument("--no-kernel", action="store_true",
                          help="do not download the CAD kernel")
    ker = sub.add_parser("kernel", help="download FreeCAD, Intuition CAD's CAD kernel")
    ker.add_argument("--replace", action="store_true",
                     help="download it again even if it is installed")
    sub.add_parser("update", help="install the latest release, if it is newer")
    un = sub.add_parser("uninstall", help="remove the registration from Claude Code")
    un.add_argument("--kernel", action="store_true", help="also delete the downloaded kernel")
    sw = sub.add_parser("swarm", help="one config per worker, each its own workspace")
    sw.add_argument("--root", required=True)
    sw.add_argument("--count", type=int, required=True)
    sw.add_argument("--out", help="also write all of them as one file")
    sw.add_argument("--no-dev", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "serve":
        if INSTALLED and args.dev:
            print(DEV_NEEDS_CHECKOUT, file=sys.stderr)
            return 2
        import athena_mcp
        return main_stdio(athena_mcp.AthenaServer(dev=args.dev, tools=args.tools))
    if args.command == "doctor":
        return doctor(args.project)
    if args.command == "install":
        return install(args.client, args.workspace, args.dev,
                       spec=getattr(args, "spec", None),
                       no_kernel=getattr(args, "no_kernel", False), tools=args.tools)
    if args.command == "kernel":
        return kernel(args.replace)
    if args.command == "uninstall":
        return uninstall(args.kernel)
    if args.command == "update":
        return update()
    return swarm(args.root, args.count, args.out, not args.no_dev)

