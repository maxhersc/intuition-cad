"""Worlds and simulations unlike each other, so that the mechanism is held to being general
(docs/sim/world.md): nothing in it may assume a vehicle, a floor, a joint or even motion.

    flies     a body with no joints holds its height on a thrust of the world's own, from a noisy
              barometer through its controller
    floats    water is a force the world writes, and there is no floor: a 7.85 kg cube of steel in a
              liquid of 11,775 kg/m3 floats two thirds under
    picks     an arm fixed to the bench looks with a camera and points at the red thing, wherever
              the call put it
    heats     no motion at all: a script's own lumped heat balance, shown as colour and size
    together  a world inside `coupled`, with a state (a battery) the same clock drives

SKIPS when no kernel is installed.
"""
import json
import math
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-world-kinds-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
PROJECT = TMP / "project"
for d in ("parts", "worlds", "scripts", "controllers"):
    (PROJECT / d).mkdir(parents=True)
os.chdir(PROJECT)

from _harness import check, report, section  # noqa: E402

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed")
    raise SystemExit(0)

import athena_mcp  # noqa: E402

FILES = {
    "parts/cube.py": '''P = {"side": 100.0}
s = P["side"]
add_body("Cube", Part.makeBox(s, s, s, V(-s / 2, -s / 2, 0)), kind="made")
ops.set_material("steel", ["Cube"])
make_part("Block", ["Cube"])
''',
    "parts/pointer.py": '''P = {"reach": 120.0}
add_body("Stand", Part.makeCylinder(20, 50), kind="made")
add_body("Arm", Part.makeBox(P["reach"], 10, 6, V(0, -5, 50)), kind="made")
ops.set_material("aluminum", ["Stand", "Arm"])
make_part("Base", ["Stand"], grounded=True)
make_part("Pointer", ["Arm"])
joint("turn", moving="Pointer", fixed="Base", kind="revolute", axis="z", origin=(0, 0, 50), range=(-170, 170))
''',
    "worlds/hover.py": '''DESIGN = "parts/cube.py"
MOTION = {"duration_s": 8, "dt_s": 0.001, "base": "table", "controller": {"file": "controllers/hover.py"}}
def build(w):
    w.sensor("height", lambda: w.at("Block")[2] + 0.005 * w.rng.standard_normal(), rate_hz=50, delay_s=0.02,
             about="a barometer")
    w.thrust = 0.0
def step(w):
    w.thrust += (w.command("thrust", 0.0) - w.thrust) * w.dt / 0.05
    w.push("Block", w.way("Block", (0, 0, w.thrust)))
    w.worst = 0 if w.t < 5 else max(w.worst, abs(w.at("Block")[2] - 1))
def finish(w):
    w.check("holds 1 m", w.worst < 0.05, f"within {1000 * w.worst:.0f} mm after 5 s")
''',
    "controllers/hover.py": '''RATE_HZ = 100
def setup(io):
    return {"z": None, "v": 0.0, "sum": 0.0}
def step(t, sensors, s):
    z = sensors["height"]
    s["v"] += 0.1 * (((z - s["z"]) * RATE_HZ if s["z"] is not None else 0) - s["v"])
    s["z"] = z
    e = max(-0.3, min(0.3, 1 - z))
    s["sum"] += e / RATE_HZ if abs(e) < 0.2 else 0
    return {"thrust": max(0.0, 7.85 * (9.81 + 6 * e + 4 * s["sum"] - 4 * s["v"]))}
''',
    "worlds/float.py": '''DESIGN = "parts/cube.py"
MOTION = {"duration_s": 5, "dt_s": 0.001, "base": "table"}
def build(w):
    floor = w.spec.geom("table")
    floor.contype = floor.conaffinity = 0
    w.place((0, 0, 1000))
    w.settle = False
def step(w):
    deep = min(0.1, max(0.0, 1.0 - w.at("Block")[2]))
    w.push("Block", (0, 0, 11775 * 9.80665 * 0.01 * deep), point_mm=(0, 0, 100))
    w.push("Block", -60 * w.velocity("Block")[0])
def finish(w):
    return {"under_mm": 1000 * (1.0 - w.at("Block")[2])}
''',
    "worlds/bench.py": '''import math
import mujoco
DESIGN = "parts/pointer.py"
MOTION = {"duration_s": 2, "dt_s": 0.001, "base": "fixed", "controller": {"file": "controllers/look.py",
          "actuators": {"turn": {"kind": "torque", "joint": "turn"}},
          "sensors": {"angle": {"kind": "encoder", "joint": "turn"}, "rate": {"kind": "tachometer", "joint": "turn"}}}}
def build(w):
    w.at_deg = w.arg("at_deg", 60)
    for name, deg, colour in (("red", w.at_deg, [1, 0, 0, 1]), ("green", w.at_deg - 70, [0, 1, 0, 1])):
        a = math.radians(deg)
        w.spec.worldbody.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[0.03, 0, 0],
                                  pos=[0.4 * math.cos(a), 0.4 * math.sin(a), 0.1], rgba=colour)
    def camera():
        """Redness across a strip 64 pixels wide, seen from the arm."""
        colour, far = w.look(w.at("Pointer", (0, 0, 60)), w.way("Pointer", (1, 0, 0.1)), fov_deg=150, width=64, height=5)
        return (colour[:, :, 0] - colour[:, :, 1]).max(axis=0)
    w.sensor("strip", camera, rate_hz=30, delay_s=0.03, about="a 64 by 5 camera, flat colour, no lens or light")
def finish(w):
    x, y = w.way("Pointer", (1, 0, 0))[:2]
    off = math.degrees(math.atan2(y, x)) - w.at_deg
    w.check("points at the red one", abs(off) < 3, f"{off:.1f} degrees off")
''',
    "controllers/look.py": '''import math
RATE_HZ = 200
def setup(io):
    return {"want": 0.0}
def step(t, sensors, s):
    strip = sensors["strip"]
    if max(strip) > 0.5:
        seen = [i for i, v in enumerate(strip) if v > 0.5]
        middle = (sum(seen) / len(seen) + 0.5) / 32 - 1
        bearing = -math.degrees(math.atan(middle * math.tan(math.radians(75))))
        s["want"] += 0.02 * (sensors["angle"] + bearing - s["want"])
    return {"turn": {"torque": 0.004 * (s["want"] - sensors["angle"]) - 0.0006 * sensors["rate"]}}
''',
    "scripts/warm.py": '''import math
kg, c, h = design().parts["Block"]["mass_g"] / 1000, 490.0, 15.0
area, T, frames = 0.06, 20.0, []
for k in range(601):
    if k % 20 == 0:
        u = min(1, (T - 20) / 60)
        frames.append({"t": float(k), "colours": {"Cube": [u, 0.2, 1 - u]}, "scales": {"glow": 1 + u}, "values": {"deg C": T}})
    T += (args["watts"] - h * area * (T - 20)) / (kg * c)
show(frames, things=[{"name": "glow", "shape": "sphere", "size": [20], "at": [0, 0, 150, 1, 0, 0, 0]}],
     checks=[{"name": "stays under 60 C", "ok": T < 60, "says": f"{T:.1f} C"}], title="Warming")
result = T
''',
}
for name, text in FILES.items():
    (PROJECT / name).write_text(text)
