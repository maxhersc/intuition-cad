"""The one agent's acceptance contract, against the REAL kernel (MAX-44).

`test_one_agent` proves the loop with a faked CAD. This is where `done`'s gate
meets real geometry: `AI_CAD_BACKEND=kernel`, the real `one_agent.turn`, the real
catalog actions, the real `check_geometry`, and the real `measure` requests
(`clearance`, `wall_thickness`) behind the acceptance items. Only the MODEL is a
scripted stand-in at the SDK boundary. **No live Anthropic run has been made**:
this proves the harness holds the line against numbers the kernel measured, not
that a frontier model writes a good acceptance list.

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

import guarded_script  # noqa: E402
import ledger  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402
from _scripted_model import FakeClient, reply  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-one-agent-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log", home=TMP / "home",
                              store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None


def run(*replies, user="make a part", sess_id="k1"):
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    client = FakeClient(*replies)
    llm._client = client
    sess = pipeline.get_session(sess_id)
    result = one_agent.turn(pipeline, user, [], sess)
    return result, client, sess


def refusals(client):
    """Every `done` the harness refused in this run, as the model read it (the
    last request carries the whole history)."""
    return [b["content"] for m in client.requests[-1]["messages"]
            if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"]
            if b.get("type") == "tool_result" and b.get("is_error")
            and b["content"].startswith("`done` REFUSED")]


def accept(*items):
    return ("accept", {"items": list(items)})


def box(name, l, w, h, x=0, y=0, z=0):
    return ("extrude_rectangle", {"body_name": name, "length_mm": l, "width_mm": w,
                                  "height_mm": h, "center_x_mm": x, "center_y_mm": y,
                                  "base_z_mm": z, "why": f"the {name}"})


try:
    # ═══════════════════════════════════════════════════════════════════════
    section("the vase case: asked for features, built none, and says done")
    # ═══════════════════════════════════════════════════════════════════════
    HOLES = {"id": "holes", "says": "four mounting holes", "kind": "through_holes",
             "body": "Plate", "count": 4}
    SIZE = {"id": "size", "says": "60 x 40 x 8 mm", "kind": "size", "axis": "longest",
            "mm": 60, "tol_mm": 0.5}
    result, client, sess = run(
        reply(accept(HOLES, SIZE), box("Plate", 60, 40, 8)),
        reply(("fillet_edges", {"body_name": "Plate", "radius_mm": 1.0})),
        reply(("done", {"summary": "A 60 x 40 plate with four holes."})),
        reply(("hole", {"body_name": "Plate", "center_x_mm": -20, "center_y_mm": -10,
                        "dia_mm": 4, "more_centers_mm": "20,-10,-20,10,20,10"})),
        reply(("done", {"summary": "A 60 x 40 plate with four holes."})),
        sess_id="k-holes")
    refused = refusals(client)
    check("the model said done on a plate with no holes: refused, once",
          len(refused) == 1, str(refused))
    check("  ...naming the failing item and the number the kernel measured",
          refused and "0 through-hole" in refused[0]
          and "four mounting holes" in refused[0], str(refused))
    check("after the holes are cut, the same done is accepted and the run completes",
          sess.ended == "completed" and "PASS holes" in result.text
          and "4 through-holes" in result.text, f"{sess.ended}: {result.text}")
    check("the size item was measured from the kernel's own box",
          "PASS size" in result.text and "60.000 mm" in result.text, result.text)

    # ═══════════════════════════════════════════════════════════════════════
    section("geometric items are measured by the kernel, and a miss is refused")
    # ═══════════════════════════════════════════════════════════════════════
    GAP = {"id": "gap", "says": "at least 2 mm between base and lid",
           "kind": "clearance", "a": "Base", "b": "Lid", "min_mm": 2}
    WALL = {"id": "wall", "says": "no wall thinner than 5 mm", "kind": "wall",
            "body": "Base", "min_mm": 5}
    FIT = {"id": "fit", "says": "base and lid do not overlap", "kind": "interference",
           "a": "Base", "b": "Lid"}
    result, client, sess = run(
        reply(accept(GAP, WALL, FIT), box("Base", 40, 40, 20),
              box("Lid", 40, 40, 5, z=21)),                        # a 1 mm gap
        reply(("fillet_edges", {"body_name": "Base", "radius_mm": 1.0}),
              ("fillet_edges", {"body_name": "Lid", "radius_mm": 1.0})),
        reply(("done", {"summary": "base and lid"})),
        reply(("done", {"summary": "base and lid, 1 mm apart",
                        "give_up": [{"id": "gap",
                                     "why": "the lid sits 1 mm above the base here"}]})),
        sess_id="k-gap")
    refused = refusals(client)
    check("a 1 mm gap against a 2 mm requirement: refused with the measured gap",
          len(refused) == 1 and "gap 1.000 mm" in refused[0], str(refused))
    check("the wall (20 mm solid) and the no-overlap items passed on kernel numbers",
          "PASS wall" in result.text and "PASS fit" in result.text, result.text)
    check("giving the gap up ends the run NOT DONE, and the report says which and why",
          sess.ended == "not done (1 acceptance item not met)"
          and "GIVEN UP gap" in result.text and "1 mm above the base" in result.text,
          f"{sess.ended}: {result.text}")
    row = ledger.read(llm.LOG_DIR)[-1]
    check("the ledger row says not done with 1 item given up",
          row.ended == sess.ended and row.items_given_up == 1 and row.items == 4,
          str((row.ended, row.items, row.items_given_up)))

    # ═══════════════════════════════════════════════════════════════════════
    section("the real finishing check still blocks done, until it is given up")
    # ═══════════════════════════════════════════════════════════════════════
    result, client, sess = run(
        reply(accept({"id": "size", "says": "30 mm cube", "kind": "size",
                      "axis": "z", "mm": 30}), box("Cube", 30, 30, 30)),
        reply(("done", {"summary": "a cube"})),
        reply(("done", {"summary": "a sharp cube", "give_up": [
            {"id": "check", "why": "a sharp-edged cube is what was asked for"}]})),
        sess_id="k-sharp")
    refused = refusals(client)
    check("a sharp cube meets its size and still cannot be called done (D1, measured)",
          len(refused) == 1 and "FAIL check" in refused[0]
          and "fillet" in refused[0].lower() and "size" not in refused[0], str(refused))
    check("giving the finish up is allowed, and the run is NOT DONE for it",
          sess.ended == "not done (1 acceptance item not met)"
          and "GIVEN UP check" in result.text, f"{sess.ended}: {result.text}")

    # ═══════════════════════════════════════════════════════════════════════
    section("the guarded script: kept when it holds, rolled back when it misses (MAX-45)")
    # ═══════════════════════════════════════════════════════════════════════
    def plate_volume():
        state = KERNEL.request("get_state")["state"]
        return round(next(b for b in state["bodies"] if b["name"] == "Plate")
                     ["volume_cm3"] * 1000, 1)

    def results_of(client):
        return [b for m in client.requests[-1]["messages"]
                if m["role"] == "user" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_result"]

    END = reply(text="That is the part.", stop="end_turn")
    NOTCH = ("script", {
        "code": "set_body('Plate', body('Plate').cut(Part.makeBox(5, 5, 5, V(-30, -20, 3))))",
        "expect": {"volume": "decrease", "bodies": 1,
                   "bbox": [{"body": "Plate", "z": [8, 8]}]},
        "why": "notch one corner"})
    NOOP_SHELL = ("script", {
        "code": "set_body('Plate', body('Plate'))",         # the silent failure
        "expect": {"volume": "decrease"}, "why": "hollow the plate"})
    before_rows = len(guarded_script.read(llm.LOG_DIR))
    result, client, sess = run(
        reply(box("Plate", 60, 40, 8)), reply(NOTCH), reply(NOOP_SHELL), END,
        sess_id="k-script")
    res = results_of(client)
    check("a notch that held is kept: the plate lost exactly the 125 mm3 it was cut by",
          "postcondition held" in res[1]["content"] and "-125" in res[1]["content"]
          and plate_volume() == 60 * 40 * 8 / 1000 * 1000 - 125, res[1]["content"])
    check("a 'shell' that returned the solid unchanged is ROLLED BACK with the numbers",
          res[2].get("is_error") is True and "ROLLED BACK" in res[2]["content"]
          and "declared a decrease" in res[2]["content"], str(res[2]))
    check("  ...and the part is exactly as the notch left it",
          plate_volume() == 19200 - 125)
    check("  ...the recipe holds the box and the notch, not the miss",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle", "script"])
    rows = guarded_script.read(llm.LOG_DIR)[before_rows:]
    check("both scripts are logged by shape, one held and one rolled back",
          [r["outcome"] for r in rows] == ["ok", "rolled_back"]
          and rows[0]["key"] != rows[1]["key"], str(rows))

    # The script is part of the recipe: a number changed earlier replays it.
    LONGER = ("rewind", {"changes": [{"change": "number", "entry": 1,
                                      "slot": "length_mm", "to": 70}]})
    result, client, sess = run(reply(LONGER), END, sess_id="k-script")
    res = results_of(client)
    check("rewind replays the box with the new length AND the script after it",
          res[0].get("is_error") is not True
          and plate_volume() == 70 * 40 * 8 - 125
          and [e["action"] for e in sess.recipe] == ["extrude_rectangle", "script"],
          f"{res[0]['content']} {plate_volume()}")
    TALLER = ("rewind", {"changes": [{"change": "number", "entry": 1,
                                      "slot": "height_mm", "to": 12}]})
    result, client, sess = run(reply(TALLER), END, sess_id="k-script")
    res = results_of(client)
    check("a change that breaks what the script declared fails the replay, naming the script",
          res[0].get("is_error") is True and "DID NOT BUILD" in res[0]["content"]
          and "script (recipe step 2)" in res[0]["content"]
          and "z extent is 12.000 mm" in res[0]["content"], res[0]["content"])
    check("  ...and the part is as it was, 70 mm long and 8 mm tall",
          plate_volume() == 70 * 40 * 8 - 125)

finally:
    try:
        KERNEL.stop()
    except Exception:       # noqa: BLE001
        pass

raise SystemExit(report(min_checks=18))
