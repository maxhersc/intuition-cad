"""A project's own world around a design, in the dynamics engine (`kernel/athena_kernel/dyn_world.py`,
docs/sim/world.md), and a person driving in it (`world_drive.py`).

No kernel: the design is an export written here by hand, as in `test_dyn_engine`, and each world a
file written here. What is expected is worked from the numbers stated:

    block    1 kg, a 100 mm cube standing on the table, its centre 50 mm up. Pushed level by F
             with no friction for t seconds it has gone F t^2 / 2 m; with grip mu and F below
             mu g m it stays, above it it goes (F / m - mu g) t^2 / 2
    clock    a sensor that reads the time: taken every 10 ms and 50 ms late, the controller
             reads a time 50 to 60 ms ago, never now
    wall     a red box whose face is 0.5 m ahead: a ray says 0.5 m and red

SKIPS when mujoco is not installed.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

try:
    import mujoco
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

import importlib.util  # noqa: E402

ENGINE = Path(ROOT) / "kernel" / "athena_kernel" / "dyn_engine.py"
_spec = importlib.util.spec_from_file_location("athena_dyn_engine", ENGINE)
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

import world_drive  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-dyn-world-")).resolve()
(TMP / "worlds").mkdir()
os.chdir(TMP)
G = 9.80665
H = 50.0
CORNERS = [[x, y, z] for x in (-H, H) for y in (-H, H) for z in (0, 2 * H)]
TRIANGLES = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
             [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]


def mesh(name, move=(0, 0, 0)):
    path = TMP / "export" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"v": [c + d for p in CORNERS for c, d in zip(p, move)],
                                "f": [i for t in TRIANGLES for i in t]}))
    return str(path)


I0 = 1000 * (2 * H) ** 2 / 6
BLOCK = {"folder": str(TMP / "export"), "loose": [], "links": [], "joints": [],
         "bodies": {"B": {"mesh": None, "volume_mm3": 1e6}},
         "parts": [{"name": "Block", "bodies": ["B"], "mass_g": 1000.0, "com_mm": [0, 0, H],
                    "inertia_g_mm2": [[I0, 0, 0], [0, I0, 0], [0, 0, I0]], "base": True, "on_table": True}]}


def request(text, name, duration=0.5, controller=None, **world):
    path = TMP / "worlds" / f"{name}.py"
    path.write_text(text)
    run = {"dt_s": 0.001, "duration_s": duration, "collisions": True, "base": "auto",
           "world": {"file": f"worlds/{name}.py", "path": str(path), **world}}
    if controller:
        at = TMP / f"{name}_controller.py"
        at.write_text(controller)
        run["controller"] = {"path": str(at), "file": at.name, "seed": 0, "sensors": {}, "actuators": {}}
    return {"export": BLOCK, "run": run}


def go(text, name="w", **kw):
    return E.run_request(request(text, name, **kw))


def went(got):
    """How far the block's origin went along x by the last picture kept, mm, and when that was, s."""
    f = got["series"]["world"]["frames"]
    return f["parts"]["Block"][-1][0] - f["parts"]["Block"][0][0], f["t_s"][-1]


def far(got, want, tol=0.01):
    """Whether it went as far as *want*(t) m by then."""
    mm, t = went(got)
    return t > 0.45 and abs(mm - 1e3 * want(t)) <= tol * 1e3 * want(t)


def verdicts(got):
    return {c["name"]: c["verdict"] for c in got["world"]["checks"]}


SLIPPERY = 'def build(w):\n    w.grip("Block", "table", w.arg("mu", 0.0), roll=0)\n'
PUSH = SLIPPERY + 'def step(w):\n    w.push("Block", (w.arg("force", 2.0), 0, 0), point_mm=(0, 0, 50))\n'

# the harness's own mesh format, read back from the engine
fmt = E._read_mesh
BLOCK["bodies"]["B"]["mesh"] = mesh("B")
v, f = fmt(BLOCK["bodies"]["B"]["mesh"])
check("the block's mesh is read as written", len(v) == 24 and len(f) == 36, (len(v), len(f)))

