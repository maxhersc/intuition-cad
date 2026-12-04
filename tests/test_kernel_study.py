"""`study` and a test over a range through the REAL MCP server and kernel
(TEST_AND_ADJUST.md).

A steel bar, 100 x 10 x t mm, with `t` in `P`. Its tip deflection under 10 N is
`P L^3 / (3 E I)` with `I = 10 t^3 / 12`, which at E = 200 GPa is 2.5 mm at
t = 2, 0.3125 mm at t = 4 and 0.0926 mm at t = 6. The beam's section is read off
each variant's own solid, so a study that built nothing new cannot pass here.

What has to stay true:

  * each value gives the volume and deflection of the bar built with it;
  * the design, its file and its recipe are as they were afterwards;
  * a value the program cannot build is its own row;
  * a range of moduli holds, fails or depends on the value, at the hand numbers.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-study-"))
PROJECT = TMP / "project"
PROJECT.mkdir()

CODE = ('P = {"t": 4, "w": 10}\n'
        'add_body("Bar", Part.makeBox(100, P["w"], P["t"]))\n'
        'ops.set_material("steel", ["Bar"])\n')
SAG = {"id": "sag", "kind": "structure", "case": "cantilever_tip",
       "section": {"body": "Bar", "axis": "x", "load_along": "z"}, "E_gpa": 200,
       "source": "brief: steel", "load_n": 10, "max_deflection_mm": 1}


class Client:
    def __init__(self, name):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / f"ws-{name}"), "--run-dir", str(TMP / name)],
            cwd=str(PROJECT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "t", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        text = "".join(b.get("text", "") for b in result.get("content", []))
        return bool(result.get("isError")), text

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        except Exception:
            self.proc.kill()


def row(text, mark):
    """The table's row for *mark*, as its cells."""
    line = next((ln for ln in text.splitlines() if ln.startswith(mark + " |")), "")
    return [c.strip() for c in line.split("|")]


