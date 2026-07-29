"""
ai_CAD — web GUI server.

A local, Cursor/Antigravity-style front end for the multi-agent pipeline. It
wraps `pipeline.py` without changing its logic: pipeline events are streamed to
the browser over Server-Sent Events, and agent pauses are answered from the UI.

Run it:
    python gui_server.py              # real pipeline (needs NVIDIA key + Fusion)
    python gui_server.py --demo       # scripted run, no backend needed — preview

Then open http://127.0.0.1:5000

Transport:
  GET  /                serves the single-page app
  GET  /api/events      SSE stream of pipeline events
  POST /api/message     {text}  — start a design / chat
  POST /api/answer      {text}  — answer the agent's current pause
  POST /api/cancel      {}      — stop the in-progress run
  POST /api/revert      {marker, params, design} — undo geometry back to a
                        baseline; `design` identifies the document it was
                        recorded in and the add-in refuses a mismatch
  GET  /api/chats       saved chat transcripts
  PUT  /api/chats       {chats, activeId} — persist chat transcripts
  GET  /api/render      latest Fusion render (PNG) or 204
  GET  /api/status      model + agent roster + busy flag
"""

import argparse
import base64
import binascii
import json
import queue
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file

import pipeline
import llm
import agents

HERE = Path(__file__).parent
INDEX_HTML = HERE / "gui" / "index.html"

# Chat transcripts live here so they survive a browser data clear and are shared
# between the desktop app and a browser tab. Demo runs get their own file so
# scripted chats never mix into real ones.
CHATS_PATH = HERE / "chats.json"
CHATS_DEMO_PATH = HERE / "chats.demo.json"
MAX_CHATS_BYTES = 8 * 1024 * 1024   # refuse absurd payloads rather than fill the disk
_chats_lock = threading.Lock()


def _chats_path() -> Path:
    return CHATS_DEMO_PATH if DEMO else CHATS_PATH

app = Flask(__name__)

# ─── Broadcast plumbing ───────────────────────────────────────────────────────
_subscribers: list[queue.Queue] = []
_subscribers_lock = threading.Lock()

_busy_lock = threading.Lock()
_busy = False

_pending_pause: dict = {"event": None, "answer": None}

DEMO = False
_history: list[dict] = []


def _broadcast(event: dict) -> None:
    """Fan an event out to every connected browser."""
    with _subscribers_lock:
        subs = list(_subscribers)
    for q in subs:
        q.put(event)


def _gui_ask(question: str) -> str:
    """Pause handler: block the worker until the browser POSTs an answer."""
    ev = threading.Event()
    _pending_pause["event"] = ev
    _pending_pause["answer"] = None
    ev.wait(timeout=3600)          # up to an hour for the user to respond
    answer = _pending_pause["answer"] or ""
    _pending_pause["event"] = None
    return answer


# Wire the pipeline to the browser (real mode).
pipeline.set_event_sink(_broadcast)
pipeline.set_ask_handler(_gui_ask)


# ─── Worker: run one message to completion in the background ──────────────────

def _set_busy(value: bool) -> None:
    global _busy
    with _busy_lock:
        _busy = value
    _broadcast({"kind": "busy" if value else "idle"})


def _run_message(text: str, history: list[dict] | None = None,
                 reference_image: Path | None = None) -> None:
    """Triage the message and run either chat or the full design pipeline.

    *history* is the active chat's prior turns, sent by the browser so each
    chat carries its own context. Falls back to the process-global history.
    *reference_image*, when given, is a photo the user attached in the composer;
    it forces the design path and is shown to the requirements agent.
    """
    hist = history if history is not None else _history
    llm.reset_cancel()
    try:
        if DEMO:
            _run_demo(text)
            return
        # A reference photo is only meaningful for a design, so skip triage.
        if reference_image is not None:
            pipeline.run_pipeline(text or "Design the part shown in the reference photo.",
                                  reference_image=reference_image)
            return
        decision = pipeline.orchestrator_triage(text, hist)
        if llm.cancel_requested():
            _broadcast({"kind": "cancelled"})
            return
        if decision["tool"] == "chat":
            message = decision.get("message", "")
            _broadcast({"kind": "chat", "message": message})
        else:
            brief = decision.get("brief", text)
            pipeline.run_pipeline(brief)
    except pipeline.PipelineCancelled:
        _broadcast({"kind": "cancelled"})
    except pipeline.PipelineError as exc:
        _broadcast({"kind": "error", "message": str(exc)})
    except Exception as exc:  # noqa: BLE001 — surface anything to the UI
        _broadcast({"kind": "error", "message": f"Unexpected error: {exc}"})
    finally:
        _set_busy(False)