section("The surroundings act on the design")
got = go(PUSH)
check("2 N on 1 kg with no grip for 0.5 s takes it F t^2 / 2", far(got, lambda t: t * t), went(got))
got = go(PUSH, args={"mu": 0.5})
check("under mu m g it does not go", abs(went(got)[0]) < 1, went(got))
got = go(PUSH, args={"mu": 0.5, "force": 8.0})
check("over it, it goes by what is left", far(got, lambda t: (8 - 0.5 * G) * t * t / 2, 0.02), went(got))
check("the args used are in the answer", got["world"]["args"] == {"mu": 0.5, "force": 8.0}, got["world"]["args"])
check("the work the world does closes the energy balance", abs(got["energy"]["drift_fraction"]) < 0.01, got["energy"])
got = go(PUSH, args={"mew": 0.5})
check("an arg the file never read is named", got["world"]["args_never_read"] == ["mew"], got["world"])

got = go('''import mujoco
def build(w):
    w.place((1000, 200, 0), yaw_deg=90)
    b = w.spec.worldbody.add_body(name="ball", pos=[0, 0, 0.5])
    b.add_freejoint()
    b.add_geom(type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[0.02, 0, 0], density=1000)
def start(w):
    w.check("placed", abs(w.at("Block", (100, 0, 0)) - [1.0, 0.3, 0]).max() < 1e-3, str(w.at("Block", (100, 0, 0))))
def step(w):
    if round(w.t, 6) == 0.2:
        w.check("falls", abs(w.at("ball")[2] - (0.5 - 9.80665 * 0.04 / 2)) < 2e-3, str(w.at("ball")))
        w.check("speed", abs(w.velocity("ball")[0][2] + 9.80665 * 0.2) < 0.02)
''')
check("a design is placed and turned, and a body the world adds has its mass and falls",
      verdicts(got) == {"placed": "PASS", "falls": "PASS", "speed": "PASS"}, got["world"]["checks"])
ball = list(got["series"]["world"]["frames"]["things"].values())
check("what moves is kept to be watched, from where it was put", len(ball) == 1 and ball[0][0][2] == 500
      and ball[0][-1][2] < 50, ball and (ball[0][0], ball[0][-1]))

section("Sensing")
CLOCK = '''def build(w):
    w.sensor("clock", lambda: w.t, rate_hz=100, delay_s=0.05, unit="s", about="a slow clock")
    w.sensor("noisy", lambda: 1 + 0.1 * w.rng.standard_normal(), rate_hz=200)
def step(w):
    w.log("lamp", w.command("lamp", 0))
'''
READS = '''RATE_HZ = 200
def step(t, sensors, state):
    log("names", len(sensors))
    log("late", t - sensors["clock"])
    return {"lamp": 7, "nobody": 1}
'''
got = go(CLOCK, controller=READS)
logs = got["series"]["controller"]["logs"] if "logs" in got["series"].get("controller", {}) else got["series"]["controller"]
late = [x[1] if isinstance(x, list) else x for x in logs["late"]["value"] if x is not None] \
    if isinstance(logs["late"], dict) else [x[1] for x in logs["late"]]
late = late[14:]
check("a reading arrives as late as stated and no fresher", late and 0.05 - 1e-6 <= min(late) and max(late) <= 0.0601,
      (min(late), max(late)))
names = logs["names"]
check("the controller is sent the world's sensors and nothing else", "2" in str(names) and "3" not in str(
    [x[1] if isinstance(x, list) else x for x in (names["value"] if isinstance(names, dict) else names)]), str(names)[:200])