client = Client("one")
try:
    bad, text = client.call("program", design="parts/bar.py", code=CODE)
    check("the bar builds into its file", not bad, text)
    path = PROJECT / "parts" / "bar.py"
    file_before = path.read_text()
    _, state_before = client.call("state", design="parts/bar.py")
    _, recipe_before = client.call("recipe", design="parts/bar.py")

    section("A study of the thickness")
    bad, text = client.call("study", design="parts/bar.py", vary={"t": [2, 6, -1]},
                            tests=[SAG, {"id": "m", "query": "mass", "read": "total_mass_g"}])
    print(text)
    check("the study answers", not bad, text)
    as_is, thin, thick = row(text, "*4"), row(text, "2"), row(text, "6")
    check("the design as it is has its row, at 4000 mm3 and 0.3125 mm: PASS",
          len(as_is) == 5 and as_is[1] == "4000" and as_is[2].startswith("PASS")
          and "0.3125" in as_is[2], as_is)
    check("t = 2 is rebuilt: 2000 mm3, 2.5 mm: FAIL",
          len(thin) == 5 and thin[1] == "2000" and thin[2].startswith("FAIL")
          and "2.5" in thin[2], thin)
    check("t = 6: 6000 mm3, 0.0926 mm: PASS",
          len(thick) == 5 and thick[1] == "6000" and "0.0925" in thick[2], thick)
    # 7.85 g/cm3: 4, 2 and 6 cm3
    check("each variant's own mass is read",
          "31.4" in as_is[3] and "15.7" in thin[3] and "47.1" in thick[3], (as_is, thin, thick))
    check("a thickness the program cannot build is its own row",
          "-1 | did not build" in text, text)
    check("the values that passed are named",
          "passed at: t=4 (as it is); t=6" in text, text)

    section("Nothing of the design moved")
    check("the file is as it was", path.read_text() == file_before)
    _, state_after = client.call("state", design="parts/bar.py")
    _, recipe_after = client.call("recipe", design="parts/bar.py")
    check("the part is as it was", state_after == state_before, (state_before, state_after))
    check("and so is the recipe", recipe_after == recipe_before, recipe_after)

    section("Two numbers, and the design's own acceptance list")
    bad, text = client.call("accept", design="parts/bar.py", items=[
        {"id": "stock", "says": "at most 4.5 cm3", "kind": "volume", "max_mm3": 4500}])
    check("an item is declared", not bad, text)
    bad, text = client.call("study", design="parts/bar.py", vary={"t": [2], "w": [20, 30]})
    print(text)
    check("every combination, with the declared item and `held`",
          not bad and "t, w | volume mm3 | held | stock | s" in text
          and row(text, "2, 20")[1] == "4000" and row(text, "2, 30")[1] == "6000"
          and row(text, "2, 30")[3].startswith("FAIL"), text)

    section("A file that was never built")
    other = PROJECT / "parts" / "other.py"
    other.write_text('P = {"side": 10}\nadd_body("Cube", Part.makeBox(P["side"], P["side"], '
                     'P["side"]))\n')
    bad, text = client.call("study", design="parts/other.py", vary={"side": [20]}, tests=[])
    check("it can be studied", not bad and row(text, "20")[1] == "8000"
          and row(text, "*10")[1] == "1000", text)

    section("A modulus nobody sourced, as a range")
    ranged = {"case": "cantilever_tip", "length_mm": 100, "section": {"rect": [10, 4]},
              "load_n": 10, "E_gpa": {"range": [70, 200]}, "source": "guess: aluminium or steel"}
    bad, text = client.call("simulate", design="parts/bar.py", query="beam", args=ranged)
    print(text)
    check("the real beam query answers at both ends",
          not bad and "E_gpa=70: deflection 0.8929 mm" in text
          and "E_gpa=200: deflection 0.3125 mm" in text, text)

    def item(limit):
        return dict(SAG, id="r", says="sags little", E_gpa={"range": [70, 200]},
                    source="guess: aluminium or steel", max_deflection_mm=limit)

    for limit, word, status in ((1, "HOLDS AT BOTH ENDS", "PASS"),
                                (0.2, "FAILS AT BOTH ENDS", "FAIL"),
                                (0.5, "DEPENDS ON THE VALUE", "NOT MEASURED")):
        client.call("accept", design="parts/bar.py", items=[item(limit)])
        bad, text = client.call("check", design="parts/bar.py")
        line = next((ln for ln in text.splitlines() if " r: " in ln or " r " in ln
                     and word in ln), "")
        check(f"`check` at a limit of {limit} mm: {status}, {word}",
              not bad and word in text and status in line, text)
    section("An assembly: its own numbers are varied, the designs it places are used")
    (PROJECT / "assemblies").mkdir()
    (PROJECT / "assemblies" / "pair.py").write_text(
        'P = {"gap": 5}\nuse("parts/other.py", name="a", grounded=True)\n'
        'use("parts/other.py", at=(10 + P["gap"], 0, 0), name="b")\n')
    bad, text = client.call("study", design="assemblies/pair.py", vary={"gap": [0, 2]},
                            tests=[{"id": "d", "query": "distance", "a": "a.Cube",
                                    "b": "b.Cube"}])
    print(text)
    check("each variant places the designs at its own gap",
          not bad and row(text, "*5")[2] == "distance 5 mm" and row(text, "0")[2] == "distance 0 mm"
          and row(text, "2")[2] == "distance 2 mm", text)

    section("A ranged modulus on the real finite-element solve")
    # 100 N down at the tip of the 100 x 10 x t bar: P L^3 / (3 E I) is 3.125 mm at
    # E = 200 GPa and t = 4, and 1.116 mm at E = 70 GPa and t = 8
    tip = {"id": "tip", "kind": "fem_displacement", "body": "Bar", "fixed": 'faces(at="min x")',
           "loads": [{"faces": 'faces(at="max x")', "force_n": [0, 0, -100]}],
           "E_gpa": {"range": [70, 200]}, "poisson": 0.3, "source": "guess: some metal",
           "mesh_mm": 4, "max_displacement_mm": 2, "limit_source": "brief: example"}
    bad, text = client.call("study", design="parts/bar.py", vary={"t": [8]}, tests=[tip])
    print(text)
    if "gmsh" in text or "ccx" in text:
        print("SKIP  the finite-element solver is not installed")
    else:
        check("one `source` of guess: the ranged modulus is judged at both ends, t = 8 holding",
              not bad and row(text, "8")[2].startswith("PASS HOLDS AT BOTH ENDS"), text)
        check("and t = 4 is not passed at both", not row(text, "*4")[2].startswith("PASS"), text)
finally:
    client.close()

raise SystemExit(report(min_checks=19))
