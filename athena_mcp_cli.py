"""The command line of `athena_mcp.py`: `doctor`, `install`, `uninstall`, `try`
and `swarm`, and of the installed `intuition-cad` command (PACKAGING.md), which
adds `kernel` and `update` and registers itself as `intuition-cad` rather than
`athena`.

`install --client` names one client (Claude Code through `claude mcp add`;
Cursor, VS Code, Windsurf and Codex by merging into their own config file,
`mcp_clients.py`), `print` prints the entry, and `auto`, the default, registers
with every client found on this machine and says which. Claude Desktop is not
offered (the owner, 2026-12-14: Intuition CAD is for coding harnesses, which
edit the project's files themselves); `uninstall` still takes an entry an
earlier version wrote out of its config.
`try` (`first_run.py`) builds a sample part through the real server.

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
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import mcp_clients
import paths
import portable
import telemetry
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


def _slicer() -> tuple[str | None, str]:
    """(where `simulate("print", slicer=true)` would find a slicer, or None and why not).
    Looked for, never run."""
    import print_settings
    return print_settings.slicer.find()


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
    found, why = _slicer()
    print(f"ok    slicer at {found} (`simulate print` with slicer: true)" if found else
          f"note  {why}. `simulate print` with slicer: true will answer NOT MEASURED; "
          "everything else works")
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
             f"the project; designs go in parts/<name>.py"))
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
        why = updates.why_manual()
        print("note  automatic updates " + (f"off: {why}" if why else
              "on (a newer release is installed for the next session); "
              "`intuition-cad auto-update off` stops them"))
        telemetry.show_notice()
        why = telemetry.why_off()
        print("note  anonymous usage counts " + (f"off: {why}" if why else
              "on (PRIVACY.md); `intuition-cad telemetry off` stops them"))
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
              "  Cursor, VS Code, Windsurf, Codex   --client cursor | vscode | windsurf | codex\n"
              f"  every client found here   {py} athena_mcp.py install\n"
              f"  any other       {py} athena_mcp.py install --client print\n"
              "Open the client in the PROJECT folder: the server's start folder is the project.")
    print("\n" + ("Ready." if not bad else f"{bad} problem(s) above."))
    return 1 if bad else 0


def _find_uvx() -> str | None:
    """uvx's full path, or None. Off PATH it is looked for beside the `uv` that
    started this process (uv names itself in `UV`), and where uv's own installer
    puts it. A link is kept as it is: Homebrew's outlives an upgrade, the file
    it points at does not."""
    found = shutil.which("uvx")
    if found:
        return os.path.abspath(found)
    beside = [Path(os.environ["UV"]).parent] if os.environ.get("UV") else []
    for folder in (*beside, Path.home() / ".local" / "bin"):
        if os.access(folder / "uvx", os.X_OK):
            return os.path.abspath(folder / "uvx")
    return None


def _entry(workspace_dir: str | None, dev: bool, spec: str | None = None,
           tools: str | None = None, scope: str = "user") -> dict:
    """The command a client runs. A checkout: this Python on this checkout's
    `athena_mcp.py`. An installed copy: `uvx --from <spec> intuition-cad serve`,
    pinned to this version on PyPI (`intuition-cad==<version>`) unless `spec`
    says otherwise (a wheel's path, for a test), so the server never changes under a
    project unasked; without `uvx`, this environment's Python with `-m
    intuition_cad`. `uvx` is named by its full path, because an app opened from
    the Dock does not have the shell's PATH; at project scope it stays `uvx`,
    since that file is shared with people whose uvx is elsewhere. *tools* (`core`
    or `all`, TOOL_SURFACE.md) is passed on as `--tools` when given; left out,
    the server lists the core set."""
    tools_args = ["--tools", tools] if tools else []
    if INSTALLED:
        import intuition_cad
        uvx = _find_uvx()
        if uvx:
            args = ["--from", spec or intuition_cad.pinned(),
                    "intuition-cad", "serve"]
            command = "uvx" if scope == "project" else uvx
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


#: What `install --client claude-desktop` says (the owner, 2026-12-14).
DESKTOP_UNSUPPORTED = (
    "Claude Desktop is not supported: Intuition CAD is for coding harnesses (Claude Code, "
    "Cursor, VS Code, Windsurf, Codex), which write the project's design files with their "
    "own tools. Nothing was written. `--client print` prints the entry for any other client.")


def install(client: str, workspace_dir: str | None, dev: bool,
            name: str = NAME, spec: str | None = None, no_kernel: bool = False,
            tools: str | None = None, scope: str = "user",
            project: str | None = None) -> int:
    if client == "auto":
        return install_auto(workspace_dir, dev, name, spec, no_kernel, scope, project, tools)
    if client == "claude-desktop":
        print(DESKTOP_UNSUPPORTED)
        return 2
    if scope == "project" and client in ("windsurf", "codex"):
        print(f"{mcp_clients.LABELS[client]} has no project-level file this command writes; "
              "use --scope user (the default).")
        return 2
    if INSTALLED:
        if dev:
            print(DEV_NEEDS_CHECKOUT)
            return 2
        if client != "print" and _kernel_first(no_kernel):
            return 1
    entry = _entry(workspace_dir, dev, spec, tools, scope)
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
        where = _claude_cwd(scope, project)
        subprocess.run([claude, "mcp", "remove", name, "-s", scope],
                       capture_output=True, cwd=where)
        done = subprocess.run([claude, "mcp", "add", "-s", scope, name, "--",
                               entry["command"], *entry["args"]], cwd=where)
        if done.returncode == 0 and INSTALLED:
            _athena_notice(claude)
        if done.returncode == 0:
            print(f"Added `{name}` to Claude Code ({scope} scope). Open Claude Code in your "
                  "PROJECT folder (the server's start folder is the project; no API key "
                  f"is needed), restart it, then try: \"use {name}: write parts/cube.py, "
                  "a 40 mm cube, and build it\". By hand: "
                  f"claude mcp add -s {scope} {name} -- {shlex.quote(entry['command'])} "
                  + " ".join(entry["args"]))
            if not tools and not dev:
                print("It lists the core tools; install again with --tools all for the "
                      "contract, electrical, study, rewind/undo and web research tools too.")
            if INSTALLED:
                print(f"Check this machine any time: {_command('doctor')}")
        return done.returncode
    if client in mcp_clients.FILE_CLIENTS:
        return _install_file(client, name, entry, scope, project)
    print(f"Unknown client {client!r}.")
    return 2


def _claude_cwd(scope: str, project: str | None) -> str | None:
    """`claude mcp add -s project` writes the `.mcp.json` of the folder it runs in."""
    return str(_project(project)) if scope == "project" else None


def _project(project: str | None) -> Path:
    return Path(project or os.getcwd()).expanduser().resolve()


def _install_file(client: str, name: str, entry: dict, scope: str,
                  project: str | None) -> int:
    """Register with a client that is a file to edit (`mcp_clients.py`)."""
    t = mcp_clients.target(client, scope, _project(project))
    label = mcp_clients.LABELS[client]
    if t is None:
        print(f"{label} has no project-level file this command writes; use --scope user "
              "(the default).")
        return 2
    try:
        print(mcp_clients.register(t, name, entry))
    except mcp_clients.ConfigError as exc:
        print(exc)
        return 1
    print(f"Restart {label} (or reload its MCP servers). "
          + mcp_clients.start_folder_note(client))
    return 0


def detect(scope: str = "user") -> list[tuple[str, str]]:
    """(client, why it looks installed) for each client found on this machine.
    Claude Code by `claude` on PATH, the rest by `mcp_clients.present`. At project scope only the clients that read a
    project file are offered."""
    found = []
    claude = shutil.which("claude")
    if claude:
        found.append(("claude-code", f"`claude` at {claude}"))
    for client in mcp_clients.FILE_CLIENTS:
        why = mcp_clients.present(client)
        if why and (scope == "user" or mcp_clients.target(client, scope) is not None):
            found.append((client, why))
    return found


def install_auto(workspace_dir: str | None, dev: bool, name: str, spec: str | None,
                 no_kernel: bool, scope: str, project: str | None,
                 tools: str | None = None) -> int:
    """Register with every client this machine has, and say which."""
    if INSTALLED and dev:
        print(DEV_NEEDS_CHECKOUT)
        return 2
    found = detect(scope)
    if not found:
        looked = ", ".join(mcp_clients.LABELS[c] for c in ("claude-code", *mcp_clients.FILE_CLIENTS))
        print(f"No MCP client was found on this machine (looked for {looked}). "
              "Name one with --client, or paste this into your client's MCP config:\n"
              + json.dumps({"mcpServers": {name: _entry(workspace_dir, dev, spec, tools, scope)}}, indent=2))
        return 1
    if INSTALLED and _kernel_first(no_kernel):
        return 1
    print("Found: " + "; ".join(f"{mcp_clients.LABELS[c]} ({why})" for c, why in found))
    done, failed = [], []
    for client, _ in found:
        print(f"\n== {mcp_clients.LABELS[client]}")
        code = install(client, workspace_dir, dev, name, spec, no_kernel=True,
                       tools=tools, scope=scope, project=project)
        (done if code == 0 else failed).append(mcp_clients.LABELS[client])
    print("\nRegistered `" + name + "` with: " + (", ".join(done) or "none")
          + (f". NOT registered with: {', '.join(failed)} (said above)." if failed else "."))
    return 0 if done and not failed else 1


def uninstall(remove_kernel: bool, scope: str = "user", project: str | None = None) -> int:
    """Take the registration out of Claude Code and every client file this
    command writes, and the kernel only when asked. Designs and project folders
    are never touched."""
    claude = shutil.which("claude")
    code = 0
    if claude:
        done = subprocess.run([claude, "mcp", "remove", NAME, "-s", scope],
                              capture_output=True, text=True, cwd=_claude_cwd(scope, project))
        print(f"Removed `{NAME}` from Claude Code." if done.returncode == 0 else
              f"Claude Code has no server named `{NAME}` ({scope} scope).")
    else:
        print("Claude Code (`claude`) is not on PATH; it was not asked.")
    code = max(code, _uninstall_files(scope, project))
    import kernel_fetch
    if remove_kernel:
        if not kernel_fetch.remove():
            print(f"No kernel this command installed was found in {kernel_fetch.kernel_home()}.")
    else:
        print(f"The CAD kernel was left in {kernel_fetch.kernel_home()}; "
              f"`{_command('uninstall --kernel') if INSTALLED else 'python3 athena_mcp.py uninstall --kernel'}` removes it. Designs and project "
              "folders are never touched.")
    return code


def _uninstall_files(scope: str, project: str | None) -> int:
    """Take `NAME` out of each client file this command writes (Claude
    Desktop's included, at user scope). Says each; a file it will not edit is
    said and left, and makes the exit 1."""
    code = 0
    targets = [mcp_clients.target(c, scope, _project(project))
               for c in mcp_clients.FILE_CLIENTS]
    if scope == "user":
        targets.append(mcp_clients.Target("claude-desktop", desktop_config(), "json",
                                          "mcpServers", False))
    for t in targets:
        if t is None:
            continue
        try:
            said = mcp_clients.unregister(t, NAME)
        except mcp_clients.ConfigError as exc:
            print(exc)
            code = 1
            continue
        if said:
            print(said)
    return code


def _try_hint() -> str:
    return ("See it work before you ask for anything: "
            + (_command("try") if INSTALLED else "python3 athena_mcp.py try")
            + " builds a sample part through the real server, as your client "
            "would, and says how long it took and where the files are.")


def _command(sub: str) -> str:
    import intuition_cad
    return intuition_cad.command(sub)


def _claude_user_entry() -> dict | None:
    """What Claude Code has for `NAME` at user scope, read from its own file
    (`claude mcp get` starts the server to check it). Never written here."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    path = (Path(folder).expanduser() if folder else Path.home()) / ".claude.json"
    return mcp_clients.read_entry(
        mcp_clients.Target("claude-code", path, "json", "mcpServers", True), NAME)


def registrations(scopes=("user", "project")) -> tuple[list[tuple[str, object, dict]], list[str]]:
    """([(where in words, its file's target or None for Claude Code, entry)],
    the files that could not be read): each place `NAME` is registered, at user
    scope and (with `project` in *scopes*) in the current folder's own files."""
    found, unread, seen = [], [], set()
    try:
        entry = _claude_user_entry()
        if entry:
            found.append((mcp_clients.LABELS["claude-code"], None, entry))
    except (mcp_clients.ConfigError, OSError) as exc:
        unread.append(str(exc))
    for scope in scopes:
        for client in mcp_clients.FILE_CLIENTS:
            t = mcp_clients.target(client, scope)
            if t is None or t.path in seen:
                continue
            seen.add(t.path)
            try:
                entry = mcp_clients.read_entry(t, NAME)
            except (mcp_clients.ConfigError, OSError) as exc:
                unread.append(str(exc))
                continue
            if entry:
                found.append((mcp_clients.LABELS[client] if scope == "user" else str(t.path),
                              t, entry))
    return found, unread


#: How an entry names the version it runs: a requirement, `uvx`'s `@`, or a wheel.
_PINNED = re.compile(r"intuition-cad(?:==|@)(\d+\.\d+\.\d+)$"
                     r"|.*intuition_cad-(\d+\.\d+\.\d+)-py3-none-any\.whl$")


def entry_version(entry: dict) -> tuple[int, str] | None:
    """(which of the entry's `args` names its version, that version), or None."""
    for i, arg in enumerate(entry.get("args") or []):
        m = _PINNED.match(str(arg))
        if m:
            return i, m.group(1) or m.group(2)
    return None


def _uvx_for(t, entry: dict):
    """The command *entry* should run. A user-scope entry that says only `uvx`,
    or the path of a uvx that is gone, gets the full path of the one here; a
    project's shared file and any other command are left as they are."""
    command = entry.get("command")
    path = Path(str(command))
    own = t is None or any(u is not None and u.path == t.path for u in
                           (mcp_clients.target(c) for c in mcp_clients.FILE_CLIENTS))
    if own and (command == "uvx"
                or (path.name in ("uvx", "uvx.exe") and path.is_absolute() and not path.exists())):
        return _find_uvx() or command
    return command


def _move_to_this_version(t, entry: dict, at: int) -> int:
    """Register *entry* again with only its version and the path of uvx changed
    (`_uvx_for`), so the person's own options (`--tools`, `--workspace`, `env`)
    stay."""
    import intuition_cad
    args = list(entry["args"])
    args[at] = (f"{intuition_cad.PACKAGE}@{intuition_cad.__version__}"
                if args[at].startswith(intuition_cad.PACKAGE + "@") else intuition_cad.pinned())
    new = {**entry, "command": _uvx_for(t, entry), "args": args}
    if t is not None:
        try:
            print(mcp_clients.register(t, NAME, new))
        except (mcp_clients.ConfigError, OSError) as exc:
            print(exc)
            return 1
        return 0
    claude = shutil.which("claude")
    if not claude:
        print("Claude Code (`claude`) is not on PATH, so its entry was not changed.")
        return 1

    def add(what: dict) -> subprocess.CompletedProcess:
        # As an argument, not on stdin, which Claude Code refuses inside a session.
        return subprocess.run([claude, "mcp", "add-json", "-s", "user", NAME, json.dumps(what)],
                              capture_output=True, text=True)
    subprocess.run([claude, "mcp", "remove", NAME, "-s", "user"], capture_output=True)
    done = add(new)
    if done.returncode == 0:
        return 0
    # An older Claude Code may not have `add-json`; `add` puts the command back.
    back = add(entry).returncode == 0 or subprocess.run(
        [claude, "mcp", "add", "-s", "user", NAME, "--", str(entry.get("command")),
         *map(str, entry["args"])], capture_output=True).returncode == 0
    print(f"Claude Code did not take the new entry: {(done.stderr or done.stdout).strip()}\n"
          + ("Its old entry was put back. " if back else "Its old entry is gone. ")
          + f"Run: {_command('install --client claude-code')}")
    return 1


def _update_registrations(auto: bool = False) -> int:
    """This IS the latest release: make what the clients run match it. `uvx
    intuition-cad@latest update` runs the newest wheel whatever is registered,
    so this process's own version says nothing about the server they start.
    *auto* (a server updating by itself, `updates.auto_update`): user scope only,
    so a project's shared file is never changed unasked, and nothing is set up
    that was not."""
    import intuition_cad
    import updates
    have = intuition_cad.__version__
    found, unread = registrations(("user",) if auto else ("user", "project"))
    for said in unread:
        print(said)
    if not found and auto:
        print(f"Intuition CAD {have}: no client is set up at user scope, so nothing was moved.")
        return 1 if unread else 0
    if not found:
        if unread:
            print(f"Intuition CAD {have} is the latest release; whether a client is set up "
                  f"to run it could not be read (above). To set it up: {_command('install')}")
            return 1
        print(f"Intuition CAD {have} is the latest release, and no MCP client is set up to "
              "run it yet. Installing it:")
        return install("auto", None, False)
    print(f"Intuition CAD {have} is the latest release.")
    code, moved = 1 if unread else 0, False
    for where, t, entry in found:
        pin = entry_version(entry)
        if pin is None:
            print(f"{where}: its `{NAME}` entry names no version, so it was left as it is.")
        elif (updates.version_tuple(pin[1]) > updates.version_tuple(have)
              or (pin[1] == have and _uvx_for(t, entry) == entry.get("command"))):
            print(f"{where} is set up to run {pin[1]}.")
        elif not moved and _kernel_first(False):
            return 1
        else:
            failed = _move_to_this_version(t, entry, pin[0])
            code = max(code, failed)
            moved = True
            if not failed and pin[1] == have:
                print(f"{where} runs {have}; its entry now names uvx by its full path. "
                      "Restart it.")
            elif not failed:
                print(f"{where} was set up to run {pin[1]}; it now runs {have}. Restart it.")
    return code


def update(auto: bool = False) -> int:
    """Ask for the latest release now and, when it is newer, run ITS install
    through uvx, so the new version registers itself and does whatever else
    its install needs. When this is already the latest, bring what the clients
    are set up to run to it (`_update_registrations`)."""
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
        return _update_registrations(auto)
    if auto:
        # the background update starts the newest release itself (`updates.auto_update`)
        print(f"Intuition CAD {info['version']} is newer than this {intuition_cad.__version__}; "
              "nothing was moved.")
        return 1
    uvx = _find_uvx()
    if not uvx:
        print(f"Intuition CAD {info['version']} is released. uvx was not found; run:\n  "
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


def open_page(design: str, project: str | None, only_print: bool, serve: bool) -> int:
    """`open`: the design page (`design_page.py`). The person typed it, so it may
    open their browser; nothing else in the product does."""
    import design_page
    import project_files
    root = project_files.project_root(Path(project).expanduser() if project else Path.cwd())
    if root is None:
        print("This is not a project folder: start it in the folder that holds `parts/`, "
              "or name it with --project.", file=sys.stderr)
        return 2
    if serve:
        return design_page.serve(root)
    rel = ""
    try:
        if design:
            ref = project_files.resolve(root, design)
            if not ref.exists:
                print(f"{ref.rel} does not exist in {root}.", file=sys.stderr)
                return 2
            rel = ref.rel
        url = design_page.link(root, rel)
    except (project_files.DesignError, RuntimeError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(url)
    opener = {"darwin": "open", "win32": "explorer"}.get(sys.platform, "xdg-open")
    if not only_print and shutil.which(opener):
        subprocess.run([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=False)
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
    clients = ["auto", "claude-code", "claude-desktop", *mcp_clients.FILE_CLIENTS, "print"]
    inst.add_argument("--client", default="auto", choices=clients,
                      help="which client to register with (default auto: every one "
                           "found on this machine)")
    inst.add_argument("--scope", default="user", choices=["user", "project"],
                      help="user (default): every project; project: this folder's own "
                           "file (Claude Code, Cursor and VS Code only)")
    inst.add_argument("--project", help="the project folder for --scope project "
                                        "(default: the current one)")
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
    air = sub.add_parser("airflow", help="the fitted airflow engine (OpenFOAM, a separate program): what is found; "
                                         "--get downloads it, --remove deletes it")
    air.add_argument("--get", action="store_true")
    air.add_argument("--remove", action="store_true")
    upd = sub.add_parser("update", help="bring every client set up here to the latest release (and set one up if none is)")
    upd.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    au = sub.add_parser("auto-update", help="whether a newer release installs itself: off, on or status")
    au.add_argument("action", nargs="?", default="status", choices=["off", "on", "status"])
    tel = sub.add_parser("telemetry", help="anonymous usage counts: off, on or status (PRIVACY.md)")
    tel.add_argument("action", nargs="?", default="status", choices=["off", "on", "status"])
    tr = sub.add_parser("try", help="build a sample part through the real server, "
                                    "as a client would, and say what happened")
    tr.add_argument("--project", help="the folder to build it in (default: a new one "
                                      "in Intuition CAD's support folder)")
    tr.add_argument("--no-kernel", action="store_true",
                    help="do not download the CAD kernel when there is none")
    op = sub.add_parser("open", help="the design page: turn a design, move its joints, run and "
                                      "check it yourself (prints its address and opens it)")
    op.add_argument("design", nargs="?", default="", help="the design to show first (default: any)")
    op.add_argument("--project", help="the project folder (default: the current one)")
    op.add_argument("--print", action="store_true", dest="only_print",
                    help="print the address and open nothing")
    op.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    un = sub.add_parser("uninstall", help="remove the registration from every client")
    un.add_argument("--kernel", action="store_true", help="also delete the downloaded kernel")
    un.add_argument("--scope", default="user", choices=["user", "project"])
    un.add_argument("--project", help="the project folder for --scope project")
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
        # Before `athena_mcp` (and `llm`) is imported: they read these at import
        # time. `athena_mcp.py` run as a script did this itself; the installed
        # `intuition-cad serve` reaches here first, and ignored both until
        # 2026-12-13 (found by `try`, which starts it with both).
        if args.workspace:
            workspace.apply(args.workspace)
        if args.run_dir:
            os.environ["ATHENA_RUN_DIR"] = str(Path(args.run_dir).expanduser().resolve())
        import athena_mcp
        return main_stdio(athena_mcp.AthenaServer(dev=args.dev, tools=args.tools))
    if args.command == "open":
        return open_page(args.design, args.project, args.only_print, args.serve)
    if args.command == "doctor":
        return doctor(args.project)
    if args.command == "install":
        code = install(args.client, args.workspace, args.dev,
                       spec=getattr(args, "spec", None),
                       no_kernel=getattr(args, "no_kernel", False), tools=args.tools,
                       scope=args.scope, project=args.project)
        if code == 0 and args.client != "print":
            print("\n" + _try_hint())
            telemetry.show_notice()
        return code
    if args.command == "kernel":
        return kernel(args.replace)
    if args.command == "airflow":
        import subprocess
        fetcher = Path(__file__).resolve().parent / "kernel" / "athena_kernel" / "cfd_fetch.py"
        return subprocess.call([sys.executable, str(fetcher), *(["--get"] if args.get else []),
                                *(["--remove"] if args.remove else [])])
    if args.command == "uninstall":
        return uninstall(args.kernel, args.scope, args.project)
    if args.command == "update":
        if args.auto:
            return update(auto=True)
        code = update()
        telemetry.show_notice()
        return code
    if args.command == "auto-update":
        import updates
        return updates.command(args.action)
    if args.command == "telemetry":
        return telemetry.command(args.action)
    if args.command == "try":
        import first_run
        return first_run.run(args.project, no_kernel=args.no_kernel)
    return swarm(args.root, args.count, args.out, not args.no_dev)

