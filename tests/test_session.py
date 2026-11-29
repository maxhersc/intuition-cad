"""The design session: plain data, saved per run, and kept in step with Fusion.

Three halves, each driven through the real code rather than asserted:

* `session.py` on its own — round-trips, the loader's refusals, and every
  verdict `compare` can reach, including the ones that must NOT fire.
* The real one-agent turn with a session: `context.json` is written on every
  exit, a fresh registry loads it back, and notes made before a run reach it.
* The real fast path and `sync_session`: a parameter changed outside a run is
  folded into the plan (the document wins), and a hand-made change is sticky.
"""

import json
from pathlib import Path

from _harness import check, report, section

import llm
import pipeline
import session as S

# ═══════════════════════════════════════════════════════════════════════════
section("a session is plain data and round-trips through JSON")

s = S.DesignSession(id="abc", brief="a mug", requirements={"part": "mug"},
                    plan={"parameters": [{"name": "h", "value_mm": 95}],
                          "steps": ["1. x"]},
                    research_requests=[["q", "a"]], gated="key")
s.add_note("wall 3 mm")
text = json.dumps(s.to_dict())
back = S.DesignSession.from_dict(json.loads(text))
check("it serialises with the standard library alone", isinstance(text, str))
check("  and every field comes back", back is not None and back.to_dict() == s.to_dict())
check("another schema is not guessed at",
      S.DesignSession.from_dict({**s.to_dict(), "schema": 999}) is None)
check("a record with no id is not a session",
      S.DesignSession.from_dict({**s.to_dict(), "id": ""}) is None)
check("unknown fields are dropped rather than fatal",
      S.DesignSession.from_dict({**s.to_dict(), "future": 1}) is not None)
check("has_design is false for a new conversation",
      not S.DesignSession(id="x").has_design())
check("  and true once there is a spec", s.has_design())

section("a new design keeps only the notes made since the last run")
s2 = S.DesignSession(id="n", last_run="run1", requirements={"part": "old"})
s2.notes = [{"text": "old note", "after_run": "run0"}]
s2.add_note("new note")
check("the note is stamped with the latest run",
      s2.notes[-1]["after_run"] == "run1")
check("pending_notes are the ones since that run", s2.pending_notes() == ["new note"])
s2.start_new_design("a vase")
check("a new design forgets the old spec", s2.requirements is None)
check("  keeps the brief it was given", s2.brief == "a vase")
check("  and carries only the pending note", s2.note_texts() == ["new note"])

section("save and load: a pointer per session, context.json per run")
logs = Path(llm.LOG_DIR)
run_a = logs / "run_a"
check("save reports success", S.save(s, run_a))
check("context.json is in the run's own directory", (run_a / "context.json").exists())
check("the pointer names that run",
      json.loads(S.pointer_path("abc", logs).read_text())["run"] == "run_a")
loaded = S.load("abc", logs)
check("load returns the same design", loaded is not None and loaded.plan == s.plan)
check("a session nobody saved loads as None", S.load("nobody", logs) is None)
S.pointer_path("abc", logs).write_text("{not json")
check("a corrupt session file is None, never a raise", S.load("abc", logs) is None)
S.save(s, run_a)
check("the session's own file holds its latest state",
      json.loads(S.pointer_path("abc", logs).read_text())["context"]["plan"] == s.plan)

section("between runs: the session's own file, never a run's record")
record = (run_a / "context.json").read_text()
s.add_note("decided between runs")
check("save_current reports success", S.save_current(s, logs))
check("  the run's context.json is untouched", (run_a / "context.json").read_text() == record)
check("  and a restart sees the note",
      "decided between runs" in S.load("abc", logs).note_texts())
first = S.DesignSession(id="before-any-run")
first.add_note("wall 3 mm")
S.save_current(first, logs)
check("a note made before any run survives a restart",
      S.load("before-any-run", logs).note_texts() == ["wall 3 mm"])