check("a command that is no actuator's reaches the world", got["world"] and got["series"]["world"]["logs"]["lamp"][-1][1] == 7)
check("one nobody reads is named", got["world"]["commands_never_read"] == ["nobody"], got["world"])
row = got["world"]["sensors"]["clock"]
check("the answer says what the sensor was", (row["rate_hz"], row["delay_s"], row["stands_for"]) == (100, 0.05, "a slow clock"), row)
again, other = go(CLOCK, controller=READS), go(CLOCK, controller=READS, seed=5)
noise = [g["series"]["world"]["sensors"]["noisy"] for g in (got, again, other)]
check("the same seed gives the same noise, another another", noise[0] == noise[1] != noise[2])

got = go('''import mujoco
def build(w):
    w.spec.worldbody.add_geom(name="wall", type=mujoco.mjtGeom.mjGEOM_BOX, pos=[0.6, 0, 0.5], size=[0.1, 1, 0.5], rgba=[1, 0, 0, 1])
def start(w):
    hit = w.ray((0, 0, 0.05), (2, 0, 0))
    w.check("ray", hit.name == "wall" and abs(hit.distance - 0.5) < 1e-6 and list(hit.colour) == [1, 0, 0]
            and abs(hit.normal[0] + 1) < 1e-6, repr(hit))
    w.check("reach", w.ray((0, 0, 0.05), (2, 0, 0), reach=0.4) is None)
    w.check("itself", w.ray((-0.5, 0, 0.05), (1, 0, 0), design=True).name != "wall")
    colour, far = w.look((0, 0, 0.5), (1, 0, 0), fov_deg=40, width=9, height=7)
    w.check("look", colour.shape == (7, 9, 3) and abs(far[3, 4] - 0.5) < 1e-6 and colour[3, 4, 0] == 1)
''', duration=0.01)
check("a ray and a picture see what is there, through the design unless asked",
      set(verdicts(got).values()) == {"PASS"} and len(verdicts(got)) == 4, got["world"]["checks"])

section("Inputs: a script, the call's, a drive made again")
STICK = SLIPPERY + '''    w.stick = w.input("stick", keys={"w": 1}, script=[[0, 0], [0.1, 1]])
def step(w):
    w.push("Block", (2 * w.stick(), 0, 0), point_mm=(0, 0, 50))
    w.log("x", w.at("Block")[0])
'''
got = go(STICK)
check("with nothing given its script moves it", far(got, lambda t: (t - 0.1) ** 2), went(got))
got = go(STICK, inputs={"stick": [[0, 1], [0.1, 0]], "rudder": 1})
check("the call's inputs beat the script", far(got, lambda t: 0.01 + 0.2 * (t - 0.1)), went(got))
check("an input the world has not is named", any("rudder" in n for n in got["world"]["notes"]), got["world"]["notes"])
got = go(STICK, inputs={"stick": 50})
check("an input stays within its ends", far(got, lambda t: t * t), went(got))



def engine(at):
    """What the kernel does with a run that a person drives."""
    (TMP / "driven").mkdir(exist_ok=True)
    req, ans = TMP / "driven" / "req", TMP / "driven" / "ans"
    req.write_text(json.dumps(request(STICK, "driven", duration=60, live=at)))
    return {"summary": subprocess.run([sys.executable, "-I", str(ENGINE), str(req), str(ans)],
                                      capture_output=True, text=True, cwd=TMP / "driven").stderr[-400:]}


kept = TMP / "kept" / "block.drive.json"
drive = world_drive.Drive(engine, "worlds/driven.py", "parts/block.py", kept)
seen, n, until = [], 0, time.monotonic() + 30
while time.monotonic() < until and (not seen or seen[-1]["t"] < 0.8):
    t = seen[-1]["t"] if seen else 0
    got = drive.go({"stick": 0.6 if 0.2 < t < 0.5 else 0}, n, 0.2)
    n = got["n"]
    if got["frame"]:
        seen.append(got["frame"])
    if got["done"]:
        break
done = drive.stop()
check("a person's input moves it while they watch", seen and seen[-1]["parts"]["Block"][0] > 20, seen[-1:] or done)
check("the page is told what to draw and what to press", drive.told["inputs"][0]["keys"] == {"w": 1}
      and any(x["name"] == "table" for x in drive.told["things"]), str(drive.told)[:300])
