"""The app's design reviewer (`reviewer.py`, DESIGN_REVIEW.md): a scripted lead and
a scripted reviewer, a fake pool.

One scripted model AT THE SDK BOUNDARY answers both: a review runs while the lead
waits, so the answers are one queue in order. The CAD bridge is a fake and the pool's
members are fakes with their own copy of the part. What is asserted is what the
HARNESS does: the tool is off unless switched on; the reviewer runs on a COPY with
tools that only read; it opens with the packet and pictures and with nothing of the
builder's reasoning; every finding reaches the lead, a missing field said to be
missing; nothing gates `done`; a reviewer that crashes, never reports or cannot get
a copy is a line in words; tokens are metered as `worker:review`. The real kernel
is `test_kernel_reviewer`. **No live run has been made.**
"""

import json
import os
import re
from pathlib import Path

from _harness import check, report, section
from _scripted_model import FakeClient, reply

import delegate
import kernel_client
import kernel_pool
import ledger
import llm
import one_agent
import pipeline
import providers
import review_packet
import reviewer

os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"
for name in ("AI_CAD_CONDITION", "AI_CAD_DELEGATE", "AI_CAD_REVIEWER",
             "AI_CAD_REVIEW_MODEL", "ATHENA_ARM"):
    os.environ.pop(name, None)

PNG = b"\x89PNG\r\n\x1a\n"
EMPTY = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [],
         "timeline": []}
LIVE = {"state": EMPTY}
SCRIPTS: list[str] = []


def body_state(n):
    return {"design_name": "T", "sketches": [],
            "parameters": [{"name": "SECRETPARAM", "value_mm": 2}],
            "bodies": [{"name": "Box", "volume_cm3": 10.0, "is_solid": True,
                        "face_count": 6, "edge_count": 12, "bbox_fill": 1.0,
                        "base_footprint_mm2": 400.0, "kind": "made",
                        "bounding_box_mm": {"min": [0, 0, 0], "max": [20, 20, 25]}}],
            "timeline": [{"index": i, "name": f"SECRETSTEP{i}", "entity_type": "X"}
                         for i in range(n)]}


def fake_script(script):
    SCRIPTS.append(script)
    LIVE["state"] = body_state(len(SCRIPTS))
    return {"status": "success", "stdout": "ok", "error": None,
            "render_updated": False, "state": LIVE["state"]}


pipeline.ensure_fusion_ready = lambda: None
pipeline.check_addin_current = lambda: None
pipeline.start_in_clean_document = lambda ctx: ""
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "ok"
pipeline.review_image = lambda *a, **k: None
pipeline.sync_session = lambda sess: None
llm.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
import backend  # noqa: E402
backend.is_kernel = lambda: True

MEASURED = {
    "joint_records": {"joints": [], "links": []},
    "wall_thickness": {"bodies": [{"body": "Box", "min_mm": 3.0, "thinnest": [
        {"thickness_mm": 3.0, "from_mm": [10, 10, 0], "to_mm": [10, 10, 3],
         "at_mm": [10, 10, 1.5]}]}], "summary": "Box 3 mm"},
    "interference": {"pairs": [], "summary": "no shared volume"},
    "held": {"summary": "HELD: nothing can slide"},
    "mass": {"bodies": [], "missing": ["Box"], "summary": "mass"},
    "part_pairs": {"parts": [], "pairs": []},
    "distance": {"mm": 3.5, "summary": "3.5 mm apart"},
}


class FakeMember:
    """A pool kernel holding its own copy of the part."""

    def __init__(self, copy_of):
        self.state = json.loads(json.dumps(copy_of))
        self.asked, self.designs_seen = [], set()
        self.folder = Path("/nonexistent")

    def request(self, kind, timeout=None, poll=None, **kw):
        self.asked.append((kind, kw))
        self.designs_seen.add(kw.get("design"))
        if kind == "get_state":
            return {"status": "success", "state": self.state}
        if kind == "measure":
            if kw["query"] not in MEASURED:
                return {"status": "failure", "error": f"KernelError: no {kw['query']}"}
            return {"status": "success", "measurement": MEASURED[kw["query"]]}
        if kind == "render":
            for path in kw["render"].values():
                Path(path).write_bytes(PNG)
            return {"status": "success", "drawn": {}}
        raise AssertionError(f"a review asked the copy to {kind}")


