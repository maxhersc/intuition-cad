"""`export`: the design as STEP, STL or 3MF, through the REAL MCP server and kernel.

Before 0.3.1 nothing over MCP wrote a file another program opens: a person
could design a bracket and not print it or open it in Fusion. The server is
started in a project folder as Claude Code starts it; a design file is built
and exported.

  * STEP by default, under `build/export/<design>.step`, read back by the
    kernel's own FreeCAD as solids of the right volume;
  * `all` writes the three formats; an STL is a closed mesh of triangles;
  * `bodies` writes only those; a body that is not there is named, with the
    bodies there are, and nothing is written;
  * a body stated as not made (a stand-in) is written and NAMED, so a client
    can leave it out;
  * the design is unchanged (same state before and after);
  * a file edited since its last build is exported as built, and said so.

SKIPS when no kernel is installed.
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-export-"))
PROJECT = TMP / "shelf"
(PROJECT / "parts").mkdir(parents=True)

DESIGN = '''P = {"w": 40, "d": 30, "h": 10}
add_body("Bracket", Part.makeBox(P["w"], P["d"], P["h"]))
add_body("Wall", Part.makeBox(5, 60, 60, V(-5, -15, -25)), kind="bought",
         mass_g=100, mass_source="guess")
'''


class Client:
    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / "ws")], cwd=str(PROJECT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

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
        return result["isError"], "\n".join(b.get("text", "") for b in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def step_volumes(path: Path) -> list:
    """The solids' volumes in a STEP file, read by the kernel's own FreeCAD in
    a process of its own (nothing of the server's)."""
    code = (f"import Part\nshape = Part.read({str(path)!r})\n"
            "print('VOLUMES', sorted(round(s.Volume, 1) for s in shape.Solids))\n")
    script = TMP / "read_step.py"
    script.write_text(code)
    done = subprocess.run([str(kernel_client.find_kernel()), str(script)],
                          capture_output=True, text=True, timeout=120)
    for line in (done.stdout + done.stderr).splitlines():
        if line.startswith("VOLUMES"):
            return json.loads(line.split(" ", 1)[1].replace("'", '"'))
    return [done.stdout[-300:], done.stderr[-300:]]


def stl_triangles(path: Path) -> int:
    data = path.read_bytes()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        return data.count(b"facet normal")
    return struct.unpack("<I", data[80:84])[0]


(PROJECT / "parts" / "bracket.py").write_text(DESIGN)
client = Client()
listed = [t["name"] for t in client.send("tools/list")["result"]["tools"]]
check("the server lists `export`", "export" in listed, listed)
bad, text = client.call("build", design="parts/bracket.py")
check("the design builds", not bad, text[-400:])
_, before = client.call("state", design="parts/bracket.py")

section("STEP by default")
bad, text = client.call("export", design="parts/bracket.py")
step = PROJECT / "build" / "export" / "parts-bracket.step"
check("a STEP file is written under build/export/, named after the design",
      not bad and step.is_file() and "build/export/parts-bracket.step" in text, text)
check("  ...it holds both bodies as solids of their volumes, read back by FreeCAD",
      step_volumes(step) == [12000.0, 18000.0], step_volumes(step))
check("  ...the answer lists each body with its kind",
      "Bracket  made  40 x 30 x 10 mm" in text and "Wall  bought  5 x 60 x 60 mm" in text, text)
check("  ...and names the body that is not made, saying `bodies` leaves it out",
      "Not made here, and written anyway: Wall" in text and "`bodies`" in text, text)
_, after = client.call("state", design="parts/bracket.py")
check("the design is unchanged by an export", after == before, (before[:200], after[:200]))

section("all three, and only some bodies")
bad, text = client.call("export", design="parts/bracket.py", format="all",
                        bodies=["Bracket"])
stl = PROJECT / "build" / "export" / "parts-bracket.stl"
mf = PROJECT / "build" / "export" / "parts-bracket.3mf"
check("`all` writes STEP, STL and 3MF", not bad and step.is_file() and stl.is_file()
      and mf.is_file() and "STL:" in text and "3MF:" in text, text)
check("  ...with only the body asked for: one solid in the STEP",
      step_volumes(step) == [12000.0], step_volumes(step))
check("  ...and the STL is the box's 12 triangles", stl_triangles(stl) == 12, stl_triangles(stl))
check("  ...and the 3MF is a zip (the format's container)", mf.read_bytes()[:2] == b"PK")
check("  ...and nothing is said about a body left out on purpose", "Not made here" not in text, text)

section("ready to print")
import re
import xml.etree.ElementTree as ET
import zipfile

(PROJECT / "parts" / "kit.py").write_text('''P = {"t": 5}
add_body("Arm", Part.makeBox(60, 20, P["t"]).fuse(Part.makeBox(P["t"], 20, 40)))
tilted = Part.makeCylinder(12, 8)
tilted.rotate(V(0, 0, 0), V(1, 1, 0), 37)
add_body("Knob", tilted)
add_body("Plate", Part.makeBox(4, 50, 70, V(100, 0, 0)))
add_body("Servo", Part.makeBox(20, 20, 20, V(0, 80, 0)), kind="bought", mass_g=9, mass_source="guess")
''')
(PROJECT / "project.toml").write_text("[print]\nbed_mm = [180, 180, 180]\n")
bad, text = client.call("build", design="parts/kit.py")
check("the kit builds", not bad, text[-400:])
_, before = client.call("state", design="parts/kit.py")
bad, text = client.call("export", design="parts/kit.py", format="print")
kit = PROJECT / "build" / "export" / "parts-kit-print.3mf"
check("`print` writes one laid-out 3MF, on the bed project.toml states",
      not bad and kit.is_file() and "180 x 180 x 180 mm (project.toml [print])" in text, text)
check("  ...the bought body is left out and named", "left out: Servo (bought)" in text, text)
check("  ...the arm stands on its long leg, the plate flat, the slanted knob on its face",
      "Arm  60 x 20 x 40 mm, design's +z up" in text
      and re.search(r"Plate  70 x 50 x 4 mm, design's [+-]x up", text)
      and re.search(r"Knob  .* x 8 mm", text) and text.count("no overhang to support") == 3, text)
NS = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}


