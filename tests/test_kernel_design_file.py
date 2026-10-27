"""A design saved to its `.athena` file and opened again, on the real kernel.

`test_design_file` proves the file with no kernel. This is where it meets one
(DESIGN_FILES.md): a plate is built by the real builder loop, SAVED, the
kernel is stopped and started again so nothing of the design survives but the
file, and the file is OPENED. What is asserted is what a user depends on:

  * SAVE writes the design's recipe, plan and spec, and writes nothing when
    nothing changed.
  * OPEN replays the recipe into a fresh document and the part that comes back
    is the part that was saved: the same bodies, volume, bounding box, faces,
    holes, parameters and operation log. A REWIND works on it, which is the
    proof the history was rebuilt.
  * THE COMPARISON CAN FAIL. The same helper that says the reopened part is the
    original is shown to say a part with a different hole, or a different
    thickness, is NOT, or "it reopened identically" would pass for anything.
  * A STEP THAT FAILS TO REPLAY IS NAMED, and the file is left byte for byte as
    it was; a file that cannot be read at all is refused; neither touches a
    design that is open.
  * THE LONGEST RECIPE (the Pi 5 case, 22 entries) reopens as the same part.

SKIPS when no kernel is installed.
"""
import json
import os
from pathlib import Path

from _harness import check, report, section

from _kernel_harness import K, TMP  # noqa: E402 — SKIPs without a kernel

import kernel_client  # noqa: E402

os.environ["AI_CAD_BACKEND"] = "kernel"
kernel_client.shared = lambda: K

import design_file as df  # noqa: E402
import design_store  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import rewind_edit  # noqa: E402
import session as S  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()

llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"

EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})

PROJECT = TMP / "project"
PROJECT.mkdir()

PLATE = {"design_intent": {"archetype": "A lid plate"},
         "parameters": [{"name": "plate_t", "value_mm": 4, "description": ""}],
         "steps": ["1. [user_parameters] plate_t.",
                   "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
                   "3. [hole] 'Lid' at (20, 10), Ø3.4.",
                   "4. [chamfer_edges] 'Lid' 0.5 on the top edges."]}
BUILD = [
    {"tool": "run_actions", "actions": [
        {"action": "user_parameters", "plan_step": 1,
         "args": {"names": "plate_t", "values_mm": "4"}},
        {"action": "extrude_rectangle", "plan_step": 2,
         "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
                  "height_mm": "plate_t"}},
        {"action": "hole", "plan_step": 3,
         "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                  "dia_mm": 3.4}},
        {"action": "chamfer_edges", "plan_step": 4,
         "args": {"body_name": "Lid", "distance_mm": 0.5, "where": "top"}}]},
    {"tool": "done", "summary": "the plate"}]


def no_model(*args, **kwargs):
    raise AssertionError("a model was called")


def copy(value):
    return json.loads(json.dumps(value))


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def state_now(sid):
    return K.request("get_state", design=sid, timeout=60)["state"]


def build_plate(sid):
    """The plate, built by the real builder in design *sid*: its session and
    the state it ended in."""
    at = {"i": 0}

    def model(prompt, image_path=None, text_model=None):
        i = min(at["i"], len(BUILD) - 1)
        at["i"] += 1
        return json.dumps({"thought": "scripted", **BUILD[i]})

    real = pipeline.call_vision_model
    pipeline.call_vision_model = model
    try:
        llm.ensure_fusion_ready()
        llm.use_design(sid)
        llm.send_request_to_fusion("new_document")
        ctx = pipeline.PipelineContext(brief="a lid plate")
        ctx.requirements = {"part": "lid plate"}
        ctx.plan = copy(PLATE)
        ctx.refresh_state()
        outcome = pipeline.run_builder("geometryAgent", ctx, "geometry", None,
                                       lambda *a: None, max_steps=12)
        ctx.refresh_state()
    finally:
        pipeline.call_vision_model = real
    assert outcome.ended == "done", outcome.final_error
    sess = pipeline.get_session(sid)
    pipeline._absorb(sess, ctx, "completed")
    return sess, ctx.state