# ─── Demo mode: a scripted run so the UI can be seen without a live backend ───

def _run_demo(text: str) -> None:
    def step(delay, event):
        time.sleep(delay)
        if llm.cancel_requested():
            raise pipeline.PipelineCancelled("Stopped by user.")
        _broadcast(event)

    state1 = {"design_name": "ai_CAD Demo", "bodies": [], "sketches": [],
              "parameters": [], "timeline": []}
    state2 = {
        "design_name": "ai_CAD Demo",
        "bodies": [{"name": "Bracket", "volume_cm3": 12.4, "is_solid": True,
                    "face_count": 14, "edge_count": 24,
                    "bounding_box_mm": {"min": [0, 0, 0], "max": [40, 20, 5]}}],
        "sketches": [{"name": "Base", "plane": "XY", "profile_count": 1,
                      "curve_count": 4, "is_visible": True}],
        "parameters": [{"name": "length", "value_mm": 40, "expression": "40 mm"},
                       {"name": "width", "value_mm": 20, "expression": "20 mm"},
                       {"name": "thick", "value_mm": 5, "expression": "5 mm"}],
        "timeline": [{"name": "Base", "entity_type": "Sketch"},
                     {"name": "Extrude1", "entity_type": "ExtrudeFeature"}],
    }

    step(0.2, {"kind": "pipeline_start", "brief": text})
    step(0.3, {"kind": "state", "state": state1, "state_text": ""})

    step(0.6, {"kind": "stage", "label": "Requirements", "agent": "requirementsAgent"})
    step(0.5, {"kind": "thought", "text": "The brief is under-specified — I'll ask for the mounting spec."})

    # Exercise the pause flow for real. It drives setPauseUI(), the composer
    # and the a11y announcement, and was the one significant UI surface
    # --demo could not reach — so a regression there was invisible to the
    # documented way of verifying the GUI. Going through pipeline.ask_user
    # rather than faking the events means the demo covers the whole path:
    # the "pause" emit, the blocking handler, and the "pause_answered" emit.
    answer = pipeline.ask_user("What bolt pattern do the mounting holes need "
                               "to match? (any answer continues the demo)")
    if llm.cancel_requested():
        raise pipeline.PipelineCancelled("Stopped by user.")
    step(0.3, {"kind": "thought", "text": f"Noted: {answer}"})

    step(0.4, {"kind": "requirements", "spec": {
        "part": "L-bracket", "process": "3d_print",
        "dimensions_mm": {"length": 40, "width": 20, "thickness": 5},
        "features": [{"type": "hole", "diameter_mm": 4,
                      "positions_mm": [[15, 0], [-15, 0]]}],
        "assumptions": ["thickness assumed 5 mm"]}})

    intent = {
        "archetype": "L-bracket: a stiff right-angle plate that bolts a shelf to a wall.",
        "stance": "Stands on XY, 40 long x 20 wide x 5 thick (L/t = 8).",
        "key_move": "One constant 5 mm plate thickness carried through both legs.",
        "finishing": "R2 on the four vertical corners, 0.5x45 chamfer on the hole entries.",
    }
    plan_steps = ["1. Create parameters length, width, thick.",
                  "2. Sketch 40x20 rectangle on XY; extrude 5 mm -> Bracket.",
                  "3. Cut two Ø4 holes at (15,0) and (-15,0).",
                  "4. Fillet the four vertical edges at 2 mm."]

    step(0.6, {"kind": "stage", "label": "Planning", "agent": "designPlannerAgent"})
    step(0.5, {"kind": "plan", "design_intent": intent,
               "parameters": [{"name": "length", "value_mm": 40},
                              {"name": "width", "value_mm": 20},
                              {"name": "thick", "value_mm": 5}],
               "steps": plan_steps[:3]})

    step(0.6, {"kind": "stage", "label": "Design review", "agent": "designReviewAgent"})
    step(0.6, {"kind": "design_verdict", "passed": False, "revision": 0,
               "issues": ["D1: no finishing step. Add a final pass — R2 on the "
                          "four vertical corners, 0.5x45 on the hole entries."]})

    step(0.5, {"kind": "stage", "label": "Re-planning", "agent": "designPlannerAgent"})
    step(0.5, {"kind": "plan", "design_intent": intent,
               "parameters": [{"name": "length", "value_mm": 40},
                              {"name": "width", "value_mm": 20},
                              {"name": "thick", "value_mm": 5}],
               "steps": plan_steps})

    step(0.5, {"kind": "stage", "label": "Design review", "agent": "designReviewAgent"})
    step(0.5, {"kind": "design_verdict", "passed": True, "revision": 1, "issues": []})

    step(0.6, {"kind": "stage", "label": "Building geometry", "agent": "geometryAgent"})
    step(0.4, {"kind": "tool", "agent": "geometryAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "thought", "text": "Sketch the base rectangle and extrude it."})
    step(0.3, {"kind": "script", "agent": "geometryAgent",
               "code": "sk = root.sketches.add(root.xYConstructionPlane)\n"
                       "sk.sketchCurves.sketchLines.addTwoPointRectangle(p3d(0,0), p3d(40,20))\n"
                       "prof = sk.profiles.item(0)\n"
                       "ext = root.features.extrudeFeatures\n"
                       "ei = ext.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
                       "ei.setDistanceExtent(False, val_mm(5))\n"
                       "ext.add(ei).bodies.item(0).name = 'Bracket'"})
    step(0.8, {"kind": "script_result", "ok": True, "stdout": "Extruded: Bracket", "error": None})
    step(0.2, {"kind": "state", "state": state2, "state_text": ""})
    step(0.2, {"kind": "render"})

    # The builder then guesses at the hole cut and gets nowhere, until the
    # harness stops it. This is the other UI surface --demo could not reach,
    # and it is why the inspector below finds only one hole — before it, the
    # demo asserted a missing feature with nothing on screen to explain it.
    # Five in a row is not a round number chosen for the demo: it is
    # pipeline.STALL_CONSECUTIVE_FAILURES, measured off the run logs.
    hole_errors = [
        "RuntimeError: 3 : Bad index parameter",
        "AttributeError: 'BRepFace' object has no attribute 'normal'",
        "TypeError: in method 'ExtrudeFeatures_createInput', argument 2 of "
        "type 'adsk::fusion::FeatureOperations'",
        "RuntimeError: 2 : InternalValidationError : xlTool",
        "RuntimeError: 3 : Some input argument is invalid.",
    ]
    for i, err in enumerate(hole_errors, start=2):
        step(0.25, {"kind": "tool", "agent": "geometryAgent",
                    "tool": "run_script", "step": i})
        step(0.15, {"kind": "script", "agent": "geometryAgent",
                    "code": "hs = root.sketches.add(root.xYConstructionPlane)\n"
                            "hs.sketchCurves.sketchCircles.addByCenterRadius("
                            f"p3d(15,0), mm(2))   # attempt {i - 1}\n"
                            "ci = ext.createInput(hs.profiles.item(1), "
                            "adsk.fusion.FeatureOperations.CutFeatureOperation)"})
        step(0.3, {"kind": "script_result", "ok": False, "stdout": "",
                   "error": f'  File "<fusion_script>", line 3\n{err}'})
    step(0.4, {"kind": "build_stalled", "agent": "geometryAgent",
               "phase": "geometry", "steps": len(hole_errors) + 1,
               "reason": "5 scripts in a row failed with nothing built "
                         "between them"})

    step(0.6, {"kind": "stage", "label": "Reviewing geometry", "agent": "analysisAgent"})
    step(0.6, {"kind": "verdict", "phase": "geometry", "passed": False,
               "issues": ["Only 1 mounting hole present; spec requires 2 at (15,0) and (-15,0)."]})

    step(0.5, {"kind": "stage", "label": "Critiquing geometry", "agent": "critiqueAgent"})
    step(0.5, {"kind": "proposals", "phase": "geometry",
               "items": ["Add the missing Ø4 mm hole at (-15,0) as a cut-extrude through the base."]})

    step(0.6, {"kind": "stage", "label": "Re-building geometry", "agent": "geometryAgent"})
    step(0.4, {"kind": "tool", "agent": "geometryAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "script", "agent": "geometryAgent",
               "code": "hs = root.sketches.add(root.xYConstructionPlane)\n"
                       "hs.sketchCurves.sketchCircles.addByCenterRadius(p3d(-15,0), mm(2))\n"
                       "ci = ext.createInput(hs.profiles.item(0), adsk.fusion.FeatureOperations.CutFeatureOperation)\n"
                       "ci.setDistanceExtent(False, val_mm(200)); ext.add(ci)"})
    step(0.7, {"kind": "script_result", "ok": True, "stdout": "Second hole cut.", "error": None})
    step(0.3, {"kind": "render"})
    step(0.3, {"kind": "build_done", "agent": "geometryAgent", "phase": "geometry",
               "summary": "Added the second mounting hole."})
    step(0.5, {"kind": "stage", "label": "Reviewing geometry", "agent": "analysisAgent"})
    step(0.6, {"kind": "verdict", "phase": "geometry", "passed": True, "issues": []})

    step(0.6, {"kind": "stage", "label": "Material planning", "agent": "materialsPlanningAgent"})
    step(0.5, {"kind": "materials_plan", "material": "PLA Plastic", "process": "3d_print",
               "rationale": "Light non-structural bracket; PLA prints cleanly at 5 mm walls."})

    step(0.6, {"kind": "stage", "label": "Building materials", "agent": "materialsAgent"})
    step(0.4, {"kind": "tool", "agent": "materialsAgent", "tool": "run_script", "step": 1})
    step(0.3, {"kind": "script", "agent": "materialsAgent",
               "code": "lib = app.materialLibraries.itemByName('Fusion 360 Material Library')\n"
                       "mat = lib.materials.itemByName('ABS Plastic')\n"
                       "for b in root.bRepBodies: b.material = mat"})
    step(0.6, {"kind": "script_result", "ok": True, "stdout": "Applied PLA Plastic to Bracket", "error": None})
    step(0.3, {"kind": "render"})
    step(0.3, {"kind": "build_done", "agent": "materialsAgent", "phase": "materials",
               "summary": "Material applied."})
    step(0.5, {"kind": "stage", "label": "Reviewing materials", "agent": "analysisAgent"})
    step(0.5, {"kind": "verdict", "phase": "materials", "passed": True, "issues": []})

    step(0.5, {"kind": "pipeline_done",
               "summary": "Built L-bracket in PLA Plastic. 1 body in the design."})


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_file(INDEX_HTML)


@app.route("/api/status")
def status():
    return jsonify({
        "model": llm.MODEL,
        "vision_model": llm.VISION_MODEL,
        "demo": DEMO,
        "busy": _busy,
        "agents": list(agents.AGENTS.keys()),
    })


@app.route("/api/events")
def events():
    def stream():
        q: queue.Queue = queue.Queue()
        with _subscribers_lock:
            _subscribers.append(q)
        try:
            yield _sse({"kind": "connected", "demo": DEMO})
            while True:
                try:
                    event = q.get(timeout=15)
                    yield _sse(event)
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            with _subscribers_lock:
                if q in _subscribers:
                    _subscribers.remove(q)

    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no",
                             "Connection": "keep-alive"})


