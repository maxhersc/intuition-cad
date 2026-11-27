"""The design review: say what a real one has, look, critique, then `done`.

The research's parts passed their checklists and looked like diagrams
(research/renders/results_r1.png); agents looked at their own work at most
once a run. `AI_CAD_DESIGN_REVIEW=1` adds two tools: `intent` (before the
first build: what a real version of the object has) and `critique` (after
LOOKING at the latest build: every intent feature present or why not, every
issue left and why). `done` is refused until the design as it stands has been
looked at and critiqued. Off by default until exp3 measures it. Scripted model
and a fake CAD; the program tool is the authoring mode.
"""
import os

from _harness import check, report, section
from _scripted_model import FakeClient, reply

os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"
os.environ.pop("AI_CAD_AUTHORING", None)
os.environ.pop("AI_CAD_DELEGATE", None)

import design_checks  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402

STATE0 = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [], "timeline": []}
LIVE = {"state": STATE0}


def built(n):
    return {"design_name": "T", "parameters": [], "sketches": [], "components": [],
            "joints": [],
            "bodies": [{"name": "Box", "volume_cm3": 10.0, "is_solid": True,
                        "face_count": 6, "edge_count": 12, "bbox_fill": 1.0,
                        "base_footprint_mm2": 400.0,
                        "bounding_box_mm": {"min": [0, 0, 0], "max": [20, 20, 25]}}],
            "timeline": [{"index": i, "name": f"F{i}", "entity_type": "X"} for i in range(n)]}


def fake_script(script):
    n = len(LIVE["state"].get("timeline") or []) + 1
    LIVE["state"] = built(n)
    return {"status": "success", "stdout": "ok", "error": None, "render_updated": False,
            "state": LIVE["state"]}


def fake_request(kind, **kw):
    for path in (kw.get("render") or {}).values():
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
    return {"status": "success"}


pipeline.ensure_fusion_ready = lambda: None
pipeline.check_addin_current = lambda: None
pipeline.start_in_clean_document = lambda ctx: ""
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.review_image = lambda *a, **k: None
pipeline.sync_session = lambda sess: None
llm.send_request_to_fusion = fake_request
design_checks.check_geometry = lambda *a, **k: []


def run(*replies, sess_id="dr"):
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    client = FakeClient(*replies)
    llm._client = client
    LIVE["state"] = STATE0
    return one_agent.turn(pipeline, "a jewellery box", [], pipeline.get_session(sess_id)), client


def results(client):
    return [b for m in client.requests[-1]["messages"]
            if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"] if b.get("type") == "tool_result"]


def text(r):
    c = r["content"]
    return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict))


PROGRAM = ("program", {"code": 'P = {"l": 20}\nadd_body("Box", Part.makeBox(P["l"], 20, 25))\n',
                       "why": "the box"})
ACC = ("accept", {"items": [{"id": "h", "says": "25 mm tall", "kind": "size", "axis": "z",
                             "mm": 25, "tol_mm": 0.5}]})
INTENT = ("intent", {"features": [
    {"feature": "pin hinge with knuckles", "why": "a real box hinges on a pin"},
    {"feature": "lid lip", "why": "locates the lid"},
    {"feature": "rounded outside edges", "why": "finish"}]})
LOOK = ("look", {"view": "iso"})
GOOD = ("critique", {"features": [
    {"feature": "pin hinge with knuckles", "present": True},
    {"feature": "lid lip", "present": False, "why": "the lid sits in a recess instead"},
    {"feature": "Rounded outside edges", "present": True}], "issues": []})

section("off by default: no review tools, no gate")
os.environ.pop("AI_CAD_DESIGN_REVIEW", None)
names = [t["name"] for t in one_agent.tools()]
check("no intent or critique tool", "intent" not in names and "critique" not in names)
check("the prompt has no review section", "DESIGN REVIEW" not in one_agent.system_text())
result, client = run(reply(ACC, PROGRAM), reply(("done", {"summary": "a box"})), sess_id="dr-off")
check("done is accepted with no look and no critique", result.kind == "run"
      and results(client)[-1].get("is_error") is not True, [text(r)[:80] for r in results(client)])

section("on: intent first, then build, look, critique, done")
os.environ["AI_CAD_DESIGN_REVIEW"] = "1"
names = [t["name"] for t in one_agent.tools()]
check("intent and critique are offered", {"intent", "critique"} <= set(names))
check("the prompt says how the review works", "DESIGN REVIEW" in one_agent.system_text())
result, client = run(
    reply(ACC, PROGRAM),                                     # 0, 1
    reply(("intent", {"features": [{"feature": "x", "why": "y"}]})),   # 2
    reply(INTENT, PROGRAM),                                  # 3, 4
    reply(("done", {"summary": "a box"})),                   # 5
    reply(GOOD),                                             # 6
    reply(LOOK),                                             # 7
    reply(("critique", {"features": GOOD[1]["features"][:2], "issues": []})),   # 8
    reply(("critique", {"features": [dict(GOOD[1]["features"][1], why="")]
                        + [GOOD[1]["features"][0], GOOD[1]["features"][2]], "issues": []})),  # 9
    reply(GOOD),                                             # 10
    reply(PROGRAM),                                          # 11
    reply(("done", {"summary": "a box"})),                   # 12
    reply(LOOK, GOOD),                                       # 13, 14
    reply(("done", {"summary": "a box with a pin hinge"})),  # 15
    sess_id="dr-on")
res = results(client)
said = [text(r) for r in res]
bad = [r.get("is_error") is True for r in res]
check("a program before intent is refused", bad[1] and "`intent`" in said[1], said[1])
check("an intent of one feature is refused", bad[2] and "3 to 12" in said[2], said[2])
check("an intent of three is noted, and the program then builds", not bad[3] and not bad[4],
      said[3:5])
check("done before any critique is refused, naming look and critique",
      bad[5] and "critique" in said[5] and "`look`" in said[5], said[5])
check("a critique before looking is refused", bad[6] and "Look at the design" in said[6], said[6])
check("a critique that skips an intent feature is refused, naming it",
      bad[8] and "rounded outside edges" in said[8], said[8])
check("an absent feature with no why is refused", bad[9] and "needs `why`" in said[9], said[9])
check("a full critique is noted, with the count", not bad[10] and "2/3" in said[10], said[10])
check("a new build after the critique makes done refuse again", bad[12], said[12])
check("look, critique again, and done ends the run",
      not bad[13] and not bad[14] and result.kind == "run"
      and "pin hinge" in result.text, (said[13:], result.text[:80]))
os.environ.pop("AI_CAD_DESIGN_REVIEW", None)

raise SystemExit(report(min_checks=15))
