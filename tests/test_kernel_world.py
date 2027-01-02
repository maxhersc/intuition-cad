"""A world of the project, through the real server, kernel and design page (docs/sim/world.md).

The design is a 100 mm steel cube (7.85 kg) standing on the table. Its world pushes it with no grip,
so after t seconds under F it has gone F t^2 / 2 m; a person's push is an input. Beside it a script
makes a simulation of its own on the same design and shows it.

What has to stay true:

  * `run_code {query: motion, args: {world}}` runs it, and every tool that says it only reads does not;
  * the page is given what happened, and a design that changed is not shown the old run;
  * a person drives the same world from the page, and the run made again from what was kept is theirs;
  * an acceptance item of kind `run` is judged on a world's checks, a script's, or any number of any query,
    and measured again when any file the run read has changed;
  * a script's `design()` is the same masses, and its `show` is played.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-world-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
PROJECT = TMP / "project"
for d in ("parts", "worlds", "scripts"):
    (PROJECT / d).mkdir(parents=True)
os.chdir(PROJECT)

from _harness import check, report, section  # noqa: E402

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed")
    raise SystemExit(0)

import athena_mcp  # noqa: E402
import design_page  # noqa: E402

D = "parts/cube.py"
CUBE = '''P = {"side": 100.0}
s = P["side"]
add_body("Cube", Part.makeBox(s, s, s, V(-s / 2, -s / 2, 0)), kind="made")
ops.set_material("steel", ["Cube"])
make_part("Block", ["Cube"])
'''
MASS = 7.85
WORLD = '''DESIGN = "parts/cube.py"
MOTION = {"duration_s": 0.5, "dt_s": 0.001, "base": "table"}

def build(w):
    w.grip("Block", "table", 0.0, roll=0)
    w.push_by = w.input("push", low=0, high=100, keys={"w": 1}, script=w.arg("push", 31.4))
    w.note("the floor has no friction at all")

def step(w):
    w.push("Block", (w.push_by(), 0, 0), point_mm=(0, 0, 50))
    w.log("x (mm)", w.at("Block")[0] * 1000)

def finish(w):
    gone = w.at("Block")[0] * 1000
    w.check("gets there", gone > w.arg("far", 400), f"{gone:.1f} mm")
    return {"gone_mm": gone}
'''
FILE = PROJECT / D
FILE.write_text(CUBE)
W = PROJECT / "worlds" / "ice.py"
W.write_text(WORLD)
(PROJECT / "scripts" / "own.py").write_text('''
import mujoco
d = design(base="table")
m = d.spec().compile()
data = mujoco.MjData(m)
data.joint("Block:free").qpos[2] += 0.05
frames = []
for k in range(40):
    mujoco.mj_step(m, data)
    frames.append({"t": data.time, "parts": d.poses(m, data), "values": {"z": data.body("Block").xpos[2]}})
show(frames, checks=[{"name": "falls", "ok": True}], follow="Block", title="A drop")
result = {"kg": float(m.body("Block").mass[0])}
''')
(PROJECT / "scripts" / "bad.py").write_text('show([{"parts": {}}])\n')

agent = athena_mcp.AthenaServer()
page = design_page.Designs(PROJECT)


def call(tool, **args):
    blocks, bad = agent.call_tool(tool, {"design": D, **args})
    return "\n".join(b.get("text", "") for b in blocks), bad


def numbers(text):
    return json.JSONDecoder().raw_decode(text[text.index("Numbers: ") + 9:])[0]


try:
    call("build")
    section("The agent runs it")
    text, bad = call("run_code", query="motion", args={"world": "worlds/ice.py"})
    got = {} if bad else numbers(text)
    want = 31.4 * 0.25 / (2 * MASS) * 1e3
    gone = ((got.get("world") or {}).get("results") or {}).get("gone_mm", 0)
    check("31.4 N on the steel cube's own mass takes it F t^2 / 2 m", abs(gone - want) < 0.01 * want, (gone, want, text[:600]))
    check("the verdict, and what is not modelled, are in the words of the answer",
          "PASS gets there" in text and "no friction at all" in text.split("Numbers:")[0], text[:900])
    check("the design is as it was", "Cube" in call("state")[0] and FILE.read_text() == CUBE)
    text, bad = call("simulate", query="motion", args={"world": "worlds/ice.py"})
    check("the tool that only reads sends it to `run_code`", bad and "run_code" in text, text[:300])
    text, _ = call("run_code", query="motion", args={"world": {"file": "worlds/ice.py", "args": {"push": 3, "far": 400}}})
    check("the same file under other conditions fails, with its number", "FAIL gets there" in text, text[:400])
    text, _ = call("run_code", query="motion", args={"duration_s": 0.05, "base": "table"})
    check("a motion with no world is as it was", "in worlds/" not in text and "world" not in numbers(text), text[:300])

    section("A simulation of the script's own")
    text, bad = call("run_code", file="scripts/own.py")
    check("it has the design's own mass", not bad and abs(numbers(text)["result"]["kg"] - MASS) < 0.01, text[:500])
    check("what it showed is said to be its own numbers", "not a simulation of this harness" in text, text[:500])
    text, _ = call("run_code", file="scripts/bad.py")
    check("a picture that cannot be one is an error at the script's line", "ERROR" in text and "line 1" in text
          and "`t`" in text, text[:500])
    check("run_code says how, asked", "show(frames" in agent.call_tool("run_code", {"args": {"help": True}})[0][0]["text"])

    section("The page plays both")
    page.run(D)
    sims = {s["kind"]: s for s in page.sims(D)["sims"]}
    check("the world's run is there with its frames, shapes, checks and logs", "world" in sims
          and len(sims["world"]["frames"]["t_s"]) > 1 and sims["world"]["checks"]
          and any(t["name"] == "table" for t in sims["world"]["things"]), sorted(sims))
    own = sims.get("own") or {}
    check("and the script's, moving the design's body by its part", own.get("bodies") == {"Cube": "Block"}
          and len(own["frames"]["parts"]["Block"]) == 40 and own["title"] == "A drop", str(own)[:300])

    section("A person drives")
    check("the page offers the worlds made for this design", page.status(D)["worlds"] == ["worlds/ice.py"], page.status(D))
    began = page.drive(D, {"do": "start", "world": "worlds/ice.py"})
    check("it starts", began["ok"], began)
    n, x, told, until = 0, 0.0, None, time.monotonic() + 40
    while began["ok"] and time.monotonic() < until and x < 60:
        now = page.drive(D, {"do": "go", "after": n, "inputs": {"push": 40}})
        n, told = now.get("n", n), told or now.get("told")
        if now.get("frame"):
            x = now["frame"]["parts"]["Block"][0]
        if now.get("done"):
            break
    check("what they press moves it", x >= 60 and told["inputs"][0]["name"] == "push", (x, str(now)[:300]))
    done = page.drive(D, {"do": "stop"})["done"]
    check("it says what it came to, and where it was kept", done.get("kept") == "parts__cube.drive.json"
          and done["checks"][0]["name"] == "gets there", done)
    text, _ = call("run_code", query="motion", args={"duration_s": done["seconds"], "world": {
        "file": "worlds/ice.py", "inputs": f"build/page/{done['kept']}"}})
    check("the agent makes the same run again", abs(numbers(text)["world"]["results"]["gone_mm"]
                                                    - done["results"]["gone_mm"]) < 1e-3, (done["results"], text[:300]))
    check("another world than those offered is refused", not page.drive(D, {"do": "start", "world": "worlds/x.py"})["ok"])

    section("As a requirement")
    call("accept", items=[{"id": "goes", "says": "31 N takes it 400 mm", "kind": "run", "query": "motion",
                           "args": {"world": "worlds/ice.py"}}])
    text, _ = call("check")
    check("it passes with its number", "goes" in text and "PASS gets there" in text, text[:900])
    (PROJECT / "data").mkdir()
    (PROJECT / "data/far.txt").write_text("400")
    W.write_text(WORLD.replace('w.arg("far", 400)', 'float(open("../data/far.txt").read())'))
    text, _ = call("check")
    check("a changed world is measured again", "PASS gets there" in text and "1 measured now" in text, text[:900])
    check("and not when nothing has changed", "Nothing has changed" in call("check")[0])
    (PROJECT / "data/far.txt").write_text("900")
    check("the project says which check is out of date, and why", "data/far.txt, changed since" in call("project")[0])
    text, _ = call("check")
    check("nor is a pass kept when a file the world opened, wherever it is, has changed", "FAIL gets there" in text, text[:900])

    (PROJECT / "scripts/own.py").write_text('''from helper import LIMIT
mass = query("mass")["total_mass_g"]
check("light", mass < LIMIT, f"{mass:g} g")
query("stress", body="Cube")
check("later", True, "after a query that was not measured")
check("anyway", True, "the same", despite="it used only the mass")
result = {"deep": [{"name": "m", "g": mass}]}
''')
    (PROJECT / "scripts/helper.py").write_text("LIMIT = 8000\n")
    own = {"kind": "run", "file": "scripts/own.py", "says": "s"}
    call("accept", items=[{**own, "id": "own", "checks": ["light", "anyway"]}, {**own, "id": "all"},
                          {**own, "id": "number", "limits": [{"of": "result.deep.m.g", "min": 7000, "max": 7900}],
                           "limit_source": "brief: 1", "despite": "only the mass is read"},
                          {"id": "quick", "says": "s", "kind": "run", "query": "mass",
                           "limits": [{"of": "total_mass_g", "max": 100}], "limit_source": "brief: 1"}])
    text, _ = call("check")
    lines = {k: next((ln for ln in text.splitlines() if f" {k}" in ln and ("PASS" in ln or "FAIL" in ln or "NOT M" in ln)), "") for k in ("own", "all", "number", "quick")}
    check("a script of the project is a requirement, on the checks it makes", "PASS" in lines["own"] and "7850 g" in text, text[:1500])
    check("what it passed on a query that was not measured is NOT MEASURED", "NOT MEASURED" in lines["all"], lines)
    check("and on any number in what it gives", "PASS" in lines["number"] and "7850" in lines["number"], lines)
    check("any query's number can be one too", "FAIL" in lines["quick"], lines)
    (PROJECT / "scripts/helper.py").write_text("LIMIT = 10\n")
    text, _ = call("check")
    check("what it imports is read again", "FAIL light" in text, text[:900])

    section("After an edit")
    FILE.write_text(CUBE.replace("100.0", "90.0"))
    check("the old design's runs are not played on the new one", page.sims(D)["sims"] == [])
finally:
    page.close()
    agent.close()

raise SystemExit(report(min_checks=29))
