"""What a world file is to the rest of the harness, with no kernel and no MuJoCo: found and read for
`motion` (`world_settings.py`), judged as an acceptance item (`acceptance`, kind `run`), what a
run of the project's code read (`files_read.py`), and a script's own picture checked (`script_host.shown`)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import acceptance as A
import files_read
import llm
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
(TMP / "worlds/raises.py").write_text("N = 2\nMOTION = {'duration_s': N / 0}\n")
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
(TMP / "worlds" / "any.py").write_text("from shared import step\n")
(TMP / "worlds" / "two.py").write_text('DESIGN = ["parts/car.py", "parts/van.py"]\n')
(TMP / "worlds" / "shared.py").write_text("def helper(): pass\n")
check("the worlds for a design are those that name it, one or several, and those that name none",
      set(W.available(TMP, "parts/car.py")) >= {"worlds/track.py", "worlds/any.py", "worlds/two.py"}
      and "worlds/track.py" not in W.available(TMP, "parts/van.py") and "worlds/two.py" in W.available(TMP, "parts/van.py")
      and "worlds/shared.py" not in W.available(TMP, "parts/car.py"), W.available(TMP, "parts/car.py"))
got = W.for_call({"world": {"file": "worlds/track.py", "inputs": "build/page/car.drive.json"}}, TMP)
check("a person's drive is read as inputs", got["world"]["inputs"] == {"throttle": [[0, 1]]}
      and "car.drive.json" in got["world"]["inputs_from"])
check("a file that is not there is named, with those that are", "worlds/track.py" in refused({"world": "worlds/trak.py"}))
check("a stray field is named", "'arg'" in refused({"world": {"file": "worlds/track.py", "arg": {}}}))
check("MOTION worked out by the file's own Python is what it comes to",
      W.for_call({"world": "worlds/sums.py"}, TMP).get("duration_s") == 4, W.for_call({"world": "worlds/sums.py"}, TMP))
check("  ...and one that raises says so, with its line",
      "ZeroDivisionError" in refused({"world": "worlds/raises.py"}) and "line 2" in refused({"world": "worlds/raises.py"}),
      refused({"world": "worlds/raises.py"}))
check("a file that does not parse is left for the run to say where",
      W.for_call({"world": "worlds/broken.py"}, TMP)["world"]["file"] == "worlds/broken.py")

section("Only the tool that says it runs code runs one")
check("a world is the project's code, and preparing one is too",
      llm.runs_code("motion", {"world": "worlds/track.py"}) and not llm.runs_code("motion", {"duration_s": 1}))

section("As an acceptance item")


def judge(answer, **more):
    item, problems = A.normalise_item({"id": "w", "says": "it gets round", "kind": "run", "query": "motion",
                                        "args": {"world": "worlds/track.py", **more.pop("args", {})}, **more})
    asked = []
    got = A.evaluate([item], {"bodies": []}, measure=lambda q, **a: asked.append((q, a)) or answer)
    return got[0], asked, problems


def answer(status="measured", **checks):
    return {"measured": True, "status": status, "summary": "ran", "guessed": ["the motor"],
            "world": {"checks": [{"name": n, "verdict": v, "says": "s"} for n, v in checks.items()]}}


r, asked, problems = judge(answer(round="PASS", upright="PASS"), args={"duration_s": 3})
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
check("unless the item says why that does not bear on it, which is shown", (lambda r: r.status == A.PASS and "why not" in r.measured)(
    judge(answer("COARSE STEP", round="PASS"), despite="why not")[0]))
check("an item that names nothing to run, or two things, says what it needs", all(
    "needs `query`" in " ".join(A.normalise_item({"id": "w", "says": "x", "kind": "run", **m})[1])
    for m in ({}, {"query": "mass", "file": "a.py"})))

section("Any number of any query")


def limit(got, **row):
    return judge(got, limits=[row], limit_source="brief: p.1")[0]


plain = {"measured": True, "deep": {"rows": [{"name": "a", "x": 4}]}, "bound": 9, "upper_bounds": ["bound"]}
check("a limit is read wherever the number is", limit(plain, of="deep.rows.a.x", max=5).status == A.PASS
      and limit(plain, of="deep.rows.a.x", min=5).status == A.FAIL, limit(plain, of="deep.rows.a.x", max=5).measured)
check("a number that is not there is NOT MEASURED, and what is there is said",
      limit(plain, of="deep.b", max=5).status == A.UNMEASURED and "upper_bounds" in limit(plain, of="deep.b", max=5).measured)
check("an upper bound never shows an at-least, and shows an at-most",
      (limit(plain, of="bound", min=5).status, limit(plain, of="bound", max=10).status) == (A.UNMEASURED, A.PASS))
check("every way an answer doubts itself keeps it from passing", [
    limit({**plain, **m}, of="bound", max=10).status for m in (
        {"doubts": ["d"]}, {"not_held": ["n"]}, {"status": "CUT SHORT"}, {"settled": False}, {"complete": False},
        {"cut_short": True}, {"convergence": {"ran": True, "converged": False}})] == [A.UNMEASURED] * 7)

section("What a run read")
env = {}
with files_read.heard(env) as to:
    (TMP / "worlds/helper.py").write_text("X = 1\n")
    (TMP / "data").mkdir()
    (TMP / "data/h.txt").write_text("1")
    code = f"""
import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location("f", {str(ROOT / "kernel/athena_kernel/files_read.py")!r})
m = importlib.util.module_from_spec(s); s.loader.exec_module(m); m.follow()
os.chdir({str(TMP)!r}); sys.path.insert(0, "worlds")
import helper
open("data/h.txt").read(); os.listdir("data")
try: open("data/none.txt")
except OSError: pass
open("data_out.txt", "w").write("x"); open("data_out.txt").read()
os._exit(3)
"""
    for _ in range(2):                            # the second time, `helper` comes from its compiled copy
        subprocess.run([sys.executable, "-I", "-c", code], env={**os.environ, **env})
    got = files_read.marks(to)
names = {os.path.relpath(p, os.path.realpath(TMP)) for p in got}
check("what it imported, opened, listed and looked for, by a process that was killed; not what it wrote or Python's own",
      names == {"worlds/helper.py", "data/h.txt", "data", "data/none.txt"}, names)
check("nothing changed is nothing said", files_read.changed(got) == [])
(TMP / "data/none.txt").write_text("now there")
check("a file that was missing and now is there is a change, of it and of its folder",
      {os.path.basename(p) for p in files_read.changed(got)} == {"none.txt", "data"})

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

raise SystemExit(report(min_checks=27))
