"""Library parts placed in the real kernel: `place_part` and `fit` (MAX-22, step 3).

`test_parts_schema` proves the entries are well formed and resolve to numbers.
This is where those numbers meet a kernel: a screw, nut and washer are built from
them, put against a plate by what they rest on and what they line up with, and
checked by `fit`. The expected figures are ARITHMETIC (a cylinder's volume, a
hole's radius less a shank's), never read back from the code under test.

What is held:

* a solid is the entry's numbers, exactly: volume and box;
* a placement is solved from the mates, and a mate that fixes too little, too
  much, or nothing at all is refused with the reason and CHANGES NOTHING (the
  design's fingerprint and log are compared);
* `fit` finds an overlap with its volume, the gap round a shank, and how far a
  screw goes into its hole; it reads and writes nothing;
* a `reference` is not exported, a `component` is;
* it is a recipe action: `rewind` (a parameter changed by hand) moves the screw
  with the plate it sits on with no model, and a recipe naming a revision the
  library no longer has fails its replay at that step, by name.

SKIPS when no kernel is installed.
"""
import json
import math
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import fusion_actions  # noqa: E402
import llm  # noqa: E402
import parts_library  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-parts-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None

MODEL_CALLS: list[str] = []


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a model was reached")


pipeline.call_vision_model = pipeline.get_agent_decision = no_model

LIB = parts_library.library()
REV = {i: LIB.entries[i]["revision"] for i in ("iso-4762-m3", "iso-4032-m3", "iso-7089-m3")}
TOP = 'faces(normal="+z", at="max z")'
UNDER = 'faces(normal="-z", at="min z")'
HOLE = 'faces(kind="cylinder", dia=3.4)'


def new(sid):
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    return sid


def run(script):
    return llm.run_script_in_fusion(script)


def act(action, **args):
    """Render a catalog action as the pipeline does, and run it."""
    return run(fusion_actions.render(fusion_actions.get(action), args))


def place(part, name, mates, length=None, **extra):
    args = {"part_id": part, "revision": REV[part], "result_name": name, "mates": mates, **extra}
    if length is not None:
        args["length_mm"] = length
    return act("place_part", **args)


def plate(hole_dia=3.4, thick=5.0, at=(7.0, -4.0)):
    assert act("extrude_rectangle", body_name="Plate", length_mm=40.0, width_mm=30.0,
               height_mm=thick)["status"] == "success"
    reply = run(f"ops.drill(body_name='Plate', on_face='{TOP}', centers_u_mm=[{at[0]}], "
                f"centers_v_mm=[{at[1]}], dia_mm={hole_dia})")
    assert reply["status"] == "success", reply["error"]


def state():
    return llm.get_fusion_state()["state"]


def info(name):
    return next((b for b in state()["bodies"] if b["name"] == name), None)


def mm3(name):
    return info(name)["volume_cm3"] * 1000.0


def box(name):
    return info(name)["bounding_box_mm"]


def fit(name, **kw):
    return llm.measure("fit", body=name, **kw)


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def last_line(reply):
    return (reply["error"] or "").strip().splitlines()[-1] if reply["error"] else ""


def near(a, b, tol=0.15):
    return a is not None and abs(a - b) <= tol


SCREW_MATES = f'head_seat=Plate:{TOP}; shank=Plate:{HOLE}'

# ═════════════════════════════════════════════════════════════════════════════
section("a screw, a washer and a nut, from the entry's numbers, built where the mates say")
new("pp-fit")
plate()
reply = place("iso-4762-m3", "Screw", SCREW_MATES, length=8, role="reference")
check("an M3 screw is placed in a Ø3.4 clearance hole: the kernel accepts it",
      reply["status"] == "success", reply["error"])
# head Ø5.5 x 3 less a 2.5 across-flats hex socket 1.3 deep, plus a Ø3 shank 8 long
hex_area = lambda flats: math.sqrt(3) / 2 * flats ** 2
want = (math.pi * 2.75 ** 2 * 3 - hex_area(2.5) * 1.3) + math.pi * 1.5 ** 2 * 8
check(f"its volume is the entry's arithmetic: {want:.2f} mm3", near(mm3("Screw"), want, 0.2), mm3("Screw"))
b = box("Screw")
check("the head sits on the plate's top (z 5) and the tip is 8 mm below it: z -3 to 8",
      near(b["min"][2], -3.0, 1e-3) and near(b["max"][2], 8.0, 1e-3), b)
