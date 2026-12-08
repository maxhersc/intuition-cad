"""The machine acceptance kinds against the REAL kernel (SIMULATION_MACHINES.md, tool 5).

`test_acceptance_machines` decides what the harness does with each kind of
answer, with a fake kernel. This is where those decisions meet numbers the real
kernel measured, on the arms of `_arm_fixture.py` whose answers are worked out by
hand, through the real `llm.measure` and the real `one_agent` loop (only the
model is a scripted stand-in at the SDK boundary). **No live Anthropic run has
been made.**

    GATE      a bar that first touches a post at 12.0071 deg
    ARM       the two-link steel arm: 0.301233 N.m at the shoulder with a 100 g
              payload at the tip, 392.5 g, centre of mass 12.4 mm OUTSIDE the base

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

import acceptance as A  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402
from _arm_fixture import ARM, GATE  # noqa: E402
from _scripted_model import FakeClient, reply  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-acceptance-machines-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None
G = 9.80665


def build(script):
    KERNEL.request("new_document")
    reply_ = KERNEL.request("execute_script", script=script, timeout=120)
    assert reply_["status"] == "success", reply_["error"]
    return KERNEL.request("get_state")["state"]


def item(**kw):
    got, problems = A.normalise_item(kw)
    assert got is not None, problems
    return got


def verdict(it, state):
    return A.evaluate([it], state, measure=llm.measure)[0]


try:
    # ═══════════════════════════════════════════════════════════════════════
    section("motion and reach on the real kernel")
    # ═══════════════════════════════════════════════════════════════════════
    state = build(GATE)
    r = verdict(item(id="swing", says="the bar swings 0-90 with no collision", kind="motion",
                     joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30), state)
    check("the bar meets the post: FAIL, naming the parts and the onset near 12.0 degrees",
          r.status == A.FAIL and "BarPart" in r.measured and "FramePart" in r.measured
          and "12.0" in r.measured, r.as_dict())
    r = verdict(item(id="swing", says="the bar swings the other way", kind="motion",
                     joints=[{"joint": "Swing", "from": 0, "to": -90}], steps=30), state)
    check("the other way it is clear: PASS", r.status == A.PASS and "no collision" in r.measured, r.as_dict())
    r = verdict(item(id="swing", says="s", kind="motion", joints=[{"joint": "Swing", "from": 0, "to": 90}],
                     steps=30, ignore=[["FramePart", "BarPart", "the bar rests on the post"]]), state)
    check("naming the pair as meant to touch passes it", r.status == A.PASS, r.as_dict())
    r = verdict(item(id="swing", says="s", kind="motion", joints=[{"joint": "Wrist", "from": 0, "to": 9}]), state)
    check("a joint that does not exist FAILS with the kernel's sentence and the joints",
          r.status == A.FAIL and "no joint named" in r.measured and "Swing" in r.measured, r.as_dict())
    r = verdict(item(id="reach", says="the bar's tip reaches 100-101 mm from the hinge", kind="reach",
                     body="Bar", joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=10,
                     min_mm=100, max_mm=101), state)
    check("the bar's tip is 100.25 mm (sqrt(100^2 + 5^2 + 5^2)) from the hinge at every angle: PASS (no collision test is made)",
          r.status == A.PASS and "100.25 mm" in r.measured, r.as_dict())
    r = verdict(item(id="reach", says="s", kind="reach", body="Bar", min_mm=105,
                     joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=10), state)
    check("a reach under its minimum FAILS", r.status == A.FAIL, r.as_dict())

    # ═══════════════════════════════════════════════════════════════════════
    section("mass, balance, torque and structure on the arm")
    # ═══════════════════════════════════════════════════════════════════════
    state = build(ARM)
    r = verdict(item(id="m", says="under 400 g", kind="mass", max_g=400), state)
    check("392.5 g is under 400: PASS", r.status == A.PASS and "392.50 g" in r.measured, r.as_dict())
    r = verdict(item(id="m", says="under 390 g", kind="mass", max_g=390), state)
    check("and over 390: FAIL", r.status == A.FAIL, r.as_dict())
    r = verdict(item(id="m", says="link 1 is 78.5 g", kind="mass", body="Link1", min_g=78.4, max_g=78.6), state)
    check("Link1 alone is 78.5 g: PASS", r.status == A.PASS, r.as_dict())
    r = verdict(item(id="b", says="it stands as built", kind="balance"), state)
    check("as built the centre of mass is 12.4 mm OUTSIDE the base: FAIL",
          r.status == A.FAIL and "12.40 mm OUTSIDE" in r.measured, r.as_dict())
    r = verdict(item(id="b", says="it stands with the arm raised", kind="balance",
                     pose={"Shoulder": -90}, min_margin_mm=15), state)
    check("raised straight up it is 20 mm inside: PASS at a 15 mm margin", r.status == A.PASS, r.as_dict())
    payload = {"mass_g": 100, "source": "brief: 100 g at the tip", "body": "Link2", "at": [180, 0, 25]}
    r = verdict(item(id="t", says="the shoulder holds under 0.35 N.m with 100 g at the tip",
                     kind="joint_torque", joint="Shoulder", payload=payload, max_load=0.35,
                     limit_source="brief: the person's 0.35 N.m"), state)
    check("0.3012 N.m against 0.35: PASS, with the limit's source in the text",
          r.status == A.PASS and "0.3012 N*m" in r.measured and "brief: the person's" in r.measured, r.as_dict())
    r = verdict(item(id="t", says="under 0.25", kind="joint_torque", joint="Shoulder", payload=payload,
                     max_load=0.25, limit_source="datasheet: a 0.25 N.m servo"), state)
    check("against a 0.25 N.m servo: FAIL", r.status == A.FAIL, r.as_dict())
    r = verdict(item(id="t", says="under 0.35", kind="joint_torque", joint="Shoulder", payload=payload,
                     max_load=0.35, limit_source="guess: a servo is about that strong"), state)
    check("the same limit from a GUESS is judged (PASS), the number shown and the limit named an estimate",
          r.status == A.PASS and "0.3012" in r.measured and "own estimate of the limit" in r.measured,
          r.as_dict())
    r = verdict(item(id="t", says="the elbow with a guessed payload", kind="joint_torque", joint="Elbow",
                     payload={**payload, "source": "guess"}, max_load=0.35,
                     limit_source="brief: the person's 0.35 N.m"), state)
    check("a guessed payload is judged on the real load, the payload named an estimate",
          r.status in (A.PASS, A.FAIL) and "own estimate" in r.measured, r.as_dict())
    r = verdict(item(id="s", says="the 10 x 10 steel bar deflects under 0.25 mm at 100 N", kind="structure",
                     case="cantilever_tip", section={"body": "Link1", "axis": "x"}, E_gpa=200,
                     yield_mpa=250, source="datasheet: textbook structural steel", load_n=100,
                     max_deflection_mm=0.25, min_safety_factor=4), state)
    check("Link1 as a cantilever, section read from the body: 0.200 mm, factor 4.17: PASS",
          r.status == A.PASS and "datasheet: textbook structural steel" in r.measured, r.as_dict())
    r = verdict(item(id="s", says="under 0.1 mm", kind="structure", case="cantilever_tip",
                     section={"body": "Link1", "axis": "x"}, E_gpa=200, source="datasheet: x",
                     load_n=100, max_deflection_mm=0.1), state)
    check("under 0.1 mm: FAIL", r.status == A.FAIL, r.as_dict())
    r = verdict(item(id="c", says="Link1 as a column holds twice 3000 N", kind="structure",
                     section={"body": "Link1", "axis": "x"}, length_mm=500, E_gpa=200, yield_mpa=250,
                     source="datasheet: x", load_n=3000, min_buckling_factor=2), state)
    check("as a 500 mm column (Euler 6579.7 N): factor 2.19, PASS", r.status == A.PASS, r.as_dict())
    ok_ = KERNEL.request("execute_script", script="ops.set_material('steel')", timeout=60)
    check("(the arm is still steel)", ok_["status"] == "success")

    # An unweighed servo outboard makes the torque item NOT MEASURED until it is stated.
    state = build(ARM + """
