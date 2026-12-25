"""Searches written as `run_code` scripts, through the REAL MCP server and kernel
(docs/sim/script.md, "Searching"): the three examples of docs/sim/scripts against answers known
another way, and what a long search needs of the tool.

What has to stay true:

  * the lightest bar is the closed form's, whichever limit governs, and holds every limit;
  * the trade-offs of a heat sink are no worse than a grid of three times as many sizes by `vary`;
  * a cheap check that ranks and a costly one that decides end where solving every design does;
  * threads of a script are answered side by side, each with its own variant's answer;
  * a stop, an error or a cancel loses neither the log nor `result` as it stood, and leaves no
    kernel at work on what was given up;
  * scipy is there, a wrong field name says the right ones, and a design that does not build is an
    answer.

SKIPS when no kernel is installed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-search-"))
PROJECT = TMP / "project"
(PROJECT / "scripts").mkdir(parents=True)
(PROJECT / "parts").mkdir()
REQUESTS = TMP / "requests.jsonl"
for example in (ROOT / "docs" / "sim" / "scripts").glob("*.py"):
    shutil.copy(example, PROJECT / "scripts")

BAR = '''P = {"b": 12, "h": 20, "L": 200, "n": 0}
k = 0
for i in range(int(P["n"])):
    k += Part.makeBox(1, 1, 1 + i % 3).Volume
add_body("Bar", Part.makeBox(P["L"], P["b"], P["h"]))
ops.set_material("steel", ["Bar"])
'''
(PROJECT / "parts" / "bar.py").write_text(BAR, encoding="utf-8")
(PROJECT / "parts" / "low.py").write_text(
    BAR.replace("k = 0\n", 'if P["h"] > 28:\n    raise ValueError("too tall to make")\nk = 0\n'), encoding="utf-8")
(PROJECT / "parts" / "plate.py").write_text('''P = {"w": 40, "t": 5}
add_body("Plate", Part.makeBox(160, P["w"], P["t"]).cut(
    Part.makeCylinder(5, P["t"] + 2, V(80, P["w"] / 2, -1))))
ops.set_material("steel", ["Plate"])
''', encoding="utf-8")

FILES = {
    "every.py": '''
import itertools
from concurrent.futures import ThreadPoolExecutor
names = list(args["vary"])
def used(v):
    pull = [args["pull_n"], 0, 0]
    got = variant(dict(zip(names, v))).query("stress", body="Plate", fixed=["Plate:faces(at='min x')"],
        loads=[{"faces": ["Plate:faces(at='max x')"], "force_n": pull}], E_gpa=200, poisson=0.3,
        yield_mpa=250, source="brief: steel", mesh_mm=args["mesh_mm"], away_mm=20)
    return got["peak_away_from_constraints"]["von_mises_mpa"] / args["stress_mpa"]
designs = list(itertools.product(*args["vary"].values()))
with ThreadPoolExecutor(2) as pool:
    shares = list(pool.map(used, designs))
result = min([w * t, w, t] for (w, t), s in zip(designs, shares) if s <= 1)
''',
    "grid.py": '''
import json
import numpy as np
got = query("cooling", **args["cooling"], top=4000, vary={
    n: list(np.linspace(a, b, k)) for (n, (a, b)), k in zip(args["bounds"].items(), (15, 14, 19))})
rows = np.array([[r["mass_g"], r["base_c"]] for r in got["ranked"]])
def area(points, ref):
    total, y = 0.0, ref[1]
    for m, c in sorted(map(tuple, points)):
        if c < y:
            total, y = total + (ref[0] - m) * (y - c), c
    return total
found = json.loads(open(args["front"]).read().splitlines()[-1])[1]["goals"]
result = [len(rows), area(found, rows.max(axis=0)) / area(rows, rows.max(axis=0))]
''',
    "twist.py": '''
import numpy as np
from scipy.optimize import minimize
along, ideal = [0, 0.3, 0.55, 0.75, 0.9, 1], 0.5 ** 2 / np.pi / 8
def drag(twist):
    rows = [{"y_mm": 1000 * e, "x_le_mm": 0, "z_mm": 0, "chord_mm": 250, "twist_deg": float(t), "section": "flat"}
            for e, t in zip(along, [0, *twist])]
    return query("wing", surfaces=[{"name": "W", "stations": rows}], speed_m_s=20, cl=0.5,
                 friction=False)["CD_induced"] / ideal
result = [drag([0] * 5), minimize(drag, [0] * 5, method="COBYQA", bounds=[(-15, 5)] * 5,
                                  options={"initial_tr_radius": 2, "final_tr_radius": 0.02, "maxfev": 60}).fun]
''',
    "threads.py": '''
from concurrent.futures import ThreadPoolExecutor
def both(b):
    copy = variant(b=b)
    copy.query("coupled", duration_s=10, step_s=0.0002, check=False, max_steps=60000,
               states={"x": {"start": 1, "rate": "=-0.5*x"}})
    return copy.query("mass")["total_mass_g"], query("mass")["total_mass_g"]
with ThreadPoolExecutor(3) as pool:
    result = list(pool.map(both, [10, 20, 30, 40, 50, 60]))
''',
    "gaps.py": '''
from concurrent.futures import ThreadPoolExecutor
def gap(g):
    return variant(gap=g).query("clearance", a="One.Bar", b="Two.Bar")["gap_mm"]
with ThreadPoolExecutor(3) as pool:
    result = list(pool.map(gap, [1, 2, 3, 4, 5, 6]))
''',
    "stops.py": '''
import time
for i in range(10 ** 6):
    result = {"best": i, (1, 2): "a key that is no string"}
    log("point", [i, time_left() < 100, seed])
    if args == "breaks" and i == 3:
        query("mass")["mass"]
    if i == 5:
        variant(n=10 ** 8).query("mass") if args == "builds" else time.sleep(600)
''',
    "quick.py": 'result = variant(b=13).query("mass")["total_mass_g"]\n',
    "python.py": '''
import sys
try:
    import scipy
    result = [True, sys.version]
except ImportError:
    result = [False, sys.version]
''',
    "bare.py": 'result = [variant().query("cooling", **args)["measured"], query("cooling", **args)["measured"]]\n',
}
for name, text in FILES.items():
    (PROJECT / "scripts" / name).write_text(text, encoding="utf-8")


class Client:
    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF", "AI_CAD_DYN_PYTHON")}
        env.update(AI_CAD_REQUEST_LOG=str(REQUESTS), OMP_NUM_THREADS="1")
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve", "--workspace", str(TMP / "ws")],
            cwd=str(PROJECT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}})

    def say(self, message):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.proc.stdin.flush()

    def send(self, method, params=None):
        self.n += 1
        self.say({"id": self.n, "method": method, "params": params or {}})
        while True:
            got = json.loads(self.proc.stdout.readline())
            if got.get("id") == self.n:
                return got

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return bool(result.get("isError")), "".join(b.get("text", "") for b in result.get("content", []))

    def script(self, name, design="parts/bar.py", **more):
        """(the answer's numbers, its whole text)"""
        given = {"file": f"scripts/{name}", **({"design": design} if design else {}), **more}
        _, text = self.call("run_code", **given)
        numbers = text.split("\nNumbers: ", 1)
        return (json.JSONDecoder().raw_decode(numbers[1])[0] if len(numbers) > 1 else {}), text

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()


def lightest(load, sag, stress, slender, length=200, modulus=200e3, density=7.85e-3):
    """The least mass (g) of a cantilever b x h with h <= slender b: at the least weight the bar is
    as slender as it may be, and h is what the governing limit asks."""
    h = max((6 * load * length * slender / stress) ** (1 / 3),
            (4 * load * length ** 3 * slender / (modulus * sag)) ** 0.25)
    return h * h / slender * length * density


client = Client()
try:
    for part in ("bar", "low", "plate"):
        bad, text = client.call("build", design=f"parts/{part}.py")
        check(f"the {part} builds", not bad, text[:400])

    section("one goal under limits: the lightest bar against its closed form")
    ASKED = {"bounds": {"b": [2, 40], "h": [5, 60]}, "load_n": 200, "stress_mpa": 120, "slender": 8}
    for words, part, sag in (("stress governs", "bar", 1), ("deflection governs", "bar", 0.4),
                             ("most of the range does not build", "low", 1)):
        got, text = client.script("lightest.py", f"parts/{part}.py", time_limit_s=300, args={**ASKED, "sag_mm": sag})
        best, want = got.get("result") or {}, lightest(200, sag, 120, 8)
        check(f"{words}: within 0.5 % of the least mass, and no limit passed",
              best and want * 0.9999 < best["mass_g"] < want * 1.005
              and max(best["limits_used"].values()) <= 1 + 1e-6, (want, best, text[:600]))
        print(f"      {words}: {best.get('mass_g')} g against {want:.3f}, {best.get('measured_points')} points")
    check("...where designs that did not build were answers", "did not build" in text, text[:900])

    section("several goals: a heat sink against `vary`")
    SINK = {"bounds": {"fin_height_mm": [10, 60], "fin_mm": [0.6, 2], "gap_mm": [1, 8]}, "points": 1300,
            "cooling": {"shape": "fins", "heat_w": 100, "inlet_c": 25, "k_w_mk": 200, "length_mm": 100,
                        "width_mm": 80, "base_mm": 5, "density_g_cm3": 2.7, "source": "brief: aluminium",
                        "curve": {"points": [[0, 60], [50, 40], [100, 0]], "source": "brief: fan"}}}
    got, text = client.script("tradeoffs.py", design=None, args=SINK)
    front = got.get("log_file")
    check("a search of trade-offs ends with a set of them", front and len(got["result"]["trade_offs"]) == 12,
          text[:800])
    got, text = client.script("grid.py", design=None, args={**SINK, "front": front})
    size, share = got.get("result") or (0, 0)
    check("...covering at least what a grid of 3,990 sizes covers, to 0.5 %", size == 3990 and share > 0.995,
          (size, share, text[:600]))
    print(f"      area under the script's trade-offs over the grid's: {share:.4f}")

    section("a cheap check first, a costly one on the leaders")
    PLATE = {"vary": {"w": [30, 40, 50], "t": [3, 4, 5, 6]}, "pull_n": 6000, "stress_mpa": 120, "mesh_mm": 4}
    every, text = client.script("every.py", "parts/plate.py", args=PLATE, time_limit_s=600)
    got, said = client.script("cheap_then_costly.py", "parts/plate.py", args=PLATE, time_limit_s=600)
    best, want = (got.get("result") or {}), every.get("result") or [0, 0, 0]
    check("it ends at the design solving every one gives, with fewer costly checks",
          best and best["best_found"]["w"] * best["best_found"]["t"] == want[0] > 0
          and best["costly_checks"] < 12 and best["limit_used"] <= 1, (want, best, text[:500], said[:500]))
    print(f"      {best.get('costly_checks')} costly checks of 12: {best.get('best_found')}")

    section("wing twist for the least induced drag, against the elliptic load's CL^2 / (pi AR)")
    got, text = client.script("twist.py", design=None)
    plain, twisted = got.get("result") or (0, 0)
    check("a rectangular wing 3 % above it comes within 1 % by twist, and not below it",
          plain > 1.025 and 0.999 < twisted < 1.01, (plain, twisted, text[:500]))
    print(f"      over the least there is: {plain:.4f} untwisted, {twisted:.4f} twisted")

    section("questions side by side")
    REQUESTS.write_text("")
    got, text = client.script("threads.py", copies=3)        # the default goes by the cores there are
    want = [[b * 20 * 200 * 7.85e-3, 376.8] for b in (10, 20, 30, 40, 50, 60)]
    check("each thread has its own variant's answer, and the design's own",
          len(got.get("result") or []) == 6 and all(abs(a - b) < 0.01 for x, y in zip(got["result"], want)
                                                   for a, b in zip(x, y)), text[:900])
    rows = [json.loads(line) for line in REQUESTS.read_text().splitlines()]
    slow = [r for r in rows if r["query"] == "coupled"]
    over = sum(a["pid"] != b["pid"] and a["t0"] < b["t0"] + b["s"] and b["t0"] < a["t0"] + a["s"]
               for a in slow for b in slow)
    check("...asked at the same time of kernels of their own", len({r["pid"] for r in slow}) == 3 and over,
          (len(slow), over))
    got, text = client.script("threads.py", copies=1)
    check("...and one after another when `copies` is 1", got.get("result") and len(
        {r["pid"] for r in map(json.loads, REQUESTS.read_text().splitlines()[len(rows):])
         if r["query"] == "coupled"}) == 1, text[:400])

    (PROJECT / "assemblies").mkdir()
    (PROJECT / "assemblies" / "pair.py").write_text(
        'P = {"gap": 5}\nuse("parts/bar.py", at=(0, 0, 0), name="One", grounded=True)\n'
        'use("parts/bar.py", at=(0, 12 + P["gap"], 0), name="Two")\n', encoding="utf-8")
    bad, text = client.call("build", design="assemblies/pair.py")
    # changed since: the first thread to place it has it built, for them all
    (PROJECT / "parts" / "bar.py").write_text(BAR.replace('"L": 200', '"L": 201'), encoding="utf-8")
    got, text = client.script("gaps.py", "assemblies/pair.py")
    check("variants of an assembly too, of a part that changed since it was built", not bad and all(
        abs(a - b) < 1e-6 for a, b in zip(got.get("result") or [0], [1, 2, 3, 4, 5, 6])), text[:900])
    (PROJECT / "parts" / "bar.py").write_text(BAR, encoding="utf-8")

    section("what a stop, an error and a cancel keep")
    got, text = client.script("stops.py", time_limit_s=5, seed=7)
    check("at the limit: `result` as it stood, and the log", got.get("status") == "STOPPED"
          and got["result"]["best"] == 5 and got["log"][-1] == ["point", [5, True, 7]], text[:700])
    kept = [json.loads(x) for x in Path(got["log_file"]).read_text().splitlines()]
    check("...the log in a file of the project too, under what the run was asked", kept[0]["seed"] == 7
          and kept[1:] == got["log"] and "build" in got["log_file"], kept[:2])
    got, text = client.script("stops.py", args="breaks")
    check("on an error: the same", got.get("status") == "ERROR" and got["result"]["best"] == 3, text[:700])
    check("...and a field that is not there names those that are", "total_mass_g" in got["error"]["error"],
          got["error"])
    got, text = client.script("stops.py", args="builds", time_limit_s=6)
    check("a build still going at the limit is given up", got.get("status") == "STOPPED"
          and "given up: call" in text, text[:500])
    began = time.monotonic()
    got, text = client.script("quick.py")
    took = time.monotonic() - began
    check("...and the next variant does not wait for it", abs((got.get("result") or 0) - 408.2) < 0.01
          and took < 15, (took, text[:400]))

    before = set((PROJECT / "build" / "run_code").glob("stops-*.jsonl"))
    REQUESTS.write_text("")
    client.n += 1
    client.say({"id": client.n, "method": "tools/call", "params": {"name": "run_code", "arguments": {
        "design": "parts/bar.py", "file": "scripts/stops.py", "args": "builds"}}})
    time.sleep(6)
    client.say({"method": "notifications/cancelled", "params": {"requestId": client.n}})
    time.sleep(3)
    made = set((PROJECT / "build" / "run_code").glob("stops-*.jsonl")) - before
    check("a cancelled call's log is in its file", len(made) == 1 and len(made.pop().read_text().splitlines()) == 7)
    # a request is written down when it ends: this one by being given up
    held = [r for r in map(json.loads, REQUESTS.read_text().splitlines())
            if str(r["design"]).startswith("athena-study") and r["kind"] == "execute_script" and r["s"] > 2]

    def runs(pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    check("...and the kernel that was building for it is ended", len(held) == 1
          and (os.name == "nt" or not runs(held[0]["pid"])), held)
    got, text = client.script("quick.py")
    check("...and the next call is answered", abs((got.get("result") or 0) - 408.2) < 0.01, text[:400])

    section("the Python, and no design")
    got, text = client.script("python.py")
    check("scipy is there with nothing asked for", (got.get("result") or [False])[0], text[:400])
    got, text = client.script("python.py", python="server")
    check("...and the server's own Python by name", (got.get("result") or [0, ""])[1] == sys.version, text[:400])
    bad, text = client.call("run_code", design="parts/bar.py", file="scripts/python.py", python="no/such")
    check("...a Python that is not there is said", bad and "is not a file" in text, text)
    got, text = client.script("bare.py", design=None, args={**SINK["cooling"], "fin_height_mm": 30,
                                                            "fin_mm": 1, "gap_mm": 2})
    check("with nothing drawn, `variant()` asks what needs no body on a kernel of its own",
          got.get("result") == [True, True], text[:600])
    check("the design's file is as it was", '"b": 12, "h": 20' in (PROJECT / "parts" / "bar.py").read_text())
finally:
    client.close()
    shutil.rmtree(TMP, ignore_errors=True)

raise SystemExit(report(min_checks=24))