check("save_current never raises", S.save_current(s, Path("/dev/null/x")) is False)

section("a session file written before it carried the state still loads")
S.pointer_path("legacy", logs).write_text(json.dumps({"session": "legacy", "run": "run_leg"}))
(logs / "run_leg").mkdir(exist_ok=True)
(logs / "run_leg" / "context.json").write_text(
    json.dumps(S.DesignSession(id="legacy", brief="old").to_dict()))
check("it is read through the run's context.json", S.load("legacy", logs).brief == "old")
(logs / "run_leg" / "context.json").write_text("{not json")
check("  and a corrupt one there is None, never a raise", S.load("legacy", logs) is None)
# A REAL session file outside the log directory, so the refusal is the guard
# and not the file simply being absent.
outside = logs.parent / f"{logs.name}-outside"
S.save(S.DesignSession(id="evil", brief="planted"), outside)
S.pointer_path("evil", logs).write_text(
    json.dumps({"run": f"../{outside.name}"}))
check("a pointer that escapes the log dir is refused", S.load("evil", logs) is None)
S.pointer_path("other", logs).write_text(json.dumps({"run": "run_a"}))
check("a pointer to another session's run is refused",
      S.load("other", logs) is None)
check("an id with path characters becomes a safe filename",
      "/" not in S.safe_id("../../etc") and S.safe_id("../../etc"))
check("save never raises, even into an impossible directory",
      S.save(s, Path("/dev/null/x")) is False)

section("a write that dies part way leaves the previous session readable")
# Simulated crash: any file opened for writing under the log directory gets
# half its text and then the disk "fills". `Path.write_text` opens through
# `Path.open` too, so a non-atomic write is hit exactly like the atomic one —
# which is what lets this go red if the atomic write is ever taken out.

real_path_open = Path.open


