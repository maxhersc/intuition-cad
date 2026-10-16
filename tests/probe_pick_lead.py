"""A live probe, not a test: does a picked face make the REAL lead change one hole?

Builds the finished two-hole bracket in the real kernel (no model), picks one
of its two identical Ø8 holes from the kernel's own mesh, sends "make this hole
10 mm" through `pipeline.handle_input` to the REAL lead on NVIDIA, and records
what the lead chose and what the part became. Runs sequentially: the free tier
is slow and flaky (503s, long queues).

    caffeinate -is python3 tests/probe_pick_lead.py [samples] [out.jsonl]

Run from a checkout: it measures THAT checkout's lead, so the same script run
from the commit before this work and from this one is the before/after. The
runs the lead might start other than a rewind (start_design, replan, ...) are
stubbed — they would cost an hour — and counted as what they are. A rewind is
NOT stubbed: it costs no model call, only the kernel, and its result is what
this measures. Needs AI_CAD_BACKEND=kernel, a real NVIDIA_API_KEY, and a kernel.

The score is the part, read back from the kernel: the picked hole Ø10 and the
other still Ø8 is "only the picked hole changed". Nothing is read from the lead's
words.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.setdefault("AI_CAD_LOG_DIR", tempfile.mkdtemp(prefix="pick-probe-"))
# PROBE_ROOT points the probe at another checkout (the commit before this work),
# so one script measures both arms.
ROOT = Path(os.environ.get("PROBE_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import kernel_client  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402

MESSAGE = os.environ.get("PROBE_MESSAGE", "make this hole 10 mm")

PLAN = {
    "design_intent": {"archetype": "bracket", "stance": "plain", "key_move": "an L of sheet",
                      "finishing": "none"},
    "parameters": [],
    "steps": [
        "1. [extrude_rectangle] 'L_Bracket' base 80 x 40 x 3 mm, centred on the origin.",
        "2. [extrude_rectangle] join a 3 x 40 x 40 mm leg to the base at x = -38.5.",
        "3. [hole] two Ø8 mm holes through the base at (-15, 0) and (25, 0).",
    ],
}
RECIPE = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "L_Bracket", "length_mm": 80, "width_mm": 40, "height_mm": 3}},
    {"plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "L_Bracket", "length_mm": 3, "width_mm": 40, "height_mm": 40,
              "center_x_mm": -38.5, "operation": "join"}},
    {"plan_step": 3, "action": "hole",
     "args": {"body_name": "L_Bracket", "center_x_mm": -15, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}},
]
SPEC = {"part": "L-bracket", "process": "3d_print",
        "dimensions_mm": {"length": 80, "width": 40, "leg_height": 40, "thickness": 3},
        "features": ["two 8 mm holes in the base"]}


def bores(path: Path) -> list[dict]:
    """Every vertical bore in the part, from the kernel's own mesh, left to right."""
    kernel_client.shared().request("mesh", path=str(path))
    body = next(b for b in json.loads(path.read_text())["bodies"] if b["name"] == "L_Bracket")
    faces = [dict(f, body="L_Bracket", index=i) for i, f in enumerate(body["faces"])]
    found = [f for f in faces if f["kind"] == "cylinder" and f.get("concave")
             and abs(f["axis"][2]) > 0.98]
    return sorted(found, key=lambda f: f["centroid_mm"][0])


def build(sid: str) -> design_session.DesignSession:
    """The finished bracket as a session, with the part standing in the kernel."""
    llm.ensure_fusion_ready()
    llm.send_request_to_fusion("new_document")
    state = llm.get_fusion_state()
    error, replayed, state = pipeline._replay_entries(
        [dict(e) for e in RECIPE], PLAN, state, render_last=False)
    if error:
        raise SystemExit(f"could not build the bracket: {error}")
    sess = pipeline.get_session(sid)
    sess.brief = "an L-shaped bracket, 80 x 40 mm base, 3 mm sheet, two 8 mm holes"
    sess.requirements, sess.plan, sess.recipe = SPEC, json.loads(json.dumps(PLAN)), replayed
    sess.gated = pipeline._plan_substance(sess.plan)
    sess.ended, sess.stage = "completed", "finished"
    sess.snapshot = design_session.snapshot(state)
    sess.sync = design_session.MATCH
    return sess