def _save_reference_image(data_url: str) -> Path | None:
    """Decode a ``data:image/...;base64,...`` URL from the composer to a file.

    Returns the saved path, or None if the payload is missing/malformed.
    """
    if not isinstance(data_url, str) or "," not in data_url:
        return None
    header, _, b64 = data_url.partition(",")
    if "base64" not in header:
        return None
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw:
        return None
    llm.REFERENCE_PATH.write_bytes(raw)
    return llm.REFERENCE_PATH


@app.route("/api/message", methods=["POST"])
def message():
    global _busy
    payload = request.get_json(silent=True) or {}
    text = payload.get("text", "").strip()
    history = payload.get("history")
    if not isinstance(history, list):
        history = None
    reference_image = _save_reference_image(payload.get("image", ""))
    if not text and reference_image is None:
        return jsonify({"error": "empty message"}), 400
    with _busy_lock:
        if _busy:
            return jsonify({"error": "a run is already in progress"}), 409
        _busy = True
    _broadcast({"kind": "busy"})
    _broadcast({"kind": "user_message", "text": text})
    threading.Thread(target=_run_message, args=(text, history, reference_image),
                     daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/answer", methods=["POST"])
def answer():
    text = (request.get_json(silent=True) or {}).get("text", "").strip()
    ev = _pending_pause.get("event")
    if ev is None:
        return jsonify({"error": "no pause is waiting"}), 400
    _pending_pause["answer"] = text
    ev.set()
    return jsonify({"ok": True})


@app.route("/api/cancel", methods=["POST"])
def cancel():
    with _busy_lock:
        if not _busy:
            return jsonify({"error": "nothing is running"}), 400
    llm.request_cancel()
    # If a pause is waiting on the user's answer, unblock it immediately so
    # ask_user() returns right away instead of waiting out its hour-long timeout.
    ev = _pending_pause.get("event")
    if ev is not None:
        _pending_pause["answer"] = ""
        ev.set()
    return jsonify({"ok": True})


@app.route("/api/revert", methods=["POST"])
def revert():
    """Undo geometry back to a baseline recorded at the start of a design run.

    Called when the user edits an earlier message: the runs after it are being
    discarded from the transcript, so the geometry they built is discarded too.
    """
    payload = request.get_json(silent=True) or {}
    marker = payload.get("marker")
    params = payload.get("params") or []
    if not isinstance(marker, int) or marker < 0:
        return jsonify({"error": "marker must be a non-negative integer"}), 400
    if not isinstance(params, list):
        return jsonify({"error": "params must be a list"}), 400
    with _busy_lock:
        if _busy:
            return jsonify({"error": "a run is in progress"}), 409
    if DEMO:
        # No Fusion in demo mode — report success so the UI flow stays testable.
        return jsonify({"ok": True, "demo": True,
                        "rollback": {"attempted": False, "complete": True,
                                     "timeline_removed": 0, "params_removed": 0,
                                     "remaining": []}})
    try:
        response = llm.revert_design_to(marker, params,
                                        design_name=payload.get("design") or "")
    except llm.PipelineError as exc:
        return jsonify({"error": str(exc)}), 502
    if response.get("status") != "success":
        return jsonify({"error": response.get("error") or "revert failed"}), 502
    return jsonify({"ok": True, "rollback": response.get("rollback") or {},
                    "stdout": response.get("stdout", "")})


@app.route("/api/chats", methods=["GET"])
def get_chats():
    """Return the saved transcripts, or an empty set if nothing is stored yet."""
    empty = {"chats": [], "activeId": None}
    with _chats_lock:
        path = _chats_path()
        if not path.exists():
            return jsonify(empty)
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            # A corrupt store shouldn't wedge the app — the client still has its
            # own copy and will push it back up on the next save.
            print(f"  ! could not read {path.name}: {exc}")
            return jsonify(empty)
    if not isinstance(doc, dict) or not isinstance(doc.get("chats"), list):
        return jsonify(empty)
    return jsonify(doc)


@app.route("/api/chats", methods=["PUT"])
def put_chats():
    """Replace the saved transcripts wholesale."""
    raw = request.get_data()
    if len(raw) > MAX_CHATS_BYTES:
        return jsonify({"error": "payload too large"}), 413
    payload = request.get_json(silent=True) or {}
    chats = payload.get("chats")
    if not isinstance(chats, list):
        return jsonify({"error": "chats must be a list"}), 400
    doc = {"chats": chats, "activeId": payload.get("activeId"),
           "savedAt": time.time()}
    path = _chats_path()
    with _chats_lock:
        try:
            # Write-then-rename so a crash mid-write can't truncate the store —
            # same approach as the Fusion request/response files.
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            return jsonify({"error": f"could not save chats: {exc}"}), 500
    return jsonify({"ok": True, "count": len(chats)})


@app.route("/api/render")
def render():
    if llm.RENDER_PATH.exists():
        resp = send_file(llm.RENDER_PATH, mimetype="image/png")
        resp.headers["Cache-Control"] = "no-store"
        return resp
    return ("", 204)


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj)}\n\n"


# ─── Entry point ──────────────────────────────────────────────────────────────

def main():
    global DEMO
    parser = argparse.ArgumentParser(description="ai_CAD web GUI")
    parser.add_argument("--demo", action="store_true",
                        help="scripted run — no NVIDIA key or Fusion needed")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    DEMO = args.demo

    banner = "DEMO" if DEMO else llm.MODEL
    print(f"\n  ai_CAD GUI  ·  {banner}")
    print(f"  → http://{args.host}:{args.port}\n")
    app.run(host=args.host, port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