class FakePool:
    def __init__(self):
        self.size, self.members, self.released, self.fail = 2, [], [], None

    def fork(self, design=None, wait=0.0):
        if self.fail:
            raise self.fail
        member = FakeMember(LIVE["state"])
        self.members.append(member)
        return member

    def release(self, member):
        self.released.append(member)


class DesignsKernel:
    """The design's own kernel: the run log may ask where its picture is, and a
    review that sends it a request has left its copy."""

    def request(self, kind, **kw):
        raise AssertionError(f"a review asked the design's own kernel to {kind}")


_theirs = DesignsKernel()
kernel_client.shared = lambda: _theirs

CAPTURED: list = []
_real_handle = reviewer.handle


def _spy(run_, args):
    text, bad = _real_handle(run_, args)
    CAPTURED.append((text, bad, run_))
    return text, bad


reviewer.handle = _spy


def run(*replies, user="make a 25 mm box", sess_id="r1", pool=None, history=()):
    client = FakeClient(*replies)
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    llm._client = client
    llm.reset_tokens()
    pool = pool or FakePool()
    delegate.use_pool(pool)
    SCRIPTS.clear()
    CAPTURED.clear()
    LIVE["state"] = EMPTY
    sess = pipeline.get_session(sess_id)
    result = one_agent.turn(pipeline, user, list(history), sess)
    return result, sess, client, pool


ACC = ("accept", {"items": [{"id": "height", "says": "a box 25 mm tall",
                             "kind": "size", "axis": "z", "mm": 25, "tol_mm": 0.5}]})
BUILD = ("extrude_rectangle", {"body_name": "Box", "length_mm": 20, "width_mm": 20,
                               "height_mm": 25, "why": "SECRETWHY it was quicker"})
REVIEW = ("review", {})
DONE = ("done", {"summary": "SECRETDONE a box"})
FINDINGS = [
    {"where": "Box, top face z = 25", "finding": "there is no way in",
     "measured": "3 mm wall", "basis": "the request asks for a box"},
    {"finding": "nothing says the material"},
    "a bare sentence",
]
REPORT = ("report", {"findings": FINDINGS, "summary": "walls and holding"})


def texts(request):
    """Every piece of text the model was sent in one request."""
    return json.dumps(request["messages"])


