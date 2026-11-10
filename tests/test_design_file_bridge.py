"""The Mac app's and the terminal's way to a design file: `save_design`,
`open_design`, `/save`, `/open`, and the save that ends every turn. In-process
`Bridge`, real kernel, no model.

What is load-bearing:

  * THE SAVE AT THE END OF A TURN is `Bridge._save_design`, in `_run`'s
    `finally` beside the project export, and `tui.save_after_turn` in both
    shells. A design with no recipe yet and a Fusion run write nothing and say
    nothing.
  * OPENING NEVER FREEZES THE APP. `open_design` runs on the bridge's one
    worker, reported as a run is (`run_state`), and is refused while another run
    holds it.
  * THE OPENED PART IS DRAWN, as the design it belongs to.
  * A STEP THAT FAILS IS A FAILED OPEN AND A NOTICE that names it.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

TMP = Path(tempfile.mkdtemp(prefix="athena-bridge-files-"))
K = kernel_client.Kernel(autosave=TMP / "autosave.FCStd", log_path=TMP / "kernel.log",
                         home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: K

import design_file as df  # noqa: E402
import gui_bridge  # noqa: E402 — claims stdout
import inspect  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as S  # noqa: E402
import tui  # noqa: E402

PROJECT = TMP / "project"
PROJECT.mkdir()
EVENTS: list[dict] = []
bridge = gui_bridge.Bridge()
bridge.send = lambda kind, **data: EVENTS.append({"kind": kind, **data})
MESH_FILE = gui_bridge.MESH_PATH

PLAN = {"design_intent": {"archetype": "A lid plate"},
        "parameters": [{"name": "plate_t", "value_mm": 4, "description": ""}],
        "steps": ["1. [user_parameters] plate_t.", "2. [extrude_rectangle] 'Lid'.",
                  "3. [hole] 'Lid'."]}
RECIPE = [
    {"seq": 0, "action": "user_parameters", "plan_step": 1,
     "args": {"names": "plate_t", "values_mm": "4"}},
    {"seq": 1, "action": "extrude_rectangle", "plan_step": 2,
     "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
              "height_mm": "plate_t"}},
    {"seq": 2, "action": "hole", "plan_step": 3,
     "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
              "dia_mm": 3.4}}]


def copy(value):
    return json.loads(json.dumps(value))


def built(sid):
    """A session whose recipe was just built into the kernel (no model)."""
    sess = S.DesignSession(id=sid, brief="a lid plate",
                           requirements={"part": "lid plate"},
                           plan=copy(PLAN), recipe=copy(RECIPE))
    pipeline.adopt_session(sess)
    error, entries, state = pipeline.replay_recipe(sess)
    assert not error, error
    sess.recipe = entries
    sess.snapshot = S.snapshot(state)
    return sess


def last(kind):
    return next((e for e in reversed(EVENTS) if e["kind"] == kind), {})


def finish():
    """Wait for the bridge's worker, as the app does by watching `run_state`."""
    worker = bridge.worker
    if worker is not None and hasattr(worker, "join"):
        worker.join(timeout=300)


def quit_app():
    K.stop()
    pipeline._sessions.clear()
    for pointer in (llm.LOG_DIR / S.POINTER_DIR).glob("*.json"):
        pointer.unlink()


# ═════════════════════════════════════════════════════════════════════════════
section("A turn that ends with a recipe writes its file")

sess = built("APP-1")
EVENTS.clear()
bridge._save_design("APP-1", str(PROJECT))
saved = last("design_saved")
check("the end of a turn saves the design into the project",
      saved.get("ok") and saved.get("wrote")
      and saved.get("path") == str(PROJECT / "Lid plate.athena")
      and Path(saved["path"]).is_file(), saved)
check("the event is stamped with the design", saved.get("session") == "APP-1")
check("the design is saved with its session, so a restart knows the file",
      S.load("APP-1", llm.LOG_DIR).file == saved["path"])
EVENTS.clear()
bridge._save_design("APP-1", str(PROJECT))
check("a turn that changed nothing says it wrote nothing",
      last("design_saved").get("ok") and last("design_saved").get("wrote") is False,
      EVENTS)

