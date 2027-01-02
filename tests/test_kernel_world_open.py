"""What a world reaches beyond its own file (docs/sim/world.md): cameras that draw, things from files and
arrays, several designs of a project each with its own controller, the other simulations on the same clock,
and code in any language. The cases are unlike each other on purpose.

    follow   a cart drives after something that walks, by what its camera sees and nothing else; a second
             design, a gate with a motor of its own and a controller in another language, opens when it is near
    warm     a world in `coupled`: a state follows what the world logs, the world reads the state back
    asks     a world asks `mass` and `beam`; a run's worst instant goes to `stress`
    yard     a world written in another language, with a sensor of its own
    any      a script in another language, judged by its own checks
    page     a person drives the coupled world

Cases in another language SKIP when node is not installed. SKIPS when no kernel is.
"""
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-world-open-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
PROJECT = TMP / "project"
for d in ("parts", "worlds/street", "scripts", "controllers", "things"):
    (PROJECT / d).mkdir(parents=True)
os.chdir(PROJECT)

from _harness import check, report, section  # noqa: E402

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed")
    raise SystemExit(0)

import athena_mcp  # noqa: E402

NODE = shutil.which("node") or ("/opt/node22/bin/node" if os.path.exists("/opt/node22/bin/node") else None)

FILES = {
    "parts/cart.py": '''P = {"long": 200.0}
add_body("Deck", Part.makeBox(P["long"], 120, 60, V(-P["long"] / 2, -60, 0)), kind="made")
ops.set_material("aluminum", ["Deck"])
make_part("Cart", ["Deck"])
''',
    "parts/gate.py": '''P = {"arm": 400.0}
add_body("Post", Part.makeBox(60, 60, 200, V(-30, -30, 0)), kind="made")
add_body("Bar", Part.makeBox(P["arm"], 20, 20, V(0, -10, 210)), kind="made")
ops.set_material("aluminum", ["Post", "Bar"])
make_part("Stand", ["Post"], grounded=True)
make_part("Boom", ["Bar"])
joint("lift", moving="Boom", fixed="Stand", kind="revolute", axis="y", origin=(0, 0, 220), range=(-90, 5))
''',
    # a folder of a world, which imports what is beside it
    "worlds/street/world.py": '''from scenery import figure, tree
DESIGN = "parts/cart.py"
MOTION = {"duration_s": 4, "dt_s": 0.001, "base": "table",
          "controller": {"file": "controllers/chase.py"},
          "world": {"designs": {"gate": {"design": "parts/gate.py", "at_mm": [1500, 700, 0], "yaw_deg": 90,
                                         "motion": {"base": "fixed"}}}}}

def build(w):
    w.eye = w.camera("eye", on="Cart", at_mm=(100, 0, 50), forward=(1, 0, 0.1), fov_deg=80, width=96, height=72)
    w.sensor("eye", w.eye, rate_hz=20, delay_s=0.04, about="a perfect lens, no blur")
    w.add(figure(), name="walker", at=(1.2, 0, 0), moves="by hand", solid="hull")
    w.add("things/crate.obj", at=(2.5, -1.0, 0), yaw_deg=30)
    w.add(tree(), name="tree", at=(3, 1.5, 0))
    w.sensor("near", lambda: w.touching("gate/Boom") or w.at("Cart")[0] > 0.5, to="gate", rate_hz=20)
    w.command("drive", (0.0, 0.0))

def step(w):
    w.move("walker", at=(1.2 + 0.25 * w.t, 0.5 * w.t / 4, 0))
    go, turn = w.command("drive", (0.0, 0.0))
    v, spin = w.velocity("Cart")
    w.push("Cart", 8 * (w.way("Cart", (go, 0, 0)) - v), torque=(0, 0, 0.6 * (turn - spin[2])))
    w.gap = float(((w.at("Cart") - w.at("walker"))[:2] ** 2).sum() ** 0.5)
    w.log("gap", w.gap)
    w.check("keeps off", not w.touching("Cart", "walker"))

def finish(w):
    far = w.eye.distances()
    w.check("is close behind", 0.3 < w.gap < 1.2, f"{w.gap:.2f} m")
    w.check("faces it", w.seen() is not None, "in the picture at the end")
    w.check("the gate has opened", w.way("gate/Boom", (1, 0, 0))[2] > 0.5, f"{w.way('gate/Boom', (1, 0, 0))}")
    names = {w.eye.names[i] for i in set(w.eye.things().flatten().tolist()) if i >= 0}
    return {"sees": sorted(map(str, names)), "depth": [float(far.min()), float(far.max())], "gap": w.gap}

def start(w):
    def seen():
        p = w.eye()
        red = (p[:, :, 0] > 90) & (p[:, :, 1] < 70)
        return float(red.nonzero()[1].mean()) if red.any() else None
    w.seen = seen
''',
    "worlds/street/scenery.py": '''import numpy as np
def box(x, y, z, dx, dy, dz):
    v = np.array([[x + i * dx, y + j * dy, z + k * dz] for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                  [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return {"v": v, "f": f}
def figure():
    red = (0.9, 0.05, 0.05)
    return [dict(box(-.1, -.2, .8, .2, .4, .6), colour=red), dict(box(-.1, -.2, 0, .2, .15, .8), colour=red),
            dict(box(-.1, .05, 0, .2, .15, .8), colour=red), dict(box(-.1, -.1, 1.4, .2, .2, .25), colour=red)]
def tree():
    return [dict(box(-.1, -.1, 0, .2, .2, 1.5), colour=(.4, .25, .1)), dict(box(-.6, -.6, 1.5, 1.2, 1.2, 1.2), colour=(.1, .5, .1))]
''',
    "controllers/chase.py": '''import numpy as np
RATE_HZ = 20
def setup(io):
    return {"aim": 0.0}
def step(t, sensors, s):
    p = sensors["eye"]
    if p is None:
        return {"drive": [0, 0]}
    red = (p[:, :, 0] > 90) & (p[:, :, 1] < 70)
    log("red", float(red.mean()))
    if not red.any():
        return {"drive": [0, 1.0 if s["aim"] > 0 else -1.0]}
    ys, xs = red.nonzero()
    s["aim"] = -(xs.mean() / p.shape[1] - 0.5) * 2
    wide = red.any(axis=0).mean()
    return {"drive": [max(-0.5, min(1.0, 6 * (0.35 - wide))), 2.5 * s["aim"]]}
''',
    "controllers/gate.js": '''let text = "";
console.log("gate starts");
process.stdin.on("data", d => {
  text += d;
  let n;
  while ((n = text.indexOf("\\n")) >= 0) {
    const row = JSON.parse(text.slice(0, n)); text = text.slice(n + 1);
    if (row.setup) console.log(JSON.stringify({ log: [] }));
    else console.log(JSON.stringify({ commands: { m: { torque: row.sensors.near ? -3.0 : 0 } } }));
  }
});
''',
    "things/crate.obj": '''mtllib crate.mtl
v 0 0 0
v 0.4 0 0
v 0.4 0.4 0
v 0 0.4 0
v 0 0 0.4
v 0.4 0 0.4
v 0.4 0.4 0.4
v 0 0.4 0.4
usemtl wood
f 4 3 2 1
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
''',
    "things/crate.mtl": "newmtl wood\nKd 0.6 0.4 0.2\n",
    "worlds/warm.py": '''DESIGN = "parts/cart.py"
MOTION = {"duration_s": 2, "dt_s": 0.001, "base": "table",
          "world": {"values": {"charge": "=battery"}, "limits": {"drive_s": 30}}}
COUPLED = {"step_s": 0.05, "states": {"battery": {"start": 1.0, "rate": "=-0.2*world.power", "min": 0}},
           "limits": [{"of": "=battery", "min": 0.5}]}
def build(w):
    w.grip("Cart", "table", 0.01)
    w.go = w.input("go", rest=1.0, low=0, high=1, keys={"w": 1})
    w.eye = w.camera("lookout", at_mm=(-500, -500, 400), forward=(1, 1, -0.5), width=64, height=48)
def step(w):
    w.power = w.go() * w.value("charge", 1.0)
    w.log("power", w.power)
    w.push("Cart", (4 * w.power, 0, 0))
    if round(w.t / w.dt) % 50 == 0:
        w.eye()
def finish(w):
    w.check("it ran down", 0.5 < w.value("charge", 1.0) < 0.9, f"{w.value('charge', 1.0):.3f}")
''',
    "worlds/asks.py": '''DESIGN = "parts/gate.py"
MOTION = {"duration_s": 0.3, "dt_s": 0.0005, "base": "fixed", "drive": {"lift": "hold"}}
def build(w):
    w.mass = w.ask("mass")["total_mass_g"]
    try:
        w.ask("mass", nonsense=1)
    except ValueError as exc:
        w.note(f"refused: {exc}")
def finish(w):
    w.check("knows its mass", w.mass > 1000, f"{w.mass:.0f} g")
    return w.mass
''',
    "worlds/yard.js": '''const fs = require("fs");
let rest = "";
function line() {                       // one line of stdin, waited for
  const b = Buffer.alloc(65536);
  while (!rest.includes("\\n")) {
    let n = 0;
    try { n = fs.readSync(0, b, 0, b.length); } catch (e) { if (e.code === "EAGAIN") continue; throw e; }
    if (!n) process.exit(0);
    rest += b.toString("utf8", 0, n);
  }
  const at = rest.indexOf("\\n"), one = rest.slice(0, at); rest = rest.slice(at + 1);
  return JSON.parse(one);
}
const say = x => fs.writeSync(1, JSON.stringify(x) + "\\n");
function w(name, args, kw) { say({ do: name, args: args || [], with: kw || {} }); const g = line(); if (g.error) throw Error(g.error); return g.got; }
const hello = line().hello;
console.log("made for", hello.parts.join());
say({ hooks: ["build", "step", "finish"] });
let pushed = 0;
for (;;) {
  const ask = line();
  if (ask.hook === "build") {
    w("grip", ["Cart", "table", 0.0]);
    w("sensor", ["height", { call: "height" }], { unit: "m" });
    say({ get: "gravity" }); pushed = line().got[2] < -9 ? 1 : 0;
    say({ done: null });
  } else if (ask.hook === "step") { w("push", ["Cart", [hello.args.force * pushed, 0, 0]]); say({ done: null }); }
  else if (ask.call === "height") say({ done: w("at", ["Cart"])[2] });
  else { const at = w("at", ["Cart"]); w("check", ["went", at[0] > 0.1, "x " + at[0]]); say({ done: { x: at[0] } }); }
}
''',
    "scripts/any.js": '''const rl = require("readline").createInterface({ input: process.stdin });
let n = 0;
rl.on("line", text => {
  const got = JSON.parse(text);
  if (!n++) { console.log("hello from elsewhere"); console.log(JSON.stringify({ call: "query", query: "mass", args: {}, values: { long: 100 } })); return; }
  const m = got.answer.total_mass_g;
  console.log(JSON.stringify({ log: ["mass", m] }));
  console.log(JSON.stringify({ check: { name: "half as long is half as heavy", ok: m > 1900 && m < 2000, says: m + " g" } }));
  console.log(JSON.stringify({ done: { m } }));
  rl.close();
});
''',
}
for name, text in FILES.items():
    (PROJECT / name).write_text(text)