def rewind(sess, change):
    """Change the design by rewind, with no model reachable. (ok, why, ctx);
    the result is folded back into the session."""
    pipeline._direct_kernel_at(sess)         # what handle_input does first
    ctx = pipeline._context_from_session(sess)
    ctx.refresh_state()
    rewound = rewind_edit.apply(copy(sess.recipe), copy(sess.plan), [change])
    assert not isinstance(rewound, str), rewound
    real = (pipeline.call_vision_model, pipeline.get_agent_decision)
    pipeline.call_vision_model = pipeline.get_agent_decision = no_model
    try:
        ok, why = pipeline.build_rewind(ctx, copy(sess.plan), copy(sess.recipe),
                                        rewound)
    finally:
        pipeline.call_vision_model, pipeline.get_agent_decision = real
    if ok:
        pipeline._absorb(sess, ctx, "completed")
    return ok, why, ctx


def quit_app():
    """What quitting and reopening the app leaves: no kernel process, no session
    in memory, no session file. Nothing of any design but the `.athena` files."""
    K.stop()
    pipeline._sessions.clear()
    for pointer in (llm.LOG_DIR / S.POINTER_DIR).glob("*.json"):
        pointer.unlink()


def same_part(a, b, tolerance_mm=1e-3):
    """Whether two states hold the same part. Returns (same, why).

    Every body by name; its volume, its bounding box, its face and edge counts
    and its holes. Exact to a thousandth of a millimetre or a millionth of a
    cm³, which is how closely a faithful replay reproduces a part, because it
    is the same operations on the same numbers.
    """
    names_a = sorted(x["name"] for x in a["bodies"])
    names_b = sorted(x["name"] for x in b["bodies"])
    if names_a != names_b:
        return False, f"bodies {names_a} vs {names_b}"
    for x in a["bodies"]:
        y = body(b, x["name"])
        if abs(x["volume_cm3"] - y["volume_cm3"]) > 1e-6 * max(1.0, x["volume_cm3"]):
            return False, f"{x['name']} volume {x['volume_cm3']} vs {y['volume_cm3']}"
        for corner in ("min", "max"):
            for p, q in zip(x["bounding_box_mm"][corner], y["bounding_box_mm"][corner]):
                if abs(p - q) > tolerance_mm:
                    return False, f"{x['name']} box {corner} {p} vs {q}"
        for key in ("face_count", "edge_count", "through_holes"):
            if x.get(key) != y.get(key):
                return False, f"{x['name']} {key} {x.get(key)} vs {y.get(key)}"
    return True, ""


# ═════════════════════════════════════════════════════════════════════════════
section("Save: the design becomes one file")

sess, built = build_plate("plate-1")
check("the plate is built, with one hole and a chamfer",
      body(built, "Lid")["through_holes"] == 1
      and "ChamferFeature" in [e["entity_type"] for e in built["timeline"]])

saved = design_store.save(sess, folder=PROJECT)
check("a save succeeds and writes", saved.ok and saved.wrote, saved.message)
FILE = Path(saved.path)
check("the file is <name>.athena in the project folder",
      FILE == PROJECT / "Lid plate.athena" and FILE.is_file(), saved.path)
check("the design records its file", sess.file == str(FILE))
data = df.read(FILE)
check("the file holds the recipe, the plan and the spec",
      len(data["recipe"]) == 4 and data["plan"]["parameters"][0]["name"] == "plate_t"
      and data["requirements"] == {"part": "lid plate"}
      and data["brief"] == "a lid plate" and data["id"] == "plate-1", sorted(data))
check("...and each entry says what to run: the action and its slots",
      [e["action"] for e in data["recipe"]]
      == ["user_parameters", "extrude_rectangle", "hole", "chamfer_edges"]
      and data["recipe"][2]["args"]["dia_mm"] == 3.4)

again = design_store.save(sess, folder=PROJECT)
check("a turn that changed nothing writes nothing",
      again.ok and not again.wrote and "up to date" in again.message, again.message)
mtime = FILE.stat().st_mtime_ns
design_store.save(sess, folder=PROJECT)
check("...and does not touch the file", FILE.stat().st_mtime_ns == mtime)

refused = design_store.save(sess, folder=PROJECT, running=True)
check("a save mid-run is refused", not refused.ok and "half built" in refused.message)
empty = design_store.save(S.DesignSession(id="never-built"), folder=PROJECT)
check("a design with no recipe has nothing to save, and no file is made",
      empty.ok and not empty.wrote and "Nothing to save" in empty.message
      and not (PROJECT / "Untitled.athena").exists(), empty.message)
