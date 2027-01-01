"""What a world file is to the rest of the harness, with no kernel and no MuJoCo: found and read for
`motion` (`world_settings.py`), judged as an acceptance item (`acceptance`, kind `world`), kept
against its own code (`one_agent.unit_key`), and a script's own picture checked (`script_host.shown`)."""
import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import acceptance as A
import controller_settings
import llm
import one_agent
import script_host
import world_settings as W

TMP = Path(tempfile.mkdtemp(prefix="athena-world-settings-"))
for d in ("worlds", "controllers", "build/page"):
    (TMP / d).mkdir(parents=True)
(TMP / "controllers/a.py").write_text("A = 1\n")
(TMP / "worlds/track.py").write_text(
    'DESIGN = "parts/car.py"\nMOTION = {"duration_s": 4, "dt_s": 0.001,\n'
    '          "controller": {"file": "controllers/a.py", "rate_hz": 50}}\n')
(TMP / "worlds/other.py").write_text("def build(w):\n    pass\n")
(TMP / "worlds/sums.py").write_text("N = 2\nMOTION = {'duration_s': N * 2}\n")
(TMP / "worlds/broken.py").write_text("def build(w)\n")
(TMP / "build/page/car.drive.json").write_text(json.dumps({"inputs": {"throttle": [[0, 1]]}}))


def refused(args):
    try:
        W.for_call(args, TMP)
    except ValueError as exc:
        return str(exc)
    return ""


section("Found and read")
got = W.for_call({"world": "worlds/track.py", "duration_s": 9, "controller": {"rate_hz": 200}}, TMP)
check("the file's MOTION is under the call's own arguments",
      got["duration_s"] == 9 and got["dt_s"] == 0.001
      and got["controller"] == {"file": "controllers/a.py", "rate_hz": 200}, got)
check("the kernel is sent the file's path and hash", Path(got["world"]["path"]).name == "track.py"
      and len(got["world"]["sha256"]) == 64)
check("a call with no world is as it was", W.for_call({"duration_s": 1}, TMP) == {"duration_s": 1})
check("the worlds made for a design are those that say so",
      W.available(TMP, "parts/car.py") == ["worlds/track.py"] and len(W.available(TMP)) == 4)
got = W.for_call({"world": {"file": "worlds/track.py", "inputs": "build/page/car.drive.json"}}, TMP)
check("a person's drive is read as inputs", got["world"]["inputs"] == {"throttle": [[0, 1]]}
      and "car.drive.json" in got["world"]["inputs_from"])
check("a file that is not there is named, with those that are", "worlds/track.py" in refused({"world": "worlds/trak.py"}))
check("a stray field is named", "'arg'" in refused({"world": {"file": "worlds/track.py", "arg": {}}}))
check("MOTION written with names in it says its line", "line 2" in refused({"world": "worlds/sums.py"}))
check("a file that does not parse is left for the run to say where",
      W.for_call({"world": "worlds/broken.py"}, TMP)["world"]["file"] == "worlds/broken.py")

section("Only the tool that says it runs code runs one")
check("a world is the project's code, and preparing one is too",
      llm.runs_code("motion", {"world": "worlds/track.py"}) and not llm.runs_code("motion", {"duration_s": 1}))

section("As an acceptance item")


def judge(answer, **more):
    item, problems = A.normalise_item({"id": "w", "says": "it gets round", "kind": "world", "world": "worlds/track.py", **more})
    asked = []
    got = A.evaluate([item], {"bodies": []}, measure=lambda q, **a: asked.append((q, a)) or answer)
    return got[0], asked, problems


def answer(status="measured", **checks):
    return {"measured": True, "status": status, "summary": "ran", "guessed": ["the motor"],
            "world": {"checks": [{"name": n, "verdict": v, "says": "s"} for n, v in checks.items()]}}


r, asked, problems = judge(answer(round="PASS", upright="PASS"), duration_s=3)
check("it is `motion` with the item's own arguments", asked == [("motion", {"world": "worlds/track.py", "duration_s": 3})]
      and not problems, asked)
check("all its checks pass: PASS, with what was guessed", r.status == A.PASS and "the motor" in r.measured, r.measured)
check("one fails: FAIL", judge(answer(round="PASS", upright="FAIL"))[0].status == A.FAIL)
check("only those named are judged, and the query is not sent their names",
      judge(answer(round="PASS", upright="FAIL"), checks=["round"])[0].status == A.PASS
      and "checks" not in judge(answer(round="PASS"), checks=["round"])[1][0][1])
check("one not reached, one it never made, and no checks at all are NOT MEASURED, never passed",
      [judge(answer(round="NOT MEASURED"))[0].status, judge(answer(round="PASS"), checks=["rund"])[0].status,
       judge(answer())[0].status] == [A.UNMEASURED] * 3)
check("nor is a pass from a run that is not sound", judge(answer("COARSE STEP", round="PASS"))[0].status == A.UNMEASURED)
check("an item with no world says what it needs", "needs `world`" in " ".join(
    A.normalise_item({"id": "w", "says": "x", "kind": "world"})[1]))

section("A kept result is the code's that made it")
controller_settings.project_folder = lambda: TMP
unit = {"id": "w", "kind": "world", "sim": {"world": "worlds/track.py"}}
was = one_agent.unit_key("d", unit)
(TMP / "controllers/a.py").write_text("A = 2\n")
then = one_agent.unit_key("d", unit)
(TMP / "worlds/track.py").write_text((TMP / "worlds/track.py").read_text() + "# moved\n")
check("an edit of the controller the world names, or of the world, is measured again",
      len({was, then, one_agent.unit_key("d", unit)}) == 3)

section("A script's own picture")
pose = [0, 0, 0, 1, 0, 0, 0]
good = script_host.shown([{"t": 0, "parts": {"A": pose}, "things": {"b": pose}, "values": {"v": 1}}, {"t": 1, "parts": {"A": pose}, "things": {"b": pose}}],
                         [{"name": "b", "shape": "sphere", "size": [5]}], [{"name": "c", "ok": None}], "A", "mine")
check("it is the picture a world gives", good["frames"]["t_s"] == [0, 1] and good["frames"]["parts"]["A"] == [pose, pose]
      and good["things"][0]["on"] == {"thing": "b"} and good["checks"][0]["verdict"] == "NOT MEASURED"
      and good["logs"] == {"v": [[0, 1]]}, good)


def wrong(frames, things=()):
    try:
        script_host.shown(frames, things, [], None, "")
    except ValueError as exc:
        return str(exc)
    return ""


check("what is wrong with one is said", all([
    "`t`" in wrong([{}]), "later" in wrong([{"t": 1}, {"t": 1}]), "frame 1" in wrong([{"t": 0, "parts": {"A": pose}}, {"t": 1}]),
    "pose" in wrong([{"t": 0, "parts": {"A": [1, 2]}}]), "'b'" in wrong([{"t": 0}], [{"name": "b", "shape": "blob"}])]))

raise SystemExit(report(min_checks=20))