S = athena_mcp.AthenaServer(session_id="world-open")


def call(tool, **args):
    blocks, bad = S.call_tool(tool, args)
    text = "\n".join(b.get("text", "") for b in blocks)
    return text, bad


def ran(design, **args):
    """The whole answer as data: what the kernel gave, not the text made of it."""
    import llm
    kept, was = {}, llm.measure

    def measure(query, *a, **kw):
        got = was(query, *a, **kw)
        kept[query] = got
        return got
    llm.measure = measure
    began = time.monotonic()
    try:
        text, bad = call("run_code", design=design, **args)
    finally:
        llm.measure = was
    print(f"   ({time.monotonic() - began:.1f} s)")
    return text, bad, kept


for part in ("cart", "gate"):
    text, bad = call("build", design=f"parts/{part}.py")
    check(f"{part} builds", not bad, text[:400])

section("A camera, things, two designs, each with its own controller")
gate = ({"command": [NODE, "controllers/gate.js"], "rate_hz": 20} if NODE else {"file": "controllers/gate.py"})
if not NODE:
    (PROJECT / "controllers/gate.py").write_text(
        "RATE_HZ = 20\ndef setup(io):\n    return {}\ndef step(t, sensors, s):\n"
        "    return {'m': {'torque': -3.0 if sensors['near'] else 0}}\n")
