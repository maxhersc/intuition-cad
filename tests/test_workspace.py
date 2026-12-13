"""Workspaces and the swarm's pure helpers (`workspace.py`): no model, no CAD.

Two servers on one machine shared the kernel's settings folder, the renders,
the run logs and the ledger. A workspace gives each its own, by setting the
variables the code already reads. What is checked here is that the setting is
complete (every shared path moves), that it overrides what a shell left
behind (a stray `AI_CAD_LOG_DIR` would put every worker's ledger in one
folder), and that worker names cannot leave the swarm folder. The servers
themselves, in parallel against the real kernel, are `test_kernel_swarm`.
"""
import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client
import workspace

TMP = Path(tempfile.mkdtemp(prefix="athena-ws-test-"))

section("apply moves every path two workers would share")
env = {"AI_CAD_LOG_DIR": "/elsewhere/logs", "AI_CAD_RUNTIME_DIR": "/elsewhere/run"}
paths = workspace.apply(TMP / "w1", env)
check("the run folder, the log folder and the kernel's settings are inside the workspace",
      all(Path(env[k]).resolve().is_relative_to((TMP / "w1").resolve())
          for k in ("AI_CAD_RUNTIME_DIR", "AI_CAD_LOG_DIR", "AI_CAD_KERNEL_HOME")), env)
check("it overrides a stray AI_CAD_LOG_DIR (else every worker shares one ledger)",
      env["AI_CAD_LOG_DIR"] != "/elsewhere/logs")
check("the log folder is where `llm.LOG_DIR` and `ledger` would look by default",
      workspace.log_dir((TMP / "w1").resolve()) == Path(env["AI_CAD_RUNTIME_DIR"]) / "self_correction_logs")
check("the folders exist", all(paths[k].is_dir() for k in ("run", "kernel_home", "scores", "jobs")))
check("the workspace is remembered for the research tools",
      workspace.current(env) == paths["root"])

section("the kernel reads the workspace's settings folder")
import os  # noqa: E402
before = os.environ.get("AI_CAD_KERNEL_HOME")
os.environ["AI_CAD_KERNEL_HOME"] = str(TMP / "w1" / "kernel-home")
try:
    check("private_home is the workspace's, not the shared one",
          kernel_client.private_home() == TMP / "w1" / "kernel-home")
finally:
    if before is None:
        os.environ.pop("AI_CAD_KERNEL_HOME")
    else:
        os.environ["AI_CAD_KERNEL_HOME"] = before
check("without it the settings stay where the app keeps them",
      "kernel-home" in str(kernel_client.private_home()))

section("a swarm is a folder of workspaces")
for name in ("w2", "w3"):
    workspace.apply(TMP / name, {})
(TMP / "notes").mkdir()
check("workers finds the workspaces and nothing else",
      [w.name for w in workspace.workers(TMP)] == ["w1", "w2", "w3"],
      [w.name for w in workspace.workers(TMP)])
check("a lone folder has no siblings", workspace.workers(TMP / "nothing") == [])
check("ledger_dirs lists only workers that have a log folder yet",
      workspace.ledger_dirs(TMP) == [])
workspace.log_dir(TMP / "w2").mkdir(parents=True)
check("  ...and then that one", workspace.ledger_dirs(TMP) == [workspace.log_dir(TMP / "w2")])
check("the swarm root is the parent of this worker's folder",
      workspace.swarm_root({"ATHENA_MCP_WORKSPACE": str(TMP / "w1")}) == TMP)
check("AI_CAD_SWARM_ROOT names it outright",
      workspace.swarm_root({"AI_CAD_SWARM_ROOT": str(TMP)}) == TMP.resolve())

section("worker names are folder names")
check("plain names are fine", all(workspace.worker_name_ok(n) for n in ("w1", "alpha-2", "a.b")))
check("separators, dot-dot and empty are not",
      not any(workspace.worker_name_ok(n) for n in ("", "../x", "a/b", "..", ".hidden", "a b")))

section("the config a swarm is launched with")
config = workspace.swarm_config(TMP, 3, python="/usr/bin/python3", script="/x/athena_mcp.py")
servers = config["mcpServers"]
check("one server per worker, each in its own workspace",
      len(servers) == 3 and len({tuple(s["args"]) for s in servers.values()}) == 3
      and all("--workspace" in s["args"] for s in servers.values()), json.dumps(config)[:300])
check("each carries the research tools and the swarm root",
      all("--dev" in s["args"] and s["env"]["AI_CAD_SWARM_ROOT"] for s in servers.values()))
check("no research tools when asked not to",
      all("--dev" not in s["args"]
          for s in workspace.swarm_config(TMP, 1, dev=False)["mcpServers"].values()))
check("every worker lists every tool, with or without the research tools (TOOL_SURFACE.md: agent "
      "teams are what the contract between parts is for)",
      all(s["args"][s["args"].index("--tools") + 1] == "all"
          for dev in (True, False)
          for s in workspace.swarm_config(TMP, 2, dev=dev)["mcpServers"].values()))
for bad in (0, 65):
    try:
        workspace.swarm_config(TMP, bad)
        check(f"{bad} workers is refused", False)
    except ValueError:
        check(f"{bad} workers is refused", True)

raise SystemExit(report(min_checks=19))