check("  centred on the hole at (7, -4): the head's Ø5.5 spans x 4.25 to 9.75, y -6.75 to -1.25",
      near(b["min"][0], 4.25, 1e-3) and near(b["max"][0], 9.75, 1e-3)
      and near(b["min"][1], -6.75, 1e-3) and near(b["max"][1], -1.25, 1e-3), b)
check("the state says it is a placed part, its entry and its role",
      info("Screw")["placed"] == {"id": "iso-4762-m3", "revision": REV["iso-4762-m3"], "role": "reference"},
      info("Screw"))
check("a plate with no placed part carries no such key", "placed" not in info("Plate"))

reply = place("iso-7089-m3", "Washer", f'seat=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia=3)')
check("a washer goes on the plate's underside, lined up with the screw's shank (a mate to a placed part)",
      reply["status"] == "success", reply["error"])
want = math.pi * (3.5 ** 2 - 1.6 ** 2) * 0.5
check(f"  its volume is the annulus: {want:.2f} mm3", near(mm3("Washer"), want, 0.1), mm3("Washer"))
b = box("Washer")
check("  0.5 thick, hanging below the plate: z -0.5 to 0, on the screw's axis",
      near(b["min"][2], -0.5, 1e-3) and near(b["max"][2], 0.0, 1e-3)
      and near((b["min"][0] + b["max"][0]) / 2, 7.0, 1e-3) and near((b["min"][1] + b["max"][1]) / 2, -4.0, 1e-3), b)
reply = place("iso-4032-m3", "Nut", f'seat=Washer:{UNDER}; bore=Screw:faces(kind="cylinder", dia=3)',
              role="component")
check("a nut goes on the washer's far face, on the same shank", reply["status"] == "success", reply["error"])
want = hex_area(5.5) * 2.4 - math.pi * 1.5 ** 2 * 2.4
check(f"  its volume is the hexagon less the bore: {want:.2f} mm3", near(mm3("Nut"), want, 0.1), mm3("Nut"))
b = box("Nut")
check("  2.4 thick below the washer: z -2.9 to -0.5; across corners 6.35 along x (a vertex on +x)",
      near(b["min"][2], -2.9, 1e-3) and near(b["max"][2], -0.5, 1e-3)
      and near(b["max"][0] - b["min"][0], 5.5 / math.cos(math.radians(30)), 1e-3), b)

# ═════════════════════════════════════════════════════════════════════════════
section("fit: nothing overlaps, how far the screw is in its hole, the gap all round")
f = fit("Screw", min_engagement_mm=4, min_clearance_mm=0.1)
check("the screw fits", f["fits"] is True and f["findings"] == [] and f["interference"]["total_volume_mm3"] == 0.0, f)
check("  5 mm of the 8 are in the plate's hole; 3 mm are past it",
      f["engagement"]["engagement_mm"] == 5.0 and f["engagement"]["beyond_hole_mm"] == 3.0, f["engagement"])
check("  the gap all round is the hole's radius less the shank's: 0.2 mm",
      f["clearance"]["axis_gap_mm"] == 0.2 and f["clearance"]["axis_face_dia_mm"] == 3.4, f["clearance"])
check("  it rests on the plate and the nut; the washer's bore (Ø3.2) is 0.1 mm clear, and that is the "
      "nearest thing", f["resting_on"] == ["Nut", "Plate"] and f["clearance"]["nearest"] == "Washer"
      and f["clearance"]["gap_mm"] == 0.1, (f["resting_on"], f["clearance"]))
f = fit("Screw", min_engagement_mm=6)
check("a minimum engagement of 6 is not met: a finding with both numbers",
      f["fits"] is False and f["engagement"]["meets"] is False
      and "goes 5.000 mm into its hole, short of 6 mm" in f["findings"][0], f["findings"])
f = fit("Screw", min_clearance_mm=0.3)
check("a minimum clearance of 0.3 is not met by a 0.2 mm gap round the shank, nor by the washer's 0.1",
      f["fits"] is False and f["clearance"]["meets"] is False and len(f["findings"]) == 2
      and any("0.200 mm clear all round" in t for t in f["findings"])
      and any("0.100 mm from Washer" in t for t in f["findings"]), f["findings"])
