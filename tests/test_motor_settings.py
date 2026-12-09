"""Motor figures from a project's `electrical.json`, handed to `drive`. No kernel.

What the tests exist to keep true: a rating travels with its own source; a call's
own figure wins and takes over the whole quantity; a rating with no source is a
guess; what cannot be resolved is a sentence in the arguments, never a refusal;
`llm.measure("drive", ...)` is where it happens; nothing is written.
"""
import json
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

import llm  # noqa: E402
import motor_settings as S  # noqa: E402
import runtime  # noqa: E402

FOLDER = Path(tempfile.mkdtemp(prefix="athena-motors-project-"))
RECORD = {"components": {
    "elbow_servo": {"kind": "servo", "body": "Servo3", "ratings": {
        "stall_torque_kgf_cm": {"value": 1.8, "source": "datasheet", "ref": "p.1"},
        "sec_per_60deg": {"value": 0.1, "source": "datasheet: p.1"},
        "stall_current_a": 0.7,
        "voltage_v": {"value": 4.8, "source": "datasheet"},
        "supply_v": {"value": 5.0, "source": "brief"},
        "efficiency": {"value": 0.9, "source": "guess"}}},
    "drive_motor": {"kind": "motor", "body": "Can", "ratings": {
        "stall_torque_nm": {"value": 0.05, "source": "datasheet"},
        "no_load_speed_rpm": {"value": 12000, "source": "datasheet"}}},
    "ctrl": {"kind": "board", "ratings": {}},
}}
(FOLDER / "electrical.json").write_text(json.dumps(RECORD))
BEFORE = (FOLDER / "electrical.json").read_bytes()


def one(entry, folder=FOLDER):
    return S.for_call({"motors": {"elbow": entry}}, folder=folder)


section("A component's ratings become the motor's figures")
got = one("elbow_servo")
m = got["motors"]["elbow"]
check("by component id: a servo, with the component and its body named",
      m["type"] == "servo" and m["component"] == "elbow_servo" and m["body"] == "Servo3", m)
check("each rating keeps its own source and says where from",
      m["stall_torque_kgf_cm"] == {"value": 1.8, "source": "datasheet: p.1; electrical.json elbow_servo"}
      and m["sec_per_60deg"]["source"].startswith("datasheet:"), m)
check("a rating with no source is a guess", m["stall_current_a"]["source"].startswith("guess:"), m)
check("a rating that is no motor figure is not passed", "efficiency" not in m, m)
built = S.motors.motor({k: v for k, v in m.items() if k not in ("component", "body")})
KT = 1.8 * 9.80665 * 0.01 / 0.7
check("and the kernel's model reads them: moved to the 5 V supply, torque Kt V / R",
      abs(built.voltage - 5.0) < 1e-9 and abs(built.stall_current - 5.0 / (4.8 / 0.7)) < 1e-9
      and abs(built.stall_torque - KT * 5.0 / (4.8 / 0.7)) < 1e-9, built)
check("the other motor is named as assigned to no joint",
      any("drive_motor (body Can)" in n and "assigned to no joint" in n for n in got["settings_notes"])
      and not any("ctrl" in n for n in got["settings_notes"]), got["settings_notes"])
check("by the body it is", one({"body": "Servo3"})["motors"]["elbow"]["component"] == "elbow_servo")
check("by body as a bare name", one("Can")["motors"]["elbow"]["type"] == "dc")

section("The call's own figure wins")
m = one({"component": "elbow_servo", "stall_torque_nm": 0.5, "source": "measured: scale",
         "transmission": {"reduction": 2, "source": "brief"}, "count": 2})["motors"]["elbow"]
check("it takes over the quantity: the rating in the other unit is dropped",
      m["stall_torque_nm"] == 0.5 and "stall_torque_kgf_cm" not in m, m)
check("transmission and count go through", m["count"] == 2 and m["transmission"]["reduction"] == 2)
check("the ratings keep their own source, not the call's blanket one",
      m["voltage_v"]["source"].startswith("datasheet"), m)
check("a motor stated in full is left alone",
      one({"type": "dc", "stall_torque_nm": 1})["motors"]["elbow"] == {"type": "dc", "stall_torque_nm": 1})

section("What cannot be resolved is said")
m = one("nobody")["motors"]["elbow"]
check("an unknown name lists the components",
      "elbow_servo" in m["unresolved"] and m["component"] == "nobody", m)
m = one("ctrl")
check("a component that is no motor and states none is said",
      any("not servo or motor" in n for n in m["settings_notes"])
      and any("states no motor rating" in n for n in m["settings_notes"]), m["settings_notes"])