gate["actuators"] = {"m": {"kind": "torque", "joint": "lift", "max": {"value": 3.0, "source": "brief"}}}
world = {"file": "worlds/street/world.py",
         "designs": {"gate": {"design": "parts/gate.py", "at_mm": [1500, 700, 0], "yaw_deg": 90,
                              "motion": {"base": "fixed", "controller": gate}}}}
text, bad, kept = ran("parts/cart.py", query="motion", args={"world": world, "time_limit_s": 120})
got = kept.get("motion") or {}
inside = got.get("world") or {}
verdicts = {c["name"]: c["verdict"] for c in inside.get("checks", [])}
check("the cart follows by its camera alone, and the gate opens by its own motor",
      len(verdicts) == 4 and set(verdicts.values()) == {"PASS"}, text[:2500])
seen = (inside.get("results") or {}).get("sees") or []
check("the camera tells what it sees by name", "walker" in seen, seen)
check("the other design is said, with its joint", inside.get("designs") == ["gate"]
      and any(j["joint"] == "gate/lift" for j in got["joints"]), [j["joint"] for j in got.get("joints", [])])
check("its controller is its own", "gate" in (got.get("controller") or {}).get("others", {}), str(got.get("controller"))[:400])
check("what drew the pictures is said", inside["cameras"]["eye"]["pictures"] > 50, inside.get("cameras"))
view = json.loads(Path(got["series_path"]).read_text())["world"]
check("what it saw is kept for the page", len(view["films"]["eye"]["pictures"]) > 20
      and view["films"]["eye"]["pictures"][0].startswith("data:image"), list(view.get("films", {})))
