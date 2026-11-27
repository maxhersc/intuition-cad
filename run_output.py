"""What the MCP server leaves in a run folder for a benchmark RUNNER.

`athena_mcp.py --run-dir DIR` calls `write` when a run ends (an accepted `done`
or the client disconnecting). It writes the finished design as `part.step`,
`state.json`, `joints.json` and, LAST, `run_output.json`, whose presence means
the rest is whole. No tool exposes any of it: the agent cannot call it, and the
folder is not one it can read.

`joints.json` goes to the kernel because `state["joints"]` carries only the
name, the motion, the two parts and a suppressed flag. The axis, origin and
limits are in the kernel's model metadata and are read with a script that
changes nothing, then reported AS STORED: `origin` is the point the joint was
stated at (mm, world), `axis` a world axis letter as the joint action took it
(not a vector), `min` / `max` None unless a limit was set (degrees for a
revolute joint, mm for a slider), `part_one` the part that moves and
`part_two` the fixed one. Each part is listed with its bodies, from the
state's bodies' `component`.

Every failure is recorded in `run_output.json`'s `errors` and never raised: a
run that built nothing has no STEP to write, and the runner needs to be told
why rather than find a missing file.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime
from pathlib import Path

import llm

#: Run in the kernel as a script; it changes nothing (a read of the model's
#: metadata). `repr` rather than `json`, which a script does not import.
JOINTS_SCRIPT = "print('JOINTS=' + repr(model.meta()['joints']))"


def joints(snapshot: dict | None) -> dict:
    """The joint records, the parts with their bodies, and the loose bodies."""
    # 180 s, not 60: on 2026-11-27 an exp3 gearbox (involute gears, three runs
    # sharing the machine) timed out at 60 s and its run folder had no joints.json.
    reply = llm.send_request_to_fusion("execute_script", timeout=180,
                                       script=JOINTS_SCRIPT)
    records, error = [], ""
    text = str(reply.get("stdout") or "")
    marker = text.find("JOINTS=")
    if reply.get("status") == "success" and marker >= 0:
        try:
            records = ast.literal_eval(text[marker + 7:].strip().splitlines()[0])
        except (ValueError, SyntaxError) as exc:
            error = f"could not read the joint records: {exc}"
    else:
        error = str(reply.get("error") or "the kernel returned no joint records")[-300:]
    snapshot = snapshot or {}
    by_part: dict[str, list[str]] = {}
    loose = []
    for body in snapshot.get("bodies") or []:
        owner = body.get("component")
        (by_part.setdefault(owner, []) if owner else loose).append(body.get("name"))
    parts = [{"name": part.get("name"),
              "bodies": by_part.get(part.get("name"), []),
              "body_count": part.get("body_count"),
              "origin_mm": part.get("origin_mm"),
              "is_grounded": part.get("is_grounded")}
             for part in snapshot.get("components") or []]
    out = {"joints": records, "parts": parts, "loose_bodies": loose}
    if error:
        out["error"] = error
    return out


def write(folder: str | Path, *, session: str, design_id: str, finished: bool,
          brief: str = "") -> dict:
    """Write the finished design of *design_id* into *folder*; returns the
    `run_output.json` record."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    llm.use_design(design_id)
    record = {"schema": 1, "session": session, "design_id": design_id,
              "ended": ("done accepted" if finished
                        else "not done (client left, or never said done)"),
              "brief": (brief or "")[:500],
              "at": datetime.now().isoformat(timespec="seconds"),
              "files": {}, "errors": []}
    snapshot = None
    try:
        snapshot = llm.get_fusion_state(timeout=30).get("state")
    except Exception as exc:   # noqa: BLE001 — recorded, not raised
        record["errors"].append(f"state: {exc}")
    if snapshot is not None:
        (folder / "state.json").write_text(
            json.dumps(snapshot, indent=2, default=str), encoding="utf-8")
        record["files"]["state"] = "state.json"
    try:
        llm.export_part(folder / "part.step")
        record["files"]["step"] = "part.step"
    except Exception as exc:   # noqa: BLE001 — an empty design has nothing to export
        record["errors"].append(f"step: {exc}")
    try:
        (folder / "joints.json").write_text(
            json.dumps(joints(snapshot), indent=2, default=str), encoding="utf-8")
        record["files"]["joints"] = "joints.json"
    except Exception as exc:   # noqa: BLE001
        record["errors"].append(f"joints: {exc}")
    tmp = folder / ".run_output.json.tmp"
    tmp.write_text(json.dumps(record, indent=2), encoding="utf-8")
    tmp.replace(folder / "run_output.json")
    return record
