"""`view`: the design as one interactive 3D page, through the REAL MCP server and kernel.

People only ever saw PNGs (`render`), which feels nothing like CAD. The server
is started in a project folder as Claude Code starts it; a two-body design
with a part each and a revolute joint is built and viewed.

  * one page under `build/view/<design>.html`, answered with its path and a
    `file://` URL, opened in no browser unless `open: true`;
  * it embeds both bodies by name, with their kinds, and each body's mesh: a
    box's 12 triangles at least, the triangle count stated matching the
    index buffer, and a plausible total;
  * no script is loaded from anywhere (`<script src=` appears nowhere, no
    `http` anywhere in a script tag): the page opens offline as one file;
  * the joint's axis and origin are in it;
  * the design is unchanged by a view;
  * a file edited since its last build is shown as built, and the answer and
    the top of the page say so.

SKIPS when no kernel is installed.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client
import view_page

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-view-"))
PROJECT = TMP / "arm"
(PROJECT / "parts").mkdir(parents=True)

DESIGN = '''P = {"w": 40, "r": 6}
add_body("BasePlate", Part.makeBox(P["w"], 40, 10, V(-20, -20, 0)))
add_body("ArmLink", Part.makeCylinder(P["r"], 120, V(0, 0, 20), V(1, 0, 0)), kind="bought",
         mass_g=30, mass_source="guess")
make_part("Base", ["BasePlate"], grounded=True)
make_part("Arm", ["ArmLink"])
joint("yaw", moving="Arm", fixed="Base", kind="revolute", origin=(0, 0, 10), axis="+Z",
      range=(-90, 90))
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


def page_data(html: str) -> dict:
    """The JSON block the page draws from."""
    start = html.index('id="design-data">') + len('id="design-data">')
    return json.loads(html[start:html.index("</script>", start)].replace("<\\/", "</"))


(PROJECT / "parts" / "arm.py").write_text(DESIGN)
client = Client()
listed = [t["name"] for t in client.send("tools/list")["result"]["tools"]]
check("the server lists `view`", "view" in listed, listed)
bad, text = client.call("build", design="parts/arm.py")
check("the design builds", not bad, text[-400:])
_, before = client.call("state", design="parts/arm.py")

section("one page, offline")
bad, text = client.call("view", design="parts/arm.py")
page = PROJECT / "build" / "view" / "parts-arm.html"
check("a page is written under build/view/, named after the design",
      not bad and page.is_file() and "build/view/parts-arm.html" in text, text)
check("  ...the answer gives a file:// URL to it",
      page.resolve().as_uri() in text, text)
check("  ...and opens nothing unless asked", "Opened" not in text and "browser" not in text, text)
html = page.read_text(encoding="utf-8")
check("the page embeds both body names", "BasePlate" in html and "ArmLink" in html)
counts = view_page.triangles(html)
check("  ...with a mesh each, its stated triangle count matching its index buffer",
      set(counts) == {"BasePlate", "ArmLink"}, counts)
check("  ...a box is at least its 12 triangles", counts.get("BasePlate", 0) >= 12, counts)
check("  ...a cylinder far more, but a plausible picture (under 20,000 in all)",
      40 <= counts.get("ArmLink", 0) and sum(counts.values()) < 20000, counts)
check("  ...the answer states the same total",
      f"{sum(counts.values()):,} triangles" in text, (counts, text[:300]))
scripts = re.findall(r"<script\b[^>]*>", html, flags=re.I)
check("no script is loaded from anywhere: no `src`, no `http` in any script tag",
      scripts and not any("src" in s.lower() or "http" in s.lower() for s in scripts), scripts)
check("  ...no link to a stylesheet or a font either",
      not re.search(r"<link\b", html, flags=re.I) and "@import" not in html)
check("three.js is inside it, with its licence named", "three.js" in html and "MIT" in html)
data = page_data(html)
kinds = {b["name"]: b["kind"] for b in data["bodies"]}
check("each body carries its kind", kinds == {"BasePlate": "made", "ArmLink": "bought"}, kinds)
check("  ...and its part", {b["name"]: b["part"] for b in data["bodies"]}
      == {"BasePlate": "Base", "ArmLink": "Arm"}, data["bodies"][0].get("part"))
check("  ...and its size", next(b for b in data["bodies"] if b["name"] == "BasePlate")["size_mm"]
      == [40, 40, 10], [b["size_mm"] for b in data["bodies"]])
joint = (data["joints"] or [{}])[0]
check("the joint is in it with its axis and origin",
      joint.get("name") == "yaw" and joint.get("axis") == [0, 0, 1]
      and joint.get("origin_mm") == [0, 0, 10], data["joints"])
check("  ...and the answer lists the bodies with their kinds",
      "BasePlate  made" in text and "ArmLink  bought" in text, text)
check("the page is not stale and says nothing of it", 'id="stale"' not in html)
_, after = client.call("state", design="parts/arm.py")
check("the design is unchanged by a view", after == before, (before[:200], after[:200]))

section("a stale file is said")
(PROJECT / "parts" / "arm.py").write_text(DESIGN.replace('"w": 40', '"w": 50'))
bad, text = client.call("view", design="parts/arm.py")
html = page.read_text(encoding="utf-8")
check("a file changed since its last build is viewed as built, and the answer says so",
      not bad and "changed on disk since its last build" in text, text[:300])
check("  ...and the top of the page says so too",
      'id="stale"' in html and "changed on disk since its last build" in html)
check("  ...and the plate is still the 40 mm one built",
      next(b for b in page_data(html)["bodies"] if b["name"] == "BasePlate")["size_mm"][0] == 40)
client.close()

raise SystemExit(report(min_checks=20))
