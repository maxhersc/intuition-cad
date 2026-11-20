"""Project components in the real kernel (PROJECT_WORKSPACE.md, 3).

`test_components` covers the record and the checks with a fake export. Here
the kernel writes the solid, and another design places it:

* publishing writes the part's exact solid (BREP) into the project folder and
  measures it, so a `measured` size is the kernel's own;
* `place_part` with `component:<id>` puts that solid in another design by a
  seat and an axis, where the arithmetic says (a shift worked out by hand);
* an interface that is not on the solid is refused when the part is placed,
  and the design is left exactly as it was;
* a recipe naming an older revision is refused by name.

SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import components  # noqa: E402
import fusion_actions  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import workspace_tools as wt  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-components-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "f.png", "RIGHT": TMP / "r.png", "TOP": TMP / "t.png"}
llm.REVIEW_SHEET_PATH = TMP / "sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
PROJECT = TMP / "Case"
PROJECT.mkdir()
pipeline.use_project(str(PROJECT))

TOP = 'faces(normal="+z", at="max z")'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    return sid


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    return run(fusion_actions.render(fusion_actions.get(action), args))


def info(name):
    return next((b for b in llm.get_fusion_state()["state"]["bodies"] if b["name"] == name), None)


def near(a, b, tol=1e-3):
    return a is not None and abs(a - b) <= tol


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


# ═════════════════════════════════════════════════════════════════════════════
section("a chat publishes the board it designed")
new("chat-uno")
assert act("extrude_rectangle", body_name="Board", length_mm=68.6, width_mm=53.3,
           height_mm=1.6)["status"] == "success"
reply = run(f"ops.drill(body_name='Board', on_face='{TOP}', centers_u_mm=[20], centers_v_mm=[10], dia_mm=3.2)")
check("the board has its mounting hole", reply["status"] == "success", reply["error"])
sess = SimpleNamespace(id="chat-uno", brief="Arduino-like board", research={"facts": []})
decision = {"action": "publish", "name": "Test Board",
            "dimensions": [{"name": "length", "value": 68.6, "source": "measured"},
                           {"name": "thickness", "value": 1.6, "source": "measured"}],
            "interfaces": [{"name": "bottom", "kind": "seat", "origin": [0, 0, 0], "axis": [0, 0, -1]},
                           {"name": "hole1", "kind": "bore", "origin": [20, 10, 0], "axis": [0, 0, 1],
                            "dia": 3.2}]}
out = wt.component(decision, str(PROJECT), sess=sess, user_words=[],
                   export=lambda path, bodies: pipeline._component_export(sess, path, bodies))
check("it is published", out.startswith("Published"), out)
record = components.get(PROJECT, "test-board")
check("the kernel wrote its solid into the project folder",
      record and record["has_solid"] and Path(record["brep_path"]).stat().st_size > 1000, record)
check("the measured sizes are the kernel's own, so they check: verified",
      record["status"] == "verified" and [round(s, 2) for s in record["size_mm"]] == [68.6, 53.3, 1.6], record)

# ═════════════════════════════════════════════════════════════════════════════
section("another chat places it by a seat and an axis")
new("chat-case")
assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0, height_mm=5.0)["status"] == "success"
assert run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[7], centers_v_mm=[-4], "
           "dia_mm=3.2)")["status"] == "success"
mates = f'bottom=Plate:{TOP}; hole1=Plate:faces(kind="cylinder", dia=3.2)'
reply = act("place_part", part_id="component:test-board", revision=record["revision"],
            result_name="Uno", mates=mates, role="reference")
check("place_part takes a component", reply["status"] == "success", reply["error"])
b = info("Uno")["bounding_box_mm"]
# the seat (0,0,0) goes onto z 5, the hole (20,10) onto the plate's hole (7,-4):
# a shift of (-13, -14, 5) on a board spanning x ±34.3, y ±26.65, z 0..1.6
check("it sits on the plate, its hole on the plate's: x -47.3..21.3, y -40.65..12.65, z 5..6.6",
      near(b["min"][0], -47.3) and near(b["max"][0], 21.3) and near(b["min"][1], -40.65)
      and near(b["max"][1], 12.65) and near(b["min"][2], 5.0) and near(b["max"][2], 6.6), b)
check("it is a placed reference, by its component id",
      info("Uno")["placed"] == {"id": "component:test-board", "revision": record["revision"], "role": "reference"},
      info("Uno"))

# ═════════════════════════════════════════════════════════════════════════════
section("an interface that is not on the solid is refused, and nothing changes")
lying = dict(decision, name="Liar Board",
             interfaces=[{"name": "bottom", "kind": "seat", "origin": [0, 0, 7], "axis": [0, 0, -1]},
                         {"name": "hole1", "kind": "bore", "origin": [0, 0, 0], "axis": [0, 0, 1]}])
llm.use_design("chat-uno")
out = wt.component(lying, str(PROJECT), sess=sess, user_words=[],
                   export=lambda path, bodies: pipeline._component_export(sess, path, bodies))
liar = components.get(PROJECT, "liar-board")
llm.use_design("chat-case")
before = fingerprint()
reply = act("place_part", part_id="component:liar-board", revision=liar["revision"],
            result_name="Liar", mates=mates, role="reference")
check("placing it is refused, naming the seat", reply["status"] != "success"
      and "seat 'bottom'" in (reply["error"] or ""), reply["error"])
check("and the design is as it was", fingerprint() == before and info("Liar") is None)
try:
    act("place_part", part_id="component:test-board", revision="0" * 16,
        result_name="Old", mates=mates, role="reference")
    check("an old revision is refused by name, before the kernel", False)
except fusion_actions.ActionError as exc:
    check("an old revision is refused by name, before the kernel",
          record["revision"] in str(exc) and info("Old") is None, str(exc))

KERNEL.stop()
raise SystemExit(report(min_checks=9))