check("the drive is kept", kept.is_file() and done["kept"] == kept.name, done)
saved = json.loads(kept.read_text())
again = go(STICK, "driven", duration=saved["seconds"], inputs=saved["inputs"])
x = {round(t, 4): v for t, v in again["series"]["world"]["logs"]["x"]}
gaps = [abs(f["parts"]["Block"][0] - 1e3 * x[f["t"]]) for f in seen if f["t"] in x]
check("made again from its inputs it is the same run, at every instant the person saw",
      len(gaps) > 20 and len(gaps) >= len(seen) - 1 and max(gaps) < 2e-3, (len(gaps), max(gaps)))

section("What it came to, and what went wrong")
got = go('''def step(w):
    w.check("once", w.t < 0.1, f"at {w.t:.2f}")
    w.check("dips", not 0.1 < w.t < 0.12)
    w.check("unsure", None, "could not be told")
    if w.t > 0.2: w.stop("seen enough")
def finish(w):
    w.check("holds", True)
    return {"t": w.t}
''')
check("a check that failed once stays failed, one not told is NOT MEASURED, the rest pass",
      verdicts(got) == {"once": "FAIL", "dips": "FAIL", "unsure": "NOT MEASURED", "holds": "PASS"},
      got["world"]["checks"])
check("and keeps the first time it was",
      next(c["t_s"] for c in got["world"]["checks"] if c["name"] == "dips") < 0.105, got["world"]["checks"])
check("the world ends the run as its outcome", got["world"]["ended"]["why"] == "seen enough"
      and got["duration_s"] < 0.25 and not got.get("cut_short"), got["world"]["ended"])
got = go('def step(w):\n    w.check("holds", True)\n    if w.t > 0.1:\n        x = 1 / 0\n')
err = got["world"]["error"]
check("an error says its line, where and when", err["line"] == 4 and err["stage"] == "step()" and "ZeroDivision" in err["error"]
      and 0.1 < err["t_s"] < 0.12, err)
check("and what held until then is NOT MEASURED, never passed", verdicts(got) == {"holds": "NOT MEASURED"}, got["world"]["checks"])


def process(text, name, **kw):
    req, ans = TMP / f"{name}.req", TMP / f"{name}.ans"
    req.write_text(json.dumps(request(text, name, **kw)))
    subprocess.run([sys.executable, "-I", str(ENGINE), str(req), str(ans)], cwd=TMP, timeout=60, capture_output=True,
                   stdin=subprocess.DEVNULL)
    return json.loads(ans.read_text())


got = process("def build(w):\n    w.body('Wheel')\n", "typo")
check("a part that is not there is named with those that are", "Wheel" in got["error"] and "Block" in got["error"]
      and got["world_error"]["line"] == 2, got)
got = process("def step(w):\n    while True:\n        pass\n", "hangs", limits={"call_s": 1})
check("a call that never returns is stopped, with its line", "did not return" in got["error"]
      and got["world_error"]["line"] in (2, 3), got)
got = process("def build(w)\n    pass\n", "broken")
check("a file that does not parse says its line", got["world_error"]["line"] == 1, got)

section("A skin, and what acts on it")
shutil.copy(Path(ROOT) / "world_example.py", TMP / "worlds" / "example.py")
got = go('''import numpy as np
def start(w):
    for name, s in (("exact", w.surface("Block")), ("hull", w.surface("Block", exact=False)), ("cut", w.surface("Block", 0.02))):
        out = ((s.points - [0, 0, .05]) * s.normals).sum(1)
        w.check(name, abs(s.areas.sum() - .06) < 1e-7 and np.allclose(out, .05, atol=1e-4), f"{s.areas.sum()} {out.min()}")
    w.check("finer", len(s.areas) > 100)
    import mujoco
    w.data.qvel[:] = [1, 0, 0, 0, 0, 2]; mujoco.mj_forward(w.model, w.data)
    s = w.surface("Block", 0.02)
    w.check("moves", np.allclose(s.velocities, [1, 0, 0] + np.cross([0, 0, 2], s.points - [0, 0, .05]), atol=1e-3))
    w.data.qvel[:] = 0
''')
check("a part's skin has its area, outward normals and the speed of each place, exact or as it collides",
      verdicts(got) == dict.fromkeys(["exact", "hull", "cut", "finer", "moves"], "PASS"), got["world"]["checks"])