lost, _ = build_plate("plate-3")
refused = design_store.save(lost, folder=TMP / "gone")
check("a project folder that is gone is reported by name",
      not refused.ok and "no longer exists" in refused.message, refused.message)

twin, _ = build_plate("plate-2")
second = design_store.save(twin, folder=PROJECT)
check("a second design of the same name is 'Lid plate 2.athena'",
      second.ok and Path(second.path).name == "Lid plate 2.athena", second.message)

real_default = df.default_folder
df.default_folder = lambda: TMP / "Documents" / "Athena"
orphan, _ = build_plate("plate-orphan")
placed = design_store.save(orphan)
df.default_folder = real_default
check("a design in no project is saved in the default folder, made on first use",
      placed.ok and Path(placed.path).parent == TMP / "Documents" / "Athena"
      and Path(placed.path).is_file(), placed.message)

# A change to the part writes again, to the same file.
ok, why, _ = rewind(sess, {"change": "number", "entry": 3, "slot": "dia_mm", "to": 5})
check("a change is built by rewind, with no model", ok, why)
check("...and it changed the part: a wider hole, less material",
      body(state_now("plate-1"), "Lid")["volume_cm3"] < body(built, "Lid")["volume_cm3"])
changed = design_store.save(sess, folder=PROJECT)
check("a change to the design writes the file again, in the same place",
      changed.ok and changed.wrote and Path(changed.path) == FILE, changed.message)
check("...and the file holds the changed recipe",
      df.read(FILE)["recipe"][2]["args"]["dia_mm"] == 5)
WIDE = state_now("plate-1")
ok, why, _ = rewind(sess, {"change": "number", "entry": 3, "slot": "dia_mm", "to": 3.4})
design_store.save(sess, folder=PROJECT)
ORIGINAL = state_now("plate-1")
check("the hole is back to Ø3.4 and saved so",
      ok and body(ORIGINAL, "Lid")["volume_cm3"] > body(WIDE, "Lid")["volume_cm3"]
      and df.read(FILE)["recipe"][2]["args"]["dia_mm"] == 3.4)


# A fast-path edit of a parameter moves the part without a rebuild. The file
# has to say so: found by a live reopen, which brought a plate changed from 4
# to 6 mm back 4 mm thick, because the step that sets the parameter was kept
# as it was while the plan said 6.
fast = design_store.save(twin, folder=PROJECT)
ok_edit = pipeline.try_parametric_edit("set plate_t to 6 mm", twin.requirements,
                                       session=twin)
check("a one-parameter edit is applied by the fast path, replaying the build",
      ok_edit is not None and "no model call" in ok_edit, ok_edit)
EDITED = state_now("plate-2")
check("...and the plate is 6 mm thick",
      abs(body(EDITED, "Lid")["bounding_box_mm"]["max"][2]
          - body(EDITED, "Lid")["bounding_box_mm"]["min"][2] - 6) < 0.01)
check("the recipe's parameter step says 6, so it describes the part as it is",
      twin.recipe[0]["args"]["values_mm"] == ["6.0"], twin.recipe[0]["args"])
design_store.save(twin, folder=PROJECT)
quit_app()
design_store.open_file(Path(fast.path))
REOPENED = state_now("plate-2")
check("a design edited by the fast path reopens as edited, not as it was built",
      same_part(EDITED, REOPENED)[0], same_part(EDITED, REOPENED))

# ═════════════════════════════════════════════════════════════════════════════
section("The comparison can fail")

check("a part is the same as itself", same_part(ORIGINAL, ORIGINAL)[0])
check("a part with a different hole is not the same part",
      not same_part(ORIGINAL, WIDE)[0], same_part(ORIGINAL, WIDE))
thick = copy(ORIGINAL)
thick["bodies"][0]["bounding_box_mm"]["max"][2] += 0.01
check("a box that moved by a hundredth of a millimetre is not the same part",
      not same_part(ORIGINAL, thick)[0])
renamed = copy(ORIGINAL)
renamed["bodies"][0]["name"] = "Other"
check("a body with another name is not the same part",
      not same_part(ORIGINAL, renamed)[0])
more_faces = copy(ORIGINAL)
more_faces["bodies"][0]["face_count"] += 1
check("a face more is not the same part", not same_part(ORIGINAL, more_faces)[0])


