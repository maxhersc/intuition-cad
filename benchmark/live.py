"""Run a brief the way a PERSON does: Claude Code in an empty project folder.

    python3 -m benchmark.live --root /Users/Shared/athena-bench/live1 \\
            --briefs link-plate gripper --arms intuition no-mcp \\
            --models sonnet claude-opus-5-6 --reps 1 --parallel 2

`benchmark.experiment` gives the model the server's tools and nothing else. A
person's Claude Code also has a shell, a file editor and a project folder, and
builds from `parts/*.py`; no scored run had done that. Here every arm gets the
same client, tools and words, and differ in one thing:

  intuition   the MCP server as `install` registers it (no `--run-dir`, so the
              tools, the text and `export` are the ones a person gets)
  no-mcp      no server; the shell's `python3` has build123d installed
  solidcraft  SolidCraft's own MCP server as it ships, headless
              (`ATHENA_SOLIDCRAFT` names its `solidcraft-cli`)
  fusion      Autodesk's MCP server inside the running Fusion app, one run at
              a time (there is one Fusion)

Bash runs in Claude Code's own sandbox with no network, and file edits stay in
the project folder. Usage counting is off. Each run leaves `claude_run.json`,
`transcript.jsonl` and the `project/` folder, with `final.step` if it made one.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import baseline_run   # noqa: E402

ARMS = ("intuition", "no-mcp", "solidcraft", "fusion")
#: The MCP server's name in each arm's client; `no-mcp` has none.
SERVERS = {"intuition": "intuition-cad", "solidcraft": "solidcraft", "fusion": "fusion"}
SOLIDCRAFT = os.environ.get(
    "ATHENA_SOLIDCRAFT", "/Users/Shared/athena-bench/_tools/solidcraft-0.69.1/app/"
    "solidcraft-cli-0.69.1-macos-aarch64/solidcraft-cli")
FUSION_URL = os.environ.get("AI_CAD_FUSION_MCP_URL", "http://127.0.0.1:27182/mcp")
_ONE_FUSION = threading.Lock()
VENV = Path(os.environ.get("ATHENA_BD_VENV",
                           os.path.expanduser("~/athena-bench/_venvs/b123d")))
TAIL = "\n\nSave the finished design in this folder as final.step."
MACHINES = ("robot-dog", "winch-gearbox", "robot-arm-gripper")
MACHINE_TAIL = (
    " Every separate piece is its own solid in it. Beside it, write joints.json: a "
    "list with one entry per moving joint, {\"name\", \"type\": \"revolute\" or "
    "\"slider\", \"point\": [x, y, z] on the axis, \"axis\": [x, y, z], \"min\", "
    "\"max\" (degrees or mm, 0 is the pose in final.step), \"follows\": null or "
    "{\"joint\": name, \"ratio\": its movement per unit of that joint}, \"moves\": "
    "[[x, y, z], ...] the centre of volume of every solid it carries, everything "
    "further out included}.")
#: Fusion is a person's own signed-in app, with their cloud designs in it.
FUSION_TAIL = (" Work in a new Fusion document of your own, leave it unsaved, and do "
               "not open, change, save or delete anything else in Fusion.")
FILE_TOOLS = ["Bash", "Read", "Write(./**)", "Edit(./**)", "Glob", "Grep"]

BRIEFS = {
    "link-plate": (
        "A flat steel link plate, 5 mm thick. Two round ends, 60 mm between their "
        "centres: the big end has a 12 mm outer radius and a 10 mm hole, the small "
        "end an 8 mm outer radius and a 6 mm hole. The two long edges are straight "
        "and tangent to both ends. A third round end, 7 mm outer radius with a 5 mm "
        "hole, sits 35 mm from the big end's centre, at 70° to the line between the "
        "first two; its own two straight edges are tangent to it and to the big "
        "end. Where the two arms meet, the inside corner is rounded with a 6 mm "
        "radius."),
    "led-bracket": (
        "An aluminium bracket for a 10 W LED module. The module is 30 × 30 mm and "
        "is screwed flat to the bracket with two M3 screws 24 mm apart; all 10 W "
        "goes into the bracket as heat. The bracket bolts to a steel wall plate "
        "with two M5 screws and the module faces straight down, at least 60 mm out "
        "from the wall. The wall plate stays at 30 °C and the air is 25 °C and "
        "still, take 8 W/m²K. The surface under the module must stay under 50 °C, "
        "and the bracket should weigh as little as you can make it, 80 g at most. "
        "Take aluminium as 167 W/mK and 2.70 g/cm³."),
    "gripper": (
        "A two-finger gripper, 3D printed, driven by one SG90 micro servo. Both "
        "fingers move together and mirror each other, linked by gears. It closes "
        "until the fingertips touch and opens to at least 50 mm between them. "
        "The servo can be put in and taken out with its screws, and the whole "
        "gripper bolts to a robot arm with four M3 screws. Nothing may collide "
        "anywhere in the travel. Printed in PLA on a 180 × 180 mm bed."),
    "cable-box": (
        "A box to hide a power strip on a desk. The strip is 300 × 60 × 45 mm. My "
        "printer's bed is 256 × 256 mm and 256 mm tall, 0.4 mm nozzle, 0.2 mm "
        "layers, PLA. It needs a lid that comes off without tools, a way out for "
        "the strip's cable at one end and for the plugs' cables along one side, "
        "and some air so it doesn't get warm. No supports. Give me one file I can "
        "slice and print."),
    # Machines (2026-12-22: the five above separated nobody). `MACHINE_TAIL`
    # asks every arm for its joints, so one independent sweep reads them all.
    "robot-dog": (
        "A small four-legged walking robot, 3D printed in PLA, with two SG90 servos "
        "per leg (hip and knee, eight in all). The body carries a Raspberry Pi Zero "
        "2 W, a PCA9685 servo driver board and a 2S 18650 battery holder, each held "
        "down with screws and each removable without taking the legs off. It stands "
        "about 120 mm tall. Each hip swings at least 35° forwards and backwards and "
        "each knee bends at least 60°, with no leg hitting the body or another leg "
        "anywhere in that range. With one foot lifted, it must be able to stand on "
        "the other three without tipping over. Every servo can be replaced with a "
        "screwdriver, and there is a way for its cable to reach the driver board. "
        "Every printed part fits a 180 × 180 mm bed. Include the servos, boards, "
        "battery holder and screws in the model."),
    "winch-gearbox": (
        "A hand-sized winch driven by a NEMA 17 stepper (0.4 N·m, 5 mm shaft) through "
        "a two-stage spur gearbox, 3D printed in PETG. The drum is 30 mm across and "
        "must lift 8 kg on a cord. Choose the ratio yourself and leave a margin of at "
        "least 1.5 on the motor torque, taking 85 % efficiency for the whole gearbox. "
        "Every shaft runs in two 608 or 625 ball bearings and no shaft can slide out. "
        "The gear teeth must be strong enough for the load: use 50 MPa for PETG with "
        "a safety factor of 2. The housing splits so the gears can be put in and "
        "taken out, closes with M3 screws, and bolts to a flat plate with four M5 "
        "screws. The cord has a way out and cannot get into the gears. No part may be "
        "larger than 180 × 180 × 150 mm. Include the motor, bearings and screws in "
        "the model."),
    "robot-arm-gripper": (
        "A desktop robot arm with a turning base, shoulder, elbow, wrist pitch and a "
        "two-finger gripper, 3D printed in PLA. The base, shoulder and elbow use "
        "MG996R servos (0.9 N·m, 55 g each), the wrist and the gripper use SG90s "
        "(0.15 N·m, 9 g each). It must hold a 100 g object in the gripper with the arm "
        "stretched straight out, 250 mm from the base's axis, with no servo over 70 % "
        "of its torque. The base turns at least 90° each way, the shoulder and elbow "
        "move at least 90°, the wrist at least 60° each way, and the gripper opens to "
        "at least 40 mm; nothing may collide over those ranges, one joint at a time "
        "from the straight-out pose. The turning base carries its load on a bearing or "
        "a wide sliding ring, not on the servo's shaft. It must not tip over: it may "
        "be screwed to the desk. Every servo can be fitted and removed with a "
        "screwdriver. Every printed part fits a 200 × 200 mm bed. Show it stretched "
        "out. Include the servos and screws in the model."),
    "shelf-bracket-load": None,      # benchmark/briefs.py's own words and sheet
}


def brief_text(name: str, arm: str = "") -> str:
    tail = TAIL + (MACHINE_TAIL if name in MACHINES else "") + (FUSION_TAIL if arm == "fusion" else "")
    if BRIEFS[name] is None:
        from benchmark.briefs import BRIEFS as held
        return held[name] + tail
    return BRIEFS[name] + tail


def model_id(name: str) -> str:
    return baseline_run.MODELS.get(name, name)


def settings() -> dict:
    return {"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True,
                        "allowUnsandboxedCommands": False,
                        "network": {"allowedDomains": []}}}


def command(claude: str, arm: str, model: str, folder: Path, max_turns: int) -> list[str]:
    servers = {}
    allowed = list(FILE_TOOLS)
    if arm == "intuition":
        servers[SERVERS[arm]] = {
            "command": sys.executable,
            "args": [str(ROOT / "athena_mcp.py"), "serve",
                     "--workspace", str(folder / "workspace")],
            "env": {"AI_CAD_TELEMETRY": "0"}}
    elif arm == "solidcraft":
        servers[SERVERS[arm]] = {
            "command": SOLIDCRAFT,
            "args": ["mcp", "--headless", "--allow-path", str(folder / "project")]}
    elif arm == "fusion":
        servers[SERVERS[arm]] = {"type": "http", "url": FUSION_URL}
    if arm in SERVERS:
        allowed.append(f"mcp__{SERVERS[arm]}")
    config = folder / "mcp.json"
    config.write_text(json.dumps({"mcpServers": servers}, indent=2) + "\n")
    return [claude, "-p", "--model", model,
            "--mcp-config", str(config), "--strict-mcp-config",
            "--settings", json.dumps(settings()), "--setting-sources", "project",
            "--tools", "Bash,Read,Write,Edit,Glob,Grep",
            "--allowedTools", ",".join(allowed), "--permission-mode", "dontAsk",
            "--no-session-persistence", "--output-format", "stream-json", "--verbose",
            "--max-turns", str(max_turns)]


def one(brief, arm, model, folder: Path, max_turns, max_seconds) -> bool:
    """Run it; True when the plan's usage limit cut it (its folder is moved
    aside as `<rep>.cut-<time>`, so it can be run again)."""
    where = "/".join(folder.parts[-4:])
    if folder.exists():
        print(f"skip  {where} (already there)", flush=True)
        return False
    project = folder / "project"
    project.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if k not in baseline_run.SCRUBBED_ENV and not k.startswith("CLAUDE")}
    env["AI_CAD_TELEMETRY"] = "0"
    if arm == "no-mcp":
        env["PATH"] = f"{VENV / 'bin'}:{env['PATH']}"
    seen: dict = {}

    def first(event):
        if event.get("type") == "system" and event.get("subtype") == "init":
            seen.update(tools=event.get("tools"), model=event.get("model"),
                        servers=event.get("mcp_servers"))
            up = {s.get("name"): s.get("status") for s in event.get("mcp_servers") or []}
            if arm in SERVERS and up.get(SERVERS[arm]) not in ("connected", "pending"):
                return f"refused: the server is {up.get(SERVERS[arm])}"
        return ""

    print(f"start {where}", flush=True)
    run = baseline_run.run_claude(
        command(shutil.which("claude"), arm, model, folder, max_turns),
        brief=brief_text(brief, arm), cwd=project, transcript=folder / "transcript.jsonl",
        renders=folder / "renders", env=env, max_seconds=max_seconds,
        max_turns=max_turns, on_event=first)
    result = run.result or {}
    final = project / "final.step"
    if final.is_file():
        shutil.copy(final, folder / "part.step")
    (folder / "claude_run.json").write_text(json.dumps({
        "brief": brief, "brief_text": brief_text(brief, arm), "arm": arm, "model": model,
        "model_seen": seen.get("model"), "tools_seen": seen.get("tools"),
        "servers_seen": seen.get("servers"), "stopped": run.stopped,
        "returncode": run.returncode, "turns": run.turns,
        "elapsed_s": round(run.elapsed, 1), "usage": run.usage,
        "tokens_total": baseline_run.total_tokens(run.usage),
        "cost_usd_reported": result.get("total_cost_usd"),
        "is_error": result.get("is_error"), "result_text": result.get("result"),
        "tool_calls": run.tool_calls, "has_step": final.is_file()}, indent=2) + "\n")
    shutil.rmtree(folder / "workspace", ignore_errors=True)
    print(f"end   {where}: {run.stopped or 'ended'} turns={run.turns} "
          f"{run.elapsed:.0f}s step={final.is_file()} cost={result.get('total_cost_usd')} "
          f"{'ERROR ' + str(result.get('result'))[:200] if result.get('is_error') else ''}",
          flush=True)
    if result.get("is_error") and "limit" in str(result.get("result")).lower():
        folder.rename(folder.with_name(f"{folder.name}.cut-{int(time.time())}"))
        return True
    return False


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--root", required=True)
    p.add_argument("--briefs", nargs="+", required=True, choices=sorted(BRIEFS))
    p.add_argument("--arms", nargs="+", default=["intuition", "no-mcp"], choices=ARMS)
    p.add_argument("--models", nargs="+", default=["sonnet"])
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--parallel", type=int, default=2)
    p.add_argument("--max-turns", type=int, default=150)
    p.add_argument("--max-seconds", type=float, default=3600)
    args = p.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        for k in range(1, args.reps + 1):
            for b in args.briefs:
                for m in args.models:
                    for a in args.arms:
                        pool.submit(_safe, b, a, model_id(m),
                                    root / b / a / m / f"r{k}",
                                    args.max_turns, args.max_seconds)
    return 0


def _safe(*job):
    """One run, again every ten minutes for as long as the usage limit cuts it."""
    try:
        for _ in range(60):
            if job[1] == "fusion":
                with _ONE_FUSION:
                    cut = one(*job)
            else:
                cut = one(*job)
            if not cut:
                return
            time.sleep(600)
    except Exception as exc:   # noqa: BLE001 — one run never stops the rest
        print(f"FAIL  {job[3]}: {type(exc).__name__}: {exc}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
