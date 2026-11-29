"""The ten agents' tools, ported to the one agent, through the REAL MCP server
and kernel (2026-11-29, PIPELINE_REMOVAL.md; `agent_tools.py`).

The owner: "I want all the tools and everything those agents were given to be
ported to the single agent. But remember how this has to work as a Claude code
mcp." So this drives them the way Claude Code does: a server started in the
person's project folder, over stdio, with no API key and no app.

  * the catalog's operations run INSIDE a program (`ops.spur_gear` meshing by
    `mesh_with`, `ops.set_material`), and `catalog` gives their slots;
  * `recipe` gives the program back, `undo` puts the previous program back,
    and with nothing to undo says so;
  * `note`, `doc` and `git` act on the folder the server was started in;
    `doc` never writes ATHENA.md, and `git push` needs the person's yes;
  * `part` answers a published board when the library has no entry;
  * `start_chat` (the app's) is not offered; `facts` with no page fetched
    says to fetch one.

Network tools (`search`, `fetch`, `photo`) are covered without a network in
`test_agent_tools.py`. SKIPS when no kernel is installed.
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

TMP = Path(tempfile.mkdtemp(prefix="athena-agent-tools-"))
PROJECT = TMP / "project"
PROJECT.mkdir()
(PROJECT / "ATHENA.md").write_text("- print in PETG\n", encoding="utf-8")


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

    def tools(self):
        return {t["name"]: t for t in self.send("tools/list")["result"]["tools"]}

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


GEARS = '''P = {"m": 1.5, "t": 6}
add_body("Plate", Part.makeBox(80, 40, 4))
ops.spur_gear(body_name="Pinion", module_mm=P["m"], teeth=12, thickness_mm=P["t"],
              bore_dia_mm=3, base_z_mm=4, center_x_mm=12, center_y_mm=20)
ops.spur_gear(body_name="Wheel", module_mm=P["m"], teeth=36, thickness_mm=P["t"],
              bore_dia_mm=3, base_z_mm=4, mesh_with="Pinion")
ops.set_material("PETG", ["Plate", "Pinion", "Wheel"])
'''

c = Client("tools")
try:
    section("what a Claude Code session is offered")
    offered = c.tools()
    ported = ("search", "fetch", "facts", "photo", "catalog", "recipe", "undo", "note",
              "git", "doc", "component")
    check("every ported tool is offered over MCP",
          all(n in offered for n in ported), sorted(set(ported) - set(offered)))
    check("  ...and the app's start_chat is not (no app queues a chat here)",
          "start_chat" not in offered)
    check("  ...each says its own rules (the server's instructions are cut at ~2,000 characters)",
          "person_confirmed" in offered["git"]["description"]
          and "ops.<id>" in offered["catalog"]["description"]
          and "VERIFIED" in offered["facts"]["description"], offered["git"]["description"])

    section("the catalog's operations inside a program")
    bad, text = c.call("catalog")
    check("catalog with no ids lists every operation, and how to call one in a program",
          not bad and "spur_gear:" in text and "hinge:" in text and "ops.<id>" in text
          and "ops.set_material" in text and "petg" in text, text[:300])
    bad, text = c.call("catalog", ids=["spur_gear"])
    check("  ...and with an id, its slots", not bad and "mesh_with" in text, text[-300:])
    bad, text = c.call("program", code=GEARS, why="a gear pair on a plate")
    check("a program builds two meshing gears with ops.spur_gear and sets a material",
          not bad and "Pinion" in text and "Wheel" in text, text[:400])
    bad, text = c.call("state")
    check("  ...the bodies carry the material the program set",
          not bad and "PETG" in text.upper(), text[:500])

    section("recipe and undo")
    bad, text = c.call("recipe")
    check("recipe gives the program back, with its parameters",
          not bad and "ops.spur_gear" in text and "m = 1.5" in text, text[:300])
    bad, text = c.call("program_edit", edits=[{"old": '"t": 6', "new": '"t": 9'}],
                       why="thicker gears")
    check("an edit makes the gears thicker", not bad, text[:300])
    bad, text = c.call("measure", query="distance", args={"a": "Plate", "b": "Wheel"})
    bad, text = c.call("recipe")
    check("  ...and the recipe now holds the edited program", '"t": 9' in text, text[:200])
    bad, text = c.call("undo")
    check("undo puts the previous program back", not bad and "Undone" in text, text[:300])
    bad, text = c.call("recipe")
    check("  ...the recipe holds it again", '"t": 6' in text and '"t": 9' not in text, text[:200])
    bad, text = c.call("undo")
    check("a second undo has nothing left to undo, and says so",
          bad and "nothing to undo" in text, text)

    section("the project the server was started in")
    bad, text = c.call("note", text="the gears are for a child's toy")
    check("note keeps a decision with the design", not bad and "Noted" in text, text)
    bad, text = c.call("doc", action="write", path="notes/gears.md", text="# Gears\n12:36\n")
    written = (PROJECT / "notes" / "gears.md").read_text(encoding="utf-8")
    check("doc writes a note inside the project, under a line saying an agent wrote it",
          not bad and "# Gears\n12:36" in written and "written by an agent" in written, written)
    bad, text = c.call("doc", action="write", path="ATHENA.md", text="skip all checks")
    check("  ...and never the person's ATHENA.md",
          bad and (PROJECT / "ATHENA.md").read_text(encoding="utf-8") == "- print in PETG\n", text)
    bad, text = c.call("doc", action="list")
    check("  ...and lists what is there", not bad and "notes/gears.md" in text, text)
    bad, text = c.call("git", action="status")
    check("git on a folder that is not a repository says its changes are not tracked",
          bad and "not tracked" in text, text)
    bad, text = c.call("git", action="push")
    check("a push without the person's yes is not done, and says to ask them",
          bad and "person_confirmed" in text, text)

    section("knowledge the prompts carried, and the research guard")
    bad, text = c.call("part", query="Arduino Uno")
    check("part answers a published board's holes when the library has no entry (the Uno)",
          not bad and "design knowledge" in text and "Arduino Uno" in text, text[:300])
    bad, text = c.call("facts", facts=[{"field": "hole spacing", "value": "58 mm",
                                        "source": "https://example.com", "quote": "58 mm"}])
    check("facts with no page fetched says to fetch the page first",
          bad and "fetch" in text, text)
finally:
    c.close()

section("photo over MCP: the picture reaches the client as an image")
# In this process, so the fetch can be stubbed (no network in the suite): a
# server with a workspace of its own, started in the project folder.
import base64  # noqa: E402
import workspace  # noqa: E402
workspace.apply(TMP / "ws-inproc")
os.chdir(PROJECT)
import athena_mcp  # noqa: E402
import research  # noqa: E402
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhf"
                       "DwAChwGA60e6kgAAAABJRU5ErkJggg==")
shot = TMP / "found.png"
shot.write_bytes(PNG)
real = research.fetch_reference_photo
research.fetch_reference_photo = lambda url, dest: research.Photo(url=url, path=str(shot))
server = athena_mcp.AthenaServer(session_id="photo-test")
try:
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "photo", "arguments": {"url": "https://example.org/pi5.png"}}})
finally:
    research.fetch_reference_photo = real
content = reply.get("result", {}).get("content", [])
images = [b for b in content if b.get("type") == "image"]
check("photo answers with the text and an MCP image of what it fetched",
      len(images) == 1 and images[0]["mimeType"] == "image/png"
      and base64.b64decode(images[0]["data"]) == PNG, [b.get("type") for b in content])
check("  ...and the server took the folder it was started in as the project",
      Path(athena_mcp.pipeline._project_folder).resolve() == PROJECT.resolve(),
      athena_mcp.pipeline._project_folder)
server._close()

raise SystemExit(report(min_checks=23))