got = go(SLIPPERY + '''import numpy as np
from example import blow
def step(w):
    w.log("n", blow(w, "Block", np.array([10.0, 0, 0])))
''')
n = 0.5 * 1.2 * 1.2 * 100 * 0.01
check("a wind written with them pushes 1/2 rho C v^2 A", abs(got["series"]["world"]["logs"]["n"][0][1] / n - 1) < 1e-6
      and far(got, lambda t: 10 * t - math.log(1 + n / 10 * t) / (n / 100)), (got["series"]["world"]["logs"]["n"][0], n, went(got)))
got = go('''import numpy as np
def build(w):
    w.gravity = 0
    w.place((0, 0, 1000)); w.settle = False
def step(w):
    c = w.at("Block", (0, 0, 50))
    w.push("Block", np.array([[0, 1.0, 0], [0, -1.0, 0], [0, 2.0, 0]]), at=np.array([c + [.05, 0, 0], c - [.05, 0, 0], c]))
def finish(w):
    v, spin = w.velocity("Block", (0, 0, 50))
    w.check("turns", np.allclose(spin, [0, 0, w.t * .1 / (.1 ** 2 / 6)], atol=.02 * spin[2]) and np.allclose(v, [0, 2 * w.t, 0], atol=1e-4), f"{v} {spin}")
''', duration=0.05)
check("many forces at once turn it about its centre of mass", verdicts(got) == {"turns": "PASS"}, got["world"]["checks"])
LEE = SLIPPERY.replace("def build(w):", "def build(w):\n    w.spec.worldbody.add_geom(type=6, size=[.01, %s, .3], "
                       "pos=[-.3, 0, .3])") + '''import numpy as np
from example import blow
def step(w):
    w.log("n", blow(w, "Block", np.array([10.0, 0, 0])))
'''
half = go(LEE.replace("%s", ".3").replace("pos=[-.3, 0, .3]", "pos=[-.3, .3, .3]"))["series"]["world"]["logs"]["n"][0][1]
whole = go(LEE.replace("%s", ".3"))["series"]["world"]["logs"]["n"][0][1]
check("and is kept off by what stands before it: all of it, or half", whole == 0 and abs(half / n - 0.5) < 0.1, (half, whole))
got = go('''from example import float_in
def build(w):
    t = w.spec.geom("table"); t.contype = t.conaffinity = 0
def step(w):
    float_in(w, "Block", 0.5, density=2000.0, drag=6.0)
def start(w):
    w.place((0, 0, 400))
def finish(w):
    w.check("afloat", abs(w.at("Block")[2] - 0.45) < 2e-3, str(w.at("Block")))
''', duration=4.0)
check("water written with them floats it by its weight, half under", verdicts(got) == {"afloat": "PASS"}, got["world"]["checks"])

section("Gravity, the ground, pictures and the sky")
got = go('''def build(w):
    w.gravity = 1.62
    w.place((0, 0, 2000)); w.settle = False
def step(w):
    if round(w.t, 6) == 0.3:
        w.check("slow", abs(w.at("Block")[2] - (2 - 1.62 * .09 / 2)) < 1e-3, str(w.at("Block")))
        w.gravity = (3.0, 0, 0)
def finish(w):
    w.check("sideways", abs(w.velocity("Block")[0][0] - 3 * (w.t - .3)) < 1e-3 and abs(w.velocity("Block")[0][2] + 1.62 * .3) < 1e-3)
''')
check("gravity is what the world says, and may change while it runs",
      verdicts(got) == {"slow": "PASS", "sideways": "PASS"} and got["world"]["gravity_mps2"]["end"] == [3.0, 0, 0]
      and abs(got["energy"]["drift_fraction"]) < 0.01, (got["world"]["checks"], got["energy"]))