add_body('Servo', Part.makeBox(10, 10, 10, V(150, -5, 30)))
ops.make_component(component_name='ServoPart', body_names='Servo')
ops.joint(joint_name='ServoMount', component_one='ServoPart', component_two='Link2Part',
          motion='rigid', origin_x_mm=150, origin_y_mm=0, origin_z_mm=30)
""")
    it = item(id="t", says="the shoulder holds under 0.35 N.m", kind="joint_torque", joint="Shoulder",
              payload=payload, max_load=0.35, limit_source="brief: the person's 0.35 N.m")
    r = verdict(it, state)
    check("with a servo that has no material outboard: NOT MEASURED, INCOMPLETE, naming it",
          r.status == A.UNMEASURED and "INCOMPLETE" in r.measured and "Servo" in r.measured, r.as_dict())
    it2 = item(id="t", says="the shoulder holds under 0.35 N.m", kind="joint_torque", joint="Shoulder",
               payload=payload, masses={"Servo": {"mass_g": 9, "source": "datasheet: SG90 page"}},
               max_load=0.35, limit_source="brief: the person's 0.35 N.m")
    r = verdict(it2, state)
    check("stating its mass with a source completes it: 0.3012 + g x 0.009 x 0.155 = 0.3149: PASS",
          r.status == A.PASS and "0.3149 N*m" in r.measured, r.as_dict())

    # ═══════════════════════════════════════════════════════════════════════
    section("the real loop: the agent builds, simulates, and done is held to it")
    # ═══════════════════════════════════════════════════════════════════════
    KERNEL.request("new_document")
    # The geometry checks (a fillet, one body) are not what this module is about:
    # quiet, as `test_one_agent` does, so the only item that can refuse done is
    # the machine one.
    # Nor is whether the bar is held on (`held`, tested in test_kernel_held and
    # the loop of test_kernel_one_agent): the fixture's bar only touches its pivot.
    os.environ["AI_CAD_HELD"] = "0"

    def run(*replies, sess_id):
        llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
        client = FakeClient(*replies)
        llm._client = client
        sess = pipeline.get_session(sess_id)
        return one_agent.turn(pipeline, "build a bar that swings into a post", [], sess), client, sess

    ACC = ("accept", {"items": [
        {"id": "swing", "says": "the bar swings 0-90 with no collision", "kind": "motion",
         "joints": [{"joint": "Swing", "from": 0, "to": 90}], "steps": 30}]})
    BUILD = ("script", {"code": GATE, "expect": {"volume": "increase", "bodies": 3},
                        "why": "the bar, the post and the frame"})
    SIM = ("simulate", {"query": "sweep", "args": {"joints": [{"joint": "Swing", "from": 0, "to": 90}],
                                                    "steps": 30}})
    result, client, sess = run(reply(ACC), reply(BUILD), reply(SIM), reply(("done", {"summary": "built"})),
                               reply(("done", {"summary": "built", "give_up": [
                                   {"id": "swing", "why": "the bar must touch the post in this test"}]})),
                               sess_id="km-1")
    results = [b for m in client.requests[-1]["messages"] if m["role"] == "user"
               and isinstance(m["content"], list) for b in m["content"] if b.get("type") == "tool_result"]
    built = next((b["content"] for b in results if "Acceptance:" in str(b["content"])), "")
    sim = next((b["content"] for b in results if "COLLISION" in str(b["content"])
                and "Assumptions:" in str(b["content"])), "")
    check("the build step went through (the script held its declaration)",
          any("bodies" in str(b["content"]) for b in results) and not any(
              "REFUSED before" in str(b["content"]) for b in results), str(results)[:600])
    check("`simulate` in the real loop returns the COLLISION summary and the assumptions",
          "FramePart" in sim and "12.0" in sim, sim[:400])
    check("done is REFUSED by the real kernel's measurement",
          any(str(b["content"]).startswith("`done` REFUSED") and "FAIL swing" in str(b["content"])
              for b in results), str(results)[-600:])
    check("giving the item up ends the run NOT DONE", sess.ended.startswith("not done"), sess.ended)
finally:
    try:
        KERNEL.stop()
    except Exception:
        pass
    llm._client = None
    os.environ.pop("AI_CAD_AGENT", None)
    os.environ.pop("AI_CAD_HELD", None)

raise SystemExit(report(min_checks=24))