class _HalfThenFail:
    def __init__(self, handle):
        self.handle = handle

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.handle.close()
        return False

    def write(self, data):
        self.handle.write(data[: len(data) // 2])
        self.handle.flush()
        raise OSError(28, "No space left on device")

    def flush(self):
        self.handle.flush()

    def fileno(self):
        return self.handle.fileno()


def _crashing_open(self, mode="r", *args, **kwargs):
    handle = real_path_open(self, mode, *args, **kwargs)
    if "w" in mode and str(self).startswith(str(logs)):
        return _HalfThenFail(handle)
    return handle


durable = S.DesignSession(id="durable", brief="a mug", requirements={"part": "mug"})
durable.add_note("before the crash")
run_d = logs / "run_durable"
S.save(durable, run_d)
before_pointer = S.pointer_path("durable", logs).read_text()
before_record = (run_d / "context.json").read_text()

durable.add_note("lost in the crash")
Path.open = _crashing_open
try:
    ok_current = S.save_current(durable, logs)
    ok_save = S.save(durable, run_d)
finally:
    Path.open = real_path_open
check("a crashed save_current reports failure rather than raising", ok_current is False)
check("a crashed save reports failure rather than raising", ok_save is False)
check("  the session file is byte-for-byte what it was",
      S.pointer_path("durable", logs).read_text() == before_pointer)
check("  the run's context.json is byte-for-byte what it was",
      (run_d / "context.json").read_text() == before_record)
reloaded = S.load("durable", logs)
check("  so a restart loads the previous state, not nothing",
      reloaded is not None and reloaded.note_texts() == ["before the crash"])
leftovers = [p.name for d in (logs / S.POINTER_DIR, run_d) for p in d.iterdir()
             if p.name.endswith(".tmp")]
check("  and no temporary file is left behind", not leftovers, leftovers)

real_replace = S.os.replace
S.os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError("rename failed"))
try:
    check("a failed rename reports failure", S.save_current(durable, logs) is False)
finally:
    S.os.replace = real_replace
check("  the session file is untouched by it",
      S.pointer_path("durable", logs).read_text() == before_pointer)
check("  and its temporary file is removed",
      not [p for p in (logs / S.POINTER_DIR).iterdir() if p.name.endswith(".tmp")])
check("a write that succeeds is complete and loads",
      S.save_current(durable, logs)
      and S.load("durable", logs).note_texts() == ["before the crash", "lost in the crash"])

section("a restart treats a corrupt session file as no saved session")
import pipeline as _pipeline
whole = S.pointer_path("durable", logs).read_text()
cases = {
    "truncated half way": whole[: len(whole) // 2],
    "truncated to one byte": whole[:1],
    "empty": "",
    "not UTF-8": b"\xff\xfe\x00garbage",
    "JSON null": "null",
    "a JSON list": "[1, 2]",
    "context that is a list": json.dumps({"session": "durable", "context": []}),
    "a field of the wrong type": json.dumps(
        {"session": "durable", "context": {**durable.to_dict(), "plan": "not a plan"}}),
    "notes that are a string": json.dumps(
        {"session": "durable", "context": {**durable.to_dict(), "notes": "oops"}}),
    "deeply nested junk": "[" * 100_000,
}
for label, content in cases.items():
    target = S.pointer_path("durable", logs)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content)
    try:
        got = S.load("durable", logs)
        check(f"{label}: load is None", got is None, got)
    except Exception as exc:                                    # noqa: BLE001
        check(f"{label}: load is None", False, f"raised {type(exc).__name__}: {exc}")
    _pipeline._sessions.pop("durable", None)
    try:
        fresh = _pipeline.get_session("durable")
        check(f"  {label}: a restart starts a new conversation, no raise",
              fresh.id == "durable" and not fresh.has_design())
    except Exception as exc:                                    # noqa: BLE001
        check(f"  {label}: a restart starts a new conversation, no raise", False,
              f"raised {type(exc).__name__}: {exc}")
S.pointer_path("durable", logs).write_text(whole)
_pipeline._sessions.pop("durable", None)


section("research survives the trip, without the page text")
import research as R
found = R.Research(subject="Pi 5", summary="board",
                   facts=[R.Fact(field="width", value="85 mm", value_mm=85.0,
                                 status=R.VERIFIED, profile_mm=[(1.0, 2.0)])],
                   sources=[R.Source(url="https://x", text="SECRET PAGE TEXT")])
as_dict = S.research_to_dict(found)
check("the page text is not stored", "SECRET PAGE TEXT" not in json.dumps(as_dict))
again = S.research_from_dict(json.loads(json.dumps(as_dict)))
check("a verified fact is still verified", len(again.verified()) == 1)
check("  and its profile is tuples again", again.facts[0].profile_mm == [(1.0, 2.0)])
check("nothing becomes None, not a crash", S.research_from_dict(None) is None)


# ═══════════════════════════════════════════════════════════════════════════
section("compare: every verdict, and the silence that matters")

def st(bodies=(("Mug", 90.0),), params=(("h", 95.0),), timeline=4):
    return {"bodies": [{"name": n, "volume_cm3": v} for n, v in bodies],
            "parameters": [{"name": n, "value_mm": v, "expression": f"{v} mm"}
                           for n, v in params],
            "timeline": [{}] * timeline}

base = S.snapshot(st())
check("the same document matches", S.compare(base, st()).kind == S.MATCH)
check("a state that could not be read is unknown", S.compare(base, None).kind == S.UNKNOWN)
v = S.compare(base, st(bodies=(("Mug", 110.0),), params=(("h", 115.0),)))
check("a parameter changed with the geometry following is EDITED", v.kind == S.EDITED, v)
check("  and it names the parameter", v.parameters == {"h": (95.0, 115.0)})
v = S.compare(base, st(timeline=5))
check("a feature added by hand is DIVERGED", v.kind == S.DIVERGED, v)
v = S.compare(base, st(bodies=(("Mug", 90.0), ("Knob", 3.0)), timeline=6))
check("a body added by hand is DIVERGED", v.kind == S.DIVERGED and "Knob" in v.detail, v)
v = S.compare(base, st(bodies=(("Mug", 70.0),)))
check("a body reshaped with no parameter behind it is DIVERGED",
      v.kind == S.DIVERGED and "reshaped" in v.detail, v)
v = S.compare(base, st(bodies=(("Mug", 70.0),), params=(("h", 80.0),), timeline=5))
check("a hand-made change beside a parameter change is still DIVERGED, "
      "and the parameter is still reported",
      v.kind == S.DIVERGED and v.parameters == {"h": (95.0, 80.0)}, v)
v = S.compare(base, st(bodies=(("Vase", 50.0),), params=()))
check("a document holding none of the session's bodies is FOREIGN", v.kind == S.FOREIGN, v)
check("a session with no bodies saved has nothing to be foreign to",
      S.compare(S.snapshot({}), st()).kind != S.FOREIGN)
check("float noise in a parameter is not an edit",
      S.compare(base, st(params=(("h", 95.0004),))).kind == S.MATCH)

section("fold_parameters: the document wins, and nothing is mutated")
plan = {"parameters": [{"name": "h", "value_mm": 95, "description": "height"},
                       {"name": "w", "value_mm": 3}], "steps": []}
new, lines = S.fold_parameters(plan, {"h": (95.0, 115.0)})
check("the moved parameter takes the document's value",
      new["parameters"][0]["value_mm"] == 115.0)
check("  its description is kept", new["parameters"][0]["description"] == "height")
check("  the other parameter is untouched", new["parameters"][1] == {"name": "w", "value_mm": 3})
check("  the caller's plan is not mutated", plan["parameters"][0]["value_mm"] == 95)
check("  and the change is described", lines and "115" in lines[0])
check("a plan in another shape is left alone",
      S.fold_parameters({"parameters": "junk"}, {"h": (1, 2)})[0] == {"parameters": "junk"})


# ═══════════════════════════════════════════════════════════════════════════
section("the real one-agent turn saves its session on every exit")
# This drove the ten-agent `run_pipeline` until it was removed
# (PIPELINE_REMOVAL.md); the one agent's turn opens the same `_metered_run`.
import os  # noqa: E402
import types  # noqa: E402
import one_agent  # noqa: E402
import providers  # noqa: E402
from _scripted_model import FakeClient, reply  # noqa: E402

os.environ.setdefault("ANTHROPIC_API_KEY", "sk-ant-test")
os.environ["AI_CAD_HELD"] = "0"          # the fake CAD has nothing to slide
STATE = {
    "design_name": "T",
    "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                "face_count": 12, "edge_count": 20, "bbox_fill": 0.31,
                "base_footprint_mm2": 2827.4,
                "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}],
    "sketches": [],
    "parameters": [{"name": "body_height", "value_mm": 95.0, "expression": "95 mm"}],
    "timeline": [{"index": i, "name": n, "entity_type": e} for i, (n, e) in enumerate(
        [("P", "Sketch"), ("R", "RevolveFeature"), ("S", "ShellFeature"),
         ("F", "FilletFeature"), ("C", "ChamferFeature")])],
}
LIVE = {"state": STATE}
pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = lambda script: {
    "status": "success", "stdout": "ok", "error": None, "render_updated": False,
    "state": {**STATE, "timeline": STATE["timeline"] + [{"name": "X"}]}}
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "accept"
pipeline.review_image = lambda *a, **k: None
BOX = ("extrude_rectangle", {"body_name": "MugBody", "length_mm": 84, "width_mm": 84,
                             "height_mm": 95, "why": "the body"})


def turn(sess, *replies, client=None):
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "low"}))
    llm._client = client or FakeClient(*replies)
    return one_agent.turn(pipeline, "a mug", [], sess)