EVENTS.clear()
bridge._save_design("NO-RECIPE", str(PROJECT))
check("a design with no recipe yet is silent, not an error", EVENTS == [], EVENTS)
os.environ["AI_CAD_BACKEND"] = "fusion"
bridge._save_design("APP-1", str(PROJECT))
os.environ["AI_CAD_BACKEND"] = "kernel"
check("on Fusion nothing is saved and nothing is said", EVENTS == [], EVENTS)

bridge.worker = object()
bridge.handle({"cmd": "save_design", "session": "APP-1", "project": str(PROJECT)})
refused = last("design_saved")
bridge.worker = None
check("the app's save command is refused mid-run, with why",
      refused.get("ok") is False and "half built" in refused.get("message", ""), refused)
check("...and the refusal reaches the user as a notice too",
      "half built" in last("notice").get("text", ""))
bridge.handle({"cmd": "save_design", "session": "APP-1", "project": str(PROJECT)})
check("the app's save command answers with the file",
      last("design_saved").get("ok") and last("design_saved").get("path") == saved["path"])
EVENTS.clear()
bridge.handle({"cmd": "save_design"})
check("a save with no design named is a notice, not a crash",
      last("notice").get("text", "").startswith("Which design"), EVENTS)


# ═════════════════════════════════════════════════════════════════════════════
section("open_design: the recipe is replayed, off the app's thread")

FILE = Path(saved["path"])
ORIGINAL = K.request("get_state", design="APP-1", timeout=60)["state"]
quit_app()
EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1", "file": str(FILE)})
check("the app is told the design is busy at once",
      last("run_state").get("state") == "running"
      and last("run_state").get("session") == "APP-1", EVENTS[:2])
finish()
kinds = [e["kind"] for e in EVENTS]
check("it announces the open, reports it, then draws the part",
      kinds.index("design_opening") < kinds.index("design_opened")
      < kinds.index("mesh"), kinds)
opened = last("design_opened")
check("the design opened, as the design the app named",
      opened.get("ok") and opened.get("session") == "APP-1"
      and "3 steps replayed" in opened.get("message", "")
      and opened.get("seconds") and not opened.get("reused"), opened)
check("the part is drawn as that design",
      last("mesh").get("session") == "APP-1" and last("mesh").get("bodies") == 1,
      last("mesh"))
check("and the worker is released", bridge.worker is None
      and last("run_state").get("state") == "idle")
drawn = json.loads(MESH_FILE.read_text()) if MESH_FILE.exists() else {}
check("what was drawn is the opened design's part",
      [b["name"] for b in drawn.get("bodies", [])] == ["Lid"], list(drawn))
after = K.request("get_state", design="APP-1", timeout=60)["state"]
check("the kernel holds the part that was saved",
      abs(after["bodies"][0]["volume_cm3"] - ORIGINAL["bodies"][0]["volume_cm3"]) < 1e-6
      and after["bodies"][0]["bounding_box_mm"] == ORIGINAL["bodies"][0]["bounding_box_mm"])

EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1", "file": str(FILE)})
finish()
check("selecting a design that is already open does not replay it, or redraw it",
      last("design_opened").get("reused") is True
      and not [e for e in EVENTS if e["kind"] == "mesh"], EVENTS)

bridge.worker = object()
EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1", "file": str(FILE)})
bridge.worker = None
check("opening is refused while a run holds the CAD",
      last("notice").get("text", "").startswith("Another design is running")
      and not [e for e in EVENTS if e["kind"] == "design_opened"], EVENTS)
EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1"})
check("an open with no file is a notice",
      "needs a file" in last("notice").get("text", ""))

EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1",
               "file": str(PROJECT / "Gone.athena")})
finish()
check("a file that is not there is a failed open and a notice",
      last("design_opened").get("ok") is False
      and "is not there" in last("notice").get("text", ""), EVENTS)
check("...and nothing was drawn", not [e for e in EVENTS if e["kind"] == "mesh"])