text = (TMP / "worlds" / "example.py").read_text()
got = go(text + '''
was = finish
def finish(w):
    for x, y in ((1, 0), (-2, 1.5)):
        h = w.ray((x, y, 3), (0, 0, -1))
        w.check(f"ground {x}", h.name == "ground" and abs(h.point[2] - height(x, y)) < 2e-3, str(h))
    # the picture is laid six times across 12 m, its line down the middle of each: where x is even
    lit = [w.ray((x, 2.2, 3), (0, 0, -1)).brightness for x in (-4, -2, 2, 4)]
    dark = [w.ray((x, 2.2, 3), (0, 0, -1)).brightness for x in (-5, -3, 1, 5)]
    w.check("line", min(lit) > .9 and max(dark) < .7, f"{lit} {dark}")
    way = np.array([[.94, .2, .28], [0, 0, 1], [-1, .5, .3], [0, .3, 1]])
    seen = w.rays((0, 0, 50), way, design=True)["colour"]
    w.check("sky", np.allclose(seen, evening(way / np.linalg.norm(way, axis=1)[:, None]), atol=.05), str(seen))
    return was(w)
''', "toolbox", duration=1.0)
check("the worked file runs: hills, a picture on them, a sky, a gust",
      set(verdicts(got).values()) == {"PASS"} and len(verdicts(got)) == 5, got["world"]["checks"])
page = got["series"]["world"]
ground = next(t for t in page["things"] if t["name"] == "ground")
check("the page is given the ground with the picture's place at each corner, the picture and the sky",
      len(ground["papered"]["v"]) == 3 * 161 * 161 and len(ground["papered"]["uv"]) == 2 * 161 * 161
      and page["pictures"][ground["papered"]["picture"]].startswith("data:image") and page["sky"].startswith("data:image"))
still = go(text, "toolbox", args={"wind": 0, "gravity": 3.7}, duration=1.0)["world"]
check("its conditions are the call's", still["gravity_mps2"]["start"] == [0, 0, -3.7]
      and "wind_n" not in still["logs"] and still["args"]["wind"] == 0, still["args"])

section("Nothing is lost in silence")
every = '''def build(w):
    w.sensor("fast", lambda: round(w.t, 6), rate_hz=1000, every=True)
    w.sensor("lossy", lambda: w.t if w.rng.random() > .5 else w.nothing, rate_hz=1000)
    w.sensor("jitter", lambda: w.t, rate_hz=100, delay_s=lambda: .01 * w.rng.random())
    w.sensor("frame", lambda: [[w.t] * 20] * 20, rate_hz=50)
def step(w):
    w.log("big", [w.t] * 100); w.log("one", w.t); w.log("say", "text")
    print("x" * 50)
'''
CTL = "RATE_HZ = 100\ndef step(t, sensors, state):\n    log('n', len(sensors['fast']))\n    return {}\n"
got = go(every, controller=CTL, limits={"trace_numbers": 10000})
w, kept = got["world"], got["series"]["world"]
took = [v for _, v in kept["sensors"]["fast"]]
check("a sensor faster than its controller can give it every sample", [x for v in took for x in v]
      == [round(k / 1000, 6) for k in range(len([x for v in took for x in v]))] and len(took[5]) == 10, took[:3])
check("one that returns w.nothing loses that sample, and it is counted", 150 < w["sensors"]["lossy"]["never_delivered"] < 350
      and w["sensors"]["lossy"]["samples"] + w["sensors"]["lossy"]["never_delivered"] == 500, w["sensors"]["lossy"])
check("a delay may be a function", isinstance(w["sensors"]["jitter"]["delay_s"], list)
      and 0 <= w["sensors"]["jitter"]["delay_s"][0] < w["sensors"]["jitter"]["delay_s"][1] <= .01, w["sensors"]["jitter"])