drawn = {t["name"] for t in view["things"]}
check("the page is given the other design and the things", {"gate/Bar", "gate/Post", "walker"} <= {d.split("|")[0] for d in drawn} | drawn,
      sorted(drawn))
check("and where the other design's parts went", "gate/Boom" in view["frames"]["parts"], list(view["frames"]["parts"]))

section("With the other simulations")
text, bad, kept = ran("parts/cart.py", query="coupled", args={"world": "worlds/warm.py"})
got = kept.get("coupled") or {}
check("the state follows the world and the world the state", got.get("measured")
      and got["motion"]["world"]["checks"][0]["verdict"] == "PASS", text[:1500])
end = got["signals"]["battery"]["end"]
check("as arithmetic has it: exp(-0.2 t)", abs(end - 2.718281828 ** -0.4) < 0.004, end)
check("its limit is judged", got["limits"][0]["ok"] is True, got["limits"])
text, bad, kept = ran("parts/gate.py", query="motion", args={
    "world": "worlds/asks.py", "load_case": {"joint": "lift", "body": "Bar", "faces": 'faces(at="min x")', "fixed": 'faces(at="max x")'}})
got = kept.get("motion") or {}
check("a world asks the kernel", got["world"]["checks"][0]["verdict"] == "PASS"
      and any("refused" in n for n in got["world"]["notes"]), text[:1200])
case = got["load_cases"][0]
print("   load case:", str(case)[:600])
stress = case.get("stress_args") or case.get("args") or {}
text, bad = call("simulate", design="parts/gate.py", query="stress", args={
    **stress, "E_gpa": 70, "poisson": 0.33, "yield_mpa": 200, "source": "brief"})
check("its worst instant is a stress case", not bad and ("MPa" in text or "gmsh" in text or "ccx" in text), text[:900])

if NODE:
    section("In another language")
    yard = {"command": [NODE, "worlds/yard.js"], "args": {"force": 2.0}}
    text, bad, kept = ran("parts/cart.py", query="motion", args={"duration_s": 1, "dt_s": 0.002, "base": "table", "world": yard})
    got = kept.get("motion") or {}
    x = ((got.get("world") or {}).get("results") or {}).get("x")
    # 2 N on 3.888 kg of aluminum for a second
    check("a world is written in it", x is not None and abs(x - 0.5 * 2 / 3.888) < 0.01, (x, text[:1200]))
    check("its sensor is read", "height" in got["world"]["sensors"] and "made for Cart" in (got["world"].get("printed") or ""),
          str(got.get("world"))[:600])
    text, bad = call("accept", design="parts/cart.py", items=[
        {"id": "any", "says": "half as long is half as heavy", "kind": "run", "query": "run_code", "command": [NODE, "scripts/any.js"]}])
    text, bad = call("check", design="parts/cart.py")
    check("and a script, as a requirement", "- PASS any" in text, text[:900])

section("A person in it")
import design_page  # noqa: E402

page = design_page.Designs(PROJECT)
try:
    page.run("parts/cart.py")
    check("the page offers a world that is a folder", "worlds/street/world.py" in page.status("parts/cart.py")["worlds"],
          page.status("parts/cart.py")["worlds"])
    for world, want in (("worlds/warm.py", 1.0), ("worlds/street/world.py", 0.6)):
        got = page.drive("parts/cart.py", {"do": "start", "world": world})
        check(f"{world} starts", got["ok"], got)
        n, frame, pictures, told, until = 0, None, 0, None, time.monotonic() + 60
        while time.monotonic() < until and (frame is None or frame["t"] < want):
            got = page.drive("parts/cart.py", {"do": "go", "inputs": {"go": 1}, "after": n, "told": told is not None})
            n, told = got.get("n", n), got.get("told") or told
            if got.get("frame"):
                frame = got["frame"]
                pictures += bool(frame.get("pictures"))
            if got.get("done"):
                break
        done = page.drive("parts/cart.py", {"do": "stop"})["done"]
        check("it runs as they watch, with what its camera sees", frame and frame["t"] >= want and pictures > 3,
              (frame and frame["t"], pictures, done))
        check("and comes to something", done and not done.get("error") and done.get("kept"), done)
finally:
    page.close()
S.close()

raise SystemExit(report(min_checks=20))