sess = pipeline.get_session("gui-1")
sess.add_note("it is for a child, keep it light")
ACC = ("accept", {"items": [{"id": "tall", "says": "95 mm tall", "kind": "size",
                             "axis": "z", "mm": 95, "tol_mm": 0.5}]})
client = FakeClient(reply(ACC, BOX), reply(("done", {"summary": "a mug"})))
result = turn(sess, client=client)
check("the turn built and ended", result.kind == "run" and sess.ended == "completed",
      (result, sess.ended))
run_dir = logs / sess.last_run
check("the session names the run it came from", sess.last_run and run_dir.is_dir())
ctx_file = run_dir / "context.json"
check("context.json is beside summary.txt",
      ctx_file.exists() and (run_dir / "summary.txt").exists())
saved = json.loads(ctx_file.read_text())
check("  it holds the recipe and the plan the agent's actions made",
      saved["recipe"][0]["action"] == "extrude_rectangle"
      and len(saved["plan"]["steps"]) == 1)
check("  and the snapshot of the document the run ended in",
      saved["snapshot"]["bodies"] == ["MugBody"])
check("  ended says how", saved["ended"] == "completed")
first_text = json.dumps(client.requests[0]["messages"])
check("the note made before the run reached the agent",
      "keep it light" in first_text)