check("a large reading is kept, and said to be in the series only", len(kept["sensors"]["frame"][0][1]) == 20
      and {"big", "frame"} <= set(got["table_samples"]["world"]["in_the_series_only"]), got["table_samples"]["world"].keys())
big = kept["logs"]["big"]
check("a trace past its room keeps one in so many over the whole run, with the last, and says so",
      w["thinned"]["big"] in (4, 8) and big[0][0] == 0 and big[-1][0] == .499 and len(big) * 100 <= 10200
      and any("big 1 in" in n for n in w["notes"]) and "one" not in w["thinned"], (w.get("thinned"), len(big)))
check("what was printed is whole in the series, and the answer says how much", len(kept["printed"]) >= 25000
      and str(len(kept["printed"])) in w["printed_in_all"] and len(w["printed"]) <= 4000)
check("a limit that was changed is in the answer", w["limits"] == {"trace_numbers": 10000}, w.get("limits"))
long = go("def step(w):\n    w.log('x', w.t)\n", limits={"frames_hz": 1000, "frames": 100000})
check("more pictures a second are kept when asked", len(long["series"]["world"]["frames"]["t_s"]) == 501)
got = go("def build(w):\n    w.spec.worldbody.add_geom(name='lamp', size=[.01, 0, 0], pos=[1, 0, 1], rgba=[1, 0, 0, 1])\n"
         "def step(w):\n    if w.t > .25:\n        w.model.geom('lamp').rgba[:] = [0, 1, 0, 1]\n"
         "def finish(w):\n    w.check('green', w.ray((0, 0, 1), (1, 0, 0)).colour[1] == 1)\n")
tints = got["series"]["world"]["frames"]["colours"]["lamp"]
check("a thing that changes colour is seen to, and does so on the page", verdicts(got) == {"green": "PASS"}
      and tints[0] == [1, 0, 0] and tints[-1] == [0, 1, 0]
      and len(tints) == len(got["series"]["world"]["frames"]["t_s"]), (tints[0], tints[-1], len(tints)))
(TMP / "data").mkdir()
(TMP / "data" / "gusts.txt").write_text("7")
got = process("def start(w):\n    assert open(w.file('data/gusts.txt')).read() == '7'\n    w.file('none.txt')\n", "files", project=str(TMP))
check("a file of the project is found, and one that is not there says where it was looked for",
      "none.txt" in got["error"] and "worlds" in got["error"] and got["world_error"]["line"] == 3, got)

section("With no world, and the collision pieces")
plain = E.simulate(BLOCK, {"dt_s": 0.001, "duration_s": 0.2, "collisions": True, "base": "auto"})
check("a run with no world says nothing of one", "world" not in plain and "world" not in plain["series"], sorted(plain))
moved = {"mesh": mesh("B2", (300, 20, 0)), "volume_mm3": 1e6}
E.collision_pieces("B", BLOCK["bodies"]["B"], BLOCK["folder"])
kept_hulls = len(list((TMP / "hulls").glob("*.json")))
pieces, _ = E.collision_pieces("B2", moved, BLOCK["folder"])
check("the same body at another place is worked out once and put where it is",
      len(list((TMP / "hulls").glob("*.json"))) == kept_hulls
      and abs(min(pieces[0][0::3]) - 250) < 1e-6 and abs(max(pieces[0][1::3]) - 70) < 1e-6, pieces[0][:6])
spec = E.spec_of({"export": BLOCK, "run": {"dt_s": 0.001, "duration_s": 1, "collisions": True, "base": "auto"}})
m = spec.compile()
check("a script gets the design as a MuJoCo model with its mass", math.isclose(m.body("Block").mass[0], 1.0, rel_tol=1e-6)
      and isinstance(spec, mujoco.MjSpec), m.body("Block").mass)

raise SystemExit(report(min_checks=54))