# ═════════════════════════════════════════════════════════════════════════════
section("Open: quit everything, then replay the file")

quit_app()
check("nothing of the design is left in memory",
      "plate-1" not in pipeline._sessions
      and not list((llm.LOG_DIR / S.POINTER_DIR).glob("*.json")))

opened = design_store.open_file(FILE)
check("the file opens", opened.ok, opened.message)
check("...and says what it replayed and how long it took",
      "4 steps replayed" in opened.message and opened.seconds and opened.seconds > 0,
      (opened.message, opened.seconds))
AFTER = state_now("plate-1")
check("the part that comes back is the part that was saved",
      same_part(ORIGINAL, AFTER)[0], same_part(ORIGINAL, AFTER))
check("...with the same parameters and the same operation log",
      AFTER["parameters"] == ORIGINAL["parameters"]
      and [e["entity_type"] for e in AFTER["timeline"]]
      == [e["entity_type"] for e in ORIGINAL["timeline"]])
live = pipeline.get_session("plate-1")
check("the design is back in the session, matching what the kernel holds",
      live.file == str(FILE) and live.sync == S.MATCH and len(live.recipe) == 4
      and live.brief == "a lid plate" and live.requirements == {"part": "lid plate"}
      and S.compare(live.snapshot, AFTER).kind == S.MATCH,
      (live.file == str(FILE), live.sync, len(live.recipe), live.brief, live.requirements, S.compare(live.snapshot, AFTER)))
check("its recipe carries the history a rewind needs",
      [e["timeline_before"] for e in live.recipe] == [0, 0, 1, 2],
      [e.get("timeline_before") for e in live.recipe])

ok, why, ctx = rewind(live, {"change": "number", "entry": 3, "slot": "dia_mm", "to": 6})
check("a rewind on the reopened design builds, with no model", ok, why)
check("...and the plate lost material to the wider hole",
      body(ctx.state, "Lid")["volume_cm3"] < body(AFTER, "Lid")["volume_cm3"])
check("a change after reopening saves into the same file",
      design_store.save(live, folder=PROJECT).wrote and live.file == str(FILE)
      and df.read(FILE)["recipe"][2]["args"]["dia_mm"] == 6)

# Put the file back to Ø3.4 for the cases below.
ok, why, _ = rewind(live, {"change": "number", "entry": 3, "slot": "dia_mm", "to": 3.4})
design_store.save(live, folder=PROJECT)

held = design_store.open_file(FILE, reuse=True)
check("opening a design that is already open leaves it as it is",
      held.ok and held.reused and same_part(ORIGINAL, state_now("plate-1"))[0],
      held.message)
second_open = design_store.open_file(PROJECT / "Lid plate 2.athena")
check("a second design file opens beside the first, and the first is untouched",
      second_open.ok and "plate-2" in K.request("designs")["open"]
      and same_part(ORIGINAL, state_now("plate-1"))[0], second_open.message)


# ═════════════════════════════════════════════════════════════════════════════
section("A file that builds a different part is opened as what it says")

# The file is the source: change it and the part changes. This is the proof
# that open really replays the recipe, and that the comparison above is
# looking at something that can move.
thicker = copy(df.read(FILE))
thicker["plan"]["parameters"][0]["value_mm"] = 9
thicker["recipe"][0]["args"]["values_mm"] = "9"
THICK = PROJECT / "Thick.athena"
df.write(THICK, thicker)
quit_app()
opened = design_store.open_file(THICK)
check("a file whose plate is 9 mm thick opens", opened.ok, opened.message)
check("...as a thicker plate than the one saved before",
      not same_part(ORIGINAL, state_now("plate-1"))[0]
      and body(state_now("plate-1"), "Lid")["bounding_box_mm"]["max"][2]
      - body(state_now("plate-1"), "Lid")["bounding_box_mm"]["min"][2] > 8.9)


# ═════════════════════════════════════════════════════════════════════════════
section("A step that fails to replay is named, and the file is left alone")


def forged(name, change):
    design = copy(df.read(FILE))
    change(design)
    out = PROJECT / name
    df.write(out, design)
    return out


def retire(design):
    design["recipe"][2]["action"] = "no_such_action"