check("  under its own heading", "DECISIONS MADE WITH THE PERSON" in first_text)

pipeline._sessions.clear()
restored = pipeline.get_session("gui-1")
check("a restarted process loads the design back", restored.plan == sess.plan
      and restored.recipe == sess.recipe)
check("  under the same run", restored.last_run == sess.last_run)
check("another session id does not see it", not pipeline.get_session("gui-2").has_design())
check("no session id gets a per-process session",
      pipeline.get_session(None).id == pipeline._PROCESS_SESSION)

section("a failed run saves its session too")


def _fail(**kw):
    raise pipeline.PipelineError("scripted failure")


failing = pipeline.get_session("gui-3")
try:
    turn(failing, client=types.SimpleNamespace(messages=types.SimpleNamespace(stream=_fail)))
    check("the scripted failure raised", False)
except pipeline.PipelineError:
    pass
check("the session was saved on the failure exit",
      (logs / failing.last_run / "context.json").exists())
check("  with how it ended", failing.ended.startswith("failed"), failing.ended)
check("  and the brief the run got as far as", failing.brief == "a mug", failing.brief)


# ═══════════════════════════════════════════════════════════════════════════
section("sync_session: the document wins over the stored plan")

sess = pipeline.get_session("gui-1")
# A design whose plan states the parameter, as a program's `P` does.
sess.plan["parameters"] = [{"name": "body_height", "value_mm": 95, "description": "H"}]
LIVE["state"] = {**STATE, "bodies": [{**STATE["bodies"][0], "volume_cm3": 110.0}],
                 "parameters": [{"name": "body_height", "value_mm": 115.0,
                                 "expression": "115 mm"}]}
v = pipeline.sync_session(sess)
check("a parameter changed in Fusion is EDITED", v.kind == S.EDITED, v)
check("  its value is folded into the plan",
      sess.plan["parameters"][0]["value_mm"] == 115.0)
check("  so the plan is no longer the gated plan",
      pipeline._plan_substance(sess.plan) != sess.gated)
check("  the change is recorded as a note",
      any("body_height" in n for n in sess.note_texts()))
v2 = pipeline.sync_session(sess)
check("  and it is reported once, not every turn", v2.kind == S.MATCH, v2)

LIVE["state"] = {**LIVE["state"], "timeline": LIVE["state"]["timeline"] + [{"name": "Hand"}]}
v = pipeline.sync_session(sess)
check("a feature added by hand is DIVERGED", v.kind == S.DIVERGED)
check("  and recorded on the session", sess.sync == S.DIVERGED and sess.sync_detail)
pipeline.sync_session(sess)
check("DIVERGED is sticky: a quiet next turn does not clear it", sess.sync == S.DIVERGED)