def sample(n: int, pick_right: bool, work: Path) -> dict:
    sid = f"pick-probe-{os.getpid()}-{n}"
    pipeline._sessions.pop(sid, None)
    build(sid)
    holes = bores(work / "before.json")
    picked = holes[-1] if pick_right else holes[0]
    other = holes[0] if pick_right else holes[-1]
    log: list[dict] = []
    real_decide, real_run_from, real_run = (pipeline.get_agent_decision, pipeline.run_from,
                                            pipeline.run_pipeline)

    def decide(agent, prompt, image=None, status=None):
        out = real_decide(agent, prompt, image=image, status=status)
        if agent == "leadAgent":
            log.append({"tool": out.get("tool"), "instruction": out.get("instruction"),
                        "changes": out.get("changes"), "message": out.get("message"),
                        "prompt_chars": len(prompt)})
        return out

    def run_from(sess_, stage, instruction="", **kw):
        if stage == "rewind":
            return real_run_from(sess_, stage, instruction, **kw)
        log.append({"stubbed_run": stage})
        return f"(stubbed {stage})"

    pipeline.get_agent_decision, pipeline.run_from = decide, run_from
    pipeline.run_pipeline = lambda *a, **kw: log.append({"stubbed_run": "start_design"}) or "(stubbed)"
    started = time.monotonic()
    reply = error = None
    try:
        reply = pipeline.handle_input(MESSAGE, [], session=sid, selection=[picked])
    except Exception as exc:    # noqa: BLE001 — a failed sample is a result
        error = f"{type(exc).__name__}: {exc}"
    finally:
        pipeline.get_agent_decision, pipeline.run_from, pipeline.run_pipeline = (
            real_decide, real_run_from, real_run)
    after = bores(work / "after.json")
    diameters = [round(f["radius_mm"] * 2, 3) for f in after]
    x_of = {round(f["centroid_mm"][0]): round(f["radius_mm"] * 2, 3) for f in after}
    want_x, other_x = round(picked["centroid_mm"][0]), round(other["centroid_mm"][0])
    tools = [e["tool"] for e in log if "tool" in e]
    return {
        "n": n, "picked_x": want_x, "tools": tools,
        "chose_rewind": "rewind" in tools,
        "wrote_split": any(c.get("change") == "split" for e in log
                           for c in (e.get("changes") or []) if isinstance(c, dict)),
        "stubbed": [e["stubbed_run"] for e in log if "stubbed_run" in e],
        "asked": bool(reply) and "?" in reply and not any(t in ("rewind",) for t in tools),
        "diameters": diameters,
        "only_picked_changed": x_of.get(want_x) == 10.0 and x_of.get(other_x) == 8.0,
        "both_changed": x_of.get(want_x) == 10.0 and x_of.get(other_x) == 10.0,
        "unchanged": all(d == 8.0 for d in diameters),
        "seconds": round(time.monotonic() - started),
        "error": error, "reply": (reply or "")[:240], "log": log,
    }


def main() -> None:
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("pick_probe.jsonl")
    work = Path(tempfile.mkdtemp(prefix="pick-probe-mesh-"))
    for n in range(samples):
        row = sample(n, pick_right=n % 2 == 0, work=work)
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        print(f"sample {n}: tools={row['tools']} split={row['wrote_split']} "
              f"diameters={row['diameters']} only_picked={row['only_picked_changed']} "
              f"both={row['both_changed']} {row['seconds']}s {row['error'] or ''}", flush=True)


if __name__ == "__main__":
    main()