check("no project folder is said", "no project folder" in S.for_call(
    {"motors": {"elbow": "elbow_servo"}}, folder="")["motors"]["elbow"]["unresolved"])
bad = Path(tempfile.mkdtemp(prefix="athena-motors-bad-"))
(bad / "electrical.json").write_text("{not json")
got = one("elbow_servo", folder=bad)
check("a broken file is a sentence, in the motor and in the notes",
      "not valid JSON" in got["motors"]["elbow"]["unresolved"]
      and any("not valid JSON" in n for n in got["settings_notes"]), got)
empty = Path(tempfile.mkdtemp(prefix="athena-motors-none-"))
check("a project with no record adds no note",
      "settings_notes" not in S.for_call({"motors": {"e": {"stall_torque_nm": 1}}}, folder=empty))
check("nothing was written", (FOLDER / "electrical.json").read_bytes() == BEFORE
      and sorted(p.name for p in FOLDER.iterdir()) == ["electrical.json"])

section("llm.measure fills them in for drive, and only for drive")
sent = {}


def fake(kind, **fields):
    sent.clear()
    sent.update(fields)
    return {"status": "success", "measurement": {}}


llm.send_request_to_fusion = fake
runtime.use_project(str(FOLDER))
llm.measure("drive", motors={"elbow": "elbow_servo"})
check("the kernel is handed figures, not a name",
      sent["args"]["motors"]["elbow"]["stall_torque_kgf_cm"]["value"] == 1.8, sent)
llm.measure("drive", motors={}, time_limit_s=90)
check("its own time limit sets the wait", sent["timeout"] >= 110, sent["timeout"])
llm.measure("statics", pose={})
check("another query is left alone", "settings_notes" not in sent["args"], sent["args"])

section("a controller's actuators name their motors the same way (simulate motion)")
(FOLDER / "controllers").mkdir(exist_ok=True)
(FOLDER / "controllers" / "c.py").write_text("RATE_HZ = 100\ndef step(t, s, st):\n    return {}\n")
got = S.for_call({"controller": {"file": "controllers/c.py", "actuators": {
    "lift": {"kind": "dc", "joint": "Elbow", "motor": "electrical:drive_motor"},
    "grip": {"kind": "torque", "joint": "Jaw"},
    "elbow": {"kind": "servo", "joint": "Elbow", "motor": {"body": "Servo3"}}}}}, folder=FOLDER)
acts = got["controller"]["actuators"]
check("\"electrical:<id>\" is a component: its ratings with their sources",
      acts["lift"]["motor"]["stall_torque_nm"]["value"] == 0.05
      and acts["lift"]["motor"]["component"] == "drive_motor"
      and "electrical.json drive_motor" in acts["lift"]["motor"]["stall_torque_nm"]["source"], acts["lift"])
check("  ...so is {body}, and an actuator with no motor is left as it is",
      acts["elbow"]["motor"]["component"] == "elbow_servo" and acts["grip"] == {"kind": "torque", "joint": "Jaw"})
check("  ...no motor component is left over, so none is named as unassigned",
      not any("assigned to no joint" in n for n in got.get("settings_notes", [])), got.get("settings_notes"))
miss = S.for_call({"controller": {"actuators": {"m": {"kind": "dc", "motor": "electrical:M9"}}}},
                  folder=FOLDER)["controller"]["actuators"]["m"]["motor"]
check("  ...one that is not in the record is unresolved, naming the components",
      "M9" in miss["unresolved"] and "elbow_servo" in miss["unresolved"], miss)
llm.measure("motion", controller={"file": "controllers/c.py", "actuators": {
    "lift": {"kind": "dc", "joint": "Elbow", "motor": "electrical:drive_motor"}}})
check("llm.measure hands the kernel the file's absolute path and the motor's figures",
      sent["args"]["controller"]["path"] == str((FOLDER / "controllers" / "c.py").resolve())
      and sent["args"]["controller"]["actuators"]["lift"]["motor"]["no_load_speed_rpm"]["value"] == 12000,
      sent["args"])
check("  ...and waits for the run's own limit and the controller's", sent["timeout"] >= 110,
      sent["timeout"])
try:
    llm.measure("motion", controller={"file": "controllers/none.py"})
    why = ""
except llm.PipelineError as exc:
    why = str(exc)
check("a controller file the project lacks is refused before the kernel, naming those there",
      "controllers/c.py" in why, why)

raise SystemExit(report(min_checks=28))