gone = forged("Retired.athena", retire)
raw = gone.read_bytes()
quit_app()
design_store.open_file(FILE)             # a design that IS open must survive
mine = state_now("plate-1")
opened = design_store.open_file(gone)
check("a recipe naming an action the catalog no longer has is refused",
      not opened.ok and "no_such_action" in opened.message
      and "no longer has" in opened.message, opened.message)
check("...with the step number, and the file said to be unchanged",
      "recipe step 3" in opened.message and "was not changed" in opened.message,
      opened.message)
check("...and the file is byte for byte what it was", gone.read_bytes() == raw)

impossible = forged("Impossible.athena",
                    lambda d: d["recipe"][2]["args"].update(dia_mm=500))
raw = impossible.read_bytes()
opened = design_store.open_file(impossible)
check("an entry the kernel refuses names the action and its step",
      not opened.ok and "hole (recipe step 3)" in opened.message, opened.message)
check("...and that file is untouched too", impossible.read_bytes() == raw)

for label, make_file, expect in (
        ("a file that is not JSON", lambda p: p.write_bytes(b"nope"), "damaged"),
        ("a file from a newer Athena",
         lambda p: df.write(p, dict(copy(df.read(FILE)), format=df.FORMAT_VERSION + 1)),
         "newer Athena"),
        ("a file with no recipe",
         lambda p: df.write(p, dict(copy(df.read(FILE)), recipe=None)), "no recipe")):
    target = PROJECT / (label.replace(" ", "-") + ".athena")
    make_file(target)
    opened = design_store.open_file(target)
    check(f"{label} is refused with a sentence", not opened.ok
          and expect in opened.message, opened.message)
opened = design_store.open_file(PROJECT / "Nothing.athena")
check("a file that is not there", not opened.ok and "is not there" in opened.message)


# ═════════════════════════════════════════════════════════════════════════════
section("Design files are for Athena's own CAD")

os.environ["AI_CAD_BACKEND"] = "fusion"
try:
    on_fusion_save = design_store.save(sess, folder=PROJECT)
    on_fusion_open = design_store.open_file(FILE)
finally:
    os.environ["AI_CAD_BACKEND"] = "kernel"
check("on Fusion a save is refused with what to do",
      not on_fusion_save.ok and "Athena's own CAD" in on_fusion_save.message,
      on_fusion_save.message)
check("on Fusion an open is refused, and reads nothing",
      not on_fusion_open.ok and "Athena's own CAD" in on_fusion_open.message
      and on_fusion_open.session is None, on_fusion_open.message)


# ═════════════════════════════════════════════════════════════════════════════
section("The longest recipe reopens as the same part")

pi5 = json.loads((Path(__file__).parent / "fixtures"
                  / "pi5_case_20261014_000458.json").read_text(encoding="utf-8"))
case = S.DesignSession(id="pi5-case", brief=pi5["brief"],
                       requirements=pi5["requirements"], plan=pi5["plan"],
                       materials_plan=pi5["materials_plan"], recipe=pi5["recipe"])
error, entries, built_state = pipeline.replay_recipe(case)
check("the Pi 5 case's recipe (22 entries) builds", not error and len(entries) == 22,
      error)
case.recipe = entries
saved = design_store.save(case, folder=PROJECT)
check("it is saved", saved.ok and saved.wrote, saved.message)
PI5_STATE = state_now("pi5-case")
quit_app()
opened = design_store.open_file(saved.path)
check("it reopens", opened.ok and "22 steps replayed" in opened.message, opened.message)
check("...as exactly the part that was saved, every body",
      same_part(PI5_STATE, state_now("pi5-case"))[0]
      and len(PI5_STATE["bodies"]) >= 2, same_part(PI5_STATE, state_now("pi5-case")))
after_pi5 = state_now("pi5-case")
check("...with the material the plan chose, which a replay has to give the "
      "bodies again",
      all(b.get("material") for b in PI5_STATE["bodies"])
      and [b.get("material") for b in after_pi5["bodies"]]
      == [b.get("material") for b in PI5_STATE["bodies"]],
      ([b.get("material") for b in PI5_STATE["bodies"]],
       [b.get("material") for b in after_pi5["bodies"]]))
print(f"      Pi 5 case, 22 entries: editable {opened.seconds} s after opening")
check("the replay of the real case was a few seconds, not minutes",
      opened.seconds < 120, opened.seconds)

print("\nslow scripts:", __import__("_kernel_harness").SLOW or "none")
raise SystemExit(report(min_checks=56))
