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

raise SystemExit(report(min_checks=15))