f = fit("Nut")
check("the nut fits too, and has no shank to be engaged",
      f["fits"] is True and "engagement" not in f and f["interference"]["total_volume_mm3"] == 0.0, f)
before = fingerprint()
fit("Screw")
check("fit reads and changes nothing: the design's fingerprint is the same", fingerprint() == before and before != "")
try:
    fit("Plate")
    wrong = ""
except llm.PipelineError as exc:
    wrong = str(exc)
check("a body that is not a placed part is refused, and told what to use", "is not a placed library part" in wrong, wrong)
try:
    fit("Nut", min_engagement_mm=3)
    wrong = ""
except llm.PipelineError as exc:
    wrong = str(exc)
check("an engagement asked of a part with no shank is refused", "no shank mated to a hole" in wrong, wrong)

# the nut's OTHER face as the seat: its origin is 2.4 mm up the part's axis, so the solve has to use it
new("pp-top")
plate()
assert place("iso-4762-m3", "Screw", SCREW_MATES, length=8)["status"] == "success"
reply = place("iso-4032-m3", "Nut", f'seat_top=Plate:{UNDER}; bore=Screw:faces(kind="cylinder", dia=3)')
b = box("Nut") if reply["status"] == "success" else None
check("a nut seated by its far face (seat_top) lies against the plate's underside: z -2.4 to 0",
      b is not None and near(b["min"][2], -2.4, 1e-3) and near(b["max"][2], 0.0, 1e-3), (reply["error"], b))
check("  and it fits: touching the plate and the shank, overlapping neither",
      fit("Nut")["fits"] is True and "Plate" in fit("Nut")["resting_on"])

# ═════════════════════════════════════════════════════════════════════════════
section("a hole that is too small: the screw overlaps the plate, and fit says by how much")
new("pp-small")
plate(hole_dia=2.5)
reply = place("iso-4762-m3", "Screw", f'head_seat=Plate:{TOP}; shank=Plate:faces(kind="cylinder", dia=2.5)', length=8)
check("the placement itself is allowed: mates are about where, fit is about whether", reply["status"] == "success",
      reply["error"])
f = fit("Screw", min_engagement_mm=4)
want = math.pi * (1.5 ** 2 - 1.25 ** 2) * 5.0
check(f"fit finds the overlap: the shank's Ø3 in a Ø2.5 hole for 5 mm is {want:.2f} mm3",
      f["fits"] is False and near(f["interference"]["total_volume_mm3"], want, 0.02), f["interference"])
check("  it names what it overlaps and how much",
      f["interference"]["with"][0]["with"] == "Plate" and f["findings"][0].startswith("Screw overlaps Plate by 10.79"),
      f["findings"])
check("  the gap all round is negative: the hole is smaller than the shank",
      near(f["clearance"]["axis_gap_mm"], -0.25, 1e-3), f["clearance"])
check("  the summary says it does not fit", f["summary"].startswith("Screw (iso-4762-m3) does not fit"), f["summary"])

# ═════════════════════════════════════════════════════════════════════════════
section("a bad mate is refused with the reason, and the design is exactly as it was")
new("pp-bad")
plate()
assert act("extrude_rectangle", body_name="Block", length_mm=20.0, width_mm=20.0, height_mm=10.0)["status"] == "success"
assert run("ops.transform(body_name='Block', dx_mm=60.0)")["status"] == "success"
assert run("ops.drill(body_name='Block', on_face='faces(normal=\"+x\", at=\"max x\")', centers_u_mm=[0.0], "
           "centers_v_mm=[5.0], dia_mm=4.0)")["status"] == "success"
assert place("iso-4762-m3", "Fixed", SCREW_MATES, length=8)["status"] == "success"
base_print, base_log = fingerprint(), len(state()["timeline"])


def refusal(label, keyword, part="iso-4762-m3", name="Wrong", mates=SCREW_MATES, **kw):
    reply = place(part, name, mates, length=8 if part == "iso-4762-m3" else None, **kw)
    line = last_line(reply)
    unchanged = fingerprint() == base_print and len(state()["timeline"]) == base_log
    check(f"{label}: refused, and the design is untouched", reply["status"] != "success" and keyword in line
          and unchanged, (reply["status"], line, unchanged))