def solids(path):
    """{name: (lowest z, volume)} of the 3MF's objects, volumes signed."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    out = {}
    for o in root.findall(".//m:object", NS):
        p = [tuple(float(v.get(a)) for a in "xyz") for v in o.findall(".//m:vertex", NS)]
        total = 0.0
        for t in o.findall(".//m:triangle", NS):
            a, b, c = (p[int(t.get(k))] for k in ("v1", "v2", "v3"))
            total += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                      + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
        out[o.get("name")] = (min(q[2] for q in p), total)
    return out


got = solids(kit)
check("  ...each on the bed with its own volume", set(got) == {"Arm", "Knob", "Plate"}
      and all(abs(low) < 1e-4 for low, _ in got.values())
      and abs(got["Arm"][1] - 9500) < 0.5 and abs(got["Plate"][1] - 14000) < 0.5
      and abs(got["Knob"][1] / 3619.1 - 1) < 0.01, got)
_, after = client.call("state", design="parts/kit.py")
check("  ...and the design is unchanged", after == before)
bad, text = client.call("export", design="parts/kit.py", format="print", bed_mm=[70, 60],
                        up={"Arm": "+z"}, together=[["Knob", "Plate"]])
second = kit.with_name("parts-kit-print-2.3mf")
check("a small bed makes more plates; `up` and `together` are kept", not bad and second.is_file()
      and "design's +z up (as asked)" in text and "Knob + Plate" in text
      and "DOES NOT FIT" in text, text)
bad, text = client.call("export", design="parts/kit.py", format="print")
check("a later layout with fewer plates leaves no old plate", not bad and not second.exists())
bad, text = client.call("export", design="parts/kit.py", format="print", up={"Nope": "+z"})
check("a body that is not there is named, and the last file is kept",
      bad and "Nope" in text and kit.is_file(), text)
(PROJECT / "project.toml").unlink()
bad, text = client.call("export", design="parts/kit.py", format="print")
check("with no bed stated the fit is NOT CHECKED, and how to state it is said",
      not bad and "NOT CHECKED" in text and "bed_mm" in text, text)

section("what is refused, and what is said")
bad, text = client.call("export", design="parts/bracket.py", bodies=["Shelf"])
check("a body that is not there is named with the bodies there are",
      bad and "Shelf" in text and "Bracket" in text and "Wall" in text, text)
bad, text = client.call("export", design="parts/bracket.py", format="dwg")
check("a format it does not write is said, with the ones it does",
      bad and "dwg" in text and "step" in text, text)
(PROJECT / "parts" / "bracket.py").write_text(DESIGN.replace('"w": 40', '"w": 50'))
bad, text = client.call("export", design="parts/bracket.py")
check("a file changed since its last build is exported as built, and said so",
      not bad and "changed on disk since its last build" in text
      and step_volumes(step) == [12000.0, 18000.0], text[:300])
client.close()

raise SystemExit(report(min_checks=24))
