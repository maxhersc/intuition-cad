"""A worker's own folder: what lets several Intuition CAD servers run at once.

    python3 athena_mcp.py serve --workspace swarm/w1

One server is one process with one CAD kernel. Two of them on one machine
used to share four things, and the second silently damaged the first:

  * the kernel's settings folder (FreeCAD's configuration file);
  * the renders and the run logs, written beside the code or in an app
    bundle's support folder (`paths.runtime_dir`);
  * the ledger and the edit stream, which sit in the log folder;
  * the folder a design is parked in when the kernel closes it to make room.

A WORKSPACE gives each its own, under one folder:

    <workspace>/run/                 renders, the mesh, run logs, the ledger
    <workspace>/kernel-home/         the kernel's settings
    <workspace>/open-designs/        parked designs (kernel_client._design_store)
    <workspace>/scores/              STEP files the scorer was given
    <workspace>/jobs/                background jobs (the test suite)

`apply` only SETS ENVIRONMENT VARIABLES the code already reads
(`AI_CAD_RUNTIME_DIR`, `AI_CAD_KERNEL_HOME`), so it must run before `llm` is
imported; `athena_mcp.py` does that. A SWARM is a folder of workspaces (`<root>/<worker>/`); `workers` and
`ledger_dirs` find them so the research tools can read all of them at once.

No model, no CAD, no network.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SWARM_ENV = "AI_CAD_SWARM_ROOT"
WORKSPACE_ENV = "ATHENA_MCP_WORKSPACE"

#: What a workspace holds, relative to its folder.
RUN = "run"
KERNEL_HOME = "kernel-home"
SCORES = "scores"
JOBS = "jobs"

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def worker_name_ok(name: str) -> bool:
    """A worker's name is a folder name: no separator, no dot-dot."""
    return bool(_NAME.match(name or "")) and ".." not in name


def layout(folder: str | Path) -> dict[str, Path]:
    """The paths a workspace uses, none of them created."""
    base = Path(folder).expanduser().resolve()
    return {"root": base, "run": base / RUN, "kernel_home": base / KERNEL_HOME,
            "scores": base / SCORES, "jobs": base / JOBS}


def apply(folder: str | Path, environ: dict | None = None) -> dict[str, Path]:
    """Point this process at *folder*. Returns the layout.

    Creates the folders, then SETS `AI_CAD_RUNTIME_DIR`, `AI_CAD_LOG_DIR` and
    `AI_CAD_KERNEL_HOME`, overriding any value already there: asking for a
    workspace is asking for isolation, and an `AI_CAD_LOG_DIR` left in a shell
    would put every worker's logs and ledger in one folder without a word.
    Must run before `llm` and `kernel_client` are imported: they read these at
    import time.
    """
    env = os.environ if environ is None else environ
    paths = layout(folder)
    for key in ("run", "kernel_home", "scores", "jobs"):
        paths[key].mkdir(parents=True, exist_ok=True)
    env["AI_CAD_RUNTIME_DIR"] = str(paths["run"])
    env["AI_CAD_LOG_DIR"] = str(log_dir(paths["root"]))
    env["AI_CAD_KERNEL_HOME"] = str(paths["kernel_home"])
    env[WORKSPACE_ENV] = str(paths["root"])
    return paths


def current(environ: dict | None = None) -> Path | None:
    """The workspace this process was started in, or None."""
    env = os.environ if environ is None else environ
    named = (env.get(WORKSPACE_ENV) or "").strip()
    return Path(named) if named else None


def swarm_root(environ: dict | None = None) -> Path | None:
    """Where the workers of a swarm live: `AI_CAD_SWARM_ROOT`, else the parent
    of this worker's folder, else None (a lone server has no siblings)."""
    env = os.environ if environ is None else environ
    named = (env.get(SWARM_ENV) or "").strip()
    if named:
        return Path(named).expanduser().resolve()
    own = current(env)
    return own.parent if own is not None else None


def workers(root: str | Path | None = None) -> list[Path]:
    """Every workspace under *root*: a folder with a `run` folder in it."""
    base = Path(root) if root is not None else swarm_root()
    if base is None or not base.is_dir():
        return []
    return sorted(p for p in base.iterdir()
                  if p.is_dir() and (p / RUN).is_dir())


def log_dir(workspace: str | Path) -> Path:
    """Where a workspace's runs and ledger are (`llm.LOG_DIR`'s default)."""
    return Path(workspace) / RUN / "self_correction_logs"


def ledger_dirs(root: str | Path | None = None) -> list[Path]:
    """The log folders of every worker under *root* that has one."""
    return [log_dir(w) for w in workers(root) if log_dir(w).is_dir()]


def swarm_config(root: str | Path, count: int, *, python: str = "python3",
                 script: str | Path | None = None, dev: bool = True,
                 prefix: str = "w") -> dict:
    """An `mcpServers` object with one server per worker, each in its own
    workspace, for a swarm launched with one `--mcp-config` per agent.

    Worker names are `<prefix>1` ... `<prefix>N`. The agents get the same
    tools; only the folder differs.
    """
    if count < 1 or count > 64:
        raise ValueError("a swarm has between 1 and 64 workers")
    here = Path(script) if script else Path(__file__).resolve().with_name("athena_mcp.py")
    base = Path(root).expanduser().resolve()
    servers = {}
    for n in range(1, count + 1):
        name = f"{prefix}{n}"
        # Every tool (TOOL_SURFACE.md): agent teams on one project are what the
        # contract between parts (`interfaces`, `envelope`, `integrate`) is for.
        args = [str(here), "serve", "--workspace", str(base / name), "--tools", "all"]
        if dev:
            args.append("--dev")
        servers[f"athena-{name}"] = {"command": python, "args": args,
                                     "env": {SWARM_ENV: str(base)}}
    return {"mcpServers": servers}