refusal("a seat alone", "under-constrained: the seat fixes the direction and the depth but not where on the face",
        mates=f"head_seat=Plate:{TOP}")
refusal("an axis alone", "nothing says how far along it the part goes",
        mates=f"shank=Plate:{HOLE}")
refusal("two seats", "over-constrained: 2 seat mates", mates=f"head_seat=Plate:{TOP}; head_seat=Plate:{TOP}")
refusal("two axes", "over-constrained: 2 axis mates",
        mates=f"head_seat=Plate:{TOP}; shank=Plate:{HOLE}; shank=Plate:{HOLE}")
refusal("a hole square to the face it should rest on", "deg off the normal of the face",
        mates='head_seat=Block:faces(normal="+z", at="max z"); shank=Block:faces(kind="cylinder", dia=4)')
refusal("an interface the part does not have", "has no interface 'foot'. Its interfaces are head_seat, shank",
        mates=f"foot=Plate:{TOP}; shank=Plate:{HOLE}")
refusal("a selector that matches several faces", "matched 6 faces",
        mates=f'head_seat=Plate:faces(kind="plane"); shank=Plate:{HOLE}')
refusal("a selector that matches none", "matched no faces",
        mates=f'head_seat=Plate:faces(normal="+z", at="max z", area=(1000000, None)); shank=Plate:{HOLE}')
refusal("a seat on a round face", "a seat rests on a flat face",
        mates=f"head_seat=Plate:{HOLE}; shank=Plate:{HOLE}")
refusal("an axis against a flat face", "an axis lines up with a cylindrical face",
        mates=f"head_seat=Plate:{TOP}; shank=Plate:{TOP}")
refusal("a body that is not there", "no body named 'Slab'", mates=f"head_seat=Slab:{TOP}; shank=Plate:{HOLE}")
refusal("a body name already used", "a body named 'Fixed' already exists", name="Fixed")
refusal("a mate in the wrong grammar", "a mate is `interface=Body:selector`", mates="head_seat on the plate")
refusal("a hole kind a mate cannot place yet", "has no interface 'bore'", mates=f"bore=Plate:{HOLE}")
revision_error = ""
try:
    fusion_actions.render(fusion_actions.get("place_part"),
                          {"part_id": "iso-4762-m3", "revision": "Rev 9", "result_name": "X",
                           "mates": SCREW_MATES, "length_mm": 8})
except fusion_actions.ActionError as exc:
    revision_error = str(exc)
check("a revision the library does not have never reaches the kernel: the step is refused at render with "
      "the revision it has", "is not at revision 'Rev 9'" in revision_error and REV["iso-4762-m3"] in revision_error,
      revision_error)
check("every refusal above left the log where it was", len(state()["timeline"]) == base_log)

# ═════════════════════════════════════════════════════════════════════════════
section("a reference is for checking the fit; only a component is made")
new("pp-export")
plate()
assert place("iso-4762-m3", "RefScrew", SCREW_MATES, length=8, role="reference")["status"] == "success"
assert place("iso-7089-m3", "CompWasher", f'seat=Plate:{UNDER}; bore=RefScrew:faces(kind="cylinder", dia=3)',
             role="component")["status"] == "success"
# a STEP file carries no body names, so the solids in it are counted
solids = lambda path: path.read_text(errors="replace").count("MANIFOLD_SOLID_BREP")
whole = TMP / "whole.step"
llm.export_part(whole)
check("the STEP of the whole design holds two solids, the plate and the component: not the reference",
      solids(whole) == 2, solids(whole))
named = TMP / "named.step"
llm.export_part(named, bodies=["RefScrew"])
check("a reference asked for by name is exported: one solid", solids(named) == 1, solids(named))
every = TMP / "every.step"
llm.export_part(every, bodies=["Plate", "CompWasher", "RefScrew"])
check("  and all three together are three", solids(every) == 3, solids(every))
check("the state still lists the reference, so a check can see it",
      info("RefScrew")["placed"]["role"] == "reference" and info("CompWasher")["placed"]["role"] == "component")