agent = athena_mcp.AthenaServer()


def call(tool, design, **args):
    blocks, bad = agent.call_tool(tool, {"design": f"parts/{design}.py", **args})
    return "\n".join(b.get("text", "") for b in blocks), bad


def numbers(text):
    return json.JSONDecoder().raw_decode(text[text.index("Numbers: ") + 9:])[0] if "Numbers: " in text else {}


try:
    for design in ("cube", "pointer"):
        text, bad = call("build", design)
        check(f"{design} builds", not bad, text[:300])

    section("It flies")
    text, _ = call("run_code", "cube", query="motion", args={"world": "worlds/hover.py"})
    check("a body with no joints holds a height on its own sensor and a thrust the world models", "PASS holds 1 m" in text,
          text[:600])

    section("It floats, with no floor")
    text, _ = call("run_code", "cube", query="motion", args={"world": "worlds/float.py"})
    under = (numbers(text).get("world") or {}).get("results", {}).get("under_mm", 0)
    check("as deep as its weight says", abs(under - 200 / 3) < 0.5, (under, text[:600]))

    section("It looks")
    for deg in (60, -40):
        text, _ = call("run_code", "pointer", query="motion", args={"world": {"file": "worlds/bench.py", "args": {"at_deg": deg}}})
        check(f"an arm fixed to the bench finds the red thing at {deg} degrees with its camera",
              "PASS points at the red one" in text, text[:700])

    section("No motion at all")
    text, bad = call("run_code", "cube", file="scripts/warm.py", args={"watts": 200})
    want = 20 + 200 / 0.9 * (1 - math.exp(-0.9 * 600 / (7.85 * 490)))
    got = numbers(text).get("result")
    check("a script's own heat balance on the design's mass", got and abs(got - want) < 0.1, (got, want, text[:600]))
    own = json.loads((PROJECT / "build/page/parts__cube.sims/own.json").read_text())
    check("is played as colour and size", len(own["frames"]["colours"]["Cube"]) == 31
          and own["frames"]["scales"]["glow"][-1] > 1, str(own)[:300])

    section("Inside `coupled`")
    args = {"duration_s": 2, "step_s": 0.05, "motion": {"world": "worlds/float.py"},
            "states": {"charge": {"start": 1, "rate": "=-0.1"}}}
    text, bad = call("simulate", "cube", query="coupled", args=args)
    check("only the tool that runs code runs it", bad and "run_code" in text, text[:300])
    text, bad = call("run_code", "cube", query="coupled", args=args)
    got = numbers(text)
    check("it runs beside the rest on one clock", not bad and got.get("measured") is True
          and abs(got["signals"]["charge"]["end"] - 0.8) < 1e-6 if "charge" in got.get("signals", {}) else False, text[:900])
    check("and what the world came to is in the answer", "in worlds/float.py" in text, text[:900])
finally:
    agent.close()

raise SystemExit(report(min_checks=11))