broken = copy(df.read(FILE))
broken["recipe"][2]["action"] = "no_such_action"
BROKEN = PROJECT / "Broken.athena"
df.write(BROKEN, broken)
raw = BROKEN.read_bytes()
quit_app()
EVENTS.clear()
bridge.handle({"cmd": "open_design", "session": "APP-1", "file": str(BROKEN)})
finish()
check("a step that cannot replay is a failed open that names the action",
      last("design_opened").get("ok") is False
      and "no_such_action" in last("design_opened").get("message", "")
      and "no_such_action" in last("notice").get("text", ""), last("design_opened"))
check("...nothing is drawn, and the file is as it was",
      not [e for e in EVENTS if e["kind"] == "mesh"] and BROKEN.read_bytes() == raw)
check("the worker is released after a failure too", bridge.worker is None
      and last("run_state").get("state") == "idle")


# ═════════════════════════════════════════════════════════════════════════════
section("The terminal: /save, /open and the save after a turn")

terminal = built("TERM-1")
df.default_folder = lambda: TMP / "Documents" / "Athena"
check("/save and /open are commands, with help for the completer",
      "/save" in tui.COMMANDS and "/open" in tui.COMMANDS)
check("with no design there is nothing to save",
      "no design yet" in tui.run_save("", False, None).plain)
check("a save mid-run is refused",
      "half built" in tui.run_save("", True, terminal).plain)
line = tui.run_save(str(PROJECT), False, terminal).plain
check("/save <folder> writes the design there and says where",
      "Saved" in line and (PROJECT / "Lid plate 2.athena").is_file(), line)
check("a second /save says it is up to date",
      "up to date" in tui.run_save(str(PROJECT), False, terminal).plain)

fresh = built("TERM-2")
pipeline._sessions[pipeline._PROCESS_SESSION] = fresh
note = tui.save_after_turn(pipeline)
check("a turn that left a new design prints where it went (the default folder)",
      note is not None and "Saved" in note.plain
      and (TMP / "Documents" / "Athena" / "Lid plate.athena").is_file(), note)
check("and the next turn, with nothing changed, prints nothing",
      tui.save_after_turn(pipeline) is None)
pipeline._sessions.pop(pipeline._PROCESS_SESSION, None)
check("a process with no design saves nothing", tui.save_after_turn(pipeline) is None)

check("/open asks which file", "which file" in tui.run_open("", False).plain)
check("/open is refused mid-run, before it looks at the file",
      "wait for the run" in tui.run_open(str(FILE), True).plain)
check("/open of a file that is not there says so",
      "is not there" in tui.run_open(str(PROJECT / "Nope.athena"), False).plain)
quit_app()
line = tui.run_open(str(PROJECT / "Lid plate 2.athena"), False).plain
check("/open replays the file and says so", "3 steps replayed" in line, line)
line = tui.run_open(str(BROKEN), False).plain
check("/open of a file with a step that fails says which",
      "not opened" in line and "no_such_action" in line, line)
shell_src = inspect.getsource(tui.Shell._command)
check("both shells run the commands, and save after a turn",
      '"/save"' in shell_src and "run_save(" in shell_src and "run_open(" in shell_src
      and "save_after_turn(self.pipeline)" in inspect.getsource(tui.Shell._run)
      and "save_after_turn(pipeline)" in inspect.getsource(tui._plain_main))

run_src = inspect.getsource(gui_bridge.Bridge._run)
finally_part = run_src[run_src.index("finally:"):]
check("the app's turn ends by saving the design, after the project export, "
      "never for the scripted demo",
      "self._save_design(session, project, request=text)" in finally_part
      and finally_part.index("_export_to_project") < finally_part.index("_save_design")
      and "if not demo:" in finally_part.split("_save_design")[0].splitlines()[-2],
      finally_part[:400])

check("the commands and events are documented in the bridge's protocol list",
      all(word in gui_bridge.__doc__ for word in (
          '{"cmd": "save_design"', '{"cmd": "open_design"',
          "`design_saved`", "`design_opened`", "`design_opening`")))

MESH_FILE.unlink(missing_ok=True)
raise SystemExit(report(min_checks=38))