try:
    section("off unless switched on")
    check("by default the one agent is not offered `review`", not reviewer.enabled())
    result, sess, client, pool = run(reply(DONE), sess_id="r-off")
    check("  ...its tool list does not carry it",
          "review" not in [t["name"] for t in client.requests[0]["tools"]])
    result, sess, client, pool = run(reply(ACC, BUILD), reply(REVIEW), reply(DONE),
                                     sess_id="r-off2")
    check("  ...and calling it anyway is answered in words, with no copy made",
          CAPTURED[-1][1] and "not available" in CAPTURED[-1][0] and not pool.members,
          CAPTURED[-1][:2])
    os.environ["AI_CAD_REVIEWER"] = "1"
    check("AI_CAD_REVIEWER=1 switches it on", reviewer.enabled())
    os.environ["ATHENA_ARM"] = "freecad-plus"
    check("  ...but never in a research arm", not reviewer.enabled())
    os.environ.pop("ATHENA_ARM")
    spec = reviewer.tool()
    check("the tool takes no argument: the builder cannot tell the reviewer what to think",
          spec["input_schema"]["properties"] == {})
    check("  ...says it is a copy, findings unverified, `done` not reading them, and costs",
          all(w in spec["description"] for w in ("did not build", "on a copy", "not verified",
                                                  "`done` does not read them", "tokens")))
    check("  ...and is the same on every call", spec == reviewer.tool())
    check("`review` is not in the base tool list (what the MCP server offers from)",
          "review" not in [t["name"] for t in one_agent.tools()])

    section("one review: on a copy, from the packet, findings back to the builder")
    os.environ["AI_CAD_REVIEW_MODEL"] = "claude-reviewer"
    result, sess, client, pool = run(
        reply(ACC, BUILD, text="SECRETTHOUGHT about the box"),
        reply(REVIEW),
        reply(("state", {}), ("check", {}),
              ("measure", {"query": "distance", "args": {"a": "Box", "b": [0, 0, 40]}}),
              ("render", {"view": "front", "section": {"axis": "x", "at": 10}})),
        reply(REPORT),
        reply(DONE),
        user="make a 25 mm box with SECRETNOTHING removed",
        sess_id="r-one",
        history=[{"user": "it should be blue", "assistant": "SECRETREPLY ok"}])
    check("the run completed with the lead's summary: no finding gates `done`",
          result.text.startswith("SECRETDONE a box"), result.text[:300])
    mine = [r for r in client.requests if r["model"] == "claude-reviewer"]
    leads = [r for r in client.requests if r["model"] != "claude-reviewer"]
    check("two reviewer calls on the review model, three of the lead's",
          len(mine) == 2 and len(leads) == 3, (len(mine), len(leads)))
    check("the lead was offered `review`", "review" in [t["name"] for t in leads[0]["tools"]])
    names = [t["name"] for t in mine[0]["tools"]]
    check("the reviewer's tools only read, and report",
          names == ["state", "check", "measure", "simulate", "part", "render", "report"], names)
    system = json.dumps(mine[0]["system"])
    check("its instruction is the role and the shape of an answer",
          "You did not build this design" in system and "No score" in system
          and "`report` once" in system)
    opening = mine[0]["messages"][0]["content"]
    said = "\n".join(b.get("text", "") for b in opening)
    shots = [b for b in opening if b["type"] == "image"]
    check("it opens with the packet and its pictures, the last block cached",
          "# Review packet" in said and len(shots) >= 8
          and opening[-1].get("cache_control") == {"type": "ephemeral"}
          and not any("cache_control" in b for b in opening[:-1]), (len(shots), said[:300]))
    check("each picture is named with what it shows",
          "01-iso-named.png: outside" in said)
    check("the request and the list measured again are in it",
          "SECRETNOTHING removed" in said and "height" in said and "PASS" in said, said[:1500])
    # the user's words are the user's, whatever they hold; the builder's are not shown
    shown = json.dumps([r["messages"] for r in mine])
    hidden = [w for w in ("SECRETWHY", "SECRETTHOUGHT", "SECRETREPLY", "SECRETPARAM",
                          "SECRETSTEP", "extrude_rectangle") if w in shown]
    check("nothing of the builder's reaches the reviewer: no why, thought, reply, "
          "parameter, timeline or recipe", not hidden, hidden)
    check("an earlier request of the person's is shown as theirs", "it should be blue" in said)
    results = [b for b in mine[1]["messages"][-1]["content"] if b["type"] == "tool_result"]
    check("every reading tool answered", len(results) == 4
          and not any(b.get("is_error") for b in results), results)
    check("  `state` is the copy's, without the builder's parameters or timeline",
          "Box" in json.dumps(results[0]) and "SECRET" not in json.dumps(results[0]))
    check("  `check` says what holds", "HELD: nothing can slide" in json.dumps(results[1]))
    check("  `measure` answers from the copy", "3.5 mm apart" in json.dumps(results[2]))
    drawn = results[3]["content"]
    check("  `render` returns the picture and what it shows",
          isinstance(drawn, list) and drawn[0]["type"] == "image"
          and drawn[-1]["text"].startswith("Drawn: front"), str(drawn)[:200])
    member = pool.members[0]
    check("it all ran on one copy, named as the design, and the copy went back",
          len(pool.members) == 1 and pool.released == [member]
          and {k for k, _ in member.asked} == {"get_state", "measure", "render"}
          and len(member.designs_seen) == 1, (member.designs_seen,))
    check("the lead's bridge ran the lead's one script and the recipe is its own",
          len(SCRIPTS) == 1 and [e["action"] for e in sess.recipe] == ["extrude_rectangle"])
    text, bad, run_ = CAPTURED[-1]
    check("the lead is told who looked and what they had",
          not bad and "did not build it" in text and "not your program" in text
          and "nothing here verified it" in text and "`done` does not read them" in text, text[:600])
    check("every finding is there, numbered",
          "3 finding(s):" in text and "1. WHERE: Box, top face z = 25" in text
          and "WHAT: there is no way in" in text and "MEASURED: 3 mm wall" in text
          and "nothing says the material" in text and "a bare sentence" in text, text)
    check("a missing field is said, never filled",
          "2. WHERE: (not given)" in text and text.count("MEASURED: (not given)") == 2, text)
    check("what it measured and drew itself is listed",
          "Measured and drawn by it after reading the packet (3 call(s))" in text
          and 'measure {"args"' in text and "render {" in text, text[-1200:])
    check("it names the folder, and ends saying the part has not changed",
          "review-1" in text and text.rstrip().endswith("Your part has not changed."))
    folder = Path(re.search(r"Packet and pictures: (\S+)", text).group(1))
    check("the packet and the reviewer's own picture are in the run's folder",
          (folder / "packet.md").is_file() and (folder / "asked-01-front.png").is_file(),
          sorted(p.name for p in folder.glob("*")))
    lead_result = [b for b in leads[-1]["messages"][-1]["content"] if b["type"] == "tool_result"]
    check("that text is the lead's tool result, whole",
          lead_result and lead_result[0]["content"] == text)
    usage = llm.usage_by_agent()
    check("the reviewer's tokens are metered as worker:review",
          usage.get("worker:review", {}).get("calls") == 2, usage)
    check("the ledger is told which model reviewed", run_.ctx.worker_model == "claude-reviewer")
    check("  ...and the condition is B (no condition of its own is built)",
          ledger.condition_now() == "B")

    section("the model is the lead's unless another is named")
    os.environ.pop("AI_CAD_REVIEW_MODEL")
    result, sess, client, pool = run(
        reply(ACC, BUILD), reply(REVIEW), reply(("report", {"findings": []})), reply(DONE),
        sess_id="r-model")
    check("with no AI_CAD_REVIEW_MODEL the reviewer runs on the lead's model",
          len({r["model"] for r in client.requests}) == 1
          and client.requests[2]["tools"][-1]["name"] == "report")
    check("no findings is said as none, with what it did not measure",
          "0 finding(s):" in CAPTURED[-1][0]
          and "no measurement or picture of its own" in CAPTURED[-1][0], CAPTURED[-1][0])
    os.environ["AI_CAD_REVIEW_MODEL"] = "claude-reviewer"

    section("a reviewer that calls what it was not given")
    result, sess, client, pool = run(
        reply(ACC, BUILD), reply(REVIEW),
        reply(BUILD, ("program", {"code": "x"}), ("done", {"summary": "ok"}),
              ("rewind", {"changes": []}), ("review", {})),
        reply(REPORT), reply(DONE), sess_id="r-ban")
    mine = [r for r in client.requests if r["model"] == "claude-reviewer"]
    refused = [b for b in mine[1]["messages"][-1]["content"] if b["type"] == "tool_result"]
    check("each is an error naming the tool, and nothing changed",
          len(refused) == 5 and all(b.get("is_error") and "no tool" in b["content"]
                                    for b in refused)
          and len(SCRIPTS) == 1 and len(pool.members) == 1
          and {k for k, _ in pool.members[0].asked} == {"get_state", "measure", "render"},
          refused)

    section("endings that are not a report")
    result, sess, client, pool = run(
        reply(ACC, BUILD), reply(REVIEW),
        reply(text="The lid cannot be put on.", stop="end_turn"), reply(DONE), sess_id="r-words")
    text, bad, _ = CAPTURED[-1]
    check("words without `report` are kept and said to be that",
          not bad and "ended without `report`" in text and "The lid cannot be put on." in text, text)

    saved = reviewer.MAX_TURNS
    reviewer.MAX_TURNS = 3
    result, sess, client, pool = run(
        reply(ACC, BUILD), reply(REVIEW), reply(("check", {})), reply(("state", {})),
        reply(("state", {})), reply(DONE), sess_id="r-turns")
    reviewer.MAX_TURNS = saved
    mine = [r for r in client.requests if r["model"] == "claude-reviewer"]
    check("before its last turn it is told so",
          len(mine) == 3 and "One turn is left" in texts(mine[2])
          and "One turn is left" not in texts(mine[1]))
    text, bad, _ = CAPTURED[-1]
    check("a reviewer that never reports is a failure in words, and the run goes on",
          bad and "no report after 3 turns" in text and "says nothing about the design" in text
          and "Your part has not changed." in text and result.text.startswith("SECRETDONE"), text)
    check("  ...and its copy went back", len(pool.released) == 1)

    pool = FakePool()
    pool.fail = kernel_pool.PoolFull("busy")
    result, sess, client, pool = run(reply(ACC, BUILD), reply(REVIEW), reply(DONE),
                                     sess_id="r-full", pool=pool)
    text, bad, run_ = CAPTURED[-1]
    check("no free kernel for a copy is a line in words",
          bad and "no free pool kernel" in text and "Packet and pictures" not in text, text)
    check("  ...and a review that never ran is not counted", getattr(run_, "reviews", 0) == 0)

    saved = reviewer.MAX_PER_RUN
    reviewer.MAX_PER_RUN = 1
    result, sess, client, pool = run(
        reply(ACC, BUILD), reply(REVIEW), reply(REPORT), reply(REVIEW), reply(DONE),
        sess_id="r-cap")
    reviewer.MAX_PER_RUN = saved
    check("past the run's reviews it is said, with no second copy",
          CAPTURED[-1][1] and "reviews" in CAPTURED[-1][0] and len(pool.members) == 1,
          CAPTURED[-1][:2])

    result, sess, client, pool = run(reply(REVIEW), reply(DONE), sess_id="r-empty")
    check("a design with no body has nothing to review, with no copy and no model call",
          CAPTURED[-1][1] and "no body" in CAPTURED[-1][0] and not pool.members
          and len(client.requests) == 2, CAPTURED[-1][:2])

    section("findings are kept whatever shape they come in")
    got = reviewer.findings_of
    check("nothing is nothing", got(None) == [] and got("") == [] and got([{}]) == [])
    check("a list sent as a JSON string is read", got('[{"finding": "x"}]')[0]["finding"] == "x")
    check("a sentence is a finding", got("the lid")[0] == {
        "where": "", "finding": "the lid", "measured": "", "basis": ""})
    check("a key of the reviewer's own is kept",
          "high" in got([{"finding": "x", "severity": "high"}])[0]["finding"])
    check("a number is kept as its words", got([{"measured": 0.0}])[0]["measured"] == "0.0")
    many = delegate.Result(delegate.Task(1, "review", "x"))
    many.findings = got([{"where": f"body{n}", "finding": "y" * 900, "measured": "1 mm",
                          "basis": "z" * 900} for n in range(40)])
    whole = reviewer.render(many, "m", "/f")
    check("forty long findings are all shown, each shortened, within the limit",
          len(whole) <= reviewer.RESULT_CHARS and "WHERE: body39" in whole
          and "WHERE: body0\n" in whole and whole.endswith("Your part has not changed."),
          (len(whole), whole[-400:]))

    section("what it is given")
    fake = type("R", (), {})()
    fake.ctx = type("C", (), {"brief": "a stand", "instruction": "make it wider"})()
    fake.history = [{"user": "a stand"}, {"user": "in PLA", "assistant": "no"},
                    {"user": "in PLA"}]
    fake.items = [{"id": "a"}]
    asked = reviewer.asked_of(fake)
    check("the brief, then the person's later words once each, and the list",
          asked.request == "a stand" and asked.later == ["in PLA", "make it wider"]
          and asked.items == [{"id": "a"}] and isinstance(asked, review_packet.Asked), asked)
finally:
    reviewer.handle = _real_handle
    delegate.use_pool(None)

raise SystemExit(report(min_checks=40))