# ═════════════════════════════════════════════════════════════════════════════
section("it is a recipe action: a parameter changed by hand moves the screw with its plate, no model")
PLAN = {"design_intent": {"archetype": "plate", "stance": "plain", "key_move": "a plate",
                          "finishing": "none"},
        "parameters": [{"name": "plate_t", "value_mm": 5}],
        "steps": ["1. [user_parameters] plate_t = 5 mm.", "2. [extrude_rectangle] 'Plate' 40 x 30 x plate_t.",
                  "3. [drill] one Ø3.4 hole at (7, -4).", "4. [place_part] an M3 screw in it."]}
RECIPE = [
    {"plan_step": 1, "action": "user_parameters", "args": {"names": "plate_t", "values_mm": "5"}},
    {"plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 40, "width_mm": 30, "height_mm": "plate_t"}},
    {"plan_step": 3, "action": "drill",
     "args": {"body_name": "Plate", "on_face": TOP, "centers_u_mm": [7], "centers_v_mm": [-4], "dia_mm": 3.4}},
    {"plan_step": 4, "action": "place_part",
     "args": {"part_id": "iso-4762-m3", "revision": REV["iso-4762-m3"], "result_name": "Screw",
              "mates": SCREW_MATES, "length_mm": 8, "role": "reference"}}]
sid = "pp-rewind"
pipeline._sessions.pop(sid, None)
new(sid)
error, replayed, st = pipeline._replay_entries([dict(e) for e in RECIPE], PLAN, state(), render_last=False)
check("the recipe builds: plate, hole, screw", not error and [e["action"] for e in replayed][-1] == "place_part", error)
check("  the screw's head sits on the plate's top, z 5", near(box("Screw")["max"][2], 8.0, 1e-3), box("Screw"))
sess = pipeline.get_session(sid)
sess.brief, sess.requirements = "a plate with a screw", {"part": "plate"}
sess.plan, sess.recipe = json.loads(json.dumps(PLAN)), replayed
sess.gated = pipeline._plan_substance(sess.plan)
sess.ended, sess.stage = "completed", "finished"
sess.snapshot = design_session.snapshot(state())
sess.sync = design_session.MATCH
summary = pipeline.run_from(sess, "rewind", "plate_t 5 -> 6 mm", user_words="plate_t 5 -> 6 mm",
                             changes=[{"change": "number", "parameter": "plate_t", "to": 6}])
b = box("Screw")
check("plate_t 5 -> 6 by rewind: replays with no model and the screw rises 1 mm with the plate it sits on",
      not summary.startswith(pipeline.REWIND_FAILED) and MODEL_CALLS == [] and near(b["min"][2], -2.0, 1e-3) and near(b["max"][2], 9.0, 1e-3), (summary, b))
f = fit("Screw", min_engagement_mm=5.5)
check("  fit on the rebuilt part: 6 mm of shank in a 6 mm plate",
      f["fits"] is True and f["engagement"]["engagement_mm"] == 6.0, f["engagement"])
check("  the recipe still holds the entry by id and revision, as the person wrote it",
      sess.recipe[3]["args"]["part_id"] == "iso-4762-m3" and sess.recipe[3]["args"]["revision"] == REV["iso-4762-m3"])
pipeline.run_from(sess, "undo")
check("UNDO puts the plate and the screw back at 5", near(box("Screw")["max"][2], 8.0, 1e-3), box("Screw"))

old = [dict(e) for e in RECIPE]
old[3] = {**old[3], "args": {**old[3]["args"], "revision": "ISO 4762 (the 1990 edition)"}}
new("pp-old")
error, replayed, st = pipeline._replay_entries(old, PLAN, state(), render_last=False)
check("a recipe naming a revision the library no longer has fails its replay at that step, by name",
      error.startswith("place_part (recipe step 4):") and "is not at revision 'ISO 4762 (the 1990 edition)'" in error
      and REV["iso-4762-m3"] in error and len(replayed) == 3, error)
check("  and the part the failed replay left holds the plate but no screw", info("Plate") is not None
      and info("Screw") is None)
gone = [dict(e) for e in RECIPE]
gone[3] = {**gone[3], "args": {**gone[3]["args"], "part_id": "iso-4762-m9"}}
new("pp-gone")
error, replayed, st = pipeline._replay_entries(gone, PLAN, state(), render_last=False)
check("an entry that is gone fails the same way, naming the step",
      error.startswith("place_part (recipe step 4):") and "no entry 'iso-4762-m9'" in error, error)

raise SystemExit(report(min_checks=57))