LIVE["state"] = {"bodies": [{"name": "SomethingElse", "volume_cm3": 1.0}],
                 "parameters": [], "timeline": []}
kept = dict(sess.snapshot)
v = pipeline.sync_session(sess)
check("another document is FOREIGN", v.kind == S.FOREIGN)
check("  and its contents do not replace the session's snapshot", sess.snapshot == kept)

pipeline.get_fusion_state = lambda *a, **k: (_ for _ in ()).throw(pipeline.PipelineError("no bridge"))
v = pipeline.sync_session(sess)
check("no bridge is UNKNOWN, never a raise", v.kind == S.UNKNOWN)
check("a session with no design reads nothing at all",
      pipeline.sync_session(S.DesignSession(id="empty")).kind == S.MATCH)


# ═══════════════════════════════════════════════════════════════════════════
# The fast path that set one Fusion parameter and recomputed was removed with
# Fusion; on the kernel an edit replays the recipe (`test_rewind`), which this
# module's recipe section below covers.
check("the one-global memory it replaces is gone",
      not hasattr(pipeline, "_last_requirements"))

section("the build's recipe lives on the session, so a later edit can replay it")
_recipe = [{"seq": 0, "action": "extrude_rectangle",
            "args": {"body_name": "Box", "height_mm": "height"},
            "timeline_before": 0, "params_before": ["height"]}]
_rs = S.DesignSession(id="r", recipe=_recipe)
_back = S.DesignSession.from_dict(json.loads(json.dumps(_rs.to_dict())))
check("a recipe round-trips through JSON",
      _back is not None and _back.recipe == _recipe)
check("a recipe that is not a list is not a session we can read",
      S.DesignSession.from_dict({**_rs.to_dict(), "recipe": "oops"}) is None)
check("a session written before recipes existed loads with none",
      S.DesignSession.from_dict({k: v for k, v in _rs.to_dict().items()
                                 if k != "recipe"}).recipe == [])
_ctx = pipeline.PipelineContext(brief="box")
_ctx.recipe = list(_recipe)
_sess = S.DesignSession(id="absorb")
pipeline._absorb(_sess, _ctx, "completed")
check("a run that built hands its recipe to the session",
      _sess.recipe == _recipe)
_ctx2 = pipeline.PipelineContext(brief="box")
pipeline._absorb(_sess, _ctx2, "completed")
check("  ...and one that built nothing in place leaves the last one standing",
      _sess.recipe == _recipe)
check("  ...and a run started from the session carries it",
      pipeline._context_from_session(_sess).recipe == _recipe)

# The acceptance list (MAX-44) belongs to the design: it is folded back into the
# session, read back by the next turn, saved with it, and forgotten with it.
_item = {"id": "tall", "says": "60 mm tall", "kind": "size", "axis": "z",
         "lo": 59.0, "hi": 61.0, "revised": 1, "was": "z extent: 59 to 61 mm"}
_ctx3 = pipeline.PipelineContext(brief="box")
_ctx3.acceptance = [_item]
_sess3 = S.DesignSession(id="acc")
pipeline._absorb(_sess3, _ctx3, "not done (1 acceptance item not met)")
check("a run folds its acceptance list into the session",
      _sess3.acceptance == [_item] and _sess3.ended.startswith("not done"))
check("  ...which survives the file", S.DesignSession.from_dict(
    json.loads(json.dumps(_sess3.to_dict()))).acceptance == [_item])
check("  ...and the next turn's context starts from it, as a copy",
      pipeline._context_from_session(_sess3).acceptance == [_item]
      and pipeline._context_from_session(_sess3).acceptance is not _sess3.acceptance)
_sess3.start_new_design("a vase")
check("  ...and a new design forgets it", _sess3.acceptance == [])

raise SystemExit(report(min_checks=104))
