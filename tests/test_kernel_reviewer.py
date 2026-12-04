"""The app's design reviewer on the REAL kernel and a REAL pool fork.

`test_reviewer` proves the loop with fakes. Here the real `one_agent.turn` builds a
part with a sealed cavity, calls `review`, and a scripted reviewer reads a real
packet, draws a real section on its copy and reports. What has to hold: the packet's
numbers and pictures come from the copy, the copy is another process, and the
design the lead is building is exactly what it was. Only the MODELS are scripted.
**No live run has been made.**

SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"
os.environ["AI_CAD_REVIEWER"] = "1"
for name in ("AI_CAD_CONDITION", "AI_CAD_DELEGATE", "AI_CAD_REVIEW_MODEL", "ATHENA_ARM"):
    os.environ.pop(name, None)
os.environ["AI_CAD_AUTHORING"] = "program"
os.environ["AI_CAD_HELD"] = "0"     # the app's own `held` item would hold `done`: not the test

import delegate  # noqa: E402
import kernel_pool  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402
import reviewer  # noqa: E402
from _scripted_model import FakeClient, reply  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-reviewer-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log", home=TMP / "home",
                              store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None

POOL = kernel_pool.KernelPool(size=1, root=TMP / "pool", source=KERNEL)
delegate.use_pool(POOL)
SESS = "kr-1"

PROGRAM = '''box = Part.makeBox(40, 30, 20).cut(Part.makeBox(30, 20, 10, V(5, 5, 5)))
add_body("shell", box)
add_body("cell", Part.makeBox(30, 20, 10, V(5, 5, 5)), kind="bought")
'''
ACC = ("accept", {"items": [{"id": "long", "says": "40 mm long", "kind": "size",
                             "axis": "longest", "mm": 40, "tol_mm": 0.5}]})

seen: dict = {}
real_handle = reviewer.handle


def fingerprint():
    state = KERNEL.request("get_state", design=SESS, timeout=60)["state"]
    return [(b["name"], b["volume_cm3"], b["face_count"]) for b in state["bodies"]], \
        len(state.get("timeline") or [])


def spy(run_, args):
    seen["before"] = fingerprint()
    seen["lead_pid"] = KERNEL.proc.pid
    text, bad = real_handle(run_, args)
    seen["after"] = fingerprint()
    seen["text"], seen["bad"] = text, bad
    return text, bad


reviewer.handle = spy
real_release = POOL.release


def release(member):
    seen["pid"] = member.proc.pid if member.proc else None
    real_release(member)


POOL.release = release

try:
    section("a review of a part with a sealed cell, on a real copy")
    client = FakeClient(
        reply(ACC, ("program", {"code": PROGRAM})),
        reply(("review", {})),
        reply(("measure", {"query": "wall_thickness", "args": {"body": "shell"}}),
              ("simulate", {"query": "mass", "args": {}}),
              ("render", {"section": {"axis": "y", "at": 15}, "view": "front"})),
        reply(("report", {"findings": [
            {"where": "cell inside shell", "finding": "the cell cannot be put in",
             "measured": "5 mm of wall on every side", "basis": "the section"}],
            "summary": "the cavity"})),
        reply(("done", {"summary": "a box"})))
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    llm._client = client
    llm.reset_tokens()
    sess = pipeline.get_session(SESS)
    result = one_agent.turn(pipeline, "a 40 mm box holding a cell", [], sess)
    check("the run completed", result.text.startswith("a box"), result.text[:300])
    text = seen.get("text", "")
    check("the review answered with the finding",
          not seen.get("bad") and "1. WHERE: cell inside shell" in text
          and "the cell cannot be put in" in text, text)
    opening = client.requests[2]["messages"][0]["content"]
    packet = "\n".join(b.get("text", "") for b in opening)
    check("the packet was made from the copy: the size passes, the cell is sealed in",
          "PASS long" in packet and "cannot be taken apart" in packet, packet[:3000])
    check("  ...with real pictures, among them a section",
          sum(b["type"] == "image" for b in opening) >= 8
          and "the whole design cut at y" in packet,
          sum(b["type"] == "image" for b in opening))
    answers = [b for b in client.requests[3]["messages"][-1]["content"]
               if b["type"] == "tool_result"]
    check("the reviewer's measurement and mass came from the real kernel",
          not any(b.get("is_error") for b in answers)
          and "min_mm" in answers[0]["content"] and "INCOMPLETE" in answers[1]["content"],
          str(answers)[:900])
    drawn = answers[2]["content"]
    check("  ...and its section is a real picture",
          isinstance(drawn, list) and drawn[0]["type"] == "image"
          and len(drawn[0]["source"]["data"]) > 2000
          and "section at y = 15" in drawn[-1]["text"], str(drawn)[-400:])
    check("the copy was another kernel process",
          seen.get("pid") and seen["pid"] != seen["lead_pid"], seen)
    check("the design the lead is building is exactly what it was",
          seen["before"] == seen["after"] and len(seen["after"][0]) == 2, seen)
    check("the pool's member is free again",
          POOL.fork(SESS, wait=5.0) is not None)
finally:
    reviewer.handle = real_handle
    delegate.use_pool(None)
    POOL.shutdown()
    KERNEL.stop()

raise SystemExit(report(min_checks=8))
